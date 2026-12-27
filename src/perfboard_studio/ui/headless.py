"""The headless run: every output this application can produce, with no display.

``python -m perfboard_studio.ui.main --headless board.perf`` renders the 2D editor view, both
1:1 PDFs, the schematic as SVG/PDF/PNG, the board as a STEP model, the 3D view from each
face, the build guide with
its step images, and prints DRC, LVS, ratsnest, autoroute, style-sweep and placement
timings.

WHY IT MATTERS MORE THAN A CLI USUALLY DOES. It is the only thing that exercises 2D, 3D
and both exports against a real board rather than against assertions about one, which
makes it what CI runs and the fastest way to find out whether a rendering change still
draws a board. It also INSPECTS a document and never edits one -- nothing here dispatches
a command, so it cannot be the thing that broke a file.

Its own module rather than the bottom of ``main.py``, where it lived: it is a program in
its own right, it shares nothing with the window but the scene it renders, and being
importable on its own is what lets a test call it without standing up a MainWindow.

SEVERAL BOARDS ARE RUN ONE AT A TIME. A document of several boards lists them and its
cables first, then says what is the SYSTEM's once -- ERC, LVS and the schematic, which are
about the circuit -- and then runs everything that is a board's on each board in turn, the
first into ``headless_out/`` and every other into ``headless_out/<board id>/``. The window
draws the same line (``MainWindow``'s refresh: DRC and the ratsnest on the board shown, ERC
and LVS on the whole document). A document of one board prints exactly what it always did.

THE TIMINGS ARE THE POINT of the numbers it prints. Each one is a claim CI can watch --
the router's cost before and after a change, whether a style still earns its place in the
sweep, whether the placer is still worth its runtime.
"""

from __future__ import annotations

import dataclasses
import os
import re
import sys
import time
from datetime import date
from pathlib import Path

from PySide6.QtCore import QRectF
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication

from perfboard_studio import persist
from perfboard_studio.autoroute import describe as describe_plan
from perfboard_studio.autoroute import describe_best, plan_autoroute, plan_best_autoroute
from perfboard_studio.breadboard import is_breadboard
from perfboard_studio.breadroute import plan_joined_board
from perfboard_studio.connectivity import FootprintLookup
from perfboard_studio.drc import run_drc
from perfboard_studio.erc import run_erc
from perfboard_studio.footprints import footprint_lookup
from perfboard_studio.geometry import board_outline_mm, hole_span_mm
from perfboard_studio.gerber_export import export_gerber_package
from perfboard_studio.guide import GuideOptions, build_guide
from perfboard_studio.guide import describe as describe_guide
from perfboard_studio.guide_export import bom_to_csv, cut_list_to_csv, guide_to_html, guide_to_json
from perfboard_studio.harness import build_harness
from perfboard_studio.lvs import LvsResult, run_lvs
from perfboard_studio.model import Board, PerfDocument
from perfboard_studio.phrasebook import guide_language
from perfboard_studio.pinout_export import pinout_svg
from perfboard_studio.placer import describe as describe_placement
from perfboard_studio.placer import plan_placement
from perfboard_studio.ratsnest import ratsnest, summarize
from perfboard_studio.schematic import build_schematic
from perfboard_studio.schematic_export import PAPER, SheetPageSize, TitleBlock, drawing_to_svg
from perfboard_studio.stripboard import board_joins_holes
from perfboard_studio.striproute import describe_plan as describe_strip_plan
from perfboard_studio.system import (
    board_document,
    board_ids,
    board_title,
    connector_of,
    merge_board,
)
from perfboard_studio.version import describe as describe_version

from . import planner_pool, view3d
from .export_pdf import export_pdf, verify_scale
from .export_schematic import svg_to_pdf, svg_to_png
from .export_step import export_step
from .i18n import language
from .main import _document_arguments, read_document_text
from .pinoutart import part_art_svg
from .pinoutview import pinout_card_of
from .view2d import BACKGROUND, RULER_MARGIN_MM, BoardScene, print_scene


