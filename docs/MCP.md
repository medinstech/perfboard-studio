# Driving Perfboard Studio from an agent

Perfboard Studio ships an [MCP](https://modelcontextprotocol.io) server, so a model can design
a board, verify it and produce the soldering guide without a GUI. It drives the same
command bus the desktop app does — undo works, the journal is shared, and the agent
cannot reach the document by any other route.

```sh
uv tool install "perfboard-studio[mcp]" # or pipx; from a clone: pip install -e ".[mcp]"
perfboard-studio-mcp                    # stdio, the primary transport
perfboard-studio-mcp board.perf         # ...opening a document
perfboard-studio-mcp --http             # streamable HTTP on localhost
```

`python -m perfboard_studio.mcp` is the same server and takes the same arguments; the console
script is easier to point a client at, because it lives beside the Python that has
Perfboard Studio installed rather than needing that Python to be named.

## Registering it

**Claude Code**

```sh
claude mcp add perfboard-studio -- uvx --from "perfboard-studio[mcp]" perfboard-studio-mcp
```

`uvx` fetches the package into its own cache on first use, so nothing has to be installed
first and nothing else on the machine is touched. With Perfboard Studio already installed,
`claude mcp add perfboard-studio -- perfboard-studio-mcp` is the same server without the fetch.

**Anything that reads a JSON config** (Claude Desktop, Antigravity, Cursor, …):

```json
{
  "mcpServers": {
    "perfboard-studio": {
      "command": "uvx",
      "args": ["--from", "perfboard-studio[mcp]", "perfboard-studio-mcp"]
    }
  }
}
```

Without `uv`, use the absolute path to the `perfboard-studio-mcp` in the environment that has
Perfboard Studio installed — a virtualenv's `bin/` (or `Scripts\perfboard-studio-mcp.exe` on Windows).
A bare `python -m perfboard_studio.mcp` finds whichever Python is first on `PATH`, which is the
usual reason a client reports that the server exited immediately.

**The installed application, with no Python at all.** From 0.22.0 the application a
download installs is the server too, given `--mcp`; every other argument means what it means
to `perfboard-studio-mcp`, so `--mcp board.perf` opens a board and `--mcp --http` serves
HTTP. The 0.21.0 installers do not have it.

| | the command a client starts |
|---|---|
| **Windows** | `C:\Program Files\Perfboard Studio\perfboard-studio-cli.exe --mcp` |
| **macOS** | `/Applications/PerfboardStudio.app/Contents/MacOS/perfboard-studio --mcp` |
| **Linux** | `/path/to/perfboard-studio-<version>-x86_64.AppImage --mcp` |

On Windows it is `perfboard-studio-cli.exe`, the console build of the same program, and not
the `perfboard-studio.exe` the Start menu opens. The AppImage needs FUSE 2 for this as for
anything else. For Claude Code on Windows:

```sh
claude mcp add perfboard-studio -- "C:\Program Files\Perfboard Studio\perfboard-studio-cli.exe" --mcp
```

and for a JSON config:

```json
{
  "mcpServers": {
    "perfboard-studio": {
      "command": "C:\\Program Files\\Perfboard Studio\\perfboard-studio-cli.exe",
      "args": ["--mcp"]
    }
  }
}
```

From a pip install `perfboard-studio --mcp` works as well; `perfboard-studio-mcp` is still the
one to point a client at there, because it starts the server directly rather than by way of
the window's module and every Qt module that one imports.

## The shape of a session

One document per server process. There is no workspace of several, on purpose: "which
document did that tool mean" is a whole class of confusing failure, avoided by not having
it. A document may hold several boards joined by cables, and then one of them is in front
and every board tool acts on that one (see "Several boards are one document" below) -- the
same question answered once, by `select_board`, rather than on every call.

Holes are addressed the way people talk about perfboard — column letters then a 1-based
row: `A1`, `C7`, `AC12`. Every tool speaks that and only that. There are no raw
coordinates anywhere in the API, and a test enforces it.

A refused command comes back as data (`{"ok": false, "code": "component-locked", ...}`),
not as an error. An agent has to be able to try something and be told no. Only genuinely
malformed input — a hole address that will not parse, a component that is not there —
raises, and the message names what would have worked.

## A working order

Design first, then lay it out — the order every other EDA tool works in, and the one to
prefer when the circuit is not already on paper:

```
get_status                     → where is this board
add_part                       → the design: one call per part, no holes chosen yet
create_net / connect_pins      → wire it; a part need not be on the board
run_erc                        → is the circuit right, before there is a board
place_parts                    → the whole design onto the board, one undo step
optimize_placement             → apply=False first if you want to look
autoroute                      → reports every connection it could NOT make
run_drc / run_lvs              → is the board right, and is it the circuit
generate_guide                 → is it buildable, and what is missing
```

With a circuit that already exists somewhere, `import_netlist` replaces the first three
steps and `place_component` puts parts down directly. It reads each KiCad component for
what it is -- the catalog part its value names ("BC547B" is the catalog's `bc547`), the
footprint its KiCad footprint measures (`R_Axial_..._P10.16mm` is `r-axial-4`), or a guess
from its reference -- and returns that as `suggested_parts`; `place_missing=true` places
them beside what they connect to, as one undo step. Where the schematic's symbol numbers a
part's pins unlike the real part -- KiCad's LED is pin 1 = K, a generic `Q_NPN_EBC` given a
BC547's value is pin 1 = E -- the netlist is renumbered to the real part by the pins' names,
and `notes` says which.

`snapshot` before anything drastic. Every edit is also undoable one step at a time, and
batched operations (`autoroute`, `optimize_placement`) undo as one step rather than one
conductor at a time.

## The tools

| | |
|---|---|
| **Reading** | `get_status` · `get_board_info` · `list_components` · `get_component` · `list_parts` · `get_nets` · `get_net_connections` · `list_footprints` · `list_catalog` |
| **The design** | `add_part` · `update_part` · `delete_part` · `place_parts` · `unplace_component` · `arrange_sheet` · `renumber_parts` |
| **Seeing** | `render_2d_view` · `render_3d_view` · `render_schematic` |
| **Documents** | `new_document` · `open_document` · `save_document` · `import_netlist` |
| **Netlist** | `create_net` · `connect_pins` · `disconnect_pins` · `merge_nets` · `update_net` · `delete_net` |
| **The board** | `set_board` · `use_stock_board` · `add_mounting_hole` · `add_edge_connector` · `cut_track` · `add_board_label` · `update_board_feature` · `remove_board_feature` |
| **Editing** | `place_component` · `move_component` · `rotate_component` · `set_component_side` · `set_component_locked` · `delete_component` · `add_wire` · `add_solder_trace` · `add_rail` · `delete_conductors` · `remove_stale_conductors` · `set_height_limit` · `set_body_clearance` |
| **Planning** | `autoroute` · `reroute` · `optimize_placement` |
| **Verifying** | `run_erc` · `run_drc` · `run_lvs` · `check_heights` |
| **Output** | `generate_guide` · `export_pdf` · `export_step` · `export_gerber` · `export_netlist` |
| **State** | `snapshot` · `restore` · `undo` · `redo` |
| **Several boards** | `select_board` · `add_board` · `rename_board` · `remove_board` · `move_to_board` · `add_cable` · `remove_cable` · `get_system_info` |

74 tools, against the original plan's "~25, deliberately narrow". Each is a verb that cannot
be composed from the others, and the surface was trimmed rather than grown where it
could be: the history listing folded into `get_status`, there is no separate "add solder
bridge" because a bridge is a two-pad solder trace and one concept should not have two
names, and one `remove_board_feature` covers mounting holes, edge connectors and track
cuts because the three differ only in which list the id is in. `update_board_feature` is
its pair for the two that can change in place -- a hole's address, offset, bore and head,
a connector's edge, start and count -- each one command (`mounting-hole.update`,
`edge-connector.update`) refused by the add command's own checks, as the window's
Properties does it.

**That table and this count are now read by a test**
(`test_every_tool_is_named_in_the_documentation_and_nothing_else_is`), which is why the
number is a digit rather than the word it used to be. The answer to the
tool-count risk was never an arbitrary ceiling — it was the rule that every tool is tied here to a
group and a reason. Nothing measured the rule at first, so it slipped: `reroute` was registered and
undocumented, and the count fell behind the server. Numbers repeated across files without a check
are what a rule quietly decays into.

**Several boards are one document, and every board tool acts on the board in front.** A
circuit built on a supply board and a controller board joined by a cable is one document
with one design; `add_board` adds a board, `select_board` puts one in front, and every other
board tool -- `place_component`, `autoroute`, `run_drc`, `render_2d_view`, `generate_guide`
-- then acts on it, its commands done on that board alone (`board.on`) and undone one step at
a time with the rest. That is one tool where the alternative was a `board` argument on fifty,
each one a chance to act on the wrong board. `add_cable` joins a connector on one board to
one on another wire by wire, and `get_system_info` says what is on each board, what each
cable carries, and the system's LVS: a net crossing two boards with no wire carrying it is
an open, a cable wired pin 1 to pin 2 a short. Its `short_in_row` lists each cable given a
length shorter than its ends are apart in the System view's row, with both numbers -- the 3D
draws such a cable pulled taut. That is information about the picture and never a finding:
the row is where the view puts the boards, not where they will sit, and it is not saved.
`get_status`, `list_components`,
`save_document`, `snapshot`, `run_erc` / `run_lvs` and `render_schematic` read every board,
because the circuit is the system's -- on one board's view a part on another read as one
the design never defined; the guide of the board in front ends with the system's harness.

What is added can be taken back and named, each one command and one undo step:
`rename_board` (a blank name and the board is called by its place again), `remove_board`
(its parts go back to the design still wired, refused while a cable reaches it, and for the
first board, which is the document), `remove_cable`, and `move_to_board`, which moves a
placed part across and takes the copper that ran to it off the old board with it, so nothing
is left ending in an empty hole; a cable fitted to the part follows it. There is no
`update_cable`: a cable's wires are the whole of it, so changing one is `remove_cable` and
`add_cable` again, which composes and keeps the rule above.

**The board group is the newest and the asymmetry it fixes is the argument for it.**
`get_board_info` reported mounting holes and edge connectors that nothing could add, and
the only route to a different board size, material or type was `new_document`, which
throws the work away. `set_board` also carries the board TYPE, which is not a display
setting: on stripboard whole rows of holes arrive already joined, so connectivity, DRC,
the build guide and `autoroute` all answer differently — `autoroute` on one plans cuts
and links rather than traces and wires, and reports the pairs it could not separate. On a
breadboard it plans jumpers into free holes, power and ground from the rails, and reports a
clip it cannot reach (`clip-full`), two nets one clip joins (`cannot-separate`) and a pin on
a rail its net is not for (`wrong-rail`); `cut_count` is always 0 there. A pin no net
declares counts as a net of its own in a clip: an unused lead is joined to whatever else
is in it, and LVS, which asks only about declared nets, cannot see that. `optimize_placement`
on a breadboard (either kind) ranks a placement by those pairs before anything else, legality included,
so it never hands back more of them than the board had.
There are five types: `pad-per-hole` (every hole its own island, the default),
`stripboard`, `plain` — bare substrate with no copper at all, where every connection
is point-to-point wire and there is no pad for a solder trace to reach — `breadboard`,
the solderless kind, whose clips join five holes across each half of a column and the
length of each rail, and `solderable-breadboard`, the same pattern in copper. A breadboard
of either kind is 20 rows (with power rails) or 12 (without) at 2.54 mm with the ordinary
channel, as long as it has
columns, and its holes are named as it prints them, `e12` and `T+12`. `set_board(channel_mil=…)`
widens the channel between rows e and f for a module the 300 mil one does not take -- 1000
for an ESP32 devkit, 900 for a narrow one, 700 for a Pico -- as the printed wide bodies do:
one more row of grid per 100 mil, the rails kept where they are. `narrow_channel_cols` keeps
the ordinary channel for that many columns from column 1, its strips moved in to meet it, so
a DIP still straddles it beside the module -- 39 columns on lhm0's flex bodies. Where the
two strips cannot move in by the same whole number of rows (1000 mil against 300) the narrow
part is drawn half a pitch high; its clips, names and connections are exact.
`get_board_info` reports `channel_mil`, `rails` and any `narrow_channel_cols`. On the solderless one
nothing that needs solder or a drill is accepted; the solderable one is soldered, takes a
mounting hole like any board and is guided with an iron. `set_board(board_type=
"solderable-breadboard")` on a working breadboard keeps every part and jumper on its holes
and gives the board a copper board's thickness and drill -- what the board is bought for.

`run_erc` checks the CIRCUIT, and is the one of the four that means anything before a part
is placed. `run_drc` asks whether the board can be built and `run_lvs` whether it is the
circuit -- and to `run_lvs` the netlist is the truth, so a 555 drawn with its VCC pin on
nothing passes it cleanly and `generate_guide` writes the build of a dead board. `run_erc`
reads the pins' NAMES: a supply pin of a chip connected to nothing (for a module, its
ground), a VCC on a ground net or a GND on a power net, an electrolytic or an LED with its
positive lead on ground and its negative on a supply, a net naming a pin the part does not
have -- those are `errors`; a second GND left open, a wired NC pin, a net reaching one pin,
a part joined to nothing, a net naming a part nobody has, and a supply that no connector,
battery clip or module brings onto the board are `warnings`. A part whose
pins nobody named is not checked, which is the argument for placing from the catalog
(`part=`): its parts arrive named. `get_status` carries the two counts, and the guide
warns (`erc-error`) when it is describing a circuit with an error in it.

