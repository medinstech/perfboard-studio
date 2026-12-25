"""Draw the animated banner both READMEs open with.

    python tools/make_banner.py        # -> docs/images/banner.svg and banner.tr.svg

``tools/make_social_preview.py`` draws the card a link to the repository unfurls into from
the same code, as a still (``CARD``), so the two cannot drift apart.

WHAT IT SHOWS. The NE555 astable -- the circuit ``examples/ne555-astable.net`` imports to --
from its schematic to its build guide, in the four chapters the line under the name counts:
the sheet is drawn; the parts are placed and the copper goes on; the board is switched on;
and the guide says what goes where, in the order it is soldered.

NOTHING ON THE BOARD IS DRAWN BY HAND. The sheet is ``schematic.build_schematic``'s, in
``schematic_export``'s own strokes. The circuit is the example's own, on a board shaped
for a banner, placed by ``placer.place_design`` and routed by ``autoroute.plan_autoroute``
-- what Place on the Board and Ctrl+R call -- and the order is ``guide.all_steps``, so the
banner cannot show a build order the guide does not give. ``build_board`` refuses to draw a
board DRC or LVS find fault with. The parts are drawn from
``ui/bodies.py`` (``BODY_STYLES``' colours, ``placement_for``'s real body rectangles,
``resistor_bands``' colour code), the board from ``ui/boardcolors.py`` and the copper from
the 2D view's own conductor table. Any of them changing shows here the next time this runs.

SWITCHED ON, IT IS THE SIMULATOR'S RUN AND NOT A PICTURE OF ONE. ``switch_on`` runs that very
board, and the banner plays it back second for second: the scope draws the output and the
capacitor, the LED is lit while the output is high, each net's copper has the colour
``ui/simlive.py`` gives its voltage, and the dots go the way and at the speed the window has
them go.

WHY CSS IN AN SVG. GitHub shows a README's images through ``<img>``, where an SVG may
animate but may not run a script; a CSS animation runs there in every browser GitHub
supports. Every element runs on ONE clock of ``period`` seconds, with its own timing written
into its own @keyframes as percentages of that clock, so the loop cannot drift out of step
with itself. A reader who has asked for reduced motion gets the finished board, lit.

THE MEDINSTECH WORDMARK IS INSIDE IT, as a PNG in a data URI: an SVG shown through ``<img>``
may not fetch another file, and the wordmark exists only as ``docs/images/wordmark-white.png``.
It is scaled to twice the size it is drawn at, which is sharp on a high-density screen and a
tenth of the bytes of the original.

THE WORDS ARE TEXT, NOT OUTLINES. A font cannot be fetched from inside an ``<img>``, and the
fonts that look right here are not ours to turn into outlines and ship. So the name and the
tagline are set in whatever sans-serif the reader's system has, and ``textLength`` holds each
line to the width it was designed at -- a wider fallback font is spaced tighter rather than
running the tagline into the board.
"""

from __future__ import annotations

import base64
import dataclasses
import io
import math
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from itertools import groupby, pairwise
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from perfboard_studio import persist  # noqa: E402
from perfboard_studio.autoroute import AutorouteOptions, plan_autoroute  # noqa: E402
from perfboard_studio.command import CommandBus, CommandContext  # noqa: E402
from perfboard_studio.commands import (  # noqa: E402
    UnplaceComponentPayload,
    create_document_id_generator,
    create_standard_registry,
)
from perfboard_studio.drc import run_drc  # noqa: E402
from perfboard_studio.footprints import footprint_lookup  # noqa: E402
from perfboard_studio.geometry import transform_offset  # noqa: E402
from perfboard_studio.guide import (  # noqa: E402
    ConductorStep,
    GuideOptions,
    PartStep,
    all_steps,
    build_guide,
)
from perfboard_studio.lvs import run_lvs  # noqa: E402
from perfboard_studio.model import (  # noqa: E402
    ComponentInstance,
    Footprint,
    HoleCoord,
    PerfDocument,
)
from perfboard_studio.placer import PlacementOptions, place_design  # noqa: E402
from perfboard_studio.router import RouterOptions, options_for_style  # noqa: E402
from perfboard_studio.schematic import build_schematic  # noqa: E402
from perfboard_studio.schematic_export import SheetInk, _glyph, _label, _symbol, _wire  # noqa: E402
from perfboard_studio.simflow import CopperFlow, Run  # noqa: E402
from perfboard_studio.simulation import Simulation  # noqa: E402
from perfboard_studio.ui import theme  # noqa: E402
from perfboard_studio.ui.boardcolors import SCHEMES  # noqa: E402
from perfboard_studio.ui.bodies import placement_for, resistor_bands, style_for  # noqa: E402
from perfboard_studio.ui.simlive import SPACING_HOLES, colour_of, speed_of  # noqa: E402
from perfboard_studio.ui.view2d import (  # noqa: E402
    _INSULATION_SCREEN,
    CONDUCTOR_STYLE,
    SPINE_CORE,
)

EXAMPLE = REPO_ROOT / "examples" / "ne555-astable.perf"
OUT_DIR = REPO_ROOT / "docs" / "images"

#: The board the circuit is laid on: wider than it is tall, to sit beside the name. The
#: example's own board is the 2 x 8 cm strip the Board step recommends, which on its side is
#: a ruler with parts on it; and on a board much bigger than this the placer, rightly, leaves
#: half of it bare.
BOARD_COLS, BOARD_ROWS = 14, 7

WORDMARK = REPO_ROOT / "docs" / "images" / "wordmark-white.png"

#: The board's colours, and the sheet's: the schematic view's own weights are for a page, and
#: this one is drawn a third of the size.
GREEN = next(scheme for scheme in SCHEMES if scheme.key == "green")
SHEET_INK = SheetInk(
    background="none",
    ink="#dfe4ee",
    dim="#8b93a5",
    signal="#58b4c8",
    power="#f08a4b",
    ground="#8b93a5",
    wire_mm=0.85,
    body_mm=0.95,
    dot_mm=1.5,
    ref_mm=5.0,
    value_mm=4.2,
)

COPPER = "#c8a06a"  # the social preview's second rule colour: the board's copper.
FONT_STACK = (
    "'Segoe UI Variable Display','Segoe UI',-apple-system,BlinkMacSystemFont,"
    "'Helvetica Neue','Noto Sans','DejaVu Sans',Arial,sans-serif"
)
#: Set as an inline style where it is used: the stylesheet's `text` rule outranks a presentation
#: attribute, and quietly set the IC's marking and the card's last line in the sans-serif.
MONO_STACK = "Consolas,'DejaVu Sans Mono',Menlo,monospace"

# -- the clock ------------------------------------------------------------------------------

#: The sheet, from its first symbol to the board taking its place.
SHEET_S = 2.9
PART_EVERY_S = 0.2
DROP_S = 0.38
#: The copper is laid in this long however many conductors there are, so a board routed
#: differently next time keeps the same rhythm.
COPPER_SPAN_S = 2.2
COPPER_DRAW_S = 0.4
FLIP_S = 0.7
#: How long the board is on, in its own seconds and the reader's: four times the LED lights.
RUN_S = 5.6
SAMPLE_S = 0.02
#: The least current shown moving. The window shows less; at this size a net that carries only
#: the capacitor's trickle is better read by its colour.
DOTS_FROM_AMPS = 1e-4
GUIDE_EVERY_S = 0.5
FADE_S = 0.5


@dataclass(frozen=True)
class Layout:
    """Where everything goes on one picture, in that picture's own pixels."""

    width: int
    height: int
    #: Pixels per hole. Everything on the board is millimetres scaled by this over the pitch,
    #: so a 5 mm LED is as much bigger than a pad as it is in your hand.
    pitch_px: float
    board_x: float
    board_y: float
    text_x: float
    logo_y: float
    logo_h: float
    title_y: float
    title_size: float
    rule_y: float
    tagline_y: float
    tagline_size: float
    tagline_step: float
    #: The chapters' line on the banner, the keywords' on the card.
    last_y: float
    last_size: float
    corner: float
    #: The card's last line, under a rule of its own: where to get it.
    footer: str | None = None
    footer_y: float = 0.0
    footer_size: float = 0.0


#: The README's: the board at the right, its top level with the wordmark's, and under it the
#: strip the scope and the guide take turns in.
BANNER = Layout(
    width=1280,
    height=400,
    pitch_px=36.0,
    board_x=1280 - 72 - BOARD_COLS * 36.0,
    board_y=34.0,
    text_x=72.0,
    logo_y=34.0,
    logo_h=62.0,
    title_y=172.0,
    title_size=58,
    rule_y=188.0,
    tagline_y=234.0,
    tagline_size=26,
    tagline_step=34.0,
    last_y=338.0,
    last_size=16,
    corner=22.0,
)

