"""Type-ahead code picker for the ``Ctrl+K`` workflow (Tier A A5/A6; UX_WORKFLOWS section 2).

The picker lists codable codes with recently applied codes first, filters them as the person types and lets Enter apply
the selected code. When the typed text matches no existing code, the list offers creating and applying a new root code
with that exact name (the application command validates it and reports a content-free refusal if invalid).

The dialog is pure UI: it receives ``CodeNode`` values, returns an immutable ``CodePick`` and performs no I/O. Source is
pure ASCII; no stylesheets or translations are used.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

from aspicioqda.app.queries import CodeNode
from aspicioqda.domain.ids import CodeId
from aspicioqda.ui import messages, theme
from aspicioqda.ui.code_tree import code_label
from aspicioqda.ui.layout_utils import fit_dialog_to_screen

PICK_ROLE: Final = Qt.ItemDataRole.UserRole + 1


@dataclass(frozen=True, slots=True)
class ExistingCodePick:
    code_id: CodeId


@dataclass(frozen=True, slots=True)
class NewCodePick:
    name: str


type CodePick = ExistingCodePick | NewCodePick


def code_picker_name_is_blank(name: str) -> bool:
    """Whether ``name`` is empty or whitespace-only (no new code may be offered or accepted for it)."""
    return not name or all(char.isspace() for char in name)


class CodePickerDialog(QDialog):
    """Type-ahead picker over codable codes; returns ``ExistingCodePick`` or ``NewCodePick``."""

    def __init__(
        self,
        parent: QWidget | None,
        nodes: tuple[CodeNode, ...],
        recent_ids: tuple[CodeId, ...] = (),
    ) -> None:
        super().__init__(parent)
        self.setObjectName("codePickerDialog")
        self.setWindowTitle(messages.CODE_PICKER_TITLE)
        self.setAccessibleName(messages.CODE_PICKER_TITLE)
        self.setModal(True)
        self._pick: CodePick | None = None
        self._recent_ids = tuple(recent_ids)
        self._by_id = {node.code_id: node for node in nodes if node.is_codable}
        paths = _paths(nodes)
        ordered: list[CodeNode] = []
        seen: set[CodeId] = set()
        for code_id in recent_ids:
            node = self._by_id.get(code_id)
            if node is not None and code_id not in seen:
                ordered.append(node)
                seen.add(code_id)
        for node in nodes:
            if node.is_codable and node.code_id not in seen:
                ordered.append(node)
                seen.add(node.code_id)
        self._ordered = tuple(ordered)
        self._paths = paths

        heading = QLabel(messages.CODE_PICKER_HEADING)
        heading.setObjectName("codePickerHeading")
        heading.setWordWrap(True)
        help_label = QLabel(messages.CODE_PICKER_HELP)
        help_label.setObjectName("codePickerHelp")
        help_label.setWordWrap(True)
        self.search_edit = QLineEdit()
        self.search_edit.setObjectName("codePickerSearch")
        self.search_edit.setAccessibleName(messages.CODE_PICKER_SEARCH_ACCESSIBLE)
        self.search_edit.textChanged.connect(self._rebuild)
        self.search_edit.returnPressed.connect(self._accept_choice)
        self.code_list = QListWidget()
        self.code_list.setObjectName("codePickerList")
        self.code_list.setAccessibleName(messages.CODE_PICKER_LIST_ACCESSIBLE)
        self.code_list.currentItemChanged.connect(lambda *_args: self._sync_apply())
        self.code_list.itemActivated.connect(lambda _item: self._accept_choice())
        self.validation_label = QLabel("")
        self.validation_label.setObjectName("codePickerValidation")
        self.validation_label.setWordWrap(True)
        self.validation_label.setVisible(False)
        buttons = QDialogButtonBox()
        self.apply_button = buttons.addButton(messages.CODE_PICKER_APPLY, QDialogButtonBox.ButtonRole.AcceptRole)
        self.cancel_button = buttons.addButton(messages.CODE_PICKER_CANCEL, QDialogButtonBox.ButtonRole.RejectRole)
        self.apply_button.clicked.connect(self._accept_choice)
        self.cancel_button.clicked.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(heading)
        layout.addWidget(help_label)
        layout.addWidget(self.search_edit)
        layout.addWidget(self.code_list, 1)
        layout.addWidget(self.validation_label)
        layout.addWidget(buttons)
        self._rebuild("")
        fit_dialog_to_screen(self, QSize(520, 380), minimum=QSize(360, 240))
        self.search_edit.setFocus(Qt.FocusReason.OtherFocusReason)

    def pick(self) -> CodePick | None:
        return self._pick

    def _rebuild(self, text: str) -> None:
        blank = code_picker_name_is_blank(text)
        query = "" if blank else text.casefold()
        matches: list[tuple[QListWidgetItem, CodePick]] = []
        exact_row: int | None = None
        palette = self.palette()
        dpr = self.devicePixelRatioF()
        for node in self._ordered:
            path = self._paths.get(node.code_id, node.name)
            if query and query not in node.name.casefold() and query not in path.casefold():
                continue
            recent = messages.CODE_PICKER_RECENT_SUFFIX if node.code_id in self._recent_ids else ""
            label = f"{'  ' * node.depth}{code_label(node)}{recent}"
            item = QListWidgetItem(label)
            item.setIcon(theme.code_swatch(node.color, palette, dpr))
            pick: CodePick = ExistingCodePick(node.code_id)
            item.setData(PICK_ROLE, pick)
            item.setToolTip(path)
            if text and node.name == text and exact_row is None:
                exact_row = len(matches)
            matches.append((item, pick))
        if not blank and exact_row is None:
            item = QListWidgetItem(messages.code_picker_new_label(text))
            pick = NewCodePick(text)
            item.setData(PICK_ROLE, pick)
            matches.append((item, pick))
        self.code_list.blockSignals(True)
        self.code_list.clear()
        for item, _pick in matches:
            self.code_list.addItem(item)
        selected_row = -1
        if matches:
            selected_row = exact_row if exact_row is not None else 0
            self.code_list.setCurrentRow(selected_row)
        self.code_list.blockSignals(False)
        self._sync_apply()

    def _sync_apply(self) -> None:
        self.apply_button.setEnabled(self.code_list.currentRow() >= 0)

    def _accept_choice(self) -> None:
        row = self.code_list.currentRow()
        if row < 0:
            self._show_validation(messages.code_picker_no_selection())
            return
        item = self.code_list.item(row)
        data = item.data(PICK_ROLE)
        if isinstance(data, ExistingCodePick):
            self._pick = data
            self.accept()
            return
        if isinstance(data, NewCodePick):
            if code_picker_name_is_blank(data.name):
                self._show_validation(messages.CODE_PICKER_WHITESPACE_NAME)
                return
            self._pick = data
            self.accept()
            return
        self._show_validation(messages.code_picker_no_selection())

    def _show_validation(self, text: str) -> None:
        self.validation_label.setText(text)
        self.validation_label.setVisible(bool(text))


def _paths(nodes: tuple[CodeNode, ...]) -> dict[CodeId, str]:
    by_id = {node.code_id: node for node in nodes}
    result: dict[CodeId, str] = {}
    for node in nodes:
        names: list[str] = []
        current: CodeNode | None = node
        seen: set[CodeId] = set()
        while current is not None and current.code_id not in seen:
            seen.add(current.code_id)
            names.append(current.name)
            current = None if current.parent_id is None else by_id.get(current.parent_id)
        names.reverse()
        result[node.code_id] = " > ".join(names)
    return result
