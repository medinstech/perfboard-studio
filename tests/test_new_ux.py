"""Offscreen UI tests for the new dialogs, spotlight, zoom indicator, favorites, and 3D controls."""

from __future__ import annotations

import os
from itertools import pairwise
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu

from perfboard_studio.command import CommandBus, CommandContext
from perfboard_studio.commands import (
    PlaceComponentPayload,
    create_document_id_generator,
    create_empty_document,
    create_standard_registry,
)
from perfboard_studio.footprints import footprint_lookup
from perfboard_studio.model import DocumentMeta, HoleCoord
from perfboard_studio.persist import parse_document_or_throw
from perfboard_studio.readycircuit import with_each_controller
from perfboard_studio.signalpin import waiting
from perfboard_studio.snippets import plan_insert_snippet
from perfboard_studio.ui.analyticsdialog import AnalyticsPanel
from perfboard_studio.ui.bomsummary import TABS
from perfboard_studio.ui.historydialog import HistoryDialog
from perfboard_studio.ui.main import ROLE_FINDING_KEY, MainWindow
from perfboard_studio.ui.snippetsdialog import SnippetsDialog

from .test_gl import requires_offscreen_gl


def _app() -> QApplication:
    inst = QApplication.instance()
    if isinstance(inst, QApplication):
        return inst
    return QApplication([])


def _window() -> MainWindow:
    _app()
    doc = create_empty_document(
        DocumentMeta(name="UXTest", created="2026-01-01", modified="2026-01-01")
    )
    win = MainWindow(doc)
    win._offer_to_save = lambda: True  # type: ignore[method-assign]
    return win


def test_history_dialog_jumps_to_step() -> None:
    window = _window()
    window.bus.dispatch(
        "component.place",
        PlaceComponentPayload(ref="R1", footprint_id="r-axial-4", value="10k", anchor=HoleCoord(2, 2)),
    )
    window.bus.dispatch(
        "component.place",
        PlaceComponentPayload(ref="R2", footprint_id="r-axial-4", value="10k", anchor=HoleCoord(4, 4)),
    )
    dlg = HistoryDialog(window, on_jump_to=window._jump_to_history_index)
    dlg.refresh(window.bus.history(), window.bus.redo_history())
    assert dlg.list_widget.count() == 3
    window._jump_to_history_index(1)
    assert len(window.bus.document.components) == 1
    window._jump_to_history_index(2)
    assert len(window.bus.document.components) == 2
    dlg.close()
    window.close()


def test_snippets_dialog_lists_builtins_and_filters() -> None:
    _app()
    dlg = SnippetsDialog(None, [])
    assert dlg.list_widget.count() >= 9
    dlg.search.setText("7805")
    # The one called by it, before the one with it among its parts.
    assert dlg.list_widget.count() == 2
    dlg._accept_current()
    chosen = dlg.chosen()
    assert chosen is not None and chosen.id == "reg-7805"


def _with_controllers(snippet):  # type: ignore[no-untyped-def]
    empty = create_empty_document(DocumentMeta(name="x", created="", modified=""))
    lookup = footprint_lookup()
    return with_each_controller(empty, lookup, plan_insert_snippet(empty, snippet))


def test_a_block_that_waits_for_a_controller_is_offered_one_with_it() -> None:
    _app()
    dlg = SnippetsDialog(None, [], controllers=_with_controllers)
    dlg.search.setText("keypad")
    assert not dlg.controller_row.isHidden()
    names = [dlg.controller_combo.itemText(row) for row in range(dlg.controller_combo.count())]
    assert names[1:] == ["Arduino Nano", "ESP32 DevKit V1", "ESP32-DevKitC V4", "Raspberry Pi Pico", "Blue Pill"]
    dlg._accept_current()
    # Nobody asked for one, so none comes.
    assert dlg.chosen() is not None and dlg.chosen_step() is None
    dlg.controller_combo.setCurrentIndex(3)
    dlg.controller_combo.activated.emit(3)
    # The one picked is kept from one block to the next, and a regulator waits for none.
    dlg.search.setText("7805")
    assert dlg.controller_row.isHidden()
    dlg._accept_current()
    assert dlg.chosen_step() is None
    dlg.search.setText("keypad")
    dlg._accept_current()
    step = dlg.chosen_step()
    assert step is not None and "ESP32-DevKitC V4" in {part.value for part in step.parts}
    bus = CommandBus(
        create_empty_document(DocumentMeta(name="x", created="", modified="")),
        create_standard_registry(), CommandContext(create_document_id_generator(
            create_empty_document(DocumentMeta(name="x", created="", modified="")))))
    assert bus.dispatch("snippet.insert", step).ok
    assert waiting(bus.document, footprint_lookup()) == ()
    bus.undo()
    assert not bus.document.parts and not bus.document.nets