#: The card GitHub shows where the repository is linked: 1280 x 640, the size it asks for and
#: the 2:1 every unfurl crops towards. Read small, so everything is bigger, and the board
#: sits below the name rather than beside it to be bigger still.
CARD = Layout(
    width=1280,
    height=640,
    pitch_px=40.0,
    board_x=1280 - 72 - BOARD_COLS * 40.0,
    board_y=640 - 76 - BOARD_ROWS * 40.0,
    text_x=72.0,
    logo_y=64.0,
    logo_h=78.0,
    title_y=250.0,
    title_size=86,
    rule_y=274.0,
    tagline_y=340.0,
    tagline_size=34,
    tagline_step=44.0,
    last_y=478.0,
    last_size=22,
    corner=0.0,
    footer="Get it from the releases page",
    footer_y=548.0,
    footer_size=22,
)


@dataclass(frozen=True)
class Words:
    tagline: tuple[str, str]
    #: The four chapters, by the names the line under the tagline gives them.
    chapters: tuple[str, str, str, str]
    #: What the picture is doing: the sheet, the parts, the copper, the run, the guide.
    captions: tuple[str, str, str, str, str]
    title: str


WORDS = {
    "en": Words(
        tagline=("Draw it. Lay it out. Switch it on.", "Then solder it by the guide."),
        chapters=("Circuit", "Board", "Simulate", "Solder"),
        captions=(
            "The circuit, drawn",
            "Placed on the board for you",
            "Wired on the solder side",
            "Switched on: the copper by its voltage, the 555 on the scope",
            "The guide: what goes where, in soldering order",
        ),
        title="Perfboard Studio: a 555 blinker drawn, laid out, switched on and built by its guide",
    ),
    "tr": Words(
        tagline=("Çizin, karta dizin, çalıştırın.", "Sonra rehberle lehimleyin."),
        chapters=("Devre", "Kart", "Simülasyon", "Lehim"),
        captions=(
            "Devre çizildi",
            "Parçalar karta sizin için dizildi",
            "Lehim yüzünde kablolandı",
            "Çalışıyor: bakır gerilimine göre renkli, 555 osiloskopta",
            "Rehber: neyin nereye geleceği, lehimleme sırasıyla",
        ),
        title="Perfboard Studio: bir 555 flaşör çiziliyor, karta diziliyor, çalıştırılıyor ve rehberle kuruluyor",
    ),
}

#: The card's: a still says what the program is, where the banner shows it.
CARD_TAGLINE = ("Perfboard circuit design", "and soldering guides")
CARD_KEYWORDS = "Autorouter · perfboard DRC · LVS · MCP server"
CARD_TITLE = "Perfboard Studio: the NE555 astable, built and lit"


# ---------------------------------------------------------------------------------------
# The board
# ---------------------------------------------------------------------------------------


def _bus(document: PerfDocument) -> CommandBus:
    return CommandBus(
        document,
        create_standard_registry(),
        CommandContext(next_id=create_document_id_generator(document)),
    )


def build_board() -> PerfDocument:
    """The example's circuit placed and routed on the banner's board, by the engine.

    The parts are taken back into the design and put down again by ``place_design``, as
    Place on the Board puts them, and the copper is the solder-first plan with wires on the
    grid -- solder traces are what read as perfboard from across a room. Then DRC and LVS,
    because the banner says the board matches its schematic.
    """
    result = persist.deserialize_document(EXAMPLE.read_text(encoding="utf-8"))
    if not result.ok:
        raise SystemExit(f"LOAD FAILED [{result.code}] {result.message}")
    example = result.document
    board = dataclasses.replace(
        example.board, cols=BOARD_COLS, rows=BOARD_ROWS, border_x_mm=0, border_y_mm=0, labels=None
    )
    document = dataclasses.replace(
        example, board=board, conductors=(), mounting_holes=(), edge_connectors=(), board_notes=()
    )
    bus = _bus(document)
    for component in document.components:
        taken = bus.dispatch("component.unplace", UnplaceComponentPayload(id=component.id))
        if not taken.ok:
            raise SystemExit(f"UNPLACE REFUSED [{taken.code}] {taken.message}")

    lookup = footprint_lookup()
    placed = place_design(bus.document, lookup, PlacementOptions(seed=0))
    if placed.unplaced:
        raise SystemExit(f"NOT PLACED: {', '.join(placed.unplaced)}")
    router = options_for_style("solder", RouterOptions(wire_path="grid"))
    plan = plan_autoroute(placed.document, lookup, AutorouteOptions(router=router))
    if plan.summary.links_unrouted:
        raise SystemExit(f"{plan.summary.links_unrouted} connection(s) left unrouted")
    bus = _bus(placed.document)
    routed = bus.dispatch("conductor.addMany", plan.payload())
    if not routed.ok:
        raise SystemExit(f"ROUTE REFUSED [{routed.code}] {routed.message}")
    errors = [v for v in run_drc(bus.document, lookup) if v.severity == "error"]
    if errors:
        raise SystemExit(f"DRC: {len(errors)} error(s), first {errors[0].rule}: {errors[0].message}")
    if not run_lvs(bus.document, lookup).ok:
        raise SystemExit("LVS: the board does not match its schematic")
    return bus.document


# ---------------------------------------------------------------------------------------
# Drawing
# ---------------------------------------------------------------------------------------


def num(value: float) -> str:
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return "0" if text == "-0" else text


class Canvas:
    """Millimetres on the board to pixels in the banner, for either face.

    The back is the front turned over about the board's long axis -- the way it is turned
    on the bench -- so a hole's row is mirrored and its column is not.
    """

    def __init__(self, document: PerfDocument, layout: Layout) -> None:
        self.board = document.board
        self.components = {c.id: c for c in document.components}
        self.pitch = document.board.pitch
        self.x, self.y, self.pitch_px = layout.board_x, layout.board_y, layout.pitch_px
        self.scale = self.pitch_px / self.pitch

    def mm(self, x_mm: float, y_mm: float, back: bool = False) -> tuple[float, float]:
        x = self.x + self.pitch_px / 2 + x_mm * self.scale
        if back:
            y_mm = (self.board.rows - 1) * self.pitch - y_mm
        return x, self.y + self.pitch_px / 2 + y_mm * self.scale

    def hole(self, col: int, row: int, back: bool = False) -> tuple[float, float]:
        return self.mm(col * self.pitch, row * self.pitch, back)

    @property
    def size(self) -> tuple[float, float]:
        return self.board.cols * self.pitch_px, self.board.rows * self.pitch_px

    @property
    def centre(self) -> tuple[float, float]:
        width, height = self.size
        return self.x + width / 2, self.y + height / 2


@dataclass(frozen=True)
class Body:
    """A part's body on the front face: centre and size in pixels, and which way its leads
    run -- ``placement_for``'s rectangle with the component's own turn applied."""

    x: float
    y: float
    w: float
    h: float
    axis: str

    @property
    def length(self) -> float:
        return self.w if self.axis == "x" else self.h

    @property
    def across(self) -> float:
        return self.h if self.axis == "x" else self.w


def body_of(canvas: Canvas, component: ComponentInstance, footprint: Footprint) -> Body:
    place = placement_for(footprint, canvas.pitch)
    dx, dy = transform_offset(place.centre_x, place.centre_y, component.rotation, component.mirrored)
    x, y = canvas.mm(component.anchor.col * canvas.pitch + dx, component.anchor.row * canvas.pitch + dy)
    turned = component.rotation in (90, 270)
    w, h = (place.size_y, place.size_x) if turned else (place.size_x, place.size_y)
    axis = place.axis if not turned else ("y" if place.axis == "x" else "x")
    return Body(x, y, w * canvas.scale, h * canvas.scale, axis)


def _shade(body: Body) -> str:
    """The light across a round body: the gradient runs across its axis."""
    return "url(#shade-x)" if body.axis == "x" else "url(#shade-y)"


