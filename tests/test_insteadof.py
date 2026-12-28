"""What the library offers for a part it does not have (src/perfboard_studio/insteadof.py)."""

from __future__ import annotations

import pytest

from perfboard_studio.catalog import CATALOG, catalog_part, not_offered, search_catalog
from perfboard_studio.insteadof import NAMES, SAME, UNO, instead_of


@pytest.mark.parametrize("name", NAMES)
def test_every_name_is_one_the_library_lacks_and_leads_to_parts_it_has(name: str) -> None:
    found = instead_of(name)
    assert found is not None
    why, ids = found
    assert ids and all(catalog_part(id_) is not None for id_ in ids)
    # One that the library has got since then is to be taken off the table. An Uno finds the bare chip in it.
    assert why == UNO or not search_catalog(name)


@pytest.mark.parametrize(("typed", "first"), [
    ("S9013", "s8050"), ("s9013 transistör", "s8050"), ("BC546B", "bc547"), ("bc-546", "bc547"), ("IRLZ34N", "irlz44n"),
    ("AO3400A", "irlz44n"), ("1N34A", "bat85"), ("TL062CP", "tl072"), ("RP2040 Zero", "seeed-xiao-rp2040"),
    ("Arduino Uno R3", "arduino-nano"), ("TRİYAK", "relay-module-1ch"), ("Katı hal rölesi", "relay-module-1ch"),
    ("fototransistör", "gl5528"), ("L9110S", "pololu-drv8833"), ("redüktörlü motor", "dc-motor-130"), ("RA-02", "adafruit-rfm9x-lora"),
    ("LCD 2004", "lcd-1602-i2c"), ("AO3401A", "irf9540n"), ("LM338T", "lm317t"), ("dişli motor", "dc-motor-130"), ("tristör", "relay-module-1ch"),
    ("4558", "tl072"), ("JRC4558D", "tl072"), ("BC109C", "bc547"), ("2N5458", "2n5457"), ("J112", "j113"),
    ("AC128", "2n3906"), ("germanium transistor", "2n3906"), ("germanium diode", "bat85"), ("MN3207", "pt2399"),
    ("BBD", "pt2399"), ("vactrol", "led-5mm"), ("LM308N", "tl071"),
])
def test_a_part_is_known_however_it_is_typed(typed: str, first: str) -> None:
    refused = not_offered(typed)
    assert refused is not None and refused.instead[0] == first


@pytest.mark.parametrize("typed", ["", "motor", "un", "unobtainium", "10uF", "4k7", "moving", "nano", "fan", "78", "red led", "x"])
def test_an_ordinary_search_is_not_turned_away(typed: str) -> None:
    assert not_offered(typed) is None


def test_no_part_of_the_library_is_turned_away_under_its_own_name() -> None:
    assert not [part.id for part in CATALOG if (told := not_offered(part.name)) is not None and told.reason == SAME]
    assert not [part.id for part in CATALOG if part.value and instead_of(part.value) is not None]
