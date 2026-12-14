from __future__ import annotations

from typing import TYPE_CHECKING

from PyQt5.QtCore import QMetaObject, QRectF, Qt, pyqtSignal
from PyQt5.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
)
from PyQt5.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .. import prompt_stages
from ..backend.client import resolve_arch
from ..localization import translate as _
from ..model.properties import Binding
from ..model.region import RootRegion
from ..model.root import root
from ..prompt_stages import Stage
from ..style import Style, Styles
from ..util import ensure
from . import theme

if TYPE_CHECKING:
    from .style_picker import StylePickerDialog

_colors_dark = ["#4a4580", "#1f5f4e", "#7a3d26", "#713550", "#3d5a80", "#6b5a1f"]
_colors_light = ["#d9d6f7", "#c3ead9", "#f6d3c4", "#f5cfdd", "#cfe0f3", "#efe0b0"]
# Same hues with strong contrast to the fills, for the outline of the selected stage
_outline_dark = ["#afa9ec", "#5dcaa5", "#f0997b", "#ed93b1", "#85b7eb", "#ef9f27"]
_outline_light = ["#534ab7", "#0f6e56", "#993c1d", "#993556", "#185fa5", "#854f0b"]

# Where a change of prompt mostly shows: the first steps settle the layout, the last ones
# only refine texture. Rough guide, it depends on the model and the scheduler.
_zones = [(0.0, _("Composition")), (0.3, _("Shapes")), (0.7, _("Details"))]


def stage_color(index: int):
    colors = _colors_dark if theme.is_dark else _colors_light
    return QColor(colors[index % len(colors)])


def stage_outline_color(index: int):
    colors = _outline_dark if theme.is_dark else _outline_light
    return QColor(colors[index % len(colors)])


