"""Deterministic one-click quick fixes for DRC, LVS, and ERC findings.

Pure and command-bus native: every fix returns a ``(command_type, payload)`` pair ready
to be dispatched through ``CommandBus.dispatch`` as a single undo step.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import count
from typing import Any, Literal

from .catalog import catalog_part, catalog_part_of, free_reference
from .clashes import at_its_own_volts, clashes, on_its_own_pin
from .commands import (
    AddNetPayload,
    AddPartPayload,
    ComponentPlacement,
    ConnectPinsPayload,
    DeleteComponentPayload,
    DeleteConductorsPayload,
    DeleteNetPayload,
    DeletePartPayload,
    DisconnectPinsPayload,
    InsertInLinePayload,
    InsertSnippetPayload,
    MergeNetsPayload,
    MoveComponentsPayload,
    NewConductor,
    NewSolderTraceConductor,
    NewWireConductor,
    PowerPartPayload,
    ReplaceConductorsPayload,
    RotateComponentPayload,
    SupplyWiring,
    SwapPinsPayload,
    UpdateComponentPayload,
    UpdatePartPayload,
    next_net_name,
)
from .connectivity import FootprintLookup
from .drc import placed_body_box, placed_entry, run_drc
from .footprints import wire_entry
from .geometry import (
    all_pin_holes,
    edges_touched,
    entry_faces_away,
    is_inside_board,
    on_edge_reach_mm,
    substrate_edges_mm,
)
from .halfwired import half_wired, the_missing_part
from .highside import by_a_small_npn
from .i2caddress import Place, address_pins, i2c_address, same_addresses, unheld
from .mixups import COUNTERPART, mixups
from .model import (
    ComponentInstance,
    HoleCoord,
    Net,
    NetNode,
    PerfDocument,
    Rotation,
    SolderTraceConductor,
    SpineSpec,
    WireConductor,
    pin_name_of,
    supply_kind,
)
from .oneway import com_to_the_supply, to_the_supply
from .openlegs import loose_ends_joined, open_legs, the_missing_wire
from .pinfunctions import I2C_PINS
from .pinload import by_a_transistor, pin_asks, to_another_pin
from .powerup import lamp_ohms, level_converter, motor_entry, power_choices, power_entry
from .siglevel import MOST_V, divided, too_high, too_low_a_part
from .signalpin import LOGIC_LEVEL, signal_choices
from .simparts import volts_in
from .supplyrange import inlets, net_volts, off_range
from .system import circuit_parts, references_in_use
from .wiregauge import HEAVIEST_AWG, STOCKED_AWG, fits_hole, minimum_awg_for_current

DEFAULT_SPINE_GAUGE_MM = 0.6
THINNEST_AWG = STOCKED_AWG[0]

#: Every UI label key a QuickFix may return, so ``tests/test_i18n.py`` verifies coverage.
QUICKFIX_LABELS: tuple[str, ...] = (
    "Add a Driver Transistor",
    "Move It to the Supply",
    "Join COM to the Supply",
    "Join It to Ground",
    "Add Two Capacitors", "Add a Capacitor",
    "Reinforce with Wire Spine",
    "Convert to Insulated Wire",
    "Upgrade Wire Gauge",
    "Fit Wire to Hole Size",
    "Rotate Terminal Outward",
    "Delete Floating Copper",
    "Delete Single-Pin Net",
    "Disconnect NC Pin",
    "Flip Polarity",
    "Remove Unconnected Part",
    "Add a Resistor",
    "Connect Its Power",
    "Switch It On",
    "Add a Pull-up Resistor", "Add Two Pull-up Resistors",
    "Add a Diode",
    "Connect It to a Free Pin",
    "Swap SDA and SCL",
    "Change One Address",
    "Power It from 3.3 V",
    "Add Two Resistors",
    "Add a Level Converter",
    "Take an IRLZ44N",
    "Switch It with a Transistor",
    "Add a Pull-down Resistor",
    "Use Another Pin",
    "Swap Its Two Leads",
    "Take the Pin Off",
    "Join the Two Grounds",
    "Take a Bigger Resistor",
    "Take a Smaller Resistor",
    "Take Its Counterpart",
    "Join It to the Supply",
    "Join It across the Coil",
    "Join the Two Loose Ends",
    "Give It Another Supply",
    "Bring the Power In",
)


@dataclass(frozen=True, slots=True)
class QuickFix:
    """One actionable fix button / menu entry for a verification finding."""

    id: str
    #: English UI label key (passed through ``t()`` at the call site).
    label_key: str
    command_type: str
    payload: Any
    scope: Literal["board", "design"] = "board"


def _reinforce_traces_fix(
    doc: PerfDocument, conductor_ids: Sequence[str]
) -> QuickFix | None:
    wanted = set(conductor_ids)
    remove_ids: list[str] = []
    replacements: list[NewConductor] = []
    for cond in doc.conductors:
        if cond.id in wanted and isinstance(cond, SolderTraceConductor) and cond.spine is None:
            remove_ids.append(cond.id)
            replacements.append(
                NewSolderTraceConductor(
                    path=cond.path,
                    buildup=cond.buildup,
                    spine=SpineSpec(material="tinned-copper", gauge=DEFAULT_SPINE_GAUGE_MM),
                    net_id=cond.net_id,
                    layer_z=cond.layer_z,
                    kind="solder-trace-wired",
                    side=cond.side,
                )
            )
    if not remove_ids:
        return None
    return QuickFix(
        id="reinforce-spine",
        label_key="Reinforce with Wire Spine",
        command_type="conductor.replace",
        payload=ReplaceConductorsPayload(
            remove_ids=tuple(remove_ids),
            conductors=tuple(replacements),
            label=f"Reinforce {len(remove_ids)} trace with wire spine"
            if len(remove_ids) == 1
            else f"Reinforce {len(remove_ids)} traces with wire spine",
        ),
    )


def _insulate_wires_fix(
    doc: PerfDocument, conductor_ids: Sequence[str]
) -> QuickFix | None:
    wanted = set(conductor_ids)
    remove_ids: list[str] = []
    replacements: list[NewConductor] = []
    for cond in doc.conductors:
        if cond.id in wanted and isinstance(cond, WireConductor) and cond.kind == "bare-wire":
            remove_ids.append(cond.id)
            replacements.append(
                NewWireConductor(
                    path=cond.path,
                    kind="insulated-wire",
                    side=cond.side,
                    gauge_awg=cond.gauge_awg,
                    color=cond.color,
                    net_id=cond.net_id,
                    layer_z=cond.layer_z,
                )
            )
    if not remove_ids:
        return None
    return QuickFix(
        id="insulate-wire",
        label_key="Convert to Insulated Wire",
        command_type="conductor.replace",
        payload=ReplaceConductorsPayload(
            remove_ids=tuple(remove_ids),
            conductors=tuple(replacements),
            label=f"Convert {len(remove_ids)} bare wire to insulated"
            if len(remove_ids) == 1
            else f"Convert {len(remove_ids)} bare wires to insulated",
        ),
    )


def _wire_gauge_fix(
    doc: PerfDocument, conductor_ids: Sequence[str], *, fit_hole: bool
) -> QuickFix | None:
    wanted = set(conductor_ids)
    net_by_id = {net.id: net for net in doc.nets}
    remove_ids: list[str] = []
    replacements: list[NewConductor] = []

    target_fit: int = next(
        (awg for awg in range(HEAVIEST_AWG, THINNEST_AWG + 1) if fits_hole(awg, doc.board.drill_diameter)),
        THINNEST_AWG,
    )

    for cond in doc.conductors:
        if cond.id not in wanted or not isinstance(cond, WireConductor):
            continue
        if fit_hole:
            new_awg = target_fit
        else:
            net = net_by_id.get(cond.net_id) if cond.net_id is not None else None
            if net is None or net.current_a is None:
                continue
            needed = minimum_awg_for_current(net.current_a)
            if needed is None:
                continue
            new_awg = max(needed, target_fit) if not fits_hole(needed, doc.board.drill_diameter) else needed
        if cond.gauge_awg == new_awg:
            continue
        remove_ids.append(cond.id)
        replacements.append(
            NewWireConductor(
                path=cond.path,
                kind=cond.kind,
                side=cond.side,
                gauge_awg=new_awg,
                color=cond.color,
                net_id=cond.net_id,
                layer_z=cond.layer_z,
            )
        )
    if not remove_ids:
        return None
    if fit_hole:
        return QuickFix(
            id="fit-wire-hole",
            label_key="Fit Wire to Hole Size",
            command_type="conductor.replace",
            payload=ReplaceConductorsPayload(
                remove_ids=tuple(remove_ids),
                conductors=tuple(replacements),
                label=f"Resize {len(remove_ids)} wire to fit hole"
                if len(remove_ids) == 1
                else f"Resize {len(remove_ids)} wires to fit hole",
            ),
        )
    return QuickFix(
        id="upgrade-wire-gauge",
        label_key="Upgrade Wire Gauge",
        command_type="conductor.replace",
        payload=ReplaceConductorsPayload(
            remove_ids=tuple(remove_ids),
            conductors=tuple(replacements),
            label=f"Upgrade gauge of {len(remove_ids)} wire"
            if len(remove_ids) == 1
            else f"Upgrade gauge of {len(remove_ids)} wires",
        ),
    )


def _rotate_terminal_outward_fix(
    doc: PerfDocument, lookup: FootprintLookup, component_ids: Sequence[str]
) -> QuickFix | None:
    """The terminal turned to face an edge it stands on: about its first pin where that is
    clear of everything, or else moved over by the few holes that make it so. Nothing where it
    could only be turned into another part."""
    comp = next((c for c in doc.components if c.id in component_ids[:1]), None)
    fp = lookup(comp.footprint_id) if comp is not None else None
    if comp is None or fp is None or comp.locked or wire_entry(fp) is None:
        return None

    # What the copper has to say of it is another matter, and a turned part leaves its copper.
    bare = dataclasses.replace(doc, conductors=())

    def said(of: PerfDocument) -> set[tuple[str, tuple[str, ...]]]:
        return {(v.rule, tuple(sorted(v.component_ids))) for v in run_drc(of, lookup) if v.component_ids}

    edges, reach = substrate_edges_mm(doc.board), on_edge_reach_mm(doc.board.pitch)
    others = [placed_body_box(c, known, doc.board) for c in doc.components
              if c.id != comp.id and c.side == comp.side and (known := lookup(c.footprint_id)) is not None]
    turns: tuple[Rotation, ...] = (0, 90, 180, 270)
    tried: list[ComponentInstance] = [
        dataclasses.replace(comp, rotation=turn, anchor=HoleCoord(comp.anchor.col + over, comp.anchor.row + down))
        for over, down in sorted(((c, r) for c in range(-4, 5) for r in range(-4, 5)),
                                 key=lambda by: (abs(by[0]) + abs(by[1]), by))
        for turn in turns if turn != comp.rotation
    ]
    before: set[tuple[str, tuple[str, ...]]] | None = None
    asked = 0
    for candidate in tried:
        if not all(is_inside_board(h, doc.board) for _pin, h in all_pin_holes(candidate, fp)):
            continue
        entry = placed_entry(candidate, fp, doc.board)
        left, right, top, low = body = placed_body_box(candidate, fp, doc.board)
        if entry is None or not edges_touched(body, edges, reach) or entry_faces_away(body, entry[1], edges, reach):
            continue
        if any(left < r and x < right and top < b and y < low for x, r, y, b in others):
            continue
        if asked == 8:
            break
        asked += 1
        before = said(bare) if before is None else before
        there = dataclasses.replace(
            bare, components=tuple(candidate if c.id == comp.id else c for c in doc.components))
        if said(there) - before:
            continue
        return QuickFix(
            id="rotate-terminal-out",
            label_key="Rotate Terminal Outward",
            command_type="component.rotate",
            payload=RotateComponentPayload(id=comp.id, rotation=candidate.rotation),
        ) if candidate.anchor == comp.anchor else QuickFix(
            id="rotate-terminal-out",
            label_key="Rotate Terminal Outward",
            command_type="component.moveMany",
            payload=MoveComponentsPayload(
                placements=(ComponentPlacement(id=comp.id, anchor=candidate.anchor, rotation=candidate.rotation),),
                label=f"Rotate {comp.ref} to {candidate.rotation} degrees"),
        )
    return None


#: What an LED takes in line, by the most volts it can meet: some 10 mA with 2 V over the LED,
#: and never over a quarter of a watt in the resistor. Past the last one it is not one resistor's work.
_LED_RESISTORS: tuple[tuple[float, str], ...] = (
    (5.5, "330"), (9.5, "680"), (13.0, "1k"), (16.0, "1.5k"), (25.0, "2.2k"),
)


def _led_resistor_fix(doc: PerfDocument, lookup: FootprintLookup, refs: Sequence[str]) -> QuickFix | None:
    """A resistor on the LED's anode, of the size its supply asks for."""
    from .simparts import volts_in  # late: the simulator's tables, for one name's voltage

    part = next((p for p in circuit_parts(doc) if p.ref in refs[:1]), None)
    footprint = lookup(part.footprint_id) if part is not None else None
    if part is None or footprint is None:
        return None
    pins = {node.pin: net for net in doc.nets for node in net.nodes if node.component_ref == part.ref}
    ends = [pin for pin in footprint.pins if pin.number in pins]
    if len(footprint.pins) > 2:  # An optocoupler's: the rest is the other side of it.
        ends = [pin for pin in ends if (pin_name_of(part, pin) or "").strip().upper() in ("A", "K")]
    if len(ends) != 2:
        return None
    volts = 0.0
    for net in (pins[pin.number] for pin in ends):
        said = net.voltage_v if net.voltage_v is not None else volts_in(net.name)
        if said is None:
            # A pin gives 5 V at most; a supply that does not say may be a car's battery.
            said = 12.0 if net.net_class == "power" else 0.0
        volts = max(volts, abs(said))
    value = next((ohms for most, ohms in _LED_RESISTORS if volts <= most), None)
    if value is None:
        return None
    anode = next((p for p in ends if (pin_name_of(part, p) or "").strip().upper() in ("A", "+", "ANODE")), ends[0])
    return QuickFix(
        id="add-led-resistor",
        label_key="Add a Resistor",
        command_type="part.insertInLine",
        payload=InsertInLinePayload(
            pin=NetNode(part.ref, anode.number),
            part=AddPartPayload(ref=free_reference(doc, "R", unwired=True), footprint_id="r-axial-4", value=value),
        ),
        scope="design",
    )


