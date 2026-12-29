"""What the engine says about what it did, in the window's language.

A COMMAND DESCRIBES ITSELF IN ENGLISH, and has to. ``describe`` is the undo-stack label, the
line a replayed journal prints, the text an agent reads back from the MCP server -- and the
engine has no language of its own (CLAUDE.md, "i18n"). So in a Turkish window the status bar
said "Add J1 PWR to the schematic" and the Edit menu offered "Geri Al Place and arrange 8
part(s) from the schematic": every other word on the screen Turkish, and the one sentence
saying what just happened not.

The sentence is translated where it is SHOWN, which is the guide's arrangement turned round:
the guide builds its sentences from facts and so translates as it builds; a description is
already built, so it is recognised. ``TEMPLATES`` is every sentence the commands, the
planners and this window's own labels produce, as an English template whose fields are the
parts that vary; the catalogue in ``i18n`` holds each template's Turkish with the same
fields. ``say`` finds the template a sentence was made from and fills the Turkish one in.

Three things keep it honest:

- **A field says what it may contain** (``_FIELDS``): a count is digits, a hole is an
  address, a conductor kind is one of the six. Without that "Add R1 10k to the schematic"
  would be read as a conductor called R1 laid from 10k to "the schematic".
- **The more specific template comes first.** "Delete R1 and its 3 connection(s)" is also
  "Delete {ref}" with a very long reference; order is what separates them.
- **A planner's summary is clauses joined by ", "**, and one that matches no template
  whole is translated clause by clause. Anything still unrecognised is shown as it came:
  a half-English line is a worse sentence than a whole one, but it is never a wrong one.

``test_i18n`` holds the catalogue to these templates in both directions, and
``test_engine_text`` runs a session of real commands and fails on any description that
comes out untranslated -- which is what a new ``describe`` without a template looks like.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from functools import cache

from perfboard_studio.geometry import format_hole
from perfboard_studio.guide import conductor_word
from perfboard_studio.model import CONDUCTOR_WORDS, PerfDocument
from perfboard_studio.phrasebook import clause_separator, guide_language, sentence_separator
from perfboard_studio.powerbudget import SOURCES
from perfboard_studio.simtraffic import CALLED_TEMPLATES, SAID_TEMPLATES, SELECTED_TEMPLATES
from perfboard_studio.snippets import BUILTIN_SNIPPETS

from .i18n import language, t
from .partnames import footprint_label

#: Every sentence recognised, most specific first within a family. English, and the key.
TEMPLATES: tuple[str, ...] = (
    # -- parts on the board -------------------------------------------------------------
    "Place {parts} part and {links} connection",
    "Place {parts} part and {links} connections",
    "Place {parts} parts and {links} connection",
    "Place {parts} parts and {links} connections",
    "Place and arrange {count} part from the schematic",
    "Place and arrange {count} parts from the schematic",
    "Place {count} part on the board",
    "Place {count} parts on the board",
    "Place {ref} at {hole}",
    "Move {count} component to another side",
    "Move {count} components to another side",
    "Move {count} component",
    "Move {count} components",
    "Turn {count} part together",
    "Turn {count} parts together",
    "Mirror {count} part together",
    "Mirror {count} parts together",
    "Align left on the board",
    "Align right on the board",
    "Align top on the board",
    "Align bottom on the board",
    "Distribute horizontally on the board",
    "Distribute vertically on the board",
    "Rotate {count} component",
    "Rotate {count} components",
    "Mirror {count} component",
    "Mirror {count} components",
    "Update {count} component",
    "Update {count} components",
    "Lock {count} component",
    "Lock {count} components",
    "Unlock {count} component",
    "Unlock {count} components",
    "Delete {count} component and {conductors} conductor",
    "Delete {count} component and {conductors} conductors",
    "Delete {count} components and {conductors} conductor",
    "Delete {count} components and {conductors} conductors",
    "Delete {count} component",
    "Delete {count} components",
    "Move {count} symbol on the sheet",
    "Move {count} symbols on the sheet",
    "Move {ref} label on the sheet",
    "Move {ref} on the sheet",
    "Add {ref} to the sheet at ({x}, {y})",
    "Move {ref} to Solder Side: its rows of pins swapped sides, so its wiring needs redoing",
    "Move {ref} to Solder Side: its pins moved to other holes, so its wiring needs redoing",
    "Move {ref} to Component Side: its rows of pins swapped sides, so its wiring needs redoing",
    "Move {ref} to Component Side: its pins moved to other holes, so its wiring needs redoing",
    "Move {ref} to Solder Side",
    "Move {ref} to Component Side",
    "Move {ref} to {hole}",
    "Move {ref} beside the board",
    "Put {ref} back beside its wires",
    "Rotate {ref} to {degrees} degrees",
    "Unmirror {ref}",
    "Mirror {ref}",
    "Take {ref} off the board",
    # -- several boards and the cables between them -----------------------------------------
    "Add a board",
    "Add the board '{boardname}'",
    "Name the board '{boardname}'",
    "Unname {board}",
    "Remove the board '{board}'",
    "Add the cable {ref}",
    "Change the cable {ref}",
    "Remove the cable {ref}",
    "Take away the case",
    "Lay out the case",
    "Change the case",
    "Move {ref} to the board {board}",
    "taking off {count} conductor that ran to it",
    "taking off {count} conductors that ran to it",
    "Paste {parts} part and {links} connection",
    "Paste {parts} part and {links} connections",
    "Paste {parts} parts and {links} connection",
    "Paste {parts} parts and {links} connections",
    "Paste {parts} part",
    "Paste {parts} parts",
    "Paste {links} connection",
    "Paste {links} connections",
    "{what} at {hole}",
    "Auto-place {count} component",
    "Auto-place {count} components",
    "Auto-place (no change)",
    "Rearrange {count} part",
    "Rearrange {count} parts",
    "Rearrange {count} part and rewire",
    "Rearrange {count} parts and rewire",
    # -- the design ----------------------------------------------------------------------
    "Add {count} imported part",
    "Add {count} imported parts",
    "Update {count} part from netlist",
    "Update {count} parts from netlist",
    "Update {count} part",
    "Update {count} parts",
    "Place {count} imported part",
    "Place {count} imported parts",
    "Add {count} part to the schematic",
    "Add {count} parts to the schematic",
    "Add {ref} {value} to the schematic",
    "Add {ref} to the schematic",
    "Delete {ref} and its {count} connection",
    "Delete {ref} and its {count} connections",
    "Delete {count} parts from the schematic",
    "Turn {count} symbol on the sheet",
    "Turn {count} symbols on the sheet",
    "Flip {count} symbol on the sheet",
    "Flip {count} symbols on the sheet",
    "Lay {count} symbol out automatically",
    "Lay {count} symbols out automatically",
    "Lay the whole sheet out automatically",
    "Arrange {count} symbol on the sheet",
    "Arrange {count} symbols on the sheet",
    "Arrange the sheet",
    "Paste {count} part on the sheet",
    "Paste {count} parts on the sheet",
    "Paste on the sheet",
    "Duplicate on the sheet",
    "Align left on the sheet",
    "Align right on the sheet",
    "Align top on the sheet",
    "Align bottom on the sheet",
    "Distribute horizontally on the sheet",
    "Distribute vertically on the sheet",
    "Renumber {count} part on the sheet",
    "Renumber {count} parts on the sheet",
    # A port: before the wires, which would read "Wire U1.3 to the ground GND" as a
    # wire between two pins.
    "Put the ground {net} on the sheet",
    "Put the ground {net} on {count} pins",
    "Put the ground {net} on {pin}",
    "Wire {pin} to the ground {net}",
    "Move the ground {net} on the sheet",
    "Rub out the ground {net} on the sheet",
    "Delete the ground {net} on the sheet",
    "Put the supply {net} on the sheet",
    "Put the supply {net} on {count} pins",
    "Put the supply {net} on {pin}",
    "Wire {pin} to the supply {net}",
    "Move the supply {net} on the sheet",
    "Rub out the supply {net} on the sheet",
    "Delete the supply {net} on the sheet",
    "Put the label {net} on the sheet",
    "Put the label {net} on {count} pins",
    "Put the label {net} on {pin}",
    "Wire {pin} to the label {net}",
    "Move the label {net} on the sheet",
    "Rub out the label {net} on the sheet",
    "Delete the label {net} on the sheet",
    "Rub out {count} ports on the sheet",
    "Delete {count} ports on the sheet",
    "Wire {a} onto the wire from {b} to {c}, joining {old} into {new}",
    "Wire {a} to {b}, joining {old} into {new}",
    "Wire {a} onto the wire from {b} to {c}",
    "Wire {a} to {b}",
    "Rub out {count} wire on the sheet and {branches} branch off it",
    "Rub out {count} wire on the sheet and {branches} branches off it",
    "Rub out {count} wires on the sheet and {branches} branch off them",
    "Rub out {count} wires on the sheet and {branches} branches off them",
    "Rub out {count} wire on the sheet",
    "Rub out {count} wires on the sheet",
    "Rub out the wire from {a} to {b} and {branches} branch off it",
    "Rub out the wire from {a} to {b} and {branches} branches off it",
    "Rub out the wire from {a} to {b}",
    "Delete the wire from {a} to {b}",
    "Reshape the wire from {a} to {b}",
    "Move the wire from {a} off {b} onto {c}",
    "Delete {count} wire on the sheet",
    "Delete {count} wires on the sheet",
    "Draw a wire from {pin}",
    "Draw a wire on the sheet",
    "Reshape a wire on the sheet",
    "Extend a wire on the sheet",
    "Draw a {shape} on the sheet",
    "Write “{text}” on the sheet",
    "Edit a note on the sheet",
    "Delete {count} note from the sheet",
    "Delete {count} notes from the sheet",
    # -- nets ------------------------------------------------------------------------------
    "Import netlist ({count} nets)",
    "Add {netclass} net {name} with {count} pin",
    "Add {netclass} net {name} with {count} pins",
    "Add {netclass} net {name}",
    "Rename net {old} to {new}",
    "Update net {name}",
    "Make {name} a {netclass} net",
    "Delete net {name} (1 conductor keeps its copper)",
    "Delete net {name} ({count} conductors keep their copper)",
    "Delete net {name}",
    "Join net {old} into {new}",
    "Connect {count} pins to {net}",
    "Connect {pin} to {net}",
    "Disconnect {count} pins from {net}",
    "Disconnect {pin} from {net}",
    "Disconnect NC pin",
    "Swap pins {pin_a} and {pin_b} on {ref}",
    "Put {part} in line with {pin}",
    "Power {part} from {net}",
    "Feed {net} from {part}",
    "Connect {part} to the I2C of {controller}",
    "Connect {part} to {target}",
    "Bring the power in with {ref}",
    "Insert circuit block '{block}' ({count} part)",
    "Insert circuit block '{block}' ({count} parts)",
    "Reinforce {count} trace with wire spine",
    "Reinforce {count} traces with wire spine",
    "Convert {count} bare wire to insulated",
    "Convert {count} bare wires to insulated",
    "Resize {count} wire to fit hole",
    "Resize {count} wires to fit hole",
    "Upgrade gauge of {count} wire",
    "Upgrade gauge of {count} wires",
    "Delete {count} floating conductor",
    "Delete {count} floating conductors",
    # -- copper ----------------------------------------------------------------------------
    "Add {kind} {start} to {end}",
    "Add {kind}",
    "Add {count} conductor",
    "Add {count} conductors",
    "Reshape {kind} {start} to {end}",
    "Reroute conductor {id}",
    "Delete {kind} {start} to {end}",
    "Delete {kind} {id}",
    "Delete {count} conductor",
    "Delete {count} conductors",
    "Remove all wiring",
    "Remove the wiring of {count} nets",
    "Remove the wiring of {name}",
    "Use the current package on {count} parts",
    "Remove {count} stale conductor",
    "Remove {count} stale conductors",
    "Replace {removed} conductor with {added}",
    "Replace {removed} conductors with {added}",
    "Route {net} ({count} connection)",
    "Route {net} ({count} connections)",
    "Autoroute {nets} nets ({count} connection)",
    "Autoroute {nets} nets ({count} connections)",
    "Autoroute (no matching nets)",
    "Autoroute (no netlist imported)",
    "Re-route {count} net",
    "Re-route {count} nets",
    "Re-route {net}",
    "Autoroute stripboard: {cuts} cut, {links} link",
    "Autoroute stripboard: {cuts} cut, {links} links",
    "Autoroute stripboard: {cuts} cuts, {links} link",
    "Autoroute stripboard: {cuts} cuts, {links} links",
    "Cut track at {hole}",
    "Cut {cuts} track and fit {links} link",
    "Cut {cuts} track and fit {links} links",
    "Cut {cuts} tracks and fit {links} link",
    "Cut {cuts} tracks and fit {links} links",
    "Autoroute breadboard: {count} jumper",
    "Autoroute breadboard: {count} jumpers",
    "Fit {count} jumper",
    "Fit {count} jumpers",
    "Remove cut {id}",
    # -- the board itself -------------------------------------------------------------------
    "Set board to {cols}x{rows} {material}",
    "Use a {cols}x{rows} {material} board",
    "Use a {points}-point breadboard",
    "Use a {points}-point solderable breadboard",
    "Use a {preset} board",
    "Drill 4 corner mounting holes ({mm} mm)",
    "Drill {mm} mm mounting hole at {hole}",
    "Drill {count} mounting holes",
    "Remove mounting hole {id}",
    "Add {count}-finger edge connector on the {edge} edge",
    "Remove edge connector {id}",
    "Limit build height to {mm} mm",
    "Remove the build height limit",
    "Judge parts by their bodies, {mm} mm apart",
    "Judge parts by their courtyards",
    "Name the board {name}",
    "Write “{text}” on the board at {hole}",
    "Edit a label on the board",
    "Delete {count} label from the board",
    "Delete {count} labels from the board",
    # -- deleting a part: after every more specific "Delete ..." -----------------------------
    "Delete {ref}",
    "Update {ref}",
    # -- what the planners report, clause by clause ------------------------------------------
    "Placement unchanged ({movable} movable part, {moves} moves tried) — nothing found "
    "would be cheaper to build than the board you have ({cost} against {other})",
    "Placement unchanged ({movable} movable parts, {moves} moves tried) — nothing found "
    "would be cheaper to build than the board you have ({cost} against {other})",
    "Placement unchanged ({movable} movable part, {moves} moves tried)",
    "Placement unchanged ({movable} movable parts, {moves} moves tried)",
    "{count} part placed",
    "{count} parts placed",
    "{count} turned",
    "~{mm} mm less connection length",
    "~{mm} mm more connection length",
    "about the same connection length",
    "{count} overlap cleared",
    "{count} overlaps cleared",
    "{count} part brought back over the board",
    "{count} parts brought back over the board",
    "{count} blocked wire entry cleared",
    "{count} blocked wire entries cleared",
    "{count} terminal turned to face their edge",
    "{count} terminals turned to face their edge",
    "{count} hot pair moved apart",
    "{count} hot pairs moved apart",
    "{count} part moved out from under a module",
    "{count} parts moved out from under a module",
    "{count} part moved out from under a screw head",
    "{count} parts moved out from under a screw head",
    "wiring cost {cost}",
    "{made} connection wired across {closed}/{considered} nets",
    "{made} connections wired across {closed}/{considered} nets",
    "{count} could not be wired",
    # -- a net wired off the face it prefers (autoroute.face_notes), mostly first: its
    # count is what tells it from the whole one
    "{net} prefers the {faceside} side, but {count} of its {total} connections are wired on the {faceside_b} side: this board has no pads there.",
    "{net} prefers the {faceside} side, but {count} of its {total} connections are wired on the {faceside_b} side: its pins there are under {refs}.",
    "{net} prefers the {faceside} side, but {count} of its {total} connections are wired on the {faceside_b} side: no clear way was found for them there.",
    "{net} prefers the {faceside} side, but this board has no pads there, so it is wired on the {faceside_b} side.",
    "{net} prefers the {faceside} side, but its pins there are under {refs}, so it is wired on the {faceside_b} side.",
    "{net} prefers the {faceside} side, but no clear way was found there, so it is wired on the {faceside_b} side.",
    "{net} prefers the {faceside} side, but {count} of its {total} connections are wired on the {faceside_b} side: {covered} because its pins there are under {refs}, {open} because no clear way was found for them there.",
    "{net} prefers the {faceside} side, but it is wired on the {faceside_b} side: {covered} of its connections because its pins there are under {refs}, {open} because no clear way was found for them there.",
    "{net} is wired on the {faceside} side on {count} of its {total} connections.",
    "{net} is wired on the {faceside} side.",
    "{pins} are under the bodies, so each wire ends in the free hole beside it, and a short lead offcut underneath joins that hole to its pin.",
    "{pins} are under the body, so each wire ends in the free hole beside it, and a short lead offcut underneath joins that hole to its pin.",
    "{pins} is under the body, so its wire ends in the free hole beside it, and a short lead offcut underneath joins that hole to the pin.",
    "{count} needed an insulated wire or jumper",
    "{count} pad to measure for isolation",
    "{count} pads to measure for isolation",
    "{count} wiring orders tried",
    "Nothing to re-route",
    "{count} old conductor removed",
    "{count} old conductors removed",
    "{count} connection wired again",
    "{count} connections wired again",
    "{count} conductor now",
    "{count} conductors now",
    "Nothing to do: every net is already right on this board.",
    "{count} cut",
    "{count} cuts",
    "{count} link",
    "{count} links",
    "{count} jumper",
    "{count} jumpers",
    "{count} problem",
    "{count} problems",
    # -- what the planners and the router could not do, where it is explained -------------
    "{ref}: {hole} -> {to}, turned to {degrees} deg",
    "{ref}: {hole} -> {to}",
    "... and {count} more",
    "{pin} ({net}) and {pin_b} ({net_b}) share the strip through {hole} and there is no free hole between them to cut. Move one of the parts.",
    "{pin} ({net}) and {pin_b} ({net_b}) are in one clip, {hole} and {hole_b}: the breadboard joins them and nothing can be cut. Move one of the parts.",
    "{count} pin(s) of {net} could not be found on the board: the part is not placed, its footprint is not in the library, or the netlist names a pin the footprint does not have. Nothing was linked to them.",
    "{count} part(s) of {net} stand where the breadboard has no hole, so nothing was linked to them. Move them onto the holes.",
    "{pin} is in the {edge} {sign} rail at {hole}, which is for {netclass}, and this is a pin no net declares. Move the part off the rail.",
    "{pin} is in the {edge} {sign} rail at {hole}, which is for {netclass}, and this is a {netclass_b} net. Move the part off the rail.",
    "Part of {net} (at {holes}) cannot be reached: every hole of its clip already has a lead in it. Move a part so its clip has a hole free for a jumper.",
    "Part of {net} (at {holes}) cannot be reached: its strip has no hole left that a link can be soldered into. Move a part so the strip has a free hole.",
    "No route found from {hole} to {to}. No wire is allowed by the current crossing policy, so only a solder trace was tried.",
    "No route found from {hole} to {to}. Every strategy was blocked — try moving a part, or allow a top jumper.",
    "{hole} has no pad to solder to — a mounting bore or an edge-connector finger is there. Move the part.",
    "Endpoint is outside the board.",
    "Start and end are the same hole.",
    "The router found no route.",
    "Skipped {count} unconnected nets",
    "Skipped {count} unconnected net",
    "its footprint is surface-mount, which a perfboard cannot take",
    "its footprint is surface-mount, so it goes on a DIP adapter, numbered pin for pin",
    "left out: a mounting hole, fiducial or logo is nothing to solder",
    "a resistor stood on end with its leads off the 0.1 inch grid has no footprint here; it was laid flat",
    "a diode stood on end with its leads off the 0.1 inch grid has no footprint here; it was laid flat",
    "relay pinouts differ between makers; replace it with one that matches the relay in hand",
    "only the 6 mm and 12 mm four-leg push buttons are here; this one was guessed",
    "a module's KiCad footprint numbers its pins down one side and up the other, this program's across its rows, and its value names no module in the catalog; give it one (\"Arduino Nano\", \"Raspberry Pi Pico\") and its pins are renumbered by name",
    "only the upright three-leg TO-220 is here; a flat or five-leg one is not",
    "no footprint in the schematic; it was guessed from the reference",
    "pins renumbered to the part's own: {renumbered}",
    "{count} pins renumbered to the part's own numbers, by their names",
    "pins numbered here, with their names on the part: {numbered}",
    "{count} pins numbered here, with their names on the part",
    "{miswired} -- the board would be wired for the wrong pinout",
    # -- what an import or a hand-edited board file said on the way in --------------------
    'Component "{ref}" has no footprint; one will be guessed from its reference',
    'Skipped a component with no "ref" field',
    'Skipped a node with missing "ref"/"pin" in net "{name}"',
    'net "{name}" has only {count} nodes',
    'net "{name}" has only {count} node',
    'Net "{name}" has no "code" field; using a positional id',
    'Net "{name}" shares its code with another net; imported as "{new}"',
    'Symbol "{ref}" references missing lib_symbol "{lib}"',
    'Skipped a symbol "{lib}" with no Reference property',
    'Component "{ref}" is marked "exclude from board" in KiCad and was left out',
    'Sub-sheet "{sheet}" has no Sheetfile property; skipped',
    'Sub-sheet "{sheet}" was not found and was skipped',
    'Sub-sheet "{sheet}" could not be parsed: {detail}',
    'Sub-sheet "{sheet}" is not a valid (kicad_sch ...) file',
    'Sub-sheet "{sheet}" exceeds maximum hierarchy depth ({count})',
    'Circular sub-sheet reference skipped: "{sheet}"',
    'Net "{name}" merges multiple labels: {labels}',
    'Unknown property "{field}" was ignored.',
    'Reference "{ref}" is used by more than one component. Every net node names a part by reference, so the wiring cannot tell them apart.',
    'Reference "{ref}" is used by more than one part or component, so the wiring cannot tell them apart.',
    '"{field}" is on the solder side but not mirrored; it was mirrored, since a part put in from underneath has its pins reflected.',
    'The sheet places a symbol for "{id}", which is not a part or a component in this document. Ignored.',
    'The sheet places the symbol for "{id}" more than once; only the first is kept.',
    '"{field}" is more than {count} m away, so it was left out.',
    "{field}: {detail} The document still loaded -- this will be reported by DRC.",
    # -- what the sheet says about what it could not draw (``SchematicDrawing.notes``) ----
    "{net}: only one pin, so it is drawn as a stub",
    "{net}: no pin of this net could be drawn",
    "{net}: {ref} pin {pin_no} is not on the sheet",
    "{ref}: wired by a net, but neither on the board nor in the design",
    "{ref}: footprint '{footprint}' is not in the registry",
    "{ref}: the netlist names pin(s) {numbers}, which {footprint} does not have",
    "{ref}: names pin(s) {numbers}, which {footprint} does not have",
    "{ref}: roles for {covered} of {count} pins, drawn as a numbered box",
    "{ref}: a role for pin {pin_no}, which the package does not have, drawn as a numbered box",
    "{ref}: a role for pins {pinlist}, which the package does not have, drawn as a numbered box",
    "{count} part(s) have no place on this sheet yet and are parked at the right-hand edge: {refs_listed}",
    "1 wire on the sheet ends on nothing and joins no net",
    "{count} wires on the sheet end on nothing and join no net",
    # -- what a command says when it refuses: the ones a person meets in the window --------
    "{a} is on {net_a} and {b} is on {net_b}. Joining two nets is a change to the circuit — disconnect one of the pins first.",
    "{net_a} and {net_b} are a supply and a ground: joining them would short one to the other. To move a single pin across, disconnect it from its net first.",
    "{ref} is locked.",
    "{ref} is on the solder side, which is what mirrors it; move it to the component side instead.",
    "{ref} cannot go on the solder side of a breadboard: a breadboard has no underside to put a part on.",
    "{ref} cannot be on the solder side unmirrored: a part put in from underneath is turned over, which reflects its pins.",
    "{ref} is already on the solder side.",
    "{ref} is already on the component side.",
    'A component with ref "{ref}" is on the board.',
    'A schematic part with ref "{ref}" is already in the design. Place that one instead, or give this a different reference.',
    'A component with ref "{ref}" already exists.',
    "Pin 1 of {ref} at {hole} is outside the {cols}x{rows} board.",
    'Renaming to "{ref}" would put {pins} on two nets at once, because something already wired those pins under that reference.',
    '{pin} already belongs to net "{net}". Disconnect it from there first -- a pin can only be on one net.',
    '{pin} is already on net "{net}".',
    'A net called "{name}" already exists.',
    "A net needs a name.",
    "A part needs a reference designator.",
    "A component needs a non-empty reference.",
    "{a} and {b} are not on one net, so there is no connection between them to draw.",
    "A wire has to go between two different pins.",
    "{a} is an end of that wire already; a branch has to come from another pin.",
    "No wire is drawn from {a} to {b} to branch off.",
    "The wire from {a} to {b} no longer joins one net, so it is not drawn and nothing can branch off it.",
    "The track at {hole} is already cut.",
    "There is already a mounting hole at {hole}.",
    "A breadboard has no tracks to cut; its clips are fixed.",
    "{listed} would fall outside a {cols}x{rows} board.",
    "Select the parts to turn first.",
    "Turned, these parts would not fit on the board.",
    "Select the parts to mirror first.",
    "Select at least {count} parts on the board to align or distribute them.",
    "Those parts are already lined up.",
    "A board needs a name; it cannot be blank.",
    "A text note needs something in it.",
    "A label with nothing in it is an invisible thing on the board that still has to be found to be deleted.",
    'Net "{name}" does not have pin(s) {pins}.',
    "Select at least {count} items on the sheet to align them.",
    "Select at least {count} items on the sheet to distribute them.",
    "There are no parts on this sheet to arrange.",
    "No symbol on this sheet has been positioned by hand.",
    "None of those symbols has been positioned by hand.",
    "Nothing to paste on the sheet.",
    "Every reference is already numbered that way.",
    "Two parts would share the same reference.",
    "A part reference cannot be empty.",
    "The wire is already drawn that way.",
    "The wire already ends on {a}.",
    "A wire is drawn from {a} to {b} already.",
    "That end of the branch from {a} lands on a wire, not a pin; draw the branch again to put it somewhere else.",
    "The wire from {a} to {b} no longer joins one net, so it is not drawn.",
    "{a} branches off that wire already, so the wire cannot end on it as well.",
    "No wire is drawn from {a} to {b}.",
    "No wire on the sheet joins those pins.",
    "A wire starting on another wire has to end on a pin.",
    "A wire starting on a port has to end on a pin.",
    "A port on the sheet names the net it stands for.",
    "{net} is a {netclass} net, so it is not a supply: put a label with its name there instead.",
    "{net} is a {netclass} net, so it is not a ground: put a label with its name there instead.",
    "{pin} is on {net}, a {netclass} net: a supply called {name} would make it something else. Take the pin off {net_b} first.",
    "{pin} is on {net}, a {netclass} net: a ground called {name} would make it something else. Take the pin off {net_b} first.",
    "{pin} is on {net}, a {netclass} net: joining it to {name} would put the whole of {net_b} on a signal. Take the pin off {net_c} first.",
    "{net} cannot be joined into itself.",
    "{pin} is on no net, so there is nothing to put a part in line with.",
    "A net's declared current must be a positive number of amps; got {said}. Pass null to say nothing about it instead.",
    "A text note with nothing in it is an invisible thing on the drawing that still has to be selected to be deleted.",
    "That note is already like that.",
    "That label is already like that.",
    "Text height has to be a positive number of mm.",
    "A label {x} x {y} mm from {hole} is past the edge of the board, where it would be written on nothing.",
    "A label {hole} is outside the {cols}x{rows} board.",
    "A mounting hole needs a positive diameter.",
    "A screw head ({head} mm) cannot be smaller than the hole it goes through ({bore} mm).",
    "An edge connector needs a non-negative start and at least one finger.",
    "A {count}-finger run starting at index {start} runs past the {positions} positions along the {edge} edge.",
    "Finger width must be positive and under the {pitch} mm pitch, else neighbouring fingers touch; got {mm} mm.",
    "The {edge} border has no room for a finger outside the grid: the board's edge is {mm} mm from the outermost holes. Put the strip on the holes instead, or give the board a border.",
    "An outside finger reaches in from the board edge and must be over 0 mm and at most {room} mm, short of the outermost pads; got {mm} mm.",
    "Finger length is measured in from the board edge and must be over {least} mm (to reach its own hole) and at most {most} mm (before it reaches the next hole in); got {mm} mm.",
    "Another edge connector already has a finger at {hole}.",
    "A breadboard has no mounting holes.",
    "A breadboard has no mounting holes; remove them first.",
    "A breadboard has no edge connectors.",
    "A breadboard has no edge connectors; remove them first.",
    "Pitch and pad/drill diameters must be positive.",
    "Drill diameter must be smaller than the pad.",
    "An oblong pad needs a pad length longer than its {mm} mm width; got {said}. A pad that is as long as it is wide is a round pad.",
    "A board border cannot be negative.",
    "A printed line needs some text.",
    "Conductor {wire} passes through {hole}, outside a {cols}x{rows} board.",
    "The track cut at {hole} would fall outside a {cols}x{rows} board.",
    "The label “{said}” at {hole} would fall outside a {cols}x{rows} board.",
    "Mounting hole {wire} at {hole} would fall outside a {cols}x{rows} board.",
    "Edge connector {wire} runs to index {last} along the {edge} edge, past the {positions} available on a {cols}x{rows} board.",
    "Edge connector {wire} has {mm} mm fingers, which at a {pitch} mm pitch would touch each other.",
    "Edge connector {wire} stands in the {edge} border, which on this board leaves no room for it beside the outermost pads.",
    "Conductor {wire} is laid on the finger at {hole}, which this change takes away. Delete the solder on it first.",
    "A height limit must be a positive number of millimetres; got {said}. Pass null to remove the limit instead.",
    "This board has no pads on the component side, so solder can only be laid underneath.",
    "{hole} is a finger with no hole: only solder goes on it, and only on a face it has copper on.",
    "{hole} is a finger with no hole: only solder goes on it, and only on a face it has copper on (this one is on the {face}).",
    "{start} and {end} are not two fingers on one edge: a rail runs along one strip, from the finger beside an outermost hole ('A2/L') to another.",
    "A rail needs two fingers, or at least one bridge.",
    "{hole} is not beside this rail: a bridge joins an outermost hole to the finger beside it, and that finger has to be one the rail is laid on.",
    'A cable with ref "{ref}" is in the system.',
    'A cable with ref "{ref}" is already in the system.',
    'A part with ref "{ref}" is on a board.',
    'A part with ref "{ref}" is in the design.',
    'A component with ref "{ref}" is on {board}.',
    "A cable needs a reference, such as W1.",
    "{ref}'s {end} end is fitted to a part that is not on board {board_id}.",
    "Take {ref} off it first.",
    "{ref} has no wires; a cable carries at least one.",
    "{ref}'s length has to be more than nothing.",
    "{ref} runs from a connector back to itself.",
    "Two wires of {ref} land on {ref_b} pin {pin_no}.",
    "The first board is the document itself and cannot be taken out of it.",
    "{ref} reaches this board; take it off first.",
    "{refs_listed} reach this board; take them off first.",
    "The part is on that board already: move it there instead.",
    "{ref} is already drawn there.",
    "{ref} is on the board: only a part on wires or on a cable is drawn beside it.",
    "{ref} pin {pin_no} ({net}): {ref_b} has no pin on {net_b}.",
    "{ref} pins {numbers} ({net}): {ref_b} has no pin on {net_b}.",
    "{net} is on {ref} pin {pin_no} and {ref_b} pins {numbers}: which goes to which is yours to say.",
    "{net} is on {ref} pins {numbers} and {ref_b} pin {pin_no}: which goes to which is yours to say.",
    "{net} is on {ref} pins {numbers} and {ref_b} pins {others}: which goes to which is yours to say.",
    # The parts in the drawer (``stock``).
    "The list is not readable JSON.",
    "The first row has to name the columns: value, case, quantity, note.",
    "Row {row} has more cells than the row of headings, and was left out: a value with a comma in it goes in quotes, as \"4,7k\".",
    "Row {row} is not readable, and the list was read up to it.",
    "Row {row} names no part, and was left out.",
    "Row {row} says no number of parts, and was left out.",
    'Row {row}: "{text}" is not a number of parts, and the row was left out.',
    'Row {row}: no case is called "{text}". The part is counted, but check that it fits.',
    "Its case is not on the list: check that it fits.",
    "It is in another case: its legs may not reach the same holes.",
    "{value} instead of {wanted}: {percent}% lower.",
    "{value} instead of {wanted}: {percent}% higher.",
    "Check that it is rated for {rating}.",
    "Check that it has no plus and minus side.",
    "Its colour is not on the list: check it against {wanted}.",
    "{value} is another version of {wanted}: compare their datasheets.",
    # Why a package was replaced (``footprints.SUPERSEDED_FOOTPRINTS``).
    "is numbered as the mirror image of a real two-row header: a ribbon cable, a programmer or a module plugged onto it has its odd and even pins swapped",
    "draws a GY-521's board on the wrong side of its header, the mirror image of the real one: a module laid over it puts each pin in its mirror's hole, VCC in INT's",
    "is a solid block where the SSD1306 module is a board standing 8.5 mm up on its header: it is drawn as a grey slab, and a short part beside the header cannot go under it",
    "says the tallest thing on an nRF24L01+ module stands 2 mm, where its crystal, an HC-49/US can, stands up to 3.8 mm (YXC's drawing): a part that fits under 2 mm of room may not fit under the module",
    "puts an HC-SR04's body 2.75 mm behind its pins, where nothing stands, and stops it 3.9 mm short of where its transducers reach in front: a part placed there stands where the cans are, and nothing says so",
    # What a board made in a factory leaves out (``gerber_export``).
    "There is no room for a track from {hole} to {hole_b}: join them with a wire on the finished board.",
    "The connection from {hole} to {hole_b} leaves the board and was left out.",
    "Skipped unknown footprint '{footprint_id}' on {ref}.",
    # -- a board's own printed numbering (geometry.parse_legend_runs), as Board Setup
    # says why OK is held off
    "A printed legend needs at least one run, such as A-Z or 1-60.",
    '"{piece}" is not a run: it needs a first label, as in A-Z.',
    "{first}–{last} cannot be printed: it counts backwards.",
    "{first}–{last} cannot be printed: a run is capital letters to capital letters (A–Z) "
    "or a number to a number (1–60), one kind to a run.",
    "{first}–{last} cannot be printed: in doubled letters a label is one letter repeated (A, BB, CCC).",
    "A printed {axis} legend's letters go on past Z as one of: spreadsheet, doubled; not {letters}.",
    "Cannot use the printed numbering as hole addresses: some holes have no printed label.",
    "Cannot use the printed numbering as hole addresses: a label repeats on the same axis.",
)

#: Every DRC and LVS finding as the findings panel shows it in English, after
#: ``finding_text`` has named the copper and the parts: the key ``say_finding`` says
#: it by. A rule added to drc.py or lvs.py without a line here is shown in English,
#: which ``test_engine_text`` notices across every board in the repository.
FINDING_TEMPLATES: tuple[str, ...] = (
    "{ref}'s package \"{package}\" {older}. Put it on \"{package_b}\" with Use the Current Package in Properties, then draw its wires again: it stays in the same holes, but each pin is in another one.",
    "{ref}'s package \"{package}\" {older}. Choose the part again under Properties' Change… -- one step, its pins stay where they are -- or from the Library: it is \"{package_b}\" now.",
    '{ref} uses footprint "{footprint_id}", which is not in the library and cannot be generated, so it cannot be drawn or built.',
    'Component {ref} (anchored at {hole}) and {ref_b} (anchored at {hole_b}) have overlapping body outlines.',
    'Component {ref} (anchored at {hole}) and {ref_b} (anchored at {hole_b}) have overlapping bodies.',
    'Component {ref} (anchored at {hole}) and {ref_b} (anchored at {hole_b}) are {mm} mm apart, closer than the {mm_b} mm body clearance this design asks for.',
    'Component {ref} (anchored at {hole}) has a pin under the body of {ref_b} (anchored at {hole_b}).',
    'Component {ref} is {whole} off the board: {count} of its {total} pin hole(s) fall outside the {cols}x{rows} grid (e.g. {hole}).',
    'Component {ref} (anchored at {hole}) hangs {mm} mm past the {edges} of the board: its pins are in holes but part of its body is over nothing. {advice}',
    'The part is larger than the board in that direction.',
    'Moving it {count} hole(s) in from the {edges} clears it; a part overhanging on purpose -- a TO-220 reaching a heatsink off the edge -- can stay.',
    'Screw terminal {ref} (anchored at {hole}) takes its wires in from the {side}, and {names} {verb} in front of the entries ({ref_b} {mm} mm from them; a wire needs {mm_b} mm clear to go in straight). Turn {ref_c} to face a clear side -- a board edge is best -- or move what is in the way.',
    'Screw terminal {ref} (anchored at {hole}) stands on the {on} edge{plural} of the board but takes its wires in from the {side}: every wire has to come in from outside and double back over the board to reach it. Turn {ref_b} so its entries face the {edge} edge.',
    'Hole {hole} has more than one component pin landing on it: {names}.',
    '{ref} ({archetype}, at {hole}) sits {mm} mm from {ref_b} ({archetype_b}, at {hole_b}), inside the {mm_b} mm heat clearance. An electrolytic loses roughly half its rated life for every 10 °C it runs hotter — move it, turn the tab away, or expect to replace it.',
    '{ref} ({footprint}, at {hole}) stands {mm} mm above the board, over the {mm_b} mm of clear height this build declares. Lay it down, choose a lower-profile part, or raise the limit if the case turned out to be deeper.',
    '{ref} ({mm} mm tall) stands in front of the USB socket of {ref_b}, which faces the {side}: a cable passes only over what is lower than {mm_b} mm there. Turn {ref_c} so that its socket faces a board edge, or move {ref_d}.',
    '{ref} ({mm} mm tall) sits under {ref_b}, whose board is {mm_b} mm up: fit it first; it cannot be reached afterwards without lifting the module.',
    '{ref} extends under the {mm} mm screw head of mounting hole {mount} at {hole}. The screw cannot be fitted without pressing on the part.',
    "Conductor {wire} ({hole} to {hole_b}) lies across mounting hole {mount} at {hole_c}, where the screw goes through. Lay it round the screw.",
    "Conductor {wire} ({hole} to {hole_b}) lies under the {mm} mm screw head or nut of mounting hole {mount} at {hole_c}. The screw cannot be fitted without pressing on the wire. Lay it round the screw.",
    "Mounting hole {mount} at {hole} breaks out through the edge of the board, {mm} mm past it: it is a notch and not a hole, and does not hold a screw. Move it in from the edge.",
    "Pin {pin_no} of {ref} (net '{net}') is not connected to anything: no conductor touches it and it shares no hole with another pin.",
    '{ref} pin {pin_no} sits at {hole}, where mounting hole {mount} has removed the pad. There is nothing there to solder to — move the part, or move the mounting hole.',
    '{ref} pin {pin_no} sits at {hole}, which is part of edge connector {connector}. A finger is solid copper with no hole through it, so the lead cannot be fitted there — move the part, or shorten the connector.',
    '{ref} pin {pin_no} is at {hole}, where the breadboard has no hole — move the part onto the holes.',
    '{ref} pin {pin_no} sits at {hole}, where the track has been cut. The cut took the pad with it, so there is nothing there to solder to — move the part, or move the cut.',
    '{ref} pin {pin_no} is in the {rail} {sign} rail at {hole}, which is for {railclass}, and it is on {netwhat}. It works, but the board then says {sign_b} over it — move the part off the rail.',
    'Conductor {wire} is {whole} off the board: {count} of its {total} hole(s) fall outside the {cols}x{rows} grid (e.g. {hole}).',
    'Conductor {wire} ({kind}) and conductor {wire_b} ({kind_b}) cross each other near {hole} on the {face} side, between holes rather than at one. Neither kind can cross: on perfboard they would touch and short. Reroute one of them, or make it an insulated wire — which may cross — or let the router lay an insulated hop just over the crossing.',
    'Conductor {wire} ({kind}) and conductor {wire_b} ({kind_b}) both occupy hole {hole} on the {face} side without being part of the same electrical net — this is a physical short. Reroute one of them, or replace it with an insulated conductor that can safely cross.',
    'Solder trace {wire} has an invalid path: {reason}',
    'Conductor {wire} is a {kind} on the {face} side; on a solderless breadboard nothing is soldered and nothing runs underneath — use a jumper wire.',
    "Pure solder trace {wire} spans {count} pads on {board_material} (phenolic) board — beyond the {limit}-pad threshold. Phenolic pads lift under sustained soldering heat far more readily than FR-4; add a wire spine ('solder-trace-wired') or split the run.",
    "Pure solder trace {wire} spans {count} pads, beyond the {limit}-pad feasibility threshold. Long pure-solder runs are mechanically unreliable and hard to reflow evenly; consider a wire spine ('solder-trace-wired').",
    "{wirekind} {wire} is AWG {awg}{why}, {dia} mm of copper, and this board's holes are drilled {drill} mm: its ends will not go through them. Lap-solder it onto the pad faces instead, or bring this current onto the board on a terminal rated for it.",
    'Lead bend on {ref} pin {pin_no} spans {count} holes ({hole} to {hole_b}), beyond the {limit}-hole reliability threshold. A long bent lead is mechanically fragile — use a wire instead.',
    'Conductor {wire} is soldered at {hole}, where mounting hole {mount} has removed the pad.',
    'Conductor {wire} is soldered at {hole}, which is part of edge connector {connector} and has no hole through it.',
    'Conductor {wire} ends at {hole}, where the breadboard has no hole.',
    'Conductor {wire} is soldered at {hole}, where the track has been cut and the pad is gone.',
    'Top jumper {wire} passes under {ref}, which is {height} and covers {hole}. Solder the jumper before fitting {ref_b}, or the part has to come off to reach it.',
    'Top jumper {wire} passes under {ref}, which is {height} and covers {hole}. Push in the jumper before fitting {ref_b}, or the part has to come off to reach it.',
    "{wirekind} {wire} runs under {ref}, which is on the solder side and covers {hole}. Lay it before fitting {ref_b}, or the part has to come off to reach it.",
    "{wirekind} {wire} runs under {ref} on the component side and covers {hole}. Copper on the component side is laid after the parts, so it cannot be laid there once {ref_b} is fitted: route it clear of {ref_c}.",
    "{wirekind} {wire} is on the component side, where this board has no pads to solder to. Lay it on the solder side.",
    "{wirekind} {wire} is soldered at {hole}, {ref}'s pin, on the component side, where {ref_b}'s body sits on the board over the pad: the joint cannot be made. Lay it on the solder side.",
    "{wirekind} {wire} is soldered at {hole}, {ref}'s pin, on the component side, under {ref_b}'s body. Fit {ref_c} with its leads left about {mm} mm long so the iron reaches the pad, or lay it on the solder side.",
    "{wirekind} {wire} is soldered at {hole}, {ref}'s pin, on the solder side, where {ref_b}'s body sits on the board over the pad: the joint cannot be made. Lay it on the component side.",
    "{wirekind} {wire} is soldered at {hole}, {ref}'s pin, on the solder side, under {ref_b}'s body. Fit {ref_c} with its leads left about {mm} mm long so the iron reaches the pad, or lay it on the component side.",
    "The solder on the fingers {hole} to {hole_b} is joined to no hole of the board, so it carries nothing. Bridge a finger to the hole beside it.",
    "Solder trace {wire} crosses {mm} mm of bare board between {hole} and {hole_b}, wider than solder spans ({mm_b} mm). Lay it over a wire spine ('solder-trace-wired').",
    "{ref}'s joint at {hole} is under {ref_b}, on the solder side. Solder {ref_c} before fitting {ref_d}, or the joint cannot be reached or reworked.",
    "{ref}'s joint at {hole} is under {ref_b}, on the component side. Solder {ref_c} before fitting {ref_d}, or the joint cannot be reached or reworked.",
    "{ref} is on the solder side of a single-sided board, so its leads are soldered on the solder side, and its body sits on the board over its joints ({holes}): the iron cannot reach them. Put it on the component side, or use a double-sided board.",
    "{ref} is on the solder side of a single-sided board, so its leads are soldered on the solder side, under its own body ({holes}). Leave the leads about {mm} mm long so the iron reaches the pads, or use a double-sided board.",
    '{wirekind} {wire} lies across {hole}, where {soldered} is soldered on another net. The netlist joins a wire only at its ends, but bare copper resting on a solder joint is a short at the bench. Route it clear of {hole_b}, or use insulated wire, which may pass over.',
    'Solder trace {wire} passes through {hole}, whose orthogonal neighbour {hole_b} belongs to a different net (~{mm} mm of copper-to-copper gap {direction} on this board). Dragging solder along the trace risks bridging the two nets — the most common way a perfboard build fails. Verify clearance between {hole_c} and {hole_d} before soldering.',
    "High voltage: net '{net}' ({volts} V) conductor {wire} runs through {hole}, directly next to {hole_b} on a different net. 2.54 mm hole spacing is near the practical creepage limit above {limit} V — increase clearance (skip a row/column) or reroute before building.",
    'Conductor(s) {wires} form an isolated island at {holes} with no component pin attached -- likely a stray solder trace, wire or bridge left over from editing.',
    'CRITICAL SHORT (power tied to ground): {where} ties together schematic nets {netnames} -- pins {pins}. This is almost certainly a solder bridge; separate the pads and re-measure isolation before applying power.',
    'SHORT: {where} ties together schematic nets {netnames} -- pins {pins}. This is almost certainly a solder bridge; separate the pads and re-measure isolation before applying power.',
    'CRITICAL SHORT (power tied to ground): schematic nets {netnames} are joined through the plating of {plated} -- pins {pins}. A plated hole is one piece of copper, so solder of one net on one face and of another on the other face meet in it; take one of them out of that hole and re-measure isolation before applying power.',
    'SHORT: schematic nets {netnames} are joined through the plating of {plated} -- pins {pins}. A plated hole is one piece of copper, so solder of one net on one face and of another on the other face meet in it; take one of them out of that hole and re-measure isolation before applying power.',
    # ``partlist``, not ``refs``: ``refs`` is said as "the bodies of ..." (a face note's
    # covered pins), and "BT1, R1, U1 gövdelerinin henüz kartta yerleştirilmedi" was the
    # Turkish panel's first LVS line on a circuit with nothing placed yet.
    "Net '{net}' references pin(s) {pins}, but component(s) {partlist} are not placed on the board.",
    "Net '{net}' references pin(s) {pins} on component(s) {partlist}, whose footprint could not be resolved.",
    "Net '{net}' is unrouted: all {count} of its pins are present on the board but none of them are connected to each other yet.",
    "Net '{net}' is open: its pins are split across {count} separate physical connections instead of one -- {groups}.",
    "Net '{net}' declares {amps} A but solder trace {wire} ({buildup} buildup{spine}) has an estimated cross-section of {area} mm² (~{cap} A capacity at {density} A/mm²) — inadequate. Estimated resistance ~{mohm} mΩ over {length} mm, giving a ~{mv} mV drop at rated current.{recommendation}",
    "Net '{net}' declares {amps} A but {wirelabel} {wire} {stated} {area} mm² (~{cap} A capacity at {density} A/mm²) — inadequate.{gauge_advice}",
    'No hookup wire up to AWG {awg} carries that: split it across parallel runs, or bring this current onto the board on a terminal rated for it.',
    'Use AWG {awg} or heavier.',
    "Use AWG {awg} or heavier. AWG {awg_b} is {dia} mm of copper and will not go through this board's {drill} mm holes, so it has to be lap-soldered onto the pads or the current brought in on a terminal.",
    # -- the circuit (erc.py) -------------------------------------------------------------
    # A chip's supply left open, the module's ground first: its ending is its own sentence,
    # and ``consequence`` is only ever one of the chip's.
    "{ref} has no value, so nothing says which one to fit.",
    "{ref} is between {net} and {net_b} with no resistor: nothing limits its current, so it or the pin that feeds it can burn out.",
    "{ref} is across the coil of {ref_b} the wrong way round: whenever {chip} is on, it is a short circuit. Its banded end belongs on {net}.",
    "{ref} is the wrong way round: its - is on {net} and its + on {chip}.",
    "{ref} is the wrong way round: whenever {chip} is on, it is a short circuit. Its banded end belongs on {net}.",
    "{ref} is the wrong way round: current goes through it past {ref_b}, which then cannot hold its voltage. Its banded end belongs on {net}.",
    "{ref} is the wrong way round: like this it joins {net} to {net_b}, a short circuit. Its banded end belongs on {net_c}.",
    "{ref} is the wrong way round: current from {net} goes straight through it as through an ordinary diode, so it holds no voltage. Its banded end belongs on {net_b}.",
    "{ref} stays on whatever the program does: its {lead} is on {volts} V, and {name} of {chip} goes up to {limit} V only, which does not switch it off.",
    "{chip}'s {name} only pulls down and never gives power: {ref}, which goes from it to ground, gets nothing.",
    "{chip}'s {name} only pulls down, and nothing brings {net} up, so {ref} is never switched on.",
    "{chip} is made for a display with a common cathode, and {ref} has a common anode: it stays dark or lights the wrong segments.",
    "{chip} is made for a display with a common anode, and {ref} has a common cathode: it stays dark or lights the wrong segments.",
    "{refs} in a row need about {volts} V to light, and {net} has {limit} V.",
    "{ref} needs about {volts} V to light, and {net} has {limit} V.",
    "{chip} lets go of the coil of {ref} with its COM on nothing: the voltage then jumps and can kill the chip. Join COM to {net}.",
    "{chip}'s {name} is straight on {net}: a short circuit whenever it goes low.",
    "{chip}'s {name} is straight on {net}: a short circuit whenever it goes high.",
    "{ref} makes {volts} V, and {net} brings {limit} V to its OUT: that belongs on its IN.",
    "{ref}'s {lead} goes to {name} of {chip} and its {first} to {net}: the two are the wrong way round.",
    "{ref}'s ADJ is straight on {net}: it belongs between two resistors, and the supply on IN.",
    "{ref}'s {name} is on nothing, so nothing empties its capacitor: its output changes once and stays so.",
    "{ref}'s {name} is on nothing, so once started it never knows when to stop.",
    "{ref}'s {name} is on nothing, so it starts by chance or never.",
    "{name} of {chip} reads nothing useful from {ref} alone: it takes a resistor from that pin to {net} to make a voltage of it.",
    "{ref} needs at least {cap} µF from its OUT to ground: without it the voltage it makes is not steady.",
    "{ref} has no capacitors to ground: without them the chip may not start, or not each time.",
    "{netlist} all draw from {name} of {ref}, which has about half an ampere to give, and one servo that is held takes more.",
    "{ref}'s leg {lead} is on nothing, and with only one leg joined no current goes through it.",
    "{ref}'s leg {lead} is on nothing: it switches only with all three of them joined.",
    "{ref}'s {lead} is on nothing: it is read over SDA and SCL together.",
    "{ref}'s leg {lead} is on nothing, so turning it changes nothing: one end goes to the supply, the other to ground.",
    "{ref}'s {lead} is on nothing, so nobody tells it what to play.",
    "{ref_b} switches the coil of {ref} with no diode across it: when it lets go, the voltage jumps and can kill the transistor. Put a diode across the coil, its banded end on {net}.",
    "{ref_b} holds the MISO wire of {chip} even when nobody asks it, so {ref} is not heard beside it. Use only one of the two, or a card module that lets go of that wire.",
    "{ref} is said to be at I2C address {address}, where a display like this cannot be: one with a PCF8574 on its back is at 0x20 to 0x27, and one with a PCF8574A at 0x38 to 0x3F. It is taken to be at {at}.",
    "{ref} is said to be at I2C address {address}, where a display like this cannot be: it is at 0x3C or 0x3D. It is taken to be at {at}.",
    "{netlist} answer at the same I2C address, {address}, so a program cannot talk to one of them alone.",
    "{ref} has its supply, but {chip} cannot use it yet: {netlist} still to be joined.",
    "{chip} has no free pin left for {netlist}.",
    "{ref} is wired but for what switches it: join {lead} to a pin of {chip}.",
    "{ref} is wired but for what reads it: join {lead} to a pin of {chip}.",
    "{ref} does nothing with {netlist} left open: join that to its logic supply, or to a pin a program holds high.",
    "{ref} cannot be relied on with {netlist} left open: join that to its logic supply, or to a pin a program holds high.",
    "{ref} cannot be relied on with {netlist} left open: join that to ground, or to a pin a program holds low.",
    "{ref} does nothing with {netlist} left open: join that to ground, or to a pin a program holds low.",
    "{ref} pin {pin_no} ({name}) goes up to the {volts} V it runs on, and {first} of {chip} takes 3.3 V. That can damage the controller.",
    "{ref} takes at most {limit} V at {lead}, and {net} gives it {volts} V: that can destroy it.",
    "{ref} asks for at least {limit} V at {lead}, and {net} gives it {volts} V: it may not work.",
    "{ref} is the wrong way round: its {lead} is on {net}, where its {name} belongs, so it does not switch as it should.",
    "{ref} is the wrong way round: its cathode goes to {lead} of {chip} and its anode to {net}, so it never lights.",
    "{ref} is the wrong way round: its anode goes to {lead} of {chip} and its cathode to {net}, so it never lights.",
    "{ref}'s {name} goes to {lead} of {chip}: what one of them says on its TX, the other hears on its RX.",
    "{ref}'s {name} goes to {lead} of {chip}, which is where its {first} belongs.",
    "{ref} joins {net} straight to {net_b} when it is closed: a short circuit.",
    "{ref} joins {net} straight to {net_b} at one end of its turn: a short circuit.",
    "{name} and {lead} of {chip} are joined on {net}: when a program makes one high and the other low, it is a short circuit.",
    "{ref}'s {name} and {ref_b}'s {lead} both drive {net}: when one is high and the other low, neither is read right.",
    "{net} joins {name} of {ref} to {lead} of {chip}: two different voltages on one wire, which can destroy the board.",
    "{lead} of {chip} is straight on {net}: as soon as a program makes it an output, it can be a short circuit.",
    "{ref} brings the {volts} V of {net} to {lead} of {chip}, which takes 3.3 V. That can damage the controller.",
    "{ref} lets only about {amps} mA through {ref_b}, and an LED wants 2 to 20 mA: it stays all but dark.",
    "{ref} is {name}, and its {lead} is on {net}, where {first} belongs: no pin can switch it there.",
    "{ref} lets about {count} mA through {ref_b}, and an LED is made for 20 mA: it or the pin that feeds it can burn out.",
    "{lead} of {chip} is looked at as the board starts, and {ref} holds it high then: it may not start its program.",
    "{lead} of {chip} is looked at as the board starts, and {ref} holds it low then: it may not start its program.",
    "{ref}'s {name} goes to {lead} of {chip}, but their grounds, {net} and {net_b}, are not joined: neither can tell what the other says.",
    "{ref} is a MOSFET for 10 V on its gate, and {lead} of {chip} gives it 3.3 V: with a real load it may stay off or get hot.",
    "{ref} is straight on {lead} of {chip}: it takes more current than a pin can give, and that can kill the pin.",
    "Nothing between {lead} of {chip} and the base of {ref} holds the current down: it can kill the pin or the transistor.",
    "{lead} of {chip} can only be read, so a program cannot drive {ref} with it.",
    "{lead} of {chip} has no pull-up inside, so nothing holds it while {ref} is open.",
    "{ref} joins {lead} of {chip} to {net}, and nothing brings that pin down while it is open: it reads at random.",
    "{ref} gives a voltage, and {lead} of {chip} only knows high and low.",
    "{lead} of {chip} is one of the wires to the memory its program is in: with {ref} on it, it may not start.",
    "{ref} holds SDA and SCL up to the {volts} V it runs on, and {first} and {second} of {chip} take 3.3 V. It often works all the same, but the controller's maker does not allow it.",
    "{chip} works at {volts} V, and these inputs of {ref} take 3.3 V: {netlist}. That can damage it.",
    "{ref}'s SDA and SCL go to {first} and {second} of {chip}. The I2C that Wire uses is on its {sda} (SDA) and {scl} (SCL), so Wire does not find it.",
    "{ref}'s {line} goes to {first} of {chip}. The I2C that Wire uses is on its {sda} (SDA) and {scl} (SCL), so Wire does not find it.",
    "{ref} pin {pin_no} (DQ) has no resistor up to its supply, so nothing on {net} is heard. It takes one of about 4.7k, whatever the number of sensors on it.",
    "{ref}'s SDA and SCL have no resistor up to its supply, so I2C may not work, or stop working on a longer wire: the pull-ups inside the controller are weak. It takes about 4.7k on each wire, whatever the number of chips.",
    "{ref}'s {line} has no resistor up to its supply, so I2C may not work, or stop working on a longer wire: the pull-ups inside the controller are weak. It takes about 4.7k on each wire, whatever the number of chips.",
    "{ref} has roles for {covered} of {count} pins, so it is drawn as a numbered box.",
    "{ref} has a role for pin {pin_no}, which the package does not have, so it is drawn as a numbered box.",
    "{ref} has a role for pins {pinlist}, which the package does not have, so it is drawn as a numbered box.",
    "{ref} is connected to nothing: no pin of it is on a net with another pin.",
    "Nothing brings {net} onto the board: all that is on it takes power. Wire a connector, a battery or a regulator to it and to ground.",
    "Nothing brings power onto the board: no connector, terminal, battery clip or module is wired to {netlist}. Wire one to the supply and to ground.",
    "{cable} lands on {ref} pin {pin_no}, which {footprint_id} does not have.",
    "{net} names {ref}, which is neither on the board nor in the design.",
    "{net} names {ref} pin {pin_no}, which {footprint_id} does not have.",
    "{net} reaches no pin at all.",
    "{net} reaches only {ref} pin {pin_no}, so nothing switches {part} yet. Wire a controller's pin or a connector to it.",
    "{net} reaches only {ref} pin {pin_no}, so nothing reads {part} yet. Wire a controller's pin or a connector to it.",
    "{net} comes from {ref} pin {pin_no} and nothing runs on it yet.",
    "{net} reaches only {ref} pin {pin_no}, a supply with nothing else on it yet. Wire what gives it or what takes it; where that is there already, its label is spelled differently.",
    "{net} comes out of {ref} pin {pin_no} and leads nowhere yet.",
    "{net} is held up by {ref} and nothing else is on it yet.",
    "{net} reaches only {ref} pin {pin_no}, so it connects nothing. A label spelled differently on the pin it was meant for is the usual cause.",
    "{ref} pin {pin_no} ({pinname}) is connected to nothing, so the module shares no ground with the rest of the circuit.",
    "{ref} pins {pinlist} ({pinname}) are connected to nothing, so the module shares no ground with the rest of the circuit.",
    "{ref} pin {pin_no} ({pinname}) is connected to nothing, {consequence}.",
    "{ref} pins {pinlist} ({pinname}) are connected to nothing, {consequence}.",
    "{ref} pin {pin_no} ({pinname}) is connected to nothing, while pin {pin_b} ({pinname_b}) is. Every supply pin of a chip is meant to be connected.",
    "{ref} pin {pin_no} ({pinname}) is connected to nothing, while pins {pinlist} ({pinname_b}) are. Every supply pin of a chip is meant to be connected.",
    "{ref} pin {pin_no} ({pinname}) is on {net}, a ground net: its supply is connected to ground.",
    "{ref} pin {pin_no} ({pinname}) is on {net}, a power net: its ground is connected to a supply.",
    "{ref}'s + lead (pin {pin_no}) is on {net}, a ground net, and its - lead (pin {pin_b}) on {net_b}, a supply: it is drawn the wrong way round.",
    "{ref}'s anode (pin {pin_no}) is on {net}, a ground net, and its cathode (pin {pin_b}) on {net_b}, a supply: it is drawn the wrong way round and will never light.",
    "{ref} pin {pin_no} ({pinname}) is on {net}, but the part has nothing inside on that pin. Check whether the wire was meant for a pin beside it.",
)

_CONDUCTOR_KINDS = (
    "solder-trace-wired",
    "solder-trace",
    "bare-wire",
    "insulated-wire",
    "top-jumper",
    "lead-bend",
)

#: A kind as a command's description says it -- in words (``model.CONDUCTOR_WORDS``) -- and
#: the kind it is. A finding still names the id, and the field takes either, the longer
#: first so "reinforced solder trace" is not read as "solder trace" with text before it.
_KIND_OF_WORD: dict[str, str] = {
    word: kind for kind, word in CONDUCTOR_WORDS.items() if kind in _CONDUCTOR_KINDS
}
_KIND_PATTERN = "|".join(
    sorted((*_CONDUCTOR_KINDS, *_KIND_OF_WORD), key=len, reverse=True)
)

#: Where a figure of the power budget is from (``powerbudget``): what it says of itself, and the
#: sheets it quotes.
BUDGET_TEMPLATES: tuple[str, ...] = (
    "in the simulation",
    "in the simulation, with the pin that turns it on held there",
    "in the simulation, with its button pressed or its sensor at the other end",
    "in the simulation, averaged",
    "no figure for it at hand",
    "what is plugged in there is not on the sheet",
    "no figure for how it cools without a heatsink",
    "no figure for how it cools",
    "its capacity is not written on it, and differs from one to the next",
    "what it gives {net} and {ma} mA of its own",
    "what it gives {net}",
    "written on {ref}: {value}",
    "written on {net}",
    "{value}: what it is made for",
    *SOURCES,
)

#: What a part was told on its wires, and what became of an address (``simtraffic``). The ones with a
#: purpose at their end first, or a register would take it with it, and a count before any value.
TRAFFIC_TEMPLATES: tuple[str, ...] = (
    *CALLED_TEMPLATES.values(), *SELECTED_TEMPLATES.values(), *sorted(SAID_TEMPLATES, key=lambda one: ("{purpose}" not in one, "{count}" not in one)))

#: What each field may be. Anything not named here is any text at all, shortest first.
_FIELDS: dict[str, str] = {
    **{
        name: r"\d+"
        for name in (
            "count", "parts", "links", "cuts", "nets", "made", "closed", "considered",
            "removed", "added", "branches", "movable", "moves", "degrees", "cols", "rows",
            "cost", "other",
        )
    },
    "mm": r"-?\d+(?:\.\d+)?",
    # A board's name stops at a comma: the clause after it is its own sentence.
    "board": r"[^,]+",
    # As the engine quotes one, so that it stops at the quote and not in the next sentence.
    "board_id": r"'[^']+'",
    "kind": _KIND_PATTERN,
    "netclass": r"signal|ground|power",
    "netclass_b": r"signal|ground|power",
    "sign": r"[+-]",
    "shape": r"line|rectangle|circle|text",
    "edge": r"left|right|top|bottom",
    # A perfboard address, an edge-connector finger's cell one step off the grid ("N1/T"),
    # a breadboard's own ("e12", "T+12" -- geometry.format_hole), a breadboard position
    # with no hole, or an off-board coordinate.
    "hole": r"[A-Z]+\d+/[LRTB]|[A-Z]+\d+|[a-j]\d+|[TB][+-]\d+|column \d+ \(no hole\)|\(col -?\d+, row -?\d+\)",
    "what": r"Paste|Duplicate",
    "ref": r"[^\s]+",
    "pin": r"[^\s]+\.[^\s]+",
    "pin_a": r"[^\s]+",
    "block": r"[^']+",
    "material": r"FR\d",
    # -- what a finding is built from (FINDING_TEMPLATES) --------------------------------
    "wire": r"\S+",
    "wire_b": r"\S+",
    "ref_b": r"[^\s]+",
    "ref_c": r"[^\s]+",
    "ref_d": r"[^\s]+",
    "pin_no": r"[^\s]+",
    "kind_b": "|".join(_CONDUCTOR_KINDS),
    "whole": r"entirely|partly",
    "verb": r"stands|stand",
    "face": r"top|bottom",
    "side": r"left|right|top|bottom",
    "edges": r"(?:left|right|top|bottom)(?: and (?:left|right|top|bottom))* edges?",
    "on": r"(?:left|right|top|bottom)(?: and (?:left|right|top|bottom))*",
    "plural": r"s?",
    "direction": r"along the row|down the column",
    "rail": r"top|bottom",
    "railclass": r"signal|ground|power",
    "sign_b": r"[+-]",
    "netwhat": r"no net|a (?:signal|ground|power) net",
    "height": r"\d+(?:\.\d+)? mm tall|a part",
    "wirekind": r"Insulated wire|Bare wire|Top jumper|Bent lead|Solder trace",
    "why": r"(?: \(the gauge the cut list names for [^)]* A\))?",
    "where": r"the physical connection at .+?|an unaddressable physical connection",
    # One hole or several, by address, joined by commas only so no word between them needs
    # saying in another language.
    "plated": r"[A-Za-z]+\d+(?:, [A-Za-z]+\d+)*",
    "advice": r".+",
    "package": r"[^\"]+",
    "package_b": r"[^\"]+",
    "reason": r".+",
    "groups": r".+",
    "buildup": r"light|normal|heavy",
    "spine": r"(?: \+ \S+ mm \S+ spine)?",
    "recommendation": r"(?: Adding a wire spine typically cuts this resistance by roughly an order of magnitude\.)?",
    "wirelabel": r"insulated wire|bare wire|top jumper",
    "stated": r"is AWG \d+,|would be cut in AWG \d+, the heaviest gauge this tool names,",
    "gauge_advice": r"(?: .+)?",
    # -- a net wired off the face it prefers (autoroute.face_notes) ----------------------
    "faceside": r"component|solder",
    "faceside_b": r"component|solder",
    "refs": r"\S+(?:, \S+)*(?: and \S+)?",
    # The pins reached beside a body, by name: "J2.6", "J2.6, J2.7 and U1.4".
    "pins": r"\S+\.\S+(?:, \S+\.\S+)*(?: and \S+\.\S+)?",
    "covered": r"\d+",
    "open": r"\d+",
    # -- the circuit (erc.py) ---------------------------------------------------------------
    # "VCC", "VCC and GND", "VCC, GND, +5V and 2 more" (``erc._check_power_entry``).
    "netlist": r"\S+(?:, \S+)*(?: and \d+ more| and \S+)?",
    # "4 and 7", "4, 5, 12 and 13" (``erc._pins_phrase`` after its "pins").
    "pinlist": r"\S+(?:, \S+)* and \S+",
    "pin_b": r"[^\s]+",
    "consequence": "|".join(re.escape(said) for said in (
        "so the chip is not powered",
        "so it has no supply",
        "so the chip has no ground",
        "so the chip has no supply",
        "so what it drives has no supply",
        "so its output is not regulated",
        "so the regulator has no input",
    )),
}


@cache
def _compiled() -> tuple[tuple[str, re.Pattern[str]], ...]:
    return _compile(TEMPLATES)


@cache
def _compiled_findings() -> tuple[tuple[str, re.Pattern[str]], ...]:
    return _compile(FINDING_TEMPLATES)


@cache
def _compiled_budget() -> tuple[tuple[str, re.Pattern[str]], ...]:
    return _compile(BUDGET_TEMPLATES)


@cache
def _compiled_traffic() -> tuple[tuple[str, re.Pattern[str]], ...]:
    return _compile(TRAFFIC_TEMPLATES)


def _compile(templates: tuple[str, ...]) -> tuple[tuple[str, re.Pattern[str]], ...]:
    """Each template as a pattern: the literal parts escaped, each field its own named
    group."""
    built: list[tuple[str, re.Pattern[str]]] = []
    for template in templates:
        pattern = ""
        cursor = 0
        for match in re.finditer(r"\{(\w+)\}", template):
            pattern += re.escape(template[cursor : match.start()])
            name = match.group(1)
            pattern += f"(?P<{name}>{_FIELDS.get(name, '.+?')})"
            cursor = match.end()
        pattern += re.escape(template[cursor:])
        built.append((template, re.compile(pattern)))
    return tuple(built)


def net_class_word(net_class: str) -> str:
    """A net's class as the window's language says it."""
    return {"signal": t("signal"), "ground": t("ground"), "power": t("power")}.get(
        net_class, net_class
    )


#: Fields that are volts or amperes: "4.5" is "4,5" to a Turkish reader, beside the "3,3 V" the sentence
#: itself says. Millimetres keep the engine's point: the guide, a measured distance and the box a clearance
#: is typed into all have it.
_VOLTS_AND_AMPS = frozenset({"amps", "cap", "density", "limit", "volts"})
_DECIMAL = re.compile(r"-?\d+\.\d+")


def _word(field: str, value: str) -> str:
    """A field's value, said in the window's language where it is a word and not a name."""
    if field in _VOLTS_AND_AMPS and language() == "tr" and _DECIMAL.fullmatch(value):
        return value.replace(".", ",")
    if field == "kind":
        kind = _KIND_OF_WORD.get(value, value)
        return conductor_word(kind, guide_language(language()))  # type: ignore[arg-type]
    if field.startswith("netclass"):
        return net_class_word(value)
    if field == "shape":
        return {
            "line": t("line"), "rectangle": t("rectangle"), "circle": t("circle"),
            "text": t("text"),
        }[value]
    if field == "renumbered":
        # "1 (C) is its pin 3, 3 (E) is its pin 1" (``kicad_parts.plan_import``).
        return re.sub(
            r"(\S+) \((.+?)\) is its pin (\S+?)(?=,|$)",
            lambda m: t("{pin} ({name}) is its pin {to}").format(pin=m[1], name=m[2], to=m[3]),
            value,
        )
    if field == "numbered":
        # "R is pin 1, S is pin 2" (the same).
        return re.sub(
            r"(\S+) is pin (\S+?)(?=,|$)",
            lambda m: t("{pin} is pin {to}").format(pin=m[1], to=m[2]),
            value,
        )
    if field == "miswired":
        return re.sub(
            r"pin (\S+) is (.+?) in the schematic but (.+?) on the part(?=;|$)",
            lambda m: t("pin {pin} is {name} in the schematic but {other_name} on the part").format(
                pin=m[1], name=m[2], other_name=m[3]
            ),
            value,
        )
    if field == "edge":
        return {"left": t("left"), "right": t("right"), "top": t("top"), "bottom": t("bottom")}[
            value
        ]
    if field == "what":
        return {"Paste": t("paste"), "Duplicate": t("duplicate")}[value]
    if field.startswith("faceside"):
        return {"component": t("component"), "solder": t("solder")}[value]
    if field == "purpose":
        return t(value)
    if field == "refs":
        # The parts whose bodies cover a net's pins: Turkish says body or bodies on the
        # word after the list ("J2 gövdesinin", "J4, C6 ve RV1 gövdelerinin").
        joined = value.replace(" and ", f" {t('and')} ")
        several = ", " in value or " and " in value
        return (t("the bodies of {refs}") if several else t("the body of {refs}")).format(refs=joined)
    if field == "pins":
        return value.replace(" and ", f" {t('and')} ")
    if field == "board":
        # A board nobody named is called by its place, which the engine says in English.
        numbered = re.fullmatch(r"Board (\d+)", value)
        return t("Board {n}").format(n=numbered.group(1)) if numbered else value
    if field == "block" and value in _BUILTIN_BLOCKS:
        # The app's own circuit block, called what its window calls it; a saved one keeps
        # the name somebody typed.
        return t(value)
    return _finding_word(field, value)


#: The names of the circuit blocks the app comes with.
_BUILTIN_BLOCKS = frozenset(snippet.name for snippet in BUILTIN_SNIPPETS)

#: How a wire's kind is called in a finding, back to the id the guide's words are kept by.
_WIRE_KINDS = {
    "insulated wire": "insulated-wire",
    "bare wire": "bare-wire",
    "top jumper": "top-jumper",
    "bent lead": "lead-bend",
    "solder trace": "solder-trace",
}


def _open_group(group: str) -> str:
    """One piece of an open net -- "{R1.2} near D18" -- with where it is said in the window's
    language (``lvs._physical_net_label`` has the three things it can be)."""
    pins, _, where = group.partition("} ")
    if not where:
        return group
    if where.startswith("near "):
        said = t("near {hole}").format(hole=where.removeprefix("near "))
    else:
        said = {
            "not connected to any other pin in this net": t(
                "not connected to any other pin in this net"
            ),
            "an unaddressable connection": t("an unaddressable connection"),
        }.get(where, where)
    return f"{pins}}} {said}"


def _finding_word(field: str, value: str) -> str:
    """The words a DRC or LVS finding is built from, said in the window's language."""
    if field == "kind_b":
        return conductor_word(value, guide_language(language()))  # type: ignore[arg-type]
    if field in ("side", "rail"):
        return t(value)
    if field in ("whole", "verb", "direction"):
        # Each word its own t() call: the catalogue test finds a translated string by
        # seeing it inside t() in the source.
        return {
            "entirely": t("entirely"),
            "partly": t("partly"),
            "stands": t("stands"),
            "stand": t("stand"),
            "along the row": t("along the row"),
            "down the column": t("down the column"),
        }[value]
    if field == "face":
        return t("component side") if value == "top" else t("solder side")
    if field == "edges":
        words = " ve ".join(t(word) for word in re.findall(r"left|right|top|bottom", value))
        if value.endswith(" edges"):
            return t("{edges} edges, said from them").format(edges=words)
        return t("{edge} edge, said from it").format(edge=words)
    if field == "on":
        return " ve ".join(t(word) for word in re.findall(r"left|right|top|bottom", value))
    if field == "plural":
        return t("on the edge: several") if value else t("on the edge: one")
    if field == "railclass":
        return net_class_word(value)
    if field == "netwhat":
        named = re.fullmatch(r"a (\w+) net", value)
        if named is None:
            return t("on no net")
        return t("on a {netclass} net").format(netclass=net_class_word(named.group(1)))
    if field == "height":
        tall = re.fullmatch(r"(\S+) mm tall", value)
        if tall is None:
            return t("a part whose height is not known")
        return t("{mm} mm tall").format(mm=tall.group(1))
    if field == "wirekind":
        kind = _WIRE_KINDS[value.lower()]
        return conductor_word(kind, guide_language(language()))  # type: ignore[arg-type]
    if field == "why":
        amps = re.search(r"for (.+) A\)", value)
        if amps is None:
            return value
        return " " + t("(the gauge the cut list names for {amps} A)").format(amps=amps.group(1))
    if field == "where":
        at = value.removeprefix("the physical connection at ")
        if at == value:
            return t("an unaddressable physical connection")
        return t("the physical connection at {hole}").format(hole=at)
    if field == "netnames":
        # "'DISCH' and 'LED_A' and 'THRESH'": the names stay, the word between them is said.
        return re.sub(r"(?<=') and (?=')", f" {t('and')} ", value)
    if field == "groups":
        # "{C3.1, J1.1} near AY19; {U1.4} near AV6": each group's pins stay, and where it is
        # is said -- the English "near" read in a Turkish sentence otherwise.
        return "; ".join(_open_group(group) for group in value.split("; "))
    if field == "soldered":
        end = re.fullmatch(r"the end of (.+) (\S+–\S+)", value)
        if end is None:
            return value
        kind = end.group(1).replace(" ", "-")
        return t("the end of {kind} {wire}").format(
            kind=conductor_word(kind, guide_language(language())),  # type: ignore[arg-type]
            wire=end.group(2),
        )
    if field == "footprint":
        return footprint_label(value)
    if field == "buildup":
        return {
            "light": t("light buildup"),
            "normal": t("normal buildup"),
            "heavy": t("heavy buildup"),
        }[value]
    if field == "spine":
        spine = re.fullmatch(r" \+ (\S+) mm (\S+) spine", value)
        if spine is None:
            return value
        return t(" + {mm} mm {material} spine").format(mm=spine.group(1), material=spine.group(2))
    if field == "recommendation":
        return (
            t(" Adding a wire spine typically cuts this resistance by roughly an order of magnitude.")
            if value
            else value
        )
    if field == "wirelabel":
        return conductor_word(value.replace(" ", "-"), guide_language(language()))  # type: ignore[arg-type]
    if field == "stated":
        heaviest = re.fullmatch(r"would be cut in AWG (\d+), the heaviest gauge this tool names,", value)
        if heaviest is not None:
            return t("would be cut in AWG {awg}, the heaviest gauge this tool names,").format(
                awg=heaviest.group(1)
            )
        return t("is AWG {awg},").format(awg=value.removeprefix("is AWG ").removesuffix(","))
    if field == "gauge_advice":
        said = _match(value.strip(), _compiled_findings()) if value else None
        return " " + said if said is not None else value
    if field == "older":
        return _one(value) or value
    if field == "advice":
        return _match(value, _compiled_findings()) or value
    if field == "netlist":
        more = re.fullmatch(r"(.+) and (\d+) more", value)
        if more is not None:
            return t("{names} and {count} more").format(names=more.group(1), count=more.group(2))
        return value.replace(" and ", f" {t('and')} ")
    if field == "pinlist":
        return value.replace(" and ", f" {t('and')} ")
    if field == "consequence":
        return {
            "so the chip is not powered": t("so the chip is not powered"),
            "so it has no supply": t("so it has no supply"),
            "so the chip has no ground": t("so the chip has no ground"),
            "so the chip has no supply": t("so the chip has no supply"),
            "so what it drives has no supply": t("so what it drives has no supply"),
            "so its output is not regulated": t("so its output is not regulated"),
            "so the regulator has no input": t("so the regulator has no input"),
        }[value]
    return value


