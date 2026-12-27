"""Perfboard Studio desktop application: the real engine behind the prototype's window.

Promoted from ``prototypes/qt/main.py``. Everything the prototype only gestured at in
its status-bar comment -- "(engine would now re-run DRC and re-route the nets it
touches)" -- actually happens here: every mutation goes through a
``perfboard_studio.command.CommandBus`` (never a direct write to the document), and every
successful command re-runs ``run_drc``/``run_lvs`` and repaints from the bus's own
document.

    python -m perfboard_studio.ui.main                 launch the app (blank document)
    python -m perfboard_studio.ui.main path/to.perf     launch the app, opening a document
    python -m perfboard_studio.ui.main --lang tr        launch in Turkish (or PERFBOARD_STUDIO_LANG=tr)
    python -m perfboard_studio.ui.main --version        print the version and exit
    python -m perfboard_studio.ui.main --headless [path]
        render 2D/3D/PDF to files, run DRC and LVS, print counts and timings, and exit
        non-zero if the pipeline itself failed (bad file, a scale check that doesn't
        pass, a 3D render exception) -- NOT merely because DRC/LVS found violations,
        which is the normal, expected output of checking a real board.
        --page-size auto|A4|A3   the schematic's PDF and PNG on a drawing sheet
                                 (auto, the default, fits the page to the drawing)
        --title-block            and with a framed title block at its foot
    python -m perfboard_studio.ui.main --mcp [path]
        be the MCP server on stdio instead of the window -- what an MCP client is pointed
        at on an install with no Python of its own (docs/MCP.md)
"""

from __future__ import annotations

import contextlib
import dataclasses
import datetime
import gc
import hashlib
import io
import itertools
import math
import os
import re
import sys
import time
import weakref
from collections import Counter
from collections.abc import Callable, Sequence
from functools import partial
from html import escape
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any, Literal, cast

import shiboken6
from PySide6.QtCore import (
    QByteArray,
    QEasingCurve,
    QEvent,
    QEventLoop,
    QFileSystemWatcher,
    QLibraryInfo,
    QLocale,
    QMimeData,
    QObject,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    QSettings,
    QSize,
    QStandardPaths,
    Qt,
    QThread,
    QTimer,
    QTranslator,
    QUrl,
    QVariantAnimation,
)
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QColor,
    QCursor,
    QDesktopServices,
    QDrag,
    QIcon,
    QKeySequence,
    QPixmap,
    QResizeEvent,
    QShowEvent,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QBoxLayout,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDockWidget,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressDialog,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QStatusBar,
    QTabWidget,
    QToolBar,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QTreeWidgetItemIterator,
    QVBoxLayout,
    QWhatsThis,
    QWidget,
)

from perfboard_studio import persist
from perfboard_studio.autoroute import (
    ALL_ROUTING_STYLES,
    AutorouteOptions,
    AutoroutePlan,
    BestAutoroute,
    FaceNote,
    UnroutedLink,
    describe_best,
    describe_reroute,
    holes_to_avoid,
    plan_autoroute,
    plan_best_autoroute,
    plan_reroute,
)
from perfboard_studio.autoroute import (
    describe as describe_plan,
)
from perfboard_studio.boardbus import BoardBus
from perfboard_studio.boardfamily import (
    BoardDesign,
    BoardPreset,
    matching_preset,
    preset_edge_connectors,
    preset_mounting_holes,
)
from perfboard_studio.boardfit import (
    ROUTE_COST_TOLERANCE,
    BoardChoice,
    BoardVerdict,
    choose_board,
)
from perfboard_studio.breadboard import (
    has_breadboard_pattern,
    is_breadboard,
    size_of,
)
from perfboard_studio.breadroute import plan_joined_board, plan_joined_reroute
from perfboard_studio.catalog import (
    CatalogPart,
    catalog_part,
    free_reference,
    names_part,
    searched_value,
)
from perfboard_studio.command import CommandContext, CommandError, DispatchResult, HistoryEntry
from perfboard_studio.commands import (
    KEEP,
    AddBoardNotePayload,
    AddBoardPayload,
    AddCablePayload,
    AddConductorsPayload,
    AddLooseWirePayload,
    AddNetPayload,
    AddPartPayload,
    AddPartsPayload,
    AddSheetNotePayload,
    AddSheetPortPayload,
    AlignSheetPayload,
    ApplyBoardPresetPayload,
    ArrangeSheetPayload,
    BoardAlignMode,
    ConnectPinsPayload,
    CutSheetWiresPayload,
    DeleteBoardNotesPayload,
    DeleteComponentPayload,
    DeleteComponentsPayload,
    DeleteConductorsPayload,
    DeleteLooseWiresPayload,
    DeleteNetPayload,
    DeletePartPayload,
    DeletePartsPayload,
    DeleteSheetNotesPayload,
    DeleteSheetPortsPayload,
    DeleteSheetWiresPayload,
    DisconnectPinsPayload,
    DrawSheetWirePayload,
    ExtendLooseWirePayload,
    ImportNetlistPayload,
    LinkSheetPortPayload,
    LockComponentsPayload,
    MergeNetsPayload,
    MirrorComponentPayload,
    MoveComponentPayload,
    MoveSheetPortPayload,
    MoveSymbolsPayload,
    MoveToBoardPayload,
    OnBoardPayload,
    PartPlacement,
    PlacePartsPayload,
    RearrangePayload,
    ReconnectSheetWirePayload,
    RefreshPartsPayload,
    RenameDocumentPayload,
    RenumberPartsPayload,
    ReplaceConductorsPayload,
    ReshapeLooseWirePayload,
    ReshapeSheetWirePayload,
    RotateComponentPayload,
    SetComponentSidePayload,
    SetComponentSidesPayload,
    SheetAlignMode,
    UnplaceComponentPayload,
    UpdateComponentPayload,
    UpdateComponentsPayload,
    UpdateNetPayload,
    UpdatePartPayload,
    aligned_on_board,
    count_noun,
    create_document_id_generator,
    create_standard_registry,
    create_starter_document,
    design_on_a_new_board,
    layout_on_a_solderable_breadboard,
    left_off_board,
    mirrored_together,
    next_net_name,
    preset_payload,
    rename_net_payload,
    turned_together,
)
from perfboard_studio.connectivity import FootprintLookup
from perfboard_studio.drc import (
    BREADBOARD_CONDUCTOR_KINDS,
    DEFAULT_DRC_OPTIONS,
    DrcViolation,
    run_drc,
)
from perfboard_studio.erc import ErcFinding, run_erc
from perfboard_studio.firmware import detect_mcus
from perfboard_studio.footprints import (
    MODULE_SEAT_SOCKETED_MM,
    MODULE_SEAT_SOLDERED_MM,
    SMD_PACKAGES,
    SUPERSEDED_FOOTPRINTS,
    axial_footprint,
    box_film_capacitor_footprint,
    box_header_footprint,
    dip_footprint,
    disc_ceramic_footprint,
    flying_leads_footprint,
    footprint_lookup,
    generic_box_footprint,
    get_footprint,
    led_footprint,
    module_footprint,
    off_board_mount,
    pin_header_footprint,
    radial_electrolytic_footprint,
    screw_terminal_footprint,
    smd_adapter_footprint,
    standard_footprints,
    vertical_screw_terminal_footprint,
)
from perfboard_studio.geometry import (
    all_pin_holes,
    format_hole,
    hole_key,
    hole_span_mm,
    legend_label,
    path_length_mm,
    pin_hole,
    strip_cells,
)
from perfboard_studio.gerber_export import export_gerber_package
from perfboard_studio.guide import (
    Checkpoint,
    Guide,
    GuideOptions,
    GuideStep,
    PartStep,
    build_guide,
    conductor_word,
    document_at_step,
    is_bench_check,
    is_guide_gap,
    step_focus,
)
from perfboard_studio.guide import describe as describe_guide
from perfboard_studio.guide_export import bom_to_csv, cut_list_to_csv, guide_to_html, guide_to_json
from perfboard_studio.lvs import LvsResult, run_lvs, stale_conductor_ids
from perfboard_studio.model import (
    UNTITLED_NAME,
    VALID_ROTATIONS,
    Board,
    BoardId,
    BoardSide,
    BodyArchetype,
    Cable,
    CableEnd,
    ComponentInstance,
    Conductor,
    ConductorKind,
    DocumentMeta,
    EdgeConnector,
    Footprint,
    HoleCoord,
    LooseWire,
    MountingHole,
    Net,
    NetClass,
    NetId,
    NetNode,
    PartSymbol,
    PerfDocument,
    PinNames,
    PinRoles,
    Point2,
    PortLink,
    Rotation,
    SchematicPart,
    SheetNoteKind,
    SheetPort,
    SheetPortKind,
    SheetWire,
    SymbolPlacement,
    contacts_every_path_hole,
    has_component_side_copper,
)
from perfboard_studio.netlist_export import export_kicad_netlist, export_spice_netlist
from perfboard_studio.occupancy import build_occupancy, conductors_touching
from perfboard_studio.parsers.kicad import infer_net_class, parse_kicad_netlist
from perfboard_studio.parsers.kicad_parts import (  # noqa: F401 - guess_footprint_id re-exported
    NetlistPlan,
    PartRefresh,
    catalog_part_for,
    guess_footprint_id,
    import_notes,
    plan_import,
    plan_refresh,
)
from perfboard_studio.parsers.kicad_sch import parse_kicad_schematic
from perfboard_studio.phrasebook import GuideLanguage, phrasebook
from perfboard_studio.pinout import PinoutCard
from perfboard_studio.placer import (
    BoardSuggestion,
    DesignPlacement,
    PlacementAlternative,
    PlacementAlternatives,
    PlacementOptions,
    WiredAlternative,
    arrange,
    design_entries,
    merge_alternatives,
    place_design,
    placement_inputs,
    plan_placements,
    recommended_board,
    suggest_boards,
    wire_alternatives,
)
from perfboard_studio.placer import (
    describe as describe_placement,
)
from perfboard_studio.placer import (
    summarize_changes as summarize_placement,
)
from perfboard_studio.powerup import BusChoice, PowerChoice, bus_choices, power_choices
from perfboard_studio.project import DOCUMENT_SUFFIX, document_in, project_name
from perfboard_studio.ratsnest import NetRatsnest, ratsnest, summarize
from perfboard_studio.readycircuit import joined
from perfboard_studio.recovery import RecoveryRecord, is_worth_offering
from perfboard_studio.router import (
    CrossingPolicy,
    RouterOptions,
    RoutingStyle,
    WirePath,
    options_for_style,
)
from perfboard_studio.schematic import (
    GRID_MM,
    SchematicDrawing,
    Wire,
    build_schematic,
    drawing_after_move,
    loose_wires_after_move,
    plan_sheet_renumber,
    ports_after_move,
    snap_to_grid,
    wires_after_move,
    wires_as_drawn,
)
from perfboard_studio.schematic_export import PAPER, SheetPageSize, TitleBlock, drawing_to_svg
from perfboard_studio.signalpin import SignalChoice, signal_choices
from perfboard_studio.simparts import volts_in
from perfboard_studio.snippets import (
    CircuitSnippet,
    extract_snippet,
    plan_insert_snippet,
)
from perfboard_studio.stripboard import board_joins_holes, is_stripboard
from perfboard_studio.striproute import StripboardPlan
from perfboard_studio.striproute import describe_plan as describe_strip_plan
from perfboard_studio.system import (
    FIRST_BOARD,
    board_document,
    board_ids,
    board_title,
    cables_short_in_row,
    circuit_parts,
    every_component,
    pair_by_net,
    placed_components,
)
from perfboard_studio.updates import RELEASES_PAGE_URL, Release, highlights, is_check_due
from perfboard_studio.version import __version__
from perfboard_studio.version import describe as describe_version
from perfboard_studio.wiringstats import WiringStats, plan_straighten_wires, wiring_stats

from . import icons, loadproblem, motion, planner_pool, theme, updater, whatsnew
from .arrangements import (
    MAX_ARRANGEMENTS,
    PICTURE_SIZE,
    ArrangementStrip,
    Card,
    Offer,
    card_lines,
    wiring_line,
)
from .atomicfile import write_text_atomic
from .autosave import INTERVAL_MS as AUTOSAVE_INTERVAL_MS
from .autosave import Autosave, disk_state
from .benchguide import (
    AssemblyMode,
    BenchItem,
    BenchView,
    bench_items,
    bench_phases,
    pin_names,
    step_pictures,
    task_key,
)
from .boardcolors import SCHEMES as BOARD_SCHEMES
from .boardcolors import choose as choose_board_colour
from .boardcolors import chosen_key as chosen_board_colour
from .boardpreview import render_board, with_arrangement, with_board
from .boardstrip import SYSTEM_ENTRY, BoardStrip
from .bomsummary import BomSummaryDialog
from .brand import URL as BRAND_URL
from .brand import BrandLink, open_home_page
from .cabledialog import CableDialog
from .canvastools import FloatingBar, TwoWaySwitch
from .clipboard import block_from_json, block_to_json, paste_payload, paste_position
from .custompart import FAMILY_PRESETS, CustomPartPreview, footprint_body_box, footprint_hole_span
from .drawcheck import DrawCheck, DrawProblem
from .drcpanel import DrcPanelMixin
from .emptystate import EmptyOverlay, EmptyState
from .engine_text import net_class_word, say, say_finding
from .export_image import export_png
from .export_pdf import export_pdf
from .export_schematic import SchematicRenderError, svg_to_pdf, svg_to_png
from .export_step import export_step
from .header import HeaderBar, QuickAction
from .historydialog import HistoryDialog
from .home import WALKTHROUGH, Home, HomeExample, LastBoard, UpdateStatus
from .i18n import bare, counted, hole_grid, set_language, t
from .i18n import language as current_language
from .inspector import (
    NET_CLASSES,
    NET_FACES,
    Inspector,
    InspectorActions,
    InspectorHooks,
    StepNote,
    WiringPrefs,
)
from .keynames import QtWords
from .kicadimportdialog import KicadImportDialog
from .librarypanel import (
    PINS_ALIGNMENT,
    LibraryPanelMixin,
    _load_str_list,
    _save_str_list,
    catalog_leaf,
    count_group,
    populate_part_tree,
)
from .numberbox import NumberBox
from .palette import ALSO as PALETTE_ALSO
from .palette import KIND as PALETTE_KIND
from .palette import PATH_SEP as PALETTE_PATH_SEP
from .palette import RECENT_LIMIT as PALETTE_RECENT_LIMIT
from .palette import SHORTCUT as PALETTE_SHORTCUT
from .palette import CommandPalette, Entry
from .partlist import PartListPanel, natural_key
from .partnames import footprint_label
from .pinoutview import (
    PinoutDialog,
    card_of_part_row,
    offer_pinout_on,
    pinout_card_of,
    save_folder,
)
from .plannercard import PlannerCard
from .problems import BAR_HEIGHT as PROBLEMS_BAR_HEIGHT
from .problems import ProblemsBar, advice, findings_tip
from .project import write_project
from .properties import PANEL_WIDTH as PROPERTIES_WIDTH
from .properties import PropertiesPanel
from .raildialog import RailDialog, rail_refusal
from .selection import NOTHING, Selection, SelectionKind
from .settings import SHORTCUT as SETTINGS_SHORTCUT
from .settings import Button as SettingButton
from .settings import Category as SettingsCategory
from .settings import Choice as SettingChoice
from .settings import Row as SettingRow
from .settings import SettingsDialog
from .settings import Swatches as SettingSwatches
from .settings import Toggle as SettingToggle
from .settings import plain as plain_text
from .settings import section as menu_section
from .sheet_clipboard import sheet_block_from_json, sheet_block_to_json
from .snippetsdialog import (
    SaveSnippetDialog,
    SnippetsDialog,
    load_user_snippets,
    store_user_snippets,
)
from .spreadsheet import write_csv
from .systemview import SystemView
from .toast import ToastCard, ToastHost, ToastKind
from .tour import Spotlight, Tour
from .tour import Stop as TourStop
from .view2d import (
    FOOTPRINT_MIME,
    BoardScene,
    BoardView,
    copper_shape,
    gone_copper,
    hole_to_screen,
    next_reference,
    picture_beside_the_pointer,
    print_scene,
)
from .viewport3d import Viewport3DMixin
from .viewsch import WIRE_DELETE, SchematicView, SheetTool
from .wiringreview import WiringNote, vias_said, wiring_notes, wiring_summary
from .workflow import (
    STEP_ORDER,
    StepKey,
    WorkflowBar,
    WorkflowFacts,
    build_action,
    next_step,
    refs_said,
    resume_hint,
    step_hint,
    step_title,
    workflow_steps,
)

if TYPE_CHECKING:
    # Only for annotations. Every method that draws in 3D imports it where it does,
    # because importing it is importing VTK and numpy -- most of what the window
    # spent importing before it could show anything, for a panel that starts shut
    # (tests/test_startup.py).
    from . import view3d
    from .simpanel import SimulationWindow

def _ensure_suffix(path: Path, suffix: str, accepted: tuple[str, ...] = ()) -> Path:
    """Append ``suffix`` unless ``path`` already ends with it or an ``accepted`` alias.

    Unlike ``Path.with_suffix``, dots in the name itself (``amp_v1.2``) are kept rather
    than replaced with the extension (``amp_v1.png``).
    """
    valid = {suffix.lower(), *(s.lower() for s in accepted)}
    if path.suffix.lower() in valid:
        return path
    return path.with_name(path.name + suffix)


def _base_without_suffix(path: Path, accepted: tuple[str, ...]) -> str:
    """``path.name`` with its extension removed only if it is one of ``accepted``."""
    if path.suffix.lower() in {s.lower() for s in accepted}:
        return path.stem
    return path.name


#: How close a click has to land to a drawn wire to be about that wire, in millimetres of
#: sheet. The panel's own ``PICK_MM``, which is what the click that opened the menu was
#: measured against -- two different distances would mean a menu offering to rub out a wire
#: the click did not select.
SHEET_PICK_MM = 1.6


#: DRC rules whose findings are the wiring not being done yet rather than anything wrong:
#: a pin of a net with nothing touching it. Kept out of the step bar's Verify count and the
#: status bar's while connections are left to route.
UNWIRED_RULES = frozenset({"pin-not-connected"})


def _sentence(text: str) -> str:
    """A status sentence starts with a capital, whatever the translation starts with: the
    Turkish ones open on the conductor's name ("lehim yolu F1 → F3 çizildi"), and i's
    capital is İ."""
    first = text[:1]
    if not first.islower():
        return text
    return ("İ" if first == "i" else first.upper()) + text[1:]


def _rules_at_the_bench(violations: Sequence[DrcViolation]) -> frozenset[str]:
    """The rules whose every finding the build guide makes a check at the bench of
    (``guide.is_bench_check``): the drawer's group for them is the bench's, not a fault's."""
    rules: dict[str, bool] = {}
    for v in violations:
        rules[v.rule] = rules.get(v.rule, True) and is_bench_check(v)
    return frozenset(rule for rule, all_bench in rules.items() if all_bench)


def work_left(*, wiring: bool, stripboard: bool) -> frozenset[str]:
    """The findings -- DRC rule ids and LVS kinds in one set -- that are the work left to do
    rather than anything wrong, read by the status bar's counts and the findings panel's
    colours alike so the two cannot say different things about one finding. They did: the
    panel said "28 violation(s)" in amber under a bar reading "DRC 0 err / 0 warn", and an
    open was red in the panel and grey on the bar.

    A part still in the design and a net nothing is wired to are always the steps ahead.
    While there are connections left to route (``wiring``) so are a pin nothing touches yet
    and an open -- an unrouted net some of whose pins are already joined (``lvs.py``) -- and
    on stripboard a short, which is the strips not cut yet.
    """
    left = {"unplaced-component", "unrouted-net"}
    if wiring:
        left |= UNWIRED_RULES | {"open"}
        if stripboard:
            left.add("short")
    return frozenset(left)


def _user_documents() -> Path:
    """The user's documents folder, or their home folder on a system that names none."""
    documents = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
    if documents and Path(documents).is_dir():
        return Path(documents)
    return Path.home()


def _on_face(side: BoardSide) -> str:
    return t("on the component side") if side == "top" else t("on the solder side")


def _parts_said(refs: Sequence[str]) -> str:
    """The parts whose bodies sit over a net's pins, by reference: "the body of J2", "the
    bodies of C1 and J1" -- Turkish puts body or bodies on the word after the list."""
    joined = refs[0] if len(refs) == 1 else f"{', '.join(refs[:-1])} {t('and')} {refs[-1]}"
    template = t("the bodies of {refs}") if len(refs) > 1 else t("the body of {refs}")
    return template.format(refs=joined)


def reached_beside_said(pins: Sequence[str]) -> str:
    """How a net that kept its face reaches the pins, by name ("J2.6"), that a body sits on:
    the wire ends in the free hole beside each and a lead offcut underneath joins the two,
    said with the reason and in the guide's word for the offcut. The same sentence as the
    engine's note (``autoroute.reached_beside_message``), so one translation serves both.
    Not "via": the via count and its mark are a solder run changing face at a pad. Named,
    because beside a note that a pin of the same part sent the net to the other face, "its
    pins under J2" left the reader to guess which was which."""
    joined = pins[0] if len(pins) == 1 else f"{', '.join(pins[:-1])} {t('and')} {pins[-1]}"
    if len(pins) == 1:
        template = t(
            "{pins} is under the body, so its wire ends in the free hole beside it, "
            "and a short lead offcut underneath joins that hole to the pin."
        )
    elif len({pin.rpartition(".")[0] or pin for pin in pins}) > 1:
        template = t(
            "{pins} are under the bodies, so each wire ends in the free hole beside it, "
            "and a short lead offcut underneath joins that hole to its pin."
        )
    else:
        template = t(
            "{pins} are under the body, so each wire ends in the free hole beside it, "
            "and a short lead offcut underneath joins that hole to its pin."
        )
    return template.format(pins=joined)


def face_note_said(
    note: FaceNote, beside_pins: Sequence[str] = (), *, named: bool = False
) -> str:
    """What Auto-wire did with a net's preferred face, from the note's facts rather than
    its English (``autoroute.face_notes``): under the net's Face row, where the net goes
    without saying, and ``named`` in the Problems drawer's Faces group. ``beside_pins`` names
    the pins reached beside a body (``MainWindow._beside_pins``); without them the parts
    stand in."""
    face = _on_face(note.preferred)
    other = _on_face("bottom" if note.preferred == "top" else "top")
    off, total = note.off_face, note.total
    parts = _parts_said(note.covered_by) if note.covered_by else ""
    if note.reason == "kept":
        said = (
            t("Wired {face} on {kept} of its {total} connections.").format(
                face=face, kept=total - off, total=total
            )
            if off
            else t("Wired {face}, as set.").format(face=face)
        )
    elif note.reason == "no-pads":
        said = t("This board has no pads {face}, so all of it is wired {other}.").format(
            face=face, other=other
        )
    elif note.reason == "mixed":
        said = (
            t(
                "All {total} of its connections are wired {other}: {covered} because a pin "
                "is under {parts} there, {open} because no clear way was found there."
            )
            if off == total
            else t(
                "{off} of its {total} connections are wired {other}: {covered} because a pin "
                "is under {parts} there, {open} because no clear way was found there."
            )
        ).format(
            off=off, total=total, other=other, covered=note.off_covered,
            open=off - note.off_covered, parts=parts,
        )
    elif note.reason == "covered":
        said = (
            t("All of it is wired {other}: its pins {face} are under {parts}.")
            if off == total
            else t(
                "{off} of its {total} connections are wired {other}: their pins {face} are "
                "under {parts}."
            )
        ).format(off=off, total=total, other=other, face=face, parts=parts)
    else:
        said = (
            t("All of it is wired {other}: no clear way was found {face}.")
            if off == total
            else t(
                "{off} of its {total} connections are wired {other}: no clear way was found "
                "for them {face}."
            )
        ).format(off=off, total=total, other=other, face=face)
    if note.beside:
        said += " " + reached_beside_said(beside_pins or note.beside_pins or note.beside)
    if named:
        prefers = (
            t("{net} prefers the component side.")
            if note.preferred == "top"
            else t("{net} prefers the solder side.")
        )
        said = f"{prefers.format(net=note.net_name)} {said}"
    return said


def _port_icon(kind: str) -> QIcon:
    """The port tool's icon for a kind of port: its glyph, or a name's flag."""
    return icons.icon({"ground": "ground", "supply": "supply"}.get(kind, "label"))


def did(description: str) -> str:
    """What a command did, for the status bar: its undo label, said as done.

    The label is an order -- "Use a 2 x 8 cm board", "Şemaya R1 10k ekle" -- which is right
    in the Edit menu, where Undo offers to take it back, and wrong under the board after it
    has happened: in Turkish especially, "2 x 8 cm kart kullan" on the bar read as the
    application telling somebody which board to use.
    """
    return t("Done: {what}").format(what=say(description))


def undone(description: str) -> str:
    """What Undo took back, for the status bar: the command's undo label, said as undone
    -- the same words ``did`` said when it was done, so the two read as a pair."""
    return t("Undone: {what}").format(what=say(description))


def redone(description: str) -> str:
    """What Redo put back, for the status bar. See ``undone``."""
    return t("Redone: {what}").format(what=say(description))


def use_one_number_format() -> None:
    """Every number in the window written one way: the engine's, with a decimal point.

    A spin box writes a number in the locale's format and everything else in the window is
    text the engine wrote -- DRC, the build guide, a hole's distance -- which the goldens
    hold byte for byte. On a Turkish Windows the two met in one dialog as "2,28 mm" in the
    box and "0.64 mm" in the sentence under it, even with the window in English. The
    engine's text cannot change, so the boxes follow it, in both languages -- and still
    take the comma a Turkish hand types, each box for itself (``ui/numberbox.py``).
    """
    QLocale.setDefault(QLocale.c())


def refused(result: DispatchResult) -> str:
    """Why a command was refused, in the window's language.

    The engine's sentence through ``say``, and without its code. "[two-nets] U1.8 is on N1
    and U1.1 is on N6..." was what the window showed, in English in a Turkish window: the
    code is the engine's handle for the refusal -- an agent branches on it -- and nobody
    reading the status bar has a use for it.
    """
    return say(result.message)


def _distance_to_segment(point: Point2, start: Point2, end: Point2) -> float:
    dx, dy = end.x - start.x, end.y - start.y
    length = dx * dx + dy * dy
    if length <= 1e-12:
        return math.hypot(point.x - start.x, point.y - start.y)
    t = ((point.x - start.x) * dx + (point.y - start.y) * dy) / length
    t = max(0.0, min(1.0, t))
    return math.hypot(point.x - (start.x + t * dx), point.y - (start.y + t * dy))


def _same_copper(removed: Sequence[Any], planned: Sequence[Any]) -> bool:
    """Whether a re-route would lay back exactly the copper it rips up: the same kinds on
    the same holes, on the same faces, whichever end each run was drawn from."""
    return sorted(map(copper_shape, removed)) == sorted(map(copper_shape, planned))


def _copper_change(removed: Sequence[Any], planned: Sequence[Any]) -> tuple[int, int, int]:
    """(kept, taken up, laid): of the copper a re-route rips up, how much it lays back
    exactly where it was, how much goes, and how much new copper takes its place.

    "15 old conductors removed, 15 conductors now" was the whole of what Redo Wiring said
    about a plan that moved ONE wire's corner, and left every other piece where it was.
    """
    left = Counter(map(copper_shape, removed))
    new = Counter(map(copper_shape, planned))
    kept = sum((left & new).values())
    return kept, len(removed) - kept, len(planned) - kept


def _turned(rotation: Rotation, quarter_turns: int) -> Rotation:
    """A rotation a quarter of a turn on, wrapping. The one place the sheet does this."""
    return VALID_ROTATIONS[(VALID_ROTATIONS.index(rotation) + quarter_turns) % 4]


#: What the Preferred Connection menu can be set to: one of the router's styles, or "best"
#: to route with every style and keep whichever produces the board that is least work to
#: build. "best" is a UI concept and stays here -- the engine is given a concrete style.
type StylePreference = RoutingStyle | Literal["best"]


#: Where everything remembered between runs is kept: the recent-file list, the window
#: layout, and the view preferences. A function rather than a constant so a test can point
#: it at a temporary file instead of the real user store -- a test suite has no business
#: writing into somebody's registry, and one that did would also make these tests depend on
#: whatever ran before them, including on the developer having opened a board that morning.
def app_settings() -> QSettings:
    return QSettings("Perfboard Studio", "Perfboard Studio")


RECENT_FILES_KEY = "recentFiles"
#: The commands last run from the palette, newest first, by their menu path and name.
PALETTE_RECENT_KEY = "palette/recentCommands"

#: What the palette offers first, under the step the step bar points at: the commands
#: that step is done with, by the window's attribute names.
PALETTE_SUGGESTIONS: dict[str, tuple[str, ...]] = {
    "circuit": ("act_sch_add", "act_connect", "act_new_net", "act_sch_auto", "act_simulate"),
    "board": ("act_design_board", "act_features"),
    "place": ("act_autoplace", "act_reroll"),
    "route": ("act_autoroute", "act_ratsnest"),
    "check": ("act_drc_panel", "act_simulate"),
    "build": ("act_show_guide", "act_guide", "act_pdf", "act_export_step", "act_export_firmware"),
}

#: Where the last project was made or opened, so the next dialog starts in the same place
#: rather than in whatever directory the process happens to have been launched from.
PROJECT_HOME_KEY = "projectHome"

#: Whether the welcome dialog is offered on a start that opened nothing.
SHOW_WELCOME_KEY = "showWelcome"

#: Whether autosave writes the DOCUMENT as well as the crash-recovery record.
#:
#: On by default, which is a decision rather than a default. Writing over somebody's file
#: without being told to is the one thing this application does that it cannot take back,
#: and it is hedged accordingly (see ``_autosave_to_the_file``): never on an unsaved board,
#: never without keeping the last deliberate save as a ``.bak``, and never at all if that
#: backup could not be written. What tipped it is that a board is worked on for hours at a
#: bench with the window untouched, and "I forgot to press Ctrl+S" is a sentence this tool
#: should not be able to produce.
AUTOSAVE_TO_FILE_KEY = "autosaveToFile"

#: Appended to the document's own file name, so a board saved as ``preamp.perf`` keeps its
#: last deliberate save in ``preamp.perf.bak``. Appended rather than substituted, so the
#: backup is never mistaken for a board -- by a file dialog, by a project directory, or by
#: the person looking at the folder.
BACKUP_SUFFIX = ".bak"

#: How long after the window appears the recovery question is asked. Long enough for the
#: board to be drawn -- a modal over a blank window looks like a startup error -- and far
#: shorter than the update check, because this one is about work that already exists.
RECOVERY_OFFER_DELAY_MS = 400



#: Which build-guide steps somebody has ticked off, per board file (``MainWindow._done_steps``).
#:
#: IN THE SETTINGS AND NOT IN THE DOCUMENT, for the reason the board colour is: ticking a step
#: off at the bench is not an edit to the circuit. In the file it would mark the board
#: modified, join the undo stack and be written over the board by autosave -- three things
#: that are each wrong for a pencil mark. The cost is that the marks stay on this computer.
PROGRESS_GROUP = "buildProgress"


def progress_key(path: Path) -> str:
    """The settings key a board's progress is kept under: its full path, hashed. A path is
    full of the separators QSettings reads as groups, and Windows spells one path several
    ways, so it is normalised first."""
    normal = os.path.normcase(str(path.resolve()))
    return f"{PROGRESS_GROUP}/{hashlib.sha256(normal.encode('utf-8')).hexdigest()}"


#: The board in front when a file was last left, per file, by the same hashed path as the
#: guide's ticks: which board somebody was working on is the window's to remember, not an
#: edit to the document.
BOARD_IN_FRONT_GROUP = "boardInFront"


def board_in_front_key(path: Path) -> str:
    return f"{BOARD_IN_FRONT_GROUP}/{progress_key(path).split('/', 1)[1]}"


#: The documents whose sheet has been offered Arrange (``_consider_arrange_hint``), by
#: their creation stamp: offered once per document, ever, and never as a box.
ARRANGE_OFFERED_KEY = "sheet/arrangeOffered"
#: How many it remembers; the oldest is forgotten first.
ARRANGE_OFFERED_KEPT = 200
#: A hand-wired sheet is offered Arrange once it has this many drawn wires...
ARRANGE_HINT_WIRES = 3
#: ...and arranged, its wiring would be at most this share of the length drawn now.
ARRANGE_HINT_SHARE = 0.6


def sheet_arrange_gain(drawn: SchematicDrawing, arranged: SchematicDrawing) -> tuple[float, float]:
    """The wire on the sheet as drawn and as Arrange would draw it, in sheet millimetres."""

    def length(drawing: SchematicDrawing) -> float:
        return sum(
            abs(b.x - a.x) + abs(b.y - a.y)
            for wire in drawing.wires
            for a, b in itertools.pairwise(wire.path)
        )

    return length(drawn), length(arranged)


def _stored_strings(settings: QSettings, key: str) -> set[str]:
    """A list of strings from the store. The INI backend hands a one-item list back as the
    item itself, and an empty one as nothing at all."""
    stored = settings.value(key, [])
    if isinstance(stored, str):
        return {stored} if stored else set()
    if isinstance(stored, (list, tuple)):
        return {str(item) for item in stored}
    return set()


def _stored_list(settings: QSettings, key: str) -> list[str]:
    """``_stored_strings`` in the order they were stored, oldest first."""
    stored = settings.value(key, [])
    if isinstance(stored, str):
        return [stored] if stored else []
    if isinstance(stored, (list, tuple)):
        return [str(item) for item in stored]
    return []


#: Whether the board's holes and connectors are open in Properties.
FEATURES_OPEN_KEY = "properties/boardFeaturesOpen"


def _stored_bool(settings: QSettings, key: str, default: bool) -> bool:
    """A tick from the store, whichever way the platform round-tripped it.

    QSettings is not one format. On Windows it is the registry, which keeps a bool a
    bool; the INI backend the tests use writes the string ``"true"``, which is truthy
    either way it is spelled -- so a plain ``bool(value)`` would restore every toggle to
    ON and the bug would be invisible on the developer's own machine.
    """
    stored = settings.value(key, default)
    if isinstance(stored, str):
        return stored.strip().lower() in ("true", "1", "yes")
    return bool(stored)


#: The session: where the window was and what it was showing. Grouped under one prefix so
#: the whole lot can be cleared by hand without touching the recent-file list.
#:
#: What is NOT here is as deliberate as what is. The board SIDE is not remembered -- being
#: dropped onto the solder side of a board you have just opened, mirrored, with no memory
#: of asking for it, is disorienting in a way a dock width is not. Nor is the document:
#: this application opens what it is given.
GEOMETRY_KEY = "session/geometry"
WINDOW_STATE_KEY = "session/windowState"
#: Which arrangement of docks the stored state describes, handed to ``saveState`` and
#: ``restoreState``.
#:
#: BUMPED WHEN A DOCK IS ADDED OR REMOVED, and it is the only way to be honest about what
#: a saved layout can say. ``restoreState`` puts back the docks it knows and leaves the
#: ones it has never heard of wherever the constructor put them -- so a layout saved before
#: the board was a panel had the board and the schematic landing at whatever coordinates
#: were left over, off the side of the window in the case that found this. Refusing the old
#: state outright costs one person one rearranged window, once; honouring it costs them a
#: window with two views missing from it.
#:
#: And bumped when the opening layout moves a view into another place, which is what 6 is:
#: board, sheet and 3D side by side, where a saved layout would have gone on opening the 3D
#: view as a strip beside a board stacked on the sheet for everybody who had ever closed
#: the window.
#:
#: 7 is the Part List (#9): a dock no earlier layout has heard of, which ``restoreState``
#: would leave wherever the constructor happened to put it.
#:
#: 8 is the header (``ui/header.py``): the menu bar, the document's toolbar and the step
#: bar became one row, and a layout saved with two rows of toolbars would put back a
#: toolbar that no longer exists above it.
#:
#: 9 is the views as tabs over the canvas, and the tool row gone onto it: every saved
#: layout has the views side by side and two toolbars nobody builds any more.
#:
#: 10 is the Properties panel, a dock no earlier layout has heard of.
WINDOW_STATE_VERSION = 10
BOARD_COLOUR_KEY = "session/boardColour"
RATSNEST_KEY = "session/showRatsnest"
RULERS_KEY = "session/showRulers"
#: Not the old ``session/hatchFarSide``: that switched hatching off to see the far side
#: plainly, and read as this it would hide the far side from exactly those people.
FAR_SIDE_KEY = "session/showFarSide"
NET_NAMES_KEY = "session/showNetNames"
OFF_BOARD_KEY = "session/showOffBoard"
VALUES_KEY = "session/showValues"
PIN_NAMES_KEY = "session/showPinNames"
BOARD_LABELS_KEY = "session/showBoardLabels"
#: Whether the canvas wheel pans rather than zooms (View > Mouse Wheel).
WHEEL_SCROLLS_KEY = "session/wheelScrolls"
ROUTING_STYLE_KEY = "session/routingStyle"
GRID_WIRES_KEY = "session/gridWires"
WIRE_PATH_KEY = "session/wirePath"
#: Wire on Both Faces: a view setting like the grid one, never written to the document.
BOTH_FACES_KEY = "session/wireBothFaces"
CROSSINGS_KEY = "session/crossings"
EXPORT_DIR_KEY = "session/exportDirectory"
LANGUAGE_KEY = "session/language"
#: Whether this person has ever placed a part. The blank-board guidance is for the first
#: launch, and repeating it forever is the application explaining its own front door to
#: somebody who has walked through it a hundred times.
HAS_PLACED_KEY = "session/hasPlacedAPart"

#: How long after the window appears the daily update check runs. Long enough that the
#: board is drawn and the first paint is over; short enough that somebody who opened the
#: application to see whether there is an update does not conclude it has no such thing.
UPDATE_CHECK_DELAY_MS = 1500

ROLE_HOLES = int(Qt.ItemDataRole.UserRole) + 1
ROLE_COMPONENT_IDS = int(Qt.ItemDataRole.UserRole) + 2
ROLE_NET_ID = int(Qt.ItemDataRole.UserRole) + 3
ROLE_FOOTPRINT_ID = int(Qt.ItemDataRole.UserRole) + 4
ROLE_STEP_INDEX = int(Qt.ItemDataRole.UserRole) + 5
#: What a guide step is ABOUT (``guide.step_focus``): the id its progress is kept under,
#: which survives the renumbering every edit brings.
ROLE_STEP_FOCUS = int(Qt.ItemDataRole.UserRole) + 8
#: A guide phase's title without its count, which ``_show_guide_progress`` adds.
ROLE_PHASE_TITLE = int(Qt.ItemDataRole.UserRole) + 9
ROLE_FINDING_KEY = int(Qt.ItemDataRole.UserRole) + 6
#: On a Parts row that is a real part from the catalog rather than a bare package.
ROLE_CATALOG_ID = int(Qt.ItemDataRole.UserRole) + 7
#: (component ref, pin number) on a pin row under a net. The row also carries
#: ROLE_NET_ID, so selecting a pin highlights its net exactly as selecting the net does.
ROLE_PIN = int(Qt.ItemDataRole.UserRole) + 5
#: The references an ERC finding is about. By reference rather than component id, because
#: a circuit finding is as often about a part in the design, which has no place to select.
ROLE_REFS = int(Qt.ItemDataRole.UserRole) + 10
#: The copper a finding is about, selected on the board when it is clicked: the way from
#: "something is wrong with the wiring" to the wire.
ROLE_CONDUCTOR_IDS = int(Qt.ItemDataRole.UserRole) + 11
#: What to do about a finding (``problems.advice``), on its row and on its rule's.
ROLE_ADVICE = int(Qt.ItemDataRole.UserRole) + 12


def _now_iso() -> str:
    now = datetime.datetime.now(datetime.UTC)
    return now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{now.microsecond // 1000:03d}Z"


_I_FOLD = str.maketrans({"İ": "i", "I": "i", "ı": "i", "\u0307": None})


def _folded(text: str) -> str:
    """``text`` as every filter in the window compares it.

    ``str.lower`` is not enough in a Turkish window: "İzoleli".lower() keeps a combining dot
    and "Isı".lower() is "isı", so typing "iletken" or "ısı" found neither. Every i is folded
    to one letter on both sides, which finds both whichever language either was typed in.
    """
    return text.translate(_I_FOLD).lower()


def named_at(text: str, label: str) -> int | None:
    """Where what was typed NAMES this row -- a word of its label, or the start of one --
    as the position in the label, or None.

    Not anywhere in it: "LED" is inside "SSD1306 OLED", and Enter on "LED" took the display.
    The start of a word is enough for a part number -- "ATtiny" names the ATtiny85 -- and
    both sides are folded as every filter in the window folds them (``_folded``).
    """
    needle = _folded(text.strip())
    if not needle:
        return None
    found = re.search(rf"(?<!\w){re.escape(needle)}", _folded(label))
    return found.start() if found is not None else None


def typed_names(text: str, label: str) -> bool:
    """Whether what was typed names this row at all (``named_at``)."""
    return named_at(text, label) is not None


def named_choice(text: str, rows: Sequence[tuple[str, CatalogPart | None]]) -> int:
    """Which of the rows a filter matched Enter takes: their labels, and the catalog part a
    row is, if it is one. Never more than ``len(rows) - 1``; ``rows`` is never empty.

    1. The row the text names EARLIEST in its label: "header" names "Pin header, 1x2" four
       letters in and "Power in, 2-pin header" sixteen, and the pin header is what somebody
       typing it wants. A name that starts with it is the earliest there is.
    2. Else the first catalog part the text names by what it is CALLED -- its id, kind or
       aliases (``catalog.names_part``): "anahtar" names the tact switch though no label
       has the word. Last, because an alias is matched inside words, and "led" is in "oled".
    3. Else the first row the filter matched.
    """
    named = [
        (at, index)
        for index, (label, _part) in enumerate(rows)
        if (at := named_at(text, label)) is not None
    ]
    if named:
        return min(named)[1]
    for index, (_label, part) in enumerate(rows):
        if part is not None and names_part(part, text, fold=_folded):
            return index
    return 0


def _natural_key(text: str) -> tuple[str | float, ...]:
    """``text`` sorted as a person reads it: the numbers in it as numbers.

    By plain string order "LED, 10 mm" came before "LED, 3 mm" and "Pin header, 1x10" before
    "1x2" -- and since Enter takes the first match, filtering "LED" gave a 10 mm LED. The
    pieces alternate text and number from the start, so two keys always compare like with
    like.
    """
    return tuple(
        float(piece) if index % 2 else piece
        for index, piece in enumerate(re.split(r"(\d+(?:\.\d+)?)", text))
    )


def _rotation_after(current: Rotation, delta: int) -> Rotation:
    """The next legal rotation, wrapping. ``model.VALID_ROTATIONS`` is 0/90/180/270 and the
    command refuses anything else, so the wrap happens here rather than being discovered as
    a rejected command."""
    turned = (int(current) + delta) % 360
    return cast(Rotation, turned)


def examples_dir() -> Path | None:
    """Where the examples that ship with this copy of the application are, if anywhere.

    A packaged build carries them beside itself (``perfboard-studio.spec`` puts them in
    ``examples``), an install from a wheel has them inside the package (``setup.py``) and a
    checkout has them at the repository's root. A copy with none of these has nothing to
    offer rather than an empty list.
    """
    candidates = []
    bundle = getattr(sys, "_MEIPASS", None)
    if isinstance(bundle, str):
        candidates.append(Path(bundle) / "examples")
    candidates.append(Path(__file__).resolve().parents[1] / "examples")
    candidates.append(Path(__file__).resolve().parents[3] / "examples")
    for folder in candidates:
        if folder.is_dir() and any(folder.glob("*.perf")):
            return folder
    return None


def read_document_text(path: Path) -> tuple[str | None, str | None]:
    """Read a ``.perf`` file, returning ``(text, None)`` or ``(None, message)``.

    Shared by the command line and the Open dialog so a bad path reads the same either way,
    and neither can reach the user as a traceback -- which says where Python gave up rather
    than what they should fix. The directory case is called out separately because the OS
    reports it as "permission denied", which sends someone looking for a permissions problem
    they do not have.
    """
    if path.is_dir():
        return None, t("{path} is a directory, not a .perf document.").format(path=path)
    try:
        return path.read_text(encoding="utf-8"), None
    except FileNotFoundError:
        # Said here, like the next: the system's own words are English in every window.
        return None, t(
            "There is no file {path}. It may have been moved, renamed or deleted."
        ).format(path=path)
    except PermissionError:
        return None, t(
            "Cannot open {path}: another program has it open, or you are not allowed to read it."
        ).format(path=path)
    except OSError as err:
        return None, t("Cannot open {path}: {reason}.").format(
            path=path, reason=loadproblem.reason(err)
        )
    except UnicodeDecodeError:
        return None, t("Cannot open {path}: it is not a text file.").format(path=path)


def _not_written(what: str, err: Exception) -> str:
    """Why an export of several files stopped: the file it stopped at, which is the one to
    close, or ``what`` where the error names none."""
    reason = loadproblem.reason(err)
    at = getattr(err, "filename", None)
    if at:
        return t("Could not write {path}: {reason}").format(path=at, reason=reason)
    return what.format(reason=reason, err=reason)


def _nobody_reads_the_console() -> bool:
    """Whether what is printed is lost: the installed application, double-clicked or handed a
    file by the desktop. On Windows that program has no stderr at all, and the one that has
    is ``perfboard-studio-cli``; elsewhere one program is both, and a terminal tells them
    apart. Run from Python it always prints and nothing more: a script must not be left
    waiting on a box.

    No stderr does not read as None here: ``launcher.py`` has put a ``StringIO`` in its place
    before this module is imported, so that a stray print cannot take the program down. Asked
    for None alone, the installed program still showed nothing. Without the launcher's hand in it
    a ``StringIO`` is a script catching what is printed, and that script reads it."""
    if sys.stderr is None:
        return True
    frozen = bool(getattr(sys, "frozen", False))
    if isinstance(sys.stderr, io.StringIO):
        return frozen or sys.__stderr__ is None
    return frozen and sys.platform != "win32" and not sys.stderr.isatty()


def _refuse_to_start(printed: str, shown: str) -> int:
    """The file this was started with does not open: said where somebody will see it."""
    if sys.stderr is not None:
        print(printed, file=sys.stderr)
    if _nobody_reads_the_console():
        QMessageBox.critical(None, t("Open failed"), shown)
    return 1


#: Substrate to add outside the hole grid when a board carries a printed legend, so the
#: characters have somewhere to go. Roughly what the boards being modelled have.
LEGEND_BORDER_MM = 2.0


def _catalog_headings() -> dict[str, str]:
    """The catalog's groups as the Parts panel names them. A function because the words go
    through ``t()`` and the language is chosen after import."""
    return {
        "transistor": t("Transistors"),
        "mosfet": t("MOSFETs"),
        "regulator": t("Regulators and references"),
        "power": t("Power in"),
        "diode": t("Diodes"),
        "led": t("LEDs"),
        "protection": t("Protection"),
        "passive": t("Trimmers and inductors"),
        "sensor": t("Sensors"),
        "display": t("Displays"),
        "ic": t("ICs"),
        "switch": t("Switches"),
        "relay": t("Relays"),
        "connector": t("Connectors"),
        "sound": t("Sound"),
        "module": t("Modules"),
    }


def _archetype_headings() -> dict[BodyArchetype, str]:
    """The package families' groups in the Parts panel, named as the catalog's groups
    above them are named, in the order the panel lists them.

    The group used to be the archetype's id with its hyphens taken out -- "axial
    cylinder", "box film", "to92" -- under "Transistors" and "Diodes", in both languages,
    in alphabetical order of the id. An id is the tool's vocabulary in a file and a rule;
    in a list somebody is reading to find a capacitor it is a word they have to translate
    twice. The order is the one the parts go on a board in: passives, then
    semiconductors, then what plugs in and what is handled. Every archetype has a heading,
    including the ones only a generated part can have, and a test reads them off
    ``BodyArchetype``. A function because the words go through ``t()``.

    NEVER A CATALOG GROUP'S NAME. "LEDs" was two headings side by side -- the catalog's
    LED 3 mm and RGB LED, and the LED package -- and so was "Relays", with "Modules" beside
    "Module boards". A family named like a category says it is the package, as "TO-92
    packages" always did; ``test_no_package_group_is_named_like_a_catalog_group`` holds it.
    """
    return {
        "axial-cylinder": t("Axial resistors and diodes"),
        "axial-upright": t("Resistors and diodes stood on end"),
        "disc-ceramic": t("Ceramic disc capacitors"),
        "box-film": t("Film capacitors"),
        "radial-electrolytic": t("Electrolytic capacitors"),
        "led-round": t("LED packages"),
        "crystal-hc49": t("Crystals"),
        "to92": t("TO-92 packages"),
        "to220": t("TO-220 packages"),
        "dip": t("DIP packages"),
        "smd-adapter": t("SMD chips on DIP adapters"),
        "pin-header": t("Pin headers"),
        "pin-socket": t("Female headers"),
        "pin-header-ra": t("Right-angle pin headers"),
        "pin-socket-ra": t("Right-angle female headers"),
        "box-header": t("IDC box headers"),
        "wire-to-board": t("Wire-to-board connectors"),
        "screw-terminal": t("Screw terminals"),
        "screw-terminal-vertical": t("Screw terminals, wires from above"),
        "potentiometer": t("Potentiometers"),
        "tactile-switch": t("Tactile switches"),
        "relay-box": t("Relay packages"),
        "module-board": t("Module packages"),
        "generic-box": t("Boxes of any size"),
        "flying-leads": t("Parts off the board"),
    }


def _catalog_tooltip(part: CatalogPart) -> str:
    """What a catalog row says on hover: what the part is, how it is pinned, where that
    comes from and -- the line that matters -- what to check on the one in hand."""
    lines = [f"{t(part.name)} — {t(part.summary)}", part.footprint_id]
    if part.pin_names:
        lines.append(" ".join(f"{number}={name}" for number, name in part.pin_names[:12])
                     + (" …" if len(part.pin_names) > 12 else ""))
    if part.check:
        lines.append(f"{t('Check')}: {t(part.check)}")
    if part.source:
        lines.append(f"{t('Source')}: {_source_said(part.source)}")
    return "\n".join(lines)


def _source_said(source: str) -> str:
    """A catalog source, its citation as written and its note on how the part is held said
    in the window's language: "legs 1-2-3 left to right, flat face towards you" is the one
    instruction on the line, and 47 of the catalog's parts end in one of these three."""
    for english, said in (
        ("cathode is the banded end", t("cathode is the banded end")),
        (
            "TO-92 legs 1-2-3 left to right, flat face towards you, legs down",
            t("TO-92 legs 1-2-3 left to right, flat face towards you, legs down"),
        ),
        (
            "TO-220 legs 1-2-3 left to right, printed face towards you, tab behind",
            t("TO-220 legs 1-2-3 left to right, printed face towards you, tab behind"),
        ),
    ):
        if source.endswith(english):
            return source[: -len(english)] + said
    return source




class PartTree(QTreeWidget):
    """The library's list, with its rows draggable onto the board and onto the sheet.

    PICKING A PART AND CLICKING WHERE IT GOES IS STILL THE WAY TO PLACE A RUN of them --
    five 10k resistors, one after another, without going back to the list -- and it was the
    ONLY way, which is the problem. Dragging is what everybody tries first, it is what every
    other editor does, and there was nothing to discover that it was not supported: the
    pointer simply did nothing over a list that looks exactly like a list you can drag from.

    The drag carries a FOOTPRINT id in a format of its own (``view2d.FOOTPRINT_MIME``), not
    plain text: a board must not accept an arbitrary string dropped on it, and Qt only
    offers a target the formats the source declared.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragOnly)

    def mimeTypes(self) -> list[str]:
        return [FOOTPRINT_MIME, "text/plain"]

    def startDrag(self, supportedActions: Qt.DropAction) -> None:
        item = self.currentItem()
        footprint_id = item.data(0, ROLE_FOOTPRINT_ID) if item is not None else None
        if item is None or not isinstance(footprint_id, str) or not footprint_id:
            # A group heading. They are not selectable either, so this is the case where
            # the press landed on one and the pointer moved -- nothing to drag.
            return
        data = QMimeData()
        data.setData(FOOTPRINT_MIME, footprint_id.encode("utf-8"))
        # Plain text as well, so dropping one on a text field or another application says
        # something useful rather than nothing.
        data.setText(footprint_id)
        drag = QDrag(self)
        drag.setMimeData(data)
        # The row's own picture, so what is under the pointer is the part -- the same
        # drawing the list, the board and the 3D view use (icons.part_icon).
        picture = item.icon(0).pixmap(icons.PART_SIZE * 2, icons.PART_SIZE * 2)
        if not picture.isNull():
            # Beside the pointer, not under it: over the board the ghost shows where the
            # part lands, and a picture on top of it would hide exactly that.
            drag.setPixmap(picture_beside_the_pointer(picture))
            drag.setHotSpot(QPoint(0, 0))
        drag.exec(Qt.DropAction.CopyAction)


@dataclasses.dataclass(frozen=True, slots=True)
class _CustomField:
    """One number the user sets. ``kind`` picks the widget and the units."""

    key: str
    label: str
    kind: Literal["int", "mm", "bool", "choice"]
    minimum: float
    maximum: float
    default: float
    #: What a ``choice`` offers, in order; its value is the index of the one picked.
    options: tuple[str, ...] = ()


@dataclasses.dataclass(frozen=True, slots=True)
class _CustomFamily:
    """A family of parts the engine can generate, and the numbers it needs.

    ``build`` calls the ENGINE's own generator rather than assembling an id here. That is
    the whole discipline of this dialog: ``footprints.GENERATED_ID_GRAMMAR`` is one place,
    and a second copy of it in the interface would be a second thing to keep in step -- and
    the one that goes wrong silently, because a wrong id does not fail, it just names a
    part nobody has.
    """

    label: str
    fields: tuple[_CustomField, ...]
    build: Callable[[dict[str, float]], Footprint]
    #: Whether this family takes a list of pin names too -- a module, whose silkscreen names
    #: every pin and whose pins are otherwise a row of identical numbers.
    names: bool = False
    #: Stable language-independent key for quick preset lookup.
    key: str = ""


#: The axial family's Mounted choice, by its index: lying flat, or stood on end over pin 1
#: or pin 2 (``footprints``, "Stood on end").
_STANDING: dict[int, Literal[1, 2]] = {1: 1, 2: 2}


def _custom_families() -> tuple[_CustomFamily, ...]:
    """Built by a call rather than held as a constant, because the labels go through
    ``t()`` and the language is chosen after this module is imported."""

    def whole(values: dict[str, float], key: str) -> int:
        return round(values[key])

    return (
        _CustomFamily(
            key="box",
            label=t("Any rectangular part"),
            fields=(
                _CustomField("cols", t("Pins across"), "int", 1, 64, 4),
                _CustomField("rows", t("Rows of pins"), "int", 1, 64, 2),
                _CustomField("col_step", t("Holes between pins"), "int", 1, 20, 1),
                _CustomField("row_step", t("Holes between rows"), "int", 1, 20, 3),
                _CustomField("width", t("Body width (mm)"), "mm", 0.5, 200, 15),
                _CustomField("depth", t("Body depth (mm)"), "mm", 0.5, 200, 10),
                _CustomField("height", t("Body height (mm)"), "mm", 0.5, 200, 8),
                # Where the body sits off the pins' centre: a module whose header runs
                # along one edge of its board. Zero, the default, is a centred body and
                # leaves the identifier exactly as it was before this existed.
                _CustomField("offset_x", t("Body offset along the pins (mm)"), "mm", -200, 200, 0),
                _CustomField("offset_y", t("Body offset across the pins (mm)"), "mm", -200, 200, 0),
            ),
            build=lambda v: generic_box_footprint(
                cols=whole(v, "cols"),
                rows=whole(v, "rows"),
                col_step=whole(v, "col_step"),
                row_step=whole(v, "row_step"),
                width_mm=v["width"],
                depth_mm=v["depth"],
                height_mm=v["height"],
                offset_x_mm=v.get("offset_x", 0.0),
                offset_y_mm=v.get("offset_y", 0.0),
            ),
        ),
        _CustomFamily(
            key="module",
            # Laid out as a module is usually drawn: its pin columns running DOWN it. Two
            # columns of fifteen, six holes apart, is an Arduino Nano.
            label=t("Module on header pins (dev board, breakout)"),
            fields=(
                _CustomField("cols", t("Pin columns"), "int", 1, 64, 2),
                _CustomField("rows", t("Pins per column"), "int", 1, 64, 15),
                _CustomField("col_step", t("Holes between columns"), "int", 1, 20, 6),
                _CustomField("row_step", t("Holes between pins in a column"), "int", 1, 20, 1),
                _CustomField("width", t("Module board width (mm)"), "mm", 1, 200, 18),
                _CustomField("depth", t("Module board length (mm)"), "mm", 1, 200, 45),
                _CustomField("top", t("Tallest part on it (mm)"), "mm", 0.5, 60, 4),
                _CustomField("socketed", t("Plugged into female headers"), "bool", 0, 1, 1),
                _CustomField("offset_x", t("Board offset across the columns (mm)"), "mm", -200, 200, 0),
                _CustomField("offset_y", t("Board offset along the columns (mm)"), "mm", -200, 200, 0),
            ),
            build=lambda v: module_footprint(
                cols=whole(v, "cols"),
                rows=whole(v, "rows"),
                col_step=whole(v, "col_step"),
                row_step=whole(v, "row_step"),
                width_mm=v["width"],
                depth_mm=v["depth"],
                top_mm=v["top"],
                seat_mm=(
                    MODULE_SEAT_SOCKETED_MM if round(v["socketed"]) else MODULE_SEAT_SOLDERED_MM
                ),
                offset_x_mm=v.get("offset_x", 0.0),
                offset_y_mm=v.get("offset_y", 0.0),
            ),
            names=True,
        ),
        _CustomFamily(
            key="dip",
            label=t("DIP (dual in-line)"),
            fields=(
                _CustomField("pins", t("Pins"), "int", 4, 64, 20),
                _CustomField("wide", t("Wide body (0.6 in)"), "bool", 0, 1, 0),
            ),
            build=lambda v: dip_footprint(
                pin_count=whole(v, "pins"), wide=bool(round(v["wide"]))
            ),
        ),
        _CustomFamily(
            key="smd",
            # The package names are the tool's vocabulary in every language, as a hole
            # address is: they are what is printed on the bag the chip came in.
            label=t("Surface-mount chip on a DIP adapter"),
            fields=(
                _CustomField(
                    "package", t("Package"), "choice", 0, len(SMD_PACKAGES) - 1, 0,
                    options=tuple(package.upper() for package in SMD_PACKAGES),
                ),
                _CustomField("pins", t("Pins"), "int", 8, 56, 8),
                # Zero is the adapter the chip is usually sold for: 0.3 inch for eight pins,
                # 0.6 above -- and an id that does not spell its rows out.
                _CustomField("rows", t("Holes between rows (0 for the usual)"), "int", 0, 20, 0),
            ),
            build=lambda v: smd_adapter_footprint(
                package=SMD_PACKAGES[whole(v, "package")],
                pin_count=whole(v, "pins"),
                row_holes=whole(v, "rows") or None,
            ),
        ),
        _CustomFamily(
            key="header",
            label=t("Pin header"),
            fields=(
                _CustomField("rows", t("Rows"), "int", 1, 8, 1),
                _CustomField("cols", t("Pins per row"), "int", 1, 64, 12),
            ),
            build=lambda v: pin_header_footprint(
                rows=whole(v, "rows"), cols=whole(v, "cols")
            ),
        ),
        _CustomFamily(
            key="box_header",
            label=t("IDC box header (ribbon cable)"),
            fields=(_CustomField("per_row", t("Pins per row"), "int", 3, 32, 8),),
            build=lambda v: box_header_footprint(pins_per_row=whole(v, "per_row")),
        ),
        _CustomFamily(
            key="screw",
            label=t("Screw terminal"),
            fields=(_CustomField("ways", t("Ways"), "int", 2, 24, 4),),
            build=lambda v: screw_terminal_footprint(ways=whole(v, "ways")),
        ),
        _CustomFamily(
            key="screw_v",
            label=t("Screw terminal, wires from above (vertical)"),
            fields=(_CustomField("ways", t("Ways"), "int", 2, 24, 3),),
            build=lambda v: vertical_screw_terminal_footprint(ways=whole(v, "ways")),
        ),
        _CustomFamily(
            key="flying",
            label=t("Wires to a part off the board (panel pot, jack, switch)"),
            fields=(
                _CustomField("wires", t("Wires"), "int", 1, 24, 3),
                _CustomField("step", t("Holes between pads"), "int", 1, 20, 1),
                # Zero is "cut to fit": how far it is to the panel is the enclosure's
                # business, and the guide says so rather than printing a guess.
                _CustomField("length", t("Wire length (mm, 0 to cut to fit)"), "int", 0, 3000, 0),
            ),
            build=lambda v: flying_leads_footprint(
                wires=whole(v, "wires"),
                step=whole(v, "step"),
                length_mm=whole(v, "length") or None,
            ),
        ),
        _CustomFamily(
            key="axial",
            label=t("Axial part (resistor, diode, choke)"),
            fields=(
                _CustomField("span", t("Lead span (holes)"), "int", 1, 40, 8),
                _CustomField("length", t("Body length (mm)"), "mm", 0.5, 200, 12),
                _CustomField("diameter", t("Body diameter (mm)"), "mm", 0.5, 100, 5),
                _CustomField("polarized", t("Polarised (banded end)"), "bool", 0, 1, 0),
                _CustomField(
                    "mount", t("Mounted"), "choice", 0, 2, 0,
                    options=(t("Lying flat"), t("Standing on pin 1"), t("Standing on pin 2")),
                ),
            ),
            build=lambda v: axial_footprint(
                span_holes=whole(v, "span"),
                body_length_mm=v["length"],
                body_diameter_mm=v["diameter"],
                polarized=bool(round(v["polarized"])),
                upright=_STANDING.get(whole(v, "mount")),
            ),
        ),
        _CustomFamily(
            key="elec",
            label=t("Electrolytic capacitor"),
            fields=(
                _CustomField("pitch", t("Lead pitch (holes)"), "int", 1, 20, 5),
                _CustomField("diameter", t("Can diameter (mm)"), "mm", 1, 60, 16),
                _CustomField("height", t("Can height (mm)"), "mm", 1, 100, 25),
            ),
            build=lambda v: radial_electrolytic_footprint(
                pitch_holes=whole(v, "pitch"),
                can_diameter_mm=v["diameter"],
                can_height_mm=v["height"],
            ),
        ),
        _CustomFamily(
            key="disc",
            label=t("Disc ceramic capacitor"),
            fields=(
                _CustomField("pitch", t("Lead pitch (holes)"), "int", 1, 20, 2),
                _CustomField("diameter", t("Disc diameter (mm)"), "mm", 1, 40, 7),
                _CustomField("thickness", t("Disc thickness (mm)"), "mm", 0.5, 20, 3),
            ),
            build=lambda v: disc_ceramic_footprint(
                pitch_holes=whole(v, "pitch"),
                body_diameter_mm=v["diameter"],
                body_thickness_mm=v["thickness"],
            ),
        ),
        _CustomFamily(
            key="film",
            label=t("Film capacitor"),
            fields=(
                _CustomField("pitch", t("Lead pitch (holes)"), "int", 1, 20, 3),
                _CustomField("length", t("Body length (mm)"), "mm", 1, 60, 10),
                _CustomField("width", t("Body width (mm)"), "mm", 1, 40, 5),
                _CustomField("height", t("Body height (mm)"), "mm", 1, 60, 8),
            ),
            build=lambda v: box_film_capacitor_footprint(
                pitch_holes=whole(v, "pitch"),
                body_length_mm=v["length"],
                body_width_mm=v["width"],
                body_height_mm=v["height"],
            ),
        ),
        _CustomFamily(
            key="led",
            label=t("LED"),
            fields=(_CustomField("diameter", t("LED diameter (mm)"), "int", 3, 10, 5),),
            build=lambda v: led_footprint(diameter_mm=whole(v, "diameter")),
        ),
    )


class CustomPartDialog(QDialog):
    """Describe a part the library does not have, and get its identifier back.

    WHAT IT IS NOT is the point of the shape it has. It is not a footprint editor -- there
    is no outline to draw and nothing is saved anywhere -- because a drawn outline would be
    STATE, state would be a document field, and a document field would reopen the
    byte-for-byte .perf format for something that can be computed. That is PLAN.md D6's
    argument about meshes makes about a library, arriving again.

    What comes out is an ID that carries its own parameters, so the part travels with the
    board: mail somebody a .perf using ``box-4x2-p1-r3-15x10x8`` and it opens as the same
    part on their machine, with no library to install and nothing to go missing.

    The preview line is not decoration either. It shows the identifier that will land in
    the document, and the dialog refuses to close while the engine will not build it -- so
    a combination that cannot be a part is refused HERE, where the numbers that caused it
    are still on screen, rather than as an unknown footprint three steps later.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(t("Custom Part"))
        self.setMinimumSize(760, 480)
        self._families = _custom_families()
        self._footprint: Footprint | None = None
        self._widgets: dict[str, QWidget] = {}

        self.family = QComboBox()
        for family in self._families:
            self.family.addItem(family.label)
        self.family.currentIndexChanged.connect(self._rebuild_form)

        self._presets_host = QWidget()
        presets_outer = QVBoxLayout(self._presets_host)
        presets_outer.setContentsMargins(0, 0, 0, 0)
        presets_outer.setSpacing(theme.SPACE["xs"])
        presets_title = QLabel(t("Quick presets"))
        presets_title.setObjectName("customPartSection")
        presets_outer.addWidget(presets_title)
        self._presets_row = QHBoxLayout()
        self._presets_row.setContentsMargins(0, 0, 0, 0)
        self._presets_row.setSpacing(theme.SPACE["xs"])
        presets_outer.addLayout(self._presets_row)
        self._preset_buttons: list[QPushButton] = []

        self.form_host = QWidget()
        self.form = QFormLayout(self.form_host)
        self.form.setContentsMargins(0, 0, 0, 0)
        self.form.setSpacing(theme.SPACE["sm"])

        # A module's pins are a row of identical numbers without their names, and the names
        # are printed on the module itself: typed here once, they go on every one placed.
        self.pin_names_label = QLabel(t("Pin names, in pin order:"))
        self.pin_names_edit = QPlainTextEdit()
        self.pin_names_edit.setPlaceholderText(
            t("One per line, or separated by commas or spaces: 3V3 GND TX RX…")
        )
        self.pin_names_edit.setToolTip(
            t(
                "Pin 1 first, then row by row: left to right across the columns, then the "
                "next row down. Leave it empty to number the pins only."
            )
        )
        self.pin_names_edit.setMaximumHeight(92)
        self.pin_names_edit.textChanged.connect(self._refresh)

        self.preview = CustomPartPreview()

        self._spec_row = QHBoxLayout()
        self._spec_row.setContentsMargins(0, 0, 0, 0)
        self._spec_row.setSpacing(theme.SPACE["xs"])

        self.summary = QLabel()
        self.summary.setWordWrap(True)
        theme.tone(self.summary, "secondary")

        self.identifier = QLabel()
        self.identifier.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.identifier.setFont(theme.mono_font(self.identifier.font()))
        self.identifier.setToolTip(
            t(
                "The identifier this part is stored under. It carries the dimensions, so "
                "the part travels with the board rather than living in a library the next "
                "person has to have."
            )
        )
        self._copy_button = QPushButton(t("Copy"))
        self._copy_button.setProperty("compact", True)
        self._copy_button.setAutoDefault(False)
        self._copy_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._copy_button.clicked.connect(self._copy_id)

        id_bar = QFrame()
        id_bar.setObjectName("customPartIdBar")
        id_layout = QHBoxLayout(id_bar)
        id_layout.setContentsMargins(theme.SPACE["md"], theme.SPACE["xs"], theme.SPACE["xs"], theme.SPACE["xs"])
        id_layout.setSpacing(theme.SPACE["sm"])
        id_layout.addWidget(self.identifier, 1)
        id_layout.addWidget(self._copy_button)

        preview_card = QFrame()
        preview_card.setObjectName("customPartPreviewCard")
        preview_layout = QVBoxLayout(preview_card)
        preview_layout.setContentsMargins(theme.SPACE["md"], theme.SPACE["md"], theme.SPACE["md"], theme.SPACE["md"])
        preview_layout.setSpacing(theme.SPACE["sm"])
        preview_header = QLabel(t("Live 2D Preview"))
        preview_header.setObjectName("customPartSection")
        preview_layout.addWidget(preview_header)
        preview_layout.addWidget(self.preview, 1)
        preview_layout.addLayout(self._spec_row)
        preview_layout.addWidget(id_bar)
        preview_layout.addWidget(self.summary)

        left_col = QVBoxLayout()
        left_col.setContentsMargins(0, 0, 0, 0)
        left_col.setSpacing(theme.SPACE["md"])
        left_col.addWidget(self.family)
        left_col.addWidget(self._presets_host)
        left_col.addWidget(self.form_host)
        left_col.addWidget(self.pin_names_label)
        left_col.addWidget(self.pin_names_edit)
        left_col.addStretch(1)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(theme.SPACE["lg"])
        body.addLayout(left_col, 5)
        body.addWidget(preview_card, 6)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        use = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        if use is not None:
            use.setText(t("Use This Part"))
            theme.variant(use, "primary")

        layout = QVBoxLayout()
        layout.setContentsMargins(theme.SPACE["lg"], theme.SPACE["lg"], theme.SPACE["lg"], theme.SPACE["lg"])
        layout.setSpacing(theme.SPACE["md"])
        layout.addLayout(body, 1)
        layout.addWidget(self.buttons)
        self.setLayout(layout)
        self._rebuild_form()

    def _copy_id(self) -> None:
        ident = self.identifier.text()
        if not ident:
            return
        board = QApplication.clipboard()
        if board is not None:
            board.setText(ident)

    def _apply_preset(self, values: dict[str, float]) -> None:
        for key, value in values.items():
            widget = self._widgets.get(key)
            if isinstance(widget, QCheckBox):
                widget.blockSignals(True)
                widget.setChecked(bool(round(value)))
                widget.blockSignals(False)
            elif isinstance(widget, QComboBox):
                widget.blockSignals(True)
                widget.setCurrentIndex(int(value))
                widget.blockSignals(False)
            elif isinstance(widget, QSpinBox):
                widget.blockSignals(True)
                widget.setValue(int(value))
                widget.blockSignals(False)
            elif isinstance(widget, QDoubleSpinBox):
                widget.blockSignals(True)
                widget.setValue(float(value))
                widget.blockSignals(False)
        self._refresh()

    # -- the form ------------------------------------------------------------

    def _rebuild_form(self) -> None:
        while self.form.rowCount():
            self.form.removeRow(0)
        self._widgets.clear()
        while self._presets_row.count():
            item = self._presets_row.takeAt(0)
            gone = item.widget() if item is not None else None
            if gone is not None:
                gone.hide()
                gone.setParent(None)
                gone.deleteLater()
        self._preset_buttons.clear()

        family = self._families[self.family.currentIndex()]
        presets = FAMILY_PRESETS.get(family.key, ())
        for label, values in presets:
            chip = QPushButton(label)
            chip.setObjectName("customPartPreset")
            chip.setAutoDefault(False)
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.clicked.connect(lambda _c=False, v=values: self._apply_preset(v))
            self._presets_row.addWidget(chip)
            self._preset_buttons.append(chip)
        if presets:
            self._presets_row.addStretch(1)
        self._presets_host.setVisible(bool(presets))

        self.pin_names_label.setVisible(family.names)
        self.pin_names_edit.setVisible(family.names)
        for field in family.fields:
            widget: QWidget
            if field.kind == "bool":
                box = QCheckBox()
                box.setChecked(bool(round(field.default)))
                box.toggled.connect(self._refresh)
                widget = box
            elif field.kind == "choice":
                combo = QComboBox()
                combo.addItems(list(field.options))
                combo.setCurrentIndex(int(field.default))
                combo.currentIndexChanged.connect(self._refresh)
                widget = combo
            elif field.kind == "int":
                spin = QSpinBox()
                spin.setRange(int(field.minimum), int(field.maximum))
                spin.setValue(int(field.default))
                spin.valueChanged.connect(self._refresh)
                widget = spin
            else:
                dspin = NumberBox()
                dspin.setDecimals(2)
                dspin.setSingleStep(0.5)
                dspin.setRange(field.minimum, field.maximum)
                dspin.setValue(field.default)
                dspin.valueChanged.connect(self._refresh)
                widget = dspin
            self._widgets[field.key] = widget
            self.form.addRow(field.label, widget)
        self._refresh()

    def _values(self) -> dict[str, float]:
        values: dict[str, float] = {}
        for key, widget in self._widgets.items():
            if isinstance(widget, QCheckBox):
                values[key] = 1.0 if widget.isChecked() else 0.0
            elif isinstance(widget, QComboBox):
                values[key] = float(widget.currentIndex())
            elif isinstance(widget, QSpinBox):
                values[key] = float(widget.value())
            elif isinstance(widget, QDoubleSpinBox):
                values[key] = widget.value()
        return values

    def _update_spec_chips(self, footprint: Footprint | None) -> None:
        while self._spec_row.count():
            item = self._spec_row.takeAt(0)
            gone = item.widget() if item is not None else None
            if gone is not None:
                gone.hide()
                gone.setParent(None)
                gone.deleteLater()
        if footprint is None:
            return
        min_x, min_y, max_x, max_y = footprint_body_box(footprint)
        bw, bh = max_x - min_x, max_y - min_y
        span_c, span_r = footprint_hole_span(footprint)
        chips = (
            f"{bw:g} × {bh:g} × {footprint.body_height:g} mm",
            hole_grid(span_c, span_r),
            counted(len(footprint.pins), t("{count} pin"), t("{count} pins")),
        )
        for text in chips:
            label = QLabel(text)
            label.setObjectName("customPartChip")
            label.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
            self._spec_row.addWidget(label)
        self._spec_row.addStretch(1)

    def _refresh(self) -> None:
        """Rebuild the part and say what it is, or say why there is nothing.

        The engine's own generators raise on a combination that cannot be a part -- an odd
        DIP pin count, a one-way terminal block -- and this catches that rather than
        pre-empting it, so the dialog cannot come to disagree with what the engine will
        accept when the id reaches it.
        """
        family = self._families[self.family.currentIndex()]
        try:
            footprint: Footprint | None = family.build(self._values())
        except (ValueError, KeyError):
            footprint = None
        # Built here and resolved again through the lookup, because the id is what actually
        # travels: a part this dialog can build but the grammar cannot read back is a part
        # that would vanish the next time the document was opened.
        if footprint is not None and get_footprint(footprint.id) is None:
            footprint = None
        self._footprint = footprint

        ok_button = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        if ok_button is not None:
            ok_button.setEnabled(footprint is not None)
        self._copy_button.setEnabled(footprint is not None)
        self.preview.set_footprint(footprint, self.chosen_pin_names() if footprint is not None else ())
        self._update_spec_chips(footprint)
        if footprint is None:
            self.identifier.setText("")
            self.summary.setText(t("Those measurements do not make a part."))
            return
        self.identifier.setText(footprint.id)
        summary = counted(
            len(footprint.pins),
            t("{name} — {count} pin, {height} mm tall"),
            t("{name} — {count} pins, {height} mm tall"),
            name=footprint_label(footprint.name),
            height=f"{footprint.body_height:g}",
        )
        typed = self._typed_names()
        if family.names and typed and len(typed) != len(footprint.pins):
            summary += "\n" + t("{names} for {pins}.").format(
                names=counted(len(typed), t("{count} name"), t("{count} names")),
                pins=counted(len(footprint.pins), t("{count} pin"), t("{count} pins")),
            )
        self.summary.setText(summary)

    def _typed_names(self) -> tuple[str, ...]:
        """The names as typed: one per line or comma-separated, or -- when there is
        neither -- separated by spaces, which is how a pinout copied off a web page reads."""
        text = self.pin_names_edit.toPlainText()
        separated = re.split(r"[,;\n]+", text) if re.search(r"[,;\n]", text) else text.split()
        return tuple(name.strip() for name in separated if name.strip())

    def chosen(self) -> Footprint | None:
        """The part described, or None. Valid once the dialog has been accepted."""
        return self._footprint

    def chosen_pin_names(self) -> PinNames:
        """The names typed for a module, as pin number to name, pin 1 first. Names past the
        last pin are dropped; pins past the last name stay unnamed."""
        family = self._families[self.family.currentIndex()]
        if not family.names or self._footprint is None:
            return ()
        numbers = [pin.number for pin in self._footprint.pins]
        return tuple(zip(numbers, self._typed_names(), strict=False))


#: What Add a Part calls to put a part in the design: ``(reference, value, footprint id)``
#: and ``(pin names, symbol)`` in, the design as it now is out -- or why it was refused.
type AddPart = Callable[
    [tuple[str, str, str], tuple[PinNames, PartSymbol | None]], PerfDocument | str
]


def picker_position(beside: QRect, size: QSize, screen: QRect) -> QPoint:
    """Where the package picker opens: to the left of the Properties panel it was opened
    from, its top level with the panel's, so it covers neither the field nor the panel --
    and inside the screen whatever the window's size, sliding over the canvas rather than
    off the edge. Global coordinates throughout."""
    gap = theme.SPACE["md"]
    x = beside.left() - size.width() - gap
    if x < screen.left():
        # No room on the left: the other side of the panel, if there is room there.
        right = beside.right() + gap
        x = right if right + size.width() <= screen.right() else screen.left()
    y = beside.top() + theme.SPACE["2xl"]
    x = max(screen.left(), min(x, screen.right() - size.width()))
    y = max(screen.top(), min(y, screen.bottom() - size.height()))
    return QPoint(x, y)


class PackagePicker(QDialog):
    """Another package for a part that exists: the Library's tree and search in a popup
    under Change…, Enter or a double-click taking the row.

    It was Add a Part, a dialog that also asked for the reference, the value and the pin
    names -- which are Properties' fields now. A catalog part chosen here brings its value
    and pinout with the package; a bare package keeps them. Under the tree, said as the
    rows are walked, where the package now highlighted puts the part's last pin
    (``notice_for``).
    """

    def __init__(self, document: PerfDocument, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.Popup)
        # Wide enough that three resistors differing only by their span read apart.
        self.setMinimumSize(460, 440)
        #: Parts the document already uses that the library does not have, and any
        #: described here: not saved anywhere, the id is the definition.
        self._custom: dict[str, Footprint] = {
            footprint.id: footprint
            for footprint in (
                get_footprint(used)
                for used in {
                    *(part.footprint_id for part in circuit_parts(document)),
                }
            )
            if footprint is not None and footprint.id not in standard_footprints()
        }
        #: What to say under the tree for the package highlighted, or nothing.
        self.notice_for: Callable[[str], str] | None = None
        self.filter = QLineEdit()
        self.filter.setPlaceholderText(t("Filter parts…  (555, BC547, resistor, dip-8)"))
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self._refilter)
        self.filter.returnPressed.connect(self._take)
        self.tree = PartTree()
        # The Library's tree in a dialog, and drawn as it is: the same rows on tiles.
        self.tree.setObjectName("libraryTree")
        self.tree.setHeaderLabels([t("Part"), t("Pins")])
        self.tree.setRootIsDecorated(True)
        self.tree.setIconSize(QSize(icons.PART_SIZE, icons.PART_SIZE))
        self.tree.setIndentation(14)
        self.tree.setAlternatingRowColors(False)
        header = self.tree.header()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        # Not the last section too: Qt stretches it by default, and the two split the
        # width -- "Pins" took half the Library and cut "AA battery holder" to "AA battery
        # h…" (reach's walkthrough).
        header.setStretchLastSection(False)
        self.tree.currentItemChanged.connect(lambda _now, _then: self._say())
        self.tree.itemDoubleClicked.connect(lambda item, _column: self._take())
        self.notice = QLabel()
        self.notice.setWordWrap(True)
        theme.tone(self.notice, "secondary")
        self.notice.hide()
        custom = QPushButton(t("Custom Part…"))
        custom.setAutoDefault(False)
        custom.clicked.connect(self.on_custom_part)
        layout = QVBoxLayout(self)
        layout.addWidget(self.filter)
        layout.addWidget(self.tree, 1)
        layout.addWidget(self.notice)
        layout.addWidget(custom, 0, Qt.AlignmentFlag.AlignLeft)
        self._refilter("")

    def set_notice(self, text: str) -> None:
        self.notice.setText(text)
        self.notice.setVisible(bool(text))

    def _say(self) -> None:
        footprint_id = self.chosen_footprint_id()
        if self.notice_for is not None and footprint_id is not None:
            self.set_notice(self.notice_for(footprint_id))

    def on_custom_part(self) -> None:
        dialog = CustomPartDialog(self)
        if _answer(dialog) != QDialog.DialogCode.Accepted:
            return
        footprint = dialog.chosen()
        if footprint is None:
            return
        self._custom[footprint.id] = footprint
        self._refilter(self.filter.text())
        self.select_footprint(footprint.id)

    def _leaves(self) -> list[QTreeWidgetItem]:
        found: list[QTreeWidgetItem] = []
        for index in range(self.tree.topLevelItemCount()):
            group = self.tree.topLevelItem(index)
            if group is None:
                continue
            found.extend(
                child
                for child in (group.child(row) for row in range(group.childCount()))
                if child is not None
            )
        return found

    def _refilter(self, text: str) -> None:
        populate_part_tree(self.tree, text, self._custom)
        # Narrowed down, the first row the text NAMES is the answer (``named_choice``):
        # "LED" found an LED display driver ahead of every LED by what it does.
        leaves = self._leaves()
        if text.strip() and leaves:
            rows = [(leaf.text(0), self._catalog_part_of(leaf)) for leaf in leaves]
            self.tree.setCurrentItem(leaves[named_choice(text, rows)])
        self._say()

    def _take(self) -> None:
        if self.chosen_footprint_id() is not None:
            self.accept()

    @staticmethod
    def _catalog_part_of(item: QTreeWidgetItem) -> CatalogPart | None:
        chosen = item.data(0, ROLE_CATALOG_ID)
        return catalog_part(chosen) if isinstance(chosen, str) else None

    def chosen_catalog_part(self) -> CatalogPart | None:
        item = self.tree.currentItem()
        return self._catalog_part_of(item) if item is not None else None

    def select_footprint(self, footprint_id: str) -> None:
        """Start on this package. Its own row, never a catalog part in it: a DIP-8 being
        changed is not thereby an NE555. A package the library does not have is put in
        first, or the row highlighted would be whatever came first -- a resistor."""
        if footprint_id not in self._custom and footprint_id not in standard_footprints():
            found = get_footprint(footprint_id)
            if found is not None:
                self._custom[footprint_id] = found
        if self.filter.text():
            self.filter.clear()  # refilters
        else:
            self._refilter("")
        for leaf in self._leaves():
            if leaf.data(0, ROLE_FOOTPRINT_ID) == footprint_id and not leaf.data(
                0, ROLE_CATALOG_ID
            ):
                parent = leaf.parent()
                if parent is not None:
                    parent.setExpanded(True)
                self.tree.setCurrentItem(leaf)
                self.tree.scrollToItem(leaf)
                return

    def chosen_footprint_id(self) -> str | None:
        item = self.tree.currentItem()
        if item is None:
            return None
        chosen = item.data(0, ROLE_FOOTPRINT_ID)
        return str(chosen) if isinstance(chosen, str) and chosen else None


class ShortcutsDialog(QDialog):
    """Every keyboard shortcut, READ OFF THE MENU BAR rather than listed by hand.

    A hand-kept list is a list that goes stale the first time an action moves, and a stale
    shortcut card is worse than none: it teaches something that no longer works. Walking
    the real QMenuBar means this dialog cannot describe a binding the application does not
    have, and cannot miss one it does.

    The board gestures at the top are the exception, and they are the reason this dialog
    earns its place. Middle-drag to pan, right-click to finish a run, arrows to nudge a
    part a hole at a time -- none of them is an action on any menu, so until now the only
    way to find out was to read the source.
    """

    @staticmethod
    def board_gestures() -> tuple[tuple[str, str], ...]:
        """(gesture, what it does). Not actions, so nothing can derive them; they are listed
        here because they are otherwise undiscoverable. A function rather than a table, so
        they are said in the window's language, which is chosen after this module loads."""
        return (
            (t("Middle-drag"), t("Pan the board")),
            (t("Space+drag"), t("Pan the board")),
            (t("Wheel"), t("Zoom about the pointer")),
            (t("Pinch, or Ctrl+wheel"), t("Zoom about the pointer")),
            (t("Drag a part"), t("Move it, snapping to the nearest hole")),
            (t("Shift- or Ctrl-click"), t("Add to the selection, or take out of it")),
            (t("Arrow keys"), t("Nudge the selected part one hole (Shift: five)")),
            (t("Right-click"), t("Finish the trace or net being drawn")),
            ("Enter", t("Finish it without moving the pointer")),
            ("/", t("Turn the corner of the trace being drawn the other way")),
            ("Esc", t("Leave the current mode")),
            (t("Double-click a net"), t("Wire just that net")),
            (t("Click a problem"), t("Zoom to the holes it names")),
        )

    def __init__(self, menus: Any, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(t("Keyboard Shortcuts"))
        # Wide enough that the longest action is read whole beside its keys.
        self.resize(760, 640)

        tree = QTreeWidget()
        tree.setHeaderLabels([t("Action"), t("Shortcut")])
        tree.setRootIsDecorated(False)
        tree.setAlternatingRowColors(True)
        tree.setIndentation(12)
        header = tree.header()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        # Not the last section too: Qt stretches it by default, and the two split the
        # width -- "Pins" took half the Library and cut "AA battery holder" to "AA battery
        # h…" (reach's walkthrough).
        header.setStretchLastSection(False)

        gestures = QTreeWidgetItem([t("On the board"), ""])
        tree.addTopLevelItem(gestures)
        for gesture, what in self.board_gestures():
            gestures.addChild(QTreeWidgetItem([what, gesture]))
        gestures.setExpanded(True)

        for menu_title, rows in self.menu_shortcuts(menus):
            group = QTreeWidgetItem([menu_title, ""])
            tree.addTopLevelItem(group)
            for label, keys in rows:
                group.addChild(QTreeWidgetItem([label, keys]))
            group.setExpanded(True)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)

        layout = QVBoxLayout()
        layout.addWidget(tree)
        layout.addWidget(buttons)
        self.setLayout(layout)

    @staticmethod
    def menu_shortcuts(menus: Any) -> list[tuple[str, list[tuple[str, str]]]]:
        """(menu, [(action, keys)]) for every action carrying a shortcut.

        Takes the window's own list of QMenus -- which includes the submenus as entries of
        their own -- rather than re-deriving it from the menu bar. That is not a shortcut
        in the code: asking a menu-bar action for its ``menu()`` hands Python a QMenu it
        believes it owns, and the next garbage collection then DESTROYS the real menu. The
        first version of this dialog did exactly that and left the window with a menu bar
        of actions pointing at freed menus.

        Static, so a test can assert against a window's real bindings without opening a
        dialog to do it.
        """
        found: list[tuple[str, list[tuple[str, str]]]] = []
        for menu in menus:
            rows = _shortcut_rows(menu.actions())
            if rows:
                found.append((_plain(menu.title()), rows))
        return found


#: An action's own name for the shortcut card, where its text says more than that.
SHORTCUT_LABEL = "shortcutLabel"


def _shortcut_rows(actions: Any) -> list[tuple[str, str]]:
    return [
        (_plain(action.property(SHORTCUT_LABEL) or action.text()), action.shortcut().toString())
        for action in actions
        if not action.isSeparator() and not action.shortcut().isEmpty()
    ]


def _plain(label: str) -> str:
    """A menu label as a person reads it: no accelerator marker, no trailing ellipsis."""
    return bare(label).removesuffix("…").strip()


#: What the welcome dialog was asked to do.
type WelcomeChoice = Literal[
    "new-circuit", "new-project", "open", "open-project", "import", "recent", "example"
]


def example_paths() -> list[Path]:
    """The shipped examples' files, found and not read: a board file directly in
    ``examples/``, and the one board in each folder beside them. ``example_boards`` reads
    them; this is for asking which there are without paying for that."""
    folder = examples_dir()
    if folder is None:
        return []
    found: list[Path] = sorted(folder.glob("*.perf"))
    for entry in sorted(folder.iterdir()):
        if entry.is_dir():
            inner = sorted(entry.glob("*.perf"))
            if len(inner) == 1:
                found.append(inner[0])
    return found


def example_boards() -> list[tuple[Path, str]]:
    """The shipped examples a person can open, with one line saying what each one is.

    A board file directly in ``examples/`` and a PROJECT folder beside them -- the one
    example that is a circuit drawn and not yet built, which is the one a newcomer most
    needs to see. The line is read out of the document (its parts and its board), because
    "ne555-astable" says nothing about whether it is eight parts or eighty.
    """
    listed: list[tuple[tuple[bool, int, str], Path, str]] = []
    for path in example_paths():
        text, _problem = read_document_text(path)
        result = persist.deserialize_document(text) if text is not None else None
        if result is None or not result.ok:
            continue
        document = result.document
        # Every part of the circuit, on whichever board it is -- an example of two boards
        # counted from its first board alone said 14 parts of its 25.
        parts = len(circuit_parts(document))
        placed = bool(every_component(document))
        boards = [board_document(document, board_id).board for board_id in board_ids(document)]
        sizes = []
        for board in boards:
            sizes.append(_board_size_name(board))
        size = sizes[0]
        if placed and len(boards) > 1:
            line = (
                t("{parts} parts on {boards} boards, {size} each") if len(set(sizes)) == 1
                else t("{parts} parts on {boards} boards")
            ).format(parts=parts, boards=len(boards), size=size)
        elif placed:
            line = (
                t("{parts} part on a board of {size}") if parts == 1
                else t("{parts} parts on a board of {size}")
            ).format(parts=parts, size=size)
        else:
            line = (
                t("{parts} part, drawn and not yet placed") if parts == 1
                else t("{parts} parts, drawn and not yet placed")
            ).format(parts=parts)
        # The circuit that is drawn and not yet built first -- it is the one that walks
        # through the steps -- and then the finished boards, simplest first.
        listed.append(((placed, parts, path.stem), path, line))
    return [(path, line) for _key, path, line in sorted(listed)]


class BoardSizeDialog(QDialog):
    """Which stock board this circuit should go on, asked once, on the way from the
    schematic to the board.

    THE QUESTION HAS TO BE ASKED HERE OR NOT AT ALL. A perfboard is bought before it is
    populated, and by the time somebody has dragged eleven parts into position they have
    already chosen -- so the moment a design first moves onto a board is the only moment
    the answer is still free. Before that there is nothing to size the board against; the
    circuit is what says how much board it needs.

    ANSWERED BY BUILDING THE CIRCUIT ON THE BOARDS (``boardfit.choose_board``): placed,
    routed and checked on the roomy board and on each smaller one, and the suggestion is
    the smallest that builds as well. A board that was tried shows the placement it was
    judged by and says what the trial found; one that was not shows the quick arrangement
    ``placer.suggest_boards`` made of it. Everything is offered, and so is the board the
    user already has -- somebody who has the 7 x 9 in a drawer is not helped by being told
    to buy the 5 x 7. A board that could not take the design at all is shown and greyed,
    because "the 4 x 6 is too small" is the useful half of the answer.
    """

    #: How big each board's picture is. Big enough that the parts on it can be told apart
    #: -- which is the point, since what separates two sizes is how the circuit sits on
    #: them -- and small enough that the usual seven fit on a laptop screen in two rows.
    THUMBNAIL = QSize(180, 180)

    def __init__(
        self,
        suggestions: Sequence[BoardSuggestion],
        current: Board,
        recommended: BoardSuggestion | None,
        parent: QWidget | None = None,
        document: PerfDocument | None = None,
        lookup: FootprintLookup | None = None,
        verdicts: Sequence[BoardVerdict] = (),
        complete: bool = True,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(t("Which board is this going on?"))
        self.setMinimumWidth(640)
        self._suggestions = tuple(suggestions)

        layout = QVBoxLayout(self)
        # One plain line. It was a paragraph on how the suggestion is judged, read by
        # nobody at the moment they want a board; how it is judged is the line's tooltip.
        text = t("We picked the smallest stock board your parts fit on. Pick another if you have one.")
        if not complete:
            text += " " + t(
                "Stopped before every board was tried; the suggestion is the smallest tried."
            )
        blurb = QLabel(text)
        blurb.setWordWrap(True)
        blurb.setToolTip(
            t(
                "Your circuit was placed, wired and checked on a big board and on each "
                "smaller size. The suggested one is the smallest that builds just as well: "
                "every part fits, every connection is made, nothing new to warn about, and "
                "at most {percent}% more wiring work."
            ).format(percent=round((ROUTE_COST_TOLERANCE - 1) * 100))
        )
        theme.tone(blurb, "secondary")
        layout.addWidget(blurb)

        # A PICTURE PER BOARD, with the circuit on it, when there is a document to draw
        # (``boardpreview``): the numbers say a board fits, the picture says HOW -- a
        # packed corner of a big board and a full small one read differently at a glance
        # and identically as percentages. Without a document the rows are words, as they
        # always were, which is what a caller with only suggestions to hand gets.
        pictures = document is not None and lookup is not None
        self.choices = QListWidget()
        if pictures:
            self.choices.setViewMode(QListWidget.ViewMode.IconMode)
            self.choices.setIconSize(self.THUMBNAIL)
            self.choices.setResizeMode(QListWidget.ResizeMode.Adjust)
            self.choices.setMovement(QListWidget.Movement.Static)
            self.choices.setSpacing(8)
            self.choices.setWordWrap(True)
            self.choices.setGridSize(QSize(self.THUMBNAIL.width() + 40, self.THUMBNAIL.height() + 64))
            self.choices.setMinimumHeight(2 * (self.THUMBNAIL.height() + 64) + 24)
        else:
            self.choices.setAlternatingRowColors(True)
        self.choices.itemDoubleClicked.connect(lambda _item: self.accept())
        layout.addWidget(self.choices, 1)

        def picture(board_document: PerfDocument) -> QIcon:
            assert lookup is not None
            return QIcon(render_board(board_document, lookup, self.THUMBNAIL))

        keep_text = t("Keep the board I have  ·  {size}").format(
            size=hole_grid(current.cols, current.rows)
        )
        keep = QListWidgetItem(keep_text.replace("  ·  ", "\n") if pictures else keep_text)
        keep.setData(Qt.ItemDataRole.UserRole, -1)
        if pictures:
            assert document is not None and lookup is not None
            keep.setIcon(
                picture(
                    with_arrangement(
                        document,
                        arrange(current, design_entries(document), document.nets, lookup),
                    )
                )
            )
        self.choices.addItem(keep)

        judged = {verdict.preset: verdict for verdict in verdicts}
        for index, suggestion in enumerate(self._suggestions):
            preset = suggestion.preset
            verdict = judged.get(preset)
            if verdict is not None:
                note = _verdict_note(verdict)
            elif verdicts and not suggestion.fits:
                # Below the board the search stopped at. "Too small" would be the quick
                # layout's claim, and the trials have just shown how much tighter the
                # placer packs than that -- so it says what is actually known.
                note = counted(
                    len(suggestion.arrangement.unplaced),
                    t("not tried · a quick layout had no room for {count} part"),
                    t("not tried · a quick layout had no room for {count} parts"),
                )
            elif suggestion.fits:
                note = t("fits, {percent}% full").format(
                    percent=round(suggestion.fill * 100)
                )
            else:
                note = counted(
                    len(suggestion.arrangement.unplaced),
                    t("too small — {count} part will not fit"),
                    t("too small — {count} parts will not fit"),
                )
            suggested = recommended is not None and suggestion.preset is recommended.preset
            if pictures:
                label = f"{preset.name}\n{hole_grid(preset.cols, preset.rows)} · {note}"
                if suggested:
                    label = "★ " + t("Suggested:  ").strip() + " " + label
            else:
                label = f"{preset.name}  ·  {hole_grid(preset.cols, preset.rows)}  ·  {note}"
                if suggested:
                    label = t("Suggested:  ") + label
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, index)
            item.setToolTip(f"{preset.name}  ·  {hole_grid(preset.cols, preset.rows)}  ·  {note}")
            if pictures:
                assert document is not None
                if verdict is not None and verdict.trial.placed is not None:
                    # The board the verdict is about: the placement it was judged by.
                    item.setIcon(picture(verdict.trial.placed.document))
                else:
                    item.setIcon(
                        picture(
                            with_arrangement(
                                with_board(document, suggestion.board, preset),
                                suggestion.arrangement,
                            )
                        )
                    )
            if (verdict is not None and verdict.kind == "too-small") or (
                verdict is None and not suggestion.fits
            ):
                # Left visible rather than hidden: "the 4 x 6 is too small" is the useful
                # half of the answer, and a list that silently starts at the 6 x 8 looks
                # like the small boards do not exist.
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEnabled)
            self.choices.addItem(item)
            if suggested:
                self.choices.setCurrentItem(item)

        if self.choices.currentRow() < 0:
            self.choices.setCurrentRow(0)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        use = buttons.button(QDialogButtonBox.StandardButton.Ok)
        if use is not None:
            use.setText(t("Use This Board"))
        # The kinds of board no list of stock sizes holds -- a breadboard to try it on first,
        # a stripboard, a piece cut to size -- one press away from the question about which
        # board, which is where somebody looks for them.
        self.other_board = buttons.addButton(
            t("Other Board…"), QDialogButtonBox.ButtonRole.ActionRole
        )
        self.other_board.setToolTip(
            t("A breadboard, a stripboard, or a board of any size: Design the Board.")
        )
        self.other_board.clicked.connect(lambda: self.done(self.OTHER_BOARD))
        layout.addWidget(buttons)
        if pictures:
            self.resize(4 * (self.THUMBNAIL.width() + 40) + 60, 2 * (self.THUMBNAIL.height() + 64) + 160)

    #: What ``exec`` returns when Other Board was pressed: a breadboard, a stripboard or a
    #: size cut by hand, which Board Setup asks about. New Project used to ask it up front.
    OTHER_BOARD = 2

    def chosen(self) -> BoardSuggestion | None:
        """The board to switch to, or None to keep the one the document already has."""
        item = self.choices.currentItem()
        if item is None:
            return None
        index = int(item.data(Qt.ItemDataRole.UserRole))
        if index < 0:
            return None
        return self._suggestions[index]


def _verdict_note(verdict: BoardVerdict) -> str:
    """What a board's trial found, in words, for its row in the board question. Built at
    call time, so it comes out in the language the window was built in; the kinds are
    ``boardfit.VerdictKind`` and every one of them has words here.

    The cost is said as wiring work against the big board, never as a ratio of it: "wiring
    at 108% of the roomy board's cost" asked a newcomer to know that a router prices its
    wires, and what "roomy" was (the newcomer walk)."""
    trial = verdict.trial
    extra = None if verdict.cost_ratio is None else round(verdict.cost_ratio * 100) - 100
    if verdict.kind == "reference":
        return t("the big board the smaller sizes are compared with")
    if verdict.kind == "accepted" and (extra is None or extra <= 0):
        return t("builds just as well, with no more wiring work")
    if verdict.kind == "accepted":
        return t("builds just as well, with {percent}% more wiring work").format(percent=extra)
    if verdict.kind == "dearer":
        return t("harder to wire: {percent}% more wiring work").format(percent=extra)
    if verdict.kind == "new-warnings":
        return t("warns: {rules}").format(
            rules=", ".join(_rule_title(rule) for rule in verdict.new_warnings)
        )
    if verdict.kind == "unrouted":
        return counted(
            trial.unrouted,
            t("{count} connection would not wire"),
            t("{count} connections would not wire"),
        )
    if verdict.kind == "drc-errors":
        return counted(
            trial.drc_errors,
            t("{count} board-check error once wired"),
            t("{count} board-check errors once wired"),
        )
    return counted(
        len(trial.unplaced),
        t("too small — {count} part will not fit"),
        t("too small — {count} parts will not fit"),
    )


def _board_label(board: Board) -> str:
    """The undo step's name for a board put on, by what it is called -- as Board Setup
    named it, so Undo says which board it takes back."""
    points = size_of(board)
    if points is not None and board.type == "breadboard":
        return f"Use a {points}-point breadboard"
    if points is not None:
        return f"Use a {points}-point solderable breadboard"
    return f"Use a {board.cols}x{board.rows} {board.material} board"


def _example_names() -> dict[str, str]:
    """The names the shipped examples carry -- the document's and its boards' -- in the
    window's language. Asked when one is opened, so ``t()`` reads the language chosen."""
    return {
        "Arduino I/O Shield": t("Arduino I/O Shield"),
        "ATmega328 Relay Board": t("ATmega328 Relay Board"),
        "LM317 Adjustable Supply": t("LM317 Adjustable Supply"),
        "One-Transistor Guitar Booster": t("One-Transistor Guitar Booster"),
        "Arduino Nano Relay Driver": t("Arduino Nano Relay Driver"),
        "Arduino Nano LED Heart": t("Arduino Nano LED Heart"),
        "Battery LED Heart (555 + 4017)": t("Battery LED Heart (555 + 4017)"),
        "NE555 Astable": t("NE555 Astable"),
        "NE555 Blinker": t("NE555 Blinker"),
        "Relay Driver and Its Supply": t("Relay Driver and Its Supply"),
        "Relay driver": t("Relay driver"),
        "Supply": t("Supply"),
    }


def _named_in_the_windows_language(document: PerfDocument) -> PerfDocument:
    """An example as opened: its own names said in the window's language.

    An example opens as an untitled copy (``on_open_example``), so what it is called is the
    application's to say, like its card on Home -- and a Turkish window opened the two-board
    example on boards called "Relay driver" and "Supply". The copy carries the translated
    names, so the strip, System, the guide and anything saved from it agree. A name the
    table does not know is kept as it is.
    """
    names = _example_names()

    def said(name: str) -> str:
        return names.get(name, name)

    return dataclasses.replace(
        document,
        meta=dataclasses.replace(document.meta, name=said(document.meta.name)),
        board_name=said(document.board_name),
        boards=tuple(dataclasses.replace(b, name=said(b.name)) for b in document.boards),
    )


def _board_size_name(board: Board) -> str:
    """The stock board's name when the board is one, else its size in holes."""
    preset = _matching_preset(board)
    return preset.name if preset is not None else hole_grid(board.cols, board.rows)


def _matching_preset(board: Board) -> BoardPreset | None:
    """The stocked product this board IS, if it is one -- the build guide's answer too, so
    the board the window names is the one the guide says to take."""
    return matching_preset(board)


def _preset_features(
    preset: BoardPreset | None, board: Board
) -> tuple[tuple[EdgeConnector, ...], tuple[MountingHole, ...]] | None:
    """The finger strips and corner holes the chosen product is sold with.

    None when nothing was chosen from the list, which is the signal to leave the board's
    existing features alone and merely resize -- a person who typed a column count did
    not ask for their connectors to be rebuilt.
    """
    if preset is None:
        return None
    return preset_edge_connectors(preset, board), preset_mounting_holes(preset, board)


def window_title(path: Path | None = None, modified: bool = False) -> str:
    """The title bar names the build, the document, and whether it is saved.

    While the version carries a ``.dev`` suffix this is not decoration: pre-release
    builds get screenshotted into bug reports, and a screenshot that does not say which
    build it came from costs a round trip to find out.

    The bullet is the standard unsaved marker, and it is here rather than only in the
    close dialog because by the time the dialog appears the decision is already being
    forced -- the title is where someone notices in time to just press Ctrl+S.
    """
    name = f"Perfboard Studio {__version__}"
    document = f" — {path.name}" if path is not None else f" — {t('untitled')}"
    return f"{'• ' if modified else ''}{name}{document}"


# ---------------------------------------------------------------------------
# Main window
# ---------------------------------------------------------------------------


def assembly_step_for(value: int, maximum: int) -> int | None:
    """What a position on the assembly slider means.

    The slider counts THINGS FITTED, not steps, so its two ends are the two states a
    person actually asks for: 0 is the bare board out of the envelope, and ``maximum`` is
    the finished one. Step *k* is therefore at value *k+1*.

    ``None`` means the finished board — the whole document, nothing picked out, which is
    what the panel shows when nobody has touched the slider.

    Separated from the widget because the arithmetic is where this goes wrong: the first
    version returned ``value - 1`` throughout, so the BARE-BOARD end produced -1, met the
    same "show everything" branch as the finished end, and drew a complete board at the
    position that means nothing has been fitted yet.
    """
    if value >= maximum:
        return None
    return value - 1


def _rule_title(rule: str) -> str:
    """What a DRC rule is called in the findings panel: words, not the rule's id.

    The id -- ``component-body-overlap`` -- is the tool's vocabulary, and it stays in the
    tooltip and the filter; a row read by somebody fixing their board says what is wrong.
    Built at call time so the titles come out in the language the window was built in.
    A rule with no title here is shown by its id, so a new rule is never hidden.
    """
    titles = {
        "component-body-overlap": t("Parts overlap"),
        "component-off-board": t("Part off the board"),
        "component-overhangs-edge": t("Part hangs past the edge"),
        "component-too-tall": t("Part too tall for the case"),
        "conductor-crossing": t("Wires or traces cross"),
        "conductor-off-board": t("Wire or trace off the board"),
        "copper-under-body": t("Copper hidden under a part"),
        "no-copper-on-face": t("Solder where the board has no pads"),
        "rail-without-bridge": t("Rail with no bridge to the board"),
        "solder-gap-needs-spine": t("Gap too wide for plain solder"),
        "copper-at-covered-pin": t("Copper at a pin under its own part"),
        "creepage-clearance": t("Too close for the voltage"),
        "crossing-conductors": t("Two nets in one hole"),
        "current-capacity": t("Too thin for the current"),
        "cut-track-conflict": t("Pin on a cut strip"),
        "duplicate-pin-hole": t("Two pins in one hole"),
        "edge-connector-conflict": t("Pin on an edge finger"),
        "heat-proximity": t("Heat source too close"),
        "joint-under-body": t("Joint under its own part"),
        "jumper-under-body": t("Jumper under a part"),
        "lead-bend-too-long": t("Bent leg too long"),
        "mounting-hole-clearance": t("Too close to a mounting hole"),
        "mounting-hole-conflict": t("Pin on a mounting hole"),
        "no-hole": t("No hole there"),
        "not-on-breadboard": t("Not possible on a breadboard"),
        "wrong-rail": t("Pin on the wrong rail"),
        "pad-lifting-risk": t("Pads may lift"),
        "pin-not-connected": t("Pin connected to nothing"),
        "solder-trace-invalid-path": t("Solder trace skips a hole"),
        "solder-trace-proximity": t("Solder next to another net"),
        "solder-trace-too-long": t("Solder trace too long"),
        "terminal-entry-blocked": t("Screw terminal's wire entry blocked"),
        "terminal-entry-faces-in": t("Screw terminal faces inward"),
        "under-module": t("Part under a module"),
        "usb-socket-blocked": t("USB socket blocked"),
        "superseded-footprint": t("Older package"),
        "unknown-footprint": t("Unknown package"),
        "wire-over-joint": t("Bare wire on a joint"),
        "wire-too-thick-for-hole": t("Wire too thick for the hole"),
    }
    return titles.get(rule, rule)


def _erc_title(rule: str) -> str:
    """The same, for a rule about the circuit (``erc.RULES``, held to this by a test)."""
    titles = {
        "supply-unconnected": t("Power pin not connected"),
        "supply-on-wrong-net": t("Power pin on the wrong net"),
        "polarity-reversed": t("Part drawn backwards"),
        "pin-not-on-part": t("Net names a missing pin"),
        "no-power-entry": t("Nothing brings power in"),
        "supply-pin-open": t("One power pin left open"),
        "nc-pin-connected": t("“No connect” pin wired"),
        "single-pin-net": t("Net with only one pin"),
        "part-unconnected": t("Part connected to nothing"),
        "part-not-defined": t("Net names a part that isn't there"),
        "value-missing": t("Part with no value"),
        "led-no-resistor": t("LED with no resistor"),
        "no-pull-up": t("Data wire with no pull-up"),
        "i2c-pins": t("I2C on the wrong pins"),
        "i2c-same-address": t("Same I2C address"),
        "signal-too-high": t("Signal too high for the controller"),
        "signal-too-high-for-part": t("Signal too high for the part"),
        "part-not-joined": t("Part the controller cannot use yet"),
        "pin-holds-it-off": t("Part held off by an open pin"),
        "pin-roles-incomplete": t("Pin roles don't fit the package"),
    }
    return titles.get(rule, rule)


def shown_finding(text: str) -> str:
    """A finding as the window shows it: the engine's " -- " set as the dash it stands
    for. Only here, where it is read -- the engine's text, which goldens compare and MCP
    prints, and ``engine_text``'s keys stay as they are."""
    return text.replace(" -- ", " — ")


def stray_copper(lvs: LvsResult) -> int:
    """Islands of copper joined to no pin (LVS ``floating-conductor``): a run or a wire left
    on empty holes. Counted as a warning on the drawer's bar and the Checks step -- listed
    only in the tree's last group, a board with stray solder on it read "Matches the
    circuit: 7 of 7 nets" and "No problems"."""
    return sum(1 for issue in lvs.issues if issue.kind == "floating-conductor")


def _lvs_title(kind: str) -> str:
    """The same, for an LVS finding's kind."""
    titles = {
        "open": t("Broken: a net in pieces"),
        "short": t("Short circuit: two nets touch"),
        "floating-conductor": t("Copper joined to no pin"),
        "unplaced-component": t("Part not on the board"),
        "unknown-footprint": t("Unknown package"),
        "unrouted-net": t("Net not wired yet"),
    }
    return titles.get(kind, kind)


#: The circuit check's rules that are the drawing not finished yet rather than a mistake
#: in it: a pin connected to nothing, a part with nothing but its supply, and a value not typed
#: in. Work left while the circuit is drawn (``MainWindow._erc_shown``), and a problem once
#: somebody goes on without it.
JOIN_RULES = frozenset({"part-unconnected", "supply-unconnected", "supply-pin-open"})
STILL_TO_DO_RULES = JOIN_RULES | {"part-not-joined", "value-missing"}


def pins_in_short(names: Sequence[str]) -> str:
    """Four pins or more in a menu's line: a range where they are one, or else each by name, as
    far as they fit."""
    stem = names[0].rstrip("0123456789")
    first = names[0][len(stem):]
    if first and list(names) == [f"{stem}{int(first) + k}" for k in range(len(names))]:
        return f"{names[0]} … {names[-1]}"
    return ", ".join(names) if len(names) <= 6 else f"{', '.join(names[:5])}, …"


def refs_to_join(erc: Sequence[ErcFinding]) -> tuple[str, ...]:
    """The parts with a pin connected to nothing, each once, in the check's order."""
    return tuple(dict.fromkeys(ref for f in erc if f.rule in JOIN_RULES for ref in f.refs))


def first_empty_board(document: PerfDocument) -> BoardId | None:
    """The first board of a system with no part on it, or None: a single board with
    nothing on it is the Place step's own news, and is not this."""
    ids = board_ids(document)
    if len(ids) < 2:
        return None
    return next((b for b in ids if not board_document(document, b).components), None)


def facts_from(
    document: PerfDocument,
    *,
    erc: tuple[ErcFinding, ...],
    erc_shown: tuple[ErcFinding, ...],
    violations: tuple[DrcViolation, ...],
    unrouted: int,
    lvs: LvsResult | None,
    wiring: Sequence[WiringNote],
    board_chosen: bool,
    circuit_left: bool,
    untitled: bool,
    guide_showing: bool = False,
    guide_opened: bool = False,
    save_declined: bool = False,
    problems_showing: bool = False,
) -> WorkflowFacts:
    """What the step bar is measured against, from the checks' answers and what the
    window knows that no check does. One function for the window (``workflow_facts``) and
    for the board Home offers to continue (``file_facts``), so the two cannot say
    different steps about one board.

    On a system it is EVERY board's: the bar said the first board's size and the board in
    front's connections and findings, so a system whose second board had nothing wired
    read "all wired" from the first.
    """
    board = document.board
    preset = _matching_preset(board)
    grid = hole_grid(board.cols, board.rows)
    label = f"{preset.name} · {grid}" if preset is not None else grid
    ids = board_ids(document)
    if len(ids) > 1:
        sizes: set[str] = set()
        for board_id in ids:
            sizes.add(_board_size_name(board_document(document, board_id).board))
        label = counted(len(ids), t("{count} board"), t("{count} boards"))
        if len(sizes) == 1:
            label = f"{label} · {next(iter(sizes))}"
    problems = lvs.summary.opens + lvs.summary.shorts if lvs is not None else 0
    empty = first_empty_board(document)
    return WorkflowFacts(
        parts_off_board=len(document.parts),
        # On ANY board: a part on the second board is placed, and "7 not on the board
        # yet" must not count it.
        parts_on_board=len(every_component(document)),
        nets=sum(1 for net in document.nets if len(net.nodes) >= 2),
        board_label=label,
        board_chosen=board_chosen,
        unrouted=unrouted,
        drc_errors=sum(1 for v in violations if v.severity == "error"),
        # Not a check the guide makes at the bench: the Check step says what is wrong.
        drc_warnings=sum(
            1 for v in violations
            if v.severity == "warning" and not is_bench_check(v)
        ),
        drc_unwired=sum(1 for v in violations if v.rule in UNWIRED_RULES),
        lvs_problems=problems,
        stray_copper=stray_copper(lvs) if lvs is not None else 0,
        erc_errors=sum(1 for f in erc_shown if f.severity == "error"),
        erc_warnings=sum(1 for f in erc_shown if f.severity == "warning"),
        lvs_shorts=lvs.summary.shorts if lvs is not None else 0,
        shorts_wait_for_wiring=is_stripboard(board),
        guide_showing=guide_showing,
        guide_opened=guide_opened,
        save_declined=save_declined,
        untitled=untitled,
        solderless_breadboard=is_breadboard(board),
        problems_showing=problems_showing,
        empty_board=(
            board_title(document, empty, current_language()) if empty is not None else ""
        ),
        wiring_to_review=len({cid for note in wiring for cid in note.conductor_ids}),
        valueless=tuple(ref for f in erc if f.rule == "value-missing" for ref in f.refs),
        to_join=refs_to_join(erc),
        circuit_left=circuit_left,
    )


def file_facts(document: PerfDocument, lookup: FootprintLookup) -> WorkflowFacts:
    """The step bar's facts for a document as the window has them the moment it opens it
    from its file -- no board chosen, no guide opened, nothing declined yet -- worked out
    without opening it: where the board Home offers to continue stands
    (``MainWindow._last_board``).

    The checks ``_redraw_for`` runs, on the same documents: ERC and LVS on the whole
    system, DRC and the ratsnest on every board (``_every_boards_checks``), and the wiring
    notes on the board a file opens on, its first.
    ``test_home_says_the_steps_the_window_says_once_it_is_open`` holds the two to one
    answer, on a single board, a system, a stripboard and a breadboard.
    """
    erc = run_erc(document, lookup)
    ids = board_ids(document)
    violations: list[DrcViolation] = []
    unrouted = 0
    for board_id in ids:
        seen = board_document(document, board_id)
        violations.extend(run_drc(seen, lookup))
        unrouted += summarize(ratsnest(seen, lookup)).links
    # Just opened, nobody has gone on from the circuit: while no part is on a board it is
    # still being drawn, and what is left to join is work, not a fault (``_erc_shown``).
    being_drawn = not every_component(document)
    return facts_from(
        document,
        erc=erc,
        erc_shown=(
            tuple(f for f in erc if f.rule not in STILL_TO_DO_RULES) if being_drawn else erc
        ),
        violations=tuple(violations),
        unrouted=unrouted,
        lvs=run_lvs(document, lookup),
        wiring=wiring_notes(wiring_stats(board_document(document, ids[0]), lookup)),
        board_chosen=False,
        circuit_left=False,
        untitled=False,
    )


#: The packages a value of each kind is fitted on, for a value typed in the Library's
#: search to become the value of the part placed from it (``MainWindow._typed_value_for``).
#: Within ``erc.VALUE_ARCHETYPES``: a part whose value is the part.
TYPED_VALUE_PACKAGES: dict[str, frozenset[str]] = {
    "capacitor": frozenset({"radial-electrolytic", "disc-ceramic", "box-film"}),
    "resistor": frozenset({"axial-cylinder", "axial-upright", "potentiometer"}),
    "inductor": frozenset({"axial-cylinder", "axial-upright"}),
}


def _severity_word(severity: str) -> str:
    return t("error") if severity == "error" else t("warning")


def _step_line(step: GuideStep, language: GuideLanguage) -> str:
    """A step as the guide panel and the 3D caption say it: what goes in, then where.

    A part is its own title -- "R1 240 — J21 → J18, 3 holes apart" -- and a connection adds
    what it is made of, which its title leaves to the tag beside it in the exported guide:
    "GND · bare wire — C14 → B10". Both come from a guide built in the window's language
    (``current_guide``), so the panel translates nothing of its own. It used to, from a copy
    of the engine's wording kept in the interface catalogue, when the guide could only be
    English.
    """
    if isinstance(step, PartStep):
        # A part fitted from underneath says so on its row, as a wire laid there says
        # what it is: the one fact that changes which way up the board is held.
        if step.side == "bottom":
            return f"{step.title} · {t('solder side')}"
        return step.title
    return f"{step.net_name} · {conductor_word(step.conductor_kind, language)} — {step.span}"


def _check_row(checkpoint: Checkpoint) -> QTreeWidgetItem:
    """A check in the guide panel, marked as a measurement: an ohm sign in the accent
    colour, in bold when it must pass before power goes on (``Checkpoint.blocking``). How
    to make it and what to expect are one hover away, and where the probes go is shown on
    the board when it is picked.

    It was a green tick, which said "passed" over a check nobody had made yet -- the mark
    and the colour the status bar gives a clean board. Chosen from candidates rendered side
    by side: a dimmed one read as optional, and a tick box as one more step to tick.
    """
    row = QTreeWidgetItem([f"Ω {checkpoint.title}"])
    row.setForeground(0, QColor(theme.colour("accent")))
    if checkpoint.blocking:
        font = row.font(0)
        font.setBold(True)
        row.setFont(0, font)
    row.setToolTip(0, f"{checkpoint.instruction}\n{checkpoint.expected}")
    row.setData(0, ROLE_HOLES, checkpoint.holes)
    return row


def vtk_paints_on_screen(platform: str, qt_version: str) -> bool:
    """Whether the 3D panel may keep ``WA_PaintOnScreen``, which VTK's widget sets for itself.

    NOT ON macOS FROM Qt 6.10. There every ``Render()`` of a paint-on-screen widget posts a
    fresh expose, the widget's ``paintEvent`` renders again, and the event loop never gets
    a turn: the window stops answering the moment the 3D panel opens. Measured on a bare
    ``QVTKRenderWindowInteractor`` with VTK 9.6 and 9.7 -- Qt 6.9 paints once. Turned off
    only where it was measured to hang, because nothing here can see a Mac: every setup
    that has always drawn the panel keeps drawing it exactly as before.
    """
    if platform != "darwin":
        return True
    major, minor = (int(piece) for piece in qt_version.split(".")[:2])
    return (major, minor) < (6, 10)


class _StepLabel(updater.ElidingLabel):
    """The step the 3D view is showing: as wide as its words where there is room, and
    ending in an ellipsis where there is not, with the whole line in its tip.

    A QLabel's minimum is its whole text. "9/40 · U1 L7805 -- P7 → R7, 3 pins with pin 1"
    beside the guide at a third of the window held its full width, and the slider whose
    stretch was the rest got nothing but its handle (reach, from the README shots)."""

    #: What the label keeps however narrow the row: the step's number and a word of it.
    LEAST = 160

    def __init__(self) -> None:
        super().__init__()
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(self.LEAST)

    def setText(self, text: str) -> None:
        super().setText(text)
        self.setToolTip(text)
        self.updateGeometry()

    def sizeHint(self) -> QSize:
        """The whole line, so the row gives it its words when it has the room."""
        return QSize(self.fontMetrics().horizontalAdvance(self.text()) + 4, super().sizeHint().height())

    def minimumSizeHint(self) -> QSize:
        return QSize(self.LEAST, super().minimumSizeHint().height())


class _SideWidths(QObject):
    """Keeps the side panels as wide as they were when the WINDOW is resized, so that the
    views take the room it gained and give up the room it lost.

    Qt shares a window's growth between its docks in proportion: a window opened at 1100 px
    and maximised at 1920 gave the parts list 624 of the new 820 pixels, and the board, which
    is what somebody maximises a window for, 117.

    A width is noted when a panel is resized and the window was not, which is a separator
    dragged or a layout applied. By the time a resize event reaches the window its layout has
    already shared the room out, so the width to keep cannot be asked for then.
    """

    #: What a view is left with on a window too narrow for the panels at their widths.
    VIEW_LEAST = 320

    def __init__(
        self, window: QMainWindow, docks: Sequence[QDockWidget], views: Sequence[QDockWidget]
    ) -> None:
        super().__init__(window)
        self._window = window
        self._views = tuple(views)
        self._widths: dict[QDockWidget, int] = {}
        self._docks = tuple(docks)
        #: The window's width as the panels were last laid out on it; None before the first.
        self._at: int | None = None
        for dock in docks:
            dock.installEventFilter(self)

    def start(self) -> None:
        """Begin, on a window that has been laid out."""
        self._at = self._window.width()
        for dock in self._docks:
            self._note(dock)

    def _shown(self, dock: QDockWidget) -> bool:
        """In the window and in front of its tab group: one behind keeps a stale width."""
        return not dock.isFloating() and not dock.visibleRegion().isEmpty()

    def _note(self, dock: QDockWidget) -> None:
        if self._shown(dock):
            for other in self._window.tabifiedDockWidgets(dock):
                self._widths.pop(other, None)
            self._widths[dock] = dock.width()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if (
            event.type() == QEvent.Type.Resize
            and isinstance(watched, QDockWidget)
            and self._at == self._window.width()
        ):
            self._note(watched)
        return False

    def window_resized(self) -> None:
        if self._at is None or self._at == self._window.width():
            return
        held = {dock: wide for dock, wide in self._widths.items() if self._shown(dock)}
        # One view to a column: two of them, one over the other, are as wide as each other.
        views = {
            dock.x(): dock for dock in self._views if self._shown(dock)
            and not any(
                dock.x() < side.x() + side.width() and side.x() < dock.x() + dock.width()
                for side in held
            )
        }
        if held and views:
            # ``resizeDocks`` moves only the docks it is given, so it is given the whole row.
            room = sum(dock.width() for dock in (*held, *views.values())) - sum(held.values())
            shown = sum(dock.width() for dock in views.values())
            row = dict(held)
            for dock in views.values():
                row[dock] = max(self.VIEW_LEAST, room * dock.width() // max(1, shown))
            self._window.resizeDocks(list(row), list(row.values()), Qt.Orientation.Horizontal)
            layout = self._window.layout()
            if layout is not None:
                layout.activate()
        self._at = self._window.width()


def _word_beside(button: QToolButton, on: bool) -> None:
    """``button`` as its picture and its word, or as its picture alone."""
    button.setToolButtonStyle(
        Qt.ToolButtonStyle.ToolButtonTextBesideIcon
        if on
        else Qt.ToolButtonStyle.ToolButtonIconOnly
    )


def _gone_when_narrow(button: QToolButton, narrow: bool) -> None:
    button.setVisible(not narrow)


class _SheetHint(FloatingBar):
    """A line said over the sheet in its top right corner, its words wrapping to the room
    right of the sheet's own tools rather than covering them: beside the 3D view the sheet
    is a third of the window."""

    #: The words' widest, and what is kept for the tools down the sheet's left edge and
    #: for this bar's own buttons.
    WIDEST = 480
    KEPT = 280

    def __init__(self, host: QWidget, words: QLabel) -> None:
        super().__init__(host, Qt.Corner.TopRightCorner, vertical=False, name="sheetArrangeHint")
        self.words = words
        self.add_widget(words)

    def place(self) -> None:
        host = self.parentWidget()
        if host is not None:
            self.words.setMaximumWidth(max(160, min(self.WIDEST, host.width() - self.KEPT)))
        super().place()


class _FrameOnFirstSize(QObject):
    """Frames the 3D panel once, when its render window first has a size to frame it in.

    ``view3d.apply_default_camera`` fits the board to the viewport's own shape, and the
    panel is built before Qt has laid it out -- so the camera ``build_renderer`` sets is only
    a rough one. The first resize is when the shape exists. An event filter sees it BEFORE
    the widget's own handler has handed the size to VTK, so the framing is queued behind it.
    """

    def __init__(self, widget: QWidget, frame: Callable[[], None]) -> None:
        super().__init__(widget)
        self._frame = frame
        widget.installEventFilter(self)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if (
            event.type() == QEvent.Type.Resize
            and isinstance(watched, QWidget)
            and watched.width() > 1
            and watched.height() > 1
        ):
            watched.removeEventFilter(self)
            QTimer.singleShot(0, self, self._frame)
        return False


class _KeyWatcher(QObject):
    """Asks ``first`` when the key of one of ``actions`` is pressed, before the action hears
    of it; True from it and the action never does."""

    def __init__(
        self, parent: QObject, actions: Sequence[QAction], first: Callable[[QAction], bool]
    ) -> None:
        super().__init__(parent)
        self._first = first
        for action in actions:
            action.installEventFilter(self)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        return (
            event.type() == QEvent.Type.Shortcut
            and isinstance(watched, QAction)
            and self._first(watched)
        )


class _ColumnShare(QObject):
    """Keeps a tree's first column to ``most`` px and to less than half of a narrow tree, so
    the second is not pushed out of it, but to no less than ``least``: a name is read first."""

    def __init__(self, tree: QTreeWidget, least: int, most: int) -> None:
        super().__init__(tree)
        self._tree = tree
        self._least = least
        self._most = most
        self._width = 0
        tree.viewport().installEventFilter(self)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Resize:
            now = self._tree.columnWidth(0)
            if self._width in (0, now):  # not a width somebody dragged it to
                share = self._tree.viewport().width() * 45 // 100
                self._width = max(self._least, min(self._most, share))
                self._tree.setColumnWidth(0, self._width)
        return False


class _BesideOrBelow(QObject):
    """The problems list's explanation: beside the list, and in a drawer under ``NARROW`` px
    put away, with a finding's fix buttons below the list.

    In a narrow window the pane left the list 150 px, where neither column could be read. A
    row's tooltip says all that the pane does, and the list has the whole width."""

    NARROW = 560

    def __init__(
        self, panel: QWidget, row: QBoxLayout, side: QWidget, explanation: QWidget
    ) -> None:
        super().__init__(panel)
        self._panel = panel
        self._row = row
        self._side = side
        self._explanation = explanation
        panel.installEventFilter(self)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Resize:
            narrow = self._panel.width() < self.NARROW
            if narrow != self._explanation.isHidden():
                self._explanation.setHidden(narrow)
                self._row.setDirection(
                    QBoxLayout.Direction.TopToBottom if narrow
                    else QBoxLayout.Direction.LeftToRight
                )
                self._row.setStretchFactor(self._side, 0 if narrow else 2)
        return False


class _LeaveWatcher(QObject):
    """Calls ``left`` when the pointer leaves ``widget``: the one thing a tree view has no
    signal for, and what puts the drawer's hovered finding back to the picked one."""

    def __init__(self, widget: QWidget, left: Callable[[], None]) -> None:
        super().__init__(widget)
        self._left = left
        widget.installEventFilter(self)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Leave:
            self._left()
        return False


#: What each drawing tool lays, in a line, under its name in the pill beside its button
#: on the rail. Functions, so ``t`` is asked once the language is chosen rather than at
#: import.
TOOL_NOTES: dict[str, Callable[[], str]] = {
    "solder-trace": lambda: t("Solder flowed pad to pad, joined at every pad"),
    "solder-trace-wired": lambda: t("Solder over a tinned wire, for current"),
    "bare-wire": lambda: t("Tinned wire on the solder side; cannot cross copper"),
    "insulated-wire": lambda: t("Sleeved wire; may cross other copper"),
    "top-jumper": lambda: t("On the component side, over the parts"),
}

#: What a tool lays, said once over the board the first time it is armed in a session:
#: the rail's pictures and the list's one line are not the whole difference between a
#: wire and a run of solder, and the moment a tool is picked is when it matters.
#: ``connect`` lays nothing, and says so -- it is the tool most often taken for a wire.
TOOL_INTRODUCTIONS: dict[str, Callable[[], str]] = {
    "solder-trace": lambda: t(
        "A solder trace is solder flowed from pad to pad, joined at every pad it crosses"
    ),
    "solder-trace-wired": lambda: t(
        "A reinforced solder trace is solder flowed over a tinned wire, for a line that "
        "carries current"
    ),
    "bare-wire": lambda: t(
        "A bare wire is soldered at its two ends on the solder side, and cannot cross "
        "other copper"
    ),
    "insulated-wire": lambda: t(
        "An insulated wire is soldered only at its two ends, and its sleeve lets it cross "
        "other copper"
    ),
    "top-jumper": lambda: t(
        "A jumper is an insulated wire on the component side, over the parts"
    ),
    "connect": lambda: t(
        "Connect puts two pins on one net and lays no copper: wiring them comes later"
    ),
}


class SchematicExportDialog(QDialog):
    """Page frame (Auto / A4 / A3) and optional engineering title block for schematic export."""

    def __init__(self, default_title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        from datetime import date

        self.setWindowTitle(t("Export Schematic"))
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.page_combo = QComboBox()
        self.page_combo.addItem(t("Auto (fit drawing)"), "auto")
        self.page_combo.addItem("A4 (297 × 210 mm)", "A4")
        self.page_combo.addItem("A3 (420 × 297 mm)", "A3")
        form.addRow(t("Page size"), self.page_combo)

        self.include_block = QCheckBox(t("Include title block"))
        form.addRow("", self.include_block)

        self.title_edit = QLineEdit(default_title)
        # The drawing's own revision, and nothing of the program that drew it.
        self.revision_edit = QLineEdit("1")
        self.date_edit = QLineEdit(date.today().isoformat())
        self.sheet_edit = QLineEdit("1 / 1")
        form.addRow(t("Title"), self.title_edit)
        form.addRow(t("Revision"), self.revision_edit)
        form.addRow(t("Date"), self.date_edit)
        form.addRow(t("Sheet"), self.sheet_edit)
        layout.addLayout(form)

        self._block_fields = (
            self.title_edit,
            self.revision_edit,
            self.date_edit,
            self.sheet_edit,
        )
        self.include_block.toggled.connect(self._sync_block_fields)
        self.page_combo.currentIndexChanged.connect(self._on_page_changed)
        self._block_touched = False
        self.include_block.clicked.connect(lambda: setattr(self, "_block_touched", True))
        self._sync_block_fields(False)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel, parent=self
        )
        export_btn = buttons.addButton(t("Export…"), QDialogButtonBox.ButtonRole.AcceptRole)
        export_btn.setDefault(True)
        theme.variant(export_btn, "primary")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _on_page_changed(self) -> None:
        if not self._block_touched:
            self.include_block.setChecked(self.page_size() != "auto")

    def _sync_block_fields(self, on: bool) -> None:
        for field in self._block_fields:
            field.setEnabled(on)

    def page_size(self) -> SheetPageSize:
        return cast(SheetPageSize, self.page_combo.currentData())

    def title_block(self) -> TitleBlock | None:
        if not self.include_block.isChecked():
            return None
        return TitleBlock(
            title=self.title_edit.text().strip(),
            revision=self.revision_edit.text().strip(),
            date=self.date_edit.text().strip(),
            sheet=self.sheet_edit.text().strip() or "1 / 1",
        )


def _export_schematic_options_default(
    parent: QWidget, default_title: str
) -> tuple[SheetPageSize, TitleBlock | None] | None:
    dialog = SchematicExportDialog(default_title, parent)
    if _answer(dialog) != QDialog.DialogCode.Accepted:
        return None
    return dialog.page_size(), dialog.title_block()


__all__ = [
    "PINS_ALIGNMENT",
    "MainWindow",
    "_load_str_list",
    "_save_str_list",
    "catalog_leaf",
    "count_group",
    "populate_part_tree",
]


def _answer(dialog: QDialog) -> int:
    """``dialog.exec()``, for a dialog asked once. The window is its parent, so it would
    otherwise live as long as the window does, every one ever opened. What was chosen in it
    can still be read: it goes when the event loop has the turn again, not here."""
    try:
        return dialog.exec()
    finally:
        dialog.deleteLater()


def _freed_when_closed(menu: QMenu) -> QMenu:
    """``menu``, about to be shown, to be deleted once it closes. The window is its parent,
    so every right-click otherwise left one behind, its actions' closures with it. Set where
    a menu is shown and not where it is built: a menu that is only read is never closed."""
    menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    return menu


class MainWindow(DrcPanelMixin, Viewport3DMixin, LibraryPanelMixin, QMainWindow):
    #: Where the selection was last made, so Properties describes that one
    #: (``_current_selection``).
    _selection_from: Literal["board", "sheet", "nets"]

    def __init__(
        self, document: PerfDocument, path: Path | None = None, *, defer_properties: bool = False
    ) -> None:
        super().__init__()
        # Before any field is made: a widget takes its locale when it is created. And the
        # window's OWN locale too: it was made, under the machine's, before this line ran,
        # and every field in it inherits the window's -- so on a Turkish Windows every
        # field still wrote "0,00 mm" while a box made anywhere else wrote "0.00".
        use_one_number_format()
        self.setLocale(QLocale())
        self.lookup = footprint_lookup()
        self.side: BoardSide = "top"
        self.current_path = path
        #: Properties filled after the window is up rather than while it is built
        #: (``_fill_properties``); until the end of this method, not even on demand.
        self._defer_properties = defer_properties
        self._constructing = True
        self.bus = self._new_bus(document)
        self._unsubscribe: Any = None
        self._last_drc_ms = 0.0
        self._last_erc: tuple[ErcFinding, ...] = ()
        self._last_violations: tuple[DrcViolation, ...] = ()
        self._last_wiring: tuple[WiringNote, ...] = ()
        #: The engine's count of the shown board's wiring (``wiringstats``), from the last
        #: change; None before the first.
        self._last_wiring_stats: WiringStats | None = None
        #: The board's copper before the last Auto-wire or Redo Wiring (Compare With Before).
        self._wiring_before: tuple[Conductor, ...] | None = None
        self._last_lvs: LvsResult | None = None
        self._last_ratsnest: tuple[NetRatsnest, ...] = ()
        self._vtk_renderer: Any = None
        #: The 3D camera swinging to the standard view -- see ``on_reset_3d_camera``.
        self._camera_motion: QVariantAnimation | None = None
        self._vtk_style: Any = None
        self.vtk_widget: Any = None
        #: Which part or conductor each solid in the 3D view belongs to, rebuilt with the
        #: actors, and what the selection tint has changed and must give back
        #: (``view3d.show_selection``).
        self._3d_owners: dict[Any, view3d.ActorOwner] = {}
        self._3d_tinted: dict[Any, Any] = {}
        self._3d_dimmed: dict[Any, tuple[tuple[float, float, float], float, float]] = {}
        self._3d_trace_marks: list[Any] = []
        #: The steps ticked off on a board that has no file yet, kept until it has one.
        self._unsaved_progress: set[str] = set()
        #: The document changed while the 3D panel was hidden, so it needs re-actoring
        #: before it is shown again.
        self._3d_stale = False
        #: The same, for the build-guide panel: building a guide runs DRC and LVS, which
        #: is not worth paying for to fill a panel nobody has open.
        self._guide_stale = True
        #: And for the schematic sheet. Drawing one is cheap next to a guide, but it
        #: rebuilds a whole QGraphicsScene, and a closed panel should cost nothing on
        #: every keystroke for the same reason the other two do not.
        self._schematic_stale = True
        #: And for the Part List, filled only while its tab is in front. Kept from the
        #: dock's own visibilityChanged, the one notice a tab behind Nets gets when it is
        #: clicked: ``isVisible`` reads True for a dock stacked behind another.
        self._part_list_stale = True
        self._part_list_showing = False
        #: What is selected ON THE SHEET, which is not always something the board can
        #: select: a part in the design has no board item to click. Held here rather than
        #: in the panel so that a redraw -- which throws the whole scene away -- cannot
        #: lose it.
        self._schematic_ref: str | None = None
        #: Custom parts described in this window but not yet placed. Everything already ON
        #: the board is derived from the document instead (``custom_footprints``), because
        #: the id carries the definition and a saved board therefore needs nothing
        #: remembered for it.
        self._described_here: dict[str, Footprint] = {}
        #: The pin names typed for a part described here, given again whenever it is picked.
        self._described_names: dict[str, PinNames] = {}
        #: The value the catalog put in the value box, so picking a bare package afterwards
        #: can take it back out -- and leave alone a value the user typed.
        self._catalog_value = ""
        #: Assembly playback. The slider and its friends do not exist until the 3D panel
        #: is first opened, so everything that reads them checks for None first.
        self.assembly_slider: Any = None
        self._assembly_doc: PerfDocument | None = None
        self._assembly_guide: Guide | None = None
        self._assembly_cached: tuple[GuideStep, ...] = ()
        #: Advanced by "Try Another Arrangement". Held on the window rather than passed
        #: in, so pressing it repeatedly keeps exploring instead of re-running the same
        #: search and reporting the same answer.
        self._place_seed = 0
        #: What the last Rearrange found, for as long as the board is the one it was found
        #: for (``arrangements.Offer``): pressing Rearrange again on that board shows the
        #: same cards at once rather than searching again.
        self._arrangements: Offer | None = None
        #: True while the board shows an arrangement it does not have yet.
        self._arrangement_previewing = False
        #: Nets whose copper was laid out for a position a part has since left. See
        #: _track_moved_nets for why this is remembered rather than detected.
        self._nets_from_old_layout: set[NetId] = set()
        #: What the last Auto-wire could not do, and the document it was said of: a group
        #: in the Problems drawer until the board changes (``_add_not_wired``). Each row is
        #: (what, where, its net).
        self._not_wired: tuple[
            PerfDocument | None, tuple[tuple[str, tuple[HoleCoord, ...], NetId | None], ...]
        ] = (None, ())
        #: The nets the last Auto-wire wired mostly off the face they prefer, and the
        #: document that was said of (``autoroute.face_notes``): information in the
        #: Problems drawer until the board changes, never a problem and never counted.
        self._face_notes: tuple[PerfDocument | None, tuple[FaceNote, ...]] = (None, ())
        #: Which primitive the router should reach for first. See router.RoutingStyle, and
        #: StylePreference for the extra "best" value that measures rather than assumes.
        self._routing_style: StylePreference = "balanced"
        #: Whether the router lays its wires along the grid (router.WirePath). On here and
        #: Default wire shape in the window: along the grid (keeps stacking low on dense
        #: boards); Straight (0 bends) and Single L-bend (max 1 bend, no zigzags for stiff
        #: wire) are one click away in Properties and Wiring > Wire Shape.
        self._wire_path: WirePath = "grid"
        self._bom_dialog: BomSummaryDialog | None = None
        self._simulation_window: SimulationWindow | None = None
        self._history_dialog: HistoryDialog | None = None
        self._3d_xray = False
        self._3d_ceiling = _stored_bool(app_settings(), "view/3dCeiling", True)
        self._net_spotlight = _stored_bool(app_settings(), "view/netSpotlight", False)
        self._armed_catalog_id: str | None = None
        self._lib_favorites: list[str] = _load_str_list(app_settings(), "library/favorites")
        self._lib_recent: list[str] = _load_str_list(app_settings(), "library/recent")
        self._user_snippets: list[CircuitSnippet] = load_user_snippets(app_settings())
        #: Wire on Both Faces (router.RouterFaces "both"): every net may lay copper on the
        #: component side. Off by default, which is the engine's default and every golden
        #: route's -- one face is what most builders mean, and a net that wants the other
        #: one says so itself (its Face).
        self._both_faces = False
        #: What a trace does where it meets something it may not cross (router.CrossingPolicy).
        #: The engine's default, "hop": a short jumper over the obstacle.
        self._crossing_policy: CrossingPolicy = "hop"
        #: The hole under the pointer, kept because Paste lands there. Starts off the
        #: board on purpose: before the pointer has been over the board at all there is
        #: no such hole, and (0, 0) would be a lie that pasted a block into A1.
        self._hovered_hole = HoleCoord(-1, -1)
        #: The document as it last passed through the file: written by a save, filled by
        #: a load. What lets the file watcher tell somebody else's write from our own.
        self._disk_text: str | None = None
        #: Crash recovery. Built here and STARTED FROM ``main()``, the same discipline the
        #: update check follows and for a related reason: a suite that builds a great many
        #: windows has no business leaving a great many files in the user's profile, and a
        #: constructor that wrote to disk would make every test that opens a window a test
        #: that writes one. ``test_building_a_window_saves_nothing`` is what holds it.
        #: Edits come in bursts -- an arrow key held down is a move every keyboard repeat --
        #: and re-actoring the 3D board costs about a third of a second on atmega328-relay,
        #: so the panel follows the LAST edit of a burst rather than lagging behind every
        #: one. Only edits wait: a toggle, the slider or a flip still redraws at once.
        self._3d_refresh_timer = QTimer(self)
        self._3d_refresh_timer.setSingleShot(True)
        self._3d_refresh_timer.setInterval(self.REFRESH_3D_AFTER_MS)
        self._3d_refresh_timer.timeout.connect(self._refresh_3d)
        # Adaptive check coalescing on very large boards (120+ items or >= 30 ms).
        self._last_checks_ms: float = 0.0
        self._checks_pending: bool = False
        self._checks_timer = QTimer(self)
        self._checks_timer.setSingleShot(True)
        self._checks_timer.timeout.connect(self.flush_pending_checks)
        # Cached signature of schematic inputs so board-only edits skip build_schematic().
        self._last_schematic_sig: tuple[object, ...] | None = None
        self._autosave = Autosave()
        self._autosave_timer = QTimer(self)
        self._autosave_timer.setInterval(AUTOSAVE_INTERVAL_MS)
        self._autosave_timer.timeout.connect(self._on_autosave_tick)
        #: Said once, not every thirty seconds. A window that cannot write its recovery
        #: file has to say so -- silently failing to protect somebody's work is the one
        #: failure this feature cannot have -- but saying so repeatedly would make the
        #: status bar useless for anything else.
        self._autosave_complained = False
        #: Whether autosave may write the document itself, not only a recovery record.
        self._autosave_to_file = _stored_bool(app_settings(), AUTOSAVE_TO_FILE_KEY, True)
        #: Whether the file's last DELIBERATE save has been copied to its .bak yet. Reset
        #: by every real save, so the backup always holds what the user last chose to
        #: keep rather than what autosave last happened to write.
        self._autosave_backed_up = False
        #: True while _run_planner is on the stack. The planner pumps the event loop so
        #: the window can repaint and offer Cancel, which also lets the file watcher and
        #: the close button fire in the middle of it -- see both for what they do then.
        self._planner_running = False
        #: Whether the last planner run was left by its named way out (``_run_planner``'s
        #: ``aside``) rather than finished or cancelled.
        self._planner_took_aside = False
        # PLAN.md §9.3 -- the window notices when the file changes underneath it, so an
        # agent that only writes files is a participant rather than a source of stale
        # screens. See _reload_if_changed for what it does about it.
        self._file_watcher = QFileSystemWatcher(self)
        self._file_watcher.fileChanged.connect(self._on_file_changed)
        self._watch_timer = QTimer(self)
        self._watch_timer.setSingleShot(True)
        self._watch_timer.timeout.connect(self._reload_if_changed)

        #: Set once the user has ever placed a part, in any session. See _refresh_empty_hint.
        self._has_placed_a_part = _stored_bool(app_settings(), HAS_PLACED_KEY, False)
        #: The getting-started tour while one runs (``start_tour``).
        self._tour: Tour | None = None
        #: Whether somebody chose the board this document is on, in this window -- see
        #: ``workflow.WorkflowFacts.board_chosen``. Not stored: a board with parts on it
        #: has been chosen by definition, and one without has been chosen by nobody yet.
        self._board_chosen = False
        #: Whether somebody went on from the Circuit step with a pin connected to nothing or
        #: a value missing -- ``WorkflowFacts.circuit_left``. Cleared once nothing is left
        #: to do, and on a new document.
        self._circuit_left = False
        #: Whether the build guide has been in front on this document, and whether the
        #: Save the last step offered was cancelled -- ``WorkflowFacts.guide_opened`` and
        #: ``save_declined``. Not stored, like ``_board_chosen``.
        self._guide_opened = False
        self._save_declined = False
        #: Each board not in front, as it was last checked for the step bar, with its DRC
        #: findings and connections left to wire (``_every_boards_checks``).
        self._other_boards_checked: dict[
            BoardId, tuple[PerfDocument, tuple[DrcViolation, ...], int]
        ] = {}
        #: The board question's answer for the design it was worked out for, and the
        #: placement the chosen board was judged by -- both keyed on
        #: ``placer.placement_inputs``, so an edit makes them miss rather than go stale.
        self._judged: tuple[PerfDocument, BoardChoice] | None = None
        self._placement_ready: tuple[PerfDocument, DesignPlacement] | None = None

        #: The update check. Built on first use and never in this constructor: the test
        #: suite builds a great many windows and none of them should reach the network.
        #: See ui/updater.py, and consider_checking_for_updates for who starts one.
        self._update_checker: updater.UpdateChecker | None = None
        self._update_release: Release | None = None
        self._update_asked_by_hand = False
        self._downloaded_update: str | None = None
        #: A download is under way: the surfaces offer nothing to press until it ends.
        self._update_busy = False
        #: False once the version was hidden (Hide on the strip): the pill and the Home
        #: card go with it, as the strip does.
        self._update_noticed = False
        #: Install and Restart is closing this window: the unsaved-work question was
        #: already asked, and a second one would be asked of work that was just decided.
        self._closing_for_update = False
        self._notes_dialog: updater.ReleaseNotesDialog | None = None

        #: The document as it last hit disk. Identity comparison against the bus's
        #: current document is what "modified" means here -- see is_modified.
        self._saved_document = document
        #: Whether a saved panel layout was put back, and whether the opening proportions
        #: have been applied yet. Both are about ONE moment: resizeDocks divides the room
        #: the window has, and in the constructor it has none -- so the defaults wait for
        #: showEvent, and stand down entirely when a saved layout arrived first.
        self._restored_layout = False
        self._sized_layout = False
        #: The view panels in front of their OWN tab group. See ``_note_in_front``.
        self._in_front: set[QDockWidget] = set()
        self.setWindowTitle(window_title(path))
        self.resize(1500, 950)
        # The whole application, not this window: a dialog with no parent and a tooltip
        # are themed too. Once per process, however many windows are built.
        theme.apply(cast(QApplication, QApplication.instance()))
        # A board and a netlist both arrive as files, and dragging one onto the window is
        # the first thing anybody tries. See dropEvent.
        self.setAcceptDrops(True)

        self.scene = BoardScene(self.bus.system_document, self.lookup, side=self.side, bus=self.bus)
        self.view = BoardView(self.scene)
        self.scene.moveCommitted.connect(self.on_move_committed)
        self.scene.selectionNetsChanged.connect(self._on_selection_nets_changed)
        self.scene.placementArmed.connect(self._on_placement_armed)
        #: What the conductor being drawn would do wrong, said in the banner ("" for
        #: nothing), and the status hint arming a drawing tool put up, which goes when the
        #: tool does.
        self._draw_problem = ""
        self._draw_hint = ""
        #: What the measuring tool last said: the live span, or where to click.
        self._measured = ""
        #: Where the conductor being drawn has got to ("F1 → F3 · 3 pads · LED_A"), "" for
        #: nothing drawn yet.
        self._draw_progress = ""
        #: The tools that have said what they lay this session (``TOOL_INTRODUCTIONS``),
        #: and what the one armed now is saying until its first click.
        self._tools_introduced: set[str] = set()
        self._tool_intro = ""
        #: The board tool armed at the last look (``_show_board_for_a_tool``), () for none.
        self._tool_in_hand: tuple[object, ...] = ()
        self.scene.drawArmed.connect(self._on_draw_armed)
        self.scene.conductorDrawn.connect(self._on_conductor_drawn)
        self.scene.drawChecked.connect(self._on_draw_checked)
        self.scene.drawnAlready.connect(self._on_drawn_already)
        self.scene.pickCycled.connect(self._on_pick_cycled)
        self.scene.netPinsArmed.connect(self._on_net_pins_armed)
        self.scene.netPinsChanged.connect(self._on_net_pins_changed)
        self.scene.netPinRejected.connect(self._on_net_pin_rejected)
        self.scene.netPinsCommitted.connect(self._on_net_pins_committed)
        self.scene.connectArmed.connect(self._on_connect_armed)
        self.scene.connectProgress.connect(self._on_connect_progress)
        self.scene.pinsConnected.connect(self._on_pins_connected)
        self.scene.hoveredHole.connect(self._on_hovered_hole)
        self.scene.componentPlaced.connect(self._on_component_placed)
        self.scene.componentActivated.connect(self.on_component_properties)
        self.scene.boardNoteActivated.connect(self.on_edit_board_label)
        self.view.contextMenuRequested.connect(self._on_board_context_menu)
        self.view.partDropped.connect(self._on_part_dropped)
        self.view.footprintDropped.connect(self._on_footprint_dropped)
        self.scene.measureArmed.connect(self._on_measure_armed)
        self.scene.measured.connect(self._on_measured)
        self.scene.findingPicked.connect(self._on_finding_picked)
        self.scene.cutArmed.connect(self._on_cut_armed)
        self.scene.cutMade.connect(self._on_cut_made)

        # The 2D editor is the application; the 3D view is a panel you open when you want
        # it. See _build_3d_dock for why that is not just a layout preference.
        #
        # It is wrapped rather than set directly so that the update strip can sit above
        # it: a strip in the layout pushes the board down by its own height when there is
        # news and occupies nothing when there is not, where an overlay would cover the
        # top row of holes and a dialog would land on top of whatever was being routed.
        self.update_bar = updater.UpdateBar(self)
        self.update_bar.downloadRequested.connect(self._on_update_download)
        self.update_bar.notesRequested.connect(self._on_update_notes)
        self.update_bar.revealRequested.connect(self._on_update_reveal)
        self.update_bar.cancelRequested.connect(self._on_update_cancel)
        self.update_bar.closeRequested.connect(self._on_update_closed)
        self.update_bar.dismissed.connect(self._on_update_dismissed)
        self.update_bar.installRequested.connect(self._on_update_install)
        # EVERY VIEW IS A PANEL, INCLUDING THE BOARD. The board was the central widget and
        # the sheet a tab beside it, which made the two of them the one pair in the window
        # that could not be arranged: not side by side, not stacked, not torn off. They are
        # both dock widgets now, like the 3D view and the build guide -- so "board left,
        # sheet right" is a drag rather than a feature, floating one is its title bar's own
        # button, and ``restoreState`` brings back whatever was arrived at. The toolbar
        # carries a button per panel next to 3D, which is the only part of this that has to
        # be discovered rather than tried.
        #
        # QMainWindow surrounds a central widget with docks, so for the panels to have the
        # whole window there must be nothing in the middle. ``_central_hint`` is that
        # nothing: capped to zero while any view is open, and the one screen that says what
        # to press when they are all shut.
        self.setDockNestingEnabled(True)
        self.setCentralWidget(self._build_central_hint())

        # Docks before menus: the View menu offers each dock's own toggleViewAction, so the
        # docks have to exist for the menu to be able to name them.
        self._build_workflow_strip()
        self._build_update_strip()
        self._build_board_dock()
        self._build_schematic_dock()
        self._build_library_dock()
        self._build_nets_dock()
        self._build_part_list_dock()
        self._build_3d_dock()
        self._build_guide_dock()
        self._build_drc_dock()
        self._build_properties_dock()
        self._arrange_docks()
        # Every panel a card on the gutter (theme.card). Not the update strip: it is a bar
        # across the top of the window, not a panel.
        self._side_widths = _SideWidths(
            self, (*self._side_docks(), self.dock_properties), self._view_docks()
        )
        for dock in (*self._view_docks(), *self._side_docks(), self.dock_drc, self.dock_properties):
            theme.card(dock)
            dock.toggleViewAction().toggled.connect(
                lambda opened, dock=dock: self._on_panel_over_home(dock) if opened else None
            )
        for dock in self._view_docks():
            dock.visibilityChanged.connect(
                lambda visible, dock=dock: self._make_room(dock) if visible else None
            )
            # All four open from the start now, so the last one shut can be the 3D view or
            # the guide, whose own handlers did not ask whether anything was left open:
            # the window stood blank without the hint that says how to get a view back.
            dock.visibilityChanged.connect(lambda _visible: self._sync_central_hint())
            # Opened rather than merely uncovered: the switch is checked only by opening.
            dock.toggleViewAction().toggled.connect(
                lambda opened, dock=dock: self._on_view_opened(dock) if opened else None
            )
        # The 3D view and the guide report moving as the board and the sheet do, now that
        # one of them shares the board's group and any of them can be put beside another.
        for dock in (self.dock_3d, self.dock_guide):
            dock.dockLocationChanged.connect(self._on_view_dock_moved)
            dock.topLevelChanged.connect(self._on_view_dock_moved)
        # A side panel dragged into a group, or out of one, loses or regains its title bar.
        for dock in self._side_docks():
            dock.dockLocationChanged.connect(lambda _where: self._sync_dock_titlebars())
            dock.topLevelChanged.connect(lambda _floating: self._sync_dock_titlebars())
        self._build_menu()
        self._build_canvas_tools()
        self._build_inspector()
        self._build_header()
        self._build_status_bar()
        # What F1 and What's This say about each panel and tool (ui/helpcards.py) is hung on
        # the window when somebody first asks: ``_hang_help``.

        self._subscribe_bus()
        self.on_bus_changed(self.bus.system_document, None)
        # Last, and after the first repaint: restoring a toggle drives the scene through
        # the same handler the menu item does, and those handlers expect a window that is
        # already built.
        self._restore_session()

        # A window opened on a path -- from the command line, or from the recent list --
        # watches that file from the start, and remembers what it said. Without the text,
        # the first external write would look like a change and the first save like one
        # too.
        if self.current_path is not None:
            text, _problem = read_document_text(self.current_path)
            self._disk_text = text
            self._watch_current_path()
        self._constructing = False
        if self._defer_properties:
            QTimer.singleShot(0, self, self._fill_properties)
        # Somebody who knew the window before 0.23 is shown what moved, once
        # (``ui/whatsnew.py``); this version is written down as the window closes.
        settings = app_settings()
        self._moved_due = whatsnew.upgraded_from_before(
            settings, (GEOMETRY_KEY, RECENT_FILES_KEY, HAS_PLACED_KEY)
        ) and not _stored_bool(settings, whatsnew.MOVED_SHOWN_KEY, False)
        self.moved_card: whatsnew.MovedCard | None = None
        self._pointer: Spotlight | None = None
        self.toasts = ToastHost(
            self,
            bottom_clearance=self._toast_bottom_clearance,
            right_inset=self._toast_right_inset,
        )
        self.dock_properties.visibilityChanged.connect(
            lambda _visible: self.toasts.reposition(animate=False)
        )

    def _toast_right_inset(self) -> int:
        if (
            hasattr(self, "dock_properties")
            and self.dock_properties.isVisible()
            and not self.dock_properties.isFloating()
            and self.dockWidgetArea(self.dock_properties) == Qt.DockWidgetArea.RightDockWidgetArea
        ):
            return self.dock_properties.width() + 8
        return 0

    def _toast_bottom_clearance(self) -> int:
        clearance = 16
        bar = self.statusBar()
        if bar is not None and bar.isVisible():
            clearance += bar.height()
        if hasattr(self, "problems_bar") and self.problems_bar.isVisible():
            clearance += self.problems_bar.height()
        for name in ("board_view_tools", "sheet_view_tools", "_guide_tools_widget"):
            corner: QWidget | None = getattr(self, name, None)
            if corner is None or not corner.isVisible() or corner.window() is not self:
                continue
            # A panel behind its tab is still "visible" to Qt, parked off the window: the
            # board's bar at y = -571 sent every toast to the top, over the header.
            top = corner.mapTo(self, QPoint(0, 0)).y()
            if 0 <= top < self.height():
                clearance = max(clearance, self.height() - top + 8)
        return clearance

    def _settle_toasts(self) -> None:
        """Put the toasts over the bar of the view that is in front now."""
        self.toasts.reposition()

    def notify(
        self,
        message: str,
        *,
        kind: ToastKind = "info",
        duration_ms: int = 4200,
        action_label: str | None = None,
        action: Callable[[], object] | None = None,
        status_message: str | None = None,
        status_ms: int | None = None,
    ) -> ToastCard:
        """Show a non-blocking floating toast and mirror its message to the status bar."""
        self.statusBar().showMessage(
            status_message if status_message is not None else message,
            duration_ms if status_ms is None else status_ms,
        )
        return self.toasts.show_toast(
            message,
            kind=kind,
            duration_ms=duration_ms,
            action_label=action_label,
            action=action,
        )

    def _undo_from_toast(self) -> Callable[[], None]:
        """A toast's Undo: take back the command the toast reports, and only that one.

        Called as the toast is made, right after the command, so it remembers which
        command that was. A toast stays up for seconds -- longer while the pointer rests
        on it -- and a bare ``bus.undo`` took back whatever was last by the time it was
        clicked: a part nudged after Auto-wire was undone by the button under "Wired 12
        links", and after a Ctrl+Z the button took back a second command. When the
        command is no longer the last one (or the window has opened another file since)
        the button says so and changes nothing; when it is, it goes through ``on_undo``,
        which also says what was taken back.
        """
        bus = self.bus
        document = bus.system_document
        history = bus.history()
        depth = len(history)
        top = history[-1] if history else None
        # Weak: a closure holding the window keeps it alive past close, which is what
        # crashed CI runs at exit.
        window_ref = weakref.ref(self)

        def undo_that() -> None:
            window = window_ref()
            if window is None:
                return
            now = window.bus.history()
            if (
                window.bus is bus
                and bus.system_document is document
                and len(now) == depth
                and top is not None
                and now[-1] == top
            ):
                window.on_undo()
                return
            window.statusBar().showMessage(
                t("That change is no longer the last one, so nothing was undone."), 6000
            )

        return undo_that

    def start_tour(self) -> None:
        """The getting-started tour (ui/tour.py), on the example that is drawn and not built.

        Opened as an untitled copy like any example, so nothing the tour does touches the
        shipped file; if the open is declined (unsaved work kept), there is no tour."""
        walkthrough = next(
            (path for path, _line in example_boards() if path.stem == "ne555-blinker"), None
        )
        if walkthrough is None:
            self.statusBar().showMessage(t("This copy has no examples to tour."), 6000)
            return
        before = self.bus
        self.on_open_example(walkthrough)
        if self.bus is before:
            return
        # The tour's last stop is "the Build Guide is the view in front", so it starts on the
        # sheet the circuit is drawn on, whichever tab the window had forward.
        self.show_schematic()
        if self._tour is not None and self._tour.running:
            self._tour.stop()
        self._tour = Tour(
            self,
            self.workflow_bar.next_button,
            lambda: self.workflow_bar.next_key,
            lambda: self.is_showing(self.dock_guide),
            self._on_tour_stop,
        )
        self._tour.start()

    def _on_tour_stop(self, stop: TourStop) -> None:
        """What a tour stop needs in front: the checks' stop points at the Problems drawer,
        which is folded to its bar until something opens it."""
        if stop.region == "dockDrc":
            self.set_problems_open(True)

    def _hang_help(self) -> ModuleType:
        """Hang every help text on the window (``ui/helpcards.py``) and hand back the module.

        Done when help is asked for -- F1, What's This, the glossary -- rather than as the
        window is built: the texts and the module were 3 to 4 ms of every start, and only
        F1 and What's This ever read them. Hung again on every ask, because a panel built
        when first shown (the Build Guide) has its tools only from then on; it is a few
        hundred setWhatsThis calls, well under a millisecond.
        """
        from . import helpcards

        helpcards.install(self, self._help_action)
        return helpcards

    def _help_action(self, name: str) -> QAction | None:
        """The action a help text is for, by name: ``draw:<kind>`` for a drawing tool, else
        the window's attribute. A name this window does not have answers None."""
        if name.startswith("draw:"):
            return self.act_draw.get(name.removeprefix("draw:"))
        found = getattr(self, name, None)
        return found if isinstance(found, QAction) else None

    # -- bus wiring ----------------------------------------------------------

    def _new_bus(self, document: PerfDocument, example: Path | None = None) -> BoardBus:
        """A bus whose id generator cannot collide with the document's existing ids.

        ``create_id_generator()`` restarts at zero, so on a document loaded from disk with
        conductors already named ``cond-1``.. the very next edit would be refused as a
        duplicate id. Every bus this window makes has to be seeded from the document it is
        given -- see ``commands.create_document_id_generator``.

        ``example`` is the shipped example the document was read from: it has no path of its
        own to save to, but its program lies beside it like any board's.
        """
        self._example_path = example
        # Another document: the wiring before a route on the last one is nothing to
        # compare this one with, and Rearrange's cards are of another board.
        self._wiring_before = None
        if getattr(self, "_simulation_window", None) is not None:
            assert self._simulation_window is not None
            self._simulation_window.start_over(self._board_file)
        if hasattr(self, "arrangement_strip"):
            self.close_arrangements()
            self._arrangements = None
        if hasattr(self, "act_compare_before"):
            self.act_compare_before.setChecked(False)
            self.act_compare_before.setEnabled(False)
        bus = BoardBus(
            document,
            create_standard_registry(),
            CommandContext(next_id=create_document_id_generator(document)),
        )
        # The board somebody last had in front in this file, when it is still one of its
        # boards: every way a file is opened makes its bus here, with its path already set.
        if self.current_path is not None and document.boards:
            remembered = app_settings().value(board_in_front_key(self.current_path))
            if isinstance(remembered, str) and remembered in board_ids(document):
                bus.show(remembered)
        return bus

    def _subscribe_bus(self) -> None:
        """Listen to the current bus, dropping any previous subscription first.

        Opening a document replaces the bus. Without unsubscribing, the abandoned bus keeps
        a live reference to this window and would still be able to repaint it -- so an undo
        on the old stack would redraw the new document's view with the old document.
        """
        if self._unsubscribe is not None:
            self._unsubscribe()
        self._unsubscribe = self.bus.subscribe(self.on_bus_changed)

    # -- 3D dock -------------------------------------------------------------

    # -- the window is panels all the way down ------------------------------
    #
    # THE BOARD IS A PANEL AND SO IS THE SHEET. Everything else in this window could be
    # moved, floated, stacked or closed; the two views the application exists for were the
    # one pair nailed down -- a central widget with a tab beside it. So "board on the left,
    # schematic on the right" was not something a user could ask for, and wanting both at
    # once meant a second window built by a button.
    #
    # Making them docks deletes all of that. Side by side is a drag. A window of its own is
    # the title bar's float button. Tabbed is a drag onto the other one. And none of it has
    # to be remembered by this file, because ``restoreState`` already remembers every dock
    # in the window by ``objectName`` -- which is why the two new ones have theirs.

    #: Qt's own "no maximum", which PySide does not export. The central widget is capped to
    #: zero while any view panel is open, which is how the docks get the whole window; this
    #: is what the cap is lifted back to when they are all shut.
    UNCAPPED = (1 << 24) - 1

    def _build_workflow_strip(self) -> None:
        """The six steps, made before the panels so every refresh finds them; they are laid
        out in the header (``_build_header``) once the menus exist."""
        self.workflow_bar = WorkflowBar(self)
        # Filled once before it is shown, so it is measured with its text in it rather than
        # as an empty row of buttons.
        self.workflow_bar.set_steps(workflow_steps(self.workflow_facts()))
        self.workflow_bar.stepClicked.connect(self.on_workflow_step)
        self.workflow_bar.nextClicked.connect(self.on_workflow_next)

    def _build_header(self) -> None:
        """The one row of chrome: ☰, the board's name, the steps, undo, redo and Next.

        A TOOLBAR ROW AND NOT A DOCK, and the dock was tried first (for the step bar it
        replaces). A window whose central widget is capped to nothing hands its spare
        height to whichever dock area can take it, and a top-area dock made the TOP area
        that one: the strip stayed 48 px tall and the area around it grew to a third of the
        window, empty, above a board squeezed into the rest. A toolbar area is exactly as
        tall as its toolbars.

        What a toolbar costs is the update strip's lesson (``_build_update_strip``): it lays
        its widgets out itself and hides one that does not fit, so the header claims no
        minimum width (``HeaderBar.minimumSizeHint``) and sheds words instead. Not movable,
        not closable: a header that can be put away is the order of work made optional
        again.

        THE MENU BAR STAYS, AT NO HEIGHT. Its menus are behind ☰ now, and a hidden menu bar
        would take Alt+F with it -- the letters are the menu bar's own, and so is Alt's walk
        from one menu to the next. Kept at zero height it is still the window's menu bar to
        Qt: Alt+F drops File from the top-left corner, which is where ☰ is, and Alt by itself
        opens ☰ (``_on_menu_bar_hovered``).
        """
        # Every command by its name (``ui/palette.py``): Ctrl+K, or the header's field. On
        # the window and in no menu -- it is the way INTO the menus.
        self.command_palette = CommandPalette(
            self,
            self._palette_entries,
            recent=self._palette_recent,
            remember=self._palette_remember,
            suggested_title=lambda: t("Suggested for {step}").format(
                step=step_title(self.workflow_bar.next_key)
            ),
        )
        self.act_palette = QAction(icons.icon("search"), t("Search Commands…"), self)
        self.act_palette.setShortcut(QKeySequence(PALETTE_SHORTCUT))
        # Held down, the key would repeat and flip it open, shut, open.
        self.act_palette.setAutoRepeat(False)
        # Its key closes it again: a palette is put away the way it was called.
        self.act_palette.triggered.connect(lambda _checked=False: self.command_palette.toggle())
        self.addAction(self.act_palette)
        self.act_quick_autoplace = QAction(t("Auto-Place"), self)
        self.act_quick_autoplace.setToolTip(
            t("Auto-place or rearrange parts on the board (can be run repeatedly).")
        )
        self.act_quick_autoplace.triggered.connect(self.on_quick_autoplace)
        self.act_quick_autoroute = QAction(t("Auto-Wire"), self)
        self.act_quick_autoroute.setToolTip(
            t(
                "Auto-wire missing connections, or redo all wiring with current preferences "
                "(can be run repeatedly)."
            )
        )
        self.act_quick_autoroute.triggered.connect(self.on_quick_autowire)
        self.header = HeaderBar(
            self.workflow_bar,
            self._top_menus,
            undo=self.act_undo,
            redo=self.act_redo,
            save=self.act_save,
            search=self.act_palette,
            history=self.act_history,
            settings=self.act_settings,
            autoplace=self.act_quick_autoplace,
            autoroute=self.act_quick_autoroute,
            # Home's own doors, said again at the header's right while Home is up: each
            # goes through Home's signal, so it does exactly what the sidebar's does.
            quick=(
                QuickAction(
                    t("New Circuit"),
                    "new-circuit",
                    t("Start on the sheet: add parts and join their pins. The board comes after."),
                    lambda: self._home_door("newCircuit"),
                ),
                QuickAction(
                    t("Open…"),
                    "open",
                    t("Open a board or a project from disk (Ctrl+O)."),
                    lambda: self._home_door("openFile"),
                ),
                QuickAction(
                    t("Tour"),
                    "tour",
                    t("Opens a circuit that is already drawn and walks through it: board, "
                      "placement, wiring, checks, guide."),
                    lambda: self._home_door("startTour"),
                ),
            ),
            themes=self.act_theme,
            leading=(self.act_settings, self.act_palette),
            recent=self._header_recent,
            recent_title=t("Recent Files"),
        )
        # Clicked with the palette open, the header's search closes it, as Ctrl+K does.
        self.command_palette.toggled_by(self.header.search)
        # The pill opens the notes, which carry the one action that is possible now.
        self.header.updateRequested.connect(self._on_update_notes)
        self.header.homeRequested.connect(self.on_home)
        home_menu = QMenu(self)
        home_menu.setToolTipsVisible(True)
        home_menu.aboutToShow.connect(lambda: self._fill_home_menu(home_menu))
        self.header.home_menu = home_menu
        strip = QToolBar(self)
        strip.setObjectName("headerToolbar")
        strip.setMovable(False)
        strip.setFloatable(False)
        # Not in the toolbar area's context menu, which is where a user would hide it.
        strip.toggleViewAction().setVisible(False)
        strip.setContentsMargins(0, 0, 0, 0)
        strip_layout = strip.layout()
        if strip_layout is not None:
            strip_layout.setContentsMargins(0, 0, 0, 0)
        # Flush with the header around it: styled by name in the one stylesheet.
        strip.addWidget(self.header)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, strip)
        self.header_strip = strip
        bar = self.menuBar()
        bar.setFixedHeight(0)
        bar.hovered.connect(self._on_menu_bar_hovered)
        self._refresh_title()

    def _home_door(self, signal: Literal["newCircuit", "openFile", "startTour"]) -> None:
        """One of Home's doors, from the header: the same signal the sidebar's button sends."""
        home = self._home_page
        if home is not None:
            getattr(home, signal).emit()

    # -- ☰ and the search over Home -----------------------------------------------
    #
    # Home keeps the header's ☰ and search, so File, View and Help are where they are over
    # the board. A command that needs a board (Undo, Auto-wire, a panel) goes back to the
    # window FIRST and runs there: run over Home it changed a board nobody could see, and
    # leaving afterwards put the photographed layout back over whatever it had shown.
    # Opening something, the language, the theme and Help stay on Home; a document that
    # arrives leaves Home by itself (``_forget_document_state``).

    def _keeps_home(self, action: QAction, inherited: bool) -> bool:
        """Whether ``action``, in a menu that does (``inherited``) or not, runs over Home."""
        import shiboken6

        key = shiboken6.getCppPointer(action)[0]
        if key in self._home_leavers:
            return False
        return key in self._home_keepers or inherited

    def _run_from_home(self, action: QAction, keeps_home: bool) -> None:
        if keeps_home or not self._left_home_for(action):
            action.trigger()

    def _left_home_for(self, action: QAction) -> bool:
        """Go back to the window for ``action``, if Home is showing. True when going back was
        all it asked for: a panel's switch pressed over Home means "show it", and with the
        panel back as it was left, open, the press would have closed it."""
        import shiboken6

        if not self.home_is_showing():
            return False
        self.leave_home()
        if shiboken6.getCppPointer(action)[0] not in self._home_shows or not action.isChecked():
            return False
        for dock in self.findChildren(QDockWidget):
            if dock.toggleViewAction() is action:
                dock.raise_()
        return True

    def _watch_keys_over_home(self) -> None:
        """A key is a command without its menu, and goes back to the window first by the same
        rule: Ctrl+2 over Home opened the sheet in half the window, beside Home."""
        import shiboken6

        submenus = {
            shiboken6.getCppPointer(menu.menuAction())[0]: menu
            for menu in self.findChildren(QMenu)
        }
        leavers: list[QAction] = [self.act_split_2d_3d]

        def walk(menu: QMenu, keeps: bool) -> None:
            for action in menu.actions():
                stays = self._keeps_home(action, keeps)
                sub = submenus.get(shiboken6.getCppPointer(action)[0])
                if sub is not None:
                    walk(sub, stays)
                elif not stays and not action.shortcut().isEmpty():
                    leavers.append(action)

        for top in self._top_menus:
            walk(top, self._keeps_home(top.menuAction(), False))
        # Esc over Home is Home's: back to the board, if one is open behind it.
        self._home_keys = _KeyWatcher(
            self,
            [a for a in leavers if a.shortcut() != QKeySequence("Escape")],
            self._left_home_for,
        )

    def _fill_home_menu(self, menu: QMenu) -> None:
        """☰ over Home: the window's menus, each entry standing in for its original, with
        the original's words, key, tick and whether it can be used now -- rebuilt each time
        it opens, so those are as they are now. The key is said, not bound: a second action
        on Ctrl+S would make the key ambiguous and neither would run."""
        import shiboken6

        for old in menu.findChildren(QMenu, options=Qt.FindChildOption.FindDirectChildrenOnly):
            old.deleteLater()
        menu.clear()
        submenus = {
            shiboken6.getCppPointer(each.menuAction())[0]: each
            for each in self.findChildren(QMenu)
        }

        def mirror(source: QMenu, into: QMenu, keeps: bool) -> None:
            if source is self.menu_recent:
                self._refresh_recent_menu()
            for action in source.actions():
                if action.isSeparator():
                    into.addSeparator()
                    continue
                if not action.isVisible() or not action.text():
                    continue
                sub = submenus.get(shiboken6.getCppPointer(action)[0])
                if sub is not None:
                    inner = into.addMenu(sub.title())
                    inner.setToolTipsVisible(True)
                    mirror(sub, inner, self._keeps_home(action, keeps))
                    continue
                keys = action.shortcut().toString(QKeySequence.SequenceFormat.NativeText)
                proxy = into.addAction(
                    action.icon(), f"{action.text()}\t{keys}" if keys else action.text()
                )
                proxy.setToolTip(action.toolTip())
                proxy.setEnabled(action.isEnabled())
                proxy.setCheckable(action.isCheckable())
                proxy.setChecked(action.isChecked())
                stays = self._keeps_home(action, keeps)
                proxy.triggered.connect(
                    lambda _checked=False, a=action, k=stays: self._run_from_home(a, k)
                )

        for top in self._top_menus:
            mirror(top, menu.addMenu(top.title()), self._keeps_home(top.menuAction(), False))

    def _palette_recent(self) -> list[str]:
        """The commands last run from the palette, newest first (``Entry.key``)."""
        stored = app_settings().value(PALETTE_RECENT_KEY, [])
        # A list, a bare string when one was saved, None when none was (``_recent_paths``).
        if isinstance(stored, str):
            return [stored]
        if not isinstance(stored, list):
            return []
        return [str(key) for key in stored if key]

    def _palette_remember(self, key: str) -> None:
        """Put ``key`` first among the commands last run from the palette."""
        kept = [key, *(old for old in self._palette_recent() if old != key)]
        app_settings().setValue(PALETTE_RECENT_KEY, kept[: PALETTE_RECENT_LIMIT * 4])

    def _palette_entries(self) -> list[Entry]:
        """What the palette offers: every enabled entry of every menu under ☰, by its own
        words, with the menus it is in and its key -- then every part and net by name.

        The menus are walked by matching each submenu's own action, never through
        ``QAction.menu()``, which hands PySide an owning wrapper that deletes the submenu
        when it is dropped.
        """
        import shiboken6

        submenus = {
            shiboken6.getCppPointer(menu.menuAction())[0]: menu
            for menu in self.findChildren(QMenu)
        }
        entries: list[Entry] = []
        suggested = {
            shiboken6.getCppPointer(action)[0]
            for name in PALETTE_SUGGESTIONS.get(self.workflow_bar.next_key, ())
            if isinstance(action := getattr(self, name, None), QAction)
        }

        def walk(
            menu: QMenu,
            path: tuple[str, ...],
            seen: set[int],
            keeps: bool,
            picture: QIcon | None = None,
        ) -> None:
            for action in menu.actions():
                if action.isSeparator() or not action.isVisible() or not action.text():
                    continue
                sub = submenus.get(shiboken6.getCppPointer(action)[0])
                if sub is not None:
                    key = shiboken6.getCppPointer(sub)[0]
                    if key not in seen:
                        # Export's entries have no icons of their own: each is one of its.
                        walk(sub, (*path, bare(sub.title())), seen | {key},
                             self._keeps_home(action, keeps),
                             icons.icon("export") if sub is self.menu_export else picture)
                    continue
                if not action.isEnabled():
                    continue
                label = bare(action.text())
                also = " ".join(
                    part for part in (action.toolTip(), str(action.property(PALETTE_ALSO) or ""))
                    if part and part != label
                )
                kind = str(action.property(PALETTE_KIND) or "command")
                if kind == "file":
                    # Open Recent's files are listed from the stored list, as they are now
                    # (below); its menu may be as old as the last time it was opened.
                    continue
                where = PALETTE_PATH_SEP.join(path)
                remembered = f"{where}/{label}" if kind == "command" else ""
                if action.isCheckable():
                    label = f"{label} ({t('on') if action.isChecked() else t('off')})"
                entries.append(
                    Entry(
                        label=label,
                        where=where,
                        keys=action.shortcut().toString(
                            QKeySequence.SequenceFormat.NativeText
                        ),
                        run=partial(self._run_from_home, action,
                                    self._keeps_home(action, keeps)),
                        icon=picture if action.icon().isNull() else action.icon(),
                        kind=kind,
                        also=also,
                        key=remembered,
                        suggested=shiboken6.getCppPointer(action)[0] in suggested,
                    )
                )

        for top in (*self._top_menus, self.menu_settings):
            walk(top, (bare(top.title()),), {shiboken6.getCppPointer(top)[0]},
                 self._keeps_home(top.menuAction(), False))

        # The files last opened, by name and with the folder each is in, as Open Recent
        # lists them -- read from the stored list rather than by rebuilding that menu here,
        # whose clear() deleted actions out from under their wrappers.
        for file in (Path(entry) for entry in self._recent_paths()):
            if file.is_file():
                entries.append(
                    Entry(
                        label=file.name,
                        where=str(file.parent),
                        keys="",
                        # Opening it takes Home away, as any door does.
                        run=partial(self.on_open_recent, file),
                        icon=icons.icon("open"),
                        kind="file",
                    )
                )

        document = self.bus.system_document
        # A part by what somebody remembers of it: "R37" from a finding, "10k" from the
        # schematic, "TO-220" from the pile on the bench -- the package is where it lives.
        def package(footprint_id: str) -> str:
            footprint = self.lookup(footprint_id)
            return footprint_label(footprint.name) if footprint is not None else footprint_id

        for board_id, component in placed_components(document):
            # A part on another board of the system is found too, and says which board.
            on = (
                t("Part on the board")
                if board_id == self._shown_board
                else board_title(document, board_id, current_language())
            )
            entries.append(
                Entry(
                    label=f"{component.ref}  {component.value}".strip(),
                    where=f"{on}  ·  {package(component.footprint_id)}",
                    keys="",
                    run=partial(self._from_home, partial(self._palette_go_to_component,
                                                         component.id)),
                    kind="part",
                )
            )
        for part in document.parts:
            entries.append(
                Entry(
                    label=f"{part.ref}  {part.value}".strip(),
                    where=f"{t('Part in the design')}  ·  {package(part.footprint_id)}",
                    keys="",
                    run=partial(self._from_home, partial(self._on_part_list_design_part,
                                                         part.id)),
                    kind="part",
                )
            )
        for net in document.nets:
            entries.append(
                Entry(
                    label=net.name,
                    where=t("Net"),
                    keys="",
                    run=partial(self._from_home, partial(self._palette_go_to_net, net.id)),
                    kind="net",
                )
            )
        return entries

    def _from_home(self, go: Callable[[], object]) -> None:
        """A part or a net found from Home is shown on the window, not behind Home."""
        self.leave_home()
        go()

    def _palette_go_to_component(self, component_id: str) -> None:
        self.show_board()
        self.go_to_component(component_id)

    def _palette_go_to_net(self, net_id: NetId) -> None:
        self.show_board()
        self._select_net(net_id)

    def _on_menu_bar_hovered(self, _action: QAction) -> None:
        """Alt alone puts the (invisible) menu bar into its keyboard mode on its first
        menu, with nothing on screen to say so; ☰ opens instead. Alt+F lands here too, a
        moment before File drops -- so this looks again a turn later, and stands down when
        a menu is already open."""
        QTimer.singleShot(0, self, self._alt_opened_the_menu_bar)

    def _alt_opened_the_menu_bar(self) -> None:
        if QApplication.activePopupWidget() is not None or not self.isVisible():
            return
        self.menuBar().setActiveAction(None)  # type: ignore[arg-type]
        self.header.open_menu()

    def workflow_facts(self) -> WorkflowFacts:
        """What the step bar is measured against, from what the last refresh computed
        (``facts_from``)."""
        document = self.bus.system_document
        violations, unrouted = self._every_boards_checks(document, board_ids(document))
        return facts_from(
            document,
            erc=self._last_erc,
            erc_shown=self._erc_shown(),
            violations=violations,
            unrouted=unrouted,
            lvs=self._last_lvs,
            wiring=self._last_wiring,
            board_chosen=self._board_chosen,
            circuit_left=self._circuit_left,
            untitled=self.current_path is None,
            guide_showing=self._is_in_front(getattr(self, "dock_guide", None)),
            guide_opened=self._guide_opened,
            save_declined=self._save_declined,
            problems_showing=self.problems_bar.expanded if hasattr(self, "problems_bar") else False,
        )

    def _circuit_being_drawn(self) -> bool:
        """Whether the circuit is still being drawn: nobody has gone on from its step, and
        either no part is on a board yet or no copper is on one. A board with copper on it
        is past drawing, which is also how a wired file opened with an open pin says so at
        once.

        Parts on a board with no copper are a circuit being drawn THERE: put straight on the
        holes from the Library, the board-first way in. "A board with parts on it" used to
        end the drawing on its own, so the first part placed with no value turned the bar
        amber with a Problems count, while the Circuit step still called it work left (the
        board-first walk)."""
        if self._circuit_left:
            return False
        document = self.bus.system_document
        if not every_component(document):
            return True
        return not any(board_document(document, b).conductors for b in board_ids(document))

    def _erc_shown(self) -> tuple[ErcFinding, ...]:
        """The circuit's findings as problems: all of them, except while the circuit is
        being drawn, when a pin connected to nothing and a value not typed yet are the work
        left (``STILL_TO_DO_RULES``) rather than a fault. From the first wire of a blinker
        the step turned red and every part on the sheet had an orange ring, halfway through
        drawing it (the newcomer walk). A short or two outputs together are wrong however
        much is left to draw, so those stay red at once."""
        if not self._circuit_being_drawn():
            return self._last_erc
        return tuple(f for f in self._last_erc if f.rule not in STILL_TO_DO_RULES)

    def _refs_to_join(self) -> tuple[str, ...]:
        """The parts with a pin connected to nothing, each once, in the check's order."""
        return refs_to_join(self._last_erc)

    def _leave_the_circuit(self) -> None:
        """Somebody is going on from the Circuit step: what was still to do there becomes a
        problem, said in the status bar by name and shown in red. Nothing is refused -- the
        board is still theirs to choose -- but a part left off the circuit is not news to
        find out at the bench."""
        if self._circuit_left or not self._circuit_being_drawn():
            return
        refs = self._refs_to_join()
        if not refs:
            return
        self._circuit_left = True
        self.statusBar().showMessage(
            t("Still connected to nothing: {parts}. Show Problems says which pins.").format(
                parts=refs_said(refs)
            ),
            10000,
        )
        self._refresh_problems_bar()
        if self._last_lvs is not None:
            self._refresh_drc_panel(self._last_violations, self._last_lvs)
        self._refresh_schematic_panel()

    def _empty_board(self) -> BoardId | None:
        """The first board of a system with no part on it, or None (``first_empty_board``)."""
        return first_empty_board(self.bus.system_document)

    def _every_boards_checks(
        self, document: PerfDocument, ids: tuple[BoardId, ...]
    ) -> tuple[tuple[DrcViolation, ...], int]:
        """DRC's findings and the connections left to wire, on every board of the system.

        The board in front's are what the last refresh computed. Another board's are
        worked out here and kept against the board as it was seen (``board_document``), so
        an edit to the board in front costs nothing more: the others compare equal and are
        not checked again.
        """
        found = list(self._last_violations)
        unrouted = summarize(self._last_ratsnest).links
        if len(ids) < 2:
            return tuple(found), unrouted
        shown = self._shown_board
        for board_id in ids:
            if board_id == shown:
                continue
            seen = board_document(document, board_id)
            cached = self._other_boards_checked.get(board_id)
            if cached is None or cached[0] != seen:
                cached = (
                    seen,
                    tuple(run_drc(seen, self.lookup)),
                    summarize(ratsnest(seen, self.lookup)).links,
                )
                self._other_boards_checked[board_id] = cached
            found.extend(cached[1])
            unrouted += cached[2]
        return tuple(found), unrouted

    def _refresh_workflow(self) -> None:
        bar = getattr(self, "workflow_bar", None)
        if bar is None:
            return
        facts = self.workflow_facts()
        steps = workflow_steps(facts)
        bar.set_steps(steps)
        # The same step, said in Properties for when nothing is selected (``_StepCard``).
        inspector = getattr(self, "inspector", None)
        if inspector is not None:
            key = next_step(steps)
            state = next(step for step in steps if step.key == key)
            inspector.set_step(
                StepNote(
                    number=STEP_ORDER.index(key) + 1,
                    title=step_title(key),
                    summary=state.summary,
                    hint=step_hint(key, facts),
                    action=state.action,
                    # The wiring once there is some, on the steps that come after it: what
                    # Auto-wire laid stays said, where its one status line was overwritten
                    # by the next message.
                    wiring=(
                        wiring_summary(self._last_wiring_stats)
                        if key in ("route", "check", "build")
                        and self._last_wiring_stats is not None
                        else ""
                    ),
                    wiring_notes=(
                        tuple((note.key, note.title) for note in self._last_wiring)
                        if key in ("route", "check", "build")
                        else ()
                    ),
                    try_styles=(
                        key in ("route", "check", "build")
                        and bool(self._last_wiring)
                        and self._routing_style != "best"
                        and not board_joins_holes(self.bus.document.board)
                    ),
                    # Ready: what is worth a look is offered, folded, not listed first.
                    notes_optional=key == "build",
                    wiring_prefs=self._current_wiring_prefs(),
                )
            )

    def on_workflow_step(self, key: str) -> None:
        """A step pressed: go where that step is done. Nothing is changed by going there."""
        step = cast(StepKey, key)
        if step != "circuit":
            self._leave_the_circuit()
        if step == "circuit":
            self.show_schematic()
        elif step == "board":
            self.on_choose_board()
        elif step == "place":
            self.show_board()
            facts = self.workflow_facts()
            if facts.parts_on_board and not facts.parts_off_board:
                # Every part is on a board, so what is left of this step is trying it
                # another way: Rearrange's cards for the board shown, which are looked at
                # before anything moves -- going there still changes nothing. Next stays
                # on Wiring. Measured as Next measures it, over the whole system.
                self.on_autoplace()
        elif step == "route":
            self.show_board()
            self._offer_to_wire()
        elif step == "check":
            self.show_board()
            self.set_problems_open(True)
        else:
            self._raise_view(self.dock_guide)

    def on_workflow_next(self, key: str) -> None:
        """The Next button: the step's own action, reached from where it already was."""
        step = cast(StepKey, key)
        # The last step's own action, which depends on what is in front (``build_action``).
        after = build_action(self.workflow_facts()) if step == "build" else "open-guide"
        facts = self.workflow_facts()
        if step == "circuit" and (facts.erc_errors or (facts.circuit_left and facts.to_join)):
            # What step_action promised: the circuit's errors, beside the sheet they are on.
            self.show_circuit_findings()
        elif step == "circuit" and facts.nets and facts.valueless and not facts.to_join:
            # Joined and not yet said what they are: the first in Properties, the keyboard
            # in its Value, as a double-click on it does -- on the board when every part is
            # there, which is where somebody working board first is looking.
            if facts.parts_on_board and not facts.parts_off_board:
                self.show_board()
            else:
                self.show_schematic()
            ref = facts.valueless[0]
            self._schematic_ref = ref
            self._on_schematic_part_activated(ref)
            self._sync_schematic_highlight()
            # The keyboard moved to a field at the other side of the window, and the status
            # line was empty (the Turkish newcomer walk): it says where, and how to finish.
            self.statusBar().showMessage(
                t("Type the value of {ref} and press Enter: 470, 10k, 100nF.").format(ref=ref)
            )
        elif step == "circuit" and facts.parts_on_board and not facts.parts_off_board:
            # Every part is on the board, put there from the Library: they are joined there,
            # with Connect, as the step's hint says -- not on a sheet nobody has opened.
            self.show_board()
            self.scene.arm_connect(True)
        elif step == "circuit":
            self.show_schematic()
            document = self.bus.system_document
            if document.parts or every_component(document):
                # Parts and nothing joining them: the sheet's wire tool, armed -- the Next
                # button is then one drag from a pin to a pin away from a circuit.
                self.on_sheet_tool("wire")
            else:
                self.on_schematic_add_part()
        elif step == "board":
            self.on_choose_board()
        elif step == "place" and not self.bus.system_document.parts and (
            empty := self._empty_board()
        ) is not None:
            # Everything is placed and a board is still bare: it is shown, and its empty
            # hint says how parts get there.
            self._on_board_picked(empty)
            self.show_board()
            self._select_nothing()
        elif step == "place":
            self.show_board()
            self.on_schematic_place_all()
            self._select_nothing()
        elif step == "route":
            self.show_board()
            self.on_autoroute_all()
            self._select_nothing()
        elif step == "check" and self.problems_bar.expanded:
            # The drawer is open already: the next thing is the next problem in it.
            self.show_board()
            self._go_to_next_problem()
        elif after == "save":
            # Cancelled, it is not asked again: the board is ready to build either way,
            # and Save is still in the menu and on Ctrl+S.
            self._save_declined = not self.on_save()
        elif after == "to-perfboard":
            self.on_board_from_design()
        elif after == "export-guide":
            self.on_export_guide()
        else:
            self.on_workflow_step(step)
        # The last step's button reads what is in front and whether there is a file, which
        # no command changes -- so the bar is asked again rather than left saying the step
        # just done.
        self._refresh_workflow()

    def on_choose_board(self) -> None:
        """Which board this goes on: tried against the circuit when there is one to try.

        With parts in the design and none on the board yet, the answer is the same question
        placing them asks (``_offer_a_board_size``) -- every stock size with the circuit
        actually laid out on it. Otherwise it is the board's own setup. Either way, a board
        somebody picked is marked chosen, so the step is done and placing does not ask again.

        A board chosen is shown. The window used to stay on the sheet the circuit was drawn
        on, so the board somebody had just picked was first seen at Place, a step later --
        the newcomer walkthrough's second stall.
        """
        self._leave_the_circuit()
        document = self.bus.document
        chosen = False
        if document.parts and not document.components:
            chosen = self._offer_a_board_size(document, always=True)
        else:
            chosen = self.on_design_board()
        if chosen:
            self._board_chosen = True
            self.show_board()
            self.view.fit_board()
            self._refresh_empty_hint()
        self._refresh_workflow()

    def _build_update_strip(self) -> None:
        """The update bar, above the panels rather than in among them.

        It used to sit in the central widget, which is where the board was. With the board
        a dock the middle of the window is a sliver between panels, and a strip announcing
        a release is not something to squeeze into one. The top dock area spans the window
        above every other panel, which is where news about the application belongs.

        A DOCK AND NOT A TOOLBAR, which was the first attempt and is the one worth writing
        down: a QToolBar lays its widgets out itself, and a toolbar with no geometry yet --
        a window that has not been shown, which is every window in the test suite -- decides
        the strip does not fit and HIDES it, in the middle of the call that was putting it
        up. This dock carries none of that: no title bar, no features, nothing to drag or
        close, and its whole job is to be the width of the window and the height of what is
        inside it.
        """
        strip = QDockWidget(t("Update"), self)
        strip.setObjectName("dockUpdate")
        strip.setFeatures(QDockWidget.DockWidgetFeature.NoDockWidgetFeatures)
        title = QWidget(strip)
        title_layout = QHBoxLayout(title)
        title_layout.setContentsMargins(0, 0, 0, 0)
        title.setFixedHeight(0)
        strip.setTitleBarWidget(title)
        # ``setWidget`` SHOWS what it is given, so the bar's own "nothing to announce"
        # state has to be put back afterwards -- otherwise the strip is down and the bar
        # inside it reads as up, which is the difference between "no update" and "an update
        # nobody can see".
        announcing = not self.update_bar.isHidden()
        strip.setWidget(self.update_bar)
        self.addDockWidget(Qt.DockWidgetArea.TopDockWidgetArea, strip)
        strip.setVisible(announcing)
        self.update_strip = strip
        # Followed rather than told: the bar puts ITSELF up and down as the check moves
        # through its states, and a second place deciding when it is up would be a second
        # place to forget one of them. ``_sync_update_strip`` adds only Home's card.
        self.update_bar.visibilityChanged.connect(lambda _up: self._sync_update_strip())
        self.update_bar.setVisible(announcing)

    def _sync_update_strip(self) -> None:
        """The strip up exactly when the bar inside it is -- and never over Home, where
        Home's update card is the one notice.

        Over Home the two said "0.25.0 is available" one above the other, with Download and
        What Changed twice, and the first question asked at the release-candidate sitting was
        why there were two. The strip then stood down only while it announced, and a refused
        Install and Restart put it back up over the card: two Install and Restart buttons on
        one screen, one under "the update was not installed" and one under "is available".
        Now the card says every state the strip can (``_update_status``) and the strip waits
        for Home to go, coming back as the bar stands then. Hide on either is one decision
        about the version (``_on_update_dismissed``)."""
        strip = getattr(self, "update_strip", None)
        if strip is None:
            return
        up = not self.update_bar.isHidden()
        home = getattr(self, "_home", None) is not None and self.home_is_showing()
        strip.setVisible(up and not home)

    def _build_central_hint(self) -> QWidget:
        """The one screen for a window with every view closed.

        A dock can be closed, and two of the closable ones are now the board and the
        schematic -- so a blank grey window is reachable in one click, and it is the single
        screen in this application where nothing at all says what to do. It says which
        buttons bring a view back, and it occupies nothing whenever one is open
        (``_sync_central_hint``).
        """
        widget = QWidget(self)
        column = QVBoxLayout(widget)
        column.setContentsMargins(24, 24, 24, 24)
        self.central_hint = QLabel()
        self.central_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.central_hint.setWordWrap(True)
        theme.tone(self.central_hint, "secondary")
        theme.size(self.central_hint, theme.LEAD_PX)
        self.central_hint.setText(
            t(
                "Every view is closed. Ctrl+1 brings the board back and Ctrl+2 the "
                "schematic, and View \u25b8 Panels opens any of them."
            )
        )
        column.addWidget(self.central_hint)
        # A STACK, so the middle of the window can be Home (``show_home``): the one page
        # that is the whole window, with no panel, header or status bar around it.
        stack = QStackedWidget(self)
        stack.addWidget(widget)
        self._central_stack = stack
        #: The page in front instead of the hint while Home is showing, the layout to go
        #: back to when it goes, and whether the opening proportions still wait for that.
        self._home: QWidget | None = None
        self._home_page: Home | None = None
        self._layout_before_home: QByteArray | None = None
        self._sizes_after_home = False
        return stack

    # -- Home -------------------------------------------------------------------
    #
    # HOME IS A PAGE OF THE WINDOW, NOT A DIALOG OVER IT. The welcome dialog asked "what
    # first?" over an editor somebody had not chosen yet, and closing it left them in front
    # of the very panels it was meant to spare them. Home is the whole window until they
    # pick a door (``ui/home.py``); every door is an existing command, and the window comes
    # back exactly as it was (``leave_home``).

    def show_home(self, home: QWidget) -> None:
        """Put ``home`` in front of the whole window: every panel, the header and the status
        bar go, and the middle of the window is Home's.

        The panels are PHOTOGRAPHED rather than remembered one by one -- ``saveState`` --
        so ``leave_home`` puts back exactly what was there, sizes, tabs and all; and a window
        closed while Home is showing saves that photograph, not a window of nothing.
        """
        stack = self._central_stack
        if self._home is not None and self._home is not home:
            stack.removeWidget(self._home)
        if stack.indexOf(home) < 0:
            stack.addWidget(home)
        if not self.home_is_showing():
            # The panels as they were arranged, not as assembly mode put them aside.
            self._layout_before_home = self._assembly.hand_over()
            for dock in self.findChildren(QDockWidget):
                dock.hide()
            self.statusBar().hide()
        act_home = getattr(self, "act_home", None)
        if act_home is not None:
            act_home.setEnabled(False)
        # The header stays, for ☰ and the search; what it says about a board goes.
        self.header.set_home(True)
        self._home = home
        stack.setCurrentWidget(home)
        stack.setMaximumSize(self.UNCAPPED, self.UNCAPPED)
        self._sync_update_strip()

    def leave_home(self) -> None:
        """Back to the window as it was before Home (``show_home``). Nothing if Home is not
        showing."""
        if not self.home_is_showing():
            return
        self._central_stack.setCurrentIndex(0)
        self.header.set_home(False)
        self.act_home.setEnabled(True)
        self.statusBar().show()
        if self._layout_before_home is not None:
            self._restore_layout(self._layout_before_home)
            self._layout_before_home = None
        # Not ``_keep_3d_behind``: that is for a start, where a 3D view left in front would
        # build VTK for nobody. Here the view in front is the one somebody left there.
        # The strip as the bar is now, not as the photograph had it: a release announced
        # while Home was in front was said by the card alone, and comes back here.
        self._sync_update_strip()
        self._sync_dock_titlebars()
        self._sync_central_hint()
        if self._sizes_after_home:
            # Home stood over the window's first showing, so the opening proportions were
            # never pinned; a window with nothing to divide has nothing to pin.
            self._sizes_after_home = False
            self._apply_default_sizes()
        else:
            self._check_side_widths()
        # Over the window it is about, not over Home.
        self.consider_moved_card()

    def _on_panel_over_home(self, dock: QDockWidget) -> None:
        """A panel opened while Home is in front is what somebody asked to see: Home goes, the
        window comes back as it was, and the panel is in front of it.

        ☰, the search and the keys leave Home before they run anything (``_left_home_for``).
        The menu bar itself does not -- it has no height here and Alt+C still drops it, and
        on a Mac it is the system's -- and a panel it opened stood beside Home in a third of
        the window. Here, so that no command has to know about Home."""
        if not self.home_is_showing():
            return
        self.leave_home()
        dock.show()
        dock.raise_()
        self._note_in_front(dock)

    # -- what moved in 0.23 (ui/whatsnew.py) ---------------------------------------------

    def consider_moved_card(self) -> None:
        """Show what moved in 0.23 if this start is an upgrade and it has not been shown --
        after the window is up, and never over Home."""
        if not getattr(self, "_moved_due", False) or self.home_is_showing():
            return
        self._moved_due = False
        app_settings().setValue(whatsnew.MOVED_SHOWN_KEY, True)
        self.on_whats_moved()

    def on_whats_moved(self) -> None:
        """The card, over the window: by itself once after an upgrade, and from Help."""
        card = self.moved_card
        if card is None:
            card = whatsnew.MovedCard(self)
            card.picked.connect(self._show_moved)
            card.dismissed.connect(card.hide)
            self.moved_card = card
        # Shown, then sized: before its first showing the theme's type sizes are not on it
        # yet, and the card came out a row taller than its words with the space between them.
        card.show()
        self._place_moved_card()
        card.raise_()

    def _place_moved_card(self) -> None:
        """Under the header, in the middle of the window: over the canvas, where somebody
        looking for the old toolbar is looking."""
        card = self.moved_card
        if card is None:
            return
        card.ensurePolished()
        card.adjustSize()
        # As tall as its words at its width: a child's adjustSize goes by the labels' own
        # guesses, three lines each, and the rows stood forty pixels apart.
        tall = card.heightForWidth(card.width())
        if tall > 0:
            card.resize(card.width(), tall)
        top = self.header_strip.geometry().bottom() if self.header_strip.isVisible() else 0
        x = max(theme.SPACE["lg"], (self.width() - card.width()) // 2)
        card.move(x, top + theme.SPACE["2xl"])

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._side_widths.window_resized()
        if self.moved_card is not None and self.moved_card.isVisible():
            self._place_moved_card()

    def _show_moved(self, key: str) -> None:
        """Show where one thing went: the designer itself, ☰ itself, the command search
        itself -- or a ring round the place, for a panel, the board's tools and Wiring."""
        if key == "design-board":
            self.on_design_board()
        elif key == "menus":
            self.header.open_menu()
        elif key == "search":
            self.command_palette.open()
        elif key == "properties":
            self._raise_view(self.dock_properties)
            self._point_at(self.dock_properties)
        elif key == "tools":
            # With System in front the board -- and its tools -- are behind it: the ring
            # would land over the System drawing where the tools were last laid out.
            if self._system_in_front():
                self._on_board_picked(self.bus.board_id)
            self.show_board()
            self._point_at(self.board_tools)
        elif key == "auto-wire":
            self._point_at(self.workflow_bar.buttons["route"])

    #: How long the ring stays round what a line of the card points at, in milliseconds.
    POINTING_MS = 1800

    def _point_at(self, widget: QWidget) -> None:
        """Dim the window round ``widget`` for a moment, the tour's way; it takes no click."""
        if self._pointer is None:
            self._pointer = Spotlight(self)
        spot = self._pointer
        spot.setGeometry(self.rect())
        corner = widget.mapTo(self, QPoint(0, 0))
        spot.target = QRect(corner, widget.size()).adjusted(-4, -4, 4, 4)
        spot.region = QRect()
        spot.show()
        spot.raise_()
        if self.moved_card is not None:
            self.moved_card.raise_()
        spot.update()
        QTimer.singleShot(self.POINTING_MS, spot, spot.hide)

    def home_is_showing(self) -> bool:
        return self._home is not None and self._central_stack.currentWidget() is self._home

    def is_showing(self, dock: QDockWidget) -> bool:
        """Whether ``dock`` is in front of the user: open, and the current tab of its group
        -- the rule ``board_is_showing`` and ``schematic_is_showing`` ask about their own."""
        return self._is_in_front(dock)

    def _make_home(self, *, examples_later: bool = False) -> Home:
        """Home, made once and connected: every door is a command the window already has,
        taken after Home has gone, so a file dialog or a question opens over the window it
        is about.

        ``examples_later`` is for a start: reading every example for its one-line summary
        was 17 ms of the first frame, for cards below Home's doors. Home goes up with none
        and is handed them a turn after its page is first painted (``after_first_frame``):
        a zero timer set before the window is shown runs BEFORE that frame, which is what
        this was until 0.25. Whether the tour's example is there is a file name, so its card
        is in place from the first frame."""
        if self._home_page is not None:
            return self._home_page

        def examples() -> list[HomeExample]:
            return [HomeExample(path, line) for path, line in example_boards()]

        if examples_later:
            home = Home(
                [],
                self.lookup,
                has_walkthrough=any(path.stem == WALKTHROUGH for path in example_paths()),
            )
            home.after_first_frame(lambda: home.set_examples(examples()))
        else:
            home = Home(examples(), self.lookup)

        def through(action: Callable[[], object]) -> Callable[..., None]:
            def go(*_args: object) -> None:
                self.leave_home()
                action()

            return go

        home.newCircuit.connect(through(self._start_a_circuit))
        home.openFile.connect(through(self.on_open))
        home.importNetlist.connect(through(self.on_import_netlist))
        home.startTour.connect(through(self.start_tour))
        home.openExample.connect(
            lambda path: through(lambda: self.on_open_example(Path(path)))()
        )
        home.openRecent.connect(lambda path: through(lambda: self.on_open_recent(Path(path)))())
        home.resumeBoard.connect(self.leave_home)
        home.showAtStartChanged.connect(
            lambda on: app_settings().setValue(SHOW_WELCOME_KEY, bool(on))
        )
        home.showAtStartChanged.connect(lambda on: self.act_start_on_home.setChecked(bool(on)))
        home.updateNotesRequested.connect(self._on_update_notes)
        home.updateActionRequested.connect(self._on_update_surface_action)
        home.updateRevealRequested.connect(self._on_update_reveal)
        home.updateCancelRequested.connect(self._on_update_cancel)
        self._home_page = home
        self._refresh_update_surfaces()
        return home

    def _start_a_circuit(self) -> None:
        """The first door: on a start the window is already on an empty design, so drawing
        starts on the sheet, with the library open on the first part. Reached from File ▸
        Home over a board, it is New Board first -- which asks about unsaved work, and a
        Cancel there leaves the board as it was."""
        if not self._is_blank():
            before = self.bus
            self.on_new()
            if self.bus is before:
                return
        self.show_schematic()
        self.on_schematic_add_part()

    def _sync_central_hint(self) -> None:
        """Give the middle of the window to the panels, or to the hint.

        Qt gives the central widget whatever the docks leave, and a maximum of zero is how
        you say "leave it nothing" -- there is no other way to let docks have the whole
        window. The cap comes off the moment there is nothing else to show.
        """
        hint = self.centralWidget()
        if hint is None:
            return
        if getattr(self, "_home", None) is not None and self.home_is_showing():
            # Home is the whole window, and none of the panels are open behind it.
            hint.setMaximumSize(self.UNCAPPED, self.UNCAPPED)
            return
        panels = (
            getattr(self, "dock_board", None),
            getattr(self, "dock_schematic", None),
            getattr(self, "dock_3d", None),
            getattr(self, "dock_guide", None),
        )
        # ``isHidden`` and not ``isVisible``, the trap this file meets everywhere: nothing
        # is visible in a window that has not been shown yet, and the question is whether a
        # panel has been CLOSED.
        anything_open = any(dock is not None and not dock.isHidden() for dock in panels)
        if anything_open:
            # No WIDTH, and every height it likes. The panels at the sides share a row with
            # the middle, and a middle capped at no height caps that row: whatever height
            # was left over went to the top dock area, so the update strip, the one panel
            # there, grew to fill most of the window and pressed the board into the bottom
            # fifth. With no width the middle still takes nothing anyone can see.
            hint.setMaximumSize(0, self.UNCAPPED)
        else:
            hint.setMaximumSize(self.UNCAPPED, self.UNCAPPED)

    def _build_board_dock(self) -> None:
        """The board, in a panel of its own.

        It carries no extra chrome: the toolbar, the menus and the status bar already
        belong to the board and are the window's, not the panel's. What it gains by being a
        dock is only that it can be moved, and that is the whole point.
        """
        dock = QDockWidget(t("Board"), self)
        # Named because QMainWindow.restoreState matches docks BY objectName and silently
        # drops the ones without one.
        dock.setObjectName("dockBoard")
        # The strip of boards over a stack of the board in front and the System view. The
        # strip shows only with a second board, so on one board the panel is the view, as
        # it always was; the view keeps its own children (the floating tools ring on it).
        self.board_strip = BoardStrip()
        self.board_strip.hide()
        self.board_strip.picked.connect(self._on_board_picked)
        self.board_strip.add_requested.connect(self.on_add_board)
        self.system_view = SystemView(self.lookup)
        self.system_view.board_opened.connect(self._on_board_picked)
        # A click picks a board or a cable for Properties; the bare bench, the system.
        self.system_view.board_clicked.connect(lambda board_id: self._pick_on_system("board", board_id))
        self.system_view.cable_clicked.connect(lambda cable_id: self._pick_on_system("cable", cable_id))
        self.system_view.cleared.connect(lambda: self._pick_on_system(None, None))
        self.board_stack = QStackedWidget()
        self.board_stack.addWidget(self.view)
        self.board_stack.addWidget(self.system_view)
        holder = QWidget()
        column = QVBoxLayout(holder)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.addWidget(self.board_strip)
        # Rearrange's cards: in the column, over the view, so they push the board down
        # rather than cover it, and the floating tools stay where they are.
        self.arrangement_strip = ArrangementStrip()
        self.arrangement_strip.hide()
        self.arrangement_strip.picked.connect(self._on_arrangement_picked)
        self.arrangement_strip.apply_requested.connect(self.on_apply_arrangement)
        self.arrangement_strip.more_requested.connect(self.on_try_another_arrangement)
        self.arrangement_strip.close_requested.connect(self.close_arrangements)
        self.arrangement_strip.install_keys(holder)
        column.addWidget(self.arrangement_strip)
        column.addWidget(self.board_stack)
        dock.setWidget(holder)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)
        dock.visibilityChanged.connect(self._on_view_dock_visibility)
        dock.dockLocationChanged.connect(self._on_view_dock_moved)
        dock.topLevelChanged.connect(self._on_view_dock_moved)
        self.dock_board = dock

    def _build_schematic_dock(self) -> None:
        dock = QDockWidget(t("Schematic"), self)
        dock.setObjectName("dockSchematic")
        self.schematic_page = self._build_schematic_page()
        dock.setWidget(self.schematic_page)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)
        dock.visibilityChanged.connect(self._on_view_dock_visibility)
        dock.dockLocationChanged.connect(self._on_view_dock_moved)
        dock.topLevelChanged.connect(self._on_view_dock_moved)
        self.dock_schematic = dock
        # Opened as a tab behind the board by ``_arrange_docks``, where it is laid out again
        # only when it comes in front; in front by itself on an empty design
        # (``_open_the_schematic_on_an_empty_design``).
        dock.hide()

    def _on_view_dock_visibility(self, visible: bool) -> None:
        # WHICH OF A TAB GROUP IS IN FRONT, recorded as Qt says so. A dock stacked behind
        # another reports itself invisible and the one brought forward reports itself
        # visible, which is the only notice this window gets that somebody clicked a tab.
        dock = self.sender()
        if isinstance(dock, QDockWidget):
            if visible:
                self._note_in_front(dock)
            else:
                self._in_front.discard(dock)
        self._sync_central_hint()
        if self._schematic_stale and self.schematic_is_showing():
            self._refresh_schematic_panel()

    def _on_view_dock_moved(self, _where: object = None) -> None:
        self._sync_dock_titlebars()
        self._refresh_schematic_float_button()

    # -- the three views, side by side ------------------------------------------

    def _views(self) -> tuple[QDockWidget, QDockWidget, QDockWidget]:
        """The three views of the design, in the order they stand in the middle."""
        return (self.dock_board, self.dock_schematic, self.dock_3d)

    def _on_view_opened(self, dock: QDockWidget) -> None:
        """A view opened while the window is up takes its place in the row, and the row is
        shared out again rather than the newcomer getting what was left. Not while the
        window is being built or restored, which would undo the widths somebody left it
        with.

        TWO turns of the event loop later, and both are needed: one turn on, Qt has put the
        panel in the row but not yet laid the row out, and the widths shared then come out
        419, 420 and 454 instead of three 431s.
        """
        if self.isVisible() and dock in self._views():
            self._two_turns_on(self._share_the_middle)

    def _two_turns_on(self, act: Callable[[], None]) -> None:
        """``act``, two turns of the event loop later. With the window as the receiver, as
        everything it puts off has it: Qt then drops the call when the window is deleted.
        Without one it ran on, asked a deleted dock whether it was hidden, and that ended the
        process with an access violation -- in the tests, which delete windows; the
        application keeps its one to the end."""
        QTimer.singleShot(0, self, lambda: QTimer.singleShot(0, self, act))

    def _share_the_middle(self) -> None:
        """The open views that stand side by side, given the same width each."""
        row = [
            dock
            for dock in self._views()
            if not dock.isHidden() and not dock.isFloating() and not self.tabifiedDockWidgets(dock)
        ]
        if len(row) < 2:
            return
        each = sum(dock.width() for dock in row) // len(row)
        self.resizeDocks(row, [each] * len(row), Qt.Orientation.Horizontal)

    #: What the default layout gives each panel, in pixels, on a window the size this one
    #: opens at. Proportions rather than promises -- they are applied once and the user
    #: owns the layout afterwards -- but the ratios between them are the layout, so they
    #: live together in one place.
    LAYOUT_LEFT_WIDTH = 328
    LAYOUT_RIGHT_WIDTH = 460
    LAYOUT_DRC_HEIGHT = 200
    #: How long the Problems drawer takes to slide open or fold, when motion is on.
    DRAWER_MS = 200

    def _arrange_docks(self) -> None:
        """The layout a window opens on the first time, before anyone has rearranged it.

        Parts and nets down the left; the four views -- board, sheet, 3D, guide -- as tabs
        over the canvas in the middle, with the findings under them. Everything here is a
        default that ``restoreState`` overwrites on every later start.
        """
        # EVERY SPLIT BEFORE EVERY TABIFY, and the order is not taste. Qt's
        # splitDockWidget, handed a dock that is already in a tab group, adds the second
        # one to that GROUP instead of splitting -- so a DRC panel asked for underneath the
        # board arrived as a third tab behind it, present, checked and invisible.
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.dock_drc)
        # DRC UNDER THE BOARD, NOT ACROSS THE BOTTOM OF THE WINDOW, and that is a layout
        # fact rather than a preference. A window whose central widget is capped to nothing
        # -- which is what gives the panels the whole of it -- hands every leftover pixel of
        # HEIGHT to the bottom dock area: a findings list with four rows in it opened
        # 556 px tall and squeezed the board into 302, and no resizeDocks, size hint or
        # size policy would take it back. Split into the same area as the board, the two
        # divide their column the way any splitter does. It also puts the findings directly
        # under the thing they are findings about.
        self.splitDockWidget(self.dock_board, self.dock_drc, Qt.Orientation.Vertical)
        # PROPERTIES DOWN THE RIGHT, the whole height of the window: beside the views and
        # the drawer under them, as a column of its own.
        self.addDockWidget(
            Qt.DockWidgetArea.RightDockWidgetArea, self.dock_properties, Qt.Orientation.Horizontal
        )
        # THE FOUR VIEWS AS TABS OVER THE CANVAS, every one of them open, the board in
        # front. They stood side by side before this, and that cost the board its width
        # whenever a second view was open; and they were tabs once before that, hidden behind
        # one another with nothing to say which tab held what, because the tab bar was the
        # dock area's own, at the bottom. Now the tab bar is on top, every view has its tab
        # from the first start and its picture on it, and side by side is still one drag of
        # a tab -- the row shares itself out as it always did (``_share_the_middle``).
        # Open is not expensive: a view behind a tab fills itself only when it comes in
        # front, and the 3D view builds nothing until then (``_on_3d_visibility_changed``).
        # On Reset the Panel Layout, in a window on screen, each view passes through "in
        # front" as it joins the group -- which the 3D view took as a reason to build VTK's
        # pipeline, and offscreen to abort the process. ``_arranging_docks`` holds that off.
        self._arranging_docks = True
        try:
            for view in (self.dock_schematic, self.dock_3d, self.dock_guide):
                view.show()
                self.tabifyDockWidget(self.dock_board, view)
            self.dock_board.raise_()
        finally:
            self._arranging_docks = False
        # THE LEFT COLUMN IS ONE SIDEBAR, after every split for the reason above: the
        # library, the design's parts and its nets as three tabs of one group, one at a
        # time and each with the column's whole height. It was the library over a Nets /
        # Part List pair, and each of the three had a third of the height while two of
        # them were idle -- a parts list of ten rows over a nets list of eight. The library
        # is in front, because adding parts is what a design starts with; the tabs say
        # where the other two are.
        #
        # All three SHOWN before they are tabified: Reset the Panel Layout comes here with
        # one of them closed, and Qt tabifying a closed dock into a group it is not shown in
        # crashed the process (an access violation inside tabifyDockWidget).
        for dock in (self.dock_library, self.dock_part_list, self.dock_nets):
            dock.show()
        self.tabifyDockWidget(self.dock_library, self.dock_part_list)
        self.tabifyDockWidget(self.dock_library, self.dock_nets)
        self.dock_library.raise_()
        # Tabs on top, where a tab bar is: Qt puts a dock area's at the bottom by default,
        # which is where nobody looks for the switch between two views.
        for area in (
            Qt.DockWidgetArea.LeftDockWidgetArea,
            Qt.DockWidgetArea.RightDockWidgetArea,
            Qt.DockWidgetArea.TopDockWidgetArea,
            Qt.DockWidgetArea.BottomDockWidgetArea,
        ):
            self.setTabPosition(area, QTabWidget.TabPosition.North)
        self._raise_view(self.dock_board)
        self._sync_dock_titlebars()
        self._sync_central_hint()

    def _apply_default_sizes(self) -> None:
        """The opening proportions, pinned once the window has a size to divide.

        BY CAPPING AND LETTING GO, because ``resizeDocks`` does nothing here. It divides
        the room the window HAS, and a window that is not on screen yet has none -- so
        during construction the numbers land on a default-sized window and are thrown away
        by the first real resize, and after the layout has settled the call is simply
        ignored. A maximum IS honoured, at any moment: the dock is squeezed to it, the
        splitters either side of it move, and when the maximum comes off on the next turn
        of the event loop the splitters stay where they were put. That is the whole trick,
        and it is why the release is a timer rather than the next line.
        """
        # TWO HOPS, and both of them are needed. The cap has to land on a window that has
        # already been laid out once -- applied from inside showEvent it is undone by the
        # very first layout pass that follows -- and the release has to come a turn after
        # that, or the splitters never move to where the cap put them.
        QTimer.singleShot(0, self, self._pin_default_sizes)

    def _pin_default_sizes(self) -> None:
        self._cap_for_default_sizes(True)
        QTimer.singleShot(0, self, self._release_default_sizes)

    def _release_default_sizes(self) -> None:
        """Take the caps off without the layout springing back.

        A dock squeezed by a maximum and then let go does not always stay squeezed: one
        sharing a splitter with another dock does, and one that is the only thing in its
        dock area springs straight back to whatever width Qt would have given it. So the
        arrangement is photographed while the caps are still on and put back afterwards --
        ``restoreState`` is the one call in Qt that sets dock sizes and means it, which is
        also why a saved session comes back to the pixel and this does not.
        """
        state = self.saveState(WINDOW_STATE_VERSION)
        self._cap_for_default_sizes(False)
        self._restore_layout(state)
        self._sync_dock_titlebars()
        self._sync_central_hint()

    def _restore_layout(self, state: QByteArray) -> bool:
        """``restoreState``, without the separator handle it leaves behind.

        The panels are tabbed together while the window is built, which gives that first
        layout its separator handles, and ``restoreState`` lays out afresh with new ones
        and keeps one of the old: visible, never moved again, where the views' column
        ended. The Problems drawer opened over it, and it painted a line through the third
        row of the list. Qt shows every handle the layout still uses on each pass, so all
        are hidden here and the next pass brings back exactly the live ones.
        """
        restored = self.restoreState(state, WINDOW_STATE_VERSION)
        for handle in self.findChildren(QWidget, "qt_qmainwindow_extended_splitter"):
            handle.hide()
        layout = self.layout()
        if layout is not None:
            layout.invalidate()
        return restored

    def _cap_for_default_sizes(self, on: bool) -> None:
        # The guide is not here: it is shut on a first run, and a cap on a closed panel
        # changes nothing. It is given its room when it opens (``_make_room``).
        # The Problems drawer is not here: it opens folded, capped to its bar. ALL THREE of
        # the sidebar's tabs are: a tab group is as wide as its widest-allowed member, so a
        # cap on the library alone left the column free to take every spare pixel -- 1318
        # of a 1600 px window, with the board squeezed to the 3D view's minimum beside it.
        for dock, width, height in (
            (self.dock_library, self.LAYOUT_LEFT_WIDTH, None),
            (self.dock_part_list, self.LAYOUT_LEFT_WIDTH, None),
            (self.dock_nets, self.LAYOUT_LEFT_WIDTH, None),
            (self.dock_properties, PROPERTIES_WIDTH, None),
        ):
            if width is not None:
                dock.setMinimumWidth(width if on else 0)
                dock.setMaximumWidth(width if on else self.UNCAPPED)
            if height is not None:
                dock.setMinimumHeight(height if on else 0)
                dock.setMaximumHeight(height if on else self.UNCAPPED)

    #: Narrower than this, a view panel that has just opened is given room rather than left
    #: as it is: the build guide's lines are cut to "R1 1k – P19 → M1…" well before it.
    PANEL_OPEN_MIN_WIDTH = 320

    def _make_room(self, dock: QDockWidget) -> None:
        """Give a panel that opened as a strip the width it needs, once the layout has
        settled: a panel shut on start never received the opening proportions, and Qt opens
        it as narrow as it can. A tabbed panel has its group's room and a floating one its
        own window, so neither is touched; nor is one somebody has already made wide enough.

        ``resizeDocks``, unlike the opening proportions' cap-and-let-go, because by now the
        window is on screen with a layout to divide -- which is what that call needs -- and
        because it asks the neighbours for room rather than demanding it: a panel HELD at a
        width the others could not make room for is a width the window grows to, and with
        the three views side by side that pushed a 1600 px window out past the screen.
        """

        def widen() -> None:
            if dock.isHidden() or dock.isFloating() or self.tabifiedDockWidgets(dock):
                return
            if dock.width() >= self.PANEL_OPEN_MIN_WIDTH:
                return
            wanted = min(self.LAYOUT_RIGHT_WIDTH, max(self.PANEL_OPEN_MIN_WIDTH, self.width() // 3))
            self.resizeDocks([dock], [wanted], Qt.Orientation.Horizontal)

        QTimer.singleShot(0, self, widen)

    #: The narrowest the Parts and Nets panels may be. At 1280 x 720 they came up about
    #: 170 px wide: the parts list showed only icons, and the Nets panel's name column --
    #: the one that says which net a row is -- had no room at all beside Class and Pins.
    SIDE_PANEL_MIN_WIDTH = 240

    def board_is_showing(self) -> bool:
        """Whether the board is in front of the user -- ``schematic_is_showing``'s
        question, and answered the same way, about the other panel."""
        return self._is_in_front(getattr(self, "dock_board", None))

    def _is_in_front(self, dock: QDockWidget | None) -> bool:
        """Open, and not stacked behind another panel of its own tab group."""
        if dock is None or dock.isHidden():
            return False
        if dock.isFloating() or not self.tabifiedDockWidgets(dock):
            return True
        return dock in self._in_front

    def _note_in_front(self, dock: QDockWidget) -> None:
        """``dock`` came to the front of its tab group, and so its group-mates went behind.

        PER GROUP, and that is the whole of it. This was one variable -- "the panel raised
        last" -- in a window with TWO tab groups, the board with the sheet and the 3D view
        with the guide. Pressing 3D or Build Guide made that panel the one raised last, so
        the board, still in front of its own group, read as behind: its tools left the bar,
        and a sheet in front stopped redrawing itself, until somebody clicked the tab that
        was already showing. Raising a panel says nothing about any group but its own.
        """
        self._in_front.difference_update(self.tabifiedDockWidgets(dock))
        self._in_front.add(dock)
        if hasattr(self, "label_place_hint") and self.scene.armed_footprint_id:
            # The same part in hand goes on the sheet or in a hole, by which one is in front.
            self._on_placement_armed(self.scene.armed_footprint_id)
        if hasattr(self, "act_edit_delete") and hasattr(self, "scene"):
            self._refresh_shared_actions()
        if hasattr(self, "toasts"):
            # Once the panel has its place, which it has not yet.
            QTimer.singleShot(0, self, self._settle_toasts)

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        if self._sized_layout:
            return
        self._sized_layout = True
        self._two_turns_on(self._side_widths.start)
        if not self._restored_layout:
            if self.home_is_showing():
                self._sizes_after_home = True
            else:
                self._apply_default_sizes()
        elif not self.home_is_showing():
            # Home checks it as it goes (``leave_home``): under it, the panels are hidden.
            self._check_side_widths()

    #: The most of the window's width a side panel -- the library's column or Properties --
    #: is let keep when a saved layout comes back. Past it the opening proportions are
    #: applied instead: see ``_check_side_widths``. It was 0.45, which put the same bad
    #: layout right on a 1920 px window and kept it on a 1280 px one, at 41%.
    LAYOUT_SIDE_MAX_SHARE = 0.38

    def _check_side_widths(self) -> None:
        """Put the side panels back to their opening widths if a restored layout has one of
        them over ``LAYOUT_SIDE_MAX_SHARE`` of the window.

        A layout is replayed to the pixel, and a bad one is replayed on every start: a window
        closed while Home stood over its first showing saved panels that had never been
        given a size (``_save_session`` no longer does), and the next start opened the
        library across half of a 1920 px window with the board squeezed beside it -- 957 px
        of parts list and its Pins column out in the middle of the screen. Nobody drags a
        parts list that wide on purpose, and if somebody did, the drag is one move away.

        Measured TWO turns on, like ``_on_view_opened``: the restored layout has to have
        been laid out on the window's real size before its widths mean anything. And only
        the panels on SCREEN: Nets and the Part List behind the library's tab are still
        "visible" to Qt, parked off the window at whatever width they last had in front --
        749 px, on a 1366 px window whose column was 300.
        """

        def check() -> None:
            if self.home_is_showing():
                return
            # On a narrow window the opening widths are a large share themselves.
            limit = max(self.LAYOUT_LEFT_WIDTH + 60, self.width() * self.LAYOUT_SIDE_MAX_SHARE)
            if any(
                not dock.visibleRegion().isEmpty()
                and not dock.isFloating()
                and dock.width() > limit
                for dock in (*self._side_docks(), self.dock_properties)
            ):
                self._apply_default_sizes()

        self._two_turns_on(check)

    #: The view panels, in the order the toolbar offers them. One tuple, so a rule about
    #: "the panels" cannot be applied to three of the four.
    def _view_docks(self) -> tuple[QDockWidget, ...]:
        return (self.dock_board, self.dock_schematic, self.dock_3d, self.dock_guide)

    def _side_docks(self) -> tuple[QDockWidget, ...]:
        """The panels that describe the design rather than draw it. Nets and the Part List
        share a tab group from the first start (#9), and any of these can be stacked."""
        return (self.dock_library, self.dock_nets, self.dock_part_list)

    def _sync_dock_titlebars(self) -> None:
        """A tabbed panel has no title bar, because its tab already is one.

        Qt draws both: the tab bar for the group and, under it, the current dock's own
        title -- the same word twice, on two rows, above a view that wanted the height.
        Dragging the TAB moves the panel and the toolbar button closes it, so nothing is
        lost by taking the second row away while it is stacked; the moment a panel is
        pulled out beside another the title bar comes back, because then it is the only
        handle it has.

        The side panels too: Nets and the Part List open stacked, and said "Nets" on the tab
        and again under it. Ctrl+5 to Ctrl+8 and the View menu close them, as the toolbar
        closes a view.
        """
        for dock in (*self._view_docks(), *self._side_docks()):
            stacked = bool(self.tabifiedDockWidgets(dock)) and not dock.isFloating()
            current = dock.titleBarWidget()
            if stacked and current is None:
                dock.setTitleBarWidget(QWidget(dock))
            elif not stacked and current is not None:
                # None is what Qt's own C++ signature takes to mean "give it back the
                # default title bar"; PySide's stub says QWidget, so it is said in a cast.
                dock.setTitleBarWidget(cast("QWidget", None))
                current.deleteLater()

    def _build_3d_dock(self) -> None:
        """A closable panel, and nothing inside it until it is first opened.

        Three separate costs are avoided by keeping it shut, which is why this is a dock
        rather than a permanent half of the window:
          - Creating the widget at all means an OpenGL context and VTK's whole pipeline.
          - Every command rebuilt several thousand actors, whether or not anyone could see
            them (a 60x40 board is 2400 pads plus a part and conductor actor each).
          - Every command then rendered a frame into a widget that may be hidden.
        Now the widget is built on first open, and refreshes are skipped while hidden and
        deferred until it is shown again -- see _refresh_3d.
        """
        self.dock_3d = QDockWidget(t("3D View"), self)
        self.dock_3d.setObjectName("dock3d")
        self._3d_placeholder = QLabel(t("Opening the 3D view builds it — this takes a moment."))
        self._3d_placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._3d_placeholder.setWordWrap(True)
        container = QWidget()
        self._3d_layout = QVBoxLayout(container)
        self._3d_layout.setContentsMargins(0, 0, 0, 0)
        self._3d_layout.addWidget(self._3d_placeholder)
        self.dock_3d.setWidget(container)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.dock_3d)
        self.dock_3d.setMinimumWidth(280)
        self.dock_3d.hide()
        #: True while ``_arrange_docks`` puts the views into their group (see there).
        self._arranging_docks = False
        self.dock_3d.visibilityChanged.connect(self._on_3d_visibility_changed)

    def _board_labels_shown(self) -> bool:
        action = getattr(self, "act_board_labels", None)
        return action is None or action.isChecked()

    def _on_toggle_board_labels(self, show: bool) -> None:
        self.scene.set_show_board_notes(show)
        self._refresh_3d()

    def on_add_board_label(self, scene_pos: QPointF | None = None) -> None:
        """A label written where the view is looking -- or, from the right-click menu,
        exactly where the click was -- selected, with the keyboard in its text in
        Properties to type over "Label". There is no form first: what it says, how tall
        and which face are the label's own fields."""
        where = (
            scene_pos
            if scene_pos is not None
            else self.view.mapToScene(self.view.viewport().rect().center())
        )
        before = {note.id for note in self.bus.document.board_notes}
        if not self.add_board_label(t("Label"), where, side=self.side).ok:
            return
        new = [n.id for n in self.bus.document.board_notes if n.id not in before]
        if new:
            self.on_edit_board_label(new[0])

    def add_board_label(
        self,
        text: str,
        where: QPointF,
        size_mm: float = 1.5,
        rotation: Rotation = 0,
        side: BoardSide = "top",
    ) -> DispatchResult:
        """``board.note.add`` at a scene position. The seam the dialog and the tests share."""
        at, dx, dy = self.scene.board_point(where)
        result = self.bus.dispatch(
            "board.note.add",
            AddBoardNotePayload(
                text=text,
                at=at,
                offset_x_mm=dx,
                offset_y_mm=dy,
                size_mm=size_mm,
                rotation=rotation,
                side=side,
            ),
        )
        if not result.ok:
            self.statusBar().showMessage(refused(result), 8000)
        return result

    def on_edit_board_label(self, note_id: str) -> None:
        """The label, selected and in Properties, the keyboard in its text."""
        item = self.scene.board_note_items.get(note_id)
        if item is None:
            return
        self.scene.clearSelection()
        item.setSelected(True)
        self._selection_from = "board"
        self._refresh_properties()
        self.inspector.focus_field("text")
    # -- menu ------------------------------------------------------------

    def _build_menu(self) -> None:
        menu = self.menuBar()

        # THE MENUS FOLLOW THE STEPS. Circuit, Board and Wiring are the step bar's first
        # three stages, and a command is in the menu of the stage it belongs to: there were
        # nine menus -- Draw, Place, Net and Schematic among them -- and "where is Place on
        # the Board" had four plausible answers. Drawing a trace by hand is wiring, so the
        # drawing tools are Wiring's; the sheet's commands and the nets are the circuit's;
        # the board's setup is the board's, not the file's. Made here, in order, because a
        # menu bar orders its menus by when they were added and the sections below fill
        # them out of that order.
        file_menu = menu.addMenu(t("&File"))
        edit_menu = menu.addMenu(t("&Edit"))
        circuit_menu = menu.addMenu(t("&Circuit"))
        board_menu = menu.addMenu(t("&Board"))
        route_menu = menu.addMenu(t("&Wiring"))
        # Shown: Auto-wire and its neighbours had no word on them but their own names.
        route_menu.setToolTipsVisible(True)
        view_menu = menu.addMenu(t("&View"))
        help_menu = menu.addMenu(t("&Help"))
        for each, picture in (
            (file_menu, "open"), (edit_menu, "undo"), (circuit_menu, "schematic"),
            (board_menu, "board"), (route_menu, "autoroute"), (view_menu, "show"),
            (help_menu, "tour"),
        ):
            each.setToolTipsVisible(True)
            # Shown beside each name under ☰, where seven words in a column read as one.
            each.menuAction().setIcon(icons.icon(picture))
        # THE PREFERENCES, OUT OF VIEW AND INTO SETTINGS (``ui/settings.py``). Not in the
        # menu bar: a menu all the same, so the palette finds each one by name under
        # "Settings" as it finds a command (Ctrl+K "tema" is still the theme).
        settings_menu = self.menu_settings = QMenu(t("Settings"), self)
        settings_menu.setToolTipsVisible(True)
        self.act_settings = QAction(icons.icon("settings"), t("Settin&gs…"), self)
        self.act_settings.setShortcut(QKeySequence(SETTINGS_SHORTCUT))
        self.act_settings.setToolTip(
            t("Every preference of the window in one place, each said in a sentence, with a search.")
        )
        self.act_settings.triggered.connect(lambda _checked=False: self.on_settings())
        self.addAction(self.act_settings)
        self._settings_dialog: SettingsDialog | None = None
        # The way back to Home with the board left open (``on_home``), first in File, where
        # a person looks for the way back to where they started.
        act_home = self.act_home = file_menu.addAction(t("&Home"))
        act_home.setShortcut(QKeySequence("Alt+Home"))
        act_home.setToolTip(
            t("Your boards and the examples. This board stays open, and Continue comes back to it.")
        )
        act_home.triggered.connect(self.on_home)
        file_menu.addSeparator()
        # A project first, a bare board second, and that order is the recommendation.
        # A board with a home has somewhere to autosave to, somewhere to put its build
        # guide and something to put in the recent list; an untitled one has none of the
        # three until it is saved, which is usually after the evening it needed them.
        act_new_project = file_menu.addAction(t("New &Project…"))
        act_new_project.setToolTip(
            t(
                "Name the board and start in the schematic; which board it goes on is the "
                "next step. Makes a folder to keep the board and everything generated from "
                "it."
            )
        )
        act_new_project.triggered.connect(self.on_new_project)
        act_new = file_menu.addAction(t("&New Board"))
        act_new.setShortcut(QKeySequence.StandardKey.New)
        act_new.setToolTip(t("A blank board with no home on disk yet."))
        act_new.triggered.connect(self.on_new)
        act_from_design = self.act_board_from_design = file_menu.addAction(
            t("New Board from This &Design…")
        )
        act_from_design.setToolTip(
            t(
                "The same circuit on a board with nothing on it yet — how a design tried on "
                "a breadboard goes on to perfboard. The board it is on now, and its file, "
                "stay exactly as they are."
            )
        )
        # What somebody types who wants it: its name says neither "perfboard" nor "move".
        act_from_design.setProperty(
            PALETTE_ALSO, t("perfboard, stripboard, move to, take to, transfer")
        )
        act_from_design.triggered.connect(self.on_board_from_design)
        act_to_solderable = self.act_layout_to_solderable = file_menu.addAction(
            t("Same &Layout on a Solderable Breadboard…")
        )
        act_to_solderable.setToolTip(
            t(
                "Every part and every jumper on the same holes of a solderable breadboard, as "
                "a new document — how a circuit that works on the breadboard is made "
                "permanent. The breadboard and its file stay exactly as they are."
            )
        )
        act_to_solderable.triggered.connect(self.on_layout_to_solderable)
        act_open = file_menu.addAction(t("&Open…"))
        act_open.setShortcut(QKeySequence.StandardKey.Open)
        act_open.triggered.connect(self.on_open)
        act_open_project = file_menu.addAction(t("Open P&roject…"))
        act_open_project.setToolTip(
            t("Open the board inside a project folder. A folder with two boards in it is not one.")
        )
        act_open_project.triggered.connect(self.on_open_project)
        # Between Open and Save, where every editor puts it. A perfboard project is worked
        # on across evenings, and hunting the same file out of a directory tree every time
        # is friction the application was adding for no reason.
        # Tooltips on EVERY menu. Four of the twelve had them switched on, so the
        # explanations written for Reload, Board Setup, the exports and the 3D items --
        # and the full path behind each recent file -- never appeared anywhere.
        file_menu.setToolTipsVisible(True)
        self.menu_recent = file_menu.addMenu(t("Open Recen&t"))
        self.menu_recent.setToolTipsVisible(True)
        self._refresh_recent_menu()
        # Rebuilt as it opens, so a file moved or deleted while the window was up does not
        # sit in the list and fail to open when picked.
        self.menu_recent.aboutToShow.connect(self._refresh_recent_menu)
        # The answer to "it installed, now what": the boards that ship with it. Nothing in
        # the window pointed at them, and the Open dialog starts wherever it last was.
        self.menu_examples = file_menu.addMenu(t("Open E&xample"))
        self.menu_examples.setToolTipsVisible(True)
        self._refresh_examples_menu()
        act_save = file_menu.addAction(t("&Save"))
        act_save.setShortcut(QKeySequence.StandardKey.Save)
        act_save.triggered.connect(self.on_save)
        self.act_save = act_save
        act_save_as = file_menu.addAction(t("Save &As…"))
        act_save_as.setShortcut(QKeySequence.StandardKey.SaveAs)
        act_save_as.triggered.connect(self.on_save_as)
        act_save_project = file_menu.addAction(t("Save Pro&ject"))
        # Ctrl+Alt+S, because Ctrl+Shift+S is what Qt's own StandardKey.SaveAs is on
        # Windows and Linux -- and Qt reports a double-claimed binding only as an
        # "ambiguous shortcut overload" at the moment somebody presses it.
        act_save_project.setShortcut(QKeySequence("Ctrl+Alt+S"))
        act_save_project.setToolTip(
            t(
                "Save the board and rewrite everything generated from it — the 1:1 sheets, "
                "the schematic, the build guide, the bill of materials — into outputs/ "
                "beside it."
            )
        )
        act_save_project.triggered.connect(lambda: self.on_save_project())
        # The manual half of the file watcher. A window with unsaved edits is never
        # reloaded behind the user's back, so there has to be a way to say "take the
        # file's version" -- which is what an agent editing the same board needs.
        self.act_autosave_file = file_menu.addAction(t("Autosave to the &File"))
        self.act_autosave_file.setCheckable(True)
        self.act_autosave_file.setChecked(self._autosave_to_file)
        self.act_autosave_file.setToolTip(
            t(
                "Write the board to its own file every half minute, keeping the last save "
                "you made yourself as a .bak beside it. Off, autosave still writes a "
                "crash-recovery copy elsewhere, and nothing reaches your file until Ctrl+S."
            )
        )
        self.act_autosave_file.toggled.connect(self.on_autosave_to_file_toggled)
        act_reload = file_menu.addAction(t("Reload from Dis&k"))
        act_reload.setShortcut(QKeySequence("F5"))
        act_reload.setToolTip(
            t(
                "Load the file again, discarding what is in this window. The board reloads "
                "itself automatically when it changes on disk and there is nothing unsaved."
            )
        )
        act_reload.triggered.connect(self.on_reload)
        file_menu.addSeparator()
        # THE ONE PLACE A BOARD IS CHOSEN (``ui/designer.py``): a board people buy, or the
        # board that is open, tweaked and seen -- Board Setup and its Advanced are in it.
        # Held on the window because the board's own context menu offers it: right-clicking
        # bare board and being told how to change that board is the obvious thing for a
        # right-click there to do.
        self.act_design_board = board_menu.addAction(t("&Design the Board…"))
        self.act_design_board.setToolTip(
            t("Start from a board you can buy -- green with an edge connector, brown phenolic -- and "
              "change its size, pads, holes, printing and colour, seen as you go.")
        )
        self.act_design_board.triggered.connect(self.on_design_board)
        act_add_board = self.act_add_board = board_menu.addAction(t("&Add Board"))
        act_add_board.setToolTip(
            t(
                "Another board in this document, for a circuit built on more than one: the "
                "circuit stays one, and a cable joins a connector on one board to one on the "
                "other."
            )
        )
        act_add_board.setProperty(PALETTE_ALSO, t("second board, several boards, system"))
        act_add_board.triggered.connect(self.on_add_board)
        act_add_cable = self.act_add_cable = board_menu.addAction(t("Add &Cable…"))
        act_add_cable.setToolTip(
            t(
                "A cable from a connector on one board to a connector on another. Its wires "
                "are paired by net: a pin of each on the same net takes a wire, and what is "
                "not certain is left for you and said."
            )
        )
        act_add_cable.setProperty(PALETTE_ALSO, t("harness, wire between boards, connect boards"))
        act_add_cable.triggered.connect(lambda _checked=False: self.on_add_cable())
        act_features = self.act_features = board_menu.addAction(t("Board &Features…"))
        act_features.setToolTip(
            t(
                "Mounting holes and edge-connector fingers. A mounting bore takes the "
                "copper off the pads around it, so the board check (DRC) treats a pin left "
                "there as an error."
            )
        )
        act_features.triggered.connect(self.on_board_features)
        act_rename = board_menu.addAction(t("Rena&me Board…"))
        act_rename.setToolTip(
            t(
                "The board's title, printed on the build guide, on the schematic and on "
                "the project folder. A board is named after its file when first saved."
            )
        )
        act_rename.triggered.connect(self.on_rename_board)
        act_import = file_menu.addAction(t("&Import from KiCad…"))
        self.act_import = act_import
        act_import.setShortcut(QKeySequence("Ctrl+I"))
        act_import.setToolTip(
            t("Import a KiCad netlist (.net) or schematic (.kicad_sch) directly.")
        )
        act_import.triggered.connect(self.on_import_netlist)
        # One Export submenu, whose name says the verb its entries no longer repeat.
        export_menu = file_menu.addMenu(t("&Export"))
        export_menu.setToolTipsVisible(True)
        self.menu_export = export_menu
        act_guide = export_menu.addAction(t("&Build Guide…"))
        self.act_guide = act_guide
        act_guide.setShortcut(QKeySequence("Ctrl+B"))
        act_guide.setToolTip(
            t(
                "Write the step-by-step soldering guide: one offline HTML file, the wire cut "
                "list and BOM as CSV, and the whole thing as JSON."
            )
        )
        act_guide.triggered.connect(self.on_export_guide)
        act_sheet = export_menu.addAction(t("&Schematic…"))
        self.act_export_schematic = act_sheet
        act_sheet.setToolTip(
            t(
                "Write the circuit as a sheet: SVG to embed or edit, PDF to print, PNG to "
                "paste into a message asking somebody what is wrong with it."
            )
        )
        act_sheet.triggered.connect(self.on_export_schematic_dialog)
        act_pdf = self.act_pdf = export_menu.addAction(
            t("1:1 &PDF (component side + solder side)…")
        )
        act_pdf.triggered.connect(self.on_export_pdf)
        act_board_png = export_menu.addAction(t("Board Ima&ge (PNG)…"))
        act_board_png.setToolTip(
            t(
                "Write the side of the board in view as a PNG, drawn as the 2D view shows "
                "it but whole and without the panels, selection or problem markers."
            )
        )
        act_board_png.triggered.connect(self.on_export_board_png)
        act_png = export_menu.addAction(t("3D S&napshot…"))
        act_png.triggered.connect(self.on_export_3d_png)
        act_step = self.act_export_step = export_menu.addAction(t("3D &Model (STEP)…"))
        act_step.setToolTip(
            t(
                "Write the board as solids for a mechanical CAD program: the board with its holes "
                "and every part as the room it takes, named by its reference — to draw the "
                "enclosure round."
            )
        )
        act_step.triggered.connect(self.on_export_step)
        act_gerber = self.act_export_gerber = export_menu.addAction(
            t("PCB &Fabrication Files (Gerber)…")
        )
        act_gerber.setToolTip(
            t(
                "Turn the placed parts and wiring into a 2-layer through-hole PCB and write a "
                "Gerber X2 + Excellon drill ZIP ready for a fab house (JLCPCB, PCBWay…)."
            )
        )
        act_gerber.triggered.connect(self.on_export_gerber)
        export_menu.addSeparator()
        act_kicad_net = self.act_export_kicad_netlist = export_menu.addAction(
            t("&KiCad Netlist (.net)…")
        )
        act_kicad_net.setToolTip(
            t(
                "Write the circuit as a KiCad Eeschema netlist (.net) with footprints, "
                "pin names and nets — ready to open in KiCad or re-import later."
            )
        )
        act_kicad_net.triggered.connect(self.on_export_kicad_netlist)
        act_spice_net = self.act_export_spice_netlist = export_menu.addAction(
            t("SP&ICE Netlist (.cir)…")
        )
        act_spice_net.setToolTip(
            t(
                "Write the circuit as a SPICE netlist (.cir) for ngspice or LTspice: "
                "ground mapped to node 0, R/C/L values normalised, and diode/transistor "
                "leads ordered by pin name."
            )
        )
        act_spice_net.triggered.connect(self.on_export_spice_netlist)
        act_firmware = self.act_export_firmware = export_menu.addAction(
            t("Firm&ware and Pin Map…")
        )
        act_firmware.setToolTip(
            t(
                "Generate pin headers (pins.h), an Arduino hardware smoke test (.ino), and "
                "a MicroPython pin module from the board's netlist."
            )
        )
        act_firmware.triggered.connect(self.on_export_firmware)
        file_menu.addSeparator()
        act_quit = file_menu.addAction(t("&Quit"))
        # Ctrl+Q rather than StandardKey.Quit: on Windows that standard key resolves to no
        # usable binding at all -- it reports itself as "Exit", a key almost no keyboard
        # has -- so Quit had no shortcut on the platform this is developed on. Qt maps
        # Ctrl to Cmd on macOS, so spelling it out costs nothing there.
        act_quit.setShortcut(QKeySequence("Ctrl+Q"))
        act_quit.triggered.connect(self.close)

        # Held on the window because their enabled state is now kept in step with the
        # history: an Undo that is greyed out says "there is nothing behind you" without
        # anyone having to press it to find out.
        self.act_undo = edit_menu.addAction(t("&Undo"))
        self.act_undo.setShortcut(QKeySequence.StandardKey.Undo)
        self.act_undo.triggered.connect(self.on_undo)
        self.act_redo = edit_menu.addAction(t("&Redo"))
        self.act_redo.setShortcut(QKeySequence("Ctrl+Shift+Z"))
        self.act_redo.triggered.connect(self.on_redo)
        # Their text carries the last command; the shortcut card names the action itself.
        for action, label in ((self.act_undo, t("&Undo")), (self.act_redo, t("&Redo"))):
            action.setProperty(SHORTCUT_LABEL, label)
        self.act_history = QAction(icons.icon("history"), t("Hist&ory…"), self)
        self.act_history.setShortcut(QKeySequence("Ctrl+H"))
        self.act_history.setToolTip(t("Open the undo/redo timeline and jump to any step."))
        self.act_history.triggered.connect(self.on_history)
        edit_menu.addAction(self.act_history)
        edit_menu.addSeparator()

        # A perfboard project repeats itself in a way a PCB does not -- eight identical
        # channels, the same RC pair at every op-amp -- and until this the only way to
        # build the second one was to place every part again by hand.
        edit_menu.setToolTipsVisible(True)
        self.act_copy = edit_menu.addAction(t("Cop&y"))
        self.act_copy.setShortcut(QKeySequence.StandardKey.Copy)
        self.act_copy.setToolTip(
            t(
                "Put the selected parts and copper on the clipboard as text, so a block can "
                "be pasted into another board, another window, or a bug report."
            )
        )
        self.act_copy.triggered.connect(self.on_copy)
        self.act_paste = edit_menu.addAction(t("&Paste"))
        self.act_paste.setShortcut(QKeySequence.StandardKey.Paste)
        self.act_paste.setToolTip(
            t(
                "Place the clipboard's block under the pointer. New references, no net "
                "claim: a copy of R1 is not R1, and its copper is not on R1's net."
            )
        )
        self.act_paste.triggered.connect(self.on_paste)
        self.act_duplicate = edit_menu.addAction(t("Dupl&icate"))
        self.act_duplicate.setShortcut(QKeySequence("Ctrl+D"))
        self.act_duplicate.setToolTip(
            t(
                "Copy and paste the selection in one step, beside itself and without "
                "touching the clipboard."
            )
        )
        self.act_duplicate.triggered.connect(self.on_duplicate)
        self.act_select_all = edit_menu.addAction(t("Select &All"))
        self.act_select_all.setShortcut(QKeySequence.StandardKey.SelectAll)
        self.act_select_all.setToolTip(
            t(
                "Every part on the board, or every symbol on the sheet when the sheet has "
                "the keyboard."
            )
        )
        self.act_select_all.triggered.connect(self.on_select_all)
        edit_menu.addSeparator()

        # The engine has had component.rotate and component.mirror since the first commit
        # and nothing in the window could reach them, so a part could only ever be placed
        # in the orientation it arrived in. Placing a DIP or an electrolytic without turning
        # it is not a real workflow.
        self.act_rotate_cw = edit_menu.addAction(t("Rotate &Clockwise"))
        self.act_rotate_cw.setShortcut(QKeySequence("R"))
        self.act_rotate_cw.triggered.connect(lambda: self.on_rotate_selection(90))
        self.act_rotate_ccw = edit_menu.addAction(t("Rotate Counter-clock&wise"))
        self.act_rotate_ccw.setShortcut(QKeySequence("Shift+R"))
        self.act_rotate_ccw.triggered.connect(lambda: self.on_rotate_selection(-90))
        self.act_mirror = edit_menu.addAction(t("&Mirror"))
        self.act_mirror.setShortcut(QKeySequence("M"))
        self.act_mirror.triggered.connect(self.on_mirror_selection)
        # Turned over onto the solder side, or back: one key from Mirror, because a part
        # under the board is the same part turned over, which mirrors it. Its words follow
        # the selection (``_refresh_selection_state``).
        self.act_side = edit_menu.addAction(t("Move to &Solder Side"))
        self.act_side.setShortcut(QKeySequence("Shift+M"))
        self.act_side.triggered.connect(self.on_side_selection)
        self.act_lock = edit_menu.addAction(t("Toggle &Lock"))
        self.act_lock.setShortcut(QKeySequence("L"))
        self.act_lock.triggered.connect(self.on_toggle_lock_selection)
        self.menu_board_align = edit_menu.addMenu(t("Alig&n on Board"))
        self.menu_board_align.setToolTipsVisible(True)
        self.act_board_align: dict[BoardAlignMode, QAction] = {}
        board_align_rows: tuple[tuple[BoardAlignMode, str, str], ...] = (
            ("left", t("Align &Left"), t("Line up the selected parts' left edges on the board.")),
            ("right", t("Align &Right"), t("Line up the selected parts' right edges on the board.")),
            ("top", t("Align &Top"), t("Line up the selected parts' top edges on the board.")),
            ("bottom", t("Align &Bottom"), t("Line up the selected parts' bottom edges on the board.")),
            (
                "distribute-h",
                t("Distribute &Horizontally"),
                t("Space the selected parts evenly left to right on the board."),
            ),
            (
                "distribute-v",
                t("Distribute &Vertically"),
                t("Space the selected parts evenly top to bottom on the board."),
            ),
        )
        for board_mode, align_label, align_tip in board_align_rows:
            align_act = self.menu_board_align.addAction(align_label)
            align_act.setToolTip(align_tip)
            align_act.triggered.connect(
                lambda _checked=False, m=board_mode: self.on_board_align(m)
            )
            self.act_board_align[board_mode] = align_act
        self.act_edit_delete = edit_menu.addAction(t("&Delete"))
        self.act_edit_delete.setShortcut(QKeySequence.StandardKey.Delete)
        self.act_edit_delete.triggered.connect(self.on_delete)
        # The board's own, for the bar over a part, its right-click menu and Properties: about
        # the board's selection, which they can be showing while the sheet has the keyboard.
        self.act_delete = QAction(t("&Delete"), self)
        self.act_delete.triggered.connect(self.on_delete_selection)
        edit_menu.addSeparator()
        # F2 as well as the double-click, because renaming is what F2 means in every file
        # manager and half the editors -- and because a part small enough to be fiddly to
        # double-click is exactly the one whose value nobody has typed yet.
        self.act_properties = edit_menu.addAction(t("Proper&ties…"))
        self.act_properties.setShortcut(QKeySequence("F2"))
        self.act_properties.setToolTip(
            t(
                "The part's reference and value. The value is what the build guide's bill "
                "of materials groups on, and nothing else in the window can set it."
            )
        )
        self.act_properties.triggered.connect(lambda: self.on_component_properties())
        self.act_change_part = edit_menu.addAction(t("C&hange Part…"))
        self.act_change_part.setToolTip(
            t(
                "Another package or another part from the library on the same holes: a "
                "3 mm LED for a 5 mm one, a resistor on a wider span. Its nets stay."
            )
        )
        self.act_change_part.triggered.connect(lambda: self.on_change_part())
        # A label is what a builder would write on the board with a marker: which terminal
        # takes the battery, where the module chain goes. Added where the view is looking,
        # then dragged; the right-click menu adds one exactly where it was clicked.
        self.act_add_label = edit_menu.addAction(t("Add La&bel…"))
        self.act_add_label.setToolTip(
            t(
                "Write something on the board — \"MOTOR 24V\" beside the terminal that "
                "takes it. Printed on the 1:1 sheet and in the guide's pictures; drag it "
                "into place, double-click it to change it."
            )
        )
        self.act_add_label.triggered.connect(lambda: self.on_add_board_label())

        #: Actions that act on the selection, so they can be greyed out when there is none.
        #: A menu item that silently does nothing is indistinguishable from a broken one.
        # Copy and Duplicate are here and Paste is not: Paste depends on what is on the
        # clipboard, which can change while this window is not looking, and an action
        # greyed out on a stale answer is worse than one that explains itself when pressed.
        self.selection_actions = (
            self.act_rotate_cw,
            self.act_rotate_ccw,
            self.act_mirror,
            self.act_side,
            self.act_lock,
            self.act_delete,
            self.act_copy,
            self.act_duplicate,
            self.act_properties,
        )
        for action in self.selection_actions:
            action.setEnabled(False)

        # Drawing a connection by hand is wiring: the tools open the Wiring menu.
        draw_menu = route_menu
        # The engine has had conductor.add since the first commit with nothing able to
        # reach it, so on a perfboard tool there was no way to run a wire or lay a solder
        # trace by hand -- only to accept the router's output whole or discard it.
        self.act_draw: dict[str, QAction] = {}
        #: Each tool's own tooltip, put back when a board that cannot take its copper is
        #: changed to one that can.
        self._draw_tips: dict[str, str] = {}
        for kind, label, shortcut, tip in (
            ("solder-trace", "&Solder Trace", "T",
             t("Join adjacent pads with solder. Orthogonal steps only — solder spans the "
               "0.6 mm gap to the next pad and not the 1.7 mm diagonal one. Click where "
               "the run starts and wherever it turns: every pad between is soldered. "
               "Enter, right-click or a double-click finishes.")),
            ("solder-trace-wired", "&Reinforced Solder Trace", "Shift+T",
             t("A solder trace laid over a tinned wire: about ten times lower resistance, "
               "and what a power or ground rail longer than five or six pads wants.")),
            ("bare-wire", "&Bare Wire", "W",
             t("Tinned wire on the solder side. Cannot cross other copper. Click where "
               "it starts and wherever it turns; Enter, right-click or a double-click "
               "finishes.")),
            ("insulated-wire", "&Insulated Wire", "Shift+W",
             t("May cross anything, at the cost of stripping it. Click where it starts "
               "and wherever it turns; Enter, right-click or a double-click finishes.")),
            ("top-jumper", "&Jumper Over the Parts", "J",
             t("An insulated wire on the component side, hopping over everything below. It "
               "takes room the parts would use.")),
        ):
            action = draw_menu.addAction(t(label))
            action.setCheckable(True)
            if shortcut:
                action.setShortcut(QKeySequence(shortcut))
            action.setToolTip(tip)
            action.triggered.connect(lambda checked, k=kind: self.on_draw_mode(k, checked))
            self.act_draw[kind] = action
            self._draw_tips[kind] = tip
        draw_menu.addSeparator()
        # The stripboard edit. It is in Draw because it is a board mode with the same
        # shape as the others -- arm it, click holes, Esc leaves -- even though it is the
        # only one that takes copper away rather than adding it.
        self.act_cut = draw_menu.addAction(t("C&ut Strip"))
        self.act_cut.setCheckable(True)
        self.act_cut.setShortcut(QKeySequence("X"))
        self.CUT_TOOLTIP = t(
            "Break the strip at a hole. The cut is drilled through the pad, so that hole "
            "has nothing to solder to afterwards — click a cut again to take it back."
        )
        self.act_cut.setToolTip(self.CUT_TOOLTIP)
        self.act_cut.triggered.connect(self.on_cut_mode)
        draw_menu.addSeparator()
        # Not "stop drawing" any more, because Escape has to leave whichever mode you are
        # in -- and placing a part is the one it silently did not. See on_stop_tool.
        act_stop_draw = draw_menu.addAction(t("Sto&p the Current Tool"))
        act_stop_draw.setShortcut(QKeySequence("Escape"))
        act_stop_draw.setToolTip(
            t("Leave any board mode: placing a part, drawing a conductor, connecting pins.")
        )
        act_stop_draw.triggered.connect(self.on_stop_tool)
        # The pointer, as a tool among the tools on the board (``_build_canvas_tools``):
        # lit while no other is armed, and pressing it is pressing Escape. No key of its
        # own -- Escape is the line above's, and a second action on it would make the key
        # ambiguous, which Qt answers by firing neither.
        self.act_select_tool = QAction(icons.icon("arrow"), t("Select"), self)
        self.act_select_tool.setCheckable(True)
        self.act_select_tool.setChecked(True)
        self.act_select_tool.setToolTip(
            t("Select and move parts. Esc comes back to it from any tool.")
        )
        self.act_select_tool.triggered.connect(lambda _checked=False: self.on_stop_tool())
        self.act_select_tool.triggered.connect(lambda _checked=False: self._sync_select_tool())

        place_menu = board_menu
        place_menu.addSeparator()
        self.act_autoplace = place_menu.addAction(t("&Rearrange Parts"))
        self.act_autoplace.setShortcut(QKeySequence("Ctrl+Shift+A"))
        self.act_autoplace.setToolTip(
            t(
                "Rearrange the unlocked parts to shorten the connections and make them "
                "solderable as traces rather than wires. Shows the result before applying it."
            )
        )
        self.act_autoplace.triggered.connect(self.on_autoplace)
        act_reroll = self.act_reroll = place_menu.addAction(t("&Try Another Arrangement"))
        act_reroll.setToolTip(
            t(
                "Search again from a different seed. Annealing is a random walk, so this is "
                "a real second answer rather than the same one twice."
            )
        )
        act_reroll.triggered.connect(self.on_try_another_arrangement)

        # A net could only ever arrive from a KiCad netlist, which quietly made a
        # schematic capture package a prerequisite for the ratsnest -- and so for
        # autoroute, LVS and the guide's continuity tests. This menu is the same intent,
        # entered by hand: name the net, then click the pins that are on it.
        net_menu = circuit_menu
        # FIRST, and on the toolbar, because it is the whole job in two clicks. Everything
        # below it exists for the cases this cannot cover -- naming a net before it has
        # pins, saying what it carries, taking a pin off one.
        self.act_connect = net_menu.addAction(t("&Connect Two Pins"))
        self.act_connect.setCheckable(True)
        self.act_connect.setShortcut(QKeySequence("C"))
        self.act_connect.setToolTip(
            t(
                "Click one pin, then another. They end up on the same net: an existing one if "
                "either pin is already on it, or a new one named for you if neither is."
            )
        )
        self.act_connect.triggered.connect(self.on_connect_tool)
        net_menu.addSeparator()
        act_new_net = net_menu.addAction(t("&New Net…"))
        self.act_new_net = act_new_net
        act_new_net.setShortcut(QKeySequence("Ctrl+Shift+N"))
        act_new_net.setToolTip(
            t("Name a net, then click its pins on the board. Nothing here needs KiCad.")
        )
        act_new_net.triggered.connect(self.on_new_net)
        self.act_add_pins = net_menu.addAction(t("&Add Pins to Net"))
        self.act_add_pins.setShortcut(QKeySequence("P"))
        self.act_add_pins.setToolTip(
            t(
                "Click each pin that belongs to the selected net. Right-click or Enter "
                "finishes, and the whole session goes on the history as one step."
            )
        )
        self.act_add_pins.triggered.connect(self.on_add_pins_to_net)
        self.act_finish_pins = net_menu.addAction(t("&Finish Adding Pins"))
        self.act_finish_pins.triggered.connect(self.on_finish_adding_pins)
        self.act_finish_pins.setEnabled(False)
        net_menu.addSeparator()
        self.act_edit_net = net_menu.addAction(t("&Edit Net…"))
        self.act_edit_net.setToolTip(
            t(
                "Name, class, and the current and voltage it carries — which nothing else in "
                "the application can set, and which DRC's capacity and creepage rules need."
            )
        )
        self.act_edit_net.triggered.connect(self.on_edit_net)
        self.act_disconnect_pins = net_menu.addAction(t("&Disconnect Selected Pins"))
        self.act_disconnect_pins.setToolTip(
            t(
                "Take the pins selected in the Nets panel off their net. Expand a net to "
                "see them."
            )
        )
        self.act_disconnect_pins.triggered.connect(self.on_disconnect_pins)
        self.act_delete_net = net_menu.addAction(t("De&lete Net"))
        self.act_delete_net.setToolTip(
            t(
                "Forget what the net was for. Copper already laid for it stays on the "
                "board, and Redo Wiring and Remove Out-of-Date Wiring leave it alone from "
                "then on."
            )
        )
        self.act_delete_net.triggered.connect(self.on_delete_net)
        #: Everything that needs a net picked in the Nets panel.
        self.net_actions = (
            self.act_add_pins,
            self.act_edit_net,
            self.act_disconnect_pins,
            self.act_delete_net,
        )
        for action in self.net_actions:
            action.setEnabled(False)

        # THE SHEET'S COMMANDS, where the menus are. They were a row of buttons on the
        # sheet's panel and nowhere else -- so none of them was behind ☰ or in Ctrl+K once
        # the row went onto the sheet. The same actions: a key, a menu entry and a button
        # cannot disagree about any of them.
        schematic_menu = circuit_menu
        # A part first, as a circuit starts; then connecting it.
        schematic_menu.insertAction(self.act_connect, self.act_sch_add)
        schematic_menu.addSeparator()
        sheet_tools = schematic_menu.addMenu(t("Drawing &Tools"))
        sheet_tools.setToolTipsVisible(True)
        for name in ("select", "wire", "label", "port", "text", "rectangle"):
            sheet_tools.addAction(self.act_sheet_tool[name])
        schematic_menu.addSeparator()
        schematic_menu.addAction(self.act_sch_rotate)
        schematic_menu.addAction(self.act_sch_mirror)
        schematic_menu.addAction(self.act_sch_delete)
        align_menu = schematic_menu.addMenu(t("Align and Distri&bute"))
        align_menu.setToolTipsVisible(True)
        self.act_sheet_align: dict[SheetAlignMode, QAction] = {}
        # Ctrl+Alt, the family Save Project (Ctrl+Alt+S) and Redo Wiring of the Selection
        # (Ctrl+Alt+R) already use, because the Ctrl+Shift letters are Qt's standard keys.
        # Two things can take one away and both leave the menu item working: on a layout
        # with AltGr, Windows reads Ctrl+Alt as AltGr, so a letter that types a character
        # there (none of H, V or N on the Turkish or US-International layouts) types it;
        # and some graphics drivers keep Ctrl+Alt+arrows to rotate the screen.
        align_rows: tuple[tuple[SheetAlignMode, str, str, str], ...] = (
            ("left", t("Align &Left"), "Ctrl+Alt+Left", t("Line up the selected symbols' left edges on the sheet.")),
            ("right", t("Align &Right"), "Ctrl+Alt+Right", t("Line up the selected symbols' right edges on the sheet.")),
            ("top", t("Align &Top"), "Ctrl+Alt+Up", t("Line up the selected symbols' top edges on the sheet.")),
            ("bottom", t("Align &Bottom"), "Ctrl+Alt+Down", t("Line up the selected symbols' bottom edges on the sheet.")),
            ("distribute-h", t("Distribute &Horizontally"), "Ctrl+Alt+H", t("Space the selected symbols evenly left to right on the sheet.")),
            ("distribute-v", t("Distribute &Vertically"), "Ctrl+Alt+V", t("Space the selected symbols evenly top to bottom on the sheet.")),
        )
        for mode, label, shortcut, tip in align_rows:
            action = align_menu.addAction(label)
            action.setShortcut(QKeySequence(shortcut))
            action.setToolTip(tip)
            action.triggered.connect(lambda _checked=False, m=mode: self.on_sheet_align(m))
            self.act_sheet_align[mode] = action
        self.act_sheet_renumber = schematic_menu.addAction(t("Ren&umber Parts"))
        self.act_sheet_renumber.setShortcut(QKeySequence("Ctrl+Alt+N"))
        self.act_sheet_renumber.setToolTip(
            t("Renumber every part left to right, top to bottom on the sheet in one undo step.")
        )
        self.act_sheet_renumber.triggered.connect(self.on_sheet_renumber)
        schematic_menu.addSeparator()
        self.act_insert_snippet = schematic_menu.addAction(
            icons.icon("blocks"), t("In&sert Circuit Block…")
        )
        self.act_insert_snippet.setShortcut(QKeySequence("Ctrl+Shift+B"))
        self.act_insert_snippet.setToolTip(
            t("Insert a reusable subcircuit (7805, relay driver, NE555, I2C pull-ups, or saved blocks).")
        )
        self.act_insert_snippet.triggered.connect(self.on_insert_snippet)
        self.act_save_snippet = schematic_menu.addAction(
            icons.icon("star"), t("Save Selection as Circuit Bloc&k…")
        )
        self.act_save_snippet.setToolTip(
            t("Save the selected parts and their shared nets as a reusable circuit block.")
        )
        self.act_save_snippet.triggered.connect(self.on_save_snippet)
        schematic_menu.addSeparator()
        self.act_simulate = schematic_menu.addAction(icons.icon("simulate"), t("Si&mulate…"))
        self.act_simulate.setIconText(bare(self.act_simulate.text()).rstrip("…."))
        self.act_simulate.setShortcut(QKeySequence("F9"))
        self.act_simulate.setToolTip(
            t(
                "Switch the board on: watch its LEDs and voltages, press its buttons, and see "
                "which parts would overheat. Parts with no model are listed."
            )
        )
        self.act_simulate.triggered.connect(self.on_simulate)
        schematic_menu.addSeparator()
        schematic_menu.addAction(self.act_sch_auto)
        schematic_menu.addAction(self.act_sch_fit)
        schematic_menu.addAction(self.act_sch_float)
        # Putting the sheet's parts on the board is the board's first step.
        board_menu.insertAction(self.act_autoplace, self.act_sch_place)
        self.menu_circuit = circuit_menu
        self.menu_board = board_menu
        self.menu_sheet_tools = sheet_tools

        route_menu.addSeparator()
        self.act_autoroute = route_menu.addAction(t("&Auto-wire Everything"))
        self.act_autoroute.setShortcut(QKeySequence("Ctrl+R"))
        self.act_autoroute.setToolTip(
            t("Wire every connection not wired yet, in the Wiring Style. The copper already "
              "there stays, and one Ctrl+Z takes back what it lays. When everything is "
              "wired, it offers to wire it all again.")
        )
        self.act_autoroute.triggered.connect(self.on_autoroute_all)
        self.act_route_selected = route_menu.addAction(t("Auto-wire the S&election"))
        self.act_route_selected.setShortcut(QKeySequence("Ctrl+Shift+R"))
        self.act_route_selected.setToolTip(
            t("Wire only the connections of the parts or nets selected, and leave the rest.")
        )
        self.act_route_selected.triggered.connect(self.on_route_selection)
        # HOW the board gets built is the builder's call, not the tool's. The default cost
        # table encodes one opinion and on a populated board it comes out as wire almost
        # everywhere -- 4 traces against 10 wires on the NE555 fixture -- because R5'
        # proximity risk at 12 a hole prices a trace out exactly where traces are wanted.
        # See router.RoutingStyle for the measurements.
        style_menu = route_menu.addMenu(t("Wiring St&yle"))
        style_menu.setToolTipsVisible(True)
        #: What each of the two style menus is for, said again when a board with its own
        #: planner has said what it is not for (``_refresh_actions``).
        self._style_menu_tips = {
            "style": t("What Auto-wire reaches for first: solder traces, wires, bent legs, or a "
                       "balance of them."),
            "crossing": t("What a solder trace does where it meets copper it may not cross."),
        }
        style_menu.menuAction().setToolTip(self._style_menu_tips["style"])
        self.style_menu = style_menu
        self.act_style: dict[str, QAction] = {}
        for style, label, tip in (
            ("best", t("&Try each and keep the best"),
             t("Wire the board once with every style, measure what each would cost to "
               "build — traces, wires, wire length, bridging risk — and keep the best. "
               "Takes about as long as wiring it twice; the comparison is reported.")),
            ("solder", t("&Solder trace where possible"),
             t("Every connection a solder trace can make, IS one — wire only where a trace "
               "physically cannot get there. A short jumper carries a run over anything it "
               "must cross. On the NE555 example: all 14 connections, not one wire.")),
            ("balanced", t("&Balanced"),
             t("No commitment: weigh each kind of connection on its own cost and take the "
               "cheapest each time. The default. On a populated board this comes out as "
               "wire far more often than people expect.")),
            ("wire", t("&Wire where possible"),
             t("For anyone assembling with wire: every connection a wire can make is a "
               "wire, including the rails. Solder only where a wire cannot reach.")),
            ("lead-bend", t("Bend component &legs where possible"),
             t("Fold a component's own leg to a nearby hole first, then solder, then wire. "
               "The cheapest connection there is — no wire to cut, and already soldered "
               "at one end.")),
        ):
            action = style_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(style == self._routing_style)
            action.setToolTip(tip)
            action.triggered.connect(lambda _checked, s=style: self.on_routing_style(s))
            self.act_style[style] = action

        # What a trace does where it meets something it may not cross. A judgement about the
        # builder like the style, and a separate one: somebody who prefers solder may still
        # take a jumper over a crossing, or may take no wire at all. See router.CrossingPolicy.
        crossing_menu = route_menu.addMenu(t("When a Trace Must &Cross"))
        crossing_menu.setToolTipsVisible(True)
        crossing_menu.menuAction().setToolTip(self._style_menu_tips["crossing"])
        self.crossing_menu = crossing_menu
        self.act_crossing: dict[str, QAction] = {}
        for policy, label, tip in (
            ("hop", t("&Hop over it with a short jumper"), t(
                "Solder trace as far as it goes, and one short insulated jumper over each "
                "thing it may not cross — what somebody building by hand does. Most of the "
                "run is solder and only the crossing costs a piece of wire. The default.")),
            ("wire", t("Make the whole connection one &wire"), t(
                "A connection that has to cross something becomes one insulated wire from "
                "end to end, for anybody who would rather run one clean wire than solder up "
                "to a jumper.")),
            ("refuse", t("&Never use wire; leave it unwired"), t(
                "No wire of any kind, whichever wiring style is chosen: solder traces "
                "only. A connection a trace cannot make is left unwired and named, rather "
                "than made with wire you did not ask for. On a crowded board that can be "
                "several, and moving parts is usually the answer.")),
        ):
            action = crossing_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(policy == self._crossing_policy)
            action.setToolTip(tip)
            action.triggered.connect(lambda _checked, p=policy: self.on_crossing_policy(p))
            self.act_crossing[policy] = action

        # HOW a wire is laid, which is a separate question from WHICH primitive is chosen
        # and applies to every style: straight (0 bends), at most one L-bend (for stiff
        # solid-core wire without zigzags), or multi-bend along the grid.
        self._wire_shape_tip = t(
            "How auto-wire shapes each wire: completely straight (0 bends), at most one "
            "90° L-bend for stiff solid-core wire (no zigzags), or multi-bend along the grid."
        )
        wire_shape_menu = route_menu.addMenu(t("Wire S&hape"))
        wire_shape_menu.setToolTipsVisible(True)
        wire_shape_menu.menuAction().setToolTip(self._wire_shape_tip)
        self.wire_shape_menu = wire_shape_menu
        self.act_wire_shape: dict[str, QAction] = {}
        shape_choices: tuple[tuple[WirePath, str, str], ...] = (
            (
                "straight",
                t("&Straight (no bends)"),
                t(
                    "One straight run from pad to pad with zero bends — best for pre-cut "
                    "straight jumpers or flexible hookup wire pulled point to point."
                ),
            ),
            (
                "l-bend",
                t("Straight or single &L-bend (max 1 bend)"),
                t(
                    "Straight along a row or column, or at most one 90° L-bend — never "
                    "produces multi-bend zigzags. Ideal for stiff solid-core wire."
                ),
            ),
            (
                "grid",
                t("Along the &grid (multi-bend)"),
                t(
                    "Route wires square to the grid with two or more bends when needed to "
                    "step around pads and components — best for flexible wire."
                ),
            ),
        )
        for shape, label, tip in shape_choices:
            action = wire_shape_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(shape == self._wire_path)
            action.setToolTip(tip)
            action.triggered.connect(lambda _checked, s=shape: self.on_wire_path(s))
            self.act_wire_shape[shape] = action

        # Which faces: a separate question from how a wire is laid, and like it a setting of
        # the window, not of the board.
        self.act_both_faces = route_menu.addAction(t("Wire on Both &Faces"))
        self.act_both_faces.setCheckable(True)
        self.act_both_faces.setChecked(self._both_faces)
        self._both_faces_tip = t(
            "Every net may use the component side too, changing face through a pad with no "
            "pin where that is shorter. Off, the wiring stays on the solder side, except a "
            "net whose Face is the component side."
        )
        self.act_both_faces.setToolTip(self._both_faces_tip)
        self.act_both_faces.toggled.connect(self.on_both_faces)

        route_menu.addSeparator()
        # Rip-up and re-route is a SEPARATE verb from autoroute, and deliberately not what
        # Ctrl+R does: autoroute completes a board, this one discards work to rebuild it.
        # See autoroute.ReroutePlan for the measurement that made it necessary.
        self.act_reroute_all = route_menu.addAction(t("Redo All &Wiring"))
        self.act_reroute_all.setToolTip(
            t(
                "Remove the wiring and lay it again from nothing. Use this after moving "
                "parts: Auto-wire only adds, so it leaves the copper laid out for where "
                "things used to be. Hand-drawn copper with no net is never touched."
            )
        )
        self.act_reroute_all.triggered.connect(lambda: self.on_reroute(None))
        self.act_reroute_selected = route_menu.addAction(t("Redo Wiring of the Se&lection"))
        self.act_reroute_selected.setShortcut(QKeySequence("Ctrl+Alt+R"))
        self.act_straighten_wires = route_menu.addAction(t("Strai&ghten All Bent Wires"))
        self.act_straighten_wires.setToolTip(
            t(
                "Remove all bends from every bent wire on this board so each runs straight "
                "from end to end in one Undo step. Bare wires that would cross another net "
                "are upgraded to insulated automatically."
            )
        )
        self.act_straighten_wires.triggered.connect(lambda: self.on_straighten_wires())
        self.act_reroute_selected.setToolTip(
            t("Take up the wiring of the selected parts or nets and lay it again. Asked "
              "first; one Ctrl+Z puts it back.")
        )
        self.act_reroute_selected.triggered.connect(self.on_reroute_selection)
        route_menu.addSeparator()
        self.act_clear_strays = route_menu.addAction(t("Remove Ou&t-of-Date Wiring"))
        self.act_clear_strays.setToolTip(
            t("Take up copper joined to nothing: what a moved part leaves behind at its old "
              "pins.")
        )
        self.act_clear_strays.triggered.connect(self.on_clear_strays)
        self.act_remove_all_wiring = route_menu.addAction(t("Remo&ve All Wiring…"))
        self.act_remove_all_wiring.setToolTip(
            t(
                "Take up all wiring on the board's nets, leaving hand-drawn copper with no "
                "net untouched. Asked first; one Ctrl+Z puts it back."
            )
        )
        self.act_remove_all_wiring.triggered.connect(self.on_remove_all_wiring)
        route_menu.addSeparator()
        # What the last route changed, without taking it away to see: Ctrl+Z was the only
        # comparison there was.
        self.act_compare_before = route_menu.addAction(t("Co&mpare With Before"))
        self.act_compare_before.setCheckable(True)
        self.act_compare_before.setEnabled(False)
        self.act_compare_before.setToolTip(
            t("Draw the wiring as it was before the last Auto-wire or Redo Wiring, dashed, "
              "over the wiring there now.")
        )
        self.act_compare_before.toggled.connect(self._on_compare_before)

        # THE FOUR VIEWS OF THE DESIGN FIRST, AND THEY ARE NUMBERED IN THAT ORDER.
        # Board, schematic, 3D, guide -- the things this application is FOR -- then the
        # three panels that describe them. The board and the sheet used to be the two with
        # no number at all, because they were the two that were not panels.
        #
        # EACH ONE BRINGS ITS VIEW FORWARD AND NEVER PUTS IT AWAY. They were the docks' own
        # toggleViewActions, lit while the panel was open -- and open is not in front: the
        # board and the sheet start stacked in one tab group, so both buttons were lit, and
        # pressing Board to get to the board CLOSED it. Ctrl+1, labelled "Show Board", did
        # the same. Opening and closing a view is the Panels submenu below, where a check
        # mark says which are open; a view panel that is not tabbed also has its close box.
        def view_action(text: str, key: str, tip: str, show: Callable[[], None]) -> QAction:
            action = QAction(text, self)
            action.setShortcut(QKeySequence(key))
            action.setToolTip(tip)
            action.triggered.connect(lambda _checked=False: show())
            view_menu.addAction(action)
            return action

        menu_section(view_menu, t("Go to"))
        self.act_show_board = view_action(
            t("Show &Board"),
            "Ctrl+1",
            t(
                "The board itself (Ctrl+1). A panel like every other one: drag it beside "
                "the schematic, or out of the window altogether."
            ),
            self.show_board,
        )
        self.act_show_schematic = view_action(
            t("Show &Schematic"),
            "Ctrl+2",
            t(
                "The circuit (Ctrl+2). Clicking a symbol selects that part on the board; "
                "clicking a wire highlights its net."
            ),
            self.show_schematic,
        )
        self.act_show_3d = view_action(
            t("Show &3D View"),
            "Ctrl+3",
            t(
                "The board in 3D (Ctrl+3). It is drawn only while its tab is in front: it "
                "is the most expensive view in the window to keep up to date."
            ),
            lambda: self._raise_view(self.dock_3d),
        )
        self.act_show_guide = view_action(
            t("Show B&uild Guide"),
            "Ctrl+4",
            t(
                "The soldering order, in the window: shortest part first, jumpers before "
                "whatever stands on them, ICs last. Picking a step shows it on the board."
            ),
            lambda: self._raise_view(self.dock_guide),
        )
        # The switches themselves, which say which views are open and put one away.
        self.act_board_panel = self.dock_board.toggleViewAction()
        self.act_schematic = self.dock_schematic.toggleViewAction()
        self.act_3d = self.dock_3d.toggleViewAction()
        self.act_guide_panel = self.dock_guide.toggleViewAction()
        menu_section(view_menu, t("Panels"))
        # The four that describe the design rather than draw it. Closing one from its
        # title bar used to leave no route back but a right-click on the menu bar, which
        # nobody finds.
        self.act_parts_panel = self.dock_library.toggleViewAction()
        self.act_parts_panel.setText(t("Show &Library"))
        self.act_parts_panel.setShortcut(QKeySequence("Ctrl+5"))
        view_menu.addAction(self.act_parts_panel)
        self.act_nets_panel = self.dock_nets.toggleViewAction()
        self.act_nets_panel.setText(t("Show &Nets"))
        self.act_nets_panel.setShortcut(QKeySequence("Ctrl+6"))
        view_menu.addAction(self.act_nets_panel)
        # Opens and folds the Problems drawer, which is always there (``set_problems_open``).
        self.act_drc_panel = QAction(self)
        self.act_drc_panel.setCheckable(True)
        self.act_drc_panel.toggled.connect(self.set_problems_open)
        # Ctrl+7 and the menu, as a click on the bar: opened by hand, to the first problem.
        self.act_drc_panel.triggered.connect(
            lambda checked: self._go_to_first_problem() if checked else None
        )
        self.act_drc_panel.setText(t("Show &Problems"))
        self.act_drc_panel.setShortcut(QKeySequence("Ctrl+7"))
        view_menu.addAction(self.act_drc_panel)
        self.act_part_list_panel = self.dock_part_list.toggleViewAction()
        self.act_part_list_panel.setText(t("Show P&arts"))
        self.act_part_list_panel.setShortcut(QKeySequence("Ctrl+8"))
        view_menu.addAction(self.act_part_list_panel)
        self.act_bom_summary = view_menu.addAction(t("BOM and Wire Summar&y…"))
        self.act_bom_summary.setToolTip(
            t(
                "Inspect parts and wire cut lengths side by side, highlight items on the "
                "board, straighten bent wires, and copy or export CSV."
            )
        )
        self.act_bom_summary.triggered.connect(self.on_bom_summary)
        self.act_board_analytics = view_menu.addAction(
            icons.icon("analytics"), t("Board Analyti&cs…")
        )
        self.act_board_analytics.setToolTip(
            t("Health score, hole utilization, conductor breakdown, and net resistance/loss estimate.")
        )
        self.act_board_analytics.triggered.connect(self.on_board_analytics)
        view_menu.addSeparator()
        layout_menu = view_menu.addMenu(t("Wor&kspace Layout"))
        layout_menu.setToolTipsVisible(True)
        for preset_key, preset_label, preset_tip in (
            ("single", t("&Single View (Tabbed)"), t("All four views tabbed in the main area.")),
            ("sch-board", t("Schematic + &Board"), t("Place the schematic beside the board.")),
            ("board-3d", t("Board + &3D View"), t("Place the 3D view beside the board.")),
            ("bench", t("Bench Mode (&Guide + 3D)"), t("Place the build guide beside the 3D view.")),
        ):
            act_layout = layout_menu.addAction(preset_label)
            act_layout.setToolTip(preset_tip)
            act_layout.triggered.connect(
                lambda _c=False, pk=preset_key: self.on_workspace_layout(pk)
            )
        panels = view_menu.addMenu(t("Panels"))
        panels.setToolTipsVisible(True)
        for toggle in (self.act_board_panel, self.act_schematic, self.act_3d, self.act_guide_panel):
            panels.addAction(toggle)
        act_reset_layout = view_menu.addAction(t("&Reset the Panel Layout"))
        act_reset_layout.setToolTip(
            t(
                "Put every panel back where it opens on a new installation. A window "
                "rearranged into a corner has no other way back."
            )
        )
        act_reset_layout.triggered.connect(self.on_reset_layout)
        menu_section(view_menu, t("Canvas"))
        act_flip = view_menu.addAction(t("Flip Board (component side / solder side)"))
        self.act_flip = act_flip
        act_flip.setShortcut(QKeySequence("Ctrl+F"))
        act_flip.triggered.connect(self.on_flip_board)
        self.act_split_2d_3d = QAction(icons.icon("split-view"), t("Split 2D + 3D"), self)
        self.act_split_2d_3d.setCheckable(True)
        self.act_split_2d_3d.setShortcut(QKeySequence("Ctrl+Shift+3"))
        self.act_split_2d_3d.setToolTip(t("Show the 2D board and 3D view side by side."))
        self.act_split_2d_3d.triggered.connect(self.on_toggle_split_2d_3d)
        # On the window too: its button is on the 3D view, and its key worked only from there.
        self.addAction(self.act_split_2d_3d)
        act_fit: QAction = view_menu.addAction(t("&Fit Board"))
        self.act_fit = act_fit
        act_fit.setShortcut(QKeySequence("Ctrl+0"))
        act_fit.triggered.connect(self.on_fit)
        self.act_zoom_in = view_menu.addAction(t("Zoom &In"))
        self.act_zoom_in.setShortcut(QKeySequence.StandardKey.ZoomIn)
        self.act_zoom_in.triggered.connect(lambda: self.on_zoom(1.25))
        self.act_zoom_out = view_menu.addAction(t("Zoom &Out"))
        self.act_zoom_out.setShortcut(QKeySequence.StandardKey.ZoomOut)
        self.act_zoom_out.triggered.connect(lambda: self.on_zoom(1 / 1.25))
        # THE WAY OUT FOR WHOEVER THE WHEEL RULE GETS WRONG. A trackpad is recognised only by
        # what only a trackpad sends (``canvasinput``), and on Windows it sends nothing of
        # the kind -- so there two fingers zoom like a wheel unless this says otherwise.
        wheel_menu = settings_menu.addMenu(t("Mouse Wheel"))
        wheel_menu.setToolTipsVisible(True)
        self.menu_wheel = wheel_menu
        self.act_wheel: dict[bool, QAction] = {}
        for scrolls, label, tip in (
            (False, t("&Zooms"), t("The wheel zooms about the pointer; a trackpad that says it is one pans.")),
            (
                True,
                t("&Scrolls (Ctrl+Wheel Zooms)"),
                t("The wheel and two fingers on a trackpad move the board; Ctrl+wheel or a pinch zooms."),
            ),
        ):
            action = wheel_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(not scrolls)
            action.setToolTip(tip)
            action.triggered.connect(lambda _checked=False, s=scrolls: self.on_wheel_scrolls(s))
            self.act_wheel[scrolls] = action
        view_menu.addSeparator()

        # What the board shows, in one submenu -- the same menu the board's corner opens
        # as Show (``_build_canvas_tools``), so the two cannot list different things.
        shown_menu = view_menu.addMenu(t("Sho&w on the Board"))
        shown_menu.setToolTipsVisible(True)
        self.menu_show = shown_menu
        self.act_ratsnest = shown_menu.addAction(t("Show &Missing Connections"))
        self.act_ratsnest.setCheckable(True)
        self.act_ratsnest.setChecked(True)
        self.act_ratsnest.setShortcut(QKeySequence("Ctrl+E"))
        self.act_ratsnest.toggled.connect(self.scene.set_show_ratsnest)
        self.act_rulers = shown_menu.addAction(t("Show Hole &Addresses"))
        self.act_rulers.setCheckable(True)
        self.act_rulers.setChecked(True)
        self.act_rulers.toggled.connect(self.scene.set_show_rulers)
        # ON by default: which way of a terminal is 24V and which pin of a devkit is GPIO4
        # is the thing the board is wired by. Off while placing or routing a crowded board,
        # where the names are clutter.
        self.act_pin_names = shown_menu.addAction(t("Sho&w Pin Names"))
        self.act_pin_names.setCheckable(True)
        self.act_pin_names.setChecked(True)
        self.act_pin_names.setToolTip(
            t(
                "Print each part's pin names beside its pins, on the board and in 3D. Turn "
                "it off while placing or wiring a crowded board."
            )
        )
        self.act_pin_names.toggled.connect(self._on_toggle_pin_names)
        # OFF by default: the reference is the name a part is found by, and on a crowded
        # board the values are clutter. On to check the board against the build at a glance,
        # and on the 1:1 print, which is read at the bench (#11).
        self.act_values = shown_menu.addAction(t("Show Part Val&ues"))
        self.act_values.setCheckable(True)
        self.act_values.setToolTip(
            t(
                "Print each part's value after its reference — 4k7, 100n, 1N4148 — on the "
                "board and on the 1:1 print, to check the board against the build at a glance."
            )
        )
        self.act_values.toggled.connect(self.scene.set_show_values)
        self.act_board_labels = shown_menu.addAction(t("Show Labels on &the Board"))
        self.act_board_labels.setCheckable(True)
        self.act_board_labels.setChecked(True)
        self.act_board_labels.setToolTip(
            t("Show the labels written on the board, on the board and in 3D.")
        )
        self.act_board_labels.toggled.connect(self._on_toggle_board_labels)
        # ON by default: Auto-wire lays its wires on the solder side, and from the
        # component side, where the window opens, a board with them hidden looks the same
        # before and after it -- the newcomer walkthrough's first stall. Drawn dimmed with a
        # dark edge, a PCB tool's back layer (``ConductorItem._paint_back_layer``). Off, for
        # somebody placing parts on a busy board who wants the far face out of the way.
        self.act_far_side = shown_menu.addAction(t("&Copper on the Far Side"))
        self.act_far_side.setCheckable(True)
        self.act_far_side.setChecked(True)
        self.act_far_side.setToolTip(
            t(
                "Draw the copper on the face you are NOT looking at through the board, dimmed. "
                "Turned off, only a selected wire or a lit net's shows."
            )
        )
        self.act_far_side.toggled.connect(self.scene.set_show_far_side)
        # ON by default: which wire is GND and which is OUT is the question a board full of
        # wires is read with. N, beside the M of Measure, takes them off and back on in one
        # key for a crowded corner; the names go by themselves zoomed out, and come back on
        # every run zoomed in (``view2d.NET_NAME_EVERY_RUN_SCALE``).
        self.act_net_names = shown_menu.addAction(t("&Net Names on Wires"))
        self.act_net_names.setCheckable(True)
        self.act_net_names.setShortcut(QKeySequence("N"))
        self.act_net_names.setToolTip(
            t(
                "Write each net's name on its wires and solder runs: once per net with the "
                "board in view, on every long run zoomed in. Never on the far face's copper."
            )
        )
        self.act_net_names.toggled.connect(self.scene.set_show_net_names)
        self.act_net_names.setChecked(True)
        # ON by default: a battery, a motor and an emergency stop on three pairs of wires
        # were three identical bundles leaving the edge. Drawn as what they are, at their
        # own size, beside the board (``offboard``); off, for a board being routed in a
        # small window. The screen only -- every print and export is the board alone.
        self.act_off_board = shown_menu.addAction(t("Parts &Off the Board"))
        self.act_off_board.setCheckable(True)
        self.act_off_board.setToolTip(
            t(
                "Draw what each part on wires or on a cable is — the battery, the display, "
                "the button — at its own size beside the board, its wires running to it. "
                "Drag one to put it somewhere else. The screen only: prints and exports "
                "show the board alone."
            )
        )
        self.act_off_board.toggled.connect(self.scene.set_show_off_board)
        self.act_off_board.setChecked(True)
        self.act_net_spotlight = shown_menu.addAction(
            icons.icon("spotlight"), t("Net Spotli&ght")
        )
        self.act_net_spotlight.setCheckable(True)
        self.act_net_spotlight.setChecked(self._net_spotlight)
        self.scene.set_net_spotlight(self._net_spotlight)
        self.schematic_view.set_net_spotlight(self._net_spotlight)
        self.act_net_spotlight.setShortcut(QKeySequence("H"))
        self.act_net_spotlight.setToolTip(
            t("Dim every other net and part so the highlighted net stands out clearly.")
        )
        self.act_net_spotlight.toggled.connect(self.on_net_spotlight)

        # Perfboard work is full of distances that have to be right before anything is
        # soldered -- how far apart to bend a resistor's legs, whether a TO-220 clears
        # the capacitor beside it -- and every one of them was countable off the ruler
        # and none of them readable. The tool changes nothing on the board, which is why
        # it is in View rather than Draw.
        self.act_measure = view_menu.addAction(t("Measure &Distance"))
        self.act_measure.setCheckable(True)
        self.act_measure.setShortcut(QKeySequence("Ctrl+M"))
        self.act_measure.setToolTip(
            t(
                "Click two holes. Says how many holes across they are, how far apart in mm, "
                "and how many steps of solder trace it would take to join them — three "
                "different numbers that answer three different questions."
            )
        )
        self.act_measure.toggled.connect(self.on_measure_mode)

        edit_menu.addSeparator()
        act_go_to = edit_menu.addAction(t("&Go to Part…"))
        act_go_to.setShortcut(QKeySequence("Ctrl+G"))
        act_go_to.setToolTip(
            t(
                "Find a part by reference, value or package and centre the view on it. On "
                "a dense board there is otherwise no way to answer “where is R37”."
            )
        )
        act_go_to.triggered.connect(self.on_go_to_part)
        view_menu.addSeparator()

        self.act_exploded = view_menu.addAction(icons.icon("exploded"), t("E&xploded View"))
        self.act_exploded.setCheckable(True)
        self.act_exploded.setToolTip(
            t("Lift every part off the board, with a line down to the holes it goes in.")
        )
        self.act_exploded.toggled.connect(self.on_toggle_exploded)
        self.act_3d_xray = view_menu.addAction(icons.icon("xray"), t("X-Ray 3D Bodi&es"))
        self.act_3d_xray.setCheckable(True)
        self.act_3d_xray.setToolTip(
            t("Make 3D component bodies translucent to inspect pads, leads, and wires beneath them.")
        )
        self.act_3d_xray.toggled.connect(self.on_toggle_3d_xray)
        self.act_3d_ceiling = view_menu.addAction(
            icons.icon("ceiling"), t("Show &Height Limit Plane")
        )
        self.act_3d_ceiling.setCheckable(True)
        self.act_3d_ceiling.setChecked(self._3d_ceiling)
        self.act_3d_ceiling.setToolTip(
            t("Draw a translucent ceiling plane in 3D when a height limit is set.")
        )
        self.act_3d_ceiling.toggled.connect(self.on_toggle_3d_ceiling)
        act_reset_3d = view_menu.addAction(icons.icon("camera"), t("Reset 3D Ca&mera"))
        act_reset_3d.triggered.connect(self.on_reset_3d_camera)
        self.act_reset_3d = act_reset_3d

        view_menu.addSeparator()
        view_menu.addAction(self.act_settings)
        # The interface could be told to speak Turkish only by an environment variable or
        # a command-line flag -- which is to say, not by anybody running the application
        # the way applications are run. The catalogue has existed the whole time.
        language_menu = settings_menu.addMenu(t("Lan&guage"))
        self.act_language: dict[str, QAction] = {}
        # Each language by its OWN name, not translated: somebody who cannot read the
        # language the window is in has to recognise the one they can.
        for code, label in (("en", "English"), ("tr", "Türkçe"), ("zh", "中文")):
            action = language_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(code == current_language())
            action.triggered.connect(lambda _checked, c=code: self.on_language(c))
            self.act_language[code] = action
        # Beside the language, but applied live: no restart and no confirmation box.
        theme_menu = settings_menu.addMenu(t("&Theme"))
        self.act_theme: dict[str, QAction] = {}
        for name, label in (("dark", t("&Dark")), ("light", t("&Light"))):
            action = theme_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(name == theme.ACTIVE.name)
            action.triggered.connect(lambda _checked, n=name: self.on_theme(n))
            self.act_theme[name] = action
        self.act_reduce_motion = settings_menu.addAction(t("R&educe Motion"))
        self.act_reduce_motion.setCheckable(True)
        self.act_reduce_motion.setChecked(motion.reduced())
        self.act_reduce_motion.setToolTip(
            t("Turn off interface animations so changes land immediately.")
        )
        self.act_reduce_motion.toggled.connect(self.on_reduce_motion)

        settings_menu.addSeparator()
        # The board says its own mask and finish (Board.mask / Board.finish); this is the
        # override, "draw every board as ...", for someone matching a screenshot to a board
        # in another colour -- see ui/boardcolors.py.
        colour_menu = settings_menu.addMenu(t("Board &Colour"))
        colour_menu.setToolTipsVisible(True)
        self.act_colour: dict[str, QAction] = {}
        follow = colour_menu.addAction(t("As the &Board Says"))
        follow.setCheckable(True)
        follow.setChecked(True)
        follow.setToolTip(
            t(
                "The mask and finish the board says it has. One that says nothing is drawn "
                "as its material is sold: green and tinned for FR-4, bare copper on phenolic."
            )
        )
        follow.triggered.connect(lambda: self.on_board_colour(None))
        self.act_colour[""] = follow
        colour_menu.addSeparator()
        for scheme in BOARD_SCHEMES:
            action = colour_menu.addAction(t(scheme.label))
            action.setCheckable(True)
            action.triggered.connect(lambda _c, k=scheme.key: self.on_board_colour(k))
            self.act_colour[scheme.key] = action
        # Home's own "show at start" box, as an action, so Settings and the palette have it.
        settings_menu.addSeparator()
        self.act_start_on_home = settings_menu.addAction(t("Start on &Home"))
        self.act_start_on_home.setCheckable(True)
        self.act_start_on_home.setChecked(_stored_bool(app_settings(), SHOW_WELCOME_KEY, True))
        self.act_start_on_home.setToolTip(
            t("Open on Home, with the examples and the boards you had open last.")
        )
        self.act_start_on_home.toggled.connect(self._on_start_on_home)

        # EVERY menu is kept referenced here, and it is not tidiness. QMenuBar.addMenu
        # returns a QMenu that PySide hands to Python to own; with only a local holding it,
        # the garbage collector is free to destroy the C++ menu the moment this method
        # returns, and what is left in the menu bar is an action pointing at nothing. It
        # survived this long because nothing ever walked the menu bar afterwards -- the
        # shortcut card does, and found a destroyed QMenu on the first attempt.
        self._menus = [
            file_menu, self.menu_recent, export_menu, edit_menu, circuit_menu, sheet_tools,
            align_menu, board_menu, route_menu, style_menu, view_menu, shown_menu,
            language_menu, colour_menu, help_menu, wheel_menu, settings_menu, theme_menu,
            layout_menu,
        ]
        #: The menu bar's own menus, in its order: what ☰ holds (``_build_header``).
        self._top_menus = (
            file_menu, edit_menu, circuit_menu, board_menu, route_menu, view_menu, help_menu,
        )
        # F1 is help for what is under the pointer, as everywhere else; the shortcut card,
        # which F1 used to open, is Ctrl+/ (ui/helpcards.py).
        act_help = help_menu.addAction(t("Help for What's Under the &Pointer"))
        act_help.setShortcut(QKeySequence("F1"))
        act_help.setToolTip(t("Point at a panel or a tool and press F1 to read what it is."))
        act_help.triggered.connect(lambda _checked=False: self._hang_help().show_card(self))
        act_whats_this = help_menu.addAction(t("What's &This?"))
        act_whats_this.setShortcut(QKeySequence("Shift+F1"))
        act_whats_this.setToolTip(t("Then click on anything to read what it is."))
        act_whats_this.triggered.connect(
            lambda _checked=False: (self._hang_help(), QWhatsThis.enterWhatsThisMode())
        )
        act_glossary = help_menu.addAction(t("&Glossary…"))
        act_glossary.setToolTip(t("The words this window and the build guide use, explained."))
        act_glossary.triggered.connect(
            lambda _checked=False: _answer(self._hang_help().GlossaryDialog(self))
        )
        act_tour = help_menu.addAction(t("Getting Started T&our"))
        act_tour.setToolTip(
            t("Opens a circuit that is already drawn and walks through it: board, placement, "
              "wiring, checks, guide.")
        )
        act_tour.triggered.connect(lambda _checked=False: self.start_tour())
        act_moved = help_menu.addAction(t("What &Moved in 0.23"))
        act_moved.setToolTip(
            t("Where Board Setup, Part Properties, the toolbar and the menus went.")
        )
        act_moved.triggered.connect(lambda _checked=False: self.on_whats_moved())
        help_menu.addSeparator()
        act_keys = help_menu.addAction(t("&Keyboard Shortcuts…"))
        act_keys.setShortcut(QKeySequence("Ctrl+/"))
        act_keys.setToolTip(
            t(
                "Every binding, read off this menu bar — plus the board gestures, which are "
                "on no menu and were previously only in the source."
            )
        )
        act_keys.triggered.connect(self.on_shortcuts)
        help_menu.addSeparator()
        act_updates = help_menu.addAction(t("Check for &Updates…"))
        act_updates.setToolTip(t("Ask GitHub whether a newer release has been published."))
        act_updates.triggered.connect(self.on_check_for_updates)
        self.act_auto_updates = help_menu.addAction(t("Check Automatically at &Startup"))
        self.act_auto_updates.setCheckable(True)
        self.act_auto_updates.setChecked(bool(updater.stored_preference(app_settings())))
        self.act_auto_updates.setToolTip(
            t(
                "Look once a day, as the window opens. Nothing is downloaded or installed "
                "without you asking for it."
            )
        )
        self.act_auto_updates.toggled.connect(self._on_automatic_updates_toggled)
        help_menu.addSeparator()
        act_about = help_menu.addAction(t("&About Perfboard Studio"))
        act_about.triggered.connect(self.on_about)

        # What runs over Home without going to the window first (``_keeps_home``): opening
        # something, which leaves Home by itself once a document arrives and stays when the
        # dialog is cancelled; the language and the theme; Help, but for What Moved, whose
        # card points at the window.
        import shiboken6

        def pointer(action: QAction) -> int:
            return int(shiboken6.getCppPointer(action)[0])

        self._home_keepers: set[int] = {
            pointer(each)
            for each in (
                act_home, act_new_project, act_new, act_open, act_open_project, act_import,
                act_quit,
                self.menu_recent.menuAction(), self.menu_examples.menuAction(),
                language_menu.menuAction(), theme_menu.menuAction(), help_menu.menuAction(),
            )
        }
        self._home_leavers: set[int] = {pointer(act_moved)}
        #: The switches that over Home only ever show (``_left_home_for``).
        self._home_shows: set[int] = {
            pointer(each)
            for each in (
                self.act_board_panel, self.act_schematic, self.act_3d, self.act_guide_panel,
                self.act_parts_panel, self.act_nets_panel, self.act_drc_panel,
                self.act_part_list_panel, self.act_split_2d_3d,
            )
        }
        self._watch_keys_over_home()

    def _build_canvas_tools(self) -> None:
        """The board's tools on the board, and how it is looked at in its corner.

        They were a toolbar row across the window -- fifteen buttons with their names under
        them, wider than a laptop screen, that came and went with the board panel and
        offered the board's Rotate while the sheet was the thing in front. On the canvas a
        tool is where it acts, and the row and every rule about when it shows are gone
        (``ui/canvastools.py`` says why tools and view are two bars).

        Down the left: the pointer, Connect, the solder tools and the wire tools as two
        groups (one button each, the rest behind it), Cut Strip on a stripboard only, and
        Measure. In the bottom-right corner: Show (what is drawn), Flip, zoom and Fit. Each
        button IS its menu action, so a key, a menu and a button can never disagree about
        whether a tool is armed.
        """
        # The pictures every menu entry and button shares. A toolbar that teaches one icon
        # and a menu that shows another teaches nothing.
        self.act_save.setIcon(icons.icon("save"))
        self.act_undo.setIcon(icons.icon("undo"))
        self.act_redo.setIcon(icons.icon("redo"))
        self.act_connect.setIcon(icons.icon("connect"))
        self.act_new_net.setIcon(icons.icon("new-net"))
        for kind in ("solder-trace", "solder-trace-wired", "bare-wire", "insulated-wire",
                     "top-jumper"):
            self.act_draw[kind].setIcon(icons.icon(kind))
        self.act_autoplace.setIcon(icons.icon("autoplace"))
        self.act_autoroute.setIcon(icons.icon("autoroute"))
        self.act_rotate_cw.setIcon(icons.icon("rotate"))
        self.act_mirror.setIcon(icons.icon("mirror"))
        self.act_delete.setIcon(icons.icon("delete"))
        self.act_edit_delete.setIcon(icons.icon("delete"))
        self.act_flip.setIcon(icons.icon("flip"))
        self.act_ratsnest.setIcon(icons.icon("ratsnest"))
        self.act_fit.setIcon(icons.icon("fit"))
        self.act_measure.setIcon(icons.icon("measure"))
        self.act_zoom_in.setIcon(icons.icon("zoom-in"))
        self.act_zoom_out.setIcon(icons.icon("zoom-out"))
        self.act_show_board.setIcon(icons.icon("board"))
        self.act_show_schematic.setIcon(icons.icon("schematic"))
        self.act_show_3d.setIcon(icons.icon("3d"))
        self.act_show_guide.setIcon(icons.icon("guide"))
        for toggle, picture in (
            (self.act_board_panel, "board"),
            (self.act_schematic, "schematic"),
            (self.act_3d, "3d"),
            (self.act_guide_panel, "guide"),
        ):
            toggle.setIcon(icons.icon(picture))
        # The view tabs say which view they are with the same pictures.
        for dock, picture in (
            (self.dock_board, "board"),
            (self.dock_schematic, "schematic"),
            (self.dock_3d, "3d"),
            (self.dock_guide, "guide"),
        ):
            dock.setWindowIcon(icons.icon(picture))
        self.act_import.setIcon(icons.icon("import"))
        self.act_guide.setIcon(icons.icon("guide"))

        # ``names``: a tool says its name and key the moment the pointer is on it. The rail
        # is pictures alone, and four of them could not be told apart without waiting for
        # a tooltip on each.
        tools = FloatingBar(
            self.view, Qt.Corner.TopLeftCorner, vertical=True, name="boardTools", names=True
        )
        tools.add_action(self.act_select_tool, key="Esc")
        tools.add_action(self.act_connect)
        tools.add_separator()
        # Every conductor on the rail, the solder in one run and the wires in the next
        # (``canvastools``: why they are no longer two buttons with the rest behind them).
        # A tool the board cannot take is gone, not grey -- solder and bare wire on a
        # solderless breadboard -- and a run left empty takes its hairline with it.
        self.draw_tools: dict[str, QToolButton] = {}

        def conductor(kind: str) -> None:
            self.draw_tools[kind] = tools.add_action(
                self.act_draw[kind], icons.icon(kind), only_when_enabled=True,
                note=TOOL_NOTES[kind](),
            )

        conductor("solder-trace")
        conductor("solder-trace-wired")
        # With the solder: cutting a strip is the copper taken away. Only where there is a
        # strip to cut; on any other board it is a disabled button for a tool that cannot
        # apply, which is clutter rather than information.
        self.act_cut.setIcon(icons.icon("cut-strip"))
        self.cut_tool = tools.add_action(self.act_cut, only_when_enabled=True)
        tools.add_separator()
        for kind in ("bare-wire", "insulated-wire", "top-jumper"):
            conductor(kind)
        tools.add_separator()
        tools.add_action(self.act_measure)
        self.board_tools = tools

        # View ▸ Show on the Board itself: one menu, two ways in.
        shown = self.menu_show
        view = FloatingBar(
            self.view, Qt.Corner.BottomRightCorner, vertical=False, name="boardView",
            avoid=(tools,),
        )
        show_button = view.add_menu(
            icons.icon("show"), shown, t("What the board shows: the connections still "
                                         "missing, hole addresses, pin names, values."),
            t("Show"),
        )
        # The far face's copper, said on the board rather than as a tick two menus deep: the
        # copper the other side of the board is drawn through it, dimmed, or only the face
        # in front is. "This face" is whichever is in front, so Flip turns it with the board.
        self.face_switch = TwoWaySwitch(
            self.act_far_side,
            (t("Both Faces"), t("The copper on the far face is drawn through the board, "
                                "dimmed.")),
            (t("This Face"), t("Only the face in front. A selected wire or a lit net's "
                               "copper still shows from the far face.")),
            name="faceSwitch",
        )
        view.add_widget(self.face_switch)
        flip = view.add_action(self.act_flip)
        view.add_action(self.act_split_2d_3d)
        view.add_separator()
        spotlight = view.add_action(self.act_net_spotlight)
        zoom_out = view.add_action(self.act_zoom_out)
        self.board_zoom_button = self._make_zoom_button(
            lambda pct: self.view.set_zoom_percent(pct),
            lambda: self.on_fit(),
        )
        view.add_widget(self.board_zoom_button)
        self.view.zoomChanged.connect(
            lambda pct: self.board_zoom_button.setText(f"{round(pct)}%")
        )
        self.board_zoom_button.setText(f"{round(self.view.zoom_percent())}%")
        zoom_in = view.add_action(self.act_zoom_in)
        view.add_action(self.act_fit)
        self.board_simulate_button = self._add_simulate(view)
        # A view narrower than the pill -- a small window with both side panels open -- takes
        # Show's word first, then zoom %, the face switch, whose setting is still in Show's
        # menu, and Simulate's word. Beside the 3D view on a small window even the pictures
        # are too many: the zooms go, which the wheel does, then Flip and the spotlight, which
        # are in the View menu.
        view.when_narrow(lambda narrow: _word_beside(show_button, not narrow))
        view.when_narrow(lambda narrow: self.board_zoom_button.setVisible(not narrow))
        view.when_narrow(
            lambda narrow: self.face_switch.setVisible(
                not narrow and not is_breadboard(self.bus.document.board)
            )
        )
        view.when_narrow(lambda narrow: _word_beside(self.board_simulate_button, not narrow))
        for button in (zoom_out, zoom_in, flip, spotlight):
            view.when_narrow(partial(_gone_when_narrow, button))
        self.board_view_tools = view
        # A fit leaves their room, so neither bar sits over a corner of the board.
        self.view.overlays = (tools, view)
        self._build_sheet_tools()

        # The guide's corner is the guide panel's own (``_build_guide_panel``).

        # WHAT THE SELECTION CAN DO, OVER THE SELECTION. Rotate, mirror and delete were
        # three buttons on a row across the window, a metre from the part, and lock and
        # "route these nets" were two menus deep. Over the part they are where the eye
        # already is; the rest of what a right-click offers is behind the dots.
        self.act_lock.setIcon(icons.icon("lock"))
        self.act_route_selected.setIcon(icons.icon("autoroute"))
        self.act_selection_more = QAction(icons.icon("more"), t("More"), self)
        self.act_selection_more.setToolTip(t("Everything a right-click on the selection offers."))
        self.act_selection_more.triggered.connect(self._on_selection_more)
        bar = FloatingBar(
            self.view, None, vertical=False, name="selectionBar", avoid=(view,)
        )
        bar.add_action(self.act_rotate_cw)
        bar.add_action(self.act_mirror)
        bar.add_action(self.act_lock)
        bar.add_separator()
        bar.add_action(self.act_route_selected)
        bar.add_separator()
        bar.add_action(
            self.act_delete,
            key=self.act_edit_delete.shortcut().toString(QKeySequence.SequenceFormat.NativeText),
        )
        bar.add_action(self.act_selection_more)
        bar.hide()
        self.selection_bar = bar
        # It stands over the parts, so it moves whenever the view does.
        bar.track(self._selection_bar_rect, self.view.viewport())
        self._build_draw_face_bar()

    def _build_draw_face_bar(self) -> None:
        """Draw on: Solder Side | Component Side, under the banner while a solder tool or
        Insulated Wire is armed on a board with pads on both faces.

        IT FOLLOWS THE VIEW. What is drawn goes on the face being looked at, and Ctrl+F
        turns the board over and the drawing with it: a builder who looks at the solder side
        means the solder side. The bar is the override for the face not in view, and it
        lasts until the next flip. It used to be a choice of its own, the solder side at
        every start, and a run drawn while looking at the component side went underneath
        with nothing but the banner saying so. An insulated wire on the component side is
        laid as a jumper over the parts, and a bare wire never goes there
        (``drawcheck.drawn_as``)."""
        self.draw_face_group = QActionGroup(self)
        self.draw_face_group.setExclusive(True)
        self.act_draw_face: dict[BoardSide, QAction] = {}
        faces: tuple[tuple[BoardSide, str, str], ...] = (
            ("bottom", t("Solder Side"),
             t("What you draw goes on the solder side, under the board. Turning the board "
               "over (Ctrl+F) chooses the face again.")),
            ("top", t("Component Side"),
             t("What you draw goes on the component side, among the parts' pins, and an "
               "insulated wire is laid as a jumper over the parts. Turning the board over "
               "(Ctrl+F) chooses the face again.")),
        )
        for face, label, tip in faces:
            action = QAction(label, self)
            action.setCheckable(True)
            action.setToolTip(tip)
            action.setChecked(face == self.scene.draw_face)
            action.triggered.connect(lambda _checked=False, f=face: self.on_draw_face(f))
            self.draw_face_group.addAction(action)
            self.act_draw_face[face] = action
        bar = FloatingBar(self.view, None, vertical=False, name="drawFaceBar")
        title = QLabel(t("Draw on:"))
        title.setContentsMargins(6, 0, 2, 0)
        bar.add_widget(title)
        for action in self.act_draw_face.values():
            button = bar.add_action(action)
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        bar.hide()
        self.draw_face_bar = bar
        bar.track(self._draw_face_bar_rect, self.view.viewport())

    def _draw_face_bar_rect(self) -> QRect | None:
        """Under the banner while a tool that can go on either face is armed where both
        faces have pads, and nowhere otherwise: on any other board, and for a bare wire or a
        jumper, there is one face to draw on."""
        if self.scene.armed_draw_kind not in ("solder-trace", "solder-trace-wired", "insulated-wire"):
            return None
        if not has_component_side_copper(self.bus.document.board):
            return None
        banner = self.view.mode_banner
        if banner.isHidden():
            return None
        return banner.geometry().translated(self.view.viewport().pos())

    def on_draw_face(self, face: BoardSide) -> None:
        """Draw on, picked: the board turns to that face, since that is where the drawing
        will be, and the face drawn on follows the turn (``_flip_board``). The face already
        in view is already the one drawn on, unless Ctrl+F's turn has not caught up."""
        if face != self.side:
            self.act_draw_face[face].setChecked(True)
            self.on_flip_board()
            self._refresh_mode_banner()
            return
        self.scene.set_draw_face(face)
        self.act_draw_face[face].setChecked(True)
        self._refresh_mode_banner()

    def _add_simulate(self, bar: FloatingBar) -> QToolButton:
        """Simulate at the end of a canvas's corner pill, with its word: two menus deep it was
        found by nobody who was not told of it. Where the pill has no room, its picture."""
        bar.add_separator()
        button = bar.add_action(self.act_simulate)
        _word_beside(button, True)
        return button

    def _build_sheet_tools(self) -> None:
        """The sheet's tools on the sheet, as the board's are on the board: the tools down
        the left (the shape button holds the three shapes), Arrange and the sheet's own zoom
        and Fit in the corner, and a bar over the selected symbols."""
        sheet = self.schematic_view
        # Named at once, as the board's rail is: one behaviour on every canvas rail. The
        # pointer comes back on Escape, and the wire is C on the sheet (``on_connect_tool``).
        tools = FloatingBar(
            sheet, Qt.Corner.TopLeftCorner, vertical=True, name="sheetTools", names=True
        )
        for name in ("select", "wire", "label", "port", "text", "rectangle"):
            tools.add_action(
                self.act_sheet_tool[name], key={"select": "Esc", "wire": "C"}.get(name, "")
            )
        self.sheet_tools = tools

        # The sheet's own zoom: the View menu's zooms whichever view has the keyboard, and
        # a button pressed on the sheet does not take the keyboard from the board.
        self.act_sch_zoom_in = QAction(icons.icon("zoom-in"), t("Zoom In"), self)
        self.act_sch_zoom_in.triggered.connect(lambda: self.schematic_view.zoom_by(1.25))
        self.act_sch_zoom_out = QAction(icons.icon("zoom-out"), t("Zoom Out"), self)
        self.act_sch_zoom_out.triggered.connect(lambda: self.schematic_view.zoom_by(1 / 1.25))
        corner = FloatingBar(
            sheet, Qt.Corner.BottomRightCorner, vertical=False, name="sheetView", avoid=(tools,)
        )
        # Arrange says its name: an icon among the zooms, it was the one way to tidy a
        # hand-wired sheet -- 1397 mm of wire and 28 crossings down to 457 mm and 4 on the
        # NE555 -- and nobody new found it (parts, from the release walkthrough's sheet).
        arrange = corner.add_action(self.act_sch_auto)
        arrange.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.sheet_arrange_button = arrange
        corner.add_separator()
        zoom_out = corner.add_action(self.act_sch_zoom_out)
        self.sheet_zoom_button = self._make_zoom_button(
            lambda pct: self.schematic_view.set_zoom_percent(pct),
            lambda: self.schematic_view.fit(animate=True),
        )
        corner.add_widget(self.sheet_zoom_button)
        self.schematic_view.zoomChanged.connect(
            lambda pct: self.sheet_zoom_button.setText(f"{round(pct)}%")
        )
        self.sheet_zoom_button.setText(f"{round(self.schematic_view.zoom_percent())}%")
        zoom_in = corner.add_action(self.act_sch_zoom_in)
        corner.add_action(self.act_sch_fit)
        self.sheet_simulate_button = self._add_simulate(corner)
        corner.when_narrow(lambda narrow: self.sheet_zoom_button.setVisible(not narrow))
        corner.when_narrow(lambda narrow: _word_beside(self.sheet_simulate_button, not narrow))
        corner.when_narrow(lambda narrow: _word_beside(arrange, not narrow))
        for button in (zoom_out, zoom_in):
            corner.when_narrow(partial(_gone_when_narrow, button))
        self.sheet_view_tools = corner
        sheet.overlays = (tools, corner)

        self.act_sheet_more = QAction(icons.icon("more"), t("More"), self)
        self.act_sheet_more.setToolTip(t("Everything a right-click on the selection offers."))
        self.act_sheet_more.triggered.connect(self._on_sheet_selection_more)
        bar = FloatingBar(sheet, None, vertical=False, name="sheetSelectionBar")
        bar.add_action(self.act_sch_rotate)
        bar.add_action(self.act_sch_mirror)
        bar.add_separator()
        bar.add_action(self.act_sch_delete)
        bar.add_action(self.act_sheet_more)
        bar.hide()
        bar.track(self._sheet_selection_rect, sheet.viewport())
        self.sheet_selection_bar = bar
        self._build_arrange_hint()

    def _sheet_selection_rect(self) -> QRect | None:
        """Where the selected symbols are, in the sheet view's coordinates; nowhere while a
        drawing tool is armed."""
        sheet = self.schematic_view
        if sheet.tool != "select" or not sheet.selected_refs:
            return None
        item = sheet.item
        if item is None:
            return None
        chosen = [s for s in item.drawing.symbols if s.ref in sheet.selected_refs]
        if not chosen:
            return None
        area = QRectF(chosen[0].at.x, chosen[0].at.y, chosen[0].width, chosen[0].height)
        for symbol in chosen[1:]:
            area = area.united(QRectF(symbol.at.x, symbol.at.y, symbol.width, symbol.height))
        return sheet.mapFromScene(item.mapToScene(area)).boundingRect()

    def _on_sheet_selection_more(self) -> None:
        rect = self._sheet_selection_rect()
        if rect is None:
            return
        menu = _freed_when_closed(self.sheet_menu(rect.center()))
        menu.popup(
            self.sheet_selection_bar.mapToGlobal(QPoint(0, self.sheet_selection_bar.height()))
        )

    def _selection_rect(self) -> QRect | None:
        """Where the selected parts are, in the board view's own coordinates."""
        items = [
            item for item in self.scene.component_items.values() if item.isSelected()
        ]
        if not items:
            return None
        area = items[0].sceneBoundingRect()
        for item in items[1:]:
            area = area.united(item.sceneBoundingRect())
        return self.view.mapFromScene(area).boundingRect()

    def _selection_bar_rect(self) -> QRect | None:
        """Where the bar over the selection stands: over the selected parts while there are
        some and no tool is armed; nowhere otherwise -- a bar of part actions over a board
        being drawn on is in the way."""
        return None if self.scene.in_a_mode else self._selection_rect()

    def _place_selection_bar(self, *_args: object) -> None:
        bar = getattr(self, "selection_bar", None)
        if bar is not None:
            bar.follow(self._selection_bar_rect())

    def _on_selection_more(self) -> None:
        rect = self._selection_rect()
        if rect is None:
            return
        menu = _freed_when_closed(self.board_menu(rect.center()))
        menu.popup(self.selection_bar.mapToGlobal(QPoint(0, self.selection_bar.height())))

    def _build_library_dock(self) -> None:
        """The footprint registry, with a filter box, arming placement on selection.

        Sixty-one footprints and ``component.place`` have both existed since the first commit
        with nothing in the window able to reach either -- so a part could not be added to a
        board at all. Grouped by archetype because that is how someone looks for a part ("I
        need an electrolytic"), and filtered by text because twenty-eight of the sixty-one are
        pin headers and scrolling past them is nobody's idea of a library.
        """
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        self.library_filter = QLineEdit()
        self.library_filter.setPlaceholderText(t("Filter parts…  (resistor, dip, 5mm)"))
        self.library_filter.setClearButtonEnabled(True)
        self.library_filter.textChanged.connect(self._refresh_library)
        # What Add a Part's status line promises -- "Enter puts it on the sheet" -- and
        # what the package picker's search already did: Enter in the search did nothing.
        self.library_filter.returnPressed.connect(self._on_library_return)
        layout.addWidget(self.library_filter)
        # What a search that found nothing has to say, under the box it was typed in: the
        # tree went blank and said nothing, and nobody new knew that Custom Part… is the
        # answer to "my part is not here" (``_refresh_library``).
        self.library_note = QLabel()
        self.library_note.setWordWrap(True)
        theme.tone(self.library_note, "secondary")
        self.library_note.hide()
        layout.addWidget(self.library_note)

        self.library_tree = PartTree()
        # Named for the stylesheet: a row per picture, with room round it.
        self.library_tree.setObjectName("libraryTree")
        self.library_tree.setHeaderLabels([t("Part"), t("Pins")])
        self.library_tree.setRootIsDecorated(True)
        self.library_tree.setIconSize(QSize(icons.PART_SIZE, icons.PART_SIZE))
        # Tighter than Qt's default, to pay for the icons: a picture and an indent both
        # come out of the same column, and the name is what gets elided when they win.
        self.library_tree.setIndentation(14)
        # Rows on tiles are told apart by the tiles; stripes under them were noise.
        self.library_tree.setAlternatingRowColors(False)
        header = self.library_tree.header()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        # Not the last section too: Qt stretches it by default, and the two split the
        # width -- "Pins" took half the Library and cut "AA battery holder" to "AA battery
        # h…" (reach's walkthrough).
        header.setStretchLastSection(False)
        self.library_tree.itemSelectionChanged.connect(self._on_library_selection_changed)
        self.library_tree.itemActivated.connect(self._on_library_item_activated)
        self.library_tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.library_tree.customContextMenuRequested.connect(self._on_library_context_menu)
        layout.addWidget(self.library_tree)

        lib_btn_row = QHBoxLayout()
        lib_btn_row.setSpacing(6)
        self.button_custom_part = QPushButton(t("Custom Part…"))
        self.button_custom_part.setToolTip(
            t(
                "Describe a part the library does not have. It is stored as an identifier "
                "that carries its own dimensions, so it travels with the board."
            )
        )
        self.button_custom_part.clicked.connect(self.on_custom_part)
        lib_btn_row.addWidget(self.button_custom_part)
        self.button_snippets = QPushButton(t("Circuit Blocks…"))
        self.button_snippets.setToolTip(
            t("Insert a reusable subcircuit or saved block of parts and nets.")
        )
        self.button_snippets.clicked.connect(self.on_insert_snippet)
        lib_btn_row.addWidget(self.button_snippets)
        layout.addLayout(lib_btn_row)

        self.label_place_hint = QLabel(
            t(
                "Double-click a part, or press Enter, to put it on the sheet. On the board: "
                "pick one, then click a hole. Esc cancels."
            )
        )
        self.label_place_hint.setObjectName("libraryPlaceHint")
        self.label_place_hint.setWordWrap(True)
        layout.addWidget(self.label_place_hint)

        dock = QDockWidget(t("Library"), self)
        # Named because QMainWindow.restoreState matches docks BY objectName and silently
        # drops the ones with none -- a layout that half restores is worse than one that
        # does not, because only half of it looks wrong.
        dock.setObjectName("dockParts")
        dock.setWidget(panel)
        # See SIDE_PANEL_MIN_WIDTH.
        panel.setMinimumWidth(self.SIDE_PANEL_MIN_WIDTH)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, dock)
        self.dock_library = dock
        self._refresh_library()

    def custom_footprints(self) -> dict[str, Footprint]:
        """Every part on this board that the library does not have, plus any described in
        this session.

        DERIVED FROM THE DOCUMENT rather than remembered, which is what makes it survive
        opening a board somebody else drew: a custom part is an id that carries its own
        dimensions, so a file using one is already carrying the whole definition and there
        is nothing for this window to have been told. ``_described_here`` only holds the
        ones defined but not yet placed, which the document cannot know about yet.
        """
        document = self.bus.system_document
        used = {
            *(part.footprint_id for part in circuit_parts(document)),
        }
        found = dict(self._described_here)
        for footprint_id in used:
            if footprint_id in standard_footprints() or footprint_id in found:
                continue
            footprint = get_footprint(footprint_id)
            if footprint is not None:
                found[footprint_id] = footprint
        return found

    def on_custom_part(self) -> None:
        """Describe a part, then arm it for placement like any other.

        Armed straight away because the reason somebody opens this dialog is that they are
        holding the part -- so the next thing they want is to put it on the board, not to
        find it again in a list.
        """
        dialog = CustomPartDialog(self)
        if _answer(dialog) != QDialog.DialogCode.Accepted:
            return
        footprint = dialog.chosen()
        if footprint is None:
            return
        self._described_here[footprint.id] = footprint
        names = dialog.chosen_pin_names()
        if names:
            self._described_names[footprint.id] = names
        self.library_filter.clear()
        self._refresh_library()
        self._select_library_footprint(footprint.id)

    def _select_library_footprint(self, footprint_id: str) -> None:
        tree = self.library_tree
        for index in range(tree.topLevelItemCount()):
            group = tree.topLevelItem(index)
            if group is None:
                continue
            for child_index in range(group.childCount()):
                leaf = group.child(child_index)
                # The package's own row, never a catalog part that happens to use it:
                # a TO-92 is not a BC547.
                if (
                    leaf is not None
                    and leaf.data(0, ROLE_FOOTPRINT_ID) == footprint_id
                    and not leaf.data(0, ROLE_CATALOG_ID)
                ):
                    group.setExpanded(True)
                    tree.setCurrentItem(leaf)
                    return

    def _on_placement_armed(self, footprint_id: str) -> None:
        # Properties shows a LIBRARY part armed for placing; a design part in hand is
        # already a part, and Properties goes on showing whatever it showed.
        self._armed_footprint_id: str | None = (
            None if self.scene.armed_part_id is not None else footprint_id or None
        )
        # R and M turn an armed part, so they come on and go off with the arming.
        self._refresh_selection_state()
        if not footprint_id:
            self.label_place_hint.setText(
                t(
                    "Double-click a part, or press Enter, to put it on the sheet. On the "
                    "board: pick one, then click a hole. Esc cancels."
                )
            )
            self.label_place_hint.setProperty("armed", False)
            theme.restyle(self.label_place_hint)
            self.view.viewport().unsetCursor()
            self.library_tree.clearSelection()
            self._refresh_mode_banner()
            return
        footprint = self.lookup(footprint_id)
        name = footprint_label(footprint.name) if footprint is not None else footprint_id
        ref = next_reference(self.bus.system_document, footprint_id, self.scene.placement_prefix)
        described = f"{self.scene.placement_value} {name}" if self.scene.placement_value else name
        in_hand = self._part_in_hand()
        if in_hand is not None:
            ref = in_hand.ref
            described = f"{in_hand.value} {name}" if in_hand.value else name
        # With the sheet in front there is no hole to click, and what comes next is a wire.
        if not self._is_in_front(getattr(self, "dock_schematic", None)):
            said = f"{t('Click a hole to place')} <b>{ref}</b> ({described}). {t('Esc cancels.')}"
        elif in_hand is not None:
            said = t(
                "<b>{ref}</b> is on the sheet. Press C to join its pins. To place it on the "
                "board, open Board and click a hole."
            ).format(ref=ref)
        else:
            said = t("Press Enter to put <b>{ref}</b> ({part}) on the sheet, or drag it there.").format(
                ref=ref, part=described
            )
        self.label_place_hint.setText(said)
        self.label_place_hint.setProperty("armed", True)
        theme.restyle(self.label_place_hint)
        self.view.viewport().setCursor(Qt.CursorShape.CrossCursor)
        self._refresh_mode_banner()

    # -- what mode am I in ----------------------------------------------------
    #
    # Placement, drawing and pin-picking all arm a mode over the board, and until now the
    # only place any of them said so was the status bar -- the bottom edge of a window a
    # metre wide, while the cursor is in the middle of the board. A mode nobody can see is
    # indistinguishable from an application that has stopped responding to clicks, and it
    # is the state in which every click means something other than what it usually means.

    def _sync_select_tool(self) -> None:
        """The pointer on the board's tools is lit exactly when no tool is armed."""
        if hasattr(self, "act_select_tool"):
            self.act_select_tool.setChecked(not self.scene.in_a_mode)

    def _refresh_mode_banner(self) -> None:
        """Put the armed mode over the board, or take the banner away.

        Derived from the scene rather than remembered, so the banner cannot disagree with
        what a click will actually do -- the scene is the thing holding the mode.
        """
        self._show_board_for_a_tool()
        text = self._mode_text()
        self.view.show_mode(text)
        self._sync_select_tool()
        self._place_selection_bar()
        face_bar = getattr(self, "draw_face_bar", None)
        if face_bar is not None:
            face_bar.follow(self._draw_face_bar_rect())
        # The cursor says it too. Only placing changed it, so drawing, connecting, cutting
        # and measuring all left the ordinary arrow over a board where a click no longer
        # selected anything.
        if text:
            self.view.viewport().setCursor(Qt.CursorShape.CrossCursor)
        else:
            self.view.viewport().unsetCursor()
        # Somebody mid-mode is plainly not stuck, and two blocks of text over one board is
        # one too many.
        self._refresh_empty_hint()

    def _show_board_for_a_tool(self) -> None:
        """Bring the board forward when one of its tools has just been armed out of sight.

        A tool armed from its key or a menu with the sheet in front -- where a new design
        opens -- drew its banner over a board nobody could see, and the clicks it waited
        for had nowhere to land. Only on ARMING, a tool that was not armed a moment ago:
        a tool already in hand never pulls the board back over a view brought forward on
        purpose. And not for placing: picking a part in the library arms it, and that is
        how a part is put on the SHEET too, so the board coming forward on every pick in
        the library would take the sheet away from the step that uses it.
        """
        scene = self.scene
        tool = (
            scene.armed_draw_kind,
            scene.armed_net_id,
            scene.connect_armed,
            scene.measure_armed,
            scene.cut_armed,
        )
        armed = any(tool)
        if (
            armed
            and tool != getattr(self, "_tool_in_hand", ())
            and hasattr(self, "dock_board")
            and not self.board_is_showing()
        ):
            self.show_board()
        self._tool_in_hand = tool if armed else ()

    def _mode_text(self) -> str:
        if self.scene.connect_armed:
            first = self.scene.connect_from()
            if first is None:
                lead = self._tool_intro or t("Connecting")
                return f"{lead}  ·  {t('click the first pin, Esc cancels')}"
            return (
                f"{t('Connecting from')} {first[0]}.{first[1]}  ·  "
                f"{t('click the pin it joins, Esc cancels')}"
            )

        net_id = self.scene.armed_net_id
        if net_id is not None:
            picked = self.scene.picked_pins()
            names = ", ".join(f"{ref}.{pin}" for ref, pin in picked)
            listed = names if picked else t("no pins yet")
            return (
                f"{t('Adding pins to')} {self._net_name(net_id)}: {listed}  ·  "
                f"{t('Enter or right-click finishes, Esc cancels')}"
            )

        in_hand = self._part_in_hand()
        if in_hand is not None:
            more = len(self.bus.document.parts) - 1
            said = (
                t("{ref} in hand · {count} more to place · click a hole, Esc stops")
                if more
                else t("{ref} in hand, the last one · click a hole, Esc stops")
            )
            return said.format(ref=in_hand.ref, count=more)
        footprint_id = self.scene.armed_footprint_id
        if footprint_id:
            footprint = self.lookup(footprint_id)
            name = footprint_label(footprint.name) if footprint is not None else footprint_id
            ref = next_reference(self.bus.system_document, footprint_id, self.scene.placement_prefix)
            value = self.scene.placement_value
            described = f"{value} {name}" if value else name
            return f"{t('Placing')} {ref} ({described})  ·  {t('click a hole, Esc cancels')}"

        kind = self.scene.armed_draw_kind
        if kind:
            two_point = kind == "top-jumper"
            how = (
                t("click both ends or drag from one to the other, Esc cancels")
                if two_point
                else t("click where it turns or drag pad to pad, Enter or right-click finishes, / flips the corner, Esc cancels")
            )
            laid, face = self.scene.drawing_as(kind)
            word = conductor_word(laid, self._guide_language())
            # What is said about the face after the tool's name; kept when a tool's first
            # arming says what it lays in place of its name.
            far_note = where_note = ""
            if has_component_side_copper(self.bus.document.board):
                # The banner names the face: on this board it is one of two, and it follows
                # the view only until Draw on says otherwise.
                where = t("on the component side") if face == "top" else t("on the solder side")
                far_note = where_note = f"  ·  {where}"
                if kind == "bare-wire" and self.scene.side == "top":
                    # The one tool that does not follow the view: bare copper never lies
                    # among the parts' standing leads.
                    only = t("a bare wire goes under the board only: an insulated wire goes over the parts")
                    far_note = f"{far_note}  ·  {only}"
                elif face != self.scene.side:
                    # Draw on names the face the builder is not looking at, and nothing on
                    # the screen but this says so.
                    far = t("the copper goes on the far face: Ctrl+F turns the board over")
                    far_note = f"{far_note}  ·  {far}"
            word = f"{word}{far_note}"
            # What the next click or Enter would do wrong takes the hint's place while it
            # holds: the preview turns red at the hole, and this says why.
            # What the next click or Enter would do wrong takes the hint's place while it
            # holds; once something is drawn, where it has got to does, and how to finish.
            if self._draw_problem:
                return f"{t('Drawing')} {word}  ·  {self._draw_problem}"
            if self._draw_progress:
                return (
                    f"{t('Drawing')} {word}  ·  {self._draw_progress}  ·  "
                    f"{t('Enter or right-click finishes, Esc cancels')}"
                )
            if self._tool_intro:
                # The first time this session: what it lays, in place of its name. The bare
                # wire's introduction names its face itself, and said again beside it the
                # banner ran to three lines saying "solder side" three ways.
                said = far_note.removeprefix(where_note) if kind == "bare-wire" else far_note
                return f"{self._tool_intro}{said}  ·  {how}"
            return f"{t('Drawing')} {word}  ·  {how}"

        if self.scene.cut_armed:
            return f"{t('Cutting tracks')}  ·  {t('click a hole, Esc ends')}"

        if self.scene.measure_armed:
            # What to click, and then the answer itself, here at the top of the board: it was
            # three numbers at the far end of the status bar, under a banner saying only
            # "click two holes", and nobody could tell what the tool did.
            from_ = self.scene.measure_from()
            live = self._measured
            if from_ is not None:
                start = format_hole(from_, self.scene.document.board)
                said = (
                    f"{live}  ·  {t('click the second hole')}"
                    if live.startswith(f"{start} →")
                    else live or start
                )
            elif self.scene.measurement:
                said = f"{self.scene.measurement}  ·  {t('click two more holes to measure again')}"
            else:
                said = t(
                    "click the first hole, then the second: holes across, mm between "
                    "centres, steps of solder trace"
                )
            return f"{t('Measuring')}  ·  {said}  ·  {t('Esc ends')}"

        return ""

    def _remember_a_part_was_placed(self) -> None:
        """Note, once and for good, that this person has placed a part.

        What the blank-board guidance is FOR is the first launch. Repeating it on every
        launch afterwards is the application explaining its own front door to somebody who
        has been through it a hundred times -- and there is nowhere to click it away,
        because the block is transparent to the mouse by design (see ViewOverlay).
        """
        if self._has_placed_a_part:
            return
        self._has_placed_a_part = True
        app_settings().setValue(HAS_PLACED_KEY, True)

    def _open_the_schematic_on_an_empty_design(self) -> None:
        """Show the Schematic panel when there is nothing to show on the board.

        The order this application now recommends is the order every EDA tool works in --
        draw the circuit, then put it on a board -- and a panel that has to be found in a
        menu before the recommendation can make sense is a recommendation nobody reads.

        Only on a document with NOTHING in it: no parts, no components, no nets, no
        copper. So it never overrules a layout somebody saved, and never fights a restored
        session on a real board. ``raise_`` because the panel shares a tab group with the
        3D view and the build guide, and a tab behind two others is still hidden.
        """
        document = self.bus.system_document
        if every_component(document) or document.parts or document.nets or document.conductors:
            return
        self.show_schematic()

    def _show_what_the_document_has(self) -> None:
        """Bring forward the view a document that has just been OPENED has something in.

        The other half of the method above. A blank launch puts the sheet in front, the
        session remembers it, and nothing put the board back -- so the first example
        anybody opened came up as its schematic, with the board they had asked for hidden
        behind a tab. A board with parts on it opens on the board; a design with nothing
        placed yet opens on the sheet, which is the only place it has anything to show.
        Not on a reload from disk: somebody watching an agent work chose what to look at.
        """
        document = self.bus.system_document
        if every_component(document):
            self.show_board()
        elif document.parts:
            self.show_schematic()

    def _refresh_empty_hint(self) -> None:
        """Tell a blank board what to do with itself, the first time round.

        The application opens on an empty 5 x 7 board, and every route, check and export
        needs something on it first. An empty viewport with a full menu bar above it is
        the one screen where a person cannot tell whether they are looking at a tool that
        is ready or one that is broken -- which is a real problem exactly once.
        """
        document = self.bus.document
        if document.components or document.conductors or self._mode_text():
            self.view.set_empty_hint("")
            return
        if self.bus.board_id != FIRST_BOARD:
            # ANOTHER BOARD OF THE SYSTEM, EMPTY: the design's parts wait for "a board", and
            # the blue button's Place on the Board is the way onto the first one -- so this
            # board says how a part reaches IT, every time, not on a first start only.
            name = board_title(self.bus.system_document, self.bus.board_id, current_language())
            self.view.set_empty_hint(
                f"<b>{escape(t('{board} has nothing on it yet').format(board=name))}</b><br><br>"
                + t(
                    "Drag a part here from the Library or the schematic, or right-click a "
                    "part on another board: Move to Board."
                )
                + " "
                + t("A cable then joins the boards: Board > Add Cable.")
            )
            return
        # A DESIGN WAITING FOR ITS BOARD says so every time, not only on a first start:
        # a circuit drawn on the sheet, or imported, and a board with nothing on it is the
        # one moment the next step is not obvious from the board -- it is two panels away.
        if document.parts:
            count = len(document.parts)
            waiting = (
                (
                    t("{count} part is not on the board yet") if count == 1
                    else t("{count} parts are not on the board yet")
                )
                if self._board_chosen
                else t("{count} part is waiting for a board") if count == 1
                else t("{count} parts are waiting for a board")
            ).format(count=count)
            # Once the board is chosen, choosing it is not the way there any more: the hint
            # said "Choose a Board, then Place" over the board just picked (the newcomer walk).
            how = (
                t("The blue button at the top right puts them on it: Place on the Board.")
                if self._board_chosen
                else t(
                    "The blue button at the top right takes them there: Choose a Board, then "
                    "Place on the Board."
                )
            )
            self.view.set_empty_hint(f"<b>{waiting}</b><br><br>" + how)
            return
        if self._has_placed_a_part:
            self.view.set_empty_hint("")
            return
        # The board comes second, and says so: the circuit is drawn first, and the next
        # button at the top of the window takes it from there (ui/emptystate.py's words).
        self.view.set_empty_hint(
            f"<b>{t('The board comes after the circuit')}</b><br><br>"
            + t(
                "Draw the circuit on the schematic first (Ctrl+2). The next step then finds "
                "a board you can buy."
            )
            + " "
            + t("Or drag a part here from the Library.")
        )

    def _part_in_hand(self) -> SchematicPart | None:
        """The design part ``BoardScene.arm_part`` put in hand, while it is still unplaced."""
        part_id = self.scene.armed_part_id
        return next((p for p in self.bus.document.parts if p.id == part_id), None)

    def _hand_the_next_part(self) -> None:
        """After a part in hand is placed, the next one off the board comes into hand:
        the first by reference in natural order (C1, C2, ... C10, R1, U1), the order the
        Part List sorts them in, so the walk can be followed there. None left, empty hand."""
        waiting = sorted(self.bus.document.parts, key=lambda p: natural_key(p.ref))
        self.scene.arm_part(waiting[0].id if waiting else None)

    def _on_component_placed(self, result: DispatchResult) -> None:
        if result.ok:
            # Placement stays armed: a board needs several parts, and re-picking from the list
            # between every one of them would be a needless round trip.
            #
            # An overlap is reported rather than prevented: the bus allows two pins in one hole
            # because it is a legal document, and DRC is what objects. Saying only "placed" for
            # something the ghost had just drawn in red would read as approval.
            # A pin with nothing to solder to is said FIRST and said plainly. The board is
            # still legal -- a mounting hole can be added over a part that was already
            # there, so refusing the placement would only make the same board harder to
            # reach -- but DRC calls it an error, and a status line that only said
            # "placed" would be the last chance anybody had to notice.
            if self.scene.last_placement_on_a_dead_hole:
                note = f"  ·  {t("a pin has no pad there — see Problems")}"
            elif self.scene.last_placement_overlapped:
                note = f"  ·  {t("it overlaps an existing pin — see Problems")}"
            else:
                note = ""
            self.statusBar().showMessage(
                f"{did(result.description)}{note} — {t('Esc to stop placing.')}", 6000
            )
            if self.scene.armed_part_id is not None:
                self._hand_the_next_part()
            elif self.scene.armed_footprint_id:
                self._record_lib_recent(
                    catalog_id=self._armed_catalog_id,
                    footprint_id=self.scene.armed_footprint_id,
                )
            self._on_placement_armed(self.scene.armed_footprint_id or "")
            self._remember_a_part_was_placed()
        else:
            self.statusBar().showMessage(
                t("Cannot place there: {why}").format(why=result.message), 6000
            )

    def _build_nets_dock(self) -> None:
        """The netlist, with what each net still needs.

        This is the board's to-do list, and it did not exist before: the only way to find
        out whether a net was finished was to read an LVS message. "To route" is the ratsnest's
        own count, so it reaches zero exactly when the net is closed.
        """
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        # The same escape hatch the parts library has, for the same reason: a netlist of
        # any size is mostly nets you are not working on, and "which of these still needs
        # something" is a question you ask about one of them at a time.
        self.nets_filter = QLineEdit()
        self.nets_filter.setPlaceholderText(t("Filter nets…  (gnd, power, U1)"))
        self.nets_filter.setClearButtonEnabled(True)
        self.nets_filter.textChanged.connect(
            lambda _text: self._refresh_nets_panel(self._last_ratsnest)
        )
        layout.addWidget(self.nets_filter)

        self.nets_tree = QTreeWidget()
        self.nets_tree.setHeaderLabels([t("Net"), t("Class"), t("Pins"), t("To wire")])
        self.nets_tree.setAlternatingRowColors(True)
        self.nets_tree.setRootIsDecorated(True)
        # The net name absorbs the spare width and the three narrow columns keep their
        # content. Fixed widths pushed "To route" off the edge of the dock -- which is the one
        # column the panel exists for, so it must never be the one that gets clipped.
        header = self.nets_tree.header()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column in (1, 2, 3):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        header.setStretchLastSection(False)
        self.nets_tree.itemSelectionChanged.connect(self._on_net_selection_changed)
        self.nets_tree.itemDoubleClicked.connect(self._on_net_double_clicked)
        # Empty, this was four column headings over grey (ui/emptystate.py).
        self._nets_empty = EmptyOverlay.over_view(
            self.nets_tree,
            EmptyState(
                t("No nets yet"),
                t("Join two pins with Connect, on the schematic or the board. Pins joined "
                  "together make a net."),
                icon="connect",
            ),
        )
        self.nets_tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.nets_tree.customContextMenuRequested.connect(self._on_nets_context_menu)
        layout.addWidget(self.nets_tree)

        dock = QDockWidget(t("Nets"), self)
        dock.setObjectName("dockNets")
        dock.setWidget(panel)
        panel.setMinimumWidth(self.SIDE_PANEL_MIN_WIDTH)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, dock)
        self.dock_nets = dock

    def _build_part_list_dock(self) -> None:
        """Every part in the document, on the board or not yet: the Nets panel, for parts.

        The Parts panel is the library, so on a board of forty parts the way to R17 was Go
        to Part by name, and the parts still waiting in the design were on the sheet and
        nowhere else (#9). A tab behind Nets rather than a third slice of a left column
        the library and the netlist already divide between them.
        """
        self.part_list = PartListPanel()
        self._parts_empty = EmptyOverlay.over_view(
            self.part_list.tree,
            EmptyState(
                t("No parts yet"),
                t("Parts you add show up here with their values. It becomes your shopping "
                  "list."),
                icon="sch-add",
            ),
        )
        self.part_list.setMinimumWidth(self.SIDE_PANEL_MIN_WIDTH)
        self.part_list.componentChosen.connect(self.go_to_component)
        self.part_list.partChosen.connect(self._on_part_list_design_part)
        offer_pinout_on(
            self.part_list.tree,
            lambda item: card_of_part_row(item, self.bus.system_document, self.lookup),
            self.show_pinout,
        )
        dock = QDockWidget(t("Parts"), self)
        dock.setObjectName("dockPartList")
        dock.setWidget(self.part_list)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, dock)
        dock.visibilityChanged.connect(self._on_part_list_visibility_changed)
        # Opened from the View menu it would come back into its tab group BEHIND whatever
        # is in front there, a menu item that seemed to do nothing. ``triggered``, not
        # ``toggled``: the switch is also checked by every show, a reset and a restored
        # layout among them, and those leave Nets in front.
        dock.toggleViewAction().triggered.connect(
            lambda opened: dock.raise_() if opened else None
        )
        self.dock_part_list = dock

    def _refresh_part_list(self) -> None:
        """Fill the Part List from the document, or mark it stale while its tab is behind
        another or shut."""
        if not self._part_list_showing:
            self._part_list_stale = True
            return
        self._part_list_stale = False
        self.part_list.refresh(self.bus.system_document, self.lookup)
        self.part_list.show_selected(self.scene.selected_component_ids())

    def _on_part_list_visibility_changed(self, visible: bool) -> None:
        self._part_list_showing = visible
        if not visible:
            return
        if self._part_list_stale:
            self._refresh_part_list()
        if self._bom_dialog is not None and self._bom_dialog.isVisible():
            self._bom_dialog.refresh(self.bus.document, self.bus.system_document)
        else:
            # The document did not change while it was behind Nets, but the selection may
            # have: it is marked only while the list is showing.
            self.part_list.show_selected(self.scene.selected_component_ids())

    def _on_part_list_design_part(self, part_id: str) -> None:
        """A part still in the design was picked in the Part List. With the board in front
        it comes into hand there, to be clicked down; otherwise the sheet, the one view that
        has it, comes forward with its symbol selected -- and nothing is put in hand on a
        board nobody is looking at, to be found stuck to the pointer when it is opened."""
        part = next((p for p in self.bus.document.parts if p.id == part_id), None)
        if part is None:
            return
        if self.board_is_showing():
            # With the board in front the part comes into hand there, to be clicked down.
            self.scene.arm_part(part.id)
            return
        self.show_schematic()
        self._schematic_ref = part.ref
        self.schematic_view.set_selection([part.ref])
        self._sync_schematic_highlight()
        self.statusBar().showMessage(
            t(
                "{ref} is in the design, not on the board yet. Place on the Board puts it "
                "there."
            ).format(ref=part.ref),
            6000,
        )

    # -- the schematic, in the window -----------------------------------------
    #
    # THE HALF OF THE TOOL THAT HAD NO PICTURE. The board shows where everything goes and
    # the ratsnest draws the connections still owed, but the CIRCUIT -- the thing the board
    # is a way of building -- was only ever a tree of net names in a dock. LVS could say
    # "VOUT is open" to somebody with no way to look at what VOUT is.
    #
    # It began as a picture you could look at and not draw, and what it kept from then is
    # the half that is worth keeping: cross-probing. Click a symbol and that part is
    # selected on the board, click a wire and its net lights up in both places, and a
    # selection made over there lights up here. Two views of one document, which is worth
    # more on a perfboard than two editors would be.

    # -- the schematic panel -------------------------------------------------
    #
    # IT IS A VIEW, NOT A PANEL DOWN THE SIDE. It was a dock on the right edge, which put a
    # whole circuit into a third of the window and left the other two thirds showing a
    # board nobody was looking at while they drew. It is a dock again -- but so is the
    # board, which is the difference: neither of them is furniture around the other, and
    # where they sit relative to one another is the user's to decide and Qt's to remember.

    def _build_schematic_page(self) -> QWidget:
        """The sheet and its one line of summary.

        NO TOOL ROW. The sheet's tools float on the sheet, as the board's float on the board
        (``_build_canvas_tools``), and its commands are the Circuit menu's: a row of
        fifteen buttons across the panel was a second toolbar in a window that had just
        lost its first, and it set the panel's minimum width. Its actions are still made
        here, because the page is built before the menus that list them.
        """
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        self._build_sheet_actions()

        self.schematic_summary = QLabel()
        self.schematic_summary.setObjectName("schematicSummary")
        self.schematic_summary.setWordWrap(True)
        layout.addWidget(self.schematic_summary)

        self.schematic_view = SchematicView()
        #: Whether the sheet has no symbol on it; set where the drawing is handed over.
        self._sheet_blank = True
        self._sheet_empty = EmptyOverlay(
            self.schematic_view.viewport(),
            EmptyState(
                t("Draw your circuit here"),
                t("Add parts from the Library, then join their pins with Connect. The "
                  "board comes later."),
                button=(t("Add a Part…"), lambda: self.on_schematic_add_part()),
                links=(
                    (t("Open an Example…"), lambda: self.menu_examples.exec(QCursor.pos())),
                    (t("Import from KiCad…"), lambda: self.on_import_netlist()),
                ),
                icon="schematic",
            ),
            lambda: self._sheet_blank,
        )
        self.schematic_view.partClicked.connect(self._on_schematic_part_clicked)
        self.schematic_view.partActivated.connect(self._on_schematic_part_activated)
        self.schematic_view.netClicked.connect(self._on_schematic_net_clicked)
        self.schematic_view.pinClicked.connect(self._on_schematic_pin_clicked)
        self.schematic_view.cleared.connect(self._on_schematic_cleared)
        self.schematic_view.symbolsMoved.connect(self._on_symbols_moved)
        self.schematic_view.selectionChanged.connect(self._on_sheet_selection_changed)
        self.schematic_view.wireDrawn.connect(self._on_sheet_wire_drawn)
        self.schematic_view.wireTeed.connect(self._on_sheet_wire_teed)
        self.schematic_view.teeStarted.connect(self._on_sheet_tee_started)
        self.schematic_view.labelRequested.connect(self.on_sheet_label)
        self.schematic_view.noteDrawn.connect(self.on_sheet_note_drawn)
        self.schematic_view.deleteRequested.connect(self.on_sheet_delete)
        self.schematic_view.wireDeleteRequested.connect(self._on_sheet_wires_delete)
        self.schematic_view.portPlaced.connect(self._on_sheet_port_placed)
        self.schematic_view.portLinked.connect(self._on_sheet_port_linked)
        self.schematic_view.portMoved.connect(self._on_sheet_port_moved)
        self.schematic_view.portDeleteRequested.connect(self._on_sheet_ports_delete)
        self.schematic_view.live_wires_for = self._live_wires
        self.schematic_view.live_drawing_for = self._live_drawing
        self.schematic_view.wireReshaped.connect(self._on_sheet_wire_reshaped)
        self.schematic_view.wireEndMoved.connect(self._on_sheet_wire_end_moved)
        self.schematic_view.looseWireDrawn.connect(self._on_sheet_loose_wire_drawn)
        self.schematic_view.looseWireExtended.connect(self._on_sheet_loose_wire_extended)
        self.schematic_view.looseWireReshaped.connect(self._on_sheet_loose_wire_reshaped)
        self.schematic_view.looseWireDeleteRequested.connect(self._on_sheet_loose_wires_delete)
        self.schematic_view.turnRequested.connect(self.on_schematic_rotate)
        self.schematic_view.mirrorRequested.connect(self.on_schematic_mirror_axis)
        self.schematic_view.copyRequested.connect(self.on_sheet_copy)
        self.schematic_view.cutRequested.connect(self.on_sheet_cut)
        self.schematic_view.pasteRequested.connect(self.on_sheet_paste)
        self.schematic_view.duplicateRequested.connect(self.on_sheet_duplicate)
        self.schematic_view.labelOffsetMoved.connect(self._on_sheet_label_offset_moved)
        self.schematic_view.footprintDropped.connect(self._on_sheet_footprint_dropped)
        self.schematic_view.contextMenuRequested.connect(self._on_sheet_context_menu)
        layout.addWidget(self.schematic_view, 1)
        return page

    def _build_sheet_actions(self) -> None:
        """Every command the sheet has, as actions: its tools for the tools floating on
        the sheet, the rest for the Circuit menu and the bar over the selection."""

        self.act_sch_add = QAction(icons.icon("sch-add"), t("Add Pa&rt…"), self)
        self.act_sch_add.setToolTip(
            t("Put a part in the design without deciding where it goes on the board yet.")
        )
        self.act_sch_add.triggered.connect(self.on_schematic_add_part)


        # THE TOOLS, AS A GROUP OF ONE. Every drawing application in the world has this
        # row and this behaviour -- exactly one is armed, pressing another swaps it, and
        # Escape comes back to the pointer. Select is IN the group rather than being the
        # absence of a tool, which is what makes Escape mean one thing everywhere.
        self.act_sheet_tool: dict[str, QAction] = {}
        #: The shape the Box button holds: the last one picked from its menu.
        self._sheet_shape = "rectangle"
        #: What the port button puts down: the last one picked from its menu.
        self._sheet_port: tuple[SheetPortKind, str] = ("ground", "GND")
        tools = QActionGroup(self)
        tools.setExclusive(True)
        for name, icon_name, label, tip in (
            (
                "select",
                "arrow",
                t("Select"),
                t(
                    "Pick symbols up, move them, rubber-band several at once. Drag a wire to "
                    "reshape it, or the selected wire's end onto another pin. Delete takes "
                    "the selection out of the design."
                ),
            ),
            (
                "wire",
                "connect",
                t("Connect"),
                t(
                    "Click a pin or a wire, then wherever the wire turns, then the pin or "
                    "wire it ends on; a wire at either end makes a T. Neither on a net yet? "
                    "One gets made, exactly as the board's connect tool makes it."
                ),
            ),
            (
                "label",
                "label",
                t("Label"),
                t(
                    "Join a pin to a net by NAME instead of drawing a line to it. Two pins "
                    "carrying one name are one net — which here is simply true, because "
                    "the name is printed from the net."
                ),
            ),
            (
                "port",
                "ground",
                "GND",
                t(
                    "Put a ground, a supply or a net's name on the sheet. Click a pin to hang "
                    "it there, or empty sheet to put it down and wire pins to it after. The "
                    "menu on the button picks which."
                ),
            ),
            (
                "text",
                "text",
                t("Text"),
                t("Write on the drawing. Nothing derives anything from it."),
            ),
            (
                "rectangle",
                "shape",
                t("Box"),
                t("Draw a box round a block of the circuit. Drag for a line or a circle."),
            ),
        ):
            action = QAction(icons.icon(icon_name), label, self)
            action.setCheckable(True)
            action.setToolTip(tip)
            if name == "rectangle":
                # The shape button arms the shape it SHOWS, which is whichever was picked
                # from its menu last: it said Line and armed a box.
                action.triggered.connect(lambda _checked=False: self.on_sheet_tool(self._sheet_shape))
            elif name == "port":
                # The port button, likewise: it puts down the one it says.
                action.triggered.connect(
                    lambda _checked=False: self.on_sheet_port(*self._sheet_port)
                )
            else:
                action.triggered.connect(
                    lambda _checked=False, which=name: self.on_sheet_tool(which)
                )
            tools.addAction(action)
            self.act_sheet_tool[name] = action
        self.act_sheet_tool["select"].setChecked(True)
        self.act_sheet_tools = tools

        # Every shape on a menu under the Box button, the box too, so the one shown can be
        # changed back.
        shapes = QMenu(self)
        for name, label in (("rectangle", t("Box")), ("line", t("Line")), ("circle", t("Circle"))):
            entry = shapes.addAction(label)
            entry.triggered.connect(
                lambda _checked=False, which=name: self.on_sheet_tool(which)
            )
        self.act_sheet_tool["rectangle"].setMenu(shapes)

        # The port button's menu is made as it opens, from the nets the document has then:
        # its grounds and its supplies, then a supply or a name typed in.
        ports = QMenu(self)
        ports.aboutToShow.connect(lambda: self._fill_port_menu(ports))
        self.act_sheet_tool["port"].setMenu(ports)


        self.act_sch_rotate = QAction(icons.icon("rotate"), t("R&otate"), self)
        # NO SHORTCUT. R is the board's Rotate, window-wide, and the sheet takes the key back
        # while it has the focus (SchematicView.event) -- a second action on R made the key
        # ambiguous, and Qt fires neither of two ambiguous shortcuts.
        self.act_sch_rotate.setToolTip(
            t("Rotate the selected symbols a quarter turn clockwise. R does the same.")
        )
        self.act_sch_rotate.triggered.connect(lambda: self.on_schematic_rotate(1))

        self.act_sch_mirror = QAction(icons.icon("mirror"), t("Fl&ip"), self)
        self.act_sch_mirror.setToolTip(
            t("Flip the selected symbols about their own centre, so their pins swap sides.")
        )
        self.act_sch_mirror.triggered.connect(self.on_schematic_mirror)

        self.act_sch_delete = QAction(icons.icon("delete"), t("Remo&ve from the Design"), self)
        self.act_sch_delete.setToolTip(
            t(
                "Take the selected part out of the design, along with its connections. A "
                "part that is on the board comes off it and stays in the design instead."
            )
        )
        self.act_sch_delete.triggered.connect(self.on_schematic_remove)


        self.act_sch_auto = QAction(icons.icon("autoplace"), t("Arran&ge the Sheet"), self)
        self.act_sch_auto.setToolTip(
            t(
                "Arrange the selected symbols — or the whole sheet when fewer than two are "
                "selected — into a clean layout. What is connected is not touched."
            )
        )
        self.act_sch_auto.triggered.connect(self.on_schematic_auto_layout)
        # The word its button says on the sheet, beside the icon (``_build_sheet_tools``).
        self.act_sch_auto.setIconText(t("Arrange"))

        self.act_sch_fit = QAction(icons.icon("fit"), t("Fit the S&heet"), self)
        self.act_sch_fit.setToolTip(
            t(
                "Put the whole schematic back in the view. The sheet is not re-fitted "
                "when the board changes, so an edit cannot move what you were looking at."
            )
        )
        self.act_sch_fit.triggered.connect(lambda: self.schematic_view.fit(animate=True))


        self.act_sch_place = QAction(icons.icon("sch-place"), t("&Place on the Board"), self)
        self.act_sch_place.setToolTip(
            t(
                "Put the whole design on the board, arranged: connectors on the edge, the "
                "rest lined up by what they connect to. Suggests a stock board size first, "
                "while the board is still empty. One undo step for the lot."
            )
        )
        self.act_sch_place.triggered.connect(self.on_schematic_place_all)

        self.act_sch_float = QAction(icons.icon("float"), t("Float the &Panel"), self)
        self.act_sch_float.setToolTip(
            t(
                "Put the sheet in a window of its own, so it and the board can sit side by "
                "side. Dragging its title bar does the same, and so does dropping it back."
            )
        )
        self.act_sch_float.triggered.connect(self.on_schematic_float)



    def on_schematic_float(self) -> None:
        """Float the sheet's panel, or drop it back into the window.

        There is nothing here but the dock's own state. The panel used to be reparented
        into a ``QWidget(Qt.Window)`` built for the purpose and handed back on close, with
        a signal to notice the title bar's own close button -- all of which is what a
        QDockWidget already is, and none of which could be undone by dragging.
        """
        dock = self.dock_schematic
        dock.setFloating(not dock.isFloating())
        if dock.isFloating():
            dock.resize(900, 700)
        # Through _raise_view, which says so: docked back into its tab group the panel is
        # in front of it, and Qt's notice of that never comes for a window not on screen.
        self._raise_view(dock)
        self._refresh_schematic_float_button()
        self._refresh_schematic_panel()

    def _refresh_schematic_float_button(self) -> None:
        if not hasattr(self, "act_sch_float"):
            return
        floating = self.dock_schematic.isFloating()
        self.act_sch_float.setText(
            t("Back to the &Window") if floating else t("Float the &Panel")
        )

    def show_schematic(self) -> None:
        """Bring the sheet to the front, wherever its panel currently lives."""
        self._raise_view(self.dock_schematic)
        self._refresh_schematic_panel()

    def show_board(self) -> None:
        """The same, for the board -- because a panel can be closed, and the board is one."""
        self._raise_view(self.dock_board)

    def _raise_view(self, dock: QDockWidget) -> None:
        dock.show()
        dock.raise_()
        self._note_in_front(dock)
        # Filled now, in front, for a window with no visibility signals to fill it on.
        if dock is self.dock_guide and self._guide_stale:
            self._refresh_guide_panel()
        if dock.isFloating():
            dock.activateWindow()
        # Said here as well as from the signal: Qt emits visibilityChanged only for a
        # window that is on screen, and a headless run has none.
        self._sync_central_hint()

    def schematic_is_showing(self) -> bool:
        """Whether the sheet is in front of the user.

        ``isHidden`` rather than ``isVisible``, for the trap the guide panel documents: a
        widget is "visible" only once every ancestor is, so during construction and in any
        headless run a panel that HAS been shown is not yet visible -- and the view would
        refuse to fill itself while sitting open in front of the user.

        The second half is the one a tab widget answered for free: a dock stacked BEHIND
        another is not hidden, so ``isHidden`` alone would have the sheet rebuilding itself
        behind the board, which is the cost the whole stale/refresh dance exists to avoid.
        ``_in_front`` is that answer, and it is kept by ``_on_view_dock_visibility``
        from Qt's own notice rather than measured -- a measurement (``visibleRegion``)
        reads "behind" for every panel in a window nobody has shown yet, which is every
        window in the test suite and every headless run. It is kept per tab group
        (``_note_in_front``).
        """
        return self._is_in_front(getattr(self, "dock_schematic", None))

    def _schematic_signature(
        self, document: PerfDocument, erc_shown: tuple[ErcFinding, ...]
    ) -> tuple[object, ...]:
        """Cheap structural signature of everything ``build_schematic`` reads."""
        return (
            tuple(
                (p.ref, p.footprint_id, p.value, p.pin_names, p.pin_roles, p.symbol)
                for p in circuit_parts(document)
            ),
            document.nets,
            document.sheet,
            document.sheet_wires,
            document.sheet_ports,
            document.sheet_loose_wires,
            document.sheet_notes,
            document.cables,
            erc_shown,
        )

    def _refresh_schematic_panel(self) -> None:
        """Redraw the sheet, or mark it stale and do nothing.

        Rebuilt only while it is in front of somebody: ``build_schematic`` lays out the
        whole sheet, and paying for that on every keystroke to fill a tab nobody has
        selected is the mistake the 3D panel and the build guide both already avoid.
        Board-only edits (such as laying copper or moving a component) keep the cached
        drawing when the schematic signature has not changed.
        """
        if not hasattr(self, "schematic_view") or not self.schematic_is_showing():
            self._schematic_stale = True
            return
        sys_doc = self.bus.system_document
        erc_shown = self._erc_shown()
        sig = self._schematic_signature(sys_doc, erc_shown)
        if not self._schematic_stale and sig == self._last_schematic_sig:
            self._sync_schematic_highlight()
            return
        self._schematic_stale = False
        self._last_schematic_sig = sig
        drawing = build_schematic(sys_doc, self.lookup)
        # The circuit's findings ringed on the pins they are about: the sheet is where the
        # circuit is drawn, so it is where an unpowered VCC is looked for.
        # Said in the window's language: the ring's tooltip is the finding (engine_text).
        self.schematic_view.set_findings(
            tuple(
                dataclasses.replace(f, message=say_finding(f.message)) for f in erc_shown
            )
        )
        # On a sheet still being arranged, the wires it would keep if it were frozen now,
        # so a wire there is selected like any other (see ``SchematicView.unfrozen_wires``).
        self.schematic_view.set_unfrozen_wires(
            ()
            if self.bus.system_document.sheet
            else wires_as_drawn(drawing, self.bus.system_document)
        )
        self.schematic_view.set_drawing(drawing)
        self._sync_schematic_highlight()
        self._consider_arrange_hint(drawing)

        parts = len(drawing.symbols)
        nets = len(self.bus.system_document.nets)
        # A blank panel and a count of zeros is the screen the empty state exists to
        # prevent: on an empty sheet it says what goes here and offers the first part.
        self._sheet_blank = not drawing.symbols
        self._sheet_empty.refresh()
        if not drawing.symbols:
            self.schematic_summary.setText("")
            return
        summary = (
            counted(parts, t("{count} part"), t("{count} parts"))
            + ", "
            + counted(nets, t("{count} net"), t("{count} nets"))
        )
        # Counted rather than complained about: while a circuit is being drawn every part
        # is unplaced, so this is a progress line and not a warning. It is also the answer
        # to "have I finished", which is the question the Place button exists for.
        waiting = sum(1 for symbol in drawing.symbols if symbol.unplaced)
        if waiting:
            summary += "; " + t("{count} not on the board yet").format(count=waiting)
        if drawing.rails:
            # Said plainly, because a reader who does not know the convention will look for
            # the ground wires and not find any.
            summary += "; " + counted(
                len(drawing.rails),
                t("power and ground drawn as {count} rail symbol"),
                t("power and ground drawn as {count} rail symbols"),
            )
        if drawing.notes:
            # The engine's notes are English, as everything it says is; said here, where they
            # are shown, as findings are.
            summary += "\n" + "\n".join(f"• {say(note)}" for note in drawing.notes[:4])
            if len(drawing.notes) > 4:
                summary += "\n• " + t("…and {count} more").format(count=len(drawing.notes) - 4)
        self.schematic_summary.setText(summary)

    #: The document the arrange hint last measured (``_consider_arrange_hint``).
    _arrange_measured: PerfDocument | None = None

    def _consider_arrange_hint(self, drawing: SchematicDrawing) -> None:
        """Offer Arrange, once per document, on a hand-wired sheet it would make much tidier.

        A sheet drawn before any net existed freezes on its first wire in the order the parts
        were added: the release walkthrough's NE555 was 1397 mm of wire and 28 crossings, and
        Arrange made it 457 mm and 4 with power and ground as rails -- from an icon among the
        zooms nobody new pressed. One line over the sheet, with Arrange and a close, saying
        that the symbols move and every connection stays. Measured only on a frozen sheet
        with a few wires drawn, and once per document version (the document is immutable,
        so the object is the version)."""
        document = self.bus.document
        hint = getattr(self, "sheet_arrange_hint", None)
        if hint is None:
            return
        if not document.sheet:
            hint.hide()  # arranged, by the hint or the menu: nothing left to offer
            return
        if not hint.isHidden() or document is self._arrange_measured:
            return
        self._arrange_measured = document
        if len(document.sheet_wires) < ARRANGE_HINT_WIRES:
            return
        key = document.meta.created or document.meta.name
        settings = app_settings()
        offered = _stored_list(settings, ARRANGE_OFFERED_KEY)
        if key in offered:
            return
        arranged = build_schematic(
            dataclasses.replace(document, sheet=(), sheet_wires=()), self.lookup
        )
        drawn_mm, arranged_mm = sheet_arrange_gain(drawing, arranged)
        if drawn_mm <= 0 or arranged_mm > ARRANGE_HINT_SHARE * drawn_mm:
            return
        offered.append(key)
        settings.setValue(ARRANGE_OFFERED_KEY, offered[-ARRANGE_OFFERED_KEPT:])
        hint.place()
        hint.show()

    def _build_arrange_hint(self) -> None:
        """The one line ``_consider_arrange_hint`` shows: what Arrange does, its button, and
        a close. In the sheet's top right corner, clear of its tools."""
        words = QLabel(
            t(
                "Arrange redraws this sheet tidily, with power and ground as rail symbols. "
                "Symbols move; every connection stays. One undo step."
            )
        )
        words.setWordWrap(True)
        words.setContentsMargins(theme.SPACE["sm"], 0, theme.SPACE["sm"], 0)
        hint = _SheetHint(self.schematic_view, words)
        arrange = hint.add_action(self.act_sch_auto)
        arrange.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        close = QToolButton()
        close.setIcon(icons.icon("clear"))
        close.setAutoRaise(True)
        close.setToolTip(t("Close"))
        close.clicked.connect(hint.hide)
        hint.add_widget(close)
        self.act_sch_auto.triggered.connect(hint.hide)
        hint.hide()
        self.sheet_arrange_hint = hint
        self.sheet_arrange_hint_close = close
        self._arrange_measured = None

    def _sync_schematic_highlight(self) -> None:
        """Light up on the sheet whatever is selected on the board, in the Nets dock, or
        on the sheet itself.

        The third one is why the panel keeps a reference of its own: a part that is not on
        the board cannot be selected on the board, and it is the one somebody drawing a
        circuit is working with.
        """
        if not hasattr(self, "schematic_view"):
            return
        refs = {component.ref for component in self._selected_components()}
        if self._schematic_ref is not None:
            refs.add(self._schematic_ref)
        self.schematic_view.set_highlight(refs, self._selected_net_ids())
        self._refresh_schematic_actions()
        # ...and in 3D, which is the third view of the same selection.
        self._show_selection_in_3d()

    def _refresh_schematic_actions(self) -> None:
        if not hasattr(self, "act_sch_delete"):
            return
        # Only for a reference something defines. A symbol that exists because a net names
        # it has nothing here to remove, and a button whose only outcome is an explanation
        # of why it cannot work is worse than a greyed-out one.
        ref = self._schematic_ref
        document = self.bus.system_document
        defined = ref is not None and any(p.ref == ref for p in circuit_parts(document))
        self.act_sch_delete.setEnabled(defined)
        self.act_sch_place.setEnabled(bool(document.parts))

    def _on_schematic_cleared(self) -> None:
        self._schematic_ref = None
        self._sync_schematic_highlight()

    def _on_schematic_part_clicked(self, ref: str) -> None:
        self._schematic_ref = ref
        component = next((c for c in every_component(self.bus.system_document) if c.ref == ref), None)
        if component is None:
            # Not on the board. That is the normal state of a part on a schematic being
            # drawn, so it is selected here and reported rather than treated as a miss.
            self._put_board_selection_down([ref])
            self._sync_schematic_highlight()
            in_design = any(part.ref == ref for part in self.bus.system_document.parts)
            self.statusBar().showMessage(
                (
                    t("{ref} is in the design, not on the board yet.")
                    if in_design
                    else t("{ref} is named by a net and is not in the design at all.")
                ).format(ref=ref),
                6000,
            )
            return
        self.go_to_component(component.id)
        self._sync_schematic_highlight()

    def _id_of(self, ref: str) -> str | None:
        """The document id of whichever list a reference is in, or None.

        The sheet speaks references and ``doc.sheet`` is keyed on ids, which is what makes a
        position survive a rename and survive a part moving between the two lists.
        """
        found = next((p for p in circuit_parts(self.bus.system_document) if p.ref == ref), None)
        return found.id if found is not None else None

    def _sheet_placements(self, moved: dict[str, Point2]) -> tuple[SymbolPlacement, ...]:
        """A position for EVERY symbol, with ``moved`` applied on top.

        THIS IS HOW A SHEET IS FROZEN, and it is one command so it is one undo step. A
        document with nothing in ``doc.sheet`` is drawn by the layout; the moment somebody
        moves, turns or wires anything, every symbol needs a position of its own or the
        other twenty would rearrange themselves around the one that moved. The positions
        are read off the drawing already on screen, so nothing jumps.

        A symbol whose part is not in the document -- a reference only a net names -- has no
        id to key a position on and is left out. It is drawn wherever the sheet puts it,
        which is the honest answer for something nothing defines.
        """
        drawing = self.schematic_view.item.drawing if self.schematic_view.item else None
        if drawing is None:
            return ()
        existing = {pl.id: pl for pl in self.bus.system_document.sheet}
        placements: list[SymbolPlacement] = []
        for symbol in drawing.symbols:
            part_id = self._id_of(symbol.ref)
            if part_id is None:
                continue
            at = moved.get(symbol.ref, symbol.at)
            prev = existing.get(part_id)
            placements.append(
                SymbolPlacement(
                    id=part_id,
                    at=snap_to_grid(at),
                    rotation=symbol.rotation,
                    mirrored=symbol.mirrored,
                    ref_offset=prev.ref_offset if prev is not None else None,
                    value_offset=prev.value_offset if prev is not None else None,
                )
            )
        return tuple(placements)

    def _on_symbols_moved(self, moved: object) -> None:
        """Symbols were dragged to new places on the sheet."""
        if not isinstance(moved, list) or not moved:
            return
        places = {
            str(ref): Point2(x=float(x), y=float(y))
            for ref, x, y in moved
            if self._id_of(str(ref)) is not None
        }
        if not places:
            return
        label = (
            f"Move {next(iter(places))} on the sheet"
            if len(places) == 1
            else f"Move {len(places)} symbols on the sheet"
        )
        self._dispatch_sheet_layout(places, label)

    def _live_drawing(self, moved: list[tuple[str, float, float]]) -> SchematicDrawing | None:
        """The sheet as dropping the symbols here would leave it, for a drag or G-stretch
        still going: connected wires, free wires, port stems and junctions all stretch live."""
        places = {
            str(ref): Point2(x=float(x), y=float(y))
            for ref, x, y in moved
            if self._id_of(str(ref)) is not None
        }
        if not places:
            return None
        placements = self._sheet_placements(places)
        moving = {p.id for p in placements if self._ref_of_id(p.id) in places}
        return drawing_after_move(
            self.bus.system_document,
            self.lookup,
            [p for p in placements if p.id in moving],
            self._wires_kept_by_freezing(),
        )

    def _live_wires(self, moved: list[tuple[str, float, float]]) -> tuple[Wire, ...] | None:
        """The wires as dropping the symbols here would leave them, for a drag still going:
        the drawing the drop's own ``wires`` are read off, so what is shown is what is
        saved."""
        drawing = self._live_drawing(moved)
        return drawing.wires if drawing is not None else None

    def _sheet_wires_after(
        self, placements: Sequence[SymbolPlacement]
    ) -> tuple[SheetWire, ...]:
        """The wires this move leaves, for the move's own ``wires``: the freeze's, when it
        is the one freezing the sheet, and every wire the move dragged into a backtrack,
        a line over itself, a symbol or another net's wire, laid again
        (``schematic.wires_after_move``). One command, so the saved file is what the screen
        shows and one undo takes both back."""
        return wires_after_move(
            self.bus.system_document, self.lookup, placements, self._wires_kept_by_freezing()
        )

    def _sheet_loose_wires_after(
        self, placements: Sequence[SymbolPlacement]
    ) -> tuple[LooseWire, ...]:
        return loose_wires_after_move(
            self.bus.system_document, self.lookup, placements, self._wires_kept_by_freezing()
        )

    def _sheet_ports_after(
        self, placements: Sequence[SymbolPlacement]
    ) -> tuple[SheetPort, ...]:
        return ports_after_move(
            self.bus.system_document, self.lookup, placements, self._wires_kept_by_freezing()
        )

    def _wires_kept_by_freezing(self) -> tuple[SheetWire, ...]:
        """The derived sheet's wires as drawn wires, when this edit is the one freezing the
        sheet -- see ``schematic.wires_as_drawn``. Nothing on a sheet that already has
        positions: its wires are the ones somebody drew, and they are already stored."""
        item = self.schematic_view.item
        if self.bus.system_document.sheet or item is None:
            return ()
        return wires_as_drawn(item.drawing, self.bus.system_document)

    def _dispatch_sheet_layout(self, moved: dict[str, Point2], label: str) -> None:
        placements = self._sheet_placements(moved)
        if not placements:
            return
        result = self.bus.dispatch(
            "symbol.move",
            MoveSymbolsPayload(
                placements=placements,
                label=label,
                wires=self._sheet_wires_after(placements),
                loose_wires=self._sheet_loose_wires_after(placements),
                ports=self._sheet_ports_after(placements),
            ),
        )
        if not result.ok:
            self.statusBar().showMessage(refused(result), 8000)

    def _sheet_freeze(self) -> MoveSymbolsPayload | None:
        """The freeze a change to a wire carries when the sheet is still the layout's:
        every symbol where it is drawn and the drawn wires as stored ones, for the command's
        own ``freeze`` (``commands._frozen``). One command, so one Ctrl+Z takes back the edit
        AND the freeze -- dispatched apart, the first undo left the hand-drawn version of an
        example sheet on the screen and looked like it had done nothing. None once the sheet
        is the user's."""
        if self.bus.system_document.sheet:
            return None
        placements = self._sheet_placements({})
        if not placements:
            return None
        return MoveSymbolsPayload(
            placements=placements,
            label=t("Keep the symbols where they are"),
            wires=self._sheet_wires_after(placements),
        )

    def _say_on_sheet(self, said: str, freeze: MoveSymbolsPayload | None, ms: int) -> None:
        """The status line after a change to a wire, saying once -- on the change that
        froze it -- that the sheet is drawn by hand from now on."""
        if freeze is not None:
            # Said once: a line that already says what Ctrl+Z brings back is not told again.
            tail = (
                t("The sheet is drawn by hand from now on.")
                if "Ctrl+Z" in said
                else t("The sheet is drawn by hand from now on; Ctrl+Z takes it back.")
            )
            said = f"{said.rstrip('.')}. {tail}"
        self.statusBar().showMessage(said, ms)

    def on_schematic_rotate(self, quarter_turns: int = 1) -> None:
        """Turn the selected symbols a quarter at a time.

        Through the same ``symbol.move`` as a drag, because a position and an orientation
        are one fact about a symbol: two commands would mean a rotate that could land
        between two halves of a move on the undo stack.
        """
        refs = self._sheet_selection()
        if not refs:
            self.statusBar().showMessage(t("Select a symbol on the sheet first."), 5000)
            return
        placements = {p.id: p for p in self._sheet_placements({})}
        turned: list[SymbolPlacement] = []
        for placement in placements.values():
            ref = self._ref_of_id(placement.id)
            if ref in refs:
                turned.append(
                    dataclasses.replace(
                        placement,
                        rotation=_turned(placement.rotation, quarter_turns),
                    )
                )
            else:
                turned.append(placement)
        result = self.bus.dispatch(
            "symbol.move",
            MoveSymbolsPayload(
                placements=tuple(turned),
                label=f"Turn {count_noun(len(refs), 'symbol')} on the sheet",
                wires=self._sheet_wires_after(tuple(turned)),
                loose_wires=self._sheet_loose_wires_after(tuple(turned)),
                ports=self._sheet_ports_after(tuple(turned)),
            ),
        )
        if not result.ok:
            self.statusBar().showMessage(refused(result), 8000)

    def on_schematic_mirror(self) -> None:
        """Flip the selected symbols about their own vertical centre."""
        self.on_schematic_mirror_axis("x")

    def on_schematic_mirror_axis(self, axis: str) -> None:
        """Mirror the selected symbols horizontally (``"x"``) or vertically (``"y"``)."""
        refs = self._sheet_selection()
        if not refs:
            self.statusBar().showMessage(t("Select a symbol on the sheet first."), 5000)
            return
        quarter_shift = 2 if axis == "y" else 0
        flipped = tuple(
            dataclasses.replace(
                placement,
                mirrored=not placement.mirrored,
                rotation=_turned(placement.rotation, quarter_shift)
                if quarter_shift
                else placement.rotation,
            )
            if self._ref_of_id(placement.id) in refs
            else placement
            for placement in self._sheet_placements({})
        )
        result = self.bus.dispatch(
            "symbol.move",
            MoveSymbolsPayload(
                placements=flipped,
                label=f"Flip {count_noun(len(refs), 'symbol')} on the sheet",
                wires=self._sheet_wires_after(flipped),
                loose_wires=self._sheet_loose_wires_after(flipped),
                ports=self._sheet_ports_after(flipped),
            ),
        )
        if not result.ok:
            self.statusBar().showMessage(refused(result), 8000)

    def _on_sheet_label_offset_moved(
        self, ref: str, kind: str, dx: float, dy: float
    ) -> None:
        """Persist a hand-dragged ref or value label offset on ``SymbolPlacement``."""
        part_id = self._id_of(ref)
        if part_id is None:
            return
        updated: list[SymbolPlacement] = []
        for placement in self._sheet_placements({}):
            if placement.id == part_id:
                if kind == "ref":
                    base = placement.ref_offset or Point2(x=0.0, y=0.0)
                    placement = dataclasses.replace(
                        placement,
                        ref_offset=Point2(x=round(base.x + dx, 6), y=round(base.y + dy, 6)),
                    )
                else:
                    base = placement.value_offset or Point2(x=0.0, y=0.0)
                    placement = dataclasses.replace(
                        placement,
                        value_offset=Point2(x=round(base.x + dx, 6), y=round(base.y + dy, 6)),
                    )
            updated.append(placement)
        result = self.bus.dispatch(
            "symbol.move",
            MoveSymbolsPayload(
                placements=tuple(updated),
                label=f"Move {ref} label on the sheet",
                wires=self._wires_kept_by_freezing(),
            ),
        )
        if not result.ok:
            self.statusBar().showMessage(refused(result), 8000)

    def _copied_sheet_block(self) -> str:
        item = self.schematic_view.item
        if item is None:
            return ""
        loose_ids = (
            [self.schematic_view.selected_loose]
            if self.schematic_view.selected_loose is not None
            else []
        )
        return sheet_block_to_json(
            self.bus.system_document,
            item.drawing,
            refs=self.schematic_view.selected_refs,
            port_ids=self.schematic_view.selected_ports,
            note_indices=self.schematic_view.selected_notes,
            loose_ids=loose_ids,
        )

    def on_sheet_copy(self) -> None:
        text = self._copied_sheet_block()
        if not text:
            self._say_pick_on_the_sheet()
            return
        QApplication.clipboard().setText(text)

    def on_sheet_cut(self) -> None:
        text = self._copied_sheet_block()
        if not text:
            self._say_pick_on_the_sheet()
            return
        QApplication.clipboard().setText(text)
        if self.schematic_view.selected_ports:
            self._on_sheet_ports_delete(list(self.schematic_view.selected_ports))
        elif self.schematic_view.selected_loose is not None:
            self._on_sheet_loose_wires_delete([self.schematic_view.selected_loose])
        else:
            self.on_sheet_delete()

    def _paste_sheet_text(self, text: str, label: str | None = None) -> None:
        offset = Point2(x=2 * GRID_MM, y=2 * GRID_MM)
        payload = sheet_block_from_json(text, offset=offset, label=label)
        if payload is None:
            return
        freeze = self._sheet_freeze()
        before_refs = {part.ref for part in circuit_parts(self.bus.system_document)}
        result = self.bus.dispatch(
            "sheet.paste",
            dataclasses.replace(payload, freeze=freeze),
        )
        if not result.ok:
            self.statusBar().showMessage(refused(result), 8000)
            return
        added_refs = [
            part.ref
            for part in circuit_parts(self.bus.system_document)
            if part.ref not in before_refs
        ]
        if added_refs:
            self.schematic_view.set_selection(added_refs)
        self._say_on_sheet(did(result.description), freeze, 6000)

    def on_sheet_paste(self) -> None:
        self._paste_sheet_text(QApplication.clipboard().text())

    def on_sheet_duplicate(self) -> None:
        text = self._copied_sheet_block()
        if not text:
            self._say_pick_on_the_sheet()
            return
        self._paste_sheet_text(text, label="Duplicate on the sheet")

    def on_sheet_align(self, mode: SheetAlignMode) -> None:
        """Align or distribute the selected symbols and ports on the sheet in one undo step."""
        item = self.schematic_view.item
        if item is None:
            return
        sym_ids = tuple(
            pid
            for ref in self.schematic_view.selected_refs
            if (pid := self._id_of(ref)) is not None
        )
        port_ids = tuple(self.schematic_view.selected_ports)
        sizes = tuple(
            (pid, Point2(x=sym.width, y=sym.height))
            for sym in item.drawing.symbols
            if sym.ref in self.schematic_view.selected_refs
            and (pid := self._id_of(sym.ref)) is not None
        )
        freeze = self._sheet_freeze()
        probe_payload = AlignSheetPayload(
            mode=mode, ids=sym_ids, port_ids=port_ids, sizes=sizes, freeze=freeze
        )
        # Dry-run on the current document to compute aligned symbol positions so we can
        # stretch attached wires/loose wires/ports in the exact same undo step.
        from perfboard_studio.commands import align_sheet

        try:
            aligned_doc = align_sheet.apply(
                self.bus.system_document,
                probe_payload,
                CommandContext(next_id=create_document_id_generator(self.bus.system_document)),
            )
        except CommandError as err:
            self.statusBar().showMessage(str(err), 6000)
            return
        moved_ids = set(sym_ids)
        moved_placements = tuple(pl for pl in aligned_doc.sheet if pl.id in moved_ids)
        wires = self._sheet_wires_after(moved_placements) if moved_placements else ()
        loose_wires = self._sheet_loose_wires_after(moved_placements) if moved_placements else ()
        ports = self._sheet_ports_after(moved_placements) if moved_placements else ()
        result = self.bus.dispatch(
            "sheet.align",
            dataclasses.replace(
                probe_payload, wires=wires, loose_wires=loose_wires, ports=ports
            ),
        )
        if not result.ok:
            self.statusBar().showMessage(refused(result), 8000)
            return
        self._say_on_sheet(did(result.description), freeze, 6000)

    def on_sheet_renumber(self) -> None:
        """Renumber references left-to-right, top-to-bottom on the sheet in one undo step."""
        mapping = plan_sheet_renumber(self.bus.system_document, self.lookup)
        if not mapping:
            return
        result = self.bus.dispatch("part.renumber", RenumberPartsPayload(mapping=mapping))
        if not result.ok:
            self.statusBar().showMessage(refused(result), 8000)
            return
        self.notify(
            did(result.description),
            kind="success",
            action_label=_plain(t("&Undo")),
            action=self._undo_from_toast(),
            status_ms=6000,
        )

    def _ref_of_id(self, part_id: str) -> str | None:
        found = next((p for p in circuit_parts(self.bus.system_document) if p.id == part_id), None)
        return found.ref if found is not None else None

    def _sheet_selection(self) -> list[str]:
        """What the sheet has selected, falling back to the one symbol it is pointing at.

        The panel keeps a single reference of its own for cross-probing -- what the board
        or the Nets dock lit up -- and the view keeps a real multi-selection. A rotate with
        nothing rubber-banded should still turn the symbol somebody just clicked.
        """
        picked = list(self.schematic_view.selected_refs)
        if picked:
            return picked
        return [self._schematic_ref] if self._schematic_ref else []

    def _on_sheet_selection_changed(self, refs: object) -> None:
        if isinstance(refs, list) and len(refs) == 1:
            self._schematic_ref = str(refs[0])
        elif isinstance(refs, list) and not refs:
            self._schematic_ref = None
        if isinstance(refs, list) and refs:
            self._put_board_selection_down(refs)
        self._refresh_schematic_actions()
        self._selection_from = "sheet"
        self._refresh_properties()

    def _put_board_selection_down(self, refs: Sequence[str]) -> None:
        """``refs`` were picked on the sheet: the board lets go of a selection that has
        anything else in it. L, or R from the Library, was about the part still selected
        behind the sheet and not the ones just picked."""
        picked = {component.ref for component in self._selected_components()}
        if self.scene.selectedItems() and not (picked and picked <= set(refs)):
            self.scene.clearSelection()
            self._selection_from = "sheet"
            self._refresh_properties()

    def _on_sheet_wire_drawn(
        self, ref_a: str, pin_a: str, ref_b: str, pin_b: str, path: object
    ) -> None:
        """A wire was dragged from one pin to another.

        The sheet is FROZEN in the same command when it has not been already. Storing a wire
        on a sheet the layout is still arranging would be storing a line between two points
        that move the next time anything is added -- so "the sheet is now yours" is a real
        thing that happens, and the status line says so. It is not its own undo step: an
        undo that took back the wire and left the frozen drawing looked like one that had
        done nothing (``_sheet_freeze``).
        """
        if not isinstance(path, list) or len(path) < 2:
            return
        freeze = self._sheet_freeze()
        wire = SheetWire(
            a=NetNode(component_ref=ref_a, pin=pin_a),
            b=NetNode(component_ref=ref_b, pin=pin_b),
            path=tuple(Point2(x=float(x), y=float(y)) for x, y in path),
        )
        result = self.bus.dispatch(
            "sheet.wire", DrawSheetWirePayload(wire=wire, freeze=freeze)
        )
        if not result.ok:
            self.statusBar().showMessage(refused(result), 8000)
            return
        self._say_on_sheet(did(result.description), freeze, 6000)

    def _on_sheet_tee_started(self, wire: str) -> None:
        self.statusBar().showMessage(
            t("On the wire {wire} — click where it turns, then the pin that branches off it.")
            .format(wire=wire),
            0,
        )

    def _on_sheet_wire_teed(
        self,
        ref: str,
        pin: str,
        ref_a: str,
        pin_a: str,
        ref_b: str,
        pin_b: str,
        path: object,
    ) -> None:
        """A pin was wired onto a wire already on the sheet: a T.

        One ``sheet.wire``, as a wire from pin to pin is: the pin joins the net the wire is
        on -- through the wire's first pin, which is on it -- and the line is stored ending
        on the wire (``SheetWire.tap``). On a sheet still being arranged the wire is one the
        freeze keeps (``SchematicView.tee_at``), so the freeze rides in the same command, as
        it does for a wire from pin to pin.
        """
        if not isinstance(path, list) or len(path) < 2:
            return
        freeze = self._sheet_freeze()
        wire = SheetWire(
            a=NetNode(component_ref=ref, pin=pin),
            b=NetNode(component_ref=ref_a, pin=pin_a),
            path=tuple(Point2(x=float(x), y=float(y)) for x, y in path),
            tap=NetNode(component_ref=ref_b, pin=pin_b),
        )
        result = self.bus.dispatch(
            "sheet.wire", DrawSheetWirePayload(wire=wire, freeze=freeze)
        )
        if not result.ok:
            self.statusBar().showMessage(refused(result), 8000)
            return
        self._say_on_sheet(did(result.description), freeze, 6000)

    def _on_sheet_loose_wire_drawn(
        self, kind: str, ref_a: str, pin_a: str, ref_b: str, pin_b: str, path: object
    ) -> None:
        if not isinstance(path, list) or len(path) < 2:
            return
        freeze = self._sheet_freeze()
        pts = tuple(Point2(x=float(x), y=float(y)) for x, y in path)
        payload = AddLooseWirePayload(
            path=pts,
            pin=NetNode(component_ref=ref_a, pin=pin_a) if kind == "pin" else None,
            on=(
                NetNode(component_ref=ref_a, pin=pin_a),
                NetNode(component_ref=ref_b, pin=pin_b),
            )
            if kind == "on"
            else None,
            port=ref_a if kind == "port" else None,
            freeze=freeze,
        )
        result = self.bus.dispatch("sheet.loose.add", payload)
        if not result.ok:
            self.statusBar().showMessage(refused(result), 8000)
            return
        self._say_on_sheet(did(result.description), freeze, 6000)

    def _on_sheet_loose_wire_extended(
        self,
        loose_id: str,
        target_kind: str,
        ref_a: str,
        pin_a: str,
        ref_b: str,
        pin_b: str,
        path: object,
    ) -> None:
        if not isinstance(path, list) or len(path) < 2:
            return
        freeze = self._sheet_freeze()
        pts = tuple(Point2(x=float(x), y=float(y)) for x, y in path)
        payload = ExtendLooseWirePayload(
            id=loose_id,
            path=pts,
            to_pin=NetNode(component_ref=ref_a, pin=pin_a) if target_kind == "pin" else None,
            to_on=(
                NetNode(component_ref=ref_a, pin=pin_a),
                NetNode(component_ref=ref_b, pin=pin_b),
            )
            if target_kind == "on"
            else None,
            to_port=ref_a if target_kind == "port" else None,
            freeze=freeze,
        )
        result = self.bus.dispatch("sheet.loose.extend", payload)
        if not result.ok:
            self.statusBar().showMessage(refused(result), 8000)
            return
        self._say_on_sheet(did(result.description), freeze, 6000)

    def _on_sheet_loose_wire_reshaped(self, loose_id: str, path: object) -> None:
        if not isinstance(path, list) or len(path) < 2:
            return
        freeze = self._sheet_freeze()
        pts = tuple(Point2(x=float(x), y=float(y)) for x, y in path)
        result = self.bus.dispatch(
            "sheet.loose.reshape",
            ReshapeLooseWirePayload(id=loose_id, path=pts, freeze=freeze),
        )
        if not result.ok:
            self.statusBar().showMessage(refused(result), 8000)
            return
        self._say_on_sheet(did(result.description), freeze, 6000)

    def _on_sheet_loose_wires_delete(self, ids: object) -> None:
        if not isinstance(ids, list) or not ids:
            return
        freeze = self._sheet_freeze()
        result = self.bus.dispatch(
            "sheet.loose.delete",
            DeleteLooseWiresPayload(ids=tuple(str(i) for i in ids), freeze=freeze),
        )
        if not result.ok:
            self.statusBar().showMessage(refused(result), 8000)
            return
        self._say_on_sheet(did(result.description), freeze, 6000)

    def on_sheet_label(self, ref: str, pin: str) -> None:
        """Join a pin to a net by NAME rather than by drawing a line to it.

        THE SECOND WAY OF CONNECTING, and the sheet needs it to be usable: a reset line
        reaching six parts drawn as six wires crosses the whole page, and every schematic
        ever drawn writes the name at the pin instead. Here it is not even a convention --
        the net IS ``doc.nets``, and the label is printed from it, so two pins carrying one
        name are the same net because they are.
        """
        document = self.bus.system_document
        existing = sorted({net.name for net in document.nets})
        node = NetNode(component_ref=ref, pin=pin)
        current = next((net.name for net in document.nets if node in net.nodes), None)
        name, ok = QInputDialog.getItem(
            self,
            t("Connect by Name"),
            t("Net for {pin}:").format(pin=f"{ref}.{pin}"),
            existing,
            existing.index(current) if current in existing else 0,
            True,
        )
        if not ok or not name.strip():
            return
        self.join_pin_to_net_named(ref, pin, name.strip())

    def join_pin_to_net_named(self, ref: str, pin: str, name: str) -> None:
        """Put one pin on the net called ``name``, making the net if there is none --
        classed by its name, so GND is a ground net and +5V a power one."""
        document = self.bus.system_document
        node = NetNode(component_ref=ref, pin=pin)
        net = next((n for n in document.nets if n.name == name), None)
        on = next((n for n in document.nets if node in n.nodes), None)
        if net is None and on is not None:
            # A NEW NAME ON A PIN THAT IS ON A NET NAMES THAT NET, as a label on a wire does
            # in every schematic editor: the pin cannot be on two nets, and the name is what
            # was asked for. Re-classed by the Nets panel's own rule (``rename_net_payload``),
            # so N3 labelled GND is a ground net and a class set by hand stays.
            result = self.bus.dispatch("net.update", rename_net_payload(on, name))
        elif net is None:
            # Classed by its name, as a renamed net is: a pin labelled GND is a ground
            # symbol on the sheet, not the start of a wire to every other GND pin.
            result = self.bus.dispatch(
                "net.add",
                AddNetPayload(name=name, net_class=infer_net_class(name), nodes=(node,)),
            )
        elif node in net.nodes:
            self.statusBar().showMessage(
                t("{pin} is already on {net}.").format(pin=f"{ref}.{pin}", net=name), 6000
            )
            return
        elif on is not None:
            # A NAME ANOTHER NET HAS JOINS THAT NET, which is how most people put a wire on
            # VCC or GND: calling it so. The pin's whole net goes onto the named one in one
            # command (``net.merge``), its copper with it; a supply and its ground are
            # refused there, as the short they would be.
            self._merge_into(on, net)
            return
        else:
            result = self.bus.dispatch(
                "net.connect", ConnectPinsPayload(id=net.id, nodes=(node,))
            )
        if not result.ok:
            self.statusBar().showMessage(refused(result), 8000)
            return
        self.statusBar().showMessage(did(result.description), 6000)

    def _merge_into(self, gone: Net, kept: Net) -> None:
        """``net.merge`` of ``gone`` into ``kept``, said on the status line by what moved:
        the pins that are on ``kept`` now, and the copper, when the merged net had some --
        it is ``kept``'s routing from here on, and the board does not join the two pieces
        until somebody wires the link the ratsnest now shows."""
        document = self.bus.system_document
        had_copper = any(c.net_id == gone.id for c in document.conductors) or any(
            c.net_id == gone.id for extra in document.boards for c in extra.conductors
        )
        result = self.bus.dispatch("net.merge", MergeNetsPayload(id=gone.id, into=kept.id))
        if not result.ok:
            self.statusBar().showMessage(refused(result), 8000)
            return
        pins = [f"{node.component_ref}.{node.pin}" for node in gone.nodes]
        listed = ", ".join(pins[:6])
        if len(pins) > 6:
            listed = t("{pins} and {count} more").format(pins=listed, count=len(pins) - 6)
        sentence = (
            t("{old} joined {new}: {pins} is on {new} now.")
            if len(pins) == 1
            else t("{old} joined {new}: {pins} are on {new} now.")
        )
        said = [sentence.format(old=gone.name, new=kept.name, pins=listed)]
        if had_copper:
            said.append(
                t("Its copper on the board is {new}'s too; the link still to wire shows on "
                  "the board.").format(new=kept.name)
            )
        said.append(t("Ctrl+Z separates them again."))
        self.statusBar().showMessage(" ".join(said), 10000)

    def on_sheet_note_drawn(
        self, kind: str, x0: float, y0: float, x1: float, y1: float
    ) -> None:
        """A caption or a box, put on the drawing by hand.

        Nothing derives anything from a note: it is not checked by DRC, not read by LVS,
        and no command refuses one for overlapping anything. A drawing tool that argued
        with what was written on it would be worse than one with no notes at all.
        """
        # A caption is written saying "Text", selected, and typed over in Properties --
        # no dialog first: what it says is the note's own field.
        text = t("Text") if kind == "text" else ""
        result = self.bus.dispatch(
            "sheet.note.add",
            AddSheetNotePayload(
                kind=cast("SheetNoteKind", kind),
                at=Point2(x=x0, y=y0),
                to=Point2(x=x1, y=y1),
                text=text,
            ),
        )
        if not result.ok:
            self.statusBar().showMessage(refused(result), 8000)
            return
        self.statusBar().showMessage(did(result.description), 6000)
        self.schematic_view.set_tool("select")
        if hasattr(self, "act_sheet_tool"):
            self.act_sheet_tool["select"].setChecked(True)
        if kind == "text":
            self.schematic_view.set_selection([], [len(self.bus.system_document.sheet_notes) - 1])
            self._selection_from = "sheet"
            self._refresh_properties()
            self.inspector.focus_field("text")

    def on_sheet_port(self, kind: SheetPortKind, name: str) -> None:
        """Arm the port tool with a ground, a supply or a net's name, and say on its button
        which one it is holding, as the shape button does."""
        self._sheet_port = (kind, name)
        button = self.act_sheet_tool["port"]
        button.setText(name)
        button.setIcon(_port_icon(kind))
        self.schematic_view.arm_port(kind, name)
        self.on_sheet_tool("port")

    def _fill_port_menu(self, menu: QMenu) -> None:
        """The grounds and supplies the document has, each one click away, then the two
        that need a name typed. GND and +5V are offered on a design that has neither, which
        is how most first circuits start."""
        menu.clear()
        nets = self.bus.system_document.nets
        grounds = sorted({net.name for net in nets if net.net_class == "ground"}) or ["GND"]
        supplies = sorted({net.name for net in nets if net.net_class == "power"}) or ["+5V"]
        for kind, names in (("ground", grounds), ("supply", supplies)):
            for name in names:
                entry = menu.addAction(_port_icon(kind), name)
                entry.triggered.connect(
                    lambda _checked=False, k=kind, n=name: self.on_sheet_port(
                        cast("SheetPortKind", k), n
                    )
                )
        menu.addSeparator()
        other = menu.addAction(t("Other Supply…"))
        other.triggered.connect(lambda: self._ask_port_name("supply"))
        named = menu.addAction(t("Net Name…"))
        named.triggered.connect(lambda: self._ask_port_name("label"))

    def _ask_port_name(self, kind: SheetPortKind) -> None:
        """A supply or a name typed in, for the port tool to put down."""
        nets = self.bus.system_document.nets
        if kind == "supply":
            name, ok = QInputDialog.getText(
                self, t("Other Supply"), t("Name of the supply, as +3V3 or VBAT:")
            )
        else:
            names = sorted({net.name for net in nets if net.net_class == "signal"})
            name, ok = QInputDialog.getItem(
                self, t("Net Name"), t("Name of the net:"), names, 0, True
            )
        if ok and name.strip():
            self.on_sheet_port(kind, name.strip())

    def _on_sheet_port_placed(
        self, kind: str, name: str, x: float, y: float, ref: str, pin: str, path: object
    ) -> None:
        """The port tool put a supply, a ground or a name down: ``sheet.port.add``, with
        the pin it was put on as its first link and the freeze riding along, as a wire's
        does (``_sheet_freeze``). The tool stays armed for the next pin."""
        links: tuple[PortLink, ...] = ()
        if ref and isinstance(path, list) and len(path) >= 2:
            links = (
                PortLink(
                    pin=NetNode(component_ref=ref, pin=pin),
                    path=tuple(Point2(x=float(px), y=float(py)) for px, py in path),
                ),
            )
        freeze = self._sheet_freeze()
        result = self.bus.dispatch(
            "sheet.port.add",
            AddSheetPortPayload(
                kind=cast("SheetPortKind", kind),
                name=name,
                at=Point2(x=x, y=y),
                links=links,
                freeze=freeze,
            ),
        )
        if not result.ok:
            self.statusBar().showMessage(refused(result), 8000)
            return
        self._say_on_sheet(did(result.description), freeze, 6000)

    def _on_sheet_port_linked(self, id_: str, ref: str, pin: str, path: object) -> None:
        """A wire drawn from a pin to a port already on the sheet: ``sheet.port.link``."""
        if not isinstance(path, list) or len(path) < 2:
            return
        freeze = self._sheet_freeze()
        link = PortLink(
            pin=NetNode(component_ref=ref, pin=pin),
            path=tuple(Point2(x=float(px), y=float(py)) for px, py in path),
        )
        result = self.bus.dispatch(
            "sheet.port.link", LinkSheetPortPayload(id=id_, link=link, freeze=freeze)
        )
        if not result.ok:
            self.statusBar().showMessage(refused(result), 8000)
            return
        self._say_on_sheet(did(result.description), freeze, 6000)

    def _on_sheet_port_moved(self, id_: str, x: float, y: float) -> None:
        freeze = self._sheet_freeze()
        result = self.bus.dispatch(
            "sheet.port.move",
            MoveSheetPortPayload(id=id_, at=Point2(x=x, y=y), freeze=freeze),
        )
        if not result.ok:
            self.statusBar().showMessage(refused(result), 8000)
            return
        self._say_on_sheet(did(result.description), freeze, 6000)

    def _on_sheet_ports_delete(self, ids: object) -> None:
        """Delete with ports selected does what it does to a wire (``viewsch.WIRE_DELETE``):
        DISCONNECT, as deleting a power symbol does in KiCad -- a pin only the port held
        leaves the net, and the status line names each one -- or, set to rub out, the port
        goes and every pin stays on its net, the sheet drawing its own glyph there."""
        if not isinstance(ids, list) or not ids:
            return
        freeze = self._sheet_freeze()
        cut = WIRE_DELETE == "disconnect"
        before = {net.id: net for net in self.bus.system_document.nets}
        result = self.bus.dispatch(
            "sheet.port.delete",
            DeleteSheetPortsPayload(ids=tuple(str(i) for i in ids), cut=cut, freeze=freeze),
        )
        if not result.ok:
            self.statusBar().showMessage(refused(result), 8000)
            return
        self.schematic_view.select_ports([])
        if not cut:
            self._say_on_sheet(did(result.description), freeze, 6000)
            return
        said = self._say_what_left(before) or t("The pins stay joined by other wires")
        self._say_on_sheet(
            t("{said}. Ctrl+Z brings the port back.").format(said=said), freeze, 8000
        )

    def on_sheet_delete(self) -> None:
        """Delete key on the sheet: whichever of the two things is selected.

        A NOTE IS RUBBED OUT AND A PART IS TAKEN OUT OF THE DESIGN, which are different
        enough that they would deserve different keys if they could ever both be selected
        -- they cannot, because clicking either clears the other.
        """
        notes = list(self.schematic_view.selected_notes)
        drawing = self.schematic_view.item.drawing if self.schematic_view.item else None
        if notes and drawing is not None:
            ids = tuple(
                note.id
                for index, note in enumerate(self.bus.system_document.sheet_notes)
                if index in set(notes)
            )
            if ids:
                result = self.bus.dispatch(
                    "sheet.note.delete", DeleteSheetNotesPayload(ids=ids)
                )
                if not result.ok:
                    self.statusBar().showMessage(refused(result), 8000)
            self.schematic_view.set_selection([], [])
            return
        refs = self._sheet_selection()
        design = [part for part in self.bus.system_document.parts if part.ref in set(refs)]
        # One gesture is one undo step, as it is on the board.
        together = {part.ref for part in design} if len(design) > 1 else set()
        for ref in refs:
            if ref not in together:
                self._remove_symbol(ref)
        if together:
            result = self.bus.dispatch(
                "part.deleteMany", DeletePartsPayload(ids=tuple(part.id for part in design))
            )
            if not result.ok:
                self.statusBar().showMessage(refused(result), 8000)
                return
            self._schematic_ref = None
            self._sync_schematic_highlight()
            self.statusBar().showMessage(did(result.description), 6000)

    def on_schematic_auto_layout(self) -> None:
        """Arrange the sheet -- or a multi-symbol selection on it -- into an editable
        layout in one undo step."""
        selected = tuple(self._sheet_selection())
        refs = selected if len(selected) > 1 else ()
        result = self.bus.dispatch("sheet.arrange", ArrangeSheetPayload(refs=refs))
        if not result.ok:
            self.statusBar().showMessage(refused(result), 6000)
            return
        self.notify(
            did(result.description),
            kind="success",
            action_label=_plain(t("&Undo")),
            action=self._undo_from_toast(),
            status_ms=6000,
        )

    def _on_part_dropped(self, ref: str, hole: object) -> None:
        """A symbol was dragged off the sheet and dropped on a hole.

        TWO COMMANDS BEHIND ONE GESTURE, and which one it is depends on which list the part
        is in -- the same split ``on_schematic_remove`` already makes. A part in the design
        is PLACED there; one already on the board is MOVED there, because dragging a symbol
        whose part is already down can only mean "put it here instead".

        The hole is whatever was under the pointer. It is checked by the command rather than
        here: ``part.place`` and ``component.move`` both refuse a part that would hang off
        the board, and a second opinion in the view is a second thing to keep in step.
        """
        if not isinstance(hole, HoleCoord):
            return
        elsewhere = next(
            (c for b, c in placed_components(self.bus.system_document)
             if c.ref == ref and b != self.bus.board_id),
            None,
        )
        if elsewhere is not None:
            # A part on another board, dropped on this one: it moves here, one step.
            self.move_to_board(elsewhere.id, self.bus.board_id, hole)
            return
        document = self.bus.document
        component = next((c for c in document.components if c.ref == ref), None)
        if component is not None:
            result = self.bus.dispatch(
                "component.move", MoveComponentPayload(id=component.id, anchor=hole)
            )
        else:
            part = next((p for p in document.parts if p.ref == ref), None)
            if part is None:
                return
            result = self.bus.dispatch(
                "part.place",
                PlacePartsPayload(
                    placements=(
                        PartPlacement(id=part.id, anchor=hole, side=self.scene.placing_face()),
                    ),
                    label=f"Place {ref} at {format_hole(hole, document.board)}",
                ),
            )
        if not result.ok:
            self.statusBar().showMessage(refused(result), 8000)
            return
        self.statusBar().showMessage(did(result.description), 6000)
        self._sync_schematic_highlight()

    def _on_footprint_dropped(self, footprint_id: str, hole: object) -> None:
        """A row was dragged out of the Parts panel and dropped on a hole.

        THROUGH THE SAME ARMING the list has always used, rather than dispatching
        ``component.place`` here: ``place_armed`` is where the next free reference, the
        typed value, the "this hole is already taken" warning and the placed signal all
        live, and a second route into the document would be a second place for any of them
        to be forgotten. So the drop selects the part -- which arms it -- and then places
        it, and the part stays armed afterwards so the next one can be clicked down without
        going back to the list.
        """
        if not isinstance(hole, HoleCoord):
            return
        # Pressing on the row to drag it already selected -- and armed -- it, with whatever
        # the catalog says about the part; re-selecting by footprint would find the bare
        # package's row instead and drop a plain TO-92 where a BC547 was dragged.
        if self.scene.armed_footprint_id != footprint_id:
            self._select_library_footprint(footprint_id)
        if self.scene.armed_footprint_id != footprint_id:
            # A generated or custom part that is not in the list -- arm it directly.
            self.scene.arm_placement(footprint_id)
        self._record_lib_recent(catalog_id=self._armed_catalog_id, footprint_id=footprint_id)
        self.scene.place_armed(hole)

    def _on_schematic_part_activated(self, ref: str) -> None:
        if self._said_it_is_elsewhere(ref):
            return
        component = next((c for c in self.bus.document.components if c.ref == ref), None)
        if component is not None:
            self.on_component_properties(component.id)
            return
        if any(p.ref == ref for p in self.bus.document.parts):
            # A part only in the design: it in Properties, the keyboard in its Value, which
            # is what a double-click on a resistor came to change.
            self._show_symbol_in_properties(ref)
            self.inspector.focus_field("value")

    # -- drawing the circuit --------------------------------------------------

    def on_schematic_add_part(self) -> None:
        """Put a part in the design: the Library, its search ready, the sheet in front.

        THE LIBRARY AND NOT A DIALOG. Add Part was a modal copy of the Library -- the same
        tree and filter -- with a reference, a value and a pinout under it that are fields
        in Properties now. Here the search is typed into, Enter or a double-click puts the
        part on the sheet (``_on_library_item_activated``), and Properties shows it to be
        named. The schematic-first half of the work: nothing else could put a part in a
        document without a hole on a board to put it in.
        """
        self.show_schematic()
        self.dock_library.show()
        self.dock_library.raise_()
        self.library_filter.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.library_filter.selectAll()
        self.statusBar().showMessage(
            t("Type what the part is; Enter puts it on the sheet."), 8000
        )

    def _on_library_return(self) -> None:
        """Enter in the Library's search: the part chosen in the list, else the first it
        lists. With the sheet in front it goes on the sheet; with the board, choosing it
        arms it to be placed, as a click in the list does."""
        tree = self.library_tree
        item: QTreeWidgetItem | None = tree.currentItem()
        if item is None or not isinstance(item.data(0, ROLE_FOOTPRINT_ID), str):
            item = self._first_library_part()
        if item is None:
            self.statusBar().showMessage(t("No part in the Library matches that."), 5000)
            return
        tree.setCurrentItem(item)
        item.setSelected(True)
        tree.scrollToItem(item)
        if searched_value(self.library_filter.text()) is not None:
            # The part may have been chosen already, so no selection changed: the value
            # typed is given to it all the same.
            self._on_library_selection_changed()
        self._on_library_item_activated(item)

    def _first_library_part(self) -> QTreeWidgetItem | None:
        """The first part the Library lists, in the order it lists them."""
        tree = self.library_tree

        def first(item: QTreeWidgetItem) -> QTreeWidgetItem | None:
            if isinstance(item.data(0, ROLE_FOOTPRINT_ID), str) and not item.isHidden():
                return item
            for index in range(item.childCount()):
                child = item.child(index)
                found = first(child) if child is not None else None
                if found is not None:
                    return found
            return None

        for index in range(tree.topLevelItemCount()):
            top = tree.topLevelItem(index)
            found = first(top) if top is not None and not top.isHidden() else None
            if found is not None:
                return found
        return None

    def _on_library_item_activated(self, item: QTreeWidgetItem, _column: int = 0) -> None:
        """Enter or a double-click on a Library part, with the sheet in front: the part in
        the design, on the sheet, and in Properties. With the board in front, choosing a
        part has already armed it to be placed, which is the board's own way in."""
        footprint_id = item.data(0, ROLE_FOOTPRINT_ID)
        catalog_id = item.data(0, ROLE_CATALOG_ID)
        if isinstance(footprint_id, str):
            self._record_lib_recent(catalog_id=catalog_id, footprint_id=footprint_id)
        if not isinstance(footprint_id, str) or not self._is_in_front(self.dock_schematic):
            return
        ref = self._add_part_to_design(footprint_id)
        if ref is None:
            return
        # In hand on the board is the part just added, not its footprint again; Properties
        # shows it, as a part of the design.
        self.scene.arm_part(self._id_of(ref))
        self._refresh_schematic_panel()
        self._show_symbol_in_properties(ref)

    def _show_symbol_in_properties(self, ref: str) -> None:
        """One symbol, selected on the sheet and shown in Properties."""
        self.schematic_view.set_selection([ref])
        self._schematic_ref = ref
        self._selection_from = "sheet"
        self._sync_schematic_highlight()
        self._refresh_properties()

    def on_schematic_part_properties(self, part_id: str) -> None:
        """Another package for a part still only in the design: the package picker, as a
        placed part's Change… is -- one ``part.update``."""
        part = next((p for p in self.bus.document.parts if p.id == part_id), None)
        if part is None:
            return
        chosen = self._pick_package(part.footprint_id)
        if chosen is None:
            return
        footprint_id, catalog = chosen
        value, names, symbol, roles = self._what_a_package_brings(
            footprint_id, catalog, part.value, part.pin_names, part.symbol
        )
        result = self.bus.dispatch(
            "part.update",
            UpdatePartPayload(
                id=part_id, value=value, footprint_id=footprint_id, pin_names=names,
                symbol=symbol, pin_roles=roles,
            ),
        )
        if not result.ok:
            self.statusBar().showMessage(refused(result), 8000)
            return
        self._sync_schematic_highlight()

    def on_sheet_tool(self, tool: str) -> None:
        """Arm one of the sheet's tools. Exactly one is armed, always.

        The button group already keeps that true among the buttons; this keeps the VIEW in
        step with it, which is the half that matters, and puts the tool's one line of
        instruction in the status bar.

        A drawing tool brings the sheet forward, as a board tool brings the board: Circuit ▸
        Drawing Tools reaches these from the board too, and armed behind it the tool waited
        for a click on a sheet nobody could see. The pointer does not, being what Escape
        puts back from anywhere.
        """
        if tool != "select" and not self.schematic_is_showing():
            self.show_schematic()
        self.schematic_view.set_tool(cast("SheetTool", tool))
        shape_names = {"rectangle": t("Box"), "line": t("Line"), "circle": t("Circle")}
        if tool in shape_names:
            # The Box button stands for every shape and says which one it is holding.
            self._sheet_shape = tool
            box = self.act_sheet_tool["rectangle"]
            box.setChecked(True)
            box.setText(shape_names[tool])
        else:
            action = self.act_sheet_tool.get(tool)
            if action is not None and not action.isChecked():
                action.setChecked(True)
        hint = {
            "select": "",
            "wire": t(
                "Click a pin or a wire, then wherever the wire turns, then the pin or wire "
                "it ends on. Backspace takes back a corner; Esc drops the wire."
            ),
            "label": t(
                "Click a pin or a wire and name its net. Two pins with one name are one "
                "net. Esc cancels."
            ),
            "port": t(
                "Click a pin to put {name} on it, or empty sheet to put it down and wire "
                "pins to it with Connect. Esc puts the tool down."
            ).format(name=self.schematic_view.port_name),
            "text": t("Click where the text goes. Esc cancels."),
            "line": t("Drag out the shape. Esc cancels."),
            "rectangle": t("Drag out the shape. Esc cancels."),
            "circle": t("Drag out the shape. Esc cancels."),
        }.get(tool, "")
        if hint:
            self.statusBar().showMessage(hint, 0)
        else:
            self.statusBar().clearMessage()

    def _on_sheet_footprint_dropped(self, footprint_id: str, x: float, y: float) -> None:
        """A row dragged out of the Parts panel and dropped on the sheet.

        ``part.add`` and not ``component.place``: the board is not involved, which is the
        whole point of drawing a circuit before laying one out. It lands where it was
        dropped rather than wherever the layout would have put it, which means the sheet is
        frozen if it was not already -- dropping a part somewhere is saying where it goes.

        Pressing on the row to drag it selected it, which armed the board to place its
        footprint: on the board a click put down a second part beside the one on the sheet.
        What is in hand on the board is the part just dropped (``BoardScene.arm_part``), as
        after Enter and a double-click.
        """
        ref = self._add_part_to_design(footprint_id)
        if ref is None:
            return
        self._record_lib_recent(catalog_id=self._armed_catalog_id, footprint_id=footprint_id)
        self.scene.arm_part(self._id_of(ref))
        self._refresh_schematic_panel()
        self._dispatch_sheet_layout(
            {ref: Point2(x=x, y=y)}, f"Add {ref} to the sheet at ({x:.0f}, {y:.0f})"
        )
        self._sync_schematic_highlight()

    def _add_part_to_design(self, footprint_id: str) -> str | None:
        """``part.add`` for a Library row, with the next free reference and, when the row is
        a catalog part, what it says about itself. The new reference, or None if refused."""
        footprint = get_footprint(footprint_id)
        if footprint is None:
            self.statusBar().showMessage(
                t("No package called {id}.").format(id=footprint_id), 6000
            )
            return None
        # The row dragged is the one selected, and its catalog part -- if it is one -- is
        # what the scene is armed with: the same names and symbol the board would give it.
        template = self.scene.armed_footprint_id == footprint_id
        ref = next_reference(
            self.bus.system_document, footprint_id, self.scene.placement_prefix if template else None
        )
        result = self.bus.dispatch(
            "part.add",
            AddPartPayload(
                ref=ref,
                footprint_id=footprint_id,
                value=self.placing_value.text().strip(),
                pin_names=self.scene.placement_pin_names if template else (),
                pin_roles=self.scene.placement_roles_for(footprint_id) if template else (),
                symbol=self.scene.placement_symbol if template else None,
            ),
        )
        if not result.ok:
            self.statusBar().showMessage(refused(result), 8000)
            return None
        self._schematic_ref = ref
        self.statusBar().showMessage(did(result.description), 6000)
        return ref

    def _on_schematic_pin_clicked(self, ref: str, pin: str) -> None:
        """Say what the half-made pair is waiting for, and nothing else.

        THE VIEW DECIDES WHAT A SECOND CLICK MEANS now, because a wire tool that draws a
        wire has to know where the line goes -- and where it goes is the two pin anchors,
        which only the drawing has. What it emits then is ``wireDrawn``, which is one
        command that joins the pins AND stores the line. This is left with the half of the
        gesture that is a message.
        """
        if not ref:
            self.statusBar().showMessage(t("Cancelled."), 4000)
            return
        self.statusBar().showMessage(
            t("From {pin} — click where it turns, then the pin or the wire it joins.").format(
                pin=f"{ref}.{pin}"
            ),
            0,
        )

    def on_schematic_remove(self) -> None:
        """Take the selected part out of the design, or off the board.

        TWO DIFFERENT ACTIONS BEHIND ONE BUTTON, and the difference is which list the part
        is in rather than a mode. A part in the design is deleted outright and its
        connections go with it. A part on the BOARD is unplaced — it goes back to the
        design with its wiring intact, because "I put this in the wrong hole" is what
        somebody clicking Remove on a placed part almost always means, and deleting the
        circuit around it would be a much larger answer than the question.
        """
        if self._schematic_ref is not None:
            self._remove_symbol(self._schematic_ref)

    def mount_off_board(self, ref: str) -> bool:
        """Take a part off the board and wire it to the board instead, in one undo step.

        A pot onto the panel, a jack into the enclosure: the part keeps its reference, its
        value and its nets, and its package becomes the pads its wires land in
        (``footprints.off_board_mount``), keeping what the package used to say -- an LED's
        A and K, a pot's symbol. On the board it is one ``component.update``; in the design
        one ``part.update``. Returns whether it happened.
        """
        document = self.bus.document
        component = next((c for c in document.components if c.ref == ref), None)
        part = next((p for p in document.parts if p.ref == ref), None)
        target = component if component is not None else part
        footprint = get_footprint(target.footprint_id) if target is not None else None
        if target is None or footprint is None:
            self.statusBar().showMessage(
                t("{ref} has no package this program can build.").format(ref=ref), 6000
            )
            return False
        try:
            mount = off_board_mount(target, footprint)
        except ValueError as error:
            self.statusBar().showMessage(say(str(error)), 8000)
            return False
        if component is not None:
            result = self.bus.dispatch(
                "component.update",
                UpdateComponentPayload(
                    id=component.id,
                    footprint_id=mount.footprint_id,
                    pin_names=mount.pin_names,
                    symbol=mount.symbol,
                ),
            )
        else:
            assert part is not None
            result = self.bus.dispatch(
                "part.update",
                UpdatePartPayload(
                    id=part.id,
                    footprint_id=mount.footprint_id,
                    pin_names=mount.pin_names,
                    symbol=mount.symbol,
                ),
            )
        if not result.ok:
            self.statusBar().showMessage(refused(result), 8000)
            return False
        self.statusBar().showMessage(
            t(
                "{ref} is off the board now, wired to it. Its wires land where its pins were; "
                "the build guide says where each one goes."
            ).format(ref=ref),
            8000,
        )
        return True

    def _remove_symbol(self, ref: str) -> None:
        """The body of the above, on a named part rather than on the selection.

        Split out for the context menu, which acts on what the pointer was over. Same rule
        as ``board_menu``: a menu built over one part must not act on another.
        """
        found = next(
            ((b, c) for b, c in placed_components(self.bus.system_document) if c.ref == ref), None
        )
        component = found[1] if found is not None else None
        if found is not None:
            # On whichever board it is on: taking a part back into the design needs no view
            # of its board.
            result = self.bus.dispatch(
                *self._on_board(found[0], "component.unplace", UnplaceComponentPayload(id=found[1].id))
            )
        else:
            part = next((p for p in self.bus.system_document.parts if p.ref == ref), None)
            if part is None:
                self.statusBar().showMessage(
                    t("{ref} is only named by a net; edit the net to remove it.").format(
                        ref=ref
                    ),
                    6000,
                )
                return
            result = self.bus.dispatch("part.delete", DeletePartPayload(id=part.id))
        if not result.ok:
            self.statusBar().showMessage(refused(result), 8000)
            return
        if component is None:
            self._schematic_ref = None
        self._sync_schematic_highlight()
        self.statusBar().showMessage(did(result.description), 6000)

    # -- editing the circuit from the sheet ------------------------------------
    #
    # WHAT A RIGHT-CLICK ON A SHEET CAN OFFER IS WHAT THE THING UNDER IT *IS*. The drawing
    # is derived and has nothing to edit; a wire is a net, a symbol is a part, and the
    # pin under the pointer is one node of one net. So every entry below is a command
    # about the CIRCUIT, and each of them already existed -- reached from a tree of twenty
    # net names in the Nets dock, or from a dialog with three fields, rather than from the
    # thing that is wrong. That is the whole value: same commands, a door where you are
    # looking.
    #
    # Except one. Taking a single pin off a net has no other door on the sheet at all, and
    # it is exactly the operation you ask for while looking at the pin.

    def _rename_symbol(self, ref: str) -> None:
        """A new designator: the part's Reference in Properties.

        THE WIRING COMES WITH IT (``commands.rename_in_nets``), which is the only reason
        this is safe to offer from a menu: R1 wired into six nets and relabelled R7 used to
        come out connected to nothing.
        """
        document = self.bus.system_document
        if not any(p.ref == ref for p in circuit_parts(document)):
            return
        if self._said_it_is_elsewhere(ref):
            return
        self._show_symbol_in_properties(ref)
        self.inspector.focus_field("ref")

    def _duplicate_symbol(self, ref: str) -> None:
        """Another part of the same kind and value, with the next free designator.

        Drawing a circuit is repetitive in a way laying one out is not -- four identical RC
        pairs, eight identical inputs -- and the only way to state the second one was the
        Add Part dialog and its three fields again.

        IT ARRIVES IN THE DESIGN, not on the board, even when the part copied is placed:
        the copy has no position and nothing here is entitled to guess one. And it arrives
        WIRED TO NOTHING, the same call ``ui/clipboard`` makes about a pasted block's net
        claim -- a copy of R1 is not R1, and putting it on R1's nets would tell LVS the
        design has a part it has never heard of wired in parallel with one it has.
        """
        document = self.bus.system_document
        source: SchematicPart | ComponentInstance | None = next(
            (part for part in document.parts if part.ref == ref), None
        )
        if source is None:
            source = next((c for c in every_component(document) if c.ref == ref), None)
        if source is None:
            return
        result = self.bus.dispatch(
            "part.add",
            AddPartPayload(
                ref=next_reference(document, source.footprint_id),
                footprint_id=source.footprint_id,
                value=source.value,
            ),
        )
        if not result.ok:
            self.statusBar().showMessage(refused(result), 8000)
            return
        self._sync_schematic_highlight()
        self.statusBar().showMessage(did(result.description), 6000)

    def _auto_one_symbol(self, ref: str) -> None:
        """Arrange one symbol around its connections, leaving the rest where they were put.

        Dispatches ``sheet.arrange`` for the single ref rather than ``symbol.auto``: removing
        one entry from a frozen sheet parks that symbol in the overflow column at the right
        edge, whereas ``sheet.arrange(refs=(ref,))`` re-lays it beside its neighbours while
        keeping every other placement intact.
        """
        result = self.bus.dispatch("sheet.arrange", ArrangeSheetPayload(refs=(ref,)))
        self.statusBar().showMessage(
            did(result.description) if result.ok else refused(result), 6000
        )

    def _disconnect_one_pin(self, net_id: NetId, node: NetNode) -> None:
        """Take one pin off one net.

        The Nets dock can do this from its tree; here it is asked for while looking at the
        pin, which is where somebody notices that it is wired to the wrong thing.
        """
        result = self.bus.dispatch(
            "net.disconnect", DisconnectPinsPayload(id=net_id, nodes=(node,))
        )
        self.statusBar().showMessage(
            did(result.description) if result.ok else refused(result), 6000
        )

    def _rename_net(self, net_id: NetId) -> None:
        """A net's name: its Name in Properties (``_edit_net``)."""
        self._edit_net(net_id)
    def _set_net_class(self, net_id: NetId, net_class: NetClass) -> None:
        """Signal, ground or power -- which is not a label on this sheet.

        A ground or power net is drawn as RAIL GLYPHS rather than as a wire, and is kept
        out of the layering graph that decides the columns (a rail touching every part
        makes every part adjacent to every other, which collapses the sheet into a
        hairball). The placer reads the same fact for the same reason. So this entry
        changes what the drawing looks like and what an auto-placement looks like, not
        just what DRC says -- which is why it is on the menu at all.
        """
        result = self.bus.dispatch(
            "net.update", UpdateNetPayload(id=net_id, net_class=net_class)
        )
        self.statusBar().showMessage(
            did(result.description) if result.ok else refused(result), 6000
        )

    def _net_face_menu(self, net_id: NetId, parent: QWidget) -> QMenu | None:
        """Net Face: which face Auto-wire lays the net on, checked at the one it prefers.

        None on a board with no pads on the component side, where there is one face and
        nothing to choose. Built with its parent, for the reason Net Class is.
        """
        if not has_component_side_copper(self.bus.document.board):
            return None
        net = next((n for n in self.bus.system_document.nets if n.id == net_id), None)
        if net is None:
            return None
        faces = QMenu(t("Net &Face"), parent)
        faces.setToolTipsVisible(True)
        for side, _label, accelerated, description in NET_FACES:
            action = faces.addAction(t(accelerated))
            action.setToolTip(t(description))
            action.setCheckable(True)
            action.setChecked(net.preferred_side == side)
            action.triggered.connect(
                lambda _checked=False, i=net_id, v=side: self._set_net_face(i, v)
            )
        return faces

    def _set_net_face(self, net_id: NetId, side: BoardSide | None) -> None:
        """The face a net's copper prefers. It changes no copper: it is read the next time
        the net is wired, which the status line says."""
        result = self.bus.dispatch(
            "net.update", UpdateNetPayload(id=net_id, preferred_side=side)
        )
        if not result.ok:
            # Done is said by on_bus_changed, as for the Face row's buttons.
            self.statusBar().showMessage(refused(result), 8000)

    def on_schematic_place_all(self) -> None:
        """Move the whole design onto the board, arranged. The step this panel exists to
        lead to.

        THIS USED TO PUT THE PARTS IN A GRID and tell the user to press Ctrl+Shift+A. The
        argument for that was real -- working out where parts go is the one step of this
        application somebody most wants to watch and re-run, and hiding it inside a button
        called "Place on the Board" hides it. What it missed is that the grid is not a
        neutral starting point: it is ordered by REFERENCE, which is to say by nothing at
        all, and handing somebody a board laid out by the alphabet as the first thing they
        see of their own circuit is a worse introduction than a second of waiting. The
        button now does the whole job, and Ctrl+Shift+A is still there to do it again from
        a different seed on a board the user has since changed.

        TWO DECISIONS, IN THE ORDER A PERSON MAKES THEM. Which board to buy comes first,
        because a perfboard is bought before it is populated and this is the last moment
        the answer is still free -- and only when the board is still empty, since a board
        with parts on it has already been chosen. Then the arrangement.

        ONE UNDO STEP for the placement, which is what makes the whole thing safe to try:
        the optimised anchors are worked out on a PREVIEW document and committed as a
        single ``part.place``. Changing the board is its own decision and stays its own
        step.

        Parts already on the board are not moved. Putting a design on the board is not the
        moment to rearrange what somebody has already positioned -- that is auto-place,
        and it is a separate gesture the user asks for by name.
        """
        document = self.bus.document
        parts = document.parts
        if not parts:
            self.statusBar().showMessage(t("Every part in the design is already on the board."), 6000)
            return

        if (
            not document.components
            and not self._board_chosen
            and not self._offer_a_board_size(document)
        ):
            return
        document = self.bus.document  # The board may have changed under us.

        placed = self._tried_placement(document)
        if placed is None:
            placed = self._run_planner(
                t("Arranging the circuit on the board…"),
                lambda should_stop: place_design(
                    document,
                    self.lookup,
                    PlacementOptions(seed=self._place_seed),
                    should_stop=should_stop,
                    mapper=planner_pool.mapper_for(should_stop),
                ),
            )
            if placed is None:
                return
        if not placed.placements:
            self.statusBar().showMessage(
                t("No room on this board for the parts in the design. Make it bigger, or "
                  "place them one at a time."),
                8000,
            )
            return

        result = self.bus.dispatch("part.place", placed.payload())
        if not result.ok:
            self.statusBar().showMessage(refused(result), 10000)
            return
        unplaced = len(placed.unplaced)
        note = "; " + t("{count} would not fit").format(count=unplaced) if unplaced else ""
        self.statusBar().showMessage(
            f"{did(result.description)}{note}. "
            + t("Ctrl+R wires it; Ctrl+Shift+A tries another arrangement."),
            12000,
        )
        self._sync_schematic_highlight()

    def _offer_a_board_size(self, document: PerfDocument, always: bool = False) -> bool:
        """Ask which stock board the circuit is going on. False means the user cancelled.

        Three steps, each its own method so a test can stand in for one without reaching
        into Qt: the boards are TRIED (``_board_choice``), the question is ASKED
        (``_ask_which_board``), and the answer is USED (``_use_board``).

        Silent when nothing can be suggested -- a design of parts the registry does not
        know, or a board family with no stock sizes -- because a dialog with nothing in it
        is a dialog that only wastes a decision. Unless the user ASKED which board
        (``always``, the Board step): then the answer is the board's own setup, since
        silence in reply to a question reads as a button that does nothing.
        """
        suggestions = suggest_boards(
            document.board, design_entries(document), document.nets, self.lookup
        )
        if not suggestions:
            return self.on_design_board() if always else True
        self._planner_took_aside = False
        choice = self._board_choice(document, suggestions)
        if self._planner_took_aside:
            # Other Board, pressed while the stock perfboards were being tried: the answer
            # is a breadboard or a stripboard, and no perfboard verdict is wanted.
            return self.on_design_board()
        accepted, chosen = self._ask_which_board(choice, document)
        if not accepted:
            return False
        if chosen is None:
            return True
        return self._use_board(choice, chosen)

    def _board_choice(
        self, document: PerfDocument, suggestions: Sequence[BoardSuggestion]
    ) -> BoardChoice:
        """The boards tried with the design built on them (``boardfit.choose_board``), off
        the UI thread and named one by one as they are tried.

        Remembered for the design it was worked out for -- asking twice about one design is
        seconds nobody should pay twice -- but only when the search FINISHED. A choice that
        was cancelled part way is an answer about the boards tried so far, and the next
        question should be allowed to finish it.
        """
        key = placement_inputs(document)
        if self._judged is not None and self._judged[0] == key:
            return self._judged[1]
        trying: dict[str, str] = {}

        def label() -> str:
            board = trying.get("board")
            if board is None:
                return t("Trying your circuit on smaller boards…")
            return t("Trying your circuit on a {board} board…").format(board=board)

        choice = self._run_planner(
            label,
            lambda should_stop: choose_board(
                document,
                self.lookup,
                suggestions,
                should_stop=should_stop,
                # On the worker thread: a plain assignment, which the label reads back.
                on_trial=lambda preset: trying.__setitem__("board", preset.name),
                mapper=planner_pool.mapper_for(should_stop),
            ),
            stopped=t("Cancelled before a board was tried; nothing changed."),
            aside=t("Other Board…"),
        )
        if not isinstance(choice, BoardChoice):
            # Only a stub in a test gets here; the question still has to be answerable.
            reference = recommended_board(suggestions)
            return BoardChoice(tuple(suggestions), reference, (), reference, False)
        if choice.complete:
            self._judged = (key, choice)
        elif not self._planner_took_aside:
            # Said on the bar, which kept whatever it said before the trial: the question
            # that follows has only the boards tried before Cancel, and this is why.
            tried = len(choice.verdicts)
            self.statusBar().showMessage(
                counted(
                    tried,
                    t("Trying boards was cancelled after {count} board."),
                    t("Trying boards was cancelled after {count} boards."),
                )
                if tried
                else t("Cancelled before a board was tried; nothing changed."),
                10000,
            )
        return choice

    def _taking_up(self, payload: ApplyBoardPresetPayload) -> ApplyBoardPresetPayload | None:
        """``payload``, asked about first when the new board has no room for copper, cuts
        or labels already on this one: with ``take_up`` set when the answer is yes, None
        when it is no. Unchanged when nothing falls off.

        A board trial judges a board with the copper stripped, so the question offered
        boards the command then refused over a wire left from the board before -- "Conductor
        cond-133 passes through L23", as the whole answer. Taking it up is the command's own
        step, so one Ctrl+Z puts the board and the copper back together.
        """
        left = left_off_board(self.bus.document, payload)
        if not left:
            return payload
        lines = [
            counted(
                len(left.conductor_ids),
                t("{count} conductor: a wire or a solder run"),
                t("{count} conductors: wires and solder runs"),
            )
            if left.conductor_ids
            else "",
            counted(len(left.cut_ids), t("{count} track cut"), t("{count} track cuts"))
            if left.cut_ids
            else "",
            counted(len(left.note_ids), t("{count} label"), t("{count} labels"))
            if left.note_ids
            else "",
        ]
        listed = "".join(f"<li>{line}</li>" for line in lines if line)
        body = (
            "<p>" + t("The new board has no room for these, so they are taken up with it:")
            + f"</p><ul>{listed}</ul><p>"
            + t("One Ctrl+Z puts the board and all of it back.")
            + "</p>"
        )
        if not self._confirm(t("Take up what does not fit?"), body, t("Use This Board")):
            return None
        return dataclasses.replace(payload, take_up=True)

    def _ask_which_board(
        self, choice: BoardChoice, document: PerfDocument
    ) -> tuple[bool, BoardSuggestion | None]:
        """(accepted, the board chosen or None to keep the one it has).

        Other Board goes to Board Setup, and what it set up is the board kept.
        """
        dialog = BoardSizeDialog(
            choice.suggestions,
            document.board,
            choice.recommended,
            self,
            document=document,
            lookup=self.lookup,
            verdicts=choice.verdicts,
            complete=choice.complete,
        )
        answer = _answer(dialog)
        if answer == BoardSizeDialog.OTHER_BOARD:
            return self.on_design_board(), None
        if answer != QDialog.DialogCode.Accepted:
            return False, None
        return True, dialog.chosen()

    def _use_board(self, choice: BoardChoice, chosen: BoardSuggestion) -> bool:
        """Put the document on the board chosen, and keep the placement that board was
        judged by for Place on the Board to commit.

        WHAT WAS JUDGED IS WHAT LANDS. The trial already placed the design on this board,
        and placing it again would be seconds spent on an answer that could come out
        differently from the one the dialog just showed. It is kept against the design it
        was worked out for (``placer.placement_inputs``), so any edit in between -- a part
        added, a net changed -- throws it away and placing works it out afresh.
        """
        payload = self._taking_up(preset_payload(chosen.preset, chosen.board))
        if payload is None:
            return False
        result = self.bus.dispatch("board.applyPreset", payload)
        if not result.ok:
            QMessageBox.warning(self, t("Board refused"), refused(result))
            return False
        verdict = choice.verdict_for(chosen.preset)
        if (
            verdict is not None
            and verdict.trial.document is not None
            and verdict.trial.placed is not None
        ):
            self._placement_ready = (placement_inputs(verdict.trial.document), verdict.trial.placed)
        self.view.fit_board()
        return True

    def _tried_placement(self, document: PerfDocument) -> DesignPlacement | None:
        """The placement a board trial worked out for exactly this document, used once."""
        ready = self._placement_ready
        self._placement_ready = None
        if ready is None or ready[0] != placement_inputs(document):
            return None
        return ready[1]

    def _on_schematic_net_clicked(self, net_id: str) -> None:
        """Selecting the net in the dock is what lights it up everywhere else.

        Deliberately routed through the Nets panel rather than highlighting three views by
        hand: that panel's selection already drives the board and the schematic, so one
        path means the three cannot end up disagreeing about what is selected.
        """
        self._select_net(net_id)

    # -- the build guide, in the window ---------------------------------------
    #
    # The guide is what this application is FOR: the board on screen is a means to a
    # person at a bench with an iron. Until now the only way to see one was to export four
    # files and go and find them, so the order the tool had worked out -- shortest part
    # first, jumpers before whatever stands on them, ICs last -- was invisible while the
    # board was being designed, which is when it is worth knowing.
    #
    # Closed by default and rebuilt only while open, for the reason the 3D panel is:
    # build_guide runs DRC and LVS, and paying for that on every keystroke to fill a
    # panel nobody has open is the same mistake twice.

    def _build_guide_dock(self) -> None:
        """The Build Guide's dock, and its actions; its panel when first wanted.

        THE PANEL IS BUILT WHEN SOMETHING FIRST ASKS FOR IT -- the dock coming in front, a
        step picked from the menu, a test reading the list -- through the properties below.
        The bench, the list and the stack that holds them were about 20 ms of every start,
        for a panel that starts closed behind the board and that most sessions never open.
        The dock itself is made now, empty: ``restoreState`` matches docks by name, and the
        View menu offers the dock's own toggle.
        """
        # Actions, for the guide's corner, as every view's tools are: they were a row of
        # push buttons under the list, the one panel left with one. Made with the dock, not
        # the panel: the menus and the command search list them from the start.
        self.act_next_step = QAction(icons.icon("next-step"), t("Next Step to Do"), self)
        self.act_next_step.setToolTip(
            t("The first step not ticked off yet, shown on the board and in 3D.")
        )
        self.act_next_step.triggered.connect(self.on_next_step_to_do)
        self.act_clear_progress = QAction(icons.icon("clear"), t("Clear Progress"), self)
        self.act_clear_progress.setToolTip(t("Untick every step of this board."))
        self.act_clear_progress.triggered.connect(self.on_clear_progress)

        dock = QDockWidget(t("Build Guide"), self)
        dock.setObjectName("dockGuide")
        dock.setWidget(QWidget())
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)
        self.dock_guide = dock
        dock.hide()
        dock.visibilityChanged.connect(self._on_guide_visibility_changed)
        self._guide_pages_widget: QStackedWidget | None = None
        # Assembly mode: the editing panels step aside while the guide is in front, and the
        # layout saved or photographed meanwhile is the one they were in (``ui/benchguide.py``).
        self._assembly = AssemblyMode(
            self, dock, self.dock_board, WINDOW_STATE_VERSION, keep=(self.update_strip,)
        )

    @property
    def guide_built(self) -> bool:
        """Whether the guide's panel has been made yet."""
        return getattr(self, "_guide_pages_widget", None) is not None

    def _guide_panel(self) -> None:
        if self._guide_pages_widget is None:
            self._build_guide_panel()

    @property
    def guide_pages(self) -> QStackedWidget:
        self._guide_panel()
        assert self._guide_pages_widget is not None
        return self._guide_pages_widget

    @property
    def guide_tree(self) -> QTreeWidget:
        self._guide_panel()
        return self._guide_tree_widget

    @property
    def guide_summary(self) -> QLabel:
        self._guide_panel()
        return self._guide_summary_widget

    @property
    def _guide_empty(self) -> EmptyOverlay:
        self._guide_panel()
        return self._guide_empty_widget

    @property
    def bench(self) -> BenchView:
        self._guide_panel()
        return self._bench_widget

    @property
    def guide_overview(self) -> QWidget:
        self._guide_panel()
        return self._guide_overview_widget

    @property
    def guide_tools(self) -> FloatingBar:
        self._guide_panel()
        return self._guide_tools_widget

    def _build_guide_panel(self) -> None:
        """The guide's panel: the bench in front, the list behind it, the list's corner."""
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        self._guide_summary_widget = QLabel()
        self._guide_summary_widget.setWordWrap(True)
        theme.tone(self._guide_summary_widget, "secondary")
        layout.addWidget(self._guide_summary_widget)

        self._guide_tree_widget = QTreeWidget()
        self._guide_empty_widget = EmptyOverlay(
            self._guide_tree_widget.viewport(),
            EmptyState(
                t("The guide writes itself"),
                t("Once parts are on the board, this becomes the soldering order, one step "
                  "at a time."),
                button=(t("Place on the Board"), lambda: self.act_sch_place.trigger()),
                icon="guide",
            ),
            lambda: not self.bus.document.components,
        )
        # ONE column: what goes in, then where. It was two -- the step and a Where column --
        # in a dock a few hundred pixels wide, and whichever way the width was shared one
        # of them was cut to "R1…" or pushed off the edge. In a single line the part is
        # always read first and the holes follow as far as there is room; the whole line
        # is the row's tooltip.
        self._guide_tree_widget.setHeaderHidden(True)
        self._guide_tree_widget.setRootIsDecorated(True)
        # Two levels deep in that same narrow dock; Qt's 20 px a level was a fifth of it
        # spent on nothing.
        self._guide_tree_widget.setIndentation(12)
        self._guide_tree_widget.itemSelectionChanged.connect(self._on_guide_step_selected)
        layout.addWidget(self._guide_tree_widget)

        # WHERE YOU ARE IN THE BUILD. Each step has a tick, kept per board in the settings
        # (``PROGRESS_GROUP``); Next Step to Do picks the first one without, which is the
        # step to show on the board and in 3D when somebody comes back to the bench.
        self._guide_tree_widget.itemChanged.connect(self._on_guide_item_changed)
        # Room at the foot of the list for the corner, so it covers no step.
        layout.addSpacing(theme.SPACE["2xl"] * 2)

        # THE BENCH IN FRONT, THE LIST BEHIND IT (``ui/benchguide.py``): one step at a
        # time, large, with Back and "Done, next" -- the list above is its Overview.
        self._guide_overview_widget = panel
        self._bench_widget = BenchView(
            self._bench_picture,
            picture_3d=self._bench_picture_3d,
            mount_3d=self._mount_bench_3d,
            part_icon=self._bench_part_icon,
        )
        self._guide_pages_widget = QStackedWidget()
        back = QToolButton()
        back.setText(t("◀  Step by step"))
        back.setAutoRaise(True)
        back.clicked.connect(self._show_bench)
        layout.insertWidget(0, back, 0, Qt.AlignmentFlag.AlignLeft)
        self._bench_widget.moved.connect(self._on_bench_moved)
        self._bench_widget.ticked.connect(self._on_bench_ticked)
        self._bench_widget.overview_wanted.connect(self._show_guide_overview)
        self._bench_widget.cut_list_wanted.connect(lambda: self._show_guide_sheet("cuts"))
        self._bench_widget.track_cuts_wanted.connect(lambda: self._show_guide_sheet("tracks"))
        self._bench_widget.export_wanted.connect(lambda: self.on_export_guide())
        self._bench_widget.save_wanted.connect(lambda: self.on_save())
        self._bench_widget.firmware_wanted.connect(self.on_export_firmware)
        self._bench_widget.open_on_board_wanted.connect(self._open_bench_step_on_board)
        self._guide_pages_widget.addWidget(self._bench_widget)
        self._guide_pages_widget.addWidget(panel)
        self._guide_pages_widget.setCurrentWidget(self._bench_widget)

        # The guide's corner: the next step to do, its ticks cleared, the guide exported.
        guide = FloatingBar(panel, Qt.Corner.BottomRightCorner, vertical=False, name="guideTools")
        next_button = guide.add_action(self.act_next_step)
        next_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        guide.add_action(self.act_clear_progress)
        guide.add_separator()
        guide.add_action(self.act_guide, icons.icon("export"))
        self._guide_tools_widget = guide

        # The card is a plain widget round the pages, as every other dock's is: the stack
        # is a QFrame, and a QFrame carded takes the card's hairline as a frame of its own
        # when the theme is switched live, which moved the whole bench a pixel.
        holder = QWidget()
        holding = QVBoxLayout(holder)
        holding.setContentsMargins(0, 0, 0, 0)
        holding.addWidget(self._guide_pages_widget)
        stand_in = self.dock_guide.widget()
        self.dock_guide.setWidget(holder)
        theme.card(self.dock_guide)
        if stand_in is not None:
            stand_in.deleteLater()

    def _on_guide_visibility_changed(self, visible: bool) -> None:
        # Which of the views' tab group is in front, as the board, the sheet and the 3D view
        # record it. Standing apart, the guide was in front whenever it was open; as a tab
        # it is in front only when Qt says so, and without this the Next button went on
        # offering to open the guide that was already showing.
        if visible:
            self._guide_opened = True
            self._note_in_front(self.dock_guide)
            # On screen is the last moment for the panel to be made (``_build_guide_dock``).
            self._guide_panel()
        else:
            self._in_front.discard(self.dock_guide)
        if visible and self._guide_stale:
            self._refresh_guide_panel()
        self._assembly.follow(visible)
        # The Next button's last step depends on whether the guide is in front.
        self._refresh_workflow()

    def _refresh_guide_panel(self) -> None:
        """Fill the panel from the guide, or mark it stale and do nothing.

        Deliberately keeps NO selection across a rebuild. Adding a part renumbers every
        step after it, so the step at the index you were on is a different step -- and a
        panel that silently moved your place would be worse than one that lost it.
        """
        # In front, never isVisible(): a widget is "visible" only once every ancestor is
        # too, so during construction -- and in any headless run -- a dock that has been
        # shown is not yet visible, and the panel would refuse to fill itself while sitting
        # open in front of the user. The same trap as BoardView._place_overlays. And not
        # merely open: as a tab behind the board it is open and nobody can see it, and
        # filling it there ran DRC and LVS on every edit for nothing.
        if not hasattr(self, "dock_guide") or not self._is_in_front(self.dock_guide):
            self._guide_stale = True
            return
        self.flush_pending_checks()
        self._guide_stale = False
        guide = self.current_guide()
        steps = self._assembly_cached
        done = self._done_steps()

        # Nothing placed: the guide says it will write itself, and -- while a drawn circuit
        # is waiting -- offers the step that places it, as the header's next button does.
        empty = self._guide_empty.state
        if empty.button is not None:
            empty.button.setVisible(bool(self.bus.document.parts))
        self._guide_empty.refresh()
        if not self.bus.document.components:
            # Nothing placed is nothing to solder: an empty board's closing checks were the
            # only rows, and they read as a guide. The tree stays empty and the empty state
            # says how it fills.
            self.guide_tree.clear()
            self.guide_summary.setText("")
            self.act_clear_progress.setEnabled(False)
            self.bench.set_items([], [], done, 0, 0)
            self._show_guide_overview()
            return
        tree = self.guide_tree
        blocked = tree.blockSignals(True)
        tree.clear()
        index = 0
        for number, phase in enumerate(guide.phases):
            cuts = guide.track_cuts if number == 0 else ()
            # Preparation's jobs are rows as the bench's are, ticked in the one store under
            # the bench's keys: the Overview began at the first resistor while the bench
            # opened on taking the board and finding A1.
            if phase.is_empty and not cuts and not phase.tasks:
                # The order is physical, not editorial (guide.py), and a board simply may
                # not need a phase. An empty heading reads as a step somebody forgot.
                continue
            head = QTreeWidgetItem([f"{phase.number}. {phase.title}"])
            head.setData(0, ROLE_PHASE_TITLE, f"{phase.number}. {phase.title}")
            head.setFlags(head.flags() & ~Qt.ItemFlag.ItemIsSelectable)
            tree.addTopLevelItem(head)
            for task in phase.tasks:
                focus = task_key(task)
                job = QTreeWidgetItem([task.title])
                job.setToolTip(0, task.instruction)
                job.setData(0, ROLE_STEP_FOCUS, focus)
                job.setData(0, ROLE_HOLES, task.holes)
                job.setFlags(job.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                job.setCheckState(0, Qt.CheckState.Checked if focus in done else Qt.CheckState.Unchecked)
                head.addChild(job)
            if cuts:
                cut_rows = self._track_cut_rows(guide, done)
                head.addChild(cut_rows)
                # Opened once it is in the tree: an item told to open before it has a tree
                # to be open in stays shut, which is how the cuts were first shipped --
                # folded away under a heading nobody had a reason to open.
                cut_rows.setExpanded(True)
            for step in phase.steps:
                line = _step_line(step, guide.language)
                leaf = QTreeWidgetItem([line])
                leaf.setToolTip(0, line)
                # The index into the FLAT list, which is what the assembly slider and
                # document_at_step both count in -- see guide.all_steps.
                leaf.setData(0, ROLE_STEP_INDEX, index)
                leaf.setData(0, ROLE_STEP_FOCUS, step_focus(step))
                leaf.setFlags(leaf.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                ticked = step_focus(step) in done
                leaf.setCheckState(0, Qt.CheckState.Checked if ticked else Qt.CheckState.Unchecked)
                head.addChild(leaf)
                index += 1
            for checkpoint in phase.checkpoints:
                head.addChild(_check_row(checkpoint))
            head.setExpanded(True)
        self._show_guide_progress()
        tree.blockSignals(blocked)
        # Every step accounted for, or the panel and the slider are counting different
        # things and one of them is wrong.
        assert index == len(steps), f"{index} steps in phases, {len(steps)} in the flat list"
        items = bench_items(
            guide,
            list(steps),
            self._cable_ends_here(),
            pin_nets=self._bench_pin_nets(),
        )
        # A guide already on the bench is being REBUILT -- an edit made it stale -- and its
        # step is not news: shown on the board, it took the selection off the part just
        # turned over with Shift+M and Properties described the guide's part instead.
        rebuilt = bool(self.bench.items)
        quiet = self.bench.blockSignals(rebuilt)
        self.bench.set_items(
            items, bench_phases(guide, items), done,
            len(guide.cut_list), len(guide.track_cuts),
            has_mcu=bool(detect_mcus(self.bus.system_document, self.lookup)),
        )
        self.bench.blockSignals(quiet)

    def _cable_ends_here(self) -> dict[str, str]:
        """Each cable's connector on the board in front, by cable id: where the bench
        pictures that cable's step."""
        here = self.bus.board_id
        return {
            cable.id: cable.a.connector if cable.a.board == here else cable.b.connector
            for cable in self.bus.system_document.cables
            if here in (cable.a.board, cable.b.board)
        }

    def _track_cut_rows(self, guide: Guide, done: set[str]) -> QTreeWidgetItem:
        """The tracks to cut on stripboard, one tickable row each, first in Preparation.

        The panel had none of them. The export has always had a table of them, "Cut these
        tracks first", but the window listed only the steps and the checks, so the cuts
        were in it only as "I11 ↔ K11 must be open" -- and Next Step to Do walked straight
        past them to the first resistor: a board built from the window was a board with
        every strip still whole. They are rows here, ticked and remembered like steps and
        the first thing Next Step to Do stops at; they are not steps in the slider's count,
        because a cut adds nothing to the board the 3D view could show going in.
        """
        say = phrasebook(guide.language)
        board = guide.board
        title = say("Cut these tracks first")
        group = QTreeWidgetItem([title])
        group.setData(0, ROLE_PHASE_TITLE, title)
        group.setFlags(group.flags() & ~Qt.ItemFlag.ItemIsSelectable)
        # The export's own paragraph, word for word: how a cut is made, and why all of
        # them come before the first part.
        group.setToolTip(
            0,
            say(
                "{count} cut(s), made from the copper side with a spot-face cutter or a 3 mm "
                "drill turned by hand. Each one takes the pad with it, so the hole it is made in "
                "has nothing to solder to afterwards. Do them all before the first part goes in "
                "— once a part is over a hole there is no way back to it.",
                count=len(guide.track_cuts),
            ),
        )
        for cut in guide.track_cuts:
            focus = f"cut:{cut.at.col},{cut.at.row}"
            line = f"{format_hole(cut.at, board)} · {cut.strip}"
            row = QTreeWidgetItem([line])
            row.setToolTip(0, line)
            row.setData(0, ROLE_STEP_FOCUS, focus)
            row.setData(0, ROLE_HOLES, (cut.at, *(cut.separates or ())))
            row.setFlags(row.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            row.setCheckState(0, Qt.CheckState.Checked if focus in done else Qt.CheckState.Unchecked)
            group.addChild(row)
        return group

    # -- progress through the build ---------------------------------------------------

    def _done_steps(self) -> set[str]:
        """The steps ticked off on this board, by what each is about (``step_focus``) --
        an id, so a tick stays on its step when an edit renumbers the build. A board with
        no file keeps its ticks in the window until it is saved, and they go with it."""
        if self.current_path is None:
            return set(self._unsaved_progress)
        done = _stored_strings(app_settings(), progress_key(self.current_path))
        if not done and self._unsaved_progress:
            done = set(self._unsaved_progress)
            self._store_done(done)
            self._unsaved_progress = set()
        return done

    def _store_done(self, done: set[str]) -> None:
        if self.current_path is None:
            self._unsaved_progress = set(done)
            return
        settings = app_settings()
        key = progress_key(self.current_path)
        if done:
            settings.setValue(key, sorted(done))
        else:
            settings.remove(key)

    def _carry_progress(self, old: Path, new: Path) -> None:
        """A board saved under a new name takes its ticks with it, unless the new name
        has some of its own."""
        settings = app_settings()
        ticks = _stored_strings(settings, progress_key(old))
        if ticks and not _stored_strings(settings, progress_key(new)):
            settings.setValue(progress_key(new), sorted(ticks))

    def _guide_leaves(self) -> list[QTreeWidgetItem]:
        """Every row that is ticked off -- the tracks to cut, then the steps -- in build
        order."""
        found = QTreeWidgetItemIterator(self.guide_tree)
        leaves = []
        while found.value() is not None:
            item = found.value()
            if item.data(0, ROLE_STEP_FOCUS) is not None:
                leaves.append(item)
            found += 1
        return leaves

    def _show_guide_progress(self) -> None:
        """How far the build has got, said in the summary and on every phase's heading,
        with the rows already done dimmed -- from the ticks in the tree, so the words can
        never disagree with the marks."""
        tree = self.guide_tree
        blocked = tree.blockSignals(True)
        try:
            leaves = self._guide_leaves()
            done = sum(leaf.checkState(0) == Qt.CheckState.Checked for leaf in leaves)
            # Every phase, and the cuts' own heading inside Preparation.
            heads = [tree.topLevelItem(index) for index in range(tree.topLevelItemCount())]
            heads += [
                child
                for phase in list(heads)
                if phase is not None
                for child in (phase.child(i) for i in range(phase.childCount()))
                if child is not None and child.data(0, ROLE_PHASE_TITLE) is not None
            ]
            for head in heads:
                if head is None:
                    continue
                children = [head.child(i) for i in range(head.childCount())]
                rows = [c for c in children if c is not None and c.data(0, ROLE_STEP_FOCUS) is not None]
                ticked = sum(row.checkState(0) == Qt.CheckState.Checked for row in rows)
                title = str(head.data(0, ROLE_PHASE_TITLE))
                if rows:
                    title += f" ({ticked}/{len(rows)})" if ticked else f" ({len(rows)})"
                head.setText(0, title)
                for row in rows:
                    dim = row.checkState(0) == Qt.CheckState.Checked
                    row.setForeground(0, QColor(theme.colour("secondary" if dim else "text")))
            summary = describe_guide(self.current_guide())
            if done:
                summary += "\n" + t("{done} of {total} steps done").format(
                    done=done, total=len(leaves)
                )
            self.guide_summary.setText(summary)
            self.act_clear_progress.setEnabled(bool(done))
        finally:
            tree.blockSignals(blocked)

    def _on_guide_item_changed(self, item: QTreeWidgetItem, _column: int) -> None:
        """A step ticked or unticked: remembered for this board at once, and counted."""
        focus = item.data(0, ROLE_STEP_FOCUS)
        if focus is None:
            return
        done = self._done_steps()
        if item.checkState(0) == Qt.CheckState.Checked:
            done.add(str(focus))
        else:
            done.discard(str(focus))
        self._store_done(done)
        self._show_guide_progress()
        self.bench.set_done(done)

    def _show_bench(self) -> None:
        self.guide_pages.setCurrentWidget(self.bench)

    def _show_guide_overview(self) -> None:
        self.guide_pages.setCurrentWidget(self.guide_overview)

    def _on_bench_ticked(self, key: str, on: bool) -> None:
        """A step, a cut or a check ticked on the bench: the same store the list keeps,
        and the list's own tick put right, so the two cannot disagree."""
        done = self._done_steps()
        if on:
            done.add(key)
        else:
            done.discard(key)
        self._store_done(done)
        tree = self.guide_tree
        blocked = tree.blockSignals(True)
        for leaf in self._guide_leaves():
            if leaf.data(0, ROLE_STEP_FOCUS) == key:
                leaf.setCheckState(0, Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
        tree.blockSignals(blocked)
        self._show_guide_progress()

    def _on_bench_moved(self, index: int) -> None:
        """The step on the bench, on the board and in 3D, as picking it in the list does."""
        if not 0 <= index < len(self.bench.items):
            return
        item = self.bench.items[index]
        if item.built:
            # A cable, fitted to the finished board: its connector here, and 3D at the end.
            if item.component_id is not None:
                self.scene.select_components([item.component_id])
                self.view.reveal_holes(list(item.holes), self.bus.document.board, self.side)
            if self.assembly_slider is not None and self.assembly_slider.isEnabled():
                self.assembly_slider.setValue(self.assembly_slider.maximum())
            return
        self._show_build_step(item.step_index, item.holes, item.key)

    def _bench_pin_nets(self) -> dict[HoleCoord, tuple[str, str]]:
        """Map each component pin hole to ``(net_name, other_connected_pins)``."""
        doc = self.bus.document
        hole_owners: dict[HoleCoord, list[str]] = {}
        for comp in doc.components:
            fp = self.lookup(comp.footprint_id)
            if fp is None:
                continue
            for pin, hole in all_pin_holes(comp, fp):
                hole_owners.setdefault(hole, []).append(f"{comp.ref}.{pin.number}")
        hole_net: dict[HoleCoord, tuple[str, set[str]]] = {}
        for net in doc.nets:
            members: list[str] = []
            net_holes: list[HoleCoord] = []
            for pref in net.nodes:
                members.append(f"{pref.component_ref}.{pref.pin}")
            for comp in doc.components:
                fp = self.lookup(comp.footprint_id)
                if fp is None:
                    continue
                pin_set = {p.pin for p in net.nodes if p.component_ref == comp.ref}
                if not pin_set:
                    continue
                for pin, hole in all_pin_holes(comp, fp):
                    if str(pin.number) in pin_set:
                        net_holes.append(hole)
            member_set = set(members)
            for hole in net_holes:
                hole_net[hole] = (net.name, member_set)
        result: dict[HoleCoord, tuple[str, str]] = {}
        for hole, (net_name, member_set) in hole_net.items():
            result[hole] = (net_name, ", ".join(sorted(member_set)))
        for hole, owners in hole_owners.items():
            if hole not in result:
                result[hole] = ("", ", ".join(sorted(owners)))
        return result

    def _bench_part_icon(self, item: BenchItem) -> QIcon | None:
        if item.component_id is None:
            return None
        comp = next((c for c in self.bus.document.components if c.id == item.component_id), None)
        if comp is None:
            return None
        fp = self.lookup(comp.footprint_id)
        if fp is None:
            return None
        return icons.part_icon(fp, item.value or comp.value)

    def _bench_picture(self, item: BenchItem, size: QSize, mini: QSize) -> tuple[QPixmap, QPixmap]:
        """The board AS IT STANDS at this step (``document_at_step``) -- a cut on the bare
        board -- zoomed onto the step's holes, cleanly focused without Qt's dashed blue
        selection box, seen from the side the step is done on; and the whole board beside it."""
        document = self.bus.document
        guide = self.current_guide()
        if item.built:
            at = document
        else:
            at = document_at_step(document, guide, -1 if item.step_index is None else item.step_index)
        side: BoardSide = "bottom" if item.solder_side else "top"
        # The picture names the step's holes itself, at its edges and on its pins.
        scene = BoardScene(at, self.lookup, side=side, show_ratsnest=False, show_rulers=False,
                           show_pin_names=False)
        names: dict[HoleCoord, str] = {}
        if item.component_id is not None:
            scene.set_bench_focus(component_id=item.component_id)
            names = pin_names(at, self.lookup, item.component_id)
        elif item.conductor_id is not None:
            scene.set_bench_focus(conductor_id=item.conductor_id)
        return step_pictures(scene, at.board, item, side, size, mini, self.devicePixelRatioF(), names)

    def _mount_bench_3d(self, item: BenchItem, solder_side: bool) -> QWidget | None:
        """Lazily mount one interactive, rotatable 3D widget inside the Build Guide stage.

        Returns ``None`` in offscreen/headless environments so BenchView cleanly falls
        back to the zoomed static 3D render without creating unstable GL contexts."""
        if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
            return None
        try:
            from vtkmodules.qt.QVTKRenderWindowInteractor import QVTKRenderWindowInteractor

            from . import view3d

            if not view3d.offscreen_gl_available():
                return None
            document = self.bus.document
            guide = self.current_guide()
            at = (
                document
                if item.built
                else document_at_step(
                    document, guide, -1 if item.step_index is None else item.step_index
                )
            )
            highlight = item.key if item.kind in ("part", "conductor") else None
            widget: Any = getattr(self, "_bench_vtk_widget", None)
            if widget is None:
                from PySide6.QtCore import qVersion

                widget = QVTKRenderWindowInteractor()  # type: ignore[no-untyped-call]
                if not vtk_paints_on_screen(sys.platform, qVersion()):
                    widget.setAttribute(Qt.WidgetAttribute.WA_PaintOnScreen, False)
                style = view3d.trackball_style()
                widget.GetRenderWindow().GetInteractor().SetInteractorStyle(style)
                widget.Initialize()
                widget.Start()
                self._bench_vtk_widget = widget
            rw = widget.GetRenderWindow()
            prev_ren = getattr(self, "_bench_vtk_renderer", None)
            if prev_ren is not None:
                rw.RemoveRenderer(prev_ren)
            owners: dict[Any, Any] = {}
            ren, _stats = view3d.build_renderer(
                at,
                self.lookup,
                flipped=solder_side,
                highlight=highlight,
                owners=owners,
                background=self._3d_background_hex(),
            )
            if item.conductor_id is not None:
                tinted: dict[Any, Any] = {}
                dimmed: dict[Any, Any] = {}
                view3d.show_selection(
                    owners,
                    {item.conductor_id},
                    tinted,
                    dim_other_conductors=True,
                    dimmed=dimmed,
                )
                for actor in view3d.build_conductor_trace_marks(at, {item.conductor_id}):
                    ren.AddActor(actor)
            rw.AddRenderer(ren)
            self._bench_vtk_renderer = ren

            def _reset() -> None:
                view3d.focus_camera_on_holes(ren, at, item.holes, flipped=solder_side)
                rw.Render()

            widget.reset_step_camera = _reset
            _reset()
            return widget  # type: ignore[no-any-return]
        except Exception:
            return None

    def _bench_picture_3d(self, item: BenchItem, size: QSize, solder_side: bool) -> QPixmap | None:
        """Render the current build step zoomed in 3D when offscreen OpenGL is available."""
        import tempfile

        from . import view3d

        if not view3d.offscreen_gl_available():
            return None
        document = self.bus.document
        guide = self.current_guide()
        at = (
            document
            if item.built
            else document_at_step(document, guide, -1 if item.step_index is None else item.step_index)
        )
        highlight = item.key if item.kind in ("part", "conductor") else None
        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as fh:
                tmp_path = Path(fh.name)
            view3d.render_offscreen(
                at,
                self.lookup,
                str(tmp_path),
                width=max(320, size.width()),
                height=max(220, size.height()),
                flipped=solder_side,
                highlight=highlight,
                focus_holes=item.holes or None,
                trace_conductor=item.conductor_id,
            )
            pm = QPixmap(str(tmp_path))
            return pm if not pm.isNull() else None
        except Exception:
            return None
        finally:
            if tmp_path is not None:
                tmp_path.unlink(missing_ok=True)

    def _open_bench_step_on_board(self, index: int) -> None:
        """Switch to the 2D Board tab focused on the current Build Guide step."""
        if not 0 <= index < len(self.bench.items):
            return
        item = self.bench.items[index]
        self._raise_view(self.dock_board)
        if item.component_id is not None:
            self.scene.select_components([item.component_id])
        elif item.conductor_id is not None:
            self.scene.select_conductors([item.conductor_id])
        if item.holes:
            target_side: BoardSide = "bottom" if item.solder_side else "top"
            if target_side != self.side:
                self._flip_board()
            self.view.reveal_holes(list(item.holes), self.bus.document.board, self.side)

    def _show_guide_sheet(self, kind: str) -> None:
        """The wire cut list, or the tracks to cut, over the bench: what is wanted in a
        hurry, without leaving the step."""
        guide = self.current_guide()
        board = guide.board
        sheet = QDialog(self)
        sheet.setWindowFlags(Qt.WindowType.Popup)
        layout = QVBoxLayout(sheet)
        table = QTreeWidget()
        table.setRootIsDecorated(False)
        if kind == "cuts":
            sheet.setWindowTitle(t("Cut list"))
            table.setHeaderLabels([t("Net"), t("Holes"), t("Cut"), "AWG", t("Colour")])
            for cut in guide.cut_list:
                table.addTopLevelItem(QTreeWidgetItem([
                    cut.net_name,
                    f"{format_hole(cut.from_hole, board)} → {format_hole(cut.to_hole, board)}",
                    f"{cut.cut_mm:.0f} mm", str(cut.awg), cut.colour,
                ]))
        else:
            sheet.setWindowTitle(t("Track cuts"))
            table.setHeaderLabels([t("Holes"), t("Strip")])
            for track in guide.track_cuts:
                table.addTopLevelItem(QTreeWidgetItem([format_hole(track.at, board), track.strip]))
        for column in range(table.columnCount()):
            table.resizeColumnToContents(column)
        layout.addWidget(QLabel(theme.heading(sheet.windowTitle())))
        layout.addWidget(table)
        sheet.resize(520, 420)
        panel = self.guide_pages
        sheet.move(panel.mapToGlobal(QPoint(panel.width() - 540, 60)))
        self._guide_sheet = sheet
        sheet.show()
    def on_next_step_to_do(self) -> None:
        """The first step without a tick, picked: shown on the board, and in 3D when the
        3D view is open -- where somebody coming back to the bench left off."""
        if self._guide_stale:
            self._refresh_guide_panel()
        for leaf in self._guide_leaves():
            if leaf.checkState(0) != Qt.CheckState.Checked:
                self.guide_tree.clearSelection()
                leaf.setSelected(True)
                self.guide_tree.setCurrentItem(leaf)
                self.guide_tree.scrollToItem(leaf)
                return
        if not self._guide_leaves():
            # Nothing on the board yet: a guide with no steps has none done either.
            self.statusBar().showMessage(
                t("The guide has no steps yet: it is written from the parts on the board."),
                6000,
            )
            return
        self.statusBar().showMessage(t("Every step is done."), 6000)

    def on_clear_progress(self) -> None:
        done = len(self._done_steps())
        if not done:
            return
        if not self._confirm(
            t("Clear Progress"),
            t("Untick all {count} steps done on this board?").format(count=done),
            t("Clear"),
        ):
            return
        self._store_done(set())
        self._refresh_guide_panel()

    def _on_guide_step_selected(self) -> None:
        """Show the step on the board: its parts selected, its holes brought into view.

        This is the whole reason the guide is worth having in the window rather than in a
        browser. "Fit R7, C7 to C11" is an instruction; the same step with those two pads
        lit up on the board in front of you is an answer.
        """
        items = self.guide_tree.selectedItems()
        if not items:
            return
        holes = items[0].data(0, ROLE_HOLES)
        self._show_build_step(
            items[0].data(0, ROLE_STEP_INDEX), tuple(holes or ()), items[0].data(0, ROLE_STEP_FOCUS)
        )

    def _show_build_step(self, index: object, holes: tuple[HoleCoord, ...], focus: object) -> None:
        """One step of the build on the board and in 3D -- from the list or the bench."""
        if index is None or not isinstance(index, int):
            # A track to cut, or a check: the holes it is about -- the cut and the two it
            # separates, or where the probes go. A cut comes before any part, so the 3D
            # view shows the bare board for it.
            if holes:
                self.scene.clearSelection()
                self.view.reveal_holes(list(holes), self.bus.document.board, self.side)
            cut = isinstance(focus, str) and focus.startswith("cut:")
            if cut and self.assembly_slider is not None and self.assembly_slider.isEnabled():
                self.assembly_slider.setValue(0)
            return
        steps = self._assembly_cached
        if not 0 <= index < len(steps):
            return
        step = steps[index]
        board, side = self.bus.document.board, self.side
        if isinstance(step, PartStep):
            self.scene.select_components([step.component_id])
            self.view.reveal_holes([hole for _pin, hole in step.pin_holes], board, side)
        else:
            net = next((n for n in self.bus.document.nets if n.name == step.net_name), None)
            self.scene.set_highlighted_nets([net.id] if net is not None else [])
            self.view.reveal_holes(step.path, board, side)
        # The 3D view follows if it is open, so the two panels are one place in the build
        # rather than two. Only when it exists: the slider is built with the 3D widget.
        if self.assembly_slider is not None and self.assembly_slider.isEnabled():
            self.assembly_slider.setValue(index + 1)

    def _build_drc_dock(self) -> None:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        # The same escape hatch the parts and nets panels have. A board mid-layout can
        # carry a hundred proximity warnings, and "show me the errors" or "show me R5'"
        # is how anybody reads a list that long.
        self.drc_filter = QLineEdit()
        self.drc_filter.setPlaceholderText(t("Filter problems…  (error, short, C7)"))
        self.drc_filter.setClearButtonEnabled(True)
        self.drc_filter.textChanged.connect(self._on_drc_filter_changed)
        layout.addWidget(self.drc_filter)

        self.drc_tree = QTreeWidget()
        self.drc_tree.setHeaderLabels([t("Problem"), t("Details")])
        _ColumnShare(self.drc_tree, 140, 260)
        self.drc_tree.itemClicked.connect(self._on_drc_item_clicked)
        # The finding picked, or the row under the pointer, brings a bench check's rings up
        # over the parts (``BoardScene.set_focused_holes``); off the rows, back to the pick.
        self.drc_tree.setMouseTracking(True)
        self.drc_tree.currentItemChanged.connect(lambda now, _then: self._focus_drc_item(now))
        self.drc_tree.itemEntered.connect(lambda item, _column: self._focus_drc_item(item))
        self.drc_tree.viewportEntered.connect(
            lambda: self._focus_drc_item(self.drc_tree.currentItem())
        )
        _LeaveWatcher(
            self.drc_tree.viewport(), lambda: self._focus_drc_item(self.drc_tree.currentItem())
        )
        self.drc_tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.drc_tree.customContextMenuRequested.connect(self._on_drc_context_menu)
        # The row picked or pointed at, all of it, and what to do: a finding is a sentence
        # the column cut off with "--" halfway, and nothing said what to do about it.
        # Beside the list rather than under it: the drawer is wide and short, and under it
        # the list was one row tall in a 768 px window.
        self.drc_detail = QLabel()
        self.drc_detail.setObjectName("problemDetail")
        self.drc_detail.setWordWrap(True)
        self.drc_detail.setTextFormat(Qt.TextFormat.RichText)
        self.drc_detail.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.drc_detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.drc_detail.setContentsMargins(theme.SPACE["sm"], 0, 0, 0)
        detail = QScrollArea()
        detail.setWidgetResizable(True)
        detail.setFrameShape(QFrame.Shape.NoFrame)
        detail.setWidget(self.drc_detail)
        detail.setMinimumWidth(220)
        self.drc_fix_bar = QWidget()
        self.drc_fix_bar.setObjectName("drcFixBar")
        self.drc_fix_layout = QHBoxLayout(self.drc_fix_bar)
        self.drc_fix_layout.setContentsMargins(theme.SPACE["sm"], 2, 0, 2)
        self.drc_fix_layout.setSpacing(6)
        self.drc_fix_bar.hide()
        detail_col = QWidget()
        detail_col_layout = QVBoxLayout(detail_col)
        detail_col_layout.setContentsMargins(0, 0, 0, 0)
        detail_col_layout.setSpacing(2)
        detail_col_layout.addWidget(detail, 1)
        detail_col_layout.addWidget(self.drc_fix_bar)
        row = QHBoxLayout()
        row.setSpacing(theme.SPACE["sm"])
        row.addWidget(self.drc_tree, 3)
        row.addWidget(detail_col, 2)
        _BesideOrBelow(panel, row, detail_col, detail)
        layout.addLayout(row)
        self._say_finding(None)

        dock = QDockWidget(t("Problems"), self)
        dock.setObjectName("dockDrc")
        dock.setWidget(panel)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, dock)
        # THE PROBLEMS DRAWER (``ui/problems.py``): folded to its bar until there is
        # something to read. A clean board is four rows, and this panel was opening a
        # quarter of the window tall to show them, taken off the board. Its bar is its
        # title bar, so it is the dock's one handle; and it is neither closed nor floated
        # nor moved -- a drawer that can be put away is a count nobody sees.
        #: The drawer's slide open or folded, while one runs (``_slide_the_drawer``).
        self._drawer_motion: QVariantAnimation | None = None
        self.problems_bar = ProblemsBar(dock)
        self.problems_bar.toggled.connect(self._open_problems_by_hand)
        self.problems_bar.wire_requested.connect(self._wire_from_the_drawer)
        dock.setTitleBarWidget(self.problems_bar)
        dock.setFeatures(QDockWidget.DockWidgetFeature.NoDockWidgetFeatures)
        self.dock_drc = dock
        self.drc_panel = panel
        self.set_problems_open(False)

    def set_problems_open(self, on: bool) -> None:
        """Open the drawer to its list, or fold it to its bar.

        Folded, it is capped to the bar's height, which is what gives the views above
        every other pixel of the column; opened, the cap comes off and it is given the
        height the findings opened at before it was a drawer, once the list is laid out.
        """
        self.problems_bar.set_expanded(on)
        self._stop_the_drawer()
        # Squeezed to nothing rather than HIDDEN. A dock whose contents are hidden reports a
        # maximum width of its title bar's, and the column it shares with the views took
        # that as its own: the board stood 544 px wide in a 1600 px window, beside an empty
        # gap where the rest of the column should have been.
        self.drc_panel.setMinimumHeight(0)
        dock = self.dock_drc
        if on:
            self.drc_panel.setMaximumHeight(self.UNCAPPED)
            dock.setMaximumHeight(self.UNCAPPED)
            QTimer.singleShot(0, self, self._give_the_drawer_its_height)
        elif motion.enabled() and dock.isVisible() and dock.height() > PROBLEMS_BAR_HEIGHT:
            # Folded by sliding down to its bar, the list in view the whole way; the caps
            # go on as it lands (``_cap_the_drawer``).
            self._slide_the_drawer(dock.height(), PROBLEMS_BAR_HEIGHT, self._cap_the_drawer)
        else:
            self._cap_the_drawer()
        if hasattr(self, "act_drc_panel") and self.act_drc_panel.isChecked() != on:
            self.act_drc_panel.setChecked(on)
        # Check's Next reads whether the drawer is open: Show Problems, then Next Problem.
        self._refresh_workflow()

    def _build_properties_dock(self) -> None:
        """The Properties panel (``ui/properties.py``): always open, down the right.

        Not closable, and with no title bar of its own -- the panel carries its caption --
        because a panel that shows "the board" when nothing is selected has nothing to be
        closed for. What it shows is the inspector's, put in by ``set_content``; the window
        tells it what is selected (``_refresh_properties``) and what the document is now.
        """
        self.properties = PropertiesPanel()
        dock = QDockWidget(t("Properties"), self)
        dock.setObjectName("dockProperties")
        dock.setWidget(self.properties)
        dock.setTitleBarWidget(QWidget(dock))
        dock.setFeatures(QDockWidget.DockWidgetFeature.NoDockWidgetFeatures)
        dock.setMinimumWidth(self.SIDE_PANEL_MIN_WIDTH)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)
        self.dock_properties = dock
        #: The library part armed for placing, if one is: Properties shows it.
        self._armed_footprint_id = None
        #: Which view the selection was last made in: the one Properties describes.
        self._selection_from = "board"

    def _build_inspector(self) -> None:
        """The Properties panel's content (``ui/inspector.py``): one editor per kind of
        selection, every field one command. It is handed a dispatch that goes through
        whichever bus the window has NOW -- opening a file replaces the bus -- and the two
        things that are still dialogs."""
        self.inspector = Inspector(
            lambda name, payload: self.bus.dispatch(name, payload),
            self.lookup,
            InspectorHooks(
                change_part=lambda component_id: self.on_change_part(component_id),
                design_board=lambda: self.on_design_board(),
                change_design_part=lambda part_id: self.on_schematic_part_properties(part_id),
                # The board's holes and connectors: closed to one line unless somebody
                # opened them, remembered as the window's other view state is.
                features_open=lambda: _stored_bool(app_settings(), FEATURES_OPEN_KEY, False),
                features_opened=lambda on: app_settings().setValue(FEATURES_OPEN_KEY, on),
                system=lambda: (self.bus.system_document, self.bus.board_id),
                open_board=lambda board_id: self._on_board_picked(board_id),
                add_board=lambda: self.on_add_board(),
                add_cable=lambda: self.on_add_cable(),
                next_step=lambda: self.on_workflow_next(self.workflow_bar.next_key),
                net_wiring=lambda what, net_id: self._on_net_wiring(what, net_id),
                can_redo_without=lambda conductor_id: self._can_redo_without(conductor_id),
                joins_other_face=lambda conductor_id: self._joins_other_face(conductor_id),
                lies_across=lambda conductor_id: self._lies_across(conductor_id),
                face_said=lambda net_id: self._face_said(net_id),
                wiring_styles=lambda: self.wiring_styles(),
                current_style=lambda: self._routing_style,
                select_wiring=lambda key: self._select_wiring(key),
                pinout_card=lambda footprint, value: pinout_card_of(
                    footprint, value, self.lookup
                ),
                show_pinout=lambda card: self.show_pinout(card),
                try_every_style=lambda: self.on_try_every_style(),
                shows_steps=True,
                quick_autoplace=lambda: self.on_quick_autoplace(),
                quick_autowire=lambda: self.on_quick_autowire(),
                open_settings=lambda: self.on_settings(),
                open_bom_summary=lambda: self.on_bom_summary(),
                set_routing_style=lambda style: self.on_routing_style(style),
                set_crossing_policy=lambda policy: self.on_crossing_policy(policy),
                set_wire_path=lambda shape: self._set_wire_path_str(shape),
                set_both_faces=lambda on: self.act_both_faces.setChecked(on),
            ),
            InspectorActions(
                route_selected=self.act_route_selected,
                delete=self.act_delete,
                rotate=self.act_rotate_cw,
                mirror=self.act_mirror,
                add_pins=self.act_add_pins,
                delete_net=self.act_delete_net,
                place_design=self.act_sch_place,
                remove_design=self.act_sch_delete,
                align_menu=self.menu_board_align,
            ),
        )
        # The value the parts placed next are given: typed in Properties while a library
        # part is armed, where every other value is typed (``_PlacingEditor``).
        self.placing_value = self.inspector.placing_editor.value
        self.placing_value.textChanged.connect(self._on_placement_value_changed)
        self.properties.refresh(self.bus.document)
        self._properties_filled = False
        if not self._defer_properties:
            self._fill_properties()

    def _fill_properties(self) -> None:
        """Put the Inspector in Properties: the board's editor built and loaded, the
        panel's selection shown in it.

        AFTER THE WINDOW IS ON SCREEN at a real start (``defer_properties``, by a zero
        timer at the end of ``__init__``), because it was 50 to 80 ms of the first frame
        on its own -- and a second earlier if anything asks first: ``_refresh_properties``
        fills it before it says a selection, so nothing ever describes a selection to the
        placeholder."""
        if self._properties_filled:
            return
        self._properties_filled = True
        self.properties.set_content(self.inspector)

    def _current_selection(self) -> Selection:
        """What is selected, said once for the Properties panel: a part armed for placing
        first; then the selection of the view it was last MADE in, the board or the sheet;
        then whichever of the two has one; and the board itself when neither does.

        BY WHERE IT WAS LAST MADE, not by a fixed order. The board came first, and the
        sheet's selection was one remembered reference: so with C1 picked on the sheet and
        something left selected on the board behind it, Properties described the board's;
        and several symbols picked on the sheet were not a selection at all.
        """
        if self._armed_footprint_id:
            return Selection("placing", (self._armed_footprint_id,), "library")
        if self._system_in_front() and self._selection_from == "board":
            return self._system_selection()
        board = self._board_selection()
        sheet = self._selection_on_the_sheet()
        if self._selection_from == "sheet" and sheet is not None:
            return sheet
        if self._selection_from == "nets":
            nets = self._selected_net_ids()
            if len(nets) == 1:
                return Selection("net", nets, "nets")
        return board or sheet or NOTHING

    def _system_selection(self) -> Selection:
        """What is picked on System: a board, a cable, or the system itself -- a pick of
        something the document no longer has (removed, or undone away) is the system."""
        picked = self.system_view.selected
        document = self.bus.system_document
        if picked is not None:
            kind, item_id = picked
            if kind == "board" and item_id in board_ids(document):
                return Selection("system-board", (item_id,))
            if kind == "cable" and any(c.id == item_id for c in document.cables):
                return Selection("cable", (item_id,))
            self.system_view.set_selected(None)
        return Selection("system")

    def _pick_on_system(self, kind: str | None, item_id: str | None) -> None:
        """A click on System: that board or cable in Properties, or the system itself."""
        self.system_view.set_selected(kind, item_id)
        self._selection_from = "board"
        self._refresh_properties()
        self._show_selection_in_3d()

    def _board_selection(self) -> Selection | None:
        """What is selected on the board, or None."""
        components = tuple(self.scene.selected_component_ids())
        conductors = tuple(self.scene.selected_conductor_ids())
        notes = tuple(self.scene.selected_board_note_ids())
        mounts = tuple(self.scene.selected_mount_ids())
        connectors = tuple(self.scene.selected_connector_ids())
        # A hole or a connector alone is its own editor; with anything else it is part of
        # a mixed selection, as a label is.
        if not (components or conductors or notes):
            if len(mounts) == 1 and not connectors:
                return Selection("mounting-hole", mounts)
            if len(connectors) == 1 and not mounts:
                return Selection("edge-connector", connectors)
            if mounts or connectors:
                return Selection("mixed", (*mounts, *connectors))
        notes = (*notes, *mounts, *connectors) if (components or conductors) else notes
        if components and not conductors and not notes:
            return Selection("part" if len(components) == 1 else "parts", components)
        if conductors and not components and not notes:
            return Selection("conductor" if len(conductors) == 1 else "conductors", conductors)
        if notes and not components and not conductors:
            return Selection("board-note", notes)
        if components or conductors or notes:
            return Selection("mixed", (*components, *conductors, *notes))
        return None

    def _selection_on_the_sheet(self) -> Selection | None:
        """What is selected on the sheet, as the parts it names, or None: parts on the board
        by their component ids, parts still only in the design by their part ids."""
        refs = set(self.schematic_view.selected_refs)
        document = self.bus.system_document
        if not refs:
            # A note picked on the sheet: its index is its place in ``sheet_notes``, which
            # is the order the sheet draws them in.
            notes = list(self.schematic_view.selected_notes)
            if len(notes) == 1 and 0 <= notes[0] < len(document.sheet_notes):
                return Selection("sheet-note", (document.sheet_notes[notes[0]].id,), "sheet")
            return None
        # The shown board's: a selection is of the board in front, and a part on another
        # board is reached by going to that board.
        shown = board_document(document, self._shown_board).components
        placed = tuple(c.id for c in shown if c.ref in refs)
        design = tuple(p.id for p in document.parts if p.ref in refs)
        if placed and not design:
            return Selection("part" if len(placed) == 1 else "parts", placed, "sheet")
        if design and not placed:
            kind: SelectionKind = "design-part" if len(design) == 1 else "design-parts"
            return Selection(kind, design, "sheet")
        if placed or design:
            return Selection("mixed", (*placed, *design), "sheet")
        return None

    def _refresh_properties(self) -> None:
        # NOT WHILE A COMMAND IS BEING DRAWN. The board empties its selection while it
        # rebuilds and puts it back after, and the selection signals that fire in between
        # would show the board's editor for an instant -- taking the keyboard out of the
        # field somebody had just pressed Tab in. ``on_bus_changed`` says the selection
        # once, when the views agree again.
        if getattr(self, "_bus_changing", False):
            return
        panel = getattr(self, "properties", None)
        if panel is not None and hasattr(self, "scene"):
            if not self._properties_filled and not self._constructing:
                self._fill_properties()
            panel.set_selection(self._current_selection())

    def _on_drc_filter_changed(self, _text: str) -> None:
        if self._last_lvs is not None:
            self._refresh_drc_panel(self._last_violations, self._last_lvs)

    # -- right-click ---------------------------------------------------------
    #
    # There was no context menu anywhere in this application. Everything a part can be
    # told to do lived in the menu bar at the top of a window a metre wide, while the part
    # itself was under the pointer in the middle of the board -- so rotating three parts
    # meant three round trips to the Edit menu, and the keyboard shortcuts that avoid that
    # are only discoverable from a card behind F1.
    #
    # Every one of these menus is built from the SAME QAction objects the menu bar holds,
    # never a parallel list. An action greyed out up there is greyed out here, and one
    # that gains a shortcut gains it in both places, because there is only one of it.

    def _on_board_context_menu(self, pos: QPoint) -> None:
        _freed_when_closed(self.board_menu(pos)).exec(self.view.viewport().mapToGlobal(pos))

    def board_menu(self, pos: QPoint) -> QMenu:
        """The menu for a right-click on the board, built around what is under it.

        Built and returned rather than shown, so a test can read what a right-click at a
        position would offer without a modal event loop -- ``exec`` on a menu in a
        headless run waits for a click that will never come.
        """
        where = self.view.mapToScene(pos)
        label = self.scene.board_note_at(where)
        if label is not None:
            # A label is over whatever it is about, so it is what a right-click on it means.
            if not label.isSelected():
                self.scene.clearSelection()
                label.setSelected(True)
            menu = QMenu(self)
            edit_label = menu.addAction(t("Edit Label…"))
            edit_label.triggered.connect(lambda: self.on_edit_board_label(label.note.id))
            menu.addAction(self.act_delete)
            return menu
        item = self.scene.component_at(where)
        if item is not None and item.comp.id not in self.scene.selected_component_ids():
            # Right-clicking a part nobody selected selects it first, as it does in every
            # editor -- otherwise the menu offers to rotate something else entirely.
            self.scene.select_components([item.comp.id])
        elif item is None:
            # A conductor under the pointer gets the same courtesy: the menu used to offer
            # the bare-board list over a trace, with no way to delete the trace from it.
            # Copper drawn over a part lands here too, because that is what a left click
            # on it selects (BoardScene.component_at).
            conductor = self.scene.conductor_at(where)
            if conductor is not None and not conductor.isSelected():
                self.scene.clearSelection()
                conductor.setSelected(True)

        menu = QMenu(self)
        menu.setToolTipsVisible(True)
        if self.scene.selected_component_ids():
            chosen = [
                c.ref for c in self.bus.document.components
                if c.id in self.scene.selected_component_ids()
            ]
            if len(chosen) == 1:
                self._add_power_entries(menu, chosen[0])
            menu.addAction(self.act_properties)
            menu.addAction(self.act_change_part)
            menu.addSeparator()
            menu.addAction(self.act_rotate_cw)
            menu.addAction(self.act_rotate_ccw)
            menu.addAction(self.act_mirror)
            menu.addAction(self.act_side)
            menu.addAction(self.act_lock)
            if len(self.scene.selected_component_ids()) >= 2:
                menu.addMenu(self.menu_board_align)
            menu.addSeparator()
            menu.addAction(self.act_copy)
            menu.addAction(self.act_duplicate)
            menu.addAction(self.act_delete)
            menu.addSeparator()
            menu.addAction(self.act_route_selected)
            menu.addAction(self.act_reroute_selected)
            selected = self.scene.selected_component_ids()
            only = next(
                (c for c in self.bus.document.components if [c.id] == list(selected)), None
            )
            only_footprint = get_footprint(only.footprint_id) if only is not None else None
            if only is not None:
                # One part, and another board to put it on: Move to Board ▸ each of them.
                self._add_move_to_board(menu, only.id)
            if (
                only is not None
                and only_footprint is not None
                and only_footprint.body.archetype != "flying-leads"
            ):
                menu.addSeparator()
                mount = menu.addAction(t("&Mount on the Panel"))
                mount.setToolTip(
                    t(
                        "Off the board and wired to it instead — a pot on the panel, a jack in "
                        "the enclosure. Its pins become the pads its wires land in."
                    )
                )
                mount.triggered.connect(
                    lambda _checked=False, r=only.ref: self.mount_off_board(r)
                )
        elif self.scene.selected_conductor_ids():
            menu.addAction(self.act_copy)
            menu.addAction(self.act_duplicate)
            menu.addAction(self.act_delete)
            # The copper's net, which is what a piece of it is usually picked to get at:
            # the rest of it, laid again, or taken up.
            nets = self._selected_conductor_net_ids()
            if len(nets) == 1:
                net_id = nets[0]
                name = self._net_name(net_id)
                menu.addSeparator()
                select_all = menu.addAction(t("Select All of {net}").format(net=name))
                select_all.triggered.connect(
                    lambda _checked=False, n=net_id: self._select_net_copper(n)
                )
                menu.addMenu(self._redo_net_menu(net_id, menu))
                faces = self._net_face_menu(net_id, menu)
                if faces is not None:
                    menu.addMenu(faces)
                picked = self.scene.selected_conductor_ids()
                if len(picked) == 1 and self._can_redo_without(picked[0]):
                    without = menu.addAction(t("Redo Wiring Without This Wire"))
                    without.setToolTip(
                        t(
                            "Wires this net again, keeping clear of the holes this wire "
                            "lies across, so the same wire cannot come back."
                        )
                    )
                    without.triggered.connect(
                        lambda _checked=False, n=net_id, c=picked[0]: self._on_net_wiring(
                            f"without:{c}", n
                        )
                    )
                remove = menu.addAction(t("Remove Wiring of {net}").format(net=name))
                remove.triggered.connect(
                    lambda _checked=False, n=net_id: self._remove_wiring((n,))
                )
        else:
            # Bare board. Paste lands under the pointer, which is the reason this entry is
            # worth having at all: the keyboard version pastes wherever the pointer happens
            # to be, and here the pointer is demonstrably where the user just clicked.
            strip = self.scene.connector_at(where)
            if strip is not None and strip_cells(self.bus.document, strip):
                # A finger strip outside the grid: what it is for, on the strip itself.
                rail = menu.addAction(t("Make This Strip a Rail…"))
                rail.setToolTip(
                    t(
                        "Solder along these fingers, bridged to the holes beside them: one "
                        "net down the side of the board, the way ground and power are run."
                    )
                )
                rail.triggered.connect(lambda _checked=False, c=strip: self.on_make_rail(c))
                menu.addSeparator()
            menu.addAction(self.act_paste)
            add_label = menu.addAction(t("Add Label Here…"))
            add_label.triggered.connect(lambda: self.on_add_board_label(where))
            menu.addSeparator()
            menu.addAction(self.act_connect)
            menu.addAction(self.act_new_net)
            menu.addSeparator()
            menu.addAction(self.act_fit)
            menu.addAction(self.act_flip)
            menu.addSeparator()
            menu.addAction(self.act_design_board)
        return menu

    def _ask_rail(self, connector_id: str) -> tuple[AddConductorsPayload, str] | None:
        """The rail the builder chose on this strip, and how to name it; None on Cancel.
        Its own method so a test can answer it without a modal dialog."""
        dialog = RailDialog(
            self.bus.document,
            self.lookup,
            connector_id,
            face=self.scene.solder_draw_face,
            parent=self,
        )
        if _answer(dialog) != QDialog.DialogCode.Accepted:
            return None
        try:
            payload = dialog.payload()
        except CommandError as error:
            self.statusBar().showMessage(
                t("The rail was not laid: {why}").format(why=rail_refusal(error)), 8000
            )
            return None
        return payload, dialog.span_said()

    def on_make_rail(self, connector_id: str) -> None:
        """Make This Strip a Rail…: the rail and its bridges as one ``conductor.addMany``."""
        asked = self._ask_rail(connector_id)
        if asked is None:
            return
        payload, span = asked
        result = self.bus.dispatch("conductor.addMany", payload)
        if not result.ok:
            self.statusBar().showMessage(
                t("The rail was not laid: {why}").format(why=result.message), 8000
            )
            return
        self.statusBar().showMessage(
            t("The rail {span} is laid. One Ctrl+Z takes it up.").format(span=span), 8000
        )

    def _on_sheet_context_menu(self, pos: QPoint) -> None:
        menu = _freed_when_closed(self.sheet_menu(pos))
        menu.exec(self.schematic_view.viewport().mapToGlobal(pos))

    def sheet_menu(self, pos: QPoint) -> QMenu:
        """The menu for a right-click on the sheet, built around what is under it.

        THREE MENUS, CHOSEN BY WHAT THE POINTER IS OVER, because a sheet has three kinds
        of thing on it and they take different verbs: a symbol is a part, a wire is a net,
        and bare sheet is the sheet. A pin is a fourth, and it is not a fourth menu -- it
        is one entry on top of the symbol's, since a pin is always on a symbol and the
        thing you want there is to take it off its net.

        Built and returned rather than shown, so a test can read what a right-click at a
        position would offer: ``exec`` on a menu in a headless run waits for a click that
        will never come. Same as ``board_menu``, and for the same reason.
        """
        view = self.schematic_view
        where = view.mapToScene(pos)
        menu = QMenu(self)
        menu.setToolTipsVisible(True)

        # THE PIN IS ASKED FOR FIRST, and not merely because it is the smaller target: a
        # pin sits ON the edge of its symbol's box and its wire runs away from it, so a
        # right-click aimed at a pin misses the symbol and lands on the WIRE -- which would
        # offer to delete the net when what was clicked was one pin of it.
        pin = view.pin_at(where)
        symbol = view.symbol_at(where)
        ref = pin[0] if pin is not None else symbol.ref if symbol is not None else None
        if ref is not None:
            # Right-clicking a symbol nobody selected selects it first, as every editor
            # does and as ``board_menu`` does -- otherwise Remove takes whatever was
            # selected three clicks ago, which is somewhere else on the sheet.
            if self._schematic_ref != ref:
                self._on_schematic_part_clicked(ref)
            self._add_pin_entries(menu, pin)
            self._add_symbol_entries(menu, ref)
            return menu

        net = view.net_at(where)
        if net is not None:
            self._on_schematic_net_clicked(net[0])
            self._add_drawn_wire_entries(menu, Point2(x=where.x(), y=where.y()))
            self._add_net_entries(menu, net[0])
            return menu

        add = menu.addAction(t("&Add Part…"))
        add.setToolTip(
            t("Put a part in the design without deciding where it goes on the board yet.")
        )
        add.triggered.connect(self.on_schematic_add_part)
        menu.addSeparator()
        arrange = menu.addAction(t("Arran&ge the Sheet"))
        arrange.setToolTip(
            t(
                "Arrange the selected symbols — or the whole sheet when fewer than two are "
                "selected — into a clean layout. What is connected is not touched."
            )
        )
        arrange.triggered.connect(self.on_schematic_auto_layout)
        fit = menu.addAction(t("Fit the S&heet"))
        fit.triggered.connect(lambda: view.fit(animate=True))
        return menu

    def _add_pin_entries(self, menu: QMenu, pin: tuple[str, str] | None) -> None:
        """Taking one pin off its net: the entry with no other door on this sheet.

        Named in full -- "Disconnect U1.3 from VOUT" -- because a pin is a small target and
        the menu is the confirmation. There is no dialog behind it and no undo prompt; the
        undo stack is the answer to a mis-click, and reading the two names is the answer to
        not making one.
        """
        if pin is None:
            return
        ref, number = pin
        net = next(
            (
                n
                for n in self.bus.system_document.nets
                if any(node.component_ref == ref and node.pin == number for node in n.nodes)
            ),
            None,
        )
        if net is None:
            self._add_rail_entries(menu, ref, number)
            return
        node = NetNode(component_ref=ref, pin=number)
        action = menu.addAction(
            t("&Disconnect {pin} from {net}").format(pin=f"{ref}.{number}", net=net.name)
        )
        action.triggered.connect(lambda _checked=False, n=net.id: self._disconnect_one_pin(n, node))
        menu.addSeparator()

    #: Offered on a pin with nothing on it when the document has no rail of that kind
    #: yet: the ground every circuit has, and the supply most perfboard runs on.
    DEFAULT_RAILS: tuple[str, ...] = ("GND", "+5V")

    def _add_rail_entries(self, menu: QMenu, ref: str, number: str) -> None:
        """A pin on nothing: put it on a ground or a supply in one click.

        GROUND AND POWER HAD NO DOOR ON THE SHEET. Every schematic editor has a ground
        symbol to drop on a pin; here a rail glyph is DRAWN from a net named GND, and the
        way to make one was the Label tool and typing the three letters -- for the pin that
        half the parts on any sheet need. The rails the document already has are offered by
        name, ground first, then GND and +5V if it has neither, then any other name.
        """
        pin_text = f"{ref}.{number}"
        rails = sorted(
            (n for n in self.bus.document.nets if n.net_class in ("ground", "power")),
            key=lambda n: (n.net_class != "ground", n.name),
        )
        names = [n.name for n in rails]
        for default in self.DEFAULT_RAILS:
            implied = infer_net_class(default)
            if not any(n.net_class == implied for n in rails):
                names.append(default)
        for name in names:
            action = menu.addAction(t("Connect {pin} to {net}").format(pin=pin_text, net=name))
            action.triggered.connect(
                lambda _checked=False, chosen=name: self.join_pin_to_net_named(ref, number, chosen)
            )
        other = menu.addAction(t("Connect {pin} to a Net by Name…").format(pin=pin_text))
        other.triggered.connect(lambda _checked=False: self.on_sheet_label(ref, number))
        menu.addSeparator()

    def _add_power_entries(self, menu: QMenu, ref: str) -> None:
        """What a part with no power yet can have it from, at the top: supply and ground in one
        step (``powerup``), then the controller its SDA and SCL can go to, or the free pins its
        other signals can (``signalpin``). Nothing on a part that has them, or that nothing suits."""
        choices = power_choices(self.bus.system_document, self.lookup, ref)
        buses = bus_choices(self.bus.system_document, self.lookup, ref)
        if choices:
            self._offer_power(menu, ref, choices)
        for bus in buses:
            sda, scl = bus.pins
            action = menu.addAction(t("Connect Its I2C to {chip} (SDA {sda}, SCL {scl})").format(
                chip=bus.controller, sda=sda, scl=scl))
            action.setToolTip(t("Wires SDA and SCL to the controller's own two pins in one step."))
            action.triggered.connect(lambda _checked=False, bus=bus: self.power_part(bus))
        signals = signal_choices(self.bus.system_document, self.lookup, ref)
        for signal in signals:
            pairs = signal.pairs
            if signal.whole:
                action = menu.addAction(t("Connect It to {chip} ({pins})").format(
                    chip=signal.controller, pins=", ".join(its for _mine, its in pairs)))
                action.setToolTip(t(
                    "Everything it needs in one step: its pin, its ground or supply, and a "
                    "resistor or a transistor where it takes one. A program has to name the same "
                    "pin."
                ))
                action.triggered.connect(lambda _checked=False, signal=signal: self.power_part(signal))
                continue
            each = ", ".join(f"{mine} → {its}" for mine, its in pairs)
            action = menu.addAction(t("Connect Its Signal Pins to {chip} ({pins})").format(
                chip=signal.controller,
                pins=each if len(pairs) < 4 else pins_in_short([its for _mine, its in pairs])))
            brought = len(signal.payload.parts)
            wires = t(
                "Wires what the part says and hears to free pins of the controller in one step, "
                "with the 4.7k resistor its data wire needs up to the supply. "
                "A program has to name the same pins."
            ) if brought == 1 else t(
                "Wires what the part says and hears to free pins of the controller in one step, "
                "with the two resistors that bring a 5 V signal down to what a 3.3 V pin takes. "
                "A program has to name the same pins."
            ) if brought == 2 else t(
                "Wires what the part says and hears to free pins of the controller in one step, "
                "with the {n} resistors that bring the controller's 5 V signals down to the 3.3 V "
                "the part takes. A program has to name the same pins."
            ).format(n=brought) if brought else t(
                "Wires what the part says and hears to free pins of the controller in one step. "
                "A program has to name the same pins."
            )
            action.setToolTip(wires if len(pairs) < 4 else f"{wires} {each}")
            action.triggered.connect(lambda _checked=False, signal=signal: self.power_part(signal))
        if choices or buses or signals:
            menu.addSeparator()

    def _offer_power(self, menu: QMenu, ref: str, choices: Sequence[PowerChoice]) -> None:
        """What ``ref`` can be powered from, or where it is a controller, the supply that waits
        for one to feed it."""

        def said(choice: PowerChoice) -> str:
            volts = choice.volts
            known = "" if volts is None or volts_in(choice.name) is not None else f" · {volts:g} V"
            return f"{choice.name}{known} ({choice.source})" if choice.source else choice.name

        def offer(where: QMenu, words: str, choice: PowerChoice) -> None:
            action = where.addAction(words)
            wires = t("Wires its supply and its ground in one step.")
            action.setToolTip(f"{wires} {t(choice.note)}" if choice.note else wires)
            action.triggered.connect(lambda _checked=False: self.power_part(choice))

        for choice in choices:
            if choice.source == ref:
                offer(menu, t("Power {supply} from It").format(supply=choice.name), choice)
        choices = [choice for choice in choices if choice.source != ref]
        if not choices:
            return
        first = choices[0]
        if all(wiring.net_class == "ground" for wiring in first.payload.wirings):
            action = menu.addAction(t("Connect Its Ground to {net}").format(net=first.name))
            action.triggered.connect(lambda _checked=False: self.power_part(first))
        elif len(choices) == 1:
            offer(menu, t("Power It from {supply}").format(supply=said(first)), first)
        else:
            submenu = QMenu(t("Power It from"), menu)
            submenu.setToolTipsVisible(True)
            menu.addMenu(submenu)
            for choice in choices:
                offer(submenu, said(choice), choice)

    def power_part(self, choice: PowerChoice | BusChoice | SignalChoice) -> bool:
        """Wire a part's supply and ground, its bus or its signals, as ``choice`` has them, in one undo step."""
        result = self.bus.dispatch("part.power", choice.payload)
        if not result.ok:
            self.statusBar().showMessage(refused(result), 8000)
            return False
        if isinstance(choice, PowerChoice) and choice.note:
            self.statusBar().showMessage(f"{did(result.description)}. {t(choice.note)}", 20000)
        else:
            self.statusBar().showMessage(did(result.description), 6000)
        return True

    def _add_symbol_entries(self, menu: QMenu, ref: str) -> None:
        """What can be done to the part a symbol draws.

        The two lists again (``doc.parts`` and ``doc.components``), and the difference
        shows in exactly one entry: the last one says Remove for a part in the design and
        Take off the Board for one already placed, which is the split
        ``on_schematic_remove`` makes and for the same reason -- "I put this in the wrong
        hole" must not delete the circuit around it.
        """
        document = self.bus.document
        if (elsewhere := self._board_elsewhere(ref)) is not None:
            # On another board of the system: said, and the one thing that needs no view of
            # that board -- taking it back into the design -- offered.
            note = menu.addAction(
                t("{ref} is on another board: {board}.").format(ref=ref, board=elsewhere)
            )
            note.setEnabled(False)
            menu.addSeparator()
            remove = menu.addAction(t("Take &off the Board"))
            remove.setToolTip(t("Back into the design, with its wiring intact."))
            remove.triggered.connect(lambda _checked=False, r=ref: self._remove_symbol(r))
            return
        component = next((c for c in document.components if c.ref == ref), None)
        part = next((p for p in document.parts if p.ref == ref), None)
        if component is None and part is None:
            # A reference some net names and nothing defines. There is no part to act on,
            # so the menu says what it is looking at rather than offering five entries
            # that would each refuse.
            note = menu.addAction(
                t("{ref} is named by a net and is not in the design.").format(ref=ref)
            )
            note.setEnabled(False)
            return

        self._add_power_entries(menu, ref)
        properties = menu.addAction(t("&Properties…"))
        properties.setToolTip(
            t(
                "What this part is, what it is called and what it is worth — including "
                "swapping its package for a different one."
            )
        )
        properties.triggered.connect(
            lambda _checked=False, r=ref: self._on_schematic_part_activated(r)
        )

        rename = menu.addAction(t("Re&name…"))
        rename.setToolTip(t("A new designator. Every net it is wired into comes with it."))
        rename.triggered.connect(lambda _checked=False, r=ref: self._rename_symbol(r))

        duplicate = menu.addAction(t("D&uplicate"))
        duplicate.setToolTip(
            t(
                "Another part of the same kind and value, with the next free designator "
                "and no connections of its own."
            )
        )
        duplicate.triggered.connect(lambda _checked=False, r=ref: self._duplicate_symbol(r))

        part_id = component.id if component is not None else part.id if part is not None else ""
        if any(placement.id == part_id for placement in document.sheet):
            # Only offered on a symbol somebody actually moved, because on every other one
            # it would do nothing and say so.
            menu.addSeparator()
            back = menu.addAction(t("&Arrange This Symbol"))
            back.setToolTip(
                t("Arrange this symbol around its connections, leaving the rest where you put them.")
            )
            back.triggered.connect(lambda _checked=False, r=ref: self._auto_one_symbol(r))

        target = component if component is not None else part
        footprint = get_footprint(target.footprint_id) if target is not None else None
        if footprint is not None and footprint.body.archetype != "flying-leads":
            menu.addSeparator()
            mount = menu.addAction(t("&Mount on the Panel"))
            mount.setToolTip(
                t(
                    "Off the board and wired to it instead — a pot on the panel, a jack in the "
                    "enclosure. Its pins become the pads its wires land in."
                )
            )
            mount.triggered.connect(lambda _checked=False, r=ref: self.mount_off_board(r))

        if component is not None:
            self._add_move_to_board(menu, component.id)
        menu.addSeparator()
        if component is not None:
            remove = menu.addAction(t("Take &off the Board"))
            remove.setToolTip(t("Back into the design, with its wiring intact."))
        else:
            remove = menu.addAction(t("&Remove from the Design"))
            remove.setToolTip(t("Out of the design, along with its connections."))
        remove.triggered.connect(lambda _checked=False, r=ref: self._remove_symbol(r))

    def _add_drawn_wire_entries(self, menu: QMenu, where: Point2) -> None:
        """Rubbing out a line somebody drew, without disconnecting anything.

        THE ONLY DOOR TO IT, and a separate one from Delete Net on purpose: a wire is how a
        join was DRAWN, and deleting the picture of a join is not the same decision as
        taking a pin off a net. Rubbed out, the two pins stay connected and the sheet goes
        back to saying so by name -- which is exactly what you want when a line was going
        the long way round.
        """
        drawn = self._drawn_wire_at(where)
        if drawn is None:
            return
        action = menu.addAction(t("Remove &Line Only"))
        action.setToolTip(
            t(
                "Take the line off the sheet. The pins stay connected — the net says so by "
                "name instead."
            )
        )
        action.triggered.connect(
            lambda _checked=False, wire=drawn: self._rub_out_wire(wire)
        )
        menu.addSeparator()

    def _on_sheet_wires_delete(self, ends: object) -> None:
        """Delete was pressed with a wire selected: ``viewsch.WIRE_DELETE`` says what that
        means. A sheet still being arranged is frozen in the same command, as drawing a
        wire freezes it (``_sheet_freeze``)."""
        if not isinstance(ends, list) or not ends:
            return
        wires = tuple(
            SheetWire(
                a=NetNode(component_ref=str(ar), pin=str(ap)),
                b=NetNode(component_ref=str(br), pin=str(bp)),
                path=(),
            )
            for ar, ap, br, bp in ends
        )
        freeze = self._sheet_freeze()
        # The wires there are before the command: the freeze's, on a sheet it is freezing.
        drawn = freeze.wires if freeze is not None else self.bus.system_document.sheet_wires
        if WIRE_DELETE == "rub-out":
            result = self.bus.dispatch(
                "sheet.wire.delete", DeleteSheetWiresPayload(wires=wires, freeze=freeze)
            )
            if not result.ok:
                self.statusBar().showMessage(refused(result), 8000)
                return
            self._say_on_sheet(
                self._with_branches_said(
                    t("Wire rubbed out. The pins stay connected, by name; Ctrl+Z brings it back."),
                    drawn,
                    wires,
                ),
                freeze,
                8000,
            )
            return
        before = {net.id: net for net in self.bus.system_document.nets}
        result = self.bus.dispatch(
            "sheet.wire.cut", CutSheetWiresPayload(wires=wires, freeze=freeze)
        )
        if not result.ok:
            self.statusBar().showMessage(refused(result), 8000)
            return
        said = self._say_what_left(before) or t("The pins stay joined by other wires")
        self._say_on_sheet(
            self._with_branches_said(
                t("{said}. Ctrl+Z brings the wire back.").format(said=said), drawn, wires
            ),
            freeze,
            8000,
        )

    def _with_branches_said(
        self, said: str, drawn: Sequence[SheetWire], named: Sequence[SheetWire]
    ) -> str:
        """``said``, opened with the branches a delete took with the wires it was given.

        A T's branch lands ON its trunk, so it goes with it (``commands._with_branches``) --
        the rule stays, because a branch left hanging in the air would join nothing to
        anything. But it went without a word: cutting the trunk of COIL on nano-relay took
        the branch to D1.2 as well and the net with it, and the status line named only pins.
        The branches are named by the pin each starts from, as the sheet draws them.
        """
        left = {frozenset((w.a, w.b)) for w in self.bus.system_document.sheet_wires}
        asked = {frozenset((w.a, w.b)) for w in named}
        went = [
            f"{w.a.component_ref}.{w.a.pin}"
            for w in drawn
            if frozenset((w.a, w.b)) not in left and frozenset((w.a, w.b)) not in asked
        ]
        if not went:
            return said
        branches = (
            t("The branch from {pins} went with it.")
            if len(went) == 1
            else t("The branches from {pins} went with it.")
        ).format(pins=", ".join(went))
        return f"{branches} {said}"

    def _say_what_left(self, before: dict[str, Net]) -> str:
        """What a cut or a moved wire end took off the nets that were ``before``: each pin
        that left its net, and the pins a split put on a net of their own -- "GND split in
        two: R3.1 is now N4". Empty when every pin is where it was."""
        document = self.bus.system_document
        after = {net.id: set(net.nodes) for net in document.nets}
        new_nets = [net for net in document.nets if net.id not in before]
        said: list[str] = []
        for net in before.values():
            if net.id not in after and not any(
                node in new.nodes for new in new_nets for node in net.nodes
            ):
                # The whole net went -- its last wire cut -- so it is named as gone rather
                # than every pin "left" a net that no longer exists.
                listed = ", ".join(
                    f"{n.component_ref}.{n.pin}" for n in dict.fromkeys(net.nodes)
                )
                said.append(
                    t("{net} is gone: {pins} are on no net now").format(net=net.name, pins=listed)
                )
                continue
            moved: dict[str, list[str]] = {}
            for node in net.nodes:
                if node in after.get(net.id, set()):
                    continue
                pin = f"{node.component_ref}.{node.pin}"
                home = next((n for n in new_nets if node in n.nodes), None)
                if home is None:
                    said.append(t("{pin} left {net}").format(pin=pin, net=net.name))
                else:
                    moved.setdefault(home.name, []).append(pin)
            for new, pins in moved.items():
                if len(pins) == 1:
                    sentence = t("{net} split in two: {pins} is now {new}")
                else:
                    sentence = t("{net} split in two: {pins} are now {new}")
                said.append(sentence.format(net=net.name, pins=", ".join(pins), new=new))
        return ", ".join(said)

    def _on_sheet_wire_reshaped(
        self, a_ref: str, a_pin: str, b_ref: str, b_pin: str, path: object
    ) -> None:
        """A drawn wire dragged into a new shape (``viewsch.wireReshaped``): the drawing
        only. A sheet still being arranged is frozen in the same command, as for drawing or
        deleting a wire (``_sheet_freeze``), so one Ctrl+Z puts the example sheet back."""
        if not isinstance(path, list):
            return
        freeze = self._sheet_freeze()
        result = self.bus.dispatch(
            "sheet.wire.reshape",
            ReshapeSheetWirePayload(
                a=NetNode(component_ref=a_ref, pin=a_pin),
                b=NetNode(component_ref=b_ref, pin=b_pin),
                path=tuple(Point2(x=float(x), y=float(y)) for x, y in path),
                freeze=freeze,
            ),
        )
        if not result.ok:
            self.statusBar().showMessage(refused(result), 8000)
            return
        if freeze is not None:
            self._say_on_sheet(did(result.description), freeze, 8000)

    def _on_sheet_wire_end_moved(
        self,
        a_ref: str,
        a_pin: str,
        b_ref: str,
        b_pin: str,
        end_ref: str,
        end_pin: str,
        to_ref: str,
        to_pin: str,
        path: object,
    ) -> None:
        """An end of the selected wire dragged onto another pin (``viewsch.wireEndMoved``):
        ``sheet.wire.reconnect``, a change to the circuit, said as a cut says what it took
        off. Frozen in the same command, as for any other change to a wire."""
        if not isinstance(path, list):
            return
        freeze = self._sheet_freeze()
        before = {net.id: net for net in self.bus.system_document.nets}
        result = self.bus.dispatch(
            "sheet.wire.reconnect",
            ReconnectSheetWirePayload(
                a=NetNode(component_ref=a_ref, pin=a_pin),
                b=NetNode(component_ref=b_ref, pin=b_pin),
                end=NetNode(component_ref=end_ref, pin=end_pin),
                to=NetNode(component_ref=to_ref, pin=to_pin),
                path=tuple(Point2(x=float(x), y=float(y)) for x, y in path),
                freeze=freeze,
            ),
        )
        if not result.ok:
            self.statusBar().showMessage(refused(result), 8000)
            return
        said = self._say_what_left(before)
        self._say_on_sheet(
            t("{said}. Ctrl+Z brings the wire back.").format(said=said)
            if said
            else did(result.description),
            freeze,
            8000,
        )

    def _drawn_wire_at(self, where: Point2) -> SheetWire | None:
        """Which hand-drawn wire a point on the sheet is nearest, within picking distance.

        Measured against the path as DRAWN in the document rather than as re-anchored for
        the drawing, which is close enough for a menu and keeps this from needing the
        drawing at all.
        """
        best: tuple[float, SheetWire] | None = None
        for wire in self.bus.system_document.sheet_wires:
            for start, end in zip(wire.path, wire.path[1:], strict=False):
                distance = _distance_to_segment(where, start, end)
                if distance <= SHEET_PICK_MM and (best is None or distance < best[0]):
                    best = (distance, wire)
        return best[1] if best is not None else None

    def _rub_out_wire(self, wire: SheetWire) -> None:
        result = self.bus.dispatch(
            "sheet.wire.delete", DeleteSheetWiresPayload(wires=(wire,))
        )
        if not result.ok:
            self.statusBar().showMessage(refused(result), 8000)
            return
        self.statusBar().showMessage(did(result.description), 6000)

    def _add_net_entries(self, menu: QMenu, net_id: str) -> None:
        """What can be done to the net a wire draws.

        The same four commands the Nets dock offers, reached from the wire that is wrong
        rather than from a tree of twenty names -- the same shape as ``view2d.join_pins``
        being shared by the board's connect tool and the sheet's.
        """
        net = next((n for n in self.bus.system_document.nets if n.id == net_id), None)
        if net is None:
            return
        rename = menu.addAction(t("Re&name Net…"))
        rename.setToolTip(t("A new name. The pins on it, and any copper laid for it, stay."))
        rename.triggered.connect(lambda _checked=False, i=net_id: self._rename_net(i))

        # Built with its parent rather than through ``menu.addMenu(title)``: that
        # overload hands back a menu nothing on the Python side holds, and it is collected
        # out from under the entry that shows it -- which is a submenu that raises when it
        # opens, not merely a test that fails.
        classes = QMenu(t("Net &Class"), menu)
        classes.setToolTipsVisible(True)
        menu.addMenu(classes)
        for value, description, label in NET_CLASSES:
            action = classes.addAction(t(label))
            action.setToolTip(t(description))
            action.setCheckable(True)
            action.setChecked(net.net_class == value)
            action.triggered.connect(
                lambda _checked=False, i=net_id, v=value: self._set_net_class(i, v)
            )
        faces = self._net_face_menu(net_id, menu)
        if faces is not None:
            menu.addMenu(faces)

        edit = menu.addAction(t("&Edit Net…"))
        edit.setToolTip(
            t("The name, the class, and what it carries — which is the only way to state a current.")
        )
        edit.triggered.connect(lambda _checked=False, i=net_id: self._edit_net(i))

        menu.addSeparator()
        delete = menu.addAction(t("De&lete Net"))
        delete.triggered.connect(lambda _checked=False, i=net_id: self._delete_net(i))

    def _on_nets_context_menu(self, pos: QPoint) -> None:
        _freed_when_closed(self.nets_menu()).exec(self.nets_tree.viewport().mapToGlobal(pos))

    def nets_menu(self) -> QMenu:
        menu = QMenu(self)
        menu.setToolTipsVisible(True)
        menu.addAction(self.act_new_net)
        menu.addSeparator()
        for action in self.net_actions:
            menu.addAction(action)
        menu.addSeparator()
        menu.addAction(self.act_route_selected)
        # Taking one net's copper up without laying it again: there was Auto-wire and Redo
        # Wiring, and no verb for "this net's wiring is wrong, I will draw it myself".
        net_ids = self._selected_net_ids()
        if net_ids:
            text = (
                t("Remove Wiring of {net}").format(net=self._net_name(net_ids[0]))
                if len(net_ids) == 1
                else t("Remove Wiring of {count} Nets").format(count=len(net_ids))
            )
            remove = menu.addAction(text)
            remove.triggered.connect(lambda _checked=False, n=net_ids: self._remove_wiring(n))
        return menu

    def _selected_conductor_net_ids(self) -> tuple[NetId, ...]:
        """The nets the copper selected on the board claims, each once."""
        wanted = set(self.scene.selected_conductor_ids())
        return tuple(
            dict.fromkeys(
                c.net_id
                for c in self.bus.document.conductors
                if c.id in wanted and c.net_id is not None
            )
        )

    def _redo_net_menu(self, net_id: NetId, parent: QWidget) -> QMenu:
        """Redo Wiring of {net}, in the window's style or in one of its own.

        The window's style is the whole board's, and planning is deterministic: redone in
        it, a net with a bad wire came back with the same bad wire, and the only way to get
        another answer was to change the style for everything.
        """
        menu = QMenu(t("Redo Wiring of {net}").format(net=self._net_name(net_id)), parent)
        menu.setToolTipsVisible(True)
        current = self._routing_style
        for style, label in self.wiring_styles():
            action = menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(style == current)
            if style == current:
                action.setToolTip(t("The style the whole board is wired in."))
            else:
                action.setToolTip(
                    t("This net only. The Wiring Style menu stays as it is.")
                )
            action.triggered.connect(
                lambda _checked=False, n=net_id, s=style: self._on_net_wiring(f"redo:{s}", n)
            )
        return menu

    def _on_net_wiring(self, what: str, net_id: NetId) -> None:
        """A net's copper, from one piece of it in Properties or its right-click menu:
        "select", "remove", "redo" in the window's style, or "redo:<style>" in another."""
        if what == "select":
            self._select_net_copper(net_id)
        elif what == "redo":
            self.on_reroute((net_id,))
        elif what.startswith("redo:"):
            style = what.removeprefix("redo:")
            self.on_reroute((net_id,), style=None if style == self._routing_style else style)
        elif what.startswith("without:"):
            self.on_reroute((net_id,), avoiding=what.removeprefix("without:"))
        elif what == "remove":
            self._remove_wiring((net_id,))

    def _can_redo_without(self, conductor_id: str) -> bool:
        """Whether a piece of copper can have its net wired again without it: a wire on a
        net, lying across holes a new plan can keep clear of, on a board that is wired.

        A board whose holes are joined already (stripboard, breadboard) is cut and linked
        rather than wired, so there is nothing for a plan to keep clear of; a wire on no net
        is hand-drawn, which a redo never touches; and a wire between two neighbouring holes
        lies across nothing.
        """
        document = self.bus.document
        conductor = next((c for c in document.conductors if c.id == conductor_id), None)
        if conductor is None or conductor.net_id is None:
            return False
        if board_joins_holes(document.board):
            return False
        stats = self._last_wiring_stats
        entry = stats.of(conductor_id) if stats is not None else None
        if entry is None or not entry.is_wire:
            return False
        return bool(holes_to_avoid(document, self.lookup, conductor_id))

    def _joins_other_face(self, conductor_id: str) -> str:
        """Where a piece of copper joins the other face through a via, for its Properties:
        "Joins the other face at C7, F3". "" where it does not, which is every piece of
        copper on a board wired on one face.

        Said of both sides of a via -- the component side's run and the copper underneath
        it meets -- since either is the one somebody clicks to ask why a hole is filled."""
        stats = self._last_wiring_stats
        if stats is None or not stats.vias:
            return ""
        document = self.bus.document
        conductor = next((c for c in document.conductors if c.id == conductor_id), None)
        if conductor is None:
            return ""
        touched = (
            conductor.path
            if contacts_every_path_hole(conductor)
            else (conductor.path[0], conductor.path[-1])
            if conductor.path
            else ()
        )
        keys = {hole_key(hole) for hole in touched}
        at = [hole for hole in stats.vias if hole_key(hole) in keys]
        if not at:
            return ""
        holes = ", ".join(format_hole(hole, document.board) for hole in at)
        if len(at) == 1:
            return t("Joins the other face at {holes}").format(holes=holes)
        return t("Joins the other face at the holes {holes}").format(holes=holes)

    def _lies_across(self, conductor_id: str) -> str:
        """What a wire passes over between its ends, for its Properties: the pins by name,
        the ends of other copper, what it crosses and how high it is stacked. "" for a
        solder run, which is soldered to everything it passes.

        Properties said "Insulated Wire · N1 → D1, 2 holes" of the worst wire on a board,
        one lying across ten holes, stacked over nine wires. The numbers are the engine's entry for
        this wire (``wiringstats``), the ones the drawer's counts are summed from.
        """
        stats = self._last_wiring_stats
        entry = stats.of(conductor_id) if stats is not None else None
        if entry is None or not entry.is_wire:
            return ""
        said: list[str] = []
        if entry.over_pins:
            shown = board_document(self.bus.document, self._shown_board)
            occupancy = build_occupancy(shown, self.lookup)
            names = []
            for hole in entry.over_pins:
                pin = occupancy.pin_at(hole)
                names.append(
                    f"{pin.component_ref}.{pin.pin}" if pin is not None
                    else format_hole(hole, shown.board)
                )
            listed = ", ".join(names[:4]) + (f" (+{len(names) - 4})" if len(names) > 4 else "")
            said.append(
                counted(len(names), t("{count} pin"), t("{count} pins")) + f": {listed}"
            )
        if entry.over_ends:
            said.append(
                counted(
                    len(entry.over_ends),
                    t("{count} end of other copper"),
                    t("{count} ends of other copper"),
                )
            )
        if entry.crosses:
            said.append(
                counted(len(entry.crosses), t("{count} crossing"), t("{count} crossings"))
            )
        # One step up is any wire over a lead's stub; it is worth saying from two.
        if entry.level >= 2:
            said.append(
                counted(entry.level, t("stacked over {count} wire"), t("stacked over {count} wires"))
            )
        return "  ·  ".join(said)

    def _select_wiring(self, key: str) -> None:
        """A count on the step card clicked: the wires it counts, selected on the board."""
        note = next((note for note in self._last_wiring if note.key == key), None)
        if note is None:
            return
        self.scene.select_conductors(note.conductor_ids)
        self.statusBar().showMessage(note.title, 0)

    def _select_net_copper(self, net_id: NetId) -> None:
        """Every conductor on the board that claims ``net_id``, selected."""
        self.scene.select_conductors(
            [c.id for c in self.bus.document.conductors if c.net_id == net_id]
        )

    def _remove_wiring(self, net_ids: tuple[NetId, ...]) -> None:
        """Take up the copper these nets claim, as one undo step, and lay nothing back.

        The copper that CLAIMS the net, as Redo Wiring and Remove Out-of-Date Wiring take:
        copper with no claim is the hand-drawn kind the tool could not place on a net, and
        nothing promises more about it than to leave it alone.
        """
        wanted = set(net_ids)
        ids = tuple(c.id for c in self.bus.document.conductors if c.net_id in wanted)
        names = ", ".join(self._net_name(n) for n in net_ids)
        if not ids:
            self.statusBar().showMessage(
                t("{net} has no wiring to remove.").format(net=names), 6000
            )
            return
        label = (
            f"Remove the wiring of {self._net_name(net_ids[0])}"
            if len(net_ids) == 1
            else f"Remove the wiring of {len(net_ids)} nets"
        )
        result = self.bus.dispatch(
            "conductor.deleteMany", DeleteConductorsPayload(ids=ids, label=label)
        )
        if not result.ok:
            self.statusBar().showMessage(refused(result), 8000)
            return
        self.statusBar().showMessage(
            t("Removed the wiring of {net} · Ctrl+Z brings it back").format(net=names), 8000
        )

    def on_remove_all_wiring(self) -> None:
        """Take up all copper that claims a net, as one undo step, leaving hand-drawn
        copper with no net alone. Asked first through ``_confirm`` (Cancel as default)."""
        ids = tuple(c.id for c in self.bus.document.conductors if c.net_id is not None)
        if not ids:
            self.statusBar().showMessage(t("There is no wiring to remove."), 6000)
            return
        body = (
            "<p>"
            + counted(
                len(ids),
                t(
                    "{count} conductor on the board's nets will be removed. Hand-drawn "
                    "copper with no net assigned is left alone."
                ),
                t(
                    "{count} conductors on the board's nets will be removed. Hand-drawn "
                    "copper with no net assigned is left alone."
                ),
            )
            + "</p><p>"
            + t("One Ctrl+Z puts it all back.")
            + "</p>"
        )
        if not self._confirm(t("Remove all wiring?"), body, t("Remove All Wiring")):
            return
        result = self.bus.dispatch(
            "conductor.deleteMany",
            DeleteConductorsPayload(ids=ids, label="Remove all wiring"),
        )
        if not result.ok:
            self.statusBar().showMessage(refused(result), 8000)
            return
        self.statusBar().showMessage(
            t("Removed all wiring · Ctrl+Z brings it back"), 8000
        )

    def _on_drc_context_menu(self, pos: QPoint) -> None:
        _freed_when_closed(self.drc_menu(pos)).exec(self.drc_tree.viewport().mapToGlobal(pos))

    def drc_menu(self, pos: QPoint) -> QMenu:
        """Copying a finding out is the point: a DRC message is what somebody pastes into
        a forum post asking why their board does not work."""
        menu = QMenu(self)
        item = self.drc_tree.itemAt(pos)
        if item is not None:
            # What to DO about it first, then copying it out: a finding that could only be
            # read and copied was a dead end in a drawer Next kept sending people to.
            go = menu.addAction(t("&Go to It"))
            go.triggered.connect(lambda: self._on_drc_item_clicked(item, 0))
            go.setEnabled(bool(
                item.data(0, ROLE_HOLES) or item.data(0, ROLE_COMPONENT_IDS)
                or item.data(0, ROLE_REFS) or item.data(0, ROLE_NET_ID)
            ))
            nets = self._nets_left_to_wire_for(item)
            if nets:
                wire = menu.addAction(t("Auto-wire Its &Connections"))
                wire.triggered.connect(lambda: self._route(only_net_ids=nets))
            older = self._superseded_for(item)
            if older:
                current = menu.addAction(t("Use the C&urrent Package"))
                current.triggered.connect(lambda: self._use_current_packages(older))
            for fix in self._quick_fixes_for(item):
                act_fix = menu.addAction(t(fix.label_key))
                act_fix.triggered.connect(lambda _c=False, f=fix: self._apply_quick_fix(f))
            if self._finding_key_of(item) == "erc:value-missing" and item.data(0, ROLE_REFS):
                set_val = menu.addAction(t("Set Value…"))
                val_ref = str(item.data(0, ROLE_REFS)[0])
                set_val.triggered.connect(lambda _c=False, r=val_ref: self._focus_value_for_ref(r))
            menu.addSeparator()
            copy_one = menu.addAction(t("&Copy This Problem"))
            copy_one.triggered.connect(
                lambda: QApplication.clipboard().setText(
                    " ".join(part for part in (item.text(0), item.text(1)) if part).strip()
                )
            )
        copy_all = menu.addAction(t("Copy &All Problems"))
        copy_all.triggered.connect(self._copy_all_findings)
        return menu

    def _nets_left_to_wire_for(self, item: QTreeWidgetItem) -> tuple[NetId, ...]:
        """The nets a finding is about that still have connections to wire: its own net,
        or the nets of the parts it names."""
        left = {entry.net_id for entry in self._last_ratsnest if entry.links}
        net_id = item.data(0, ROLE_NET_ID)
        if net_id:
            return (net_id,) if net_id in left else ()
        ids = set(item.data(0, ROLE_COMPONENT_IDS) or ())
        refs = {c.ref for c in self.bus.document.components if c.id in ids}
        refs |= {str(ref) for ref in item.data(0, ROLE_REFS) or ()}
        return tuple(
            net.id
            for net in self.bus.document.nets
            if net.id in left and any(node.component_ref in refs for node in net.nodes)
        )

    def _superseded_for(self, item: QTreeWidgetItem) -> tuple[str, ...]:
        """The parts a finding names that are on a package the catalog has replaced -- or,
        on the rule's own row, every one on the board."""
        key = str(item.data(0, ROLE_FINDING_KEY) or "")
        components = self.bus.document.components
        if key.startswith("drc:superseded-footprint"):
            wanted = {c.id for c in components}
        else:
            wanted = set(item.data(0, ROLE_COMPONENT_IDS) or ())
        return tuple(
            c.id for c in components if c.id in wanted and c.footprint_id in SUPERSEDED_FOOTPRINTS
        )

    def _use_current_packages(self, component_ids: Sequence[str]) -> None:
        """Each part on the package that replaced its own: the same pins on the same holes
        (``SUPERSEDED_FOOTPRINTS``' promise, tested by parts), one undo step for them all."""
        by_id = {c.id: c for c in self.bus.document.components}
        updates = tuple(
            UpdateComponentPayload(
                id=i, footprint_id=SUPERSEDED_FOOTPRINTS[by_id[i].footprint_id][0]
            )
            for i in component_ids
            if i in by_id and by_id[i].footprint_id in SUPERSEDED_FOOTPRINTS
        )
        if not updates:
            return
        result = (
            self.bus.dispatch("component.update", updates[0])
            if len(updates) == 1
            else self.bus.dispatch(
                "component.updateMany",
                UpdateComponentsPayload(
                    updates=updates, label=f"Use the current package on {len(updates)} parts"
                ),
            )
        )
        self.statusBar().showMessage(
            refused(result)
            if not result.ok
            else counted(
                len(updates),
                t("{count} part is on the current package now."),
                t("{count} parts are on the current package now."),
            ),
            8000,
        )

    def _wire_from_the_drawer(self) -> None:
        """Auto-wire, pressed beside the drawer's count of connections left."""
        self.show_board()
        self.on_autoroute_all()

    def _offer_to_wire(self) -> None:
        """The Wiring step, pressed with connections left: Auto-wire offered under it.

        Offered, not done -- pressing a step goes where the step is done and changes
        nothing (``on_workflow_step``) -- and offered there because the step was the one
        place on screen that named the work and could not start it.
        """
        left = summarize(self._last_ratsnest).links
        if not left or not self.bus.document.components:
            return
        menu = QMenu(self)
        wire = menu.addAction(
            counted(left, t("Auto-wire {count} Connection"), t("Auto-wire {count} Connections"))
        )
        wire.triggered.connect(self.on_autoroute_all)
        button = self.workflow_bar.buttons.get("route")
        where = (
            button.mapToGlobal(button.rect().bottomLeft()) if button is not None else QCursor.pos()
        )
        # Held, so the popup outlives this call; popup() rather than exec(), so nothing
        # waits on it.
        self._wire_offer = menu
        _freed_when_closed(menu).popup(where)

    def _cap_the_drawer(self) -> None:
        """Folded: the list squeezed to nothing and the dock capped to the bar."""
        self.drc_panel.setMaximumHeight(0)
        self.dock_drc.setMaximumHeight(PROBLEMS_BAR_HEIGHT)

    def _slide_the_drawer(self, start: int, end: int, landed: Callable[[], None]) -> None:
        """The drawer's height eased from ``start`` to ``end``, then ``landed``: the dock
        resized through the window, as a drag on its edge would, a frame at a time."""
        animation = QVariantAnimation(self)
        animation.setStartValue(start)
        animation.setEndValue(end)
        animation.setDuration(motion.duration(self.DRAWER_MS))
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.valueChanged.connect(
            lambda value: self.resizeDocks(
                [self.dock_drc], [int(cast(int, value))], Qt.Orientation.Vertical
            )
        )

        def land() -> None:
            if self._drawer_motion is animation:
                self._drawer_motion = None
                landed()

        animation.finished.connect(land)
        self._drawer_motion = animation
        animation.start()

    def _stop_the_drawer(self) -> None:
        """Opened or folded again mid-slide: the slide under way is dropped where it is,
        and what was asked now takes over from that height."""
        animation, self._drawer_motion = self._drawer_motion, None
        if animation is not None:
            animation.stop()

    def _give_the_drawer_its_height(self, *, slid: bool = False) -> None:
        if not self.problems_bar.expanded:
            return
        dock = self.dock_drc
        if (
            not slid
            and self._drawer_motion is None
            and motion.enabled()
            and dock.isVisible()
            and dock.height() < self.LAYOUT_DRC_HEIGHT
        ):
            # Slid open from the bar, and given its height exactly as it lands: what was
            # gone to while it slid is framed again at the height it is shown at.
            self._slide_the_drawer(
                dock.height(),
                self.LAYOUT_DRC_HEIGHT,
                lambda: self._give_the_drawer_its_height(slid=True),
            )
            return
        self.resizeDocks([self.dock_drc], [self.LAYOUT_DRC_HEIGHT], Qt.Orientation.Vertical)
        # Laid out now rather than on the next layout pass, so what runs after it in this
        # turn of the loop -- going to the first problem -- scrolls the list at the height
        # it is shown at. Scrolled while still squeezed to nothing, the row gone to stood
        # at the top with the rule it is under out of sight above it.
        layout = self.layout()
        if layout is not None:
            layout.activate()
        current = self.drc_tree.currentItem()
        if slid and current is not None and current.childCount() == 0:
            self._reveal_finding_row(current)

    def _open_problems_by_hand(self, on: bool) -> None:
        """The bar clicked: the drawer opens, and goes to the first problem it counts."""
        self.set_problems_open(on)
        if on:
            self._go_to_first_problem()

    def _go_to_first_problem(self) -> None:
        """Opened on a count, the drawer goes to what it counts, as Next does on Check: the
        badge said "Problems 3" and opened a list of folded groups, the three somewhere in
        it (Sinan's dev4 walk). A row already picked is kept: that is the reader's place.

        After the drawer has taken its height (``set_problems_open`` gives it on the next
        turn of the loop), so the finding is framed in the view that is left, not in the
        taller one it had, where the drawer would come up over it."""
        if not (self.problems_bar.errors or self.problems_bar.warnings):
            return
        current = self.drc_tree.currentItem()
        if current is not None and current.childCount() == 0:
            return
        QTimer.singleShot(0, self, self._go_to_next_problem)

    def _on_finding_picked(self, what: object) -> None:
        """A click on a ringed hole or a part drawn in error picks its finding's row: the
        first that names the hole, or the part. A ring is nothing but the finding, so it
        opens the drawer to it and selects what the row's click selects; a part is clicked
        for its own sake as often -- to select it, to drag it -- so its row is picked only
        where the drawer is already open, and the click goes on to the part."""
        leaves: list[QTreeWidgetItem] = []

        def walk(item: QTreeWidgetItem) -> None:
            for index in range(item.childCount()):
                child = item.child(index)
                if child is None:
                    continue
                if child.childCount():
                    walk(child)
                elif (
                    what in (child.data(0, ROLE_HOLES) or ())
                    if isinstance(what, HoleCoord)
                    else what in (child.data(0, ROLE_COMPONENT_IDS) or ())
                ):
                    leaves.append(child)

        tree = self.drc_tree
        for index in range(tree.topLevelItemCount()):
            top = tree.topLevelItem(index)
            if top is not None:
                walk(top)
        if not leaves:
            return

        def under_the_board_check(leaf: QTreeWidgetItem) -> bool:
            top: QTreeWidgetItem = leaf
            while (parent := top.parent()) is not None:
                top = parent
            return bool(top.data(0, ROLE_FINDING_KEY) == "DRC")

        # What the board marked is DRC's -- the rings and the red tint are drawn from it --
        # though an LVS row may name the same pin and the circuit's row the same part.
        leaves.sort(key=lambda leaf: not under_the_board_check(leaf))
        if isinstance(what, HoleCoord):
            if not self.problems_bar.expanded:
                self.set_problems_open(True)
        elif not self.problems_bar.expanded:
            return
        leaf = leaves[0]
        parent = leaf.parent()
        while parent is not None:
            parent.setExpanded(True)
            parent = parent.parent()
        tree.setCurrentItem(leaf)
        self._reveal_finding_row(leaf)
        if isinstance(what, HoleCoord):
            # As the row's click: the copper or the parts it is about, selected, and in
            # Properties. The ring took the click, so nothing else under it did.
            self._select_what_a_finding_names(leaf)

    def _finding_notes(
        self, violations: Sequence[DrcViolation]
    ) -> tuple[dict[HoleCoord, str], dict[str, str]]:
        """What the board says on hover about the findings it marks: the rings
        (``solder-trace-proximity``, the only rule drawn as rings) by hole, and the parts
        an error draws in red by id -- each finding's sentence and what to do."""
        by_hole: dict[HoleCoord, list[tuple[str, str]]] = {}
        by_part: dict[str, list[tuple[str, str]]] = {}
        for violation in violations:
            said = (
                self._finding_text(violation.message, violation.conductor_ids),
                advice("drc", violation.rule),
            )
            if violation.rule == "solder-trace-proximity":
                for hole in violation.holes:
                    by_hole.setdefault(hole, []).append(said)
            if violation.severity == "error":
                for component_id in violation.component_ids:
                    by_part.setdefault(component_id, []).append(said)
        return (
            {hole: findings_tip(said) for hole, said in by_hole.items()},
            {part: findings_tip(said) for part, said in by_part.items()},
        )

    def _go_to_next_problem(self) -> bool:
        """The next finding in the drawer after the one chosen -- what is wrong, never the
        work left -- shown as a click on it shows it. False when there is none."""
        tree = self.drc_tree
        left = self._work_left()
        waiting = {f"{group}:{name}" for name in left for group in ("drc", "lvs")}
        # Not wrong: the guide checks them at the bench.
        waiting |= {f"drc:{rule}" for rule in _rules_at_the_bench(self._last_violations)}
        leaves: list[QTreeWidgetItem] = []

        def under_work_left(item: QTreeWidgetItem) -> bool:
            parent: QTreeWidgetItem | None = item
            while parent is not None:
                key = str(parent.data(0, ROLE_FINDING_KEY) or "")
                if ":".join(key.split(":")[:2]) in waiting:
                    return True
                parent = parent.parent()
            return False

        def walk(item: QTreeWidgetItem) -> None:
            if item.childCount() == 0:
                found = (
                    item.data(0, ROLE_HOLES) or item.data(0, ROLE_COMPONENT_IDS)
                    or item.data(0, ROLE_REFS)
                )
                if found and not under_work_left(item):
                    leaves.append(item)
                return
            for index in range(item.childCount()):
                child = item.child(index)
                if child is not None:
                    walk(child)

        for index in range(tree.topLevelItemCount()):
            top = tree.topLevelItem(index)
            if top is not None:
                walk(top)
        if not leaves:
            self.statusBar().showMessage(t("Nothing in the list to go to."), 4000)
            return False
        current = tree.currentItem()
        after = leaves.index(current) + 1 if current in leaves else 0
        leaf = leaves[after % len(leaves)]
        parent = leaf.parent()
        while parent is not None:
            parent.setExpanded(True)
            parent = parent.parent()
        tree.setCurrentItem(leaf)
        self._reveal_finding_row(leaf)
        self._on_drc_item_clicked(leaf, 0)
        return True

    def _copy_all_findings(self) -> None:
        # The circuit's first, as in the panel: a forum post about a dead board that leaves
        # out the unpowered chip is asking the wrong question.
        lines = [f"erc {f.severity} {f.rule}: {f.message}" for f in self._last_erc]
        lines += [f"{v.severity} {v.rule}: {v.message}" for v in self._last_violations]
        if self._last_lvs is not None:
            lines += [f"lvs {i.kind}: {i.message}" for i in self._last_lvs.issues]
        QApplication.clipboard().setText("\n".join(lines))
        self.statusBar().showMessage(
            f"{len(lines)} {t("problems copied to the clipboard")}", 4000
        )

    def _build_status_bar(self) -> None:
        """Separate labelled fields rather than one long sentence.

        The previous single string concatenated the last action, DRC counts, timing and LVS
        totals; at that length nothing in it could be found at a glance, and the last action
        pushed the numbers around every time it changed length. Now the counts hold still in
        their own fields on the right, and only the transient message moves.
        """
        bar = QStatusBar()
        self.setStatusBar(bar)
        # The whole message on hover. The fields on the right take their room first, so at
        # 1366 px an autoroute report lost its last clause -- the pads to measure -- to them.
        bar.messageChanged.connect(bar.setToolTip)
        #: A condition, not an event: shown while the recovery file cannot be written and
        #: cleared when it can again. See _on_autosave_tick.
        self.label_warning = QLabel()
        self.label_hole = QLabel()
        # The ERC, DRC and LVS counts, the connections left and the side were six more
        # fields here; they are the Problems drawer's bar now, one answer instead of six
        # vocabularies (``ui/problems.py``).
        # NO SELECTION LINE. What is selected is the Properties panel's to say, all of it
        # and editable: a line here repeated the part's reference, value, package, hole and
        # turn in a sentence nobody could act on, beside the panel that now shows them.
        # Permanent, both: QStatusBar.showMessage HIDES ordinary widgets while a message is
        # up, and acting on something is exactly what puts a message there.
        for label in (
            self.label_warning,
            self.label_hole,
        ):
            # Allowed to be narrower than their text. A label's minimum is otherwise all of
            # it, and seven of them side by side were the window's minimum width -- wider
            # than the board, the sheet and both side panels together. A clipped count is
            # still readable; a window that will not fit the screen is not.
            label.setMinimumWidth(1)
            bar.addPermanentWidget(label)
        # Each count opens the panel that says what it is counting (see _OpensPanel).

    # -- the one repaint path: every successful command, undo and redo funnels here --

    def on_bus_changed(self, document: PerfDocument, entry: HistoryEntry | None) -> None:
        if entry is not None:
            # A change to the circuit is seen on the window: a netlist dropped on Home went
            # into the design behind it.
            self.leave_home()
        self._arrangements_follow_the_board()
        self._bus_changing = True
        try:
            self._redraw_for(document, entry)
        finally:
            self._bus_changing = False
        self._refresh_board_strip()
        if hasattr(self, "properties"):
            self.properties.refresh(self.bus.document)
            self._refresh_properties()

    def _run_board_checks(self, document: PerfDocument) -> None:
        """Run ERC, DRC, LVS, ratsnest, and wiring stats and refresh their panels."""
        t_all = time.perf_counter()
        self._last_erc = run_erc(document, self.lookup)
        if not any(f.rule in STILL_TO_DO_RULES for f in self._last_erc):
            self._circuit_left = False
        # DRC and the ratsnest are a board's, on the board shown; ERC above and LVS below are
        # the system's, on the whole document.
        shown = board_document(document, self._shown_board)
        t0 = time.perf_counter()
        violations = run_drc(shown, self.lookup)
        self._last_drc_ms = (time.perf_counter() - t0) * 1000
        self._last_violations = tuple(violations)
        self.scene.set_violations(violations)
        self.scene.set_finding_notes(*self._finding_notes(self._last_violations))

        self._last_lvs = run_lvs(document, self.lookup)
        self._last_ratsnest = ratsnest(shown, self.lookup)
        # One fact, several askers: the drawer's Wiring group, the step card's counts and a
        # wire's Lies across all read this, as the autowire scoreboard does.
        self._last_wiring_stats = wiring_stats(shown, self.lookup)
        self._last_wiring = wiring_notes(self._last_wiring_stats)
        self._refresh_drc_panel(self._last_violations, self._last_lvs)
        self._refresh_nets_panel(self._last_ratsnest)
        self._refresh_part_list()
        if self._bom_dialog is not None and self._bom_dialog.isVisible():
            self._bom_dialog.refresh(self.bus.document, self.bus.system_document)
        if self._simulation_window is not None and self._simulation_window.isVisible():
            self._simulation_window.refresh(
                self.bus.system_document, self.bus.document, self._board_file
            )
        if self._history_dialog is not None and self._history_dialog.isVisible():
            self._history_dialog.refresh(self.bus.history(), self.bus.redo_history())
        self._refresh_status()
        self._refresh_workflow()
        self._last_checks_ms = (time.perf_counter() - t_all) * 1000

    def flush_pending_checks(self) -> None:
        """Immediately execute any coalesced DRC/LVS/ERC checks."""
        if not self._checks_pending:
            return
        self._checks_timer.stop()
        self._checks_pending = False
        self._run_board_checks(self.bus.system_document)

    def _redraw_for(self, document: PerfDocument, entry: HistoryEntry | None) -> None:
        self._track_moved_nets(document, entry)
        # ``document`` is the whole system, as the bus hands its listeners; the scene draws
        # the board in front.
        shown = self.bus.document
        self.scene.set_document(shown)

        if self._checks_pending:
            self._checks_timer.stop()
            self._checks_pending = False
        self._run_board_checks(document)
        # After the rebuild, so it reads the fresh document: a rotate has to show its new
        # angle, and a deleted part has to stop being described as selected.
        self._refresh_selection_state()
        if self.assembly_slider is not None:
            # Before the 3D refresh, so the panel repaints once with the new build rather
            # than once against the old step order and again against the new one.
            self._sync_assembly_range()
        self._schedule_3d_refresh()
        # Marks itself stale and returns when the panel is shut, so a closed panel costs
        # nothing -- the guide it would need runs DRC and LVS to build.
        self._refresh_guide_panel()
        self._refresh_schematic_panel()

        self._refresh_title()
        self._refresh_undo_actions()
        # The Properties panel is told after this returns (``on_bus_changed``): the
        # document first, then what is selected in it, since a part deleted by this command
        # is no longer the selection.
        self._refresh_empty_hint()
        # The banner names the part about to be placed, and next_reference reads the
        # document to work that out -- so placing R4 has to move the banner on to R5.
        self._refresh_mode_banner()
        if entry is not None:
            face_set = self._face_set_said(entry)
            if face_set:
                self.statusBar().showMessage(f"{did(entry.description)} — {face_set}", 8000)
            else:
                self.statusBar().showMessage(did(entry.description), 6000)

    #: Commands after which a net's existing copper describes a board that no longer
    #: exists. Not a guess: the bus says exactly which command ran.
    _MOVING_COMMANDS = frozenset(
        {"component.move", "component.moveMany", "component.rotate", "component.mirror"}
    )

    def _track_moved_nets(self, document: PerfDocument, entry: HistoryEntry | None) -> None:
        """Remember which nets carry routing laid out for an older position.

        This cannot be detected by looking at the board afterwards, and that is worth
        knowing rather than working around. Move a part and the copper that ran to its
        old pin holes still joins the right pins of the right net: it is not floating, not
        stale, and removing any of it disconnects something. It is simply shaped for a
        board that is no longer there, and autoroute -- which only ever adds -- will lay
        more copper beside it.

        So instead of inferring, this listens. The bus says which command ran; a move, a
        rotate or a mirror marks that component's nets, and re-routing them clears the
        mark. Undo is deliberately not special-cased: an undone move still leaves the
        question of whether those nets want re-routing open.
        """
        if entry is None or entry.record.type not in self._MOVING_COMMANDS:
            return
        payload = entry.record.payload
        ids = {p.id for p in getattr(payload, "placements", ())} or {getattr(payload, "id", None)}
        refs = {c.ref for c in document.components if c.id in ids}
        self._nets_from_old_layout |= {
            net.id
            for net in document.nets
            if any(node.component_ref in refs for node in net.nodes)
        }

    def _on_hovered_hole(self, col: int, row: int) -> None:
        """The address under the pointer, always visible.

        The whole tool speaks hole addresses -- every DRC message, every guide step, every
        MCP argument -- and there was no way to tell which one the pointer was on except
        by counting along a ruler.

        Kept as well as shown, because Paste lands where the pointer is.
        """
        self._hovered_hole = HoleCoord(col, row)
        board = self.bus.document.board
        inside = 0 <= col < board.cols and 0 <= row < board.rows
        text = format_hole(HoleCoord(col, row), board) if inside else "—"
        printed = self._printed_name(col, row) if inside else None
        if printed is not None:
            # The address first, because it is what the guide and DRC say; then what the
            # board in hand has printed beside the hole, when that is not the address.
            text = t("{hole}, printed {printed}").format(hole=f"<b>{text}</b>", printed=printed)
        else:
            text = f"<b>{text}</b>"
        self.label_hole.setText(
            f'{theme.ink(t("hole"), "secondary")} {text}'
        )

    def _printed_name(self, col: int, row: int) -> str | None:
        """What a board that prints its OWN numbering calls this hole -- ``A·G`` for AA7 on
        one printing A..Z and then A..P again -- or None when the board prints the addresses,
        or nothing. Its numbering whether or not the hole is marked, which is what somebody
        counting from the nearest mark arrives at."""
        labels = self.bus.document.board.labels
        if labels is None or labels.use_as_addresses or (labels.columns is None and labels.rows is None):
            return None
        across = legend_label("columns", col, labels) or "–"
        down = legend_label("rows", row, labels) or "–"
        return f"{across}·{down}"

    def _refresh_status(self) -> None:
        # The ruler is suppressed on a board that prints its own addresses on the side in
        # view, so the toggle for it is greyed out rather than left as a control that
        # visibly does nothing. Refreshed here because both things that change the answer
        # -- flipping the board and editing the board setup -- already come through.
        if hasattr(self, "act_rulers"):
            readable = self.scene.legend_is_readable()
            self.act_rulers.setEnabled(not readable)
            self.act_rulers.setToolTip(
                t("This board prints its own addresses, so the editor's ruler would repeat them.")
                if readable
                else t("Column letters and row numbers along the edges of the view.")
            )

        # Cutting a track is meaningless on a board that has none, and the board type can
        # change under an open window through Board Setup -- so the tool is greyed out
        # here rather than refusing the click later.
        if hasattr(self, "act_cut"):
            strips = is_stripboard(self.bus.document.board)
            self.act_cut.setEnabled(strips)
            # Both branches, as the ruler toggle above does: a board switched TO stripboard
            # under an open window kept the "only stripboard" explanation on a tool that
            # now worked.
            self.act_cut.setToolTip(
                self.CUT_TOOLTIP
                if strips
                else t("Only stripboard has tracks to cut. Board ▸ Design the Board ▸ Kind.")
            )

        # How the perfboard router chooses and lays its copper means nothing to the planner of
        # a board that joins its own holes, which cuts and links or fits jumpers -- and the
        # three settings said "applies to the next route" there and applied to nothing.
        # Except the grid setting on a breadboard, whose planner lays its jumpers straight or
        # along the grid by it; a stripboard's links run across the strips either way.
        if hasattr(self, "wire_shape_menu"):
            joined = board_joins_holes(self.bus.document.board)
            jumpers = has_breadboard_pattern(self.bus.document.board)
            own_planner = t(
                "This board is wired by its own planner — cuts and links on stripboard, "
                "jumpers on a breadboard — so this does not apply to it."
            )
            for key, menu in (("style", self.style_menu), ("crossing", self.crossing_menu)):
                menu.menuAction().setEnabled(not joined)
                menu.menuAction().setToolTip(own_planner if joined else self._style_menu_tips[key])
            self.wire_shape_menu.menuAction().setEnabled(not joined or jumpers)
            two_faced = has_component_side_copper(self.bus.document.board)
            self.act_both_faces.setEnabled(two_faced)
            self.act_both_faces.setToolTip(
                self._both_faces_tip
                if two_faced
                else t("This board has no copper on the component side.")
            )
            self.wire_shape_menu.menuAction().setToolTip(
                t(
                    "On a breadboard this shapes the jumpers: straight from clip to clip, "
                    "at most one L-bend, or multi-bend along rows and columns around parts."
                )
                if jumpers
                else own_planner
                if joined
                else self._wire_shape_tip
            )

        # A breadboard takes a wire pushed in from above and nothing else: solder, a lead
        # bent along the underside and bare wire on the solder side are not-on-breadboard
        # errors before they are drawn, so those tools are greyed out rather than allowed.
        if hasattr(self, "act_layout_to_solderable"):
            self.act_layout_to_solderable.setEnabled(is_breadboard(self.bus.document.board))
        if hasattr(self, "act_draw"):
            plastic = is_breadboard(self.bus.document.board)
            for kind, action in self.act_draw.items():
                usable = not plastic or kind in BREADBOARD_CONDUCTOR_KINDS
                action.setEnabled(usable)
                action.setToolTip(
                    self._draw_tips[kind]
                    if usable
                    else t("Nothing is soldered on a breadboard: use a jumper or an insulated wire.")
                )
        # Nothing is ever on a breadboard's far face -- underneath is the adhesive backing --
        # so the face switch goes from the corner as the solder tools go from the rail. The
        # setting it shows is left as it is, for the next board with two faces.
        if hasattr(self, "face_switch"):
            # The pill decides, as it does for a narrow view (``when_narrow`` above).
            self.board_view_tools.place()

        # The two 3D-only items do nothing until the panel has been opened, and a menu
        # item that silently does nothing is worse than one that is visibly unavailable
        # -- the ruler toggle above is greyed out for exactly this reason.
        if hasattr(self, "act_reset_3d"):
            live = self._3d_is_live()
            self.act_reset_3d.setEnabled(live)
            self.act_exploded.setEnabled(live)

        self._refresh_problems_bar()

    def _refresh_problems_bar(self) -> None:
        """The drawer's one line: the count, what is left to wire, whether the copper
        matches the circuit, and the side and board.

        Counted by the rules the step bar uses (``workflow_steps``). A pin not wired yet is
        work left, not a problem, while there is wiring left to do (``_work_left``); and an
        open is only the wiring not being finished until the wiring is, as a short is on
        stripboard. Red for every open put an alarm on the bar the moment a placement
        landed, over a board nobody had done anything wrong to yet.
        """
        waiting = self._work_left()
        erc_shown = self._erc_shown()
        erc_errors = sum(1 for f in erc_shown if f.severity == "error")
        erc_warns = len(erc_shown) - erc_errors
        drc_errors = sum(1 for v in self._last_violations if v.severity == "error")
        # A gap the guide checks at the bench is not wrong, so it is counted apart rather
        # than in the badge: ne555-astable, a shipped example, opened on "Problems 1".
        bench = sum(1 for v in self._last_violations if is_bench_check(v))
        drc_warns = sum(
            1 for v in self._last_violations
            if v.severity == "warning" and v.rule not in waiting and not is_bench_check(v)
        )
        lvs_wrong = 0
        stray = 0
        matched: int | None = None
        nets = 0
        if self._last_lvs is not None:
            s = self._last_lvs.summary
            stray = stray_copper(self._last_lvs)
            lvs_wrong = (0 if "open" in waiting else s.opens) + (
                0 if "short" in waiting else s.shorts
            )
            nets = s.schematic_nets
            if self.bus.document.components:
                matched = s.matched_nets
        self.problems_bar.set_counts(
            errors=erc_errors + drc_errors + lvs_wrong,
            warnings=erc_warns + drc_warns + stray,
            to_wire=summarize(self._last_ratsnest).links,
            matched=matched,
            nets=nets,
            to_check=bench,
            to_review=len(
                {cid for note in self._last_wiring for cid in note.conductor_ids}
            ),
            off_face=len(self._off_face_notes()),
        )
        size = _board_size_name(self.bus.document.board)
        side = t("component side") if self.side == "top" else f'{t("solder side")} ({t("mirrored")})'
        if self._system_in_front():
            system_doc = self.bus.system_document
            boards = counted(len(board_ids(system_doc)), t("{count} board"), t("{count} boards"))
            cables = counted(len(system_doc.cables), t("{count} cable"), t("{count} cables"))
            # Said, never counted as a problem: the row is where this view puts the boards,
            # not where they will be (system.cable_span_mm).
            short = [
                t("{ref} is {length} mm; its ends are {span} mm apart in this row").format(
                    ref=cable.ref, length=f"{cable.length_mm:g}", span=f"{span:.0f}"
                )
                for cable, span in cables_short_in_row(system_doc, self.lookup)
            ]
            self.problems_bar.set_where("  ·  ".join([boards, cables, *short]))
            return
        self.problems_bar.set_where(f"{side}  ·  {size}")

    def on_move_committed(self, results: list[DispatchResult]) -> None:
        """Failures never emit from the bus (see command.py), so they are handled here
        rather than in ``on_bus_changed``: repaint from the (unchanged) document -- the
        only "snap back" this app has -- and surface *why* in the status bar instead of
        pretending the drag never happened.
        """
        failed = [r for r in results if not r.ok]
        if not failed:
            if self.scene.last_move_on_a_dead_hole and results:
                # As a placement there says it (``on_scene_clicked``): the board is legal,
                # DRC calls it an error, and "Done" alone would be the last word on it.
                self.statusBar().showMessage(
                    f"{did(results[-1].description)}  ·  {t('a pin has no pad there — see Problems')}",
                    8000,
                )
            return
        self.scene.set_document(self.bus.document)
        message = "; ".join(t("Move refused: {reason}").format(reason=refused(r)) for r in failed)
        self.statusBar().showMessage(message)

    # -- DRC / LVS dock ----------------------------------------------------

    #: LVS issue kinds that mean the board is wired differently from the schematic, as
    # -- nets dock ----------------------------------------------------------

    def _refresh_nets_panel(self, nets: tuple[NetRatsnest, ...]) -> None:
        tree = self.nets_tree
        # Selection is restored by net id, not by row: the rows are rebuilt after every
        # command, and a user who selected GND to watch it get routed should still have GND
        # selected afterwards. Expansion is kept for the same reason -- a net opened to
        # take a pin off it must not close again the moment the pin is taken off.
        previously = set(self._selected_net_ids())
        expanded = self._expanded_net_ids()
        nodes_by_net = {net.id: net.nodes for net in self.bus.document.nets}
        needle = _folded(self.nets_filter.text().strip())
        tree.blockSignals(True)
        tree.clear()
        for entry in nets:
            if needle and not self._net_matches(entry, nodes_by_net.get(entry.net_id, ()), needle):
                continue
            remaining = len(entry.links)
            # "done" only when there is a board to be done ON. A net whose pins are in the
            # design and not on the board has nothing left to route because it has nothing
            # placed, and it used to say "done" beside every net of a circuit freshly drawn.
            # Coloured with it: "not placed" was drawn in the green of "done".
            if remaining:
                left, colour = str(remaining), theme.colour("warning" if entry.unresolved_pins else "secondary")
            elif entry.unresolved_pins:
                left, colour = t("not placed"), theme.colour("secondary")
            else:
                left, colour = t("done"), theme.colour("success")
            item = QTreeWidgetItem(
                [
                    entry.net_name,
                    net_class_word(entry.net_class),
                    str(len(entry.pin_holes) + len(entry.unresolved_pins)),
                    left,
                ]
            )
            item.setData(0, ROLE_NET_ID, entry.net_id)
            item.setForeground(3, QColor(colour))
            unresolved = {(p.component_ref, p.pin) for p in entry.unresolved_pins}
            if entry.unresolved_pins:
                pins = ", ".join(f"{p.component_ref}.{p.pin}" for p in entry.unresolved_pins)
                item.setToolTip(0, t("Not on the board: {pins}").format(pins=pins))
            # One child per pin the net claims. This is what makes the panel an editor
            # rather than a readout: a pin has to be visible to be selected, and it has
            # to be selectable to be taken off the net.
            for node in nodes_by_net.get(entry.net_id, ()):
                missing = (node.component_ref, node.pin) in unresolved
                pin_row = QTreeWidgetItem(
                    [
                        f"{node.component_ref}.{node.pin}",
                        "",
                        "",
                        t("not on the board") if missing else "",
                    ]
                )
                pin_row.setData(0, ROLE_NET_ID, entry.net_id)
                pin_row.setData(0, ROLE_PIN, (node.component_ref, node.pin))
                pin_row.setForeground(0, QColor(theme.colour("warning" if missing else "secondary")))
                if missing:
                    pin_row.setForeground(3, QColor(theme.colour("warning")))
                item.addChild(pin_row)
            tree.addTopLevelItem(item)
            item.setExpanded(entry.net_id in expanded)
            if entry.net_id in previously:
                item.setSelected(True)
        tree.blockSignals(False)
        self._refresh_net_actions()

    @staticmethod
    def _net_matches(entry: NetRatsnest, nodes: tuple[NetNode, ...], needle: str) -> bool:
        """Whether a net answers the filter box.

        Matched against the pins as well as the name, because half the time the question
        is "what is U1 pin 3 on" rather than "where is GND" -- and the pin rows are right
        there under the net now.
        """
        # The class in both languages: "toprak" finds GND as "ground" does.
        haystack = " ".join(
            [
                entry.net_name,
                entry.net_class,
                net_class_word(entry.net_class),
                *(f"{n.component_ref}.{n.pin}" for n in nodes),
            ]
        )
        haystack = _folded(haystack)
        return needle in haystack

    def _selected_net_ids(self) -> tuple[NetId, ...]:
        """The nets picked in the panel, deduplicated -- a net row and two of its pin rows
        are one net selected, not three."""
        ids = [
            item.data(0, ROLE_NET_ID)
            for item in self.nets_tree.selectedItems()
            if item.data(0, ROLE_NET_ID)
        ]
        return tuple(dict.fromkeys(ids))

    def _expanded_net_ids(self) -> set[str]:
        tree = self.nets_tree
        return {
            item.data(0, ROLE_NET_ID)
            for index in range(tree.topLevelItemCount())
            if (item := tree.topLevelItem(index)) is not None and item.isExpanded()
        }

    def _selected_pins(self) -> tuple[tuple[NetId, str, str], ...]:
        """(net id, component ref, pin) for every pin row selected in the panel."""
        picked: list[tuple[NetId, str, str]] = []
        for item in self.nets_tree.selectedItems():
            pin = item.data(0, ROLE_PIN)
            net_id = item.data(0, ROLE_NET_ID)
            if pin and net_id:
                picked.append((net_id, pin[0], pin[1]))
        return tuple(picked)

    def _refresh_net_actions(self) -> None:
        """The net actions need a net picked; the finish action needs a session running."""
        has_net = len(self._selected_net_ids()) == 1
        for action in self.net_actions:
            action.setEnabled(has_net)
        self.act_disconnect_pins.setEnabled(bool(self._selected_pins()))
        self.act_finish_pins.setEnabled(self.scene.armed_net_id is not None)

    def _on_net_selection_changed(self) -> None:
        net_ids = self._selected_net_ids()
        # Picked in the panel: Properties shows the net. The board's selection lighting
        # its nets here is done with the panel's signals blocked, so it does not land here.
        self._selection_from = "nets"
        if net_ids and self.scene.selectedItems():
            # And the board's selection is put down. It stayed, out of sight behind the
            # net Properties was showing, and Delete took IT: a run picked a minute before,
            # while the person was looking at THRESH.
            self._putting_board_selection_down = True
            try:
                self.scene.clearSelection()
            finally:
                self._putting_board_selection_down = False
        self._refresh_properties()
        self.scene.set_highlighted_nets(net_ids)
        self._sync_schematic_highlight()
        if self._net_spotlight:
            self._schedule_3d_refresh()
        self._refresh_net_actions()
        if not net_ids:
            return
        holes = [
            hole
            for entry in self._last_ratsnest
            if entry.net_id in set(net_ids)
            for hole in entry.pin_holes
        ]
        if holes:
            self.view.reveal_holes(holes, self.bus.document.board, self.side)

    def _on_net_double_clicked(self, item: QTreeWidgetItem, _column: int) -> None:
        net_id = item.data(0, ROLE_NET_ID)
        if net_id:
            self._route(only_net_ids=(net_id,))

    def _on_selection_nets_changed(self, net_ids: list[str]) -> None:
        """Selecting a part on the board highlights its nets in the dock too, so the two
        views never disagree about what is selected."""
        if getattr(self, "_putting_board_selection_down", False):
            # The panel's pick put the board's selection down; the panel keeps its net.
            return
        # The board's selection changed, so it is the one Properties describes now.
        self._selection_from = "board"
        wanted = set(net_ids)
        self.nets_tree.blockSignals(True)
        for index in range(self.nets_tree.topLevelItemCount()):
            item = self.nets_tree.topLevelItem(index)
            if item is not None:
                item.setSelected(item.data(0, ROLE_NET_ID) in wanted)
        self.nets_tree.blockSignals(False)
        self._refresh_selection_state()

    def _refresh_selection_state(self) -> None:
        """Describe the selection, and enable the actions that need one.

        And stand the bar over it (``_place_selection_bar``).

        Everything the selection says about a part was previously only in a tooltip: its
        address, orientation and whether it is locked. Those are exactly the values someone
        placing a part is trying to get right, so they belong on screen.
        """
        self._refresh_properties()
        self._place_selection_bar()
        components = self._selected_components()
        self._sync_schematic_highlight()
        selected_cids = self.scene.selected_conductor_ids()
        if len(selected_cids) == 1 and not components:
            from .view2d import describe_conductor_trace

            info = describe_conductor_trace(self.bus.document, self.lookup, selected_cids[0])
            if info is not None:
                net_name, start_label, end_label, length_mm = info
                if net_name:
                    self.statusBar().showMessage(
                        t("Wire: {net} · {start} → {end} · {length:.0f} mm").format(
                            net=net_name, start=start_label, end=end_label, length=length_mm
                        ),
                        6000,
                    )
                else:
                    self.statusBar().showMessage(
                        t("Wire: {start} → {end} · {length:.0f} mm").format(
                            start=start_label, end=end_label, length=length_mm
                        ),
                        6000,
                    )
        self._show_selection_in_3d()
        if self._part_list_showing:
            self.part_list.show_selected(c.id for c in components)
        for action in self.selection_actions:
            action.setEnabled(bool(components))
        self._sync_side_action(components)
        # Turning and flipping also mean the part about to be placed, while one is armed
        # (``on_rotate_selection``): greyed out with nothing selected, R did nothing to it.
        if self.scene.armed_footprint_id is not None:
            for action in (self.act_rotate_cw, self.act_rotate_ccw, self.act_mirror):
                action.setEnabled(True)
        self._refresh_shared_actions()
        # Properties edits ONE part: a reference is unique by definition, so a dialog over
        # three of them could only offer the value, and a field that silently overwrites
        # three values with one is not worth the two it destroys.
        self.act_properties.setEnabled(len(components) == 1)
        # One unlocked part: a locked one would be refused by the command, and the menu
        # says so in the tooltip rather than offering a dialog that ends in a refusal.
        only = components[0] if len(components) == 1 else None
        self.act_change_part.setEnabled(only is not None and not only.locked)
        self.act_change_part.setToolTip(
            t("{ref} is locked, and a new package would move its pins. Unlock it first "
              "(Toggle Lock).").format(ref=only.ref)
            if only is not None and only.locked
            else t(
                "Another package or another part from the library on the same holes: a "
                "3 mm LED for a 5 mm one, a resistor on a wider span. Its nets stay."
            )
        )

    def _refresh_shared_actions(self) -> None:
        """Copy, Duplicate and Delete, which the board and the sheet share."""
        # Copper on its own is a block worth copying: a length of rail, or the three traces
        # that make an input stage. Rotate and Mirror mean nothing without a part.
        copyable = bool(self._selected_components() or self.scene.selected_conductor_ids())
        # With the sheet in front they stay on, and say what to select when nothing is: a wire
        # or a port picked there is no part, and the window is not told of every one.
        sheet = hasattr(self, "schematic_view") and self.schematic_is_showing()
        self.act_copy.setEnabled(copyable or sheet)
        self.act_duplicate.setEnabled(copyable or sheet)
        # Delete too. A single bad route is the whole reason conductors are selectable,
        # and the menu item was greyed out for exactly that selection. And a label.
        deletable = copyable or bool(self.scene.selected_board_note_ids())
        self.act_delete.setEnabled(deletable)
        self.act_edit_delete.setEnabled(deletable or sheet)

    # -- running a planner without freezing the window ----------------------

    def _run_planner(
        self,
        label: str | Callable[[], str],
        work: Callable[[Callable[[], bool]], Any],
        stopped: str | None = None,
        aside: str | None = None,
    ) -> Any:
        """Run a planner off the UI thread, with a progress dialog that can cancel it.

        Auto-place takes about a second on eight parts and autoroute about a third of
        one, and both used to happen on the UI thread behind a wait cursor -- so the
        window stopped repainting, stopped moving, and looked hung for exactly as long as
        the useful work took.

        The dialog is indeterminate rather than a percentage, because neither planner can
        honestly report progress: annealing does a fixed number of moves but the answer
        can arrive at any of them, and the router's work depends on what it finds. A fake
        percentage bar would be a lie about something the user is watching closely.

        ``work`` is handed a ``should_stop`` predicate. Cancelling asks the planner to
        stop and return its best result so far rather than discarding it, which for the
        placer means a worse placement, never an invalid one.

        ``label`` may be a function, asked again while the work runs, for a run that goes
        through stages somebody would want named -- the board question tries one board
        after another, and "Trying your circuit on a 7 x 9 cm board" is what makes twenty
        seconds read as progress rather than as a hang. It is only ever READ here, on this
        thread; whatever the worker does to change its answer has to be a plain assignment.

        **THE CYCLIC COLLECTOR IS HELD OFF FOR THE DURATION, AND THAT IS NOT AN
        OPTIMISATION.** This is the one place in the application where Python runs on two
        threads at once: the planner allocates hard on the worker while this loop pumps Qt
        on the UI thread. Python's cyclic collector runs on whichever thread happens to
        trip the allocation threshold, so it runs on the PLANNER -- and it finalises
        whatever it finds, including PySide wrappers whose C++ objects the UI thread is at
        that instant painting with. The process does not raise; it dies.

        Measured, not feared. Forty rounds of "move a part, autoroute" crashed in roughly
        half of the runs, with ``faulthandler`` showing the worker inside a dataclass
        ``__init__`` marked *Garbage-collecting* and the main thread inside
        ``view2d.BoardScene`` painting. Three runs of the same forty with the collector off
        finished clean. It was never about the 3D view, or the router, or what was being
        routed -- only about two threads and one collector.

        Held off rather than tuned: refcounting still frees everything acyclic as it always
        did, only cycles wait, and they wait for the length of one route. ``gc.collect()``
        on the way out is what pays for it, once, on the thread that is allowed to.

        A placement may run in the planner's worker processes (``planner_pool``), and a
        Cancel reaches them as it reaches this thread's anneal: each hands back its best.
        Only workers that do not answer are ended, and then there is nothing to keep --
        ``stopped`` is what the status bar says then, and the caller gets None, which
        every caller already reads as a cancel.

        ``aside`` is a second way out, named: a link under the label that stops the run as
        Cancel does and leaves ``_planner_took_aside`` set, for a caller with somewhere else
        to go. The board question has one, Other Board -- somebody holding a stripboard sat
        through every perfboard trial before the dialog that had that button came up.
        """
        cancelled = False
        self._planner_took_aside = False

        def should_stop() -> bool:
            return cancelled

        def text() -> str:
            return label() if callable(label) else label

        def said(body: str, *, offered: bool = True) -> str:
            """The label as the dialog shows it: under it, when the caller has one and it
            is still on offer, the other way out by name (``aside``)."""
            if aside is None:
                return body
            lines = "<br>".join(escape(line) for line in body.split("\n"))
            # The palette's link colour is the theme's accent as text: Qt's own link blue
            # was all but invisible on the dark theme.
            link = f"<a href='aside'>{escape(aside)}</a>"
            return f"{lines}<br><br>{link}" if offered else lines

        shown = ""
        holder: dict[str, Any] = {}
        error: dict[str, BaseException] = {}

        class _Worker(QThread):
            def run(self) -> None:
                try:
                    holder["result"] = work(should_stop)
                except BaseException as exc:
                    error["exc"] = exc

        worker = _Worker(self)
        progress: QProgressDialog | None = None
        started = time.perf_counter()
        # Disabled rather than merely covered: the dialog only appears after the grace
        # period, and in that window a second Ctrl+R would otherwise re-enter this method
        # while a planner is already running against the same document.
        self.setEnabled(False)
        self._planner_running = True
        collecting = gc.isenabled()
        gc.disable()
        try:
            worker.start()
            while not worker.isFinished():
                QApplication.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)
                if progress is not None and not cancelled and text() != shown:
                    shown = text()
                    progress.setLabelText(said(shown))
                if progress is None and time.perf_counter() - started > self.PLANNER_GRACE_S:
                    # Only now, so a run that finishes quickly never flashes a dialog: a
                    # window that blinks is worse than one that pauses imperceptibly.
                    shown = text()
                    progress = PlannerCard(shown, t("Cancel"), 0, 0, self)
                    progress.setWindowTitle(t("Working"))
                    progress.setWindowModality(Qt.WindowModality.WindowModal)
                    progress.setMinimumDuration(0)
                    progress.setAutoClose(False)
                    progress.setAutoReset(False)
                    # Cancel is the only button, and a dialog's focused button is its default:
                    # drawn in the accent a primary action gets, and pressed by Enter. Esc
                    # still cancels; Enter, pressed to dismiss something else, no longer does.
                    for button in progress.findChildren(QPushButton):
                        button.setAutoDefault(False)
                        button.setDefault(False)
                    if aside is not None:
                        # A link rather than a second button: the dialog lays out its one
                        # button itself, and a link sits in the label it already has.
                        link = QLabel(progress)
                        link.setTextFormat(Qt.TextFormat.RichText)
                        link.setTextInteractionFlags(
                            Qt.TextInteractionFlag.LinksAccessibleByMouse
                            | Qt.TextInteractionFlag.LinksAccessibleByKeyboard
                        )
                        progress.setLabel(link)
                        progress.setLabelText(said(shown))

                        def on_aside(_href: str, dialog: QProgressDialog = progress) -> None:
                            nonlocal cancelled
                            cancelled = True
                            self._planner_took_aside = True
                            dialog.setLabelText(said(f"{text()}\n{t('Stopping…')}", offered=False))

                        link.linkActivated.connect(on_aside)

                    # The dialog is bound at definition rather than read out of the
                    # enclosing scope. It is created once and this closure is made
                    # immediately after, so the two are the same object either way -- but
                    # a closure over a name reassigned inside a loop is the shape of a
                    # real bug, and writing it the safe way costs nothing and takes the
                    # None-check with it.
                    def on_cancel(dialog: QProgressDialog = progress) -> None:
                        nonlocal cancelled
                        cancelled = True
                        dialog.setLabelText(
                            said(
                                f"{text()}\n{t('Stopping, and keeping the best found so far…')}",
                                offered=False,
                            )
                        )

                    progress.canceled.connect(on_cancel)
                    progress.show()
            worker.wait()
        finally:
            self._planner_running = False
            # Back on, and swept once, before anything else can allocate: the cycles of a
            # whole route are waiting, and the thread that collects them here is the only
            # thread there is.
            if collecting:
                gc.enable()
                gc.collect()
            if progress is not None:
                # Let go of Cancel first: QProgressDialog's closeEvent emits ``canceled``,
                # and every finished run's dialog said "Stopping, and keeping the best
                # found so far…" as it closed.
                progress.canceled.disconnect()
                progress.close()
            self.setEnabled(True)

        if isinstance(error.get("exc"), planner_pool.PlannerStopped):
            self.statusBar().showMessage(
                stopped or t("Cancelled before an arrangement was finished; the board is as it was."), 10000
            )
            return None
        if "exc" in error:
            raise error["exc"]
        return holder.get("result")

    #: How long a planner may run before a progress dialog appears. Long enough that
    #: anything interactive finishes first, short enough that a real wait is explained.
    PLANNER_GRACE_S = 0.35

    # -- placement ----------------------------------------------------------

    def on_autoplace(self) -> None:
        """Find arrangements, wire each one, and lay them out as cards over the board.

        Shown rather than applied, unlike autoroute. Routing adds copper to a board the
        user arranged; this MOVES the board they arranged, which is not a thing to do to
        someone without showing them the result first and what it bought -- and since
        0.26 it shows several, side by side, each looked at on the board itself before
        anything changes (``ui/arrangements.py``).

        THE SAME BOARD GETS THE SAME CARDS BACK AT ONCE. They are kept with the board they
        were found for (``placer.placement_inputs``), so cards put away -- Close, Escape, an
        Undo after Apply -- come back on the next press without seconds of searching for
        what was already found. Any edit to the board makes them miss, and the press then
        searches again.

        EVERY SEARCH STARTS FROM A NEW SEED. Annealing is a random walk and the outcome
        genuinely varies -- on the NE555 fixture the spread across seeds was 3 to 7
        insulated wires for the same circuit -- and the same seed on the same board is the
        same answer. Try Other Arrangements is the press that searches again on purpose,
        and adds what it finds to the cards.
        """
        if not self.bus.document.components:
            # Auto-place rearranges what is ON the board; a design waiting to go on it is
            # Place on the Board's, and "the board is empty" sent nobody there.
            self.statusBar().showMessage(
                counted(
                    len(self.bus.document.parts),
                    t(
                        "{count} part in the design is not on the board yet: Place on the "
                        "Board puts it there."
                    ),
                    t(
                        "{count} parts in the design are not on the board yet: Place on the "
                        "Board puts them there, arranged."
                    ),
                )
                if self.bus.document.parts
                else t("Nothing to place: the board is empty."),
                8000,
            )
            return
        held = self._arrangements
        if held is not None and held.key == placement_inputs(self.bus.document):
            self._show_arrangements(held)
            return
        found = self._find_arrangements(None)
        if found is not None:
            self._offer_arrangements(found)

    def on_try_another_arrangement(self) -> None:
        """Search again from the next seed and ADD what is found to the cards: a good
        arrangement from the first search is never lost to a worse second one. With no
        cards for this board yet, it is Rearrange."""
        held = self._arrangements
        if held is None or held.key != placement_inputs(self.bus.document):
            self._arrangements = None
            self.on_autoplace()
            return
        found = self._find_arrangements(held)
        if found is None:
            return
        if {id(a.plan) for a in found.alternatives.alternatives} == {
            id(a.plan) for a in held.alternatives.alternatives
        }:
            self.statusBar().showMessage(
                t("That search found nothing the cards do not already show."), 8000
            )
        self._offer_arrangements(found)

    def _find_arrangements(self, held: Offer | None) -> Offer | None:
        """One search, and every arrangement it offers wired as Auto-wire would wire it, so
        the cards compare what would be built; merged into ``held`` when there are cards
        already (``placer.merge_alternatives``), wiring only what they do not have. None
        when it was cancelled before anything was found. On a board whose copper is cut
        rather than laid -- stripboard, a breadboard -- the cards are compared by the placer
        alone, as Rearrange always was.

        The seed moves on by the search's restarts, not by one: each restart anneals from
        its own seed, so seed + 1 repeated three of the four anneals the last search ran."""
        document = self.bus.document
        options = PlacementOptions(seed=self._place_seed)
        self._place_seed += options.restarts
        wires_cards = not board_joins_holes(document.board)
        route_options = self._autoroute_options()
        styles = (
            ALL_ROUTING_STYLES
            if self._routing_style == "best"
            else (self._routing_style,)
        )
        # Both said here, on this thread; the worker only picks which one by assignment.
        searching = t("Trying arrangements…")
        stage = {"label": searching}

        def work(should_stop: Callable[[], bool]) -> Offer:
            mapper = planner_pool.mapper_for(should_stop)
            found = plan_placements(
                document, self.lookup, options, should_stop=should_stop, mapper=mapper
            )
            if held is not None:
                found = merge_alternatives(
                    held.alternatives, found, self.lookup, limit=MAX_ARRANGEMENTS
                )
            offer = Offer(
                placement_inputs(document),
                found,
                {} if held is None else dict(held.wiring),
            )
            todo = offer.unwired()
            if not wires_cards or not found.candidates or not todo:
                return offer
            stage["label"] = wiring
            wired = wire_alternatives(
                PlacementAlternatives(todo),
                self.lookup,
                route_options,
                styles,
                should_stop=should_stop,
                mapper=mapper,
            )
            wiring_of = dict(offer.wiring)
            wiring_of.update((id(a.plan), w) for a, w in zip(todo, wired, strict=True))
            return Offer(offer.key, found, wiring_of)

        wiring = t("Wiring each arrangement the way Auto-wire would, to compare them…")
        offer: Offer | None = self._run_planner(lambda: stage["label"], work)
        return offer

    def _offer_arrangements(self, offer: Offer) -> None:
        """Cards when there is something to choose between; when the board as it is is all
        the search found, a sentence saying so -- a strip with one card is not a choice."""
        if not offer.candidates:
            # Kept on the status line rather than timed out: it is the whole answer to seconds
            # of work, and one that vanished while somebody looked back at the board read
            # exactly like the button doing nothing.
            self.statusBar().showMessage(
                f"{say(describe_placement(offer.baseline[0].plan))}  "
                + t("Pressing Rearrange again tries another arrangement."),
                0,
            )
            return
        self._arrangements = offer
        self._show_arrangements(offer)

    def _shown_for(
        self, alternative: PlacementAlternative, wired: WiredAlternative | None
    ) -> PerfDocument:
        """The board a card shows: with the copper it would get where Apply lays that
        copper, and the parts alone where Apply only moves them -- so the preview is never
        of wiring the board will not have."""
        if wired is not None and isinstance(wired.commit, RearrangePayload):
            return wired.document
        return alternative.plan.document

    def _show_arrangements(self, offer: Offer) -> None:
        wires_cards = not board_joins_holes(self.bus.document.board)
        cards = []
        number = 0
        for alternative, wired in offer.entries:
            if alternative.is_baseline:
                title = t("Your board")
                detail = ""
            else:
                number += 1
                title = t("Arrangement {number}").format(number=number)
                detail = "\n".join(
                    say(line)
                    for line in summarize_placement(
                        alternative.plan, limit=10, board=self.bus.document.board
                    )
                )
            shown = (
                self.bus.document
                if alternative.is_baseline
                else self._shown_for(alternative, wired)
            )
            cards.append(
                Card(
                    title=title,
                    recommended=alternative.rank == 1,
                    is_baseline=alternative.is_baseline,
                    picture=render_board(shown, self.lookup, PICTURE_SIZE),
                    lines=card_lines(alternative, wired, wires_cards=wires_cards),
                    detail=detail,
                )
            )
        self.arrangement_strip.set_cards(cards)
        self.arrangement_strip.show()
        self.show_board()
        # The recommended card in front: the board as it is when nothing found beats it,
        # and then the banner says exactly that.
        best = next(
            (index for index, (alt, _wired) in enumerate(offer.entries) if alt.rank == 1), 0
        )
        self._on_arrangement_picked(best)

    def _on_arrangement_picked(self, index: int) -> None:
        """Show card ``index`` on the board, and say in the banner what is on it."""
        offer = self._arrangements
        if offer is None or not 0 <= index < len(offer.entries):
            return
        alternative, wired = offer.entries[index]
        if alternative.is_baseline:
            self._leave_arrangement_preview()
            banner = (
                t("Nothing found is cheaper to build than the board as it is. Click an "
                  "arrangement to see it here anyway.")
                if alternative.rank == 1
                else t("This is the board as it is. Click an arrangement to see it here.")
            )
            self.arrangement_strip.set_current(index, banner, can_apply=False)
            return
        self._preview_arrangement(self._shown_for(alternative, wired))
        title = self.arrangement_strip.cards[index].title.text()
        copper = bool(self.bus.document.conductors)
        rewires = wired is not None and isinstance(wired.commit, RearrangePayload)
        can_apply = rewires or not copper or board_joins_holes(self.bus.document.board)
        if rewires:
            banner = t(
                "{name} is on the board below; nothing has changed yet. Apply moves the "
                "parts and replaces the wiring with this."
            )
        elif not can_apply:
            banner = t(
                "{name} is on the board below; nothing has changed yet. It was not wired "
                "before the search stopped, so it cannot replace the board's wiring."
            )
        elif wired is not None:
            banner = t(
                "{name} is on the board below; nothing has changed yet. Only the parts "
                "move: Auto-wire lays the wiring the card counts."
            )
        else:
            banner = t("{name} is on the board below; nothing has changed yet.")
        self.arrangement_strip.set_current(
            index, banner.format(name=title), can_apply=can_apply
        )

    def _preview_arrangement(self, document: PerfDocument) -> None:
        """The board shows ``document`` and takes no edits until it is put back: a click on
        an arrangement the board does not have would be an edit to a board that is not
        there. Nothing is dispatched, so nothing is on the undo stack."""
        if self.scene.in_a_mode:
            self.scene.leave_mode()
        self.scene.clearSelection()
        self.scene.set_document(document)
        self.scene.set_violations(())
        self.scene.set_finding_notes({}, {})
        self.view.setInteractive(False)
        self.view.set_preview_frame(QColor(theme.ACTIVE.accent))
        self._arrangement_previewing = True

    def _leave_arrangement_preview(self, redraw: bool = True) -> None:
        """The board as it is, back on the board. ``redraw`` False when the caller is about
        to draw it anyway (a change on the bus)."""
        if not self._arrangement_previewing:
            return
        self._arrangement_previewing = False
        self.view.setInteractive(True)
        self.view.set_preview_frame(None)
        if redraw:
            self.scene.set_document(self.bus.document)
            self.scene.set_violations(self._last_violations)
            self.scene.set_finding_notes(*self._finding_notes(self._last_violations))

    def close_arrangements(self) -> None:
        """Put the cards away, keeping them: Rearrange on the same board brings them back."""
        self._leave_arrangement_preview()
        self.arrangement_strip.hide()

    def _arrangements_follow_the_board(self) -> None:
        """A change on the bus: the board below is the bus's again, and the cards go away
        when the board is no longer the one they were found for."""
        if self._arrangement_previewing:
            self._leave_arrangement_preview(redraw=False)
        held = self._arrangements
        if held is not None and held.key != placement_inputs(self.bus.document):
            self.arrangement_strip.hide()
        elif not self.arrangement_strip.isHidden() and held is not None:
            self._on_arrangement_picked(0)

    def on_apply_arrangement(self) -> None:
        """Make the arrangement on the board the board: one command, one undo step. On a
        wired board that replaces every conductor, hand-laid ones too, so it asks first."""
        offer = self._arrangements
        index = self.arrangement_strip.current
        if offer is None or not 0 <= index < len(offer.entries):
            return
        alternative, wired = offer.entries[index]
        commit = wired.commit if wired is not None else alternative.move_payload()
        if commit is None:
            return
        rewires = isinstance(commit, RearrangePayload)
        if rewires:
            assert wired is not None
            laid = wiring_line(wired)
            if not self._confirm(
                t("Replace the wiring?"),
                counted(
                    len(self.bus.document.conductors),
                    t(
                        "The {count} conductor on the board, hand-laid or not, is replaced by "
                        "the {laid} this arrangement was wired with. Undo brings it back."
                    ),
                    t(
                        "All {count} conductors on the board, hand-laid ones included, are "
                        "replaced by the {laid} this arrangement was wired with. Undo brings "
                        "them back."
                    ),
                    laid=laid,
                ),
                t("Replace the Wiring"),
            ):
                return
        self.close_arrangements()
        result = self.bus.dispatch(
            "component.rearrange" if rewires else "component.moveMany", commit
        )
        if not result.ok:
            QMessageBox.warning(self, t("Placement refused"), refused(result))
            return
        said = say(describe_placement(alternative.plan))
        if rewires and wired is not None:
            said += "  ·  " + t("wired again: {wiring}").format(wiring=wiring_line(wired))
        stale = len(stale_conductor_ids(self.bus.document, self.lookup))
        if stale:
            said += "  ·  " + counted(
                stale,
                t("{count} conductor is now out of date; Ctrl+R clears and rewires it"),
                t("{count} conductors are now out of date; Ctrl+R clears and rewires them"),
            )
        self.notify(
            said,
            kind="success",
            action_label=_plain(t("&Undo")),
            action=self._undo_from_toast(),
            status_ms=0,
        )

    # -- routing ------------------------------------------------------------

    def on_autoroute_all(self) -> None:
        self._route(only_net_ids=None)

    def on_route_selection(self) -> None:
        """Route the nets of whatever is selected -- in the dock, or on the board."""
        net_ids = self._selected_net_ids()
        if not net_ids:
            selected_refs = {
                item.comp.ref
                for item in self.scene.component_items.values()
                if item.isSelected()
            }
            net_ids = tuple(
                net.id
                for net in self.bus.document.nets
                if any(node.component_ref in selected_refs for node in net.nodes)
            )
        if not net_ids:
            self.statusBar().showMessage(t("Select a net in the Nets panel, or a part on "
                                           "the board, then auto-wire."), 6000
            )
            return
        self._route(only_net_ids=net_ids)

    def on_routing_style(self, style: str) -> None:
        """Choose which primitive the router reaches for first.

        Only recorded here; it takes effect on the next route. Re-routing the whole board
        the moment a menu item is ticked would discard work the user has not asked to
        lose -- and Route > Re-route Everything is right there for when they do.
        """
        self._routing_style = cast("StylePreference", style)
        for name, action in self.act_style.items():
            action.setChecked(name == style)
        self.statusBar().showMessage(
            f"{t("Wiring style")}: {self.act_style[style].text().replace('&', '')}"
            f" — {t("applies the next time you auto-wire")}",
            8000,
        )
        # The step card offers every style only while the board's style is one of them.
        self._refresh_workflow()

    def on_crossing_policy(self, policy: str) -> None:
        """Choose what a trace does where it may not cross. Like the style, it is recorded
        here and applies to the next route."""
        self._crossing_policy = cast("CrossingPolicy", policy)
        for name, action in self.act_crossing.items():
            action.setChecked(name == policy)
        self.statusBar().showMessage(
            f"{t("When a trace must cross")}: {self.act_crossing[policy].text().replace('&', '')}"
            f" — {t("applies the next time you auto-wire")}",
            8000,
        )
        self._refresh_workflow()

    def on_wire_path(self, shape: WirePath) -> None:
        """Choose how auto-wire shapes wires (straight, max 1 L-bend, or multi-bend grid)."""
        self._wire_path = shape
        for name, action in self.act_wire_shape.items():
            action.setChecked(name == shape)
        label = bare(self.act_wire_shape[shape].text())
        self.statusBar().showMessage(
            f"{t('Wire shape')}: {label} — {t('applies the next time you auto-wire')}",
            8000,
        )
        self._refresh_workflow()

    def _set_wire_path_str(self, shape: str) -> None:
        if shape == "straight":
            self.on_wire_path("straight")
        elif shape == "l-bend":
            self.on_wire_path("l-bend")
        elif shape == "grid":
            self.on_wire_path("grid")

    def _current_wiring_prefs(self) -> WiringPrefs:
        """Snapshot of live wiring/soldering preferences and repeatable action states."""
        doc = self.bus.document
        joined = board_joins_holes(doc.board)
        jumpers = has_breadboard_pattern(doc.board)
        two_faced = has_component_side_copper(doc.board)
        has_parts = bool(doc.components or doc.parts)
        has_nets = bool(doc.nets)
        has_wiring = bool(doc.conductors)
        if hasattr(self, "act_quick_autoplace"):
            self.act_quick_autoplace.setEnabled(has_parts)
        if hasattr(self, "act_quick_autoroute"):
            self.act_quick_autoroute.setEnabled(has_parts and has_nets)
        crossing_short: dict[str, str] = {
            "hop": t("Short jumper hop"),
            "wire": t("One insulated wire"),
            "refuse": t("Traces only"),
        }
        shape_short: dict[str, str] = {
            "straight": t("Straight"),
            "l-bend": t("Single L-bend"),
            "grid": t("Along the grid"),
        }
        return WiringPrefs(
            style=self._routing_style,
            styles=tuple((k, _plain(a.text())) for k, a in self.act_style.items()),
            crossing=self._crossing_policy,
            crossings=tuple(
                (k, crossing_short.get(k, _plain(a.text()))) for k, a in self.act_crossing.items()
            ),
            wire_path=self._wire_path,
            wire_paths=tuple(
                (k, shape_short.get(k, _plain(a.text()))) for k, a in self.act_wire_shape.items()
            ),
            both_faces=self._both_faces,
            style_enabled=not joined,
            wire_path_enabled=not joined or jumpers,
            both_faces_enabled=two_faced,
            can_autoplace=has_parts,
            can_autowire=has_parts and has_nets,
            has_wiring=has_wiring,
        )

    def on_quick_autoplace(self) -> None:
        """Repeatable one-click Auto-Place: place unplaced parts, or rearrange placed ones."""
        doc = self.bus.document
        if doc.parts:
            self.act_sch_place.trigger()
        elif doc.components:
            self.on_autoplace()

    def on_quick_autowire(self) -> None:
        """Repeatable one-click Auto-Wire: wire missing links, or redo all wiring immediately."""
        doc = self.bus.document
        if not doc.nets:
            return
        if not doc.conductors or summarize(self._last_ratsnest).links > 0:
            self.on_autoroute_all()
        else:
            self.on_reroute(None, asked=True)

    def on_straighten_wires(self, conductor_ids: Sequence[str] | None = None) -> int:
        """Straighten bent wires on the current board in one undo step. Returns count straightened."""
        plan = plan_straighten_wires(self.bus.document, self.lookup, conductor_ids)
        if plan.is_empty:
            self.statusBar().showMessage(t("No bent wires to straighten on this board."), 5000)
            return 0
        outcome = self.bus.dispatch("conductor.replace", plan.payload)
        if not outcome.ok:
            self.statusBar().showMessage(say(outcome.message), 8000)
            return 0
        msg = counted(
            len(plan.straightened),
            t("Straightened {count} wire ({bends} bends removed)."),
            t("Straightened {count} wires ({bends} bends removed)."),
            bends=plan.bends_removed,
        )
        if plan.upgraded_to_insulated:
            msg += " " + counted(
                len(plan.upgraded_to_insulated),
                t("{count} bare wire upgraded to insulated to avoid a crossing."),
                t("{count} bare wires upgraded to insulated to avoid crossings."),
            )
        self.statusBar().showMessage(msg, 8000)
        return len(plan.straightened)

    def on_bom_summary(self, *, tab: int = 0) -> None:
        """Open (or raise and refresh) the modeless Interactive BOM & Wire Summary dialog."""
        if self._bom_dialog is None:
            self._bom_dialog = BomSummaryDialog(
                self,
                self.lookup,
                on_select_refs=self._bom_select_refs,
                on_select_conductors=self._bom_select_conductors,
                on_straighten=self.on_straighten_wires,
                on_export_csv=self._bom_export_csv,
                on_status=lambda message: self.statusBar().showMessage(message, 5000),
                on_select_net=self._select_net,
            )
        self._bom_dialog.refresh(self.bus.document, self.bus.system_document)
        self._bom_dialog.open_tab(tab)
        self._bom_dialog.show()
        self._bom_dialog.raise_()
        self._bom_dialog.activateWindow()

    def on_simulate(self) -> None:
        """Switch the board on, in a window beside this one (``ui/simpanel.py``)."""
        from .simpanel import SimulationWindow

        if self._simulation_window is None:

            def _select_refs(refs: tuple[str, ...]) -> None:
                self.scene.clearSelection()
                for item in self.scene.component_items.values():
                    if item.comp.ref in refs:
                        item.setSelected(True)

            self._simulation_window = SimulationWindow(
                self,
                self.lookup,
                on_select_refs=_select_refs,
                on_select_net=self._select_net,
                busy=lambda: self._planner_running,
                on_add_battery=self._add_battery_to_design,
                own_file=lambda: self.current_path,
            )
        window = self._simulation_window
        window.refresh(self.bus.system_document, self.bus.document, self._board_file)
        window.show()
        window.raise_()
        window.activateWindow()

    def _add_battery_to_design(self) -> None:
        """A battery on the sheet, for a circuit the simulator found nothing to run from.

        Three AA cells and not a 9 V one: a 5 V chip takes 4.5 V and is burnt by 9, and an
        LED behind its resistor lights from either. Put down and not wired: which end of the
        circuit is its plus is the one thing only whoever drew it knows."""
        part = catalog_part("battery-aa-holder")
        assert part is not None
        document = self.bus.system_document
        ref = next_reference(document, part.footprint_id, part.reference_prefix)
        result = self.bus.dispatch(
            "part.add",
            AddPartPayload(
                ref=ref, footprint_id=part.footprint_id, value="3xAA 4.5V",
                pin_names=part.pin_names, pin_roles=part.pin_roles, symbol=part.symbol,
            ),
        )
        if not result.ok:
            self.statusBar().showMessage(refused(result), 8000)
            return
        self.show_schematic()
        self._on_schematic_part_clicked(ref)
        self.activateWindow()
        self.statusBar().showMessage(
            t(
                "{ref} is on the sheet. Click its +, then the pin it feeds; then the same "
                "for its −."
            ).format(ref=ref),
            0,
        )

    def on_board_analytics(self) -> None:
        self.flush_pending_checks()
        self.on_bom_summary(tab=2)

    def _make_zoom_button(
        self,
        set_pct: Callable[[float], None],
        fit_fn: Callable[[], None],
    ) -> QToolButton:
        button = QToolButton()
        button.setObjectName("zoomPercent")
        button.setText("100%")
        button.setAutoRaise(True)
        button.setToolTip(t("Current zoom level. Click for presets or Fit."))
        menu = QMenu(button)
        for pct in (50, 75, 100, 150, 200, 300):
            act = menu.addAction(f"{pct}%")
            act.triggered.connect(lambda _c=False, p=float(pct): set_pct(p))
        menu.addSeparator()
        act_fit = menu.addAction(t("Fit"))
        act_fit.triggered.connect(lambda _c=False: fit_fn())
        button.setMenu(menu)
        button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        return button

    def on_history(self) -> None:
        if self._history_dialog is None:
            self._history_dialog = HistoryDialog(
                self, on_jump_to=self._jump_to_history_index
            )
        self._history_dialog.refresh(self.bus.history(), self.bus.redo_history())
        self._history_dialog.show()
        self._history_dialog.raise_()
        self._history_dialog.activateWindow()

    def _jump_to_history_index(self, target_depth: int) -> None:
        current = len(self.bus.history())
        if target_depth < current:
            for _ in range(current - target_depth):
                if not self.bus.can_undo():
                    break
                self.bus.undo()
        elif target_depth > current:
            for _ in range(target_depth - current):
                if not self.bus.can_redo():
                    break
                self.bus.redo()
        if self._history_dialog is not None and self._history_dialog.isVisible():
            self._history_dialog.refresh(self.bus.history(), self.bus.redo_history())

    def on_insert_snippet(self) -> None:
        dialog = SnippetsDialog(self, self._user_snippets)
        if _answer(dialog) != QDialog.DialogCode.Accepted:
            if dialog.user_snippets_modified():
                self._user_snippets = dialog.user_snippets()
                store_user_snippets(app_settings(), self._user_snippets)
            return
        if dialog.user_snippets_modified():
            self._user_snippets = dialog.user_snippets()
            store_user_snippets(app_settings(), self._user_snippets)
        snippet = dialog.chosen()
        if snippet is None:
            return
        # On the supply and the pins of the controller that is there, where there is one.
        document = self.bus.system_document
        payload = joined(document, self.lookup, plan_insert_snippet(document, snippet))
        result = self.bus.dispatch("snippet.insert", payload)
        if not result.ok:
            self.statusBar().showMessage(refused(result), 8000)
            return
        inserted_refs = [p.ref for p in payload.parts]
        self._refresh_schematic_panel()
        if inserted_refs:
            self.schematic_view.set_selection(inserted_refs)
            if self.board_is_showing():
                first_id = self._id_of(inserted_refs[0])
                if first_id is not None:
                    self.scene.arm_part(first_id)
                self.notify(
                    did(result.description),
                    action_label=t("Show on Schematic"),
                    action=self.show_schematic,
                )
            else:
                self._show_symbol_in_properties(inserted_refs[0])
                self.statusBar().showMessage(did(result.description), 6000)
        else:
            self.statusBar().showMessage(did(result.description), 6000)

    def on_save_snippet(self) -> None:
        refs: list[str] = []
        if self._is_in_front(self.dock_schematic) and self.schematic_view.selected_refs:
            refs = sorted(self.schematic_view.selected_refs)
        else:
            selected_ids = set(self.scene.selected_component_ids())
            refs = sorted(c.ref for c in self.bus.document.components if c.id in selected_ids)
        if not refs:
            self.statusBar().showMessage(
                t("Select one or more parts on the board or schematic first."), 6000
            )
            return
        dialog = SaveSnippetDialog(len(refs), self)
        if _answer(dialog) != QDialog.DialogCode.Accepted:
            return
        snippet = extract_snippet(
            self.bus.system_document,
            refs,
            name=dialog.block_name(),
            summary=dialog.block_summary(),
            category=dialog.block_category(),
            tags=dialog.block_tags(),
        )
        self._user_snippets.insert(0, snippet)
        store_user_snippets(app_settings(), self._user_snippets)
        self.statusBar().showMessage(
            t("Saved circuit block “{name}”.").format(name=snippet.name), 6000
        )

    def on_net_spotlight(self, on: bool) -> None:
        self._net_spotlight = on
        app_settings().setValue("view/netSpotlight", bool(on))
        self.scene.set_net_spotlight(on)
        self.schematic_view.set_net_spotlight(on)
        self._refresh_3d()

    def _is_2d_3d_split(self) -> bool:
        return (
            hasattr(self, "dock_board")
            and hasattr(self, "dock_3d")
            and not self.dock_board.isHidden()
            and not self.dock_3d.isHidden()
            and not self.dock_3d.isFloating()
            and self.dock_3d not in self.tabifiedDockWidgets(self.dock_board)
        )

    def _sync_split_2d_3d_action(self) -> None:
        action = getattr(self, "act_split_2d_3d", None)
        if action is None:
            return
        action.blockSignals(True)
        action.setChecked(self._is_2d_3d_split())
        action.blockSignals(False)

    def _split_views(self, left: QDockWidget, right: QDockWidget) -> None:
        """Split two view docks horizontally, keeping DRC below and Properties on the right."""
        views = (self.dock_board, self.dock_schematic, self.dock_3d, self.dock_guide)
        others = [dock for dock in views if dock not in (left, right)]
        self._arranging_docks = True
        try:
            for dock in views:
                dock.setFloating(False)
            for dock in (*views, self.dock_drc, self.dock_properties):
                self.removeDockWidget(dock)
            self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, left)
            self.splitDockWidget(left, self.dock_drc, Qt.Orientation.Vertical)
            self.splitDockWidget(left, right, Qt.Orientation.Horizontal)
            self.addDockWidget(
                Qt.DockWidgetArea.RightDockWidgetArea,
                self.dock_properties,
                Qt.Orientation.Horizontal,
            )
            self.dock_drc.show()
            self.dock_properties.show()
            for dock in others:
                dock.show()
                self.tabifyDockWidget(left, dock)
            left.show()
            right.show()
            left.raise_()
            right.raise_()
        finally:
            self._arranging_docks = False
        if self.isVisible() and (left is self.dock_3d or right is self.dock_3d):
            self._on_3d_visibility_changed(self.dock_3d.isVisible())
        self.resizeDocks([left, right], [500, 500], Qt.Orientation.Horizontal)
        self.resizeDocks([self.dock_properties], [PROPERTIES_WIDTH], Qt.Orientation.Horizontal)
        self.resizeDocks([self.dock_library], [240], Qt.Orientation.Horizontal)
        self.resizeDocks([left, self.dock_drc], [560, 140], Qt.Orientation.Vertical)
        self._sync_dock_titlebars()

    def on_toggle_split_2d_3d(self, on: bool) -> None:
        if on:
            self.on_workspace_layout("board-3d")
            return
        self._arranging_docks = True
        try:
            self.dock_3d.setFloating(False)
            self.removeDockWidget(self.dock_3d)
            self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.dock_3d)
            self.dock_3d.show()
            self.tabifyDockWidget(self.dock_board, self.dock_3d)
            self.dock_board.show()
            self.dock_board.raise_()
        finally:
            self._arranging_docks = False
        self._sync_dock_titlebars()
        self._sync_central_hint()
        self._sync_split_2d_3d_action()

    def on_workspace_layout(self, preset: str) -> None:
        if preset == "single":
            self.on_reset_layout()
            return
        if preset == "sch-board":
            self._split_views(self.dock_board, self.dock_schematic)
        elif preset == "board-3d":
            self._split_views(self.dock_board, self.dock_3d)
        elif preset == "bench":
            self._split_views(self.dock_guide, self.dock_3d)
        self._refresh_schematic_float_button()
        self._sync_central_hint()
        self._sync_split_2d_3d_action()

    def _bom_select_refs(self, refs: tuple[str, ...]) -> None:
        wanted = set(refs)
        ids = [c.id for c in self.bus.document.components if c.ref in wanted]
        if not ids:
            return
        self._raise_view(self.dock_board)
        self.scene.select_components(ids)

    def _bom_select_conductors(self, ids: tuple[str, ...]) -> None:
        if not ids:
            return
        self._raise_view(self.dock_board)
        self.scene.select_conductors(ids)

    def _bom_export_csv(self, kind: str, csv_text: str) -> None:
        title = t("Export BOM CSV") if kind == "bom" else t("Export Wire Cut List CSV")
        suffix = "bom" if kind == "bom" else "wires"
        chosen = self._ask_where_to_export(
            title,
            f"{self._export_stem()}-{suffix}.csv",
            t("CSV file (*.csv)"),
        )
        if chosen is None:
            return
        out = _ensure_suffix(chosen, ".csv")
        try:
            write_csv(out, csv_text)
        except OSError as err:
            QMessageBox.critical(
                self,
                t("Export failed"),
                t("Could not write {path}: {reason}").format(
                    path=out, reason=loadproblem.reason(err)
                ),
            )
            return
        self.statusBar().showMessage(t("Exported {path}").format(path=out), 8000)

    def on_both_faces(self, checked: bool) -> None:
        """Wire every net on both faces, or on the solder side. Applies to the next route."""
        self._both_faces = checked
        self.statusBar().showMessage(
            f"{_plain(self.act_both_faces.text())}: "
            f"{t('on') if checked else t('off')} — {t("applies the next time you auto-wire")}",
            8000,
        )
        self._refresh_workflow()

    def _autoroute_options(self, style: str | None = None) -> AutorouteOptions:
        """Options for a single planned route, in ``style`` when one is named (one net's
        Redo Wiring in a style of its own), else in the window's.

        Under "best" the sweep applies each style itself, so this hands it the UNSTYLED
        defaults -- picking one here would prime every variant with another's cost table.
        How a wire is laid and what a trace does at a crossing are not part of a style, so
        they go to the sweep as well, which keeps what it is handed for everything the style
        does not set.
        """
        base = RouterOptions(
            wire_path=self._wire_path,
            crossing_policy=self._crossing_policy,
            faces="both" if self._both_faces else "solder",
        )
        chosen = style or self._routing_style
        if chosen == "best":
            return AutorouteOptions(router=base)
        return AutorouteOptions(router=options_for_style(cast(RoutingStyle, chosen), base))

    def _sweep_styles(
        self,
        document: PerfDocument,
        options: AutorouteOptions,
        only_net_ids: tuple[NetId, ...] | None = None,
    ) -> BestAutoroute | None:
        """Wire ``document`` once in every style and keep the best (``plan_best_autoroute``),
        saying which style is being wired while it is: four styles one after another read
        as a hang under one label. The style is set on the worker thread by a plain
        assignment and only read here (``_run_planner``). Cancel stops between styles and
        keeps the best of those already wired; None if nothing was."""
        wiring: dict[str, tuple[str, int, int]] = {}
        style_names = dict(self.wiring_styles())

        def label() -> str:
            now = wiring.get("style")
            if now is None:
                return t("Wiring with every style…")
            style, number, total = now
            return t("Wiring in “{style}” ({number} of {total})…").format(
                style=style_names.get(style, style), number=number, total=total
            )

        best = self._run_planner(
            label,
            lambda should_stop: plan_best_autoroute(
                document,
                self.lookup,
                options,
                only_net_ids=only_net_ids,
                on_style=lambda style, number, total: wiring.__setitem__(
                    "style", (style, number, total)
                ),
                should_stop=should_stop,
            ),
        )
        return best if isinstance(best, BestAutoroute) else None

    def on_try_every_style(self) -> None:
        """The board's wiring planned again in every style, the best offered in place of it.

        Offered on the step card when the wiring has something worth a look, because the
        sweep is not the default: measured in the window it took 15 s on atmega328-relay
        to pick the 2.5 s Balanced answer, and 1.3 s against 0.5 s on arduino-io-shield to
        save one pad to measure. Planned from the board with every net's copper taken up --
        the sweep only adds -- and committed as one replace, asked first, since it takes up
        copper. Copper with no net is hand-drawn and stays. When the best of them is the
        wiring already there, that is said and nothing is asked.
        """
        document = self.bus.document
        if not document.nets or board_joins_holes(document.board):
            return
        old = [c for c in document.conductors if c.net_id is not None]
        bare = dataclasses.replace(
            document, conductors=tuple(c for c in document.conductors if c.net_id is None)
        )
        best = self._sweep_styles(bare, self._autoroute_options("best"))
        if best is None:
            return
        name = _plain(self.act_style[best.style].text())
        beat = (
            t("“{style}” beat {count} other style")
            if best.considered == 2
            else t("“{style}” beat {count} other styles")
        ).format(style=name, count=best.considered - 1)
        plan = best.plan
        if _same_copper(old, plan.conductors):
            self.statusBar().showMessage(
                beat + "  ·  " + t("It is the wiring already on the board, so nothing changed."),
                0,
            )
            return
        kept, gone, laid = _copper_change(old, plan.conductors)
        body = (
            f"<p>{beat}.</p><b>"
            + wiring_summary(wiring_stats(plan.document, self.lookup))
            + "</b><p>"
            + t(
                "Of the copper on these nets: {kept} left exactly as it is, {gone} taken "
                "up, {laid} laid new. Copper with no net assigned is left alone."
            ).format(kept=kept, gone=gone, laid=laid)
            + "</p><p>"
            + t("One Ctrl+Z puts it all back.")
            + "</p>"
        )
        if not self._confirm(t("Wire the board in “{style}”?").format(style=name), body,
                             t("Use This Wiring")):
            return
        result = self.bus.dispatch(
            "conductor.replace",
            ReplaceConductorsPayload(
                remove_ids=tuple(c.id for c in old),
                conductors=plan.conductors,
                label=t("Wiring in “{style}”").format(style=name),
            ),
        )
        if not result.ok:
            QMessageBox.warning(self, t("Redoing the wiring was refused"), refused(result))
            return
        self._remember_wiring_before(document.conductors)
        summary_msg = (
            beat
            + "  ·  "
            + t("{gone} taken up, {laid} laid, {kept} unchanged").format(
                gone=gone, laid=laid, kept=kept
            )
        )
        self.notify(
            summary_msg,
            kind="warning" if plan.summary.links_unrouted else "success",
            action_label=t("Show Problems") if plan.summary.links_unrouted else _plain(t("&Undo")),
            action=(
                (lambda: self.set_problems_open(True))
                if plan.summary.links_unrouted
                else self._undo_from_toast()
            ),
            status_ms=0,
        )
        self._report_unrouted(plan)

    def wiring_styles(self) -> tuple[tuple[str, str], ...]:
        """The styles one net can be wired again in, each with its name as the Wiring
        Style menu says it: every style but trying them all, which is the whole board's."""
        return tuple(
            (style, _plain(action.text()))
            for style, action in self.act_style.items()
            if style != "best"
        )

    def on_reroute_selection(self) -> None:
        net_ids = self._selected_net_ids() or self._selected_conductor_net_ids()
        if not net_ids:
            selected_refs = {
                item.comp.ref for item in self.scene.component_items.values() if item.isSelected()
            }
            net_ids = tuple(
                net.id
                for net in self.bus.document.nets
                if any(node.component_ref in selected_refs for node in net.nodes)
            )
        if not net_ids:
            self.statusBar().showMessage(t("Select a net in the Nets panel, or a part on "
                                           "the board, then redo its wiring."), 6000
            )
            return
        self.on_reroute(net_ids)

    def on_reroute(
        self,
        only_net_ids: tuple[NetId, ...] | None,
        why: str = "",
        *,
        asked: bool = False,
        style: str | None = None,
        avoiding: str | None = None,
    ) -> None:
        """Rip up and route again, as one undoable command.

        ``avoiding`` is a wire the new plan keeps off: the holes it lies across are kept
        clear (``autoroute.holes_to_avoid``), because planning is deterministic and the same
        net redone in the same style lays the same bad wire back. Always asked, and the
        question says what could not be wired without it.

        Asked before it happens, because it DISCARDS routing -- which autoroute never
        does. The dialog says how much copper goes and what replaces it, since "14
        conductors become 12" is the only honest way to describe throwing away work.
        ``why`` opens it, for a caller that arrived here from something else.

        Not asked again when the user was just asked (``asked``): the question about nets
        whose parts moved says how much copper goes and has Redo Their Wiring on it, and a
        second box with the same verb was the same answer twice.

        Not asked when the answer is the routing already there: planning is deterministic,
        so with the same settings it usually is, and ripping copper up to lay the same
        copper back is nothing to put a question in front of. It says so instead, and says
        what would give a different answer.
        """
        if not self.bus.document.nets:
            self.statusBar().showMessage(t("There is no circuit yet, so there is nothing "
                                           "to wire."), 6000)
            return
        if board_joins_holes(self.bus.document.board):
            self._reroute_joined(only_net_ids, why, asked=asked)
            return

        document = self.bus.document
        options = self._autoroute_options(style)
        avoid: tuple[HoleCoord, ...] = ()
        without = ""
        if avoiding is not None:
            wire = next((c for c in document.conductors if c.id == avoiding), None)
            if wire is None:
                return
            avoid = holes_to_avoid(document, self.lookup, avoiding)
            without = t(
                "Without the wire {start} → {end}: nothing new lies across its holes."
            ).format(
                start=format_hole(wire.path[0], document.board),
                end=format_hole(wire.path[-1], document.board),
            )
            asked = False
        plan = self._run_planner(
            t("Removing the wiring and laying it again…"),
            lambda _should_stop: plan_reroute(
                document, self.lookup, only_net_ids=only_net_ids, options=options,
                avoid_holes=avoid,
            ),
        )
        if plan is None:
            return

        if plan.is_empty:
            self.statusBar().showMessage(t("Nothing to re-route"), 6000)
            return

        removing = set(plan.remove_ids)
        if plan.remove_ids and _same_copper(
            [c for c in document.conductors if c.id in removing], plan.conductors
        ):
            # The copper did not move, and when a net prefers the other face that is the
            # very thing to explain: GND set to the component side came back exactly where
            # it was, under the board, because its pins there are under a part.
            faces_said = self._say_face_notes(document, plan)
            self.statusBar().showMessage(
                f"{why + '  ' if why else ''}"
                + t(
                    "Wired again, and it came out exactly as it is. A different Wiring ▸ "
                    "Wiring Style or Wiring ▸ When a Trace Must Cross gives different "
                    "wiring."
                )
                + (f"  ·  {faces_said}" if faces_said else ""),
                0,
            )
            return

        # Said wherever it is said what happened: in which style, when not the window's.
        in_style = (
            t("In “{style}”, for these nets only.").format(
                style=dict(self.wiring_styles()).get(style, style)
            )
            if style is not None
            else ""
        )
        kept, gone, laid = _copper_change(
            [c for c in document.conductors if c.id in removing], plan.conductors
        )
        # Kept off a wire, a net may not close: said in the question, never applied quietly.
        unwired = (
            counted(
                plan.summary.links_unrouted,
                t("{count} connection could not be wired without it."),
                t("{count} connections could not be wired without it."),
            )
            if avoiding is not None and plan.summary.links_unrouted
            else ""
        )
        if plan.remove_ids and not asked:
            # Through _confirm: it rips up copper, and Yes under Enter made that a reflex.
            body = (
                (f"<p>{why}</p>" if why else "")
                + (f"<p>{in_style}</p>" if in_style else "")
                + (f"<p>{without}</p>" if without else "")
                + (f"<p><b>{unwired}</b></p>" if unwired else "")
                + f"<b>{say(describe_reroute(plan))}</b><p>"
                + t(
                    "Of the copper on these nets: {kept} left exactly as it is, {gone} taken "
                    "up, {laid} laid new. Copper with no net assigned is left alone."
                ).format(kept=kept, gone=gone, laid=laid)
                + "</p><p>"
                + t("One Ctrl+Z puts it all back.")
                + "</p>"
            )
            if not self._confirm(t("Redo the wiring?"), body, t("Redo Wiring")):
                return

        result = self.bus.dispatch("conductor.replace", plan.payload())
        if not result.ok:
            QMessageBox.warning(
                self,
                t("Redoing the wiring was refused"), refused(result))
            return
        self._remember_wiring_before(document.conductors)

        rerouted = set(only_net_ids) if only_net_ids else {n.id for n in self.bus.document.nets}
        self._nets_from_old_layout -= rerouted
        said = [say(describe_reroute(plan))]
        if kept:
            said.append(
                t("{gone} taken up, {laid} laid, {kept} unchanged").format(
                    gone=gone, laid=laid, kept=kept
                )
            )
        if in_style:
            said.append(in_style)
        if without:
            said.append(without)
        faces_said = self._say_face_notes(document, plan)
        self.statusBar().showMessage("  ·  ".join(said), 0)
        self._report_unrouted_items(
            [item for outcome in plan.nets for item in outcome.unrouted]
        )
        if faces_said:
            # GND set to the component side and wired again on its own comes back under
            # the board for the same reason Auto-wire's did, and is owed the same why.
            self.statusBar().showMessage(
                f"{self.statusBar().currentMessage()}  ·  {faces_said}", 0
            )

    def _clear_strays(self, quiet: bool = False) -> int:
        """Delete conductors that are attached to nothing, as one undo step.

        This is what a moved part leaves behind: the trace that ran to its old pin hole is still
        on the board, now joined to nothing, and autoroute adds a fresh one to where the pin went
        instead -- so the old copper simply accumulates. A floating conductor connects nothing by
        definition, so removing it loses no circuit; it is still the user's copper, which is why
        it goes through a named, undoable command rather than a silent cleanup.
        """
        strays = stale_conductor_ids(self.bus.document, self.lookup)
        if not strays:
            if not quiet:
                self.statusBar().showMessage(t("No out-of-date wiring: every piece still "
                                               "connects the net it claims."), 6000
                )
            return 0
        label = f"Remove {count_noun(len(strays), 'stale conductor')}"
        result = self.bus.dispatch(
            "conductor.deleteMany", DeleteConductorsPayload(ids=strays, label=label)
        )
        if not result.ok:
            self.statusBar().showMessage(refused(result), 8000)
            return 0
        if not quiet:
            self.statusBar().showMessage(f"{label} — {t('Ctrl+Z puts them back.')}", 6000)
        return len(strays)

    def on_clear_strays(self) -> None:
        self._clear_strays()

    def _route(self, only_net_ids: tuple[NetId, ...] | None) -> None:
        """Plan, then commit as one command.

        The plan is computed against the bus's current document and dispatched as a single
        ``conductor.addMany``, so a whole autoroute is one undo step -- and, like every other
        mutation in this application, it reaches the document only through the command bus.
        """
        self.flush_pending_checks()
        if not self.bus.document.nets:
            self.statusBar().showMessage(t("There is no circuit yet, so there is nothing "
                                           "to wire."), 6000)
            return

        # Autoroute ADDS. On a net whose parts have moved since it was routed that is the
        # wrong answer and produces a board that grows every time -- so the question is
        # put to the user rather than either behaviour being assumed. See
        # _track_moved_nets and autoroute.ReroutePlan.
        stale_nets = self._nets_from_old_layout & {
            net.id
            for net in self.bus.document.nets
            if any(c.net_id == net.id for c in self.bus.document.conductors)
        }
        if stale_nets and only_net_ids is None:
            names = sorted(n.name for n in self.bus.document.nets if n.id in stale_nets)
            # Three answers, each named for what it does. It was Yes and No, and Esc meant
            # No -- which wired, adding copper beside the old -- so there was no way to ask
            # nothing of it at all.
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Question)
            box.setWindowTitle(t("Redo the wiring of the nets whose parts moved?"))
            # ONE question, with the count on it: Redo Their Wiring used to open a second
            # box asking to redo the wiring, with the numbers this one lacked.
            removed = sum(
                1 for c in self.bus.document.conductors if c.net_id in stale_nets
            )
            box.setText(
                t(
                    "<b>{names}</b> still carry the copper laid out before a part "
                    "moved.<p>Auto-wire only adds, so wiring now leaves that copper in "
                    "place and puts more beside it. Redoing their wiring removes it and "
                    "plans again.</p>"
                ).format(names=", ".join(names))
                + "<p>"
                + counted(
                    removed,
                    t(
                        "{count} conductor on them goes and is planned again; copper with "
                        "no net assigned is left alone. One Ctrl+Z puts it all back."
                    ),
                    t(
                        "{count} conductors on them go and are planned again; copper with "
                        "no net assigned is left alone. One Ctrl+Z puts it all back."
                    ),
                )
                + "</p>"
            )
            redo = box.addButton(t("Redo Their Wiring…"), QMessageBox.ButtonRole.AcceptRole)
            beside = box.addButton(t("Wire Beside It"), QMessageBox.ButtonRole.ActionRole)
            cancel = box.addButton(QMessageBox.StandardButton.Cancel)
            box.setDefaultButton(redo)
            box.setEscapeButton(cancel)
            _answer(box)
            if box.clickedButton() is redo:
                self.on_reroute(tuple(stale_nets), asked=True)
                return
            if box.clickedButton() is not beside:
                return

        # Cleared BEFORE planning, so the plan is made against the board as it will be rather
        # than around copper that is about to go. Its own undo entry, named, immediately before
        # the routing one.
        cleared = self._clear_strays(quiet=True)

        # A stripboard is a different problem and gets a different planner: its copper is
        # already there, so the work is deciding where to BREAK it and what to link across
        # afterwards. Running the perfboard router on one would lay solder traces along
        # tracks that are already joined, and bare wire across a face that is solid copper.
        # After the two questions above, which are the same on every board: a jumper left
        # where a part used to be is as stale as a trace, and Ctrl+R was said to clear it.
        if board_joins_holes(self.bus.document.board):
            self._route_stripboard(only_net_ids, cleared)
            return

        document = self.bus.document
        options = self._autoroute_options()
        sweep = self._routing_style == "best"
        if sweep:
            best = self._sweep_styles(document, options, only_net_ids)
            plan = best.plan if best is not None else None
        else:
            best = None
            plan = self._run_planner(
                t("Wiring…"),
                lambda _should_stop: plan_autoroute(
                    document, self.lookup, options, only_net_ids=only_net_ids
                ),
            )
        if plan is None:
            return
        cleared_note = (
            "  ·  "
            + counted(
                cleared,
                t("{count} out-of-date conductor removed first"),
                t("{count} out-of-date conductors removed first"),
            )
            if cleared
            else ""
        )
        # Which style won, and how many it beat. Said in the status line rather than only in
        # the log, because a user who asked the tool to choose is owed the choice it made --
        # otherwise "best" is indistinguishable from the router having a good day.
        style_note = (
            "  ·  "
            + (
                t("“{style}” beat {count} other style")
                if best.considered == 2
                else t("“{style}” beat {count} other styles")
            ).format(
                style=_plain(self.act_style[best.style].text()),
                count=best.considered - 1,
            )
            if best is not None
            else ""
        )
        if best is not None and best.considered < len(ALL_ROUTING_STYLES):
            # Stopped between styles: what it was chosen from is said, not hidden.
            style_note += "  ·  " + t("stopped after {count} of {total} styles").format(
                count=best.considered, total=len(ALL_ROUTING_STYLES)
            )

        if plan.is_empty:
            # Nothing left to ADD, and pressing it again has to mean something: the routing
            # already on the board is planned again, with the style and crossings as they are
            # now -- which is what somebody who changed either and pressed Autoroute is
            # asking for. Only copper that claims a net is ever ripped up (see
            # autoroute.ReroutePlan), and on_reroute asks before it does.
            wanted = set(only_net_ids) if only_net_ids else {net.id for net in document.nets}
            if any(c.net_id in wanted for c in document.conductors):
                self.on_reroute(
                    only_net_ids,
                    why=t("Everything is wired already, so Auto-wire plans it again."),
                )
                return
            self.statusBar().showMessage(
                f"{t("Nothing to wire:")} {say(describe_plan(plan))}{cleared_note}",
                8000,
            )
            return

        # The full table goes on the status bar's tooltip: one hover away, and it stays
        # there. The winner was chosen on a judgement about build effort the user is
        # entitled to disagree with, and they cannot disagree with numbers they were never
        # shown -- but a modal dialog after every route would be nagging, and the four
        # styles remain pickable by hand for when they do disagree.
        self.statusBar().setToolTip(describe_best(best) if best is not None else "")

        before = {c.id for c in self.bus.document.conductors}
        was = self.bus.document.conductors
        result = self.bus.dispatch("conductor.addMany", plan.payload())
        if result.ok:
            self._remember_wiring_before(was)
        if not result.ok:
            QMessageBox.warning(
                self,
                t("Wiring refused"), refused(result)
            )
            return

        # Said after the commit, and said in full: the failures are the part a user must not
        # miss (PLAN.md Sec 13), so they go in the status line and, if there are any, into a
        # dialog that names each one.
        faces_said = self._say_face_notes(document, plan)
        wired_msg = (
            f"{self._wired_said(plan, before)}{cleared_note}{style_note}"
            f"{self._far_side_note(before)}"
        )
        self.notify(
            wired_msg,
            kind="warning" if plan.summary.links_unrouted else "success",
            action_label=t("Show Problems") if plan.summary.links_unrouted else _plain(t("&Undo")),
            action=(
                (lambda: self.set_problems_open(True))
                if plan.summary.links_unrouted
                else self._undo_from_toast()
            ),
            status_ms=0,
        )
        self._report_unrouted(plan)
        faces_said = faces_said or self._both_faces_unused(before)
        kept_off = self._already_off_face_said(only_net_ids)
        if kept_off:
            faces_said = f"{faces_said}  ·  {kept_off}" if faces_said else kept_off
        if faces_said:
            # After the unwired count, which takes the line when there is one: the face
            # is the lesser news, and both are in the drawer.
            self.statusBar().showMessage(
                f"{self.statusBar().currentMessage()}  ·  {faces_said}", 0
            )

    def _remember_wiring_before(self, conductors: tuple[Conductor, ...]) -> None:
        """Freeze the copper a route replaced, for Compare With Before; shown again at once
        when the comparison is already on, so it compares with THIS route and later manual
        deletions never sprout dashed ghosts."""
        gone = gone_copper(conductors, self.bus.document.conductors)
        self._wiring_before = gone or None
        has_gone = bool(gone)
        self.act_compare_before.setEnabled(has_gone)
        if not has_gone and self.act_compare_before.isChecked():
            self.act_compare_before.setChecked(False)
        elif self.act_compare_before.isChecked():
            self.scene.set_before_copper(gone)
        # Every route that lands comes through here, so this is where what it laid is shown
        # being laid: the conductors that were not on the board before, in the plan's order.
        had = {conductor.id for conductor in conductors}
        self.scene.reveal_conductors(
            [c.id for c in self.bus.document.conductors if c.id not in had]
        )

    def _on_compare_before(self, on: bool) -> None:
        before = self._wiring_before if on else None
        self.scene.set_before_copper(before or ())
        if on and before is not None:
            self.notify(
                t("Dashed: the wiring before the last Auto-wire or Redo Wiring. "
                  "Wiring ▸ Compare With Before again hides it."),
                kind="info",
                duration_ms=5200,
                status_ms=0,
            )

    def _wired_said(self, plan: AutoroutePlan, before: set[str]) -> str:
        """What one Auto-wire laid, in the step card's words and counts.

        The line was the planner's own report: "55 connections wired across 24/24 nets, 24
        needed an insulated wire or jumper, 2 wiring orders tried", beside a card saying
        "53 wires · 5 solder traces" of the same board -- two counts of one thing in two
        vocabularies, and one that was the planner's working. This counts the copper just
        laid as the card counts the board (``wiring_summary``), and keeps what the builder
        must act on: connections left unwired, and what to check at the bench.
        """
        summary = plan.summary
        said = t("{closed} of {considered} nets wired").format(
            closed=summary.nets_closed, considered=summary.nets_considered
        )
        stats = self._last_wiring_stats
        laid = {c.id for c in self.bus.document.conductors if c.id not in before}
        wiring = wiring_summary(stats, only=laid) if stats is not None and laid else ""
        if wiring:
            said += f": {wiring}"
        if stats is not None and stats.vias and laid:
            # The vias the copper just laid made, counted from it as the line counts it.
            touched = {
                hole_key(hole)
                for c in self.bus.document.conductors
                if c.id in laid
                for hole in (
                    c.path
                    if contacts_every_path_hole(c)
                    else (c.path[0], c.path[-1])
                    if c.path
                    else ()
                )
            }
            made = sum(1 for hole in stats.vias if hole_key(hole) in touched)
            if made:
                said += "  ·  " + vias_said(made)
        if summary.links_unrouted:
            said += "  ·  " + counted(
                summary.links_unrouted,
                t("{count} connection could not be wired"),
                t("{count} connections could not be wired"),
            )
        # The drawer's count and the drawer's words, not the planner's: "1 pad to measure
        # for isolation" here beside "1 to check at the bench" there was one thing under
        # two names, counted two ways (pads against findings). The checks are DRC's, run
        # on this document before the line is written.
        bench = sum(1 for v in self._last_violations if is_bench_check(v))
        if bench:
            said += "  ·  " + t("{count} to check at the bench").format(count=bench)
        return said

    def _both_faces_unused(self, before: set[str]) -> str:
        """What Wire on Both Faces did, when it did nothing: none of the copper just laid is
        on the component side. Counted from the document, so it is what is on the board.

        The router puts a net on the component side only where that comes out cheaper, and
        on every example board it never does -- so somebody who turned it on to see what it
        does ran Auto-wire, got the same board, and was told nothing. The face notes say
        why a net that ASKED for a face did not get it; this is the other half, said only
        when there is no face note to say it."""
        if not self._both_faces or not has_component_side_copper(self.bus.document.board):
            return ""
        laid = [c for c in self.bus.document.conductors if c.id not in before]
        if not laid or any(c.side == "top" for c in laid):
            return ""
        return t(
            "Wire on Both Faces laid nothing on the component side, where no net came out "
            "shorter: a net's Face set to Component Side puts it there"
        )

    def _far_side_note(self, before: set[str]) -> str:
        """Where the copper Auto-wire just laid went, when it is on the face not in view.

        From the component side, where the window opens, a board wired on the solder side
        looked the same before Auto-wire as after it, and "3 connections wired" did not say
        where to look (the newcomer walkthrough's first stall)."""
        laid = [c for c in self.bus.document.conductors if c.id not in before]
        far = sum(1 for c in laid if c.side != self.scene.side)
        if not far:
            return ""
        if self.scene.side == "top":
            note = t("{count} on the solder side, under the board: Ctrl+F turns it over")
        else:
            note = t("{count} on the component side: Ctrl+F turns the board over")
        return "  ·  " + note.format(count=far)

    def _route_stripboard(self, only_net_ids: tuple[NetId, ...] | None, cleared: int = 0) -> None:
        """Cut the tracks this board needs cutting, and link what is left apart.

        One command for both halves, because they are one decision: a board cut apart
        with nothing linking it, or linked with nothing cut, is a state nobody designed
        and either is one Ctrl+Z away if this commits them separately. Route ▸ Lay Wires
        Along the Grid shapes a breadboard's jumpers as it shapes a wire.
        """
        document = self.bus.document
        wire_path = self._autoroute_options().router.wire_path
        plan = self._run_planner(
            t("Planning jumpers…") if has_breadboard_pattern(document.board) else t("Planning cuts and links…"),
            lambda _should_stop: plan_joined_board(document, self.lookup, only_net_ids, wire_path),
        )
        if plan is None:
            return

        cleared_note = (
            "  ·  "
            + counted(
                cleared,
                t("{count} out-of-date conductor removed first"),
                t("{count} out-of-date conductors removed first"),
            )
            if cleared
            else ""
        )
        if plan.is_empty:
            self.statusBar().showMessage(
                f"{say(describe_strip_plan(plan))}{cleared_note}", 8000
            )
            self._report_strip_problems(plan)
            return

        result = self.bus.dispatch("stripboard.apply", plan.payload())
        if not result.ok:
            QMessageBox.warning(self, t("Wiring refused"), refused(result))
            return

        self.statusBar().showMessage(
            f"{say(describe_strip_plan(plan))}{cleared_note}", 0
        )
        self._report_strip_problems(plan)

    def _reroute_joined(
        self, only_net_ids: tuple[NetId, ...] | None, why: str, *, asked: bool = False
    ) -> None:
        """Re-route a stripboard or a breadboard with ITS planner (``plan_joined_reroute``).

        This went to the perfboard router, which ripped a breadboard's jumpers up and laid
        solder traces and bare wire in their place -- nineteen not-on-breadboard errors and a
        short -- and replaced a stripboard's links with traces along strips already joined.
        Asked, and said, exactly as a perfboard re-route is. Route ▸ Lay Wires Along the
        Grid shapes a breadboard's jumpers, as in :meth:`_route_stripboard`.
        """
        document = self.bus.document
        wire_path = self._autoroute_options().router.wire_path
        plan = self._run_planner(
            t("Removing the wiring and laying it again…"),
            lambda _should_stop: plan_joined_reroute(document, self.lookup, only_net_ids, wire_path),
        )
        if plan is None:
            return
        if plan.is_empty:
            self.statusBar().showMessage(t("Nothing to re-route"), 6000)
            self._report_strip_problems(plan)
            return

        removing = set(plan.remove_ids)
        if (
            plan.remove_ids
            and not plan.cuts
            and _same_copper([c for c in document.conductors if c.id in removing], plan.conductors)
        ):
            self.statusBar().showMessage(
                f"{why + '  ' if why else ''}"
                + t(
                    "Planned again, and it came out exactly as it is. "
                    "Moving a part is what gives a different one."
                ),
                0,
            )
            return

        if plan.remove_ids and not asked:
            body = (
                (f"<p>{why}</p>" if why else "")
                + f"<b>{say(describe_strip_plan(plan))}</b><p>"
                + t(
                    "Conductors to remove: {removed}; to plan in their place: {planned}. "
                    "Copper with no net assigned is left alone."
                ).format(removed=len(plan.remove_ids), planned=len(plan.conductors))
                + "</p><p>"
                + t("One Ctrl+Z puts it all back.")
                + "</p>"
            )
            if not self._confirm(t("Redo the wiring?"), body, t("Redo Wiring")):
                return

        result = self.bus.dispatch("stripboard.apply", plan.payload())
        if not result.ok:
            QMessageBox.warning(self, t("Redoing the wiring was refused"), refused(result))
            return

        rerouted = set(only_net_ids) if only_net_ids else {n.id for n in self.bus.document.nets}
        self._nets_from_old_layout -= rerouted
        strip_msg = say(describe_strip_plan(plan))
        self.notify(
            strip_msg,
            kind="warning" if plan.problems else "success",
            action_label=t("Show Problems") if plan.problems else _plain(t("&Undo")),
            action=(
                (lambda: self.set_problems_open(True)) if plan.problems else self._undo_from_toast()
            ),
            status_ms=0,
        )
        self._report_strip_problems(plan)

    def _report_strip_problems(self, plan: StripboardPlan) -> None:
        """What it could not do, named. PLAN.md §13's trap is the planner that leaves a
        handful of connections undone and does not say which."""
        self._say_not_wired(
            tuple((say(problem.message), problem.holes, None) for problem in plan.problems)
        )

    def _report_unrouted(self, plan: AutoroutePlan) -> None:
        self._report_unrouted_items([item for outcome in plan.nets for item in outcome.unrouted])

    def _report_unrouted_items(self, failures: list[UnroutedLink]) -> None:
        board = self.bus.document.board
        self._say_not_wired(tuple(
            (
                f"{item.link.net_name}: {format_hole(item.link.from_, board)} → "
                f"{format_hole(item.link.to, board)} — {say(item.reason)}",
                (item.link.from_, item.link.to),
                item.link.net_id,
            )
            for item in failures
        ))

    def _say_not_wired(
        self, rows: tuple[tuple[str, tuple[HoleCoord, ...], NetId | None], ...]
    ) -> None:
        """What Auto-wire could not do, in the Problems drawer, each with its reason and a
        click to where it is -- where it was a box listing twelve, that had to be closed
        before any of them could be looked at, and was gone when it was (reach's
        walkthrough). Kept until the board changes; the drawer's "to wire" stays after."""
        if not rows:
            self._not_wired = (None, ())
            return
        self._not_wired = (self.bus.document, rows)
        if self._last_lvs is not None:
            self._refresh_drc_panel(self._last_violations, self._last_lvs)
        self.set_problems_open(True)
        group = next(
            (
                item for index in range(self.drc_tree.topLevelItemCount())
                if (item := self.drc_tree.topLevelItem(index)) is not None
                and item.data(0, ROLE_FINDING_KEY) == "WIRING"
            ),
            None,
        )
        if group is not None:
            self.drc_tree.scrollToItem(group)
        self.statusBar().showMessage(
            counted(
                len(rows),
                t("{count} connection could not be wired: why is in Problems."),
                t("{count} connections could not be wired: why is in Problems."),
            ),
            0,
        )

    def _add_not_wired(self, needle: str) -> None:
        """The group ``_say_not_wired`` fills, after the circuit's -- the circuit comes
        before the board, and ``show_circuit_findings`` looks for it first."""
        said_of, rows = self._not_wired
        if said_of is not self.bus.document or not rows:
            return
        root = QTreeWidgetItem([t("Could not be wired"), str(len(rows))])
        root.setData(0, ROLE_FINDING_KEY, "WIRING")
        root.setForeground(0, QColor(theme.colour("warning")))
        self.drc_tree.addTopLevelItem(root)
        for text, holes, net_id in rows:
            if needle and needle not in _folded(text):
                continue
            leaf = QTreeWidgetItem(["", text])
            leaf.setToolTip(1, text)
            if holes:
                leaf.setData(0, ROLE_HOLES, holes)
            if net_id:
                leaf.setData(0, ROLE_NET_ID, net_id)
            root.addChild(leaf)
        root.setExpanded(True)

    # -- edit --------------------------------------------------------------

    def on_undo(self) -> None:
        """Take back the last command, and SAY which.

        The Edit menu named it beforehand, and afterwards nothing did: the bar went on
        showing whatever the last command had said, so "Deleted 3 part(s)" stood over a
        board that already had one of them back.
        """
        if not self.bus.can_undo():
            return
        history = self.bus.history()
        what = history[-1] if history else ""
        self.bus.undo()
        if what:
            self.statusBar().showMessage(undone(what), 6000)

    def on_redo(self) -> None:
        """Put the last undone command back, and say which. See ``on_undo``."""
        if not self.bus.can_redo():
            return
        ahead = self.bus.redo_history()
        what = ahead[-1] if ahead else ""
        self.bus.redo()
        if what:
            self.statusBar().showMessage(redone(what), 6000)

    def _refresh_undo_actions(self) -> None:
        """Grey out undo and redo when there is nothing behind or ahead, and name what
        they would do.

        The bus has always known both -- the window simply never asked, so the two actions
        were permanently enabled and an undo at the bottom of the stack looked identical to
        one that worked. The label carries the command's own description, which is the same
        string the status bar showed when it ran, so "Undo Place R4" needs no explaining.
        """
        history = self.bus.history()
        ahead_of_us = self.bus.redo_history()
        self.act_undo.setEnabled(self.bus.can_undo())
        self.act_redo.setEnabled(self.bus.can_redo())
        # In the window's language: the bus keeps each command's own English description
        # (``engine_text``), and "Geri Al Place R4" was half a sentence in each.
        last = say(history[-1]) if history and self.bus.can_undo() else ""
        next_up = say(ahead_of_us[-1]) if ahead_of_us else ""
        # The menu text as well as the tooltip: the docstring promised "Undo Place R4" and
        # the menu said "Undo", with the answer one hover away. Ampersands in a command's
        # description would read as accelerators, so they are doubled.
        self.act_undo.setText(
            f"{t('&Undo')} {last.replace('&', '&&')}" if last else t("&Undo")
        )
        self.act_redo.setText(
            f"{t('&Redo')} {next_up.replace('&', '&&')}" if next_up else t("&Redo")
        )
        self.act_undo.setToolTip(f"{t('Undo')} {last}" if last else t("Nothing to undo"))
        self.act_redo.setToolTip(f"{t('Redo')} {next_up}" if next_up else t("Nothing to redo"))
        # ...but the TOOLBAR BUTTON keeps its one word. A toolbar draws an action's iconText,
        # which follows the text unless it is set, so the button grew to "Undo Autoroute 7
        # nets (14 connections)" and pushed every button after it along the bar. The
        # description is one hover away, in the tooltip above.
        self.act_undo.setIconText(bare(t("&Undo")))
        self.act_redo.setIconText(bare(t("&Redo")))

    # -- editing the selection ----------------------------------------------
    #
    # All three go through the bus, one command per selected part, exactly as a drag does.
    # Nothing here touches the document, so undo, the journal and an agent driving the same
    # board all keep working without any of these knowing about them.

    def _selected_components(self) -> list[ComponentInstance]:
        selected = set(self.scene.selected_component_ids())
        return [c for c in self.bus.document.components if c.id in selected]

    def _require_selection(self, what: str) -> list[ComponentInstance]:
        components = self._selected_components()
        if not components:
            self.statusBar().showMessage(
                t("Select a part on the board first, then {what}.").format(what=what), 6000
            )
        return components

    def _report_refusals(self, results: list[DispatchResult], done: str) -> None:
        """Say what happened, and say what was refused and why.

        A locked part silently ignoring a keypress is indistinguishable from a broken
        shortcut, so a refusal has to reach the status bar rather than being dropped.
        """
        refused = [r for r in results if not r.ok]
        if refused:
            reasons = "; ".join(dict.fromkeys(r.message for r in refused))
            self.statusBar().showMessage(
                t("{count} refused: {reasons}").format(count=len(refused), reasons=reasons), 8000
            )
        elif results:
            self.statusBar().showMessage(done, 5000)

    def on_rotate_selection(self, delta: int) -> None:
        # "Clockwise" is what the person sees. The solder side is the board mirrored, so a
        # rotation that is clockwise in the document turns the other way on that screen;
        # the keys are corrected the same way the arrow keys are in view2d.
        if self.side == "bottom":
            delta = -delta
        # While a part is armed, R is about THAT part: the one under the pointer, not yet
        # put down (``BoardScene.orient_armed``).
        if self.scene.armed_footprint_id is not None:
            rotation, mirrored = self.scene.armed_orientation
            self.scene.orient_armed(_rotation_after(rotation, delta), mirrored)
            return
        components = self._require_selection(t("rotate it"))
        if not components:
            return
        if len(components) == 1:
            turn = RotateComponentPayload(
                id=components[0].id, rotation=_rotation_after(components[0].rotation, delta)
            )
            self._report_group(
                self.bus.dispatch("component.rotate", turn), counted(1, t("Rotated {count} part"), t("Rotated {count} parts"))
            )
            return
        # Several parts turn as one piece, keeping their places relative to one another,
        # rather than each about its own pin 1 (``commands.turned_together``).
        try:
            together = turned_together(
                self.bus.document,
                [c.id for c in components],
                90 if delta > 0 else -90,
                self.lookup,
            )
        except CommandError as err:
            self.statusBar().showMessage(say(err.message), 8000)
            return
        result = self.bus.dispatch("component.moveMany", together)
        self._report_group(result, counted(
                len(components), t("Rotated {count} part"), t("Rotated {count} parts")
            ))

    def _report_group(self, result: DispatchResult, done: str) -> None:
        """Say what a group gesture did, or why it did nothing at all.

        ONE COMMAND FOR THE GROUP, all or nothing, as a drag of several parts has always
        been (``component.moveMany``): R over five parts turned four and refused the locked
        one, and it took four Ctrl+Z presses to put them back. Now the lock refuses the
        whole group by name, and Ctrl+Z undoes the group.
        """
        if not result.ok:
            self.statusBar().showMessage(refused(result), 8000)
            return
        self.statusBar().showMessage(done, 5000)

    def on_mirror_selection(self) -> None:
        if self.scene.armed_footprint_id is not None:
            rotation, mirrored = self.scene.armed_orientation
            self.scene.orient_armed(rotation, not mirrored)
            return
        components = self._require_selection(t("mirror it"))
        if not components:
            return
        under = next((c for c in components if c.side == "bottom"), None)
        if under is not None:
            # Turned over is mirrored, and that is the one way a part goes under the board:
            # unmirrored there is a part nobody can put in (``solder-side-unmirrored``).
            self.statusBar().showMessage(
                t(
                    "{ref} is on the solder side, turned over, so it is mirrored already. "
                    "Shift+M brings it back to the component side."
                ).format(ref=under.ref),
                8000,
            )
            return
        if len(components) == 1:
            flip = MirrorComponentPayload(id=components[0].id, mirrored=not components[0].mirrored)
            self._report_group(
                self.bus.dispatch("component.mirror", flip),
                counted(1, t("Mirrored {count} part"), t("Mirrored {count} parts")),
            )
            return
        # Several parts mirror horizontally AS ONE PIECE about the middle of their pins,
        # keeping their layout intact rather than mirroring each part about its own pin 1.
        try:
            together = mirrored_together(
                self.bus.document,
                [c.id for c in components],
                self.lookup,
            )
        except CommandError as err:
            self.statusBar().showMessage(say(err.message), 8000)
            return
        result = self.bus.dispatch("component.moveMany", together)
        self._report_group(
            result, counted(len(components), t("Mirrored {count} part"), t("Mirrored {count} parts"))
        )

    def on_board_align(self, mode: BoardAlignMode) -> None:
        """Align or evenly distribute the selected parts on the 2D board in one undo step."""
        components = self._selected_components()
        # On the solder side the board is mirrored horizontally, so visual left and right
        # swap relative to document columns — matching arrow nudges and R / Shift+R.
        effective: BoardAlignMode = mode
        if self.side == "bottom":
            if mode == "left":
                effective = "right"
            elif mode == "right":
                effective = "left"
        try:
            payload = aligned_on_board(
                self.bus.document,
                [c.id for c in components],
                effective,
                self.lookup,
            )
        except CommandError as err:
            self.statusBar().showMessage(say(err.message), 8000)
            return
        result = self.bus.dispatch("component.moveMany", payload)
        done = (
            t("Distributed {count} parts").format(count=len(components))
            if mode in ("distribute-h", "distribute-v")
            else t("Aligned {count} parts").format(count=len(components))
        )
        self._report_group(result, done)

    def _side_to_move_to(self, components: list[ComponentInstance]) -> BoardSide:
        """Where Move to … Side sends a selection: back to the component side when every
        part is under the board, else under it."""
        if components and all(c.side == "bottom" for c in components):
            return "top"
        return "bottom"

    def _sync_side_action(self, components: list[ComponentInstance]) -> None:
        """Move to Solder Side, or to Component Side, as the selection says -- and off on a
        solderless breadboard, which has no underside (a solderable one has)."""
        if self._side_to_move_to(components) == "top":
            self.act_side.setText(t("Move to Component &Side"))
        else:
            self.act_side.setText(t("Move to &Solder Side"))
        if is_breadboard(self.bus.document.board):
            self.act_side.setEnabled(False)

    def on_side_selection(self) -> None:
        components = self._require_selection(t("move it to the other side"))
        if not components:
            return
        side = self._side_to_move_to(components)
        moves = tuple(
            SetComponentSidePayload(id=c.id, side=side) for c in components if c.side != side
        )
        result = (
            self.bus.dispatch("component.setSide", moves[0])
            if len(moves) == 1
            else self.bus.dispatch("component.setSideMany", SetComponentSidesPayload(sides=moves))
        )
        if result.ok and len(moves) == 1 and ": " in result.description:
            # A part with two rows of pins has no turn that keeps them in their holes, and
            # the command's name says so after a colon. The undo label alone was too quiet
            # for the one thing about the turn somebody has to act on.
            self.statusBar().showMessage(say(result.description), 10000)
            return
        done = (
            counted(
                len(moves),
                t("Moved {count} part to the solder side: Ctrl+F turns the board over"),
                t("Moved {count} parts to the solder side: Ctrl+F turns the board over"),
            )
            if side == "bottom"
            else counted(
                len(moves),
                t("Moved {count} part to the component side"),
                t("Moved {count} parts to the component side"),
            )
        )
        rewired = self._moved_off_their_holes(components) if result.ok else 0
        if rewired:
            said = (
                t("{count} of {total} parts changed holes: its wiring needs redoing")
                if rewired == 1
                else t("{count} of {total} parts changed holes: their wiring needs redoing")
            )
            done = said.format(count=rewired, total=len(moves)) + "  ·  " + done
        self._report_group(result, done)

    def _moved_off_their_holes(self, before: Sequence[ComponentInstance]) -> int:
        """How many of these parts no longer have every pin in the hole it had, now that
        the gesture has run: a turn-over keeps a part whose pins lie in a line in its
        holes, and swaps the rows of one that has two."""
        now = {c.id: c for c in self.bus.document.components}
        changed = 0
        for was in before:
            after = now.get(was.id)
            footprint = self.lookup(was.footprint_id)
            if after is None or footprint is None or after.side == was.side:
                continue
            if all_pin_holes(was, footprint) != all_pin_holes(after, footprint):
                changed += 1
        return changed

    # -- copy, paste, duplicate ----------------------------------------------
    #
    # The block itself -- what goes on the clipboard, what comes back, and what command
    # it becomes -- is ui/clipboard.py, which imports no Qt and is tested without a
    # display. What is left here is the three things a window has to own: reaching the
    # system clipboard, knowing where the pointer is, and saying what happened.

    def _copied_block(self) -> str:
        """The selection as clipboard text, or "" when nothing is selected."""
        components = [c.id for c in self._selected_components()]
        conductors = self.scene.selected_conductor_ids()
        if not components and not conductors:
            return ""
        return block_to_json(self.bus.document, components, conductors)

    def on_copy(self) -> None:
        if self._sheet_has_the_key():
            self.on_sheet_copy()
            return
        text = self._copied_block()
        if not text:
            self.statusBar().showMessage(t("Select a part or a conductor on the board first, then copy it."), 6000
            )
            return
        QApplication.clipboard().setText(text)

        # Read back rather than counted here, because reading back is the path Paste
        # takes: a block that cannot be parsed is one that cannot be pasted, and this is
        # where that shows up rather than three keystrokes later.
        block = block_from_json(text)
        if block is None:
            return
        message = t("Copied {parts}, {conductors}").format(
            parts=counted(len(block.components), t("{count} part"), t("{count} parts")),
            conductors=counted(
                len(block.conductors), t("{count} conductor"), t("{count} conductors")
            ),
        )
        if block.orphaned_lead_bends:
            message += " — " + counted(
                block.orphaned_lead_bends,
                t(
                    "{count} lead bend left behind: a bent leg belongs to a part that was not "
                    "in the selection"
                ),
                t(
                    "{count} lead bends left behind: a bent leg belongs to a part that was not "
                    "in the selection"
                ),
            )
        self.statusBar().showMessage(message, 8000)

    def on_paste(self) -> None:
        if self._sheet_has_the_key():
            self.on_sheet_paste()
            return
        self._paste_text(QApplication.clipboard().text(), "Paste")

    def on_duplicate(self) -> None:
        """Copy and paste in one keystroke, and deliberately NOT through the clipboard.

        Duplicating a part is a board operation; it has no business throwing away what
        somebody had copied in another application to use in a minute.
        """
        if self._sheet_has_the_key():
            self.on_sheet_duplicate()
            return
        text = self._copied_block()
        if not text:
            self.statusBar().showMessage(t("Select a part or a conductor on the board first, then duplicate it."), 6000
            )
            return
        self._paste_text(text, "Duplicate")

    def _paste_text(self, text: str, what: str) -> None:
        block = block_from_json(text)
        if block is None or block.is_empty:
            self.statusBar().showMessage(t("There is no block on the clipboard. Copy a part or some copper first."), 6000
            )
            return

        # Under the pointer when the pointer is on the board, because that is where a
        # person pasting is looking. Off the board -- the menu was used, or the pointer
        # has not moved yet -- it lands beside where the block was cut from.
        near = self._hovered_hole if self._pointer_is_on_board() else None
        at = paste_position(self.bus.document, block, near, self.lookup)
        paste = paste_payload(
            self.bus.document,
            block,
            at,
            label=f"{what} at {format_hole(at, self.bus.document.board)}",
            system=self.bus.system_document,
        )
        if paste.is_empty:
            self.statusBar().showMessage(t("That block does not fit on this board."), 6000)
            return

        result = self.bus.dispatch("block.place", paste.payload)
        if not result.ok:
            self.statusBar().showMessage(refused(result), 8000)
            return

        # Selected, so the very next thing -- a drag, R, M -- lands on what was just
        # pasted rather than on whatever happened to be selected when it was copied.
        self.scene.select_components([spec.id for spec in paste.payload.components if spec.id])
        done = (
            t("Pasted {parts} and {conductors} at {hole}")
            if what == "Paste"
            else t("Duplicated {parts} and {conductors} at {hole}")
        )
        message = done.format(
            parts=counted(len(paste.payload.components), t("{count} part"), t("{count} parts")),
            conductors=counted(
                len(paste.payload.conductors), t("{count} conductor"), t("{count} conductors")
            ),
            hole=format_hole(at, self.bus.document.board),
        )
        if paste.dropped_conductors:
            message += " — " + counted(
                paste.dropped_conductors,
                t("{count} conductor would have run off the board"),
                t("{count} conductors would have run off the board"),
            )
        self.statusBar().showMessage(message, 8000)

    def _pointer_is_on_board(self) -> bool:
        board = self.bus.document.board
        at = self._hovered_hole
        return 0 <= at.col < board.cols and 0 <= at.row < board.rows

    def on_go_to_part(self) -> None:
        """Find a part by its reference, value or package, select it, and put the view on
        it: the command palette on the parts alone (Ctrl+K is everything). It was a dialog
        of its own, a second search that found the same parts a different way."""
        document = self.bus.system_document
        if not circuit_parts(document):
            self.statusBar().showMessage(t("There are no parts on this board yet."), 6000)
            return
        self.command_palette.toggle(frozenset({"part"}))

    #: The status bar's one offered action (``_offer_in_status``), made when first needed.
    _status_offer: QToolButton | None = None
    #: What that button does when it is pressed: the last thing offered.
    _status_offer_act: Callable[[], None] | None = None
    #: The message it was offered beside.
    _status_offer_message = ""

    @property
    def _shown_board(self) -> BoardId:
        """The board the views show: the bus's (``boardbus.BoardBus``). What reads "the
        board" in this window reads ``self.bus.document``, which is this board alone; what
        reads "the circuit" reads ``self.bus.system_document``, every board."""
        return self.bus.board_id

    def _system_in_front(self) -> bool:
        """Whether the Board panel shows the System view rather than a board."""
        return hasattr(self, "board_stack") and self.board_stack.currentWidget() is self.system_view

    def _on_board_picked(self, entry: str) -> None:
        """The strip's pick, or a double-click on System: that board in front, or System."""
        self.close_arrangements()
        if entry == SYSTEM_ENTRY:
            self.board_stack.setCurrentWidget(self.system_view)
            self.system_view.set_document(self.bus.system_document, current_language())
            self._selection_from = "board"
            self._refresh_board_strip()
            self._refresh_status()
            self._schedule_3d_refresh()
            self._refresh_properties()
            return
        if entry != self.bus.board_id:
            self.bus.show(entry)
        self._remember_board_in_front()
        self.board_stack.setCurrentWidget(self.view)
        self.on_bus_changed(self.bus.system_document, None)
        self.view.fit_board()

    def _remember_board_in_front(self) -> None:
        """Keep the board in front for this file, so it comes back in front next time."""
        if self.current_path is not None and self.bus.system_document.boards:
            app_settings().setValue(board_in_front_key(self.current_path), self.bus.board_id)

    def on_add_board(self) -> None:
        """Another board, the size of the one in front and named by its place until somebody
        names it, put in front."""
        result = self.bus.dispatch("board.add", AddBoardPayload(board=self.bus.document.board, name=""))
        if not result.ok:
            self.statusBar().showMessage(refused(result), 8000)
            return
        added = self.bus.system_document.boards[-1].id
        self._on_board_picked(added)
        self.statusBar().showMessage(did(result.description), 6000)

    def move_to_board(
        self, component_id: str, board_id: BoardId, anchor: HoleCoord | None = None
    ) -> DispatchResult:
        """A placed part to another board, its first pin at ``anchor`` there (where it stood
        on its old board, when not given), with the copper that ran to it on the old board
        taken off -- one component.moveToBoard, one undo step."""
        system_doc = self.bus.system_document
        source = next(b for b, c in placed_components(system_doc) if c.id == component_id)
        old = board_document(system_doc, source)
        part = next(c for c in old.components if c.id == component_id)
        copper = conductors_touching(old, component_id, self.lookup)
        result = self.bus.dispatch(
            "component.moveToBoard",
            MoveToBoardPayload(
                id=component_id,
                board=board_id,
                anchor=anchor if anchor is not None else part.anchor,
                conductor_ids=copper,
            ),
        )
        if not result.ok:
            self.statusBar().showMessage(refused(result), 8000)
            return result
        language = current_language()
        message = did(result.description)
        if copper:
            # The copper that ran to it went with it, so the board it left has nets open.
            message += "  ·  " + t("Wire it again: {board}.").format(
                board=board_title(self.bus.system_document, source, language)
            )
        self.statusBar().showMessage(message, 10000)
        if board_id != self.bus.board_id:
            # Not followed: somebody moving five parts off a board one by one is not flipped
            # back and forth five times. Show goes there and picks it.
            self._offer_in_status(
                t("Show"), lambda: self._show_moved_part(board_id, component_id)
            )
        return result

    def _show_moved_part(self, board_id: BoardId, component_id: str) -> None:
        # Undone since it was offered: the part is not there, and the board may not be either.
        placed = placed_components(self.bus.system_document)
        if not any(b == board_id and c.id == component_id for b, c in placed):
            return
        self._on_board_picked(board_id)
        self.go_to_component(component_id)

    def _offer_in_status(self, label: str, act: Callable[[], None]) -> None:
        """A button at the right of the status bar beside the message it belongs to, gone
        when the message is -- timed out, or another one in its place, which is what Undo
        writes: what Show and Undo look like in every editor that has them. Call it once
        the message is up."""
        if self._status_offer is None:
            self._status_offer = QToolButton(self.statusBar())
            self._status_offer.setAutoRaise(True)
            self.statusBar().addPermanentWidget(self._status_offer)
            self.statusBar().messageChanged.connect(self._on_status_message)
            # Connected once, to whatever was offered last: disconnecting a signal with
            # nothing on it is a RuntimeWarning in PySide6, not an exception to suppress.
            self._status_offer.clicked.connect(self._take_status_offer)
        self._status_offer_act = act
        self._status_offer_message = self.statusBar().currentMessage()
        self._status_offer.setText(label)
        self._status_offer.show()

    def _on_status_message(self, text: str) -> None:
        if self._status_offer is not None and text != self._status_offer_message:
            self._status_offer.hide()
            self._status_offer_act = None

    def _take_status_offer(self, _checked: bool = False) -> None:
        if self._status_offer is not None:
            self._status_offer.hide()
        act, self._status_offer_act = self._status_offer_act, None
        if act is not None:
            act()

    def _add_move_to_board(self, menu: QMenu, component_id: str) -> None:
        """Move to Board ▸ each other board, on a placed part, when there is another."""
        system_doc = self.bus.system_document
        source = next((b for b, c in placed_components(system_doc) if c.id == component_id), None)
        others = [b for b in board_ids(system_doc) if b != source]
        if source is None or not others:
            return
        # Parented explicitly: the menu owns it, however long the caller keeps the wrapper.
        submenu = QMenu(t("Move to &Board"), menu)
        menu.addMenu(submenu)
        for board_id in others:
            action = submenu.addAction(board_title(system_doc, board_id, current_language()))
            action.triggered.connect(
                lambda _checked=False, c=component_id, b=board_id: self.move_to_board(c, b)
            )

    def on_add_cable(self, a: CableEnd | None = None) -> None:
        """Add Cable: the dialog, with ``a`` -- a connector picked on System or a board --
        already chosen at one end, then one cable.add."""
        if len(board_ids(self.bus.system_document)) < 2:
            self.statusBar().showMessage(t("A cable joins two boards: add a board first."), 8000)
            return
        dialog = CableDialog(
            self.bus.system_document, self.lookup, free_reference(self.bus.system_document, "W"), a, self
        )
        if _answer(dialog) != QDialog.DialogCode.Accepted:
            return
        ends = dialog.ends()
        if ends is None:
            return
        self.add_cable_between(*ends, ref=dialog.reference.text(), length_mm=dialog.length_mm())

    def add_cable_between(
        self, a: CableEnd, b: CableEnd, *, ref: str | None = None, length_mm: float | None = None
    ) -> DispatchResult:
        """A cable between two connectors with its wires paired by net, as one cable.add --
        and in the status bar how many were paired and how many pins were left for the
        person (the dialog lists which)."""
        document = self.bus.system_document
        pairing = pair_by_net(document, a, b)
        cable = Cable(
            id="",
            ref=(ref or free_reference(document, "W")).strip(),
            a=a,
            b=b,
            wires=pairing.wires,
            length_mm=length_mm,
        )
        result = self.bus.dispatch("cable.add", AddCablePayload(cable=cable))
        if not result.ok:
            self.statusBar().showMessage(refused(result), 8000)
            return result
        message = did(result.description)
        if pairing.unpaired:
            message += "  ·  " + counted(
                len(pairing.unpaired),
                t("{count} pin left unpaired"),
                t("{count} pins left unpaired"),
            )
        self.statusBar().showMessage(message, 8000)
        return result

    def _refresh_board_strip(self) -> None:
        """The strip's entries from the document: shown only when there is a second board."""
        if not hasattr(self, "board_strip"):
            return
        document = self.bus.system_document
        ids = board_ids(document)
        several = len(ids) > 1
        if self.board_strip.isHidden() == several:
            # Only when it changes: setting it every refresh asks the window to lay its
            # panels out again after every edit.
            self.board_strip.setVisible(several)
        if not several:
            if self._system_in_front():
                self.board_stack.setCurrentWidget(self.view)
            self._refresh_title()
            return
        language = current_language()

        def label(board_id: str) -> str:
            size = _board_size_name(board_document(document, board_id).board)
            return f"{board_title(document, board_id, language)}  ·  {size}"

        current = SYSTEM_ENTRY if self._system_in_front() else self.bus.board_id
        self.board_strip.set_entries([(board_id, label(board_id)) for board_id in ids], current)
        if self._system_in_front():
            self.system_view.set_document(document, language)
        self._refresh_title()

    def _board_elsewhere(self, ref: str) -> str | None:
        """The name of the board a part is placed on, when that is not the board shown."""
        document = self.bus.system_document
        found = next((b for b, c in placed_components(document) if c.ref == ref), None)
        if found is None or found == self._shown_board:
            return None
        return board_title(document, found, current_language())

    def _said_it_is_elsewhere(self, ref: str) -> bool:
        """Whether a part is on another board than the one shown -- said in the status bar
        when it is, so a gesture that needs its board is answered rather than dropped."""
        elsewhere = self._board_elsewhere(ref)
        if elsewhere is None:
            return False
        self.statusBar().showMessage(
            t("{ref} is on another board: {board}.").format(ref=ref, board=elsewhere), 6000
        )
        return True

    def _on_board(self, board_id: BoardId, type_: str, payload: object) -> tuple[str, object]:
        """A board command as the bus takes it for ``board_id`` -- a board NAMED, whichever is
        in front: inside ``board.on`` whenever the document has another board, because the
        window's bus sends a bare board command to the board in front. On one board, the
        command as it is."""
        if not self.bus.system_document.boards:
            return type_, payload
        return "board.on", OnBoardPayload(board=board_id, type=type_, payload=payload)

    def go_to_component(self, component_id: str) -> None:
        """Select a part and centre the view on it. Also what the DRC dock wants."""
        component = next(
            (c for c in every_component(self.bus.system_document) if c.id == component_id),
            None,
        )
        if component is None or self._said_it_is_elsewhere(component.ref):
            return
        self.scene.select_components([component_id])
        self.view.look_at(hole_to_screen(component.anchor, self.bus.document.board, self.side))
        self.statusBar().showMessage(
            t("{ref} at {hole}").format(
                ref=component.ref, hole=format_hole(component.anchor, self.bus.document.board)
            ),
            6000,
        )

    def on_cut_mode(self, checked: bool) -> None:
        """Arm or disarm cutting tracks."""
        self.scene.arm_cutting(checked)
        if checked:
            self.statusBar().showMessage(t("Click a hole to cut the strip there; click a cut again to take it back. "
                "Esc ends."),
                0,
            )
        else:
            self.statusBar().clearMessage()

    def _on_cut_armed(self, on: bool) -> None:
        """Keep the menu in step when the scene ends cutting by itself (Esc, right-click,
        or a board that has no tracks to cut)."""
        was = self.act_cut.blockSignals(True)
        self.act_cut.setChecked(on)
        self.act_cut.blockSignals(was)
        self._refresh_mode_banner()

    def _on_cut_made(self, result: Any) -> None:
        if result is None:
            return
        message = did(result.description) if result.ok else refused(result)
        self.statusBar().showMessage(message, 6000)

    def on_measure_mode(self, checked: bool) -> None:
        """Arm or disarm the measuring tool."""
        self.scene.arm_measure(checked)
        if not checked:
            self.statusBar().clearMessage()

    def _on_measure_armed(self, on: bool) -> None:
        """Keep the menu in step when the scene ends measuring by itself (Esc, right-click).

        The action is blocked while it is set, because setChecked re-emits toggled and
        would arm the tool again from inside the disarming -- the same reason every other
        mode reports through its own signal rather than the menu keeping its own answer.
        """
        was = self.act_measure.blockSignals(True)
        self.act_measure.setChecked(on)
        self.act_measure.blockSignals(was)
        self._refresh_mode_banner()

    def _on_measured(self, text: str) -> None:
        """The measurement, live, in the banner over the board (``_mode_banner_text``),
        where the eye already is while a part is held against the board."""
        self._measured = text
        self._refresh_mode_banner()

    def on_stop_tool(self) -> None:
        """Leave whatever mode the board is in. What Escape does, from anywhere.

        Escape is a WINDOW shortcut, so it fires wherever the focus happens to be -- the
        parts list, a filter box -- and it fires before the scene sees the key at all.
        That is why this exists rather than the scene's key handler being enough: the
        handler was unreachable, so a part armed from the library could not be cancelled
        from the keyboard while the hint under the list said "Esc cancels".

        No unchecking here for the BOARD's modes. Each reports itself through its own
        signal, and the menu and toolbar are already kept in step by those -- doing it
        twice is how the two drift apart. The schematic panel has no such signal: it is a
        plain checkable button, so Escape unchecks it directly, and the toggle handler puts
        the sheet back into panning.
        """
        # Only when a mode was actually armed. Escape pressed out of reflex used to wipe
        # whatever the bar was saying -- the routing summary, posted with no timeout so
        # it could be read -- when there was nothing to leave: leave_mode() disarms every
        # mode whether or not it was armed, and each disarm signal clears the bar.
        if self.home_is_showing():
            self.leave_home()
            return
        if not self.command_palette.isHidden():
            self.command_palette.close_palette()
            return
        if self._arrangement_previewing:
            # An arrangement on the board first: Escape is Back to Your Board, as the
            # banner's button says, and a second one puts the cards away.
            self._on_arrangement_picked(0)
            return
        left_something = False
        if self.scene.in_a_mode:
            self.scene.leave_mode()
            left_something = True
        if hasattr(self, "act_sheet_tool") and self.schematic_view.tool != "select":
            self.on_sheet_tool("select")
            left_something = True
        if not left_something and not self.arrangement_strip.isHidden():
            self.close_arrangements()
            return
        if left_something:
            self.statusBar().clearMessage()

    def on_draw_mode(self, kind: str, checked: bool) -> None:
        """Arm or disarm a drawing tool. Only one may be armed at a time.

        Only drawing: arming a tool makes the scene disarm the other three board modes
        itself, and leaving every mode at once is on_stop_tool.
        """
        wanted = kind if checked and kind else ""
        for name, action in self.act_draw.items():
            action.setChecked(name == wanted)
        self.scene.arm_drawing(cast(Any, wanted) if wanted else None)
        if wanted:
            # The banner over the board already says all of this, in the same words. The
            # status line repeats it because the banner is not where a reader of the bar
            # is looking -- and it used to repeat it in English under a Turkish banner.
            two_point = wanted == "top-jumper"
            how = (
                t("click both ends or drag from one to the other, Esc cancels")
                if two_point
                else t("click where it turns or drag pad to pad, Enter or right-click finishes, / flips the corner, Esc cancels")
            )
            self._draw_hint = (
                f"{t('Drawing')} "
                f"{conductor_word(cast(ConductorKind, wanted), self._guide_language())} — {how}"
            )
            self.statusBar().showMessage(self._draw_hint, 0)
        else:
            self.statusBar().clearMessage()

    def _introduce(self, tool: str) -> None:
        """What ``tool`` lays, for the banner, the first time it is armed this session;
        nothing after that, or for a tool with nothing to say."""
        intro = TOOL_INTRODUCTIONS.get(tool)
        if tool and intro is not None and tool not in self._tools_introduced:
            self._tools_introduced.add(tool)
            self._tool_intro = intro()
        else:
            self._tool_intro = ""

    def _on_draw_armed(self, kind: str) -> None:
        """Keep the menu in step when the scene ends drawing by itself (Esc, or Enter on
        nothing drawn) -- and the status line: the hint arming put up outlived the tool,
        saying "Drawing solder trace" through the clicks and selections after it."""
        self._introduce(kind)
        for name, action in self.act_draw.items():
            action.setChecked(name == kind)
        if not kind:
            self._draw_problem = ""
            self._draw_progress = ""
            if self._draw_hint and self.statusBar().currentMessage() == self._draw_hint:
                self.statusBar().clearMessage()
            self._draw_hint = ""
        self._refresh_mode_banner()

    def _copper_phrase(self, kind: ConductorKind, path: Sequence[HoleCoord]) -> str:
        """"solder trace F1 → F3": a conductor as a person points at it."""
        board = self.bus.document.board
        return (
            f"{conductor_word(kind, self._guide_language())} "
            f"{format_hole(path[0], board)} → {format_hole(path[-1], board)}"
        )

    def _draw_problem_text(self, problem: DrawProblem) -> str:
        """What the step being drawn would do wrong, for the banner."""
        hole = format_hole(problem.hole, self.bus.document.board)
        other = (
            self._copper_phrase(problem.other.kind, problem.other.path)
            if problem.other is not None
            else ""
        )
        if problem.kind == "short":
            return t("{hole}: this would join {a} to {b}, a short").format(
                hole=hole, a=problem.nets[0], b=problem.nets[1]
            )
        if problem.kind == "cross":
            return t("{hole}: this would cross {other}, and they would touch").format(
                hole=hole, other=other
            )
        if problem.kind == "joint":
            return t("{hole}: this would lie on {joint}, another net's joint").format(
                hole=hole, joint=problem.joint
            )
        return t("{hole}: this runs along {other}").format(hole=hole, other=other)

    def _on_draw_checked(self, check: DrawCheck | None) -> None:
        """The pointer moved while drawing, or while a handle is held. The banner changes
        only when what it says does: this arrives on every mouse move."""
        problem = check.worst if check is not None else None
        text = self._draw_problem_text(problem) if problem is not None else ""
        if (
            check is not None
            and check.duplicate is not None
            and not self.scene.reshaping
            and self.scene.continuing is None
        ):
            # Laid, it would add nothing -- so nothing it would do wrong is the point either.
            other = self._copper_phrase(check.duplicate.kind, check.duplicate.path)
            text = t("{other} already lies here: Enter adds nothing").format(other=other)
        if self.scene.reshaping or (check is None and not self.scene.armed_draw_kind):
            # A handle's drag is a drag, and says so where a part's drag does.
            self.view.show_drag(text)
            return
        progress = self._draw_progress_text(check)
        if progress or text:
            self._tool_intro = ""
        if text != self._draw_problem or progress != self._draw_progress:
            self._draw_problem = text
            self._draw_progress = progress
            self._refresh_mode_banner()

    def _draw_progress_text(self, check: DrawCheck | None) -> str:
        """Where the conductor being drawn has got to: its ends, how many pads a run
        solders or how long a wire is, and its net -- and, past the length DRC warns a
        pure run lifts its pads on phenolic board at, that Shift+T lays it with a wire in.
        That was said only after the click, by DRC, in English."""
        ahead = self.scene.drawn_ahead
        kind = self.scene.armed_draw_kind
        if len(ahead) < 2 or kind is None:
            return ""
        board = self.bus.document.board
        parts = [f"{format_hole(ahead[0], board)} → {format_hole(ahead[-1], board)}"]
        if kind in ("solder-trace", "solder-trace-wired"):
            parts.append(counted(len(ahead), t("{count} pad"), t("{count} pads")))
        else:
            parts.append(f"{path_length_mm(ahead, board):.0f} mm")
        if check is not None and check.net_id is not None:
            parts.append(self._net_name(check.net_id))
        limit = DEFAULT_DRC_OPTIONS.pad_lifting_max_solder_trace_pads
        if kind == "solder-trace" and board.material in ("FR1", "FR2") and len(ahead) > limit:
            parts.append(t("past {limit} pads Shift+T lays it with a wire in it").format(limit=limit))
        return "  ·  ".join(parts)

    def _on_drawn_already(self, other: Any) -> None:
        """The copper just finished lies exactly over copper already there, so none was
        added. Two identical runs used to go in without a word."""
        phrase = self._copper_phrase(other.kind, other.path)
        self.statusBar().showMessage(
            _sentence(t("Already joined by {other}: nothing added").format(other=phrase)), 8000
        )

    def _on_pick_cycled(self, which: int, count: int) -> None:
        self.statusBar().showMessage(
            t("{which} of {count} here · click again for the next").format(
                which=which, count=count
            ),
            6000,
        )

    def _on_conductor_drawn(self, result: Any) -> None:
        """Say what the copper just laid joined, or what it did wrong.

        It used to say "Done: Add solder-trace F1 to F3" for a run straight through
        another net's pad, and the only sign was the Problems count going up by one. The
        command is right to take it -- a short is DRC's to report -- but the person who
        drew it hears about it now, with the way back.
        """
        if result is None:
            return
        if not result.ok:
            self.statusBar().showMessage(refused(result), 8000)
            return
        drawn = self.scene.last_drawn
        if drawn is None:
            return
        what = self._copper_phrase(*drawn)
        # What happened to it, then what it joined or did wrong: "Drew bare wire G6 → F2: on
        # GND". Three heads by one set of tails, rather than every sentence three times.
        verb = self.scene.last_draw_verb
        if verb == "extended":
            head = t("Extended {what}").format(what=what)
        elif verb == "reshaped":
            head = t("Reshaped {what}").format(what=what)
        else:
            head = t("Drew {what}").format(what=what)
        check = self.scene.last_draw_check
        problem = check.worst if check is not None else None
        board = self.bus.document.board
        if problem is None:
            if check is not None and check.net_id is not None:
                tail = t("on {net}").format(net=self._net_name(check.net_id))
            else:
                tail = t("not on any net yet")
        else:
            hole = format_hole(problem.hole, board)
            other = (
                self._copper_phrase(problem.other.kind, problem.other.path)
                if problem.other is not None
                else ""
            )
            if problem.kind == "short":
                tail = t("it joins {a} to {b} at {hole}, a short. Ctrl+Z takes it back.").format(
                    a=problem.nets[0], b=problem.nets[1], hole=hole
                )
            elif problem.kind == "cross":
                tail = t(
                    "it crosses {other} near {hole}, and they would touch. Ctrl+Z takes it back."
                ).format(other=other, hole=hole)
            elif problem.kind == "joint":
                tail = t(
                    "it lies on {joint} at {hole}, another net's joint. Ctrl+Z takes it back."
                ).format(joint=problem.joint, hole=hole)
            else:
                tail = t("it runs along {other} from {hole}.").format(other=other, hole=hole)
        self.statusBar().showMessage(_sentence(f"{head}: {tail}"), 12000)

    def on_delete(self) -> None:
        """Delete from the menu, or its key from any panel. The sheet takes the key itself when
        it has the keyboard; with only the sheet in sight, this is about what is selected there
        and never about the board behind it."""
        if not self._sheet_has_the_key():
            self.on_delete_selection()
        elif not self.schematic_view.delete_selection():
            self._say_pick_on_the_sheet()

    def _say_pick_on_the_sheet(self) -> None:
        self.statusBar().showMessage(t("Select a symbol on the sheet first."), 5000)

    def on_delete_selection(self) -> None:
        """Delete whatever is selected -- parts, conductors, or both.

        Conductors became selectable for this: before it, a single bad route could only be
        removed by undoing the whole autoroute or re-routing the entire board.
        """
        conductor_ids = self.scene.selected_conductor_ids()
        components = [
            item.comp
            for item in self.scene.component_items.values()
            if item.isSelected()
        ]
        # Labels go without a question: they are words, and Undo brings them back. They go
        # with whatever else is selected, which is then asked about as it always was.
        note_ids = self.scene.selected_board_note_ids()
        if note_ids:
            result = self.bus.dispatch("board.note.delete", DeleteBoardNotesPayload(ids=note_ids))
            if not result.ok:
                self.statusBar().showMessage(refused(result), 8000)
            conductor_ids = self.scene.selected_conductor_ids()
            components = [
                item.comp
                for item in self.scene.component_items.values()
                if item.isSelected()
            ]
            if not conductor_ids and not components:
                return
        if conductor_ids and not components:
            # COPPER GOES WITHOUT A QUESTION, as labels do. Editing copper by hand is mostly
            # deleting a piece and drawing it again, and a dialog in front of every piece
            # was in the way every time; Ctrl+Z is one key away, and the status line says
            # so. Parts keep theirs.
            wanted = set(conductor_ids)
            going = [c for c in self.bus.document.conductors if c.id in wanted]
            label = f"Delete {count_noun(len(conductor_ids), 'conductor')}"
            result = self.bus.dispatch(
                "conductor.deleteMany",
                DeleteConductorsPayload(ids=conductor_ids, label=label),
            )
            if not result.ok:
                self.statusBar().showMessage(refused(result), 8000)
                return
            if len(going) == 1:
                message = _sentence(
                    t("Deleted {what} · Ctrl+Z brings it back").format(
                        what=self._copper_phrase(going[0].kind, going[0].path)
                    )
                )
            else:
                message = t("Deleted {count} conductors · Ctrl+Z brings them back").format(
                    count=len(conductor_ids)
                )
            self.statusBar().showMessage(message, 8000)
            return

        components = self._require_selection(t("delete it"))
        if not components:
            return
        refs = ", ".join(c.ref for c in components)
        # A rubber band that took a part and the two traces on it used to delete the part
        # and keep the traces without a word. Everything selected goes, and the question
        # says so.
        copper_note = (
            "\n\n"
            + counted(
                len(conductor_ids),
                t("The selected conductor goes with them."),
                t("The {count} selected conductors go with them."),
            )
            if conductor_ids
            else ""
        )
        if not self._confirm(
            t("Delete parts"),
            t("Delete {refs}?").format(refs=refs)
            + copper_note
            + "\n\n"
            + t(
                "Other wires and traces are left in place — the checks will point at "
                "anything left dangling."
            ),
            t("Delete"),
        ):
            return
        # ONE command for the parts and the copper selected with them: it was a Ctrl+Z per
        # part and one more for the traces.
        result = (
            self.bus.dispatch("component.delete", DeleteComponentPayload(id=components[0].id))
            if len(components) == 1 and not conductor_ids
            else self.bus.dispatch(
                "component.deleteMany",
                DeleteComponentsPayload(
                    ids=tuple(c.id for c in components), conductor_ids=tuple(conductor_ids)
                ),
            )
        )
        self._report_group(
            result,
            counted(len(components), t("Deleted {count} part"), t("Deleted {count} parts")),
        )

    def _confirm(self, title: str, body: str, verb: str) -> bool:
        """Ask before something destructive, with the SAFE answer under Enter.

        ``QMessageBox.question`` with no buttons named puts Yes under Enter, so a delete
        confirmation answered by reflex was a delete. The button carries the verb rather
        than "Yes", so the dialog can be read from its buttons alone.
        """
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(title)
        box.setText(body)
        go = box.addButton(verb, QMessageBox.ButtonRole.DestructiveRole)
        cancel = box.addButton(t("Cancel"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        theme.mark_destructive(box)
        _answer(box)
        return box.clickedButton() is go

    def on_select_all(self) -> None:
        """Select everything on whichever canvas has the keyboard: the sheet when it does,
        the board otherwise. A text field keeps Ctrl+A for its own text -- Qt gives the
        focused line edit the shortcut first."""
        if self._sheet_has_the_key():
            self.schematic_view.select_all()
            return
        self.scene.select_all()

    def on_toggle_lock_selection(self) -> None:
        components = self._require_selection(t("lock or unlock it"))
        if not components:
            return
        # One shared target state, from the first part: toggling each independently would
        # scatter a mixed selection instead of doing what "lock these" plainly means.
        locking = not components[0].locked
        result = (
            self.bus.dispatch(
                "component.update", UpdateComponentPayload(id=components[0].id, locked=locking)
            )
            if len(components) == 1
            else self.bus.dispatch(
                "component.lockMany",
                LockComponentsPayload(ids=tuple(c.id for c in components), locked=locking),
            )
        )
        done = (
            counted(len(components), t("Locked {count} part"), t("Locked {count} parts"))
            if locking
            else counted(len(components), t("Unlocked {count} part"), t("Unlocked {count} parts"))
        )
        self._report_group(result, done)

    def on_component_properties(self, component_id: str = "") -> None:
        """Part Properties is the Properties panel. F2 puts the keyboard in the selected
        part's Reference; a double-click on a part (``component_id``) selects it and puts
        the keyboard in its Value, which is what somebody double-clicking a resistor came
        to change. It was a dialog with OK, and every field there is a field here."""
        if component_id:
            if tuple(self.scene.selected_component_ids()) != (component_id,):
                self.scene.select_components([component_id])
            self._selection_from = "board"
            self._refresh_properties()
            self.inspector.focus_field("value")
            return
        selected = self._require_selection(t("edit its properties"))
        if len(selected) != 1:
            if selected:
                self.statusBar().showMessage(
                    t("Properties edits one part at a time — select a single part."), 6000
                )
            return
        self._refresh_properties()
        self.inspector.focus_field("ref")

    def _pick_package(
        self, current: str, notice_for: Callable[[str], str] | None = None
    ) -> tuple[str, CatalogPart | None] | None:
        """Another package, picked in the popup under Properties' Change… (``PackagePicker``):
        the package chosen and the catalog part it is, if it is one -- or None."""
        picker = PackagePicker(self.bus.document, self)
        picker.notice_for = notice_for
        picker.select_footprint(current)
        panel = self.properties
        beside = QRect(panel.mapToGlobal(QPoint(0, 0)), panel.size())
        screen = self.screen().availableGeometry()
        picker.move(picker_position(beside, picker.minimumSize(), screen))
        picker.filter.setFocus()
        if _answer(picker) != QDialog.DialogCode.Accepted:
            return None
        chosen = picker.chosen_footprint_id()
        return (chosen, picker.chosen_catalog_part()) if chosen is not None else None

    @staticmethod
    def _what_a_package_brings(
        footprint_id: str,
        part: CatalogPart | None,
        value: str,
        names: PinNames,
        symbol: PartSymbol | None,
    ) -> tuple[str, PinNames, PartSymbol | None, PinRoles | None]:
        """The value and pinout a part has after its package changes: a catalog part's own,
        or, for a bare package, the names of the pins the new package still has.

        And the pin roles to send: a catalog part's, but only in the package they were
        read for -- in another one it is a numbered box (``()``). A bare package sends
        None, which keeps the roles the part has, as its names are kept; ones that no
        longer fit are said by the sheet and the circuit check."""
        if part is not None:
            roles = part.pin_roles if footprint_id == part.footprint_id else ()
            return (part.placed_value or value), part.pin_names, part.symbol, roles
        footprint = get_footprint(footprint_id)
        numbers = {pin.number for pin in footprint.pins} if footprint is not None else set()
        return value, tuple((n, name) for n, name in names if n in numbers), symbol, None

    def on_change_part(self, component_id: str = "") -> bool:
        """Put another package, or another part, on a placed part's holes. True if it did.

        ONE ``component.update``, so it is one undo step, keeping the part's id, its
        reference, its nets and pin 1's hole. What the new package cannot keep is said as
        the rows are walked rather than discovered after: a lead bend was bent to the old
        pins and goes with them, which is what the command does. A locked part is refused
        here, in words, rather than by the command after the choice was made.
        """
        if component_id:
            component = next(
                (c for c in self.bus.document.components if c.id == component_id), None
            )
        else:
            selected = self._require_selection(t("change it"))
            component = selected[0] if len(selected) == 1 else None
        if component is None:
            return False
        if component.locked:
            self.statusBar().showMessage(
                t("{ref} is locked, and a new package would move its pins. Unlock it first "
                  "(Toggle Lock).").format(ref=component.ref),
                8000,
            )
            return False
        bends = sum(
            1
            for c in self.bus.document.conductors
            if c.kind == "lead-bend" and c.component_id == component.id
        )
        board = self.bus.document.board

        def say_where(footprint_id: str) -> str:
            """Where the package highlighted NOW puts its pins: pin 1 stays, and the last
            pin is the one that moves -- or lands off the board, or on a joint."""
            notice = t("Pin 1 stays in {hole}, and every net it is on stays.").format(
                hole=format_hole(component.anchor, board)
            )
            footprint = self.lookup(footprint_id)
            if footprint is not None and len(footprint.pins) > 1:
                last = footprint.pins[-1]
                hole = pin_hole(component, footprint, last.number)
                if hole is None or not (0 <= hole.col < board.cols and 0 <= hole.row < board.rows):
                    notice += " " + t("Pin {pin} would land off the board.").format(pin=last.number)
                else:
                    notice += " " + t("Pin {pin} lands in {hole}.").format(
                        pin=last.number, hole=format_hole(hole, board)
                    )
            notice += " " + t("The wiring is checked again after the change.")
            if bends:
                notice += " " + counted(
                    bends,
                    t("Its {count} lead bend was bent to this package's pins and goes with it."),
                    t("Its {count} lead bends were bent to this package's pins and go with it."),
                )
            return notice

        chosen = self._pick_package(component.footprint_id, say_where)
        if chosen is None:
            return False
        footprint_id, part = chosen
        value, names, symbol, roles = self._what_a_package_brings(
            footprint_id, part, component.value, component.pin_names, component.symbol
        )
        result = self.bus.dispatch(
            "component.update",
            UpdateComponentPayload(
                id=component.id,
                value=value,
                pin_names=names,
                pin_roles=roles,
                symbol=symbol,
                footprint_id=footprint_id,
            ),
        )
        if not result.ok:
            self.statusBar().showMessage(refused(result), 8000)
            return False
        footprint = get_footprint(footprint_id)
        self.statusBar().showMessage(
            t("{ref} is a {part} now.").format(
                ref=component.ref,
                part=footprint_label(footprint.name) if footprint is not None else footprint_id,
            ),
            8000,
        )
        self.scene.select_components([component.id])
        return True

    def on_fit(self) -> None:
        """Fit whichever view has the keyboard: the sheet if it does, else the board.

        The schematic panel had a Fit button and no key, so Ctrl+0 over a sheet that had
        been zoomed into one pin fitted the BOARD behind it.
        """
        if self._sheet_has_the_key():
            self.schematic_view.fit(animate=True)
        else:
            self.view.fit_board(animate=True)

    def on_zoom(self, factor: float) -> None:
        if self._sheet_has_the_key():
            self.schematic_view.zoom_by(factor)
        else:
            self.view.zoom_by(factor)

    def on_flip_board(self) -> None:
        """The other face, with the board seen turning over (``BoardView.turn_over``)."""
        self.view.turn_over(self._flip_board)

    def _flip_board(self) -> None:
        # The view stays on the same PART of the board. The scene is mirrored about the
        # hole span's midpoint, so the point under the middle of the viewport has to be
        # mirrored with it -- otherwise a flip while zoomed in on the left edge showed the
        # right edge, and the part somebody was about to solder was off screen.
        centre = self.view.mapToScene(self.view.viewport().rect().center())
        self.side = "bottom" if self.side == "top" else "top"
        # The drawing turns over with the view: set_side sets the face drawn on as well,
        # and Draw on shows it.
        self.scene.set_side(self.side)
        face_actions = getattr(self, "act_draw_face", None)
        if face_actions is not None:
            face_actions[self.scene.draw_face].setChecked(True)
        span_w, _span_h = hole_span_mm(self.bus.document.board)
        self.view.centerOn(QPointF(span_w - centre.x(), centre.y()))
        # set_side rebuilds the scene, which drops the highlight with everything else.
        self.scene.set_highlighted_nets(self._selected_net_ids())
        # The 3D view turns over with the board. Flipping is the one gesture that is
        # allowed to move the camera (see apply_default_camera), and without it Ctrl+F
        # showed the solder side in 2D and the component side in 3D.
        if self._3d_is_live():
            self.on_reset_3d_camera()
        self._refresh_3d()
        self._refresh_status()

    # -- file ----------------------------------------------------------------

    def on_new(self) -> None:
        """Start a blank design, after asking about anything unsaved.

        THE BOARD IS NOT ASKED HERE, as it is not in New Project: Board Setup came first,
        before there was a circuit to try on any board, and then the Board step asked again
        -- a size picked blind where step 2 tries every stock size with the circuit laid out
        on it. The design starts on the board a blank window starts on, the sheet in front,
        and the Board step chooses; Board ▸ Design the Board is there for anybody who knows.
        """
        if not self._offer_to_save():
            return
        document = create_starter_document(
            DocumentMeta(name=UNTITLED_NAME, created=_now_iso(), modified=_now_iso())
        )
        self.current_path = None
        self._disk_text = None
        self._watch_current_path()
        self.bus = self._new_bus(document)
        self._subscribe_bus()
        self.scene.bus = self.bus
        self._forget_the_previous_document()
        self.on_bus_changed(self.bus.system_document, None)
        self._mark_saved()
        self.view.fit_board()
        self._open_the_schematic_on_an_empty_design()
        self.statusBar().showMessage(
            t("A new design. Draw the circuit; the board it goes on is the next step, tried "
              "with the circuit on it."),
            12000,
        )

    def on_board_from_design(self) -> None:
        """Take this circuit to another board, as a new document: the breadboard it was
        tried on stays in its file, the parts wait in the design, and the window goes
        straight to the question of which board (``on_choose_board``)."""
        current = self.bus.system_document
        if not current.parts and not current.components:
            self.statusBar().showMessage(t("There is no circuit here to take to another board."), 8000)
            return
        if not self._offer_to_save():
            return
        document = design_on_a_new_board(
            current, DocumentMeta(name=UNTITLED_NAME, created=_now_iso(), modified=_now_iso())
        )
        self.current_path = None
        self._disk_text = None
        self._watch_current_path()
        self.bus = self._new_bus(document)
        self._subscribe_bus()
        self.scene.bus = self.bus
        self._forget_the_previous_document()
        self.on_bus_changed(self.bus.system_document, None)
        self._mark_saved()
        self.view.fit_board()
        self.statusBar().showMessage(
            counted(
                len(document.parts),
                t("{count} part waiting in the design: choose the board it goes on."),
                t("{count} parts waiting in the design: choose the board they go on."),
            ),
            8000,
        )
        self.on_choose_board()

    def on_layout_to_solderable(self) -> None:
        """This breadboard's whole layout on a solderable one, as a new document
        (``commands.layout_on_a_solderable_breadboard``): nothing is placed or wired again,
        and the breadboard stays in its file."""
        current = self.bus.document
        if not is_breadboard(current.board):
            self.statusBar().showMessage(
                t("Only a solderless breadboard's layout moves to a solderable one."), 8000
            )
            return
        if not self._offer_to_save():
            return
        document = layout_on_a_solderable_breadboard(
            current, DocumentMeta(name=UNTITLED_NAME, created=_now_iso(), modified=_now_iso())
        )
        self.current_path = None
        self._disk_text = None
        self._watch_current_path()
        self.bus = self._new_bus(document)
        self._subscribe_bus()
        self.scene.bus = self.bus
        self._forget_the_previous_document()
        self.on_bus_changed(self.bus.system_document, None)
        self._mark_saved()
        self.view.fit_board()
        self.statusBar().showMessage(
            t(
                "The same layout on a solderable breadboard: {parts} and {wires}, each on the "
                "holes it had."
            ).format(
                parts=counted(len(document.components), t("{count} part"), t("{count} parts")),
                wires=counted(len(document.conductors), t("{count} wire"), t("{count} wires")),
            ),
            8000,
        )

    def on_design_board(self) -> bool:
        """The board designer (``ui/designer.py``), the one place a board is chosen: a
        family to start from, or the board that is open, tweaked and applied as ONE
        ``board.applyPreset`` -- the grid, its edge connector and its corner holes together,
        one undo step -- and refused in words when a part already down would be stranded.

        True when it was used, which makes the board a board somebody chose, from the menu
        as much as from the Board step: Place on the Board asked "Which board is this going
        on?" straight after a stripboard had been set up by hand. Used unchanged it changes
        nothing -- no undo step, no dirty title. The families the user saves are kept in the
        settings, as the board colour is.
        """
        # Imported when first opened: the designer and the stock-board pictures it draws
        # were 3 to 5 ms of every start, for a dialog most starts never open.
        from .designer import BoardDesigner, load_user_families, store_user_families

        settings = app_settings()
        document = self.bus.document
        current = (document.board, document.edge_connectors, document.mounting_holes)

        def apply(design: BoardDesign) -> str | None:
            if (design.board, design.edge_connectors, design.mounting_holes) == current:
                return None
            payload = self._taking_up(
                ApplyBoardPresetPayload(
                    board=design.board,
                    edge_connectors=design.edge_connectors,
                    mounting_holes=design.mounting_holes,
                    label=_board_label(design.board),
                )
            )
            if payload is None:
                return t("Not applied: the board on the document is as it was.")
            result = self.bus.dispatch("board.applyPreset", payload)
            if not result.ok:
                return (
                    f"{refused(result)} "
                    + t("Move or delete whatever is in the way and try again.")
                )
            self.view.fit_board()
            return None

        dialog = BoardDesigner(
            self,
            base=document.board,
            lookup=self.lookup,
            saved=load_user_families(settings),
            apply=apply,
            features=(document.edge_connectors, document.mounting_holes),
        )
        accepted = _answer(dialog) == QDialog.DialogCode.Accepted
        store_user_families(settings, dialog.saved)
        if accepted:
            self._board_chosen = True
            self._refresh_workflow()
        return accepted

    def _select_nothing(self) -> None:
        """Let go of the selection on the board and the sheet, so Properties shows where
        the work stands (``inspector._StepCard``). After Place and Auto-wire, which change
        the whole board: the part last added on the sheet stayed selected through both, and
        Properties went on describing it as if it were what had just been done."""
        self.scene.clearSelection()
        self.schematic_view.set_selection([])
        self._selection_from = "board"
        self._refresh_properties()

    def on_rename_board(self) -> None:
        """Name the board -- the title its guide, its schematic and its project carry --
        in Properties, where the board is shown when nothing is selected: the selection is
        let go and the keyboard put in the board's Name. Through ``document.rename`` like
        any other edit, so it undoes. A board never named is named after its file on the
        first save (``_save_to``)."""
        self._select_nothing()
        self.inspector.focus_field("name")

    def on_board_features(self) -> None:
        """Mounting holes and edge connectors, in Properties on the board, where Board
        Features was a dialog (``ui/boardfeatures.py``): the selection let go, the board
        shown, and its holes and connectors scrolled into view. Each change there is a
        command of its own, and the board redraws beside it."""
        self._select_nothing()
        self.inspector.open_board_settings()
        self.dock_properties.show()
        self.dock_properties.raise_()
        features = self.inspector.board_editor.features
        features.set_open(True, emit=True)
        self.properties.scroller.ensureWidgetVisible(features.heading, 0, 0)
        features.mount_diameter.setFocus(Qt.FocusReason.ShortcutFocusReason)

    # -- the files you were last working on -----------------------------------

    #: How many to keep. Eight is one screenful of menu and about as far back as anyone
    #: recognises a file name.
    RECENT_LIMIT = 8

    def _recent_paths(self) -> list[str]:
        stored = app_settings().value(RECENT_FILES_KEY, [])
        # QSettings hands back whatever the platform store round-tripped: a list on most
        # of them, a bare string when exactly one entry was saved, None when the key is
        # missing. All three have to become a list here or the menu builder inherits the
        # problem.
        if isinstance(stored, str):
            return [stored]
        if not isinstance(stored, list):
            return []
        return [str(entry) for entry in stored if entry]

    def _remember_path(self, path: Path) -> None:
        """Put a file at the top of the recent list, dropping any earlier mention of it."""
        resolved = str(path.resolve())
        kept = [entry for entry in self._recent_paths() if entry != resolved]
        app_settings().setValue(
            RECENT_FILES_KEY, [resolved, *kept][: self.RECENT_LIMIT]
        )
        self._refresh_recent_menu()

    # -- projects -------------------------------------------------------------
    #
    # A PROJECT IS A DIRECTORY, and the board inside it is an ordinary .perf (project.py
    # argues the whole case). Nothing here changes what a document is or how it is saved;
    # it puts the files that belong together in one place and keeps the generated half of
    # them up to date, which is the point at which a board stops being one file.

    def _refresh_examples_menu(self) -> None:
        self.menu_examples.clear()
        # The one Home says to start with is first here too. It stands in a folder of its own,
        # and reading only the files beside that folder left it out of this menu.
        boards = sorted(example_paths(), key=lambda path: (path.stem != WALKTHROUGH, path.stem))
        for path in boards:
            action = self.menu_examples.addAction(path.stem)
            action.setProperty(PALETTE_KIND, "example")
            action.setToolTip(
                t("Opens as a new, untitled board: Save asks where your copy goes.")
            )
            action.triggered.connect(lambda _checked=False, p=path: self.on_open_example(p))
        self.menu_examples.setEnabled(bool(boards))

    def on_open_example(self, path: Path) -> None:
        """Open a shipped example as a new, UNTITLED board.

        Untitled on purpose. The file lives inside the application -- in a packaged build, in
        a folder unpacked for this run only -- so saving over it would change the example
        for everybody, or be lost at exit. Save asks where the copy goes, like a new board.
        """
        if not self._offer_to_save():
            return
        text, problem = read_document_text(path)
        if text is None:
            QMessageBox.critical(
                self, t("Open failed"), problem or t("Could not read the file.")
            )
            return
        result = persist.deserialize_document(text)
        if not result.ok:
            QMessageBox.critical(self, t("Open failed"), loadproblem.explain(path, text, result))
            return
        self.current_path = None
        self._disk_text = None
        self._watch_current_path()
        self.bus = self._new_bus(
            _named_in_the_windows_language(result.document), example=path
        )
        self._subscribe_bus()
        self.scene.bus = self.bus
        self._forget_the_previous_document()
        self.on_bus_changed(self.bus.system_document, None)
        self._mark_saved()
        self.view.fit_board()
        self._show_what_the_document_has()
        if self.bus.system_document.boards:
            # An example of several boards opens on all of them and the cables between --
            # the one view that says what it is; a board of it is a click away.
            self._on_board_picked(SYSTEM_ENTRY)
        self.statusBar().showMessage(
            t("Opened the example {name}. Save keeps a copy of your own.").format(
                name=path.stem
            ),
            10000,
        )

    def _ask_name(self, title: str, label: str, text: str, verb: str) -> tuple[str, bool]:
        """``QInputDialog.getText``, with the accepting button saying what it does: the
        static one can only say OK."""
        asker = QInputDialog(self)
        asker.setWindowTitle(title)
        asker.setLabelText(label)
        asker.setTextValue(text)
        asker.setOkButtonText(verb)
        asker.setCancelButtonText(t("Cancel"))
        accepted = _answer(asker) == QDialog.DialogCode.Accepted
        return asker.textValue(), accepted

    def on_new_project(self) -> None:
        """Name a project, give it a folder, and start in the schematic.

        A DIRECTORY IS CREATED AND THE DOCUMENT IS SAVED IMMEDIATELY, which is the whole
        difference between this and File ▸ New Board. An untitled board has nowhere to
        autosave to, nowhere to put a build guide and nothing to put in the recent list --
        every one of which starts working the moment it has a home.

        THE BOARD IS NOT ASKED HERE. It used to be, before there was a circuit to try on
        it, and then the Board step asked again: a breadboard chosen twice, and a perfboard
        size picked blind where step 2 would have tried every stock size with the circuit
        laid out on it. The project starts on the board a blank window starts on, and the
        Board step chooses -- a breadboard or a stripboard through its Other Board button.
        """
        if not self._offer_to_save():
            return
        name, ok = self._ask_name(
            t("New Project"), t("What is this board called?"), t("My Board"), t("Create Project")
        )
        if not ok or not name.strip():
            return
        folder = project_name(name)

        parent_str = QFileDialog.getExistingDirectory(
            self, t("Where should the project go?"), str(self._project_home())
        )
        if not parent_str:
            return
        app_settings().setValue(PROJECT_HOME_KEY, parent_str)
        directory = Path(parent_str) / folder
        if directory.exists() and any(directory.iterdir()):
            QMessageBox.warning(
                self,
                t("That folder is not empty"),
                t("{path} already has something in it. Pick another place, or another name.")
                .format(path=directory),
            )
            return

        document = create_starter_document(
            DocumentMeta(name=name.strip(), created=_now_iso(), modified=_now_iso())
        )

        try:
            directory.mkdir(parents=True, exist_ok=True)
        except OSError as err:
            QMessageBox.critical(
                self,
                t("Could not make the folder"),
                t("Could not write {path}: {reason}").format(
                    path=directory, reason=loadproblem.reason(err)
                ),
            )
            return

        self.current_path = directory / f"{folder}{DOCUMENT_SUFFIX}"
        self._disk_text = None
        self.bus = self._new_bus(document)
        self._subscribe_bus()
        self.scene.bus = self.bus
        self._forget_the_previous_document()
        self.on_bus_changed(self.bus.system_document, None)
        if not self._save_to(self.current_path):
            return
        self._watch_current_path()
        self.view.fit_board()
        self._open_the_schematic_on_an_empty_design()
        self.statusBar().showMessage(
            t(
                "New project in {path}. Draw the circuit; the board it goes on is the next "
                "step, tried with the circuit on it."
            ).format(path=directory),
            12000,
        )

    def on_open_project(self) -> None:
        """Open the board inside a project directory.

        Refuses a directory with two boards in it rather than guessing which one was
        meant. That guess belongs to nobody but the user, and a dialog that makes it
        silently opens the wrong board on the day it matters.
        """
        if not self._offer_to_save():
            return
        directory_str = QFileDialog.getExistingDirectory(
            self, t("Open a project"), str(self._project_home())
        )
        if not directory_str:
            return
        directory = Path(directory_str)
        app_settings().setValue(PROJECT_HOME_KEY, str(directory.parent))
        try:
            names = [entry.name for entry in directory.iterdir()]
        except OSError as err:
            QMessageBox.critical(
                self,
                t("Could not open the project"),
                t("Cannot open {path}: {reason}.").format(
                    path=directory, reason=loadproblem.reason(err)
                ),
            )
            return
        document = document_in(names)
        if document is None:
            QMessageBox.warning(
                self,
                t("Not a project"),
                t(
                    "A project is a folder built around exactly one board. {path} has "
                    "{count} of them."
                ).format(path=directory, count=len([n for n in names if n.endswith(DOCUMENT_SUFFIX)])),
            )
            return
        self._load_path(directory / document)

    def on_save_project(self) -> bool:
        """Save the board and rewrite everything the tool generates from it.

        The eight generated files land in ``outputs/`` beside the board, and every one of
        them is rewritten from the document -- so nothing in there is worth editing and
        nothing in there is lost by deleting it. That is why they are in a subdirectory
        rather than beside the board: a folder where half the files are yours and half are
        the tool's is a folder nobody dares tidy.

        A document with no path is saved first, through the ordinary dialog, because a
        project needs somewhere to be.
        """
        if self.current_path is None and not self.on_save_as():
            return False
        assert self.current_path is not None

        document = self.bus.system_document
        # Rendered before anything is written -- see _render_step_images, which is also why
        # a machine with no offscreen GL saves a guide without pictures rather than
        # crashing from inside Save, the one place that must not happen.
        images = self._render_step_images(document, build_guide(document, self.lookup)) or {}
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            try:
                result = write_project(
                    self.current_path,
                    document,
                    persist.serialize_document(self._stamped(document)),
                    self.lookup,
                    self.scene,
                    images,
                    self._guide_language(),
                )
            except OSError as err:
                QMessageBox.critical(
                    self,
                    t("Could not save the project"),
                    t("The board itself: {err}").format(err=loadproblem.reason(err)),
                )
                return False
        finally:
            QApplication.restoreOverrideCursor()

        self._disk_text = self.current_path.read_text(encoding="utf-8")
        self._mark_saved()
        self._remember_path(self.current_path)
        note = ""
        if result.skipped:
            note = "; " + t("{count} not written").format(count=len(result.skipped))
        self.statusBar().showMessage(
            counted(
                len(result.written),
                t("Project saved to {path}: the board and {count} generated file{note}"),
                t("Project saved to {path}: the board and {count} generated files{note}"),
                path=result.directory,
                note=note,
            ),
            0,
        )
        if result.skipped:
            # Named rather than counted, because each line is a file somebody may be
            # looking for, and "the schematic has no parts yet" is an answer.
            lines = "\n".join(f"  • {name} — {why}" for name, why in result.skipped)
            QMessageBox.information(
                self,
                t("Some files were not written"),
                t("Everything else is saved. These had nothing to write:\n\n{lines}").format(
                    lines=lines
                ),
            )
        return True

    def _project_home(self) -> Path:
        """Where a project dialog opens: beside the current board, or the last one used,
        else the user's documents -- as every other file dialog does. It was the home
        folder, so the first project of everybody who had never made one went in beside
        AppData and the dotfiles."""
        if self.current_path is not None:
            return self.current_path.parent.parent
        stored = app_settings().value(PROJECT_HOME_KEY, "")
        if isinstance(stored, str) and stored and Path(stored).is_dir():
            return Path(stored)
        return _user_documents()

    def _refresh_recent_menu(self) -> None:
        """Rebuild the submenu from the stored list, skipping files that are gone.

        Skipped rather than shown greyed out: a list of names that no longer open anything
        is a list you stop reading, and the file was moved by the user, not lost by us.
        """
        menu = self.menu_recent
        menu.clear()
        existing = [Path(entry) for entry in self._recent_paths() if Path(entry).is_file()]
        if not existing:
            empty = menu.addAction(t("(nothing yet)"))
            empty.setEnabled(False)
            return
        for index, path in enumerate(existing, start=1):
            # &1..&8: the accelerator is the position, so it is stable while the names
            # underneath it are not.
            action = menu.addAction(f"&{index}  {path.name}")
            action.setToolTip(str(path))
            action.setProperty(PALETTE_KIND, "file")
            action.triggered.connect(lambda _checked=False, p=path: self.on_open_recent(p))
        menu.addSeparator()
        menu.addAction(t("&Clear List")).triggered.connect(self.on_clear_recent)

    def on_open_recent(self, path: Path) -> None:
        if not self._offer_to_save():
            return
        self._load_path(path)

    def on_clear_recent(self) -> None:
        app_settings().setValue(RECENT_FILES_KEY, [])
        self._refresh_recent_menu()

    def _documents_folder(self) -> Path:
        """Where Open, Save As and Import start: beside this board, else beside the board
        opened last, else the user's documents.

        NEVER THE FOLDER THE PROCESS STARTED IN, which is what it was. From a terminal that
        is wherever somebody happened to be; from the Start menu it is the folder the
        application is installed in, so the first board anybody saved went in beside the
        program -- or failed, under Program Files -- and Open showed them the program's own
        files.
        """
        if self.current_path is not None:
            return self.current_path.parent
        for entry in self._recent_paths():
            folder = Path(entry).parent
            if folder.is_dir():
                return folder
        return _user_documents()

    def on_open(self) -> None:
        if not self._offer_to_save():
            return
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            t("Open a board"),
            str(self._documents_folder()),
            t("Perfboard Studio documents (*.perf)"),
        )
        if not path_str:
            return
        self._load_path(Path(path_str))

    # -- the file, watched -----------------------------------------------------
    #
    # PLAN.md §9.3: the project file is agent-friendly precisely so that an agent that
    # only writes files still works. Without this the window is the one participant that
    # does not notice -- a Claude Code session edits the .perf, the board on screen goes
    # quietly stale, and the next save overwrites everything the agent did.
    #
    # A reload is not always the right answer, so the rule is stated rather than guessed:
    # a window with NO unsaved edits reloads itself, and a window with them says the file
    # changed and leaves the decision alone. Losing someone's work to a background event
    # is the one outcome that must not happen.

    #: Editors and agents write in bursts -- truncate, write, rename -- and each step is a
    #: change event. Reloading on the first would read a half-written file.
    _WATCH_SETTLE_MS = 250

    def _watch_current_path(self) -> None:
        """Watch the open document, and only it."""
        watcher = self._file_watcher
        if watcher is None:
            return
        for watched in watcher.files():
            watcher.removePath(watched)
        if self.current_path is not None and self.current_path.exists():
            watcher.addPath(str(self.current_path))

    def _on_file_changed(self, _path: str) -> None:
        # Re-armed on every event: a write that replaces the file rather than editing it
        # in place -- which is what most editors and every atomic writer do -- leaves Qt
        # watching an inode nobody will write to again.
        self._watch_timer.start(self._WATCH_SETTLE_MS)

    def _reload_if_changed(self) -> None:
        path = self.current_path
        if path is None:
            return
        if self._planner_running:
            # Not under a running planner: it captured the document it is planning
            # against, and swapping the bus now would commit that plan into a different
            # board. Looked at again once the planner has returned.
            self._watch_timer.start()
            return
        self._watch_current_path()
        text, problem = read_document_text(path)
        if text is None:
            self.statusBar().showMessage(
                t("{name} changed on disk but could not be read: {problem}").format(
                    name=path.name, problem=problem
                ),
                8000,
            )
            return
        if text == self._disk_text:
            return  # Our own save, or a write that changed nothing.

        if self.is_modified:
            # Not reloaded, and not silently ignored either. The file and the window have
            # both moved and only the person in front of it can say which one is right.
            self.statusBar().showMessage(
                t(
                    "{name} changed on disk, and this window has unsaved edits. "
                    "File ▸ Reload from Disk to take the file's version."
                ).format(name=path.name),
                0,
            )
            return
        # The undo history goes with the document, and the manual reload warns about it
        # in a dialog; the automatic one has to at least say so.
        self._load_path(
            path,
            reason=t("Reloaded {name}: it changed on disk, and the undo history went with it").format(
                name=path.name
            ),
        )

    def on_reload(self) -> None:
        """Take the version on disk, discarding whatever is in the window."""
        path = self.current_path
        if path is None:
            self.statusBar().showMessage(t("This board has never been saved, so there is "
                                         "nothing on disk to reload."), 6000)
            return
        if self.is_modified and not self._confirm(
            t("Reload from disk?"),
            t(
                "Discard the unsaved changes in this window and load {name} as it is "
                "on disk?"
            ).format(name=path.name)
            + "\n\n"
            + t(
                "This cannot be undone: reloading replaces the document, and the undo "
                "history with it."
            ),
            t("Reload"),
        ):
            return
        self._load_path(path, reason=t("Reloaded {name}").format(name=path.name))

    def _load_path(self, path: Path, reason: str = "") -> None:
        # The file dialog only offers files that exist, but it does not guarantee one is
        # still there, still readable, or actually text by the time it is opened -- and an
        # unhandled read error here would take the whole window down over a bad pick.
        text, problem = read_document_text(path)
        if text is None:
            QMessageBox.critical(
                self,
                t("Open failed"), problem or t("Could not read the file."))
            return
        result = persist.deserialize_document(text)
        if not result.ok:
            QMessageBox.critical(self, t("Open failed"), loadproblem.explain(path, text, result))
            return
        self.current_path = path
        self._disk_text = text
        self.bus = self._new_bus(result.document)
        self._subscribe_bus()
        self.scene.bus = self.bus
        self._forget_the_previous_document()
        self.on_bus_changed(self.bus.system_document, None)
        # The viewport is left alone on a reload: somebody watching an agent work is
        # looking at a particular corner of the board, and refitting on every write would
        # snatch it back to the whole board a dozen times a minute.
        if not reason:
            self.view.fit_board()
            self._show_what_the_document_has()
        note = (
            " " + counted(len(result.warnings), t("({count} warning)"), t("({count} warnings)"))
            if result.warnings
            else ""
        )
        self.statusBar().showMessage(
            f"{reason or t('Loaded {name}').format(name=path.name)}{note}", 8000
        )
        self._mark_saved()
        self._remember_path(path)
        self._watch_current_path()
        self.say_what_was_not_understood(path.name, result.warnings)

    def say_what_was_not_understood(self, name: str, warnings: Sequence[str]) -> None:
        """The warnings a file opened with, and nothing where it had none.

        The warnings themselves, not just their number: each one is something in the file
        that was read differently from how it was written -- a diagonal trace step, a
        property nothing knows -- and a count in the status bar told the user only that
        there was something they could not see."""
        if not warnings:
            return
        shown = "\n".join(f"  • {say(w)}" for w in warnings[:12])
        if len(warnings) > 12:
            shown += "\n  • " + t("…and {count} more").format(count=len(warnings) - 12)
        QMessageBox.warning(
            self,
            t("Opened with warnings"),
            t("{name} loaded, but not all of it was understood:").format(name=name)
            + "\n\n"
            + shown,
        )

    def _forget_the_previous_document(self) -> None:
        """State the window keeps ABOUT a document, cleared when a different one arrives.

        Net ids are document-local -- every board has a ``net-1`` -- so the record of
        which nets were routed for a position a part has since left was carrying over
        from one file to the next, and Ctrl+R on a freshly opened board asked about
        re-routing nets nobody had touched.
        """
        # A document arriving is the answer to what Home asks, whichever door it came
        # through. Home's own cards leave it first, but File > Examples, Ctrl+O, Ctrl+N and
        # the command palette all reach the window with Home still in front -- and the
        # board opened behind it, with nothing on the screen saying so.
        if hasattr(self, "_central_stack"):
            self.leave_home()
        self._nets_from_old_layout.clear()
        self._schematic_ref = None
        self._described_here.clear()
        self._place_seed = 0
        # Nobody has chosen the NEW document's board -- unless it has parts on it, which
        # ``workflow_steps`` already counts as chosen.
        self._board_chosen = False
        self._circuit_left = False
        self._guide_opened = False
        self._save_declined = False
        self._other_boards_checked.clear()
        self._judged = None
        self._placement_ready = None
        self._unsaved_progress = set()
        # A search typed over the last document -- "9V" -- is not what the next one needs,
        # and the Library opened on the new one showing two parts out of hundreds.
        if hasattr(self, "library_filter"):
            self.library_filter.clear()

    # -- nets, entered by hand -----------------------------------------------
    #
    # The other half of the netlist story. Import replaces the whole netlist because that
    # is what re-exporting a schematic means; these edit it, one decision at a time, on a
    # board where the pins are already in front of you.

    def on_new_net(self) -> None:
        """A net under its next free name, selected, its Name in Properties ready to be
        typed over, and the board straight into clicking its pins.

        Arming the pin mode is not a convenience: naming a net and then hunting for the
        command that fills it would be two decisions where the user made one. There is no
        form first -- the name it gets is a fine name until a better one is typed, and a
        form that could be refused was a form that came back.
        """
        name = next_net_name(self.bus.document)
        result = self.bus.dispatch("net.add", AddNetPayload(name=name))
        if not result.ok:
            self.statusBar().showMessage(refused(result), 8000)
            return
        net = next((n for n in self.bus.document.nets if n.name == name), None)
        if net is None:  # pragma: no cover - the command just made it
            return
        self._select_net(net.id)
        self.scene.arm_net_pins(net.id)
        self.inspector.focus_field("name")

    # -- the two-click connect tool -------------------------------------------

    def _sheet_has_the_key(self) -> bool:
        """Whether a key the two canvases share is the sheet's: it has the keyboard, or the
        keyboard is on neither -- in the Library after a part is added, say -- and the sheet is
        the one in sight. Asked of the keyboard alone, Ctrl+A or a paste there went to the board
        behind the sheet."""
        # The window's focus widget, so the board's viewport counts as the board. A canvas
        # behind another tab cannot take the keyboard at all: setFocus() on it leaves the
        # keyboard elsewhere, which is the case the canvas in sight answers.
        if not hasattr(self, "schematic_view"):
            return False
        focus = self.focusWidget()
        on_board = focus is not None and (focus is self.view or self.view.isAncestorOf(focus))
        return self.schematic_view.hasFocus() or (
            not on_board and self.schematic_is_showing() and not self.board_is_showing()
        )

    def on_connect_tool(self, checked: bool) -> None:
        """Connect, on whichever canvas has the keyboard: the sheet's when it does, the
        board's otherwise -- one key, C, for the one gesture the two canvases share, as
        Select All and Fit are. Two actions on one key would be an ambiguous shortcut,
        which Qt answers by doing nothing.

        With the keyboard on neither canvas, the one in sight: a new design opens on the
        sheet, and C pressed with the keyboard in the parts list or on a panel's tab armed
        the board's tool behind it."""
        if self._sheet_has_the_key():
            # The board's tool is left as it was; the toggle the key made goes back.
            self.act_connect.setChecked(self.scene.connect_armed)
            self.on_sheet_tool("select" if self.schematic_view.tool == "wire" else "wire")
            return
        self.scene.arm_connect(checked)

    def _on_connect_armed(self, on: bool) -> None:
        self._introduce("connect" if on else "")
        self.act_connect.setChecked(on)
        self._refresh_mode_banner()
        if on:
            self.statusBar().showMessage(t("Click a pin, then the pin it joins. Neither on a net yet? One gets made. "
                "Esc cancels."),
                0,
            )
        else:
            self.statusBar().clearMessage()

    def _on_connect_progress(self, picked: list[Any]) -> None:
        if picked:
            self._tool_intro = ""
        self._refresh_mode_banner()
        if picked:
            self.statusBar().showMessage(
                t("From {pin} — click the pin it joins.").format(pin=picked[0]), 0
            )

    def _on_pins_connected(self, result: Any) -> None:
        if result is None:
            return
        message = did(result.description) if result.ok else refused(result)
        self.statusBar().showMessage(message, 6000)

    def on_add_pins_to_net(self) -> None:
        net_id = self._one_selected_net()
        if net_id is None:
            return
        self.scene.arm_net_pins(net_id)

    def on_finish_adding_pins(self) -> None:
        self.scene.commit_net_pins()

    def on_edit_net(self) -> None:
        net_id = self._one_selected_net()
        if net_id is not None:
            self._edit_net(net_id)

    def _edit_net(self, net_id: NetId) -> None:
        """A net's name, class and what it carries: the net in Properties, its Name ready to
        type, for the panel's Edit Net and a right-click on the wire itself alike."""
        if not any(n.id == net_id for n in self.bus.document.nets):
            return
        self._select_net(net_id)
        self.inspector.focus_field("name")

    def on_disconnect_pins(self) -> None:
        """Take the pins selected in the Nets panel off their nets.

        One command per net, so disconnecting three pins of GND is a single undo step
        even when the selection spans two nets.
        """
        picked = self._selected_pins()
        if not picked:
            self.statusBar().showMessage(t("Select the pins to disconnect in the Nets panel — expand a net to see "
                "them."),
                6000,
            )
            return
        by_net: dict[NetId, list[NetNode]] = {}
        for net_id, ref, pin in picked:
            by_net.setdefault(net_id, []).append(NetNode(component_ref=ref, pin=pin))
        results = [
            self.bus.dispatch(
                "net.disconnect", DisconnectPinsPayload(id=net_id, nodes=tuple(nodes))
            )
            for net_id, nodes in by_net.items()
        ]
        self._report_refusals(
            results,
            counted(len(picked), t("Disconnected {count} pin"), t("Disconnected {count} pins")),
        )

    def on_delete_net(self) -> None:
        net_id = self._one_selected_net()
        if net_id is not None:
            self._delete_net(net_id)

    def _delete_net(self, net_id: NetId) -> None:
        net = next((n for n in self.bus.document.nets if n.id == net_id), None)
        if net is None:
            return
        # The copper is the part a person will not expect to survive, so it is said here
        # rather than discovered afterwards.
        freed = sum(1 for c in self.bus.document.conductors if c.net_id == net.id)
        note = (
            "\n\n"
            + counted(
                freed,
                t(
                    "{count} conductor already laid for it stays on the board, and Redo "
                    "Wiring and Remove Out-of-Date Wiring leave it alone from then on."
                ),
                t(
                    "{count} conductors already laid for it stay on the board, and Redo "
                    "Wiring and Remove Out-of-Date Wiring leave them alone from then on."
                ),
            )
            if freed
            else ""
        )
        if not self._confirm(
            t("Delete net"), t("Delete net {name}?").format(name=net.name) + note, t("Delete")
        ):
            return
        result = self.bus.dispatch("net.delete", DeleteNetPayload(id=net.id))
        if not result.ok:
            self.statusBar().showMessage(refused(result), 8000)

    # -- the pin-picking session, reported as it goes -------------------------

    def _on_net_pins_armed(self, net_id: str) -> None:
        self.act_finish_pins.setEnabled(bool(net_id))
        self._refresh_mode_banner()
        if not net_id:
            self.statusBar().clearMessage()
            return
        self.statusBar().showMessage(f"{self._pin_session_prefix(net_id)} — {t(self.PIN_HINT)}", 0)

    def _on_net_pins_changed(self, labels: list[Any]) -> None:
        self._refresh_mode_banner()
        net_id = self.scene.armed_net_id
        if not net_id:
            return
        picked = ", ".join(str(label) for label in labels) if labels else t("no pins yet")
        self.statusBar().showMessage(
            f"{self._pin_session_prefix(net_id)}: {picked} — {t(self.PIN_HINT)}", 0
        )

    def _on_net_pin_rejected(self, reason: str) -> None:
        """A refused click keeps the hint beside it rather than replacing it.

        A timed message would expire back to an empty status bar and take the "Enter
        finishes" line with it, in the middle of a session that is still running.
        """
        hint = f" — {t(self.PIN_HINT)}" if self.scene.armed_net_id else ""
        self.statusBar().showMessage(f"{reason}{hint}", 0)

    def _on_net_pins_committed(self, result: Any) -> None:
        if result is None:
            return
        message = (
            did(result.description) if result.ok else refused(result)
        )
        self.statusBar().showMessage(message, 8000)

    #: Said at every stage of a pin session, because the two ways out of a mode are the
    #: thing a person needs and the thing a mode never says.
    PIN_HINT = "Enter or right-click finishes, Esc cancels"

    def _pin_session_prefix(self, net_id: str) -> str:
        return f"{t('Adding pins to')} {self._net_name(net_id)}"

    def _net_name(self, net_id: str) -> str:
        return next((n.name for n in self.bus.document.nets if n.id == net_id), net_id)

    def _one_selected_net(self) -> NetId | None:
        net_ids = self._selected_net_ids()
        if len(net_ids) != 1:
            self.statusBar().showMessage(t("Select one net in the Nets panel first."), 6000)
            return None
        return net_ids[0]

    def _select_net(self, net_id: NetId) -> None:
        tree = self.nets_tree
        tree.clearSelection()
        for index in range(tree.topLevelItemCount()):
            item = tree.topLevelItem(index)
            if item is not None and item.data(0, ROLE_NET_ID) == net_id:
                item.setSelected(True)
                tree.setCurrentItem(item)
                return

    # -- netlist import ------------------------------------------------------

    def on_import_netlist(self) -> None:
        """Bring in the schematic's intent, which is how connections get defined at all.

        ONE OF THE TWO WAYS IN, and the one for a circuit that already exists somewhere else;
        the other is drawing it on the sheet. The parser and the ``netlist.import`` command
        both existed from the first commit with nothing able to reach them, so for a while
        nets could only arrive by hand-editing a .perf file.
        """
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            t("Import KiCad netlist or schematic"),
            str(self._documents_folder()),
            t(
                "KiCad files (*.net *.kicad_sch);;KiCad netlists (*.net);;"
                "KiCad schematics (*.kicad_sch);;All files (*)"
            ),
        )
        if not path_str:
            return
        self.import_netlist_from(Path(path_str), review_mappings=True)

    def import_netlist_from(self, path: Path, *, review_mappings: bool = False) -> None:
        """The import itself, without the file dialog in front of it.

        Split out because a netlist can arrive two ways -- chosen from the menu, or
        dropped on the window -- and a drop that imported through a second, similar-looking
        code path would eventually stop reporting the warnings this one does.
        """
        text, problem = read_document_text(path)
        if text is None:
            QMessageBox.critical(
                self,
                t("Import failed"), problem or t("Could not read the file."))
            return
        try:
            if path.suffix.lower() == ".kicad_sch" or text.lstrip().startswith("(kicad_sch"):
                base_dir = path.parent

                def _load_sheet(sheet_file: str) -> str | None:
                    candidate = base_dir / sheet_file
                    sheet_text, _err = read_document_text(candidate)
                    return sheet_text

                imported = parse_kicad_schematic(text, sheet_loader=_load_sheet)
            else:
                imported = parse_kicad_netlist(text)
        except ValueError as err:
            QMessageBox.critical(
                self,
                t("Import failed"), loadproblem.explain_import(path, text, err))
            return

        # Read for what it says about each part -- its footprint, its value, what its pins are
        # called -- and renumbered where the schematic's symbol and the real part number
        # their pins differently. See parsers.kicad_parts.
        plan = plan_import(imported, self.bus.document, self.lookup)
        if review_mappings and plan.suggestions:
            wizard = KicadImportDialog(self, imported, plan, self.lookup, path.name)
            if _answer(wizard) != QDialog.DialogCode.Accepted:
                return
            plan = wizard.updated_plan()
        # Compare against parts ALREADY in the document before adding brand-new ones, so
        # newly added parts are never offered as updates.
        refreshes = plan_refresh(imported, self.bus.document, self.lookup)
        result = self.bus.dispatch("netlist.import", ImportNetlistPayload(nets=plan.nets))
        if not result.ok:
            QMessageBox.critical(
                self,
                t("Import failed"), refused(result))
            return

        note = counted(
            len(imported.nets),
            t("Imported {count} net from {name}"),
            t("Imported {count} nets from {name}"),
            name=path.name,
        )
        # One line per thing and the worst first: the box shows a dozen of them.
        lines = [
            f"{refs}: {say(line)}" if refs else say(line)
            for refs, line in import_notes(imported, plan)
        ]
        if lines:
            shown = "\n".join(f"  • {w}" for w in lines[:12])
            more = (
                "\n  " + t("… and {count} more").format(count=len(lines) - 12)
                if len(lines) > 12
                else ""
            )
            QMessageBox.information(
                self,
                t("Imported with warnings"),
                f"{note}, {t('with warnings:')}\n\n{shown}{more}",
            )
        self.statusBar().showMessage(note, 8000)
        self._add_imported_parts_to_the_design(plan)
        if refreshes:
            self._offer_netlist_refresh(refreshes, path.name)

    def _add_imported_parts_to_the_design(self, plan: NetlistPlan) -> None:
        """Put the parts the netlist names, and this document lacks, into the DESIGN.

        IT USED TO PUT THEM ON THE BOARD, beside the parts they connect to, after asking.
        That skipped two of the steps across the top of the window at once: the board was
        never chosen -- they landed on whatever board the document opened on -- and the
        placement was a first pass nobody would keep, on a board nobody picked. A netlist is
        a circuit, and a circuit belongs on the sheet; from there Choose a Board tries every
        stock size with the circuit laid out on it, and Place on the Board arranges it on
        the one chosen, leaving anything already on the board where it is.

        Each part arrives as ``parsers.kicad_parts`` read it -- the catalog part its value
        names, the footprint its KiCad footprint names, or, failing both, a guess from its
        reference letter and pin count -- with its value and pin names, and all of them in
        ONE ``part.addMany``, so the import undoes in one step. Nothing is asked: adding
        to the design moves nothing that was already anywhere.
        """
        # In reference order, R2 before R10, so the sheet and the undo label read in order.
        wanted = sorted(
            plan.suggestions.values(),
            key=lambda s: (re.sub(r"\d+", "", s.ref), int(re.sub(r"\D", "", s.ref) or 0), s.ref),
        )
        if not wanted:
            return
        result = self.bus.dispatch(
            "part.addMany",
            AddPartsPayload(
                parts=tuple(
                    AddPartPayload(
                        ref=suggestion.ref,
                        footprint_id=suggestion.footprint_id,
                        value=suggestion.value,
                        pin_names=suggestion.pin_names,
                        symbol=suggestion.symbol,
                        pin_roles=suggestion.pin_roles,
                    )
                    for suggestion in wanted
                ),
                label=f"Add {count_noun(len(wanted), 'imported part')}",
            ),
        )
        if not result.ok:
            self.statusBar().showMessage(refused(result), 10000)
            return
        counts = {
            source: sum(s.source == source for s in wanted)
            for source in ("catalog", "kicad", "guess")
        }
        self.show_schematic()
        message = counted(
            len(wanted),
            t(
                "{count} part is in the design: {catalog} known from the catalog, {kicad} "
                "matched by its KiCad footprint, {guess} guessed from its reference. Next: "
                "choose a board and place it."
            ),
            t(
                "{count} parts are in the design: {catalog} known from the catalog, {kicad} "
                "matched by their KiCad footprint, {guess} guessed from their reference — "
                "check those. Next: choose a board and place them."
            ),
            catalog=counts["catalog"],
            kicad=counts["kicad"],
            guess=counts["guess"],
        )
        self.statusBar().showMessage(message, 15000)

    def _offer_netlist_refresh(
        self, refreshes: Sequence[PartRefresh], source_name: str
    ) -> None:
        """Show every existing part that the re-imported netlist disagrees with, with
        checkboxes, and apply the ticked ones in one undo step."""
        dialog = _NetlistRefreshDialog(refreshes, source_name, self)
        if _answer(dialog) == QDialog.DialogCode.Accepted:
            chosen = dialog.selected_refreshes()
            if chosen:
                self._apply_netlist_refresh(chosen)

    def _apply_netlist_refresh(self, selected: Sequence[PartRefresh]) -> bool:
        """Apply a chosen set of netlist updates as ONE ``part.refreshMany`` command."""
        if not selected:
            return False
        components: list[UpdateComponentPayload] = []
        parts: list[UpdatePartPayload] = []
        for refresh in selected:
            symbol_arg = refresh.new_symbol if refresh.new_symbol is not None else KEEP
            if refresh.placed:
                components.append(
                    UpdateComponentPayload(
                        id=refresh.id,
                        value=refresh.new_value,
                        footprint_id=refresh.new_footprint_id,
                        pin_names=refresh.new_pin_names,
                        pin_roles=refresh.new_pin_roles,
                        symbol=symbol_arg,
                    )
                )
            else:
                parts.append(
                    UpdatePartPayload(
                        id=refresh.id,
                        value=refresh.new_value,
                        footprint_id=refresh.new_footprint_id,
                        pin_names=refresh.new_pin_names,
                        pin_roles=refresh.new_pin_roles,
                        symbol=symbol_arg,
                    )
                )
        result = self.bus.dispatch(
            "part.refreshMany",
            RefreshPartsPayload(
                components=tuple(components),
                parts=tuple(parts),
                label=f"Update {count_noun(len(selected), 'part')} from netlist",
            ),
        )
        if not result.ok:
            self.statusBar().showMessage(refused(result), 10000)
            return False
        self.statusBar().showMessage(did(result.description), 8000)
        return True

    def show_pinout(self, card: PinoutCard) -> None:
        """A part's pinout card, from a right-click in the Library or Parts, or the link in
        Properties: in the window's language, saved into the project's ``outputs/``."""
        folder = save_folder(self.current_path)
        dialog = PinoutDialog(card, self.lookup, self._guide_language(), folder, self)
        _answer(dialog)

    def on_save(self) -> bool:
        """Save, returning whether it happened. The bool is what the close guard needs."""
        if self.current_path is None:
            return self.on_save_as()
        return self._save_to(self.current_path)

    def on_save_as(self) -> bool:
        if self.current_path is not None:
            default = str(self.current_path)
        else:
            # Named after the board when it has a name -- an example opened as untitled is
            # still called what it is -- and "board" when it has none.
            name = self.bus.system_document.meta.name
            stem = project_name(name) if name != UNTITLED_NAME else "board"
            default = str(self._documents_folder() / f"{stem}{DOCUMENT_SUFFIX}")
        path_str, _ = QFileDialog.getSaveFileName(
            self, t("Save As"), default, t("Perfboard Studio documents (*.perf)")
        )
        if not path_str:
            return False
        path = _ensure_suffix(Path(path_str), ".perf")
        previous, source = self.current_path, self._board_file
        self.current_path = path
        if not self._save_to(path):
            # Not saved there, so not "the file this window is on" either.
            self.current_path = previous
            return False
        self._remember_board_in_front()
        if previous is not None and previous != path:
            self._carry_progress(previous, path)
        if source is not None:
            self._carry_program(source, path)
        return True

    @property
    def _board_file(self) -> Path | None:
        """The file the board was read from or saved to: its own, or the example's."""
        return self.current_path or self._example_path

    def _carry_program(self, source: Path, path: Path) -> None:
        """The program beside a board (``SimulationWindow._look_beside``) goes with a copy of
        it, and so does its sketch, and one written for it in a folder of its own
        (``SimulationWindow.write_program``). What is already there is somebody's own and stays."""
        from .sketch import carry_sketch, sketch_of

        carried = []
        for suffix in (".hex", ".ino"):
            theirs, ours = source.with_suffix(suffix), path.with_suffix(suffix)
            try:
                if theirs.is_file() and not ours.exists():
                    ours.write_bytes(theirs.read_bytes())
                    carried.append(ours.name)
            except OSError:
                continue  # The board is saved; a program can be loaded by hand.
        for report in detect_mcus(self.bus.system_document, self.lookup):
            for alone in (True, False):
                theirs, ours = (
                    sketch_of(at.parent, at.stem, report.ref, alone=alone) for at in (source, path)
                )
                try:
                    if carry_sketch(theirs, ours):
                        carried.append(ours.name)
                except OSError:
                    continue
        if carried:
            self.statusBar().showMessage(
                t("Saved, with its program beside it: {names}").format(names=", ".join(carried)),
                8000,
            )

    # -- unsaved work --------------------------------------------------------

    @property
    def is_modified(self) -> bool:
        """Whether the board differs from what is on disk.

        Compared by IDENTITY, not by value, and that is exactly right here rather than a
        shortcut. Documents are immutable and every command builds a new one, so the
        saved document is a distinct object the moment anything is dispatched -- and
        undoing back to it restores that very object (``HistoryEntry.before`` is the same
        instance), so undoing your way back to the saved state correctly reads as
        unmodified again. A value comparison would give the same answer far more slowly,
        on every keystroke.
        """
        return self.bus.system_document is not self._saved_document

    def _document_name(self) -> str:
        """What the header calls the board: the name it was given (Rename Board), else
        its file's, else untitled."""
        name = self.bus.system_document.meta.name
        if name and name != UNTITLED_NAME:
            return name
        if self.current_path is not None:
            return self.current_path.stem
        return t("untitled")

    def _mark_saved(self) -> None:
        self._saved_document = self.bus.system_document
        self._refresh_title()
        # A board that has a file now is no longer one the Next button asks to save.
        self._refresh_workflow()

    def _refresh_title(self) -> None:
        self.setWindowTitle(window_title(self.current_path, modified=self.is_modified))
        header = getattr(self, "header", None)
        if header is not None:
            header.set_document(
                self._document_name(), modified=self.is_modified, place=self._place_name()
            )
        # Save has nothing to do on an unmodified board, and doing it anyway rewrote the
        # file -- a new modified stamp, a new mtime -- for nothing.
        if hasattr(self, "act_save"):
            self.act_save.setEnabled(self.is_modified or self.current_path is None)

    def _place_name(self) -> str | None:
        """Which of several boards is in front, or System, for the header beside the
        document's name; None on a document of one board, whose name is the board's."""
        bus = getattr(self, "bus", None)
        if bus is None:
            return None
        document = bus.system_document
        if len(board_ids(document)) < 2:
            return None
        if self._system_in_front():
            return t("System")
        return board_title(document, bus.board_id, current_language())

    def _offer_to_save(self) -> bool:
        """Ask about unsaved work. False means the user cancelled the whole operation.

        Three buttons rather than two, because "are you sure?" with only yes and no makes
        the destructive answer the fast one. Discard is deliberately not the default.
        """
        if not self.is_modified:
            return True
        # Two sentences rather than "this board" put where a file name goes: a name that
        # opens a sentence is not a subject that does, and in Turkish it came out in lower case.
        question = (
            t("{name} has changes that are not saved.").format(name=self.current_path.name)
            if self.current_path
            else t("This board has changes that are not saved.")
        )
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(t("Unsaved changes"))
        box.setText(f"<b>{question}</b>")
        box.setInformativeText(t("Saving keeps them; discarding loses them for good."))
        box.setStandardButtons(
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel
        )
        # Named for what it does: Qt's own Turkish for Discard is "At", which says nothing
        # about the changes beside a sentence that is all about them.
        discard = box.button(QMessageBox.StandardButton.Discard)
        if discard is not None:
            discard.setText(t("Don't Save"))
        box.setDefaultButton(QMessageBox.StandardButton.Save)
        theme.mark_destructive(box)
        answer = _answer(box)
        if answer == QMessageBox.StandardButton.Save:
            return self.on_save()
        return answer == QMessageBox.StandardButton.Discard

    # -- files dropped on the window ------------------------------------------
    #
    # A board and a netlist both arrive as files, and the gesture everyone tries first
    # with a file is to drag it onto the window. Nothing happened: the drop was refused
    # without a word, which reads as the application not accepting that KIND of file
    # rather than not accepting drops at all.

    #: What a dropped file is taken to be, by extension. `.net` is KiCad's exported
    #: netlist, which File ▸ Import already reads.
    DROPPED_DOCUMENTS = (".perf",)
    DROPPED_NETLISTS = (".net", ".kicad_sch")

    def _dropped_path(self, event: Any) -> Path | None:
        """The one local file being dragged, if it is a kind this window can open."""
        data = event.mimeData()
        if not data.hasUrls():
            return None
        urls = [url for url in data.urls() if url.isLocalFile()]
        if len(urls) != 1:
            # Deliberately not "open the first of them": a drop of five boards is an
            # instruction this window cannot carry out, and picking one at random is a
            # worse answer than declining.
            return None
        path = Path(urls[0].toLocalFile())
        known = self.DROPPED_DOCUMENTS + self.DROPPED_NETLISTS
        return path if path.suffix.lower() in known else None

    def dragEnterEvent(self, event: Any) -> None:
        if self._dropped_path(event) is not None:
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event: Any) -> None:
        path = self._dropped_path(event)
        if path is None:
            event.ignore()
            return
        event.acceptProposedAction()
        if path.suffix.lower() in self.DROPPED_NETLISTS:
            if path.suffix.lower() == ".kicad_sch":
                self.import_netlist_from(path, review_mappings=True)
            else:
                self.import_netlist_from(path)
            return
        # A board REPLACES what is in this window, so it goes through the same unsaved-work
        # guard the Open menu item does. Losing an hour of layout to a slip of the mouse is
        # exactly the outcome that guard exists for.
        if self._offer_to_save():
            self._load_path(path)

    def closeEvent(self, event: Any) -> None:
        """The last thing standing between an hour of layout and the X button."""
        if self._planner_running:
            # The planner's thread is still working and its caller will dispatch into
            # this window when it returns; a window that had already saved its session
            # and cleared its recovery record is not one to dispatch into.
            self.statusBar().showMessage(
                t("Still planning — cancel it or wait for it before closing."), 6000
            )
            event.ignore()
            return
        if self._closing_for_update or self._offer_to_save():
            self.toasts.clear()
            # AFTER the offer, never before: a close the user backed out of must not
            # record the layout as if they had left.
            self._save_session()
            # A download in flight is abandoned rather than left running into a window
            # that is closing, which is also what removes its half-written .part file --
            # the transfer's own cancel path does that, and nothing else will.
            if self._update_checker is not None:
                self._update_checker.cancel()
            # A window closed on purpose has nothing to recover: either the work was saved
            # or the user said discard, and both are decisions. Leaving the record would
            # offer it back at the next start and ask them the same question again.
            self._autosave_timer.stop()
            self._autosave.clear()
            # A redraw still waiting on the last edit would land on a window being torn down.
            self._3d_refresh_timer.stop()
            self._checks_timer.stop()
            self._checks_pending = False
            # The placer's workers, if this session started any, end with it.
            planner_pool.shutdown()
            event.accept()
        else:
            event.ignore()

    # -- crash recovery ------------------------------------------------------
    #
    # The file watcher already refuses to reload over unsaved edits, because losing
    # somebody's work to a background event is the one outcome that must not happen. This
    # is the other half of that sentence: the process can stop without asking anybody, and
    # until now everything since the last Ctrl+S went with it.

    def start_autosave(self) -> None:
        """Begin protecting this window's work. Called by ``main()``, never a constructor."""
        self._autosave_timer.start()

    def _on_autosave_tick(self) -> None:
        """Write the board if there is anything to lose, and tidy up if there is not."""
        if not self.is_modified:
            if self._autosave.written:
                self._autosave.clear()
            return
        # The document first, because it is the copy that is worth having: a recovery
        # record is a question asked at the next start, and a saved file is the board.
        if self._autosave_to_the_file(persist.serialize_document(self._stamped(self.bus.system_document))):
            if self._autosave.written:
                self._autosave.clear()
            return
        text = persist.serialize_document(self.bus.system_document)
        if self._autosave.write(text, self.current_path):
            if self._autosave_complained:
                # Writable again -- the disk was freed, the folder came back. The warning
                # was about a condition, and the condition is over.
                self._autosave_complained = False
                self.label_warning.clear()
            return
        if not self._autosave_complained:
            self._autosave_complained = True
            # A permanent field, not a status message: the next command's description
            # replaced the message within seconds, and the failure went on for the rest
            # of the session with nothing on screen saying so.
            self.label_warning.setText(
                theme.ink(t("Could not write the recovery file — save your work yourself."), "warning")
            )

    def offer_home(self) -> None:
        """Home in front of the window, on a start with nothing to show yet.

        Skipped on a document that has anything in it -- opened from the command line,
        restored from a crash record, or already worked on: Home is about what to do FIRST,
        and there is no first left once there is a board on the screen. Called before the
        window is shown, so Home is the first thing anybody sees rather than a flash of
        empty panels.
        """
        if not _stored_bool(app_settings(), SHOW_WELCOME_KEY, True):
            return
        if not self._is_blank():
            return
        home = self._make_home(examples_later=True)
        recent = [entry for entry in self._recent_paths() if Path(entry).is_file()][:8]
        home.set_recent([str(entry) for entry in recent])
        home.set_show_at_start(True)
        self.show_home(home)
        home.focus_first()
        # Where the last board stands is its checks, run on its file: tens of milliseconds
        # on a small board, more on a system, and none of it before the first frame -- a
        # zero timer set here would run before it. Home is up with the row of boards, and
        # the last one comes forward once Home has been painted.
        home.after_first_frame(partial(self._offer_last_board, home, recent))

    def _is_blank(self) -> bool:
        """Whether the window holds nothing anybody could lose: no file, no edit, and no
        part, symbol or net."""
        document = self.bus.system_document
        return not (
            self.current_path is not None
            or self.is_modified
            or every_component(document)
            or document.parts
            or document.nets
        )

    def on_home(self) -> None:
        """Home in front of the window with the board LEFT OPEN behind it: File ▸ Home,
        Alt+Home and the house in the header.

        Home came up at a start and never again, so once a board was open the page with
        the boards and the examples on it was gone until the window was closed. Here its
        banner is the board open now, with where it stands; Continue or Esc goes back to it
        exactly as it was (``leave_home``), and every other door is the command it is
        anywhere else, so one that replaces the board asks about unsaved work first.
        """
        if self.home_is_showing():
            return
        home = self._make_home()
        recent = [entry for entry in self._recent_paths() if Path(entry).is_file()][:8]
        blank = self._is_blank()
        home.set_recent([str(entry) for entry in recent], returning=bool(recent) or not blank)
        home.set_show_at_start(_stored_bool(app_settings(), SHOW_WELCOME_KEY, True))
        home.set_last(None if blank else self._open_board())
        self.show_home(home)
        home.focus_first()

    def _open_board(self) -> LastBoard:
        """The board open now, as Home's banner shows it (``on_home``)."""
        facts = self.workflow_facts()
        steps = workflow_steps(facts)
        return LastBoard(
            path=self.current_path,
            document=self.bus.system_document,
            steps=steps,
            hint=resume_hint(next_step(steps), facts, behind=True),
            open=True,
            name=self._document_name(),
            modified=self.is_modified,
        )

    def _offer_last_board(self, home: Home, recent: Sequence[str]) -> None:
        """Hand Home the first of ``recent`` that opens, with where it stands, or nothing:
        a file moved, unreadable or not a board since it was opened is passed over for the
        next one, and with none that opens Home keeps its plain list. Never a message --
        nobody asked to open anything yet."""
        if self._home_page is not home or not self.home_is_showing():
            return
        for entry in recent:
            last = self._last_board(Path(entry))
            if last is not None:
                home.set_last(last)
                return
        home.set_last(None)

    def _last_board(self, path: Path) -> LastBoard | None:
        """``path`` as Home offers to continue it, or None if it does not open."""
        try:
            text, _problem = read_document_text(path)
            if text is None:
                return None
            result = persist.deserialize_document(text)
            if not result.ok:
                return None
            facts = file_facts(result.document, self.lookup)
        except Exception:  # a file Home only looked at is never an error on Home
            return None
        steps = workflow_steps(facts)
        key = next_step(steps)
        return LastBoard(
            path=path, document=result.document, steps=steps, hint=resume_hint(key, facts)
        )

    def _autosave_to_the_file(self, text: str) -> bool:
        """Put the board back in its own file, if that is what the user asked for.

        THIS IS THE ONE PLACE THE APPLICATION WRITES OVER SOMEBODY'S DOCUMENT WITHOUT
        BEING TOLD TO, so it is hedged four ways and every one of them is load-bearing:

          - it never runs on a board with no path. There is nowhere to write, and the
            board with the most to lose is exactly the one that has never been saved --
            which is what the recovery record is for, and it keeps doing that job.
          - the file's last DELIBERATELY saved contents are copied to a ``.bak`` first,
            and only once per save. Refreshing the backup on every tick would mean that
            half a minute after a mistake there was nothing left to go back to, which is
            the whole failure this is meant to protect against.
          - if the backup cannot be written, nothing is. A copy that could not be made is
            not a reason to go ahead and overwrite the only one there is.
          - if the file is not what this window last loaded or saved, nothing is. Either
            somebody else has written it -- the case the file watcher declines to reload,
            because the window has unsaved edits of its own, and writing now would settle
            which version wins without asking -- or this window never wrote it at all: a
            RECOVERED board names its file without having come from it, and recovery
            touches nothing on disk until the user saves. The recovery record keeps this
            window's either way. A file that is not there has nothing to lose.

        Returns whether the file now holds the document.
        """
        path = self.current_path
        if path is None or not self._autosave_to_file:
            return False
        if path.exists():
            on_disk, _problem = read_document_text(path)
            if on_disk != self._disk_text:
                if on_disk is not None and self._disk_text is not None:
                    self.statusBar().showMessage(
                        t(
                            "{name} changed on disk, and this window has unsaved edits. "
                            "File ▸ Reload from Disk to take the file's version."
                        ).format(name=path.name),
                        0,
                    )
                return False
        if not self._autosave_backed_up:
            previous = self._disk_text
            if previous is not None:
                try:
                    path.with_name(path.name + BACKUP_SUFFIX).write_text(
                        previous, encoding="utf-8", newline="\n"
                    )
                except OSError:
                    return False
            self._autosave_backed_up = True
        try:
            write_text_atomic(path, text)
        except OSError:
            return False
        # Remembered so the file watcher can tell this write from somebody else's, exactly
        # as _save_to does -- otherwise the window reloads itself off its own autosave.
        self._disk_text = text
        self._mark_saved()
        # The rename leaves Qt watching the file it replaced; _save_to re-arms for the same
        # reason.
        self._watch_current_path()
        return True

    def on_autosave_to_file_toggled(self, enabled: bool) -> None:
        self._autosave_to_file = enabled
        app_settings().setValue(AUTOSAVE_TO_FILE_KEY, enabled)
        self.statusBar().showMessage(
            t("Autosave writes the file itself every half minute; the previous save is kept as .bak.")
            if enabled
            else t("Autosave now only writes a crash-recovery copy; Ctrl+S saves the file."),
            8000,
        )

    def offer_recovery(self) -> None:
        """Ask about work left behind by a session that did not come back.

        NOTHING IS RESTORED WITHOUT BEING ASKED, and the default answer restores nothing.
        The same shape the update check takes with an installer it declines to run, and it
        matters more here: what is at risk is the user's own board, and a recovery that
        guessed wrong would put an older document in front of somebody who then presses
        Ctrl+S over the good one. There is no way back from that, so the decision is
        theirs.
        """
        # Here rather than in ``start_autosave``: this is the one moment the directory is
        # already being read, it runs off the event loop so it cannot delay the window
        # appearing, and a fortnight-old record was never urgent.
        self._autosave.prune()
        for path, record in self._autosave.records():
            text, modified = disk_state(record.document_path)
            if not is_worth_offering(record, text, modified):
                # Nothing was lost: the save landed and the crash beat the deletion to it.
                # Removed quietly, because there is no decision here to trouble anybody with.
                with contextlib.suppress(OSError):
                    path.unlink(missing_ok=True)
                continue

            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Question)
            box.setWindowTitle(t("Unsaved work was found"))
            box.setText(f"<b>{record.name}</b>")
            box.setInformativeText(
                t(
                    "Perfboard Studio stopped without saving this board. A copy from {when} is "
                    "still here. Opening it does not touch the file on disk — you decide "
                    "whether to save over it."
                ).format(when=record.saved_at.replace("T", " ")[:19])
            )
            recover = box.addButton(t("Open the Recovered Board"), QMessageBox.ButtonRole.AcceptRole)
            discard = box.addButton(t("Discard It"), QMessageBox.ButtonRole.DestructiveRole)
            later = box.addButton(t("Decide Later"), QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(later)
            theme.mark_destructive(box)
            _answer(box)

            if box.clickedButton() is recover:
                if self._load_recovered(record):
                    self.leave_home()  # a recovered board is the answer to what to open
                    # Handed over. Keeping it would offer the same board again next time,
                    # on top of whatever the user does with it now.
                    with contextlib.suppress(OSError):
                        path.unlink(missing_ok=True)
                    return
                # A record that will not parse cannot be offered usefully again, and left
                # in place it was offered at every start for a fortnight -- and stood in
                # front of every other record behind it.
                with contextlib.suppress(OSError):
                    path.unlink(missing_ok=True)
                continue
            if box.clickedButton() is discard:
                with contextlib.suppress(OSError):
                    path.unlink(missing_ok=True)
            else:
                # Decide later: left exactly where it is, and asked again next time. The
                # safe answer has to be the one that destroys nothing.
                return

    def _load_recovered(self, record: RecoveryRecord) -> bool:
        """Put a recovered document in the window, MODIFIED and unsaved.

        Deliberately not ``_load_path``: this document is not what is on disk, and saying
        it was would be the one lie that matters here. It comes in dirty, so the title
        carries the marker, closing asks, and Ctrl+S writes it back to the file it came
        from -- which is the whole gesture the user is being offered.
        """
        result = persist.deserialize_document(record.document)
        if not result.ok:
            QMessageBox.critical(
                self,
                t("Open failed"),
                loadproblem.explain(
                    Path(record.document_path or record.name), record.document, result
                ),
            )
            return False
        self.current_path = Path(record.document_path) if record.document_path else None
        # NOT the recovered text: this field is "what our own write put on disk", and the
        # watcher uses it to tell our save from somebody else's. The recovered document has
        # never been written anywhere.
        self._disk_text = None
        self.bus = self._new_bus(result.document)
        self._subscribe_bus()
        self.scene.bus = self.bus
        self._forget_the_previous_document()
        self.on_bus_changed(self.bus.system_document, None)
        self.view.fit_board()
        # Marked as unsaved by leaving _saved_document alone: it still points at whatever
        # this window started with, which is a different object, so `is_modified` is true.
        self._refresh_title()
        self._watch_current_path()
        self.statusBar().showMessage(
            t("Recovered {name}. It has not been saved yet.").format(name=record.name), 0
        )
        return True

    # -- what the window remembers between runs ------------------------------
    #
    # Every one of these was reset on every launch, and the cost is paid by exactly the
    # people who use the tool most: a maker with a 27" screen re-dragged the DRC panel and
    # re-opened the 3D view every single time, and somebody who had chosen the blue
    # solder mask to match the board in their hand got green again the next morning.

    def _save_session(self) -> None:
        settings = app_settings()
        settings.setValue(GEOMETRY_KEY, self.saveGeometry())
        # With the rest of the session, not as the window opens: building a window writes
        # nothing to the store, and a store only a closed window wrote to says who upgraded.
        whatsnew.note_this_version(settings)
        # The panels as they were before Home, if Home is showing: a window of nothing is
        # not a layout anybody wants back. And NOTHING if Home stood over the window's first
        # showing: its panels were laid out for a window never on screen and never given
        # their opening widths, and that photograph, replayed on the next start, opened the
        # library across half the window (``_check_side_widths``). Whatever was stored
        # before stays; on a first start there was nothing, and the next one is a first
        # start again.
        layout: QByteArray | None
        if self.home_is_showing():
            layout = None if self._sizes_after_home else self._layout_before_home
        else:
            # Assembly mode's panels put aside are not a layout either: the one before it.
            layout = self._assembly.photograph()
        if layout is not None:
            settings.setValue(WINDOW_STATE_KEY, layout)
        settings.setValue(BOARD_COLOUR_KEY, chosen_board_colour() or "")
        settings.setValue(RATSNEST_KEY, self.act_ratsnest.isChecked())
        settings.setValue(RULERS_KEY, self.act_rulers.isChecked())
        settings.setValue(FAR_SIDE_KEY, self.act_far_side.isChecked())
        settings.setValue(NET_NAMES_KEY, self.act_net_names.isChecked())
        settings.setValue(OFF_BOARD_KEY, self.act_off_board.isChecked())
        settings.setValue(VALUES_KEY, self.act_values.isChecked())
        settings.setValue(PIN_NAMES_KEY, self.act_pin_names.isChecked())
        settings.setValue(BOARD_LABELS_KEY, self.act_board_labels.isChecked())
        settings.setValue(WHEEL_SCROLLS_KEY, self.view.wheel_scrolls)
        settings.setValue(ROUTING_STYLE_KEY, self._routing_style)
        settings.setValue(WIRE_PATH_KEY, self._wire_path)
        settings.setValue(BOTH_FACES_KEY, self._both_faces)
        settings.setValue(CROSSINGS_KEY, self._crossing_policy)

    def _restore_session(self) -> None:
        """Put the window back where it was, quietly.

        Every toggle is applied by setting the action, which emits ``toggled`` and takes
        the scene with it -- so there is one path from a preference to the board, whether
        the user ticked the menu item or the store did. The routing style is the exception
        and goes in by hand: its handler puts a line in the status bar explaining that the
        change applies to the next route, which is an answer to a question nobody asked
        while the window was still opening.
        """
        settings = app_settings()
        geometry = settings.value(GEOMETRY_KEY)
        if geometry is not None:
            self.restoreGeometry(geometry)
        state = settings.value(WINDOW_STATE_KEY)
        if state is not None:
            self._restored_layout = self._restore_layout(state)
        # ...and then never with the 3D panel in FRONT. Restoring it in front would build
        # VTK's whole pipeline during startup -- an OpenGL context and a few thousand
        # actors -- to show a board the user has not looked at yet (see _build_3d_dock for
        # the three costs). Behind another view's tab it costs nothing until it is clicked,
        # so a 3D view left as a tab keeps its tab and goes behind; one left on its own,
        # where it would be in front by definition, is shut as it always was.
        self._keep_3d_behind()
        # A saved layout from before the board was a panel names no dockBoard, so
        # restoreState leaves it wherever _arrange_docks put it -- which is right -- but a
        # layout saved with it CLOSED would open this application on the hint screen. The
        # board comes back if nothing else did; the hint is for a window somebody emptied
        # on purpose during this session, not for one that starts empty.
        if all(
            dock.isHidden()
            for dock in (self.dock_board, self.dock_schematic, self.dock_3d, self.dock_guide)
        ):
            self.dock_board.show()
        self._restore_update_strip()
        self._refresh_schematic_float_button()
        self._sync_dock_titlebars()
        self._sync_central_hint()
        self._open_the_schematic_on_an_empty_design()

        colour = settings.value(BOARD_COLOUR_KEY, "")
        if isinstance(colour, str) and colour in self.act_colour:
            self.on_board_colour(colour or None)
        self.act_ratsnest.setChecked(_stored_bool(settings, RATSNEST_KEY, True))
        self.act_rulers.setChecked(_stored_bool(settings, RULERS_KEY, True))
        self.act_far_side.setChecked(_stored_bool(settings, FAR_SIDE_KEY, True))
        self.act_net_names.setChecked(_stored_bool(settings, NET_NAMES_KEY, True))
        self.act_off_board.setChecked(_stored_bool(settings, OFF_BOARD_KEY, True))
        self.act_values.setChecked(_stored_bool(settings, VALUES_KEY, False))
        self.act_pin_names.setChecked(_stored_bool(settings, PIN_NAMES_KEY, True))
        self.act_board_labels.setChecked(_stored_bool(settings, BOARD_LABELS_KEY, True))
        self.on_wheel_scrolls(_stored_bool(settings, WHEEL_SCROLLS_KEY, False))
        # The precedence motion.reduced() itself uses -- the environment variable, then an
        # offscreen platform, then the stored choice. Installing the stored choice alone beat
        # the offscreen default, so every screenshot script on a fresh profile captured its
        # windows mid-animation. When the environment decides, the window only reflects
        # motion.reduced() and installs nothing: installing would overwrite a live choice
        # made before the window was built, which is how a test asks for motion.
        environment_decides = motion.chosen_reduced(os.environ, None) or (
            motion.REDUCE_MOTION_VARIABLE in os.environ
        )
        if environment_decides:
            reduce_motion = motion.reduced()
        else:
            reduce_motion = motion.chosen_reduced(
                os.environ, settings.value(motion.REDUCE_MOTION_KEY)
            )
            motion.set_reduced(reduce_motion)
        self.act_reduce_motion.blockSignals(True)
        self.act_reduce_motion.setChecked(reduce_motion)
        self.act_reduce_motion.blockSignals(False)

        style = settings.value(ROUTING_STYLE_KEY, self._routing_style)
        if isinstance(style, str) and style in self.act_style:
            self._routing_style = cast("StylePreference", style)
            for name, action in self.act_style.items():
                action.setChecked(name == style)
        stored_path = settings.value(WIRE_PATH_KEY, None)
        if stored_path == "straight":
            self._wire_path = "straight"
        elif stored_path == "l-bend":
            self._wire_path = "l-bend"
        elif stored_path == "grid":
            self._wire_path = "grid"
        elif settings.contains(GRID_WIRES_KEY):
            self._wire_path = "grid" if _stored_bool(settings, GRID_WIRES_KEY, True) else "straight"
        for name, action in self.act_wire_shape.items():
            action.setChecked(name == self._wire_path)
        self.act_both_faces.setChecked(_stored_bool(settings, BOTH_FACES_KEY, False))
        policy = settings.value(CROSSINGS_KEY, self._crossing_policy)
        if isinstance(policy, str) and policy in self.act_crossing:
            self._crossing_policy = cast("CrossingPolicy", policy)
            for name, action in self.act_crossing.items():
                action.setChecked(name == policy)

    def _restore_update_strip(self) -> None:
        """Keep the update strip's toolbar in step with the bar inside it after a restore.

        ``restoreState`` puts toolbars back as they were, and a toolbar that was up when
        the window last closed comes back up -- wrapping a hidden bar, as a few pixels of
        ruled line across the top of a window with no news in it.
        """
        self._sync_update_strip()

    def on_reset_layout(self) -> None:
        """Put every panel back where a new installation opens it.

        A window whose panels can all be moved, floated and closed is a window that can be
        got into a state with no way out -- a floating board behind the main window, a
        schematic dragged to a monitor that is no longer attached. This is the way out, and
        it is the reason the arrangement lives in one method rather than in the constructor.
        """
        for dock in (
            self.dock_board,
            self.dock_schematic,
            self.dock_library,
            self.dock_nets,
            self.dock_part_list,
            self.dock_drc,
            self.dock_3d,
            self.dock_guide,
        ):
            dock.setFloating(False)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.dock_library)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.dock_nets)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.dock_part_list)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.dock_board)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.dock_schematic)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.dock_3d)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.dock_guide)
        self._arrange_docks()
        for dock in (
            self.dock_board,
            self.dock_library,
            self.dock_nets,
            self.dock_part_list,
            self.dock_drc,
        ):
            dock.show()
        # Shown into its tab group, which can bring another forward over the library.
        self.dock_library.raise_()
        # The views are tabs again, the board in front (``_arrange_docks``), exactly as on
        # a first run.
        self._raise_view(self.dock_board)
        self._apply_default_sizes()
        self._refresh_schematic_float_button()
        self._sync_central_hint()
        self._sync_split_2d_3d_action()
        self.statusBar().showMessage(t("Panels put back where they started."), 6000)

    def _keep_3d_behind(self) -> None:
        """The 3D panel never comes back in front at startup (``_restore_session``)."""
        if self.dock_3d.isHidden():
            return
        group = self.tabifiedDockWidgets(self.dock_3d)
        if self.dock_3d.isFloating() or not group:
            self.dock_3d.hide()
            return
        front = self.dock_board if self.dock_board in group else group[0]
        front.raise_()
        self._note_in_front(front)

    def _stamped(self, document: PerfDocument) -> PerfDocument:
        """The document as it goes to disk, with the host's timestamp on it.

        meta.modified is host-stamped, not part of any command (core has no clock -- see
        persist.py/commands.py), so this replaces the meta for the SERIALIZED copy only
        without pushing that change through the bus. One function because Save and Save
        Project both need it, and two of them would eventually disagree about what a saved
        document looks like.
        """
        return dataclasses.replace(
            document, meta=dataclasses.replace(document.meta, modified=_now_iso())
        )

    def _save_to(self, path: Path) -> bool:
        self.flush_pending_checks()
        # A board nobody has named takes its file's name, as a command so it undoes. It
        # used to keep "untitled" for good -- no route in the window changed it -- and that
        # is the title every guide, sheet and project folder then went out with.
        if self.bus.system_document.meta.name == UNTITLED_NAME and path.stem:
            self.bus.dispatch("document.rename", RenameDocumentPayload(name=path.stem))
        text = persist.serialize_document(self._stamped(self.bus.system_document))
        # The one write that must not fail quietly -- and it was the one write with no
        # handler at all, so a read-only folder or a full disk was a traceback with the
        # board still unsaved behind it. Said in a dialog, and reported to the close
        # guard as "not saved" so it does not let the window go. LF on every platform,
        # as every .perf is: persist's bytes are JSON.stringify's, and write_text would
        # otherwise turn each \n into the platform's separator. Written to a temporary
        # file and renamed over this one, so a failure leaves the file it was replacing.
        try:
            write_text_atomic(path, text)
        except OSError as err:
            QMessageBox.critical(
                self,
                t("Save failed"),
                t("Could not write {path}: {reason}").format(
                    path=path, reason=loadproblem.reason(err)
                ),
            )
            return False
        # Remembered so the watcher can tell this write from somebody else's: a save
        # changes the file, and a window that reloaded itself after every save would
        # throw away its own undo history for nothing.
        self._disk_text = text
        self._autosave_backed_up = False
        self._mark_saved()
        self._remember_path(path)
        self._watch_current_path()
        # The record exists to say "there was unsaved work". There is not, now.
        self._autosave.clear()
        self.notify(
            t("Saved {path}").format(path=path.name),
            kind="success",
            status_message=t("Saved {path}").format(path=path),
            status_ms=8000,
        )
        return True

    def _ask_where_to_export(self, title: str, suggested: str, file_filter: str) -> Path | None:
        """Where an export goes, asked -- with the answer it used to assume filled in.

        Every export used to write fixed names beside the board, or into whatever folder the
        process happened to start in for a board never saved, and to overwrite what was
        there without a word -- behind menu items whose "…" promised a question. The dialog
        opens beside the board with the name it would have used, so Enter does what the menu
        always did; the platform's own dialog asks before replacing a file. A board with no
        file yet starts where the last export went. None when the user cancels.
        """
        if self.current_path is not None:
            folder = self.current_path.parent
        else:
            remembered = app_settings().value(EXPORT_DIR_KEY, "")
            folder = (
                Path(remembered)
                if isinstance(remembered, str) and remembered and Path(remembered).is_dir()
                else Path.home()
            )
        chosen, _selected = QFileDialog.getSaveFileName(
            self, title, str(folder / suggested), file_filter
        )
        if not chosen:
            return None
        path = Path(chosen)
        app_settings().setValue(EXPORT_DIR_KEY, str(path.parent))
        return path

    def _export_stem(self) -> str:
        """The name an export starts from: the board's file, or "board" before it has one."""
        return self.current_path.stem if self.current_path is not None else "board"

    def on_export_pdf(self) -> None:
        doc = self.bus.document
        # A solderless breadboard has no solder side: underneath is the adhesive backing,
        # so the sheet of it is the top alone rather than a second page of nothing.
        plastic = is_breadboard(doc.board)
        chosen = self._ask_where_to_export(
            t("Export 1:1 PDF")
            if plastic
            else t("Export 1:1 PDF — the solder side is written beside it"),
            f"{self._export_stem()}_component_side.pdf",
            t("PDF (*.pdf)"),
        )
        if chosen is None:
            return
        base = _base_without_suffix(chosen, (".pdf",))
        stem = base.removesuffix("_component_side")
        # Overlays off: the 1:1 sheet is a soldering template held against the real board,
        # and the ratsnest draws what is NOT built yet. Printing it would put dashed lines
        # across the very sheet someone is using to decide where to put solder.
        top_scene = self._export_scene(doc, "top")
        try:
            written = [export_pdf(doc.board, top_scene, _ensure_suffix(chosen, ".pdf"))]
            if not plastic:
                bottom_scene = self._export_scene(doc, "bottom")
                written.append(
                    export_pdf(
                        doc.board,
                        bottom_scene,
                        chosen.with_name(f"{stem}_solder_side.pdf"),
                        mirrored=True,
                    )
                )
        except OSError as err:
            QMessageBox.critical(
                self, t("Export failed"), _not_written(t("Could not write the PDF: {reason}"), err)
            )
            return
        # QPdfWriter reports an unwritable target as a warning on stderr and returns as
        # if it had written, so success is checked on disk rather than believed.
        missing = [p for p in written if not p.is_file() or p.stat().st_size == 0]
        if missing:
            QMessageBox.critical(
                self,
                t("Export failed"),
                t("Could not write {path}. Is the folder writable?").format(path=missing[0]),
            )
            return
        if len(written) == 2:
            self.statusBar().showMessage(
                t("Exported {first} and {second}").format(
                    first=written[0].name, second=written[1].name
                ),
                8000,
            )
        else:
            self.statusBar().showMessage(t("Exported {path}").format(path=written[0].name), 8000)
        self._offer_to_open(written, title=t("PDF written"), open_label=t("Open the Sheet"))

    def _export_scene(self, doc: PerfDocument, side: BoardSide) -> BoardScene:
        """A scene for print: the board and nothing else -- with each part's value after
        its reference when the view shows them, since the sheet is what the board is
        checked against at the bench."""
        return print_scene(doc, self.lookup, side, show_values=self.act_values.isChecked())

    def on_export_board_png(self) -> None:
        """The side in view as a picture, with what View > Show on the Board shows.

        A fresh scene rather than the live one, so the selection, the pointer's hover and
        the DRC markers stay out of it. The name says the side, as the 1:1 sheets do, and
        keeps clear of the 3D snapshot's ``<board>.png``.
        """
        side = self.side
        face = "solder_side" if side == "bottom" else "component_side"
        chosen = self._ask_where_to_export(
            t("Export Board Image"), f"{self._export_stem()}_{face}.png", t("PNG image (*.png)")
        )
        if chosen is None:
            return
        out = _ensure_suffix(chosen, ".png")
        live = self.scene
        scene = BoardScene(
            self.bus.document,
            self.lookup,
            side=side,
            show_ratsnest=live.show_ratsnest,
            show_rulers=live.show_rulers,
            show_far_side=live.show_far_side,
            show_pin_names=live.show_pin_names,
            show_references=live.show_references,
            show_values=live.show_values,
            show_vias=live.show_vias,
            show_net_names=live.show_net_names,
            # Off, as in every picture made from a scene: the parts drawn beside the board
            # are the window's place to keep them, not part of the board.
            show_off_board=False,
        )
        if not live.show_board_notes:
            scene.set_show_board_notes(False)
        try:
            export_png(scene, out)
        except OSError:
            QMessageBox.critical(
                self,
                t("Export failed"),
                t("Could not write {path}. Is the folder writable?").format(path=out),
            )
            return
        self.statusBar().showMessage(t("Exported {path}").format(path=out.name), 8000)
        self._offer_to_open([out], title=t("Image written"), open_label=t("Open the Image"))

    def on_export_3d_png(self) -> None:
        suggested = f"{self.current_path.stem}.png" if self.current_path else "board_3d.png"
        chosen = self._ask_where_to_export(
            t("Export 3D Snapshot"), suggested, t("PNG image (*.png)")
        )
        if chosen is None:
            return
        out = _ensure_suffix(chosen, ".png")
        from . import view3d

        # The same guard the guide export has, for the same reason: on a machine with no
        # offscreen GL, VTK does not raise, it ends the process -- with every unsaved
        # edit in it.
        if not view3d.offscreen_gl_available():
            QMessageBox.warning(
                self,
                t("Export failed"),
                t("This machine cannot render 3D off screen, so no PNG was written."),
            )
            return
        try:
            view3d.render_offscreen(
                self.bus.document, self.lookup, str(out), flipped=(self.side == "bottom")
            )
        except OSError as err:
            QMessageBox.critical(
                self, t("Export failed"), t("Could not write {path}: {reason}").format(
                    path=out, reason=loadproblem.reason(err)
                )
            )
            return
        # vtkPNGWriter reports an unwritable target on its own console and returns, so
        # the file is checked rather than believed -- as the PDF export does.
        if not out.is_file() or out.stat().st_size == 0:
            QMessageBox.critical(
                self,
                t("Export failed"),
                t("Could not write {path}. Is the folder writable?").format(path=out),
            )
            return
        self.statusBar().showMessage(t("Exported {path}").format(path=out.name), 8000)
        self._offer_to_open([out], title=t("Image written"), open_label=t("Open the Image"))

    def on_export_step(self) -> None:
        """The board as solids, for whoever draws its enclosure (``step_export``).

        No GL guard, unlike the snapshot above: nothing here renders. The file is text the
        engine writes from the document, so it works on the machines that cannot draw the
        3D view at all -- which are often exactly the ones a CAD program runs on remotely.
        """
        chosen = self._ask_where_to_export(
            t("Export 3D Model (STEP)"),
            f"{self._export_stem()}.step",
            t("STEP model (*.step *.stp)"),
        )
        if chosen is None:
            return
        out = _ensure_suffix(chosen, ".step", (".stp",))
        try:
            export_step(self.bus.document, self.lookup, out)
        except OSError as err:
            QMessageBox.critical(
                self, t("Export failed"), t("Could not write {path}: {reason}").format(
                    path=out, reason=loadproblem.reason(err)
                )
            )
            return
        self.statusBar().showMessage(t("Exported {path}").format(path=out), 8000)

    def on_export_gerber(self) -> None:
        """Convert the board in front into a 2-layer PCB Gerber X2 + Excellon drill ZIP."""
        doc = self.bus.document
        if not doc.components and not doc.conductors:
            QMessageBox.information(
                self,
                t("Nothing to export"),
                t("Place at least one part before exporting PCB fabrication files."),
            )
            return
        chosen = self._ask_where_to_export(
            t("Export PCB Fabrication Files (Gerber)"),
            f"{self._export_stem()}_gerber.zip",
            t("Gerber ZIP archive (*.zip)"),
        )
        if chosen is None:
            return
        out = _ensure_suffix(chosen, ".zip")
        ts = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
        pkg = export_gerber_package(doc, self.lookup, name=out.stem, timestamp=ts)
        try:
            out.write_bytes(pkg.to_zip_bytes(timestamp=ts))
        except OSError as err:
            QMessageBox.critical(
                self,
                t("Export failed"),
                t("Could not write {path}: {reason}").format(
                    path=out, reason=loadproblem.reason(err)
                ),
            )
            return
        if pkg.board.warnings:
            QMessageBox.warning(
                self,
                t("Exported with warnings"),
                t("Wrote {path}, with {count} warning(s):\n\n{details}").format(
                    path=out.name,
                    count=len(pkg.board.warnings),
                    details="\n".join(f"• {w}" for w in pkg.board.warnings),
                ),
            )
        self.statusBar().showMessage(t("Exported {path}").format(path=out), 8000)

    def on_export_kicad_netlist(self) -> None:
        """Write the whole circuit (all boards and unplaced schematic parts) as KiCad .net."""
        doc = self.bus.system_document
        if not circuit_parts(doc) and not doc.nets:
            QMessageBox.information(
                self,
                t("Nothing to export"),
                t("This document has no parts or nets to export yet."),
            )
            return
        chosen = self._ask_where_to_export(
            t("Export KiCad Netlist"),
            f"{self._export_stem()}.net",
            t("KiCad netlist (*.net)"),
        )
        if chosen is None:
            return
        out = _ensure_suffix(chosen, ".net")
        try:
            out.write_text(
                export_kicad_netlist(doc, self.lookup),
                encoding="utf-8",
                newline="\n",
            )
        except OSError as err:
            QMessageBox.critical(
                self,
                t("Export failed"),
                t("Could not write {path}: {reason}").format(
                    path=out, reason=loadproblem.reason(err)
                ),
            )
            return
        self.statusBar().showMessage(t("Exported {path}").format(path=out), 8000)

    def on_export_spice_netlist(self) -> None:
        """Write the whole circuit (all boards and unplaced schematic parts) as SPICE .cir."""
        doc = self.bus.system_document
        if not circuit_parts(doc) and not doc.nets:
            QMessageBox.information(
                self,
                t("Nothing to export"),
                t("This document has no parts or nets to export yet."),
            )
            return
        chosen = self._ask_where_to_export(
            t("Export SPICE Netlist"),
            f"{self._export_stem()}.cir",
            t("SPICE netlist (*.cir *.sp *.net)"),
        )
        if chosen is None:
            return
        out = _ensure_suffix(chosen, ".cir", (".sp", ".net"))
        try:
            out.write_text(
                export_spice_netlist(doc, self.lookup),
                encoding="utf-8",
                newline="\n",
            )
        except OSError as err:
            QMessageBox.critical(
                self,
                t("Export failed"),
                t("Could not write {path}: {reason}").format(
                    path=out, reason=loadproblem.reason(err)
                ),
            )
            return
        self.statusBar().showMessage(t("Exported {path}").format(path=out), 8000)

    def on_export_firmware(self) -> None:
        """Open the Firmware & Pin Map dialog for any detected microcontroller."""
        from .firmwaredialog import FirmwareDialog

        def _select_net(name: str) -> None:
            for net in self.bus.document.nets:
                if net.name == name:
                    self._select_net(net.id)
                    return

        def _select_refs(refs: tuple[str, ...]) -> None:
            wanted = set(refs)
            self.scene.clearSelection()
            for item in self.scene.component_items.values():
                if item.comp.ref in wanted:
                    item.setSelected(True)

        def _notify(msg: str) -> None:
            self.notify(msg, kind="success")

        dialog = FirmwareDialog(
            self,
            self.bus.system_document,
            self.lookup,
            on_select_net=_select_net,
            on_select_refs=_select_refs,
            on_status=_notify,
        )
        _answer(dialog)

    def on_wheel_scrolls(self, scrolls: bool) -> None:
        """Make the wheel pan both canvases (Ctrl+wheel zooms), or zoom them."""
        self.view.wheel_scrolls = scrolls
        self.schematic_view.wheel_scrolls = scrolls
        for value, action in self.act_wheel.items():
            action.setChecked(value == scrolls)

    def on_board_colour(self, key: str | None) -> None:
        """Recolour the board in both views at once.

        Both, from one scheme, deliberately: a board that was green in the editor and blue
        in the 3D view would undermine the one job the 3D view has, which is letting
        someone check that what they are about to solder is what they meant.
        """
        choose_board_colour(key)
        for name, action in self.act_colour.items():
            action.setChecked(name == (key or ""))
        self.scene.set_document(self.bus.document)
        self._3d_stale = True
        self._refresh_3d()

    def on_language(self, code: str) -> None:
        """Record the interface language. It takes effect at the next start.

        Not applied live, and the reason is worth stating rather than apologising for:
        every label in this window was translated once, as it was built -- menu items,
        tooltips, dock titles, the shortcut card, the empty-board guidance. Re-translating
        them would mean rebuilding the menu bar under somebody's pointer, and the widgets
        a rebuild missed would be exactly the ones nobody would notice had stayed English.
        Saying "next time" is honest; a half-translated window would not be.
        """
        app_settings().setValue(LANGUAGE_KEY, code)
        for name, action in self.act_language.items():
            action.setChecked(name == code)
        QMessageBox.information(
            self,
            t("Language changed"),
            t(
                "The interface is built in one language when the window opens, so the new "
                "one appears the next time Perfboard Studio starts."
            ),
        )

    def _3d_background_hex(self) -> str | None:
        """The 3D viewport's canvas colour in light mode, or None for the default dark studio."""
        return None if theme.ACTIVE.name == "dark" else theme.ACTIVE.canvas

    def on_theme(self, name: str) -> None:
        """Switch the whole application to ``name`` live, with no restart and no dialog."""
        tokens = theme.THEMES.get(name)
        if tokens is None:
            return
        app_settings().setValue(theme.THEME_KEY, name)
        app = QApplication.instance()
        if isinstance(app, QApplication):
            theme.apply(app, tokens)
            for top in QApplication.topLevelWidgets():
                if isinstance(top, MainWindow):
                    top._apply_theme()
        else:
            self._apply_theme()

    def _apply_theme(self) -> None:
        """Recolour every panel, scene, icon and overlay on this window after ``theme.apply``."""
        active_name = theme.ACTIVE.name
        for key, action in self.act_theme.items():
            blocked = action.blockSignals(True)
            action.setChecked(key == active_name)
            action.blockSignals(blocked)
        if self._settings_dialog is not None:
            self._settings_dialog.sync()
        self.header.refresh_theme()
        self.scene.refresh_theme()
        self.view.refresh_theme()
        self.schematic_view.refresh_theme()
        self._last_schematic_sig = None
        self.system_view.refresh_theme(language=current_language())
        if self._vtk_renderer is not None:
            from . import view3d

            view3d.set_background_hex(self._vtk_renderer, self._3d_background_hex())
            if self.vtk_widget is not None and self.dock_3d.isVisible():
                self.vtk_widget.GetRenderWindow().Render()
        # Library group counts carry an explicit tertiary foreground; part icons follow
        # ``theme.ACTIVE.icon_tile`` dynamically through ``_PartIconEngine``.
        tertiary = QColor(theme.ACTIVE.text_tertiary)
        for index in range(self.library_tree.topLevelItemCount()):
            group = self.library_tree.topLevelItem(index)
            if group is not None:
                group.setForeground(1, tertiary)
        self.library_tree.viewport().update()
        self.part_list.refresh_theme()
        self._refresh_nets_panel(self._last_ratsnest)
        self._refresh_problems_bar()
        if self._last_lvs is not None:
            self._refresh_drc_panel(self._last_violations, self._last_lvs)
        self._say_finding(self.drc_tree.currentItem())
        if self._bom_dialog is not None:
            self._bom_dialog.refresh_theme()
        if self._simulation_window is not None:
            self._simulation_window.refresh_theme()
        if self._history_dialog is not None:
            self._history_dialog.refresh_theme()
        if self._guide_pages_widget is not None:
            self._refresh_guide_tree_theme()
            if self._bench_widget is not None:
                self._bench_widget.refresh_theme()
        if self._properties_filled:
            self._refresh_properties()
        # (-1, -1) is "never hovered yet": said again, it would print "hole —" where a
        # window that has just opened says nothing.
        if self._hovered_hole != HoleCoord(-1, -1):
            self._on_hovered_hole(self._hovered_hole.col, self._hovered_hole.row)
        if self._autosave_complained:
            self.label_warning.setText(
                theme.ink(t("Could not write the recovery file — save your work yourself."), "warning")
            )
        self._refresh_status()
        self.toasts.refresh_theme()
        if self._home_page is not None:
            self._home_page.refresh_theme()
        if self.command_palette.isVisible():
            self.command_palette.update()
        self.update()

    def _refresh_guide_tree_theme(self) -> None:
        """Recolour existing build-guide step rows without regenerating the guide."""
        tree = self._guide_tree_widget
        if tree is None:
            return
        secondary = QColor(theme.colour("secondary"))
        text = QColor(theme.colour("text"))
        blocked = tree.blockSignals(True)
        try:
            for i in range(tree.topLevelItemCount()):
                head = tree.topLevelItem(i)
                if head is None:
                    continue
                for j in range(head.childCount()):
                    row = head.child(j)
                    if row is not None and row.data(0, ROLE_STEP_FOCUS) is not None:
                        dim = row.checkState(0) == Qt.CheckState.Checked
                        row.setForeground(0, secondary if dim else text)
        finally:
            tree.blockSignals(blocked)
        tree.viewport().update()

    def on_reduce_motion(self, on: bool) -> None:
        """Apply Reduce Motion live across every animation and remember it."""
        motion.set_reduced(on)
        app_settings().setValue(motion.REDUCE_MOTION_KEY, on)
        self.notify(
            t("Reduce Motion turned on.") if on else t("Reduce Motion turned off."),
            kind="info",
            duration_ms=3000,
        )

    def _render_step_images(self, document: PerfDocument, guide: Guide) -> dict[str, bytes] | None:
        """One 3D picture per build step, counted out loud, with a way to do without them.

        None when the user chose to skip the pictures; empty where there is nothing to
        render into. On a machine with no offscreen GL -- a VM, a remote session, an old
        driver -- VTK does not raise, it ends the process, so exporting a guide would take
        the application down with every unsaved edit in it. A guide without pictures is
        still a complete guide; losing the board is not recoverable.

        IT USED TO BE A WAIT CURSOR AND NOTHING ELSE, on the belief that it took well under
        a second. atmega328-relay's 83 steps take about forty, and Windows calls a window
        that has not answered for five "Not Responding". The render stays on this thread --
        VTK's GL context lives here and nowhere else -- so it reports after each picture and
        the events are pumped from there, behind the same guard ``_run_planner`` raises: the
        window disabled, and the file watcher and ``closeEvent`` standing down.
        """
        from . import view3d

        if not view3d.offscreen_gl_available():
            return {}
        started = time.perf_counter()
        skipped = False
        dialog: QProgressDialog | None = None

        def progress(done: int, of: int) -> bool:
            nonlocal dialog, skipped
            if dialog is None and time.perf_counter() - started > self.PLANNER_GRACE_S:
                dialog = PlannerCard(
                    t("Drawing the build steps…"), t("Skip the Pictures"), 0, of, self
                )
                dialog.setWindowTitle(t("Build Guide"))
                dialog.setWindowModality(Qt.WindowModality.WindowModal)
                dialog.setMinimumDuration(0)
                dialog.setAutoClose(False)
                dialog.setAutoReset(False)
                dialog.show()
            if dialog is not None:
                dialog.setValue(done)
                dialog.setLabelText(
                    t("Drawing step {done} of {total}…").format(done=done, total=of)
                )
            QApplication.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)
            if dialog is not None and dialog.wasCanceled():
                skipped = True
                return False
            return True

        self.setEnabled(False)
        self._planner_running = True
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            images = view3d.render_step_images(document, guide, self.lookup, progress=progress)
        finally:
            QApplication.restoreOverrideCursor()
            self._planner_running = False
            if dialog is not None:
                dialog.close()
            self.setEnabled(True)
        return None if skipped else images

    def on_export_guide(self) -> None:
        """Write the build guide where the user says -- beside the board by default -- and
        say what it could not cover.

        Four files rather than one, because they get used in different places: the HTML
        on a phone at the bench, the CSVs in a spreadsheet or an order, the JSON by
        whatever comes next. The 1:1 PDF sheets are a separate export because they are a
        separate thing -- a template you hold against the board, not a document you read.
        Asked BEFORE the pictures are drawn, which is the part that takes a while.
        """
        chosen = self._ask_where_to_export(
            t("Export Build Guide — the cut list, parts list and JSON go beside it"),
            f"{self._export_stem()}_guide.html",
            t("HTML page (*.html)"),
        )
        if chosen is None:
            return
        base = _base_without_suffix(chosen, (".html", ".htm"))
        stem = base.removesuffix("_guide")
        guide = build_guide(
            self.bus.document, self.lookup, GuideOptions(language=self._guide_language())
        )

        # One 3D render per step, before anything is written -- see _render_step_images.
        rendered = self._render_step_images(self.bus.document, guide)
        images = rendered or {}

        written: list[Path] = []
        try:
            for path, text in (
                (_ensure_suffix(chosen, ".html", (".htm",)), guide_to_html(guide, images)),
                (chosen.with_name(f"{stem}_cut_list.csv"), cut_list_to_csv(guide)),
                (chosen.with_name(f"{stem}_bom.csv"), bom_to_csv(guide)),
                (chosen.with_name(f"{stem}_guide.json"), guide_to_json(guide)),
            ):
                if path.suffix == ".csv":
                    write_csv(path, text)
                else:
                    path.write_text(text, encoding="utf-8")
                written.append(path)
        except OSError as err:
            QMessageBox.critical(
                self,
                t("Export failed"), _not_written(t("Could not write the guide: {err}"), err))
            return

        without = f" ({t('without its pictures')})" if rendered is None else ""
        self.statusBar().showMessage(
            f"{describe_guide(guide)} — "
            + t("{name} and {count} more").format(name=written[0].name, count=len(written) - 1)
            + without,
            0,
        )
        gaps = [w for w in guide.warnings if is_guide_gap(w)]
        if gaps:
            # Said in a dialog, not just the status bar: each of these is a statement that
            # the guide describes less than the whole build, and a user who misses it will
            # follow the steps to the end and find the board does not work.
            lines = "\n".join(f"  • {w.message}" for w in gaps)
            QMessageBox.warning(
                self,
                t("The guide has gaps"),
                counted(
                    len(gaps),
                    t("Written to {folder}, with {count} thing it could not cover:"),
                    t("Written to {folder}, with {count} things it could not cover:"),
                    folder=written[0].parent,
                )
                + f"\n\n{lines}",
            )
        # A note -- a board's edge fingers -- is not a gap, and a warning box for it on
        # every export of a stock board taught people to dismiss the box unread.
        notes = [w.message for w in guide.warnings if not is_guide_gap(w)]
        if notes:
            self._offer_to_open(written, notes=notes)
        else:
            self._offer_to_open(written)

    def on_export_schematic_dialog(self) -> None:
        """Ask for page frame (Auto / A4 / A3) and optional title block, then export."""
        drawing = build_schematic(self.bus.system_document, self.lookup)
        if not drawing.symbols:
            QMessageBox.information(
                self, t("Nothing to export"), t("This document has no parts to draw yet.")
            )
            return
        choice = _export_schematic_options_default(self, self.bus.system_document.meta.name)
        if choice is None:
            return
        page_size, title_block = choice
        self.on_export_schematic(page_size=page_size, title_block=title_block)

    def on_export_schematic(
        self,
        *,
        page_size: SheetPageSize = "auto",
        title_block: TitleBlock | None = None,
    ) -> None:
        """Write the circuit as a sheet -- SVG, PDF and PNG under the one name asked for,
        beside the board unless told otherwise.

        Three files for the reason the guide writes four -- they get used in different
        places. The SVG is the drawing itself, vector, editable in any illustration tool and
        embeddable in a page; the PDF is the one you print and put next to the board; the
        PNG is what gets pasted into the message that asks somebody why the circuit does not
        work, which is the single most useful thing to attach to that message.

        ALL THREE COME OUT OF THE SVG (``ui/export_schematic.py``), ALWAYS IN PAPER INK
        (white paper, dark ink) even when the window is in Night/dark theme, so they cannot
        disagree about what the circuit is. And the sheet is built here rather than read off
        the panel: the panel may never have been opened, and the export must not depend on
        whether somebody looked at it first.
        """
        drawing = build_schematic(self.bus.system_document, self.lookup)
        if not drawing.symbols:
            QMessageBox.information(
                self, t("Nothing to export"), t("This document has no parts to draw yet.")
            )
            return
        chosen = self._ask_where_to_export(
            t("Export Schematic — the SVG and PNG are written beside it"),
            f"{self._export_stem()}_schematic.pdf",
            t("PDF (*.pdf)"),
        )
        if chosen is None:
            return

        svg = drawing_to_svg(
            drawing,
            title=self.bus.system_document.meta.name,
            ink=PAPER,
            page_size=page_size,
            title_block=title_block,
        )
        written: list[Path] = []
        # Seconds, not milliseconds, on a real circuit -- Qt paginating the PDF and
        # rasterising the PNG -- and it used to give no sign at all that anything was
        # happening. Not worth a dialog; worth a cursor.
        failure: Exception | None = None
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        base = _base_without_suffix(chosen, (".pdf", ".svg", ".png"))
        try:
            sheet = chosen.with_name(f"{base}.svg")
            sheet.write_text(svg, encoding="utf-8")
            written.append(sheet)
            written.append(
                svg_to_pdf(
                    svg,
                    chosen.with_name(f"{base}.pdf"),
                    title=self.bus.system_document.meta.name,
                    page_size=page_size,
                )
            )
            written.append(svg_to_png(svg, chosen.with_name(f"{base}.png")))
        except (OSError, SchematicRenderError) as err:
            failure = err
        finally:
            QApplication.restoreOverrideCursor()
        if failure is not None:
            QMessageBox.critical(
                self,
                t("Export failed"),
                _not_written(t("Could not write the schematic: {err}"), failure),
            )
            return

        self.statusBar().showMessage(
            counted(len(drawing.symbols), t("{count} part"), t("{count} parts"))
            + " — "
            + t("{name} and {count} more").format(name=written[0].name, count=len(written) - 1),
            8000,
        )
        self._offer_to_open(
            written, title=t("Schematic written"), open_label=t("Open the Sheet")
        )

    def _offer_to_open(
        self,
        written: list[Path],
        title: str | None = None,
        open_label: str | None = None,
        notes: list[str] | None = None,
    ) -> None:
        """Several files, and a way to reach them.

        The export used to end at a line in the status bar naming a file in a directory
        the user then had to go and find. The guide is the thing this whole application
        is for -- somebody is standing at a bench about to solder -- so the last step of
        producing it should not be a file-manager expedition. The schematic export borrows
        it with its own two words, because the same objection applies to a sheet.

        ``written[0]`` is the one the Open button opens, so a caller puts the file a person
        would actually read first in the list. ``notes`` are the guide's notes, said as the
        box's details: something to know, not something missing (``guide.is_guide_gap``).
        """
        box = QMessageBox(self)
        box.setWindowTitle(title or t("Build guide written"))
        box.setText(f"<b>{written[0].name}</b>")
        others = len(written) - 1
        box.setInformativeText(
            (
                t("Written to {folder}.") if others == 0
                else t("Written to {folder}, with one other file.") if others == 1
                else t("Written to {folder}, with {count} other files.")
            ).format(folder=written[0].parent, count=others)
        )
        if notes:
            box.setDetailedText("\n\n".join(f"• {note}" for note in notes))
        open_it = box.addButton(
            open_label or t("Open the Guide"), QMessageBox.ButtonRole.AcceptRole
        )
        show_it = box.addButton(t("Show the Folder"), QMessageBox.ButtonRole.ActionRole)
        box.addButton(t("Close"), QMessageBox.ButtonRole.RejectRole)
        _answer(box)
        if box.clickedButton() is open_it:
            # The HTML, which is the one written to be read: offline, on a phone at the
            # bench. Handed to the desktop rather than to a browser by name, because
            # which browser is not this application's business.
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(written[0])))
        elif box.clickedButton() is show_it:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(written[0].parent)))

    def on_shortcuts(self) -> None:
        _answer(ShortcutsDialog(self._menus, self))

    def on_about(self) -> None:
        _answer(self.about_dialog())

    def about_dialog(self) -> QDialog:
        """The version, in a form someone can copy into a bug report, and who makes it.

        Selectable text rather than a picture: the whole point of the line is that it can be
        pasted. Under a rule, the Medinstech mark and the site, each a link to it
        (``ui/brand.py``).
        """
        dialog = QDialog(self)
        dialog.setWindowTitle(t("About Perfboard Studio"))
        dialog.setFixedWidth(450)
        column = QVBoxLayout(dialog)
        column.setContentsMargins(24, 22, 24, 18)
        column.setSpacing(14)
        top = QHBoxLayout()
        top.setSpacing(14)
        icon_path = Path(__file__).resolve().parent / "assets" / "perfboard-studio.png"
        if icon_path.exists():
            mark = QLabel()
            mark.setPixmap(
                QIcon(str(icon_path)).pixmap(QSize(52, 52), dialog.devicePixelRatioF())
            )
            top.addWidget(mark, 0, Qt.AlignmentFlag.AlignTop)
        words = QVBoxLayout()
        words.setSpacing(4)
        title = QLabel(theme.heading("Perfboard Studio"))
        theme.size(title, 15)
        words.addWidget(title)
        # The version once, in the line that is copied into a bug report; the title is the
        # name. And both licences: the meshes are KiCad's and CC-BY-SA, which "Apache-2.0"
        # alone said they were not.
        self.about_text = QLabel(
            f"{describe_version()}\n\n"
            + t("Perfboard layout design, verification and a soldering guide.")
            + "\n"
            + t("Code: Apache-2.0 · 3D part models: CC-BY-SA 4.0, from KiCad")
            + "\ngithub.com/medinstech/perfboard-studio"
        )
        self.about_text.setTextFormat(Qt.TextFormat.PlainText)
        self.about_text.setWordWrap(True)
        self.about_text.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        theme.tone(self.about_text, "secondary")
        words.addWidget(self.about_text)
        top.addLayout(words, 1)
        column.addLayout(top)
        rule = QFrame()
        rule.setFrameShape(QFrame.Shape.HLine)
        column.addWidget(rule)
        maker = QHBoxLayout()
        maker.setContentsMargins(0, 2, 0, 2)
        maker.setSpacing(10)
        self.about_brand = BrandLink("about")
        maker.addWidget(self.about_brand)
        maker.addStretch(1)
        site = QLabel(f'<a href="{BRAND_URL}">www.medinstech.com</a>')
        site.setTextFormat(Qt.TextFormat.RichText)
        site.setToolTip(t("Open www.medinstech.com"))
        site.linkActivated.connect(lambda _href: open_home_page())
        theme.size(site, theme.CAPTION_PX)
        maker.addWidget(site)
        column.addLayout(maker)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok)
        buttons.accepted.connect(dialog.accept)
        column.addWidget(buttons)
        dialog.adjustSize()
        return dialog

    # -- updates -------------------------------------------------------------
    #
    # PLAN.md §14's last unwritten line. Every decision lives in updates.py and every
    # byte on the wire in ui/updater.py; what is left here is the policy a window has to
    # hold -- when to look, who to tell, and what a Hide means.

    def consider_checking_for_updates(self) -> None:
        """The daily check, and the one question that has to be answered before it.

        Called from ``main()`` a moment after the window is on screen, never from the
        constructor: a check is a network request, and a window that makes one while it
        is being built makes one in every test that builds a window.
        """
        # Not on top of another question. The recovery offer runs a moment earlier on the
        # same loop and holds a modal open; a second modal over it stacked two dialogs on a
        # board the user had not seen yet. Asked again once the first is answered.
        if QApplication.activeModalWidget() is not None:
            QTimer.singleShot(
                UPDATE_CHECK_DELAY_MS, self, self.consider_checking_for_updates
            )
            return
        settings = app_settings()
        preference = updater.stored_preference(settings)
        if preference is None:
            preference = self._ask_about_updates(settings)
        if not preference:
            return
        if not is_check_due(updater.last_checked(settings), updater.now_iso()):
            return
        self._start_update_check(by_hand=False)

    def _ask_about_updates(self, settings: QSettings) -> bool:
        """Asked once, on the first run, and remembered.

        An update check is a request to GitHub carrying this machine's address, and a
        tool that quietly starts making them has decided something on the user's behalf.
        One sentence, two buttons, and either answer is a menu item away afterwards.
        """
        box = QMessageBox(self)
        box.setWindowTitle(t("Check for updates?"))
        box.setText(t("Should Perfboard Studio look for new versions?"))
        box.setInformativeText(
            t(
                "It would ask GitHub once a day, as the window opens, and tell you when a "
                "newer release exists. Nothing is downloaded or installed without you "
                "asking for it. Either answer can be changed in the Help menu."
            )
        )
        yes = box.addButton(t("Check for Updates"), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(t("Do Not Check"), QMessageBox.ButtonRole.RejectRole)
        _answer(box)
        enabled = box.clickedButton() is yes
        updater.remember_preference(settings, enabled)
        self.act_auto_updates.setChecked(enabled)
        return enabled

    def on_check_for_updates(self) -> None:
        """Help > Check for Updates. Says something either way, because it was asked."""
        self.statusBar().showMessage(t("Checking for updates…"), 4000)
        self._start_update_check(by_hand=True)

    def _start_update_check(self, *, by_hand: bool) -> None:
        self._update_asked_by_hand = by_hand
        self._checker().check(__version__)

    def _checker(self) -> updater.UpdateChecker:
        """The checker, built on first use and then kept: one object owns the transfer."""
        if self._update_checker is None:
            checker = updater.UpdateChecker(self)
            checker.checked.connect(self._on_update_checked)
            checker.checkFailed.connect(self._on_update_check_failed)
            checker.downloadProgress.connect(self.update_bar.show_progress)
            # After the strip, which the card reads it from.
            checker.downloadProgress.connect(lambda *_: self._refresh_home_update())
            checker.downloaded.connect(self._on_update_downloaded)
            checker.downloadFailed.connect(self._on_update_download_failed)
            self.update_bar.stalled.connect(self._refresh_home_update)
            self._update_checker = checker
        return self._update_checker

    def _on_update_checked(self, release: Release | None) -> None:
        settings = app_settings()
        # Stamped on a finished check and not on a failed one, so that a laptop which was
        # offline this morning looks again this afternoon rather than tomorrow.
        updater.remember_check(settings, updater.now_iso())
        if release is None:
            if self._update_asked_by_hand:
                self.statusBar().showMessage(
                    t("Perfboard Studio {version} is the newest release.").format(version=__version__),
                    6000,
                )
            return
        # A version somebody pressed Hide on stays hidden -- unless they came from the
        # menu, in which case they have just asked about exactly that version.
        if not self._update_asked_by_hand and release.version == updater.skipped_version(settings):
            return
        self._update_release = release
        self._update_noticed = True
        self.update_bar.announce(
            release, __version__, downloadable=updater.installable_asset(release) is not None
        )
        self._refresh_update_surfaces()

    def _on_update_check_failed(self, message: str) -> None:
        # Only when somebody asked. An automatic check that could not reach GitHub has
        # found out nothing, and nothing is not worth a strip across somebody's board.
        if self._update_asked_by_hand:
            self.statusBar().showMessage(
                t("Could not check for updates: {reason}").format(reason=message), 8000
            )

    def _on_update_download(self) -> None:
        release = self._update_release
        if release is None:  # pragma: no cover - the button only exists after a check
            return
        asset = updater.installable_asset(release)
        if asset is None:
            # A pip install, or a machine this project publishes no installer for. The
            # release page answers both, and it is where "install from source" is written.
            updater.open_url(release.url)
            return
        self.update_bar.show_progress(0, asset.size)
        self._update_busy = True
        self._refresh_update_surfaces()
        self._checker().download(release, asset)

    def _update_action(self) -> str:
        """What the primary button of every update surface does now: ``"download"``,
        ``"install"``, or ``""`` for none (a download is under way, a file that cannot
        install itself is waiting, or there is no installer for this build)."""
        release = self._update_release
        if release is None or self._update_busy:
            return ""
        if self._downloaded_update is not None:
            return "install" if self._can_install_update() else ""
        return "download" if updater.installable_asset(release) is not None else ""

    def _can_install_update(self) -> bool:
        checker = self._update_checker
        return (
            checker is not None
            and checker.verified_digest is not None
            and updater.can_install_in_place()
        )

    def _refresh_update_surfaces(self) -> None:
        """The header's pill and Home's card follow the strip's state, so a newer release
        is seen on the board and on the home page, and the strip stays where progress and
        Install happen."""
        release = self._update_release if self._update_noticed else None
        action = self._update_action()
        # A download started from Home's card turns the strip from announcing to progress
        # without putting it up or down, and over Home that is when it has to appear.
        self._sync_update_strip()
        self.header.set_update(release.version if release is not None else None)
        if self._notes_dialog is not None and shiboken6.isValid(self._notes_dialog):
            self._notes_dialog.set_action(action)
        self._refresh_home_update()

    def _refresh_home_update(self) -> None:
        """Home's update card as the release and the strip stand now."""
        home = self._home_page
        if home is None:
            return
        release = self._update_release if self._update_noticed else None
        summary = highlights(release.notes) if release is not None else []
        home.set_update(
            release.version if release is not None else None,
            summary=" · ".join(summary),
            action=self._update_action(),
            status=self._update_status(),
        )

    def _update_status(self) -> UpdateStatus:
        """Where the download or the install stands, READ OFF THE STRIP for Home's card.

        Read rather than kept a second time: the strip already goes through every state
        (``updater.UpdateBar``), and a card told separately is a card that can say "is
        available" under a strip saying "was not installed" -- which is the screen this
        replaced. A strip that is down, or only announcing, leaves the card its summary.
        """
        bar = self.update_bar
        if bar.isHidden() or not bar.act_hide.isHidden():
            return UpdateStatus()
        if bar.downloading:
            return UpdateStatus(
                detail=bar.detail.text(),
                progress=(bar.progress.value(), bar.progress.maximum()),
                cancel=True,
                flowing=bar.progress.flowing,
            )
        headline = bar.headline.text()
        return UpdateStatus(
            headline=headline,
            detail=bar.detail.text() if not bar.detail.isHidden() else "",
            trouble=headline
            in (t("The update was not installed."), t("The update could not be downloaded.")),
            reveal=not bar.act_reveal.isHidden(),
            landed=bar.landed,
        )

    def _on_update_surface_action(self) -> None:
        """The pill, the card and the notes dialog all press the same button."""
        action = self._update_action()
        if action == "install":
            self._on_update_install()
        elif action == "download":
            self._on_update_download()

    def _on_update_notes(self) -> None:
        release = self._update_release
        if release is None:
            updater.open_url(RELEASES_PAGE_URL)
            return
        # In the window, not on a web page; the page is one button away inside it. Not
        # modal: the news can sit beside the board -- and one, not a new one per click.
        if self._notes_dialog is not None and shiboken6.isValid(self._notes_dialog):
            self._notes_dialog.set_action(self._update_action())
            self._notes_dialog.raise_()
            self._notes_dialog.activateWindow()
            return
        dialog = updater.ReleaseNotesDialog(release, action=self._update_action(), parent=self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.installRequested.connect(self._on_update_install)
        dialog.downloadRequested.connect(self._on_update_download)
        self._notes_dialog = dialog
        dialog.show()

    def _on_update_install(self) -> None:
        """Install and Restart: the one click that runs something, and never before it.

        The order is the point. The unsaved-work question is asked FIRST, as on the close
        button, and Cancel there ends everything. Then the installer is started (its
        checksum taken again, Windows' own elevation prompt) -- and only if that started
        does this window close, through ``closeEvent`` so nothing else about closing
        differs. A refused prompt leaves a window that is still open with its work saved.
        """
        checker = self._update_checker
        path = self._downloaded_update
        if checker is None or path is None or checker.verified_digest is None:
            return
        if self._planner_running:
            self.statusBar().showMessage(
                t("Still planning — cancel it or wait for it before closing."), 6000
            )
            return
        if not self._offer_to_save():
            return
        # The release being installed, which decides whether its signature is required; a
        # window that no longer knows it holds the installer to the signature.
        installing = self._update_release.version if self._update_release is not None else ""
        attempt = updater.start_install(path, checker.verified_digest, version=installing)
        if not attempt.started:
            if attempt.discarded:
                self._downloaded_update = None
                checker.verified_digest = None
            self.update_bar.show_install_problem(attempt.message, retry=not attempt.discarded)
            self._refresh_update_surfaces()
            return
        self._closing_for_update = True
        try:
            self.close()
        finally:
            self._closing_for_update = False

    def _on_update_reveal(self) -> None:
        if self._downloaded_update is not None:
            updater.open_in_file_manager(self._downloaded_update)

    def _on_update_cancel(self) -> None:
        if self._update_checker is not None:
            self._update_checker.cancel()
        self._update_busy = False
        self.update_bar.dismiss()
        self._refresh_update_surfaces()

    def _on_update_downloaded(self, path: str, verified: bool) -> None:
        self._downloaded_update = path
        self._update_busy = False
        self.update_bar.show_downloaded(
            path, verified, can_install=verified and self._can_install_update()
        )
        self._refresh_update_surfaces()

    def _on_update_download_failed(self, message: str) -> None:
        self._update_busy = False
        self.update_bar.show_failure(message)
        self._refresh_update_surfaces()

    def _on_update_dismissed(self) -> None:
        if self._update_release is not None:
            updater.remember_skip(app_settings(), self._update_release.version)
        self._update_noticed = False
        self.update_bar.dismiss()
        self._refresh_update_surfaces()

    def _on_update_closed(self) -> None:
        """Close the strip and remember nothing.

        The Downloaded and could-not-download strips used to offer only Hide -- which
        skips the version for good, so closing the strip after a successful download told
        the application never to mention the release the user had just fetched.
        """
        self.update_bar.dismiss()

    def _on_automatic_updates_toggled(self, enabled: bool) -> None:
        updater.remember_preference(app_settings(), enabled)

    # -- settings ------------------------------------------------------------

    def on_settings(self, category: str | None = None) -> SettingsDialog:
        """Settings (Ctrl+,): every preference in one window, each row the same action
        its menu item, the Show button or the header's sun and moon is (``ui/settings.py``)."""
        if self._settings_dialog is None:
            self._settings_dialog = SettingsDialog(
                self, self._settings_categories(), self._settings_rows
            )
        self._settings_dialog.open_at(category)
        return self._settings_dialog

    def _settings_categories(self) -> list[SettingsCategory]:
        return [
            SettingsCategory("general", "home", t("General"),
                             t("The language, how the window opens and what the wheel does.")),
            SettingsCategory("appearance", "sun", t("Appearance"),
                             t("Kept on this computer, the same for every board.")),
            SettingsCategory("shown", "show", t("Shown on the Board"),
                             t("The same switches as the Show button in the board's corner.")),
            SettingsCategory("wiring", "autoroute", t("Wiring"),
                             t("How Auto-wire wires every board you open on this computer.")),
            SettingsCategory("files", "save", t("Files and Updates"),
                             t("Saving, and whether to look for a new version.")),
        ]

    def _settings_rows(self) -> list[SettingRow]:
        """What Settings shows, asked for each time it opens: a hidden update has a row
        only while there is one."""
        settings = app_settings()
        next_start = t("At next start")
        rows = [
            SettingRow("general", t("Language"),
                       t("The language of the menus, the tips and the build guide."),
                       SettingChoice(self.act_language), "Language dil", next_start),
            SettingRow("general", t("Start on Home"),
                       t("Open on Home, with the examples and the boards you had open last."),
                       SettingToggle(self.act_start_on_home), "Start on Home welcome ana sayfa"),
            SettingRow("general", t("Mouse Wheel"),
                       t("Zoom with the wheel, or scroll with it and zoom with Ctrl+wheel."),
                       SettingChoice({str(k): a for k, a in self.act_wheel.items()}),
                       "Mouse Wheel trackpad scroll zoom"),
            SettingRow("appearance", t("Theme"),
                       t("The window's colours. Changes at once."),
                       SettingChoice(self.act_theme, segmented=True), "Theme dark light"),
            SettingRow("appearance", t("Reduce Motion"),
                       t("Panels, menus and the board appear in place, without sliding or fading."),
                       SettingToggle(self.act_reduce_motion), "Reduce Motion animation"),
            SettingRow("appearance", t("Board Colour"),
                       t("Draw every board in this colour in this window; the file keeps its own."),
                       SettingSwatches(self.act_colour,
                                       {scheme.key: scheme.fill for scheme in BOARD_SCHEMES}),
                       "Board Colour mask"),
        ]
        shown = (
            (self.act_ratsnest, t("The lines between pins that still have to be joined.")),
            (self.act_rulers, t("The letters and numbers along the board's edges.")),
            (self.act_pin_names, self.act_pin_names.toolTip()),
            (self.act_values, self.act_values.toolTip()),
            (self.act_board_labels, self.act_board_labels.toolTip()),
            (self.act_far_side, self.act_far_side.toolTip()),
            (self.act_net_names, self.act_net_names.toolTip()),
            (self.act_off_board, self.act_off_board.toolTip()),
            (self.act_net_spotlight, self.act_net_spotlight.toolTip()),
            (self.act_3d_xray, self.act_3d_xray.toolTip()),
            (self.act_3d_ceiling, self.act_3d_ceiling.toolTip()),
        )
        for action, why in shown:
            extra = (
                "spotlight focus odak net"
                if action is self.act_net_spotlight
                else (
                    "3d xray translucent transparan"
                    if action is self.act_3d_xray
                    else (
                        "3d height ceiling limit yükseklik tavan"
                        if action is self.act_3d_ceiling
                        else ""
                    )
                )
            )
            rows.append(
                SettingRow("shown", plain_text(action.text()), why, SettingToggle(action), extra)
            )
        rows += [
            SettingRow("wiring", plain_text(self.style_menu.title()),
                       self._style_menu_tips["style"], SettingChoice(self.act_style),
                       "Wiring Style routing auto-wire"),
            SettingRow("wiring", plain_text(self.crossing_menu.title()),
                       self._style_menu_tips["crossing"], SettingChoice(self.act_crossing),
                       "When a Trace Must Cross jumper hop"),
            SettingRow("wiring", plain_text(self.wire_shape_menu.title()), self._wire_shape_tip,
                       SettingChoice(self.act_wire_shape), "Wire Shape straight l-bend grid bends"),
            SettingRow("wiring", plain_text(self.act_both_faces.text()), self._both_faces_tip,
                       SettingToggle(self.act_both_faces), "Wire on Both Faces"),
            SettingRow("files", plain_text(self.act_autosave_file.text()),
                       self.act_autosave_file.toolTip(), SettingToggle(self.act_autosave_file),
                       "Autosave to the File"),
            SettingRow("files", plain_text(self.act_auto_updates.text()),
                       self.act_auto_updates.toolTip(), SettingToggle(self.act_auto_updates),
                       "Check Automatically at Startup updates",
                       # Three states, said as three: never asked is not "off".
                       lambda: t("Not chosen yet")
                       if updater.stored_preference(app_settings()) is None else ""),
        ]
        skipped = updater.skipped_version(settings)
        if skipped:
            rows.append(SettingRow(
                "files", t("Hidden Update"),
                t("You hid version {version}, so it is not offered again.").format(version=skipped),
                SettingButton(t("Offer It Again"), self._offer_skipped_again),
                "Skip this version hidden update",
            ))
        return rows

    def _offer_skipped_again(self) -> None:
        updater.remember_skip(app_settings(), "")
        self._refresh_update_surfaces()

    def _on_start_on_home(self, on: bool) -> None:
        app_settings().setValue(SHOW_WELCOME_KEY, bool(on))
        home = getattr(self, "_home_page", None)
        if home is not None:
            home.set_show_at_start(bool(on))

    def _header_recent(self) -> list[tuple[str, str, Callable[[], None]]]:
        """The last three boards, for ☰, opened as File ▸ Open Recent opens them."""
        files = [Path(path) for path in self._recent_paths()]
        found: list[tuple[str, str, Callable[[], None]]] = [
            (file.name, str(file), partial(self.on_open_recent, file))
            for file in files
            if file.is_file()
        ]
        return found[:3]



def _language_argument(argv: list[str]) -> str | None:
    """``--lang tr`` or ``--lang=tr``, or None to work it out from the environment."""
    for index, arg in enumerate(argv):
        if arg.startswith("--lang="):
            return arg.split("=", 1)[1]
        if arg == "--lang" and index + 1 < len(argv):
            return argv[index + 1]
    return None


def _describe_part_refresh(refresh: PartRefresh) -> str:
    """Human-readable summary of what a re-imported netlist changes on one existing part."""
    pieces: list[str] = []
    if refresh.new_value is not None:
        pieces.append(f"{refresh.old_value or '—'} → {refresh.new_value or '—'}")
    if refresh.new_footprint_id is not None:
        pieces.append(f"{refresh.old_footprint_id} → {refresh.new_footprint_id}")
    if refresh.new_pin_names is not None:
        pieces.append(t("pin names updated"))
    if refresh.new_pin_roles is not None:
        pieces.append(t("pin roles updated"))
    if refresh.new_symbol is not None:
        pieces.append(t("symbol → {symbol}").format(symbol=refresh.new_symbol))
    summary = " · ".join(pieces)
    if refresh.blocked_by_lock:
        locked_note = t("locked — unlock to change package")
        return f"{summary} ({locked_note})" if summary else locked_note
    return summary


class _NetlistRefreshDialog(QDialog):
    """Preview of existing parts that a re-imported KiCad netlist disagrees with.

    Each part can be ticked on or off; a locked placed component whose package would change
    is shown unchecked and disabled so the batch cannot fail on Apply. Accepting dispatches
    one ``part.refreshMany`` command for every ticked row.
    """

    def __init__(
        self,
        refreshes: Sequence[PartRefresh],
        source_name: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._refreshes = tuple(refreshes)
        self.setWindowTitle(t("Update Parts from Netlist"))
        self.resize(620, 360)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(theme.SPACE["xl"], theme.SPACE["xl"], theme.SPACE["xl"], theme.SPACE["lg"])
        layout.setSpacing(theme.SPACE["md"])

        intro = QLabel(
            t(
                "{name} differs from existing parts in this design. Choose which updates to "
                "apply (one Undo step)."
            ).format(name=source_name)
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        self.tree = QTreeWidget(self)
        self.tree.setRootIsDecorated(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setAlternatingRowColors(True)
        self.tree.setHeaderLabels([t("Part"), t("Where"), t("Changes")])
        self._rows: list[tuple[QTreeWidgetItem, PartRefresh]] = []
        for refresh in self._refreshes:
            row = QTreeWidgetItem(
                [
                    refresh.ref,
                    t("On board") if refresh.placed else t("Schematic"),
                    _describe_part_refresh(refresh),
                ]
            )
            if refresh.blocked_by_lock:
                row.setFlags(row.flags() & ~Qt.ItemFlag.ItemIsEnabled)
                row.setCheckState(0, Qt.CheckState.Unchecked)
            else:
                row.setFlags(row.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                row.setCheckState(0, Qt.CheckState.Checked)
            self.tree.addTopLevelItem(row)
            self._rows.append((row, refresh))
        self.tree.resizeColumnToContents(0)
        self.tree.resizeColumnToContents(1)
        self.tree.itemChanged.connect(lambda _item, _col: self._sync_buttons())
        layout.addWidget(self.tree, 1)

        if any(r.placed and r.changes_footprint for r in self._refreshes):
            note = QLabel(
                t(
                    "Changing a placed part's package removes its lead bends; existing wires "
                    "stay for DRC and LVS to check."
                )
            )
            note.setWordWrap(True)
            theme.tone(note, "secondary")
            layout.addWidget(note)

        buttons = QHBoxLayout()
        checkable = sum(1 for r in self._refreshes if not r.blocked_by_lock)
        if checkable > 1:
            btn_all = QPushButton(t("Select All"), self)
            btn_none = QPushButton(t("Select None"), self)
            btn_all.clicked.connect(lambda: self._set_all(True))
            btn_none.clicked.connect(lambda: self._set_all(False))
            buttons.addWidget(btn_all)
            buttons.addWidget(btn_none)
        buttons.addStretch(1)
        self.btn_skip = QPushButton(t("Skip"), self)
        self.btn_apply = QPushButton(t("Update Selected"), self)
        theme.variant(self.btn_apply, "primary")
        self.btn_skip.clicked.connect(self.reject)
        self.btn_apply.clicked.connect(self.accept)
        buttons.addWidget(self.btn_skip)
        buttons.addWidget(self.btn_apply)
        layout.addLayout(buttons)
        self._sync_buttons()

    def _set_all(self, checked: bool) -> None:
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        self.tree.blockSignals(True)
        try:
            for row, refresh in self._rows:
                if not refresh.blocked_by_lock:
                    row.setCheckState(0, state)
        finally:
            self.tree.blockSignals(False)
        self._sync_buttons()

    def _sync_buttons(self) -> None:
        count = len(self.selected_refreshes())
        self.btn_apply.setEnabled(count > 0)
        if count > 0:
            self.btn_apply.setText(t("Update {count} Selected").format(count=count))
        else:
            self.btn_apply.setText(t("Update Selected"))

    def selected_refreshes(self) -> tuple[PartRefresh, ...]:
        return tuple(
            refresh
            for row, refresh in self._rows
            if not refresh.blocked_by_lock and row.checkState(0) == Qt.CheckState.Checked
        )


def _document_arguments(argv: list[str]) -> list[str]:
    """The paths on a command line: everything that is neither a flag nor a flag's value.

    ``--lang tr`` is two arguments, and the second one does not start with ``--``. Taking
    "not a flag" as the whole test made ``perfboard-studio --lang tr board.perf`` -- the
    spelling the README gives -- try to open a file called ``tr`` and exit. The value is
    skipped by the same reading ``_language_argument`` gives it, so the two cannot disagree
    about which argument the language is.
    """
    paths: list[str] = []
    skip_next = False
    for arg in argv[1:]:
        if skip_next:
            skip_next = False
            continue
        if arg in ("--lang", "--page-size"):
            skip_next = True
            continue
        if not arg.startswith("--"):
            paths.append(arg)
    return paths


def _preferred_language(argv: list[str]) -> str | None:
    """The language to start in: the flag, then the variable, then the last choice made.

    Returning None hands the question back to ``set_language``, which reads
    PERFBOARD_STUDIO_LANG and then the system locale. That is why the variable is not read
    here: one place reads it, so the two cannot end up disagreeing about precedence.
    The stored choice sits BELOW the variable deliberately -- an environment variable is
    set for this run, and a menu choice was made for every run.
    """
    from_flag = _language_argument(argv)
    if from_flag:
        return from_flag
    if os.environ.get("PERFBOARD_STUDIO_LANG"):
        return None
    stored = app_settings().value(LANGUAGE_KEY)
    return stored if isinstance(stored, str) and stored else None


def _apply_application_icon(app: QApplication) -> None:
    """The taskbar and window icon, if the generated mark is on disk.

    Unlike the toolbar icons -- which ui/icons.py draws in code precisely so there are no
    files to find -- the application mark has to exist as a real file for the Windows
    installer and the AppImage's desktop entry to point at, so the one that ships is
    generated by ``tools/make_assets.py`` and committed. This loads that same file rather
    than drawing a second one, so the window, the executable and the Start Menu entry
    cannot disagree.

    Silently skipped when it is missing. A working tree that has never run make_assets.py
    should still start; an icon is not worth a traceback.
    """
    icon_path = Path(__file__).resolve().parent / "assets" / "perfboard-studio.png"
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))


def _install_qt_translations(app: QApplication) -> QTranslator | None:
    """Qt's own words -- OK, Cancel, Close, Yes, the file dialogs -- in the window's language.

    ``t()`` translates every string this application writes and none of the ones Qt writes
    for it, so a dialog asked its question in Turkish and offered "OK" and "Cancel" under
    it: the standard buttons of every QDialogButtonBox and QMessageBox in the window. Qt
    ships those translations with PySide6; loading the one for the chosen language is all
    it takes. Returned so the caller can keep it alive -- a QTranslator collected by
    Python takes its strings with it. None, and English, when the file is not there: a
    frozen build that left the translations out still starts.
    """
    code = current_language()
    if code == "en":
        return None
    translator = QtWords(app)
    directory = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    # Qt has no "zh": its Chinese is named for the country, and asked for by the language
    # alone it was not found, so every OK and Cancel stayed in English.
    name = {"zh": "zh_CN"}.get(code, code)
    if not translator.load(f"qtbase_{name}", directory):
        return None
    app.installTranslator(translator)
    return translator


#: ``view3d.PROBE_FLAG``: the argument that makes this process the offscreen-GL probe.
PROBE_FLAG = "--probe-offscreen-gl"

#: The argument that makes this process the MCP server instead of the window: what an MCP
#: client is pointed at on an install that has no Python of its own to run
#: ``python -m perfboard_studio.mcp`` with -- ``perfboard-studio-cli.exe --mcp`` from the
#: Windows installer. Every other argument goes to the server as ``perfboard-studio-mcp``
#: would take it, so ``--mcp board.perf`` opens the board and ``--mcp --http`` serves HTTP.
MCP_FLAG = "--mcp"


def main() -> int:
    # Answered before Qt is touched: --version has to work on a machine where the GUI
    # cannot start, since "it will not launch" is exactly when someone is asked which
    # version they have.
    if "--version" in sys.argv or "-V" in sys.argv:
        print(describe_version())
        return 0

    # Before Qt, and before anything else: this is the child process of
    # view3d.offscreen_gl_available, whose entire job is to find out whether VTK can open
    # an offscreen context here -- by crashing where a crash costs nothing if it cannot.
    # Not a documented option; see PROBE_FLAG. Spelled here rather than read off view3d,
    # because reading it would import VTK on every start to answer a question asked in
    # one process of each run; tests/test_startup.py holds the two spellings together.
    if PROBE_FLAG in sys.argv:
        from . import view3d

        return view3d.probe_offscreen_gl()

    # Before Qt, the language and anything else that could write a byte: on stdio, stdout
    # IS the protocol (docs/MCP.md). tests/test_mcp_stdio.py holds a whole session through
    # this door, and release.yml holds every built bundle to the same check.
    if MCP_FLAG in sys.argv:
        try:
            from perfboard_studio.mcp.server import main as serve_mcp
        except ImportError as missing:
            # Only the optional package itself; a broken import of our own is a bug and
            # says so with its traceback.
            if (missing.name or "").split(".")[0] != "mcp":
                raise
            print(
                'The MCP server is an optional part: pip install "perfboard-studio[mcp]"',
                file=sys.stderr,
            )
            return 1
        return serve_mcp([argument for argument in sys.argv[1:] if argument != MCP_FLAG])

    # Chosen before the window is built, because every menu label is translated once at
    # construction. --lang wins over PERFBOARD_STUDIO_LANG, which wins over the View menu's own
    # choice, which wins over the system locale. See _preferred_language.
    set_language(_preferred_language(sys.argv))

    if "--headless" in sys.argv:
        # Imported here rather than at module scope: the headless run is a program of its
        # own (ui/headless.py) and a GUI start has no reason to pull it in.
        from .headless import headless

        return headless([a for a in sys.argv[1:] if a != "--headless"])

    app = QApplication(sys.argv)
    _apply_application_icon(app)
    qt_words = _install_qt_translations(app)  # noqa: F841 - held for the life of the app
    argv_paths = _document_arguments(sys.argv)
    path: Path | None
    not_understood: Sequence[str] = ()
    if argv_paths:
        path = Path(argv_paths[0])
        # Read and parse failures are reported the same way, because to the person who
        # mistyped a path they are the same mistake.
        text, problem = read_document_text(path)
        if text is None:
            said = problem or t("Could not read the file.")
            return _refuse_to_start(said, said)
        result = persist.deserialize_document(text)
        if not result.ok:
            location = f" (at {result.path})" if result.path else ""
            return _refuse_to_start(
                f"Failed to load {path}: [{result.code}] {result.message}{location}",
                loadproblem.explain(path, text, result),
            )
        document, not_understood = result.document, result.warnings
    else:
        path = None
        document = create_starter_document(
            DocumentMeta(name=UNTITLED_NAME, created=_now_iso(), modified=_now_iso())
        )

    # Properties filled after the window is up (``_fill_properties``): 50 to 80 ms of
    # the first frame, for a panel Home covers on a first start anyway.
    window = MainWindow(document, path, defer_properties=True)
    # Before show(): Home, when it is offered, is the first thing on screen.
    window.offer_home()
    window.show()
    # After show(), because a fit needs the viewport's real size. Opening a file through
    # the dialog fits it; opening one from the command line arrived at a fixed six pixels
    # per millimetre, which is a corner of anything bigger than a 7 × 9 cm board.
    window.view.fit_board()
    # After the window is up rather than while it is being built, and through the event
    # loop rather than in line: the first thing somebody should see is their board, and
    # the reply to an update check arrives on the loop this call is scheduled on.
    QTimer.singleShot(UPDATE_CHECK_DELAY_MS, window, window.consider_checking_for_updates)
    # Before the update check and on a shorter fuse, because it is about work that already
    # exists: a board somebody spent an evening on is a more urgent thing to put in front
    # of them than a release. Still through the event loop, so the window is up and the
    # question arrives over a board rather than instead of one.
    window.start_autosave()

    def say_and_offer() -> None:
        # One after the other: each is a box that waits, and two at once lie on each other.
        window.say_what_was_not_understood(path.name if path else "", not_understood)
        window.offer_recovery()

    QTimer.singleShot(RECOVERY_OFFER_DELAY_MS, window, say_and_offer)
    # After the window is up, like the rest: what moved in 0.23, for somebody upgrading.
    QTimer.singleShot(0, window, window.consider_moved_card)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
