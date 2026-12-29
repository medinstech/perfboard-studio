"""The schematic panel: the sheet ``schematic.py`` generates, on screen and clickable.

WHAT IS EDITABLE HERE IS THE CIRCUIT, AND THE DRAWING IS STILL DERIVED.
``perfboard_studio.schematic`` builds a whole sheet from the document every time; this file
paints one, reports clicks, and hands them back to the window as commands -- add a part,
move it, turn it, draw a wire, name a net, place the lot. What a gesture SENDS is always a
position or a pair of pins, never a change to the document: every edit on this sheet is a
command like any other, so the drawing has no state of its own to get out of step.

NOTHING HERE DECIDES WHAT AN EDIT MEANS. A right-click reports a position and the window
builds the menu, the same division ``view2d.BoardView.contextMenuRequested`` draws: which
command a click becomes depends on whether a part is in the design or on the board, and
this file knows about a drawing.

ONE ITEM PAINTS THE WHOLE SHEET, AND THE HIT TESTING IS DONE BY HAND. A symbol per
``QGraphicsItem`` would give hover and selection for free, and would also mean a bounding
rect and a ``shape()`` per symbol kind, ten of which exist. The drawing is a few hundred
primitives, it is rebuilt wholesale whenever the document changes, and "which symbol is
under this point" is a rectangle test -- so one item, one repaint, and two small
predicates below. What that buys is that the panel has no state the drawing does not
already carry, which is why refreshing it cannot leave anything stale behind.

CROSS-PROBING IS THE POINT OF HAVING IT IN THE WINDOW. LVS says "net VOUT is open" and the
board shows copper; until now there was nothing to look at that said what VOUT *is*.
Clicking a symbol selects that part on the board, clicking a net highlights it there, and
a selection made on the board or in the Nets dock lights up here -- so the two views are
two views of one thing rather than two applications in one window.

Labels are drawn at the size the LAYOUT reserved room for, in millimetres of sheet, and
never smaller than a floor in pixels (``label_px``). They used to hold a fixed pixel size,
the board's reasoning for its reference designators -- but a sheet is not a board with
annotation on it: every lane is placed to clear text of a measured height
(``schematic.REF_BAND_MM`` and its neighbours), and text that did not shrink with the sheet
was two to three times that height at the zoom the panel opens on, so the trunks the layout
had kept out of "NE555" and "10nF" ran through them on screen and nowhere else. The floor
is what the fixed size was protecting: a fitted view whose labels shrank to nothing would
be the one view that says nothing.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Literal

from PySide6.QtCore import QEvent, QLineF, QMimeData, QPoint, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QContextMenuEvent,
    QDrag,
    QDragEnterEvent,
    QDragMoveEvent,
    QDropEvent,
    QFocusEvent,
    QFontMetricsF,
    QKeyEvent,
    QMouseEvent,
    QNativeGestureEvent,
    QPainter,
    QPen,
    QPixmap,
    QPolygonF,
    QResizeEvent,
    QTransform,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QGraphicsItem,
    QGraphicsScene,
    QGraphicsView,
    QStyleOptionGraphicsItem,
    QWidget,
)

from perfboard_studio.erc import ErcFinding, ErcSeverity
from perfboard_studio.model import NetNode, Point2, SheetPortKind, SheetWire
from perfboard_studio.schematic import (
    FREE_END_MM,
    GRID_MM,
    LEAD_MM,
    NET_LABEL_CLEARANCE_MM,
    NET_LABEL_MM,
    PIN_LABEL_MM,
    PIN_PITCH_MM,
    RAIL_BAR_REACH,
    RAIL_GLYPH_MM,
    REF_LABEL_MM,
    VALUE_LABEL_MM,
    Annotation,
    FreeWire,
    Label,
    NoConnect,
    PlacedPort,
    Rail,
    SchematicDrawing,
    Symbol,
    Wire,
    moved_corner,
    moved_end,
    moved_run,
    no_connect_arms,
    placed_part_labels,
    port_glyph,
    port_stub,
    rail_glyph_bars,
    route_sheet_wire,
    snap_to_grid,
)
from perfboard_studio.schematic_export import NIGHT, SheetInk

from . import motion, theme
from .canvasinput import wheel_intent
from .i18n import t
from .scenetext import draw_flag_label, draw_outlined_label, label_font, label_plate_rect

# The drag formats live with the board, which is what receives one of them and which
# already owns the vocabulary a drop lands in (screen_to_hole). Two constants, three views.
from .view2d import (
    FOOTPRINT_MIME,
    PART_MIME,
    CameraFlight,
    SpotlightPulse,
    overlay_room,
    picture_beside_the_pointer,
)

#: Which tool has the left button on the sheet.
#:
#: SELECT IS A TOOL AND NOT THE ABSENCE OF ONE, which is what makes Escape mean the same
#: thing everywhere: whatever you are in the middle of, one press puts you back to picking
#: things up. An editor whose "no tool" state is unreachable is an editor you get stuck in.
type SheetTool = Literal[
    "select", "wire", "label", "port", "text", "line", "rectangle", "circle"
]

# ---------------------------------------------------------------------------
# Colours
# ---------------------------------------------------------------------------
#
# A third colour table, and the reason there are three is set out in docs/ARCHITECTURE.md
# ("The board's look is saved with it"): `theme` colours the application, `view2d`'s block
# colours the physical object, and this colours a DRAWING -- which is neither. A schematic
# is ink on paper, so it is drawn as ink on paper: one line weight for everything, colour
# used only to separate the three net classes and to say what is selected.

#: The dark theme draws with the engine's own ``NIGHT`` ink so the screen and the Night
#: export palette share one table; the light theme draws with ``theme.ACTIVE``'s paper ink.
ACTIVE_INK: SheetInk = (
    NIGHT
    if theme.ACTIVE.name == "dark"
    else SheetInk(
        background=theme.ACTIVE.sheet_paper,
        ink=theme.ACTIVE.sheet_ink,
        dim=theme.ACTIVE.sheet_ink_dim,
        undefined=theme.ACTIVE.warning,
        signal=theme.NET_COLOURS["signal"],
        power=theme.NET_COLOURS["power"],
        ground=theme.NET_COLOURS["ground"],
    )
)
SHEET = ACTIVE_INK.background
INK = ACTIVE_INK.ink
INK_DIM = ACTIVE_INK.dim
#: The grid, and the every-fifth line that lets you count squares without counting them.
#:
#: A schematic without one is a drawing floating in the dark: nothing says how big the
#: sheet is, nothing says whether two symbols are aligned, and the pan has no landmarks --
#: which is what "there is nowhere to look" feels like on an empty document. It is drawn at
#: the layout's OWN pitch (``schematic.GRID_MM``, 2.54 mm, the same pitch as the board),
#: so the squares mean something rather than being wallpaper.
GRID_MAJOR = theme.ACTIVE.sheet_grid_major
#: Inside a symbol's body, and behind a net's name: a tint of the paper, so a symbol is a
#: thing on the sheet rather than an outline over the grid.
BODY_FILL = theme.ACTIVE.sheet_body
#: The net classes in the ratsnest's colours, so a net is one colour on the board and on
#: the sheet. They were two: amber power here and orange there, and two blues.
SIGNAL = ACTIVE_INK.signal
POWER = ACTIVE_INK.power
GROUND = ACTIVE_INK.ground
HIGHLIGHT = theme.ACTIVE.accent
UNDEFINED = ACTIVE_INK.undefined

#: A NET THAT IS LIT KEEPS ITS OWN COLOUR, heavier, on a glow of the accent. It used to be
#: redrawn IN the accent, a blue a shade off the signal colour: selecting the regulator lit
#: +5V and GND, so the supply turned blue and the ground with it, and the sheet read as
#: wired in two blues for no reason anybody could see (Sinan's dev3 try, "the colours got
#: strange"). Under the line, not instead of it, a lit rail is still a rail and a lit
#: signal still a signal. ``test_a_lit_net_keeps_its_class_colour``.
HALO_MM = 2.2
HALO_ALPHA = 90

#: Line weights in millimetres of sheet. A schematic has one weight for wires and a
#: slightly heavier one for symbol bodies, which is what makes a body read as a thing and a
#: wire as a connection between things.
#: Chosen on 2026-10-28 from rendered sheets, heavier than the 0.30 / 0.40 they were: at
#: the zoom a sheet opens at, a 0.3 mm wire in a light colour was a hairline.
WIRE_MM = 0.44
BODY_MM = 0.56
HIGHLIGHT_MM = 0.85

#: Junction dot radius, in millimetres of sheet, so it is part of the drawing rather than
#: of the zoom. The rail glyph gets no constant here at all: its bars sit in room the LAYOUT
#: cleared, so ``schematic.rail_glyph_bars`` owns them and both renderers ask it rather than
#: each holding a half-width that could drift wider than the clearance.
DOT_MM = 0.82

#: The smallest each kind of text is drawn, in pixels, however far the sheet is zoomed out.
#: Above it text is its sheet size -- the size the layout cleared room for.
#: Chosen from sheets rendered side by side at the zoom they open at, 3 to 5 px/mm in a
#: typical panel. The floors were 8/7/7/6, a step under the sheet sizes at 5 px/mm, so a
#: fitted sheet drew its text at its own size -- and its pin names 6 px tall, which nobody
#: could read without zooming in first, the first thing anybody opening a sheet then did.
#: At these the text is read where the sheet opens, a little larger than the room the
#: layout cleared for it; ``BOUNDS_PAD_MM`` is what keeps that from leaving debris.
REF_PX = 13
VALUE_PX = 11
NET_PX = 11
PIN_PX = 10

#: Text on the sheet is outlined in the paper's colour, so it reads where it crosses a wire.
TEXT_HALO = theme.ACTIVE.sheet_paper

#: The largest, so a sheet zoomed right in to one pin does not ask the font engine for
#: glyphs a hundred pixels tall.
MAX_LABEL_PX = 72


def label_px(size_mm: float, floor_px: int, px_per_mm: float) -> int:
    """How tall to draw text that is ``size_mm`` of sheet, at this zoom, in pixels."""
    return max(floor_px, min(MAX_LABEL_PX, round(size_mm * px_per_mm)))

#: Scene-space padding on the item's bounding rect. The labels do not shrink with the
#: sheet, so the room they need GROWS as the view zooms out (``scenetext`` explains why).
#: An over-large rect only widens a repaint region; too small leaves label debris behind.
BOUNDS_PAD_MM = 40.0

#: Selection, which is a different thing from the cross-probing HIGHLIGHT and has to look
#: like one. Highlight says "this is the net you asked about on the board"; selection says
#: "this is what the next key press acts on", so it gets a box round it rather than a
#: heavier line -- two symbols, one lit and one selected, must not read the same.
SELECTED = theme.ACTIVE.sheet_selected
SELECTION_BOX_MM = 0.25
#: How far outside a symbol's own box the selection rectangle is drawn.
SELECTION_PAD_MM = 0.8

#: A note: ink on the drawing that is not the circuit, so it is drawn in the dim ink and
#: never in a net colour.
NOTE = theme.ACTIVE.sheet_note
NOTE_MM = 0.30

#: The line that follows the pointer while a wire is being drawn, and the box that follows
#: it while a shape is.
GHOST_MM = 0.35

#: What ERC says about a pin, drawn ON the pin: a ring in the application's error and warning
#: colours, because a finding is the application talking about the drawing rather than part
#: of the drawing. Chosen on 2026-10-19 from three rendered candidates (filled rings for
#: both, this, and a "!" badge beside the pin). The warning ring is DASHED AND UNFILLED
#: because the warning amber was ``POWER`` then: a filled amber ring on a +5V wire read as
#: one more dot on the rail. Power is the ratsnest's orange now, and the shapes still differ,
#: so severity reads without the colour.
MARK_ERROR = theme.ACTIVE.danger
MARK_WARNING = theme.ACTIVE.warning


def sync_theme(tokens: theme.Tokens | None = None) -> None:
    """Update the sheet ink, paper, grid and mark colours after a live theme switch."""
    global ACTIVE_INK, SHEET, INK, INK_DIM, GRID_MAJOR, BODY_FILL
    global SIGNAL, POWER, GROUND, HIGHLIGHT, UNDEFINED, TEXT_HALO
    global SELECTED, NOTE, MARK_ERROR, MARK_WARNING
    active = theme.ACTIVE if tokens is None else tokens
    ACTIVE_INK = (
        NIGHT
        if active.name == "dark"
        else SheetInk(
            background=active.sheet_paper,
            ink=active.sheet_ink,
            dim=active.sheet_ink_dim,
            undefined=active.warning,
            signal=theme.NET_COLOURS["signal"],
            power=theme.NET_COLOURS["power"],
            ground=theme.NET_COLOURS["ground"],
        )
    )
    SHEET = ACTIVE_INK.background
    INK = ACTIVE_INK.ink
    INK_DIM = ACTIVE_INK.dim
    GRID_MAJOR = active.sheet_grid_major
    BODY_FILL = active.sheet_body
    SIGNAL = ACTIVE_INK.signal
    POWER = ACTIVE_INK.power
    GROUND = ACTIVE_INK.ground
    HIGHLIGHT = active.accent
    UNDEFINED = ACTIVE_INK.undefined
    TEXT_HALO = active.sheet_paper
    SELECTED = active.sheet_selected
    NOTE = active.sheet_note
    MARK_ERROR = active.danger
    MARK_WARNING = active.warning


theme.on_change(sync_theme)
MARK_RADIUS_MM = 1.35
MARK_MM = 0.45
#: How much of the error colour fills its ring: enough to find from across the sheet, little
#: enough to read the pin number under it.
MARK_FILL_ALPHA = 55
#: Where a finding about a whole part (it is connected to nothing) is ringed: just past the
#: top-right corner of its symbol, where no lead and no label is.
PART_MARK_OFFSET_MM = 0.6

#: How close a click has to land to a wire to count as hitting it, in millimetres.
PICK_MM = 1.6

#: WHAT DELETE DOES TO A SELECTED WIRE, in one place so it is one line to change.
#: "disconnect" is KiCad's: the wire goes and a pin only it joined leaves the net
#: (``sheet.wire.cut``); "rub-out" takes the line off and leaves the pins connected, the net
#: saying so by name (``sheet.wire.delete``, still the right-click "Remove Line Only").
#: The window reads it in ``MainWindow._on_sheet_wires_delete``.
WIRE_DELETE: Literal["disconnect", "rub-out"] = "disconnect"

#: The same for a pin, and deliberately larger. A wire is a long target and a pin is a
#: point; the pins of a DIP are one 2.54 mm pitch apart, so this stays under half of that
#: or two neighbouring pins would compete for the same click.
PIN_PICK_MM = 1.2

#: ...and never smaller on screen than this, nor larger on the sheet than that. At the zoom
#: a sheet is fitted at, 1.2 mm is five pixels -- a target a hand misses more often than
#: it hits. The larger radius is safe because the NEAREST pin within it wins (``pin_at``):
#: two neighbouring DIP pins never both claim a click, however far each one reaches.
PIN_PICK_PX = 8
PIN_PICK_MAX_MM = 2.0

#: How far the pointer has to travel between press and release for the wire tool to read
#: the gesture as a drag from one pin to another rather than as a click.
DRAG_WIRE_PX = 6


def _point(point: Point2) -> QPointF:
    return QPointF(point.x, point.y)


def _halo(painter: QPainter, path: Sequence[Point2]) -> None:
    """The accent's glow under a lit run (``HALO_MM``)."""
    glow = QColor(HIGHLIGHT)
    glow.setAlpha(HALO_ALPHA)
    pen = QPen(glow)
    pen.setWidthF(HALO_MM)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPolyline(QPolygonF([_point(point) for point in path]))


def _class_colour(net_class: str) -> str:
    if net_class == "power":
        return POWER
    if net_class == "ground":
        return GROUND
    return SIGNAL


#: One mark: the worse severity of everything said about the spot, and every message said.
type Mark = tuple[ErcSeverity, tuple[str, ...]]


def finding_marks(
    findings: Iterable[ErcFinding],
) -> tuple[dict[tuple[str, str], Mark], dict[str, Mark]]:
    """Where ERC's findings go on the sheet: ``(by pin, by part)``.

    A finding that names pins marks each of them -- both leads of an electrolytic drawn
    backwards. One that names only a part (connected to nothing) marks the part. A pin
    with an error and a warning is an error, and its tooltip says both.
    """
    pins: dict[tuple[str, str], Mark] = {}
    parts: dict[str, Mark] = {}
    for finding in findings:
        if finding.pins:
            for node in finding.pins:
                key = (node.component_ref, node.pin)
                pins[key] = _with(pins.get(key), finding)
        else:
            for ref in finding.refs:
                parts[ref] = _with(parts.get(ref), finding)
    return pins, parts


def _with(mark: Mark | None, finding: ErcFinding) -> Mark:
    """A mark with one more finding said about the same spot: the worse severity wins."""
    if mark is None:
        return (finding.severity, (finding.message,))
    severity, messages = mark
    if finding.severity == "error":
        severity = "error"
    if finding.message not in messages:
        messages = (*messages, finding.message)
    return (severity, messages)


def pin_anchor(drawing: SchematicDrawing, ref: str, number: str) -> QPointF | None:
    """Where a named pin sits on the sheet, in scene millimetres."""
    for symbol in drawing.symbols:
        if symbol.ref != ref:
            continue
        for pin in symbol.pins:
            if pin.number == number:
                return QPointF(symbol.at.x + pin.at.x, symbol.at.y + pin.at.y)
    return None


# ---------------------------------------------------------------------------
# The sheet
# ---------------------------------------------------------------------------


