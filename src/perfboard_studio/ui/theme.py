"""Application chrome: the tokens, and the one stylesheet and palette made from them.

Kept apart from ``view2d``'s theme block on purpose, because the two answer different
questions. ``view2d`` colours a PHYSICAL OBJECT -- FR4 green, tinned copper, solder grey --
and those colours are chosen to look like the thing on the bench, and to keep conductor
kinds apart at a glance. This file colours the APPLICATION, and its only job is to stay
out of the way: a board is the brightest, most saturated thing on screen, and every panel
around it is deliberately dimmer so the eye lands on the work rather than on the furniture.

Qt's default light chrome around a dark board is what made the promoted prototype look
unfinished -- a bright grey dock beside a dark viewport reads as two applications stapled
together.

THE TOKENS ARE NAMED BY ROLE, never by shade, so a theme is one instance of ``Tokens`` and
changing a colour renames nothing. Two themes exist, chosen on 2026-10-28 from three
candidates rendered on the real window: the dark one is the default, and the light one is
offered in View > Theme. Every surface the window draws -- menus, docks, trees, inputs,
buttons, tooltips -- is styled by ``stylesheet(tokens)`` and ``palette(tokens)``, set once
on the APPLICATION by ``apply``, over Fusion. It used to be a stylesheet on the main window
over the platform's own style, and everything the stylesheet did not name drew natively:
on Windows the dock tabs, every search field and every check box were light Windows 11
widgets in a dark window, and a dialog with no parent got no theme at all.

THE THEME STARTS FROM THE ENVIRONMENT OR THE STORED CHOICE, and switches live from
View > Theme or the header button without restarting: ``apply(app, tokens)`` updates
``ACTIVE``, the application palette, the stylesheet, the elevated shadows and every
registered listener in place. The variable beats the View menu's stored choice, which
beats the default; the suite sets the variable in ``tests/conftest.py``, so what a
developer chose in their own window never changes what the tests measure.
"""

from __future__ import annotations

import atexit
import gc
import os
import shutil
import sys
import tempfile
import weakref
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast

from PySide6.QtCore import QEvent, QObject, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QImage,
    QKeyEvent,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QDockWidget,
    QGroupBox,
    QLabel,
    QMenu,
    QMenuBar,
    QMessageBox,
    QProxyStyle,
    QPushButton,
    QStyle,
    QStyleHintReturn,
    QStyleOption,
    QTabBar,
    QWidget,
)


@dataclass(frozen=True, slots=True)
class Tokens:
    """One theme. Every colour, size and radius the chrome uses, and nothing else."""

    #: "dark" or "light": what the View menu stores and the variable names.
    name: str
    # Surfaces, from the furniture to what floats on it.
    bg_app: str  # the gutter between panels, the status bar
    bg_surface: str  # panels, toolbars, docks, dialogs
    bg_raised: str  # menus, tooltips, popovers
    bg_subtle: str  # quiet fills: alternate rows
    bg_hover: str
    bg_pressed: str
    bg_input: str
    #: The soft square a part's picture sits on in a list: a black TO-92 drawn straight
    #: on the dark panel was a hole in the row.
    icon_tile: str
    # Lines.
    border: str  # the hairline between regions
    border_strong: str  # the edge of an input, a button, a raised surface
    # Text, in three strengths, and on the accent.
    text: str
    text_secondary: str
    text_tertiary: str  # placeholders, column headers, disabled
    text_on_accent: str
    # The one accent: the primary action, the current step, what is selected.
    accent: str
    accent_hover: str
    accent_pressed: str
    accent_subtle: str  # a selected row, a checked tool
    accent_text: str  # the accent as text or as an icon on a surface
    # Status.
    danger: str
    warning: str
    success: str
    danger_subtle: str
    warning_subtle: str
    success_subtle: str
    # The canvases: what is AROUND the board and UNDER the drawing, never the board itself.
    canvas: str
    canvas_ruler: str
    canvas_ruler_major: str
    sheet_paper: str
    sheet_ink: str
    sheet_ink_dim: str
    sheet_grid_major: str
    sheet_body: str  # inside a symbol's body, and a net name's flag
    sheet_selected: str
    sheet_note: str
    #: Alternate rows in trees and lists. They help on a dark surface, where the row
    #: boundaries disappear, and are noise on a light one.
    zebra: bool
    #: Text on a warning or danger fill -- a badge, the Next button with a problem. White
    #: on the dark theme's amber reads at under 2:1 and on its red at 3.3:1.
    text_on_status: str
    #: How dark what floats casts its shadow, out of 255 (``elevate``).
    shadow_alpha: int


#: The default. Today's dark blue-grey, cleaned up: one surface step fewer, three strengths
#: of text instead of two, and the accent kept, so the window is recognisably itself.
#: The canvas and the sheet are ONE near-black: the board's background was #12131a and the
#: sheet's #161a21, two blacks side by side with nothing to say for the difference. The
#: board's is the one kept, because the 2D render golden is drawn on it.
DARK = Tokens(
    name="dark",
    icon_tile="#2b313e",
    bg_app="#14161b",
    bg_surface="#1b1e25",
    bg_raised="#242833",
    bg_subtle="#1f232b",
    bg_hover="#272b36",
    bg_pressed="#2e3340",
    bg_input="#15171c",
    border="#2a2f3a",
    border_strong="#363c4a",
    text="#e4e7ee",
    text_secondary="#a0a8b8",
    text_tertiary="#818a9f",
    text_on_accent="#ffffff",
    accent="#4c9dff",
    accent_hover="#66abff",
    accent_pressed="#3a87e6",
    accent_subtle="#1e3452",
    accent_text="#7db8ff",
    danger="#ef5b5f",
    warning="#e5a840",
    success="#4cc160",
    danger_subtle="#3a1f24",
    warning_subtle="#3a2f1c",
    success_subtle="#1c3323",
    canvas="#12131a",
    canvas_ruler="#8b93a7",
    canvas_ruler_major="#d3d9e8",
    sheet_paper="#12131a",
    sheet_ink="#c8d0de",
    sheet_ink_dim="#7d8698",
    sheet_grid_major="#2c3749",
    sheet_body="#202736",
    sheet_selected="#f0f3f8",
    sheet_note="#9aa6ba",
    zebra=True,
    text_on_status="#1b1e25",
    shadow_alpha=120,
)

#: The light theme: white panels on a pale gutter, a light grey canvas round the board and
#: the sheet as paper -- dark ink on near-white, which is what a schematic is. The status
#: colours and the tertiary text are darker than in the rendered candidate, which put a
#: warning in the status bar at 3.4:1. Text, secondary text, the accent and the status
#: colours read at 4.5:1 or better on every panel surface, as in the dark theme
#: (``tests/test_theme.py``).
LIGHT = Tokens(
    name="light",
    icon_tile="#ebedf1",
    bg_app="#ececef",
    bg_surface="#ffffff",
    bg_raised="#ffffff",
    bg_subtle="#f6f6f8",
    bg_hover="#f1f1f4",
    bg_pressed="#e6e6ea",
    bg_input="#ffffff",
    border="#e4e4e8",
    border_strong="#d3d3d9",
    text="#18181b",
    text_secondary="#5a5a66",
    text_tertiary="#6f6f7a",
    text_on_accent="#ffffff",
    accent="#2563eb",
    accent_hover="#1d55d6",
    accent_pressed="#1a47b8",
    accent_subtle="#e7eefd",
    accent_text="#1d4fd0",
    danger="#c42727",
    warning="#9a5a00",
    success="#147a3c",
    danger_subtle="#fdeaea",
    warning_subtle="#fdf3e1",
    success_subtle="#e6f5ec",
    canvas="#e3e5e9",
    canvas_ruler="#7f8492",
    canvas_ruler_major="#3b3f4a",
    sheet_paper="#fdfdfc",
    sheet_ink="#2a2c33",
    sheet_ink_dim="#666a76",
    sheet_grid_major="#d8dce5",
    sheet_body="#edf1f7",
    sheet_selected="#111114",
    sheet_note="#6b7080",
    zebra=False,
    text_on_status="#ffffff",
    shadow_alpha=46,
)

THEMES: dict[str, Tokens] = {DARK.name: DARK, LIGHT.name: LIGHT}
DEFAULT_THEME = DARK.name

#: The View menu's choice, in ``main.app_settings()``'s store, beside the language.
THEME_KEY = "session/theme"
#: Set for one run, so it beats the stored choice -- the language's precedence.
THEME_VARIABLE = "PERFBOARD_STUDIO_THEME"

#: Net classes, ONE colour each, read by the ratsnest on the board and by the sheet alike.
#: They differed -- power was orange on the board and amber on the sheet, signal two
#: different blues -- so one net was two colours a panel apart, and the sheet's power was
#: the warning colour as well. They are the same in every theme, because the ratsnest is
#: drawn on the board, which does not change with the theme; these are the board's, which
#: also read on both sheets.
NET_COLOURS: dict[str, str] = {
    "ground": "#7f8794",
    "power": "#e0723c",
    "signal": "#3fa9d4",
}

#: Marks drawn ON the board -- what is selected, what is under the pointer, where a part
#: being placed would land -- sit on FR4 green, phenolic brown or a breadboard's white in
#: every theme. They are chosen against the board rather than against the window, so they
#: do not follow the theme: the light theme's accent is one FR4 green barely shows.
CANVAS_SELECTED = "#4c9dff"
CANVAS_HOVER = CANVAS_SELECTED
CANVAS_GHOST_VALID = CANVAS_SELECTED
CANVAS_ERROR = "#e5484d"
CANVAS_GHOST_INVALID = CANVAS_ERROR
#: Something allowed that deserves a look before the click: a wire drawn along another.
CANVAS_WARNING = "#e5a840"
#: A finding's mark (``findingmarks``): the edge that keeps it off whatever it stands on, and
#: the sign in a red one. An amber one's sign is the edge's colour.
CANVAS_MARK_EDGE = "#12151b"
CANVAS_MARK_SIGN = "#ffffff"
#: How heavy those marks are: COSMETIC pixels, the same on screen at every zoom. In
#: millimetres a 0.22 mm outline was 0.4 px zoomed out and 6 px zoomed in, and never the
#: same weight twice. Hover is the lighter of the two, so the two never read alike.
CANVAS_HOVER_WIDTH_PX = 1.0
CANVAS_SELECTED_WIDTH_PX = 2.0