def _pull_up_fix(doc: PerfDocument, lookup: FootprintLookup, ref: str) -> QuickFix | None:
    """4.7k from a one-wire sensor's data to the supply it runs on, or from each I2C wire nothing holds
    up to the chip's."""
    part = next((p for p in circuit_parts(doc) if p.ref == ref), None)
    footprint = lookup(part.footprint_id) if part is not None else None
    if part is None or footprint is None:
        return None
    nets = {node.pin: net for net in doc.nets for node in net.nodes if node.component_ref == ref}
    loose = next(([net for _name, _pin, net in one.lines] for one in unheld(doc, lookup) if ref in one.refs), [])
    if not loose:
        loose = [nets[p.number].id for p in footprint.pins
                 if (pin_name_of(part, p) or "").upper() == "DQ" and p.number in nets]
    supply = next((nets[p.number] for p in footprint.pins if supply_kind(pin_name_of(part, p)) == "positive"
                   and p.number in nets and nets[p.number].net_class == "power"), None)
    if not loose or supply is None:
        return None
    used = references_in_use(doc) | {node.component_ref for net in doc.nets for node in net.nodes}
    free = (f"R{k}" for k in count(1) if f"R{k}" not in used)
    resistors = tuple(AddPartPayload(ref=next(free), footprint_id="r-axial-4", value="4.7k") for _ in loose)
    return QuickFix(
        id="add-pull-up",
        label_key="Add a Pull-up Resistor" if len(resistors) == 1 else "Add Two Pull-up Resistors",
        command_type="snippet.insert",
        payload=InsertSnippetPayload(
            name=", ".join(f"{resistor.ref} {resistor.value}" for resistor in resistors),
            parts=resistors,
            connect_existing=(
                ConnectPinsPayload(id=supply.id, nodes=tuple(NetNode(resistor.ref, "1") for resistor in resistors)),
                *(ConnectPinsPayload(id=net, nodes=(NetNode(resistor.ref, "2"),))
                  for resistor, net in zip(resistors, loose, strict=True)),
            ),
        ),
        scope="design",
    )


