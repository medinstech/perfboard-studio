"""Which part a KiCad netlist's component is, on a perfboard -- and which of its legs is which.

WHAT WAS THROWN AWAY. A KiCad netlist says a great deal about each component: its value
("10k", "NE555P"), its footprint ("Package_TO_SOT_THT:TO-220-3_Vertical"), and, for every pin
in a net, what the symbol calls it ("C", "TRIG"). The importer kept the nets and threw the
rest away, and the parts it offered to place were guessed from the reference letter and the
number of pins in nets -- so a 7805 in a TO-220 ("U1", three pins) became a DIP-8, every
electrolytic a disc capacitor, and every part arrived with no value at all.

WHAT IS READ NOW, in order of how much it is trusted:

1. **The value, against the catalog.** "BC547B" is a BC547, "L7805CV" a 7805: the part comes
   with its package, its pin names and its schematic symbol -- when the KiCad footprint, if
   it names one this program can build, is the same package.
2. **The KiCad footprint name.** KiCad names its through-hole packages by their measurements
   -- ``R_Axial_DIN0207_L6.3mm_D2.5mm_P10.16mm_Horizontal`` is a 6.3 x 2.5 mm body on
   10.16 mm, four holes -- so the footprint here is worked out rather than looked up. Only
   packages numbered alike in both libraries are mapped; a relay, a push button and a module
   are not, and say why.
3. **The reference letter and pin count**, as before, when neither says anything.

WHICH LEG IS WHICH. A netlist's pin numbers are the SYMBOL's, and they are not always the
part's. KiCad's LED symbol is pin 1 = cathode; this library's LEDs are pin 1 = anode, the long
leg. KiCad's generic ``Q_NPN_EBC`` with "BC547" typed in as its value says pin 1 is the
emitter; a BC547's pin 1 is its collector. Taken at its number, either is a board wired for
a part that does not exist -- and no check can see it, because the netlist IS what every
check is measured against. But the netlist also carries each pin's NAME, and the part here
has names too. Where every named pin matches exactly one pin of the part by name, the
netlist is renumbered to the part's own numbers, and the import says so. Where the names
cannot settle it -- duplicated, missing, or pointing two pins at one -- nothing is moved, and
a transistor or diode whose names disagree with the catalog's is reported instead.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Literal

from ..catalog import CATALOG, CatalogPart
from ..footprints import AXIAL_RESISTOR_BODIES, axial_resistor_id, standard_footprints
from ..model import (
    ComponentId,
    ComponentInstance,
    Footprint,
    Net,
    NetNode,
    PartSymbol,
    PerfDocument,
    PinNames,
    PinRoles,
    SchematicPart,
    pin_name_of,
    pin_number_sort_key,
)
from ..simparts import quantity
from .kicad import ImportedComponent, KicadNetlistImport

#: Where a suggestion came from, most trusted first.
type SuggestionSource = Literal["catalog", "kicad", "guess"]


@dataclass(frozen=True, slots=True)
class PartSuggestion:
    """What to place for one imported component that is not on the board yet."""

    ref: str
    footprint_id: str
    value: str
    source: SuggestionSource
    #: The catalog part, when the value named one and its package fits.
    part_id: str | None = None
    #: In the footprint's numbering -- after any renumbering -- and only what the footprint
    #: does not already call its pins.
    pin_names: PinNames = ()
    symbol: PartSymbol | None = None
    #: The catalog part's, in its own numbering -- which is the numbering the nets are moved
    #: to -- so an imported NE555 is drawn by what its pins do, as one picked from the
    #: catalog is. Empty for a part the catalog does not know.
    pin_roles: PinRoles = ()


@dataclass(frozen=True, slots=True)
class NetlistPlan:
    """A KiCad netlist made ready for this board."""

    #: The nets, with any component's pins renumbered to the part's own numbers.
    nets: tuple[Net, ...]
    #: For each component the netlist names that is not on the board, what to place.
    suggestions: dict[str, PartSuggestion]
    #: Per component, what the user has to know: a renumbering, a surface-mount footprint, a
    #: symbol that does not match the part. One sentence each.
    notes: dict[str, tuple[str, ...]]


@dataclass(frozen=True, slots=True)
class PartRefresh:
    """What an imported KiCad netlist says differs from a part already in the design.

    Each ``new_*`` field is ``None`` when that attribute is unchanged (or not confidently
    determined by the netlist, e.g. a guessed footprint never offers to replace a real one).
    """

    id: ComponentId
    ref: str
    placed: bool
    locked: bool
    old_value: str
    new_value: str | None = None
    old_footprint_id: str = ""
    new_footprint_id: str | None = None
    old_pin_names: PinNames = ()
    new_pin_names: PinNames | None = None
    old_pin_roles: PinRoles = ()
    new_pin_roles: PinRoles | None = None
    old_symbol: PartSymbol | None = None
    new_symbol: PartSymbol | None = None

    @property
    def changes_footprint(self) -> bool:
        return self.new_footprint_id is not None

    @property
    def blocked_by_lock(self) -> bool:
        """A locked placed component allows value/label edits but refuses a footprint change."""
        return self.locked and self.changes_footprint


# ---------------------------------------------------------------------------
# KiCad footprint name -> footprint id
# ---------------------------------------------------------------------------

#: One hole, in millimetres: the pitch every mapped package is measured against.
_PITCH_MM = 2.54

#: A can's height where KiCad's name gives only its diameter: what the registry's own
#: electrolytics are, and a typical height for the rest.
_CAN_HEIGHT_MM = {5.0: 11.0, 6.3: 11.0, 8.0: 11.5, 10.0: 12.5, 12.5: 20.0, 16.0: 25.0}

#: Axial diode bodies KiCad names by package only: length x diameter, from the JEDEC
#: outlines KiCad's own footprints are drawn to. The DO-35 is KiCad's own 4.0 mm, measured
#: on its models (it was 3.5, inside JEDEC's range and not the part KiCad draws): this table
#: maps KiCad's names, so KiCad's number is the one that IS the package -- and a standing
#: DO-35's height is its length.
_DIODE_BODY_MM = {
    "DO-35": (4.0, 2.0),
    "DO-41": (5.2, 2.7),
    "DO-15": (7.6, 3.6),
    "DO-201": (9.5, 5.3),
    "DO-201AD": (9.5, 5.3),
    "DO-201AE": (9.5, 5.3),
    "P600": (9.1, 9.1),
}

#: Library prefixes and name fragments that mean a surface-mount part.
_SMD = re.compile(
    r"(^|[:_])(SMD|SOIC|SOP|SSOP|TSSOP|MSOP|QFN|DFN|QFP|LQFP|TQFP|SOT-2\d\d|SOT-23|SOD-\d|"
    r"D_SM[ABC]|\d{4}_\d{4}Metric|BGA|PowerPAK|DPAK|D2PAK|TO-252|TO-263)",
    re.IGNORECASE,
)


#: How far a lead may be bent to reach a hole. An axial lead is bent anyway and a pin is
#: not bent at all, so a third of a millimetre either way; a radial can's legs are splayed
#: or squeezed by a millimetre as a matter of course -- a 5 mm can on 2.0 mm goes in holes
#: 2.54 apart on every perfboard it has ever been soldered to.
_BEND_MM = 0.35
_RADIAL_BEND_MM = 1.0


def _holes(pitch_mm: float, bend_mm: float = _BEND_MM) -> int | None:
    """A lead spacing in holes, or None when it is not close to a whole number of them."""
    holes = max(round(pitch_mm / _PITCH_MM), 1)
    if abs(holes * _PITCH_MM - pitch_mm) > bend_mm:
        return None
    return holes


def _axial_resistor(m: re.Match[str]) -> list[str]:
    holes = _holes(float(m["pitch"]))
    if holes is None:
        return []
    exact = f"axial-{holes}h-{float(m['length']):g}x{float(m['diameter']):g}"
    # A DIN size the library knows is that body on that span, which is the registry's
    # resistor only where the registry's body IS that size. The registry's own resistor for
    # the span used to come first whatever the size, so a 1/8 W 0204 arrived as a 1/4 W 0207
    # and a 0207 on six holes as a 0309, each body bigger than the part and DRC measuring it.
    din = m["din"]
    if din in AXIAL_RESISTOR_BODIES:
        try:
            return [axial_resistor_id(holes, din)]
        except ValueError:
            # A body longer than its span cannot lie on it, so the size is not believed:
            # the registry's resistor for the span is what this read before sizes were
            # read, and the exact id would be a body hanging past both of its holes.
            registry = f"r-axial-{holes}"
            if registry in standard_footprints():
                return [registry]
    return [exact]


def _diode(m: re.Match[str]) -> list[str]:
    package = m["package"].upper()
    holes = _holes(float(m["pitch"]))
    body = _DIODE_BODY_MM.get(package)
    if holes is None or body is None:
        return []
    registry = {("DO-41", 4): "d-do41", ("DO-35", 3): "d-do35"}.get((package, holes))
    exact = f"axial-{holes}h-{body[0]:g}x{body[1]:g}-pol"
    return [registry, exact] if registry else [exact]


def _standing_resistor(m: re.Match[str]) -> list[str]:
    """KiCad's ``R_Axial_*_Vertical``: stood on end over pad 1, which is where its model and
    its silkscreen circle put the body (``footprints``, "Stood on end")."""
    holes = _holes(float(m["pitch"]))
    if holes is None:
        return []
    return [f"axial-{holes}h-{float(m['length']):g}x{float(m['diameter']):g}-v"]


def _standing_diode(m: re.Match[str]) -> list[str]:
    """KiCad's ``D_*_Vertical_AnodeUp`` and ``_CathodeUp`` (``_KathodeUp`` before KiCad 7).

    Pad 1 is the cathode in both, as on every KiCad diode. Anode UP means the cathode is
    DOWN, under the body: the body stands over pad 1. Cathode up, it stands over pad 2.
    Measured on KiCad 10's models of the DO-35 and the DO-41: the barrel is centred on pad 1
    in the first and on pad 2 in the second.
    """
    package = m["package"].upper()
    holes = _holes(float(m["pitch"]))
    body = _DIODE_BODY_MM.get(package)
    if holes is None or body is None:
        return []
    over = "-v" if m["up"] == "AnodeUp" else "-v2"
    return [f"axial-{holes}h-{body[0]:g}x{body[1]:g}-pol{over}"]


def _electrolytic(m: re.Match[str]) -> list[str]:
    diameter = float(m["diameter"])
    holes = _holes(float(m["pitch"]), _RADIAL_BEND_MM)
    if holes is None:
        return []
    height = _CAN_HEIGHT_MM.get(diameter, round(diameter * 1.6, 1))
    return [f"c-elec-d{diameter:g}-p{holes}", f"c-elec-d{diameter:g}-p{holes}-h{height:g}"]


def _disc(m: re.Match[str]) -> list[str]:
    holes = _holes(float(m["pitch"]), _RADIAL_BEND_MM)
    if holes is None:
        return []
    exact = f"c-disc-d{float(m['diameter']):g}-p{holes}-t{float(m['width']):g}"
    return [exact, f"c-disc-p{holes}"]


def _film(m: re.Match[str]) -> list[str]:
    holes = _holes(float(m["pitch"]))
    if holes is None:
        return []
    length, width = float(m["length"]), float(m["width"])
    # KiCad's name has no height; a film box stands roughly twice as tall as it is thick.
    height = max(round(width * 1.8, 1), 5.0)
    return [f"c-film-{length:g}x{width:g}x{height:g}-p{holes}", f"c-film-p{holes}"]


def _dip(m: re.Match[str]) -> list[str]:
    row = float(m["row"])
    if abs(row - 7.62) < 0.01:
        return [f"dip-{int(m['pins'])}"]
    if abs(row - 15.24) < 0.01:
        return [f"dip-{int(m['pins'])}-wide"]
    return []


def _terminal(m: re.Match[str]) -> list[str]:
    if abs(float(m["pitch"]) - 5.08) > 0.05:
        return []
    ways = int(m["ways"])
    # KiCad's "Vertical" terminal takes its wires from above, as screw-terminal-N-v does.
    return [f"screw-terminal-{ways}-v" if m["orientation"] == "Vertical" else f"screw-terminal-{ways}"]


def _solder_wire(m: re.Match[str]) -> list[str]:
    """KiCad's wire-to-board pads -- the footprint a schematic gives a panel pot or a jack
    that is wired to the board rather than mounted on it -- as this board's flying leads.

    KiCad spaces them by the wire's jacket; the nearest whole number of holes keeps two
    jackets from touching just as well. Numbered 1 to N in both, so nothing is renumbered.
    """
    wires = int(m["wires"])
    pitch = m["pitch"]
    step = max(1, round(float(pitch) / _PITCH_MM)) if pitch else 1
    return [f"wire-{wires}" + (f"-p{step}" if step != 1 else "")]


#: KiCad footprint name (the part after the library's colon) to candidate ids, best first.
#: Anchored at the start of the name; KiCad's variants (``_Socket``, ``_LongPads``,
#: ``_Clear``, ``_Wide``) follow what is matched and change nothing that matters here.
_KICAD_NAMES: tuple[tuple[re.Pattern[str], Callable[[re.Match[str]], list[str]]], ...] = (
    (
        re.compile(
            r"^R_Axial_DIN(?P<din>\d{4})_L(?P<length>[\d.]+)mm_D(?P<diameter>[\d.]+)mm_"
            r"P(?P<pitch>[\d.]+)mm_Horizontal"
        ),
        _axial_resistor,
    ),
    (
        re.compile(r"^D_(?P<package>DO-\d+[A-Z]*|P600)_[\w-]*?P(?P<pitch>[\d.]+)mm_Horizontal"),
        _diode,
    ),
    # Stood on end, on the pitches a perfboard has: the half-step ones (DO-35 on 3.81 mm)
    # are left to the note below, because no hole is where their second lead goes.
    (
        re.compile(
            r"^R_Axial_DIN\d{4}_L(?P<length>[\d.]+)mm_D(?P<diameter>[\d.]+)mm_"
            r"P(?P<pitch>2\.54|5\.08|7\.62)mm_Vertical"
        ),
        _standing_resistor,
    ),
    (
        re.compile(
            r"^D_(?P<package>DO-\d+[A-Z]*|P600)_[\w-]*?P(?P<pitch>2\.54|5\.08|7\.62)mm_"
            r"Vertical_(?P<up>AnodeUp|CathodeUp|KathodeUp)"
        ),
        _standing_diode,
    ),
    (re.compile(r"^CP_Radial_D(?P<diameter>[\d.]+)mm_P(?P<pitch>[\d.]+)mm"), _electrolytic),
    (
        re.compile(r"^C_Disc_D(?P<diameter>[\d.]+)mm_W(?P<width>[\d.]+)mm_P(?P<pitch>[\d.]+)mm"),
        _disc,
    ),
    (
        re.compile(r"^C_Rect_L(?P<length>[\d.]+)mm_W(?P<width>[\d.]+)mm_P(?P<pitch>[\d.]+)mm"),
        _film,
    ),
    (re.compile(r"^DIP-(?P<pins>\d+)_W(?P<row>[\d.]+)mm"), _dip),
    # KiCad counts columns first ("2x08" is two columns of eight), this library rows first
    # ("hdr-2x8" is two rows of eight). A PinSocket is a female header (skt-), a _Horizontal
    # one is right-angle (-ra), and two rows of pins are numbered as KiCad's are (-std).
    (
        re.compile(
            r"^Pin(?P<kind>Header|Socket)_(?P<a>\d+)x(?P<b>\d+)_P2\.54mm(?P<ra>_Horizontal)?"
        ),
        lambda m: [
            f"{'skt' if m['kind'] == 'Socket' else 'hdr'}-{int(m['a'])}x{int(m['b'])}"
            + ("-ra" if m["ra"] else "")
            + ("-std" if m["kind"] == "Header" and int(m["a"]) == 2 and int(m["b"]) > 1 else "")
        ],
    ),
    (
        re.compile(r"^IDC-Header_2x(?P<n>\d+)_P2\.54mm_Vertical"),
        lambda m: [f"idc-2x{int(m['n'])}-std"],
    ),
    (
        re.compile(
            r"^(?:TerminalBlock|PhoenixContact)\S*?_1x(?P<ways>\d+)_P(?P<pitch>[\d.]+)mm"
            r"(?:_(?P<orientation>Horizontal|Vertical))?"
        ),
        _terminal,
    ),
    (
        re.compile(r"^TerminalBlock_bornier-(?P<ways>\d+)_P(?P<pitch>[\d.]+)mm(?P<orientation>)"),
        _terminal,
    ),
    (re.compile(r"^LED_D(?P<d>3|5|10)\.0mm"), lambda m: [f"led-{m['d']}mm"]),
    (re.compile(r"^TO-92.*Inline"), lambda m: ["to92"]),
    (re.compile(r"^TO-92.*(?:HandSolder|Wide|Staggered)"), lambda m: ["to92-s"]),
    (re.compile(r"^TO-92"), lambda m: ["to92"]),
    (re.compile(r"^TO-220-3_Vertical"), lambda m: ["to220"]),
    (re.compile(r"^Crystal_HC49"), lambda m: ["xtal-hc49"]),
    # Numbered as KiCad numbers them -- pins 1 and 2 the switched pair -- so a netlist's
    # switch lands on them as drawn. See footprints.push_button_footprint.
    (re.compile(r"^SW_PUSH_6mm"), lambda m: ["sw-tactile-6x6"]),
    (re.compile(r"^SW_PUSH-12mm"), lambda m: ["sw-tactile-12x12"]),
    # The one relay whose legs are measured, numbered as KiCad numbers it: 1 COM, 2 and 5
    # the coil, 3 NO, 4 NC. Every other relay still says why it was not mapped, below.
    (re.compile(r"^Relay_SPDT_SANYOU_SRD_Series_Form_C"), lambda m: ["relay-srd"]),
    # Connector_Wire: a part that is NOT on the board, wired to it -- see
    # footprints.flying_leads_footprint.
    (
        re.compile(r"^SolderWire-[\d.]+sqmm_1x(?P<wires>\d+)(?:_P(?P<pitch>[\d.]+)mm)?"),
        _solder_wire,
    ),
    (
        re.compile(r"^SolderWirePad_1x(?P<wires>\d+)(?:_P(?P<pitch>[\d.]+)mm)?_Drill"),
        _solder_wire,
    ),
)

#: Through-hole packages that are common and deliberately NOT mapped: their pins are
#: numbered differently here, or vary between makers, so a mapping would put pin 1 on the
#: wrong leg. Each says what to do instead.
_UNMAPPED: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"^R_Axial\S*_Vertical"),
        "a resistor stood on end with its leads off the 0.1 inch grid has no footprint "
        "here; it was laid flat",
    ),
    (
        re.compile(r"^D_\S*_Vertical"),
        "a diode stood on end with its leads off the 0.1 inch grid has no footprint here; "
        "it was laid flat",
    ),
    (
        re.compile(r"^Relay_"),
        "relay pinouts differ between makers; replace it with one that matches the relay in hand",
    ),
    (
        re.compile(r"^SW_PUSH"),
        "only the 6 mm and 12 mm four-leg push buttons are here; this one was guessed",
    ),
    (
        re.compile(r"^(Arduino|WEMOS|RaspberryPi|RPi_Pico|ESP32)", re.IGNORECASE),
        "a module's KiCad footprint numbers its pins down one side and up the other, this "
        "program's across its rows, and its value names no module in the catalog; give it "
        "one (\"Arduino Nano\", \"Raspberry Pi Pico\") and its pins are renumbered by name",
    ),
    (
        re.compile(r"^TO-220"),
        "only the upright three-leg TO-220 is here; a flat or five-leg one is not",
    ),
)


_SMD_NOTE = "its footprint is surface-mount, which a perfboard cannot take"
_NOT_A_PART_NOTE = "left out: a mounting hole, fiducial or logo is nothing to solder"
#: What a schematic holds for the printed board alone, by its symbol's or footprint's name.
_NOT_A_PART = re.compile(
    r"(?:^|:)(?:Mounting_?Hole|Plain_Hole|Fiducial|\w*Logo)", re.IGNORECASE
)
_NO_FOOTPRINT_NOTE = "no footprint in the schematic; it was guessed from the reference"
_WRONG_PINOUT = " -- the board would be wired for the wrong pinout"
_ADAPTER_NOTE = (
    "its footprint is surface-mount, so it goes on a DIP adapter, numbered pin for pin"
)

#: The gull-wing packages a DIP adapter takes, by KiCad's name: the pin count, then -- with
#: nothing between, which leaves out every ``-1EP`` part, whose exposed pad no adapter
#: brings out -- the body's size and the pitch. ``W`` is KiCad's wide-body SOIC.
_ADAPTED = re.compile(
    r"^(?:SOIC|SOP|SO|SSOP|TSSOP|MSOP|VSSOP)-(?P<pins>\d+)W?_"
    r"(?P<body>[\d.]+)x[\d.]+mm_P(?P<pitch>[\d.]+)mm"
)


def _on_adapter(m: re.Match[str]) -> list[str]:
    """The same chip on a DIP adapter (``footprints.smd_adapter_footprint``).

    Which outline it is drawn as is read off the pitch and the body's width, not the name's
    prefix, because KiCad files a 0.635 mm QSOP under SSOP and a 3 mm VSSOP is an MSOP by
    every measure: 1.27 mm is a SOIC; finer, a 5.3 mm body is an SSOP, a 4.4 mm one a TSSOP
    and anything narrower an MSOP. Only the drawing and the height depend on it -- the pins
    are the adapter's, and every adapter numbers them as the chip does.
    """
    pitch, body = float(m["pitch"]), float(m["body"])
    if pitch >= 1.0:
        package = "soic"
    elif body >= 5.0:
        package = "ssop"
    elif body >= 3.5:
        package = "tssop"
    else:
        package = "msop"
    return [f"adp-{package}-{int(m['pins'])}"]


#: A catalog part's DIP and the adapter of the same pin count are one chip in two packages,
#: and the catalog's pin names are the DIP's: the same die, bonded out in the same order.
_DIP_ID = re.compile(r"^dip-(\d+)(?:-wide)?$")
_ADAPTER_PINS = re.compile(r"^adp-[a-z]+-(\d+)")


def _same_chip(catalog_footprint: str, adapter: str) -> bool:
    if catalog_footprint == "to92" and adapter == "to92-s":
        return True
    dip, adapted = _DIP_ID.match(catalog_footprint), _ADAPTER_PINS.match(adapter)
    return dip is not None and adapted is not None and dip[1] == adapted[1]


def kicad_footprint_ids(kicad_footprint: str) -> tuple[list[str], str]:
    """The footprint ids a KiCad footprint name maps to, best first, and a note.

    The ids are candidates, not yet checked against the library: the caller keeps the first
    one that builds. No ids with a note means the package is known and deliberately not
    mapped, or is surface-mount; no ids and no note means nothing here knows the name.
    """
    name = kicad_footprint.split(":", 1)[-1]
    adapted = _ADAPTED.match(name)
    if adapted is not None:
        return _on_adapter(adapted), _ADAPTER_NOTE
    if _SMD.search(kicad_footprint):
        return [], _SMD_NOTE
    for pattern, build in _KICAD_NAMES:
        match = pattern.match(name)
        if match is not None:
            return build(match), ""
    for pattern, why in _UNMAPPED:
        if pattern.match(name):
            return [], why
    return [], ""


# ---------------------------------------------------------------------------
# Value -> catalog part
# ---------------------------------------------------------------------------

#: What a maker puts in front of a regulator's number: an L7805 and an MC7805 are 7805s. And
#: what SPICE puts before a JEDEC one: a Q2N2222 is a 2N2222, a D1N4148 a 1N4148.
_MAKER_PREFIX = re.compile(r"^(?:(?:lm|mc|ua|ka|l)(?=\d)|q(?=2n\d)|d(?=1n\d))")


def _normal(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def catalog_part_for(value: str, lib_part: str | None = None) -> CatalogPart | None:
    """The catalog part a component's value -- or its symbol's name -- says it is.

    The part number as a prefix, longest first: "BC547B" is a BC547 and "NE555P" an NE555,
    tried with a maker's prefix on and off. What follows the number may not be another digit,
    so an LM350 is not an LM35. A quantity ("10k", "100n") matches nothing.
    """
    texts = [value]
    if lib_part:
        texts.append(lib_part.split(":", 1)[-1])
    by_length = sorted(CATALOG, key=lambda part: len(_normal(part.id)), reverse=True)
    for text in texts:
        normal = _normal(text)
        for form in dict.fromkeys((normal, _MAKER_PREFIX.sub("", normal))):
            for part in by_length:
                key = _normal(part.id)
                rest = form[len(key) :]
                if len(key) >= 4 and form.startswith(key) and not rest[:1].isdigit():
                    return part
    return None


# ---------------------------------------------------------------------------
# Reference letter -> footprint id (the old guess)
# ---------------------------------------------------------------------------

_GUESS_BY_PREFIX = {
    "R": "r-axial-3",
    "D": "d-do41",
    "LED": "led-5mm",
    "C": "c-disc-p2",
    "Q": "to92",
    "Y": "xtal-hc49",
    "X": "xtal-hc49",
    "RV": "pot-3",
    "POT": "pot-3",
    "SW": "sw-tactile-6x6",
    "S": "sw-tactile-6x6",
    "K": "relay-spdt",
    "TB": "screw-terminal-2",
    "TP": "hdr-1x1",
    # Off the board, on two wires. V and I are a simulation's sources: the bench supply.
    "V": "wire-2",
    "I": "wire-2",
    "BT": "wire-2",
}
#: KiCad's letters for what stands in the case or on the bench and is wired to the board: a
#: motor, a loudspeaker, a microphone, a lamp, a solar cell, an aerial, and a transformer. As
#: a resistor or a DIP, which is what their pin counts alone made them, they had a place on
#: the board and the wrong one.
_OFF_BOARD_PREFIXES = frozenset({"M", "LS", "MK", "LA", "SC", "AE", "T", "TR"})
#: A valve, by its socket or its number. No socket for one fits the 0.1 inch grid.
_VALVE = re.compile(
    r"(?<![A-Z0-9])(?:EC[CFL]\d{2}|E[FLZ]\d{2}|KT\d{2}|12A[TUXY]7|6SN7|6[VL]6)", re.IGNORECASE
)


#: From here up a capacitor on a perfboard is an electrolytic, whatever its symbol.
_ELECTROLYTIC_FARADS = 10e-6
_POLARIZED = re.compile(r"^(?:CP(?:_|\d*$)|C_Pol)", re.IGNORECASE)


def _guessed_electrolytic(component: ImportedComponent) -> str | None:
    """The can for a capacitor that has a plus, or None for one that has not. A 100 uF part
    guessed as a disc had no polarity anywhere: not on the board, nor in the guide."""
    if not re.fullmatch(r"C\d*", component.ref):
        return None
    farads = quantity(component.value, "farads")
    names = (component.lib_part or "", (component.footprint or "").rsplit(":", 1)[-1])
    if not any(_POLARIZED.match(name) for name in names) and (
        farads is None or farads < _ELECTROLYTIC_FARADS * 0.999
    ):
        return None
    return "c-elec-d5-p2" if farads is None or farads < 50e-6 else "c-elec-d10-p2-h12.5"


#: Packages with no match here whose shape KiCad's name still tells: their pins in one row.
_TERMINAL_BLOCK = re.compile(r"^(?:TerminalBlock|Altech_AK|PhoenixContact)", re.IGNORECASE)
_ONE_ROW = re.compile(r"^R_Array_SIP", re.IGNORECASE)


def _guessed_off_board(component: ImportedComponent, pin_count: int) -> str | None:
    """Flying leads for a part no perfboard holds: a valve, and a switch with a lever or a
    knob, which is on the panel. A row of DIP switches is a DIP."""
    name = (component.footprint or "").rsplit(":", 1)[-1]
    said = f"{component.lib_part or ''} {component.value}"
    if pin_count > 2 and (name.startswith("Valve_") or _VALVE.search(said)):
        return f"wire-{pin_count}"
    if (
        re.fullmatch(r"SW?\d+", component.ref)
        and (pin_count == 3 or pin_count > 4)
        and "DIP" not in f"{said} {name}".upper()
    ):
        return f"wire-{pin_count}"
    return None


def _guessed_by_shape(kicad_footprint: str | None, pin_count: int) -> str | None:
    """A guess from what the KiCad footprint IS, where its size matches nothing: a 5.00 mm
    terminal block is still a terminal block, and a nine-pin resistor array is no DIP."""
    name = (kicad_footprint or "").rsplit(":", 1)[-1]
    if _TERMINAL_BLOCK.match(name):
        return f"screw-terminal-{max(pin_count, 2)}"
    if _ONE_ROW.match(name) and pin_count:
        return f"hdr-1x{pin_count}"
    return None


#: An axial inductor's body, for one nobody gave a package.
_INDUCTOR_BODY = "axial-4h-7.11x2.79"
#: The 12 mm buzzer and a 7 mm varistor disc, likewise.
_BUZZER_BODY = "box-2x1-p3-r1-12x12x9.5"
_VARISTOR_BODY = "box-2x1-p2-r1-7x4x9"
_BARREL_JACK = re.compile(r"^(?:Barrel_Jack|Jack-DC)", re.IGNORECASE)
_PLAIN_VOLTS = re.compile(r"^(?P<sign>[-+]?)(?P<volts>\d+(?:[.,]\d+)?)\s*(?:V(?:DC)?)?$", re.IGNORECASE)


#: A SPICE source's parameters: "dc=5", "dc=5 ac=1". "ac=1" alone is a signal, not a supply.
_DC_PARAMETER = re.compile(r"\bdc\s*=\s*(?P<sign>[-+]?)(?P<volts>\d+(?:\.\d+)?)(?=\s|$)", re.IGNORECASE)
_SIGNAL_SOURCE = re.compile(r"V(?:SIN|PULSE|PWL|EXP|SFFM|AM|TRNOISE|TRRANDOM)", re.IGNORECASE)


_LED = re.compile(r"(?<![A-Z])LED(?![A-Z])", re.IGNORECASE)


def _guessed_led(component: ImportedComponent) -> str | None:
    """The LED behind a D: KiCad numbers LEDs with the diodes, and one whose footprint has no
    match here came in as a rectifier, which on the board does not light."""
    said = (component.lib_part or "", component.value, component.footprint or "")
    is_led = re.fullmatch(r"D\d+", component.ref) and any(_LED.search(text) for text in said)
    return "led-5mm" if is_led else None


def _guessed_transistor(component: ImportedComponent) -> str | None:
    """A transistor by its legs' names, whatever it is called: a European T5 was a DIP-8."""
    legs = [name for _pin, name in component.pin_functions]
    named = len(legs) == 3 and set(legs) in (frozenset("CBE"), frozenset("GDS"))
    return "to92" if named and re.fullmatch(r"[QTM]\d+", component.ref) else None