`check_heights` is the check that neither render tool can stand
in for: a part too tall for the case looks exactly like one that fits, from every angle
a picture is taken from. It reports every part tallest-first whether or not a limit is
set, because "what decides the enclosure height" is a question worth asking before there
is an enclosure. `set_height_limit` is what makes DRC's `component-too-tall` reachable
without the GUI; it goes through the command bus, so it undoes like everything else.

`set_body_clearance` is the other setting the DOCUMENT carries beside the height limit,
and it changes what "in each other's way" means. With none -- the default -- two parts
collide when their courtyards do, every body and pin padded by half a pitch. Given a number
from 0 up to (not including) 2.54 mm, two parts collide when their real BODIES are closer
than that, or a pin of one stands under the other's body, and DRC
(`component-body-overlap`, an error) and the placer both judge by it. Outside that range
it is refused (`invalid-body-clearance`), and `null` goes back to courtyards.
`get_board_info` carries `body_clearance_mm` only when it is set, as it does
`height_limit_mm`, and it goes through the command bus like the height limit.

The two pairs that matter most are `render_2d_view` /
`render_3d_view`, because an agent editing a board it cannot see is working blind — the
solder-side render in particular shows what you would actually see holding the board up,
which is where people make mistakes. And `snapshot` / `restore`, because it has to be
able to try something drastic and get back out.

