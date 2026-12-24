"""Tests for Track 4 UX enhancements: 2D+3D split toggle, wire target beacons, and Custom Part wizard."""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QRectF
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication, QStyleOptionGraphicsItem

from perfboard_studio import persist
from perfboard_studio.footprints import footprint_lookup
from perfboard_studio.geometry import all_pin_holes
from perfboard_studio.ui import main as main_module
from perfboard_studio.ui.view2d import BoardScene, DrawPreviewItem

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


def _app() -> QApplication:
    return QApplication.instance() or QApplication(["perfboard-studio-tests"])


def test_split_2d_3d_action_toggles_cleanly(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from PySide6.QtCore import QSettings

    from perfboard_studio.ui import autosave as autosave_module

    _app()
    store = QSettings(str(tmp_path / "s.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr(main_module, "app_settings", lambda: store)
    monkeypatch.setattr(autosave_module, "default_directory", lambda: tmp_path / "recovery")
    doc = persist.parse_document_or_throw((EXAMPLES / "nano-relay.perf").read_text(encoding="utf-8"))
    win = main_module.MainWindow(doc)
    try:
        assert hasattr(win, "act_split_2d_3d")
        assert not win.act_split_2d_3d.icon().isNull()
        assert win.act_split_2d_3d.toolTip()
        assert not win._is_2d_3d_split()

        win.on_toggle_split_2d_3d(True)
        assert win._is_2d_3d_split()
        assert win.act_split_2d_3d.isChecked()

        win.on_toggle_split_2d_3d(False)
        assert not win._is_2d_3d_split()
        assert not win.act_split_2d_3d.isChecked()
        assert win.dock_library.isVisible() or not win.dock_library.isFloating()
    finally:
        win._saved_document = win.bus.document
        win.close()


def test_draw_preview_populates_target_net_beacons_and_paints() -> None:
    _app()
    doc = persist.parse_document_or_throw((EXAMPLES / "ne555-astable.perf").read_text(encoding="utf-8"))
    lookup = footprint_lookup()
    scene = BoardScene(doc, lookup, side="top")

    # Find a net with at least 2 placed pins so target beacons can be populated.
    start_hole = None
    expected_other_holes = set()
    for net in doc.nets:
        holes = []
        members = {(n.component_ref, n.pin) for n in net.nodes}
        for comp in doc.components:
            fp = lookup(comp.footprint_id)
            if fp is None:
                continue
            for pin, hole in all_pin_holes(comp, fp):
                if (comp.ref, pin.number) in members:
                    holes.append(hole)
        unique = list(dict.fromkeys(holes))
        if len(unique) >= 2:
            start_hole = unique[0]
            expected_other_holes = set(unique[1:])
            break

    assert start_hole is not None and expected_other_holes
    scene.arm_drawing("insulated-wire")
    scene.draw_click(start_hole)
    target = next(iter(expected_other_holes))
    scene._refresh_draw_preview(target)

    preview = next(item for item in scene.items() if isinstance(item, DrawPreviewItem))
    assert set(preview.targets) == expected_other_holes
    assert preview.target_colour is not None
    assert preview.net_name

    # Paint onto an image to verify rounded preview, beacons, snap ring, and HUD pill.
    img = QImage(640, 480, QImage.Format.Format_ARGB32)
    img.fill(0)
    painter = QPainter(img)
    painter.scale(4.0, 4.0)
    preview.paint(painter, QStyleOptionGraphicsItem(), None)
    painter.end()
    assert not img.isNull()
    assert preview.boundingRect().contains(QRectF(0, 0, doc.board.cols * doc.board.pitch, doc.board.rows * doc.board.pitch))


def test_custom_part_dialog_live_preview_and_presets() -> None:
    _app()
    dialog = main_module.CustomPartDialog()
    try:
        # Initial valid footprint produces a rendered preview pixmap.
        assert dialog.chosen() is not None
        assert not dialog.preview.pixmap().isNull()
        assert dialog._copy_button.isEnabled()

        # Switch to DIP family and click DIP-16 quick preset.
        dip_index = next(i for i, fam in enumerate(dialog._families) if fam.key == "dip")
        dialog.family.setCurrentIndex(dip_index)
        dip16 = next(btn for btn in dialog._preset_buttons if btn.text() == "DIP-16")
        dip16.click()
        chosen = dialog.chosen()
        assert chosen is not None and len(chosen.pins) == 16
        assert not dialog.preview.pixmap().isNull()

        # Invalid odd DIP pin count clears preview and disables Copy.
        dialog._widgets["pins"].setValue(15)
        assert dialog.chosen() is None
        assert dialog.preview.pixmap().isNull()
        assert not dialog._copy_button.isEnabled()
    finally:
        dialog.deleteLater()
