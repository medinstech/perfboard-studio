"""Board analytics, utilization, electrical losses, and design health summary.

Pure and deterministic: takes a ``PerfDocument`` and ``FootprintLookup`` and returns
structured metrics built directly on top of the existing engine modules (``drc``, ``lvs``,
``erc``, ``geometry``, ``ratsnest``, ``occupancy``, ``wiringstats``, ``wiregauge``).
"""

from __future__ import annotations

from dataclasses import dataclass

from .connectivity import FootprintLookup
from .drc import DEFAULT_DRC_OPTIONS, _resistance_ohm, run_drc, trace_electrical
from .erc import run_erc
from .geometry import all_pin_holes, board_size_mm, hole_key, holeless_positions, path_length_mm
from .lvs import run_lvs
from .model import (
    ConductorKind,
    NetClass,
    NetId,
    PerfDocument,
    SolderTraceConductor,
    WireConductor,
    contacts_every_path_hole,
    is_solder_trace,
)
from .occupancy import stacking_layers
from .ratsnest import ratsnest, summarize
from .wiregauge import awg_area_mm2, cut_gauge_awg, wire_capacity_a
from .wiringstats import wiring_stats


@dataclass(frozen=True, slots=True)
class ConductorKindSummary:
    kind: ConductorKind
    count: int
    total_length_mm: float


@dataclass(frozen=True, slots=True)
class NetElectricalRow:
    net_id: NetId
    net_name: str
    net_class: NetClass
    current_a: float | None
    voltage_v: float | None
    resistance_mohm: float
    voltage_drop_mv: float
    power_loss_mw: float
    conductor_count: int
    min_awg: int | None
    over_capacity: bool


@dataclass(frozen=True, slots=True)
class BoardAnalytics:
    board_size_mm: tuple[float, float]
    total_holes: int
    usable_holes: int
    pin_holes: int
    copper_holes: int
    occupied_holes: int
    utilization_pct: float
    placed_parts: int
    unplaced_parts: int
    net_count: int
    routed_net_count: int
    unrouted_links: int
    max_height_mm: float
    tallest_ref: str
    height_limit_mm: float | None
    height_exceeded: bool
    breakdown: tuple[ConductorKindSummary, ...]
    total_wire_mm: float
    total_solder_mm: float
    bent_wire_count: int
    max_wire_stack: int
    crossing_count: int
    electrical_rows: tuple[NetElectricalRow, ...]
    drc_errors: int
    drc_warnings: int
    lvs_opens: int
    lvs_shorts: int
    erc_errors: int
    erc_warnings: int
    health_score: int


_CONDUCTOR_ORDER: tuple[ConductorKind, ...] = (
    "lead-bend",
    "solder-trace",
    "solder-trace-wired",
    "bare-wire",
    "insulated-wire",
    "top-jumper",
)


def _health_score(
    *,
    drc_errors: int,
    drc_warnings: int,
    lvs_opens: int,
    lvs_shorts: int,
    erc_errors: int,
    erc_warnings: int,
    utilization_pct: float,
    max_wire_stack: int,
) -> int:
    score = 100
    score -= 20 * (drc_errors + lvs_shorts + erc_errors)
    score -= 10 * lvs_opens
    score -= 3 * (drc_warnings + erc_warnings)
    if utilization_pct > 85.0:
        score -= 5
    if max_wire_stack >= 4:
        score -= 5
    return max(0, min(100, score))