#: ``board.on``'s undo label: "Move R1 to C7 on Remote" -- a board's own command, then the board.
_ON_A_BOARD = re.compile(r"(?P<what>.+) on (?P<board>[^,]+)")


def _one(text: str) -> str | None:
    return _match(text, _compiled())


def _match(text: str, compiled: tuple[tuple[str, re.Pattern[str]], ...]) -> str | None:
    for template, pattern in compiled:
        found = pattern.fullmatch(text)
        if found is None:
            continue
        translated = t(template)
        if translated == template:
            return None
        fields = {name: _word(name, value) for name, value in found.groupdict().items()}
        return translated.format(**fields)
    return None


def _capitalised(sentence: str) -> str:
    """A whole sentence starts with a capital, whatever field the translation starts with:
    "sol kenara ..." is "Sol kenara ...". In Turkish, where i's capital is İ."""
    first = sentence[:1]
    if not first.islower():
        return sentence
    return ("İ" if first == "i" else first.upper()) + sentence[1:]


#: What a checker says about its own method, in brackets at the end of a clause: true, and
#: about the checker rather than the board.
_CHECKER_NOTE = re.compile(r" \[[a-z -]+ check\]")


#: An id as ``CommandContext.next_id`` makes one: a word, a hyphen, a number.
_GENERATED_ID = re.compile(r"[a-z]+-\d+")


