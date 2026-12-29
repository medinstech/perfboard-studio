"""Netlist exporters: KiCad Eeschema (``.net``) and SPICE3 / ngspice / LTspice (``.cir``).

Perfboard Studio already imports KiCad netlists (``parsers.kicad`` + ``parsers.kicad_parts``);
this module is the other half of the loop. A circuit drawn in the built-in schematic editor
(or edited on the board) can be handed back to KiCad for PCB layout, or opened in a SPICE
simulator (ngspice, LTspice, KiCad's integrated simulator) to check voltages and waveforms
before heating the soldering iron.

Both exporters read the whole circuit — every component placed on any board plus every
unplaced part in ``doc.parts`` (``system.circuit_parts``) — and are pure engine functions:
no Qt, no filesystem, no wall clock, no RNG, deterministic output order, LF line endings.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from .connectivity import FootprintLookup
from .model import (
    ComponentInstance,
    Footprint,
    Net,
    NetClass,
    PerfDocument,
    SchematicPart,
    pin_name_of,
    pin_number_sort_key,
)
from .simparts import Quantity, quantity, volts_in
from .system import circuit_parts
from .version import __version__

type _Part = ComponentInstance | SchematicPart

_PITCH_MM = 2.54

_CLASS_ORDER: dict[NetClass, int] = {"ground": 0, "power": 1, "signal": 2}

_REF_TOKEN_RE = re.compile(r"(\d+)")

_AXIAL_RE = re.compile(
    r"^axial-(?P<holes>\d+)h-(?P<length>[\d.]+)x(?P<diameter>[\d.]+)"
    r"(?P<pol>-pol)?(?P<vert>-v2|-v)?$"
)
_R_AXIAL_RE = re.compile(r"^r-axial-(?P<holes>\d+)$")
_C_ELEC_RE = re.compile(r"^c-elec-d(?P<diameter>[\d.]+)-p(?P<holes>\d+)(?:-h[\d.]+)?$")
_C_DISC_EXACT_RE = re.compile(
    r"^c-disc-d(?P<diameter>[\d.]+)-p(?P<holes>\d+)-t(?P<width>[\d.]+)$"
)
_C_DISC_SIMPLE_RE = re.compile(r"^c-disc-p(?P<holes>\d+)$")
_C_FILM_EXACT_RE = re.compile(
    r"^c-film-(?P<length>[\d.]+)x(?P<width>[\d.]+)x[\d.]+-p(?P<holes>\d+)$"
)
_C_FILM_SIMPLE_RE = re.compile(r"^c-film-p(?P<holes>\d+)$")
_DIP_RE = re.compile(r"^dip-(?P<pins>\d+)(?P<wide>-wide)?$")
_HDR_RE = re.compile(r"^(?P<kind>hdr|skt)-(?P<a>\d+)x(?P<b>\d+)(?P<ra>-ra)?(?:-std)?$")
_IDC_RE = re.compile(r"^idc-2x(?P<n>\d+)(?:-std)?$")
_TERM_RE = re.compile(r"^screw-terminal-(?P<ways>\d+)(?P<vert>-v)?$")
_LED_RE = re.compile(r"^led-(?P<d>3|5|10)mm$")
_WIRE_RE = re.compile(r"^wire-(?P<wires>\d+)(?:-p(?P<step>\d+))?$")

# What KiCad 10's own library has, for the packages whose name there is their size. A name put
# together from this board's hole spacing and body ("R_Axial_DIN0207_L6.5mm...", a capacitor on
# 5.08 mm) is one KiCad does not have, and every resistor came up as a missing footprint. The
# nearest that is there is the part as it is made; its legs were bent to reach these holes.

#: Resistors: DIN size, length, diameter, and the lead spacings lying down and standing up.
_KICAD_RESISTORS: tuple[tuple[str, float, float, tuple[float, ...], tuple[float, ...]], ...] = (
    ("0204", 3.6, 1.6, (5.08, 7.62), (2.54, 5.08)),
    ("0207", 6.3, 2.5, (7.62, 10.16, 15.24), (2.54, 5.08)),
    ("0309", 9.0, 3.2, (12.70, 15.24, 20.32, 25.40), (2.54, 5.08)),
    ("0411", 9.9, 3.6, (12.70, 15.24, 20.32, 25.40), (5.08, 7.62)),
    ("0414", 11.9, 4.5, (15.24, 20.32, 25.40), (5.08, 7.62)),
    ("0614", 14.3, 5.7, (15.24, 20.32, 25.40), (5.08, 7.62)),
    ("0617", 17.0, 6.0, (20.32, 25.40, 30.48), (5.08, 7.62)),
)
#: Diodes: the name, length, diameter, and the spacings as above.
_KICAD_DIODES: tuple[tuple[str, float, float, tuple[float, ...], tuple[float, ...]], ...] = (
    ("DO-35_SOD27", 4.0, 2.0, (7.62, 10.16, 12.70), (2.54, 5.08)),
    ("DO-41_SOD81", 5.2, 2.7, (7.62, 10.16, 12.70), (2.54, 5.08)),
    ("DO-15", 7.6, 3.6, (10.16, 12.70, 15.24), (2.54, 5.08)),
    ("DO-201", 9.5, 5.3, (12.70, 15.24), (5.08,)),
    ("P600_R-6", 9.1, 9.1, (12.70, 20.00), (7.62,)),
)
#: Radial electrolytics: diameter, lead spacings.
_KICAD_CANS: tuple[tuple[float, tuple[float, ...]], ...] = (
    (4.0, (2.0,)), (5.0, (2.5,)), (6.3, (2.5,)), (7.5, (2.5,)), (8.0, (2.5, 3.5, 5.0)), (10.0, (2.5, 5.0, 7.5)),
    (12.5, (2.5, 5.0, 7.5)), (14.0, (5.0, 7.5)), (16.0, (7.5,)), (18.0, (7.5,)),
)
#: Ceramic discs: diameter, thickness, spacing.
_KICAD_DISCS: tuple[tuple[float, float, float], ...] = (
    (3.0, 1.6, 2.5), (3.8, 2.6, 2.5), (5.0, 2.5, 2.5), (5.0, 2.5, 5.0), (6.0, 2.5, 5.0), (6.0, 4.4, 5.0),
    (7.5, 2.5, 5.0), (7.5, 5.0, 7.5), (8.0, 2.5, 5.0), (9.0, 2.5, 5.0), (9.0, 5.0, 7.5), (10.0, 2.5, 5.0),
    (10.5, 5.0, 7.5), (12.5, 5.0, 7.5), (12.5, 5.0, 10.0), (16.0, 5.0, 10.0),
)
#: Film boxes: length, width, spacing, and the maker's series the name ends in.
_KICAD_BOXES: tuple[tuple[float, float, float, str], ...] = (
    (4.6, 2.0, 2.5, "_MKS02_FKP02"), (4.6, 3.0, 2.5, "_MKS02_FKP02"), (7.2, 2.5, 5.0, ""), (7.2, 3.5, 5.0, ""),
    (7.2, 4.5, 5.0, ""), (7.2, 6.0, 5.0, ""), (7.2, 7.2, 5.0, ""), (10.0, 2.5, 7.5, "_MKS4"),
    (10.0, 3.0, 7.5, "_MKS4"), (10.0, 4.0, 7.5, "_MKS4"), (10.3, 5.0, 7.5, "_MKS4"), (10.3, 7.2, 7.5, "_MKS4"),
    (13.0, 4.0, 10.0, "_FKS3_FKP3_MKS4"), (13.0, 6.0, 10.0, "_FKS3_FKP3_MKS4"),
    (13.0, 8.0, 10.0, "_FKS3_FKP3_MKS4"), (18.0, 6.0, 15.0, "_FKS3_FKP3"), (18.0, 9.0, 15.0, "_FKS3_FKP3"),
)


def _nearest(options: Sequence[float], wanted: float) -> float:
    return min(options, key=lambda option: (round(abs(option - wanted), 3), option))


# ---------------------------------------------------------------------------
# Shared sorting & pin lookup helpers
# ---------------------------------------------------------------------------


def _ref_sort_key(ref: str) -> tuple[tuple[int, int | str], ...]:
    """Natural sort key for component references: ``R2`` before ``R10``."""
    tokens = _REF_TOKEN_RE.split(ref)
    out: list[tuple[int, int | str]] = []
    for tok in tokens:
        if not tok:
            continue
        if tok.isdigit():
            out.append((1, int(tok)))
        else:
            out.append((0, tok.casefold()))
    return tuple(out)


def _net_sort_key(net: Net) -> tuple[int, str, str]:
    """Ground nets first, power second, signal third, then alphabetical by name."""
    return (_CLASS_ORDER.get(net.net_class, 2), net.name.casefold(), net.id)


def _sorted_parts(doc: PerfDocument) -> list[_Part]:
    """Every part in the circuit, deduplicated by ref and sorted naturally."""
    by_ref: dict[str, _Part] = {}
    for part in circuit_parts(doc):
        if part.ref not in by_ref:
            by_ref[part.ref] = part
    return sorted(by_ref.values(), key=lambda p: _ref_sort_key(p.ref))


def _pin_order(
    part: _Part,
    fp: Footprint | None,
    net_pins: dict[str, set[str]],
) -> list[str]:
    """Ordered pin numbers for ``part``, using its footprint plus any pins seen in nets."""
    pins: list[str] = [p.number for p in fp.pins] if fp is not None else []
    seen = set(pins)
    extras = sorted(net_pins.get(part.ref, set()) - seen, key=pin_number_sort_key)
    pins.extend(extras)
    return pins


def _resolved_pin_name(part: _Part, fp: Footprint | None, pin_number: str) -> str:
    """Return the effective name for ``pin_number`` on ``part``, or ``""`` if unnamed."""
    if fp is not None:
        for fp_pin in fp.pins:
            if fp_pin.number == pin_number:
                return pin_name_of(part, fp_pin) or ""
    for pnum, pname in part.pin_names:
        if pnum == pin_number and pname:
            return pname
    return ""


# ---------------------------------------------------------------------------
# KiCad Eeschema S-expression netlist (.net)
# ---------------------------------------------------------------------------


def _sexpr_quote(text: str) -> str:
    """Double-quoted KiCad S-expression string literal."""
    cleaned = text.replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
    escaped = cleaned.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def kicad_footprint_name(footprint_id: str, fp: Footprint | None = None) -> str:
    """Map a Perfboard Studio footprint id to a standard KiCad through-hole footprint name.

    Returns a ``Library:Footprint`` string that KiCad PCBNew understands and that
    ``parsers.kicad_parts`` maps straight back on re-import. Packages with no standard
    KiCad equivalent fall back to ``PerfboardStudio:<footprint_id>``.
    """
    if footprint_id == "d-do35":
        return "Diode_THT:D_DO-35_SOD27_P7.62mm_Horizontal"
    if footprint_id == "d-do41":
        return "Diode_THT:D_DO-41_SOD81_P10.16mm_Horizontal"
    if footprint_id == "to92":
        return "Package_TO_SOT_THT:TO-92_Inline"
    if footprint_id == "to92-s":
        return "Package_TO_SOT_THT:TO-92_HandSolder"
    if footprint_id == "to220":
        return "Package_TO_SOT_THT:TO-220-3_Vertical"
    if footprint_id == "xtal-hc49":
        return "Crystal:Crystal_HC49-U_Vertical"
    if footprint_id == "sw-tactile-6x6":
        return "Button_Switch_THT:SW_PUSH_6mm"
    if footprint_id == "sw-tactile-12x12":
        return "Button_Switch_THT:SW_PUSH-12mm"
    if footprint_id == "relay-srd":
        return "Relay_THT:Relay_SPDT_SANYOU_SRD_Series_Form_C"

    if m := _R_AXIAL_RE.match(footprint_id) or _AXIAL_RE.match(footprint_id):
        found = m.groupdict()
        pitch = int(found["holes"]) * _PITCH_MM
        dims = fp.body.dims if fp is not None else {}
        length = float(found.get("length") or dims.get("length", 6.3))
        diameter = float(found.get("diameter") or dims.get("diameter", 2.5))
        diode, standing = found.get("pol") is not None, found.get("vert")
        name, long, thick, lying, upright = min(
            _KICAD_DIODES if diode else _KICAD_RESISTORS,
            key=lambda body: abs(body[1] - length) + abs(body[2] - diameter))
        pitch = _nearest(upright if standing else lying, pitch)
        way = "Vertical" if standing else "Horizontal"
        if diode:
            up = {"-v": "_AnodeUp", "-v2": "_CathodeUp"}.get(standing or "", "")
            return f"Diode_THT:D_{name}_P{pitch:.2f}mm_{way}{up}"
        return f"Resistor_THT:R_Axial_DIN{name}_L{long:.1f}mm_D{thick:.1f}mm_P{pitch:.2f}mm_{way}"

    if m := _C_ELEC_RE.match(footprint_id):
        across = float(m["diameter"])
        diameter, spacings = min(_KICAD_CANS, key=lambda can: abs(can[0] - across))
        pitch = _nearest(spacings, int(m["holes"]) * _PITCH_MM)
        return f"Capacitor_THT:CP_Radial_D{diameter:.1f}mm_P{pitch:.2f}mm"

    if m := _C_DISC_EXACT_RE.match(footprint_id) or _C_DISC_SIMPLE_RE.match(footprint_id):
        found = m.groupdict()
        across, thick, pitch = (
            float(found.get("diameter") or 5.0), float(found.get("width") or 2.5), int(found["holes"]) * _PITCH_MM)
        disc = min(_KICAD_DISCS, key=lambda d: abs(d[0] - across) + abs(d[1] - thick) + abs(d[2] - pitch))
        return f"Capacitor_THT:C_Disc_D{disc[0]:.1f}mm_W{disc[1]:.1f}mm_P{disc[2]:.2f}mm"

    if m := _C_FILM_EXACT_RE.match(footprint_id) or _C_FILM_SIMPLE_RE.match(footprint_id):
        found = m.groupdict()
        dims = fp.body.dims if fp is not None else {}
        length = float(found.get("length") or dims.get("length", 7.2))
        thick = float(found.get("width") or dims.get("width", 2.5))
        pitch = int(found["holes"]) * _PITCH_MM
        # Where its legs go comes first: a box's are stiff.
        box = min(_KICAD_BOXES, key=lambda b: (round(abs(b[2] - pitch), 1), abs(b[0] - length) + abs(b[1] - thick)))
        return f"Capacitor_THT:C_Rect_L{box[0]:.1f}mm_W{box[1]:.1f}mm_P{box[2]:.2f}mm{box[3]}"

    if m := _DIP_RE.match(footprint_id):
        row = "15.24" if m["wide"] else "7.62"
        return f"Package_DIP:DIP-{int(m['pins'])}_W{row}mm"

    if m := _HDR_RE.match(footprint_id):
        a, b = int(m["a"]), int(m["b"])
        orient = "Horizontal" if m["ra"] else "Vertical"
        if m["kind"] == "skt":
            return f"Connector_PinSocket_2.54mm:PinSocket_{a}x{b:02d}_P2.54mm_{orient}"
        return f"Connector_PinHeader_2.54mm:PinHeader_{a}x{b:02d}_P2.54mm_{orient}"

    if m := _IDC_RE.match(footprint_id):
        return f"Connector_IDC:IDC-Header_2x{int(m['n']):02d}_P2.54mm_Vertical"

    if m := _TERM_RE.match(footprint_id):
        ways = int(m["ways"])
        orient = "Vertical" if m["vert"] else "Horizontal"
        return (
            f"TerminalBlock_Phoenix:TerminalBlock_Phoenix_MKDS-1,5-{ways}-5.08_"
            f"1x{ways:02d}_P5.08mm_{orient}"
        )

    if m := _LED_RE.match(footprint_id):
        return f"LED_THT:LED_D{m['d']}.0mm"

    if m := _WIRE_RE.match(footprint_id):
        wires = int(m["wires"])
        if 2 <= wires <= 6:
            return f"Connector_Wire:SolderWire-0.5sqmm_1x{wires:02d}_P4.6mm_D0.9mm_OD2.1mm"

    return f"PerfboardStudio:{footprint_id}"


#: The names a cathode goes by.
_CATHODE_NAMES = frozenset({"K", "C", "-", "CATHODE", "KATHODE"})


def _kicad_pads(part: _Part, fp: Footprint | None, kicad_name: str) -> dict[str, str]:
    """This part's pin numbers to the pads of ``kicad_name``, where the two are numbered apart.

    KiCad's LED is pad 1 = cathode and this library's is pin 1 = anode: handed over by number, every
    LED came out of KiCad soldered in backwards. Its push button has two pads called 1 and two called
    2, the legs that are one piece of metal; here those are pins 1 and 3, and 2 and 4.
    """
    if kicad_name.startswith("LED_THT:LED_D"):
        cathode = next(
            (pin for pin in ("1", "2") if _resolved_pin_name(part, fp, pin).upper() in _CATHODE_NAMES), "2")
        return {cathode: "1", "2" if cathode == "1" else "1": "2"}
    if kicad_name.startswith("Button_Switch_THT:SW_PUSH"):
        return {"1": "1", "3": "1", "2": "2", "4": "2"}
    return {}


def export_kicad_netlist(
    doc: PerfDocument,
    lookup: FootprintLookup,
    *,
    tool: str | None = None,
) -> str:
    """Export ``doc``'s circuit as a KiCad Eeschema Version E S-expression netlist (``.net``)."""
    source_name = doc.meta.name.strip() or "Untitled"
    tool_name = tool if tool is not None else f"Perfboard Studio {__version__}"

    parts = _sorted_parts(doc)
    part_by_ref: dict[str, _Part] = {p.ref: p for p in parts}
    fp_by_ref: dict[str, Footprint | None] = {p.ref: lookup(p.footprint_id) for p in parts}

    # What each part is called in KiCad, and which pad each of its pins is there.
    names = {p.ref: kicad_footprint_name(p.footprint_id, fp_by_ref[p.ref]) for p in parts}
    pads = {p.ref: _kicad_pads(p, fp_by_ref[p.ref], names[p.ref]) for p in parts}
    nets = sorted((n for n in doc.nets if n.nodes), key=_net_sort_key)
    net_of_pad: dict[tuple[str, str], str] = {}
    for net in nets:
        for node in net.nodes:
            ref = node.component_ref
            pad = pads.get(ref, {}).get(node.pin, node.pin)
            if net_of_pad.setdefault((ref, pad), net.id) != net.id and pads[ref]:
                # A button's two joined legs on two nets: KiCad would keep one of them and drop the
                # other without a word, so it is asked for by a name KiCad has to be given.
                names[ref], pads[ref] = f"PerfboardStudio:{part_by_ref[ref].footprint_id}", {}

    lines: list[str] = [
        '(export (version "E")',
        "  (design",
        f"    (source {_sexpr_quote(source_name)})",
        f"    (tool {_sexpr_quote(tool_name)}))",
        "  (components",
    ]
    for part in parts:
        lib_part = part.value.strip() or part.footprint_id
        lines.append(f"    (comp (ref {_sexpr_quote(part.ref)})")
        lines.append(f"      (value {_sexpr_quote(part.value)})")
        lines.append(f"      (footprint {_sexpr_quote(names[part.ref])})")
        lines.append(
            f'      (libsource (lib "PerfboardStudio") (part {_sexpr_quote(lib_part)})))'
        )
    lines.append("  )")

    lines.append("  (nets")
    for code, net in enumerate(nets, start=1):
        lines.append(f'    (net (code "{code}") (name {_sexpr_quote(net.name)})')
        sorted_nodes = sorted(
            net.nodes,
            key=lambda nd: (_ref_sort_key(nd.component_ref), pin_number_sort_key(nd.pin)),
        )
        written: set[tuple[str, str]] = set()
        for node in sorted_nodes:
            pad = pads.get(node.component_ref, {}).get(node.pin, node.pin)
            if (node.component_ref, pad) in written:
                continue
            written.add((node.component_ref, pad))
            part_opt = part_by_ref.get(node.component_ref)
            fp_opt = fp_by_ref.get(node.component_ref)
            pin_fn: str | None = None
            if part_opt is not None:
                name = _resolved_pin_name(part_opt, fp_opt, node.pin)
                if name and name != node.pin:
                    pin_fn = name
            if pin_fn is not None:
                lines.append(
                    f"      (node (ref {_sexpr_quote(node.component_ref)}) "
                    f"(pin {_sexpr_quote(pad)}) "
                    f"(pinfunction {_sexpr_quote(pin_fn)}))"
                )
            else:
                lines.append(
                    f"      (node (ref {_sexpr_quote(node.component_ref)}) "
                    f"(pin {_sexpr_quote(pad)}))"
                )
        lines.append("    )")
    lines.append("  )")
    lines.append(")")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# SPICE3 / ngspice / LTspice netlist (.cir)
