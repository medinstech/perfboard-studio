"""The .perf project file format: turning a PerfDocument into a string, and a string
back into a PerfDocument (or a structured error).

This module is PURE. It performs no filesystem access and no I/O of any kind — it only
turns documents into strings and strings back into documents. Reading the .perf file
from disk and writing it back are the host's job (the desktop app, the CLI, or the MCP
server), never this module's.

Ported from packages/core/src/persist.ts. The format exists to be read by both humans
and agents (PLAN.md Section 9.3), and that drives every decision here:

 - GIT-DIFFABLE. Keys are emitted in a fixed, hand-declared order per object type
   (never Python dict construction order by accident), with 2-space indentation and a
   trailing newline. ``components``, ``conductors`` and ``nets`` are sorted by ``id``;
   ``cuts`` are sorted by hole then ``id``. That sorting exists ONLY for diff
   stability — it carries no semantic meaning, unlike a conductor's ``path``, whose
   order IS meaningful (it is the physical chain of holes) and is therefore never
   reordered. Moving one component should produce a tiny, readable diff.
 - HAND-EDITABLE. Deserialization is forgiving where it safely can be — older format
   versions upgrade through an explicit migration chain, and a solder-trace path with
   a diagonal step loads with a warning instead of locking the user out of their own
   file — and precise where it must not be: every structural error carries a ``path``
   (e.g. "components[3].anchor.col") pointing at the exact offending value.

The wire format is camelCase (``formatVersion``, ``padDiameter``, ``dCol``, ``netId``,
``class`` for net class, ...); the Python model (model.py) is snake_case. This module,
and only this module, owns that mapping — nothing in model.py changes to accommodate
JSON.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal, cast, get_args

from .breadboard import board_problem, has_breadboard_pattern, is_breadboard
from .geometry import (
    LARGEST_GRID,
    board_labels_problem,
    board_size_problem,
    board_text_problem,
    legend_problem,
    validate_orthogonal_chain,
)
from .model import (
    DEFAULT_BOARD_NOTE_SIZE_MM,
    DEFAULT_NOTE_SIZE_MM,
    DOCUMENT_FORMAT_VERSION,
    LARGEST_NUMBER,
    SHEET_NOTE_KINDS,
    SHEET_PORT_KINDS,
    VALID_ROTATIONS,
    AxisLegend,
    Board,
    BoardEdge,
    BoardFace,
    BoardFinish,
    BoardLabels,
    BoardMask,
    BoardMaterial,
    BoardNote,
    BoardSide,
    BoardText,
    BoardType,
    Cable,
    CableEnd,
    CableWire,
    CaseSide,
    CaseSize,
    ComponentInstance,
    Conductor,
    DocumentMeta,
    EdgeConnector,
    Enclosure,
    ExtraBoard,
    FingerShape,
    HoleCoord,
    LeadBendConductor,
    LegendLetters,
    LetterEdges,
    LooseWire,
    MountingHole,
    Net,
    NetClass,
    NetNode,
    NumberEdges,
    PadAxis,
    PadShape,
    PanelHole,
    PartSymbol,
    PerfDocument,
    PinNames,
    PinRoles,
    Point2,
    PortLink,
    Rotation,
    SchematicPart,
    SheetNote,
    SheetPort,
    SheetWire,
    SolderBuildup,
    SolderTraceConductor,
    SpineSpec,
    StripConductor,
    SymbolPlacement,
    TrackCut,
    WireConductor,
    body_clearance_problem,
    normalized_pin_names,
    normalized_pin_roles,
)
from .system import FIRST_BOARD, cable_problem, enclosure_problem

#: Re-exported so callers of persist.py don't also need to import model.py.
CURRENT_FORMAT_VERSION: int = DOCUMENT_FORMAT_VERSION

# ---------------------------------------------------------------------------
# JSON value plumbing
# ---------------------------------------------------------------------------

type JsonPrimitive = str | int | float | bool
type JsonValue = JsonPrimitive | list[JsonValue] | dict[str, JsonValue]
type JsonObj = dict[str, JsonValue]

# ---------------------------------------------------------------------------
# Public result types
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class DeserializeOk:
    document: PerfDocument
    warnings: tuple[str, ...]
    ok: Literal[True] = True


@dataclass(frozen=True, slots=True)
class DeserializeErr:
    code: str
    message: str
    path: str | None = None
    ok: Literal[False] = False


type DeserializeResult = DeserializeOk | DeserializeErr

# ---------------------------------------------------------------------------
# Ordered-object construction
# ---------------------------------------------------------------------------


def _build_ordered(order: tuple[str, ...], values: dict[str, JsonValue]) -> JsonObj:
    """Builds a plain dict with keys inserted in exactly ``order``, skipping any key not
    present in ``values``. This is the mechanism behind every stable-key-order guarantee
    in this file: callers never rely on the shape or insertion order of the input, only
    on this explicit, hand-written tuple. A key that should be omitted (an unset
    optional field) is simply never added to ``values`` by the caller.
    """
    return {key: values[key] for key in order if key in values}


def _num(path: str, n: int | float) -> int | float:
    """Validates and normalizes a number for serialization.

    A naive ``json.dumps`` silently turns NaN and Infinity into the text ``NaN`` /
    ``Infinity`` (which isn't even valid JSON) rather than raising — a real trap, since
    the resulting file would not parse as JSON at all, or worse, a different naive
    encoder might silently write ``null``. This raises instead, with a path pointing at
    the offending field. It also normalizes -0.0 to 0.0: they are numerically identical
    everywhere, but -0.0 is a nuisance under strict/deep-equality checks and has no
    business surviving a round trip through a hand-edited file.
    """
    if isinstance(n, bool) or not isinstance(n, (int, float)):
        raise TypeError(f"Cannot serialize non-numeric value at {path}: {n!r}.")
    if not math.isfinite(n):
        raise ValueError(
            f"Cannot serialize non-finite number at {path}: {n}. "
            f"Perfboard Studio documents must contain only finite numbers (a naive JSON "
            f"encoder would otherwise silently write invalid or lossy JSON here)."
        )
    if n == 0:
        return 0.0 if isinstance(n, float) else 0
    return n


# ---------------------------------------------------------------------------
# Path helpers, shared by serialize (error paths) and deserialize (error paths)
# ---------------------------------------------------------------------------


def _field_path(parent: str, key: str) -> str:
    return key if parent == "" else f"{parent}.{key}"


def _index_path(parent: str, i: int) -> str:
    return f"{parent}[{i}]"


# ---------------------------------------------------------------------------
# Sorting -- for diff stability only, never semantic
# ---------------------------------------------------------------------------

# Python's default string ``<`` compares by code point, exactly like the ASCII-safe
# `compareStrings` in persist.ts (both avoid locale-dependent ordering). No helper is
# needed here beyond using `.id` / `.at` as a sort key directly.


def _cut_sort_key(c: TrackCut) -> tuple[int, int, str]:
    """Cuts have no other natural ordering, so they sort by hole position (row-major:
    row then col, matching the reading order documented on HoleCoord in model.py) and
    fall back to `id` only to break a tie between two cuts on the same hole. Purely for
    predictable diffs -- cuts are independent of one another.
    """
    return (c.at.row, c.at.col, c.id)


def _mounting_hole_sort_key(m: MountingHole) -> tuple[int, int, str]:
    """Same reasoning as :func:`_cut_sort_key`: mounting holes are independent of one
    another, so they sort by position for a readable diff and fall back to `id`.
    """
    return (m.at.row, m.at.col, m.id)


# ---------------------------------------------------------------------------
# Key order declarations -- the single source of truth for field order
# ---------------------------------------------------------------------------

DOCUMENT_KEY_ORDER: tuple[str, ...] = (
    "formatVersion",
    "meta",
    "boardName",
    "board",
    "components",
    "conductors",
    "cuts",
    "mountingHoles",
    "edgeConnectors",
    "boardNotes",
    "heightLimitMm",
    "bodyClearanceMm",
    "parts",
    "nets",
    "sheet",
    "sheetWires",
    "sheetPorts",
    "sheetLooseWires",
    "sheetNotes",
    "boards",
    "cables",
    "enclosure",
)
CABLE_KEY_ORDER: tuple[str, ...] = ("id", "ref", "a", "b", "wires", "lengthMm", "note")
CABLE_END_KEY_ORDER: tuple[str, ...] = ("board", "connector")
CABLE_WIRE_KEY_ORDER: tuple[str, ...] = ("aPin", "bPin", "colour", "gaugeAwg")
ENCLOSURE_KEY_ORDER: tuple[str, ...] = ("case", "turned", "size", "holes")
CASE_SIZE_KEY_ORDER: tuple[str, ...] = ("length", "width", "depth", "wall")
PANEL_HOLE_KEY_ORDER: tuple[str, ...] = ("side", "x", "y", "diameter", "part", "turn", "label")
#: One board after the first: an id and a name, then exactly the first board's own keys in
#: the first board's own order (``system.BOARD_FIELDS``).
EXTRA_BOARD_KEY_ORDER: tuple[str, ...] = (
    "id",
    "name",
    "board",
    "components",
    "conductors",
    "cuts",
    "mountingHoles",
    "edgeConnectors",
    "boardNotes",
    "heightLimitMm",
    "bodyClearanceMm",
)
SYMBOL_PLACEMENT_KEY_ORDER: tuple[str, ...] = (
    "id",
    "at",
    "rotation",
    "mirrored",
    "refOffset",
    "valueOffset",
)
SHEET_WIRE_KEY_ORDER: tuple[str, ...] = ("a", "b", "path", "tap")
SHEET_PORT_KEY_ORDER: tuple[str, ...] = ("id", "kind", "name", "at", "links")
PORT_LINK_KEY_ORDER: tuple[str, ...] = ("pin", "path")
LOOSE_WIRE_KEY_ORDER: tuple[str, ...] = ("id", "path", "pin", "on", "port")
SHEET_NOTE_KEY_ORDER: tuple[str, ...] = ("id", "kind", "at", "to", "text", "sizeMm")
BOARD_NOTE_KEY_ORDER: tuple[str, ...] = (
    "id",
    "text",
    "at",
    "offsetXMm",
    "offsetYMm",
    "sizeMm",
    "rotation",
    "side",
)
POINT_KEY_ORDER: tuple[str, ...] = ("x", "y")
META_KEY_ORDER: tuple[str, ...] = ("name", "created", "modified")
BOARD_KEY_ORDER: tuple[str, ...] = (
    "type",
    "cols",
    "rows",
    "pitch",
    "thickness",
    "material",
    "padDiameter",
    "drillDiameter",
    "stripAxis",
    "padShape",
    "padLength",
    "padAxis",
    "borderXMm",
    "borderYMm",
    "singleSided",
    "labels",
    "narrowChannelCols",
    "mask",
    "finish",
    "printed",
)
BOARD_TEXT_KEY_ORDER: tuple[str, ...] = ("text", "edge", "along", "heightMm", "face")
BOARD_LABELS_KEY_ORDER: tuple[str, ...] = (
    "face",
    "rowDigits",
    "allEdges",
    "columns",
    "rows",
    "letterEdges",
    "numberEdges",
    "useAsAddresses",
)
AXIS_LEGEND_KEY_ORDER: tuple[str, ...] = ("runs", "every", "digits", "letters")
MOUNTING_HOLE_KEY_ORDER: tuple[str, ...] = (
    "id",
    "at",
    "offsetXMm",
    "offsetYMm",
    "diameter",
    "headDiameter",
)
EDGE_CONNECTOR_KEY_ORDER: tuple[str, ...] = (
    "id",
    "edge",
    "start",
    "count",
    "fingerWidth",
    "fingerLength",
    "insetMm",
    "face",
    "outside",
    "shape",
)
HOLE_KEY_ORDER: tuple[str, ...] = ("col", "row")
COMPONENT_KEY_ORDER: tuple[str, ...] = (
    "id",
    "ref",
    "value",
    "footprintId",
    "anchor",
    "rotation",
    "mirrored",
    "side",
    "locked",
    "pinNames",
    "pinRoles",
    "symbol",
    "note",
    "offBoardAt",
)
PART_KEY_ORDER: tuple[str, ...] = (
    "id", "ref", "value", "footprintId", "pinNames", "pinRoles", "symbol", "note"
)
CONDUCTOR_KEY_ORDER: tuple[str, ...] = (
    "id",
    "kind",
    "path",
    "side",
    "netId",
    "layerZ",
    "buildup",
    "spine",
    "gaugeAwg",
    "color",
    "componentId",
    "pinNumber",
)
SPINE_KEY_ORDER: tuple[str, ...] = ("material", "gauge")
CUT_KEY_ORDER: tuple[str, ...] = ("id", "at")
NET_KEY_ORDER: tuple[str, ...] = (
    "id", "name", "nodes", "class", "currentA", "voltageV", "preferredSide"
)
NET_NODE_KEY_ORDER: tuple[str, ...] = ("componentRef", "pin")

# ---------------------------------------------------------------------------
# Serialization
# ---------------------------------------------------------------------------


def _ordered_hole(h: HoleCoord, path: str) -> JsonObj:
    return _build_ordered(
        HOLE_KEY_ORDER,
        {
            "col": _num(_field_path(path, "col"), h.col),
            "row": _num(_field_path(path, "row"), h.row),
        },
    )


def _ordered_board(b: Board) -> JsonObj:
    path = "board"
    values: dict[str, JsonValue] = {
        "type": b.type,
        "cols": _num(_field_path(path, "cols"), b.cols),
        "rows": _num(_field_path(path, "rows"), b.rows),
        "pitch": _num(_field_path(path, "pitch"), b.pitch),
        "thickness": _num(_field_path(path, "thickness"), b.thickness),
        "material": b.material,
        "padDiameter": _num(_field_path(path, "padDiameter"), b.pad_diameter),
        "drillDiameter": _num(_field_path(path, "drillDiameter"), b.drill_diameter),
    }
    if b.strip_axis is not None:
        values["stripAxis"] = b.strip_axis
    # OMITTED AT THEIR DEFAULT, exactly as `stripAxis` is, and for a reason that is not
    # cosmetic: a board that uses none of these features must serialize to the same bytes
    # a build predating them wrote, or every golden fixture stops round-tripping and the
    # differential proof goes with it. It is also what lets the document format version
    # stay at 1 -- an older build reads such a file unchanged, so there is nothing to
    # migrate. The test is equality with the DEFAULT, never "is this meaningful", so a
    # pad axis set on a round-pad board still survives the trip.
    if b.pad_shape != "round":
        values["padShape"] = b.pad_shape
    if b.pad_length is not None:
        values["padLength"] = _num(_field_path(path, "padLength"), b.pad_length)
    if b.pad_axis != "vertical":
        values["padAxis"] = b.pad_axis
    if b.border_x_mm != 0.0:
        values["borderXMm"] = _num(_field_path(path, "borderXMm"), b.border_x_mm)
    if b.border_y_mm != 0.0:
        values["borderYMm"] = _num(_field_path(path, "borderYMm"), b.border_y_mm)
    if b.single_sided:
        values["singleSided"] = b.single_sided
    if b.labels is not None:
        labels_path = _field_path(path, "labels")
        values["labels"] = _build_ordered(
            BOARD_LABELS_KEY_ORDER,
            {
                "face": b.labels.face,
                "rowDigits": _num(_field_path(labels_path, "rowDigits"), b.labels.row_digits),
                "allEdges": b.labels.all_edges,
                # Only a board that prints its own numbering says so; every other legend
                # keeps exactly the bytes it had (the stripAxis rule).
                **{
                    key: _axis_legend_json(legend)
                    for key, legend in (("columns", b.labels.columns), ("rows", b.labels.rows))
                    if legend is not None
                },
                **({"letterEdges": b.labels.letter_edges} if b.labels.letter_edges else {}),
                **({"numberEdges": b.labels.number_edges} if b.labels.number_edges else {}),
                **({"useAsAddresses": True} if b.labels.use_as_addresses else {}),
            },
        )
    if b.narrow_channel_cols:
        values["narrowChannelCols"] = b.narrow_channel_cols
    if b.mask is not None:
        values["mask"] = b.mask
    if b.finish is not None:
        values["finish"] = b.finish
    if b.printed:
        printed_path = _field_path(path, "printed")
        values["printed"] = [
            _build_ordered(
                BOARD_TEXT_KEY_ORDER,
                {
                    "text": line.text,
                    "edge": line.edge,
                    **(
                        {"along": _num(f"{printed_path}[{index}].along", line.along)}
                        if line.along != 0.5
                        else {}
                    ),
                    **(
                        {"heightMm": _num(f"{printed_path}[{index}].heightMm", line.height_mm)}
                        if line.height_mm != 1.2
                        else {}
                    ),
                    **({"face": line.face} if line.face != "top" else {}),
                },
            )
            for index, line in enumerate(b.printed)
        ]
    return _build_ordered(BOARD_KEY_ORDER, values)


def _axis_legend_json(legend: AxisLegend) -> JsonObj:
    values: dict[str, JsonValue] = {
        "runs": [[first, last] for first, last in legend.runs],
    }
    if legend.every != 1:
        values["every"] = legend.every
    if legend.digits != 1:
        values["digits"] = legend.digits
    if legend.letters != "spreadsheet":
        values["letters"] = legend.letters
    return _build_ordered(AXIS_LEGEND_KEY_ORDER, values)


def _ordered_mounting_hole(m: MountingHole, index: int) -> JsonObj:
    path = _index_path("mountingHoles", index)
    return _build_ordered(
        MOUNTING_HOLE_KEY_ORDER,
        {
            "id": m.id,
            "at": _ordered_hole(m.at, _field_path(path, "at")),
            "offsetXMm": _num(_field_path(path, "offsetXMm"), m.offset_x_mm),
            "offsetYMm": _num(_field_path(path, "offsetYMm"), m.offset_y_mm),
            "diameter": _num(_field_path(path, "diameter"), m.diameter),
            "headDiameter": _num(_field_path(path, "headDiameter"), m.head_diameter),
        },
    )


def _ordered_edge_connector(e: EdgeConnector, index: int) -> JsonObj:
    path = _index_path("edgeConnectors", index)
    values: dict[str, JsonValue] = {
        "id": e.id,
        "edge": e.edge,
        "start": _num(_field_path(path, "start"), e.start),
        "count": _num(_field_path(path, "count"), e.count),
        "fingerWidth": _num(_field_path(path, "fingerWidth"), e.finger_width),
        "face": e.face,
    }
    # Omitted when derived from the board, like every other defaulted field here.
    if e.finger_length is not None:
        values["fingerLength"] = _num(_field_path(path, "fingerLength"), e.finger_length)
    if e.inset_mm != 0.0:
        values["insetMm"] = _num(_field_path(path, "insetMm"), e.inset_mm)
    if e.outside:
        values["outside"] = True
    if e.shape != "rounded":
        values["shape"] = e.shape
    return _build_ordered(EDGE_CONNECTOR_KEY_ORDER, values)


def _declared_fields(part: ComponentInstance | SchematicPart) -> JsonObj:
    """What a part says about itself beyond its package, and nothing when it says nothing.

    OMITTED AT THEIR DEFAULT, the ``stripAxis`` rule: no fixture declares a pin name, a
    pin role, a symbol or a note, so a file that does none of them serializes to exactly
    the bytes it always did.
    ``pinNames`` and ``pinRoles`` are objects in PIN order -- ``normalized_pin_names`` and
    ``normalized_pin_roles`` already sorted the pairs, and a dict keeps the order it is
    built in.
    """
    values: JsonObj = {}
    if part.pin_names:
        values["pinNames"] = {number: name for number, name in part.pin_names}
    if part.pin_roles:
        values["pinRoles"] = {number: role for number, role in part.pin_roles}
    if part.symbol is not None:
        values["symbol"] = part.symbol
    if part.note:
        values["note"] = part.note
    return values


def _ordered_component(c: ComponentInstance, index: int) -> JsonObj:
    path = _index_path("components", index)
    return _build_ordered(
        COMPONENT_KEY_ORDER,
        {
            "id": c.id,
            "ref": c.ref,
            "value": c.value,
            "footprintId": c.footprint_id,
            "anchor": _ordered_hole(c.anchor, _field_path(path, "anchor")),
            "rotation": _num(_field_path(path, "rotation"), c.rotation),
            "mirrored": c.mirrored,
            # Left out on the component side (the ``stripAxis`` rule), so every file saved
            # before a part could go on the solder side keeps its bytes.
            **({"side": c.side} if c.side != "top" else {}),
            "locked": c.locked,
            **_declared_fields(c),
            # Where the window draws the thing off the board; left out until it is dragged.
            **(
                {"offBoardAt": _ordered_point(c.off_board_at, _field_path(path, "offBoardAt"))}
                if c.off_board_at is not None
                else {}
            ),
        },
    )


def _ordered_part(part: SchematicPart, index: int) -> JsonObj:
    """A part in the design and not on the board.

    The four identifying fields are always written: all four are required and none has a
    default worth omitting. The declared pin names and symbol are omitted when empty, as
    on a placed component. The array as a whole is omitted when it is empty -- see
    ``serialize_document``.
    """
    return _build_ordered(
        PART_KEY_ORDER,
        {
            "id": part.id,
            "ref": part.ref,
            "value": part.value,
            "footprintId": part.footprint_id,
            **_declared_fields(part),
        },
    )


def _ordered_conductor(c: Conductor, index: int) -> JsonObj:
    path = _index_path("conductors", index)
    path_field_path = _field_path(path, "path")

    values: dict[str, JsonValue] = {
        "id": c.id,
        "kind": c.kind,
        "path": [_ordered_hole(h, _index_path(path_field_path, i)) for i, h in enumerate(c.path)],
        "side": c.side,
        "layerZ": _num(_field_path(path, "layerZ"), c.layer_z),
    }
    if c.net_id is not None:
        values["netId"] = c.net_id

    if isinstance(c, SolderTraceConductor):
        values["buildup"] = c.buildup
        if c.spine is not None:
            spine_path = _field_path(path, "spine")
            values["spine"] = _build_ordered(
                SPINE_KEY_ORDER,
                {
                    "material": c.spine.material,
                    "gauge": _num(_field_path(spine_path, "gauge"), c.spine.gauge),
                },
            )
    elif isinstance(c, WireConductor):
        if c.gauge_awg is not None:
            values["gaugeAwg"] = _num(_field_path(path, "gaugeAwg"), c.gauge_awg)
        if c.color is not None:
            values["color"] = c.color
    elif isinstance(c, LeadBendConductor):
        values["componentId"] = c.component_id
        values["pinNumber"] = c.pin_number
    # StripConductor has no fields beyond the base.

    return _build_ordered(CONDUCTOR_KEY_ORDER, values)


def _ordered_cut(c: TrackCut, index: int) -> JsonObj:
    path = _index_path("cuts", index)
    return _build_ordered(
        CUT_KEY_ORDER,
        {
            "id": c.id,
            "at": _ordered_hole(c.at, _field_path(path, "at")),
        },
    )


def _ordered_point(point: Point2, path: str) -> JsonObj:
    return _build_ordered(
        POINT_KEY_ORDER,
        {
            "x": _num(_field_path(path, "x"), point.x),
            "y": _num(_field_path(path, "y"), point.y),
        },
    )


def _ordered_symbol_placement(placement: SymbolPlacement, index: int) -> JsonObj:
    path = _index_path("sheet", index)
    values: dict[str, JsonValue] = {
        "id": placement.id,
        "at": _ordered_point(placement.at, _field_path(path, "at")),
    }
    # The stripAxis rule twice over: a symbol nobody turned says nothing about turning, so
    # the common case is two keys and the file stays readable by eye.
    if placement.rotation:
        values["rotation"] = _num(_field_path(path, "rotation"), placement.rotation)
    if placement.mirrored:
        values["mirrored"] = True
    if placement.ref_offset is not None and (
        placement.ref_offset.x != 0.0 or placement.ref_offset.y != 0.0
    ):
        values["refOffset"] = _ordered_point(placement.ref_offset, _field_path(path, "refOffset"))
    if placement.value_offset is not None and (
        placement.value_offset.x != 0.0 or placement.value_offset.y != 0.0
    ):
        values["valueOffset"] = _ordered_point(
            placement.value_offset, _field_path(path, "valueOffset")
        )
    return _build_ordered(SYMBOL_PLACEMENT_KEY_ORDER, values)


def _ordered_sheet_wire(wire: SheetWire, index: int) -> JsonObj:
    path = _index_path("sheetWires", index)
    # A T names the far end of the wire it lands on; a wire from pin to pin -- every one
    # drawn before T's existed -- says nothing, so those files do not change by a byte.
    tee: dict[str, JsonValue] = {}
    if wire.tap is not None:
        tee["tap"] = _build_ordered(
            NET_NODE_KEY_ORDER, {"componentRef": wire.tap.component_ref, "pin": wire.tap.pin}
        )
    return _build_ordered(
        SHEET_WIRE_KEY_ORDER,
        {
            "a": _build_ordered(
                NET_NODE_KEY_ORDER, {"componentRef": wire.a.component_ref, "pin": wire.a.pin}
            ),
            "b": _build_ordered(
                NET_NODE_KEY_ORDER, {"componentRef": wire.b.component_ref, "pin": wire.b.pin}
            ),
            "path": [
                _ordered_point(point, _index_path(_field_path(path, "path"), i))
                for i, point in enumerate(wire.path)
            ],
            **tee,
        },
    )


def _ordered_sheet_port(port: SheetPort, index: int) -> JsonObj:
    path = _index_path("sheetPorts", index)
    values: dict[str, JsonValue] = {
        "id": port.id,
        "kind": port.kind,
        "name": port.name,
        "at": _ordered_point(port.at, _field_path(path, "at")),
    }
    # A port nothing is wired to yet -- a ground put down before its wires -- says nothing
    # about links.
    if port.links:
        links_path = _field_path(path, "links")
        values["links"] = [
            _build_ordered(
                PORT_LINK_KEY_ORDER,
                {
                    "pin": _build_ordered(
                        NET_NODE_KEY_ORDER,
                        {"componentRef": link.pin.component_ref, "pin": link.pin.pin},
                    ),
                    "path": [
                        _ordered_point(
                            point,
                            _index_path(_field_path(_index_path(links_path, i), "path"), j),
                        )
                        for j, point in enumerate(link.path)
                    ],
                },
            )
            for i, link in enumerate(port.links)
        ]
    return _build_ordered(SHEET_PORT_KEY_ORDER, values)


def _ordered_node(node: NetNode) -> JsonObj:
    return _build_ordered(NET_NODE_KEY_ORDER, {"componentRef": node.component_ref, "pin": node.pin})


def _ordered_loose_wire(wire: LooseWire, index: int) -> JsonObj:
    path = _index_path("sheetLooseWires", index)
    values: dict[str, JsonValue] = {
        "id": wire.id,
        "path": [
            _ordered_point(point, _index_path(_field_path(path, "path"), i))
            for i, point in enumerate(wire.path)
        ],
    }
    # What its first point is on, when it is on anything; a wire free at both ends says
    # neither.
    if wire.pin is not None:
        values["pin"] = _ordered_node(wire.pin)
    if wire.on is not None:
        values["on"] = [_ordered_node(wire.on[0]), _ordered_node(wire.on[1])]
    if wire.port is not None:
        values["port"] = wire.port
    return _build_ordered(LOOSE_WIRE_KEY_ORDER, values)


def _ordered_sheet_note(note: SheetNote, index: int) -> JsonObj:
    path = _index_path("sheetNotes", index)
    values: dict[str, JsonValue] = {
        "id": note.id,
        "kind": note.kind,
        "at": _ordered_point(note.at, _field_path(path, "at")),
        "to": _ordered_point(note.to, _field_path(path, "to")),
    }
    if note.text:
        values["text"] = note.text
    if note.size_mm != DEFAULT_NOTE_SIZE_MM:
        values["sizeMm"] = _num(_field_path(path, "sizeMm"), note.size_mm)
    return _build_ordered(SHEET_NOTE_KEY_ORDER, values)


def _ordered_board_note(note: BoardNote, index: int) -> JsonObj:
    """A label on the board, saying nothing it does not have to: an unshifted label on the
    top face at the usual size is three keys and its text."""
    path = _index_path("boardNotes", index)
    values: dict[str, JsonValue] = {
        "id": note.id,
        "text": note.text,
        "at": _build_ordered(HOLE_KEY_ORDER, {"col": note.at.col, "row": note.at.row}),
    }
    if note.offset_x_mm:
        values["offsetXMm"] = _num(_field_path(path, "offsetXMm"), note.offset_x_mm)
    if note.offset_y_mm:
        values["offsetYMm"] = _num(_field_path(path, "offsetYMm"), note.offset_y_mm)
    if note.size_mm != DEFAULT_BOARD_NOTE_SIZE_MM:
        values["sizeMm"] = _num(_field_path(path, "sizeMm"), note.size_mm)
    if note.rotation:
        values["rotation"] = _num(_field_path(path, "rotation"), note.rotation)
    if note.side != "top":
        values["side"] = note.side
    return _build_ordered(BOARD_NOTE_KEY_ORDER, values)


def _ordered_net(n: Net, index: int) -> JsonObj:
    path = _index_path("nets", index)
    values: dict[str, JsonValue] = {
        "id": n.id,
        "name": n.name,
        "nodes": [
            _build_ordered(NET_NODE_KEY_ORDER, {"componentRef": node.component_ref, "pin": node.pin})
            for node in n.nodes
        ],
        "class": n.net_class,
    }
    if n.current_a is not None:
        values["currentA"] = _num(_field_path(path, "currentA"), n.current_a)
    if n.voltage_v is not None:
        values["voltageV"] = _num(_field_path(path, "voltageV"), n.voltage_v)
    # Left out when the net has no preference, as every net before 0.25 had, so those
    # files keep their bytes (the stripAxis rule).
    if n.preferred_side is not None:
        values["preferredSide"] = n.preferred_side
    return _build_ordered(NET_KEY_ORDER, values)


def serialize_document(doc: PerfDocument) -> str:
    """Serializes a document to its .perf text form: pretty-printed JSON, fixed key
    order, diff-stable array sorting, trailing newline. Raises if the document contains
    a non-finite number (see :func:`_num`) rather than silently writing something a
    reader can't trust.
    """
    parts = sorted(doc.parts, key=lambda part: part.id)
    nets = sorted(doc.nets, key=lambda n: n.id)
    sheet = sorted(doc.sheet, key=lambda placement: placement.id)
    # Sorted for a readable diff, like everything else here: moving one symbol must not
    # reorder the file. A wire is named by its two pins and a note by its id.
    sheet_wires = sorted(doc.sheet_wires, key=lambda wire: (wire.a, wire.b))
    sheet_ports = sorted(doc.sheet_ports, key=lambda port: port.id)
    sheet_loose = sorted(doc.sheet_loose_wires, key=lambda wire: wire.id)
    sheet_notes = sorted(doc.sheet_notes, key=lambda note: note.id)

    root = _build_ordered(
        DOCUMENT_KEY_ORDER,
        {
            "formatVersion": _num("formatVersion", doc.format_version),
            "meta": _build_ordered(
                META_KEY_ORDER,
                {
                    "name": doc.meta.name,
                    "created": doc.meta.created,
                    "modified": doc.meta.modified,
                },
            ),
            # The first board's name, only when it has one: every single-board file
            # keeps its bytes.
            **({"boardName": doc.board_name} if doc.board_name else {}),
            **_ordered_board_fields(doc),
            "nets": [_ordered_net(n, i) for i, n in enumerate(nets)],
            # Omitted when empty, like the two arrays above and for the same reason: a
            # board laid out part-first has none, and every one of the fifteen golden
            # fixtures predates the idea. An array emitted unconditionally would change
            # all fifteen files and break `test_golden_round_trip_byte_identical`, which
            # is the differential proof this port rests on.
            **(
                {"parts": [_ordered_part(part, i) for i, part in enumerate(parts)]}
                if parts
                else {}
            ),
            # Omitted when empty for the same reason again, and here it is the reason the
            # feature is allowed to exist at all: a sheet nobody has rearranged says
            # nothing, so every document that predates symbol positioning -- which is all
            # fifteen fixtures and every board anyone has saved -- serializes to exactly
            # the bytes it did before. The drawing stays derived; this is an override.
            **(
                {
                    "sheet": [
                        _ordered_symbol_placement(placement, i)
                        for i, placement in enumerate(sheet)
                    ]
                }
                if sheet
                else {}
            ),
            # The other two halves of a hand-drawn sheet, omitted by the same rule. A
            # document nobody has drawn on carries neither key, which is every fixture and
            # every board saved before the sheet became editable.
            **(
                {
                    "sheetWires": [
                        _ordered_sheet_wire(wire, i)
                        for i, wire in enumerate(sheet_wires)
                    ]
                }
                if sheet_wires
                else {}
            ),
            # The supplies, grounds and names somebody put down, by the same rule: no
            # document before 0.26 has one, so none of them changes by a byte.
            **(
                {
                    "sheetPorts": [
                        _ordered_sheet_port(port, i) for i, port in enumerate(sheet_ports)
                    ]
                }
                if sheet_ports
                else {}
            ),
            # Wires with an end on nothing, by the same rule: none before 0.26.
            **(
                {
                    "sheetLooseWires": [
                        _ordered_loose_wire(wire, i) for i, wire in enumerate(sheet_loose)
                    ]
                }
                if sheet_loose
                else {}
            ),
            **(
                {
                    "sheetNotes": [
                        _ordered_sheet_note(note, i)
                        for i, note in enumerate(sheet_notes)
                    ]
                }
                if sheet_notes
                else {}
            ),
            # Every board after the first, in the document's order (the order of their
            # tabs). Omitted when there are none, which is every board alone -- every
            # document written before several boards existed -- so none of them changes.
            **(
                {"boards": [_ordered_extra_board(extra) for extra in doc.boards]}
                if doc.boards
                else {}
            ),
            # The cables between them, by id; omitted when there are none, for the same
            # reason again.
            **(
                {
                    "cables": [
                        _ordered_cable(cable)
                        for cable in sorted(doc.cables, key=lambda cable: cable.id)
                    ]
                }
                if doc.cables
                else {}
            ),
            # The case it goes in, once it has one; and nothing for the same reason.
            **({"enclosure": _ordered_enclosure(doc.enclosure)} if doc.enclosure is not None else {}),
        },
    )

    return f"{_write_json(root, 0)}\n"


def _ordered_board_fields(source: PerfDocument | ExtraBoard) -> dict[str, JsonValue]:
    """One board's own entries (``system.BOARD_FIELDS``), for the first board at the top of
    the document and for an extra board under ``boards``: ONE writer, so a second board is
    written exactly as the first, sorted and omitted by the same rules."""
    components = sorted(source.components, key=lambda c: c.id)
    conductors = sorted(source.conductors, key=lambda c: c.id)
    cuts = sorted(source.cuts, key=_cut_sort_key)
    mounting_holes = sorted(source.mounting_holes, key=_mounting_hole_sort_key)
    edge_connectors = sorted(source.edge_connectors, key=lambda e: e.id)
    board_notes = sorted(source.board_notes, key=lambda note: note.id)
    return {
        "board": _ordered_board(source.board),
        "components": [_ordered_component(c, i) for i, c in enumerate(components)],
        "conductors": [_ordered_conductor(c, i) for i, c in enumerate(conductors)],
        "cuts": [_ordered_cut(c, i) for i, c in enumerate(cuts)],
        # Unlike the four arrays above, these are omitted entirely when empty --
        # see the note in `_ordered_board` about why an unused feature has to leave
        # no trace in the file.
        **(
            {
                "mountingHoles": [
                    _ordered_mounting_hole(m, i) for i, m in enumerate(mounting_holes)
                ]
            }
            if mounting_holes
            else {}
        ),
        **(
            {
                "edgeConnectors": [
                    _ordered_edge_connector(e, i) for i, e in enumerate(edge_connectors)
                ]
            }
            if edge_connectors
            else {}
        ),
        **(
            {"heightLimitMm": _num("heightLimitMm", source.height_limit_mm)}
            if source.height_limit_mm is not None
            else {}
        ),
        # Omitted when unset -- the courtyard rule every file before it was judged by --
        # so all fifteen golden fixtures keep their bytes.
        **(
            {"bodyClearanceMm": _num("bodyClearanceMm", source.body_clearance_mm)}
            if source.body_clearance_mm is not None
            else {}
        ),
        # Omitted when there are none, which is every board saved before a board could
        # be written on -- so none of them changes by a byte.
        **(
            {
                "boardNotes": [
                    _ordered_board_note(note, i) for i, note in enumerate(board_notes)
                ]
            }
            if board_notes
            else {}
        ),
    }


def _ordered_enclosure(enclosure: Enclosure) -> JsonValue:
    """The case and its holes, in the order they were put there."""
    size = enclosure.size
    return _build_ordered(
        ENCLOSURE_KEY_ORDER,
        {
            "case": enclosure.case,
            **({"turned": True} if enclosure.turned else {}),
            **(
                {
                    "size": _build_ordered(
                        CASE_SIZE_KEY_ORDER,
                        {name: _num(f"enclosure.size.{name}", getattr(size, name)) for name in CASE_SIZE_KEY_ORDER},
                    )
                }
                if size is not None
                else {}
            ),
            "holes": [
                _build_ordered(
                    PANEL_HOLE_KEY_ORDER,
                    {
                        "side": hole.side,
                        "x": _num("x", hole.x),
                        "y": _num("y", hole.y),
                        "diameter": _num("diameter", hole.diameter),
                        **({"part": hole.part} if hole.part else {}),
                        **({"turn": hole.turn} if hole.turn else {}),
                        **({"label": hole.label} if hole.label else {}),
                    },
                )
                for hole in enclosure.holes
            ],
        },
    )


def _ordered_cable(cable: Cable) -> JsonValue:
    """A cable: its ends, its wires in their own order (the order they are cut and listed),
    and its length and note only when it has them."""
    return _build_ordered(
        CABLE_KEY_ORDER,
        {
            "id": cable.id,
            "ref": cable.ref,
            "a": _build_ordered(CABLE_END_KEY_ORDER, {"board": cable.a.board, "connector": cable.a.connector}),
            "b": _build_ordered(CABLE_END_KEY_ORDER, {"board": cable.b.board, "connector": cable.b.connector}),
            "wires": [
                _build_ordered(
                    CABLE_WIRE_KEY_ORDER,
                    {
                        "aPin": wire.a_pin,
                        "bPin": wire.b_pin,
                        **({"colour": wire.colour} if wire.colour is not None else {}),
                        **(
                            {"gaugeAwg": _num("gaugeAwg", wire.gauge_awg)}
                            if wire.gauge_awg is not None
                            else {}
                        ),
                    },
                )
                for wire in cable.wires
            ],
            **(
                {"lengthMm": _num("lengthMm", cable.length_mm)}
                if cable.length_mm is not None
                else {}
            ),
            **({"note": cable.note} if cable.note else {}),
        },
    )


def _ordered_extra_board(extra: ExtraBoard) -> JsonValue:
    """A board after the first: its id and name, then its own entries."""
    return _build_ordered(
        EXTRA_BOARD_KEY_ORDER,
        {
            "id": extra.id,
            **({"name": extra.name} if extra.name else {}),
            **_ordered_board_fields(extra),
        },
    )


# ---------------------------------------------------------------------------
# Hand-rolled JSON writer -- matches ``JSON.stringify(root, null, 2)`` byte for byte
# ---------------------------------------------------------------------------
#
# `json.dumps` cannot be reused here: Python's json encoder renders a whole-number
# float like 1.0 as "1.0", where JS's JSON.stringify (which has no separate float type)
# renders it as "1". Every number in this format therefore goes through
# `_format_js_number`, which reimplements the ECMA-262 Number::toString algorithm, and
# the object/array/string handling below mirrors JSON.stringify's own behaviour
# (unescaped non-ASCII, 2-space indent) rather than `ensure_ascii`-flavoured Python
# defaults.


def _format_js_digits_and_point(n: float) -> tuple[str, int]:
    """Returns (digits, point) with `digits` containing no leading or trailing zeros
    (unless the value is exactly zero) such that ``n == 0.<digits> * 10**point`` -- this
    is exactly the (s, n) pair from the ECMA-262 Number::toString algorithm (s = the
    digit string, n = the decimal point position). `repr(n)` already gives Python's
    shortest-round-trip digit sequence for a double, which is the same digit sequence
    JS's shortest-round-trip algorithm produces, so parsing it via Decimal and then
    reformatting per the ECMA rules below reproduces JS's Number::toString exactly,
    including for magnitudes where Python and JS disagree about *when* to switch to
    exponential notation.
    """
    d = Decimal(repr(n))
    _sign, digit_tuple, exponent = d.as_tuple()
    digits = "".join(str(x) for x in digit_tuple)
    stripped = digits.rstrip("0")
    if stripped == "":
        return "0", 1
    removed = len(digits) - len(stripped)
    exponent = int(exponent) + removed
    point = len(stripped) + exponent
    return stripped, point


def _format_js_number(n: int | float) -> str:
    """Formats a number exactly as JS's ``Number.prototype.toString`` (equivalently,
    ``JSON.stringify``) would: no distinction between integers and whole-number floats
    ("1" not "1.0"), shortest round-trip decimal digits, and JS's own thresholds for
    switching to exponential notation.
    """
    if isinstance(n, int):
        return str(n)
    if n == 0.0:
        return "0"
    sign = "-" if n < 0 else ""
    digits, point = _format_js_digits_and_point(abs(n))
    k = len(digits)
    if k <= point <= 21:
        return sign + digits + "0" * (point - k)
    if 0 < point <= 21:
        return sign + digits[:point] + "." + digits[point:]
    if -6 < point <= 0:
        return sign + "0." + "0" * (-point) + digits
    exp_val = point - 1
    mantissa = digits[0] + ("." + digits[1:] if k > 1 else "")
    exp_sign = "+" if exp_val >= 0 else "-"
    return f"{sign}{mantissa}e{exp_sign}{abs(exp_val)}"


def _escape_json_string(s: str) -> str:
    """JSON string escaping matching ``JSON.stringify``: control characters are
    escaped, but non-ASCII characters are written literally (no ``\\uXXXX`` escaping),
    since JSON text is UTF-8 and JS's stringify does not ASCII-escape by default.
    """
    out: list[str] = ['"']
    for ch in s:
        code = ord(ch)
        if ch == '"':
            out.append('\\"')
        elif ch == "\\":
            out.append("\\\\")
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        elif ch == "\b":
            out.append("\\b")
        elif ch == "\f":
            out.append("\\f")
        elif code < 0x20:
            out.append(f"\\u{code:04x}")
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def _write_json(value: JsonValue, indent: int) -> str:
    """Recursive pretty-printer reproducing ``JSON.stringify(value, null, 2)``."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return _format_js_number(value)
    if isinstance(value, str):
        return _escape_json_string(value)
    if isinstance(value, dict):
        if not value:
            return "{}"
        pad = "  " * indent
        pad_inner = "  " * (indent + 1)
        items = [
            f"{pad_inner}{_escape_json_string(k)}: {_write_json(v, indent + 1)}" for k, v in value.items()
        ]
        return "{\n" + ",\n".join(items) + "\n" + pad + "}"
    if isinstance(value, list):
        if not value:
            return "[]"
        pad = "  " * indent
        pad_inner = "  " * (indent + 1)
        items = [f"{pad_inner}{_write_json(v, indent + 1)}" for v in value]
        return "[\n" + ",\n".join(items) + "\n" + pad + "]"
    raise TypeError(f"Cannot serialize value of type {type(value)!r} to JSON.")  # pragma: no cover