# Type: one face, two weights, and these sizes (px). The body is what Windows has always
# drawn at 9 pt; 13 px was tried in the rendered candidates and cost the toolbar five of
# its labels.
FONT_PX = 12
CAPTION_PX = 11
#: A paragraph that leads: the empty window's guidance.
LEAD_PX = 13
#: The build guide's two buttons at the bench (``ui/benchguide.py``).
BENCH_PX = 14
#: The bench's headline and which way round a part goes, read from across it.
BENCH_TITLE_PX = 22
BENCH_POLARITY_PX = 15
TITLE_PX = 18
SEMIBOLD = 600

# Shape.
RADIUS_SM = 4
RADIUS_MD = 6
RADIUS_LG = 8

#: The spacing scale (px). Every padding and margin in the stylesheet is one of these.
SPACE = {"2xs": 2, "xs": 4, "sm": 6, "md": 8, "lg": 12, "xl": 16, "2xl": 24}

#: A docked panel is a card on the window's gutter (``card``): this much gutter round
#: it, and this round a corner.
CARD_GUTTER = SPACE["md"]
#: The picture on a view's tab, and so what is inside every tab over a card.
TAB_PX = 16
RADIUS_CARD = 10


def chosen_theme(environ: Mapping[str, str], stored: object) -> Tokens:
    """The variable, then the stored choice, then the default. Anything unknown is skipped."""
    for name in (environ.get(THEME_VARIABLE), stored):
        if isinstance(name, str) and name in THEMES:
            return THEMES[name]
    return THEMES[DEFAULT_THEME]


def _stored_choice() -> object:
    """The View menu's choice. The same store as ``main.app_settings()``, which this module
    cannot import -- a test holds the two to one organisation and application name."""
    from PySide6.QtCore import QSettings

    return QSettings("Perfboard Studio", "Perfboard Studio").value(THEME_KEY)


def _choose() -> Tokens:
    if os.environ.get(THEME_VARIABLE) in THEMES:
        # Not reading the store at all when the variable answers, so a run that names its
        # theme -- every test run -- never touches the user's settings.
        return chosen_theme(os.environ, None)
    return chosen_theme(os.environ, _stored_choice())


#: The theme currently in force. Updated live by ``apply``.
ACTIVE: Tokens = _choose()

#: Listeners notified after ``apply`` switches ``ACTIVE`` (canvas colour tables, etc.).
_listeners: list[Callable[[Tokens], None]] = []

#: Floating widgets whose drop shadow tracks ``ACTIVE.shadow_alpha``.
_elevated: weakref.WeakSet[QWidget] = weakref.WeakSet()


def on_change(callback: Callable[[Tokens], None]) -> None:
    """Register ``callback`` to run whenever ``apply`` switches the active theme."""
    if callback not in _listeners:
        _listeners.append(callback)


Role = Literal["text", "secondary", "tertiary", "accent", "danger", "warning", "success"]


def colour(role: Role, tokens: Tokens | None = None) -> str:
    """The colour a piece of TEXT takes for its role, as a hex string."""
    active = ACTIVE if tokens is None else tokens
    return {
        "text": active.text,
        "secondary": active.text_secondary,
        "tertiary": active.text_tertiary,
        "accent": active.accent_text,
        "danger": active.danger,
        "warning": active.warning,
        "success": active.success,
    }[role]


def ink(text: str, role: Role) -> str:
    """Rich text in a role's colour. A label's own colour is ``tone``; this is for a part
    of one, where only a span can say it."""
    return f'<span style="color:{colour(role)}">{text}</span>'


def restyle(widget: QWidget) -> None:
    """Have the stylesheet look at ``widget`` again after one of its properties changed."""
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


def tone(widget: QWidget, role: Role | None) -> None:
    """Colour a widget's text by role through the stylesheet (``[tone="..."]``)."""
    widget.setProperty("tone", role or "")
    restyle(widget)


Variant = Literal["primary", "link", "card", "danger"]


def elevate(widget: QWidget) -> None:
    """A soft shadow under something that FLOATS over the canvas -- the board's tools, the
    selection bar -- which a stylesheet cannot draw. Only there: a docked panel is level with
    its neighbours and is told apart from them by a hairline."""
    from PySide6.QtWidgets import QGraphicsDropShadowEffect

    shadow = QGraphicsDropShadowEffect(widget)
    shadow.setBlurRadius(18.0)
    shadow.setOffset(0.0, 4.0)
    shadow.setColor(QColor(0, 0, 0, ACTIVE.shadow_alpha))
    widget.setGraphicsEffect(shadow)
    _elevated.add(widget)


def card(dock: QDockWidget) -> None:
    """Draw a docked panel as a card standing on the gutter rather than a region ruled off
    by hairlines -- the look the user picked from three rendered candidates ("Kartlar").

    The dock keeps its widget: the card is a property the stylesheet draws
    (``*[card="true"]``) and a margin round it, so ``dock.widget()`` is still the panel
    every caller holds, and ``restoreState`` sees the docks it always saw. A dock whose
    widget is replaced is carded again after it."""
    inner = dock.widget()
    if inner is None:
        return
    dock.setContentsMargins(CARD_GUTTER, 0, CARD_GUTTER, CARD_GUTTER)
    inner.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    inner.setProperty("card", True)
    inset = SPACE["xs"]
    inner.setContentsMargins(inset, inset, inset, inset)
    restyle(inner)


def variant(widget: QWidget, name: Variant | None) -> None:
    """A button's kind -- the one accent-filled action on a surface, a destructive answer,
    or a link -- or a card: a raised surface with a hairline edge, for a frame that groups."""
    widget.setProperty("variant", name or "")
    restyle(widget)


def mark_destructive(box: QMessageBox) -> None:
    """Draw a message box's destructive answers -- Delete, Don't Save, Discard It -- as
    such: outlined in the danger colour. Enter stays on the safe answer, which keeps the
    accent as the box's default.

    The safe default used to be the only button that looked like anything, so "Delete"
    sat beside a blue Cancel looking like the lesser choice. Chosen 2026-11-03 from four
    candidates rendered on the real boxes (a red fill, a red outline with the default only
    ringed, and this). Every box that offers a DestructiveRole button calls this once,
    before it is shown; ``test_theme`` reads the sources for one that does not.
    """
    for button in box.buttons():
        if box.buttonRole(button) == QMessageBox.ButtonRole.DestructiveRole:
            variant(button, "danger")
            if isinstance(button, QPushButton):
                button.setAutoDefault(False)


def size(widget: QWidget, px: int) -> None:
    """Set a widget's text to one of the type scale's sizes, keeping its face."""
    face = widget.font()
    face.setPixelSize(px)
    widget.setFont(face)


def heading(text: str) -> str:
    """A title inside rich text, where a whole-label size cannot reach."""
    return f'<span style="font-size:{TITLE_PX}px; font-weight:{SEMIBOLD}">{text}</span>'


def mono_font(base: QFont) -> QFont:
    """The face for identifiers a person copies character by character."""
    result = QFont(base)
    result.setFamilies(["Cascadia Mono", "Consolas", "DejaVu Sans Mono", "Menlo"])
    result.setStyleHint(QFont.StyleHint.Monospace)
    return result


