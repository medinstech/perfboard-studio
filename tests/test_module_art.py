"""What stands on a module the 3D view knows by name, and the plug in a vertical terminal.

A module's id says how big its board is and how tall its tallest part stands, and nothing
about what the parts are; ``ui/moduleart.py`` draws them for the modules it recognises by
the part's VALUE -- the two of the first real board, and the five the catalog offers.
Everything here holds the picture to the facts the checker uses: the parts stay on the
module's board and under its ``top`` (the height DRC measures), the module's pin names stop
short of them and are still left room to be read, they turn and flip with the part, and a
value or a board the layout was not drawn for keeps the plain block.
"""

from __future__ import annotations

import dataclasses
import math

import pytest

from perfboard_studio.catalog import CATALOG
from perfboard_studio.footprints import MODULE_PCB_MM, get_footprint
from perfboard_studio.model import ComponentInstance, HoleCoord
from perfboard_studio.ui.bodies import (
    PIN_NAME_HEIGHT_MM,
    PIN_NAME_MIN_SQUEEZE,
    pin_labels,
    placement_for,
)
from perfboard_studio.ui.moduleart import (
    ADAFRUIT_BLACK,
    ADAFRUIT_BLUE,
    DEVKIT_V1_BLACK,
    LM2596_MODULE,
    MODULE_ARTS,
    NAME_ROOM_ENOUGH_MM,
    NANO_MODULE,
    NODEMCU_BLACK,
    SN65HVD230_MODULE,
    SPARKFUN_RED,
    TQFP32_BODY_MM,
    TQFP32_LEG_MM,
    TQFP32_LEGS_PER_SIDE,
    TQFP32_PITCH_MM,
    fit_module_art,
    outline,
    recognise_module,
)

#: The two modules of the first real board laid out with this program, as it has them.
BUCK = "mod-2x2-p16-r7-43.18x21.08x12-s5"
BUCK_NAMES = (("1", "IN+"), ("2", "OUT+"), ("3", "IN-"), ("4", "OUT-"))
CAN = "mod-6x1-p1-r1-16x14.5x3-s8.5-o0x6"
CAN_NAMES = (("1", "3V3"), ("2", "GND"), ("3", "CTX"), ("4", "CRX"), ("5", "CANH"), ("6", "CANL"))

#: Catalog modules drawn as the plain block ON PURPOSE, each with the reason. A layout is
#: MEASURED -- from a maker's drawing, or from a calibrated photograph of the de-facto
#: standard board, cited with its scale and its error written in the layout -- and never
#: invented: a module there is nothing to measure it on is the block, which claims nothing.
#: ``test_a_module_drawn_as_the_block_is_one_on_purpose`` fails if one of these gains a
#: layout, so the reason cannot outlive the fact, or leaves the catalog. The ESP-01 and the
#: nRF24L01+ were here until their photographs were rectified onto their drawn boards, the
#: ESP32-CAM until its was rectified on its own pins, the DFPlayer Mini until its maker's
#: drawing was read for its socket and its chips' pads, and the PCF8574 QT until its Eagle
#: board was. Every module the catalogue sells is drawn as itself now.
DRAWN_AS_THE_BLOCK: dict[str, str] = {}

def _on_a_module(part) -> bool:  # type: ignore[no-untyped-def]
    """A catalog part on a module's own board, whatever shelf it is on: the GY-521 is a sensor."""
    footprint = get_footprint(part.footprint_id)
    return footprint is not None and footprint.body.archetype == "module-board"


#: The catalog's modules that are drawn as themselves, as choosing one places it: its
#: footprint, value and pin names.
CATALOG_MODULES = tuple(
    part for part in CATALOG if _on_a_module(part) and part.id not in DRAWN_AS_THE_BLOCK
)

PITCH = 2.54
TURNS = (0, 90, 180, 270)


def _part(
    footprint_id: str,
    value: str,
    names: tuple[tuple[str, str], ...] = (),
    rotation: int = 0,
    mirrored: bool = False,
) -> ComponentInstance:
    return ComponentInstance(
        id="part-1",
        ref="U1",
        value=value,
        footprint_id=footprint_id,
        anchor=HoleCoord(col=20, row=20),
        rotation=rotation,  # type: ignore[arg-type]
        mirrored=mirrored,
        pin_names=names,
    )


def _footprint(footprint_id: str):
    footprint = get_footprint(footprint_id)
    assert footprint is not None
    return footprint


# ---------------------------------------------------------------------- recognising one


@pytest.mark.parametrize(
    ("value", "key"),
    [
        ("LM2596S modülü (7,0 V'a ayarlı)", "lm2596-module"),
        ("lm2596 buck", "lm2596-module"),
        ("LM2596S-ADJ", "lm2596-module"),
        ("SN65HVD230 modülü", "sn65hvd230"),
        ("CJMCU-230", "sn65hvd230"),
        ("VP230 CAN", "sn65hvd230"),
        ("ESP32 DevKitC (38 pin)", "esp32-devkitc"),
        ("ESP32-C3-DevKitM-1", "esp32-c3-devkitm-1"),
        ("Arduino_Nano_v3.x", "arduino-nano"),  # KiCad's symbol, which a netlist brings
        ("NANO V3.0 CH340", "arduino-nano"),
        ("Raspberry Pi Pico H", "raspberry-pi-pico"),
        ("D1 mini", "wemos-d1-mini"),
        ("Pololu A4988", "pololu-a4988"),
        ("Pololu DRV8825", "pololu-drv8825"),
        ("SparkFun TB6612FNG", "sparkfun-tb6612fng"),
        ("Pololu DRV8833", "pololu-drv8833"),
        ("SparkFun Pro Micro 5V/16MHz", "sparkfun-pro-micro"),
        ("Adafruit ADS1115", "adafruit-ads1115"),
        ("ADS1015 STEMMA QT", "adafruit-ads1115"),
        ("Adafruit SCD-4x", "adafruit-scd4x"),
        ("SCD-41", "adafruit-scd4x"),
        ("SCD40", "adafruit-scd4x"),
        ("Adafruit DRV8871", "adafruit-drv8871"),
        ("Adafruit MAX4466 microphone amplifier", "adafruit-max4466"),
        ("MAX9814 AGC mic", "adafruit-max9814"),
        ("SparkFun ACS712 current sensor", "sparkfun-acs712"),
        ("SparkFun Soil Moisture Sensor", "sparkfun-soil-moisture"),
        ("Adafruit 1.14 TFT ST7789", "adafruit-tft-1-14"),
        ("SparkFun Thumb Joystick Breakout", "sparkfun-thumb-joystick"),
        ("SparkFun BOB-11722", "sparkfun-encoder-breakout"),
        ("Rotary Encoder Breakout - Illuminated", "sparkfun-encoder-breakout"),
        ("ESP32-S3-DevKitC-1", "esp32-s3-devkitc-1"),
        ("Seeed XIAO ESP32C3", "seeed-xiao-esp32c3"),
        ("XIAO-ESP32C3", "seeed-xiao-esp32c3"),
        ("Blue Pill", "blue-pill"),
        ("STM32F103C8T6 dev board", "blue-pill"),
        ("Seeed XIAO RP2040", "seeed-xiao-rp2040"),
        ("XIAO RP2040", "seeed-xiao-rp2040"),
        ("GY-521 MPU-6050", "gy-521"),
        ("GY521", "gy-521"),
        ("SSD1306 OLED", "ssd1306-oled"),
        ("SH1106 OLED", "sh1106-oled"),
        ("ESP-01", "esp-01"),
        ("nRF24L01+", "nrf24l01"),
    ],
)
def test_a_module_is_recognised_by_its_value(value: str, key: str) -> None:
    art = recognise_module(value)
    assert art is not None and art.key == key


@pytest.mark.parametrize(
    "value",
    [
        "",
        "MP1584",
        "10k",
        "Module",
        # The same footprint as one with a layout, and other parts on it.
        "Arduino Nano Every",
        "Arduino Nano 33 IoT",
        "Raspberry Pi Pico W",
        "Raspberry Pi Pico 2",
        "ESP32-DevKitC-VE",
        "LOLIN D1 mini Pro",
        # Same pins, another board: the StepStick clones are not Pololu's layout.
        "A4988",
        "A4988 StepStick",
        "DRV8825",
        # The other XIAO boards share the footprint and not the parts.
        "XIAO ESP32S3",
        "XIAO SAMD21",
        # A chip names no board: the MPU-6050 is on the GY-521 and on others.
        "MPU-6050",
        "GY-87",
        # The same pins on other boards.
        "ESP-01S",
        "nRF24L01+PA+LNA",
    ],
)
def test_a_value_nobody_wrote_a_layout_for_is_not_guessed(value: str) -> None:
    assert recognise_module(value) is None


#: Catalog entries that are one board under two names, and the layout they share: the
#: small OLEDs are sold with their supply pins printed in either order.
SHARED_LAYOUTS = {"ssd1306-i2c-gnd-vcc": "ssd1306-oled", "ssd1306-i2c-vcc-gnd": "ssd1306-oled",
                  "sh1106-i2c-gnd-vcc": "sh1106-oled", "sh1106-i2c-vcc-gnd": "sh1106-oled"}


@pytest.mark.parametrize("part", CATALOG_MODULES, ids=lambda part: part.id)
def test_every_catalog_module_is_drawn_as_what_is_on_it(part) -> None:
    """Chosen from the catalog, a module is drawn as itself and not as the block: the one
    place a person picks a module by name is the one place it must be recognised."""
    art = recognise_module(part.placed_value)
    assert art is not None and art.key == SHARED_LAYOUTS.get(part.id, part.id)
    placed = fit_module_art(
        _footprint(part.footprint_id),
        _part(part.footprint_id, part.placed_value, part.pin_names),
        PITCH,
        names_shown=False,
    )
    assert placed is not None and len(placed) == len(art.parts)


def test_a_module_drawn_as_the_block_is_one_on_purpose() -> None:
    """Every exception is a catalog module, has its reason, and really is drawn as the block:
    a layout written for one later means the exception has to go, and says so here."""
    from perfboard_studio.ui import view3d

    modules = {part.id: part for part in CATALOG if _on_a_module(part)}
    assert set(DRAWN_AS_THE_BLOCK) <= set(modules), "an exception the catalog no longer has"
    for part_id, why in DRAWN_AS_THE_BLOCK.items():
        part = modules[part_id]
        assert why.strip(), part_id
        assert recognise_module(part.placed_value) is None, f"{part_id} has a layout now"
        _body, _fp, pieces = _board_and_pieces(part.footprint_id, part.placed_value, part.pin_names)
        assert len([piece for piece in pieces if piece.rgb == view3d._MODULE_BLOCK_RGB]) == 1


