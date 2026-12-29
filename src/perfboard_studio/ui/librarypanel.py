"""Part library tree, search, favorites, recently used, and placement template mixin."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any, cast

from PySide6.QtCore import QModelIndex, QPersistentModelIndex, QPoint, QRectF, QSettings, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter
from PySide6.QtWidgets import (
    QApplication,
    QMenu,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTreeWidget,
    QTreeWidgetItem,
    QWidget,
)

from perfboard_studio.catalog import (
    CATALOG,
    CATEGORY_ORDER,
    RANK_NAMED,
    CatalogPart,
    catalog_part,
    not_offered,
    package_search_rank,
    part_rank,
    search_rank,
    searched_value,
    value_to_place,
)
from perfboard_studio.erc import VALUE_ARCHETYPES
from perfboard_studio.footprints import get_footprint, offered_footprints, replacement_moves_pins
from perfboard_studio.model import BodyArchetype, Footprint

from . import icons, theme
from .i18n import t
from .partnames import footprint_label

if TYPE_CHECKING:
    from .main import MainWindow  # noqa: F401


def _m() -> Any:
    from . import main as _main

    return _main


#: Where a part tree's pin count sits: right, under its heading, beside the name's room.
PINS_ALIGNMENT = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter


def name_lines(name: str, room: float, width: Callable[[str], float]) -> tuple[str, str]:
    """A part's name as one line, or as two where one does not hold it: what it is, then
    what tells it from its neighbours, "" when there is no second. ``width`` measures text.

    Cut after its first comma or before its first bracket, which is where the names
    themselves turn from the part to its size; a name with neither is broken at the last
    word that fits."""
    if width(name) <= room:
        return name, ""
    cuts = [at for at in (name.find(turn) for turn in (", ", " (", "，", "（")) if at > 0]
    if cuts and width(name[: min(cuts)]) <= room:
        at = min(cuts)
        return name[:at], name[at:].lstrip(", ，")
    at = name.rfind(" ")
    while at > 0 and width(name[:at]) > room:
        at = name.rfind(" ", 0, at)
    return (name[:at], name[at + 1 :]) if at > 0 else (name, "")


class PartNameDelegate(QStyledItemDelegate):
    """A part's name in the room beside its picture, on two lines where one is too short.

    Cut to one, the board's own parts were "Electrolytic capacitor, 5 m…" twice over and
    "Disc ceramic capacitor, 2…" beside "Disc ceramic capacitor, 3…": what was cut was the
    only thing that told them apart. A row is as tall as its picture, which is room for two
    lines, so no row grows."""

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> None:
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt_any = cast(Any, opt)
        name = opt_any.text
        style = opt_any.widget.style() if opt_any.widget is not None else QApplication.style()
        area = style.subElementRect(
            QStyle.SubElement.SE_ItemViewItemText, opt, opt_any.widget
        ).adjusted(3, 0, -3, 0)
        metrics = QFontMetricsF(opt_any.font)
        small = QFont(opt_any.font)
        small.setPixelSize(theme.CAPTION_PX)
        under = QFontMetricsF(small)
        first, second = name_lines(name, area.width(), metrics.horizontalAdvance)
        # Two lines set close: what is lost at the edges is the fonts' own leading.
        if not second or opt_any.rect.height() < metrics.height() + under.height() - 4:
            super().paint(painter, option, index)
            return
        opt_any.text = ""
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, opt_any.widget)
        top = area.center().y() + 1 - (metrics.height() + under.height()) / 2
        left = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        painter.save()
        painter.setFont(opt_any.font)
        painter.setPen(QColor(theme.ACTIVE.text))
        painter.drawText(QRectF(area.x(), top + 1, area.width(), metrics.height()), left, first)
        painter.setFont(small)
        painter.setPen(QColor(theme.ACTIVE.text_secondary))
        painter.drawText(
            QRectF(area.x(), top + metrics.height() - 1, area.width(), under.height()),
            left,
            under.elidedText(second, Qt.TextElideMode.ElideRight, area.width()),
        )
        painter.restore()



def populate_part_tree(
    tree: QTreeWidget,
    text: str,
    custom: dict[str, Footprint],
    *,
    favorites: Sequence[str] = (),
    recent: Sequence[str] = (),
) -> None:
    """Fill a two-column part tree: this board's own parts, the catalog, then the packages.

    ONE TREE, TWO PLACES. The Parts panel and the Add a Part dialog ask the same question --
    which part is this -- and the dialog used to answer it with a flat list of the sixty-one
    PACKAGES, a crystal first and "Y1" in the reference box, while the panel beside it had
    the catalog: NE555, BC547, 7805, each with its pinout. A part added from the dialog was
    therefore a numbered box on the sheet however well known it was.

    Every leaf carries its footprint in ``_m().ROLE_FOOTPRINT_ID``, and a catalog part its id in
    ``_m().ROLE_CATALOG_ID`` as well; group headings carry neither and cannot be selected.

    WHAT IS FOUND BEST COMES FIRST, by parts' one ranking (``catalog.search_rank``, and
    ``part_rank`` for a catalog part): a name that starts with what was typed, then one
    with every word at the start of a word of its names, then anywhere in them, then in
    what it says about itself. The leaves of a group in that order, and the groups by
    their best leaf -- "resistor" listed the Bourns inductor and the LDR before the
    resistor, and Turkish "LED" opened on the battery holder (reach's walkthrough). With
    nothing typed every rank is the same and the order is the catalog's.
    """
    needle = _m()._folded(text.strip())
    if not isinstance(tree.itemDelegateForColumn(0), PartNameDelegate):
        tree.setItemDelegateForColumn(0, PartNameDelegate(tree))
    tree.clear()
    titles = tree.headerItem()
    if titles is not None:
        titles.setTextAlignment(1, PINS_ALIGNMENT)
    #: (its place with nothing typed, the group, its leaves as (rank, place, leaf), open)
    groups: list[tuple[int, QTreeWidgetItem, list[tuple[int, int, QTreeWidgetItem]], bool]] = []

    def group_item(title: str) -> QTreeWidgetItem:
        return _group_item(title)

    def package_leaf(footprint: Footprint) -> QTreeWidgetItem:
        return _package_leaf(footprint)

    def package_rank(footprint: Footprint, *said: str) -> int | None:
        # In either language, as the catalog rows are: "direnç" finds a resistor as
        # "resistor" does.
        # With the words a beginner types for it in both languages ("kapasitör") and a
        # value with its unit ("10uF") finding the package made for that value first.
        return package_search_rank(
            text,
            footprint.body.archetype,
            names=(footprint_label(footprint.name), footprint.name, footprint.id),
            said=(footprint.body.archetype, *said),
            fold=_m()._folded,
        )

    # The board's own parts, in a group of their own rather than filed under their
    # archetype. A custom DIP-22 among the library's DIPs is the one part in the dock that
    # cannot be found by knowing what it is, because the only thing that distinguishes it is
    # that the library does not have it. Searched like the packages -- they once listed
    # above every search, whatever was typed -- and the group's own name finds them all.
    heading = t("This board")
    asked_for = bool(needle) and _m()._folded(heading).startswith(needle)
    # By its name and not by its kind: the glass of a reed switch on this board is an axial body
    # like a resistor's, and "1k" placed one.
    def own_rank(footprint: Footprint, rank: int) -> int:
        named = search_rank(
            text, names=(footprint_label(footprint.name), footprint.name, footprint.id),
            fold=_m()._folded,
        ) if searched_value(text) is None else None
        return max(rank, RANK_NAMED) if named is None else rank

    mine = [
        (-1 if asked_for else own_rank(footprint, rank), index, package_leaf(footprint))
        for index, footprint in enumerate(sorted(custom.values(), key=lambda f: _m()._natural_key(f.name)))
        if (rank := package_rank(footprint, heading)) is not None
    ]
    after = 1 + len(CATEGORY_ORDER)
    if mine:
        # First to browse; in a search, after a catalog part found as well as it is. The
        # second push button off the catalog was this board's bare package of it, with no
        # value and no pin names, because the first had put its footprint here.
        groups.append((after if needle else 0, group_item(heading), mine, True))

    # REAL PARTS, before the packages: what somebody holding a BC547 looks for is
    # "BC547", not "to92". Each row places a part with its value, pin names and symbol
    # already given -- see ``perfboard_studio.catalog``.
    headings = _m()._catalog_headings()
    for place, category in enumerate(CATEGORY_ORDER, start=1):
        found: list[tuple[int, int, QTreeWidgetItem]] = []
        for index, part in enumerate(p for p in CATALOG if p.category == category):
            # Named in the window's language FIRST, so "direnç" starts "Direnç ...".
            rank = part_rank(
                part, text, names=(t(part.name),),
                said=(t(part.summary), headings[category]), fold=_m()._folded,
            )
            if rank is None:
                continue
            found.append((rank, index, catalog_leaf(part)))
        if found:
            groups.append((place, group_item(headings[category]), found, bool(needle)))

    families = _m()._archetype_headings()
    order = list(families)
    by_archetype: dict[BodyArchetype, list[tuple[int, int, QTreeWidgetItem]]] = {}
    for index, footprint in enumerate(
        sorted(offered_footprints().values(), key=lambda f: _m()._natural_key(f.name))
    ):
        archetype = footprint.body.archetype
        rank = package_rank(footprint, families.get(archetype, ""))
        if rank is not None:
            by_archetype.setdefault(archetype, []).append((rank, index, package_leaf(footprint)))
    for archetype, found in by_archetype.items():
        # Open only when the filter has narrowed things down, otherwise the twenty-eight
        # pin headers bury everything else.
        group = group_item(families[archetype])
        # What a package IS, which a beginner holding the list cannot know: not a part
        # with a value and named pins, as a catalog row is, but the shape any part of it
        # takes -- the value and the pin names are theirs to give.
        group.setToolTip(
            0,
            families[archetype]
            + "\n"
            + t("Packages: any part of this shape; you give it its value and pin names."),
        )
        groups.append((
            after + 1 + order.index(archetype), group, found, bool(needle) or len(found) <= 4,
        ))

    for _place, group, found, opened in sorted(
        groups, key=lambda entry: (min(rank for rank, _i, _leaf in entry[2]), entry[0])
    ):
        found.sort(key=lambda entry: (entry[0], entry[1]))
        # The group takes the picture of its first member: an archetype's are all its shape.
        group.setIcon(0, found[0][2].icon(0))
        tree.addTopLevelItem(group)
        for _rank, _index, leaf in found:
            group.addChild(leaf)
        count_group(group)
        group.setExpanded(opened)

    # Prepend Favorites and Recently Used at the top when browsing (not filtering).
    if not needle:
        insert_at = 0
        for title, keys, icon_name in (
            (t("Favorites"), favorites, "star"),
            (t("Recently Used"), recent, "history"),
        ):
            leaves = [
                maybe_leaf
                for k in keys
                if (maybe_leaf := _leaf_for_key(k, custom)) is not None
            ]
            if not leaves:
                continue
            grp = _group_item(title)
            grp.setIcon(0, icons.icon(icon_name))
            for leaf in leaves:
                grp.addChild(leaf)
            count_group(grp)
            tree.insertTopLevelItem(min(insert_at, tree.topLevelItemCount()), grp)
            grp.setExpanded(True)
            insert_at += 1


def _group_item(title: str) -> QTreeWidgetItem:
    group = QTreeWidgetItem([title, ""])
    group.setFlags(group.flags() & ~Qt.ItemFlag.ItemIsSelectable)
    # In full on hover: at the sidebar's width "Regülatörler ve referanslar" is
    # "Regülatörler v…", and a group whose name is cut is a group nobody opens.
    group.setToolTip(0, title)
    return group


def _package_leaf(footprint: Footprint) -> QTreeWidgetItem:
    name = footprint_label(footprint.name)
    if replacement_moves_pins(footprint.id):
        # The header that replaced it goes by the same name, and the two can stand in one list.
        name = t("{name} (old numbering)").format(name=name)
    leaf = QTreeWidgetItem([name, str(len(footprint.pins))])
    leaf.setData(0, _m().ROLE_FOOTPRINT_ID, footprint.id)
    leaf.setTextAlignment(1, PINS_ALIGNMENT)
    leaf.setForeground(1, QColor(theme.ACTIVE.text_tertiary))
    # In the colours the board draws it in, so finding the part you picked is
    # recognition rather than reading -- see the note in icons.py.
    leaf.setIcon(0, icons.part_icon(footprint))
    # The NAME first, because the column it sits in is the one that gets elided:
    # "Film capa…" in a 300 px dock is the string a tooltip has to finish, and the id
    # alone was no help at all with that.
    leaf.setToolTip(
        0,
        f"{name}\n{footprint.id} — "
        + _m().counted(len(footprint.pins), t("{count} pin"), t("{count} pins")),
    )
    return leaf


def _leaf_for_key(key: str, custom: dict[str, Footprint]) -> QTreeWidgetItem | None:
    if key.startswith("cat:"):
        part = catalog_part(key[4:])
        return catalog_leaf(part) if part is not None else None
    if key.startswith("fp:"):
        fp_id = key[3:]
        fp = offered_footprints().get(fp_id) or custom.get(fp_id)
        return _package_leaf(fp) if fp is not None else None
    return None


def _update_recent_group(
    tree: QTreeWidget, recent: Sequence[str], custom: dict[str, Footprint]
) -> None:
    """Update only the top-level ``Recently Used`` group without clearing the tree."""
    recent_title = t("Recently Used")
    favorites_title = t("Favorites")
    leaves = [
        leaf for key in recent if (leaf := _leaf_for_key(key, custom)) is not None
    ]
    existing: QTreeWidgetItem | None = None
    existing_index = -1
    has_favorites = False
    for idx in range(min(2, tree.topLevelItemCount())):
        item = tree.topLevelItem(idx)
        if item is None or item.data(0, _m().ROLE_FOOTPRINT_ID) is not None:
            continue
        if item.text(0) == favorites_title:
            has_favorites = True
        elif item.text(0) == recent_title:
            existing = item
            existing_index = idx

    tree.blockSignals(True)
    try:
        if not leaves:
            if existing is not None:
                tree.takeTopLevelItem(existing_index)
            return
        if existing is None:
            grp = _group_item(recent_title)
            grp.setIcon(0, icons.icon("history"))
            for leaf in leaves:
                grp.addChild(leaf)
            count_group(grp)
            insert_at = 1 if has_favorites else 0
            tree.insertTopLevelItem(min(insert_at, tree.topLevelItemCount()), grp)
            grp.setExpanded(True)
        else:
            existing.takeChildren()
            for leaf in leaves:
                existing.addChild(leaf)
            count_group(existing)
            existing.setExpanded(True)
    finally:
        tree.blockSignals(False)


def _load_str_list(settings: QSettings, key: str) -> list[str]:
    stored = settings.value(key, [])
    if isinstance(stored, str):
        return [stored] if stored else []
    if isinstance(stored, (list, tuple)):
        return [str(item) for item in stored if str(item)]
    return []


def _save_str_list(settings: QSettings, key: str, items: Sequence[str]) -> None:
    if items:
        settings.setValue(key, list(items))
    else:
        settings.remove(key)


def count_group(group: QTreeWidgetItem) -> None:
    """A heading says how many parts are under it, in its Pins column and quieter than a
    part's own pin count: closed, "Sensors" said nothing of whether it held two or fifty."""
    count = group.childCount()
    group.setText(1, str(count))
    group.setTextAlignment(1, PINS_ALIGNMENT)
    group.setForeground(1, QColor(theme.ACTIVE.text_tertiary))
    group.setToolTip(
        1,
        t("1 part in this group")
        if count == 1
        else t("{count} parts in this group").format(count=count),
    )


def catalog_leaf(part: CatalogPart) -> QTreeWidgetItem:
    """One catalog part's row: its name, its pin count, its picture and what it places."""
    packaged = get_footprint(part.footprint_id)
    # A part NUMBER is the same in every language and has no entry; a name that describes
    # the part -- "Tactile switch 6x6 mm" -- is said in the window's.
    leaf = QTreeWidgetItem([t(part.name), str(len(packaged.pins)) if packaged is not None else ""])
    leaf.setData(0, _m().ROLE_FOOTPRINT_ID, part.footprint_id)
    leaf.setData(0, _m().ROLE_CATALOG_ID, part.id)
    leaf.setTextAlignment(1, PINS_ALIGNMENT)
    leaf.setForeground(1, QColor(theme.ACTIVE.text_tertiary))
    if packaged is not None:
        leaf.setIcon(0, icons.catalog_icon(part, packaged))
    leaf.setToolTip(0, _m()._catalog_tooltip(part))
    return leaf

class LibraryPanelMixin:
    """Library panel filtering, favorites/recents persistence, and placement templates."""

    if TYPE_CHECKING:
        def __getattr__(self, name: str) -> Any: ...

    def _refresh_library(self) -> None:
        tree = self.library_tree
        typed = self.library_filter.text().strip()
        tree.blockSignals(True)
        populate_part_tree(
            tree,
            self.library_filter.text(),
            self.custom_footprints(),
            favorites=self._lib_favorites,
            recent=self._lib_recent,
        )
        found_nothing = bool(typed) and tree.topLevelItemCount() == 0
        # A family the library leaves out on purpose -- JST PH is 2.0 mm a pin and goes
        # into no 0.1 in board -- is said so, with what fits offered at the top, rather
        # than a blank list or the nearest spelling (parts' ``catalog.not_offered``).
        refused = not_offered(typed) if typed else None
        if refused is not None:
            offered = [part for part in map(catalog_part, refused.instead) if part is not None]
            if offered:
                group = QTreeWidgetItem([t("Offered instead"), ""])
                group.setFlags(group.flags() & ~Qt.ItemFlag.ItemIsSelectable)
                leaves = [catalog_leaf(part) for part in offered]
                for leaf in leaves:
                    group.addChild(leaf)
                group.setIcon(0, leaves[0].icon(0))
                count_group(group)
                tree.insertTopLevelItem(0, group)
                group.setExpanded(True)
        tree.blockSignals(False)
        if refused is not None:
            said = t(refused.reason)
        elif found_nothing:
            said = t(
                "No part matches “{query}”. Try a shorter word, or describe the part with "
                "Custom Part…"
            ).format(query=typed)
        else:
            said = ""
        self.library_note.setText(said)
        self.library_note.setVisible(bool(said))

    def _on_placement_value_changed(self, text: str) -> None:
        self.scene.placement_value = text.strip()
        # The banner names the part about to be placed, and now its value with it.
        self._refresh_mode_banner()

    def _on_library_selection_changed(self) -> None:
        items = self.library_tree.selectedItems()
        item = items[0] if items else None
        footprint_id = item.data(0, _m().ROLE_FOOTPRINT_ID) if item is not None else None
        catalog_id = item.data(0, _m().ROLE_CATALOG_ID) if item is not None else None
        self._armed_catalog_id = catalog_id if isinstance(catalog_id, str) and catalog_id else None
        part = catalog_part(catalog_id) if isinstance(catalog_id, str) else None
        # Before arming, so the banner that arming raises already names the part as it
        # will be placed -- "Q3 (BC547 …)", not "Q3 (TO-92)".
        self._apply_placement_template(part, footprint_id)
        self.scene.arm_placement(footprint_id)

    def _apply_placement_template(self, part: CatalogPart | None, footprint_id: object) -> None:
        """Give the parts placed from here what the chosen catalog part says about itself,
        or take it all back for a bare package."""
        scene = self.scene
        typed = self._typed_value_for(footprint_id)
        if part is not None:
            scene.placement_pin_names = part.pin_names
            scene.placement_symbol = part.symbol
            scene.placement_pin_roles = part.pin_roles
            scene.placement_roles_footprint_id = part.footprint_id
            scene.placement_prefix = part.reference_prefix
            # A part with a value of its own (a 1N4007, a 3V3 zener) keeps it; one without
            # takes the value typed to find it.
            value = value_to_place(part, self.library_filter.text()) or typed
            self._catalog_value = value
            self.placing_value.setText(value)
            return
        scene.placement_pin_names = (
            self._described_names.get(footprint_id, ()) if isinstance(footprint_id, str) else ()
        )
        scene.placement_symbol = None
        scene.placement_pin_roles = ()
        scene.placement_roles_footprint_id = None
        scene.placement_prefix = None
        # A value the catalog filled in belongs to the catalog part: a TO-92 picked after a
        # BC547 is not a BC547. A value the user typed stays, as it always has.
        if self._catalog_value and self.placing_value.text().strip() == self._catalog_value:
            self.placing_value.clear()
        self._catalog_value = ""
        if typed:
            # "10uF" typed in the Library: the electrolytic it found is placed as a 10 uF,
            # rather than as a capacitor of no value the Circuit step then asks about. Kept
            # like a catalog value, so a package chosen after it does not inherit it.
            self._catalog_value = typed
            self.placing_value.setText(typed)

    def _typed_value_for(self, footprint_id: object) -> str:
        """The value typed in the Library's search ("10uF", "4k7 resistor", "white LED"), as
        ``catalog.searched_value`` spells it, when this package is one that value is fitted
        on; "" otherwise."""
        found = searched_value(self.library_filter.text()) if hasattr(self, "library_filter") else None
        footprint = self.lookup(footprint_id) if isinstance(footprint_id, str) else None
        if found is None or footprint is None:
            return ""
        archetype = footprint.body.archetype
        if found.kind == "colour":
            return found.value if archetype == "led-round" and len(footprint.pins) == 2 else ""
        if archetype not in VALUE_ARCHETYPES or archetype not in _m().TYPED_VALUE_PACKAGES.get(
            found.kind, ()
        ):
            return ""
        return found.value

    def _on_library_context_menu(self, pos: QPoint) -> None:
        item = self.library_tree.itemAt(pos)
        if item is None:
            return
        fp_id = item.data(0, _m().ROLE_FOOTPRINT_ID)
        cat_id = item.data(0, _m().ROLE_CATALOG_ID)
        if not isinstance(fp_id, str) and not isinstance(cat_id, str):
            return
        # Freed when it closes: the window is its parent, so each right-click left one behind.
        menu = QMenu(cast(QWidget, self))
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        key = f"cat:{cat_id}" if isinstance(cat_id, str) and cat_id else f"fp:{fp_id}"
        pinned = key in self._lib_favorites
        fav_act = menu.addAction(
            t("Remove from Favorites") if pinned else t("Pin to Favorites")
        )
        fav_act.triggered.connect(lambda _c=False, k=key: self._toggle_lib_favorite(k))
        if isinstance(cat_id, str) and cat_id:
            card = _m().pinout_card_of("", "", self.lookup, catalog_id=cat_id)
            if card is not None:
                menu.addSeparator()
                pinout_act = menu.addAction(t("Show Pinout"))
                pinout_act.triggered.connect(lambda _c=False, c=card: self.show_pinout(c))
        menu.popup(self.library_tree.viewport().mapToGlobal(pos))

    def _toggle_lib_favorite(self, key: str) -> None:
        if key in self._lib_favorites:
            self._lib_favorites.remove(key)
        else:
            self._lib_favorites.insert(0, key)
        _save_str_list(_m().app_settings(), "library/favorites", self._lib_favorites)
        self._refresh_library()

    def _record_lib_recent(self, *, catalog_id: object = None, footprint_id: object = None) -> None:
        key = (
            f"cat:{catalog_id}"
            if isinstance(catalog_id, str) and catalog_id
            else (f"fp:{footprint_id}" if isinstance(footprint_id, str) and footprint_id else "")
        )
        if not key:
            return
        if key in self._lib_recent:
            self._lib_recent.remove(key)
        self._lib_recent.insert(0, key)
        del self._lib_recent[8:]
        _save_str_list(_m().app_settings(), "library/recent", self._lib_recent)
        if not self.library_filter.text().strip():
            # Update only the Recently Used group in place so callers holding QTreeWidgetItem
            # references to catalog/package entries keep valid C++ handles.
            _update_recent_group(self.library_tree, self._lib_recent, self.custom_footprints())