def stylesheet(k: Tokens, arrows: Mapping[str, str] | None = None) -> str:
    """The ONE stylesheet. Every colour in it is a token and every length a scale step.

    ``arrows`` are the images ``_arrow_images`` wrote; without them the boxes keep the
    arrows Fusion gives them."""
    s = SPACE
    alternate = k.bg_subtle if k.zebra else k.bg_surface
    tones = "\n".join(
        f'QWidget[tone="{role}"] {{ color: {colour(role, k)}; }}'
        for role in ("text", "secondary", "tertiary", "accent", "danger", "warning", "success")
    )
    return f"""
QWidget {{
    background: {k.bg_surface};
    color: {k.text};
}}
QMainWindow {{ background: {k.bg_app}; }}
/* The gutter the panels stand on as cards (``card``): wide enough to read as a gap,
   and the handle a panel is resized by. */
QMainWindow::separator {{ background: {k.bg_app}; width: {CARD_GUTTER}px; height: {CARD_GUTTER}px; }}
QLabel {{ background: transparent; }}
{tones}
{_box_arrows(arrows) if arrows else ''}

QMenuBar {{
    background: {k.bg_surface};
    border-bottom: 1px solid {k.border};
    padding: {s["2xs"]}px {s["sm"]}px;
}}
QMenuBar::item {{
    padding: {s["xs"]}px {s["md"]}px;
    border-radius: {RADIUS_SM}px;
    color: {k.text_secondary};
}}
QMenuBar::item:selected {{ background: {k.bg_hover}; color: {k.text}; }}
QMenu {{
    background: {k.bg_raised};
    border: 1px solid {k.border_strong};
    border-radius: {RADIUS_LG}px;
    padding: {s["xs"]}px;
}}
QMenu::item {{
    padding: {s["sm"]}px {s["2xl"]}px {s["sm"]}px {s["lg"]}px;
    border-radius: {RADIUS_SM}px;
}}
QMenu::item:selected {{ background: {k.bg_hover}; }}
QMenu::item:disabled {{ color: {k.text_tertiary}; }}
QMenu::separator {{ height: 1px; background: {k.border}; margin: {s["xs"]}px {s["md"]}px; }}

QToolButton {{
    background: transparent;
    border: none;
    border-radius: {RADIUS_SM}px;
    padding: {s["2xs"]}px {s["xs"]}px;
}}
QToolButton:hover {{ background: {k.bg_hover}; }}
QToolButton:pressed {{ background: {k.bg_pressed}; }}
/* The Medinstech mark on Home and in About: a picture that is a link, so no hover plate. */
QToolButton#brandLink, QToolButton#brandLink:hover, QToolButton#brandLink:pressed {{
    background: transparent;
    border: none;
    padding: 0px;
}}
/* A button whose hover wash eases in and out (ui/hover.py) paints the wash itself, under
   its own drawing, so the sheet stands its hover down. Pressed and checked stay here. */
QToolButton[fade="true"]:hover {{ background: transparent; }}
QToolButton[fade="true"]:pressed {{ background: {k.bg_pressed}; }}
/* One choice of a row in Properties -- a net's Class and Face, a part's rotation: the chosen
   one is marked, or the row the Face note explains showed no face at all. */
QToolButton[segment="true"]:checked {{
    background: {k.accent_subtle};
    color: {k.accent_text};
    font-weight: {SEMIBOLD};
}}

QToolBar {{
    background: {k.bg_surface};
    border: none;
    border-bottom: 1px solid {k.border};
    padding: {s["xs"]}px {s["md"]}px;
    spacing: {s["2xs"]}px;
}}
QToolBar QToolButton {{
    background: transparent;
    color: {k.text_secondary};
    border: none;
    padding: {s["xs"]}px {s["md"]}px;
    border-radius: {RADIUS_MD}px;
}}
QToolBar QToolButton:hover {{ background: {k.bg_hover}; color: {k.text}; }}
QToolBar QToolButton:pressed {{ background: {k.bg_pressed}; }}
QToolBar QToolButton:checked {{ background: {k.accent_subtle}; color: {k.accent_text}; }}
QToolBar QToolButton:disabled {{ color: {k.text_tertiary}; }}
QToolButton::menu-button {{
    background: transparent;
    border: none;
    width: {s["lg"]}px;
}}
QToolButton[popupMode="1"] {{ padding-right: {s["xl"]}px; }}
QToolBar#headerToolbar {{ border: 0; padding: 0; spacing: 0; }}
QToolBar::separator {{ width: 1px; background: {k.border}; margin: {s["md"]}px {s["sm"]}px; }}

QDockWidget {{
    background: {k.bg_app};
    color: {k.text_secondary};
    font-weight: {SEMIBOLD};
    titlebar-close-icon: none;
    titlebar-normal-icon: none;
}}
QDockWidget::title {{
    background: {k.bg_app};
    padding: {s["md"]}px {s["lg"]}px {s["xs"]}px {s["lg"]}px;
    /* Left-aligned: a centred dock title over a wide panel reads as a heading for the
       whole window rather than a label for the panel it belongs to. */
    text-align: left;
}}
*[card="true"] {{
    background: {k.bg_surface};
    border: 1px solid {k.border};
    border-radius: {RADIUS_CARD}px;
}}
QTabBar {{ background: {k.bg_app}; }}
QTabBar::tab {{
    background: {k.bg_app};
    color: {k.text_tertiary};
    padding: {s["sm"]}px {s["lg"]}px;
    border: none;
    border-top: 2px solid transparent;
}}
QTabBar::tab:selected {{
    background: {k.bg_surface};
    color: {k.text};
    border-top: 2px solid {k.accent};
}}
QTabBar::tab:hover:!selected {{ color: {k.text}; }}
/* The tabs of a group of panels -- Library, Parts, Nets; Board, Schematic, 3D -- are pills
   on the gutter: a tab bar QMainWindow puts over a dock group is its own child. */
QMainWindow > QTabBar {{ background: transparent; qproperty-drawBase: 0; }}
QMainWindow > QTabBar::tab {{
    background: transparent;
    color: {k.text_secondary};
    border: 1px solid transparent;
    border-radius: {RADIUS_MD}px;
    /* As tall with a picture on it as without: the cards under two rows start on one line. */
    min-height: {TAB_PX}px;
    padding: {s["xs"] + 1}px {s["lg"]}px;
    margin: {s["sm"]}px {s["2xs"]}px {s["sm"]}px 0px;
}}
/* Over the card's edge, not the gutter's. */
QMainWindow > QTabBar::tab:first {{ margin-left: {CARD_GUTTER}px; }}
QMainWindow > QTabBar::tab:only-one {{ margin-left: {CARD_GUTTER}px; }}
QMainWindow > QTabBar::tab:selected {{ background: {k.bg_raised}; color: {k.text}; border: 1px solid {k.border_strong}; font-weight: {SEMIBOLD}; }}
QMainWindow > QTabBar::tab:hover:!selected {{ background: {k.bg_hover}; color: {k.text}; }}

QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit, QTextEdit {{
    background: {k.bg_input};
    border: 1px solid {k.border_strong};
    border-radius: {RADIUS_MD}px;
    padding: {s["xs"]}px {s["md"]}px;
    selection-background-color: {k.accent_subtle};
    selection-color: {k.text};
}}
QLineEdit:hover, QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover {{
    border-color: {k.text_tertiary};
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus,
QPlainTextEdit:focus, QTextEdit:focus {{ border-color: {k.accent}; }}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {{
    color: {k.text_tertiary};
}}
QComboBox QAbstractItemView {{
    background: {k.bg_raised};
    border: 1px solid {k.border_strong};
    border-radius: {RADIUS_MD}px;
    padding: {s["xs"]}px;
    selection-background-color: {k.accent_subtle};
    selection-color: {k.text};
}}

QPushButton {{
    background: {k.bg_surface};
    color: {k.text};
    border: 1px solid {k.border_strong};
    border-radius: {RADIUS_MD}px;
    padding: {s["sm"]}px {s["lg"]}px;
}}
QPushButton[compact="true"] {{
    padding: {s["xs"] + 1}px {s["md"]}px;
}}
QToolButton[boxed="true"] {{
    background: {k.bg_surface};
    color: {k.text};
    border: 1px solid {k.border_strong};
    border-radius: {RADIUS_MD}px;
    padding: {s["xs"] + 1}px {s["sm"]}px;
}}
QToolButton[boxed="true"]:hover {{ background: {k.bg_hover}; }}
QToolButton[boxed="true"]:pressed {{ background: {k.bg_pressed}; }}
QToolButton[boxed="true"]:disabled {{ color: {k.text_tertiary}; }}
QToolButton#alignMenuBtn {{
    padding-right: {s["xl"]}px;
}}
QToolButton#alignMenuBtn::menu-indicator {{
    subcontrol-origin: padding;
    subcontrol-position: center right;
    right: {s["sm"]}px;
}}
QPushButton:hover {{ background: {k.bg_hover}; }}
QPushButton:pressed {{ background: {k.bg_pressed}; }}
QPushButton:focus {{ border-color: {k.accent}; }}
QPushButton:disabled {{ color: {k.text_tertiary}; }}
QPushButton:default, QPushButton[variant="primary"] {{
    background: {k.accent};
    color: {k.text_on_accent};
    border: 1px solid {k.accent};
}}
/* Semibold for the variant only. Qt measures a button with its font as no pseudo-state
   has it, so a :default drawn semibold was measured regular and lost a letter at each
   end -- "pen the Guide", "ecide Later". A property is applied when the button is
   polished, before it is measured. */
QPushButton[variant="primary"] {{ font-weight: {SEMIBOLD}; }}
/* The build guide's Back and "Done, next", read from across a bench. A size set on the
   button itself is lost to the rule above, which sets the font. */
QPushButton[bench="true"] {{ font-size: {BENCH_PX}px; }}
QPushButton:default:hover, QPushButton[variant="primary"]:hover {{
    background: {k.accent_hover};
    border-color: {k.accent_hover};
}}
QPushButton:default:pressed, QPushButton[variant="primary"]:pressed {{
    background: {k.accent_pressed};
    /* Pressed in: the label sinks a pixel, and the button keeps its size. */
    padding-top: {s["sm"] + 1}px;
    padding-bottom: {s["sm"] - 1}px;
}}
/* With nothing to do it is as quiet as any other: it kept its blue, and an empty
   simulation offered a bright Pause that no click answered. */
QPushButton:default:disabled, QPushButton[variant="primary"]:disabled {{
    background: {k.bg_surface};
    color: {k.text_tertiary};
    border-color: {k.border_strong};
}}
/* A destructive answer (mark_destructive): outlined in the danger colour, never filled,
   so the safe default beside it keeps the one accent. */
QPushButton[variant="danger"] {{
    background: {k.bg_surface};
    color: {k.danger};
    border: 1px solid {k.danger};
    font-weight: {SEMIBOLD};
}}
QPushButton[variant="danger"]:hover {{ background: {k.danger_subtle}; }}
QPushButton[variant="danger"]:focus {{ border-color: {k.accent}; }}
QPushButton:flat, QPushButton[variant="link"] {{ background: transparent; border: none; }}
QPushButton[variant="link"] {{
    color: {k.text_secondary};
    text-align: left;
    padding: {s["2xs"]}px {s["xs"]}px;
    text-decoration: underline;
}}
QPushButton[variant="link"]:hover {{ color: {k.accent_text}; }}
/* The shell, by name: ux's header, step bar, floating tools, problems drawer and
   properties panel. Their widgets carry the names and properties; the look lives here. */
QWidget#header {{ background: {k.bg_surface}; border-bottom: 1px solid {k.border}; }}
/* Over Home it stands where the steps were, and must not paint over the line under them. */
QWidget#headerGap {{ background: transparent; }}
/* Home (ui/home.py): a sidebar of doors and places beside a page ruled as a blueprint,
   which the page's containers let show through. */
QWidget[clear="true"] {{ background: transparent; }}
QFrame#homeSide {{ background: {k.bg_surface}; border: none; border-right: 1px solid {k.border}; }}
QPushButton#homeDoor {{ text-align: left; padding: {s["sm"] + 1}px {s["lg"]}px; font-size: {FONT_PX}px; }}
QPushButton#homeDoor[variant="primary"]:pressed {{
    padding-top: {s["sm"] + 2}px;
    padding-bottom: {s["sm"]}px;
}}
QPushButton#homeImport {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: {RADIUS_MD}px;
    color: {k.text_secondary};
    text-align: left;
    padding: {s["xs"] + 2}px {s["md"]}px;
}}
QPushButton#homeImport:hover {{ background: {k.bg_hover}; color: {k.text}; }}
QPushButton#homeImport:focus {{ border-color: {k.accent}; }}
QFrame#homeSideRule {{ background: {k.border}; border: none; }}
QPushButton#homeNav {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: {RADIUS_MD}px;
    color: {k.text_secondary};
    text-align: left;
    padding: {s["sm"]}px {s["md"]}px;
}}
QPushButton#homeNav:hover {{ background: {k.bg_hover}; color: {k.text}; }}
QPushButton#homeNav:checked {{ background: {k.accent_subtle}; color: {k.accent_text}; font-weight: {SEMIBOLD}; }}
QPushButton#homeNav:focus {{ border-color: {k.accent}; }}
QFrame#homeLast, QFrame#homeFirstRun {{
    background: {k.bg_surface};
    border: 1px solid {k.border_strong};
    border-radius: {RADIUS_CARD}px;
}}
QLabel#homeCaption {{
    background: {k.accent_subtle};
    color: {k.accent_text};
    border-radius: {RADIUS_LG}px;
    padding: 2px {s["md"] + 2}px;
    font-size: {CAPTION_PX}px;
    font-weight: {SEMIBOLD};
}}
QLabel#homeMetaChip {{
    background: {k.bg_subtle};
    color: {k.text_secondary};
    border: 1px solid {k.border};
    border-radius: {RADIUS_SM + 2}px;
    padding: 2px {s["md"]}px;
    font-size: {CAPTION_PX}px;
}}
QLabel#homeStepCurrent {{
    background: {k.accent_subtle};
    color: {k.accent_text};
    border-radius: 9px;
    padding: 1px {s["sm"] + 1}px;
    font-weight: {SEMIBOLD};
}}
QFrame#homeStepRule {{ background: {k.border_strong}; border: none; }}
QFrame#homeStepRule[done="true"] {{ background: {k.success}; }}
QPushButton#homeContinue {{ padding: {s["sm"] + 1}px {s["xl"] + 4}px; }}
QLabel#homeStartBadge {{
    background: {k.accent_subtle};
    color: {k.accent_text};
    border-radius: 9px;
    padding: 2px {s["md"]}px;
    font-size: {CAPTION_PX}px;
    font-weight: {SEMIBOLD};
}}
QPushButton#homeCard {{
    background: {k.bg_surface};
    border: 1px solid {k.border};
    border-radius: {RADIUS_LG}px;
}}
QPushButton#homeCard:hover {{
    background: {k.bg_raised};
    border-color: {k.accent};
}}
QPushButton#homeCard:focus {{
    border-color: {k.accent};
}}
QLabel#schematicSummary {{
    background: {k.bg_subtle};
    color: {k.text_secondary};
    border-bottom: 1px solid {k.border};
    padding: {s["xs"] + 1}px {s["lg"]}px;
    font-size: {CAPTION_PX}px;
}}
QFrame#customPartPreviewCard {{
    background: {k.bg_subtle};
    border: 1px solid {k.border};
    border-radius: {RADIUS_CARD}px;
}}
QFrame#customPartIdBar {{
    background: {k.bg_input};
    border: 1px solid {k.border};
    border-radius: {RADIUS_MD}px;
}}
QLabel#customPartSection {{
    color: {k.text_tertiary};
    font-size: {CAPTION_PX}px;
    font-weight: {SEMIBOLD};
}}
QPushButton#customPartPreset {{
    background: {k.bg_subtle};
    color: {k.text_secondary};
    border: 1px solid {k.border};
    border-radius: 10px;
    padding: 2px {s["md"]}px;
    font-size: {CAPTION_PX}px;
}}
QPushButton#customPartPreset:hover {{
    background: {k.accent_subtle};
    border-color: {k.accent};
    color: {k.accent_text};
}}
QLabel#customPartChip {{
    background: {k.bg_surface};
    color: {k.text_secondary};
    border: 1px solid {k.border};
    border-radius: {RADIUS_SM + 2}px;
    padding: 2px {s["md"]}px;
    font-size: {CAPTION_PX}px;
}}
QLabel#headerTitle {{ color: {k.text}; font-weight: {SEMIBOLD}; }}
QLabel#headerPlace {{ color: {k.text_secondary}; }}
QLabel#headerAppName {{ color: {k.text}; font-weight: {SEMIBOLD}; }}
QToolButton#headerQuick {{ color: {k.text_secondary}; padding: 3px 8px; }}
QToolButton#headerQuick:hover, QToolButton#headerTheme:hover {{ color: {k.text}; }}
/* A newer release exists: a pill in the header and a card on Home, both in the accent. */
QPushButton#headerUpdate {{
    background: {k.accent};
    color: {k.text_on_accent};
    border: none;
    border-radius: 11px;
    padding: {s["2xs"]}px {s["md"]}px;
    font-weight: {SEMIBOLD};
}}
QPushButton#headerUpdate:hover {{ background: {k.accent_hover}; }}
QFrame#homeUpdate {{
    background: {k.accent_subtle};
    border: 1px solid {k.accent};
    border-radius: {RADIUS_LG}px;
}}
QFrame#homeUpdate QLabel {{ background: transparent; border: none; }}
QToolButton#headerUnsaved {{
    color: {k.warning};
    background: transparent;
    border: none;
    text-decoration: underline;
}}
/* The header's search: a quiet field that opens the command palette, not a button. */
QPushButton#headerSearch {{
    background: {k.bg_input};
    color: {k.text_tertiary};
    border: 1px solid {k.border};
    border-radius: {RADIUS_MD}px;
    padding: {s["xs"]}px {s["md"]}px;
    text-align: left;
    min-width: 220px;
}}
/* Over Home, where the search stands alone in the middle of the row. */
QPushButton#headerSearch[span="wide"] {{ min-width: 380px; }}
QPushButton#headerSearch[span="mid"] {{ min-width: 240px; }}
/* Narrow: the magnifier alone, so the step bar keeps the current step's name. */
QPushButton#headerSearch[narrow="true"] {{ min-width: 0px; padding: {s["xs"]}px {s["sm"]}px; }}
QPushButton#headerSearch:hover {{
    background: {k.bg_hover};
    border-color: {k.border_strong};
    color: {k.text_secondary};
}}
QFrame#commandPalette QLineEdit {{
    background: transparent;
    border: none;
    font-size: {LEAD_PX + 3}px;
    padding: 10px {s["sm"]}px;
}}
QFrame#commandPalette QListView {{ background: transparent; border: none; padding: {s["xs"]}px 0px; }}
QFrame#commandPalette QListView::item {{
    padding: {s["sm"]}px {s["md"]}px;
    border-radius: {RADIUS_SM}px;
}}
QFrame#commandPalette QListView::item:selected {{ background: {k.accent_subtle}; color: {k.text}; }}
/* Settings (ui/settings.py): the categories on a quiet column, the page on the surface. */
QDialog#settingsDialog {{ background: {k.bg_surface}; }}
QFrame#settingsSidebar {{ background: {k.bg_subtle}; border-right: 1px solid {k.border}; }}
QLabel#settingsTitle {{ font-size: {LEAD_PX + 2}px; font-weight: {SEMIBOLD}; color: {k.text}; padding: 0px {s["2xs"]}px; }}
QLineEdit#settingsSearch {{ padding: {s["sm"]}px {s["sm"]}px; }}
QListWidget#settingsNav {{ background: transparent; border: none; outline: none; }}
QListWidget#settingsNav::item {{
    padding: {s["sm"]}px {s["md"]}px;
    margin: 1px 0px;
    border-radius: {RADIUS_MD}px;
    color: {k.text_secondary};
}}
QListWidget#settingsNav::item:hover {{ background: {k.bg_hover}; color: {k.text}; }}
QListWidget#settingsNav::item:selected {{ background: {k.accent_subtle}; color: {k.text}; }}
QLabel#settingsHint {{ font-size: {CAPTION_PX}px; color: {k.text_tertiary}; }}
QScrollArea#settingsPage, QWidget#settingsBody {{ background: {k.bg_surface}; }}
QLabel#settingsHeading {{ font-size: {TITLE_PX}px; font-weight: {SEMIBOLD}; color: {k.text}; }}
QLabel#settingsAbout {{ color: {k.text_tertiary}; padding-top: {s["2xs"]}px; }}
QFrame#settingsRow {{ border-bottom: 1px solid {k.border}; }}
QFrame#settingsRow[last="true"] {{ border-bottom: none; }}
QLabel#settingsRowTitle {{ font-size: {LEAD_PX}px; font-weight: {SEMIBOLD}; color: {k.text}; }}
QLabel#settingsWhy {{ color: {k.text_tertiary}; }}
QLabel#settingsCaption {{ font-size: {CAPTION_PX - 1}px; font-weight: {SEMIBOLD}; color: {k.text_tertiary}; }}
QLabel#settingsChip {{
    background: {k.accent_subtle};
    color: {k.accent_text};
    font-size: {CAPTION_PX}px;
    border-radius: {RADIUS_LG}px;
    padding: 1px {s["md"]}px;
}}
QFrame#settingsSegments {{
    background: {k.bg_subtle};
    border: 1px solid {k.border};
    border-radius: {RADIUS_MD + 1}px;
}}
QPushButton#settingsSegment {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: {RADIUS_MD}px;
    padding: {s["xs"]}px {s["lg"]}px;
    color: {k.text_secondary};
    min-width: 0px;
}}
QPushButton#settingsSegment:hover {{ color: {k.text}; }}
QPushButton#settingsSegment:checked {{
    background: {k.bg_raised};
    border-color: {k.border_strong};
    color: {k.text};
    font-weight: {SEMIBOLD};
}}
QComboBox#settingsDropdown {{ min-width: 220px; }}
/* A heading inside a menu (settings.section): quiet capitals over the items it names. */
QLabel#menuSection {{
    font-size: {CAPTION_PX - 1}px;
    font-weight: {SEMIBOLD};
    color: {k.text_tertiary};
    padding: {s["sm"]}px {s["lg"]}px {s["2xs"]}px {s["lg"]}px;
    background: transparent;
}}
QWidget#workflowBar QToolButton {{
    background: transparent;
    border: none;
    border-radius: 13px;
    padding: 3px 6px;
    color: {k.text_secondary};
}}
QWidget#workflowBar QToolButton:hover {{ background: {k.bg_hover}; }}
QWidget#workflowBar QToolButton[status="done"] {{ color: {k.text_secondary}; }}
QWidget#workflowBar QToolButton[status="current"] {{ color: {k.text}; font-weight: {SEMIBOLD}; }}
QWidget#workflowBar QToolButton[status="problem"] {{ color: {k.danger}; font-weight: {SEMIBOLD}; }}
QWidget#workflowBar QToolButton[status="todo"] {{ color: {k.text_tertiary}; }}
QPushButton[variant="primary"][problem="true"] {{
    background: {k.warning};
    border-color: {k.warning};
    color: {k.text_on_status};
}}
QFrame[floating="true"] {{
    background: {k.bg_raised};
    border: 1px solid {k.border_strong};
    border-radius: {RADIUS_CARD}px;
}}
QFrame[floating="true"] QToolButton {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: {RADIUS_MD}px;
    padding: {s["xs"] + 1}px;
}}
QFrame[floating="true"] QToolButton:hover {{ background: {k.bg_hover}; }}
QFrame[floating="true"] QToolButton:checked {{ background: {k.accent_subtle}; color: {k.accent_text}; border: 1px solid {k.accent}; }}
QFrame[floating="true"] QFrame[separator="true"] {{
    background: {k.border_strong};
    border: none;
}}
QFrame[floating="true"] QToolButton[popupMode="2"] {{
    padding-right: {s["xl"] + 2}px;
}}
QLabel#toastMessage {{
    background: transparent;
    color: {k.text};
    font-size: 12px;
}}
QPushButton#toastAction {{
    background: {k.accent_subtle};
    color: {k.accent_text};
    border: none;
    border-radius: {RADIUS_SM}px;
    padding: 3px 9px;
    font-size: 11px;
    font-weight: {SEMIBOLD};
}}
QPushButton#toastAction[toastKind="success"] {{
    background: {k.success_subtle};
    color: {k.success};
}}
QPushButton#toastAction[toastKind="warning"] {{
    background: {k.warning_subtle};
    color: {k.warning};
}}
QPushButton#toastAction[toastKind="danger"] {{
    background: {k.danger_subtle};
    color: {k.danger};
}}
QPushButton#toastAction:hover {{ background: {k.bg_hover}; }}
QToolButton#toastClose {{
    background: transparent;
    border: none;
    color: {k.text_tertiary};
    font-size: 14px;
    border-radius: {RADIUS_SM}px;
}}
QToolButton#toastClose:hover {{ background: {k.bg_hover}; color: {k.text}; }}
/* Two answers in one hairline frame on a canvas's bar (canvastools.TwoWaySwitch), the one
   in force marked as a segment is -- at the same weight, so the pill does not change width
   as it is switched. */
QFrame[switch="true"] {{
    background: transparent;
    border: 1px solid {k.border};
    border-radius: {RADIUS_MD}px;
}}
QFrame[switch="true"] QToolButton {{ padding: {s["2xs"]}px {s["xs"]}px; }}
QFrame[switch="true"] QToolButton:checked {{ font-weight: normal; }}
QWidget#problemsBar {{ background: {k.bg_surface}; border-top: 1px solid {k.border}; }}
QLabel#problemsBadge[tone="danger"], QLabel#problemsBadge[tone="warning"] {{
    border-radius: 8px;
    font-weight: {SEMIBOLD};
}}
QLabel#problemsBadge[tone="danger"] {{ background: {k.danger}; color: {k.text_on_status}; }}
QLabel#problemsBadge[tone="warning"] {{ background: {k.warning}; color: {k.text_on_status}; }}
QFrame#fwProgBanner[status="ok"] {{
    background: {k.success_subtle};
    border: 1px solid {k.success};
    border-radius: {RADIUS_MD}px;
}}
QFrame#fwProgBanner[status="warn"] {{
    background: {k.warning_subtle};
    border: 1px solid {k.warning};
    border-radius: {RADIUS_MD}px;
}}
QFrame#fwProgBanner QLabel {{
    background: transparent;
    color: {k.text};
}}
QPlainTextEdit#fwCodeView {{
    background: {k.bg_input};
    border: 1px solid {k.border};
    border-radius: {RADIUS_MD}px;
    padding: {s["sm"]}px;
}}
QWidget#propertiesPanel {{ background: {k.bg_surface}; }}
QFrame#stepStatusCard, QFrame#stepControlsCard {{
    background: {k.bg_subtle};
    border: 1px solid {k.border};
    border-radius: {RADIUS_LG}px;
}}
QFrame#stepStatusCard QLabel, QFrame#stepControlsCard QLabel {{
    background: transparent;
}}
/* Named with its card, or the card's own rule for labels takes the badge's ground away. */
QFrame#stepStatusCard QLabel#stepBadge {{
    background: {k.accent_subtle};
    color: {k.accent_text};
    border-radius: 9px;
    padding: 2px {s["md"]}px;
    font-size: {CAPTION_PX}px;
    font-weight: {SEMIBOLD};
}}
QPushButton#stepCardNext {{
    background: {k.accent_subtle};
    color: {k.accent_text};
    border: 1px solid {k.accent};
    font-weight: {SEMIBOLD};
}}
QPushButton#stepCardNext:hover {{
    background: {k.accent};
    color: {k.text_on_accent};
}}
QPushButton#stepCardNext:pressed {{
    background: {k.accent_pressed};
    color: {k.text_on_accent};
}}
QLabel#libraryPlaceHint {{
    background: {k.bg_subtle};
    color: {k.text_tertiary};
    border: 1px solid {k.border};
    border-radius: {RADIUS_MD}px;
    padding: {s["xs"] + 1}px {s["md"]}px;
    font-size: {CAPTION_PX}px;
}}
QLabel#libraryPlaceHint[armed="true"] {{
    background: {k.accent_subtle};
    color: {k.text};
    border-color: {k.accent};
}}
/* The answers stand in one frame, sunk like a field: it is one control (ui/forms.py). */
QFrame[segments="true"] {{
    background: {k.bg_input};
    border: 1px solid {k.border_strong};
    border-radius: {RADIUS_MD}px;
}}
/* Narrow at the sides: three answers in a row have to fit the panel it opens at. */
QFrame[segments="true"] QToolButton[segment="true"] {{ min-height: 18px; padding-left: 1px; padding-right: 1px; }}
QToolButton#sectionToggle {{
    background: transparent;
    border: none;
    color: {k.text};
    font-weight: {SEMIBOLD};
    padding: {s["xs"]}px 0;
    text-align: left;
}}
QToolButton#sectionToggle:hover {{ color: {k.accent_text}; }}
QLabel#statusKeys {{ color: {k.text_tertiary}; }}
QTableView {{ gridline-color: {k.border}; }}
QListView#boardChoices::item {{
    border: 2px solid transparent;
    border-radius: {RADIUS_LG}px;
    padding: {s["sm"]}px;
}}
QListView#boardChoices::item:selected {{ background: transparent; border-color: {k.accent}; color: {k.text}; }}
/* The panel's title, the first thing on its card. */
QLabel[role="caption"] {{
    color: {k.text};
    font-size: {LEAD_PX}px;
    font-weight: {SEMIBOLD};
}}

QWidget[variant="card"] {{
    background: {k.bg_raised};
    border: 1px solid {k.border};
    border-radius: {RADIUS_LG}px;
}}

/* Rearrange's cards over the board (ui/arrangements.py). The one on the board below is
   the accent's, as a current step is; the banner is the accent's edge while it shows an
   arrangement the board does not have yet, and quiet on the board as it is. */
QFrame#arrangements {{ background: {k.bg_surface}; border-bottom: 1px solid {k.border}; }}
QLabel#arrangementsHeading {{ color: {k.text}; font-weight: {SEMIBOLD}; }}
QScrollArea#arrangementsScroll {{ background: transparent; border: none; }}
QFrame#arrangementCard {{
    background: {k.bg_raised};
    border: 1px solid {k.border};
    border-radius: {RADIUS_LG}px;
}}
QFrame#arrangementCard:hover {{ border-color: {k.border_strong}; }}
QFrame#arrangementCard[current="true"] {{
    background: {k.accent_subtle};
    border: 2px solid {k.accent};
}}
QFrame#arrangementCard QLabel {{ background: transparent; border: none; }}
QLabel#arrangementTitle {{ color: {k.text}; font-weight: {SEMIBOLD}; }}
QLabel#arrangementBadge {{
    background: {k.accent};
    color: {k.text_on_accent};
    border-radius: {RADIUS_SM}px;
    padding: 0px {s["xs"]}px;
    font-size: {CAPTION_PX}px;
}}
QFrame#arrangementBanner {{
    background: {k.bg_subtle};
    border: 1px solid {k.border};
    border-radius: {RADIUS_LG}px;
}}
QFrame#arrangementBanner[preview="true"] {{ background: {k.bg_raised}; border-color: {k.accent}; }}
QFrame#arrangementBanner QLabel {{ background: transparent; border: none; color: {k.text}; }}
/* The board while it shows an arrangement it does not have yet. */

/* The update strip above the board: news, not a question. */
QFrame#updateBar {{ background: {k.bg_subtle}; border-bottom: 1px solid {k.border}; }}
QFrame#updateBar QLabel#updateHeadline {{ color: {k.text}; font-weight: {SEMIBOLD}; }}
QFrame#updateBar QLabel#updateDetail {{ color: {k.text_secondary}; }}

/* Text pinned over the board (view2d.ViewOverlay). The armed mode in the accent: a
   state the user chose and can leave, not a problem. The empty board's guidance
   dim, because it is guidance, and OPAQUE, because the pad grid showing through a
   paragraph is what makes people stop reading it. */
QLabel#modeBanner {{
    background: {k.accent_subtle};
    color: {k.text};
    border: 1px solid {k.accent};
    border-radius: {RADIUS_MD}px;
    padding: {s["sm"]}px {s["lg"]}px;
}}
QLabel#wireTracePill {{
    background: {k.bg_raised};
    color: {k.text};
    border: 1px solid {k.border_strong};
    border-radius: {RADIUS_CARD}px;
    padding: {s["xs"]}px {s["lg"]}px;
    font-size: 12px;
    font-weight: {SEMIBOLD};
}}
QLabel#emptyHint {{
    background: {k.bg_raised};
    color: {k.text_secondary};
    border: 1px solid {k.border};
    border-radius: {RADIUS_LG}px;
    padding: {s["xl"]}px {s["2xl"]}px;
}}

QTreeView, QListView, QTableView {{
    background: {k.bg_surface};
    alternate-background-color: {alternate};
    border: none;
    outline: none;
}}
QTreeView::item, QListView::item {{ padding: {s["2xs"]}px {s["xs"]}px; }}
/* The library: a row per picture, room round it, and a selection with round corners. */
QTreeView#libraryTree::item {{ padding: {s["xs"]}px {s["xs"]}px; border-radius: {RADIUS_MD}px; }}
QTreeView#libraryTree::branch:selected {{ background: transparent; }}
QTreeView::item:hover, QListView::item:hover {{ background: {k.bg_hover}; }}
QTreeView::item:selected, QListView::item:selected, QTableView::item:selected {{
    background: {k.accent_subtle};
    color: {k.text};
}}
QDialog QListView, QDialog QTreeView, QDialog QTableView {{
    border: 1px solid {k.border};
    border-radius: {RADIUS_LG}px;
    padding: {s["xs"]}px;
}}
QDialog QTableView {{
    gridline-color: transparent;
}}
QDialog QTableView::item {{
    padding: 4px 8px;
    border-bottom: 1px solid {k.border};
}}
QTabWidget::pane {{
    border: none;
    border-top: 1px solid {k.border};
    background: transparent;
    top: 0px;
}}
QDialog QTabBar {{
    background: transparent;
    qproperty-drawBase: 0;
}}
QDialog QTabBar::tab {{
    background: transparent;
    color: {k.text_secondary};
    border: none;
    border-bottom: 2px solid transparent;
    padding: 8px 16px;
    margin-right: 4px;
}}
/* As many as nine of them over half the window. */
QTabWidget#simulationTabs QTabBar::tab {{ padding: 8px 11px; margin-right: 0; }}
QDialog QTabBar::tab:hover:!selected {{
    color: {k.text};
}}
QDialog QTabBar::tab:selected {{
    background: transparent;
    color: {k.text};
    border-top: none;
    border-bottom: 2px solid {k.accent};
    font-weight: {SEMIBOLD};
}}
QFrame#dialogSidebar {{
    background: {k.bg_subtle};
    border: none;
    border-right: 1px solid {k.border};
}}
QFrame#ruleRow {{
    background: transparent;
    border: none;
    border-bottom: 1px solid {k.border};
}}
QFrame#ruleRow[last="true"] {{
    border-bottom: none;
}}
QLabel#dialogHeading {{
    font-size: {TITLE_PX}px;
    font-weight: {SEMIBOLD};
    color: {k.text};
    background: transparent;
}}
QLabel#sectionHeading {{
    font-size: {LEAD_PX}px;
    font-weight: {SEMIBOLD};
    color: {k.text};
    background: transparent;
}}
QLabel#quietChip {{
    background: {k.accent_subtle};
    color: {k.accent_text};
    font-size: {CAPTION_PX}px;
    border-radius: {RADIUS_LG}px;
    padding: 1px {s["md"]}px;
}}
QListWidget#snippetList, QListWidget#historyList {{
    background: transparent;
    border: none;
    padding: 2px;
    outline: none;
}}
QListWidget#snippetList::item, QListWidget#historyList::item {{
    border-radius: {RADIUS_MD}px;
    padding: 2px 4px;
    margin: 1px 0px;
}}
QListWidget#snippetList::item:selected, QListWidget#historyList::item:selected {{
    background: transparent;
}}
QHeaderView {{ background: {k.bg_surface}; }}
QHeaderView::section {{
    background: {k.bg_surface};
    color: {k.text_tertiary};
    font-size: {CAPTION_PX}px;
    font-weight: {SEMIBOLD};
    text-align: left;
    padding: {s["sm"]}px {s["md"]}px;
    border: none;
    border-bottom: 1px solid {k.border};
}}

QStatusBar {{
    background: {k.bg_app};
    border-top: 1px solid {k.border};
    color: {k.text_secondary};
}}
QStatusBar::item {{ border: none; }}
/* The corner to size the window by: a pale square on the bar without a colour of its own. */
QSizeGrip {{ background: transparent; }}
QStatusBar QLabel {{ padding: {s["2xs"]}px {s["md"]}px; font-size: {CAPTION_PX}px; }}

QSplitter::handle {{ background: {k.border}; }}
QSplitter::handle:horizontal {{ width: 1px; }}
QSplitter::handle:vertical {{ height: 1px; }}

QScrollBar:vertical, QScrollBar:horizontal {{ background: transparent; border: none; margin: 0; }}
QScrollBar:vertical {{ width: 10px; }}
QScrollBar:horizontal {{ height: 10px; }}
QScrollBar::handle {{
    background: {k.border_strong};
    border-radius: {RADIUS_SM}px;
    min-width: 28px;
    min-height: 28px;
    margin: {s["2xs"]}px;
}}
QScrollBar::handle:hover {{ background: {k.text_tertiary}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}

QToolTip {{
    background: {k.bg_raised};
    color: {k.text};
    border: 1px solid {k.border_strong};
    border-radius: {RADIUS_SM}px;
    padding: {s["xs"]}px {s["md"]}px;
}}
QCheckBox, QRadioButton {{ background: transparent; spacing: {s["md"]}px; }}
QGroupBox {{
    border: 1px solid {k.border};
    border-radius: {RADIUS_LG}px;
    margin-top: {s["lg"]}px;
    padding-top: {s["md"]}px;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: {s["md"]}px;
    padding: 0 {s["xs"]}px;
    color: {k.text_secondary};
}}
QProgressBar {{
    background: {k.bg_subtle};
    border: 1px solid {k.border};
    border-radius: {RADIUS_SM}px;
    text-align: center;
}}
QProgressBar::chunk {{ background: {k.accent}; border-radius: {RADIUS_SM}px; }}
QProgressBar[slim="true"] {{
    background: {k.bg_subtle};
    border: none;
    border-radius: 3px;
    min-height: 6px;
    max-height: 6px;
}}
QProgressBar[slim="true"]::chunk {{ border-radius: 3px; }}
QProgressBar[slim="true"][status="success"]::chunk {{ background: {k.success}; }}
QProgressBar[slim="true"][status="warning"]::chunk {{ background: {k.warning}; }}
QProgressBar[slim="true"][status="danger"]::chunk {{ background: {k.danger}; }}
QProgressDialog#plannerCard {{ background: transparent; }}

QToolButton#zoomPercent {{
    font-size: 11px;
    min-width: 46px;
    padding: 2px 14px 2px 6px;
}}
QWidget#drcFixBar QPushButton {{
    background: {k.accent_subtle};
    color: {k.accent_text};
    border: 1px solid {k.accent};
    border-radius: {RADIUS_SM}px;
    padding: 3px 10px;
    font-weight: {SEMIBOLD};
}}
QWidget#drcFixBar QPushButton:hover {{
    background: {k.accent};
    color: {k.text_on_accent};
}}
QWidget#drcFixBar QPushButton:pressed {{
    background: {k.accent_pressed};
    color: {k.text_on_accent};
}}
QFrame#cameraPresetGroup {{
    background: {k.bg_subtle};
    border: 1px solid {k.border};
    border-radius: {RADIUS_SM}px;
}}
QFrame#cameraPresetGroup QToolButton {{
    padding: 2px 6px;
    border-radius: {RADIUS_SM}px;
    font-size: 11px;
}}
QFrame#cameraPresetGroup QToolButton:hover {{
    background: {k.bg_hover};
}}

/* The build guide's bench (ui/benchguide.py): native calm workspace aligned with Settings. */
QWidget#bench {{ background: {k.bg_app}; }}
QFrame#benchRail, QFrame#benchStage, QFrame#benchPane {{
    background: {k.bg_surface};
    border: 1px solid {k.border};
    border-radius: {RADIUS_CARD}px;
}}
QLabel#benchRailTitle {{ font-size: 15px; font-weight: {SEMIBOLD}; }}
QLineEdit#benchFilter {{
    background: {k.bg_subtle};
    border: 1px solid {k.border};
    border-radius: {RADIUS_MD}px;
    padding: 4px 8px;
    font-size: 12px;
}}
QLineEdit#benchFilter:focus {{ border-color: {k.accent}; }}
QToolButton#benchRemaining, QToolButton#benchViewToggle {{
    background: transparent;
    border: 1px solid {k.border};
    border-radius: {RADIUS_MD}px;
    padding: 3px 8px;
    font-size: 11px;
    color: {k.text_secondary};
}}
QToolButton#benchRemaining:hover, QToolButton#benchViewToggle:hover {{
    background: {k.bg_hover};
    color: {k.text};
}}
QToolButton#benchRemaining:checked, QToolButton#benchViewToggle:checked {{
    background: {k.accent_subtle};
    border-color: {k.accent};
    color: {k.accent_text};
    font-weight: {SEMIBOLD};
}}
QListWidget#benchSteps {{ background: transparent; border: none; outline: none; }}
QListWidget#benchSteps::item {{ padding: {s["xs"]}px {s["md"]}px; border-radius: {RADIUS_MD}px; }}
QListWidget#benchSteps::item:selected {{ background: {k.accent_subtle}; color: {k.text}; }}
QFrame#benchStage QToolButton {{
    border-radius: {RADIUS_SM}px;
    padding: 3px 8px;
    color: {k.text_secondary};
}}
QFrame#benchStage QToolButton:hover {{
    background: {k.bg_hover};
    color: {k.text};
}}
QLabel#benchMinimap {{
    background: {k.bg_raised};
    border: 1px solid {k.border_strong};
    border-radius: {RADIUS_LG}px;
    padding: 3px;
}}
QLabel#benchEyebrow {{ color: {k.accent_text}; font-size: 12px; font-weight: {SEMIBOLD}; }}
QLabel#benchPhaseBadge {{
    background: {k.accent_subtle};
    color: {k.accent_text};
    border: 1px solid {k.border};
    border-radius: {RADIUS_MD}px;
    padding: 1px 7px;
    font-size: 11px;
    font-weight: {SEMIBOLD};
}}
QLabel#benchTitle {{ font-size: {BENCH_TITLE_PX}px; font-weight: {SEMIBOLD}; }}
QLabel#benchSubline {{ color: {k.text_secondary}; font-size: 12px; }}
QFrame#benchVisualCard {{
    background: {k.bg_subtle};
    border: 1px solid {k.border};
    border-radius: {RADIUS_LG}px;
}}
QLabel#benchElectrical {{
    background: {k.bg_subtle};
    color: {k.text_secondary};
    border: 1px solid {k.border};
    border-radius: {RADIUS_MD}px;
    padding: 3px 8px;
    font-size: 11px;
    font-weight: {SEMIBOLD};
}}
QFrame#benchConnections {{
    background: {k.bg_subtle};
    border: 1px solid {k.border};
    border-radius: {RADIUS_LG}px;
}}
QLabel#benchConnHead {{
    color: {k.text_tertiary};
    font-size: 10px;
    font-weight: {SEMIBOLD};
}}
QLabel#benchConnCell {{
    color: {k.text};
    font-size: 11px;
}}
QLabel#benchConnNet {{
    color: {k.accent_text};
    font-size: 11px;
    font-weight: {SEMIBOLD};
}}
QFrame#benchUpNext {{
    background: {k.bg_subtle};
    border: 1px solid {k.border};
    border-radius: {RADIUS_MD}px;
}}
QLabel#benchUpNextLabel {{
    color: {k.text_tertiary};
    font-size: 11px;
    font-weight: {SEMIBOLD};
}}
QLabel#benchUpNextText {{
    color: {k.text_secondary};
    font-size: 11px;
}}
QFrame#benchPolarity {{
    background: {k.warning_subtle};
    border: 1px solid {k.warning};
    border-radius: {RADIUS_LG}px;
}}
QLabel#benchPolarityIcon {{ color: {k.warning}; font-size: 18px; font-weight: 700; }}
QLabel#benchPolarityCaption {{ color: {k.warning}; font-size: 11px; font-weight: {SEMIBOLD}; }}
QLabel#benchPolarityText {{ color: {k.text}; font-size: {BENCH_POLARITY_PX}px; font-weight: {SEMIBOLD}; }}
QLabel#benchGate {{
    background: {k.danger_subtle};
    border: 1px solid {k.danger};
    border-radius: {RADIUS_LG}px;
    color: {k.text};
    font-weight: {SEMIBOLD};
    padding: {s["sm"]}px {s["md"]}px;
}}
QLabel#benchCaption {{ color: {k.text_tertiary}; font-size: 11px; font-weight: {SEMIBOLD}; }}
QLabel#benchSaid, QLabel#benchHow {{ font-size: 13px; }}
QLabel#benchExpected {{ color: {k.text_secondary}; font-size: 13px; }}
QLabel#benchNumber {{
    background: {k.accent_subtle};
    color: {k.accent_text};
    border-radius: 11px;
    font-size: 11px;
    font-weight: 700;
}}
QLabel#benchNotes, QLabel#benchProbe {{ color: {k.text_secondary}; font-size: 12px; }}
QFrame#benchCheck {{
    background: transparent;
    border: none;
    border-bottom: 1px solid {k.border};
    border-radius: 0px;
}}
QFrame#benchCheck[blocking="true"] {{ border-left: 3px solid {k.danger}; padding-left: 4px; }}
QLabel#benchSide {{
    color: {k.text_secondary};
    background: {k.bg_subtle};
    border: 1px solid {k.border};
    border-radius: {RADIUS_MD}px;
    padding: 2px {s["md"]}px;
    font-size: 12px;
    font-weight: {SEMIBOLD};
}}
QLabel#benchSide[flipped="true"] {{
    color: {k.warning};
    background: {k.warning_subtle};
    border-color: {k.warning};
}}
QLabel#benchHint {{ color: {k.text_tertiary}; font-size: 11px; }}
"""


