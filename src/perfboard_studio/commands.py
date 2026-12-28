"""The standard command set.

Every mutation of a PerfDocument is one of these. The GUI, the CLI, the MCP server
and a replayed journal all go through the same list, which is what keeps undo/redo,
macro recording and agent-driven editing consistent with each other (PLAN.md Sec 8.1).

DIVISION OF RESPONSIBILITY -- worth being precise about, because the temptation is to
validate everything here:

  Commands enforce DOCUMENT INTEGRITY. Ids are unique, references resolve, paths lie
  on the board, and the invariants declared in model.py hold. A document that fails
  any of these is not a document, so these are hard errors and the mutation is
  refused (a handler raises CommandError; CommandBus.dispatch catches it and turns it
  into a structured DispatchResult -- it never propagates as an exception).

  DRC reports DESIGN QUALITY. Overlapping bodies, solder-trace proximity risk,
  inadequate current capacity. These are all legal documents that describe a board
  you probably do not want to build, so they are reported, not refused.

That split is why commands need geometry but not the footprint library: whether a
part's pins land somewhere sensible is a design question, and DRC owns it.

Nothing here touches ``meta.modified``. Core is deterministic and has no clock; the
host stamps timestamps when it saves.
"""

from __future__ import annotations

import dataclasses
import math
import re
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise
from typing import Any, Literal, cast, get_args

from .boardfamily import (
    STANDARD_PRESETS,
    BoardPreset,
    board_from_preset,
    preset_edge_connectors,
    preset_mounting_holes,
)
from .breadboard import board_problem, has_breadboard_pattern, is_breadboard, pattern_board
from .catalog import USB_5V, catalog_part_of, stands_off_board
from .command import (
    CommandContext,
    CommandDefinition,
    CommandError,
    CommandRegistry,
    NextId,
    create_id_generator,
)
from .connectivity import FootprintLookup
from .footprints import footprint_lookup, get_footprint, replacement_shift
from .geometry import (
    OUTSIDE_FINGER_MIN_MM,
    FingerCell,
    all_pin_holes,
    board_edge_margin_mm,
    board_labels_problem,
    board_size_problem,
    board_text_problem,
    bridge_needs_spine,
    default_finger_length_mm,
    edge_axis,
    edge_beside,
    edge_connector_holes,
    finger_cells,
    finger_holds,
    format_hole,
    hole_key,
    hole_to_mm,
    is_inside_board,
    legend_problem,
    outside_finger_room_mm,
    substrate_edges_mm,
    transform_pin_offset,
    validate_orthogonal_chain,
)
from .model import (
    CONDUCTOR_WORDS,
    DEFAULT_BOARD_NOTE_SIZE_MM,
    DEFAULT_NOTE_SIZE_MM,
    DOCUMENT_FORMAT_VERSION,
    SHEET_NOTE_KINDS,
    SHEET_PORT_KINDS,
    VALID_ROTATIONS,
    Board,
    BoardEdge,
    BoardFace,
    BoardFinish,
    BoardId,
    BoardMask,
    BoardNote,
    BoardSide,
    Cable,
    CableEnd,
    ComponentId,
    ComponentInstance,
    Conductor,
    ConductorId,
    ConductorKind,
    DocumentMeta,
    EdgeConnector,
    Enclosure,
    ExtraBoard,
    FingerShape,
    HoleCoord,
    LeadBendConductor,
    LooseWire,
    Mm,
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
    SheetNote,
    SheetNoteKind,
    SheetPort,
    SheetPortKind,
    SheetWire,
    SolderBuildup,
    SolderTraceConductor,
    SpineSpec,
    StripConductor,
    SymbolPlacement,
    TrackCut,
    WireConductor,
    body_clearance_problem,
    declared_pin_name,
    has_component_side_copper,
    net_named,
    normalized_pin_names,
    normalized_pin_roles,
    shorts_supplies,
    supply_net_class,
)
from .parsers.kicad import infer_net_class
from .system import (
    FIRST_BOARD,
    board_document,
    board_ids,
    board_of,
    board_title,
    cable_problem,
    circuit_parts,
    enclosure_problem,
    every_component,
    merge_board,
    placed_components,
    references_in_use,
)

# ---------------------------------------------------------------------------
# Document construction
# ---------------------------------------------------------------------------

DEFAULT_BOARD = Board(
    type="pad-per-hole",
    cols=60,
    rows=40,
    pitch=2.54,
    thickness=1.6,
    material="FR4",
    pad_diameter=1.9,
    drill_diameter=1.0,
)


def create_document_id_generator(doc: PerfDocument) -> NextId:
    """An id source that cannot collide with ids already present in ``doc``.

    A bare ``create_id_generator()`` restarts every counter at zero, which is correct for
    a blank document and WRONG for a loaded one: a file whose conductors are already
    ``cond-1``..``cond-40`` would make the very next ``conductor.add`` fail with
    ``duplicate-id``. Any host that opens a document and then edits it needs this instead.

    Only ids of the shape ``prefix-<digits>`` are read, since those are the ones this
    generator can collide with. Ids from elsewhere -- a netlist's own net names, a
    hand-written id in a project file -- are left alone rather than guessed at.
    """
    highest: dict[str, int] = {}

    def note(id_: str) -> None:
        prefix, separator, suffix = id_.rpartition("-")
        if separator and prefix and suffix.isdigit():
            highest[prefix] = max(highest.get(prefix, 0), int(suffix))

    # Every board's own lists, the first board's and every other's: ids are one space
    # across the document (docs/ARCHITECTURE.md, "Several boards are one document").
    boards = [board_document(doc, board_id) for board_id in board_ids(doc)]
    for extra in doc.boards:
        note(extra.id)
    for cable in doc.cables:
        note(cable.id)
    for seen in boards:
        for component in seen.components:
            note(component.id)
        for conductor in seen.conductors:
            note(conductor.id)
        for cut in seen.cuts:
            note(cut.id)
        for hole in seen.mounting_holes:
            note(hole.id)
        for connector in seen.edge_connectors:
            note(connector.id)
        for board_note in seen.board_notes:
            note(board_note.id)
    # Nets are here because ``net.add`` generates ids the same way the others do. A net
    # named by a netlist ("+5V", "N$3") almost never has this shape and is simply not
    # noted, which is the behaviour described above rather than an exception to it.
    for net in doc.nets:
        note(net.id)
    # EVERY LIST WITH A GENERATED ID, and the ones below were missing. A board saved with
    # one part in its design ("part-1") and opened again refused the next part.add as a
    # duplicate, and every new document -- which opens with a preset's corner holes,
    # "mh-1" to "mh-4" -- refused its first mounting-hole.add. ``test_every_generated_id``
    # holds this list to the prefixes the commands generate, so a new one cannot be left
    # out the same way.
    for part in doc.parts:
        note(part.id)
    for port in doc.sheet_ports:
        note(port.id)
    for loose in doc.sheet_loose_wires:
        note(loose.id)
    for sheet_note in doc.sheet_notes:
        note(sheet_note.id)

    return create_id_generator(initial=highest)


def create_empty_document(meta: DocumentMeta, board: Board = DEFAULT_BOARD) -> PerfDocument:
    """A blank document.

    ``meta.created``/``meta.modified`` are supplied by the caller because core must
    not read a clock -- see the module note above.
    """
    return PerfDocument(
        meta=meta,
        board=board,
        components=(),
        conductors=(),
        cuts=(),
        nets=(),
        format_version=DOCUMENT_FORMAT_VERSION,
    )


#: The board a new document opens on: the 5 x 7 cm double-sided one, which is the board
#: most people have a stack of.
STARTER_PRESET_NAME = "5 x 7 cm"


def create_starter_document(meta: DocumentMeta) -> PerfDocument:
    """A new document on a board somebody actually sells.

    ``create_empty_document`` gives a bare grid, which is the right *engine* default and
    the wrong thing to open the application on. ``DEFAULT_BOARD`` has no border, so there
    is nowhere on it to print an address: the editor falls back to drawing its own ruler
    outside the board, and the first board a user sees is one that does not exist,
    addressed by an annotation instead of by its own ink -- and carrying nothing at all
    in the 3D view or the 1:1 printout, which have no ruler to fall back on.

    A preset is a PRODUCT, so this returns the whole of one: the grid, the printed
    legend, a finger strip down each of the two edges with room for one, and a screw hole
    in each corner. Built here rather than dispatched as ``board.applyPreset`` because
    there is no history yet to put it in -- a new document should not open with an undo
    step already on the stack.
    """
    preset = next(
        p for p in STANDARD_PRESETS if p.name == STARTER_PRESET_NAME and not p.single_sided
    )
    board = board_from_preset(preset, DEFAULT_BOARD)
    return dataclasses.replace(
        create_empty_document(meta, board),
        edge_connectors=preset_edge_connectors(preset, board),
        mounting_holes=preset_mounting_holes(preset, board),
    )


def part_of(component: ComponentInstance) -> SchematicPart:
    """What a placed part IS, without where it is: the part ``component.unplace`` puts
    back in the design, keeping its id so a replayed journal still describes one thing."""
    return SchematicPart(
        id=component.id,
        ref=component.ref,
        value=component.value,
        footprint_id=component.footprint_id,
        pin_names=component.pin_names,
        symbol=component.symbol,
        note=component.note,
        pin_roles=component.pin_roles,
    )


def design_on_a_new_board(doc: PerfDocument, meta: DocumentMeta) -> PerfDocument:
    """The same circuit as a new document, on a board with nothing on it yet.

    How a design tried on a breadboard goes on to perfboard -- or from one board to any
    other. The design is the document's own and is carried whole: every part, the placed
    ones taken back off the board exactly as ``component.unplace`` takes them, every net,
    the sheet as drawn (its placements are keyed on part ids, which do not change) and the
    height the build has to fit under. What belonged to the old BOARD stays with it: the
    copper and jumpers, cuts, labels written on it, fingers and bores. The new board is the
    starter board, and the window then asks which board to buy the way it does for any
    design with nothing placed. A new document and not a command: the board the design was
    tried on is a file somebody may want to keep, and this leaves it exactly as it was.
    """
    starter = create_starter_document(meta)
    return dataclasses.replace(
        starter,
        # Every board's parts: the circuit is carried whole, and a new document is one
        # board.
        parts=doc.parts + tuple(part_of(component) for component in every_component(doc)),
        nets=doc.nets,
        sheet=doc.sheet,
        sheet_wires=doc.sheet_wires,
        sheet_ports=doc.sheet_ports,
        sheet_loose_wires=doc.sheet_loose_wires,
        sheet_notes=doc.sheet_notes,
        height_limit_mm=doc.height_limit_mm,
        body_clearance_mm=doc.body_clearance_mm,
    )


def layout_on_a_solderable_breadboard(doc: PerfDocument, meta: DocumentMeta) -> PerfDocument:
    """A solderless breadboard's whole layout on a solderable one, as a new document.

    What a solderable breadboard is FOR: its holes are where the breadboard's are and its
    strips join the same five, so a circuit that works on the breadboard moves to it hole
    for hole -- "without recutting wires or changing your layout", in BusBoard's words.
    So this keeps EVERYTHING -- every part on its holes, every jumper, the nets, the design,
    the sheet, the labels -- and changes only the board, through ``breadboard.pattern_board``
    so the copper board has a copper board's thickness and drill. Where
    ``design_on_a_new_board`` hands the circuit back to be laid out again, this is the move
    that keeps the layout; both leave the breadboard's own file as it was.
    """
    if not is_breadboard(doc.board):
        raise ValueError("Only a solderless breadboard's layout moves to a solderable one.")
    board = pattern_board(
        "solderable-breadboard", doc.board.cols, doc.board.rows, doc.board.narrow_channel_cols
    )
    return dataclasses.replace(doc, meta=meta, board=board)


# ---------------------------------------------------------------------------
# Shared validation helpers
# ---------------------------------------------------------------------------


def _is_plain_int(value: object) -> bool:
    """True integers only -- ``bool`` is a subclass of ``int`` in Python and must not
    silently pass an integer check."""
    return isinstance(value, int) and not isinstance(value, bool)


def require_component(doc: PerfDocument, id_: ComponentId) -> ComponentInstance:
    for c in doc.components:
        if c.id == id_:
            return c
    raise CommandError("component-not-found", f'No component with id "{id_}".')


def require_part(doc: PerfDocument, id_: ComponentId) -> SchematicPart:
    for part in doc.parts:
        if part.id == id_:
            return part
    raise CommandError("part-not-found", f'No schematic part with id "{id_}".')


def next_net_name(doc: PerfDocument) -> str:
    """The next free automatic net name, e.g. "N3".

    Counted from the document for the same reason ``next_reference`` is: a hidden counter
    would disagree with it after an undo, and the bus would refuse the name for a reason
    nobody could see. Short and neutral on purpose -- it is a placeholder for whatever the
    net turns out to be called, and renaming it is one dialog away.

    In the engine rather than in the window because ``sheet.wire`` makes a net itself, and
    two functions naming nets would eventually hand out the same name twice.
    """
    used = {net.name for net in doc.nets}
    index = 1
    while f"N{index}" in used:
        index += 1
    return f"N{index}"


def assert_ref_free(doc: PerfDocument, ref: str, *, ignoring: ComponentId | None = None) -> None:
    """A reference is unique across the BOARD and the DESIGN, not within either one.

    The two lists are the whole reason ``SchematicPart`` is separate from
    ``ComponentInstance``, and one reference naming a thing in each is the way that
    separation would go wrong: every net node is a ``(ref, pin)`` pair, so two R4s means
    a netlist that cannot say which one it wired. Checked in one helper for that reason,
    and the refusal names which side already has it, because "place it" and "rename it"
    are different fixes.
    """
    # Every board's parts, not this one's: a command dispatched on a system document is
    # on its first board, and a reference is the system's.
    for board_id, component in placed_components(doc):
        if component.ref == ref and component.id != ignoring:
            where = f"on {board_title(doc, board_id)}" if doc.boards else "on the board"
            raise CommandError("duplicate-ref", f'A component with ref "{ref}" is {where}.')
    for cable in doc.cables:
        if cable.ref == ref:
            raise CommandError("duplicate-ref", f'A cable with ref "{ref}" is in the system.')
    for part in doc.parts:
        if part.ref == ref and part.id != ignoring:
            raise CommandError(
                "duplicate-ref",
                f'A schematic part with ref "{ref}" is already in the design. '
                f"Place that one instead, or give this a different reference.",
            )


def rename_in_nets(doc: PerfDocument, old_ref: str, new_ref: str) -> tuple[Net, ...]:
    """Carry a part's connections across a rename, or refuse the rename.

    RENAMING TAKES THE WIRING WITH IT. It did not always: a rename used to leave the nets
    naming the old reference, so R1 wired into six nets and then relabelled R7 came out
    the other side connected to nothing, and the properties dialog had to carry a tooltip
    warning people to rename before importing rather than after. That is a wart, not a
    decision -- a reference is the only name a net has for a part, so renaming the part
    IS renaming what the net points at.

    The one thing it must not do is merge two parts by accident. If some net already names
    ``new_ref`` on a pin this part also has, carrying the rename would put one pin on two
    nets, which is the invariant ``assert_pins_free`` exists to hold. That is refused, and
    the refusal names the pins.
    """
    if old_ref == new_ref:
        return doc.nets
    moving = {node.pin for net in doc.nets for node in net.nodes if node.component_ref == old_ref}
    if not moving:
        return doc.nets
    taken = {node.pin for net in doc.nets for node in net.nodes if node.component_ref == new_ref}
    collides = sorted(moving & taken)
    if collides:
        raise CommandError(
            "pin-collision",
            f'Renaming to "{new_ref}" would put {", ".join(f"{new_ref}.{pin}" for pin in collides)} '
            f"on two nets at once, because something already wired those pins under that "
            f"reference.",
        )
    return tuple(
        dataclasses.replace(
            net,
            nodes=tuple(
                dataclasses.replace(node, component_ref=new_ref)
                if node.component_ref == old_ref
                else node
                for node in net.nodes
            ),
        )
        if any(node.component_ref == old_ref for node in net.nodes)
        else net
        for net in doc.nets
    )


def renamed_on_sheet(
    doc: PerfDocument, old_ref: str, new_ref: str
) -> tuple[tuple[SheetWire, ...], tuple[SheetPort, ...], tuple[LooseWire, ...]]:
    """The sheet's drawn wires, port links and loose wires carried across a rename, as the nets are.

    A DRAWN WIRE NAMES ITS PINS BY REFERENCE, as a net does, and the rename used to carry
    only the nets: R1 renamed R7 left every wire drawn to it naming R1, no net held both
    its ends any more, and the sheet stopped drawing them -- each pin said by name instead,
    with nothing to say why -- and every link to a ground or a supply was taken off as
    naming a pin no longer on its net. Carried here, in the same command as the nets
    (``rename_in_nets``), so the drawing is what it was under the new name.
    """
    if old_ref == new_ref:
        return doc.sheet_wires, doc.sheet_ports, doc.sheet_loose_wires

    def node(n: NetNode) -> NetNode:
        return dataclasses.replace(n, component_ref=new_ref) if n.component_ref == old_ref else n

    def tap(n: NetNode | None) -> NetNode | None:
        return None if n is None else node(n)

    wires = tuple(
        dataclasses.replace(w, a=node(w.a), b=node(w.b), tap=tap(w.tap))
        for w in doc.sheet_wires
    )
    ports = tuple(
        dataclasses.replace(
            port, links=tuple(dataclasses.replace(link, pin=node(link.pin)) for link in port.links)
        )
        for port in doc.sheet_ports
    )
    loose = tuple(
        dataclasses.replace(
            w,
            pin=tap(w.pin),
            on=(node(w.on[0]), node(w.on[1])) if w.on is not None else None,
        )
        for w in doc.sheet_loose_wires
    )
    return wires, ports, loose


def require_conductor(doc: PerfDocument, id_: ConductorId) -> Conductor:
    for c in doc.conductors:
        if c.id == id_:
            return c
    raise CommandError("conductor-not-found", f'No conductor with id "{id_}".')


def require_net(doc: PerfDocument, id_: NetId) -> Net:
    """The net with this id, or a refusal naming the ones there are.

    Nets are the one thing in this document a user addresses by NAME -- the MCP server
    resolves ``"GND"``, DRC and LVS print it -- so a miss lists the names rather than the
    ids, which nobody has ever typed.
    """
    for net in doc.nets:
        if net.id == id_:
            return net
    known = ", ".join(n.name for n in doc.nets) or "(this board has no nets)"
    raise CommandError("net-not-found", f'No net with id "{id_}". Nets on this board: {known}.')


def assert_rotation(rotation: int) -> None:
    if rotation not in VALID_ROTATIONS:
        raise CommandError(
            "invalid-rotation", f"Rotation must be 0, 90, 180 or 270; got {rotation}."
        )


def checked_pin_names(names: object, ref: str) -> PinNames:
    """Declared pin names in canonical form, or a refusal naming what is wrong with them.

    Only the SHAPE is checked. Whether the footprint has a pin by that number is not this
    command's question -- a name on a pin the package lacks is the same kind of finding as
    a net naming such a pin, and the schematic reports both, on a document that is still a
    document. Refusing it here would also make changing a part's footprint order-dependent:
    rename the pins first, or change the package first, and one of the two would be refused.
    """
    try:
        return normalized_pin_names(names)
    except ValueError as err:
        raise CommandError("invalid-pin-names", f"{ref}: {err}") from err


def checked_pin_roles(roles: object, ref: str) -> PinRoles:
    """Pin roles in canonical form, or a refusal naming what is wrong with them.

    The same line as ``checked_pin_names``: only what is wrong with the roles themselves is
    refused -- a role that is not one, a pin with no number, a pin given two roles. Whether
    they cover exactly the package's pins takes the footprint registry, which a command has
    none of; the sheet draws a numbered box and says why, and ERC reports it
    (``pin-roles-incomplete``), as both do for a name on a pin the package lacks.
    """
    try:
        return normalized_pin_roles(roles)
    except ValueError as err:
        raise CommandError("invalid-pin-roles", f"{ref}: {err}") from err


def checked_note(note: object, ref: str) -> str:
    """A part's note as it is kept: text, without the blank lines and spaces around it."""
    if not isinstance(note, str):
        raise CommandError("invalid-note", f"{ref}: a note is text, not {type(note).__name__}.")
    return note.strip()


def checked_part_symbol(symbol: object, ref: str) -> PartSymbol | None:
    """A declared symbol this application can draw, or ``None`` for "declares nothing"."""
    if symbol is None:
        return None
    allowed = get_args(PartSymbol)
    if symbol not in allowed:
        raise CommandError(
            "invalid-symbol",
            f"{ref}: {symbol!r} is not a symbol a part can declare. Use one of: "
            f"{', '.join(allowed)}.",
        )
    return cast(PartSymbol, symbol)


def refuse_on_breadboard(board: Board, what: str) -> None:
    """A breadboard is a block of plastic over spring clips: nothing is drilled into it and
    it has no copper of its own, so a mounting bore or a row of fingers on one describes
    no board anybody can hold. Refused, like a cut on pad-per-hole.

    A SOLDERABLE breadboard is a circuit board and takes a mounting bore like any other;
    its fingers are refused by :func:`refuse_edge_connectors`."""
    if is_breadboard(board):
        raise CommandError("breadboard", f"A breadboard has no {what}.")


def refuse_edge_connectors(board: Board, what: str = "edge connectors") -> None:
    """Fingers on a board in the breadboard's pattern, of either kind. The pattern runs to
    the edge -- a rail along each long side, the strips across the short ones -- so a
    finger strip would stand on holes the pattern already joins to something else."""
    if has_breadboard_pattern(board):
        raise CommandError("breadboard", f"A breadboard has no {what}.")


def assert_hole_on_board(hole: HoleCoord, board: Board, what: str) -> None:
    if not _is_plain_int(hole.col) or not _is_plain_int(hole.row):
        raise CommandError("invalid-hole", f"{what} must have integer col/row.")
    if not is_inside_board(hole, board):
        raise CommandError(
            "off-board",
            f"{what} {format_hole(hole, board)} is outside the {board.cols}x{board.rows} board.",
        )


def assert_valid_path(
    path: tuple[HoleCoord, ...], kind: ConductorKind, doc: PerfDocument, side: BoardSide
) -> None:
    """Path checks common to every conductor: on the board, non-empty, and -- for
    solder traces -- an unbroken chain of orthogonal neighbours, since solder cannot
    reliably span a diagonal gap (model.py conductor path invariant, PLAN.md Sec 4.6).

    On the board means on the grid, or -- for solder only, on a face with copper there --
    on an outside finger (``geometry.finger_cells``): that is what a rail is. A wire is
    refused a finger, which has no hole to take it."""
    board = doc.board
    if len(path) < 2:
        raise CommandError("path-too-short", "A conductor path needs at least 2 holes.")
    cells: dict[str, FingerCell] | None = None
    for hole in path:
        if _is_plain_int(hole.col) and _is_plain_int(hole.row) and not is_inside_board(hole, board):
            if cells is None:
                cells = finger_cells(doc)
            cell = cells.get(hole_key(hole))
            if cell is not None:
                if finger_holds(cell, kind, side):
                    continue
                raise CommandError(
                    "not-on-finger",
                    f"{format_hole(hole, board)} is a finger with no hole: only solder goes "
                    f"on it, and only on a face it has copper on"
                    + (f" (this one is on the {cell.connector.face})." if cell.connector.face != "both" else "."),
                )
        assert_hole_on_board(hole, board, "Conductor path hole")
    # A hole named twice in a row is a segment of no length: nothing a wire or a run can
    # be, and a corner an agent's `via` repeated by mistake rather than a bend.
    for a, b in pairwise(path):
        if a == b:
            raise CommandError(
                "repeated-hole",
                f"{format_hole(a, board)} follows itself in the path; a conductor's next hole "
                f"must be a different one.",
            )
    if kind in ("solder-trace", "solder-trace-wired", "strip"):
        check = validate_orthogonal_chain(path)
        if not check.ok:
            raise CommandError("non-orthogonal-path", check.reason)


def assert_net_name_free(doc: PerfDocument, name: str, ignoring: NetId | None = None) -> str:
    """Check a net name and give it back stripped, or refuse it.

    Uniqueness is integrity rather than taste here, because a net's NAME is its handle
    everywhere outside the engine: the MCP server resolves ``"GND"`` to a net by it, DRC
    and LVS quote it in every message, the build guide prints it on the wire list. Two
    nets called GND make all of those ambiguous and leave one of the pair unaddressable.
    """
    cleaned = name.strip()
    if not cleaned:
        raise CommandError("invalid-net-name", "A net needs a name.")
    for net in doc.nets:
        if net.id != ignoring and net.name == cleaned:
            raise CommandError("duplicate-net-name", f'A net called "{cleaned}" already exists.')
    return cleaned


def assert_preferred_side(side: object) -> None:
    """A net prefers the "top", the "bottom" or neither (None)."""
    if side not in (None, "top", "bottom"):
        raise CommandError(
            "invalid-side", f'A net prefers the "top", the "bottom" or neither; got "{side}".'
        )


def assert_electrical(current_a: float | None, voltage_v: float | None) -> None:
    """The two numbers a net may declare about itself.

    Both are optional and both stay refusable: a net carrying 0 A is what ``None`` says,
    and a negative or non-finite one would reach the current-capacity rule as a wire gauge
    nobody can cut. A negative VOLTAGE is ordinary (-12 V rails exist), so only the
    non-finite case is refused there.
    """
    if current_a is not None and not (math.isfinite(current_a) and current_a > 0):
        raise CommandError(
            "invalid-current",
            f"A net's declared current must be a positive number of amps; got {current_a}. "
            f"Pass null to say nothing about it instead.",
        )
    if voltage_v is not None and not math.isfinite(voltage_v):
        raise CommandError(
            "invalid-voltage", f"A net's declared voltage must be a real number; got {voltage_v}."
        )


def assert_pins_free(
    doc: PerfDocument, nodes: tuple[NetNode, ...], joining: NetId | None
) -> tuple[NetNode, ...]:
    """Check pins about to join a net and give them back stripped, or refuse them.

    A pin belongs to exactly one net -- that is what a net is -- so one already claimed is
    refused rather than quietly moved. Moving it would rewrite a net the user did not
    name in a command about a different net, and the disconnect is one call away.

    DELIBERATELY NOT CHECKED: whether the component exists, or whether its footprint has
    that pin. A netlist routinely names parts that are not on the board yet -- importing
    one and then placing what it asks for is a workflow this application already offers --
    so a node with nothing behind it yet is a perfectly good document. ``ratsnest`` reports
    it as an unresolved pin and LVS raises it, which is where it belongs.
    """
    owner: dict[tuple[str, str], Net] = {}
    for net in doc.nets:
        for node in net.nodes:
            owner[(node.component_ref, node.pin)] = net

    cleaned: list[NetNode] = []
    seen: set[tuple[str, str]] = set()
    for node in nodes:
        ref = node.component_ref.strip()
        pin = node.pin.strip()
        if not ref or not pin:
            raise CommandError(
                "invalid-pin", "A net node needs both a component reference and a pin number."
            )
        key = (ref, pin)
        if key in seen:
            raise CommandError("duplicate-pin", f"{ref}.{pin} is listed twice in the same request.")
        seen.add(key)

        holder = owner.get(key)
        if holder is not None and holder.id == joining:
            raise CommandError("duplicate-pin", f'{ref}.{pin} is already on net "{holder.name}".')
        if holder is not None:
            raise CommandError(
                "pin-in-another-net",
                f'{ref}.{pin} already belongs to net "{holder.name}". Disconnect it from '
                f"there first -- a pin can only be on one net.",
            )
        cleaned.append(NetNode(component_ref=ref, pin=pin))

    return tuple(cleaned)


# ---------------------------------------------------------------------------
# Payloads
# ---------------------------------------------------------------------------

# TypeScript expresses "a Conductor variant without its id" with a single mapped
# conditional type (`WithoutId<T>`) that distributes over the union. Python dataclasses
# have no equivalent, so each Conductor variant gets an explicit New* counterpart here,
# field-for-field identical minus ``id``. `_finalize_conductor` below is what turns one
# of these into the real, id-bearing Conductor once a command has decided on an id.


@dataclass(frozen=True, slots=True)
class NewSolderTraceConductor:
    path: tuple[HoleCoord, ...]
    buildup: SolderBuildup = "normal"
    spine: SpineSpec | None = None
    net_id: str | None = None
    layer_z: int = 0
    kind: Literal["solder-trace", "solder-trace-wired"] = "solder-trace"
    side: BoardSide = "bottom"


@dataclass(frozen=True, slots=True)
class NewWireConductor:
    path: tuple[HoleCoord, ...]
    kind: Literal["bare-wire", "insulated-wire", "top-jumper"] = "bare-wire"
    side: BoardSide = "bottom"
    gauge_awg: int | None = None
    color: str | None = None
    net_id: str | None = None
    layer_z: int = 0


def wire_side(kind: str, board: Board) -> BoardSide:
    """The face a newly laid wire of this kind runs on: the component side for a top
    jumper, which is what the kind says, and for every wire on a solderless breadboard,
    which is pushed into the plastic from above and has no other side; the solder side
    otherwise.

    One answer for the router, the window's drawing tool and MCP's ``add_wire``. The
    window used to leave a hand-drawn top jumper on a perfboard at the payload's default,
    so it was drawn under the board in 3D and DRC judged it against the solder side's
    copper, while the router and an agent laid the same jumper on top."""
    return "top" if kind == "top-jumper" or is_breadboard(board) else "bottom"


@dataclass(frozen=True, slots=True)
class NewLeadBendConductor:
    path: tuple[HoleCoord, ...]
    component_id: ComponentId
    pin_number: str
    net_id: str | None = None
    layer_z: int = 0
    kind: Literal["lead-bend"] = "lead-bend"
    side: Literal["bottom"] = "bottom"


@dataclass(frozen=True, slots=True)
class NewStripConductor:
    path: tuple[HoleCoord, ...]
    net_id: str | None = None
    layer_z: int = 0
    kind: Literal["strip"] = "strip"
    side: BoardSide = "bottom"


type NewConductor = (
    NewSolderTraceConductor | NewWireConductor | NewLeadBendConductor | NewStripConductor
)


def _finalize_conductor(spec: NewConductor, id_: ConductorId) -> Conductor:
    data = {f.name: getattr(spec, f.name) for f in dataclasses.fields(spec)}
    if isinstance(spec, NewSolderTraceConductor):
        return SolderTraceConductor(id=id_, **data)
    if isinstance(spec, NewWireConductor):
        return WireConductor(id=id_, **data)
    if isinstance(spec, NewLeadBendConductor):
        return LeadBendConductor(id=id_, **data)
    if isinstance(spec, NewStripConductor):
        return StripConductor(id=id_, **data)
    raise CommandError("invalid-conductor-kind", f"Unrecognised new-conductor spec: {spec!r}")


class _Keep:
    """Sentinel for an update payload: leave this field exactly as it is.

    ``None`` cannot carry that meaning here, because for ``current_a`` and ``voltage_v``
    None IS a value -- "this net declares no current" is what silences the current-capacity
    rule. A payload that used None for both would be unable to express one of them. A
    part's declared ``symbol`` is the same case: None is "this part declares nothing".
    """

    __slots__ = ()

    def __repr__(self) -> str:  # pragma: no cover - debugging aid only
        return "KEEP"


KEEP = _Keep()


@dataclass(frozen=True, slots=True)
class PlaceComponentPayload:
    ref: str
    value: str
    footprint_id: str
    anchor: HoleCoord
    rotation: Rotation | None = None
    mirrored: bool | None = None
    #: Supply to make placement reproducible (e.g. netlist import); otherwise generated.
    id: ComponentId | None = None
    #: What the part calls its leads and what it is -- see ``model.PartSymbol``. Carried
    #: here so a paste and an agent's ``place_component`` do not lose them on the way in.
    pin_names: PinNames = ()
    symbol: PartSymbol | None = None
    #: What each lead does -- see ``model.PinRole``. Carried in as the names are.
    pin_roles: PinRoles = ()
    note: str = ""
    #: The face the part goes on; None is the component side. "bottom" mirrors it too
    #: (``mirrored`` left None), as ``component.setSide`` does.
    side: BoardSide | None = None


@dataclass(frozen=True, slots=True)
class MoveComponentPayload:
    id: ComponentId
    anchor: HoleCoord


@dataclass(frozen=True, slots=True)
class RotateComponentPayload:
    id: ComponentId
    rotation: Rotation


@dataclass(frozen=True, slots=True)
class ComponentPlacement:
    """Where one component ends up. ``rotation`` or ``mirrored`` of None leaves it as it is."""

    id: ComponentId
    anchor: HoleCoord
    rotation: Rotation | None = None
    mirrored: bool | None = None


@dataclass(frozen=True, slots=True)
class MoveComponentsPayload:
    """Several components repositioned as ONE command, so a placer is one undo step.

    The counterpart of ``conductor.addMany`` for placement. An annealing run moves most
    of the board at once and the result only makes sense as a whole -- dispatched part
    by part it would bury the undo stack and let a single Ctrl+Z leave the board in a
    state the optimiser never proposed and nobody chose.
    """

    placements: tuple[ComponentPlacement, ...]
    #: Undo-stack label; without it the entry reads as a bare count.
    label: str | None = None


@dataclass(frozen=True, slots=True)
class RotateComponentsPayload:
    """Several parts turned as ONE command: ``component.rotate`` for each, one undo step.

    The rest of this family is the same shape, and for the reason ``MoveComponentsPayload``
    gives: a group turned with one press of R is one decision, and as one command a time
    each it took a Ctrl+Z per part to put back, and a locked part part-way through left
    the group half turned. All-or-nothing: a locked part refuses the whole group, by name.
    """

    rotations: tuple[RotateComponentPayload, ...]
    #: Undo-stack label; without it the entry reads as a bare count.
    label: str | None = None


@dataclass(frozen=True, slots=True)
class MirrorComponentsPayload:
    """Several parts flipped as ONE command. See ``RotateComponentsPayload``."""

    mirrors: tuple[MirrorComponentPayload, ...]
    label: str | None = None


@dataclass(frozen=True, slots=True)
class UpdateComponentsPayload:
    """Several ``component.update``s as ONE command: five resistors given one value, a
    selection locked. See ``RotateComponentsPayload``."""

    updates: tuple[UpdateComponentPayload, ...]
    label: str | None = None


@dataclass(frozen=True, slots=True)
class LockComponentsPayload:
    """Several parts locked, or unlocked, as ONE command: the whole selection to one state,
    which is what "lock these" means, rather than each part toggled on its own. Its own
    command rather than an ``updateMany`` with ``locked`` set, so the undo stack says "Lock"
    or "Unlock" and an agent asking for it cannot change a value on the way."""

    ids: tuple[ComponentId, ...]
    locked: bool
    label: str | None = None


@dataclass(frozen=True, slots=True)
class DeleteComponentsPayload:
    """Several parts taken off the board as ONE command, with the copper selected with
    them. See ``RotateComponentsPayload``: a rubber band over two parts and the traces
    between them is one decision, and was a Ctrl+Z per part plus one for the traces."""

    ids: tuple[ComponentId, ...]
    #: Conductors that go in the same command -- the ones selected with the parts.
    conductor_ids: tuple[ConductorId, ...] = ()
    label: str | None = None


@dataclass(frozen=True, slots=True)
class PlaceBlockPayload:
    """Several parts AND the copper between them, placed as ONE command.

    What a paste is. A block of perfboard -- an input stage, one channel of eight -- is
    parts and the connections that make them a circuit, and splitting it into
    ``component.placeMany`` followed by ``conductor.addMany`` would put a state on the
    undo stack that nobody ever chose: the parts down with their wiring gone, one Ctrl+Z
    from a board that looks finished and is not.

    Conductors are prepared against the document the components have ALREADY joined, so
    a pasted lead bend can name a part that did not exist when the payload was built.
    All-or-nothing like every other batch here: a duplicate ref or a path off the board
    refuses the whole block rather than leaving half of it down.
    """

    components: tuple[PlaceComponentPayload, ...] = ()
    conductors: tuple[NewConductor, ...] = ()
    #: Optional explicit ids for the conductors, for reproducible replay. Components
    #: carry their own ``id`` field, so this is only needed for the copper.
    conductor_ids: tuple[ConductorId, ...] | None = None
    #: Undo-stack label. A batch cannot tell what it is from its contents, and "Paste 4
    #: part(s)" is a better thing to read than "Place a block of 4 and 3".
    label: str | None = None


@dataclass(frozen=True, slots=True)
class MirrorComponentPayload:
    id: ComponentId
    mirrored: bool


@dataclass(frozen=True, slots=True)
class SetComponentSidePayload:
    """A part put on the solder side, or back on the component side: turned over, so its
    pins are reflected with it -- ``mirrored`` set on the solder side, cleared on the
    component side. See docs/ARCHITECTURE.md, "A part on the solder side is turned over,
    not reflected"."""

    id: ComponentId
    side: BoardSide


@dataclass(frozen=True, slots=True)
class PlaceOffBoardPayload:
    """Where the window draws the thing a part off the board is: its centre in board
    millimetres, or None to let the window place it again. A drawing position only -- see
    ``ComponentInstance.off_board_at``."""

    id: ComponentId
    at: Point2 | None


@dataclass(frozen=True, slots=True)
class SetComponentSidesPayload:
    """Several parts moved to one face as ONE command. See ``RotateComponentsPayload``."""

    sides: tuple[SetComponentSidePayload, ...]
    label: str | None = None


