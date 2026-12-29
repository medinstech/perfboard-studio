"""Turn the example netlists into ready-to-open boards.

    python tools/build_examples.py            # rebuild every examples/*.perf
    python tools/build_examples.py --check     # verify only, write nothing

Each example ships twice: as the `.net` a schematic tool exports, and as the `.perf` that
importing, placing and routing it produces. The netlist alone would demonstrate the
importer; the board is what somebody wants to look at before installing anything.

The footprints are named here rather than left to ``ui.main.guess_footprint_id``, which
reads a reference designator and a pin count and can do no better than a first guess:
an LM317 is `U1` with three pins and guesses to a DIP-8, and a TO-220 regulator standing
in for an 8-pin DIP would make the heat-proximity rule and the 3D height check both
wrong. An example is the one place the answer should already be right.

Running this is also the closest thing the repository has to an end-to-end test of the
advertised workflow: import, place, route, check, export. It fails loudly if any example
stops routing cleanly, which is the point -- a broken example on the front page is worse
than no example.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, replace
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from perfboard_studio import persist  # noqa: E402
from perfboard_studio.autoroute import AutorouteOptions, plan_autoroute  # noqa: E402
from perfboard_studio.boardbus import BoardBus  # noqa: E402
from perfboard_studio.boardfamily import STANDARD_PRESETS, board_from_preset  # noqa: E402
from perfboard_studio.boardfit import BoardChoice, choose_board  # noqa: E402
from perfboard_studio.command import CommandBus, CommandContext  # noqa: E402
from perfboard_studio.commands import (  # noqa: E402
    AddBoardNotePayload,
    AddBoardPayload,
    AddCablePayload,
    AddPartPayload,
    AddPartsPayload,
    ImportNetlistPayload,
    PartPlacement,
    PlacePartsPayload,
    RenameBoardPayload,
    create_document_id_generator,
    create_empty_document,
    create_standard_registry,
    preset_payload,
)
from perfboard_studio.drc import placed_body_box, placed_entry, run_drc  # noqa: E402
from perfboard_studio.footprints import body_extent, footprint_lookup  # noqa: E402
from perfboard_studio.geometry import (  # noqa: E402
    board_note_anchor,
    hole_to_mm,
    mounting_hole_centre_mm,
    substrate_edges_mm,
    transform_offset,
    unusable_holes,
)
from perfboard_studio.guide import build_guide  # noqa: E402
from perfboard_studio.harness import build_harness  # noqa: E402
from perfboard_studio.lightrow import place_design_in_rows  # noqa: E402
from perfboard_studio.lvs import run_lvs  # noqa: E402
from perfboard_studio.model import (  # noqa: E402
    Board,
    Cable,
    CableEnd,
    DocumentMeta,
    HoleCoord,
    Net,
    PartSymbol,
    PerfDocument,
)
from perfboard_studio.parsers.kicad import KicadNetlistImport, parse_kicad_netlist  # noqa: E402
from perfboard_studio.parsers.kicad_parts import catalog_part_for, plan_import  # noqa: E402
from perfboard_studio.placer import (  # noqa: E402
    DesignPlacement,
    PlacementOptions,
    placement_inputs,
)
from perfboard_studio.router import RouterOptions  # noqa: E402
from perfboard_studio.schematic import build_schematic  # noqa: E402
from perfboard_studio.system import (  # noqa: E402
    FIRST_BOARD,
    board_document,
    board_ids,
    pair_by_net,
    placed_components,
)

EXAMPLES = REPO_ROOT / "examples"

#: A fixed timestamp, because the engine has no clock and this script is a host. A real
#: date here would rewrite every example on every run and put the diff in the way of
#: whatever the commit was actually about.
STAMP = "2026-01-01T00:00:00Z"

#: What Ctrl+R does in the window, which is what an example should show. The engine's
#: default lays each wire as one straight run, because that is what every golden route
#: records; the window lays them along the grid, because that is what somebody building
#: the board wants. The examples were routed with the ENGINE's default, so the first boards
#: a stranger opens were cats' cradles of diagonal wire that the application itself no
#: longer produces -- and one straight bare wire passes a fraction of a millimetre from a
#: foreign pad.
ROUTING = AutorouteOptions(router=RouterOptions(wire_path="grid"))


class Example:
    """One example: its netlist, the board FAMILY it goes on, and what each part is.

    The family and not the size: the size is what the Board step's question answers, and an
    example is built the way somebody would build it in the window -- the design first,
    then ``boardfit.choose_board`` at seed 0 picks the stock board, then the placement that
    board was judged by goes down, then Ctrl+R. So every example ships on the board this
    application recommends for it, placed as it would place it, and the moment either
    changes this script says so rather than the README quietly going stale. The sizes used
    to be written in here by hand; atmega328-relay's said 9 x 15 cm, and the circuit builds
    as cleanly on 7 x 9.

    A product, not a hole count, still: every example used to be on a grid nobody sells, and
    the finger strips and corner holes a real board arrives with are what taught the placer
    and the router about holes nothing can be soldered into (``geometry.unusable_holes``).
    """

    def __init__(
        self,
        stem: str,
        title: str,
        footprints: dict[str, str],
        family: str = "double-sided-fr4",
        pin_names: dict[str, dict[str, str]] | None = None,
        labels: tuple[tuple[str, str], ...] = (),
        values: dict[str, str] | None = None,
        seed: int = 0,
        board_size: str | None = None,
        placements: dict[str, tuple[int, int, int]] | None = None,
        symbols: dict[str, PartSymbol] | None = None,
    ) -> None:
        self.stem = stem
        self.title = title
        #: Empty means the netlist is IMPORTED as a user imports one -- every part read for
        #: what it is by ``parsers.kicad_parts`` -- rather than told what each part is.
        self.footprints = footprints
        self.family = family
        #: Names for pins the schematic leaves unnamed -- a terminal's "Pin_1" -- by ref.
        self.pin_names = pin_names or {}
        #: What a part whose footprint is named here is drawn as, where neither its package nor
        #: the catalog says: two flying leads are a battery's only to the person who knows it.
        self.symbols = symbols or {}
        #: Words written on the board: (text, the ref it goes beside).
        self.labels = labels
        #: What the parts list says where the netlist has a LIBRARY's name for a part --
        #: "Conn_01x02", "SW_Push" -- by ref. A schematic tool exports the symbol's name when
        #: nobody typed a value, and the .net is kept exactly as one exports it; the board
        #: somebody opens says what the part is for.
        self.values = values or {}
        #: The placement's seed. 0 is the arrangement Place on the Board makes, the one the
        #: board was judged by. Any other is written here with the reason, because an
        #: example is what somebody opens first and the arrangement it ships with is the one
        #: they judge the tool by. The board is still chosen at seed 0, as the Board step
        #: chooses it.
        self.seed = seed
        #: Optional stock board size name (e.g. ``"7 x 9 cm"``) and explicit
        #: ``ref -> (col, row, rotation)`` placements for decorative layouts whose geometry
        #: IS the design (such as an LED heart) rather than an auto-placer output, and for a board
        #: people may have built already, which a corrected netlist must not lay out afresh.
        self.board_size = board_size
        self.placements = placements


CATALOGUE: tuple[Example, ...] = (
    Example(
        stem="two-led-flasher",
        title="Two-Transistor Flasher",
        # The first circuit in most books: two transistors that keep switching each other
        # off, and an LED on each. Nothing in it is a chip, so what it does is there to be
        # followed with a finger.
        footprints={
            "BT1": "wire-2",
            "Q1": "to92",
            "Q2": "to92",
            "R1": "r-axial-3",
            "R2": "r-axial-3",
            "R3": "r-axial-3",
            "R4": "r-axial-3",
            "C1": "c-elec-d5-p2",
            "C2": "c-elec-d5-p2",
            "LED1": "led-5mm",
            "LED2": "led-5mm",
        },
        pin_names={"BT1": {"1": "+", "2": "-"}},
        symbols={"BT1": "battery"},
        labels=(("4.5V", "BT1"),),
    ),
    Example(
        stem="night-light",
        title="Night Light",
        # An LED that comes on when the room goes dark: the light sensor holds the
        # transistor off for as long as it is lit, and RV1 sets how dark is dark.
        footprints={
            "BT1": "wire-2",
            "Q1": "to92",
            "R1": "r-axial-3",
            "R2": "box-2x1-p1-r1-5x4.1x4",
            "R3": "r-axial-3",
            "RV1": "pot-3",
            "LED1": "led-5mm",
        },
        pin_names={"BT1": {"1": "+", "2": "-"}},
        symbols={"BT1": "battery"},
        labels=(("9V", "BT1"),),
    ),
    Example(
        stem="ne555-astable",
        title="NE555 Astable",
        footprints={
            "U1": "dip-8",
            "R1": "r-axial-3",
            "R2": "r-axial-3",
            "R3": "r-axial-3",
            "C1": "c-elec-d5-p2",
            "C2": "c-disc-p2",
            "LED1": "led-5mm",
            "J1": "hdr-1x2",
        },
        values={"J1": "DC IN"},
        # With RESET tied to VCC, as a 555 has to be, seed 0 puts the chip where Ctrl+R
        # lays a solder run between two other nets' pads: two solder-trace-proximity
        # warnings on the first board most people open. Seeds 5 to 7 are one arrangement
        # that wires with none, in fewer steps (24, not 25).
        seed=5,
    ),
    Example(
        stem="lm317-supply",
        title="LM317 Adjustable Supply",
        footprints={
            # A TO-220 on its own, which is the whole reason this file names footprints:
            # the regulator is the hot part, and heat-proximity measures from its body
            # box. Guessed as a DIP-8 it would be neither the right shape nor the right
            # archetype, and the rule that matters most on this board would go quiet.
            "U1": "to220",
            "C1": "c-disc-p2",
            "C2": "c-elec-d5-p2",
            "C3": "c-elec-d6.3-p2",
            "R1": "r-axial-3",
            "R2": "r-axial-3",
            "RV1": "pot-3",
            "D1": "d-do41",
            "LED1": "led-5mm",
            "J1": "hdr-1x2",
            "J2": "hdr-1x2",
        },
        values={"J1": "DC IN", "J2": "DC OUT"},
        # Where the placer had put it all while the netlist had D1 the wrong way round, with D1
        # turned end for end in its own two holes: whoever has built this board has one part to
        # turn, and not another board.
        board_size="3 x 7 cm",
        placements={
            "C1": (14, 7, 90),
            "C2": (4, 7, 90),
            "C3": (17, 7, 90),
            "D1": (11, 7, 180),
            "J1": (12, 8, 90),
            "J2": (7, 0, 0),
            "LED1": (4, 1, 270),
            "R1": (10, 0, 0),
            "R2": (1, 4, 0),
            "RV1": (17, 3, 270),
            "U1": (11, 4, 180),
        },
    ),
    Example(
        stem="lpb1-booster",
        title="One-Transistor Guitar Booster",
        # FR-2 phenolic, deliberately: this is the board a pedal actually gets built on,
        # and it is the material whose pads lift. Choosing it here is what makes the
        # guide drop the iron temperature and DRC's pad-lifting rule speak up at all.
        family="single-sided-phenolic",
        footprints={
            "Q1": "to92",
            "R1": "r-axial-3",
            "R2": "r-axial-3",
            "R3": "r-axial-3",
            "R4": "r-axial-3",
            "C1": "c-film-p3",
            "C2": "c-elec-d5-p2",
            "C3": "c-elec-d6.3-p2",
            "RV1": "pot-3",
            "J1": "hdr-1x2",
            "J2": "hdr-1x2",
            "J3": "hdr-1x2",
        },
    ),
    Example(
        stem="arduino-io-shield",
        title="Arduino I/O Shield",
        footprints={
            "J1": "hdr-1x8",
            "J2": "hdr-1x6",
            "LED1": "led-5mm",
            "LED2": "led-5mm",
            "LED3": "led-5mm",
            "R1": "r-axial-3",
            "R2": "r-axial-3",
            "R3": "r-axial-3",
            "R4": "r-axial-3",
            "SW1": "sw-tactile-6x6",
            "C1": "c-disc-p2",
        },
        values={"J1": "D0-D7", "J2": "POWER", "SW1": "BUTTON"},
    ),
    Example(
        stem="atmega328-relay",
        title="ATmega328 Relay Board",
        footprints={
            "U1": "dip-28",
            "U2": "to220",
            "K1": "relay-spdt",
            "Y1": "xtal-hc49",
            "Q1": "to92",
            "D1": "d-do41",
            "D2": "d-do35",
            "LED1": "led-5mm",
            "C1": "c-disc-p2",
            "C2": "c-disc-p2",
            "C3": "c-disc-p2",
            "C4": "c-disc-p2",
            "C5": "c-elec-d10-p3",
            "C6": "c-elec-d8-p3",
            "C7": "c-disc-p2",
            "R1": "r-axial-3",
            "R2": "r-axial-3",
            "R3": "r-axial-3",
            "RV1": "pot-3",
            "SW1": "sw-tactile-6x6",
            "J1": "screw-terminal-2",
            "J2": "screw-terminal-3",
            "J3": "hdr-1x6",
            "J4": "hdr-1x8",
        },
    ),
    Example(
        stem="nano-relay",
        title="Arduino Nano Relay Driver",
        # No footprints: this one is imported the way a user imports a netlist, and it is
        # the example that shows what that reads -- the Nano, the BC547, the 1N4007 and the
        # 7805 come out of the catalog by their values, with their pin names; the rest by
        # their KiCad footprints; the Nano's pins, which KiCad numbers down one side and up
        # the other, renumbered by name; and the LED turned anode-first.
        footprints={},
        pin_names={
            "J1": {"1": "+12V", "2": "GND"},
            "J2": {"1": "COM", "2": "NO", "3": "NC"},
        },
        labels=(("12V IN", "J1"), ("LOAD", "J2")),
        values={"A1": "Arduino Nano", "SW1": "BUTTON"},
    ),
    Example(
        stem="parking-sensor",
        title="Parking Sensor",
        # The one that is worth running before it is built: it has a program beside it, and
        # the distance its sensor sees is a slider. Imported as it stands, like nano-relay.
        footprints={},
        labels=(("9V", "BT1"),),
        values={"A1": "Arduino Nano"},
    ),
    Example(
        stem="room-thermometer",
        title="Room Thermometer",
        # What a display on a cable looks like: the board holds its four pins, and the display
        # stands beside it, on the screen as on the bench. It has a program too.
        footprints={},
        labels=(("9V", "BT1"), ("LCD", "J1")),
        values={"A1": "Arduino Nano"},
    ),
    Example(
        stem="led-heart",
        title="Arduino Nano LED Heart",
        # Twelve 5 mm blue LEDs shaped into a symmetric heart above a horizontal Arduino Nano,
        # with twelve upright 330 ohm resistors flanking the heart, a MODE push button and a
        # 5 V power header. Imported from the KiCad netlist without naming footprints, and
        # placed explicitly because the heart silhouette is the point of the board.
        footprints={},
        pin_names={"J1": {"1": "+5V", "2": "GND"}},
        labels=(("5V IN", "J1"), ("MODE", "SW1")),
        values={"A1": "Arduino Nano", "SW1": "MODE"},
        board_size="7 x 9 cm",
        placements={
            "A1": (22, 19, 90),
            "SW1": (25, 20, 0),
            "J1": (3, 18, 90),
            # Beside the header, not below it: there it stood in front of the Nano's USB socket.
            "C1": (2, 15, 0),
            # 12 blue LEDs clockwise from the top centre V-dip (rows 1..15, centred on col 15).
            "LED1": (15, 4, 90),
            "LED2": (19, 1, 90),
            "LED3": (23, 2, 90),
            "LED4": (24, 6, 90),
            "LED5": (22, 10, 90),
            "LED6": (19, 14, 90),
            "LED7": (15, 15, 90),
            "LED8": (11, 14, 90),
            "LED9": (8, 10, 90),
            "LED10": (6, 6, 90),
            "LED11": (7, 2, 90),
            "LED12": (11, 1, 90),
            # 12 upright 330 ohm current-limiting resistors in two mirror-symmetric banks.
            "R1": (27, 2, 0),
            "R2": (27, 4, 0),
            "R3": (27, 6, 0),
            "R4": (27, 8, 0),
            "R5": (27, 10, 0),
            "R6": (27, 12, 0),
            "R7": (3, 12, 180),
            "R8": (3, 10, 180),
            "R9": (3, 8, 180),
            "R10": (3, 6, 180),
            "R11": (3, 4, 180),
            "R12": (3, 2, 180),
        },
    ),
    Example(
        stem="led-heart-555",
        title="Battery LED Heart (555 + 4017)",
        # Microcontroller-free, 9 V battery-powered LED heart chaser: an NE555 astable clock
        # with a 100k speed pot drives a CD4017 decade counter whose ten outputs chase round
        # ten 5 mm red LEDs shaped into a heart, sharing one 470 ohm cathode resistor because
        # only one CD4017 output is high at a time, behind an SS-12D00 slide power switch.
        footprints={
            "U1": "dip-8",
            "U2": "dip-16",
            "BT1": "wire-2",
            "SW1": "box-3x1-p1-r1-8.5x3.5x3.5",
            "RV1": "pot-3",
            "R1": "r-axial-3",
            "R2": "r-axial-3",
            "R3": "r-axial-3",
            "C1": "c-elec-d5-p2",
            "C2": "c-disc-p2",
            "C3": "c-disc-p2",
            "C4": "c-elec-d6.3-p2",
            "LED1": "led-5mm",
            "LED2": "led-5mm",
            "LED3": "led-5mm",
            "LED4": "led-5mm",
            "LED5": "led-5mm",
            "LED6": "led-5mm",
            "LED7": "led-5mm",
            "LED8": "led-5mm",
            "LED9": "led-5mm",
            "LED10": "led-5mm",
        },
        pin_names={"BT1": {"1": "+", "2": "-"}},
        symbols={"BT1": "battery"},
        labels=(("9V", "BT1"), ("SPEED", "RV1")),
        values={"SW1": "POWER"},
        board_size="6 x 8 cm",
        placements={
            # 10 red 5 mm LEDs clockwise from the top centre V-dip (rows 1..13, centred on col 13).
            "LED1": (13, 3, 90),
            "LED2": (17, 1, 90),
            "LED3": (21, 3, 90),
            "LED4": (20, 7, 90),
            "LED5": (17, 11, 90),
            "LED6": (13, 13, 90),
            "LED7": (9, 11, 90),
            "LED8": (6, 7, 90),
            "LED9": (5, 3, 90),
            "LED10": (9, 1, 90),
            # 9 V battery clip, slide power switch, and bulk decoupling along the left edge.
            "BT1": (1, 13, 90),
            "SW1": (1, 17, 90),
            "C4": (2, 6, 90),
            # NE555 clock + RC timing components.
            "U1": (9, 17, 90),
            "R1": (1, 1, 90),
            "R2": (6, 15, 0),
            "C1": (3, 11, 90),
            "C2": (4, 18, 90),
            # CD4017 decade counter + decoupling + shared 470 ohm LED resistor.
            "U2": (18, 17, 90),
            "C3": (16, 15, 0),
            "R3": (24, 5, 90),
            # 100k speed trimmer in the bottom-right corner.
            "RV1": (22, 16, 0),
        },
    ),
)


#: The parts of a board a preset does not decide: the pitch every one of these products
#: is drilled on, the substrate thickness, and the pad and drill diameters. Everything else
#: -- the grid, the material, whether it is single-sided, the border and the printed legend
#: -- comes from the product the board question picks. It is also the blank the design sits
#: on until then, which is what the window opens a new circuit on.
BASE_BOARD = Board(
    type="pad-per-hole",
    cols=60,
    rows=40,
    pitch=2.54,
    thickness=1.6,
    material="FR4",
    pad_diameter=1.9,
    drill_diameter=0.8,
)


def build(example: Example, lookup, *, write: bool) -> bool:
    net_path = EXAMPLES / f"{example.stem}.net"
    parsed = parse_kicad_netlist(net_path.read_text(encoding="utf-8"))
    placed = _placed(example, parsed, lookup)
    if placed is None:
        return False
    return _finish(example, placed.bus, lookup, placed.board_name, write=write)


@dataclass(frozen=True)
class _FixedBoard:
    """A chosen stock preset for an example whose given layout sets the board size."""

    preset: object
    board: Board


@dataclass(frozen=True)
class _Placed:
    """An example's circuit placed on the board the board question chose, not yet routed --
    and what went into it, so a system can put the same design on one of its boards."""

    bus: CommandBus
    chosen: object  # boardfit's recommended board: ``.preset`` and ``.board``
    placement: PlacePartsPayload
    parts: tuple[AddPartPayload, ...]
    nets: tuple[Net, ...]

    @property
    def board_name(self) -> str:
        return self.chosen.preset.name  # type: ignore[attr-defined]


def _placed(example: Example, parsed, lookup) -> _Placed | None:
    """The design, the board the board question chooses for it, and the placement that
    board was judged by -- everything the window does before Ctrl+R."""
    phenolic = example.family == "single-sided-phenolic"
    blank = replace(BASE_BOARD, single_sided=phenolic, material="FR2" if phenolic else "FR4")
    document = create_empty_document(
        DocumentMeta(name=example.title, created=STAMP, modified=STAMP), blank
    )
    bus = CommandBus(
        document,
        create_standard_registry(),
        CommandContext(next_id=create_document_id_generator(document)),
    )

    # The design first, as in the window: the parts into the design with no holes, the
    # netlist joining them. Nothing is on a board until a board has been chosen.
    design = _the_design(example, parsed, bus, lookup)
    if design is None:
        return None
    parts, nets = design

    choice: BoardChoice | None = None
    if example.board_size is not None:
        preset = next(
            (
                p
                for p in STANDARD_PRESETS
                if p.name == example.board_size and p.single_sided == phenolic
            ),
            None,
        )
        if preset is None:
            print(f"  {example.stem}: no stock preset named {example.board_size!r}")
            return None
        chosen: object = _FixedBoard(preset=preset, board=board_from_preset(preset, blank))
        print(f"  {example.stem}: fixed stock board {preset.name} ({preset.cols}x{preset.rows})")
    else:
        choice = choose_board(bus.document, lookup)
        _print_choice(example, choice)
        chosen = choice.recommended
        if chosen is None:
            print(f"  {example.stem}: no stock board takes this circuit")
            return None
    result = bus.dispatch("board.applyPreset", preset_payload(chosen.preset, chosen.board))  # type: ignore[attr-defined]
    if not result.ok:
        print(f"  {example.stem}: board refused [{result.code}] {result.message}")
        return None

    if example.placements is not None:
        by_ref = {p.ref: p.id for p in bus.document.parts}
        missing = [ref for ref in by_ref if ref not in example.placements]
        if missing:
            print(f"  {example.stem}: explicit placements missing {sorted(missing)}")
            return None
        explicit = tuple(
            PartPlacement(
                id=by_ref[ref],
                anchor=HoleCoord(col, row),
                rotation=rot,  # type: ignore[arg-type]
            )
            for ref, (col, row, rot) in example.placements.items()
            if ref in by_ref
        )
        result = bus.dispatch("part.place", PlacePartsPayload(placements=explicit))
        if not result.ok:
            print(f"  {example.stem}: placing refused [{result.code}] {result.message}")
            return None
        return _Placed(bus, chosen, PlacePartsPayload(placements=explicit), parts, nets)

    # What was judged is what lands, exactly as Place on the Board does after the Board
    # step -- and when the reference was already the smallest board, nothing was tried,
    # and the design is placed the way the window places it then.
    verdict = choice.verdict_for(chosen.preset) if choice is not None else None  # type: ignore[attr-defined]
    placed: DesignPlacement | None = None
    if (
        example.seed == 0
        and verdict is not None
        and verdict.trial.document is not None
        and placement_inputs(verdict.trial.document) == placement_inputs(bus.document)
    ):
        placed = verdict.trial.placed
    if placed is None:
        placed = place_design_in_rows(bus.document, lookup, PlacementOptions(seed=example.seed))
    if placed.unplaced:
        print(f"  {example.stem}: no room on {chosen.preset.name} for {list(placed.unplaced)}")  # type: ignore[attr-defined]
        return None
    result = bus.dispatch("part.place", placed.payload())
    if not result.ok:
        print(f"  {example.stem}: placing refused [{result.code}] {result.message}")
        return None
    return _Placed(bus, chosen, placed.payload(), parts, nets)


def _the_design(
    example: Example, parsed, bus: CommandBus, lookup
) -> tuple[tuple[AddPartPayload, ...], tuple[Net, ...]] | None:
    """Every part into the design and the netlist over them, in one ``part.addMany`` each
    way round -- told what each part is, or reading it as File > Import KiCad Netlist does.
    The parts and nets that went in, or None if either was refused."""
    if example.footprints:
        refs = sorted({node.component_ref for net in parsed.nets for node in net.nodes})
        missing = [ref for ref in refs if ref not in example.footprints]
        if missing:
            print(f"  {example.stem}: netlist names {missing} with no footprint in CATALOGUE")
            return None
        unknown = [ref for ref in refs if lookup(example.footprints[ref]) is None]
        if unknown:
            print(f"  {example.stem}: no such footprint for {unknown}")
            return None
        parts = tuple(
            _told(
                example.footprints, example.pin_names, parsed, ref, f"c-{ref.lower()}",
                example.values, example.symbols.get(ref),
            )
            for ref in refs
        )
        nets = parsed.nets
    else:
        plan = plan_import(parsed, bus.document, lookup)
        for ref, lines in sorted(plan.notes.items()):
            for line in lines:
                print(f"      {ref}: {line}")
        parts = tuple(
            AddPartPayload(
                ref=suggestion.ref,
                footprint_id=suggestion.footprint_id,
                value=example.values.get(suggestion.ref, suggestion.value),
                pin_names=(
                    tuple(example.pin_names[suggestion.ref].items())
                    if suggestion.ref in example.pin_names
                    else suggestion.pin_names
                ),
                symbol=suggestion.symbol,
                pin_roles=suggestion.pin_roles,
                id=f"c-{suggestion.ref.lower()}",
            )
            for suggestion in sorted(plan.suggestions.values(), key=lambda s: s.ref)
        )
        nets = plan.nets

    result = bus.dispatch("part.addMany", AddPartsPayload(parts=parts))
    if not result.ok:
        print(f"  {example.stem}: adding the parts refused [{result.code}] {result.message}")
        return None
    result = bus.dispatch("netlist.import", ImportNetlistPayload(nets=nets))
    if not result.ok:
        print(f"  {example.stem}: netlist import refused [{result.code}] {result.message}")
        return None
    return parts, tuple(nets)


def _told(
    footprints: dict[str, str],
    pin_names: dict[str, dict[str, str]],
    parsed,
    ref: str,
    id: str,
    values: dict[str, str] | None = None,
    symbol: PartSymbol | None = None,
) -> AddPartPayload:
    """A part an example names the footprint of -- and, where its value or its symbol's
    name is a part the catalog knows IN THAT PACKAGE, the pin names, symbol and pin roles
    an import would have given it. Without them the NE555 on the front page was a numbered box on the
    sheet, and ERC had nothing to check it by."""
    component = next((c for c in parsed.components if c.ref == ref), None)
    value = (component.value or "") if component is not None else ""
    footprint_id = footprints[ref]
    part = catalog_part_for(value, component.lib_part) if component is not None else None
    if part is not None and part.footprint_id != footprint_id:
        part = None
    if ref in pin_names:
        names = tuple(pin_names[ref].items())
    else:
        names = part.pin_names if part is not None else ()
    return AddPartPayload(
        ref=ref,
        footprint_id=footprint_id,
        # The catalog was asked about the value the netlist has, and the board shows this.
        value=(values or {}).get(ref, value),
        pin_names=names,
        symbol=part.symbol if part is not None else symbol,
        pin_roles=part.pin_roles if part is not None else (),
        id=id,
    )


def _print_choice(example: Example, choice: BoardChoice) -> None:
    """The board question's working, one board to a line."""
    for verdict in choice.verdicts:
        ratio = "" if verdict.cost_ratio is None else f"x{verdict.cost_ratio:.2f}"
        extra = " ".join(verdict.new_warnings)
        print(f"      {verdict.preset.name:>10}  {verdict.kind:13} {ratio:6} {extra}")


