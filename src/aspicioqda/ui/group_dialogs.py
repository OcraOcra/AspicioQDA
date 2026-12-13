"""Dialogs of the document-group workflow (Stage A7.3): a name and description form, and a checkable member list.

Both only collect input; the commands validate again, so what these dialogs show is a convenience, never the
guarantee. The name form disables its confirmation button while the name breaks the policy of ``domain.groups`` and
says why, in Spanish, without ever changing what was typed.
"""

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from aspicioqda.domain.errors import ValidationError
from aspicioqda.domain.groups import check_group_name
from aspicioqda.ui import accessibility, messages
from aspicioqda.ui.layout_utils import fit_dialog_to_screen


class GroupFormDialog(QDialog):
    """Name and description of one group; **Guardar** stays disabled while the name is not acceptable."""

    def __init__(self, parent: QWidget | None, title: str, name: str, description: str) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setAccessibleName(title)
        self.setObjectName("groupForm")
        self.name_edit = QLineEdit(name)
        self.name_edit.setObjectName("groupName")
        self.name_edit.setAccessibleName(messages.GROUP_FORM_NAME_ACCESSIBLE)
        self.description_edit = QPlainTextEdit(description)
        self.description_edit.setObjectName("groupDescription")
        self.description_edit.setAccessibleName(messages.GROUP_FORM_DESCRIPTION_ACCESSIBLE)
        self.description_edit.setTabChangesFocus(True)
        self.hint = QLabel("")
        self.hint.setObjectName("groupNameHint")
        self.hint.setWordWrap(True)
        self._validation_announcer = accessibility.ValidationAnnouncer(self.hint, self)
        name_label = QLabel("Nombre:")
        name_label.setBuddy(self.name_edit)
        desc_label = QLabel("Descripci\u00f3n (opcional):")
        desc_label.setBuddy(self.description_edit)
        form = QFormLayout(self)
        form.addRow(name_label, self.name_edit)
        form.addRow("", self.hint)
        form.addRow(desc_label, self.description_edit)
        self.buttons = QDialogButtonBox()
        self.save = self.buttons.addButton("Guardar", QDialogButtonBox.ButtonRole.AcceptRole)
        self.buttons.addButton("Cancelar", QDialogButtonBox.ButtonRole.RejectRole)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        form.addRow(self.buttons)
        self.name_edit.textChanged.connect(self._validate)
        self._validate()
        self._validation_announcer.reset(self.hint.text())
        hint = self.sizeHint()
        fit_dialog_to_screen(self, QSize(max(420, hint.width()), max(280, hint.height())), minimum=QSize(320, 200))

    def _validate(self) -> None:
        try:
            check_group_name(self.name_edit.text())
        except ValidationError as exc:
            text = messages.group_name_text(str(exc.detail.get("reason", "")))
            self.hint.setText(text)
            self.name_edit.setAccessibleDescription(text)
            self.save.setEnabled(False)
            self._validation_announcer.notify(text)
        else:
            self.hint.setText("")
            self.name_edit.setAccessibleDescription("")
            self.save.setEnabled(True)
            self._validation_announcer.notify("")

    def values(self) -> tuple[str, str]:
        """The name and the description exactly as typed (never trimmed or normalized)."""
        return self.name_edit.text(), self.description_edit.toPlainText()


class GroupMembersDialog(QDialog):
    """The project's documents with a check box each; the checked ones are the group's members."""

    def __init__(
        self, parent: QWidget | None, group_name: str, labels: tuple[str, ...], checked: frozenset[int]
    ) -> None:
        super().__init__(parent)
        title = messages.GROUP_MEMBERS.rstrip("\u2026")
        self.setWindowTitle(title)
        self.setAccessibleName(title)
        self.setObjectName("groupMembers")
        self.items = QListWidget()
        self.items.setObjectName("groupMemberChoices")
        self.items.setAccessibleName(messages.GROUP_MEMBERS_LIST_ACCESSIBLE)
        for index, label in enumerate(labels):
            item = QListWidgetItem(label)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if index in checked else Qt.CheckState.Unchecked)
            self.items.addItem(item)
        self.summary = QLabel("")
        self.summary.setObjectName("groupMemberSummary")
        prompt_label = QLabel(messages.group_members_prompt(group_name))
        prompt_label.setBuddy(self.items)
        layout = QVBoxLayout(self)
        layout.addWidget(prompt_label)
        layout.addWidget(self.items)
        layout.addWidget(self.summary)
        buttons = QDialogButtonBox()
        buttons.addButton("Guardar", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton("Cancelar", QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.items.itemChanged.connect(lambda _item: self._summarize())
        self._summarize()
        hint = self.sizeHint()
        fit_dialog_to_screen(self, QSize(max(440, hint.width()), max(360, hint.height())), minimum=QSize(340, 220))

    def checked(self) -> frozenset[int]:
        return frozenset(
            row for row in range(self.items.count()) if self.items.item(row).checkState() == Qt.CheckState.Checked
        )

    def _summarize(self) -> None:
        self.summary.setText(messages.group_members_summary(len(self.checked()), self.items.count()))