def _guessed_two_lead(component: ImportedComponent) -> PartSuggestion | None:
    """A two-lead part whose footprint alone would not say what it is: a coil, which looked
    like a resistor on the sheet, and a DC source or battery, which powered nothing. A jack
    powered nothing either."""
    ref, value = component.ref, component.value
    if re.fullmatch(r"L\d+", ref):
        return PartSuggestion(ref, _INDUCTOR_BODY, value, "guess", symbol="inductor")
    if re.fullmatch(r"F\d+", ref):
        return PartSuggestion(ref, _INDUCTOR_BODY, value, "guess", symbol="fuse")
    if re.fullmatch(r"BZ\d+", ref):
        # KiCad's pin 1 is the plus.
        return PartSuggestion(
            ref, _BUZZER_BODY, value, "guess", pin_names=(("1", "+"), ("2", "-")), symbol="buzzer"
        )
    if re.fullmatch(r"RV\d+", ref):
        # A varistor: KiCad gives it the potentiometer's letters, and it has two leads.
        return PartSuggestion(ref, _VARISTOR_BODY, value, "guess")
    lib_part = component.lib_part or ""
    is_dc = re.match(r"VDC", lib_part) is not None
    volts = _PLAIN_VOLTS.match(value.strip()) or (_DC_PARAMETER.search(value) if is_dc else None)
    if _BARREL_JACK.match(lib_part):
        # KiCad's pin 1 is the centre contact. No jack fits a 0.1 inch grid: it is wired.
        return PartSuggestion(
            ref, "wire-2", value, "guess", pin_names=(("1", "+"), ("2", "-")), symbol="jack"
        )
    if (
        re.fullmatch(r"BT\d+", ref)
        or lib_part.startswith("Battery")
        or (is_dc and (volts is not None or "=" not in value))
        or (re.fullmatch(r"V\d+", ref) and volts is not None and not _SIGNAL_SOURCE.match(lib_part))
    ):
        plus, minus = ("-", "+") if volts is not None and volts["sign"] == "-" else ("+", "-")
        return PartSuggestion(
            ref, "wire-2", f"{volts['volts']}V" if volts is not None else value, "guess",
            pin_names=(("1", plus), ("2", minus)), symbol="battery",
        )
    return None