def _diode_fix(doc: PerfDocument, lookup: FootprintLookup, ref: str) -> QuickFix | None:
    """A diode across a coil, its banded end on the supply."""
    part = next((one for one in circuit_parts(doc) if one.ref == ref), None)
    footprint = lookup(part.footprint_id) if part is not None else None
    # A relay's contacts are on nets of their own.
    coil = {pin.number for pin in (footprint.pins if part is not None and footprint is not None else ())
            if (pin_name_of(part, pin) or "").upper() == "COIL"} if part is not None else set()
    nets = {node.pin: net for net in doc.nets for node in net.nodes
            if node.component_ref == ref and (not coil or node.pin in coil)}
    supply = next((net for net in nets.values() if net.net_class == "power"), None)
    low = next((net for net in nets.values() if net.net_class != "power"), None)
    known = catalog_part("1n4007")
    if len(nets) != 2 or supply is None or low is None or known is None:
        return None
    diode = AddPartPayload(ref=free_reference(doc, "D", unwired=True), footprint_id=known.footprint_id,
                           value=known.placed_value, pin_names=known.pin_names, symbol=known.symbol,
                           pin_roles=known.pin_roles)
    return QuickFix(
        id="add-diode",
        label_key="Add a Diode",
        command_type="snippet.insert",
        payload=InsertSnippetPayload(
            name=f"{diode.ref} {diode.value}",
            parts=(diode,),
            connect_existing=(
                ConnectPinsPayload(id=supply.id, nodes=(NetNode(diode.ref, "1"),)),
                ConnectPinsPayload(id=low.id, nodes=(NetNode(diode.ref, "2"),)),
            ),
        ),
        scope="design",
    )