def test_starting_from_a_block_the_whole_circuits_come_first_with_a_controller() -> None:
    _app()
    dlg = SnippetsDialog(None, [], controllers=_with_controllers, starting=True)
    assert dlg.btn_insert.text() == "Start with This Circuit"
    first = dlg.list_widget.item(0).data(0x0100)
    names = [dlg.list_widget.item(row).data(0x0100).id for row in range(dlg.list_widget.count())]
    assert names.index("traffic-light") < names.index("npn-relay-driver") < names.index("reg-7805")
    last = dlg.list_widget.item(dlg.list_widget.count() - 1).data(0x0100)
    assert _with_controllers(first) and not _with_controllers(last)
    dlg._accept_current()
    step = dlg.chosen_step()
    assert step is not None and "Arduino Nano" in {part.value for part in step.parts}


def test_the_block_a_word_names_comes_before_the_ones_it_is_only_about() -> None:
    _app()
    dlg = SnippetsDialog(None, [])
    dlg.search.setText("park")
    found = [dlg.list_widget.item(row).data(0x0100).id for row in range(dlg.list_widget.count())]
    assert found == ["parking-sensor", "distance-alarm"]


def test_analytics_panel_and_bom_tab() -> None:
    window = _window()
    window.on_board_analytics()
    assert window._bom_dialog is not None
    assert window._bom_dialog.tabs.currentIndex() == TABS.index("summary")
    assert isinstance(window._bom_dialog.analytics_panel, AnalyticsPanel)
    window._bom_dialog.close()
    window.close()


def test_net_spotlight_zoom_indicator_favorites_and_layouts() -> None:
    window = _window()
    window.act_net_spotlight.setChecked(True)
    assert window.scene.net_spotlight is True
    assert window.schematic_view._net_spotlight is True
    window.act_net_spotlight.setChecked(False)
    assert window.scene.net_spotlight is False

    window.view.set_zoom_percent(150.0)
    assert round(window.view.zoom_percent()) == 150
    assert window.board_zoom_button.text() == "150%"

    window._toggle_lib_favorite("cat:bc547")
    assert "cat:bc547" in window._lib_favorites
    window._toggle_lib_favorite("cat:bc547")
    assert "cat:bc547" not in window._lib_favorites

    for preset in ("sch-board", "board-3d", "bench", "single"):
        window.on_workspace_layout(preset)
    window.close()


@requires_offscreen_gl
def test_3d_camera_presets_xray_and_ceiling() -> None:
    _app()
    from perfboard_studio.commands import SetHeightLimitPayload
    from perfboard_studio.footprints import footprint_lookup
    from perfboard_studio.ui import view3d

    window = _window()
    res = window.bus.dispatch("height-limit.set", SetHeightLimitPayload(height_limit_mm=12.0))
    assert res.ok
    ren, _stats = view3d.build_renderer(
        window.bus.document,
        footprint_lookup(),
        xray=True,
        show_ceiling=True,
    )
    assert ren.GetActors().GetNumberOfItems() > 0
    for preset in ("iso", "top", "bottom", "front", "side"):
        view3d.apply_camera_preset(ren, preset)
    window.close()


