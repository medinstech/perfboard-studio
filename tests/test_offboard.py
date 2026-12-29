"""The thing a part off the board is, drawn beside the board on the screen.

A battery on a clip, a pot on the panel, an e-stop, a display down a cable: the board holds
only the pads its wires land in, and the window draws the thing itself at its own size
beside the board, its wires running to it (View > Parts Off the Board). These tests pin
what that is allowed to touch -- one optional drawing position on the part
(``offBoardAt``), set by one command, left out of the file at its default and read by
nothing below the interface -- and what it draws: the right thing for each part, laid out
the same way every time, clear of the board and of each other, and on the screen only.
"""

from __future__ import annotations

import ast
import dataclasses
import json
import math
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication

from perfboard_studio import persist
from perfboard_studio.catalog import CABLED, CATALOG, NOT_A_THING, catalog_part, stands_off_board
from perfboard_studio.command import CommandBus, CommandContext
from perfboard_studio.commands import (
    MoveComponentPayload,
    PlaceComponentPayload,
    PlaceOffBoardPayload,
    RotateComponentPayload,
    UpdateComponentPayload,
    create_document_id_generator,
    create_empty_document,
    create_standard_registry,
)
from perfboard_studio.footprints import footprint_lookup
from perfboard_studio.geometry import all_pin_holes, flying_lead_routes
from perfboard_studio.model import ComponentInstance, DocumentMeta, HoleCoord, PerfDocument, Point2
from perfboard_studio.ui import offboard
from perfboard_studio.ui.offboard import BY_CATALOG_ID, STRIP_MOST, Wanted, art_for, lay_out, strip
from perfboard_studio.ui.view2d import BoardScene, print_scene

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "perfboard_studio"
NE555 = ROOT / "examples" / "ne555-astable.perf"
LOOKUP = footprint_lookup()


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])  # type: ignore[return-value]


def _bus(doc: PerfDocument) -> CommandBus:
    return CommandBus(doc, create_standard_registry(), CommandContext(next_id=create_document_id_generator(doc)))


def _place(
    bus: CommandBus,
    ref: str,
    part_id: str | None,
    at: tuple[int, int],
    *,
    rotation: int = 0,
    value: str | None = None,
    symbol: str | None = None,
    footprint: str | None = None,
) -> str:
    part = catalog_part(part_id) if part_id else None
    result = bus.dispatch(
        "component.place",
        PlaceComponentPayload(
            ref=ref,
            value=value if value is not None else (part.placed_value if part else ""),
            footprint_id=footprint or (part.footprint_id if part else ""),
            anchor=HoleCoord(*at),
            rotation=rotation,  # type: ignore[arg-type]
            pin_names=part.pin_names if part else (),
            symbol=symbol if symbol is not None else (part.symbol if part else None),  # type: ignore[arg-type]
        ),
    )
    assert result.ok, result.message
    return next(c.id for c in bus.document.components if c.ref == ref)


def _bench() -> tuple[CommandBus, dict[str, str]]:
    """The NE555 example with seven things hung off its four edges."""
    bus = _bus(persist.parse_document_or_throw(NE555.read_text(encoding="utf-8")))
    cols, rows = bus.document.board.cols, bus.document.board.rows
    ids = {
        "BT1": _place(bus, "BT1", "battery-9v-clip", (1, 1), rotation=90),
        "M1": _place(bus, "M1", "dc-motor-130", (cols - 2, 2), rotation=90),
        "RV1": _place(bus, "RV1", "pot-panel", (3, rows - 1)),
        "S1": _place(bus, "S1", None, (cols - 6, rows - 1), value="E-STOP", symbol="button", footprint="wire-2"),
        "J5": _place(bus, "J5", "lcd-1602-i2c", (8, 0), rotation=90),
        "K2": _place(bus, "K2", "relay-module-1ch", (0, rows - 6)),
        "U9": _place(bus, "U9", "gy-bmp280", (cols - 1, 0), rotation=90),
    }
    return bus, ids


def _scene(doc: PerfDocument, bus: CommandBus | None = None, show: bool = True) -> BoardScene:
    _app()
    return BoardScene(doc, LOOKUP, side="top", bus=bus, show_off_board=show)


# -- the document: one optional field, one command ------------------------------------------


def test_the_position_survives_the_file_and_is_left_out_at_its_default() -> None:
    bus, ids = _bench()
    before = persist.serialize_document(bus.document)
    assert "offBoardAt" not in before
    assert bus.dispatch("component.placeOffBoard", PlaceOffBoardPayload(id=ids["J5"], at=Point2(-40.5, 12.25))).ok
    text = persist.serialize_document(bus.document)
    assert text.count('"offBoardAt"') == 1
    again = persist.parse_document_or_throw(text)
    lcd = next(c for c in again.components if c.id == ids["J5"])
    assert lcd.off_board_at == Point2(-40.5, 12.25)
    assert persist.serialize_document(again) == text
    assert bus.dispatch("component.placeOffBoard", PlaceOffBoardPayload(id=ids["J5"], at=None)).ok
    assert persist.serialize_document(bus.document) == before


def test_a_position_that_is_not_a_number_is_refused_at_load() -> None:
    bus, ids = _bench()
    assert bus.dispatch("component.placeOffBoard", PlaceOffBoardPayload(id=ids["J5"], at=Point2(1.0, 2.0))).ok
    raw = json.loads(persist.serialize_document(bus.document))
    lcd = next(c for c in raw["components"] if c["id"] == ids["J5"])
    lcd["offBoardAt"]["x"] = "one"
    with pytest.raises(ValueError, match="offBoardAt"):
        persist.parse_document_or_throw(json.dumps(raw))


