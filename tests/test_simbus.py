"""An SSD1306 by its commands (src/perfboard_studio/simbus.py); the bus itself is tried with a
program in test_simchip.py."""

from __future__ import annotations

import pytest

from perfboard_studio.simbus import Oled


def tell(oled: Oled, *commands: int) -> None:
    oled.begin()
    oled.write(0x00)
    for command in commands:
        oled.write(command)


def draw(oled: Oled, *columns: int) -> None:
    oled.begin()
    oled.write(0x40)
    for column in columns:
        oled.write(column)


def started(*more: int) -> Oled:
    """One switched on, upright as its module stands and moving along the row and then down."""
    oled = Oled(0x3C)
    tell(oled, 0xAE, 0x8D, 0x14, 0x20, 0x00, 0xA1, 0xC8, 0xAF, *more)
    return oled


def dots(oled: Oled) -> set[tuple[int, int]]:
    pages = oled.screen(True).pages
    return {
        (at % 128, at // 128 * 8 + bit)
        for at, column in enumerate(pages) for bit in range(8) if column >> bit & 1
    }


def test_what_is_drawn_is_seen_only_switched_on_and_with_its_pump() -> None:
    oled = started()
    draw(oled, 0x01)
    assert dots(oled) == {(0, 0)}
    assert not any(oled.screen(False).pages)
    tell(oled, 0xAE)
    assert not dots(oled)
    without = Oled(0x3C)
    tell(without, 0xAF)
    draw(without, 0xFF)
    assert not dots(without)


def test_it_moves_along_the_row_and_on_to_the_next_inside_its_window() -> None:
    oled = started(0x21, 10, 11, 0x22, 2, 3)
    draw(oled, 1, 1, 1, 1, 0x80)
    assert dots(oled) == {(10, 23), (11, 16), (10, 24), (11, 24)}


def test_down_first_and_by_the_page_too() -> None:
    oled = started(0x20, 0x01, 0x21, 5, 6, 0x22, 0, 1)
    draw(oled, 1, 1, 1)
    assert dots(oled) == {(5, 0), (5, 8), (6, 0)}
    paged = started(0x20, 0x02, 0xB3, 0x04, 0x11)
    draw(paged, 1, 1)
    assert dots(paged) == {(20, 24), (21, 24)}


@pytest.mark.parametrize(("turned", "at"), [
    ((0xA1, 0xC8), (3, 0)), ((0xA0, 0xC8), (124, 0)), ((0xA1, 0xC0), (3, 63)),
    ((0xA0, 0xC0), (124, 63)),
])
def test_it_can_be_turned_either_way(turned: tuple[int, int], at: tuple[int, int]) -> None:
    oled = started(*turned)
    draw(oled, 0, 0, 0, 1)
    assert dots(oled) == {at}


def test_its_first_line_can_be_any() -> None:
    oled = started(0x40 | 11)
    draw(oled, 0x01)
    # What was the top line comes round at the bottom, eleven up from past the end.
    assert dots(oled) == {(0, 64 - 11)}


def test_inverted_all_lit_and_dimmed() -> None:
    oled = started(0xA7)
    draw(oled, 0xFF)
    assert len(dots(oled)) == 128 * 64 - 8
    tell(oled, 0xA6, 0xA5)
    assert len(dots(oled)) == 128 * 64
    bright = oled.screen(True).level
    tell(oled, 0x81, 0x00)
    assert 0 < oled.screen(True).level < bright


def test_a_control_byte_for_one_byte_only() -> None:
    oled = started()
    oled.begin()
    for value in (0x80, 0xB1, 0x40, 0x01):
        oled.write(value)
    assert dots(oled) == {(0, 8)}


def test_it_forgets_when_its_power_goes() -> None:
    oled = started()
    draw(oled, 0xFF)
    oled.forget()
    tell(oled, 0x8D, 0x14, 0xAF)
    assert not dots(oled)
