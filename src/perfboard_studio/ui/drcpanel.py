"""DRC / LVS / ERC findings panel mixin for :class:`MainWindow`."""

from __future__ import annotations

from collections.abc import Sequence
from html import escape
from typing import TYPE_CHECKING, Any, cast

from PySide6.QtGui import QColor
from PySide6.QtWidgets import QAbstractItemView, QPushButton, QTreeWidgetItem

from perfboard_studio.autoroute import (
    AutoroutePlan,
    FaceNote,
    ReroutePlan,
    face_notes,
    nets_off_their_face,
)
from perfboard_studio.command import HistoryEntry
from perfboard_studio.drc import DrcViolation
from perfboard_studio.erc import SEVERITY as ERC_SEVERITY
from perfboard_studio.erc import ErcFinding
from perfboard_studio.geometry import (
    all_pin_holes,
    format_hole,
    hole_key,
    is_inside_board,
    pin_hole,
)
from perfboard_studio.guide import is_bench_check
from perfboard_studio.lvs import LvsIssue, LvsResult
from perfboard_studio.model import HoleCoord, NetId, PerfDocument, has_component_side_copper
from perfboard_studio.quickfix import QuickFix, suggest_quick_fixes
from perfboard_studio.ratsnest import summarize
from perfboard_studio.stripboard import is_stripboard

from . import theme
from .advice import advice
from .engine_text import finding_text, names_in, say, say_finding
from .i18n import t
from .problems import finding_tip

if TYPE_CHECKING:
    from .main import MainWindow

    _DrcHost = MainWindow
else:
    _DrcHost = object


def _m() -> Any:
    from . import main as _main

    return _main