def test_the_plaket_modules_get_their_parts() -> None:
    buck = fit_module_art(_footprint(BUCK), _part(BUCK, "LM2596S modülü", BUCK_NAMES), PITCH)
    assert buck is not None
    assert sorted(part.kind for part in buck) == sorted(part.kind for part in LM2596_MODULE.parts)
    can = fit_module_art(_footprint(CAN), _part(CAN, "SN65HVD230 modülü", CAN_NAMES), PITCH)
    assert can is not None
    assert {part.kind for part in can} >= {"soic8", "chip-r", "chip-c"}


def test_a_layout_is_only_drawn_on_a_board_it_was_drawn_for() -> None:
    # Another shape of board: the layout would hang off it.
    square = "mod-2x2-p6-r6-20x20x12-s5"
    assert fit_module_art(_footprint(square), _part(square, "LM2596"), PITCH) is None
    # The right board with another number of pins.
    six = "mod-3x2-p8-r7-43.18x21.08x12-s5"
    assert fit_module_art(_footprint(six), _part(six, "LM2596"), PITCH) is None
    # A breakout's layout is for one row of pins along one edge.
    two_rows = "mod-3x2-p2-r5-16x14.5x3-s8.5"
    assert fit_module_art(_footprint(two_rows), _part(two_rows, "SN65HVD230"), PITCH) is None
    # Not a module at all.
    assert fit_module_art(_footprint("dip-8"), _part("dip-8", "LM2596"), PITCH) is None


def test_a_board_a_little_off_the_drawing_still_fits_and_stretches_the_layout() -> None:
    other = "mod-2x2-p16-r7-44x21.5x12-s5"
    placed = fit_module_art(_footprint(other), _part(other, "LM2596", BUCK_NAMES), PITCH)
    assert placed is not None


# ---------------------------------------------------------------------- what is drawn


def _layouts():
    """Every layout on the footprint it was drawn for, with the names that part carries."""
    yield LM2596_MODULE, BUCK, BUCK_NAMES
    yield SN65HVD230_MODULE, CAN, CAN_NAMES
    for part in CATALOG_MODULES:
        art = recognise_module(part.placed_value)
        assert art is not None
        yield art, part.footprint_id, part.pin_names


def _cases():
    for art, footprint_id, names in _layouts():
        for rotation in TURNS:
            for mirrored in (False, True):
                yield art, footprint_id, names, rotation, mirrored


def _case_id(value) -> str:
    return value.key if hasattr(value, "key") else ""


def _bounds(part) -> tuple[float, float, float, float]:
    """What a placed part covers, as ``(x0, x1, y0, y1)``: its outline's box."""
    points = outline(part)
    xs = [x for x, _y in points]
    ys = [y for _x, y in points]
    return min(xs), max(xs), min(ys), max(ys)


#: The parts drawn as circles, whose boxes meet before their edges do.
_ROUND_KINDS = frozenset({"capsule", "hole"})

#: Parts that really are stacked, each with why: the only places one part is drawn over another.
STACKED: dict[tuple[str, str, str], str] = {
    ("esp32-cam", "microsd", "camera"): (
        "the OV2640 is taped onto the socket's shell, which is why its top is 4.5 mm up"
    ),
    ("esp32-cam", "microsd", "flex"): (
        "the camera's flex runs down off the socket's end to its connector, lying over the shell"
    ),
}


def _polygon_meets_box(points, box) -> bool:
    """Whether a convex polygon and an axis-aligned box share any area -- separating axes,
    written here rather than borrowed from ``moduleart`` so the two are checked against
    each other and not against themselves."""
    x0, x1, y0, y1 = box
    corners = ((x0, y0), (x1, y0), (x1, y1), (x0, y1))
    axes = [(1.0, 0.0), (0.0, 1.0)]
    for (ax, ay), (bx, by) in zip(points, (*points[1:], points[0]), strict=True):
        axes.append((ay - by, bx - ax))
    for nx, ny in axes:
        a = [x * nx + y * ny for x, y in points]
        b = [x * nx + y * ny for x, y in corners]
        if max(a) <= min(b) + 1e-9 or max(b) <= min(a) + 1e-9:
            return False
    return True


def test_every_layout_is_tested() -> None:
    assert {art.key for art, *_ in _cases()} == {art.key for art in MODULE_ARTS}


@pytest.mark.parametrize(
    ("art", "footprint_id", "names", "rotation", "mirrored"), list(_cases()), ids=_case_id
)
def test_every_part_stands_on_the_module_and_under_its_top(
    art, footprint_id: str, names, rotation: int, mirrored: bool
) -> None:
    footprint = _footprint(footprint_id)
    placement = placement_for(footprint, PITCH)
    top = float(footprint.body.dims["top"])
    component = _part(footprint_id, art.names[0], names, rotation, mirrored)
    placed = fit_module_art(footprint, component, PITCH, names_shown=False)
    assert placed is not None and len(placed) == len(art.parts)
    left = placement.centre_x - placement.size_x / 2
    right = placement.centre_x + placement.size_x / 2
    up = placement.centre_y - placement.size_y / 2
    down = placement.centre_y + placement.size_y / 2
    for part in placed:
        x0, x1, y0, y1 = _bounds(part)
        assert left - 1e-9 <= x0 and x1 <= right + 1e-9, part
        assert up - 1e-9 <= y0 and y1 <= down + 1e-9, part
        assert 0 <= part.height <= top


@pytest.mark.parametrize(("art", "footprint_id", "names"), list(_layouts()), ids=_case_id)
def test_no_two_parts_on_a_module_stand_in_one_place(art, footprint_id: str, names) -> None:
    placed = fit_module_art(_footprint(footprint_id), _part(footprint_id, art.names[0], names), PITCH)
    assert placed is not None
    solid = [part for part in placed if part.kind != "silk"]
    for index, part in enumerate(solid):
        for other in solid[index + 1 :]:
            if (art.key, part.kind, other.kind) in STACKED:
                continue
            # A part that is not turned is its own box, so measuring the turned one against
            # it is exact.
            turned, square = (other, part) if other.diagonal else (part, other)
            if part.kind in _ROUND_KINDS and other.kind in _ROUND_KINDS:
                # Two round parts are measured as circles: a capsule beside a mounting hole
                # shares a corner of their boxes and nothing of their metal.
                gap = math.hypot(part.x - other.x, part.y - other.y)
                assert gap >= (part.size_x + other.size_x) / 2, (part, other)
                continue
            assert not _polygon_meets_box(outline(turned), _bounds(square)), (part, other)


def test_a_part_taller_than_the_id_says_is_cut_to_it() -> None:
    low = "mod-2x2-p16-r7-43.18x21.08x8-s5"
    placed = fit_module_art(_footprint(low), _part(low, "LM2596", BUCK_NAMES), PITCH)
    assert placed is not None
    assert max(part.height for part in placed) == 8
    assert sum(part.kind == "can" for part in placed) == 2


def _strip(label) -> tuple[float, float, float, float]:
    """The strip a module's pin name is printed in: from its start to its room, its letters
    high and a fifth of a millimetre either side."""
    half = PIN_NAME_HEIGHT_MM / 2 + 0.2
    start, end = label.start, label.start + label.room
    xs = sorted((label.x + label.dx * start, label.x + label.dx * end))
    ys = sorted((label.y + label.dy * start, label.y + label.dy * end))
    return (
        xs[0] - (half if label.dx == 0 else 0),
        xs[1] + (half if label.dx == 0 else 0),
        ys[0] - (half if label.dy == 0 else 0),
        ys[1] + (half if label.dy == 0 else 0),
    )


@pytest.mark.parametrize(
    ("art", "footprint_id", "names", "rotation", "mirrored"), list(_cases()), ids=_case_id
)
def test_the_layout_leaves_the_pin_names_clear(
    art, footprint_id: str, names, rotation: int, mirrored: bool
) -> None:
    """The names run in from each pin across the module's board (``bodies.pin_labels``),
    as far as the room they are given. No part may stand on that strip, or the silkscreen
    the module carries is printed under a capacitor -- the turned chip of a Nano measured as
    the shape it is, which is not its box."""
    footprint = _footprint(footprint_id)
    component = _part(footprint_id, art.names[0], names, rotation, mirrored)
    placed = fit_module_art(footprint, component, PITCH)
    assert placed is not None
    labels = pin_labels(footprint, component, PITCH)
    # A header of two rows at one end prints its outer row's names on THIS board, outward,
    # laid out with the rest of the board's; the names on the module are what this holds.
    assert labels and any(label.on_module for label in labels)
    for label in labels:
        if not label.on_module:
            continue
        if label.backed:
            # Printed over the parts on its own tag, by the layout's own say-so: the next
            # test holds that to the layouts that ask for it.
            continue
        strip = _strip(label)
        for part in placed:
            if part.kind == "silk":
                continue
            assert not _polygon_meets_box(outline(part), strip), (label.name, part)


#: How wide a pin name is printed, per letter, at its full width -- generous for a sans
#: face, which is what the views print in, so the test fails before a view squeezes harder.
LETTER_MM = 0.6 * PIN_NAME_HEIGHT_MM


@pytest.mark.parametrize(("art", "footprint_id", "names"), list(_layouts()), ids=_case_id)
def test_every_name_on_a_module_is_left_room_to_be_read(art, footprint_id: str, names) -> None:
    """Stopping a name at the first part in its way only helps if what is left can be read:
    each is printed no narrower than the views print a name anywhere, or is given
    ``NAME_ROOM_ENOUGH_MM`` where its name is long -- which is how a real devkit's
    silkscreen is printed too, small beside its pins."""
    footprint = _footprint(footprint_id)
    component = _part(footprint_id, art.names[0], names)
    for label in pin_labels(footprint, component, PITCH):
        wanted = PIN_NAME_MIN_SQUEEZE * LETTER_MM * len(label.name)
        assert label.room >= min(wanted, NAME_ROOM_ENOUGH_MM) - 1e-9, label


def test_a_layout_drawn_round_the_names_leaves_them_as_they_were() -> None:
    """The room a name is given changes only where a part stands in it: the two modules of
    the first real board, whose layouts were drawn round the strip, print every name as the
    plain block does."""
    for footprint_id, names, value in ((BUCK, BUCK_NAMES, "LM2596S"), (CAN, CAN_NAMES, "SN65HVD230")):
        footprint = _footprint(footprint_id)
        drawn = pin_labels(footprint, _part(footprint_id, value, names), PITCH)
        plain = pin_labels(footprint, _part(footprint_id, "a module", names), PITCH)
        assert drawn == plain