def _finish(example: Example, bus: CommandBus, lookup, board_name: str, *, write: bool) -> bool:
    """Route, write on the board, check -- the same for every example."""
    plan = _route_and_label(example, bus, lookup)
    if plan is None:
        return False

    document = bus.document
    violations = run_drc(document, lookup)
    errors = [v for v in violations if v.severity == "error"]
    lvs = run_lvs(document, lookup)
    guide = build_guide(document, lookup)

    routing = plan.summary
    status = (
        f"  {example.stem:20} {board_name:>10}  {len(document.components):2} parts  "
        f"{len(document.conductors):2} conductors  "
        f"{routing.nets_closed}/{routing.nets_considered} nets closed  "
        f"DRC {len(errors)} err / {len(violations) - len(errors)} warn  "
        f"LVS {'ok' if lvs.ok else 'MISMATCH'}  "
        f"{guide.total_steps} steps / {guide.checkpoint_count} checks"
    )
    print(status)

    ok = not errors and lvs.ok and routing.links_unrouted == 0
    if not ok:
        for v in errors[:5]:
            print(f"      DRC error {v.rule}: {v.message}")
        for issue in list(lvs.issues)[:5]:
            print(f"      LVS {issue.kind}: {issue.message}")
        if routing.links_unrouted:
            print(f"      {routing.links_unrouted} connection(s) not routed")

    if ok:
        ok = _emit(EXAMPLES / f"{example.stem}.perf", document, write=write)

    return ok