def draw_part(canvas: Canvas, step: PartStep, component: ComponentInstance, footprint: Footprint) -> str:
    style = style_for(footprint)
    body = body_of(canvas, component, footprint)
    pins = {number: canvas.hole(hole.col, hole.row) for number, hole in step.pin_holes}
    names = {pin.number: pin.name for pin in footprint.pins}
    archetype = footprint.body.archetype
    out: list[str] = []
    s = canvas.scale

    def lead_between() -> None:
        (x1, y1), (x2, y2) = list(pins.values())[:2]
        out.append(
            f'<path d="M{num(x1)} {num(y1)}L{num(x2)} {num(y2)}" stroke="#b7bcc4" '
            f'stroke-width="{num(0.55 * s)}" stroke-linecap="round"/>'
        )

    def rect(fill: str, rx: float, extra: str = "") -> str:
        return (
            f'<rect x="{num(body.x - body.w / 2)}" y="{num(body.y - body.h / 2)}" '
            f'width="{num(body.w)}" height="{num(body.h)}" rx="{num(rx)}" fill="{fill}"{extra}/>'
        )

    if archetype in ("axial-cylinder", "disc-ceramic"):
        lead_between()
        rx = body.across / 2 if archetype == "axial-cylinder" else body.across * 0.45
        out.append(rect(style.fill, rx, f' stroke="{style.edge}" stroke-width="1.2"'))
        bands = resistor_bands(footprint, step.value)
        if bands:
            # Three bands from the end pin 1 is at and the tolerance band apart at the
            # other, as a resistor is printed.
            first = pins[step.pin_holes[0][0]]
            sign = -1 if (first[0] < body.x if body.axis == "x" else first[1] < body.y) else 1
            for colour, at in zip(bands, (-0.30, -0.13, 0.04, 0.30), strict=False):
                offset = sign * at * body.length
                band = body.length * 0.085
                if body.axis == "x":
                    out.append(
                        f'<rect x="{num(body.x + offset - band / 2)}" y="{num(body.y - body.h / 2)}" '
                        f'width="{num(band)}" height="{num(body.h)}" fill="{colour}"/>'
                    )
                else:
                    out.append(
                        f'<rect x="{num(body.x - body.w / 2)}" y="{num(body.y + offset - band / 2)}" '
                        f'width="{num(body.w)}" height="{num(band)}" fill="{colour}"/>'
                    )
        out.append(rect(_shade(body), rx))
    elif archetype == "radial-electrolytic":
        r = min(body.w, body.h) / 2
        minus = next((pins[n] for n, name in names.items() if name == "-" and n in pins), None)
        clip = f"clip-{step.ref.lower()}"
        out.append(
            f'<circle cx="{num(body.x)}" cy="{num(body.y)}" r="{num(r)}" fill="{style.fill}" '
            f'stroke="{style.edge}" stroke-width="1.2"/>'
        )
        if minus is not None:
            # The printed stripe marks the NEGATIVE lead: the side of the can beyond a chord
            # facing the '-' pin.
            dx, dy = minus[0] - body.x, minus[1] - body.y
            length = (dx * dx + dy * dy) ** 0.5 or 1.0
            ux, uy = dx / length, dy / length
            near = r * 0.52
            corners = [
                (body.x + ux * near - uy * r * 2, body.y + uy * near + ux * r * 2),
                (body.x + ux * r * 2 - uy * r * 2, body.y + uy * r * 2 + ux * r * 2),
                (body.x + ux * r * 2 + uy * r * 2, body.y + uy * r * 2 - ux * r * 2),
                (body.x + ux * near + uy * r * 2, body.y + uy * near - ux * r * 2),
            ]
            points = " ".join(f"{num(x)},{num(y)}" for x, y in corners)
            out.append(
                f'<clipPath id="{clip}"><circle cx="{num(body.x)}" cy="{num(body.y)}" r="{num(r)}"/></clipPath>'
                f'<polygon points="{points}" fill="{style.accent}" opacity="0.7" clip-path="url(#{clip})"/>'
            )
        # The vent stamped in the top of the can.
        v = r * 0.42
        out.append(
            f'<path d="M{num(body.x - v)} {num(body.y)}h{num(2 * v)}M{num(body.x)} {num(body.y - v)}v{num(2 * v)}" '
            f'stroke="#0b1120" stroke-width="1.6" opacity="0.7"/>'
            f'<circle cx="{num(body.x)}" cy="{num(body.y)}" r="{num(r)}" fill="url(#dome)"/>'
        )
    elif archetype == "led-round":
        r = min(body.w, body.h) / 2
        cathode = next((pins[n] for n, name in names.items() if name == "K" and n in pins), None)
        clip = f"clip-{step.ref.lower()}"
        flat = ""
        if cathode is not None:
            # The flat on the rim is on the cathode side: a half-plane clips the circle.
            dx, dy = cathode[0] - body.x, cathode[1] - body.y
            length = (dx * dx + dy * dy) ** 0.5 or 1.0
            ux, uy = dx / length, dy / length
            cut = r * 0.84
            corners = [
                (body.x - ux * r * 2 - uy * r * 2, body.y - uy * r * 2 + ux * r * 2),
                (body.x + ux * cut - uy * r * 2, body.y + uy * cut + ux * r * 2),
                (body.x + ux * cut + uy * r * 2, body.y + uy * cut - ux * r * 2),
                (body.x - ux * r * 2 + uy * r * 2, body.y - uy * r * 2 - ux * r * 2),
            ]
            points = " ".join(f"{num(x)},{num(y)}" for x, y in corners)
            out.append(f'<clipPath id="{clip}"><polygon points="{points}"/></clipPath>')
            flat = f' clip-path="url(#{clip})"'
        out.append(
            f'<g{flat}><circle cx="{num(body.x)}" cy="{num(body.y)}" r="{num(r)}" fill="{style.fill}" '
            f'stroke="{style.edge}" stroke-width="1.6"/>'
            f'<circle class="a" id="lit" cx="{num(body.x)}" cy="{num(body.y)}" r="{num(r)}" fill="url(#lit-lens)"/>'
            f'<circle cx="{num(body.x)}" cy="{num(body.y)}" r="{num(r * 0.62)}" fill="none" '
            f'stroke="{style.accent}" stroke-width="1.2" opacity="0.35"/></g>'
            f'<ellipse cx="{num(body.x - r * 0.32)}" cy="{num(body.y - r * 0.36)}" rx="{num(r * 0.3)}" '
            f'ry="{num(r * 0.2)}" fill="#fff" opacity="0.55"/>'
        )
    elif archetype in ("pin-header", "box-header"):
        out.append(rect(style.fill, 2.5, f' stroke="{style.edge}" stroke-width="1.2"'))
        half = 0.32 * s
        for x, y in pins.values():
            out.append(
                f'<rect x="{num(x - half)}" y="{num(y - half)}" width="{num(2 * half)}" '
                f'height="{num(2 * half)}" rx="1" fill="{style.accent}"/>'
                f'<rect x="{num(x - half * 0.45)}" y="{num(y - half * 0.45)}" width="{num(half * 0.9)}" '
                f'height="{num(half * 0.9)}" fill="#f2dc9a" opacity="0.7"/>'
            )
    else:
        # A DIP, and anything else: the case, its legs out to the pins, and pin 1 marked.
        for x, y in pins.values():
            if body.axis == "x":
                edge = body.y - body.h / 2 if y < body.y else body.y + body.h / 2
                out.append(
                    f'<rect x="{num(x - 0.3 * s)}" y="{num(min(y, edge))}" width="{num(0.6 * s)}" '
                    f'height="{num(abs(edge - y))}" fill="#c3c8d2"/>'
                )
            else:
                edge = body.x - body.w / 2 if x < body.x else body.x + body.w / 2
                out.append(
                    f'<rect x="{num(min(x, edge))}" y="{num(y - 0.3 * s)}" width="{num(abs(edge - x))}" '
                    f'height="{num(0.6 * s)}" fill="#c3c8d2"/>'
                )
        out.append(rect(style.fill, 3, f' stroke="{style.edge}" stroke-width="1.2"'))
        out.append(rect("url(#case)", 3))
        first = pins.get("1")
        if first is not None:
            # The notch is a half-moon cut INTO the pin-1 end, centred across the case, and
            # the dot sits inside the corner pin 1 is at. Arc sweeps: 1 is clockwise on a
            # y-down screen, so each end's flag is the one that bulges into the case.
            r = 0.75 * s
            if body.axis == "x":
                left = first[0] < body.x
                end = body.x - body.w / 2 if left else body.x + body.w / 2
                notch = f"M{num(end)} {num(body.y - r)}A{num(r)} {num(r)} 0 0 {1 if left else 0} {num(end)} {num(body.y + r)}Z"
                dot = (end + (1.5 if left else -1.5) * s, first[1] + (1.0 if first[1] < body.y else -1.0) * s)
            else:
                top = first[1] < body.y
                end = body.y - body.h / 2 if top else body.y + body.h / 2
                notch = f"M{num(body.x - r)} {num(end)}A{num(r)} {num(r)} 0 0 {0 if top else 1} {num(body.x + r)} {num(end)}Z"
                dot = (first[0] + (1.0 if first[0] < body.x else -1.0) * s, end + (1.5 if top else -1.5) * s)
            out.append(
                f'<path d="{notch}" fill="#141519"/>'
                f'<circle cx="{num(dot[0])}" cy="{num(dot[1])}" r="{num(0.36 * s)}" fill="#17181c" '
                f'stroke="#3a3d46" stroke-width="1"/>'
            )
        angle = 0 if body.axis == "x" else -90
        out.append(
            f'<text x="{num(body.x)}" y="{num(body.y)}" transform="rotate({angle} {num(body.x)} {num(body.y)})" '
            f'style="font-family:{MONO_STACK}" font-size="{num(0.95 * s)}" '
            f'fill="#8d93a0" text-anchor="middle" dominant-baseline="central" letter-spacing="1">'
            f"{escape(step.value)}</text>"
        )
    return "".join(out)


