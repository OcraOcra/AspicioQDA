"""The expanded quotation context window (Stage A9.3c2b3): a modal, read-only reading surface for one verified context.

The bottom ``ContextPreview`` stays the overview; **Ampliar contexto** opens this dialog for the very
``app.context.QuotationContext`` the main window already holds and verified. The dialog asks for nothing: it issues no
request, reads no storage, computes no boundary and hashes no revision. It owns a *separate* ``ContextPreview`` and
uses it only for its text body, so the exact-text path (three ``QTextCursor.insertText`` calls, the ``toRawText``
oracle, fail-closed on a text Qt cannot hold) is the one the overview uses and is not reimplemented here.

* It shows the verified document label, the exact range in code points, the revision label (current or earlier), which
  sides of the context are available and whether the ends split a character cluster (the same sentences as the
  overview, from ``describe_context``, here wrapped instead of elided), then the text: context before, the quotation
  (bold and underlined) and context after.
* **Ir a la cita** exists only when the caller said exact navigation is permitted. It does not navigate: it closes the
  dialog and leaves ``wants_navigation`` set; the window revalidates and navigates afterwards.
* Escape and **Cerrar** close it. The text has the focus when it opens (arrows, Page Up/Down, Ctrl+A and Ctrl+C work).
* ``dismiss`` (used by the window when the context stops being valid while the dialog is open) closes it without
  navigation and drops the reference to the verified context.
* Size: a share of the usable area of the screen it is on, never larger than that area; long text scrolls inside.
"""

from typing import Final

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QGuiApplication, QShowEvent
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from aspicioqda.app.context import QuotationContext
from aspicioqda.ui.context_preview import (
    GO_HINT_ENABLED,
    GO_TO_QUOTATION,
    ContextPreview,
    ContextPreviewState,
    describe_context,
)

DIALOG_TITLE: Final = "Ampliar contexto de la cita"
CLOSE: Final = "Cerrar"
CLOSE_HINT: Final = "Cierra esta ventana. Escape hace lo mismo."

#: Share of the usable screen area the window asks for, and the bounds (pixels) of that request. The hard limit is
#: ``MAX_SHARE`` of the usable area, whatever the bounds say.
WIDTH_SHARE: Final = 70
HEIGHT_SHARE: Final = 75
MAX_SHARE: Final = 90
WIDTH_BOUNDS: Final = (520, 900)
HEIGHT_BOUNDS: Final = (360, 640)
MIN_SIZE: Final = (420, 280)
BODY_MIN_HEIGHT: Final = 120
FALLBACK_AREA: Final = QRect(0, 0, 1024, 576)


def _usable_area(widget: QWidget | None) -> QRect:
    screen = widget.screen() if widget is not None else None
    if screen is None:
        screen = QGuiApplication.primaryScreen()
    return screen.availableGeometry() if screen is not None else FALLBACK_AREA