@dataclass(frozen=True, slots=True)
class UpdateComponentPayload:
    id: ComponentId
    ref: str | None = None
    value: str | None = None
    locked: bool | None = None
    #: ``None`` leaves the names alone; an empty tuple clears them. Replaced WHOLE rather
    #: than merged, so what the dialog shows is exactly what the part ends up with.
    pin_names: PinNames | None = None
    symbol: PartSymbol | _Keep | None = KEEP
    #: As ``pin_names``: None leaves them, an empty tuple clears them. KEPT across a new
    #: value or a new package, exactly as the names are, and for the same reason.
    pin_roles: PinRoles | None = None
    #: ``None`` leaves the note alone; an empty string clears it. A lock does not cover it:
    #: a lock is about where a part is, and the note is about why it is there.
    note: str | None = None
    #: A different package on the same anchor, or ``None`` to keep this one -- which is how
    #: a part goes off the board (``footprints.off_board_mount``) in one undo step. Its lead
    #: bends go with the old package, since they were bent to its pins; the rest of the
    #: copper stays for DRC and LVS to judge, as ``component.delete`` leaves it.
    footprint_id: str | None = None


@dataclass(frozen=True, slots=True)
class DeleteComponentPayload:
    id: ComponentId
    #: Out of the design as well, its connections with it, as ``part.delete`` does. Without it the
    #: circuit still asks for the part, and LVS says it is missing.
    from_design: bool = False


@dataclass(frozen=True, slots=True)
class UnplaceComponentPayload:
    """Take a part off the board and keep it in the design. The inverse of ``part.place``."""

    id: ComponentId


@dataclass(frozen=True, slots=True)
class AddPartPayload:
    """A part the design has and the board does not yet.

    No anchor and no rotation: those are the questions placement answers, and asking them
    here would be the thing this command exists to avoid.
    """

    ref: str
    footprint_id: str
    value: str = ""
    id: ComponentId | None = None
    pin_names: PinNames = ()
    symbol: PartSymbol | None = None
    #: What each lead does -- see ``model.PinRole``. Carried in as the names are.
    pin_roles: PinRoles = ()
    note: str = ""


@dataclass(frozen=True, slots=True)
class AddPartsPayload:
    """Several parts into the design as ONE command -- what a netlist import brings.

    The counterpart of ``block.place`` for the design: thirty parts out of a KiCad netlist
    added one ``part.add`` at a time are thirty presses of Ctrl+Z, each leaving a circuit
    that is part imported. All-or-nothing, like every other batch here: a reference already
    taken refuses the lot.
    """

    parts: tuple[AddPartPayload, ...]
    #: Undo-stack label: "Add 8 imported part(s)" says more than the parts do.
    label: str | None = None


@dataclass(frozen=True, slots=True)
class UpdatePartPayload:
    id: ComponentId
    #: ``None`` leaves the field alone. A changed ``ref`` carries the part's nets with it.
    ref: str | None = None
    value: str | None = None
    footprint_id: str | None = None
    #: As on ``UpdateComponentPayload``: None leaves them, an empty tuple clears them.
    pin_names: PinNames | None = None
    symbol: PartSymbol | _Keep | None = KEEP
    #: As ``pin_names``: None leaves them, an empty tuple clears them. KEPT across a new
    #: value or a new package, exactly as the names are, and for the same reason.
    pin_roles: PinRoles | None = None
    #: As on ``UpdateComponentPayload``: None leaves it, an empty string clears it.
    note: str | None = None


@dataclass(frozen=True, slots=True)
class RefreshPartsPayload:
    """Update several placed components and/or unplaced schematic parts as ONE command -- what
    refreshing an existing design from an updated KiCad netlist does.

    All-or-nothing across every board in the document and the unplaced ``doc.parts`` list:
    a locked placed component whose footprint would change refuses the lot by name, leaving
    the document untouched. When a placed component's footprint changes, its lead bends go
    with the old package (as ``component.update`` removes them) and the rest of the copper
    stays for DRC and LVS to judge.
    """

    components: tuple[UpdateComponentPayload, ...] = ()
    parts: tuple[UpdatePartPayload, ...] = ()
    label: str | None = None


@dataclass(frozen=True, slots=True)
class DeletePartPayload:
    id: ComponentId


@dataclass(frozen=True, slots=True)
class DeletePartsPayload:
    """Several parts out of the design at once: the symbols selected on the sheet."""

    ids: tuple[ComponentId, ...]


@dataclass(frozen=True, slots=True)
class PartPlacement:
    """Where one schematic part is going."""

    id: ComponentId
    anchor: HoleCoord
    rotation: Rotation | None = None
    mirrored: bool | None = None
    #: As ``PlaceComponentPayload.side``.
    side: BoardSide | None = None


@dataclass(frozen=True, slots=True)
class PlacePartsPayload:
    """One command however many parts, because placing a whole schematic is one decision.

    A thirty-part circuit dispatched one at a time takes thirty presses of Ctrl+Z to take
    back, and each press leaves a board that is half laid out -- the same reason
    ``block.place`` exists.
    """

    placements: tuple[PartPlacement, ...]
    label: str | None = None


@dataclass(frozen=True, slots=True)
class MoveSymbolsPayload:
    """Positions on the SHEET for one or more symbols. See ``model.SymbolPlacement``.

    A batch for the reason every other batch here is one: dragging is one gesture and a
    tidy-up is one decision, and either dispatched per symbol would bury the undo stack.

    IT IS ALSO HOW A SHEET IS FROZEN. A document with no positions is drawn by the layout;
    the first time somebody moves, turns or wires anything, the caller sends a position for
    EVERY symbol -- taken from the drawing it is already looking at -- so nothing jumps.
    One command, one undo step, and afterwards the sheet is the user's.

    ``wires`` is the other half of a freeze: the derived sheet's wires as drawn wires
    (``schematic.wires_as_drawn``), so the drawing somebody froze keeps its connections
    drawn rather than turning every one into a name. Empty for every move after that.
    """

    placements: tuple[SymbolPlacement, ...]
    label: str | None = None
    wires: tuple[SheetWire, ...] = ()
    #: Loose wires and port links stretched along with the moved symbols, carried in the
    #: same command so one undo takes back both the symbols and every wire they pulled.
    loose_wires: tuple[LooseWire, ...] = ()
    ports: tuple[SheetPort, ...] = ()


@dataclass(frozen=True, slots=True)
class AutoSymbolsPayload:
    """Hand symbols back to the layout. Empty ``ids`` means the whole sheet.

    The inverse of ``symbol.move``, and it has to exist as its own command rather than as
    a position meaning "automatic": there is no coordinate that means "you choose", and a
    user who has moved four symbols and wants the sheet back needs one gesture, not four.

    Handing back the WHOLE sheet takes the hand-drawn wires with it, and that is not a side
    effect. A wire was drawn between two pins that were where somebody put them; once the
    layout is arranging the symbols again those pins are somewhere else, and a wire left
    behind would be a line across a drawing it no longer belongs to.
    """

    ids: tuple[ComponentId, ...] = ()


@dataclass(frozen=True, slots=True)
class ArrangeSheetPayload:
    """Arrange the sheet into an editable layout in one undo step.

    Empty ``refs`` arranges the whole sheet; a non-empty tuple arranges only those parts,
    leaving every other symbol, wire and port where it was.
    """

    refs: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class DrawSheetWirePayload:
    """One wire drawn between two pins, and the connection it makes.

    ONE COMMAND FOR BOTH HALVES, because they are one gesture: dragging from a pin to a pin
    joins them and leaves a line saying so, and an undo that took back the line but kept
    the connection -- or the other way round -- would be a lie about what just happened.

    What joining two pins MEANS is ``plan_pin_join`` below, which the board's connect tool
    reads too. Two surfaces that could disagree about whether a click on a rail pin extends
    the rail or starts a new net would be two applications in one window.
    """

    wire: SheetWire

    #: The freeze this edit is the first change of, when the sheet is still drawn by the
    #: layout: ``symbol.move`` with every symbol where it is drawn, applied first in the same
    #: command (``_frozen``). None on a sheet that is already the user's.
    freeze: MoveSymbolsPayload | None = None


@dataclass(frozen=True, slots=True)
class DeleteSheetWiresPayload:
    """Rub out drawn wires. The CONNECTION stays: a wire is how a join was drawn, and
    deleting the picture of a join is not the same decision as disconnecting a pin --
    which is ``net.disconnect``, and says so."""

    wires: tuple[SheetWire, ...]

    #: The freeze this edit is the first change of, when the sheet is still drawn by the
    #: layout: ``symbol.move`` with every symbol where it is drawn, applied first in the same
    #: command (``_frozen``). None on a sheet that is already the user's.
    freeze: MoveSymbolsPayload | None = None


@dataclass(frozen=True, slots=True)
class CutSheetWiresPayload:
    """Delete drawn wires AND the connections only they drew: what Delete means to a wire
    selected on the sheet, as it does in KiCad. ``sheet.wire.delete`` is the other meaning,
    the picture alone, and stays for "Remove Line Only"."""

    wires: tuple[SheetWire, ...]

    #: The freeze this edit is the first change of, when the sheet is still drawn by the
    #: layout: ``symbol.move`` with every symbol where it is drawn, applied first in the same
    #: command (``_frozen``). None on a sheet that is already the user's.
    freeze: MoveSymbolsPayload | None = None


@dataclass(frozen=True, slots=True)
class ReshapeSheetWirePayload:
    """A drawn wire laid on a new path: a corner or a run of it dragged. The wire is named
    by its two pins, as everywhere on the sheet, and keeps them -- and the T it may be --
    so the circuit cannot change. ``path`` runs from ``a`` to ``b`` or the other way; it is
    stored the way the wire was drawn."""

    a: NetNode
    b: NetNode
    path: tuple[Point2, ...]

    #: The freeze this edit is the first change of, when the sheet is still drawn by the
    #: layout: ``symbol.move`` with every symbol where it is drawn, applied first in the same
    #: command (``_frozen``). None on a sheet that is already the user's.
    freeze: MoveSymbolsPayload | None = None


@dataclass(frozen=True, slots=True)
class ReconnectSheetWirePayload:
    """One end of a drawn wire taken off its pin and put on another: the wire from ``a`` to
    ``b`` has its end ``end`` (one of the two) moved to the pin ``to``. ``path`` is the new
    wire, from the end that stays to ``to``.

    A CHANGE TO THE CIRCUIT, unlike a reshape: ``end`` leaves the net the way a cut takes a
    pin off it, and ``to`` joins it the way a drawn wire joins a pin -- in one command, so
    one undo puts the wire and both connections back."""

    a: NetNode
    b: NetNode
    end: NetNode
    to: NetNode
    path: tuple[Point2, ...]

    #: The freeze this edit is the first change of, when the sheet is still drawn by the
    #: layout: ``symbol.move`` with every symbol where it is drawn, applied first in the same
    #: command (``_frozen``). None on a sheet that is already the user's.
    freeze: MoveSymbolsPayload | None = None


@dataclass(frozen=True, slots=True)
class AddSheetPortPayload:
    """A supply, a ground or a net's name put down on the sheet, and the pins wired to it.

    ONE COMMAND FOR BOTH HALVES, as a drawn wire is: each pin in ``links`` goes onto the
    net called ``name`` (``_onto_port_net``) and the port is drawn with a wire to it, so
    one undo takes back the port and the connections together."""

    kind: SheetPortKind
    name: str
    at: Point2
    links: tuple[PortLink, ...] = ()
    #: The port's id, or None to have one made.
    id: str | None = None
    #: The freeze this edit is the first change of, when the sheet is still drawn by the
    #: layout: ``symbol.move`` with every symbol where it is drawn, applied first in the same
    #: command (``_frozen``). None on a sheet that is already the user's.
    freeze: MoveSymbolsPayload | None = None


@dataclass(frozen=True, slots=True)
class LinkSheetPortPayload:
    """A wire drawn from a pin to a port already on the sheet: the pin joins the port's
    net, as it would joining a wire on it."""

    id: str
    link: PortLink
    #: As ``AddSheetPortPayload.freeze``.
    freeze: MoveSymbolsPayload | None = None


@dataclass(frozen=True, slots=True)
class MoveSheetPortPayload:
    """A port dragged to ``at``. The drawing only: its wires follow it the way a wire's
    ends follow a moved symbol (``schematic._reanchored``)."""

    id: str
    at: Point2
    #: As ``AddSheetPortPayload.freeze``.
    freeze: MoveSymbolsPayload | None = None


@dataclass(frozen=True, slots=True)
class DeleteSheetPortsPayload:
    """Ports taken off the sheet. With ``cut``, the pins only they drew go off the net as
    well, as a cut wire's do; without it the connections stay and the pins get the glyph
    or the name the sheet draws for a pin nothing is wired at."""

    ids: tuple[str, ...]
    cut: bool = False
    #: As ``AddSheetPortPayload.freeze``.
    freeze: MoveSymbolsPayload | None = None


@dataclass(frozen=True, slots=True)
class AddLooseWirePayload:
    """A wire drawn on the sheet with a free end on nothing (``model.LooseWire``).

    JOINS NOTHING: ``doc.nets`` is untouched. Continuing it onto a pin, a wire or a port
    turns it into a connecting wire in one command (``sheet.loose.extend``).
    """

    path: tuple[Point2, ...]
    pin: NetNode | None = None
    on: tuple[NetNode, NetNode] | None = None
    port: str | None = None
    id: str | None = None
    #: As ``DrawSheetWirePayload.freeze``.
    freeze: MoveSymbolsPayload | None = None


@dataclass(frozen=True, slots=True)
class ReshapeLooseWirePayload:
    """A loose wire laid on a new orthogonal path: a corner, run or free end dragged."""

    id: str
    path: tuple[Point2, ...]
    #: As ``DrawSheetWirePayload.freeze``.
    freeze: MoveSymbolsPayload | None = None


@dataclass(frozen=True, slots=True)
class DeleteLooseWiresPayload:
    """Loose wires taken off the sheet. Never touches ``doc.nets``."""

    ids: tuple[str, ...]
    #: As ``DrawSheetWirePayload.freeze``.
    freeze: MoveSymbolsPayload | None = None


@dataclass(frozen=True, slots=True)
class ExtendLooseWirePayload:
    """Continue a loose wire from its free end.

    With ``to_pin``, ``to_on`` or ``to_port`` empty, the wire stays loose on its longer
    ``path``. With a target, a wire that started on nothing anchors there (reversing so
    the anchored end is first), and a wire that already started on a pin, a wire or a port
    becomes the connecting ``SheetWire`` or ``PortLink`` in one undo step.
    """

    id: str
    path: tuple[Point2, ...]
    to_pin: NetNode | None = None
    to_on: tuple[NetNode, NetNode] | None = None
    to_port: str | None = None
    #: As ``DrawSheetWirePayload.freeze``.
    freeze: MoveSymbolsPayload | None = None


@dataclass(frozen=True, slots=True)
class PasteSheetPart:
    """One part inside a copied/duplicated sheet snippet (``sheet.paste``)."""

    source_ref: str
    footprint_id: str
    at: Point2
    value: str = ""
    rotation: Rotation = 0
    mirrored: bool = False
    pin_names: PinNames = ()
    pin_roles: PinRoles = ()
    symbol: PartSymbol | None = None
    note: str = ""
    ref_offset: Point2 | None = None
    value_offset: Point2 | None = None


_ZERO_OFFSET = Point2(x=0.0, y=0.0)


@dataclass(frozen=True, slots=True)
class PasteSheetPayload:
    """Paste or duplicate a snippet of the schematic sheet in ONE undo step.

    Allocates the next free reference for each pasted part (e.g. ``R7`` -> ``R8``), adds
    the parts and their symbol placements, remaps and connects pasted wires and ports, and
    carries loose wires and notes shifted by ``offset``.
    """

    parts: tuple[PasteSheetPart, ...] = ()
    wires: tuple[SheetWire, ...] = ()
    loose_wires: tuple[LooseWire, ...] = ()
    ports: tuple[SheetPort, ...] = ()
    notes: tuple[SheetNote, ...] = ()
    offset: Point2 = _ZERO_OFFSET
    #: As ``DrawSheetWirePayload.freeze``.
    freeze: MoveSymbolsPayload | None = None
    label: str | None = None


type SheetAlignMode = Literal["left", "right", "top", "bottom", "distribute-h", "distribute-v"]


@dataclass(frozen=True, slots=True)
class AlignSheetPayload:
    """Align or distribute selected symbols and ports on the sheet in ONE undo step."""

    mode: SheetAlignMode
    ids: tuple[ComponentId, ...] = ()
    port_ids: tuple[str, ...] = ()
    #: Optional symbol ``(width, height)`` from the drawing for right/bottom alignment and
    #: distribution; defaults to ``(0, 0)`` when omitted.
    sizes: tuple[tuple[ComponentId, Point2], ...] = ()
    wires: tuple[SheetWire, ...] = ()
    loose_wires: tuple[LooseWire, ...] = ()
    ports: tuple[SheetPort, ...] = ()
    #: As ``DrawSheetWirePayload.freeze``.
    freeze: MoveSymbolsPayload | None = None


@dataclass(frozen=True, slots=True)
class RenumberPartsPayload:
    """Rename one or more parts simultaneously (e.g. sheet annotation left-to-right,
    top-to-bottom), carrying nets, drawn wires, T's, ports and loose wires in ONE undo step.
    """

    mapping: tuple[tuple[ComponentId, str], ...]


@dataclass(frozen=True, slots=True)
class AddSheetNotePayload:
    """A caption or a box on the drawing. Nothing derives anything from it."""

    kind: SheetNoteKind
    at: Point2
    to: Point2
    text: str = ""
    size_mm: Mm = DEFAULT_NOTE_SIZE_MM
    id: str | None = None


@dataclass(frozen=True, slots=True)
class UpdateSheetNotePayload:
    """Move a note, resize it, or change what it says. ``None`` leaves a field alone."""

    id: str
    at: Point2 | None = None
    to: Point2 | None = None
    text: str | None = None
    size_mm: Mm | None = None


@dataclass(frozen=True, slots=True)
class DeleteSheetNotesPayload:
    ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class AddBoardNotePayload:
    """Words written on the board. Nothing derives anything from them."""

    text: str
    at: HoleCoord
    offset_x_mm: Mm = 0.0
    offset_y_mm: Mm = 0.0
    size_mm: Mm = DEFAULT_BOARD_NOTE_SIZE_MM
    rotation: Rotation = 0
    side: BoardSide = "top"
    id: str | None = None


@dataclass(frozen=True, slots=True)
class UpdateBoardNotePayload:
    """Move a label, resize or turn it, or change what it says. ``None`` leaves a field
    alone -- a drag moves ``at`` and the offsets and nothing else."""

    id: str
    text: str | None = None
    at: HoleCoord | None = None
    offset_x_mm: Mm | None = None
    offset_y_mm: Mm | None = None
    size_mm: Mm | None = None
    rotation: Rotation | None = None
    side: BoardSide | None = None


@dataclass(frozen=True, slots=True)
class DeleteBoardNotesPayload:
    ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class AddConductorPayload:
    conductor: NewConductor
    id: ConductorId | None = None


@dataclass(frozen=True, slots=True)
class AddConductorsPayload:
    """Several conductors as ONE command, so a planner's output is one undo step.

    Autorouting a board produces dozens of conductors that only make sense together;
    dispatched one at a time they would bury the undo stack and let a user tear the
    result in half with a single Ctrl+Z. Each conductor is still validated exactly as
    ``conductor.add`` validates it, and the whole batch is refused if any member is
    invalid -- a half-applied plan is worse than a rejected one.
    """

    conductors: tuple[NewConductor, ...]
    #: Optional explicit ids, one per conductor, for reproducible replay. Generated when
    #: omitted; supplying the wrong number is an error rather than a silent partial map.
    ids: tuple[ConductorId, ...] | None = None
    #: Undo-stack label. A batch command cannot tell what it is from its contents, and
    #: "Autoroute 6 nets" is a far better thing to read on the undo stack than
    #: "Add 14 conductors", so the caller that knows says so.
    label: str | None = None


def rail_payload(
    doc: PerfDocument,
    start: HoleCoord,
    end: HoleCoord,
    *,
    bridges: Sequence[HoleCoord] = (),
    net_id: NetId | None = None,
    side: BoardSide = "bottom",
    label: str | None = None,
) -> AddConductorsPayload:
    """A rail as ONE ``conductor.addMany``: solder along a stock board's outside finger
    strip from the finger ``start`` to the finger ``end`` (two cells on one edge, as
    ``geometry.finger_cells`` names them), and a bridge from each hole in ``bridges`` -- an
    outermost hole beside the rail -- onto its finger, wired where the gap is wider than
    solder spans (``geometry.bridge_needs_spine``), which it is on every stock board.

    The window's "make this strip a rail" and the MCP server's ``add_rail`` both build
    their command here, so the two lay the same copper. Only the SHAPE is checked here
    (one edge, bridges beside the rail); whether every cell is a finger the face can hold
    is the command's own check, so a payload built from a stale document is refused at
    dispatch like any other.

    Raises ``CommandError("not-a-rail")`` naming what is wrong."""
    board = doc.board
    a, b = edge_beside(start, board), edge_beside(end, board)
    if a is None or b is None or a[1] != b[1]:
        raise CommandError(
            "not-a-rail",
            f"{format_hole(start, board)} and {format_hole(end, board)} are not two fingers on "
            f"one edge: a rail runs along one strip, from the finger beside an outermost hole "
            f"('A2/L') to another.",
        )
    edge = a[1]
    if edge in ("left", "right"):
        step = 1 if end.row >= start.row else -1
        path = tuple(HoleCoord(start.col, r) for r in range(start.row, end.row + step, step))
    else:
        step = 1 if end.col >= start.col else -1
        path = tuple(HoleCoord(c, start.row) for c in range(start.col, end.col + step, step))
    conductors: list[NewConductor] = []
    if len(path) >= 2:
        conductors.append(NewSolderTraceConductor(path=path, net_id=net_id, side=side))
    cells = finger_cells(doc)
    for hole in bridges:
        cell = next(
            (c for c in cells.values() if c.beside == hole and c.connector.edge == edge), None
        )
        if cell is None or cell.cell not in path:
            raise CommandError(
                "not-a-rail",
                f"{format_hole(hole, board)} is not beside this rail: a bridge joins an "
                f"outermost hole to the finger beside it, and that finger has to be one the "
                f"rail is laid on.",
            )
        wired = bridge_needs_spine(cell, board)
        conductors.append(
            NewSolderTraceConductor(
                path=(hole, cell.cell),
                kind="solder-trace-wired" if wired else "solder-trace",
                spine=SpineSpec(material="tinned-copper", gauge=0.6) if wired else None,
                net_id=net_id,
                side=side,
            )
        )
    if not conductors:
        raise CommandError("not-a-rail", "A rail needs two fingers, or at least one bridge.")
    return AddConductorsPayload(
        conductors=tuple(conductors),
        label=label or f"Lay a rail {format_hole(start, board)}–{format_hole(end, board)}",
    )


@dataclass(frozen=True, slots=True)
class SetConductorPathPayload:
    id: ConductorId
    path: tuple[HoleCoord, ...]


@dataclass(frozen=True, slots=True)
class DeleteConductorPayload:
    id: ConductorId


@dataclass(frozen=True, slots=True)
class DeleteConductorsPayload:
    """Several conductors as ONE command, so a cleanup is one undo step.

    Counterpart to ``AddConductorsPayload``. Clearing the copper a moved part left behind is a
    single decision to the user, and dispatching it one conductor at a time would take as many
    Ctrl+Z presses to reverse as there were conductors.
    """

    ids: tuple[ConductorId, ...]
    #: Undo-stack label; without it the entry reads as a bare count.
    label: str | None = None


@dataclass(frozen=True, slots=True)
class ReplaceConductorsPayload:
    """Remove some conductors and add others, as ONE command.

    What rip-up-and-reroute needs, and the reason it is a single command rather than a
    delete followed by an add: those two are one decision to the user, and splitting them
    means a single Ctrl+Z leaves the board with a net ripped up and nothing put back --
    a state the planner never proposed and nobody chose.
    """

    remove_ids: tuple[ConductorId, ...]
    conductors: tuple[NewConductor, ...]
    #: Optional explicit ids for the new conductors, for reproducible replay.
    ids: tuple[ConductorId, ...] | None = None
    label: str | None = None


@dataclass(frozen=True, slots=True)
class RearrangePayload:
    """Parts moved and the copper laid again for where they went, as ONE command.

    What committing a placement on a board that is already wired needs: the copper fits
    the parts where they were, so moving them and leaving it would hand back a board wired
    to the wrong holes. ``component.moveMany`` and then ``conductor.replace``, each as it
    is, in one undo step -- one Ctrl+Z after a rearrangement brings back the board as it
    was, never the new parts under the old copper.

    ``remove_ids`` names what goes, so the same shape holds whether every conductor is
    replaced or only some are kept; ``ids`` gives the new copper the ids its preview had,
    so the committed board is the one that was shown.
    """

    placements: tuple[ComponentPlacement, ...]
    remove_ids: tuple[ConductorId, ...]
    conductors: tuple[NewConductor, ...]
    ids: tuple[ConductorId, ...] | None = None
    label: str | None = None


@dataclass(frozen=True, slots=True)
class SetBoardPayload:
    board: Board


@dataclass(frozen=True, slots=True)
class RenameDocumentPayload:
    """What the board is called: the title of its guide, its schematic and its project."""

    name: str


@dataclass(frozen=True, slots=True)
class SetHeightLimitPayload:
    """``None`` clears the limit, which is a different thing from a limit of zero."""

    height_limit_mm: Mm | None


@dataclass(frozen=True, slots=True)
class SetBodyClearancePayload:
    """``None`` measures parts by their courtyards again; a number, by their bodies that far
    apart. See ``PerfDocument.body_clearance_mm``."""

    body_clearance_mm: Mm | None


@dataclass(frozen=True, slots=True)
class ApplyBoardPresetPayload:
    """A whole board product: the stock, and the features it is sold with.

    Separate from ``board.set`` because a preset is not just a size. Choosing "5 x 7 cm,
    double-sided" replaces the grid AND the oblong finger strips down two of its edges AND
    the screw hole in each corner, because that is what arrives in the envelope. Doing it
    as four commands would put four entries in the history for one decision, and leave the
    board describable as a product nobody sells halfway through the undo stack.
    """

    board: Board
    edge_connectors: tuple[EdgeConnector, ...] = ()
    mounting_holes: tuple[MountingHole, ...] = ()
    label: str | None = None
    #: Take up, in this same step, the copper, cuts and labels the new board has no room
    #: for (``left_off_board``) rather than refusing the board over them. A part is never
    #: taken up: a board that strands one still refuses.
    take_up: bool = False


@dataclass(frozen=True, slots=True)
class ImportNetlistPayload:
    nets: tuple[Net, ...]


@dataclass(frozen=True, slots=True)
class AddNetPayload:
    """Declare a net the schematic (or the user) says should exist.

    ``nodes`` is optional because both orders of work are real: name the net and then
    click its pins on the board, or state the whole thing at once from an agent.
    """

    name: str
    net_class: NetClass = "signal"
    nodes: tuple[NetNode, ...] = ()
    #: Expected current. Nothing else in the application can set this, and DRC's
    #: current-capacity rule and the guide's wire-gauge choice are silent without it.
    current_a: float | None = None
    #: Nominal voltage, which is what wakes the creepage rule.
    voltage_v: float | None = None
    id: NetId | None = None
    #: See ``Net.preferred_side``.
    preferred_side: BoardSide | None = None


@dataclass(frozen=True, slots=True)
class UpdateNetPayload:
    """Rename a net, reclassify it, or state its current/voltage.

    ``None`` means "leave alone" for name and class, which cannot legitimately BE None.
    For the two electrical fields it means "clear it", and leaving them alone is ``KEEP``.
    """

    id: NetId
    name: str | None = None
    net_class: NetClass | None = None
    current_a: float | _Keep | None = KEEP
    voltage_v: float | _Keep | None = KEEP
    #: A face, or None for either; ``KEEP`` leaves it as it is.
    preferred_side: BoardSide | _Keep | None = KEEP


@dataclass(frozen=True, slots=True)
class DeleteNetPayload:
    id: NetId


@dataclass(frozen=True, slots=True)
class MergeNetsPayload:
    """Join the net ``id`` into the net ``into``: its pins go onto ``into`` and it is gone.

    What labelling a wire with another net's name means -- calling a wire VCC is how most
    people put it on VCC -- and what no other command could do: ``net.connect`` refuses a pin
    that is on a net, and disconnecting every pin first would be a dozen undo steps and a
    circuit that is wrong in between.
    """

    id: NetId
    into: NetId


@dataclass(frozen=True, slots=True)
class ConnectPinsPayload:
    """Add pins to a net. Plural, so a click-a-pin session is ONE undo step.

    The counterpart of ``conductor.addMany``: "GND is these five pins" is one decision,
    and an undo that leaves three of them attached is a state nobody asked for.
    """

    id: NetId
    nodes: tuple[NetNode, ...]
    label: str | None = None
    #: A new name and class for the net, in the same step: what an automatically named
    #: net takes from a supply pin joining it (``plan_pin_join``). None leaves both alone.
    rename: str | None = None
    net_class: NetClass | None = None


@dataclass(frozen=True, slots=True)
class DisconnectPinsPayload:
    id: NetId
    nodes: tuple[NetNode, ...]
    label: str | None = None


@dataclass(frozen=True, slots=True)
class SwapPinsPayload:
    """Swap two pins' net memberships on a single part (e.g. flipping LED or electrolytic polarity)."""

    ref: str
    pin_a: str
    pin_b: str


@dataclass(frozen=True, slots=True)
class InsertInLinePayload:
    """A new part between one pin and the net it is on: the resistor an LED was drawn without.

    ``part``'s ``near_pin`` takes the pin's place on the net, and the pin moves to a new net
    with ``far_pin``."""

    pin: NetNode
    part: AddPartPayload
    near_pin: str = "1"
    far_pin: str = "2"


@dataclass(frozen=True, slots=True)
class SupplyWiring:
    """Pins put on a supply or on ground: on the net there is, or on a new one."""

    name: str
    net_class: NetClass
    nodes: tuple[NetNode, ...]
    net_id: NetId | None = None


@dataclass(frozen=True, slots=True)
class PowerPartPayload:
    """A part's supply and its ground, wired as ONE step (``powerup.power_choices``); or its SDA
    and SCL, to the controller called ``bus_of`` (``powerup.bus_choices``); or its other signal
    pins, to free pins of the one called ``signals_of`` (``signalpin.signal_choices``), with the
    ``parts`` that takes: an LED's resistor."""

    ref: str
    wirings: tuple[SupplyWiring, ...]
    bus_of: str = ""
    signals_of: str = ""
    parts: tuple[AddPartPayload, ...] = ()
    #: Pins taken off the net they are on first: a part moved to another supply, or one with a
    #: resistor put in its way. A net that leaves with one pin on it and nothing else said of it goes.
    leaving: tuple[NetNode, ...] = ()
    #: The part is what gives: a controller put on a supply net that waited for one.
    gives: bool = False


@dataclass(frozen=True, slots=True)
class InsertSnippetPayload:
    """Insert a reusable circuit block's parts and nets as ONE atomic command."""

    name: str
    parts: tuple[AddPartPayload, ...]
    new_nets: tuple[AddNetPayload, ...] = ()
    connect_existing: tuple[ConnectPinsPayload, ...] = ()
    #: The block is one part, and what it is for is this: the socket or the battery the circuit
    #: waits for (``powerup.power_entry``).
    brings_power: bool = False


@dataclass(frozen=True, slots=True)
class AddCutPayload:
    at: HoleCoord
    id: str | None = None


@dataclass(frozen=True, slots=True)
class ApplyStripboardPlanPayload:
    """Track cuts AND the links that replace them, as ONE command.

    They are one decision. On stripboard a cut takes away a connection the board was
    providing and a link puts back the one the circuit wanted; committing them separately
    would put a state on the undo stack nobody designed -- a board cut apart with nothing
    linking it, or, one Ctrl+Z the other way, a board linked with nothing cut, which is a
    short across two nets.

    All-or-nothing like every other batch here: a cut off the board or a link the router
    should never have produced refuses the whole plan rather than leaving half of it down.
    """

    cuts: tuple[HoleCoord, ...] = ()
    conductors: tuple[NewConductor, ...] = ()
    #: Optional explicit ids, for reproducible replay. Generated when omitted.
    cut_ids: tuple[str, ...] | None = None
    conductor_ids: tuple[ConductorId, ...] | None = None
    label: str | None = None
    #: Conductors taken up first, in the same step: a re-route of a board that joins its
    #: own holes rips up the links and jumpers it lays again (``breadroute.plan_joined_reroute``).
    remove_ids: tuple[ConductorId, ...] = ()


@dataclass(frozen=True, slots=True)
class DeleteCutPayload:
    id: str


@dataclass(frozen=True, slots=True)
class AddMountingHolePayload:
    at: HoleCoord
    offset_x_mm: Mm = 0.0
    offset_y_mm: Mm = 0.0
    diameter: Mm = 3.2
    head_diameter: Mm = 6.0
    id: str | None = None


@dataclass(frozen=True, slots=True)
class AddMountingHolesPayload:
    """Several mounting holes as ONE undo step.

    The counterpart of ``conductor.addMany``, and here for the same reason: "put a hole in
    each corner" is one decision, and a single Ctrl+Z that leaves three of the four
    drilled is a state nobody asked for.
    """

    ats: tuple[HoleCoord, ...]
    #: Millimetre (dx, dy) per hole, so a batch of corner holes can each be pushed out
    #: into its OWN corner of the border. One shared offset would send all four the same
    #: way. None means every hole sits on its grid position.
    offsets: tuple[tuple[Mm, Mm], ...] | None = None
    diameter: Mm = 3.2
    head_diameter: Mm = 6.0
    ids: tuple[str, ...] | None = None
    label: str | None = None


@dataclass(frozen=True, slots=True)
class DeleteMountingHolePayload:
    id: str


@dataclass(frozen=True, slots=True)
class AddEdgeConnectorPayload:
    edge: BoardEdge
    start: int
    count: int
    finger_width: Mm = 2.0
    #: None asks for the length the board implies -- see ``geometry.default_finger_length_mm``.
    finger_length: Mm | None = None
    face: BoardFace = "bottom"
    id: str | None = None
    #: In the border beside the outermost row, as the stock boards' strips are, rather than
    #: on that row's holes -- see ``EdgeConnector.outside``.
    outside: bool = False


@dataclass(frozen=True, slots=True)
class DeleteEdgeConnectorPayload:
    id: str


@dataclass(frozen=True, slots=True)
class UpdateMountingHolePayload:
    """One mounting hole changed where it is: None keeps what it has. Checked as
    ``mounting-hole.add`` checks a new hole, by that command's own code."""

    id: str
    at: HoleCoord | None = None
    offset_x_mm: Mm | None = None
    offset_y_mm: Mm | None = None
    diameter: Mm | None = None
    head_diameter: Mm | None = None


@dataclass(frozen=True, slots=True)
class UpdateEdgeConnectorPayload:
    """One edge connector moved or resized where it is: None keeps what it has. Checked as
    ``edge-connector.add`` checks a new one, by that command's own code."""

    id: str
    edge: BoardEdge | None = None
    start: int | None = None
    count: int | None = None


# ---------------------------------------------------------------------------
# Component commands
# ---------------------------------------------------------------------------


def checked_side(
    side: BoardSide | None, mirrored: bool | None, board: Board, ref: str
) -> tuple[BoardSide, bool]:
    """The face a part goes on and whether its pins are reflected, from what a placement
    asked for: the component side unless it says otherwise, and the solder side always
    mirrored -- a part is put there by being turned over. Refused: a face that is not one,
    the solder side unmirrored, and the solder side of a breadboard, which has none to put
    a part on (its holes are in the plastic; a solderable breadboard is a board like any
    other)."""
    face: BoardSide = "top" if side is None else side
    if face not in ("top", "bottom"):
        raise CommandError(
            "invalid-side", f'{ref} goes on the "top" or the "bottom", not "{face}".'
        )
    if face == "top":
        return face, bool(mirrored)
    if mirrored is False:
        raise CommandError(
            "solder-side-unmirrored",
            f"{ref} cannot be on the solder side unmirrored: a part put in from underneath "
            "is turned over, which reflects its pins.",
        )
    if is_breadboard(board):
        raise CommandError(
            "no-solder-side",
            f"{ref} cannot go on the solder side of a breadboard: a breadboard has no "
            "underside to put a part on.",
        )
    return face, True