`render_schematic` is the third picture and it answers a different question from the
other two. They show COPPER, which is what a circuit was turned *into*; an agent that has
just called `connect_pins` eleven times has changed the circuit itself and, until this
tool, had no way to look at what it built. The sheet is generated from the nets unless
somebody has drawn on it in the application, and either way there is no second answer to
what is connected: what a hand-drawn wire JOINS is still whichever net holds both of its
ends — and the notes come back beside the picture, because a pin the netlist names that
the footprint does not have is a hole in the design that a drawing alone would hide.
`page_size` (`"A4"` or `"A3"`) and `title_block` (`title`, `revision`, `date`, `sheet`)
frame the picture on ISO paper with an engineering title block, matching `--headless` and
the window's export dialog.

`arrange_sheet` and `renumber_parts` bring the two whole-sheet design actions to agents as
one undo step each: `arrange_sheet` lays the circuit out by functional blocks (chips as
centres, parts on their pins beside them — the whole sheet, or only the `refs` named), and
`renumber_parts` renumbers references across all boards and unplaced parts in schematic
reading order (left to right, top to bottom) or by an explicit `{old: new}` mapping,
carrying every net and sheet wire with it.

`reroute` is `autoroute`'s replacement half. `autoroute` ADDS copper, so calling it again
after a part has moved grows the board every time: the runs laid for the old position
still join the right pins, so nothing flags them. `reroute` takes the old ones out first,
which is the only safe verb after `move_component` or `optimize_placement`. On a stripboard
or a breadboard it plans with that board's own planner, as `autoroute` does: the links or
jumpers are taken up and laid again, and the cuts stay where they are.