def _route_and_label(example: Example, bus: CommandBus, lookup):  # type: ignore[no-untyped-def]
    """Ctrl+R on the board in front, then the example's words written beside their parts.
    The routing plan, or None if anything was refused."""
    plan = plan_autoroute(bus.document, lookup, ROUTING)
    if not plan.is_empty:
        result = bus.dispatch("conductor.addMany", plan.payload())
        if not result.ok:
            print(f"  {example.stem}: routing refused [{result.code}] {result.message}")
            return None

    for text, ref in example.labels:
        spot = _free_spot_beside(bus.document, lookup, ref, text)
        if spot is None:
            print(f"  {example.stem}: no room to write {text!r} beside {ref}")
            return None
        at, dx, dy = spot
        result = bus.dispatch(
            "board.note.add",
            AddBoardNotePayload(text=text, at=at, offset_x_mm=dx, offset_y_mm=dy, size_mm=2.0),
        )
        if not result.ok:
            print(f"  {example.stem}: label refused [{result.code}] {result.message}")
            return None
    return plan


def _emit(path: Path, document: PerfDocument, *, write: bool) -> bool:
    """Write ``document`` to ``path`` -- or, with ``--check``, say whether the file there
    already is exactly it. False when it is not.

    The comparison is the point of ``--check``. It used to ask only whether every example
    still routed cleanly, so a file stayed whatever the router of its last build had laid:
    on 2026-11-19 five of the eight were what an engine two router changes old had built,
    and nothing noticed, because every test reads the files and none asks how they were
    made. Compared byte for byte, a change to the placer or the router says so the day it
    moves an example, the way the goldens do for the engine's own output. CI runs it."""
    # The modified stamp is the host's job, and this host is deterministic on
    # purpose -- see STAMP.
    document = replace(document, meta=replace(document.meta, modified=STAMP))
    text = persist.serialize_document(document)
    if write:
        # newline="\n" explicitly: .gitattributes stores every text file as LF, and the
        # default on Windows would write CRLF, so the file on disk would differ from the
        # file in the repository the moment it was committed.
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        return True
    # The bytes as they are, so a CRLF checkout is a stale file too. (Not read_text with
    # newline="": that keyword is Python 3.13's, and CI runs this on 3.12.)
    on_disk = path.read_bytes() if path.exists() else None
    if on_disk == text.encode("utf-8"):
        return True
    shown = path.relative_to(REPO_ROOT).as_posix()
    print(f"      {shown} is not what this script builds: run python tools/build_examples.py")
    return False


