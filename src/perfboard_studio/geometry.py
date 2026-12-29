"""Hole coordinate system and grid geometry.

Pure and deterministic: no clock, no randomness, no I/O. This module is the bridge
between the abstract {col,row} addressing the document model uses and the two concrete
things a human or a renderer needs — the spreadsheet-style HoleRef ("A1", "AC12") the
soldering guide speaks, and millimetres on the physical board.

It also owns the orthogonal-adjacency invariant solder traces depend on, and the
placement maths that turns a footprint plus a component transform into absolute hole
positions. There is exactly one implementation of each of these in the codebase, on
purpose: when the renderer's idea of "rotated" drifts from the connectivity engine's,
parts get drawn in one place and wired in another, and nothing flags it until a
physical board comes back wrong.
"""

from __future__ import annotations

import functools
import math
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from itertools import pairwise
from typing import Literal, get_args

from .breadboard import has_breadboard_pattern, hole_name, missing_holes, parse_hole_name
from .model import (
    AxisLegend,
    Board,
    BoardEdge,
    BoardFinish,
    BoardLabels,
    BoardMask,
    BoardMaterial,
    BoardNote,
    BoardSide,
    BoardText,
    ComponentInstance,
    ConductorKind,
    EdgeConnector,
    FingerShape,
    Footprint,
    FootprintPin,
    HoleCoord,
    HoleRef,
    LegendAxis,
    LegendLetters,
    Mm,
    MountingHole,
    PadAxis,
    PerfDocument,
    Point2,
    Rotation,
)

# ---------------------------------------------------------------------------
# Hole reference <-> coordinate
# ---------------------------------------------------------------------------

#: One or more uppercase letters (the column, in bijective base-26) followed by a
#: 1-indexed row with no leading zero. Anchored so trailing garbage is rejected.
_HOLE_REF_PATTERN = re.compile(r"^([A-Z]+)([1-9][0-9]*)$")
#: The place one step past the grid's edge, beside an outermost hole: that hole's address,
#: a slash, and the edge -- "A7/L" is left of A7. It is where an outside finger stands
#: (:func:`finger_cells`), and the only off-grid place with a name of its own.
_EDGE_REF_PATTERN = re.compile(r"^([A-Z]+[1-9][0-9]*)/([LRTB])$")
_EDGE_LETTERS: dict[BoardEdge, str] = {"left": "L", "right": "R", "top": "T", "bottom": "B"}
_LETTER_EDGES: dict[str, BoardEdge] = {letter: edge for edge, letter in _EDGE_LETTERS.items()}


def _column_letters(col: int) -> str:
    """Encode a 0-indexed column in spreadsheet notation.

    0 -> "A", 25 -> "Z", 26 -> "AA", 51 -> "AZ", 52 -> "BA", 701 -> "ZZ", 702 -> "AAA".

    This is bijective base-26, not plain base-26: a letter system has no digit for
    zero, so "AA" is not "0,0" but the number after "Z".
    """
    if not isinstance(col, int) or isinstance(col, bool) or col < 0:
        raise ValueError(f"Invalid hole column index: {col!r} (must be a non-negative integer).")
    n = col + 1
    letters = ""
    while n > 0:
        n -= 1
        letters = chr(65 + n % 26) + letters
        n //= 26
    return letters


def _column_index(letters: str) -> int:
    """Inverse of :func:`_column_letters`. Assumes ``letters`` already matches [A-Z]+."""
    n = 0
    for ch in letters:
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def coord_to_hole_ref(c: HoleCoord) -> HoleRef:
    """Convert a 0-indexed hole coordinate to its human-facing address."""
    if not isinstance(c.row, int) or isinstance(c.row, bool) or c.row < 0:
        raise ValueError(f"Invalid hole row index: {c.row!r} (must be a non-negative integer).")
    return f"{_column_letters(c.col)}{c.row + 1}"


def column_label(col: int) -> str:
    """The column half of a hole address, e.g. 0 -> "A", 28 -> "AC".

    Exposed for the editor's rulers, which label an axis rather than a hole. They must
    read the same as every address in the build guide, so the encoding is shared rather
    than re-derived -- a ruler that disagreed with the guide would be worse than no ruler.
    """
    return _column_letters(col)


def row_label(row: int) -> str:
    """The row half of a hole address: 0-indexed in, 1-indexed out."""
    if not isinstance(row, int) or isinstance(row, bool) or row < 0:
        raise ValueError(f"Invalid hole row index: {row!r} (must be a non-negative integer).")
    return str(row + 1)


def printed_row_label(row: int, labels: BoardLabels) -> str:
    """The row half as the BOARD prints it, which may be zero-padded to a fixed width.

    A board that prints "01".."22" is showing the same address the guide calls row 1 —
    the padding is typography, not a different numbering. So this exists only for
    rendering a legend; nothing that parses or compares an address may use it, and
    :func:`hole_ref_to_coord` deliberately rejects the padded form.
    """
    return row_label(row).rjust(max(1, labels.row_digits), "0")


# ---------------------------------------------------------------------------
# A legend in the board's own numbering (#13)
# ---------------------------------------------------------------------------
#
# A board may count in a way the addresses do not: A..Z and then A..P again, letters down
# the rows, numbers along both edges with only every fifth marked. What it prints is said
# here, once, for every renderer of the legend -- the 2D view, the 3D board and the 1:1
# PDF, which is the 2D scene -- and for the places that tell a person how the two
# numberings line up. It is never an address: a repeating sequence cannot name a hole,
# so nothing that parses one reads it.

_LETTER_RUN = re.compile(r"[A-Z]{1,3}")
_NUMBER_RUN = re.compile(r"[0-9]{1,4}")
#: The widest a number may be padded to; a board prints two or three digits.
MAX_LEGEND_DIGITS = 4


#: Every way a letter run can count past Z, in the order a choice offers them.
LEGEND_LETTER_STYLES: tuple[LegendLetters, ...] = get_args(LegendLetters)