def _find_repo_root() -> Path:
    """The repository this file lives in, for the default fixture path.

    Walks up looking for the golden directory rather than counting parents, so it keeps
    working from an installed package as well as from a working tree -- and returns the
    working directory when there is no repository, which is what an installed build gets.
    """
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "tools" / "diffcheck" / "golden").is_dir():
            return parent
    return Path.cwd()


def _default_headless_platform() -> str:
    """Which Qt platform plugin to render headlessly with.

    "offscreen" everywhere except Windows. On Windows that plugin ships no font database at
    all -- ``QFontInfo(QFont()).family()`` comes back empty -- so every label renders as a
    missing-glyph box while looking perfect in the GUI. Since Windows always has a window
    station available, the normal plugin renders into a QImage without ever showing a window
    and gets real text. An explicit QT_QPA_PLATFORM still wins over this.
    """
    return "windows" if sys.platform == "win32" else "offscreen"


def _parse_schematic_flags(argv: list[str]) -> tuple[SheetPageSize, bool] | None:
    """Parse ``--page-size <auto|A4|A3>`` and ``--title-block`` for headless export."""
    page_raw: str | None = None
    want_title_block = False
    index = 0
    while index < len(argv):
        arg = argv[index]
        if arg == "--title-block":
            want_title_block = True
        elif arg.startswith("--page-size="):
            page_raw = arg.split("=", 1)[1]
        elif arg == "--page-size":
            if index + 1 >= len(argv):
                print("INVALID FLAG  --page-size requires one of: auto, A4, A3")
                return None
            page_raw = argv[index + 1]
            index += 1
        index += 1
    if page_raw is None:
        return "auto", want_title_block
    canonical: dict[str, SheetPageSize] = {"auto": "auto", "a4": "A4", "a3": "A3"}
    chosen = canonical.get(page_raw.strip().lower())
    if chosen is None:
        print(f"INVALID FLAG  --page-size must be one of auto, A4, A3 (got {page_raw!r})")
        return None
    return chosen, want_title_block