Planning is deterministic, so `reroute` with the same settings lays the same copper back.
`reroute(without=<conductor id>)` is how to ask for different copper: that conductor's net
is wired again, and nothing new runs through, lies across or ends in a hole the old one
used -- its two ends and its net's pins excepted, since those are where the net has to
arrive (`autoroute.holes_to_avoid`). The answer lists those holes as `kept_clear`; a
connection that cannot be made without them is in `unrouted_detail` like any other. It is
for a perfboard: a stripboard or breadboard planner keeps no hole clear, and says so.

The editing group lays copper and takes it back by ID. `add_wire` bends at each hole
in `via` on its way, in order -- a wire is joined at its two ends and only lies over
the holes between, so `via` is where it turns, the corners `autoroute(wires="grid")`
lays. Its side follows from the wire, as in the window: a `top-jumper` runs over the
component side, and so does every wire on a solderless breadboard, which has no other
side -- on the default bottom it was `not-on-breadboard` the moment it was laid.
`add_wire` and `add_solder_trace` return the new conductor's `id`; `get_board_info`
lists every conductor as `{id, kind, net, side, path}`, and a `run_drc` violation names
the `components` and `conductor_ids` it is about. `delete_conductors` takes any of those
ids off the board as one undo step, all or none: before it, `undo` was the only way back
from a wire an agent had laid. `set_component_side(ref, "bottom")` puts a part on the
solder side, turned over in its own holes: its body below the board, every pin of a part
whose pins lie in a line still in its hole, and a two-row part's rows swapped, which the
result's `description` says needs its wiring redone; one undo step, refused on a solderless
breadboard. `place_component` and each `place_parts` entry take
`side` too, and `get_component` says each part's `side`. It replaced `mirror_component`
in 0.24, which reflected the pins and left the body on the component side: `mirrored`
alone, still accepted by the place tools, is that old meaning. A placed part's
VALUE needs no tool of its own: `update_part(ref, value=...)` reaches parts on the
board. Nor does its NOTE, the builder's reason for the part, shown on hover and in the
build guide: `update_part(ref, note=...)` sets it, `""` clears it and leaving it out keeps
it, and `get_component` and `list_parts` carry `"note"` only when there is one.

