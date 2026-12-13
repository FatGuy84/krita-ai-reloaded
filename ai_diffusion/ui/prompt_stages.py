from __future__ import annotations

from PyQt5.QtCore import QMetaObject, QObject, QRectF, Qt, pyqtSignal
from PyQt5.QtGui import QBrush, QColor, QFontMetrics, QMouseEvent, QPainter, QPaintEvent, QPen
from PyQt5.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .. import prompt_stages
from ..localization import translate as _
from ..model.properties import Binding
from ..model.region import RootRegion
from ..prompt_stages import Stage
from . import theme
from .widget import TextPromptWidget

_colors_dark = ["#4a4580", "#1f5f4e", "#7a3d26", "#713550", "#3d5a80", "#6b5a1f"]
_colors_light = ["#d9d6f7", "#c3ead9", "#f6d3c4", "#f5cfdd", "#cfe0f3", "#efe0b0"]

# Where a change of prompt mostly shows: the first steps settle the layout, the last ones
# only refine texture. Rough guide, it depends on the model and the scheduler.
_zones = [(0.0, _("Composition")), (0.3, _("Shapes")), (0.7, _("Details"))]


def stage_color(index: int):
    colors = _colors_dark if theme.is_dark else _colors_light
    return QColor(colors[index % len(colors)])


