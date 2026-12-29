"""Tests for the interface translation (src/perfboard_studio/ui/i18n.py).

A translation catalogue rots in one specific way: the interface changes, the catalogue
does not, and nobody notices until someone runs the application in that language and
finds half a menu in English. So the load-bearing test here is not "does t() return the
Turkish" -- it is test_the_catalogue_names_no_string_the_interface_no_longer_has, which
scans the UI source for every translated literal and fails when the two drift apart.

The other direction is deliberately NOT an error. A string with no translation falls
through to English, because a half-translated interface is usable and a placeholder in
the middle of a menu is not. It is reported as a coverage number instead, so it can be
seen without failing a build over it.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from perfboard_studio.ui.i18n import AVAILABLE, CATALOGUES, TURKISH, bare, language, set_language, t

UI_DIR = Path(__file__).resolve().parents[1] / "src" / "perfboard_studio" / "ui"

#: Every string literal wrapped in t("...") anywhere in the UI.
#:
#: The lookbehind matters more than it looks: without it this also matches the tail of
#: ``by_number.get("1")``, and the engine-purity test below then reports guide.py as
#: translating a string. Caught by that test failing on a file that does no such thing.
#: Both quote styles, because inside an f-string the inner literal has to be the other
#: one -- and a scanner that only saw double quotes reported those strings as stale
#: catalogue entries when they were in use two lines away.
#:
#: ADJACENT LITERALS COUNT AS ONE, because the interface is full of them: a tooltip is a
#: sentence or two and lives in the source as three quoted fragments on three lines. A
#: scanner that only understood a single literal saw every one of those as untranslated
#: AND reported its catalogue key as stale -- so wrapping a tooltip in t() failed the
#: build, and the tooltips stayed English.
_TRANSLATED = re.compile(
    r"""(?<![\w.])t\(\s*((?:(?:"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')\s*)+)\)"""
)


def translated_literals() -> set[str]:
    found: set[str] = set()
    for source in UI_DIR.glob("*.py"):
        if source.name == "i18n.py":
            continue
        for pieces in _TRANSLATED.findall(source.read_text(encoding="utf-8")):
            # Evaluated rather than sliced out: this is what joins the fragments, and it
            # is also the only thing that turns a \n in the source into the newline the
            # catalogue key actually contains.
            found.add(ast.literal_eval(f"({pieces})"))
    return found


def loop_built_labels() -> set[str]:
    """Labels that reach ``t()`` through a variable, so the literal scan cannot see them.

    Derived from the data that builds them rather than listed by hand: a hand-kept list
    would be one more thing to drift, which is the exact failure this file exists to
    catch. The drawing-tool names are the one set with no data structure behind them yet,
    so they are read out of the source that defines them.
    """
    from perfboard_studio.ui.boardcolors import SCHEMES

    # The window, and the inspector, whose net classes are the menu's too.
    source = "\n".join(
        (UI_DIR / name).read_text(encoding="utf-8") for name in ("main.py", "inspector.py")
    )
    tools = set(re.findall(r'\(\s*"[a-z-]+",\s*"((?:[^"\\]|\\.)+)",\s*"(?:[^"\\]|\\.)*",\s*$',
                           source, re.MULTILINE))
    # The (value, label) tables the dialogs build their combo boxes from -- pad shape,
    # pad long axis, board edge. Read from the source for the same reason as above: a
    # hand-kept list is the drift this file exists to catch. Material descriptions match
    # this shape too and are deliberately untranslated, which is harmless -- this set only
    # excuses a catalogue key from needing a literal t("..."), it never demands one.
    # [A-Za-z0-9-] rather than [a-z-]: the material table is keyed "FR4", "FR2", "FR1",
    # and it is translated now -- it was the one combo in Board Setup left in English.
    # Evaluated, as the literal scan is: a label with an escaped quote in it is stored in
    # the source with the backslash and reaches t() without it.
    pairs = {
        ast.literal_eval(f'"{raw}"')
        for raw in re.findall(r'\(\s*"[A-Za-z0-9-]+",\s*"((?:[^"\\]|\\.)+)"\s*\),\s*$',
                              source, re.MULTILINE)
    }
    # Three-element rows of the same shape: the value, the label a dialog shows with the
    # reason attached, and the accelerated one a menu shows. inspector.NET_CLASSES is the
    # only one, and it is one table rather than two on purpose -- see its own comment.
    pairs |= {
        ast.literal_eval(f'"{raw}"')
        for row in re.findall(
            r'\(\s*"[A-Za-z0-9-]+",\s*"((?:[^"\\]|\\.)+)",\s*"((?:[^"\\]|\\.)+)"\s*\),\s*$',
            source,
            re.MULTILINE,
        )
        for raw in row
    }
    # inspector.NET_FACES, whose rows span lines and start with a face or None: imported
    # rather than matched, since it is the table itself that the menus and the form read.
    from perfboard_studio.ui.inspector import NET_FACES

    pairs |= {text for row in NET_FACES for text in row[1:]}
    # Every sentence the engine's descriptions are recognised by (ui/engine_text.py): data,
    # read through ``t(template)`` when one is shown.
    from perfboard_studio.powerup import POWER_NOTES
    from perfboard_studio.quickfix import QUICKFIX_LABELS
    from perfboard_studio.simtraffic import PURPOSES
    from perfboard_studio.ui.engine_text import (
        BUDGET_TEMPLATES,
        FINDING_TEMPLATES,
        TEMPLATES,
        TRAFFIC_TEMPLATES,
    )
    from perfboard_studio.ui.firmwaredialog import PULL_UP_TEMPLATE, SUMMARY_TEMPLATES

    return (
        {scheme.label for scheme in SCHEMES}
        | tools
        | pairs
        | catalog_texts()
        | block_texts()
        | set(SUMMARY_TEMPLATES)
        | {PULL_UP_TEMPLATE}
        | set(QUICKFIX_LABELS)
        | set(POWER_NOTES)
        | set(TEMPLATES)
        | set(FINDING_TEMPLATES)
        | set(BUDGET_TEMPLATES)
        | set(TRAFFIC_TEMPLATES)
        | set(PURPOSES)
    )


def block_texts() -> set[str]:
    """The names and summaries of the circuit blocks the program ships."""
    from perfboard_studio.snippets import BUILTIN_SNIPPETS

    return {text for block in BUILTIN_SNIPPETS for text in (block.name, block.summary)}


def catalog_texts() -> set[str]:
    """What the parts catalog says about each part, which its row and tooltip pass through
    t(): its summary, its check, and its NAME where the name describes the part -- a word
    in lower case, as in "Tactile switch 6x6 mm" -- rather than being a number or a maker's
    product name ("BC547", "Raspberry Pi Pico"), which reads the same in any language."""
    from perfboard_studio.catalog import CATALOG, NOT_OFFERED, NOT_PARTS
    from perfboard_studio.insteadof import REASONS

    described = {
        part.name for part in CATALOG if re.search(r"(?<![A-Za-z])[a-z]{3,}(?![A-Za-z])", part.name)
    }
    # And why it has no JST PH, which the Library says when somebody looks for one.
    refused = {answer.reason for _series, _pitch, answer in NOT_OFFERED}
    refused |= {answer.reason for _called, answer in NOT_PARTS} | REASONS
    return described | refused | {text for part in CATALOG for text in (part.summary, part.check) if text}


#: Catalog summaries and names that read the same in Turkish, and so have no entry: an entry
#: mapped to itself is what ``test_every_catalogue_translates_to_something_different`` refuses.
SAME_IN_TURKISH = {
    "NPN Darlington, 60 V, 5 A",
    "NPN Darlington, 100 V, 5 A",
    "PNP Darlington, 100 V, 5 A",
    "Schottky, 40 V, 1 A",
    "Schottky, 40 V, 3 A",
    "Zener, 12 V, 1 W",
    # A product's own name, "mini" and all.
    "WEMOS D1 mini",
}


def test_every_word_the_catalog_says_about_a_part_is_in_turkish() -> None:
    """A Turkish parts list with an English line under every part is the half-translated
    screen the tooltip test above is about -- and a catalog entry added later would slip in
    exactly that way."""
    missing = sorted(catalog_texts() - set(TURKISH) - SAME_IN_TURKISH)
    assert missing == [], f"catalog text with no Turkish: {missing}"
    unused = sorted(SAME_IN_TURKISH - catalog_texts())
    assert unused == [], f"same-in-Turkish summaries the catalog no longer has: {unused}"


def test_every_circuit_block_is_named_in_every_language() -> None:
    """The Circuit Blocks dialog was translated round its contents: a Turkish window listed
    nine blocks by English names over English descriptions."""
    for code, catalogue in CATALOGUES.items():
        assert sorted(block_texts() - set(catalogue)) == [], code


def test_a_footprint_name_is_unchanged_in_english() -> None:
    """The templates only ever RE-SAY a name. In English that must be the name itself,
    down to the last digit, or the panel would be showing a part the file does not name."""
    from perfboard_studio.footprints import generated_footprint, standard_footprints
    from perfboard_studio.ui.partnames import footprint_label

    names = [footprint.name for footprint in standard_footprints().values()]
    for generated in ("box-4x2-p1-r3-15x10x8", "box-4x2-p1-r3-15x10x8-o2x-1.5", "idc-2x5",
                      "screw-terminal-4", "screw-terminal-4-v"):
        footprint = generated_footprint(generated)
        assert footprint is not None, generated
        names.append(footprint.name)
    assert [footprint_label(name) for name in names] == names


def test_a_footprint_name_keeps_its_numbers_in_turkish() -> None:
    from perfboard_studio.ui.partnames import footprint_label

    set_language("tr")
    assert footprint_label("Resistor (axial, 3-hole span)") == "Direnç (eksenel, 3 delik açıklık)"
    assert (
        footprint_label("Electrolytic capacitor, 6.3 mm dia, 2-hole pitch")
        == "Elektrolitik kondansatör, 6.3 mm çap, 2 delik aralık"
    )
    # A longer phrasing is never claimed by a shorter template that is its prefix.
    assert footprint_label("Screw terminal, 4-way, 5.08 mm pitch") == (
        "Vidalı klemens, 4 yollu, 5.08 mm aralık"
    )
    # A name somebody typed is shown as typed.
    assert footprint_label("Hand-wound choke") == "Hand-wound choke"


@pytest.fixture(autouse=True)
def _english_again():
    """Language is process-wide state, so no test may leave it changed."""
    before = language()
    yield
    set_language(before)


# ---------------------------------------------------------------------------
# The catalogue and the interface may not drift apart
# ---------------------------------------------------------------------------


def test_the_catalogue_names_no_string_the_interface_no_longer_has() -> None:
    """The load-bearing test. A key for a string that has been reworded or removed is a
    translation that will never appear, and nothing else would ever say so."""
    literals = translated_literals()
    for code, catalogue in CATALOGUES.items():
        stale = sorted(set(catalogue) - literals - loop_built_labels())
        assert stale == [], f"{code}: catalogue keys the interface no longer uses: {stale}"


def test_the_drawing_tool_labels_are_still_the_ones_the_catalogue_expects() -> None:
    """The one place the scan cannot see, checked against the source of truth instead."""
    source = (UI_DIR / "main.py").read_text(encoding="utf-8")
    for label in ("&Solder Trace", "&Reinforced Solder Trace", "&Bare Wire",
                  "&Insulated Wire", "&Jumper Over the Parts"):
        assert f'"{label}"' in source, label


#: The strings that read the same in a language, and so have no entry on purpose: a
#: column heading and a tool Turkish borrows as they are, and the product's name.
SAME_IN_BOTH: dict[str, frozenset[str]] = {
    "tr": frozenset({"Net", "Jumper", "KiCad"}),
    # Chinese keeps the entry even when the word is unchanged, so a technical term is
    # visible to the catalogue scan rather than silently absent.
    "zh": frozenset({"KiCad"}),
}


def test_every_translated_string_has_an_entry(capsys) -> None:
    """A missing translation falls through to English rather than crashing, which is the
    right failure at run time and the wrong one to leave unnoticed.

    This used to be a ratio with a floor of 0.97, and at 1082 of 1085 the floor could not
    see a single missing string: the ERC row of the findings panel said "0 error(s) · 0
    warning(s)" in every Turkish window, in the 0.22.0 workflow GIF among them. So the
    slack is now named instead of measured.
    """
    literals = translated_literals()
    for code, catalogue in CATALOGUES.items():
        covered = literals & set(catalogue)
        missing = sorted(literals - covered - SAME_IN_BOTH.get(code, frozenset()))
        print(f"\n{code} covers {len(covered)}/{len(literals)} translated strings")
        assert missing == [], f"strings the {code} window shows in English: {missing}"
    assert literals >= SAME_IN_BOTH["tr"], "a string named as the same in both is no longer used"


#: A user-facing string handed straight to a widget, with no ``t()`` around it.
#:
#: Only the setters whose argument is ALWAYS prose. ``setText`` is deliberately not here:
#: it is the one every status field and every f-string composed of engine output goes
#: through, and a rule that flags those is a rule people turn off.
_UNWRAPPED = re.compile(
    r"""\.(setToolTip|setPlaceholderText|setStatusTip|setHeaderLabels)\(\s*\[?\s*(("(?:[^"\\]|\\.)*")|('(?:[^'\\]|\\.)*'))"""
)

#: Prose has a word in it. Four letters, because the strings that are deliberately left
#: alone are examples of the tool's own vocabulary -- "GND, +5V, OUT…", "R1, C3, U2…",
#: "10k, 100nF, NE555…" -- and the longest alphabetic run in any of them is two. Derived
#: rather than listed, because a hand-kept exception list is the drift this file exists
#: to catch.
_HAS_A_WORD = re.compile(r"[A-Za-z]{4}")


#: Where a sentence reaches the person using the window: the status bar and message boxes.
_MESSAGE_SINKS = frozenset(
    {"showMessage", "critical", "warning", "information", "question", "setInformativeText",
     "setLabelText", "_confirm"}
)


def _untranslated_parts(node: ast.AST) -> list[str]:
    """The literal text in an argument that no ``t()`` reaches -- the parts that stay English."""
    if isinstance(node, ast.Call):
        if getattr(node.func, "id", "") == "t":
            return []
        if isinstance(node.func, ast.Attribute) and node.func.attr == "format":
            return _untranslated_parts(node.func.value) + [
                part for arg in [*node.args, *(k.value for k in node.keywords)]
                for part in _untranslated_parts(arg)
            ]
        return []
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, ast.JoinedStr):
        return [
            part
            for value in node.values
            for part in (
                [value.value] if isinstance(value, ast.Constant)
                else _untranslated_parts(value.value) if isinstance(value, ast.FormattedValue)
                else []
            )
        ]
    if isinstance(node, ast.BinOp):
        return _untranslated_parts(node.left) + _untranslated_parts(node.right)
    if isinstance(node, ast.IfExp):
        return _untranslated_parts(node.body) + _untranslated_parts(node.orelse)
    if isinstance(node, ast.BoolOp):
        return [part for value in node.values for part in _untranslated_parts(value)]
    return []


def test_no_message_is_built_out_of_untranslated_english() -> None:
    """The catalogue scan reads ``t("...")`` literals, so a status line or a dialog built as
    an f-string never entered it: "Cannot place there: ...", "Nothing to route: ...", the
    auto-place confirmation and the About box were English in the Turkish interface with
    nothing to say so. Markup, placeholders and addresses (``github.com/...``, a licence id)
    are not prose; a four-letter word is."""
    offenders: list[str] = []
    for path in sorted(UI_DIR.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
            if name not in _MESSAGE_SINKS:
                continue
            for arg in node.args:
                for part in _untranslated_parts(arg):
                    text = re.sub(r"\S*[./]\S*", " ", re.sub(r"<[^>]*>", " ", part))
                    if re.search(r"[A-Za-z]{4,}", text):
                        offenders.append(f"{path.name}:{node.lineno}: {part.strip()[:70]!r}")
    assert offenders == []


def test_no_tooltip_or_placeholder_is_left_out_of_the_catalogue() -> None:
    """The direction the coverage number cannot see.

    A string never wrapped in ``t()`` is not a missing translation -- it is not in the
    system at all, so it moves no number and nothing reports it. Nearly every tooltip in
    the application was in exactly that state: Turkish menu items with English
    explanations underneath, which is the half a user stops to read.
    """
    offenders: list[str] = []
    for source in sorted(UI_DIR.glob("*.py")):
        if source.name == "i18n.py":
            continue
        text = source.read_text(encoding="utf-8")
        for match in _UNWRAPPED.finditer(text):
            if not _HAS_A_WORD.search(match.group(2)):
                continue
            line = text[: match.start()].count("\n") + 1
            offenders.append(f"{source.name}:{line}: {match.group(2)[:60]}")
    assert offenders == [], "user-facing strings not wrapped in t():\n" + "\n".join(offenders)


def test_every_catalogue_translates_to_something_different() -> None:
    """A key mapped to itself is a translation somebody forgot to finish."""
    #: Acronyms, and the same in both languages. The list stays short on purpose:
    #: everything else that comes out identical is a translation somebody started and
    #: did not finish, which is the whole thing this catches.
    #:
    #: Turkish: "3D" was "3B" on the toolbar alone while every menu, dialog and the README
    #: said "3D" -- one view, two names. "1 net" is "1 net" in Turkish too. "ERC / DRC /
    #: LVS" was here until the panel was called Problems. File ▸ Export ▸ "3D Model
    #: (STEP)" is the same words in Turkish under a submenu that already says "Dışa
    #: Aktar". "1 jumper" is "1 jumper" too, now that the planners count instead of saying
    #: "(s)", and "1 pin" is "1 pin", as the wire's Properties counts the pins it lies
    #: over. "Via" stays "via", as the build guide says it: one word per concept.
    #:
    #: Chinese borrows technical vocabulary more freely still -- a menu that says "LED" or
    #: "3D" is saying the right thing -- and its list holds only those two, because every
    #: other entry equal to its English is a translation not yet made.
    same_on_purpose = {
        "tr": [
            "3D", "3D &Model (STEP)…", "I2C / SPI", "LED", "Via", "{count} jumper", "{count} net",
            "{count} pin", "{count} via",
        ],
        "zh": ["3D", "I2C / SPI", "LED", "{percent}%"],
    }
    for code, catalogue in CATALOGUES.items():
        same = sorted(key for key, value in catalogue.items() if key == value)
        assert same == same_on_purpose[code], f"{code} has untranslated entries: {same}"


def test_accelerators_survive_translation() -> None:
    """Qt's & marks the keyboard accelerator. A translation that loses it loses the
    keyboard shortcut with it, silently."""
    for code, catalogue in CATALOGUES.items():
        for key, value in catalogue.items():
            if "&" in key:
                assert "&" in value, f"{code}: {key!r} lost its accelerator"


def test_no_two_entries_in_a_menu_claim_the_same_accelerator() -> None:
    """Two items with the same & letter in one menu means one of them cannot be reached."""
    from collections import Counter

    groups = {
        # The menu bar itself. Turkish had three menus on Y (Yerleştir, Yol, Yardım) and
        # two on Z (Düzen, Çiz), so Alt+Y reached one of three at random.
        "menu bar": ["&File", "&Edit", "&Circuit", "&Board", "&Wiring", "&View", "&Help"],
        "file": ["&Home", "New &Project…", "&New Board", "New Board from This &Design…",
                 "Same &Layout on a Solderable Breadboard…", "&Open…", "Open P&roject…",
                 "Open Recen&t", "Open E&xample", "&Save", "Save &As…", "Save Pro&ject",
                 "Autosave to the &File", "Reload from Dis&k", "&Import from KiCad…",
                 "&Export", "&Quit"],
        "export": ["&Build Guide…", "&Schematic…", "1:1 &PDF (component side + solder side)…",
                   "Board Ima&ge (PNG)…", "3D S&napshot…", "3D &Model (STEP)…",
                   "PCB &Fabrication Files (Gerber)…",
                   "&KiCad Netlist (.net)…", "SP&ICE Netlist (.cir)…"],
        "help": ["Help for What's Under the &Pointer", "What's &This?", "&Glossary…",
                 "Getting Started T&our", "What &Moved in 0.23",
                 "&Keyboard Shortcuts…", "Check for &Updates…",
                 "Check Automatically at &Startup", "&About Perfboard Studio"],
        "edit": ["&Undo", "&Redo", "Hist&ory…", "Cop&y", "&Paste", "Dupl&icate", "Select &All",
                 "Rotate &Clockwise",
                 "Rotate Counter-clock&wise", "&Mirror", "Move to &Solder Side",
                 "Toggle &Lock", "Alig&n on Board", "&Delete",
                 "Proper&ties…", "C&hange Part…", "Add La&bel…", "&Go to Part…"],
        # The nets and the sheet, one menu since the menus follow the steps.
        "circuit": ["Add Pa&rt…", "&Connect Two Pins", "&New Net…", "&Add Pins to Net",
                    "&Finish Adding Pins", "&Edit Net…", "&Disconnect Selected Pins",
                    "De&lete Net", "Drawing &Tools", "R&otate", "Fl&ip",
                    "Remo&ve from the Design", "Align and Distri&bute", "Ren&umber Parts", "Find a Fault…",
                    "In&sert Circuit Block…", "Save Selection as Circuit Bloc&k…", "Si&mulate…",
                    "Arran&ge the Sheet", "Fit the S&heet", "Float the &Panel"],
        "align": ["Align &Left", "Align &Right", "Align &Top", "Align &Bottom",
                  "Distribute &Horizontally", "Distribute &Vertically"],
        "board": ["&Design the Board…", "&Add Board", "Board &Features…", "Rena&me Board…", "Cas&e and Drill Template…",
                  "Add &Cable…", "&Place on the Board",
                  "&Rearrange Parts", "&Try Another Arrangement"],
        # Drawing a connection by hand and having it drawn, in one menu.
        "wiring": ["&Solder Trace", "&Reinforced Solder Trace", "&Bare Wire",
                   "&Insulated Wire", "&Jumper Over the Parts", "C&ut Strip",
                   "Sto&p the Current Tool", "&Auto-wire Everything", "Auto-wire the S&election",
                   "Wiring St&yle", "When a Trace Must &Cross", "Wire S&hape",
                   "Wire on Both &Faces",
                   "Redo All &Wiring", "Redo Wiring of the Se&lection",
                   "Strai&ghten All Bent Wires",
                   "Remove Ou&t-of-Date Wiring", "Remo&ve All Wiring…", "Co&mpare With Before"],
        # View is the longest menu and the one the three panel toggles joined; it had a
        # clash in each language before it was listed here.
        "view": ["Show &Board", "Show &Schematic", "Show &3D View", "Show B&uild Guide",
                 "Show &Library", "Show &Nets", "Show &Problems", "Show P&arts",
                 "BOM and W&ires…", "Par&ts on Hand…", "Board Analyti&cs…", "Wor&kspace Layout",
                 "&Reset the Panel Layout", "&Fit Board", "&Zoom In", "Zoom &Out",
                 "Sho&w on the Board", "Measure &Distance", "E&xploded View",
                 "X-Ray 3D Bodi&es", "Show &Height Limit Plane",
                 "Reset 3D Ca&mera", "Settin&gs…"],
        "workspace layout": ["&Single View (Tabbed)", "Schematic + &Board",
                             "Board + &3D View", "Bench Mode (&Guide + 3D)"],
        # What View held of the window's preferences, in Settings now (ui/settings.py) and in
        # a menu of their own the palette walks.
        "settings": ["Lan&guage", "&Theme", "R&educe Motion", "Board &Colour", "Start on &Home"],
        "show on the board": ["Show &Missing Connections", "Show Hole &Addresses",
                              "Sho&w Pin Names", "Show Part Val&ues",
                              "Show Labels on &the Board", "Show Problem Mar&ks",
                              "&Copper on the Far Side",
                              "&Net Names on Wires", "Parts &Off the Board",
                              "Net Spotli&ght"],
        "theme": ["&Dark", "&Light"],
        # Route ▸ Preferred Connection. Five items in one submenu, and the one place in the
        # application where a user picks between whole routing strategies -- so an
        # unreachable item here costs them a strategy, not a shortcut.
        "routing style": ["&Try each and keep the best", "&Solder trace where possible",
                          "&Balanced", "&Wire where possible",
                          "Bend component &legs where possible"],
        "crossings": ["&Hop over it with a short jumper", "Make the whole connection one &wire",
                      "&Never use wire; leave it unwired"],
        "wire shape": ["&Straight (no bends)", "Straight or single &L-bend (max 1 bend)",
                       "Along the &grid (multi-bend)"],
        # The sheet's three context menus (`MainWindow.sheet_menu`). The pin entry is not a
        # fourth menu -- a pin is always on a symbol, so "Disconnect ..." sits on top of the
        # symbol's list and shares its letters. The two last entries are alternatives
        # rather than neighbours, and they are still given different letters: which of them
        # appears depends on which list the part is in, and a letter that moved with it
        # would be a letter nobody could learn.
        "sheet symbol": ["&Disconnect {pin} from {net}", "&Properties…", "Re&name…",
                         "D&uplicate", "&Arrange This Symbol", "&Mount on the Panel",
                         "Take &off the Board", "&Remove from the Design"],
        "sheet net": ["Re&name Net…", "Net &Class", "Net &Face", "&Edit Net…", "De&lete Net"],
        "sheet net class": ["&Signal", "&Ground", "&Power"],
        "net face": ["&Either", "&Component Side", "&Solder Side"],
        "sheet": ["&Add Part…", "Arran&ge the Sheet", "Fit the S&heet"],
        "mouse wheel": ["&Zooms", "&Scrolls (Ctrl+Wheel Zooms)"],
    }
    # English too: it is no catalogue, and its letters went unchecked -- Solder Trace and
    # Stop the Current Tool were both S, Show Board and Show Build Guide both B.
    for name, keys in groups.items():
        for code, catalogue in {"en": {}, **CATALOGUES}.items():
            letters = [
                catalogue.get(key, key).split("&", 1)[1][0].lower()
                for key in keys
                if "&" in catalogue.get(key, key)
            ]
            clashes = [letter for letter, n in Counter(letters).items() if n > 1]
            assert not clashes, f"{code} {name} menu: duplicate accelerators {clashes}"


# ---------------------------------------------------------------------------
# Selection
# ---------------------------------------------------------------------------


def test_english_is_the_source_language_and_needs_no_catalogue() -> None:
    set_language("en")
    assert t("&File") == "&File"
    assert "en" not in CATALOGUES


def test_the_turkish_interface_has_one_word_for_each_thing() -> None:
    """Route and Trace were both "Yol" -- a menu and a drawing tool named alike -- the
    Autoroute button read "Oto-yol", which is a motorway, and the rest said "route et" half
    in English. Then routing was "yönlendirmek", which is "routing" calqued and reads as
    "steering" to anybody who has not designed a PCB; it is "kablolamak" now, the everyday
    word for wiring, and a trace is still a "lehim yolu", everywhere."""
    assert [value for value in TURKISH.values() if "route" in value.lower()] == []
    # One place must say the old word: the card that tells somebody who knew 0.22 where its
    # Route menu went names that menu by the name 0.22 gave it (ui/whatsnew.py).
    names_the_old_menu = {"Route ▸ Autoroute All Nets → Wiring ▸ Auto-wire Everything"}
    assert [
        value for key, value in TURKISH.items()
        if "yönlendir" in value.lower() and key not in names_the_old_menu
    ] == []
    assert TURKISH["&Wiring"].replace("&", "") != TURKISH["&Solder Trace"].replace("&", "")
    assert "Kablola" in TURKISH["Auto-wire"]


def test_turkish_translates() -> None:
    set_language("tr")
    assert t("&File") == "&Dosya"
    assert t("Mounting holes") == "Montaj delikleri"


def test_chinese_translates() -> None:
    set_language("zh")
    assert t("&File") == "文件(&F)"
    assert t("Mounting holes") == "安装孔"


def test_an_untranslated_string_falls_through_to_english() -> None:
    set_language("tr")
    assert t("a string nobody has translated") == "a string nobody has translated"


def test_an_unknown_language_falls_back_rather_than_failing() -> None:
    """A misspelled environment variable must not stop the application starting."""
    assert set_language("klingon") == "en"
    assert t("&File") == "&File"


def test_a_regional_code_selects_its_base_language() -> None:
    assert set_language("tr_TR") == "tr"
    assert set_language("tr-TR.UTF-8") == "tr"
    assert set_language("zh_CN") == "zh"
    assert set_language("zh-CN.UTF-8") == "zh"


def test_the_environment_variable_is_consulted(monkeypatch) -> None:
    monkeypatch.setenv("PERFBOARD_STUDIO_LANG", "zh")
    assert set_language(None) == "zh"


def test_an_explicit_choice_beats_the_environment(monkeypatch) -> None:
    monkeypatch.setenv("PERFBOARD_STUDIO_LANG", "tr")
    assert set_language("en") == "en"


def test_the_command_line_flag_is_parsed_both_ways() -> None:
    from perfboard_studio.ui.main import _language_argument

    assert _language_argument(["perfboard-studio", "--lang", "tr"]) == "tr"
    assert _language_argument(["perfboard-studio", "--lang=tr"]) == "tr"
    assert _language_argument(["perfboard-studio", "board.perf"]) is None
    # A trailing --lang with nothing after it must not raise.
    assert _language_argument(["perfboard-studio", "--lang"]) is None


def test_the_language_is_not_taken_for_a_file_to_open() -> None:
    """``--lang tr board.perf`` opened a file called "tr" and exited: the path list took
    every argument not starting with ``--``, and the flag's value does not."""
    from perfboard_studio.ui.main import _document_arguments

    assert _document_arguments(["perfboard-studio", "--lang", "tr", "board.perf"]) == ["board.perf"]
    assert _document_arguments(["perfboard-studio", "board.perf", "--lang", "tr"]) == ["board.perf"]
    assert _document_arguments(["perfboard-studio", "--lang=tr", "board.perf"]) == ["board.perf"]
    assert _document_arguments(["perfboard-studio", "--lang", "tr"]) == []
    assert _document_arguments(["perfboard-studio", "--lang"]) == []


def test_the_headless_run_does_not_take_the_language_for_a_file_either(
    tmp_path, monkeypatch, capsys
) -> None:
    """The same bug, in the run that kept its own copy of the rule: ``--headless --lang tr
    board.perf`` looked for a document called "tr". Asked for a board that is not there,
    so it stops at the first line instead of rendering anything."""
    from PySide6.QtWidgets import QApplication

    from perfboard_studio.ui.headless import headless

    QApplication.instance() or QApplication([])
    monkeypatch.chdir(tmp_path)
    missing = tmp_path / "board.perf"

    assert headless(["--lang", "tr", str(missing)]) == 1
    printed = capsys.readouterr().out
    assert f"document     {missing}" in printed
    assert "no such file: tr" not in printed


def test_available_lists_exactly_what_can_be_selected() -> None:
    assert set(AVAILABLE) == {"en", *CATALOGUES}


# ---------------------------------------------------------------------------
# Choosing the language from inside the application
# ---------------------------------------------------------------------------


@pytest.fixture
def stored_language(tmp_path, monkeypatch):
    """A settings store of our own. The real one is the user's registry."""
    from PySide6.QtCore import QSettings

    from perfboard_studio.ui import main as main_module

    store = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr(main_module, "app_settings", lambda: store)
    return store


def test_the_stored_choice_is_used_when_nothing_overrides_it(stored_language, monkeypatch) -> None:
    """The language could only be chosen by an environment variable or a command-line
    flag -- which is to say, not by anybody running the application normally."""
    from perfboard_studio.ui.main import LANGUAGE_KEY, _preferred_language

    monkeypatch.delenv("PERFBOARD_STUDIO_LANG", raising=False)
    stored_language.setValue(LANGUAGE_KEY, "tr")

    assert _preferred_language(["perfboard-studio"]) == "tr"


def test_the_flag_beats_the_variable_which_beats_the_stored_choice(
    stored_language, monkeypatch
) -> None:
    """An environment variable is set for this run; a menu choice was made for every run."""
    from perfboard_studio.ui.main import LANGUAGE_KEY, _preferred_language

    stored_language.setValue(LANGUAGE_KEY, "tr")
    monkeypatch.setenv("PERFBOARD_STUDIO_LANG", "en")

    # None hands the question to set_language, which is the one place that reads the
    # variable -- so the two cannot disagree about precedence.
    assert _preferred_language(["perfboard-studio"]) is None
    assert _preferred_language(["perfboard-studio", "--lang", "tr"]) == "tr"


def test_nothing_stored_and_nothing_set_asks_the_system(stored_language, monkeypatch) -> None:
    from perfboard_studio.ui.main import _preferred_language

    monkeypatch.delenv("PERFBOARD_STUDIO_LANG", raising=False)

    assert _preferred_language(["perfboard-studio"]) is None


# ---------------------------------------------------------------------------
# What is deliberately not translated
# ---------------------------------------------------------------------------


def test_a_label_out_of_its_menu_drops_its_access_key_whole() -> None:
    """Chinese adds the key's letter behind the words, and taking out only the ampersand
    left it there: the wiring styles read "均衡(B)" in a list no key reaches."""
    assert bare("&Balanced") == "Balanced"
    assert bare("Kes && Yap&ıştır") == "Kes & Yapıştır"
    assert bare("删除(&D)") == "删除"
    assert bare("导出(&E)…") == "导出…"
    assert bare("Fit (100%)") == "Fit (100%)", "brackets of the words' own stay"
    keyed = [label for label in CATALOGUES["zh"].values() if re.search(r"\(&\w\)", label)]
    assert keyed
    assert not [label for label in keyed if re.search(r"\(\w\)", bare(label))]


def test_a_thing_has_one_name_in_turkish() -> None:
    """A net is "net", a pad "ped", a part "parça" and a package "kılıf" everywhere. The
    design summary called a net "ağ" and a part "bileşen", and three hints a pad "pad"."""
    other_names = (
        ("net", r"\bağ(?:ı|ın|lar\w*)?\b"),
        ("pad", r"\bpad(?:'\w+|ler\w*)?\b"),
        ("", r"\bbileşen"),
        ("package", r"\bpaket(?!le)"),
    )
    found = [
        (english, turkish)
        for english, turkish in TURKISH.items()
        for thing, name in other_names
        if re.search(rf"\b{thing}", english, re.IGNORECASE) and re.search(name, turkish, re.IGNORECASE)
    ]
    assert not found, found


def test_hole_addresses_and_rule_ids_are_not_translated() -> None:
    """The addresses are the tool's vocabulary and are the same in every language; the
    rule ids are identifiers that appear in saved files and in MCP output."""
    set_language("tr")
    for untouchable in ("A1", "C7", "AC12", "solder-trace-proximity", "component-off-board"):
        assert t(untouchable) == untouchable


def test_the_engine_carries_no_translation_calls() -> None:
    """The engine has no UI dependency, and its DRC and LVS messages are compared byte
    for byte against golden fixtures dumped from the reference implementation. A
    translation call in there would break the differential proof."""
    engine = Path(__file__).resolve().parents[1] / "src" / "perfboard_studio"
    for source in engine.glob("*.py"):
        text = source.read_text(encoding="utf-8")
        assert "from .ui" not in text, f"{source.name} imports the UI"
        assert not _TRANSLATED.search(text), f"{source.name} translates a string"


def test_the_history_s_two_buttons_say_a_whole_word() -> None:
    """"Geri al:" once stood before the name of a step, and then alone on a button."""
    for said in CATALOGUES.values():
        for key in ("Undo", "Redo"):
            assert said[key] == bare(said["&" + key]).split("(")[0].strip(), said[key]