def headless(argv: list[str]) -> int:
    parsed = _parse_schematic_flags(argv)
    if parsed is None:
        return 1
    page_size, want_title_block = parsed

    os.environ.setdefault("QT_QPA_PLATFORM", _default_headless_platform())
    app = QApplication.instance() or QApplication(sys.argv[:1])
    lookup = footprint_lookup()

    # The window's own reading of a command line, not a second one: "not a flag" alone
    # took the value of --lang for the document, so `--headless --lang tr board.perf`
    # opened a file called "tr" -- the bug main._document_arguments was written to fix.
    positional = _document_arguments(["", *argv])
    perf_path = Path(positional[0]) if positional else _find_repo_root() / "tools" / "diffcheck" / "golden" / "dense.perf"

    out_dir = Path.cwd() / "headless_out"
    try:
        out_dir.mkdir(exist_ok=True)
    except OSError as err:
        # A file already called headless_out, or a read-only working directory. Said in
        # one line, because a traceback from the line that makes an output folder tells
        # somebody where Python gave up rather than what to fix.
        print(f"CANNOT WRITE {out_dir}: {err.strerror or err}")
        return 1

    print(describe_version())
    print(f"document     {perf_path}")
    if not perf_path.exists():
        print(f"LOAD FAILED  no such file: {perf_path}")
        return 1
    # main.read_document_text, not perf_path.read_text: a directory passes exists() and
    # then raises PermissionError on Windows, which sends the reader after a permissions
    # problem they do not have. One reader, so the CLI and the Open dialog say the same
    # thing about the same bad path.
    text, problem = read_document_text(perf_path)
    if text is None:
        print(f"LOAD FAILED  {problem}")
        return 1
    result = persist.deserialize_document(text)
    if not result.ok:
        print(f"LOAD FAILED  [{result.code}] {result.message} (path={result.path})")
        return 1
    doc = result.document
    title_block = (
        TitleBlock(
            title=doc.meta.name,
            revision="1",
            date=date.today().isoformat(),
            sheet="1 / 1",
        )
        if want_title_block
        else None
    )
    if result.warnings:
        print(f"warnings     {len(result.warnings)}")
        for w in result.warnings:
            print(f"  - {w}")

    if not doc.boards and not doc.cables:
        # One board: the run it always was, line for line.
        _describe_board(doc)
        status = _run_board(
            doc, lookup, out_dir, system=None, page_size=page_size, title_block=title_block
        )
        if status != 2:
            print(f"\noutputs written to {out_dir}")
        del app
        return 1 if status else 0

    # Several boards. What the system is, then what is the system's, then each board.
    ids = board_ids(doc)
    folders = {board_id: out_dir if board_id == ids[0] else out_dir / board_id for board_id in ids}
    print(f"boards       {len(ids)}   cables {len(doc.cables)}")
    for board_id in ids:
        view = board_document(doc, board_id)
        print(
            f"  {board_title(doc, board_id)} ({board_id}): {view.board.cols}x{view.board.rows} "
            f"{view.board.material}, {len(view.components)} part(s) -> {folders[board_id]}"
        )
    for cable in doc.cables:
        a, b = connector_of(doc, cable.a), connector_of(doc, cable.b)
        length = "cut to fit" if cable.length_mm is None else f"{cable.length_mm:g} mm"
        print(
            f"cable        {cable.ref}: {board_title(doc, cable.a.board)} {a.ref if a else '?'} -> "
            f"{board_title(doc, cable.b.board)} {b.ref if b else '?'}, "
            f"{len(cable.wires)} wire(s), {length}"
        )

    print("\nthe system's -- the circuit, across every board and cable:")
    _write_schematic(doc, lookup, out_dir, page_size=page_size, title_block=title_block)
    _print_erc(doc, lookup)
    _print_lvs(doc, lookup)

    worst = 0
    for board_id in ids:
        folder = folders[board_id]
        try:
            folder.mkdir(exist_ok=True)
        except OSError as err:
            print(f"CANNOT WRITE {folder}: {err.strerror or err}")
            return 1
        print(f"\n=== {board_title(doc, board_id)} ({board_id}) -> {folder}")
        view = board_document(doc, board_id)
        _describe_board(view)
        status = _run_board(
            view,
            lookup,
            folder,
            system=(doc, board_id),
            page_size=page_size,
            title_block=title_block,
        )
        worst = max(worst, status)
        if status == 2:
            break
    print(f"\noutputs written to {out_dir}")
    del app
    return 1 if worst else 0


def _describe_board(doc: PerfDocument) -> None:
    board = doc.board
    outline = board_outline_mm(board)
    sw, sh = hole_span_mm(board)
    print(f"board        {board.cols}x{board.rows} {board.material}")
    print(f"substrate    {outline.width:.2f} x {outline.height:.2f} mm   (hole span {sw:.2f} x {sh:.2f} mm)")
    print(f"parts        {len(doc.components)}   conductors {len(doc.conductors)}   nets {len(doc.nets)}")


def _write_schematic(
    doc: PerfDocument,
    lookup: FootprintLookup,
    out_dir: Path,
    *,
    page_size: SheetPageSize = "auto",
    title_block: TitleBlock | None = None,
) -> None:
    # --- The schematic, exported. Here rather than left to the GUI because this is the
    # only place the SVG writer, Qt's SVG renderer and a real board meet on all three
    # operating systems: the goldens prove the writer says the same thing everywhere, and
    # this proves what it says can still be turned into a page. It is also the one export
    # that needs no GL, so it runs on the machines where the 3D section does not.
    # Always PAPER ink even when the app window is in Night/dark theme.
    t0 = time.perf_counter()
    drawing = build_schematic(doc, lookup)
    sheet_svg = drawing_to_svg(
        drawing, title=doc.meta.name, ink=PAPER, page_size=page_size, title_block=title_block
    )
    (out_dir / "schematic.svg").write_text(sheet_svg, encoding="utf-8")
    sheet_pdf = svg_to_pdf(
        sheet_svg, out_dir / "schematic.pdf", title=doc.meta.name, page_size=page_size
    )
    sheet_png = svg_to_png(sheet_svg, out_dir / "schematic.png")
    t_sheet = (time.perf_counter() - t0) * 1000
    print()
    print(
        f"schematic    {t_sheet:6.1f} ms   {len(drawing.symbols)} symbol(s), "
        f"{len(drawing.wires)} wire(s), {len(drawing.rails)} rail(s) on a "
        f"{drawing.width:.0f} x {drawing.height:.0f} mm sheet"
    )
    print(f"             schematic.svg, {sheet_pdf.name}, {sheet_png.name}")
    for note in drawing.notes:
        print(f"             note: {note}")