class SheetItem(QGraphicsItem):
    """Everything on the sheet, painted in one pass.

    Order matters and is the order a draughtsman would use: wires first so a symbol sits on
    top of the line reaching it, then rails, then junction dots, then bodies, then text.
    """

    def __init__(self, drawing: SchematicDrawing) -> None:
        super().__init__()
        self.drawing = drawing
        self.highlight_refs: frozenset[str] = frozenset()
        self.highlight_nets: frozenset[str] = frozenset()
        #: What the next key press acts on. Separate from the highlight above, which is
        #: what the board or the Nets dock is pointing at.
        self.selected_refs: frozenset[str] = frozenset()
        self.selected_notes: frozenset[str] = frozenset()
        #: The ports (``drawing.ports``) the next key press acts on, by id.
        self.selected_ports: frozenset[str] = frozenset()
        #: The port the port tool would put down if the button went down now: its kind,
        #: name and point, and the wire from the pin it would hang off (empty on bare sheet).
        self.port_ghost: tuple[SheetPortKind, str, Point2, tuple[Point2, ...]] | None = None
        #: A port being dragged, and how far from where the document has it.
        self.port_drag: tuple[str, QPointF] | None = None
        #: A part ref/value label being dragged, and how far from where it sits.
        self.label_drag: tuple[Label, QPointF] | None = None
        #: The zoom the labels were last placed at, and their places there (``places``).
        self._places: tuple[
            tuple[float, float, float, float], dict[int, tuple[QPointF, Qt.AlignmentFlag]]
        ] | None = None
        #: The pin labels inside a body (``_in_bodies``).
        self._inside: frozenset[int] | None = None
        #: The same for the names only a lit net shows, with the nets lit (``quiet_places``).
        self._quiet: tuple[
            tuple[tuple[float, float, float, float], frozenset[str]],
            list[tuple[QPointF, Qt.AlignmentFlag, str]],
        ] | None = None
        #: The pin waiting for its partner while a wire is being drawn.
        self.pending_pin: tuple[str, str] | None = None
        #: The pin the wire tool would take if the button went down now -- ringed, so the
        #: click lands where it is aimed rather than one pin along.
        self.hover_pin: tuple[str, str] | None = None
        #: Where the symbols being dragged are, relative to where the document says they
        #: are. Painted rather than committed, so a drag that is let go outside the sheet
        #: -- or undone -- leaves nothing behind.
        self.drag_offset: QPointF | None = None
        #: The wire or the shape following the pointer, as scene points.
        self.ghost_path: tuple[QPointF, ...] = ()
        self.ghost_shape: tuple[str, QPointF, QPointF] | None = None
        #: What ERC says about each pin and each whole part (``finding_marks``).
        self.pin_marks: dict[tuple[str, str], Mark] = {}
        self.part_marks: dict[str, Mark] = {}
        #: The drawn wire the next Delete rubs out, and the one under the pointer, as paths.
        self.selected_wire_path: tuple[Point2, ...] = ()
        self.hover_wire_path: tuple[Point2, ...] = ()
        #: The wires as a drag in progress would leave them (``SchematicView.live_wires_for``),
        #: drawn in place of the drawing's own while the symbols are held.
        self.live_wires: tuple[Wire, ...] | None = None
        #: Full live drawing while symbols are dragged or G-stretched, so connected wires,
        #: free wires, port stems and junction dots all stretch together.
        self.live_drawing: SchematicDrawing | None = None
        #: Net Spotlight mode: dim non-highlighted nets and symbols.
        self.net_spotlight: bool = False

    def set_wire_selection(self, path: Sequence[Point2], hover: Sequence[Point2] = ()) -> None:
        path, hover = tuple(path), tuple(hover)
        if path == self.selected_wire_path and hover == self.hover_wire_path:
            return
        self.selected_wire_path, self.hover_wire_path = path, hover
        self.update()

    def boundingRect(self) -> QRectF:
        return QRectF(0.0, 0.0, self.drawing.width, self.drawing.height).adjusted(
            -BOUNDS_PAD_MM, -BOUNDS_PAD_MM, BOUNDS_PAD_MM, BOUNDS_PAD_MM
        )

    def set_selection(self, refs: Iterable[str], notes: Iterable[str]) -> None:
        refs_set, notes_set = frozenset(refs), frozenset(notes)
        if refs_set == self.selected_refs and notes_set == self.selected_notes:
            return
        self.selected_refs, self.selected_notes = refs_set, notes_set
        self.update()

    def set_port_selection(self, ids: Iterable[str]) -> None:
        ids_set = frozenset(ids)
        if ids_set == self.selected_ports:
            return
        self.selected_ports = ids_set
        self.update()

    def set_port_ghost(
        self, ghost: tuple[SheetPortKind, str, Point2, tuple[Point2, ...]] | None
    ) -> None:
        if ghost == self.port_ghost:
            return
        self.port_ghost = ghost
        self.update()

    def set_highlight(self, refs: Iterable[str], net_ids: Iterable[str]) -> None:
        refs_set, nets_set = frozenset(refs), frozenset(net_ids)
        if refs_set == self.highlight_refs and nets_set == self.highlight_nets:
            return
        self.highlight_refs, self.highlight_nets = refs_set, nets_set
        self.update()

    def set_net_spotlight(self, on: bool) -> None:
        if getattr(self, "net_spotlight", False) == on:
            return
        self.net_spotlight = on
        self.update()

    def set_findings(self, findings: Iterable[ErcFinding]) -> None:
        pins, parts = finding_marks(findings)
        if pins == self.pin_marks and parts == self.part_marks:
            return
        self.pin_marks, self.part_marks = pins, parts
        self.update()

    def part_mark_at(self, ref: str) -> QPointF | None:
        """Where the ring for a finding about a whole part goes."""
        for symbol in self.drawing.symbols:
            if symbol.ref == ref:
                return QPointF(
                    symbol.at.x + symbol.width + PART_MARK_OFFSET_MM,
                    symbol.at.y - PART_MARK_OFFSET_MM,
                )
        return None

    # -- painting ------------------------------------------------------------

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None = None,
    ) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        drawing = self.drawing

        live = self.live_drawing
        wires_drawn = (
            live.wires
            if live is not None
            else (drawing.wires if self.live_wires is None else self.live_wires)
        )
        rails_drawn = live.rails if live is not None else drawing.rails
        free_drawn = live.free_wires if live is not None else drawing.free_wires
        junctions_drawn = live.junctions if live is not None else drawing.junctions

        spot_active = bool(self.net_spotlight and self.highlight_nets)
        spot_refs: set[str] = set()
        if spot_active:
            lit_pts: set[tuple[int, int]] = set()
            for wire in wires_drawn:
                if wire.net_id in self.highlight_nets:
                    for pt in (wire.path[0], wire.path[-1]):
                        lit_pts.add((round(pt.x * 10), round(pt.y * 10)))
            for rail in rails_drawn:
                if rail.net_id in self.highlight_nets:
                    for pt in (rail.path[0], rail.path[-1]):
                        lit_pts.add((round(pt.x * 10), round(pt.y * 10)))
            for sym in drawing.symbols:
                for pin in sym.pins:
                    if (round(pin.at.x * 10), round(pin.at.y * 10)) in lit_pts:
                        spot_refs.add(sym.ref)
                        break

        for wire in wires_drawn:
            lit = wire.net_id in self.highlight_nets
            painter.save()
            if spot_active and not lit:
                painter.setOpacity(0.20)
            self._stroke(painter, wire.path, wire.net_class, lit)
            painter.restore()
        for fw in free_drawn:
            painter.save()
            if spot_active:
                painter.setOpacity(0.20)
            self._stroke(painter, fw.path, fw.net_class, False)
            self._free_end(painter, fw.path[-1], fw.net_class)
            if fw.free_start:
                self._free_end(painter, fw.path[0], fw.net_class)
            painter.restore()
        for rail in rails_drawn:
            lit = rail.net_id in self.highlight_nets
            painter.save()
            if spot_active and not lit:
                painter.setOpacity(0.20)
            self._stroke(painter, rail.path, rail.net_class, lit)
            self._rail_glyph(painter, rail)
            painter.restore()

        if self.hover_wire_path and self.hover_wire_path != self.selected_wire_path:
            self._stroke(painter, self.hover_wire_path, "signal", True)
        if self.selected_wire_path:
            self._stroke(painter, self.selected_wire_path, "signal", True)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(QColor(SELECTED)))
            for corner in self.selected_wire_path:
                painter.drawEllipse(_point(corner), DOT_MM, DOT_MM)
            painter.setBrush(Qt.BrushStyle.NoBrush)

        for junction in junctions_drawn:
            lit = junction.net_id in self.highlight_nets
            painter.setPen(Qt.PenStyle.NoPen)
            if lit:
                glow = QColor(HIGHLIGHT)
                glow.setAlpha(HALO_ALPHA)
                painter.setBrush(QBrush(glow))
                painter.drawEllipse(_point(junction.at), HALO_MM / 2, HALO_MM / 2)
            painter.setBrush(QBrush(QColor(SIGNAL)))
            painter.drawEllipse(_point(junction.at), DOT_MM, DOT_MM)
        painter.setBrush(Qt.BrushStyle.NoBrush)

        for mark in drawing.no_connects:
            self._no_connect(painter, mark)

        for index, note in enumerate(drawing.annotations):
            self._annotation(painter, note, f"n{index}" in self.selected_notes)

        for symbol in drawing.symbols:
            painter.save()
            if spot_active and symbol.ref not in spot_refs and symbol.ref not in self.highlight_refs:
                painter.setOpacity(0.32)
            self._symbol(painter, symbol)
            painter.restore()

        # Over the symbols and the no-connect crosses -- an unpowered VCC is a crossed-out
        # pin, and the ring has to read through the cross -- and under the text, so the pin
        # number in the ring stays readable.
        self._marks(painter)
        self._selection(painter)
        self._ghost(painter)

        if self.pending_pin is not None:
            # An open ring on the pin waiting for its partner, the same gesture the board
            # uses: half a decision has been made and it has to be visible, because the
            # other half is a click somewhere else entirely.
            anchor = pin_anchor(drawing, *self.pending_pin)
            if anchor is not None:
                pen = QPen(QColor(HIGHLIGHT))
                pen.setWidthF(HIGHLIGHT_MM * 0.7)
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawEllipse(anchor, PICK_MM, PICK_MM)

        if self.hover_pin is not None and self.hover_pin != self.pending_pin:
            anchor = pin_anchor(drawing, *self.hover_pin)
            if anchor is not None:
                pen = QPen(QColor(HIGHLIGHT))
                pen.setWidthF(HIGHLIGHT_MM * 0.4)
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawEllipse(anchor, PICK_MM * 0.8, PICK_MM * 0.8)

        self._labels(painter)

    def _stroke(
        self, painter: QPainter, path: Sequence[Point2], net_class: str, lit: bool
    ) -> None:
        if lit:
            _halo(painter, path)
        pen = QPen(QColor(_class_colour(net_class)))
        pen.setWidthF(HIGHLIGHT_MM if lit else WIRE_MM)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.drawPolyline(QPolygonF([_point(point) for point in path]))

    def _free_end(self, painter: QPainter, at: Point2, net_class: str) -> None:
        """An open square at the dangling end of a free wire."""
        pen = QPen(QColor(_class_colour(net_class)))
        pen.setWidthF(WIRE_MM)
        painter.setPen(pen)
        painter.setBrush(QBrush(QColor(SHEET)))
        painter.drawRect(
            QRectF(at.x - FREE_END_MM, at.y - FREE_END_MM, 2 * FREE_END_MM, 2 * FREE_END_MM)
        )
        painter.setBrush(Qt.BrushStyle.NoBrush)

    def _rail_glyph(self, painter: QPainter, rail: Rail) -> None:
        """Three shrinking bars for ground, a bar on a stem for power.

        Two glyphs rather than one coloured one: a schematic is read at a glance and often
        printed in black, and a reader should not have to know a colour convention to tell
        the rail that sinks from the rail that sources.

        WHERE the bars are is not this file's to decide -- ``schematic.rail_glyph_bars``
        answers that for the exported sheet too, and a glyph drawn one way on screen and
        another on paper would be two answers to the question the glyph exists to answer.
        """
        lit = rail.net_id in self.highlight_nets
        bars = rail_glyph_bars(rail)
        if lit:
            for start, end in bars:
                _halo(painter, (start, end))
        pen = QPen(QColor(_class_colour(rail.net_class)))
        pen.setWidthF(HIGHLIGHT_MM if lit else BODY_MM)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        for start, end in bars:
            painter.drawLine(_point(start), _point(end))

    def _no_connect(self, painter: QPainter, mark: NoConnect) -> None:
        """A cross on a pin no net in the document reaches.

        Drawn in the dim ink for the reason the exported sheet uses its own: an unused pin
        on a header is the ordinary case rather than a fault, and a mark that shouted would
        be shouting on nearly every connector. WHERE the strokes go is not this file's to
        decide, the same as the rail glyph -- ``schematic.no_connect_arms`` answers it for
        paper too.
        """
        pen = QPen(QColor(INK_DIM))
        pen.setWidthF(WIRE_MM)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        for start, end in no_connect_arms(mark):
            painter.drawLine(_point(start), _point(end))

    def _symbol(self, painter: QPainter, symbol: Symbol) -> None:
        lit = symbol.ref in self.highlight_refs
        colour = HIGHLIGHT if lit else (UNDEFINED if symbol.undefined else INK)
        pen = QPen(QColor(colour))
        pen.setWidthF(HIGHLIGHT_MM if lit else BODY_MM)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        if symbol.undefined:
            # A net is wired to a part nothing in the document defines, so its pins are
            # whatever the netlist happened to mention. Dashed because it is a hole in the
            # design. NOT dashed merely for being unplaced: on a schematic being drawn that
            # is every symbol on the sheet, and a sheet drawn entirely in dashes says
            # nothing.
            pen.setStyle(Qt.PenStyle.DashLine)
        painter.save()
        painter.translate(symbol.at.x, symbol.at.y)
        painter.setPen(pen)
        for shape in symbol.shapes:
            if shape.kind == "circle":
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawEllipse(_point(shape.points[0]), shape.radius, shape.radius)
                continue
            polygon = QPolygonF([_point(point) for point in shape.points])
            if shape.kind == "polygon":
                if shape.filled:
                    painter.setBrush(QBrush(QColor(colour)))
                    painter.setPen(pen)
                    painter.drawPolygon(polygon)
                elif _is_body(polygon):
                    body_rect = _body_rect(polygon)
                    if body_rect is not None:
                        corner = min(0.9, body_rect.width() * 0.14, body_rect.height() * 0.14)
                        shadow_alpha = 42 if theme.ACTIVE.name == "dark" else 20
                        painter.setPen(Qt.PenStyle.NoPen)
                        painter.setBrush(QColor(0, 0, 0, shadow_alpha))
                        painter.drawRoundedRect(body_rect.translated(0.45, 0.45), corner, corner)
                        painter.setBrush(QBrush(QColor(BODY_FILL)))
                        painter.drawRoundedRect(body_rect, corner, corner)
                        if body_rect.height() >= 4.0 and body_rect.width() > 2 * corner + 0.8:
                            sheen = QColor(255, 255, 255, 24 if theme.ACTIVE.name == "dark" else 170)
                            sheen_pen = QPen(sheen)
                            sheen_pen.setWidthF(0.22)
                            sheen_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                            painter.setPen(sheen_pen)
                            painter.drawLine(
                                QPointF(body_rect.left() + corner, body_rect.top() + 0.45),
                                QPointF(body_rect.right() - corner, body_rect.top() + 0.45),
                            )
                        painter.setPen(pen)
                        painter.setBrush(Qt.BrushStyle.NoBrush)
                        painter.drawRoundedRect(body_rect, corner, corner)
                    else:
                        painter.setPen(pen)
                        painter.setBrush(QBrush(QColor(BODY_FILL)))
                        painter.drawPolygon(polygon)
                else:
                    painter.setPen(pen)
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawPolygon(polygon)
            else:
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPolyline(polygon)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.restore()

    def _marks(self, painter: QPainter) -> None:
        """A ring on every pin and part ERC has something to say about (``MARK_*``)."""
        spots: list[tuple[QPointF, ErcSeverity]] = []
        for (ref, number), (severity, _) in self.pin_marks.items():
            anchor = pin_anchor(self.drawing, ref, number)
            if anchor is not None:
                spots.append((anchor, severity))
        for ref, (severity, _) in self.part_marks.items():
            corner = self.part_mark_at(ref)
            if corner is not None:
                spots.append((corner, severity))
        for at, severity in spots:
            colour = QColor(MARK_ERROR if severity == "error" else MARK_WARNING)
            pen = QPen(colour)
            pen.setWidthF(MARK_MM)
            if severity == "error":
                fill = QColor(colour)
                fill.setAlpha(MARK_FILL_ALPHA)
                painter.setBrush(QBrush(fill))
            else:
                pen.setStyle(Qt.PenStyle.DashLine)
                painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(pen)
            painter.drawEllipse(at, MARK_RADIUS_MM, MARK_RADIUS_MM)
        painter.setBrush(Qt.BrushStyle.NoBrush)

    def _annotation(self, painter: QPainter, note: Annotation, selected: bool) -> None:
        """A caption or a box. Never in a net colour: a note is not part of the circuit and
        must not read as one."""
        pen = QPen(QColor(SELECTED if selected else NOTE))
        pen.setWidthF(NOTE_MM)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        box = QRectF(_point(note.at), _point(note.to)).normalized()
        if note.kind == "line":
            painter.drawLine(_point(note.at), _point(note.to))
        elif note.kind == "rectangle":
            painter.drawRect(box)
        elif note.kind == "circle":
            painter.drawEllipse(box)
        else:
            # MILLIMETRES, NOT PIXELS, and this is the one piece of text on the sheet that
            # is. A reference is annotation and holds its screen size (scenetext argues it
            # at length); a note is something somebody WROTE on the drawing at a size they
            # chose, so it scales with the sheet exactly as silkscreen does on the board.
            font = painter.font()
            font.setPointSizeF(max(0.5, note.size_mm))
            painter.save()
            painter.setFont(font)
            painter.drawText(_point(note.at), note.text)
            painter.restore()

    def _selection(self, painter: QPainter) -> None:
        """A thin box round everything the next key press acts on.

        A BOX AND NOT A HEAVIER LINE, because the sheet already uses weight and colour for
        the cross-probing highlight -- "this is the net you asked about on the board". A
        selected symbol and a highlighted one have to be tellable apart, and they routinely
        are both at once.
        """
        if not self.selected_refs and not self.selected_ports:
            return
        pen = QPen(QColor(SELECTED))
        pen.setWidthF(SELECTION_BOX_MM)
        pen.setStyle(Qt.PenStyle.DashLine)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for port in self.drawing.ports:
            if port.id not in self.selected_ports:
                continue
            x0, y0, x1, y1 = port.box
            if self.port_drag is not None and self.port_drag[0] == port.id:
                shift = self.port_drag[1]
                x0, x1, y0, y1 = x0 + shift.x(), x1 + shift.x(), y0 + shift.y(), y1 + shift.y()
            painter.drawRect(
                QRectF(QPointF(x0, y0), QPointF(x1, y1)).adjusted(
                    -SELECTION_PAD_MM, -SELECTION_PAD_MM, SELECTION_PAD_MM, SELECTION_PAD_MM
                )
            )
        offset = self.drag_offset or QPointF(0.0, 0.0)
        for symbol in self.drawing.symbols:
            if symbol.ref not in self.selected_refs:
                continue
            box = QRectF(
                symbol.at.x + offset.x() - SELECTION_PAD_MM,
                symbol.at.y + offset.y() - SELECTION_PAD_MM,
                symbol.width + 2 * SELECTION_PAD_MM,
                symbol.height + 2 * SELECTION_PAD_MM,
            )
            painter.drawRect(box)

    def _ghost(self, painter: QPainter) -> None:
        """The wire or the shape following the pointer, and the symbols being dragged.

        Everything here is a PICTURE of an edit that has not happened. Nothing is committed
        until the button comes up, which is what lets Escape and a drag off the sheet both
        mean "never mind" without a command having to be undone.
        """
        if self.drag_offset is not None:
            pen = QPen(QColor(SELECTED))
            pen.setWidthF(GHOST_MM)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            for symbol in self.drawing.symbols:
                if symbol.ref not in self.selected_refs:
                    continue
                painter.save()
                painter.translate(
                    symbol.at.x + self.drag_offset.x(), symbol.at.y + self.drag_offset.y()
                )
                for shape in symbol.shapes:
                    if shape.kind == "circle":
                        painter.drawEllipse(
                            _point(shape.points[0]), shape.radius, shape.radius
                        )
                    else:
                        painter.drawPolyline(
                            QPolygonF([_point(point) for point in shape.points])
                        )
                painter.restore()

        if self.ghost_path:
            pen = QPen(QColor(HIGHLIGHT))
            pen.setWidthF(GHOST_MM)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPolyline(QPolygonF(list(self.ghost_path)))

        if self.port_ghost is not None:
            self._port_picture(painter, *self.port_ghost)

        if self.port_drag is not None:
            id_, shift = self.port_drag
            port = next((port for port in self.drawing.ports if port.id == id_), None)
            if port is not None:
                at = Point2(x=port.at.x + shift.x(), y=port.at.y + shift.y())
                self._port_picture(painter, port.kind, port.name, at, ())

        if self.label_drag is not None:
            label, shift = self.label_drag
            box = _part_label_hit_box(label).translated(shift)
            pen = QPen(QColor(SELECTED))
            pen.setWidthF(GHOST_MM)
            pen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(box)

        if self.ghost_shape is not None:
            kind, start, end = self.ghost_shape
            pen = QPen(QColor(SELECTED))
            pen.setWidthF(GHOST_MM)
            pen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            box = QRectF(start, end).normalized()
            if kind == "line":
                painter.drawLine(start, end)
            elif kind == "circle":
                painter.drawEllipse(box)
            else:
                painter.drawRect(box)

    def _port_picture(
        self,
        painter: QPainter,
        kind: SheetPortKind,
        name: str,
        at: Point2,
        stub: Sequence[Point2],
    ) -> None:
        """A port that is not there yet, in the ghost's ink: the wire it would hang on, and
        the glyph or the name. The glyph's bars come from ``schematic.rail_glyph_bars``, so
        what the pointer carries is the shape the click puts down."""
        pen = QPen(QColor(HIGHLIGHT))
        pen.setWidthF(GHOST_MM)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if len(stub) >= 2:
            painter.drawPolyline(QPolygonF([_point(point) for point in stub]))
        if kind == "label":
            scale = math.hypot(painter.transform().m11(), painter.transform().m12())
            # Starting at the point and running right, above it: where ``_port_label``
            # writes the name of a label port with no wire coming in from the right.
            draw_flag_label(
                painter,
                QPointF(at.x, at.y - NET_LABEL_CLEARANCE_MM),
                name,
                label_px(NET_LABEL_MM, NET_PX, scale),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom,
                colour=QColor(HIGHLIGHT),
                fill=QColor(BODY_FILL),
            )
            return
        pen.setWidthF(BODY_MM)
        painter.setPen(pen)
        bars = rail_glyph_bars(port_glyph(kind, name, at))
        for start, end in bars:
            painter.drawLine(_point(start), _point(end))
        # The name beside the first bar, so the pointer says WHICH supply it carries: two
        # supplies are one glyph, and orange alone says power, not +5V or +3V3.
        scale = math.hypot(painter.transform().m11(), painter.transform().m12())
        (_, right), *_ = bars
        draw_flag_label(
            painter,
            QPointF(right.x + NET_LABEL_CLEARANCE_MM, right.y),
            name,
            label_px(NET_LABEL_MM, NET_PX, scale),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            colour=QColor(HIGHLIGHT),
            fill=QColor(BODY_FILL),
        )

    def places(self, transform: QTransform) -> dict[int, tuple[QPointF, Qt.AlignmentFlag]]:
        """``label_places`` of this sheet's labels: what is drawn at ``transform`` and
        where, for the painter and for a click on a label alike.

        Worked out once for a ZOOM and slid along with the sheet: the drawing never changes
        under its item, a pan moves every place by the same amount, and working them out
        again was most of what painting a sheet cost while it was dragged about.
        """
        zoom = (transform.m11(), transform.m12(), transform.m21(), transform.m22())
        if self._places is None or self._places[0] != zoom:
            still = QTransform(*zoom, 0.0, 0.0)
            self._places = zoom, label_places(
                self.drawing.labels, still, label_sizes(still),
                wires=label_lines(self.drawing), rails=self.drawing.rails,
                bounds=QRectF(0.0, 0.0, self.drawing.width, self.drawing.height),
                bodies=body_lines(self.drawing),
            )
        slid = QPointF(transform.dx(), transform.dy())
        return {
            index: (device + slid, alignment)
            for index, (device, alignment) in self._places[1].items()
        }

    def quiet_places(self, transform: QTransform) -> list[tuple[QPointF, Qt.AlignmentFlag, str]]:
        """Where the names of the lit nets the sheet does not print go, worked out once for a
        zoom and a set of nets.

        Each gives way to what the sheet prints already and to the ones before it, as
        ``label_places`` has the printed ones do: with every part selected, BUTTON stood on
        RELAY_ON and COIL on K1's own name. One net alone is somebody asking what that wire is
        called, so its name is said wherever it stands."""
        zoom = (transform.m11(), transform.m12(), transform.m21(), transform.m22())
        key = (zoom, frozenset(self.highlight_nets))
        if self._quiet is None or self._quiet[0] != key:
            still = QTransform(*zoom, 0.0, 0.0)
            sizes = label_sizes(still)
            taken = [
                label_plate_rect(
                    device, label.text, sizes["net" if label.kind == "rail" else label.kind],
                    alignment, bold=label.kind in ("ref", "net"),
                )
                for index, (device, alignment) in self.places(still).items()
                for label in (self.drawing.labels[index],)
            ]
            lit = [label for net, label in self.drawing.quiet_names if net in self.highlight_nets]
            wires = [wire.path for wire in self.drawing.wires]
            found: list[tuple[QPointF, Qt.AlignmentFlag, str]] = []
            for label in lit:
                places = [(still.map(_point(label.at)), label_alignment(label))]
                if _over_a_run(label, wires):
                    places.extend(_off_its_run(label, still))
                for device, alignment in places:
                    rect = label_plate_rect(device, label.text, sizes["net"], alignment, bold=False)
                    if not any(rect.intersects(other) for other in taken):
                        found.append((device, alignment, label.text))
                        taken.append(rect)
                        break
                else:
                    if len(lit) == 1:
                        found.append((*places[0], label.text))
            self._quiet = key, found
        slid = QPointF(transform.dx(), transform.dy())
        return [(device + slid, alignment, text) for device, alignment, text in self._quiet[1]]

    def _in_bodies(self) -> frozenset[int]:
        """The pin labels that stand inside a symbol's body, by index into the labels."""
        if self._inside is None:
            boxes = [
                outline.boundingRect()
                for path in body_lines(self.drawing)
                if path[0] == path[-1] and _is_body(outline := QPolygonF([_point(p) for p in path]))
            ]
            self._inside = frozenset(
                index for index, label in enumerate(self.drawing.labels)
                if label.kind == "pin" and any(box.contains(_point(label.at)) for box in boxes)
            )
        return self._inside

    def _labels(self, painter: QPainter) -> None:
        # Pixels per millimetre of sheet, from the painter rather than the view: the same
        # item is painted into the panel and, through ``QGraphicsScene.render``, into a
        # picture at another scale.
        scale = math.hypot(painter.transform().m11(), painter.transform().m12())
        sizes = label_sizes(painter.transform())
        pin_px = pin_text_px(scale, sizes["pin"])
        places = self.places(painter.transform())
        crowded = edge_names(self.drawing, scale, pin_px) if pin_px else {}
        back = painter.transform().inverted()[0]
        rail_classes = {rail.net_name: rail.net_class for rail in self.drawing.rails}
        for index, label in enumerate(self.drawing.labels):
            if label.kind != "pin" and index not in places:
                continue
            if label.kind == "rail":
                device, alignment = places[index]
                net_class = rail_classes.get(label.text, "power")
                draw_outlined_label(
                    painter, back.map(device), label.text, sizes["net"], alignment,
                    bold=True, colour=QColor(_class_colour(net_class)), halo=QColor(TEXT_HALO),
                )
                continue
            halo = TEXT_HALO
            if label.kind == "ref":
                colour, size, bold = INK, sizes["ref"], True
            elif label.kind == "value":
                colour, size, bold = INK_DIM, sizes["value"], False
            elif label.kind in ("net", "rail"):
                colour, size, bold = SIGNAL, sizes["net"], False
            else:
                if not pin_px:
                    continue
                # In a body a name is read against the body: in the sheet's dim ink, outlined
                # in the paper's black, it was a smudge on it.
                inside = index in self._in_bodies()
                colour, size, bold = INK if inside else INK_DIM, pin_px, False
                halo = BODY_FILL if inside else TEXT_HALO
                if index in crowded:
                    at, size = crowded[index]
                    if at is not None:
                        draw_outlined_label(
                            painter, at, label.text, size, label_alignment(label),
                            bold=bold, colour=QColor(colour), halo=QColor(halo),
                        )
                    continue
            if label.kind == "net":
                device, alignment = places[index]
                draw_flag_label(
                    painter, back.map(device), label.text, size, alignment,
                    colour=QColor(colour), fill=QColor(BODY_FILL),
                )
                continue
            device, alignment = places.get(
                index, (painter.transform().map(_point(label.at)), label_alignment(label))
            )
            draw_outlined_label(
                painter, back.map(device), label.text, size, alignment,
                bold=bold, colour=QColor(colour), halo=QColor(halo),
            )
        # A wired net's name the sheet does not print (``schematic._worth_naming``), shown
        # while the net is lit: clicking a wire, or a part on it, says what it is called.
        # Quiet italic distinguishes a live wire name from an explicit net label.
        for device, alignment, text in self.quiet_places(painter.transform()):
            draw_flag_label(
                painter, back.map(device), text, sizes["net"], alignment,
                colour=QColor(SIGNAL), fill=QColor(BODY_FILL), italic=True, bold=False,
            )