def _box_arrows(arrows: Mapping[str, str]) -> str:
    """The combo box's and the spin box's buttons: no bevel, and the token-drawn arrows."""
    s = SPACE
    return f"""
QComboBox::drop-down {{ border: none; background: transparent; width: {s["2xl"]}px; }}
QSpinBox::up-button, QSpinBox::down-button,
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{
    border: none;
    background: transparent;
    width: {s["xl"]}px;
}}
QComboBox::down-arrow, QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{
    image: url({arrows["down"]});
    width: {ARROW_PX}px;
    height: {ARROW_PX}px;
}}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{
    image: url({arrows["up"]});
    width: {ARROW_PX}px;
    height: {ARROW_PX}px;
}}
QComboBox::down-arrow:disabled, QSpinBox::down-arrow:disabled,
QDoubleSpinBox::down-arrow:disabled {{ image: url({arrows["down-disabled"]}); }}
QSpinBox::up-arrow:disabled, QDoubleSpinBox::up-arrow:disabled {{
    image: url({arrows["up-disabled"]});
}}
QFrame[floating="true"] QToolButton[popupMode="2"]::menu-indicator {{
    image: url({arrows["down"]});
    subcontrol-origin: padding;
    subcontrol-position: right center;
    right: {s["xs"] + 1}px;
    width: {ARROW_PX}px;
    height: {ARROW_PX}px;
}}
QFrame[floating="true"] QToolButton[popupMode="2"]::menu-indicator:disabled {{
    image: url({arrows["down-disabled"]});
}}
QFrame[floating="true"] QToolButton[popupMode="0"]::menu-indicator {{
    image: url({arrows["down"]});
    subcontrol-origin: padding;
    subcontrol-position: right bottom;
    right: 1px;
    bottom: 1px;
    width: 7px;
    height: 7px;
}}
QFrame[floating="true"] QToolButton[popupMode="0"]::menu-indicator:disabled {{
    image: url({arrows["down-disabled"]});
}}
"""