def _free_spot_beside(
    document: PerfDocument, lookup, ref: str, text: str, size_mm: float = 2.0
) -> tuple[HoleCoord, float, float] | None:
    """Where to write ``text`` beside part ``ref``: the nearest place to its body where the
    label clears every body, every part's printed reference, every terminal's mouth, the
    screw heads and the finger strips. Searched rather than placed by hand, because the
    placer decides where ``ref`` ends up."""
    board = document.board
    width = len(text) * size_mm * 0.8 + 1.0
    height = size_mm * 1.8
    boxes = []
    target = None
    for comp in document.components:
        footprint = lookup(comp.footprint_id)
        if footprint is None:
            continue
        box = placed_body_box(comp, footprint, board)
        boxes.append(box)
        boxes.append(_reference_zone(comp, footprint, board))
        entry = placed_entry(comp, footprint, board)
        if entry is not None:
            boxes.append(entry[0])
        if comp.ref == ref:
            target = ((box[0] + box[1]) / 2, (box[2] + box[3]) / 2)
    if target is None:
        return None
    for mount in document.mounting_holes:
        centre = mounting_hole_centre_mm(mount, board)
        r = mount.head_diameter / 2
        boxes.append((centre.x - r, centre.x + r, centre.y - r, centre.y + r))
    half = board.pitch / 2
    for key in unusable_holes(document):
        col, row = (int(part) for part in key.split(","))
        centre = hole_to_mm(HoleCoord(col, row), board)
        boxes.append((centre.x - half, centre.x + half, centre.y - half, centre.y + half))
    edges = substrate_edges_mm(board)
    step = board.pitch / 2
    candidates = []
    y = edges.min_y + height / 2
    while y <= edges.max_y - height / 2:
        x = edges.min_x + width / 2
        while x <= edges.max_x - width / 2:
            candidates.append(((x - target[0]) ** 2 + (y - target[1]) ** 2, x, y))
            x += step
        y += step
    for _distance, x, y in sorted(candidates):
        mine = (x - width / 2 - 0.5, x + width / 2 + 0.5, y - height / 2 - 0.5, y + height / 2 + 0.5)
        if any(
            mine[0] < box[1] and box[0] < mine[1] and mine[2] < box[3] and box[2] < mine[3]
            for box in boxes
        ):
            continue
        return board_note_anchor(x, y, board)
    return None


