"""Focused tests for 2D/3D wire highlight & tracing and the upgraded Build Guide bench."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import QApplication

from perfboard_studio.footprints import footprint_lookup
from perfboard_studio.geometry import all_pin_holes
from perfboard_studio.persist import deserialize_document
from perfboard_studio.ui.main import MainWindow
from perfboard_studio.ui.view2d import (
    TRACE_DIM_OTHER_COPPER,
    TRACE_DIM_PART,
    BoardScene,
    describe_conductor_trace,
)

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def _load_example(name: str):
    result = deserialize_document((EXAMPLES / f"{name}.perf").read_text(encoding="utf-8"))
    assert result.ok and result.document is not None
    return result.document


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        return QApplication(["perfboard-studio-trace-tests"])
    assert isinstance(app, QApplication)
    return app


def test_2d_wire_selection_dims_clutter_and_restores_on_clear() -> None:
    _ensure_qapp()
    doc = _load_example("atmega328-relay")
    lookup = footprint_lookup()
    scene = BoardScene(doc, lookup, side="bottom")
    assert scene.wire_trace_layer is not None

    # Pick an insulated wire with at least two hops so endpoints are clearly separated.
    target = next(c for c in doc.conductors if c.kind == "insulated-wire" and len(c.path) >= 2)
    end_holes = {target.path[0], target.path[-1]}
    endpoint_comp_ids = {
        comp.id
        for comp in doc.components
        if (fp := lookup(comp.footprint_id)) is not None
        and any(hole in end_holes for _pin, hole in all_pin_holes(comp, fp))
    }

    scene.select_conductors([target.id])
    assert scene.wire_trace_layer._selected == (target.id,)
    assert scene.conductor_items[target.id].trace_opacity == pytest.approx(1.0)
    assert any(
        item.trace_opacity == pytest.approx(TRACE_DIM_OTHER_COPPER)
        for cid, item in scene.conductor_items.items()
        if cid != target.id
    )
    for comp_id in endpoint_comp_ids:
        assert scene.component_items[comp_id].trace_opacity == pytest.approx(1.0)
    assert any(
        item.trace_opacity == pytest.approx(TRACE_DIM_PART)
        for comp_id, item in scene.component_items.items()
        if comp_id not in endpoint_comp_ids
    )

    scene.clearSelection()
    assert scene.wire_trace_layer._selected == ()
    assert all(item.trace_opacity == pytest.approx(1.0) for item in scene.conductor_items.values())
    assert all(item.trace_opacity == pytest.approx(1.0) for item in scene.component_items.values())


def test_describe_conductor_trace_returns_net_endpoints_and_length() -> None:
    doc = _load_example("ne555-astable")
    lookup = footprint_lookup()
    target = next(c for c in doc.conductors if len(c.path) >= 2)
    info = describe_conductor_trace(doc, lookup, target.id)
    assert info is not None
    net_name, start_label, end_label, length_mm = info
    assert isinstance(net_name, str)
    assert start_label
    assert end_label
    assert length_mm > 0.0


def test_3d_wire_selection_dims_unrelated_conductors_and_builds_trace_marks() -> None:
    vtk = pytest.importorskip("vtk")
    from perfboard_studio.ui import view3d

    a = vtk.vtkActor()
    b = vtk.vtkActor()
    part = vtk.vtkActor()
    for actor in (a, b, part):
        actor.GetProperty().SetColor(0.3, 0.4, 0.5)
        actor.GetProperty().SetRoughness(0.5)
        actor.GetProperty().SetOpacity(1.0)

    owners = {
        a: ("conductor", "w1"),
        b: ("conductor", "w2"),
        part: ("component", "u1"),
    }
    tinted: dict = {}
    dimmed: dict = {}

    assert view3d.show_selection(
        owners, {"w1"}, tinted, dim_other_conductors=True, dimmed=dimmed
    )
    assert a.GetProperty().GetOpacity() == pytest.approx(1.0)
    assert b.GetProperty().GetOpacity() == pytest.approx(1.0)
    assert b.GetProperty().GetColor() == pytest.approx(view3d.TRACE_DIM_CONDUCTOR_RGB)
    assert b.GetProperty().GetRoughness() == pytest.approx(view3d.TRACE_DIM_CONDUCTOR_ROUGHNESS)
    assert b in dimmed and len(dimmed[b]) == 3
    assert part.GetProperty().GetOpacity() == pytest.approx(1.0)

    assert view3d.show_selection(
        owners, set(), tinted, dim_other_conductors=False, dimmed=dimmed
    )
    assert b.GetProperty().GetOpacity() == pytest.approx(1.0)
    assert b.GetProperty().GetColor() == pytest.approx((0.3, 0.4, 0.5))
    assert b.GetProperty().GetRoughness() == pytest.approx(0.5)
    assert dimmed == {}
    assert tinted == {}

    doc = _load_example("ne555-astable")
    cid = doc.conductors[0].id
    marks = view3d.build_conductor_trace_marks(doc, [cid])
    # Two endpoints (start + end) × two faces (top + bottom) = 4 unlit rings.
    assert len(marks) == 4
    assert all(not actor.GetProperty().GetLighting() for actor in marks)

    ren = vtk.vtkRenderer()
    view3d.focus_camera_on_holes(ren, doc, doc.conductors[0].path, flipped=True)
    cam = ren.GetActiveCamera()
    assert cam.GetPosition() != (0.0, 0.0, 1.0)


def test_3d_pick_conductor_selects_wire_in_2d_and_attaches_trace_marks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    vtk = pytest.importorskip("vtk")
    from perfboard_studio.ui import view3d

    _ensure_qapp()
    doc = _load_example("ne555-astable")
    cid = doc.conductors[0].id
    win = MainWindow(doc)
    try:
        ren = vtk.vtkRenderer()
        actor_sel = vtk.vtkActor()
        actor_other = vtk.vtkActor()
        for actor in (actor_sel, actor_other):
            actor.GetProperty().SetColor(0.2, 0.3, 0.4)
            actor.GetProperty().SetRoughness(0.5)
            actor.GetProperty().SetOpacity(1.0)

        class _DummyWidget:
            def GetRenderWindow(self):
                class _RW:
                    def Render(self) -> None:
                        pass

                return _RW()

        win._vtk_renderer = ren
        win.vtk_widget = _DummyWidget()
        win._3d_owners = {
            actor_sel: ("conductor", cid),
            actor_other: ("conductor", "other-wire"),
        }
        win._3d_subject = win.bus.board_id
        monkeypatch.setattr(view3d, "owner_at", lambda _r, _o, _x, _y: ("conductor", cid))

        win.pick_in_3d(10, 10)
        assert win.scene.selected_conductor_ids() == (cid,)
        assert len(win._3d_trace_marks) == 4
        assert actor_other.GetProperty().GetOpacity() == pytest.approx(1.0)
        assert actor_other.GetProperty().GetColor() == pytest.approx(
            view3d.TRACE_DIM_CONDUCTOR_RGB
        )
    finally:
        win.close()


def test_bench_guide_visual_strip_filter_flip_3d_and_floating_minimap() -> None:
    _ensure_qapp()
    doc = _load_example("atmega328-relay")
    win = MainWindow(doc)
    try:
        win.resize(1400, 900)
        win.show()
        win.dock_guide.show()
        win.dock_guide.raise_()
        win._on_guide_visibility_changed(True)
        QApplication.processEvents()
        bench = win.bench

        # Minimap floats inside the step picture instead of reserving a blank strip below it.
        assert bench.minimap.parent() is bench.picture

        # Resistor step populates 4 colour bands, visual_strip, phase badge, connections, up next.
        res_idx = next(i for i, item in enumerate(bench.items) if item.resistor_bands)
        bench.show_item(res_idx)
        assert not bench.minimap.pixmap().isNull()
        assert len(bench.items[res_idx].resistor_bands) == 4
        assert bench.visual_strip.isVisibleTo(bench)
        assert bench.phase_badge.isVisibleTo(bench)
        assert "/" in bench.phase_badge.text()
        assert bench.connections_box.isVisibleTo(bench)
        assert bench.up_next_bar.isVisibleTo(bench)

        # Bench focus highlights part/wire without selecting Qt courtyard box.
        doc_scene = BoardScene(doc, footprint_lookup(), side="top")
        res_cid = bench.items[res_idx].component_id
        assert res_cid is not None
        doc_scene.set_bench_focus(component_id=res_cid)
        assert doc_scene.selectedItems() == []
        assert doc_scene.component_items[res_cid].trace_opacity == pytest.approx(1.0)

        # Wire step populates endpoint labels, visual_strip, and electrical summary.
        wire_idx = next(
            i for i, item in enumerate(bench.items) if item.kind == "conductor" and item.holes
        )
        bench.show_item(wire_idx)
        assert all(bench.items[wire_idx].endpoint_labels)
        assert bench.visual_strip.isVisibleTo(bench)
        assert bench.electrical_label.isVisibleTo(bench)

        # Flip toggles effective side without mutating the item.
        orig_solder = bench.items[wire_idx].solder_side
        bench.flip_btn.setChecked(True)
        assert bench.flip_override is True
        assert bench._effective_solder_side(bench.items[wire_idx]) is (not orig_solder)
        assert ("Solder side" in bench.side.text()) is (not orig_solder)

        # Step filter narrows the left rail cleanly.
        full_count = bench.steps.count()
        bench.step_filter.setText("R1")
        assert 0 < bench.steps.count() < full_count
        bench.step_filter.clear()

        # Remaining filter hides ticked items.
        bench._tick(bench.items[0].key, True)
        count_all = bench.steps.count()
        bench.remaining_only.setChecked(True)
        assert bench.steps.count() < count_all
        bench.remaining_only.setChecked(False)

        # 3D mode toggles cleanly when a picture_3d callback returns a valid pixmap.
        stub = QPixmap(QSize(320, 220))
        stub.fill(QColor("#1e293b"))
        orig_cb = bench._picture_3d
        bench._picture_3d = lambda _item, _size, _solder: stub
        bench.view_3d_btn.setEnabled(True)
        bench.set_view_mode("3d")
        assert bench.view_mode == "3d"
        assert bench.view_3d_btn.isChecked()
        bench._picture_3d = orig_cb
    finally:
        win.close()