# ---------------------------------------------------------------------------

_SPICE_IDENT_BAD = re.compile(r"[^A-Za-z0-9_+-]+")
_SPICE_MODEL_BAD = re.compile(r"[^A-Za-z0-9_.-]+")

_PRIMARY_GROUND_NAMES = frozenset({"GND", "0"})


def _sanitize_spice_node(name: str) -> str:
    cleaned = _SPICE_IDENT_BAD.sub("_", name.strip()).strip("_")
    if not cleaned:
        return "N"
    if cleaned == "0":
        return "N_0"
    return cleaned


def _sanitize_spice_model(name: str, fallback: str) -> str:
    cleaned = _SPICE_MODEL_BAD.sub("_", name.strip()).strip("_")
    if not cleaned:
        return fallback
    # JEDEC names like 1N4148 and 2N3904 are valid SPICE model identifiers and match
    # ngspice/LTspice libraries verbatim; only guard purely numeric values (e.g. "7805").
    if re.fullmatch(r"\d+(?:\.\d+)?", cleaned):
        return f"M_{cleaned}"
    return cleaned


def _spice_ref(ref: str, prefix: str) -> str:
    """Ensure a SPICE element name starts with ``prefix`` (``R``, ``C``, ``L``, ``D``, ``Q``, ``M``, ``X``)."""
    cleaned = _SPICE_IDENT_BAD.sub("_", ref.strip()).strip("_") or "1"
    if cleaned[0].upper() == prefix.upper():
        return prefix.upper() + cleaned[1:]
    return f"{prefix.upper()}_{cleaned}"