class DrcPanelMixin:
    """Findings tree (ERC, LVS, DRC, face/wiring notes) and inline Quick Fix bar."""

    _schematic_ref: str | None = None

    if TYPE_CHECKING:
        def __getattr__(self, name: str) -> Any: ...

    #: opposed to merely incomplete. An unrouted net is work left to do; a short is a
    #: board that will not work, and the two should not be the same colour.
    #: A part still in the design is work left to do as well: in red, it greeted every
    #: circuit with an alarm under the Circuit step, before anything could be placed.
    _LVS_WRONG = frozenset({"open", "short", "unknown-footprint"})

    def _work_left(self) -> frozenset[str]:
        """``work_left`` for the board in the window as it stands. What it names is shown
        in the colour the status bar gives the connections left to route, whatever colour
        it would be otherwise: amber said "look at this" about a board that merely was not
        finished yet, beside the same count dimmed on the bar below it."""
        return cast(
            frozenset[str],
            _m().work_left(
                wiring=summarize(self._last_ratsnest).links > 0,
                stripboard=is_stripboard(self.bus.document.board),
            ),
        )

    def _refresh_drc_panel(self, violations: tuple[DrcViolation, ...], lvs: LvsResult) -> None:
        """Rebuild the findings, keeping the reader's place.

        This ran ``clear()`` and built the whole tree again on EVERY command, which threw
        away the expanded groups and the selected row each time -- so working through a
        rule meant re-expanding it after every edit, which is to say after every attempt
        to fix what the rule was complaining about.
        """
        tree = self.drc_tree
        expanded = self._expanded_drc_keys()
        needle = _m()._folded(self.drc_filter.text().strip()) if hasattr(self, "drc_filter") else ""
        tree.clear()

        self._add_erc_findings(needle, expanded)
        self._add_lvs_findings(lvs, needle, expanded)
        self._add_not_wired(needle)
        self._add_face_notes(needle)
        self._add_wiring_notes(needle, expanded)

        # The pins nothing is wired to yet, while there are connections left to route, are
        # the next step rather than anything wrong: the status bar and the step bar leave
        # them out of their counts, so here they are said, coloured and _m().counted as LVS's
        # unwired nets are -- not "28 violation(s)" in amber under a bar reading "0 warn".
        left = self._work_left()
        to_do = left & _m().UNWIRED_RULES
        unwired = sum(1 for v in violations if v.rule in to_do)
        bench = sum(1 for v in violations if is_bench_check(v))
        #: Rules every finding of which the guide checks at the bench: their own group.
        at_the_bench = _m()._rules_at_the_bench(violations)
        drc_count = _m().counted(
            len(violations) - unwired - bench, t("{count} problem"), t("{count} problems")
        )
        if unwired:
            drc_count += " · " + _m().counted(
                unwired, t("{count} pin not wired yet"), t("{count} pins not wired yet")
            )
        if bench:
            drc_count += " · " + t("{count} to check at the bench").format(count=bench)
        drc_root = QTreeWidgetItem([t("Board check (DRC)"), drc_count])
        drc_root.setData(0, _m().ROLE_FINDING_KEY, "DRC")
        tree.addTopLevelItem(drc_root)

        def rule_title(rule: str, severity: str) -> str:
            if rule in to_do:  # ``pin-not-connected``, the one rule in _m().UNWIRED_RULES
                return t("Pin not wired yet")
            if rule in at_the_bench:
                return t("To check at the bench")
            return f"{_m()._rule_title(rule)} ({_m()._severity_word(severity)})"

        by_rule: dict[str, list[DrcViolation]] = {}
        for v in violations:
            haystack = _m()._folded(
                f"{v.rule} {_m()._rule_title(v.rule)} {rule_title(v.rule, v.severity)} {v.severity} "
                f"{_m()._severity_word(v.severity)} {self._finding_text(v.message, v.conductor_ids)}"
            )
            if needle and needle not in haystack:
                continue
            by_rule.setdefault(v.rule, []).append(v)
        # What is wrong first, then the checks at the bench, then the work left to do.
        quiet = to_do | at_the_bench
        for rule in sorted(by_rule, key=lambda rule: (rule in to_do, rule in at_the_bench, rule)):
            items = by_rule[rule]
            severity = items[0].severity
            rule_item = QTreeWidgetItem([rule_title(rule, severity), f"{len(items)}"])
            # The id stays one hover away: it is what the documentation and the MCP
            # server call the rule, and what somebody searching for it will type.
            rule_item.setToolTip(0, rule)
            self._explain_group(rule_item, advice("drc", rule))
            if rule in at_the_bench:
                # A check the guide makes at the bench, in its own group with the same go-to
                # and menu -- listed, never hidden, just not among what is wrong.
                rule_item.setToolTip(
                    1,
                    t("Not wrong: the build guide turns each of these into a check to make "
                      "with a meter or by eye."),
                )
            # The colour the status bar already uses for the same count, so a warning
            # reads the same whether it is a number on the bar or a row in this tree.
            colour = theme.colour("danger" if severity == "error" else "warning")
            rule_item.setForeground(0, QColor(theme.colour("secondary") if rule in quiet else colour))
            rule_item.setData(0, _m().ROLE_FINDING_KEY, f"drc:{rule}")
            drc_root.addChild(rule_item)
            self._add_drc_findings(rule_item, rule, items, expanded)
            rule_item.setExpanded(f"drc:{rule}" in expanded)
        drc_root.setExpanded("DRC" in expanded or not expanded)
        self._say_finding(tree.currentItem())

    def _add_lvs_findings(self, lvs: LvsResult, needle: str, expanded: set[str]) -> None:
        """Whether the board is the circuit, as the tree's second group, under the circuit's
        own: a board in pieces or shorted will not work whatever else is right, and this
        group sat last, under every proximity warning DRC had (Sinan's dev4 walk)."""
        tree = self.drc_tree
        left = self._work_left()
        s = lvs.summary
        lvs_root = QTreeWidgetItem(
            [
                t("Matches circuit (LVS)"),
                t("{matched} of {total} nets match · {opens} broken · {shorts} shorted").format(
                    matched=s.matched_nets,
                    total=s.schematic_nets,
                    opens=s.opens,
                    shorts=s.shorts,
                ),
            ]
        )
        lvs_root.setData(0, _m().ROLE_FINDING_KEY, "LVS")
        tree.addTopLevelItem(lvs_root)
        by_kind: dict[str, list[LvsIssue]] = {}
        for iss in lvs.issues:
            if needle and needle not in _m()._folded(
                f"{iss.kind} {_m()._lvs_title(iss.kind)} "
                f"{self._finding_text(iss.message, iss.conductor_ids)}"
            ):
                continue
            by_kind.setdefault(iss.kind, []).append(iss)
        # What is wrong first -- broken, shorted, a package nobody knows, stray copper --
        # then what is only left to do.
        for kind in sorted(
            by_kind,
            key=lambda kind: (kind in left, kind not in self._LVS_WRONG, kind),
        ):
            kind_issues = by_kind[kind]
            kind_item = QTreeWidgetItem([_m()._lvs_title(kind), f"{len(kind_issues)}"])
            kind_item.setToolTip(0, kind)
            self._explain_group(kind_item, advice("lvs", kind))
            colour = theme.colour("danger" if kind in self._LVS_WRONG else "warning")
            kind_item.setForeground(0, QColor(theme.colour("secondary") if kind in left else colour))
            kind_item.setData(0, _m().ROLE_FINDING_KEY, f"lvs:{kind}")
            lvs_root.addChild(kind_item)
            for iss in kind_issues:
                said = self._finding_text(iss.message, iss.conductor_ids)
                leaf = QTreeWidgetItem(["", said])
                self._explain(leaf, said, advice("lvs", iss.kind))
                issue_refs = {p.component_ref for p in iss.pins}
                issue_component_ids = tuple(c.id for c in self.bus.document.components if c.ref in issue_refs)
                leaf.setData(0, _m().ROLE_COMPONENT_IDS, issue_component_ids)
                # Where it is, as a DRC finding says: a click frames it and the copper or
                # the parts are selected. An LVS row used to select its parts and stay
                # where the view was, and a stray island -- no part -- did nothing at all.
                leaf.setData(0, _m().ROLE_HOLES, self._lvs_holes(iss))
                leaf.setData(0, _m().ROLE_CONDUCTOR_IDS, iss.conductor_ids)
                kind_item.addChild(leaf)
            kind_item.setExpanded(f"lvs:{kind}" in expanded)
        # Open on its own whenever the board is not the circuit, as the circuit's group is
        # with an error in it: this is the group that says the board will not work.
        wrong = any(kind in self._LVS_WRONG and kind not in left for kind in by_kind)
        lvs_root.setExpanded("LVS" in expanded or not expanded or wrong)

    def _lvs_holes(self, issue: LvsIssue) -> tuple[HoleCoord, ...]:
        """The holes an LVS finding is about, on the board in front: its copper's and its
        pins'."""
        document = self.bus.document
        conductors = {conductor.id: conductor for conductor in document.conductors}
        holes = [
            hole
            for conductor_id in issue.conductor_ids
            if (conductor := conductors.get(conductor_id)) is not None
            for hole in conductor.path
            if is_inside_board(hole, document.board)
        ]
        parts = {component.ref: component for component in document.components}
        for pin in issue.pins:
            component = parts.get(pin.component_ref)
            footprint = self.lookup(component.footprint_id) if component is not None else None
            if component is None or footprint is None:
                continue
            hole = pin_hole(component, footprint, pin.pin)
            if hole is not None:
                holes.append(hole)
        return tuple(dict.fromkeys(holes))

    def _add_erc_findings(self, needle: str, expanded: set[str]) -> None:
        """The circuit's findings, as the tree's first group: the circuit comes before the
        board, and an unpowered chip is wrong whatever the board does about it.

        Open on its own whenever it has an error, unlike the other two -- an error here
        means the circuit step is not done, and Next sends people to this group to read it.
        """
        findings = self._last_erc
        shown = self._erc_shown()
        errors = sum(1 for f in shown if f.severity == "error")
        to_do = len(findings) - len(shown)
        root = QTreeWidgetItem(
            [
                t("Circuit check (ERC)"),
                _m().counted(errors, t("{count} error"), t("{count} errors"))
                + " · "
                + _m().counted(len(shown) - errors, t("{count} warning"), t("{count} warnings"))
                + (" · " + t("{count} still to do").format(count=to_do) if to_do else ""),
            ]
        )
        root.setToolTip(0, t("Whether the circuit itself is right, before any board is asked about."))
        root.setData(0, _m().ROLE_FINDING_KEY, "ERC")
        self.drc_tree.addTopLevelItem(root)
        components = {c.ref: c.id for c in self.bus.document.components}
        by_rule: dict[str, list[ErcFinding]] = {}
        for finding in findings:
            haystack = _m()._folded(
                f"{finding.rule} {_m()._erc_title(finding.rule)} {finding.severity} "
                f"{_m()._severity_word(finding.severity)} {say_finding(finding.message)}"
            )
            if needle and needle not in haystack:
                continue
            by_rule.setdefault(finding.rule, []).append(finding)
        drawing = self._circuit_being_drawn()
        for rule, items in by_rule.items():
            severity = items[0].severity
            # While the circuit is drawn, the work left: listed, in the plain voice.
            waiting = drawing and rule in _m().STILL_TO_DO_RULES
            word = t("still to do") if waiting else _m()._severity_word(severity)
            rule_item = QTreeWidgetItem([f"{_m()._erc_title(rule)} ({word})", f"{len(items)}"])
            rule_item.setToolTip(0, rule)
            rule_item.setForeground(
                0,
                QColor(
                    theme.colour(
                        "secondary" if waiting else "danger" if severity == "error" else "warning"
                    )
                ),
            )
            rule_item.setData(0, _m().ROLE_FINDING_KEY, f"erc:{rule}")
            self._explain_group(rule_item, advice("erc", rule))
            root.addChild(rule_item)
            for finding in items:
                said = _m().shown_finding(say_finding(finding.message))
                leaf = QTreeWidgetItem(["", said])
                self._explain(leaf, said, advice("erc", rule))
                leaf.setData(0, _m().ROLE_REFS, finding.refs)
                leaf.setData(
                    0, _m().ROLE_COMPONENT_IDS, tuple(components[r] for r in finding.refs if r in components)
                )
                if finding.net_ids:
                    leaf.setData(0, _m().ROLE_NET_ID, finding.net_ids[0])
                rule_item.addChild(leaf)
            rule_item.setExpanded(f"erc:{rule}" in expanded)
        root.setExpanded("ERC" in expanded or not expanded or errors > 0)

    def show_circuit_findings(self) -> None:
        """The findings panel, open on the circuit's group, with the sheet beside it."""
        self.show_schematic()
        self.set_problems_open(True)
        root = self.drc_tree.topLevelItem(0)
        if root is None or root.data(0, _m().ROLE_FINDING_KEY) != "ERC":
            return
        root.setExpanded(True)
        for index in range(root.childCount()):
            child = root.child(index)
            key = child.data(0, _m().ROLE_FINDING_KEY) if child is not None else None
            rule = str(key).removeprefix("erc:")
            if child is not None and (
                ERC_SEVERITY.get(rule) == "error" or (self._circuit_left and rule in _m().JOIN_RULES)
            ):
                child.setExpanded(True)
        self.drc_tree.scrollToItem(root)

    #: Findings of one rule above which they are gathered by the conductor they are
    #: about. Three, because two or three rows are quicker to read than a heading.
    COLLAPSE_FINDINGS_ABOVE = 3

    def _finding_text(self, message: str, conductor_ids: Sequence[str] = ()) -> str:
        """A DRC or LVS finding as the panel says it (``engine_text.finding_text``): every
        conductor named in it by its two ends and every part by its reference, rather than
        by an id -- the ones the finding carries and the ones only its words name (the end
        of another wire, the part a lead bend belongs to) -- in the window's language."""
        return cast(
            str,
            _m().shown_finding(
                finding_text(message, names_in(self.bus.document, message, conductor_ids))
            ),
        )

    def _reveal_finding_row(self, leaf: QTreeWidgetItem) -> None:
        """Scroll the drawer to a finding gone to, with the rule it is under in view: the
        row alone was an empty Problem cell beside a cut-off sentence, the rule that says
        what it is scrolled out above it in a drawer four rows tall."""
        parent = leaf.parent()
        if parent is not None:
            self.drc_tree.scrollToItem(parent, QAbstractItemView.ScrollHint.PositionAtTop)
        self.drc_tree.scrollToItem(leaf)

    def _add_drc_findings(
        self,
        rule_item: QTreeWidgetItem,
        rule: str,
        items: list[DrcViolation],
        expanded: set[str],
    ) -> None:
        """A rule's findings, gathered by conductor when there are enough to bury the rest.

        ``solder-trace-proximity`` is why this exists, and it is not the rule being wrong.
        Two traces run side by side for eight pads and it reports one finding per pad, per
        trace: sixteen rows saying the same sentence about the same pair of runs, and the
        panel's other findings scrolled off the bottom. The rule is a WARNING about the
        commonest way a perfboard build fails, and the engine's output is compared
        byte-for-byte against the reference implementation the port is proved against
        (tests/test_drc.py::test_matches_typescript_golden_drc), so the fix belongs here,
        where the problem actually is -- one row per run, opened to the pads underneath.
        """
        by_conductor: dict[str, list[DrcViolation]] = {}
        for violation in items:
            key = violation.conductor_ids[0] if violation.conductor_ids else ""
            by_conductor.setdefault(key, []).append(violation)

        gathered = len(items) > self.COLLAPSE_FINDINGS_ABOVE and any(
            key and len(group) > 1 for key, group in by_conductor.items()
        )
        if not gathered:
            for violation in items:
                rule_item.addChild(self._drc_leaf(violation))
            return

        for key, group in by_conductor.items():
            if not key or len(group) == 1:
                for violation in group:
                    rule_item.addChild(self._drc_leaf(violation))
                continue
            # Named by WHERE it runs rather than by the conductor's id, which is a
            # generated string a user has never seen. The addresses are the vocabulary
            # every other message in this application already speaks.
            holes = tuple(hole for violation in group for hole in violation.holes)
            span = f"{format_hole(group[0].holes[0], self.bus.document.board)}–{format_hole(group[-1].holes[0], self.bus.document.board)}"
            node = QTreeWidgetItem([span, f"{len(group)} {t('pads')}"])
            self._explain(
                node,
                self._finding_text(group[0].message, group[0].conductor_ids),
                advice("drc", rule),
            )
            node.setData(0, _m().ROLE_HOLES, holes)
            node.setData(0, _m().ROLE_CONDUCTOR_IDS, (key,))
            node.setData(0, _m().ROLE_FINDING_KEY, f"drc:{rule}:{key}")
            for violation in group:
                node.addChild(self._drc_leaf(violation))
            node.setExpanded(f"drc:{rule}:{key}" in expanded)
            rule_item.addChild(node)

    def _explain(self, item: QTreeWidgetItem, sentence: str, what_to_do: str) -> None:
        """A finding's row says all of itself on hover and in the line under the list: the
        sentence the column cuts off, and what to do (``problems.advice``)."""
        item.setData(0, _m().ROLE_ADVICE, what_to_do)
        tip = finding_tip(sentence, what_to_do)
        item.setToolTip(0, tip)
        item.setToolTip(1, tip)

    @staticmethod
    def _explain_group(item: QTreeWidgetItem, what_to_do: str) -> None:
        """A rule's row: what to do about every finding under it, beside the count. Its
        name's tooltip stays the rule's id, which is what the docs and the MCP server say."""
        item.setData(0, _m().ROLE_ADVICE, what_to_do)
        if what_to_do:
            item.setToolTip(1, finding_tip("", what_to_do))

    def _drc_leaf(self, violation: DrcViolation) -> QTreeWidgetItem:
        said = self._finding_text(violation.message, violation.conductor_ids)
        leaf = QTreeWidgetItem(["", said])
        self._explain(leaf, said, advice("drc", violation.rule))
        leaf.setData(0, _m().ROLE_HOLES, violation.holes)
        leaf.setData(0, _m().ROLE_COMPONENT_IDS, violation.component_ids)
        leaf.setData(0, _m().ROLE_CONDUCTOR_IDS, violation.conductor_ids)
        return leaf

    def _add_face_notes(self, needle: str) -> None:
        """The Faces group: each net the last Auto-wire wired mostly off the face it
        prefers, and why. A preference is a price, never a rule (``Net.preferred_side``),
        so this is said as information -- in the secondary colour, _m().counted as nothing --
        and a click on a row lights its net."""
        notes = self._current_face_notes()
        if not notes:
            return
        rows = [self._face_note_text(note, named=True) for note in notes]
        off = len(self._off_face_notes())
        root = QTreeWidgetItem([
            t("Faces"),
            _m().counted(off, t("{count} net off its face"), t("{count} nets off their face"))
            if off
            else _m().counted(
                len(notes), t("{count} net kept its face"), t("{count} nets kept their face")
            ),
        ])
        root.setToolTip(
            1,
            t("Not a problem: a face a net prefers is a price, not a rule, and Auto-wire "
              "gave it up where it had to. Click a row to light its net."),
        )
        root.setData(0, _m().ROLE_FINDING_KEY, "FACES")
        root.setForeground(0, QColor(theme.colour("secondary")))
        self.drc_tree.addTopLevelItem(root)
        for note, text in zip(notes, rows, strict=True):
            if needle and needle not in _m()._folded(text):
                continue
            leaf = QTreeWidgetItem(["", text])
            leaf.setToolTip(1, text)
            leaf.setData(0, _m().ROLE_NET_ID, note.net_id)
            root.addChild(leaf)
        root.setExpanded(True)

    def _face_said(self, net_id: str) -> tuple[str, bool]:
        """What the net's Face row says under its buttons, and whether it offers Redo
        Wiring of the net there.

        The last Auto-wire's note about the net while the board is the one it was said of;
        otherwise, a net whose copper is all on the other face is told that the copper stays
        until the net is wired again -- Auto-wire keeps the copper it finds (#14), so a Face
        set on a wired board moved nothing and said nothing -- with the button that wires it
        again. Not offered beside a note: that wiring was planned with the face set, and
        planned again it comes back the same."""
        document = self.bus.document
        if not has_component_side_copper(document.board):
            return "", False
        note = next((n for n in self._current_face_notes() if n.net_id == net_id), None)
        if note is not None:
            return self._face_note_text(note), False
        off = next((o for o in nets_off_their_face(document) if o.net_id == net_id), None)
        if off is None:
            return "", False
        return (
            t(
                "All of its copper is {other}. Copper already laid stays where it is until "
                "the net is wired again."
            ).format(other=_m()._on_face("bottom" if off.preferred == "top" else "top")),
            True,
        )

    def _face_note_text(self, note: FaceNote, *, named: bool = False) -> str:
        """``face_note_said`` with the pins it reached beside a body named from the board."""
        return cast(
            str,
            _m().face_note_said(note, self._beside_pins(note), named=named),
        )

    def _beside_pins(self, note: FaceNote) -> tuple[str, ...]:
        """The pins of ``note.beside``'s parts that the net reaches by an offcut on the other
        face -- a bare wire one pitch long, as the router lays it beside a covered pin and
        ``autoroute._reached_beside`` reads it -- as "J2.6", in board order. The note names
        the parts; the copper says which pins."""
        document = self.bus.document
        ends = {
            hole_key(hole)
            for c in document.conductors
            if c.net_id == note.net_id
            and c.side != note.preferred
            and c.kind == "bare-wire"
            and len(c.path) == 2
            for hole in c.path
        }
        pins: list[str] = []
        for component in document.components:
            if component.ref not in note.beside:
                continue
            footprint = self.lookup(component.footprint_id)
            if footprint is None:
                continue
            pins.extend(
                f"{component.ref}.{pin.number}"
                for pin, hole in all_pin_holes(component, footprint)
                if hole_key(hole) in ends
            )
        return tuple(pins)

    def _already_off_face_said(self, only_net_ids: tuple[NetId, ...] | None = None) -> str:
        """The nets wired before their Face was set, all their copper on the other face and
        no note from this wiring to say why: Auto-wire keeps the copper it finds, so it
        leaves them there, and says so with the way to move them. "" when there are none."""
        noted = {note.net_id for note in self._current_face_notes()}
        off = [
            o for o in nets_off_their_face(self.bus.document)
            if o.net_id not in noted and (only_net_ids is None or o.net_id in only_net_ids)
        ]
        if not off:
            return ""
        if len(off) > 1:
            return t("{count} nets are already wired off their face: Redo Wiring moves them").format(
                count=len(off)
            )
        [net] = off
        return t("{net} is already wired {other}: Redo Wiring of {net} moves it").format(
            net=net.net_name, other=_m()._on_face("bottom" if net.preferred == "top" else "top")
        )

    def _face_set_said(self, entry: HistoryEntry) -> str:
        """After a net's Face was set: what that does to the board, "" for any other
        command. Copper already on the other face stays there until the net is wired again,
        and that is said rather than left for the next Auto-wire to keep quiet about."""
        if entry.record.type != "net.update":
            return ""
        payload = entry.record.payload
        net_id = getattr(payload, "id", None)
        if net_id is None and isinstance(payload, dict):
            net_id = payload.get("id")
        before = next((n for n in entry.before.nets if n.id == net_id), None)
        after = next((n for n in entry.after.nets if n.id == net_id), None)
        if before is None or after is None or before.preferred_side == after.preferred_side:
            return ""
        return self._already_off_face_said((after.id,)) or t(
            "applies the next time you auto-wire"
        )

    def _off_face_notes(self) -> tuple[FaceNote, ...]:
        """The current notes about a net wired off its face: not the ones about a net that
        KEPT it ("kept"), which are news about copper on the other face, not about the face
        given up -- _m().counted as off its face, the NE555's GND on top throughout read as one."""
        return tuple(note for note in self._current_face_notes() if note.reason != "kept")

    def _current_face_notes(self) -> tuple[FaceNote, ...]:
        """The last Auto-wire's face notes while the board is still the one they were said
        of: any edit since may have moved the copper they are about."""
        said_of, notes = self._face_notes
        return notes if said_of is self.bus.document else ()

    def _say_face_notes(
        self, planned_on: PerfDocument, plan: AutoroutePlan | ReroutePlan
    ) -> str:
        """Keep what the plan did with each net's preferred face for the Problems drawer,
        and return the status line's mention of it, or "". ``planned_on`` is the document
        the plan was made FROM, before its copper was laid."""
        notes = face_notes(planned_on, plan, self.lookup)
        self._face_notes = (self.bus.document, notes) if notes else (None, ())
        self._refresh_problems_bar()
        # The net's Face row says the note too, and Properties was told about this
        # document before the note was made. Its content is shown again, not only the
        # selection: the panel takes the same selection as nothing to do, and after Redo
        # Wiring of the net in front the row stayed empty until somebody clicked away.
        if hasattr(self, "properties"):
            self.properties.refresh(self.bus.document)
        self._refresh_properties()
        if not notes:
            return ""
        if self._last_lvs is not None:
            self._refresh_drc_panel(self._last_violations, self._last_lvs)
        off = len(self._off_face_notes())
        said = [
            _m().counted(
                off,
                t("{count} net wired off the face it prefers: why is in Problems"),
                t("{count} nets wired off the face they prefer: why is in Problems"),
            )
        ] if off else []
        if len(notes) > off:
            said.append(
                _m().counted(
                    len(notes) - off,
                    t("{count} net kept the face it prefers: how is in Problems"),
                    t("{count} nets kept the face they prefer: how is in Problems"),
                )
            )
        return "  ·  ".join(said)

    def _add_wiring_notes(self, needle: str, expanded: set[str]) -> None:
        """The Wiring group: what is worth a look in the copper, each row selecting the
        wires it is about. Not DRC, and never _m().counted as a problem (``wiringreview``)."""
        notes = [
            note for note in self._last_wiring
            if not needle or needle in _m()._folded(note.title)
        ]
        if not notes:
            return
        wires = {cid for note in notes for cid in note.conductor_ids}
        root = QTreeWidgetItem([
            t("Wiring"),
            _m().counted(len(wires), t("{count} wire to look at"), t("{count} wires to look at")),
        ])
        root.setToolTip(
            1,
            t("Not wrong: wiring that works and is harder to build than it has to be. "
              "Click a row to select its wires."),
        )
        root.setData(0, _m().ROLE_FINDING_KEY, "wiring")
        root.setData(0, _m().ROLE_CONDUCTOR_IDS, tuple(sorted(wires)))
        root.setForeground(0, QColor(theme.colour("warning")))
        self.drc_tree.addTopLevelItem(root)
        for note in notes:
            row = QTreeWidgetItem(["", note.title])
            row.setData(0, _m().ROLE_FINDING_KEY, f"wiring:{note.key}")
            row.setData(0, _m().ROLE_CONDUCTOR_IDS, note.conductor_ids)
            row.setData(0, _m().ROLE_HOLES, note.holes)
            root.addChild(row)
        root.setExpanded("wiring" in expanded or not expanded)

    def _expanded_drc_keys(self) -> set[str]:
        """Which groups are open, by NAME rather than by position.

        A rule that gained a violation moves down the tree, and one that lost its last
        one disappears -- so remembering row indices would restore the wrong groups
        exactly when the list changed, which is the only time it matters.
        """
        found: set[str] = set()

        def walk(item: QTreeWidgetItem | None) -> None:
            if item is None:
                return
            key = item.data(0, _m().ROLE_FINDING_KEY)
            if item.isExpanded() and isinstance(key, str):
                found.add(key)
            for index in range(item.childCount()):
                walk(item.child(index))

        for index in range(self.drc_tree.topLevelItemCount()):
            walk(self.drc_tree.topLevelItem(index))
        return found

    def _focus_drc_item(self, item: QTreeWidgetItem | None) -> None:
        """The board shows the holes of the finding picked or hovered in the drawer, and
        the line under the list says it."""
        holes = item.data(0, _m().ROLE_HOLES) if item is not None else None
        self.scene.set_focused_holes(list(holes) if holes else [])
        self._say_finding(item)

    def _say_finding(self, item: QTreeWidgetItem | None) -> None:
        """The pane beside the findings: what to do about the row picked or pointed at, and
        the row whole -- or, with none, how to get it said. What to do comes first here,
        unlike the tooltip: the drawer is 200 px tall, the row already shows how its
        sentence starts, and the step is the one thing said nowhere else."""
        if not hasattr(self, "drc_detail"):
            return
        what_to_do = str(item.data(0, _m().ROLE_ADVICE) or "") if item is not None else ""
        if item is None or (not what_to_do and item.childCount()):
            self.drc_detail.setText(
                theme.ink(
                    escape(t("Point at a problem, or pick one: it is said here in full, "
                             "with what to do about it.")),
                    "secondary",
                )
            )
            self._populate_fix_bar(None)
            return
        sentence = item.text(1) if not item.text(0) else item.text(0)
        said = f"<p>{escape(sentence)}</p>"
        if what_to_do:
            said = f"<p><b>{escape(t('What to do:'))}</b> {escape(what_to_do)}</p>{said}"
        self.drc_detail.setText(said)
        self._populate_fix_bar(item)

    def _finding_key_of(self, item: QTreeWidgetItem) -> str:
        """Return ``"<group>:<rule>"`` for a leaf finding (walking up from its parent group)."""
        curr: QTreeWidgetItem | None = item
        while curr is not None:
            key = str(curr.data(0, _m().ROLE_FINDING_KEY) or "")
            if ":" in key:
                return key
            curr = curr.parent()
        return ""

    def _quick_fixes_for(self, item: QTreeWidgetItem) -> tuple[QuickFix, ...]:
        if item.childCount() > 0:
            return ()
        key = self._finding_key_of(item)
        if ":" not in key:
            return ()
        parts = key.split(":", 1)
        group, rule = parts[0], parts[1]
        return suggest_quick_fixes(
            self.bus.document,
            self.lookup,
            group=group,
            rule=rule,
            component_ids=tuple(item.data(0, _m().ROLE_COMPONENT_IDS) or ()),
            conductor_ids=tuple(item.data(0, _m().ROLE_CONDUCTOR_IDS) or ()),
            refs=tuple(str(r) for r in item.data(0, _m().ROLE_REFS) or ()),
            net_id=item.data(0, _m().ROLE_NET_ID),
        )

    def _focus_value_for_ref(self, ref: str) -> None:
        comp = next((c for c in self.bus.document.components if c.ref == ref), None)
        if comp is not None:
            self.scene.select_components((comp.id,))
            self._selection_from = "board"
            self._refresh_properties()
            self.inspector.focus_field("value")
            return
        self.show_schematic()
        self._show_symbol_in_properties(ref)
        self.inspector.focus_field("value")

    def _populate_fix_bar(self, item: QTreeWidgetItem | None) -> None:
        if not hasattr(self, "drc_fix_layout"):
            return
        while self.drc_fix_layout.count():
            child = self.drc_fix_layout.takeAt(0)
            widget = child.widget() if child is not None else None
            if widget is not None:
                widget.deleteLater()
        if item is None:
            self.drc_fix_bar.hide()
            return
        fixes = self._quick_fixes_for(item)
        nets = self._nets_left_to_wire_for(item)
        older = self._superseded_for(item)
        missing_val_refs = (
            tuple(str(r) for r in item.data(0, _m().ROLE_REFS) or ())
            if item.childCount() == 0 and self._finding_key_of(item) == "erc:value-missing"
            else ()
        )
        if not fixes and not nets and not older and not missing_val_refs:
            self.drc_fix_bar.hide()
            return
        for fix in fixes:
            btn = QPushButton(t(fix.label_key))
            btn.clicked.connect(lambda _c=False, f=fix: self._apply_quick_fix(f))
            self.drc_fix_layout.addWidget(btn)
        if missing_val_refs:
            val_btn = QPushButton(t("Set Value…"))
            val_ref = missing_val_refs[0]
            val_btn.clicked.connect(lambda _c=False, r=val_ref: self._focus_value_for_ref(r))
            self.drc_fix_layout.addWidget(val_btn)
        if nets:
            wire_btn = QPushButton(t("Auto-wire"))
            wire_btn.clicked.connect(lambda _c=False, n=nets: self._route(only_net_ids=n))
            self.drc_fix_layout.addWidget(wire_btn)
        if older:
            upd_btn = QPushButton(t("Use the Current Package"))
            upd_btn.clicked.connect(lambda _c=False, o=older: self._use_current_packages(o))
            self.drc_fix_layout.addWidget(upd_btn)
        self.drc_fix_layout.addStretch(1)
        self.drc_fix_bar.show()

    def _apply_quick_fix(self, fix: QuickFix) -> None:
        result = self.bus.dispatch(fix.command_type, fix.payload)
        if result.ok:
            self.statusBar().showMessage(say(result.description), 6000)
        else:
            self.statusBar().showMessage(_m().refused(result), 8000)

    def _on_drc_item_clicked(self, item: QTreeWidgetItem, _column: int) -> None:
        holes = item.data(0, _m().ROLE_HOLES)
        if holes:
            self.view.center_on_holes(holes, self.bus.document.board, self.side)
        self._select_what_a_finding_names(item)

    def _select_what_a_finding_names(self, item: QTreeWidgetItem) -> None:
        """What a click on a finding's row selects, framing apart: a ring clicked on the
        board selects the same, where the view already is (``_on_finding_picked``)."""
        component_ids = item.data(0, _m().ROLE_COMPONENT_IDS)
        conductor_ids = item.data(0, _m().ROLE_CONDUCTOR_IDS)
        if component_ids:
            self.scene.select_components(component_ids)
        elif conductor_ids:
            # About copper and no part: the copper, selected, so Properties says what it
            # is and the Delete key and its net's Redo Wiring are one step away.
            self.scene.select_conductors(conductor_ids)
        # A circuit finding is about parts that may not be on the board yet, so it points
        # at the first of them on the sheet the way clicking its symbol would -- and at its
        # net, which the Nets dock then lights on the board and the sheet alike.
        refs = item.data(0, _m().ROLE_REFS)
        if refs:
            self._schematic_ref = str(refs[0])
            self._sync_schematic_highlight()
            if self.schematic_view.isVisible():
                self.schematic_view.focus_symbol(str(refs[0]))
        net_id = item.data(0, _m().ROLE_NET_ID)
        if net_id:
            self._select_net(net_id)