def test_the_command_is_one_undo_step_and_says_what_it_did() -> None:
    bus, ids = _bench()
    doc = bus.document
    result = bus.dispatch("component.placeOffBoard", PlaceOffBoardPayload(id=ids["BT1"], at=Point2(-30.0, 5.0)))
    assert result.ok and result.description == "Move BT1 beside the board"
    bus.undo()
    assert bus.document == doc
    assert bus.dispatch("component.placeOffBoard", PlaceOffBoardPayload(id=ids["BT1"], at=Point2(-30.0, 5.0))).ok
    back = bus.dispatch("component.placeOffBoard", PlaceOffBoardPayload(id=ids["BT1"], at=None))
    assert back.ok and back.description == "Put BT1 back beside its wires"


def test_the_same_place_again_and_a_place_at_infinity_are_refused() -> None:
    bus, ids = _bench()
    assert bus.dispatch("component.placeOffBoard", PlaceOffBoardPayload(id=ids["BT1"], at=Point2(-30.0, 5.0))).ok
    same = bus.dispatch("component.placeOffBoard", PlaceOffBoardPayload(id=ids["BT1"], at=Point2(-30.0, 5.0)))
    assert not same.ok and same.code == "nothing-to-do"
    nowhere = bus.dispatch("component.placeOffBoard", PlaceOffBoardPayload(id=ids["BT1"], at=Point2(math.inf, 0.0)))
    assert not nowhere.ok and nowhere.code == "invalid-value"
    unknown = bus.dispatch("component.placeOffBoard", PlaceOffBoardPayload(id="cmp-404", at=None))
    assert not unknown.ok


def test_the_position_goes_with_the_part_through_a_move_a_turn_and_an_edit() -> None:
    bus, ids = _bench()
    at = Point2(-30.0, 5.0)
    assert bus.dispatch("component.placeOffBoard", PlaceOffBoardPayload(id=ids["BT1"], at=at)).ok
    assert bus.dispatch("component.move", MoveComponentPayload(id=ids["BT1"], anchor=HoleCoord(1, 2))).ok
    assert bus.dispatch("component.rotate", RotateComponentPayload(id=ids["BT1"], rotation=180)).ok
    assert bus.dispatch("component.update", UpdateComponentPayload(id=ids["BT1"], value="9V block")).ok
    battery = next(c for c in bus.document.components if c.id == ids["BT1"])
    assert battery.off_board_at == at


def test_nothing_below_the_interface_reads_where_a_thing_is_drawn() -> None:
    """A drawing position, and nothing else: no rule, no route, no guide may move with it."""
    allowed = {SRC / "model.py", SRC / "persist.py", SRC / "commands.py"}
    readers = []
    for path in SRC.rglob("*.py"):
        if path in allowed or "ui" in path.relative_to(SRC).parts[:1]:
            continue
        if "off_board_at" in path.read_text(encoding="utf-8"):
            readers.append(str(path.relative_to(SRC)))
    assert readers == []
    tree = ast.parse((SRC / "commands.py").read_text(encoding="utf-8"))
    imported = {
        node.module or ""
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
    }
    assert not any("ui" in module.split(".") for module in imported)


# -- what each part is drawn as ---------------------------------------------------------------


def test_every_thing_the_catalog_names_is_in_the_catalog() -> None:
    ids = {part.id for part in CATALOG}
    assert set(BY_CATALOG_ID) <= ids


def test_every_cabled_module_is_drawn_and_a_power_lead_is_not() -> None:
    cabled = [part for part in CATALOG if CABLED in part.summary]
    assert len(cabled) > 20
    for part in cabled:
        footprint = LOOKUP(part.footprint_id)
        assert footprint is not None
        comp = _component(part.id)
        art = art_for(comp, footprint)
        if part.id in NOT_A_THING:
            assert art is None, part.id
        else:
            assert art is not None, part.id


def test_a_part_on_the_board_is_drawn_on_the_board_alone() -> None:
    """A plain header could have anything on its other end, or nothing: only a part on wires,
    or a module the catalog says a cable plugs into, is drawn beside the board."""
    base = _component(None)
    for part in CATALOG:
        footprint = LOOKUP(part.footprint_id)
        if footprint is None or CABLED in part.summary:
            continue
        if footprint.body.archetype == "flying-leads":
            continue
        comp = dataclasses.replace(base, footprint_id=part.footprint_id, value=part.placed_value)
        assert art_for(comp, footprint) is None, part.id


def test_a_part_on_wires_is_known_by_its_value_then_its_symbol() -> None:
    footprint = LOOKUP("wire-2")
    assert footprint is not None
    estop = dataclasses.replace(_component(None), value="Emergency stop", symbol="button")
    button = dataclasses.replace(_component(None), value="START", symbol="button")
    mystery = dataclasses.replace(_component(None), value="Sensor X", symbol=None)
    assert art_for(estop, footprint).key == "estop"  # type: ignore[union-attr]
    assert art_for(button, footprint).key == "pushbutton"  # type: ignore[union-attr]
    assert art_for(mystery, footprint).key == "thing"  # type: ignore[union-attr]