def conductor_strokes(step: ConductorStep, canvas: Canvas) -> list[tuple[str, float, float]]:
    """(colour, width, opacity) for each pass of a conductor's pen, widest first: the 2D
    view's own colours and widths, with a sleeve's darker edge and a sheen on the metal."""
    s = canvas.scale
    base, width_mm, _dashed = CONDUCTOR_STYLE[step.conductor_kind]
    colour = base.name()
    if step.conductor_kind == "insulated-wire" and step.cut is not None:
        named = _INSULATION_SCREEN.get(step.cut.colour)
        colour = named.name() if named is not None else colour
        return [("#0c0e12", (width_mm + 0.35) * s, 0.55), (colour, width_mm * s, 1.0), ("#ffffff", 0.22 * s, 0.28)]
    if step.conductor_kind == "solder-trace-wired":
        return [(colour, width_mm * s, 1.0), (SPINE_CORE.name(), 0.3 * s, 0.9)]
    return [(colour, width_mm * s, 1.0), ("#f1f3f6", 0.26 * s, 0.45)]


# ---------------------------------------------------------------------------------------
# Time
# ---------------------------------------------------------------------------------------


class Clock:
    """One loop of the animation, and the @keyframes every element runs on it."""

    def __init__(self, period: float) -> None:
        self.period = period
        self.rules: list[str] = []

    def at(self, seconds: float) -> str:
        return f"{100 * min(max(seconds, 0.0), self.period) / self.period:.3f}%"

    def animate(self, selector: str, name: str, frames: Iterable[tuple[float, str]]) -> None:
        """``frames`` is (seconds, declarations); the first is held from 0 and the last
        to the end of the loop, so an element is exactly where it should be on every lap."""
        frames = sorted(frames, key=lambda f: f[0])
        stops = [(0.0, frames[0][1]), *frames, (self.period, frames[-1][1])]
        body = "".join(f"{self.at(t)}{{{decl}}}" for t, decl in stops)
        self.rules.append(f"@keyframes {name}{{{body}}}{selector}{{animation-name:{name}}}")


EASE_OUT = "animation-timing-function:cubic-bezier(.2,.8,.25,1)"
EASE_IN = "animation-timing-function:cubic-bezier(.55,0,.8,.3)"


# ---------------------------------------------------------------------------------------
# The banner
# ---------------------------------------------------------------------------------------


def text_width(text: str, size: float, bold: bool) -> float:
    """How wide a line was designed to be: measured in the first of the stack's fonts this
    machine has, and handed to ``textLength`` so every reader's font is held to it."""
    from PIL import ImageFont

    names = ("segoeuib.ttf", "DejaVuSans-Bold.ttf") if bold else ("segoeui.ttf", "DejaVuSans.ttf")
    for name in names:
        try:
            return float(ImageFont.truetype(name, round(size)).getlength(text))
        except OSError:
            continue
    raise SystemExit("no Segoe UI or DejaVu Sans to measure the words with")


def wordmark(height: float) -> tuple[float, str]:
    """The Medinstech wordmark as a data URI at twice ``height``, and its width at ``height``."""
    from PIL import Image

    with Image.open(WORDMARK) as source:
        width = height * source.width / source.height
        small = source.resize((round(2 * width), round(2 * height)), Image.LANCZOS)
    data = io.BytesIO()
    small.save(data, format="PNG", optimize=True)
    return width, "data:image/png;base64," + base64.b64encode(data.getvalue()).decode("ascii")


# -- what both pictures are made of ---------------------------------------------------------


def check_order(steps: list[Any]) -> None:
    """The chapters say "the parts, then the copper on the solder side". A guide that orders
    this board some other way needs other words, not these ones printed over it."""
    faces = ["back" if isinstance(st, ConductorStep) and st.side == "bottom" else "front" for st in steps]
    runs = [face for face, _ in groupby(faces)]
    if runs != ["front", "back"]:
        raise SystemExit(f"the build runs {runs}, not the parts and then the copper")


def part_svg(canvas: Canvas, step: PartStep) -> str:
    component = canvas.components[step.component_id]
    footprint = footprint_lookup()(component.footprint_id)
    assert footprint is not None
    return draw_part(canvas, step, component, footprint)


def glow_svg(canvas: Canvas, parts: list[PartStep], reach: float) -> str:
    """The light the LED throws around itself, over everything on the board, out to ``reach``
    times its width."""
    step = next(st for st in parts if st.archetype == "led-round")
    component = canvas.components[step.component_id]
    footprint = footprint_lookup()(component.footprint_id)
    assert footprint is not None
    led = body_of(canvas, component, footprint)
    return (
        f'<circle class="a" id="glow" cx="{num(led.x)}" cy="{num(led.y)}" r="{num(led.w * reach)}" '
        f'fill="url(#led-glow)" style="mix-blend-mode:screen"/>'
    )


def face_svg(canvas: Canvas, layout: Layout, ident: str, inner: str) -> str:
    """One face of the board. Its shadow and its edge turn over with it: left behind, the
    shadow is a dark band where the board was."""
    x, y, (w, h) = layout.board_x, layout.board_y, canvas.size
    rect = f'x="{num(x)}" y="{num(y)}" width="{num(w)}" height="{num(h)}" rx="7"'
    return (
        f'<g class="a" id="{ident}">'
        f'<rect x="{num(x + 10)}" y="{num(y + 22)}" width="{num(w - 20)}" height="{num(h)}" '
        f'rx="18" fill="#000" opacity=".55" filter="url(#soft)"/>'
        f'<rect x="{num(x)}" y="{num(y + 5)}" width="{num(w)}" height="{num(h)}" rx="7" fill="{GREEN.edge}"/>'
        f'<rect {rect} fill="{GREEN.fill}"/><rect {rect} fill="url(#pads)"/>'
        f'<rect {rect} fill="url(#sheen)" stroke="{GREEN.edge}" stroke-width="1.5"/>{inner}</g>'
    )


def line_svg(layout: Layout, text: str, y: float, size: float, *, style: str) -> str:
    """A line of the words at the left, held to the width it was designed at."""
    width = text_width(text, size, bold="font-weight" in style)
    # A line beside the board must stop short of it; one above it may run on.
    if y > layout.board_y - 10 and layout.text_x + width > layout.board_x - 40:
        raise SystemExit(f"{text!r} runs to {layout.text_x + width:.0f} px; the board starts at {layout.board_x:.0f}")
    return (
        f'<text x="{num(layout.text_x)}" y="{num(y)}" font-size="{num(size)}" {style} '
        f'textLength="{num(width)}" lengthAdjust="spacing">{escape(text)}</text>'
    )


def name_svg(layout: Layout, tagline: tuple[str, str], tagline_colour: str) -> str:
    """The wordmark, the name over its rule, and what the program is."""
    x = layout.text_x
    logo_w, logo = wordmark(layout.logo_h)
    rule_long, rule_short = layout.title_size * 1.34, layout.title_size * 0.9
    return "".join(
        [
            f'<a href="https://medinstech.com"><image x="{num(x)}" y="{num(layout.logo_y)}" '
            f'width="{num(logo_w)}" height="{num(layout.logo_h)}" href="{logo}"/></a>',
            line_svg(
                layout, "Perfboard Studio", layout.title_y, layout.title_size,
                style=f'font-weight="700" fill="{theme.TEXT}"',
            ),
            # The rule in the two colours the product is made of: the interface's accent and
            # the board's copper.
            f'<rect x="{num(x + 2)}" y="{num(layout.rule_y)}" width="{num(rule_long)}" height="5" '
            f'rx="1" fill="{theme.ACCENT}"/>',
            f'<rect x="{num(x + 10 + rule_long)}" y="{num(layout.rule_y)}" width="{num(rule_short)}" '
            f'height="5" rx="1" fill="{COPPER}"/>',
            *(
                line_svg(
                    layout, line, layout.tagline_y + n * layout.tagline_step, layout.tagline_size,
                    style=f'fill="{tagline_colour}"',
                )
                for n, line in enumerate(tagline)
            ),
        ]
    )