def _write_pinouts(doc: PerfDocument, lookup: FootprintLookup, out_dir: Path) -> None:
    """A pinout card for every part on the board that has one, with the board view's
    drawing of it in the middle -- the card the window shows, in the run's language."""
    written: list[str] = []
    for component in doc.components:
        card = pinout_card_of(component.footprint_id, component.value, lookup)
        if card is None:
            continue
        svg = pinout_svg(
            card, language=guide_language(language()), art=part_art_svg(card, lookup)
        )
        # A reference is anything the builder typed, "SW1/2" among them.
        called = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", component.ref)
        name = f"pinout-{called}.svg"
        (out_dir / name).write_text(svg, encoding="utf-8", newline="\n")
        written.append(name)
    if written:
        print(f"pinouts      {len(written)} -> {', '.join(written)}")


def _print_erc(doc: PerfDocument, lookup: FootprintLookup) -> None:
    # --- ERC first: the circuit, before anything about the board. Each finding is
    # printed, because a circuit error is the one thing in this report the board's own
    # checks below cannot see.
    t0 = time.perf_counter()
    circuit = run_erc(doc, lookup)
    t_erc = (time.perf_counter() - t0) * 1000
    erc_errors = sum(1 for f in circuit if f.severity == "error")
    print(
        f"\nERC          {t_erc:6.1f} ms   {erc_errors} error(s), "
        f"{len(circuit) - erc_errors} warning(s)"
    )
    for finding in circuit:
        print(f"             {finding.severity}: {finding.message}")


def _print_lvs(doc: PerfDocument, lookup: FootprintLookup) -> None:
    t0 = time.perf_counter()
    lvs_result = run_lvs(doc, lookup)
    t_lvs = (time.perf_counter() - t0) * 1000
    s = lvs_result.summary
    print(
        f"LVS          {t_lvs:6.1f} ms   {s.matched_nets}/{s.schematic_nets} net(s) matched, "
        f"{s.opens} open(s), {s.shorts} short(s), {s.physical_nets} physical net(s)"
    )