class StageTimeline(QWidget):
    """The sampling schedule as a bar, one segment per stage. Clicking a segment selects
    the stage the prompt fields show, the lines between segments are dragged to move
    where a stage starts."""

    stage_selected = pyqtSignal(int)
    start_changed = pyqtSignal(int, float)
    drag_finished = pyqtSignal()

    _margin = 6
    _grab_distance = 6

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._starts: list[float] = []  # stages after the main prompt
        self._steps = 0
        self._skip = 0.0
        self._active = 0
        self._progress = -1.0  # sampler position of the running generation, -1 if none
        self._drag: int | None = None
        self._hover: int | None = None

        fm = QFontMetrics(self.font())
        self._bar_height = fm.height() + 10
        self.setFixedHeight(self._bar_height + fm.height() + 8)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)
        self.setToolTip(
            _(
                "Click a stage to edit its prompt above. Drag the lines to choose where each stage takes over: early steps decide the composition, late ones only details."
            )
        )

    def set_state(self, starts: list[float], steps: int, skip: float, active: int):
        if self._drag is None:  # the dragged value is ahead of the model
            self._starts = list(starts)
        self._steps = steps
        self._skip = skip
        self._active = active
        self.update()

    def set_progress(self, position: float):
        if position != self._progress:
            self._progress = position
            self.update()

    @property
    def is_dragging(self):
        return self._drag is not None

    def _bar_rect(self):
        width = self.width() - 2 * self._margin
        return QRectF(self._margin, 4, max(1, width), self._bar_height)

    def _x(self, value: float):
        r = self._bar_rect()
        return r.left() + value * r.width()

    def _value(self, x: float):
        r = self._bar_rect()
        value = (x - r.left()) / r.width()
        if self._steps > 0:  # snap to whole steps, that is what the sampler sees
            value = round(value * self._steps) / self._steps
        return value

    def _handle_at(self, x: float):
        distances = [(abs(self._x(s) - x), i) for i, s in enumerate(self._starts)]
        near = [d for d in distances if d[0] <= self._grab_distance]
        return min(near)[1] if near else None

    def _segment_at(self, x: float):
        value = (x - self._bar_rect().left()) / self._bar_rect().width()
        return sum(1 for s in self._starts if s <= value)

    def paintEvent(self, a0: QPaintEvent | None):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        bar = self._bar_rect()
        text_color = self.palette().text().color()
        normal_font = self.font()
        bold_font = QFont(normal_font)
        bold_font.setBold(True)

        bounds = [0.0, *self._starts, 1.0]
        segments: list[QRectF] = []
        for i in range(len(bounds) - 1):
            left, right = self._x(bounds[i]), self._x(bounds[i + 1])
            segment = QRectF(left, bar.top(), right - left, bar.height())
            segments.append(segment)
            painter.fillRect(segment, stage_color(i))
            is_active = i == self._active
            painter.setFont(bold_font if is_active else normal_font)
            fm = QFontMetrics(painter.font())
            label = str(i + 1)
            if self._steps > 0:
                long_label = f"{label} · {prompt_stages.to_step(bounds[i], self._steps)}"
                if fm.horizontalAdvance(long_label) + 8 < segment.width():
                    label = long_label
            if fm.horizontalAdvance(label) + 6 < segment.width():
                painter.setPen(text_color)
                painter.drawText(segment.adjusted(5, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, label)
        painter.setFont(normal_font)
        fm = QFontMetrics(normal_font)

        if self._skip > 0:
            skipped = QRectF(bar.left(), bar.top(), self._x(self._skip) - bar.left(), bar.height())
            painter.fillRect(skipped, QColor(theme.base))
            painter.fillRect(skipped, QBrush(QColor(theme.grey), Qt.BrushStyle.BDiagPattern))
            label = _("skipped")
            if fm.horizontalAdvance(label) + 8 < skipped.width():
                painter.setPen(QColor(theme.grey))
                painter.drawText(skipped, Qt.AlignmentFlag.AlignCenter, label)

        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(theme.line_base), 1))
        painter.drawRect(bar)
        if 0 <= self._active < len(segments):  # the stage the prompt fields show
            painter.setPen(QPen(stage_outline_color(self._active), 3))
            painter.drawRect(segments[self._active].adjusted(1.5, 1.5, -1.5, -1.5))

        if self._progress >= 0:  # the part of the schedule the sampler has done
            x = self._x(min(self._progress, 1.0))
            highlight = self.palette().highlight().color()
            done = QRectF(bar.left(), bar.bottom() - 4, x - bar.left(), 4)
            painter.fillRect(done, highlight)
            painter.setPen(QPen(highlight, 2))
            painter.drawLine(int(x), int(bar.top()), int(x), int(bar.bottom()))

        for i, start in enumerate(self._starts):
            x = self._x(start)
            width = 6 if i in (self._drag, self._hover) else 4
            handle = QRectF(x - width / 2, bar.top() - 3, width, bar.height() + 6)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(text_color)
            painter.drawRoundedRect(handle, 2, 2)

        painter.setPen(QColor(theme.grey))
        label_top = bar.bottom() + 3
        for i, (start, label) in enumerate(_zones):
            end = _zones[i + 1][0] if i + 1 < len(_zones) else 1.0
            rect = QRectF(self._x(start), label_top, self._x(end) - self._x(start), fm.height())
            text = fm.elidedText(label, Qt.TextElideMode.ElideRight, int(rect.width()) - 2)
            painter.drawText(rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, text)
        painter.end()

    def mousePressEvent(self, a0: QMouseEvent | None):
        if a0 and a0.button() == Qt.MouseButton.LeftButton:
            x = a0.pos().x()
            self._drag = self._handle_at(x)
            if self._drag is not None:  # dragging a line edits the stage it starts
                self.stage_selected.emit(self._drag + 1)
            elif self._bar_rect().contains(a0.pos().x(), a0.pos().y()):
                self.stage_selected.emit(self._segment_at(x))
            a0.accept()
            self.update()
            return
        super().mousePressEvent(a0)

    def mouseMoveEvent(self, a0: QMouseEvent | None):
        if a0 is None:
            return
        x = a0.pos().x()
        if self._drag is not None:
            value = prompt_stages.clamp_start(self._starts, self._drag, self._value(x))
            if value != self._starts[self._drag]:
                self._starts[self._drag] = value
                self.start_changed.emit(self._drag, value)
                self.update()
            return
        hover = self._handle_at(x)
        if hover != self._hover:
            self._hover = hover
            if hover is not None:
                self.setCursor(Qt.CursorShape.SizeHorCursor)
            else:
                self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.update()

    def mouseReleaseEvent(self, a0: QMouseEvent | None):
        if self._drag is not None:
            self._drag = None
            self.update()
            self.drag_finished.emit()
            return
        super().mouseReleaseEvent(a0)

    def leaveEvent(self, a0):
        if self._hover is not None and self._drag is None:
            self._hover = None
            self.update()
        self.unsetCursor()
        super().leaveEvent(a0)