def analyze_board(
    doc: PerfDocument, lookup: FootprintLookup, *, system: PerfDocument | None = None
) -> BoardAnalytics:
    """Compute a complete design-health, utilization, and electrical report for ``doc``.

    ``system`` is the whole document when ``doc`` is one board of several. The circuit is the
    system's, as it is in the window's own checks: asked of one board's view, ERC called every
    part on the other board undefined, and a finished board scored 28 out of 100.
    """
    circuit = doc if system is None else system
    board = doc.board
    size = board_size_mm(board)
    total_holes = board.cols * board.rows
    unusable = holeless_positions(board)
    usable_holes = max(0, total_holes - len(unusable))

    # Hole occupancy.
    pin_keys: set[str] = set()
    max_height = 0.0
    tallest_ref = ""
    for comp in doc.components:
        fp = lookup(comp.footprint_id)
        if fp is None:
            continue
        for _pin, hole in all_pin_holes(comp, fp):
            if 0 <= hole.col < board.cols and 0 <= hole.row < board.rows:
                pin_keys.add(hole_key(hole))
        if fp.body_height > max_height:
            max_height = fp.body_height
            tallest_ref = comp.ref

    copper_keys: set[str] = set()
    kind_counts: dict[ConductorKind, int] = {}
    kind_lengths: dict[ConductorKind, float] = {}
    total_wire_mm = 0.0
    total_solder_mm = 0.0

    for cond in doc.conductors:
        length = path_length_mm(cond.path, board)
        kind_counts[cond.kind] = kind_counts.get(cond.kind, 0) + 1
        kind_lengths[cond.kind] = kind_lengths.get(cond.kind, 0.0) + length
        if is_solder_trace(cond):
            total_solder_mm += length
        elif isinstance(cond, WireConductor):
            total_wire_mm += length
        if contacts_every_path_hole(cond):
            for ch in cond.path:
                if 0 <= ch.col < board.cols and 0 <= ch.row < board.rows:
                    copper_keys.add(hole_key(ch))
        elif cond.path:
            for ch in (cond.path[0], cond.path[-1]):
                if 0 <= ch.col < board.cols and 0 <= ch.row < board.rows:
                    copper_keys.add(hole_key(ch))

    occupied_keys = pin_keys | copper_keys
    utilization_pct = (len(occupied_keys) / usable_holes * 100.0) if usable_holes > 0 else 0.0

    breakdown = tuple(
        ConductorKindSummary(
            kind=kind,
            count=kind_counts[kind],
            total_length_mm=round(kind_lengths[kind], 2),
        )
        for kind in _CONDUCTOR_ORDER
        if kind_counts.get(kind, 0) > 0
    )

    # Wiring quality stats.
    wstats = wiring_stats(doc, lookup)
    stacks = stacking_layers(doc, lookup=lookup)
    max_wire_stack = max(stacks.values(), default=0) + (1 if stacks else 0)
    bent_wire_count = sum(1 for cs in wstats.conductors if cs.is_wire and cs.bends > 0)
    crossing_count = sum(len(cs.crosses) for cs in wstats.conductors) // 2

    # Verification counts.
    drc_findings = run_drc(doc, lookup)
    drc_errors = sum(1 for v in drc_findings if v.severity == "error")
    drc_warnings = sum(1 for v in drc_findings if v.severity == "warning")

    lvs_result = run_lvs(circuit, lookup)
    lvs_opens = lvs_result.summary.opens
    lvs_shorts = lvs_result.summary.shorts

    erc_findings = run_erc(circuit, lookup)
    erc_errors = sum(1 for f in erc_findings if f.severity == "error")
    erc_warnings = sum(1 for f in erc_findings if f.severity == "warning")

    rats = ratsnest(doc, lookup)
    unrouted_links = summarize(rats).links
    routed_net_count = sum(1 for r in rats if not r.links)

    # Per-net electrical summary (all nets that have copper or declared current).
    conds_by_net: dict[NetId, list[SolderTraceConductor | WireConductor]] = {}
    for cond in doc.conductors:
        if cond.net_id is None:
            continue
        if isinstance(cond, (SolderTraceConductor, WireConductor)):
            conds_by_net.setdefault(cond.net_id, []).append(cond)

    electrical_rows: list[NetElectricalRow] = []
    for net in doc.nets:
        net_conds = conds_by_net.get(net.id, [])
        if not net_conds and net.current_a is None:
            continue
        total_r_ohm = 0.0
        min_awg: int | None = None
        over_cap = False
        for cond in net_conds:
            if isinstance(cond, SolderTraceConductor):
                info = trace_electrical(cond, board, current_a=net.current_a, options=DEFAULT_DRC_OPTIONS)
                total_r_ohm += info.resistance_ohm
                if net.current_a is not None and net.current_a > info.capacity_a:
                    over_cap = True
            else:
                awg = cut_gauge_awg(cond.gauge_awg, net.current_a)
                min_awg = awg if min_awg is None else min(min_awg, awg)
                length = path_length_mm(cond.path, board)
                area = awg_area_mm2(awg)
                total_r_ohm += _resistance_ohm(
                    DEFAULT_DRC_OPTIONS.copper_resistivity_u_ohm_cm, length, area
                )
                if net.current_a is not None and net.current_a > wire_capacity_a(awg):
                    over_cap = True

        drop_mv = (net.current_a * total_r_ohm * 1000.0) if net.current_a is not None else 0.0
        loss_mw = (net.current_a * drop_mv) if net.current_a is not None else 0.0
        electrical_rows.append(
            NetElectricalRow(
                net_id=net.id,
                net_name=net.name,
                net_class=net.net_class,
                current_a=net.current_a,
                voltage_v=net.voltage_v,
                resistance_mohm=round(total_r_ohm * 1000.0, 2),
                voltage_drop_mv=round(drop_mv, 2),
                power_loss_mw=round(loss_mw, 2),
                conductor_count=len(net_conds),
                min_awg=min_awg,
                over_capacity=over_cap,
            )
        )

    electrical_rows.sort(
        key=lambda row: (
            0 if row.over_capacity else 1,
            -(row.power_loss_mw),
            0 if row.net_class in ("power", "ground") else 1,
            row.net_name,
        )
    )

    height_limit = doc.height_limit_mm
    height_exceeded = height_limit is not None and max_height > height_limit

    score = _health_score(
        drc_errors=drc_errors,
        drc_warnings=drc_warnings,
        lvs_opens=lvs_opens,
        lvs_shorts=lvs_shorts,
        erc_errors=erc_errors,
        erc_warnings=erc_warnings,
        utilization_pct=utilization_pct,
        max_wire_stack=max_wire_stack,
    )

    return BoardAnalytics(
        board_size_mm=size,
        total_holes=total_holes,
        usable_holes=usable_holes,
        pin_holes=len(pin_keys),
        copper_holes=len(copper_keys),
        occupied_holes=len(occupied_keys),
        utilization_pct=round(utilization_pct, 1),
        placed_parts=len(doc.components),
        unplaced_parts=len(doc.parts),
        net_count=len(doc.nets),
        routed_net_count=routed_net_count,
        unrouted_links=unrouted_links,
        max_height_mm=round(max_height, 2),
        tallest_ref=tallest_ref,
        height_limit_mm=height_limit,
        height_exceeded=height_exceeded,
        breakdown=breakdown,
        total_wire_mm=round(total_wire_mm, 1),
        total_solder_mm=round(total_solder_mm, 1),
        bent_wire_count=bent_wire_count,
        max_wire_stack=max_wire_stack,
        crossing_count=crossing_count,
        electrical_rows=tuple(electrical_rows),
        drc_errors=drc_errors,
        drc_warnings=drc_warnings,
        lvs_opens=lvs_opens,
        lvs_shorts=lvs_shorts,
        erc_errors=erc_errors,
        erc_warnings=erc_warnings,
        health_score=score,
    )