def _doubled_letters(value: int) -> str:
    """The ``value``-th label (0-indexed) of a doubled run: A..Z, AA, BB, .. ZZ, AAA, .."""
    return chr(65 + value % 26) * (value // 26 + 1)


def _doubled_index(letters: str) -> int:
    """Inverse of :func:`_doubled_letters`, for one letter repeated."""
    return (len(letters) - 1) * 26 + ord(letters[0]) - 65


def _legend_letters(value: int, style: LegendLetters) -> str:
    return _doubled_letters(value) if style == "doubled" else _column_letters(value)


def _run_span(first: str, last: str, style: LegendLetters = "spreadsheet") -> tuple[bool, int, int]:
    """(letters?, first value, last value) of a run :func:`legend_problem` has passed."""
    if _LETTER_RUN.fullmatch(first):
        index = _doubled_index if style == "doubled" else _column_index
        return True, index(first), index(last)
    return False, int(first), int(last)


def _run_problem(first: str, last: str, style: LegendLetters = "spreadsheet") -> str | None:
    letters = bool(_LETTER_RUN.fullmatch(first)) and bool(_LETTER_RUN.fullmatch(last))
    numbers = bool(_NUMBER_RUN.fullmatch(first)) and bool(_NUMBER_RUN.fullmatch(last))
    if not (letters or numbers):
        return (
            "a run is capital letters to capital letters (A–Z) or a number to a number "
            "(1–60), one kind to a run"
        )
    if letters and style == "doubled" and (len(set(first)) > 1 or len(set(last)) > 1):
        return "in doubled letters a label is one letter repeated (A, BB, CCC)"
    _, start, end = _run_span(first, last, style)
    if end < start:
        return "it counts backwards"
    return None


def legend_edges(labels: BoardLabels) -> tuple[tuple[BoardEdge, ...], tuple[BoardEdge, ...]]:
    """(the edges the letters are printed along, the edges the numbers are printed down).

    ``letter_edges`` / ``number_edges`` when the board says, or else ``all_edges``: both of
    each, or the top and the left -- which is all a board could say before."""
    letters = labels.letter_edges or ("both" if labels.all_edges else "top")
    numbers = labels.number_edges or ("both" if labels.all_edges else "left")
    letter_runs: tuple[BoardEdge, ...] = (
        ("top", "bottom") if letters == "both" else () if letters == "none" else (letters,)
    )
    number_runs: tuple[BoardEdge, ...] = (
        ("left", "right") if numbers == "both" else () if numbers == "none" else (numbers,)
    )
    return letter_runs, number_runs


def legend_problem(labels: BoardLabels) -> str | None:
    """Why ``labels`` cannot be a board's legend, or None.

    One sentence for both of the places that ask -- ``board.set`` refuses the board and a
    file carrying it does not load -- so a hand-edited ``.perf`` and an agent's command are
    told the same thing.
    """
    for axis, legend in (("column", labels.columns), ("row", labels.rows)):
        if legend is None:
            continue
        if not legend.runs:
            return f"A printed {axis} legend needs at least one run to print."
        if legend.letters not in LEGEND_LETTER_STYLES:
            return (
                f"A printed {axis} legend's letters go on past Z as one of: "
                f"{', '.join(LEGEND_LETTER_STYLES)}; not {legend.letters!r}."
            )
        for first, last in legend.runs:
            if (problem := _run_problem(first, last, legend.letters)) is not None:
                return f"The printed {axis} legend's run {first}–{last} cannot be printed: {problem}."
        if legend.every < 1:
            return (
                f"A printed {axis} legend marks every hole or every Nth one, so it cannot "
                f"mark every {legend.every}."
            )
        if not 1 <= legend.digits <= MAX_LEGEND_DIGITS:
            return (
                f"A printed {axis} number is padded to between 1 and {MAX_LEGEND_DIGITS} "
                f"digits, not {legend.digits}."
            )
    return None


def _axis_legend(axis: LegendAxis, labels: BoardLabels) -> AxisLegend | None:
    return labels.columns if axis == "columns" else labels.rows


def legend_label(axis: LegendAxis, index: int, labels: BoardLabels) -> str | None:
    """What the board's own numbering calls the ``index``-th hole along ``axis`` (0-indexed),
    whether or not it is printed beside that hole.

    The question a person counting from the nearest mark is answering: on a board that
    marks every fifth hole, the seventh is still "07" in its numbering. None past the end of
    the printed runs, and for a negative index. With no legend of the board's own on that
    axis it is this tool's: the column letters, or the row number padded to
    ``labels.row_digits``.
    """
    if index < 0:
        return None
    legend = _axis_legend(axis, labels)
    if legend is None:
        return column_label(index) if axis == "columns" else printed_row_label(index, labels)
    remaining = index
    for first, last in legend.runs:
        letters, start, end = _run_span(first, last, legend.letters)
        if remaining <= end - start:
            value = start + remaining
            if letters:
                return _legend_letters(value, legend.letters)
            return str(value).rjust(legend.digits, "0")
        remaining -= end - start + 1
    return None


def printed_label(axis: LegendAxis, index: int, labels: BoardLabels) -> str | None:
    """What the legend PRINTS beside the ``index``-th hole along ``axis``, or None where it
    prints nothing: a hole the board does not mark (``every``), or one past its runs.

    The one function every renderer of the legend draws from, so the screen, the 3D board
    and the 1:1 print show the board in hand.
    """
    legend = _axis_legend(axis, labels)
    if legend is not None and (index + 1) % legend.every:
        return None
    return legend_label(axis, index, labels)


def _normalize_axis_token(token: str) -> str:
    """Canonical form of a single axis label for address formatting and uniqueness checks."""
    return str(int(token)) if token.isdigit() else token.upper()


#: The most holes a board can have across it, and the furthest from its corner anything in a
#: file can be: 2.5 m at 2.54 mm, where the window offers 300. What reads a board walks its
#: holes and the holes under its wires, so one digit too many in a file edited by hand -- a
#: row of 1 000 000 000 -- froze the window that opened it.
LARGEST_GRID = 1000


def board_size_problem(cols: int, rows: int) -> str | None:
    """Why a board cannot have this many holes, or None if it can. One answer for
    ``board.set`` and for loading a file, as ``breadboard.board_problem`` is."""
    if cols < 1 or rows < 1:
        return f"A board needs at least 1 column and 1 row; this one is {cols} × {rows}."
    if cols > LARGEST_GRID or rows > LARGEST_GRID:
        return f"A board has at most {LARGEST_GRID} columns and rows; this one is {cols} × {rows}."
    return None


def board_labels_problem(board: Board) -> str | None:
    """Why ``board.labels`` cannot serve as the board's hole addresses, or None.

    Only boards whose printed runs label EVERY column and EVERY row uniquely can use
    ``use_as_addresses=True``; a repeating run such as ``A–Z, A–P`` or a run shorter
    than the grid cannot name a hole without ambiguity.
    """
    labels = board.labels
    if labels is None or not labels.use_as_addresses:
        return None
    axes: tuple[tuple[LegendAxis, int], ...] = (("columns", board.cols), ("rows", board.rows))
    for axis, count in axes:
        seen: set[str] = set()
        for idx in range(count):
            lbl = legend_label(axis, idx, labels)
            if lbl is None:
                return (
                    "Cannot use the printed numbering as hole addresses: "
                    "some holes have no printed label."
                )
            norm = _normalize_axis_token(lbl)
            if norm in seen:
                return (
                    "Cannot use the printed numbering as hole addresses: "
                    "a label repeats on the same axis."
                )
            seen.add(norm)
    return None


def printed_hole_ref(c: HoleCoord, board: Board) -> str | None:
    """The board's own printed hole address for an in-bounds coordinate when
    ``board.labels.use_as_addresses`` is enabled, or None otherwise."""
    labels = board.labels
    if labels is None or not labels.use_as_addresses:
        return None
    if not (0 <= c.col < board.cols and 0 <= c.row < board.rows):
        return None
    col_lbl = legend_label("columns", c.col, labels)
    row_lbl = legend_label("rows", c.row, labels)
    if col_lbl is None or row_lbl is None:
        return None
    col_norm = _normalize_axis_token(col_lbl)
    row_norm = _normalize_axis_token(row_lbl)
    if col_norm.isalpha() and row_norm.isdigit():
        return f"{col_norm}{row_norm}"
    if col_norm.isdigit() and row_norm.isalpha():
        return f"{row_norm}{col_norm}"
    return f"{col_norm}·{row_norm}"


def _parse_printed_hole(text: str, board: Board) -> HoleCoord | None:
    """Resolve a printed hole address on a board with ``labels.use_as_addresses=True``."""
    labels = board.labels
    if labels is None or not labels.use_as_addresses:
        return None
    raw = text.strip().upper()
    if not raw:
        return None
    # Normalize any zero-padded numeric suffix/part (e.g. "A01" -> "A1", "01·05" -> "1·5").
    m_alpha_num = re.fullmatch(r"([A-Z]+)([0-9]+)", raw)
    if m_alpha_num is not None:
        key = f"{m_alpha_num.group(1)}{int(m_alpha_num.group(2))}"
    elif "·" in raw or "." in raw or ":" in raw:
        parts = re.split(r"[·.:]", raw, maxsplit=1)
        if len(parts) != 2 or not parts[0] or not parts[1]:
            return None
        key = f"{_normalize_axis_token(parts[0])}·{_normalize_axis_token(parts[1])}"
    else:
        key = raw
    for col in range(board.cols):
        for row in range(board.rows):
            coord = HoleCoord(col, row)
            if printed_hole_ref(coord, board) == key:
                return coord
    return None


def legend_run_spans(legend: AxisLegend, count: int) -> tuple[tuple[int, int], ...]:
    """The holes each run of ``legend`` prints on an axis ``count`` holes long, as (first,
    last) 0-indexed and inclusive; a run that starts past the end of the axis is left out
    and one that runs past it is cut there. What a guide line saying which printed label is
    which address walks along."""
    spans: list[tuple[int, int]] = []
    start = 0
    for first, last in legend.runs:
        _, low, high = _run_span(first, last, legend.letters)
        if start >= count:
            break
        end = min(count - 1, start + high - low)
        spans.append((start, end))
        start += high - low + 1
    return tuple(spans)


def legend_runs_text(runs: Sequence[tuple[str, str]]) -> str:
    """Runs as a person writes them, ``A–Z, A–P``; :func:`parse_legend_runs` reads it back."""
    return ", ".join(first if first == last else f"{first}–{last}" for first, last in runs)


def parse_legend_runs(
    text: str, letters: LegendLetters = "spreadsheet"
) -> tuple[tuple[str, str], ...]:
    """Read ``A-Z, A-P`` (or ``A–Z A–P``, any case, either dash) back into runs.

    A single label is a run of one. Raises ``ValueError`` with a sentence a person can act
    on, which is :func:`legend_problem`'s for anything that parses but cannot be printed.
    ``letters`` is how the legend counts past Z, because that decides what a run of letters
    means: ``AB-CC`` is a run in spreadsheet letters and none in doubled ones.
    """
    runs: list[tuple[str, str]] = []
    dashed = re.sub(r"\s*[-–—]\s*", "-", text.strip().upper())
    for piece in re.split(r"[,;\s]+", dashed):
        if not piece:
            continue
        first, _, last = piece.partition("-")
        if not first:
            raise ValueError(f'"{piece}" is not a run: it needs a first label, as in A-Z.')
        runs.append((first, last or first))
    if not runs:
        raise ValueError("A printed legend needs at least one run, such as A-Z or 1-60.")
    for first, last in runs:
        if (problem := _run_problem(first, last, letters)) is not None:
            raise ValueError(f"{first}–{last} cannot be printed: {problem}.")
    return tuple(runs)


def hole_ref_to_coord(ref: HoleRef) -> HoleCoord:
    """Parse a human-facing hole address back into a 0-indexed coordinate.

    Strict on purpose: this is the canonical decoder and its round-trip with
    :func:`coord_to_hole_ref` is a guarantee. Rejects "1A", "", "A0", "A-1", "A1.5"
    and lowercase input.
    """
    match = _HOLE_REF_PATTERN.match(ref) if isinstance(ref, str) else None
    if match is None:
        raise ValueError(
            f"Malformed hole reference: {ref!r}. Expected uppercase column letters "
            f'followed by a 1-indexed row number, e.g. "A1" or "AC12".'
        )
    return HoleCoord(col=_column_index(match.group(1)), row=int(match.group(2)) - 1)


def parse_hole(text: str, board: Board | None = None) -> HoleCoord:
    """Read a hole address somebody typed, in the language :func:`format_hole` writes.

    On a breadboard that is the board's own names and ONLY those, in either case ("E12" is
    "e12", "t+3" is "T+3"): everything this tool says about a breadboard is in them, and a
    grid address accepted beside them would make "A1" mean two different holes. On every
    other board it is :func:`hole_ref_to_coord`, in either case. Raises ValueError.
    """
    stripped = text.strip()
    if (
        board is not None
        and not has_breadboard_pattern(board)
        and board.labels is not None
        and board.labels.use_as_addresses
    ):
        upper = stripped.upper()
        if "/" in upper:
            head, _, tail = upper.rpartition("/")
            if tail in _LETTER_EDGES:
                beside_opt = _parse_printed_hole(head, board)
                edge = _LETTER_EDGES[tail]
                if beside_opt is None or not _on_edge(beside_opt, edge, board):
                    raise ValueError(
                        f"{text!r} names the place past the {edge} edge beside {head}, "
                        f"which is not a hole on that edge of this {board.cols}x{board.rows} board."
                    )
                return step_outside(beside_opt, edge)
        found_printed = _parse_printed_hole(stripped, board)
        if found_printed is not None:
            return found_printed
        sample = printed_hole_ref(HoleCoord(0, 0), board) or "A1"
        raise ValueError(
            f"{text!r} is not a hole on this board. Its holes use its printed numbering "
            f"(for example {sample!r})."
        )
    edge_ref = _EDGE_REF_PATTERN.match(stripped.upper())
    if edge_ref is not None and board is not None and not has_breadboard_pattern(board):
        beside = hole_ref_to_coord(edge_ref.group(1))
        edge = _LETTER_EDGES[edge_ref.group(2)]
        if not is_inside_board(beside, board) or not _on_edge(beside, edge, board):
            raise ValueError(
                f"{text!r} names the place past the {edge} edge beside {edge_ref.group(1)}, "
                f"which is not a hole on that edge of this {board.cols}x{board.rows} board."
            )
        return step_outside(beside, edge)
    if board is not None and has_breadboard_pattern(board):
        for spelling in (stripped, stripped.lower(), stripped.upper()):
            found = parse_hole_name(board, spelling)
            if found is not None:
                return found
        raise ValueError(
            f"{text!r} is not a hole on this breadboard. Its holes are named as it prints "
            f"them: a row letter a-j and a column, like 'e12', or a rail and the column "
            f"beside it, like 'T+12' or 'B-3'."
        )
    return hole_ref_to_coord(stripped.upper())


def format_hole(c: HoleCoord, board: Board | None = None) -> str:
    """Name a hole for a message, without ever raising.

    :func:`coord_to_hole_ref` is strict because its round-trip is a guarantee, so it
    rejects negative coordinates. But the code that most needs to name a hole is the
    code reporting that something is in the wrong place, and an off-board component
    sits at a negative column by definition — a strict encoder there means the checker
    crashes on exactly the violation it exists to report.

    Use ``coord_to_hole_ref`` when the value must round-trip, ``format_hole`` whenever
    the result goes into a message for a human.

    THE BOARD IS PASSED BECAUSE A BREADBOARD PRINTS ITS OWN ADDRESSES: "e12", the row
    letter and the column, and "T+12" on a rail (``breadboard.hole_name``). A message, a
    guide step or a tooltip about a breadboard names the hole the builder can read off the
    plastic, so every caller that has a board passes it; on every other board the answer
    is exactly what it always was, which is why no golden moved. A breadboard position with
    no hole has no printed name and is called by its column.
    """
    if board is not None and has_breadboard_pattern(board):
        name = hole_name(board, c)
        if name is not None:
            return name
        if 0 <= c.col < board.cols and 0 <= c.row < board.rows:
            return f"column {c.col + 1} (no hole)"
    elif board is not None and board.labels is not None and board.labels.use_as_addresses:
        if (printed_ref := printed_hole_ref(c, board)) is not None:
            return printed_ref
        if (outside := edge_beside(c, board)) is not None:
            beside_ref = printed_hole_ref(outside[0], board)
            if beside_ref is not None:
                return f"{beside_ref}/{_EDGE_LETTERS[outside[1]]}"
    elif board is not None and (outside := edge_beside(c, board)) is not None:
        # One step past the grid beside an outermost hole, where an outside finger stands:
        # "A7/L", which parse_hole reads back. A breadboard keeps its own words above.
        beside, edge = outside
        return f"{coord_to_hole_ref(beside)}/{_EDGE_LETTERS[edge]}"
    try:
        return coord_to_hole_ref(c)
    except ValueError:
        return f"(col {c.col}, row {c.row})"


def step_outside(hole: HoleCoord, edge: BoardEdge) -> HoleCoord:
    """The place one step past ``edge`` from ``hole``: where an outside finger beside an
    outermost hole stands, as a coordinate (col -1, col cols, row -1 or row rows)."""
    if edge == "left":
        return HoleCoord(hole.col - 1, hole.row)
    if edge == "right":
        return HoleCoord(hole.col + 1, hole.row)
    if edge == "top":
        return HoleCoord(hole.col, hole.row - 1)
    return HoleCoord(hole.col, hole.row + 1)


def edge_beside(c: HoleCoord, board: Board) -> tuple[HoleCoord, BoardEdge] | None:
    """The outermost hole a place one step past the grid is beside, and which edge it is
    past -- or None for a hole on the grid, a corner, or anything further out."""
    in_cols = 0 <= c.col < board.cols
    in_rows = 0 <= c.row < board.rows
    if in_rows and c.col == -1:
        return HoleCoord(0, c.row), "left"
    if in_rows and c.col == board.cols:
        return HoleCoord(board.cols - 1, c.row), "right"
    if in_cols and c.row == -1:
        return HoleCoord(c.col, 0), "top"
    if in_cols and c.row == board.rows:
        return HoleCoord(c.col, board.rows - 1), "bottom"
    return None


def _on_edge(hole: HoleCoord, edge: BoardEdge, board: Board) -> bool:
    if edge == "left":
        return hole.col == 0
    if edge == "right":
        return hole.col == board.cols - 1
    if edge == "top":
        return hole.row == 0
    return hole.row == board.rows - 1


# ---------------------------------------------------------------------------
# Keys
# ---------------------------------------------------------------------------


def hole_key(c: HoleCoord) -> str:
    """Stable string key for dict/set use.

    The comma makes the encoding unambiguous for any pair of integers, since an
    integer's decimal form never contains one.
    """
    return f"{c.col},{c.row}"


# ---------------------------------------------------------------------------
# Millimetre geometry
# ---------------------------------------------------------------------------


def hole_to_mm(c: HoleCoord, board: Board) -> Point2:
    """Physical centre of a hole, in board-space millimetres.

    Hole {0,0} sits at the origin; x grows with col (rightward), y grows with row
    (downward), spaced by ``board.pitch``.
    """
    return Point2(c.col * board.pitch, c.row * board.pitch)


def is_inside_board(c: HoleCoord, board: Board) -> bool:
    return 0 <= c.col < board.cols and 0 <= c.row < board.rows


@dataclass(frozen=True, slots=True)
class RectMm:
    x: Mm
    y: Mm
    width: Mm
    height: Mm


#: What a board is sold under when nobody has said: FR-4 under a green mask with its pads
#: tinned, which is every cheap double-sided board; phenolic with no mask and its copper
#: bare, which is every cheap single-sided one. These are the looks the window drew for
#: each material before a board could say otherwise, so a board that says nothing still
#: looks exactly as it did.
DEFAULT_MASK: dict[BoardMaterial, BoardMask] = {"FR4": "green", "FR2": "none", "FR1": "none"}
DEFAULT_FINISH: dict[BoardMaterial, BoardFinish] = {
    "FR4": "hasl",
    "FR2": "bare-copper",
    "FR1": "bare-copper",
}


def board_mask(board: Board) -> BoardMask:
    """The board's solder mask: the one it says, or the one its material is sold under."""
    return board.mask if board.mask is not None else DEFAULT_MASK[board.material]


def board_finish(board: Board) -> BoardFinish:
    """The pads' finish: the one the board says, or its material's."""
    return board.finish if board.finish is not None else DEFAULT_FINISH[board.material]


def board_size_mm(board: Board) -> tuple[Mm, Mm]:
    """Physical size of the board in mm.

    THE CONVENTION, defined here once and nowhere else: the substrate extends half a
    pitch beyond the outermost hole centres on every side. So the hole centres span
    ``(cols - 1) * pitch`` while the board measures ``cols * pitch``. A 60-column board
    at 2.54 mm pitch is 152.4 mm wide, which is how perfboard is actually sold and cut.

    ``board.border_x_mm`` / ``border_y_mm`` widen that, for boards cut with a printed
    border round the grid. They are added here and nowhere else, which is what keeps a
    bordered board's substrate, printout and 3D solid the same size as each other.

    Must not be recomputed anywhere else. The 1:1-scale printable sheet, the 3D
    substrate and the 2D renderer have to agree to the last tenth of a millimetre,
    because the user tapes the printout onto the physical board.
    """
    return (
        board.cols * board.pitch + 2 * board.border_x_mm,
        board.rows * board.pitch + 2 * board.border_y_mm,
    )


def hole_span_mm(board: Board) -> tuple[Mm, Mm]:
    """Distance from the FIRST hole centre to the LAST: ``(cols - 1) * pitch``.

    This is NOT :func:`board_size_mm`, and confusing the two is a real hazard. Use this
    wherever holes must map onto holes — above all when mirroring the board to show the
    solder side, where the reflection ``x -> hole_span - x`` has to land hole 0 exactly
    on hole ``cols-1``. Reflecting about the physical board size instead shifts the
    whole grid by half a pitch, and the user solders the board backwards without the
    view ever looking obviously wrong.

    Rule of thumb: holes and routing use ``hole_span_mm``; substrate, printing and 3D
    use ``board_size_mm``.
    """
    return max(0, board.cols - 1) * board.pitch, max(0, board.rows - 1) * board.pitch


def board_edge_margin_mm(board: Board, axis: PadAxis = "horizontal") -> Mm:
    """How much substrate sits outside the outermost hole centres, on one axis.

    Half a pitch plus whatever border the board was cut with. This is the strip a printed
    legend has to fit inside, and the distance an edge-connector finger has to cross to
    reach the edge, so both ask this rather than assuming half a pitch.

    ``horizontal`` is the margin at the LEFT and RIGHT edges (the one a row number printed
    down the side has to fit inside); ``vertical`` is the margin at the top and bottom.
    They differ on a real board -- see the note on ``Board.border_x_mm``.
    """
    border = board.border_x_mm if axis == "horizontal" else board.border_y_mm
    return board.pitch / 2 + border


def board_outline_mm(board: Board) -> RectMm:
    """Board outline as a rect in the same mm space as :func:`hole_to_mm`."""
    width, height = board_size_mm(board)
    return RectMm(
        -board_edge_margin_mm(board, "horizontal"),
        -board_edge_margin_mm(board, "vertical"),
        width,
        height,
    )


# ---------------------------------------------------------------------------
# What stands past the edge of the substrate
# ---------------------------------------------------------------------------

#: How far a part's body may reach past the edge of the substrate before it is said to
#: hang over it. Not zero, and the reason is measured rather than cautious: laid on the
#: outermost row, a DO-41 diode's 2.7 mm barrel reaches 0.08 mm past the board -- nothing
#: anybody could see, on a board sheared to roughly that tolerance anyway, and a warning
#: about it would teach the user to stop reading the rule. Every part that genuinely hangs
#: over clears it by a margin: a tactile switch 0.46 mm, a 3 mm LED's flange 0.63, a
#: TO-220's tab 2.01, a TO-92's back 1.37, a 5 mm electrolytic 1.23, a screw terminal's
#: front 3.33. Three bodies sized to their datasheet MAXIMA reach just past it and are
#: reported: a DIP-18's ends 0.26 mm, a TO-92's flat 0.29 and a DIP-28's ends 0.32. It sits
#: just under ``FINGER_BORE_CLEARANCE_MM``, the smallest gap these boards are made with.
#:
#: ONE number for two consumers: ``drc`` reports a body past it and ``placer`` prices one,
#: both through :func:`hangs_over_edge`. A tolerance on one side only would let the
#: optimiser leave a part a tenth of a millimetre over the edge that DRC then names.
BODY_OVERHANG_TOLERANCE_MM: Mm = 0.25


@dataclass(frozen=True, slots=True)
class SubstrateEdges:
    """The substrate's four outer edges, in the millimetre frame the holes are in."""

    min_x: Mm
    max_x: Mm
    min_y: Mm
    max_y: Mm


def substrate_edges_mm(board: Board) -> SubstrateEdges:
    """Where the board stops, per side: half a pitch past the outermost hole centres plus
    any printed border, which is :func:`board_edge_margin_mm`'s answer and nobody else's.

    Written in the frame the holes are in (hole 0 at 0.0) and with exactly the arithmetic
    ``placer`` has always used for its edge term, so moving that onto this function changed
    no float the annealer compares. What must not happen is two callers deriving the far
    edge two ways: ``-margin + width`` and ``(n - 1) * pitch + margin`` are one number on
    paper and can differ in the last place, which on a part packed against the edge is the
    difference between a finding and none.
    """
    margin_x = board_edge_margin_mm(board, "horizontal")
    margin_y = board_edge_margin_mm(board, "vertical")
    return SubstrateEdges(
        min_x=-margin_x,
        max_x=(board.cols - 1) * board.pitch + margin_x,
        min_y=-margin_y,
        max_y=(board.rows - 1) * board.pitch + margin_y,
    )


def turned_box(
    box: tuple[float, float, float, float], rotation: Rotation, mirrored: bool
) -> tuple[float, float, float, float]:
    """A local ``(min_x, max_x, min_y, max_y)`` box after a component's transform.

    Exact, not a bound: a part turns only by a multiple of 90 degrees, so a box stays a box
    and its corners land on the new one's. Through :func:`transform_offset`, so the body is
    turned by the same rule as the pins it stands on.
    """
    min_x, max_x, min_y, max_y = box
    corners = [
        transform_offset(x, y, rotation, mirrored) for x in (min_x, max_x) for y in (min_y, max_y)
    ]
    xs = [x for x, _ in corners]
    ys = [y for _, y in corners]
    return min(xs), max(xs), min(ys), max(ys)


def edge_overhangs_mm(
    min_x: float, max_x: float, min_y: float, max_y: float, edges: SubstrateEdges
) -> tuple[Mm, Mm, Mm, Mm]:
    """How far a board-space box reaches past each edge: ``(left, right, top, bottom)``.

    Negative on a side the box stays inside. Rows grow downward, so ``top`` is row 1's
    edge -- the side drawn at the top of the screen on the component face.
    """
    return (
        edges.min_x - min_x,
        max_x - edges.max_x,
        edges.min_y - min_y,
        max_y - edges.max_y,
    )


def hangs_over_edge(overhang_mm: float) -> bool:
    """Whether a body reaching ``overhang_mm`` past an edge hangs over it.

    Strict, like the overlap test: a body reaching exactly the tolerance does not. A pin
    header's moulding is one pitch wide per row and lands flush on the edge, and flush is
    the case the strictness is for.
    """
    return overhang_mm > BODY_OVERHANG_TOLERANCE_MM


# ---------------------------------------------------------------------------
# In front of a wire entry
# ---------------------------------------------------------------------------
#
# ``footprints.entry_corridor`` says where a terminal's wires need clear board; these say
# what is in the way and which way it faces. ``drc`` and ``placer`` both read them, in
# board millimetres, for the reason every other shared predicate in this module exists: an
# optimiser that clears an entry by a different measure from the one the checker uses
# leaves a board the checker then names.

type EdgeSide = Literal["left", "right", "top", "bottom"]


def entry_blocked_by(
    corridor: tuple[float, float, float, float], body: tuple[float, float, float, float]
) -> bool:
    """Whether a body stands in a wire entry's corridor, both as board-space boxes.

    Strict on both axes, like the courtyard overlap: a body that only touches the
    corridor's side -- the next terminal along, butted against this one -- is beside the
    entry, not in front of it.
    """
    dx = min(corridor[1], body[1]) - max(corridor[0], body[0])
    dy = min(corridor[3], body[3]) - max(corridor[2], body[2])
    return dx > 0 and dy > 0


# ---------------------------------------------------------------------------
# Bodies a clearance apart
# ---------------------------------------------------------------------------
#
# How rule 1 and the placer judge two parts when the document asks for a body clearance
# (``PerfDocument.body_clearance_mm``) instead of their courtyards: by their real bodies
# placed on the board -- round where ``footprints.body_is_round`` says so, their box
# otherwise -- and by each one's pins against the other's body. One predicate for both,
# for the reason the courtyard test is one.


def _circle_in(box: tuple[float, float, float, float]) -> tuple[float, float, float]:
    """The centre and radius of the circle a round body's (square) box was drawn round."""
    return (box[0] + box[1]) / 2, (box[2] + box[3]) / 2, (box[1] - box[0]) / 2


def body_gap_mm(
    a: tuple[float, float, float, float],
    a_round: bool,
    b: tuple[float, float, float, float],
    b_round: bool,
) -> float:
    """The clear distance between two placed bodies, in mm: 0 where they touch, negative
    where they overlap.

    Between the nearest points, so at a corner it is the diagonal: a box clipping the corner
    of a can is as far from it as the can really is, which is the case the courtyard rule
    had to get exact for the same parts. Symmetric to the last bit -- the placer asks a pair
    either way round and DRC one way.
    """
    if a_round and b_round:
        ax, ay, ar = _circle_in(a)
        bx, by, br = _circle_in(b)
        return math.hypot(ax - bx, ay - by) - (ar + br)
    if a_round or b_round:
        circle, box = (a, b) if a_round else (b, a)
        cx, cy, r = _circle_in(circle)
        dx = max(box[0] - cx, 0.0, cx - box[1])
        dy = max(box[2] - cy, 0.0, cy - box[3])
        return math.hypot(dx, dy) - r
    gap_x = max(a[0] - b[1], b[0] - a[1])
    gap_y = max(a[2] - b[3], b[2] - a[3])
    if gap_x > 0 and gap_y > 0:
        return math.hypot(gap_x, gap_y)
    return max(gap_x, gap_y)


def point_under_body(
    x: float, y: float, body: tuple[float, float, float, float], round_body: bool
) -> bool:
    """Whether a point -- a pin's hole -- is strictly inside a placed body."""
    if round_body:
        cx, cy, r = _circle_in(body)
        return math.hypot(x - cx, y - cy) < r
    return body[0] < x < body[1] and body[2] < y < body[3]


def bodies_clash(
    a: tuple[float, float, float, float],
    a_round: bool,
    a_pins: Iterable[tuple[float, float]],
    b: tuple[float, float, float, float],
    b_round: bool,
    b_pins: Iterable[tuple[float, float]],
    clearance: Mm,
) -> bool:
    """Whether two placed parts are in each other's way under a body clearance.

    Their bodies closer than ``clearance`` -- strictly, so bodies exactly that far apart are
    clear, as touching courtyards are -- or a pin of either under the other's body. The pins
    are the half of the courtyard a body clearance would otherwise drop: the courtyard's
    margin round each pin is what kept a lead out from under the part next to it.
    """
    return (
        body_gap_mm(a, a_round, b, b_round) < clearance
        or any(point_under_body(x, y, b, b_round) for x, y in a_pins)
        or any(point_under_body(x, y, a, a_round) for x, y in b_pins)
    )


# ---------------------------------------------------------------------------
# Under a raised module
# ---------------------------------------------------------------------------
#
# ``footprints.raised_board`` says where a module's board is held up and how much room is
# under it; these say whether a part fits there. ``drc`` and ``placer`` both read them, in
# board millimetres, for the reason the entry predicates above are shared.


#: Two bodies this little into one another touch, and touching is not overlapping. Where two of them
#: meet edge to edge, the rounding in a hole's millimetres put them a hair into each other in one
#: place on the board and a hair apart in the next.
TOUCHING_MM = 1e-6


def boxes_overlap(
    a: tuple[float, float, float, float], b: tuple[float, float, float, float]
) -> bool:
    """Whether two board-space ``(min_x, max_x, min_y, max_y)`` boxes share any area.
    Strict, like the courtyard overlap: touching is not overlapping."""
    return min(a[1], b[1]) - max(a[0], b[0]) > TOUCHING_MM and min(a[3], b[3]) - max(a[2], b[2]) > TOUCHING_MM


def fits_under_raised_board(
    body: tuple[float, float, float, float],
    height: Mm,
    headroom: Mm,
    headers: Iterable[tuple[float, float, float, float]],
) -> bool:
    """Whether a part fits under a module's raised board: no taller than the room under it,
    and standing on none of its header mouldings, all as board-space boxes.

    What lets the two courtyards overlap without the parts meeting -- the module's board is
    in the air, so a low part is under it rather than in it. A part on a moulding is in it,
    however low, because the moulding stands the whole seat tall.
    """
    return height <= headroom and not any(boxes_overlap(body, header) for header in headers)


def stands_under_raised_board(
    body: tuple[float, float, float, float],
    height: Mm,
    board: tuple[float, float, float, float],
    headroom: Mm,
    headers: Iterable[tuple[float, float, float, float]],
) -> bool:
    """Whether a part fits under a module's raised board AND the board is over it.

    A part beside the board, inside only its courtyard's margin, fits there as well, and
    nothing covers it -- so it is no finding at all, where this one is out of reach once the
    module is on.
    """
    return boxes_overlap(body, board) and fits_under_raised_board(body, height, headroom, headers)


def entry_side(direction: tuple[float, float]) -> EdgeSide:
    """Which board edge a board-space direction points at. Rows grow downward, so -y is
    ``top`` -- row 1's edge, the side drawn at the top of the screen on the component face."""
    dx, dy = direction
    if abs(dx) >= abs(dy):
        return "right" if dx > 0 else "left"
    return "bottom" if dy > 0 else "top"


#: How many holes of board a terminal's body may leave between itself and an edge and still
#: count as standing ON that edge (``entry_faces_away``). Two, not one: on the first real
#: board a terminal came to rest 2.8 mm from the left edge -- one hole and a sliver --
#: facing into the board, which anybody looking at it calls "on the left edge", and at one
#: pitch the rule missed it by 0.3 mm. ``drc`` and ``placer`` both read it through
#: :func:`on_edge_reach_mm`, so they cannot disagree about where the edge ends.
ON_EDGE_PITCHES: float = 2.0


def on_edge_reach_mm(pitch: Mm) -> Mm:
    """How close to an edge counts as on it, for a board of this pitch."""
    return ON_EDGE_PITCHES * pitch


def edges_touched(
    body: tuple[float, float, float, float], edges: SubstrateEdges, reach: Mm
) -> tuple[EdgeSide, ...]:
    """The board edges a board-space body box stands within ``reach`` of, in
    ``(left, right, top, bottom)`` order. A part in a corner is on two."""
    gaps = (
        ("left", body[0] - edges.min_x),
        ("right", edges.max_x - body[1]),
        ("top", body[2] - edges.min_y),
        ("bottom", edges.max_y - body[3]),
    )
    return tuple(side for side, gap in gaps if gap <= reach)  # type: ignore[misc]


#: Ties between two equally near edges go to the first of these: an order, not a preference.
_LEAD_EXIT_ORDER: tuple[EdgeSide, ...] = ("top", "bottom", "left", "right")

#: Board-space direction (columns, rows) of each edge, rows growing downward.
EDGE_DIRECTIONS: dict[EdgeSide, tuple[int, int]] = {
    "left": (-1, 0),
    "right": (1, 0),
    "top": (0, -1),
    "bottom": (0, 1),
}


def flying_lead_side(holes: Sequence[HoleCoord], board: Board) -> EdgeSide:
    """The edge a part's flying leads leave the board over: the one nearest their pads.

    Derived from WHERE the pads are, never from which way the part is turned. A row of pads
    reversed end for end is the same row, and a wire bends whichever way it is pulled, so
    there is no mouth here to face anywhere -- what decides the way the wires go is where
    the panel is, and the nearest edge is the only thing this board knows about that. The
    guide names it and both views draw the wires leaving over it, from this one answer.
    """
    if not holes:
        return _LEAD_EXIT_ORDER[0]
    xs = [hole.col * board.pitch for hole in holes]
    ys = [hole.row * board.pitch for hole in holes]
    centre_x = (min(xs) + max(xs)) / 2
    centre_y = (min(ys) + max(ys)) / 2
    edges = substrate_edges_mm(board)
    gaps: dict[EdgeSide, float] = {
        "top": centre_y - edges.min_y,
        "bottom": edges.max_y - centre_y,
        "left": centre_x - edges.min_x,
        "right": edges.max_x - centre_x,
    }
    return min(_LEAD_EXIT_ORDER, key=lambda side: gaps[side])


#: How far apart two flying leads are laid when one would otherwise lie on top of the other:
#: a 1.1 mm jacket and half a millimetre of board between them, which also clears the pad a
#: wire from further back passes beside (half of a 1.9 mm pad plus half a jacket is 1.5).
FLYING_LEAD_LANE_MM: Mm = 1.6

#: Where the marker on a flying lead sits -- the "RV1·2" a harness wire carries in a sleeve:
#: centred this far past the edge it leaves over, in both views, so it labels the wire at the
#: one place every wire of a part passes and nothing on the board is under it.
FLYING_LEAD_MARKER_MM: Mm = 2.0


def flying_lead_routes(
    component: ComponentInstance, footprint: Footprint, board: Board, beyond_mm: Mm
) -> tuple[tuple[str, tuple[Point2, ...]], ...]:
    """Where each of a part off the board's wires runs, seen from above, pin by pin.

    From its pad straight to the edge :func:`flying_lead_side` names and ``beyond_mm`` past
    it, in board millimetres (the frame :func:`hole_to_mm` uses). ONE answer for the plan
    view, which both views draw -- the 2D wire and the 3D tube are the same wire, and a
    wire that left the board at one place on screen and another in 3D would be a drawing
    of two harnesses.

    A row of pads running towards its edge would lay every wire over the ones nearer the
    edge, and from above they are one line: somebody counting wires against the cut list
    sees two where there are three. So a wire with pads ahead of it in its line steps
    sideways ``FLYING_LEAD_LANE_MM`` for each, at 45 degrees out of its pad, and runs beside
    them instead -- as wires dressed into a harness lie.
    """
    holes = all_pin_holes(component, footprint)
    side = flying_lead_side([at for _pin, at in holes], board)
    d_col, d_row = EDGE_DIRECTIONS[side]
    # Across the run, a quarter turn from it: which side the lanes open to is an order, not
    # a preference, so it is the same for every part.
    p_col, p_row = -d_row, d_col
    edges = substrate_edges_mm(board)
    pads = [(pin.number, at.col * board.pitch, at.row * board.pitch) for pin, at in holes]

    def along(x: float, y: float) -> float:
        return x * d_col + y * d_row

    def across(x: float, y: float) -> float:
        return x * p_col + y * p_row

    routes: list[tuple[str, tuple[Point2, ...]]] = []
    for number, x, y in pads:
        ahead = sum(
            1
            for _other, ox, oy in pads
            if abs(across(ox, oy) - across(x, y)) < 1e-6 and along(ox, oy) > along(x, y) + 1e-6
        )
        lane = ahead * FLYING_LEAD_LANE_MM
        points = [Point2(x, y)]
        if lane:
            x, y = x + p_col * lane + d_col * lane, y + p_row * lane + d_row * lane
            points.append(Point2(x, y))
        if side == "left":
            edge = Point2(edges.min_x, y)
        elif side == "right":
            edge = Point2(edges.max_x, y)
        elif side == "top":
            edge = Point2(x, edges.min_y)
        else:
            edge = Point2(x, edges.max_y)
        points.append(edge)
        points.append(Point2(edge.x + d_col * beyond_mm, edge.y + d_row * beyond_mm))
        routes.append((number, tuple(points)))
    return tuple(routes)


def entry_faces_away(
    body: tuple[float, float, float, float],
    direction: tuple[float, float],
    edges: SubstrateEdges,
    reach: Mm,
) -> tuple[EdgeSide, ...]:
    """The edges a terminal stands on while its mouth faces none of them, or ``()``.

    THE OTHER HALF OF A WIRE ENTRY, and the half ``entry_run_mm`` only prefers. A terminal
    in the middle of a board can face anywhere -- nothing says where its cable comes from.
    One standing ON an edge has been put there for the one reason a terminal goes to an
    edge, which is that its wires arrive from outside the board; facing into the board
    from there, every one of those wires has to double back across it. On the first real
    board laid out with the placer, four terminals of six stood on an edge facing in, and
    nothing said so, because a mouth over clear board is not blocked.

    ``reach`` is how close the body must come to count as on the edge; ``drc`` and
    ``placer`` both pass :func:`on_edge_reach_mm`, so they are asking the same question. A part in
    a corner that faces either of its two edges is fine.
    """
    touched = edges_touched(body, edges, reach)
    if not touched or entry_side(direction) in touched:
        return ()
    return touched


def entry_run_mm(
    corridor: tuple[float, float, float, float],
    direction: tuple[float, float],
    edges: SubstrateEdges,
) -> Mm:
    """How much board lies between a wire entry and the edge it faces, in mm.

    Measured from the corridor's NEAR side, which is the terminal's own face: zero for a
    terminal whose mouth is at the edge, the whole width of the board for one whose mouth
    faces across it. A preference, not a rule -- a cable can cross a board -- which is why
    only ``placer`` prices it and ``drc`` says nothing.
    """
    side = entry_side(direction)
    if side == "right":
        return max(0.0, edges.max_x - corridor[0])
    if side == "left":
        return max(0.0, corridor[1] - edges.min_x)
    if side == "bottom":
        return max(0.0, edges.max_y - corridor[2])
    return max(0.0, corridor[3] - edges.min_y)


# ---------------------------------------------------------------------------
# Copper: how big a pad is, and how close the next one's copper comes
# ---------------------------------------------------------------------------


def pad_extent_mm(board: Board) -> tuple[Mm, Mm]:
    """One pad's size as (across columns, across rows), in mm.

    A round pad is its diameter both ways. An oblong pad is ``pad_length`` along
    ``pad_axis`` and ``pad_diameter`` across it — so on a vertical-oblong board the pads
    nearly touch down a column while staying comfortably apart along a row.

    A missing ``pad_length`` on an oblong board falls back to the diameter (i.e. round)
    rather than raising: this is called from paint paths and from DRC, and a hand-edited
    file that omits the length must still draw and still be checkable. ``board.set``
    refuses that combination, so it cannot arrive from the editor.
    """
    if board.pad_shape != "oblong" or board.pad_length is None:
        return board.pad_diameter, board.pad_diameter
    long_axis = max(board.pad_length, board.pad_diameter)
    if board.pad_axis == "horizontal":
        return long_axis, board.pad_diameter
    return board.pad_diameter, long_axis


def pad_edge_gap_mm(board: Board, axis: PadAxis) -> Mm:
    """Copper-to-copper gap between two neighbouring PADS, along one axis.

    "horizontal" is the gap to the neighbour one column away, "vertical" one row away.
    On a round-pad board the two are equal and this is the familiar ~0.6 mm figure that
    R5' is about; on an oblong-pad board they differ, and which one applies depends on
    which way the trace is running. See :func:`copper_gap_mm` for the question DRC
    actually asks, which also accounts for edge-connector fingers.
    """
    extent_x, extent_y = pad_extent_mm(board)
    return max(0.0, board.pitch - (extent_x if axis == "horizontal" else extent_y))


def neighbour_axis(a: HoleCoord, b: HoleCoord) -> PadAxis:
    """Which axis separates two holes. Rows apart counts as vertical."""
    return "vertical" if a.row != b.row else "horizontal"


def pad_rect_mm(board: Board, hole: HoleCoord) -> RectMm:
    """The bounding rect of one ordinary pad's copper.

    An oblong pad is a stadium rather than a rectangle, but its bounding box touches the
    true outline exactly on the centre lines — which is where an orthogonal neighbour
    sits — so measuring gaps off the box is exact for the only question anyone asks of
    it, and much cheaper than the real thing.
    """
    centre = hole_to_mm(hole, board)
    extent_x, extent_y = pad_extent_mm(board)
    return RectMm(centre.x - extent_x / 2, centre.y - extent_y / 2, extent_x, extent_y)


def copper_rect_mm(doc: PerfDocument, hole: HoleCoord) -> RectMm:
    """The copper at one hole: its pad, or the connector finger that replaced it.

    A finger is NOT centred on its hole — it reaches out to the board edge — which is
    why gaps are measured between rects rather than by subtracting extents from the
    pitch.
    """
    connector = edge_connector_at(doc, hole)
    if connector is not None:
        return edge_finger_rect(connector, hole, doc.board)
    return pad_rect_mm(doc.board, hole)


def copper_gap_mm(doc: PerfDocument, a: HoleCoord, b: HoleCoord) -> Mm:
    """Edge-to-edge gap between the copper at two orthogonally adjacent holes.

    This is the number R5' is about — how far a blob of solder has to travel to bridge
    two nets — and it is not one number per board. It varies with the pad shape, with
    which way the neighbour lies, and with whether either hole has been widened into a
    connector finger. Clamped at zero: copper that already overlaps has no gap, and a
    negative one would read as a comfortable clearance in a message.
    """
    rect_a = copper_rect_mm(doc, a)
    rect_b = copper_rect_mm(doc, b)
    if neighbour_axis(a, b) == "horizontal":
        gap = max(rect_a.x, rect_b.x) - min(rect_a.x + rect_a.width, rect_b.x + rect_b.width)
    else:
        gap = max(rect_a.y, rect_b.y) - min(rect_a.y + rect_a.height, rect_b.y + rect_b.height)
    return max(0.0, gap)


# ---------------------------------------------------------------------------
# Mounting holes
# ---------------------------------------------------------------------------


def holes_without_grid_pad(doc: PerfDocument, side: BoardSide) -> frozenset[str]:
    """Holes where the ordinary grid pad must NOT be drawn on this face.

    Two quite different reasons, answered together because a renderer only wants one
    question answered: a mounting bore has removed the copper, or an edge-connector
    finger IS the pad here and drawing a round one underneath makes the finger look like
    something laid on top of the board rather than part of it.

    Face-sensitive for the second reason only. A connector on the far face leaves this
    one with its ordinary round pad, which is exactly what the board has.
    """
    without = set(consumed_holes(doc))
    for connector in doc.edge_connectors:
        # A finger outside the grid replaces no pad: the grid's stays as it is beside it.
        if connector.face not in ("both", side) or connector.outside:
            continue
        for hole in edge_connector_holes(connector, doc.board):
            without.add(hole_key(hole))
    return frozenset(without)


def undrilled_holes(doc: PerfDocument) -> frozenset[str]:
    """Grid positions that are NOT drilled, as :func:`hole_key` strings.

    An edge-connector finger is a solid contact. It has no bore: there is nothing to put
    a lead through, which is the difference between a finger and a pad and is why a
    finger is soldered to from the surface. The renderers were drilling straight through
    them because the grid drills every position it has, so the strip came out looking
    like an ordinary row of pads that happened to be long.

    Not face-sensitive, unlike :func:`holes_without_grid_pad`: a hole either goes through
    the board or it does not, whichever side the copper is on.
    """
    if not doc.edge_connectors:
        return frozenset()
    return frozenset(
        hole_key(hole)
        for connector in doc.edge_connectors
        # An outside finger is drilled nowhere, and leaves the grid's hole beside it drilled.
        if not connector.outside
        for hole in edge_connector_holes(connector, doc.board)
    )


def unusable_holes(doc: PerfDocument) -> frozenset[str]:
    """Every hole nothing can be soldered into, as :func:`hole_key` strings.

    The union of the two things DRC reports as ERRORS rather than warnings, because both
    describe a board that cannot work rather than one that probably will not: a mounting
    bore has destroyed the pad (:func:`consumed_holes`), or an edge-connector finger is
    solid copper with no bore at all (:func:`undrilled_holes`).

    ONE FUNCTION BECAUSE IT HAS THREE CONSUMERS AND THEY ARE NOT ALLOWED TO DISAGREE.
    ``drc.py`` reports a pin or a run on one of these; ``placer.py`` must not put a pin
    there and ``router.py`` must not solder there. Both planners used to do exactly that,
    and it showed the moment the examples were moved onto the boards suppliers actually
    sell: a 6 x 8 cm board comes with a finger strip down two of its edges, the placer put
    a terminal block on it because a board edge is where a terminal block belongs, and DRC
    then called the result five errors. A planner that produces what the checker rejects
    is a planner nobody can use -- the same rule ``jumper-under-body`` already holds the
    router to.

    A CUT track is deliberately not here. A cut destroys the copper and leaves the hole,
    so a lead still fits; what it would be soldered to is nothing, which is
    ``cut-track-conflict`` and a different question with a different answer.

    The third member is a breadboard's positions with NO HOLE at all
    (:func:`holeless_positions`): the channel down the middle, the gaps beside the rails,
    the column a rail leaves out every six. Nothing can go in those for the plainest
    reason there is.
    """
    return consumed_holes(doc) | undrilled_holes(doc) | holeless_positions(doc.board)


@cache
def holeless_positions(board: Board) -> frozenset[str]:
    """The grid positions a breadboard has no hole at, as :func:`hole_key` strings; empty
    on every other board. See ``breadboard.missing_holes``.

    Remembered per board, because the planners ask it of every candidate and it walks
    every position; a board is frozen, so the same board always has the same answer.
    """
    return frozenset(hole_key(hole) for hole in missing_holes(board))


def mounting_hole_centre_mm(hole_mount: MountingHole, board: Board) -> Point2:
    """Where the bore actually is, in board-space mm.

    Its hole address plus its offset. Everything that asks where a mounting hole is goes
    through here: the offset is what lets a corner hole sit in the border, and a caller
    that used ``hole_to_mm(mount.at)`` directly would put it back on the grid and report
    pads destroyed that are perfectly intact.
    """
    centre = hole_to_mm(hole_mount.at, board)
    return Point2(centre.x + hole_mount.offset_x_mm, centre.y + hole_mount.offset_y_mm)


def board_note_centre_mm(note: BoardNote, board: Board) -> Point2:
    """Where a label's text is centred, in board-space mm: its hole plus its offset --
    the same address a mounting hole has, and for the same reason."""
    centre = hole_to_mm(note.at, board)
    return Point2(centre.x + note.offset_x_mm, centre.y + note.offset_y_mm)


def board_note_anchor(x_mm: float, y_mm: float, board: Board) -> tuple[HoleCoord, float, float]:
    """A board-space point as a label addresses it: the nearest hole on the grid, and how
    far from its centre, to a hundredth of a millimetre. A point out in the border takes
    the nearest edge hole and a larger offset, which is how a label sits beside the grid."""
    col = min(max(round(x_mm / board.pitch), 0), board.cols - 1)
    row = min(max(round(y_mm / board.pitch), 0), board.rows - 1)
    return (
        HoleCoord(col, row),
        round(x_mm - col * board.pitch, 2),
        round(y_mm - row * board.pitch, 2),
    )


def mounting_bore_consumes(hole_mount: MountingHole, hole: HoleCoord, board: Board) -> bool:
    """Whether a mounting bore destroys the copper at ``hole``.

    A screw hole is far wider than a pad, so it takes out more than the hole it is drilled
    on. An M3 clearance bore (3.2 mm) centred on a 2.54 mm grid reaches 1.6 mm out, and
    the neighbouring pad's near edge is only 2.54 - 0.95 = 1.59 mm away — so the four
    orthogonal neighbours lose their copper too, while the diagonals (3.59 mm away)
    survive. That is a genuine property of the board and not a safety margin, which is
    why the test is a plain overlap of bore against pad rather than a tunable clearance.
    """
    centre = mounting_hole_centre_mm(hole_mount, board)
    pad = hole_to_mm(hole, board)
    extent_x, extent_y = pad_extent_mm(board)
    # Against the pad's inscribed radius: the smaller half-extent, so an oblong pad is
    # not reported as consumed on the strength of a corner the bore never reaches.
    reach = hole_mount.diameter / 2 + min(extent_x, extent_y) / 2
    return math.hypot(pad.x - centre.x, pad.y - centre.y) < reach


def consumed_holes(doc: PerfDocument) -> frozenset[str]:
    """Every hole whose pad a mounting bore has destroyed, as :func:`hole_key` strings.

    Computed once and passed around rather than re-derived per hole: the renderer asks
    this of every hole on the board on every paint.
    """
    return _holes_near_bores(doc, mounting_bore_consumes)


def holes_in_bores(doc: PerfDocument) -> frozenset[str]:
    """Every hole a mounting bore has opened into itself, as :func:`hole_key` strings.

    Fewer than :func:`consumed_holes`: an M3 bore on the grid takes the copper of the four
    holes beside it and leaves the holes, 0.4 mm of board away. Nothing can be soldered in
    them, and they are still there to be seen -- both views drew solid board in their place.
    """
    return _holes_near_bores(doc, _bore_opens)


def _bore_opens(mount: MountingHole, hole: HoleCoord, board: Board) -> bool:
    centre, at = mounting_hole_centre_mm(mount, board), hole_to_mm(hole, board)
    return math.hypot(at.x - centre.x, at.y - centre.y) < (mount.diameter + board.drill_diameter) / 2


def _holes_near_bores(
    doc: PerfDocument, taken: Callable[[MountingHole, HoleCoord, Board], bool]
) -> frozenset[str]:
    if not doc.mounting_holes:
        return frozenset()
    found: set[str] = set()
    for mount in doc.mounting_holes:
        # Only the immediate neighbourhood can be reached, so this stays O(mounting
        # holes) rather than O(holes) -- 3 pitches is comfortably past any plausible bore.
        span = int((mount.diameter + abs(mount.offset_x_mm) + abs(mount.offset_y_mm)) / doc.board.pitch) + 2
        col, row = mount.at.col, mount.at.row
        for near_col in range(max(0, col - span), min(doc.board.cols, col + span + 1)):
            for near_row in range(max(0, row - span), min(doc.board.rows, row + span + 1)):
                hole = HoleCoord(near_col, near_row)
                if taken(mount, hole, doc.board):
                    found.add(hole_key(hole))
    return frozenset(found)


def _surviving_outside_fingers(
    board: Board, connector: EdgeConnector, mounts: tuple[MountingHole, ...]
) -> list[HoleCoord]:
    return [
        hole
        for hole in edge_connector_holes(connector, board)
        if not any(
            _bore_touches_rect(mount, edge_finger_rect(connector, hole, board), board)
            for mount in mounts
        )
    ]


def surviving_finger_holes(doc: PerfDocument, connector: EdgeConnector) -> list[HoleCoord]:
    """The fingers of one connector that still have copper on them.

    A mounting bore takes the copper wherever it is drilled, and a finger is copper. It
    was being drilled straight through and drawn intact anyway, so a 3.2 mm hole sat on
    top of a contact that the board no longer has -- in both views, because both asked
    ``edge_connector_holes`` for the fingers and nothing about the bores.

    One answer for both renderers, and the same one ``consumed_holes`` gives for a round
    pad: a bore does not distinguish between the two shapes of copper it destroys.
    """
    if connector.outside:
        # Not on a grid hole, so asked of the bores' geometry: a finger the corner screw's
        # bore cuts into is a finger the board does not have.
        return _surviving_outside_fingers(doc.board, connector, doc.mounting_holes)
    gone = consumed_holes(doc)
    return [
        hole
        for hole in edge_connector_holes(connector, doc.board)
        if hole_key(hole) not in gone
    ]


#: How close printed ink may come to a drilled edge. Board houses keep the legend off the
#: hole itself; a letter half eaten by a bore is worse than no letter.
LEGEND_BORE_CLEARANCE_MM: Mm = 0.25


#: A printed character's advance as a share of its height, for the legend's capitals and
#: figures: generous (a W runs about 0.9, a 1 about 0.5). What a bore has to clear is the
#: INK, not the slot a label may grow to -- asked with the 0.9-pitch slot, the A beside a
#: corner screw in the border was left off a board that prints it there.
LEGEND_GLYPH_ADVANCE = 0.72


def legend_ink_width_mm(text: str, height: Mm, slot: Mm) -> Mm:
    """How wide a printed legend label's ink is, at most its ``slot``."""
    return min(slot, len(text) * height * LEGEND_GLYPH_ADVANCE)


#: The longest line a board is printed with. A maker's name and a web address fit; a
#: paragraph is not silkscreen.
BOARD_TEXT_MAX_CHARS = 40
#: How much of the bare strip a printed line may stand in: the rest is the gap to the pads
#: on one side and to the edge on the other.
BOARD_TEXT_STRIP_SHARE = 0.8


def board_text_problem(board: Board) -> str | None:
    """Why ``board.printed`` cannot be printed, or None. One sentence for both places that
    ask -- ``board.set`` refuses the board and a file carrying it does not load."""
    for line in board.printed:
        if not line.text.strip():
            return "A printed line needs some text."
        if len(line.text) > BOARD_TEXT_MAX_CHARS:
            return (
                f"A printed line is at most {BOARD_TEXT_MAX_CHARS} characters; "
                f"{line.text[:20]!r}... has {len(line.text)}."
            )
        if not 0.0 <= line.along <= 1.0:
            return f"{line.text!r} is placed {line.along:g} along its edge, outside 0 to 1."
        if not 0.0 < line.height_mm <= 5.0:
            return f"{line.text!r} is {line.height_mm:g} mm tall; a printed line is over 0 and at most 5 mm."
    return None


def board_text_placement(doc: PerfDocument, line: BoardText) -> tuple[Point2, Mm, Mm, float]:
    """(centre, width, height, turn in degrees) of one printed line, in board millimetres
    with y growing DOWN like every position here, its box already turned.

    In the strip of bare substrate along its edge -- the strip the legend is printed in,
    asked of the DOCUMENT for the same reason (``legend_band_mm``: an edge strip of fingers
    leaves only what it leaves) -- and centred across it, measured in from the board edge.
    """
    board = doc.board
    axis = edge_axis(line.edge)
    centre, strip = legend_band_mm(doc, line.edge)
    margin = board_edge_margin_mm(board, axis)
    height = max(0.0, min(line.height_mm, strip * BOARD_TEXT_STRIP_SHARE))
    width = len(line.text) * height * LEGEND_GLYPH_ADVANCE
    span_w, span_h = hole_span_mm(board)
    outline = board_outline_mm(board)
    if line.edge in ("top", "bottom"):
        x = outline.x + outline.width * line.along
        y = -(margin - centre) if line.edge == "top" else span_h + margin - centre
        return Point2(x, y), width, height, 0.0
    y = outline.y + outline.height * line.along
    if line.edge == "left":
        return Point2(-(margin - centre), y), height, width, -90.0
    return Point2(span_w + margin - centre, y), height, width, 90.0


def _boxes_meet(a: Point2, aw: Mm, ah: Mm, b: Point2, bw: Mm, bh: Mm) -> bool:
    return abs(a.x - b.x) * 2 < aw + bw and abs(a.y - b.y) * 2 < ah + bh


def printed_label_is_clear(
    doc: PerfDocument, centre: Point2, width: Mm, height: Mm
) -> bool:
    """Whether a printed label at this spot survives the holes drilled through it.

    Ink goes ON the substrate, and a mounting bore takes the substrate away -- so a label
    under one is not faint, it is absent, and a real board simply leaves that letter off.
    Both renderers ask this, because a legend that agreed with the board in 2D and not in
    3D is the sort of disagreement this pair keeps producing.

    ``centre`` is in board millimetres with y growing DOWN, like every other position in
    this module; ``width`` and ``height`` are the label's own box, already turned if the
    label is.
    """
    for mount in doc.mounting_holes:
        bore = mounting_hole_centre_mm(mount, doc.board)
        # Nearest point of the label's box to the bore's centre.
        near_x = min(max(bore.x, centre.x - width / 2), centre.x + width / 2)
        near_y = min(max(bore.y, centre.y - height / 2), centre.y + height / 2)
        reach = mount.diameter / 2 + LEGEND_BORE_CLEARANCE_MM
        if math.hypot(near_x - bore.x, near_y - bore.y) < reach:
            return False
    # Nor where the board's own printed line is: two inks are not printed over each other,
    # and of the two it is the address that a board leaves off.
    for line in doc.board.printed:
        at, line_w, line_h, _turn = board_text_placement(doc, line)
        if _boxes_meet(centre, width, height, at, line_w, line_h):
            return False
    return True


def mounting_head_covers(hole_mount: MountingHole, point: Point2, board: Board) -> bool:
    """Whether a screw head or washer would sit over this point on the component side."""
    centre = mounting_hole_centre_mm(hole_mount, board)
    return math.hypot(point.x - centre.x, point.y - centre.y) < hole_mount.head_diameter / 2


def mounting_head_covers_run(hole_mount: MountingHole, path: Sequence[HoleCoord], board: Board) -> bool:
    """Whether a wire laid along ``path`` would lie under a screw head, its ends included.

    THE verdict for a wire, as :func:`mounting_head_covers_box` is for a part: ``drc`` reports
    by it and the planners lay wires round the screw by it.
    """
    return _path_reaches(mounting_hole_centre_mm(hole_mount, board), hole_mount.head_diameter / 2, path, board)


def mounting_bore_crosses_run(hole_mount: MountingHole, path: Sequence[HoleCoord], board: Board) -> bool:
    """Whether a wire laid along ``path`` would lie across the bore itself, where the screw goes."""
    return _path_reaches(mounting_hole_centre_mm(hole_mount, board), hole_mount.diameter / 2, path, board)


def _path_reaches(centre: Point2, radius: float, path: Sequence[HoleCoord], board: Board) -> bool:
    for start, stop in pairwise(path):
        a, b = hole_to_mm(start, board), hole_to_mm(stop, board)
        if (min(a.x, b.x) - centre.x >= radius or centre.x - max(a.x, b.x) >= radius
                or min(a.y, b.y) - centre.y >= radius or centre.y - max(a.y, b.y) >= radius):
            continue
        dx, dy = b.x - a.x, b.y - a.y
        length = dx * dx + dy * dy
        along = min(max(((centre.x - a.x) * dx + (centre.y - a.y) * dy) / length, 0.0), 1.0) if length else 0.0
        if math.hypot(a.x + along * dx - centre.x, a.y + along * dy - centre.y) < radius:
            return True
    return False


def holes_under_heads(doc: PerfDocument) -> frozenset[HoleCoord]:
    """Every hole a screw head would cover."""
    found: set[HoleCoord] = set()
    for mount in doc.mounting_holes:
        centre, reach = mounting_hole_centre_mm(mount, doc.board), mount.head_diameter / 2
        pitch = doc.board.pitch
        for col in range(max(0, math.floor((centre.x - reach) / pitch)), min(doc.board.cols, math.ceil((centre.x + reach) / pitch) + 1)):
            for row in range(max(0, math.floor((centre.y - reach) / pitch)), min(doc.board.rows, math.ceil((centre.y + reach) / pitch) + 1)):
                hole = HoleCoord(col, row)
                if mounting_head_covers(mount, hole_to_mm(hole, doc.board), doc.board):
                    found.add(hole)
    return frozenset(found)


def mounting_head_nearest(
    hole_mount: MountingHole, box: tuple[float, float, float, float], board: Board
) -> Point2:
    """The point of a board-space box ``(min_x, max_x, min_y, max_y)`` nearest the screw.

    Nearest to where the screw IS -- :func:`mounting_hole_centre_mm`, offset included. DRC
    used to clamp towards ``hole_to_mm(mount.at)`` and then measure the distance to the
    offset centre, which are the same point only while the offset is zero: a corner hole
    moved into the border would have been judged from a point it is not at.
    """
    centre = mounting_hole_centre_mm(hole_mount, board)
    return Point2(min(max(centre.x, box[0]), box[1]), min(max(centre.y, box[2]), box[3]))


def mounting_head_covers_box(
    hole_mount: MountingHole, box: tuple[float, float, float, float], board: Board
) -> bool:
    """Whether a screw head would sit over any of a board-space box.

    THE verdict for a part under a screw head. ``drc`` asks it of a courtyard to report
    ``mounting-hole-clearance`` and ``placer`` asks it of the same courtyard to keep parts
    out from under the heads, so a board the annealer hands back clear is one the checker
    agrees is clear.
    """
    return mounting_head_covers(hole_mount, mounting_head_nearest(hole_mount, box, board), board)


def mounting_head_reach_mm(
    hole_mount: MountingHole, box: tuple[float, float, float, float], board: Board
) -> float:
    """How far a screw head reaches past the nearest point of a box, mm; not above zero
    when it does not reach it. The placer's GRADIENT -- how far a part has to move to be
    clear -- and never the verdict, which is :func:`mounting_head_covers_box`."""
    centre = mounting_hole_centre_mm(hole_mount, board)
    near = mounting_head_nearest(hole_mount, box, board)
    return hole_mount.head_diameter / 2 - math.hypot(near.x - centre.x, near.y - centre.y)


def box_centre_distance_mm(
    a: tuple[float, float, float, float], b: tuple[float, float, float, float]
) -> float:
    """Distance between the centres of two board-space boxes ``(min_x, max_x, min_y, max_y)``.

    What ``heat-proximity`` measures, in exactly the arithmetic DRC always used: each centre
    from the box's own two absolute edges. ``placer`` reads it too, for its count of hot
    pairs, rather than adding the anchor to a relative centre -- the two can disagree in the
    last place, and a count on a threshold is exactly where the last place matters.
    """
    return math.hypot((a[0] + a[1]) / 2 - (b[0] + b[1]) / 2, (a[2] + a[3]) / 2 - (b[2] + b[3]) / 2)


# ---------------------------------------------------------------------------
# Edge connectors
# ---------------------------------------------------------------------------


def edge_connector_holes(connector: EdgeConnector, board: Board) -> list[HoleCoord]:
    """The holes a connector's fingers sit on, in run order, clipped to the board."""
    holes: list[HoleCoord] = []
    for step in range(max(0, connector.count)):
        index = connector.start + step
        if connector.edge == "top":
            hole = HoleCoord(index, 0)
        elif connector.edge == "bottom":
            hole = HoleCoord(index, board.rows - 1)
        elif connector.edge == "left":
            hole = HoleCoord(0, index)
        else:
            hole = HoleCoord(board.cols - 1, index)
        if is_inside_board(hole, board):
            holes.append(hole)
    return holes


def edge_connector_at(doc: PerfDocument, hole: HoleCoord) -> EdgeConnector | None:
    """The connector whose finger covers this hole, if any. Never an outside one: it stands
    beside the hole, which keeps its own pad."""
    for connector in doc.edge_connectors:
        if connector.outside:
            continue
        if any(h == hole for h in edge_connector_holes(connector, doc.board)):
            return connector
    return None


def legend_strip_mm(doc: PerfDocument, axis: PadAxis) -> Mm:
    """Bare substrate a printed legend has on one axis, after the copper takes its share.

    Usually the margin less half a pad. But on an edge carrying connector fingers the
    copper reaches much further out, and what is left is only whatever inset those
    fingers were given — which is exactly the strip the row numbers are printed in on a
    real board. Returning the margin there instead would print the numbers underneath the
    fingers.
    """
    board = doc.board
    margin = board_edge_margin_mm(board, axis)
    extent_x, extent_y = pad_extent_mm(board)
    free = margin - (extent_x if axis == "horizontal" else extent_y) / 2
    for connector in doc.edge_connectors:
        if edge_axis(connector.edge) != axis:
            continue
        free = min(free, max(0.0, connector.inset_mm))
    return max(0.0, free)


def legend_band_mm(doc: PerfDocument, edge: BoardEdge) -> tuple[Mm, Mm]:
    """(centre, width) of the bare band along one edge that print goes in, its centre
    measured in from the board edge.

    The strip between the outermost pads and the edge -- less what an edge strip takes of
    it. A strip ON the holes leaves only its inset (``legend_strip_mm``). A strip OUTSIDE the
    grid leaves two bands, its inset outside it and the gap between it and the pads, and the
    print goes in the WIDER: that is where the green boards print their row numbers, small,
    between the grid and the strip. Per EDGE, where ``legend_strip_mm`` is per axis, because
    a strip along one edge says nothing about the room along the other.
    """
    board = doc.board
    axis = edge_axis(edge)
    extent_x, extent_y = pad_extent_mm(board)
    free = max(
        0.0,
        board_edge_margin_mm(board, axis) - (extent_x if axis == "horizontal" else extent_y) / 2,
    )
    band = (free / 2, free)
    for connector in doc.edge_connectors:
        if connector.edge != edge:
            continue
        inset = max(0.0, connector.inset_mm)
        outer = min(free, inset)
        here = (outer / 2, outer)
        if connector.outside:
            room = max(0.0, outside_finger_room_mm(board, edge, inset))
            length = room if connector.finger_length is None else min(room, max(0.0, connector.finger_length))
            inner = free - inset - length
            if inner > outer:
                here = (inset + length + inner / 2, inner)
        if here[1] < band[1]:
            band = here
    return band


@dataclass(frozen=True, slots=True)
class LegendLayout:
    """Where a board's printed legend goes: one answer for the 2D board, the 3D board and
    the 1:1 print, which used to work it out each for itself.

    In board millimetres with y growing DOWN: the y of the letters' centres on each edge
    they are printed along, the x of the numbers' on each edge they are printed down, and
    one cap height for the lot -- the narrowest of those bands allows it.
    """

    height: Mm
    column_ys: tuple[Mm, ...]
    row_xs: tuple[Mm, ...]


#: The tallest a legend is printed (a real board prints it around 1.2 mm), and the share of
#: its band a character may take.
LEGEND_MAX_HEIGHT_MM: Mm = 1.15
LEGEND_BAND_SHARE = 0.6


def legend_layout(doc: PerfDocument, labels: BoardLabels) -> LegendLayout:
    board = doc.board
    span_w, span_h = hole_span_mm(board)
    margin_x = board_edge_margin_mm(board, "horizontal")
    margin_y = board_edge_margin_mm(board, "vertical")
    letter_edges, number_edges = legend_edges(labels)
    widths: list[Mm] = []
    column_ys: list[Mm] = []
    for edge in letter_edges:
        centre, width = legend_band_mm(doc, edge)
        widths.append(width)
        column_ys.append(-(margin_y - centre) if edge == "top" else span_h + margin_y - centre)
    row_xs: list[Mm] = []
    for edge in number_edges:
        centre, width = legend_band_mm(doc, edge)
        widths.append(width)
        row_xs.append(-(margin_x - centre) if edge == "left" else span_w + margin_x - centre)
    height = min(LEGEND_MAX_HEIGHT_MM, min(widths, default=0.0) * LEGEND_BAND_SHARE)
    return LegendLayout(height, tuple(column_ys), tuple(row_xs))


def edge_axis(edge: BoardEdge) -> PadAxis:
    """Which margin an edge is measured across: left/right cross the horizontal one."""
    return "horizontal" if edge in ("left", "right") else "vertical"


def default_finger_length_mm(board: Board, edge: BoardEdge = "bottom") -> Mm:
    """How far a finger should reach in from the edge when it is not told.

    Enough to swallow its own hole and half a pitch beyond — which puts its inner end
    clear of the next hole's pad, so a finger still covers exactly one hole. On a
    flush-cut board this is one pitch; on a bordered one it is a pitch plus that edge's
    border, and using the flush figure there would leave the finger short of its own hole.
    """
    return board_edge_margin_mm(board, edge_axis(edge)) + board.pitch / 2


#: How round a finger's corners are, as a share of its short side (``EdgeConnector.shape``):
#: a softened rectangle, a stadium (half the short side, so the ends are semicircles), or
#: nearly square. One table, so the 2D board and the 3D one round a finger alike.
FINGER_CORNER: dict[FingerShape, float] = {"rounded": 0.25, "stadium": 0.5, "square": 0.06}


def finger_corner_radius_mm(connector: EdgeConnector, rect: RectMm) -> Mm:
    """The corner radius of one finger whose copper is ``rect`` (``edge_finger_rect``)."""
    return min(rect.width, rect.height) * FINGER_CORNER[connector.shape]


def edge_finger_rect(connector: EdgeConnector, hole: HoleCoord, board: Board) -> RectMm:
    """One finger's copper: from the board edge inward, centred on its hole across the run.

    Measured from the EDGE rather than from the hole centre, because that is what the
    finger is for — reaching the edge is the whole point — and because the outermost hole
    sits only half a pitch in, so an inward-measured length would have to be negative to
    describe anything useful.
    """
    outline = board_outline_mm(board)
    centre = hole_to_mm(hole, board)
    inset = max(0.0, connector.inset_mm)
    if connector.outside:
        return _outside_finger_rect(connector, centre, outline, inset, board)
    length = max(
        0.0,
        (
            connector.finger_length
            if connector.finger_length is not None
            else default_finger_length_mm(board, connector.edge)
        )
        - inset,
    )
    half_width = max(0.0, connector.finger_width) / 2
    if connector.edge == "top":
        return RectMm(centre.x - half_width, outline.y + inset, 2 * half_width, length)
    if connector.edge == "bottom":
        bottom = outline.y + outline.height - inset
        return RectMm(centre.x - half_width, bottom - length, 2 * half_width, length)
    if connector.edge == "left":
        return RectMm(outline.x + inset, centre.y - half_width, length, 2 * half_width)
    right = outline.x + outline.width - inset
    return RectMm(right - length, centre.y - half_width, length, 2 * half_width)


#: Bare substrate between an outside finger and the outermost row's pad beside it: the
#: smallest gap these boards are made with, the one a corner bore keeps from a finger.
OUTSIDE_FINGER_GAP_MM: Mm = 0.3
#: The shortest outside finger worth the name: under this a flush-cut board's sliver of
#: border (0.02 mm on a 1.9 mm pad at 2.54 pitch) would pass for room.
OUTSIDE_FINGER_MIN_MM: Mm = 0.5


def outside_finger_room_mm(board: Board, edge: BoardEdge, inset: Mm = 0.0) -> Mm:
    """How long an outside finger on this edge can be: from the board edge, less its inset,
    to ``OUTSIDE_FINGER_GAP_MM`` short of the outermost row's pad. Zero or less on a board
    whose border has no room for one."""
    extent_x, extent_y = pad_extent_mm(board)
    half = (extent_x if edge in ("left", "right") else extent_y) / 2
    return board_edge_margin_mm(board, edge_axis(edge)) - half - OUTSIDE_FINGER_GAP_MM - inset


def _outside_finger_rect(
    connector: EdgeConnector, centre: Point2, outline: RectMm, inset: Mm, board: Board
) -> RectMm:
    """An outside finger: in the border beside its hole, from the board edge (less its inset)
    inward, stopping ``OUTSIDE_FINGER_GAP_MM`` short of the hole's pad -- or as long as it was
    asked to be, if shorter."""
    room = max(0.0, outside_finger_room_mm(board, connector.edge, inset))
    length = room if connector.finger_length is None else min(room, max(0.0, connector.finger_length))
    half_width = max(0.0, connector.finger_width) / 2
    if connector.edge == "top":
        return RectMm(centre.x - half_width, outline.y + inset, 2 * half_width, length)
    if connector.edge == "bottom":
        bottom = outline.y + outline.height - inset
        return RectMm(centre.x - half_width, bottom - length, 2 * half_width, length)
    if connector.edge == "left":
        return RectMm(outline.x + inset, centre.y - half_width, length, 2 * half_width)
    right = outline.x + outline.width - inset
    return RectMm(right - length, centre.y - half_width, length, 2 * half_width)


# ---------------------------------------------------------------------------
# Rails: solder along the outside fingers
#
# An outside finger is a CELL, a place one step past the grid, and not an object a rail is
# made of: a rail is an ordinary solder run laid along the cells, and the run from a cell to
# the hole beside it is the bridge. See "A rail is solder on the fingers" in
# docs/ARCHITECTURE.md.
# ---------------------------------------------------------------------------


#: What holds to a finger: solder. A finger has no hole, so a wire has nothing to go
#: through and nothing to be soldered in.
RAIL_KINDS: frozenset[ConductorKind] = frozenset({"solder-trace", "solder-trace-wired"})


@dataclass(frozen=True, slots=True)
class FingerCell:
    """One outside finger as a place on the grid: ``cell`` is one step past ``beside``,
    the outermost hole the finger stands beside, on ``connector``'s edge."""

    cell: HoleCoord
    beside: HoleCoord
    connector: EdgeConnector


def finger_cells(doc: PerfDocument) -> dict[str, FingerCell]:
    """Every place solder may lie off the grid, keyed by ``hole_key``: each outside finger
    a bore has not taken, at the place one step past the hole it stands beside.

    The cell is an ADDRESS, not a position. ``hole_to_mm`` of it is one pitch past the
    grid, and the finger is wherever its strip was made: on the 5 x 7 cm double-sided board
    that point is on the copper, on the 6 x 8 cm it is in the gap between the copper and the
    pad, on the 9 x 15 cm 4 mm short of the copper. Anything that DRAWS solder on a finger
    draws it at :func:`finger_cell_mm`. A board of joined holes -- stripboard, a breadboard
    of either kind -- has no cells: its pattern decides what is joined, not solder."""
    if not doc.edge_connectors:
        return {}
    return dict(_finger_cells(doc.board, doc.edge_connectors, doc.mounting_holes))


@functools.lru_cache(maxsize=64)
def _finger_cells(
    board: Board,
    connectors: tuple[EdgeConnector, ...],
    mounts: tuple[MountingHole, ...],
) -> dict[str, FingerCell]:
    """:func:`finger_cells`, remembered: auto-wire asks for them once per connection it lays,
    of a board that does not change while it does. The dict is shared; the caller copies it."""
    if board.type == "stripboard" or has_breadboard_pattern(board):
        return {}
    cells: dict[str, FingerCell] = {}
    for connector in connectors:
        if not connector.outside:
            continue
        for beside in _surviving_outside_fingers(board, connector, mounts):
            rect = edge_finger_rect(connector, beside, board)
            if rect.width <= 0 or rect.height <= 0:
                continue
            cell = step_outside(beside, connector.edge)
            cells.setdefault(hole_key(cell), FingerCell(cell, beside, connector))
    return cells


def strip_cells(doc: PerfDocument, connector_id: str) -> tuple[FingerCell, ...]:
    """One outside strip's cells in order along its edge (top to bottom, left to right):
    what a rail on it can start, end and be bridged at. A finger a mounting bore took is not
    among them, and a strip that is not outside -- or a board of joined holes -- has none."""
    return tuple(
        sorted(
            (c for c in finger_cells(doc).values() if c.connector.id == connector_id),
            key=lambda c: (c.cell.col, c.cell.row),
        )
    )


def finger_cell_mm(cell: FingerCell, board: Board) -> Point2:
    """Where solder on a finger is: the middle of its copper (``edge_finger_rect``), which is
    where a renderer puts a cell that ``hole_to_mm`` would put in the border."""
    rect = edge_finger_rect(cell.connector, cell.beside, board)
    return Point2(rect.x + rect.width / 2, rect.y + rect.height / 2)


def path_point_mm(hole: HoleCoord, board: Board, cells: Mapping[str, FingerCell]) -> Point2:
    """Where a renderer draws one point of a conductor's path: on the finger's copper for a
    cell (:func:`finger_cell_mm`), at the hole's centre (:func:`hole_to_mm`) for every other.

    ``cells`` is :func:`finger_cells` of the document, computed once per build and handed
    to whatever draws, because a finger is the document's edge connector and not the
    board's: the board alone cannot say where one is. With no cells -- every board without
    an outside strip -- this is exactly ``hole_to_mm``."""
    cell = cells.get(hole_key(hole)) if cells else None
    if cell is not None:
        return finger_cell_mm(cell, board)
    return hole_to_mm(hole, board)


#: The widest bare gap plain solder is laid across. A 2.54 mm grid of 1.6-1.9 mm pads
#: leaves 0.6-0.9 mm, which every solder trace on a perfboard spans, and so does the gap
#: between two stock fingers; past a millimetre a bridge is a blob that cracks, and the
#: joint is a wire -- a lead offcut -- soldered at both ends.
PLAIN_SOLDER_SPAN_MM: Mm = 1.0


def bridge_gap_mm(cell: FingerCell, board: Board) -> Mm:
    """Bare substrate between a finger's copper and the pad of the hole beside it: what a
    bridge from the one to the other is laid across. 1.4 mm on the 5 x 7 cm double-sided
    board, 5.9 mm on the 9 x 15 cm."""
    rect = edge_finger_rect(cell.connector, cell.beside, board)
    centre = hole_to_mm(cell.beside, board)
    extent_x, extent_y = pad_extent_mm(board)
    edge = cell.connector.edge
    if edge == "left":
        return (centre.x - extent_x / 2) - (rect.x + rect.width)
    if edge == "right":
        return rect.x - (centre.x + extent_x / 2)
    if edge == "top":
        return (centre.y - extent_y / 2) - (rect.y + rect.height)
    return rect.y - (centre.y + extent_y / 2)


def bridge_needs_spine(cell: FingerCell, board: Board) -> bool:
    """Whether a bridge onto this finger has to be a wired solder trace."""
    return bridge_gap_mm(cell, board) > PLAIN_SOLDER_SPAN_MM


def finger_holds(cell: FingerCell, kind: ConductorKind, side: BoardSide) -> bool:
    """Whether a conductor of this kind on this face may lie on the finger: solder, on a
    face the finger has copper on."""
    return kind in RAIL_KINDS and cell.connector.face in ("both", side)


# ---------------------------------------------------------------------------
# Corner holes, and the clearance round them
#
# What a stock board IS -- its grid, strips, holes and legend -- is ``boardfamily.py``'s;
# what is here is the geometry it asks: where a bore of a size goes in a corner, and how
# much board a strip and a bore keep between them.
# ---------------------------------------------------------------------------


#: An M2 clearance hole, which is what fits in these boards' corners.
CORNER_HOLE_MM: Mm = 2.2
#: Substrate a finger strip leaves between itself and a corner bore.
#:
#: Not merely "does not overlap". Trimming to first contact left the 5 x 7 preset with
#: 0.01 mm of board between the copper and the drill and the 4 x 6 with 0.09 mm, which is
#: not clearance -- a hole drilled that close to the edge of a pad in paper phenolic
#: breaks out into it. 0.3 mm is the smallest gap these boards are made with.
FINGER_BORE_CLEARANCE_MM: Mm = 0.3


def _bore_touches_rect(mount: MountingHole, rect: RectMm, board: Board) -> bool:
    centre = mounting_hole_centre_mm(mount, board)
    near_x = min(max(centre.x, rect.x), rect.x + rect.width)
    near_y = min(max(centre.y, rect.y), rect.y + rect.height)
    return (
        math.hypot(centre.x - near_x, centre.y - near_y)
        < mount.diameter / 2 + FINGER_BORE_CLEARANCE_MM
    )


#: How much board must be left between a screw hole and the edge nearest it.
#:
#: Under this the bore is a notch rather than a hole: the web tears out the first time the
#: screw is done up. It is a real limit and not a taste -- putting the hole on the corner
#: position leaves 0.31 mm on the 20 x 30 board, whose printed border is 0.14 mm wide,
#: and 0.88 mm on the 7 x 9.
CORNER_HOLE_WEB_MM: Mm = 1.0


def corner_hole_inset(margin: Mm, pitch: Mm, radius: Mm) -> int:
    """How many grid positions in from the edge a corner screw has to start.

    Zero on any board whose border can take the bore, which is most of them; one on the
    tight ones, where the screw sits on the second position in and the board still has
    something to hold it.
    """
    steps = 0
    while margin + steps * pitch - radius < CORNER_HOLE_WEB_MM:
        steps += 1
    return steps


def _border_corner_bores(board: Board, radius: Mm) -> tuple[tuple[HoleCoord, Mm, Mm], ...] | None:
    """(the corner hole, offset x, offset y) for a bore in each corner of the BORDER, or None
    where the border cannot hold one clear of the corner pad.

    The bore's centre is ``CORNER_HOLE_WEB_MM`` plus its radius in from BOTH edges -- the web
    the screw needs on each side, which is what the first try at this ignored, pushing the
    hole into the border by one offset on both axes and leaving 0.20 mm of board on one of
    them. It has to clear the corner pad by ``FINGER_BORE_CLEARANCE_MM``, the smallest gap
    these boards are made with; the pads farther in are farther away.
    """
    reach = CORNER_HOLE_WEB_MM + radius
    margin_x = board_edge_margin_mm(board, "horizontal")
    margin_y = board_edge_margin_mm(board, "vertical")
    pad_radius = max(pad_extent_mm(board)) / 2
    bores: list[tuple[HoleCoord, Mm, Mm]] = []
    for row, sy in ((0, -1), (board.rows - 1, 1)):
        for col, sx in ((0, -1), (board.cols - 1, 1)):
            dx = sx * (margin_x - reach)
            dy = sy * (margin_y - reach)
            if math.hypot(dx, dy) - pad_radius - radius < FINGER_BORE_CLEARANCE_MM:
                return None
            bores.append((HoleCoord(col, row), round(dx, 4), round(dy, 4)))
    return tuple(bores)


def corner_mounting_holes(
    board: Board, diameter: Mm, head_diameter: Mm
) -> tuple[MountingHole, ...]:
    """A screw hole of this size in each corner of ``board``: in the border where it holds
    one, else at the corner position -- the rule ``preset_mounting_holes`` states, for any
    bore, which is what a board family asks it of."""
    radius = diameter / 2
    in_border = _border_corner_bores(board, radius)
    if in_border is not None:
        return tuple(
            MountingHole(
                id=f"mh-{index + 1}",
                at=at,
                offset_x_mm=dx,
                offset_y_mm=dy,
                diameter=diameter,
                head_diameter=head_diameter,
            )
            for index, (at, dx, dy) in enumerate(in_border)
        )
    inset_x = corner_hole_inset(board_edge_margin_mm(board, "horizontal"), board.pitch, radius)
    inset_y = corner_hole_inset(board_edge_margin_mm(board, "vertical"), board.pitch, radius)
    near_x, far_x = inset_x, board.cols - 1 - inset_x
    near_y, far_y = inset_y, board.rows - 1 - inset_y
    corners = (
        HoleCoord(near_x, near_y),
        HoleCoord(far_x, near_y),
        HoleCoord(near_x, far_y),
        HoleCoord(far_x, far_y),
    )
    return tuple(
        MountingHole(
            id=f"mh-{index + 1}",
            at=at,
            diameter=diameter,
            head_diameter=head_diameter,
        )
        for index, at in enumerate(corners)
    )


# ---------------------------------------------------------------------------
# Neighbours
# ---------------------------------------------------------------------------


def neighbors4(c: HoleCoord, board: Board) -> list[HoleCoord]:
    """Orthogonal neighbours in deterministic compass order N, E, S, W, clipped."""
    candidates = (
        HoleCoord(c.col, c.row - 1),
        HoleCoord(c.col + 1, c.row),
        HoleCoord(c.col, c.row + 1),
        HoleCoord(c.col - 1, c.row),
    )
    return [n for n in candidates if is_inside_board(n, board)]


def neighbors8(c: HoleCoord, board: Board) -> list[HoleCoord]:
    """The 4 orthogonal directions first, then the 4 diagonals, clipped to the board."""
    candidates = (
        HoleCoord(c.col, c.row - 1),
        HoleCoord(c.col + 1, c.row),
        HoleCoord(c.col, c.row + 1),
        HoleCoord(c.col - 1, c.row),
        HoleCoord(c.col + 1, c.row - 1),
        HoleCoord(c.col + 1, c.row + 1),
        HoleCoord(c.col - 1, c.row + 1),
        HoleCoord(c.col - 1, c.row - 1),
    )
    return [n for n in candidates if is_inside_board(n, board)]


# ---------------------------------------------------------------------------
# Courtyards: whether two parts are in each other's way
# ---------------------------------------------------------------------------
#
# Two consumers, and they must never disagree: `drc.component-body-overlap` reports the
# pair, and `placer` refuses to hand back a placement containing one. An optimiser that
# scores an overlap its own checker will not confirm separates parts for nothing; one
# that misses an overlap the checker reports hands over a board with an error in it.


def is_axis_aligned_box(points: Sequence[Point2]) -> bool:
    """Whether a polygon is a rectangle with its sides on the axes.

    Worth asking because the answer is yes for 53 of the 61 generated footprints, and
    because a part turns only by a multiple of 90 degrees -- so for those a bounding box
    is not an approximation of the courtyard, it IS the courtyard, and the cheap overlap
    test is the exact one. `footprints._circle_outline` is what makes the other 8
    different.
    """
    if len(points) != 4:
        return False
    return len({p.x for p in points}) == 2 and len({p.y for p in points}) == 2


def convex_polygons_overlap(a: Sequence[Point2], b: Sequence[Point2], touching_mm: Mm = TOUCHING_MM) -> bool:
    """Whether two convex polygons share any area, by separating axes.

    STRICT: two courtyards that touch exactly do not overlap, which is the same
    convention as the bounding-box test it refines (`a.min_x < b.max_x`, not `<=`) and
    the one both callers already used. Parts packed until their courtyards meet are
    correct wherever on the board they stand (:data:`TOUCHING_MM`).

    Only the edge normals of the two polygons are tested, which is the whole of the
    separating-axis theorem for CONVEX shapes and is why the caller must not pass a
    concave one. Every courtyard `footprints.py` generates is a rectangle or a regular
    24-gon, and `test_a_rectangular_courtyard_is_its_own_bounding_box` is what keeps that
    from drifting quietly.
    """
    for subject, other in ((a, b), (b, a)):
        count = len(subject)
        for index in range(count):
            here = subject[index]
            next_point = subject[(index + 1) % count]
            # The outward normal of this edge, unnormalised: scaling an axis cannot move
            # a projection across another, so there is nothing to be gained by dividing.
            axis_x, axis_y = -(next_point.y - here.y), next_point.x - here.x
            # The axis is as long as the edge, and so is what counts as touching along it.
            touching = touching_mm * math.hypot(axis_x, axis_y)
            subject_projections = [axis_x * p.x + axis_y * p.y for p in subject]
            other_projections = [axis_x * p.x + axis_y * p.y for p in other]
            # One axis they are apart on is all it takes.
            if max(subject_projections) - min(other_projections) <= touching:
                return False
            if max(other_projections) - min(subject_projections) <= touching:
                return False
    return True


# ---------------------------------------------------------------------------
# Distances and adjacency
# ---------------------------------------------------------------------------


def manhattan(a: HoleCoord, b: HoleCoord) -> int:
    return abs(a.col - b.col) + abs(a.row - b.row)


def chebyshev(a: HoleCoord, b: HoleCoord) -> int:
    return max(abs(a.col - b.col), abs(a.row - b.row))


def same_hole(a: HoleCoord, b: HoleCoord) -> bool:
    return a.col == b.col and a.row == b.row


def is_adjacent4(a: HoleCoord, b: HoleCoord) -> bool:
    return manhattan(a, b) == 1


def is_adjacent8(a: HoleCoord, b: HoleCoord) -> bool:
    return chebyshev(a, b) == 1


# ---------------------------------------------------------------------------
# Path validation and measurement
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class OrthogonalChainResult:
    ok: bool
    index: int = 0
    reason: str = ""


def validate_orthogonal_chain(path: tuple[HoleCoord, ...]) -> OrthogonalChainResult:
    """Validate the solder-trace path invariant.

    Consecutive holes must be 4-neighbours, since solder cannot reliably span a
    diagonal gap. Also rejects paths shorter than 2 and paths revisiting a hole.

    Adjacency is checked BEFORE the revisit check, which matters: a path like
    A1 -> B1 -> A1 is orthogonally valid at every step and must be caught as a revisit,
    not misreported as a bad step.
    """
    if len(path) < 2:
        return OrthogonalChainResult(
            ok=False, index=0, reason=f"A trace path must contain at least 2 holes (got {len(path)})."
        )

    seen = {hole_key(path[0])}
    for i in range(1, len(path)):
        prev, cur = path[i - 1], path[i]
        if not is_adjacent4(prev, cur):
            return OrthogonalChainResult(
                ok=False,
                index=i,
                reason=(
                    f"Hole at index {i} ({hole_key(cur)}) is not 4-adjacent (orthogonal) to the "
                    f"previous hole ({hole_key(prev)}); solder traces cannot span a diagonal gap."
                ),
            )
        key = hole_key(cur)
        if key in seen:
            return OrthogonalChainResult(
                ok=False,
                index=i,
                reason=f"Hole at index {i} ({key}) revisits a hole already used earlier in the path.",
            )
        seen.add(key)
    return OrthogonalChainResult(ok=True)


# ---------------------------------------------------------------------------
# Which holes a straight run passes over
# ---------------------------------------------------------------------------


def js_round(x: float) -> int:
    """Replicates JavaScript's ``Math.round`` (round half towards +Infinity).

    Python's builtin ``round()`` uses round-half-to-even, which disagrees with JavaScript
    exactly at ``.5`` boundaries -- and :func:`holes_under_line`'s sampled ``t`` values land
    there often enough (any axis-aligned or 45-degree run) that the divergence is not
    academic. ``floor(x + 0.5)`` matches the ECMAScript specification's algorithm, and since
    both sides are IEEE-754 doubles doing the same ``+`` and ``floor``, it matches bit for bit.

    Lives here rather than in router.py because occupancy.py needs the same sampling, and two
    copies of a rounding rule this load-bearing would eventually drift apart.
    """
    return math.floor(x + 0.5)


def holes_under_line(from_: HoleCoord, to: HoleCoord) -> list[HoleCoord]:
    """Holes a straight run physically passes over, endpoints included.

    Sampled along the segment at a quarter of a pitch, which is dense enough that no hole on
    the line is missed. This is the PHYSICAL footprint of a wire, which is not the same as the
    two holes its ``path`` records: a wire contacts only its ends but lies across everything
    between them.
    """
    steps = max(abs(to.col - from_.col), abs(to.row - from_.row)) * 4
    seen: set[str] = set()
    result: list[HoleCoord] = []
    for i in range(steps + 1):
        t = 0.0 if steps == 0 else i / steps
        hole = HoleCoord(
            col=js_round(from_.col + (to.col - from_.col) * t),
            row=js_round(from_.row + (to.row - from_.row) * t),
        )
        key = hole_key(hole)
        if key not in seen:
            seen.add(key)
            result.append(hole)
    return result


# ---------------------------------------------------------------------------
# Do two runs of conductor physically cross?
# ---------------------------------------------------------------------------


def _orientation(a: HoleCoord, b: HoleCoord, c: HoleCoord) -> int:
    """Sign of the cross product (b-a) x (c-a): +1 left, -1 right, 0 collinear.

    Exact integer arithmetic. Hole coordinates are whole numbers, so there is no tolerance
    to choose and no near-miss to get wrong.
    """
    value = (b.col - a.col) * (c.row - a.row) - (b.row - a.row) * (c.col - a.col)
    return (value > 0) - (value < 0)


def _on_segment(a: HoleCoord, b: HoleCoord, point: HoleCoord) -> bool:
    """Is ``point`` on segment a-b, given it is already known to be collinear with it?"""
    return (
        min(a.col, b.col) <= point.col <= max(a.col, b.col)
        and min(a.row, b.row) <= point.row <= max(a.row, b.row)
    )


def segments_touch(a1: HoleCoord, a2: HoleCoord, b1: HoleCoord, b2: HoleCoord) -> bool:
    """True when two straight runs meet anywhere other than at a shared endpoint.

    This is what "crossing" means physically, and it is NOT the same as "sharing a hole".
    Two wires running diagonally across a board can cross in the middle of a cell, touching
    no common hole at all -- which is the ordinary case for point-to-point wiring, and was
    invisible to a check that only compared hole lists. A board can therefore be routed with
    two bare wires lying across each other and be reported clean.

    A shared ENDPOINT is not a crossing: that is a deliberate junction, two conductors
    meeting at a pad. Everything else counts, including a T (one run ending part-way along
    another) and collinear overlap, because in both the copper genuinely touches.
    """
    shared_endpoints = {(a1.col, a1.row), (a2.col, a2.row)} & {
        (b1.col, b1.row),
        (b2.col, b2.row),
    }
    # Meeting at a pad is a junction. Two runs sharing BOTH endpoints are duplicates lying
    # on top of each other, which is a genuine overlap rather than a junction.
    if len(shared_endpoints) == 1:
        return False

    o1 = _orientation(a1, a2, b1)
    o2 = _orientation(a1, a2, b2)
    o3 = _orientation(b1, b2, a1)
    o4 = _orientation(b1, b2, a2)

    if o1 != o2 and o3 != o4:
        return True  # Proper crossing, or a T touching the interior of the other run.

    # Collinear and overlapping: same line, and at least one endpoint inside the other run.
    if o1 == o2 == o3 == o4 == 0:
        return (
            _on_segment(a1, a2, b1)
            or _on_segment(a1, a2, b2)
            or _on_segment(b1, b2, a1)
            or _on_segment(b1, b2, a2)
        )
    return False


def segments_overlap(a1: HoleCoord, a2: HoleCoord, b1: HoleCoord, b2: HoleCoord) -> bool:
    """True when two straight runs lie along one line and share a stretch of it.

    ``segments_touch`` reads one shared endpoint as a junction and stops there, which is
    right for two runs meeting at a pad and wrong for two that then go on down the same
    line: a wire bending at a hole where another wire ends, and running back along it, lies
    ON that wire for the whole stretch they share. A stretch of length zero (two runs
    meeting end to end and carrying on in opposite directions) is not an overlap.
    """
    if not (
        _orientation(a1, a2, b1) == 0
        and _orientation(a1, a2, b2) == 0
        and _orientation(b1, b2, a1) == 0
        and _orientation(b1, b2, a2) == 0
    ):
        return False
    # Project onto the line's major axis; collinear runs on a lattice share one.
    if a1.col != a2.col or b1.col != b2.col:
        lo_a, hi_a = sorted((a1.col, a2.col))
        lo_b, hi_b = sorted((b1.col, b2.col))
    else:
        lo_a, hi_a = sorted((a1.row, a2.row))
        lo_b, hi_b = sorted((b1.row, b2.row))
    return min(hi_a, hi_b) > max(lo_a, lo_b)


def paths_overlap(a: tuple[HoleCoord, ...], b: tuple[HoleCoord, ...]) -> bool:
    """Whether two paths share a stretch of one line anywhere (``segments_overlap``)."""
    return any(
        segments_overlap(a[i], a[i + 1], b[j], b[j + 1])
        for i in range(len(a) - 1)
        for j in range(len(b) - 1)
    )


def paths_cross(a: tuple[HoleCoord, ...], b: tuple[HoleCoord, ...]) -> HoleCoord | None:
    """The first segment pair of two paths that touch, reported as the crossing's start hole.

    Returns None when the two paths are geometrically clear of each other. A hole rather than
    a point because every message and every measurement step in this system is addressed by
    hole (PLAN.md Sec 4.1) -- naming the segment's start is what lets a violation say "near
    C7" instead of quoting a coordinate nobody can find on the board.
    """
    for index in range(len(a) - 1):
        for other in range(len(b) - 1):
            if segments_touch(a[index], a[index + 1], b[other], b[other + 1]):
                return a[index]
    return None


def path_length_mm(path: tuple[HoleCoord, ...], board: Board) -> Mm:
    """Sum of Euclidean segment lengths along a path, in mm."""
    total = 0.0
    for i in range(1, len(path)):
        p1 = hole_to_mm(path[i - 1], board)
        p2 = hole_to_mm(path[i], board)
        total += math.hypot(p2.x - p1.x, p2.y - p1.y)
    return total


# ---------------------------------------------------------------------------
# Component placement
# ---------------------------------------------------------------------------


def transform_offset(x0: float, y0: float, rotation: Rotation, mirrored: bool) -> tuple[float, float]:
    """Apply a component's placement transform to an offset, in any unit.

    Coordinate system is screen-like: col -> +x (right), row -> +y (down).

    Order matches how a physical part is placed: it is first flipped over (mirrored
    about the vertical axis through the anchor), THEN rotated.
      - Mirror: (x, y) -> (-x, y)
      - Rotation is clockwise; each 90-degree step maps (x, y) -> (-y, x).
        Check: (1, 0) "right" -> (0, 1) "down", correct for a y-down system.

    Pin offsets (grid steps) and body outlines (millimetres) rotate by the same rule,
    so both go through this one function.
    """
    x, y = (-x0 if mirrored else x0), y0
    for _ in range((rotation // 90) % 4):
        x, y = -y, x
    # Negating 0 gives -0.0, which is harmless arithmetically but trips strict equality
    # assertions. Normalise it so callers never observe it.
    return x + 0.0, y + 0.0


def transform_pin_offset(
    d_col: int, d_row: int, rotation: Rotation, mirrored: bool
) -> tuple[int, int]:
    """Grid-step variant of :func:`transform_offset`."""
    x, y = transform_offset(d_col, d_row, rotation, mirrored)
    return int(x), int(y)


def pin_hole(component: ComponentInstance, footprint: Footprint, pin_number: str) -> HoleCoord | None:
    """Absolute hole a given footprint pin lands on, or None if there is no such pin."""
    for pin in footprint.pins:
        if pin.number == pin_number:
            d_col, d_row = transform_pin_offset(
                pin.d_col, pin.d_row, component.rotation, component.mirrored
            )
            return HoleCoord(component.anchor.col + d_col, component.anchor.row + d_row)
    return None


def all_pin_holes(
    component: ComponentInstance, footprint: Footprint
) -> list[tuple[FootprintPin, HoleCoord]]:
    """Absolute holes for every pin of a footprint, placed by a component instance."""
    result: list[tuple[FootprintPin, HoleCoord]] = []
    for pin in footprint.pins:
        d_col, d_row = transform_pin_offset(
            pin.d_col, pin.d_row, component.rotation, component.mirrored
        )
        result.append(
            (pin, HoleCoord(component.anchor.col + d_col, component.anchor.row + d_row))
        )
    return result
