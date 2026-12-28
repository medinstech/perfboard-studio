"""A ready circuit put in a design that has a controller: on its supply and its ground
(``powerup.fed``), and its sensors, displays and switches on pins of it that are free.

One step to do and one to undo, like the circuit itself. What goes where is asked of the same
functions that offer it for a part put in by hand (``signalpin.signal_choices``,
``powerup.bus_choices``), on a copy of the design; nothing here knows a pin. With two controllers
nobody has said which one it is for, and the wires are left to whoever has.

Sits on ``powerup`` and ``signalpin``, and on ``command`` for the copy."""

from __future__ import annotations

from collections.abc import Container, Iterable
from dataclasses import replace

from .catalog import catalog_part, catalog_part_of, free_reference
from .command import CommandBus, CommandContext
from .commands import (
    AddNetPayload,
    AddPartPayload,
    ConnectPinsPayload,
    InsertSnippetPayload,
    UpdateNetPayload,
    create_document_id_generator,
    create_standard_registry,
)
from .connectivity import FootprintLookup
from .leadwiring import GIVERS
from .model import PerfDocument
from .powerup import bus_choices, could_be_3v3, fed, level_converter, power_choices
from .signalpin import signal_choices, unjoined, waiting
from .system import circuit_parts

#: The controllers offered to what waits for one, the usual one first.
CONTROLLERS = ("arduino-nano", "esp32-devkit-v1", "esp32-devkitc", "raspberry-pi-pico", "blue-pill")


def joined(doc: PerfDocument, lookup: FootprintLookup, block: InsertSnippetPayload) -> InsertSnippetPayload:
    """``block`` with the wires to the one controller there is, and what those take."""
    block = fed(doc, lookup, block)
    controllers = [part for part in circuit_parts(doc)
                   if (known := catalog_part_of(part.footprint_id, part.value)) is not None and known.id in GIVERS]
    if len(controllers) != 1:
        return block
    copy = CommandBus(doc, create_standard_registry(), CommandContext(create_document_id_generator(doc)))
    if not copy.dispatch("snippet.insert", block).ok:
        return block
    # A knob the block leaves bare goes across whatever this controller's pins read up to.
    wired = {node.component_ref for net in block.new_nets for node in net.nodes} | {
        node.component_ref for net in block.connect_existing for node in net.nodes}
    refs = [part.ref for part in block.parts]
    _wire(copy, lookup, refs, set(refs) - wired)
    return _made(doc, copy.document, block)


def with_controller(doc: PerfDocument, lookup: FootprintLookup, id_: str) -> InsertSnippetPayload | None:
    """The controller called ``id_`` in the catalogue put in a design that has none, on its supply
    and its ground and with every part that waits for one on its pins. None where nothing waits, or
    where one of them could not be joined to this one."""
    part, refs = catalog_part(id_), waiting(doc, lookup)
    if part is None or not refs:
        return None
    ref = free_reference(doc, part.ref_prefix, unwired=True)
    added = AddPartPayload(ref=ref, footprint_id=part.footprint_id, value=part.placed_value, pin_names=part.pin_names,
                           symbol=part.symbol, pin_roles=part.pin_roles)
    copy = CommandBus(doc, create_standard_registry(), CommandContext(create_document_id_generator(doc)))
    if not copy.dispatch("part.add", added).ok:
        return None
    if GIVERS[part.id].volts != "+5V":
        for net in doc.nets:
            if could_be_3v3(doc, lookup, net):
                # Refused where there is a net of that name already, and then it stays as it is.
                copy.dispatch("net.update", UpdateNetPayload(id=net.id, name="3V3"))
    for one in (ref, *refs):
        while powers := power_choices(copy.document, lookup, one):
            if not copy.dispatch("part.power", powers[0].payload).ok:
                return None
    _wire(copy, lookup, refs, refs)
    # A knob for which no analog input was left is on no wire at all.
    wired = {node.component_ref for net in copy.document.nets if len(net.nodes) > 1 for node in net.nodes}
    if unjoined(copy.document, lookup) or not wired.issuperset(refs):
        return None
    return _made(doc, copy.document, InsertSnippetPayload(name=part.name, parts=()))


def with_block(doc: PerfDocument, lookup: FootprintLookup, block: InsertSnippetPayload, id_: str) -> InsertSnippetPayload | None:
    """``block`` and the controller called ``id_`` in one step, wired to each other. None where the
    two could not be joined, or where the design has a controller for the block already."""
    block = joined(doc, lookup, block)
    copy = CommandBus(doc, create_standard_registry(), CommandContext(create_document_id_generator(doc)))
    if not copy.dispatch("snippet.insert", block).ok or not set(waiting(copy.document, lookup)) & {p.ref for p in block.parts}:
        return None
    controller = with_controller(copy.document, lookup, id_)
    if controller is None or not copy.dispatch("snippet.insert", controller).ok:
        return None
    return _made(doc, copy.document, block)


def with_each_controller(
    doc: PerfDocument, lookup: FootprintLookup, block: InsertSnippetPayload
) -> tuple[tuple[str, InsertSnippetPayload], ...]:
    """The controllers ``block`` can come with, each with the one step that adds both."""
    return tuple((id_, both) for id_ in CONTROLLERS if (both := with_block(doc, lookup, block, id_)) is not None)


def _wire(copy: CommandBus, lookup: FootprintLookup, refs: Iterable[str], whole: Container[str] = ()) -> None:
    """``refs`` on the pins that serve them. A plain part is somebody's to wire, but for those in ``whole``."""
    for ref in refs:
        for one in signal_choices(copy.document, lookup, ref)[:1]:
            if not one.whole or ref in whole:
                copy.dispatch("part.power", one.payload)
        for bus in bus_choices(copy.document, lookup, ref)[:1]:
            copy.dispatch("part.power", bus.payload)
    for ref in refs:
        # A display of 5 V holds the bus up to that, which a 3.3 V controller is not to have on its pins.
        if (between := level_converter(copy.document, lookup, ref)) is not None:
            copy.dispatch("part.power", between)


def _made(before: PerfDocument, after: PerfDocument, block: InsertSnippetPayload) -> InsertSnippetPayload:
    """The one step from ``before`` to ``after``, which adds parts and wires and takes nothing."""
    there = {part.id for part in circuit_parts(before)}
    nets = {net.id: net for net in before.nets}
    new, more = [], []
    for net in after.nets:
        was = nets.get(net.id)
        if was is None:
            new.append(AddNetPayload(
                name=net.name, net_class=net.net_class, nodes=net.nodes, current_a=net.current_a, voltage_v=net.voltage_v))
        elif added := tuple(node for node in net.nodes if node not in was.nodes):
            more.append(ConnectPinsPayload(id=net.id, nodes=added, rename=None if net.name == was.name else net.name))
    return replace(
        block, new_nets=tuple(new), connect_existing=tuple(more),
        parts=tuple(AddPartPayload(
            ref=part.ref, footprint_id=part.footprint_id, value=part.value, pin_names=part.pin_names,
            symbol=part.symbol, note=part.note, pin_roles=part.pin_roles)
            for part in after.parts if part.id not in there))


__all__ = ["CONTROLLERS", "joined", "with_block", "with_controller", "with_each_controller"]
