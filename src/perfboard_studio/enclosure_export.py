"""The drill template: a case folded out flat at its true size, as an SVG page to print.

Cut round it, fold it over the case, tape it down and drill through the crosses. The page is
exactly A4 or A3 with one unit to the millimetre, which is what lets ``ui/export_schematic``
print it 1:1; a printer that scales it anyway is caught by the ruler on it.

``enclosure`` decides where everything is; this draws it. Every word is said through the
guide's phrasebook. Pure: a document in, a string out.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from xml.sax.saxutils import escape

from .enclosure import (
    SIDES,
    FootprintLookup,
    case_of,
    face_size,
    hole_name,
    panel_parts,
    panel_size,
    posts_of,
    turned_body,
)
from .model import CaseSide, Enclosure, Mm, PanelHole, PerfDocument
from .phrasebook import GuideLanguage, phrasebook

#: What each side is called.
SIDE_WORDS: dict[CaseSide, str] = {
    "face": "Face",
    "top": "Top side",
    "bottom": "Bottom side",
    "left": "Left side",
    "right": "Right side",
}

_PAGES: tuple[tuple[Mm, Mm], ...] = ((210.0, 297.0), (297.0, 210.0), (297.0, 420.0), (420.0, 297.0))
_MARGIN: Mm = 10.0
_HEAD: Mm = 24.0
_ROW: Mm = 4.6
_RULER: Mm = 50.0

_INK = "#111111"
_SOFT = "#8a8f98"
_FAINT = "#c9ced6"


@dataclass(slots=True)
class _Page:
    parts: list[str] = field(default_factory=list)

    def line(self, x0: Mm, y0: Mm, x1: Mm, y1: Mm, stroke: str = _INK, width: Mm = 0.15, dash: str = "") -> None:
        dashed = f' stroke-dasharray="{dash}"' if dash else ""
        self.parts.append(
            f'<line x1="{x0:.3f}" y1="{y0:.3f}" x2="{x1:.3f}" y2="{y1:.3f}" stroke="{stroke}" '
            f'stroke-width="{width:g}"{dashed}/>'
        )

    def rect(self, x: Mm, y: Mm, across: Mm, down: Mm, stroke: str = _INK, width: Mm = 0.2, dash: str = "",
             fill: str = "none") -> None:
        dashed = f' stroke-dasharray="{dash}"' if dash else ""
        self.parts.append(
            f'<rect x="{x:.3f}" y="{y:.3f}" width="{across:.3f}" height="{down:.3f}" fill="{fill}" '
            f'stroke="{stroke}" stroke-width="{width:g}"{dashed}/>'
        )

    def circle(self, x: Mm, y: Mm, radius: Mm) -> None:
        self.parts.append(
            f'<circle cx="{x:.3f}" cy="{y:.3f}" r="{radius:.3f}" fill="none" stroke="{_INK}" stroke-width="0.25"/>'
        )

    def text(self, x: Mm, y: Mm, size: Mm, said: str, *, anchor: str = "start", fill: str = _INK,
             bold: bool = False) -> None:
        # In this order: ``ui/export_schematic`` sets a sheet's text larger by reading it.
        self.parts.append(
            f'<text x="{x:.3f}" y="{y:.3f}" font-size="{size:g}" font-family="sans-serif" '
            f'font-weight="{"bold" if bold else "normal"}" text-anchor="{anchor}" fill="{fill}">{escape(said)}</text>'
        )


def folded_out(side: CaseSide, x: Mm, y: Mm, across: Mm, down: Mm) -> tuple[Mm, Mm]:
    """A point of a side on the flat sheet, whose origin is the middle of the face."""
    if side == "face":
        return x, y
    if side == "top":
        return x, -down / 2 - y
    if side == "bottom":
        return x, down / 2 + y
    if side == "left":
        return -across / 2 - y, x
    return across / 2 + y, x


def _where(hole: PanelHole) -> str:
    return f"{hole.x:+.1f} / {hole.y:+.1f}" if hole.side == "face" else f"{hole.x:+.1f} / {hole.y:.1f}"


def page_mm(enclosure: Enclosure) -> tuple[Mm, Mm]:
    """The paper the template needs: A4 or A3 either way up, or its own size past those."""
    case = case_of(enclosure)
    if case is None:
        raise ValueError("there is no case to draw")
    across, down = face_size(case, enclosure.turned)
    needs = (
        across + 2 * case.depth + 2 * _MARGIN,
        down + 2 * case.depth + 2 * _MARGIN + _HEAD + (len(enclosure.holes) + 3) * _ROW,
    )
    return next((page for page in _PAGES if needs[0] <= page[0] and needs[1] <= page[1]), needs)


def fits_a_page(enclosure: Enclosure) -> bool:
    """Whether the template is on paper anybody has, at its true size."""
    return page_mm(enclosure) in _PAGES


def drill_template_svg(
    doc: PerfDocument, lookup: FootprintLookup, *, enclosure: Enclosure | None = None, language: GuideLanguage = "en"
) -> str:
    """The page. Raises ``ValueError`` when the document has no case, or one nobody knows."""
    enclosure = enclosure if enclosure is not None else doc.enclosure
    case = case_of(enclosure) if enclosure is not None else None
    if enclosure is None or case is None:
        raise ValueError("there is no case to draw")
    say = phrasebook(language)
    turned = enclosure.turned
    across, down = face_size(case, turned)
    tall = down + 2 * case.depth
    page_w, page_h = page_mm(enclosure)
    page = _Page()
    page.rect(0, 0, page_w, page_h, stroke="none", fill="#ffffff")
    name = case.name or say("{length} × {width} × {depth} mm case", length=f"{case.length:g}", width=f"{case.width:g}",
                            depth=f"{case.depth:g}")
    page.text(_MARGIN, _MARGIN + 5, 5, f"{doc.meta.name} · {name}", bold=True)
    page.text(_MARGIN, _MARGIN + 10.5, 3, say("Drill template. Print it at 100 %, with no scaling to fit the page."))
    page.text(_MARGIN, _MARGIN + 14.7, 3, say(
        "Cut it out, fold it round the case from outside, tape it down and mark every cross with a centre punch."))
    # The ruler, on the right of the heading.
    left, base = page_w - _MARGIN - _RULER, _MARGIN + 3
    page.line(left, base, left + _RULER, base, width=0.25)
    for step in range(0, int(_RULER) + 1, 5):
        page.line(left + step, base, left + step, base + (2.4 if step % 10 == 0 else 1.4), width=0.2)
    page.text(left + _RULER, base + 5.6, 2.6, say("This line is {length} mm long. Measure it before you drill.",
              length=f"{_RULER:g}"), anchor="end")

    posts = posts_of(case, turned)
    cx, cy = page_w / 2, _MARGIN + _HEAD + tall / 2
    for side in SIDES:
        along, deep = panel_size(case, turned, side)
        corners = (
            [(-along / 2, -deep / 2), (along / 2, deep / 2)] if side == "face" else [(-along / 2, 0.0), (along / 2, deep)]
        )
        (x0, y0), (x1, y1) = (folded_out(side, x, y, across, down) for x, y in corners)
        page.rect(cx + min(x0, x1), cy + min(y0, y1), abs(x1 - x0), abs(y1 - y0))
        # Its middle, which is what a hole's place is measured from.
        middle = (
            ((-along / 2, 0.0), (along / 2, 0.0), (0.0, -deep / 2), (0.0, deep / 2)) if side == "face"
            else ((0.0, 0.0), (0.0, deep))
        )
        for start, end in zip(middle[::2], middle[1::2], strict=True):
            (ax, ay), (bx, by) = (folded_out(side, *at, across, down) for at in (start, end))
            page.line(cx + ax, cy + ay, cx + bx, cy + by, _FAINT, 0.12, "3 1 0.6 1")
        tx, ty = min(x0, x1), min(y0, y1)
        # Past the screw post in the face's corner.
        past = max((post.x1 for post in posts if post.x0 < 0), default=tx) - tx if side == "face" else 0.0
        page.text(cx + tx + past + 1.2, cy + ty + 3.2, 2.4, say(SIDE_WORDS[side]), fill=_SOFT)
    for post in posts:
        page.rect(cx + post.x0, cy + post.y0, post.x1 - post.x0, post.y1 - post.y0, _FAINT, 0.15, "1 0.8")

    shapes = {one.part.id: one.shape for one in panel_parts(doc, lookup)}
    for number, hole in enumerate(enclosure.holes, 1):
        x, y = folded_out(hole.side, hole.x, hole.y, across, down)
        x, y = cx + x, cy + y
        shape = shapes.get(hole.part)
        if shape is not None:
            l_, t, r, b = turned_body(shape, hole.turn)
            page.rect(x + l_, y + t, r - l_, b - t, _FAINT, 0.15, "0.6 0.6")
        radius = hole.diameter / 2
        page.circle(x, y, radius)
        reach = radius + 2.0
        page.line(x - reach, y, x + reach, y, width=0.15)
        page.line(x, y - reach, x, y + reach, width=0.15)
        page.text(x + radius * 0.72 + 0.8, y - radius * 0.72 - 0.8, 2.6, str(number), bold=True)
        page.text(x, y + reach + 2.6, 2.4, f"⌀ {hole.diameter:g}", anchor="middle")

    _table(page, doc, enclosure.holes, _MARGIN, cy + tall / 2 + 3 + _ROW, language)
    title = escape(say("Drill template"))
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" version="1.2" baseProfile="tiny" width="{page_w:g}mm" '
        f'height="{page_h:g}mm" viewBox="0 0 {page_w:g} {page_h:g}"><title>{title}</title>'
        + "".join(page.parts)
        + "</svg>\n"
    )


def _table(page: _Page, doc: PerfDocument, holes: Sequence[PanelHole], x: Mm, y: Mm, language: GuideLanguage) -> None:
    say = phrasebook(language)
    columns = (x, x + 8, x + 78, x + 108, x + 128)
    heads = ("", say("Hole"), say("Side"), "⌀ mm", say("Across / down, mm"))
    for at, head in zip(columns, heads, strict=True):
        page.text(at, y, 2.6, head, fill=_SOFT)
    for number, hole in enumerate(holes, 1):
        y += _ROW
        cells = (str(number), hole_name(hole, doc, language), say(SIDE_WORDS[hole.side]), f"{hole.diameter:g}", _where(hole))
        for at, cell in zip(columns, cells, strict=True):
            page.text(at, y, 2.9, cell, bold=at == x)
    if holes:
        page.text(x, y + _ROW + 1, 2.6, say(
            "Across is from the middle line. Down is from the middle of the face, and on the other "
            "sides from the edge they share with it."), fill=_SOFT)