@pytest.mark.parametrize(("art", "footprint_id", "names"), list(_layouts()), ids=_case_id)
def test_names_go_over_the_parts_only_where_the_real_board_leaves_them_no_room(
    art, footprint_id: str, names
) -> None:
    """A layout that says its real parts stand where the names go has every name printed
    over them on a tag, at the length a plain block would give it -- and no other layout has
    one name so, because elsewhere a name stops at the first part in its way."""
    footprint = _footprint(footprint_id)
    drawn = pin_labels(footprint, _part(footprint_id, art.names[0], names), PITCH)
    assert {label.backed for label in drawn} == {art.names_over_parts}
    if art.names_over_parts:
        plain = pin_labels(footprint, _part(footprint_id, "a module", names), PITCH)
        assert [dataclasses.replace(label, backed=False) for label in drawn] == list(plain)


def test_a_name_over_the_parts_is_only_ever_on_a_module() -> None:
    """The tag is for a module whose parts cover its names: a part on this board prints its
    names beside it, on the tag it always had, and nothing about that is a backed name."""
    from perfboard_studio.catalog import catalog_part

    dht = catalog_part("dht22")
    assert dht is not None
    footprint = _footprint(dht.footprint_id)
    labels = pin_labels(footprint, _part(dht.footprint_id, dht.placed_value, dht.pin_names), PITCH)
    assert labels and not any(label.backed or label.on_module for label in labels)


def test_the_regulator_is_at_the_end_the_input_pins_are() -> None:
    """Oriented by the pins' NAMES: a buck module described from its other end -- IN on the
    right and + along the bottom, the board turned half round -- is drawn with its input can
    and regulator on the right. IN on the right with + still along the top is the board's
    MIRROR image, which nobody makes, and that is the block."""
    footprint = _footprint(BUCK)
    centre = placement_for(footprint, PITCH).centre_x

    def regulator_x(names: tuple[tuple[str, str], ...]) -> float:
        placed = fit_module_art(footprint, _part(BUCK, "LM2596", names), PITCH)
        assert placed is not None
        return next(part.x for part in placed if part.kind == "to263")

    assert regulator_x(BUCK_NAMES) < centre
    turned = (("1", "OUT-"), ("2", "IN-"), ("3", "OUT+"), ("4", "IN+"))
    assert regulator_x(turned) > centre
    mirrored = (("1", "OUT+"), ("2", "IN+"), ("3", "OUT-"), ("4", "IN-"))
    assert fit_module_art(footprint, _part(BUCK, "LM2596", mirrored), PITCH) is None


def test_a_breakout_lies_away_from_its_header() -> None:
    """The chip sits on the board's side of the header. The same row of pins numbered the
    same way with the board on its OTHER side is the layout's mirror image -- the GY-521's
    footprint was one -- and is drawn as the block, which claims nothing."""
    footprint = _footprint(CAN)
    placed = fit_module_art(footprint, _part(CAN, "SN65HVD230", CAN_NAMES), PITCH)
    assert placed is not None
    chip = next(part for part in placed if part.kind == "soic8")
    assert chip.y * placement_for(footprint, PITCH).centre_y > 0  # the header is row 0
    other = "mod-6x1-p1-r1-16x14.5x3-s8.5-o0x-6"
    assert fit_module_art(_footprint(other), _part(other, "SN65HVD230", CAN_NAMES), PITCH) is None


def _cross(a: tuple[float, float], b: tuple[float, float]) -> float:
    return a[0] * b[1] - a[1] * b[0]


@pytest.mark.parametrize(("art", "footprint_id", "names"), list(_layouts()), ids=_case_id)
def test_every_layout_is_drawn_turned_and_never_mirrored(art, footprint_id: str, names) -> None:
    """Two directions of a layout -- the way a part faces, or from one part to another --
    laid on its footprint keep the winding they have in the layout as it is written down
    (``moduleart.DRAWN_HANDEDNESS``); a mirrored drawing winds them the other way. Measured
    on what ``fit_module_art`` placed rather than read off ``_frame``, so the whole of it is
    held to it -- and it is what would have caught the GY-521's footprint, whose board was
    on the wrong side of its header."""
    from perfboard_studio.ui.moduleart import DRAWN_HANDEDNESS

    placed = fit_module_art(_footprint(footprint_id), _part(footprint_id, art.names[0], names), PITCH, names_shown=False)
    assert placed is not None, art.key
    pairs = []
    for part, laid in zip(art.parts, placed, strict=True):
        drawn_axis = (0.0, 1.0) if part.along_v else (1.0, 0.0)
        laid_axis = (1.0, 0.0) if laid.axis == "x" else (0.0, 1.0)
        pairs.append(
            ((drawn_axis[0] * part.facing, drawn_axis[1] * part.facing),
             (laid_axis[0] * laid.facing, laid_axis[1] * laid.facing))
        )
    first, first_laid = art.parts[0], placed[0]
    for part, laid in zip(art.parts[1:], placed[1:], strict=True):
        pairs.append(
            ((part.u - first.u, part.v - first.v), (laid.x - first_laid.x, laid.y - first_laid.y))
        )
    for i, (drawn_a, laid_a) in enumerate(pairs):
        for drawn_b, laid_b in pairs[i + 1 :]:
            if abs(_cross(drawn_a, drawn_b)) > 0.5:
                kept = (_cross(laid_a, laid_b) > 0) == (_cross(drawn_a, drawn_b) > 0)
                assert kept == (DRAWN_HANDEDNESS[art.frame] > 0), art.key
                return
    raise AssertionError(f"{art.key}: nothing on it says which way round it is")


def test_an_hc_sr501_is_drawn_as_its_sheet_and_photograph_have_it() -> None:
    """The lens in the middle of the board, a hole at each end 28 mm apart, and the trigger
    jumper's three joints at the GND end of the board, on the far side of the lens from the
    header -- the corner TruSens' underside photograph and the top-side one agree on."""
    from perfboard_studio.ui.moduleart import HC_SR501_MODULE

    pir = next(part for part in CATALOG_MODULES if part.id == "hc-sr501")
    assert dict(pir.pin_names) == {"1": "VCC", "2": "OUT", "3": "GND"}
    footprint = _footprint(pir.footprint_id)
    placed = fit_module_art(footprint, _part(pir.footprint_id, pir.placed_value, pir.pin_names), PITCH)
    assert placed is not None
    placement = placement_for(footprint, PITCH)
    centre = (placement.centre_x, placement.centre_y)
    pins = {pin.number: (pin.d_col * PITCH, pin.d_row * PITCH) for pin in footprint.pins}
    lens = next(part for part in placed if part.kind == "fresnel")
    holes = [part for part in placed if part.kind == "hole"]
    jumper = next(part for part in placed if part.kind == "pads")
    assert (lens.x, lens.y) == pytest.approx(centre)
    assert len(holes) == 2 and math.dist((holes[0].x, holes[0].y), (holes[1].x, holes[1].y)) == pytest.approx(28.0)
    # The header's middle pin is 0.7 mm towards GND from the board's middle, 9.2 mm from it.
    assert pins["2"][0] - centre[0] == pytest.approx(0.7, abs=0.01)
    assert centre[1] - pins["2"][1] == pytest.approx(9.2, abs=0.01)
    # The jumper: nearer GND than VCC, and the far side of the lens from the header.
    assert math.dist((jumper.x, jumper.y), pins["3"]) < math.dist((jumper.x, jumper.y), pins["1"])
    assert (jumper.y - centre[1]) * (pins["2"][1] - centre[1]) < 0
    # Its top is the height the camera measured, and the id says no less.
    assert lens.height == pytest.approx(16.3)
    assert HC_SR501_MODULE.names_over_parts


def test_a_gy521_is_drawn_as_the_photograph_has_it() -> None:
    """The regulator by VCC with its three legs towards the header, the chip's pin-1 dot
    towards VCC too, the tantalum's + band towards INT, and the two mounting holes along the
    edge away from the header -- whichever way the header runs."""
    gy521 = next(part for part in CATALOG_MODULES if part.id == "gy-521")
    footprint = _footprint(gy521.footprint_id)
    placed = fit_module_art(footprint, _part(gy521.footprint_id, gy521.placed_value, gy521.pin_names), PITCH)
    assert placed is not None
    pins = {pin.number: (pin.d_col * PITCH, pin.d_row * PITCH) for pin in footprint.pins}
    vcc, int_ = pins["1"], pins["8"]
    assert gy521.pin_names[0] == ("1", "VCC") and gy521.pin_names[-1] == ("8", "INT")

    def nearer_vcc(part) -> bool:  # type: ignore[no-untyped-def]
        return math.dist((part.x, part.y), vcc) < math.dist((part.x, part.y), int_)

    regulator = next(part for part in placed if part.kind == "sot23-5")
    chip = next(part for part in placed if part.kind == "qfn")
    tantalum = next(part for part in placed if part.kind == "sma")
    holes = [part for part in placed if part.kind == "hole"]
    assert nearer_vcc(regulator)
    # The board stands above its header (y < 0), as a GY-521 read upright does.
    side = placement_for(footprint, PITCH).centre_y
    assert side < 0
    # Three legs towards the header: its front, the two legs, faces away from the row.
    assert regulator.axis == "y" and regulator.facing * side > 0
    # Mirrored along its axis, a QFN's dot is at its -x end: towards VCC at x = 0.
    assert chip.axis == "x" and chip.facing == -1
    assert tantalum.axis == "x" and tantalum.facing == 1  # + band towards INT
    assert tantalum.colour and len(holes) == 2
    assert all(abs(hole.y) > abs(chip.y) for hole in holes)  # along the far edge
    # On the board as it was before, below its header, the layout would be its mirror image,
    # and that is the block.
    old = "mod-8x1-p1-r1-21.2x16.4x1.5-s8.5-o0x6.7"
    assert fit_module_art(_footprint(old), _part(old, gy521.placed_value, gy521.pin_names), PITCH) is None


@pytest.mark.parametrize("art", MODULE_ARTS, ids=lambda art: art.key)
def test_every_layout_says_what_it_was_measured_on(art) -> None:
    """Measured, never invented: every layout names the drawing, the model, the board or the
    photograph its positions come from -- and one measured on a photograph of a board no
    maker draws says how it was scaled and how far off a position may be."""
    source = art.source.lower()
    words = ("drawing", "dimension", "datasheet", "model", "board", "photograph", "picture")
    assert any(word in source for word in words), art.key
    if "wikimedia commons" in source:
        assert "px/mm" in source and "to about" in source and "https://" in source, art.key


def test_every_repository_and_photograph_a_layout_names_is_credited() -> None:
    """A layout measured on someone's board file or photograph says so in its ``source``,
    and the shipped NOTICE credits it too: three lands named their repositories in the
    layout alone, and the NOTICE that goes out with the application never mentioned them."""
    import re
    from pathlib import Path

    import perfboard_studio.ui.moduleart as moduleart_module

    notice = (Path(moduleart_module.__file__).parent / "models" / "NOTICE.md").read_text(encoding="utf-8")
    for art in MODULE_ARTS:
        repositories = re.findall(r"github(?:\.com/| )([\w-]+/[\w.-]+?)[,;:)\s]", art.source + " ")
        photographs = re.findall(r"File:([^\s,)]+)", art.source)
        for name in repositories:
            assert f"github.com/{name}" in notice, (art.key, name)
        for name in photographs:
            assert f"File:{name}" in notice, (art.key, name)


