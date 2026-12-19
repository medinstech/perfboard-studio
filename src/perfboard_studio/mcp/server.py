"""Binding the board session to MCP. This file is protocol and nothing else.

Every tool below is two lines: a docstring the model reads to decide whether to call it,
and a call into ``BoardSession``. The behaviour lives there, is plain Python and is
tested without a client -- because a test that needs a live MCP session is testing the
transport, and the interesting failures are never in the transport.

THE STDOUT TRAP (PLAN.md Sec 9.1). On stdio, stdout IS the protocol. One stray print
corrupts the stream and the client reports something baffling and unrelated. So this
module configures logging to stderr before anything else, and nothing anywhere under
``perfboard_studio.mcp`` may print. The engine has no prints; the Qt and VTK imports the
render tools pull in are the real risk, which is another reason they are imported lazily
inside the tools rather than at module scope.

FIFTY-EIGHT TOOLS, against PLAN.md Sec 2's "~25, deliberately narrow", and the overage is
stated rather than hidden. Each tool is a verb an agent cannot compose from the others,
and the surface was trimmed rather than grown: the history listing folded into
``get_status``, and "solder bridge" is not a separate tool from ``add_solder_trace``
because a bridge is a two-pad trace and one concept should not have two names.
``get_board_info`` stayed separate from ``get_status`` for a reason worth knowing --
status runs DRC, LVS and the ratsnest, and an agent that only wants the pitch should not
pay for that.

The most recent two were argued the same way. ``check_heights`` is named in PLAN.md
Sec 9.2 and answers a question no other tool can: how tall the build stands, which is
what decides the enclosure, and which is invisible in both render tools because a part
too tall looks exactly like one that is not. ``set_height_limit`` exists because without
it that limit can only be typed into the GUI, leaving one DRC rule permanently silent
for an agent -- and folding the limit into ``check_heights`` as an argument would make a
read tool mutate the document, off the command bus and outside the undo stack.
``export_step`` finishes that thought: the enclosure is drawn in somebody else's program,
and the STEP model is the board in the form that program reads, with every part as the
room DRC measured it taking. It writes one file and composes from nothing here.

THE MOST RECENT FIVE are the netlist group -- ``create_net``, ``connect_pins``,
``disconnect_pins``, ``update_net``, ``delete_net`` -- and they are the largest single
addition this file has taken, so the case for them is worth stating. Until they existed
``import_netlist`` was the only way a net could enter a document, which meant an agent
could place parts, draw copper and route, but could not produce the INTENT all three are
measured against: on a board that never had a KiCad schematic there was no ratsnest, so
nothing for ``autoroute`` to route and nothing for ``run_lvs`` to check. None of the five
composes from the others -- declaring a net, adding a pin, removing one, renaming and
forgetting are five different verbs -- and ``update_net`` carries the only route in the
whole API to ``current_a`` and ``voltage_v``, which two DRC rules and the guide's wire
gauge are silent without.

``merge_nets`` is the netlist group's sixth verb, and the one the window had and the
server did not: drawing a wire or a label between two nets on the sheet joins them
(``net.merge``). It does not compose from the five. ``connect_pins`` refuses a pin another
net holds, so the only route was ``disconnect_pins`` then ``connect_pins`` per net, two undo
steps with a circuit wrong in between, a net left behind to ``delete_net``, and the current,
voltage and face it declared, and the copper that claimed it, lost on the way.

The newest two are inverses that were missing. ``delete_conductors`` is the only way an
agent can take back a wire it laid other than ``undo``, which reaches the last step only;
``reroute`` and ``remove_stale_conductors`` take only copper that claims a net or no longer
serves one. ``set_component_side`` is the solder side, which a person reaches with one
key and an agent could not reach at all. Turning a part over is not a flag on
``rotate_component``, because one call would then be two decisions and two undo steps. It
replaced ``mirror_component`` one for one, which reflected the pins and left the body on
the component side. The rest of what was asked for in the same issue were parameters, not
tools: ``add_wire(via=...)`` for a bent wire, ``side`` on the two place tools, and a placed
part's value, which ``update_part`` already set.

``set_body_clearance`` is ``set_height_limit``'s argument again (#12). A document may ask
for its parts to be judged by their real bodies instead of their courtyards, and DRC's
rule 1 and the placer both read it; without the tool that choice could only be made in
the GUI, and an agent would see a board judged one way that a person sees judged another.
It is not a parameter on ``set_board``, because it is not the board -- it is kept on the
document so that choosing a board again does not lose it -- and it has nothing to do with
the height limit beside it but the shape of the call.

The two the plan singles out as critical are here and are worth every byte of their
schema: ``render_2d_view``/``render_3d_view``, because an agent editing a board it
cannot see is working blind, and ``snapshot``/``restore``, because it has to be able to
try something drastic and get back out.
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Callable
from typing import Any, get_args

from mcp.server.fastmcp import FastMCP, Image

from perfboard_studio.mcp.session import BoardSession, SessionError, new_board
from perfboard_studio.model import PartSymbol, PinRole
from perfboard_studio.version import __version__

# Before anything else, and to stderr. See the module docstring.
logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="perfboard-studio-mcp: %(message)s")
log = logging.getLogger("perfboard_studio.mcp")

INSTRUCTIONS = f"""\
Perfboard Studio {__version__} — design a circuit on pad-per-hole perfboard, verify it, and
produce a soldering guide.

Holes are addressed like a spreadsheet: column letters then a 1-based row — A1, C7, AC12.
Every tool speaks that language; there are no raw coordinates in this API.

A perfboard connection is not one thing, and choosing between them is most of the craft.
There are six, and they have different costs, limits and failure modes:
  lead-bend           a component's own leg folded over to the next hole. No wire at all.
  solder-trace        adjacent pads joined with solder. Cheap, but orthogonal steps only
                      and it cannot cross anything.
  solder-trace-wired  the same run with a wire spine laid along it: roughly a tenth of
                      the resistance, and far easier to make repeatable.
  bare-wire           tinned wire on the solder side. Cannot cross other copper.
  insulated-wire      may cross anything, at the cost of stripping and preparing it.
  top-jumper          insulated, over the component side. It takes up board space.
Prefer lead bends and traces, then bare wire, then insulated wire. `autoroute` knows this.

A good working order, design first — the order every other EDA tool works in:
  get_status                → where is this board
  add_part                  → the design: one call per part, no holes chosen yet
  create_net / connect_pins → wire it; a part need not be on the board
  run_erc                   → is the circuit right, before there is a board
  place_parts               → the whole design onto the board, one undo step
  optimize_placement        → apply=False first if you want to look
  autoroute                 → reports every connection it could NOT make
  run_drc / run_lvs         → is the board right, and is it the circuit
  generate_guide            → is it buildable, and what is missing
