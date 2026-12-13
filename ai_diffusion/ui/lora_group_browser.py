from __future__ import annotations

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QGuiApplication
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QDoubleSpinBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..localization import translate as _
from ..lora_groups import (
    LoraGroupEntry,
    clean_name,
    delete_group,
    format_group,
    group_exists,
    group_names,
    load_group,
    parse_group,
    rename_group,
    save_group,
)
from ..model.root import root
from ..settings import settings
from ..wildcards import WildcardLibrary
from . import theme
from .wildcard_picker import _move_to_trash

_min_strength, _max_strength = -2.0, 3.0
_col_name, _col_strength, _col_triggers, _col_remove = range(4)


class LoraGroupBrowser(QWidget):
    """Saved LoRA groups - one tab of LoraPickerDialog. Each group is a few LoRAs with
    their own strengths, stored as a one-line wildcard (see lora_groups). Edits are
    saved right away."""

    def __init__(self, library, parent: QWidget | None = None):
        super().__init__(parent)
        self._library = library  # LoraBrowser, for the LoRAs selected there
        self._entries: list[LoraGroupEntry] = []
        self._current: str | None = None

        # ── left: the groups ──
        self._list = QListWidget(self)
        self._list.currentTextChanged.connect(self._select)

        self._new_btn = QPushButton(_("New from Library…"), self)
        self._new_btn.setToolTip(
            _("Make a group of the LoRAs selected in the Library tab, at the strength set there")
        )
        self._new_btn.clicked.connect(self.new_from_library)  # type: ignore (slot returns bool)
        self._rename_btn = QPushButton(_("Rename…"), self)
        self._rename_btn.clicked.connect(self._rename)
        self._delete_btn = QPushButton(_("Delete"), self)
        self._delete_btn.clicked.connect(self._delete)

        list_buttons = QHBoxLayout()
        list_buttons.addWidget(self._rename_btn)
        list_buttons.addWidget(self._delete_btn)
        left_layout = QVBoxLayout()
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.addWidget(self._list, 1)
        left_layout.addWidget(self._new_btn)
        left_layout.addLayout(list_buttons)
        left = QWidget(self)
        left.setLayout(left_layout)

        # ── right: the LoRAs of the selected group ──
        self._table = QTableWidget(0, 4, self)
        self._table.setHorizontalHeaderLabels([_("LoRA"), _("Strength"), _("Trigger words"), ""])
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header = self._table.horizontalHeader()
        if header is not None:
            mode = QHeaderView.ResizeMode
            header.setSectionResizeMode(_col_name, mode.ResizeToContents)
            header.setSectionResizeMode(_col_strength, mode.ResizeToContents)
            header.setSectionResizeMode(_col_triggers, mode.Stretch)
            header.setSectionResizeMode(_col_remove, mode.ResizeToContents)
        if (vertical := self._table.verticalHeader()) is not None:
            vertical.setVisible(False)

        self._text = QLabel(self)
        self._text.setWordWrap(True)
        self._text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._text.setStyleSheet(f"color: {theme.grey}; font-family: monospace;")

        self._add_btn = QPushButton(_("Add LoRAs Selected in Library"), self)
        self._add_btn.setToolTip(_("Add the LoRAs selected in the Library tab to this group"))
        self._add_btn.clicked.connect(self._add_from_library)
        self._insert_btn = QPushButton(_("Add to Prompt"), self)
        self._insert_btn.clicked.connect(self._add_to_prompt)
        self._copy_btn = QPushButton(_("Copy"), self)
        self._copy_btn.clicked.connect(self._copy)

        hint = QLabel(_("In a prompt:") + " __lora-groups/name__", self)
        hint.setStyleSheet(f"color: {theme.grey}; font-style: italic;")

        right_buttons = QHBoxLayout()
        right_buttons.addWidget(self._add_btn)
        right_buttons.addStretch(1)
        right_buttons.addWidget(self._insert_btn)
        right_buttons.addWidget(self._copy_btn)
        right_layout = QVBoxLayout()
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.addWidget(self._table, 1)
        right_layout.addWidget(self._text)
        right_layout.addWidget(hint)
        right_layout.addLayout(right_buttons)
        right = QWidget(self)
        right.setLayout(right_layout)

        splitter = QSplitter(Qt.Orientation.Horizontal, self)
        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([200, 600])

        layout = QVBoxLayout()
        layout.addWidget(splitter)
        self.setLayout(layout)
        self.reload()

    def reload(self, select: str | None = None):
        """Re-reads the groups, they may have been saved from the prompt's LoRA menu."""
        WildcardLibrary.instance().reload()
        select = select or self._current
        self._list.blockSignals(True)
        self._list.clear()
        self._list.addItems(group_names())
        self._list.blockSignals(False)
        found = self._list.findItems(select or "", Qt.MatchFlag.MatchExactly) if select else []
        if found:
            self._list.setCurrentItem(found[0])
        elif self._list.count() > 0:
            self._list.setCurrentRow(0)
        item = self._list.currentItem()
        self._select(item.text() if item else "")

    def _select(self, name: str):
        self._current = name or None
        text = load_group(name) if name else None
        self._entries = parse_group(text) if text else []
        self._fill_table()

    def _fill_table(self):
        has_group = self._current is not None
        for widget in (self._rename_btn, self._delete_btn, self._add_btn):
            widget.setEnabled(has_group)
        self._insert_btn.setEnabled(bool(self._entries))
        self._copy_btn.setEnabled(bool(self._entries))
        self._text.setText(format_group(self._entries))
        self._table.setRowCount(len(self._entries))
        for row, entry in enumerate(self._entries):
            name = QLabel(entry.name, self._table)
            name.setContentsMargins(4, 0, 8, 0)
            self._table.setCellWidget(row, _col_name, name)
            self._table.setCellWidget(row, _col_strength, self._strength_widget(entry))

            triggers = QLineEdit(entry.triggers, self._table)
            triggers.setFrame(False)
            triggers.setPlaceholderText(_("none"))
            triggers.editingFinished.connect(
                lambda e=entry, w=triggers: self._set_triggers(e, w.text())
            )
            self._table.setCellWidget(row, _col_triggers, triggers)

            remove = QToolButton(self._table)
            remove.setIcon(theme.icon("remove"))
            remove.setAutoRaise(True)
            remove.setToolTip(_("Remove this LoRA from the group"))
            remove.setEnabled(len(self._entries) > 1)  # an empty file is no group at all
            remove.clicked.connect(lambda _checked, e=entry: self._remove(e))
            self._table.setCellWidget(row, _col_remove, remove)

    def _strength_widget(self, entry: LoraGroupEntry) -> QWidget:
        try:
            value = float(entry.strength) if entry.strength else 1.0
        except ValueError:  # a wildcard like [[0.4|0.6]] stays text
            edit = QLineEdit(entry.strength, self._table)
            edit.setFrame(False)
            edit.editingFinished.connect(lambda: self._set_strength(entry, edit.text().strip()))
            return edit
        spin = QDoubleSpinBox(self._table)
        spin.setRange(_min_strength, _max_strength)
        spin.setSingleStep(0.05)
        spin.setDecimals(2)
        spin.setFrame(False)
        spin.setValue(value)
        spin.valueChanged.connect(lambda v: self._set_strength(entry, _format_strength(v)))
        return spin

    # ── edits, all saved right away ──

    def _store(self):
        if self._current and self._entries:
            save_group(self._current, format_group(self._entries))
        self._text.setText(format_group(self._entries))

    def _set_strength(self, entry: LoraGroupEntry, value: str):
        if value and value != entry.strength:
            entry.strength = value
            self._store()

    def _set_triggers(self, entry: LoraGroupEntry, text: str):
        text = text.strip(" ,")
        if text != entry.triggers:
            entry.triggers = text
            entry.block = bool(text) and (entry.block or settings.lora_trigger_blocks)
            self._store()

    def _remove(self, entry: LoraGroupEntry):
        if len(self._entries) > 1:
            self._entries.remove(entry)
            self._store()
            self._fill_table()

    def _library_entries(self) -> list[LoraGroupEntry]:
        return parse_group(", ".join(self._library.selected_entries()))

    def _add_from_library(self):
        if not (added := self._library_entries()):
            QMessageBox.information(self, _("LoRA Groups"), _("Select LoRAs in the Library tab."))
            return
        self._entries += added
        self._store()
        self._fill_table()

    def new_from_library(self) -> bool:
        entries = self._library_entries()
        if not entries:
            QMessageBox.information(self, _("LoRA Groups"), _("Select LoRAs in the Library tab."))
            return False
        name, ok = QInputDialog.getText(self, _("New LoRA Group"), _("Group name:"))
        if not ok or not clean_name(name):
            return False
        if group_exists(name) and not self._confirm_replace(name):
            return False
        if not save_group(name, format_group(entries)):
            QMessageBox.warning(self, _("LoRA Groups"), _("Could not save the group."))
            return False
        self.reload(select=clean_name(name))
        return True

    def _confirm_replace(self, name: str):
        answer = QMessageBox.question(
            self,
            _("LoRA Groups"),
            _("A group named '{name}' exists already. Replace it?").format(name=clean_name(name)),
        )
        return answer == QMessageBox.StandardButton.Yes

    def _rename(self):
        if not self._current:
            return
        name, ok = QInputDialog.getText(
            self, _("Rename LoRA Group"), _("Group name:"), text=self._current
        )
        if not ok or not clean_name(name) or clean_name(name) == self._current:
            return
        if rename_group(self._current, name):
            self.reload(select=clean_name(name))
        else:
            QMessageBox.warning(
                self, _("LoRA Groups"), _("Could not rename - that name may be taken already.")
            )

    def _delete(self):
        if not self._current:
            return
        answer = QMessageBox.question(
            self, _("LoRA Groups"), _("Delete the group '{name}'?").format(name=self._current)
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        delete_group(self._current, _move_to_trash)
        self._current = None
        self.reload()

    def _add_to_prompt(self):
        model = root.active_model
        if model is None or not self._entries:
            return
        region = model.regions.active_or_root
        current = region.prompt_text.rstrip()
        region.prompt_text = current + ("\n" if current else "") + format_group(self._entries)

    def _copy(self):
        if clipboard := QGuiApplication.clipboard():
            clipboard.setText(format_group(self._entries))


def _format_strength(value: float):
    return f"{value:.2f}".rstrip("0").rstrip(".") or "0"