@pytest.mark.parametrize(
    ("value", "key"),
    [("5V", "thing"), ("12", "thing"), ("3xAA", "battery-aa-3"), ("4.5V", "battery-aa-3"),
     ("3V", "battery-aa-2"), ("6", "battery-aa-4"), ("CR2032", "thing"), ("LiPo", "thing"), ("9V", "battery-9v"), ("Battery", "battery-9v")],
)
def test_a_battery_of_another_voltage_is_not_drawn_with_9v_on_it(value: str, key: str) -> None:
    footprint = LOOKUP("wire-2")
    assert footprint is not None
    battery = dataclasses.replace(_component(None), value=value, symbol="battery")
    assert art_for(battery, footprint).key == key  # type: ignore[union-attr]


def _component(part_id: str | None):  # type: ignore[no-untyped-def]
    # A thing with no picture of its own is drawn as a box with its name, measured in a
    # font -- and a QFont with no application aborts the process rather than raising.
    _app()
    bus, _ids = _bench()
    if part_id is None:
        return next(c for c in bus.document.components if c.ref == "S1")
    part = catalog_part(part_id)
    assert part is not None
    comp = bus.document.components[0]
    return dataclasses.replace(
        comp, footprint_id=part.footprint_id, value=part.placed_value, pin_names=part.pin_names, symbol=part.symbol
    )


# -- where they stand -------------------------------------------------------------------------


def _wanted() -> tuple[list[Wanted], QRectF]:
    outline = QRectF(0.0, 0.0, 60.0, 30.0)
    wanted = [
        Wanted("a", (30.0, 20.0), (QPointF(10.0, 0.0), QPointF(12.0, 0.0)), (0.0, -1.0), (0.0, 8.0)),
        Wanted("b", (30.0, 20.0), (QPointF(14.0, 0.0), QPointF(16.0, 0.0)), (0.0, -1.0), (0.0, 8.0)),
        Wanted("c", (20.0, 20.0), (QPointF(60.0, 15.0),), (1.0, 0.0), (-8.0, 0.0)),
    ]
    return wanted, outline


def test_things_stand_off_the_board_and_clear_of_each_other_the_same_way_every_time() -> None:
    _app()
    wanted, outline = _wanted()
    first = lay_out(wanted, outline, {})
    assert first == lay_out(wanted, outline, {})
    rects = list(first.values())
    for i, rect in enumerate(rects):
        assert not rect.intersects(outline)
        for other in rects[i + 1:]:
            assert not rect.intersects(other)


def test_a_thing_dragged_somewhere_stays_there_and_the_rest_make_room() -> None:
    _app()
    wanted, outline = _wanted()
    free = lay_out(wanted, outline, {})
    kept = {"b": free["a"].center()}
    placed = lay_out(wanted, outline, kept)
    assert placed["b"].center() == free["a"].center()
    assert not placed["a"].intersects(placed["b"])


def test_the_first_thing_steps_aside_where_that_shows_the_board_larger() -> None:
    """A battery over its wires sent the relay module beside it out past the board's corner:
    182 mm of picture for a 70 mm board. Moved aside itself, the two stand together."""
    _app()
    outline = QRectF(0.0, 0.0, 70.0, 30.0)
    up = (0.0, -1.0)
    wanted = [
        Wanted("relay", (50.0, 34.0), tuple(QPointF(28.0 + n, -3.5) for n in (0, 2, 4)), up, (-25.0, 0.0)),
        Wanted("battery", (26.5, 57.0), (QPointF(35.0, -3.5), QPointF(37.0, -3.5)), up, (0.0, 24.0)),
    ]
    frame = QRectF(outline)
    for rect in lay_out(wanted, outline, {}).values():
        frame = frame.united(rect)
    assert frame.width() < 135.0 and frame.height() < 125.0


def test_a_layout_is_worked_out_once_until_something_it_rests_on_changes(monkeypatch) -> None:
    """The board is drawn again after every edit, and this was up to an eighth of a second of
    each. What is handed out is the caller's own: moving it moves nobody else's."""
    from perfboard_studio.ui import offboard

    _app()
    worked = []
    real = offboard._laid_out
    monkeypatch.setattr(offboard, "_laid_out", lambda *a: worked.append(1) or real(*a))
    monkeypatch.setattr(offboard, "_LAID_OUT", {})
    wanted, outline = _wanted()
    first = lay_out(wanted, outline, {})
    first["a"].translate(100.0, 0.0)
    again = lay_out(wanted, outline, {})
    assert len(worked) == 1 and again["a"] != first["a"]
    lay_out(wanted, outline, {"a": QPointF(0.0, -40.0)})
    lay_out(wanted, outline.adjusted(0.0, 0.0, 5.0, 0.0), {})
    assert len(worked) == 3


# -- the scene --------------------------------------------------------------------------------


def test_only_the_window_draws_them() -> None:
    bus, _ids = _bench()
    _app()
    assert _scene(bus.document, show=False).off_board_items == {}
    assert print_scene(bus.document, LOOKUP, "top").off_board_items == {}
    assert BoardScene(bus.document, LOOKUP, side="top").off_board_items == {}
    bottom = BoardScene(bus.document, LOOKUP, side="bottom", show_off_board=True)
    assert bottom.off_board_items == {}


def test_the_window_draws_every_thing_and_frames_it() -> None:
    bus, ids = _bench()
    scene = _scene(bus.document)
    assert set(scene.off_board_items) == set(ids.values())
    for comp_id, thing in scene.off_board_items.items():
        assert scene.sceneRect().contains(thing.sceneBoundingRect())
        assert scene.component_items[comp_id].leads_carry_on
        assert thing.owner is scene.component_items[comp_id]