def palette(k: Tokens) -> QPalette:
    """What the stylesheet does not reach: placeholders, links, the selection Qt draws
    itself, and the parts of each widget Fusion paints from the palette."""
    result = QPalette()
    roles = {
        QPalette.ColorRole.Window: k.bg_surface,
        QPalette.ColorRole.WindowText: k.text,
        QPalette.ColorRole.Base: k.bg_input,
        QPalette.ColorRole.AlternateBase: k.bg_subtle,
        QPalette.ColorRole.Text: k.text,
        QPalette.ColorRole.Button: k.bg_surface,
        QPalette.ColorRole.ButtonText: k.text,
        QPalette.ColorRole.Highlight: k.accent_subtle,
        QPalette.ColorRole.HighlightedText: k.text,
        QPalette.ColorRole.PlaceholderText: k.text_tertiary,
        QPalette.ColorRole.ToolTipBase: k.bg_raised,
        QPalette.ColorRole.ToolTipText: k.text,
        QPalette.ColorRole.Link: k.accent_text,
        QPalette.ColorRole.LinkVisited: k.accent_text,
        QPalette.ColorRole.BrightText: k.text_on_accent,
        QPalette.ColorRole.Light: k.bg_hover,
        QPalette.ColorRole.Midlight: k.border,
        QPalette.ColorRole.Mid: k.border_strong,
        QPalette.ColorRole.Dark: k.bg_app,
        QPalette.ColorRole.Accent: k.accent,
    }
    for role, value in roles.items():
        result.setColor(role, QColor(value))
    for role in (
        QPalette.ColorRole.Text,
        QPalette.ColorRole.WindowText,
        QPalette.ColorRole.ButtonText,
    ):
        result.setColor(QPalette.ColorGroup.Disabled, role, QColor(k.text_tertiary))
    return result