def test_quick_fix_buttons_appear_on_leaf_rows_and_resolve_findings() -> None:
    from PySide6.QtWidgets import QPushButton

    from perfboard_studio.commands import AddConductorPayload, NewWireConductor

    window = _window()
    # Add a floating wire so LVS reports floating-conductor.
    res = window.bus.dispatch(
        "conductor.add",
        AddConductorPayload(
            conductor=NewWireConductor(
                path=(HoleCoord(1, 1), HoleCoord(4, 1)),
                kind="insulated-wire",
            )
        ),
    )
    assert res.ok

    # Locate the leaf finding item inside LVS -> floating-conductor.
    leaf = None
    for i in range(window.drc_tree.topLevelItemCount()):
        root = window.drc_tree.topLevelItem(i)
        if root is None:
            continue
        for j in range(root.childCount()):
            grp = root.child(j)
            if grp is not None and grp.data(0, ROLE_FINDING_KEY) == "lvs:floating-conductor":
                leaf = grp.child(0)
                break

    assert leaf is not None
    window.drc_tree.setCurrentItem(leaf)
    window._say_finding(leaf)
    assert not window.drc_fix_bar.isHidden()
    buttons = window.drc_fix_bar.findChildren(QPushButton)
    assert buttons, "expected Quick Fix button for floating-conductor leaf"
    buttons[0].click()
    assert not window.bus.document.conductors
    window.close()


def test_the_library_menu_works_and_is_freed_when_it_closes() -> None:
    window = _window()
    window._lib_favorites = []
    window._lib_recent = ["cat:bc547"]
    window.library_filter.clear()
    window._refresh_library()
    window.show()
    QApplication.processEvents()
    top = window.library_tree.topLevelItem(0)
    assert top is not None
    top.setExpanded(True)
    pos = window.library_tree.visualItemRect(top.child(0)).center()
    before = set(window.findChildren(QMenu))
    for pinned in (["cat:bc547"], []):
        window._on_library_context_menu(pos)
        (menu,) = set(window.findChildren(QMenu)) - before
        # A click, not trigger(): what closes the menu is part of what is asked here.
        QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=menu.actionGeometry(menu.actions()[0]).center())
        assert window._lib_favorites == pinned
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        assert set(window.findChildren(QMenu)) == before
        top = window.library_tree.topLevelItem(0)
        assert top is not None
        top.setExpanded(True)
        pos = window.library_tree.visualItemRect(top.child(0)).center()
    window.close()


def test_recent_parts_at_top_when_no_favorites_and_live_theme_refresh() -> None:
    window = _window()
    window._lib_favorites = []
    window._lib_recent = ["cat:bc547"]
    window.library_filter.clear()
    window._refresh_library()
    first = window.library_tree.topLevelItem(0)
    assert first is not None and first.text(0) == "Recently Used"

    # Settings exposes Net Spotlight, X-Ray, and Height Limit.
    setting_titles = {row.title for row in window._settings_rows()}
    assert "Net Spotlight" in setting_titles
    assert "X-Ray 3D Bodies" in setting_titles
    assert "Show Height Limit Plane" in setting_titles

    # Live theme switch refreshes open Analytics and History dialogs cleanly.
    window.on_board_analytics()
    window.on_history()
    window.on_theme("light")
    window.on_theme("dark")
    assert window._bom_dialog is not None
    assert window._history_dialog is not None
    window._bom_dialog.close()
    window._history_dialog.close()
    window.close()