`export_step` is the board leaving for somebody else's program: the CAD one its enclosure
is drawn in. An agent asked to design the case, or only to say whether the board fits the
one it has, otherwise has the board's size from `get_board_info` and each part's height
from `check_heights` and nothing that puts them together. The STEP model is solids -- the
board with its holes, every part as the room it takes, every lead and every wire -- and
the outline and height of each part are the very numbers DRC measured, so the file and
`run_drc` cannot disagree about whether something sticks out. It needs neither Qt nor GL:
the engine writes the text, and the views' colours are added only when the UI is there to
give them.

`export_gerber` turns the placed parts and wiring of the board in front into a fab-ready
2-layer through-hole PCB package — Gerber X2 copper (`F_Cu`, `B_Cu`), solder mask (`F_Mask`,
`B_Mask`), silkscreen (`F_Silkscreen`, `B_Silkscreen`), board outline (`Edge_Cuts`) and
Excellon drill files (`PTH.drl`, plus `NPTH.drl` when mounting holes are present) — packed
into a single `.zip` ready to upload to JLCPCB, PCBWay or OSH Park. Conflict-free perfboard
paths stay on their face, while crossing or over-pin wires are routed cleanly on a 2-layer
half-pitch grid with plated vias so the fabricated PCB has no shorts. Like `export_step`, it
needs neither Qt nor GL, takes a required `path` (appending `.zip` when missing), and refuses
an empty board (`nothing-to-export`).

`export_netlist` is the circuit leaving for a simulator or a PCB layout: `format="kicad"`
writes a KiCad S-expression `.net` netlist (every board and unplaced schematic part), and
`format="spice"` writes a SPICE `.cir` deck. Like `export_step`, it needs neither Qt nor GL;
without `path` it returns the netlist `text` directly so an agent can inspect or run it
without touching disk.

## Things worth knowing

