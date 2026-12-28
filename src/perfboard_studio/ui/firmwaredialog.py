"""Interactive Firmware & Pin Map dialog.

Displays detected microcontrollers on the board, warns when a bare chip lacks a
programming header (UART/FTDI or ICSP), shows a clickable pin-map table synced with the
canvas, and previews / copies / exports:

- ``pins.h`` (C/C++ pin header),
- ``<stem>_<job>.ino`` (what the circuit is for, where ``jobs`` can tell),
- ``<stem>_test.ino`` (Arduino hardware smoke test),
- ``pins.py`` (MicroPython pin module + smoke test).

Styled strictly through ``ui/theme.py`` tokens and translated through ``ui/i18n.py``.
"""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from perfboard_studio.connectivity import FootprintLookup
from perfboard_studio.firmware import (
    McuReport,
    PinMapping,
    detect_mcus,
    generate_arduino_smoke_test,
    generate_micropython_pins,
    generate_pins_header,
    pin_map_to_tsv,
    sketch_stem,
)
from perfboard_studio.jobs import Job, find_jobs, job_sketch
from perfboard_studio.model import PerfDocument
from perfboard_studio.system import circuit_parts

from . import jobwords, theme
from .i18n import t

#: What ``firmware`` says a pin is wired to, longest first: "relay K1" would read "relay K1
#: via R1" as a relay of a longer name. The generated code keeps the English, as its other
#: comments do; the table is the window's and is read in the window's language.
SUMMARY_TEMPLATES: tuple[str, ...] = (
    "relay {ref} via {path}",
    "relay {ref}",
    "LED {ref} via {path}",
    "button {ref} to GND",
    "button {ref}",
    "potentiometer {ref}",
    "header {ref}",
)
PULL_UP_TEMPLATE = "{what}, needs its own pull-up resistor (none inside this pin)"


def summary_text(pin: PinMapping) -> str:
    """``pin.summary`` in the window's language. A plain line's summary is its net's name,
    and a bus's its protocol, which are the same words in every language."""
    tail = PULL_UP_TEMPLATE.removeprefix("{what}")
    if pin.summary.endswith(tail):
        bare = dataclasses.replace(pin, summary=pin.summary.removesuffix(tail))
        return t(PULL_UP_TEMPLATE).format(what=summary_text(bare))
    if pin.role not in ("relay", "led", "button", "analog", "header"):
        return pin.summary
    for template in SUMMARY_TEMPLATES:
        pattern = re.escape(template).replace(r"\{ref\}", "(?P<ref>.+)")
        match = re.fullmatch(pattern.replace(r"\{path\}", "(?P<path>.+)"), pin.summary)
        if match is not None:
            return t(template).format(**match.groupdict())
    return pin.summary