_POLARITY: tuple[tuple[re.Pattern[str], frozenset[str], PartSymbol], ...] = (
    (re.compile(r"(?<![A-Z])NPN(?![A-Z])", re.IGNORECASE), frozenset("CBE"), "npn"),
    (re.compile(r"(?<![A-Z])PNP(?![A-Z])", re.IGNORECASE), frozenset("CBE"), "pnp"),
    # A junction FET is "N-Channel" too, and its description says which: "N-JFET transistor". There is
    # no symbol for a P-channel one, which stays the box it is.
    (re.compile(r"(?<![A-Z])N(?:-?JFET|[- ]channel(?=.*J-?FET|.*junction))", re.IGNORECASE), frozenset("GDS"), "njf"),
    (re.compile(r"(?<![A-Z])N(?:-?MOS|[- ]channel(?!.*J-?FET|.*junction))", re.IGNORECASE), frozenset("GDS"), "nmos"),
    (re.compile(r"(?<![A-Z])P(?:-?MOS|[- ]channel(?!.*J-?FET|.*junction))", re.IGNORECASE), frozenset("GDS"), "pmos"),
)
#: The same from the part number, for a library that says nothing: the Japanese ones by their
#: letter, and the families sold in pairs.
_POLARITY_BY_NUMBER: tuple[tuple[re.Pattern[str], frozenset[str], PartSymbol], ...] = (
    (re.compile(
        r"\b(?:Q(?=2N))?(?:2S[CD]\d|BC(?:10[789]|23[789]|33[78]|54[6-9]|550|84[6-9]|850)|BD13[579]"
        r"|MPSA(?:0[56]|1[34]|4[23])|2N(?:2222|3055|3904|4401|5551)|S8050|TIP(?:31|41|12[012]))",
        re.IGNORECASE), frozenset("CBE"), "npn"),
    (re.compile(
        r"\b(?:Q(?=2N))?(?:2S[AB]\d|BC(?:17[789]|30[789]|32[78]|55[6-9]|560|85[6-9]|860)|BD1(?:36|38|40)"
        r"|MPSA(?:5[56]|6[34]|9[23])|2N(?:2907|3906|4403|5401)|S8550|MJ2955|TIP(?:32|42|12[567]))",
        re.IGNORECASE), frozenset("CBE"), "pnp"),
    (re.compile(r"\b(?:Q(?=2N))?(?:2SK\d|2N700[02]|BS170|BSS138)", re.IGNORECASE), frozenset("GDS"), "nmos"),
    (re.compile(r"\b(?:Q(?=2N))?(?:2SJ\d|BS250|BSS84)", re.IGNORECASE), frozenset("GDS"), "pmos"),
    (re.compile(r"\b(?:[QJ](?=2N))?(?:J20[1-4]|J11[1-3]|J30[89]|J310|2N54(?:5[7-9]|8[4-6])|2N3819|MPF102|BF24[45])",
                re.IGNORECASE), frozenset("GDS"), "njf"),
)