#: SPICE's suffixes, largest first. It reads capitals as small letters, so a million is ``meg``.
_SPICE_SUFFIXES: tuple[tuple[str, float], ...] = (
    ("g", 1e9), ("meg", 1e6), ("k", 1e3), ("", 1.0), ("m", 1e-3), ("u", 1e-6), ("n", 1e-9), ("p", 1e-12))
_QUANTITY_OF: dict[str, Quantity] = {"R": "ohms", "C": "farads", "L": "henries"}
#: What stands in for a part nobody has given a value; the file says so beside it.
_NO_VALUE = {"R": "1k", "C": "100n", "L": "10u"}


def spice_value(raw: str, kind: str) -> str | None:
    """A schematic value (``4k7``, ``100 nF``, ``1MΩ``) in SPICE syntax, or None for one that is not
    the value of a resistor, a capacitor or a coil (``kind``).

    Read by ``simparts.quantity``, as the app's own simulation reads it. The first word of it used to
    be taken as it stood, which made ten ohms of "10 kΩ" and a hundred farads of "100 nF".
    """
    if not raw.strip():
        return _NO_VALUE[kind]
    number = quantity(raw, _QUANTITY_OF[kind])
    if number is None:
        return None
    suffix, factor = next(((s, f) for s, f in _SPICE_SUFFIXES if number >= f * (1 - 1e-9)), ("p", 1e-12))
    return f"{number / factor:.6g}{suffix}" if number else "0"