def test_kicad_import_wizard_filter_override_and_apply_similar() -> None:
    from perfboard_studio.parsers.kicad import ImportedComponent, KicadNetlistImport
    from perfboard_studio.parsers.kicad_parts import plan_import
    from perfboard_studio.ui.kicadimportdialog import KicadImportDialog

    window = _window()
    imp = KicadNetlistImport(
        components=(
            ImportedComponent(ref="R1", value="10k", footprint=None, lib_part="R", pin_functions=()),
            ImportedComponent(ref="R2", value="10k", footprint=None, lib_part="R", pin_functions=()),
            ImportedComponent(
                ref="U1",
                value="7805",
                footprint="Package_TO_SOT_THT:TO-220-3_Vertical",
                lib_part="L7805",
                pin_functions=(("1", "VI"), ("2", "GND"), ("3", "VO")),
            ),
        ),
        nets=(),
        warnings=(),
    )
    plan = plan_import(imp, window.bus.document, window.lookup)
    dlg = KicadImportDialog(window, imp, plan, window.lookup, "demo.kicad_sch")
    assert dlg.table.rowCount() == 3

    dlg.guessed_only.setChecked(True)
    # Apply override to R1 and confirm R2 updates too.
    r1_combo = dlg._combos["R1"]
    target_idx = r1_combo.findData("r-axial-5")
    if target_idx < 0:
        target_idx = 0
    chosen_fp = str(r1_combo.itemData(target_idx))
    r1_combo.setCurrentIndex(target_idx)
    updated = dlg.updated_plan()
    assert updated.suggestions["R1"].footprint_id == chosen_fp
    assert updated.suggestions["R2"].footprint_id == chosen_fp
    dlg.close()
    window.close()


def test_snippets_dialog_preview_tags_and_edit_metadata() -> None:
    from perfboard_studio.snippets import BUILTIN_SNIPPETS
    from perfboard_studio.ui.snippetsdialog import SnippetsDialog

    _app()
    user_blk = BUILTIN_SNIPPETS[0]
    from dataclasses import replace

    saved = replace(user_blk, id="user-demo", name="Old Name", user=True, tags=("custom", "5v"))
    dlg = SnippetsDialog(None, [saved])
    # Preview widget renders without error and package names are humanized.
    pix = dlg.preview_widget.grab()
    assert not pix.isNull()
    assert dlg.parts_table.item(0, 2) is not None
    # Tag search narrows to matching blocks.
    dlg.search.setText("debounce")
    assert dlg.list_widget.count() == 1
    dlg.search.clear()
    # User block enables Edit Block button.
    dlg.list_widget.setCurrentRow(0)
    assert dlg.btn_edit.isEnabled()
    assert dlg.btn_delete.isEnabled()
    dlg.btn_delete.click()
    assert dlg.user_snippets_modified() is True
    assert dlg.user_snippets() == []
    dlg.close()


def test_a_circuit_block_is_previewed_as_the_sheet_it_becomes() -> None:
    """The preview drew every part as a box of one size, and a net with one pin -- the
    block's input or output -- as a stub that said nothing."""
    from dataclasses import replace

    from perfboard_studio.snippets import BUILTIN_SNIPPETS
    from perfboard_studio.ui.snippetsdialog import SnippetsDialog, block_ends, block_sheet

    _app()
    for snippet in BUILTIN_SNIPPETS:
        drawing = block_sheet(snippet)
        assert drawing is not None
        assert {s.ref for s in drawing.symbols} == {p.local_ref for p in snippet.parts}
        assert not any(s.undefined for s in drawing.symbols), snippet.name
        lone = {net.name for net in snippet.nets if len(net.nodes) == 1}
        # A supply on one pin may be drawn as a rail, which says its own name.
        railed = {rail.net_name for rail in drawing.rails}
        assert {wire.net_name for wire in block_ends(drawing)} == lone - railed, snippet.name
    assert block_sheet(replace(BUILTIN_SNIPPETS[0], parts=())) is None

    dlg = SnippetsDialog(None, [])
    for row in range(dlg.list_widget.count()):
        dlg.list_widget.setCurrentRow(row)
        assert not dlg.preview_widget.grab().isNull()
        packages = [
            dlg.parts_table.item(n, 2).text() for n in range(dlg.parts_table.rowCount())
        ]
        assert not {"relay-srd", "sw-tactile-6x6"} & set(packages), packages
    dlg.close()