def names_in(
    document: PerfDocument, message: str, conductor_ids: Sequence[str] = ()
) -> dict[str, str]:
    """What each document id a finding names is called: a conductor by its two ends, a part
    by its reference -- the ids the finding carries and the ones only its words name (the
    end of another wire, the part a lead bend belongs to)."""
    names: dict[str, str] = {}
    for conductor in document.conductors:
        if conductor.path and (conductor.id in conductor_ids or conductor.id in message):
            names[conductor.id] = (
                f"{format_hole(conductor.path[0], document.board)}\u2013"
                f"{format_hole(conductor.path[-1], document.board)}"
            )
    for component in document.components:
        # The same, and more to the point here: a bare "c1" is what a breadboard hole is
        # called.
        if _GENERATED_ID.fullmatch(component.id) and component.id in message:
            names[component.id] = component.ref
    return names


def finding_text(message: str, names: Mapping[str, str]) -> str:
    """A DRC or LVS finding as the findings panel shows it, in the window's language.

    A finding about a wire names it "cond-14 (d27 to c33)" -- the id is the document's
    handle for it, which DRC and an agent need and nobody at the bench can look up; the
    ends were added beside it for that reason. The panel shows the ends alone ("d27-c33")
    and a part by its reference, from ``names`` (the window's map from an id in the message
    to what it is called), drops what the checker says about its own method
    ("[axis-aligned bounding-box check]"), and says the sentence in the window's language
    (``say_finding``).

    The finding itself is untouched: its message is compared byte for byte by the goldens
    and read in English by an agent, so this is a way of SHOWING it, kept in the window.
    """
    for document_id, name in names.items():
        # The id, and the "(A to B)" that names a conductor beside it -- and nothing else in
        # brackets: "cond-3 (bare-wire)" keeps its kind. An id as the document makes them
        # ("cond-14", "cmp-3") is renamed wherever it stands; any other only with its ends
        # beside it, because a hand-made one may be a word -- a conductor called "bridge"
        # would otherwise be put in place of "bridge" in the sentence as well.
        ends = r"(?: \([^()]* to [^()]*\))" + ("?" if _GENERATED_ID.fullmatch(document_id) else "")
        message = re.sub(
            rf"\b{re.escape(document_id)}\b{ends}",
            # Literal: a backslash in the replacement would read as a group reference.
            name.replace("\\", "\\\\"),
            message,
        )
    return say_finding(_CHECKER_NOTE.sub("", message))


