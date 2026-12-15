"""Modal backup selection dialog for restoring a verified project backup (Tier A1).

Follows the repository UI contracts:
- Pure ASCII source (``\\uXXXX`` escapes for Spanish accents and typographic punctuation).
- Imports strictly ``PySide6.{QtCore,QtGui,QtWidgets}``.
- Zero ``setStyleSheet()``, zero ``tr()``, zero hardcoded colors (Windows High Contrast safe).
- Explicit selection: the accept button starts disabled until a restorable backup is selected; only restorable
  entries are selectable. Non-restorable entries stay visible for transparency but cannot be chosen.
"""

from __future__ import annotations

import contextlib
from typing import Final

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from aspicioqda.app.session import BackupSummary
from aspicioqda.ui import accessibility, messages
from aspicioqda.ui.layout_utils import fit_dialog_to_screen

#: Item data role holding the generated backup file name of a restorable entry.
FILE_NAME_ROLE: Final = Qt.ItemDataRole.UserRole


class BackupSelectionDialog(QDialog):
    """Accessible modal list of a project's backups; returns the selected generated file name on accept."""

    def __init__(self, parent: QWidget | None, backups: tuple[BackupSummary, ...]) -> None:
        super().__init__(parent)
        self.setObjectName("restoreBackupDialog")
        self.setWindowTitle(messages.RESTORE_DIALOG_TITLE)
        self.setAccessibleName(messages.RESTORE_DIALOG_TITLE)
        self.setModal(True)
        self.dismissed = False
        self.backups = tuple(sorted(backups, key=lambda entry: entry.file_name, reverse=True))
        self._restorable_names = frozenset(entry.file_name for entry in self.backups if entry.restorable)

        self.header_label = QLabel(messages.RESTORE_HEADER)
        self.header_label.setObjectName("restoreBackupHeaderLabel")
        self.header_label.setAccessibleName(messages.RESTORE_HEADER_ACCESSIBLE)
        self.header_label.setWordWrap(True)
        self.header_label.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self.list = QListWidget()
        self.list.setObjectName("restoreBackupList")
        self.list.setAccessibleName(messages.RESTORE_LIST_ACCESSIBLE)
        self.list.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        for entry in self.backups:
            item = QListWidgetItem(messages.backup_entry_text(entry))
            item.setToolTip(entry.file_name)
            item.setData(FILE_NAME_ROLE, entry.file_name)
            if not entry.restorable:
                item.setFlags(item.flags() & ~(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable))
            self.list.addItem(item)
        accessibility.wire_label_buddy(self.header_label, self.list, messages.RESTORE_LIST_ACCESSIBLE)

        self.empty_label = QLabel(messages.RESTORE_EMPTY)
        self.empty_label.setObjectName("restoreBackupEmptyLabel")
        self.empty_label.setWordWrap(True)
        self.empty_label.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.empty_label.setVisible(not self._restorable_names)

        self.accept_button = QPushButton(messages.RESTORE_ACCEPT)
        self.accept_button.setObjectName("restoreBackupAcceptButton")
        self.accept_button.setAccessibleName(messages.RESTORE_ACCEPT)
        self.accept_button.setEnabled(False)
        self.accept_button.setDefault(True)

        self.cancel_button = QPushButton(messages.RESTORE_CANCEL)
        self.cancel_button.setObjectName("restoreBackupCancelButton")
        self.cancel_button.setAccessibleName(messages.RESTORE_CANCEL)
        self.cancel_button.setAutoDefault(False)

        self.list.currentItemChanged.connect(lambda *_args: self._update_accept())
        self.list.itemActivated.connect(lambda _item: self._accept_selected())
        self.list.itemDoubleClicked.connect(lambda _item: self._accept_selected())
        self.accept_button.clicked.connect(self._accept_selected)
        self.cancel_button.clicked.connect(self.reject)

        button_row = QHBoxLayout()
        button_row.addStretch(1)
        button_row.addWidget(self.accept_button)
        button_row.addWidget(self.cancel_button)

        layout = QVBoxLayout(self)
        layout.addWidget(self.header_label)
        layout.addWidget(self.list, 1)
        layout.addWidget(self.empty_label)
        layout.addLayout(button_row)

        self.setTabOrder(self.list, self.accept_button)
        self.setTabOrder(self.accept_button, self.cancel_button)

        fit_dialog_to_screen(self, QSize(640, 420), minimum=QSize(360, 240))
        self.list.setFocus()

    def selected_file_name(self) -> str | None:
        """The generated file name of the selected restorable backup, or ``None``."""
        row = self.list.currentRow()
        if row < 0:
            return None
        item = self.list.item(row)
        name = item.data(FILE_NAME_ROLE)
        if isinstance(name, str) and name in self._restorable_names:
            return name
        return None

    def _update_accept(self) -> None:
        self.accept_button.setEnabled(self.selected_file_name() is not None)

    def _accept_selected(self) -> None:
        if self.selected_file_name() is not None:
            self.accept()

    def dismiss(self) -> None:
        """Close the dialog cleanly when the main window closes."""
        self.dismissed = True
        with contextlib.suppress(RuntimeError):
            if self.isVisible():
                self.reject()