**Rendering needs Qt.** `render_2d_view`, `render_3d_view`, `render_schematic` and
`export_pdf` import PySide6 and VTK lazily, so a headless or engine-only install still
gets every other tool; the render tools report their absence instead of taking the server
down at import. Only the 3D one needs GL — the schematic is drawn as an SVG by a pure
engine module and rasterised by Qt, so it works where `render_3d_view` cannot.

**Nothing writes to disk unless you name a path**, and the three tools that write files
hold to it in different ways. `generate_guide` without a directory returns the summary
and the warnings, which is usually the question being asked. It takes a `language` too —
`"en"`, `"tr"` or `"zh"`, the language of whoever will build from it — and refuses one it
cannot write (`unknown-language`) rather than answering in English. `export_pdf` has no
useful answer without files, so without a directory it is refused (`no-directory`) rather
than writing two sheets into whatever directory the server was started in. `export_step` takes
a file rather than a directory, adds `.step` if the name has neither `.step` nor `.stp`,
and is refused without one (`no-path`) for the same reason.

**`ok` means the call ran.** Every tool here returns `ok: false` only for a refusal —
so `run_lvs` reports its verdict as `matches_schematic`, and `run_erc` and `run_drc` as
`errors` / `warnings`. A board with an open is a question answered, not a tool that failed.

**A real part can be asked for by its name.** `list_catalog` lists the parts a perfboard
is built from -- BC547, IRF9540N, 7805, NE555, an ESP32-DevKitC -- each with the package it
comes in, what its datasheet calls each lead, its symbol and its value, and
`place_component(ref="", footprint_id="", hole="C7", part="bc547")` places one with all of
that filled in and the next free `Q` reference. Nothing in the document refers back to the
catalog: what lands is an ordinary part, so the board opens the same anywhere.

**A part that is not in the library can still be used.** `list_footprints` returns 61 and
that is not every part anybody owns, so a footprint can be asked for by its MEASUREMENTS
instead of its name: `box-8x2-p1-r3-20.32x7.62x4` is a sixteen-pin module on a 0.1 inch
grid, two rows three holes apart, and `dip-22` is a DIP nobody put in the library. The id
carries the dimensions, so nothing is stored and nothing is installed — a board using one
opens as the same part on somebody else's machine. Placing an id nothing recognises returns
the whole grammar, which is why it is not repeated in a tool description: it is a page long
and it only matters once.

**A board is named after its file unless it is given a name.** `new_document(name=…)`
names it at the start and `save_document(path, name=…)` at any save; a board still called
"untitled" when it is first saved takes the file's stem. The name is the title of the build
guide and the schematic, and `get_status` reports it as `document`.

**A module whose pins run along one edge** is `box-...-o<X>x<Y>`: the body sits that many
millimetres off the pins' centre, so a breakout board is measured where it is rather than
centred on its header. **A ribbon-cable box header** is `idc-2x<n>-std`, numbered like
`hdr-2x<n>-std` and keyed on the pin-1 row. **A surface-mount chip** goes on the board on a DIP
adapter, `adp-<package>-<pins>` (`soic`, `ssop`, `tssop` or `msop`), numbered exactly as the
DIP of the same pin count, so a netlist drawn for the SOIC needs no pin moved; rows are 0.3
inch apart for eight pins and 0.6 above, and `-r<steps>` asks for other rows. A KiCad
netlist's SOIC, SSOP, TSSOP and MSOP footprints import as one. **A resistor or a diode stood
on end** is the axial id with `-v` (the body over pin 1) or `-v2` (over pin 2), its other
lead bent back over the top: `axial-1h-6.3x2.5-v` is a quarter-watt resistor in two holes
side by side, as tall as KiCad's model of one. Pin 1 is still a diode's cathode either way
round, and the guide says which end is up. KiCad's `R_Axial_..._Vertical` and
`D_..._Vertical_AnodeUp` / `_CathodeUp` import as one.