def picture(canvas: Canvas, layout: Layout, title: str, css: str, body: str, defs: str = "") -> str:
    """``body`` on the card's ground, with the paints everything on the board is filled with."""
    pad_r = canvas.board.pad_diameter / 2 * canvas.scale
    hole_r = canvas.board.drill_diameter / 2 * canvas.scale
    p, bx, by = layout.pitch_px, layout.board_x, layout.board_y
    (cx, cy), board_w = canvas.centre, canvas.size[0]
    width, height, corner = layout.width, layout.height, layout.corner
    outline = (
        f'<rect x=".5" y=".5" width="{width - 1}" height="{height - 1}" rx="{num(corner - 0.5)}" '
        f'fill="none" stroke="#2c303d"/>'
        if corner
        else ""
    )
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" role="img" aria-labelledby="t">
<title id="t">{escape(title)}</title>
<style>
text{{font-family:{FONT_STACK}}}{css}
</style>
<defs>
<linearGradient id="bg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#1e2029"/><stop offset="1" stop-color="#14161c"/></linearGradient>
<radialGradient id="halo" cx="{num(cx)}" cy="{num(cy)}" r="{num(board_w * 0.83)}" gradientUnits="userSpaceOnUse"><stop offset="0" stop-color="{theme.ACCENT}" stop-opacity=".22"/><stop offset="1" stop-color="{theme.ACCENT}" stop-opacity="0"/></radialGradient>
<radialGradient id="field" cx="{num(cx)}" cy="{num(cy)}" r="{num(board_w * 1.1)}" gradientUnits="userSpaceOnUse"><stop offset=".35" stop-color="#fff"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></radialGradient>
<mask id="fade"><rect width="{width}" height="{height}" fill="url(#field)"/></mask>
<pattern id="dots" x="{num(bx)}" y="{num(by)}" width="{num(p)}" height="{num(p)}" patternUnits="userSpaceOnUse"><circle cx="{num(p / 2)}" cy="{num(p / 2)}" r="2.4" fill="#fff" opacity=".07"/></pattern>
<pattern id="pads" x="{num(bx)}" y="{num(by)}" width="{num(p)}" height="{num(p)}" patternUnits="userSpaceOnUse"><circle cx="{num(p / 2)}" cy="{num(p / 2)}" r="{num(pad_r)}" fill="{GREEN.pad}" stroke="{GREEN.pad_ring}" stroke-width="1.2"/><path d="M{num(p / 2 - pad_r * 0.7)} {num(p / 2 - pad_r * 0.25)}a{num(pad_r * 0.75)} {num(pad_r * 0.75)} 0 0 1 {num(pad_r * 0.95)} {num(-pad_r * 0.5)}" stroke="{GREEN.pad_sheen}" stroke-width="1.6" fill="none" stroke-linecap="round"/><circle cx="{num(p / 2)}" cy="{num(p / 2)}" r="{num(hole_r)}" fill="#0e1210"/></pattern>
<linearGradient id="sheen" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff" stop-opacity=".07"/><stop offset=".5" stop-color="#fff" stop-opacity="0"/><stop offset="1" stop-color="#000" stop-opacity=".16"/></linearGradient>
<linearGradient id="shade-x" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff" stop-opacity=".38"/><stop offset=".45" stop-color="#fff" stop-opacity="0"/><stop offset="1" stop-color="#000" stop-opacity=".32"/></linearGradient>
<linearGradient id="shade-y" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#fff" stop-opacity=".38"/><stop offset=".45" stop-color="#fff" stop-opacity="0"/><stop offset="1" stop-color="#000" stop-opacity=".32"/></linearGradient>
<linearGradient id="case" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff" stop-opacity=".09"/><stop offset="1" stop-color="#000" stop-opacity=".2"/></linearGradient>
<radialGradient id="dome" cx=".38" cy=".34" r=".7"><stop offset="0" stop-color="#fff" stop-opacity=".22"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></radialGradient>
<radialGradient id="fillet" cx=".4" cy=".35" r=".7"><stop offset="0" stop-color="#eef0f3"/><stop offset=".6" stop-color="#b9bec6"/><stop offset="1" stop-color="#7d838c"/></radialGradient>
<radialGradient id="lit-lens" cx=".45" cy=".4" r=".6"><stop offset="0" stop-color="#fff4e8"/><stop offset=".45" stop-color="#ff8a6e"/><stop offset="1" stop-color="#ff4a3a" stop-opacity=".6"/></radialGradient>
<radialGradient id="led-glow"><stop offset="0" stop-color="#ff5a46" stop-opacity=".95"/><stop offset=".3" stop-color="#ff5a46" stop-opacity=".38"/><stop offset="1" stop-color="#ff5a46" stop-opacity="0"/></radialGradient>
<filter id="lift" x="-30%" y="-30%" width="160%" height="170%"><feDropShadow dx="0" dy="2.5" stdDeviation="2.2" flood-color="#000" flood-opacity=".5"/></filter>
<filter id="soft" x="-20%" y="-40%" width="140%" height="180%"><feGaussianBlur stdDeviation="14"/></filter>{defs}
</defs>
<rect width="{width}" height="{height}" rx="{num(corner)}" fill="url(#bg)"/>
<rect width="{width}" height="{height}" rx="{num(corner)}" fill="url(#dots)" mask="url(#fade)"/>
<rect width="{width}" height="{height}" rx="{num(corner)}" fill="url(#halo)"/>
{outline}
{body}
</svg>
"""


# -- the card -------------------------------------------------------------------------------


def render_card(document: PerfDocument, layout: Layout) -> str:
    """The still a link unfurls into: the board finished and lit, and what the program is."""
    canvas = Canvas(document, layout)
    steps = all_steps(build_guide(document, footprint_lookup()))
    check_order(steps)
    parts = [st for st in steps if isinstance(st, PartStep)]
    front = "".join(f'<g filter="url(#lift)">{part_svg(canvas, st)}</g>' for st in parts)
    divider_y = layout.footer_y - layout.footer_size * 1.9
    divider_w = text_width(CARD_KEYWORDS, layout.last_size, bold=False) * 0.8
    body = [
        name_svg(layout, CARD_TAGLINE, theme.TEXT_DIM),
        line_svg(layout, CARD_KEYWORDS, layout.last_y, layout.last_size, style=f'fill="{theme.TEXT_DIM}" opacity=".75"'),
        f'<rect x="{num(layout.text_x)}" y="{num(divider_y)}" width="{num(divider_w)}" height="2" fill="{theme.BORDER}"/>',
        f'<text x="{num(layout.text_x)}" y="{num(layout.footer_y)}" font-size="{num(layout.footer_size)}" '
        f'style="font-family:{MONO_STACK}" fill="{theme.ACCENT}">{escape(layout.footer or "")}</text>',
        face_svg(canvas, layout, "front", front),
        glow_svg(canvas, parts, 2.6),
    ]
    return picture(canvas, layout, CARD_TITLE, "", "\n".join(body))


# -- the board switched on ------------------------------------------------------------------


@dataclass(frozen=True)
class PowerRun:
    """What the simulator said of the board, ``RUN_S`` seconds of it."""

    #: The highest voltage on the board, which the colours and the scope are scaled to.
    highest: float
    #: Seconds -> every node's volts.
    volts: tuple[tuple[float, tuple[float, ...]], ...]
    out: int
    capacitor: int
    #: The stretches the output holds still for: from, to, and whether it is high.
    stretches: tuple[tuple[float, float, bool], ...]
    node_at: dict[tuple[int, int], int]
    runs: tuple[Run, ...]
    #: Whether the output is high -> what each of ``runs`` carries.
    amps: dict[bool, list[float]]

    def at(self, seconds: float) -> tuple[float, ...]:
        return min(self.volts, key=lambda sample: abs(sample[0] - seconds))[1]


def switch_on(document: PerfDocument) -> PowerRun:
    lookup = footprint_lookup()
    simulation = Simulation(document, lookup, wiring="board", window=RUN_S + 1)
    simulation.watch_currents = True
    if simulation.skipped or simulation.findings:
        raise SystemExit(f"the simulator has something to say: {simulation.skipped} {simulation.findings}")
    out, capacitor = simulation.node_named("OUT"), simulation.node_named("THRESH")
    assert out is not None and capacitor is not None
    flow = CopperFlow(document, lookup, simulation.bonds, simulation.ways_in())
    highest = max(supply.volts for supply in simulation.supplies)

    volts: list[tuple[float, tuple[float, ...]]] = []
    amps: list[tuple[float, list[float]]] = []
    for n in range(1, round(RUN_S / SAMPLE_S) + 1):
        simulation.advance(n * SAMPLE_S)
        volts.append((n * SAMPLE_S, tuple(simulation.volts)))
        amps.append((n * SAMPLE_S, flow.amps(simulation.pin_amps())))
    stretches: list[tuple[float, float, bool]] = []
    for high, group in groupby(volts, key=lambda sample: sample[1][out.index] > highest / 2):
        stretches.append((stretches[-1][1] if stretches else 0.0, [t for t, _ in group][-1], high))
    if len(stretches) < 4:
        raise SystemExit(f"the 555 does not blink: {stretches}")
    # The middle of the second time it is high, and of the first it is low: the first high one
    # charges the capacitor from nothing, which no later one does.
    middle = {high: (a + b) / 2 for a, b, high in stretches[1:3]}
    return PowerRun(
        highest=highest,
        volts=tuple(volts),
        out=out.index,
        capacitor=capacitor.index,
        stretches=tuple(stretches),
        node_at=simulation.holes(document, lookup),
        runs=flow.runs,
        amps={high: min(amps, key=lambda s: abs(s[0] - t))[1] for high, t in middle.items()},
    )


def thinned(points: list[tuple[float, float]], tolerance: float) -> list[tuple[float, float]]:
    """The points a line needs to stay within ``tolerance`` of all of them."""
    (x0, y0), (x1, y1) = points[0], points[-1]
    length = math.hypot(x1 - x0, y1 - y0) or 1.0
    off = [abs((x1 - x0) * (y0 - y) - (x0 - x) * (y1 - y0)) / length for x, y in points]
    worst = max(range(len(points)), key=off.__getitem__)
    if off[worst] <= tolerance:
        return [points[0], points[-1]]
    return thinned(points[: worst + 1], tolerance)[:-1] + thinned(points[worst:], tolerance)


# -- the banner -----------------------------------------------------------------------------


@dataclass(frozen=True)
class Times:
    """When each thing happens, in seconds from the start of a lap."""

    sheet: float
    board: float
    parts: tuple[float, ...]
    to_back: float
    copper: tuple[float, ...]
    to_front: float
    on: float
    off: float
    guide: float
    guide_steps: tuple[float, ...]
    end: float

    @classmethod
    def of(cls, parts: int, copper: int) -> Times:
        sheet = 0.3
        board = sheet + SHEET_S - 0.25
        first_part = board + 0.5
        to_back = first_part + (parts - 1) * PART_EVERY_S + DROP_S + 0.2
        first_copper = to_back + FLIP_S + 0.1
        every = COPPER_SPAN_S / copper
        to_front = first_copper + (copper - 1) * every + COPPER_DRAW_S + 0.25
        on = to_front + FLIP_S + 0.35
        guide = on + RUN_S + 0.25
        return cls(
            sheet=sheet,
            board=board,
            parts=tuple(first_part + n * PART_EVERY_S for n in range(parts)),
            to_back=to_back,
            copper=tuple(first_copper + n * every for n in range(copper)),
            to_front=to_front,
            on=on,
            off=on + RUN_S,
            guide=guide,
            guide_steps=tuple(guide + 0.45 + n * GUIDE_EVERY_S for n in range(parts)),
            end=guide + 0.45 + (parts - 1) * GUIDE_EVERY_S + 1.3,
        )


def shown(start: float, end: float, ramp: float = 0.25) -> list[tuple[float, str]]:
    """There from ``start`` to ``end``, and nowhere else."""
    return [(start, "opacity:0"), (start + ramp, "opacity:1"), (end - ramp, "opacity:1"), (end, "opacity:0")]


def drawn(start: float, seconds: float) -> list[tuple[float, str]]:
    """A line of ``pathLength`` 1 drawn from its beginning to its end."""
    return [
        (start - 0.01, "stroke-dashoffset:1;visibility:hidden"),
        (start, "stroke-dashoffset:1;visibility:visible;animation-timing-function:ease-in-out"),
        (start + seconds, "stroke-dashoffset:0;visibility:visible"),
    ]


@dataclass(frozen=True)
class Strip:
    """The band under the board, which the scope and the guide take turns in."""

    x: float
    y: float
    w: float
    h: float = 52.0

    def rect(self, fill: str, stroke: str) -> str:
        return (
            f'<rect x="{num(self.x)}" y="{num(self.y)}" width="{num(self.w)}" height="{num(self.h)}" '
            f'rx="7" fill="{fill}" stroke="{stroke}"/>'
        )


def sheet_svg(document: PerfDocument, x: float, y: float, w: float, h: float, clock: Clock, times: Times) -> str:
    """The circuit's own sheet drawn into a box: the parts, then what joins them."""
    drawing = build_schematic(document, footprint_lookup())
    points = [p for run in (*drawing.wires, *drawing.rails) for p in run.path]
    left = min([p.x for p in points] + [s.at.x for s in drawing.symbols]) - 2
    right = max([p.x for p in points] + [s.at.x + s.width for s in drawing.symbols]) + 14  # the LED's words
    top = min([p.y for p in points] + [s.at.y for s in drawing.symbols]) - 5
    bottom = max([p.y for p in points] + [s.at.y + s.height for s in drawing.symbols]) + 5
    scale = min((w - 36) / (right - left), (h - 24) / (bottom - top))

    out: list[str] = []
    order = sorted(range(len(drawing.symbols)), key=lambda n: drawing.symbols[n].at.x)
    for rank, n in enumerate(order):
        start = times.sheet + 0.1 + rank * 1.1 / len(order)
        out.append(f'<g class="a" id="y{n}">{_symbol(drawing.symbols[n], SHEET_INK)}</g>')
        clock.animate(f"#y{n}", f"y{n}", [(start, "opacity:0"), (start + 0.25, "opacity:1")])
    for n, wire in enumerate(drawing.wires):
        line = _wire(wire, SHEET_INK)
        out.append(line.replace("<polyline", f'<polyline class="a line" id="w{n}" pathLength="1"', 1))
        clock.animate(f"#w{n}", f"w{n}", drawn(times.sheet + 0.8 + n * 0.9 / len(drawing.wires), 0.5))
    rest = [_wire(rail, SHEET_INK) + _glyph(rail, SHEET_INK) for rail in drawing.rails]
    rest += [
        f'<circle cx="{num(dot.at.x)}" cy="{num(dot.at.y)}" r="{num(SHEET_INK.dot_mm)}" fill="{SHEET_INK.signal}"/>'
        for dot in drawing.junctions
    ]
    rest += [_label(label, SHEET_INK) for label in drawing.labels if label.kind in ("ref", "value")]
    out.append(f'<g class="a" id="named">{"".join(rest)}</g>')
    clock.animate("#named", "named", [(times.sheet + 1.2, "opacity:0"), (times.sheet + 1.7, "opacity:1")])

    gone = times.sheet + SHEET_S
    clock.animate(
        "#sheet",
        "sheet",
        [
            (times.sheet - 0.2, "opacity:0;transform:scale(1)"),
            (times.sheet, "opacity:1;transform:scale(1)"),
            (gone - 0.35, f"opacity:1;transform:scale(1);{EASE_IN}"),
            (gone, "opacity:0;transform:scale(.96)"),
        ],
    )
    dx = x + w / 2 - (left + right) * scale / 2
    dy = y + h / 2 - (top + bottom) * scale / 2
    return (
        f'<g class="a" id="sheet"><rect x="{num(x)}" y="{num(y)}" width="{num(w)}" height="{num(h)}" '
        f'rx="9" fill="#12151c" fill-opacity=".72" stroke="#2c303d"/>'
        f'<g transform="translate({num(dx)},{num(dy)}) scale({scale:.4f})">{"".join(out)}</g></g>'
    )