class FirmwareDialog(QDialog):
    """Inspect detected MCUs, pin maps, and export ready-to-compile starter firmware."""

    def __init__(
        self,
        parent: QWidget | None,
        doc: PerfDocument,
        lookup: FootprintLookup,
        *,
        on_select_net: Callable[[str], None] | None = None,
        on_select_refs: Callable[[tuple[str, ...]], None] | None = None,
        on_status: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(t("Firmware and Pin Map"))
        self.resize(820, 580)
        self._doc = doc
        self._doc_name = doc.meta.name or "perfboard"
        self._on_select_net = on_select_net
        self._on_select_refs = on_select_refs
        self._on_status = on_status
        self._reports: tuple[McuReport, ...] = detect_mcus(doc, lookup)
        self._current_report: McuReport | None = None
        self._jobs: tuple[Job, ...] = ()
        self._job: Job | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(theme.SPACE["md"])

        # Header row: title, optional MCU combo, board hint chip.
        head_row = QHBoxLayout()
        head_row.setContentsMargins(0, 0, 0, 0)
        head_row.setSpacing(theme.SPACE["md"])
        heading = QLabel(t("Firmware and Pin Map"))
        heading.setObjectName("dialogHeading")
        head_row.addWidget(heading)
        head_row.addStretch(1)

        self.mcu_combo = QComboBox()
        for report in self._reports:
            self.mcu_combo.addItem(f"{report.ref} — {report.name}")
        self.mcu_combo.setVisible(len(self._reports) >= 2)
        self.mcu_combo.currentIndexChanged.connect(self._on_mcu_changed)
        head_row.addWidget(self.mcu_combo)

        self.board_chip = QLabel()
        self.board_chip.setObjectName("quietChip")
        self.board_chip.setVisible(bool(self._reports))
        head_row.addWidget(self.board_chip)
        root.addLayout(head_row)

        # Programming readiness banner.
        self.prog_banner = QFrame()
        self.prog_banner.setObjectName("fwProgBanner")
        banner_layout = QHBoxLayout(self.prog_banner)
        banner_layout.setContentsMargins(12, 8, 12, 8)
        self.prog_label = QLabel()
        self.prog_label.setWordWrap(True)
        banner_layout.addWidget(self.prog_label)
        self.prog_banner.setVisible(bool(self._reports))
        root.addWidget(self.prog_banner)

        # Empty state when no microcontroller is present.
        self.empty_label = QLabel(
            t(
                "No microcontroller was detected on this board. Add an Arduino Nano, ESP32, "
                "ESP8266, Raspberry Pi Pico, ATmega328P, or ATtiny85 to generate pin headers "
                "and a hardware smoke test."
            )
        )
        self.empty_label.setWordWrap(True)
        theme.tone(self.empty_label, "secondary")
        self.empty_label.setVisible(not self._reports)
        root.addWidget(self.empty_label)

        # Tabs: Pin Map, pins.h, Circuit's Program (.ino), Smoke Test (.ino), MicroPython (pins.py).
        self.tabs = QTabWidget()
        self.pin_table = QTableWidget(0, 6)
        self.pin_table.setHorizontalHeaderLabels(
            [
                t("Pin"),
                t("MCU Pin"),
                t("Code"),
                t("Constant"),
                t("Net"),
                t("Connected"),
            ]
        )
        self.pin_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.pin_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.pin_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.pin_table.verticalHeader().setVisible(False)
        header = self.pin_table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        self.pin_table.itemClicked.connect(self._on_pin_row_clicked)
        self.tabs.addTab(self.pin_table, t("Pin Map"))

        self.pins_h_edit = self._code_edit()
        self.tabs.addTab(self.pins_h_edit, "pins.h")

        self.job_edit = self._code_edit()
        self.job_combo = QComboBox()
        self.job_combo.setAccessibleName(t("Circuit's Program (.ino)"))
        self.job_combo.activated.connect(self._show_job)
        self._job_page = QWidget()
        job_column = self._job_column = QVBoxLayout(self._job_page)
        job_column.setSpacing(theme.SPACE["sm"])
        job_column.addWidget(self.job_combo)
        job_column.addWidget(self.job_edit, 1)
        self._job_tab = self.tabs.addTab(self._job_page, t("Circuit's Program (.ino)"))

        self.ino_edit = self._code_edit()
        self.tabs.addTab(self.ino_edit, t("Smoke Test (.ino)"))

        self.py_edit = self._code_edit()
        self._python_tab = self.tabs.addTab(self.py_edit, "MicroPython (pins.py)")

        self.tabs.setVisible(bool(self._reports))
        root.addWidget(self.tabs, 1)

        # Bottom action buttons.
        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 0, 0, 0)
        btn_row.setSpacing(theme.SPACE["sm"])
        self.copy_btn = QPushButton(t("Copy"))
        self.copy_btn.setAutoDefault(False)
        self.copy_btn.clicked.connect(self._on_copy)
        self.save_btn = QPushButton(t("Save File…"))
        self.save_btn.setAutoDefault(False)
        self.save_btn.clicked.connect(self._on_save_current)
        self.open_ide_btn = QPushButton(t("Save and Open in IDE…"))
        theme.variant(self.open_ide_btn, "primary")
        self.open_ide_btn.setAutoDefault(False)
        self.open_ide_btn.setToolTip(
            t("Save the sketch you are looking at, or the smoke test, inside a matching folder and open it with your system IDE.")
        )
        self.open_ide_btn.clicked.connect(self._on_save_and_open_ide)
        for btn in (self.copy_btn, self.save_btn, self.open_ide_btn):
            btn.setEnabled(bool(self._reports))
            btn_row.addWidget(btn)
        btn_row.addStretch(1)
        self.close_btn = QPushButton(t("Close"))
        self.close_btn.setAutoDefault(False)
        self.close_btn.clicked.connect(self.accept)
        btn_row.addWidget(self.close_btn)
        root.addLayout(btn_row)

        if self._reports:
            self._show_report(self._reports[0])

    @property
    def reports(self) -> tuple[McuReport, ...]:
        return self._reports

    def _code_edit(self) -> QPlainTextEdit:
        edit = QPlainTextEdit()
        edit.setObjectName("fwCodeView")
        edit.setReadOnly(True)
        edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        edit.setFont(theme.mono_font(edit.font()))
        return edit

    def _on_mcu_changed(self, index: int) -> None:
        if 0 <= index < len(self._reports):
            self._show_report(self._reports[index])

    def _show_report(self, report: McuReport) -> None:
        self._current_report = report
        self.board_chip.setText(report.board_hint)

        prog = report.programming
        if prog.interface == "usb-builtin":
            self.prog_banner.setProperty("status", "ok")
            self.prog_label.setText(
                t("USB programming built-in — connect via USB and upload directly.")
            )
        elif prog.interface == "swd-pins":
            self.prog_banner.setProperty("status", "ok")
            self.prog_label.setText(
                t("Programmed over its own four end pins, with an ST-Link. In the Arduino IDE it is ST's STM32 core.")
            )
        elif prog.interface == "uart-header":
            self.prog_banner.setProperty("status", "ok")
            self.prog_label.setText(
                t("Programming header detected ({refs}) — ready for USB-serial / FTDI upload.").format(
                    refs=", ".join(prog.header_refs)
                )
            )
        elif prog.interface == "icsp-header":
            self.prog_banner.setProperty("status", "ok")
            self.prog_label.setText(
                t("ICSP / SPI programming header detected ({refs}) — ready for ISP programmer.").format(
                    refs=", ".join(prog.header_refs)
                )
            )
        else:
            self.prog_banner.setProperty("status", "warn")
            self.prog_label.setText(
                t(
                    "No programming header detected for {ref}. Consider a DIP socket or adding "
                    "a 2×3 ICSP / FTDI header before soldering."
                ).format(ref=report.ref)
            )
        theme.restyle(self.prog_banner)

        self.pin_table.setRowCount(len(report.pins))
        for row, pin in enumerate(report.pins):
            values = (
                pin.pin_number,
                pin.pin_name,
                pin.code_pin,
                pin.macro_name,
                pin.net_name,
                summary_text(pin),
            )
            for col, text in enumerate(values):
                item = QTableWidgetItem(text)
                item.setData(Qt.ItemDataRole.UserRole, pin.net_name)
                item.setData(Qt.ItemDataRole.UserRole + 1, pin.connected_refs)
                self.pin_table.setItem(row, col, item)

        self.pins_h_edit.setPlainText(generate_pins_header(report, self._doc_name))
        self.ino_edit.setPlainText(generate_arduino_smoke_test(report, self._doc_name))
        self._jobs = find_jobs(self._doc, report)
        self.job_combo.clear()
        self.job_combo.addItems(jobwords.titles(self._jobs, {part.ref for part in circuit_parts(self._doc)}))
        self.job_combo.setVisible(len(self._jobs) > 1)
        self._job_column.setContentsMargins(0, theme.SPACE["sm"] if len(self._jobs) > 1 else 0, 0, 0)
        self.tabs.setTabVisible(self._job_tab, bool(self._jobs))
        self._show_job(0)
        self.py_edit.setPlainText(generate_micropython_pins(report, self._doc_name))
        # An ATmega runs no MicroPython, and its A0 is not a name Python knows.
        self.tabs.setTabVisible(self._python_tab, report.supports_micropython)

    def _show_job(self, index: int) -> None:
        """The program of one of the circuits on the controller in front."""
        report = self._current_report
        job = self._job = self._jobs[index] if index < len(self._jobs) else None
        self.job_edit.setPlainText("" if job is None or report is None else job_sketch(job, report, self._doc_name))
        self.tabs.setTabToolTip(self._job_tab, "" if job is None else "\n".join(jobwords.said(job)))

    def _on_pin_row_clicked(self, item: QTableWidgetItem) -> None:
        net_name = item.data(Qt.ItemDataRole.UserRole)
        refs = item.data(Qt.ItemDataRole.UserRole + 1)
        if isinstance(net_name, str) and net_name and self._on_select_net is not None:
            self._on_select_net(net_name)
        elif isinstance(refs, tuple) and refs and self._on_select_refs is not None:
            self._on_select_refs(refs)

    def _active_text(self) -> tuple[str, str, str]:
        """Return ``(content, default_filename, file_filter)`` for the current tab."""
        report = self._current_report
        if report is None:
            return "", "pins.h", "C Header (*.h)"
        stem = sketch_stem(self._doc_name, report.ref)
        shown = self.tabs.currentWidget()
        if shown is self.pin_table:
            return pin_map_to_tsv(report), f"{stem}_pins.tsv", "TSV (*.tsv);;All files (*)"
        if shown is self.pins_h_edit:
            return self.pins_h_edit.toPlainText(), "pins.h", "C/C++ Header (*.h);;All files (*)"
        if shown in (self._job_page, self.ino_edit):
            sketch = self._sketch()
            return (
                sketch[0].toPlainText(),
                f"{stem}_{sketch[1]}.ino",
                "Arduino Sketch (*.ino);;All files (*)",
            )
        return self.py_edit.toPlainText(), "pins.py", "Python (*.py);;All files (*)"

    def _sketch(self) -> tuple[QPlainTextEdit, str]:
        """The Arduino sketch in front, or else the smoke test, and the end of its name."""
        if self._job is not None and self.tabs.currentWidget() is self._job_page:
            return self.job_edit, self._job.tail
        return self.ino_edit, "test"

    def _report_status(self, message: str) -> None:
        if self._on_status is not None:
            self._on_status(message)

    def _cannot_write(self, path: Path, err: OSError) -> None:
        QMessageBox.warning(
            self,
            t("Firmware and Pin Map"),
            t("Could not write {path}: {reason}").format(path=path, reason=err.strerror or err),
        )

    def _on_copy(self) -> None:
        text, name, _flt = self._active_text()
        if not text:
            return
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(text)
        self._report_status(t("Copied {name} to clipboard.").format(name=name))

    def _on_save_current(self) -> None:
        text, default_name, flt = self._active_text()
        if not text:
            return
        path_str, _ = QFileDialog.getSaveFileName(self, t("Save File…"), default_name, flt)
        if not path_str:
            return
        path = Path(path_str)
        try:
            path.write_text(text, encoding="utf-8")
        except OSError as err:
            self._cannot_write(path, err)
            return
        self._report_status(t("Saved {name}.").format(name=path.name))

    def _on_save_and_open_ide(self) -> None:
        report = self._current_report
        if report is None:
            return
        parent_dir = QFileDialog.getExistingDirectory(self, t("Choose Folder for Arduino Sketch"))
        if not parent_dir:
            return
        sketch, tail = self._sketch()
        stem = f"{sketch_stem(self._doc_name, report.ref)}_{tail}"
        sketch_dir = Path(parent_dir) / stem
        ino_path = sketch_dir / f"{stem}.ino"
        try:
            sketch_dir.mkdir(parents=True, exist_ok=True)
            ino_path.write_text(sketch.toPlainText(), encoding="utf-8")
            (sketch_dir / "pins.h").write_text(self.pins_h_edit.toPlainText(), encoding="utf-8")
        except OSError as err:
            self._cannot_write(sketch_dir, err)
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(ino_path)))
        self._report_status(t("Saved Arduino sketch to {path}.").format(path=str(ino_path)))
