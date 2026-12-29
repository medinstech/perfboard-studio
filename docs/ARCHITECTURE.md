# Architecture

Why the code is shaped the way it is, one decision to a section: what was tried first, what
went wrong, and which test now holds it. This was the body of `CLAUDE.md` until that file,
which is loaded whole into every agent session, grew past what is reasonable to load every
time. Each section is meant to be read on its own, before changing the code it describes;
`CLAUDE.md` lists every one of them by what somebody is about to touch.

The foundations stayed in `CLAUDE.md`, because every change has to keep them, and the
sections here lean on them. A section that names one of these means it:

- The document is immutable; every mutation is a command
- The engine is pure
- The differential proof
- A perfboard connection is not one thing
- Hole addressing
- Layering
- i18n

## CI and the goldens that are ours

CI runs the full three-OS matrix on every push. It was Linux-only off `main` while the
repository was private and minutes were metered; standard runners are free on public
repositories, so that restriction is gone. It earned its keep immediately — the first
full matrix found a VTK abort on Windows and two footprint goldens off by one ULP on
macOS arm64, neither of which Linux can see.

**What the guide SAYS is checked by `tests/test_guide_golden.py`**, which stores all four
exports of the routed NE555 fixture whole in `tests/guide_golden/` and compares them whole.
The targeted assertions in `test_guide.py` can only catch what somebody thought to name; a
phase that swapped places or a checkpoint that stopped being generated is exactly what
nobody names. Re-bless with `PERFBOARD_STUDIO_BLESS_GUIDE=1` **after reading the diff** — a
readable diff is the point of the test. Not part of the differential proof (`CLAUDE.md`):
the TypeScript side never had a guide exporter, so these are our own output, like
`render_signatures.json`, which is why they live under `tests/` and not in
`tools/diffcheck/golden/`. Floats are compared at 12 significant digits because the JSON
emits full-precision lengths through `math.hypot` and macOS arm64's libm disagrees in the
last ULP (`test_footprints.py` learned this the hard way); the other three formats print to
one decimal and are compared as text.

**What the render LOOKS like is checked by `tests/test_render_golden.py`**, not by the
headless PNGs, which nobody opens. It compares the mean colour of each cell of a 6 × 6
grid against `tests/render_signatures.json` — stable across renderers to a fraction of a
level, and 20+ levels away from a board that lost its parts. Re-bless with
`PERFBOARD_STUDIO_BLESS_RENDER=1` after looking at the render. The first attempt measured ink
coverage instead and was nearly useless (a perfboard is mostly board); that is written
down in the file so nobody tries it again.

## The planner thread holds the cyclic collector off

**`_run_planner` holds the cyclic collector off, and that is a crash fix rather than an
optimisation.** It is the one place in this application where Python runs on two threads at
once: the placer or the router allocates hard on a `QThread` while the UI thread pumps Qt
in a loop. Python's cyclic collector runs on **whichever thread trips the allocation
threshold**, so it runs on the planner — and it finalises what it finds, including PySide
wrappers whose C++ objects the UI thread is at that instant painting with. The process does
not raise; it dies.

Measured, not feared: forty rounds of "move a part, autoroute" crashed in about half the
runs, `faulthandler` putting the worker inside a dataclass `__init__` marked
*Garbage-collecting* and the main thread inside `view2d`'s `paint`. The same forty with the
collector off finished clean, four times over. It had nothing to do with the 3D view, the
router, or what was being routed — only with two threads and one collector. Refcounting
still frees everything acyclic; only cycles wait, for the length of one route, and
`gc.collect()` on the way out pays for it once on the only thread there is. Two tests pin
it, including the failure path — a collector left disabled would be a memory leak traded
for a crash.

## The placer's restarts run in worker processes, and the answer does not depend on how many

A placement is four independent, seeded anneals and a handful of independent routes that
judge them -- 60 % and 39 % of a board trial -- so run side by side they take the time of
the slowest instead of the sum. The engine knows none of this. `plan_placement`,
`place_design`, `try_board` and `choose_board` take an optional `placer.Mapper`, called as
`mapper(work, jobs)` and returning `work(job, should_stop)` for every job, in order; with
none, the serial loop runs exactly as it always did, and the engine never creates a pool,
imports `multiprocessing` or knows that it is parallel. `ui/planner_pool.mapper_for` is the
mapper the window hands it, and the pool lives under `ui/` because a process is a host's
business, like a file or a clock. Choosing a board on all seven examples, alternated run by
run with the one-process build under the heavy-job lock and the pool's own start included,
went from 84.1 s to 28.4 -- atmega328-relay 36.3 → 12.8 s.

Nine things carry it, each with a test in `tests/test_planner_pool.py`:

- **The answer is the same however the work is run.** A restart is a picklable job that a
  worker rebuilds -- parts, nets, scorer -- from the document and the lookup, which is
  deterministic, and the anneal is seeded, so a pooled placement IS the serial one. The
  tests hold a pooled placement and a pooled board trial equal to the serial ones; when the
  pool landed, every chosen board, every verdict and the sha256 of every placed document
  were compared on all seven examples at seeds 0 to 3, and all 28 agreed.
  `footprint_lookup()` returns `get_footprint` itself rather than a lambda for this reason:
  a lambda does not pickle.
- **Spawn, on every system, never fork.** A forked child of a process that has started Qt
  inherits its locks in whatever state they were in, and can hang on the first one held --
  Python's own documentation calls fork unsafe in a threaded process, and Windows and macOS
  spawn by default anyway. That is the documented reason, not one measured here.
- **The workers import the engine and not the window.** Spawn re-imports the parent's
  `__main__` in every child, and from source that is `ui/main.py`: Qt and the whole window,
  0.4 s and 40 MB a worker, for nothing. So while the workers start, `__main__` is
  `planner_pool` itself (`_workers_start_here`), and EVERY worker starts inside that
  swap: the executor starts a worker for each job it has no idle one for, so one start
  probe per worker is handed over inside it. A frozen build gets the same from
  `multiprocessing.freeze_support()`, the first thing `launcher.py` does. And
  `multiprocessing` is imported at the first placement that wants workers, not with the
  window, because it is a dozen modules a start does not need and `tests/test_startup.py`
  lists what a start may import.
- **A worker says nothing.** Its stdout and stderr go to the null device, file descriptors
  and all (`dup2` onto 1 and 2), because the MCP server's stdout is its protocol and a
  worker inherits it.
- **A stop keeps the best so far.** Cancel sets one Event every worker shares; each anneal
  reads it as its `should_stop` and ends on its next check with the best it has, as it would
  in the window's own thread. A worker that has not answered `STOP_GRACE_S` (5 s) after the
  stop is ended with the pool, and the window reads that (`PlannerStopped`) as a cancel with
  nothing to keep.
- **How many is a setting, and the suite says none.** `PERFBOARD_STUDIO_PLANNER_WORKERS`
  when it is set; otherwise one less than the processors, at most four -- a placement has
  four restarts, and one processor is left for the window. Anything below two is none: one
  worker is one restart at a time, which the calling thread does without the cost of a
  process. `tests/conftest.py` sets it to 0, because a suite that built four processes per
  window would run the machine out of memory.
- **The MCP server places with workers too, and on Windows that took one more thing.**
  `optimize_placement` hands `plan_placement` the same mapper, its answer carries
  `planner`, and the server shuts the pool down when it stops serving, so a client that
  closed stdin is not left waiting on workers still holding the other end -- atmega328-relay
  went from 8.2 s to 2.3 through the session with four workers. But Windows hands a new
  process its parent's standard handles, the server always has a read pending on its
  stdin (that is how it waits for the next request), and a pipe opened for synchronous
  I/O does one thing at a time: a worker's Python, asking about stdin as it started,
  queued behind that read, and every placement through the server waited out
  `START_TIMEOUT_S` and fell back -- measured alone, no answer in 15 s against 0.3 s with
  stdin on NUL. `_workers_read_nothing` points the process's standard input at the null
  device for as long as the pool runs, on Windows only, so anything this process starts
  in that time is given NUL rather than the server's protocol; the server goes on
  reading its own.
- **Workers that cannot start cost one wait, once.** A new pool's workers must answer an
  empty job (`START_PROBE`) within `START_TIMEOUT_S`, 20 s. If the pool cannot be made, or
  they do not answer, it is ended and the placement runs in the calling thread -- the same
  jobs, the same answers, with the caller's own stop -- and so does every placement until
  `shutdown()`, which the window calls as it closes. Without it, a bundle whose workers
  cannot start would leave Place on the Board waiting on nothing. `describe()` says what
  HAS run, never what the setting would give -- "2 worker processes" only while two are
  running -- because it once read the setting, and a host that placed without the mapper
  was still called pooled. `--headless` prints it and `optimize_placement` answers it;
  `release.yml` runs the pooled headless placement on the Windows bundle, the AppImage and
  the `.app`, and `packaging/check-mcp-stdio.py` places the NE555 example through the
  server with two workers, and both require "2 worker processes", so a build that quietly
  fell back to one process fails the release.
- **A worker that dies costs a rerun, never a hang.** The pool was a
  `multiprocessing.Pool`, and an idle Pool worker waits for its next job HOLDING the job
  queue's lock: kill it -- an antivirus, the out-of-memory killer, somebody's Task
  Manager -- and the lock is never given back, so no worker could take a job again and
  `terminate` itself waited on the same lock. Every later placement hung, Cancel
  included; a bare spawn Pool reproduced it. It is a `ProcessPoolExecutor` now, which
  watches its workers' process handles and fails what is pending with
  `BrokenProcessPool` instead: a pool found broken when a run hands it work is replaced,
  once, and the jobs of a run it broke under are done again in the calling thread -- the
  same jobs, so the same answer -- with the next run on a pool of its own. The window's
  Auto-place, with a worker killed under it, still places and hands the window back.

## A body past the edge is measured on the body

`component-off-board` asks about PIN holes; `component-overhangs-edge` asks whether the
BODY stands past the substrate while every pin is in a hole — a TO-220 on row 1. Three
choices carry it, and each is where the first attempt would go wrong:

- **The body, not the courtyard.** The courtyard is padded by half a pitch, so by that
  measure every resistor on the outermost row reaches a full millimetre past the board. The
  body is `footprints.body_extent` — the rectangle `ui/bodies.placement_for` draws, moved
  into the engine so the rule could read it, and read back by the renderers rather than
  worked out twice. A rectangle is exact here even for a round can: a part turns only by
  quarters, and a circle touches its box on all four sides.
- **The substrate, not the grid.** `geometry.substrate_edges_mm`, border included — the
  `board_size_mm` / `hole_span_mm` trap (`CLAUDE.md`, "Hole addressing"). It is also the one
  derivation of the far edge, because `-margin + width` and `(n - 1) * pitch + margin` can
  differ in the last place.
- **A tolerance of 0.25 mm, measured.** A DO-41 on the edge row reaches 0.08 mm past the
  board and a 3 mm LED 0.23 mm; every part that genuinely hangs over clears 0.25 by a
  margin. `geometry.hangs_over_edge` is the only place it is compared.

**It is a WARNING and the placer prices it; `is_legal` does not include it.** Legal means
"breaks no DRC error", which is `strip_conflicts`' position too. `placer.overhang_terms`
reads the same body, edges and verdict as the rule, and
`test_the_placer_and_drc_agree_on_every_body_at_every_edge` holds the two to one count over
all 61 footprints, every rotation, mirrored and not. Both halves of the placer term are zero
inside the tolerance and added only when they are not, which is why no golden placement
moved.

**A right-angle strip reaches past the edge on purpose, on one side.** `hdr-RxC-ra` and
`skt-RxC-ra` lie flat past their last row, out to the tips of their pins, and belong on an
edge with that side over it so a plug goes in from beside the board. Both the rule and
`placer.overhang_terms` measure `footprints.edge_box` rather than the body: the body, except
on the side `REACHES_PAST_EDGE_BY_ARCHETYPE` names, where it stops half a pitch past the
legs. Every other side is measured as before, and overlap, the courtyard and the STEP solid
still take the whole body. For every other part the two boxes are the same tuple, which
`tests/test_sockets.py` checks over the registry along with the placer/DRC agreement for the
new strips.

## A screw terminal has a mouth

A terminal's wires go in through one long face, and `footprints.WIRE_ENTRY_BY_ARCHETYPE`
says which: `(0, +1)` in the footprint's frame (increasing row). A table on the ARCHETYPE,
not a `Footprint` field — a field would be one more key in every footprint the fixtures
dump. The direction was **measured on the mesh**, not chosen: in KiCad's Phoenix MKDS model
the openings sit a few tenths behind the -y face at the wire channel's height, and a model's
y runs against the row, so model -y is footprint +y. `test_terminal_entry.py` re-measures
the mesh; a mesh with its mouth the other way fails there before it draws a terminal
backwards. The generated body (four-way and wider have no mesh) draws its openings on the
same face.

Four consumers, one fact:

- **`drc._check_wire_entries`** (`terminal-entry-blocked`, warning): another part's BODY in
  `footprints.entry_corridor` — as wide as the terminal's body, `WIRE_ENTRY_CLEARANCE_MM`
  (8, an estimate, written as one) deep. Bodies, not courtyards, for the overhang rule's
  reason. A mouth facing into the board over clear space is **deliberately not a finding**.
- **`placer`**: `entry_pair` counts the same (terminal, obstacle) pairs by the same
  predicate (`geometry.entry_blocked_by`), and `entry_run` prices the board between a mouth
  and the edge it faces — a preference only the placer holds. Both are added to `local` only
  when non-zero. `test_the_placer_counts_the_pairs_drc_names` holds the two counts equal.
- **`_pick_best` and `_settle_winner` rank `PlacementCost.physical_warnings`** **ahead of the
  routed cost** — every warning DRC gives about where a part IS, one count per rule, listed in
  `placer.PHYSICAL_WARNING_RULES`: overhangs, blocked entries, terminals facing in, hot pairs,
  parts under a screw head and parts under a module's board. The router cannot see any of them, and
  ranking by routed cost alone handed back a board with two unwirable terminals because the
  one with them cleared routed 812 against 726. Zero on every fixture, so nothing moved.
  The mouth-facing PREFERENCE (`entry_run`) was not in that key and lost to routing: over
  four seeds on the first real board laid out with this tool, 0–2 of six terminals still
  faced into clear board at `entry` weights 1 to 4 — and with the finished
  `optimize_placement`, four of six stood ON an edge facing in. So that case became a rule.
- **`terminal-entry-faces-in`** (warning): a terminal whose body is within
  `geometry.on_edge_reach_mm` (two pitches) of an edge while its mouth faces none of the
  edges it stands on (`geometry.entry_faces_away`; a corner may face either). The placer
  counts it by the same predicate (`entry_inward`, `PlacementWeights.entry_faces_in` = 100)
  and it is part of `physical_warnings`, so it is in `_pick_best`'s key. A part with a pin
  off the grid is skipped by both, as rule 2 already reports it —
  `test_the_placer_counts_what_drc_reports_facing_in` found the placer counting one DRC
  skipped. Mid-board terminals stay unreported: that is still only a preference.
- **`mounting-hole-clearance` and the placer** ask one predicate,
  `geometry.mounting_head_covers_box`, of the COURTYARD box — the placer builds it by adding
  the anchor to each relative edge, which is bit for bit the box DRC builds from the placed
  outline because adding one number is monotone. Nothing priced a screw head before, and on
  a small stock board the corners are where the room runs out first: it was the warning that
  most often separated a board one size down from the one the circuit had room on.
  `PlacementWeights.mount_part` (100 per pair, a warning's price) and `mount` (20 per mm of
  head past the courtyard) are appended to `total()` and added to `local` only when a part is
  under a head, and no golden fixture has a mounting hole or a heat source — pinned, because
  that is why no golden placement moved. The screw is found where it IS,
  `mounting_hole_centre_mm`: DRC used to clamp towards `hole_to_mm(mount.at)` and measure
  from the offset centre, which only agree while the offset is zero.
  `test_the_placer_and_drc_agree_on_every_body_under_every_screw_head` walks all 61
  footprints at every rotation towards a screw on the grid and one off it.
- **`mounting-hole-clearance` covers wires too**, on either face -- a nut or a standoff is as wide
  as the head -- by `geometry.mounting_head_covers_run`, which the three planners price by
  (`UNDER_HEAD_COST` in `striproute` and in `router`). A price and not a refusal: a pin that is
  itself under a washer has to be wired all the same, and the finding says so. Two halves of a
  rail or a strip a bore has parted have the screw between them whichever holes are joined, so
  the straight and the one-bend styles take a grid path there and only there. A rail's end that
  is all under the head, with nothing in it, is not joined at all. `mounting-hole-breaks-edge` is
  the bore that runs out through the edge of the board; no stock board has one
  (`test_no_stock_board_has_a_screw_hole_through_its_edge`).
- **`arrange._edge_rotation`** breaks the narrow/flat tie toward the rotation whose mouth
  faces out of the edge; a part without an entry breaks it exactly as before.

The guide's part step names the edge (`guide._part_step`), and `view2d._paint_wire_entries`
/ `view3d._wire_entry_pieces` draw the openings. ⚠️ Qt reads an 8-digit colour string as
`#AARRGGBB`: `"#000000b4"` is a fully transparent blue, which is how the openings were first
drawn invisible — give the alpha to `QColor(r, g, b, a)`.

**A module's USB socket is a mouth too, but higher up.** A module stands on headers, so its
plug passes over low parts and only a tall one is in the way. `footprints.plug_room` gives the
box in front of the socket and the height a part may have there, for the module boards whose
sockets it knows; `drc._check_usb_sockets` reports `usb-socket-blocked` and the placer counts
the same pairs (`plug_pair`), so the two cannot disagree. The plug is an estimate (12 mm wide,
20 mm long, 1 mm below the module's board). The `led-heart` example had the fault.
`tests/test_usb_sockets.py` pins it.

## A part off the board is the pads its wires land in

A pot on the panel, a jack, a footswitch: on the board it is `wire-<n>[-p<step>][-l<mm>]`,
archetype `flying-leads` -- a row of pads, pin N the pad lead N's wire is soldered into. That
row IS its footprint, exactly as KiCad gives a panel pot's symbol a `SolderWire` footprint, so
connectivity, LVS, the router, the placer and DRC took it without a line changing, and there
is no document field: the length is in the id because it is a number about the physical part.
What the part IS stays on the part -- value, pin names, and `PartSymbol`'s `potentiometer`
and `led`, which exist so a pot on the panel is still drawn as one.

Four things carry it, each with a test in `tests/test_flying_leads.py`:

- **`footprints.off_board_mount` keeps what the package said.** The package's pin names
  become the part's own (an LED's A and K), its symbol a declared one, and pins that stood in
  one even row keep their spacing (`r-axial-4` -> `wire-2-p4`), so on a placed part every
  pad is the hole its pin was in and routed copper still reaches it. A part not numbered
  1..N is refused. The window's Mount on the Panel and MCP's `update_part(off_board=true)`
  both call it and send ONE `component.update` (or `part.update`), which now takes a
  `footprint_id`: lead bends go with the old package, a locked part refuses. MCP still
  refuses any other footprint on a placed part.
- **It has no mouth.** `geometry.flying_lead_side` is the edge nearest the pads, from where
  they ARE and never from the rotation: a row reversed end for end is the same row and a wire
  bends whichever way it is pulled. So it is deliberately NOT in `WIRE_ENTRY_BY_ARCHETYPE`,
  and the terminal-entry rules say nothing about it. The guide names that edge. WHERE the
  wires run is `geometry.flying_lead_routes`, one plan for both views (the 2D wire and the 3D
  tube are one wire): straight over that edge, and a row pointing at it fanned into lanes
  (`FLYING_LEAD_LANE_MM`), because from above three wires down one row are one line.
  It is edge-seeking in the placer. Each wire carries `guide.lead_marker` ("RV1·2") at
  `geometry.FLYING_LEAD_MARKER_MM` past the edge in both views, and its name lives there:
  `bodies.pin_labels` prints none beside the pads, and its wires are obstacles to every other
  part's names. Its colour is `guide.net_colours` by NAME everywhere -- the cut list, the
  step ("— GND, black wire"), the 2D tooltip and the screen colour -- one assignment.
- **The guide wires it in phase 7**, with the long wires and before the closing checks that
  power the board up through the very jack it reaches. A continuity check on a net touching
  one is lifted to that phase (`late_parts` in `_checkpoints`) -- ONLY for this archetype,
  because doing it for every part would move checks in the goldens.
- **Its wires are their own list** (`Guide.lead_list`, `LeadCut`): one hole and one lug, not
  a `WireCut`'s two holes and a path. Gauge from `cut_gauge_awg`, colour from the net, as every
  wire. The JSON emits `lead_list` only when it is not empty (the `language` rule), the CSV and
  HTML add rows only when there are any, so every guide golden is byte for byte what it was.

**The case they go through is in the document** (`enclosure.py`, `Enclosure`, one
`enclosure.set` for the whole of it, on the document and never on a board). `CASES` and the room
each part takes behind its panel are read off makers' drawings; `arrange` lays the holes out and
`fit` says what does not fit, boards and lid included. `enclosure_export` draws the page to drill
by at its true size: a PDF up to A3, only an SVG past it, since a PDF would be scaled to its
paper. The window (`ui/drilltemplate.py`, Board > Case and Drill Template) works on a copy and
imports nothing of the main window, which dispatches what was kept.

**On the screen, the thing at the other end is drawn too** (`ui/offboard.py`, View > Parts
Off the Board), and it is the one place this part has a document field:
`ComponentInstance.off_board_at`, `offBoardAt` in the file, set by `component.placeOffBoard`
when a thing is dragged and left out while it is None. It is a DRAWING position and nothing
else. It is in the document rather than the window's settings so that it is undone with the
drag and travels with the file. Since it is in the document, `tests/test_offboard.py` reads the sources and fails if any module
outside `ui/`, `model.py`, `persist.py` and `commands.py` mentions it, and if
`commands.py` imports from `ui/` at all: no rule, route or guide step may move because a
picture moved. WHICH parts stand beside the board is one predicate with two askers,
`catalog.stands_off_board`: a part on wires, or a module the catalog says a cable plugs into
(a plain header could have anything on its other end; `power-header-2` is excluded by id, its
other end being whatever supply the builder has). The window draws exactly those and
`component.placeOffBoard` places exactly those, refusing any other part as `not-off-board`, so
an agent or a journal cannot keep a place in the file for a thing nothing draws -- a test runs
both over every example and fixture. What a part is drawn AS is recognised, not stored: the
catalog part by its package and value, then words in the value ("e-stop"), then the symbol. A
kept place that overlaps the board (a drop on it, or a board grown since) is laid out afresh. Things are laid out greedily in a few orders and the order whose cables run
under the fewest things wins, so the layout is deterministic and a dragged thing is never
pushed. Every other scene (print, headless, previews, the system view) leaves them off.

## Two version numbers

`version.py` holds the application version — the single source, read by `pyproject.toml`,
the window title and `--version`. `model.DOCUMENT_FORMAT_VERSION` tracks the `.perf`
format and is bumped **only when an older file needs migrating in order to load**, with
the migration written into `MIGRATIONS` in the same commit. It is at 1 and has never
moved. `tests/test_version.py` fails if `version.py` and `CHANGELOG.md` disagree in
either direction, so a version cannot be bumped without a changelog entry. Ritual in
`docs/RELEASING.md`.

## Footprints are generated, not shipped

`footprints.py` computes all 61 footprints from a handful of numeric parameters — zero
assets, and it is still the whole answer for what a part IS. The same `BodySpec` that a
footprint carries is what `ui/bodies.py` extrudes in 3D, so the 2D footprint and the 3D
body cannot disagree. **PLAN.md D6 moved for the 3D SHAPE only** — see "Packages borrowed
from KiCad" below — and the generated body is still the fallback for every part.

Three conventions here are load-bearing:

- **The anchor is pin 1, at grid offset `(0, 0)`** — for two-lead, inline (TO-92,
  TO-220, headers) and DIP packages alike. It is a real physical pin in every case, never
  a geometric centre. This is the convention the heat-proximity rule above works around.
- **`body_outline` is the COURTYARD, not the body.** It is padded by
  `COURTYARD_MARGIN_MM` (half a grid step) so its bounding box contains every pin plus
  clearance, which is what overlap DRC needs. For `r-axial-3` it spans 10.16 mm while the
  resistor body is 6.5 mm long. Drawing the outline as the part draws a box half again too
  big — the specific mistake that made both renderers look wrong. The real body comes
  from `BodySpec.dims` via `bodies.placement_for`.
  - **53 of the 61 outlines are rectangles and 8 are 24-gons** (`_circle_outline`: the
    electrolytics and the LEDs), and rule 1 turns on that split. A part rotates only by a
    multiple of 90°, so a rectangle never leaves the axes and its bounding box *is* its
    courtyard — `drc._courtyards_overlap` keeps the box test for those on purpose (the
    exact test's projections scale by an edge length, which can collapse a one-ULP
    overlap the placer relies on) and reaches the exact convex test only for a circle.
    `placer.pair_terms` takes the same two paths from the same predicate; the two must
    never disagree about whether parts are in each other's way.
- **Pin offsets are integer steps on `STANDARD_PITCH_MM`** regardless of the board's own
  pitch; `body_outline` and `body_height` are always millimetres.

**A document may ask for a body clearance instead (`body_clearance_mm`, #12).** Unset by
default, and then nothing above changes. Set, rule 1 and the placer judge a pair by
`geometry.bodies_clash`: the real bodies (`body_extent`) placed on the board, closer than the
clearance, or a pin of either strictly under the other's body. The pins are the half of a
courtyard's work that a clearance would otherwise drop. A body is round where
`footprints.ROUND_BODY_ARCHETYPES` says, which is exactly the archetypes whose courtyard is
drawn round, held so by a test. The courtyard margin was not made configurable instead: it
lives inside the frozen footprints, every courtyard reader would have to re-derive it per
board, and shrinking it shrinks the room round every pin as well. The clearance is a document
field beside the height limit, not on `board`, because choosing a board again would lose it
(the board designer, and every boardfit trial). Under it the placer cannot skip pairs by courtyard
boxes: a pin header's courtyard IS its moulding, so two headers within the clearance have
courtyards that never meet. So `_Part.rel_gate` is the courtyard box when the clearance is
unset, and the box round body and pins grown by half the clearance and a hair when it is set.
`_Scorer._pair_impl` picks `_pair_terms` or `_pair_terms_bodies` once per scorer, so the
unset path asks nothing it did not ask before. `test_body_clearance.py` walks the library past
a DIP, a can, a header and a TO-92 at two clearances, on both faces, and holds the placer's
pair count to rule 1's.

The file is a line-for-line port whose acceptance criterion is bit-for-bit reproduction
of `tools/diffcheck/golden/footprints.expected.json`, down to the last IEEE-754 double.
Preserve the original's arithmetic and generation order, not merely its intent.
`BodySpec.dims` keys stay camelCase (`"rowSpacing"`, `"tabHeight"`) because `dims` is a
free-form dict, not a model field — there is nothing there for `persist.py` to rename.

**THE BODIES ARE THE REAL PACKAGES', and there the port departs from the original on
purpose.** The original's bodies were smaller than the parts they stand for -- a 1/4 W resistor
5 mm long where a 0207 is 6.5, a 5 mm LED 5 mm across where its flange is 6.15, a TO-92
4.5 × 3.7 where it is 5.21 × 4.19 -- so DRC passed parts that touch on the bench, and the 3D
view drew KiCad's real-sized meshes standing into each other. A body is now the datasheet's
MAXIMUM, because one too small lets two parts that touch pass, or KiCad's model of the package
where that is larger, because DRC must not measure a smaller part than the one on screen; each
value is cited where it is set. Three rules came with it:

- **A body is centred on its pins unless its dims say otherwise, and then the mesh says so
  too.** A TO-92's legs leave its case nearer the flat than the back, a TO-220's nearer its
  front than its tab, and a screw terminal's pins sit behind the middle of its block. Centring a box that holds them made it deeper than
  the part on both sides: two TO-92s two rows apart, the commonest way to lay transistors out,
  read 0.26 mm apart where they stand 0.89 mm apart. They take the `offsetY` the generated
  boxes and the SRD relay already had, and `tests/test_bodies.py` measures each offset
  against the mesh it describes. The TO-92's D (`bodies.flat_face_profile`) fills that box,
  round side against one face and flat against the other.
- **A DIP's courtyard holds its body**, as every other archetype's does. It held the pins
  alone, so a DIP-14's plastic, which runs 2.2 mm past its end pins, overhung its courtyard.
- **The differential proof runs on the original's inputs.** The fixtures are what the
  original produced on ITS footprints, and the proof is about the code. So every test that
  compares with a fixture's expected output takes its footprints from
  `tests/differential.py`'s `differential_lookup()`, which serves the original's footprint,
  rebuilt from `footprints.expected.json`, for every id in `DIVERGES_FROM_TYPESCRIPT` and the
  registry's for the rest. That list is the one `test_footprints.py` excuses, outline, dims
  and height only, and `test_a_body_is_the_real_package` pins each entry by its geometry.
  `tests/test_differential.py` reads the test sources and fails if a comparison with the
  golden output reaches the registry instead: on a body made larger, that comparison would
  read the correction as a regression in the rules.

The placer measured the bodies too. Its arrangement seed no longer beats the restarts it
displaces on the fixtures, and `test_the_constructive_seed_reaches_boards_the_annealer_does_not`
is a strict xfail carrying the numbers until the placer earns them back.

**A part the library does not have is asked for by an id that carries its parameters.**
Sixty-one is a good library and not every part anybody owns, and the answer is neither a
document field nor a user library on disk: `box-4x2-p1-r3-15x10x8` IS the definition, and
`generated_footprint` builds it on demand. `get_footprint` resolves the registry first and
the grammar second, so a generated id can never shadow a library part. The `.perf` format
does not move, the 15 golden fixtures are untouched, and a board mailed to a stranger opens
with the same part on it. `GENERATED_ID_GRAMMAR` is the single description of the grammar —
`docs/MCP.md`, the MCP refusal message and `tests/test_footprints.py` all read that one
string, and `ui/main.CustomPartDialog` never spells an id at all: it calls the generator and
shows what came back.

Three things hold it together:

- **One spelling per part, enforced structurally.** Every parse ends by rebuilding the id
  and refusing anything that does not come back identical, so `dip-08` is not a footprint.
  Without it a document could hold a part whose own `id` disagrees with the name it is
  stored under.
- **The id a generator writes for itself must reproduce it.** That is why the auto-ids for
  the electrolytic, disc and film capacitors gained their missing dimension: an auto-id
  that dropped the can height meant two different parts could be given one id, which
  `_build_standard_footprints` would have refused as a duplicate.
- **`generic_box_footprint` is not a shape editor**, and the reason is the format rather
  than the effort: an arbitrary outline would be state, state would be a document field,
  and a document field reopens the byte-for-byte format. (The sheet's own geometry pays
  that price deliberately and in one place — see "Two kinds of sheet" — which is exactly
  why a second field, for a shape nobody asked for, is not worth it.) A pin grid and three millimetre
  dimensions is what fits in an id. Its pins are numbered ROW BY ROW, which is a module's
  silkscreen convention and not a DIP's — `dip_footprint` is for when the answer is the
  other one.
  - **The body may sit OFF its pins' centre** (`-o<X>x<Y>`, mm, signed, `offsetX`/`offsetY`
    in `dims` only when not zero). That is a module with its header along one edge, and it
    is still a number in an id, not a shape. `footprints.body_extent` adds it to the pin
    centroid -- the ONE place, so DRC, the placer and both views move together -- and
    `_offset_rect_outline` makes the courtyard the union of the pins and the shifted body.
    With a zero offset that helper IS `_rect_outline`, float for float; keep it that way or
    every existing `box-` courtyard moves in the last place.
- **`idc-2x<n>-std` is the box header**, archetype `box-header`: numbered as `hdr-2xN-std` (odd pins
  row 0), shroud from Wurth WR-BHD, key slot in the wall on the pin-1 row (local -y). It is
  generated rather than registered on purpose -- the registry's 61 are frozen in a golden --
  and a new archetype rather than a `pin-header` variant because the key is the whole point
  and every archetype table (symbol, phase, style, silhouette, icon, 2D mark, 3D builder,
  edge-seeking) then has to say what it does with one; the completeness tests enforce that.
  The 3D builder finds the keyed wall from the direction pin 2 -> pin 1, not from a local
  axis, so it cannot disagree with the pins however the part is turned.
- **`adp-<package>-<pins>[-r<n>]` is a surface-mount chip on a DIP adapter**, archetype
  `smd-adapter`: numbered EXACTLY as `dip_footprint` numbers the DIP of that pin count,
  because every adapter brings chip pin N out on DIP pin N -- that is what lets a netlist
  drawn for the SOIC land unchanged. It goes in like a DIP (phase 2, keyed, an `ic` symbol)
  and is built like a module (a board on a male header's 2.5 mm plastic). Rows and outline
  are measured off five makers' boards (cited in `footprints.py`); the chip is JEDEC's
  outline, kept in `dims` so the 2D and 3D views draw one chip. Its height is the chip's
  top or the header's 3 mm tail, whichever is higher -- on a TSSOP it is the tail.
  `parsers/kicad_parts._ADAPTED` maps KiCad's gull-wing names to it, and leaves out every
  `-1EP` part on purpose: no adapter brings an exposed pad out. A catalog part keeps its
  names on the adapter only when the pin counts agree (`_same_chip`) -- an L293D is a DIP-16
  and the SO-20 sold under nearly its name is pinned differently.
- **`axial-...-v` / `-v2` is a resistor or a diode STOOD ON END**, archetype
  `axial-upright`: the body over pin 1 or pin 2 (`dims["standsOnPin"]`), the other lead
  bent back over the top. It is the one archetype whose body is NOT on its pins' centroid,
  so `body_extent` puts it on that pin's own position at the board's pitch -- never a
  millimetre offset, which would drift off the hole on another pitch -- and DRC, the placer
  and both views move with it. Pin 1 stays the anchor and a diode's cathode either way
  round. Its height is a standoff + the body + the loop of the bent lead, MEASURED off KiCad
  10's `*_Vertical*` models on the exact B-rep (`BRepBndLib.AddOptimal`; the plain `Add` box
  pads by the shape tolerance and reads 0.06-0.12 mm high). The table is in `footprints.py`:
  a size KiCad models takes its own loop, every other size its family's measurements joined
  by straight lines in the diameter (`upright_loop_mm`), so every borrowed mesh of one is
  inside the envelope with no tolerance, and `component-too-tall` and the guide's order
  (`guide._standing_phase`, by height) see a standing part at the height it stands. The
  DO-35 is KiCad's 4.0 mm long (`parsers.kicad_parts._DIODE_BODY_MM`), because a standing
  part's height is its length. A resistor and a diode are still one archetype each:
  `bodies.AXIAL_ARCHETYPES` is what the colour, the bands, the diode's band and the `D`
  letter ask, lying or standing. From above it is its end cap, so 2D prints no bands on it
  (3D does, read from the top) and a diode's band only as a ring when the cathode is up. The
  STEP file writes DRC's envelope, a cylinder as tall as the loop, not the body inside it.
  KiCad's `R_Axial_*_Vertical` and `D_*_Vertical_AnodeUp` / `_CathodeUp` (`_KathodeUp`
  before KiCad 7) import as one: anode up is the cathode, pad 1, under the body.

**A footprint the catalog has replaced is said so, and never moved.** A generated id builds
the same footprint for good, so a document saved on an id the catalog no longer places
opens exactly as it was: its pins are where the builder soldered them, and migrating it
behind their back would move them. `footprints.SUPERSEDED_FOOTPRINTS` names each old id, the
one that replaced it and what was wrong, and DRC's `superseded-footprint` (a warning, one of
`PYTHON_ONLY_RULES`) says it with the one step that fixes it -- choosing the part again under
Properties' Change... -- where it stays until that step is taken; a notice at load is gone
after one look. The first was the GY-521's, whose board stood below its header with VCC on
the left: the mirror image of the real module. `tests/test_superseded_footprints.py` holds
that the old id still opens with the same pins, that nothing the catalog places is
superseded, and that no golden fixture or example names one -- the day one does, that is a
recorded divergence, not a quiet one.

**Two-row headers are the one replacement that moves pins.** `hdr-2xN`, `hdr-2xN-ra` and
`idc-2xN` were the mirror image of the real header, which no turning mends, so a ribbon cable
put odd pins on even ones. The parts as made are the `-std` ids. The builders make those, and
`mirror_image=True` is for the registry (its 61 are a golden) and for ids already saved. A new
part comes from `offered_footprints()`, never `standard_footprints()`, which still holds the old
ones. `component.update` shifts the anchor (`replacement_shift`) so that the part stays in its
holes, but each pin number is in another one, so DRC asks for the wires to be drawn again.
`skt-2xN` matches KiCad's socket and was right: a socket is looked into, a header looked down on.
`tests/test_two_row_headers.py` holds the pins to Microchip's ISP drawing and KiCad's files.

## Four rules only the third dimension can see

`component-too-tall`, `jumper-under-body` and `heat-proximity` are why the 3D view is a
checking tool and not a picture (PLAN.md §8.4). Each of them has a second consumer that
must not be allowed to disagree with it:

- **`heat-proximity` and the placer** read one set of facts —
  `model.HEAT_SOURCE_ARCHETYPES` / `HEAT_SENSITIVE_ARCHETYPES` / `HEAT_CLEARANCE_MM` —
  and both measure between **body-box centres**, never anchors. An anchor is pin 1,
  which on a TO-220 is one end of the tab: rotating the part moves the body and not the
  anchor. Two numbers here would mean the optimiser separating parts to a standard DRC
  declines to confirm. `EDGE_SEEKING_ARCHETYPES` stays in `placer.py` on purpose — it is
  a placement preference, not a fact any rule checks. The COUNT of hot pairs goes through
  `geometry.box_centre_distance_mm` on the placed boxes, DRC's own arithmetic, because the
  placer's old `anchor + (min+max)/2` could land a pair on the other side of 12 mm from
  DRC's `((anchor+min)+(anchor+max))/2` in the last place — and a count on a threshold is
  exactly where the last place decides.
- **`jumper-under-body` and the router** both ask `occupancy.body_covers`. The router
  refuses to lay such a jumper at all, and the stripboard and breadboard planners lay
  one only where no pair of free holes keeps it out (`striproute.UNDER_BODY_COST`, by
  the same predicate), so DRC deliberately checks *less*: only holes
  strictly between the jumper's ends, because a body's bounding box covers its own pin
  holes and counting the ends would flag every jumper that lands on a part. DRC must
  never object to copper the router was willing to lay. DRC also leaves out parts mounted off the board (the
  `flying-leads` footprints), of which only the wires' ends stand on their pads, while the
  router still keeps clear of them: there too DRC checks less than the router does.
- **`jumper-under-body` and the build guide.** A flagged jumper moves from phase 7 to
  phase 1, because by phase 7 the part standing over it is already soldered down. The
  phase and the part-step note both come from `guide.trapped_jumper_ids`, so the order
  and the note cannot drift.

`doc.height_limit_mm` is `None` until someone says otherwise, and `component-too-tall` is
silent until then — with no case chosen there is nothing to be too tall for.

**`under-module` came later, and it is the same argument from the other side.** Rule 1 judges
every pair by courtyards seen from above, so a resistor between a Nano's header rows was an
overlap ERROR. But the Nano's board is 8.5 mm up on its female headers.
`footprints.raised_board` gives a module's seat, its `headroom` (the seat less
`UNDER_MODULE_CLEARANCE_MM`, 1.5, an estimate written down as one, for the parts on a
module's underside) and a pitch square of header moulding round each pin. Two predicates
in `geometry` then decide such a pair. `fits_under_raised_board` is the part's height
within the headroom and its body on no moulding, on the module's own face. Rule 1 lets
that pair go (`drc.fits_under`). `stands_under_raised_board` adds the board being over it,
and draws the WARNING, because the part is out of reach once the module is on. A part
inside only the courtyard's margin is neither. The placer asks both predicates of the
same boxes: `_pair_terms` stops counting such a pair as an overlap, and `under_pair` counts
the warning, priced at a warning's 100 (`PlacementWeights.under_module`), which is in
`PHYSICAL_WARNING_RULES`. So the placer never hides a part under a module on its own; a
builder who wants one there locks both. `test_under_module.py` walks the library across a
Nano, turned and not, and holds both counts to DRC's. The guide notes it at the low part's
step (`_part_notes_from_drc`). "Before it goes in" holds in any phase, because a module
soldered on its 2.5 mm spacer has room for nothing in the library, and a socketed one plugs
in last. No fixture carries a module, so no golden finding moved.

## Placement is arranged first and annealed second

`placer.arrange` builds a placement out of the NETLIST before the annealer ever runs, and
half the restarts start from it (`PlacementOptions.seed_from_arrangement`). Annealing
improves an arrangement; it does not invent one, and every restart starting from the
document's own layout meant the search only ever sampled basins around wherever the parts
already were. Three rules carry it:

- **Parts are ordered by connectivity** — the best-connected first, then whichever unplaced
  part is most tied to those already down — and **ground and power nets reaching three or
  more parts are left out of that graph**. Same call `schematic.py` makes drawing them as
  rail glyphs: a rail touching everything makes everything adjacent, and the ordering
  degenerates back to the alphabet it exists to escape.
- **Connectors take the edge before anything else can have the room**, alternating sides,
  turned so their pins run along the edge rather than into the board.
- **Everything else packs into lanes**, one hole of board between parts and a clear row
  between lanes. `ARRANGEMENT_GAP` is 1 and not 0 because a courtyard is padded by half a
  pitch: parts in touching hole cells have courtyards meeting *exactly*, and the overlap
  predicate compares floats.

**Lanes pack by courtyard, and packing by body was measured and is worse.** Once the
courtyards grew to hold the real packages, `_shapes_of` packing pins ∪ `body_extent` instead
of pins ∪ courtyard looked like free room. Measured over the six examples at seeds 0-3, it
costs more routed cost on every path: Place on the Board 8325.3 → 8580.9, Auto-place
8115.9 → 8152.7 with the parts kept and 8394.5 → 8423.5 with the biggest shoved into a
corner. It had measured better (8080.2 → 7910.8) before a TO-220 stood behind its pin row,
which is why a packing verdict is re-measured on the commit it lands on, not quoted from an
older one.

**Whether the seeded restarts still pay is a wash, and they stay.** Over eight seeds,
seeded against unseeded: the four fixtures of
`test_the_constructive_seed_reaches_boards_the_annealer_does_not` 2019.5 / 2080.7, Auto-place
on the six examples 16279.9 / 16054.5 with the parts kept and 16832.5 / 16725.7 with the
biggest shoved into a corner, Place on the Board identical by construction (its document is
already the arrangement). One run moves anywhere from 19% better to 37% worse with the
seed, so the totals sit inside the noise. Turning seeding off was set against a rule fixed
before the numbers came in -- unseeded ahead by more than 2% on both Auto-place totals and
no run more than 10% worse -- and met neither half. The reason the seed was added,
restarts that only ever sample basins round the user's own layout, does not show as a cost
on these boards: the unseeded restarts, every one of them from the document, do as well in
total, so the search is not trapped there. That test stays a strict xfail, because at its
two seeds the unseeded restarts win.

`ArrangeRequest.mirrored` is not decoration — a part on the solder side has reflected pins,
and the first cut of this ignored it and laid a mirrored DIP-8 a column off the board.

**Two cost terms answer to two consumers each, the same shape as `heat-proximity`.** The
`edge` term measures from a part's COURTYARD to the outer edge of the SUBSTRATE
(`board_edge_margin_mm`, so a printed border counts as board in the way) — never from the
anchor, which is pin 1 and moves to the far end of a header when it turns. The `lanes` term
counts the distinct rows, or columns, that parts *start* on, keyed on the pins rather than
the anchor for the same reason, and is maintained incrementally on `_State` beside the
collision and strip-conflict counters because it is global in a third way: moving the last
part off a row deletes a lane every other part was sharing.

Its weight is set from a measurement rather than from taste — most of the tidiness is free
(1030.2 → 1030.9 of routed cost for 6.20 → 4.57 lanes over ten fixtures and three seeds),
and past ~1.5 the term starts buying alignment with wire.

**`_build_cost` strips the board's copper before scoring, and that is the whole meaning of
the comparison.** Every arrangement is asked one question — what would it cost to BUILD
this — and it is only an answer if all of them are asked it from the same starting board.
They were not: the baseline is the user's own document, whose copper still fits its own
parts, so the router found nothing left to do and returned almost nothing, while every
candidate has moved those parts, so its copper is stale and the router priced the whole
board again. On `atmega328-relay` with one part shoved into a corner the baseline scored
119 against 936–959 for four arrangements that beat it on every other measure. **Autoplace
could therefore never move anything on a board that had been routed** — which is every
board anybody would think to ask about. Pinned by
`test_what_a_placement_costs_to_build_ignores_the_copper_already_on_it`.

**An unchanged placement says what it compared.** `PlacementPlan.route_runner_up` carries
what the best REJECTED arrangement would have cost, for one reason: ten seconds of work
reported as "Placement unchanged" is indistinguishable from a broken button, and the same
ten seconds reported as "nothing found would be cheaper to build than the board you have
(796 against 845)" is an answer somebody can disagree with by asking for another
arrangement.

**Doing nothing is a candidate in `_pick_best`.** A constructive placement is not descended
from the user's board, so nothing else would stop it winning the routing comparison while
still being worse than leaving the board alone.

**`placer.place_design` is "Place on the Board"**, as an engine function the window, a board
trial and `tools/build_examples.py` all call: `arrange_design`, then everything the lanes had
no room for CROWDED IN where it overlaps least (`_crowd_in`), then `plan_placement` with the
parts already on the board locked. The crowding step is the reason it exists: the lanes keep
a hole between parts and a row between lanes, so they run out long before the board does,
and the window used to leave those parts in the design with a count in the status bar — a
24-part design on 7 × 9 cm came back five parts short, and the board looked too small when
it was the packing that was. If the annealer cannot make the board legal, the part in the
most trouble goes back to the design, one at a time, until it is (`_conflicts_by_part`, the
same terms `is_legal` reads). `DesignPlacement.document` is the input with the payload
applied through the real `part.place`, so what a trial judged is what the bus will hold.

**LEDs that belong together go in as one part** (`lightrow.py`). Three or more LEDs of one size on
a shared net, each with its own resistor, are handed to the placer side by side in the order of
their names, resistors behind them, so the placer and its goldens did not change. Smaller boards
take rows of four or five; where no row fits, and on stripboard and breadboards, the parts are
placed one by one.

**A controller's USB cable is kept off the board.** `PlacementWeights.plug` (2.0) prices each mm of
board between a module's USB socket and the edge it faces, as `entry` does for a screw terminal; no
DRC rule says it. A module's half turn is onto its own holes, `_bring_sockets_out` turns or slides
the whole layout where that lowers the total cost (never with a locked part), and `_rank` adds half
a wire's weight per mm to the routed cost. Breadboards are left out, where pricing it made rail
jumpers longer. Over 68 layouts, more than half the plug lay over the board on 50 without it, 13 at
weight 1.0 and 6 at 2.0 (total wiring cost 15100, 15287, 14186). `tests/test_usb_sockets.py`.

## Which board to buy is tried, not estimated

**A stock board is a product, and a product comes in sizes** (`boardfamily.py`). A
`BoardFamily` says once what one kind of board is -- material, mask and finish, pads, the
strip down its short edges (always outside the grid), its corner holes, its legend, what
it is printed with -- and `BoardSize`s say which boards of it are sold, landscape, so the
letters run along the long edge as on every photographed board. `board_for` makes one,
and `board.applyPreset` puts it on the document in one undo step; the board designer edits
a family and a user's own is saved through `family_to_json`, which carries a format number
from the first version. A grid count two sources disagree on is two sizes of one name, and
a count this application shipped whose grid runs so close to the edge that no strip fits
is a size sold without one (`BoardSize.strip`). `family_problem` is the one refusal and
names the field it is about. `test_every_board_of_every_family_is_accepted_and_clean` holds
the catalogue to the command and to DRC.

**The stock boards ARE the families' stock sizes** (`boardfamily.STANDARD_PRESETS`: the first
size of each name, so a variant is offered where a board is designed and not where one is
chosen). `board_from_preset` makes the family's board and then gives it back what a stock
board never decided -- the board type and the pads, drill and thickness of the board it
replaces -- and `preset_edge_connectors` / `preset_mounting_holes` ask the family of the
board as it is. The switch to them, on 2026-11-03, turned every stock board landscape
(letters along the long edge), moved its strips outside the grid and its corner holes into
the border, gave the phenolic boards the corner holes they have, and took the grid counts
from the suppliers' listings; the examples were rebuilt and the board trials re-measured
in the same change. A document keeps the board it was saved on: only a new board and the
board chooser see the change. It also showed a finger-length check that measured the
margin across one axis and the longest finger across the other, which only the portrait
boards had let pass.

**Breadboards are families too**, so the designer is the one place a board is chosen. A
family of type `breadboard` or `solderable-breadboard` carries a `BreadboardSpec` -- the
channel in mils, the -flex narrow columns, a solderable board's border -- and its sizes are
named by tie-point count ("830"), their grid and outline worked out by `pattern_sizes` for
that channel. `board_for` builds through `breadboard.pattern_board`, so thickness, drill and
pads follow the kind exactly as they always did, and `family_problem` checks the result
against `breadboard.board_problem`'s own words. A breadboard is never in `STANDARD_PRESETS`:
its sizes are its pattern, and the board trials offer none for one.

`placer.suggest_boards` lays the circuit out on every stock board with `arrange` — as the
PRODUCT, fingers and corner bores reserved (`commands.preset_payload`) — and
`recommended_board` takes the first it fills to `ARRANGEMENT_FILL_LIMIT` or less. That used
to be the answer, and it was calibrated on itself (the examples sat at 21–30% on the boards it
had recommended for them) and a board and a half too big: atmega328-relay went to 9 × 15 cm
and builds just as cleanly on 7 × 9. It is now only the REFERENCE.

`boardfit.choose_board` answers the question by building. It tries the reference, then every
smaller board of the family largest first, each with `try_board`: `commands.document_on_preset`
(`board.applyPreset` without a history — ONE function, three consumers: the bus, the trial and
the dialog's pictures, pinned field for field over every preset), `place_design`, the
autoroute with the engine's defaults, DRC. A smaller board is accepted when every part is on,
every connection routed, no DRC error, no warning of `PLACEMENT_WARNING_RULES` the reference
does not have — the placer's own `PHYSICAL_WARNING_RULES`, so the judge and the placer's
ranking cannot disagree about what a placement is responsible for — and the routing cost is
within `ROUTE_COST_TOLERANCE` (1.20, the user's choice of "balanced") of the reference's. The
search stops at the first rejection or after `MAX_SMALLER_BOARDS_TRIED`, and recommends the
smallest accepted board.

Four things about it are load-bearing:

- **A trial places exactly as the window does** (`TRIAL_PLACEMENT_OPTIONS` is the placer's
  default at seed 0). Lighter options were measured and rejected: a verdict compares ONE
  placement with ONE, an anneal's routed cost varies by seed, and a lucky reference rejects a
  board that builds perfectly well. `tools/measure_board_choice.py --seeds 0 1 2 3` is the
  measurement, and the constants' docstrings quote it; run it again before changing either.
- **A trial cut short is thrown away, not judged.** `try_board` returns None when
  `should_stop` fired, and `BoardChoice.complete` says the search did not finish.
- **Labels written on the board do not stop a trial**: text somebody placed for the board they
  had says nothing about where parts go, and is dropped if the smaller grid cannot hold it. A
  part already DOWN that the smaller grid strands is different — that board cannot take the
  design, and says so as `too-small`.
- **Nothing is tried on a stripboard**, whose boards are judged by `striproute` and on which no
  tolerance here was measured; the reference is the answer, as it always was.
- **Open observation: the descent stops at the first dearer board.** Measured at seeds 0-3 on
  the stock boards of 2026-11-03, nano-relay's 7 x 9 cm (now 31 x 26) routes at 1.17 times its
  9 x 15 reference at seed 0 and 1.23 at seeds 1 and 2, so at those seeds the question stops
  there and recommends the reference, where it used to go on to 6 x 8 (the 35 x 27 7 x 9 routed
  at 1.03). ne555-astable's 4 x 6 at seed 1 is the same, at 1.23. Seed 0, which the window
  asks, was unaffected (measured 2026-11-03, before the hop fold): 6 x 8 and 2 x 8. The next
  bullet says what the fold did to it. Going on past one dearer board would settle it and is a
  change to the question, to be measured on its own -- not done.
- **The cut was re-measured after the router's hop fold (2026-11-25) and left at 1.20.**
  The fold first also offered a link folded into ONE hop as a "hopped solder trace" at the
  hop's price, beside the insulated wire it is -- one jumper at two prices. That made
  ne555-astable's 5 x 7 reference cheaper (175.8 to 167.8) while its 2 x 8 stayed put, so the
  ratio went from 1.18 to 1.22 and two examples moved up a size (ne555-astable to 3 x 7, the
  Supply board to 7 x 9). No cut fitted the gap: the highest accepted ratios at seeds 0-3 were
  1.17 and 1.16, the lowest dearer 1.21 and 1.22, and a cut that kept 2 x 8 would have accepted
  nano-relay's 7 x 9 at seeds 1 and 2 too. Pricing that jumper once, as the wire, put both
  boards back: ne555-astable's 2 x 8 at 1.18 and the Supply's 6 x 8 at 1.16, its 5 x 7 dearer
  at 1.22. A link the search finds as one hop on its own still gets both prices, as the
  original engine gave it: that survives only for the differential proof, whose golden routes
  record it. 2 x 8 at 1.18 is 0.02 under the cut; one anneal is the edge, again.

`placer.placement_inputs(doc)` is the key a placement worked out earlier is reused by — blind to
the sheet and to what a save changes, and to nothing else, so a field added later counts until
somebody declares it blind.

## A pad is not always round, and the board may say where it is

`board.pad_shape` can be `oblong`, which gives a pad **two different neighbour gaps** —
tight along its long axis, comfortable across it. That is not decoration: R5'
(`solder-trace-proximity`, the most valuable rule in `drc.py`) is entirely about that gap,
so it is measured per pair by `geometry.copper_gap_mm`, which also accounts for a pad
widened into an edge-connector finger. Never reintroduce a single board-wide
`pitch - pad_diameter`.

**R5' fires on a run beside a PIN, once per physical pair** — not on a run beside another
run, and not once per conductor that can see the gap. Both gaps are the same 0.6 mm; the
difference is attention. A run beside a run is one you are laying yourself, on the face you
are looking at, in the same phase, and parallel returns are how dense perfboard is built —
the NE555 routed solder-first produced **51 findings on a board the tool had just routed**,
30 of them runs beside runs and 20 of them the same gap named from both ends. A run passing
a pin is a pad from a part soldered three phases ago with a lead for solder to wick up. The
router still prices the proximity, so it steers around it; it just no longer argues with
the style it was told to use.

`board.labels` is the legend printed on the board itself, and by default it is the
`A`..`Z` / `01`..`22` of the addresses `coord_to_hole_ref` produces: `printed_row_label`
only adds zero padding for *rendering*, and `hole_ref_to_coord` still rejects `A07`.
**A board may print a numbering of its own instead**, per axis (`BoardLabels.columns` /
`rows`, an `AxisLegend` of runs, `every` and `digits`): an 8 × 12 cm board prints A..Z and
then A..P again along its long edge, and a Protopatch numbers both axes and marks every
fifth hole. That is what is DRAWN and nothing else. Every address stays the tool's own
(`C7`, `AA12`), because a printed run that repeats cannot name a hole by itself;
`hole_ref_to_coord` refuses anything printed, the guide says once how the board's print
maps to the addresses, and the hover names a hole both ways. A run of letters counts on past Z
the way the addresses do (AA, AB, ..) unless its axis says `letters="doubled"` (AA, BB, .. ZZ,
as some boards print, #16); the style is how a run is READ as well as printed, so
`parse_legend_runs`, `legend_run_spans` and `legend_problem` all take it -- `AA-ZZ` is 676
holes in one and 26 in the other, and `AB-CC` is no run at all in doubled letters. `geometry.printed_label` is
the one function the 2D legend, the 3D legend and the 1:1 print draw from;
`legend_problem` is the one refusal, asked by `board.set` and by `persist` alike; and
`view2d.legend_is_readable` is true only for a legend of the addresses, so the ruler
comes back on a board with its own numbering. Silkscreen is
physical, so it scales with the board (`scenetext.draw_physical_label`) — the exact
opposite of the rulers and reference labels, which hold a screen size (`draw_label`).
Both exist because a millimetre-sized font is a fraction of a point, which some engines
draw as nothing while reporting no error.

**`board.printed` is the rest of the silkscreen** (`model.BoardText`): the size and batch
code a stock board carries in a border ("5cmX7cm"), a maker's name along an edge. It is
placed by EDGE and a share along it, never by millimetres, because that is how a board
prints it, and `geometry.board_text_placement` centres it in the same bare strip the legend
uses (`legend_strip_mm`), turned on its side on the left and right. That one function is
what the 2D item, the 3D actors and `printed_label_is_clear` ask, so a legend letter under a
printed line is left off in both views: two inks are not printed over each other, and the
address is what a board leaves off. `geometry.board_text_problem` is the one refusal,
asked by `board.set` and by `persist`. Empty, it is left out of the file.

`mounting_holes` and `edge_connectors` sit on the *document* (like `cuts`), so each is its
own command and its own undo step. A mounting bore removes copper from pads it was not
drilled on — `geometry.consumed_holes` is the single answer to which — and a pin left on
one is a DRC *error* about physical impossibility rather than likely failure.

**`geometry.unusable_holes` is that fact plus the fingers, and it has THREE consumers.** A
bore has taken the pad, or a finger is solid copper with no bore at all
(`undrilled_holes`); either way nothing can be soldered there. `drc.py` reports a pin or a
run on one, `placer.py` prices it beside a collision and refuses to call such a placement
legal, and `router.py` treats it as a wall and refuses an endpoint on one. All three used
to disagree: the planners produced boards the checker called errors, which surfaced the
moment the shipped examples moved onto the boards suppliers actually sell — a 6 × 8 cm
board has a finger strip down two edges, and a board edge is exactly where the placer's
`edge` term is pulling the connectors. A CUT is deliberately not in the set: a cut destroys
the copper and leaves the hole, so a lead still fits and what it is soldered to is nothing,
which is `cut-track-conflict` and a different question.

Three things here were got wrong first and corrected against photographs of real boards;
they are easy to get wrong the same way again:

- **Oblong pads on a real board are only the edge strip**, not the whole grid. The
  interior is round. "Oblong pad" and "edge-connector pad" are the same physical thing,
  which is why a finger ON the holes replaces the grid pad rather than covering it —
  `geometry.holes_without_grid_pad` answers that for both faces.
- **On the stock boards the strip stands OUTSIDE the grid** (`EdgeConnector.outside`).
  Every photograph of one with a strip (the green double-sided 5 × 7 and 2 × 8, the
  phenolic 5 × 7) has its lettered grid run to its last row untouched and the strip in
  the border beyond it; a finger on the holes, the only kind there was, cost a 5 × 7 two
  of its rows. An outside finger replaces no pad and drills nothing, so it is in neither
  `holes_without_grid_pad` nor `undrilled_holes`, and `edge_connector_at` never answers
  with one. It runs from the edge (less its inset) to `OUTSIDE_FINGER_GAP_MM` short of
  the outermost pads, or shorter if asked; `edge_finger_rect` is still the one rectangle
  both renderers draw and the bores cut (`surviving_finger_holes` asks the bore's
  geometry, since there is no hole for it to consume). `edge-connector.add` and
  `board.set` refuse one where the border leaves less than `OUTSIDE_FINGER_MIN_MM`. The
  field is left out of the file when false, so every older file is a strip on the holes.
  The presets still lay theirs on the holes: moving them changes which board the board
  trials choose, which is its own measured change.
- **Fingers stop short of the edge** (`inset_mm`); the strip outside them is where the
  row numbers are printed. `legend_strip_mm` asks the *document*, not the board, for that
  reason. An OUTSIDE strip leaves two bands, its inset and the gap between it and the
  pads, and `legend_band_mm` puts the print in the wider: the green 5 × 7 prints its row
  numbers small between the grid and the strip. It is per EDGE, where `legend_strip_mm` is
  per axis, because a strip along one edge says nothing about the other.
- **The legend is laid out once** (`geometry.legend_layout`): which edges each run is
  printed on (`legend_edges` -- `BoardLabels.letter_edges` / `number_edges` when the board
  says, `all_edges` otherwise, because the green board prints letters along the top and
  numbers down both short edges), the band on each, and one cap height. The 2D legend, the
  3D one and the print all take it; they used to each work it out.
- **A finger has a shape** (`EdgeConnector.shape`): rounded, a stadium (the green boards'
  strips) or square (the phenolic ones'). Rounded, what every finger was drawn as, is left
  out of the file.
- **Corner mounting holes sit in the border** via `offset_x_mm` / `offset_y_mm`, eating
  no pads. Always go through `mounting_hole_centre_mm`, never `hole_to_mm(mount.at)`.
  This was got wrong TWICE: first by pushing the bore into the border by one offset on
  both axes (0.20 mm from one edge of a 5 × 7), then by moving every bore onto the grid's
  corner position, which cost four pads and was not the board in any photograph. A
  preset's bore stands `CORNER_HOLE_WEB_MM` plus its radius in from BOTH edges, clear of
  the corner pad by `FINGER_BORE_CLEARANCE_MM` (`geometry._border_corner_bores`), and
  falls back to the corner position only where the border cannot hold it. Its screw-head
  keep-out is drawn while the pointer is on the hole or DRC has a part in it, never
  otherwise: a dashed orange ring on every hole read as copper the board does not have.
  A printed letter is left off only where the bore takes its INK (`legend_ink_width_mm`),
  not the whole slot a label may grow to.

`board.single_sided` is the cheap phenolic board: copper on the solder side only. Both
renderers still draw the holes on the bare face — a face with neither holes nor pads is a
blank slab.

**In 3D the board is PUNCHED, not painted.** A face is one tile — a pitch square with its
hole taken out (`view3d._tile_with_hole`) — glyphed at every hole, so both faces of a
945-hole board cost one source and two actors where a boolean subtraction per hole would
be nearly two thousand. Tiles are exactly a pitch across so neighbours share an edge; the
strip left over is the printed border, as rectangles, and a mounting bore is cut out of
whichever of the two it lands in. A bore has two answers and they are not one: the holes it
OPENED into itself (`geometry.holes_in_bores`), whose tiles are its patch, and the holes whose
COPPER it took (`consumed_holes`), which is DRC's and more of them. An M3 bore on the grid takes
the copper of its four neighbours and leaves their holes, so each of those is drawn as itself
less the bite (`view3d._bitten_tile`), and in 2D as a hole with no pad (`PadGridItem.bare`).
The patch used to cover all five, solid, and every such screw stood among four blind holes.
Its centre comes from `mounting_hole_centre_mm`, never from `mount.at`, and one that breaks out
of the board's edge leaves a notch there (`_side_without`, `_notch_wall`).
Every lead is drawn through its hole and trimmed just past the far copper
(`view3d._through_hole_pieces`), which is the only evidence the solder side has that
anything came through it. The board's own copper -- a stripboard's strips, a solderable
breadboard's clips -- is punched the same way (`view3d.build_strips`): one holed piece per
hole, glyphed, sitting `STRIP_UNDER_PAD_MM` behind the pads. It was a solid bar per run
standing a few hundredths OVER them, so from underneath no strip had a pad or a hole in it.

## Parts are shaded as materials, and the room is generated too

**Phong describes a HIGHLIGHT and says nothing about what a thing is made of.** That was
why the 3D board looked like painted card whatever numbers were tried: thirty call sites
each guessed a specular reflectance and an exponent, and there is no value of those two
that makes aluminium look like aluminium — what separates a crystal can from a DIP is that
one is a conductor and reflects the room in its own colour and the other scatters.
`view3d._finish` is now the single place a property is set, and it says it in two numbers
a person can check against a part in their hand: `metallic`, which is 0 or 1 and never
between, and `roughness`, which is the whole difference between moulded epoxy and glossy
nylon, or between a solder fillet and the tinned wire running into it. The materials
actually on a perfboard are named once at the top of the file; a builder names one rather
than inventing numbers, which is what stops a solder run and the bead at its end being
given two finishes and drawing a seam that is not there.

`bodies.Surface` carries the pair for the archetype-level answer, beside the Phong numbers
the 2D view still uses for its gradient — one table, two renderers, as before.

Four things here were got wrong first, and each has a test:

- **A colour reaches the shader as ALBEDO, not as sRGB.** `BODY_STYLES` is picked as hex,
  which is sRGB; a physical shader multiplies the fraction of light a surface returns, and
  the two differ by a gamma curve. A DIP's `#24262d` is 0.14 one way and 0.017 the other,
  so handing over the first number renders black epoxy as mid grey — every part on the
  board washed out together, which reads as "the lighting is wrong" rather than "the
  colours are wrong". `_finish` converts, which is why it must be called AFTER `SetColor`.
- **A PBR material with nothing to reflect is a flat colour.** Metallic and roughness
  describe how a surface answers its SURROUNDINGS, and two lamps in the void are not
  surroundings — a tinned can under them comes back darker than it was under Phong,
  because a mirror pointed at nothing is black. `apply_environment` gives every surface a
  whole room, and **the room is BUILT, not downloaded**: PLAN.md D6 applied to lighting
  rather than to geometry. Six small float faces of gradient plus one bright rectangle
  overhead, which is the only room this view is ever set in. The rectangle is the part that
  matters — a cylinder under a point light has a round dot on it and a cylinder under a
  softbox has a long streak, and the streak is what the eye reads as a photograph. Values
  run past 1.0 because the lamp has to be brighter than the room or a smooth surface has
  nothing to pick out.
- **`SetColorModeToDirectScalars` is the one call without which this is a rainbow.** A
  `vtkTexture` maps scalars through a lookup table by default and VTK's default table is
  the jet colormap, so the room came back as a spectrum and every metal part reflected it.
  And `SetEnvironmentUp` is the one that is easy to leave out and hard to see the absence
  of: VTK's environment frame is Y-up and this world is Z-up, so without it the lamp sits
  off to one side and everything is lit from the wrong place — consistently, which makes it
  look odd rather than broken.
- **Both of these can be turned off, and only these.** `PERFBOARD_STUDIO_SIMPLE_3D=1`
  makes `apply_environment` and `apply_contact_shadows` do nothing. They are the only
  things in this view that ask a driver for anything unusual — a float cube map with a
  prefiltered mip chain, and a second render pass with its own framebuffers — and VTK does
  not raise when a driver cannot do something, it ends the process, which is the whole
  reason `offscreen_gl_available` spends its crash in a child. What is lost is the room and
  the shadows; every material and every borrowed package stays, which is still a great deal
  more than the flat shading this replaced. Read from the environment on every call rather
  than cached, because a variable somebody can set and restart with is the only tool they
  have against a crash that happens before anything is logged.
- **Contact shadows are what make a part sit on the board.** Every solid is lit as though
  nothing else were in the scene, so a DIP and the board under it were two objects at the
  same brightness meeting at a line. `apply_contact_shadows` is one SSAO pass and its
  radius is in millimetres; it RETURNS whether it took, because it is the one piece of the
  render that is a luxury and a machine whose OpenGL is too old should get a flatter board
  rather than no board.
- **The pass chain ends in an exponential tone curve** (`TONE_EXPOSURE`), because the room
  is deliberately brighter than a screen and nothing brought it back into range: bare metal
  seen from the side clipped to a flat white slab. The exposure is set so the board's mean
  colour does not move; Reinhard and the filmic curves darken the midtones — the colours
  `BODY_STYLES` shares with 2D — by 6–10 %, which is why they were not used. It rides with
  the contact shadows, so `PERFBOARD_STUDIO_SIMPLE_3D` turns it off too.

**Image-based lighting costs nothing per frame and a great deal per RENDERER.** Before a
renderer's first frame VTK fills an irradiance map, a prefiltered map and a BRDF table, at
defaults sized for photographed HDR environments. On a GPU that is milliseconds; on a
software renderer it was the whole of the 3D cost — the macOS CI runner (Apple Software
Renderer) spent 78 s of a 102 s first frame on the BRDF table alone, and its CI job went
from 3 minutes to two hours when the lighting landed. `_IRRADIANCE_PX` and `_BRDF_TABLE_PX`
size the two that were measured to matter, and the step images come from ONE renderer with
two cameras rather than a window per face. So: never build a renderer per image, and
measure a new lighting feature on software GL before trusting a GPU's timing. Mesa's
`opengl32.dll` from `pal1000/mesa-dist-win` loaded through `os.add_dll_directory`, with
`GALLIUM_DRIVER=llvmpipe`, is software GL on Windows — though llvmpipe vectorises arithmetic
that Apple's renderer does not, so it UNDER-reports exactly the table that cost the most.

`_dim` and `_pick_out` are a pair, and under PBR the way to push a part back is to ROUGHEN
it — dropping the old specular did nothing at all once the parts were materials.

**A moulded case has no knife edges, and `_moulded_box` is why a DIP stopped reading as a
black rectangle.** A `vtkCubeSource` meets its neighbours at a knife edge, and a knife edge
takes exactly one shade — this face flat, the next face flat, a line between them. An eye
finds an object's edge in the highlight running along it, and there was nowhere for one to
sit. Sixteen vertices fix it. Only the HORIZONTAL edges are cut: from anywhere this view is
looked at the top edge is the one seen against the board, and cutting the four vertical
corners as well doubles the geometry to change a silhouette nobody is looking at. The
feature angle on the normals keeps the chamfer a crease rather than smearing it into the
faces either side, which is the other way to get this wrong — a DIP that looks inflated.

**There is deliberately no golden IMAGE for the 3D view**, unlike `test_render_golden.py`'s
2D one: VTK draws through whatever OpenGL the machine has, and a mean-colour comparison
across the three-OS matrix would fail for reasons nobody can act on. What is held still
instead is every decision above, including "no actor is left on Phong" — a scene with both
models in it lights its two halves by different rules, and the leftover half reads as a
sticker stuck onto the picture.

## Packages borrowed from KiCad, and what was NOT borrowed

**PLAN.md D6 chose parametric generation and gave three reasons: zero assets, a body that
cannot disagree with its own footprint, and no share-alike licence inherited into an
Apache-2.0 project. Two of them are untouched.** The third did not survive looking at the
result — a potentiometer generated from a diameter and a height is a disc with a peg on it,
a relay is a box, a screw terminal is a block with no screws in it. `ui/partmodels.py` reads
meshes of the real packages, converted from KiCad's `packages3D` library by
`tools/import_kicad_models.py`.

What keeps everything D6 was protecting:

- **The generated body is still the fallback, for every part.** A footprint nobody mapped, a
  part asked for by a generated id, a build that shipped without the meshes — all of them
  draw exactly as they did. `test_a_board_still_renders_with_no_models_at_all` is the pin.
  ONE exception, and it is narrow: a resistor or a diode stood on end exists only as a
  generated id, so the ids that are EXACTLY one of KiCad's `_Vertical` packages -- the id the
  importer gives that package, read off it by the converter (`STANDING_MODELS`), never a
  second table -- have its model. Every other standing size is generated.
  `tests/test_axial_upright_meshes.py` holds the index to the importer and every piece inside
  DRC's envelope at every turn and flip. A resistor over pin 2 is the pin-1 model turned
  (`like` in the index, placed by `partmodels.PartModel.turn_deg`/`offset` before the mirror),
  not a copy; and a piece that is the same triangles as another is one file, named twice.
- **Only the shape ABOVE the board is borrowed.** The converter cuts every model at the
  board surface and this application draws the leads, because it knows the board's
  thickness, where the copper is and how far past it a trimmed lead stands. A model's own
  legs are drawn untrimmed for a 1.6 mm board and would hang out of the solder side.
- **The body keeps OUR colour.** `bodies.BODY_STYLES` is one table for the 2D view, the 3D
  view and the guide's step images; a red LED coming out a different red in two of the three
  would be giving that up for a borrowed mesh. The converter marks the biggest non-metal
  piece as the body and it is painted from our table. Leads, tabs and the gold on a header
  pin keep the colour they were drawn with, because our table has no opinion there. A
  DIODE'S BAND is the exception, because the table does have one: it is the style's accent,
  which the 2D view draws, so `view3d._pieces_for` paints the mesh's own band with it and
  prints no second band of its own (there were two, at different ends of the barrel).
  A GENERIC BOX is the exception the other way round: its grey is what the table says about
  a part it knows nothing of, and a model knows the part, so `bodies.style_for` gives a
  `generic-box` with a model the model's body colour -- a character LCD's board is green
  and a 7-segment display's case black, in all three places at once. The converter's
  "biggest" is counted in triangles, and where that is not the case (a 7-segment display's
  segments outnumber it) `Model.body` names the piece. Where KiCad painted the model as
  another variant than the part builders hold, `Model.colours` swaps the colour at import,
  chosen from rendered candidates: the LCD's glass is yellow-green rather than KiCad's
  beige.
- **Materials are ours**, so a borrowed mesh answers light by the same rules as a generated
  one. The index names one of `view3d.MODEL_MATERIALS`; a name the renderer does not have is
  caught by a test rather than shaded as plastic in silence.
- **What is printed is still ours.** A KiCad resistor is a bare barrel — the library has no
  way to know what value a part is and this application does — so `_axial_markings` prints
  the colour code and the cathode band on the borrowed body. It takes the BARREL's own
  radius and length from the mesh, because a footprint describes a package family and a
  model is one part in it: printing at the footprint's size puts the bands inside the body,
  where they simply vanish.
  The two parts with no mesh print too: a relay's case and a potentiometer's cover carry the
  part's VALUE (`view3d.PRINTED_ARCHETYPES`, `_marking`), the one line of a real part's
  print the document knows. ASCII only, because `vtkVectorText` drops every other letter,
  and "Röle" printed as "Rle" is a wrong label rather than a short one.

Three things about the mapping:

- **A model is only named when it IS the package the footprint describes.** The converter
  prints the courtyard against the model's own size for every entry, and where nothing
  matched — the 16 mm potentiometer, the 0.3-inch 40-pin DIP — there is no entry and the
  generated body stands. A model whose leads are 5 mm apart on a footprint whose holes are
  2.54 mm apart is a part standing on nothing. THE BODY COMES FIRST, THE PITCH SECOND: where
  KiCad has the package only at another pitch, the model is centred and its legs splayed
  onto our holes (`splay`), as a builder bends them -- the radial cans, and `r-axial-5`, which
  took KiCad's 9 mm DIN0309 at its own pitch and so drew a part 2.7 mm longer than the body
  DRC measures. A model of a module WITHOUT the header it is soldered in by stands on
  nothing too: Winstar's WC1602A is the display alone, 4.4 mm up with no leg to the board,
  so `Model.header` merges KiCad's own straight header in under it, pin 1 on pin 1
  (`tests/test_model_leads.py` found it, as it finds any model whose legs miss a hole).
  A part in the same case as a KiCad model at another height takes that model scaled in z
  (`Model.height`): the 8.5 mm passive buzzer is the 9.5 mm active one's can, its legs'
  feet left where they meet the board. A part KiCad has no model of at all, beside a smaller
  sibling it has, takes the sibling's case scaled to the part's own drawing
  (`Model.case_size`): the DHT22 is the DHT11's grilled case at Aosong's 15.1 x 7.7 x 25.1
  mm, white -- a stretched grille that reads as a DHT, where a white box read as nothing.
  A part whose legs are under its body and stand beside our holes -- the SRD relay's blades
  off the grid, the RGB LED's legs 1.27 mm apart -- is drawn without them (`Model.leads`):
  what shows is the body, the leads through the board are ours at the pads the footprint
  has always had, and no document moves. `LEGS_UNDER_THE_BODY` in `test_model_leads.py`
  names each, and holds it sitting on the board over them. A relay with a model takes the
  model's colour as a generic box does (`bodies.MODEL_COLOURED_ARCHETYPES`): the table's
  slate was a guess at a relay nobody had measured, and a Songle relay is blue.
- **Position is not measured, because it is already right.** A KiCad through-hole model's
  origin is pin 1 and its axes run the way this world does — x with the column, y against
  the row. Both follow the footprint, and this project's convention is written down as "the
  anchor is pin 1, at grid offset (0, 0)". A quarter turn of a component is minus a quarter
  turn about world z: the footprint frame counts rows downward and the world counts them
  up-negative. A MIRRORED part's mesh is reflected by `view3d._mesh(path, mirrored=True)`,
  winding put back, and never by a negative actor scale: a reflecting actor shows the camera
  back faces, and two-sided lighting lit every mirrored package from inside
  (`test_no_borrowed_package_is_drawn_inside_out_when_it_is_mirrored`).
- **A header is the one package that is a repetition.** KiCad ships a model per length,
  forty per row count; one pin mesh glyphed at the holes is the same picture for a fortieth
  of the library, and it is what lets a header of a length nobody shipped a model for be
  drawn at all — which matters, because header footprints are generated on demand.
- **A screw terminal is the second.** A MKDS-1,5 block is an end plate with the first way,
  N − 2 identical middle ways and a last way — MEASURED: assembled, the three slices match
  KiCad 10's own 2- to 16-way models colour by colour (relative surface difference under
  1e-7). So `screw-terminal-head`, `-way` and `-tail` are cut out of the 3-way model
  (`Model.clip`, 38 KB together, where the thirteen models from 4 to 16 ways would have been
  1.5 MB) and `view3d._terminal_block_pieces` puts one at every pin, each turned and mirrored
  about its own pin. They are cut on the MESH (`import_kicad_models.clip_x`), not the STEP
  solid: a boolean makes new faces and the colours are keyed on the old ones, so half a
  block's nylon came back lead-grey. The 2- and 3-way blocks keep their own whole models;
  `tests/test_terminal_meshes.py` holds the slices to them.
- **A vertical terminal's header is the third**, cut the same way at the same places out of
  KiCad's Phoenix MSTBVA 2,5/3-G-5,08 (`screw-terminal-v-head`, `-way`, `-tail`, 13 KB):
  measured on KiCad 10, the slices reassemble the 2-, 4-, 8- and 16-way models to a relative
  surface difference of 1e-15. KiCad has the header and not the plug, so the plug is drawn —
  see "A module is drawn by what it is called" below. Every length, two ways included, is
  drawn from the slices, so there are no whole models to hold them to; `test_module_art.py`
  holds their ends, their size and the length a footprint gives them instead.

**The top view is measured off the same meshes** (`tools/make_topviews.py` →
`ui/models/topviews.json`, read by `ui/topview.py`). The 2D view drew a part from its
archetype, and a DIP came out as a black block as wide as its pin rows; from above, the real
one is a body narrower than its rows with a metal shoulder running out to every hole. Each
model is rasterised straight down at 0.02 mm with a z-buffer, so every cell belongs to the
piece somebody looking down would see, and the height map sorts the case into its flat top,
its sloped sides and what is cut into it (a pin-1 notch); metal lower than the metal round it
is a screw's slot or a can's vent. The regions are traced in the FOOTPRINT's frame and named
by role (`body`, `flank`, `recess`, `plastic`, `metal`, `metal-recess`, `marking`); how a
role is inked is the painter's, not the data's -- except a marking's colour, which is its
piece's own, written beside it (`"color"`) because it is the colour the 3D view draws that
piece in. Three rules hold it:

- **The drawing follows DRC's geometry, never the other way round.**
  `tests/test_topview.py` holds every case inside `body_extent`, to the rasteriser's own
  0.06 mm. The first run found a TO-220 whose case stood 0.8 mm behind the box DRC
  measured: the BODY was wrong, and it was the body that moved (its `offsetY`, once
  breadboard placement could take it), not the picture. A case the body has not caught up
  with yet is a strict xfail by name, `BODY_PENDING`, never a trimmed picture.
- **The 2D view is what the part is soldered by**, so every pin is either visible as metal
  or listed in `hidden_pins` for the painter to mark: a TO-220's legs are under its case.
- **No data is still a board.** A header and a terminal block of any length are drawn from
  their measured pieces, as the 3D view draws them; a package KiCad has no model of, and
  every package when the file is missing, is drawn from parametric shapes inside its body.
  The data names the KiCad package each entry was measured from, so a mesh re-imported from
  another package fails the test until the tool is run again.

**A wire-to-board header is a pin header in a housing that takes its plug one way round**
(`wire-to-board`: JST XH top and side entry, Molex KK 254 and its KF2510 copies). Three
things about it were measured rather than chosen:

- **How many XH pins go in.** An XH is 2.50 mm a pin and the holes are 2.54, so its end posts
  stand `(n - 1) x 0.02` mm off their holes, and a 0.64 mm square post in a 1.0 mm hole can
  stand 0.064 mm off before a corner meets the bore. Four pins go in and five do not
  (`footprints.pins_on_the_grid`, from `STOCK_DRILL_MM`); `tests/test_wire_to_board.py`
  holds that drill to every board family's, so a family drilled otherwise moves the limit
  rather than drawing a part that does not go in. JST PH, ZH and SH (2.0, 1.5, 1.0 mm) and
  VH (3.96, which no row of holes matches) are not offered, and a search for one is
  answered: `catalog.not_offered` gives the Library the reason and the parts to use instead,
  matched on the series with "JST" or its pitch beside it, never on two letters "phone"
  starts with too.
- **The meshes.** An XH is a model per count, moved (n - 1) x 0.02 mm to sit centred on our
  holes. A KK 254 is three slices of the 3-pin one, as a terminal block is: for 2 to 6 pins
  they are KiCad's own models colour by colour, and from 7 KiCad draws less of the housing's
  detail inside the same envelope, so a longer header has the short one's ways.
- **Pin 1.** The housing is keyed (`bodies._ALWAYS_KEYED`), so pin 1's pad is the bright
  one in 2D as a DIP's is, and in 3D a dimple is pressed into the housing's top beside it.
  The meshes mark nothing, and the first dimples, placed by eye, floated over a side entry's
  mouth and a KK's sloping ramp: each family's `pin_one_mark_mm` is now the nearest place to
  pin 1 where the disc lies wholly on the top, and a test reads the mesh under it.

**The 2D view draws a part from its top view wherever one was measured**
(`view2d._paint_top_view`), and by archetype where not (modules, the SRD relay, the pot). Every
role is inked from the part's own `BODY_STYLES` colours and the leads' metal, so no colour is
added, and a marking in its piece's own colour, the one 3D gives it -- one accent for every
marking drew an LCD's black bezel and its glass as one grey slab, and a 12 mm button's dark
collar cream: the flank is the case darkened (`FLANK_SHADE`, chosen from rendered candidates), a
recess contrasts with its case -- lighter on a dark one, darker on a light one, because a red
LED's flange lightened came out pink. On screen the part keeps the board look (the contact
shadow on the silhouette, the material's sheen, the light clipped to the case); on paper it is
flat ink. **Every polarity mark reads at the opening zoom** (`TopView.polarity`): an
electrolytic's ring is inked over the sector towards its negative lead, an LED's flange rim on
its cathode's side, a diode's band as the model has it, a standing diode's cap ringed when its
cathode is up -- because seen from above a can is mostly its aluminium top, and a reversed
electrolytic can burst. `test_every_polarity_mark_reads_at_the_opening_zoom` holds each to
forty pixels at the window's opening scale, 3:1 contrast against its case, inside the case and
on the side it marks.

**The meshes are the only part of this repository that is not Apache-2.0.** They are
CC-BY-SA 4.0 with KiCad's design exception, and their `LICENSE` and `NOTICE.md` live in
`src/perfboard_studio/ui/models/` and travel with them. The exception means a board designed
with this tool is unaffected; redistribution means keeping that directory intact. The wheel
declares `Apache-2.0 AND CC-BY-SA-4.0` and `release.yml` checks the meshes and their licence
are actually in it, and in every installer bundle (`packaging/check-bundle-models.sh`, file
for file against the source), because a wheel or a bundle without them still draws every
board — which is exactly why nothing else would notice them going missing. Nothing did: the
installers from 0.12.0 to 0.21.0 shipped without them, while only the wheel was checked.

## A module is drawn by what it is called, and never past its envelope

What KiCad has no model of is drawn by code, and on the first real board two of those were
the roughest things in the 3D view: an LM2596 buck and an SN65HVD230 breakout were the same
blue slab with a dark brick on it, and a vertical terminal was a green box. A module's id
carries its board, its pins and its tallest part's height and nothing about what the parts
are, so `ui/moduleart.py` (pure, no VTK) draws them for the modules it RECOGNISES — by the
part's VALUE, as `resistor_bands` reads a colour code, so the picture cannot disagree with
the parts list. Those two, and the catalog's eight modules (DevKitC, C3-DevKitM-1, Nano,
Pico, D1 mini, Pololu A4988 and DRV8825, XIAO ESP32C3), whose art keys are their catalog
ids. Five rules hold it, each pinned in
`tests/test_module_art.py` for every turn and flip:

- **Only on the board the layout was drawn for.** Same pin count, the right frame (a
  `"header"` layout is for one row of pins, a `"columns"` one for two columns down the long
  edges) and a board within `SIZE_TOLERANCE` (15 %) of the reference; anything else keeps
  the block. A guessed layout on another board is a picture of a part that is not there,
  which is also why `ModuleArt.excludes` exists: a Nano Every or a Pico W shares the
  footprint and the name fragment, and not the parts.
- **Inside the envelope DRC measures.** `fit_module_art` clamps every part to the id's
  `top`, and every part stays on the module's board — measured on the built actors too, a
  decal's `_DECAL_PROUD_MM` allowed. The STEP export is untouched: it is the envelope.
- **The pin names stop at the first part in their way, and are still left room to read.**
  An 18 mm WROOM between pin rows 25.4 mm apart means no fixed strip beside the pins can be
  kept clear on a real devkit, so `bodies.pin_labels` asks `moduleart.name_room` how far each
  name may run — measured against `outline`, which is the SHAPE a part covers: a Nano's chip
  turned on its corner is an octagon, and its box would cut four names it does not touch.
  `pin_labels` imports `moduleart` inside the function because `moduleart` builds on
  `placement_for`. A layout must leave every name `PIN_NAME_MIN_SQUEEZE` of its width or
  `NAME_ROOM_ENOUGH_MM`; where the real board crowds its pins closer, the part is drawn moved
  in and the layout's comment says by how much. The LM2596 and SN65HVD230 layouts were drawn
  round the old strip and print every name exactly as the block does, which is pinned.
  A HEADER OF TWO ROWS AT ONE END -- an ESP-01's, an nRF24's -- had both rows' names running
  the same way, so the outer row's ran across the inner row's pads and over its names: "TXD"
  printed on "GND". The row nearest the middle keeps its names on the module; every other row
  prints outward, on this board past the module's edge, laid out by `lay_out_pin_names` with
  the rest of the board's names and left on this board when 3D explodes the module up.
  `test_no_pin_name_runs_over_another_name_or_another_pins_pad` holds every catalog part
  with two rows or more to it; on the code before it, it fails on exactly those two.
- **A board that stands on its edge is drawn standing, in the box it fills.** The HC-SR04
  stands up off this board on a right-angle header with its transducers looking out across
  it, so it is not a module on a seat: its footprint stays a `generic-box`, and
  `moduleart.fit_standing_board` draws in that box the board at the back, the header's
  plastic behind it with the pins down through it, and the two cans and the crystal out of
  its front -- from above in 2D, stood up in 3D. Its layout (`StandingBoard`) is in the
  board's own frame: along it, up it, and out of its face. It is refused, and the plain box
  stands, on a box it does not fit (the box has to reach from behind the pins to the front
  of the cans: the old one stopped 3.9 mm short and is `superseded-footprint`) and on one
  facing the other way, which would put pin 1 on the right seen from the front: the board's
  mirror image. `tests/test_standing_board.py` holds it inside the box at every turn and
  flip, measured on the actors.
- **Unless the real board's parts ARE where the names go.** A shield can over most of a
  XIAO, a DRV8825 across both rows of a Pololu carrier: moving those in would draw a board
  nobody makes, and their makers print the names on the back. Such a layout says
  `names_over_parts`, and its names are printed at full length OVER the parts, each on the
  dark tag the names on this board wear (`PinLabel.backed`; in 3D lifted to the module's
  `top`). The tag was chosen against a board-coloured and a translucent one, rendered side
  by side. `test_names_go_over_the_parts_only_where_the_real_board_leaves_them_no_room`
  holds both halves: every name backed on such a layout, none on any other.
- **Oriented by pin NAMES, not by pin numbers.** A `"power"` layout puts the pins called
  IN at `-u` and the `+` ones at `-v`; a `"header"` layout lies on the board's side of its
  row, pin 1 at the end its `pin_one` says; a `"columns"` layout is turned end for end or
  side for side until its `landmark` pin (D13 on a Nano) is where it says. An LM2596
  described from its other end -- IN on the right, + along the bottom -- is drawn with its
  regulator on the right.
- **Turned, never mirrored.** Flipping one axis alone draws the board's mirror image, which
  nobody makes, so `_frame` refuses it (`DRAWN_HANDEDNESS` says how each frame's layouts are
  written down) and the block stands: IN on the right with + still along the top, a header
  numbered the same way with its board on the other side. This is the guard that would have
  caught the GY-521, whose footprint had its board below the header with VCC on the left --
  the real module's mirror image, so a builder laying the module over the outline put VCC in
  INT's hole. `test_every_layout_is_drawn_turned_and_never_mirrored` measures it on what is
  placed; the footprint is corrected and its old id said by DRC (see "Footprints are
  generated, not shipped").
- **A chip's pin-1 dot is in the corner its source shows, or nowhere.** A dot is in a corner:
  at `facing` along the chip and at `ArtPart.across` across it, both read off the source the
  layout was measured on and both turned by `fit_module_art` with the layout, into
  `PlacedArt.across`. The builders used to put every dot on one fixed side of its axis, and
  the 2D view's side was the 3D view's opposite, so each chip was right in one view at most:
  the GY-521's in 3D, the Pololu carriers' in 2D, and the ESP-01's flash in neither, its pin 1
  at the other END as well. Where a layout's source does not show the dot -- the nRF24L01+'s
  photograph too dark on the chip, KiCad's Pico model with plain boxes for chips -- `across`
  is 0 and no dot is drawn, for the reason the block is drawn: a missing mark claims nothing,
  and a wrong one tells a builder the chip is turned. The layout says which chips came out
  dotless and why. `test_every_chip_on_a_layout_says_where_its_pin_1_is` makes every dotted
  chip declare it; `PIN_ONE_CORNERS` in `tests/test_module_art.py` holds each catalog chip to
  its corner in both views; and one test per builder and per view holds the corner through
  every turn and flip.
- **Measured, not eyeballed.** Every layout's `source` names the drawing or model its
  positions come from — Espressif's and Arduino's dimension drawings, KiCad's models of the
  Pico, the D1 mini and the radio modules, Pololu's own top-view photographs of its two
  carriers, Seeed's own KiCad board for the XIAO ESP32C3, and for the GY-521 and the SSD1306
  OLED, which no maker draws, a straight-down photograph of one (Wikimedia Commons) calibrated
  on its header, its scale and its error written in the layout. The ESP-01's and the
  nRF24L01+'s only free photographs are oblique, so each was RECTIFIED: a homography from the
  four corners of its board onto the board its maker or KiCad draws, which puts the header
  where the drawing has it -- to 0.1 mm on the ESP-01 -- and leaves only the parallax of a
  part's own height. The HC-SR501's photograph is rectified the same way onto the board
  TruSens' sheet draws, and a height no sheet gives is read off it too: the same four corners
  solve the camera (focal length and pose, the principal point taken at the image's middle),
  which puts the two mounting holes back where the photograph has them, and the lens's top is
  the height whose image meets the dome's -- 16.3 mm, to about 1 mm. That is the rule, pinned by
  `test_every_layout_says_what_it_was_measured_on`: measured from a drawing, or from a
  calibrated photograph of the board everybody sells, cited with its scale and its error --
  never invented, and a module there is nothing to measure it on stays the block
  (`DRAWN_AS_THE_BLOCK`, empty since these two). A header of two rows, as both have, is a
  `"header"` layout with `rows=2`, never laid over one row nor one over two. The OLED's photograph also
  put its header 1.45 mm in from the board's edge, where the footprint had guessed 2 mm, and
  the measurement won: the module footprint that replaced its box (`superseded-footprint`)
  stands where the photograph has it.
- **A layout is one maker's board, and named so.** The A4988 and DRV8825 layouts answer only
  to "Pololu A4988" and "Pololu DRV8825": the StepStick clones sold under the chip's name
  have the pins and not the parts, and stay the block. The XIAO ESP32C3's answers only to its
  own name; the other XIAO boards share its footprint and not its parts.

A new module is an entry in `MODULE_ARTS` with datasheet sizes, drawn from the kinds
`view3d._ART_BUILDERS` knows (`test_every_kind_of_part_has_a_builder`);
`test_every_layout_is_tested` makes sure it is measured. **The 2D view draws the same
layout from above** (`view2d._paint_module_art`), illustrated -- chosen 2026-11-26 from three
rendered candidates (today's flat shapes, refined, illustrated): a chip is moulded black with
its legs in tin and its number lasered on it, a can is brushed metal with its name etched in,
a crystal and a USB socket are metal, the board's own silkscreen is printed, and each plated
hole has the header pin's square tip up through it in its cone of solder, gold on the boards
whose maker plates them so (`moduleart.module_pad_plating`). What the layout says is printed
on a part is printed, and nothing it does not say: no guessed "103" on a chip resistor, and
no FCC ID on the WROOM's can, which was unreadable at every zoom and is certification data,
not something the builder needs. On screen the parts are lit as the bodies are (`_ArtLook`)
and cast a shadow by their height; on the 1:1 sheet the same shapes are flat ink, gated on
`_on_paper` like every other effect. **A module's drawing stands on its own**: its board, its
pads and its parts are all its own, so a pinout card that draws the part with no perfboard
behind it shows the same module, and its shadows are darkening, not a colour that assumes
green substrate. The pads a module draws are its pin ends, so `ComponentItem` does not paint
its own over them. What a layout prints runs along the part, and where it runs up or down
the screen it reads from the board's right side, as boards print it and as the 3D view lays
it (`_paint_art_print`); the encoder breakout's "RGB" up its edge was the first such print,
and the two views had it turned opposite ways. A silk part's width is the box its letters were
measured in, and the 2D print fills `SILK_TEXT_SHARE` of it as the 3D one fills it all; a 1 mm
cap kept the ESP32-CAM's 1.75 mm name at a pin label's size. No two parts on a layout stand in
one place (`test_no_two_parts_on_a_module_stand_in_one_place`) except where the real board
stacks them, and each such stack is named in that test's `STACKED` with why: the ESP32-CAM's
camera is taped onto its micro SD socket, and its flex lies over the socket's end on its way
to the connector. **A board's own names for its pins are printed only where the window
prints none** (`ArtPart.under_names`, `fit_module_art(names_shown=)`) -- chosen 2026-11-26
from three rendered candidates on the PCF8574 QT (the window's names only; the board's too;
the board's only where the window's are off): beside the window's names they say every pin
twice, and where the window's names are printed is where Adafruit put its title, so
"PCF8574" goes with them. The pinout card names the pins round the part and shows the board
as it is, its silkscreen names and all; the 3D view, which prints the window's names, keeps
the default. The card hands the part its pin names, because a layout is turned by a pin it
names (`landmark`): without them three modules were the block on their cards. Both views paint from ONE table,
`moduleart.ART_COLOURS`, so a trimmer is the same blue in each, and the names beside the pins
stop at parts both views show — the block it replaced said nothing about which way round a
module was, and the names stopped short of nothing visible.

**A module's own board colour is one answer with three askers**: `moduleart.board_colour_for`,
read by the 2D body, the 3D board piece and the STEP export (`Palette.component_body`, asked
per part before the per-footprint `body`). A Pico is green and an Espressif devkit black;
everything else keeps the module style's blue. It answers only where `fit_module_art` does —
a board coloured as a Pico is a board drawn as one, so a part merely NAMED "Pico" on a
footprint the layout does not fit stays blue rather than claiming to be something it is not
drawn as.

**A vertical terminal is KiCad's header with our plug standing in it**: wires in from above,
screws in the plug's SIDE, as on every pluggable block on a vertical header (and as the 2D
view's comment always said). The header is the sliced MSTBVA model above; the plug is drawn
from Phoenix's MSTB 2,5/..-ST-5,08 sizes (`view3d._PLUG_*`) and stood IN it: its foot fills the
header's measured pocket (`_VERTICAL_CAVITY_*`) and its body rests on the rim, so nothing shows
between the two. Two rules hold it, each with a test:

- **The envelope wins over the datasheet.** The plug is 15 mm from screw face to back and the
  footprint's envelope is 12; the envelope is what DRC and the placer measure, so the plug is
  drawn as wide as it allows, and the screw face is set back by as much as the marks on it
  (`_PLUG_FACE_SETBACK_MM`) stand out. `test_a_vertical_terminal_stays_inside_its_envelope`
  measures every actor at every turn and flip, header and fallback both.
- **One family with the side-entry block**: the same green from `BODY_STYLES`, the clamp and
  screw metal in the grey KiCad's MKDS is drawn in (`_TERMINAL_METAL_RGB`), and each wire
  entry a real hole (`_framed_cap`, a bored block built ring by ring) with a funnelled mouth
  and the clamp's cage down in it — a dark square printed on a face was what it replaced.

Which side the screws are on is `view3d.VERTICAL_TERMINAL_SCREW_FACE`, the face a side-entry
terminal's mouth is on — a convention, since the document does not record which way round the
plug went in, and nothing checks it. Without the meshes the header is drawn from the same
measured sizes and the plug is unchanged.

## The board leaves as STEP solids, and they are the bodies DRC measured

`step_export.py` writes ISO 10303-21 (AP214) itself, from three shapes -- a box, a cylinder
and a plate drilled through -- and `ui/export_step.py` adds the views' colours, the clock
and the file. VTK can write meshes and not STEP, and a mesh in a mechanical CAD program is
triangles nobody can measure or cut a box round; OpenCASCADE would be a hundred megabytes
of dependency for a few kinds of text entity. It is an ENGINE module -- pure, strings out,
the header's time stamp passed in -- so it needs no GL and runs wherever the sheet export
does: the window, `--headless` and a project save (`-board.step`) all go through
`export_step`.

Three choices carry it, each with a test in `tests/test_step_export.py`:

- **A part is its ENVELOPE, and the envelope is DRC's**: `drc.placed_body_box` and
  `Footprint.body_height`, a cylinder where the courtyard is round (`ROUND_ARCHETYPES`, held
  to the 24-gon outlines), a barrel along its leads for an axial part, a box otherwise. Not
  the borrowed meshes: an enclosure needs the room a part takes, and a STEP that disagreed
  with `component-overhangs-edge` or `component-too-tall` would let a lid be drawn round a
  board the checker had just called too tall for it. Every lead goes down its hole to
  `footprints.LEAD_TRIM_MM` past the solder side -- moved out of `view3d` with
  `LEAD_RADIUS_MM` so the view and the file draw one lead. Copper and solder traces are
  left out, as KiCad's STEP leaves copper out by default.
- **A wire is as thick as the gauge it is cut in** -- `wiregauge.cut_gauge_awg`, the answer
  DRC and the cut list already share, plus `INSULATION_WALL_MM` for a sleeve -- and lifted by
  `occupancy.stacking_layers` in steps of the thickest wire on the board, so the 53 crossings
  across the fixtures pass over one another (`test_wires_that_cross_pass_over_one_another`).
  Its colour is `view3d.wire_rgb`, the one the 3D view paints it with. Each run is
  lengthened by its radius at an elbow so a bend is solid; the crossing test trims that
  back, or two runs of one wire read as a crossing.
- **Holes are cut only where they leave a wall** (`MIN_WEB_MM`). Bores first, so a grid hole
  under an M3 bore is the one that gives way; a sliver between two circles is a degenerate
  face a CAD kernel rejects, not a detail.
- **Orientation is the whole difficulty of a hand-written B-rep, so it is tested twice.**
  The text test reads every closed shell back and requires each edge used exactly twice,
  once each way, and every loop to join up; the OpenCASCADE test (skipped unless
  `cadquery-ocp` is installed -- not a dependency) checks every solid valid with positive
  volume and the board to the volume its holes predict, which is the one thing the shell
  test cannot tell from its inside-out twin. Run it after any change to the B-rep.

The file is ASCII (`step_string` escapes everything else as `\X2\`, so "Röle" survives),
millimetres, z up, the solder side on z = 0 and the board's corner at the origin. Every
part is its own product under one root, named by reference, placed by the identity.

## The guide's order is physical, and its checks are derived

`guide.py` has nine phases (`PHASE_TITLES`, 0–8) and the order is not editorial: parts go
in **shortest first**, because a tall part fitted early stops the board lying flat on the
bench while the short ones are soldered. `PHASE_BY_ARCHETYPE` is that height ordering
written down; `PHASE_BY_CONDUCTOR` puts the solder side in phase 6 and long insulated
wire in 7. ICs go last (phase 8) — heat and ESD.

Two derivations must not be replaced with conventions:

- **Polarity comes from the registry's pin NAMES** (`'+'`, `'K'`, `'A'`), never from a
  convention about pin 1 — an electrolytic's pin 1 is its positive lead, an LED's is its
  anode, a diode's is its cathode. A rule keyed on pin 1 produces a dead board.
- **Checkpoints come from the same lists that predicted the risk.** Continuity is read
  off the schematic's nets; isolation probes are generated from DRC's `R5'`
  (`solder-trace-proximity`) hits. The risk the tool predicted and the measurement the
  user performs are one list, which is the whole point.

The first and the last phase have things to do that are neither a part nor a connection,
and they are data too, not prose. Phase 0's `tasks` (`PhaseTask`: cut the board to its
hole count, drill the mounting holes while it still fits in a vice, mark A1 — or, on a
board that prints its own legend, find where its numbering starts — and solder the
surface-mount chips onto their adapters) each carry the holes they are about; the summary
still says every word, so a reader of the summary alone loses nothing, and a breadboard
gets none of the cutting and marking. Phase 8's checks end with one fitting per DIP IC
(`_ic_fittings`), its pin 1 named as a hole, after every measurement made with no power
and before the power-up: an IC goes into its socket last, and "socket" is not a fact the
document records, so the sentence works for a board with none.

The window's Build Guide (`ui/benchguide.py`) walks the guide as one list of items in that
order — tasks, track cuts, steps, then the last phase's measurements as ONE item with a
row each to tick, each look before power (the IC fittings among them) an item of its own,
and the power-up last — and puts the editing panels aside while it is in front
(`AssemblyMode`). The layout a session or Home keeps is the photograph taken before they
went, never the one-panel window, so the next start does not open on a window of one
panel. Only the builder ticks a check; Done on a step never does.

## The circuit is checked before the board

`erc.py` answers the one question DRC and LVS cannot: whether the CIRCUIT can work. LVS takes
the netlist as the truth, so a 555 drawn with its VCC on nothing passes it cleanly and the
guide writes the build of a dead board. One function, seven consumers: the sheet (each
finding ringed on the pin it names, `viewsch.finding_marks`; a warning's ring is dashed
because the warning amber is the power-net colour, chosen from rendered candidates), the
findings panel
(ERC's group first, open while it has an error), the status bar, the step bar (an ERC error
keeps Circuit from done and makes it the problem, so Next opens `show_circuit_findings`
instead of choosing a board), the guide (`erc-error`, first of the netlist warnings), MCP
(`run_erc` and `get_status["erc"]`) and `--headless`. It never reads the board, the copper
or the sheet's geometry, so a design with nothing placed is checked exactly as a finished one.

Six things are load-bearing, each with a test in `tests/test_erc.py`:

- **It reads pin NAMES and nothing else** (`model.pin_name_of`). A DIP whose pins nobody
  named is not checked, and that is deliberately not filled in from the catalog by the
  part's value: nothing in a document refers back to `catalog.py`, and a check that did
  would answer differently about one file on two releases. It is also why every example is
  clean (`test_no_shipped_example_has_a_finding`) -- their chips came from a KiCad netlist
  unnamed -- and why placing from the catalog is what makes this worth having.
- **An error is something nobody does on purpose**, because an error holds the step bar
  back. Every exemption came from a real circuit: NC on `nano-relay`'s relay terminal is
  normally-closed, so NC is never checked on a connector, a relay or a part with NO or COM
  pins; a DS18B20 in parasite mode has VDD on ground, so a part whose supply pins share a net
  is exempt from `supply-on-wrong-net`; a clamp diode runs from ground to a rail, so only
  electrolytics and LEDs are polarity-checked; and `parsers.kicad.infer_net_class` classes
  `-12V` and `VEE` as POWER, so `is_negative_rail` decides whether a + on ground is right.
- **`KIND_BY_ARCHETYPE` says what every archetype is** -- a chip needs every supply it
  names, a module only its ground (its 3V3 or 5V may be an output, and pins of one name are
  joined on its own board), a connector may have spares, a passive has no supply -- and a
  test holds it to `BodyArchetype`, the archetype-table rule. IN is a supply only on a part
  whose pins are exactly a regulator's (`{IN, OUT, GND}` or `{IN, OUT, ADJ}`); anywhere else
  it is as often a signal.
- **Connected means on a net with ANOTHER pin that exists.** A VCC alone on a net called
  VCC is both a single-pin net and an unpowered chip, which is the label-typo case the sheet
  makes easy.
- **It is quiet until something is joined.** No `part-unconnected` until some net joins two
  pins, and no supply finding on a part with nothing wired, so a circuit half drawn is one
  warning per unwired part rather than a wall of errors about chips nobody has reached yet.
- **`no-power-entry` asks whether a way in EXISTS, not where it goes**
  (`_check_power_entry`). A circuit needs a supply when a chip or a module has a supply pin
  wired -- a regulator's IN included -- or a net is of the power or ground class, and power
  enters when any connector or module has a pin on one of those nets: a header, a screw
  terminal, the pads a battery clip or a jack is wired to, a devkit on its own USB, because
  that is how power reaches a perfboard. Whether the entry reaches both rails, or comes in
  through a regulator (a terminal on a 7805's IN counts), is the circuit's function, and is
  deliberately not judged: a wrong error there would hold the step bar back on a circuit
  that works. So it is a warning and never an error. No shipped example fires it and none
  is exempted by name; it fires on `dense`, `sparse` and nine `random-*` fixtures, which are
  random parts with no connector, and nothing reads ERC on them. A part that only takes its
  supply, a sensor's or a driver's module, is no way in; and a supply net that takes power and is
  fed by nothing is reported even when another is fed, with a barrel jack as the one-click fix.

**While the circuit is still being drawn, what is left to draw is not a fault.** Nobody has
gone on from its step and no part is on a board: then a pin connected to nothing and a value
not yet typed (`part-unconnected`, `supply-unconnected`, `supply-pin-open` and
`value-missing`, `main.STILL_TO_DO_RULES`) are the work left. The findings list them as
"still to do" in the plain colour, the bar does not count them, the sheet does not ring them,
and the Circuit step stays current, its Next on "Connect the Pins" or "Set the Values" and
its hint naming the parts. Going on from the step anyway makes them the problems they are:
red, named in the status bar, and Next opens them (`MainWindow._leave_the_circuit`). Nothing
is refused. A short, a reversed part or two supplies on one net is wrong however much is left
to draw, so it stays red at once; and a board with parts on it is past drawing, so a file
opened with an open pin shows it as before. The first attempt was the plain rule above: from
the first wire of a half-drawn blinker the step was red with a ring on every part, and once
the chip had ground Next went on to choosing a board with three parts on no net (the newcomer
walk). Pinned by `test_a_circuit_error_comes_first_in_the_findings_and_is_where_next_goes`.

`led-no-resistor` is a warning on an LED whose two legs are each on something that gives all
the current asked of it: a supply, ground, or a controller's pin with nothing but LEDs beside
it. An LED straight on pin 13 passed every circuit and board check; only the simulation caught
it. It is silent about an LED whose value names volts (its resistor is inside) and one on a
coin cell, and it does not add up the volts of LEDs in a row.

`no-pull-up` is a warning on the data wire of a bare one-wire sensor (a DS18B20) that reaches a
chip or a module with no resistor up to a supply: the part only ever pulls that wire down, so
without one it is never heard. It is reported once per wire and *Add a Pull-up Resistor* puts a
4.7k there as one undo step. A module on a cable has its own, and what is past a connector is
not known, so neither is reported.

`i2c-pins` is a warning on a part whose SDA or SCL is on a pin of an AVR that is not its own:
the chip's I2C is on two fixed pins, so `Wire` finds nothing elsewhere. A controller whose program
chooses the pins (ESP32, Pico) is not reported. `i2c-same-address` is a warning for two parts on
one pair of I2C wires that answer at one address (`i2caddress.py`); one whose address pin a
program drives is not judged. `i2c-address-impossible` is a display whose value gives it an address its
chip has not got: it is taken to be at the one it is sold with, and that is said. Each offers the fix where there is one.

`signal-too-high` is a warning on a 5 V output wired straight to a pin of a 3.3 V controller
(`siglevel.py`, which sits on `leadwiring` and under `erc`, `quickfix` and `signalpin`). Only what
drives its wire up is told; a line pulled up to 5 V through a few kilohms lets through less than
half a milliamp and is left alone. The fix is 3.3 V power where the part runs on it, else a
1k / 2k divider, and `signalpin` asks `fits` before it offers a pin.

`part-not-joined` is a warning on a part a controller reads or drives that has its supply and no
other wire (`signalpin.unjoined`): the board is right, and shows nothing.

`signal-too-high-for-part` is the other direction: a 5 V controller wired straight to an input
that takes 3.3 V (an HC or GPS module's RX, an RC522, an ST7735, a Nokia 5110, an ESP-01). One
wire is offered its two resistors; several get advice only.

**A leg on nothing is told only once a supply or a ground joins something** (`leg-open`,
`openlegs`), because before that a circuit is being drawn and what comes next is no news. It is
also in the window's `JOIN_RULES`, so it counts as work still to do and not as a mistake.
A fix that joins a wire is offered only where one place is likely: ground for an LED's cathode, but
never for a motor's diode or for a buzzer, which would then run for ever.

**What a pin cannot do, and what a supply cannot give, are findings too:** loads and bare bases on
pins and pins that only read, float or belong to the flash (`pinload`); a supply too high or too
low (`supplyrange`); reversed parts, swapped data wires and shorted supplies; joined outputs and
levels too high for a pin; an ESP pin held wrong at start and grounds left apart. The docstring at
the top of `erc.py` says each rule.

`no-pin-left` says once which parts a controller has no free pin left for, and names chips that add
pins.

`coil-no-diode` is a warning on a motor or solenoid that a transistor switches with nothing to take
its current when it lets go; *Add a Diode* puts one across it. A relay module and a driver chip
have theirs inside and are not asked.

`pin-holds-it-off` is a warning on a part with its supply that does nothing while a pin of it is
open (`siglevel.held_off`), a DRV8825's RST and SLP for one; *Switch It On* wires the pin, and
so does powering the part from the menu.

`value-missing` is a warning on a resistor, a capacitor, an inductor, a diode, a crystal or a
pot with no value (`erc.VALUE_ARCHETYPES`), because for those the value is what the builder
fits, and a guide step reading "R1 -- I6 -> L6" says nothing. A chip, a module, a connector,
a switch or an LED is named by its package or its pins, so it is never asked. No example and
no golden fixture gains it.

Engine messages are English like DRC's; the panel's titles are `ui/main._erc_title`, held to
`erc.RULES` by `test_every_rule_and_every_lvs_finding_has_a_title_in_words`. No golden moved:
the NE555 fixture has no ERC error, so its guide carries no `erc-error`.

**A supply is offered, never guessed** (`powerup.py`, *Connect Its Power*). Most of what is
joined on a board with a module on it is the same two wires, and they are the two a beginner
gets wrong. What gives a supply is listed with its voltage and a person chooses; the choice is
one `part.power` command, one undo step. `SUPPLY_V` holds what each part runs on by catalog id,
from its maker's data, and anything else is taken as `USUAL_V`; a part is offered nothing
outside these, because wrong on the high side is a dead module. `tests/test_powerup.py` holds
the simulator's over-voltage limits against the table. A driver with two supplies is offered its
logic supply first and the motor's second, and the motor's never comes from a controller's output.

**A plain part is wired the way every tutorial shows** (`leadwiring.py`). A module says what each
of its pins wants; an LED says nothing. So the LED goes through a resistor to a pin, the button
between a pin and ground on the chip's own pull-up, a light sensor over a resistor of its own.
`signalpin` offers it beside a module's signal pins and `part.power` carries it out, adding the
parts as one step. A relay's coil and a passive buzzer take more than a pin gives, so each goes
through a BC547 with a 1N4148 over the coil, and only on a controller whose own 5 V can feed it.
Only a part with no wire at all is offered it: one that has some is a circuit
somebody is making.

**SPI parts share the clock and data pins** (`spiwiring.py`). Those go where the board's Arduino
core puts `SPI`; a select, a D/C and a reset go to any free pin, the board's own SS first, since
an AVR needs it an output for SPI to work. On a 5 V board an RC522, a Nokia 5110 or the common
ST7735, whose pins take 3.3 V, gets a 1k and a 2k resistor on each input.

**A ready circuit is planned alone and then put on what is there** (`powerup.fed`): its +5V
goes on the controller's 5 V, or the net that has it under another name, and its ground with
theirs. A supply it makes itself is left alone, and beside a 3.3 V controller what only gives it a
signal runs on 3.3 V.

**A ready circuit beside a controller is wired in the same step** (`readycircuit.py`, on
`powerup` and `signalpin`). `joined` asks what goes where of the same functions that offer it for
a part put in by hand, on a copy of the design, so nothing there knows a pin; with two
controllers nobody has said which one it is for, and the wires are left to the builder. `with_controller` adds a
controller to a circuit that has none, wired as it comes; the window does not use it.

## The design comes before the board, and the sheet is drawn from it

Two halves that must not be confused.

**`doc.parts` is the design.** A `SchematicPart` is a part the document has and the board
does not: ref, value, footprint, and no anchor. It is a SEPARATE list from
`doc.components` rather than a `ComponentInstance` with an optional anchor, and that is
the whole safety of the feature — DRC, occupancy, connectivity, the router, the placer,
the guide, the PDF and both renderers all iterate `doc.components` and are right to assume
every entry has a position. An optional anchor would make sixty-odd sites responsible for
remembering that a part might be nowhere. The cost is one rule instead: **a reference is
unique across BOTH lists** (`commands.assert_ref_free`), because every net node is a
`(ref, pin)` pair.

Placing is a MOVE between the lists (`part.place`), keeping the same id so a replayed
journal still describes one thing; `component.unplace` is the inverse and keeps the
wiring. `part.delete` takes the net nodes with it and `component.delete` does not — off
the board is an LVS open the schematic still asks about, out of the design is not.
`net.connect` never required a part to be on the board (`assert_pins_free` says so in its
docstring), which is what made the whole order of work possible without touching it.

**Renaming carries the wiring**, for a part and a component alike (`rename_in_nets`). It
did not always: R1 wired into six nets and relabelled R7 came out connected to nothing,
and the properties dialog carried a tooltip apologising for it. Refused rather than merged
when the new reference already has those pins wired.

**`schematic.py` derives the sheet and stores nothing.** Symbols, orthogonal wires,
junction dots, rail glyphs, labels — from `doc.parts`, `doc.components` and `doc.nets`,
every time. It is an engine module and obeys the engine's rule, so the layout is reachable
from a test that hands it a document; two sheets are frozen whole in
`tests/schematic_golden/` (`PERFBOARD_STUDIO_BLESS_SCHEMATIC=1`), for the reason
`test_guide_golden` exists.

**What a symbol looks like is `schsymbols.py`, and only `schematic.py` imports it.** A body
is a builder `(pins, footprint) -> SymbolBody` in `schsymbols.BUILDERS`, drawn unturned:
its origin is the top-left, everything lies inside its width and height in whole grid
steps, every pin's free end is on the 2.54 mm grid (the first edit freezes a sheet by
snapping every symbol to the grid, so a pin off it would move), and it holds no text but
pin names. Turning, mirroring, placing, wiring and naming stay in `schematic.py`, which
re-exports what the window, the exporter and the tests have always read from it. The
split is a seam, so the bodies can be redrawn without touching the layout, and it moved
nothing: both schematic goldens kept every byte.

**What is in the drawer is the builder's and not a board's** (`stock.py`, on `catalog`,
`simparts` and `system`, no Qt), so nothing of it goes into a document: the caller keeps the list
and its file, and `read_stock` and `write_stock` turn text into rows and back. `compare_stock`
counts every board's parts and those not placed yet against one drawer, says which rows each part
comes from and never counts one twice: the parts themselves are given out first, and what does in
place of another after them, the closest first. What makes two parts one is the part and not its
drawing: a resistor on a three hole span is the one on a four hole span, and "LOAD" on a terminal
is no part number. What the list does not say (a case, a voltage, an LED's colour) is counted and
said; another transistor or chip is never offered, because its pins may come in another order.
Two parts the library gives one value and one package cannot be told apart: an RGB LED with a
common anode and one with a common cathode, or two OLED modules whose pins come in another order.
`tests/test_stock.py` covers every board in the repository with its own parts.

**A value is rewritten only where it is shown** (`valueform.py`). "4.7k", "4k7" and "4700" are
one resistor, and `shown(value, kind, "letter")` says all three as 4K7; the document, the netlists
and the MCP server keep what was typed. `value_kind` reads off the part what its value is of, so
330 on a terminal stays 330. Whatever does not read back as the same number, or has a word on it
nobody expects there, is left as it is. The guide takes it as `GuideOptions.value_style` and does
the rewriting once, on its own copy of the document, so a step, the parts list and a check agree;
its JSON says so only when it is not "as-written", as with the language.

The window's side of it is `ui/valuestyle.py`: one choice, kept in the settings
(`session/valueStyle`) and never in the file, `said` for a place that prints one value and
`as_shown` for one that hands a whole document to the sheet's drawing. Everything that shows a
value goes through one of the two -- the board's labels, a potentiometer's cover in 2D and 3D,
the lists, the simulation, the exports. Three things do not: a field the value is edited in
(what it shows is what would be stored), the finding or undo entry that quotes a command, and
whatever another program reads (KiCad, SPICE, the clipboard). `tests/test_valuestyle.py` turns
it on and off on a real board and checks each.

In the window the drawer is a tab of BOM and Wires (`ui/stockpanel.py`), because its answer is
one word beside each part there: yes, another value instead, or how many are missing. The column
stands only once the list holds something. The list is kept in the settings (`stock/items`), as
saved circuit blocks are; every edit is stored at once and Ctrl+Z takes it back, so neither
Remove nor Take Out This Design's Parts asks. A bill of materials has a row for each span a
resistor is drawn on where the report counts every 10k together, so `by_reference` hands the
drawer's parts out reference by reference, and one 10k is never said to be there twice.

## Two kinds of sheet, and the document decides which

**The sheet used to be a picture you could look at and not draw**, and the reason given for
that was a line in PLAN.md declining the cost of a schematic editor. The line is gone (see
"Devre girişi" there): what a netlist import brings is a list of CONNECTIONS with no geometry
in it at all, which is why `schematic.py` had to derive a sheet from nothing in the first
place — no drawing was ever arriving from anywhere. And the cost it was guarding against is
bounded by keeping the drawing's geometry OUT of the netlist, which is the whole design
below: nothing downstream of `doc.nets` changed by a line.

So `build_schematic` has two paths, chosen by whether `doc.sheet` is empty:

- **Derived** (`schlayout.arrange_sheet`): the chips as hubs, the parts their pins reach
  beside those pins, connectors at the edges, short wires laid round every symbol and the
  rest said by name -- written as placements and wires and then drawn by `_hand_drawn_sheet`
  with `derived=True` exactly as a hand-drawn sheet is ("The sheet is arranged by blocks",
  below), which is why freezing it moves nothing. This is what every imported netlist, every
  fresh document and every press of `Arrange` produces, and it is what keeps "open it and
  look at it" free. (It replaced `_derived_sheet`, which put symbols in the cells of a grid
  and wires in the channels between them, and is gone.)
- **Hand-drawn** (`_hand_drawn_sheet`): every symbol where it was put, turned how it was
  turned, joined by the wires somebody drew. Nothing is arranged.

**There is no half-arranged sheet, and there must not be.** A layout that arranged twenty
symbols around the one somebody had placed would move the twenty every time the one moved.
So the first edit FREEZES the sheet: the window sends a `SymbolPlacement` for every symbol,
read off the drawing already on screen, in one `symbol.move` — one command, one undo step,
and nothing jumps (`MainWindow._sheet_placements`). The drag before that drop is drawn
with only the symbols being dragged (`drawing_after_move`), so on a sheet not frozen yet the
engine starts from the same positions read off the same drawing (`schematic._as_drawn`);
without it those few placements were the whole sheet, and every other symbol was parked
past the right-hand edge until the drop -- `test_dragging_the_first_symbol_moves_no_other`. A part added afterwards is PARKED in a
column past the right-hand edge rather than dropped at the origin on top of something.

**What is not joined by a wire is joined by NAME**, with a label at the pin. That is not a
fallback for wires nobody got round to: a reset line reaching six parts drawn as six wires
crosses the whole page, and every schematic ever drawn writes the name at the pin instead.
Here it is not even a convention — the net IS `doc.nets` and the label is printed FROM it,
so two pins carrying one name are the same net because they are. Ground and power keep their
rail glyphs either way, for the reason they always had them.

**A rail is drawn at its pin, on both kinds of sheet, and stands upright**
(`schematic._rail_at_pin`): out of a pin at a symbol's side along the pin's row,
`RAIL_STUB_MM` and then a turn of `RAIL_TURN_MM`, down for a ground and up for a supply, with
the glyph on the end -- a ground always points down and a supply always up, which is the
schematic convention and what a beginner reads as ground. A pin on a symbol's top or
bottom pointing the glyph's way gets a straight stub; one pointing against it (a turned
symbol) goes out, a step across and back, so the glyph hangs beside its own stub. The
derived sheet used to run each rail to a lane of its own in the channel between two rows,
while the hand-drawn sheet drew a short vertical stub at the pin; the first edit froze one
into the other, and every +5V and GND on the page changed shape under the user's first
click. A vertical stub on a pin at a chip's side also stood on the next pin's lead. A
straight stub with the glyph turned the pin's way, as KiCad draws a turned ground, was
built first and rejected on the rendered sheet: a ground bar pointing left at a chip's
side does not read as ground. Where the pin below has a name said at it, a ground runs out
past that name before it turns, and a supply over a ground runs out a pin further than the
ground (`_rail_outs`), so a glyph lands on neither; both kinds of sheet work it out from
the same pins, so a freeze moves no rail. The price is room: a rail takes no track, but it
needs space beside its pin for the stub, the glyph and a supply's name, so the examples'
derived sheets came out a fifth to a third wider and 5 mm shorter. The router keeps wires off
a supply's name (`_text_cells`), and the layout asks `rails_at` (`schlayout.py`) where each
glyph is really drawn: it used to assume the usual distance, and laid a wire through the name
of a supply that had gone out past a ground. A pin on two nets
(only the old fixtures have one; the commands refuse it, `duplicate-pin`) gets one rail at most --
a wire or a name wins, else the first rail -- and a note says what was left out, because
two glyphs on one point read as one. `test_a_rail_stands_at_its_pin_upright` holds the
shape on both sheets of every example, `test_a_rail_on_any_pin_points_the_conventional_way`
on every side of a symbol, and `test_a_freeze_moves_no_rail` holds every rail, its name
and every symbol through a freeze. A turned symbol's rails start at its pins as turned: the
netlist is resolved against the bodies before the hand-drawn sheet turns them, so
`_hand_drawn_sheet` reads each pin again by number off the turned body;
`test_a_turned_symbol_has_its_rails_and_names_at_its_turned_pins` holds it at every turn.

**A net is named by one rule on both kinds of sheet** (`schematic._name_nets`): over its
longest level run, every level piece of its wires at one height that touch merged into one
run, the highest and then the left-most among equals, slid along it by `_net_label_at`,
clear of every wire, rail, glyph and label already placed (`_names_in_the_way`), in the
netlist's order. The derived sheet used to name a net over its trunk with part labels in
the way, and the hand-drawn one over the longest single wire somebody drew with neither
part labels nor the other names in the way, so the first click on a sheet moved 13 names
nobody had touched on four of the examples. The merge is what makes it one answer: the
hand-drawn sheet holds a trunk as the pieces of the pin-to-pin wires laid along it, the
derived one as one segment. On the NE555 two names moved for it, CTRL and LED_A, each from
a trunk one pin wide to the longer lead of the part it comes from.
`test_a_freeze_moves_no_name` holds every name through a freeze.

**A wire's name is printed only where the board ends** (`schematic._worth_naming`). Every
wired net used to be named over its longest run, so atmega328-relay printed 39 names and
most said nothing the wire did not: a wire already says which pins are joined. In KiCad a
net carries a label only where somebody put one. Now a net
drawn as a wire has its name printed where it reaches a connector, a jack, a cell or a part
off the board -- there the name is what the cable and the other end go by -- and every
other wired net's name is placed by the same rule, after the printed ones and in nobody's
way, and handed back apart (`SchematicDrawing.quiet_names`). The panel draws it while its
net is lit, so a click on a wire or a part still says what the wire is called; the exports
never print it. A net said by name at its pins (a big chip's, or one nobody drew a wire
for) is untouched, because there the name IS the connection. On the examples: atmega328-relay
39 → 35, nano-relay 12 → 9, relay-and-supply 15 → 10, ne555-astable 5 → 0, lm317-supply
4 → 2. The ATmega board moves least because 30 of its names are said at U1's pins. Wiring
the nets that join U1 only to its support parts (crystal, reset, a base resistor) was tried
and dropped: on today's grid layout those parts sit cells away, and XTAL1 ran round half the
sheet. That waits for the layout to put a support part beside its pin.
`test_a_wire_is_named_only_where_the_board_ends` holds the rule on both kinds of sheet, and
`test_a_lit_net_says_its_name_where_the_sheet_does_not` the panel's half.

**The panel draws the sheet for a screen; the export draws it for paper.** `viewsch`
puts a net's name on a flag, outlines text in the paper's colour, fills a symbol's body
with a tint (`BODY_FILL`) and leaves out a pin's name and number while the pins are
closer together on screen than a line of text is tall (`pin_text_fits`) -- all of it
about a zoom, which paper does not have. The SVG and PDF come from `schematic_export`,
drawn from the same `SchematicDrawing`, and the schematic goldens hold them; nothing the
panel does moves them. Where a label IS -- and so whether two collide -- is the layout's,
and is fixed there, never by drawing round it.

What the panel may do is leave a label OUT at a zoom (`visible_labels`): text held at a
readable size takes two or three times the room the layout gave it, so a label that would
print on one already drawn waits until the view closes in.

A supply's name is the one label the panel may also MOVE (`label_places`). The layout
keeps it in the band over its bar, short of the next lane, but at the panel's smallest
size it reached that lane, and the NE555 arranged printed VCC across the wire there. Left
out wherever it met a wire, the NE555 showed none of its supply names at the zoom it opens
at, and on a board with two rails the name is the only thing that tells them apart --
orange says power, not which one. So where over its bar would meet a wire, a rail's stub
or another label, it tries beside the bar to the right and the left, then the stub's side
of the bar, and takes the first that is clear; only where none is does it wait. A bar at a
pin's side is tried beside it on the pin's row, then over and under it, centred and then
reaching outward away from the pin; with rails upright that is the name beside the bar
on the side the rail turned, and the pin's row is no longer tried. Every pin's lead counts
as a wire there
(`label_lines`), so a name moved off its row does not land on the next pin's and say that
pin is on the supply. Measured, while rails still stood in lanes, on every example's
arranged sheet at the zoom it opens at in a 1280 x 720 window, it shows
as many names as before or more, none of them on a wire, and every supply is named:
atmega328-relay 12 of 13 (8 before, some of them on wires), nano-relay 7 of 9 with both
+12V and +5V, the walkthrough NE555 4 of 4 (2). Drawing the name on a plate over the wire
instead was rejected: a wire that vanishes under "VCC" reads as ending on it.

A net's own name is never moved off a wire for a wire's sake -- it sits on its own -- but
it is kept off a RAIL's stub and bars, and off the sheet's edge. With rails at the pin, a
supply stands one pin from the next pin's name, and that name held at a readable size grew
up over the glyph: U1's GND under XTAL1's flag on the ATmega board at the zoom an 820 x 710
panel opens it at. And a name by a pin at the left edge ran off the sheet and printed as
"ELAY_DRIVE". So such a name tries ON its run, the flag centred on the wire as a label at a
wire's end is on most schematics, then under it, and otherwise waits for a closer zoom like
any label that would land on another. Every label is held inside the sheet the same way
(`label_places`' `bounds`). The cost is names: on the ATmega board at that zoom 17 of 39 net
names waited for a closer look, where 11 did with rails in lanes, because the sheet is wider
and so fitted smaller; nano-relay 1 of 12 (1), relay-and-supply 6 of 15 (1). With a wire's
name printed only where the board ends, 16 of 35, 1 of 9 and 3 of 10.
`test_zoomed_out_no_name_covers_a_rail_or_leaves_the_sheet` holds both on both kinds of sheet.

**Past a fan-out, a net is said by name at its pins on the derived sheet too.** A net
touching a symbol with `SchematicOptions.name_nets_at` pins or more (12: a
microcontroller, a module) gets no trunk and no tracks: each pin it reaches gets a stub
as long as its name with the name on it (`_said_at_pin`), and the channel beside the
pin grows to hold the longest name, its tracks running beside the names rather than
under them. `_said_at_pin` is also how the hand-drawn sheet says a connection nobody
drew, because freezing turns one into the other and a name that sat differently on
each would move on the first nudge -- `test_freezing_a_sheet_keeps_every_wire_and_every_name`
holds both. Chosen on 2026-10-28 from atmega328-relay and nano-relay rendered both ways.

**Two pins facing across a channel are kept off one line** (`_facing_apart`). The derived
sheet gives each pin's vertical run a lane by the left-edge sweep over the vertical
intervals alone, and the stub from the pin out to its lane was never in that question: two
pins at one height on either side of a channel, of two nets, each ran out to its own lane,
and where the left pin's lane was right of the right pin's the stubs lay along each other.
That is the one thing a sheet must not draw, two nets as one wire, and the NE555 drew R1's
DISCH and R3's OUT so, five of the seven examples with a pair like it. A run from the right
that lies left of one facing it now takes a lane past every lane the channel has; three
example sheets came out one grid step wider.
`test_no_two_nets_are_drawn_along_one_line` holds every fixture and example.

**A drawn wire carries no net id** (`model.SheetWire`). Which net it belongs to is whichever
net holds both of its ends, looked up every time (`_wire_net_of`). Three things follow, and
all three are the point:

- LVS, the router, the placer, the guide and the board read `doc.nets` and none of them has
  to learn anything about geometry.
- A wire left over from a connection somebody has since removed stops being drawn, instead
  of quietly asserting a join that no longer exists.
- Renaming a net costs nothing here.

Two pins and no more per wire. A net drawn as three wires between four pins reads exactly
like one branching run, and a branch point would need a fourth kind of endpoint — a point on
another wire — that moves whenever either end does.

**Renaming a part carries its wires and its port links** (`commands.renamed_on_sheet`). A
wire names its pins by reference, as a net does, and the rename carried only the nets
(`rename_in_nets`): R1 renamed R7 left every wire drawn to it naming R1, no net held both
ends, and by the rule above the sheet stopped drawing them, each pin said by name instead;
every link to a ground or a supply was taken off as naming a pin off its net. The wires, T's
and links are renamed in the same command as the nets, so it is one undo step.
`tests/test_sheet_rename.py` holds it.

**A symbol that moves takes its wires with it** (`_reanchored`). Only the two END segments
give: the first point becomes the pin and the point after it slides along whichever axis that
segment ran on, so the chain stays orthogonal and the middle is left exactly as drawn. A
two-point path is the case that bites — `points[0]` and `points[-2]` are the same element, so
the second fixup undoes the first — and it is handled before the loop, as an elbow.

**And where sliding would spoil it, the wire is laid again** (`wires_after_move`). Sliding
alone left a long drag's wire doubling back over itself, through a symbol or along another
net's line. So a re-anchored path that backtracks (`_backtracks`), overlaps itself
(`_overlaps_itself`), crosses a body (`_through_a_body`) or lies on another net's wire
(`_on_another_nets_wire`) is routed again round the symbols, pin to pin or for a T onto the
wire it lands on; a wire the move leaves clean keeps the middle somebody drew. The drag
shows `drawing_after_move` and the drop stores `wires_after_move` in `symbol.move`'s
`wires`, one function behind both, so the file is what the screen showed when the button
came up.

**A wire is drawn corner by corner** (`viewsch.cornered_path`). The tool's first click
takes a pin or a wire; every click on bare sheet after it is a corner, snapped to the grid
(a click inside a symbol's box is none, since a wire through a body reads as a short); a
pin or a wire finishes it. Each leg is straight where its two points line up and an elbow
where they do not, the elbow's first run square off the run before it, because a click
somebody made is a corner and an elbow continuing the line would make it none. Out of a
pin the wire follows the lead, into a pin it comes along the lead unless that would run
back down the line just drawn, and onto a wire it lands square, as `_tee_path` does. A
point in the middle of a straight run is not stored; one where the line turns back is,
since it is still somebody's corner. With no corner clicked a pin-to-pin wire is routed
round the symbols as before, so two clicks still mean what they meant. A miss used to
call the wire off; Esc and a right-click do that now (the tool stays armed, and the second
puts it down), and Backspace takes back the last corner. `sheet.wire` refuses a run on a
slant (`diagonal-wire`): nothing the application lays has one -- 95 wires frozen from the
22 example and fixture sheets, the router, the T and the move's re-lay -- and the move's
sliding, a T's landing and the junction marks all read a run as across or down.

**A drawn wire is reshaped by dragging it** (`schematic.moved_corner`, `moved_run`,
`sheet.wire.reshape`). In Select a press on a wire selects it, as it did; dragged, a
corner within the pick distance goes where the pointer is, and anywhere else the run under
it slides sideways, its corners with it. The two ends never move -- they are pins, or the
point a T lands on -- so where the dragged part meets one an elbow goes in instead: a run
off a pin keeps one grid square at the pin and turns, so dragging the straight wire between
two pins down makes a U, and a corner next to a pin leaves it the way the lead points,
stepping one square out and round where the straight elbow would run back over itself.
The geometry is pure and in the engine, so it is tested without a view. The command is the
drawing only: it keeps the wire's pins and its T, so no net changes, and it stores the path
the way the wire runs whichever end the view handed it from. A T on a reshaped wire is not
rewritten: the sheet lands every T on its wire as it draws (`_laid_onto`), which is what
already keeps one on a wire whose symbol moved.

**An end dragged to another pin is a cut and a wire in one command**
(`sheet.wire.reconnect`). Only the SELECTED wire's ends can be taken hold of, so a press
that merely selects a wire never tears it off a pin. The pin left behind comes off the net
when no other wire holds it, as `sheet.wire.cut` takes it off; the pin reached joins, as
`sheet.wire` joins it, and is refused when it is on another net, because merging two nets
is not what moving a wire asks for. A fully wired net is split where the wires now part,
by the cut's `_split_by_wires`. A T names its host by the host's two pins, so every T on
the wire (and on those T's) is renamed with it rather than left branching off a pair that
no longer exists. The end of a T that lands on a wire is not a pin and is refused
(`branch-end`): drawing the branch again is how it moves.

**Delete cuts a wire; Remove Line Only rubs it out.** `sheet.wire.cut` takes the wire with
its T's and takes off the net every pin that only they joined; `sheet.wire.delete` leaves
the circuit and takes the line. A net whose every pin is a wire end is SPLIT where a cut
leaves its wires in two pieces (`commands._split_by_wires`): there the wires were the whole
connection, and keeping A joined to D by a name nobody wrote after the wire between them
went would be a join the sheet no longer shows. The larger piece keeps the net's id and
name, the smaller is a new net from `next_net_name` with the class, current, voltage and
face copied, and two pieces of a size leave the name with the one holding the net's first
pin. One pin joined by name only and the name joins it all, so it stays whole; either way
every wire left is on one net, and no wire is left that nothing draws.

**`_orient_body` is the whole of rotation and mirroring.** Mirror first, then turn, which is
the order `ComponentInstance` uses on the board: two places in this application answer "which
way round is this", and having them disagree would mean a part whose symbol and whose
footprint are flipped differently. Nothing in the transform knows what the symbol IS, which
is the point — a resistor, a relay and a 40-pin box all turn by the same arithmetic — and
`SymbolPin.side` gains `top` and `bottom`, which only a turned symbol ever has.

Four things keep the stored half honest:

- **It is keyed on the part's ID**, so a position survives a rename and survives
  `part.place` / `component.unplace` moving a part between the two lists.
- **All three arrays are omitted from the file when empty** — `sheet`, `sheetWires`,
  `sheetNotes` — the `stripAxis` rule, which is why all fifteen golden fixtures are untouched
  and `DOCUMENT_FORMAT_VERSION` has still never moved. A sheet nobody has drawn on says
  nothing. `rotation` and `mirrored` follow the same rule inside a placement.
- **A `sheet` written while positions were CELLS is dropped with a warning**, not migrated
  and not refused (`persist.OLD_CELL_KEYS`). A cell means nothing without the layout that
  produced it, so there is no sum that converts one; and locking somebody out of a board
  over where a symbol used to sit is not a trade anybody would make.
- **`symbol.auto` is its own command**, not an undo: undo takes back the last move, and
  handing the sheet back after an afternoon of tidying is a great many moves and one
  decision. Handing back the WHOLE sheet takes the drawn wires with it, because a wire was
  drawn between pins that were where somebody put them.

**`sheet.wire` joins the pins AND stores the line, in one command.** Two would mean an undo
that took back the drawing and kept the connection, which is a lie about what just happened.
What joining two pins MEANS is `commands.plan_pin_join`, which `view2d.join_pins` reads too —
one fact, two consumers, the shape this codebase uses everywhere. A wire between two nets
joins them, as below.

**The first edit of an arranged sheet carries its freeze, so it is one undo step.** Every
change to a wire -- drawn, reshaped, an end moved, cut, rubbed out -- on a sheet the layout
still arranges first stores every symbol where it is drawn and the drawn wires as stored
ones: the freeze, a `symbol.move`. It used to be dispatched as its own command before the
edit, on the argument that "the sheet is now yours" is worth undoing on its own. On an
example sheet that made undo look broken: freezing visibly changed the drawing (a rail across
the page became a stub at each pin, until both kinds drew rails at the pin; names still sit
where the hand-drawn sheet puts them), so one
Ctrl+Z took back the reshape and left that changed drawing on the screen, and only a second
put the sheet back. The edit's payload now carries the freeze (`freeze`, a
`MoveSymbolsPayload`), applied first inside the same command (`commands._frozen`): one record
in the journal, one entry on the stack. The status line says once, on the edit that froze it,
that the sheet is drawn by hand from now on. A symbol dragged was already one command, the
freeze in its own `wires`. `test_one_undo_takes_the_first_edit_of_an_example_sheet_back_whole`
holds it on atmega328-relay and nano-relay.

**A label with another net's name joins that net, and so does a wire drawn between two
nets.** Calling a wire VCC or GND is how most people put it on VCC or GND, and the label used
to refuse it ("R1.1 already belongs to net N1, disconnect it first"), because the only way
to join two nets was to disconnect every pin of one and connect it again. `net.merge` is that
join as one command: the net the label names stays (id, name, class), the other's pins go
onto it, and a current, voltage or face it does not declare is taken from the net that went.
Its copper is re-claimed, not touched: every conductor whose `net_id` was the merged net, on
every board of a system, now claims the survivor, so re-route treats it as that net's routing.
The board was wired for two nets and does not yet join the two pieces, and that is said
rather than hidden: connectivity extracts what the copper joins, so LVS reports the survivor
split and the ratsnest draws the link still to wire --
`test_a_merged_net_the_board_does_not_join_is_an_open_not_a_match` holds it on the NE555.
A supply and its ground are refused (`model.shorts_supplies`, the same predicate ERC's
`supply-on-wrong-net` reads), with the way out in the refusal: disconnect the one pin to
move it. Two supplies of one class (+5V and VCC) are joined, as ERC does not report them.

A wire drawn from a pin on one net to a pin on another was refused at first (`two-nets`),
on the argument that a drag ending on the wrong pin is the commoner way to join two nets by
mistake. In use it read as the sheet taking one connection to a point: once two pins were
wired, nothing more could be drawn between them, on a schematic where a line between two
nets joins them everywhere else. `sheet.wire` now joins them through the same merge
(`commands._merged_nets`), in the one command, with the same refusal for a supply and its
ground; the mistake is answered by the undo label and the status line saying what joined
what ("Wire R2.1 to R3.1, joining N1 into RESET") and one Ctrl+Z. The net that stays is the
one that says more (`commands._kept_of`): a supply or ground over a signal, a chosen name
over an automatic `N3`, then the larger. Moving the END of a drawn wire onto a pin of another
net is still refused (`sheet.wire.reconnect`): that gesture is about where a wire goes, not
about the circuit. `tests/test_sheet_wire_joins.py`.

**A supply, a ground or a name somebody puts on the sheet is a port, and it names its net by
NAME** (`model.SheetPort`). The first plan pointed a port at a `NetId`, as a conductor points
at its net. That fails twice. A ground put down before anything is wired to it would need an
empty net to point at, and nothing else on the document is an empty net. A ground whose net
was deleted and drawn again would point at an id that no longer exists and come back wrong.
KiCad's label has the same reason: the name is what the reader sees and what joins.
Matching follows `model.net_named` (case and surrounding spaces ignored), the rule a label
already used, so typing `gnd` puts a pin on GND.

Linking a pin to a port is the netlist change and the drawing in ONE command
(`sheet.port.add`, `sheet.port.link`), as `sheet.wire` is, through `_onto_port_net`:
- a pin on no net joins the named net, made and classed by the port if there is none;
- a pin on a net, when nothing has the name yet, names that net (N3 becomes GND);
- a pin on another net merges it into the named one, with `net.merge`'s refusal for a
  supply against its ground.

A port never turns a supply or a ground into a signal, and a supply never names a ground net.

**A link is drawn only while its pin is on the net its port names, and it is dropped in the
same step that takes the pin off.** That covers `net.disconnect`, `net.delete`, `part.delete`,
a merge and a reconnect. The first draft gave each of those commands its own clean-up, and the
next command added would have forgotten one. Instead `CommandBus.dispatch` runs
`model.with_honest_ports` on every command's result, so no command can leave a dangling link
and the undo of the command brings it back. A rename and a merge carry the ports to the new name
first (`commands._renamed_ports`), so a port is never dropped for a rename. A hand-edited file
whose link and nets disagree still opens, with a warning, and the link is not drawn, as with a
`SheetWire`.

A supply or ground port with exactly one link is drawn as the glyph at a pin always was, with
the link as its stem, so dragging a glyph off its pin changes nothing about how it looks. A pin
with a link gets no derived glyph or name (`drawn_pins`), because two grounds on one pin read
as two. A net with a label port is named where the label was put and nowhere else. Handing
the sheet back to the layout (`symbol.auto` on every symbol) takes the ports with it, as it
takes the drawn wires; the nets stay. `tests/test_sheet_ports.py`.

**A note is a person writing on the drawing** (`model.SheetNote`). Nothing derives anything
from one: not DRC, not LVS, and no command refuses one for overlapping anything. A drawing
tool that argued with what was written on it would be worse than one with no notes at all.
It is the one piece of text on the sheet drawn in MILLIMETRES on screen as well as on paper,
because it is a size somebody chose rather than annotation the renderer is sizing.

`schematic.symbol_at`, `pin_at`, `pin_position` and `snap_to_grid` are the engine's answers
to the four questions the panel asks about a point on the sheet, answered from the DRAWING's
own output rather than by re-deriving anything — a second copy of "where is this symbol" is a
second thing to keep in step, which is the rule `cell_at` followed before them.

`Symbol.unplaced` and `Symbol.undefined` are different things and only the second is a
defect: unplaced is every part on a sheet being drawn, so it is counted in the panel's
summary and produces no note; undefined means a net names a part nothing defines, so it is
dashed and reported.

Four decisions carry it, and each has a test that would notice it going:

- **Ground and power are rail glyphs, not wires** (`SchematicOptions.rail_classes`), and
  they are also **kept out of the layering graph**. A GND net touching every part would
  otherwise make every part adjacent to every other and collapse the columns — the same
  hairball the glyphs prevent, arriving by the back door.
- **Symbols live in grid cells and wires only in the channels between them**, so no wire
  can cross a symbol; channels widen to fit whatever a left-edge sweep assigns them.
  `schematic.column_cap` is the single answer to how tall a column should be and it has
  three consumers — a layer too tall is split at it, consecutive layers too thin are folded
  together up to it, and the block of parts no net reaches is packed at it; two of those
  disagreeing would split a column and immediately merge it back. It divides by
  `CELL_ASPECT`, which is not taste: a symbol is wide and short and the horizontal channels
  sit between the ROWS, so a row costs far more height than a column costs width, and a
  square grid of cells draws a sheet taller than it is wide. A rail takes no track at
  all: it stands at its pin, and the wires keep off its glyph and name where the sheet will
  draw them (`rails_at`), because a crossing carries no dot and reads correctly while a line
  lying along a ground symbol's bars does not.
  `RAIL_GLYPH_MM`/`RAIL_GLYPH_DEPTH_MM` are the layout's contract with the renderer — one
  fact, two consumers, and both must stay under `TRACK_PITCH_MM`, so that two supplies on
  neighbouring pins, a pin pitch apart, still read as two glyphs
  (`test_no_rail_glyph_meets_another_or_a_name` measures their bars). The bars reach `RAIL_BAR_REACH` of that box, across the stub as
  well as along it. Along was always so; across, a bar the box's whole width ended a tenth
  of a grid from the wire in the next lane on every sheet with a rail, and read as joined
  to it. `test_a_rail_glyph_keeps_clear_of_every_other_nets_line` holds the gap that leaves.
- **A symbol gets its real shape only where something knows what every lead IS**, and the
  question is always whether the fact belongs to the PACKAGE or to the PART. Polarity is
  read from the pin NAMES with pin 1 as the cathode for an unnamed polarised part — the
  same rule as `guide._polarity_note`, and the two must not drift: an LED's pin 1 is its
  anode and a diode's is its cathode.
  - A TO-92 has no E/B/C anywhere in the REGISTRY and a TO-220 no IN/GND/OUT, so both are
    boxes with numbered pins. That is not a gap in the registry: BC547 and 2N3904 share the
    package and disagree about the pinout, and a TO-220 is a regulator, a transistor, a
    MOSFET and a bridge rectifier. The pinout is a fact about the PART, and a symbol that
    asserted one would be wrong for half the parts using the package — silently, and all
    the way to the bench.
  - **So the PART carries it.** `ComponentInstance` and `SchematicPart` both have
    `pin_names` (pin number → name, in pin order, `model.normalized_pin_names`) and
    `symbol` (`model.PartSymbol`: `npn`/`pnp`/`nmos`/`pmos`/`zener`/`fuse`/`battery`/`jack`).
    `model.pin_name_of` is THE answer to "what is this pin called" — declared name first,
    footprint name second — and the sheet, the guide's polarity note and the MCP server all
    read it. A declaration is drawn only when `schematic.DECLARED_SYMBOL_PINS` is met
    (exactly B/C/E or G/D/S named; a zener needs a knowable cathode); otherwise the package
    decides and the sheet's notes say why. Commands check only the SHAPE
    (`checked_pin_names`/`checked_part_symbol`): a name on a pin the footprint lacks is a
    note on the sheet, the same finding as a net naming such a pin, not a refusal.
    - **Both fields are omitted from the file at their default** (the `stripAxis` rule),
      which is the only reason every fixture still round-trips. `part.place` and
      `component.unplace` carry them across the two lists; `block.place` (paste) and
      `component.place` take them in the payload. Update payloads use `None` = leave for
      the names and `KEEP` for the symbol, because `None` IS a symbol value.
    - **Only a DECLARED name is added to a probe** ("J1 pin 1 (24V-L)"), never the
      registry's own: appending "(A)" to every LED probe would change every guide golden
      and tell nobody anything the polarity note has not.
    - A named pin on a box prints the NAME inside and the NUMBER on the lead, and the box
      widens to whole grid squares to fit (`_named_body_width`, sized from
      `PIN_LABEL_MM`, which `SheetInk.pin_mm` now reads). A connector's names start past
      its shroud line. A box none of whose pins is named is byte-for-byte what it was.
    - **The part carries what each pin DOES as well: `pin_roles`** (`model.PinRole`:
      power, power-neg, power-out, ground, in, out, io, passive, nc), so an IC can be
      drawn as a functional symbol rather than a numbered box. A role is read from the
      maker's pin table into the catalogue and never guessed from a pin's name: "OUT" on
      a regulator is a supply it gives, on an op-amp a signal. It goes everywhere the
      names go, by the same rules: omitted from the file when empty, carried by
      `part.place`, `component.unplace` and paste, and KEPT across a new value or a new
      package (`tests/test_pin_roles.py`).
    - **Roles that do not cover the package's pins exactly are reported, never refused.**
      A command (`checked_pin_roles`) and a file load (`persist._parse_pin_roles`) refuse
      only what is wrong with the roles themselves: a word outside the vocabulary, a pin
      with no number, a pin given two roles. Whether they fit the package takes the
      footprint registry, and neither has one. `CommandContext` carries an id generator
      and nothing else, and a file is opened under whatever registry its reader has. A
      check there would need the registry passed into the bus. It would also break the
      kept-across-a-package-change rule: a part moved from a DIP-8 to a DIP-14 would have
      to drop its roles, or the change would be refused because of them. So a part with
      roles for some of its pins, or for a pin its package lacks, is drawn as the numbered
      box it was. The sheet's note says why ("U1: roles for 7 of 8 pins, drawn as a
      numbered box"), and so does ERC's `pin-roles-incomplete`, a warning beside
      `pin-not-on-part`, in the same words. Both read `model.pin_roles_misfit` and
      `roles_misfit_phrase`, so they cannot disagree.
  - A tactile switch and a relay get real shapes because the fact IS the package.
    `_switch_poles` reads four legs in two bonded pairs off the footprint's own geometry
    (the legs on one side of a 6 mm switch are bonded inside it, on every one ever made),
    and `_relay_sides` reads the winding off the COUNT — two pins along one side. Both
    helpers return `None` rather than guessing, and `symbol_kind_for` falls back to a box
    when they do.
  - **The relay stops exactly where the package stops.** Which contact is COM is not a
    package fact — Songle and Omron disagree on the same outline — so the contacts are
    numbered leads out of a block rather than a blade resting on one of them, and the
    numbers are printed (`show_pin_numbers` includes `relay`) or the refusal is not honest.
    A sheet that named the wrong pin builds a board normally-closed that was meant to be
    normally-open, and it looks right the whole way.
  - The one assumption the registry does not back is written at `_potentiometer_body`.
- **Everything is deterministic.** BFS layering, barycentre sweeps and track packing each
  have ties, and every one is broken by reference or net id — otherwise the goldens are
  unblessable and the sheet rearranges itself between runs.

**The sheet leaves as SVG, and the PDF and the PNG are made out of that SVG.**
`schematic_export.py` is the only thing that turns a `SchematicDrawing` into a picture for
paper — an engine module, so a whole exported sheet is frozen in `tests/schematic_golden/`
beside the text dumps and blessed by the same `PERFBOARD_STUDIO_BLESS_SCHEMATIC=1`.
`ui/export_schematic.py` renders nothing: it hands that string to Qt to paginate or
rasterise. Three writers over one drawing would be three chances for the printed sheet, the
emailed PNG and the embedded SVG to disagree about what the circuit is.

Three things there are load-bearing:

- **It is NOT a second copy of the panel, and the two differences are measurable.** Paper
  labels are millimetres of sheet; the panel draws the SAME millimetres but never below a
  floor in pixels (`viewsch.label_px`), because a fitted sheet whose text shrank to nothing
  would say nothing. It used to hold a fixed pixel size like the board's annotations, and at
  the zoom the panel opens on that was two to three times the text the layout had cleared
  room for -- lanes kept out of a value ran through it on screen. The sizes are
  `schematic.REF_LABEL_MM` / `VALUE_LABEL_MM` / `NET_LABEL_MM` / `PIN_LABEL_MM`, one fact
  for the layout, the panel and the SVG. And the panel is light
  ink on a dark sheet, which is right at midnight and wrong on every printer, so the export
  defaults to black on white — monochrome, because the rail glyphs already say which rail
  sinks and which sources and a photocopier keeps shapes and not colours. What the two must
  NOT decide separately is geometry: the glyph's bars come from `schematic.rail_glyph_bars`,
  which both call.
- **Qt's SVG support is SVG Tiny 1.2**, so `dominant-baseline` does not exist there — and Qt
  is what produces the PDF. The writer computes text baselines itself for that reason; an
  attribute nothing implements is ignored rather than refused, and every reference lands on
  top of its own symbol on paper while the browser preview looks perfect.
- **`svg_to_image` asks for `Format_ARGB32` on purpose.** Text painted onto `Format_RGB32`
  on Windows gets ClearType — subpixel antialiasing, which draws black text as orange and
  blue pixels because it exploits one monitor's stripe order. In a *file* that is wrong
  data: it survives the print and the resize. An alpha channel forces greyscale
  antialiasing. `test_an_exported_png_has_no_subpixel_colour_fringes` is the measurement,
  because nothing in the code says "no ClearType".

`--headless` writes the sheet too. It is the only place the writer, Qt's SVG renderer and a
real board meet on all three operating systems, and the only export that needs no GL.

**A wire drawn pin to pin goes round the symbols** (`schematic.route_sheet_wire`). The tool
drew two segments turning once, horizontal first, whatever was in the way -- so a circuit
wired pin to pin had lines across the very parts they joined, and a line through a body
reads as a short. It searches the sheet grid instead: out of each pin the way its lead
points, round every symbol's box edges included (no line runs along another pin's leads),
the shortest it can with the fewest corners; the preview shows the same route while the
pointer is on the target pin. Where there is no way round -- a pin off the sheet, a sheet
walled shut -- the elbow is still what is drawn. The search is deterministic, so a route
does not flip while the pointer moves.

**And it never reads as a join that is not there.** The first version priced a run along
another net's wire and nothing else, and padded every box by a grid all round, which left
one track between symbols the layout had put three apart. The NE555 wired pin to pin in a
release walkthrough came out with two nets on one line in nine places (40.6 mm of it), its
wires round the outside of the sheet and 361 mm of runs a grid from another net's. Two
nets on one line, and one net's corner or end on another's line (a T), both read as
joined, so neither is done while any route exists without it. A part's reference and
value, and the point in front of every other pin, are kept off too, and given up first
(`_Sheet.level`). A crossing square on costs four steps and a step beside another net's
run one; those were chosen from that NE555 rendered at several settings, and the same
sheet now has 0 mm on another net and 2.5 mm beside one, for 28 crossings instead of 22.
`test_an_example_wired_pin_to_pin_has_no_join_that_is_not_there` wires every example net
by net, the way a person does, and looks for a false join on the result.

**The sheet is arranged by blocks, and the arrangement is an ordinary hand-drawn sheet**
(`schlayout.py`). The cells-and-channels layout had a property nobody wanted: it knew nothing
about what belongs next to what. A microcontroller's crystal, its reset parts and its driver
went wherever a cell was free and were tied to the chip by a pair of net names: 30 of
atmega328-relay's 35 printed names were such pairs at U1's pins. `schlayout` asks the
question a person asks before drawing. The **hubs** are the chips (an IC, or a box of
`HUB_MIN_PINS` pins or more). Every other part is grouped by the signal nets it shares with
other non-hubs into a cluster, attached to the hub pins its nets reach, and a cluster sits on
the side of its hub those pins are on, in columns by how many parts away from the chip each
part is. A cluster no hub reaches flows left to right in a band above the hub from its
connector. Every part is turned to the one of its eight orientations that points a supply pin
up, a ground pin down and a signal pin towards the part it connects to. A net inside a block
is drawn as a wire (`route_sheet_wire`, shortest nets first) and a net between blocks is left
to its name, as is one whose route comes out far longer than the gap it crosses. Three things
hold it together:

- **It writes a sheet; it does not draw one.** The module returns a `SymbolPlacement` per part,
  a `SheetWire` per short connection and the ports, which is exactly what somebody drawing by
  hand would have stored. So there is no third kind of sheet and no half-arranged one: what
  `build_schematic` draws for an empty `doc.sheet` is the arrangement stored in a document
  that is thrown away, and everything the arrangement produced can be moved, turned and
  rewired like anything drawn. The first edit still freezes the sheet, and it freezes the
  same drawing that was on screen.
- **Same document in, same arrangement out**, ties broken by reference, snapped to the grid,
  with no clock and no RNG, like the rest of the engine below `ui/`. A drawing that changed
  between two runs would make the freeze jump.
- **It is measured, not eyeballed.** `tools/schematic_scoreboard.py` prints, per example,
  the printed net names, drawn wires, crossings, bends, wire length, sheet area and overlaps
  (symbol over symbol, label over label, a reference or value over a body: these must be 0),
  and `test_schematic_scoreboard_does_no_worse_than_its_ceiling` holds a ceiling per column.
  `--before` a saved run prints before and after, which is what a change to a spacing
  constant is judged by; the goldens in `tests/schematic_golden/` are re-blessed only after
  reading that diff.

**`sheet.arrange` is an action, and `symbol.auto` is not what the button does any more.**
The Arrange button used to dispatch `symbol.auto`, which hands the sheet back to the layout
by forgetting every stored position, wire, port and free wire (the notes stay). It now
dispatches `sheet.arrange`, which stores the arrangement (`doc.sheet`, `sheet_wires` and
`sheet_ports` replaced together) in one undo step, so the result is a drawn sheet from the
first moment and one Ctrl+Z puts the old sheet back, positions, wires and ports. The window
sends the selected references when two or more symbols are selected, and then only those are
arranged and the rest stays where it was (`schlayout._arrange_subset`); with none or one
selected it arranges the whole sheet. The command refuses a document with no parts and a
reference the sheet does not know. `symbol.auto` is still a command. A sheet that is
hand-wired and would come out much shorter arranged is offered Arrange once per document, in
a line over the sheet (`_consider_arrange_hint`).

**A wire may end on nothing, and then it joins nothing** (`model.LooseWire`,
`doc.sheet_loose_wires`, saved as `sheetLooseWires`). A `SheetWire` joins two pins and stores
the line that says so, in one command; a `PortLink` joins a pin to a port's net. A line
somebody stopped drawing has nothing to join, so it is neither: `doc.nets` never hears of it,
and LVS, the router and the guide are exactly as they were. That is the same discipline as
for notes. Its first point is on at most one thing, a pin (`pin`), another wire (`on`, named
by that wire's two pins, as a T names the wire it lands on) or a port (`port`), and is free
when it is on none; its last point is the free end, drawn as an open square and said in the
sheet's notes. A pin, wire or port it starts on that has since gone is drawn as a free
start rather than refused, because nothing it names can be wrong about the circuit.
`sheet.loose.add`, `.reshape`, `.delete` and `.extend` are the commands. **Extending a wire
onto a pin, a wire or a port is the one place a loose wire stops being one**: `.extend`
removes the loose wire and dispatches `sheet.wire` or `sheet.port.link` in the same command
(through the `ctx` it was given), so the join and the line are one undo step and the join
has every check `sheet.wire` has, including that two nets are merged and a supply and its
ground are refused. A wire that starts on a wire or a port may only end on a pin. The
field is left out of the file when empty, so the fifteen goldens keep their bytes; the test
is `test_loose_wire_round_trip_and_omission_when_empty`.

**G carries every wire on a moved symbol, and it is the same gesture as a drag**
(`viewsch._grabbing`; `MoveSymbolsPayload` carries the loose wires and port links it
stretched). Pressing G on the selection, or on the symbol under the pointer, picks it up; it
follows the pointer with every attached wire stretching square to the sheet until a click or
Enter puts it down, and Escape puts it back). It commits as one `symbol.move`, whose payload
carries the drawn wires, the T's, the port links and the loose wires it stretched
(`MoveSymbolsPayload.wires`, `.loose_wires`, `.ports`), so one undo takes back the symbols and
every wire they pulled. A drag and a G share one live preview (`MainWindow._live_drawing`), so
the picture while moving is the picture after.
`test_moving_symbol_stretches_wires_tees_loose_wires_and_port_links_in_one_step` is the
measurement.

**The sheet has a clipboard, and it is the system's** (`ui/sheet_clipboard.py`,
`sheet.paste`). Copy and cut write the selection as JSON text tagged
`SHEET_CLIPBOARD_MARKER` ("perfboard-studio-sheet-block", version 1) to the system
clipboard, so a block goes between documents and windows and a stranger's text on the
clipboard is not a paste. The module is pure Qt-free serialisation; the window offers the
text to `sheet_block_from_json`, which turns it into a `PasteSheetPayload`. What goes in is
what the selection reaches: the parts, the wires with both ends in it, the ports, the loose
wires and the notes. A paste (Ctrl+V) and a duplicate (Ctrl+D) are one command, offset by two
grid squares, and the command does the bookkeeping the text cannot know: each part gets the
next unused reference of its own prefix (R7 becomes R8, never one taken), a new id, and its
pin names, roles and note copied through the checks any part's go through; and the wires,
ports and loose wires are remapped onto the new references. It is refused when it carries
nothing. Cut is a copy followed by the delete the selection would have had. Alongside:
`sheet.align` moves symbols and ports to a shared left, right, top or bottom, or spreads
three or more evenly, snapped to the grid, in one undo step; `part.renumber` takes a mapping
of references computed by `plan_sheet_renumber` (left to right, top to bottom) and applies
it all at once, so a swap of two references is not refused on the way; and a symbol's
reference and value can be dragged off the place the layout gave them (`refOffset` and
`valueOffset` on `SymbolPlacement`, left out of the file at zero, the `stripAxis` rule).
The window has handlers for align and renumber (`on_sheet_align`, `on_sheet_renumber`) and
no menu entry or key for either yet.

**The sheet's look is the window's; the paper's is not** (`schematic_export.PAPER`, `NIGHT`).
A `SheetInk` is every colour and every line weight an exported sheet is drawn with, and the
panel's dark look has an ink of its own, `NIGHT`, whose background is the panel's
(`theme.DARK.sheet_paper`, held equal by `test_night_ink_and_paper_default_on_dark_window`).
The decision is that **a file is never in the window's theme**: `on_export_schematic` and
the headless run pass `PAPER` explicitly, and `drawing_to_svg`'s default is `PAPER`, so a PDF
printed from a dark window is white paper with dark ink and two machines on two themes make
the same file. `NIGHT` is the ink that matches the dark panel, for a render meant for a
screen, and the panel itself now draws with it: `ui/viewsch.py`'s `ACTIVE_INK` is `NIGHT` in
the dark theme and a `SheetInk` built from the light theme's tokens otherwise, so the colours
of the sheet on screen and of a Night render are one table rather than two kept equal by a
test. Nothing on screen moved, because `NIGHT` was already the dark theme's values. The quiet net
names (a wire's name shown only while its net is lit) are set in italics, which is how a
reader tells a live name from a label somebody put there, and `scenetext.label_font` takes
`italic` for it.

**A page is a frame, and a title block is the host's** (`schematic_export.PAGE_DIMENSIONS_MM`,
`TitleBlock`, `_framed_svg`). `drawing_to_svg(page_size="A4" | "A3")` puts the sheet on an ISO
page, landscape unless the drawing is taller than it is wide, inside a `FRAME_MARGIN_MM`
frame, at true 1 mm to the mm: scaled down, uniformly, only when it would not fit, so a
sheet that fits prints at the size it says. `"auto"` with no title block (the default) leaves
the export as it always was, unframed, and `"auto"` with one frames a page that fits the
drawing. The PDF writer asks whether the SVG
already spans the ISO page (`_matches_iso_page`) and adds no margin if so, because a margin on
top of a frame would shrink the 1:1. A `TitleBlock` carries a title, a revision, a date and a
sheet number, and **every value is passed in**: the module has no clock and no filesystem, so
the date and the revision are the host's. It is drawn
in the bottom right corner, SVG Tiny 1.2 only, with the drawing and the notes kept clear of
it. The two hosts that ask are the window and `--headless`, and both default to "auto" and
no title block, so an export nobody asked a frame of is as it always was. The window asks in
`SchematicExportDialog` (File ▸ Export ▸ the schematic): the page, and a title block whose
fields are the document's name, a revision of 1 (the drawing's own, not the program's
version), today's date and "1 / 1", which ticks itself when a page is chosen unless it has
been clicked by hand. `--headless` takes `--page-size auto|A4|A3` and `--title-block` (`headless._parse_schematic_flags`), the same defaults, and
`main._document_arguments` skips `--page-size`'s value so it is never read as the document.
The date is read in those two hosts and nowhere below them
(`test_a4_and_a3_true_scale_svg_and_pdf_with_title_block`,
`test_sheet_night_ink_align_renumber_menus_and_framed_export`).

## The window walks through six steps

`ui/workflow.py` is the stepper in the header -- Circuit, Board, Placement, Wiring, Checks,
Build -- and the Next button at the header's right end (`ui/header.py`). `workflow_steps(WorkflowFacts)` is pure (counts in,
statuses out) and tested in `tests/test_workflow.py`; the window builds the facts from what
`on_bus_changed` already computed (`MainWindow.workflow_facts`). Every step's action is a
command that already existed, reached from where it already was: the bar decides nothing
about the document. Four things about it:

- **Next goes in the order of the work** (`next_step`): the first step that is wrong or is
  the one to do. A problem BEFORE the current step comes first -- a circuit error is put
  right before a board is wired -- and one AFTER it waits, still red on the bar. It was
  problem-first: a part dragged off its copper left a connection to wire and a short where
  its pin landed, Next said Show Problems over Wiring, opened a drawer that could not wire
  anything, and said it again. So nothing Next lands on is a dead end either: the drawer's
  bar carries Auto-wire beside its "N to wire", a finding's menu goes to it and wires its
  parts' nets, the Wiring step pressed with connections left offers Auto-wire under it
  (offered, since pressing a step changes nothing), and with the drawer open Check's Next
  is Next Problem (`WorkflowFacts.problems_showing`).

- **A toolbar row, not a dock.** A top-area dock made the top area take a third of the
  window's height, empty, for the reason DRC is split under the board (see below): with the
  central widget capped to nothing, spare height goes to whichever dock area can take it.
  The stepper sheds the step-to-do's line, then the dashes between the steps, then the
  names, on a narrow window (`WorkflowBar._fit`), and the header claims no minimum width, so
  neither sets the window's.
- **Choosing the board is a step**, because a perfboard is bought before it is populated.
  `on_choose_board` asks the stock-board question when the design has parts and the board
  has none (`_offer_a_board_size`, `always=True` so it is never silent), the board
  designer otherwise; `_board_chosen` then stops Place on the Board asking again. It is session
  state, reset by `_forget_the_previous_document`: a board with parts on it counts as chosen.
  The question is three methods so a test can stand in for one without touching Qt:
  `_board_choice` TRIES the boards (`boardfit.choose_board` through `_run_planner`, whose
  label may be a function so the progress dialog names the board being tried; remembered
  per design in `_judged`, but only a search that finished), `_ask_which_board` ASKS
  (`BoardSizeDialog(verdicts=...)` shows a tried board with the placement it was judged by
  and what the trial found), and `_use_board` applies `commands.preset_payload` and keeps
  the tried placement in `_placement_ready`. **What was judged is what lands**: Place on the
  Board commits that placement when `placer.placement_inputs` still matches, instead of
  annealing again and perhaps coming out different from the picture just approved; any edit
  in between makes it miss, and placing works it out afresh through `placer.place_design`.
- **A problem outranks the next step.** A DRC error or an LVS short on a placed board
  makes Check the step Next does, whatever else is left -- but not before anything is placed,
  when LVS reports every net unplaced and that is Placement's news. An OPEN counts only once
  the wiring is done: between placing and routing every net is open, and that is Wiring's.
- **The walk ends.** Build was never done, so the bar stayed on "current" after the guide
  had been read. Once the guide has been in front on this document
  (`WorkflowFacts.guide_opened`) and nothing before it is wrong, Build is done and the bar
  says "ready to build"; the step Next does is said in full even then (`WorkflowBar._label`).
  Next still goes on past the guide (`build_action`), but a Save it offered and somebody
  cancelled is not offered again (`save_declined`): saving is the File menu's and Ctrl+S's.
  Both are session state, like `_board_chosen`.

A netlist import feeds the same order: its parts go into the DESIGN in one `part.addMany`
and the sheet comes forward; nothing lands on the board until a board is chosen.

**The header is the one row of chrome** (`HeaderBar`, in `header_strip`): ☰ with every menu
under it, the board's name and "Not saved", the stepper, undo and redo, and Next. It replaced
a menu bar, a toolbar for the document (save, undo, redo) and the step bar's own row. The
menu bar is not hidden but kept at **zero height**, because Alt+F is the menu bar's: hidden,
it takes the letters and Alt's walk between menus with it, while at no height it still drops
File from the top-left corner, where ☰ is. Alt by itself puts it into its keyboard mode with
nothing on screen to say so, so `_on_menu_bar_hovered` opens ☰ instead, a turn later and
only if no menu has opened (Alt+F passes through the same signal on its way to File).
Shortcuts are unaffected: a menu bar at no height is still on screen to Qt.

**The menus follow the steps**: File, Edit, Circuit, Board, Wiring, View, Help, the middle
three being the step bar's first stages. There were nine -- Draw, Place, Net and Schematic
among them -- and Place on the Board had four plausible homes. The sheet's commands and the
nets are the circuit's; the board's setup, out of File, and placing are the board's; and the
drawing tools are Wiring's, because a trace drawn by hand is wiring as much as one Auto-wire
lays. File's five exports are one Export submenu whose entries no longer repeat the verb.
View ▸ Show on the Board is the same `QMenu` the board's corner opens as Show (`menu_show`),
so the two cannot list different toggles. Every menu gives each entry its own Alt letter in
both languages, and `test_no_two_entries_of_a_menu_share_a_letter_in_either_language` opens
them all to say so: the catalogue's test checked only the groups it listed, and only in
Turkish, and nine menus had a letter claimed twice in English.

**Ctrl+K is every command by its name** (`ui/palette.py`, `act_palette`, and the header's
search field). It keeps no list of its own: `_palette_entries` walks the menus under ☰ --
by matching each submenu's own action, never through `QAction.menu()` -- and offers every
enabled entry in its own words with its menu and key, then every part and net by name. A
command the menus grey out is not offered, and one added to a menu is offered with no line
in the palette. Go to Part (Ctrl+G) is the palette on the parts alone (`Entry.kind`), a
part found by reference, value or package; it was a dialog of its own, a second search over
the same parts. `rank` puts a name that starts with what was typed first, then one with a
word that does, then one that only contains it.

**Settings is every preference of the window in one place** (`ui/settings.py`: Ctrl+,, the
top of ☰ and the foot of View). Twelve preferences lived in four menus, View holding the
theme, the language, Reduce Motion, the board's colour and the wheel between the zoom and the
panels, and somebody using the application daily did not know Reduce Motion existed. Each row
is the window's own action -- the one the menus, the Show button and the header's sun and moon
drive -- bound both ways, so no door can disagree with another and the code that applies and
remembers a preference did not move. The rows are data (`MainWindow._settings_rows`), asked for
each time the window opens, and the search folds case, accents and both Turkish i's, so
"tekerlek", "wheel" and "TEKERLEGI" find the same row. The five preferences that left View are
in `menu_settings`, a menu in no menu bar that the palette walks after the seven, so Ctrl+K
"tema" still finds the theme. What View kept is said in three groups (Go to, Panels, Canvas)
by `settings.section` headings: `QMenu.addSection` draws nothing under Fusion. ☰ holds
Settings and the search above the menus, and the last three boards between them.

There is no tool row under it. **The board's tools float on the board** (`ui/canvastools.py`,
`_build_canvas_tools`): the pointer, Connect, the two solder tools, Cut Strip on a
stripboard, the three wires and Measure down the left; Show, Both Faces | This Face, Flip,
zoom and Fit in the bottom-right corner.
Tools (which arm a mode) and the view (how the canvas is looked at) are two bars, as in any
drawing program, and a one-off command is on neither: it is Next when it is the next step, a
menu entry and a Ctrl+K entry always. Each button IS its menu action, so a key, a menu and a
button cannot disagree about what is armed, and `act_select_tool` -- the pointer -- is lit
exactly when `scene.in_a_mode` is not (`_sync_select_tool`, from `_refresh_mode_banner`).
The bars are children of the board's own view, so they go wherever the board goes: behind
a tab, floated, closed. **The status bar says the keys that work now** (`MainWindow._refresh_keys`): with a part
selected the arrows, R, M, L and Del, with nothing selected how to pan and zoom, from the
actions' own shortcuts, so a changed key is said changed. The row the bars replaced was
fifteen buttons wider than a laptop screen that shed its words to fit and came and went with the board panel (`_sync_toolbars_to_view`,
`_fit_toolbar`, both gone).

**Properties stand down the right, always open** (`ui/properties.py`, `dockProperties`, no
close box, the whole height beside the views and the drawer). The shell is the window's and
the content the inspector's: `PropertiesPanel.set_content` hosts any widget with
`set_selection(Selection)` and `refresh(document)` -- one editor per kind of selection, written
to the commands -- and until one is put in, a summary says what is selected. The window says
the selection once (`_current_selection`, a `ui/selection.py` value): a library part armed
for placing first, then the selection of the view it was last MADE in (`_selection_from`,
set by the board's and the sheet's own selection signals), then whichever of the two has
one, and the board itself when neither does. It was a fixed order once -- the board first,
the sheet as one remembered reference -- and C1 picked on the sheet showed whatever was
left selected on the board behind it. The window hands over the document after every
command and the selection on every change.

**The inspector is the content, one editor per kind, and it has no OK** (`ui/inspector.py`).
Every field is the fact itself: a `CommitLine` commits ONE command on Enter or on being
left, and only if it changed; Esc puts the document's value back; Undo is the cancel. A
refusal is said under its field in the bus's words, never in a message box, and the field
keeps what was typed -- a refresh does not overwrite a field holding a refused edit. It
holds no state: every editor is re-read from the document the panel hands over after each
command. It never holds the bus, which the window replaces when a file is opened, only a
`dispatch` through whichever bus is current, the footprint lookup, and `InspectorHooks`
for what is still a dialog (another package; the board's setup). Its buttons are the
window's own actions (`InspectorActions`). Nothing selected is the step (`_StepCard`):
where the work stands, what to do now in one sentence (`workflow.step_hint`) and the step's
action on a button -- the board's settings were what the first screen showed somebody about
to draw their first circuit. Board Settings… under it opens the board: its name, what it
is, Change… for the board designer, the height limit, the body clearance, and its holes and
connectors folded to one line (below); Rename Board and a hole picked on the board open it
directly, and it stays open until something else is picked. One placed part
is its reference, value, package, pin 1's hole, rotation, mirroring, lock, pin names and
note -- a value that names a catalog part brings that part's pinout in the same command,
as Part Properties did (`ui/partfields.py`, shared with the sheet's part dialog). It
retired Part Properties and Rename Board's dialog: F2 puts the keyboard in Reference, a
double-click on a part in Value, Rename Board in the board's Name.

Several parts are one value typed once -- five resistors placed, then "10k" -- as ONE
`component.updateMany`, each part given the pinout that value brings to ITS package, a lock
that shows all, none or some and sets them all with one `component.lockMany`, and the
window's own Rotate, Mirror, Auto-wire and Delete, which dispatch the group commands. A
locked part takes a value with the rest: a lock is about where a part is, and only a new
package, a turn, a flip, a move or a delete refuses it. A library part armed for placing is
the part about to be placed, and the value each part placed from it gets is typed there
(`placing_value`), where every other value is: it was a box of its own under the library's
filter, and it read as a second search field.

A net picked in the Nets panel is the third place a selection is made (`_selection_from ==
"nets"`; the board lighting its nets there does it with the panel's signals blocked, so it
is not one). The net is its name, its class as three segments, its current and its
voltage -- the only place a board is told what a net carries -- and its pins, with Add Pins
and Delete Net. A rename takes the class with it only while the class says just what the
old name implied, as the dialog's rule was. `NET_CLASSES` is one table for this editor and
the sheet's Net Class menu. New Net has no form: the net is made under its next free name,
selected, its Name ready to type over and the board picking its pins -- a form that could
be refused was a form that came back. Edit Net and Rename Net are the net's Name.

A label written on the board is its text, height, rotation and face. Add Label writes one
saying "Label" where the view is looking (or where the right-click was), selects it and
puts the keyboard in its text; a double-click on a label, or Edit Label, selects it. The
Board Label dialog is gone.

A note on the sheet is what it says and how tall, or a box, a line or a circle said by name.
The sheet picks a note by its index in the drawing, which is its place in `sheet_notes`, so
`_selection_on_the_sheet` turns one picked note into a `sheet-note` selection by that id.
The Text tool writes "Text" where it was clicked, selects it and puts the keyboard in its
words: it asked in a dialog first.

A part only in the design is the placed part's fields through `part.update` -- reference,
value with the pinout it brings, package, pin names, note -- and, where a placed part has
its hole, "not on the board yet" and Place on the Board. A double-click on its symbol puts
the keyboard in its Value; Rename on the symbol's menu is its Reference, for a placed part
or not. The sheet's Edit a Part is the package's Change… now, as a placed part's is.

**The status bar no longer says what is selected.** It said the part's reference, value,
package, hole and turn in a line nobody could act on, beside a panel that now shows all of
it editable; a conductor selected alone is its kind, its ends, its holes and its net in
Properties (`_ConductorEditor`), which the line only ever counted.

A conductor's kind changes there too, among the kinds legal on its path -- solder trace and
reinforced; bare wire, insulated wire and a jumper over the parts -- as ONE
`conductor.replace` that keeps its id (`ids`), path and net, so it stays selected and undoes
in one step. It took deleting the run and drawing it again with another tool.

**Add Part is the Library** (`on_schematic_add_part`): the sheet in front, the Library's
search focused, and Enter or a double-click on a part (`_on_library_item_activated`) puts it
in the design as one `part.add` and shows it in Properties to be named -- the search still
there for the next one. It was a modal copy of the Library with a reference, a value and a
pinout under it, which are Properties' fields now. With the board in front, choosing a part
arms it for the board, as it always did.

**Another package is picked in a popup under Change…** (`PackagePicker`, `_pick_package`):
the Library's tree and search, Enter taking the row the text names (`named_choice`), and
under it, as the rows are walked, where the package highlighted puts pin 1 and the last pin
and which lead bends go. A catalog part brings its value and pinout with its package; a bare
package keeps the value and the names of the pins it still has (`_what_a_package_brings`).
One `component.update` or `part.update`. It replaced Add a Part in its change mode, the last
use of a dialog that also asked for a reference, a value and pin names -- Properties'
fields -- and that dialog is gone.

**The panel is told the selection once per command.** The board empties its selection
while it rebuilds and puts it back after, and the signals between would show the board's
editor for an instant and take the keyboard out of the field Tab had just moved to. So
`on_bus_changed` redraws with `_bus_changing` set, `_refresh_properties` stands down while
it is, and the panel is told the document and then the selection once the views agree
(`test_tabbing_through_properties_keeps_the_part_in_the_panel`).

**What the selection can do stands over the selection** (`selection_bar`): Rotate, Mirror,
Lock, Auto-wire the Selection, Delete, and the dots for `board_menu`, the right-click menu
built from the same actions. It is a `FloatingBar` with no corner that `track`s a source --
where the selected parts are, in the view's coordinates, or nothing while a tool is armed --
and asks it again on every repaint of the view's viewport. A repaint is the one notice every
way of changing the view sends (a scroll, the wheel, a pinch, Fit, a command moving the
part), so the bar follows without a hook in each of them.

**The sheet has the same three** (`_build_sheet_tools`): its tools down the left (the shape
button holding Box, Line and Circle), Arrange and its own zoom and Fit in the corner -- its
own, because the View menu's zoom acts on whichever view has the keyboard and a button
pressed on the sheet does not take it -- and a bar over the selected symbols. Its commands
were a row on the sheet's panel and nowhere else, so none was behind ☰ or in Ctrl+K until
they went into a Schematic menu, now Circuit's; the sheet's Export was File's Export Schematic under
another name, and is only that now.

**The guide and the 3D view follow, each as far as it can.** The guide's Next Step to Do,
Clear Progress and Export are actions in a cluster in the corner of its Overview
(`guide_tools`), as the views' are, over room kept at the foot of the list so it covers no
step; the bench in front of it has its own Back and "Done, next" (below). The 3D view's
Exploded View and Reset Camera are at its FOOT, in the playback row, and not floating over
it: the 3D view is a native OpenGL window, and Qt cannot paint a widget over one -- a bar
laid on it would be underneath. Its own toolbar over the view was a second row for two
buttons.

**Every tool has a button of its own, and a hairline keeps the kinds apart.** This
reverses a decision. The five conductors were two buttons: solder trace and reinforced
trace behind one, bare wire, insulated wire and the jumper behind the other, each showing
the tool picked last, the rest listed with a line on what each lays by a chevron beside the
picture, a right-click or a press held a third of a second. Its first form, a triangle in
the picture's corner, had already gone for not being seen. It saved three buttons' height
and cost what a rail is for: at a sitting with the window the builder looked for the
insulated wire and the jumper on the rail and did not find them -- a tool behind another
tool's picture is not there to someone who has not met it -- and a press held a moment long
opened a list where a click was meant to arm. Of four rendered rails (a click that lists, a
corner that lists, the chevron as it was, every tool out) the last was chosen: the pointer
and Connect, the solder run with Cut Strip, the wire run, then Measure, a hairline between
each (`FloatingBar.add_separator`). Every button keeps its key (T, Shift+T, W, Shift+W, J),
and the line the list said under a tool's name is now the second line of its name pill
(`TOOL_NOTES`). A tool the board cannot take is gone rather than grey, as Cut Strip always
was, and a run left empty takes its hairline with it (`FloatingBar._tidy`): a solderless
breadboard shows the pointer, Connect, the insulated wire and the jumper, and no two
hairlines meet. `test_every_tool_is_on_the_rail_with_a_hairline_between_kinds` pins the
order.

**The far face is switched on the board, in two words.** Whether the copper on the face
away from the viewer is drawn through the board (`act_far_side`) was a tick in View > Show
on the Board, and a board whose wires were all on the far face read as unwired to anybody
who never opened that menu. Both Faces | This Face sits in the corner pill
(`canvastools.TwoWaySwitch`), the one in force marked; the action stays the one truth, so
its menu entry, its stored setting and the switch cannot disagree. "This face" is the face
in front, whichever it is, so Flip turns it with the board. On a solderless breadboard,
whose underside is adhesive backing with nothing on it, the switch is not there, as the
solder tools are not on the rail; the setting waits for the next board. Chosen over an eye per face in
a Layers popover and a single eye naming the far face: words say the state without a
legend, and an eye's open or shut has to be learned.

**The rail is told apart by shape, and a tool names itself at once.** At 22 px Connect,
Solder Trace, Bare Wire and Insulated Wire were all "a line between two dots" -- five
lines of different weights between the same two pads -- and the only way to tell them
apart was a tooltip a second later, on each in turn. Chosen from three rendered rails, the
pictures are now what each thing looks like on a board (`icons.py`): beads flowed along a
row of pads for solder, a wire bent up out of one hole and into another, the same in a
sleeve, an arch over a part, and Connect a DASHED link, because it lays no copper. With
both canvases' rails built `names=True`, the pointer on a button puts its name and key in a pill
beside it at once and the tooltip is not shown as well: one label, not two saying one name
a second apart. And the first time a tool is armed in a session, the banner says what it
lays in place of its name (`TOOL_INTRODUCTIONS`), until the first click -- Connect that it
lays nothing, being the tool most often taken for a wire. The sheet's rail names itself
the same way: what a tool is was the question, and it is asked on either canvas.

`ui/boardpreview.py` draws a board as a picture through `BoardScene` itself -- the board
dialogs' previews and the stock-size grid -- so a picture cannot disagree with the board OK
gives. References and pin names are off there (`show_references`, `show_pin_names`).

**The build guide is worked at the bench, one step at a time** (`ui/benchguide.py`), and
the list is its Overview. Chosen from three rendered candidates: one step fills the panel --
the board AS IT STANDS at that step (`document_at_step`), zoomed onto the step's holes with
the part selected and seen from the side the step is done on, the step in the guide's own
words, its polarity in amber, its holes, and the phase's checks as Ω items to tick -- with
Back and "Done, next" big enough to hit from across a bench (their size is the theme's,
`QPushButton[bench="true"]`, because a size set on a button is lost to its variant's
rule). A stripboard's track cuts are steps of their own, first, each pictured from the
copper side. The phases run across the top as segments, the current one named and the
others named on hover: every name in its own segment wrapped to three lines. The cut list
and the track cuts open as sheets from their chips. Presentation only: every word, the
order and the checks are the guide's. THE TICKS ARE ONE STORE (`_done_steps`, per board in
the settings): Done-next ticks the list's row, a row ticked in the list is done on the
bench, and a check ticked on the bench is kept beside the steps (`check_key`).

A key pressed in the guide is the guide's (`KeepsItsKeys` takes the shortcut override for both of
its pages): the step's part is selected on the board behind, and the board's one-letter tools
turned, mirrored and locked it with nobody looking. That was half of it. Coming to the guide by its
tab left the focus on the board, which never asked the guide, so the guide takes it whenever it
comes to the front (`MainWindow._take_hands_to_guide`), and never from somebody typing; a test
that gave it the focus by hand had passed. Read aloud (`ui/readaloud.py`) says a step in the window's
language with the computer's own voice, through Qt, and says nothing where there is no voice for
that language. What is said is not what is written: a hole is spelt, a resistor is its ohms and
its bands, and heights, joints and what every bare wire is warned of are left on the screen. A
part's own notes are read, and before what to do: without them the voice had a module soldered
where its sockets go. It starts off every time, since
a guide that opened talking would be a fright, and it stops when another view comes in front:
a dock behind another is not hidden, so the widget's own `hideEvent` never came.

**A board is designed from a board somebody can buy** (`ui/designer.py`, Board ▸ Design the
Board…, and Properties' Change… on the board). Three columns, chosen from two rendered
candidates: the families on the left -- parts' catalogue (`boardfamily.FAMILIES`) and the
user's own, kept in the settings under `boardFamilies/user` as the board colour is -- the
board in the middle, drawn by the board view itself as each field changes and at the size
the preview has (a picture wider than its label is cut at both sides, and the border went
with it), and every setting on the right at once. A catalogue family is said by its id
through the UI catalogue, a user's by the name they gave it; every vocabulary is in words,
and a mask or finish the family does not say is "as the material is sold", never green.
The printed words show as they read on the size shown, the template on hover.
`family_problem` is the one refusal, said under the field it names, and it holds Use This
Board, which is one `board.applyPreset`: the grid, its edge pads and its corner holes, one
undo step, refused in words when a part already down would be stranded.

A breadboard is a family like any other, and shows only what it is asked: a solderless one
its size (by its points, biggest first, never "your own size") and its channel by what
straddles it, with a flex body's narrow part; a solderable one its size, its border, its
corner holes and its colour. Its grid, pads and drill are the kind's, so those sections are
not on show at all -- a greyed row still has to be read past. A channel too wide for the
mini leaves the mini out of the sizes rather than refusing the full size on screen; when no
size can be made, all are kept, so `family_problem` says why under the field that did it.

**Board Setup retired into the designer: one place a board is chosen.** Every door that
opened it -- the Board menu, the board's right-click, the Board step's Other Board, Change…
on the board in Properties -- opens the designer, which OPENS ON THE BOARD THAT IS OPEN:
the catalogue family and size that make it exactly (`board_for` equal to the board, its
edge connector and its holes), or else the board itself, first in the list as "This board"
(`designer.this_board`). That family says the board's grid, pads, material, legend --
the board's own numbering included, as Board Setup's Advanced asked it -- and its strips and
corner holes when they are exactly a family's; what no family says (a connector or a hole
added by hand, a legend round all four edges, the original's "plain" type) is kept as it is
beside whatever it is changed to (`_design_of`). So Use This Board on it unchanged changes
nothing, and `on_design_board` dispatches nothing then: no undo step, no dirty title. The
tests pin it on every example and golden board, and Board Setup's own tests moved over --
the legend's, the breadboards' and the window's -- with one that names, for each of Board
Setup's fields, the designer's row it became and a board that row is shown on.

**Board Features retired into Properties: the designer is which board, Properties is what
this board has** (`ui/boardfeatures.py`). The board's editor lists its mounting holes and
edge connectors, each with Remove, and adds corner holes (diameter, inset) and an edge
connector (edge, first hole, fingers) -- behind ONE line, closed by default, that says how
many ("4 mounting holes · 2 edge connectors"): open, it was the whole panel with nothing
selected, every user's first view of Properties and the README's front picture. Board >
Board Features... and a hole or a connector chosen on the board open it, and open or closed
is remembered (`FEATURES_OPEN_KEY`). The height limit and the body clearance were already
its fields. Each button is one command, dispatched as pressed, as the dialog's were -- one
undo step each, the board redrawn beside it -- and what a board cannot take is not offered
(no bore through a solderless breadboard, no fingers on either kind). A hole or a connector
is chosen on the board too, and is then its own editor under the selection kinds
`mounting-hole` and `edge-connector`, whose fields change it in place: a hole's address,
offset, bore and screw head, a connector's edge, first hole and fingers. Each is ONE
`mounting-hole.update` / `edge-connector.update`, and those are checked by the add
command's own `apply` on the feature as it would be, with the old one out of the way -- so
an update is refused for exactly what an add would be, in the same words, and keeps its id
and its place in the list. The MCP server's tools are bound one by one (`mcp/server.py`),
not derived from the bus, so the commands reach an agent as `update_board_feature`,
`remove_board_feature`'s pair. A connector is chosen by its
FINGERS (`EdgeConnectorItem.shape`): its bounding rectangle is the whole board, and chosen
by that, every click on the board would have chosen it. Board ▸ Board Features… stays, and
shows the board's editor with its holes and connectors in view.

**Play lowers each part into its holes, and moves actors without rebuilding them**
(`ui/arrival.py`). A step forward -- by Play or by hand -- that fits a PART draws the step once
with `populate_renderer(arriving=[...])`, which reports the part's solids and leaves its
solder fillets out (`build_joints(unsoldered=)`: a fillet under a part still in the air says
the joint was made), then sets those actors 15 mm above the board at their lowest point and
eases them down over 700 ms by the wall clock, not a frame count, so a slow frame makes a
choppy drop and never a long one. Nothing is constructed per frame, which is why a 40-step
board costs what a 4-step one does (a frame is 4-15 ms on software GL). Landing draws the
step again, once, as an ordinary step, so the picture a drop ends on is the ordinary one and
cannot drift from it. Only a forward step arrives: a drag of the slider, Step back, an edit
and the exploded view draw the step as it is, and every one of them (and every new step, and
Pause) finishes a drop still running -- the new input wins. While playing, a part with a drop
is followed by `MainWindow.ARRIVAL_HOLD_MS` (200 ms) and a step without one by the old
`ASSEMBLY_FRAME_MS`, through the one-shot `_assembly_timer`, which the animation's `finished`
signal restarts.

A step that fits a CONDUCTOR is laid from its first hole to its last the same way, but this
one is rebuilt per frame -- its own solids only, a tube through a few points, about a
millisecond -- because a line growing along a path has no cheaper form than the line:
`build_conductor(reveal=)` draws the first part of it by length (`_laid_part` keeps the
whole line's point indices, which is what `_trace_swell` reads the phase of a run's joints
from), with the first joint but not the far end's joint or core, and at 1 it is the
ordinary drawing. `populate_renderer(drawing=[DrawOn])` hands the animation the builder and
the whole drawing it added, which `ArrivalAnimation.start_drawing` takes out and lays again;
the time is 30 ms a millimetre, between 350 and 900 ms, so a two-hole link is a flick and a
long wire is not a crawl. The spine of a wired trace appears when it is done.

## The words, the first start and help tell one story

A newcomer met the window's jargon before anything else -- Trace, Spine, Bare, Ratsnest,
ERC / DRC / LVS -- and had no clear place to start: a welcome dialog over a full editor
offered four doors that looked the same, the order of the work was told three ways (the
dialog's step line, the step bar, the empty board's paragraph), and F1 opened a list of
shortcuts. The redesign of 2026-10-28 made the step bar the one narrator and gave every
other surface its words.

**One number format, the engine's** (`use_one_number_format`, the first thing a window
does). A spin box writes numbers the way the machine's locale does, and the rest of the
window is the engine's text -- DRC, the guide, a measured distance -- which the goldens hold
byte for byte with a decimal point. On a Turkish Windows they met in one dialog as "2,28 mm"
over "0.64 mm", in either language. The engine's text cannot change, so the boxes follow it.

One exception: in a Turkish finding sentence, volts and amperes are shown with a comma ("4,5 V"),
because the fixed words of those sentences already say "3,3 V" (`_VOLTS_AND_AMPS` in
`ui/engine_text.py`, done as the window translates the finding). Millimetres, the build guide,
measured distances, spin boxes, meters and tables keep the point.

- **One word for each thing, said the way a beginner reads it.** Autoroute is Auto-wire,
  Auto-place Rearrange, Spine a reinforced solder trace, Ratsnest Missing Connections, the
  findings panel Problems with three groups -- Circuit check (ERC), Board check (DRC),
  Matches circuit (LVS) -- and a footprint a package; the sheet's Wire tool is Connect,
  because it is the board's Connect and "wire" now means copper. The domain words that ARE
  the product stay (solder trace, jumper, bare and insulated wire, strip, pad): a plainer
  word would lie, since the app rests on their difference. An acronym never stands alone on
  a button; it follows the plain name. Turkish routing is **kablolama** ("yönlendirme" was
  "routing" calqued, and reads as "steering"), and `test_the_turkish_interface_has_one_word_
  for_each_thing` refuses "yönlendir" anywhere in the catalogue.
- **Renamed where it is shown, never in the engine.** The plain names live in the UI
  catalogue and in `_rule_title` / `_erc_title` / `_lvs_title`; DRC, ERC and LVS messages,
  rule ids, conductor-kind ids and MCP tool names are unchanged, because the differential
  proof compares the messages byte for byte and agents read the ids. The build guide is the
  engine's own output, so its words did change ("reinforced solder trace" through
  `guide.CONDUCTOR_WORDS`, "reinforcing wire" for the spine) with the guide golden
  re-blessed for exactly those words.
- **Turkish addresses the builder as "siz"; a command's NAME keeps the bare form.** The
  catalogue had 81 entries in "sen" and 37 in "siz", sometimes on one screen. Sentences --
  hints, tooltips, status lines, findings' advice, the guide's instructions, Home -- are
  "siz"; a menu item, a button and the Undo menu's label of what a command did keep the
  bare imperative Windows Turkish uses ("Kaydet", "Otomatik Kablola"). The trap found by
  reading every converted line: "lehimle" and "işaretle" are sometimes "with solder" and
  "with a mark", and "tel çıkar" is "wire comes out" -- not orders.
- **Every translated string has its Turkish, or is named as the same in both.**
  `test_every_translated_string_has_a_turkish_entry` replaced a 0.97 coverage floor that
  could not see a single missing string at 1082 of 1085: the findings panel's ERC row was
  English in every Turkish window. `SAME_IN_BOTH` names the exceptions (Net, Jumper).
  A count is said with `i18n.counted`, which picks one of two catalogued forms: "3 part(s)"
  read like a machine, and Turkish's two entries are one wording, since it takes the
  singular after a number. Chinese has no singular, so both of its entries say the counted
  noun between the number and the noun's name (`"{count} 个元件"`).
- **Chinese is a peer catalogue, not a copy of the Turkish one.** `ui/i18n_zh.py` and
  `phrasebook_zh.py` hold the Simplified Chinese, keyed by the same English strings (and
  the same guide templates) as the Turkish, so the Turkish can be rewritten without
  touching it. `CATALOGUES` and the tests loop every language: each has its own stale-key
  check, its own coverage check with its own `SAME_IN_BOTH` list (Chinese borrows many
  technical words but still keeps the entry, so the catalogue scan sees the term), and its
  own same-as-key list (only "3D" and "LED" -- any other entry equal to its English key is
  an unfinished translation). Accelerators are compared on the letter, not its case
  (`文件(&F)`), because Qt's `&` marks the key and the label above shows the capital. The
  guide's `language`
  argument takes `zh`, the page and JSON export are tagged `zh`, and a test builds the
  NE555 example in Chinese and asks for a Chinese character in the page, so a catalogue
  that stopped being reached fails rather than passing silently.
- **Home replaces the dialog, and imports nothing from the window** (`ui/home.py`). A
  sidebar holds the doors and the places beside a page that scrolls. One primary door --
  "Draw Your First Circuit" on a first start, "New Circuit" after -- with Open… under it and
  KiCad as a link. The places, Home, Recent and Examples, scroll to their sections and Tour
  starts the tour; the one lit is the last section whose top has reached the page's, with
  Home lit at the very top and the last section at the very bottom, where no top can reach.
  A place is there only when its section is: Recent with no boards, Examples with none and
  Tour without the walkthrough example are hidden. The board opened last stands in a banner
  with its picture, its six steps and what comes next, and Continue opens it -- so does
  Enter on no button, since a push button outside a dialog lets Enter go by; the others are
  one row of cards, Show All for the rest. The examples are cards with plain titles
  (`home.example_title`) and pictures drawn by `boardpreview.render_board` -- or the sheet,
  for the example with nothing placed. Home says what was asked through
  signals; the window opens the file and leaves Home. It is a PAGE of the window, not a window of its own: the
  central widget is a stack (the every-view-closed hint, and Home), and `show_home` hides
  every dock, the header and the status bar after photographing the layout with
  `saveState`, which `leave_home` puts back -- and which a close while Home shows saves
  instead of a window of nothing. `offer_home` runs before the first `show()`, so the
  opening proportions wait for `leave_home` (`_sizes_after_home`); and `leave_home` keeps
  whichever view was in front, where the start's `_keep_3d_behind` would have raised the
  board over it.
- **One frame for a first start and a return.** Where a returning user's banner stands, a
  first start has a banner with what the app does and the tour, so Home does not change
  shape the day somebody saves a board. Every picture -- an example's card, a recent
  board's, the banner's -- is one 16:10 `FramedPicture` on a backdrop washed `TINT` (16%)
  toward the picture's own mean colour, the sheet's paper for a sheet. The sidebar is
  248 px, and 200 below a 1500 px window, so four cards stay abreast at 1366; the column
  stops at 1360 px and centres on a wider screen. Tab goes sidebar, update card, Continue,
  boards, examples -- set with `setTabOrder`, not left to the order the widgets were made
  in.
- **Nothing on Home is worked out before its first frame** (`Home.after_first_frame`). A
  zero timer set before the window is shown runs BEFORE the first frame, not after it --
  measured, not assumed: the last board's checks (`main.file_facts`) held 52-72 ms of the
  first paint on the relay examples that way. So the callbacks wait for the page's first
  Paint event and are queued only then; the window's last-board work and Home's chain of
  pictures, one per turn of the event loop, both go through it, and seven boards never hold
  back the first frame. The examples' own read is still a zero timer, a known follow-up.
  `test_a_callback_after_the_first_frame_waits_for_it` pins the order.
- **The page is a blueprint, and no image file.** A tile made in code -- a minor line every
  8 px, a major one every 40, washed `GRID_WASH` (5%) from the app's background toward the
  accent and the minor lines about half that -- once per theme and pixel ratio, drawn in
  device pixels so a line is a whole number of them at every scale and never a blur. It is
  the page widget's brush, so it scrolls with what is on it and the scroll can still blit.
  `test_the_page_is_a_blueprint_in_the_accent_made_once`.
- **An empty panel says what will be there and how it gets there** (`ui/emptystate.py`):
  a title, at most two lines, at most one button, dim links for the other doors. The button
  is the step that fills the panel under the next button's own name. `EmptyOverlay.over_view`
  follows a list's model, so no panel remembers to say it is empty; the guide shows nothing
  for a board with nothing placed, where it used to list an empty board's closing checks.
- **Help is one text behind three doors** (`ui/helpcards.py`): F1 shows a card for what is
  under the pointer, Shift+F1 is Qt's What's This -- the same string, because the card IS
  the widget's `whatsThis` -- and Help ▸ Glossary lists the words, searchable. The texts are
  hung on docks by object name and on tools by name, so the module never imports the window,
  and `test_every_card_is_hung_on_something_the_window_has` fails on a card for a panel or
  a tool that is gone. The shortcuts card moved from F1 to Ctrl+/.
- **The tour is five presses of the next button, read off the window** (`ui/tour.py`). It
  opens the example that is drawn and not built and shows one sentence per stop. Which stop
  is decided by what the next button would do now and whether the guide is open
  (`tour.stop_for`), never by counting presses, so a step done from a menu or undone lands
  on the sentence that is true. Its overlay is transparent to the mouse -- the lit button is
  the real one and a part can still be dragged -- and it never presses anything itself.
  Offered on Home and in Help, never automatic (Sinan's decision). On the shell the Build Guide is a
  tab and Problems a drawer folded to its bar, so the last stop is `is_showing(dock_guide)`
  and the checks' stop opens the drawer it rings, through the tour's `on_stop`.

**A failure is said in a sentence** (`ui/loadproblem.py`). It turns a `DeserializeErr`, a
refused import or an `OSError` into what is wrong and what to do, in the window's language.
The engine's own English stays as it is, for MCP and `--headless`.

## The window is panels all the way down

**The board is a dock widget and so is the schematic**, exactly like the 3D view and the
build guide. Everything else in the window could be moved, floated, stacked or closed; the
two views this application exists for were the one pair nailed down — a central widget with
a `QTabWidget` beside it — so "board left, sheet right" was not something a user could ask
for, and wanting both at once meant a second top-level window (`_DetachedSheet`) built by a
button and handed back on close. All of that is what a `QDockWidget` already is, and none
of it could be undone by dragging.

The opening arrangement is one sidebar on the left -- the library, the design's parts and
its nets as three tabs -- and **the four views as tabs over the canvas** -- board, sheet, 3D, guide, every one open, the board in front -- with DRC under
them. Open costs nothing behind a tab: a view fills itself only when it comes in front, and
the 3D view builds nothing until then. They stood side by side from version 6 to 8, and a
second view open cost the board half its width; they were tabs once before that, and were
dropped because the tab bar was the dock area's own, at the bottom, and a shut view had no
tab at all -- both fixed now (`setTabPosition(..., North)`, and every view open from the
first start). Side by side is still a drag of a tab, and a row of views still shares itself
out (`_on_view_opened`, two turns of the event loop later — one turn on, the row is not laid
out yet and the widths come out uneven).

Eight things follow, and each has a test:

- **The central widget is capped to nothing** (`_sync_central_hint`, `UNCAPPED`). QMainWindow
  surrounds a central widget with dock areas, so for the panels to have the whole window
  there must be nothing in the middle; a maximum of `(0, 0)` is the only way to say that.
  The cap comes off when every view panel is shut, and what shows then is the one screen in
  this application that would otherwise say nothing at all.
- **Every split comes before every tabify** in `_arrange_docks`. Qt's `splitDockWidget`,
  handed a dock that is already in a tab group, adds the second one to that GROUP instead of
  splitting — so the DRC panel asked for underneath the board arrived as a third tab behind
  it: present, checked and invisible.
- **DRC opens under the board, not across the bottom of the window.** A window with no
  central widget hands every leftover pixel of HEIGHT to the bottom dock area, and no
  `resizeDocks`, size hint or size policy takes it back: a findings list with four rows in
  it opened 556 px tall and squeezed the board into 302.
  It opens FOLDED, as the Problems drawer (`ui/problems.py`, `set_problems_open`): its
  title bar is the bar with the count, and folded it is capped to that bar's height, which
  is what gives the views every other pixel of the column. The bar must report its height
  in `sizeHint`, not only as a fixed height: a dock sizes its title bar from the hint, and
  the drawer folded to the 19 px its labels asked for and cut the bar off.
  **Its badge counts what is wrong, and only that.** What is work left -- a pin not wired
  yet, while there is wiring to do -- is counted beside it ("3 to wire"), and so is what the
  build guide turns into a check at the bench ("1 to check at the bench"): an R5' gap the
  router accepted knowingly, which the guide probes right after its trace. Which findings
  those are is ONE predicate, `guide.is_bench_check`, read by the guide's
  `_risks_by_conductor` and by the window's bar, list and Check step alike, and a test holds
  it to the guide's own isolation checks on every board in the repository, both ways. A
  shipped example, ne555-astable, opened on an orange "Problems 1" over a gap its guide
  checks. The drawer still lists them, in a group of their own with the same go-to. The
  board says the same by the same predicate: a bench check's rings (`view2d.BENCH_RING`) are
  in the drawer's dim colour and under the parts, over the copper they are about, and come
  up over the parts in red only while the finding is picked or its row is under the pointer
  (`BoardScene.set_focused_holes`). Drawn red over everything, ne555-astable's two sat under
  LED1's dome and read as an "8"; `tests/test_bench_rings.py` holds the dome clear, on
  that board as it shipped up to 0.25 (`tests/board_fixtures/`), since the example has wired
  with no gap to check since its 555's RESET was tied to VCC.
  **What the badge counts is marked on the board too** (`ui/findingmarks.py`, View > Show >
  Show Problem Marks). An error drew its part's outline red and a warning drew nothing, so a
  board with three warnings looked finished. `MainWindow._finding_marks` takes the board
  check's findings by the badge's own rules -- no work left, no bench check, and no
  `solder-trace-proximity`, which has its rings -- and makes ONE mark to a part or a hole,
  saying all of them. It is drawn in pixels on a corner of the body, and just off the body only
  where a name or the part's own holes would be covered, since a mark standing apart is read as
  its neighbour's. The window gives the marks to its own scene, so a print, a picture and the
  guide's drawings have none; no shipped example has one, and a test says so.
- **`_apply_default_sizes` caps and lets go**, from `showEvent` and through two turns of the
  event loop, because `resizeDocks` does nothing useful here — it divides the room the
  window HAS, and a window that is not on screen yet has none. A maximum is honoured at any
  moment; the splitters move to it; and the arrangement is photographed with `saveState`
  and put back afterwards, because a dock that is the only thing in its area springs
  straight back when the cap comes off.
- **A view panel that OPENS as a strip is given room** (`_make_room`, on `visibilityChanged`),
  for a panel shut at start that the opening proportions never reached, narrower than
  `PANEL_OPEN_MIN_WIDTH`. With `resizeDocks` this time, not cap-and-let-go: the window is on
  screen by then, which is what that call needs, and it ASKS the neighbours for room. A
  panel held at a width they could not make room for is a width the window grows to — the
  guide held at 460 px beside three views side by side pushed a 1600 px window to 2110.
  A tabbed or floating panel is left alone.
- **A tabbed panel drops its own title bar** (`_sync_dock_titlebars`). Qt draws both the tab
  bar for the group and the current dock's title under it — the same word twice, on two
  rows, above a view that wanted the height. Dragging the tab moves the panel and
  View ▸ Panels closes it, so nothing is lost; the title bar comes back the moment the
  panel is pulled out beside another and is the only handle it has.
- **Ctrl+1–4 bring a view FORWARD and never put it away** (`act_show_board` and its three
  siblings), and so does a view's tab. Opening and shutting a view is the docks' own
  toggleViewActions, under View ▸ Panels. They were the toolbar's view buttons, lit while a
  panel was open -- honest only while the views stood side by side: stacked, open was not
  in front, both Board and Schematic were lit, and pressing Board to reach the board closed
  it. Which view of a group is in front is tracked per group (`_note_in_front`, below).
- **`WINDOW_STATE_VERSION` is bumped when a dock is added or removed**, or when the opening
  layout moves a view somewhere else. `restoreState` puts back the docks it knows and leaves
  the ones it has never heard of wherever the constructor put them, which landed the board
  and the sheet off the side of the window for anybody with a saved layout; and a saved
  layout keeps an old arrangement for everybody who ever closed the window, which is why
  the 3D view joining the board's group was version 5. Refusing the old state costs one
  person one rearranged window, once.

**`schematic_is_showing` needs `_in_front`, which a tab widget answered for free.** The
panel fills itself only while it is in front of somebody, the same rule the 3D panel and the
build guide follow — and a dock stacked BEHIND another is not `isHidden`, so that test alone
would have the sheet rebuilding itself behind the board. Measuring it (`visibleRegion`) is
not an option either: it reads "behind" for every panel in a window nobody has shown, which
is every window in the test suite. So `_on_view_dock_visibility` records what Qt says came
forward, and that is the answer. `board_is_showing` asks the same thing about the
board.

**It is kept PER TAB GROUP** (`_note_in_front`): a panel brought forward puts only its own
group-mates behind. It was one variable, "the panel raised last", in a window with two
groups — then board with sheet, 3D with guide — so pressing 3D or Build Guide made the board
read as behind while it sat in front: its tools left the bar and a sheet stopped redrawing,
until somebody clicked the tab already showing. Qt counts a panel into a tab group only once
the window is on screen, so a test about the groups shows its window. Anything that brings a view panel forward goes
through `_raise_view`, because `raise_()` on a window not on screen sends Qt no notice at
all — floating the sheet and docking it back lost it exactly that way.

The update strip is a dock too, in the top area, with no title bar and no features
(`_build_update_strip`). It was a band inside the central widget, which is where the board
used to be. It is **not** a `QToolBar`, which was the first attempt and is worth writing
down: a toolbar lays its own widgets out, and one with no geometry yet — a window that has
not been shown, which is every window in the test suite — decides the strip does not fit and
HIDES it, in the middle of the call that was putting it up. `UpdateBar.visibilityChanged`
exists for the strip to follow, and it is emitted from `setVisible` rather than `showEvent`
because Qt sends no show event to a widget whose parent is hidden.

**A panel inherits its minimum width from whatever is in it.** The sheet's nine push buttons
in a row gave its panel a minimum of 1362 px, so the window could not be made narrower than
the row and nothing in the layout could be resized at all. They became a `QToolBar` for
that, and now float over the sheet (`_build_sheet_tools`, in "The window walks through six
steps"), children of its view and in no layout, so they ask the panel for no width at all.

**The panel is a tool group, and select is IN it.** `viewsch.SheetTool` is one of
select / wire / label / text / line / rectangle / circle, exactly one armed, `Escape` always
back to the pointer — an editor whose "no tool" state is unreachable is an editor you get
stuck in. **Panning moved to the middle button in every tool**, and that is what makes tools
possible at all: it used to be a left drag on empty sheet, so arming the wire tool had to
turn panning off, and with more than two tools that trade stops working — a rubber band, a
rectangle and a wire all want the left button on empty sheet. A laptop has no middle
button, so **Space held turns the left one into the hand** on both canvases, and the wheel
is read by one rule for both (`ui/canvasinput.wheel_intent`). **A trackpad is recognised
only by what only a trackpad sends**, pixel deltas or a scroll phase, and pans; every wheel
zooms by however far it turned; Ctrl zooms either. The first version also called any delta
short of a whole notch a trackpad, which is what a Windows touchpad sends -- and what a
smooth or free-spin mouse wheel sends, so one mouse zoomed and another panned. On Windows a
touchpad's scrolling arrives as `WM_MOUSEWHEEL` and Qt hands it on with a null pixel delta,
no phase and no device of its own (read in Qt 6.10's `qwindowspointerhandler.cpp`, not
measured on hardware), so nothing there tells the two apart: **Settings ▸ Mouse Wheel ▸
Scrolls** (`session/wheelScrolls`) is the way out, panning every wheel with Ctrl zooming.

**Nothing is committed until the button comes up.** The dragged symbols, the wire following
the pointer and the shape being pulled out are all painted by `SheetItem._ghost` as pictures
of an edit that has not happened, which is what lets Escape and a drag off the sheet both
mean "never mind" without a command having to be undone. Escape is a window shortcut, so it
reaches the sheet (and the board, whose drag is put back by a rebuild,
`BoardScene.cancel_drag`) only because each view accepts the `ShortcutOverride` for it
while a gesture is in flight, and only then: the shortcut fires first otherwise, and for
a long time it did, so the drag landed wherever it was let go.

`viewsch` paints the grid in `drawBackground` at `schematic.GRID_MM`, not as items: a line
per square on a 460 mm sheet is nine thousand things to hold, transform and hit-test for
something nothing will ever click. The minor grid gives up before the major one does, so
zooming out reads instead of greying over.

**ONE GESTURE, TWO DESTINATIONS, decided by where the pointer goes.** Dragging a symbol
inside the sheet moves it; the moment the pointer leaves the panel the in-sheet move becomes
a Qt drag (`_start_board_drag`), which is what lands it on a hole when it is dropped on the
board. Anything else would mean two ways to pick a symbol up. `view2d.PART_MIME` is the
format the drag carries, the board is the drop target (`BoardView.partDropped`), and the
WINDOW decides which command it is — `part.place` for a part in the design, `component.move` for one already down, the same
split `on_schematic_remove` makes. The constant lives in `view2d` because that is the side
that receives it and already owns the vocabulary a drop lands in (`screen_to_hole`), and
because the import goes the way that does not make a cycle. With the two views as panels
a drag can simply cross from one to the other when they sit side by side; stacked, the dock
area's tab bar is the thing to drag over.

**On the board, a press picks up what it is on, copper as well as parts**
(`BoardScene.copper_grab_at`). Copper used to have to be clicked first, and then only its
ends moved, by squares a third of a pad wide, while a part moved the moment it was pressed:
half of what the eye reads on a board would not move under the hand. Now, in the Select
tool, an END within a pad's reach comes first -- a part's pin on the same pad included,
since the end is soldered there; the part is moved by its body -- then a wire's or a
jumper's CORNER, then a straight stretch, which SLIDES sideways (`slid_path`): its
neighbours stretch to meet it and a leg is put in from an end where needed, so the ends
never leave their pads. A segment, not a hole, is what is pressed in the middle of copper,
because moving one hole of a run would tear it. Every one of them is the handle drag that
was already there -- one `conductor.setPath`, checked by `drawcheck` as it moves, Esc puts it
back -- and a press let go where it went down still selects, so click-to-select and the
pick cycle over stacked copper are unchanged. The cursor is asked the same question
(`grab_cursor`) by the part and by the copper under the pointer, so what it promises is what
the press does: a cross for a point, a two-headed arrow for a stretch, four ways for a part.
Pinned by `test_on_a_dense_board_a_copper_end_on_a_pin_moves_and_the_part_moves_by_its_body`.

**A right-click on the sheet edits the CIRCUIT, because the drawing has nothing to edit.**
`MainWindow.sheet_menu` builds one of three menus from what is under the pointer — a symbol
is a part, a wire is a net, bare sheet is the sheet — and returns it rather than showing it,
so a test can read what a right-click would offer (`exec` in a headless run waits for a
click that never comes). It is the same division `board_menu` draws: the view reports a
position and the window owns the actions.

Three things about it are load-bearing:

- **A pin is asked for before the symbol it is on.** Not merely because it is the smaller
  target: a pin sits ON the edge of its symbol's box with its wire running away from it, so
  a click aimed at one misses the symbol and lands on the WIRE — which would offer to delete
  the net when what was clicked was one pin of it. The pin's entry then sits on TOP of the
  symbol's list rather than in a fourth menu, since a pin is always on a symbol.
- **Every entry is a command that already existed, reached from the thing it is about.**
  Renaming a net meant finding it in a tree of twenty names; here it is the wire you can see
  is wrong. The one exception is taking a single pin off a net, which has no other door on
  the sheet at all and is exactly what you ask for while looking at the pin. `Net Class` is
  not a label either: ground and power are drawn as rail glyphs and kept out of the layering
  graph, so that entry changes the drawing and the placement, not just what DRC says. Its
  three classes come from `inspector.NET_CLASSES` — one table, two consumers, pinned by a
  test — and the submenu is built with its parent rather than through `addMenu(title)`,
  which hands back a menu nothing holds and is collected out from under the entry that shows
  it.
- **The menu acts on what it was opened over**, selecting it first the way `board_menu`
  does. Remove reads the panel's own reference, so a menu that left it pointing at the last
  thing clicked would delete something else entirely.

`Duplicate` copies what a part IS and not what it is wired to — the same call
`ui/clipboard.py` makes about a pasted block's net claim — and a duplicate of a placed part
lands in the DESIGN, because the copy has no position and nothing there is entitled to guess
one.

Clicking cross-probes: a symbol selects that part on the board, a wire selects its net in
the Nets dock (which is what already lights it on the board). Routed through that one
panel deliberately, so three views cannot disagree about what is selected. **Joining two
pins is `view2d.join_pins`, shared with the board's connect tool** — the board joins pads
and the sheet joins symbol pins, and the two must not disagree about the three cases that
are not "make a net": one pin already on a rail, both on the same net, both on different
nets (refused, because merging two nets is a decision about the circuit).

**Each panel is a card on the gutter, and the card is a property, not a frame.** Picked from
three rendered candidates ("Kartlar"). `theme.card(dock)` sets the dock's margins and
marks its widget `card`, which the one stylesheet draws as a rounded surface. The first
prototype wrapped each panel in two frames, and every caller that reads `dock.widget()`
(the guide's stand-in swap among them) would then have held the wrapper. A dock whose
widget is replaced is carded again after the swap. The gutter is `QMainWindow::separator` at
`CARD_GUTTER` px, and at that width Qt draws and drags the separator itself rather than
making the `qt_qmainwindow_extended_splitter` handle widgets it makes for a hairline. That
is why `test_no_dock_separator_is_left_lying_over_the_problems_list` now asserts there are
no such widgets rather than that both kinds exist.

**The cards of the three columns start on one line.** The left and the middle one have a row of
tabs over them; Properties has its name there, as the dock's title bar
(`properties.PropertiesCaption`), and `_LevelCaption` gives that the height the others' tabs
have, which comes from the font and the screen's scale and so is asked, not written down.

**What is in front is asked again once Qt has laid the panels out**
(`MainWindow._say_what_is_in_front`). While it does, a panel stacked behind the board has no
tab group and reads as standing beside it, and the 3D panel announces itself in that moment:
a start opened with Split 2D + 3D lit over the board alone and "Export the Guide" as the next
step, with no guide in front.

**A window made bigger gives the room to the views** (`ui/main.py`, `_SideWidths`). Qt
shares a window's growth between its docks in proportion, so a window maximised from 1100 px
to 1920 gave the parts list most of the new width and the board very little. The side
panels' widths are noted while the window is not being resized, and on a resize
`resizeDocks` is given **the whole row**, side panels and views: giving it the side panels
alone did nothing. The layout is applied in the same turn. `tests/test_side_widths.py`
pins it.

## The MCP server is behaviour in one file, protocol in the other

`mcp/session.py` holds every tool's actual behaviour; `mcp/server.py` only binds names,
docstrings and transport. So the tools are tested by calling them — no client, no stdio,
no event loop. Put logic in `session.py`; a test that needs a live session is testing the
transport, and the interesting failures are never there.

**The stdout trap (PLAN.md §9.1): on stdio, stdout IS the protocol.** One stray `print`
corrupts the stream and the client reports something baffling and unrelated. Nothing
under `perfboard_studio.mcp` may print; logging is configured to stderr before anything else,
and the render tools import Qt and VTK *lazily inside the tool* rather than at module
scope — those imports are the real risk, since the engine itself has no prints.

Every result crossing this boundary is plain JSON-able data, and every hole is given as
its **address** (`"C7"`), the same language DRC and the guide speak. A refused command
returns `{"ok": false, "code": ..., "message": ...}` rather than raising, matching
`CommandBus.dispatch`'s contract — an agent must be able to try something and be told no.

**The defence against the tool count is a rule, not the ceiling, and the rule is now
measured.** PLAN.md §13 ties every tool to a group and a reason in `docs/MCP.md`. Nothing
checked that, so it slipped: `reroute` was registered and undocumented, and the count read
forty-four in the document and fifty in the plan while the server had fifty — three
numbers in three files.
`test_mcp.py::test_every_tool_is_named_in_the_documentation_and_nothing_else_is` reads the
table and both prose counts, in both directions: an undocumented tool is one nobody argued
for, and a documented one that no longer exists sends an agent after something that is not
there. Adding a tool therefore means adding its row and its paragraph, and bumping the
count in `docs/MCP.md` and PLAN.md §13.

## Stripboard is the board where the copper is subtracted

`board.type` is `pad-per-hole` or `stripboard`, and it is not a display setting. On
stripboard whole rows arrive already joined, so **`connectivity.py` has a fourth rule**
beside its three: on that board type the BOARD joins the holes along an uncut run, and
nobody soldered those connections. Only holes something is soldered into take part — a
strip physically joins all thirty holes in its row, and registering the rest would put
every empty pad into a net, which is what the module's own docstring says not to do.
**What ends in a hole is on its strip from either side**: a link fitted over the component
side goes down through its hole and is soldered to the copper, as a lead is. Only the
copper side used to count, so a link ending in a free hole joined nothing. LVS called
that ordinary way of linking two strips an open, and could not see a short such a link
made (`test_lvs_sees_the_short_a_free_hole_link_makes`). The same holds at a pad on any
board (connectivity's pass 2b): a jumper's end passes through the hole and is soldered
underneath exactly like a lead, so it joins its hole's two sides as a pin does. The
TypeScript engine joined them only through a pin, which is recorded as
`JOINED_BEYOND_TYPESCRIPT` in `tests/test_connectivity.py`.

`stripboard.py` owns the geometry, and one decision governs it: **a cut destroys the
copper AT a hole** (`TrackCut.at`), because that is how a track is broken — a drill turned
by hand, which takes the pad with it. A pin left in a cut hole is soldered to nothing,
which is DRC's `cut-track-conflict`, the twin of `mounting-hole-conflict`. **A screw hole
cuts a track too, when its bore is wider than the track** (`stripboard._bored`): an M3 hole on
a strip leaves two strips nobody cut. The bore used to take the pad and leave the strip
joined, so LVS passed a board that is open on the bench. Everything that asks goes through
`segment_of`, so the ratsnest, both planners, the views and the Gerber see the two pieces; a
solderable breadboard's clips and rails part the same way, and breadroute bridges a rail over
the hole (`breadroute._BrokenRails`).

`striproute.py` is that board's router and it subtracts before it adds: cuts first, then
links over the COMPONENT side — the solder side is one sheet of parallel copper, and a
wire laid across it there shorts every strip it crosses. **A link goes into a free hole
of each strip**, chosen by length plus `UNDER_BODY_COST` for every part it would run
under: the one search breadroute jumpers a clip by, which lives here because breadroute
is above this module. Linked pin to pin, as it first was, 103 of 128 links on the
examples made into stripboard ran under a part and every end shared a hole with a
lead; a strip with no free hole left is still linked at a pin, unless a seated body covers
the joint there, and then the island is left unlinked and named (`strip-full`): a link drawn
where no iron reaches made the board look finished. A hole whose copper a bore or a finger
took is never an end (`striproute.taken_holes`, which breadroute asks too). Both halves commit as one
command (`stripboard.apply`), because separately one Ctrl+Z leaves the board cut apart
with nothing linking it, or linked with nothing cut, which is a short. Pairs it cannot
separate (adjacent pins, no hole between them to drill) are reported, never routed around:
the fix is to move a part, and `placer.py` is what moves parts. It prices exactly those
pairs (`PlacementWeights.strip_conflict`) by exactly this rule — both modules read
`stripboard.MIN_SEPARABLE_GAP`, the same one-fact-two-consumers shape as `heat-proximity`
and the placer. Two more things follow from the board type there and were wrong before:
the alignment term counts **only the strip axis** (a shared column joins nothing on a
horizontal-strip board), and a candidate placement is judged by `plan_stripboard`, never
by `autoroute.py` — ranking a stripboard with the pad-per-hole router scores it on a build
nobody is going to follow.

## A breadboard is stripboard nobody can cut

`board.type == "breadboard"` is a solderless breadboard: spring clips under a block of
plastic, five holes to a clip across each half of a column, a long clip down each power
rail. `breadboard.py` owns the pattern and hangs off `model` alone, because `geometry` asks
it two things — which positions have no hole, and what a hole is called — and so cannot be
asked anything in return.

Four decisions carry it, each with a test in `tests/test_breadboard.py`:

- **The pattern is the board's shape, not a field.** 20 rows is a board with rails, 12 one
  without, the columns are its length; `breadboard.board_problem` refuses anything else, for
  `board.set` and for a file alike. Nothing new is written to a `.perf`, so the format does
  not move. The pattern was READ OFF Fritzing's drawing of the 03MB102 (hole positions and
  rail colours only, recorded in `docs/prior-art.md`), and reproduces the 170, 400 and 830
  tie points the three sizes are sold by. The half-size rails sit 0.37 of a pitch off the
  columns there; a hole here is a grid position, so they are rounded, and the docstring says
  so rather than passing the rounding off as a measurement.
- **A wide channel is more rows, and narrowing it is the one field.** Every pitch the
  channel between e and f is wider than 0.3 inch is one more row (`breadboard.channel_of`:
  20–32 rows with rails, 12–19 without), measured off lhm0's printed ESP32 bodies, so a
  uniform wide board writes nothing new. `Board.narrow_channel_cols` (omitted at 0) keeps
  the ordinary channel for the first columns with their strips moved in, so a strip letter
  is a different row there: ask `strip_letter(board, row, col)` and draw the groove from
  `breadboard.channel_stretches`, never from one column's rows. A narrowing by an odd number
  of pitches (lhm0's 1000 mil flex) puts the real narrow part half a pitch off the grid; the
  lower strip moves in one row more, so it is DRAWN half a pitch high and every clip, name
  and connection is still exact -- the half-size rails' rounding, written down as such.
- **A clip is a segment.** `stripboard.segment_of` answers from `breadboard.clip_of` on a
  breadboard and `cut_between` never offers a cut there, which is how `connectivity`, LVS,
  `striproute` and the placer take a breadboard without a line about plastic. Two pins of
  different nets in one clip are an LVS short, never a DRC finding: the document is fine,
  the circuit is not. Connectivity's board pass takes EITHER side on a breadboard, because
  the clip is inside the hole and grips a jumper pushed in from above (and on stripboard,
  because a link's end is soldered through to its strip).
- **A position with no hole is the third member of `unusable_holes`**
  (`geometry.holeless_positions`): the channel, the strips beside the rails, the column a
  rail skips. DRC calls a pin or a wire end there `no-hole`, and the placer and the router
  already read that set as a wall.
- **Nothing is soldered or drilled.** A mounting hole or an edge connector is refused on a
  breadboard (`commands.refuse_on_breadboard`, and at load); copper that needs solder or the
  underside — a solder trace, a lead bend, bare wire on the solder side — is
  `not-on-breadboard`, an error rather than a refusal, so a board changed to a breadboard
  keeps what it had and lists what no longer fits.

A breadboard hole is named as the board prints it (`breadboard.hole_name`): the ROW letter
and the column number, lower case — `e12` — the other way round from a perfboard address and
never mistakable for one; a rail hole is the rail and the column beside it (`T+12`). DRC,
LVS, the router, the guide and its exports, the MCP server and the window all say it through
`format_hole(c, board)`, and `parse_hole` reads ONLY those names on a breadboard, in either
case: a grid address accepted beside them would make `A1` two different holes.

**`placer.arrange` lays a breadboard out as one is built** (`_arrange_on_breadboard`), not
in the lanes it packs everywhere else. The lanes placed NOTHING on one: the rails, the
strips beside them and the groove cut every lane, and the reserved positions made the
groove a wall no chip could straddle, so every part was crowded in and annealed, and
whether a relay found one of its few legal places depended on the seed. Every pin goes
in a hole off the rails, two pins share a clip only when they are on one net -- so a chip
straddles the groove and a two-leg part lies across columns or puts a leg in its net's
clip -- and a body may stand over the groove. The parts with the fewest legal places go
first (a relay, a module, a wide chip), each where it is nearest what it is wired to, a
shared clip counting as a connection made (`BREADBOARD_SHARED_CLIP_HOLES`), with no gap
between cells (`BREADBOARD_GAP`): the clips keep parts apart electrically. Every example
places every part this way, and `test_every_example_places_fully_on_a_breadboard` holds
Place on the Board and the planner to it at seeds 0-3.

**`breadroute.py` wires one, and it is stripboard's planner with the scissors taken away.**
Its plan is a `striproute.StripboardPlan` with no cuts, committed by the same
`stripboard.apply` (which refuses a cut on a breadboard), so the window, the MCP server and
the placer apply and price it through the code they had; `breadroute.plan_joined_board` is
what every caller asks of a board that joins its own holes. Four rules, each with a test in
`tests/test_breadroute.py`:

- **One lead to a hole.** A jumper reaches a pin by a FREE hole of the clip it shares, never
  the pin's own; a clip with a lead in every hole is `clip-full`. A hole under a part's body
  counts — the jumper goes in first, which is ordinary on a breadboard and the only way to
  reach a clip a trimmer stands over — but it is priced (`UNDER_BODY_COST`) with the parts
  a jumper runs under, by `jumper-under-body`'s own predicate, so it is never chosen while
  an open hole will do. Forbidding it left three of the six examples unwireable.
- **Under a part is priced by what the builder can do there** (`breadroute.under_price`). A
  short flat jumper under a resistor, an LED or a TO-220 standing on its leads is ordinary at
  the bench, and costs `ON_LEADS_UNDER_COST` (10 holes); under a part SEATED on the board
  (`model.SEATED_ARCHETYPES`: a chip, a relay, a header, a terminal block, an electrolytic on
  its base, a pot) the part sits on the wire, and it costs `SEATED_UNDER_COST`, the full 100.
  One price of 100 for every part was the first attempt: a jumper from a pin to its rail went
  round every resistor in its column instead, and landed 28 columns along the rail on
  nano-relay, 21 on arduino-io-shield, and 11 on the 555 in the README, where it was the long
  diagonal across the picture. Measured over every example on an 830 at four seeds and a 400
  where it fits (`tests/test_breadroute.py` holds each example to what was measured):

  | Price under a part | Worst rail jumper | Under a part | Under a SEATED part | LVS |
  | --- | --- | --- | --- | --- |
  | 100 for every part | 28 columns | 231 | 163 | clean |
  | 10 for every part | 8 | 309 | 196 | clean |
  | 5 for every part | 5 | 359 | 215 | clean |
  | 10 on leads, 100 seated | 18 | 282 | 110 | clean |
  | 10 on leads, 1000 seated | 18 | 279 | 106 | clean |

  One cheap price shortened every rail jumper and put a third more of them under chips and
  electrolytics. Pricing by the part keeps the short ones short and cuts the seated count by a
  third; raising the seated price to 1000 removed only 4 of the 110, so those are forced -- no
  other route exists -- and 100 is the price. Nano-relay's 18 columns are jumpers going round
  an electrolytic or a terminal block rather than under it: a straight jumper cannot step
  round a body, and a bent one along the grid that would is the next decision, not this one.
- **Supply comes from the rails.** A ground net takes the − rails and a power net the +
  rails (`RAILS_FOR_CLASS`; one net of a class takes both, two take one each), every island
  of it drops a jumper to its nearer rail, and a pair that ends up carrying a net both top
  and bottom is bridged once, straight across, at an end of the board. A rail somebody
  already wired to a net stays that net's.
- **A rail is for the class its line says** (`breadboard.RAIL_CLASS`, `rail_takes`). A
  signal down the + rail is joined perfectly well and is a board that says + over a signal,
  so a pin of any other net in a rail is `wrong-rail`: a planner problem, a DRC warning, and
  a conflict the placer prices. The first trial put an LED straight across the two bottom
  rails, and LVS called it clean.
- **The placer counts exactly what the planner refuses.** On a breadboard `_Strips` maps
  every hole to its clip (`clips`) and every rail to the nets it takes (`rail_nets`); a
  consecutive pair of declared nets in one clip is a conflict whatever the gap, because
  nothing can be cut (`separable`). `test_the_placer_counts_exactly_what_the_planner_refuses`
  holds the two to one count over random placements — two pins in one hole excluded, as on
  stripboard, because that is a collision with its own term.

`_cheapest` tries jumpers shortest first and stops once a length reaches the best cost: the
length is a lower bound, so the answer is the exhaustive one, and walking every jumper's holes
for the parts it passes under was nearly all of a placement trial on a breadboard.

**In the window a breadboard is plastic, not copper.** `view2d.BreadboardItem` replaces the
pad grid, the strips and the legend: one moulded opening rasterised once and blitted per
hole (`PadGridItem`'s rule, for its reason), the groove a DIP straddles, a line beside each
rail in the ink of the class it is for, and the board's own print -- column numbers every
five and the row letters at both ends, in millimetres, as silkscreen is. Because the board
names its own holes, `legend_is_readable` is true on its face and the grid ruler stands
down. The board designer asks a breadboard only its size and channel; `suggest_boards`
offers no stock perfboard for one, so the Board step goes to the designer. Solder, spine and
bare-wire tools are greyed out on it (`drc.BREADBOARD_CONDUCTOR_KINDS`), and a wire drawn by
hand goes on its top side -- the default bottom is `not-on-breadboard`.

**In 3D and in STEP it is plastic too.** `view3d.build_breadboard` replaces the substrate,
pads, bores, legend and fillets: the top is tiles with a SQUARE opening glyphed at every hole
of the pattern and a solid tile everywhere else, a dark well behind each opening (real
openings, for `build_substrate`'s reason), and the groove, rail lines and print inlaid on top
-- from `boardcolors.BREADBOARD`, the one table both views and the STEP palette read. The
rail signs are bars, because `vtkVectorText` has no minus sign. A lead stops in its clip,
`breadboard.CLIP_DEPTH_MM` below the top, instead of coming through to be trimmed: one depth
for `_WorldBody.lead_bottom_z` and for the STEP export's leads, as `LEAD_TRIM_MM` is one
trim for a soldered board. The STEP plate is drilled only where the pattern has holes.

**The guide builds a breadboard in the same order, with three differences**
(`guide.BREADBOARD_PHASE_TITLES`, `BREADBOARD_PHASE_SUMMARIES`, `BREADBOARD_PHASE_BY_ARCHETYPE`).
Every jumper is phase 1 and comes AHEAD of the flat parts that share the phase: a jumper
lying on the plastic is the lowest thing on the board, and nothing then has to be lifted to
reach a hole under a part. The ICs go in phase 2, whole and across the groove, because there
is no iron for them to fear. Phase 6 is always empty. Because the parts now come AFTER the
copper, `late_parts` covers every part on a breadboard -- a continuity check waits for the
parts it probes -- and only there, so no golden moved. `Guide.iron` is None unless a chip has
to go onto an adapter; a jumper is cut to its path plus two stripped legs
(`BREADBOARD_STRIP_MM`), not two board thicknesses and two bends; and the bench list asks for
SOLID-core wire, because a stranded end frays in a clip. `tests/test_breadboard_guide.py`
checks the guide never tells anybody to solder -- by whole words, since "solderless" is the
board's own name.

**From the breadboard to a perfboard is a NEW document** (`commands.design_on_a_new_board`,
File ▸ New Board from This Design…). Every part goes back into the design under its own id
(`commands.part_of`, which `component.unplace` uses too), the nets, the sheet and the height
limit come along, and everything of the old board's stays with it -- copper, cuts, labels,
fingers, bores. Not a command, because the board the design was tried on is a file worth
keeping; the window then goes straight to `on_choose_board`, which tries the stock boards on
the design as it does for any design with nothing placed.

## A solderable breadboard is the same pattern in copper

`board.type == "solderable-breadboard"`: a printed circuit board whose holes are where a
breadboard's are and whose strips join the same five -- BusBoard's SB830, Adafruit's
Perma-Proto -- bought so that a circuit that works on the breadboard moves to it hole for
hole and is soldered. It is a fifth `BoardType` and nothing else new in the file, so the
format did not move. Five things carry it, each with a test in
`tests/test_solderable_breadboard.py`:

- **Two questions, two predicates, and every caller asks one of them.**
  `breadboard.has_breadboard_pattern` is about the HOLES -- which exist, what joins them,
  what they are called, the rails -- and is true of both kinds: `clip_of`, `format_hole` and
  `parse_hole`, `segment_of`, connectivity's either-side pass (a jumper in a free hole is
  soldered to the strip as surely as it is gripped by a clip), `wrong-rail`, the placer's
  clips, `breadroute`, the refusal of a cut and of fingers. `is_breadboard` is about the
  PLASTIC -- nothing soldered, nothing drilled, a lead stopping in its clip -- and is the
  solderless one only: `not-on-breadboard`, the building guide's phases and wire lengths, the
  refusal of a mounting hole, the white plastic in both views and STEP. A solderable board is
  everywhere else the soldered board it is, so it gets the soldering guide, an iron, trimmed
  leads and mounting holes without a line of its own.
- **Its board follows its kind** (`breadboard.pattern_board`): 1.6 mm FR-4 drilled 0.042 in
  where the plastic is 8.5 mm with 0.8 mm openings. The designer, the MCP server's `set_board`
  and the move below all build through it, because a board changed from one kind to the other
  that kept the other kind's numbers is drawn and exported as the wrong slab.
- **Its border is the one thing asked beside its size**, because it is where makers differ.
  It starts at the half-size Perma-Proto's (81 x 51 mm over 30 x 20 holes, which is the
  solderless grid with no row moved). The SB830 is 47 mm wide, so its rails sit closer to the
  strips than the grid puts them, and its two extra rails and channel pads are not drawn: the
  shared core was chosen over any one maker's board (2026-10-19).
- **Its copper is the clips**: `stripboard.segments` returns one run per clip on a solderable
  board (still none on the solderless one, whose clips are under the plastic), so both views'
  strip builders draw it with no code of their own. Where the pattern has no hole the
  renderers add `geometry.holeless_positions` to the set that already means "no pad and no
  bore here" for a finger -- empty on every other board, which is why no render moved.
- **The move is `commands.layout_on_a_solderable_breadboard`**, File ▸ Same Layout on a
  Solderable Breadboard…: a NEW document, as the move to perfboard is, keeping EVERYTHING --
  parts on their holes, jumpers, nets, design, sheet, labels -- and changing only the board.
  Where `design_on_a_new_board` hands the circuit back to be laid out again, this is the move
  that keeps the layout.

`persist.BOARD_TYPES` and `BOARD_MATERIALS` are read off the model's Literals now
(`get_args`): the new type was added to `BoardType` and not to persist's own copy, and every
board of it saved and then refused to open.

## The 2D view is in millimetres, and its costs were measured

`ui/view2d.py` works in millimetres (one scene unit = 1 mm), which is what makes the 1:1
PDF export exact without a fudge factor. `ui/view2d.hole_to_screen` / `screen_to_hole` are
the single place a hole becomes a scene position for either board side — every item that
needs a position routes through them rather than flipping signs locally.

Two rendering constraints that were measured, not guessed, and are documented at their
call sites: `PadGridItem` blits one pre-rasterised pad pixmap per hole (painting 6000
holes the obvious way took 124 ms/frame; a single even-odd `QPainterPath` took 5.8 s),
and `ui/scenetext.py` sizes annotation labels in **screen pixels** so they hold their size
as the board zooms — physical silkscreen scales with the board, annotations do not.

**What is drawn for the eye stays off the paper.** On screen, bodies get a contact shadow
and a light from the top left, references are outlined rather than plated, and far-face
copper is drawn at `FAR_SIDE_OPACITY`. All of it is gated on `_on_paper(painter)` -- a
`QPagedPaintDevice` -- because the 1:1 PDF is taped to the board in someone's hand, where
no part casts a shadow. **Every pad is tin on both**, used or not: pads nothing landed in
were drawn quieter on screen for a while, so the used ones drew the circuit, until the user
chose the board as it is in the hand -- a board that did not look like a real perfboard was
the complaint. `tests/test_board_look.py` holds the screen and the paper apart where they
differ, and to one pad image where they agree.
The shadow and the light are overlays on the body's outline, so `bodies.BODY_STYLES`
stays the one colour table the 3D view and the guide share.

**Part art is painted once per zoom** (`view2d.ArtCache`): first the modules, now every part
`partart2d` draws, and the board with its edge fingers, by the same rules (the raster engine
only, never on paper). Reference places
are worked out a few times a frame, not once a part. It began with the modules: the illustrated modules are
a few hundred gradients each, and painted directly on a board of 24 modules (8 devkits, 16
breakouts) they made a frame cost more than the flat art they replaced. Each item keeps one
image of its board, art and pads, at the view's scale and turn and the quarter pixel it lands
on, so panning keeps it; measured on that board with the machine shared with other jobs, a
steady frame went from 68-108 ms on the flat art to 44-59 ms. The first attempt filled an
image at every new scale, and a zoom in progress -- a new scale every frame -- went to
105-134 ms a frame, worse than painting. So a new scale is served from the image already
held, stretched (up to `ART_CACHE_STRETCH` either way): zoom frames 51-71 ms against the
flat art's 96-110. Each stretched part restarts the scene's `art_refresh` timer, and once
the zoom has been still for `ART_REFRESH_MS` the scene paints again and each image is filled
at the scale it settled on: one frame of 115-131 ms, against about 100 for the flat art. The
cache serves only the raster engine: the 1:1 PDF and an SVG are painted in vectors as
before, which `test_a_modules_art_is_never_cached_on_paper` holds. The edge light round a
board is a pen half its width inside the outline rather than a clip path, which was 136
clips a frame.

## A solder run is IN the surface and a wire is ON it

**A solder run is IN the surface and a wire is ON it, and that is geometry, not colour.**
Solder wets copper, so a run's centreline in 3D is the pad plane itself and only its outer
half shows; a wire's is a radius clear, and its two ends bend down into their holes. The
run is ONE varying-radius tube — wide at each joint, drawn in between — because a constant
tube with a sphere per pad meets it in a crease all the way round and reads as beads on a
stick. That narrowing is load-bearing: counting joints along a run against the real board
is what somebody following the guide does. Sizes live in `view3d`'s constants and say what
they measure; the two end pads get a solid at exactly the tube's radius there, so a flat
cap never shows.

**Solder is squashed, joints are cones, and wire is hookup wire.** A run is that tube squashed
about the copper (`TRACE_FLATTEN`, 0.62) with a cosine swell between pads
(`TRACE_SAMPLES_PER_STEP`) -- round, it read as grey plumbing. Its width and height follow
`SolderTraceConductor.buildup` (`TRACE_BUILDUP`: light 0.8 x 0.9, normal 1 x 1, heavy
1.28 x 1.25 -- mild, and a heavy joint is still narrower than its pad), and a wired run draws
its spine as a tube of its own (`_spine_actor`) sized against THAT run's joint and bridge, so
it shows in the waists and past each end and never stands above a joint. Solder is wet tin
(`SOLDER_MAT` roughness 0.24, a lighter grey than the wire's tin): the matte 0.44 it was
could not be told from plastic, and what keeps solder and wire apart is now the section and
the joints along it as well as the colour. The spine is a shade warmer and duller than the
solder (`SPINE_RGB`, and the 2D view's `SPINE_CORE` is the same colour) because a spine in
the solder's own grey is invisible. Every lead on the solder side gets a fillet
(`build_joints`, one instanced actor, not in an exploded view) and trimmed leads stand
`LEAD_TRIM_MM` proud of it; a wire's two ends are the same fillet.

An insulated wire is a glossy PVC sleeve (`HOOKUP_RADIUS_MM`, 0.44; the cables between boards
keep the thicker `INSULATED_RADIUS_MM`) over a copper core (`WIRE_CORE_RGB`) stripped
`WIRE_STRIP_MM` at each end -- at most `WIRE_STRIP_SHARE` of a short wire -- whose core
carries on `WIRE_IN_HOLE_MM` into its hole. A wire is not laid on the board but stands
`WIRE_LIFT_MM` off it, with a contact shadow under it (`build_wire_shadows`, ONE unpickable
actor per board: it belongs to no wire, so it is not picked, tinted or dimmed with one). Its
corners are bent wide along the run and tight into the hole (`WIRE_BEND_MID_MM`,
`WIRE_BEND_END_MM`, via `_rounded` with a radius per corner), and a long wire bows up a
little (`_bowed`: `WIRE_ARC`, at most `WIRE_ARC_MAX_MM`; a top jumper `JUMPER_ARC`, at most
`JUMPER_ARC_MAX_MM`, a low arc over the parts). `STACK_STEP_MM` is derived from all of that:
two wires of one kind cross, and they clear each other by the step MINUS how much one is
bowed more than the other where they cross, so the step is two radii, a margin and the
highest arc (1.73 mm) -- or a wire over the heaviest run, whichever is more. A bowed wire is
why `test_no_two_conductors_are_drawn_in_the_same_place` reads the centreline
`_conductor_centreline` returns and not a straight line between the holes. The step is paid at
every level, so a board whose router stacks eight wires draws the top one 14 mm up; the fix for
that is fewer levels (`occupancy.stacking_layers`), not a smaller step. The STEP export is
untouched by all of it: it reads only `wire_rgb` and `LEAD_RGB`.

**How high a conductor sits is `occupancy.stacking_layers` — the WHOLE answer, not
something to add `layer_z` back onto.** The document's own `layer_z` is that function's
floor; adding it again in `conductor_z` put conductors the stacker had deliberately
separated back at one height, on four of the fifteen fixtures.
`test_no_two_conductors_are_drawn_in_the_same_place` measures the drawn centrelines and
radii against each other across every fixture and is what found it — reach for that test
before trusting a render, because two solids in one place is a bug whatever the picture
looks like from the default camera. Two
crossing wires cannot occupy the same space; a solder trace never leaves the pads, because
it *is* the copper. The level is computed from what actually crosses what (`paths_cross` —
the same predicate DRC's `conductor-crossing` uses, so a shared endpoint stays a junction),
never from position in `doc.conductors`: that was the first answer and it lifted every
conductor past every earlier one, 4.47 mm off a 1.6 mm board, in 0.08 mm steps that were a
tenth of what two tubes need to clear — levitation and no clearance. `view3d.STACK_STEP_MM`
is derived from the tube radii for that reason, and `conductor_z` rests a tube on the *pad
plane* rather than at a fixed depth, so solder is tangent to the copper it is soldered to.
2D takes its z-order and its "passes over" outline from the same levels, so the two views
cannot disagree about which wire is on top.

`ui/view3d.populate_renderer` refreshes actors in an existing renderer and deliberately
leaves the camera alone; only `apply_default_camera` may move the viewpoint.

## A click in 3D is a third door to the same selection

**A click in 3D is a third door to the same selection.** `populate_renderer(owners=...)`
records which part or conductor each solid belongs to; `MainWindow.pick_in_3d` sends a part
through `go_to_component` and points the guide at its step, a conductor through `_select_net`
(its net is the one it names, or else the one its copper joins pins of, read as LVS reads
it — most copper names none), and the bare board or the room clears the selection. Two
things here were got wrong first:

- **`vtkCellPicker`, a ray cast, not `vtkPropPicker`.** The prop picker renders the scene
  again into an id buffer through the hardware selector, and through this view's render
  passes that fails outright ("Too many props") and picks nothing. `test_3d_picking` clicks
  a part and a jumper through the real renderer, passes and all.
- **The selection tint changes the actors already built** (`view3d.show_selection`) and
  gives each one's colour back when it is let go. A selection is a click; rebuilding a few
  thousand actors for one is what the debounce on an edit exists to avoid. Not while the
  slider is on a step, which is picked out in the same colour already.
- **A board's plate cannot be hit by a ray.** It is glyphed, a tile per hole
  (`build_substrate`), and a glyph mapper's input is the points it stamps at, with no cell for
  a ray to cross. On a board's own view that went unnoticed, because a click on the bare board
  means "nothing" anyway; on the System it sent every click on a board through it to the
  room. Each board there gets a stand-in in the owners (`view3d._board_stand_in`), a slab the
  size of its substrate that is never added to the renderer, and `owner_at` takes whichever of
  the two hits is nearer the eye. The slab has no holes, so a click through one picks the
  board it went through.

With System in front, `populate_system_renderer(owners=...)` owns every solid by its board
-- parts included: on the System a board is what is picked, and its parts are edited with the
board in front -- or by its cable, and `pick_in_3d` goes through System's own door,
`_pick_on_system`, which a click on its 2D drawing goes through too: a board or a cable in
Properties, the room the system. Whichever door picked it, it is tinted in 3D.
`test_system_3d` clicks a board, through a hole and beside one, and a cable's wire through the
real renderer, and drives the window's half with the click stood in for.

## The board's look is saved with it; the window's is a view setting

**What the board looks like is the board's** (`Board.mask`, `Board.finish`). It was a view
setting, on two grounds: solder-mask colour changes nothing about the circuit, and a field
would reopen the byte-for-byte `.perf` format for a cosmetic preference. Neither held. The
board is designed for the one in your hand, and a matte black ENIG board drawn green and
tin is a different board on the screen from the one on the bench — the same reason parts
are drawn as their models and corner holes where the board has them. And an optional field
left out at its default reopens nothing: `geometry.board_mask` / `board_finish` give the
look a material is sold with (FR-4 green and HASL, phenolic unmasked and bare copper),
which are exactly the looks the window drew per material before, so every fixture, example
and older file keeps its bytes and its render. The format version does not move: an older
build warns about the unknown key and draws the material's look.

`boardcolors.scheme_for` takes the BOARD, not its material, so nothing can draw a board
without asking what it says it is. The choice in Settings survives as an override, "draw
every board as …", and `choose(None)` means what each board says. Each scheme still carries
the 2D and 3D colours *together*, so a board cannot be green in the editor and blue in the
3D view. A preset brings its product's look (`board_from_preset` takes its family's), because
a blue mask chosen for the board being replaced is not on the board being bought. In the
board designer the look is two rows of the family, Mask and Pad finish, so it is chosen with
the board rather than after it, and a family that does not say one shows "as the material
is sold".

**Everything else that is only appearance is still a view setting.** Ask of a new visual
option whether it describes the object being built or how the window shows it: the theme,
the net colours, values printed on parts, the copper on the far side are the window's; the mask and the
finish are the board's. Ask that before adding a model field.

Three colour tables exist and answer different questions: `ui/theme.py` colours the
**application** (deliberately dim, so the eye lands on the board), `view2d`'s theme block
colours the **physical object** (FR4 green, tinned copper, solder grey), and
`ui/bodies.py` colours **parts** — in one table, so a resistor is the same beige in the
editor, the 3D view and the guide's step images.

**The application's table is tokens, and there are two themes.** `theme.Tokens` names
every colour by role — surfaces, three strengths of text, one accent, the status
colours, and the canvases round the board and under the sheet — and `DARK` and `LIGHT`
are the two instances, chosen on 2026-10-28 from candidates rendered on the real window.
`stylesheet(tokens)` and `palette(tokens)` are the only styling, and `theme.apply` sets
them on the QApplication over Fusion from `MainWindow.__init__` and re-applies them live
when the user switches themes. It was a stylesheet on the window over the platform's own
style, and on Windows everything the sheet did not name drew natively — light dock tabs,
search fields and check boxes in a dark window — while a dialog with no parent was not
themed at all. Four things hold it together, each pinned in `tests/test_theme.py`:

- **A theme starts from the environment or stored choice and switches live.** At import
  time `PERFBOARD_STUDIO_THEME` beats the View menu's choice (`theme.THEME_KEY` in
  `main.app_settings()`'s store), which beats dark; `tests/conftest.py` sets the variable
  so a developer's own choice never reaches the suite. Choosing the other theme in View ▸
  Theme or from the header button calls `theme.apply(app, tokens)` immediately — no dialog
  and no restart — updating `theme.ACTIVE`, the application palette and cached stylesheet,
  elevated drop shadows, dynamic icon engines (`ui/icons.py`), the 2D/schematic/system
  canvases and the 3D viewport background in place. Language stays next-start.
- **What is drawn ON the board does not follow the theme.** The net-class colours
  (`theme.NET_COLOURS`, read by the ratsnest and the sheet alike) and the marks for
  selection, hover and the placement ghost (`theme.CANVAS_*`) sit on FR4 green in either
  theme; the light theme's accent all but vanishes there. What is AROUND the board — the
  canvas, the ruler, the sheet's paper and ink — is the theme's.
- **Nothing is a file.** Fusion is wrapped in a `QProxyStyle` that draws the check box,
  the radio button and every arrow from the tokens, and underlines access keys only once
  Alt is pressed. The one place Qt insists on an image — a restyled combo or spin box's
  arrows — gets PNGs drawn by the same code into a folder removed at exit.
- **New code names a role, not a colour**: `theme.tone(widget, role)` and
  `theme.variant(button, "primary" | "link" | "danger" | "card")` set a property the one
  stylesheet styles (`theme.mark_destructive` outlines a message box's Delete or Don't Save
  in the danger colour, while Enter stays on the safe answer),
  `theme.ink(text, role)` colours part of a rich-text label, and `theme.colour(role)` is
  for what Qt paints from a QColor. The old names (`TEXT`, `TEXT_DIM`, `ACCENT`, …) still
  point at the active theme while their call sites move.

**Every form is one** (`ui/forms.py`): `Form` gives each name the same column and the same
quiet ink, `segments()` and `segment()` make a choice of two to four answers a row of them
rather than a box to open, and `ActionButton` keeps its picture beside its words however wide
it is stretched. The inspector's editors, the board's features and the note fields use it, so
a new field is `form.addRow(t("Name"), field)` and nothing about how it looks.

## Parsers, the headless run and the clipboard

`parsers/` is pure string-to-data: `sexpr.py` knows no KiCad semantics (just text to
tree), `kicad.py` maps a KiCad 6+ export netlist onto `Net` / `NetNode`. Reading the file
from disk is the caller's job, as everywhere else in the engine.

`ui/headless.py` is the `--headless` run, its own module rather than the bottom of
`main.py`: it is a program in its own right and being importable alone is what lets a
test call it. `ui/clipboard.py` is copy/paste — text in, `block.place` payload out, no
widgets — so the interesting half is tested by calling it.

**A document of several boards is run one board at a time, and the circuit once.** The run
lists the boards and the cables, then says what is the system's -- the schematic, ERC and
LVS, each over every board and cable -- and then gives each board the board's run: its 2D,
1:1 PDFs, STEP, DRC, ratsnest, dry-run routing and placement, its guide (ending with the
system's harness, as in the window and MCP) and its 3D, the first board into `headless_out/`
and every other into `headless_out/<board id>/`. It is the line the window draws: DRC and
the ratsnest on the board shown, ERC and LVS on the whole document. A dry run's "would leave
LVS at" puts the plan on its board and asks the system, because on the board alone every net
that leaves it by a cable reads as open. It still inspects and never edits. Until 0.24 it
handed the whole document to everything and said nothing: the header named the first board,
every output was the first board's, and the LVS line -- already the system's -- sat beside
them unlabelled, so a second board went unchecked and nothing on the screen said so. A
document of one board prints exactly what it printed before (`tests/test_headless_system.py`
holds the order of its sections).

## The open file is watched, and unsaved work outlives a crash

**The window watches the open file** (`QFileSystemWatcher`, PLAN.md §9.3). With nothing
unsaved it reloads itself when the file changes; with unsaved edits it refuses and says
so, because losing somebody's work to a background event is the one outcome that must not
happen. A save does not trigger a reload — `_disk_text` is what tells our own write from
somebody else's.

**A save is a rename, not a truncate.** `ui/atomicfile.py` writes the document to a hidden
temporary file beside the target, flushes it to disk and renames it over the target, so a
full disk or a crash leaves the previous file whole where `Path.write_text` would leave a
truncated one. The window's Save and file autosave, Save Project and the MCP `save_document`
all go through it. Where a rename is not possible it writes in place, as saves always did:
a file that does not exist yet, a folder that only allows writing to existing files, or
Windows refusing to replace a file that a scanner has open. A symlink is written through
and an existing file keeps its permission bits. The rename leaves Qt watching the file it
replaced, which is why autosave re-arms the watcher the way Save does.

**Crash recovery is the other half of that sentence**, because the process can also stop
without asking anybody. `recovery.py` is pure — what a record contains and whether one is
worth offering back are questions about strings — and `ui/autosave.py` is the host with the
clock, the directory and the writes. The same split as `updates.py` / `ui/updater.py`, and
it takes the same final position: **it protects work and never restores any.** A recovered
document is offered, the default answer is "Decide Later", and the file on disk is not
touched until the user saves. An automatic restore that guessed wrong would put an older
board in front of somebody who then presses Ctrl+S, and there is no way back from that.

Five decisions carry it, each with a test:

- **A record's existence means "there was unsaved work".** One is written only while the
  document differs from disk and deleted on every save and every clean close, which is what
  makes the question at startup simple.
- **`is_worth_offering` still checks two things**, because a crash can land between a save
  and the deletion after it: a record identical to the file means nothing was lost, and a
  record OLDER than the file is the stale copy. The second is the one that must not be got
  wrong.
- **Records live in the user's data directory, never beside the board.** A sidecar would be
  litter in a curated folder, would fail on a read-only location, and has nowhere to go at
  all for a board that was never saved — the board with the most to lose.
- **The write is atomic and never raises.** A crash during the write must not leave a
  half-file where the good one was, and a full disk must not take the board down *from the
  code meant to protect it*; `Autosave.write` returns a bool and the window says so once.
- **Nothing starts from the constructor** (`test_building_a_window_saves_nothing`), the same
  rule the update check follows: a suite that builds a great many windows must not leave a
  great many files in somebody's profile. `main()` starts the timer; `offer_recovery` runs
  off the event loop and prunes there, where it cannot delay the window appearing.

`_load_recovered` is deliberately **not** `_load_path`: the document did not come from the
file it names, so it arrives modified with `_disk_text = None`, and Ctrl+S is the gesture
that puts it back.

**Autosave also writes the DOCUMENT now** (`MainWindow._autosave_to_the_file`, the
`File ▸ Autosave to the File` toggle, on by default), and it is the one place this
application writes over somebody's file without being told to. Three hedges, each with a
test: never on a board with no path — that board is what the recovery record is for; the
file's last *deliberately* saved contents go to a `.bak` first and only once per save, so
the backup holds what the user chose to keep rather than what autosave last wrote; and if
the backup cannot be written, nothing is. It sets `_disk_text` exactly as `_save_to` does,
or the watcher reloads the window off its own autosave.

## A project is a folder, and the board in it is still a plain `.perf`

`project.py` says what a project contains without touching a filesystem — the names, the
layout, whether a directory is one — and `ui/project.py` has the disk and Qt's PDF writer.
The same split as `recovery.py`/`ui/autosave.py` and `updates.py`/`ui/updater.py`.

Not an archive, not a manifest, not a format: the byte-for-byte `.perf` does not move, the
document still opens in a text editor and an agent's file tools (PLAN.md §9.3), and
deleting the folder loses nothing the tool cannot write again. Everything generated lives
under `outputs/` and is rewritten wholesale on every project save, which is what makes it
safe to delete and pointless to edit — a folder where half the files are yours and half are
the tool's is a folder nobody dares tidy.

Three rules carry the writer:

- **The document is written first and alone.** It is the only file that cannot be
  regenerated, so it is not allowed to share a failure with the eight that can:
  `write_project` raises only if the BOARD could not be written.
- **Every export fails on its own and comes back named.** A circuit with no parts has no
  sheet to draw and a machine with no offscreen GL has no step images — a save that stopped
  at the first of those would stop working exactly as a project starts to have things in it.
- **The exports are named after the FILE, not after `meta.name`.** Renaming the `.perf` and
  saving again renames its outputs to match instead of leaving a set behind under the old
  name.

A folder with two boards in it is not a project (`project.is_project_dir`), because opening
it would mean guessing which one was meant.

## The router keys its own sets, and lays wires on the grid

**`router.py` keys its own sets on `(col, row)` tuples, not `geometry.hole_key`**, and
memoises the R5' proximity answer per hole. Both are measured (33% off a 100 × 60 board;
the numbers are in the module docstring) and neither may change a route: `hole_key` stays
the one encoding for everything that crosses a module boundary — occupancy, connectivity,
DRC — all of which have golden output. `tests/test_router.py` pins both properties.

**A wire is laid straight or along the grid (`RouterOptions.wire_path`), and the engine's
default is straight while the window's is the grid.** Straight is what the original engine
did and what every golden route records; along the grid is what anybody building the board
does — a straight bare wire passes within 0.2 mm of foreign pads and the finished board is a
cat's cradle of diagonals. `_find_grid_wire_path` is an A* over (hole, heading) so a bend can
be priced (`RouterCosts.wire_bend`), with `wire_over_copper` and `wire_along_copper` keeping
wires off each other — two wires stacked down one row are legal and hide each other from
above. A bare wire on the grid is refused over a pin, a wire's soldered end, blocked copper,
or the holes an existing bare wire lies across, and each step is judged by `segments_touch`
as DRC's crossing rule is. The path records the ends and the CORNERS only, and nothing
downstream learned anything: a wire is joined at its ends, and occupancy, DRC and both views
already read a wire as the runs between its points. It uses a heap, not the trace search's
linear scan, because no golden route was ever laid on the grid. The random-netlist property
test runs every style both ways.

**A bend in a solder trace is priced only where no golden route was made**
(`RouterCosts.trace_bend`, 0 in balanced and wire, 1 in solder and lead-bend). At 0 the two
trace searches are the original ones, byte for byte; above it `_find_turning_trace_path`
runs over (hole, heading) and the candidates' prices include the same bends, or a straight
trace would be compared with a hop on a different bill from the one that chose it. Pricing
bends alone bought straightness with jumpers, so those styles also price a hop at 16
(`HOP_FOR_SOLDER_STYLES`) -- the middle of a measured trade the user chose.

## Auto-wire is held to a scoreboard

**A router change is judged on what auto-wire makes of real boards, in numbers, before and
after** -- `tools/autowire_scoreboard.py`, one row per example and golden board, wired from
bare the way the window does it. The golden routes prove the port; they say nothing about
whether a board auto-wire lays is one somebody can build, and every fault in this section was
found on a board that passed every test. Its columns are the ones that went wrong:

- `unr`, `err`, `warn` -- what was not connected, and what DRC says about what was.
- `wire`, `bends`, `trace` -- what it costs a person: millimetres to cut, corners to bend,
  holes to solder along.
- `level` -- the tallest stack of wires. `occupancy.stacking_layers` puts a wire lying across
  another's end above it, which is right, and the auto-wired atmega328-relay came out eight
  wires tall: nobody solders that.
- `pin`, `end` -- holes a wire lies across where a lead or another wire comes down to its pad,
  priced by `RouterCosts.wire_over_joint`. Not the same cost: lying across another wire's end
  stacks the wire above it, but the stub floor (`stacking_layers` lifts a wire lying across a
  lead's stub to level 1, where an insulated wire already is) means lying across a pin stacks
  nothing -- it is a joint hidden under a wire, to inspect or rework. The pin is still priced,
  because it is also where a wire laid LATER will end: priced at nothing, the bends fell and
  the stacks grew.
- `loops` -- wires each lying across another's end (`occupancy.stacking_loops`), which can be
  soldered in no order and drawn apart by no stacking. `RouterCosts.wire_into_loop` prices
  laying one like a wire of its own.
- `drawn` -- pairs of tubes the 3D view draws through each other, measured on the
  centrelines and radii `ui/view3d` builds, as `test_no_two_conductors_are_drawn_in_the_same_place`
  does on the goldens. The census that found wires coming down through one another (14 on
  atmega328-relay) is where the scoreboard came from.

A commit that changes the router quotes its before and after rows (`--json` one run,
`--before` it on the next).

**The columns are counted in the engine, per conductor** -- `wiringstats.wiring_stats(doc,
lookup)`, a pure function over `occupancy` and `ratsnest`. The scoreboard reads it; so do
the window's wiring summary and a selected wire's Properties, which name the holes and wires
a count is made of. Each entry says what one conductor lies across (`over_pins`,
`over_ends`), what it crosses on its face, its level, length and bends, and every total is
the sum of the entries -- the stack, their maximum -- which `tests/test_wiringstats.py` checks
on every board in the repository. Before it, the tool counted in a loop of its own and the
window would have needed a third; a summary saying "44 places a wire lies over a pin" that
selects 43 wires is worse than none. `err`, `warn` and `drawn` stay in the tool: DRC is its
own answer, and `drawn` measures the 3D view's tubes.

**Lying across a wire's end costs more the higher that wire stands**
(`RouterCosts.wire_over_stack`). `wire_over_joint` priced every joint lain across alike, a
lead's stub or the end of a wire already five levels up; but the wire lying across goes in
above whatever ends there, so the second makes a sixth level. That was atmega328-relay's
whole tower: J4's pins down column I and U1's along row 4 are a fan-out in reverse order,
so PB3, PB4 and PB5 cross one another (levels 2 to 4, which the plane forces); PB2 ran
straight down J4's own pin column across their three ends (5), and RELAY_NC across PB2's
(6). Every detour there runs along other wires, so the flat price kept the straight run.
Now each level of the wire ending in the hole adds one `wire_over_joint`, read off
`occupancy.stacking_layers` once per connection (`router._end_levels`). Over the sweep the
tower went 6 -> 4, wires across a pin 35 -> 23 and across an end 17 -> 6 on every board
together, for atmega's 9.7 % more wire and 9 more bends. A third of the price did not move
the tower; five thirds made it 5. Stacking the board once per connection cost atmega's
sweep 45 % until the stacker remembered what depends only on a path -- a segment's holes,
a path's box, whether two paths meet -- after which the sweep was no slower than before.
Which way the trade goes is the judgement this section leaves to the commit: a wire six
deep is soldered in a fixed order nobody can rework, and 12 cm of wire is cut once.

**Of two ways that cost the same, the one across fewer joints is laid.** The grid wire's
search (`router._find_grid_wire_path`) kept its heap keyed on cost and insertion order, so a
tie went to whichever way was pushed first, which is no reason at all. It now keys on cost,
then the number of pins and wire ends the way so far lies across, then insertion order, and
keeps that pair as a state's best too. It only breaks ties: no cost moved, and no golden
route was ever laid along the grid, so nothing recorded moved either. The obvious other fix,
raising `wire_over_joint`, stacked atmega328-relay's wires a level higher. Over the
scoreboard's 23 boards wired from bare, wires across a pin went 22 -> 17 and wire 5372 ->
5309 mm, for 4 more bends (332 -> 336), with the tallest stack still 4.

**A wire is laid against the plan, then against the finished plan.** Routing is in order,
and a wire laid early never saw the wires after it; the later ones paid for every crossing
from their side. `autoroute._relay_wires` lays each grid wire once more with all the others
on the board, and it moves only to a strictly cheaper path (`router.relay_grid_wire`, which
prices the old path with `_grid_path_cost`, term for term the search's own), so a tie never
moves a wire and the pass settles -- in two sweeps on every board measured, and
`test_laying_the_wires_again_leaves_no_wire_a_cheaper_path` holds random boards to it. The
same wires between the same holes, in the same order: the ids the preview holds are still the
ones the bus assigns. Its cost was a full routing context per wire, two thirds of it working
out the holes every segment lies across, which `router._keys_under_line` now remembers; with
it the pass costs nothing measurable.

**`tests/test_autowire_scoreboard.py` holds four boards to CEILINGS, not to values.** The
densest example, the two whose wires made loops, and the golden NE555, wired with the balanced
style alone so the four cost about three seconds rather than the sweep's half minute.
`unr`, `loops` and `drawn` are zero and stay so; `level`, `pin` and `end` are what the router
made of the board when the ceiling was set. A value would fail every improvement, and a test
that fails when the router gets better teaches people to re-bless it without looking -- so an
improvement passes, and the commit that makes it lowers the ceiling to match. A regression fails
naming the board and the column. Wire length and bends are left out on purpose: they trade
against the stack (step 3 bought `level` 8 -> 6 and no loops with 4.7 % more wire), and which
way that trade goes is a judgement for the commit body, not a threshold.

**A ceiling goes up only with the sweep shown improving and the reason in the commit body.**
The four boards are wired with one style; what a builder gets is the window's sweep, and a
change that trades one column for another can lose a little on the four and win on the
sweep. The re-lay did: `pin` +1 on atmega328-relay and nano-relay, wired balanced, for fewer
bends and less wire there, and over the sweep `pin` 44 -> 37 and `end` 29 -> 20. So the
ceiling may rise, and the commit that raises it quotes both runs and says why the column that
rose costs less than what was bought.

**The sweep picks its style in the same terms.** `plan_best_autoroute` wires the board once
per style and keeps the plan `VariantScore.effort` says is least work, and that effort used
to see conductors, wire length, risk holes and DRC warnings, but not one of the columns
above. Between two plans of wires it chose on length alone. It also priced a risky gap at a
third of a wire while the balanced search, which had gone round the gap, priced it at two
thirds, so on the NE555 example the sweep picked lead-bend with 15 DRC warnings and 17 holes
to measure over balanced's none, to save nine wires. Now the effort charges bends, holes
lain across (pins and ends alike, as the search prices them) and loops, and every price the
search also steers by (those, and the risky gap) is the balanced table's price converted at
that table's own rate against an insulated wire (`autoroute._PER_SEARCH_COST`). They are
not numbers of the comparison's own. The stack's height is reported and not charged,
because it is built from the ends lain across, which are charged already.
`test_what_the_search_steers_by_is_charged_at_the_searchs_own_rate` holds the conversion,
and `test_the_ne555_example_is_not_wired_with_fifteen_warnings_to_save_nine_wires` holds the
case.

**Effort decides last: a warning and a wire over a joint are gates ahead of it.** Priced as
effort, a warning was five wires' worth (`DRC_WARNING_EFFORT`), so a style that saved more
than that took it: on the whole scoreboard the sweep handed its builder 24 warnings, twelve
of them on the relay board's supply, laid in lead-bend for 61 mm of wire. `VariantScore.key`
now compares the warnings and risk holes a plan adds first, then the holes where a wire lies
across a pin or another conductor's end, then (#14) the connections laid off a preferred
face, and only then effort. They are separate gates and not one sum, so a plan cannot buy a
warning back with two wires off joints. The cost is wire: 24 warnings became 3 for 874 mm
more over the whole scoreboard, 302 mm of it on that supply, which went from 139 solder pads
to a balanced plan with 5. `test_the_sweep_takes_no_warning_and_no_wire_over_a_joint_for_the_face_or_for_less_work`
holds the order.

**A gate needs a clean plan to choose, so the sweep makes one more.** On lm317-supply the
gates alone would have traded balanced's one warning, a trace beside another net's pad, for
the wire style's wire across a pin and another across an end -- clean of warnings, worse to
build. A style routes its nets once, in an order, and a net laid early cannot see the pad a
later one will need; laid again with the rest of the board in place it usually finds a way
past. So after the four styles, `autoroute._rewired_clear` takes the least-work plan, keeps
every net it did not warn about as that plan laid it, and plans the warned nets again in the
same style with their risk holes kept clear (`RouterOptions.avoid_holes`, as Rip Up and
Re-wire does). Built from the document as one batch of new copper like any plan, it competes
on the same key and, on a strict win, takes its style's place among the variants -- one
variant per style still, `AutorouteVariant.rewired` naming the nets laid again. On lm317 it
wins with no warning and nothing lain across, for 25 mm. It is planned only when the
least-work plan has a warned net: on atmega328-relay that costs nothing, and the dearest
anywhere is under half a second. It does not rescue a style built of solder runs -- three
rounds of it took the supply's lead-bend plan only from 12 warnings to 5 -- which is why it is
one more candidate and not a pass every style goes through.
`test_the_sweep_lays_a_warned_net_again_clear_of_its_risk_hole` holds the case.

## What the window remembers

`main.app_settings()` is the one `QSettings` store — recent files, the session
(geometry, dock state, board colour, the view toggles, routing style, language,
theme) and the
three `updates/` keys below. A test must point it somewhere temporary; `tests/test_ui.py`'s autouse `_settings_in_a_temp_file`
does, and has to, because every test there closes a window and closing saves.

Two rules it is easy to break: `restoreState` matches docks and toolbars **by
`objectName`** and silently drops the ones without one, and the **3D panel never comes back
in front after a restore** (`_keep_3d_behind`) — in front it would build VTK's pipeline
during startup for a board nobody has looked at yet. Behind a tab it keeps its tab and costs
nothing; on its own, where it would be in front by definition, it is shut. Its size still
comes back with the rest of the layout. The
build-guide dock (`Ctrl+4`) is the same shape of thing: it fills itself only while open,
because `build_guide` runs DRC and LVS, and `MainWindow.current_guide()` is the single
cache both it and the 3D assembly slider read — two views of one list that must not
disagree about how many steps there are.

**The guide's ticks are kept there too, per board file** (`PROGRESS_GROUP`,
`progress_key`: the file's normalised path, hashed, because a path is full of the separators
QSettings reads as groups). Not in the document, for the board colour's reason: ticking a
step off at the bench is not an edit, and in the file it would mark the board modified,
join the undo stack and be written over the board by autosave. A tick is kept under what
the step is ABOUT (`guide.step_focus`), never its number, which every edit renumbers. A
board with no file keeps its ticks in the window until it has one, and Save As takes them
to the new name.

**A tick says that something was done, and what was done is kept beside it** (`rework.py`, pure):
a resistor ticked at 10k and since made 1M was still a finished step. `fitted` is what stands on
the board when a step is ticked, and `changes` holds that against the guide as it is now. A false
alarm costs a joint, so it asks what differs on the board and not in the file: a new name, a value
in another spelling, a resistor turned round in its own holes, a wire of another colour or thicker
than it need be are no change. Auto-wire gives every wire it lays a new id, so `carried` finds the
step a thing is now by what it is and where, and the tick goes with it, on an undo as well; two
equal parts that changed places are left alone for the same reason. A column added on the left
renames every hole and moves nothing, so each record has where the whole design was (`Layout`),
and it is only taken to have moved where more than half went one way and nothing stayed: eight
parts of ten dragged aside are in the wrong holes for the other two, and calling that a move would
have the last two soldered wrongly. A tick with nothing beside it, from before this, is never
listed; the window writes down what the design says the first time it sees one. A track cut has no way back, so its sentence is to bridge it.
`tests/test_rework.py` has a case for each.

In the guide what comes out is a phase before the first (`ReworkPhase`), pictured as it was put in
(`as_it_was`): the first version said to take out the 10k under a picture of the 4k7. Ticked, its
row is still there to untick until the guide is written anew, and only then is the record dropped
(`_put_away_what_came_out`). A measurement is of the board it was made on, so anything put on or
taken off unticks the checks of every later phase (`_still_measured`): ticking the changed step
itself, past what was to come out, brought forty checks back on a board nobody had measured. And a
board that is not the first has its ticks under its own id (`_tick_kept_as`), because a job, a cut
and a check are named by what they say, which two boards say alike; a cable's is every board's.
`tests/test_rework_guide.py` walks each.

**So is the board in front, per board file** (`BOARD_IN_FRONT_GROUP`, the same hashed path): a
document of several boards opens on the board it was left on, as a choice of view rather than
an edit. Every way a file is opened makes its bus in `_new_bus` with its path already set, so
that is the one place it comes back; a board no longer in the file is forgotten, not refused,
and Save As takes it to the new name.

## The update check decides nothing on the network and installs only on a click, on one platform

`updates.py` is an engine module and follows the engine's rule: **no network, no clock, no
disk.** Which release is newer, which of the three assets suits this machine, when to look
again, what the notes say — all of it maps a string to an answer, so all of it is reachable
from a test that hands it a string. `ui/updater.py` is the host: QtNetwork (the platform's
own TLS, so a frozen build has no CA bundle to forget to pack, and a 300 MB download gets a
progress bar and a working Cancel without a thread), the file, `hashlib`, and the clock.

Four decisions here are load-bearing and each is pinned by a test:

- **A `.devN` sorts BELOW the release it is heading for**, which is the opposite of
  `version.version_tuple()`. The two answer different questions — "which feature set is
  this?" versus "is there anything newer than what I am?" — and they are three lines apart
  in the imports.
- **Highest version wins, not newest publication.** The feed arrives in publication order,
  so a patch to an older line published after a newer minor would be offered to everyone
  as an upgrade.
- **A platform with no asset is offered no download.** The only macOS build is arm64 and
  the only AppImage x86_64; matching on the extension alone hands an Intel Mac 300 MB that
  cannot start. The release notes are offered instead — that is where "install from
  source" is written, and it is the same answer a `pip` install gets, since `sys.frozen`
  is what separates a packaged build from one whose update is `pip install -U`.
- **A response that is not a release feed is an error, never an answer.** A hotel wi-fi
  login page must read as "could not check", not as "you are up to date".

**It downloads, and on ONE platform it installs -- only on a click.** The file is verified
against the `SHA256SUMS` `release.yml` attaches to every release and put in the user's
Downloads folder. macOS (a bundle swap in `/Applications`), an AppImage (overwriting a running
file) and a `pip` install (whose update is `pip install -U`) still stop there and reveal the
file: doing more on somebody's behalf has no way back. The Windows `Setup.exe` build is
different, because its installer already knows how to replace the application, so the strip
offers **Install and Restart** once the checksum matched. The first version of this section
said "installs nothing at all", and why that changed is what follows.

- **The click is the only trigger, and the question comes first.** `MainWindow._on_update_install`
  asks about unsaved work exactly as the close button does (`_offer_to_save`; Cancel ends it),
  refuses while `_planner_running`, and only then starts the installer. Starting it is
  `updater.start_install`, whose single call that runs anything is `_run_elevated`
  (`os.startfile(path, "runas", "/S /UPDATE=<pid>")`). A test replaces that one function; no test
  runs an installer, and `test_the_one_call_that_runs_an_installer_is_called_from_nowhere_else`
  reads the source to keep it the only one.
- **The window closes AFTER the installer started, never before.** A refused Windows prompt
  (`winerror` 1223) leaves a window that is still open, with its work saved and the download
  kept, so it can be tried again. The close goes through `closeEvent` with
  `_closing_for_update` set, which skips only the second unsaved-work question; saving the
  session, stopping the autosave and the planner pool are the close path as ever.
- **The file is hashed again right before it is run.** The checksum taken at download time proves
  the transfer; the Downloads folder is writable by anything the user ever ran, and the next
  thing that happens is an administrator prompt. A file that no longer matches
  `UpdateChecker.verified_digest` is **deleted** (as a failed download is), the strip says so,
  and the download can be made again.
- **Only where it can work:** `updates.installs_in_place` -- Windows, a frozen build, and the
  running executable's folder is the `Install_Dir` the installer registered
  (`HKLM\Software\Medinstech\Perfboard Studio`, 64-bit view). A copy unzipped somewhere else
  keeps the old behaviour, since an installer would put a second copy beside the one running.
  An unverified download (no published checksum) never gets the button either.
- **The installer, not the application, does the replacing** (`packaging/perfboard-studio.nsi`).
  `/UPDATE=<pid>` makes it wait for that process to end and then for the executable to be free,
  so its silent `AssertExeClosed` -- whose answer is Cancel -- never races a window that is still
  closing; after a successful silent install it asks **explorer** to open the new executable,
  because anything the installer starts inherits its administrator token and an editor that saves
  with administrator rights writes files its user cannot change. `.onInstFailed` gives the old
  copy back while it still exists. Plain `/S` (winget) never sees any of this: with no
  `/UPDATE` every new branch is skipped. A PowerShell helper that waited, copied and relaunched
  was the other option; an installer that replaces itself through a script is what antivirus
  products look for, and copying the Qt bundle while it is loaded fails on the locked files.
- **The checksum is worth exactly what it is worth, and the signature is the rest.** Same host,
  same connection: the checksum proves the download arrived intact, not who built it -- a
  replaced release replaces its `SHA256SUMS` too. So from `updates.FIRST_SIGNED_VERSION` on,
  `start_install` also asks Windows whose signature the installer carries, after the second
  hash and before anything runs: intact, chained to a root the machine trusts, and the signer
  is `PUBLISHER_NAME` (or one of `PUBLISHER_THUMBPRINTS`). Unsigned, broken or somebody else's,
  it is deleted like a swapped file. The verdict is `updates.signature_verdict`, pure, so the
  cases are tested on every platform; reading the signature is `ui/authenticode.py`, which is
  `WinVerifyTrust` through `ctypes`, loaded on the click and never at start-up. Not
  `Get-AuthenticodeSignature`: that is the same call behind half a second of PowerShell, and
  this module starts no process but the installer. **The name is what is pinned, and the
  thumbprint is the second door**, because a thumbprint changes with every renewal and a copy
  that pinned only it would refuse every update after the certificate's next one -- with no
  way to be told otherwise, since the update is what would tell it. Revocation is not checked
  there (a CA server that is down would stop every update); the elevation prompt that follows
  is Windows' own, checks it with its own cache, and is never suppressed. An update to a release
  before the first signed one -- reachable only through the feed override -- keeps the
  checksum alone, as `requires_signature` says.

**The feed can be pointed elsewhere to try the whole flow.** `PERFBOARD_STUDIO_RELEASES_URL`
(`updater.releases_url`) replaces GitHub's releases URL for the check, so a release nobody
published -- a local server or a `file:` URL holding a feed in GitHub's shape, assets beside
it -- can be checked, downloaded, verified and installed on a throwaway machine. The verification
is the same: the override moves where the feed is read from, not what is trusted.

**The release notes are read in the window.** `ReleaseNotesDialog` shows the release body with
`QTextBrowser.setMarkdown` and follows no link itself (`setOpenLinks(False)`): the text arrived
over a network, so a link goes to `open_url` only if `updates.is_web_link` says it is
`http(s)`, and a `file:` link in it is not for this window to open. It is not modal -- the news
can sit beside the board -- and carries the strip's action, so reading is not a dead end. The
notes are English: the release body is built from `CHANGELOG.md`, which stays English with
`docs/`; a Turkish section in the release body would be one hand translation per release.

**An available update shows in three places, and the strip is where it happens.** The header's
pill (`HeaderBar.set_update`, beside the search) and Home's card (`Home.set_update`) say a newer
release exists and open the notes or press the same button; progress, the checksum result,
problems and Install itself are the strip's. They all follow one function,
`MainWindow._update_action` (`"download"`, `"install"` or none while a download runs or this
build cannot install itself), so they cannot disagree about what a press does. Hide removes all
three and remembers the version; closing the strip after a download removes only the strip, so
the way to install stays.

**Nothing runs by itself and nothing runs from a constructor.** The check starts from
`main()` through `QTimer.singleShot` after the window is shown, or from the Help menu —
never from `MainWindow.__init__`, which is what keeps a suite that builds a great many
windows off the network (`test_building_a_window_checks_nothing`). The first run asks
before the first request, so `updater.stored_preference` has **three** states: `None` is
"nobody has been asked", which is not "said no". Announcements land in a strip above the
board rather than a dialog, because a modal over a board somebody is routing gets
dismissed unread; Hide remembers **that version only**, so the next release is still
announced.

## Several boards are one document, and each is seen alone

A system -- a supply board, a controller board and the cable between them -- is ONE `.perf`:
`doc.boards` holds every board after the first, and the design (`parts`, `nets`, the sheet)
is shared by all of them, as one circuit drawn once. Not a folder of `.perf` files with a
harness file beside them, which was the other option weighed: there the design is split
before it is drawn, a net that crosses two boards is two nets and a line in a third file,
and adding a cable is three documents, three buses and no single undo step. The user chose
one document from the two, rendered as mockups, on 2026-11-04.

**The first board keeps the fields it has always had.** `board`, `components`,
`conductors`, `cuts`, `mountingHoles`, `edgeConnectors`, `boardNotes`, `heightLimitMm` and
`bodyClearanceMm` at the top of the file are the first board, exactly as before, and
`boards` is omitted when it is empty (the `stripAxis` rule). So every single-board file,
all fifteen golden fixtures and every example are byte for byte what they were, and
`DOCUMENT_FORMAT_VERSION` does not move. An `ExtraBoard` carries the same fields under an
`id` and a `name`, and which board a part is on is which list holds it -- no per-part field,
so no single-board file grows one. The first board's id is `system.FIRST_BOARD`, which no
extra board may take.

**Each board is seen alone.** The engine reads `doc.board`, `doc.components` and
`doc.conductors` some six hundred times, from DRC to the router, the placer, stripboard, the
guide, both renderers and the STEP export, and every one of them is right to assume ONE
board. Teaching each of them "which board?" would put the differential proof at risk in
every one. Instead `system.board_document(doc, board_id)` returns the single-board document
they already understand -- that board's own fields, the shared design, and no other board --
and `system.merge_board(doc, board_id, seen)` writes a changed view back: that board's fields
from the view, the shared design from the view (a part placed on that board leaves
`doc.parts`), every other board untouched. `test_system.py` holds the round trip exact for
every board of a document, and holds a change to one board to leave the others as they were.

**A board is called one thing everywhere** (`system.board_title`). Its own name when somebody
gave it one -- `ExtraBoard.name`, and for the first board `boardName`, written only when set
so every single-board file keeps its bytes. Unnamed in a document of several boards, it is
its place among them, "Board 2", in the guide's phrasebook ("Kart 2"); unnamed and alone, it
is the document's name, which is all a board was ever called. The window's strip, the System
view, the guide, LVS's lines, the exports and the MCP server all ask that one function, so
the name cannot drift between them -- and `board.rename` on the first board sets its own name
beside the document's, rather than renaming the document. Not `board_label`: a board label
is already the text printed on a board (`board_notes`).

**One id space, one set of references.** Component, conductor and part ids are unique
across the whole document and references across every board and the design, because a net
node is a `(ref, pin)` and has to name one pin in the system. `persist` refuses a
duplicated id or board id at load, as it does on one board; a duplicated reference is a
warning, as it is on one board.

**A command is done on a board, not taught about one.** `board.on` takes any board command
as it is dispatched on a board alone -- `type` and `payload` -- applies it to that board's
view and merges the result back, so one step goes on the one undo stack whichever board it
was on, and the journal says which board. A `board` field on every payload was the other
way: sixty payloads, and every command's own lookups widened to the system. Two things a
single board cannot see are checked on the merged document instead: a reference now on two
boards (`duplicate-ref`), and an id now on two. The id generator reads every board, so an id
it hands out is new to the whole document. `board.add` refuses a board exactly what
`board.set` refuses, by asking `board.set` itself; `board.delete` takes the board's parts back
into the design wired as they were (`component.unplace` on each), and the first board, being
the document itself, cannot be deleted. Every command is one of three (`commands.command_scope`): the
system's (`board.*` and `cable.*`), the design's (`DESIGN_COMMANDS`: the nets, the sheet, the
design's parts, the document's name), done on the document itself because on one board's view
a symbol whose part is on another board belongs to nobody -- `board.on` refuses them -- or a
board's, every other one. `test_system` holds every registered command to one of the three.

**A cable is the system's, and its ends resolve.** `doc.cables` joins a connector part on one
board to one on another, wire by wire (`CableWire`: a pin at each end, a colour, a gauge), and
belongs to no board: a board's view holds none, and the merge takes them back from the
document, so no board command can change one. Its ends name parts by ID, which a rename and a
move between the board and the design both keep. CLAUDE.md's rule decides what is refused:
an end on a board or a part that is not there, a cable back to the same connector, two wires
on one pin, no wires, a reference another cable or part holds -- refused by `cable.add` and
`cable.update` (`system.cable_problem`), and by `persist` at load, the same function asked:
one fact, two consumers. A board command whose result leaves a cable to nowhere -- the
connector deleted, taken off the board, its board removed -- is refused naming the cable.
Whether a wire's pin is a pin of its part is NOT refused, and that is the same answer the
document already gives a net: only the footprint registry knows a part's pins, a command has
no registry (`CommandContext` holds `next_id` alone, so a journal replays byte for byte), and
a file is opened under whatever version of the registry the reader has -- a package swapped
by `component.update`, or a footprint regenerated with fewer pins, puts a wire on a missing
pin with no command able to see it. ERC's `pin-not-on-part` says it, for a cable wire as for
a net ("W1 lands on J2 pin 5, which conn-2 does not have"), and no new rule was made for it. A
wire joining two different nets is a design mistake the document can hold, so LVS reports it
and nothing refuses it.

**A command dispatched on the document itself is checked against the system too.** Every
host has always dispatched `component.move` and the rest with no board named, and on a system
that is the first board's fields, as it always was. But it is not the first board ALONE: a
plain `component.delete` of a cabled connector would leave the cable to nowhere, and a rename
to a reference the second board holds would make one name for two parts. So every board
command is registered inside `commands._OnTheSystem`, which, when the document has another
board or a cable, runs the same check `board.on` runs after its merge. On one board it is the
command, untouched. The check refuses only what the command MADE (`_assert_one_system(before,
after)`): a duplicated reference is a warning at load, on one board or several, and a file that
opened with one must not then refuse every command.

**A cable's wires are paired by net, and a part moves between boards in one step.** Add Cable
asks only for the two connectors, a reference and a length: `system.pair_by_net` gives a pin of
each on the same net a wire, and what is not certain -- a net with no counterpart, a net on two
pins of one connector -- is left unpaired and said, never guessed, because a guessed wire is a
crossed cable nobody chose. It is laid as one `cable.add`. Moving a placed part to another
board is one `component.moveToBoard`, a system command, behind dropping its symbol on the board
in front and the part's Move to Board ▸ submenu (the boards' names standing alone there, so no
name takes a suffix). The copper that ran to it on its old board -- its lead bends, a conductor
ending in one of its pin holes, a solder run across one -- goes with it rather than being left
ending in an empty hole; which copper that is takes the footprint, so the caller names it
(`occupancy.conductors_touching`), as `component.deleteMany` takes the copper chosen with the
parts. A cable fitted to the part follows it to its new board. Both were found missing by
walking the whole flow as a new user would, offscreen in Turkish.

**LVS of the system joins the boards' islands through the cables.** `lvs.run_system_lvs` takes
each board's islands from `connectivity` on that board's own view -- unchanged, so a board
still knows nothing of the others -- and unites the island holding a wire's `a` pin with the
one holding its `b` pin. A design net left in more than one joined island is an open, named
with the boards it is split across, because "add a cable wire" and "route the board" are
different fixes; one joined island holding two nets is a short, which is also exactly how a
cable wired pin 1 to pin 2 shows up. Pins of parts on no board are left out: the design is
asked about them, not the copper.

A cable wired across is said as itself (`lvs.crossed_cables`): one finding per cable, naming
the wire by the colour the harness cuts it in -- its own, or its net's (`wirecolour`, moved
under LVS for this) -- and what it lands on what, a swapped pair as one sentence ("W1's yellow
and black wires are swapped"). The shorts and opens the crossing alone explains are not said
again in the boards' words, and the System view draws that cable in the danger colour. A
crossed pair used to read as two shorts and two opens, none of which named the cable.

`lvs.run_lvs` itself answers for the system when the document has another board or a cable,
so the window, the MCP server, `--headless` and the guide all get the system's verdict
without one of them having to know. Each board is checked on its own view with only its own
pins (a net split or shorted ON that board, said with the board's name), a part on no board is
reported once rather than once per board, and the cables' opens and shorts are added unless a
board already said the same about the same nets -- "route Remote" is the fix to say first.

**The harness is built from the system, after the boards** (`harness.build_harness`). The
build guide is a board's, handed one board's view like every single-board module, and a cable
is the system's -- so its part of the build is worked out in a module of its own, from the
whole document, and comes after every board is built: a cable is fitted to connectors that
are already soldered. Per cable: the wires cut to the cable's length and a stripped end at
each end, or "cut to fit" when no length is given, since a guessed number in a cut list is
worse than none; each wire the colour and gauge every other wire of its net gets
(`guide.net_colours`, `wiregauge.cut_gauge_awg`) unless the cable says; each end named by its
board, connector and pin; and the checks -- each wire end to end, each neighbouring pair on
different nets kept apart -- all blocking, because they are the last thing before the system
sees power. It is part of the guide: `Guide.harness` carries the cables, the window adds the
system's harness to the guide of the board in front -- so every board's guide ends with the
same harness -- and the exports give it a section after the board's phases and a cut-list row
per cable wire; with no cable it is empty and left out of every export, so no single board's
guide moved. Every sentence is the guide's phrasebook (`test_phrasebook` reads `harness.py`
too), and every board is called what `system.board_title` calls it, so the harness, the strip
and LVS's lines say one name.

A board's guide therefore measures only that board's pins (`guide._measured_here`). The view
carries the system's nets, and its continuity chain and isolation pairs were drawn from them
whole: the relay board's guide in `examples/relay-and-supply.perf` said "probe C1.1 and
C102.1" with C102 on the supply board, a measurement nobody can make, and the chain's link
between the two pins either side of it went missing. Each net is narrowed to the pins of
parts the view holds -- placed or still in the design, so a single board's guide is what it
was -- and what crosses is the harness's to check. `test_a_boards_guide_measures_only_what_is_on_it`
holds it on the example, and the relay board's guide there is the 68 checks nano-relay's is
alone.

**Every reader of the circuit reads every board; every reader of the board reads one.** The
projection is right for a board's questions and wrong for the circuit's: on one board's view a
part on the second board is neither placed nor in the design, a reference nothing defines.
The first reader found that way was ERC, which would have called every net reaching the second
board `part-not-defined`, and the guide counts ERC's errors before it writes a step. So the
readers were audited, and each is one of three kinds:

| Kind | Reads | Readers |
| --- | --- | --- |
| The board | one board's view (`board_document`); the window's is `MainWindow._shown_board` | DRC, the router and planners, the placer, stripboard, occupancy, connectivity, ratsnest, the guide, both renderers, the STEP export, `--headless`'s renders; in the window the DRC and ratsnest refresh, the selection, Properties, the Inspector, Place All, Auto-place, the empty-board hint, a drop on the board |
| The circuit | every board through `system.py` (`circuit_parts`, `every_component`, `placed_components`, `references_in_use`) | ERC, LVS, the sheet (`schematic`), `catalog.free_reference` and `view2d.next_reference`, `assert_ref_free` and `part.add`'s id, a symbol move, the supply names a net takes, `design_on_a_new_board`; in the window the Parts list, the palette and Go to Part, the step bar's counts, a click or menu on a symbol, `_id_of` / `_ref_of_id`, what a document opens on; in MCP the status, `list_components` and a part looked up by reference |
| The design | `doc.parts`, `doc.nets`, the sheet | the netlist, the sheet's layout, the step bar's "not on the board yet" -- a part placed on any board has left `doc.parts` |

**The board in front is picked from a strip in the Board panel** (`ui.boardstrip`): "System |
Controller · 6 x 8 cm | Supply · 3 x 7 cm" and "+ Add Board", shown only when there is a second
board, so a single-board window does not change by a pixel; until then Add Board is in the
Board menu and the palette. Its own row inside the panel, not beside the step bar, whose fit is
chosen from the width it is given. Three candidates were rendered into the real window at
1280 x 720 in both languages and the user picked this one: a fifth view tab elided to "Syst…"
there, and a board chosen from the title was a dropdown nobody would find. System, the strip's
first entry, is the boards drawn as the Board panel draws them and the cables between them in
their wires' colours (`ui.systemview`); double-clicking a board opens it.

**A cable in the System view runs round the boards, as it does in 3D.** It was first one curve
from pin to pin, which in the two-board example ran across the whole relay board and its Nano to
reach the supply while the 3D drew the same cable going round. `cable_route` takes it out of its
board by the edge nearest the connector, the shortest way round every board's frame at
`CABLE_CLEARANCE_MM` (a visibility graph over the corners of the grown frames), and into the
other board by its nearest edge; two connectors facing each other are joined straight. The cable
is routed once, down its middle, and each wire is a parallel offset of that route
(`offset_route`). Giving each wire its own clearance round each board was the first attempt, and
it crossed the wires the first time the cable turned the other way round a second board. Where
the two connectors put their pins in opposite orders the wires change sides once, as they gather
into the connector -- the half-twist the real cable has there. `tests/test_system_view.py` holds
a cable to a board only between that board's connector and its edge, and its wires to crossing
nowhere else.

**System has editors, and a click on it is a selection.** With System in front, Properties is
the system's -- the document's name, its boards and cables, Add Board and Add Cable -- and a
click on System picks a board (its own name through `board.rename`, its size, Open, Remove
Board) or a cable (reference, ends, each wire pin to pin in its harness colour, length, note,
Remove), as `inspector._SystemEditor`, `_SystemBoardEditor` and `_CableEditor`. The pick is
the window's (`MainWindow._system_selection`), handed to the view to draw, so it survives a
redraw; a pick the document no longer has -- removed, or undone away -- is the system again.
A cable is picked by its STROKE, never by its item's shape: an open curve's shape is also the
area under its sag, which lies over the boards it joins, and a click on a board there took the
cable. On a board of several, the board editor's Name is that board's own, empty with its place
("Board 2") until somebody names it, and the header says which board is in front, or System,
beside the document's name; on one board neither changes. An extra board with nothing on it
says how a part reaches it every time, not on a first start only: the first board's way in, the
step bar's Place on the Board, is not this board's.

**The System is drawn in 3D as it is in 2D.** With System in front, the 3D panel shows every
board at once, laid out by the row the System view lays them out by (`system.board_row`: the
document's order, left to right, 25 mm of bench between two substrates, every top edge on one
line), so a board is in the same place in both panels. Each board is built by
`view3d.populate_renderer` from its own view, exactly as when it is in front, and moved into
place whole -- `AddPosition` on each of its actors, which is right because no actor here
carries a user matrix that would turn the offset with it. One way to draw a board, so it looks
the same in front and beside another. What the System adds is the cables
(`view3d.build_cables`): each wire a tube from its pin to its pin, in the colour the harness
cuts it in (`wirecolour.net_colours`, through the insulation table the board's own wires are
drawn from), out of a crimped DuPont shell over a pin header's pin, out of the mouth of a
side-entry screw terminal, out of the top of anything else. A crossed cable is drawn as it is
wired, its colours landing where they land: this view shows what will be built, and the System
view and the checks say what is wrong with it.

**A cable hangs, and is drawn as long as it is** (`view3d._rope`). The first drawing was one
cubic arch over the top from end to end, a picture of which pin goes where and of no length at
all. Three shapes were rendered on a two-board system and the user picked the third: out of
each socket straight for `CABLE_LEAD_MM`, then a rope under its own weight that comes to rest
on whatever is under it -- a part's box, a board, the bench -- with its sag chosen so the wire
drawn is the cable's `length_mm`. The other two were the arch, and the same rope hung to a
fixed depth whatever the cable's length. The rope is not relaxed node by node, which took
thousands of passes in the prototype: with `w = z - g i^2` a free stretch is straight, so the
hanging rope is the upper concave hull of the floor shifted the same way, found in one pass,
and the sag that gives the length is halved for. A wire's stiffness is one linear solve
(`_stiffness`) with the lead-outs held, so it leaves its shell straight and bends over
`CABLE_BEND_MM` rather than kinking where it comes off a part's edge. Smoothing pulls a wire
into the part it comes over, so where it does the rope is lifted by as much and smoothed again
(`_ROPE_LIFTS`); the plan is smoothed first and the floor taken under it, because smoothed
together a node slid off the part that held it up and the wire dropped there in a step. What
it rests on is the box of every actor the boards were drawn with, widened by the wire's radius
(`populate_system_renderer` hands them over; built bare, as the tests do, it rests on the
substrates alone), and no point of it past the lead-outs is inside one -- a test with every
part's box says so. A cable longer than hanging can use lies on the bench and bows the rest out
sideways, and where is tried rather than assumed (`_slack`): the straight path, off each board
by its nearest edge, or off each board by its back edge and along the bench behind the whole
row -- or in front of it -- each bowed over a stretch of it on the bench, to either side, and
the one with the least wire over a board drawn. The first try bowed the straight path over
its longest stretch of bench, which behind a board pointed the bow forward and laid the slack
across the board's parts. Where the wire comes to lie over the edge of another part its length
steps, so the halving keeps the closest it saw, within a few per cent. A cable with no length,
cut to fit, hangs a span's depth onto the bench. The camera frames the boards and leaves the
cables out of the fit (`CABLE_ACTOR_NAME`): fitted, a long cable's slack shrank the boards to
a corner of the panel, and it may as well run off the frame.

**A cable too short for the row is said, not refused and not red.** A cable given a length less
than the distance between its ends in the row (`system.cables_short_in_row`, pin to pin in a
straight line) is drawn pulled taut between them, in its own colours, no longer than that. The
System's status line says it beside the counts, and `get_system_info` lists it as
`short_in_row`, both as information: the row is where this view puts the boards, not where
they will sit -- it is computed from the document's order and not saved -- so a cable short
in the row may be exactly right on the bench, and a rule about it would fire on a picture.
There is deliberately no `cable-too-short` rule. It waits until a board's position in the
system is saved in the document; then the distance is a fact about the build and the rule
belongs with the others. Do not add it before. The taut drawing and the note are also not
quite the same threshold: the 3D's taut length runs up out of both shells and over the parts
between, so a cable a few millimetres longer than the straight span can still be drawn taut
without being listed.

The camera is framed again when what is in front changes -- System to a board, one board to
another -- because that is a request to look at something else, as opening the panel is; an
edit still never moves it. A click in the System's 3D picks a board or a cable as a click in
the System view does, through the same door (see "A click in 3D is a third door to the same
selection"). The assembly bar is disabled there, a build being one board's.

**The window's bus shows the board in front** (`boardbus.BoardBus`). It is the one
`CommandBus` of the system -- one undo stack whichever board a step was on -- whose `document`
is the board in front alone and whose `dispatch` sends a board's command through `board.on` for
it, and a design's or the system's to the document. So the scene, the 3D view, the guide,
placing and routing, written for one board, read `self.bus.document` and are right; what reads
the whole system -- saving, autosave and recovery, whether the window is modified, the sheet,
the Parts list, the palette, the step bar, ERC and LVS -- asks for `system_document`, which every
bus has. On one board `document` is the very document, so no single-board window changes.

A gesture on a symbol whose part is on another board than the one shown (a drop, Properties,
Rename) is answered in the status bar -- "JB is on another board: Remote." -- rather than dropped;
taking it back into the design needs no view of its board and goes through `board.on`.
`tests/test_system_readers.py` holds each reader of the circuit on a document of two boards,
and finds the pattern that produced the bug by reading the sources: a function reading a
document's `components` and `parts` together is a reader of the circuit, unless
`BOARD_READERS` names it with the reason it reads one board.

## A start is paid for in breadth, and it is measured A/B

How long the window takes to appear is measured on the FROZEN build (PyInstaller in the clean
3.12 venv, as `release.yml` builds it), launch to the main window's handle, two builds
alternated run by run, fifteen each, wall time and the process's own CPU time at that moment.
Alternated because the machine is never quiet: in a team session there are a hundred other
Python processes, and a number measured on its own says as much about them as about the build.
Read the differences, not the absolute figures -- 0.22.0 measured 580 ms on a quiet machine
and 812 ms on a loaded one, in the same week.

Measured this way, 0.23 (at the lazy Inspector, 01de1b8) appears about 180 ms after 0.22.0
did, of a regression of about 290 that the lazy Inspector had already cut by 110. Profiled
from source in the same venv -- the phases of a start, `-X importtime` and a cProfile of
`MainWindow()`, against 0.22.0 -- the difference is BREADTH, not one culprit:

| Where | 0.23 over 0.22 | What |
| --- | --- | --- |
| Importing `ui.main` | +83 ms | nineteen modules 0.22 did not have (`helpcards` 12, `designer` 7, `inspector` 6, `boardfamily` 5, `header` 4, `emptystate` 3, a dozen at 1-2), and `theme`'s own import +8 |
| `MainWindow()`, on the path to the window | about +140 ms | the Library's tree +35 (more catalogue rows), the canvas tools +24, the Build Guide dock +21, the Schematic dock +14, the menu +13, and the comma-is-a-point filter: a Python call on every one of 11 312 events while the window is built, and on every event after |
| `MainWindow()`, deferred | about +65 ms | Inspector and Properties, built after the window appears since 01de1b8 (`defer_properties`) |
| `offer_home()`, a blank start | +44 ms | the Home dialog 28, reading every example for its one-line summary 17 |

Two things in the profile are not costs to chase. The first text laid out pays about 230 ms
for the font database in both versions; 0.23 only moved it from the board's empty hint to the
central hint. And one footprint took 20 ms under the profiler where all of them build in under
a millisecond alone -- a stall, which is why a single profile is never the evidence for a fix.

What was weighed for 0.23.0 and left for 0.24, as one startup pass agreed with the window's
owner: the comma filter on the number fields rather than the application, with a test that
every `QDoubleSpinBox` the window can make -- the Inspector's lazily built editors included --
still takes a comma, because a per-widget install that misses one turns 2,28 into 228 without
a word; `designer` and `helpcards` imported when first used; Home's examples read after it
shows; and the Build Guide, Schematic and canvas tools built when first shown. Together they
were estimated at 40-60 ms, and the lazy docks at most of the rest: not a difference a user
notices on its own, and not a risk worth taking the week of a release.

**Done for 0.24, and measured the same way: 79 ms.** Fifteen interleaved starts of each
frozen build, 0.24 against 0.23.0: the window's handle at a median of 806 ms against 885
(wall), the process's CPU time at it 797 ms against 859 -- more than the 40-60 ms estimated
for the first three items alone, as the lazy guide was expected to add.
What went in: `ui/numberbox.NumberBox`, the comma filter on each number field, with
`test_no_number_field_is_made_as_a_plain_double_spin_box` reading the sources for a
`QDoubleSpinBox(` made anywhere else and
`test_every_number_field_the_window_can_show_takes_a_comma` typing into every one the window
can make, Add Cable's length included; the Build Guide's panel built through properties the
first time something asks for it (`MainWindow.guide_built`, the dock itself made at once
because `restoreState` matches docks by name); `helpcards` hung on the first F1, Shift+F1 or
glossary request (`_hang_help`); `designer` imported when it opens; and Home given its
examples on the event loop's first turn after it shows. A subprocess test
(`test_a_start_builds_neither_the_guide_nor_the_help_and_imports_no_designer`) holds the
first three, since every other test process has imported everything. The Schematic dock was
left as it is: a blank start puts the sheet in front, so it is filled while the window is
built and building it later would save nothing on the start that matters most.

## A part on the solder side is turned over, not reflected

A part goes on the solder side by being turned over: half a turn about an axis in the board's
plane, which reflects its pin pattern seen from above AND puts its body below the board.
`ComponentInstance.mirrored` was only the first half -- the pins reflected, the body still
standing on the component side in 3D, in DRC, in STEP and in the guide -- and twelve of the
fifteen golden fixtures carry a mirrored part, dumped by the original engine with exactly that
meaning. So the face is its own field, `ComponentInstance.side` (`BoardSide`, "top" or
"bottom"), left out of the file at "top" (the `stripAxis` rule): every fixture, example and
saved board keeps its bytes and its findings, and a mirrored part on the component side stays
legal. `DOCUMENT_FORMAT_VERSION` does not move (see "Two version numbers"): no older file needs
migrating, and 0.23 opening a newer file ignores `side` with its "Unknown property" warning and
keeps `mirrored`, so the holes stay right and only the body's face is lost.

**One command sets both.** `component.setSide` sets the face and the reflection together --
"bottom" sets `mirrored`, "top" clears it -- because a part below the board with its pins
unreflected is not a part anyone can hold, and two commands would leave the board between them
for an undo step. Setting rather than toggling is what lets a board drawn before this, with a
part mirrored to mean "from the solder side", be moved there without its holes moving.
`component.setSideMany` is the group's one step, as `rotateMany` is.

**It turns in its own holes.** The first version reflected the pins about the part's anchor,
which is what `mirrored` does on its own: R1 on `ne555-astable`, at half a turn, went from
T6/Q6 to T6/W6 and its second lead left its net. A part pushed through from the other face
goes through the same holes, so `commands.turned_over` turns it about the centre line of the
holes its pins take, running along the pin rows: along x when the pins take fewer distinct
rows than columns, along y when fewer columns, the longer span on a tie. The new rotation and
anchor are closed-form -- a reflection in the board's frame is one more mirror and the
rotation run backwards -- and since the axis depends only on the holes, which the turn
keeps, turning back lands exactly where the part started. For every footprint whose pins lie
on one line, the axis is that line and no pin moves
(`test_a_part_with_its_pins_in_a_line_turns_over_in_its_own_holes`, over the registry and
every catalogue part). A two-row part has no such turn: a DIP's rows swap in the holes it
took, and a relay's pins land in others. That is said in the command's description, so the
undo label, the status line and the MCP result all carry it ("Move U1 to Solder Side: its
rows of pins swapped sides, so its wiring needs redoing"), and DRC and LVS show what to
re-route. A part already mirrored on the component side is the exception that moves no hole:
it was drawn as seen from below, so only its face changes. `component.mirror` refuses
to unmirror a part on the solder side (it is mirrored by being there; move it back instead),
and so does every place command asked for "bottom" with `mirrored` false. A file that says so
anyway is not refused: `persist` mirrors the part and says it did, because the file has only
one meaning and refusing it would lock somebody out of their own board. A solderless breadboard
refuses the solder side (`no-solder-side`): its holes are in plastic with clips under them, and
there is no underside to put a part on. A solderable breadboard is copper, soldered like any
board, and allows it.

**Bodies meet only on their own face.** Rule 1 (`component-body-overlap` and the body
clearance), `under-module`, `jumper-under-body` and `terminal-entry-blocked` compare a pair
only when both parts are on one face; `fits_under` and `_check_under_module` read `side`, which
`mirrored` was standing in for. `occupancy.body_covers(hole, side)` takes the face, and the top
jumper asks "top". `component-too-tall` measures the component side only: `height_limit_mm` is
the case's room above the board. `heat-proximity`, `component-overhangs-edge` and the
mounting-hole clearance stay face-blind on purpose: a hot part heats the board through its pads
on both faces, and an edge or a screw head is in the way whichever face a body is on.

**Two rules only a solder-side part has**, both in `PYTHON_ONLY_RULES`, with
`test_no_fixture_has_a_part_on_the_solder_side` saying why no fixture can fire them:

- `copper-under-body` (warning): `jumper-under-body` turned over. Copper on a face under a body
  on that face that is not its own: a solder trace, a bare or insulated wire or a lead bend on
  the solder side under a part there, measured like the jumper on the holes strictly between its
  ends, so copper ending at the part's own pin is how that pin is wired. And another part's
  JOINT under a body on the face it is soldered on (`drc.joint_face`): a component-side part's
  joints are on the solder side, and a solder-side part's are on the component side, where a
  body standing over one hides it the same way.
- `joint-under-body` (single-sided boards only): a solder-side part's leads come out on the
  component side, where a single-sided board has no copper, so each joint is made on the solder
  side beside its own body. A body SEATED on the board (`SEATED_ARCHETYPES`: a chip, a relay, a
  header's moulding) over its own pins leaves the iron no way in, and that is an error. A part
  standing on its leads -- an LED, a sensor -- is built with its leads left long
  (`SOLDER_SIDE_LEAD_MM`), and that is a warning saying so. This is decided by archetype, not by
  plan view: two footprints with the same outline over their pins are one buildable and one not.

**The router refuses, where DRC only warns.** The trace search and every wire candidate keep
from under a solder-side body, as top jumpers keep from under a component-side one; the ends
are exempt, so a trace reaches a solder-side DIP's pin. It refuses rather than prices it,
deliberately: copper under a fitted part is hidden for good, an autorouter has no reason to lay
it when there is a way round, and a refusal moves no cost, so `DEFAULT_ROUTER_COSTS` and every
golden route stayed as they were. DRC warns rather than errs because a person may lay it by
hand on purpose, and the guide's order -- that copper first, the part last -- makes it
buildable.

**The placer stays face-blind about overlap, deliberately.** `_beneath` reads `side`, as
`fits_under` does, so a part is under a module only on the module's face. But
`_Scorer._pair_terms` still keeps two courtyards apart across faces, where rule 1 lets them be:
two courtyards overlapping on two faces nearly always put one part's joint under the other's
body, which `copper-under-body` names, and the placer has no term for that. Keeping them apart
costs density on a board crowded on both faces, not correctness. The under-module walk in
`test_under_module.py` pins it: on the solder side the placer counts at least every pair the
same part mirrored on the component side would have been named in.

**3D and STEP turn the body over.** A half turn about the board's y axis is x -> -x (the pins
`mirrored` already reflects) and z -> -z. `view3d.build_component` builds the part as it stands
on the component side, unmirrored, and gives every actor the same user transform
(`turned_over`): half a turn about the line through the anchor, in the board's middle plane,
along the part's rows. It is a rotation, so the mesh keeps its winding and is lit from outside,
which a reflected actor is not (see `_reflected_x`), and it is applied last, so the exploded
view's lift turns over with the part and drops it away from the board.
`step_export._part_solids` reflects the same solids in the board's middle plane, so STEP is
still the bodies DRC measured. `test_solder_side.py` holds both to the mirrored part on the
component side: the same footprint, the height on the other side of the board.

**The guide fits solder-side parts last in phase 7.** Phase 6 turns the board over for its
traces and bare wire, and phase 7 lays the insulated wire; a body on that face would stand over
copper it hides, so the solder-side parts come after phase 7's wires, lowest first, and a check
on a net they finish waits for them (`late_parts`). Phase 7's title and summary say so only
when the board has one, so every golden guide keeps its words. Their step says to push the part
in from underneath, and where to solder it: on the component side, or beside the body on a
single-sided board. A part mirrored on the component side keeps the old note. `PartStep.side`
carries the face, out of the JSON at "top".

**MCP.** `set_component_side(ref, side)` dispatches `component.setSide`, and `place_component`
and `place_parts` take `side`. It replaced `mirror_component` one for one, so the tool count
did not move: `mirror_component`'s only documented use was "put a part on the solder side",
and after this it would have produced a part reflected on the component side -- exactly the
wrong part, from a tool an agent had every reason to trust.

## A plated hole is one piece of copper, so the second face is mostly for wire

Wiring on both faces (#14) came in four steps -- the document, the checks, the router, the
guide -- and MCP after them, each landed on its own and each keeping every golden's bytes:
no fixture holds solder on the component side or a net that prefers a face
(`test_no_golden_fixture_has_copper_on_the_component_side`).

**The document.** `SolderTraceConductor.side` is a `BoardSide` where it was only "bottom", and
`Net.preferred_side` is None, "top" or "bottom", written as `preferredSide` only when it is not
None (the `stripAxis` rule). `conductor.add` accepts a top trace where
`model.has_component_side_copper` says the component side has pads -- a pad-per-hole board
that is not single-sided, or a solderable breadboard -- and refuses it elsewhere as
`no-copper-on-face`. A file holding one on such a board still opens, as a conductor off the
board does, and DRC reports it (`no-copper-on-face`, in `PYTHON_ONLY_RULES`). Solder only: a
wire on top is a `top-jumper`, its kind says its face (`commands.wire_side`), and its ends are
soldered underneath, so no board refuses one. `DOCUMENT_FORMAT_VERSION` stays 1: 0.24 stops
on a top trace with its own `must have side "bottom"` message and ignores a preferred face
with an "Unknown property" warning, which the CHANGELOG says.

**The physics, which sets what the router can buy.** A plated hole is one piece of copper:
solder on either face of it is on both pads, and two orthogonal grid traces can only meet in
a hole. So traces on opposite faces cannot cross any more than traces on one face can, and the
"second routing layer" a printed board has is not there. What does differ by face is the
bodies -- component-side copper goes in after the parts, so `copper-under-body` measures a
top trace against the bodies on its face -- and the wires: a wire on top lies across none of
the solder side's joints, ends and wires. The first router run put GND on top of the ne555
and laid a signal's bottom trace through GND's holes; LVS found the short, because the hop,
plain and wire searches asked only about the bottom face's copper. `occupancy` now blocks a
top trace's holes on the bottom as well, and
`test_a_short_through_the_plating_is_found_not_only_avoided` pins the same physics from
outside the router: two nets' traces soldered into one pinless hole from opposite faces are an
LVS short.

**The router.** `RouterOptions.faces` is "solder" (every golden route) or "both". With both
faces in play the trace comes from an A* over (hole, face, heading): the turning search's
moves on each face, plus a move to the other face in the same hole -- free through a pin of
the net, `RouterCosts.face_change` through an empty hole (a via), never through another
net's pin. A net's preference is a PRICE, `off_face_step` on every step off its face, never a
rule, so a blocked face is still left (and, since the follow-up below, a RANK among a
connection's candidates); a net with none pays `component_face_step` on top, so
it stays underneath. Measured: with no net preferring a face, "both" lays the solder plan to
the conductor (`test_one_face_is_the_default_and_both_faces_with_no_preference_stays_underneath`),
which is the physics above showing through. The face's real gain is the second candidate, a
wire along the grid on the component side: the grid-wire search run on that face's sets, lying
across no pin (the lead stands there) and under no body, so it is never squeezed under a part
however tall. A bare wire over the top was tried and never chosen, so it is not offered, and
`component_face_wire` from 0 to 4 gave the same plans.

**No copper on the component side at a pin its own seated body covers.** The first showcase
was arduino-io-shield, where one wire went over the top and the tallest stack underneath
dropped from 2 to 1 -- and that wire ended at K1, a pin of J1's header under the header's
own plastic, which no iron reaches once the header is in. The NE555 board did the
same with a trace into its header's middle pin when GND preferred the top. One answer serves
everyone: `OccupancyIndex.covered_pin(hole, side)` is the part whose OWN body covers its pin on
that face, and whether the body is seated (`model.SEATED_ARCHETYPES`: a chip, a header, a
terminal block, a switch -- not a part on its leads). The router's two-face search never
starts, ends, passes or changes face onto such a pad on top (`_pad_open`), the wire-over-the-top
candidate refuses an end there, DRC's `copper-at-covered-pin` reports hand-drawn copper there
(an error under a seated body, a warning for a part on its leads, which can be fitted with
them long), and the guide puts the same words first on the step. The same holds on the
solder side for a part turned over onto it, whose joints are made on the component side:
0.24 let solder-side copper at such a pin through, because `joint-under-body` asks only of a
single-sided board and `copper-under-body` leaves out copper that ENDS at a part's pin. There
the connection is given both faces whatever `faces` says, and every candidate a single-face
strategy found is dropped if it touches a closed pad (`_lands_on_a_closed_pad`). On a board
with no component-side copper nothing is recorded, since the part has no other face and
`joint-under-body` names the part. A pin ON a body's edge is
beside it: a DIP's box runs along its pin rows and lands a few ulps either side of them once
placed, and measured strictly one row of a DIP was "under" it at some anchors and not at others
(`PIN_UNDER_BODY_MARGIN_MM`, `test_a_dips_pins_are_never_under_its_own_body`). Measured
afterwards, the second face buys arduino-io-shield nothing -- every wire it might lay over the
top ends under a header's plastic -- and on atmega328-relay 1 of 58 goes over, for 5 mm and 2 bends less
and no change in the stacks (`test_the_shields_wire_over_the_top_was_a_joint_nobody_could_make`,
`test_a_wire_over_the_component_side_lies_across_no_pin_and_under_no_part`).

**A trace on the component side pays more for a pin of another net beside it.**
`RouterCosts.component_face_risk` (6) is charged on top of `proximity_risk` for each such hole
a top trace passes or ends in, in the search and in pricing the candidates alike. Top copper
goes on after the parts (the guide's phase 7), so the iron reaches between bodies and a bridge
there is found last; without it, GND preferring the top on the NE555 board ran a trace between
two header pins of other nets rather than lay a wire over the top for 1.6 more, and the sweep's
24 warnings with GND on top came to 14; with this price and the rule above, 11; since the
follow-up below, 3.

**A net that prefers the top has both faces even under "solder".** The first version read a
preference only with "both", and a builder who set GND to the component side and ran Auto-wire
saw nothing happen until they found a global switch. The per-net choice is the more explicit
intent, so `_two_faces` is true for that net alone; "both" opens both faces to every net.
`test_a_net_that_prefers_the_component_side_has_both_faces_under_solder_and_only_it`.

**A preference is strong, but it buys no warning.** The reporter of #14 set GND to the
component side and still got most of it underneath, because a price only tips choices that
were close: the style families ranked ahead of cost, and the sweep picked the plan with the
least effort whatever face it used. Ranking the preference first in `route_connection` was
tried and put 29 of the examples' 54 GND connections on top -- with 38 vias and 41 DRC
warnings, mostly the solder-side traces of the styles it shifted, run beside header pins.
What stayed is three things. `_face_rank` sorts a connection's candidates as on the face
and clean, off it and clean, then any with a pad beside another net's (`risk_holes`), ahead
of the style and the price; a connection given up costs `off_face_link` (40) on top, which
carries the choice into the comparisons made between whole plans of a net. `VariantScore.key`
gates on the warnings and risk holes a plan adds, then on the wires it lays across a joint,
then on the connections it laid off their face, before effort. The first two once applied
only where some net preferred a face; they now hold on every board (see "Auto-wire is held to
a scoreboard"), and with no net preferring a face `off_face` is zero on every plan, so the
golden routes, which are one style's plans, did not move. And the wire over the top may end
in a free hole BESIDE a pin its body covers (`_jumper_landings`) and reach the pin with a
one-pitch offcut of bare wire underneath (`_stub`), which is how a builder runs ground over
the parts to a header. It is a wire and not a two-hole bridge of solder because R5' measures
every hole of a solder run, its ends too, against the pins around it, and beside a header
pin there is always one: as solder the stubs were ten warnings on the examples, as wire none. On the
examples, wired from bare as the window does, GND on top went from 5 of 54 connections to 16,
with 5 vias, 14 offcuts, 64 mm more wire and no warning (2 before; 13 with no preference at
all). Over the whole scoreboard with both faces open the warnings went from 11 to 3, for
429 mm more wire, and atmega328-relay's tallest stack from 4 to 5 -- the price of a gate
that puts warnings ahead of effort; with no preference every row is what it was.
`face_notes` blames a part only for a connection whose own pin it covers -- the
shield's note once named J2 for four connections when one ended under it -- says the rest
found no clear way (`"mixed"`), and names the parts reached beside, which is a note of its
own (`"kept"`) when the net kept its face, since the offcut is copper on the other side.
`nets_off_their_face` reads the document alone, for the window to mark a net wired before it
was given a face: Auto-wire keeps the copper it finds, so setting a face moves nothing.
`test_a_preference_keeps_every_link_it_can_on_its_face_and_buys_no_warning`,
`test_a_jumper_reaches_a_pin_under_a_body_through_the_hole_beside_it`,
`test_a_net_wired_off_its_face_blames_a_part_only_for_the_connections_it_covers`.

**Around it.** `autoroute` moves nets that prefer a face up behind ground, where a preference
is easiest to keep. `wiringstats.vias` are the pinless holes where top solder meets other
copper; `score_plan` counts them as `face_changes`, priced at the search's rate like its
other columns and zero on one face, and the scoreboard has a `via` column, `--faces` and
`--prefer NET=top|bottom`.

**Drawing by hand follows the view.** The window's drawing tools lay copper on the face being
looked at, and a flip turns the drawing over with the board. Draw on turns the board to the
face picked, with the same turn as Ctrl+F, since that is where the drawing will be, and the
banner names the face; picking the face in view does nothing. As an override for the face not
in view it left a builder drawing on a face they could not see. The first version made
Draw on a choice of its own, the solder side at every start, because the window opens on the
component side and copper that followed the view would go on top unasked -- but a builder who
turned the board over to look at the solder side and drew there found the run on the other
face, said only by a banner. Following the view, the face is the one on the screen. Which KIND
goes on the component side is `drawcheck.drawn_as`: a run on either face; an insulated wire
becomes a `top-jumper`, because DRC's `jumper-under-body`, the guide's phase 7 and the 3D arc
all know wire over the parts by that kind, and an insulated wire on top would be drawn flat
through the leads and never measured under a body; a bare wire never goes there, as the router
never lays one. A half-drawn path carries on across a flip, checked again on the new face,
unless it was carrying on a run from its end. A board with pads on one face has one face to
draw on, whichever is in view.
`test_what_is_drawn_goes_on_the_face_in_view_and_draw_on_overrides_it_until_a_flip`.

**The guide.** Component-side solder opens phase 7: after the parts, because solder in a hole
before its lead goes in keeps the lead out, and before the long wires, so the board is turned
once. Each via gets one line on the first step that lays the solder side's copper into it --
fill the hole until the solder shows on top, so the top run is soldered onto solder that is
there rather than onto a barrel nobody can see into -- and one continuity probe across it,
ahead of phase 7's net checks, so a hole whose plating did not take is found by itself and
not as a net that fails. Phase 7's title says so only on a board that has some, which is why
every guide golden, English and Turkish, kept its bytes.

## A finger is a place on the grid, not a part, and a rail is solder laid along it

Every stock board in `boardfamily` that has a strip has it OUTSIDE the grid
(`EdgeConnector.outside`): a solid finger in the border beside each outermost hole, with no
hole of its own. A rail is solder run along those fingers, and a bridge is the run from one
finger to the grid hole beside it. Both are ordinary `SolderTraceConductor`s, because the
finger is a CELL: the coordinate one step past the hole it stands beside -- col -1, col
`cols`, row -1 or row `rows` (`geometry.step_outside`, `finger_cells`).

**Why a cell and not an object.** Everything that reads copper already speaks hole
coordinates: connectivity joins along a path, occupancy blocks the holes a path lists, the
router keys its sets on them, DRC, the guide, `wiringstats`, stacking, undo, persist and the
MCP server name them. A rail object would have needed a second vocabulary in each of those,
and every one would have had to learn what a rail is. As a cell, a rail is a solder trace and
every one of them already knows that. Nothing is added to the file format either: a rail is
a solder trace whose path has a hole at col -1, so `DOCUMENT_FORMAT_VERSION` stays 1 and no
golden moves -- no fixture has an outside strip.

**What it costs, and what pins it.** For the first time a document a command accepts holds
negative coordinates, and anything that keeps the grid as a list reads `cells[-1]` as the
far column without a word. Nothing in the engine does: everything is keyed on `hole_key` or
`(col, row)` tuples, and `tests/test_rails.py` holds a rail on col -1 and one on row -1 to
leaving the last column and the last row exactly as they were in occupancy, in the router's
blocked and dead sets and its routes, in DRC, and in the holes the 2D pad grid is drawn
without.

**Off the board stays off the board.** One predicate, `geometry.finger_holds`, answers for
both doors: `commands.assert_valid_path` (refused, `not-on-finger` or `off-board`) and DRC's
`conductor-off-board` (reported, for a file written by hand). Solder only -- a wire has no
hole to go through -- and only on a face the finger has copper on. Where no finger stands --
a board without a strip, the bare rows a strip leaves at its ends, the corner, two steps out,
a finger a corner bore took, stripboard and both breadboards, whose patterns decide what is
joined -- the place is off the board as it always was. A command that takes a finger away
from under a rail is refused after the fact (`_assert_rails_stand`, in `_OnTheSystem`):
deleting the strip, drilling into it, or growing the board by a row, which would make the
bottom fingers' row a row of the grid and the rail on it a run nobody laid.

**No hole, so no plating.** Connectivity's pass 2b joins a pinless hole's two faces through
its plating; a finger has none, so solder on its two faces is two pieces of copper.

**The cell is an address, not a position.** `hole_to_mm` of a cell is one pitch past the
grid, which is on the copper on the 5 x 7 cm double-sided board, in the gap between copper and
pad on the 6 x 8 cm, and 4 mm short of the copper on the 9 x 15 cm. So `hole_to_mm` is
unchanged and a cell exists wherever a finger does; anything that DRAWS solder on a finger
asks `finger_cell_mm`, the middle of its copper.

**Its name.** `format_hole` prints any place one step past an edge beside an outermost hole as
that hole and the edge -- "A7/L", "E1/T", "X7/R", "E18/B" -- and `parse_hole` reads it back
in either case; a corner and anything further out keep "(col -1, row -1)", and a breadboard
keeps its own names. The guide says it in words where it first uses it, and in Turkish the
suffix goes on the word beside the address, never on it: "A7 deliğinin yanındaki parmak".

## A pinout card is the engine's page, and the part in its middle is the window's drawing

A pinout card (`pinout.py`, `pinfunctions.py`, `pinout_export.py`) shows every pin of a
catalogue part where its pad is, with what it can do: its port, its functions coloured by
kind, and a numbered warning where a pin needs one. The facts come from tables read off the
maker's documents, and the card names them at its foot.

**The page is the engine's; the drawing in its middle is not.** The part drawn from above is
the board view's own drawing (`ComponentItem`, `moduleart`, the KiCad top views), and that is
Qt. The engine imports no Qt, so `pinout_svg` takes the drawing as SVG TEXT (`art`) and puts it
in the card's frame unread: it drops the root, the title and the description, keeps the
definitions and the drawing, and scales the viewBox onto the frame. With no art it draws a
plain body, a DIP's package and legs or a module's board and pads. The labels are laid out
the same way in both cases, so the two kinds of card differ only in the middle
(`test_the_plain_body_and_the_art_lay_the_labels_out_alike`). The window and `--headless` have
Qt, so they make the art with `ui/pinoutart.part_art_svg`. The MCP server and anything else
without a display get the plain body. The art changes whenever the board view's drawing
changes, and the card needs no code of its own to follow.

**The art comes out of Qt as vector.** `QSvgGenerator` renders the one item, and the result is
paths, gradients and text with no `<image>` in it, 25 to 45 KB a part. Its viewBox is the
card's `frame` in tenths of a millimetre. The frame is the body joined with every pad, plus
`PAD_REACH_MM`, so a drawing that reaches its pads fits whole.

**The part is drawn alone.** On the first renders the board scene was rendered with every
other item hidden. The scene's canvas still showed behind the part, and the lead ends the
board view paints into a board's holes read as a perfboard's pad rings around a bare chip.
The verdict on them was that no perfboard may show under the part. So the item stands in a bare
`QGraphicsScene` with no background, on a board of which only the pitch is read. A bare chip
leaves its lead ends out, so from above it is its body and its legs. A module keeps its own
pins, because they belong to its own board. `tests/test_pinout_art.py` renders the chip and
checks that the drawing is transparent past its legs.

**SVG Tiny, because the window shows the same file.** QtSvg implements SVG Tiny 1.2, so the
card avoids `dominant-baseline` and avoids font-family lists, which QtSvg does not parse. The
fonts are part of the ink (`PinoutInk`). A saved file carries a fallback list for browsers.
The window passes a single family, along with colours it reads from the application's palette
at paint time (`card_ink`, the way `brand` reads it), so a card painted after a theme switch is
painted in the new theme.

**The numbers on a module are the app's.** A bare chip's pad numbers are the maker's pin
numbers. A module's pad numbers are the footprint's own count (U1.2 on the schematic), and
they are not what the board's maker prints. So a module's pad numbers go in small frames
outside the drawing, with a sentence at the foot saying so. Pin names, ports and function
labels are the maker's and are never translated. What a kind, a warning and a document are
called is said through the guide's phrasebook, so a Turkish card is written with no interface
loaded. `tests/test_phrasebook.py` reads `pinout_export.py` and its word tables.

**One warning, one triangle.** A pin with two warnings shows two numbered triangles side by
side. The first card ran IO12's two warnings, strapping (2) and ADC2 (5), into one triangle
that read "25". `test_a_pin_with_two_warnings_gets_two_triangles_not_one_reading_25` counts
the triangles and checks the number each one carries.

## A perfboard converted to Gerber is routed on two layers so wires never short

`gerber_export.py` writes a fab-ready 2-layer through-hole PCB package (Gerber X2 copper,
solder mask, silkscreen, board outline and metric Excellon PTH/NPTH drill files packed into
one ZIP) with no Qt, VTK or external CAD dependency.

**Why not copy perfboard paths literally.** On a perfboard an insulated wire carries a PVC
jacket, so it routinely crosses a bare solder trace on the bottom face and runs straight over
another net's pin. Etched PCB copper has no jacket and every plated through-hole pad exists on
both faces, so a literal copy produces dead shorts on almost every real example board (even
`ne555-astable.perf` has three insulated wires passing straight over foreign pins, and
`atmega328-relay.perf` has 69 cross-net wire crossings).

Instead, `build_fab_board` preserves every conflict-free perfboard path on its own face (and
promotes a bottom insulated wire straight to `F_Cu` whenever its exact path is clear there),
then routes only the remaining colliding or over-pin connections with a 2-layer A* router on
a half-pitch (`1.27 mm`) grid with plated vias (`0.80 mm` pad / `0.40 mm` drill) and exact
pad/via/mounting-bore clearance checks (`>= 0.16 mm`). Component pad diameters are clamped to
leave a clean half-pitch routing channel (`1.80 mm` at `2.54 mm` pitch, `>= 0.25 mm` annular
ring). A strip of a stripboard or a clip of a solderable breadboard is one straight track
where it can be; where a screw hole the copper itself passes comes too near for that, it goes hole by
hole, and the stretch at the screw to the same router. What finds no way is named by its two holes
in the warnings and counted, a strip like a wire: one that was dropped in silence was an open
circuit on a board somebody had paid for. `tests/test_gerber_export.py` checks geometric clearances, Gerber X2 / Excellon syntax
and full electrical netlist equivalence against `connectivity.extract_physical_nets` across
all example boards.

## The simulation runs the copper, and says what it leaves out

Circuit ▸ Simulate (F9) switches the board on. Three engine modules and one window:
`simsolver.py` (a circuit solver that knows nothing of documents), `simparts.py` (which
footprint and value is which model), `simulation.py` (a document as a run) and
`ui/simpanel.py`. The SPICE netlist export is a different thing and stays: it hands the
circuit to ngspice or LTspice with a STUB for every chip, for a person who will supply the
models. This one runs inside the window with the models it has.

**Two wirings, and the second is the point.** `"circuit"` runs the netlist, which any
schematic simulator does. `"board"` takes its nodes from
`connectivity.extract_physical_nets`, board by board, and joins them along the cables: a pin
nobody wired is open, a bridge is a short, a rail in two halves has one half dead. The window
starts on `"board"` once there is any wiring and on `"circuit"` before, until a person chooses.
A net in several pieces is several nodes, each named by the pin it starts at.

**What has no model is left out, by name.** `model_for` returns `Unmodelled` with a reason
code, the part's pins are left open, the window lists it, and every node it touches is
`uncertain` and shown with a "?". Nothing is approximated in silence: a diode or a transistor
of a type the tables do not hold runs on typical figures and that is a note against it. A
microcontroller's pins are a person's to set (`Drive`) until its program is loaded; see the
next section. A
supply whose voltage the document never states is `assumed` and marked. Put a new part in
`simparts` or leave it to be listed; never make an unknown one "roughly" something.

**No new dependency.** Boards here are tens of nodes, and numpy would be a new dependency of
the engine for matrices that small. `_Lu` orders the elimination once by minimum degree and
replays it. Every source has a series resistance, so the matrix is nodal and has no
source rows.

**Steps are cut to land on an event.** A 555, a comparator or a gate is a `Discrete`: a state,
and the margins at which it changes. When a margin changes sign inside a step the crossing is
found and the step ends there, so the period of an astable is the circuit's and not the
step's: 0.693 (R1 + 2 R2) C is met within 1.5 % at any step length, and
`test_a_555_runs_at_its_datasheets_frequency` runs it at two. Between events the step is
variable BDF2, controlled by its own error.

**A state takes effect at the START of the next step.** The first version changed a chip's
state as the step was accepted, and its power was then read from the new state with the old
voltages: a 555 discharging its capacitor was reported as turning 0.65 W into heat, on a board
that is fine. `_pending` holds it until the next step.

**Newton needs a tether.** Two circuits taught it: a base with current into it and its
junctions still off is sent a million volts away by the straight line, and a regulator steps
back and forth over the bend between nothing and its limit for ever. A node may go so far in
one round, and after eight rounds the whole step is halved each time it turns back on itself.
What still will not settle is `lost`: said in the window, and the run stops.

**A circuit that throws itself over is let go little by little.** Two transistors, each
driving the other, can have no answer anywhere near the voltages they stood at.
`simsolver.Solver._let_go` then holds every node where it was, loosens the hold step by step,
and holds it harder again when the solve fails on its way over. It runs only once the step has
shrunk below the first step's length, so a circuit that solved before takes the path it took.

**No clock in the engine, no thread in the window.** `advance(until, keep_going)` is asked by
its host whether to go on. The window gives it 16 ms a tick on the GUI thread, never a
`QThread` -- see "The planner thread holds the cyclic collector off" -- and stands down while
the planner runs. A circuit too fast for the time shown falls behind and the window says to
choose a shorter one. `tick` keeps the wall clock's mark apart from the run's own time: a step
ends a little past the mark, and thirty of those a second ran a five-second window a fifth
too fast.

**A wave too fast for the time shown is a band, not a slower wave.** 997 Hz looked at over ten
seconds was reported as 2.94 Hz: the longest step jumped whole cycles of a sine, and the trace
keeps one sample to a pixel. The step now follows the fastest sine put in (`_pace`), a sample
left out of `trace` leaves its reach in `folds`, which the scope paints as a band, and
`frequency` answers None where a cycle was hidden between two samples.

**How far to believe it.** The tests hold it to datasheet formulas, never to an old run. The
models are typical parts: no tolerance, no temperature but the one a thermistor is set to, no
parasitics of the board, no self-heating, and no propagation delay in a logic chip. It says
whether a circuit works and roughly what it draws. It does not replace a scope for audio
quality, radio, a switching converter or timing in nanoseconds.

**An LED in backwards is only said when it can never light.** `led-backwards` is raised for an
LED whose anode sits on a supply's negative or whose cathode sits on its positive: an LED in a
matrix sees the same reverse voltage while it waits its turn (`led-heart-555` caught it).

**The engine says codes.** `simulation.MESSAGES`, `simparts.STATES` and `DRIVE_KINDS` are
English templates or ids, `ui/simpanel.py` says each in the window's language, and
`tests/test_simpanel.py` fails on one without a sentence or with its fields lost.

**The current in the copper is worked out beside the run, not in it** (`simflow.py`). The
solver takes a net's copper for one node, so it knows what goes in at every pin and nothing
of how it gets from one to the next. `simflow` takes the copper apart again, every hop of a
solder trace, every wire, every stretch of strip between two used holes, as a small resistor
each, and sends what the pins draw through them. On a tree the split is forced. Round a loop
the current divides by resistances taken from each piece's length and kind, not measured
from the conductor, so **the share inside a loop is approximate while the totals are exact**.
`tests/test_simflow.py` checks Kirchhoff's law at the pads of the examples. Nothing is
computed while `Simulation.watch_currents` is off. The panel keeps the board as two
pictures, under the copper and over it, and draws only the live copper and the lamps each
frame.

**A circuit simulated as drawn is shown on its own sheet.** `sheetflow.py` works out the
current along a drawing's wires, as `simflow` does for copper; it sits on `model`,
`schematic` and `simflow`, with no Qt, and `ui/livesheet.py` draws it.

**A board that does not work is looked at by breaking the circuit on purpose**
(`faultfinder.py`, on `simulation`, no Qt). Each fault that soldering makes -- a joint, a run
that does not reach, a bridge, a part turned round, one resistor misread or two swapped -- is put
in a copy, the copy is run, and those that read what the meter read are the suspects; the net on
which they differ most is what to measure next. One fault at a time: two would explain nearly any
reading. The caller makes each run (`runs`), so the supplies, switches and programs are the
bench's, and a supply read a little low is taken as a tired battery and not as a fault.
`tests/test_faultfinder.py` breaks the examples and follows the questions to the fault.

It is a tab of the simulation window (`ui/faultpanel.py`, Circuit > Find a Fault) and says its
questions in the window's language. The first place to measure is a supply, said without
looking; the looking is in the window's own thread, with the run stopped and Cancel heard
between two faults. While every reading is as it should be the suspects are not listed --
thirty faults that would read so too are no news -- only what to measure next. The probe's hole
is ringed on the board in blue and the holes of the picked fault in red.

**Logic chips are tables** (`simlogic.py`, hangs off nothing, read by `simparts`), and the LM3914
is `simmeter.py`, on `simparts` and `simsolver`. A chip does not listen in the first step it is
alive, so another chip's first level is no clock edge.

**A pedal is heard from a copy of the run** (`ui/hearit.py`, with the guitar made by
`simsound.py`). `Simulation.sample` measures nothing on the way (no trace, heat or findings) and
lets a step be 16 times as far off (`Solver.loose`): about -37 dB of error on the distortion, for
a third of the time. The sound is run on a copy, so the run in the window is untouched. An output
under a twentieth of the guitar is not played: made as loud as the guitar, a shut volume pot
would sound like a working pedal. `tests/test_simsound.py`, `test_simpedal.py` and
`test_simpanel.py` pin it.

**A tolerance is runs, not a formula** (`simspread.py`, on `simulation`, no Qt).
`tolerance_spread` runs the circuit with each resistor and capacitor alone at the top of its
tolerance, which says which part matters; then with all of them drawn at random, which is `low` to
`high`; then with every part pushed the way that takes each net furthest, which is `worst_low` to
`worst_high`. The two ranges are kept apart because a worst case takes every part being off at
once, and shown as one range it reads as the usual. A net that stops swinging in some runs is
counted (`stopped`) and puts no nought in its range of frequencies. An oscillator can have a
resting point nobody would ever see it at (`examples/two-led-flasher.perf` does, and `settle` finds
it), so the circuit is watched after it as well, in windows from a millisecond up. A run is settled
by the document, the seed and its own number, so a `placer.Mapper` may run them in any order and
`tests/test_simspread.py` holds the answers equal. What a search gives up on is counted in steps
and never timed: a slower machine has to find the same circuit. A part's factor goes on the
model's own element, not into its value as text, and a test holds the two to the same volts.

In the window it is a tab beside Find a Fault (`ui/spreadpanel.py`), run by a button and not by
opening the tab: it is a third of a second on one board and most of a minute on another, and
nothing says which beforehand. The runs go to the planner's workers when there are any. The
ranges are drawn on one scale for the whole table, a voltage against the highest supply and a
frequency against itself, so the widest mark is the net that goes furthest; nets that swing
together are one line, since every net of a 555 has the 555's own frequency.

**A power budget takes a chip's current from its sheet and not from the run** (`powerbudget.py`, on
`simulation`, `catalog` and `leadwiring`, no Qt). The models are right at their pins and were never
meant as ammeters: an NE555 runs there on 0.3 mA where TI gives 3, a TL072 on a twentieth of its
own. So `power_budget` reads the run for the parts physics settles (`_OF_ITSELF`), and `_DRAWS` for
chips and modules, a row for each with the sheet and what the part was doing; what a chip's outputs
give comes on top. A part that is in neither is listed as unknown and every sum above it, the
battery's hours too, is marked `at_least` / `at_most`. A row is added from a sheet somebody read and
never from memory. An LED on a pin has a line of its own beside the board's, because the board's
figure is for nothing on its pins. Peaks are 10 ms averages, added up as if everything happened at
once; what is off is turned on to find its peak, by pins held high and low and by buttons and sensors
at both ends (`_held`), and never by a potentiometer, whose end stop burns an LED in many a circuit.
A linear regulator hands on its output's current and what it keeps, so unknowns climb to the battery
by themselves. A converter that switches hands on power and not current, so its input is the output's
watts over its sheet's efficiency and the input's volts (`_CONVERTERS`): the run knew its output's load
only as far as it was physics. Its temperature is only given where the sheet has a figure for no heatsink: several
print 23 C/W for a TO-220 with one on, which would call a regulator cool that burns a finger. The run
in the window is never advanced: its settings and programs go into one of the budget's own.

Which end of a supply feeds something is worked out from ground up (`_stand_supplies`), through the
switches and fuses on the way: a battery with its plus on ground is the rail at its minus, and one that
stands on another's plus has the lower one carry its current too. Taking the plus for the rail gave the
second battery of a pair 0 mA and an amplifier's negative supply to nobody. **A program does not say
what the most is.** It is run as it stands for what is on now, and taken out for `_held`: with a
distance sensor turned away, a parking sensor's program never lit an LED in the three seconds it was
watched, and "at most" was the board asleep. **A battery ends where the circuit does**, which
`stops_at` asks of everything on its rail (`supplyrange`, a regulator's dropout, the diode before it): a
9 V block is at 7 V, where a 7805 lets go, with half of its charge still in it. The two loads its sheet
draws a curve for say how much is out by then, and past those the hours are `at_most`. A lithium cell ends where its maker stops, 2.5 V for a round one and 3 V for a flat one,
even where a boost converter would go on to 2. No part on a
rail is passed over in silence: `test_every_part_in_the_catalogue_is_counted_or_said` puts each of them
on 5 V and looks for its line.

In the window it is a tab beside Tolerance (`ui/powerpanel.py`, Circuit > Power Budget), and
unlike that one it runs by itself, when the tab comes to the front and once a knob has settled: it
takes a fraction of a second, or one and a half with a program in it, which `Budgeting` hands out in
pieces of some milliseconds with the same result in however many. The answers come first, in sentences and what is wrong before what is
not, because how long the battery lasts is the question and the table is how it was reached. A cool
regulator is said on its own line and not over the table, and where a figure is from is said under
the table for the line picked: in a column of its own it was cut to two words.
`tests/test_powerbudget.py` holds a circuit the run knows all of to what its supply gives.

## A program runs beside the circuit, and each waits for the other

An ATmega328P given a `.hex` runs it: a bare DIP-28, a Nano, a Pro Mini, and a shield that is only
headers named D2 and A0, which stands for the Uno under it. `avr.py` is the processor, `atmega.py`
the chip around it, `simchip.py` the seam to the solver, `ui/sketch.py` the Arduino IDE's compiler.

**The processor translates, it does not interpret.** Each straight run of instructions becomes a
Python function once (`exec` of source this file writes, never of anything read), with a flag
worked out only where something later reads it. An interpreter in Python was far too slow and
avr8js in Qt's own script engine ran at a seventh of real time; this is far faster, with no
dependency. The window as a whole, chip and circuit together, ran an Arduino example at between about half
and three quarters of real time on the one machine it was measured on, by the board and the
machine's load. `test_avr.py` holds the flags to hand-worked ones and whole paths
to single steps.

**A program that waits is not run round and round** (`avr.py`). Where the machine comes back to
exactly the state it was in, having neither looked at a clock nor changed anything on the way, it
would do the same until something outside happens, so all those rounds are added to the clock at
once. Arduino's `delay` does look at a clock, and is known by its instructions (`_waits`).

**The chip goes first, and waits.** `ChipRun.hold` is asked as each solver step begins. It runs the
chip ahead to its next pin move and the solver lands on that moment (`Solver.holds`), or, where the
program reads a pin, no further than the circuit has got to, give or take `slack`: a five-thousandth
of the time shown and at most a millisecond. After a pin moves the voltages at hand are from before
it, so `circuit_at` is set back and the next read waits for a fresh solve; without that a program
that writes a pin and reads its neighbour read the old level.

**A pin that leads nowhere is not in the matrix.** A Nano has twenty of them and they cost a third of
the speed. `Solver.alone` holds each at its rail, so a probe still reads it.

**The wrong chip is refused, not run.** A Nano Every, 33, ESP32 or RP2040 shares the Nano's outline
and not its processor; `simchip._ANOTHER` turns them away and the pins stay a person's to set.
What the chip lacks is a finding with its own sentence (`chip-…`): I2C has no other master and no slave mode,
SPI only as the master, no comparator, no timer clocked from a pin, no writing to flash.

**The ready programs alone run on those boards, on a stand-in** (`standin.py`). It hands out the
ATmega's pins, with I2C and SPI on the chip's own and pins 0 and 1 left out; `Program.seat` says
which of the board's pins each is on, and `Simulation.stand_ins` lists the boards apart from
`programmable`. `tests/test_standin.py` pins it.

**I2C goes by whole bytes, not by edges.** `Chip.on_two_wire` finds who is at an address
(`simbus.TwoWire`), and TWDR is handed over whole; SDA and SCL stay at their pull-ups, so the
scope shows two flat lines and the display's note says why. A screenful is over a thousand
bytes, and nine clocks to each byte would have been that many steps of the solver for a picture
nobody reads off the wire. What is still taken from the circuit is whether the device can hear:
`Simulation._join_two_wire` matches the nodes of its SDA and SCL to the chip's own, and a device
without power does not acknowledge and forgets what it held. Swapped wires are `i2c-crossed`,
an empty bus is `chip-i2c`, a part that is there and cannot answer is said to be what is wrong and not the
bus (`i2c-no-power`, `i2c-held-off`, `i2c-wire-missing`...), and `chip-i2c-address` waits for five calls with none ever answered,
so that a scanner is not told off for scanning. A part whose SDA and SCL are on other pins than the
program uses is `chip-i2c-pins`: it was told as being at the very address nobody answers at. A display draws on its own glass on the board
(`ui/displays.display_over`); one at the end of a cable, and every one on the sheet, is in the
strip under the picture, because inside a schematic symbol the letters were too small to read.

**What is said on those wires is written down only while somebody wants it** (`simtraffic.py`,
`Simulation.record_traffic`). A chip asks one question for each byte, whether it has a `tap`, and the
runs measured with and without it came out within the noise of each other. A message is kept as
it went by, and is put into words when it is asked for (`traffic_said`): a letter on an LCD is four
messages, so no message has a sentence of its own. Each is kept with what its part was in the middle
of (`Backpack.before`), or the letters after the oldest one was let go of would be read half a byte
off. The same message over and over is one with a count, because an RC522 is asked whether it is done
hundreds of times for each card and filled the whole log in ten milliseconds. `Simulation.called` is
there without recording: `chip-i2c-address` used to be silent once anybody at all had answered, which
left the blank display beside a working sensor unsaid. What the circuit carries bit by bit is not seen,
and `unseen_spi` says so. `i2caddress.wired_addresses` is what can be said before any program runs.

**The list and the warnings give one reason, and only one that is known.** `Called.why` and the findings
come from one place (`_called_by`, `_AT_FAULT`): they were worked out apart, and one said "nothing is on
these wires" beside a warning that a part there is swapped. A part is named for an address nobody answers
at only where it could be there (`i2caddress.could_answer`), since a call to 0x50 is no reason to look at an
LCD. SPI has no addresses and nobody says that they are there, so `Simulation.selected` goes by what is
measured: how often the select pin went low, how many bytes the part heard, and whether it has power. A
select pin the program never made an output hangs in the air, and a part on it hears nothing; the run took
it for low, and had the part hear every byte.

The window records every run that has a program in it, from its first moment and not from when the
tab is opened: a display goes wrong in what it is told first. `ui/trafficpanel.py` puts the
addresses over the messages, the unanswered ones first, because a blank display is mostly one that
was never called; an address scanner calls 127 of them, so those with the same thing to say are one
line. The tab is there once it has something in it. A reader who has scrolled up is left where they
are, or the list would run away from them twice a second.

**A one-wire sensor goes by edges, unlike I2C** (`simwire.py`: DHT11, DHT22, DS18B20). The
wire runs in the circuit itself: without the resistor holding it up nothing is heard, and the
program's own timing decides whether a bit is read right. A protocol there is a function of what
it remembers, what happened and when, and it changes nothing, because the solver asks about
steps it may take back.

**The ATtiny85 is the ATmega328P at other addresses** (`attiny.py`): the same port, first timer,
ADC, EEPROM and interrupts with its registers renumbered, plus a second timer and the USI of its
own, which is what its I2C and SPI are made of. `simline.py` decodes SDA and SCL from the chip's
own pins and holds SDA down for the other end; those edges are not sent into the circuit.

**A part that answers on SPI is spoken to a byte at a time** (`simcards.py`, the RC522, over
`simparts` and `simsolver`; `simparts.Talk` next to `Spi`, which only listens). A program asks it
a dozen things for each card it looks for, so the circuit is not solved for the bits, and it is
followed only on the chip's own SPI pins. A few edges are still put in the circuit,
so that a picture of the run shows traffic (`ATmega328P._draw_byte`, `caught_up`).

**A DFPlayer is spoken to over its serial wires** (`simplayer.py`, on `simparts` and
`simsolver`). Pins that nobody hears are `ATmega328P.lonely`, followed only every `lonely_gap`
(1/500 of the shown time), which is what keeps a fast program talking to a part with no model
from being solved edge by edge.

**Serial on the wire is read off its edges.** What the window types and what another chip sends
arrive by one road (`receive`), a frame's time to each byte. `_line_moved` keeps the edges the
circuit gave and `_frame_over` reads the bits in their middles at the RECEIVER's rate, so two boards
at different rates get nonsense, as they would. Framing and parity errors are not reported.

**A timer whose top is ICR1 has let go of its capture pin.** The first version captured in every
mode, and a tone on D8 rewrote the top of the timer making a servo's pulses on D9: 20 ms came out
as 18.

**A motor is its winding, and its speed is a voltage.** The rotor is a capacitor and what brakes it
a resistor, so stalling, spinning up and coasting fall out of two numbers from one motor's page. The
rotor hangs from ground (`Winding`), not from the motor's own pins: it did at first, and with a
transistor off that huge capacitance was all there was on the collector's diagonal, rounding lost
the node, and every run with PWM and no diode stopped, and some with one. A servo is the same idea
with a pulse-width gauge in front.
Both are plugs in the catalogue, so `plugged_in` knows them by the WHOLE of their value: "MOTOR 12V"
on a terminal was a motor across its own supply. A plug that only mentions a motor feeds the board
if nothing else does (`_find_supplies` asks it last), and is otherwise listed as left out.

**The program belongs to the window.** The simulation never writes the document, so a program is
loaded again next time. The engine gets text and bytes; the file, the compiler, its four-minute limit
and the button that stops it are the window's, and the sketch's path is one argument of a list.

**The solver is held to ngspice.** `tests/spice_circuits.py` writes twelve circuits once and turns
the elements themselves into SPICE cards; `tools/compare_ngspice.py --bless` freezes the answers with
ngspice's version. That proves the arithmetic. Whether a model is the part in your hand is the
datasheet's business, and no board has been measured against it.

**Try Every Part is built once, not compiled per board** (`boardtester.py`). The smoke test is a
sketch and wants a compiler, so the same test is built ahead (`tools/build_board_tester.py`,
`tools/board_tester/`) from the same functions (`testcode.py`), and `board_test` writes a table of
the board's parts into the empty one at its start. It is for an ATmega328P at 16 MHz; another
clock would time everything wrong. `tests/test_boardtester.py` fails when the built program and
its source differ.
It is built twice from the one source, once to try the parts and once with `JOBS` for what a
circuit is for (`JOBS_FLASH`), because one chip no longer held both.

**A circuit's own program is in the same build** (`jobs.py`). The circuit is recognised from its
parts and wires; each job is one function, told its pins by the table, built into the prebuilt
program beside the board test and written out as a sketch for the Arduino core. With several circuits on one controller
`find_jobs` takes the fewest jobs that leave no part without one, and drops a circuit's "only these
parts" condition for that search alone.

**Blink Test is a program like any other.** `Program.blink` is made of instructions written
here (Timer 1 and sleep), `Simulation.pins_that_drive` reads off the circuit which pins to
drive, and `_blink_again` in `ui/simpanel.py` refreshes that list at every rebuild.