_ArrowDirection = Literal["up", "down", "left", "right"]


def _chevron(painter: QPainter, box: QRectF, direction: _ArrowDirection, colour: str) -> None:
    """A chevron centred in ``box``: every arrow the chrome draws."""
    half = min(box.width(), box.height(), 10.0) * 0.4
    centre = box.center()
    step = half / 2
    path = QPainterPath()
    if direction in ("up", "down"):
        rise = -step if direction == "up" else step
        path.moveTo(centre.x() - half, centre.y() - rise)
        path.lineTo(centre.x(), centre.y() + rise)
        path.lineTo(centre.x() + half, centre.y() - rise)
    else:
        run = -step if direction == "left" else step
        path.moveTo(centre.x() - run, centre.y() - half)
        path.lineTo(centre.x() + run, centre.y())
        path.lineTo(centre.x() - run, centre.y() + half)
    pen = QPen(QColor(colour), 1.5)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(path)
    painter.restore()


#: The side of an arrow image, in logical pixels.
ARROW_PX = 10


def _arrow_images(k: Tokens, folder: Path) -> dict[str, str]:
    """The combo box's and the spin box's arrows, written as PNGs into ``folder``.

    A restyled combo or spin box draws its arrows from ``image: url(...)`` or not at all --
    Qt asks the style for nothing there -- so these are drawn by the same chevron as every
    other arrow, in this theme's colours, when the theme is applied. PNG rather than SVG
    because PNG needs no image plugin in a frozen build, with an @2x beside each that Qt
    picks on a hidpi screen.
    """
    paths: dict[str, str] = {}
    entries: tuple[tuple[str, _ArrowDirection, str], ...] = (
        ("up", "up", k.text_secondary),
        ("down", "down", k.text_secondary),
        ("up-disabled", "up", k.text_tertiary),
        ("down-disabled", "down", k.text_tertiary),
    )
    for name, direction, colour in entries:
        for scale, suffix in ((1, ""), (2, "@2x")):
            image = QImage(ARROW_PX * scale, ARROW_PX * scale, QImage.Format.Format_ARGB32)
            image.fill(Qt.GlobalColor.transparent)
            painter = QPainter(image)
            painter.scale(scale, scale)
            _chevron(painter, QRectF(0, 0, ARROW_PX, ARROW_PX), direction, colour)
            painter.end()
            image.save(str(folder / f"{name}{suffix}.png"))
        paths[name] = (folder / f"{name}.png").as_posix()
    return paths