def test_the_radios_stand_their_header_where_their_drawings_have_it() -> None:
    """The ESP-01's antenna is at the end away from its header and its flash beside its chip;
    the nRF24's antenna at the end away from its header, its crystal along the edge away from
    pin 1 -- each on the black board it is sold on."""
    parts = {part.id: part for part in CATALOG_MODULES}
    for part_id in ("esp-01", "nrf24l01"):
        part = parts[part_id]
        footprint = _footprint(part.footprint_id)
        placed = fit_module_art(footprint, _part(part.footprint_id, part.placed_value, part.pin_names), PITCH)
        assert placed is not None, part_id
        antenna = next(p for p in placed if p.kind == "pcb-antenna")
        centre = placement_for(footprint, PITCH)
        header = (sum(p.d_col for p in footprint.pins) / 8 * PITCH, sum(p.d_row for p in footprint.pins) / 8 * PITCH)
        away = (centre.centre_x - header[0], centre.centre_y - header[1])
        # The antenna lies beyond the board's centre, seen from the header.
        reach = (antenna.x - centre.centre_x) * away[0] + (antenna.y - centre.centre_y) * away[1]
        assert reach > 0, part_id
    nrf = parts["nrf24l01"]
    footprint = _footprint(nrf.footprint_id)
    placed = fit_module_art(footprint, _part(nrf.footprint_id, nrf.placed_value, nrf.pin_names), PITCH)
    assert placed is not None
    crystal = next(p for p in placed if p.kind == "hc49")
    assert crystal.y > placement_for(footprint, PITCH).centre_y  # the edge away from pin 1
    assert crystal.height == 3.6 and float(footprint.body.dims["top"]) == 3.8


@pytest.mark.parametrize("part_id", ["ssd1306-i2c-gnd-vcc", "ssd1306-i2c-vcc-gnd", "sh1106-i2c-gnd-vcc", "sh1106-i2c-vcc-gnd"])
def test_an_oled_is_its_glass_between_its_header_and_its_flex(part_id: str) -> None:
    """Either order of names is the same board: the header along the top, the panel's glass
    over nearly all of it with its ledge away from the header, the flex folded round the far
    edge, and a plated hole in each corner."""
    part = next(part for part in CATALOG_MODULES if part.id == part_id)
    footprint = _footprint(part.footprint_id)
    placed = fit_module_art(footprint, _part(part.footprint_id, part.placed_value, part.pin_names), PITCH)
    assert placed is not None
    glass = next(p for p in placed if p.kind == "oled")
    flex = next(p for p in placed if p.kind == "flex")
    holes = [p for p in placed if p.kind == "hole"]
    placement = placement_for(footprint, PITCH)
    assert glass.size_x * glass.size_y > 0.6 * placement.size_x * placement.size_y
    assert 0.0 < glass.y < flex.y  # the header is row 0, the board below it
    assert glass.axis == "y" and glass.facing == 1  # the ledge towards the flex
    assert len(holes) == 4 and all(hole.colour for hole in holes)


NANO = next(part for part in CATALOG_MODULES if part.id == "arduino-nano")


def _nano_usb_y(names: tuple[tuple[str, str], ...]) -> float:
    """Where a Nano described with these pin names has its USB socket, down the rows."""
    placed = fit_module_art(
        _footprint(NANO.footprint_id), _part(NANO.footprint_id, "Arduino Nano", names), PITCH
    )
    assert placed is not None
    return next(part.y for part in placed if part.kind == "usb")


def test_a_devkit_described_from_its_other_end_is_turned_by_its_names() -> None:
    """A two-column module is drawn so its landmark pin is where the layout has it: a Nano
    whose names run the other way down its columns still has its socket at the D13 end,
    and one whose pins carry no names is drawn as the catalog lays it out."""
    centre_y = placement_for(_footprint(NANO.footprint_id), PITCH).centre_y
    unnamed = _nano_usb_y(())
    assert unnamed > centre_y  # as the catalog has it: USB at the bottom, by D12 and D13
    assert _nano_usb_y(NANO.pin_names) == pytest.approx(unnamed)

    # The same Nano turned half round on its footprint: pin 1 is now in D12's hole, the far
    # column in the near one's.
    rows = len(NANO.pin_names) // 2
    names = dict(NANO.pin_names)
    from_the_other_end = tuple(
        (str(2 * row + column + 1), names[str(2 * (rows - 1 - row) + (1 - column) + 1)])
        for row in range(rows)
        for column in (0, 1)
    )
    assert _nano_usb_y(from_the_other_end) < centre_y
    # Numbered from the other end down the SAME columns, it would be a Nano's mirror image,
    # and that is the block.
    mirrored = tuple(
        (str(2 * row + column + 1), names[str(2 * (rows - 1 - row) + column + 1)])
        for row in range(rows)
        for column in (0, 1)
    )
    footprint = _footprint(NANO.footprint_id)
    assert fit_module_art(footprint, _part(NANO.footprint_id, NANO.placed_value, mirrored), PITCH) is None


def test_a_nanos_chip_stands_on_its_corner() -> None:
    """Turned an eighth, with its legs stopping short of its corners: the shape the pin
    names stop at is the chip's, reaching out exactly as far as its corner legs do."""
    assert any(part.kind == "tqfp32" and part.diagonal for part in NANO_MODULE.parts)
    placed = fit_module_art(
        _footprint(NANO.footprint_id), _part(NANO.footprint_id, "Arduino Nano"), PITCH
    )
    assert placed is not None
    chip = next(part for part in placed if part.kind == "tqfp32")
    assert chip.diagonal
    points = outline(chip)
    assert len(points) == 8
    leg_reach = (TQFP32_LEGS_PER_SIDE - 1) / 2 * TQFP32_PITCH_MM + TQFP32_LEG_MM / 2
    corner_reach = (chip.size_x / 2 + leg_reach) * math.sqrt(0.5)
    assert max(abs(x - chip.x) for x, _y in points) == pytest.approx(corner_reach)
    assert max(abs(y - chip.y) for _x, y in points) == pytest.approx(corner_reach)


# ---------------------------------------------------------------------- in 2D


def _qt_app():
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication(["perfboard-studio-tests"])


def _render_part(part_id: str):
    """One catalog module drawn by the 2D view alone, and what places its own frame in the
    picture. The scene is handed back too: the item dies with it."""
    _qt_app()
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtWidgets import QGraphicsScene

    from perfboard_studio.mcp.session import new_board
    from perfboard_studio.ui.view2d import ComponentItem

    part = next(p for p in CATALOG_MODULES if p.id == part_id)
    board = new_board(cols=40, rows=40).board
    component = _part(part.footprint_id, part.placed_value, part.pin_names)
    item = ComponentItem(component, _footprint(part.footprint_id), board, "top")
    scene = QGraphicsScene()
    scene.addItem(item)
    source = item.sceneBoundingRect()
    scale = 12.0
    image = QImage(int(source.width() * scale), int(source.height() * scale), QImage.Format.Format_ARGB32)
    image.fill(0)
    painter = QPainter(image)
    scene.render(painter, QRectF(0, 0, image.width(), image.height()), source)
    painter.end()
    return image, item, source, scale, component, scene


def _pixel_at(image, item, source, scale, component, x_mm: float, y_mm: float):
    from PySide6.QtCore import QPointF

    from perfboard_studio.ui.view2d import _local_offset_mm

    point = item.mapToScene(QPointF(*_local_offset_mm(x_mm, y_mm, component, "top")))
    return image.pixelColor(
        int((point.x() - source.left()) * scale), int((point.y() - source.top()) * scale)
    )


def test_the_2d_view_draws_what_is_on_a_recognised_module() -> None:
    """The block said nothing about which way round a module was, and the pin names stopped
    short of parts the 2D view did not show. A recognised module is its parts from above, in
    the colours the 3D view paints with (``ART_COLOURS``): the WROOM's steel can where the
    can is, and the board bare where nothing stands -- not the block across its middle."""
    from perfboard_studio.ui.moduleart import ART_COLOURS

    image, item, source, scale, component, _scene = _render_part("esp32-devkitc")
    assert item.art is not None
    can = next(part for part in item.art if part.kind == "rf-module")
    # The can's middle: from the far end's inset to where the antenna starts, along y.
    along = can.facing * (can.inset - can.antenna) / 2
    shield = _pixel_at(image, item, source, scale, component, can.x, can.y + along)
    expected = ART_COLOURS["shield"]
    assert (shield.red(), shield.green(), shield.blue()) == pytest.approx(
        (int(expected[1:3], 16), int(expected[3:5], 16), int(expected[5:7], 16)), abs=6
    )
    placement = placement_for(_footprint(component.footprint_id), PITCH)
    middle = _pixel_at(image, item, source, scale, component, placement.centre_x, placement.centre_y)
    assert middle.name() != "#1b1d22", "the block is still drawn across the module"