def copper_svg(canvas: Canvas, copper: list[ConductorStep], clock: Clock, times: Times) -> str:
    """The solder side's copper, laid a conductor at a time."""
    out: list[str] = []
    for n, (step, start) in enumerate(zip(copper, times.copper, strict=True)):
        d = canvas_path(canvas, step.path, back=True)
        out += [
            f'<path class="a line c{n}" d="{d}" pathLength="1" stroke="{colour}" '
            f'stroke-width="{num(width)}" opacity="{opacity}"/>'
            for colour, width, opacity in conductor_strokes(step, canvas)
        ]
        clock.animate(f".c{n}", f"c{n}", drawn(start, COPPER_DRAW_S))
    return "".join(out)


def canvas_path(canvas: Canvas, holes: Iterable[HoleCoord], back: bool) -> str:
    return "M" + "L".join(f"{num(x)} {num(y)}" for x, y in (canvas.hole(h.col, h.row, back=back) for h in holes))


def live_svg(canvas: Canvas, copper: list[ConductorStep], power: PowerRun, clock: Clock, times: Times) -> str:
    """The copper as the window shows it while the board is on: each net in its voltage's
    colour, and dots going the way the current does."""
    out: list[str] = []
    nets: dict[int, list[ConductorStep]] = {}
    for step in copper:
        nets.setdefault(power.node_at[(step.path[0].col, step.path[0].row)], []).append(step)
    for node, steps in nets.items():
        out.append(
            f'<g class="a net" id="n{node}">'
            + "".join(f'<path d="{canvas_path(canvas, st.path, back=False)}"/>' for st in steps)
            + "</g>"
        )
        clock.animate(
            f"#n{node}",
            f"n{node}",
            [
                (times.on + t, f"stroke:{colour_of(power.at(t)[node], power.highest).name()}")
                for start, end, _high in power.stretches
                for t in (start + 0.05, end - 0.03)
            ],
        )

    pitch = canvas.pitch_px
    speeds: set[float] = set()
    for high, ident in ((True, "high"), (False, "low")):
        dots: list[str] = []
        for run, amps in zip(power.runs, power.amps[high], strict=True):
            speed = round(abs(speed_of(amps)) * 4) / 4
            if abs(amps) < DOTS_FROM_AMPS or run.conductor_id is None:
                continue
            speeds.add(speed)
            length = sum(math.hypot(b.col - a.col, b.row - a.row) for a, b in pairwise(run.path))
            path, begins = (run.path, run.begins) if amps > 0 else (run.path[::-1], -(run.begins + length))
            dots.append(
                f'<path class="a dots v{round(speed * 4)}" style="--o:{num(begins * pitch)}px" '
                f'd="{canvas_path(canvas, path, back=False)}"/>'
            )
        out.append(f'<g class="a" id="{ident}">{"".join(dots)}</g>')
        frames = [(times.on - 0.02, "opacity:0")]
        for start, end, now in power.stretches:
            there = f"opacity:{int(now == high)}"
            frames += [(times.on + start + 0.01, there), (times.on + end, there)]
        clock.animate(f"#{ident}", ident, [*frames, (times.off + 0.02, "opacity:0")])
    for speed in sorted(speeds):
        gone = num(speed * pitch * RUN_S)
        clock.animate(
            f".v{round(speed * 4)}",
            f"v{round(speed * 4)}",
            [
                (times.on, "stroke-dashoffset:var(--o)"),
                (times.off, f"stroke-dashoffset:calc(var(--o) - {gone}px)"),
            ],
        )
    clock.animate("#live", "live", shown(times.on - 0.25, times.off + 0.2, 0.2))

    lit = [(times.on - 0.02, "opacity:0")]
    for start, end, high in power.stretches:
        if high:
            a, b = times.on + start, times.on + end
            lit += [(a, "opacity:0"), (a + 0.07, "opacity:1"), (b, "opacity:1"), (b + 0.09, "opacity:0")]
    clock.animate("#lit, #glow", "blink", lit)
    return f'<g class="a" id="live">{"".join(out)}</g>'