def _reference_zone(component, footprint, board) -> tuple[float, float, float, float]:
    """Where the window prints ``component``'s reference, as a box a label stays out of.

    At the middle of the top of its body in the part's own frame, turned with the part
    (``view2d.reference_anchor``), and at a fixed 12 px -- far more than its millimetres at
    the zoom a README picture is taken at. Keeping clear of the body alone put nano-relay's
    "12V IN" 0.07 mm off J1, over its "J1" and under the terminal's 3D model, which stands
    a little past ``body_extent``; a few letters' room each way clears both.
    """
    min_x, max_x, min_y, _max_y = body_extent(footprint, board.pitch).box
    dx, dy = transform_offset((min_x + max_x) / 2, min_y, component.rotation, component.mirrored)
    anchor = hole_to_mm(component.anchor, board)
    x, y = anchor.x + dx, anchor.y + dy
    half_width = len(component.ref) + 1.5
    return (x - half_width, x + half_width, y - 3.0, y + 3.0)


# ---------------------------------------------------------------------------
# The project example: a design with nothing on the board yet
# ---------------------------------------------------------------------------
#
# The four examples above are FINISHED boards -- placed, routed, checked -- which is what
# somebody wants to look at before installing anything. This one is the opposite end of
# the same workflow and there was no example of it: a circuit that has been drawn and not
# yet built, which is the state a project is actually in when the schematic panel is what
# you are looking at.
#
# It is a PROJECT (a folder) rather than a loose .perf, because that is what it is there to
# demonstrate: the board, the netlist it came from, and the outputs/ the tool writes, in
# one place. See project.py for why a project is a directory and the document inside it is
# still an ordinary .perf.