def test_header_narrow_and_analytics_empty_state_and_bom_search_visibility() -> None:
    window = _window()
    window.header.set_home(True)
    assert window.header.history_button is not None
    assert window.header.history_button.isHidden()
    window.header.set_home(False)
    window.resize(900, 700)
    window.header.resize(900, window.header.height())
    window.header._fit_search()

    window.on_board_analytics()
    assert window._bom_dialog is not None
    assert window._bom_dialog.search.isHidden()
    assert not window._bom_dialog.analytics_panel.elec_empty_label.isHidden()
    window._bom_dialog.tabs.setCurrentIndex(0)
    assert not window._bom_dialog.search.isHidden()
    window._bom_dialog.close()
    window.close()


def test_large_board_caching_and_adaptive_3d_delay(monkeypatch) -> None:
    from perfboard_studio.commands import AddConductorPayload, NewWireConductor

    window = _window()
    window.dock_schematic.show()
    window._note_in_front(window.dock_schematic)
    window._refresh_schematic_panel()

    calls = 0
    import perfboard_studio.ui.main as main_mod

    orig_build = main_mod.build_schematic

    def _counting_build(*args, **kwargs):
        nonlocal calls
        calls += 1
        return orig_build(*args, **kwargs)

    monkeypatch.setattr(main_mod, "build_schematic", _counting_build)
    # Board-only conductor edit should skip build_schematic().
    res = window.bus.dispatch(
        "conductor.add",
        AddConductorPayload(
            conductor=NewWireConductor(
                path=(HoleCoord(1, 1), HoleCoord(3, 1)),
                kind="insulated-wire",
            )
        ),
    )
    assert res.ok
    assert calls == 0

    # Adaptive 3D delay scales when _last_3d_ms is slow.
    assert window._3d_refresh_delay_ms() == window.REFRESH_3D_AFTER_MS
    window._last_3d_ms = 180.0
    assert window._3d_refresh_delay_ms() >= 360
    window.flush_pending_checks()
    window.close()


def test_every_quick_preset_makes_the_part_its_button_names() -> None:
    """The LED row offered 8 mm, which the footprint generator does not make: its button
    answered "Those measurements do not make a part"."""
    from perfboard_studio.ui.custompart import FAMILY_PRESETS
    from perfboard_studio.ui.main import CustomPartDialog

    dialog = CustomPartDialog()
    pressed = 0
    for index in range(dialog.family.count()):
        dialog.family.setCurrentIndex(index)
        for button in list(dialog._preset_buttons):
            button.click()
            pressed += 1
            assert dialog.identifier.text(), f"{dialog.family.currentText()}: {button.text()}"
    assert pressed == sum(len(presets) for presets in FAMILY_PRESETS.values())
    dialog.deleteLater()


def test_the_properties_panel_keeps_its_width_whatever_is_selected() -> None:
    """Selecting a part widened the panel by 55 px and the board slid sideways under the
    pointer: the row of actions asked for the menu's full words side by side, and so did
    the buttons that say a wire's net, by its name. Asked in Turkish, whose words are the
    longest, of nets called something long."""
    import dataclasses
    from pathlib import Path

    from PySide6.QtGui import QFontDatabase

    from perfboard_studio import persist
    from perfboard_studio.ui import i18n, view2d

    app = _app()
    if not QFontDatabase.families():
        pytest.skip("no fonts to measure the buttons with")
    example = Path(__file__).resolve().parent.parent / "examples" / "nano-relay.perf"
    before = i18n.language()
    i18n.set_language("tr")
    doc = persist.parse_document_or_throw(example.read_text(encoding="utf-8"))
    nets = tuple(dataclasses.replace(n, name=f"{n.name}_FROM_THE_OTHER_BOARD") for n in doc.nets)
    window = MainWindow(dataclasses.replace(doc, nets=nets))
    window._offer_to_save = lambda: True  # type: ignore[method-assign]
    try:
        window.resize(1600, 950)
        window.show()
        app.processEvents()
        app.processEvents()
        opened = window.dock_properties.width()
        for wanted in (view2d.ComponentItem, view2d.ConductorItem, None):
            window.scene.clearSelection()
            if wanted is None:
                window.act_select_all.trigger()
            else:
                next(i for i in window.scene.items() if type(i) is wanted).setSelected(True)
            app.processEvents()
            app.processEvents()
            assert window.inspector.shown is not window.inspector.step_card
            assert window.dock_properties.width() == opened, wanted
        window.scene.clearSelection()
        window._select_net(doc.nets[0].id)
        app.processEvents()
        app.processEvents()
        assert window.inspector.shown is window.inspector.net_editor
        assert window.inspector.net_editor.title.minimumSizeHint().width() < 240
    finally:
        i18n.set_language(before)
        window.close()