def test_a_module_board_is_the_colour_its_maker_makes_it() -> None:
    """A Pico is green and an Espressif devkit black; the rest keep the module style's blue.
    Only where the layout is drawn: a board coloured as a Pico is a board drawn as one."""
    from perfboard_studio.ui.moduleart import (
        ESPRESSIF_BLACK,
        PICO_MODULE,
        POLOLU_DRV8825_MODULE,
        board_colour_for,
    )

    colours = {
        part.id: board_colour_for(
            _footprint(part.footprint_id), _part(part.footprint_id, part.placed_value, part.pin_names), PITCH
        )
        for part in CATALOG_MODULES
    }
    assert colours == {
        "esp32-devkitc": ESPRESSIF_BLACK,
        "esp32-devkit-v1": DEVKIT_V1_BLACK,
        "esp32-c3-devkitm-1": ESPRESSIF_BLACK,
        "arduino-nano": None,
        "raspberry-pi-pico": PICO_MODULE.board_colour,
        "wemos-d1-mini": None,
        "blue-pill": None,  # blue, as its name says
        "pololu-a4988": PICO_MODULE.board_colour,
        "pololu-drv8825": POLOLU_DRV8825_MODULE.board_colour,
        "seeed-xiao-esp32c3": ESPRESSIF_BLACK,
        "esp32-s3-devkitc-1": ESPRESSIF_BLACK,
        "seeed-xiao-rp2040": ESPRESSIF_BLACK,
        "lm2596-module": None,  # the blue every seller's board is
        "hc-sr501": None,  # blue, as the photograph's is
        "sparkfun-tb6612fng": SPARKFUN_RED,
        "sparkfun-pro-mini": SPARKFUN_RED,
        "sparkfun-pro-micro": SPARKFUN_RED,
        "adafruit-tca9548a": ADAFRUIT_BLUE,
        "adafruit-ads1115": ADAFRUIT_BLACK,
        "adafruit-pcf8574-qt": ADAFRUIT_BLACK,
        "adafruit-scd4x": ADAFRUIT_BLACK,
        "adafruit-drv8871": ADAFRUIT_BLUE,
        "adafruit-max4466": ADAFRUIT_BLACK,
        "adafruit-max9814": ADAFRUIT_BLUE,
        "sparkfun-acs712": SPARKFUN_RED,
        "sparkfun-soil-moisture": SPARKFUN_RED,
        "adafruit-tft-1-14": ADAFRUIT_BLACK,
        "sparkfun-thumb-joystick": SPARKFUN_RED,
        "sparkfun-encoder-breakout": SPARKFUN_RED,
        "esp32-cam": ESPRESSIF_BLACK,
        "dfplayer-mini": ESPRESSIF_BLACK,
        "sparkfun-hx711": SPARKFUN_RED,
        "sparkfun-logic-level-converter": SPARKFUN_RED,
        "adafruit-ina219": ADAFRUIT_BLUE,
        "adafruit-ina219-stemma-qt": ADAFRUIT_BLACK,
        "adafruit-bme280": ADAFRUIT_BLUE,
        "adafruit-bmp280": ADAFRUIT_BLUE,
        "adafruit-bmp280-stemma-qt": ADAFRUIT_BLACK,
        "nodemcu-devkit-1.0": NODEMCU_BLACK,
        "pololu-drv8833": PICO_MODULE.board_colour,
        "gy-521": None,  # the photograph's blue is the module style's, within the lighting
        "ssd1306-i2c-gnd-vcc": None,
        "ssd1306-i2c-vcc-gnd": None,
        "sh1106-i2c-gnd-vcc": None,
        "sh1106-i2c-vcc-gnd": None,
        "esp-01": ESPRESSIF_BLACK,
        "nrf24l01": ESPRESSIF_BLACK,
    }
    # A Pico named on a board the layout was not drawn for is not coloured as one.
    square = "mod-2x20-p7-r1-30x30x3.5-s8.5"
    assert board_colour_for(_footprint(square), _part(square, "Raspberry Pi Pico"), PITCH) is None


def test_the_2d_view_paints_a_pico_green() -> None:
    from PySide6.QtGui import QColor

    from perfboard_studio.ui.moduleart import PICO_MODULE

    image, item, source, scale, component, _scene = _render_part("raspberry-pi-pico")
    assert item.board_colour == PICO_MODULE.board_colour
    placement = placement_for(_footprint(component.footprint_id), PITCH)
    # Bare board, below everything on it: the board's own colour, give or take the sheen.
    bare = _pixel_at(image, item, source, scale, component, placement.centre_x, placement.centre_y + 20)
    green = QColor(PICO_MODULE.board_colour)
    assert bare.hue() == pytest.approx(green.hue(), abs=12)
    assert bare.green() > bare.red() + 40 and bare.green() > bare.blue() + 40


def test_a_module_nobody_wrote_a_layout_for_keeps_its_block_in_2d() -> None:
    _qt_app()
    from perfboard_studio.mcp.session import new_board
    from perfboard_studio.ui.view2d import ComponentItem

    board = new_board(cols=40, rows=40).board
    plain = ComponentItem(_part(BUCK, "step-down module", BUCK_NAMES), _footprint(BUCK), board, "top")
    assert plain.art is None
    buck = ComponentItem(_part(BUCK, "LM2596S", BUCK_NAMES), _footprint(BUCK), board, "top")
    assert buck.art is not None


# ---------------------------------------------------------------------- in 3D

vtk = pytest.importorskip("vtk")


def _board_and_pieces(footprint_id: str, value: str, names, rotation: int = 0, mirrored: bool = False):
    from perfboard_studio.footprints import footprint_lookup
    from perfboard_studio.mcp.session import new_board
    from perfboard_studio.ui import view3d

    board = new_board(cols=40, rows=40).board
    lookup = footprint_lookup()
    component = _part(footprint_id, value, names, rotation, mirrored)
    body = view3d._world_body(lookup, component, board)
    footprint = lookup(footprint_id)
    assert body is not None and footprint is not None
    return body, footprint, view3d._module_pieces(body, footprint, component, board)


def test_a_recognised_module_draws_its_parts_and_not_the_block() -> None:
    from perfboard_studio.ui import view3d

    _body, _fp, pieces = _board_and_pieces(BUCK, "LM2596S", BUCK_NAMES)
    assert not [piece for piece in pieces if piece.rgb == view3d._MODULE_BLOCK_RGB]
    _body, _fp, plain = _board_and_pieces(BUCK, "step-down module", BUCK_NAMES)
    assert len([piece for piece in plain if piece.rgb == view3d._MODULE_BLOCK_RGB]) == 1
    for part in CATALOG_MODULES:
        _body, _fp, pieces = _board_and_pieces(part.footprint_id, part.placed_value, part.pin_names)
        assert not [piece for piece in pieces if piece.rgb == view3d._MODULE_BLOCK_RGB], part.id


def test_3d_and_the_step_file_paint_a_pico_green() -> None:
    """The colour the 2D view paints a module's board, the 3D view and the STEP export
    paint it too: one answer, ``moduleart.board_colour_for``."""
    from perfboard_studio.model import PerfDocument
    from perfboard_studio.ui import view3d
    from perfboard_studio.ui.export_step import step_palette
    from perfboard_studio.ui.moduleart import PICO_MODULE

    pico = next(part for part in CATALOG_MODULES if part.id == "raspberry-pi-pico")
    _body, footprint, pieces = _board_and_pieces(pico.footprint_id, pico.placed_value, pico.pin_names)
    green = view3d._rgb(PICO_MODULE.board_colour)
    assert pieces[0].rgb == green  # the module's own board, first

    from perfboard_studio.mcp.session import new_board

    document: PerfDocument = new_board(cols=40, rows=40)
    component = _part(pico.footprint_id, pico.placed_value, pico.pin_names)
    palette = step_palette(document)
    assert palette.body_rgb(footprint, component) == pytest.approx(green)
    plain = _part(pico.footprint_id, "a module")
    assert palette.body_rgb(footprint, plain) == palette.body_rgb(footprint)


def test_every_kind_of_part_has_a_builder() -> None:
    from typing import get_args

    from perfboard_studio.ui import view3d
    from perfboard_studio.ui.moduleart import ArtKind

    assert set(view3d._ART_BUILDERS) == set(get_args(ArtKind))
    used = {part.kind for art in MODULE_ARTS for part in art.parts}
    assert used <= set(get_args(ArtKind))


@pytest.mark.parametrize("rotation", TURNS)
@pytest.mark.parametrize("mirrored", [False, True])
def test_the_nanos_chip_is_drawn_on_its_corner(rotation: int, mirrored: bool) -> None:
    """The body and the legs are turned an eighth off the board's axes however the Nano
    is turned or flipped, and its pin-1 dot sits towards the end ``moduleart`` says."""
    from perfboard_studio.ui import view3d

    _body, _fp, pieces = _board_and_pieces(
        NANO.footprint_id, "Arduino Nano", NANO.pin_names, rotation, mirrored
    )
    turned = [
        piece
        for piece in pieces
        if not piece.instances and abs(piece.orientation[2] % 90.0 - 45.0) < 1e-6
    ]
    # The body and the legs, and the marking printed along a side.
    assert {piece.rgb for piece in turned} == {
        view3d._ART_EPOXY_RGB,
        view3d.LEAD_RGB,
        view3d._ART_INK_RGB,
    }
    # The legs reach out along the board's axes as far as the turned outline says --
    # measured on their points, since an actor's own bounds are the turned box of its box.
    legs = next(piece for piece in turned if piece.rgb == view3d.LEAD_RGB)
    matrix = view3d._actor_for(legs).GetMatrix()
    points = [
        matrix.MultiplyPoint((*legs.source.GetPoint(index), 1.0))
        for index in range(legs.source.GetNumberOfPoints())
    ]
    leg_reach = (TQFP32_LEGS_PER_SIDE - 1) / 2 * TQFP32_PITCH_MM + TQFP32_LEG_MM / 2
    corner_reach = (9.0 / 2 + leg_reach) * math.sqrt(0.5)
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    assert (max(xs) - min(xs)) / 2 == pytest.approx(corner_reach, abs=1e-6)
    assert (max(ys) - min(ys)) / 2 == pytest.approx(corner_reach, abs=1e-6)
    # The pin-1 dot is on the corner away from the USB socket, as Arduino's drawing has it.
    chip = next(piece for piece in turned if piece.rgb == view3d._ART_EPOXY_RGB)
    usb = next(piece for piece in pieces if piece.rgb == view3d._ART_USB_RGB)
    dot = min(
        (piece for piece in pieces if piece.rgb == view3d._ART_DOT_RGB),
        key=lambda piece: math.dist(piece.position[:2], chip.position[:2]),
    )
    assert math.dist(dot.position[:2], chip.position[:2]) < TQFP32_BODY_MM / 2 * math.sqrt(2)
    to_dot = (dot.position[0] - chip.position[0], dot.position[1] - chip.position[1])
    to_usb = (usb.position[0] - chip.position[0], usb.position[1] - chip.position[1])
    assert to_dot[0] * to_usb[0] + to_dot[1] * to_usb[1] < 0


@pytest.mark.parametrize("rotation", TURNS)
@pytest.mark.parametrize("mirrored", [False, True])
@pytest.mark.parametrize(
    ("footprint_id", "value", "names"),
    [
        (BUCK, "LM2596S", BUCK_NAMES),
        (CAN, "SN65HVD230", CAN_NAMES),
        *((part.footprint_id, part.placed_value, part.pin_names) for part in CATALOG_MODULES),
    ],
    ids=lambda value: value if isinstance(value, str) and not value.startswith("mod-") else "",
)
def test_what_is_drawn_stays_inside_the_envelope_drc_measures(
    footprint_id: str, value: str, names, rotation: int, mirrored: bool
) -> None:
    """Measured on the actors, as built: nothing past the module's board and nothing over
    the part's height but a mark standing its decal's tenth and a half proud."""
    from perfboard_studio.ui import view3d

    body, footprint, pieces = _board_and_pieces(footprint_id, value, names, rotation, mirrored)
    seat = float(footprint.body.dims["seat"])
    ceiling = footprint.body_height + view3d._DECAL_PROUD_MM + 1e-6
    for piece in pieces:
        x0, x1, y0, y1, z0, z1 = view3d._actor_for(piece).GetBounds()
        assert z1 <= ceiling, piece
        if z0 >= seat + MODULE_PCB_MM - 1e-6:  # on the module, not its pins or its posts
            assert body.x - body.size_x / 2 - 1e-6 <= x0 and x1 <= body.x + body.size_x / 2 + 1e-6
            assert body.y - body.size_y / 2 - 1e-6 <= y0 and y1 <= body.y + body.size_y / 2 + 1e-6


