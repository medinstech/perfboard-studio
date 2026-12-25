"""Interactive KiCad symbol → footprint mapping review dialog."""

from __future__ import annotations

import re
from dataclasses import replace
from typing import Literal

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from perfboard_studio.connectivity import FootprintLookup
from perfboard_studio.footprints import standard_footprints
from perfboard_studio.parsers.kicad import ImportedComponent, KicadNetlistImport
from perfboard_studio.parsers.kicad_parts import NetlistPlan, PartSuggestion

from . import theme
from .i18n import counted, t
from .partnames import footprint_label


def _ref_sort_key(ref: str) -> tuple[str, int, str]:
    prefix = re.sub(r"\d+", "", ref)
    digits = re.sub(r"\D", "", ref)
    return (prefix, int(digits) if digits else 0, ref)


def _match_label(source: str) -> str:
    if source == "catalog":
        return t("Catalog")
    if source == "kicad":
        return t("KiCad")
    return t("Guessed")


class KicadImportDialog(QDialog):
    """Review and override KiCad symbol/footprint assignments before importing."""

    def __init__(
        self,
        parent: QWidget | None,
        imported: KicadNetlistImport,
        plan: NetlistPlan,
        lookup: FootprintLookup,
        source_name: str,
    ) -> None:
        super().__init__(parent)
        self._imported = imported
        self._plan = plan
        self._lookup = lookup
        self._comp_by_ref: dict[str, ImportedComponent] = {
            c.ref: c for c in imported.components
        }
        self._refs: list[str] = sorted(plan.suggestions.keys(), key=_ref_sort_key)
        self._overrides: dict[str, str] = {
            ref: plan.suggestions[ref].footprint_id for ref in self._refs
        }
        self._combos: dict[str, QComboBox] = {}
        self._syncing = False

        self._packages: list[tuple[str, str]] = sorted(
            ((footprint_label(fp.name), fp.id) for fp in standard_footprints().values()),
            key=lambda pair: pair[0].casefold(),
        )
        known_ids = {fp_id for _label, fp_id in self._packages}
        for ref in self._refs:
            fp_id = self._overrides[ref]
            if fp_id not in known_ids:
                fp = lookup(fp_id)
                label = footprint_label(fp.name) if fp is not None else fp_id
                self._packages.append((label, fp_id))
                known_ids.add(fp_id)

        self.setWindowTitle(
            t("Review KiCad Import — {name}").format(name=source_name)
        )
        smart_h = min(600, max(360, 220 + len(self._refs) * 44))
        self.resize(880, smart_h)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(10)

        catalog_n = sum(1 for r in self._refs if plan.suggestions[r].source == "catalog")
        kicad_n = sum(1 for r in self._refs if plan.suggestions[r].source == "kicad")
        guessed_n = sum(1 for r in self._refs if plan.suggestions[r].source == "guess")

        heading = QLabel(t("Review KiCad Import — {name}").format(name=source_name))
        heading.setObjectName("dialogHeading")
        root.addWidget(heading)

        self.summary_label = QLabel(
            t(
                "{total} parts to add · {catalog} catalog · {kicad} KiCad · {guessed} guessed"
            ).format(
                total=len(self._refs),
                catalog=catalog_n,
                kicad=kicad_n,
                guessed=guessed_n,
            )
        )
        theme.tone(self.summary_label, "secondary")
        root.addWidget(self.summary_label)

        warn_count = len(imported.warnings) + sum(len(v) for v in plan.notes.values())
        if warn_count:
            warn_label = QLabel(
                counted(
                    warn_count,
                    t("{count} note about the import is shown after you confirm."),
                    t("{count} notes about the import are shown after you confirm."),
                )
            )
            warn_label.setWordWrap(True)
            theme.tone(warn_label, "warning")
            root.addWidget(warn_label)

        filter_row = QHBoxLayout()
        filter_row.setSpacing(12)
        self.search = QLineEdit()
        self.search.setPlaceholderText(t("Filter parts…"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._apply_filters)
        filter_row.addWidget(self.search, 1)

        self.guessed_only = QCheckBox(t("Show guessed only"))
        self.guessed_only.setChecked(False)
        self.guessed_only.toggled.connect(self._apply_filters)
        filter_row.addWidget(self.guessed_only)

        self.apply_similar = QCheckBox(t("Apply change to matching parts"))
        self.apply_similar.setChecked(True)
        filter_row.addWidget(self.apply_similar)
        root.addLayout(filter_row)

        self.table = QTableWidget(len(self._refs), 5)
        self.table.setHorizontalHeaderLabels(
            [
                t("Ref"),
                t("Value"),
                t("KiCad Symbol / Footprint"),
                t("Match"),
                t("Assigned Package"),
            ]
        )
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(42)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        hdr = self.table.horizontalHeader()
        hdr.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)

        for row, ref in enumerate(self._refs):
            sugg = plan.suggestions[ref]
            comp = self._comp_by_ref.get(ref)

            ref_item = QTableWidgetItem(ref)
            ref_item.setFlags(ref_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(row, 0, ref_item)

            val_item = QTableWidgetItem(sugg.value or "—")
            val_item.setFlags(val_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(row, 1, val_item)

            raw_fp = comp.footprint if comp is not None and comp.footprint else ""
            raw_sym = comp.lib_part if comp is not None and comp.lib_part else ""
            origin = " · ".join(p for p in (raw_sym, raw_fp) if p) or "—"
            origin_item = QTableWidgetItem(origin)
            origin_item.setToolTip(origin)
            origin_item.setFlags(origin_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(row, 2, origin_item)

            tone_key: Literal["success", "secondary", "warning"] = (
                "success"
                if sugg.source == "catalog"
                else ("secondary" if sugg.source == "kicad" else "warning")
            )
            match_item = QTableWidgetItem(_match_label(sugg.source))
            match_item.setForeground(QColor(theme.colour(tone_key)))
            match_item.setFlags(match_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(row, 3, match_item)

            combo_wrap = QWidget()
            combo_wrap.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            combo_lay = QHBoxLayout(combo_wrap)
            combo_lay.setContentsMargins(6, 4, 6, 4)
            combo = QComboBox()
            for label, fp_id in self._packages:
                combo.addItem(label, fp_id)
            idx = combo.findData(sugg.footprint_id)
            if idx >= 0:
                combo.setCurrentIndex(idx)
            combo.currentIndexChanged.connect(
                lambda _i, r=ref, cb=combo: self._on_package_changed(r, cb)
            )
            self._combos[ref] = combo
            combo_lay.addWidget(combo)
            self.table.setCellWidget(row, 4, combo_wrap)

        root.addWidget(self.table, 1)

        footer = QHBoxLayout()
        footer.addStretch(1)
        self.btn_cancel = QPushButton(t("Cancel"))
        self.btn_cancel.setAutoDefault(False)
        self.btn_cancel.clicked.connect(self.reject)
        footer.addWidget(self.btn_cancel)

        self.btn_import = QPushButton(t("Import Parts"))
        theme.variant(self.btn_import, "primary")
        self.btn_import.setDefault(True)
        self.btn_import.clicked.connect(self.accept)
        footer.addWidget(self.btn_import)
        root.addLayout(footer)

    def _signature_of(self, ref: str) -> tuple[str, str, str]:
        comp = self._comp_by_ref.get(ref)
        if comp is None:
            return ("", "", self._plan.suggestions[ref].value.casefold())
        return (
            (comp.footprint or "").casefold(),
            (comp.lib_part or "").casefold(),
            (comp.value or "").casefold(),
        )

    def _on_package_changed(self, ref: str, combo: QComboBox) -> None:
        if self._syncing:
            return
        fp_id = str(combo.currentData() or "")
        if not fp_id:
            return
        self._overrides[ref] = fp_id
        if self.apply_similar.isChecked():
            sig = self._signature_of(ref)
            self._syncing = True
            try:
                for other_ref in self._refs:
                    if other_ref == ref:
                        continue
                    if self._signature_of(other_ref) == sig:
                        self._overrides[other_ref] = fp_id
                        other_cb = self._combos[other_ref]
                        other_idx = other_cb.findData(fp_id)
                        if other_idx >= 0:
                            other_cb.setCurrentIndex(other_idx)
            finally:
                self._syncing = False

    def _apply_filters(self) -> None:
        needle = self.search.text().strip().casefold()
        only_guess = self.guessed_only.isChecked()
        for row, ref in enumerate(self._refs):
            sugg = self._plan.suggestions[ref]
            comp = self._comp_by_ref.get(ref)
            hide = only_guess and sugg.source != "guess"
            if not hide and needle:
                haystack = " ".join(
                    (
                        ref,
                        sugg.value,
                        sugg.footprint_id,
                        comp.footprint or "" if comp else "",
                        comp.lib_part or "" if comp else "",
                    )
                ).casefold()
                hide = needle not in haystack
            self.table.setRowHidden(row, hide)

    def updated_plan(self) -> NetlistPlan:
        """Return a :class:`NetlistPlan` with any user-selected footprint overrides applied."""
        new_suggestions: dict[str, PartSuggestion] = {}
        for ref, sugg in self._plan.suggestions.items():
            chosen_fp = self._overrides.get(ref, sugg.footprint_id)
            if chosen_fp == sugg.footprint_id:
                new_suggestions[ref] = sugg
            else:
                new_suggestions[ref] = replace(
                    sugg,
                    footprint_id=chosen_fp,
                    source="kicad",
                    part_id=None,
                    pin_roles=(),
                )
        return NetlistPlan(
            nets=self._plan.nets,
            suggestions=new_suggestions,
            notes=self._plan.notes,
        )