# ---------------------------------------------------------------------------
# The view
# ---------------------------------------------------------------------------


#: Which label keeps its place when two would print on one another, most important
#: first: what a part is called, then what a wire is called, then a supply's name, then a
#: part's value. Pin text is inside its own symbol and has ``pin_text_fits`` instead.
LABEL_PRIORITY = {"ref": 0, "net": 1, "rail": 2, "value": 3}


def visible_labels(
    labels: Sequence[Label],
    transform: QTransform,
    sizes: dict[str, int],
    wires: Sequence[Sequence[Point2]] = (),
    rails: Sequence[Rail] = (),
) -> list[int]:
    """The labels that can be drawn at this zoom without printing over one another, by
    index into ``labels`` -- ``label_places`` without the places."""
    return sorted(label_places(labels, transform, sizes, wires, rails))


def label_sizes(transform: QTransform) -> dict[str, int]:
    """Each kind of label's pixel size at this zoom (``label_px``)."""
    scale = math.hypot(transform.m11(), transform.m12())
    return {
        "ref": label_px(REF_LABEL_MM, REF_PX, scale),
        "value": label_px(VALUE_LABEL_MM, VALUE_PX, scale),
        "net": label_px(NET_LABEL_MM, NET_PX, scale),
        "pin": label_px(PIN_LABEL_MM, PIN_PX, scale),
    }


def label_lines(drawing: SchematicDrawing) -> list[tuple[Point2, ...]]:
    """What a supply's name is kept off on screen: every wire, and every pin's lead.

    The leads because a supply on a chip's side is named on its pin's row, and moved over
    or under its bar when that is taken -- which on a chip is the next pin's row, where the
    name says that pin is on the supply. A lead there, wired or not, keeps it off.
    """
    lines: list[tuple[Point2, ...]] = [wire.path for wire in drawing.wires]
    inward = {"left": (1.0, 0.0), "right": (-1.0, 0.0), "top": (0.0, 1.0), "bottom": (0.0, -1.0)}
    for symbol in drawing.symbols:
        for pin in symbol.pins:
            end = Point2(x=symbol.at.x + pin.at.x, y=symbol.at.y + pin.at.y)
            dx, dy = inward[pin.side]
            lines.append((end, Point2(x=end.x + dx * LEAD_MM, y=end.y + dy * LEAD_MM)))
    return lines


#: How far a supply's name stands off its own glyph when it is moved beside it, in device
#: pixels: past the plate's own padding (``scenetext._plate``), so the plate clears the bar.
RAIL_NAME_GAP_PX = 6.0


#: How far a part's reference or value may move aside at a zoom that holds it larger than
#: the layout gave it room for, in device pixels. No further: past about its own height it
#: reads as another part's.
PART_TEXT_NUDGE_PX = 14


def _part_text_moves() -> list[QPointF]:
    """The steps a reference or a value tries, nearest first, and along the sheet's rows
    before across them at the same distance."""
    reach = range(-PART_TEXT_NUDGE_PX, PART_TEXT_NUDGE_PX + 1, 2)
    moves = [(dx, dy) for dx in reach for dy in reach if (dx, dy) != (0, 0)]
    moves.sort(key=lambda move: (abs(move[0]) + abs(move[1]), abs(move[1]), move))
    return [QPointF(dx, dy) for dx, dy in moves]


_PART_TEXT_MOVES = _part_text_moves()


def body_lines(drawing: SchematicDrawing) -> list[tuple[Point2, ...]]:
    """What the symbols themselves are drawn with, in sheet millimetres: with the wires,
    what a part's reference and value are kept off on screen. A polygon's last side is in
    it: its points do not say the first one again, and a body without that side is no body
    to ``label_places``."""
    return [
        tuple(
            Point2(x=symbol.at.x + p.x, y=symbol.at.y + p.y)
            for p in (*shape.points, *(shape.points[:1] if shape.kind == "polygon" else ()))
        )
        for symbol in drawing.symbols
        for shape in symbol.shapes
        if len(shape.points) > 1
    ]


def label_places(
    labels: Sequence[Label],
    transform: QTransform,
    sizes: dict[str, int],
    wires: Sequence[Sequence[Point2]] = (),
    rails: Sequence[Rail] = (),
    bounds: QRectF | None = None,
    bodies: Sequence[Sequence[Point2]] = (),
) -> dict[int, tuple[QPointF, Qt.AlignmentFlag]]:
    """Where each label that can be drawn at this zoom goes: its anchor in DEVICE pixels
    and ``draw_label``'s alignment, by index into ``labels``.

    The LAYOUT never overlaps two labels: each is placed clear of the others at its size on
    the sheet, and the exports draw them at that size. The panel cannot -- zoomed out, text
    is held at a size that can be read (``label_px``), two or three times the room the
    layout gave it, and "VCC" landed on "VCC", a value on a net's name, a whole connector's
    names in one smudge. So the panel draws them in ``LABEL_PRIORITY`` order and leaves out
    any that would land on one already drawn; each comes back as the view closes in and
    there is room, and nothing on paper changes. Deterministic: same sheet, same zoom, same
    labels.

    A supply's name must not print on a WIRE either (``wires``, the drawing's), nor on a
    rail's stub or bars (``rails``). The layout keeps it inside the band over its bar, which
    stops short of the next lane; held at a readable size it reached into that lane, and the
    NE555 arranged had a VCC printed across the wire running there. So where it is drawn
    over its bar would meet one, it tries its other places in ``_rail_name_places`` order
    and takes the first that is clear, and only where none is does it wait for a closer
    zoom. Two rails on one board are told apart by nothing else -- orange says power, not
    which one.

    A net's own name sits on its own wire, on a flag, and is not kept off wires -- but it is
    kept off a RAIL. A supply drawn at its pin stands on the chip's side one pin from the
    next pin's name, and that name, held at a readable size, grew up over the glyph: U1's
    GND under XTAL1's flag on the ATmega board at the window's fitted zoom. Such a name
    tries ON its run, then under it (``_off_its_run``), where nothing but its own wire may
    touch it, and where those are taken too it waits for a closer zoom like any other. So it
    does where it would hide a part (``_covers``).

    And nothing past the sheet's edge (``bounds``, the sheet in millimetres): a fitted
    sheet fills the panel edge to edge, and a name held at a readable size by a pin at the
    sheet's edge printed as "ELAY_DRIVE". The layout keeps every label inside the sheet at
    its own size, so this only ever asks of the panel's. A label that does not fit whole in
    any of its places waits for a closer zoom too.

    A part's own reference and value give way to a LINE by moving a few pixels
    (``_aside``): a wire passing over a part, clear of its name on paper, ran through "K1",
    "RV1" and "R2" at the zoom the examples open at. ``bodies`` (``body_lines``) is what
    they may not move onto. A reference gives way to another label in the same way, rather
    than leave its part without a name: the distortion pedal opened with no "R8", whose
    room "D4" had taken.
    """
    order = sorted(
        (index for index, label in enumerate(labels) if label.kind in LABEL_PRIORITY),
        key=lambda index: (LABEL_PRIORITY[labels[index].kind], index),
    )
    # Each line on screen with the rail it belongs to, None for a wire: a name over its own
    # bar is where the layout put it, and its own glyph does not count against it there.
    lines: list[tuple[Rail | None, Sequence[Point2]]] = [(None, path) for path in wires]
    for rail in rails:
        lines.append((rail, rail.path))
        lines.extend((rail, bar) for bar in rail_glyph_bars(rail))
    runs = [
        (owner, transform.mapRect(QRectF(_point(p), _point(q)).normalized()).adjusted(-1, -1, 1, 1))
        for owner, path in lines
        for p, q in itertools.pairwise(path)
    ]
    drawn = [
        transform.mapRect(QRectF(_point(p), _point(q)).normalized()).adjusted(-1, -1, 1, 1)
        for path in bodies
        for p, q in itertools.pairwise(path)
    ]
    solid = [run for _owner, run in runs] + drawn
    boxes = [
        transform.mapRect(outline.boundingRect())
        for path in bodies
        if path[0] == path[-1] and _is_body(outline := QPolygonF([_point(p) for p in path]))
    ]
    edge = transform.mapRect(bounds) if bounds is not None else None
    kept: dict[int, tuple[QPointF, Qt.AlignmentFlag]] = {}
    taken: list[QRectF] = []
    for index in order:
        label = labels[index]
        size = sizes["net"] if label.kind in ("net", "rail") else sizes[label.kind]
        bold = label.kind in ("ref", "net")
        places = [(transform.map(_point(label.at)), label_alignment(label))]
        own: Rail | None = None
        if label.kind == "rail":
            own, places = _rail_name_places(label, places[0], transform, rails)
        elif label.kind == "net" and _over_a_run(label, wires):
            places.extend(_off_its_run(label, transform))
        for place, (device, alignment) in enumerate(places):
            rect = label_plate_rect(device, label.text, size, alignment, bold=bold)
            if edge is not None and not edge.contains(rect):
                continue
            if label.kind == "rail" and any(
                rect.intersects(run) for owner, run in runs
                if place or owner is None or owner is not own
            ):
                continue
            if label.kind == "net" and any(
                rect.intersects(run) for owner, run in runs
                if owner is not None
                or (place and not run.contains(transform.map(_point(_on_its_run(label)))))
            ):
                continue
            if label.kind == "net" and any(_covers(rect, box) for box in boxes):
                continue
            if label.kind in ("ref", "value"):
                aside = _aside(
                    rect, solid, taken, edge, from_labels=True,
                    over_wires=label.kind == "ref", drawn=drawn,
                )
                device, rect = device + aside, rect.translated(aside)
                # A value on another part's body is read as that part's value: a 1k with
                # "330" across it. Better none, until the view is closer.
                anchor = transform.map(_point(label.at))
                if label.kind == "value" and any(
                    box.intersects(rect.adjusted(3, 1, -3, -1)) and not box.contains(anchor)
                    for box in boxes
                ):
                    continue
            if any(rect.intersects(other) for other in taken):
                continue
            kept[index] = (device, alignment)
            taken.append(rect)
            break
    return kept


def _covers(plate: QRectF, body: QRectF) -> bool:
    """Whether a net's flag hides a part rather than touches it: a relay's two-way terminal at
    the zoom the examples open at was a flag that said RELAY_NO, with half a pin at each end."""
    shared = plate.intersected(body)
    return shared.width() * shared.height() > 0.4 * body.width() * body.height()


def _aside(
    plate: QRectF, lines: Sequence[QRectF], taken: Sequence[QRectF], edge: QRectF | None,
    *, from_labels: bool = False, over_wires: bool = True, drawn: Sequence[QRectF] = (),
) -> QPointF:
    """How far a part's reference or value moves to stand on no line, and with
    ``from_labels`` on no label drawn already: nowhere if it stands on none, or if nothing
    within ``PART_TEXT_NUDGE_PX`` is clear -- a name over a wire is still the part's name,
    and out from under another label it may take a wire (``over_wires``), and a symbol's own
    lines (``drawn``) only where there is nothing else: SW1 between a switch and its
    neighbour's value went without a name. A value takes neither: it waits for a closer zoom.
    Measured on the text, a plate's padding inside its plate."""
    text = plate.adjusted(3, 1, -3, -1)
    reach = PART_TEXT_NUDGE_PX
    near = [line for line in lines if line.intersects(text.adjusted(-reach, -reach, reach, reach))]
    covered = from_labels and any(plate.intersects(other) for other in taken)
    if not covered and not any(text.intersects(line) for line in near):
        return QPointF()
    # Under another label a name is not drawn at all, so where every clear spot has a wire
    # through it, it takes the nearest of those.
    for keep_off in (near, drawn, ()) if covered and over_wires else (near,):
        for move in _PART_TEXT_MOVES:
            there = text.translated(move)
            if any(there.intersects(line) for line in keep_off):
                continue
            moved = plate.translated(move)
            if edge is not None and not edge.contains(moved):
                continue
            if any(moved.intersects(other) for other in taken):
                continue
            return move
    return QPointF()


def _on_its_run(label: Label) -> Point2:
    """The point on the wire a net's name sits over: ``NET_LABEL_CLEARANCE_MM`` under its
    baseline (``schematic._said_at_pin`` and the run namer both put it there)."""
    return Point2(x=label.at.x, y=label.at.y + NET_LABEL_CLEARANCE_MM)


def _over_a_run(label: Label, wires: Sequence[Sequence[Point2]]) -> bool:
    """Whether a net's name stands over a level stretch of wire (``_on_its_run``), as a
    name said at a side pin and most run names do -- not under one or past a stub's end."""
    on = _on_its_run(label)
    return any(
        abs(p.y - on.y) < 1e-6 and abs(q.y - on.y) < 1e-6
        and min(p.x, q.x) - 1e-6 <= on.x <= max(p.x, q.x) + 1e-6
        for path in wires
        for p, q in itertools.pairwise(path)
    )


def _off_its_run(label: Label, transform: QTransform) -> list[tuple[QPointF, Qt.AlignmentFlag]]:
    """A net's other places, from the same end of the text: ON its wire, the flag centred on
    the run as a label at a wire's end is on most schematics -- held at a readable size it
    then fills its own pin's row and no other -- and then hanging under the wire by the
    clearance it stood over it with."""
    on = transform.map(_point(_on_its_run(label)))
    under = Point2(x=label.at.x, y=label.at.y + 2 * NET_LABEL_CLEARANCE_MM)
    horizontal = label_alignment(label) & ~Qt.AlignmentFlag.AlignTop
    return [
        (on, horizontal | Qt.AlignmentFlag.AlignVCenter),
        (transform.map(_point(under)), horizontal | Qt.AlignmentFlag.AlignBottom),
    ]


def _rail_name_places(
    label: Label,
    over: tuple[QPointF, Qt.AlignmentFlag],
    transform: QTransform,
    rails: Sequence[Rail],
) -> tuple[Rail | None, list[tuple[QPointF, Qt.AlignmentFlag]]]:
    """A supply's name's glyph and places, the one the layout gave it first: past the end of the bar
    (where the layout put it, over it or beside it), then beside the bar to the right and to
    the left, then on
    the stub's side of the bar, right of the stub and left of it. A bar off a chip's side
    stands between two of its rows, and a name moved off it lands on a row; ``label_lines``
    gives the caller every pin's lead to keep the name off, so a name that would say a pin
    is on the supply when it is not waits for a closer zoom instead.

    The glyph is the rail whose name this is nearest the label, within a grid step and a
    half -- ``_rail_names`` puts the name just past the bar, or beside it where the rail
    turned off a pin at a symbol's side. A label no rail owns keeps its one place.
    """
    own = [
        rail for rail in rails
        if rail.net_name == label.text
        and math.dist((rail.at.x, rail.at.y), (label.at.x, label.at.y)) < 1.5 * GRID_MM
    ]
    if not own:
        return None, [over]
    rail = min(
        own, key=lambda rail: math.dist((rail.at.x, rail.at.y), (label.at.x, label.at.y))
    )
    bar = transform.map(_point(rail.at))
    half = transform.map(QPointF(rail.at.x + RAIL_GLYPH_MM * RAIL_BAR_REACH, rail.at.y)).x() - bar.x()
    gap = RAIL_NAME_GAP_PX
    # The stub is below the bar for a rail pointing up, and above it for one pointing down.
    stub_side = Qt.AlignmentFlag.AlignBottom if rail.direction == "up" else Qt.AlignmentFlag.AlignTop
    step = gap if rail.direction == "up" else -gap
    middle = Qt.AlignmentFlag.AlignVCenter
    right = (QPointF(bar.x() + half + gap, bar.y()), Qt.AlignmentFlag.AlignRight | middle)
    left = (QPointF(bar.x() - half - gap, bar.y()), Qt.AlignmentFlag.AlignLeft | middle)
    # A name the layout put beside the bar is centred on it here: on the layout's baseline,
    # held at a readable size, it grew up into the row above.
    first = {"left": [right, left], "right": [left, right]}.get(label.anchor, [over, right, left])
    return rail, [
        *first,
        (QPointF(bar.x() + gap, bar.y() + step), Qt.AlignmentFlag.AlignRight | stub_side),
        (QPointF(bar.x() - gap, bar.y() + step), Qt.AlignmentFlag.AlignLeft | stub_side),
    ]


#: The least a pin name is made where it is crowded, the gap kept along a top or bottom
#: edge, and the one between the names two facing pins put inside the body.
EDGE_NAME_PX = 8
EDGE_NAME_GAP_PX = 2.0
FACING_NAME_GAP_PX = 5.0


def edge_names(
    drawing: SchematicDrawing, px_per_mm: float, pin_px: int
) -> dict[int, tuple[QPointF | None, int]]:
    """The pin names inside a symbol that would run into one another at this zoom: by index
    into the labels, where each is drawn instead, in sheet millimetres, and how tall.
    ``None`` for one its neighbour says already.

    The leads there stand a pin pitch apart and a name is held at a readable size, so where
    a sheet opens an Arduino Nano's supplies read "VIN+5V3V3" and its two grounds "GNDGND".
    Neighbours with one name say it once between them, and the rest go down to
    ``EDGE_NAME_PX`` if that is what parts them. Two facing pins' names meet in the middle
    of the body the same way ("TRIGOUT" on a 555 in a small window), and there every name at
    the symbol's sides goes down together, so one chip has one size. The exports draw text at its own size,
    which fits, and are not asked.
    """
    at_place = {
        (round(label.at.x, 3), round(label.at.y, 3)): index
        for index, label in enumerate(drawing.labels)
        if label.kind == "pin" and label.anchor == "centre"
    }
    at_side: dict[tuple[str, float, str], list[int]] = {}
    for i, label in enumerate(drawing.labels):
        if label.kind == "pin" and label.anchor != "centre":
            at_side.setdefault((label.anchor, round(label.at.y, 3), label.text), []).append(i)
    found: dict[int, tuple[QPointF | None, int]] = {}
    inset = LEAD_MM + 0.5 * GRID_MM
    for symbol in drawing.symbols:
        sides: list[int] = []
        rows: dict[float, dict[str, int]] = {}
        for pin in symbol.pins:
            if pin.side not in ("left", "right") or not pin.name:
                continue
            y = round(symbol.at.y + pin.at.y, 3)
            end = symbol.at.x + pin.at.x
            near = min(
                at_side.get((pin.side, y, pin.name), []),
                key=lambda i, end=end: abs(drawing.labels[i].at.x - end),  # type: ignore[misc]
                default=None,
            )
            if near is not None:
                sides.append(near)
                rows.setdefault(y, {})[pin.side] = near
        facing = [(row["left"], row["right"]) for row in rows.values() if len(row) == 2]

        def apart(size: int, facing: Sequence[tuple[int, int]] = facing) -> bool:
            metrics = QFontMetricsF(label_font(size))
            return all(
                (drawing.labels[b].at.x - drawing.labels[a].at.x) * px_per_mm
                >= metrics.horizontalAdvance(drawing.labels[a].text)
                + metrics.horizontalAdvance(drawing.labels[b].text) + FACING_NAME_GAP_PX
                for a, b in facing
            )

        if facing and not apart(pin_px):
            size = next(
                (px for px in range(pin_px, EDGE_NAME_PX - 1, -1) if apart(px)),
                min(pin_px, EDGE_NAME_PX),
            )
            found.update({i: (_point(drawing.labels[i].at), size) for i in sides})

        for side, inward in (("top", inset), ("bottom", -inset)):
            row: list[tuple[float, int]] = []
            for pin in symbol.pins:
                if pin.side != side or not pin.name:
                    continue
                x, y = symbol.at.x + pin.at.x, symbol.at.y + pin.at.y + inward
                index = at_place.get((round(x, 3), round(y, 3)))
                if index is not None and drawing.labels[index].text == pin.name:
                    row.append((x, index))
            row.sort()

            def fits(names: Sequence[tuple[float, int]], size: int) -> bool:
                metrics = QFontMetricsF(label_font(size))
                half = [metrics.horizontalAdvance(drawing.labels[i].text) / 2 for _x, i in names]
                return all(
                    (b[0] - a[0]) * px_per_mm >= half[n] + half[n + 1] + EDGE_NAME_GAP_PX
                    for n, (a, b) in enumerate(itertools.pairwise(names))
                )

            if fits(row, pin_px):
                continue
            said: list[tuple[float, int]] = []
            for _name, run in itertools.groupby(row, key=lambda one: drawing.labels[one[1]].text):
                together = list(run)
                said.append(((together[0][0] + together[-1][0]) / 2, together[0][1]))
                found.update({index: (None, pin_px) for _x, index in together[1:]})
            size = next(
                (px for px in range(pin_px, EDGE_NAME_PX - 1, -1) if fits(said, px)),
                min(pin_px, EDGE_NAME_PX),
            )
            for x, index in said:
                found[index] = (QPointF(x, drawing.labels[index].at.y), size)
    return found