def test_a_long_part_name_is_said_on_two_lines() -> None:
    """The board's own parts read "Electrolytic capacitor, 5 m…" twice over: the size, the
    only thing that told them apart, was what the row cut off."""
    from perfboard_studio.footprints import standard_footprints
    from perfboard_studio.ui.librarypanel import PartNameDelegate, name_lines

    width = len
    assert name_lines("DIP-8", 20, width) == ("DIP-8", "")
    assert name_lines("Electrolytic capacitor, 5 mm dia, 2-hole pitch", 25, width) == (
        "Electrolytic capacitor", "5 mm dia, 2-hole pitch"
    )
    assert name_lines("Resistor (axial, 3-hole span)", 20, width) == (
        "Resistor", "(axial, 3-hole span)"
    )
    # Neither a comma nor a bracket to cut at, or a first part too long itself: at a word.
    assert name_lines("Adafruit temperature sensor", 20, width) == (
        "Adafruit temperature", "sensor"
    )
    assert name_lines("电解电容，直径 5 mm，1 孔间距", 16, width) == ("电解电容", "直径 5 mm，1 孔间距")
    assert name_lines("Supercalifragilistic", 5, width) == ("Supercalifragilistic", "")
    # Nothing of a name is lost: both lines say every word of it.
    for footprint in standard_footprints().values():
        first, second = name_lines(footprint.name, 24, width)
        assert (first + second).replace(" ", "").replace(",", "") == (
            footprint.name.replace(" ", "").replace(",", "")
        )
    window = _window()
    try:
        assert isinstance(window.library_tree.itemDelegateForColumn(0), PartNameDelegate)
        window.library_filter.setText("capacitor")
        assert not window.library_tree.grab().isNull()
    finally:
        window.close()


def test_a_key_is_called_what_is_printed_on_it() -> None:
    """Qt's Turkish called Ctrl+B "Kontrol+B" in every menu, and Esc "Vazgeç"."""
    from PySide6.QtCore import QCoreApplication, QLibraryInfo
    from PySide6.QtGui import QKeySequence

    from perfboard_studio.ui.keynames import QtWords

    app = _app()
    native = QKeySequence.SequenceFormat.NativeText
    keys = ("Ctrl+B", "Alt+Home", "Shift+Del", "Esc", "Ctrl+Shift+Z")
    before = [QKeySequence(key).toString(native) for key in keys]
    words = QtWords(app)
    where = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    assert words.load("qtbase_tr", where)
    assert app.installTranslator(words)
    try:
        assert [QKeySequence(key).toString(native) for key in keys] == before
        # The rest of what Qt says is still said in Turkish.
        assert QCoreApplication.translate("QPlatformTheme", "Cancel") == "İptal"
        assert QCoreApplication.translate("QShortcut", "Space") == "Boşluk"
        assert QCoreApplication.translate("QShortcut", "Return") == "Enter"
        # And what Qt has no Turkish for is said in English, not left blank.
        assert QCoreApplication.translate("Nowhere", "Pick Screen Color") == "Pick Screen Color"
    finally:
        app.removeTranslator(words)


def test_the_run_buttons_stand_over_each_other_where_the_panel_is_narrow() -> None:
    from PySide6.QtWidgets import QPushButton

    from perfboard_studio.ui.inspector import _ButtonPair

    app = _app()
    first, second = QPushButton("Auto-Place"), QPushButton("Redo Wiring")
    pair = _ButtonPair(first, second)
    asked = first.sizeHint().width() + second.sizeHint().width()
    pair.resize(asked + 40, 40)
    pair.show()
    app.processEvents()
    assert first.y() == second.y() and first.x() < second.x()
    pair.resize(asked - 20, 90)
    app.processEvents()
    assert first.x() == second.x() and first.y() < second.y()
    assert min(first.width(), second.width()) >= max(
        first.sizeHint().width(), second.sizeHint().width()
    )
    pair.close()