def turned_over(component: ComponentInstance) -> ComponentInstance:
    """``component`` turned over in its own holes: its reflection flipped, and its rotation
    and anchor chosen so the part comes back through the same holes from the other face.

    It turns about the centre line of the holes its pins take, running along the pin rows:
    along x when the pins take fewer distinct rows than columns, along y when fewer columns,
    and on a tie along the longer side of their span, x first. For a part whose pins lie on
    one line -- a resistor, a 1xN header, a TO-92, a terminal block -- that line IS the axis,
    so every pin keeps its hole and its net and only the body changes face. A part with two
    rows (a DIP, a relay, a module) has no such turn: its rows swap, the holes it takes stay
    the ones it took when the pattern is symmetric, and its wiring needs redoing, which
    ``component.setSide`` says.

    The axis depends only on the holes, which the turn keeps, so turning back picks the same
    axis and lands exactly where the part started. A reflection in the board's frame is one
    more mirror and a rotation run backwards: about a vertical line ``M R_r M^m`` is
    ``R_-r M^(m+1)``, and about a horizontal one (``R_180 M``) it is ``R_(180-r) M^(m+1)``.
    A footprint the registry does not know is only reflected in place, as before."""
    mirrored = not component.mirrored
    footprint = get_footprint(component.footprint_id)
    if footprint is None or not footprint.pins:
        return dataclasses.replace(component, mirrored=mirrored)
    holes = [hole for _pin, hole in all_pin_holes(component, footprint)]
    cols = [hole.col for hole in holes]
    rows = [hole.row for hole in holes]
    distinct_cols, distinct_rows = len(set(cols)), len(set(rows))
    along_x = distinct_rows < distinct_cols or (
        distinct_rows == distinct_cols and max(cols) - min(cols) >= max(rows) - min(rows)
    )
    turn = 180 if along_x else 0
    rotation = cast(Rotation, (turn - component.rotation) % 360)
    first = holes[0]
    target = (
        HoleCoord(first.col, min(rows) + max(rows) - first.row)
        if along_x
        else HoleCoord(min(cols) + max(cols) - first.col, first.row)
    )
    pin = footprint.pins[0]
    d_col, d_row = transform_pin_offset(pin.d_col, pin.d_row, rotation, mirrored)
    return dataclasses.replace(
        component,
        rotation=rotation,
        mirrored=mirrored,
        anchor=HoleCoord(target.col - d_col, target.row - d_row),
    )


def _turn_clause(before: ComponentInstance, after: ComponentInstance) -> str:
    """What a turn did to the wiring, said after the command's name: nothing when every pin
    kept its hole; otherwise whether the part still takes the same holes (its rows swapped)
    or other ones."""
    footprint = get_footprint(before.footprint_id)
    if footprint is None:
        return ""
    was = [hole for _pin, hole in all_pin_holes(before, footprint)]
    now = [hole for _pin, hole in all_pin_holes(after, footprint)]
    if was == now:
        return ""
    if sorted(was) == sorted(now):
        return ": its rows of pins swapped sides, so its wiring needs redoing"
    return ": its pins moved to other holes, so its wiring needs redoing"


def _prepare_component(
    doc: PerfDocument,
    p: PlaceComponentPayload,
    ctx: CommandContext,
    taken_refs: set[str],
    taken_ids: set[ComponentId],
) -> ComponentInstance:
    """Validate one placement against the document and give it its id.

    Shared by ``component.place`` and ``block.place`` for the reason
    ``_prepare_conductor`` is shared by the single and batch conductor adds: a batch
    exists to save undo entries, never to reach a weaker set of checks. The two ``taken``
    sets accumulate across a block, which is what catches a caller placing two parts
    called R1 in one payload -- the document alone cannot see that.
    """
    # A reference is how every net node names a part, so a part with none is a part the
    # wiring can never reach -- and a non-string one breaks the serializer on the way out.
    if not isinstance(p.ref, str) or not p.ref.strip():
        raise CommandError("invalid-ref", "A component needs a non-empty reference.")
    assert_hole_on_board(p.anchor, doc.board, f"Pin 1 of {p.ref} at")
    rotation: Rotation = p.rotation if p.rotation is not None else 0
    assert_rotation(rotation)

    if p.ref in taken_refs:
        raise CommandError("duplicate-ref", f'A component with ref "{p.ref}" already exists.')
    # ...and against the design as well, which the caller's set cannot see. A reference
    # names one thing across both lists; see `assert_ref_free`.
    for part in doc.parts:
        if part.ref == p.ref:
            raise CommandError(
                "duplicate-ref",
                f'"{p.ref}" is a schematic part waiting to be placed. Use part.place to put '
                f"that one on the board rather than creating a second part with its name.",
            )
    taken_refs.add(p.ref)
    id_ = p.id if p.id is not None else ctx.next_id("cmp")
    if id_ in taken_ids:
        raise CommandError("duplicate-id", f'A component with id "{id_}" already exists.')
    taken_ids.add(id_)

    side, mirrored = checked_side(p.side, p.mirrored, doc.board, p.ref)
    return ComponentInstance(
        id=id_,
        ref=p.ref,
        value=p.value,
        footprint_id=p.footprint_id,
        anchor=p.anchor,
        rotation=rotation,
        mirrored=mirrored,
        locked=False,
        pin_names=checked_pin_names(p.pin_names, p.ref),
        symbol=checked_part_symbol(p.symbol, p.ref),
        note=checked_note(p.note, p.ref),
        pin_roles=checked_pin_roles(p.pin_roles, p.ref),
        side=side,
    )


class _PlaceComponent:
    type = "component.place"

    def apply(
        self, doc: PerfDocument, p: PlaceComponentPayload, ctx: CommandContext
    ) -> PerfDocument:
        component = _prepare_component(
            doc, p, ctx, {c.ref for c in doc.components}, {c.id for c in doc.components}
        )
        return dataclasses.replace(doc, components=(*doc.components, component))

    def describe(self, p: PlaceComponentPayload, doc: PerfDocument) -> str:
        return f"Place {p.ref} at {format_hole(p.anchor, doc.board)}"


class _PlaceBlock:
    type = "block.place"

    def apply(self, doc: PerfDocument, p: PlaceBlockPayload, ctx: CommandContext) -> PerfDocument:
        if not p.components and not p.conductors:
            raise CommandError(
                "nothing-to-place",
                "block.place needs a part or a conductor; an empty block would put a "
                "no-op on the undo stack.",
            )
        if p.conductor_ids is not None and len(p.conductor_ids) != len(p.conductors):
            raise CommandError(
                "id-count-mismatch",
                f"Got {len(p.conductor_ids)} id(s) for {len(p.conductors)} conductor(s).",
            )

        taken_refs = {c.ref for c in doc.components}
        taken_ids = {c.id for c in doc.components}
        placed = tuple(
            _prepare_component(doc, spec, ctx, taken_refs, taken_ids) for spec in p.components
        )

        # The parts join the document BEFORE the copper is checked against it, because a
        # lead bend names the component it belongs to and that component is in this same
        # block. Checking the copper first would refuse every block that carried one.
        with_parts = dataclasses.replace(doc, components=doc.components + placed)

        taken_conductor_ids = _existing_conductor_ids(with_parts)
        prepared: list[Conductor] = []
        for index, spec in enumerate(p.conductors):
            id_ = p.conductor_ids[index] if p.conductor_ids is not None else ctx.next_id("cond")
            prepared.append(_prepare_conductor(with_parts, spec, id_, taken_conductor_ids))

        # All-or-nothing: everything above is validated before the document below changes,
        # so a bad member raises out and the caller's document is untouched.
        return dataclasses.replace(
            with_parts, conductors=with_parts.conductors + tuple(prepared)
        )

    def describe(self, p: PlaceBlockPayload, doc: PerfDocument) -> str:
        if p.label:
            return p.label
        return (
            f"Place {count_noun(len(p.components), 'part')} and "
            f"{count_noun(len(p.conductors), 'connection')}"
        )


class _MoveComponent:
    type = "component.move"

    def apply(self, doc: PerfDocument, p: MoveComponentPayload, ctx: CommandContext) -> PerfDocument:
        existing = require_component(doc, p.id)
        if existing.locked:
            raise CommandError("component-locked", f"{existing.ref} is locked.")
        assert_hole_on_board(p.anchor, doc.board, f"Pin 1 of {existing.ref} at")
        components = tuple(
            dataclasses.replace(c, anchor=p.anchor) if c.id == p.id else c for c in doc.components
        )
        return dataclasses.replace(doc, components=components)

    def describe(self, p: MoveComponentPayload, doc: PerfDocument) -> str:
        c = next((x for x in doc.components if x.id == p.id), None)
        ref = c.ref if c is not None else p.id
        return f"Move {ref} to {format_hole(p.anchor, doc.board)}"


class _PlaceOffBoard:
    """The thing on the end of a part's wires, dragged somewhere beside the board.

    Its own command rather than a field of ``component.update`` because a drag is a gesture
    of its own on the undo stack, and because it is NOT a move: the part's pads stay where
    they are, so a locked part's picture still goes where it is dragged. Refused for what
    ``persist`` refuses at load -- a coordinate that is not a finite number -- for a drag
    that changes nothing, and for a part that is ON the board (``catalog.stands_off_board``,
    the very predicate the window draws by): an agent or a replayed journal could otherwise
    keep a place in the file for a thing nothing draws. Putting one back (``at`` None) is
    never refused for that, so a part that has since moved onto the board can be cleaned.
    """

    type = "component.placeOffBoard"

    def apply(self, doc: PerfDocument, p: PlaceOffBoardPayload, ctx: CommandContext) -> PerfDocument:
        existing = require_component(doc, p.id)
        if p.at is not None and not (math.isfinite(p.at.x) and math.isfinite(p.at.y)):
            raise CommandError(
                "invalid-value", f"Where {existing.ref} is drawn must be a finite point in millimetres."
            )
        if p.at == existing.off_board_at:
            raise CommandError("nothing-to-do", f"{existing.ref} is already drawn there.")
        if p.at is not None and not stands_off_board(existing, get_footprint(existing.footprint_id)):
            raise CommandError(
                "not-off-board",
                f"{existing.ref} is on the board: only a part on wires or on a cable is drawn beside it.",
            )
        components = tuple(
            dataclasses.replace(c, off_board_at=p.at) if c.id == p.id else c for c in doc.components
        )
        return dataclasses.replace(doc, components=components)

    def describe(self, p: PlaceOffBoardPayload, doc: PerfDocument) -> str:
        c = next((x for x in doc.components if x.id == p.id), None)
        ref = c.ref if c is not None else p.id
        if p.at is None:
            return f"Put {ref} back beside its wires"
        return f"Move {ref} beside the board"


class _MoveComponents:
    type = "component.moveMany"

    def apply(
        self, doc: PerfDocument, p: MoveComponentsPayload, ctx: CommandContext
    ) -> PerfDocument:
        if not p.placements:
            raise CommandError(
                "nothing-to-move",
                "component.moveMany needs at least one placement; an empty batch would "
                "put a no-op on the undo stack.",
            )

        seen: set[ComponentId] = set()
        updates: dict[ComponentId, ComponentPlacement] = {}
        for placement in p.placements:
            existing = require_component(doc, placement.id)
            if placement.id in seen:
                # Two placements for one component is a caller bug, and applying the last
                # one silently would hide it behind a plausible-looking board.
                raise CommandError(
                    "duplicate-component",
                    f"{existing.ref} appears twice in one component.moveMany.",
                )
            seen.add(placement.id)
            if existing.locked:
                raise CommandError("component-locked", f"{existing.ref} is locked.")
            assert_hole_on_board(placement.anchor, doc.board, f"Pin 1 of {existing.ref} at")
            if placement.rotation is not None:
                assert_rotation(placement.rotation)
            if placement.mirrored is not None and existing.side == "bottom" and not placement.mirrored:
                raise CommandError(
                    "solder-side-unmirrored",
                    f"{existing.ref} is on the solder side, which is what mirrors it; "
                    "move it to the component side instead.",
                )
            updates[placement.id] = placement

        # All-or-nothing, like the batch conductor commands: everything above is checked
        # before anything below changes, so a bad member leaves the document untouched.
        def placed(c: ComponentInstance) -> ComponentInstance:
            update = updates.get(c.id)
            if update is None:
                return c
            rotation = update.rotation if update.rotation is not None else c.rotation
            mirrored = update.mirrored if update.mirrored is not None else c.mirrored
            return dataclasses.replace(c, anchor=update.anchor, rotation=rotation, mirrored=mirrored)

        return dataclasses.replace(doc, components=tuple(placed(c) for c in doc.components))

    def describe(self, p: MoveComponentsPayload, doc: PerfDocument) -> str:
        if p.label:
            return p.label
        return f"Move {count_noun(len(p.placements), 'component')}"


class _RotateComponent:
    type = "component.rotate"

    def apply(
        self, doc: PerfDocument, p: RotateComponentPayload, ctx: CommandContext
    ) -> PerfDocument:
        existing = require_component(doc, p.id)
        if existing.locked:
            raise CommandError("component-locked", f"{existing.ref} is locked.")
        assert_rotation(p.rotation)
        components = tuple(
            dataclasses.replace(c, rotation=p.rotation) if c.id == p.id else c
            for c in doc.components
        )
        return dataclasses.replace(doc, components=components)

    def describe(self, p: RotateComponentPayload, doc: PerfDocument) -> str:
        c = next((x for x in doc.components if x.id == p.id), None)
        ref = c.ref if c is not None else p.id
        return f"Rotate {ref} to {p.rotation} degrees"


class _MirrorComponent:
    type = "component.mirror"

    def apply(
        self, doc: PerfDocument, p: MirrorComponentPayload, ctx: CommandContext
    ) -> PerfDocument:
        existing = require_component(doc, p.id)
        if existing.locked:
            raise CommandError("component-locked", f"{existing.ref} is locked.")
        if existing.side == "bottom" and not p.mirrored:
            raise CommandError(
                "solder-side-unmirrored",
                f"{existing.ref} is on the solder side, which is what mirrors it; move it to "
                "the component side instead.",
            )
        components = tuple(
            dataclasses.replace(c, mirrored=p.mirrored) if c.id == p.id else c
            for c in doc.components
        )
        return dataclasses.replace(doc, components=components)

    def describe(self, p: MirrorComponentPayload, doc: PerfDocument) -> str:
        c = next((x for x in doc.components if x.id == p.id), None)
        ref = c.ref if c is not None else p.id
        return f"{'Mirror' if p.mirrored else 'Unmirror'} {ref}"


class _SetComponentSide:
    """A part turned over onto the other face: its side and its reflection in one step.

    Setting, not toggling, both of them: "bottom" leaves a part mirrored however it was,
    so a board drawn before parts had a side -- a part mirrored there to mean "from the
    solder side" -- moves there with its holes where they were; "top" clears it. Whenever
    the reflection changes, the part is ``turned_over`` in its own holes rather than
    reflected about its anchor, so a two-lead part keeps its wiring."""

    type = "component.setSide"

    def apply(
        self, doc: PerfDocument, p: SetComponentSidePayload, ctx: CommandContext
    ) -> PerfDocument:
        moved = self._moved(doc, p)
        components = tuple(moved if c.id == p.id else c for c in doc.components)
        return dataclasses.replace(doc, components=components)

    @staticmethod
    def _moved(doc: PerfDocument, p: SetComponentSidePayload) -> ComponentInstance:
        existing = require_component(doc, p.id)
        if existing.locked:
            raise CommandError("component-locked", f"{existing.ref} is locked.")
        side, mirrored = checked_side(
            p.side, p.side == "bottom", doc.board, existing.ref
        )
        if side == existing.side and mirrored == existing.mirrored:
            raise CommandError(
                "nothing-to-do",
                f"{existing.ref} is already on the "
                f"{'solder' if side == 'bottom' else 'component'} side.",
            )
        turned = turned_over(existing) if mirrored != existing.mirrored else existing
        return dataclasses.replace(turned, side=side, mirrored=mirrored)

    def describe(self, p: SetComponentSidePayload, doc: PerfDocument) -> str:
        c = next((x for x in doc.components if x.id == p.id), None)
        ref = c.ref if c is not None else p.id
        name = f"Move {ref} to {'Solder' if p.side == 'bottom' else 'Component'} Side"
        if c is None:
            return name
        try:
            moved = self._moved(doc, p)
        except CommandError:
            return name
        return name + _turn_clause(c, moved)


class _UpdateComponent:
    type = "component.update"

    def apply(
        self, doc: PerfDocument, p: UpdateComponentPayload, ctx: CommandContext
    ) -> PerfDocument:
        existing = require_component(doc, p.id)
        ref = p.ref if p.ref is not None else existing.ref
        if ref != existing.ref:
            assert_ref_free(doc, ref, ignoring=p.id)
        pin_names = (
            existing.pin_names if p.pin_names is None else checked_pin_names(p.pin_names, ref)
        )
        pin_roles = (
            existing.pin_roles if p.pin_roles is None else checked_pin_roles(p.pin_roles, ref)
        )
        symbol = (
            existing.symbol if isinstance(p.symbol, _Keep) else checked_part_symbol(p.symbol, ref)
        )
        note = existing.note if p.note is None else checked_note(p.note, ref)
        footprint_id = existing.footprint_id
        if p.footprint_id is not None and p.footprint_id.strip() != existing.footprint_id:
            footprint_id = p.footprint_id.strip()
            if not footprint_id:
                raise CommandError("empty-footprint", f"{ref} needs a footprint.")
            if existing.locked:
                # A new package moves the pins, which is what a lock is there to prevent.
                raise CommandError("component-locked", f"{existing.ref} is locked.")
        d_col, d_row = transform_pin_offset(
            *replacement_shift(existing.footprint_id, footprint_id), existing.rotation, existing.mirrored
        )
        # The rename carries the wiring; `rename_in_nets` says why, and refuses rather
        # than merging two parts when the new reference is already wired.
        nets = rename_in_nets(doc, existing.ref, ref)
        components = tuple(
            dataclasses.replace(
                c,
                ref=ref,
                value=p.value if p.value is not None else c.value,
                locked=p.locked if p.locked is not None else c.locked,
                pin_names=pin_names,
                symbol=symbol,
                note=note,
                pin_roles=pin_roles,
                footprint_id=footprint_id,
                anchor=HoleCoord(c.anchor.col + d_col, c.anchor.row + d_row),
            )
            if c.id == p.id
            else c
            for c in doc.components
        )
        conductors = doc.conductors
        if footprint_id != existing.footprint_id:
            conductors = tuple(
                c
                for c in doc.conductors
                if not (c.kind == "lead-bend" and c.component_id == p.id)
            )
        sheet_wires, sheet_ports, sheet_loose = renamed_on_sheet(doc, existing.ref, ref)
        return dataclasses.replace(
            doc,
            components=components,
            nets=nets,
            conductors=conductors,
            sheet_wires=sheet_wires,
            sheet_ports=sheet_ports,
            sheet_loose_wires=sheet_loose,
        )

    def describe(self, p: UpdateComponentPayload, doc: PerfDocument) -> str:
        c = next((x for x in doc.components if x.id == p.id), None)
        ref = c.ref if c is not None else p.id
        return f"Update {ref}"


def _each_component(
    doc: PerfDocument,
    members: Sequence[Any],
    single: CommandDefinition[Any],
    ctx: CommandContext,
    command: str,
) -> PerfDocument:
    """Apply ``single`` to each member in turn, as ONE command, or to none of them.

    All-or-nothing comes for free: a command is a function from one document to the next,
    so the first member it refuses raises before the bus has kept anything, and the
    refusal is that member's own -- "R3 is locked." names the part. An empty group and a
    part named twice are refused the way ``component.moveMany`` refuses them.
    """
    if not members:
        raise CommandError(
            "nothing-to-do",
            f"{command} needs at least one part; an empty group would put a no-op on the "
            "undo stack.",
        )
    seen: set[ComponentId] = set()
    for member in members:
        existing = require_component(doc, member.id)
        if member.id in seen:
            raise CommandError(
                "duplicate-component", f"{existing.ref} appears twice in one {command}."
            )
        seen.add(member.id)
    for member in members:
        doc = single.apply(doc, member, ctx)
    return doc


#: Which way the pivot of ``turned_together`` moves by half a hole when the group's span
#: is odd one way and even the other, by turn and by the parity of the doubled pivot
#: column. Found by search rather than reasoned out: these are the choices for which a
#: turn and its opposite cancel, and four turns either way come back to the start.
_PIVOT_NUDGE: dict[tuple[int, int], tuple[int, int]] = {
    (90, 0): (1, 0),
    (90, 1): (-1, 0),
    (-90, 0): (0, -1),
    (-90, 1): (0, 1),
}