def pin_text_fits(px_per_mm: float, pin_px: int) -> bool:
    """Whether a pin's name and number can be drawn at this zoom without running into the
    next pin's. Zoomed out on a big chip the pins are closer together on screen than the
    text is tall, and every name and number over-printed its neighbours into a grey bar; the
    pins themselves are still drawn, and the text comes back as soon as it fits."""
    height = QFontMetricsF(label_font(pin_px, False)).height()
    return PIN_PITCH_MM * px_per_mm >= height * PIN_TEXT_ROOM


def pin_text_px(px_per_mm: float, pin_px: int) -> int:
    """How large pin text is drawn at this zoom: ``pin_px``, or smaller where only that fits,
    down to ``EDGE_NAME_PX``, or 0 where nothing does. A sheet fitted into a 1280 px window
    stands at about 60%, and a chip there was an empty box with wires into it."""
    return next(
        (px for px in range(pin_px, min(pin_px, EDGE_NAME_PX) - 1, -1) if pin_text_fits(px_per_mm, px)),
        0,
    )


#: How much more than one line of pin text a pin's pitch on screen has to be.
PIN_TEXT_ROOM = 1.1


def _is_body(polygon: QPolygonF) -> bool:
    """A closed outline with room inside it -- a symbol's body, a resistor's box -- rather
    than an arrowhead or a diode's bar, which stay outlines."""
    box = polygon.boundingRect()
    return box.width() > BODY_MIN_MM and box.height() > BODY_MIN_MM


def _body_rect(polygon: QPolygonF) -> QRectF | None:
    """Return the rectangle when ``polygon`` is an axis-aligned 4-corner body outline."""
    pts = [polygon.at(i) for i in range(polygon.count())]
    if len(pts) > 1 and (pts[0] - pts[-1]).manhattanLength() < 1e-4:
        pts = pts[:-1]
    if len(pts) != 4:
        return None
    box = polygon.boundingRect()
    if box.width() < 2.5 or box.height() < 2.5:
        return None
    eps = 1e-3
    xs = (box.left(), box.right())
    ys = (box.top(), box.bottom())
    corners = set()
    for pt in pts:
        ix = min((0, 1), key=lambda idx: abs(pt.x() - xs[idx]))
        iy = min((0, 1), key=lambda idx: abs(pt.y() - ys[idx]))
        if abs(pt.x() - xs[ix]) > eps or abs(pt.y() - ys[iy]) > eps:
            return None
        corners.add((ix, iy))
    return box if len(corners) == 4 else None


#: The smallest closed outline that is filled as a body, in sheet millimetres.
BODY_MIN_MM = 1.5


def label_alignment(label: Label) -> Qt.AlignmentFlag:
    """Where a label's text goes relative to its point, in ``draw_label``'s own terms.

    Those are not Qt's usual ones: ``draw_label`` aligns the text inside a box CENTRED on
    the point, so AlignRight puts the text to the point's right and AlignTop puts it above.
    ``Label.anchor`` says which end of the text is at the point -- "left" means the text
    starts there and runs right -- and the SVG export, and the layout that reserved room for
    each label, read it that way. The panel read the Qt words at face value and drew every
    label in the opposite quadrant: net names left of and below their point, over the wires
    the layout had kept clear and off the sheet's left edge ("XTAL1" showing as "TAL1"),
    references below their point, values above it, and pin numbers on the wrong side of
    their leads.
    """
    horizontal = {
        "left": Qt.AlignmentFlag.AlignRight,
        "centre": Qt.AlignmentFlag.AlignHCenter,
        "right": Qt.AlignmentFlag.AlignLeft,
    }[label.anchor]
    if label.kind in ("ref", "net", "rail"):  # above the point -- a net name's is its baseline
        vertical = Qt.AlignmentFlag.AlignTop
    elif label.kind == "value":  # below it
        vertical = Qt.AlignmentFlag.AlignBottom
    else:  # a pin number, centred on it
        vertical = Qt.AlignmentFlag.AlignVCenter
    return horizontal | vertical


def _turn_of(event: QKeyEvent) -> int | None:
    """+1 for R, -1 for Shift+R -- the board's own Rotate keys -- and None for anything else."""
    if event.key() != Qt.Key.Key_R:
        return None
    modifiers = event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
    if modifiers == Qt.KeyboardModifier.NoModifier:
        return 1
    if modifiers == Qt.KeyboardModifier.ShiftModifier:
        return -1
    return None