def test_the_small_board_is_not_drawn_over_what_the_step_is_about() -> None:
    """The first step rings the board's two corner holes, and the small picture of the whole
    board lay over one of them, in a picture that was of the whole board already."""
    from PySide6.QtCore import QPointF, QSize

    from perfboard_studio.ui.benchguide import minimap_corner, step_view

    stage, mini = QSize(1000, 700), QSize(120, 76)
    home = minimap_corner(stage, mini, ())
    assert (home.x(), home.y()) == (1000 - 120 - 12, 700 - 76 - 12)
    assert minimap_corner(stage, mini, (QPointF(500, 350),)) == home
    away = minimap_corner(stage, mini, (QPointF(950, 660),))
    assert (away.x(), away.y()) == (12, home.y())

    _app()
    board = Path(__file__).parents[1] / "examples" / "nano-relay.perf"
    window = MainWindow(parse_document_or_throw(board.read_text(encoding="utf-8")))
    window._offer_to_save = lambda: True  # type: ignore[method-assign]
    try:
        window.resize(1400, 900)
        window.show()
        window._raise_view(window.dock_guide)
        window._refresh_guide_panel()
        bench = window.bench
        seen = set()
        for index, item in enumerate(bench.items):
            if item.board is None:
                continue
            bench.show_item(index)
            size = bench.picture.size()
            view = step_view(item, item.board, "bottom" if item.solder_side else "top", size)
            assert bench.minimap.pixmap().isNull() == view.whole
            assert bench.minimap.isVisibleTo(bench) != view.whole
            seen.add(view.whole)
        assert seen == {True, False}
    finally:
        window.close()


def test_the_names_of_lit_nets_do_not_stand_on_one_another() -> None:
    """With every part selected every net is lit: BUTTON stood on RELAY_ON, COIL on K1."""
    from PySide6.QtGui import QTransform

    from perfboard_studio.ui.scenetext import label_plate_rect
    from perfboard_studio.ui.viewsch import label_sizes

    _app()
    board = Path(__file__).parents[1] / "examples" / "nano-relay.perf"
    window = MainWindow(parse_document_or_throw(board.read_text(encoding="utf-8")))
    window._offer_to_save = lambda: True  # type: ignore[method-assign]
    try:
        window.resize(1400, 900)
        window.show()
        window.show_schematic()
        sheet = window.schematic_view.item
        assert sheet is not None
        quiet = sheet.drawing.quiet_names
        sheet.highlight_nets = frozenset(net for net, _ in quiet)
        said = 0
        for scale in (1.5, 3.0, 6.0, 12.0):
            zoom = QTransform.fromScale(scale, scale)
            size = label_sizes(zoom)["net"]
            shown = [
                label_plate_rect(at, text, size, align, bold=False)
                for at, align, text in sheet.quiet_places(zoom)
            ]
            assert not any(a.intersects(b) for i, a in enumerate(shown) for b in shown[i + 1:])
            said = max(said, len(shown))
        assert said == len(quiet)
        # One net alone is somebody asking what it is called: always said.
        far = QTransform.fromScale(0.8, 0.8)
        for net, label in quiet:
            sheet.highlight_nets = frozenset({net})
            assert [text for _, _, text in sheet.quiet_places(far)] == [label.text]
    finally:
        window.close()


def test_the_boards_shadow_fades_out_without_steps() -> None:
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QImage, QPainter

    from perfboard_studio.ui.view2d import BoardSubstrateItem

    _app()
    item = BoardSubstrateItem(QRectF(0, 0, 30, 20), "#206020", "#103010")
    image = QImage(800, 600, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.white)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(20, 20)
    painter.translate(3, 3)
    item.paint(painter, None)
    painter.end()
    # Down from the middle of the board's lower edge, a pixel clear of its outline.
    greys = [image.pixelColor(360, y).red() for y in range(60 + 400 + 4, 600)]
    assert greys[0] < 215 and greys[-1] == 255
    steps = [b - a for a, b in pairwise(greys)]
    assert min(steps) >= 0 and max(steps) <= 10