def _transistor_symbol(component: ImportedComponent, names: list[str]) -> PartSymbol | None:
    """What a three-legged part is by its library: its legs' names say transistor, and only
    the symbol's name or description says which way round, or else the part number. None
    unless exactly one fits."""
    said = " ".join((component.lib_part or "", component.value, component.description))
    for table in (_POLARITY, _POLARITY_BY_NUMBER):
        fits = {
            symbol for pattern, legs, symbol in table
            if len(names) == 3 and set(names) == legs and pattern.search(said)
        }
        if fits:
            return fits.pop() if len(fits) == 1 else None
    return None


def _pins_needed(pins: set[str]) -> int:
    """How many pins a part has to have for these to be among them: a chip wired by its pins
    1 and 20 is no DIP-8, and a jack's R, S and T each take one more."""
    numbers = [int(pin) for pin in pins if pin.isdecimal()]
    return max(numbers, default=0) + len(pins) - len(numbers)


def guess_footprint_id(ref: str, pin_count: int) -> str:
    """A first guess at a footprint from a schematic reference and how many pins it uses.

    A guess, stated as one: the netlist knows the part is called "U3" and that three of its
    pins appear in nets, and when its footprint and value say nothing that is all there is to
    go on. It is enough to be useful -- a "R" with two pins really is an axial resistor -- and
    it is why the parts land somewhere obvious for the user to correct rather than being
    quietly treated as final.
    """
    letters = "".join(ch for ch in ref if ch.isalpha()).upper()
    if letters == "K":
        # Five pins, and not an IC: the pin count alone made every relay a DIP-8.
        return _GUESS_BY_PREFIX["K"]
    if letters in ("T", "TR") and pin_count == 3:
        return _GUESS_BY_PREFIX["Q"]  # A European transistor; a transformer has four at least.
    if letters in _OFF_BOARD_PREFIXES:
        return f"wire-{max(pin_count, 1)}"
    if letters in ("J", "JP", "P", "CN"):
        # Past a stick's worth a connector has two rows.
        return f"hdr-1x{max(pin_count, 1)}" if pin_count <= 16 else f"hdr-2x{(pin_count + 1) // 2}-std"
    if letters in ("U", "IC") or pin_count > 4:
        # An IC, sized to what the netlist actually uses, rounded up to a real DIP.
        for pins in (8, 14, 16, 18, 20, 24, 28, 40):
            if pin_count <= pins:
                return f"dip-{pins}"
        # Nobody makes it as a DIP. A stand-in with too few pins could not be wired at all.
        return f"hdr-2x{(pin_count + 1) // 2}-std"
    if letters == "C" and pin_count == 2:
        return "c-disc-p2"
    return _GUESS_BY_PREFIX.get(letters, "r-axial-3")