class SchematicView(QGraphicsView):
    """Pan, zoom, and report what was clicked.

    ``set_drawing`` deliberately leaves the viewpoint alone -- the same rule
    ``view3d.populate_renderer`` follows about the camera. Editing one net must not throw
    away the part of the sheet somebody was looking at; ``fit`` is the only thing that
    moves the view, and it is called on the first drawing and from the button.
    """

    #: A symbol was clicked. Carries the reference, which is what the board speaks.
    partClicked = Signal(str)
    #: A symbol was double-clicked.
    partActivated = Signal(str)
    #: A wire or rail was clicked. Carries the net id.
    netClicked = Signal(str)
    #: A pin was clicked while wiring. Carries the reference and the pin number.
    pinClicked = Signal(str, str)
    #: Nothing was clicked.
    cleared = Signal()
    #: Symbols were dragged to new places ON THE SHEET. Carries (reference, x, y) in
    #: sheet millimetres, already snapped to the grid. ONE GESTURE, TWO DESTINATIONS,
    #: decided by where the pointer is let go: dropped on the board it places the part
    #: (``view2d.BoardView.partDropped``), dropped here it moves the symbol.
    symbolsMoved = Signal(list)
    #: A wire was drawn between two pins: (ref a, pin a, ref b, pin b, path as a list of
    #: (x, y) pairs). The VIEW does not decide what that means to the circuit -- see
    #: ``commands.plan_pin_join`` and the window's handler.
    wireDrawn = Signal(str, str, str, str, list)
    #: A T was drawn: a pin wired onto a wire already on the sheet. (ref, pin, then the two
    #: pins that name the wire -- ref a, pin a, ref b, pin b -- then the path from the pin
    #: to the point on the wire, as (x, y) pairs.) What it means to the circuit is the
    #: window's business again: the pin joins the wire's net.
    wireTeed = Signal(str, str, str, str, str, str, list)
    #: A drawn wire was dragged by a corner or a run into a new shape: (ref a, pin a,
    #: ref b, pin b, the new path as (x, y) pairs). Its ends and its net stay as they were.
    wireReshaped = Signal(str, str, str, str, list)
    #: An end of the selected wire was dragged onto another pin: (ref a, pin a, ref b,
    #: pin b -- the wire -- then the end that moved and the pin it went to, ref and pin
    #: each, then the new path from the end that stayed to that pin, as (x, y) pairs).
    #: That is a change to the circuit, and the window's: ``sheet.wire.reconnect``.
    wireEndMoved = Signal(str, str, str, str, str, str, str, str, list)
    #: The wire tool's first click landed on a wire rather than a pin. Carries the wire's
    #: two ends as "R1.2 – U1.4", for the status bar.
    teeStarted = Signal(str)
    #: A pin was clicked with the label tool, or a drawn wire -- which carries the pin it
    #: starts from: join it to a net by NAME, or name the net it is on. The window asks
    #: which name, because that is a question with a dialog behind it.
    labelRequested = Signal(str, str)
    #: The port tool put a supply, a ground or a name down: (kind, name, x, y, ref, pin,
    #: the wire from the pin to the port as (x, y) pairs). On bare sheet the ref and pin are
    #: empty and so is the wire. What it does to the circuit is ``sheet.port.add``'s.
    portPlaced = Signal(str, str, float, float, str, str, list)
    #: A wire was drawn from a pin to a port already on the sheet: (port id, ref, pin, the
    #: wire from the pin to the port as (x, y) pairs). ``sheet.port.link``.
    portLinked = Signal(str, str, str, list)
    #: A port was dragged: (port id, x, y), moved by whole grid squares, so a glyph that
    #: hangs half a pin pitch off the grid stays where its stub put it. ``sheet.port.move``.
    portMoved = Signal(str, float, float)
    #: Delete was pressed with ports selected. Carries their ids.
    portDeleteRequested = Signal(list)
    #: A row was dragged out of the Parts panel and dropped on the sheet. Carries the
    #: footprint id and where it landed. It is ``part.add`` and not ``component.place``:
    #: the board is not involved, which is the whole point of drawing the circuit first.
    footprintDropped = Signal(str, float, float)
    #: A note was drawn: (kind, x0, y0, x1, y1). For text the two points are the same and
    #: the window asks what it should say.
    noteDrawn = Signal(str, float, float, float, float)
    #: Delete was pressed with something selected.
    deleteRequested = Signal()
    #: Delete was pressed with a drawn wire selected: a list of (ref a, pin a, ref b,
    #: pin b). What Delete means to a wire is ``WIRE_DELETE``, applied by the window.
    wireDeleteRequested = Signal(list)
    #: A loose wire was drawn ending on bare sheet: (start kind, ref a, pin a, ref b, pin b,
    #: path as (x, y) pairs). ``kind`` is "pin", "on", "port", or "free".
    looseWireDrawn = Signal(str, str, str, str, str, list)
    #: A loose wire was continued from its free end: (loose id, target kind, ref a, pin a,
    #: ref b, pin b, full path as (x, y) pairs). ``target kind`` is "pin", "on", "port", or "free".
    looseWireExtended = Signal(str, str, str, str, str, str, list)
    #: A loose wire was reshaped by dragging a corner, run or free end: (loose id, path).
    looseWireReshaped = Signal(str, list)
    #: Delete was pressed with loose wires selected. Carries their ids.
    looseWireDeleteRequested = Signal(list)
    #: R (+1) or Shift+R (-1) was pressed: turn the selected symbols by that many quarters.
    turnRequested = Signal(int)
    #: X/M ("x") or Y ("y") was pressed: mirror the selected symbols on the sheet.
    mirrorRequested = Signal(str)
    #: Sheet clipboard / duplicate shortcuts pressed while the sheet has focus.
    copyRequested = Signal()
    cutRequested = Signal()
    pasteRequested = Signal()
    duplicateRequested = Signal()
    #: A symbol's ref or value label was dragged by (dx, dy) mm on the sheet.
    labelOffsetMoved = Signal(str, str, float, float)
    #: The selection changed on the sheet itself.
    selectionChanged = Signal(list)
    #: The viewport position of a right-click that wants a menu. WHAT is on it is the
    #: window's business, for the reason ``view2d.BoardView.contextMenuRequested`` says: the
    #: entries are commands about the circuit, and a view that built its own would be a
    #: second list of what can be done to a part, free to disagree with the panel's buttons.
    contextMenuRequested = Signal(QPoint)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)
        # A new sheet is empty, and nothing fits an empty one: at 100% from the start.
        self.scale(self.ZOOM_BASE_SCALE, self.ZOOM_BASE_SCALE)
        self.item: SheetItem | None = None
        self._fitted = False
        #: Whether somebody has chosen the view -- zoomed or panned -- since it was last
        #: fitted. Until they have, the sheet is re-fitted whenever the panel changes size.
        self._user_framed = False
        #: Which tool has the left button. "select" is the one every other tool returns to,
        #: which is why it is a tool at all rather than the absence of one -- an editor with
        #: no way back to plain selecting is an editor you get stuck in.
        self.tool: SheetTool = "select"
        self.wiring = False
        self.pending_pin: tuple[str, str] | None = None
        #: The wire tool's first click, when it was on a wire: the T it will be.
        self.pending_tee: Tee | None = None
        #: The corners clicked since the wire tool's first click, in the order they were
        #: clicked, snapped to the grid. Empty, a pin-to-pin wire is routed round the
        #: symbols (``_pin_to_pin``); with any, the wire goes where it was clicked.
        self.corners: list[QPointF] = []
        #: Where the pointer last was, so a corner taken back with Backspace redraws the
        #: preview to where the pointer still is.
        self._pointer: QPointF | None = None
        self.selected_refs: list[str] = []
        self.selected_notes: list[int] = []
        #: The ports selected, by id (``drawing.ports``).
        self.selected_ports: list[str] = []
        #: What the port tool puts down (``arm_port``): a kind and the net it names.
        self.port_kind: SheetPortKind = "ground"
        self.port_name = "GND"
        #: The wire tool's first click, when it was on a port: the port's id.
        self.pending_port: str | None = None
        #: The wire tool's first click, when it was on bare sheet: a grid point.
        self.pending_free: QPointF | None = None
        #: The wire tool's first click, when it picked up the free end of a ``FreeWire``:
        #: (loose id, from_start, base path oriented from the kept end to the free end).
        self.pending_loose: tuple[str, bool, tuple[Point2, ...]] | None = None
        #: A port pressed in Select, by id; a drag past the start distance moves it.
        self._press_port: str | None = None
        self._port_dragging = False
        #: The drawn wire that is selected, by its two pins, and the wires of a sheet still
        #: being arranged as they WOULD be drawn once it is frozen
        #: (``schematic.wires_as_drawn``, handed over by the window): on that sheet a wire is
        #: clicked like any other, and the freeze happens when something is done to it.
        self.selected_wire: tuple[NetNode, NetNode] | None = None
        #: The loose wire selected in Select, by id.
        self.selected_loose: str | None = None
        self.unfrozen_wires: tuple[SheetWire, ...] = ()
        #: Asked while symbols are dragged, with (ref, x, y) for each: the wires as the drop
        #: would leave them, or None. Set by the window.
        self.live_wires_for: (
            Callable[[list[tuple[str, float, float]]], tuple[Wire, ...] | None] | None
        ) = None
        #: Full drawing preview while symbols are dragged or G-stretched. Set by the window.
        self.live_drawing_for: (
            Callable[[list[tuple[str, float, float]]], SchematicDrawing | None] | None
        ) = None
        #: ERC's findings, kept here for the selection's reason: the item is thrown away on
        #: every rebuild, and the findings arrive from the window, not from the drawing.
        self.findings: tuple[ErcFinding, ...] = ()
        #: Net Spotlight state, forwarded to each fresh SheetItem.
        self._net_spotlight: bool = False
        self.setBackgroundBrush(QBrush(QColor(SHEET)))
        #: Where the press that might become a drag happened, in viewport coordinates, and
        #: what was under it. Held because a drag is a press PLUS movement: acting on the
        #: press alone would make every click on a symbol start one.
        self._press_at: QPoint | None = None
        self._press_ref: str | None = None
        self._press_note: int | None = None
        self._press_scene: QPointF | None = None
        self._dragging = False
        #: A pin pressed in Select: a drag from it is a wire (``mouseMoveEvent``), a click
        #: on it is a click on its symbol.
        self._pin_press: tuple[str, str] | None = None
        #: A drawn wire pressed in Select: its two pins, the path it is drawn on, and what
        #: the press took hold of -- a corner or a run, by index (``_grab``). A drag past
        #: the start distance reshapes it (``_reshaping``); a click only selects it.
        self._press_wire: (
            tuple[tuple[NetNode, NetNode], tuple[Point2, ...], str, int] | None
        ) = None
        self._reshaping = False
        #: An end of the SELECTED wire pressed in Select: the wire's two pins, its path, and
        #: whether the end is the first point. Dragged onto another pin, the end moves there
        #: (``_moving_end``). Only the selected wire's: on any other wire's end the pin is
        #: what is pressed, and a drag from it draws a new wire, as it always did.
        self._press_end: tuple[tuple[NetNode, NetNode], tuple[Point2, ...], bool] | None = None
        self._moving_end = False
        #: A loose wire pressed in Select: (id, path, kind, index) where kind is "corner",
        #: "run", "start" (free start end), or "end" (free last end).
        self._press_loose: tuple[str, tuple[Point2, ...], str, int] | None = None
        #: KiCad-style G-stretch in flight: symbols (or a port) follow the pointer with all
        #: attached wires stretching orthogonally until a click/Enter commits or Escape cancels.
        self._grabbing = False
        self._grab_origin: QPointF | None = None
        self._grab_port: str | None = None
        #: A part ref/value label pressed in Select: (symbol ref, kind, label).
        self._press_label: tuple[str, Literal["ref", "value"], Label] | None = None
        self._label_dragging = False
        #: The last route ``_pin_to_pin`` found: the drawing itself (held, so a new one is
        #: never mistaken for it), the two pins, the route.
        self._route_memo: (
            tuple[SchematicDrawing, tuple[tuple[str, str], tuple[str, str]], tuple[Point2, ...] | None]
            | None
        ) = None
        #: Middle-button panning, which every tool leaves alone. See set_tool.
        self._panning = False
        self._pan_origin = QPointF()
        #: Smooth 2D camera flight and cosmetic target spotlight pulse.
        self._camera = CameraFlight(self)
        self._pulse = SpotlightPulse(self)
        #: Which button the pan started on: the middle one, or the left with Space held.
        self._pan_button = Qt.MouseButton.MiddleButton
        #: Space is down, so the left button pans -- the laptop's middle button.
        self._space_held = False
        #: Every wheel pans, and Ctrl+wheel zooms (View > Mouse Wheel). The window sets it.
        self.wheel_scrolls = False
        #: The rubber band, while one is being pulled over empty sheet.
        self._band_from: QPointF | None = None
        #: What a band pulled with Shift or Ctrl adds to: the selection when it started.
        self._band_keeps: list[str] = []
        #: Where a shape tool started.
        self._shape_from: QPointF | None = None
        self.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self.setFrameShape(QGraphicsView.Shape.NoFrame)  # The panel it is in has its edge.
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self._show_scroll_bars(True)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        # The sheet is a drop target for its own symbols and for a row dragged out of the
        # Parts panel, which is what lets a part be added by dragging it here.
        self.setAcceptDrops(True)

    #: How many grid squares make a major line. Five, which is what squared paper and every
    #: schematic tool uses, and it is the count the eye can take in without counting.
    GRID_MAJOR_EVERY = 5

    #: Below this many device pixels per square the grid is not drawn at all. A grid finer
    #: than the eye can separate is not a grid, it is a grey wash over the drawing -- and at
    #: a fit-to-window zoom on a big sheet that is exactly what 2.54 mm comes to.
    MIN_GRID_PX = 4.0

    def refresh_theme(self) -> None:
        """Apply the active theme's sheet paper, grid and ink colours and repaint."""
        self.setBackgroundBrush(QBrush(QColor(SHEET)))
        self.resetCachedContent()
        if self.item is not None:
            self.item.update()
        scene = self.scene()
        if scene is not None:
            scene.update()
        self.viewport().update()

    def drawBackground(self, painter: QPainter, rect: QRectF | QRect) -> None:
        """The sheet, and the grid on it.

        Painted here rather than as items for the reason the whole sheet is one item: a
        line per grid square on a 460 mm sheet is nine thousand items to hold, transform
        and hit-test, for something nothing will ever click on. ``drawBackground`` is given
        the exposed rectangle, so the cost is what is on screen and not what exists.

        The minor grid disappears before the major one does, which is what makes zooming
        out readable instead of grey.
        """
        # Qt's own signature allows either; every caller in practice hands over a QRectF,
        # and the arithmetic below wants one.
        rect = QRectF(rect)
        painter.fillRect(rect, QColor(SHEET))
        scale = self.current_scale()
        minor = GRID_MM * scale
        major = minor * self.GRID_MAJOR_EVERY
        if major < self.MIN_GRID_PX:
            return

        # Precision EDA dot/crosshair grid: calm, legible, never competes with wires.
        major_step = GRID_MM * self.GRID_MAJOR_EVERY
        if minor >= 8.0:
            dot_col = QColor(GRID_MAJOR)
            dot_col.setAlpha(110)
            dot_pen = QPen(dot_col)
            dot_pen.setCosmetic(True)
            dot_pen.setWidthF(1.5)
            dot_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(dot_pen)
            points = []
            x = math.floor(rect.left() / GRID_MM) * GRID_MM
            while x <= rect.right():
                y = math.floor(rect.top() / GRID_MM) * GRID_MM
                while y <= rect.bottom():
                    points.append(QPointF(x, y))
                    y += GRID_MM
                x += GRID_MM
            if points:
                painter.drawPoints(points)

        if major >= 20.0:
            maj_col = QColor(GRID_MAJOR)
            maj_col.setAlpha(195)
            maj_pen = QPen(maj_col)
            maj_pen.setCosmetic(True)
            maj_pen.setWidth(1)
            painter.setPen(maj_pen)
            arm = 2.2 / max(scale, 1e-6)
            lines = []
            x = math.floor(rect.left() / major_step) * major_step
            while x <= rect.right():
                y = math.floor(rect.top() / major_step) * major_step
                while y <= rect.bottom():
                    lines.append(QLineF(x - arm, y, x + arm, y))
                    lines.append(QLineF(x, y - arm, x, y + arm))
                    y += major_step
                x += major_step
            if lines:
                painter.drawLines(lines)
        else:
            maj_col = QColor(GRID_MAJOR)
            maj_col.setAlpha(185)
            maj_pen = QPen(maj_col)
            maj_pen.setCosmetic(True)
            maj_pen.setWidthF(2.0)
            maj_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(maj_pen)
            maj_pts = []
            x = math.floor(rect.left() / major_step) * major_step
            while x <= rect.right():
                y = math.floor(rect.top() / major_step) * major_step
                while y <= rect.bottom():
                    maj_pts.append(QPointF(x, y))
                    y += major_step
                x += major_step
            if maj_pts:
                painter.drawPoints(maj_pts)

    def set_drawing(self, drawing: SchematicDrawing) -> None:
        refs = self.item.highlight_refs if self.item else frozenset()
        nets = self.item.highlight_nets if self.item else frozenset()
        self._scene.clear()
        self.item = SheetItem(drawing)
        self.item.set_highlight(refs, nets)
        self.item.set_net_spotlight(self._net_spotlight)
        # The SELECTION survives a rebuild, which the old panel never had to think about:
        # a drawing is rebuilt after every command, and a selection that vanished each time
        # would mean turning a symbol twice took two clicks on it. The refs are kept on the
        # VIEW rather than on the item for exactly that reason -- the item is thrown away.
        self.item.set_selection(
            [ref for ref in self.selected_refs if any(s.ref == ref for s in drawing.symbols)],
            {f"n{index}" for index in self.selected_notes},
        )
        self.selected_ports = [
            id_ for id_ in self.selected_ports if any(p.id == id_ for p in drawing.ports)
        ]
        self.item.set_port_selection(self.selected_ports)
        if self.pending_port is not None and not any(
            p.id == self.pending_port for p in drawing.ports
        ):
            self.pending_port = None
        self.item.pending_pin = self.pending_pin
        self.item.set_findings(self.findings)
        self._show_wire_selection()
        self._scene.addItem(self.item)
        self._scene.setSceneRect(self.item.boundingRect())
        # A fitted sheet STAYS fitted when it changes size, as it does when the panel does:
        # a paste or a part parked past the edge widens it, and with no scroll bars on a
        # fitted sheet (see fit) the new part would be somewhere nothing can scroll to.
        if drawing.symbols and not self._user_framed:
            self.fit()

    def set_highlight(self, refs: Iterable[str], net_ids: Iterable[str]) -> None:
        if self.item is not None:
            self.item.set_highlight(refs, net_ids)

    def set_findings(self, findings: Iterable[ErcFinding]) -> None:
        """What ERC says about the circuit, ringed on the pins it is about.

        On screen only. The exported sheet is the circuit, and a finding is the application
        talking about it -- the same line the selection box and the highlight do not cross.
        """
        self.findings = tuple(findings)
        if self.item is not None:
            self.item.set_findings(self.findings)

    def findings_at(self, scene_pos: QPointF) -> tuple[str, ...]:
        """What ERC said about the pin or the part ring under a point, for the tooltip."""
        if self.item is None:
            return ()
        pin = self.pin_at(scene_pos)
        if pin is not None and pin in self.item.pin_marks:
            return self.item.pin_marks[pin][1]
        for ref, (_, messages) in self.item.part_marks.items():
            corner = self.item.part_mark_at(ref)
            if corner is not None and math.hypot(
                scene_pos.x() - corner.x(), scene_pos.y() - corner.y()
            ) <= max(MARK_RADIUS_MM, self.pin_pick_radius()):
                return messages
        symbol = self.symbol_at(scene_pos)
        if symbol is not None and symbol.ref in self.item.part_marks:
            return self.item.part_marks[symbol.ref][1]
        return ()

    def set_tool(self, tool: SheetTool) -> None:
        """Which tool has the left button.

        PANNING IS THE MIDDLE BUTTON IN EVERY MODE, and that is what makes tools possible
        here at all. It used to be a left drag on empty sheet, so arming the wire tool had
        to turn panning off -- otherwise every near miss on a pin scrolled the sheet out
        from under it -- and with more than two tools that trade stops working: a rubber
        band, a rectangle and a wire all want the left button on empty sheet, and none of
        them can have it while panning does.
        """
        self.tool = tool
        self.wiring = tool == "wire"
        self.set_pending_pin(None)
        self.pending_tee = None
        self.pending_port = None
        self.pending_free = None
        self.pending_loose = None
        self.corners = []
        self._clear_ghosts()
        if self.item is not None:
            self.item.set_port_ghost(None)
        if self.item is not None and self.item.hover_pin is not None:
            # A ring under the pointer means "the wire tool would take this"; with another
            # tool armed it would be a promise nothing keeps.
            self.item.hover_pin = None
            self.item.update()
        self._tool_cursor()

    def set_wiring(self, on: bool) -> None:
        """The wire tool, by the name the window's Wire button has always used."""
        self.set_tool("wire" if on else "select")

    def arm_port(self, kind: SheetPortKind, name: str) -> None:
        """The port tool, carrying a supply, a ground or a net's name to put down.

        WHICH ONE IS THE WINDOW'S QUESTION: it knows the document's supplies and asks for a
        name with a dialog. The tool stays armed after a click, as the wire tool does, so a
        ground goes on every pin that wants one without going back to the palette.
        """
        self.port_kind, self.port_name = kind, name
        self.set_tool("port")

    def set_selection(self, refs: Sequence[str], notes: Sequence[int] = ()) -> None:
        self.selected_refs = list(refs)
        self.selected_notes = list(notes)
        self.selected_wire = None
        self.selected_loose = None
        self.selected_ports = []
        if self.item is not None:
            self.item.set_selection(refs, {f"n{index}" for index in notes})
            self.item.set_port_selection(())
            self._show_wire_selection()

    def select_ports(self, ids: Sequence[str]) -> None:
        """Ports, and nothing else: a port is not a part, so the Properties panel and the
        board have nothing to show for it, and the window is told the parts went."""
        self.set_selection([], [])
        self.selected_ports = list(ids)
        if self.item is not None:
            self.item.set_port_selection(self.selected_ports)

    def port_at(self, scene_pos: QPointF) -> PlacedPort | None:
        """The port whose glyph or name is under a point, padded to ``PICK_MM``; the
        nearest when two boxes take it."""
        if self.item is None:
            return None
        best: tuple[float, PlacedPort] | None = None
        for port in self.item.drawing.ports:
            x0, y0, x1, y1 = port.box
            box = QRectF(QPointF(x0, y0), QPointF(x1, y1)).adjusted(
                -PICK_MM, -PICK_MM, PICK_MM, PICK_MM
            )
            if not box.contains(scene_pos):
                continue
            distance = math.hypot(scene_pos.x() - port.at.x, scene_pos.y() - port.at.y)
            if best is None or distance < best[0]:
                best = (distance, port)
        return best[1] if best is not None else None

    def _port_ghost_at(
        self, where: QPointF
    ) -> tuple[SheetPortKind, str, Point2, tuple[Point2, ...]]:
        """What a click of the port tool would put down: on the pin under the pointer, the
        port at the end of the stub the sheet draws there (``schematic.port_stub``); on
        bare sheet, at the grid point under the pointer with no wire."""
        pin = self.pin_at(where)
        if pin is not None and self.item is not None:
            stub = port_stub(self.item.drawing, self.port_kind, self.port_name, *pin)
            if stub is not None:
                return self.port_kind, self.port_name, stub[-1], stub
        point = snap_to_grid(Point2(x=where.x(), y=where.y()))
        return self.port_kind, self.port_name, point, ()

    def _port_click(self, where: QPointF) -> None:
        kind, name, at, stub = self._port_ghost_at(where)
        pin = self.pin_at(where) if stub else None
        ref, number = pin if pin is not None else ("", "")
        self.portPlaced.emit(
            kind, name, at.x, at.y, ref, number, [(point.x, point.y) for point in stub]
        )

    def _link_port(self, port_id: str, pin: tuple[str, str]) -> None:
        """A wire from ``pin`` to the port: through the corners clicked on the way, else
        square from the pin to the port's point."""
        drawn: tuple[QPointF, ...] = ()
        if self.item is not None:
            port = next((p for p in self.item.drawing.ports if p.id == port_id), None)
            start = pin_anchor(self.item.drawing, *pin)
            if port is not None and start is not None:
                end = QPointF(port.at.x, port.at.y)
                cornered = self._cornered(pin, end) if self.corners else ()
                # Corners clicked from the port were clicked in the other order.
                if cornered and self.pending_port is not None:
                    cornered = ()
                drawn = cornered or _elbow(start, end)
        self.set_pending_pin(None)
        self.pending_port = None
        self.corners = []
        self._clear_ghosts()
        if drawn:
            self.portLinked.emit(port_id, pin[0], pin[1], [(p.x(), p.y()) for p in drawn])

    def set_unfrozen_wires(self, wires: Sequence[SheetWire]) -> None:
        """The wires a sheet still being arranged would draw if it were frozen now."""
        self.unfrozen_wires = tuple(wires)
        self._show_wire_selection()

    def wire_runs(self) -> list[tuple[tuple[NetNode, NetNode], tuple[Point2, ...]]]:
        """Every wire that can be selected, by its two pins, with the path it is drawn on:
        the drawn wires, or on a sheet nobody has frozen yet the ones the freeze would keep."""
        if self.item is None:
            return []
        runs = [
            (wire.ends, tuple(wire.path))
            for wire in self.item.drawing.wires
            if wire.ends is not None
        ]
        if not runs:
            runs = [((wire.a, wire.b), tuple(wire.path)) for wire in self.unfrozen_wires]
        return runs

    def wire_at(
        self, scene_pos: QPointF
    ) -> tuple[tuple[NetNode, NetNode], tuple[Point2, ...]] | None:
        """The wire nearest the point within ``PICK_MM``, or None."""
        best: tuple[float, tuple[tuple[NetNode, NetNode], tuple[Point2, ...]]] | None = None
        for ends, path in self.wire_runs():
            for start, end in itertools.pairwise(path):
                distance = _distance_to_segment(scene_pos, _point(start), _point(end))
                if distance <= PICK_MM and (best is None or distance < best[0]):
                    best = (distance, (ends, path))
        return best[1] if best is not None else None

    def _path_of(self, ends: tuple[NetNode, NetNode] | None) -> tuple[Point2, ...]:
        if ends is None:
            return ()
        for run_ends, path in self.wire_runs():
            if run_ends == ends:
                return path
        return ()

    def _show_wire_selection(self, hover: Sequence[Point2] = ()) -> None:
        """Paint the selected wire or loose wire, and forget it if the drawing no longer has it."""
        if self.item is None:
            return
        if self.selected_loose is not None:
            fw = next(
                (w for w in self.item.drawing.free_wires if w.id == self.selected_loose), None
            )
            if fw is None:
                self.selected_loose = None
                self.item.set_wire_selection((), hover)
            else:
                self.item.set_wire_selection(fw.path, hover)
            return
        path = self._path_of(self.selected_wire)
        if not path:
            self.selected_wire = None
        self.item.set_wire_selection(path, hover)

    def free_wire_at(self, scene_pos: QPointF) -> FreeWire | None:
        """The loose wire nearest the point within ``PICK_MM``, or None."""
        if self.item is None:
            return None
        best: tuple[float, FreeWire] | None = None
        for fw in self.item.drawing.free_wires:
            for start, end in itertools.pairwise(fw.path):
                distance = _distance_to_segment(scene_pos, _point(start), _point(end))
                if distance <= PICK_MM and (best is None or distance < best[0]):
                    best = (distance, fw)
        return best[1] if best is not None else None

    def free_end_at(self, scene_pos: QPointF) -> tuple[FreeWire, bool] | None:
        """A dangling end of a ``FreeWire`` within ``pin_pick_radius()``, as ``(fw, from_start)``.

        ``from_start`` is False for ``fw.path[-1]`` (always free) and True for ``fw.path[0]``
        when ``fw.free_start`` is True.
        """
        if self.item is None:
            return None
        radius = self.pin_pick_radius()
        best: tuple[float, FreeWire, bool] | None = None
        for fw in self.item.drawing.free_wires:
            ends: list[tuple[Point2, bool]] = [(fw.path[-1], False)]
            if fw.free_start:
                ends.append((fw.path[0], True))
            for pt, from_start in ends:
                d = math.hypot(scene_pos.x() - pt.x, scene_pos.y() - pt.y)
                if d <= radius and (best is None or d < best[0]):
                    best = (d, fw, from_start)
        return (best[1], best[2]) if best is not None else None

    def _select_loose(self, fw: FreeWire) -> None:
        self.set_selection([], [])
        self.selectionChanged.emit([])
        self.selected_loose = fw.id
        self._show_wire_selection()

    def _select_wire(self, ends: tuple[NetNode, NetNode], where: QPointF) -> None:
        """Select one drawn wire: it is what Delete rubs out. The net it is on is lit as
        before, so a click on a wire still says which net that is."""
        self.set_selection([], [])
        self.selectionChanged.emit([])
        net = self.net_at(where)
        if net is not None:
            self.netClicked.emit(net[0])
        self.selected_wire = ends
        self._show_wire_selection()

    def wire_in_progress(self) -> bool:
        """Whether the wire tool has its first click -- a pin, a wire, a port, a loose end
        or bare sheet -- and is waiting for corners or the end."""
        return (
            self.pending_pin is not None
            or self.pending_tee is not None
            or self.pending_port is not None
            or self.pending_free is not None
            or self.pending_loose is not None
        )

    def _drop_wire(self) -> None:
        """Let go of the wire being drawn, corners and all; the tool stays armed. The
        window is told as a miss always told it (``pinClicked`` with no pin)."""
        self.set_pending_pin(None)
        self.pending_tee = None
        self.pending_port = None
        self.pending_free = None
        self.pending_loose = None
        self.corners = []
        self._clear_ghosts()
        self.pinClicked.emit("", "")

    def _current_wire_path(
        self, end: tuple[str, str] | Tee | PlacedPort | QPointF
    ) -> tuple[QPointF, ...]:
        """Orthogonal path from whichever wire start is active through ``corners`` to ``end``."""
        if self.item is None:
            return ()
        drawing = self.item.drawing
        prefix: list[QPointF] = []
        if self.pending_pin is not None:
            anchor = pin_anchor(drawing, *self.pending_pin)
            if anchor is None:
                return ()
            origin, leaves_across = anchor, self._lead_horizontal(self.pending_pin)
        elif self.pending_tee is not None:
            origin, leaves_across = self.pending_tee.at, not self.pending_tee.horizontal
        elif self.pending_port is not None:
            port = next((p for p in drawing.ports if p.id == self.pending_port), None)
            if port is None:
                return ()
            origin, leaves_across = QPointF(port.at.x, port.at.y), True
        elif self.pending_free is not None:
            origin, leaves_across = self.pending_free, True
        elif self.pending_loose is not None:
            _lid, _from_start, base = self.pending_loose
            origin = _point(base[-1])
            leaves_across = (
                abs(base[-1].y - base[-2].y) < 1e-6 if len(base) >= 2 else True
            )
            prefix = [_point(p) for p in base[:-1]]
        else:
            return ()

        if isinstance(end, Tee):
            tail = cornered_path(origin, leaves_across, self.corners, end.at, tee=end.horizontal)
        elif isinstance(end, PlacedPort):
            tail = cornered_path(
                origin, leaves_across, self.corners, QPointF(end.at.x, end.at.y)
            )
        elif isinstance(end, QPointF):
            tail = cornered_path(origin, leaves_across, self.corners, _snapped(end))
        else:
            target = pin_anchor(drawing, *end)
            if target is None:
                return ()
            tail = cornered_path(
                origin,
                leaves_across,
                self.corners,
                target,
                arrives_across=self._lead_horizontal(end),
            )
        return _tidied([*prefix, *tail])

    def _finish_loose_wire(self, at: QPointF | None = None) -> None:
        """End the wire in progress on bare sheet as a loose (dangling) wire."""
        if not self.wire_in_progress():
            return
        target = at
        if target is None:
            if self.corners:
                target = self.corners[-1]
            elif self._pointer is not None:
                target = _snapped(self._pointer)
        if target is None:
            self._drop_wire()
            return
        drawn = self._current_wire_path(target)
        pin = self.pending_pin
        tee = self.pending_tee
        port = self.pending_port
        free = self.pending_free
        loose = self.pending_loose
        self._drop_wire()
        if len(drawn) < 2:
            return
        pts = [(p.x(), p.y()) for p in drawn]
        if loose is not None:
            self.looseWireExtended.emit(loose[0], "free", "", "", "", "", pts)
        elif pin is not None:
            self.looseWireDrawn.emit("pin", pin[0], pin[1], "", "", pts)
        elif tee is not None:
            a, b = tee.ends
            self.looseWireDrawn.emit("on", a.component_ref, a.pin, b.component_ref, b.pin, pts)
        elif port is not None:
            self.looseWireDrawn.emit("port", port, "", "", "", pts)
        elif free is not None:
            self.looseWireDrawn.emit("free", "", "", "", "", pts)

    def _finish_pending_to_target(
        self,
        kind: Literal["pin", "on", "port"],
        target: tuple[str, str] | Tee | PlacedPort,
    ) -> None:
        """Land a wire started on bare sheet or a loose end onto a pin, drawn wire or port."""
        drawn = self._current_wire_path(target)
        loose = self.pending_loose
        free = self.pending_free
        self._drop_wire()
        if len(drawn) < 2:
            return
        if kind == "pin":
            assert isinstance(target, tuple)
            ref_a, pin_a, ref_b, pin_b = target[0], target[1], "", ""
        elif kind == "on":
            assert isinstance(target, Tee)
            a, b = target.ends
            ref_a, pin_a, ref_b, pin_b = a.component_ref, a.pin, b.component_ref, b.pin
        else:
            assert isinstance(target, PlacedPort)
            ref_a, pin_a, ref_b, pin_b = target.id, "", "", ""
        if loose is not None:
            pts = [(p.x(), p.y()) for p in drawn]
            self.looseWireExtended.emit(loose[0], kind, ref_a, pin_a, ref_b, pin_b, pts)
        elif free is not None:
            # Bare-sheet start -> anchored target: reverse so path[0] is the anchored end
            # and path[-1] stays the free bare-sheet end (model.LooseWire invariant).
            pts = [(p.x(), p.y()) for p in reversed(drawn)]
            self.looseWireDrawn.emit(kind, ref_a, pin_a, ref_b, pin_b, pts)

    def _add_corner(self, where: QPointF) -> None:
        """A click on bare sheet while a wire is being drawn: a corner, on the grid."""
        corner = _snapped(where)
        if not self.corners or self.corners[-1] != corner:
            self.corners.append(corner)
        self._refresh_wire_ghost()

    def _lead_horizontal(self, pin: tuple[str, str]) -> bool:
        """Whether a pin's lead runs across the sheet: a wire leaves and enters it that way."""
        if self.item is not None:
            for symbol in self.item.drawing.symbols:
                if symbol.ref != pin[0]:
                    continue
                for symbol_pin in symbol.pins:
                    if symbol_pin.number == pin[1]:
                        return symbol_pin.side in ("left", "right")
        return True

    def _cornered(
        self,
        start: tuple[str, str] | Tee,
        end: tuple[str, str] | Tee | QPointF,
    ) -> tuple[QPointF, ...]:
        """The wire from its first click through the corners to ``end`` -- a pin, a T, or
        the pointer -- in the order it was drawn. See ``cornered_path``."""
        if self.item is None:
            return ()
        drawing = self.item.drawing
        if isinstance(start, Tee):
            origin, leaves_across = start.at, not start.horizontal
        else:
            anchor = pin_anchor(drawing, *start)
            if anchor is None:
                return ()
            origin, leaves_across = anchor, self._lead_horizontal(start)
        if isinstance(end, Tee):
            return cornered_path(origin, leaves_across, self.corners, end.at, tee=end.horizontal)
        if isinstance(end, QPointF):
            return cornered_path(origin, leaves_across, self.corners, _snapped(end))
        target = pin_anchor(drawing, *end)
        if target is None:
            return ()
        return cornered_path(
            origin, leaves_across, self.corners, target, arrives_across=self._lead_horizontal(end)
        )

    def _refresh_wire_ghost(self) -> None:
        """Draw the wire being drawn, through its corners, as far as the pointer: to the pin,
        port or wire under it as the click there would finish it, else to the pointer."""
        if self.item is None or self._pointer is None or not self.wire_in_progress():
            return
        where = self._pointer
        aimed = self.pin_at(where)
        port = self.port_at(where) if aimed is None else None
        tee = self.tee_at(where) if aimed is None and port is None else None
        if aimed is not None and aimed != self.pending_pin:
            self.item.ghost_path = self._current_wire_path(aimed)
        elif port is not None and port.id != self.pending_port:
            self.item.ghost_path = self._current_wire_path(port)
        elif tee is not None and self.pending_tee is None:
            self.item.ghost_path = self._current_wire_path(tee)
        else:
            self.item.ghost_path = self._current_wire_path(where)
        self.item.update()

    def gesture_in_flight(self) -> bool:
        """Whether a gesture is in progress that Escape can call off: a drag of symbols, a
        KiCad-style G-stretch, a wire reshape, a rubber band, or a shape being pulled out."""
        return (
            self._dragging
            or self._grabbing
            or self._reshaping
            or self._moving_end
            or self._port_dragging
            or self._label_dragging
            or self._band_from is not None
            or self._shape_from is not None
        )

    def select_all(self) -> None:
        """Every symbol on the sheet (Edit > Select All)."""
        if self.item is None:
            return
        self.set_selection([symbol.ref for symbol in self.item.drawing.symbols])
        self.selectionChanged.emit(list(self.selected_refs))

    def _clear_ghosts(self) -> None:
        was_grabbing = self._grabbing
        self._dragging = False
        self._grabbing = False
        self._grab_origin = None
        self._grab_port = None
        self._band_from = None
        self._shape_from = None
        self._press_at = None
        self._press_ref = None
        self._press_note = None
        self._press_scene = None
        self._pin_press = None
        self._press_wire = None
        self._press_loose = None
        self._reshaping = False
        self._press_end = None
        self._moving_end = False
        self._press_port = None
        self._port_dragging = False
        self._press_label = None
        self._label_dragging = False
        if self.item is not None:
            self.item.port_drag = None
            self.item.label_drag = None
            self.item.drag_offset = None
            self.item.live_wires = None
            self.item.live_drawing = None
            self.item.ghost_path = ()
            self.item.ghost_shape = None
            self.item.update()
        if was_grabbing:
            self._tool_cursor()

    def set_pending_pin(self, pin: tuple[str, str] | None) -> None:
        self.pending_pin = pin
        if self.item is not None:
            self.item.pending_pin = pin
            self.item.update()

    def pin_pick_radius(self) -> float:
        """How close to a pin a click has to land, in sheet millimetres, at this zoom."""
        scale = self.current_scale() or 1.0
        return min(PIN_PICK_MAX_MM, max(PIN_PICK_MM, PIN_PICK_PX / scale))

    def pin_at(self, scene_pos: QPointF) -> tuple[str, str] | None:
        """The nearest pin within ``PIN_PICK_MM``, as ``(reference, pin number)``.

        Nearest rather than first, for the reason ``net_at`` is: the pins of a DIP are one
        pitch apart and picking whichever was built first would make half of them
        unreachable.
        """
        if self.item is None:
            return None
        radius = self.pin_pick_radius()
        best: tuple[float, str, str] | None = None
        for symbol in self.item.drawing.symbols:
            for pin in symbol.pins:
                dx = scene_pos.x() - (symbol.at.x + pin.at.x)
                dy = scene_pos.y() - (symbol.at.y + pin.at.y)
                distance = (dx * dx + dy * dy) ** 0.5
                if distance <= radius and (best is None or distance < best[0]):
                    best = (distance, symbol.ref, pin.number)
        return (best[1], best[2]) if best is not None else None

    def tee_at(self, scene_pos: QPointF) -> Tee | None:
        """The point on a DRAWN wire a T would land on, within ``PICK_MM`` of the pointer.

        Only a wire somebody drew (``Wire.ends``): a net label's stub and a rail are the
        sheet's own shorthand, and a branch off one would be a branch off nothing stored.
        Snapped to the grid along the run it lands on, and kept on that run.

        OR ONE THE FREEZE WILL KEEP, on a sheet still being arranged (``wire_runs``, as a
        click selects it). Reading only the drawn ones, a wire could not be ended on another
        wire's middle until something had frozen the sheet: the click added a corner there
        instead and the wire went on. The window freezes the sheet in the T's own command,
        and with nothing moving in the freeze the wire it lands on is this one.
        """
        if self.item is None:
            return None
        best: tuple[float, tuple[NetNode, NetNode], QPointF, QPointF] | None = None
        for ends, path in self.wire_runs():
            for start, end in itertools.pairwise(path):
                a, b = _point(start), _point(end)
                distance = _distance_to_segment(scene_pos, a, b)
                if distance <= PICK_MM and (best is None or distance < best[0]):
                    best = (distance, ends, a, b)
        if best is None:
            return None
        _distance, ends, a, b = best
        horizontal = abs(b.y() - a.y()) < abs(b.x() - a.x())
        snapped = _snapped(scene_pos)
        if horizontal:
            at = QPointF(min(max(snapped.x(), min(a.x(), b.x())), max(a.x(), b.x())), a.y())
        else:
            at = QPointF(a.x(), min(max(snapped.y(), min(a.y(), b.y())), max(a.y(), b.y())))
        return Tee(ends=ends, at=at, horizontal=horizontal)

    #: Widgets laid over the view's edges -- the tool rail, the zoom and Arrange bar -- that
    #: a fit leaves room for (``fit``, ``view2d.overlay_room``).
    overlays: tuple[QWidget, ...] = ()

    def fit(self, *, animate: bool = False) -> None:
        if self.item is None:
            return
        sheet = QRectF(0.0, 0.0, self.item.drawing.width, self.item.drawing.height)
        if sheet.isEmpty():
            # An empty sheet has no size to fit. At 100%, where a first part is read, and not
            # at the 22% a view nobody has scaled stands at.
            self.resetTransform()
            self.scale(self.ZOOM_BASE_SCALE, self.ZOOM_BASE_SCALE)
            self.zoomChanged.emit(self.zoom_percent())
            return
        # NO SCROLL BARS ON A FITTED SHEET. The scene is the sheet plus BOUNDS_PAD_MM, so a
        # fit of the sheet leaves the scene overflowing by the pad; an as-needed bar comes
        # in, takes its width off the viewport, and that is a resize -- which fits again,
        # finds the scene now fits, takes the bar away, and is resized back. Measured: over
        # 8000 fits in 50 ms in a 300 px panel nobody was touching, and no frame drawn. A
        # fitted sheet is all on screen, so the bars would show nothing anyway.
        self._show_scroll_bars(False)
        # CLEAR OF THE BARS LAID OVER IT, as the board's fit is (``BoardView.fit_board``):
        # fitted to the bare viewport, the sheet ran under the zoom and Arrange bar at 1366
        # px and a wire there could not be grabbed. Each bar keeps its side's room and the
        # opposite side's, so the sheet, centred, clears it.
        viewport = self.viewport().rect()
        across, down = overlay_room(self, self.overlays, viewport)
        room = viewport.adjusted(across, down, -across, -down)
        if room.width() < 80 or room.height() < 80:
            self._camera.cancel()
            self.fitInView(sheet, Qt.AspectRatioMode.KeepAspectRatio)
            self._fitted = True
            self._user_framed = False
            self.zoomChanged.emit(self.zoom_percent())
            return
        # Not clamped to the zoom limits: a fit shows the whole sheet, however small that makes
        # it, or a sheet that grew while fitted runs off the edge with nothing to scroll it by.
        scale = min((room.width() - 4) / sheet.width(), (room.height() - 4) / sheet.height())
        if animate and not motion.reduced() and self.isVisible():
            self._user_framed = True

            def _landed() -> None:
                self._show_scroll_bars(False)
                self._fitted = True
                self._user_framed = False
                self.zoomChanged.emit(self.zoom_percent())

            self._camera.fly_to(sheet.center(), scale, duration_ms=260, on_done=_landed)
            self.zoomChanged.emit((scale / self.ZOOM_BASE_SCALE) * 100.0)
            return
        self._camera.cancel()
        self.resetTransform()
        self.scale(scale, scale)
        self.centerOn(sheet.center())
        self._fitted = True
        # Fit hands the view back to the sheet: the next resize fits it again.
        self._user_framed = False
        self.zoomChanged.emit(self.zoom_percent())

    def _show_scroll_bars(self, shown: bool) -> None:
        policy = (
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
            if shown
            else Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.setHorizontalScrollBarPolicy(policy)
        self.setVerticalScrollBarPolicy(policy)

    def _hand_over_framing(self) -> None:
        """Somebody zoomed or panned: the view is theirs, and the scroll bars come back.

        Marked theirs BEFORE the bars return, because a bar coming in is itself a resize,
        and a resize of a view still marked fitted would fit it -- undoing the very zoom
        that brought the bar in."""
        self._camera.cancel()
        self._user_framed = True
        self._show_scroll_bars(True)

    def look_at(self, point: QPointF, *, pulse: bool = True) -> None:
        """Smoothly centre on a sheet point and optionally pulse a spotlight ring there."""
        self._fitted = True
        self._hand_over_framing()
        self._camera.fly_to(point, self.current_scale(), duration_ms=240)
        if pulse:
            self._pulse.trigger(point, radius_mm=3.5)

    def focus_symbol(self, ref: str) -> None:
        """Glide to symbol ``ref`` on the sheet with a target spotlight pulse."""
        if self.item is None:
            return
        symbol = next((s for s in self.item.drawing.symbols if s.ref == ref), None)
        if symbol is None:
            return
        center = QPointF(symbol.at.x + symbol.width / 2.0, symbol.at.y + symbol.height / 2.0)
        self.look_at(center, pulse=True)

    def drawForeground(self, painter: QPainter, rect: QRectF | QRect) -> None:
        super().drawForeground(painter, rect)
        self._pulse.paint(painter)

    def resizeEvent(self, event: QResizeEvent) -> None:
        """Keep a fitted sheet fitted while the panel finds its size.

        THE FIRST FIT HAPPENED WHILE THE PANEL WAS SMALL. A sheet is fitted the first time
        it has something on it, and in a window being built that is before the dock has its
        real size -- so the 555 opened at under 3 px/mm in a panel with room for 5, every
        piece of text at the pixel floor (``label_px``) and bigger than the room the layout
        had cleared for it. Until somebody zooms or pans, a new size is a new fit.
        """
        super().resizeEvent(event)
        if self._fitted and not self._user_framed:
            self.fit()

    # -- picking -------------------------------------------------------------

    def symbol_at(self, scene_pos: QPointF) -> Symbol | None:
        if self.item is None:
            return None
        for symbol in self.item.drawing.symbols:
            box = QRectF(symbol.at.x, symbol.at.y, symbol.width, symbol.height)
            if box.contains(scene_pos):
                return symbol
        return None

    def part_label_at(
        self, scene_pos: QPointF
    ) -> tuple[str, Literal["ref", "value"], Label] | None:
        """The ref or value label under ``scene_pos``, paired with its owning symbol ref.

        Where it is DRAWN: held at a readable size a label is bigger than the layout's, may
        have moved off a wire, and may not be there at all (``label_places``)."""
        if self.item is None:
            return None
        best: tuple[float, str, Literal["ref", "value"], Label] | None = None
        transform = self.viewportTransform()
        back = transform.inverted()[0]
        sizes = label_sizes(transform)
        places = self.item.places(transform)
        drawn = {id(self.item.drawing.labels[index]): place for index, place in places.items()}
        for ref, kind, label in placed_part_labels(self.item.drawing):
            if id(label) not in drawn:
                continue
            device, alignment = drawn[id(label)]
            box = back.mapRect(
                label_plate_rect(device, label.text, sizes[kind], alignment, bold=kind == "ref")
            )
            if not box.contains(scene_pos):
                continue
            center = box.center()
            dist = math.hypot(scene_pos.x() - center.x(), scene_pos.y() - center.y())
            if best is None or dist < best[0]:
                best = (dist, ref, kind, label)
        return (best[1], best[2], best[3]) if best is not None else None

    def net_at(self, scene_pos: QPointF) -> tuple[str, str] | None:
        """The nearest wire or rail within ``PICK_MM``, as ``(net_id, net_name)``.

        Nearest rather than first: two nets can run a millimetre apart in a crowded
        channel, and picking whichever happened to be built first would make one of them
        unselectable.
        """
        if self.item is None:
            return None
        best: tuple[float, str, str] | None = None
        runs: list[Wire | Rail] = [*self.item.drawing.wires, *self.item.drawing.rails]
        for run in runs:
            for start, end in zip(run.path, run.path[1:], strict=False):
                distance = _distance_to_segment(scene_pos, _point(start), _point(end))
                if distance <= PICK_MM and (best is None or distance < best[0]):
                    best = (distance, run.net_id, run.net_name)
        return (best[1], best[2]) if best is not None else None

    # -- gestures ------------------------------------------------------------

    #: The zoom range, in scene units per pixel. The sheet is drawn in millimetres like
    #: the board, so the board's own limits are the right ones here too: without any, a
    #: few trackpad flicks zoomed to a blank field or into one pin with nothing but the
    #: Fit button to recover.
    MIN_SCALE = 0.5
    MAX_SCALE = 60.0

    def current_scale(self) -> float:
        return float(self.transform().m11())

    def _clamped_scale(self, base: float, factor: float) -> float:
        """``base * factor`` within the zoom range -- whose floor is never above ``base``.

        A fit is not clamped (``fit``): a sheet wider than its panel lands below
        ``MIN_SCALE``, and a floor above it would turn a zoom OUT from there into a jump IN.
        From below the floor, out does nothing and in works."""
        floor = min(self.MIN_SCALE, base)
        return min(self.MAX_SCALE, max(floor, base * factor))

    def _clamped_factor(self, factor: float) -> float:
        current = self.current_scale()
        target = self._clamped_scale(current, factor)
        return target / current if current else 1.0

    def wheelEvent(self, event: QWheelEvent) -> None:
        """Zoom or pan, by the rule the board uses too (``canvasinput.wheel_intent``)."""
        intent = wheel_intent(event, self.wheel_scrolls)
        if intent.zoom_steps:
            factor = self._clamped_factor(1.18**intent.zoom_steps)
            if factor != 1.0:
                self.scale(factor, factor)
                self.zoomChanged.emit(self.zoom_percent())
            self._fitted = True
            self._hand_over_framing()
        elif intent.pan_x or intent.pan_y:
            self._hand_over_framing()
            self._pan_by(intent.pan_x, intent.pan_y)
        event.accept()

    def _pinch(self, factor: float) -> None:
        """A trackpad pinch the platform reports as a gesture (macOS) rather than as the
        Ctrl+wheel ``wheelEvent`` already zooms (Windows)."""
        factor = self._clamped_factor(factor)
        if factor != 1.0:
            self.scale(factor, factor)
            self.zoomChanged.emit(self.zoom_percent())
        self._fitted = True
        self._hand_over_framing()

    def _pan_by(self, dx: float, dy: float) -> None:
        """Move the content by this many pixels: right and down are positive."""
        self._camera.cancel()
        horizontal = self.horizontalScrollBar()
        vertical = self.verticalScrollBar()
        horizontal.setValue(horizontal.value() - round(dx))
        vertical.setValue(vertical.value() - round(dy))

    #: Emitted with the current zoom percentage (relative to ``ZOOM_BASE_SCALE``).
    zoomChanged = Signal(float)
    ZOOM_BASE_SCALE = 4.5

    def set_net_spotlight(self, on: bool) -> None:
        self._net_spotlight = on
        if self.item is not None:
            self.item.set_net_spotlight(on)

    def zoom_percent(self) -> float:
        return (self.current_scale() / self.ZOOM_BASE_SCALE) * 100.0

    def set_zoom_percent(self, pct: float) -> None:
        target_scale = self._clamped_scale(self.ZOOM_BASE_SCALE * (pct / 100.0), 1.0)
        current = self.current_scale()
        if current <= 0 or abs(target_scale - current) < 1e-4:
            return
        factor = target_scale / current
        self._fitted = True
        self._hand_over_framing()
        self.scale(factor, factor)
        self.zoomChanged.emit(self.zoom_percent())

    def zoom_by(self, factor: float) -> None:
        """Zoom about the centre, for a keyboard shortcut."""
        base_scale = self._camera.target_scale if self._camera.is_running else self.current_scale()
        target_center = (
            self._camera.target_center
            if self._camera.is_running
            else self.mapToScene(self.viewport().rect().center())
        )
        target_scale = self._clamped_scale(base_scale, factor)
        if abs(target_scale - self.current_scale()) < 1e-4:
            return
        self._fitted = True
        self._hand_over_framing()
        self._camera.fly_to(target_center, target_scale, duration_ms=140)
        self.zoomChanged.emit((target_scale / self.ZOOM_BASE_SCALE) * 100.0)

    #: Every tool that draws a note by dragging a box out.
    SHAPE_TOOLS: tuple[str, ...] = ("line", "rectangle", "circle")

    def note_at(self, scene_pos: QPointF) -> int | None:
        """The index into ``drawing.annotations`` of the note under a point, or None.

        Last first, so the one drawn on top is the one picked -- which is the order the
        painter put them down in and therefore the order the eye reads them.
        """
        if self.item is None:
            return None
        for index in range(len(self.item.drawing.annotations) - 1, -1, -1):
            note = self.item.drawing.annotations[index]
            box = QRectF(_point(note.at), _point(note.to)).normalized()
            if note.kind == "text":
                # A text note is a point with writing beside it, so it is given a target
                # rather than being unclickable.
                box = QRectF(
                    note.at.x - PICK_MM,
                    note.at.y - note.size_mm,
                    max(note.size_mm * len(note.text) * 0.7, 4 * PICK_MM),
                    note.size_mm * 1.6,
                )
            elif box.width() < 2 * PICK_MM or box.height() < 2 * PICK_MM:
                box = box.adjusted(-PICK_MM, -PICK_MM, PICK_MM, PICK_MM)
            if note.kind in ("line", "text") or not box.contains(scene_pos):
                if note.kind == "line":
                    start, end = _point(note.at), _point(note.to)
                    if _distance_to_segment(scene_pos, start, end) <= PICK_MM:
                        return index
                    continue
                if note.kind == "text" and box.contains(scene_pos):
                    return index
                if note.kind != "text":
                    continue
                continue
            return index
        return None

    def mousePressEvent(self, event: QMouseEvent) -> None:
        # PANNING IS THE MIDDLE BUTTON, in every tool, and the left one with Space held, for
        # a laptop that has no middle button. See set_tool.
        if event.button() == Qt.MouseButton.MiddleButton or (
            event.button() == Qt.MouseButton.LeftButton and self._space_held
        ):
            self._start_pan(event)
            event.accept()
            return
        if event.button() == Qt.MouseButton.RightButton and self._grabbing:
            self._clear_ghosts()
            event.accept()
            return
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return

        where = self.mapToScene(event.position().toPoint())
        if self._grabbing:
            self._update_grab_to(where)
            self._commit_grab()
            event.accept()
            return
        self._press_at = event.position().toPoint()
        self._press_scene = where

        if self.tool == "port":
            self._port_click(where)
            event.accept()
            return

        if self.tool == "wire":
            pin = self.pin_at(where)
            # A pin wins over the wire running into it: at a pin the two are one point, and
            # a wire drawn to a pin is the ordinary case.
            port = self.port_at(where) if pin is None else None
            free_end = (
                self.free_end_at(where)
                if pin is None and port is None and not self.wire_in_progress()
                else None
            )
            tee = self.tee_at(where) if pin is None and port is None and free_end is None else None
            if free_end is not None:
                fw, from_start = free_end
                base = tuple(reversed(fw.path)) if from_start else fw.path
                self.corners = []
                self.pending_loose = (fw.id, from_start, base)
                self._pointer = where
                self._refresh_wire_ghost()
            elif self.pending_loose is not None or self.pending_free is not None:
                if pin is not None:
                    self._finish_pending_to_target("pin", pin)
                elif port is not None:
                    self._finish_pending_to_target("port", port)
                elif tee is not None:
                    self._finish_pending_to_target("on", tee)
                elif self.symbol_at(where) is None:
                    self._add_corner(where)
            elif port is not None:
                # A PORT IS WIRED AS A PIN IS, from either end: a pin taken first is linked
                # to it now, and a port taken first waits for its pin.
                if self.pending_pin is not None:
                    self._link_port(port.id, self.pending_pin)
                else:
                    self.pending_tee = None
                    self.corners = []
                    self.pending_port = port.id
                    self.teeStarted.emit(port.name)
            elif pin is not None and self.pending_port is not None:
                self._link_port(self.pending_port, pin)
            elif tee is not None:
                self._tee_click(tee)
            elif pin is None and (
                self.pending_pin is not None
                or self.pending_tee is not None
                or self.pending_port is not None
            ):
                # BARE SHEET IS A CORNER while a wire is being drawn; it used to call the
                # wire off, so a wire could only ever go where the route put it. Inside a
                # symbol's box it is neither: a corner there would draw the wire through
                # the part, which reads as a short.
                if self.symbol_at(where) is None:
                    self._add_corner(where)
            elif pin is None and self.symbol_at(where) is None:
                # A click on bare sheet starts a free wire at that grid point.
                self.corners = []
                self.pending_free = _snapped(where)
                self._pointer = where
                self._refresh_wire_ghost()
            else:
                self._wire_click(pin)
            event.accept()
            return

        if self.tool == "label":
            pin = self.pin_at(where)
            if pin is None:
                # A WIRE IS LABELLED AS ITS PIN IS: the name goes to the net it is drawn
                # on, which is the net of either end. The first is always a pin -- the
                # other end of a T lands on a wire.
                run = self.wire_at(where)
                if run is not None:
                    first = run[0][0]
                    pin = (first.component_ref, first.pin)
            if pin is not None:
                self.labelRequested.emit(pin[0], pin[1])
            event.accept()
            return

        if self.tool == "text":
            point = snap_to_grid(Point2(x=where.x(), y=where.y()))
            self.noteDrawn.emit("text", point.x, point.y, point.x, point.y)
            event.accept()
            return

        if self.tool in self.SHAPE_TOOLS:
            self._shape_from = _snapped(where)
            event.accept()
            return

        # -- the select tool ------------------------------------------------
        # Shift or Ctrl adds to the selection or takes back out of it, as on the board
        # (``view2d.BoardView._shift_as_ctrl``): Shift used to add and never remove here,
        # and Ctrl did nothing, while on the board it was the other way round.
        additive = bool(
            event.modifiers()
            & (Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.ControlModifier)
        )
        grabbed = None if additive else self._end_at(where)
        if grabbed is not None:
            # An end of the wire that is selected: held, so a drag takes it to another pin.
            self._press_end = grabbed
            event.accept()
            return
        # A PORT BEFORE THE SYMBOL: its glyph hangs off a pin, so its box and the pin's
        # pick radius meet, and a glyph that could not be taken hold of could not be moved.
        port = self.port_at(where) if self.pin_at(where) is None else None
        if port is not None:
            if additive:
                ids = [i for i in self.selected_ports if i != port.id]
                if port.id not in self.selected_ports:
                    ids.append(port.id)
                self.select_ports(ids)
            elif port.id not in self.selected_ports:
                self.select_ports([port.id])
            self.selectionChanged.emit([])
            self._press_port = port.id
            event.accept()
            return
        symbol = self.symbol_at(where)
        if symbol is not None and additive and symbol.ref in self.selected_refs:
            # Let go of, and nothing more: a symbol just taken out of the selection is not
            # one to start dragging.
            self.set_selection([ref for ref in self.selected_refs if ref != symbol.ref])
            self.selectionChanged.emit(list(self.selected_refs))
            event.accept()
            return
        if symbol is not None:
            # A PRESS ON A PIN IS WHERE A WIRE STARTS, in Select as in Connect: dragged, it
            # draws the wire (``mouseMoveEvent``) instead of moving the part, which is what
            # a pointer on a pin means far more often. Clicked, it is still a click on the
            # symbol, which is selected either way; the body is what moves it.
            pin = None if additive else self.pin_at(where)
            if pin is None:
                self._press_ref = symbol.ref
            else:
                self._pin_press = pin
            if symbol.ref not in self.selected_refs:
                refs = [*self.selected_refs, symbol.ref] if additive else [symbol.ref]
                self.set_selection(refs)
                self.selectionChanged.emit(list(self.selected_refs))
            self.partClicked.emit(symbol.ref)
            event.accept()
            return

        note = self.note_at(where)
        if note is not None:
            self._press_note = note
            self.set_selection([], [note])
            self.selectionChanged.emit([])
            event.accept()
            return

        part_label = None if additive else self.part_label_at(where)
        if part_label is not None:
            self._press_label = part_label
            self.set_selection([part_label[0]])
            self.selectionChanged.emit([part_label[0]])
            event.accept()
            return

        run = self.wire_at(where)
        if run is not None:
            self._select_wire(run[0], where)
            # Held, so that a drag reshapes it: a corner pressed moves, else the run.
            self._press_wire = (run[0], run[1], *_grab(run[1], where))
            event.accept()
            return

        loose = self.free_wire_at(where)
        if loose is not None:
            self._select_loose(loose)
            kind, idx = _grab_loose(loose, where, self.pin_pick_radius())
            self._press_loose = (loose.id, loose.path, kind, idx)
            event.accept()
            return

        net = self.net_at(where)
        if net is not None:
            self.set_selection([], [])
            self.selectionChanged.emit([])
            self.netClicked.emit(net[0])
            event.accept()
            return

        self._band_from = where
        if additive:
            # A band pulled with Shift or Ctrl adds what it takes to what is selected.
            self._band_keeps = list(self.selected_refs)
            event.accept()
            return
        self._band_keeps = []
        self.set_selection([], [])
        self.selectionChanged.emit([])
        self.cleared.emit()
        event.accept()

    def _wire_click(self, pin: tuple[str, str] | None) -> None:
        """One click of the wire tool: take the first pin, or draw to the second.

        THE PATH IS DECIDED HERE, which is what makes the wire tool draw a wire rather than
        merely connect two pins. It used to hand both clicks to the window, which joined the
        pins through the board's own connect tool and left no line on the sheet at all --
        the connection was made and the drawing said nothing about it.

        The window is still told about the first click (``pinClicked``), because what the
        status bar says about a half-made pair is its business.
        """
        if pin is None:
            # A miss cancels the half-made pair rather than leaving it armed. The
            # alternative is a stale first pin joining itself to whatever is clicked three
            # gestures later.
            self.set_pending_pin(None)
            self.pending_tee = None
            self.pending_port = None
            self.pinClicked.emit("", "")
            return
        if self.pending_tee is not None:
            # The wire was clicked first: this pin branches off it.
            self._emit_tee(pin, self.pending_tee)
            return
        pending = self.pending_pin
        if pending is None or pending == pin:
            self.set_pending_pin(None if pending == pin else pin)
            self.pinClicked.emit(*(("", "") if pending == pin else pin))
            return
        if self.item is None:
            return
        start = pin_anchor(self.item.drawing, *pending)
        end = pin_anchor(self.item.drawing, *pin)
        cornered = self._cornered(pending, pin) if self.corners else ()
        self.set_pending_pin(None)
        self.corners = []
        self._clear_ghosts()
        if start is None or end is None:
            return
        drawn = cornered or self._pin_to_pin(pending, pin, start, end)
        path = [(point.x(), point.y()) for point in drawn]
        self.wireDrawn.emit(pending[0], pending[1], pin[0], pin[1], path)

    def _pin_to_pin(
        self, a: tuple[str, str], b: tuple[str, str], start: QPointF, end: QPointF
    ) -> tuple[QPointF, ...]:
        """The wire from pin to pin: round the symbols (``schematic.route_sheet_wire``), or
        the elbow it always was where there is no way round.

        The last answer is kept with the drawing it was found on: the preview asks on
        every move of the pointer, and the route only changes when the pin under it does.
        """
        if self.item is None:
            return _elbow(start, end)
        drawing = self.item.drawing
        memo = self._route_memo
        if memo is None or memo[0] is not drawing or memo[1] != (a, b):
            memo = (drawing, (a, b), route_sheet_wire(drawing, a, b))
            self._route_memo = memo
        routed = memo[2]
        if routed is None:
            return _elbow(start, end)
        return tuple(QPointF(point.x, point.y) for point in routed)

    def _tee_click(self, tee: Tee) -> None:
        """The wire tool clicked on a wire: finish a T from the pin taken first, or take
        the wire first and wait for the pin."""
        pending = self.pending_pin
        if pending is not None:
            self._emit_tee(pending, tee)
            return
        # Another wire clicked after the first: it is the start now, and corners clicked
        # from the old one would hang off nothing.
        self.corners = []
        self.pending_tee = tee
        self.teeStarted.emit(
            " – ".join(f"{end.component_ref}.{end.pin}" for end in tee.ends)
        )

    def _emit_tee(self, pin: tuple[str, str], tee: Tee) -> None:
        # The corners were clicked from whichever end came first, and the stored path runs
        # from the pin to the T whichever it was.
        cornered: tuple[QPointF, ...] = ()
        if self.corners:
            if self.pending_tee is tee:
                cornered = tuple(reversed(self._cornered(tee, pin)))
            else:
                cornered = self._cornered(pin, tee)
        self.set_pending_pin(None)
        self.pending_tee = None
        self.corners = []
        self._clear_ghosts()
        if self.item is None:
            return
        if NetNode(component_ref=pin[0], pin=pin[1]) in tee.ends:
            # A branch from one of the wire's own ends back onto it joins nothing new.
            self.pinClicked.emit("", "")
            return
        start = pin_anchor(self.item.drawing, *pin)
        if start is None:
            return
        drawn = cornered or _tee_path(start, tee.at, tee.horizontal)
        path = [(point.x(), point.y()) for point in drawn]
        a, b = tee.ends
        self.wireTeed.emit(pin[0], pin[1], a.component_ref, a.pin, b.component_ref, b.pin, path)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._panning:
            self._pan_to(event)
            event.accept()
            return

        where = self.mapToScene(event.position().toPoint())
        self._pointer = where

        if self._grabbing:
            self._update_grab_to(where)
            event.accept()
            return

        if self.item is not None and self.tool == "port":
            self.item.set_port_ghost(self._port_ghost_at(where))
            self.setToolTip(self.describe(where))
            event.accept()
            return

        if self._press_port is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self._drag_port(event, where)
            event.accept()
            return

        if self._press_label is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self._drag_label(event, where)
            event.accept()
            return

        if self.item is not None and self.tool == "wire" and self.pending_port is not None:
            self._refresh_wire_ghost()
            self.item.hover_pin = self.pin_at(where)
            self.item.update()
            event.accept()
            return

        if self.item is not None and self._shape_from is not None:
            self.item.ghost_shape = (self.tool, self._shape_from, _snapped(where))
            self.item.update()
            event.accept()
            return

        if self.item is not None and self._band_from is not None:
            self.item.ghost_shape = ("rectangle", self._band_from, where)
            self.item.update()
            event.accept()
            return

        if (
            self._pin_press is not None
            and self.pending_pin is None
            and event.buttons() & Qt.MouseButton.LeftButton
            and self._press_at is not None
            and (event.position().toPoint() - self._press_at).manhattanLength() > DRAG_WIRE_PX
        ):
            # Far enough from the pin pressed for this to be a drag: the wire starts there.
            self.set_pending_pin(self._pin_press)
        wiring_from_select = self._pin_press is not None and self.pending_pin is not None

        if self.item is not None and (self.tool == "wire" or wiring_from_select):
            hovered = self.pin_at(where)
            if hovered != self.item.hover_pin:
                self.item.hover_pin = hovered
                self.item.update()

        self._pointer = where
        if self.item is not None and self.tool == "wire" and (
            self.corners or self.pending_free is not None or self.pending_loose is not None
        ):
            self._refresh_wire_ghost()
        elif (
            self.item is not None
            and (self.tool == "wire" or wiring_from_select)
            and self.pending_pin is not None
        ):
            start = pin_anchor(self.item.drawing, *self.pending_pin)
            if start is not None:
                # Over a wire, the preview is the T it would draw: square onto the wire.
                # Over another pin, the route the wire will take round the symbols.
                aimed = self.pin_at(where)
                tee = self.tee_at(where) if aimed is None else None
                aimed_at = pin_anchor(self.item.drawing, *aimed) if aimed is not None else None
                self.item.ghost_path = (
                    _tee_path(start, tee.at, tee.horizontal)
                    if tee is not None
                    else self._pin_to_pin(self.pending_pin, aimed, start, aimed_at)
                    if aimed is not None and aimed_at is not None and aimed != self.pending_pin
                    else _elbow(start, _snapped(where))
                )
                self.item.update()
        elif self.item is not None and self.tool == "wire" and self.pending_tee is not None:
            pin = self.pin_at(where)
            target = pin_anchor(self.item.drawing, *pin) if pin is not None else None
            tee = self.pending_tee
            self.item.ghost_path = _tee_path(
                target if target is not None else _snapped(where), tee.at, tee.horizontal
            )
            self.item.update()

        if self._pin_press is not None and event.buttons() & Qt.MouseButton.LeftButton:
            event.accept()
            return

        if self._press_ref is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self._drag_symbols(event, where)
            event.accept()
            return

        if self._press_note is not None and event.buttons() & Qt.MouseButton.LeftButton:
            event.accept()
            return

        if self._press_wire is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self._drag_wire(event, where)
            event.accept()
            return

        if self._press_loose is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self._drag_loose(event, where)
            event.accept()
            return

        if self._press_end is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self._drag_end(event, where)
            event.accept()
            return

        if self.item is not None and self.tool == "select" and not event.buttons():
            over = self.wire_at(where)
            if over is not None:
                self._show_wire_selection(over[1])
            else:
                over_fw = self.free_wire_at(where)
                self._show_wire_selection(over_fw.path if over_fw is not None else ())
        self.setToolTip(self.describe(where))
        super().mouseMoveEvent(event)

    def _drag_symbols(self, event: QMouseEvent, where: QPointF) -> None:
        """Move the selection about the sheet, or hand it to the board.

        ONE GESTURE, TWO DESTINATIONS, and which one it is is decided by where the pointer
        goes: inside the sheet it is a move, and the moment it leaves the panel it becomes
        a Qt drag carrying the reference -- which is what lands it on a hole when it is
        dropped on the board. Anything else would mean two ways to pick a symbol up.
        """
        if self._press_at is None or self.item is None:
            return
        moved = event.position().toPoint() - self._press_at
        if not self._dragging and moved.manhattanLength() < QApplication.startDragDistance():
            return
        if not self.viewport().rect().contains(event.position().toPoint()):
            ref = self._press_ref
            self._clear_ghosts()
            if ref is not None:
                self._start_board_drag(ref)
            return
        self._dragging = True
        start = self._press_scene or where
        offset = _snapped(where - start)
        self._update_live_drag(offset)

    def _update_live_drag(self, offset: QPointF) -> None:
        if self.item is None:
            return
        if offset != self.item.drag_offset:
            moved = [
                (symbol.ref, symbol.at.x + offset.x(), symbol.at.y + offset.y())
                for symbol in self.item.drawing.symbols
                if symbol.ref in self.selected_refs
            ]
            if self.live_drawing_for is not None:
                self.item.live_drawing = self.live_drawing_for(moved)
            elif self.live_wires_for is not None:
                self.item.live_wires = self.live_wires_for(moved)
        self.item.drag_offset = offset
        self.item.update()

    def _start_grab(self) -> bool:
        """KiCad-style G-stretch: pick up the selected (or hovered) symbols or port so they
        follow the pointer and stretch all attached wires live until a click/Enter commits."""
        if self.item is None:
            return False
        if not self.selected_refs and not self.selected_ports and self._pointer is not None:
            sym = self.symbol_at(self._pointer)
            if sym is not None:
                self.set_selection([sym.ref])
                self.selectionChanged.emit([sym.ref])
            else:
                port = self.port_at(self._pointer)
                if port is not None:
                    self.select_ports([port.id])
                    self.selectionChanged.emit([])
        if self.selected_refs:
            if self.tool != "select":
                refs = list(self.selected_refs)
                self.set_tool("select")
                self.set_selection(refs)
            first = next(
                (s for s in self.item.drawing.symbols if s.ref in self.selected_refs), None
            )
            if first is None:
                return False
            self._grabbing = True
            self._grab_port = None
            self._grab_origin = (
                QPointF(self._pointer)
                if self._pointer is not None
                else QPointF(first.at.x + first.width / 2, first.at.y + first.height / 2)
            )
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            self._update_live_drag(QPointF(0.0, 0.0))
            return True
        if self.selected_ports:
            port_id = self.selected_ports[0]
            port = next((p for p in self.item.drawing.ports if p.id == port_id), None)
            if port is None:
                return False
            self._grabbing = True
            self._grab_port = port_id
            self._grab_origin = (
                QPointF(self._pointer)
                if self._pointer is not None
                else QPointF(port.at.x, port.at.y)
            )
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            self.item.port_drag = (port_id, QPointF(0.0, 0.0))
            self.item.update()
            return True
        return False

    def _update_grab_to(self, where: QPointF) -> None:
        if not self._grabbing or self.item is None or self._grab_origin is None:
            return
        offset = _snapped(where - self._grab_origin)
        if self._grab_port is not None:
            self.item.port_drag = (self._grab_port, offset)
            self.item.update()
        else:
            self._update_live_drag(offset)

    def _commit_grab(self) -> None:
        if not self._grabbing or self.item is None:
            self._clear_ghosts()
            return
        if self._grab_port is not None:
            drag = self.item.port_drag
            ports = self.item.drawing.ports
            self._clear_ghosts()
            if drag is not None and (drag[1].x() or drag[1].y()):
                id_, shift = drag
                port = next((p for p in ports if p.id == id_), None)
                if port is not None:
                    self.portMoved.emit(id_, port.at.x + shift.x(), port.at.y + shift.y())
            return
        offset = self.item.drag_offset
        moved = [
            (symbol.ref, symbol.at.x + offset.x(), symbol.at.y + offset.y())
            for symbol in self.item.drawing.symbols
            if symbol.ref in self.selected_refs
        ] if offset is not None else []
        self._clear_ghosts()
        if moved and offset is not None and (offset.x() or offset.y()):
            self.symbolsMoved.emit(moved)

    def _drag_port(self, event: QMouseEvent, where: QPointF) -> None:
        """Show the pressed port where the pointer has taken it, on the grid. Its wires
        follow it when it is let go, as a symbol's do (``schematic._reanchored``)."""
        if self._press_at is None or self.item is None or self._press_port is None:
            return
        moved = event.position().toPoint() - self._press_at
        if not self._port_dragging and moved.manhattanLength() < QApplication.startDragDistance():
            return
        self._port_dragging = True
        start = self._press_scene or where
        self.item.port_drag = (self._press_port, _snapped(where - start))
        self.item.update()

    def _drag_label(self, event: QMouseEvent, where: QPointF) -> None:
        """Preview dragging a symbol's ref or value label by a grid-snapped offset."""
        if self._press_at is None or self.item is None or self._press_label is None:
            return
        moved = event.position().toPoint() - self._press_at
        if not self._label_dragging and moved.manhattanLength() < QApplication.startDragDistance():
            return
        self._label_dragging = True
        start = self._press_scene or where
        self.item.label_drag = (self._press_label[2], _snapped(where - start))
        self.item.update()

    def _end_at(
        self, where: QPointF
    ) -> tuple[tuple[NetNode, NetNode], tuple[Point2, ...], bool] | None:
        """The end of the selected wire under the pointer, if it ends on a pin there: the
        wire, its path, and whether that end is the path's first point. The end of a T that
        lands on a wire is not a pin and is not offered."""
        if self.selected_wire is None or self.item is None:
            return None
        path = self._path_of(self.selected_wire)
        if len(path) < 2:
            return None
        radius = self.pin_pick_radius()
        for node, point, first in (
            (self.selected_wire[0], path[0], True),
            (self.selected_wire[1], path[-1], False),
        ):
            anchor = pin_anchor(self.item.drawing, node.component_ref, node.pin)
            if anchor is None or math.hypot(anchor.x() - point.x, anchor.y() - point.y) > 1e-6:
                continue
            if math.hypot(where.x() - point.x, where.y() - point.y) <= radius:
                return self.selected_wire, path, first
        return None

    def _end_moved(self, where: QPointF) -> tuple[Point2, ...]:
        """The held wire from the end that stays to the pin under the pointer, or to the
        pointer itself on the grid while it is over no pin."""
        if self._press_end is None or self.item is None:
            return ()
        _ends, path, first = self._press_end
        from_stay = tuple(reversed(path)) if first else path
        pin = self.pin_at(where)
        target = pin_anchor(self.item.drawing, *pin) if pin is not None else None
        to = target if target is not None else _snapped(where)
        return moved_end(from_stay, Point2(x=to.x(), y=to.y()))

    def _drag_end(self, event: QMouseEvent, where: QPointF) -> None:
        """Show the held wire with its end where the pointer is, the pin under it lit."""
        if self._press_at is None or self.item is None:
            return
        moved = event.position().toPoint() - self._press_at
        if not self._moving_end and moved.manhattanLength() < QApplication.startDragDistance():
            return
        self._moving_end = True
        self.item.hover_pin = self.pin_at(where)
        self.item.ghost_path = tuple(_point(point) for point in self._end_moved(where))
        self.item.update()

    def _reshaped(self, where: QPointF) -> tuple[Point2, ...]:
        """The pressed wire's path with what the press took hold of moved to ``where``."""
        if self._press_wire is None:
            return ()
        _ends, path, kind, index = self._press_wire
        to = Point2(x=where.x(), y=where.y())
        return moved_corner(path, index, to) if kind == "corner" else moved_run(path, index, to)

    def _drag_wire(self, event: QMouseEvent, where: QPointF) -> None:
        """Show the pressed wire as it would be drawn with its corner or run where the
        pointer is. Nothing is dispatched until the button comes up."""
        if self._press_at is None or self.item is None:
            return
        moved = event.position().toPoint() - self._press_at
        if not self._reshaping and moved.manhattanLength() < QApplication.startDragDistance():
            return
        self._reshaping = True
        self.item.ghost_path = tuple(_point(point) for point in self._reshaped(where))
        self.item.update()

    def _reshaped_loose(self, where: QPointF) -> tuple[Point2, ...]:
        if self._press_loose is None or self.item is None:
            return ()
        _lid, path, kind, index = self._press_loose
        if kind in ("start", "end"):
            pin = self.pin_at(where)
            port = self.port_at(where) if pin is None else None
            tee = self.tee_at(where) if pin is None and port is None else None
            if pin is not None and (anchor := pin_anchor(self.item.drawing, *pin)) is not None:
                to_pt = Point2(x=anchor.x(), y=anchor.y())
            elif port is not None:
                to_pt = port.at
            elif tee is not None:
                to_pt = Point2(x=tee.at.x(), y=tee.at.y())
            else:
                s = _snapped(where)
                to_pt = Point2(x=s.x(), y=s.y())
            if kind == "start":
                return tuple(reversed(moved_end(tuple(reversed(path)), to_pt)))
            return moved_end(path, to_pt)
        to = Point2(x=where.x(), y=where.y())
        return moved_corner(path, index, to) if kind == "corner" else moved_run(path, index, to)

    def _drag_loose(self, event: QMouseEvent, where: QPointF) -> None:
        if self._press_at is None or self.item is None or self._press_loose is None:
            return
        moved = event.position().toPoint() - self._press_at
        if not self._reshaping and moved.manhattanLength() < QApplication.startDragDistance():
            return
        self._reshaping = True
        if self._press_loose[2] in ("start", "end"):
            self.item.hover_pin = self.pin_at(where)
        self.item.ghost_path = tuple(_point(point) for point in self._reshaped_loose(where))
        self.item.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._panning and event.button() == self._pan_button:
            self._end_pan()
            event.accept()
            return
        if event.button() != Qt.MouseButton.LeftButton:
            super().mouseReleaseEvent(event)
            return

        where = self.mapToScene(event.position().toPoint())

        if self.tool == "wire":
            # A DRAG FROM A PIN IS A WIRE, as much as two clicks are. The press already took
            # the first pin; released over another pin, or over a drawn wire, the drag ends
            # the wire there. Released over nothing, the first pin stays taken and the next
            # click finishes it -- the gesture falls back to the two clicks it always was.
            pressed = self._press_at
            self._press_at = None
            travelled = (
                (event.position().toPoint() - pressed).manhattanLength()
                if pressed is not None
                else 0
            )
            if travelled > DRAG_WIRE_PX and self.pending_pin is not None:
                pin = self.pin_at(where)
                if pin is not None and pin != self.pending_pin:
                    self._wire_click(pin)
                elif pin is None:
                    tee = self.tee_at(where)
                    if tee is not None:
                        self._tee_click(tee)
            event.accept()
            return

        if self._pin_press is not None:
            # A drag from a pin in Select ends as the wire tool's drag does: on another pin
            # it draws the wire, on a drawn wire it tees into it, and anywhere else nothing
            # is drawn. Select stays Select either way.
            self._pin_press = None
            if self.pending_pin is not None:
                pin = self.pin_at(where)
                tee = self.tee_at(where) if pin is None else None
                if pin is not None and pin != self.pending_pin:
                    self._wire_click(pin)
                elif tee is not None:
                    self._tee_click(tee)
                self.set_pending_pin(None)
                if self.item is not None and self.item.hover_pin is not None:
                    self.item.hover_pin = None
                    self.item.update()
            self._clear_ghosts()
            event.accept()
            return

        if self._shape_from is not None:
            start, end = self._shape_from, _snapped(where)
            self._clear_ghosts()
            if start != end:
                self.noteDrawn.emit(self.tool, start.x(), start.y(), end.x(), end.y())
            event.accept()
            return

        if self._band_from is not None:
            box = QRectF(self._band_from, where).normalized()
            self._clear_ghosts()
            if box.width() > 1.0 or box.height() > 1.0:
                kept = self._band_keeps
                taken = [ref for ref in self._symbols_within(box) if ref not in kept]
                self.set_selection([*kept, *taken])
                self.selectionChanged.emit(list(self.selected_refs))
            event.accept()
            return

        if self._dragging and self.item is not None and self.item.drag_offset is not None:
            offset = self.item.drag_offset
            moved = [
                (symbol.ref, symbol.at.x + offset.x(), symbol.at.y + offset.y())
                for symbol in self.item.drawing.symbols
                if symbol.ref in self.selected_refs
            ]
            self._clear_ghosts()
            if moved and (offset.x() or offset.y()):
                self.symbolsMoved.emit(moved)
            event.accept()
            return

        if self._press_port is not None:
            drag = self.item.port_drag if self.item is not None else None
            ports = self.item.drawing.ports if self.item is not None else ()
            self._clear_ghosts()
            if drag is not None and (drag[1].x() or drag[1].y()):
                id_, shift = drag
                port = next((p for p in ports if p.id == id_), None)
                if port is not None:
                    self.portMoved.emit(id_, port.at.x + shift.x(), port.at.y + shift.y())
            event.accept()
            return

        if self._press_label is not None:
            held_label = self._press_label
            drag_label = self.item.label_drag if self.item is not None else None
            self._clear_ghosts()
            if drag_label is not None and (drag_label[1].x() or drag_label[1].y()):
                ref, label_kind, _label = held_label
                shift = drag_label[1]
                self.labelOffsetMoved.emit(ref, label_kind, shift.x(), shift.y())
            event.accept()
            return

        if self._press_note is not None:
            self._clear_ghosts()
            event.accept()
            return

        if self._press_end is not None:
            held_end, moving = self._press_end, self._moving_end
            pin = self.pin_at(where) if moving else None
            path = self._end_moved(where) if pin is not None else ()
            self._clear_ghosts()
            if self.item is not None:
                self.item.hover_pin = None
            (a, b), _path, first = held_end
            leaving = a if first else b
            if pin is not None and NetNode(component_ref=pin[0], pin=pin[1]) not in (a, b):
                self.wireEndMoved.emit(
                    a.component_ref, a.pin, b.component_ref, b.pin,
                    leaving.component_ref, leaving.pin, pin[0], pin[1],
                    [(point.x, point.y) for point in path],
                )
            event.accept()
            return

        if self._press_wire is not None:
            held, reshaping = self._press_wire, self._reshaping
            path = self._reshaped(where) if reshaping else ()
            self._clear_ghosts()
            if path and path != held[1]:
                a, b = held[0]
                self.wireReshaped.emit(
                    a.component_ref, a.pin, b.component_ref, b.pin,
                    [(point.x, point.y) for point in path],
                )
            event.accept()
            return

        if self._press_loose is not None:
            held_loose, reshaping = self._press_loose, self._reshaping
            path = self._reshaped_loose(where) if reshaping else ()
            lid, old_path, kind, _idx = held_loose
            pin = self.pin_at(where) if reshaping and kind in ("start", "end") else None
            port = (
                self.port_at(where)
                if reshaping and kind in ("start", "end") and pin is None
                else None
            )
            tee = (
                self.tee_at(where)
                if reshaping and kind in ("start", "end") and pin is None and port is None
                else None
            )
            self._clear_ghosts()
            if self.item is not None:
                self.item.hover_pin = None
            if path and len(path) >= 2:
                if kind in ("start", "end") and (pin is not None or port is not None or tee is not None):
                    oriented = tuple(reversed(path)) if kind == "start" else path
                    pts = [(p.x, p.y) for p in oriented]
                    if pin is not None:
                        self.looseWireExtended.emit(lid, "pin", pin[0], pin[1], "", "", pts)
                    elif port is not None:
                        self.looseWireExtended.emit(lid, "port", port.id, "", "", "", pts)
                    elif tee is not None:
                        a, b = tee.ends
                        self.looseWireExtended.emit(
                            lid, "on", a.component_ref, a.pin, b.component_ref, b.pin, pts
                        )
                elif path != old_path:
                    self.looseWireReshaped.emit(lid, [(p.x, p.y) for p in path])
            event.accept()
            return

        self._clear_ghosts()
        super().mouseReleaseEvent(event)

    def _symbols_within(self, box: QRectF) -> list[str]:
        if self.item is None:
            return []
        return [
            symbol.ref
            for symbol in self.item.drawing.symbols
            if box.intersects(
                QRectF(symbol.at.x, symbol.at.y, symbol.width, symbol.height)
            )
        ]

    def event(self, event: QEvent) -> bool:
        # R TURNS WHAT IS SELECTED IN THE VIEW THAT HAS THE KEYBOARD. The board's Rotate owns
        # R for the whole window, and the sheet's Turn used to own it too -- two shortcuts
        # on one key, which Qt calls ambiguous and answers by firing NEITHER: with a part
        # selected on the board and the schematic panel open, R did nothing anywhere.
        # Accepting the override is how a focused widget takes a key back from the
        # window's shortcuts, so R reaches keyPressEvent below and the board keeps it
        # everywhere else.
        if (
            event.type() == QEvent.Type.ShortcutOverride
            and isinstance(event, QKeyEvent)
            and _turn_of(event) is not None
        ):
            event.accept()
            return True
        # Escape too, but only in the middle of a gesture: the window's Escape shortcut
        # took the key first, so the "never mind" below was unreachable in the running
        # application and a drag let go wherever the pointer happened to be.
        if (
            event.type() == QEvent.Type.ShortcutOverride
            and isinstance(event, QKeyEvent)
            and event.key() == Qt.Key.Key_G
            and (event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier)
            == Qt.KeyboardModifier.NoModifier
        ):
            event.accept()
            return True
        if (
            event.type() == QEvent.Type.ShortcutOverride
            and isinstance(event, QKeyEvent)
            and (event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier)
            == Qt.KeyboardModifier.NoModifier
            and event.key() in (Qt.Key.Key_X, Qt.Key.Key_Y, Qt.Key.Key_M)
            and self.selected_refs
            and not self.wire_in_progress()
        ):
            event.accept()
            return True
        if (
            event.type() == QEvent.Type.ShortcutOverride
            and isinstance(event, QKeyEvent)
            and (event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier)
            == Qt.KeyboardModifier.ControlModifier
            and event.key()
            in (Qt.Key.Key_A, Qt.Key.Key_C, Qt.Key.Key_X, Qt.Key.Key_V, Qt.Key.Key_D)
        ):
            event.accept()
            return True
        if (
            event.type() == QEvent.Type.ShortcutOverride
            and isinstance(event, QKeyEvent)
            and event.key() == Qt.Key.Key_Escape
            and self.gesture_in_flight()
        ):
            event.accept()
            return True
        if (
            isinstance(event, QNativeGestureEvent)
            and event.gestureType() == Qt.NativeGestureType.ZoomNativeGesture
        ):
            self._pinch(1.0 + event.value())
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Space:
            # Held, it turns the left button into the hand (see mousePressEvent). Taken
            # here, autorepeat and all, so it never reaches a tool as a key of its own.
            if not event.isAutoRepeat():
                self._space_held = True
                if not self._panning:
                    self.setCursor(Qt.CursorShape.OpenHandCursor)
            event.accept()
            return
        mods = event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
        if mods == Qt.KeyboardModifier.ControlModifier:
            if event.key() == Qt.Key.Key_A:
                self.select_all()
                event.accept()
                return
            if event.key() == Qt.Key.Key_C:
                self.copyRequested.emit()
                event.accept()
                return
            if event.key() == Qt.Key.Key_X:
                self.cutRequested.emit()
                event.accept()
                return
            if event.key() == Qt.Key.Key_V:
                self.pasteRequested.emit()
                event.accept()
                return
            if event.key() == Qt.Key.Key_D:
                self.duplicateRequested.emit()
                event.accept()
                return
        if (
            mods == Qt.KeyboardModifier.NoModifier
            and event.key() in (Qt.Key.Key_X, Qt.Key.Key_Y, Qt.Key.Key_M)
            and self.selected_refs
            and not self.wire_in_progress()
            and not self._grabbing
        ):
            self.mirrorRequested.emit("y" if event.key() == Qt.Key.Key_Y else "x")
            event.accept()
            return
        turn = _turn_of(event)
        if turn is not None:
            self.turnRequested.emit(turn)
            event.accept()
            return
        if (
            event.key() == Qt.Key.Key_G
            and (event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier)
            == Qt.KeyboardModifier.NoModifier
            and not event.isAutoRepeat()
            and not self._grabbing
            and not self.wire_in_progress()
            and self._start_grab()
        ):
            event.accept()
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self._grabbing:
                self._commit_grab()
                event.accept()
                return
            if self.wire_in_progress():
                self._finish_loose_wire()
                event.accept()
                return
        if event.key() == Qt.Key.Key_Escape:
            if self.gesture_in_flight():
                # Called off, and nothing else: the selection the drag was carrying stays,
                # which is what a second Escape is for.
                self._clear_ghosts()
            elif self.wire_in_progress():
                # The wire being drawn goes, corners and all, and the tool stays for the
                # next one; a second Escape puts the tool down.
                self._drop_wire()
            elif self.tool != "select":
                self.set_tool("select")
            else:
                self._clear_ghosts()
                self.set_selection([], [])
                self.selectionChanged.emit([])
            event.accept()
            return
        step = {
            Qt.Key.Key_Left: (-GRID_MM, 0.0),
            Qt.Key.Key_Right: (GRID_MM, 0.0),
            Qt.Key.Key_Up: (0.0, -GRID_MM),
            Qt.Key.Key_Down: (0.0, GRID_MM),
        }.get(Qt.Key(event.key()))
        if step is not None and self._grabbing and self.item is not None:
            dx, dy = step
            if self._grab_port is not None:
                cur = self.item.port_drag[1] if self.item.port_drag is not None else QPointF(0.0, 0.0)
                self.item.port_drag = (self._grab_port, QPointF(cur.x() + dx, cur.y() + dy))
                self.item.update()
            else:
                cur = self.item.drag_offset if self.item.drag_offset is not None else QPointF(0.0, 0.0)
                self._update_live_drag(QPointF(cur.x() + dx, cur.y() + dy))
            event.accept()
            return
        if step is not None and self.selected_refs and self.item is not None:
            # ONE GRID SQUARE, and the same command a drag ends in -- so it undoes and
            # redoes as one thing, which is the rule the board's own nudge follows.
            dx, dy = step
            self.symbolsMoved.emit(
                [
                    (symbol.ref, symbol.at.x + dx, symbol.at.y + dy)
                    for symbol in self.item.drawing.symbols
                    if symbol.ref in self.selected_refs
                ]
            )
            event.accept()
            return
        if event.key() == Qt.Key.Key_Backspace and self.wire_in_progress():
            # The last corner taken back; with none left, nothing -- Escape drops the wire.
            if self.corners:
                self.corners.pop()
                if self.item is not None and not self.corners:
                    self.item.ghost_path = ()
                    self.item.update()
                self._refresh_wire_ghost()
            event.accept()
            return
        deleting = event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace)
        if deleting and self.delete_selection():
            event.accept()
            return
        super().keyPressEvent(event)

    def delete_selection(self) -> bool:
        """Ask for whatever is selected to go -- ports, a wire, a loose wire, or symbols and
        notes -- and say whether anything was. The Delete key's, and the menu's."""
        if self.selected_ports:
            self.portDeleteRequested.emit(list(self.selected_ports))
        elif self.selected_wire is not None:
            a, b = self.selected_wire
            self.wireDeleteRequested.emit([(a.component_ref, a.pin, b.component_ref, b.pin)])
        elif self.selected_loose is not None:
            self.looseWireDeleteRequested.emit([self.selected_loose])
        elif self.selected_refs or self.selected_notes:
            self.deleteRequested.emit()
        else:
            return False
        return True

    def keyReleaseEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Space:
            if not event.isAutoRepeat():
                self._space_held = False
                if not self._panning:
                    self._tool_cursor()
            event.accept()
            return
        super().keyReleaseEvent(event)

    def focusOutEvent(self, event: QFocusEvent) -> None:
        # A Space released while another widget had the keyboard never comes back here,
        # and a left button that still panned afterwards would be a tool that had stopped
        # working.
        self._space_held = False
        if not self._panning:
            self._tool_cursor()
        super().focusOutEvent(event)

    # -- panning, on the middle button or Space with the left -------------------------------

    def _start_pan(self, event: QMouseEvent) -> None:
        self._camera.cancel()
        self._panning = True
        self._pan_button = event.button()
        self._hand_over_framing()
        self._pan_origin = event.position()
        self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def _pan_to(self, event: QMouseEvent) -> None:
        delta = event.position() - self._pan_origin
        self._pan_origin = event.position()
        self._pan_by(delta.x(), delta.y())

    def _end_pan(self) -> None:
        self._panning = False
        if self._space_held:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        else:
            self._tool_cursor()

    def _tool_cursor(self) -> None:
        self.setCursor(
            Qt.CursorShape.ArrowCursor
            if self.tool == "select"
            else Qt.CursorShape.CrossCursor
        )

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if self.tool == "wire" and event.button() == Qt.MouseButton.LeftButton:
            where = self.mapToScene(event.position().toPoint())
            if (
                self.wire_in_progress()
                and self.pin_at(where) is None
                and self.port_at(where) is None
                and self.tee_at(where) is None
                and self.symbol_at(where) is None
            ):
                self._finish_loose_wire(_snapped(where))
            event.accept()
            return
        if self.tool != "select":
            # The board's rule: a mode owns the first click of any pair. Two quick clicks
            # on a pin used to take the pin AND open its part's properties over the
            # half-made connection.
            event.accept()
            return
        symbol = self.symbol_at(self.mapToScene(event.position().toPoint()))
        if symbol is not None:
            self.partActivated.emit(symbol.ref)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        """Ask the window for a menu, unless a tool has a claim on this click.

        While a tool is armed, a right-click cancels instead -- the gesture every drawing
        tool uses for "not that one". A menu here would open over the pin somebody was
        aiming at and leave the pending pin armed underneath it, which is the board's own
        rule about a mode owning the click.
        """
        if self._grabbing:
            self._clear_ghosts()
            event.accept()
            return
        if self.wire_in_progress():
            # A wire being drawn goes first, as Escape does; the next right-click puts the
            # tool down.
            self._drop_wire()
            event.accept()
            return
        if self.tool != "select":
            self.set_tool("select")
            event.accept()
            return
        self.contextMenuRequested.emit(event.pos())
        event.accept()

    def _dragged_ref(self, event: QDragMoveEvent | QDropEvent) -> str | None:
        data = event.mimeData()
        if data is None or not data.hasFormat(PART_MIME):
            return None
        return data.text().strip() or None

    def _dragged_footprint(self, event: QDragMoveEvent | QDropEvent) -> str | None:
        data = event.mimeData()
        if data is None or not data.hasFormat(FOOTPRINT_MIME):
            return None
        return data.text().strip() or None

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if self._dragged_ref(event) is None and self._dragged_footprint(event) is None:
            event.ignore()
            return
        event.acceptProposedAction()

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        if self._dragged_ref(event) is None and self._dragged_footprint(event) is None:
            event.ignore()
            return
        event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        """A symbol dropped back on the sheet, or a part dragged in from the library.

        The second one is the sheet's half of "add a part": the library is a list of what a
        part could BE, and dropping one here is saying this design has one, there. It is
        ``part.add`` and not ``component.place`` -- the board is not involved, which is the
        whole point of drawing a circuit first.
        """
        where = _snapped(self.mapToScene(event.position().toPoint()))
        footprint_id = self._dragged_footprint(event)
        if footprint_id is not None:
            event.acceptProposedAction()
            self.footprintDropped.emit(footprint_id, where.x(), where.y())
            return
        ref = self._dragged_ref(event)
        if ref is None or self.item is None:
            event.ignore()
            return
        event.acceptProposedAction()
        self.symbolsMoved.emit([(ref, where.x(), where.y())])

    def _start_board_drag(self, ref: str) -> None:
        """Hand a symbol to whatever is outside this panel.

        WHAT IS DRAGGED IS THE PART, not the symbol. Dropped on the board it lands on a
        HOLE, which is the only position a part has -- so this is the schematic's half of
        "put this one part there", and the board's half is an ordinary ``part.place``.
        """
        data = QMimeData()
        data.setData(PART_MIME, ref.encode("utf-8"))
        # Plain text as well, so dropping one on a text field or another application says
        # something useful rather than nothing.
        data.setText(ref)
        drag = QDrag(self)
        drag.setMimeData(data)
        picture = self._symbol_pixmap(ref)
        if picture is not None:
            # Beside the pointer: over the board the ghost is what shows where it lands.
            drag.setPixmap(picture_beside_the_pointer(picture))
            drag.setHotSpot(QPoint(0, 0))
        drag.exec(Qt.DropAction.CopyAction)

    #: How big the picture under the pointer may get while a symbol is being dragged. A
    #: 40-pin DIP at sheet scale is most of the panel, and a drag whose cursor covers what
    #: it is being aimed at is a drag you cannot aim.
    DRAG_PICTURE_PX = 120

    def _symbol_pixmap(self, ref: str) -> QPixmap | None:
        """The symbol itself, rendered small, to carry under the pointer.

        The SHEET ITEM draws it rather than a second drawing being made: one item paints
        the whole sheet, so asking it to paint a rectangle of itself is the only way to get
        a picture of one symbol that cannot disagree with the symbol on screen.
        """
        if self.item is None:
            return None
        symbol = next((s for s in self.item.drawing.symbols if s.ref == ref), None)
        if symbol is None:
            return None
        box = QRectF(symbol.at.x, symbol.at.y, symbol.width, symbol.height)
        if box.isEmpty():
            return None
        scale = min(
            self.DRAG_PICTURE_PX / box.width(), self.DRAG_PICTURE_PX / box.height(), 12.0
        )
        picture = QPixmap(
            max(1, round(box.width() * scale)), max(1, round(box.height() * scale))
        )
        picture.fill(QColor(SHEET))
        painter = QPainter(picture)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.scale(scale, scale)
        painter.translate(-box.left(), -box.top())
        self.item.paint(painter, QStyleOptionGraphicsItem(), None)
        painter.end()
        return picture

    def describe(self, scene_pos: QPointF) -> str:
        """What is under the cursor, as one line -- and below it, what ERC says about the
        pin or the part there, a line each. Empty when there is nothing.

        Separate from the tooltip so it can be tested without a mouse, which is the only
        way this file gets tested at all on a machine with no font database.

        While wiring it names PINS and nothing else, because a pin is the only thing a
        click can land on then — a tooltip offering a net under the cursor would be
        describing something the next click cannot select.
        """
        lines = (self._what_is_under(scene_pos), *self.findings_at(scene_pos))
        return "\n".join(line for line in lines if line)

    def _what_is_under(self, scene_pos: QPointF) -> str:
        if self.wiring:
            pin = self.pin_at(scene_pos)
            return f"{pin[0]}.{pin[1]}" if pin is not None else ""
        symbol = self.symbol_at(scene_pos)
        if symbol is not None:
            parts = [symbol.ref]
            if symbol.value:
                parts.append(symbol.value)
            if symbol.footprint_id:
                parts.append(symbol.footprint_id)
            if symbol.undefined:
                parts.append(t("not in the design"))
            elif symbol.unplaced:
                parts.append(t("not placed yet"))
            return " · ".join(parts)
        net = self.net_at(scene_pos)
        return net[1] if net is not None else ""