def say_finding(text: str) -> str:
    """A finding, already in the panel's English (``finding_text``), in the window's language.

    WHOLE SENTENCES ONLY, unlike ``say``: a finding that no template recognises -- a rule
    added since, or a message reworded -- is shown as it came rather than broken into
    clauses, half of which might happen to match a command's words.
    """
    if language() == "en" or not text:
        return text
    whole = _match(text, _compiled_findings())
    if whole is None and (on := _ON_A_SYSTEMS_BOARD.fullmatch(text)) is not None:
        # A system's LVS says which board a board's own finding is on, before it
        # (``lvs._system_lvs``): the finding is said, and the board with it.
        finding = _match(on["finding"], _compiled_findings())
        if finding is not None:
            whole = t("On {board}: {finding}").format(
                board=_word("board", on["board"]), finding=_capitalised(finding)
            )
    return _capitalised(whole) if whole is not None else text


def say_traffic(text: str) -> str:
    """What a part was told over I2C, or what became of an address (``simtraffic``), in the window's
    language."""
    if language() == "en" or not text:
        return text
    return _match(text, _compiled_traffic()) or text


def say_source(text: str) -> str:
    """Where a figure of the power budget is from, in the window's language, whole or as it came."""
    if language() == "en" or not text:
        return text
    return _match(text, _compiled_budget()) or text