#: The project example's own folder, its document, and the netlist it is built from.
PROJECT_STEM = "ne555-blinker"
PROJECT_TITLE = "NE555 Blinker"

#: Deliberately a board nobody sells: 60 x 40 holes is the blank the application opens on,
#: and leaving the design on it is what gives the Board step a real question to ask. The
#: answer -- the smallest stock board the circuit builds on as well as on a roomy one -- is
#: the whole point of that step, and it cannot demonstrate itself on a board that is
#: already right.
PROJECT_BOARD = Board(
    type="pad-per-hole",
    cols=60,
    rows=40,
    pitch=2.54,
    thickness=1.6,
    material="FR4",
    pad_diameter=1.9,
    drill_diameter=1.0,
)

#: What each part in the netlist really is. Same argument as ``Example.footprints``: a
#: reference and a pin count is not enough to tell a potentiometer from a TO-92.
PROJECT_FOOTPRINTS = {
    "U1": "dip-8",
    "R1": "r-axial-3",
    "R2": "r-axial-3",
    "RV1": "pot-3",
    "C1": "c-elec-d5-p2",
    "C2": "c-disc-p2",
    "C3": "c-disc-p2",
    "LED1": "led-5mm",
    "J1": "screw-terminal-2",
    "J2": "hdr-1x3",
}