def _swap_i2c_fix(doc: PerfDocument, lookup: FootprintLookup, ref: str, chip: str) -> QuickFix | None:
    """A module's two I2C wires the other way round, where that puts both of them right."""
    parts = {p.ref: p for p in circuit_parts(doc)}
    if ref not in parts or chip not in parts:
        return None
    known = catalog_part_of(parts[chip].footprint_id, parts[chip].value)
    own = I2C_PINS.get(known.id) if known is not None else None
    nets = {node: net.id for net in doc.nets for node in net.nodes}

    def pins(of: str, names: tuple[str, str]) -> list[str]:
        footprint = lookup(parts[of].footprint_id)
        called = {(pin_name_of(parts[of], p) or "").upper(): p.number for p in footprint.pins} if footprint else {}
        return [called[name] for name in names if name in called]

    mine = pins(ref, ("SDA", "SCL"))
    its = pins(chip, own) if own is not None else []
    if len(mine) != 2 or len(its) != 2:
        return None
    sda, scl = (nets.get(NetNode(ref, pin)) for pin in mine)
    if sda is None or scl is None or [sda, scl] != [nets.get(NetNode(chip, pin)) for pin in reversed(its)]:
        return None
    return QuickFix(
        id="swap-i2c",
        label_key="Swap SDA and SCL",
        command_type="net.swapPins",
        payload=SwapPinsPayload(ref=ref, pin_a=mine[0], pin_b=mine[1]),
        scope="design",
    )


def _address_fix(doc: PerfDocument, lookup: FootprintLookup, refs: Sequence[str]) -> QuickFix | None:
    """The unwired address pin of one of the parts on that part's own supply, or on the ground for
    one its board holds up, where that puts it at an address nobody on the wires has. The last added
    is the first to move."""
    clash = next((one for one in same_addresses(doc, lookup) if set(one.refs) == set(refs)), None)
    parts = {p.ref: p for p in circuit_parts(doc)}
    nets = {node: net for net in doc.nets for node in net.nodes}
    for ref in reversed(clash.refs) if clash is not None else ():
        part = parts[ref]
        known, footprint = catalog_part_of(part.footprint_id, part.value), lookup(part.footprint_id)
        if known is None or footprint is None or clash is None:
            continue
        pins = {(pin_name_of(part, p) or "").upper(): NetNode(ref, p.number) for p in footprint.pins}
        supply = next((nets[node] for name, node in pins.items() if (name == "VIN" or supply_kind(name) == "positive")
                       and node in nets and nets[node].net_class == "power"), None)
        ground = next((nets[node] for name, node in pins.items() if supply_kind(name) == "ground" and node in nets), None)
        ways: tuple[tuple[Place, Net | None], ...] = (("up", supply), ("down", ground))
        for name, way, rail in ((name, way, rail) for name in address_pins(known.id) for way, rail in ways):
            # What moves it from where it is now, whatever its other address pins are on.
            step = (i2c_address(known.id, part.value, {name: way}) or 0) - (i2c_address(known.id, part.value, {}) or 0)
            if step and rail is not None and pins[name] not in nets and clash.address + step not in clash.taken:
                return QuickFix(
                    id="change-i2c-address",
                    label_key="Change One Address",
                    command_type="net.connect",
                    payload=ConnectPinsPayload(id=rail.id, nodes=(pins[name],)),
                    scope="design",
                )
    return None


def _lowered_fix(doc: PerfDocument, lookup: FootprintLookup, ref: str) -> QuickFix | None:
    """A 5 V controller's one wire to a part of 3.3 V, brought down by two resistors. A whole SPI
    of them is a level shifter's work, and ten resistors are nobody's one click."""
    low = next((one for one in too_low_a_part(doc, lookup) if one.ref == ref), None)
    if low is None or len(low.pins) > 1:
        return None
    ((name, _own, its, net),) = low.pins
    if len(net.nodes) > 2:
        return None
    names = {one.name.strip().upper() for one in doc.nets}
    called = f"{ref}_{name}_5V"
    halves = divided(
        doc, lookup, its, called if called.upper() not in names else next_net_name(doc),
        low.controller, SupplyWiring(net.name, net.net_class, (), net.id))
    return None if halves is None else QuickFix(
        id="divide-signal", label_key="Add Two Resistors", command_type="part.power",
        payload=PowerPartPayload(ref=ref, wirings=halves[1], signals_of=low.controller,
                                 parts=halves[0], leaving=(its,)),
        scope="design")


def _on_3v3_fix(doc: PerfDocument, lookup: FootprintLookup, ref: str) -> QuickFix | None:
    """A part that is on 5 V moved to 3.3 V, where it runs on that as well and there is one."""
    part = next(p for p in circuit_parts(doc) if p.ref == ref)
    footprint = lookup(part.footprint_id)
    own = tuple(node for net in doc.nets if net.net_class == "power" for node in net.nodes
                if node.component_ref == ref and footprint is not None
                and any(pin.number == node.pin for pin in footprint.pins))
    bare = dataclasses.replace(doc, nets=tuple(
        dataclasses.replace(net, nodes=tuple(node for node in net.nodes if node not in own)) for net in doc.nets))
    lower = next((one for one in power_choices(bare, lookup, ref)
                  if one.volts is not None and one.volts <= MOST_V), None)
    if lower is not None:
        return QuickFix(
            id="power-from-3v3", label_key="Power It from 3.3 V", command_type="part.power",
            payload=dataclasses.replace(lower.payload, leaving=own), scope="design")
    return None


def _base_fix(doc: PerfDocument, lookup: FootprintLookup, ref: str) -> QuickFix | None:
    """1k before a transistor's base: 2 to 4 mA of it, enough for a tenth of an ampere behind."""
    ask = next((one for one in pin_asks(doc, lookup) if one.ref == ref and one.kind == "base"), None)
    return None if ask is None else QuickFix(
        id="add-base-resistor", label_key="Add a Resistor", command_type="part.insertInLine",
        payload=InsertInLinePayload(pin=ask.lead, part=AddPartPayload(
            ref=free_reference(doc, "R", unwired=True), footprint_id="r-axial-4", value="1k")),
        scope="design")


def _held_down_fix(doc: PerfDocument, lookup: FootprintLookup, ref: str) -> QuickFix | None:
    """10k from a button's pin to ground, for one that goes up to a supply. A circuit with no ground
    yet gets the controller's, on a pin of it that no other net has."""
    ask = next((one for one in pin_asks(doc, lookup) if one.ref == ref and one.kind == "dropped"), None)
    grounds = [net for net in doc.nets if net.net_class == "ground"]
    if ask is None or len(grounds) > 1:
        return None
    chip = next(part for part in circuit_parts(doc) if part.ref == ask.controller)
    footprint = lookup(chip.footprint_id)
    taken = {node for net in doc.nets for node in net.nodes}
    its = next((node for pin in (footprint.pins if footprint is not None else ())
                if (pin_name_of(chip, pin) or "").upper() == "GND" and (node := NetNode(chip.ref, pin.number)) not in taken), None)
    if not grounds and its is None:
        return None
    resistor = AddPartPayload(ref=free_reference(doc, "R", unwired=True), footprint_id="r-axial-4", value="10k")
    return QuickFix(
        id="add-pull-down", label_key="Add a Pull-down Resistor", command_type="snippet.insert",
        payload=InsertSnippetPayload(
            name=f"{resistor.ref} {resistor.value}", parts=(resistor,),
            new_nets=() if grounds or its is None else (
                AddNetPayload(name="GND", net_class="ground", nodes=(its, NetNode(resistor.ref, "2"))),),
            connect_existing=(ConnectPinsPayload(id=ask.net.id, nodes=(NetNode(resistor.ref, "1"),)),
                              *(ConnectPinsPayload(id=net.id, nodes=(NetNode(resistor.ref, "2"),)) for net in grounds))),
        scope="design")