def _spice_element_kind(part: _Part) -> str:
    """Classify a part into a SPICE element letter: ``R``, ``C``, ``L``, ``D``, ``Q``, ``M``, or ``X``."""
    sym = part.symbol
    if sym == "inductor":
        # A lock's coil is one, and nobody says how many henries.
        return "L" if not part.value.strip() or part.value.strip()[0].isdigit() else "X"
    if sym in ("led", "zener"):
        return "D"
    if sym in ("npn", "pnp"):
        return "Q"
    if sym in ("nmos", "pmos"):
        return "M"
    if sym == "njf":
        return "J"
    if sym is not None:
        return "X"

    fid = part.footprint_id.lower()
    if fid.startswith("r-axial-"):
        return "R"
    if fid.startswith(("c-elec-", "c-disc-", "c-film-")):
        return "C"
    if fid.startswith(("d-", "led-")):
        return "D"

    prefix = re.match(r"^[A-Za-z]+", part.ref)
    letters = prefix.group(0).upper() if prefix else ""
    if letters == "R":
        return "R"
    if letters == "C":
        return "C"
    if letters == "L":
        return "L"
    if letters in ("D", "LED"):
        return "D"
    if letters == "Q":
        return "Q"
    if letters == "M":
        return "M"
    return "X"


def _find_pin_by_names(
    pins: Sequence[str],
    pin_names: dict[str, str],
    candidates: frozenset[str],
) -> str | None:
    for pin in pins:
        name = pin_names.get(pin, "").strip().upper()
        if name in candidates:
            return pin
    return None