# ---------------------------------------------------------------------- a vertical terminal
#
# A pluggable block on a vertical header: KiCad's Phoenix MSTBVA header, sliced into ways
# like the side-entry block, with the plug drawn from Phoenix's MSTB 2,5/..-ST-5,08 sizes
# standing in it.


def _vertical(ways: int = 3, rotation: int = 0, mirrored: bool = False, header: bool = True):
    from perfboard_studio.footprints import footprint_lookup
    from perfboard_studio.mcp.session import new_board
    from perfboard_studio.ui import view3d

    board = new_board(cols=40, rows=40).board
    component = _part(f"screw-terminal-{ways}-v", "", (), rotation, mirrored)
    body = view3d._world_body(footprint_lookup(), component, board)
    assert body is not None and body.screws is not None
    models = view3d.vertical_header_models() if header else None
    return body, view3d._vertical_terminal_pieces(body, comp=component, header=models)


def _across(body, point) -> float:
    """How far ``point`` is from the pin row, towards the screw face."""
    cx = sum(x for x, _y in body.pins) / len(body.pins)
    cy = sum(y for _x, y in body.pins) / len(body.pins)
    nx, ny = body.screws
    return (point[0] - cx) * nx + (point[1] - cy) * ny


def test_the_header_slices_are_one_way_each_and_meet() -> None:
    """Each slice has its own pin at the origin and they butt end to end, so a way at every
    pin between a head and a tail is the whole header -- and they are the size the plug is
    drawn to stand in."""
    from perfboard_studio.ui import partmodels, view3d

    models = partmodels.vertical_header_models()
    assert models is not None, "the vertical header slices are missing from ui/models/"
    spans = []
    for model in models:
        body = model.body
        assert body is not None and len(body.bounds) == 6
        x0, y0, z0, x1, y1, z1 = body.bounds
        spans.append((round(x0, 3), round(x1, 3)))
        assert (z0, z1) == (0.0, view3d._VERTICAL_HEADER_HEIGHT_MM)
        # The model's +y is against the row; the plug's frame runs across it the other way.
        assert (-y1, -y0) == (view3d._VERTICAL_HEADER_BACK_MM, view3d._VERTICAL_HEADER_FRONT_MM)
    end = view3d._VERTICAL_HEADER_END_MM
    assert spans == [(-end, 2.54), (-2.54, 2.54), (-2.54, end)]
    for stem in (
        partmodels.VERTICAL_HEADER_HEAD,
        partmodels.VERTICAL_HEADER_WAY,
        partmodels.VERTICAL_HEADER_TAIL,
    ):
        assert get_footprint(stem) is None  # parts of a package, not something to place


def test_the_header_is_as_long_as_the_footprint_says() -> None:
    from perfboard_studio.ui import view3d

    for ways in (2, 3, 6):
        body, pieces = _vertical(ways)
        footprint = _footprint(f"screw-terminal-{ways}-v")
        # The header's own slices: one per pin, each going down at its pin.
        nylon = [
            p
            for p in pieces
            if p.rgb == view3d._rgb(body.style.fill) and not p.instances and p.position[2] == 0.0
        ]
        assert len(nylon) == ways
        x0, x1, y0, y1, _z0, z1 = _union(view3d, nylon)
        along = (x1 - x0) if body.axis == "x" else (y1 - y0)
        assert along == pytest.approx(footprint.body.dims["length"], abs=1e-3)
        assert z1 == pytest.approx(view3d._VERTICAL_HEADER_HEIGHT_MM)


def _union(view3d, pieces) -> tuple[float, ...]:
    boxes = [view3d._actor_for(piece).GetBounds() for piece in pieces]
    return (
        min(b[0] for b in boxes),
        max(b[1] for b in boxes),
        min(b[2] for b in boxes),
        max(b[3] for b in boxes),
        min(b[4] for b in boxes),
        max(b[5] for b in boxes),
    )


@pytest.mark.parametrize("header", [True, False])
def test_the_plug_stands_in_the_header_with_no_gap(header: bool) -> None:
    """Its foot is down in the header's pocket and its body rests on the header's rim: the
    gap a slab standing on a narrower slab showed between the two is not there."""
    from perfboard_studio.ui import view3d

    body, pieces = _vertical(3, header=header)
    lift = 0.0 if header else view3d._LIFT
    rim = view3d._VERTICAL_HEADER_HEIGHT_MM + lift
    plug = [
        piece
        for piece in pieces
        if piece.rgb == view3d._rgb(body.style.fill) and not piece.instances and piece.position[2] > 0
    ]
    foot = min(plug, key=lambda piece: view3d._actor_for(piece).GetBounds()[4])
    x0, x1, y0, y1, z0, z1 = view3d._actor_for(foot).GetBounds()
    assert z1 == pytest.approx(rim)
    assert z0 >= view3d._VERTICAL_CAVITY_FLOOR_MM
    for corner in ((x0, y0), (x1, y1)):
        assert (
            view3d._VERTICAL_CAVITY_BACK_MM
            <= _across(body, corner)
            <= view3d._VERTICAL_CAVITY_FRONT_MM
        )
    # The body's underside is the rim, exactly.
    lows = sorted(view3d._actor_for(piece).GetBounds()[4] for piece in plug if piece is not foot)
    assert lows[0] == pytest.approx(rim)


@pytest.mark.parametrize("rotation", TURNS)
@pytest.mark.parametrize("mirrored", [False, True])
@pytest.mark.parametrize("header", [True, False])
def test_a_vertical_terminals_screws_are_in_the_side_of_its_plug(
    rotation: int, mirrored: bool, header: bool
) -> None:
    """On a vertical header the plug stands on end: wires in from above, screws from the
    side -- the face ``VERTICAL_TERMINAL_SCREW_FACE`` names, turned with the part."""
    from perfboard_studio.geometry import transform_offset
    from perfboard_studio.ui import view3d

    body, pieces = _vertical(3, rotation, mirrored, header)
    fx, fy = transform_offset(*view3d.VERTICAL_TERMINAL_SCREW_FACE, rotation, mirrored)  # type: ignore[arg-type]
    assert body.screws == pytest.approx((fx, -fy))

    heads = [
        piece
        for piece in pieces
        if piece.rgb == view3d._TERMINAL_METAL_RGB and piece.material == view3d.STEEL
        and piece.instances
        and all(_across(body, point) > 0 for point in piece.instances)
    ]
    assert len(heads) == 1 and len(heads[0].instances) == 3
    front = body.across / 2 - view3d._PLUG_FACE_SETBACK_MM
    for (hx, hy, hz), (pin_x, pin_y) in zip(sorted(heads[0].instances), sorted(body.pins), strict=True):
        assert _across(body, (hx, hy)) == pytest.approx(front + view3d._DECAL_PROUD_MM)
        # Level with its own pin along the row, partway up the plug's body.
        nx, ny = body.screws
        assert abs((hx - pin_x) * ny - (hy - pin_y) * nx) < 1e-9
        assert view3d._VERTICAL_HEADER_HEIGHT_MM < hz < body.height


@pytest.mark.parametrize("rotation", TURNS)
@pytest.mark.parametrize("mirrored", [False, True])
@pytest.mark.parametrize("header", [True, False])
def test_a_vertical_terminal_stays_inside_its_envelope(
    rotation: int, mirrored: bool, header: bool
) -> None:
    """Measured on the actors as built: the header's, the plug's and every mark on them.
    The screw face is set back by what its marks stand out, so nothing passes the box DRC
    and the placer measure."""
    from perfboard_studio.ui import view3d

    body, pieces = _vertical(3, rotation, mirrored, header)
    lift = 0.0 if header else view3d._LIFT
    for piece in pieces:
        x0, x1, y0, y1, _z0, z1 = view3d._actor_for(piece).GetBounds()
        assert z1 <= body.height + lift + 1e-6, piece
        assert body.x - body.size_x / 2 - 1e-6 <= x0 and x1 <= body.x + body.size_x / 2 + 1e-6
        assert body.y - body.size_y / 2 - 1e-6 <= y0 and y1 <= body.y + body.size_y / 2 + 1e-6


def test_the_board_draws_the_header_from_kicad() -> None:
    """Through ``_pieces_for``, as a board is drawn: the header's slices, not the fallback."""
    from perfboard_studio.footprints import footprint_lookup
    from perfboard_studio.mcp.session import new_board
    from perfboard_studio.ui import partmodels, view3d

    board = new_board(cols=40, rows=40).board
    lookup = footprint_lookup()
    component = _part("screw-terminal-3-v", "")
    body = view3d._world_body(lookup, component, board)
    footprint = lookup("screw-terminal-3-v")
    assert body is not None and footprint is not None
    pieces = view3d._pieces_for(body, footprint, component, board)
    models = partmodels.vertical_header_models()
    assert models is not None
    meshes = {id(view3d._mesh(str(piece.path))) for model in models for piece in model.pieces}
    assert meshes <= {id(piece.source) for piece in pieces}


def test_only_a_vertical_terminal_has_a_screw_face() -> None:
    from perfboard_studio.footprints import footprint_lookup
    from perfboard_studio.mcp.session import new_board
    from perfboard_studio.ui import view3d

    board = new_board(cols=40, rows=40).board
    lookup = footprint_lookup()
    for footprint_id in ("screw-terminal-3", "dip-8", BUCK):
        body = view3d._world_body(lookup, _part(footprint_id, ""), board)
        assert body is not None and body.screws is None


def _name_box(label) -> tuple[float, float, float, float]:  # type: ignore[no-untyped-def]
    """The tag a name is printed on, as ``(x0, x1, y0, y1)`` in the footprint's frame: from
    its start along its run, as long as its letters or its room, a tag high."""
    length = min(LETTER_MM * len(label.name), label.room)
    a, b = label.start - 0.25, label.start + length + 0.25
    half = 0.9 * 1.7 / 2
    if label.dx:
        xs = (label.x + label.dx * a, label.x + label.dx * b)
        return min(xs), max(xs), label.y - half, label.y + half
    ys = (label.y + label.dy * a, label.y + label.dy * b)
    return label.x - half, label.x + half, min(ys), max(ys)


def _boxes_meet(a, b) -> bool:  # type: ignore[no-untyped-def]
    return a[0] < b[1] and b[0] < a[1] and a[2] < b[3] and b[2] < a[3]