def _pin_fix(doc: PerfDocument, lookup: FootprintLookup, rule: str, ref: str) -> QuickFix | None:
    """What a controller's pin cannot do, done another way."""
    if rule == "base-no-resistor":
        return _base_fix(doc, lookup, ref)
    if rule == "load-on-pin":
        switched = by_a_transistor(doc, lookup, ref)
        return None if switched is None else QuickFix(
            id="by-a-transistor", label_key="Switch It with a Transistor", command_type="part.power",
            payload=switched, scope="design")
    if rule == "pin-floats" and (down := _held_down_fix(doc, lookup, ref)) is not None:
        return down
    moved = to_another_pin(doc, lookup, ref)
    return None if moved is None else QuickFix(
        id="another-pin", label_key="Use Another Pin", command_type="part.power", payload=moved, scope="design")


def _clash_fix(
    doc: PerfDocument, lookup: FootprintLookup, rule: str, refs: Sequence[str], net_id: str | None,
) -> QuickFix | None:
    """Two that clash on a wire, parted; or a resistor that holds an LED to what it is made for."""
    kind = {"outputs-joined": "outputs", "supplies-joined": "supplies", "pin-on-supply": "held",
            "too-high-for-pin": "high", "led-too-bright": "bright", "led-too-dim": "dim", "grounds-apart": "apart"}[rule]
    alike = [one for one in clashes(doc, lookup) if one.kind == kind and one.node.component_ref == refs[0]
             and one.other.component_ref == refs[-1]]
    # One part can have two of a kind, each on a net of its own.
    clash = next((one for one in alike if one.net.id == net_id), next(iter(alike), None))
    if clash is None:
        return None
    if kind in ("outputs", "high"):
        payload = on_its_own_pin(doc, lookup, clash) if kind == "outputs" else at_its_own_volts(doc, lookup, clash)
        return None if payload is None else QuickFix(
            id="another-pin" if kind == "outputs" else "power-from-3v3",
            label_key="Use Another Pin" if kind == "outputs" else "Power It from 3.3 V",
            command_type="part.power", payload=payload, scope="design")
    if clash.ground is not None:
        return QuickFix(id="join-grounds", label_key="Join the Two Grounds", command_type="net.merge",
                        payload=MergeNetsPayload(id=clash.net.id, into=clash.ground.id), scope="design")
    if kind == "bright":
        return _new_value(doc, clash.node.component_ref, lamp_ohms(clash.volts), "bigger-resistor", "Take a Bigger Resistor")
    if kind == "dim":
        return _new_value(doc, clash.node.component_ref, lamp_ohms(clash.volts), "smaller-resistor", "Take a Smaller Resistor")
    off = [one.node for one in alike if one.net.id == clash.net.id]
    if kind == "supplies":
        # The one the net is not called after.
        meant = volts_in(clash.net.name)
        wrong = [node for node, name in ((clash.node, clash.lead), (clash.other, clash.other_lead)) if volts_in(name) != meant]
        if len(wrong) != 1:
            return None
        off = wrong
    return QuickFix(id="take-pin-off", label_key="Take the Pin Off", command_type="net.disconnect",
                    payload=DisconnectPinsPayload(id=clash.net.id, nodes=tuple(off)), scope="design")


def _new_value(doc: PerfDocument, ref: str, value: str, id_: str, label: str) -> QuickFix | None:
    part = next((one for one in circuit_parts(doc) if one.ref == ref), None)
    if part is None:
        return None
    if isinstance(part, ComponentInstance):
        # One locked is not to be changed, and one on another board is out of this one's reach.
        return None if part.locked or part not in doc.components else QuickFix(
            id=id_, label_key=label, command_type="component.update",
            payload=UpdateComponentPayload(id=part.id, value=value), scope="design")
    return QuickFix(id=id_, label_key=label, command_type="part.update",
                    payload=UpdatePartPayload(id=part.id, value=value), scope="design")


def _holds_a_supply(doc: PerfDocument, lookup: FootprintLookup, net: Net) -> bool:
    """Whether a net has a part's supply or ground pin on it, whatever the net is called."""
    parts = {part.ref: part for part in circuit_parts(doc)}
    for node in net.nodes:
        part = parts.get(node.component_ref)
        footprint = None if part is None else lookup(part.footprint_id)
        for pin in footprint.pins if footprint is not None else ():
            if part is not None and pin.number == node.pin and (name := pin_name_of(part, pin)) is not None and (
                    supply_kind(name) is not None or volts_in(name)):
                return True
    return False


def _is_diode(doc: PerfDocument, ref: str) -> bool:
    return any(part.ref == ref and part.footprint_id.startswith("d-") for part in circuit_parts(doc))


def _is_source(doc: PerfDocument, ref: str) -> bool:
    """A battery, or a jack or a connector called after a voltage."""
    part = next((one for one in circuit_parts(doc) if one.ref == ref), None)
    known = None if part is None else catalog_part_of(part.footprint_id, part.value)
    return part is not None and (part.symbol in ("battery", "jack") or (known is not None and known.id in ("power-terminal-2", "power-header-2")))


def _counterpart_fix(doc: PerfDocument, ref: str) -> QuickFix | None:
    """The transistor of the other kind with its legs in the same order."""
    part = next((one for one in circuit_parts(doc) if one.ref == ref), None)
    known = None if part is None else catalog_part_of(part.footprint_id, part.value)
    new = None if known is None else catalog_part(COUNTERPART.get(known.id, ""))
    if part is None or new is None or new.footprint_id != part.footprint_id:
        return None
    fix = _new_value(doc, ref, new.placed_value, "other-kind", "Take Its Counterpart")
    if fix is None or not isinstance(fix.payload, UpdateComponentPayload | UpdatePartPayload):
        return None
    return dataclasses.replace(fix, payload=dataclasses.replace(fix.payload, symbol=new.symbol))


