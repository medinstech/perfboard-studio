"""Direct KiCad schematic (``.kicad_sch``) importer.

Reads KiCad 6/7/8/9 S-expression schematic files directly into Perfboard Studio's
:class:`KicadNetlistImport` model — reusing :func:`parse_sexpr` and returning the exact
same structure as :func:`parse_kicad_netlist`, so callers (GUI import, drag-and-drop,
MCP) can run ``plan_import`` and ``plan_refresh`` unchanged.

Supports single-sheet and hierarchical multi-sheet designs (via an optional caller-supplied
``sheet_loader`` callback), local/global/hierarchical labels, power symbols, KiCad 7/8/9
``(extends ...)`` derived symbols, ``(instances ...)`` reference/unit overrides, and
``(bus ...)`` / ``(bus_entry ...)`` vector connections.

This module is pure: string in, data out; no filesystem access.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from dataclasses import dataclass

from ..model import Net, NetNode
from .kicad import (
    ImportedComponent,
    KicadNetlistImport,
    _field_value,
    _find_child,
    _find_children,
    _is_tagged_list,
    infer_net_class,
    unescaped,
)
from .sexpr import SExpr, parse_sexpr

# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

_LocalCoordKey = tuple[int, int]  # (round(x * 100), round(y * 100)) -> 0.01 mm resolution
_CoordKey = tuple[str, int, int]  # (sheet_path, cx, cy)
_COLLINEAR_TOL_MM = 0.02
_MAX_SHEET_DEPTH = 16

# "D[0..7]", and "USB{DP DM}" or "{SDA SCL}". A brace after ~, _ or ^ is how KiCad writes an
# overbar, a subscript or a superscript, and is part of the name.
_MARKUP = r"[~^_]\{[^{}]*\}"
_BUS_RANGE_RE = re.compile(r"^([^\s\[\]]*)\[(\d+)\.\.(\d+)\]([+\-PN]?)$")
_BUS_GROUP_RE = re.compile(
    rf"^((?:{_MARKUP}|[^\s{{}}])*)(?<![~^_])\{{((?:{_MARKUP}|[^{{}}])+)\}}$"
)


def _local_key(x: float, y: float) -> _LocalCoordKey:
    return (round(x * 100), round(y * 100))


def _coord_key(sheet_path: str, x: float, y: float) -> _CoordKey:
    return (sheet_path, round(x * 100), round(y * 100))


def _parse_float(raw: SExpr) -> float | None:
    if not isinstance(raw, str):
        return None
    try:
        value = float(raw)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def _parse_at(node: list[SExpr]) -> tuple[float, float, float] | None:
    at = _find_child(node, "at")
    if at is None or len(at) < 3:
        return None
    x = _parse_float(at[1])
    y = _parse_float(at[2])
    if x is None or y is None:
        return None
    angle = _parse_float(at[3]) if len(at) >= 4 else 0.0
    return (x, y, angle or 0.0)


def _parse_size(node: list[SExpr]) -> tuple[float, float] | None:
    size = _find_child(node, "size")
    if size is None or len(size) < 3:
        return None
    dx = _parse_float(size[1])
    dy = _parse_float(size[2])
    if dx is None or dy is None:
        return None
    return (dx, dy)


def _property_value(node: list[SExpr], prop_name: str) -> str | None:
    for item in node:
        if (
            _is_tagged_list(item, "property")
            and isinstance(item, list)
            and len(item) >= 3
            and item[1] == prop_name
            and isinstance(item[2], str)
        ):
            return item[2]
    return None


_VARIABLE = re.compile(r"\$\{([^{}]+)\}")


def _value_said(sym: list[SExpr]) -> str:
    """A symbol's value as KiCad prints it: ``${SIM.PARAMS}`` stands for that field's text."""
    fields = {
        str(item[1]).upper(): str(item[2])
        for item in sym
        if _is_tagged_list(item, "property") and isinstance(item, list) and len(item) >= 3
    }
    return _VARIABLE.sub(
        lambda m: fields.get(m[1].upper(), m[0]), _property_value(sym, "Value") or ""
    )


def _sheet_uuid(node: list[SExpr], fallback: str) -> str:
    uuid_node = _find_child(node, "uuid")
    if uuid_node is not None and len(uuid_node) >= 2 and isinstance(uuid_node[1], str):
        val = uuid_node[1].strip()
        if val:
            return val
    return fallback


def _is_bus_label(name: str) -> bool:
    return bool(_BUS_RANGE_RE.match(name) or _BUS_GROUP_RE.match(name))


def _bus_members(label: str, aliases: dict[str, tuple[str, ...]]) -> dict[str, str]:
    """The nets a bus label carries, each under what it is matched by where the bus goes on
    under another label: its place in ``D[0..7]``, its own name in ``USB{DP DM}``."""
    if m := _BUS_RANGE_RE.match(label):
        low, high = sorted((int(m[2]), int(m[3])))
        if high - low > 1024:
            return {}
        return {f"[{n}]": f"{m[1]}{low + n}{m[4]}" for n in range(high - low + 1)}
    m = _BUS_GROUP_RE.match(label)
    if m is None:
        return {}
    said: list[str] = []
    for word in m[2].replace(",", " ").split():
        for name in aliases.get(word, (word,)):
            said.extend(_bus_members(name, {}).values() or (name,))
    return {name: f"{m[1]}.{name}" if m[1] else name for name in said}


def _bus_aliases(root: list[SExpr]) -> dict[str, tuple[str, ...]]:
    found: dict[str, tuple[str, ...]] = {}
    for alias in _find_children(root, "bus_alias"):
        members = _find_child(alias, "members")
        if len(alias) >= 2 and isinstance(alias[1], str) and members is not None:
            found[alias[1]] = tuple(m for m in members[1:] if isinstance(m, str))
    return found


@dataclass(frozen=True, slots=True)
class _LibPin:
    number: str
    name: str
    x: float
    y: float
    #: A hidden power input: KiCad joins it to the net its name says, with nothing drawn.
    implicit: bool = False


def _is_hidden(pin: list[SExpr]) -> bool:
    """``(hide yes)`` since KiCad 8, a bare ``hide`` before."""
    return "hide" in pin or _field_value(pin, "hide") == "yes"


def _collect_pins(
    symbol_node: list[SExpr], out: list[_LibPin], unit: int | None = None, body: int = 1
) -> None:
    """Recursively collect ``(pin ...)`` definitions from a lib_symbol and its sub-units."""
    for item in symbol_node:
        if not isinstance(item, list) or not item:
            continue
        tag = item[0]
        if tag == "pin":
            at = _parse_at(item)
            if at is None:
                continue
            name_node = _find_child(item, "name")
            num_node = _find_child(item, "number")
            pin_num = (
                num_node[1]
                if num_node is not None and len(num_node) >= 2 and isinstance(num_node[1], str)
                else None
            )
            pin_name = (
                name_node[1]
                if name_node is not None and len(name_node) >= 2 and isinstance(name_node[1], str)
                else ""
            )
            if pin_num is not None:
                implicit = len(item) > 1 and item[1] == "power_in" and _is_hidden(item)
                out.append(_LibPin(pin_num, pin_name, at[0], at[1], implicit))
        elif tag == "symbol" and len(item) >= 2 and isinstance(item[1], str):
            sub_name = item[1]
            parts = sub_name.rsplit("_", 2)
            if len(parts) == 3 and parts[1].isdigit() and parts[2].isdigit():
                sub_unit = int(parts[1])
                sub_convert = int(parts[2])
                if sub_convert not in (0, body):
                    continue
                if unit is not None and sub_unit not in (0, unit):
                    continue
            _collect_pins(item, out, unit=unit, body=body)


def _symbol_extends(symbol_node: list[SExpr]) -> str | None:
    node = _find_child(symbol_node, "extends")
    if node is not None and len(node) >= 2 and isinstance(node[1], str):
        return node[1]
    return None


def _collect_pins_for_lib(
    lib_symbols: dict[str, list[SExpr]],
    lib_id: str,
    out: list[_LibPin],
    *,
    unit: int | None = None,
    body: int = 1,
    visited: set[str] | None = None,
) -> bool:
    """Collect pins for ``lib_id``, following KiCad 7/8/9 ``(extends ...)`` chains."""
    seen = visited if visited is not None else set()
    if lib_id in seen:
        return True
    lib_def = lib_symbols.get(lib_id)
    if lib_def is None:
        return False
    seen.add(lib_id)
    parent = _symbol_extends(lib_def)
    if parent:
        parent_key = (
            parent
            if parent in lib_symbols
            else (
                f"{lib_id.split(':', 1)[0]}:{parent}"
                if ":" in lib_id and ":" not in parent
                else parent
            )
        )
        _collect_pins_for_lib(lib_symbols, parent_key, out, unit=unit, body=body, visited=seen)
    _collect_pins(lib_def, out, unit=unit, body=body)
    return True


def _instance_reference_and_unit(
    sym: list[SExpr],
    target_path: str | None = None,
) -> tuple[str | None, int | None]:
    """Read annotated ``(reference ...)`` and ``(unit ...)`` from KiCad's ``(instances ...)``."""
    instances = _find_child(sym, "instances")
    if instances is None:
        return (None, None)
    fallback: tuple[str | None, int | None] = (None, None)
    norm_target = target_path.rstrip("/") if target_path else None
    for project in _find_children(instances, "project"):
        for path in _find_children(project, "path"):
            path_str = path[1] if len(path) >= 2 and isinstance(path[1], str) else ""
            ref_val = _field_value(path, "reference")
            unit_raw = _field_value(path, "unit")
            unit_val = int(unit_raw) if unit_raw is not None and unit_raw.isdigit() else None
            if not ref_val:
                continue
            if norm_target and path_str.rstrip("/") == norm_target:
                return (ref_val, unit_val)
            if fallback[0] is None:
                fallback = (ref_val, unit_val)
    return fallback