#: "On Relay driver: Net '+12V' is unrouted: ..." -- a finding on one board of a system.
_ON_A_SYSTEMS_BOARD = re.compile(r"On (?P<board>[^:]+): (?P<finding>.+)", re.DOTALL)


def say(text: str) -> str:
    """``text``, an engine sentence, in the window's language -- or as it came, unrecognised."""
    if language() == "en" or not text:
        return text
    whole = _one(text)
    if whole is not None:
        return _capitalised(whole)
    on_board = _ON_A_BOARD.fullmatch(text)
    if on_board is not None:
        # ``board.on``'s label: a board's own command, with the board it was done on.
        what = _one(on_board["what"])
        if what is not None:
            board = _word("board", on_board["board"])
            return _capitalised(t("{what} on {board}").format(what=what, board=board))
    if ". " in text:
        # Two sentences, each a template of its own: a face note and what it adds about the
        # pins reached beside a body. Said only when every one is recognised.
        parts = text.split(". ")
        sentences = [part + "." for part in parts[:-1]] + [parts[-1]]
        each = [_one(sentence) for sentence in sentences]
        if all(each):
            return sentence_separator(guide_language(language())).join(
                _capitalised(s) for s in each if s is not None
            )
    if ", " not in text:
        return text
    clauses = text.split(", ")
    said = [_one(clause) for clause in clauses]
    if not any(said):
        return text
    return clause_separator(guide_language(language())).join(
        s if s is not None else c for s, c in zip(said, clauses, strict=True)
    )