**A part can say what its package cannot.** `add_part`, `update_part` and `place_component`
take `pin_names` — `{"1": "G", "2": "D", "3": "S"}`, or a module's `{"1": "3V3", "2": "EN",
…}` — `symbol`, any of the `PartSymbol` values (the tool description lists them all, written
from the model), and `pin_roles` — `{"1": "ground", "8": "power", …}`, one `PinRole` per pin
for every pin or none, which draws an IC or a module as a block instead of a numbered box.
The names come back
from `get_component`, are printed on the sheet and in the guide's probes, and a declared
transistor is drawn as one only once its three leads are named B/C/E or G/D/S; until then
`render_schematic`'s notes say what is missing. `update_part` reaches a part already on the
board (all but its footprint); `pin_names` replaces the names whole and `symbol=""` clears
the declaration. `pin_roles` replaces the roles whole and `{}` clears them. A catalog `part=`
brings its roles only on its own footprint under its own pin names: on another package, or
under names the agent gave, it stays a numbered box unless `pin_roles` is given too. A role
that is not one comes back as `invalid-pin-roles`. `get_component`, `list_parts` and
`list_catalog` show `pin_roles` where a part has them. `potentiometer` and `led` are declarable too, for a part that is not on the
board at all.

**A part on the panel is wired, not placed.** A pot, a jack or a footswitch in the
enclosure is `wire-<n>` on the board: the row of pads its wires land in, `-p<step>` holes
apart, each wire cut `-l<mm>` long when that is known. `update_part(ref, off_board=true)`
makes one out of any part, placed or not, in one undo step: the pads go where its pins were
when they stood in a row, so routed copper still reaches them, and the part keeps the pin
names and symbol its package gave it. It is the one footprint change `update_part` makes on
a part already on the board. The guide wires it in phase 7, names the pad each lug's wire
goes into, and lists every wire in `guide.json`'s `lead_list` and in the cut list.

**A netlist no longer has to come from KiCad.** `create_net` / `connect_pins` build one
up on the board itself, which is what makes `autoroute` and `run_lvs` reachable on a
board that never had a schematic — without a net there is no ratsnest, and so nothing to
route and nothing to check. `import_netlist` still replaces the netlist wholesale,
because that is what re-exporting a schematic means; the others edit it. A pin belongs
to exactly one net, so `connect_pins` refuses one that another net already holds rather
than moving it, and naming a part that is not on the board yet is allowed and reported
back as `unplaced_pins` — declaring the circuit first and placing it afterwards is a
real order of work.

**`merge_nets` joins one net into another**, as drawing a wire or a label between two nets
on the sheet does in the window. The net named `into` keeps its name and class and takes
the other's pins. It also takes any current, voltage or face it does not declare itself.
Copper laid for the net that went now claims the one that stayed, but none of it is moved,
so `run_lvs` reports that net split until the two pieces are wired. A supply and its ground
are refused (`two-supplies`). It is not `disconnect_pins` and `connect_pins` in a row:
`connect_pins` refuses a pin another net holds, and doing it that way took several undo
steps, left the circuit wrong in between and lost what the net declared.

**`restore` clears the undo stack.** It replaces the session's bus, because there is no
command meaning "become this other document" and inventing one would put a
whole-document payload in the journal. Nothing is lost: the board being replaced is
snapshotted as `before-restore` first, so the way back is another restore.

**`autoroute` clears stale copper first**, exactly as the GUI does, and says how much it
removed. A conductor is stale when the island it sits in no longer holds two pins of the
net it claims — which is the shape of what a moved part leaves behind. On a stripboard or a
breadboard too, before that board's own planner runs, and its result carries
`stale_removed` as well.

**Wires are laid along the grid unless an agent asks otherwise.** `autoroute` and
`reroute` take `wires`: `"grid"` (the default, as in the window) runs each wire square to
the rows and columns of holes with as few bends as the board allows; `"straight"` is one
run at whatever angle, which is what the engine does by default and what every golden
route records. A straight bare wire can pass a fraction of a millimetre from another net's
pad, and a board of them crosses itself everywhere. On a breadboard `wires` shapes the
jumpers: `"grid"` lays each one along a row and down a column like the pre-bent kits — an
L, or a U or a Z round a part rather than under it — and `"straight"` is the chord from
clip to clip. Grid jumpers may cross; they lie over one another on the plastic. A link's
`holes` is the length it runs, corners included, and the guide cuts it to that length.
On a stripboard `wires` changes nothing; its links are straight.

**What a trace does at a crossing is the agent's to say too.** `autoroute` and `reroute`
take `crossings`: `"hop"` (the default, as in the engine and the window) carries a solder
trace over whatever it may not cross on a short insulated jumper; `"wire"` makes that whole
connection one insulated wire; `"refuse"` allows no wire of any kind, whatever the style,
and reports what a trace alone cannot reach as unrouted. That last is for a user who has
said they want no wire at all, and on a crowded board it leaves connections to finish.

**Solder may go on either face of a double-sided board.** `add_solder_trace` takes
`side`: `"bottom"` (the solder side, the default) or `"top"`, which the board refuses
(`no-copper-on-face`) where it has no pads on the component side. `create_net` and
`update_net` take `preferred_side`, and `update_net` drops it only on
`clear_preferred_side`, as it does a current. `autoroute` and `reroute` take `faces`:
`"solder"` (the default, as in the engine and the window) keeps every net underneath
except one that prefers `"top"`, which has both faces; `"both"` gives both to every net.
A trace changes face through a pin of its net or through an empty hole, a via, and with
both faces a wire may go over the component side, clear of every part. A preference is a
price on every step off that face, not a rule. A plated hole is one piece of copper, so
traces on opposite faces still cannot cross: what the second face buys is a net kept where
it was asked to be, and room for wire over the top. Where a face can change, the result
lists `vias`, and under `"best"` each style's `face_changes` is in `comparison`. A net that
prefers a face and had more than half of its connections wired with no copper on it is
named in `face_notes`, with the count, the reason (`"no-pads"`: the board has none on that
face; `"covered"`: its pins there are under the parts in `covered_by`, their own seated
bodies; `"no-way"`: nothing cheaper was found; `"mixed"`: `off_covered` of them for the
first, the rest for the second) and a `message` a person can read. A part is named only for
a connection whose own pin it covers. `reached_beside` names the parts with a pin under them
that a connection kept on the face reached anyway, from a free hole beside it with a
one-pitch offcut of bare wire underneath; a net that kept its face and did that is named
too, with the reason `"kept"`, because the offcut is copper on the other face. `reroute`
says the same of the nets it wires again.

**A rail is solder on a stock board's finger strip.** The strip down a stock board's long
sides stands OUTSIDE the grid, a finger beside each outermost hole, and a finger is named
by that hole and its edge: `A7/L` is left of A7, and `/R`, `/T`, `/B` are the others.
`use_stock_board` puts such a board on, as the window's board chooser does: the size as the
listing quotes it ("5 x 7 cm") in a family, its border, strips and corner screws, in one
undo step. It replaces what `set_board` set -- size, material, sides -- and every strip and
mounting hole the board had, exactly as the window's chooser does (a test holds the two
documents byte for byte). Its description lists every stock board, from the same table the
chooser reads, and a size or family not there is refused with the ones there are.
`set_board` sets no border, so before it an agent could read this paragraph and never lay a
rail on a board it made.
`get_board_info` lists each strip's `fingers`. `add_rail` lays solder along them from one
finger to another, with a bridge from each hole you name beside the rail onto its finger,
as one undo step; `add_solder_trace` takes the same addresses. Only solder goes on a
finger, only on a face it has copper on: a wire is refused (`not-on-finger`), and a place
with no finger is off the board as before. A bridge crosses more bare board than solder
spans, so it goes over a wire spine, and DRC warns of one that does not
(`solder-gap-needs-spine`) and of a rail no bridge joins to the board
(`rail-without-bridge`). The router reaches a rail of the net it is wiring as it reaches a
pin, and never another net's.

**Unrouted connections are never summarised away.** "It routed most of
it and left four connections" is the trap every previous perfboard autorouter fell into.
`autoroute` returns each failure with the router's own reason. Usually the answer is
`optimize_placement`, not more routing.

**All logging goes to stderr.** On stdio, stdout *is* the protocol: one stray `print`
corrupts the stream and the client reports something baffling and unrelated. A test
checks that nothing under `perfboard_studio/mcp/` prints.

## Without MCP at all

The project file is stable-key-order, pretty-printed JSON with a `.perf` extension, so
an agent that can only read and write files can still work: edit the document, and the
desktop app picks it up when reopened. The MCP server is the convenient path, not the
only one.