With a circuit that already exists, `import_netlist` replaces the first three steps and
`place_component` puts parts down directly. Use `reroute`, not `autoroute`, after
anything has moved. Take a snapshot before anything drastic; every edit is also undoable
one step at a time.

Nothing here writes to disk unless you name a path.
"""

mcp: FastMCP[Any] = FastMCP("perfboard-studio", instructions=INSTRUCTIONS)
# What `initialize` reports as serverInfo.version. FastMCP takes no version, and the server
# under it then reports the `mcp` library's own -- a client listed "perfboard-studio 1.30.0",
# a release that does not exist. The low-level server has the field; FastMCP never fills it.
mcp._mcp_server.version = __version__

#: One board per server process. See BoardSession for why it is not a workspace of them.
session = BoardSession()


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------


@mcp.tool()
def get_status() -> dict[str, Any]:
    """Where this board stands: part and net counts, ERC, DRC and LVS summaries, how many
    connections are still unrouted, and how deep the undo stack is. Call this first, and
    again after anything that surprises you."""
    return session.get_status()


@mcp.tool()
def get_board_info() -> dict[str, Any]:
    """The board itself: grid size, pitch, thickness, material, and the hole addresses of
    its corners -- and what is on it by id: mounting holes, edge connectors, labels, and
    every conductor as {id, kind, net, side, path}."""
    return session.get_board_info()


@mcp.tool()
def list_components() -> list[dict[str, Any]]:
    """Every part on the board with its reference, value, footprint, anchor hole,
    rotation and whether it is locked."""
    return session.list_components()


@mcp.tool()
def get_component(ref: str) -> dict[str, Any]:
    """One part in full, including which hole each of its pins sits in."""
    return session.get_component(ref)


@mcp.tool()
def get_nets() -> list[dict[str, Any]]:
    """The schematic's nets — what the circuit is SUPPOSED to connect. What the board
    actually connects is a different question; ask get_net_connections."""
    return session.get_nets()


@mcp.tool()
def get_net_connections(name: str) -> dict[str, Any]:
    """What the board actually joins for one net, which pins are still in separate
    islands, and the connections that remain to be made."""
    return session.get_net_connections(name)


@mcp.tool()
def list_catalog(search: str = "", category: str = "") -> list[dict[str, Any]]:
    """Real parts by the name on the bag -- BC547, IRF9540N, 7805, NE555, ESP32-DevKitC --
    each already described: its package, what its datasheet calls each lead, the symbol
    it is drawn as, its value and its reference letter. Pass an id to place_component or
    add_part as `part` and all of that is filled in. `check` says what to verify on the
    part in hand. Categories: transistor, mosfet, regulator, power, diode, led,
    protection, passive, sensor, display, ic, switch, relay, connector, sound, module."""
    return session.list_catalog(search, category)


@mcp.tool()
def list_footprints(search: str = "") -> list[dict[str, Any]]:
    """The parts library. Free text matches the id, the name or the body type — try
    "dip", "resistor", "electrolytic", or leave it empty for all of them.

    A part that is NOT in this list can still be used: ask for one by its
    measurements instead of its name. Placing an id nothing recognises returns the
    grammar for that, which is where it is spelled out rather than here — it is a
    page long and only matters once."""
    return session.list_footprints(search)


# ---------------------------------------------------------------------------
# Seeing
# ---------------------------------------------------------------------------


@mcp.tool()
def render_2d_view(side: str = "top", px_per_mm: int = 12) -> Image:
    """A picture of the board as the editor draws it.

    side="top" is the component side; side="bottom" is the solder side as you would see
    it holding the board up — mirrored, showing pads, cut lead ends and the copper,
    with no component bodies, because on a real board the parts are on the far face.
    """
    png, meta = session.render_2d(side=side, px_per_mm=px_per_mm)
    log.info("rendered 2D %s at %sx%s", meta["side"], meta["width_px"], meta["height_px"])
    return Image(data=png, format="png")


@mcp.tool()
def render_schematic(
    px_per_mm: int = 8,
    page_size: str | None = None,
    title_block: bool = False,
    title: str | None = None,
    revision: str = "",
    date: str = "",
    sheet: str = "1 / 1",
) -> Image:
    """A picture of the CIRCUIT: symbols, wires, junctions, ground and power glyphs.

    What the board is a way of BUILDING, drawn from the nets themselves. Use it after
    wiring to check that what you connected is the circuit you meant — the board renders
    show copper, which is what the circuit was turned into, not what it is.

    The sheet is generated from the document every time unless somebody has drawn on it in
    the application, and either way there is no second answer to what is connected: what a
    hand-drawn wire JOINS is still whichever net holds both of its ends.

    Pass `page_size` ("A4" or "A3") and/or `title_block=True` (with optional `title`,
    `revision`, `date`, `sheet`) to frame the sheet on ISO paper with a title block.

    With several boards it is the whole circuit, whichever board is in front.
    """
    png, meta = session.render_schematic(
        px_per_mm=px_per_mm,
        page_size=page_size,
        title_block=title_block,
        title=title,
        revision=revision,
        date=date,
        sheet=sheet,
    )
    log.info(
        "rendered schematic: %s part(s), %s rail(s), %sx%s",
        meta["parts"], meta["rails"], meta["width_px"], meta["height_px"],
    )
    for note in meta["notes"]:
        log.info("schematic note: %s", note)
    return Image(data=png, format="png")


@mcp.tool()
def render_3d_view(flipped: bool = False) -> Image:
    """A 3D picture of the assembled board, component side or turned over. Use it to
    check that parts look right and that nothing is somewhere absurd."""
    png, meta = session.render_3d(flipped=flipped)
    log.info("rendered 3D (flipped=%s, %s actors)", meta["flipped"], meta.get("actors"))
    return Image(data=png, format="png")


# ---------------------------------------------------------------------------
# Documents
# ---------------------------------------------------------------------------


@mcp.tool()
def open_document(path: str) -> dict[str, Any]:
    """Open a .perf board file, replacing whatever this session was working on."""
    return session.open_document(path)


@mcp.tool()
def save_document(path: str | None = None, name: str | None = None) -> dict[str, Any]:
    """Write the board to disk. Without a path it saves over the file it came from. name
    renames the board (the title of its guide and schematic); a board that was never
    named takes its file's name."""
    return session.save_document(path, name)