# ---------------------------------------------------------------------------
# Which leg is which
# ---------------------------------------------------------------------------

#: The pin names a transistor, a MOSFET and a diode are wired by. Where the schematic and the
#: catalog disagree about one of these on the same pin and the names cannot put it right,
#: the board is wired for the wrong part -- said, since nothing else will.
_WIRED_BY = frozenset({"C", "B", "E", "G", "D", "S", "A", "K"})

#: A pin function that names nothing: KiCad's generic connector and passive pins.
_NAMELESS = re.compile(r"^(~|Pin_?\d+|P\d+|\d+|-|)$", re.IGNORECASE)


def schematic_pin_names(component: ImportedComponent) -> PinNames:
    """What the schematic's symbol calls this component's pins, where it says something -- a
    connector's "Pin_1" and a resistor's "~" do not -- as a person reads them: KiCad's
    overbar markup (``~{RESET}``) is for its own drawing, not for printing beside a pin."""
    return tuple(
        (pin, re.sub(r"~\{([^}]*)\}", r"\1", function))
        for pin, function in component.pin_functions
        if not _NAMELESS.match(function)
    )


def pin_name_key(name: str) -> str:
    """A pin name as two libraries agree on it: KiCad's overbar markup off (``~{RESET}`` is
    RESET), one case, and a GPIO spelled as a board's silkscreen spells it (KiCad's
    ``GPIO26_ADC0`` is the Pico's GP26)."""
    plain = re.sub(r"~\{([^}]*)\}", r"\1", name).strip().upper()
    return re.sub(r"^GPIO(\d+)(?:_.*)?$", r"GP\1", plain)