def _build_spice_node_map(doc: PerfDocument) -> tuple[dict[tuple[str, str], str], list[str]]:
    """Map ``(ref, pin) -> spice_node_name`` and collect header notes about ground mapping."""
    nets = sorted((n for n in doc.nets if n.nodes), key=_net_sort_key)
    ground_nets = [n for n in nets if n.net_class == "ground"]

    zero_net_id: str | None = None
    if len(ground_nets) == 1:
        zero_net_id = ground_nets[0].id
    elif len(ground_nets) > 1:
        for g in ground_nets:
            if g.name.strip().upper() in _PRIMARY_GROUND_NAMES:
                zero_net_id = g.id
                break
        if zero_net_id is None:
            zero_net_id = ground_nets[0].id

    # SPICE tells no capitals from small letters, and to ngspice "gnd" is node 0 itself: "Out" and
    # "OUT", or a signal somebody called GND, would each have been one net with another.
    used_names: set[str] = {"0", "gnd"}
    node_map: dict[tuple[str, str], str] = {}
    notes: list[str] = []

    for net in nets:
        if net.id == zero_net_id:
            spice_name = "0"
            notes.append(f"* Ground net '{net.name}' mapped to SPICE node 0")
        else:
            base = _sanitize_spice_node(net.name)
            spice_name = base
            suffix = 2
            while spice_name.lower() in used_names:
                spice_name = f"{base}_{suffix}"
                suffix += 1
            used_names.add(spice_name.lower())
        for node in net.nodes:
            node_map[(node.component_ref, node.pin)] = spice_name

    return node_map, notes


