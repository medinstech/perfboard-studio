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
)
from .sexpr import SExpr, parse_sexpr

# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

_LocalCoordKey = tuple[int, int]  # (round(x * 100), round(y * 100)) -> 0.01 mm resolution
_CoordKey = tuple[str, int, int]  # (sheet_path, cx, cy)
_COLLINEAR_TOL_MM = 0.02
_MAX_SHEET_DEPTH = 16

_BUS_RANGE_RE = re.compile(r"^([A-Za-z0-9_.\-/]+)\[(\d+)\.\.(\d+)\]$")
_BUS_GROUP_RE = re.compile(r"^([A-Za-z0-9_.\-/]*)\{([^}]+)\}$")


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


def _sheet_uuid(node: list[SExpr], fallback: str) -> str:
    uuid_node = _find_child(node, "uuid")
    if uuid_node is not None and len(uuid_node) >= 2 and isinstance(uuid_node[1], str):
        val = uuid_node[1].strip()
        if val:
            return val
    return fallback


def _is_bus_vector_label(name: str) -> bool:
    return bool(_BUS_RANGE_RE.match(name) or _BUS_GROUP_RE.match(name))


def _bus_member_names(label_name: str) -> set[str]:
    """Expand a KiCad bus label (``D[0..7]``, ``BUS{A,B}``, ``{SDA,SCL}``) into members."""
    m_range = _BUS_RANGE_RE.match(label_name)
    if m_range:
        prefix, a_s, b_s = m_range.groups()
        lo, hi = sorted((int(a_s), int(b_s)))
        if hi - lo <= 1024:
            return {f"{prefix}{i}" for i in range(lo, hi + 1)}
        return set()
    m_group = _BUS_GROUP_RE.match(label_name)
    if m_group:
        prefix, inner = m_group.groups()
        members = {part.strip() for part in inner.split(",") if part.strip()}
        if prefix:
            return {f"{prefix}.{m}" for m in members} | members
        return members
    return set()


@dataclass(frozen=True, slots=True)
class _LibPin:
    number: str
    name: str
    x: float
    y: float


def _collect_pins(symbol_node: list[SExpr], out: list[_LibPin], unit: int | None = None) -> None:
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
                out.append(_LibPin(number=pin_num, name=pin_name, x=at[0], y=at[1]))
        elif tag == "symbol" and len(item) >= 2 and isinstance(item[1], str):
            sub_name = item[1]
            parts = sub_name.rsplit("_", 2)
            if len(parts) == 3 and parts[1].isdigit() and parts[2].isdigit():
                sub_unit = int(parts[1])
                sub_convert = int(parts[2])
                if sub_convert not in (0, 1):
                    continue
                if unit is not None and sub_unit not in (0, unit):
                    continue
            _collect_pins(item, out, unit=unit)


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
        _collect_pins_for_lib(lib_symbols, parent_key, out, unit=unit, visited=seen)
    _collect_pins(lib_def, out, unit=unit)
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
    """Transform a lib_symbol pin coordinate (Y up) into sheet coordinate (Y down)."""
    lx, ly = px, py
    if mirror == "x":
        ly = -ly
    elif mirror == "y":
        lx = -lx
    rad = math.radians(angle_deg)
    cos_a = math.cos(rad)
    sin_a = math.sin(rad)
    rx = lx * cos_a - ly * sin_a
    ry = lx * sin_a + ly * cos_a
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
    comp_pins: dict[str, dict[str, str]]
    comp_order: list[str]
    warned_no_footprint: set[str]
    bus_wire_links: list[tuple[tuple[str, _LocalCoordKey], _CoordKey]]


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
        value = _property_value(sym, "Value") or ""
        footprint = _property_value(sym, "Footprint") or None
        if footprint == "":
            footprint = None

        pins: list[_LibPin] = []
        if not _collect_pins_for_lib(lib_symbols, lib_id, pins, unit=unit):
            state.warnings.append(
                f'Symbol "{ref or lib_id}" references missing lib_symbol "{lib_id}"'
            )

        if _symbol_is_power(sym, ref):
            net_name = value.strip()
            if net_name and not ref.startswith("#FLG"):
                for pin in pins:
                    wx, wy = _transform_pin(pin.x, pin.y, sx, sy, angle, mirror)
                    ck = _coord_key(sheet_path, wx, wy)
                    known_points[ck] = (wx, wy)
                    state.uf.find(ck)
                    state.net_labels.append((ck, net_name, "__global__"))
            continue

        if not ref:
            state.warnings.append(f'Skipped a symbol "{lib_id}" with no Reference property')
            continue

        if ref not in state.comp_meta:
            lib_part = lib_id.split(":", 1)[1] if ":" in lib_id else lib_id
            state.comp_meta[ref] = (value, footprint, lib_part)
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
            clean_name = pin.name.strip()
            if clean_name and clean_name != "~":
                state.comp_pins[ref].setdefault(pin.number, clean_name)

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
            name = lbl[1].strip()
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
            if _is_bus_vector_label(name):
                continue
            scope = "__global__" if tag == "global_label" else sheet_path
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
            sp_name = sp[1].strip()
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

    # Link bus clusters to the wire side of each bus_entry
    def _touches_bus(px: float, py: float) -> _LocalCoordKey | None:
        for bx1, by1, bx2, by2 in bus_segments:
            if _point_on_segment(px, py, bx1, by1, bx2, by2):
                return bus_uf.find(_local_key(bx1, by1))
        return None

    for ex1, ey1, ex2, ey2 in bus_entries:
        b1 = _touches_bus(ex1, ey1)
        b2 = _touches_bus(ex2, ey2)
        if b1 is not None and b2 is None:
            state.bus_wire_links.append(((sheet_path, b1), _coord_key(sheet_path, ex2, ey2)))
        elif b2 is not None and b1 is None:
            state.bus_wire_links.append(((sheet_path, b2), _coord_key(sheet_path, ex1, ey1)))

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
        comp_pins={},
        comp_order=[],
        warned_no_footprint=set(),
        bus_wire_links=[],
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
    global_names: set[str] = {
        name for _ck, name, scope in state.net_labels if scope == "__global__"
    }
    first_coord_for_label: dict[tuple[str, str], _CoordKey] = {}
    for ck, name, scope in state.net_labels:
        effective_scope = "__global__" if name in global_names else scope
        lkey = (effective_scope, name)
        prev = first_coord_for_label.get(lkey)
        if prev is None:
            first_coord_for_label[lkey] = ck
        else:
            state.uf.union(prev, ck)

    # Merge wires attached via bus_entry to the same bus cluster when they carry the same name.
    if state.bus_wire_links:
        wire_labels: dict[_CoordKey, set[str]] = {}
        for ck, name, _scope in state.net_labels:
            wire_labels.setdefault(state.uf.find(ck), set()).add(name)
        seen_bus_member: dict[tuple[tuple[str, _LocalCoordKey], str], _CoordKey] = {}
        for bus_cluster, wire_ck in state.bus_wire_links:
            wroot = state.uf.find(wire_ck)
            for name in wire_labels.get(wroot, ()):
                bkey = (bus_cluster, name)
                prev_ck = seen_bus_member.get(bkey)
                if prev_ck is None:
                    seen_bus_member[bkey] = wroot
                else:
                    state.uf.union(prev_ck, wroot)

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
            )
        )

    return KicadNetlistImport(
        components=tuple(components),
        nets=tuple(nets),
        warnings=tuple(state.warnings),
    )