class StageTimeline(QWidget):
    """The sampling schedule as a bar, one segment per stage. The lines between the
    segments are dragged to move where a stage starts."""

    start_changed = pyqtSignal(int, float)
    drag_finished = pyqtSignal()

    _margin = 6
    _grab_distance = 6

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._starts: list[float] = []  # stages after the main prompt
        self._steps = 0
        self._skip = 0.0
        self._drag: int | None = None
        self._hover: int | None = None

        fm = QFontMetrics(self.font())
        self._bar_height = fm.height() + 8
        self.setFixedHeight(self._bar_height + fm.height() + 6)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)
        self.setToolTip(
            _(
                "Drag the lines to choose where each stage takes over. Early steps decide the composition, late ones only details."
            )
        )

    def set_state(self, starts: list[float], steps: int, skip: float):
        if self._drag is None:  # the dragged value is ahead of the model
            self._starts = list(starts)
        self._steps = steps
        self._skip = skip
        self.update()

    @property
    def is_dragging(self):
        return self._drag is not None

    def _bar_rect(self):
        width = self.width() - 2 * self._margin
        return QRectF(self._margin, 1, max(1, width), self._bar_height)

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

    def paintEvent(self, a0: QPaintEvent | None):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        bar = self._bar_rect()
        text_color = self.palette().text().color()
        fm = QFontMetrics(self.font())

        bounds = [0.0, *self._starts, 1.0]
        for i in range(len(bounds) - 1):
            left, right = self._x(bounds[i]), self._x(bounds[i + 1])
            segment = QRectF(left, bar.top(), right - left, bar.height())
            painter.fillRect(segment, stage_color(i))
            label = str(i + 1)
            if self._steps > 0 and i > 0:
                long_label = f"{label} · {prompt_stages.to_step(bounds[i], self._steps)}"
                if fm.horizontalAdvance(long_label) + 8 < segment.width():
                    label = long_label
            if fm.horizontalAdvance(label) + 6 < segment.width():
                painter.setPen(text_color)
                text_rect = segment.adjusted(5, 0, 0, 0)
                painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter, label)

        if self._skip > 0:
            skipped = QRectF(bar.left(), bar.top(), self._x(self._skip) - bar.left(), bar.height())
            painter.fillRect(skipped, QColor(theme.base))
            hatch = QColor(theme.grey)
            painter.fillRect(skipped, QBrush(hatch, Qt.BrushStyle.BDiagPattern))
            label = _("skipped")
            if fm.horizontalAdvance(label) + 8 < skipped.width():
                painter.setPen(QColor(theme.grey))
                painter.drawText(skipped, Qt.AlignmentFlag.AlignCenter, label)

        painter.setPen(QPen(QColor(theme.line_base), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(bar)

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
            self._drag = self._handle_at(a0.pos().x())
            if self._drag is not None:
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
            cursor = (
                Qt.CursorShape.SizeHorCursor if hover is not None else Qt.CursorShape.ArrowCursor
            )
            self.setCursor(cursor)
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
            self.unsetCursor()
            self.update()
        super().leaveEvent(a0)


class StageRow(QWidget):
    changed = pyqtSignal()
    remove_requested = pyqtSignal(QWidget)

    _modes = ((True, _("Append")), (False, _("Replace")))

    def __init__(self, stage: Stage, number: int, parent: QWidget | None = None):
        super().__init__(parent)
        self.stage = stage

        fm = QFontMetrics(self.font())
        size = fm.height() + 4
        self._number = QLabel(str(number), self)
        self._number.setFixedSize(size, size)
        self._number.setAlignment(Qt.AlignmentFlag.AlignCenter)
        color = stage_color(number - 1).name()
        self._number.setStyleSheet(
            f"background-color: {color}; border-radius: {size // 2}px; font-weight: bold;"
        )

        self.prompt = TextPromptWidget(line_count=2, parent=self)
        self.prompt.setFrameStyle(QFrame.Shape.StyledPanel)
        self.prompt.text = stage.text
        self.prompt.text_changed.connect(self._update_text)

        self._when = QLabel(self)
        self._when.setStyleSheet(f"color: {theme.grey};")

        self._mode = QComboBox(self)
        for _append, label in self._modes:
            self._mode.addItem(label)
        self._mode.setCurrentIndex(0 if stage.append else 1)
        self._mode.setToolTip(
            _(
                "Append: the previous stage's prompt and this text. Replace: only this text, the earlier prompt stops."
            )
        )
        self._mode.currentIndexChanged.connect(self._update_mode)

        self._remove = QToolButton(self)
        self._remove.setIcon(theme.icon("remove"))
        self._remove.setAutoRaise(True)
        self._remove.setToolTip(_("Remove this stage"))
        self._remove.clicked.connect(lambda: self.remove_requested.emit(self))

        self._warning = QLabel(_("Lies entirely in the part a refine skips, has no effect"), self)
        self._warning.setStyleSheet(f"color: {theme.yellow}; font-style: italic;")
        self._warning.setWordWrap(True)
        self._warning.setVisible(False)

        side = QVBoxLayout()
        side.setContentsMargins(0, 0, 0, 0)
        side.setSpacing(2)
        side.addWidget(self._when)
        side.addWidget(self._mode)
        side.addStretch(1)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(4)
        top.addWidget(self._number, 0, Qt.AlignmentFlag.AlignTop)
        top.addWidget(self.prompt, 1)
        top.addLayout(side)
        top.addWidget(self._remove, 0, Qt.AlignmentFlag.AlignTop)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 2, 0, 2)
        layout.setSpacing(1)
        layout.addLayout(top)
        layout.addWidget(self._warning)
        self._update_placeholder()

    def update_state(self, steps: int, is_skipped: bool):
        when = _("from") + f" {round(self.stage.start * 100)}%"
        if steps > 0:
            step = prompt_stages.to_step(self.stage.start, steps)
            when = _("from step") + f" {step}/{steps}"
            self._when.setToolTip(f"{round(self.stage.start * 100)}%")
        self._when.setText(when)
        self._warning.setVisible(is_skipped)

    def _update_text(self, text: str):
        self.stage = self.stage._replace(text=text)
        self.changed.emit()

    def _update_mode(self, index: int):
        self.stage = self.stage._replace(append=self._modes[index][0])
        self._update_placeholder()
        self.changed.emit()

    def _update_placeholder(self):
        if self.stage.append:
            self.prompt.setPlaceholderText(_("Added to the prompt from here on"))
        else:
            self.prompt.setPlaceholderText(_("Replaces the prompt from here on"))


class PromptStagesWidget(QWidget):
    """Prompts which take over from the main prompt part way through sampling. The main
    prompt above is stage 1, the rows here are the stages which follow it."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._root: RootRegion | None = None
        self._stages: list[Stage] = []
        self._rows: list[StageRow] = []
        self._bindings: list[QMetaObject.Connection | Binding] = []
        self._committing = False

        self._timeline = StageTimeline(self)
        self._timeline.start_changed.connect(self._move_stage)
        self._timeline.drag_finished.connect(self._commit)

        self._add_button = QToolButton(self)
        self._add_button.setText("+ " + _("Stage"))
        self._add_button.setAutoRaise(True)
        self._add_button.setToolTip(_("Add a prompt which takes over later in the sampling"))
        self._add_button.clicked.connect(self._add_stage)

        self._hint = QLabel(self)
        self._hint.setWordWrap(True)
        self._hint.setStyleSheet(f"color: {theme.grey}; font-style: italic;")

        self._regions_warning = QLabel(
            _("Stages only apply while there are no regions, regions keep their prompt."), self
        )
        self._regions_warning.setWordWrap(True)
        self._regions_warning.setStyleSheet(f"color: {theme.yellow}; font-style: italic;")
        self._regions_warning.setVisible(False)

        footer = QHBoxLayout()
        footer.setContentsMargins(0, 0, 0, 0)
        footer.addWidget(self._hint, 1)
        footer.addWidget(self._add_button)

        self._rows_layout = QVBoxLayout()
        self._rows_layout.setContentsMargins(0, 0, 0, 0)
        self._rows_layout.setSpacing(0)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 2)
        layout.setSpacing(2)
        layout.addWidget(self._timeline)
        layout.addLayout(self._rows_layout)
        layout.addWidget(self._regions_warning)
        layout.addLayout(footer)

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
                root.stages_changed.connect(self._load),
                root.added.connect(self._update_regions_warning),
                root.removed.connect(self._update_regions_warning),
                model.style_changed.connect(self._update_state),
                model.strength_changed.connect(self._update_state),
            ]
            self._load(root.stages)
            self._update_regions_warning()

    def _load(self, data: list):
        if self._committing:
            return
        stages = prompt_stages.parse(data)
        if stages != self._stages or len(self._rows) != len(stages):
            self._stages = stages
            self._rebuild()

    def _rebuild(self):
        for row in self._rows:
            self._rows_layout.removeWidget(row)
            row.deleteLater()
        self._rows = []
        for i, stage in enumerate(self._stages):
            row = StageRow(stage, i + 2, self)
            row.changed.connect(self._row_changed)
            row.remove_requested.connect(self._remove_stage)
            self._rows_layout.addWidget(row)
            self._rows.append(row)
        self._update_state()

    @property
    def _steps(self):
        if self._root is None:
            return 0
        return self._root._model.style.sampler_steps

    @property
    def _skip(self):
        if self._root is None:
            return 0.0
        return max(0.0, 1.0 - self._root._model.strength)

    def _update_state(self, *_args):
        steps, skip = self._steps, self._skip
        starts = [s.start for s in self._stages]
        self._timeline.set_state(starts, steps, skip)
        for i, row in enumerate(self._rows):
            next_start = starts[i + 1] if i + 1 < len(starts) else 1.0
            row.update_state(steps, skip > 0 and prompt_stages.skipped(next_start, 1.0 - skip))
        can_add = (
            len(self._stages) + 1 < prompt_stages.max_stages
            and prompt_stages.new_stage_start(self._stages) is not None
        )
        self._add_button.setEnabled(can_add)
        if len(self._stages) == 0:
            self._hint.setText(_("The prompt above is stage 1. Add a stage to change it later on."))
        else:
            self._hint.setText(_("Stage 1 is the prompt above."))

    def _update_regions_warning(self, *_args):
        self._regions_warning.setVisible(self._root is not None and len(self._root) > 0)

    def _move_stage(self, index: int, start: float):
        self._stages[index] = self._stages[index]._replace(start=start)
        self._rows[index].stage = self._stages[index]
        self._update_state()

    def _row_changed(self):
        self._stages = [row.stage for row in self._rows]
        self._update_state()
        self._commit()

    def _add_stage(self):
        start = prompt_stages.new_stage_start(self._stages)
        if start is None or len(self._stages) + 1 >= prompt_stages.max_stages:
            return
        steps = self._steps
        if steps > 0:
            start = round(start * steps) / steps
        start = prompt_stages.clamp_start(
            [*(s.start for s in self._stages), start], len(self._stages), start
        )
        self._stages.append(Stage(start, "", True))
        self._rebuild()
        self._commit()
        self._rows[-1].prompt.setFocus()

    def _remove_stage(self, row: QObject):
        index = self._rows.index(row)  # type: ignore[arg-type]
        del self._stages[index]
        self._rebuild()
        self._commit()

    def _commit(self):
        if self._root is None or self._timeline.is_dragging:
            return
        self._committing = True
        try:
            self._root.stages = prompt_stages.to_data(self._stages)
        finally:
            self._committing = False