def _supply_fix(doc: PerfDocument, lookup: FootprintLookup, ref: str) -> QuickFix | None:
    """A part on a voltage it does not run on, moved to one here that it does."""
    off = [one for one in off_range(doc, lookup) if one.ref == ref]
    if not off:
        return None
    own = tuple(one.pin for one in off)
    bare = dataclasses.replace(doc, nets=tuple(
        dataclasses.replace(net, nodes=tuple(node for node in net.nodes if node not in own)) for net in doc.nets))
    nets = {net.id: net for net in bare.nets}
    wrong = {(one.net.id, one.pin) for one in off}
    ends = inlets(next(part for part in circuit_parts(doc) if part.ref == ref), lookup)
    for choice in power_choices(bare, lookup, ref):
        lands = {(wiring.net_id, node) for wiring in choice.payload.wirings for node in wiring.nodes}
        joined = next((nets[wiring.net_id] for wiring in choice.payload.wirings
                       if wiring.net_class == "power" and wiring.net_id is not None), None)
        volts = net_volts(bare, lookup, joined) if joined is not None else choice.volts
        # A net can be called by one voltage and carry another: that one is no way out.
        # And one that leaves the pin open and wires another of its pins is an answer to something else.
        if choice.volts is None or lands & wrong or not ends & {node for _net, node in lands} or (volts is not None and abs(volts - choice.volts) > 0.4):
            continue
        return QuickFix(
            id="another-supply", label_key="Give It Another Supply", command_type="part.power",
            payload=dataclasses.replace(choice.payload, leaving=own), scope="design")
    return None


def _logic_level_fix(doc: PerfDocument, ref: str) -> QuickFix | None:
    """A bare MOSFET that wants 10 V on its gate made the one with the same legs that does not. What
    stands on a module of its own is not changed so."""
    new = catalog_part(LOGIC_LEVEL)
    part = next((one for one in circuit_parts(doc) if one.ref == ref), None)
    if new is None or part is None or part.footprint_id != new.footprint_id:
        return None
    return _new_value(doc, ref, new.placed_value, "logic-level", "Take an IRLZ44N")


def _bus_fix(doc: PerfDocument, lookup: FootprintLookup, ref: str) -> QuickFix | None:
    """A part that holds the I2C of a 3.3 V controller up to 5 V, on 3.3 V itself or behind a converter."""
    if (moved := _on_3v3_fix(doc, lookup, ref)) is not None:
        return moved
    between = level_converter(doc, lookup, ref)
    return None if between is None else QuickFix(
        id="level-converter", label_key="Add a Level Converter", command_type="part.power",
        payload=between, scope="design")


def _level_fix(doc: PerfDocument, lookup: FootprintLookup, ref: str) -> QuickFix | None:
    """A part that gives more than a 3.3 V controller takes, on 3.3 V itself where it runs on that,
    and otherwise with that one signal brought down by two resistors."""
    high = next((one for one in too_high(doc, lookup) if one.pin.component_ref == ref), None)
    if high is None:
        return None
    if (moved := _on_3v3_fix(doc, lookup, ref)) is not None:
        return moved
    names = {net.name.strip().upper() for net in doc.nets}
    called = f"{ref}_{high.pin_name}_5V"
    halves = divided(
        doc, lookup, high.pin, called if called.upper() not in names else next_net_name(doc),
        high.chip.component_ref, SupplyWiring(high.net.name, high.net.net_class, (), high.net.id))
    if halves is None:
        return None
    return QuickFix(
        id="divide-signal", label_key="Add Two Resistors", command_type="part.power",
        payload=PowerPartPayload(ref=ref, wirings=halves[1], signals_of=high.chip.component_ref,
                                 parts=halves[0], leaving=(high.pin,)),
        scope="design")


def _supply_turned(doc: PerfDocument, lookup: FootprintLookup, ref: str) -> tuple[str, str] | None:
    """A part's supply pin that is on ground and its ground pin that is on a supply, where there is
    one of each."""
    part = next((one for one in circuit_parts(doc) if one.ref == ref), None)
    footprint = None if part is None else lookup(part.footprint_id)
    if part is None or footprint is None:
        return None
    on = {node.pin: net.net_class for net in doc.nets for node in net.nodes if node.component_ref == ref}
    ends = [[pin.number for pin in footprint.pins if supply_kind(pin_name_of(part, pin)) == kind and on.get(pin.number) == wrong]
            for kind, wrong in (("positive", "ground"), ("ground", "power"))]
    return (ends[0][0], ends[1][0]) if len(ends[0]) == len(ends[1]) == 1 else None