def analytics_to_markdown(analytics: BoardAnalytics, board_name: str) -> str:
    """Render a clean Markdown report suitable for pasting into notes or issues."""
    lines = [
        f"# {board_name} — Design Summary",
        "",
        f"- **Health Score:** {analytics.health_score} / 100",
        f"- **Board Size:** {analytics.board_size_mm[0]:.1f} × {analytics.board_size_mm[1]:.1f} mm",
        f"- **Utilization:** {analytics.occupied_holes} / {analytics.usable_holes} holes ({analytics.utilization_pct:.1f}%)",
        f"- **Parts:** {analytics.placed_parts} placed, {analytics.unplaced_parts} unplaced",
        f"- **Nets:** {analytics.routed_net_count} / {analytics.net_count} routed ({analytics.unrouted_links} links left)",
        f"- **Max Height:** {analytics.max_height_mm:.1f} mm"
        + (f" ({analytics.tallest_ref})" if analytics.tallest_ref else "")
        + (
            f" / limit {analytics.height_limit_mm:.1f} mm"
            if analytics.height_limit_mm is not None
            else ""
        ),
        f"- **Checks:** DRC {analytics.drc_errors} err / {analytics.drc_warnings} warn · "
        f"LVS {analytics.lvs_opens} open / {analytics.lvs_shorts} short · "
        f"ERC {analytics.erc_errors} err / {analytics.erc_warnings} warn",
        f"- **Wiring:** {analytics.total_solder_mm:.1f} mm solder · {analytics.total_wire_mm:.1f} mm wire · "
        f"{analytics.bent_wire_count} bent · max stack {analytics.max_wire_stack} · {analytics.crossing_count} crossings",
    ]
    if analytics.breakdown:
        lines.extend(["", "## Conductors", "", "| Kind | Count | Total Length (mm) |", "|---|---:|---:|"])
        for row in analytics.breakdown:
            lines.append(f"| {row.kind} | {row.count} | {row.total_length_mm:.1f} |")
    if analytics.electrical_rows:
        lines.extend([
            "",
            "## Net Electrical Estimate",
            "",
            "| Net | Class | Current (A) | R (mΩ) | Drop (mV) | Loss (mW) | Min AWG | Status |",
            "|---|---|---:|---:|---:|---:|---:|---|",
        ])
        for net in analytics.electrical_rows:
            cur = f"{net.current_a:.2f}" if net.current_a is not None else "—"
            awg = f"AWG {net.min_awg}" if net.min_awg is not None else "—"
            status = "OVER" if net.over_capacity else "OK"
            lines.append(
                f"| {net.net_name} | {net.net_class} | {cur} | {net.resistance_mohm:.2f} | "
                f"{net.voltage_drop_mv:.2f} | {net.power_loss_mw:.2f} | {awg} | {status} |"
            )
    return "\n".join(lines) + "\n"