@mcp.tool()
def new_document(
    cols: int = 30, rows: int = 20, material: str = "FR4", name: str = "untitled"
) -> dict[str, Any]:
    """Start a blank board. material is FR4, or FR2/FR1 for the cheaper phenolic kind —
    which matters: phenolic pads lift under heat, and the build guide derates the iron
    temperature and dwell time for them. name is the board's title on its guide and
    schematic; left alone, the board takes its file's name when first saved."""
    global session
    session = BoardSession(
        document=new_board(cols=cols, rows=rows, material=material, name=name)
    )
    return session.get_status()


# ---------------------------------------------------------------------------
# The board itself
#
# An agent could place parts on a board and could not change the board: the only route
# to a different size, a different material or a stripboard was new_document, which
# throws the work away. Mounting holes and edge connectors could be READ back and not
# added, which reads as a broken tool rather than a missing one.
# ---------------------------------------------------------------------------


@mcp.tool()
def set_board(
    cols: int | None = None,
    rows: int | None = None,
    material: str | None = None,
    board_type: str | None = None,
    strip_axis: str | None = None,
    pitch: float | None = None,
    single_sided: bool | None = None,
    channel_mil: int | None = None,
    narrow_channel_cols: int | None = None,
    mask: str | None = None,
    finish: str | None = None,
) -> dict[str, Any]:
    """Change the board under the design, keeping everything on it. Anything left out is
    left alone. board_type is "pad-per-hole" (every hole its own island), "stripboard"
    (whole rows already joined — you cut the track to separate them, and strip_axis says
    which way they run), "plain" (bare substrate with no copper at all, so every
    connection is point-to-point wire), "breadboard" (solderless: 20 rows with power
    rails or 12 without, 2.54 mm pitch, five holes to a clip and nothing soldered) or
    "solderable-breadboard" (the same holes and strips in copper, soldered: switching a
    working breadboard to it keeps every part and jumper on its holes, and takes a copper
    board's thickness and drill). Shrinking a board that still has a part hanging off the
    new edge is refused, naming the part. On a breadboard, channel_mil widens the channel
    between rows e and f for a module too wide for the ordinary 300 mil one (an ESP32
    devkit is 1000, a narrow one 900, a Pico 700): one more row of grid per 100 mil, rails
    kept. narrow_channel_cols keeps the 300 mil channel for that many columns from column
    1, its strips moved in to meet it, so a DIP still fits beside the module -- 39 on the
    flex bodies of 63 columns. Where the strips cannot move in by the same whole number of
    rows (1000 against 300) the narrow part is drawn half a pitch high; every connection
    and hole name is exact. mask is the solder mask the board is sold under ("green",
    "blue", "black", "red", "purple", "white", or "none" for a bare phenolic board) and
    finish is its pads' ("hasl", "lf-hasl", "bare-copper", "enig"): they change how the
    board is drawn and nothing about the circuit."""
    return session.set_board(
        cols, rows, material, board_type, strip_axis, pitch, single_sided, channel_mil,
        narrow_channel_cols, mask, finish,
    )


_USE_STOCK_BOARD = """Put the design on a perfboard as it is sold, in one undo step: `size` as
the listing quotes it ("5 x 7 cm", "7x9") in a `family` ("double-sided-fr4", the green
plated boards, or "single-sided-phenolic", the brown ones). The grid, the border that size
leaves, and the finger strips and corner screw holes the board arrives with -- what the
window's board chooser puts on. It replaces what set_board set (size, material, sides) and
every strip and mounting hole the board had. set_board cannot make one, because it sets no
border, and the strips a rail is laid on stand in it. A size or family not in this list is
refused with the ones there are. The stock boards: """


@mcp.tool(description=_USE_STOCK_BOARD + BoardSession.stock_boards() + ".")
def use_stock_board(size: str, family: str = "double-sided-fr4") -> dict[str, Any]:
    return session.use_stock_board(size, family)


@mcp.tool()
def add_mounting_hole(
    hole: str, diameter: float = 3.2, head_diameter: float = 6.0
) -> dict[str, Any]:
    """Drill a screw hole at a hole address. It removes the copper from the pads it lands
    on — including the orthogonal neighbours of a bore this size — and a pin left standing
    on one is a DRC error, because there is nothing there to solder to."""
    return session.add_mounting_hole(hole, diameter, head_diameter)


@mcp.tool()
def add_edge_connector(
    edge: str,
    start: int,
    count: int,
    finger_width: float = 2.0,
    face: str = "bottom",
    outside: bool = False,
) -> dict[str, Any]:
    """Replace a run of grid pads along one edge ("top", "bottom", "left", "right") with
    connector fingers, starting at index `start` and `count` wide. A finger IS the pad
    there, rather than something over it. With `outside`, the fingers stand in the border
    beside that run instead and every grid pad stays -- which is where the stock boards'
    edge strips are; refused on a board whose border has no room for them. `face` is the
    side with the fingers' copper: "bottom", "top" or "both", as on a plated board."""
    return session.add_edge_connector(edge, start, count, finger_width, face, outside)


@mcp.tool()
def cut_track(hole: str) -> dict[str, Any]:
    """Break a stripboard track at a hole. The cut is drilled through the pad, so that
    hole has nothing to solder to afterwards — which is what separates the two nets that
    were sharing the strip. Refused on a board that has no tracks."""
    return session.cut_track(hole)


@mcp.tool()
def add_board_label(
    text: str,
    hole: str,
    offset_x_mm: float = 0.0,
    offset_y_mm: float = 0.0,
    size_mm: float = 1.5,
    rotation: int = 0,
    side: str = "top",
) -> dict[str, Any]:
    """Write on the board: "MOTOR 24V" beside the terminal that takes it. Centred on
    `hole`, or offset_x_mm / offset_y_mm off it (x along the columns, y down the rows);
    rotation 0/90/180/270; side "top" or "bottom". It is what a builder would write with a
    marker: printed on the 1:1 sheet and in the pictures, checked by nothing."""
    return session.add_board_label(text, hole, offset_x_mm, offset_y_mm, size_mm, rotation, side)


@mcp.tool()
def update_board_feature(
    id: str,
    hole: str | None = None,
    offset_x_mm: float | None = None,
    offset_y_mm: float | None = None,
    diameter: float | None = None,
    head_diameter: float | None = None,
    edge: str | None = None,
    start: int | None = None,
    count: int | None = None,
) -> dict[str, Any]:
    """Change a mounting hole (hole address, offset into the border, diameter, screw head)
    or an edge connector (edge, start index, finger count) in place, by the id
    get_board_info gave you. Only what you give changes; one undo step; refused for
    whatever adding it that way would be refused for."""
    return session.update_board_feature(
        id, hole, offset_x_mm, offset_y_mm, diameter, head_diameter, edge, start, count
    )