def build_project(lookup, *, write: bool) -> bool:
    """The design, in a project folder, with nothing placed.

    Stops where the other examples begin. Every part goes in through ``part.add`` -- which
    takes no anchor, because "where does this go" is the question placement answers -- and
    the netlist through ``netlist.import``, so the document that comes out is a circuit
    with no board yet. Opening it and pressing Place on the Board is the workflow this
    example exists to be the start of.
    """
    folder = EXAMPLES / PROJECT_STEM
    parsed = parse_kicad_netlist((folder / "netlist.net").read_text(encoding="utf-8"))

    document = create_empty_document(
        DocumentMeta(name=PROJECT_TITLE, created=STAMP, modified=STAMP), PROJECT_BOARD
    )
    bus = CommandBus(
        document,
        create_standard_registry(),
        CommandContext(next_id=create_document_id_generator(document)),
    )

    refs = sorted({node.component_ref for net in parsed.nets for node in net.nodes})
    missing = [ref for ref in refs if ref not in PROJECT_FOOTPRINTS]
    if missing:
        print(f"  {PROJECT_STEM}: netlist names {missing} with no footprint")
        return False

    for ref in refs:
        footprint_id = PROJECT_FOOTPRINTS[ref]
        if lookup(footprint_id) is None:
            print(f"  {PROJECT_STEM}: no such footprint {footprint_id!r} for {ref}")
            return False
        result = bus.dispatch(
            "part.add", _told(PROJECT_FOOTPRINTS, {}, parsed, ref, f"p-{ref.lower()}")
        )
        if not result.ok:
            print(f"  {PROJECT_STEM}: adding {ref} refused [{result.code}] {result.message}")
            return False

    result = bus.dispatch("netlist.import", ImportNetlistPayload(nets=parsed.nets))
    if not result.ok:
        print(f"  {PROJECT_STEM}: netlist import refused [{result.code}] {result.message}")
        return False

    document = bus.document
    drawing = build_schematic(document, lookup)
    choice = choose_board(document, lookup)
    _print_choice(Example(PROJECT_STEM, PROJECT_TITLE, {}), choice)
    best = choice.recommended

    print(
        f"  {PROJECT_STEM:20} {len(document.parts):2} parts  "
        f"{len(document.nets)} nets  "
        f"{len(drawing.symbols)} symbol(s) / {len(drawing.rails)} rail(s)  "
        f"suggests {best.preset.name if best else 'nothing'}"
    )

    # An undefined symbol means a net names a part nothing defines, which on a design
    # example is the whole circuit being wrong rather than a note in a panel.
    undefined = [symbol.ref for symbol in drawing.symbols if symbol.undefined]
    if undefined:
        print(f"      the sheet cannot draw {undefined}")
    ok = not undefined and best is not None and not document.components
    if not ok and best is None:
        print("      no stock board suits this circuit")

    if ok:
        ok = _emit(folder / f"{PROJECT_STEM}.perf", document, write=write)

    return ok


class SystemExample:
    """Several boards drawn as one schematic and joined by cables.

    ``boards`` is, for each board in order, its name, the references that go on it, and the
    ``Example`` that says what those parts are -- the board question, Place on the Board and
    Ctrl+R are each that board's own, as they are with it in front in the window, and the
    design and the netlist are the system's. ``cables`` names each cable, the connector
    at either end, and the length it is cut to in millimetres; its wires are paired by net, as
    Add Cable pairs them.
    """

    def __init__(
        self,
        stem: str,
        title: str,
        boards: tuple[tuple[str, tuple[str, ...], Example], ...],
        cables: tuple[tuple[str, str, str, float], ...],
    ) -> None:
        self.stem = stem
        self.title = title
        self.boards = boards
        self.cables = cables


def _example(stem: str) -> Example:
    return next(example for example in CATALOGUE if example.stem == stem)


#: The supply's parts, numbered in the hundreds as a KiCad schematic of two boards numbers a
#: second one, and what each is -- lm317-supply's own choices, under these references.
_SUPPLY_PARTS = {
    "U101": "to220",
    "C101": "c-disc-p2",
    "C102": "c-elec-d5-p2",
    "C103": "c-elec-d6.3-p2",
    "R101": "r-axial-3",
    "R102": "r-axial-3",
    "RV101": "pot-3",
    "D101": "d-do41",
    "LED101": "led-5mm",
    "J101": "hdr-1x2",
    "J102": "hdr-1x2",
}

SYSTEMS: tuple[SystemExample, ...] = (
    SystemExample(
        stem="relay-and-supply",
        title="Relay Driver and Its Supply",
        boards=(
            (
                "Relay driver",
                ("A1", "U1", "Q1", "D1", "K1", "C1", "C2", "C3", "R1", "R2", "D2", "SW1", "J1", "J2"),
                _example("nano-relay"),
            ),
            (
                "Supply",
                tuple(_SUPPLY_PARTS),
                Example(
                    stem="relay-and-supply: Supply",
                    title="Supply",
                    footprints=_SUPPLY_PARTS,
                    values={"J101": "DC IN", "J102": "12V OUT"},
                    # As lm317-supply: the same board, with D101 turned in its own holes.
                    board_size="6 x 8 cm",
                    placements={
                        "C101": (11, 0, 180),
                        "C102": (12, 17, 90),
                        "C103": (9, 11, 90),
                        "D101": (12, 11, 90),
                        "J101": (16, 0, 0),
                        "J102": (6, 21, 0),
                        "LED101": (9, 7, 0),
                        "R101": (16, 19, 270),
                        "R102": (6, 10, 270),
                        "RV101": (25, 13, 90),
                        "U101": (16, 13, 270),
                    },
                ),
            ),
        ),
        # The supply's 12 V out to the relay driver's 12 V in: +12V and GND, two wires, cut to
        # 300 mm -- the boards sit about 10 cm apart on the bench, and a cable has to reach.
        cables=(("W1", "J102", "J1", 300.0),),
    ),
)


def _alone(parsed: KicadNetlistImport, refs: tuple[str, ...]) -> KicadNetlistImport:
    """The part of a netlist one board carries: its parts, and each net's pins among them.
    A net keeps its id, so the system's netlist is the boards' nets joined again by id."""
    on_board = set(refs)
    nets = tuple(
        replace(net, nodes=nodes)
        for net in parsed.nets
        if (nodes := tuple(n for n in net.nodes if n.component_ref in on_board))
    )
    return replace(
        parsed,
        components=tuple(c for c in parsed.components if c.ref in on_board),
        nets=nets,
        warnings=(),
    )