def _snapped(point: QPointF) -> QPointF:
    """The nearest grid intersection, through the engine's own answer.

    ``schematic.snap_to_grid`` is the one place a sheet position is rounded, so a symbol
    dropped by this panel and a wire drawn by it land on the same lattice -- and so does
    anything an agent puts there through the MCP server.
    """
    snapped = snap_to_grid(Point2(x=point.x(), y=point.y()))
    return QPointF(snapped.x, snapped.y)


def _elbow(start: QPointF, end: QPointF) -> tuple[QPointF, ...]:
    """Two orthogonal segments between two points, turning once.

    HORIZONTAL FIRST, always. A wire tool that picked the corner by whichever leg was
    longer would flip the route while the pointer moved, which makes it impossible to aim;
    one rule means the preview only ever grows and shrinks. A wire that wants the other
    corner is two wires, or a drag through the middle.
    """
    if start.x() == end.x() or start.y() == end.y():
        return (start, end)
    return (start, QPointF(end.x(), start.y()), end)


@dataclass(frozen=True, slots=True)
class Tee:
    """Where a T lands: the drawn wire, by the two pins that name it, and the point on it."""

    ends: tuple[NetNode, NetNode]
    at: QPointF
    #: Whether the run it lands on is horizontal, which decides the corner of the branch.
    horizontal: bool


