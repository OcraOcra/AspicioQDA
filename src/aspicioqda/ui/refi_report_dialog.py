"""Modal read-only REFI-QDA export report dialog (Stage A12.3).

Follows ``_RetrievalDetailsDialog`` and ``A9.3c.3.2`` modal focus restoration:

- Strictly read-only ``QPlainTextEdit`` with ``setTabChangesFocus(True)``, keyboard selection/scrolling, and ``Cerrar``
  default button.
- ``Escape`` closes cleanly and ``MainWindow`` restores focus without triggering incidental list selection.
- Displays only the content-free report (counts, canonical entity UUIDs, archive size, SHA-256) and never corpus text,
  names, or file paths.
- ``dismiss()`` closes the dialog cleanly when the project closes.
"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QDialog, QHBoxLayout, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget

from aspicioqda.ui import messages
from aspicioqda.ui.layout_utils import fit_dialog_to_screen


class RefiExportReportDialog(QDialog):
    """Modal read-only dialog showing content-free REFI-QDA ``.qdpx`` export warnings and omissions."""

    def __init__(self, parent: QWidget | None, title: str, text: str) -> None:
        super().__init__(parent)
        self.setObjectName("refiExportReportDialog")
        self.setWindowTitle(title)
        self.setAccessibleName(title)
        self.setModal(True)
        self.dismissed = False

        self.text = QPlainTextEdit(text)
        self.text.setObjectName("refiExportReportText")
        self.text.setReadOnly(True)
        self.text.setTabChangesFocus(True)
        self.text.setAccessibleName(title)
        self.text.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )

        self.close_button = QPushButton(messages.REFI_REPORT_CLOSE)
        self.close_button.setObjectName("refiExportReportClose")
        self.close_button.setAccessibleName(messages.REFI_REPORT_CLOSE)
        self.close_button.setDefault(True)
        self.close_button.clicked.connect(self.reject)

        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.close_button)

        layout = QVBoxLayout(self)
        layout.addWidget(self.text, 1)
        layout.addLayout(row)

        self.setTabOrder(self.text, self.close_button)
        fit_dialog_to_screen(self, QSize(580, 380), minimum=QSize(380, 220))
        self.text.setFocus()

    def dismiss(self) -> None:
        """Close the dialog cleanly when the project closes."""
        self.dismissed = True
        if self.isVisible():
            self.reject()