def test_a_servo_s_arm_stands_where_it_has_been_turned() -> None:
    _app()
    art = BY_CATALOG_ID["servo-header"]
    part = ComponentInstance(id="j", ref="J1", value="SERVO", footprint_id="pin-header-1x3", anchor=HoleCoord(0, 0))
    item = offboard.OffBoardItem(part, art, 0.0, QPointF(), (), (0.0, -1.0), None)

    def picture() -> QImage:
        image = QImage(400, 400, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(0)
        painter = QPainter(image)
        painter.translate(200, 200)
        painter.scale(10, 10)
        item.paint(painter, None)
        painter.end()
        return image

    def white(image: QImage, x: float, y: float) -> bool:
        return image.pixelColor(round(200 + x * 10), round(200 + y * 10)).lightness() > 200

    drawn = picture()
    assert white(drawn, -5.5, -9.7) and not white(drawn, 4.2, 1.3)
    # The middle is how it is drawn, and it turns the other way round from a clock's hand.
    item.set_degrees(90.0)
    assert picture() == drawn
    item.set_degrees(0.0)
    assert white(picture(), 3.8, 1.2) and not white(picture(), -5.5, -9.7)
    item.set_degrees(180.0)
    assert white(picture(), -14.8, 1.2) and not white(picture(), 3.8, 1.2)
    item.set_degrees(None)
    assert picture() == drawn


def test_the_toggle_takes_them_away_and_brings_them_back() -> None:
    bus, _ids = _bench()
    scene = _scene(bus.document, show=False)
    scene.set_show_off_board(True)
    assert len(scene.off_board_items) == 7
    scene.set_show_off_board(False)
    assert scene.off_board_items == {}
    assert not any(item.leads_carry_on for item in scene.component_items.values())


def test_a_click_on_a_thing_is_a_click_on_its_part() -> None:
    bus, ids = _bench()
    scene = _scene(bus.document)
    thing = scene.off_board_items[ids["J5"]]
    hit = scene.component_at(thing.scenePos())
    assert hit is scene.component_items[ids["J5"]]


def test_a_drop_is_one_command_and_the_thing_is_drawn_where_it_was_let_go() -> None:
    bus, ids = _bench()
    scene = _scene(bus.document, bus=bus)
    committed: list[object] = []
    scene.moveCommitted.connect(committed.append)
    thing = scene.off_board_items[ids["J5"]]
    assert thing.on_dropped is not None
    thing.on_dropped(ids["J5"], Point2(-60.0, -40.0))
    result = scene.commit_off_board_drop()
    assert result is not None and result.ok
    assert committed and bus.history()[-1] == "Move J5 beside the board"
    assert scene.commit_off_board_drop() is None
    scene.set_document(bus.document)
    moved = scene.off_board_items[ids["J5"]]
    assert (moved.pos().x(), moved.pos().y()) == (-60.0, -40.0)


# -- one predicate, two askers ---------------------------------------------------------------


def _every_board() -> list[Path]:
    return sorted([*(ROOT / "examples").glob("*.perf"), *(ROOT / "tools" / "diffcheck" / "golden").glob("*.perf")])


@pytest.mark.parametrize("path", _every_board(), ids=lambda p: p.name)
def test_what_the_window_draws_is_exactly_what_the_command_will_place(path: Path) -> None:
    """A thing on the screen the command refused to move, or a place the command kept for a
    thing nobody draws, is the two askers disagreeing. They read one predicate."""
    _app()
    doc = persist.parse_document_or_throw(path.read_text(encoding="utf-8"))
    bus = _bus(doc)
    scene = _scene(bus.document)
    for comp in scene.document.components:
        if comp.side != "top":
            continue
        footprint = LOOKUP(comp.footprint_id)
        drawn = comp.id in scene.off_board_items
        assert drawn == stands_off_board(comp, footprint), comp.ref
        result = bus.dispatch("component.placeOffBoard", PlaceOffBoardPayload(id=comp.id, at=Point2(-99.0, -99.0)))
        assert result.ok == drawn, (comp.ref, result.code, result.message)


def test_a_part_on_the_board_is_given_no_place_beside_it() -> None:
    bus, _ids = _bench()
    chip = next(c for c in bus.document.components if c.ref == "U1")
    refused = bus.dispatch("component.placeOffBoard", PlaceOffBoardPayload(id=chip.id, at=Point2(-30.0, 5.0)))
    assert not refused.ok and refused.code == "not-off-board"
    assert "on the board" in refused.message


def test_a_place_on_the_board_is_no_place_and_the_thing_is_laid_out_again() -> None:
    """Dropped onto the board, or the board grown under it since: drawn there it would hide
    the parts it stands on."""
    _app()
    wanted, outline = _wanted()
    free = lay_out(wanted, outline, {})
    placed = lay_out(wanted, outline, {"a": outline.center()})
    assert placed == free


def test_letting_go_where_it_already_was_is_no_command_and_no_error() -> None:
    bus, ids = _bench()
    assert bus.dispatch("component.placeOffBoard", PlaceOffBoardPayload(id=ids["J5"], at=Point2(-60.0, -40.0))).ok
    scene = _scene(bus.document, bus=bus)
    committed: list[object] = []
    scene.moveCommitted.connect(committed.append)
    before = bus.history()
    thing = scene.off_board_items[ids["J5"]]
    assert thing.on_dropped is not None
    thing.on_dropped(ids["J5"], Point2(-60.0, -40.0))
    assert scene.commit_off_board_drop() is None
    assert committed == [] and bus.history() == before


#: Every catalog part ``stands_off_board`` puts beside the board. Which modules are cabled is
#: read from a sentence in each one's summary, and the drawing and the command move together
#: when it changes -- so a summary reworded while polishing the catalog would drop a module
#: from both without a word. This list is what makes it say so.
STANDS_OFF_BOARD: frozenset[str] = frozenset({
    "adafruit-adxl345", "adafruit-aht20", "adafruit-apds9960", "adafruit-as5600", "adafruit-bh1750",
    "adafruit-bno055", "adafruit-ccs811", "adafruit-hmc5883l", "adafruit-ili9341-tft", "adafruit-lsm6ds3",
    "adafruit-max31855", "adafruit-max98357", "adafruit-mcp4725", "adafruit-mpr121", "adafruit-qmc5883p",
    "adafruit-rfm9x-lora", "adafruit-sht31", "adafruit-tcs34725", "adafruit-tmc2209", "adafruit-vl53l0x",
    "adafruit-vl53l1x", "ams1117-33-module", "battery-18650-holder", "battery-9v-clip",
    "door-contact", "float-switch", "limit-switch", "push-button-panel", "solenoid-lock-12v", "solenoid-valve-12v",
    "battery-aa-holder", "battery-lipo", "dc-jack-panel", "gy-neo6mv2", "usb-c-panel",
    "dc-motor-130", "vibration-motor", "water-pump-3v", "fan-5v", "fan-12v", "ds1307-tiny-rtc", "ds3231-rtc", "ftdi-basic", "gy-bme280", "gy-bme280-3v3", "gy-bmp280",
    "hc-05", "hc-06", "hc-12", "keypad-4x4", "ky-009-rgb-led", "ky-011-two-colour-led", "ky-016-rgb-led",
    "ky-023-joystick", "ky-040-encoder", "ky-051-level-shifter", "ky-053-ads1115", "l298n-board",
    "lcd-1602-i2c", "max485-module", "max6675-module", "max7219-matrix", "max7219-matrix-4", "micro-sd-module", "mt3608-boost", "nokia-5110",
    "pca9685-servo-driver", "piezo-disc-7bb", "pot-panel", "rc522-module", "speaker-40mm", "irf520-module", "relay-module-1ch",
    "relay-module-2ch", "relay-module-4ch",
    "sensor-board-3pin", "sensor-board-4pin", "servo-header", "sparkfun-ad8232", "sparkfun-max30105",
    "sparkfun-soil-moisture-cable", "sparkfun-temt6000", "st7735-tft-18", "tm1637-display", "toggle-panel", "tp4056-module",
    "ttp223-touch", "uln2003-board", "ws2812b-strip", "xl6009-boost",
    "dc-jack-pedal", "footswitch-3pdt", "toggle-dpdt", "jack-6m35-mono", "jack-6m35-stereo", "jack-3m5-stereo",
})


def test_which_catalog_parts_stand_beside_the_board_is_written_down() -> None:
    base = _component(None)
    found = set()
    for part in CATALOG:
        comp = dataclasses.replace(base, footprint_id=part.footprint_id, value=part.placed_value)
        if stands_off_board(comp, LOOKUP(part.footprint_id)):
            found.add(part.id)
    assert found == STANDS_OFF_BOARD


# -- a module says more in its value and stays the module -----------------------------------


def test_a_module_told_more_about_still_stands_beside_the_board() -> None:
    for part_id, value, known in (
        ("ws2812b-strip", "WS2812B x24", True), ("lcd-1602-i2c", "LCD1602 I2C 0x3F", True),
        ("tm1637-display", "TM1637 clock", True), ("tm1637-display", "TM16370", False),
        ("tm1637-display", "TX RX", False), ("power-header-2", "5V", False),
    ):
        part = catalog_part(part_id)
        assert part is not None
        comp = ComponentInstance(id="c", ref="J1", value=value, footprint_id=part.footprint_id,
                                 anchor=HoleCoord(2, 2), pin_names=part.pin_names)
        footprint = LOOKUP(part.footprint_id)
        assert footprint is not None
        art = art_for(comp, footprint)
        assert (art is not None) is known, value
    # The same header with other names on its pins is another thing.
    assert art_for(dataclasses.replace(comp, value="WS2812B x8", footprint_id="hdr-1x3", pin_names=()), LOOKUP("hdr-1x3")) is None


def test_a_pedal_s_jacks_are_drawn_as_jacks() -> None:
    """The ready pedals call theirs "Jack 6.35 mm IN" and "... OUT", which no catalog part is
    called, and both stood beside the board as plain grey boxes."""
    for part_id, value, known in (
        ("jack-6m35-mono", "Jack 6.35 mm IN", True), ("jack-6m35-mono", "Guitar", True),
        ("jack-6m35-stereo", "Input jack", True), ("jack-3m5-stereo", "Jack 3.5 mm phones", True),
        ("jack-6m35-stereo", "3 phase motor", False), ("jack-6m35-mono", "Jack 3.5 mm", False),
    ):
        part = catalog_part(part_id)
        assert part is not None
        comp = ComponentInstance(id="c", ref="J1", value=value, footprint_id=part.footprint_id,
                                 anchor=HoleCoord(2, 2), pin_names=part.pin_names)
        footprint = LOOKUP(part.footprint_id)
        assert footprint is not None
        assert (art_for(comp, footprint) is BY_CATALOG_ID[part_id]) is known, value


#: The things whose own drawing says which lug is which, by what each lug says where that is
#: not the pin's name. A module nobody drew by hand prints every name and is not listed.
LETTERED: dict[str, dict[str, str]] = {
    "footswitch-3pdt": {name: str(i) for i, name in enumerate(
        ("A1", "COM1", "B1", "A2", "COM2", "B2", "A3", "COM3", "B3"), 1)},
    "irf520-module": {}, "jack-3m5-stereo": {}, "jack-6m35-mono": {}, "jack-6m35-stereo": {},
    "ky-009-rgb-led": {"GND": "-"}, "ky-011-two-colour-led": {"GND": "-"}, "ky-016-rgb-led": {"GND": "-"},
    "ky-023-joystick": {}, "ky-040-encoder": {}, "max7219-matrix": {},
    "mt3608-boost": {"VIN+": "IN+", "VIN-": "IN-", "VOUT+": "OUT+", "VOUT-": "OUT-"},
    "relay-module-2ch": {}, "relay-module-4ch": {}, "tm1637-display": {}, "tp4056-module": {}, "xl6009-boost": {},
}


def _lug_letters(item: offboard.OffBoardItem, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """What is printed nearest to the end of each of the thing's wires, as it is painted."""
    said: list[tuple[QPointF, str]] = []
    real = offboard.draw_text

    def spy(painter: QPainter, at: QPointF, text: str, *args: object, **kwargs: object) -> None:
        said.append((painter.transform().map(at), text))
        real(painter, at, text, *args, **kwargs)  # type: ignore[arg-type]

    image = QImage(8, 8, QImage.Format.Format_ARGB32)
    with monkeypatch.context() as patch:
        patch.setattr(offboard, "draw_text", spy)
        painter = QPainter(image)
        item.paint(painter, None)
        painter.end()
    return [
        min(said, key=lambda one: math.dist((one[0].x(), one[0].y()), (land.x(), land.y())))[1]
        for land in item.lands()
    ]


def _beside(comp: ComponentInstance, edge: str) -> ComponentInstance:
    """``comp`` moved so that its pins are up against one edge of a 40 x 40 board."""
    footprint = LOOKUP(comp.footprint_id)
    assert footprint is not None
    holes = [at for _pin, at in all_pin_holes(comp, footprint)]
    cols, rows = [at.col for at in holes], [at.row for at in holes]
    col, row = comp.anchor.col, comp.anchor.row
    moved = {
        "left": (col - min(cols), row), "right": (col + 39 - max(cols), row),
        "top": (col, row - min(rows)), "bottom": (col, row + 39 - max(rows)),
    }[edge]
    return dataclasses.replace(comp, anchor=HoleCoord(*moved))


def test_every_wire_ends_on_the_lug_lettered_for_its_pin(monkeypatch: pytest.MonkeyPatch) -> None:
    """Wires were paired with lugs in the order that kept them from crossing, so a jack whose
    pads were turned about had its ground on the lug lettered T, and a display its SDA on
    SCL: soldered from the picture, the build is wired wrong. At every edge, every rotation
    and both ways round, each wire is its own pin's and ends on that pin's letter."""
    _app()
    base = create_empty_document(DocumentMeta(name="lugs", created="", modified=""))
    board = dataclasses.replace(base.board, cols=40, rows=40)
    lettered, edges = set(), set()
    for part in CATALOG:
        footprint = LOOKUP(part.footprint_id)
        plain = ComponentInstance(
            id="c", ref="X1", value=part.placed_value, footprint_id=part.footprint_id,
            anchor=HoleCoord(20, 20), pin_names=part.pin_names or (), symbol=part.symbol,
        )
        art = art_for(plain, footprint) if footprint is not None else None
        if footprint is None or art is None:
            continue
        module = art.key.startswith("module:")
        if not module and part.id not in LETTERED:
            continue
        lettered.add(part.id)
        names = dict(part.pin_names or ())
        said = {} if module else LETTERED[part.id]
        for edge in ("left", "right", "top", "bottom"):
            for rotation in (0, 90, 180, 270):
                for mirrored in (False, True):
                    comp = _beside(dataclasses.replace(plain, rotation=rotation, mirrored=mirrored), edge)
                    doc = dataclasses.replace(base, board=board, components=(comp,))
                    (item,) = offboard.things_for(
                        doc, LOOKUP, lambda _comp, number: QColor(1, 1, 1 + int(number)), {}, QRectF(0, 0, 100, 100)
                    )
                    edges.add(item.side)
                    letters = _lug_letters(item, monkeypatch)
                    where = (part.id, edge, rotation, mirrored)
                    ends = dict(flying_lead_routes(comp, footprint, board, offboard.FLYING_LEAD_PAST_EDGE_MM))
                    for cable, letter in zip(item.cables, letters, strict=True):
                        number = str(cable.colour.blue() - 1)
                        name = names.get(number, number)
                        assert letter == said.get(name, name), where
                        assert cable.end == QPointF(ends[number][-1].x, ends[number][-1].y), where
    assert set(LETTERED) <= lettered and len(lettered) > len(LETTERED) + 20
    assert len(edges) == 4


def test_a_jack_with_its_pins_named_the_other_way_about_keeps_its_letters(monkeypatch: pytest.MonkeyPatch) -> None:
    """The drawing letters T, R and S in the catalog's order; a part drawn by hand may have S first."""
    _app()
    base = create_empty_document(DocumentMeta(name="lugs", created="", modified=""))
    for footprint_id, names in (("wire-2", ("S", "T")), ("wire-3", ("S", "T", "R"))):
        comp = ComponentInstance(
            id="c", ref="J1", value="Guitar jack", footprint_id=footprint_id, anchor=HoleCoord(5, 0),
            pin_names=tuple((str(i), name) for i, name in enumerate(names, 1)),
        )
        doc = dataclasses.replace(base, components=(comp,))
        (item,) = offboard.things_for(doc, LOOKUP, lambda *_: QColor("red"), {}, QRectF(0, 0, 60, 40))
        assert _lug_letters(item, monkeypatch) == list(names)


def test_a_nine_volt_block_s_plus_is_by_its_round_stud() -> None:
    """The round stud is the plus of every 9 V block, and is on the right of the drawing."""
    _app()
    base = create_empty_document(DocumentMeta(name="lugs", created="", modified=""))
    for names in (("+", "-"), ("-", "+")):
        for rotation in (0, 180):
            comp = ComponentInstance(
                id="c", ref="BT1", value="9V", footprint_id="wire-2", anchor=HoleCoord(5, 0), symbol="battery",
                rotation=rotation, pin_names=tuple(zip(("1", "2"), names, strict=True)),  # type: ignore[arg-type]
            )
            doc = dataclasses.replace(base, components=(comp,))
            (item,) = offboard.things_for(doc, LOOKUP, lambda *_: QColor("red"), {}, QRectF(0, 0, 60, 40))
            assert item.turn == 0.0 and item.art is BY_CATALOG_ID["battery-9v-clip"]
            ends = dict(zip(names, item.lands(), strict=True))
            assert ends["+"].x() > 0 > ends["-"].x()


def test_two_jacks_side_by_side_keep_their_names_apart() -> None:
    """On the ready distortion "J3  Jack 6.35 mm OUT" ran into "J2  Jack 6.35 mm IN" beside
    it: a name wider than its thing goes on to another line, and says all it said."""
    _app()
    base = create_empty_document(DocumentMeta(name="names", created="", modified=""))
    jack = catalog_part("jack-6m35-mono")
    assert jack is not None
    doc = dataclasses.replace(base, components=tuple(
        ComponentInstance(id=ref, ref=ref, value=value, footprint_id="wire-2",
                          anchor=HoleCoord(col, 0), pin_names=jack.pin_names or ())
        for ref, value, col in (("J2", "Jack 6.35 mm IN", 5), ("J3", "Jack 6.35 mm OUT", 9))
    ))
    things = offboard.things_for(doc, LOOKUP, lambda *_: QColor("red"), {}, QRectF(0, 0, 60, 40))
    names = []
    for item in things:
        lines = offboard.tag_lines(item.comp, item._body.width())
        assert " ".join(lines).split() == [item.comp.ref, *item.comp.value.split()]
        names.append(item.mapRectToScene(item.name_rect()))
        assert item.boundingRect().contains(item.mapRectFromScene(names[-1]))
        assert not item._body.intersects(item.mapRectFromScene(names[-1]))
    first, second = names
    assert not first.intersects(second)
    assert offboard.tag_lines(ComponentInstance(id="b", ref="BT1", value="9V", footprint_id="wire-2",
                                                anchor=HoleCoord(1, 1)), 30.0) == ["BT1  9V"]


def test_a_name_with_wires_over_it_goes_to_the_other_side() -> None:
    """Beside the distortion the footswitch's nine wires came in over its own name."""
    _app()
    base = create_empty_document(DocumentMeta(name="names", created="", modified=""))
    switch = catalog_part("footswitch-3pdt")
    assert switch is not None
    doc = dataclasses.replace(base, components=(
        ComponentInstance(id="s", ref="SW1", value=switch.placed_value, footprint_id=switch.footprint_id,
                          anchor=HoleCoord(20, 3), rotation=90, pin_names=switch.pin_names or ()),
    ))
    (item,) = offboard.things_for(doc, LOOKUP, lambda *_: QColor("red"), {}, QRectF(0, 0, 60, 40))

    def wired_over() -> bool:
        return any(
            item.name_rect().contains(path.pointAtPercent(step / 60))
            for path, _colour, _points in item._paths() for step in range(61)
        )

    end = item.cables[4].end
    for down in (-40.0, 40.0):
        item.setPos(end.x() + 20.0, end.y() + down)
        for over in (False, True):
            if item._tag_over is not over:
                item.turn_name_over()
            offboard.stack([item])
            assert not wired_over(), (down, over)
            assert item.boundingRect().contains(item.name_rect())


def test_wires_passing_another_thing_go_under_it() -> None:
    """On the ready booster the footswitch's wires ran across the letters on the input jack."""
    _app()
    base = create_empty_document(DocumentMeta(name="lugs", created="", modified=""))
    jack = catalog_part("jack-6m35-mono")
    assert jack is not None
    jacks = tuple(
        ComponentInstance(id=ref, ref=ref, value=jack.placed_value, footprint_id="wire-2",
                          anchor=HoleCoord(col, 0), pin_names=jack.pin_names or ())
        for ref, col in (("J1", 5), ("J2", 15))
    )
    for components in (jacks, jacks[::-1]):
        doc = dataclasses.replace(base, components=components)
        things = offboard.things_for(doc, LOOKUP, lambda *_: QColor("red"), {}, QRectF(0, 0, 60, 40))
        assert {item.zValue() for item in things} == {offboard.OffBoardItem.LEVEL}
        near, far = sorted(things, key=lambda item: item.comp.ref)
        far.setPos(near.pos().x(), near.pos().y() - 50.0)
        near.setPos((far.pos() + far.cables[0].end) / 2)
        assert far.passes(near) and not near.passes(far)
        offboard.stack(things)
        assert near.zValue() > far.zValue()


def test_a_button_s_two_wires_do_not_cross() -> None:
    """Nothing tells a button's lugs apart, so its wires take them as they come."""
    _app()
    base = create_empty_document(DocumentMeta(name="lugs", created="", modified=""))
    for rotation in (0, 180):
        comp = ComponentInstance(
            id="c", ref="S1", value="", footprint_id="wire-2", anchor=HoleCoord(5, 0),
            rotation=rotation, symbol="button",  # type: ignore[arg-type]
        )
        doc = dataclasses.replace(base, components=(comp,))
        (item,) = offboard.things_for(doc, LOOKUP, lambda *_: QColor("red"), {}, QRectF(0, 0, 60, 40))
        first, second = item.lands()
        assert (first.x() < second.x()) == (item.cables[0].end.x() < item.cables[1].end.x())


def test_a_strip_is_as_long_as_it_says() -> None:
    part = catalog_part("ws2812b-strip")
    footprint = LOOKUP("hdr-1x3")
    assert part is not None and footprint is not None
    widths = []
    for value in ("WS2812B x3", "WS2812B", "WS2812B x12", "WS2812B 60 LED"):
        comp = ComponentInstance(id="c", ref="J1", value=value, footprint_id="hdr-1x3",
                                 anchor=HoleCoord(2, 2), pin_names=part.pin_names)
        art = art_for(comp, footprint)
        assert art is not None
        widths.append(art.size[0])
    assert widths[0] < widths[1] < widths[2] == widths[3]
    # What lights up is the row of them, 7 mm to each.
    glass = strip(3).window
    assert glass is not None and glass.width() == 21
    assert strip(40).size == strip(STRIP_MOST).size


def test_three_displays_on_one_edge_stand_together() -> None:
    """Straight along the edge the third had to go past the first two's cables: it is stood
    lower down instead, and the board stays large in the view."""
    outline = QRectF(0, 0, 76, 50)
    wanted = [
        Wanted(f"J{k}", size, tuple(QPointF(x + i, 53.0) for i in range(4)), (0.0, 1.0), (-size[0] / 2, 0.0))
        for k, (x, size) in enumerate(((38.0, (50.0, 24.0)), (43.0, (58.0, 32.4)), (33.0, (34.0, 19.0))))
    ]
    placed = lay_out(wanted, outline, {})
    whole = QRectF(outline)
    for rect in placed.values():
        whole = whole.united(rect)
    assert whole.width() < 200 and whole.height() < 200


def test_what_lights_up_lies_inside_the_thing_and_every_pin_has_its_own_lug() -> None:
    for part_id, art in BY_CATALOG_ID.items():
        w, h = art.size
        whole = QRectF(-w / 2 - 1, -h / 2 - 1, w + 2, h + 2)
        if art.window is not None:
            assert whole.contains(art.window), part_id
        part = catalog_part(part_id)
        assert part is not None
        footprint = LOOKUP(part.footprint_id)
        assert footprint is not None
        lands = art.lands(len(footprint.pins))
        assert len({(p.x(), p.y()) for p in lands}) == len(footprint.pins), part_id
        assert all(whole.contains(p) for p in lands), part_id


def test_a_module_on_a_cable_has_every_pin_on_its_board() -> None:
    """Drawn or not, a module's header is on the module: a row of twenty is wider than most."""
    drawn = 0
    for part in CATALOG:
        footprint = LOOKUP(part.footprint_id)
        if footprint is None:
            continue
        comp = ComponentInstance(id="c", ref="J1", value=part.placed_value, footprint_id=part.footprint_id,
                                 anchor=HoleCoord(2, 2), pin_names=part.pin_names or (), symbol=part.symbol)
        art = art_for(comp, footprint)
        if art is None or not art.key.startswith("module:"):
            continue
        drawn += "no drawing" not in art.source
        w, h = art.size
        lands = art.lands(len(footprint.pins))
        assert len({(p.x(), p.y()) for p in lands}) == len(footprint.pins), part.id
        assert all(abs(p.x()) + 1.27 <= w / 2 + 1e-6 and abs(p.y()) <= h / 2 for p in lands), part.id
    assert drawn == len(offboard._DRAWN)


def test_an_led_on_a_thing_is_on_the_thing() -> None:
    """A lamp's light goes where this says, so each is inside the picture and small beside it."""
    lit = {id_: [*art.lamps.values(), *((art.lamp,) if art.lamp is not None else ())]
           for id_, art in offboard.BY_CATALOG_ID.items()}
    assert {id_: len(lamps) for id_, lamps in lit.items() if lamps} == {
        "irf520-module": 1, "ky-009-rgb-led": 1, "ky-016-rgb-led": 1, "ky-011-two-colour-led": 1,
        "relay-module-1ch": 1, "relay-module-2ch": 2, "relay-module-4ch": 4}
    for id_, lamps in lit.items():
        w, h = offboard.BY_CATALOG_ID[id_].size
        for x, y, across in lamps:
            assert abs(x) + across / 2 < w / 2 and abs(y) + across / 2 < h / 2, id_
            assert across < min(w, h) * 0.4, id_
        assert len({y for _x, y, _across in lamps}) == len(lamps), id_