def test_a_banners_picture_is_as_tall_as_its_card() -> None:
    from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget

    from perfboard_studio.ui.home import FramedPicture

    app = _app()
    card = QWidget()
    row = QHBoxLayout(card)
    row.setContentsMargins(0, 0, 0, 0)
    picture = FramedPicture("left")
    words = QLabel("words")
    words.setMinimumHeight(400)
    row.addWidget(picture, 1)
    row.addWidget(words, 1)
    card.resize(600, 420)
    card.show()
    app.processEvents()
    assert picture.height() == card.height()
    card.close()


def test_a_choice_too_long_for_its_combo_ends_in_an_ellipsis() -> None:
    from perfboard_studio.ui.inspector import _Combo, _narrow

    _app()
    combo = _Combo()
    _narrow(combo)
    combo.addItem("Along the grid, wherever there is room")
    height = combo.sizeHint().height()
    asked = combo.fontMetrics().horizontalAdvance(combo.currentText())
    combo.resize(asked + 120, height)
    assert combo.shown() == combo.currentText()
    combo.resize(asked // 2, height)
    assert combo.shown() != combo.currentText() and combo.shown().endswith("\N{HORIZONTAL ELLIPSIS}")
    assert not combo.grab().isNull()


def test_a_button_says_no_access_key_of_a_menu() -> None:
    """A Chinese label carries its key behind its words, and Qt takes out only the "&"."""
    from PySide6.QtGui import QAction

    from perfboard_studio.ui.inspector import _action_button

    _app()
    for text, said in (("删除(&D)", "删除"), ("&Delete", "Delete"), ("&Rotate 90°", "Rotate 90°")):
        action = QAction(text)
        button = _action_button(action)
        assert button.text() == said
        assert action.text() == text


def test_a_rebuild_reads_no_hole_it_has_destroyed_and_keeps_the_one_picked() -> None:
    """``clear()`` says the selection changed while it destroys the items, and the holes'
    were still in the dict: with a part picked on a stock board every rebuild raised."""
    from perfboard_studio import persist
    from perfboard_studio.footprints import footprint_lookup
    from perfboard_studio.ui.view2d import BoardScene

    _app()
    text = (Path(__file__).parents[1] / "examples" / "nano-relay.perf").read_text(encoding="utf-8")
    doc = persist.parse_document_or_throw(text)
    scene = BoardScene(doc, footprint_lookup())
    read: list[object] = []

    def picked() -> None:
        try:
            read.append((scene.selected_mount_ids(), scene.selected_connector_ids()))
        except RuntimeError as err:
            read.append(err)

    scene.selectionChanged.connect(picked)
    next(iter(scene.component_items.values())).setSelected(True)
    mount = next(iter(scene.mount_items))
    connector = next(iter(scene.connector_items))
    scene.mount_items[mount].setSelected(True)
    scene.connector_items[connector].setSelected(True)
    scene.set_document(doc)
    scene._build()
    assert not [r for r in read if isinstance(r, RuntimeError)]
    assert scene.selected_mount_ids() == (mount,)
    assert scene.selected_connector_ids() == (connector,)


def test_a_built_in_blocks_english_words_are_shown_only_in_english() -> None:
    from perfboard_studio.ui import i18n
    from perfboard_studio.ui.snippetsdialog import SnippetsDialog

    _app()
    before = i18n.language()
    try:
        for lang, shown in (("en", True), ("tr", False)):
            i18n.set_language(lang)
            dialog = SnippetsDialog(None, [])
            assert dialog.tags_label.isHidden() is not shown
            # Found by them in any language all the same.
            dialog.search.setText("oscillator")
            assert dialog.list_widget.count() == 1
    finally:
        i18n.set_language(before)