def _tee_path(start: QPointF, at: QPointF, host_horizontal: bool) -> tuple[QPointF, ...]:
    """From a pin to a T, meeting the wire square on.

    NOT ``_elbow``'s horizontal-first rule: onto a vertical wire that rule ends with a
    vertical run lying along the wire instead of a line coming into it, which is a wire
    drawn on top of a wire and no T at all. So the last run is always across the wire.
    """
    if start.x() == at.x() or start.y() == at.y():
        return (start, at)
    corner = QPointF(at.x(), start.y()) if host_horizontal else QPointF(start.x(), at.y())
    return (start, corner, at)


def cornered_path(
    start: QPointF,
    leaves_across: bool,
    corners: Sequence[QPointF],
    end: QPointF,
    *,
    arrives_across: bool | None = None,
    tee: bool | None = None,
) -> tuple[QPointF, ...]:
    """A wire drawn corner by corner: from ``start`` through every clicked corner to ``end``,
    each leg straight where the two points line up and an elbow where they do not.

    EVERY CLICK IS A CORNER, so an elbow's first run is across the run that came into the
    point it leaves -- going on in the same line would make the clicked point no corner at
    all. Out of a pin the first run follows its lead (``leaves_across``: the lead runs
    across the sheet), out of a T it is square off the wire. The last leg comes into a pin
    along its lead (``arrives_across``) and onto a wire square (``tee``: whether the wire
    it lands on is horizontal), as ``_tee_path`` does; to the pointer, neither is asked.
    Points that add nothing -- a repeat, or one in the middle of a straight run -- are
    left out, so what is stored is the corners and the two ends."""
    points = [start]
    across = leaves_across
    for corner in corners:
        here = points[-1]
        if _same(here.y(), corner.y()) or _same(here.x(), corner.x()):
            # In line: one run, and the next one turns off it.
            across = not _same(here.y(), corner.y())
        else:
            points.append(
                QPointF(corner.x(), here.y()) if across else QPointF(here.x(), corner.y())
            )
            # The elbow's second run is the other way, so the next turns back to this one.
        points.append(corner)
    here = points[-1]
    if tee is not None:
        points.extend(_tee_path(here, end, tee)[1:])
    elif _same(here.y(), end.y()) or _same(here.x(), end.x()):
        points.append(end)
    else:
        last_across = arrives_across if arrives_across is not None else not across
        corner = QPointF(here.x(), end.y()) if last_across else QPointF(end.x(), here.y())
        if len(points) >= 2 and _turns_back(points[-2], here, corner):
            # Into the pin along its lead would run back down the line just drawn; coming
            # in from the side is the lesser fault.
            corner = QPointF(end.x(), here.y()) if last_across else QPointF(here.x(), end.y())
        points.extend((corner, end))
    return _tidied(points)


