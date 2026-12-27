"""A character display's controller by its commands (src/perfboard_studio/simlcd.py)."""

from __future__ import annotations

import pytest

from perfboard_studio.simlcd import LcdMemory, character, clock, read_out, screen


def send(memory: LcdMemory, value: int, *, letter: bool = False) -> LcdMemory:
    """One byte over eight wires, or in two halves where it has been told four."""
    halves = [value] if memory.eight_bits else [value, value << 4 & 0xF0]
    for each in halves:
        data = [bool(each >> k & 1) for k in range(8)]
        for enable in (False, True, False):
            memory = clock(memory, (letter, False, enable, *data))
    return memory


def write(memory: LcdMemory, text: str) -> LcdMemory:
    for letter in text.encode("ascii"):
        memory = send(memory, letter, letter=True)
    return memory


def ready(*, eight_bits: bool = True) -> LcdMemory:
    memory = LcdMemory()
    for command in (0x38 if eight_bits else 0x20, 0x38 if eight_bits else 0x28, 0x0C, 0x01):
        memory = send(memory, command)
    return memory


def rows(memory: LcdMemory, columns: int = 16, count: int = 2) -> tuple[str, ...]:
    return screen(memory, 1.0, columns, count).text


@pytest.mark.parametrize("eight_bits", [True, False])
def test_letters_go_where_the_address_is(eight_bits: bool) -> None:
    memory = write(ready(eight_bits=eight_bits), "one")
    memory = write(send(memory, 0x80 | 0x45), "two")
    assert rows(memory) == ("one", "     two")


def test_the_first_line_runs_on_into_the_second_after_forty() -> None:
    memory = write(ready(), "x" * 40 + "y")
    assert rows(memory) == ("x" * 16, "y")
    assert memory.address == 0x41


def test_what_is_seen_moves_and_comes_home() -> None:
    memory = write(ready(), "hello")
    left = send(send(memory, 0x18), 0x18)
    assert rows(left)[0] == "llo"
    right = send(memory, 0x1C)
    assert rows(right)[0] == " hello"
    assert rows(send(left, 0x02))[0] == "hello"


def test_a_right_to_left_display_writes_backwards() -> None:
    memory = send(send(ready(), 0x04), 0x80 | 4)
    assert rows(write(memory, "olleh"))[0] == "hello"


def test_a_ticker_shifts_as_it_is_written() -> None:
    memory = send(send(ready(), 0x07), 0x80 | 16)
    assert rows(write(memory, "abc"))[0] == " " * 13 + "abc"


def test_the_cursor_is_where_the_next_letter_goes() -> None:
    memory = write(send(ready(), 0x0E), "ab")
    assert screen(memory, 1.0, 16, 2).cursor == (2, 0)
    assert screen(send(memory, 0x0C), 1.0, 16, 2).cursor is None
    assert screen(send(memory, 0x80 | 30), 1.0, 16, 2).cursor is None


def test_a_display_of_four_rows_has_its_third_behind_its_first() -> None:
    memory = write(send(ready(), 0x80 | 20), "third")
    memory = write(send(memory, 0x80 | 0x54), "fourth")
    assert rows(memory, 20, 4) == ("", "", "third", "fourth")


def test_switched_off_it_forgets_nothing() -> None:
    memory = send(write(ready(), "kept"), 0x08)
    assert rows(memory) == ("", "")
    assert rows(send(memory, 0x0C)) == ("kept", "")


def test_it_can_be_read() -> None:
    memory = send(write(ready(), "A"), 0x80)
    asked = (True, True, True, *[False] * 8)
    bits = read_out(clock(memory, asked), asked)
    assert sum(bool(bit) << k for k, bit in enumerate(bits)) == ord("A")
    # And not busy, at the address it is at.
    asked = (False, True, True, *[False] * 8)
    assert read_out(memory, asked) == [False] * 8
    assert read_out(memory, (False, False, True, *[False] * 8)) == [None] * 8


def test_too_faint_to_see_says_nothing() -> None:
    memory = write(ready(), "there")
    assert screen(memory, 0.1, 16, 2).text == ("", "")
    assert screen(LcdMemory(), 1.0, 16, 2).blocks


def test_every_code_is_a_character() -> None:
    assert all(len(character(code)) == 1 for code in range(256))
    assert character(0xB1) == "ｱ" and character(0xDF) == "°" and character(0x41) == "A"