# ---------------------------------------------------------------------------
# Deserialization: structural validation
# ---------------------------------------------------------------------------


class ValidationError(Exception):
    """Internal-only: carries a machine-readable code and a precise path to the
    failure.
    """

    def __init__(self, code: str, message: str, path: str) -> None:
        super().__init__(message)
        self.code = code
        self.path = path


def _describe_type(value: object) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return type(value).__name__  # pragma: no cover


def _expect_object(value: object, path: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise ValidationError("not-an-object", f'Expected an object at "{path}", got {_describe_type(value)}.', path)
    return value


def _expect_array(value: object, path: str) -> list[object]:
    if not isinstance(value, list):
        raise ValidationError("not-an-array", f'Expected an array at "{path}", got {_describe_type(value)}.', path)
    return value


def _expect_string(value: object, path: str) -> str:
    if not isinstance(value, str):
        raise ValidationError("invalid-type", f'Expected a string at "{path}", got {_describe_type(value)}.', path)
    return value


def _expect_boolean(value: object, path: str) -> bool:
    if not isinstance(value, bool):
        raise ValidationError("invalid-type", f'Expected a boolean at "{path}", got {_describe_type(value)}.', path)
    return value


def _expect_number(value: object, path: str) -> int | float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValidationError("invalid-type", f'Expected a number at "{path}", got {_describe_type(value)}.', path)
    if not math.isfinite(value) or abs(value) > LARGEST_NUMBER:
        raise ValidationError("invalid-value", f'Expected a finite number at "{path}", got {value}.', path)
    return value


def _expect_integer(value: object, path: str) -> int:
    n = _expect_number(value, path)
    if not float(n).is_integer():
        raise ValidationError("invalid-value", f'Expected an integer at "{path}", got {n}.', path)
    return int(n)


def _expect_place(value: object, path: str) -> int:
    """A column, a row, or a count of them. Off the board is allowed -- DRC reports it --
    but not so far off that nothing can be there (``geometry.LARGEST_GRID``)."""
    n = _expect_integer(value, path)
    if abs(n) > LARGEST_GRID:
        raise ValidationError(
            "invalid-value",
            f'Expected a place within {LARGEST_GRID} holes of the board\'s corner at "{path}", got {n}.',
            path,
        )
    return n


def _expect_enum(value: object, path: str, allowed: tuple[str, ...]) -> str:
    s = _expect_string(value, path)
    if s not in allowed:
        options = ", ".join(f'"{a}"' for a in allowed)
        raise ValidationError(
            "invalid-value", f'Expected one of {options} at "{path}", got {json.dumps(s)}.', path
        )
    return s


def _require_field(obj: dict[str, object], key: str, parent_path: str) -> object:
    """Note: a JSON ``null`` is a *present* value, not a missing one -- it will fail
    whichever ``_expect_*`` validator receives it, with an ``invalid-type`` error, not
    ``missing-field``. Only an absent key is ``missing-field``.
    """
    if key not in obj:
        # The full path in the sentence, as every neighbouring message has: "cols" is
        # missing from somewhere, and "board.cols" says where.
        where = _field_path(parent_path, key)
        raise ValidationError("missing-field", f'Missing required field "{where}".', where)
    return obj[key]


def _check_unknown_keys(obj: dict[str, object], known: tuple[str, ...], path: str, warnings: list[str]) -> None:
    """Emits a warning (not an error) naming any property not part of the schema at
    `path`.
    """
    for key in obj:
        if key not in known:
            warnings.append(f'Unknown property "{_field_path(path, key)}" was ignored.')


#: Read off the model's own Literals rather than spelled again: the solderable breadboard
#: was added to ``BoardType`` and to nothing here, and every board of it saved and then
#: refused to open. ``get_args`` works on these because they are ``TypeAlias``es (model.py).
BOARD_TYPES: tuple[BoardType, ...] = get_args(BoardType)
BOARD_MATERIALS: tuple[BoardMaterial, ...] = get_args(BoardMaterial)
BOARD_MASKS: tuple[BoardMask, ...] = get_args(BoardMask)
BOARD_FINISHES: tuple[BoardFinish, ...] = get_args(BoardFinish)
FINGER_SHAPES: tuple[FingerShape, ...] = get_args(FingerShape)
LETTER_EDGES: tuple[LetterEdges, ...] = get_args(LetterEdges)
NUMBER_EDGES: tuple[NumberEdges, ...] = get_args(NumberEdges)
STRIP_AXES: tuple[str, ...] = ("horizontal", "vertical")
PAD_SHAPES: tuple[PadShape, ...] = ("round", "oblong")
PAD_AXES: tuple[PadAxis, ...] = ("horizontal", "vertical")
BOARD_FACES: tuple[BoardFace, ...] = ("top", "bottom", "both")
BOARD_EDGES: tuple[BoardEdge, ...] = ("top", "bottom", "left", "right")
BOARD_SIDES: tuple[BoardSide, ...] = ("top", "bottom")
SOLDER_BUILDUPS: tuple[SolderBuildup, ...] = ("light", "normal", "heavy")
SPINE_MATERIALS: tuple[str, ...] = ("tinned-copper", "lead-offcut")
CONDUCTOR_KINDS: tuple[str, ...] = (
    "lead-bend",
    "solder-trace",
    "solder-trace-wired",
    "bare-wire",
    "insulated-wire",
    "top-jumper",
    "strip",
)
NET_CLASSES: tuple[NetClass, ...] = ("power", "ground", "signal")
PART_SYMBOLS: tuple[PartSymbol, ...] = (
    "npn", "pnp", "nmos", "pmos", "njf", "zener", "fuse", "potentiometer", "led", "battery", "jack",
    "regulator", "relay", "switch", "button", "buzzer", "inductor", "motor", "optocoupler",
)


def _parse_pin_names(obj: dict[str, object], path: str) -> PinNames:
    """``pinNames``, if present: an object of pin number to name, both text.

    Normalized on the way in, so a hand-edited file with keys out of order or a name
    padded with spaces reads as the same part the application would have written.
    """
    raw = obj.get("pinNames")
    if raw is None:
        return ()
    field_path = _field_path(path, "pinNames")
    names = _expect_object(raw, field_path)
    pairs = [
        (number, _expect_string(name, _field_path(field_path, number)))
        for number, name in names.items()
    ]
    try:
        return normalized_pin_names(pairs)
    except ValueError as err:
        raise ValidationError("invalid-value", f"{err} (at \"{field_path}\")", field_path) from err


def _parse_pin_roles(obj: dict[str, object], path: str) -> PinRoles:
    """``pinRoles``, if present: an object of pin number to role.

    Refused at load for what a command refuses (``normalized_pin_roles``): a role that is
    not one, a blank pin number. Whether the roles cover the package's pins is not asked
    here -- it takes the footprint registry, and a file is opened under whatever version of
    it the reader has -- so the sheet and ERC report it instead.
    """
    raw = obj.get("pinRoles")
    if raw is None:
        return ()
    field_path = _field_path(path, "pinRoles")
    roles = _expect_object(raw, field_path)
    pairs = [
        (number, _expect_string(role, _field_path(field_path, number)))
        for number, role in roles.items()
    ]
    try:
        return normalized_pin_roles(pairs)
    except ValueError as err:
        raise ValidationError("invalid-value", f"{err} (at \"{field_path}\")", field_path) from err


def _parse_note(obj: dict[str, object], path: str) -> str:
    raw = obj.get("note")
    if raw is None:
        return ""
    return _expect_string(raw, _field_path(path, "note"))


def _parse_part_symbol(obj: dict[str, object], path: str) -> PartSymbol | None:
    raw = obj.get("symbol")
    if raw is None:
        return None
    return _expect_enum(raw, _field_path(path, "symbol"), PART_SYMBOLS)  # type: ignore[return-value]


def _parse_hole(raw: object, path: str, warnings: list[str]) -> HoleCoord:
    obj = _expect_object(raw, path)
    _check_unknown_keys(obj, HOLE_KEY_ORDER, path, warnings)
    return HoleCoord(
        col=_expect_place(_require_field(obj, "col", path), _field_path(path, "col")),
        row=_expect_place(_require_field(obj, "row", path), _field_path(path, "row")),
    )


def _parse_rotation(value: object, path: str) -> Rotation:
    n = _expect_integer(value, path)
    if n not in VALID_ROTATIONS:
        raise ValidationError(
            "invalid-value", f'Expected rotation to be one of 0, 90, 180, 270 at "{path}", got {n}.', path
        )
    return n


def _parse_meta(raw: object, warnings: list[str]) -> DocumentMeta:
    path = "meta"
    obj = _expect_object(raw, path)
    _check_unknown_keys(obj, META_KEY_ORDER, path, warnings)
    return DocumentMeta(
        name=_expect_string(_require_field(obj, "name", path), _field_path(path, "name")),
        created=_expect_string(_require_field(obj, "created", path), _field_path(path, "created")),
        modified=_expect_string(_require_field(obj, "modified", path), _field_path(path, "modified")),
    )


def _parse_board_text(raw: object, path: str, warnings: list[str]) -> BoardText:
    obj = _expect_object(raw, path)
    _check_unknown_keys(obj, BOARD_TEXT_KEY_ORDER, path, warnings)
    along_raw = obj.get("along")
    height_raw = obj.get("heightMm")
    face_raw = obj.get("face")
    return BoardText(
        text=_expect_string(_require_field(obj, "text", path), _field_path(path, "text")),
        edge=_expect_enum(_require_field(obj, "edge", path), _field_path(path, "edge"), BOARD_EDGES),  # type: ignore[arg-type]
        along=0.5 if along_raw is None else float(_expect_number(along_raw, _field_path(path, "along"))),
        height_mm=(
            1.2 if height_raw is None
            else float(_expect_number(height_raw, _field_path(path, "heightMm")))
        ),
        face="top" if face_raw is None else _expect_enum(face_raw, _field_path(path, "face"), ("top", "bottom")),  # type: ignore[arg-type]
    )


def _parse_board_labels(raw: object, path: str, warnings: list[str]) -> BoardLabels:
    obj = _expect_object(raw, path)
    _check_unknown_keys(obj, BOARD_LABELS_KEY_ORDER, path, warnings)
    face_raw = obj.get("face")
    row_digits_raw = obj.get("rowDigits")
    row_digits = (
        1 if row_digits_raw is None else _expect_integer(row_digits_raw, _field_path(path, "rowDigits"))
    )
    if row_digits < 1:
        raise ValidationError(
            "invalid-value",
            f'A printed row label cannot be narrower than one digit, got {row_digits}.',
            _field_path(path, "rowDigits"),
        )
    all_edges_raw = obj.get("allEdges")
    columns_raw = obj.get("columns")
    rows_raw = obj.get("rows")
    labels = BoardLabels(
        face="both" if face_raw is None else _expect_enum(face_raw, _field_path(path, "face"), BOARD_FACES),  # type: ignore[arg-type]
        row_digits=row_digits,
        all_edges=(
            True if all_edges_raw is None else _expect_boolean(all_edges_raw, _field_path(path, "allEdges"))
        ),
        columns=(
            None
            if columns_raw is None
            else _parse_axis_legend(columns_raw, _field_path(path, "columns"), warnings)
        ),
        rows=None if rows_raw is None else _parse_axis_legend(rows_raw, _field_path(path, "rows"), warnings),
        letter_edges=(
            None if obj.get("letterEdges") is None
            else _expect_enum(obj["letterEdges"], _field_path(path, "letterEdges"), LETTER_EDGES)  # type: ignore[arg-type]
        ),
        number_edges=(
            None if obj.get("numberEdges") is None
            else _expect_enum(obj["numberEdges"], _field_path(path, "numberEdges"), NUMBER_EDGES)  # type: ignore[arg-type]
        ),
        use_as_addresses=(
            False
            if obj.get("useAsAddresses") is None
            else _expect_boolean(obj["useAsAddresses"], _field_path(path, "useAsAddresses"))
        ),
    )
    # What board.set refuses, in its words: a legend no board can print does not load.
    if (problem := legend_problem(labels)) is not None:
        raise ValidationError("invalid-value", problem, path)
    return labels


def _parse_axis_legend(raw: object, path: str, warnings: list[str]) -> AxisLegend:
    obj = _expect_object(raw, path)
    _check_unknown_keys(obj, AXIS_LEGEND_KEY_ORDER, path, warnings)
    runs_path = _field_path(path, "runs")
    runs: list[tuple[str, str]] = []
    for i, run_raw in enumerate(_expect_array(_require_field(obj, "runs", path), runs_path)):
        run_path = _index_path(runs_path, i)
        pair = _expect_array(run_raw, run_path)
        if len(pair) != 2:
            raise ValidationError(
                "invalid-value",
                f"A printed run is its first and last label, two of them; got {len(pair)}.",
                run_path,
            )
        runs.append(
            (
                _expect_string(pair[0], _index_path(run_path, 0)),
                _expect_string(pair[1], _index_path(run_path, 1)),
            )
        )
    every_raw = obj.get("every")
    digits_raw = obj.get("digits")
    letters_raw = obj.get("letters")
    return AxisLegend(
        runs=tuple(runs),
        every=1 if every_raw is None else _expect_integer(every_raw, _field_path(path, "every")),
        digits=1 if digits_raw is None else _expect_integer(digits_raw, _field_path(path, "digits")),
        # Not checked against the styles here: ``legend_problem`` refuses an unknown one in
        # the same words ``board.set`` uses.
        letters=(
            "spreadsheet"
            if letters_raw is None
            else cast("LegendLetters", _expect_string(letters_raw, _field_path(path, "letters")))
        ),
    )


def _parse_board(raw: object, warnings: list[str]) -> Board:
    path = "board"
    obj = _expect_object(raw, path)
    _check_unknown_keys(obj, BOARD_KEY_ORDER, path, warnings)

    strip_axis_raw = obj.get("stripAxis")
    strip_axis = (
        None if strip_axis_raw is None else _expect_enum(strip_axis_raw, _field_path(path, "stripAxis"), STRIP_AXES)
    )

    pad_shape_raw = obj.get("padShape")
    pad_shape = (
        "round" if pad_shape_raw is None else _expect_enum(pad_shape_raw, _field_path(path, "padShape"), PAD_SHAPES)
    )
    pad_length_raw = obj.get("padLength")
    pad_length = (
        None if pad_length_raw is None else _expect_number(pad_length_raw, _field_path(path, "padLength"))
    )
    pad_axis_raw = obj.get("padAxis")
    pad_axis = (
        "vertical" if pad_axis_raw is None else _expect_enum(pad_axis_raw, _field_path(path, "padAxis"), PAD_AXES)
    )
    borders: dict[str, float] = {}
    for key, attr in (("borderXMm", "border_x_mm"), ("borderYMm", "border_y_mm")):
        raw = obj.get(key)
        value = 0.0 if raw is None else _expect_number(raw, _field_path(path, key))
        if value < 0:
            raise ValidationError(
                "invalid-value",
                f"A board border cannot be negative, got {value}.",
                _field_path(path, key),
            )
        borders[attr] = float(value)
    single_sided_raw = obj.get("singleSided")
    single_sided = (
        False if single_sided_raw is None else _expect_boolean(single_sided_raw, _field_path(path, "singleSided"))
    )

    labels_raw = obj.get("labels")
    labels = (
        None
        if labels_raw is None
        else _parse_board_labels(labels_raw, _field_path(path, "labels"), warnings)
    )

    narrow_raw = obj.get("narrowChannelCols")
    narrow_channel_cols = (
        0 if narrow_raw is None else _expect_integer(narrow_raw, _field_path(path, "narrowChannelCols"))
    )
    printed_raw = obj.get("printed")
    printed = (
        ()
        if printed_raw is None
        else tuple(
            _parse_board_text(item, f"{_field_path(path, 'printed')}[{index}]", warnings)
            for index, item in enumerate(
                _expect_array(printed_raw, _field_path(path, "printed"))
            )
        )
    )
    mask_raw = obj.get("mask")
    mask = None if mask_raw is None else _expect_enum(mask_raw, _field_path(path, "mask"), BOARD_MASKS)
    finish_raw = obj.get("finish")
    finish = (
        None if finish_raw is None
        else _expect_enum(finish_raw, _field_path(path, "finish"), BOARD_FINISHES)
    )

    pad_diameter = _expect_number(_require_field(obj, "padDiameter", path), _field_path(path, "padDiameter"))
    # A warning, not an error, for the same reason a diagonal solder-trace step is one:
    # a hand-edited file must still open. `geometry.pad_extent_mm` falls back to a round
    # pad, so the board draws and checks sensibly meanwhile.
    if pad_shape == "oblong" and (pad_length is None or pad_length <= pad_diameter):
        warnings.append(
            f'board.padShape is "oblong" but padLength is '
            f"{'missing' if pad_length is None else pad_length}, which is not longer than the "
            f"{pad_diameter} mm pad width. The pads will be treated as round until it is."
        )

    cols = _expect_integer(_require_field(obj, "cols", path), _field_path(path, "cols"))
    rows = _expect_integer(_require_field(obj, "rows", path), _field_path(path, "rows"))
    pitch = _expect_number(_require_field(obj, "pitch", path), _field_path(path, "pitch"))
    drill_diameter = _expect_number(
        _require_field(obj, "drillDiameter", path), _field_path(path, "drillDiameter")
    )
    # The same facts ``board.set`` refuses (commands._SetBoard), refused here for the
    # same reason: a file with a zero pitch used to load without a word, and then every
    # repaint divided by it. Refused rather than warned about, because nothing on such a
    # board can be drawn, and a board a user cannot see is not one they can repair.
    if (problem := board_size_problem(cols, rows)) is not None:
        raise ValidationError("invalid-board", problem, path)
    if pitch <= 0 or pad_diameter <= 0 or drill_diameter <= 0:
        raise ValidationError(
            "invalid-board",
            f"Pitch and pad/drill diameters must be positive; got pitch {pitch}, pad "
            f"{pad_diameter}, drill {drill_diameter}.",
            path,
        )
    if drill_diameter >= pad_diameter:
        raise ValidationError(
            "invalid-board",
            f"The {drill_diameter} mm drill is not smaller than the {pad_diameter} mm pad, "
            f"which leaves no copper ring to solder to.",
            path,
        )

    board = Board(
        type=_expect_enum(_require_field(obj, "type", path), _field_path(path, "type"), BOARD_TYPES),  # type: ignore[arg-type]
        cols=cols,
        rows=rows,
        pitch=pitch,
        thickness=_expect_number(_require_field(obj, "thickness", path), _field_path(path, "thickness")),
        material=_expect_enum(_require_field(obj, "material", path), _field_path(path, "material"), BOARD_MATERIALS),  # type: ignore[arg-type]
        pad_diameter=pad_diameter,
        drill_diameter=drill_diameter,
        strip_axis=strip_axis,  # type: ignore[arg-type]
        pad_shape=pad_shape,  # type: ignore[arg-type]
        pad_length=pad_length,
        pad_axis=pad_axis,  # type: ignore[arg-type]
        border_x_mm=borders["border_x_mm"],
        border_y_mm=borders["border_y_mm"],
        single_sided=single_sided,
        labels=labels,
        narrow_channel_cols=narrow_channel_cols,
        mask=mask,  # type: ignore[arg-type]
        finish=finish,  # type: ignore[arg-type]
        printed=printed,
    )
    if (problem := board_problem(board)) is not None:
        raise ValidationError("invalid-board", problem, path)
    if (problem := board_labels_problem(board)) is not None:
        raise ValidationError("invalid-board", problem, _field_path(path, "labels"))
    # What board.set refuses, in its words.
    if (problem := board_text_problem(board)) is not None:
        raise ValidationError("invalid-board", problem, _field_path(path, "printed"))
    return board


def _parse_mounting_hole(raw: object, path: str, warnings: list[str]) -> MountingHole:
    obj = _expect_object(raw, path)
    _check_unknown_keys(obj, MOUNTING_HOLE_KEY_ORDER, path, warnings)
    diameter_raw = obj.get("diameter")
    head_raw = obj.get("headDiameter")
    return MountingHole(
        id=_expect_string(_require_field(obj, "id", path), _field_path(path, "id")),
        at=_parse_hole(_require_field(obj, "at", path), _field_path(path, "at"), warnings),
        offset_x_mm=(
            0.0 if obj.get("offsetXMm") is None
            else _expect_number(obj["offsetXMm"], _field_path(path, "offsetXMm"))
        ),
        offset_y_mm=(
            0.0 if obj.get("offsetYMm") is None
            else _expect_number(obj["offsetYMm"], _field_path(path, "offsetYMm"))
        ),
        diameter=(
            3.2 if diameter_raw is None else _expect_number(diameter_raw, _field_path(path, "diameter"))
        ),
        head_diameter=(
            6.0 if head_raw is None else _expect_number(head_raw, _field_path(path, "headDiameter"))
        ),
    )


def _parse_edge_connector(raw: object, path: str, warnings: list[str]) -> EdgeConnector:
    obj = _expect_object(raw, path)
    _check_unknown_keys(obj, EDGE_CONNECTOR_KEY_ORDER, path, warnings)
    width_raw = obj.get("fingerWidth")
    length_raw = obj.get("fingerLength")
    face_raw = obj.get("face")
    return EdgeConnector(
        id=_expect_string(_require_field(obj, "id", path), _field_path(path, "id")),
        edge=_expect_enum(_require_field(obj, "edge", path), _field_path(path, "edge"), BOARD_EDGES),  # type: ignore[arg-type]
        start=_expect_place(_require_field(obj, "start", path), _field_path(path, "start")),
        count=_expect_place(_require_field(obj, "count", path), _field_path(path, "count")),
        finger_width=(
            2.0 if width_raw is None else _expect_number(width_raw, _field_path(path, "fingerWidth"))
        ),
        finger_length=(
            None if length_raw is None else _expect_number(length_raw, _field_path(path, "fingerLength"))
        ),
        inset_mm=(
            0.0 if obj.get("insetMm") is None
            else _expect_number(obj["insetMm"], _field_path(path, "insetMm"))
        ),
        face="both" if face_raw is None else _expect_enum(face_raw, _field_path(path, "face"), BOARD_FACES),  # type: ignore[arg-type]
        outside=(
            False if obj.get("outside") is None
            else _expect_boolean(obj["outside"], _field_path(path, "outside"))
        ),
        shape=(
            "rounded" if obj.get("shape") is None
            else _expect_enum(obj["shape"], _field_path(path, "shape"), FINGER_SHAPES)  # type: ignore[arg-type]
        ),
    )


def _parse_component(raw: object, path: str, warnings: list[str]) -> ComponentInstance:
    obj = _expect_object(raw, path)
    _check_unknown_keys(obj, COMPONENT_KEY_ORDER, path, warnings)
    side = cast(BoardSide, _expect_enum(obj.get("side", "top"), _field_path(path, "side"), BOARD_SIDES))
    mirrored = _expect_boolean(_require_field(obj, "mirrored", path), _field_path(path, "mirrored"))
    if side == "bottom" and not mirrored:
        # A part turned over onto the solder side has its pins reflected; one that says
        # otherwise has one meaning, so it is given it and the load says so, where
        # ``component.setSide`` would refuse to make it.
        warnings.append(
            f'"{path}" is on the solder side but not mirrored; it was mirrored, since a part '
            "put in from underneath has its pins reflected."
        )
        mirrored = True
    lost = _is_out_of_reach(obj.get("offBoardAt"))
    if lost:
        warnings.append(_too_far_off(_field_path(path, "offBoardAt")))
    return ComponentInstance(
        id=_expect_string(_require_field(obj, "id", path), _field_path(path, "id")),
        ref=_expect_string(_require_field(obj, "ref", path), _field_path(path, "ref")),
        value=_expect_string(_require_field(obj, "value", path), _field_path(path, "value")),
        footprint_id=_expect_string(_require_field(obj, "footprintId", path), _field_path(path, "footprintId")),
        anchor=_parse_hole(_require_field(obj, "anchor", path), _field_path(path, "anchor"), warnings),
        rotation=_parse_rotation(_require_field(obj, "rotation", path), _field_path(path, "rotation")),
        mirrored=mirrored,
        locked=_expect_boolean(_require_field(obj, "locked", path), _field_path(path, "locked")),
        pin_names=_parse_pin_names(obj, path),
        symbol=_parse_part_symbol(obj, path),
        note=_parse_note(obj, path),
        side=side,
        pin_roles=_parse_pin_roles(obj, path),
        off_board_at=(
            _parse_point(obj["offBoardAt"], _field_path(path, "offBoardAt"), warnings)
            if "offBoardAt" in obj and not lost
            else None
        ),
    )


def _parse_part(raw: object, path: str, warnings: list[str]) -> SchematicPart:
    obj = _expect_object(raw, path)
    _check_unknown_keys(obj, PART_KEY_ORDER, path, warnings)
    return SchematicPart(
        id=_expect_string(_require_field(obj, "id", path), _field_path(path, "id")),
        ref=_expect_string(_require_field(obj, "ref", path), _field_path(path, "ref")),
        value=_expect_string(_require_field(obj, "value", path), _field_path(path, "value")),
        footprint_id=_expect_string(
            _require_field(obj, "footprintId", path), _field_path(path, "footprintId")
        ),
        pin_names=_parse_pin_names(obj, path),
        symbol=_parse_part_symbol(obj, path),
        note=_parse_note(obj, path),
        pin_roles=_parse_pin_roles(obj, path),
    )


#: The furthest from its origin anything on the sheet, or beside the board, is kept: a sheet
#: of a hundred parts is one metre across. Wires are laid over the ground between two ends,
#: so an end a kilometre off took all the memory there was.
FURTHEST_MM = 5000.0


def _is_out_of_reach(raw: object) -> bool:
    """Whether any point in ``raw``, however deep, is past ``FURTHEST_MM``."""
    if isinstance(raw, list):
        return any(_is_out_of_reach(item) for item in raw)
    if not isinstance(raw, dict):
        return False
    return any(
        abs(value) > FURTHEST_MM
        if key in ("x", "y") and isinstance(value, (int, float))
        else _is_out_of_reach(value)
        for key, value in raw.items()
    )


def _within_reach(raw: list[object], name: str, warnings: list[str]) -> Iterator[tuple[int, object]]:
    """The items of the sheet's list ``name`` with their numbers, without those drawn too far
    off to be real. Left out with a warning and not refused: a drawing is not the circuit,
    and a part without a place on the sheet is given one."""
    for index, item in enumerate(raw):
        if _is_out_of_reach(item):
            warnings.append(_too_far_off(_index_path(name, index)))
        else:
            yield index, item


def _too_far_off(path: str) -> str:
    return f'"{path}" is more than {FURTHEST_MM / 1000:g} m away, so it was left out.'


def _parse_point(raw: object, path: str, warnings: list[str]) -> Point2:
    obj = _expect_object(raw, path)
    _check_unknown_keys(obj, POINT_KEY_ORDER, path, warnings)
    return Point2(
        x=_expect_number(_require_field(obj, "x", path), _field_path(path, "x")),
        y=_expect_number(_require_field(obj, "y", path), _field_path(path, "y")),
    )


#: What a ``sheet`` entry looked like for the few days a symbol's position was a CELL in a
#: grid the layout owned.
OLD_CELL_KEYS: frozenset[str] = frozenset({"col", "row"})


def _parse_symbol_placement(
    raw: object, path: str, warnings: list[str]
) -> SymbolPlacement | None:
    """One stored symbol position, or ``None`` for one written in the older shape.

    A CELL CANNOT BE CONVERTED, so it is dropped with a warning rather than refused. Its
    millimetres came out of a column width and a channel allocation computed from the whole
    netlist, by a layout that no longer arranges anything -- there is no sum that turns a
    (3, 2) into a place on a sheet. What is lost is where somebody dragged one symbol; what
    replaces it is the derived sheet they had before they dragged it, which is a press of
    Arrange away.

    Refused would be the much worse answer. ``sheet`` is omitted from the file when empty,
    so the only documents that can carry the old shape are ones saved in that same week --
    and locking somebody out of a board over where a symbol used to sit is not a trade
    anybody would make.
    """
    obj = _expect_object(raw, path)
    if OLD_CELL_KEYS & obj.keys():
        warnings.append(
            f'{path} places a symbol by "col" and "row", which is how sheet positions were '
            f"written before a symbol could be put anywhere on the sheet. It was dropped; "
            f"use Arrange the Sheet to lay the drawing out again."
        )
        return None
    _check_unknown_keys(obj, SYMBOL_PLACEMENT_KEY_ORDER, path, warnings)
    rotation = _expect_integer(obj.get("rotation", 0), _field_path(path, "rotation"))
    if rotation not in VALID_ROTATIONS:
        raise ValidationError(
            "sheet-rotation-invalid",
            f"A symbol may be turned by 0, 90, 180 or 270 degrees; this one says {rotation}.",
            _field_path(path, "rotation"),
        )
    return SymbolPlacement(
        id=_expect_string(_require_field(obj, "id", path), _field_path(path, "id")),
        at=_parse_point(_require_field(obj, "at", path), _field_path(path, "at"), warnings),
        rotation=rotation,
        mirrored=_expect_boolean(obj.get("mirrored", False), _field_path(path, "mirrored")),
        ref_offset=(
            _parse_point(obj["refOffset"], _field_path(path, "refOffset"), warnings)
            if "refOffset" in obj
            else None
        ),
        value_offset=(
            _parse_point(obj["valueOffset"], _field_path(path, "valueOffset"), warnings)
            if "valueOffset" in obj
            else None
        ),
    )


def _parse_sheet_wire(raw: object, path: str, warnings: list[str]) -> SheetWire:
    obj = _expect_object(raw, path)
    _check_unknown_keys(obj, SHEET_WIRE_KEY_ORDER, path, warnings)
    points = _expect_array(_require_field(obj, "path", path), _field_path(path, "path"))
    if len(points) < 2:
        raise ValidationError(
            "sheet-wire-too-short",
            "A wire on the sheet needs at least two points.",
            _field_path(path, "path"),
        )
    return SheetWire(
        a=_parse_net_node(_require_field(obj, "a", path), _field_path(path, "a"), warnings),
        b=_parse_net_node(_require_field(obj, "b", path), _field_path(path, "b"), warnings),
        path=tuple(
            _parse_point(point, _index_path(_field_path(path, "path"), i), warnings)
            for i, point in enumerate(points)
        ),
        tap=(
            _parse_net_node(obj["tap"], _field_path(path, "tap"), warnings)
            if "tap" in obj
            else None
        ),
    )


def _parse_loose_wire(raw: object, path: str, warnings: list[str]) -> LooseWire:
    obj = _expect_object(raw, path)
    _check_unknown_keys(obj, LOOSE_WIRE_KEY_ORDER, path, warnings)
    points = _expect_array(_require_field(obj, "path", path), _field_path(path, "path"))
    if len(points) < 2:
        raise ValidationError(
            "sheet-wire-too-short",
            "A wire on the sheet needs at least two points.",
            _field_path(path, "path"),
        )
    on: tuple[NetNode, NetNode] | None = None
    if "on" in obj:
        ends = _expect_array(obj["on"], _field_path(path, "on"))
        if len(ends) != 2:
            raise ValidationError(
                "loose-wire-on-invalid",
                "A wire's end on another wire names that wire by its two pins.",
                _field_path(path, "on"),
            )
        on = (
            _parse_net_node(ends[0], _index_path(_field_path(path, "on"), 0), warnings),
            _parse_net_node(ends[1], _index_path(_field_path(path, "on"), 1), warnings),
        )
    pin = _parse_net_node(obj["pin"], _field_path(path, "pin"), warnings) if "pin" in obj else None
    port = _expect_string(obj["port"], _field_path(path, "port")) if "port" in obj else None
    if sum(x is not None for x in (pin, on, port)) > 1:
        raise ValidationError(
            "loose-wire-two-starts",
            "A wire's first point is on one thing at most: a pin, a wire or a port.",
            path,
        )
    return LooseWire(
        id=_expect_string(_require_field(obj, "id", path), _field_path(path, "id")),
        path=tuple(
            _parse_point(point, _index_path(_field_path(path, "path"), i), warnings)
            for i, point in enumerate(points)
        ),
        pin=pin,
        on=on,
        port=port,
    )


def _parse_sheet_port(raw: object, path: str, warnings: list[str]) -> SheetPort:
    obj = _expect_object(raw, path)
    _check_unknown_keys(obj, SHEET_PORT_KEY_ORDER, path, warnings)
    kind = _expect_string(_require_field(obj, "kind", path), _field_path(path, "kind"))
    if kind not in SHEET_PORT_KINDS:
        raise ValidationError(
            "sheet-port-kind-invalid",
            f'"{kind}" is not a kind of port; expected one of {", ".join(SHEET_PORT_KINDS)}.',
            _field_path(path, "kind"),
        )
    name = _expect_string(_require_field(obj, "name", path), _field_path(path, "name"))
    if not name.strip():
        raise ValidationError(
            "sheet-port-unnamed",
            "A port on the sheet names the net it stands for, and this one names none.",
            _field_path(path, "name"),
        )
    links_path = _field_path(path, "links")
    links: list[PortLink] = []
    for i, item in enumerate(_expect_array(obj.get("links", []), links_path)):
        link_path = _index_path(links_path, i)
        link = _expect_object(item, link_path)
        _check_unknown_keys(link, PORT_LINK_KEY_ORDER, link_path, warnings)
        points = _expect_array(
            _require_field(link, "path", link_path), _field_path(link_path, "path")
        )
        if len(points) < 2:
            raise ValidationError(
                "sheet-wire-too-short",
                "A wire on the sheet needs at least two points.",
                _field_path(link_path, "path"),
            )
        links.append(
            PortLink(
                pin=_parse_net_node(
                    _require_field(link, "pin", link_path),
                    _field_path(link_path, "pin"),
                    warnings,
                ),
                path=tuple(
                    _parse_point(point, _index_path(_field_path(link_path, "path"), j), warnings)
                    for j, point in enumerate(points)
                ),
            )
        )
    return SheetPort(
        id=_expect_string(_require_field(obj, "id", path), _field_path(path, "id")),
        kind=kind,
        name=name,
        at=_parse_point(_require_field(obj, "at", path), _field_path(path, "at"), warnings),
        links=tuple(links),
    )


def _parse_sheet_note(raw: object, path: str, warnings: list[str]) -> SheetNote:
    obj = _expect_object(raw, path)
    _check_unknown_keys(obj, SHEET_NOTE_KEY_ORDER, path, warnings)
    kind = _expect_string(_require_field(obj, "kind", path), _field_path(path, "kind"))
    if kind not in SHEET_NOTE_KINDS:
        raise ValidationError(
            "sheet-note-kind-invalid",
            f'"{kind}" is not a kind of note; expected one of {", ".join(SHEET_NOTE_KINDS)}.',
            _field_path(path, "kind"),
        )
    return SheetNote(
        id=_expect_string(_require_field(obj, "id", path), _field_path(path, "id")),
        kind=kind,
        at=_parse_point(_require_field(obj, "at", path), _field_path(path, "at"), warnings),
        to=_parse_point(_require_field(obj, "to", path), _field_path(path, "to"), warnings),
        text=_expect_string(obj.get("text", ""), _field_path(path, "text")),
        size_mm=_expect_number(
            obj.get("sizeMm", DEFAULT_NOTE_SIZE_MM), _field_path(path, "sizeMm")
        ),
    )


def _parse_board_note(raw: object, path: str, warnings: list[str]) -> BoardNote:
    obj = _expect_object(raw, path)
    _check_unknown_keys(obj, BOARD_NOTE_KEY_ORDER, path, warnings)
    side = _expect_string(obj.get("side", "top"), _field_path(path, "side"))
    if side not in ("top", "bottom"):
        raise ValidationError(
            "invalid-value",
            f'A board label is on the "top" or the "bottom", not "{side}".',
            _field_path(path, "side"),
        )
    return BoardNote(
        id=_expect_string(_require_field(obj, "id", path), _field_path(path, "id")),
        text=_expect_string(_require_field(obj, "text", path), _field_path(path, "text")),
        at=_parse_hole(_require_field(obj, "at", path), _field_path(path, "at"), warnings),
        offset_x_mm=_expect_number(obj.get("offsetXMm", 0.0), _field_path(path, "offsetXMm")),
        offset_y_mm=_expect_number(obj.get("offsetYMm", 0.0), _field_path(path, "offsetYMm")),
        size_mm=_expect_number(
            obj.get("sizeMm", DEFAULT_BOARD_NOTE_SIZE_MM), _field_path(path, "sizeMm")
        ),
        rotation=_parse_rotation(obj.get("rotation", 0), _field_path(path, "rotation")),
        side=cast(BoardSide, side),
    )


def _validate_solder_trace_chain(c: SolderTraceConductor, path: str, warnings: list[str]) -> None:
    """Checks a solder-trace path against the orthogonal-chain invariant -- solder
    cannot reliably span a diagonal gap (PLAN.md Section 4.6, and the path doc comment
    on SolderTraceConductor in model.py).

    Deliberately a warning rather than an error: a hand-edited file must still load, so
    the user sees the problem in DRC instead of being locked out of their own project.
    Uses `validate_orthogonal_chain` from geometry.py -- the one and only adjacency
    check in the codebase -- rather than a bespoke one here.
    """
    result = validate_orthogonal_chain(c.path)
    if result.ok:
        return
    warnings.append(
        f"{_index_path(_field_path(path, 'path'), result.index)}: {result.reason} "
        f"The document still loaded -- this will be reported by DRC."
    )


def _parse_conductor(raw: object, path: str, warnings: list[str]) -> Conductor:
    obj = _expect_object(raw, path)
    _check_unknown_keys(obj, CONDUCTOR_KEY_ORDER, path, warnings)

    kind = _expect_enum(_require_field(obj, "kind", path), _field_path(path, "kind"), CONDUCTOR_KINDS)
    conductor_id = _expect_string(_require_field(obj, "id", path), _field_path(path, "id"))
    path_field_path = _field_path(path, "path")
    path_raw = _expect_array(_require_field(obj, "path", path), path_field_path)
    hole_path = tuple(_parse_hole(h, _index_path(path_field_path, i), warnings) for i, h in enumerate(path_raw))
    if not hole_path:
        # Not the short or diagonal trace that opens with a warning: this one is nowhere on
        # the board, so nothing can report it and the guide fails on it.
        raise ValidationError(
            "invalid-value", "A conductor needs at least two holes.", path_field_path
        )
    side = _expect_enum(_require_field(obj, "side", path), _field_path(path, "side"), BOARD_SIDES)
    net_id_raw = obj.get("netId")
    net_id = None if net_id_raw is None else _expect_string(net_id_raw, _field_path(path, "netId"))
    layer_z = _expect_integer(_require_field(obj, "layerZ", path), _field_path(path, "layerZ"))

    if kind in ("solder-trace", "solder-trace-wired"):
        # Either face since 0.25. A trace on the component side of a board with no pads
        # there still loads, as a conductor off the board does: DRC reports it
        # (no-copper-on-face), and the builder is not locked out of their own file.
        buildup = _expect_enum(_require_field(obj, "buildup", path), _field_path(path, "buildup"), SOLDER_BUILDUPS)
        spine_raw = obj.get("spine")
        spine: SpineSpec | None = None
        if spine_raw is not None:
            spine_path = _field_path(path, "spine")
            spine_obj = _expect_object(spine_raw, spine_path)
            _check_unknown_keys(spine_obj, SPINE_KEY_ORDER, spine_path, warnings)
            spine = SpineSpec(
                material=_expect_enum(  # type: ignore[arg-type]
                    _require_field(spine_obj, "material", spine_path), _field_path(spine_path, "material"), SPINE_MATERIALS
                ),
                gauge=_expect_number(_require_field(spine_obj, "gauge", spine_path), _field_path(spine_path, "gauge")),
            )
        solder_conductor = SolderTraceConductor(
            id=conductor_id,
            kind=kind,  # type: ignore[arg-type]
            path=hole_path,
            side=side,  # type: ignore[arg-type]
            layer_z=layer_z,
            buildup=buildup,  # type: ignore[arg-type]
            spine=spine,
            net_id=net_id,
        )
        _validate_solder_trace_chain(solder_conductor, path, warnings)
        return solder_conductor

    if kind in ("bare-wire", "insulated-wire", "top-jumper"):
        gauge_awg_raw = obj.get("gaugeAwg")
        gauge_awg = None if gauge_awg_raw is None else _expect_number(gauge_awg_raw, _field_path(path, "gaugeAwg"))
        color_raw = obj.get("color")
        color = None if color_raw is None else _expect_string(color_raw, _field_path(path, "color"))
        return WireConductor(
            id=conductor_id,
            kind=kind,  # type: ignore[arg-type]
            path=hole_path,
            side=side,  # type: ignore[arg-type]
            layer_z=layer_z,
            net_id=net_id,
            gauge_awg=gauge_awg,  # type: ignore[arg-type]
            color=color,
        )

    if kind == "lead-bend":
        if side != "bottom":
            raise ValidationError(
                "invalid-value",
                f'Conductors of kind "lead-bend" must have side "bottom", got "{side}".',
                _field_path(path, "side"),
            )
        component_id = _expect_string(_require_field(obj, "componentId", path), _field_path(path, "componentId"))
        pin_number = _expect_string(_require_field(obj, "pinNumber", path), _field_path(path, "pinNumber"))
        return LeadBendConductor(
            id=conductor_id,
            path=hole_path,
            component_id=component_id,
            pin_number=pin_number,
            net_id=net_id,
            layer_z=layer_z,
        )

    if kind == "strip":
        return StripConductor(
            id=conductor_id,
            path=hole_path,
            net_id=net_id,
            layer_z=layer_z,
            side=side,  # type: ignore[arg-type]
        )

    raise ValidationError("invalid-value", "Unhandled conductor kind.", _field_path(path, "kind"))  # pragma: no cover


def _parse_cut(raw: object, path: str, warnings: list[str]) -> TrackCut:
    obj = _expect_object(raw, path)
    _check_unknown_keys(obj, CUT_KEY_ORDER, path, warnings)
    return TrackCut(
        id=_expect_string(_require_field(obj, "id", path), _field_path(path, "id")),
        at=_parse_hole(_require_field(obj, "at", path), _field_path(path, "at"), warnings),
    )


def _parse_net_node(raw: object, path: str, warnings: list[str]) -> NetNode:
    obj = _expect_object(raw, path)
    _check_unknown_keys(obj, NET_NODE_KEY_ORDER, path, warnings)
    return NetNode(
        component_ref=_expect_string(_require_field(obj, "componentRef", path), _field_path(path, "componentRef")),
        pin=_expect_string(_require_field(obj, "pin", path), _field_path(path, "pin")),
    )


def _parse_net(raw: object, path: str, warnings: list[str]) -> Net:
    obj = _expect_object(raw, path)
    _check_unknown_keys(obj, NET_KEY_ORDER, path, warnings)
    nodes_path = _field_path(path, "nodes")
    nodes_raw = _expect_array(_require_field(obj, "nodes", path), nodes_path)
    nodes = tuple(_parse_net_node(n, _index_path(nodes_path, i), warnings) for i, n in enumerate(nodes_raw))
    current_a_raw = obj.get("currentA")
    current_a = None if current_a_raw is None else _expect_number(current_a_raw, _field_path(path, "currentA"))
    voltage_v_raw = obj.get("voltageV")
    voltage_v = None if voltage_v_raw is None else _expect_number(voltage_v_raw, _field_path(path, "voltageV"))
    preferred_raw = obj.get("preferredSide")
    preferred_side = (
        None
        if preferred_raw is None
        else _expect_enum(preferred_raw, _field_path(path, "preferredSide"), BOARD_SIDES)
    )
    return Net(
        id=_expect_string(_require_field(obj, "id", path), _field_path(path, "id")),
        name=_expect_string(_require_field(obj, "name", path), _field_path(path, "name")),
        nodes=nodes,
        net_class=_expect_enum(_require_field(obj, "class", path), _field_path(path, "class"), NET_CLASSES),  # type: ignore[arg-type]
        current_a=current_a,
        voltage_v=voltage_v,
        preferred_side=preferred_side,  # type: ignore[arg-type]
    )


# ---------------------------------------------------------------------------
# Format migrations
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Migration:
    from_version: int
    to_version: int
    migrate: Callable[[dict[str, object]], dict[str, object]]


#: Ordered chain of migrations, oldest first. Empty today because format version 1 is
#: the only version that has ever existed. The seam is built now, on purpose, so that
#: the day format 2 exists there is somewhere to put its migration -- retrofitting a
#: migration chain after users already have version-1 files on disk is how projects
#: lose data.
MIGRATIONS: tuple[_Migration, ...] = ()


def _migrate(doc: dict[str, object], from_version: int) -> dict[str, object]:
    current = doc
    version = from_version
    for step in MIGRATIONS:
        if version == step.from_version:
            current = step.migrate(current)
            version = step.to_version
    return current


# ---------------------------------------------------------------------------
# Top-level parse
# ---------------------------------------------------------------------------


def _parse_cable(
    raw: object, path: str, warnings: list[str], on_board: dict[str, set[str]]
) -> Cable:
    """A cable, whose ends have to RESOLVE: a board this file has, and a part placed on it.
    Refused otherwise, as a duplicated id is -- a cable to nowhere is a reference no command
    can mend. Pins are a command's to check (``system.cable_problem``), because only the
    footprint registry knows them and this module reads text."""
    obj = _expect_object(raw, path)
    _check_unknown_keys(obj, CABLE_KEY_ORDER, path, warnings)
    ends: list[CableEnd] = []
    for side in ("a", "b"):
        end_path = _field_path(path, side)
        end = _expect_object(_require_field(obj, side, path), end_path)
        _check_unknown_keys(end, CABLE_END_KEY_ORDER, end_path, warnings)
        board = _expect_string(_require_field(end, "board", end_path), _field_path(end_path, "board"))
        connector = _expect_string(
            _require_field(end, "connector", end_path), _field_path(end_path, "connector")
        )
        if connector not in on_board.get(board, set()):
            raise ValidationError(
                "unknown-reference",
                f'A cable end names part "{connector}" on board "{board}", which this file '
                f"does not have.",
                end_path,
            )
        ends.append(CableEnd(board=board, connector=connector))
    wires_path = _field_path(path, "wires")
    wires: list[CableWire] = []
    for index, item in enumerate(_expect_array(_require_field(obj, "wires", path), wires_path)):
        wire_path = _index_path(wires_path, index)
        wire = _expect_object(item, wire_path)
        _check_unknown_keys(wire, CABLE_WIRE_KEY_ORDER, wire_path, warnings)
        colour = wire.get("colour")
        gauge = wire.get("gaugeAwg")
        wires.append(
            CableWire(
                a_pin=_expect_string(_require_field(wire, "aPin", wire_path), _field_path(wire_path, "aPin")),
                b_pin=_expect_string(_require_field(wire, "bPin", wire_path), _field_path(wire_path, "bPin")),
                colour=None if colour is None else _expect_string(colour, _field_path(wire_path, "colour")),
                gauge_awg=None
                if gauge is None
                else int(_expect_number(gauge, _field_path(wire_path, "gaugeAwg"))),
            )
        )
    length = obj.get("lengthMm")
    note = obj.get("note", "")
    return Cable(
        id=_expect_string(_require_field(obj, "id", path), _field_path(path, "id")),
        ref=_expect_string(_require_field(obj, "ref", path), _field_path(path, "ref")),
        a=ends[0],
        b=ends[1],
        wires=tuple(wires),
        length_mm=None if length is None else _expect_number(length, _field_path(path, "lengthMm")),
        note=_expect_string(note, _field_path(path, "note")),
    )


def _parse_enclosure(raw: object, warnings: list[str]) -> Enclosure:
    """The case and its holes. A hole for a part the file does not have is kept and is said
    where the holes are shown (``enclosure.problems``), as is a case this version does not
    know: neither is a reason not to open somebody's board."""
    path = "enclosure"
    obj = _expect_object(raw, path)
    _check_unknown_keys(obj, ENCLOSURE_KEY_ORDER, path, warnings)
    size: CaseSize | None = None
    if "size" in obj:
        size_path = _field_path(path, "size")
        told = _expect_object(obj["size"], size_path)
        _check_unknown_keys(told, CASE_SIZE_KEY_ORDER, size_path, warnings)
        size = CaseSize(
            *(
                _expect_number(_require_field(told, name, size_path), _field_path(size_path, name))
                for name in CASE_SIZE_KEY_ORDER
            )
        )
    holes: list[PanelHole] = []
    holes_path = _field_path(path, "holes")
    for index, item in enumerate(_expect_array(_require_field(obj, "holes", path), holes_path)):
        at = _index_path(holes_path, index)
        hole = _expect_object(item, at)
        _check_unknown_keys(hole, PANEL_HOLE_KEY_ORDER, at, warnings)
        holes.append(
            PanelHole(
                side=cast(CaseSide, _expect_enum(_require_field(hole, "side", at), _field_path(at, "side"), get_args(CaseSide))),
                x=_expect_number(_require_field(hole, "x", at), _field_path(at, "x")),
                y=_expect_number(_require_field(hole, "y", at), _field_path(at, "y")),
                diameter=_expect_number(_require_field(hole, "diameter", at), _field_path(at, "diameter")),
                part=_expect_string(hole.get("part", ""), _field_path(at, "part")),
                turn=_expect_integer(hole.get("turn", 0), _field_path(at, "turn")),
                label=_expect_string(hole.get("label", ""), _field_path(at, "label")),
            )
        )
    return Enclosure(
        case=_expect_string(_require_field(obj, "case", path), _field_path(path, "case")),
        turned=_expect_boolean(obj.get("turned", False), _field_path(path, "turned")),
        size=size,
        holes=tuple(holes),
    )


def _parse_board_fields(
    container: dict[str, object],
    parent: str,
    warnings: list[str],
    seen_ids: set[str],
    seen_refs: set[str],
) -> dict[str, Any]:
    """One board's own fields (``system.BOARD_FIELDS``) -- the first board's at the top of
    the document, an extra board's under ``boards`` -- read by ONE set of rules, so a
    second board is refused exactly what the first is. ``seen_ids`` and ``seen_refs`` are
    the whole document's: ids are unique across every board, and so are references."""
    board = _parse_board(_require_field(container, "board", parent), warnings)

    components_path = _field_path(parent, "components")
    components_raw = _expect_array(_require_field(container, "components", parent), components_path)
    components = tuple(
        _parse_component(item, _index_path(components_path, i), warnings)
        for i, item in enumerate(components_raw)
    )
    # Each component is parsed on its own, so nothing above can see two of them. Two
    # sharing an id is refused: every command looks a component up by id and would find
    # the first, so the second is a part no edit can ever reach -- and the placer, which
    # moves the whole board as one command, refused the batch outright. A shared
    # REFERENCE is a warning, in the spirit of validate_orthogonal_chain: the board still
    # opens, and the wiring's ambiguity is said out loud.
    for index, component in enumerate(components):
        if component.id in seen_ids:
            raise ValidationError(
                "duplicate-id",
                f'Component id "{component.id}" appears more than once; ids must be unique.',
                _index_path(components_path, index),
            )
        seen_ids.add(component.id)
        if component.ref in seen_refs:
            warnings.append(
                f'Reference "{component.ref}" is used by more than one component. Every net '
                f"node names a part by reference, so the wiring cannot tell them apart."
            )
        seen_refs.add(component.ref)

    conductors_path = _field_path(parent, "conductors")
    conductors_raw = _expect_array(_require_field(container, "conductors", parent), conductors_path)
    conductors = tuple(
        _parse_conductor(item, _index_path(conductors_path, i), warnings)
        for i, item in enumerate(conductors_raw)
    )

    cuts_path = _field_path(parent, "cuts")
    cuts_raw = _expect_array(_require_field(container, "cuts", parent), cuts_path)
    cuts = tuple(_parse_cut(item, _index_path(cuts_path, i), warnings) for i, item in enumerate(cuts_raw))

    # Optional, unlike the arrays above: every file written before these features existed
    # simply has no such key, and requiring one would make this build unable to open its
    # own back catalogue. That is the same property that keeps the format version at 1.
    mounting_path = _field_path(parent, "mountingHoles")
    mounting_raw = _expect_array(container.get("mountingHoles", []), mounting_path)
    mounting_holes = tuple(
        _parse_mounting_hole(item, _index_path(mounting_path, i), warnings)
        for i, item in enumerate(mounting_raw)
    )

    connectors_path = _field_path(parent, "edgeConnectors")
    connectors_raw = _expect_array(container.get("edgeConnectors", []), connectors_path)
    edge_connectors = tuple(
        _parse_edge_connector(item, _index_path(connectors_path, i), warnings)
        for i, item in enumerate(connectors_raw)
    )

    notes_path = _field_path(parent, "boardNotes")
    board_notes_raw = _expect_array(container.get("boardNotes", []), notes_path)
    board_notes: list[BoardNote] = []
    seen_board_notes: set[str] = set()
    for index, item in enumerate(board_notes_raw):
        board_note = _parse_board_note(item, _index_path(notes_path, index), warnings)
        if board_note.id in seen_board_notes:
            raise ValidationError(
                "duplicate-id",
                f'Two labels on the board share the id "{board_note.id}".',
                _index_path(notes_path, index),
            )
        seen_board_notes.add(board_note.id)
        board_notes.append(board_note)

    height_path = _field_path(parent, "heightLimitMm")
    height_limit_raw = container.get("heightLimitMm")
    height_limit_mm = (
        None if height_limit_raw is None else _expect_number(height_limit_raw, height_path)
    )
    if height_limit_mm is not None and height_limit_mm <= 0:
        # A warning rather than a refusal, following validate_orthogonal_chain's example:
        # a hand-edited number nobody can build under should not lock the user out of the
        # rest of their board. Dropped, so the height rule stays quiet instead of
        # reporting every part on the board.
        warnings.append(
            f"{height_path} is {height_limit_mm}, which is not a height anything fits "
            f"under. Ignored; the board is treated as having no height limit."
        )
        height_limit_mm = None

    clearance_path = _field_path(parent, "bodyClearanceMm")
    clearance_raw = container.get("bodyClearanceMm")
    body_clearance_mm = (
        None if clearance_raw is None else _expect_number(clearance_raw, clearance_path)
    )
    clearance_problem = (
        None if body_clearance_mm is None else body_clearance_problem(body_clearance_mm)
    )
    if clearance_problem is not None:
        # Dropped with a warning, as a height limit nothing fits under is: a hand-edited
        # number should not lock anybody out of their board, and without it the parts are
        # judged exactly as before the setting existed.
        warnings.append(f"{clearance_path}: {clearance_problem} Ignored.")
        body_clearance_mm = None

    # What ``board.set`` refuses about a breadboard's features, refused here too: a bore
    # or a finger strip in a block of plastic describes no board anybody can hold, and a
    # solderable breadboard's pattern runs to the edge where a finger strip would go.
    board_path = _field_path(parent, "board")
    if is_breadboard(board) and mounting_holes:
        raise ValidationError("invalid-board", "A breadboard has no mounting holes.", board_path)
    if has_breadboard_pattern(board) and edge_connectors:
        raise ValidationError("invalid-board", "A breadboard has no edge connectors.", board_path)

    return {
        "board": board,
        "components": components,
        "conductors": conductors,
        "cuts": cuts,
        "mounting_holes": mounting_holes,
        "edge_connectors": edge_connectors,
        "board_notes": tuple(board_notes),
        "height_limit_mm": height_limit_mm,
        "body_clearance_mm": body_clearance_mm,
    }


def _parse_document(raw_input: object) -> tuple[PerfDocument, list[str]]:
    warnings: list[str] = []
    root = _expect_object(raw_input, "")

    format_version = _expect_integer(_require_field(root, "formatVersion", ""), "formatVersion")
    if format_version < 1:
        # No such version has ever existed, so this is a mangled field rather than an
        # old file -- and an old file is the only thing a migration knows what to do with.
        raise ValidationError(
            "format-invalid",
            f"formatVersion is {format_version}; the .perf format started at 1.",
            "formatVersion",
        )
    if format_version > CURRENT_FORMAT_VERSION:
        raise ValidationError(
            "format-too-new",
            f"This file was saved by a newer version of Perfboard Studio (file format {format_version}); "
            f"this build understands up to format {CURRENT_FORMAT_VERSION}. Please upgrade Perfboard Studio "
            f"to open it.",
            "formatVersion",
        )

    migrated = _migrate(root, format_version)
    _check_unknown_keys(migrated, DOCUMENT_KEY_ORDER, "", warnings)

    meta = _parse_meta(_require_field(migrated, "meta", ""), warnings)
    # One id space and one set of references across every board and the design: a net
    # node is a (ref, pin) and has to name one pin in the system.
    seen_ids: set[str] = set()
    seen_refs: set[str] = set()
    first = _parse_board_fields(migrated, "", warnings, seen_ids, seen_refs)
    board_name = _expect_string(migrated.get("boardName", ""), "boardName")

    parts_raw = _expect_array(migrated.get("parts", []), "parts")
    parts = tuple(
        _parse_part(item, _index_path("parts", i), warnings) for i, item in enumerate(parts_raw)
    )
    # The design's half of the same two rules: a part's id is unique across both lists
    # (placing moves it from one to the other), and a reference is unique across both.
    for index, part in enumerate(parts):
        if part.id in seen_ids:
            raise ValidationError(
                "duplicate-id",
                f'Part id "{part.id}" appears more than once; ids must be unique.',
                _index_path("parts", index),
            )
        seen_ids.add(part.id)
        if part.ref in seen_refs:
            warnings.append(
                f'Reference "{part.ref}" is used by more than one part or component, so '
                f"the wiring cannot tell them apart."
            )
        seen_refs.add(part.ref)

    nets_raw = _expect_array(_require_field(migrated, "nets", ""), "nets")
    nets = tuple(_parse_net(item, _index_path("nets", i), warnings) for i, item in enumerate(nets_raw))

    # THE GEOMETRY IS NOT THE CIRCUIT, so neither of these is checked against the netlist
    # on the way in. A wire whose two pins are no longer on one net is not an error in the
    # file -- it is a connection somebody removed, and the sheet simply stops drawing the
    # wire. Refusing to open the document over it would make disconnecting a pin a thing
    # that could lock somebody out of their board.
    wires_raw = _expect_array(migrated.get("sheetWires", []), "sheetWires")
    sheet_wires = tuple(
        _parse_sheet_wire(item, _index_path("sheetWires", index), warnings)
        for index, item in _within_reach(wires_raw, "sheetWires", warnings)
    )
    # A port, like a wire, is the drawing and not the circuit: a link to a pin that is not
    # on the net the port names is said below, once the nets are known, and not refused.
    ports_raw = _expect_array(migrated.get("sheetPorts", []), "sheetPorts")
    sheet_ports: list[SheetPort] = []
    seen_ports: set[str] = set()
    for index, item in _within_reach(ports_raw, "sheetPorts", warnings):
        port = _parse_sheet_port(item, _index_path("sheetPorts", index), warnings)
        if port.id in seen_ports:
            raise ValidationError(
                "duplicate-id",
                f'Two ports on the sheet share the id "{port.id}".',
                _index_path("sheetPorts", index),
            )
        seen_ports.add(port.id)
        sheet_ports.append(port)
    named = {net.name.strip().upper(): net for net in nets}
    for index, port in enumerate(sheet_ports):
        net = named.get(port.name.strip().upper())
        for i, link in enumerate(port.links):
            if net is None or link.pin not in net.nodes:
                warnings.append(
                    f"{_field_path(_index_path('sheetPorts', index), 'links')}[{i}]: "
                    f"{link.pin.component_ref}.{link.pin.pin} is not on {port.name}, so its "
                    f"wire to that {port.kind} is not drawn."
                )
    # A wire with an end on nothing joins nothing, so nothing it names can be wrong about
    # the circuit: a pin, wire or port it starts on that has gone is drawn as a free end.
    loose_raw = _expect_array(migrated.get("sheetLooseWires", []), "sheetLooseWires")
    sheet_loose: list[LooseWire] = []
    seen_loose: set[str] = set()
    for index, item in _within_reach(loose_raw, "sheetLooseWires", warnings):
        loose = _parse_loose_wire(item, _index_path("sheetLooseWires", index), warnings)
        if loose.id in seen_loose:
            raise ValidationError(
                "duplicate-id",
                f'Two wires on the sheet share the id "{loose.id}".',
                _index_path("sheetLooseWires", index),
            )
        seen_loose.add(loose.id)
        sheet_loose.append(loose)
    notes_raw = _expect_array(migrated.get("sheetNotes", []), "sheetNotes")
    sheet_notes: list[SheetNote] = []
    seen_notes: set[str] = set()
    for index, item in _within_reach(notes_raw, "sheetNotes", warnings):
        note = _parse_sheet_note(item, _index_path("sheetNotes", index), warnings)
        if note.id in seen_notes:
            raise ValidationError(
                "duplicate-id",
                f'Two notes on the sheet share the id "{note.id}".',
                _index_path("sheetNotes", index),
            )
        seen_notes.add(note.id)
        sheet_notes.append(note)

    # Every board after the first. Optional, and omitted when empty, so a board alone --
    # every document before several boards existed -- has no such key.
    boards_raw = _expect_array(migrated.get("boards", []), "boards")
    boards: list[ExtraBoard] = []
    seen_boards: set[str] = {FIRST_BOARD}
    for index, item in enumerate(boards_raw):
        path = _index_path("boards", index)
        entry = _expect_object(item, path)
        _check_unknown_keys(entry, EXTRA_BOARD_KEY_ORDER, path, warnings)
        board_id = _expect_string(_require_field(entry, "id", path), _field_path(path, "id"))
        if board_id in seen_boards:
            raise ValidationError(
                "duplicate-id",
                f'Board id "{board_id}" is used more than once, or is the first board\'s '
                f'own "{FIRST_BOARD}"; every board needs its own.',
                _field_path(path, "id"),
            )
        seen_boards.add(board_id)
        name = _expect_string(entry.get("name", ""), _field_path(path, "name"))
        own = _parse_board_fields(entry, path, warnings, seen_ids, seen_refs)
        boards.append(ExtraBoard(id=board_id, name=name, **own))

    # Read after every board, because the sheet is the whole system's: checked against the
    # first board alone, it threw away where the symbols of every other board's parts stand.
    sheet_raw = _expect_array(migrated.get("sheet", []), "sheet")
    sheet: list[SymbolPlacement] = []
    positioned: set[str] = set()
    for index, item in _within_reach(sheet_raw, "sheet", warnings):
        placement = _parse_symbol_placement(item, _index_path("sheet", index), warnings)
        if placement is None:
            continue
        if placement.id not in seen_ids:
            # A position for a part the document no longer has. A warning and a drop
            # rather than a refusal, following the same rule as a diagonal solder step: a
            # hand-edited or half-merged file must still open, and a position nobody can see
            # is not a reason to lock somebody out of their circuit.
            warnings.append(
                f'The sheet places a symbol for "{placement.id}", which is not a part or '
                f"a component in this document. Ignored."
            )
            continue
        if placement.id in positioned:
            warnings.append(
                f'The sheet places the symbol for "{placement.id}" more than once; only '
                f"the first is kept."
            )
            continue
        positioned.add(placement.id)
        sheet.append(placement)

    on_board: dict[str, set[str]] = {
        FIRST_BOARD: {c.id for c in first["components"]},
        **{extra.id: {c.id for c in extra.components} for extra in boards},
    }
    cables_raw = _expect_array(migrated.get("cables", []), "cables")
    cables: list[Cable] = []
    seen_cables: set[str] = set()
    for index, item in enumerate(cables_raw):
        cable = _parse_cable(item, _index_path("cables", index), warnings, on_board)
        if cable.id in seen_cables:
            raise ValidationError(
                "duplicate-id",
                f'Two cables share the id "{cable.id}".',
                _index_path("cables", index),
            )
        seen_cables.add(cable.id)
        cables.append(cable)

    document = PerfDocument(
        meta=meta,
        parts=parts,
        nets=nets,
        sheet=tuple(sheet),
        sheet_wires=sheet_wires,
        sheet_ports=tuple(sheet_ports),
        sheet_loose_wires=tuple(sheet_loose),
        sheet_notes=tuple(sheet_notes),
        boards=tuple(boards),
        cables=tuple(cables),
        enclosure=_parse_enclosure(migrated["enclosure"], warnings) if "enclosure" in migrated else None,
        board_name=board_name,
        **first,
        format_version=CURRENT_FORMAT_VERSION,
    )
    # What cable.add refuses, refused here too: one fact, two consumers. A file holding a
    # cable with no wires, or two wires on one pin, would otherwise open and then refuse
    # every command that checks the system it was merged into.
    for index, cable in enumerate(document.cables):
        if (problem := cable_problem(document, cable)) is not None:
            raise ValidationError("invalid-cable", problem, _index_path("cables", index))
    if document.enclosure is not None and (problem := enclosure_problem(document.enclosure)) is not None:
        raise ValidationError("invalid-enclosure", problem, "enclosure")
    return document, warnings


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def _reject_json_constant(token: str) -> float:
    """Passed to `json.loads` as `parse_constant`: Python's json module, unlike JSON
    itself (and unlike JS's `JSON.parse`), accepts the non-standard tokens `NaN`,
    `Infinity` and `-Infinity` by default. Rejecting them here keeps `invalid-json`
    behaviour identical to the TypeScript implementation, where such a file would
    simply fail to parse.
    """
    raise ValueError(f'Unexpected token "{token}" is not valid JSON.')


def deserialize_document(json_text: str) -> DeserializeOk | DeserializeErr:
    """Parses and validates a .perf file's contents. Never raises: JSON syntax errors
    and structural problems both come back as a `DeserializeErr` with a
    machine-readable `code` and, wherever the failure can be localized, a `path` such
    as `"components[3].anchor.col"`. Non-fatal issues (an unknown property, a
    solder-trace path with a diagonal step) are reported as `warnings` on a successful
    result rather than blocking the load -- a hand-edited file should still open.
    """
    try:
        raw = json.loads(json_text, parse_constant=_reject_json_constant)
    except (ValueError, RecursionError) as err:
        # RecursionError too: json.loads raises it on absurdly deep nesting, and "never
        # raises" has to include a file built to be absurd.
        return DeserializeErr(code="invalid-json", message=f"Could not parse file as JSON: {err}")

    try:
        document, warnings = _parse_document(raw)
        return DeserializeOk(document=document, warnings=tuple(warnings))
    except ValidationError as err:
        return DeserializeErr(code=err.code, message=str(err), path=err.path)


def parse_document_or_throw(json_text: str) -> PerfDocument:
    """Throwing variant of :func:`deserialize_document` for callers that want it."""
    result = deserialize_document(json_text)
    if not result.ok:
        location = f" (at {result.path})" if result.path is not None else ""
        raise ValueError(f"{result.code}: {result.message}{location}")
    return result.document
