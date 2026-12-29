"""Tests for PCB fabrication export (Gerber X2 + Excellon drill ZIP)."""

from __future__ import annotations

import io
import math
import re
import zipfile
from itertools import pairwise
from pathlib import Path

import pytest

from perfboard_studio import gerber_export, persist
from perfboard_studio.connectivity import extract_physical_nets
from perfboard_studio.footprints import footprint_lookup
from perfboard_studio.geometry import (
    all_pin_holes,
    board_outline_mm,
    hole_to_mm,
    is_inside_board,
)
from perfboard_studio.gerber_export import (
    FabBoard,
    FabOptions,
    _to_gerber,
    build_fab_board,
    export_gerber_package,
)
from perfboard_studio.model import (
    Board,
    BoardNote,
    ComponentInstance,
    DocumentMeta,
    EdgeConnector,
    HoleCoord,
    MountingHole,
    Net,
    PerfDocument,
    SolderTraceConductor,
    TrackCut,
    WireConductor,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
EXAMPLES_DIR = REPO_ROOT / "examples"


def _doc(
    *,
    cols: int = 12,
    rows: int = 8,
    board_type: str = "pad-per-hole",
    components: tuple[ComponentInstance, ...] = (),
    conductors: tuple[SolderTraceConductor | WireConductor, ...] = (),
    nets: tuple[Net, ...] = (),
    cuts: tuple[TrackCut, ...] = (),
    mounting_holes: tuple[MountingHole, ...] = (),
    edge_connectors: tuple[EdgeConnector, ...] = (),
    board_notes: tuple[BoardNote, ...] = (),
) -> PerfDocument:
    board = Board(
        type=board_type,  # type: ignore[arg-type]
        cols=cols,
        rows=rows,
        pitch=2.54,
        thickness=1.6,
        material="FR4",
        pad_diameter=1.9,
        drill_diameter=1.0,
        strip_axis="horizontal" if board_type == "stripboard" else None,
    )
    return PerfDocument(
        meta=DocumentMeta(name="test-board", created="2026-01-01T00:00:00Z", modified="2026-01-01T00:00:00Z"),
        board=board,
        components=components,
        conductors=conductors,
        cuts=cuts,
        nets=nets,
        mounting_holes=mounting_holes,
        edge_connectors=edge_connectors,
        board_notes=board_notes,
    )


def _seg_seg_dist(
    a1: tuple[float, float],
    a2: tuple[float, float],
    b1: tuple[float, float],
    b2: tuple[float, float],
) -> float:
    def cross(o: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> float:
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    def on_seg(a: tuple[float, float], b: tuple[float, float], p: tuple[float, float]) -> bool:
        return (
            min(a[0], b[0]) - 1e-9 <= p[0] <= max(a[0], b[0]) + 1e-9
            and min(a[1], b[1]) - 1e-9 <= p[1] <= max(a[1], b[1]) + 1e-9
        )

    d1, d2 = cross(b1, b2, a1), cross(b1, b2, a2)
    d3, d4 = cross(a1, a2, b1), cross(a1, a2, b2)
    if ((d1 > 1e-9 and d2 < -1e-9) or (d1 < -1e-9 and d2 > 1e-9)) and (
        (d3 > 1e-9 and d4 < -1e-9) or (d3 < -1e-9 and d4 > 1e-9)
    ):
        return 0.0
    if abs(d1) <= 1e-9 and on_seg(b1, b2, a1):
        return 0.0
    if abs(d2) <= 1e-9 and on_seg(b1, b2, a2):
        return 0.0
    if abs(d3) <= 1e-9 and on_seg(a1, a2, b1):
        return 0.0
    if abs(d4) <= 1e-9 and on_seg(a1, a2, b2):
        return 0.0
    return min(
        _pt_seg_dist(a1, b1, b2),
        _pt_seg_dist(a2, b1, b2),
        _pt_seg_dist(b1, a1, a2),
        _pt_seg_dist(b2, a1, a2),
    )


def _pt_seg_dist(
    p: tuple[float, float],
    s1: tuple[float, float],
    s2: tuple[float, float],
) -> float:
    dx, dy = s2[0] - s1[0], s2[1] - s1[1]
    l2 = dx * dx + dy * dy
    if l2 < 1e-12:
        return math.hypot(p[0] - s1[0], p[1] - s1[1])
    t = max(0.0, min(1.0, ((p[0] - s1[0]) * dx + (p[1] - s1[1]) * dy) / l2))
    return math.hypot(p[0] - (s1[0] + t * dx), p[1] - (s1[1] + t * dy))


def _assert_clean_fab_and_lvs(doc: PerfDocument, fab: FabBoard) -> None:
    """Assert zero shorts, >= 0.15 mm clearance, and 100% electrical equivalence."""
    lookup = footprint_lookup()
    # 1) Track-to-track clearance on same layer across different nets.
    segs = [
        (tr.layer, tr.net_key, tr.width, a, b)
        for tr in fab.tracks
        for a, b in pairwise(tr.points)
    ]
    for i, (l1, n1, w1, a1, a2) in enumerate(segs):
        for l2, n2, w2, b1, b2 in segs[i + 1 :]:
            if l1 != l2 or n1 == n2:
                continue
            gap = _seg_seg_dist(a1, a2, b1, b2) - (w1 + w2) / 2.0
            assert gap >= 0.15 - 1e-6, f"Track-track clearance {gap:.3f} mm on {l1}"

    # 2) Track-to-foreign-pad clearance.
    cu_pads = [p for p in fab.pads if p.layers != "none" and p.net_key is not None]
    for l1, n1, w1, a1, a2 in segs:
        for pad in cu_pads:
            if pad.net_key == n1 or pad.layers not in ("both", l1):
                continue
            gap = _pt_seg_dist((pad.x, pad.y), a1, a2) - w1 / 2.0 - max(pad.width, pad.height) / 2.0
            assert gap >= 0.15 - 1e-6, f"Track-pad clearance {gap:.3f} mm on {l1}"

    # 3) Pad-to-pad & via-to-pad clearance across different nets.
    pth = [p for p in fab.pads if p.kind in ("component", "via")]
    for i, pa in enumerate(pth):
        for pb in pth[i + 1 :]:
            if pa.net_key == pb.net_key:
                continue
            gap = math.hypot(pa.x - pb.x, pa.y - pb.y) - (pa.width + pb.width) / 2.0
            assert gap >= 0.15 - 1e-6, f"Pad-pad clearance {gap:.3f} mm ({pa.kind} vs {pb.kind})"

    # 4) Electrical equivalence against connectivity.extract_physical_nets.
    parent: dict[tuple[tuple[float, float], str], tuple[tuple[float, float], str]] = {}

    def find(x: tuple[tuple[float, float], str]) -> tuple[tuple[float, float], str]:
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: tuple[tuple[float, float], str], b: tuple[tuple[float, float], str]) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    def q(x: float, y: float) -> tuple[float, float]:
        return (round(x, 3), round(y, 3))

    for pad in fab.pads:
        if pad.layers == "none":
            continue
        p = q(pad.x, pad.y)
        if pad.layers == "both":
            union((p, "top"), (p, "bottom"))
        else:
            find((p, pad.layers))

    segs_by_layer: dict[str, list[tuple[tuple[float, float], tuple[float, float], float]]] = {
        "top": [],
        "bottom": [],
    }
    for tr in fab.tracks:
        pts = [q(x, y) for x, y in tr.points]
        for a, b in pairwise(pts):
            union((a, tr.layer), (b, tr.layer))
            segs_by_layer[tr.layer].append((a, b, tr.width))

    all_pts: dict[str, set[tuple[float, float]]] = {"top": set(), "bottom": set()}
    for pt, layer in list(parent):
        all_pts[layer].add(pt)
    for layer in ("top", "bottom"):
        for a, b, w in segs_by_layer[layer]:
            for pt in all_pts[layer]:
                if _pt_seg_dist(pt, a, b) <= w / 2.0 + 0.01:
                    union((pt, layer), (a, layer))

    outline = board_outline_mm(doc.board)
    pin_pos: dict[tuple[str, str], tuple[float, float]] = {}
    for comp in doc.components:
        fp = lookup(comp.footprint_id)
        if fp is None:
            continue
        for pin, coord in all_pin_holes(comp, fp):
            if is_inside_board(coord, doc.board):
                gx, gy = _to_gerber(hole_to_mm(coord, doc.board), outline)
                pin_pos[(comp.ref, pin.number)] = q(gx, gy)

    net_roots: dict[tuple[tuple[float, float], str], str] = {}
    for pnet in extract_physical_nets(doc, lookup):
        roots = {
            find((pin_pos[(pref.component_ref, pref.pin)], "bottom"))
            for pref in pnet.pins
            if (pref.component_ref, pref.pin) in pin_pos
        }
        assert len(roots) <= 1, f"Open circuit in fabricated net {pnet.id}"
        for r in roots:
            assert net_roots.get(r, pnet.id) == pnet.id, f"Short between {net_roots[r]} and {pnet.id}"
            net_roots[r] = pnet.id


# ---------------------------------------------------------------------------
# Format, coordinates and determinism
# ---------------------------------------------------------------------------


def test_gerber_x2_and_excellon_structure_and_determinism() -> None:
    lookup = footprint_lookup()
    doc = _doc(
        components=(
            ComponentInstance(id="c1", ref="R1", value="10k", footprint_id="r-axial-4", anchor=HoleCoord(1, 1)),
            ComponentInstance(id="c2", ref="R2", value="10k", footprint_id="r-axial-4", anchor=HoleCoord(1, 3)),
        ),
        conductors=(
            SolderTraceConductor(
                id="s1",
                path=(HoleCoord(1, 1), HoleCoord(1, 2), HoleCoord(1, 3)),
                side="bottom",
            ),
        ),
    )
    pkg1 = export_gerber_package(doc, lookup, name="demo", timestamp="2026-12-16T10:00:00Z")
    pkg2 = export_gerber_package(doc, lookup, name="demo", timestamp="2026-12-16T10:00:00Z")

    assert pkg1.to_zip_bytes("2026-12-16T10:00:00Z") == pkg2.to_zip_bytes("2026-12-16T10:00:00Z")
    names = [name for name, _ in pkg1.files]
    assert names == [
        "demo-F_Cu.gtl",
        "demo-B_Cu.gbl",
        "demo-F_Mask.gts",
        "demo-B_Mask.gbs",
        "demo-F_Silkscreen.gto",
        "demo-B_Silkscreen.gbo",
        "demo-Edge_Cuts.gm1",
        "demo-PTH.drl",
    ]

    files = dict(pkg1.files)
    # Every file is pure ASCII with Gerber X2 or Excellon 2 markers.
    for fname, text in pkg1.files:
        text.encode("ascii")
        if fname.endswith(".drl"):
            assert text.startswith("M48\n")
            assert "FMAT,2\n" in text
            assert "METRIC\n" in text
            assert text.endswith("T0\nM30\n")
        else:
            assert "%FSLAX46Y46*%\n" in text
            assert "%MOMM*%\n" in text
            assert "%TF.GenerationSoftware,Medinstech,Perfboard Studio," in text
            assert "%TF.CreationDate,2026-12-16T10:00:00Z*%\n" in text
            assert text.endswith("M02*\n")

    assert "%TF.FileFunction,Copper,L1,Top*%" in files["demo-F_Cu.gtl"]
    assert "%TF.FileFunction,Copper,L2,Bot*%" in files["demo-B_Cu.gbl"]
    assert "%TF.FileFunction,Soldermask,Top*%" in files["demo-F_Mask.gts"]
    assert "%TF.FilePolarity,Negative*%" in files["demo-F_Mask.gts"]
    assert "%TF.FileFunction,Profile,NP*%" in files["demo-Edge_Cuts.gm1"]

    # Closed outline rectangle from (0, 0) to (width, height).
    outline = board_outline_mm(doc.board)
    w_int = round(outline.width * 1_000_000)
    h_int = round(outline.height * 1_000_000)
    edge = files["demo-Edge_Cuts.gm1"]
    assert f"X0Y0D02*\nX{w_int}Y0D01*\nX{w_int}Y{h_int}D01*\nX0Y{h_int}D01*\nX0Y0D01*\n" in edge

    # 4 component pins -> 4 PTH drill hits in Excellon file.
    hits = re.findall(r"^X[\d.]+Y[\d.]+$", files["demo-PTH.drl"], re.M)
    assert len(hits) == 4

    # ZIP unpacks cleanly and matches every file byte-for-byte.
    with zipfile.ZipFile(io.BytesIO(pkg1.to_zip_bytes("2026-12-16T10:00:00Z"))) as zf:
        assert zf.testzip() is None
        assert zf.namelist() == names
        for fname, text in pkg1.files:
            assert zf.read(fname).decode("ascii") == text


def test_gerber_coordinate_orientation_has_a1_at_top_left() -> None:
    """+X grows right and +Y grows UP in Gerber, so A1 sits near top-left (small X, large Y)."""
    lookup = footprint_lookup()
    doc = _doc(
        cols=10,
        rows=6,
        components=(
            ComponentInstance(id="c1", ref="J1", value="", footprint_id="hdr-1x2", anchor=HoleCoord(0, 0)),
        ),
    )
    fab = build_fab_board(doc, lookup)
    pads = sorted([p for p in fab.pads if p.kind == "component"], key=lambda p: (p.x, -p.y))
    # hdr-1x2 at A1 (0, 0) has pins at A1 (0, 0) and A2 (0, 1) — or B1 (1, 0).
    p_a1 = next(p for p in pads if math.isclose(p.x, 1.27, abs_tol=1e-3) and math.isclose(p.y, fab.height_mm - 1.27, abs_tol=1e-3))
    other = next(p for p in pads if p is not p_a1)
    assert other.x >= p_a1.x - 1e-6
    assert other.y <= p_a1.y + 1e-6


# ---------------------------------------------------------------------------
# 2-layer conflict resolution: over-pin wires, crossings, vias, stripboards
# ---------------------------------------------------------------------------


def test_over_pin_insulated_wire_reroutes_around_foreign_pad() -> None:
    """An insulated wire passing over a foreign pin must jog around that PTH pad on the PCB."""
    lookup = footprint_lookup()
    # R1 pin 1 at (1, 2), R2 pin 1 at (2, 2) [foreign!], R3 pin 1 at (3, 2).
    # Wire connects (1, 2) -> (3, 2) straight through (2, 2).
    doc = _doc(
        cols=8,
        rows=8,
        components=(
            ComponentInstance(id="c1", ref="R1", value="1k", footprint_id="r-axial-3", anchor=HoleCoord(1, 2), rotation=90),
            ComponentInstance(id="c2", ref="R2", value="2k", footprint_id="r-axial-3", anchor=HoleCoord(2, 2), rotation=90),
            ComponentInstance(id="c3", ref="R3", value="3k", footprint_id="r-axial-3", anchor=HoleCoord(3, 2), rotation=90),
        ),
        conductors=(
            WireConductor(
                id="w1",
                path=(HoleCoord(1, 2), HoleCoord(3, 2)),
                kind="insulated-wire",
                side="bottom",
            ),
        ),
    )
    fab = build_fab_board(doc, lookup)
    assert fab.stats.component_pads == 6
    assert fab.stats.unrouted_conductors == 0
    assert fab.stats.rerouted_conductors == 1
    _assert_clean_fab_and_lvs(doc, fab)


def test_crossing_bottom_insulated_wire_promotes_to_top_copper() -> None:
    """A bottom insulated wire crossing a bottom solder trace promotes cleanly to F_Cu."""
    lookup = footprint_lookup()
    doc = _doc(
        cols=10,
        rows=10,
        components=(
            ComponentInstance(id="c1", ref="R1", value="1k", footprint_id="r-axial-3", anchor=HoleCoord(1, 3), rotation=90),
            ComponentInstance(id="c2", ref="R2", value="1k", footprint_id="r-axial-3", anchor=HoleCoord(5, 3), rotation=90),
            ComponentInstance(id="c3", ref="R3", value="1k", footprint_id="r-axial-3", anchor=HoleCoord(3, 1)),
            ComponentInstance(id="c4", ref="R4", value="1k", footprint_id="r-axial-3", anchor=HoleCoord(3, 5)),
        ),
        conductors=(
            SolderTraceConductor(
                id="s1",
                path=(HoleCoord(1, 3), HoleCoord(2, 3), HoleCoord(3, 3), HoleCoord(4, 3), HoleCoord(5, 3)),
                side="bottom",
            ),
            WireConductor(
                id="w1",
                path=(HoleCoord(3, 1), HoleCoord(3, 5)),
                kind="insulated-wire",
                side="bottom",
            ),
        ),
    )
    fab = build_fab_board(doc, lookup)
    assert fab.stats.component_pads == 8
    assert fab.stats.unrouted_conductors == 0
    assert fab.stats.top_tracks >= 1
    assert fab.stats.bottom_tracks >= 1
    _assert_clean_fab_and_lvs(doc, fab)


def test_pinless_junction_between_bottom_trace_and_top_wire_gets_plated_via() -> None:
    """A pinless hole where a bottom trace meets a top wire must get a plated via."""
    lookup = footprint_lookup()
    doc = _doc(
        cols=10,
        rows=8,
        components=(
            ComponentInstance(id="c1", ref="R1", value="1k", footprint_id="r-axial-3", anchor=HoleCoord(1, 2)),
            ComponentInstance(id="c2", ref="R2", value="1k", footprint_id="r-axial-3", anchor=HoleCoord(5, 5)),
        ),
        conductors=(
            SolderTraceConductor(
                id="s1",
                path=(HoleCoord(1, 2), HoleCoord(1, 3), HoleCoord(1, 4), HoleCoord(1, 5)),
                side="bottom",
            ),
            WireConductor(
                id="w1",
                path=(HoleCoord(1, 5), HoleCoord(5, 5)),
                kind="top-jumper",
                side="top",
            ),
        ),
    )
    fab = build_fab_board(doc, lookup)
    assert fab.stats.component_pads == 4
    assert fab.stats.vias >= 1
    _assert_clean_fab_and_lvs(doc, fab)


def test_stripboard_active_strips_become_bottom_copper_tracks() -> None:
    """Uncut stripboard runs joining component pins export as B_Cu tracks."""
    lookup = footprint_lookup()
    doc = _doc(
        cols=10,
        rows=8,
        board_type="stripboard",
        components=(
            ComponentInstance(id="c1", ref="R1", value="1k", footprint_id="r-axial-3", anchor=HoleCoord(1, 1), rotation=90),
            ComponentInstance(id="c2", ref="R2", value="1k", footprint_id="r-axial-3", anchor=HoleCoord(4, 1), rotation=90),
            ComponentInstance(id="c3", ref="R3", value="1k", footprint_id="r-axial-3", anchor=HoleCoord(7, 1), rotation=90),
        ),
        cuts=(
            TrackCut(id="cut-1", at=HoleCoord(5, 1)),
            TrackCut(id="cut-2", at=HoleCoord(5, 4)),
        ),
    )
    fab = build_fab_board(doc, lookup)
    assert fab.stats.component_pads == 6
    assert fab.stats.bottom_tracks >= 2
    _assert_clean_fab_and_lvs(doc, fab)


def _strip_beside_a_screw(*, bore: float, rows: int = 8, between: int = 0) -> PerfDocument:
    """R1 and R2 on one strip, and a screw hole just above it that leaves the strip whole but
    comes too near for a straight track down the middle of it."""
    return _doc(
        cols=12,
        rows=rows,
        board_type="stripboard",
        components=(
            ComponentInstance(id="c1", ref="R1", value="1k", footprint_id="r-axial-3", anchor=HoleCoord(1, 2), rotation=90),
            ComponentInstance(id="c2", ref="R2", value="1k", footprint_id="r-axial-3", anchor=HoleCoord(10, 2), rotation=90),
        ),
        mounting_holes=(
            MountingHole(id="mh-1", at=HoleCoord(6, 2), offset_y_mm=-1.27, diameter=bore, head_diameter=6.0),
        ),
    )


def test_a_strip_that_passes_a_screw_hole_is_led_round_it() -> None:
    lookup = footprint_lookup()
    doc = _strip_beside_a_screw(bore=2.2)
    joined = [net for net in extract_physical_nets(doc, lookup) if len(net.pins) == 2]
    assert len(joined) == 2, "the strips are whole on the board"
    fab = build_fab_board(doc, lookup)
    assert fab.stats.unrouted_conductors == 0 and fab.warnings == ()
    _assert_clean_fab_and_lvs(doc, fab)


def test_a_strip_with_no_way_past_a_screw_hole_is_said(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gerber_export._HalfGridBoard, "astar_route", lambda self, request: None)
    fab = build_fab_board(_strip_beside_a_screw(bore=2.2), footprint_lookup())
    assert fab.stats.unrouted_conductors == 1
    assert fab.warnings == (
        "There is no room for a track from B3 to K3: join them with a wire on the finished board.",)


def test_mounting_holes_emit_npth_drill_and_stay_clear_of_tracks() -> None:
    lookup = footprint_lookup()
    doc = _doc(
        cols=10,
        rows=8,
        components=(
            ComponentInstance(id="c1", ref="R1", value="1k", footprint_id="r-axial-3", anchor=HoleCoord(1, 2), rotation=90),
            ComponentInstance(id="c2", ref="R2", value="1k", footprint_id="r-axial-3", anchor=HoleCoord(7, 2), rotation=90),
        ),
        conductors=(
            WireConductor(
                id="w1",
                path=(HoleCoord(1, 2), HoleCoord(7, 2)),
                kind="insulated-wire",
                side="bottom",
            ),
        ),
        mounting_holes=(
            MountingHole(id="mh-1", at=HoleCoord(4, 2), diameter=3.2, head_diameter=6.0),
        ),
    )
    pkg = export_gerber_package(doc, lookup, name="mh-test")
    files = dict(pkg.files)
    assert "mh-test-NPTH.drl" in files
    npth = files["mh-test-NPTH.drl"]
    assert "T1C3.200" in npth
    assert len(re.findall(r"^X[\d.]+Y[\d.]+$", npth, re.M)) == 1
    assert pkg.board.stats.mounting_holes == 1
    assert pkg.board.stats.unrouted_conductors == 0
    _assert_clean_fab_and_lvs(doc, pkg.board)


def test_solder_side_part_and_notes_and_silkscreen_toggle() -> None:
    lookup = footprint_lookup()
    doc = _doc(
        cols=10,
        rows=8,
        components=(
            ComponentInstance(
                id="c1",
                ref="R1",
                value="10k",
                footprint_id="r-axial-4",
                anchor=HoleCoord(2, 2),
                side="top",
            ),
            ComponentInstance(
                id="c2",
                ref="R2",
                value="10k",
                footprint_id="r-axial-4",
                anchor=HoleCoord(2, 5),
                side="bottom",
                mirrored=True,
            ),
        ),
        edge_connectors=(
            EdgeConnector(id="ec-1", edge="bottom", start=1, count=3, outside=False),
        ),
        board_notes=(
            BoardNote(id="n1", text="5V IN", at=HoleCoord(7, 1), side="top"),
        ),
    )
    with_silk = export_gerber_package(doc, lookup, name="silk")
    f_silk = dict(with_silk.files)["silk-F_Silkscreen.gto"]
    b_silk = dict(with_silk.files)["silk-B_Silkscreen.gbo"]
    assert "D01*" in f_silk
    assert "D01*" in b_silk
    assert with_silk.board.stats.edge_fingers == 3

    no_silk = export_gerber_package(
        doc, lookup, name="nosilk", options=FabOptions(include_silkscreen=False)
    )
    assert "D01*" not in dict(no_silk.files)["nosilk-F_Silkscreen.gto"]
    assert "D01*" not in dict(no_silk.files)["nosilk-B_Silkscreen.gbo"]


# ---------------------------------------------------------------------------
# All real example boards: zero shorts, zero opens, fab-clean clearances
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "perf_path",
    sorted(EXAMPLES_DIR.glob("*.perf")),
    ids=lambda p: p.stem,
)
def test_every_example_board_exports_short_free_and_lvs_clean(perf_path: Path) -> None:
    lookup = footprint_lookup()
    doc = persist.deserialize_document(perf_path.read_text(encoding="utf-8")).document
    pkg = export_gerber_package(doc, lookup, name=perf_path.stem)
    fab = pkg.board
    assert fab.stats.unrouted_conductors == 0, f"{perf_path.name}: {fab.warnings}"
    assert fab.warnings == (), f"{perf_path.name}: {fab.warnings}"
    assert fab.stats.component_pads > 0
    _assert_clean_fab_and_lvs(doc, fab)

    zip_bytes = pkg.to_zip_bytes()
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        assert zf.testzip() is None
        names = set(zf.namelist())
        assert f"{pkg.prefix}-F_Cu.gtl" in names
        assert f"{pkg.prefix}-B_Cu.gbl" in names
        assert f"{pkg.prefix}-Edge_Cuts.gm1" in names
        assert f"{pkg.prefix}-PTH.drl" in names