def _style_icon(style: Style):
    # Most styles leave the architecture on "auto", it comes from the checkpoint
    return theme.checkpoint_icon(resolve_arch(style, root.connection.client_if_connected))


class PromptStagesWidget(QWidget):
    """Prompts which take over from the main prompt part way through sampling. The
    prompt fields above show the stage selected in the timeline, this bar holds the
    timeline and the settings of that stage."""

    _positive_modes = ((True, _("Append")), (False, _("Replace")))
    _negative_modes = (
        ("append", _("Append")),
        ("inherit", _("Inherit")),
        ("replace", _("Replace")),
    )

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._root: RootRegion | None = None
        self._stages: list[Stage] = []
        self._bindings: list[QMetaObject.Connection | Binding] = []

        self._timeline = StageTimeline(self)
        self._timeline.stage_selected.connect(self._select_stage)
        self._timeline.start_changed.connect(self._move_stage)
        self._timeline.drag_finished.connect(self._commit_starts)

        fm = QFontMetrics(self.font())
        self._badge = QLabel(self)
        self._badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._badge.setFixedHeight(fm.height() + 4)
        self._badge.setMinimumWidth(fm.height() + 4)

        self._when = QLabel(self)
        self._when.setStyleSheet(f"color: {theme.grey};")
        self._when.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

        self._positive_label = QLabel(_("Prompt") + ":", self)
        self._positive_mode = QComboBox(self)
        for _value, label in self._positive_modes:
            self._positive_mode.addItem(label)
        self._positive_mode.setToolTip(
            _(
                "Append: the previous stage's prompt and this text. Replace: only this text, the earlier prompt stops."
            )
        )
        self._positive_mode.activated.connect(self._set_positive_mode)

        self._negative_label = QLabel(_("Negative") + ":", self)
        self._negative_mode = QComboBox(self)
        for _value, label in self._negative_modes:
            self._negative_mode.addItem(label)
        self._negative_mode.setToolTip(
            _(
                "Inherit: keep the previous stage's negative prompt. Append: add this stage's negative to it. Replace: use only this stage's negative."
            )
        )
        self._negative_mode.activated.connect(self._set_negative_mode)
        for combo in (self._positive_mode, self._negative_mode):  # may shrink in a narrow docker
            combo.setSizeAdjustPolicy(
                QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
            )
            combo.setMinimumContentsLength(4)

        self._style_label = QLabel(_("Style") + ":", self)
        # Hundreds of styles are common, so a searchable browser rather than a combo box
        self._style = QPushButton(self)
        self._style.setMinimumWidth(60)
        self._style.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self._style.setToolTip(
            _(
                "Sample this stage with the model, LoRAs, sampler and CFG of another style. "
                "The model is swapped at the stage's start, which takes a few seconds; "
                "it must be of the same kind as the main style's (eg. SDXL and Illustrious). "
                "Applies when generating the whole image."
            )
        )
        self._style.clicked.connect(self._open_style_picker)
        self._style_picker: StylePickerDialog | None = None
        self._style_reset = QToolButton(self)
        self._style_reset.setIcon(theme.icon("reset"))
        self._style_reset.setAutoRaise(True)
        self._style_reset.setToolTip(_("Use the style of the previous stage"))
        self._style_reset.clicked.connect(lambda: self._set_style(""))
        Styles.list().changed.connect(self._update_display)
        root.connection.state_changed.connect(self._update_display)  # icons need the models

        self._remove_button = QToolButton(self)
        self._remove_button.setIcon(theme.icon("remove"))
        self._remove_button.setAutoRaise(True)
        self._remove_button.setToolTip(_("Remove this stage"))
        self._remove_button.clicked.connect(self._remove_stage)

        self._add_button = QToolButton(self)
        self._add_button.setText("+ " + _("Stage"))
        self._add_button.setAutoRaise(True)
        self._add_button.setToolTip(_("Add a prompt which takes over later in the sampling"))
        self._add_button.clicked.connect(self._add_stage)

        self._menu = QMenu(self)
        self._live_action = ensure(self._menu.addAction(_("Use Stages in Live")))
        self._live_action.setCheckable(True)
        self._live_action.setToolTip(_("Live preview samples with all stages, not only stage 1"))
        self._live_action.toggled.connect(self._set_live)
        self._copy_action = ensure(
            self._menu.addAction(theme.icon("copy-image"), _("Copy All Prompts"))
        )
        self._copy_action.triggered.connect(self._copy_prompts)
        self._menu_button = QToolButton(self)
        self._menu_button.setIcon(theme.icon("more"))
        self._menu_button.setAutoRaise(True)
        self._menu_button.setToolTip(_("Use the stages in Live, or copy all their prompts"))
        self._menu_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self._menu_button.setMenu(self._menu)
        self._menu_button.setStyleSheet("QToolButton::menu-indicator { image: none; }")

        self._warning = QLabel(self)
        self._warning.setWordWrap(True)
        self._warning.setStyleSheet(f"color: {theme.yellow}; font-style: italic;")
        self._warning.setVisible(False)

        # Two short rows rather than one long one, the docker is often narrow
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(4)
        header.addWidget(self._badge)
        header.addWidget(self._when, 1)
        header.addWidget(self._remove_button)
        header.addWidget(self._add_button)
        header.addWidget(self._menu_button)

        self._modes = QWidget(self)
        modes = QHBoxLayout(self._modes)
        modes.setContentsMargins(0, 0, 0, 0)
        modes.setSpacing(4)
        modes.addWidget(self._positive_label)
        modes.addWidget(self._positive_mode, 1)
        modes.addSpacing(6)
        modes.addWidget(self._negative_label)
        modes.addWidget(self._negative_mode, 1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.setSpacing(2)
        layout.addWidget(self._timeline)
        layout.addLayout(header)
        layout.addWidget(self._modes)

        self._style_row = QWidget(self)
        style_row = QHBoxLayout(self._style_row)
        style_row.setContentsMargins(0, 0, 0, 0)
        style_row.setSpacing(4)
        style_row.addWidget(self._style_label)
        style_row.addWidget(self._style, 1)
        style_row.addWidget(self._style_reset)
        layout.addWidget(self._style_row)
        layout.addWidget(self._warning)

    @property
    def root(self):
        return self._root

    @root.setter
    def root(self, root: RootRegion | None):
        if root is self._root:
            return
        Binding.disconnect_all(self._bindings)
        self._bindings = []
        self._root = root
        if root is not None:
            model = root._model
            self._bindings = [
                root.stages_changed.connect(self._update),
                root.stages_live_changed.connect(self._update_live),
                root.active_stage_changed.connect(self._update),
                root.negative_enabled_changed.connect(self._update),
                root.added.connect(self._update),
                root.removed.connect(self._update),
                model.style_changed.connect(self._update),
                model.strength_changed.connect(self._update),
                model.sampling_position_changed.connect(self._timeline.set_progress),
            ]
            self._timeline.set_progress(model.sampling_position)
            self._update_live()
            self._update()

    def _update_live(self, *_args):
        if self._root is not None:
            self._live_action.setChecked(self._root.stages_live)

    def _set_live(self, checked: bool):
        if self._root is not None:
            self._root.stages_live = checked

    def _copy_prompts(self):
        if self._root is None:
            return
        negative = self._root.negative if self._root.negative_enabled else ""
        stages = prompt_stages.parse(self._root.stages)
        text = prompt_stages.as_text(self._root.positive, negative, stages, self._steps)
        if clipboard := QGuiApplication.clipboard():
            clipboard.setText(text)

    @property
    def _active(self):
        return self._root.active_stage if self._root is not None else 0

    @property
    def _steps(self):
        return self._root._model.style.sampler_steps if self._root is not None else 0

    @property
    def _skip(self):
        return max(0.0, 1.0 - self._root._model.strength) if self._root is not None else 0.0

    def _update(self, *_args):
        if self._root is None:
            return
        if not self._timeline.is_dragging:
            self._stages = prompt_stages.parse(self._root.stages)
        self._update_display()

    def _update_display(self):
        steps, skip, active = self._steps, self._skip, self._active
        starts = [s.start for s in self._stages]
        self._timeline.set_state(starts, steps, skip, active)

        self._badge.setText(f" {active + 1} ")
        self._badge.setStyleSheet(
            f"background-color: {stage_color(active).name()}; border-radius: 3px; font-weight: bold;"
            f" border: 1px solid {stage_outline_color(active).name()};"
        )
        stage = self._stages[active - 1] if 0 < active <= len(self._stages) else None
        start = stage.start if stage is not None else 0.0  # stage 1 starts at the first step
        when = _("from") + f" {round(start * 100)}%"
        if steps > 0:
            when = _("from step") + f" {prompt_stages.to_step(start, steps)}/{steps}"
        self._when.setText(when)
        if stage is not None:
            self._positive_mode.setCurrentIndex(0 if stage.append else 1)
            modes = [m for m, _label in self._negative_modes]
            self._negative_mode.setCurrentIndex(modes.index(stage.negative_mode))
            self._show_style(active)
        # Stage 1 is the main prompt: always there, its modes and style are the main ones
        for widget in (self._remove_button, self._modes, self._style_row):
            widget.setVisible(stage is not None)
        has_negative = self._root is not None and self._root.negative_enabled
        self._negative_label.setVisible(stage is not None and has_negative)
        self._negative_mode.setVisible(stage is not None and has_negative)

        can_add = (
            len(self._stages) + 1 < prompt_stages.max_stages
            and prompt_stages.new_stage_start(self._stages) is not None
        )
        self._add_button.setEnabled(can_add)

        warnings = []
        if self._root is not None and len(self._root) > 0:
            warnings.append(_("Stages only apply while there are no regions."))
        if stage is not None and skip > 0:
            next_start = starts[active] if active < len(starts) else 1.0
            if prompt_stages.skipped(next_start, 1.0 - skip):
                warnings.append(_("This stage lies entirely in the part a refine skips."))
        self._warning.setText(" ".join(warnings))
        self._warning.setVisible(len(warnings) > 0)

    def _select_stage(self, index: int):
        if self._root is not None:
            self._root.active_stage = index

    def _move_stage(self, index: int, start: float):
        self._stages[index] = self._stages[index]._replace(start=start)
        self._update_display()

    def _commit_starts(self):
        if self._root is not None:
            self._root.stages = prompt_stages.to_data(self._stages)

    def _set_positive_mode(self, index: int):
        if self._root is not None:
            self._root.update_edited_stage(append=self._positive_modes[index][0])

    def _set_negative_mode(self, index: int):
        if self._root is not None:
            self._root.update_edited_stage(negative_mode=self._negative_modes[index][0])

    def _inherited_style(self, active: int):
        # A stage without its own style samples with the closest earlier stage's style
        for stage in reversed(self._stages[: active - 1]):
            if stage.style and (style := Styles.list().find(stage.style)):
                return style
        return self._root.model_style if self._root is not None else Styles.list().default

    def _stage_style(self, active: int):
        stage = self._stages[active - 1]
        own = Styles.list().find(stage.style) if stage.style else None
        return own, self._inherited_style(active)

    def _show_style(self, active: int):
        own, inherited = self._stage_style(active)  # a deleted style counts as "same"
        if own is not None:
            self._style.setText(own.name)
            self._style.setIcon(_style_icon(own))
        else:
            self._style.setText(_("Same as stage {number}", number=active))
            self._style.setIcon(_style_icon(inherited))
        self._style_reset.setVisible(own is not None)

    def _open_style_picker(self):
        from .style_picker import StylePickerDialog

        active = self._root.active_stage if self._root is not None else 0
        if not 0 < active <= len(self._stages):
            return
        own, inherited = self._stage_style(active)
        current = own or inherited
        if self._style_picker is None:
            self._style_picker = StylePickerDialog(current, parent=self)
            self._style_picker.setWindowTitle(_("Select Style for Prompt Stage"))
            self._style_picker.style_selected.connect(lambda s: self._set_style(s.filename))
        else:
            self._style_picker.set_current(current)
        self._style_picker.show()
        self._style_picker.raise_()
        self._style_picker.activateWindow()

    def _set_style(self, filename: str):
        if self._root is not None:
            self._root.update_edited_stage(style=filename)

    def _add_stage(self):
        if self._root is None:
            return
        stages = prompt_stages.parse(self._root.stages)
        start = prompt_stages.new_stage_start(stages)
        if start is None or len(stages) + 1 >= prompt_stages.max_stages:
            return
        if (steps := self._steps) > 0:
            start = round(start * steps) / steps
        starts = [*(s.start for s in stages), start]
        start = prompt_stages.clamp_start(starts, len(stages), start)
        stages.append(Stage(start))
        self._root.stages = prompt_stages.to_data(stages)
        self._root.active_stage = len(stages)

    def _remove_stage(self):
        if self._root is None or self._active == 0:
            return
        stages = prompt_stages.parse(self._root.stages)
        index = self._active - 1
        if index < len(stages):
            del stages[index]
            self._root.active_stage = index  # the stage before it
            self._root.stages = prompt_stages.to_data(stages)