def scope_svg(strip: Strip, power: PowerRun, clock: Clock, times: Times) -> str:
    """The output and the capacitor against time, drawn as the board runs."""

    def trace(node: int) -> str:
        points = [
            (strip.x + t / RUN_S * strip.w, strip.y + strip.h - 5 - volts[node] / power.highest * (strip.h - 10))
            for t, volts in power.volts
        ]
        return "M" + "L".join(f"{num(x)} {num(y)}" for x, y in thinned(points, 0.3))

    clock.animate("#scope", "scope", shown(times.on - 0.35, times.off + 0.25))
    # What is still to come lies under a lid that slides off it: every browser moves a shape
    # inside a still clip, and not every one moves the clip.
    clock.animate(
        "#lid",
        "lid",
        [(times.on, "transform:translate(0px,0px)"), (times.off, f"transform:translate({num(strip.w)}px,0px)")],
    )
    grid = "".join(
        f'<path d="M{num(strip.x + strip.w * n / 8)} {num(strip.y + 1)}v{num(strip.h - 2)}" stroke="#232734"/>'
        for n in range(1, 8)
    )
    return (
        f'<g class="a" id="scope">{strip.rect("#10131a", "#2c303d")}<g clip-path="url(#strip)">'
        f'<path d="{trace(power.capacitor)}" fill="none" stroke="#7aa2ff" stroke-width="1.8" stroke-linejoin="round"/>'
        f'<path d="{trace(power.out)}" fill="none" stroke="#ffd65c" stroke-width="2.4" stroke-linejoin="round"/>'
        f'<g class="a" id="lid"><rect x="{num(strip.x)}" y="{num(strip.y + 1)}" width="{num(strip.w + 2)}" '
        f'height="{num(strip.h - 2)}" fill="#10131a"/>'
        f'<path d="M{num(strip.x)} {num(strip.y + 3)}v{num(strip.h - 6)}" stroke="#fff" stroke-opacity=".35"/></g>'
        f"{grid}</g></g>"
    )


def guide_svg(strip: Strip, parts: list[PartStep], total: int, clock: Clock, times: Times) -> str:
    """The guide's own step for each part, ticked as the part goes in."""
    out: list[str] = []
    for n, (step, start) in enumerate(zip(parts, times.guide_steps, strict=True)):
        x, y = strip.x, strip.y
        out.append(
            f'<g class="a" id="g{n}"><circle cx="{num(x + 27)}" cy="{num(y + 26)}" r="11" fill="{theme.ACCENT}"/>'
            f'<path class="a line" id="k{n}" pathLength="1" d="M{num(x + 21.5)} {num(y + 26.5)}l4 4 7.5-8" '
            f'stroke="#fff" stroke-width="2.4"/>'
            f'<text x="{num(x + 50)}" y="{num(y + 31.5)}" font-size="17" fill="{theme.TEXT}">'
            f'<tspan font-weight="700">{escape(step.ref)}</tspan>'
            f'<tspan dx="7" fill="{theme.TEXT_DIM}">{escape(step.value)}</tspan>'
            f'<tspan dx="14">{escape(step.span)}</tspan></text>'
            f'<text x="{num(x + strip.w - 16)}" y="{num(y + 31)}" text-anchor="end" font-size="14" '
            f'fill="{theme.TEXT_DIM}">{n + 1} / {total}</text></g>'
        )
        end = times.guide_steps[n + 1] if n + 1 < len(parts) else times.end + FADE_S
        clock.animate(
            f"#g{n}",
            f"g{n}",
            [(start - 0.06, "opacity:0"), (start, "opacity:1"), (end - 0.08, "opacity:1"), (end - 0.06, "opacity:0")],
        )
        clock.animate(f"#k{n}", f"k{n}", drawn(start + 0.12, 0.18))
    clock.animate("#guide", "guide", shown(times.guide + 0.1, times.end + FADE_S))
    return f'<g class="a" id="guide">{strip.rect("#1b1f29", "#343a4a")}{"".join(out)}</g>'


def parts_svg(canvas: Canvas, parts: list[PartStep], clock: Clock, times: Times) -> str:
    """The parts, dropped onto the board once to be wired and once more by the guide, which
    rings the holes each one goes in."""
    out: list[str] = []
    rings: list[str] = []
    rest = "transform:translate(0px,0px) scale(1)"
    for n, (step, start, again) in enumerate(zip(parts, times.parts, times.guide_steps, strict=True)):
        out.append(f'<g class="a part" id="p{n}" filter="url(#lift)">{part_svg(canvas, step)}</g>')
        clock.animate(
            f"#p{n}",
            f"p{n}",
            [
                (start, f"opacity:0;transform:translate(0px,-16px) scale(1.14);{EASE_OUT}"),
                (start + DROP_S, f"opacity:1;{rest}"),
                (times.guide, f"opacity:1;{rest}"),
                (times.guide + 0.3, f"opacity:.13;{rest}"),
                (again, f"opacity:.13;transform:translate(0px,-12px) scale(1.1);{EASE_OUT}"),
                (again + 0.3, f"opacity:1;{rest}"),
            ],
        )
        holes = (canvas.hole(hole.col, hole.row) for _number, hole in step.pin_holes)
        circles = "".join(
            f'<circle cx="{num(x)}" cy="{num(y)}" r="{num(canvas.pitch_px * 0.44)}"/>' for x, y in holes
        )
        rings.append(f'<g class="a ring" id="r{n}">{circles}</g>')
        clock.animate(f"#r{n}", f"r{n}", shown(again - 0.02, again + GUIDE_EVERY_S + 0.1, 0.08))
    return "".join(out) + "".join(rings)