def pin_renumbering(
    schematic: PinNames,
    part: PinNames,
    pins_in_nets: set[str],
    net_of: dict[str, str] | None = None,
) -> dict[str, str]:
    """The schematic pins to move, and where: each named pin to the pin of the part with the
    same name.

    A name on one pin of each is settled. A name on several -- a module's two GNDs, its two
    RESETs -- is settled too when every schematic pin with it is in ONE net (``net_of``):
    then which of the part's pins of that name each goes to changes nothing, and they are
    matched in order. Anything else is not settled, and the answer is empty rather than a
    guess: a name the part has fewer of, two pins sent to one, or a pin moved onto one the
    schematic still uses as itself.
    """
    theirs: dict[str, list[str]] = {}
    for pin, name in schematic:
        theirs.setdefault(pin_name_key(name), []).append(pin)
    ours: dict[str, list[str]] = {}
    for number, name in part:
        ours.setdefault(pin_name_key(name), []).append(number)
    nets = net_of or {}
    mapping: dict[str, str] = {}
    for name, pins in theirs.items():
        targets = ours.get(name, [])
        if not targets or len(pins) > len(targets):
            continue
        if len(pins) > 1 and len({nets.get(pin, pin) for pin in pins}) != 1:
            continue
        ordered = sorted(pins, key=pin_number_sort_key)
        mapping.update(zip(ordered, sorted(targets, key=pin_number_sort_key), strict=False))
    moved = {pin: to for pin, to in mapping.items() if pin != to}
    if not moved:
        return {}
    targets_used = list(mapping.values())
    if len(set(targets_used)) != len(targets_used):
        return {}
    staying = pins_in_nets - set(mapping)
    if staying & set(moved.values()):
        return {}
    return moved


#: A guess whose pins mean nothing by themselves. A guessed TO-92's do.
_STAND_IN = re.compile(r"^(?:hdr|dip|wire)-")


def _numbered(
    component: ImportedComponent,
    pins: set[str],
    footprint: Footprint,
    ours: PinNames,
    move: dict[str, str],
    source: SuggestionSource,
) -> tuple[dict[str, str], PinNames]:
    """Where the pins go that the schematic calls by no number of the part's, and what to
    call them there: a jack's R, S and T, a USB socket's A5, a bracket's MP.

    To the pin of that name, where the part has one -- an LED's A and K, and a part that was
    numbered here before, so importing it again moves nothing. Else, on a stand-in, whose
    pins mean nothing by themselves, to the first ones free. Whatever is left stays as it was
    and is reported by the circuit check.
    """
    numbers = [pin.number for pin in footprint.pins]
    missing = sorted(pins - set(numbers) - set(move), key=pin_number_sort_key)
    if not missing:
        return {}, ()
    taken = (pins & set(numbers)) - set(move) | set(move.values())
    known: dict[str, str] = {}
    for number, name in ours:
        known.setdefault(name.split(" ", 1)[0], number)
    placed: dict[str, str] = {}
    for pin in missing:
        at = known.get(pin)
        if at is not None and at not in taken:
            placed[pin] = at
            taken.add(at)
    called = dict(schematic_pin_names(component))
    names: list[tuple[str, str]] = []
    if source == "guess" and _STAND_IN.match(footprint.id):
        named = {number for number, _name in ours}
        free = [number for number in numbers if number not in taken and number not in named]
        for pin, number in zip([p for p in missing if p not in placed], free, strict=False):
            placed[pin] = number
            says = called.get(pin)
            names.append((number, pin if says in (None, pin) else f"{pin} {says}"))
    return placed, tuple(names)


#: What KiCad's own footprints call their pads, where that is not what the pins here are
#: called by the same numbers: read when the netlist carries no pin names of its own (an
#: older export, or one written by hand). KiCad's LED is pad 1 = cathode, the square pad;
#: this library's LED is pin 1 = anode, the long leg.
_KICAD_PAD_NAMES: tuple[tuple[re.Pattern[str], PinNames], ...] = (
    (re.compile(r"^LED_D\d"), (("1", "K"), ("2", "A"))),
)


def _kicad_pad_names(kicad_footprint: str | None) -> PinNames:
    name = (kicad_footprint or "").split(":", 1)[-1]
    return next((pads for pattern, pads in _KICAD_PAD_NAMES if pattern.match(name)), ())


def _part_names(footprint: Footprint, declared: PinNames) -> PinNames:
    """What a part calls its pins: what was declared for it over the footprint's own."""
    given = dict(declared)
    return tuple(
        (pin.number, given.get(pin.number) or pin.name or "")
        for pin in footprint.pins
        if given.get(pin.number) or pin.name
    )


# ---------------------------------------------------------------------------
# Putting it together
# ---------------------------------------------------------------------------


#: KiCad's potentiometer symbols: ``Device:R_Potentiometer``, ``R_POT``, ``R_Potentiometer_Dual``
#: and the trimmers beside them.
_POT_SYMBOL = re.compile(r":R_Pot", re.IGNORECASE)