@mcp.tool()
def remove_board_feature(id: str) -> dict[str, Any]:
    """Take back a mounting hole, an edge connector, a track cut or a label, by the id
    get_board_info gave you."""
    return session.remove_board_feature(id)


@mcp.tool()
def import_netlist(path: str, place_missing: bool = False) -> dict[str, Any]:
    """Import a KiCad netlist — one way the circuit's intent gets onto the board, and what
    makes LVS and the guide's continuity checks possible. REPLACES the whole netlist;
    create_net builds one up instead. Each component is read for what it is: the catalog
    part its value names ("BC547B"), the footprint its KiCad footprint names, or a guess.
    Pins are renumbered where the schematic's symbol numbers them unlike the real part
    (KiCad's LED is pin 1 = K, a generic EBC transistor with a BC547 value) — see "notes".
    "suggested_parts" says what would be placed for each part not on the board;
    place_missing=true places them beside what they connect to, as one undo step."""
    return session.import_netlist(path, place_missing)


#: What a description says in place of ``<symbols>`` and ``<roles>``: every value the
#: model takes, read from the model, so a symbol or a role added there is in the text an
#: agent reads without anybody remembering to add it (``add_part`` once listed six of
#: eighteen symbols).
_FILLED = {
    "<symbols>": ", ".join(get_args(PartSymbol)),
    "<roles>": ", ".join(get_args(PinRole)),
}


def _filled[F: Callable[..., Any]](tool: F) -> F:
    """The tool with ``<symbols>`` and ``<roles>`` in its description written out."""
    doc = tool.__doc__ or ""
    for mark, words in _FILLED.items():
        doc = doc.replace(mark, words)
    tool.__doc__ = doc
    return tool


# ---------------------------------------------------------------------------
# The design, before the board
#
# The order every other EDA tool works in, and the one an agent could not follow here:
# every route a part had into a document ended in place_component, which needs a hole. So
# "design a 555 astable" meant inventing a layout before the circuit was finished.
# ---------------------------------------------------------------------------