#: A transistor's leads come in every order there is, so an order nobody gave is not made up.
_LEADS_UNSAID = "* {ref}: nobody has said which lead is which, so it is a stub. Name its pins to have it here."


def export_spice_netlist(doc: PerfDocument, lookup: FootprintLookup) -> str:
    """Export ``doc``'s circuit as a SPICE3 / ngspice / LTspice netlist (``.cir``)."""
    title = (doc.meta.name.strip() or "Untitled").replace("\r", " ").replace("\n", " ")
    parts = _sorted_parts(doc)

    net_pins: dict[str, set[str]] = {}
    net_volts: dict[tuple[str, str], float | None] = {}
    for net in doc.nets:
        for node in net.nodes:
            net_pins.setdefault(node.component_ref, set()).add(node.pin)
            net_volts[(node.component_ref, node.pin)] = net.voltage_v

    node_map, ground_notes = _build_spice_node_map(doc)

    lines: list[str] = [
        f"* {title} — Perfboard Studio {__version__}",
        *ground_notes,
    ]

    diode_models: dict[str, str] = {}
    bjt_models: dict[str, str] = {}
    mos_models: dict[str, str] = {}
    jfet_models: dict[str, str] = {}
    subckts: dict[str, list[str]] = {}
    node_names = {node.lower() for node in node_map.values()}
    taken: set[str] = set()

    def _named(ref: str, prefix: str) -> str:
        """The element's name, no two alike: SPICE has one namespace for each letter."""
        base = _spice_ref(ref, prefix)
        name, n = base, 2
        while name.lower() in taken:
            name, n = f"{base}_{n}", n + 1
        taken.add(name.lower())
        return name

    for part in parts:
        fp = lookup(part.footprint_id)
        pins = _pin_order(part, fp, net_pins)
        if not pins:
            lines.append(f"* {part.ref} ({part.footprint_id}): no pins")
            continue

        pin_names: dict[str, str] = {p: _resolved_pin_name(part, fp, p) for p in pins}

        def _node_for(pin: str, ref: str = part.ref) -> str:
            known = node_map.get((ref, pin))
            if known is None:
                base = known = f"NC_{_sanitize_spice_node(ref)}_{_sanitize_spice_node(pin)}"
                n = 2
                while known.lower() in node_names:
                    known, n = f"{base}_{n}", n + 1
                node_names.add(known.lower())
                node_map[(ref, pin)] = known
            return known

        if part.symbol in ("battery", "jack") and len(pins) == 2:
            # Where the power comes in. Left as a stub like any other part, every circuit
            # drawn with its battery came out with no source in it.
            plus = _find_pin_by_names(pins, pin_names, frozenset({"+", "POS", "ANODE"}))
            minus = _find_pin_by_names(pins, pin_names, frozenset({"-", "NEG", "CATHODE"}))
            if plus is not None and minus is not None and plus != minus:
                volts, under = net_volts.get((part.ref, plus)), net_volts.get((part.ref, minus))
                if volts is not None and _node_for(minus) != "0":
                    # What it stands on may not be ground: the upper of two in series.
                    volts = volts - under if under is not None else None
                if volts is None:
                    volts = volts_in(part.value)
                if volts is not None:
                    lines.append(
                        f"{_named(part.ref, 'V')} {_node_for(plus)} {_node_for(minus)} DC {volts:g}"
                    )
                    continue
                lines.append(
                    f"* {part.ref} is a supply whose voltage nobody has said: "
                    f"give it a value such as 9V to have a source here."
                )

        if part.symbol == "potentiometer" or (
            fp is not None and fp.body.archetype == "potentiometer"
        ):
            # The two halves of its track, met at the wiper: as a stub it left every circuit
            # with a knob on it open there.
            taper = re.compile(r"^[ABCW](?=\d)", re.IGNORECASE)
            ohms = quantity(taper.sub("", part.value.strip()), "ohms")
            if ohms is not None and ohms > 0 and len(pins) == 3:
                wiper = _find_pin_by_names(pins, pin_names, frozenset({"W", "WIPER"})) or pins[1]
                first, last = (_node_for(p) for p in pins if p != wiper)
                name = _named(part.ref, "R")
                taken.update((f"{name}_1".lower(), f"{name}_2".lower()))
                turn = f"turn_{name}".replace("-", "_").replace("+", "_")
                lines.append(f"* {part.ref} is turned halfway: set {turn} between 0.01 and 0.99.")
                lines.append(f".param {turn}=0.5")
                lines.append(f"{name}_1 {first} {_node_for(wiper)} {{{ohms:g}*{turn}}}")
                lines.append(f"{name}_2 {_node_for(wiper)} {last} {{{ohms:g}*(1-{turn})}}")
                continue

        kind = _spice_element_kind(part)
        # Only emit primitive 2-pin/3-pin SPICE cards when the pin count matches; otherwise
        # fall back to a subcircuit call (e.g. a resistor network or 4-pin bridge rectifier).
        if kind in ("R", "C", "L") and len(pins) == 2:
            ordered = list(pins)
            if kind == "C" and fp is not None and fp.polarized:
                pos = _find_pin_by_names(pins, pin_names, frozenset({"+", "POS", "ANODE"}))
                neg = _find_pin_by_names(pins, pin_names, frozenset({"-", "NEG", "CATHODE"}))
                if pos is not None and neg is not None and pos != neg:
                    ordered = [pos, neg]
            val = spice_value(part.value, kind)
            if val is not None:
                if not part.value.strip():
                    lines.append(f"* {part.ref} has no value: {val} stands in for it.")
                n1, n2 = _node_for(ordered[0]), _node_for(ordered[1])
                lines.append(f"{_named(part.ref, kind)} {n1} {n2} {val}")
                continue
            lines.append(f"* {part.ref}: its value is not one SPICE has a number for, so it is a stub.")

        if kind == "D" and len(pins) == 2:
            anode = _find_pin_by_names(pins, pin_names, frozenset({"A", "+", "ANODE"}))
            cathode = _find_pin_by_names(pins, pin_names, frozenset({"K", "C", "-", "CATHODE"}))
            if anode is not None and cathode is not None and anode != cathode:
                ordered = [anode, cathode]
            elif part.footprint_id.lower().startswith("led-") or part.symbol == "led":
                # Perfboard Studio LEDs have pin 1 = anode, pin 2 = cathode.
                ordered = [pins[0], pins[1]]
            else:
                # Standard axial diodes (d-do35, d-do41) have pin 1 = cathode, pin 2 = anode.
                ordered = [pins[1], pins[0]]
            model = _sanitize_spice_model(part.value, "D_DEFAULT")
            diode_models.setdefault(model, "D")
            lines.append(
                f"{_named(part.ref, 'D')} {_node_for(ordered[0])} {_node_for(ordered[1])} {model}"
            )
            continue

        if kind == "Q" and len(pins) == 3:
            c_pin = _find_pin_by_names(pins, pin_names, frozenset({"C", "COLLECTOR"}))
            b_pin = _find_pin_by_names(pins, pin_names, frozenset({"B", "BASE"}))
            e_pin = _find_pin_by_names(pins, pin_names, frozenset({"E", "EMITTER"}))
            if (
                c_pin is not None
                and b_pin is not None
                and e_pin is not None
                and len({c_pin, b_pin, e_pin}) == 3
            ):
                model = _sanitize_spice_model(part.value, "Q_DEFAULT")
                bjt_type = "PNP" if part.symbol == "pnp" else "NPN"
                bjt_models.setdefault(model, bjt_type)
                nodes_str = " ".join(_node_for(p) for p in (c_pin, b_pin, e_pin))
                lines.append(f"{_named(part.ref, 'Q')} {nodes_str} {model}")
                continue
            lines.append(_LEADS_UNSAID.format(ref=part.ref))

        if kind == "M" and len(pins) in (3, 4):
            d_pin = _find_pin_by_names(pins, pin_names, frozenset({"D", "DRAIN"}))
            g_pin = _find_pin_by_names(pins, pin_names, frozenset({"G", "GATE"}))
            s_pin = _find_pin_by_names(pins, pin_names, frozenset({"S", "SOURCE"}))
            if (
                d_pin is not None
                and g_pin is not None
                and s_pin is not None
                and len({d_pin, g_pin, s_pin}) == 3
            ):
                bulk = next((p for p in pins if p not in (d_pin, g_pin, s_pin)), s_pin)
                nodes_str = " ".join(_node_for(p) for p in (d_pin, g_pin, s_pin, bulk))
                model = _sanitize_spice_model(part.value, "M_DEFAULT")
                mos_type = "PMOS" if part.symbol == "pmos" else "NMOS"
                mos_models.setdefault(model, mos_type)
                lines.append(f"{_named(part.ref, 'M')} {nodes_str} {model}")
                continue
            lines.append(_LEADS_UNSAID.format(ref=part.ref))

        if kind == "J" and len(pins) == 3:
            legs = [_find_pin_by_names(pins, pin_names, frozenset({name})) for name in ("D", "G", "S")]
            nodes = [_node_for(leg) for leg in legs if leg is not None]
            if len(nodes) == 3:
                model = _sanitize_spice_model(part.value, "J_DEFAULT")
                jfet_models.setdefault(model, "NJF")
                lines.append(f"{_named(part.ref, 'J')} {' '.join(nodes)} {model}")
                continue
            lines.append(_LEADS_UNSAID.format(ref=part.ref))

        # Subcircuit fallback (ICs, regulators, connectors, switches, relays, modules, crystals).
        subckt = _sanitize_spice_model(part.value or part.footprint_id, "SUBCKT")
        pin_labels = [
            f"{p}={pin_names[p]}" if pin_names.get(p) and pin_names[p] != p else p for p in pins
        ]
        # One name is one stub with one number of pins. A second part of that value with
        # other pins stops the whole netlist from loading; so can a button called RESET on a
        # net called RESET, which ngspice may take for the subcircuit another part names.
        plain = subckt
        attempt = 1
        while (plain.lower() in node_names and subckt == plain) or any(
            known.lower() == subckt.lower() and (known != subckt or len(ports) != len(pins))
            for known, ports in subckts.items()
        ):
            subckt = f"{plain}_{len(pins)}pin" + (f"_{attempt}" if attempt > 1 else "")
            attempt += 1
        subckts.setdefault(subckt, pin_labels)
        nodes_str = " ".join(_node_for(p) for p in pins)
        comment = f" ; {' '.join(pin_labels)}" if any("=" in lbl for lbl in pin_labels) else ""
        lines.append(f"{_named(part.ref, 'X')} {nodes_str} {subckt}{comment}")

    if diode_models or bjt_models or mos_models or jfet_models or subckts:
        lines.append("*")
        lines.append("* Model and subcircuit stubs (replace with .include <library> as needed):")
        for model, mtype in sorted(diode_models.items()):
            lines.append(f"* .model {model} {mtype}()")
        for model, mtype in sorted(bjt_models.items()):
            lines.append(f"* .model {model} {mtype}()")
        for model, mtype in sorted(mos_models.items()):
            lines.append(f"* .model {model} {mtype}()")
        for model, mtype in sorted(jfet_models.items()):
            lines.append(f"* .model {model} {mtype}()")
        for subckt, pin_labels in sorted(subckts.items()):
            seen_ports: set[str] = set()
            ports: list[str] = []
            for lbl in pin_labels:
                base = _sanitize_spice_node(lbl.split("=", 1)[-1])
                pname = base
                n = 2
                while pname.lower() in seen_ports:
                    pname = f"{base}_{n}"
                    n += 1
                seen_ports.add(pname.lower())
                ports.append(pname)
            lines.append(f"* .subckt {subckt} {' '.join(ports)}")
            lines.append(f"* .ends {subckt}")

    lines.append(".end")
    return "\n".join(lines) + "\n"


__all__ = [
    "export_kicad_netlist",
    "export_spice_netlist",
    "kicad_footprint_name",
    "spice_value",
]