def _suggest(
    component: ImportedComponent, pins_used: int, lookup: Callable[[str], Footprint | None]
) -> tuple[PartSuggestion, list[str]]:
    """What to place for ``component``, before any renumbering, and what to say about it."""
    notes: list[str] = []
    from_kicad: str | None = None
    note = ""
    if component.footprint:
        candidates, note = kicad_footprint_ids(component.footprint)
        from_kicad = next((fid for fid in candidates if lookup(fid) is not None), None)
    if note == _ADAPTER_NOTE and from_kicad is None:
        # An adapter nobody makes -- a SOIC-4, a SOIC-6 -- is a surface-mount part like any.
        note = _SMD_NOTE
    part = catalog_part_for(component.value, component.lib_part)
    adapted = (
        part is not None and from_kicad is not None and _same_chip(part.footprint_id, from_kicad)
    )
    if part is not None and from_kicad is not None and from_kicad != part.footprint_id and not adapted:
        # "BC547" on a TO-220 is not the catalog's BC547, and its pin names would be for the
        # wrong package: the footprint wins. An LM358 in a SOIC-8 IS the catalog's LM358,
        # on an adapter that numbers it as the DIP.
        part = None
    # Why the footprint was not mapped -- unless the catalog part the value names is the
    # answer to it, as it is for a module. Surface-mount is said either way.
    if note and (part is None or note in (_SMD_NOTE, _ADAPTER_NOTE)):
        notes.append(note)
    if part is not None:
        return (
            PartSuggestion(
                ref=component.ref,
                footprint_id=from_kicad if adapted and from_kicad is not None else part.footprint_id,
                value=component.value or part.placed_value,
                source="catalog",
                part_id=part.id,
                pin_names=part.pin_names,
                symbol=part.symbol,
                pin_roles=part.pin_roles,
            ),
            notes,
        )
    if from_kicad is not None:
        # A pot wired to the board from the panel: the pads cannot say it is a pot, and the
        # SYMBOL it was drawn with can, so it is declared one and stays one on the sheet.
        symbol: PartSymbol | None = None
        if from_kicad.startswith("wire-") and _POT_SYMBOL.search(component.lib_part or ""):
            symbol = "potentiometer"
        built = lookup(from_kicad)
        if built is not None and len(built.pins) == 2 and not built.polarized:
            # What it is does not end where its footprint begins: a battery drawn on two
            # solder-wire pads came in with no plus, no minus and nothing it powered.
            two_lead = _guessed_two_lead(component)
            if two_lead is not None and two_lead.symbol is not None:
                return replace(two_lead, footprint_id=from_kicad, source="kicad"), notes
        return (
            PartSuggestion(component.ref, from_kicad, component.value, "kicad", symbol=symbol),
            notes,
        )
    if pins_used <= 2 and (two_lead := _guessed_two_lead(component)) is not None:
        return two_lead, notes
    guessed = None
    if pins_used <= 2:
        guessed = _guessed_electrolytic(component) or _guessed_led(component)
    guessed = guessed or _guessed_transistor(component)
    guessed = guessed or _guessed_off_board(component, pins_used)
    guessed = guessed or _guessed_by_shape(component.footprint, pins_used)
    guessed = guessed or guess_footprint_id(component.ref, pins_used)
    built = lookup(guessed)
    if built is not None and len(built.pins) < pins_used:
        # Two diodes in one package, an amplifier called A1: more legs than the letter says.
        guessed = guess_footprint_id("U", pins_used)
    return PartSuggestion(component.ref, guessed, component.value, "guess"), notes


def plan_import(
    imported: KicadNetlistImport,
    document: PerfDocument,
    lookup: Callable[[str], Footprint | None],
) -> NetlistPlan:
    """What importing ``imported`` onto ``document`` means: the nets as this board's parts
    number their pins, and what to place for each component that is not on it yet."""
    pins_by_ref: dict[str, set[str]] = {}
    net_by_ref: dict[str, dict[str, str]] = {}
    for net in imported.nets:
        for node in net.nodes:
            pins_by_ref.setdefault(node.component_ref, set()).add(node.pin)
            net_by_ref.setdefault(node.component_ref, {})[node.pin] = net.id
    # On the board or in the design: either way its footprint and names are the user's.
    placed: dict[str, ComponentInstance | SchematicPart] = {
        **{part.ref: part for part in document.parts},
        **{component.ref: component for component in document.components},
    }

    suggestions: dict[str, PartSuggestion] = {}
    notes: dict[str, list[str]] = {}
    moves: dict[str, dict[str, str]] = {}
    for component in imported.components:
        ref = component.ref
        pins = pins_by_ref.get(ref, set())
        schematic = schematic_pin_names(component)
        said: list[str] = []
        suggestion: PartSuggestion | None = None
        source: SuggestionSource
        if ref not in placed and not pins and any(
            _NOT_A_PART.search(name) for name in (component.footprint or "", component.lib_part or "")
        ):
            # As a one-pin header it was a part never connected, and the circuit never done.
            notes[ref] = [_NOT_A_PART_NOTE]
            continue
        if ref in placed:
            on_board = placed[ref]
            footprint = lookup(on_board.footprint_id)
            again, _ = _suggest(component, _pins_needed(pins), lookup)
            source = again.source
            ours = (
                tuple((p.number, pin_name_of(on_board, p) or "") for p in footprint.pins)
                if footprint is not None
                else ()
            )
        else:
            suggestion, said = _suggest(component, _pins_needed(pins), lookup)
            source = suggestion.source
            footprint = lookup(suggestion.footprint_id)
            ours = _part_names(footprint, suggestion.pin_names) if footprint is not None else ()
        ours = tuple((number, name) for number, name in ours if name)

        nets_here = net_by_ref.get(ref, {})
        move = pin_renumbering(schematic, ours, pins, nets_here)
        name_of = dict(schematic)
        our_names = {pin_name_key(name) for _number, name in ours}
        if not move and not any(pin_name_key(name) in our_names for _pin, name in schematic):
            # The schematic's names say nothing either way; what KiCad calls the pads of the
            # footprint it chose may.
            pads = _kicad_pad_names(component.footprint)
            move = pin_renumbering(pads, ours, pins, nets_here)
            name_of = dict(pads)
        if move:
            moves[ref] = move
            if len(move) <= 6:
                what = ", ".join(
                    f"{pin} ({name_of[pin]}) is its pin {to}"
                    for pin, to in sorted(move.items(), key=lambda item: pin_number_sort_key(item[0]))
                )
                said.append(f"pins renumbered to the part's own: {what}")
            else:
                said.append(
                    f"{len(move)} pins renumbered to the part's own numbers, by their names"
                )
        elif suggestion is not None and suggestion.source == "catalog":
            part_says = dict(ours)
            wrong = [
                f"pin {pin} is {name} in the schematic but {part_says[pin]} on the part"
                for pin, name in schematic
                if pin in part_says
                and pin_name_key(name) in _WIRED_BY
                and pin_name_key(part_says[pin]) in _WIRED_BY
                and pin_name_key(name) != pin_name_key(part_says[pin])
            ]
            if wrong:
                said.append("; ".join(wrong) + _WRONG_PINOUT)

        numbered: dict[str, str] = {}
        lettered: PinNames = ()
        if footprint is not None:
            numbered, lettered = _numbered(component, pins, footprint, ours, move, source)
        if numbered:
            moves[ref] = {**move, **numbered}
        if lettered:
            by_number = {number: pin for pin, number in numbered.items()}
            if len(lettered) <= 6:
                where = ", ".join(f"{by_number[number]} is pin {number}" for number, _n in lettered)
                said.append(f"pins numbered here, with their names on the part: {where}")
            else:
                said.append(f"{len(lettered)} pins numbered here, with their names on the part")

        if suggestion is not None and footprint is not None:
            if suggestion.source != "catalog" and len(footprint.pins) >= 3:
                # A schematic's own names, on a part the catalog does not know: printed on the
                # board, in the part's numbering. Not on a two-legged part, whose polarity mark
                # already says which leg is which.
                own = {pin.number: pin.name for pin in footprint.pins}
                names = tuple(
                    (move.get(pin, pin), name)
                    for pin, name in schematic
                    if move.get(pin, pin) in own
                    and own[move.get(pin, pin)] != name
                    and pin not in numbered
                )
                called = {**own, **dict(names)}
                suggestion = replace(
                    suggestion,
                    pin_names=names,
                    symbol=suggestion.symbol
                    or _transistor_symbol(component, [name or "" for name in called.values()]),
                )
            if lettered:
                names = tuple(
                    sorted(
                        (*suggestion.pin_names, *lettered),
                        key=lambda named: pin_number_sort_key(named[0]),
                    )
                )
                suggestion = replace(suggestion, pin_names=names)
            suggestions[ref] = suggestion
        if said:
            notes[ref] = said

    nets = tuple(
        replace(
            net,
            nodes=tuple(
                NetNode(node.component_ref, moves.get(node.component_ref, {}).get(node.pin, node.pin))
                for node in net.nodes
            ),
        )
        if any(node.component_ref in moves for node in net.nodes)
        else net
        for net in imported.nets
    )
    # Components the netlist's nets name but its component list does not: a hand-edited or
    # partial export. Guessed, as before, so they can still be placed.
    for ref, pins in sorted(pins_by_ref.items()):
        if ref not in placed and ref not in suggestions and not any(
            c.ref == ref for c in imported.components
        ):
            suggestions[ref] = PartSuggestion(ref, guess_footprint_id(ref, _pins_needed(pins)), "", "guess")
    return NetlistPlan(
        nets=nets,
        suggestions=suggestions,
        notes={ref: tuple(lines) for ref, lines in notes.items()},
    )