@mcp.tool()
@_filled
def add_part(
    ref: str,
    footprint_id: str,
    value: str = "",
    pin_names: dict[str, str] | None = None,
    symbol: str | None = None,
    part: str = "",
    pin_roles: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Put a part in the DESIGN without saying where on the board it goes. Draw the whole
    circuit this way, wire it with create_net / connect_pins, then place_parts and
    optimize_placement. The footprint is asked for now because everything else derives
    from it: the schematic symbol, the pins, the 3D body and the bill of materials.

    pin_names says what the PART calls its leads, which no package can: {"1": "G", "2":
    "D", "3": "S"} for a TO-220 MOSFET, {"1": "3V3", "2": "EN", ...} for a module. They are
    printed on the sheet and in the soldering guide. symbol says what the part IS when its
    package cannot, one of: <symbols>. A transistor, a regulator or a relay is drawn as
    one only once the leads it needs are named (B/C/E, G/D/S, IN/GND/OUT, COIL).
    pin_roles says what each lead DOES, for every pin or for none, each one of: <roles>.
    With them an IC or a module is drawn as a block -- supplies on top, grounds at the
    bottom, inputs left, outputs right -- and without them as a numbered box. Read them from
    the maker's pin table; never guess one from a name.
    part="bc547" (see list_catalog) fills the footprint, value, names, symbol and roles in,
    under anything given; with it, ref and footprint_id may be left empty. Its roles come
    only with its own footprint and its own pin names: on another package, or under names
    you give, the part is a numbered box unless you give pin_roles too."""
    return session.add_part(ref, footprint_id, value, pin_names, symbol, part, pin_roles)


@mcp.tool()
def update_part(
    ref: str,
    new_ref: str | None = None,
    value: str | None = None,
    footprint_id: str | None = None,
    pin_names: dict[str, str] | None = None,
    symbol: str | None = None,
    off_board: bool = False,
    note: str | None = None,
    pin_roles: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Rename a part or change what it is; omitted fields are left alone. A rename CARRIES
    ITS WIRING, because a reference is the only name a net has for a part — and is refused
    if that would put one pin on two nets. Reaches parts on the board too, except for their
    footprint: update_part("R1", value="4k7") is how a placed part's value is set.
    pin_names replaces the names whole ({} clears them), and pin_roles the roles (as on
    add_part); symbol "" clears it.
    off_board=true takes a pot, jack or switch off the board and wires it to it instead:
    its footprint becomes the pads its wires land in (wire-<n>), on the board or not, and
    it keeps the pin names and symbol its package gave it. note is the builder's reason for
    the part, shown on hover and in the build guide; "" clears it."""
    return session.update_part(
        ref, new_ref, value, footprint_id, pin_names, symbol, off_board, note, pin_roles
    )


@mcp.tool()
def delete_part(ref: str) -> dict[str, Any]:
    """Take a part out of the design ALONG WITH its connections. Different from
    delete_component, which takes a part off the board and leaves the schematic still
    asking for it (an LVS open)."""
    return session.delete_part(ref)


@mcp.tool()
def list_parts() -> dict[str, Any]:
    """Every part in the design that is not on the board yet, with its pins."""
    return session.list_parts()


@mcp.tool()
def place_parts(placements: list[dict[str, Any]]) -> dict[str, Any]:
    """Move parts from the design onto the board, all as ONE undo step. Each placement is
    {"ref": "R1", "at": "C7", "rotation": 90}; rotation is optional, and "side": "bottom"
    puts a part on the solder side, turned over. Laying out a drawn
    circuit is one decision, and one command per part means one undo press per part, each
    leaving a board half laid out. optimize_placement arranges them afterwards."""
    return session.place_parts(placements)


@mcp.tool()
def unplace_component(ref: str) -> dict[str, Any]:
    """Take a part off the board and keep it in the design, wiring intact. What to reach
    for instead of delete_component when the part belongs in the circuit but not in that
    hole."""
    return session.unplace_component(ref)


# ---------------------------------------------------------------------------
# The netlist, without KiCad
#
# The intent everything else is measured against. Without a net there is no ratsnest,
# and so nothing for autoroute to route or for LVS to check — which used to mean a board
# that never had a schematic could not be routed at all.
# ---------------------------------------------------------------------------


@mcp.tool()
def create_net(
    name: str,
    net_class: str = "signal",
    pins: list[str] | None = None,
    current_a: float | None = None,
    voltage_v: float | None = None,
    preferred_side: str | None = None,
) -> dict[str, Any]:
    """Declare a net: a name, a class ("signal", "ground" or "power"), and optionally the
    pins on it as "U1.8" addresses. Ground and power are routed first and get a rail, so
    the class is a routing decision rather than a label. current_a and voltage_v are what
    wake DRC's capacity and creepage rules — no netlist format carries them.
    preferred_side "top" or "bottom" is the face autoroute keeps the net's solder on where
    it can: a price on every step off it, never a rule. "top" gives that net both faces of a
    board with pads on top even under autoroute's default faces="solder"."""
    return session.create_net(name, net_class, pins, current_a, voltage_v, preferred_side)


@mcp.tool()
def connect_pins(net: str, pins: list[str]) -> dict[str, Any]:
    """Put pins on a net, as one undo step. Pins are "U1.8" addresses. A pin belongs to
    exactly one net, so one already on another net is refused rather than moved."""
    return session.connect_pins(net, pins)


@mcp.tool()
def disconnect_pins(net: str, pins: list[str]) -> dict[str, Any]:
    """Take pins off a net, as one undo step."""
    return session.disconnect_pins(net, pins)


@mcp.tool()
def merge_nets(name: str, into: str) -> dict[str, Any]:
    """Join net `name` into net `into`, as one undo step: `into` keeps its name and class,
    gains every pin of `name`, and `name` is gone. Copper laid for `name` now belongs to
    `into` but is not moved, so run_lvs reports `into` split until the pieces are wired.
    A supply and its ground are refused (code "two-supplies")."""
    return session.merge_nets(name, into)


@mcp.tool()
def arrange_sheet(refs: list[str] | None = None) -> dict[str, Any]:
    """Arrange the schematic sheet by functional blocks (chips as centres, parts on their
    pins beside them), as one undo step. Omit `refs` to arrange the whole sheet, or pass a
    list of references (e.g. ["R1", "C1"]) to arrange only those symbols while leaving the
    rest where they sit."""
    return session.arrange_sheet(refs=refs)


@mcp.tool()
def renumber_parts(mapping: dict[str, str] | None = None) -> dict[str, Any]:
    """Renumber component references across the whole design (placed and unplaced, all
    boards) as one undo step, carrying nets, sheet wires, ports and loose wires with them.
    Omit `mapping` to renumber automatically in schematic reading order (left to right, top
    to bottom, grouped by prefix), or pass `{old_ref: new_ref}` for explicit renames."""
    return session.renumber_parts(mapping=mapping)


@mcp.tool()
def update_net(
    name: str,
    new_name: str | None = None,
    net_class: str | None = None,
    current_a: float | None = None,
    voltage_v: float | None = None,
    clear_current: bool = False,
    clear_voltage: bool = False,
    preferred_side: str | None = None,
    clear_preferred_side: bool = False,
) -> dict[str, Any]:
    """Rename a net, reclassify it, state the current and voltage it carries, or the face
    ("top" or "bottom") autoroute keeps its solder on. Anything left out is
    left alone — passing null never erases a value; clear_current, clear_voltage and
    clear_preferred_side do that explicitly."""
    return session.update_net(
        name,
        new_name,
        net_class,
        current_a,
        voltage_v,
        clear_current,
        clear_voltage,
        preferred_side,
        clear_preferred_side,
    )


@mcp.tool()
def delete_net(name: str) -> dict[str, Any]:
    """Forget a net. Copper already laid for it stays on the board and stops being
    anything reroute or remove_stale_conductors will touch."""
    return session.delete_net(name)


# ---------------------------------------------------------------------------
# Editing
# ---------------------------------------------------------------------------


@mcp.tool()
def place_component(
    ref: str,
    footprint_id: str,
    hole: str,
    value: str = "",
    rotation: int = 0,
    pin_names: dict[str, str] | None = None,
    symbol: str | None = None,
    part: str = "",
    mirrored: bool = False,
    side: str = "top",
    pin_roles: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Put a part on the board. `hole` is where pin 1 goes ("C7"); rotation is 0, 90,
    180 or 270; side="bottom" puts it on the solder side, turned over, which mirrors its
    pins (mirrored=true alone reflects them and leaves the body on top). Use
    list_footprints to find a
    footprint_id. pin_names, symbol and pin_roles are as on add_part. part="irf9540n"
    (see list_catalog) fills the footprint, value, names, symbol and roles in, under
    anything given; with it, ref and footprint_id may be left empty."""
    return session.place_component(
        ref=ref,
        footprint_id=footprint_id,
        hole=hole,
        value=value,
        rotation=rotation,
        pin_names=pin_names,
        symbol=symbol,
        part=part,
        mirrored=mirrored,
        side=side,
        pin_roles=pin_roles,
    )


@mcp.tool()
def move_component(ref: str, hole: str) -> dict[str, Any]:
    """Move a part so its pin 1 sits in a different hole."""
    return session.move_component(ref, hole)


@mcp.tool()
def rotate_component(ref: str, rotation: int) -> dict[str, Any]:
    """Turn a part to an absolute rotation of 0, 90, 180 or 270 degrees."""
    return session.rotate_component(ref, rotation)


@mcp.tool()
def set_component_side(ref: str, side: str = "bottom") -> dict[str, Any]:
    """Put a part on the solder side (side="bottom") or back on the component side
    ("top"). Absolute, like rotate_component. The part is turned over in its own holes,
    its body below the board: a part whose pins lie in a line (a resistor, a 1xN header, a
    TO-92, a terminal block) keeps every pin in its hole and on its net; a two-row part (a
    DIP, a relay, a module) swaps its rows, and the description says its wiring needs
    redoing. Refused on a locked part and on a solderless breadboard."""
    return session.set_component_side(ref, side)


@mcp.tool()
def set_component_locked(ref: str, locked: bool = True) -> dict[str, Any]:
    """Pin a part where it is. Locked parts are never moved by optimize_placement, which
    is how you keep a connector at the edge where it has to be."""
    return session.set_component_locked(ref, locked)


@mcp.tool()
def delete_component(ref: str) -> dict[str, Any]:
    """Remove a part. Its lead bends go with it; wires and traces are left alone,
    because they may still be wanted and DRC will point at whatever dangles."""
    return session.delete_component(ref)


@mcp.tool()
def add_wire(
    from_hole: str,
    to_hole: str,
    kind: str = "insulated-wire",
    net: str | None = None,
    via: list[str] | None = None,
) -> dict[str, Any]:
    """Run a wire between two holes. "insulated-wire" may cross other copper, "bare-wire"
    may not, "top-jumper" goes over the component side. Naming the net lets LVS and the
    guide know what it is for. `via` lists the holes it BENDS at on the way, in order
    (["C9", "H9"]) -- a wire is joined only at its two ends. A top jumper, and every wire
    on a solderless breadboard, goes on the component side. Returns the new conductor's
    `id`, which delete_conductors takes."""
    return session.add_wire(from_hole, to_hole, kind=kind, net=net, via=via)


@mcp.tool()
def add_solder_trace(
    holes: list[str],
    spine_gauge_mm: float | None = None,
    net: str | None = None,
    side: str = "bottom",
) -> dict[str, Any]:
    """Join a chain of adjacent pads with solder — the cheapest connection there is.

    The holes must be orthogonally adjacent, in order: solder spans the 0.6 mm gap
    between neighbouring pads and does not reliably span the 1.7 mm diagonal one. Give
    spine_gauge_mm (0.6 is typical) for a run over a tinned-wire spine, which drops the
    resistance by roughly a factor of ten and is what you want for a power or ground
    rail longer than five or six pads. A two-hole trace is a solder bridge. Returns the new
    conductor's `id`.

    side="top" lays it on the component side, on a board with pads there. A plated hole is
    one piece of copper, so solder on either face joins whatever the other face has in that
    hole: traces on opposite faces still cannot cross.
    """
    return session.add_solder_trace(holes, spine_gauge_mm=spine_gauge_mm, net=net, side=side)


@mcp.tool()
def add_rail(
    start: str,
    end: str,
    net: str | None = None,
    bridges: list[str] | None = None,
    side: str = "bottom",
) -> dict[str, Any]:
    """Lay a rail: solder along a stock board's outside finger strip, the copper outside
    the grid, with bridges from holes beside it -- ONE undo step. Returns the new `ids`.

    A finger is named by the outermost hole it stands beside and its edge: "A7/L" is left
    of A7 ("/R", "/T", "/B" for the others), as get_board_info's edge_connectors list it
    under `fingers`. start and end are the rail's two end fingers, on one edge. Each hole
    in bridges is an outermost hole beside the rail, joined to its finger over a wire spine
    where the gap is too wide for solder alone. add_solder_trace takes the same addresses.
    The router reaches a rail of the net it is wiring as it reaches a pin."""
    return session.add_rail(start, end, net=net, bridges=bridges, side=side)


@mcp.tool()
def delete_conductors(ids: list[str]) -> dict[str, Any]:
    """Take wires, traces or jumpers off the board by id, all of them as ONE undo step.
    The ids are in get_board_info's `conductors`, in run_drc's violations and in what
    add_wire and add_solder_trace return. An id that is not on the board refuses the whole
    batch rather than deleting the rest."""
    return session.delete_conductors(ids)


@mcp.tool()
def remove_stale_conductors() -> dict[str, Any]:
    """Delete copper that no longer reaches the net it claims — what a moved part leaves
    behind. Run it after moving things and before routing again."""
    return session.remove_stale_conductors()


# ---------------------------------------------------------------------------
# The planners
# ---------------------------------------------------------------------------


@mcp.tool()
def autoroute(
    nets: list[str] | None = None,
    style: str = "balanced",
    wires: str = "grid",
    crossings: str = "hop",
    faces: str = "solder",
) -> dict[str, Any]:
    """Route the board, or just the named nets, and commit it as one undoable step.

    `style` chooses which primitive to reach for first, which is a judgement about the
    person building the board rather than about the board:
      "balanced"   weigh each primitive on its own cost (the default)
      "solder"     solder trace wherever solder reaches, jumper only over crossings
      "wire"       for anyone who would rather cut wire than drag solder along a row
      "lead-bend"  fold a component's own leg where it reaches, then solder, then wire
      "best"       route with all four, measure what each would cost to BUILD, keep the
                   best. Costs roughly two ordinary routes. Prefer this when the user has
                   not stated a preference -- it answers by measuring instead of guessing.
    On the NE555 fixture "balanced" gives 4 traces and 10 wires; "solder" gives 15 traces
    and 1 wire but 38 holes at bridging risk.

    `wires` is how each wire is laid: "grid" (the default) runs it square along the rows
    and columns of holes with as few bends as it can, the way wire is dressed on perfboard;
    "l-bend" allows at most one 90-degree L-corner and never produces multi-bend zigzags
    (ideal for stiff solid-core hookup wire); "straight" is one direct run with zero bends,
    shorter and crossing everything near it.

    `crossings` is what a solder trace does where it meets something it may not cross:
    "hop" (the default) carries it over on a short insulated jumper; "wire" makes the whole
    connection one insulated wire instead; "refuse" uses no wire of any kind, whatever the
    style, and reports what a trace alone cannot reach as unrouted. Ask for "refuse" only
    when the user has said they want no wire at all -- on a crowded board it leaves several
    connections for optimize_placement or for them to finish.

    `faces` is where solder may go: "solder" (the default) lays it all on the solder side;
    "both", on a board with pads on the component side, lets a trace run on either face and
    change face through a pin of its net or an empty hole (a via), and lets a wire go over
    the component side clear of every part. A net's preferred_side (create_net,
    update_net) keeps its solder on that face where it can, and a net preferring "top" has
    both faces under "solder" too -- it alone. With no net preferring one, "both" lays traces
    where "solder" does and gains only those wires over the top. Where either is in play
    the result lists `vias`, the holes where the faces meet.

    Under "best" the result carries `comparison`: every style's traces, wires, wire length,
    risk holes, the DRC errors and warnings it would add, its wires' bends, the holes they
    lie across where a pin is (over_pins) and where another wire ends (over_ends), stacking
    loops, the tallest stack (max_level), vias (face_changes), and effort score, cheapest
    first.
    A plan that adds a DRC error never wins over one that adds none. Report that trade
    rather than only the winner -- fewer wires against more bridging risk is the user's call
    to overrule.

    Reports every connection it could NOT make, with the router's reason. Do not treat a
    partial result as a finished board: unroutable connections usually mean the parts
    are in the wrong places, and optimize_placement is the answer rather than more
    routing.
    """
    return session.autoroute(nets, style, wires, crossings, faces)


@mcp.tool()
def reroute(
    nets: list[str] | None = None,
    style: str = "balanced",
    wires: str = "grid",
    crossings: str = "hop",
    without: str | None = None,
    faces: str = "solder",
) -> dict[str, Any]:
    """Rip up the existing routing and plan it again from nothing.

    Use this after moving parts. `autoroute` only ADDS: the copper laid out for a part's
    old position still joins the right pins, so nothing flags it, and routing again just
    puts more copper beside it — the board grows every time. This throws that away and
    re-plans. Conductors with no net assigned are left alone. `style`, `wires`,
    `crossings` and `faces` mean what they mean for autoroute.

    `without` is a conductor id (from get_board_info or run_drc) whose net to wire again
    a different way: nothing new runs through or lies across the holes it did, except its
    ends and its net's pins. Re-routing with the same settings lays the same copper back;
    this is how to ask for other copper. The holes kept clear come back as `kept_clear`,
    and a connection that cannot be made without them is in `unrouted_detail`.
    """
    return session.reroute(nets, style, wires, crossings, without, faces)


@mcp.tool()
def optimize_placement(seed: int = 0, apply: bool = True) -> dict[str, Any]:
    """Rearrange the unlocked parts to shorten the connections and make more of them
    solderable as traces rather than wires.

    Simulated annealing, deterministic for a given seed, and it judges candidates by
    actually routing them. Use apply=False to see what it would do first. Existing
    routing is not moved with the parts, so call `reroute` after accepting one: it is the
    only safe verb after a move, because `autoroute` only ADDS and the copper laid for a
    part's old position still joins the right pins.
    """
    return session.optimize_placement(seed=seed, apply=apply)


# ---------------------------------------------------------------------------
# Verification
# ---------------------------------------------------------------------------


@mcp.tool()
def run_erc() -> dict[str, Any]:
    """Check the CIRCUIT before the board: a chip with a supply pin wired to nothing, a VCC
    on ground, an electrolytic or an LED drawn the wrong way round, a wired NC pin, a net
    reaching one pin, a part joined to nothing, a supply that no connector, battery clip or
    module brings onto the board (a warning). Read from the pins' names, so it checks what
    the parts declare -- a catalog part, an LED, an electrolytic -- and works on a design
    with nothing placed. LVS cannot catch any of these: it proves the board is the circuit,
    and an unpowered chip is faithfully reproduced. With several boards it checks the
    whole circuit, whichever board is in front.

    The verdict is `errors`; `ok` means the call ran."""
    return session.run_erc()


@mcp.tool()
def run_drc() -> dict[str, Any]:
    """Check the board against the design rules: overlapping parts, crossing conductors,
    pins sharing a hole, and — the one that matters most on perfboard — solder traces
    running within a pad gap of another net, which is the commonest way a build fails.
    A violation names the `components` and `conductor_ids` it is about, when it is about
    any."""
    return session.run_drc()


@mcp.tool()
def run_lvs() -> dict[str, Any]:
    """Compare what the board connects against what the schematic asked for. Opens,
    shorts and floating copper, named down to the pin. This is the machine answer to
    "is it actually right". With several boards it is the system's LVS, whichever board
    is in front: a net is matched through the cable that carries it.

    The verdict is `matches_schematic`, not `ok`: `ok` means the call ran, as it does
    everywhere else here."""
    return session.run_lvs()


@mcp.tool()
def check_heights() -> dict[str, Any]:
    """How tall the finished board stands, part by part, tallest first — and which parts
    are over the declared height limit, if one is set. The question a 2D view cannot
    answer and the one that decides which enclosure the board fits."""
    return session.check_heights()


@mcp.tool()
def set_height_limit(height_limit_mm: float | None = None) -> dict[str, Any]:
    """Declare the clear height available above the component side, in mm — the inside
    of the case the board has to fit. DRC then reports any part taller than this. Pass
    nothing (or null) to remove the limit."""
    return session.set_height_limit(height_limit_mm)


@mcp.tool()
def set_body_clearance(body_clearance_mm: float | None = None) -> dict[str, Any]:
    """Judge how close parts may stand by their real bodies instead of their courtyards.
    A number from 0 up to (not including) 2.54 mm: two parts are then in each other's way
    when their bodies are closer than that, or a pin of one is under the other's body, and
    DRC and the placer both use it. Pass nothing (or null) to go back to courtyards, which
    pad every body and pin by half a pitch -- the default."""
    return session.set_body_clearance(body_clearance_mm)


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------


@mcp.tool()
def generate_guide(directory: str | None = None, language: str = "en") -> dict[str, Any]:
    """Produce the step-by-step soldering guide: phases in build order, hole addresses,
    orientations, a wire cut list, and measurement checkpoints derived from the netlist
    and from DRC's own risk list.

    Without a directory it returns the summary and anything the guide could not cover —
    which is the useful form of "is this board buildable yet". With one it writes
    guide.html (self-contained, offline), guide.json, cut_list.csv and bom.csv.

    language is the language the guide is written in, for whoever builds from it: "en"
    (the default), "tr" or "zh". Hole addresses, net names and part references are the
    same in all of them.
    """
    return session.generate_guide(directory, language)


@mcp.tool()
def export_pdf(directory: str | None = None) -> dict[str, Any]:
    """Write the 1:1 printable sheets — component side, and the mirrored solder side —
    which are meant to be printed at exactly 100% and held against the real board. A
    solderless breadboard has no solder side, so it gets the component side alone;
    `written` lists what was actually written.

    `directory` is required: nothing here writes to disk unless you name a path, so
    without one this is refused rather than writing two files wherever the server
    happens to have been started."""
    return session.export_pdf(directory)


@mcp.tool()
def export_step(path: str | None = None, envelope: bool = False) -> dict[str, Any]:
    """Write the board as a STEP model — solids a mechanical CAD program (FreeCAD, Fusion,
    SolidWorks, KiCad) can measure and draw an enclosure round: the board with its holes and
    mounting bores, every part as its own 3D model (closed faceted solids, as tall as DRC
    measures it) with its leads, and every wire. No copper or solder traces. Millimetres,
    z up, the solder side on z = 0, the board's corner at the origin. Needs no GL.
    `modelled` lists the parts written as their model.

    `path` is required, as for everything that writes: without one this is refused. A path
    that does not end in .step or .stp has .step added. `envelope=true` writes every part
    as the room DRC measured it taking (boxes and cylinders) instead of its model."""
    return session.export_step(path, envelope)


@mcp.tool()
def export_netlist(format: str = "kicad", path: str | None = None) -> dict[str, Any]:
    """Export the whole circuit (every board and unplaced schematic part) as a KiCad
    (`.net`) or SPICE (`.cir`) netlist. Needs neither Qt nor GL.

    `format`: `"kicad"` (default) or `"spice"`.
    `path`: optional output path. When omitted, returns the netlist `text` directly so an
    agent can inspect or simulate it without writing to disk; when given, writes the file
    (appending `.net` or `.cir` when missing) and returns `written`."""
    return session.export_netlist(format=format, path=path)


@mcp.tool()
def export_gerber(path: str | None = None, include_silkscreen: bool = True) -> dict[str, Any]:
    """Export the board in front as a fab-ready 2-layer through-hole PCB package
    (Gerber X2 copper, solder mask, silkscreen, board outline + Excellon PTH/NPTH drill
    files) packed into a single `.zip` ready to upload to JLCPCB, PCBWay or OSH Park.
    Needs neither Qt nor GL.

    Every component pin becomes a plated through-hole pad; conflict-free perfboard paths
    stay on their face, and crossing or over-pin wires are cleanly routed onto top/bottom
    copper with plated vias so the fabricated PCB has no shorts.

    `path` is required, as for `export_step`; `.zip` is appended if missing.
    `include_silkscreen`: include component outlines, pin-1 markers, refs and board notes
    (default true)."""
    return session.export_gerber(path=path, include_silkscreen=include_silkscreen)


# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Several boards
# ---------------------------------------------------------------------------


@mcp.tool()
def select_board(board: str) -> dict[str, Any]:
    """Put a board of this document in front, by its id or its name: every board tool after
    this -- placing, moving, wiring, DRC, the renders, the guide -- acts on that board until
    another is selected. A document starts with its first board in front."""
    return session.select_board(board)


@mcp.tool()
def add_board(name: str = "", like: str | None = None) -> dict[str, Any]:
    """Add another board to this document -- for a circuit built on more than one board,
    joined by cables -- the same kind and size as ``like`` (a board's id or name; the board
    in front if left out), and put it in front. The circuit stays one: place its parts on
    whichever board they belong. Left unnamed, it is called by its place ("Board 2")."""
    return session.add_board(name, like)


@mcp.tool()
def rename_board(board: str, name: str) -> dict[str, Any]:
    """Name a board (by its id or what it is called now). A blank name takes the name away,
    and the board is called by its place ("Board 2") again."""
    return session.rename_board(board, name)


@mcp.tool()
def remove_board(board: str) -> dict[str, Any]:
    """Take a board out of this document. Its parts go back to the design, still wired, to
    be placed on another board; its copper goes with it. Refused for the first board (it is
    the document) and for a board a cable still reaches -- remove_cable first."""
    return session.remove_board(board)


@mcp.tool()
def move_to_board(ref: str, board: str, hole: str) -> dict[str, Any]:
    """Move a placed part to another board, its pin 1 at ``hole`` there, in one undo step.
    The copper that ran to it on its old board comes off with it (the result says how many
    conductors), and a cable fitted to it follows it. Its nets are untouched: they are the
    design's, so a net now split across two boards needs a cable wire, which
    get_system_info reports as an open until one carries it."""
    return session.move_to_board(ref, board, hole)


@mcp.tool()
def add_cable(
    ref: str,
    a_board: str,
    a_connector: str,
    b_board: str,
    b_connector: str,
    wires: list[dict[str, Any]],
    length_mm: float | None = None,
    note: str = "",
) -> dict[str, Any]:
    """A cable from a connector on one board to a connector on another, wire by wire:
    ``wires`` is ``[{"a_pin": "1", "b_pin": "1", "colour": "red", "gauge_awg": 22}, ...]``
    (colour and gauge optional). Connectors are named by their references on their boards.
    Refused if an end is not there or one pin would carry two wires; a wire joining two
    different nets is allowed and run_lvs / get_system_info report it as a short."""
    return session.add_cable(ref, a_board, a_connector, b_board, b_connector, wires, length_mm, note)


@mcp.tool()
def remove_cable(ref: str) -> dict[str, Any]:
    """Take a cable out by its reference ("W1"). To change a cable's wires, length or note,
    remove it and add_cable it again as it should be -- undo takes back each step."""
    return session.remove_cable(ref)


@mcp.tool()
def get_system_info() -> dict[str, Any]:
    """Every board of this document and every cable between them: which board is in
    front, what each holds, each cable's ends and wires, and the system's LVS -- a net
    carried between two boards by no cable wire is an open, a crossed wire a short.
    short_in_row lists a cable shorter than its ends are apart in the System view's row:
    information about that picture, not a fault -- the row is not where the boards will be."""
    return session.get_system_info()


@mcp.tool()
def snapshot(label: str = "") -> dict[str, Any]:
    """Remember the board as it is now, under a name you can restore later. Cheap. Take
    one before anything drastic."""
    return session.snapshot(label)


@mcp.tool()
def restore(label: str) -> dict[str, Any]:
    """Go back to a snapshot. This clears the undo stack — but the state being replaced
    is saved first as "before-restore", so the way back is another restore."""
    return session.restore(label)


@mcp.tool()
def undo() -> dict[str, Any]:
    """Undo the last change. Batched operations — autoroute, optimize_placement — undo
    as one step, not one conductor at a time."""
    return session.undo()


@mcp.tool()
def redo() -> dict[str, Any]:
    """Redo the change that was last undone."""
    return session.redo()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    """Run the server. stdio by default (PLAN.md Sec 9.1's primary transport)."""
    args = list(sys.argv[1:] if argv is None else argv)
    if "--version" in args:
        print(f"perfboard-studio-mcp {__version__}", file=sys.stderr)
        return 0

    transport = "stdio"
    if "--http" in args:
        # Streamable HTTP, for attaching to an already-open GUI. Never SSE: that
        # transport is deprecated and writing a new server against it would be
        # building something already on its way out.
        transport = "streamable-http"

    if args and not args[0].startswith("--"):
        result = session.open_document(args[0])
        if not result.get("ok"):
            log.error("could not open %s: %s", args[0], result.get("message"))
            return 1
        log.info("opened %s", args[0])

    log.info("Perfboard Studio %s MCP server on %s", __version__, transport)
    try:
        mcp.run(transport=transport)  # type: ignore[arg-type]
    finally:
        # The placer's workers, if a placement started them, end with the session rather
        # than whenever the interpreter gets round to it: a client that closed stdin is
        # waiting for every process holding the other end of it.
        if "perfboard_studio.ui.planner_pool" in sys.modules:
            sys.modules["perfboard_studio.ui.planner_pool"].shutdown()
    return 0


#: Re-exported so a client that wraps this module can catch bad-input errors by name.
__all__ = ["INSTRUCTIONS", "SessionError", "main", "mcp", "session"]