def build_system(system: SystemExample, lookup, *, write: bool) -> bool:
    """Each board's circuit placed on its own board as its own example would be, the design
    and netlist the system's, each board routed in front, and the cables added."""
    parsed = parse_kicad_netlist((EXAMPLES / f"{system.stem}.net").read_text(encoding="utf-8"))
    named = [ref for _name, refs, _example in system.boards for ref in refs]
    every = sorted(c.ref for c in parsed.components)
    if sorted(named) != every:
        print(f"  {system.stem}: the boards name {sorted(named)}, the netlist {every}")
        return False

    # Each board's part of the circuit, judged and placed alone: the board question and Place
    # on the Board see only what goes on that board.
    arranged: list[_Placed] = []
    for _name, refs, example in system.boards:
        placed = _placed(example, _alone(parsed, refs), lookup)
        if placed is None:
            return False
        arranged.append(placed)

    document = create_empty_document(
        DocumentMeta(name=system.title, created=STAMP, modified=STAMP), BASE_BOARD
    )
    bus = BoardBus(
        document,
        create_standard_registry(),
        CommandContext(next_id=create_document_id_generator(document)),
    )

    # The design is the system's: every part, and each net joined again across the boards.
    joined: dict[str, Net] = {}
    for placed in arranged:
        result = bus.dispatch("part.addMany", AddPartsPayload(parts=placed.parts))
        if not result.ok:
            print(f"  {system.stem}: adding the parts refused [{result.code}] {result.message}")
            return False
        for net in placed.nets:
            seen = joined.get(net.id)
            joined[net.id] = net if seen is None else replace(seen, nodes=seen.nodes + net.nodes)
    nets = tuple(joined[net.id] for net in parsed.nets if net.id in joined)
    result = bus.dispatch("netlist.import", ImportNetlistPayload(nets=nets))
    if not result.ok:
        print(f"  {system.stem}: netlist import refused [{result.code}] {result.message}")
        return False

    plans = []
    for index, ((name, _refs, example), placed) in enumerate(zip(system.boards, arranged, strict=True)):
        if index == 0:
            board_id = FIRST_BOARD
            result = bus.dispatch("board.rename", RenameBoardPayload(board=board_id, name=name))
        else:
            board_id = name.lower().replace(" ", "-")
            result = bus.dispatch(
                "board.add", AddBoardPayload(board=BASE_BOARD, name=name, id=board_id)
            )
        if not result.ok:
            print(f"  {system.stem}: board {name!r} refused [{result.code}] {result.message}")
            return False
        bus.show(board_id)
        chosen = placed.chosen
        for type_, payload in (
            ("board.applyPreset", preset_payload(chosen.preset, chosen.board)),  # type: ignore[attr-defined]
            ("part.place", placed.placement),
        ):
            result = bus.dispatch(type_, payload)
            if not result.ok:
                print(f"  {system.stem}: {type_} on {name!r} refused [{result.code}] {result.message}")
                return False
        plan = _route_and_label(example, bus, lookup)
        if plan is None:
            return False
        plans.append(plan)

    for ref, a_ref, b_ref, length_mm in system.cables:
        whole = bus.system_document
        ends = []
        for end_ref in (a_ref, b_ref):
            found = [(board, c) for board, c in placed_components(whole) if c.ref == end_ref]
            if len(found) != 1:
                print(f"  {system.stem}: cable {ref} names {end_ref}, which is not one placed part")
                return False
            ends.append(CableEnd(found[0][0], found[0][1].id))
        pairing = pair_by_net(whole, ends[0], ends[1])
        if pairing.unpaired or not pairing.wires:
            print(f"  {system.stem}: cable {ref} does not pair: {list(pairing.unpaired)}")
            return False
        cable = Cable(
            id="", ref=ref, a=ends[0], b=ends[1], wires=pairing.wires, length_mm=length_mm
        )
        result = bus.dispatch("cable.add", AddCablePayload(cable=cable))
        if not result.ok:
            print(f"  {system.stem}: cable {ref} refused [{result.code}] {result.message}")
            return False

    whole = bus.system_document
    lvs = run_lvs(whole, lookup)
    harness = build_harness(whole).cables
    ok = lvs.ok and len(harness) == len(system.cables)
    print(
        f"  {system.stem:20} {len(board_ids(whole))} boards, {len(whole.cables)} cable(s)  "
        f"LVS {'ok' if lvs.ok else 'MISMATCH'} across them  harness {len(harness)} cable(s)"
    )
    for issue in list(lvs.issues)[:5]:
        print(f"      LVS {issue.kind}: {issue.message}")
    for board_id, (name, _refs, _example), placed, plan in zip(
        board_ids(whole), system.boards, arranged, plans, strict=True
    ):
        view = board_document(whole, board_id)
        violations = run_drc(view, lookup)
        errors = [v for v in violations if v.severity == "error"]
        guide = build_guide(view, lookup)
        routing = plan.summary
        print(
            f"    {name:18} {placed.board_name:>10}  {len(view.components):2} parts  "
            f"{len(view.conductors):2} conductors  "
            f"{routing.nets_closed}/{routing.nets_considered} nets closed  "
            f"DRC {len(errors)} err / {len(violations) - len(errors)} warn  "
            f"{guide.total_steps} steps / {guide.checkpoint_count} checks"
        )
        for v in errors[:5]:
            print(f"      DRC error {v.rule}: {v.message}")
        if routing.links_unrouted:
            print(f"      {routing.links_unrouted} connection(s) not routed")
        ok = ok and not errors and routing.links_unrouted == 0

    if ok:
        ok = _emit(EXAMPLES / f"{system.stem}.perf", whole, write=write)
    return ok


def main(argv: list[str]) -> int:
    if any(word != "--check" for word in argv):
        # Asked for help, it used to write every file over instead.
        print("usage: python tools/build_examples.py [--check]")
        return 2
    write = "--check" not in argv
    lookup = footprint_lookup()
    count = len(CATALOGUE) + len(SYSTEMS) + 1
    print(f"{'building' if write else 'checking'} {count} examples\n")
    results = [build(example, lookup, write=write) for example in CATALOGUE]
    results.extend(build_system(system, lookup, write=write) for system in SYSTEMS)
    results.append(build_project(lookup, write=write))
    failed = results.count(False)
    print()
    if failed:
        print(f"{failed} of {len(results)} examples did NOT come out clean")
        return 1
    print(f"all {len(results)} examples route cleanly")
    if not write:
        print("and every file is what this script builds")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
