"""What puts right a fault the simulation found, in one step.

The circuit check has a one-step answer to many of the same mistakes (:mod:`.quickfix`). A fault that
shows while the circuit runs is matched with what that check says of the same part, and has its
answer; so there is one place that knows how to put a mistake right, and what is not found
there has none here.
"""

from __future__ import annotations

from collections.abc import Sequence

from .connectivity import FootprintLookup
from .erc import run_erc
from .model import PerfDocument
from .quickfix import QuickFix, suggest_quick_fixes
from .simulation import SimFinding

_TURNED = ("polarity-reversed",)
_LEGS = ("transistor-reversed", "transistor-wrong-kind")

#: The faults of a leg that is joined to nothing. The wire to it may still be there, with its
#: other end on a net by itself, and then the two belong together.
_OPEN = frozenset({"leg-open", "led-open", "pot-end-open", "power-pin-open", "floating-input", "battery-open"})

#: What the circuit check calls each of the faults that show while a circuit runs, the likeliest first.
RULES: dict[str, tuple[str, ...]] = {
    "led-over-current": ("led-no-resistor", "led-too-bright"),
    "led-too-little": ("led-too-dim",),
    "led-backwards": _TURNED, "led-reversed": _TURNED, "supply-reversed": _TURNED, "capacitor-reversed": _TURNED,
    "battery-backwards": _TURNED, "diode-backwards": _TURNED, "coil-diode-backwards": _TURNED,
    "zener-backwards": _TURNED,
    # What lets its input past it, where that is why it does not come down.
    "regulator-set-high": _TURNED,
    "base-over-current": ("base-no-resistor",),
    "output-needs-pull-up": ("only-pulls-down", "no-pull-up"),
    "stays-on": ("stays-on",),
    "regulator-legs": ("regulator-legs",), "regulator-backwards": ("regulator-legs",),
    "rail-unfed": ("no-power-entry",),
    "supply-on-wrong-pin": ("supply-on-wrong-net",), "ground-on-wrong-pin": ("supply-on-wrong-net",),
    "control-on-load": _LEGS, "control-on-ground": _LEGS, "transistor-backwards": _LEGS, "mosfet-backwards": _LEGS,
    "pnp-for-npn": ("transistor-wrong-kind",), "pmos-for-nmos": ("transistor-wrong-kind",),
    "leg-open": ("leg-open",), "led-open": ("leg-open",), "pot-end-open": ("leg-open",),
    "power-pin-open": ("supply-unconnected", "leg-open"), "battery-open": ("leg-open",),
    "breakdown": ("coil-no-diode",),
    "pin-overload": ("load-on-pin", "led-no-resistor"),
    "gate-too-low": ("gate-too-low",),
    "i2c-no-power": ("supply-unconnected", "leg-open"), "spi-no-power": ("supply-unconnected", "leg-open"),
    "i2c-crossed": ("i2c-pins",), "i2c-same-address": ("i2c-same-address",),
    "grounds-apart": ("grounds-apart",),
    "pin-overvoltage": ("signal-too-high", "too-high-for-pin", "i2c-too-high"),
    "over-voltage": ("supply-too-high",),
    "coil-undervoltage": ("supply-too-low",), "display-starved": ("supply-too-low",),
    "serial-not-crossed": ("wires-not-crossed",),
    "output-driven": ("outputs-joined",),
}


def fixes_for(
    doc: PerfDocument, lookup: FootprintLookup, findings: Sequence[SimFinding]
) -> list[QuickFix | None]:
    """For each of ``findings``, the one step that puts it right, or None."""
    if not any(finding.code in RULES.keys() | _OPEN for finding in findings):
        return [None] * len(findings)
    checked = run_erc(doc, lookup)
    # A battery with a lead off is what the rail wants, and no second one beside it.
    has_battery = any(finding.code == "battery-open" for finding in findings)
    names = {net.id: net.name for net in doc.nets}
    loose = next((
        fix for one in checked if one.rule == "single-pin-net" and one.net_ids
        for fix in suggest_quick_fixes(doc, lookup, group="erc", rule=one.rule, refs=one.refs, net_id=one.net_ids[0])
        if fix.id == "join-loose-ends"), None) if any(finding.code in _OPEN for finding in findings) else None
    found: list[QuickFix | None] = []
    for finding in findings:
        fix = loose if loose is not None and finding.code in _OPEN and loose.payload.ref == finding.ref else None
        for rule in () if has_battery and finding.code == "rail-unfed" else RULES.get(finding.code, ()):
            for one in checked:
                about = finding.ref in one.refs if finding.ref else finding.pin in [
                    names[net_id] for net_id in one.net_ids if net_id in names]
                if fix is None and one.rule == rule and about:
                    fix = next(iter(suggest_quick_fixes(
                        doc, lookup, group="erc", rule=rule, refs=one.refs,
                        net_id=one.net_ids[0] if one.net_ids else None)), None)
        found.append(fix)
    return found


__all__ = ["RULES", "fixes_for"]