def _run_board(
    doc: PerfDocument,
    lookup: FootprintLookup,
    out_dir: Path,
    *,
    system: tuple[PerfDocument, str] | None,
    page_size: SheetPageSize = "auto",
    title_block: TitleBlock | None = None,
) -> int:
    """Everything that is one board's, written into ``out_dir``: 0 when it all held, 1 when
    the 1:1 check failed, 2 when 3D failed outright (and the run stops).

    ``system`` is the whole document and this board's id when there are several: the
    system's checks were said once already, and a dry run's "would leave LVS at" is the
    system's LVS with the plan put on this board -- on the board alone, every net that
    leaves it by a cable read as open."""

    def lvs_of(planned: PerfDocument) -> LvsResult:
        if system is None:
            return run_lvs(planned, lookup)
        whole, board_id = system
        return run_lvs(merge_board(whole, board_id, planned), lookup)

    board: Board = doc.board
    outline = board_outline_mm(board)
    w_mm, h_mm = outline.width, outline.height

    scene = BoardScene(doc, lookup, side="top")

    # --- 2D render ---
    # The source rect includes the ruler margin, unlike the print path below: this PNG is
    # a picture OF THE EDITOR, so it should show what the editor shows.
    px_per_mm = 12
    margin = RULER_MARGIN_MM
    src_w, src_h = w_mm + margin + 4, h_mm + margin + 4
    img_w, img_h = int(src_w * px_per_mm), int(src_h * px_per_mm)
    image = QImage(img_w, img_h, QImage.Format.Format_ARGB32)
    image.fill(BACKGROUND)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    source = QRectF(outline.x - margin, outline.y - margin, src_w, src_h)
    t0 = time.perf_counter()
    scene.render(painter, QRectF(0, 0, img_w, img_h), source)
    t_2d = (time.perf_counter() - t0) * 1000
    painter.end()
    out_2d = out_dir / "out_2d.png"
    image.save(str(out_2d))
    print(f"\n2D render    {t_2d:6.1f} ms   -> {out_2d}")
    if scene.pad_grid is not None:
        print(f"pads painted {scene.pad_grid.drawn} of {board.cols * board.rows} (Qt culls the rest)")

    # --- 1:1 scale verification and print sheets ---
    # Built WITHOUT the editor overlays, from the window's own print scene: see
    # view2d.print_scene for why the ratsnest must not reach a sheet someone solders from.
    print_top = print_scene(doc, lookup, "top")

    check = verify_scale(print_top, board)
    print(
        f"\n1:1 check    {check.span_holes} hole(s) at {check.dpi:.0f} dpi: "
        f"expected {check.expected_px:.3f} px, measured {check.measured_px:.3f} px, "
        f"error {check.error_mm * 1000:.2f} um  -> {'PASS' if check.ok else 'FAIL'}"
    )

    pdf_component = export_pdf(board, print_top, out_dir / "board_1to1_component_side.pdf")
    print(f"PDF          {pdf_component.stat().st_size / 1024:.0f} KB -> {pdf_component.name}")
    # A solderless breadboard has no solder side -- the adhesive backing is under it -- so
    # it gets the top sheet alone, as the window's export and MCP's export_pdf decide.
    if is_breadboard(board):
        print("PDF mirrored none: a solderless breadboard has no solder side")
    else:
        print_bottom = print_scene(doc, lookup, "bottom")
        pdf_solder = export_pdf(board, print_bottom, out_dir / "board_1to1_solder_side.pdf", mirrored=True)
        print(f"PDF mirrored {pdf_solder.stat().st_size / 1024:.0f} KB -> {pdf_solder.name}")

    # The schematic is the circuit's: with several boards it was drawn once, for the system.
    if system is None:
        _write_schematic(doc, lookup, out_dir, page_size=page_size, title_block=title_block)

    # --- The board as STEP solids. Like the sheet, it needs no GL, so it is written on
    # every machine -- and it is the only place the writer meets a real board end to end.
    t0 = time.perf_counter()
    step = export_step(doc, lookup, out_dir / "board.step")
    t_step = (time.perf_counter() - t0) * 1000
    print(f"STEP model   {t_step:6.1f} ms   {step.stat().st_size // 1024} KB -> {step.name}")
    t0 = time.perf_counter()
    gerber_pkg = export_gerber_package(doc, lookup, name=doc.meta.name or "board")
    gerber_zip = out_dir / "board_gerber.zip"
    gerber_zip.write_bytes(gerber_pkg.to_zip_bytes())
    t_gerber = (time.perf_counter() - t0) * 1000
    print(
        f"Gerber ZIP   {t_gerber:6.1f} ms   "
        f"{max(1, gerber_zip.stat().st_size // 1024)} KB -> {gerber_zip.name}"
    )
    _write_pinouts(doc, lookup, out_dir)

    if system is None:
        _print_erc(doc, lookup)
    else:
        print()

    # --- DRC / LVS, timed. This is the number that matters for "is DRC fast enough to
    # run after every drag": see the docstring on view2d.BoardScene.mouseReleaseEvent
    # and main.py's on_bus_changed -- DRC runs on drag RELEASE, once, not per frame.
    t0 = time.perf_counter()
    violations = run_drc(doc, lookup)
    t_drc = (time.perf_counter() - t0) * 1000
    # Every "N things" phrase in this report takes "(s)", which is the convention the
    # engine's own describe() functions use and the one most lines here already followed.
    # Four conventions in one console report ("1 errors", "1 open", "connection(s)",
    # conditional-s) read as four programs. The label:value columns above ("parts 16")
    # are labels, not phrases, and stay as they are.
    errors = sum(1 for v in violations if v.severity == "error")
    warns = sum(1 for v in violations if v.severity == "warning")
    print(f"DRC          {t_drc:6.1f} ms   {errors} error(s), {warns} warning(s) ({len(violations)} total)")

    if system is None:
        _print_lvs(doc, lookup)

    # --- Ratsnest and a dry-run autoroute ---
    # Reported but NOT committed: headless mode inspects a document, it does not edit one.
    # The point is to show what routing this board would cost, and to give CI a number that
    # moves when the router's quality changes.
    t0 = time.perf_counter()
    remaining = summarize(ratsnest(doc, lookup))
    t_rats = (time.perf_counter() - t0) * 1000
    print(
        f"ratsnest     {t_rats:6.1f} ms   {remaining.links} connection(s) left across "
        f"{remaining.nets - remaining.closed_nets} open net(s), {remaining.total_length_mm:.0f} mm total"
    )

    if doc.nets and board_joins_holes(doc.board):
        # A stripboard or a breadboard is wired by its own planner -- cuts and links, or
        # jumpers -- and has no routing styles to sweep: the board decides what joins what.
        t0 = time.perf_counter()
        joined = plan_joined_board(doc, lookup)
        t_plan = (time.perf_counter() - t0) * 1000
        print(f"autoroute    {t_plan:6.1f} ms   (dry run, nothing committed)")
        print(f"             {describe_strip_plan(joined)}")
        for strip_problem in joined.problems:
            print(f"  ! {strip_problem.code}: {strip_problem.message}")
        after = lvs_of(joined.document).summary
        print(
            f"             would leave LVS at {after.matched_nets}/{after.schematic_nets} matched, "
            f"{after.opens} open(s), {after.shorts} short(s)"
        )
    elif doc.nets:
        t0 = time.perf_counter()
        plan = plan_autoroute(doc, lookup)
        t_plan = (time.perf_counter() - t0) * 1000
        print(f"autoroute    {t_plan:6.1f} ms   (dry run, nothing committed)")
        print(f"             {describe_plan(plan)}")
        after = lvs_of(plan.document).summary
        print(
            f"             would leave LVS at {after.matched_nets}/{after.schematic_nets} matched, "
            f"{after.opens} open(s), {after.shorts} short(s)"
        )

        # Every style, measured. This is the number CI should watch alongside the placer's:
        # it says whether a style still earns its place, and a change to any cost table
        # shows up here as a different winner rather than as a silently different board.
        t0 = time.perf_counter()
        best = plan_best_autoroute(doc, lookup)
        t_sweep = (time.perf_counter() - t0) * 1000
        print(f"\nstyle sweep  {t_sweep:6.1f} ms   (dry run, nothing committed)")
        for line in describe_best(best).splitlines():
            print(f"             {line}")

    # --- Placement, also a dry run. The number CI should watch is the routing cost
    # before and after: it is the one that says whether the placer is still earning its
    # runtime, and it moves when either the placer or the router changes.
    #
    # Through the planner's worker processes when this machine gets any, as the window's
    # placement does, and the line says which. It is how release.yml knows a frozen
    # bundle can start its workers at all: a pool that cannot start fails here, on the
    # runner, rather than at somebody's first Place on the Board.
    if doc.components:
        t0 = time.perf_counter()
        try:
            placement = plan_placement(
                doc, lookup, mapper=planner_pool.mapper_for(lambda: False)
            )
            # Read before the workers go: a pool that would not start says so here,
            # and the placement above was then made in this process.
            how = planner_pool.describe()
        finally:
            planner_pool.shutdown()
        t_place = (time.perf_counter() - t0) * 1000
        print(f"\nauto-place   {t_place:6.1f} ms   (dry run, nothing committed, {how})")
        print(f"             {describe_placement(placement)}")
        # Without the wires on both sides: the ones laid for the old places lie across the parts
        # in their new ones, which says nothing about the placement.
        stood, placed_errors = (
            sum(1 for v in run_drc(dataclasses.replace(one, conductors=()), lookup) if v.severity == "error")
            for one in (doc, placement.document)
        )
        print(
            f"             HPWL {placement.before.hpwl_mm:.0f} -> {placement.after.hpwl_mm:.0f} mm, "
            f"overlaps {placement.before.overlap_pairs} -> {placement.after.overlap_pairs}, "
            f"DRC errors {stood} -> {placed_errors} before any wire"
        )

    # --- The build guide, written out. This is the project's actual output, so a
    # headless run that renders the board and does not produce it is only testing half
    # the pipeline. In the language the run was started in (--lang, or the environment),
    # the one choice the window would have made.
    options = GuideOptions(language=guide_language(language()))
    guide = build_guide(doc, lookup, options)
    if system is not None and system[0].cables:
        # Every board's guide ends with the system's harness, as in the window and MCP.
        guide = dataclasses.replace(guide, harness=build_harness(system[0], options).cables)
    # Asked once, here, and reused by the 3D stage below. On a machine with no offscreen
    # GL this run reports what it could not draw and still produces every other output,
    # rather than dying halfway through with a crash dump: a headless run is what CI and
    # a bug report both use, and both are worse off if it stops at the first stage that
    # needs a graphics driver.
    can_render_3d = view3d.offscreen_gl_available()
    t0 = time.perf_counter()
    images = view3d.render_step_images(doc, guide, lookup) if can_render_3d else {}
    t_shots = (time.perf_counter() - t0) * 1000
    html = guide_to_html(guide, images)
    (out_dir / "guide.html").write_text(html, encoding="utf-8")
    (out_dir / "guide.json").write_text(guide_to_json(guide), encoding="utf-8")
    (out_dir / "cut_list.csv").write_text(cut_list_to_csv(guide), encoding="utf-8")
    (out_dir / "bom.csv").write_text(bom_to_csv(guide), encoding="utf-8")
    print(f"\nbuild guide  {describe_guide(guide)}")
    off_board = (
        f", {len(guide.lead_list)} to parts off the board" if guide.lead_list else ""
    )
    print(f"             {guide.part_steps} part step(s), {guide.conductor_steps} connection(s), "
          f"{len(guide.cut_list)} wire(s){off_board} -> guide.html")
    # The weight is printed because the images are inlined: the guide has to stay a file
    # somebody opens on a phone, and this is the number that would quietly stop being
    # true.
    print(f"step images  {t_shots:6.1f} ms   {len(images)} render(s), "
          f"guide.html is {len(html.encode('utf-8')) // 1024} KB")
    for warning in guide.warnings:
        print(f"  ! {warning.code}: {warning.message}")

    # --- 3D render, offscreen: the build-guide image path ---
    if not can_render_3d:
        # Said loudly rather than skipped quietly, and NOT an error: nothing is wrong
        # with the document, and every check this run exists to perform has already run.
        # A CI job that prints this is telling you its runner has no GPU, which is worth
        # knowing and is not a regression.
        print("\n3D SKIPPED: no offscreen GL context on this machine (VTK would abort)")
        return 0 if check.ok else 1

    try:
        t0 = time.perf_counter()
        stats = view3d.render_offscreen(doc, lookup, str(out_dir / "out_3d.png"))
        t_3d = (time.perf_counter() - t0) * 1000
        print(f"\n3D offscreen {t_3d:6.1f} ms   -> out_3d.png")
        print(f"actors       {stats['actors']} total for {stats['pads']} pad(s) (instanced)")
        view3d.render_offscreen(doc, lookup, str(out_dir / "out_3d_solder.png"), flipped=True)
        print("             out_3d_solder.png (flipped to the solder side)")
    except Exception as exc:
        print(f"\n3D FAILED: {exc}")
        return 2

    return 0 if check.ok else 1