def joints_svg(canvas: Canvas, parts: list[PartStep]) -> str:
    """The parts' joints on the solder side: soldered before the board is turned over, so they
    are there when it is."""
    return "".join(
        f'<circle cx="{num(x)}" cy="{num(y)}" r="{num(0.78 * canvas.scale)}" fill="url(#fillet)"/>'
        f'<circle cx="{num(x)}" cy="{num(y)}" r="{num(0.26 * canvas.scale)}" fill="#eef0f3"/>'
        for step in parts
        for x, y in (canvas.hole(hole.col, hole.row, back=True) for _number, hole in step.pin_holes)
    )


def turn_over(clock: Clock, times: Times) -> None:
    """The board's coming, its two turns and its going."""
    half = FLIP_S / 2
    clock.animate(
        "#front",
        "front",
        [
            (times.to_back, f"transform:scaleY(1);{EASE_IN}"),
            (times.to_back + half, "transform:scaleY(0.001)"),
            (times.to_front + half, f"transform:scaleY(0.001);{EASE_OUT}"),
            (times.to_front + FLIP_S, "transform:scaleY(1)"),
        ],
    )
    clock.animate(
        "#back",
        "back",
        [
            (times.to_back + half - 0.01, "opacity:0;transform:scaleY(0.001)"),
            (times.to_back + half, f"opacity:1;transform:scaleY(0.001);{EASE_OUT}"),
            (times.to_back + FLIP_S, "opacity:1;transform:scaleY(1)"),
            (times.to_front, f"opacity:1;transform:scaleY(1);{EASE_IN}"),
            (times.to_front + half, "opacity:1;transform:scaleY(0.001)"),
            (times.to_front + half + 0.01, "opacity:0;transform:scaleY(0.001)"),
        ],
    )
    clock.animate(
        "#board",
        "board",
        [
            (times.board, f"opacity:0;transform:translate(0px,10px);{EASE_OUT}"),
            (times.board + 0.45, "opacity:1;transform:translate(0px,0px)"),
            (times.end, "opacity:1;transform:translate(0px,0px)"),
            (times.end + FADE_S, "opacity:0;transform:translate(0px,0px)"),
        ],
    )


def chapters_svg(layout: Layout, chapters: tuple[str, ...], clock: Clock, times: Times) -> str:
    """The four chapters in a line under the words, the one playing lit."""
    size, y = layout.last_size, layout.last_y
    widths = [text_width(chapter, size, bold=False) for chapter in chapters]
    span = layout.board_x - 80 - layout.text_x
    gap = (span - sum(w + 34 for w in widths)) / (len(chapters) - 1)
    if gap < 30:
        raise SystemExit(f"the chapters leave {gap:.0f} px between them")
    spans = [
        (times.sheet, times.board),
        (times.board, times.on - 0.3),
        (times.on - 0.3, times.guide),
        (times.guide, times.end + FADE_S),
    ]

    def chapter(n: int, x: float, disc: str, number: str, words: str) -> str:
        return (
            f'<circle cx="{num(x + 12)}" cy="{num(y)}" r="12" {disc}/>'
            f'<text x="{num(x + 12)}" y="{num(y + 5)}" text-anchor="middle" font-size="13" font-weight="700" '
            f'fill="{number}">{n + 1}</text>'
            f'<text x="{num(x + 32)}" y="{num(y + 5.5)}" font-size="{num(size)}" fill="{words}" '
            f'textLength="{num(widths[n])}" lengthAdjust="spacing">{escape(chapters[n])}</text>'
        )

    out: list[str] = []
    x = layout.text_x
    for n, (start, end) in enumerate(spans):
        if n:
            out.append(
                f'<rect x="{num(x - gap + 8)}" y="{num(y - 1)}" width="{num(gap - 16)}" height="2" rx="1" fill="#343a4a"/>'
            )
        out.append(chapter(n, x, 'fill="#262b38" stroke="#3a4152"', theme.TEXT_DIM, theme.TEXT_DIM))
        out.append(f'<g class="a now" id="s{n}">{chapter(n, x, f"""fill="{theme.ACCENT}" """, "#fff", theme.TEXT)}</g>')
        clock.animate(f"#s{n}", f"s{n}", shown(start, end, 0.2))
        x += widths[n] + 34 + gap
    return "".join(out)


def render(document: PerfDocument, power: PowerRun, language: str, layout: Layout) -> str:
    """The README's banner, in the words and the guide of ``language``."""
    words = WORDS[language]
    canvas = Canvas(document, layout)
    steps = all_steps(build_guide(document, footprint_lookup(), GuideOptions(language=language)))
    check_order(steps)
    parts = [st for st in steps if isinstance(st, PartStep)]
    copper = [st for st in steps if isinstance(st, ConductorStep)]
    times = Times.of(len(parts), len(copper))
    clock = Clock(times.end + FADE_S)

    (cx, cy), (board_w, board_h) = canvas.centre, canvas.size
    strip = Strip(layout.board_x, layout.board_y + board_h + 20, board_w)
    turn_over(clock, times)
    front = live_svg(canvas, copper, power, clock, times) + parts_svg(canvas, parts, clock, times)
    back = joints_svg(canvas, parts) + copper_svg(canvas, copper, clock, times)

    spans = [
        (times.sheet, times.sheet + SHEET_S),
        (times.board + 0.2, times.to_back),
        (times.to_back + 0.4, times.to_front),
        (times.on - 0.3, times.off),
        (times.guide + 0.1, times.end + 0.3),
    ]
    captions: list[str] = []
    for n, (caption, (start, end)) in enumerate(zip(words.captions, spans, strict=True)):
        captions.append(
            f'<text class="a caption" id="say{n}" x="{num(cx)}" y="{num(strip.y + strip.h + 24)}" '
            f'text-anchor="middle">{escape(caption)}</text>'
        )
        clock.animate(f"#say{n}", f"say{n}", shown(start, end))

    body = [
        name_svg(layout, words.tagline, theme.TEXT),
        chapters_svg(layout, words.chapters, clock, times),
        sheet_svg(document, strip.x, layout.board_y, strip.w, strip.y + strip.h - layout.board_y, clock, times),
        '<g class="a" id="board">',
        face_svg(canvas, layout, "back", back),
        face_svg(canvas, layout, "front", front),
        glow_svg(canvas, parts, 2.2),
        "</g>",
        scope_svg(strip, power, clock, times),
        guide_svg(strip, parts, len(steps), clock, times),
        *captions,
    ]
    pitch = layout.pitch_px
    # What is hidden here is what a reader who asked for no motion does not see: they get the
    # board finished and lit.
    css = f"""
#back,#sheet,#live,#scope,#guide,.ring,.caption,.now{{opacity:0}}
.line{{fill:none;stroke-linecap:round;stroke-linejoin:round;stroke-dasharray:1 1}}
.net{{fill:none;stroke-width:{num(pitch * 0.3)};stroke-linecap:round;stroke-linejoin:round}}
.dots{{fill:none;stroke:#fff;stroke-width:{num(pitch * 0.15)};stroke-linecap:round;stroke-dasharray:0 {num(SPACING_HOLES * pitch)}}}
.ring{{fill:none;stroke:{theme.ACCENT};stroke-width:3}}
.caption{{font-size:15px;fill:{theme.TEXT_DIM};letter-spacing:.02em}}
.a{{animation-duration:{clock.period:.3f}s;animation-iteration-count:infinite;animation-timing-function:linear}}
.part,#sheet{{transform-box:fill-box;transform-origin:center}}
#front,#back{{transform-box:view-box;transform-origin:{num(cx)}px {num(cy)}px}}
{"".join(clock.rules)}
@media (prefers-reduced-motion:reduce){{.a{{animation:none!important}}}}"""
    clip = (
        f'\n<clipPath id="strip"><rect x="{num(strip.x)}" y="{num(strip.y)}" width="{num(strip.w)}" '
        f'height="{num(strip.h)}" rx="7"/></clipPath>'
    )
    return picture(canvas, layout, words.title, css, "\n".join(body), clip)


def main() -> int:
    document = build_board()
    power = switch_on(document)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for language, name in (("en", "banner.svg"), ("tr", "banner.tr.svg")):
        svg = render(document, power, language, BANNER)
        (OUT_DIR / name).write_text(svg, encoding="utf-8", newline="\n")
        print(f"{name:16} {len(svg.encode('utf-8')) // 1024:4} KB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