def _parse_lib_symbols(root: list[SExpr]) -> dict[str, list[SExpr]]:
    lib = _find_child(root, "lib_symbols")
    if lib is None:
        return {}
    result: dict[str, list[SExpr]] = {}
    for sym in _find_children(lib, "symbol"):
        if len(sym) >= 2 and isinstance(sym[1], str):
            result[sym[1]] = sym
    return result


def _transform_pin(
    px: float,
    py: float,
    sx: float,
    sy: float,
    angle_deg: float,
    mirror: str | None,
) -> tuple[float, float]:
    """Transform a lib_symbol pin coordinate (Y up) into sheet coordinate (Y down).

    KiCad turns the symbol first and mirrors what it has turned. The other way round is the
    same on an upright symbol and end for end on one lying down, which read a diode backwards.
    """
    rad = math.radians(angle_deg)
    cos_a = math.cos(rad)
    sin_a = math.sin(rad)
    rx = px * cos_a - py * sin_a
    ry = px * sin_a + py * cos_a
    if mirror == "x":
        ry = -ry
    elif mirror == "y":
        rx = -rx
    return (sx + rx, sy - ry)


def _point_on_segment(
    px: float,
    py: float,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    tol: float = _COLLINEAR_TOL_MM,
) -> bool:
    dx = x2 - x1
    dy = y2 - y1
    seg_len_sq = dx * dx + dy * dy
    if seg_len_sq <= 1e-12:
        return math.hypot(px - x1, py - y1) <= tol
    t = ((px - x1) * dx + (py - y1) * dy) / seg_len_sq
    if t < -1e-6 or t > 1.0 + 1e-6:
        return False
    t = max(0.0, min(1.0, t))
    proj_x = x1 + t * dx
    proj_y = y1 + t * dy
    return math.hypot(px - proj_x, py - proj_y) <= tol


