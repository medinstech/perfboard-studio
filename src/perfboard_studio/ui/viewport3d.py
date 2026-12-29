"""3D viewport, camera presets, X-Ray, height-limit ceiling, and assembly playback mixin."""

from __future__ import annotations

import dataclasses
import sys
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, cast

from PySide6.QtCore import QEasingCurve, QObject, QSize, Qt, QTimer, QVariantAnimation, qVersion
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QPushButton,
    QSlider,
    QToolButton,
    QTreeWidgetItemIterator,
    QVBoxLayout,
    QWidget,
)

from perfboard_studio.connectivity import extract_physical_nets
from perfboard_studio.guide import (
    ConductorStep,
    Guide,
    GuideOptions,
    GuideStep,
    PartStep,
    all_steps,
    build_guide,
    document_at_step,
    step_focus,
)
from perfboard_studio.harness import build_harness
from perfboard_studio.phrasebook import GuideLanguage, guide_language

from . import icons, motion
from .i18n import language as current_language
from .i18n import t
from .valuestyle import value_style

if TYPE_CHECKING:
    from .main import MainWindow  # noqa: F401


def _m() -> Any:
    from . import main as _main

    return _main


class Viewport3DMixin:
    """VTK 3D dock lifecycle, picking, camera presets, X-Ray/ceiling, and build playback."""

    _camera_motion: QVariantAnimation | None = None
    #: The empty board's actors, kept from one edit to the next, and the renderer they are in.
    _3d_bare: tuple[Any, Any] | None = None
    _assembly_doc: Any = None
    _assembly_guide: Guide | None = None
    _assembly_cached: tuple[GuideStep, ...] = ()

    if TYPE_CHECKING:
        def __getattr__(self, name: str) -> Any: ...

    def _on_3d_visibility_changed(self, visible: bool) -> None:
        # Which of the views' tab group is in front, as the board and the sheet record it.
        if visible:
            self._note_in_front(self.dock_3d)
        else:
            self._in_front.discard(self.dock_3d)
        # Never while the panels are being arranged: the 3D view passes through "in front"
        # on its way into the views' tab group, and in a window on screen that was enough
        # to build VTK's pipeline for a board nobody had asked to see in 3D.
        if visible and not self._arranging_docks:
            if self.vtk_widget is None:
                self._create_3d_widget()
            elif self._3d_stale:
                self._refresh_3d()
        # The camera and exploded-view items follow the panel: live only while it is.
        self._sync_split_2d_3d_action()
        self._refresh_status()
        QTimer.singleShot(0, cast(QObject, self), self._say_what_is_in_front)

    def _create_3d_widget(self) -> None:
        # Typed Any, not QWidget | None: the real runtime type is a
        # QVTKRenderWindowInteractor (VTK ships no stubs), which has methods (like
        # GetRenderWindow) QWidget itself does not declare.
        try:
            from vtkmodules.qt.QVTKRenderWindowInteractor import QVTKRenderWindowInteractor

            from . import view3d

            widget: Any = QVTKRenderWindowInteractor()  # type: ignore[no-untyped-call]
            if not _m().vtk_paints_on_screen(sys.platform, qVersion()):
                widget.setAttribute(Qt.WidgetAttribute.WA_PaintOnScreen, False)
            self._3d_owners.clear()
            self._3d_tinted.clear()
            # Built on the board in front; with System in front the refresh at the end
            # puts every board in it and frames them.
            self._3d_subject = self.bus.board_id
            ren, _stats = view3d.build_renderer(
                self.bus.document,
                self.lookup,
                flipped=(self.side == "bottom"),
                pin_names=self._pin_names_shown(),
                board_notes=self._board_labels_shown(),
                owners=self._3d_owners,
                background=self._3d_background_hex(),
            )
            widget.GetRenderWindow().AddRenderer(ren)
            widget.Initialize()
            widget.Start()
            # Trackball, explicitly. VTK's default interactor style is a "switch" that can
            # start in joystick mode, where holding the button keeps the camera spinning
            # instead of following the pointer -- which feels broken rather than different,
            # and is not something a user would think to go and change.
            style = view3d.trackball_style()
            widget.GetRenderWindow().GetInteractor().SetInteractorStyle(style)
            # The first framing is a cut: there is no view yet to swing from.
            _m()._FrameOnFirstSize(widget, lambda: self._reset_3d_camera(swing=False))
            # A drag or a wheel turn takes the camera from a swing where it stands.
            style.AddObserver(
                "StartInteractionEvent", lambda *_: self._stop_3d_camera(land=False)
            )
            self._vtk_renderer = ren
            self._vtk_style = style
            self.vtk_widget = widget
            self._3d_placeholder.hide()
            self._3d_layout.addWidget(widget, 1)
            self._3d_layout.addWidget(self._build_assembly_bar())
            self._3d_stale = False
            self._install_3d_picking(widget)
            self._show_selection_in_3d()
            if self._system_in_front():
                self._refresh_3d()
        except Exception as exc:  # pragma: no cover - environment dependent
            # In the panel, where the person who opened it is looking. A packaged build
            # has no console for a print to land in.
            self._vtk_renderer = None
            self._3d_placeholder.setText(f"{t('3D view unavailable:')}\n{exc}")

    #: How far the pointer may move between press and release and still be a click: past
    #: it, the button was dragging the camera round, and that is not a choice of a part.
    CLICK_SLOP_PX = 4

    def _install_3d_picking(self, widget: Any) -> None:
        """A click in the 3D view chooses what it lands on; a drag still turns the camera.
        Observers beside the trackball style rather than a style of our own, so the camera
        handles exactly as it did."""
        interactor = widget.GetRenderWindow().GetInteractor()
        pressed_at: list[tuple[int, int]] = []

        def pressed(_caller: Any, _event: str) -> None:
            x, y = interactor.GetEventPosition()
            pressed_at[:] = [(x, y)]

        def released(_caller: Any, _event: str) -> None:
            if not pressed_at:
                return
            (x0, y0), (x, y) = pressed_at.pop(), interactor.GetEventPosition()
            if abs(x - x0) + abs(y - y0) <= self.CLICK_SLOP_PX:
                self.pick_in_3d(x, y)

        interactor.AddObserver("LeftButtonPressEvent", pressed)
        interactor.AddObserver("LeftButtonReleaseEvent", released)

    def pick_in_3d(self, x: int, y: int) -> None:
        """A click at display position ``(x, y)`` of the 3D view, through the doors a click
        on the sheet goes through: a part is selected on the board and the board brought to
        it, and the build guide goes to the step that fits it; a conductor lights its net in
        the Nets panel, which lights it everywhere else; the board or the room around it puts
        the selection down, as a click on bare board does in 2D.

        With System in front, the doors are System's own: a board or a cable is picked for
        Properties as a click on its drawing picks it, and the room picks the system."""
        if self._vtk_renderer is None:
            return
        from . import view3d

        owner = view3d.owner_at(self._vtk_renderer, self._3d_owners, x, y)
        if self._3d_subject == _m().SYSTEM_ENTRY:
            if owner is not None and owner[0] in ("board", "cable"):
                self._pick_on_system(owner[0], owner[1])
            else:
                self._pick_on_system(None, None)
            return
        if owner is None:
            self.scene.clearSelection()
            return
        kind, ident = owner
        if kind == "component":
            self.go_to_component(ident)
            self._point_guide_at_part(ident)
            return
        # Select the exact clicked wire so both 2D and 3D highlight its full path and endpoints.
        self.scene.select_conductors([ident])
        net_id = self._net_of_conductor(ident)
        if net_id is not None:
            self.nets_tree.blockSignals(True)
            for index in range(self.nets_tree.topLevelItemCount()):
                item = self.nets_tree.topLevelItem(index)
                if item is not None:
                    item.setSelected(item.data(0, _m().ROLE_NET_ID) == net_id)
            self.nets_tree.blockSignals(False)
            self.scene.set_highlighted_nets([net_id])
        self._show_selection_in_3d()

    def _net_of_conductor(self, conductor_id: str) -> str | None:
        """The net a conductor is part of: the one it names, or else the one its copper
        joins pins of. Most conductors name none -- the router and the hand alike lay copper
        between holes and leave the net to connectivity -- so the second is the usual
        answer, read the way LVS reads it."""
        document = self.bus.document
        conductor = next((c for c in document.conductors if c.id == conductor_id), None)
        if conductor is None:
            return None
        if conductor.net_id is not None:
            return str(conductor.net_id)
        physical = next(
            (net for net in extract_physical_nets(document, self.lookup)
             if conductor_id in net.conductor_ids),
            None,
        )
        if physical is None:
            return None
        pins = {(pin.component_ref, pin.pin) for pin in physical.pins}
        return cast(
            str | None,
            next(
                (
                    net.id
                    for net in document.nets
                    if any((node.component_ref, node.pin) in pins for node in net.nodes)
                ),
                None,
            ),
        )

    def _show_selection_in_3d(self) -> None:
        """Tint in 3D what is selected anywhere: selected parts and conductors on the board,
        or, with nothing on the board selected, the wiring of the nets selected in the Nets
        panel. When specific conductors are selected, unrelated conductors dim softly and
        glowing start/end rings mark both endpoints on both faces."""
        if self.vtk_widget is None or not self._3d_owners:
            return
        selected: set[str] = set()
        selected_conductors: set[str] = set()
        if self._3d_subject == _m().SYSTEM_ENTRY:
            picked = self.system_view.selected
            if picked is not None:
                selected = {picked[1]}
        elif self._assembly_index() is None:
            selected_conductors = set(self.scene.selected_conductor_ids())
            selected = {component.id for component in self._selected_components()} | selected_conductors
            if not selected:
                nets = set(self._selected_net_ids())
                selected = {c.id for c in self.bus.document.conductors if c.net_id in nets}
        from . import view3d

        changed = view3d.show_selection(
            self._3d_owners,
            selected,
            self._3d_tinted,
            dim_other_conductors=bool(selected_conductors),
            dimmed=self._3d_dimmed,
        )
        marks_changed = False
        if self._vtk_renderer is not None:
            if self._3d_trace_marks:
                for actor in self._3d_trace_marks:
                    self._vtk_renderer.RemoveActor(actor)
                self._3d_trace_marks.clear()
                marks_changed = True
            if selected_conductors and self._3d_subject != _m().SYSTEM_ENTRY:
                new_marks = view3d.build_conductor_trace_marks(
                    self.bus.document, selected_conductors
                )
                for actor in new_marks:
                    self._vtk_renderer.AddActor(actor)
                self._3d_trace_marks.extend(new_marks)
                marks_changed = bool(new_marks) or marks_changed
        if (changed or marks_changed) and self._3d_is_live():
            self.vtk_widget.GetRenderWindow().Render()

    # -- assembly playback (PLAN.md D7) --------------------------------------
    #
    # THERE IS NO "ANIMATION MODE". The slider's maximum is the finished board, which is
    # where it sits, so the panel behaves exactly as it did before anyone touches it.
    # Dragging left rewinds the build. A mode would mean a way to be stuck in it, and a
    # second thing to remember to turn off before the view means what it looks like it
    # means.

    #: One step per this many milliseconds while playing, for a step with no drop of its
    #: own to wait for. Slow enough to read the caption, fast enough that a 40-step board
    #: is not a chore.
    ASSEMBLY_FRAME_MS = 650

    #: How long a part sits where it landed before Play fits the next: the drop has its own
    #: time (``arrival.ARRIVAL_MS``), and this is the pause after it.
    ARRIVAL_HOLD_MS = 200

    _assembly_timer: QTimer

    #: The drop that is running, made on first use (it imports VTK, which a start does not
    #: pay for), and whether the next move of the slider is one that should arrive: a step
    #: forward by hand or by Play, never a drag, a step back or an edit.
    _arrival: Any = None
    _arrive_next = False

    #: The 3D panel's foot, made with the panel: stood down while System is in front.
    _assembly_bar: QWidget | None = None

    #: What the 3D panel was last framed on: a board's id, or ``_m().SYSTEM_ENTRY``.
    _3d_subject: str | None = None

    def _build_assembly_bar(self) -> QWidget:
        bar = QWidget()
        self._assembly_bar = bar
        outer = QVBoxLayout(bar)
        outer.setContentsMargins(6, 2, 6, 4)
        outer.setSpacing(2)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)

        self.act_play = QPushButton(t("Play"))
        self.act_play.setCheckable(True)
        self.act_play.setToolTip(t("Play the build from here, one step at a time."))
        self.act_play.toggled.connect(self._on_play_toggled)

        # ONE STEP AT A TIME, by hand, beside the playing. Playing is for watching the build
        # go by; a person following it at the bench wants the next step when they have done
        # this one, and the slider's one-pixel-per-step precision on a 40-step board is not
        # a way to ask for that. The arrow keys do the same while the 3D view has the focus
        # -- only then, because on the board they nudge parts.
        self.act_step_back = QToolButton()
        self.act_step_back.setArrowType(Qt.ArrowType.LeftArrow)
        self.act_step_back.setToolTip(
            t("Back one step. The left arrow key does the same while the 3D view has the focus.")
        )
        self.act_step_back.clicked.connect(lambda: self.step_assembly(-1))
        self.act_step_next = QToolButton()
        self.act_step_next.setArrowType(Qt.ArrowType.RightArrow)
        self.act_step_next.setToolTip(
            t("Forward one step. The right arrow key does the same while the 3D view has the focus.")
        )
        self.act_step_next.clicked.connect(lambda: self.step_assembly(1))
        for key, delta in ((Qt.Key.Key_Left, -1), (Qt.Key.Key_Right, 1)):
            shortcut = QShortcut(QKeySequence(key), self.dock_3d)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(lambda delta=delta: self.step_assembly(delta))

        self.assembly_slider = QSlider(Qt.Orientation.Horizontal)
        self.assembly_slider.setToolTip(
            t("Drag back to see the board part-way through the build.")
        )
        self.assembly_slider.valueChanged.connect(self._on_assembly_moved)
        # A groove to drag, however long the step's words (``_m()._StepLabel``).
        self.assembly_slider.setMinimumWidth(96)

        self.assembly_label = _m()._StepLabel()

        row.addWidget(self.act_step_back)
        row.addWidget(self.act_play)
        row.addWidget(self.act_step_next)
        row.addWidget(self.assembly_slider, 1)
        row.addWidget(self.assembly_label)
        outer.addLayout(row)

        # WHAT THE 3D VIEW DOES, ON THE 3D VIEW, on its own slim row so a split 2D+3D view
        # never widens the 3D dock past half the window. Not floating over it: the 3D view
        # is a native OpenGL window, and Qt cannot paint a widget over one of those.
        tools_row = QHBoxLayout()
        tools_row.setContentsMargins(0, 0, 0, 0)
        tools_row.setSpacing(2)
        preset_frame = QFrame()
        preset_frame.setObjectName("cameraPresetGroup")
        preset_layout = QHBoxLayout(preset_frame)
        preset_layout.setContentsMargins(2, 1, 2, 1)
        preset_layout.setSpacing(1)
        for preset, label, tip in (
            ("iso", t("Iso"), t("Three-quarter isometric 3D view.")),
            ("top", t("Top"), t("Straight overhead view of the component side.")),
            ("bottom", t("Bottom"), t("Straight underside view of the solder side.")),
            ("front", t("Front"), t("Low front view to inspect part heights and clearance.")),
            ("side", t("Side"), t("Low side view to inspect part heights and clearance.")),
        ):
            btn = QToolButton()
            btn.setText(label)
            btn.setToolTip(tip)
            btn.setAutoRaise(True)
            btn.clicked.connect(lambda _c=False, p=preset: self.on_3d_camera_preset(p))
            preset_layout.addWidget(btn)
        tools_row.addWidget(preset_frame)
        tools_row.addStretch(1)
        for action in (
            self.act_3d_xray,
            self.act_3d_ceiling,
            self.act_exploded,
            self.act_reset_3d,
            self.act_split_2d_3d,
        ):
            button = QToolButton()
            button.setDefaultAction(action)
            button.setIconSize(QSize(icons.SIZE, icons.SIZE))
            button.setAutoRaise(True)
            tools_row.addWidget(button)
        outer.addLayout(tools_row)

        # One shot, restarted after each step: a step with a drop waits for the drop and
        # then for the hold, one without waits the old interval.
        self._assembly_timer = QTimer(cast(QObject, self))
        self._assembly_timer.setSingleShot(True)
        self._assembly_timer.timeout.connect(self._on_assembly_tick)

        self._sync_assembly_range()
        return bar

    def current_guide(self) -> Guide:
        """The build guide for the document as it stands, rebuilt when it changes.

        Cached on the document OBJECT, which is free to compare because documents are
        immutable and every edit produces a new one. Building it costs a couple of
        milliseconds -- it runs DRC and LVS -- which is worth paying only once per edit.

        ONE cache for both readers. The assembly slider and the Build Guide panel are two
        views of the same list, and building it twice would let them disagree about how
        many steps there are while showing the same board.
        """
        if self._assembly_doc is not self.bus.document or self._assembly_guide is None:
            self._assembly_doc = self.bus.document
            options = GuideOptions(language=self._guide_language(), value_style=value_style())
            guide = build_guide(self.bus.document, self.lookup, options)
            if self.bus.system_document.cables:
                # The board in front's guide ends with the system's harness: every board's
                # guide ends with the same one, because a cable is fitted once all are built.
                harness = build_harness(self.bus.system_document, options)
                guide = dataclasses.replace(guide, harness=harness.cables)
            self._assembly_guide = guide
            self._assembly_cached = all_steps(self._assembly_guide)
        return self._assembly_guide

    @staticmethod
    def _guide_language() -> GuideLanguage:
        """The language every guide this window writes is written in: its own.

        The window's language is chosen once, at start (``main._preferred_language``), and
        every label is translated as the window is built -- so the guide follows the same
        choice rather than having one of its own. A guide exported from a Turkish window is
        a Turkish guide, and the panel, the 3D caption and the exported file agree.
        """
        return guide_language(current_language())

    def _assembly_steps(self) -> tuple[GuideStep, ...]:
        self.current_guide()
        return self._assembly_cached

    def _sync_assembly_range(self) -> None:
        """Fit the slider to the current build and send it to the end.

        Back to the end on every edit, deliberately. A position part-way through a build
        that no longer exists is not a position: adding a part renumbers everything after
        it, so holding the index would show a different moment than the one the user was
        looking at, without saying so.
        """
        steps = self._assembly_steps()
        blocked = self.assembly_slider.blockSignals(True)
        # One past the number of steps, because the maximum means "the finished board"
        # (see _m().assembly_step_for) and step k sits at value k+1: with a maximum equal to
        # the step count the LAST step had no position of its own, and picking it in the
        # Build Guide panel showed the finished board with nothing picked out.
        self.assembly_slider.setRange(0, len(steps) + 1 if steps else 1)
        self.assembly_slider.setValue(self.assembly_slider.maximum())
        self.assembly_slider.setEnabled(bool(steps))
        self.assembly_slider.blockSignals(blocked)
        self.act_play.setEnabled(bool(steps))
        self._update_assembly_label()
        self._sync_step_buttons()

    def _assembly_index(self) -> int | None:
        """Which step the slider is showing, or ``None`` for "the finished board".

        Asks the slider and nothing else. It deliberately does NOT check whether the 3D
        panel is live: this answer is also what the caption reads, and a caption that
        depends on whether a renderer happens to exist is a caption that lies about where
        the slider is. ``_refresh_3d`` does its own check before rendering anything.
        """
        if self.assembly_slider is None or not self.assembly_slider.isEnabled():
            return None
        return cast(
            int | None,
            _m().assembly_step_for(self.assembly_slider.value(), self.assembly_slider.maximum()),
        )

    def _update_assembly_label(self) -> None:
        steps = self._assembly_cached
        index = self._assembly_index()
        if index is None:
            self.assembly_label.setText(t("Finished board"))
        elif index < 0:
            self.assembly_label.setText(t("Bare board"))
        else:
            self.assembly_label.setText(
                f"{index + 1}/{len(steps)} · {_m()._step_line(steps[index], self._guide_language())}"
            )

    def _on_assembly_moved(self, _value: int) -> None:
        self._update_assembly_label()
        self._sync_step_buttons()
        self._follow_step_in_guide()
        self._refresh_3d(arrive=self._arrive_next)

    def _move_assembly(self, value: int, *, arrive: bool) -> None:
        """Set the slider, saying whether the 3D view should lower the part that arrives."""
        interrupted = self._cancel_arrival()
        moves = value != self.assembly_slider.value()
        self._arrive_next = arrive
        try:
            self.assembly_slider.setValue(value)
        finally:
            self._arrive_next = False
        if interrupted and not moves:
            # At an end of the build: nothing drew the step the cancelled drop was in.
            self._refresh_3d()

    def step_assembly(self, delta: int) -> None:
        """One step back or forward through the build, by hand: playing stops, because a
        step asked for and a timer stepping on past it are two people at one slider.

        A step forward lowers its part; a step back does not, and a drop still running is
        finished first -- the new input wins, and what it asked for is never waiting on a
        picture of the one before.
        """
        if self.assembly_slider is None or not self.assembly_slider.isEnabled():
            return
        self.act_play.setChecked(False)
        value = self.assembly_slider.value() + delta
        self._move_assembly(
            max(0, min(self.assembly_slider.maximum(), value)), arrive=delta > 0
        )

    def _cancel_arrival(self) -> bool:
        """Drop a drop that is running, without drawing anything; whether there was one."""
        arrival = self._arrival
        if arrival is None or not arrival.running:
            return False
        arrival.cancel()
        return True

    def _finish_arrival(self) -> None:
        """Land a part that is still coming down, now: drawn again as an ordinary step, so
        its solder is there and nothing is left in the air."""
        if self._cancel_arrival():
            self._refresh_3d()

    def _on_arrival_finished(self) -> None:
        # The part has landed: the step drawn again, with its fillets, and then Play's
        # pause before the next one.
        self._refresh_3d()
        if self.act_play.isChecked():
            self._assembly_timer.start(self.ARRIVAL_HOLD_MS)

    def _ensure_arrival(self) -> Any:
        from . import arrival

        if self._arrival is None:
            self._arrival = arrival.ArrivalAnimation(cast(QObject, self))
            self._arrival.finished.connect(self._on_arrival_finished)
        return self._arrival

    def _start_drawing(self, drawing: Any) -> bool:
        """Lay a conductor from its first hole to its last, if it has any length."""
        render = self.vtk_widget.GetRenderWindow().Render
        return bool(self._ensure_arrival().start_drawing(self._vtk_renderer, drawing, render))

    def _start_arrival(self, actors: list[Any], board_top_z: float) -> bool:
        """Lower ``actors`` from above the board, if anything is there to lower."""
        from . import arrival

        lift = arrival.start_lift_mm(actors, board_top_z)
        render = self.vtk_widget.GetRenderWindow().Render
        started = bool(self._ensure_arrival().start(actors, lift, render))
        if started:
            self._vtk_renderer.ResetCameraClippingRange()
        return started

    def _sync_step_buttons(self) -> None:
        """Back and forward, each while there is somewhere to go: nothing before the bare
        board, nothing after the finished one."""
        slider = self.assembly_slider
        if slider is None:
            return
        live = slider.isEnabled()
        self.act_step_back.setEnabled(live and slider.value() > 0)
        self.act_step_next.setEnabled(live and slider.value() < slider.maximum())

    def _follow_step_in_guide(self) -> None:
        """The build guide's row for the step the 3D view is showing, so the panel beside
        it is at the same place in the build -- the other half of ``_on_guide_step_selected``,
        which moves the slider when a row is picked."""
        self._point_guide_at(self._assembly_index())

    def _point_guide_at_part(self, component_id: str) -> None:
        """The build guide's row for the step that fits this part, if it has one."""
        steps = self._assembly_steps()
        index = next(
            (
                number
                for number, step in enumerate(steps)
                if isinstance(step, PartStep) and step.component_id == component_id
            ),
            None,
        )
        if index is not None:
            self._point_guide_at(index)

    def _point_guide_at(self, index: int | None) -> None:
        """Select the guide's row for step ``index`` -- or none, for the finished or the
        bare board. Only the row: picking it would also select the step's parts on the
        board and move the 3D view to that step, which nobody asked for by stepping or by
        clicking a part.
        """
        # Not stale means filled, and filled means built: the panel is never made here.
        if self._guide_stale or self.dock_guide.isHidden() or not self.guide_built:
            return
        tree = self.guide_tree
        blocked = tree.blockSignals(True)
        try:
            tree.clearSelection()
            if index is None or index < 0:
                return
            found = QTreeWidgetItemIterator(tree)
            while found.value() is not None:
                item = found.value()
                if item.data(0, _m().ROLE_STEP_INDEX) == index:
                    item.setSelected(True)
                    tree.setCurrentItem(item)
                    tree.scrollToItem(item)
                    return
                found += 1
        finally:
            tree.blockSignals(blocked)

    def _on_play_toggled(self, playing: bool) -> None:
        if playing:
            # From the beginning when the board is already finished, because "play" on a
            # complete board can only sensibly mean "show me how it got there".
            if self.assembly_slider.value() >= self.assembly_slider.maximum():
                self.assembly_slider.setValue(0)
            self._assembly_timer.start(self.ASSEMBLY_FRAME_MS)
        else:
            self._assembly_timer.stop()
            self._finish_arrival()
        self.act_play.setText(t("Pause") if playing else t("Play"))

    def _on_assembly_tick(self) -> None:
        if self.assembly_slider.value() >= self.assembly_slider.maximum():
            self.act_play.setChecked(False)
            return
        self._move_assembly(self.assembly_slider.value() + 1, arrive=True)
        if self._arrival is None or not self._arrival.running:
            # Nothing came down, so nothing will say it is finished: the old pace.
            self._assembly_timer.start(self.ASSEMBLY_FRAME_MS)

    def _3d_is_live(self) -> bool:
        return self.vtk_widget is not None and self.dock_3d.isVisible()

    #: How long the 3D panel waits after an edit for the next one. Long enough to span a
    #: keyboard repeat, short enough that a single edit still looks immediate.
    REFRESH_3D_AFTER_MS = 150
    _last_3d_ms: float = 0.0

    def _3d_refresh_delay_ms(self) -> int:
        """Adaptive 3D debounce: 150 ms on small boards, up to 450 ms on dense boards."""
        doc = self.bus.document
        items = len(doc.components) + len(doc.conductors)
        if items < 60 and self._last_3d_ms <= 80.0:
            return self.REFRESH_3D_AFTER_MS
        size_delay = 150 + max(0, items - 60) * 2
        time_delay = int(self._last_3d_ms * 2.0) if self._last_3d_ms > 80.0 else 0
        return min(450, max(self.REFRESH_3D_AFTER_MS, size_delay, time_delay))

    def _schedule_3d_refresh(self) -> None:
        """Redraw the 3D board once the edits stop coming -- see ``_3d_refresh_timer``."""
        if not self._3d_is_live():
            self._refresh_3d()  # cheap when nobody is looking: it only marks itself stale
            return
        self._3d_refresh_timer.start(self._3d_refresh_delay_ms())

    def _refresh_3d(self, *, arrive: bool = False) -> None:
        """Re-actor the existing renderer. Deliberately does NOT touch the camera.

        ``arrive`` lowers the step's part into its holes instead of setting it there
        (``ui/arrival.py``). Every other way in -- an edit, a drag of the slider, Step back
        -- draws the step as it is, and drops a drop that was still running: this replaces
        the actors it was moving.

        Marks itself stale and returns immediately when nobody is looking, so a closed panel
        costs nothing per command; ``_on_3d_visibility_changed`` catches up on reopen.
        """
        if self.vtk_widget is None or self._vtk_renderer is None:
            return
        interrupted = self._cancel_arrival()
        if interrupted and self.act_play.isChecked() and not self._assembly_timer.isActive():
            # An edit, the exploded slider or a re-show replaced the actors a drop was
            # moving. Nothing will say it landed, and Play waits for that: so it goes on
            # from here, as it would have after the hold.
            self._assembly_timer.start(self.ARRIVAL_HOLD_MS)
        if not self.dock_3d.isVisible():
            self._3d_stale = True
            return
        # System in front: every board and the cables between them. A build is one
        # board's, so the assembly bar stands down while it is.
        system_wide = self._system_in_front()
        if self._assembly_bar is not None:
            if system_wide and self.act_play.isChecked():
                self.act_play.setChecked(False)
            self._assembly_bar.setEnabled(not system_wide)
        subject = _m().SYSTEM_ENTRY if system_wide else self.bus.board_id
        index = self._assembly_index()
        steps: tuple[GuideStep, ...] = ()
        if index is None:
            document = self.bus.document
            highlight = None
        else:
            steps = self._assembly_steps()
            guide = self._assembly_guide
            assert guide is not None  # _assembly_steps just built it
            document = document_at_step(self.bus.document, guide, index)
            # Nothing is picked out at the bare-board end: there is no step there yet.
            highlight = step_focus(steps[index]) if 0 <= index < len(steps) else None

        t0 = time.perf_counter()
        self._3d_owners.clear()
        self._3d_tinted.clear()
        self._3d_dimmed.clear()
        self._3d_trace_marks.clear()
        from . import view3d

        exploded_mm = view3d.EXPLODED_LIFT_MM if self.act_exploded.isChecked() else 0.0
        if system_wide:
            # Owned by board and by cable: a click here picks what a click on System's
            # drawing picks (``pick_in_3d``).
            view3d.populate_system_renderer(
                self._vtk_renderer,
                self.bus.system_document,
                self.lookup,
                exploded_mm=exploded_mm,
                pin_names=self._pin_names_shown(),
                board_notes=self._board_labels_shown(),
                owners=self._3d_owners,
            )
        else:
            # A part arriving is lowered and a conductor is laid, so what each needs is asked
            # for: only on a step forward, and only on the board as it is (not exploded,
            # where parts are already up in the air).
            step = steps[index] if index is not None and 0 <= index < len(steps) else None
            animate = arrive and exploded_mm <= 0
            lowering = animate and isinstance(step, PartStep)
            laying = animate and isinstance(step, ConductorStep)
            arriving: list[Any] = []
            drawing: list[Any] = []
            spotlight_nets = (
                frozenset(self.scene.highlighted_nets)
                if self._net_spotlight and self.scene.highlighted_nets
                else frozenset()
            )
            if self._3d_bare is None or self._3d_bare[0] is not self._vtk_renderer:
                self._3d_bare = (self._vtk_renderer, view3d.BareBoard())
            view3d.populate_renderer(
                self._vtk_renderer,
                document,
                self.lookup,
                exploded_mm=exploded_mm,
                highlight=highlight,
                pin_names=self._pin_names_shown(),
                board_notes=self._board_labels_shown(),
                xray=self._3d_xray,
                show_ceiling=self._3d_ceiling,
                spotlight_nets=spotlight_nets,
                arriving=arriving if lowering else None,
                drawing=drawing if laying else None,
                owners=self._3d_owners,
                bare=self._3d_bare[1],
            )
            if lowering:
                self._start_arrival(arriving, view3d.pad_z(document.board, "top"))
            elif laying and drawing:
                self._start_drawing(drawing[0])
        if subject != self._3d_subject:
            # Something else is in front -- the System, another board: a request to look at
            # it, as opening the panel is, so it is framed. An edit never gets here.
            view3d.apply_default_camera(self._vtk_renderer, flipped=(self.side == "bottom"))
            self._3d_subject = subject
        self._show_selection_in_3d()
        self.vtk_widget.GetRenderWindow().Render()
        self._last_3d_ms = (time.perf_counter() - t0) * 1000.0
        self._3d_stale = False


    def _pin_names_shown(self) -> bool:
        action = getattr(self, "act_pin_names", None)
        return action is None or action.isChecked()

    def _on_toggle_pin_names(self, show: bool) -> None:
        self.scene.set_show_pin_names(show)
        self._refresh_3d()

    def on_toggle_exploded(self) -> None:
        """Lift the parts off the board, or set them back down.

        The camera is left where it is on purpose, as everywhere else in this view: a
        person who has just framed the corner they care about does not want exploding the
        board to throw that away. The parts rise in place and the leader lines show where
        each one goes back down to.
        """
        self._refresh_3d()

    #: How long the 3D camera takes to swing back to the standard view, or over with a flip.
    CAMERA_3D_MS = 420

    def on_reset_3d_camera(self) -> None:
        """Back to the standard three-quarter view -- swung there, not cut to."""
        self._reset_3d_camera(swing=True)

    def _reset_3d_camera(self, *, swing: bool) -> None:
        """Put the 3D camera at the standard view, swung there if ``swing``."""
        from . import view3d

        self._swing_3d_to(
            lambda ren: view3d.apply_default_camera(ren, flipped=(self.side == "bottom")),
            swing=swing,
        )

    def _swing_3d_to(
        self, apply_pose: Callable[[Any], None], *, swing: bool
    ) -> None:
        """Smoothly orbit the 3D camera to the pose computed by ``apply_pose``.

        Stops any in-flight swing first so a new preset or Reset never fights the old one.
        """
        if self._vtk_renderer is None:
            return
        from . import view3d

        self._stop_3d_camera()
        renderer = self._vtk_renderer
        cam = renderer.GetActiveCamera()
        start = view3d.camera_pose(cam)
        apply_pose(renderer)
        end = view3d.camera_pose(cam)
        widget = self.vtk_widget
        if widget is None:
            return
        duration = motion.duration(self.CAMERA_3D_MS) if swing and widget.isVisible() else 0
        if duration <= 0 or start == end:
            widget.GetRenderWindow().Render()
            return
        curve = QEasingCurve(QEasingCurve.Type.InOutCubic)

        def step(value: object) -> None:
            if self._vtk_renderer is not renderer:
                return
            t = curve.valueForProgress(float(cast(float, value)))
            view3d.set_camera_pose(cam, view3d.pose_between(start, end, t))
            renderer.ResetCameraClippingRange()
            widget.GetRenderWindow().Render()

        animation = QVariantAnimation(cast(QObject, self))
        animation.setDuration(duration)
        animation.setStartValue(0.0)
        animation.setEndValue(1.0)
        animation.valueChanged.connect(step)
        animation.finished.connect(self._stop_3d_camera)
        self._camera_motion = animation
        step(0.0)
        animation.start()

    def _stop_3d_camera(self, *, land: bool = True) -> None:
        """End a swing of the 3D camera: where it was going if ``land``, else where it
        stands, for a hand that has just taken hold of the view."""
        animation, self._camera_motion = self._camera_motion, None
        if animation is None:
            return
        if land and animation.state() == QVariantAnimation.State.Running:
            animation.setCurrentTime(animation.duration())
        animation.stop()
        animation.deleteLater()


    def on_3d_camera_preset(self, preset: str) -> None:
        from . import view3d

        allowed: tuple[view3d.CameraPreset, ...] = ("iso", "top", "bottom", "front", "side")
        chosen: view3d.CameraPreset = preset if preset in allowed else "iso"
        self._swing_3d_to(
            lambda ren: view3d.apply_camera_preset(ren, chosen), swing=True
        )

    def on_toggle_3d_xray(self, on: bool) -> None:
        self._3d_xray = on
        self._refresh_3d()

    def on_toggle_3d_ceiling(self, on: bool) -> None:
        self._3d_ceiling = on
        _m().app_settings().setValue("view/3dCeiling", bool(on))
        self._refresh_3d()