def _same(a: float, b: float) -> bool:
    return abs(a - b) < 1e-6


def _turns_back(a: QPointF, b: QPointF, c: QPointF) -> bool:
    """Whether the run from ``b`` to ``c`` goes back the way ``a`` to ``b`` came."""
    return (b.x() - a.x()) * (c.x() - b.x()) < -1e-9 or (b.y() - a.y()) * (c.y() - b.y()) < -1e-9


def _tidied(points: Sequence[QPointF]) -> tuple[QPointF, ...]:
    """The path without repeated points, or points in the middle of a straight run.

    A point where the line turns back on itself is kept: it is somebody's corner, and taking
    it out would quietly draw a different wire."""
    kept: list[QPointF] = []
    for point in points:
        kept.append(point)
        while len(kept) >= 2:
            a, b = kept[-2], kept[-1]
            if _same(a.x(), b.x()) and _same(a.y(), b.y()):
                del kept[-1]
                continue
            if len(kept) >= 3:
                first = kept[-3]
                in_line = (_same(first.x(), a.x()) and _same(a.x(), b.x())) or (
                    _same(first.y(), a.y()) and _same(a.y(), b.y())
                )
                if in_line and not _turns_back(first, a, b):
                    del kept[-2]
                    continue
            break
    return tuple(kept)


def _grab(path: Sequence[Point2], where: QPointF) -> tuple[str, int]:
    """What a press on a drawn wire takes hold of: a corner within ``PICK_MM`` -- never
    one of the two ends, which are its pins and stay on them -- or else the run nearest."""
    corners = [
        (math.hypot(point.x - where.x(), point.y - where.y()), index)
        for index, point in enumerate(path)
        if 0 < index < len(path) - 1
    ]
    near = min(corners, default=None)
    if near is not None and near[0] <= PICK_MM:
        return "corner", near[1]
    runs = [
        (_distance_to_segment(where, _point(start), _point(end)), index)
        for index, (start, end) in enumerate(itertools.pairwise(path))
    ]
    return "run", min(runs, default=(0.0, 0))[1]


def _part_label_hit_box(label: Label) -> QRectF:
    """Approximate sheet-millimetre bounding box for hitting a ref or value label."""
    height = REF_LABEL_MM if label.kind == "ref" else VALUE_LABEL_MM
    width = max(len(label.text) * height * 0.65, height * 1.5)
    if label.anchor == "centre":
        x0 = label.at.x - width / 2
    elif label.anchor == "right":
        x0 = label.at.x - width
    else:
        x0 = label.at.x
    y0 = label.at.y - height if label.kind == "ref" else label.at.y
    return QRectF(x0, y0, width, height)


def _grab_loose(fw: FreeWire, where: QPointF, radius: float) -> tuple[str, int]:
    """What a press on a loose wire takes hold of: a free end within ``radius``, else a
    corner within ``PICK_MM``, else the nearest run."""
    end_d = math.hypot(fw.path[-1].x - where.x(), fw.path[-1].y - where.y())
    if end_d <= radius:
        return "end", len(fw.path) - 1
    if fw.free_start:
        start_d = math.hypot(fw.path[0].x - where.x(), fw.path[0].y - where.y())
        if start_d <= radius:
            return "start", 0
    return _grab(fw.path, where)


def _distance_to_segment(point: QPointF, start: QPointF, end: QPointF) -> float:
    dx, dy = end.x() - start.x(), end.y() - start.y()
    length = dx * dx + dy * dy
    if length <= 1e-12:
        return QPointF(point - start).manhattanLength()
    t = ((point.x() - start.x()) * dx + (point.y() - start.y()) * dy) / length
    t = max(0.0, min(1.0, t))
    near = QPointF(start.x() + t * dx, start.y() + t * dy)
    delta = point - near
    return float((delta.x() ** 2 + delta.y() ** 2) ** 0.5)