#: Widgets that draw an underlined access key, repainted when the cues come and go.
_SHOWS_MNEMONICS = (QMenuBar, QMenu, QAbstractButton, QLabel, QGroupBox, QTabBar)


class _Style(QProxyStyle):
    """Fusion, with two things it does differently from the native styles put back.

    Access keys are underlined only once Alt has been pressed, as Windows draws them --
    Fusion underlines every one all the time, which is most of what makes a menu bar look
    old. And the check box, the radio button and the arrows are drawn from the tokens: a
    stylesheet can only draw a tick or an arrow from an image file, and a file shipped with
    a colour in it is a second place for the palette to live (``icons.py`` says why not).
    The one place a stylesheet insists on a file -- a combo box's and a spin box's arrows,
    once their boxes are restyled -- gets one drawn from the tokens at start
    (``_arrow_images``).
    """

    def __init__(self, tokens: Tokens) -> None:
        super().__init__("Fusion")
        self.tokens = tokens
        self.cues = False

    def styleHint(
        self,
        hint: QStyle.StyleHint,
        option: QStyleOption | None = None,
        widget: QWidget | None = None,
        returnData: QStyleHintReturn | None = None,
    ) -> int:
        if hint == QStyle.StyleHint.SH_UnderlineShortcut:
            return int(self.cues)
        return super().styleHint(hint, option, widget, returnData)

    def drawPrimitive(
        self,
        element: QStyle.PrimitiveElement,
        option: QStyleOption,
        painter: QPainter,
        widget: QWidget | None = None,
    ) -> None:
        if element in (
            QStyle.PrimitiveElement.PE_IndicatorCheckBox,
            QStyle.PrimitiveElement.PE_IndicatorItemViewItemCheck,
        ):
            self._indicator(option, painter, radio=False)
            return
        if element == QStyle.PrimitiveElement.PE_IndicatorRadioButton:
            self._indicator(option, painter, radio=True)
            return
        arrow_dirs: dict[QStyle.PrimitiveElement, _ArrowDirection] = {
            QStyle.PrimitiveElement.PE_IndicatorArrowDown: "down",
            QStyle.PrimitiveElement.PE_IndicatorArrowUp: "up",
            QStyle.PrimitiveElement.PE_IndicatorArrowLeft: "left",
            QStyle.PrimitiveElement.PE_IndicatorArrowRight: "right",
        }
        direction = arrow_dirs.get(element)
        if direction is not None:
            self._arrow(option, painter, direction)
            return
        super().drawPrimitive(element, option, painter, widget)

    def _arrow(
        self, option: QStyleOption, painter: QPainter, direction: _ArrowDirection
    ) -> None:
        """A menu button's arrow, a submenu chevron, a disclosure triangle's."""
        enabled = bool(option.state & QStyle.StateFlag.State_Enabled)
        colour = self.tokens.text_secondary if enabled else self.tokens.text_tertiary
        _chevron(painter, QRectF(option.rect), direction, colour)

    def _indicator(self, option: QStyleOption, painter: QPainter, radio: bool) -> None:
        k = self.tokens
        state = option.state
        on = bool(state & QStyle.StateFlag.State_On)
        partial = bool(state & QStyle.StateFlag.State_NoChange)
        enabled = bool(state & QStyle.StateFlag.State_Enabled)
        hover = bool(state & QStyle.StateFlag.State_MouseOver)
        filled = (on or partial) and enabled
        box = option.rect
        side = min(box.width(), box.height(), 16) - 2
        x = box.x() + (box.width() - side) / 2
        y = box.y() + (box.height() - side) / 2

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        edge = (
            k.accent
            if filled or (hover and enabled)
            else (k.text_tertiary if enabled else k.border_strong)
        )
        painter.setPen(QPen(QColor(edge), 1.25))
        painter.setBrush(QColor(k.accent if filled else k.bg_input))
        if radio:
            painter.drawEllipse(QRectF(x + 0.5, y + 0.5, side - 1, side - 1))
        else:
            painter.drawRoundedRect(
                QRectF(x + 0.5, y + 0.5, side - 1, side - 1), RADIUS_SM, RADIUS_SM
            )
        mark = QColor(k.text_on_accent if enabled else k.text_tertiary)
        if radio and on:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(mark)
            r = side * 0.2
            painter.drawEllipse(QRectF(x + side / 2 - r, y + side / 2 - r, 2 * r, 2 * r))
        elif not radio and (on or partial):
            pen = QPen(mark, 1.6)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            path = QPainterPath()
            if partial:
                path.moveTo(x + side * 0.28, y + side * 0.5)
                path.lineTo(x + side * 0.72, y + side * 0.5)
            else:
                path.moveTo(x + side * 0.25, y + side * 0.52)
                path.lineTo(x + side * 0.43, y + side * 0.7)
                path.lineTo(x + side * 0.76, y + side * 0.32)
            painter.drawPath(path)
        painter.restore()