def suggest_quick_fixes(
    doc: PerfDocument,
    lookup: FootprintLookup,
    *,
    group: str,
    rule: str,
    component_ids: Sequence[str] = (),
    conductor_ids: Sequence[str] = (),
    refs: Sequence[str] = (),
    net_id: str | None = None,
) -> tuple[QuickFix, ...]:
    """Return all safe, single-undo quick fixes applicable to one finding."""
    fixes: list[QuickFix] = []

    if group == "drc":
        if rule in ("solder-trace-too-long", "pad-lifting-risk", "solder-gap-needs-spine"):
            fix = _reinforce_traces_fix(doc, conductor_ids)
            if fix is not None:
                fixes.append(fix)
        elif rule in ("conductor-crossing", "wire-over-joint"):
            fix = _insulate_wires_fix(doc, conductor_ids)
            if fix is not None:
                fixes.append(fix)
        elif rule == "current-capacity":
            spine = _reinforce_traces_fix(doc, conductor_ids)
            if spine is not None:
                fixes.append(spine)
            gauge = _wire_gauge_fix(doc, conductor_ids, fit_hole=False)
            if gauge is not None:
                fixes.append(gauge)
        elif rule == "wire-too-thick-for-hole":
            fix = _wire_gauge_fix(doc, conductor_ids, fit_hole=True)
            if fix is not None:
                fixes.append(fix)
        elif rule == "terminal-entry-faces-in":
            fix = _rotate_terminal_outward_fix(doc, lookup, component_ids)
            if fix is not None:
                fixes.append(fix)

    elif group == "lvs":
        if rule == "floating-conductor" and conductor_ids:
            fixes.append(
                QuickFix(
                    id="delete-floating-copper",
                    label_key="Delete Floating Copper",
                    command_type="conductor.deleteMany",
                    payload=DeleteConductorsPayload(
                        ids=tuple(conductor_ids),
                        label=f"Delete {len(conductor_ids)} floating conductor"
                        if len(conductor_ids) == 1
                        else f"Delete {len(conductor_ids)} floating conductors",
                    ),
                )
            )

    elif group == "erc":
        if rule in ("single-pin-net", "leg-open") and (joined := loose_ends_joined(doc, lookup)) is not None and (
                joined.wirings[0].net_id == net_id if rule == "single-pin-net" else joined.ref in refs):
            fixes.append(QuickFix(
                id="join-loose-ends", label_key="Join the Two Loose Ends", command_type="part.power", payload=joined, scope="design"))
        if rule == "single-pin-net" and net_id is not None:
            # Taking the wire off a supply's only pin leaves that pin with no supply, and no better off.
            if any(net.id == net_id and net.net_class == "signal" and not _holds_a_supply(doc, lookup, net) for net in doc.nets):
                fixes.append(
                    QuickFix(
                        id="delete-single-pin-net",
                        label_key="Delete Single-Pin Net",
                        command_type="net.delete",
                        payload=DeleteNetPayload(id=net_id),
                        scope="design",
                    )
                )
        elif rule == "nc-pin-connected" and net_id is not None and refs:
            net = next((n for n in doc.nets if n.id == net_id), None)
            if net is not None:
                by_ref = {p.ref: p for p in circuit_parts(doc)}
                nc_nodes: list[NetNode] = []
                for ref in refs:
                    part = by_ref.get(ref)
                    if part is None:
                        continue
                    fp = lookup(part.footprint_id)
                    if fp is None:
                        continue
                    fp_pins = {p.number: p for p in fp.pins}
                    for node in net.nodes:
                        if node.component_ref != ref:
                            continue
                        fp_pin = fp_pins.get(node.pin)
                        if fp_pin is None:
                            continue
                        pin_name = pin_name_of(part, fp_pin)
                        if pin_name and pin_name.strip().upper() == "NC":
                            nc_nodes.append(node)
                if nc_nodes:
                    fixes.append(
                        QuickFix(
                            id="disconnect-nc-pin",
                            label_key="Disconnect NC Pin",
                            command_type="net.disconnect",
                            payload=DisconnectPinsPayload(
                                id=net_id,
                                nodes=tuple(nc_nodes),
                                label="Disconnect NC pin",
                            ),
                            scope="design",
                        )
                    )
        elif rule == "led-no-resistor":
            fix = _led_resistor_fix(doc, lookup, refs)
            if fix is not None:
                fixes.append(fix)
        elif rule == "no-pull-up" and refs:
            fix = _pull_up_fix(doc, lookup, refs[0])
            if fix is not None:
                fixes.append(fix)
        elif rule == "coil-no-diode" and refs and any(
                leg.kind == "leg" and _is_diode(doc, leg.ref) and the_missing_wire(doc, lookup, leg.ref) for leg in open_legs(doc, lookup)):
            pass  # It has its diode, with one end off: that is said of the diode, and mended there.
        elif rule == "coil-no-diode" and refs:
            com = com_to_the_supply(doc, lookup, refs[0])
            fix = _diode_fix(doc, lookup, refs[0]) if com is None else QuickFix(
                id="join-com", label_key="Join COM to the Supply", command_type="part.power", payload=com, scope="design")
            if fix is not None:
                fixes.append(fix)
        elif rule == "i2c-same-address":
            fix = _address_fix(doc, lookup, refs)
            if fix is not None:
                fixes.append(fix)
        elif rule == "signal-too-high" and refs:
            fix = _level_fix(doc, lookup, refs[0])
            if fix is not None:
                fixes.append(fix)
        elif rule == "i2c-too-high" and refs:
            fix = _bus_fix(doc, lookup, refs[0])
            if fix is not None:
                fixes.append(fix)
        elif rule == "gate-too-low" and refs:
            fix = _logic_level_fix(doc, refs[0])
            if fix is not None:
                fixes.append(fix)
        elif rule == "transistor-wrong-kind" and refs:
            fix = _counterpart_fix(doc, refs[0])
            if fix is not None:
                fixes.append(fix)
        elif rule == "stays-on" and refs:
            driver = by_a_small_npn(doc, lookup, refs[0])
            if driver is not None:
                fixes.append(QuickFix(id="add-driver", label_key="Add a Driver Transistor", command_type="part.power",
                                      payload=driver, scope="design"))
        elif rule == "leg-open" and refs:
            wire = the_missing_wire(doc, lookup, refs[0])
            if wire is not None and not fixes:
                down = wire.wirings[0].net_class == "ground"
                fixes.append(QuickFix(
                    id="leg-to-ground" if down else "leg-to-supply" if wire.wirings[0].net_class == "power" else "leg-to-coil",
                    label_key="Join It to Ground" if down else (
                        "Join It to the Supply" if wire.wirings[0].net_class == "power" else "Join It across the Coil"),
                    command_type="part.power", payload=wire, scope="design"))
        elif rule in ("sensor-no-divider", "crystal-no-capacitors", "regulator-no-capacitor") and refs:
            missing = the_missing_part(doc, lookup, refs[0])
            if missing is not None:
                two, one = len(missing.parts) > 1, rule == "regulator-no-capacitor"
                fixes.append(QuickFix(
                    id="add-capacitors" if two else "add-capacitor" if one else "add-divider",
                    label_key="Add Two Capacitors" if two else "Add a Capacitor" if one else "Add a Resistor",
                    command_type="part.power", payload=missing, scope="design"))
        elif rule == "regulator-legs" and refs:
            turned = next((one for one in half_wired(doc, lookup) if one.ref == refs[0] and one.kind == "swapped"), None)
            if turned is not None and turned.other is not None:
                fixes.append(QuickFix(
                    id="swap-leads", label_key="Swap Its Two Leads", command_type="net.swapPins",
                    payload=SwapPinsPayload(ref=turned.ref, pin_a=turned.node.pin, pin_b=turned.other.pin), scope="design"))
        elif rule == "only-pulls-down" and len(refs) > 1:
            moved = to_the_supply(doc, lookup, refs[0], refs[1])
            if moved is not None:
                fixes.append(QuickFix(
                    id="add-pull-up" if moved.parts else "to-the-supply",
                    label_key="Add a Pull-up Resistor" if moved.parts else "Move It to the Supply",
                    command_type="part.power", payload=moved, scope="design"))
        elif rule in ("load-on-pin", "base-no-resistor", "pin-only-reads", "pin-floats", "pin-reads-no-volts",
                      "pin-on-flash", "pin-at-start") and refs:
            fix = _pin_fix(doc, lookup, rule, refs[0])
            if fix is not None:
                fixes.append(fix)
        elif rule == "supply-on-wrong-net" and refs and (ends := _supply_turned(doc, lookup, refs[0])) is not None:
            fixes.append(QuickFix(
                id="swap-leads", label_key="Swap Its Two Leads", command_type="net.swapPins",
                payload=SwapPinsPayload(ref=refs[0], pin_a=ends[0], pin_b=ends[1]), scope="design"))
        elif rule in ("transistor-reversed", "wires-not-crossed", "supply-on-wrong-net") and refs:
            mixed = next((one for one in mixups(doc, lookup) if one.ref == refs[0] and one.swaps and one.kind != "light"
                          and (one.kind == "fed") == (rule == "supply-on-wrong-net")
                          # A ground on the supply is told of the part alone: turning two others is no answer to it.
                          and (one.kind != "fed" or one.controller in refs)), None)
            if mixed is not None:
                fixes.append(QuickFix(
                    id="swap-leads", label_key="Swap Its Two Leads", command_type="net.swapPins",
                    payload=SwapPinsPayload(ref=mixed.ref, pin_a=mixed.nodes[0].pin, pin_b=mixed.nodes[1].pin), scope="design"))
        elif rule in ("outputs-joined", "supplies-joined", "pin-on-supply", "too-high-for-pin", "led-too-bright", "led-too-dim",
                      "grounds-apart") and refs:
            fix = _clash_fix(doc, lookup, rule, refs, net_id)
            if fix is not None:
                fixes.append(fix)
        elif rule in ("supply-too-high", "supply-too-low") and refs:
            fix = _supply_fix(doc, lookup, refs[0])
            if fix is not None:
                fixes.append(fix)
        elif rule == "signal-too-high-for-part" and refs:
            fix = _lowered_fix(doc, lookup, refs[0])
            if fix is not None:
                fixes.append(fix)
        elif rule == "i2c-pins" and len(refs) == 2:
            fix = _swap_i2c_fix(doc, lookup, *refs)
            if fix is not None:
                fixes.append(fix)
        elif rule == "no-power-entry":
            # One that is there with a lead off is joined, and not doubled.
            sources = [leg.ref for leg in open_legs(doc, lookup) if leg.kind == "leg" and leg.name in ("+", "-")
                       and _is_source(doc, leg.ref)]
            entry = power_entry(doc, lookup, net_id) if not sources else None
            if entry is not None:
                fixes.append(QuickFix(
                    id="bring-power-in",
                    label_key="Bring the Power In",
                    command_type="snippet.insert",
                    payload=entry,
                    scope="design",
                ))
        elif rule == "pin-holds-it-off" and refs:
            choice = next(iter(power_choices(doc, lookup, refs[0])), None)
            if choice is not None:
                fixes.append(QuickFix(
                    id="switch-it-on",
                    label_key="Switch It On",
                    command_type="part.power",
                    payload=choice.payload,
                    scope="design",
                ))
        elif rule == "supply-unconnected" and refs:
            # The likeliest of what suits the part; the undo step says which it was.
            choice = next(iter(power_choices(doc, lookup, refs[0])), None)
            if choice is not None:
                fixes.append(
                    QuickFix(
                        id="connect-power",
                        label_key="Connect Its Power",
                        command_type="part.power",
                        payload=choice.payload,
                        scope="design",
                    )
                )
            elif (brought := motor_entry(doc, lookup, refs[0])) is not None:
                fixes.append(QuickFix(
                    id="bring-power-in",
                    label_key="Bring the Power In",
                    command_type="snippet.insert",
                    payload=brought,
                    scope="design",
                ))
        elif rule == "polarity-reversed" and refs:
            ref = refs[0]
            part = next((p for p in circuit_parts(doc) if p.ref == ref), None)
            if part is not None:
                fp = lookup(part.footprint_id)
                named = {} if fp is None else {
                    (pin_name_of(part, pin) or "").strip().upper(): pin.number for pin in fp.pins}
                ends = next(((named[a], named[b]) for a, b in (("+", "-"), ("A", "K")) if a in named and b in named), None)
                if ends is None and fp is not None and len(fp.pins) == 2:
                    ends = (fp.pins[0].number, fp.pins[1].number)
                if ends is not None:
                    pin_a, pin_b = ends
                    fixes.append(
                        QuickFix(
                            id="flip-polarity",
                            label_key="Flip Polarity",
                            command_type="net.swapPins",
                            payload=SwapPinsPayload(ref=ref, pin_a=pin_a, pin_b=pin_b),
                            scope="design",
                        )
                    )
        elif rule == "part-unconnected" and refs:
            # An LED, a button, a knob: all of its wires at once, to the first pin that is free.
            whole = next((one for one in signal_choices(doc, lookup, refs[0]) if one.whole), None)
            if whole is not None:
                fixes.append(
                    QuickFix(
                        id="connect-to-pin",
                        label_key="Connect It to a Free Pin",
                        command_type="part.power",
                        payload=whole.payload,
                        scope="design",
                    )
                )
            ref = refs[0]
            comp = next((c for c in doc.components if c.ref == ref), None)
            if comp is not None:
                if not comp.locked:
                    fixes.append(
                        QuickFix(
                            id="remove-unconnected-part",
                            label_key="Remove Unconnected Part",
                            command_type="component.delete",
                            payload=DeleteComponentPayload(id=comp.id),
                            scope="board",
                        )
                    )
            else:
                design_part = next((p for p in doc.parts if p.ref == ref), None)
                if design_part is not None:
                    fixes.append(
                        QuickFix(
                            id="remove-unconnected-part",
                            label_key="Remove Unconnected Part",
                            command_type="part.delete",
                            payload=DeletePartPayload(id=design_part.id),
                            scope="design",
                        )
                    )

    return tuple(fixes)