#: A pin's pad ring, as a square this far either side of its centre.
PAD_HALF_MM = 0.8


@pytest.mark.parametrize(
    "part",
    [part for part in CATALOG if len({p.d_row for p in _footprint(part.footprint_id).pins}) > 1
     and len({p.d_col for p in _footprint(part.footprint_id).pins}) > 1],
    ids=lambda part: part.id,
)
def test_no_pin_name_runs_over_another_name_or_another_pins_pad(part) -> None:
    """A header of two rows at one end of a module printed the outer row's names across the
    inner row's pads and over its names -- "TXD" on "GND" on the ESP-01. Each row's names
    keep to their own side of the header now, on every catalog part with two rows or more."""
    footprint = _footprint(part.footprint_id)
    labels = pin_labels(footprint, _part(part.footprint_id, part.placed_value, part.pin_names), PITCH)
    boxes = [(label, _name_box(label)) for label in labels]
    for i, (label, box) in enumerate(boxes):
        for other, other_box in boxes[i + 1 :]:
            assert not _boxes_meet(box, other_box), (part.id, label.name, other.name)
        for pin in footprint.pins:
            if pin.number == label.number:
                continue
            x, y = pin.d_col * PITCH, pin.d_row * PITCH
            pad = (x - PAD_HALF_MM, x + PAD_HALF_MM, y - PAD_HALF_MM, y + PAD_HALF_MM)
            assert not _boxes_meet(box, pad), (part.id, label.name, pin.number)


# ---------------------------------------------------------------------- a chip's pin 1
#
# A chip's pin-1 dot is in a corner: at ``facing`` along its axis and at ``across`` across
# it. Both are read off the source each layout was measured on, both turn with the layout
# and with the part, and the two views put the dot in the same corner -- where the 2D view
# had it on one side of the axis and the 3D view on the other, whatever the chip was.

#: Each dotted chip on a catalog module, by its module and its marking, and the corner its
#: dot is in on the catalog's footprint as placed: (x, y) from the chip's middle, x along
#: the columns and y down the rows. ``None`` where the layout's source does not show the
#: dot, which is then not drawn. Each was read off the source its layout names, with the
#: catalog's footprint drawn the same way up beside it.
PIN_ONE_CORNERS: dict[tuple[str, str], tuple[int, int] | None] = {
    ("gy-521", "MPU-6050"): (-1, 1),  # Nevit Dilmen's photograph: towards VCC and the header
    ("esp-01", "ESP8266EX"): (-1, -1),  # SparkFun's photograph: towards GND and the antenna
    ("esp-01", "25Q80"): (1, -1),  # the same: towards the board's edge and the antenna
    ("nrf24l01", "24L01+"): None,  # Dmcole's photograph: the chip's top too dark to read
    ("raspberry-pi-pico", ""): None,  # KiCad's model: the flash a plain box
    ("raspberry-pi-pico", "RP2-B2"): None,  # and the RP2040 too
    ("esp32-devkitc", "CP2102N"): (1, -1),  # Espressif's PCB layout: the chamfered corner
    ("esp32-s3-devkitc-1", "CP2102N"): None,  # Espressif's drawing marks no pin 1
    ("esp32-c3-devkitm-1", ""): (1, -1),  # Espressif's PCB layout: U3's ring and chamfer
    ("pololu-a4988", "4988"): (1, -1),  # Pololu's photograph: nearest VMOT
    ("pololu-drv8825", ""): (1, -1),  # Pololu's photograph: VMOT end, trimmer side
    ("pololu-drv8833", "8833"): (1, 1),  # Pololu's picture: towards AOUT1
    ("sparkfun-tb6612fng", "TB6612"): (-1, -1),  # SparkFun's board: U1's pad 1, towards VM
    ("adafruit-tca9548a", "TCA9548A"): (-1, -1),  # Adafruit's board: U1's pad 1, towards VIN
    ("adafruit-ads1115", ""): (-1, 1),  # Adafruit's board: U1's pad 1, towards VIN and ADDR
    ("adafruit-pcf8574-qt", "PF574"): (-1, 1),  # Adafruit's board and photograph: towards VIN and the I2C header
    ("sparkfun-acs712", "ACS712"): (1, -1),  # SparkFun's board: U$1's pad 1, towards VCC, off the header
    ("adafruit-drv8871", ""): (-1, 1),  # Adafruit's photograph: U1's pin 1 towards IN2 and the header
    ("sparkfun-hx711", "HX711"): (-1, -1),  # SparkFun's board: U1's pad 1, towards AVDD and VCC
    # Adafruit's boards, both revisions: U1's pad 1, towards VIN+ and the shunt.
    ("adafruit-ina219", ""): (1, -1),
    ("adafruit-ina219-stemma-qt", ""): (1, -1),
    # NodeMCU's PCB print: the silkscreen's dot at U2's corner towards the antenna and D0.
    ("nodemcu-devkit-1.0", "CP2102"): (1, -1),
    # Edwiyanto's photograph: too soft to show the USB bridge's dot.
    ("esp32-devkit-v1", ""): None,
}

#: A chip of each dotted kind at its usual size: length along its axis, width, height.
_CHIP_SIZES: dict[str, tuple[float, float, float]] = {
    "qfn": (5.0, 5.0, 0.9),
    "soic8": (4.9, 6.0, 1.6),
    "so16": (9.9, 6.0, 1.75),
    "ssop24": (7.8, 7.6, 1.5),
    "sot23-8": (3.0, 3.0, 1.45),
    "msop10": (3.0, 4.9, 1.1),
    "tssop24": (7.8, 6.4, 1.2),
    "tssop28": (9.7, 6.4, 1.2),
    "tqfp32": (9.0, 9.0, 1.2),
}

#: How the 2D view's dot is told from everything else in a test: painted pure red.
_TEST_DOT = "#ff0000"


def _chip(kind: str, axis: str, facing: int, across: int):  # type: ignore[no-untyped-def]
    from perfboard_studio.ui.moduleart import PlacedArt

    length, width, height = _CHIP_SIZES[kind]
    size_x, size_y = (length, width) if axis == "x" else (width, length)
    return PlacedArt(
        kind=kind,  # type: ignore[arg-type]
        x=0.0,
        y=0.0,
        size_x=size_x,
        size_y=size_y,
        height=height,
        axis=axis,  # type: ignore[arg-type]
        facing=facing,
        text="",
        across=across,
    )


def _dots_painted(parts, monkeypatch, window):  # type: ignore[no-untyped-def]
    """The 2D view's art for ``parts``, in the footprint's own millimetres over ``window``
    (left, top, right, bottom), its pin-1 dots painted red: what a test reads them off."""
    _qt_app()
    from PySide6.QtGui import QColor, QImage, QPainter

    from perfboard_studio.ui import view2d

    real = view2d._art_colour
    monkeypatch.setattr(
        view2d, "_art_colour", lambda name: QColor(_TEST_DOT) if name == "dot" else real(name)
    )
    left, top, right, bottom = window
    scale = 40.0
    image = QImage(
        int((right - left) * scale), int((bottom - top) * scale), QImage.Format.Format_ARGB32
    )
    image.fill(0)
    painter = QPainter(image)
    painter.scale(scale, scale)
    painter.translate(-left, -top)
    view2d._paint_module_art(painter, parts)
    painter.end()
    return image, scale


def _red_middle(image, scale: float, window, box):  # type: ignore[no-untyped-def]
    """The middle of the red pixels inside ``box`` (x0, y0, x1, y1 in millimetres, in the
    picture ``_dots_painted`` made of ``window``), or ``None``."""
    left, top = window[0], window[1]
    x0, y0, x1, y1 = box
    xs: list[float] = []
    ys: list[float] = []
    for py in range(max(0, int((y0 - top) * scale)), min(image.height(), int((y1 - top) * scale))):
        for px in range(max(0, int((x0 - left) * scale)), min(image.width(), int((x1 - left) * scale))):
            colour = image.pixelColor(px, py)
            if colour.red() > 200 and colour.green() < 80 and colour.blue() < 80 and colour.alpha() > 200:
                xs.append(left + (px + 0.5) / scale)
                ys.append(top + (py + 0.5) / scale)
    if not xs:
        return None
    return sum(xs) / len(xs), sum(ys) / len(ys)


def _sign(value: float) -> int:
    return 1 if value > 0 else -1


def test_the_boards_own_pin_names_are_drawn_only_where_the_window_prints_none() -> None:
    """Option C, chosen 2026-11-26 from three candidates: a module's silkscreen names for
    its pins, and a title the window's names would be printed over, are drawn only where
    the window prints no names of its own -- the pinout card -- so a pin is never named
    twice, and a name is never printed over the board's own words. Only printing is."""
    for art in MODULE_ARTS:
        assert all(part.kind == "silk" for part in art.parts if part.under_names), art.key
    footprint_id = next(part.footprint_id for part in CATALOG if part.id == "adafruit-pcf8574-qt")
    names = next(part.pin_names for part in CATALOG if part.id == "adafruit-pcf8574-qt")
    component = _part(footprint_id, "PCF8574", names)
    shown = fit_module_art(_footprint(footprint_id), component, PITCH)
    alone = fit_module_art(_footprint(footprint_id), component, PITCH, names_shown=False)
    assert shown is not None and alone is not None
    printed = {part.text for part in shown if part.kind == "silk"}
    assert printed == {"I2C GPIO Expander"}
    assert {"PCF8574", "P7", "P0", "VIN", "SDA", "A0"} <= {part.text for part in alone}


def test_every_chip_on_a_layout_says_where_its_pin_1_is() -> None:
    """A dotted chip declares its corner, or says (0) that its source does not show one --
    so no layout leaves a dot to a default side, which is how half of them came to be on
    the wrong one. A chip turned on its corner has that corner for its feature."""
    from perfboard_studio.ui.moduleart import PIN_ONE_KINDS, SIDED_KINDS

    for art in MODULE_ARTS:
        for part in art.parts:
            if part.kind in SIDED_KINDS:
                assert part.across in (-1, 1), (art.key, part.kind)
            elif part.kind not in PIN_ONE_KINDS or part.diagonal:
                assert part.across is None, (art.key, part.kind)
            else:
                assert part.across in (-1, 0, 1), (art.key, part.kind, part.text)


def test_every_dotted_chip_on_a_catalog_module_has_its_corner_recorded() -> None:
    from perfboard_studio.ui.moduleart import PIN_ONE_KINDS

    found = set()
    for part in CATALOG_MODULES:
        component = _part(part.footprint_id, part.placed_value, part.pin_names)
        placed = fit_module_art(_footprint(part.footprint_id), component, PITCH)
        assert placed is not None, part.id
        found |= {
            (part.id, chip.text)
            for chip in placed
            if chip.kind in PIN_ONE_KINDS and not chip.diagonal
        }
    assert found == set(PIN_ONE_CORNERS)