class _KeyboardCues(QObject):
    """Turns the access-key underlines on at Alt and off at the next click, as Windows does."""

    def __init__(self, style: _Style) -> None:
        super().__init__()
        self.target = style

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        kind = event.type()
        if kind == QEvent.Type.KeyPress:
            if cast(QKeyEvent, event).key() == Qt.Key.Key_Alt:
                self._show(True)
        elif kind == QEvent.Type.MouseButtonPress:
            self._show(False)
        return False

    def _show(self, on: bool) -> None:
        if self.target.cues == on:
            return
        self.target.cues = on
        for widget in QApplication.allWidgets():
            if isinstance(widget, _SHOWS_MNEMONICS) and widget.isVisible():
                widget.update()


#: The style and the cue filter, held here so Python does not collect what Qt is using.
_applied: tuple[_Style, _KeyboardCues] | None = None
#: Cached arrow image paths and stylesheets per theme name so live switches do no disk I/O
#: after each theme has been built once.
_arrow_cache: dict[str, dict[str, str]] = {}
_sheet_cache: dict[str, str] = {}


def _sync_legacy(tokens: Tokens) -> None:
    global WINDOW, PANEL, PANEL_ALT, BORDER, TEXT, TEXT_DIM, ACCENT, ACCENT_DIM
    global ERROR, WARNING, OK
    WINDOW = tokens.bg_app
    PANEL = tokens.bg_surface
    PANEL_ALT = tokens.bg_subtle
    BORDER = tokens.border
    TEXT = tokens.text
    TEXT_DIM = tokens.text_secondary
    ACCENT = tokens.accent
    ACCENT_DIM = tokens.accent_subtle
    ERROR = tokens.danger
    WARNING = tokens.warning
    OK = tokens.success


def _stylesheet_for(tokens: Tokens) -> str:
    sheet = _sheet_cache.get(tokens.name)
    if sheet is not None:
        return sheet
    arrows = _arrow_cache.get(tokens.name)
    if arrows is None:
        # A folder of its own, removed at exit: eight small files nobody should find later.
        folder = Path(tempfile.mkdtemp(prefix=f"perfboard-studio-theme-{tokens.name}-"))
        atexit.register(shutil.rmtree, folder, True)
        arrows = _arrow_images(tokens, folder)
        _arrow_cache[tokens.name] = arrows
    sheet = stylesheet(tokens, arrows)
    _sheet_cache[tokens.name] = sheet
    return sheet


def _refresh_shadows(tokens: Tokens) -> None:
    """Recolour every shadow ``elevate`` made. The set is weak on the PYTHON wrapper, and a
    wrapper can outlive its widget: a window closed with its floating bars deleted by Qt
    left them here, and the next window's theme switch raised on the first of them."""
    from PySide6.QtWidgets import QGraphicsDropShadowEffect
    from shiboken6 import isValid

    shadow_colour = QColor(0, 0, 0, tokens.shadow_alpha)
    for widget in list(_elevated):
        if not isValid(widget):
            _elevated.discard(widget)
            continue
        effect = widget.graphicsEffect()
        if isinstance(effect, QGraphicsDropShadowEffect):
            effect.setColor(shadow_colour)


def _refresh_rich_links() -> None:
    """Re-parse rich-text ``QLabel``s holding ``<a href=...>`` so Qt applies the active
    ``QPalette.Link`` colour after a live theme switch."""
    for widget in QApplication.allWidgets():
        if isinstance(widget, QLabel):
            text = widget.text()
            lowered = text.lower()
            if "<a " in lowered and "href" in lowered:
                # QLabel::setText is a no-op when passed the identical string; clearing first
                # forces Qt to rebuild the underlying QTextDocument with the new Link palette.
                widget.setText("")
                widget.setText(text)


def apply(app: QApplication, tokens: Tokens | None = None) -> None:
    """Style the whole application: Fusion, the palette, the font and the one stylesheet.

    On the application rather than a window, so a dialog with no parent, a tooltip and a
    message box are themed too. Idempotent when ``tokens`` is already applied; passing
    another theme switches the running application live without restarting.

    With the cyclic collector held off: Qt goes through every widget there is, asking Python
    as it goes, and a closed window collected in the middle of that is a widget it still has
    to come to. It ended the process, on a test run, with an access violation.
    """
    collecting = gc.isenabled()
    gc.disable()
    try:
        _apply(app, tokens)
    finally:
        if collecting:
            gc.enable()


def _apply(app: QApplication, tokens: Tokens | None) -> None:
    global ACTIVE, _applied
    target = ACTIVE if tokens is None else tokens
    changed = target is not ACTIVE
    if changed:
        ACTIVE = target
        _sync_legacy(target)
    if _applied is not None and _applied[0].tokens is target:
        if changed:
            _refresh_shadows(target)
            for callback in list(_listeners):
                callback(target)
        return
    sheet = _stylesheet_for(target)
    if _applied is None:
        style = _Style(target)
        cues = _KeyboardCues(style)
        app.setStyle(style)
        app.setFont(font(app.font()))
        app.setPalette(palette(target))
        app.setStyleSheet(sheet)
        app.installEventFilter(cues)
        _applied = (style, cues)
    else:
        _applied[0].tokens = target
        cues = _applied[1]
        focused = app.focusWidget()
        box_defaults = [
            (widget, widget.defaultButton())
            for widget in QApplication.topLevelWidgets()
            if isinstance(widget, QMessageBox) and widget.isVisible()
        ]
        # Pause the app-wide key-cue filter during the style repolish burst so Qt does not
        # bounce thousands of StyleChange/Polish events across Python.
        app.removeEventFilter(cues)
        try:
            app.setPalette(palette(target))
            app.setStyleSheet(sheet)
        finally:
            app.installEventFilter(cues)
        _refresh_rich_links()
        if focused is not None and focused.isVisible():
            focused.setFocus()
        for box, default_button in box_defaults:
            if isinstance(default_button, QPushButton):
                box.setDefaultButton(default_button)
                default_button.setDefault(True)
                now_focused = app.focusWidget()
                if now_focused is None or (
                    box.isAncestorOf(now_focused) and now_focused is not default_button
                ):
                    default_button.setFocus()
    _refresh_shadows(target)
    for callback in list(_listeners):
        callback(target)


def font(base: QFont) -> QFont:
    """The interface face at the body size. Segoe UI Variable is the Windows 11 face, and a
    Windows 10 machine without it falls through to Segoe UI; elsewhere the desktop's own."""
    result = QFont(base)
    if sys.platform == "win32":
        result.setFamilies(["Segoe UI Variable", "Segoe UI", base.family()])
    result.setPixelSize(FONT_PX)
    return result


# The names the rest of ``ui/`` has always imported, kept pointing at the active theme while
# their call sites move to roles. New code reads the tokens or the roles above.
WINDOW = ACTIVE.bg_app
PANEL = ACTIVE.bg_surface
PANEL_ALT = ACTIVE.bg_subtle
BORDER = ACTIVE.border
TEXT = ACTIVE.text
TEXT_DIM = ACTIVE.text_secondary
ACCENT = ACTIVE.accent
ACCENT_DIM = ACTIVE.accent_subtle
#: Severity colours, shared with the DRC dock's own text so a warning reads the same
#: whether it appears in a tree, a status field or on the board.
ERROR = ACTIVE.danger
WARNING = ACTIVE.warning
OK = ACTIVE.success