class _UnionFind[T]:
    def __init__(self) -> None:
        self._parent: dict[T, T] = {}

    def find(self, key: T) -> T:
        if key not in self._parent:
            self._parent[key] = key
            return key
        root = key
        while self._parent[root] != root:
            root = self._parent[root]
        curr = key
        while curr != root:
            nxt = self._parent[curr]
            self._parent[curr] = root
            curr = nxt
        return root

    def union(self, a: T, b: T) -> None:
        ra = self.find(a)
        rb = self.find(b)
        if ra != rb:
            self._parent[rb] = ra


def _symbol_mirror(sym: list[SExpr]) -> str | None:
    node = _find_child(sym, "mirror")
    if node is not None and len(node) >= 2 and isinstance(node[1], str):
        return node[1]
    return None


def _symbol_unit(sym: list[SExpr]) -> int:
    node = _find_child(sym, "unit")
    if node is not None and len(node) >= 2 and isinstance(node[1], str) and node[1].isdigit():
        return int(node[1])
    return 1


def _symbol_is_power(sym: list[SExpr], ref: str) -> bool:
    if ref.startswith("#"):
        return True
    lib_id = _field_value(sym, "lib_id") or ""
    return lib_id.startswith("power:")


def _is_power_flag(lib_id: str, ref: str, value: str) -> bool:
    """A mark for KiCad's own checks that a net is supplied. It names no net: read as one, a
    flag on the supply and a flag on ground were a short between the two."""
    return (
        ref.startswith("#FLG")
        or value.strip().upper() == "PWR_FLAG"
        or lib_id.rsplit(":", 1)[-1].upper().startswith("PWR_FLAG")
    )


