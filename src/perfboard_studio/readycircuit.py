"""A ready circuit put in a design that has a controller: on its supply and its ground
(``powerup.fed``), and its sensors, displays and switches on pins of it that are free.

One step to do and one to undo, like the circuit itself. What goes where is asked of the same
functions that offer it for a part put in by hand (``signalpin.signal_choices``,
``powerup.bus_choices``), on a copy of the design; nothing here knows a pin. With two controllers
nobody has said which one it is for, and the wires are left to whoever has.

Sits on ``powerup`` and ``signalpin``, and on ``command`` for the copy."""

from __future__ import annotations

from dataclasses import replace

from .catalog import catalog_part_of
from .command import CommandBus, CommandContext
from .commands import (
    AddNetPayload,
    AddPartPayload,
    ConnectPinsPayload,
    InsertSnippetPayload,
    create_document_id_generator,
    create_standard_registry,
)
from .connectivity import FootprintLookup
from .leadwiring import GIVERS
from .model import PerfDocument
from .powerup import bus_choices, fed
from .signalpin import signal_choices
from .system import circuit_parts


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
    for part in block.parts:
        for one in signal_choices(copy.document, lookup, part.ref)[:1]:
            if not one.whole:
                copy.dispatch("part.power", one.payload)
        for bus in bus_choices(copy.document, lookup, part.ref)[:1]:
            copy.dispatch("part.power", bus.payload)
    return _made(doc, copy.document, block)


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
            more.append(ConnectPinsPayload(id=net.id, nodes=added))
    return replace(
        block, new_nets=tuple(new), connect_existing=tuple(more),
        parts=tuple(AddPartPayload(
            ref=part.ref, footprint_id=part.footprint_id, value=part.value, pin_names=part.pin_names,
            symbol=part.symbol, note=part.note, pin_roles=part.pin_roles)
            for part in after.parts if part.id not in there))


__all__ = ["joined"]