@pytest.mark.parametrize("kind", sorted(_CHIP_SIZES))
def test_2d_puts_a_chips_dot_in_its_pin_1_corner(kind: str, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Every 2D builder, along either axis, facing either way, pin 1 on either side: the
    dot in that corner, and none where there is none to draw. The 2D view paints a module's
    art in the footprint's frame and turns the whole picture with the part, so this frame
    is the one place the corner is decided."""
    import itertools

    window = (-8.0, -8.0, 8.0, 8.0)
    for axis, facing, across in itertools.product("xy", (1, -1), (1, -1, 0)):
        image, scale = _dots_painted([_chip(kind, axis, facing, across)], monkeypatch, window)
        middle = _red_middle(image, scale, window, window)
        if not across:
            assert middle is None, (kind, axis, facing)
            continue
        assert middle is not None, (kind, axis, facing, across)
        corner = (facing, across) if axis == "x" else (across, facing)
        assert (_sign(middle[0]), _sign(middle[1])) == corner, (kind, axis, facing, across)
        # In the corner, not on the middle of an edge.
        assert min(abs(middle[0]), abs(middle[1])) > 0.5, (kind, axis, facing, across)


@pytest.mark.parametrize("kind", sorted(_CHIP_SIZES))
@pytest.mark.parametrize("rotation", TURNS)
@pytest.mark.parametrize("mirrored", [False, True])
def test_3d_puts_a_chips_dot_in_its_pin_1_corner_however_it_is_turned(
    kind: str, rotation: int, mirrored: bool
) -> None:
    """Every 3D builder, the part turned and flipped every way: the dot is where the same
    turn takes the chip's pin-1 corner, and there is none where there is none to draw."""
    import itertools

    from perfboard_studio.geometry import transform_offset
    from perfboard_studio.mcp.session import new_board
    from perfboard_studio.ui import view3d

    board = new_board(cols=40, rows=40).board
    component = _part(BUCK, "a part", (), rotation, mirrored)  # only its turn is read
    for axis, facing, across in itertools.product("xy", (1, -1), (1, -1, 0)):
        solid = view3d._art_solid(_chip(kind, axis, facing, across), component, board, 1.6)
        dots = [piece for piece in view3d._art_pieces(solid) if piece.rgb == view3d._ART_DOT_RGB]
        if not across:
            assert not dots, (kind, axis, facing)
            continue
        assert len(dots) == 1, (kind, axis, facing, across)
        corner = (facing, across) if axis == "x" else (across, facing)
        wx, wy = transform_offset(float(corner[0]), float(corner[1]), rotation, mirrored)  # type: ignore[arg-type]
        dx, dy = dots[0].position[0] - solid.x, dots[0].position[1] - solid.y
        # The world's y runs up the board, the rows down it.
        assert (_sign(dx), _sign(dy)) == (_sign(wx), _sign(-wy)), (kind, axis, facing, across)
        assert min(abs(dx), abs(dy)) > 0.5, (kind, axis, facing, across)


def _corner_qfn(axis: str, facing: int):  # type: ignore[no-untyped-def]
    from perfboard_studio.ui.moduleart import PlacedArt

    return PlacedArt(
        kind="qfn", x=0.0, y=0.0, size_x=7.0, size_y=7.0, height=0.9, axis=axis,  # type: ignore[arg-type]
        facing=facing, text="", diagonal=True, across=0,
    )


@pytest.mark.parametrize("axis", ["x", "y"])
@pytest.mark.parametrize("facing", [1, -1])
def test_2d_turns_a_qfn_on_its_corner_and_puts_its_dot_on_the_axis(
    axis: str, facing: int, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    """The Pro Micro's ATmega32U4 stands on its corner, as the Pro Mini's TQFP does: the square
    is turned an eighth of a turn, so its diagonal lies along the axis, the dot sits in the
    corner ``facing`` names (on the axis) and the box's own corners are bare board."""
    window = (-8.0, -8.0, 8.0, 8.0)
    image, scale = _dots_painted([_corner_qfn(axis, facing)], monkeypatch, window)
    middle = _red_middle(image, scale, window, window)
    assert middle is not None
    along, across = (middle[0], middle[1]) if axis == "x" else (middle[1], middle[0])
    assert _sign(along) == facing and abs(along) > 2.5, middle
    assert abs(across) < 0.4, middle
    # A square 7 mm chip is 9.9 mm over its corners, and its corners are on the axes.
    def painted(x_mm: float, y_mm: float) -> bool:
        colour = image.pixelColor(int((x_mm - window[0]) * scale), int((y_mm - window[1]) * scale))
        return colour.alpha() > 0

    assert painted(4.6, 0.0) and painted(0.0, 4.6)
    assert not painted(3.3, 3.3), "the corner of the unturned square is still painted"


@pytest.mark.parametrize("rotation", TURNS)
@pytest.mark.parametrize("mirrored", [False, True])
@pytest.mark.parametrize("axis", ["x", "y"])
@pytest.mark.parametrize("facing", [1, -1])
def test_3d_turns_a_qfn_on_its_corner_and_puts_its_dot_on_the_axis(
    axis: str, facing: int, rotation: int, mirrored: bool
) -> None:
    from perfboard_studio.geometry import transform_offset
    from perfboard_studio.mcp.session import new_board
    from perfboard_studio.ui import view3d

    board = new_board(cols=40, rows=40).board
    component = _part(BUCK, "a part", (), rotation, mirrored)
    solid = view3d._art_solid(_corner_qfn(axis, facing), component, board, 1.6)
    assert solid.corner is not None
    pieces = view3d._art_pieces(solid)
    dots = [piece for piece in pieces if piece.rgb == view3d._ART_DOT_RGB]
    assert len(dots) == 1
    local = (float(facing), 0.0) if axis == "x" else (0.0, float(facing))
    wx, wy = transform_offset(local[0], local[1], rotation, mirrored)  # type: ignore[arg-type]
    dx, dy = dots[0].position[0] - solid.x, dots[0].position[1] - solid.y
    # On the axis the part's facing turns to, the world's y up where the rows run down.
    assert abs(dx * wy + dy * wx) < 1e-6 * (1 + abs(dx) + abs(dy)), (dx, dy, wx, wy)
    assert dx * wx - dy * wy > 2.5


@pytest.mark.parametrize("key", sorted(PIN_ONE_CORNERS))
def test_both_views_put_each_catalog_chips_dot_where_its_source_has_it(key, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """The 2D and the 3D dot in the corner the photograph, the board or the drawing shows,
    on the module as the catalog places it -- or neither view drawing one."""
    from perfboard_studio.ui import view3d

    part_id, text = key
    part = next(p for p in CATALOG_MODULES if p.id == part_id)
    component = _part(part.footprint_id, part.placed_value, part.pin_names)
    placed = fit_module_art(_footprint(part.footprint_id), component, PITCH)
    assert placed is not None
    chip = next(p for p in placed if p.text == text and p.kind in _CHIP_SIZES)
    box = (
        chip.x - chip.size_x / 2,
        chip.y - chip.size_y / 2,
        chip.x + chip.size_x / 2,
        chip.y + chip.size_y / 2,
    )
    expected = PIN_ONE_CORNERS[key]

    # 2D, in the footprint's frame.
    xs = [p.x - p.size_x / 2 for p in placed] + [p.x + p.size_x / 2 for p in placed]
    ys = [p.y - p.size_y / 2 for p in placed] + [p.y + p.size_y / 2 for p in placed]
    window = (min(xs) - 1, min(ys) - 1, max(xs) + 1, max(ys) + 1)
    image, scale = _dots_painted(placed, monkeypatch, window)
    middle = _red_middle(image, scale, window, box)
    # 3D, on a board: the dot on this chip, back in the footprint's frame (y down the rows).
    _body, _fp, pieces = _board_and_pieces(part.footprint_id, part.placed_value, part.pin_names)
    x0, y0 = component.anchor.col * PITCH, component.anchor.row * PITCH
    dots = [
        (piece.position[0] - x0, -piece.position[1] - y0)
        for piece in pieces
        if piece.rgb == view3d._ART_DOT_RGB
    ]
    on_chip = [(x, y) for x, y in dots if box[0] < x < box[2] and box[1] < y < box[3]]
    if expected is None:
        assert middle is None and not on_chip
        return
    assert middle is not None and len(on_chip) == 1
    assert (_sign(middle[0] - chip.x), _sign(middle[1] - chip.y)) == expected
    assert (_sign(on_chip[0][0] - chip.x), _sign(on_chip[0][1] - chip.y)) == expected


@pytest.mark.parametrize(
    "part_id",
    [
        "esp32-devkitc",
        "esp32-c3-devkitm-1",
        "pololu-a4988",
        "pololu-drv8825",
        "pololu-drv8833",
        "sparkfun-tb6612fng",
    ],
)
def test_a_chips_pin_1_turns_with_its_layout(part_id: str) -> None:
    """A module described from its other end is its layout turned half round, and a chip's
    pin 1 turns with it: to the other end AND the other side. Turning the end alone, as the
    builders once did, is a mirror image of the chip."""
    part = next(p for p in CATALOG_MODULES if p.id == part_id)
    footprint = _footprint(part.footprint_id)
    placement = placement_for(footprint, PITCH)
    cx, cy = placement.centre_x, placement.centre_y

    # The names turned half round about the middle of the PINS, which on a board with an
    # antenna past its end is not the middle of the board; the art turns about the board's.
    xs = [pin.d_col * PITCH for pin in footprint.pins]
    ys = [pin.d_row * PITCH for pin in footprint.pins]
    mx, my = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2

    def at(x: float, y: float) -> tuple[float, float]:
        return (round(x - mx, 3) + 0.0, round(y - my, 3) + 0.0)

    names = dict(part.pin_names)
    by_place = {at(pin.d_col * PITCH, pin.d_row * PITCH): pin.number for pin in footprint.pins}
    turned = tuple(
        (pin.number, names[by_place[at(2 * mx - pin.d_col * PITCH, 2 * my - pin.d_row * PITCH)]])
        for pin in footprint.pins
    )
    straight = fit_module_art(
        footprint, _part(part.footprint_id, part.placed_value, part.pin_names), PITCH
    )
    round_ = fit_module_art(footprint, _part(part.footprint_id, part.placed_value, turned), PITCH)
    assert straight is not None and round_ is not None
    chips = [p for p in straight if p.kind in _CHIP_SIZES and p.across]
    assert chips
    for chip in chips:
        other = next(p for p in round_ if p.kind == chip.kind and p.text == chip.text)
        assert (other.x - cx, other.y - cy) == pytest.approx((cx - chip.x, cy - chip.y))
        assert (other.axis, other.facing, other.across) == (chip.axis, -chip.facing, -chip.across)