def _extract_segments(root: list[SExpr], tag: str) -> list[tuple[float, float, float, float]]:
    segments: list[tuple[float, float, float, float]] = []
    for node in _find_children(root, tag):
        pts = _find_child(node, "pts")
        if pts is None:
            continue
        coords: list[tuple[float, float]] = []
        for xy in _find_children(pts, "xy"):
            if len(xy) >= 3:
                x = _parse_float(xy[1])
                y = _parse_float(xy[2])
                if x is not None and y is not None:
                    coords.append((x, y))
        for i in range(len(coords) - 1):
            x1, y1 = coords[i]
            x2, y2 = coords[i + 1]
            segments.append((x1, y1, x2, y2))
    return segments


# ---------------------------------------------------------------------------
# Recursive sheet parser state
# ---------------------------------------------------------------------------


@dataclass
class _ParseState:
    uf: _UnionFind[_CoordKey]
    sheet_loader: Callable[[str], str | None] | None
    warnings: list[str]
    pin_attachments: list[tuple[_CoordKey, str, str]]
    # (coord, display_name, scope_key) — scope_key is GLOBAL or sheet_path
    net_labels: list[tuple[_CoordKey, str, str]]
    comp_meta: dict[str, tuple[str, str | None, str | None]]
    comp_description: dict[str, str]
    comp_pins: dict[str, dict[str, str]]
    comp_order: list[str]
    warned_no_footprint: set[str]
    #: What each bus is called along its length: the label, and the scope its nets' names have.
    buses: dict[tuple[str, _LocalCoordKey], list[tuple[str, str]]]
    bus_aliases: dict[str, tuple[str, ...]]
    #: The wires that leave a bus through an entry, and the pairs of buses one stands between.
    bus_wires: dict[tuple[str, _LocalCoordKey], list[_CoordKey]]
    bus_branches: list[tuple[tuple[str, _LocalCoordKey], tuple[str, _LocalCoordKey]]]