def initial_size(area: QRect) -> QSize:
    """The window size for a screen whose usable area is ``area``: its share, within the bounds, never above the cap."""
    width = min(
        max(area.width() * WIDTH_SHARE // 100, WIDTH_BOUNDS[0]), WIDTH_BOUNDS[1], area.width() * MAX_SHARE // 100
    )
    height = min(
        max(area.height() * HEIGHT_SHARE // 100, HEIGHT_BOUNDS[0]), HEIGHT_BOUNDS[1], area.height() * MAX_SHARE // 100
    )
    return QSize(width, height)


def _wrapped(name: str) -> QLabel:
    label = QLabel()
    label.setObjectName(name)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
    return label


class ContextDialog(QDialog):
    """The modal reading window of one verified quotation context (see the module docstring)."""

    def __init__(
        self, parent: QWidget | None, context: QuotationContext, document_name: str, *, can_navigate: bool
    ) -> None:
        super().__init__(parent)
        self.setObjectName("contextDialog")
        self.setWindowTitle(DIALOG_TITLE)
        self.setAccessibleName(DIALOG_TITLE)
        self.setModal(True)
        self._context: QuotationContext | None = context
        #: Set by **Ir a la cita**; cleared by ``dismiss``. The window decides afterwards, after revalidating.
        self.wants_navigation = False
        #: ``dismiss`` was called: the window ended it, the person did not.
        self.dismissed = False

        description = describe_context(context, document_name)
        self.title_label = _wrapped("contextDialogTitle")
        self.range_label = _wrapped("contextDialogRange")
        self.notes_label = _wrapped("contextDialogNotes")
        self.reader = ContextPreview(self)  # dialog-owned: the overview in the window is never moved or shared
        self.reader.setObjectName("contextDialogReader")
        self.reader.set_chrome_visible(False)
        self.reader.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.reader.body.setMinimumHeight(BODY_MIN_HEIGHT)
        self.reader.show_context(context, document_name, can_navigate=False)
        shown = self.reader.state is ContextPreviewState.CONTEXT
        if shown:
            self.title_label.setText(description.title)
            self.range_label.setText(description.range_text)
            self.notes_label.setText(description.notes)
        else:  # a text Qt cannot hold exactly: the reader already says so, nothing is described or approximated
            self.title_label.setText(DIALOG_TITLE)
            self.range_label.hide()
            self.notes_label.hide()
        for label in (self.title_label, self.range_label, self.notes_label):
            label.setAccessibleName(label.text())

        self.go_button = QPushButton(GO_TO_QUOTATION)
        self.go_button.setObjectName("contextDialogGo")
        self.go_button.setAccessibleName(GO_TO_QUOTATION)
        self.go_button.setAccessibleDescription(GO_HINT_ENABLED)
        self.go_button.setToolTip(GO_HINT_ENABLED)
        self.go_button.clicked.connect(self._go)
        self.go_button.setVisible(can_navigate and shown and context.is_current_revision)
        self.close_button = QPushButton(CLOSE)
        self.close_button.setObjectName("contextDialogClose")
        self.close_button.setAccessibleName(CLOSE)
        self.close_button.setAccessibleDescription(CLOSE_HINT)
        self.close_button.setToolTip(CLOSE_HINT)
        self.close_button.setDefault(True)
        self.close_button.clicked.connect(self.reject)

        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.go_button)
        row.addWidget(self.close_button)
        layout = QVBoxLayout(self)
        layout.addWidget(self.title_label)
        layout.addWidget(self.range_label)
        layout.addWidget(self.notes_label)
        layout.addWidget(self.reader, 1)
        layout.addLayout(row)
        self.setTabOrder(self.reader.body, self.go_button)
        self.setTabOrder(self.go_button, self.close_button)

        area = _usable_area(parent)
        self.resize(initial_size(area))
        self.setMinimumSize(
            min(MIN_SIZE[0], area.width() * MAX_SHARE // 100), min(MIN_SIZE[1], area.height() * MAX_SHARE // 100)
        )
        self.reader.focus_text()

    # --- what the window may ask ----------------------------------------------------------------------------------

    @property
    def context(self) -> QuotationContext | None:
        """The verified context this dialog shows, or ``None`` once it was dismissed or closed."""
        return self._context

    def source_text(self) -> str:
        """What Qt holds as the displayed text (see ``ContextPreview.source_text``)."""
        return self.reader.source_text()

    def dismiss(self) -> None:
        """The window's context stopped being valid: close without navigating and let go of the verified context."""
        self.wants_navigation = False
        self.dismissed = True
        self._context = None
        if self.isVisible():
            self.reject()

    # --- internals ------------------------------------------------------------------------------------------------

    def _go(self) -> None:
        self.wants_navigation = True
        self.accept()

    def done(self, result: int) -> None:  # Qt override: whatever closes the window, no verified context stays in it
        super().done(result)
        self._context = None

    def showEvent(self, event: QShowEvent) -> None:  # Qt override
        super().showEvent(event)
        self._fit_to_screen()

    def _fit_to_screen(self) -> None:
        """Keep the whole window (frame included) inside the usable area of the screen it is on."""
        area = _usable_area(self)
        frame = self.frameGeometry()
        left = min(max(frame.left(), area.left()), max(area.right() - frame.width() + 1, area.left()))
        top = min(max(frame.top(), area.top()), max(area.bottom() - frame.height() + 1, area.top()))
        if (left, top) != (frame.left(), frame.top()):
            self.move(left, top)