def turned_together(
    doc: PerfDocument,
    ids: Sequence[ComponentId],
    delta: Literal[90, -90],
    lookup: FootprintLookup,
) -> MoveComponentsPayload:
    """Several parts turned AS ONE PIECE, a quarter turn about the middle of their pins:
    each part turns by ``delta`` and its anchor travels round the middle with it, so the
    parts keep where they are relative to one another. ``component.rotateMany`` turns
    each part about its own pin 1 instead, which scatters a block that was laid out.

    The middle is the centre of the box round every pin, moved by half a hole when it
    would fall between holes one way and on them the other (``_PIVOT_NUDGE``): a quarter
    turn takes holes to holes only about a hole or the middle of four. A group that would
    turn off the board is slid back onto it, which keeps it in one piece; one larger than
    the board turned is refused. The result is one ``component.moveMany``, so the group
    is one undo step and a locked part refuses all of it.
    """
    if not ids:
        raise CommandError("nothing-to-do", "Select the parts to turn first.")
    parts = [require_component(doc, i) for i in ids]

    def holes_of(component: ComponentInstance) -> list[HoleCoord]:
        footprint = lookup(component.footprint_id)
        if footprint is None:
            return [component.anchor]
        return [hole for _pin, hole in all_pin_holes(component, footprint)] or [component.anchor]

    pins = [hole for c in parts for hole in holes_of(c)]
    # Doubled, so the middle of four holes is a whole number.
    x = min(h.col for h in pins) + max(h.col for h in pins)
    y = min(h.row for h in pins) + max(h.row for h in pins)
    if (x - y) % 2:
        nudge_x, nudge_y = _PIVOT_NUDGE[(delta, x % 2)]
        x, y = x + nudge_x, y + nudge_y

    def turned(hole: HoleCoord) -> HoleCoord:
        if delta == 90:
            return HoleCoord((x + y) // 2 - hole.row, (y - x) // 2 + hole.col)
        return HoleCoord((x - y) // 2 + hole.row, (x + y) // 2 - hole.col)

    moved = [turned(h) for h in pins]
    cols = [h.col for h in moved]
    rows = [h.row for h in moved]
    if max(cols) - min(cols) >= doc.board.cols or max(rows) - min(rows) >= doc.board.rows:
        raise CommandError(
            "does-not-fit", "Turned, these parts would not fit on the board."
        )
    shift_col = max(0, -min(cols)) or min(0, doc.board.cols - 1 - max(cols))
    shift_row = max(0, -min(rows)) or min(0, doc.board.rows - 1 - max(rows))
    placements = tuple(
        ComponentPlacement(
            id=c.id,
            anchor=HoleCoord(
                turned(c.anchor).col + shift_col, turned(c.anchor).row + shift_row
            ),
            rotation=cast(Rotation, (int(c.rotation) + delta) % 360),
        )
        for c in parts
    )
    return MoveComponentsPayload(
        placements=placements, label=f"Turn {count_noun(len(parts), 'part')} together"
    )


def mirrored_together(
    doc: PerfDocument,
    ids: Sequence[ComponentId],
    lookup: FootprintLookup,
) -> MoveComponentsPayload:
    """Several parts mirrored horizontally AS ONE PIECE about the middle of their pins.

    Each part's ``mirrored`` flips, its rotation becomes ``(360 - rotation) % 360`` so
    its pin offsets reflect ``(dx, dy) -> (-dx, dy)`` in world space (since ``geometry``
    mirrors before rotating), and its anchor reflects across the group's horizontal
    midpoint ``min_col + max_col``. Every pin stays within the group's original column
    span, and mirroring twice returns every part to its exact starting place.
    """
    if not ids:
        raise CommandError("nothing-to-do", "Select the parts to mirror first.")
    parts = [require_component(doc, i) for i in ids]

    def holes_of(component: ComponentInstance) -> list[HoleCoord]:
        footprint = lookup(component.footprint_id)
        if footprint is None:
            return [component.anchor]
        return [hole for _pin, hole in all_pin_holes(component, footprint)] or [component.anchor]

    pins = [hole for c in parts for hole in holes_of(c)]
    x_sum = min(h.col for h in pins) + max(h.col for h in pins)
    placements = tuple(
        ComponentPlacement(
            id=c.id,
            anchor=HoleCoord(x_sum - c.anchor.col, c.anchor.row),
            rotation=cast(Rotation, (360 - int(c.rotation)) % 360),
            mirrored=not c.mirrored,
        )
        for c in parts
    )
    return MoveComponentsPayload(
        placements=placements, label=f"Mirror {count_noun(len(parts), 'part')} together"
    )


BoardAlignMode = Literal["left", "right", "top", "bottom", "distribute-h", "distribute-v"]

_BOARD_ALIGN_LABELS: dict[BoardAlignMode, str] = {
    "left": "Align left on the board",
    "right": "Align right on the board",
    "top": "Align top on the board",
    "bottom": "Align bottom on the board",
    "distribute-h": "Distribute horizontally on the board",
    "distribute-v": "Distribute vertically on the board",
}


def aligned_on_board(
    doc: PerfDocument,
    ids: Sequence[ComponentId],
    mode: BoardAlignMode,
    lookup: FootprintLookup,
) -> MoveComponentsPayload:
    """Line up or evenly space several board components on the hole grid as one undo step.

    Alignment snaps each part's pin bounding box to the outermost edge of the group;
    distribution keeps the outer two parts fixed and spaces the ones between them evenly
    by pin-box centre in integer hole steps. Returns a ``component.moveMany`` payload so
    a locked part refuses the whole group cleanly.
    """
    min_parts = 3 if mode in ("distribute-h", "distribute-v") else 2
    if len(ids) < min_parts:
        raise CommandError(
            "too-few-items",
            f"Select at least {min_parts} parts on the board to align or distribute them.",
        )
    parts = [require_component(doc, i) for i in ids]

    def bbox_of(component: ComponentInstance) -> tuple[int, int, int, int]:
        footprint = lookup(component.footprint_id)
        holes = (
            [hole for _pin, hole in all_pin_holes(component, footprint)]
            if footprint is not None
            else []
        ) or [component.anchor]
        return (
            min(h.col for h in holes),
            max(h.col for h in holes),
            min(h.row for h in holes),
            max(h.row for h in holes),
        )

    boxes = {c.id: bbox_of(c) for c in parts}
    shifts: dict[ComponentId, tuple[int, int]] = {c.id: (0, 0) for c in parts}

    if mode == "left":
        target = min(boxes[c.id][0] for c in parts)
        for c in parts:
            shifts[c.id] = (target - boxes[c.id][0], 0)
    elif mode == "right":
        target = max(boxes[c.id][1] for c in parts)
        for c in parts:
            shifts[c.id] = (target - boxes[c.id][1], 0)
    elif mode == "top":
        target = min(boxes[c.id][2] for c in parts)
        for c in parts:
            shifts[c.id] = (0, target - boxes[c.id][2])
    elif mode == "bottom":
        target = max(boxes[c.id][3] for c in parts)
        for c in parts:
            shifts[c.id] = (0, target - boxes[c.id][3])
    elif mode == "distribute-h":
        ordered = sorted(parts, key=lambda c: (boxes[c.id][0] + boxes[c.id][1], boxes[c.id][2], c.id))
        first_sum = boxes[ordered[0].id][0] + boxes[ordered[0].id][1]
        last_sum = boxes[ordered[-1].id][0] + boxes[ordered[-1].id][1]
        span = len(ordered) - 1
        for idx, c in enumerate(ordered):
            if idx in (0, span):
                continue
            min_c, max_c, _min_r, _max_r = boxes[c.id]
            desired_sum = first_sum + idx * (last_sum - first_sum) / span
            dc = round((desired_sum - (min_c + max_c)) / 2)
            dc = max(-min_c, min(doc.board.cols - 1 - max_c, dc))
            shifts[c.id] = (dc, 0)
    elif mode == "distribute-v":
        ordered = sorted(parts, key=lambda c: (boxes[c.id][2] + boxes[c.id][3], boxes[c.id][0], c.id))
        first_sum = boxes[ordered[0].id][2] + boxes[ordered[0].id][3]
        last_sum = boxes[ordered[-1].id][2] + boxes[ordered[-1].id][3]
        span = len(ordered) - 1
        for idx, c in enumerate(ordered):
            if idx in (0, span):
                continue
            _min_c, _max_c, min_r, max_r = boxes[c.id]
            desired_sum = first_sum + idx * (last_sum - first_sum) / span
            dr = round((desired_sum - (min_r + max_r)) / 2)
            dr = max(-min_r, min(doc.board.rows - 1 - max_r, dr))
            shifts[c.id] = (0, dr)

    if all(dc == 0 and dr == 0 for dc, dr in shifts.values()):
        raise CommandError("nothing-to-do", "Those parts are already lined up.")

    placements = tuple(
        ComponentPlacement(
            id=c.id,
            anchor=HoleCoord(c.anchor.col + shifts[c.id][0], c.anchor.row + shifts[c.id][1]),
        )
        for c in parts
    )
    return MoveComponentsPayload(placements=placements, label=_BOARD_ALIGN_LABELS[mode])


class _RotateComponents:
    type = "component.rotateMany"

    def apply(
        self, doc: PerfDocument, p: RotateComponentsPayload, ctx: CommandContext
    ) -> PerfDocument:
        return _each_component(doc, p.rotations, rotate_component, ctx, self.type)

    def describe(self, p: RotateComponentsPayload, doc: PerfDocument) -> str:
        return p.label or f"Rotate {count_noun(len(p.rotations), 'component')}"


class _MirrorComponents:
    type = "component.mirrorMany"

    def apply(
        self, doc: PerfDocument, p: MirrorComponentsPayload, ctx: CommandContext
    ) -> PerfDocument:
        return _each_component(doc, p.mirrors, mirror_component, ctx, self.type)

    def describe(self, p: MirrorComponentsPayload, doc: PerfDocument) -> str:
        return p.label or f"Mirror {count_noun(len(p.mirrors), 'component')}"


class _SetComponentSides:
    type = "component.setSideMany"

    def apply(
        self, doc: PerfDocument, p: SetComponentSidesPayload, ctx: CommandContext
    ) -> PerfDocument:
        return _each_component(doc, p.sides, set_component_side, ctx, self.type)

    def describe(self, p: SetComponentSidesPayload, doc: PerfDocument) -> str:
        return p.label or f"Move {count_noun(len(p.sides), 'component')} to another side"


class _UpdateComponents:
    type = "component.updateMany"

    def apply(
        self, doc: PerfDocument, p: UpdateComponentsPayload, ctx: CommandContext
    ) -> PerfDocument:
        return _each_component(doc, p.updates, update_component, ctx, self.type)

    def describe(self, p: UpdateComponentsPayload, doc: PerfDocument) -> str:
        return p.label or f"Update {count_noun(len(p.updates), 'component')}"


class _LockComponents:
    type = "component.lockMany"

    def apply(
        self, doc: PerfDocument, p: LockComponentsPayload, ctx: CommandContext
    ) -> PerfDocument:
        members = tuple(UpdateComponentPayload(id=i, locked=p.locked) for i in p.ids)
        return _each_component(doc, members, update_component, ctx, self.type)

    def describe(self, p: LockComponentsPayload, doc: PerfDocument) -> str:
        if p.label:
            return p.label
        if p.locked:
            return f"Lock {count_noun(len(p.ids), 'component')}"
        return f"Unlock {count_noun(len(p.ids), 'component')}"


class _DeleteComponents:
    type = "component.deleteMany"

    def apply(
        self, doc: PerfDocument, p: DeleteComponentsPayload, ctx: CommandContext
    ) -> PerfDocument:
        members = tuple(DeleteComponentPayload(id=i) for i in p.ids)
        doc = _each_component(doc, members, delete_component, ctx, self.type)
        if p.conductor_ids:
            doc = delete_conductors.apply(doc, DeleteConductorsPayload(ids=p.conductor_ids), ctx)
        return doc

    def describe(self, p: DeleteComponentsPayload, doc: PerfDocument) -> str:
        if p.label:
            return p.label
        if p.conductor_ids:
            return (
                f"Delete {count_noun(len(p.ids), 'component')} and "
                f"{count_noun(len(p.conductor_ids), 'conductor')}"
            )
        return f"Delete {count_noun(len(p.ids), 'component')}"


class _DeleteComponent:
    type = "component.delete"

    def apply(
        self, doc: PerfDocument, p: DeleteComponentPayload, ctx: CommandContext
    ) -> PerfDocument:
        existing = require_component(doc, p.id)
        if existing.locked:
            raise CommandError("component-locked", f"{existing.ref} is locked.")
        if p.from_design:
            doc = dataclasses.replace(doc, nets=_nets_without(doc, existing.ref))
        # Lead bends belong to the component; nothing else can own them, so they go
        # too. Wires and traces are deliberately left in place: they may still be
        # wanted, and silently deleting a user's routing is worse than leaving
        # something dangling for DRC and LVS to point at.
        return dataclasses.replace(
            doc,
            components=tuple(c for c in doc.components if c.id != p.id),
            conductors=tuple(
                c
                for c in doc.conductors
                if not (c.kind == "lead-bend" and c.component_id == p.id)
            ),
            # Unlike the conductors above, the sheet cell goes: it names an id nothing in
            # the document has any more, which persist would drop with a warning on the
            # next load. A component.delete removes the part from the DESIGN as well --
            # there is no schematic symbol left for the cell to be about.
            sheet=tuple(placement for placement in doc.sheet if placement.id != p.id),
            sheet_loose_wires=_loose_let_go(doc, existing.ref),
        )

    def describe(self, p: DeleteComponentPayload, doc: PerfDocument) -> str:
        c = next((x for x in doc.components if x.id == p.id), None)
        ref = c.ref if c is not None else p.id
        return f"Delete {ref}"


# ---------------------------------------------------------------------------
# Schematic parts: the design before the board
# ---------------------------------------------------------------------------
#
# THE OTHER ORDER OF WORK, AND THE ONE EVERY OTHER EDA TOOL USES. Until these existed a
# part could only enter a document by being put on the board, which made "lay out the
# circuit and then work out where it goes" impossible: you had to decide a hole for a
# resistor before you had decided the resistor. These five commands and `component.unplace`
# are the schematic half -- add a part, wire it (`net.connect` already does not care
# whether a part is on the board), and place it when the circuit is settled.
#
# Placement is a MOVE between two lists rather than a flag, for the reason set out on
# `model.SchematicPart`: everything downstream of the board reads `doc.components` and is
# right to assume every entry has a position.


class _AddPart:
    type = "part.add"

    def apply(self, doc: PerfDocument, p: AddPartPayload, ctx: CommandContext) -> PerfDocument:
        ref = p.ref.strip()
        if not ref:
            raise CommandError("empty-ref", "A part needs a reference designator.")
        assert_ref_free(doc, ref)
        id_ = p.id if p.id is not None else ctx.next_id("part")
        if any(part.id == id_ for part in circuit_parts(doc)):
            raise CommandError("duplicate-id", f'Something with id "{id_}" already exists.')
        part = SchematicPart(
            id=id_,
            ref=ref,
            value=p.value,
            footprint_id=p.footprint_id,
            pin_names=checked_pin_names(p.pin_names, ref),
            symbol=checked_part_symbol(p.symbol, ref),
            note=checked_note(p.note, ref),
            pin_roles=checked_pin_roles(p.pin_roles, ref),
        )
        return dataclasses.replace(doc, parts=(*doc.parts, part))

    def describe(self, p: AddPartPayload, doc: PerfDocument) -> str:
        value = f" {p.value}" if p.value else ""
        return f"Add {p.ref.strip()}{value} to the schematic"


class _AddParts:
    type = "part.addMany"

    def apply(self, doc: PerfDocument, p: AddPartsPayload, ctx: CommandContext) -> PerfDocument:
        if not p.parts:
            raise CommandError(
                "empty-batch",
                "part.addMany needs at least one part; an empty batch would put a no-op on "
                "the undo stack.",
            )
        for one in p.parts:
            doc = add_part.apply(doc, one, ctx)
        return doc

    def describe(self, p: AddPartsPayload, doc: PerfDocument) -> str:
        return p.label or f"Add {count_noun(len(p.parts), 'part')} to the schematic"


class _UpdatePart:
    type = "part.update"

    def apply(self, doc: PerfDocument, p: UpdatePartPayload, ctx: CommandContext) -> PerfDocument:
        existing = require_part(doc, p.id)
        ref = existing.ref if p.ref is None else p.ref.strip()
        if not ref:
            raise CommandError("empty-ref", "A part needs a reference designator.")
        if ref != existing.ref:
            assert_ref_free(doc, ref, ignoring=p.id)
        pin_names = (
            existing.pin_names if p.pin_names is None else checked_pin_names(p.pin_names, ref)
        )
        pin_roles = (
            existing.pin_roles if p.pin_roles is None else checked_pin_roles(p.pin_roles, ref)
        )
        symbol = (
            existing.symbol if isinstance(p.symbol, _Keep) else checked_part_symbol(p.symbol, ref)
        )
        note = existing.note if p.note is None else checked_note(p.note, ref)
        nets = rename_in_nets(doc, existing.ref, ref)
        parts = tuple(
            dataclasses.replace(
                part,
                ref=ref,
                value=p.value if p.value is not None else part.value,
                footprint_id=(
                    p.footprint_id if p.footprint_id is not None else part.footprint_id
                ),
                pin_names=pin_names,
                symbol=symbol,
                note=note,
                pin_roles=pin_roles,
            )
            if part.id == p.id
            else part
            for part in doc.parts
        )
        sheet_wires, sheet_ports, sheet_loose = renamed_on_sheet(doc, existing.ref, ref)
        return dataclasses.replace(
            doc,
            parts=parts,
            nets=nets,
            sheet_wires=sheet_wires,
            sheet_ports=sheet_ports,
            sheet_loose_wires=sheet_loose,
        )

    def describe(self, p: UpdatePartPayload, doc: PerfDocument) -> str:
        part = next((x for x in doc.parts if x.id == p.id), None)
        return f"Update {part.ref if part is not None else p.id}"


class _RefreshParts:
    """Update placed components and/or unplaced schematic parts in one undo step."""

    type = "part.refreshMany"

    def apply(
        self, doc: PerfDocument, p: RefreshPartsPayload, ctx: CommandContext
    ) -> PerfDocument:
        if not p.components and not p.parts:
            raise CommandError(
                "nothing-to-do",
                "part.refreshMany needs at least one part; an empty batch would put a no-op "
                "on the undo stack.",
            )
        seen: set[ComponentId] = set()
        for member in p.components:
            if member.id in seen:
                raise CommandError(
                    "duplicate-component",
                    f'Part "{member.id}" appears twice in one part.refreshMany.',
                )
            seen.add(member.id)
        for part_member in p.parts:
            if part_member.id in seen:
                raise CommandError(
                    "duplicate-component",
                    f'Part "{part_member.id}" appears twice in one part.refreshMany.',
                )
            seen.add(part_member.id)

        for comp_upd in p.components:
            owner = next(
                (
                    bid
                    for bid in board_ids(doc)
                    if any(c.id == comp_upd.id for c in board_document(doc, bid).components)
                ),
                None,
            )
            if owner is None:
                raise CommandError(
                    "unknown-component", f'No component with id "{comp_upd.id}".'
                )
            if owner == FIRST_BOARD:
                doc = update_component.apply(doc, comp_upd, ctx)
            else:
                updated_board = update_component.apply(board_document(doc, owner), comp_upd, ctx)
                doc = merge_board(doc, owner, updated_board)
        for part_upd in p.parts:
            doc = update_part.apply(doc, part_upd, ctx)
        return doc

    def describe(self, p: RefreshPartsPayload, doc: PerfDocument) -> str:
        total = len(p.components) + len(p.parts)
        return p.label or f"Update {count_noun(total, 'part')}"


def _is_spoken_of(doc: PerfDocument, net: Net) -> bool:
    """Whether a net with no pins left still means something: somebody said what it carries,
    a port on the sheet names it, or copper on a board was laid for it."""
    if net.current_a is not None or net.voltage_v is not None or net.preferred_side is not None:
        return True
    name = net.name.strip().upper()
    if any(port.name.strip().upper() == name for port in doc.sheet_ports):
        return True
    return any(
        conductor.net_id == net.id
        for copper in (doc.conductors, *(board.conductors for board in doc.boards))
        for conductor in copper
    )


class _DeleteParts:
    """Several parts out of the design in one step, all or nothing: one Delete on the sheet
    is one undo, however many symbols were selected."""

    type = "part.deleteMany"

    def apply(self, doc: PerfDocument, p: DeletePartsPayload, ctx: CommandContext) -> PerfDocument:
        if not p.ids:
            raise CommandError("nothing-to-do", "part.deleteMany needs at least one part.")
        if len(set(p.ids)) != len(p.ids):
            raise CommandError(
                "duplicate-component", "A part appears twice in one part.deleteMany."
            )
        for id_ in p.ids:
            doc = delete_part.apply(doc, DeletePartPayload(id=id_), ctx)
        return doc

    def describe(self, p: DeletePartsPayload, doc: PerfDocument) -> str:
        if len(p.ids) == 1:
            return delete_part.describe(DeletePartPayload(id=p.ids[0]), doc)
        return f"Delete {count_noun(len(p.ids), 'part')} from the schematic"


def _loose_let_go(doc: PerfDocument, ref: str) -> tuple[LooseWire, ...]:
    """The loose wires with nothing at the end that was on ``ref``, which is going, or on a wire
    to it. They stay on the sheet and are drawn as free, as they were anyway; but one that still
    named the pin put a part that is gone on a net when it was continued, and took hold of the
    next part to be given the name."""
    return tuple(
        dataclasses.replace(wire, pin=None, on=None)
        if ref in {node.component_ref for node in (wire.pin, *(wire.on or ())) if node is not None}
        else wire
        for wire in doc.sheet_loose_wires
    )


def _nets_without(doc: PerfDocument, ref: str) -> tuple[Net, ...]:
    nets: list[Net] = []
    for net in doc.nets:
        left = tuple(n for n in net.nodes if n.component_ref != ref)
        if len(left) == len(net.nodes):
            nets.append(net)
        elif left or _is_spoken_of(doc, net):
            nets.append(dataclasses.replace(net, nodes=left))
    return tuple(nets)


class _DeletePart:
    type = "part.delete"

    def apply(self, doc: PerfDocument, p: DeletePartPayload, ctx: CommandContext) -> PerfDocument:
        existing = require_part(doc, p.id)
        # ITS CONNECTIONS GO WITH IT, and this is the one place that differs from
        # `component.delete` on purpose. Deleting a component takes it OFF THE BOARD; the
        # schematic still asks for it, and LVS is right to report the gap. Deleting a
        # schematic part means the design does not have it, so a net still naming its pins
        # would be asking for a part nothing in the document has ever heard of. And a net
        # whose last pin this was goes too, unless something else still speaks of it: every
        # part of a sheet deleted left its nets behind, each reported as a net with no pins.
        return dataclasses.replace(
            doc,
            parts=tuple(part for part in doc.parts if part.id != p.id),
            nets=_nets_without(doc, existing.ref),
            # And its cell on the sheet, which is the only thing that could still name it.
            # persist drops such an entry with a warning on load; leaving one here would
            # mean a document this application itself wrote loaded with a complaint.
            sheet=tuple(placement for placement in doc.sheet if placement.id != p.id),
            sheet_loose_wires=_loose_let_go(doc, existing.ref),
        )

    def describe(self, p: DeletePartPayload, doc: PerfDocument) -> str:
        part = next((x for x in doc.parts if x.id == p.id), None)
        if part is None:
            return f"Delete {p.id}"
        wired = sum(
            1 for net in doc.nets for node in net.nodes if node.component_ref == part.ref
        )
        if wired:
            return f"Delete {part.ref} and its {count_noun(wired, 'connection')}"
        return f"Delete {part.ref}"


def _placed_from(part: SchematicPart, spec: PartPlacement, doc: PerfDocument) -> ComponentInstance:
    assert_hole_on_board(spec.anchor, doc.board, f"Pin 1 of {part.ref} at")
    rotation: Rotation = spec.rotation if spec.rotation is not None else 0
    assert_rotation(rotation)
    # The SAME id, deliberately. Nothing outside this document refers to it, but the
    # journal and the undo history do, and a part that changed identity when it was
    # placed would make a replayed journal describe two different things.
    side, mirrored = checked_side(spec.side, spec.mirrored, doc.board, part.ref)
    return ComponentInstance(
        id=part.id,
        ref=part.ref,
        value=part.value,
        footprint_id=part.footprint_id,
        anchor=spec.anchor,
        rotation=rotation,
        mirrored=mirrored,
        side=side,
        locked=False,
        # What the part says about itself goes with it. It is the same part on the board
        # as on the sheet, and a placement that dropped its pinout would turn a MOSFET
        # back into a box the moment it was put down.
        pin_names=part.pin_names,
        symbol=part.symbol,
        note=part.note,
        pin_roles=part.pin_roles,
    )


class _PlaceParts:
    type = "part.place"

    def apply(self, doc: PerfDocument, p: PlacePartsPayload, ctx: CommandContext) -> PerfDocument:
        if not p.placements:
            raise CommandError(
                "nothing-to-place",
                "part.place needs at least one part; an empty batch would put a no-op on "
                "the undo stack.",
            )
        seen: set[ComponentId] = set()
        placed: list[ComponentInstance] = []
        for spec in p.placements:
            if spec.id in seen:
                raise CommandError("duplicate-id", f'Part "{spec.id}" is placed twice in one batch.')
            seen.add(spec.id)
            placed.append(_placed_from(require_part(doc, spec.id), spec, doc))
        return dataclasses.replace(
            doc,
            components=doc.components + tuple(placed),
            parts=tuple(part for part in doc.parts if part.id not in seen),
        )

    def describe(self, p: PlacePartsPayload, doc: PerfDocument) -> str:
        if p.label:
            return p.label
        by_id = {part.id: part for part in doc.parts}
        if len(p.placements) == 1:
            spec = p.placements[0]
            part = by_id.get(spec.id)
            return f"Place {part.ref if part is not None else spec.id} at {format_hole(spec.anchor, doc.board)}"
        return f"Place {count_noun(len(p.placements), 'part')} on the board"


class _UnplaceComponent:
    type = "component.unplace"

    def apply(
        self, doc: PerfDocument, p: UnplaceComponentPayload, ctx: CommandContext
    ) -> PerfDocument:
        existing = require_component(doc, p.id)
        if existing.locked:
            raise CommandError("component-locked", f"{existing.ref} is locked.")
        # Its lead bends go, exactly as they do on `component.delete`: a lead bend is a
        # length of the part's own leg, and the part is no longer on the board. Wires and
        # traces stay, because they may still be wanted and silently deleting somebody's
        # routing is worse than leaving something for DRC and LVS to point at. THE NETS
        # ARE UNTOUCHED -- that is the whole difference from deleting it.
        return dataclasses.replace(
            doc,
            components=tuple(c for c in doc.components if c.id != p.id),
            conductors=tuple(
                c
                for c in doc.conductors
                if not (c.kind == "lead-bend" and c.component_id == p.id)
            ),
            parts=(*doc.parts, part_of(existing)),
        )

    def describe(self, p: UnplaceComponentPayload, doc: PerfDocument) -> str:
        c = next((x for x in doc.components if x.id == p.id), None)
        return f"Take {c.ref if c is not None else p.id} off the board"


# ---------------------------------------------------------------------------
# Conductor commands
# ---------------------------------------------------------------------------


def _prepare_conductor(
    doc: PerfDocument,
    spec: NewConductor,
    id_: ConductorId,
    taken_ids: set[ConductorId],
) -> Conductor:
    """Validate one new-conductor spec against the document and give it its id.

    Shared by ``conductor.add`` and ``conductor.addMany`` so a batch cannot drift into a
    weaker set of checks than a single add -- the batch exists to save undo entries, not
    to skip validation. ``taken_ids`` accumulates across a batch, which is what catches a
    caller supplying the same id twice within one payload.
    """
    assert_valid_path(spec.path, spec.kind, doc, spec.side)

    if isinstance(spec, NewLeadBendConductor):
        require_component(doc, spec.component_id)
    if spec.kind in ("solder-trace", "solder-trace-wired"):
        if spec.side not in ("top", "bottom"):
            raise CommandError(
                "invalid-side", f'A solder trace is on the "top" or the "bottom"; got "{spec.side}".'
            )
        if spec.side == "top" and not has_component_side_copper(doc.board):
            # Refused, not reported: a board loaded with one is DRC's (no-copper-on-face),
            # but laying solder where there is no pad to hold it is not a design at all.
            raise CommandError(
                "no-copper-on-face",
                "This board has no pads on the component side, so solder can only be laid "
                "underneath.",
            )

    if id_ in taken_ids:
        raise CommandError("duplicate-id", f'A conductor with id "{id_}" already exists.')
    taken_ids.add(id_)

    return _finalize_conductor(spec, id_)


def _existing_conductor_ids(doc: PerfDocument) -> set[ConductorId]:
    return {c.id for c in doc.conductors}


class _AddConductor:
    type = "conductor.add"

    def apply(self, doc: PerfDocument, p: AddConductorPayload, ctx: CommandContext) -> PerfDocument:
        id_ = p.id if p.id is not None else ctx.next_id("cond")
        conductor = _prepare_conductor(doc, p.conductor, id_, _existing_conductor_ids(doc))
        return dataclasses.replace(doc, conductors=(*doc.conductors, conductor))

    def describe(self, p: AddConductorPayload, doc: PerfDocument) -> str:
        path = p.conductor.path
        span = f" {format_hole(path[0], doc.board)} to {format_hole(path[-1], doc.board)}" if path else ""
        return f"Add {CONDUCTOR_WORDS.get(p.conductor.kind, p.conductor.kind)}{span}"


class _AddConductors:
    type = "conductor.addMany"

    def apply(
        self, doc: PerfDocument, p: AddConductorsPayload, ctx: CommandContext
    ) -> PerfDocument:
        if not p.conductors:
            raise CommandError(
                "nothing-to-add",
                "conductor.addMany needs at least one conductor; an empty batch would "
                "put a no-op on the undo stack.",
            )
        if p.ids is not None and len(p.ids) != len(p.conductors):
            raise CommandError(
                "id-count-mismatch",
                f"Got {len(p.ids)} id(s) for {len(p.conductors)} conductor(s).",
            )

        taken = _existing_conductor_ids(doc)
        prepared: list[Conductor] = []
        for index, spec in enumerate(p.conductors):
            id_ = p.ids[index] if p.ids is not None else ctx.next_id("cond")
            prepared.append(_prepare_conductor(doc, spec, id_, taken))

        # All-or-nothing: every spec is validated above before the document changes, so a
        # bad member raises out of the loop and the caller's document is untouched.
        return dataclasses.replace(doc, conductors=doc.conductors + tuple(prepared))

    def describe(self, p: AddConductorsPayload, doc: PerfDocument) -> str:
        if p.label:
            return p.label
        return f"Add {count_noun(len(p.conductors), 'conductor')}"


class _SetConductorPath:
    type = "conductor.setPath"

    def apply(
        self, doc: PerfDocument, p: SetConductorPathPayload, ctx: CommandContext
    ) -> PerfDocument:
        existing = require_conductor(doc, p.id)
        assert_valid_path(p.path, existing.kind, doc, existing.side)
        conductors = tuple(
            dataclasses.replace(c, path=p.path) if c.id == p.id else c for c in doc.conductors
        )
        return dataclasses.replace(doc, conductors=conductors)

    def describe(self, p: SetConductorPathPayload, doc: PerfDocument) -> str:
        # By its kind and the new path's ends, as Add names it: "Reroute conductor cond-8"
        # was an id no person had seen, and an agent that reshapes one has just passed it.
        c = next((x for x in doc.conductors if x.id == p.id), None)
        if c is None or len(p.path) < 2:
            return f"Reroute conductor {p.id}"
        # The kind in words, as the guide says it: "Reshape bare-wire I12 to G14" read as an id.
        return (
            f"Reshape {CONDUCTOR_WORDS.get(c.kind, c.kind)} {format_hole(p.path[0], doc.board)} "
            f"to {format_hole(p.path[-1], doc.board)}"
        )


class _DeleteConductor:
    type = "conductor.delete"

    def apply(
        self, doc: PerfDocument, p: DeleteConductorPayload, ctx: CommandContext
    ) -> PerfDocument:
        require_conductor(doc, p.id)  # Raises if it does not exist.
        return dataclasses.replace(
            doc, conductors=tuple(c for c in doc.conductors if c.id != p.id)
        )

    def describe(self, p: DeleteConductorPayload, doc: PerfDocument) -> str:
        c = next((x for x in doc.conductors if x.id == p.id), None)
        if c is None or len(c.path) < 2:
            return f"Delete {CONDUCTOR_WORDS.get(c.kind, c.kind) if c is not None else 'conductor'} {p.id}"
        # By its ends, as Add names it, rather than an id no person had seen.
        return (
            f"Delete {CONDUCTOR_WORDS.get(c.kind, c.kind)} {format_hole(c.path[0], doc.board)} "
            f"to {format_hole(c.path[-1], doc.board)}"
        )


class _DeleteConductors:
    type = "conductor.deleteMany"

    def apply(
        self, doc: PerfDocument, p: DeleteConductorsPayload, ctx: CommandContext
    ) -> PerfDocument:
        if not p.ids:
            raise CommandError(
                "nothing-to-delete",
                "conductor.deleteMany needs at least one id; an empty batch would put a no-op "
                "on the undo stack.",
            )
        present = {c.id for c in doc.conductors}
        missing = [id_ for id_ in p.ids if id_ not in present]
        if missing:
            # All or nothing, like the batch add: a partly-applied cleanup leaves the user
            # unable to tell what was removed.
            raise CommandError(
                "conductor-not-found", f"No conductor with id(s) {', '.join(sorted(missing))}."
            )
        doomed = set(p.ids)
        return dataclasses.replace(
            doc, conductors=tuple(c for c in doc.conductors if c.id not in doomed)
        )

    def describe(self, p: DeleteConductorsPayload, doc: PerfDocument) -> str:
        if p.label:
            return p.label
        return f"Delete {count_noun(len(p.ids), 'conductor')}"


class _ReplaceConductors:
    type = "conductor.replace"

    def apply(
        self, doc: PerfDocument, p: ReplaceConductorsPayload, ctx: CommandContext
    ) -> PerfDocument:
        if not p.remove_ids and not p.conductors:
            raise CommandError(
                "nothing-to-do",
                "conductor.replace needs something to remove or something to add.",
            )
        if p.ids is not None and len(p.ids) != len(p.conductors):
            raise CommandError(
                "id-count-mismatch",
                f"Got {len(p.ids)} id(s) for {len(p.conductors)} conductor(s).",
            )

        present = {c.id for c in doc.conductors}
        missing = [id_ for id_ in p.remove_ids if id_ not in present]
        if missing:
            raise CommandError(
                "conductor-not-found", f"No conductor with id(s) {', '.join(sorted(missing))}."
            )

        doomed = set(p.remove_ids)
        kept = tuple(c for c in doc.conductors if c.id not in doomed)

        # Validated against the document AFTER the removals, which is the board the new
        # conductors will actually live on -- and which is the point of doing both in one
        # command rather than two.
        reduced = dataclasses.replace(doc, conductors=kept)
        taken = {c.id for c in kept}
        prepared: list[Conductor] = []
        for index, spec in enumerate(p.conductors):
            id_ = p.ids[index] if p.ids is not None else ctx.next_id("cond")
            prepared.append(_prepare_conductor(reduced, spec, id_, taken))

        return dataclasses.replace(doc, conductors=kept + tuple(prepared))

    def describe(self, p: ReplaceConductorsPayload, doc: PerfDocument) -> str:
        if p.label:
            return p.label
        return f"Replace {count_noun(len(p.remove_ids), 'conductor')} with {len(p.conductors)}"


class _Rearrange:
    type = "component.rearrange"

    def apply(self, doc: PerfDocument, p: RearrangePayload, ctx: CommandContext) -> PerfDocument:
        # Each half through its own command, so a part moved here is refused for exactly
        # what component.moveMany refuses it for -- a locked one refuses the whole group and
        # names itself -- and the copper is checked against the board the parts were MOVED
        # to, which is the board it will be soldered on. Either raising leaves the document
        # untouched: nothing is returned until both have run.
        moved = move_components.apply(doc, MoveComponentsPayload(placements=p.placements), ctx)
        if not p.remove_ids and not p.conductors:
            return moved
        return replace_conductors.apply(
            moved,
            ReplaceConductorsPayload(remove_ids=p.remove_ids, conductors=p.conductors, ids=p.ids),
            ctx,
        )

    def describe(self, p: RearrangePayload, doc: PerfDocument) -> str:
        if p.label:
            return p.label
        return f"Rearrange {count_noun(len(p.placements), 'part')} and rewire"


# ---------------------------------------------------------------------------
# Board, netlist and cuts
# ---------------------------------------------------------------------------


class _SetBoard:
    type = "board.set"

    def apply(self, doc: PerfDocument, p: SetBoardPayload, ctx: CommandContext) -> PerfDocument:
        b = p.board
        if not _is_plain_int(b.cols) or not _is_plain_int(b.rows):
            raise CommandError("invalid-board", "Board must have at least 1 column and 1 row.")
        if (problem := board_size_problem(b.cols, b.rows)) is not None:
            raise CommandError("invalid-board", problem)
        if not (b.pitch > 0) or not (b.pad_diameter > 0) or not (b.drill_diameter > 0):
            raise CommandError(
                "invalid-board", "Pitch and pad/drill diameters must be positive."
            )
        if b.drill_diameter >= b.pad_diameter:
            raise CommandError("invalid-board", "Drill diameter must be smaller than the pad.")
        if b.pad_shape == "oblong" and (b.pad_length is None or b.pad_length <= b.pad_diameter):
            raise CommandError(
                "invalid-board",
                f"An oblong pad needs a pad length longer than its {b.pad_diameter} mm width; "
                f"got {b.pad_length}. A pad that is as long as it is wide is a round pad.",
            )
        if b.border_x_mm < 0 or b.border_y_mm < 0:
            raise CommandError("invalid-board", "A board border cannot be negative.")
        if b.mask is not None and b.mask not in get_args(BoardMask):
            raise CommandError(
                "invalid-board",
                f"{b.mask!r} is not a solder mask. Use one of: {', '.join(get_args(BoardMask))}.",
            )
        if b.finish is not None and b.finish not in get_args(BoardFinish):
            raise CommandError(
                "invalid-board",
                f"{b.finish!r} is not a pad finish. Use one of: "
                f"{', '.join(get_args(BoardFinish))}.",
            )
        if b.labels is not None and b.labels.row_digits < 1:
            raise CommandError(
                "invalid-board", "A printed row label cannot be narrower than one digit."
            )
        if b.labels is not None and (problem := legend_problem(b.labels)) is not None:
            raise CommandError("invalid-board", problem)
        if (problem := board_labels_problem(b)) is not None:
            raise CommandError("invalid-board", problem)
        if (problem := board_text_problem(b)) is not None:
            raise CommandError("invalid-board", problem)
        if (problem := board_problem(b)) is not None:
            raise CommandError("invalid-board", problem)
        if is_breadboard(b) and doc.mounting_holes:
            refuse_on_breadboard(b, "mounting holes; remove them first")
        if has_breadboard_pattern(b) and doc.edge_connectors:
            refuse_edge_connectors(b, "edge connectors; remove them first")

        # Shrinking the board could strand parts outside it. Refuse rather than
        # silently dropping the user's work, and name EVERY offender: naming the first
        # meant one refusal per part, each discovered only after the previous one had
        # been moved.
        stranded_components = [c for c in doc.components if not is_inside_board(c.anchor, b)]
        if stranded_components:
            listed = ", ".join(
                f"{c.ref} at {format_hole(c.anchor, doc.board)}" for c in stranded_components[:8]
            )
            more = f" and {len(stranded_components) - 8} more" if len(stranded_components) > 8 else ""
            raise CommandError(
                "would-strand-component",
                f"{listed}{more} would fall outside a {b.cols}x{b.rows} board.",
            )
        for cond in doc.conductors:
            # A hole off the old grid is a finger (or already off the board), and whether
            # the new board keeps it is _assert_rails_stand's to say, afterwards.
            stranded = next(
                (h for h in cond.path if is_inside_board(h, doc.board) and not is_inside_board(h, b)),
                None,
            )
            if stranded is not None:
                raise CommandError(
                    "would-strand-conductor",
                    f"Conductor {cond.id} passes through {format_hole(stranded, doc.board)}, "
                    f"outside a {b.cols}x{b.rows} board.",
                )
        for cut in doc.cuts:
            # A cut off the board is not harmless: it survives the shrink unseen and, if
            # the board is grown again, breaks a strip nobody remembers cutting.
            if not is_inside_board(cut.at, b):
                raise CommandError(
                    "would-strand-cut",
                    f"The track cut at {format_hole(cut.at, doc.board)} would fall outside a "
                    f"{b.cols}x{b.rows} board.",
                )
        for board_note in doc.board_notes:
            # Its hole, and -- a narrower border is enough -- its centre.
            if not is_inside_board(board_note.at, b) or not _label_on_substrate(
                board_note.at, board_note.offset_x_mm, board_note.offset_y_mm, b
            ):
                raise CommandError(
                    "would-strand-label",
                    f"The label \u201c{board_note.text}\u201d at {format_hole(board_note.at, doc.board)} "
                    f"would fall outside a {b.cols}x{b.rows} board.",
                )
        for mount in doc.mounting_holes:
            if not is_inside_board(mount.at, b):
                raise CommandError(
                    "would-strand-mounting-hole",
                    f"Mounting hole {mount.id} at {format_hole(mount.at, doc.board)} would fall outside a "
                    f"{b.cols}x{b.rows} board.",
                )
        for connector in doc.edge_connectors:
            # Checked against the NEW board, so a run that would hang off the shortened
            # edge -- or that is no longer against an edge at all -- is caught here rather
            # than silently drawing half a connector.
            last = connector.start + max(0, connector.count) - 1
            limit = b.cols if connector.edge in ("top", "bottom") else b.rows
            if last >= limit:
                raise CommandError(
                    "would-strand-edge-connector",
                    f"Edge connector {connector.id} runs to index {last} along the "
                    f"{connector.edge} edge, past the {limit} available on a {b.cols}x{b.rows} "
                    f"board.",
                )
            if connector.finger_width >= b.pitch:
                raise CommandError(
                    "would-merge-edge-connector",
                    f"Edge connector {connector.id} has {connector.finger_width} mm fingers, "
                    f"which at a {b.pitch} mm pitch would touch each other.",
                )
            # An outside strip lives in the border, so a border taken away -- a thinner
            # one, or a bigger pad -- takes the strip with it. Refused here rather than
            # drawn as a finger no longer than nothing.
            if connector.outside and (
                outside_finger_room_mm(b, connector.edge, connector.inset_mm)
                < OUTSIDE_FINGER_MIN_MM
            ):
                raise CommandError(
                    "would-strand-edge-connector",
                    f"Edge connector {connector.id} stands in the {connector.edge} border, "
                    f"which on this board leaves no room for it beside the outermost pads.",
                )

        return dataclasses.replace(doc, board=b)

    def describe(self, p: SetBoardPayload, doc: PerfDocument) -> str:
        return f"Set board to {p.board.cols}x{p.board.rows} {p.board.material}"


class _ApplyBoardPreset:
    """Replace the board and the features that belong to it, all or nothing.

    Reuses ``board.set``'s own validation for the board itself -- the stranding checks
    matter more here than anywhere, since a preset can shrink the grid by a lot -- and
    then swaps the mechanical features wholesale rather than merging. Merging is the wrong
    idea: the fingers and corner holes of the board being replaced belong to that board.
    A part the user placed is NOT touched, which is why the stranding checks still run.
    """

    type = "board.applyPreset"

    def apply(
        self, doc: PerfDocument, p: ApplyBoardPresetPayload, ctx: CommandContext
    ) -> PerfDocument:
        if p.take_up:
            doc = _without(doc, left_off_board(doc, p))
        # Validated against the new board with the OLD features cleared, so a run of
        # fingers along the previous board's longer edge cannot fail a resize it has no
        # part in.
        stripped = dataclasses.replace(doc, edge_connectors=(), mounting_holes=())
        resized = _SetBoard().apply(stripped, SetBoardPayload(board=p.board), ctx)

        if p.edge_connectors:
            refuse_edge_connectors(p.board)
        if p.mounting_holes:
            refuse_on_breadboard(p.board, "mounting holes")
        seen: set[str] = set()
        for connector in p.edge_connectors:
            if connector.id in seen:
                raise CommandError("duplicate-id", f'Duplicate edge connector id "{connector.id}".')
            seen.add(connector.id)
            if connector.shape not in get_args(FingerShape):
                raise CommandError(
                    "invalid-edge-connector",
                    f"{connector.shape!r} is not a finger shape. Use one of: "
                    f"{', '.join(get_args(FingerShape))}.",
                )
            # What edge-connector.add and board.set refuse: a strip in a border with no
            # room for it.
            if connector.outside and (
                outside_finger_room_mm(p.board, connector.edge, connector.inset_mm)
                < OUTSIDE_FINGER_MIN_MM
            ):
                raise CommandError(
                    "invalid-edge-connector",
                    f"Edge connector {connector.id} stands in the {connector.edge} border, "
                    f"which on this board leaves no room for it beside the outermost pads.",
                )
        seen.clear()
        for mount in p.mounting_holes:
            if mount.id in seen:
                raise CommandError("duplicate-id", f'Duplicate mounting hole id "{mount.id}".')
            seen.add(mount.id)
            assert_hole_on_board(mount.at, p.board, "Mounting hole")

        return dataclasses.replace(
            resized, edge_connectors=tuple(p.edge_connectors), mounting_holes=tuple(p.mounting_holes)
        )

    def describe(self, p: ApplyBoardPresetPayload, doc: PerfDocument) -> str:
        if p.label:
            return p.label
        return f"Use a {p.board.cols}x{p.board.rows} {p.board.material} board"


@dataclass(frozen=True, slots=True)
class PinJoin:
    """What joining two pins would mean for the document as it stands.

    ONE FACT, TWO CONSUMERS, the shape this codebase uses everywhere. The board joins pins
    by clicking two pads, the sheet joins them by clicking or dragging between two symbol
    pins, and ``sheet.wire`` joins them as half of drawing a line -- and the three must not
    be able to disagree about the cases that are not "make a net": one pin already on a
    net, both on the same net, and both on DIFFERENT nets, which nothing does automatically
    because merging two nets is a decision about the circuit.

    The message is the CALLER's to write. This is an engine module and the refusals are
    read by people, in their own language.

    WHAT A NEW NET IS CALLED is decided here too, for the same reason: a pin called GND
    joined to anything makes a net called GND, of the ground class, by either door. It was
    "N6", a signal, so the sheet drew no rail glyph, the guide wired it in no colour and the
    router laid no ground first -- for a circuit drawn the obvious way, pin to pin.
    """

    kind: Literal["same-net", "two-nets", "extend", "create"]
    #: The net to extend, for "extend"; the two nets, for "two-nets"; the shared net, for
    #: "same-net". Empty for "create".
    net_a: Net | None = None
    net_b: Net | None = None
    #: The pins to attach to ``net_a``, for "extend": the one not on it yet -- or both,
    #: when a supply pin's name is the name of a net neither is on.
    nodes: tuple[NetNode, ...] = ()
    #: What the net is called and its class: the new net's, for "create"; for "extend", the
    #: name an automatically named net takes from a supply pin joining it, or None.
    name: str | None = None
    net_class: NetClass = "signal"


#: The names ``next_net_name`` hands out: a placeholder somebody may still rename, and the
#: only kind a supply pin joining the net renames for them.
_AUTOMATIC_NET_NAME = re.compile(r"N\d+")


def _supply_names(doc: PerfDocument, nodes: Sequence[NetNode]) -> dict[str, str]:
    """The supply names these pins declare, upper case to as written (``model.supply_kind``).

    Declared names only, and that is the whole answer rather than a shortcut: no footprint
    in the registry names a supply pin (they say A, K, + and -), so a pin is a supply here
    exactly when ``pin_name_of`` would say so -- and a command has no footprint lookup.

    A pin that GIVES a voltage and is called by it, a Nano's +5V or an ESP32's 3V3, is what its
    net is called, whatever the part on the other end calls its own supply: the net was called N1
    and was a signal, or VCC, and nothing that asks what a net carries had an answer.
    """
    owners = {part.ref: part for part in doc.parts} | {c.ref: c for c in every_component(doc)}
    found: dict[str, str] = {}
    given: dict[str, str] = {}
    for node in nodes:
        owner = owners.get(node.component_ref)
        name = declared_pin_name(owner, node.pin) if owner is not None else None
        if owner is None or name is None:
            continue
        if _gives_usb_volts(owner, name) and not any(
                _may_bring_power(owners.get(other.component_ref)) for other in nodes if other.component_ref != owner.ref):
            given.setdefault("5V", "5V")
        elif supply_net_class(name) is not None:
            found.setdefault(name.strip().upper(), name.strip())
        elif dict(owner.pin_roles).get(node.pin) == "power-out" and _drawn_net_class(name) == "power":
            given.setdefault(name.strip().upper(), name.strip())
    if not given:
        return found
    # A battery on the pin is what the net is called by, as it is on a pin that has no voltage.
    if not found and _lone_supply_name(doc, nodes) is not None:
        return {}
    return given | {key: name for key, name in found.items() if supply_net_class(name) != "power"}


def _gives_usb_volts(owner: ComponentInstance | SchematicPart, name: str) -> bool:
    known = catalog_part_of(owner.footprint_id, owner.value)
    return known is not None and USB_5V.get(known.id) == name.strip().upper()


def _may_bring_power(part: ComponentInstance | SchematicPart | None) -> bool:
    """A battery, a jack, or a connector nobody has said the use of: on a pin that is a way in as well,
    it is what gives."""
    return part is None or {name for _pin, name in part.pin_names} == {"+", "-"} or (
        not part.pin_names and part.footprint_id.startswith(("hdr-", "screw-terminal-", "wire-")))


def _drawn_net_class(name: str) -> NetClass:
    """The class of a net a wire from a pin called ``name`` makes."""
    return supply_net_class(name) or infer_net_class(name)


def _lone_supply_name(doc: PerfDocument, nodes: Sequence[NetNode]) -> str | None:
    """What a net at one end of the one thing that powers a circuit is called: V+ at its +,
    GND at its - on a circuit that has no ground yet, or None.

    A battery's or a jack's pins are called + and -, which name no net by themselves: a motor
    driver with no chip on it had its ground called N3 and its supply N1, two signals, so the
    sheet drew no rails, a breadboard's own were left empty and the battery's wire was not
    red. With a second supply there is no telling -- two cells in series meet - to + -- and a
    ground already there may be another one on purpose, so neither is guessed at.
    """
    owners: list[ComponentInstance | SchematicPart] = [*doc.parts, *every_component(doc)]
    powering = [
        part
        for part in owners
        if {name for _pin, name in part.pin_names} == {"+", "-"}
        and (part.symbol in ("battery", "jack") or part.value.strip().upper() == "DC IN")
    ]
    if len(powering) != 1:
        return None
    source = powering[0]
    ends = {declared_pin_name(source, n.pin) for n in nodes if n.component_ref == source.ref}
    if ends == {"+"} and _net_called(doc, "V+") is None:
        return "V+"
    grounded = any(net.net_class == "ground" for net in doc.nets)
    if ends == {"-"} and not grounded and _net_called(doc, "GND") is None:
        return "GND"
    return None


def _joined(net: Net, plan: PinJoin) -> Net:
    """``net`` with an "extend" plan's pins on it, and the name it takes, if it takes one."""
    joined = dataclasses.replace(net, nodes=(*net.nodes, *plan.nodes))
    if plan.name is not None:
        joined = dataclasses.replace(joined, name=plan.name, net_class=plan.net_class)
    return joined


def _net_called(doc: PerfDocument, name: str) -> Net | None:
    upper = name.upper()
    return next((net for net in doc.nets if net.name.strip().upper() == upper), None)


def plan_pin_join(doc: PerfDocument, a: NetNode, b: NetNode) -> PinJoin:
    """What ought to happen if these two pins are joined. Decides nothing about wording.

    A net and its name are one thing here, so a supply pin never makes a second one: a pin
    called GND joins the net called GND if there is one (both pins, when neither is on a
    net yet), and otherwise the new net is called GND. An automatically named net ("N3")
    that a supply pin joins takes the pin's name, unless something else is called that.
    The two ends of a circuit's only supply are V+ and GND (``_lone_supply_name``).
    Two different supplies on one join -- VCC to GND -- name nothing: that is a short to
    be seen, not a net to be named after one end of it.
    """
    net_a = next((n for n in doc.nets if a in n.nodes), None)
    net_b = next((n for n in doc.nets if b in n.nodes), None)
    if net_a is not None and net_b is not None:
        if net_a.id == net_b.id:
            return PinJoin(kind="same-net", net_a=net_a, net_b=net_b)
        return PinJoin(kind="two-nets", net_a=net_a, net_b=net_b)
    if net_a is not None or net_b is not None:
        net = net_a if net_a is not None else net_b
        node = b if net_a is not None else a
        assert net is not None
        supplies = _supply_names(doc, (*net.nodes, node))
        if not supplies and (end := _lone_supply_name(doc, (*net.nodes, node))) is not None:
            supplies = {end: end}
        if (
            len(supplies) == 1
            and _AUTOMATIC_NET_NAME.fullmatch(net.name.strip())
            and net.net_class == "signal"
        ):
            name = next(iter(supplies.values()))
            if _net_called(doc, name) is None:
                return PinJoin(
                    kind="extend",
                    net_a=net,
                    nodes=(node,),
                    name=name,
                    net_class=_drawn_net_class(name),
                )
        return PinJoin(kind="extend", net_a=net, nodes=(node,))
    supplies = _supply_names(doc, (a, b))
    if not supplies and (end := _lone_supply_name(doc, (a, b))) is not None:
        supplies = {end: end}
    if len(supplies) == 1:
        name = next(iter(supplies.values()))
        existing = _net_called(doc, name)
        if existing is not None:
            return PinJoin(kind="extend", net_a=existing, nodes=(a, b))
        return PinJoin(kind="create", name=name, net_class=_drawn_net_class(name))
    return PinJoin(kind="create", name=next_net_name(doc))


class _MoveSymbols:
    """Put symbols in particular cells on the sheet.

    Replaces by id and keeps everything else, so moving one symbol does not disturb the
    three somebody positioned last week. A part the document does not have is refused: a
    cell for a symbol nothing draws is a line in the file that can never be seen, and the
    caller handing one over has a bug rather than a preference.

    The cell is NOT validated against the sheet's size, and deliberately: the sheet is
    derived and its size is a consequence of the layout, so there is no grid to be off the
    edge of until the drawing is built. ``schematic.py`` grows to fit what it is given.
    """

    type = "symbol.move"

    def apply(
        self, doc: PerfDocument, p: MoveSymbolsPayload, ctx: CommandContext
    ) -> PerfDocument:
        if not p.placements:
            raise CommandError(
                "empty-batch",
                "symbol.move needs at least one placement; an empty batch would put a "
                "no-op on the undo stack.",
            )
        # A symbol is the design's, whichever board its part is on.
        known = {part.id for part in circuit_parts(doc)}
        seen: set[ComponentId] = set()
        for placement in p.placements:
            if placement.id not in known:
                raise CommandError(
                    "unknown-part",
                    f'No part or component with id "{placement.id}" to put on the sheet.',
                )
            if placement.id in seen:
                raise CommandError(
                    "duplicate-id",
                    f'Symbol "{placement.id}" is placed twice in one batch.',
                )
            seen.add(placement.id)

        kept = [placement for placement in doc.sheet if placement.id not in seen]
        sheet_wires = doc.sheet_wires
        if p.wires:
            sheet_wires = _with_frozen_wires(doc, p.wires)
        sheet_loose = doc.sheet_loose_wires
        if p.loose_wires:
            known_loose = {w.id for w in doc.sheet_loose_wires}
            by_id: dict[str, LooseWire] = {}
            for lw in p.loose_wires:
                if lw.id not in known_loose:
                    raise CommandError(
                        "unknown-loose-wire",
                        f'No loose wire with id "{lw.id}" is on the sheet.',
                    )
                _check_square_path(lw.path, "A loose wire")
                by_id[lw.id] = lw
            sheet_loose = tuple(by_id.get(w.id, w) for w in doc.sheet_loose_wires)
        sheet_ports = doc.sheet_ports
        if p.ports:
            known_ports = {port.id for port in doc.sheet_ports}
            ports_by_id: dict[str, SheetPort] = {}
            for port in p.ports:
                if port.id not in known_ports:
                    raise CommandError(
                        "unknown-port",
                        f'No port with id "{port.id}" is on the sheet.',
                    )
                ports_by_id[port.id] = port
            _check_carried_ports(p.ports)
            sheet_ports = tuple(ports_by_id.get(port.id, port) for port in doc.sheet_ports)
        return dataclasses.replace(
            doc,
            sheet=tuple(kept) + tuple(p.placements),
            sheet_wires=sheet_wires,
            sheet_loose_wires=sheet_loose,
            sheet_ports=sheet_ports,
        )

    def describe(self, p: MoveSymbolsPayload, doc: PerfDocument) -> str:
        if p.label:
            return p.label
        if len(p.placements) == 1:
            # By its reference, which is what the sheet shows: "Move part-7" named a
            # symbol by an id nobody on the screen could see.
            moved = p.placements[0].id
            refs = {part.id: part.ref for part in circuit_parts(doc)}
            named = refs.get(moved, moved)
            return f"Move {named} on the sheet"
        return f"Move {count_noun(len(p.placements), 'symbol')} on the sheet"


def _with_frozen_wires(doc: PerfDocument, wires: tuple[SheetWire, ...]) -> tuple[SheetWire, ...]:
    """The drawn wires with a freeze's added, each checked as ``sheet.wire`` would check it
    but joining nothing: a freeze draws connections the netlist already has, so a wire whose
    two pins are not on one net is refused rather than made into a connection."""
    pairs = {frozenset((w.a, w.b)) for w in doc.sheet_wires}
    pairs |= {frozenset((w.a, w.b)) for w in wires}
    for wire in wires:
        if wire.a == wire.b or len(wire.path) < 2:
            raise CommandError(
                "invalid-wire", f"A wire from {_pin_name(wire.a)} needs two pins and two points."
            )
        _check_square(wire)
        if not any(wire.a in net.nodes and wire.b in net.nodes for net in doc.nets):
            raise CommandError(
                "not-one-net",
                f"{_pin_name(wire.a)} and {_pin_name(wire.b)} are not on one net, so there is "
                "no connection between them to draw.",
            )
        if wire.tap is not None and frozenset((wire.b, wire.tap)) not in pairs:
            raise CommandError(
                "no-such-wire",
                f"No wire is drawn from {_pin_name(wire.b)} to {_pin_name(wire.tap)} "
                "to branch off.",
            )
    added = {frozenset((w.a, w.b)) for w in wires}
    kept = tuple(w for w in doc.sheet_wires if frozenset((w.a, w.b)) not in added)
    return kept + wires


class _AutoSymbols:
    """Give symbols back to the layout, by forgetting where somebody put them."""

    type = "symbol.auto"

    def apply(
        self, doc: PerfDocument, p: AutoSymbolsPayload, ctx: CommandContext
    ) -> PerfDocument:
        if not doc.sheet:
            raise CommandError(
                "nothing-to-do", "No symbol on this sheet has been positioned by hand."
            )
        if not p.ids:
            # The whole sheet, so the wires go too -- see AutoSymbolsPayload. Notes stay:
            # a caption is a person writing on the drawing and has nothing to do with
            # where the layout decides to put a resistor.
            return dataclasses.replace(
                doc, sheet=(), sheet_wires=(), sheet_ports=(), sheet_loose_wires=()
            )
        dropped = set(p.ids)
        kept = tuple(placement for placement in doc.sheet if placement.id not in dropped)
        if len(kept) == len(doc.sheet):
            raise CommandError(
                "nothing-to-do", "None of those symbols has been positioned by hand."
            )
        return dataclasses.replace(doc, sheet=kept)

    def describe(self, p: AutoSymbolsPayload, doc: PerfDocument) -> str:
        if not p.ids:
            return "Lay the whole sheet out automatically"
        return f"Lay {count_noun(len(p.ids), 'symbol')} out automatically"


class _ArrangeSheet:
    """Arrange the whole sheet, or selected symbols on it, into an ordinary editable sheet."""

    type = "sheet.arrange"

    def apply(
        self, doc: PerfDocument, p: ArrangeSheetPayload, ctx: CommandContext
    ) -> PerfDocument:
        from .schlayout import arrange_sheet

        parts = circuit_parts(doc)
        known = {part.ref for part in parts}
        known.update(node.component_ref for net in doc.nets for node in net.nodes)
        if not known:
            raise CommandError("nothing-to-do", "There are no parts on this sheet to arrange.")
        refs = tuple(dict.fromkeys(p.refs))
        for ref in refs:
            if ref not in known:
                raise CommandError("unknown-ref", f'No part "{ref}" exists on this sheet.')
        result = arrange_sheet(doc, footprint_lookup(), refs=refs or None)
        # A part deleted from the board is still drawn while a net names it, and the layout
        # gives it a place and wires. Only a part has an id to keep a place under -- persist
        # drops any other with a warning, so a sheet arranged after a delete opened with a
        # complaint -- and without one it stands at the sheet's edge, its wires drawn across
        # everything between. It keeps its nets' names instead.
        ids = {part.id for part in parts}
        held = {part.ref for part in parts}
        ports: list[SheetPort] = []
        for port in result.ports:
            links = tuple(link for link in port.links if link.pin.component_ref in held)
            if links or not port.links:
                ports.append(dataclasses.replace(port, links=links))
        return dataclasses.replace(
            doc,
            sheet=tuple(placement for placement in result.placements if placement.id in ids),
            sheet_wires=tuple(
                wire
                for wire in result.wires
                if wire.a.component_ref in held and wire.b.component_ref in held
            ),
            sheet_ports=tuple(ports),
        )

    def describe(self, p: ArrangeSheetPayload, doc: PerfDocument) -> str:
        refs = tuple(dict.fromkeys(p.refs))
        if not refs:
            return "Arrange the sheet"
        return f"Arrange {count_noun(len(refs), 'symbol')} on the sheet"


def _frozen(
    doc: PerfDocument, freeze: MoveSymbolsPayload | None, ctx: CommandContext
) -> PerfDocument:
    """The document with the sheet frozen first, when the edit carries the freeze.

    THE FIRST EDIT OF A SHEET THE LAYOUT DREW IS ONE UNDO STEP WITH ITS FREEZE. Freezing
    turns the derived drawing into stored positions and wires (``symbol.move``), and on an
    example sheet it visibly changes things: a rail drawn across the page becomes a stub at
    each pin, names sit where the hand-drawn sheet puts them. Dispatched as its own command,
    one Ctrl+Z took back the edit and left that changed drawing behind, so undo looked
    broken and a second one was needed. Carried in the edit's payload, it is applied here,
    in the same command: one record in the journal, one entry on the stack, both back with
    one undo. The window says once, on the status line, that the sheet is now drawn by hand.
    """
    if freeze is None:
        return doc
    return _MoveSymbols().apply(doc, freeze, ctx)


class _DrawSheetWire:
    """Draw a wire between two pins, and join them.

    BOTH HALVES OR NEITHER. Dragging from one pin to another is one gesture: it joins the
    pins and it leaves a line on the sheet saying so. Two commands would mean an undo that
    took back the drawing and kept the connection, which is a lie about what just happened,
    and a redo that could put them back in the other order.

    What joining two pins means is ``plan_pin_join``, shared with the board's connect tool.

    A LINE BETWEEN TWO NETS JOINS THEM, as it does on every schematic. It used to be
    refused -- "disconnect one of the pins first" -- so once two pins were wired, nothing
    more could be drawn between them and the sheet read as taking one connection to a
    point. The join is ``net.merge``'s (``_merged_nets``), in this one command: the net
    that stays is ``_kept_of``'s, its copper is the stayer's, one Ctrl+Z separates them
    again, and a supply and its ground are still refused as the short they would be.
    """

    type = "sheet.wire"

    def apply(
        self, doc: PerfDocument, p: DrawSheetWirePayload, ctx: CommandContext
    ) -> PerfDocument:
        doc = _frozen(doc, p.freeze, ctx)
        wire = p.wire
        if wire.a == wire.b:
            raise CommandError("same-pin", "A wire has to go between two different pins.")
        if len(wire.path) < 2:
            raise CommandError(
                "path-too-short", "A wire on the sheet needs at least two points."
            )
        _check_square(wire)
        if wire.tap is not None:
            _check_tee(doc, wire)
        plan = plan_pin_join(doc, wire.a, wire.b)
        if plan.kind == "two-nets":
            assert plan.net_a is not None and plan.net_b is not None
            kept = _kept_of(plan.net_a, plan.net_b)
            gone = plan.net_b if kept is plan.net_a else plan.net_a
            doc = _merged_nets(doc, gone, kept)
            plan = plan_pin_join(doc, wire.a, wire.b)

        # An identical wire twice is a no-op on the undo stack, and two lines drawn on top
        # of one another that only one delete removes.
        drawn = [w for w in doc.sheet_wires if {w.a, w.b} != {wire.a, wire.b}]
        drawn.append(wire)

        if plan.kind == "same-net":
            return dataclasses.replace(doc, sheet_wires=tuple(drawn))
        if plan.kind == "extend":
            assert plan.net_a is not None
            nets = tuple(
                _joined(net, plan) if net.id == plan.net_a.id else net for net in doc.nets
            )
            return dataclasses.replace(doc, nets=nets, sheet_wires=tuple(drawn))
        net = Net(
            id=ctx.next_id("net"),
            name=plan.name or next_net_name(doc),
            net_class=plan.net_class,
            nodes=(wire.a, wire.b),
        )
        return dataclasses.replace(
            doc, nets=(*doc.nets, net), sheet_wires=tuple(drawn)
        )

    def describe(self, p: DrawSheetWirePayload, doc: PerfDocument) -> str:
        if p.wire.tap is not None:
            said = (
                f"Wire {_pin_name(p.wire.a)} onto the wire from {_pin_name(p.wire.b)} "
                f"to {_pin_name(p.wire.tap)}"
            )
        else:
            said = f"Wire {_pin_name(p.wire.a)} to {_pin_name(p.wire.b)}"
        net_a = next((net for net in doc.nets if p.wire.a in net.nodes), None)
        net_b = next((net for net in doc.nets if p.wire.b in net.nodes), None)
        if net_a is None or net_b is None or net_a.id == net_b.id:
            return said
        kept = _kept_of(net_a, net_b)
        gone = net_b if kept is net_a else net_a
        return f"{said}, joining {gone.name} into {kept.name}"


#: A net name nobody chose: what ``next_net_name`` hands out.
_AUTOMATIC_NET_NAME = re.compile(r"N\d+")


def _kept_of(net_a: Net, net_b: Net) -> Net:
    """Which of two nets a wire drawn between them joins the other into.

    The one that says more: a supply or a ground over a signal (N3 wired to GND is on GND),
    then a name somebody chose over an automatic one (N3 wired to RESET is on RESET), then
    the larger, so the fewest pins change net; ``net_b`` -- the pin the wire was drawn to --
    when nothing else decides.
    """

    def says(net: Net) -> tuple[bool, bool, int]:
        return (
            net.net_class != "signal",
            _AUTOMATIC_NET_NAME.fullmatch(net.name) is None,
            len(net.nodes),
        )

    return net_a if says(net_a) > says(net_b) else net_b


class _ReshapeSheetWire:
    """Lay a drawn wire on another path: what dragging a corner or a run of it does.

    THE DRAWING ONLY. The two pins stay the wire's ends, and a T stays a T onto the same
    wire, so no net is touched; a path that does not start and end where the wire does is
    still accepted, because the sheet puts a wire's ends on its pins every time it is drawn
    (``schematic._reanchored``), exactly as after a symbol moves.
    """

    type = "sheet.wire.reshape"

    def apply(
        self, doc: PerfDocument, p: ReshapeSheetWirePayload, ctx: CommandContext
    ) -> PerfDocument:
        doc = _frozen(doc, p.freeze, ctx)
        key = frozenset((p.a, p.b))
        wire = next((w for w in doc.sheet_wires if frozenset((w.a, w.b)) == key), None)
        if wire is None:
            raise CommandError(
                "no-such-wire",
                f"No wire is drawn from {_pin_name(p.a)} to {_pin_name(p.b)}.",
            )
        path = p.path if p.a == wire.a else tuple(reversed(p.path))
        if len(path) < 2:
            raise CommandError(
                "path-too-short", "A wire on the sheet needs at least two points."
            )
        reshaped = dataclasses.replace(wire, path=path)
        _check_square(reshaped)
        if reshaped == wire:
            raise CommandError("nothing-to-do", "The wire is already drawn that way.")
        return dataclasses.replace(
            doc,
            sheet_wires=tuple(reshaped if w is wire else w for w in doc.sheet_wires),
        )

    def describe(self, p: ReshapeSheetWirePayload, doc: PerfDocument) -> str:
        return f"Reshape the wire from {_pin_name(p.a)} to {_pin_name(p.b)}"


def _check_square(wire: SheetWire) -> None:
    """Every run of a drawn wire is across or down the sheet, never slanted.

    The sheet is drawn on that promise: a symbol that moves slides a wire's end runs along
    the axis each one runs on (``schematic._reanchored``), a T lands square on the run it
    meets, and every wire the application lays -- routed, clicked corner by corner, or kept
    by a freeze -- is square. A slanted run would be the one shape none of them handles."""
    for start, end in zip(wire.path, wire.path[1:], strict=False):
        if abs(start.x - end.x) > 1e-6 and abs(start.y - end.y) > 1e-6:
            raise CommandError(
                "diagonal-wire",
                f"The wire from {_pin_name(wire.a)} runs on a slant between "
                f"({start.x:g}, {start.y:g}) and ({end.x:g}, {end.y:g}); a wire on the sheet "
                "runs across or down, turning at its corners.",
            )


def _check_tee(doc: PerfDocument, wire: SheetWire) -> None:
    """What a T needs: a drawn wire to land on, still drawn, and not one of its own ends."""
    assert wire.tap is not None
    if wire.a in (wire.b, wire.tap):
        raise CommandError(
            "same-pin",
            f"{_pin_name(wire.a)} is an end of that wire already; a branch has to come from "
            "another pin.",
        )
    host = next(
        (w for w in doc.sheet_wires if frozenset((w.a, w.b)) == wire.host_pins), None
    )
    if host is None:
        raise CommandError(
            "no-such-wire",
            f"No wire is drawn from {_pin_name(wire.b)} to {_pin_name(wire.tap)} to branch "
            "off.",
        )
    # Drawn only while one net holds both its ends -- see ``SheetWire``. A T on a wire the
    # sheet no longer draws would be a branch off nothing.
    if not any(host.a in net.nodes and host.b in net.nodes for net in doc.nets):
        raise CommandError(
            "wire-not-drawn",
            f"The wire from {_pin_name(host.a)} to {_pin_name(host.b)} no longer joins one "
            "net, so it is not drawn and nothing can branch off it.",
        )


def _with_branches(doc: PerfDocument, pairs: set[frozenset[NetNode]]) -> set[frozenset[NetNode]]:
    """``pairs`` and every wire branching off them, and off those, all the way out.

    A T is drawn onto the wire it branches off; rubbing that wire out and leaving the T
    would leave a branch off nothing, so it goes too -- in the same command, so one undo
    brings the whole run back."""
    gone = set(pairs)
    grew = True
    while grew:
        grew = False
        for wire in doc.sheet_wires:
            key = frozenset((wire.a, wire.b))
            if key not in gone and wire.host_pins in gone:
                gone.add(key)
                grew = True
    return gone


class _DeleteSheetWires:
    """Rub out drawn wires, leaving the circuit alone."""

    type = "sheet.wire.delete"

    def apply(
        self, doc: PerfDocument, p: DeleteSheetWiresPayload, ctx: CommandContext
    ) -> PerfDocument:
        doc = _frozen(doc, p.freeze, ctx)
        if not p.wires:
            raise CommandError(
                "empty-batch", "sheet.wire.delete needs at least one wire to rub out."
            )
        wanted = _with_branches(doc, {frozenset((wire.a, wire.b)) for wire in p.wires})
        kept = tuple(w for w in doc.sheet_wires if frozenset((w.a, w.b)) not in wanted)
        if len(kept) == len(doc.sheet_wires):
            raise CommandError("nothing-to-do", "No wire on the sheet joins those pins.")
        return dataclasses.replace(doc, sheet_wires=kept)

    def describe(self, p: DeleteSheetWiresPayload, doc: PerfDocument) -> str:
        named = {frozenset((wire.a, wire.b)) for wire in p.wires}
        branches = len(_with_branches(doc, named) - named)
        # "branch" takes "es", which ``count_noun`` does not know.
        said = f"{branches} branch" if branches == 1 else f"{branches} branches"
        off = "them" if len(p.wires) > 1 else "it"
        tail = f" and {said} off {off}" if branches else ""
        if len(p.wires) == 1:
            wire = p.wires[0]
            return f"Rub out the wire from {_pin_name(wire.a)} to {_pin_name(wire.b)}{tail}"
        return f"Rub out {count_noun(len(p.wires), 'wire')} on the sheet{tail}"


class _CutSheetWires:
    """Rub out drawn wires and take off the net each pin that only they joined to it.

    THE RULES, because "delete a wire" has edge cases and each one has to be one answer:

    - The wires go, with every T branching off them (``_with_branches``), as a rub-out does.
    - A PIN LEAVES ITS NET when it was an end of a wire that went and no wire still drawn
      has it as an end. The end of a T that lands ON a wire is the pin it starts from
      (``a``); the pin ``b`` it names is joined through the wire it lands on, which is
      still there or went with it.
    - A pin still joined by another drawn wire stays on a net: both ends of a wire that
      something else also joins keep their connections, and only the line goes.
    - A pin joined by NAME ONLY has no wire to cut and is never touched.
    - A net left with no pin is dropped, as a two-pin net is when its one wire goes: an
      empty net is a name in the Nets panel that means nothing.
    - A NET WHOSE EVERY PIN IS A WIRE END IS SPLIT where the cut leaves its wires in two
      pieces (``_split_by_wires``): the chain A-B, B-C, C-D cut at B-C becomes A-B and C-D.
      There the wires were the whole of the connection, and a cut that left A joined to D
      by a name nobody wrote would keep a join the sheet no longer shows. The larger piece
      keeps the net -- its id, its name, its class -- and the smaller one is a new net
      named by ``next_net_name``, with the class, current, voltage and face copied; equal
      pieces leave the name with the one holding the net's first pin. One pin joined by
      name only and the name still joins everything, so the net stays whole (above).
      Every wire left is then on one net, so a split never leaves a wire nothing draws.

    One command, one undo step: the lines and the connections they drew go together.
    """

    type = "sheet.wire.cut"

    def apply(
        self, doc: PerfDocument, p: CutSheetWiresPayload, ctx: CommandContext
    ) -> PerfDocument:
        doc = _frozen(doc, p.freeze, ctx)
        if not p.wires:
            raise CommandError("empty-batch", "sheet.wire.cut needs at least one wire to cut.")
        wanted = _with_branches(doc, {frozenset((wire.a, wire.b)) for wire in p.wires})
        gone = [w for w in doc.sheet_wires if frozenset((w.a, w.b)) in wanted]
        if not gone:
            raise CommandError("nothing-to-do", "No wire on the sheet joins those pins.")
        kept = tuple(w for w in doc.sheet_wires if frozenset((w.a, w.b)) not in wanted)
        touched: set[NetNode] = set()
        for w in kept:
            touched.add(w.a)
            if w.tap is None:
                touched.add(w.b)
        leaving: dict[str, set[tuple[str, str]]] = {}
        for w in gone:
            net = next((n for n in doc.nets if w.a in n.nodes and w.b in n.nodes), None)
            if net is None:
                continue  # Not drawn any more: there is no connection for it to be cut from.
            for node in (w.a, w.b) if w.tap is None else (w.a,):
                if node not in touched:
                    leaving.setdefault(net.id, set()).add((node.component_ref, node.pin))
        cut_from = {
            net.id
            for w in gone
            for net in doc.nets
            if w.a in net.nodes and w.b in net.nodes
        }
        nets: list[Net] = []
        for net in doc.nets:
            out = leaving.get(net.id, set())
            if net.id not in cut_from:
                nets.append(net)
                continue
            remaining = tuple(n for n in net.nodes if (n.component_ref, n.pin) not in out)
            if not remaining:
                continue
            pieces = _split_by_wires(remaining, kept)
            nets.append(dataclasses.replace(net, nodes=pieces[0]))
            for piece in pieces[1:]:
                named = dataclasses.replace(doc, nets=(*doc.nets, *nets))
                nets.append(
                    dataclasses.replace(
                        net, id=ctx.next_id("net"), name=next_net_name(named), nodes=piece
                    )
                )
        return dataclasses.replace(doc, nets=tuple(nets), sheet_wires=kept)

    def describe(self, p: CutSheetWiresPayload, doc: PerfDocument) -> str:
        if len(p.wires) == 1:
            wire = p.wires[0]
            return f"Delete the wire from {_pin_name(wire.a)} to {_pin_name(wire.b)}"
        return f"Delete {count_noun(len(p.wires), 'wire')} on the sheet"


class _ReconnectSheetWire:
    """Move one end of a drawn wire to another pin.

    THE RULES, each the answer the commands it is made of already give:

    - The pin the end leaves comes off the net when no wire still drawn has it as an end,
      as ``sheet.wire.cut`` takes it off; joined by name as well, it is taken off anyway,
      as a cut would.
    - The pin the end goes to joins the wire's net, as ``sheet.wire`` joins it. On another
      net already it is refused (``two-nets``): joining two nets is a change to the
      circuit nobody asked for by moving a wire.
    - A T landing on the wire stays on it: the pins that name its host are renamed with the
      wire's, and a T on that T after it, so nothing is left branching off a wire that no
      longer has that name.
    - A net whose every pin is a wire end is split where the wires now leave it in two
      pieces, the larger keeping the name (``_split_by_wires``), as after a cut.
    - The end of a T that lands on a wire is not a pin, so it is not moved here: drawing
      the branch again is how it goes somewhere else.
    """

    type = "sheet.wire.reconnect"

    def apply(
        self, doc: PerfDocument, p: ReconnectSheetWirePayload, ctx: CommandContext
    ) -> PerfDocument:
        doc = _frozen(doc, p.freeze, ctx)
        key = frozenset((p.a, p.b))
        wire = next((w for w in doc.sheet_wires if frozenset((w.a, w.b)) == key), None)
        if wire is None:
            raise CommandError(
                "no-such-wire", f"No wire is drawn from {_pin_name(p.a)} to {_pin_name(p.b)}."
            )
        if p.end not in (wire.a, wire.b):
            raise CommandError(
                "not-an-end",
                f"{_pin_name(p.end)} is not an end of the wire from {_pin_name(wire.a)} to "
                f"{_pin_name(wire.b)}.",
            )
        if wire.tap is not None and p.end == wire.b:
            raise CommandError(
                "branch-end",
                f"That end of the branch from {_pin_name(wire.a)} lands on a wire, not a pin; "
                "draw the branch again to put it somewhere else.",
            )
        stay = wire.b if p.end == wire.a else wire.a
        if p.to == p.end:
            raise CommandError("nothing-to-do", f"The wire already ends on {_pin_name(p.to)}.")
        if p.to == stay or (wire.tap is not None and p.to == wire.tap):
            raise CommandError("same-pin", "A wire has to go between two different pins.")
        if any(frozenset((w.a, w.b)) == frozenset((stay, p.to)) for w in doc.sheet_wires):
            raise CommandError(
                "already-wired",
                f"A wire is drawn from {_pin_name(stay)} to {_pin_name(p.to)} already.",
            )
        net = next((n for n in doc.nets if wire.a in n.nodes and wire.b in n.nodes), None)
        if net is None:
            raise CommandError(
                "wire-not-drawn",
                f"The wire from {_pin_name(wire.a)} to {_pin_name(wire.b)} no longer joins "
                "one net, so it is not drawn.",
            )
        other = next((n for n in doc.nets if p.to in n.nodes and n.id != net.id), None)
        if other is not None:
            raise CommandError(
                "two-nets",
                f"{_pin_name(stay)} is on {net.name} and {_pin_name(p.to)} is on "
                f"{other.name}. Joining two nets is a change to the circuit — "
                "disconnect one of the pins first.",
            )
        if len(p.path) < 2:
            raise CommandError(
                "path-too-short", "A wire on the sheet needs at least two points."
            )
        moved = (
            dataclasses.replace(wire, b=p.to, path=p.path)
            if p.end == wire.b
            else dataclasses.replace(wire, a=p.to, path=tuple(reversed(p.path)))
        )
        _check_square(moved)

        # The T's on it, and on them: a T names its host by the host's two pins, and the
        # pin that went is ``p.end`` wherever it is named, so it becomes ``p.to``.
        renamed = {key}
        wires = [moved if w is wire else w for w in doc.sheet_wires]
        grew = True
        while grew:
            grew = False
            for index, w in enumerate(wires):
                if w.tap is None or w.host_pins not in renamed:
                    continue
                b = p.to if w.b == p.end else w.b
                tap = p.to if w.tap == p.end else w.tap
                if w.a in (b, tap):
                    raise CommandError(
                        "same-pin",
                        f"{_pin_name(w.a)} branches off that wire already, so the wire cannot "
                        "end on it as well.",
                    )
                wires[index] = dataclasses.replace(w, b=b, tap=tap)
                if b != w.b:
                    renamed.add(frozenset((w.a, w.b)))
                grew = True
        kept = tuple(wires)

        touched = {w.a for w in kept} | {w.b for w in kept if w.tap is None}
        nodes = [n for n in net.nodes if n != p.end or n in touched]
        if p.to not in nodes:
            nodes.append(p.to)
        pieces = _split_by_wires(tuple(nodes), kept)
        nets: list[Net] = [
            dataclasses.replace(n, nodes=pieces[0]) if n.id == net.id else n for n in doc.nets
        ]
        for piece in pieces[1:]:
            named = dataclasses.replace(doc, nets=tuple(nets))
            nets.append(
                dataclasses.replace(
                    net, id=ctx.next_id("net"), name=next_net_name(named), nodes=piece
                )
            )
        sheet_loose = tuple(
            dataclasses.replace(
                lw,
                on=(
                    p.to if lw.on[0] == p.end else lw.on[0],
                    p.to if lw.on[1] == p.end else lw.on[1],
                ),
            )
            if lw.on is not None and frozenset(lw.on) in renamed
            else lw
            for lw in doc.sheet_loose_wires
        )
        return dataclasses.replace(
            doc, nets=tuple(nets), sheet_wires=kept, sheet_loose_wires=sheet_loose
        )

    def describe(self, p: ReconnectSheetWirePayload, doc: PerfDocument) -> str:
        stay = p.b if p.end == p.a else p.a
        return (
            f"Move the wire from {_pin_name(stay)} off {_pin_name(p.end)} "
            f"onto {_pin_name(p.to)}"
        )


def _split_by_wires(
    nodes: tuple[NetNode, ...], wires: tuple[SheetWire, ...]
) -> list[tuple[NetNode, ...]]:
    """A net's pins in the pieces its drawn wires hold together, the piece that keeps the
    net first -- or the pins as one piece when any of them is joined by name only.

    Only wires with both ends among ``nodes`` count: those are the net's, and a T's ``b``
    is one of them because a T joins its pin to the net ``b`` is on. Each piece keeps the
    order the pins have in the net. The larger piece comes first; of two the same size,
    the one holding the net's first pin."""
    keys = {(n.component_ref, n.pin) for n in nodes}
    parent = {key: key for key in keys}

    def root(key: tuple[str, str]) -> tuple[str, str]:
        while parent[key] != key:
            parent[key] = parent[parent[key]]
            key = parent[key]
        return key

    ends: set[tuple[str, str]] = set()
    for wire in wires:
        a, b = (wire.a.component_ref, wire.a.pin), (wire.b.component_ref, wire.b.pin)
        if a in keys and b in keys:
            ends.update((a, b))
            parent[root(a)] = root(b)
    if ends != keys:
        return [nodes]
    pieces: dict[tuple[str, str], list[NetNode]] = {}
    for node in nodes:
        pieces.setdefault(root((node.component_ref, node.pin)), []).append(node)
    order = list(pieces.values())
    order.sort(key=lambda piece: (-len(piece), nodes.index(piece[0])))
    return [tuple(piece) for piece in order]


#: The class a port of each kind gives a net it makes. A label's net is classed by its
#: name, as a net named in the Nets panel is.
_PORT_NET_CLASS: dict[SheetPortKind, NetClass] = {"supply": "power", "ground": "ground"}


def _port_net_class(kind: SheetPortKind, name: str) -> NetClass:
    return _PORT_NET_CLASS.get(kind) or infer_net_class(name)


def _check_port_kind(kind: SheetPortKind, net: Net | None, name: str) -> None:
    """A supply names a power net and a ground a ground one; a label names any net."""
    if kind not in SHEET_PORT_KINDS:
        raise CommandError("unknown-kind", f'"{kind}" is not a kind of port on the sheet.')
    if not name.strip():
        raise CommandError("empty-name", "A port on the sheet names the net it stands for.")
    wanted = _PORT_NET_CLASS.get(kind)
    if net is not None and wanted is not None and net.net_class != wanted:
        said = "a supply" if kind == "supply" else "a ground"
        raise CommandError(
            "wrong-class",
            f"{net.name} is a {net.net_class} net, so it is not {said}: put a label "
            f"with its name there instead.",
        )


def _check_carried_ports(ports: Sequence[SheetPort]) -> None:
    """What loading asks of a port, of one that a move of the sheet carries redrawn. Not its
    net's class: that may have changed since the port was put down, and it still moves."""
    for port in ports:
        _check_port_kind(port.kind, None, port.name)
        for link in port.links:
            _check_link(link)


def _check_link(link: PortLink) -> None:
    if len(link.path) < 2:
        raise CommandError("path-too-short", "A wire on the sheet needs at least two points.")
    for start, end in zip(link.path, link.path[1:], strict=False):
        if abs(start.x - end.x) > 1e-6 and abs(start.y - end.y) > 1e-6:
            raise CommandError(
                "diagonal-wire",
                f"The wire from {_pin_name(link.pin)} runs on a slant between "
                f"({start.x:g}, {start.y:g}) and ({end.x:g}, {end.y:g}); a wire on the sheet "
                f"runs across or down.",
            )


def _renamed_ports(doc: PerfDocument, was: str, now: str) -> tuple[SheetPort, ...]:
    """The ports naming ``was`` renamed ``now``: a port names its net, so a renamed net
    takes its ports with it (``with_honest_ports`` would otherwise unlink every one)."""
    wanted = was.strip().upper()
    if not any(port.name.strip().upper() == wanted for port in doc.sheet_ports):
        return doc.sheet_ports
    return tuple(
        dataclasses.replace(port, name=now) if port.name.strip().upper() == wanted else port
        for port in doc.sheet_ports
    )


def _onto_port_net(
    doc: PerfDocument, kind: SheetPortKind, name: str, pin: NetNode, ctx: CommandContext
) -> PerfDocument:
    """``pin`` put on the net called ``name``, as wiring it to a port of ``kind`` says.

    THE PORT NAMES THE NET, as a label does in every schematic editor:

    - A pin on no net joins the named net, which is made -- classed by the port -- when
      there is none.
    - A pin on a net, where no net has the name yet, NAMES its net: N3 with a ground put on
      it is GND, as the label tool already renames it (``rename_net_payload``).
    - A pin on another net joins that whole net into the named one (``_merged_nets``),
      which keeps the name: wiring a pin to GND puts its net on ground. A supply and its
      ground are refused there, as the short they would be, and a supply or a ground is
      never made part of a signal by a label -- that would rename the rail.
    """
    target = net_named(doc.nets, name)
    _check_port_kind(kind, target, name)
    on = next((net for net in doc.nets if pin in net.nodes), None)
    if target is None and on is None:
        net = Net(
            id=ctx.next_id("net"),
            name=name.strip(),
            net_class=_port_net_class(kind, name),
            nodes=(pin,),
        )
        return dataclasses.replace(doc, nets=(*doc.nets, net))
    if target is None:
        assert on is not None
        payload = rename_net_payload(on, name.strip())
        net_class = payload.net_class or on.net_class
        if kind in _PORT_NET_CLASS:
            net_class = _PORT_NET_CLASS[kind]
        if on.net_class != "signal" and net_class != on.net_class:
            raise CommandError(
                "wrong-class",
                f"{_pin_name(pin)} is on {on.name}, a {on.net_class} net: a "
                f"{'supply' if kind == 'supply' else kind} called {name.strip()} would "
                f"make it something else. Take the pin off {on.name} first.",
            )
        renamed = dataclasses.replace(on, name=name.strip(), net_class=net_class)
        return dataclasses.replace(
            doc,
            nets=tuple(renamed if net.id == on.id else net for net in doc.nets),
            sheet_ports=_renamed_ports(doc, on.name, name.strip()),
        )
    if on is None:
        joined = dataclasses.replace(target, nodes=(*target.nodes, pin))
        return dataclasses.replace(
            doc, nets=tuple(joined if net.id == target.id else net for net in doc.nets)
        )
    if on.id == target.id:
        return doc
    if on.net_class != "signal" and target.net_class == "signal":
        raise CommandError(
            "wrong-class",
            f"{_pin_name(pin)} is on {on.name}, a {on.net_class} net: joining it to "
            f"{target.name} would put the whole of {on.name} on a signal. Take the pin "
            f"off {on.name} first.",
        )
    return _merged_nets(doc, on, target)


def _port_named(doc: PerfDocument, id_: str) -> SheetPort:
    port = next((port for port in doc.sheet_ports if port.id == id_), None)
    if port is None:
        raise CommandError("unknown-port", f'No port on the sheet has the id "{id_}".')
    return port


def _port_said(port: SheetPort | AddSheetPortPayload) -> str:
    """A port as a description names it: "the ground GND", "the supply +5V", "the label
    CLK". THE KIND IS SAID, because the name alone is a part's reference to a reader -- and
    to ``ui/engine_text``, which could not tell "Move GND on the sheet" from "Move U1 on the
    sheet", or "Wire U1.3 to GND" from a wire between two pins."""
    return f"the {port.kind} {port.name.strip()}"


class _AddSheetPort:
    """Put a supply, a ground or a net's name on the sheet, wired to the pins in ``links``.

    THE NETLIST IS STILL THE CIRCUIT: the port is drawing, and each pin it is wired to goes
    onto the net it names here, in the same command (``_onto_port_net``). A port wired to
    nothing yet -- a ground put down before its wires -- changes no net at all.
    """

    type = "sheet.port.add"

    def apply(
        self, doc: PerfDocument, p: AddSheetPortPayload, ctx: CommandContext
    ) -> PerfDocument:
        doc = _frozen(doc, p.freeze, ctx)
        _check_port_kind(p.kind, net_named(doc.nets, p.name), p.name)
        pins = [link.pin for link in p.links]
        if len(set(pins)) != len(pins):
            raise CommandError("duplicate-pin", "A port is wired to each pin once.")
        for link in p.links:
            _check_link(link)
        id_ = p.id if p.id is not None else ctx.next_id("port")
        if any(port.id == id_ for port in doc.sheet_ports):
            raise CommandError("duplicate-id", f'A port with id "{id_}" is already on the sheet.')
        for pin in pins:
            doc = _onto_port_net(doc, p.kind, p.name, pin, ctx)
        net = net_named(doc.nets, p.name)
        port = SheetPort(
            id=id_,
            kind=p.kind,
            name=net.name if net is not None else p.name.strip(),
            at=p.at,
            links=p.links,
        )
        return dataclasses.replace(doc, sheet_ports=(*doc.sheet_ports, port))

    def describe(self, p: AddSheetPortPayload, doc: PerfDocument) -> str:
        if len(p.links) == 1:
            return f"Put {_port_said(p)} on {_pin_name(p.links[0].pin)}"
        if p.links:
            return f"Put {_port_said(p)} on {count_noun(len(p.links), 'pin')}"
        return f"Put {_port_said(p)} on the sheet"


class _LinkSheetPort:
    """Wire a pin to a port already on the sheet, and put it on the port's net."""

    type = "sheet.port.link"

    def apply(
        self, doc: PerfDocument, p: LinkSheetPortPayload, ctx: CommandContext
    ) -> PerfDocument:
        doc = _frozen(doc, p.freeze, ctx)
        port = _port_named(doc, p.id)
        _check_link(p.link)
        doc = _onto_port_net(doc, port.kind, port.name, p.link.pin, ctx)
        # The port may have been renamed with the pin's net (``_renamed_ports``).
        port = _port_named(doc, p.id)
        linked = dataclasses.replace(
            port,
            links=(*(link for link in port.links if link.pin != p.link.pin), p.link),
        )
        return dataclasses.replace(
            doc,
            sheet_ports=tuple(linked if q.id == p.id else q for q in doc.sheet_ports),
        )

    def describe(self, p: LinkSheetPortPayload, doc: PerfDocument) -> str:
        port = next((port for port in doc.sheet_ports if port.id == p.id), None)
        said = _port_said(port) if port is not None else p.id
        return f"Wire {_pin_name(p.link.pin)} to {said}"


class _MoveSheetPort:
    """Drag a port somewhere else on the sheet. Drawing only: no net changes."""

    type = "sheet.port.move"

    def apply(
        self, doc: PerfDocument, p: MoveSheetPortPayload, ctx: CommandContext
    ) -> PerfDocument:
        doc = _frozen(doc, p.freeze, ctx)
        port = _port_named(doc, p.id)
        moved = dataclasses.replace(port, at=p.at)
        return dataclasses.replace(
            doc, sheet_ports=tuple(moved if q.id == p.id else q for q in doc.sheet_ports)
        )

    def describe(self, p: MoveSheetPortPayload, doc: PerfDocument) -> str:
        port = next((port for port in doc.sheet_ports if port.id == p.id), None)
        return f"Move {_port_said(port) if port is not None else p.id} on the sheet"


class _DeleteSheetPorts:
    """Take ports off the sheet; with ``cut``, the connections only they drew as well.

    Without ``cut`` it is a rub-out, as ``sheet.wire.delete`` is: every pin stays on its
    net, and the sheet draws the glyph or the name it draws for a pin nothing is wired at.
    With it, a pin a port was wired to leaves the net when no wire still drawn ends at it
    and no port left is wired to it -- the rule ``sheet.wire.cut`` cuts by -- and a net
    left with no pin is dropped.
    """

    type = "sheet.port.delete"

    def apply(
        self, doc: PerfDocument, p: DeleteSheetPortsPayload, ctx: CommandContext
    ) -> PerfDocument:
        doc = _frozen(doc, p.freeze, ctx)
        if not p.ids:
            raise CommandError("empty-batch", "sheet.port.delete needs at least one port.")
        gone = [_port_named(doc, id_) for id_ in p.ids]
        dropped = set(p.ids)
        kept = tuple(port for port in doc.sheet_ports if port.id not in dropped)
        doc = dataclasses.replace(doc, sheet_ports=kept)
        if not p.cut:
            return doc
        held: set[NetNode] = {link.pin for port in kept for link in port.links}
        for wire in doc.sheet_wires:
            held.add(wire.a)
            if wire.tap is None:
                held.add(wire.b)
        leaving: set[NetNode] = set()
        for port in gone:
            net = net_named(doc.nets, port.name)
            for link in port.links:
                if net is not None and link.pin in net.nodes and link.pin not in held:
                    leaving.add(link.pin)
        if not leaving:
            return doc
        nets = tuple(
            dataclasses.replace(net, nodes=tuple(n for n in net.nodes if n not in leaving))
            for net in doc.nets
        )
        return dataclasses.replace(
            doc,
            nets=tuple(
                net
                for net, was in zip(nets, doc.nets, strict=True)
                if net.nodes or not was.nodes
            ),
        )

    def describe(self, p: DeleteSheetPortsPayload, doc: PerfDocument) -> str:
        names = [
            _port_said(port) for port in doc.sheet_ports if port.id in set(p.ids)
        ] or list(p.ids)
        verb = "Delete" if p.cut else "Rub out"
        if len(names) == 1:
            return f"{verb} {names[0]} on the sheet"
        return f"{verb} {count_noun(len(names), 'port')} on the sheet"


def _check_square_path(path: tuple[Point2, ...], label: str = "A wire") -> None:
    if len(path) < 2:
        raise CommandError("path-too-short", "A wire on the sheet needs at least two points.")
    for start, end in pairwise(path):
        if abs(start.x - end.x) > 1e-6 and abs(start.y - end.y) > 1e-6:
            raise CommandError(
                "diagonal-wire",
                f"{label} runs on a slant between ({start.x:g}, {start.y:g}) and "
                f"({end.x:g}, {end.y:g}); a wire on the sheet runs across or down, "
                "turning at its corners.",
            )


def _check_loose_host(doc: PerfDocument, on: tuple[NetNode, NetNode]) -> None:
    key = frozenset(on)
    host = next((w for w in doc.sheet_wires if frozenset((w.a, w.b)) == key), None)
    if host is None:
        raise CommandError(
            "no-such-wire",
            f"No wire is drawn from {_pin_name(on[0])} to {_pin_name(on[1])} to branch off.",
        )
    if not any(host.a in net.nodes and host.b in net.nodes for net in doc.nets):
        raise CommandError(
            "wire-not-drawn",
            f"The wire from {_pin_name(host.a)} to {_pin_name(host.b)} no longer joins one "
            "net, so it is not drawn and nothing can branch off it.",
        )


def _loose_named(doc: PerfDocument, id_: str) -> LooseWire:
    found = next((w for w in doc.sheet_loose_wires if w.id == id_), None)
    if found is None:
        raise CommandError("unknown-loose-wire", f'No loose wire with id "{id_}" is on the sheet.')
    return found


def _loose_as_drawn(doc: PerfDocument, loose: LooseWire) -> LooseWire:
    """``loose`` starting on nothing where what it started on is gone: the part, the wire (or its
    two pins sharing a net), the port. The sheet draws such a wire free at both ends, and it is
    continued as what it is drawn as."""
    if loose.pin is not None and loose.pin.component_ref not in references_in_use(doc):
        return dataclasses.replace(loose, pin=None)
    if loose.port is not None and all(port.id != loose.port for port in doc.sheet_ports):
        return dataclasses.replace(loose, port=None)
    if loose.on is not None:
        try:
            _check_loose_host(doc, loose.on)
        except CommandError:
            return dataclasses.replace(loose, on=None)
    return loose


class _AddLooseWire:
    """Draw a wire on the sheet with a free end on nothing. Never touches ``doc.nets``."""

    type = "sheet.loose.add"

    def apply(
        self, doc: PerfDocument, p: AddLooseWirePayload, ctx: CommandContext
    ) -> PerfDocument:
        doc = _frozen(doc, p.freeze, ctx)
        _check_square_path(p.path, "A wire")
        if sum(x is not None for x in (p.pin, p.on, p.port)) > 1:
            raise CommandError(
                "loose-wire-two-starts",
                "A wire's first point is on one thing at most: a pin, a wire or a port.",
            )
        if p.on is not None:
            _check_loose_host(doc, p.on)
        if p.port is not None:
            _port_named(doc, p.port)
        id_ = p.id if p.id is not None else ctx.next_id("loose")
        if any(w.id == id_ for w in doc.sheet_loose_wires):
            raise CommandError(
                "duplicate-id", f'A loose wire with id "{id_}" is already on the sheet.'
            )
        wire = LooseWire(id=id_, path=p.path, pin=p.pin, on=p.on, port=p.port)
        return dataclasses.replace(doc, sheet_loose_wires=(*doc.sheet_loose_wires, wire))

    def describe(self, p: AddLooseWirePayload, doc: PerfDocument) -> str:
        if p.pin is not None:
            return f"Draw a wire from {_pin_name(p.pin)}"
        return "Draw a wire on the sheet"


class _ReshapeLooseWire:
    """Lay a loose wire on a new orthogonal path: a corner, run or free end dragged."""

    type = "sheet.loose.reshape"

    def apply(
        self, doc: PerfDocument, p: ReshapeLooseWirePayload, ctx: CommandContext
    ) -> PerfDocument:
        doc = _frozen(doc, p.freeze, ctx)
        wire = _loose_named(doc, p.id)
        _check_square_path(p.path, "A wire")
        if p.path == wire.path:
            raise CommandError("nothing-to-do", "The wire is already drawn that way.")
        reshaped = dataclasses.replace(wire, path=p.path)
        return dataclasses.replace(
            doc,
            sheet_loose_wires=tuple(
                reshaped if w.id == p.id else w for w in doc.sheet_loose_wires
            ),
        )

    def describe(self, p: ReshapeLooseWirePayload, doc: PerfDocument) -> str:
        return "Reshape a wire on the sheet"


class _DeleteLooseWires:
    """Remove loose wires from the sheet. Never touches ``doc.nets``."""

    type = "sheet.loose.delete"

    def apply(
        self, doc: PerfDocument, p: DeleteLooseWiresPayload, ctx: CommandContext
    ) -> PerfDocument:
        doc = _frozen(doc, p.freeze, ctx)
        if not p.ids:
            raise CommandError(
                "empty-batch", "sheet.loose.delete needs at least one wire to delete."
            )
        for id_ in p.ids:
            _loose_named(doc, id_)
        dropped = set(p.ids)
        kept = tuple(w for w in doc.sheet_loose_wires if w.id not in dropped)
        return dataclasses.replace(doc, sheet_loose_wires=kept)

    def describe(self, p: DeleteLooseWiresPayload, doc: PerfDocument) -> str:
        return f"Delete {count_noun(len(p.ids), 'wire')} on the sheet"


class _ExtendLooseWire:
    """Continue a loose wire from its free end, turning it into a join when it reaches one."""

    type = "sheet.loose.extend"

    def apply(
        self, doc: PerfDocument, p: ExtendLooseWirePayload, ctx: CommandContext
    ) -> PerfDocument:
        doc = _frozen(doc, p.freeze, ctx)
        loose = _loose_as_drawn(doc, _loose_named(doc, p.id))
        _check_square_path(p.path, "A wire")
        if sum(x is not None for x in (p.to_pin, p.to_on, p.to_port)) > 1:
            raise CommandError(
                "loose-wire-two-ends",
                "A wire ends on one thing at most: a pin, a wire or a port.",
            )
        # Still dangling: replace its path in place.
        if p.to_pin is None and p.to_on is None and p.to_port is None:
            extended = dataclasses.replace(loose, path=p.path)
            return dataclasses.replace(
                doc,
                sheet_loose_wires=tuple(
                    extended if w.id == p.id else w for w in doc.sheet_loose_wires
                ),
            )
        # Started on nothing: anchor the new end as path[0], leaving the other end free.
        if loose.pin is None and loose.on is None and loose.port is None:
            if p.to_on is not None:
                _check_loose_host(doc, p.to_on)
            if p.to_port is not None:
                _port_named(doc, p.to_port)
            anchored = LooseWire(
                id=loose.id,
                path=tuple(reversed(p.path)),
                pin=p.to_pin,
                on=p.to_on,
                port=p.to_port,
            )
            return dataclasses.replace(
                doc,
                sheet_loose_wires=tuple(
                    anchored if w.id == p.id else w for w in doc.sheet_loose_wires
                ),
            )
        # Started on a pin, wire or port and now reaches a target: remove the loose wire
        # and make the real connection in the same undo step.
        without = dataclasses.replace(
            doc, sheet_loose_wires=tuple(w for w in doc.sheet_loose_wires if w.id != p.id)
        )
        if loose.pin is not None:
            if p.to_pin is not None:
                return _DrawSheetWire().apply(
                    without,
                    DrawSheetWirePayload(wire=SheetWire(a=loose.pin, b=p.to_pin, path=p.path)),
                    ctx,
                )
            if p.to_on is not None:
                return _DrawSheetWire().apply(
                    without,
                    DrawSheetWirePayload(
                        wire=SheetWire(a=loose.pin, b=p.to_on[0], path=p.path, tap=p.to_on[1])
                    ),
                    ctx,
                )
            assert p.to_port is not None
            return _LinkSheetPort().apply(
                without,
                LinkSheetPortPayload(id=p.to_port, link=PortLink(pin=loose.pin, path=p.path)),
                ctx,
            )
        if loose.on is not None:
            if p.to_pin is None:
                raise CommandError(
                    "cannot-join", "A wire starting on another wire has to end on a pin."
                )
            return _DrawSheetWire().apply(
                without,
                DrawSheetWirePayload(
                    wire=SheetWire(
                        a=p.to_pin,
                        b=loose.on[0],
                        path=tuple(reversed(p.path)),
                        tap=loose.on[1],
                    )
                ),
                ctx,
            )
        assert loose.port is not None
        if p.to_pin is None:
            raise CommandError("cannot-join", "A wire starting on a port has to end on a pin.")
        return _LinkSheetPort().apply(
            without,
            LinkSheetPortPayload(
                id=loose.port, link=PortLink(pin=p.to_pin, path=tuple(reversed(p.path)))
            ),
            ctx,
        )

    def describe(self, p: ExtendLooseWirePayload, doc: PerfDocument) -> str:
        loose = next((_loose_as_drawn(doc, w) for w in doc.sheet_loose_wires if w.id == p.id), None)
        if loose is not None and loose.pin is not None and p.to_pin is not None:
            return f"Wire {_pin_name(loose.pin)} to {_pin_name(p.to_pin)}"
        if loose is not None and loose.pin is not None and p.to_on is not None:
            return (
                f"Wire {_pin_name(loose.pin)} onto the wire from "
                f"{_pin_name(p.to_on[0])} to {_pin_name(p.to_on[1])}"
            )
        if loose is not None and loose.on is not None and p.to_pin is not None:
            return (
                f"Wire {_pin_name(p.to_pin)} onto the wire from "
                f"{_pin_name(loose.on[0])} to {_pin_name(loose.on[1])}"
            )
        if loose is not None and loose.pin is not None and p.to_port is not None:
            port = next((q for q in doc.sheet_ports if q.id == p.to_port), None)
            said = _port_said(port) if port is not None else p.to_port
            return f"Wire {_pin_name(loose.pin)} to {said}"
        if loose is not None and loose.port is not None and p.to_pin is not None:
            port = next((q for q in doc.sheet_ports if q.id == loose.port), None)
            said = _port_said(port) if port is not None else loose.port
            return f"Wire {_pin_name(p.to_pin)} to {said}"
        return "Extend a wire on the sheet"


_REF_PARTS = re.compile(r"^([A-Za-z_]+?)(\d*)$")
_SHEET_GRID_MM: Mm = 2.54


def _snap_sheet_mm(value: Mm) -> Mm:
    return round(round(value / _SHEET_GRID_MM) * _SHEET_GRID_MM, 6)


def _shift_point(pt: Point2, offset: Point2) -> Point2:
    return Point2(x=round(pt.x + offset.x, 6), y=round(pt.y + offset.y, 6))


def _next_free_ref(used: set[str], source_ref: str) -> str:
    """The next unused designator sharing ``source_ref``'s prefix (e.g. R7 -> R8)."""
    match = _REF_PARTS.match(source_ref.strip())
    if match:
        prefix, digits = match.group(1), match.group(2)
        n = int(digits) + 1 if digits else 1
    else:
        prefix, n = source_ref.strip() or "P", 1
    while f"{prefix}{n}" in used:
        n += 1
    chosen = f"{prefix}{n}"
    used.add(chosen)
    return chosen


class _PasteSheet:
    """Paste or duplicate parts, wires, ports, loose wires and notes on the sheet in one step."""

    type = "sheet.paste"

    def apply(
        self, doc: PerfDocument, p: PasteSheetPayload, ctx: CommandContext
    ) -> PerfDocument:
        if not (p.parts or p.wires or p.loose_wires or p.ports or p.notes):
            raise CommandError("empty-batch", "Nothing to paste on the sheet.")
        doc = _frozen(doc, p.freeze, ctx)
        used_refs = {part.ref for part in circuit_parts(doc)}
        ref_map: dict[str, str] = {}
        new_parts: list[SchematicPart] = []
        new_placements: list[SymbolPlacement] = []
        for item in p.parts:
            assert_rotation(item.rotation)
            new_ref = _next_free_ref(used_refs, item.source_ref)
            ref_map[item.source_ref] = new_ref
            part_id = ctx.next_id("part")
            new_parts.append(
                SchematicPart(
                    id=part_id,
                    ref=new_ref,
                    value=item.value,
                    footprint_id=item.footprint_id,
                    pin_names=checked_pin_names(item.pin_names, new_ref),
                    pin_roles=checked_pin_roles(item.pin_roles, new_ref),
                    symbol=item.symbol,
                    note=checked_note(item.note, new_ref),
                )
            )
            new_placements.append(
                SymbolPlacement(
                    id=part_id,
                    at=_shift_point(item.at, p.offset),
                    rotation=item.rotation,
                    mirrored=item.mirrored,
                    ref_offset=item.ref_offset,
                    value_offset=item.value_offset,
                )
            )
        doc = dataclasses.replace(
            doc,
            parts=(*doc.parts, *new_parts),
            sheet=(*doc.sheet, *new_placements),
        )

        # Wires: non-T first, then T's so every host wire exists before a branch lands on it.
        ordered_wires = [w for w in p.wires if w.tap is None] + [
            w for w in p.wires if w.tap is not None
        ]
        for wire in ordered_wires:
            if wire.a.component_ref not in ref_map or wire.b.component_ref not in ref_map:
                continue
            if wire.tap is not None and wire.tap.component_ref not in ref_map:
                continue
            remapped = SheetWire(
                a=NetNode(component_ref=ref_map[wire.a.component_ref], pin=wire.a.pin),
                b=NetNode(component_ref=ref_map[wire.b.component_ref], pin=wire.b.pin),
                path=tuple(_shift_point(pt, p.offset) for pt in wire.path),
                tap=(
                    NetNode(component_ref=ref_map[wire.tap.component_ref], pin=wire.tap.pin)
                    if wire.tap is not None
                    else None
                ),
            )
            doc = _DrawSheetWire().apply(doc, DrawSheetWirePayload(wire=remapped), ctx)

        # Ports: allocate fresh ids, remap links whose pins were pasted, join port nets.
        port_map: dict[str, str] = {}
        for port in p.ports:
            new_pid = ctx.next_id("port")
            port_map[port.id] = new_pid
            links = tuple(
                PortLink(
                    pin=NetNode(component_ref=ref_map[link.pin.component_ref], pin=link.pin.pin),
                    path=tuple(_shift_point(pt, p.offset) for pt in link.path),
                )
                for link in port.links
                if link.pin.component_ref in ref_map
            )
            doc = _AddSheetPort().apply(
                doc,
                AddSheetPortPayload(
                    id=new_pid,
                    kind=port.kind,
                    name=port.name,
                    at=_shift_point(port.at, p.offset),
                    links=links,
                ),
                ctx,
            )

        # Loose wires: shift path and remap any anchor kept in the pasted selection.
        new_loose: list[LooseWire] = []
        for lw in p.loose_wires:
            pin = (
                NetNode(component_ref=ref_map[lw.pin.component_ref], pin=lw.pin.pin)
                if lw.pin is not None and lw.pin.component_ref in ref_map
                else None
            )
            on = (
                (
                    NetNode(component_ref=ref_map[lw.on[0].component_ref], pin=lw.on[0].pin),
                    NetNode(component_ref=ref_map[lw.on[1].component_ref], pin=lw.on[1].pin),
                )
                if lw.on is not None
                and lw.on[0].component_ref in ref_map
                and lw.on[1].component_ref in ref_map
                else None
            )
            port_ref = port_map.get(lw.port) if lw.port is not None else None
            path = tuple(_shift_point(pt, p.offset) for pt in lw.path)
            _check_square_path(path, "A wire")
            new_loose.append(
                LooseWire(id=ctx.next_id("loose"), path=path, pin=pin, on=on, port=port_ref)
            )

        # Notes: shift both corners and allocate fresh ids.
        new_notes = tuple(
            SheetNote(
                id=ctx.next_id("note"),
                kind=note.kind,
                at=_shift_point(note.at, p.offset),
                to=_shift_point(note.to, p.offset),
                text=note.text,
                size_mm=note.size_mm,
            )
            for note in p.notes
        )
        return dataclasses.replace(
            doc,
            sheet_loose_wires=(*doc.sheet_loose_wires, *new_loose),
            sheet_notes=(*doc.sheet_notes, *new_notes),
        )

    def describe(self, p: PasteSheetPayload, doc: PerfDocument) -> str:
        if p.label:
            return p.label
        if p.parts:
            return f"Paste {count_noun(len(p.parts), 'part')} on the sheet"
        return "Paste on the sheet"


class _AlignSheet:
    """Align or distribute symbols and ports on the sheet in one undo step."""

    type = "sheet.align"

    def apply(
        self, doc: PerfDocument, p: AlignSheetPayload, ctx: CommandContext
    ) -> PerfDocument:
        doc = _frozen(doc, p.freeze, ctx)
        min_items = 3 if p.mode in ("distribute-h", "distribute-v") else 2
        by_sym = {pl.id: pl for pl in doc.sheet}
        by_port = {pt.id: pt for pt in doc.sheet_ports}
        sizes = dict(p.sizes)

        # Items as (kind, id, x, y, w, h)
        items: list[tuple[Literal["symbol", "port"], str, Mm, Mm, Mm, Mm]] = []
        for sid in p.ids:
            pl = by_sym.get(sid)
            if pl is None:
                raise CommandError("unknown-part", f'Symbol "{sid}" is not positioned on the sheet.')
            sz = sizes.get(sid, Point2(x=0.0, y=0.0))
            items.append(("symbol", sid, pl.at.x, pl.at.y, sz.x, sz.y))
        for pid in p.port_ids:
            pt = by_port.get(pid)
            if pt is None:
                raise CommandError("unknown-port", f'No port with id "{pid}" is on the sheet.')
            items.append(("port", pid, pt.at.x, pt.at.y, 0.0, 0.0))

        if len(items) < min_items:
            raise CommandError(
                "too-few-items",
                f"Select at least {min_items} items on the sheet to "
                f"{'distribute' if p.mode.startswith('distribute') else 'align'} them.",
            )

        new_pos: dict[tuple[str, str], Point2] = {}
        if p.mode == "left":
            target = min(x for _, _, x, _, _, _ in items)
            for kind, oid, _x, y, _w, _h in items:
                new_pos[(kind, oid)] = Point2(x=_snap_sheet_mm(target), y=y)
        elif p.mode == "right":
            target = max(x + w for _, _, x, _, w, _ in items)
            for kind, oid, _x, y, w, _h in items:
                new_pos[(kind, oid)] = Point2(x=_snap_sheet_mm(target - w), y=y)
        elif p.mode == "top":
            target = min(y for _, _, _, y, _, _ in items)
            for kind, oid, x, _y, _w, _h in items:
                new_pos[(kind, oid)] = Point2(x=x, y=_snap_sheet_mm(target))
        elif p.mode == "bottom":
            target = max(y + h for _, _, _, y, _, h in items)
            for kind, oid, x, _y, _w, h in items:
                new_pos[(kind, oid)] = Point2(x=x, y=_snap_sheet_mm(target - h))
        elif p.mode == "distribute-h":
            ordered = sorted(items, key=lambda it: (it[2], it[3], it[1]))
            start_x, end_x = ordered[0][2], ordered[-1][2]
            step = (end_x - start_x) / (len(ordered) - 1)
            for idx, (kind, oid, _x, y, _w, _h) in enumerate(ordered):
                nx = start_x if idx == 0 else (end_x if idx == len(ordered) - 1 else _snap_sheet_mm(start_x + step * idx))
                new_pos[(kind, oid)] = Point2(x=nx, y=y)
        else:  # distribute-v
            ordered = sorted(items, key=lambda it: (it[3], it[2], it[1]))
            start_y, end_y = ordered[0][3], ordered[-1][3]
            step = (end_y - start_y) / (len(ordered) - 1)
            for idx, (kind, oid, x, _y, _w, _h) in enumerate(ordered):
                ny = start_y if idx == 0 else (end_y if idx == len(ordered) - 1 else _snap_sheet_mm(start_y + step * idx))
                new_pos[(kind, oid)] = Point2(x=x, y=ny)

        moved_syms = tuple(
            dataclasses.replace(pl, at=new_pos[("symbol", pl.id)])
            if ("symbol", pl.id) in new_pos
            else pl
            for pl in doc.sheet
        )
        _check_carried_ports(p.ports)
        ports_override = {port.id: port for port in p.ports}
        moved_ports = tuple(
            dataclasses.replace(
                ports_override.get(pt.id, pt),
                at=new_pos.get(("port", pt.id), pt.at),
            )
            for pt in doc.sheet_ports
        )
        sheet_wires = _with_frozen_wires(doc, p.wires) if p.wires else doc.sheet_wires
        sheet_loose = doc.sheet_loose_wires
        if p.loose_wires:
            by_lid = {lw.id: lw for lw in p.loose_wires}
            for lw in p.loose_wires:
                _check_square_path(lw.path, "A wire")
            sheet_loose = tuple(by_lid.get(w.id, w) for w in doc.sheet_loose_wires)
        return dataclasses.replace(
            doc,
            sheet=moved_syms,
            sheet_ports=moved_ports,
            sheet_wires=sheet_wires,
            sheet_loose_wires=sheet_loose,
        )

    def describe(self, p: AlignSheetPayload, doc: PerfDocument) -> str:
        verb = {
            "left": "Align left on the sheet",
            "right": "Align right on the sheet",
            "top": "Align top on the sheet",
            "bottom": "Align bottom on the sheet",
            "distribute-h": "Distribute horizontally on the sheet",
            "distribute-v": "Distribute vertically on the sheet",
        }[p.mode]
        return verb


class _RenumberParts:
    """Rename parts and components simultaneously, carrying nets, wires, ports and loose wires."""

    type = "part.renumber"

    def apply(
        self, doc: PerfDocument, p: RenumberPartsPayload, ctx: CommandContext
    ) -> PerfDocument:
        if not p.mapping:
            raise CommandError("empty-batch", "part.renumber needs at least one part to rename.")
        all_parts = {part.id: part.ref for part in circuit_parts(doc)}
        id_to_new: dict[ComponentId, str] = {}
        for cid, raw_ref in p.mapping:
            if cid not in all_parts:
                raise CommandError("unknown-part", f'No part or component with id "{cid}".')
            if cid in id_to_new:
                raise CommandError("duplicate-id", f'Part "{cid}" is renumbered twice in one batch.')
            cleaned = raw_ref.strip()
            if not cleaned:
                raise CommandError("empty-ref", "A part reference cannot be empty.")
            id_to_new[cid] = cleaned

        final_refs = {cid: id_to_new.get(cid, ref) for cid, ref in all_parts.items()}
        if len(set(final_refs.values())) != len(final_refs):
            raise CommandError("duplicate-ref", "Two parts would share the same reference.")

        old_to_new = {
            old_ref: id_to_new[cid]
            for cid, old_ref in all_parts.items()
            if cid in id_to_new and id_to_new[cid] != old_ref
        }
        if not old_to_new:
            raise CommandError("nothing-to-do", "Every reference is already numbered that way.")

        def map_node(n: NetNode) -> NetNode:
            mapped = old_to_new.get(n.component_ref)
            return dataclasses.replace(n, component_ref=mapped) if mapped is not None else n

        def map_opt(n: NetNode | None) -> NetNode | None:
            return None if n is None else map_node(n)

        parts = tuple(
            dataclasses.replace(part, ref=id_to_new[part.id]) if part.id in id_to_new else part
            for part in doc.parts
        )
        components = tuple(
            dataclasses.replace(c, ref=id_to_new[c.id]) if c.id in id_to_new else c
            for c in doc.components
        )
        boards = tuple(
            dataclasses.replace(
                extra,
                components=tuple(
                    dataclasses.replace(c, ref=id_to_new[c.id]) if c.id in id_to_new else c
                    for c in extra.components
                ),
            )
            for extra in doc.boards
        )
        nets = tuple(
            dataclasses.replace(net, nodes=tuple(map_node(n) for n in net.nodes))
            for net in doc.nets
        )
        sheet_wires = tuple(
            dataclasses.replace(w, a=map_node(w.a), b=map_node(w.b), tap=map_opt(w.tap))
            for w in doc.sheet_wires
        )
        sheet_ports = tuple(
            dataclasses.replace(
                port,
                links=tuple(dataclasses.replace(link, pin=map_node(link.pin)) for link in port.links),
            )
            for port in doc.sheet_ports
        )
        sheet_loose = tuple(
            dataclasses.replace(
                w,
                pin=map_opt(w.pin),
                on=(map_node(w.on[0]), map_node(w.on[1])) if w.on is not None else None,
            )
            for w in doc.sheet_loose_wires
        )
        return dataclasses.replace(
            doc,
            parts=parts,
            components=components,
            boards=boards,
            nets=nets,
            sheet_wires=sheet_wires,
            sheet_ports=sheet_ports,
            sheet_loose_wires=sheet_loose,
        )

    def describe(self, p: RenumberPartsPayload, doc: PerfDocument) -> str:
        return f"Renumber {count_noun(len(p.mapping), 'part')} on the sheet"


class _AddSheetNote:
    type = "sheet.note.add"

    def apply(
        self, doc: PerfDocument, p: AddSheetNotePayload, ctx: CommandContext
    ) -> PerfDocument:
        if p.kind not in SHEET_NOTE_KINDS:
            raise CommandError("unknown-kind", f'"{p.kind}" is not a kind of sheet note.')
        if p.kind == "text" and not p.text.strip():
            raise CommandError(
                "empty-text",
                "A text note with nothing in it is an invisible thing on the drawing that "
                "still has to be selected to be deleted.",
            )
        if p.size_mm <= 0:
            raise CommandError("bad-size", "Text height has to be a positive number of mm.")
        note_id = p.id or ctx.next_id("note")
        if any(note.id == note_id for note in doc.sheet_notes):
            raise CommandError("duplicate-id", f'A note with id "{note_id}" already exists.')
        note = SheetNote(
            id=note_id, kind=p.kind, at=p.at, to=p.to, text=p.text, size_mm=p.size_mm
        )
        return dataclasses.replace(doc, sheet_notes=(*doc.sheet_notes, note))

    def describe(self, p: AddSheetNotePayload, doc: PerfDocument) -> str:
        if p.kind == "text":
            return f"Write \u201c{p.text}\u201d on the sheet"
        return f"Draw a {p.kind} on the sheet"


class _UpdateSheetNote:
    type = "sheet.note.update"

    def apply(
        self, doc: PerfDocument, p: UpdateSheetNotePayload, ctx: CommandContext
    ) -> PerfDocument:
        found = next((note for note in doc.sheet_notes if note.id == p.id), None)
        if found is None:
            raise CommandError("unknown-note", f'No note with id "{p.id}".')
        if p.text is not None and found.kind == "text" and not p.text.strip():
            raise CommandError("empty-text", "A text note needs something in it.")
        if p.size_mm is not None and p.size_mm <= 0:
            raise CommandError("bad-size", "Text height has to be a positive number of mm.")
        changed = dataclasses.replace(
            found,
            at=found.at if p.at is None else p.at,
            to=found.to if p.to is None else p.to,
            text=found.text if p.text is None else p.text,
            size_mm=found.size_mm if p.size_mm is None else p.size_mm,
        )
        if changed == found:
            raise CommandError("nothing-to-do", "That note is already like that.")
        return dataclasses.replace(
            doc,
            sheet_notes=tuple(
                changed if note.id == p.id else note for note in doc.sheet_notes
            ),
        )

    def describe(self, p: UpdateSheetNotePayload, doc: PerfDocument) -> str:
        return "Edit a note on the sheet"


class _DeleteSheetNotes:
    type = "sheet.note.delete"

    def apply(
        self, doc: PerfDocument, p: DeleteSheetNotesPayload, ctx: CommandContext
    ) -> PerfDocument:
        if not p.ids:
            raise CommandError("empty-batch", "sheet.note.delete needs at least one note.")
        wanted = set(p.ids)
        kept = tuple(note for note in doc.sheet_notes if note.id not in wanted)
        if len(kept) == len(doc.sheet_notes):
            raise CommandError("unknown-note", "No note on this sheet has any of those ids.")
        return dataclasses.replace(doc, sheet_notes=kept)

    def describe(self, p: DeleteSheetNotesPayload, doc: PerfDocument) -> str:
        return f"Delete {count_noun(len(p.ids), 'note')} from the sheet"


def _label_on_substrate(at: HoleCoord, offset_x_mm: Mm, offset_y_mm: Mm, board: Board) -> bool:
    """Whether a label's centre is on the board: its hole, and the millimetres off it, inside
    the substrate's edges -- the border counts, past it does not."""
    centre = hole_to_mm(at, board)
    edges = substrate_edges_mm(board)
    x, y = centre.x + offset_x_mm, centre.y + offset_y_mm
    return edges.min_x <= x <= edges.max_x and edges.min_y <= y <= edges.max_y


def _check_board_note(
    text: str,
    size_mm: Mm,
    rotation: int,
    side: str,
    at: HoleCoord,
    board: Board,
    offset_x_mm: Mm = 0.0,
    offset_y_mm: Mm = 0.0,
) -> None:
    """What makes a label a label, asked of both the add and the edit."""
    if not text.strip():
        raise CommandError(
            "empty-text",
            "A label with nothing in it is an invisible thing on the board that still has "
            "to be found to be deleted.",
        )
    if size_mm <= 0:
        raise CommandError("bad-size", "Text height has to be a positive number of mm.")
    if rotation not in VALID_ROTATIONS:
        raise CommandError("invalid-rotation", "A label turns by 0, 90, 180 or 270 degrees.")
    if side not in ("top", "bottom"):
        raise CommandError("invalid-side", 'A label is written on the "top" or the "bottom".')
    assert_hole_on_board(at, board, "A label")
    if not _label_on_substrate(at, offset_x_mm, offset_y_mm, board):
        # Its hole is on the board and the offset carried it off: drawn past the edge in
        # every view, printed off the sheet, and written on nothing.
        raise CommandError(
            "off-board",
            f"A label {offset_x_mm:g} x {offset_y_mm:g} mm from {format_hole(at, board)} is past the "
            "edge of the board, where it would be written on nothing.",
        )


class _AddBoardNote:
    type = "board.note.add"

    def apply(
        self, doc: PerfDocument, p: AddBoardNotePayload, ctx: CommandContext
    ) -> PerfDocument:
        _check_board_note(
            p.text, p.size_mm, p.rotation, p.side, p.at, doc.board, p.offset_x_mm, p.offset_y_mm
        )
        note_id = p.id or ctx.next_id("label")
        if any(note.id == note_id for note in doc.board_notes):
            raise CommandError("duplicate-id", f'A label with id "{note_id}" already exists.')
        note = BoardNote(
            id=note_id,
            text=p.text.strip(),
            at=p.at,
            offset_x_mm=p.offset_x_mm,
            offset_y_mm=p.offset_y_mm,
            size_mm=p.size_mm,
            rotation=p.rotation,
            side=p.side,
        )
        return dataclasses.replace(doc, board_notes=(*doc.board_notes, note))

    def describe(self, p: AddBoardNotePayload, doc: PerfDocument) -> str:
        return f"Write \u201c{p.text.strip()}\u201d on the board at {format_hole(p.at, doc.board)}"


class _UpdateBoardNote:
    type = "board.note.update"

    def apply(
        self, doc: PerfDocument, p: UpdateBoardNotePayload, ctx: CommandContext
    ) -> PerfDocument:
        found = next((note for note in doc.board_notes if note.id == p.id), None)
        if found is None:
            raise CommandError("unknown-label", f'No label on the board with id "{p.id}".')
        changed = dataclasses.replace(
            found,
            text=found.text if p.text is None else p.text.strip(),
            at=found.at if p.at is None else p.at,
            offset_x_mm=found.offset_x_mm if p.offset_x_mm is None else p.offset_x_mm,
            offset_y_mm=found.offset_y_mm if p.offset_y_mm is None else p.offset_y_mm,
            size_mm=found.size_mm if p.size_mm is None else p.size_mm,
            rotation=found.rotation if p.rotation is None else p.rotation,
            side=found.side if p.side is None else p.side,
        )
        _check_board_note(
            changed.text,
            changed.size_mm,
            changed.rotation,
            changed.side,
            changed.at,
            doc.board,
            changed.offset_x_mm,
            changed.offset_y_mm,
        )
        if changed == found:
            raise CommandError("nothing-to-do", "That label is already like that.")
        return dataclasses.replace(
            doc,
            board_notes=tuple(changed if note.id == p.id else note for note in doc.board_notes),
        )

    def describe(self, p: UpdateBoardNotePayload, doc: PerfDocument) -> str:
        return "Edit a label on the board"


class _DeleteBoardNotes:
    type = "board.note.delete"

    def apply(
        self, doc: PerfDocument, p: DeleteBoardNotesPayload, ctx: CommandContext
    ) -> PerfDocument:
        if not p.ids:
            raise CommandError("empty-batch", "board.note.delete needs at least one label.")
        wanted = set(p.ids)
        kept = tuple(note for note in doc.board_notes if note.id not in wanted)
        if len(kept) == len(doc.board_notes):
            raise CommandError("unknown-label", "No label on this board has any of those ids.")
        return dataclasses.replace(doc, board_notes=kept)

    def describe(self, p: DeleteBoardNotesPayload, doc: PerfDocument) -> str:
        return f"Delete {count_noun(len(p.ids), 'label')} from the board"


def _pin_name(node: NetNode) -> str:
    return f"{node.component_ref}.{node.pin}"


class _ImportNetlist:
    type = "netlist.import"

    def apply(
        self, doc: PerfDocument, p: ImportNetlistPayload, ctx: CommandContext
    ) -> PerfDocument:
        seen: set[str] = set()
        for net in p.nets:
            if net.id in seen:
                raise CommandError("duplicate-net-id", f'Duplicate net id "{net.id}".')
            seen.add(net.id)
        # Replaces the schematic intent wholesale. Placement and routing are
        # untouched: re-importing after a schematic edit must not throw away the
        # board.
        return dataclasses.replace(doc, nets=tuple(p.nets))

    def describe(self, p: ImportNetlistPayload, doc: PerfDocument) -> str:
        return f"Import netlist ({len(p.nets)} nets)"


# ---------------------------------------------------------------------------
# Net commands: the schematic's intent, stated by hand
# ---------------------------------------------------------------------------
#
# For a long time ``netlist.import`` was the ONLY way a net could enter a document, which
# quietly made KiCad a prerequisite for the whole tool. Nobody reaches for a schematic
# capture package to wire up four parts on a scrap of perfboard, and without a net there
# is no ratsnest, so autoroute, LVS and the guide's continuity tests all had nothing to
# work from. These five commands are the same intent, entered by hand.
#
# The import stays as it is: it REPLACES the netlist wholesale, because that is what
# re-exporting from a schematic means. These edit it in place.


class _AddNet:
    type = "net.add"

    def apply(self, doc: PerfDocument, p: AddNetPayload, ctx: CommandContext) -> PerfDocument:
        name = assert_net_name_free(doc, p.name)
        if p.net_class not in ("power", "ground", "signal"):
            raise CommandError(
                "invalid-net-class",
                f'A net is "power", "ground" or "signal"; got "{p.net_class}".',
            )
        assert_electrical(p.current_a, p.voltage_v)
        assert_preferred_side(p.preferred_side)
        nodes = assert_pins_free(doc, p.nodes, joining=None)

        id_ = p.id if p.id is not None else ctx.next_id("net")
        if any(n.id == id_ for n in doc.nets):
            raise CommandError("duplicate-id", f'A net with id "{id_}" already exists.')

        net = Net(
            id=id_,
            name=name,
            nodes=nodes,
            net_class=p.net_class,
            current_a=p.current_a,
            voltage_v=p.voltage_v,
            preferred_side=p.preferred_side,
        )
        return dataclasses.replace(doc, nets=(*doc.nets, net))

    def describe(self, p: AddNetPayload, doc: PerfDocument) -> str:
        pins = f" with {count_noun(len(p.nodes), 'pin')}" if p.nodes else ""
        return f"Add {p.net_class} net {p.name.strip()}{pins}"


class _UpdateNet:
    type = "net.update"

    def apply(self, doc: PerfDocument, p: UpdateNetPayload, ctx: CommandContext) -> PerfDocument:
        existing = require_net(doc, p.id)
        name = existing.name if p.name is None else assert_net_name_free(doc, p.name, ignoring=p.id)
        net_class = existing.net_class if p.net_class is None else p.net_class
        if net_class not in ("power", "ground", "signal"):
            raise CommandError(
                "invalid-net-class", f'A net is "power", "ground" or "signal"; got "{net_class}".'
            )
        current_a = existing.current_a if isinstance(p.current_a, _Keep) else p.current_a
        voltage_v = existing.voltage_v if isinstance(p.voltage_v, _Keep) else p.voltage_v
        assert_electrical(current_a, voltage_v)
        preferred_side = (
            existing.preferred_side if isinstance(p.preferred_side, _Keep) else p.preferred_side
        )
        assert_preferred_side(preferred_side)

        nets = tuple(
            dataclasses.replace(
                net,
                name=name,
                net_class=net_class,
                current_a=current_a,
                voltage_v=voltage_v,
                preferred_side=preferred_side,
            )
            if net.id == p.id
            else net
            for net in doc.nets
        )
        # A port names its net (``SheetPort``), so a renamed net takes its ports with it.
        return dataclasses.replace(
            doc, nets=nets, sheet_ports=_renamed_ports(doc, existing.name, name)
        )

    def describe(self, p: UpdateNetPayload, doc: PerfDocument) -> str:
        existing = next((n for n in doc.nets if n.id == p.id), None)
        was = existing.name if existing is not None else p.id
        if p.name is not None and p.name.strip() != was:
            return f"Rename net {was} to {p.name.strip()}"
        if p.net_class is not None:
            return f"Make {was} a {p.net_class} net"
        return f"Update net {was}"


class _DeleteNet:
    """Forget what a net was FOR. The copper laid for it stays on the board.

    A conductor's ``net_id`` is a claim on an intent -- "I am part of this net's routing"
    -- and that claim is the one reference in the document that would be left dangling by
    a delete, so it is cleared here in the same step. The consequence is deliberate and
    worth stating: that copper becomes indistinguishable from hand-drawn work, which is
    exactly what re-route and the stale-conductor sweep both promise never to touch. There
    is no longer an intent to route it against, so nothing may act on it unasked.
    """

    type = "net.delete"

    def apply(self, doc: PerfDocument, p: DeleteNetPayload, ctx: CommandContext) -> PerfDocument:
        require_net(doc, p.id)
        conductors = tuple(
            dataclasses.replace(c, net_id=None) if c.net_id == p.id else c for c in doc.conductors
        )
        return dataclasses.replace(
            doc, nets=tuple(n for n in doc.nets if n.id != p.id), conductors=conductors
        )

    def describe(self, p: DeleteNetPayload, doc: PerfDocument) -> str:
        existing = next((n for n in doc.nets if n.id == p.id), None)
        name = existing.name if existing is not None else p.id
        freed = sum(1 for c in doc.conductors if c.net_id == p.id)
        if freed == 1:
            return f"Delete net {name} (1 conductor keeps its copper)"
        if freed:
            return f"Delete net {name} ({freed} conductors keep their copper)"
        return f"Delete net {name}"


class _MergeNets:
    """Join one net into another, as one step.

    THE NET THAT STAYS IS THE ONE NAMED. ``into`` keeps its id, name and class; the merged
    net's pins are added after its own, and a current, a voltage or a face ``into`` does not
    declare is taken from the net that went, so no check the merged net was under is lost
    with it.

    ITS COPPER BECOMES THE SURVIVOR'S. Every conductor that claimed the merged net
    (``net_id``), on every board of a system, now claims ``into``: nothing is moved or
    deleted, and re-route treats it as ``into``'s routing. The board does not yet JOIN the two
    pieces -- it was laid for two nets -- and that is not hidden: connectivity extracts what
    the copper connects, so LVS reports ``into`` split in two and the ratsnest draws the link
    still to be made, until somebody wires it.

    A SUPPLY AND ITS GROUND ARE NEVER JOINED (``model.shorts_supplies``, the predicate ERC's
    ``supply-on-wrong-net`` reads): that is a short, not a connection, and the refusal says
    how to move a single pin across instead. Two supplies of one class (+5V and VCC) are not
    refused, as ERC does not report them: they are often one rail under two names.
    """

    type = "net.merge"

    def apply(self, doc: PerfDocument, p: MergeNetsPayload, ctx: CommandContext) -> PerfDocument:
        gone = require_net(doc, p.id)
        kept = require_net(doc, p.into)
        if gone.id == kept.id:
            raise CommandError("same-net", f"{kept.name} cannot be joined into itself.")
        return _merged_nets(doc, gone, kept)

    def describe(self, p: MergeNetsPayload, doc: PerfDocument) -> str:
        gone = next((n for n in doc.nets if n.id == p.id), None)
        kept = next((n for n in doc.nets if n.id == p.into), None)
        return (
            f"Join net {gone.name if gone else p.id} into {kept.name if kept else p.into}"
        )


def _merged_nets(doc: PerfDocument, gone: Net, kept: Net) -> PerfDocument:
    """``gone`` joined into ``kept``, as ``net.merge`` and a wire drawn between them join
    it: see ``_MergeNets``. A supply and its ground are refused."""
    if shorts_supplies(gone.net_class, kept.net_class):
        raise CommandError(
            "two-supplies",
            f"{gone.name} and {kept.name} are a supply and a ground: joining them would "
            f"short one to the other. To move a single pin across, disconnect it from its "
            f"net first.",
        )
    held = set(kept.nodes)
    merged = dataclasses.replace(
        kept,
        nodes=kept.nodes + tuple(node for node in gone.nodes if node not in held),
        current_a=kept.current_a if kept.current_a is not None else gone.current_a,
        voltage_v=kept.voltage_v if kept.voltage_v is not None else gone.voltage_v,
        preferred_side=(
            kept.preferred_side if kept.preferred_side is not None else gone.preferred_side
        ),
    )
    nets = tuple(merged if net.id == kept.id else net for net in doc.nets if net.id != gone.id)

    def claimed(conductors: tuple[Conductor, ...]) -> tuple[Conductor, ...]:
        if not any(c.net_id == gone.id for c in conductors):
            return conductors
        return tuple(
            dataclasses.replace(c, net_id=kept.id) if c.net_id == gone.id else c
            for c in conductors
        )

    return dataclasses.replace(
        doc,
        nets=nets,
        # A port naming the net that went names the one that stayed, as its copper does.
        sheet_ports=_renamed_ports(doc, gone.name, kept.name),
        conductors=claimed(doc.conductors),
        boards=tuple(
            dataclasses.replace(extra, conductors=claimed(extra.conductors))
            if any(c.net_id == gone.id for c in extra.conductors)
            else extra
            for extra in doc.boards
        ),
    )


class _ConnectPins:
    type = "net.connect"

    def apply(self, doc: PerfDocument, p: ConnectPinsPayload, ctx: CommandContext) -> PerfDocument:
        require_net(doc, p.id)
        if not p.nodes:
            raise CommandError(
                "empty-batch",
                "net.connect needs at least one pin; an empty batch would put a no-op in "
                "the undo history.",
            )
        nodes = assert_pins_free(doc, p.nodes, joining=p.id)
        name = assert_net_name_free(doc, p.rename, ignoring=p.id) if p.rename else None
        if p.net_class is not None and p.net_class not in ("power", "ground", "signal"):
            raise CommandError(
                "invalid-net-class",
                f'A net is "power", "ground" or "signal"; got "{p.net_class}".',
            )
        nets = tuple(
            dataclasses.replace(
                net,
                nodes=net.nodes + nodes,
                name=name if name is not None else net.name,
                net_class=p.net_class if p.net_class is not None else net.net_class,
            )
            if net.id == p.id
            else net
            for net in doc.nets
        )
        return dataclasses.replace(doc, nets=nets)

    def describe(self, p: ConnectPinsPayload, doc: PerfDocument) -> str:
        if p.label:
            return p.label
        existing = next((n for n in doc.nets if n.id == p.id), None)
        name = p.rename or (existing.name if existing is not None else p.id)
        if len(p.nodes) == 1:
            node = p.nodes[0]
            return f"Connect {node.component_ref.strip()}.{node.pin.strip()} to {name}"
        return f"Connect {len(p.nodes)} pins to {name}"


class _DisconnectPins:
    type = "net.disconnect"

    def apply(
        self, doc: PerfDocument, p: DisconnectPinsPayload, ctx: CommandContext
    ) -> PerfDocument:
        existing = require_net(doc, p.id)
        if not p.nodes:
            raise CommandError(
                "empty-batch",
                "net.disconnect needs at least one pin; an empty batch would put a no-op "
                "in the undo history.",
            )
        wanted = {(node.component_ref.strip(), node.pin.strip()) for node in p.nodes}
        held = {(node.component_ref, node.pin) for node in existing.nodes}
        missing = sorted(f"{ref}.{pin}" for ref, pin in wanted - held)
        if missing:
            raise CommandError(
                "pin-not-on-net",
                f'Net "{existing.name}" does not have pin(s) {", ".join(missing)}.',
            )

        kept = tuple(
            node for node in existing.nodes if (node.component_ref, node.pin) not in wanted
        )
        nets = tuple(
            dataclasses.replace(net, nodes=kept) if net.id == p.id else net for net in doc.nets
        )
        return dataclasses.replace(doc, nets=nets)

    def describe(self, p: DisconnectPinsPayload, doc: PerfDocument) -> str:
        if p.label:
            return p.label
        existing = next((n for n in doc.nets if n.id == p.id), None)
        name = existing.name if existing is not None else p.id
        if len(p.nodes) == 1:
            node = p.nodes[0]
            return f"Disconnect {node.component_ref.strip()}.{node.pin.strip()} from {name}"
        return f"Disconnect {len(p.nodes)} pins from {name}"


class _SwapPins:
    type = "net.swapPins"

    def apply(
        self, doc: PerfDocument, p: SwapPinsPayload, ctx: CommandContext
    ) -> PerfDocument:
        ref = p.ref.strip()
        pin_a = p.pin_a.strip()
        pin_b = p.pin_b.strip()
        if not ref or not pin_a or not pin_b:
            raise CommandError("invalid-payload", "net.swapPins needs ref, pin_a, and pin_b.")
        if pin_a == pin_b:
            return doc

        def _swap_node(node: NetNode) -> NetNode:
            if node.component_ref != ref:
                return node
            if node.pin == pin_a:
                return NetNode(component_ref=ref, pin=pin_b)
            if node.pin == pin_b:
                return NetNode(component_ref=ref, pin=pin_a)
            return node

        nets = tuple(
            dataclasses.replace(net, nodes=tuple(_swap_node(n) for n in net.nodes))
            for net in doc.nets
        )
        return dataclasses.replace(doc, nets=nets)

    def describe(self, p: SwapPinsPayload, doc: PerfDocument) -> str:
        return f"Swap pins {p.pin_a.strip()} and {p.pin_b.strip()} on {p.ref.strip()}"


class _InsertInLine:
    type = "part.insertInLine"

    def apply(
        self, doc: PerfDocument, p: InsertInLinePayload, ctx: CommandContext
    ) -> PerfDocument:
        pin = NetNode(p.pin.component_ref.strip(), p.pin.pin.strip())
        net = next((net for net in doc.nets if pin in net.nodes), None)
        if net is None:
            raise CommandError(
                "pin-not-on-net",
                f"{pin.component_ref}.{pin.pin} is on no net, so there is nothing to put a part in line with.",
            )
        ref = p.part.ref.strip()
        # Off the net first, so that the name free for the new net is asked of the net it leaves.
        doc = _DisconnectPins().apply(doc, DisconnectPinsPayload(id=net.id, nodes=(pin,)), ctx)
        doc = _AddPart().apply(doc, p.part, ctx)
        doc = _ConnectPins().apply(
            doc, ConnectPinsPayload(id=net.id, nodes=(NetNode(ref, p.near_pin.strip()),)), ctx
        )
        return _AddNet().apply(
            doc,
            AddNetPayload(name=next_net_name(doc), nodes=(NetNode(ref, p.far_pin.strip()), pin)),
            ctx,
        )

    def describe(self, p: InsertInLinePayload, doc: PerfDocument) -> str:
        what = f"{p.part.ref.strip()} {p.part.value}".strip()
        return f"Put {what} in line with {p.pin.component_ref.strip()}.{p.pin.pin.strip()}"


class _PowerPart:
    type = "part.power"

    def apply(self, doc: PerfDocument, p: PowerPartPayload, ctx: CommandContext) -> PerfDocument:
        if not p.wirings:
            raise CommandError("empty-batch", "part.power needs a supply or a ground to wire.")
        for part in p.parts:
            doc = _AddPart().apply(doc, part, ctx)
        if p.leaving:
            off, joined = set(p.leaving), {wiring.net_id for wiring in p.wirings}
            nets = []
            for net in doc.nets:
                left = tuple(node for node in net.nodes if node not in off)
                if len(left) == len(net.nodes):
                    nets.append(net)
                elif len(left) > 1 or net.id in joined or _is_spoken_of(doc, net):
                    nets.append(dataclasses.replace(net, nodes=left))
            doc = dataclasses.replace(doc, nets=tuple(nets))
        for wiring in p.wirings:
            if wiring.net_id is not None:
                doc = _ConnectPins().apply(
                    doc,
                    ConnectPinsPayload(id=wiring.net_id, nodes=wiring.nodes, net_class=wiring.net_class),
                    ctx,
                )
            else:
                doc = _AddNet().apply(
                    doc,
                    AddNetPayload(name=wiring.name, net_class=wiring.net_class, nodes=wiring.nodes),
                    ctx,
                )
        return doc

    def describe(self, p: PowerPartPayload, doc: PerfDocument) -> str:
        first = p.wirings[0]
        if p.bus_of:
            return f"Connect {p.ref.strip()} to the I2C of {p.bus_of.strip()}"
        if p.signals_of:
            return f"Connect {p.ref.strip()} to {p.signals_of.strip()}"
        if first.net_class == "ground":
            return f"Connect {p.ref.strip()} to {first.name}"
        if p.gives:
            return f"Feed {first.name} from {p.ref.strip()}"
        return f"Power {p.ref.strip()} from {first.name}"


class _InsertSnippet:
    type = "snippet.insert"

    def apply(
        self, doc: PerfDocument, p: InsertSnippetPayload, ctx: CommandContext
    ) -> PerfDocument:
        if not p.parts:
            raise CommandError(
                "empty-batch",
                "snippet.insert needs at least one part.",
            )
        current = _AddParts().apply(doc, AddPartsPayload(parts=p.parts, label=p.name), ctx)
        for net_payload in p.new_nets:
            current = _AddNet().apply(current, net_payload, ctx)
        for conn_payload in p.connect_existing:
            current = _ConnectPins().apply(current, conn_payload, ctx)
        return current

    def describe(self, p: InsertSnippetPayload, doc: PerfDocument) -> str:
        if p.brings_power:
            return f"Bring the power in with {p.parts[0].ref}"
        count = len(p.parts)
        return f"Insert circuit block '{p.name}' ({count} {'part' if count == 1 else 'parts'})"


class _AddCut:
    type = "cut.add"

    def apply(self, doc: PerfDocument, p: AddCutPayload, ctx: CommandContext) -> PerfDocument:
        if doc.board.type != "stripboard":
            raise CommandError(
                "not-stripboard",
                f"This board is {doc.board.type}, which has no tracks to cut.",
            )
        assert_hole_on_board(p.at, doc.board, "Cut")
        if any(cut.at == p.at for cut in doc.cuts):
            raise CommandError(
                "duplicate-cut", f"The track at {format_hole(p.at, doc.board)} is already cut."
            )
        id_ = p.id if p.id is not None else ctx.next_id("cut")
        if any(c.id == id_ for c in doc.cuts):
            raise CommandError("duplicate-id", f'A cut with id "{id_}" already exists.')
        cut = TrackCut(id=id_, at=p.at)
        return dataclasses.replace(doc, cuts=(*doc.cuts, cut))

    def describe(self, p: AddCutPayload, doc: PerfDocument) -> str:
        return f"Cut track at {format_hole(p.at, doc.board)}"


class _ApplyStripboardPlan:
    """A planned set of cuts and links as one step -- and, on a breadboard, a planned set
    of jumpers: a board that joins its own holes is wired by one command, so the window,
    the MCP server and an undo treat the two alike (``breadroute.py``)."""

    type = "stripboard.apply"

    def apply(
        self, doc: PerfDocument, p: ApplyStripboardPlanPayload, ctx: CommandContext
    ) -> PerfDocument:
        if has_breadboard_pattern(doc.board):
            if p.cuts:
                raise CommandError(
                    "breadboard", "A breadboard has no tracks to cut; its clips are fixed."
                )
        elif doc.board.type != "stripboard":
            raise CommandError(
                "not-stripboard",
                f"This board is {doc.board.type}, which has no tracks to cut or link.",
            )
        if not p.cuts and not p.conductors and not p.remove_ids:
            raise CommandError(
                "nothing-to-apply",
                "stripboard.apply needs a cut or a link; an empty plan would put a no-op "
                "on the undo stack.",
            )
        if p.remove_ids:
            present = {c.id for c in doc.conductors}
            missing = [id_ for id_ in p.remove_ids if id_ not in present]
            if missing:
                raise CommandError(
                    "conductor-not-found", f'No conductor with id "{missing[0]}".'
                )
            gone = set(p.remove_ids)
            doc = dataclasses.replace(
                doc, conductors=tuple(c for c in doc.conductors if c.id not in gone)
            )
        if p.cut_ids is not None and len(p.cut_ids) != len(p.cuts):
            raise CommandError(
                "id-count-mismatch", f"Got {len(p.cut_ids)} id(s) for {len(p.cuts)} cut(s)."
            )
        if p.conductor_ids is not None and len(p.conductor_ids) != len(p.conductors):
            raise CommandError(
                "id-count-mismatch",
                f"Got {len(p.conductor_ids)} id(s) for {len(p.conductors)} conductor(s).",
            )

        taken_cut_ids = {cut.id for cut in doc.cuts}
        cut_at = {(cut.at.col, cut.at.row) for cut in doc.cuts}
        cuts: list[TrackCut] = []
        for index, at in enumerate(p.cuts):
            assert_hole_on_board(at, doc.board, "Cut")
            if (at.col, at.row) in cut_at:
                # Cutting a hole that is already cut is a no-op the caller did not mean:
                # the plan was made against a different board than the one in front of it.
                raise CommandError(
                    "duplicate-cut", f"The track at {format_hole(at, doc.board)} is already cut."
                )
            cut_at.add((at.col, at.row))
            id_ = p.cut_ids[index] if p.cut_ids is not None else ctx.next_id("cut")
            if id_ in taken_cut_ids:
                raise CommandError("duplicate-id", f'A cut with id "{id_}" already exists.')
            taken_cut_ids.add(id_)
            cuts.append(TrackCut(id=id_, at=at))

        # The cuts join the document before the copper is checked against it, so a link
        # is validated against the board it will actually be soldered to.
        with_cuts = dataclasses.replace(doc, cuts=doc.cuts + tuple(cuts))

        taken_conductor_ids = _existing_conductor_ids(with_cuts)
        prepared: list[Conductor] = []
        for index, spec in enumerate(p.conductors):
            id_ = p.conductor_ids[index] if p.conductor_ids is not None else ctx.next_id("cond")
            prepared.append(_prepare_conductor(with_cuts, spec, id_, taken_conductor_ids))

        return dataclasses.replace(
            with_cuts, conductors=with_cuts.conductors + tuple(prepared)
        )

    def describe(self, p: ApplyStripboardPlanPayload, doc: PerfDocument) -> str:
        if p.label:
            return p.label
        if has_breadboard_pattern(doc.board):
            return f"Fit {count_noun(len(p.conductors), 'jumper')}"
        return (
            f"Cut {count_noun(len(p.cuts), 'track')} and fit "
            f"{count_noun(len(p.conductors), 'link')}"
        )


class _DeleteCut:
    type = "cut.delete"

    def apply(self, doc: PerfDocument, p: DeleteCutPayload, ctx: CommandContext) -> PerfDocument:
        if not any(c.id == p.id for c in doc.cuts):
            raise CommandError("cut-not-found", f'No cut with id "{p.id}".')
        return dataclasses.replace(doc, cuts=tuple(c for c in doc.cuts if c.id != p.id))

    def describe(self, p: DeleteCutPayload, doc: PerfDocument) -> str:
        return f"Remove cut {p.id}"


class _AddMountingHole:
    """Drill a screw hole through the board.

    Notice what is NOT checked here. A mounting bore destroys the copper on its own pad
    and on its orthogonal neighbours, so drilling one under a placed component leaves
    pins sitting on pads that no longer exist -- and this command allows it. That is the
    division this module's header sets out: the result is still a perfectly well-formed
    document describing a board somebody has made a mistake on, which is DRC's subject
    (``mounting-hole-conflict``), not a command's. Refusing it here would also make the
    obvious order of work -- place the holes, then move the parts off them -- impossible.
    """

    type = "mounting-hole.add"

    def apply(
        self, doc: PerfDocument, p: AddMountingHolePayload, ctx: CommandContext
    ) -> PerfDocument:
        refuse_on_breadboard(doc.board, "mounting holes")
        assert_hole_on_board(p.at, doc.board, "Mounting hole")
        if not (p.diameter > 0):
            raise CommandError(
                "invalid-mounting-hole", "A mounting hole needs a positive diameter."
            )
        if p.head_diameter < p.diameter:
            raise CommandError(
                "invalid-mounting-hole",
                f"A screw head ({p.head_diameter} mm) cannot be smaller than the hole it goes "
                f"through ({p.diameter} mm).",
            )
        id_ = p.id if p.id is not None else ctx.next_id("mh")
        if any(m.id == id_ for m in doc.mounting_holes):
            raise CommandError("duplicate-id", f'A mounting hole with id "{id_}" already exists.')
        if any(m.at == p.at for m in doc.mounting_holes):
            raise CommandError(
                "duplicate-mounting-hole",
                f"There is already a mounting hole at {format_hole(p.at, doc.board)}.",
            )
        hole = MountingHole(
            id=id_,
            at=p.at,
            offset_x_mm=p.offset_x_mm,
            offset_y_mm=p.offset_y_mm,
            diameter=p.diameter,
            head_diameter=p.head_diameter,
        )
        return dataclasses.replace(doc, mounting_holes=(*doc.mounting_holes, hole))

    def describe(self, p: AddMountingHolePayload, doc: PerfDocument) -> str:
        return f"Drill {p.diameter} mm mounting hole at {format_hole(p.at, doc.board)}"


class _AddMountingHoles:
    type = "mounting-hole.addMany"

    def apply(
        self, doc: PerfDocument, p: AddMountingHolesPayload, ctx: CommandContext
    ) -> PerfDocument:
        if not p.ats:
            raise CommandError("nothing-to-add", "No mounting holes were given.")
        refuse_on_breadboard(doc.board, "mounting holes")
        if p.ids is not None and len(p.ids) != len(p.ats):
            raise CommandError(
                "id-count-mismatch",
                f"{len(p.ids)} id(s) were supplied for {len(p.ats)} mounting hole(s).",
            )
        if p.offsets is not None and len(p.offsets) != len(p.ats):
            raise CommandError(
                "offset-count-mismatch",
                f"{len(p.offsets)} offset(s) were supplied for {len(p.ats)} mounting hole(s).",
            )
        if not (p.diameter > 0):
            raise CommandError(
                "invalid-mounting-hole", "A mounting hole needs a positive diameter."
            )
        if p.head_diameter < p.diameter:
            raise CommandError(
                "invalid-mounting-hole",
                f"A screw head ({p.head_diameter} mm) cannot be smaller than the hole it goes "
                f"through ({p.diameter} mm).",
            )

        # All-or-nothing: validated in full before anything is added, so a rejected batch
        # leaves the document exactly as it was rather than half-drilled.
        taken_ids = {m.id for m in doc.mounting_holes}
        taken_holes = {(m.at.col, m.at.row) for m in doc.mounting_holes}
        added: list[MountingHole] = []
        for index, at in enumerate(p.ats):
            assert_hole_on_board(at, doc.board, "Mounting hole")
            if (at.col, at.row) in taken_holes:
                raise CommandError(
                    "duplicate-mounting-hole",
                    f"There is already a mounting hole at {format_hole(at, doc.board)}.",
                )
            taken_holes.add((at.col, at.row))
            id_ = p.ids[index] if p.ids is not None else ctx.next_id("mh")
            if id_ in taken_ids:
                raise CommandError(
                    "duplicate-id", f'A mounting hole with id "{id_}" already exists.'
                )
            taken_ids.add(id_)
            offset = p.offsets[index] if p.offsets is not None else (0.0, 0.0)
            added.append(
                MountingHole(
                    id=id_,
                    at=at,
                    offset_x_mm=offset[0],
                    offset_y_mm=offset[1],
                    diameter=p.diameter,
                    head_diameter=p.head_diameter,
                )
            )
        return dataclasses.replace(doc, mounting_holes=doc.mounting_holes + tuple(added))

    def describe(self, p: AddMountingHolesPayload, doc: PerfDocument) -> str:
        if p.label:
            return p.label
        return f"Drill {len(p.ats)} mounting holes"


class _DeleteMountingHole:
    type = "mounting-hole.delete"

    def apply(
        self, doc: PerfDocument, p: DeleteMountingHolePayload, ctx: CommandContext
    ) -> PerfDocument:
        if not any(m.id == p.id for m in doc.mounting_holes):
            raise CommandError("mounting-hole-not-found", f'No mounting hole with id "{p.id}".')
        return dataclasses.replace(
            doc, mounting_holes=tuple(m for m in doc.mounting_holes if m.id != p.id)
        )

    def describe(self, p: DeleteMountingHolePayload, doc: PerfDocument) -> str:
        return f"Remove mounting hole {p.id}"


class _AddEdgeConnector:
    type = "edge-connector.add"

    def apply(
        self, doc: PerfDocument, p: AddEdgeConnectorPayload, ctx: CommandContext
    ) -> PerfDocument:
        board = doc.board
        refuse_edge_connectors(board)
        if not _is_plain_int(p.start) or not _is_plain_int(p.count) or p.start < 0 or p.count < 1:
            raise CommandError(
                "invalid-edge-connector",
                "An edge connector needs a non-negative start and at least one finger.",
            )
        limit = board.cols if p.edge in ("top", "bottom") else board.rows
        if p.start + p.count > limit:
            raise CommandError(
                "invalid-edge-connector",
                f"A {p.count}-finger run starting at index {p.start} runs past the {limit} "
                f"positions along the {p.edge} edge.",
            )
        # Both of these are integrity, not taste. A finger as wide as the pitch is not a
        # finger, it is one piece of copper across two nets; a finger longer than the
        # pitch reaches the next hole in and joins two rows. The model has no way to
        # express either, so it must not be able to hold one.
        if not (0 < p.finger_width < board.pitch):
            raise CommandError(
                "invalid-edge-connector",
                f"Finger width must be positive and under the {board.pitch} mm pitch, else "
                f"neighbouring fingers touch; got {p.finger_width} mm.",
            )
        # Measured from the board's edge, so both bounds come from where the first hole
        # actually sits: a finger shorter than the margin never reaches its own hole, and
        # one longer than half a pitch past it starts eating the next row's pad. On a
        # flush-cut board those work out to "more than half a pitch, at most a pitch".
        if p.outside is not True and p.outside is not False:
            raise CommandError("invalid-edge-connector", "outside is true or false.")
        room = outside_finger_room_mm(board, p.edge)
        if p.outside and room < OUTSIDE_FINGER_MIN_MM:
            raise CommandError(
                "invalid-edge-connector",
                f"The {p.edge} border has no room for a finger outside the grid: the board's "
                f"edge is {board_edge_margin_mm(board, edge_axis(p.edge)):g} mm from the "
                "outermost holes. Put the strip on the holes instead, or give the board a border.",
            )
        if p.outside and p.finger_length is not None and not (0 < p.finger_length <= room):
            raise CommandError(
                "invalid-edge-connector",
                f"An outside finger reaches in from the board edge and must be over 0 mm and at "
                f"most {room:g} mm, short of the outermost pads; got {p.finger_length:g} mm.",
            )
        # Both measured across THIS edge: the margin was the horizontal one and the longest
        # the bottom edge's, which agreed on the portrait boards and refused every finger on
        # the left of a landscape one.
        margin = board_edge_margin_mm(board, edge_axis(p.edge))
        longest = default_finger_length_mm(board, p.edge)
        length = p.finger_length if p.finger_length is not None else longest
        if not p.outside and not (margin < length <= longest):
            raise CommandError(
                "invalid-edge-connector",
                f"Finger length is measured in from the board edge and must be over "
                f"{margin:g} mm (to reach its own hole) and at most {longest:g} mm (before it "
                f"reaches the next hole in); got {length:g} mm.",
            )

        id_ = p.id if p.id is not None else ctx.next_id("ec")
        if any(e.id == id_ for e in doc.edge_connectors):
            raise CommandError("duplicate-id", f'An edge connector with id "{id_}" already exists.')

        connector = EdgeConnector(
            id=id_,
            edge=p.edge,
            start=p.start,
            count=p.count,
            finger_width=p.finger_width,
            finger_length=p.finger_length,
            face=p.face,
            outside=p.outside,
        )
        # Two fingers on one hole is one pad claimed twice, and everything downstream --
        # the renderer, the gap maths -- would silently use whichever came first.
        taken = {
            (h.col, h.row)
            for existing in doc.edge_connectors
            for h in edge_connector_holes(existing, board)
        }
        clash = next(
            (h for h in edge_connector_holes(connector, board) if (h.col, h.row) in taken), None
        )
        if clash is not None:
            raise CommandError(
                "overlapping-edge-connector",
                f"Another edge connector already has a finger at {format_hole(clash, board)}.",
            )
        return dataclasses.replace(doc, edge_connectors=(*doc.edge_connectors, connector))

    def describe(self, p: AddEdgeConnectorPayload, doc: PerfDocument) -> str:
        return f"Add {p.count}-finger edge connector on the {p.edge} edge"


class _UpdateMountingHole:
    """Change one mounting hole -- where it is, how far into the border, its bore and its
    screw head -- as ONE undo step, where it was a delete and an add.

    Refused for exactly what ``mounting-hole.add`` refuses, BY ITS CODE: the hole as it
    would be is handed to that command with the old one out of the way, so the two cannot
    drift into checking different things. It keeps its id and its place in the list."""

    type = "mounting-hole.update"

    def apply(
        self, doc: PerfDocument, p: UpdateMountingHolePayload, ctx: CommandContext
    ) -> PerfDocument:
        old = next((m for m in doc.mounting_holes if m.id == p.id), None)
        if old is None:
            raise CommandError("mounting-hole-not-found", f'No mounting hole with id "{p.id}".')
        checked = _AddMountingHole().apply(
            dataclasses.replace(
                doc, mounting_holes=tuple(m for m in doc.mounting_holes if m.id != p.id)
            ),
            AddMountingHolePayload(
                at=old.at if p.at is None else p.at,
                offset_x_mm=old.offset_x_mm if p.offset_x_mm is None else p.offset_x_mm,
                offset_y_mm=old.offset_y_mm if p.offset_y_mm is None else p.offset_y_mm,
                diameter=old.diameter if p.diameter is None else p.diameter,
                head_diameter=old.head_diameter if p.head_diameter is None else p.head_diameter,
                id=old.id,
            ),
            ctx,
        )
        changed = checked.mounting_holes[-1]
        return dataclasses.replace(
            doc,
            mounting_holes=tuple(changed if m.id == p.id else m for m in doc.mounting_holes),
        )

    def describe(self, p: UpdateMountingHolePayload, doc: PerfDocument) -> str:
        old = next((m for m in doc.mounting_holes if m.id == p.id), None)
        where = format_hole(old.at, doc.board) if old is not None else p.id
        return f"Change the mounting hole at {where}"


class _UpdateEdgeConnector:
    """Move or resize one edge connector -- its edge, its first finger, how many -- as ONE
    undo step. Refused for exactly what ``edge-connector.add`` refuses, by its code, with
    the old one out of the way; everything else about it (shape, inset, face, which side
    of the border) stays its own. A finger length set for one edge is not carried to
    another, whose margins differ: there it is the length that edge implies."""

    type = "edge-connector.update"

    def apply(
        self, doc: PerfDocument, p: UpdateEdgeConnectorPayload, ctx: CommandContext
    ) -> PerfDocument:
        old = next((c for c in doc.edge_connectors if c.id == p.id), None)
        if old is None:
            raise CommandError("edge-connector-not-found", f'No edge connector with id "{p.id}".')
        edge = old.edge if p.edge is None else p.edge
        start = old.start if p.start is None else p.start
        count = old.count if p.count is None else p.count
        length = old.finger_length if edge == old.edge else None
        _AddEdgeConnector().apply(
            dataclasses.replace(
                doc, edge_connectors=tuple(c for c in doc.edge_connectors if c.id != p.id)
            ),
            AddEdgeConnectorPayload(
                edge=edge,
                start=start,
                count=count,
                finger_width=old.finger_width,
                finger_length=length,
                face=old.face,
                id=old.id,
                outside=old.outside,
            ),
            ctx,
        )
        changed = dataclasses.replace(
            old, edge=edge, start=start, count=count, finger_length=length
        )
        return dataclasses.replace(
            doc,
            edge_connectors=tuple(changed if c.id == p.id else c for c in doc.edge_connectors),
        )

    def describe(self, p: UpdateEdgeConnectorPayload, doc: PerfDocument) -> str:
        return f"Change edge connector {p.id}"


class _DeleteEdgeConnector:
    type = "edge-connector.delete"

    def apply(
        self, doc: PerfDocument, p: DeleteEdgeConnectorPayload, ctx: CommandContext
    ) -> PerfDocument:
        if not any(e.id == p.id for e in doc.edge_connectors):
            raise CommandError("edge-connector-not-found", f'No edge connector with id "{p.id}".')
        return dataclasses.replace(
            doc, edge_connectors=tuple(e for e in doc.edge_connectors if e.id != p.id)
        )

    def describe(self, p: DeleteEdgeConnectorPayload, doc: PerfDocument) -> str:
        return f"Remove edge connector {p.id}"


class _SetHeightLimit:
    type = "height-limit.set"

    def apply(
        self, doc: PerfDocument, p: SetHeightLimitPayload, ctx: CommandContext
    ) -> PerfDocument:
        if p.height_limit_mm is not None and not (p.height_limit_mm > 0):
            raise CommandError(
                "invalid-height-limit",
                f"A height limit must be a positive number of millimetres; got "
                f"{p.height_limit_mm}. Pass null to remove the limit instead.",
            )
        return dataclasses.replace(doc, height_limit_mm=p.height_limit_mm)

    def describe(self, p: SetHeightLimitPayload, doc: PerfDocument) -> str:
        if p.height_limit_mm is None:
            return "Remove the build height limit"
        return f"Limit build height to {p.height_limit_mm:g} mm"


class _SetBodyClearance:
    type = "body-clearance.set"

    def apply(
        self, doc: PerfDocument, p: SetBodyClearancePayload, ctx: CommandContext
    ) -> PerfDocument:
        value = p.body_clearance_mm
        if value is not None:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise CommandError(
                    "invalid-body-clearance",
                    f"A body clearance is a number of millimetres or null; got {value!r}.",
                )
            problem = body_clearance_problem(float(value))
            if problem is not None:
                raise CommandError("invalid-body-clearance", problem)
            value = float(value)
        return dataclasses.replace(doc, body_clearance_mm=value)

    def describe(self, p: SetBodyClearancePayload, doc: PerfDocument) -> str:
        if p.body_clearance_mm is None:
            return "Judge parts by their courtyards"
        return f"Judge parts by their bodies, {p.body_clearance_mm:g} mm apart"


class _RenameDocument:
    """Name the board.

    A COMMAND, not a field the host writes on the way to disk like ``meta.modified``:
    the name is something somebody chose and can see, on the guide's cover and the
    sheet's title, so changing it is an edit -- one step on the undo stack, and the same
    step whether a person typed it or the host named the board after its file.
    """

    type = "document.rename"

    def apply(
        self, doc: PerfDocument, p: RenameDocumentPayload, ctx: CommandContext
    ) -> PerfDocument:
        name = p.name.strip() if isinstance(p.name, str) else ""
        if not name:
            raise CommandError("empty-name", "A board needs a name; it cannot be blank.")
        return dataclasses.replace(doc, meta=dataclasses.replace(doc.meta, name=name))

    def describe(self, p: RenameDocumentPayload, doc: PerfDocument) -> str:
        return f"Name the board {p.name.strip()!r}"


# ---------------------------------------------------------------------------
# Several boards
# ---------------------------------------------------------------------------
#
# A system is one document (docs/ARCHITECTURE.md, "Several boards are one document, and each
# is seen alone"). Every command above is a command on ONE board, and stays one: ``board.on``
# hands it the board's own view (``system.board_document``) and merges what it did back, so
# not one of them learns that a second board exists. The three after it make, name and
# remove the boards themselves.


@dataclass(frozen=True, slots=True)
class OnBoardPayload:
    """A board command, done on one board of the system: ``type`` and ``payload`` are the
    command exactly as it is dispatched on a board alone."""

    board: BoardId
    type: str
    payload: Any


@dataclass(frozen=True, slots=True)
class AddBoardPayload:
    """A new board for the system, after every other. ``id`` is generated when left out."""

    board: Board
    name: str
    id: BoardId | None = None


@dataclass(frozen=True, slots=True)
class RenameBoardPayload:
    board: BoardId
    name: str


@dataclass(frozen=True, slots=True)
class DeleteBoardPayload:
    """Take a board out of the system. Its parts go back to the design, wired as they were
    (``component.unplace``), and its copper goes with it."""

    board: BoardId


#: The commands about the SYSTEM rather than one board, which are not done on a board.
SYSTEM_COMMANDS = frozenset(
    {
        "board.on",
        "board.add",
        "board.rename",
        "board.delete",
        "cable.add",
        "cable.update",
        "cable.delete",
        "component.moveToBoard",
        "enclosure.set",
    }
)

#: The commands about the DESIGN -- the parts not yet on a board, the nets, the sheet, the
#: document's name -- which every board shares. Done on the document itself, never on a
#: board: on one board's view a symbol whose part is on another board is a part nobody has.
DESIGN_COMMANDS = frozenset(
    {
        "document.rename",
        "net.add",
        "net.connect",
        "net.delete",
        "net.disconnect",
        "net.merge",
        "net.swapPins",
        "net.update",
        "netlist.import",
        "part.add",
        "part.addMany",
        "part.delete",
        "part.deleteMany",
        "part.insertInLine",
        "part.power",
        "part.refreshMany",
        "part.renumber",
        "part.update",
        "sheet.align",
        "sheet.arrange",
        "sheet.loose.add",
        "sheet.loose.delete",
        "sheet.loose.extend",
        "sheet.loose.reshape",
        "sheet.note.add",
        "sheet.note.delete",
        "sheet.note.update",
        "sheet.paste",
        "sheet.port.add",
        "sheet.port.delete",
        "sheet.port.link",
        "sheet.port.move",
        "sheet.wire",
        "sheet.wire.cut",
        "sheet.wire.reconnect",
        "sheet.wire.delete",
        "sheet.wire.reshape",
        "snippet.insert",
        "symbol.auto",
        "symbol.move",
    }
)

type CommandScope = Literal["system", "design", "board"]


def command_scope(type_: str) -> CommandScope:
    """Whose a command is: the system's (boards and cables), the design's, or a board's --
    every other one, done on one board's view through ``board.on``. ``test_system`` holds
    every registered command to one of the three, so a new command is one somebody has to
    place."""
    if type_ in SYSTEM_COMMANDS:
        return "system"
    if type_ in DESIGN_COMMANDS:
        return "design"
    return "board"


def _board_command(type_: str) -> CommandDefinition[Any]:
    if command_scope(type_) == "board":
        for definition in STANDARD_COMMANDS:
            if definition.type == type_:
                return definition
    if command_scope(type_) == "design":
        raise CommandError(
            "unknown-command",
            f"{type_!r} is a command on the design, which every board shares: dispatch it on "
            f"the document, not on a board.",
        )
    raise CommandError(
        "unknown-command", f"{type_!r} is not a command that can be done on one board."
    )


def _require_board(doc: PerfDocument, board_id: BoardId) -> None:
    if board_id not in board_ids(doc):
        raise CommandError("unknown-board", f"There is no board {board_id!r} in this document.")


def _holders(doc: PerfDocument) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """Who holds each reference and each id of the system: a board by name, the design, or
    a cable."""
    refs: dict[str, list[str]] = {}
    ids: dict[str, list[str]] = {}
    for board_id, component in placed_components(doc):
        where = f"one on {board_title(doc, board_id)}"
        refs.setdefault(component.ref, []).append(where)
        ids.setdefault(component.id, []).append(where)
    for part in doc.parts:
        refs.setdefault(part.ref, []).append("one in the design")
        ids.setdefault(part.id, []).append("one in the design")
    for cable in doc.cables:
        refs.setdefault(cable.ref, []).append("a cable")
    return refs, ids


def _assert_one_system(before: PerfDocument, after: PerfDocument) -> None:
    """What no single board can see: a reference or an id now held twice in the system --
    on two boards, or on a board and in the design -- and a cable left to nowhere.

    Only what the command MADE is refused. A duplicated reference is a warning at load, as
    it is on one board, and a file that opened with one must not refuse every command after
    it; a cable's problems are refused at load, so ``before`` has none to excuse."""
    refs_before, ids_before = _holders(before)
    refs_after, ids_after = _holders(after)
    for ref, holders in sorted(refs_after.items()):
        if len(holders) > 1 and len(holders) > len(refs_before.get(ref, ())):
            raise CommandError(
                "duplicate-ref",
                f'"{ref}" would name two things in the system: {" and ".join(holders)}.',
            )
    for id_, holders in sorted(ids_after.items()):
        if len(holders) > 1 and len(holders) > len(ids_before.get(id_, ())):
            raise CommandError(
                "duplicate-id", f"The id {id_!r} would be held twice: {' and '.join(holders)}."
            )
    # A part a cable is fitted to cannot leave its board while the cable is: taking it off,
    # deleting it or moving it to the design would leave a cable to nowhere.
    for cable in after.cables:
        if (problem := cable_problem(after, cable)) is not None:
            raise CommandError("cable-end", f"{problem} Take {cable.ref} off it first.")


class _OnTheSystem:
    """A board command dispatched on the document itself rather than through ``board.on``:
    done to the first board's fields exactly as it always was -- and, on a document of
    several boards or with a cable, checked against the system afterwards, as ``board.on``
    checks what it merges. On one board it is the command, untouched, so nothing a single
    board does moves."""

    def __init__(self, inner: CommandDefinition[Any]) -> None:
        self._inner = inner
        self.type = inner.type

    def apply(self, doc: PerfDocument, payload: Any, ctx: CommandContext) -> PerfDocument:
        after = self._inner.apply(doc, payload, ctx)
        _assert_rails_stand(doc, after)
        if doc.boards or doc.cables or after.boards or after.cables:
            _assert_one_system(doc, after)
        return after

    def describe(self, payload: Any, doc: PerfDocument) -> str:
        return self._inner.describe(payload, doc)


def _assert_rails_stand(before: PerfDocument, after: PerfDocument) -> None:
    """Refuse a change that takes a finger out from under the solder laid on it.

    Every command that can do so -- a resized or retyped board, a connector edited or
    deleted, a bore drilled into a finger, a preset applied -- is checked here, after the
    fact, rather than each one learning about rails: a rail stood on a finger that was
    there before, and must stand on one that is there after, off the grid. Grown by a row,
    the bottom fingers' row would be a row of the grid, and the rail a run nobody laid.
    Solder already off the board before (a hand-edited file) is DRC's to report and does
    not block anything else."""
    if (
        after.board is before.board
        and after.edge_connectors is before.edge_connectors
        and after.mounting_holes is before.mounting_holes
    ):
        return
    railed = [
        (cond, hole)
        for cond in after.conductors
        for hole in cond.path
        if not is_inside_board(hole, before.board)
    ]
    if not railed:
        return
    was = finger_cells(before)
    now = finger_cells(after)
    for cond, hole in railed:
        key = hole_key(hole)
        if key not in was:
            continue
        cell = now.get(key)
        if (
            cell is not None
            and not is_inside_board(hole, after.board)
            and finger_holds(cell, cond.kind, cond.side)
        ):
            continue
        raise CommandError(
            "would-strand-conductor",
            f"Conductor {cond.id} is laid on the finger at {format_hole(hole, before.board)}, "
            f"which this change takes away. Delete the solder on it first.",
        )


class _OnBoard:
    """Any board command, on one board of the system: done to that board's view of the
    system and merged back, then checked against the whole system."""

    type = "board.on"

    def apply(self, doc: PerfDocument, p: OnBoardPayload, ctx: CommandContext) -> PerfDocument:
        _require_board(doc, p.board)
        inner = _board_command(p.type)
        seen = board_document(doc, p.board)
        merged = merge_board(doc, p.board, inner.apply(seen, p.payload, ctx))
        _assert_one_system(doc, merged)
        return merged

    def describe(self, p: OnBoardPayload, doc: PerfDocument) -> str:
        inner = _board_command(p.type)
        what = inner.describe(p.payload, board_document(doc, p.board))
        return f"{what} on {board_title(doc, p.board)}"


class _AddBoard:
    type = "board.add"

    def apply(self, doc: PerfDocument, p: AddBoardPayload, ctx: CommandContext) -> PerfDocument:
        # Blank is a board nobody has named yet: it is called by its place,
        # "Board 3" (``system.board_title``), until somebody does.
        name = p.name.strip() if isinstance(p.name, str) else ""
        board_id = p.id if p.id is not None else ctx.next_id("board")
        if board_id in board_ids(doc):
            raise CommandError("duplicate-id", f"There is already a board {board_id!r}.")
        # The board is refused exactly what board.set refuses, by board.set itself on a
        # board with nothing on it yet.
        set_board.apply(create_empty_document(doc.meta), SetBoardPayload(board=p.board), ctx)
        return dataclasses.replace(
            doc, boards=(*doc.boards, ExtraBoard(id=board_id, name=name, board=p.board))
        )

    def describe(self, p: AddBoardPayload, doc: PerfDocument) -> str:
        name = p.name.strip() if isinstance(p.name, str) else ""
        return f"Add the board {name!r}" if name else "Add a board"


class _RenameBoard:
    type = "board.rename"

    def apply(self, doc: PerfDocument, p: RenameBoardPayload, ctx: CommandContext) -> PerfDocument:
        _require_board(doc, p.board)
        # Blank takes the name away: the board is called by its place again.
        name = p.name.strip() if isinstance(p.name, str) else ""
        if p.board == FIRST_BOARD:
            # The first board's own name, beside the document's rather than instead of it.
            return dataclasses.replace(doc, board_name=name)
        return dataclasses.replace(
            doc,
            boards=tuple(
                dataclasses.replace(extra, name=name) if extra.id == p.board else extra
                for extra in doc.boards
            ),
        )

    def describe(self, p: RenameBoardPayload, doc: PerfDocument) -> str:
        name = p.name.strip() if isinstance(p.name, str) else ""
        return f"Name the board {name!r}" if name else f"Unname {board_title(doc, p.board)}"


class _DeleteBoard:
    type = "board.delete"

    def apply(self, doc: PerfDocument, p: DeleteBoardPayload, ctx: CommandContext) -> PerfDocument:
        _require_board(doc, p.board)
        if p.board == FIRST_BOARD:
            raise CommandError(
                "first-board",
                "The first board is the document itself and cannot be taken out of it.",
            )
        reaching = [c.ref for c in doc.cables if p.board in (c.a.board, c.b.board)]
        if reaching:
            raise CommandError(
                "cable-end",
                f"{', '.join(reaching)} reach{'es' if len(reaching) == 1 else ''} this board; "
                f"take {'it' if len(reaching) == 1 else 'them'} off first.",
            )
        seen = board_document(doc, p.board)
        for component in seen.components:
            seen = unplace_component.apply(seen, UnplaceComponentPayload(id=component.id), ctx)
        # Back into the design: the board's view now holds its parts in ``parts``.
        merged = merge_board(doc, p.board, seen)
        return dataclasses.replace(
            merged, boards=tuple(extra for extra in merged.boards if extra.id != p.board)
        )

    def describe(self, p: DeleteBoardPayload, doc: PerfDocument) -> str:
        return f"Remove the board {board_title(doc, p.board)!r}"



@dataclass(frozen=True, slots=True)
class MoveToBoardPayload:
    """A placed part to another board of the system, its first pin at ``anchor`` there.

    ``conductor_ids`` is the copper on its old board that ran to it
    (``occupancy.conductors_touching``), taken off with it so nothing is left ending in an
    empty hole -- named by the caller, as ``component.deleteMany`` takes the copper chosen
    with the parts, because which copper runs to a pin is the footprint's to say and a
    command has no footprint lookup. Its own lead bends go with it whatever is named.
    """

    id: ComponentId
    board: BoardId
    anchor: HoleCoord
    conductor_ids: tuple[ConductorId, ...] = ()


class _MoveToBoard:
    type = "component.moveToBoard"

    def apply(self, doc: PerfDocument, p: MoveToBoardPayload, ctx: CommandContext) -> PerfDocument:
        _require_board(doc, p.board)
        source = board_of(doc, p.id)
        if source is None:
            raise CommandError("unknown-component", f"No part with id {p.id!r} is on a board.")
        if source == p.board:
            raise CommandError(
                "same-board", "The part is on that board already: move it there instead."
            )
        old = board_document(doc, source)
        part = next(c for c in old.components if c.id == p.id)
        if part.locked:
            raise CommandError("component-locked", f"{part.ref} is locked.")
        on_old = {c.id for c in old.conductors}
        missing = [cid for cid in p.conductor_ids if cid not in on_old]
        if missing:
            raise CommandError(
                "unknown-conductor",
                f"{', '.join(missing)} {'is' if len(missing) == 1 else 'are'} not on "
                f"{board_title(doc, source)}.",
            )
        taken = set(p.conductor_ids)
        left = dataclasses.replace(
            old,
            components=tuple(c for c in old.components if c.id != p.id),
            conductors=tuple(
                c
                for c in old.conductors
                if c.id not in taken
                and not (c.kind == "lead-bend" and getattr(c, "component_id", None) == p.id)
            ),
        )
        moved = merge_board(doc, source, left)
        new = board_document(moved, p.board)
        assert_hole_on_board(p.anchor, new.board, f"Pin 1 of {part.ref} at")
        arrived = dataclasses.replace(
            new, components=(*new.components, dataclasses.replace(part, anchor=p.anchor))
        )
        placed = merge_board(moved, p.board, arrived)
        # A cable fitted to the part goes with it: its end names the part's board, and the
        # part is on another one now.
        def follow(end: CableEnd) -> CableEnd:
            return CableEnd(p.board, end.connector) if end == CableEnd(source, p.id) else end

        return dataclasses.replace(
            placed,
            cables=tuple(
                dataclasses.replace(cable, a=follow(cable.a), b=follow(cable.b))
                for cable in placed.cables
            ),
        )

    def describe(self, p: MoveToBoardPayload, doc: PerfDocument) -> str:
        source = board_of(doc, p.id)
        part = (
            next((c for c in board_document(doc, source).components if c.id == p.id), None)
            if source is not None
            else None
        )
        ref = part.ref if part is not None else p.id
        text = f"Move {ref} to the board {board_title(doc, p.board)}"
        if p.conductor_ids:
            count = len(p.conductor_ids)
            text += f", taking off {count} conductor{'' if count == 1 else 's'} that ran to it"
        return text


@dataclass(frozen=True, slots=True)
class AddCablePayload:
    """A cable between two connectors; its id is generated when left out (``cable.id`` is
    ignored then)."""

    cable: Cable


@dataclass(frozen=True, slots=True)
class UpdateCablePayload:
    """The cable with this id, as given -- its ends, wires, length and note."""

    cable: Cable


@dataclass(frozen=True, slots=True)
class DeleteCablePayload:
    id: str


@dataclass(frozen=True, slots=True)
class SetEnclosurePayload:
    """The case the build goes in with every hole in it, or ``None`` to take it out."""

    enclosure: Enclosure | None


def _check_cable(doc: PerfDocument, cable: Cable, *, ignoring: str | None = None) -> None:
    """What ``cable.add`` and ``cable.update`` refuse: the cable rule
    (``system.cable_problem``) and a reference somebody else has -- another cable, or a part
    on any board or in the design, since a reference is the one language every list speaks."""
    if (problem := cable_problem(doc, cable)) is not None:
        raise CommandError("invalid-cable", problem)
    ref = cable.ref.strip()
    if any(other.ref == ref and other.id != ignoring for other in doc.cables):
        raise CommandError("duplicate-ref", f'A cable with ref "{ref}" is already in the system.')
    for board_id in board_ids(doc):
        if any(c.ref == ref for c in board_document(doc, board_id).components):
            raise CommandError("duplicate-ref", f'A part with ref "{ref}" is on a board.')
    if any(part.ref == ref for part in doc.parts):
        raise CommandError("duplicate-ref", f'A part with ref "{ref}" is in the design.')


class _AddCable:
    type = "cable.add"

    def apply(self, doc: PerfDocument, p: AddCablePayload, ctx: CommandContext) -> PerfDocument:
        cable = dataclasses.replace(p.cable, id=ctx.next_id("cable"), ref=p.cable.ref.strip())
        if any(other.id == cable.id for other in doc.cables):
            raise CommandError("duplicate-id", f"There is already a cable {cable.id!r}.")
        _check_cable(doc, cable)
        return dataclasses.replace(doc, cables=(*doc.cables, cable))

    def describe(self, p: AddCablePayload, doc: PerfDocument) -> str:
        return f"Add the cable {p.cable.ref.strip()}"


class _UpdateCable:
    type = "cable.update"

    def apply(self, doc: PerfDocument, p: UpdateCablePayload, ctx: CommandContext) -> PerfDocument:
        if not any(other.id == p.cable.id for other in doc.cables):
            raise CommandError("unknown-cable", f"There is no cable {p.cable.id!r}.")
        cable = dataclasses.replace(p.cable, ref=p.cable.ref.strip())
        _check_cable(doc, cable, ignoring=cable.id)
        return dataclasses.replace(
            doc, cables=tuple(cable if other.id == cable.id else other for other in doc.cables)
        )

    def describe(self, p: UpdateCablePayload, doc: PerfDocument) -> str:
        return f"Change the cable {p.cable.ref.strip()}"


class _DeleteCable:
    type = "cable.delete"

    def apply(self, doc: PerfDocument, p: DeleteCablePayload, ctx: CommandContext) -> PerfDocument:
        if not any(other.id == p.id for other in doc.cables):
            raise CommandError("unknown-cable", f"There is no cable {p.id!r}.")
        return dataclasses.replace(doc, cables=tuple(c for c in doc.cables if c.id != p.id))

    def describe(self, p: DeleteCablePayload, doc: PerfDocument) -> str:
        ref = next((c.ref for c in doc.cables if c.id == p.id), p.id)
        return f"Remove the cable {ref}"


class _SetEnclosure:
    type = "enclosure.set"

    def apply(self, doc: PerfDocument, p: SetEnclosurePayload, ctx: CommandContext) -> PerfDocument:
        if p.enclosure is not None:
            if (problem := enclosure_problem(p.enclosure)) is not None:
                raise CommandError("invalid-enclosure", problem)
            ids = {part.id for part in circuit_parts(doc)}
            if any(hole.part and hole.part not in ids for hole in p.enclosure.holes):
                raise CommandError("unknown-component", "A hole is for a part this document does not have.")
        return dataclasses.replace(doc, enclosure=p.enclosure)

    def describe(self, p: SetEnclosurePayload, doc: PerfDocument) -> str:
        if p.enclosure is None:
            return "Take away the case"
        return "Lay out the case" if doc.enclosure is None else "Change the case"


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

place_component: CommandDefinition[PlaceComponentPayload] = _PlaceComponent()
place_block: CommandDefinition[PlaceBlockPayload] = _PlaceBlock()
move_component: CommandDefinition[MoveComponentPayload] = _MoveComponent()
move_components: CommandDefinition[MoveComponentsPayload] = _MoveComponents()
rotate_component: CommandDefinition[RotateComponentPayload] = _RotateComponent()
mirror_component: CommandDefinition[MirrorComponentPayload] = _MirrorComponent()
update_component: CommandDefinition[UpdateComponentPayload] = _UpdateComponent()
delete_component: CommandDefinition[DeleteComponentPayload] = _DeleteComponent()
rotate_components: CommandDefinition[RotateComponentsPayload] = _RotateComponents()
mirror_components: CommandDefinition[MirrorComponentsPayload] = _MirrorComponents()
set_component_side: CommandDefinition[SetComponentSidePayload] = _SetComponentSide()
place_off_board: CommandDefinition[PlaceOffBoardPayload] = _PlaceOffBoard()
set_component_sides: CommandDefinition[SetComponentSidesPayload] = _SetComponentSides()
update_components: CommandDefinition[UpdateComponentsPayload] = _UpdateComponents()
lock_components: CommandDefinition[LockComponentsPayload] = _LockComponents()
delete_components: CommandDefinition[DeleteComponentsPayload] = _DeleteComponents()
unplace_component: CommandDefinition[UnplaceComponentPayload] = _UnplaceComponent()
add_part: CommandDefinition[AddPartPayload] = _AddPart()
add_parts: CommandDefinition[AddPartsPayload] = _AddParts()
update_part: CommandDefinition[UpdatePartPayload] = _UpdatePart()
refresh_parts: CommandDefinition[RefreshPartsPayload] = _RefreshParts()
delete_part: CommandDefinition[DeletePartPayload] = _DeletePart()
delete_parts: CommandDefinition[DeletePartsPayload] = _DeleteParts()
place_parts: CommandDefinition[PlacePartsPayload] = _PlaceParts()
move_symbols: CommandDefinition[MoveSymbolsPayload] = _MoveSymbols()
auto_symbols: CommandDefinition[AutoSymbolsPayload] = _AutoSymbols()
arrange_sheet_cmd: CommandDefinition[ArrangeSheetPayload] = _ArrangeSheet()
draw_sheet_wire: CommandDefinition[DrawSheetWirePayload] = _DrawSheetWire()
delete_sheet_wires: CommandDefinition[DeleteSheetWiresPayload] = _DeleteSheetWires()
cut_sheet_wires: CommandDefinition[CutSheetWiresPayload] = _CutSheetWires()
reshape_sheet_wire: CommandDefinition[ReshapeSheetWirePayload] = _ReshapeSheetWire()
reconnect_sheet_wire: CommandDefinition[ReconnectSheetWirePayload] = _ReconnectSheetWire()
add_sheet_port: CommandDefinition[AddSheetPortPayload] = _AddSheetPort()
link_sheet_port: CommandDefinition[LinkSheetPortPayload] = _LinkSheetPort()
move_sheet_port: CommandDefinition[MoveSheetPortPayload] = _MoveSheetPort()
delete_sheet_ports: CommandDefinition[DeleteSheetPortsPayload] = _DeleteSheetPorts()
add_loose_wire: CommandDefinition[AddLooseWirePayload] = _AddLooseWire()
reshape_loose_wire: CommandDefinition[ReshapeLooseWirePayload] = _ReshapeLooseWire()
delete_loose_wires: CommandDefinition[DeleteLooseWiresPayload] = _DeleteLooseWires()
extend_loose_wire: CommandDefinition[ExtendLooseWirePayload] = _ExtendLooseWire()
paste_sheet: CommandDefinition[PasteSheetPayload] = _PasteSheet()
align_sheet: CommandDefinition[AlignSheetPayload] = _AlignSheet()
renumber_parts: CommandDefinition[RenumberPartsPayload] = _RenumberParts()
add_sheet_note: CommandDefinition[AddSheetNotePayload] = _AddSheetNote()
update_sheet_note: CommandDefinition[UpdateSheetNotePayload] = _UpdateSheetNote()
delete_sheet_notes: CommandDefinition[DeleteSheetNotesPayload] = _DeleteSheetNotes()
add_board_note: CommandDefinition[AddBoardNotePayload] = _AddBoardNote()
update_board_note: CommandDefinition[UpdateBoardNotePayload] = _UpdateBoardNote()
delete_board_notes: CommandDefinition[DeleteBoardNotesPayload] = _DeleteBoardNotes()
add_conductor: CommandDefinition[AddConductorPayload] = _AddConductor()
add_conductors: CommandDefinition[AddConductorsPayload] = _AddConductors()
set_conductor_path: CommandDefinition[SetConductorPathPayload] = _SetConductorPath()
delete_conductor: CommandDefinition[DeleteConductorPayload] = _DeleteConductor()
delete_conductors: CommandDefinition[DeleteConductorsPayload] = _DeleteConductors()
replace_conductors: CommandDefinition[ReplaceConductorsPayload] = _ReplaceConductors()
rearrange: CommandDefinition[RearrangePayload] = _Rearrange()
set_board: CommandDefinition[SetBoardPayload] = _SetBoard()
apply_board_preset: CommandDefinition[ApplyBoardPresetPayload] = _ApplyBoardPreset()
import_netlist: CommandDefinition[ImportNetlistPayload] = _ImportNetlist()
add_net: CommandDefinition[AddNetPayload] = _AddNet()
update_net: CommandDefinition[UpdateNetPayload] = _UpdateNet()
delete_net: CommandDefinition[DeleteNetPayload] = _DeleteNet()
merge_nets: CommandDefinition[MergeNetsPayload] = _MergeNets()
connect_pins: CommandDefinition[ConnectPinsPayload] = _ConnectPins()
disconnect_pins: CommandDefinition[DisconnectPinsPayload] = _DisconnectPins()
swap_pins: CommandDefinition[SwapPinsPayload] = _SwapPins()
insert_in_line: CommandDefinition[InsertInLinePayload] = _InsertInLine()
power_part: CommandDefinition[PowerPartPayload] = _PowerPart()
insert_snippet: CommandDefinition[InsertSnippetPayload] = _InsertSnippet()
add_cut: CommandDefinition[AddCutPayload] = _AddCut()
apply_stripboard_plan: CommandDefinition[ApplyStripboardPlanPayload] = _ApplyStripboardPlan()
delete_cut: CommandDefinition[DeleteCutPayload] = _DeleteCut()
add_mounting_hole: CommandDefinition[AddMountingHolePayload] = _AddMountingHole()
add_mounting_holes: CommandDefinition[AddMountingHolesPayload] = _AddMountingHoles()
delete_mounting_hole: CommandDefinition[DeleteMountingHolePayload] = _DeleteMountingHole()
add_edge_connector: CommandDefinition[AddEdgeConnectorPayload] = _AddEdgeConnector()
delete_edge_connector: CommandDefinition[DeleteEdgeConnectorPayload] = _DeleteEdgeConnector()
update_mounting_hole: CommandDefinition[UpdateMountingHolePayload] = _UpdateMountingHole()
update_edge_connector: CommandDefinition[UpdateEdgeConnectorPayload] = _UpdateEdgeConnector()
set_height_limit: CommandDefinition[SetHeightLimitPayload] = _SetHeightLimit()
set_body_clearance: CommandDefinition[SetBodyClearancePayload] = _SetBodyClearance()
rename_document: CommandDefinition[RenameDocumentPayload] = _RenameDocument()
on_board: CommandDefinition[OnBoardPayload] = _OnBoard()
add_board: CommandDefinition[AddBoardPayload] = _AddBoard()
rename_board: CommandDefinition[RenameBoardPayload] = _RenameBoard()
delete_board: CommandDefinition[DeleteBoardPayload] = _DeleteBoard()
move_to_board: CommandDefinition[MoveToBoardPayload] = _MoveToBoard()
add_cable: CommandDefinition[AddCablePayload] = _AddCable()
update_cable: CommandDefinition[UpdateCablePayload] = _UpdateCable()
delete_cable: CommandDefinition[DeleteCablePayload] = _DeleteCable()
set_enclosure: CommandDefinition[SetEnclosurePayload] = _SetEnclosure()

# Typed with Any because CommandDefinition's payload is contravariant, so a specific
# command is deliberately NOT assignable to CommandDefinition[object]. See the note on
# TPayload in command.py.
_COMMANDS: tuple[CommandDefinition[Any], ...] = (
    place_component,
    place_block,
    move_component,
    move_components,
    rotate_component,
    mirror_component,
    update_component,
    delete_component,
    rotate_components,
    mirror_components,
    set_component_side,
    set_component_sides,
    place_off_board,
    update_components,
    lock_components,
    delete_components,
    unplace_component,
    add_part,
    add_parts,
    update_part,
    refresh_parts,
    delete_part,
    delete_parts,
    place_parts,
    move_symbols,
    draw_sheet_wire,
    delete_sheet_wires,
    cut_sheet_wires,
    reshape_sheet_wire,
    reconnect_sheet_wire,
    add_sheet_port,
    link_sheet_port,
    move_sheet_port,
    delete_sheet_ports,
    add_loose_wire,
    reshape_loose_wire,
    delete_loose_wires,
    extend_loose_wire,
    paste_sheet,
    align_sheet,
    renumber_parts,
    add_sheet_note,
    update_sheet_note,
    delete_sheet_notes,
    add_board_note,
    update_board_note,
    delete_board_notes,
    auto_symbols,
    arrange_sheet_cmd,
    add_conductor,
    add_conductors,
    set_conductor_path,
    delete_conductor,
    delete_conductors,
    replace_conductors,
    rearrange,
    set_board,
    apply_board_preset,
    import_netlist,
    add_net,
    update_net,
    delete_net,
    merge_nets,
    connect_pins,
    disconnect_pins,
    swap_pins,
    insert_in_line,
    power_part,
    insert_snippet,
    add_cut,
    apply_stripboard_plan,
    delete_cut,
    add_mounting_hole,
    add_mounting_holes,
    delete_mounting_hole,
    add_edge_connector,
    delete_edge_connector,
    update_mounting_hole,
    update_edge_connector,
    set_height_limit,
    set_body_clearance,
    rename_document,
    on_board,
    add_board,
    rename_board,
    delete_board,
    add_cable,
    update_cable,
    delete_cable,
    set_enclosure,
    move_to_board,
)

#: Every command the bus knows. A board command is registered inside ``_OnTheSystem``, so
#: one dispatched on a system document is checked against the system, whichever host sent
#: it; ``board.on`` finds it here too and runs it on a board's view, where the check has
#: nothing to say.
STANDARD_COMMANDS: tuple[CommandDefinition[Any], ...] = tuple(
    definition if definition.type in SYSTEM_COMMANDS else _OnTheSystem(definition)
    for definition in _COMMANDS
)


def create_standard_registry() -> CommandRegistry:
    """A registry with every standard command registered."""
    registry = CommandRegistry()
    for definition in STANDARD_COMMANDS:
        registry.register(definition)
    return registry


# ---------------------------------------------------------------------------
# A stock board, as one fact
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class LeftOffBoard:
    """What a board change leaves no room for, short of a part: the conductors through a
    hole the new grid does not have or laid on a finger it is not sold with, the track cuts
    off it, and the labels it no longer holds.

    ONE FACT, TWO CONSUMERS. The window asks with these counts and ``board.applyPreset``
    with ``take_up`` removes exactly these, so the question cannot promise less than the
    command takes. A board trial (``boardfit.try_board``) judges a board with the copper
    stripped, so the window offered boards the command then refused over a wire left on the
    board from before: "Conductor cond-133 passes through L23", as the whole answer.
    """

    conductor_ids: tuple[str, ...] = ()
    cut_ids: tuple[str, ...] = ()
    note_ids: tuple[str, ...] = ()

    def __bool__(self) -> bool:
        return bool(self.conductor_ids or self.cut_ids or self.note_ids)


def left_off_board(doc: PerfDocument, payload: ApplyBoardPresetPayload) -> LeftOffBoard:
    """What ``board.applyPreset`` of ``payload`` would refuse over, short of a part --
    each test the one ``board.set`` and ``_assert_rails_stand`` make, on the same holes."""
    new = payload.board
    after = dataclasses.replace(
        doc,
        board=new,
        edge_connectors=tuple(payload.edge_connectors),
        mounting_holes=tuple(payload.mounting_holes),
    )
    was = finger_cells(doc)
    now = finger_cells(after)

    def stranded(cond: Conductor) -> bool:
        for hole in cond.path:
            if is_inside_board(hole, doc.board):
                if not is_inside_board(hole, new):
                    return True
                continue
            key = hole_key(hole)
            if key not in was:
                continue  # off the board before: DRC's to report, as the rail check says
            cell = now.get(key)
            if cell is None or is_inside_board(hole, new) or not finger_holds(
                cell, cond.kind, cond.side
            ):
                return True
        return False

    return LeftOffBoard(
        conductor_ids=tuple(c.id for c in doc.conductors if stranded(c)),
        cut_ids=tuple(cut.id for cut in doc.cuts if not is_inside_board(cut.at, new)),
        note_ids=tuple(
            note.id
            for note in doc.board_notes
            if not is_inside_board(note.at, new)
            or not _label_on_substrate(note.at, note.offset_x_mm, note.offset_y_mm, new)
        ),
    )


def _without(doc: PerfDocument, left: LeftOffBoard) -> PerfDocument:
    if not left:
        return doc
    conductors = set(left.conductor_ids)
    cuts = set(left.cut_ids)
    notes = set(left.note_ids)
    return dataclasses.replace(
        doc,
        conductors=tuple(c for c in doc.conductors if c.id not in conductors),
        cuts=tuple(c for c in doc.cuts if c.id not in cuts),
        board_notes=tuple(n for n in doc.board_notes if n.id not in notes),
    )


def count_noun(count: int, noun: str) -> str:
    """``count`` and ``noun`` the way English says them: "1 part", "3 parts". An undo label
    read "Place and arrange 8 part(s) from the schematic"; ``ui/engine_text`` knows each
    label in both forms, and Turkish says them alike, since it takes the singular after a
    number."""
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


def rename_net_payload(net: Net, name: str) -> UpdateNetPayload:
    """``net.update`` renaming ``net`` to ``name``, and re-classing it with the name while
    its class is still only what the old name implied (``infer_net_class``): N3 renamed GND
    becomes a ground net, and a GND somebody deliberately made a signal stays one when it is
    renamed AGND. Built once, for the Nets panel and for a label on the sheet, so the two
    cannot disagree about whether a rename moves a net's class -- and with it the gauge DRC
    asks for and what auto-wire lays first."""
    follows = net.net_class == infer_net_class(net.name)
    implied = infer_net_class(name)
    return UpdateNetPayload(
        id=net.id,
        name=name,
        net_class=implied if follows and implied != net.net_class else None,
    )


def preset_payload(
    preset: BoardPreset, board: Board, label: str | None = None
) -> ApplyBoardPresetPayload:
    """``board.applyPreset`` for a stock product: the grid, and the finger strips and corner
    screws it is sold with. What the window dispatches, what a board trial is placed on and
    what the size question draws -- built once, so the three cannot describe three boards."""
    return ApplyBoardPresetPayload(
        board=board,
        edge_connectors=preset_edge_connectors(preset, board),
        mounting_holes=preset_mounting_holes(preset, board),
        label=label if label is not None else f"Use a {preset.name} board",
    )


def document_on_preset(
    document: PerfDocument, preset: BoardPreset, board: Board | None = None
) -> PerfDocument:
    """``document`` on a stock board, exactly as the bus would leave it after
    ``board.applyPreset`` -- the same command applied without a history to put it in.

    ``board`` defaults to the preset laid over ``document``'s own board, which keeps its
    type and pad details. Raises ``CommandError`` where the command would refuse: a part
    already on the board that the new grid would strand.
    """
    on = board if board is not None else board_from_preset(preset, document.board)
    return apply_board_preset.apply(
        document,
        preset_payload(preset, on),
        CommandContext(next_id=create_document_id_generator(document)),
    )