def _parse_sheet_node(
    root: list[SExpr],
    state: _ParseState,
    *,
    sheet_path: str,
    depth: int,
    active_files: frozenset[str],
    sheet_file: str,
) -> dict[str, list[_CoordKey]]:
    """Parse one schematic sheet and return its ``hierarchical_label`` attachment points."""
    lib_symbols = _parse_lib_symbols(root)
    known_points: dict[_CoordKey, tuple[float, float]] = {}
    hier_labels: dict[str, list[_CoordKey]] = {}
    bus_points: dict[_LocalCoordKey, tuple[float, float]] = {}
    bus_uf: _UnionFind[_LocalCoordKey] = _UnionFind()
    bus_labels: list[tuple[float, float, str, str]] = []
    state.bus_aliases.update(_bus_aliases(root))

    # Symbols
    for sym in _find_children(root, "symbol"):
        lib_id = _field_value(sym, "lib_id")
        if lib_id is None:
            continue
        at = _parse_at(sym)
        if at is None:
            continue
        sx, sy, angle = at
        mirror = _symbol_mirror(sym)
        unit = _symbol_unit(sym)

        ref = _property_value(sym, "Reference") or ""
        inst_ref, inst_unit = _instance_reference_and_unit(sym, target_path=sheet_path)
        if inst_ref and (not ref or ref.endswith("?") or inst_ref != ref):
            ref = inst_ref
        if inst_unit is not None:
            unit = inst_unit
        value = _value_said(sym)
        footprint = _property_value(sym, "Footprint") or None
        if footprint == "":
            footprint = None

        pins: list[_LibPin] = []
        # A symbol changed in this sheet alone is kept under a name of its own.
        lib_name = _field_value(sym, "lib_name")
        drawn_as = lib_name if lib_name in lib_symbols else lib_id
        # The De Morgan drawing has its pins in other places: "convert" until KiCad 9.
        turned = _field_value(sym, "body_style") or _field_value(sym, "convert") or "1"
        body = int(turned) if turned.isdigit() else 1
        if not _collect_pins_for_lib(lib_symbols, drawn_as, pins, unit=unit, body=body):
            state.warnings.append(
                f'Symbol "{ref or lib_id}" references missing lib_symbol "{lib_id}"'
            )

        if _symbol_is_power(sym, ref):
            net_name = unescaped(value.strip())
            if net_name and not _is_power_flag(lib_id, ref, value):
                kind = _find_child(lib_symbols.get(drawn_as) or [], "power")
                scope = sheet_path if kind is not None and "local" in kind else "__global__"
                for pin in pins:
                    wx, wy = _transform_pin(pin.x, pin.y, sx, sy, angle, mirror)
                    ck = _coord_key(sheet_path, wx, wy)
                    known_points[ck] = (wx, wy)
                    state.uf.find(ck)
                    state.net_labels.append((ck, net_name, scope))
            continue

        if _field_value(sym, "on_board") == "no":
            state.warnings.append(
                f'Component "{ref}" is marked "exclude from board" in KiCad and was left out'
            )
            continue

        if not ref:
            state.warnings.append(f'Skipped a symbol "{lib_id}" with no Reference property')
            continue

        if ref not in state.comp_meta:
            lib_part = lib_id.split(":", 1)[1] if ":" in lib_id else lib_id
            state.comp_meta[ref] = (value, footprint, lib_part)
            state.comp_description[ref] = _property_value(sym, "Description") or ""
            state.comp_pins[ref] = {}
            state.comp_order.append(ref)
            if footprint is None and ref not in state.warned_no_footprint:
                state.warned_no_footprint.add(ref)
                state.warnings.append(
                    f'Component "{ref}" has no footprint; one will be guessed from its reference'
                )
        else:
            prev_val, prev_fp, prev_lp = state.comp_meta[ref]
            if not prev_fp and footprint:
                state.comp_meta[ref] = (prev_val or value, footprint, prev_lp)

        for pin in pins:
            wx, wy = _transform_pin(pin.x, pin.y, sx, sy, angle, mirror)
            ck = _coord_key(sheet_path, wx, wy)
            known_points[ck] = (wx, wy)
            state.uf.find(ck)
            state.pin_attachments.append((ck, ref, pin.number))
            clean_name = unescaped(pin.name.strip())
            if clean_name and clean_name != "~":
                state.comp_pins[ref].setdefault(pin.number, clean_name)
                if pin.implicit:
                    state.net_labels.append((ck, clean_name, "__global__"))

    # Junctions
    for junc in _find_children(root, "junction"):
        at = _parse_at(junc)
        if at is not None:
            ck = _coord_key(sheet_path, at[0], at[1])
            known_points[ck] = (at[0], at[1])
            state.uf.find(ck)

    # Labels: local (scoped to sheet_path), global (shared across all sheets), hierarchical
    for tag in ("label", "global_label", "hierarchical_label"):
        for lbl in _find_children(root, tag):
            if len(lbl) < 2 or not isinstance(lbl[1], str):
                continue
            name = unescaped(lbl[1].strip())
            if not name:
                continue
            at = _parse_at(lbl)
            if at is None:
                continue
            ck = _coord_key(sheet_path, at[0], at[1])
            known_points[ck] = (at[0], at[1])
            state.uf.find(ck)
            if tag == "hierarchical_label":
                hier_labels.setdefault(name, []).append(ck)
            scope = "__global__" if tag == "global_label" else sheet_path
            if _is_bus_label(name):
                bus_labels.append((at[0], at[1], name, scope))
                continue
            state.net_labels.append((ck, name, scope))

    # Wires
    wire_segments = _extract_segments(root, "wire")
    for x1, y1, x2, y2 in wire_segments:
        k1 = _coord_key(sheet_path, x1, y1)
        k2 = _coord_key(sheet_path, x2, y2)
        known_points[k1] = (x1, y1)
        known_points[k2] = (x2, y2)
        state.uf.union(k1, k2)

    # Buses & bus entries
    bus_segments = _extract_segments(root, "bus")
    for x1, y1, x2, y2 in bus_segments:
        lk1 = _local_key(x1, y1)
        lk2 = _local_key(x2, y2)
        bus_points[lk1] = (x1, y1)
        bus_points[lk2] = (x2, y2)
        bus_uf.union(lk1, lk2)

    bus_entries: list[tuple[float, float, float, float]] = []
    for entry in _find_children(root, "bus_entry"):
        at = _parse_at(entry)
        sz = _parse_size(entry)
        if at is not None and sz is not None:
            ex1, ey1 = at[0], at[1]
            ex2, ey2 = ex1 + sz[0], ey1 + sz[1]
            bus_entries.append((ex1, ey1, ex2, ey2))
            for bx, by in ((ex1, ey1), (ex2, ey2)):
                bus_points.setdefault(_local_key(bx, by), (bx, by))
                ck = _coord_key(sheet_path, bx, by)
                known_points.setdefault(ck, (bx, by))
                state.uf.find(ck)

    # Hierarchical child sheets
    for idx, sheet in enumerate(_find_children(root, "sheet")):
        child_file = _property_value(sheet, "Sheetfile") or ""
        child_name = _property_value(sheet, "Sheetname") or child_file or f"sheet{idx + 1}"
        child_uuid = _sheet_uuid(sheet, f"sheet-{idx + 1}")
        child_path = f"{sheet_path.rstrip('/')}/{child_uuid}"

        sheet_pins: list[tuple[str, _CoordKey]] = []
        for sp in _find_children(sheet, "pin"):
            if len(sp) < 2 or not isinstance(sp[1], str):
                continue
            sp_name = unescaped(sp[1].strip())
            sp_at = _parse_at(sp)
            if sp_name and sp_at is not None:
                ck = _coord_key(sheet_path, sp_at[0], sp_at[1])
                known_points[ck] = (sp_at[0], sp_at[1])
                state.uf.find(ck)
                sheet_pins.append((sp_name, ck))

        if not child_file:
            state.warnings.append(f'Sub-sheet "{child_name}" has no Sheetfile property; skipped')
            continue
        if state.sheet_loader is None:
            state.warnings.append(
                f'Sub-sheet "{child_file}" could not be loaded (no sheet loader provided)'
            )
            continue
        if depth >= _MAX_SHEET_DEPTH:
            state.warnings.append(
                f'Sub-sheet "{child_file}" exceeds maximum hierarchy depth ({_MAX_SHEET_DEPTH})'
            )
            continue
        if child_file in active_files:
            state.warnings.append(f'Circular sub-sheet reference skipped: "{child_file}"')
            continue
        child_text = state.sheet_loader(child_file)
        if child_text is None:
            state.warnings.append(f'Sub-sheet "{child_file}" was not found and was skipped')
            continue
        try:
            child_forms = parse_sexpr(child_text)
        except ValueError as err:
            state.warnings.append(f'Sub-sheet "{child_file}" could not be parsed: {err}')
            continue
        if not child_forms or not _is_tagged_list(child_forms[0], "kicad_sch"):
            state.warnings.append(f'Sub-sheet "{child_file}" is not a valid (kicad_sch ...) file')
            continue
        child_root = child_forms[0]
        assert isinstance(child_root, list)
        child_hier = _parse_sheet_node(
            child_root,
            state,
            sheet_path=child_path,
            depth=depth + 1,
            active_files=active_files | {child_file},
            sheet_file=child_file,
        )
        for sp_name, sp_ck in sheet_pins:
            for child_ck in child_hier.get(sp_name, ()):
                state.uf.union(sp_ck, child_ck)
            if _is_bus_label(sp_name) and sp_name in child_hier:
                # A bus goes down into the sheet: here it carries that sheet's own nets.
                px, py = known_points[sp_ck]
                bus_labels.append((px, py, sp_name, child_path))

    # Collinear wire merge within this sheet
    for x1, y1, x2, y2 in wire_segments:
        k1 = _coord_key(sheet_path, x1, y1)
        min_x = min(x1, x2) - _COLLINEAR_TOL_MM
        max_x = max(x1, x2) + _COLLINEAR_TOL_MM
        min_y = min(y1, y2) - _COLLINEAR_TOL_MM
        max_y = max(y1, y2) + _COLLINEAR_TOL_MM
        for pk, (px, py) in known_points.items():
            if (
                min_x <= px <= max_x
                and min_y <= py <= max_y
                and _point_on_segment(px, py, x1, y1, x2, y2)
            ):
                state.uf.union(k1, pk)

    # Collinear bus merge within this sheet
    for x1, y1, x2, y2 in bus_segments:
        bk1 = _local_key(x1, y1)
        min_x = min(x1, x2) - _COLLINEAR_TOL_MM
        max_x = max(x1, x2) + _COLLINEAR_TOL_MM
        min_y = min(y1, y2) - _COLLINEAR_TOL_MM
        max_y = max(y1, y2) + _COLLINEAR_TOL_MM
        for bpk, (px, py) in bus_points.items():
            if (
                min_x <= px <= max_x
                and min_y <= py <= max_y
                and _point_on_segment(px, py, x1, y1, x2, y2)
            ):
                bus_uf.union(bk1, bpk)

    def _bus_at(px: float, py: float) -> _LocalCoordKey:
        for bx1, by1, bx2, by2 in bus_segments:
            if _point_on_segment(px, py, bx1, by1, bx2, by2):
                return bus_uf.find(_local_key(bx1, by1))
        return bus_uf.find(_local_key(px, py))

    # What leaves a bus through an entry is the part of it that its own label says: a wire is
    # one net, and a narrower bus the nets the two have in common.
    for ex1, ey1, ex2, ey2 in bus_entries:
        one, other = (sheet_path, _bus_at(ex1, ey1)), (sheet_path, _bus_at(ex2, ey2))
        state.bus_branches.append((one, other))
        state.bus_wires.setdefault(one, []).append(_coord_key(sheet_path, ex2, ey2))
        state.bus_wires.setdefault(other, []).append(_coord_key(sheet_path, ex1, ey1))
    for px, py, name, scope in bus_labels:
        state.buses.setdefault((sheet_path, _bus_at(px, py)), []).append((name, scope))

    del sheet_file
    return hier_labels


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def parse_kicad_schematic(
    text: str,
    *,
    sheet_loader: Callable[[str], str | None] | None = None,
) -> KicadNetlistImport:
    """Parse a KiCad 6+ ``.kicad_sch`` file into components and extracted nets.

    When ``sheet_loader`` is provided, hierarchical ``(sheet ...)`` children are loaded
    by their ``Sheetfile`` name, preserving per-sheet local label isolation while joining
    ``(sheet (pin ...))`` terminals with matching child ``(hierarchical_label ...)`` nets.
    """
    forms = parse_sexpr(text)
    if not forms or not _is_tagged_list(forms[0], "kicad_sch"):
        raise ValueError("Not a KiCad schematic: expected a top-level (kicad_sch ...) form")
    root = forms[0]
    assert isinstance(root, list)

    root_uuid = _sheet_uuid(root, "root")
    state = _ParseState(
        uf=_UnionFind(),
        sheet_loader=sheet_loader,
        warnings=[],
        pin_attachments=[],
        net_labels=[],
        comp_meta={},
        comp_description={},
        comp_pins={},
        comp_order=[],
        warned_no_footprint=set(),
        buses={},
        bus_aliases={},
        bus_wires={},
        bus_branches=[],
    )
    _parse_sheet_node(
        root,
        state,
        sheet_path=f"/{root_uuid}",
        depth=0,
        active_files=frozenset({"<root>"}),
        sheet_file="<root>",
    )

    # Track which label names are global so a local label sharing the same name on the
    # same sheet stays joined with the global net (matches KiCad single-sheet behavior
    # while keeping sibling sub-sheet local labels isolated).
    global_at: set[tuple[str, str]] = {
        (ck[0], name) for ck, name, scope in state.net_labels if scope == "__global__"
    }
    first_coord_for_label: dict[tuple[str, str], _CoordKey] = {}
    for ck, name, scope in state.net_labels:
        effective_scope = "__global__" if (scope, name) in global_at else scope
        lkey = (effective_scope, name)
        prev = first_coord_for_label.get(lkey)
        if prev is None:
            first_coord_for_label[lkey] = ck
        else:
            state.uf.union(prev, ck)

    # A bus called one thing here and another there carries the same nets under both names.
    names_at: dict[_CoordKey, list[tuple[str, str]]] = {}
    for ck, name, scope in state.net_labels:
        names_at.setdefault(state.uf.find(ck), []).append((name, scope))
    # A wire is the member it is called on the bus's own sheet: what a sheet further down
    # calls it may be the name of another member up here.
    named_wires = {
        bus: [
            (ck, name) for ck in wires for name, scope in names_at.get(state.uf.find(ck), ())
            if scope in (bus[0], "__global__")
        ]
        for bus, wires in state.bus_wires.items()
    }
    members_of: dict[tuple[str, _LocalCoordKey], dict[str, _CoordKey]] = {}
    for bus, called in state.buses.items():
        carried: dict[str, _CoordKey] = {}
        by_name = members_of.setdefault(bus, {})
        for label, scope in called:
            for place, name in _bus_members(label, state.bus_aliases).items():
                lkey = ("__global__" if (scope, name) in global_at else scope, name)
                ck = first_coord_for_label.setdefault(lkey, (f"{lkey[0]} {name}", 0, 0))
                state.uf.union(
                    carried.setdefault(place, ck if place[0] == "[" else by_name.get(name, ck)), ck
                )
                by_name.setdefault(name, ck)
        for ck, name in named_wires.get(bus, ()):
            if name in by_name:
                state.uf.union(by_name[name], ck)
    for one, other in state.bus_branches:
        there = members_of.get(other, {})
        for name, ck in members_of.get(one, {}).items():
            if name in there:
                state.uf.union(ck, there[name])

    labels_by_root: dict[_CoordKey, list[str]] = {}
    for ck, name, _scope in state.net_labels:
        root_key = state.uf.find(ck)
        bucket = labels_by_root.setdefault(root_key, [])
        if name not in bucket:
            bucket.append(name)

    # Group component pins by union-find root.
    nodes_by_root: dict[_CoordKey, list[NetNode]] = {}
    seen_nodes: dict[_CoordKey, set[tuple[str, str]]] = {}
    for ck, ref, pin_num in state.pin_attachments:
        root_key = state.uf.find(ck)
        seen = seen_nodes.setdefault(root_key, set())
        pair = (ref, pin_num)
        if pair not in seen:
            seen.add(pair)
            nodes_by_root.setdefault(root_key, []).append(NetNode(component_ref=ref, pin=pin_num))

    # Build final nets in deterministic order.
    nets: list[Net] = []
    anon_index = 1
    net_index = 1

    ordered_roots = sorted(
        nodes_by_root.keys(),
        key=lambda rk: (
            0 if labels_by_root.get(rk) else 1,
            labels_by_root[rk][0] if labels_by_root.get(rk) else "",
            nodes_by_root[rk][0].component_ref,
            nodes_by_root[rk][0].pin,
        ),
    )

    used_names: set[str] = set()
    for root_key in ordered_roots:
        nodes = nodes_by_root[root_key]
        if len(nodes) < 2 and not labels_by_root.get(root_key):
            continue
        names = labels_by_root.get(root_key, [])
        if names:
            net_name = names[0]
            if len(names) > 1:
                state.warnings.append(
                    f'Net "{net_name}" merges multiple labels: {", ".join(names)}'
                )
        else:
            net_name = f"N${anon_index}"
            anon_index += 1
        while net_name in used_names:
            net_name = f"{net_name}_{anon_index}"
            anon_index += 1
        used_names.add(net_name)
        sorted_nodes = tuple(
            sorted(
                nodes,
                key=lambda n: (n.component_ref, int(n.pin) if n.pin.isdigit() else 999999, n.pin),
            )
        )
        nets.append(
            Net(
                id=f"net-{net_index}",
                name=net_name,
                net_class=infer_net_class(net_name),
                nodes=sorted_nodes,
            )
        )
        net_index += 1

    components: list[ImportedComponent] = []
    for ref in state.comp_order:
        comp_val, comp_fp, comp_lp = state.comp_meta[ref]
        pin_funcs = tuple(
            sorted(
                state.comp_pins[ref].items(),
                key=lambda item: (int(item[0]) if item[0].isdigit() else 999999, item[0]),
            )
        )
        components.append(
            ImportedComponent(
                ref=ref,
                value=comp_val,
                footprint=comp_fp,
                lib_part=comp_lp,
                pin_functions=pin_funcs,
                description=state.comp_description[ref],
            )
        )

    return KicadNetlistImport(
        components=tuple(components),
        nets=tuple(nets),
        warnings=tuple(state.warnings),
    )
