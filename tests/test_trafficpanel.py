"""What a program says on I2C and SPI as the simulation window shows it (``ui/trafficpanel.py``).
The record itself is ``tests/test_simtraffic.py``."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import time
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QTreeWidget

from perfboard_studio.i2caddress import Wired
from perfboard_studio.model import PerfDocument
from perfboard_studio.persist import parse_document_or_throw
from perfboard_studio.simtraffic import Called, Selected, Transfer
from perfboard_studio.ui import i18n
from perfboard_studio.ui.main import MainWindow
from perfboard_studio.ui.simpanel import LoadedProgram, SimulationWindow
from perfboard_studio.ui.trafficpanel import became, heard, in_bytes, messages, waiting

from .test_simchip import on_the_bus, program

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


@pytest.fixture(autouse=True)
def _english() -> Iterator[None]:
    if QApplication.instance() is None:
        QApplication(["perfboard-studio-tests"])
    i18n.set_language("en")
    yield
    i18n.set_language("en")


@pytest.fixture
def simulated() -> Iterator[Callable[..., SimulationWindow]]:
    windows: list[MainWindow] = []

    def show(document: PerfDocument, runs: str = "") -> SimulationWindow:
        window = MainWindow(document)
        windows.append(window)
        window.show()
        window.act_simulate.trigger()
        simulation = window._simulation_window
        if runs:
            simulation._programs["A1"] = LoadedProgram(Path(f"{runs}.hex"), program(runs))
            simulation.restart()
        return simulation

    yield show
    for window in windows:
        if window._simulation_window is not None:
            window._simulation_window.close()
        window.hide()
        window.deleteLater()


def _in_time(ready: Callable[[], bool]) -> bool:
    until = time.monotonic() + 15
    while not ready() and time.monotonic() < until:
        QTest.qWait(20)
    return ready()


def _lines(tree: QTreeWidget) -> list[list[str]]:
    return [[tree.topLevelItem(row).text(column) for column in range(3)] for row in range(tree.topLevelItemCount())]


def _tab_is_there(simulation: SimulationWindow) -> bool:
    return simulation.tabs.isTabVisible(simulation.tabs.indexOf(simulation.traffic))


def test_a_display_called_at_the_wrong_address_is_told_where_it_is(simulated) -> None:
    simulation = simulated(on_the_bus(lcd="LCD1602 I2C 0x3F"), "bus")
    assert _tab_is_there(simulation)
    panel = simulation.traffic
    simulation.tabs.setCurrentWidget(panel)
    assert _in_time(lambda: panel.people.topLevelItemCount() == 3 and panel.list.topLevelItemCount() > 3)
    people = {line[0]: line[1:] for line in _lines(panel.people)}
    assert people["0x27"][1] == "nobody answers, and the program never calls J1 (0x3F)"
    assert people["0x3C"][1] == "U1 answers"
    assert [line[0] for line in _lines(panel.people)][-1] == "0x3C"  # What is wrong comes first.
    told = [line[1:] for line in _lines(panel.list)]
    assert ["U1  0x3C", "switches the display on"] in told
    assert any(text.startswith("nobody answers") for _whom, text in told)

    panel.whole.setChecked(True)
    assert any(text.startswith("is sent 00 AE") or text.startswith("is sent 00") for _whom, text in
               (line[1:] for line in _lines(panel.list)))


def test_a_line_picks_its_part(simulated) -> None:
    simulation = simulated(on_the_bus(), "bus")
    panel = simulation.traffic
    simulation.tabs.setCurrentWidget(panel)
    assert _in_time(lambda: panel.people.topLevelItemCount() > 1)
    picked: list[str] = []
    panel.pointed.connect(picked.append)
    for row in range(panel.people.topLevelItemCount()):
        panel._on_clicked(panel.people.topLevelItem(row), 0)
    assert set(picked) == {"J1", "U1"}


def test_before_a_program_the_addresses_it_will_have_to_call_are_there(simulated) -> None:
    simulation = simulated(on_the_bus())
    panel = simulation.traffic
    simulation.tabs.setCurrentWidget(panel)
    assert _in_time(lambda: panel.people.topLevelItemCount() == 2)
    assert panel.told.text().startswith("No program runs in this circuit")
    assert ["0x27", "J1", "SDA is on A4 and SCL on A5 of A1"] in _lines(panel.people)
    assert not panel.list.isVisible() and not panel.whole.isVisible()


def test_a_circuit_with_nothing_on_such_wires_has_no_tab_for_it(simulated) -> None:
    document = parse_document_or_throw((EXAMPLES / "ne555-astable.perf").read_text(encoding="utf-8"))
    simulation = simulated(document)
    QTest.qWait(300)
    assert not _tab_is_there(simulation)


def test_somebody_who_scrolled_up_is_left_to_read(simulated) -> None:
    simulation = simulated(on_the_bus(), "bus")
    panel = simulation.traffic
    simulation.tabs.setCurrentWidget(panel)
    panel.whole.setChecked(True)
    assert _in_time(lambda: panel.list.verticalScrollBar().maximum() > 0)
    panel.list.verticalScrollBar().setValue(0)
    panel._written = 0.0
    panel.follow()
    assert panel._written == 0.0 and panel.list.verticalScrollBar().value() == 0


def test_the_other_way_of_writing_them_is_at_the_same_moment(simulated) -> None:
    simulation = simulated(on_the_bus(), "bus")
    panel = simulation.traffic
    simulation.tabs.setCurrentWidget(panel)
    panel.whole.setChecked(True)
    assert _in_time(lambda: panel.list.verticalScrollBar().maximum() > 3)
    simulation.set_running(False)
    panel.list.verticalScrollBar().setValue(panel.list.verticalScrollBar().maximum() // 2)
    top = float(panel.list.itemAt(0, 0).text(0).split()[0])
    panel.whole.setChecked(False)
    panel.whole.setChecked(True)
    assert abs(float(panel.list.itemAt(0, 0).text(0).split()[0]) - top) < 0.02


@pytest.mark.parametrize(("addresses", "whom"), [
    ((0x27, 0x27), "0x27"), ((0x27, 0x50), "0x27, 0x50"), (tuple(range(3, 0x78)), "0x03 … 0x77"),
])
def test_unanswered_calls_one_after_the_other_are_one_line(addresses: tuple[int, ...], whom: str) -> None:
    calls = tuple(Transfer(0.1, "A1", "i2c", address, False, b"", 0, False, "") for address in addresses)
    run = SimpleNamespace(traffic=calls, traffic_said=())
    ((cells, _ref, wrong),) = messages(run, False)  # type: ignore[arg-type]
    assert cells[1] == whom and wrong


def _called(address: int, **more: object) -> Called:
    return Called(**{"chip": "A1", "address": address, "times": 1, "acked": False, "who": "", "why": "not-here"} | more)


def test_a_program_that_looks_for_everybody_is_one_line_and_not_a_hundred() -> None:
    lines = list(became([*(_called(address) for address in range(1, 127) if address != 0x3C),
                         _called(0x3C, acked=True, who="U1", why="", times=2)]))
    assert len(lines) == 2
    assert lines[0][0] == ("0x01, 0x02, 0x03 and 122 more", "125 times",
                           "nobody answers: nothing on these wires has this address")
    assert lines[1] == (("0x3C", "2 times", "U1 answers"), "U1", False)


def test_with_two_chips_a_line_says_which_of_them_called() -> None:
    lines = list(became([_called(0x27), _called(0x27, chip="A2")]))
    assert [line[0][0] for line in lines] == ["A1 → 0x27", "A2 → 0x27"]


def test_a_part_whose_wires_go_to_no_chip_is_trouble() -> None:
    (line,) = waiting([Wired("U1", 0x3C, "", "", "")])
    assert line == (("0x3C", "U1", "its two wires do not both go to a chip"), "U1", True)


def test_a_part_with_its_two_wires_swapped_is_trouble_before_any_program() -> None:
    (line,) = waiting([Wired("J1", 0x27, "A1", "A5", "A4", swapped=True)])
    assert line == (("0x27", "J1", "wrong way round: SDA is on A5 and SCL on A4 of A1"), "J1", True)


def test_a_part_on_spi_that_hears_nothing_comes_first_and_says_why() -> None:
    lines = list(heard([Selected("A1", "U1", 40, 900, ""), Selected("A1", "J1", 0, 0, "never-selected", "SDA", "D8")]))
    assert lines == [
        (("SPI", "", "J1 is never selected: the program does not pull its SDA low, which is on D8"), "J1", True),
        (("SPI", "40 times", "U1 hears what the program sends"), "U1", False),
    ]


def test_a_message_as_it_went_by() -> None:
    one = Transfer(0.1, "A1", "i2c", 0x3C, False, bytes(range(20)), 40, True, "U1")
    assert in_bytes(one) == "is sent 00 01 02 03 04 05 06 07 08 09 0A 0B … 40 bytes"
    assert in_bytes(Transfer(0.1, "A1", "i2c", 0x68, True, b"\x12", 1, True, "U2")) == "is read: 12"
    assert in_bytes(Transfer(0.1, "A1", "i2c", 0x27, False, b"", 0, False, "")) == "nobody answers"
    assert in_bytes(Transfer(0.1, "A1", "i2c", 0x27, False, b"", 0, True, "J1")) == "is called, and told nothing"
    card = Transfer(0.1, "A1", "spi", None, False, b"\x40\x00", 2, True, "U3", back=b"\xff\x01")
    assert in_bytes(card) == "is sent 40 00, and sends FF 01"