#: How the parsers say, once per part, that a part has no footprint.
_NO_FOOTPRINT_WARNING = re.compile(r'^Component "(?P<ref>[^"]+)" has no footprint; ')
#: References named on one line of :func:`import_notes`; the rest are counted.
_REFS_NAMED = 6


def import_notes(imported: KicadNetlistImport, plan: NetlistPlan) -> tuple[tuple[str, str], ...]:
    """What an import has to say, as (references, sentence), the most serious first.

    One line per THING, not per part: twenty parts with no footprint are one line. The window
    shows the first dozen, and a board wired for the wrong pinout was past them. The
    references are empty for a sentence that names its own.
    """
    said: dict[str, list[str]] = {}
    warnings: list[str] = []
    for warning in imported.warnings:
        match = _NO_FOOTPRINT_WARNING.match(warning)
        if match is None:
            warnings.append(warning)
        else:
            said.setdefault(_NO_FOOTPRINT_NOTE, []).append(match["ref"])
    for ref, lines in plan.notes.items():
        for line in lines:
            said.setdefault(line, []).append(ref)

    def named(refs: list[str]) -> str:
        ordered = sorted(dict.fromkeys(refs), key=_natural_ref_key)
        more = len(ordered) - _REFS_NAMED
        return ", ".join(ordered[:_REFS_NAMED]) + (f" +{more}" if more > 0 else "")

    def rank(line: str) -> int:
        if line.endswith(_WRONG_PINOUT):
            return 0
        return {_NO_FOOTPRINT_NOTE: 3, _NOT_A_PART_NOTE: 4}.get(line, 2)

    lines_out = [(rank(line), named(refs), line) for line, refs in said.items()]
    lines_out += [(1, "", warning) for warning in dict.fromkeys(warnings)]
    return tuple((refs, line) for _rank, refs, line in sorted(lines_out, key=lambda one: one[0]))


def _natural_ref_key(ref: str) -> tuple[str, int, str]:
    prefix = re.sub(r"\d+", "", ref)
    digits = re.sub(r"\D", "", ref)
    return (prefix, int(digits) if digits else 0, ref)


def plan_refresh(
    imported: KicadNetlistImport,
    document: PerfDocument,
    lookup: Callable[[str], Footprint | None],
) -> tuple[PartRefresh, ...]:
    """Compare ``imported`` against parts already in ``document`` (on any board or unplaced
    on the schematic) and report each part whose value, footprint, pin names, pin roles or
    symbol differs.

    A footprint guessed solely from reference letter and pin count never proposes replacing
    an existing part's package; only catalog matches and mapped KiCad footprints do.
    """
    pins_by_ref: dict[str, set[str]] = {}
    net_by_ref: dict[str, dict[str, str]] = {}
    for net in imported.nets:
        for node in net.nodes:
            pins_by_ref.setdefault(node.component_ref, set()).add(node.pin)
            net_by_ref.setdefault(node.component_ref, {})[node.pin] = net.id

    existing_by_ref: dict[str, ComponentInstance | SchematicPart] = {
        part.ref: part for part in document.parts
    }
    for component in document.components:
        existing_by_ref[component.ref] = component
    for extra in document.boards:
        for component in extra.components:
            existing_by_ref[component.ref] = component

    refreshes: list[PartRefresh] = []
    for imp in imported.components:
        existing = existing_by_ref.get(imp.ref)
        if existing is None:
            continue
        pins = pins_by_ref.get(imp.ref, set())
        suggestion, _said = _suggest(imp, _pins_needed(pins), lookup)

        new_value: str | None = (
            suggestion.value if suggestion.value != existing.value else None
        )
        new_footprint_id: str | None = (
            suggestion.footprint_id
            if suggestion.source != "guess"
            and suggestion.footprint_id != existing.footprint_id
            else None
        )

        # Resolve the target footprint for pin-name comparison (the proposed package if
        # changing, otherwise the part's current package).
        target_fp_id = new_footprint_id if new_footprint_id is not None else existing.footprint_id
        footprint = lookup(target_fp_id)
        if footprint is not None and suggestion.source != "catalog" and len(footprint.pins) >= 3:
            schematic = schematic_pin_names(imp)
            ours = _part_names(footprint, suggestion.pin_names)
            ours = tuple((number, name) for number, name in ours if name)
            nets_here = net_by_ref.get(imp.ref, {})
            move = pin_renumbering(schematic, ours, pins, nets_here)
            # A pin numbered at the first import keeps the number and the name it got.
            before = _part_names(footprint, existing.pin_names)
            numbered, lettered = _numbered(imp, pins, footprint, before, move, suggestion.source)
            kept = tuple(
                (number, name) for number, name in before if number in set(numbered.values())
            )
            own = {pin.number: pin.name for pin in footprint.pins}
            names = tuple(
                (move.get(pin, pin), name)
                for pin, name in schematic
                if move.get(pin, pin) in own
                and own[move.get(pin, pin)] != name
                and pin not in numbered
            )
            names = tuple(
                sorted(
                    (*names, *(named for named in kept if own.get(named[0]) != named[1]), *lettered),
                    key=lambda named: pin_number_sort_key(named[0]),
                )
            )
            suggestion = replace(suggestion, pin_names=names)

        new_pin_names: PinNames | None = None
        if suggestion.pin_names != existing.pin_names and (
            suggestion.pin_names or (new_footprint_id is not None and existing.pin_names)
        ):
            new_pin_names = suggestion.pin_names

        new_pin_roles: PinRoles | None = None
        if suggestion.pin_roles != existing.pin_roles and (
            suggestion.pin_roles or (new_footprint_id is not None and existing.pin_roles)
        ):
            new_pin_roles = suggestion.pin_roles

        new_symbol: PartSymbol | None = (
            suggestion.symbol
            if suggestion.symbol is not None and suggestion.symbol != existing.symbol
            else None
        )

        if (
            new_value is None
            and new_footprint_id is None
            and new_pin_names is None
            and new_pin_roles is None
            and new_symbol is None
        ):
            continue

        placed = isinstance(existing, ComponentInstance)
        refreshes.append(
            PartRefresh(
                id=existing.id,
                ref=existing.ref,
                placed=placed,
                locked=existing.locked if isinstance(existing, ComponentInstance) else False,
                old_value=existing.value,
                new_value=new_value,
                old_footprint_id=existing.footprint_id,
                new_footprint_id=new_footprint_id,
                old_pin_names=existing.pin_names,
                new_pin_names=new_pin_names,
                old_pin_roles=existing.pin_roles,
                new_pin_roles=new_pin_roles,
                old_symbol=existing.symbol,
                new_symbol=new_symbol,
            )
        )

    refreshes.sort(key=lambda r: _natural_ref_key(r.ref))
    return tuple(refreshes)
