"""The quotation context preview (Stage A9.3c2a): an isolated, read-only widget. Nothing in the window uses it yet.

It shows one verified ``app.context.QuotationContext``: the context before the quotation, the exact quotation and the
context after it, with the facts a reader needs to trust it (document, range in code points, revision, which sides are
available, whether the ends split a character cluster). It is the page that will alternate with the **Atributos** panel
in the bottom area (A9.3c2b); it does not navigate, does not load anything and does not know the window, the worker or
the project. The caller (a) tells it what to show, (b) decides whether **Ir a la cita** may be used and (c) reacts
to the two signals.

* **Four states**, each one replacing the previous content completely: empty (an instruction), loading (no stale
  quotation), context, failure (a caller-supplied, content-free Spanish sentence). ``show_*`` is the only way to
  change it.
* **Exact text.** The body holds the concatenation ``before + quotation + after`` of the verified strings and nothing
  else: no ellipsis, no quotation marks, no replacement character, no HTML. The quotation is told apart only by its
  character format (bold **and** underlined, never by colour alone). The three pieces are inserted with three
  ``QTextCursor.insertText`` calls; no UTF-16 position is computed. Afterwards the document is checked the way
  ``text_bridge`` checks a displayed revision: ``QTextDocument.toRawText()`` must equal the text with each LF
  replaced by U+2029 and nothing else. A text Qt cannot hold exactly (a lone CR, U+FDD0/U+FDD1, ...) is therefore
  never shown approximately: the preview fails closed with a Spanish explanation and an empty body.
* **Historical revisions.** A quotation of a revision that is no longer the document's current one is a normal context,
  labelled as an earlier revision ("anterior"). It is never offered as navigable: the viewer shows the current
  revision, and until an exact, supported path from a historical range exists, **Ir a la cita** stays disabled
  whatever the caller says.
* **Geometry.** Built for the bottom splitter area (about 110 to 180 pixels high): two one-line headers (constant
  height, elided on the right, the whole text as tooltip and accessible name), the buttons on the first line, and a
  body that scrolls. Neither the text nor the headers ask for width or height.
"""

import enum
import html
from dataclasses import dataclass
from typing import Final

from PySide6.QtCore import QEvent, QMimeData, QSize, Qt, Signal
from PySide6.QtGui import QFont, QTextCharFormat, QTextCursor, QTextOption
from PySide6.QtWidgets import (
    QHBoxLayout,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QStyle,
    QVBoxLayout,
    QWidget,
)

from aspicioqda.app.context import QuotationContext
from aspicioqda.domain.ids import RevisionId, new_id
from aspicioqda.domain.offsets import Utf16Unit
from aspicioqda.text.context import ContextSide, SideStatus, SplitStatus
from aspicioqda.text.errors import PositionError
from aspicioqda.text.positions import PositionMap
from aspicioqda.ui.filter_dialog import ElidedLabel
from aspicioqda.ui.layout_utils import scaled_px
from aspicioqda.ui.text_bridge import expected_raw_text

# User-facing texts. Fixed sentences only: nothing here, and nothing a caller passes as a failure explanation, may
# contain research content. A9.3c2b may move them to ``messages``.
TITLE: Final = "Contexto de la cita"
EMPTY_TEXT: Final = "Seleccione una cita codificada para ver su contexto."
LOADING_TEXT: Final = "Cargando el contexto de la cita\u2026"
NOT_EXACT_TEXT: Final = (
    "Este fragmento no se puede mostrar exactamente como est\u00e1 guardado, por eso no se muestra. "
    "El texto del documento no se ha modificado."
)
GO_TO_QUOTATION: Final = "Ir a la cita"
BACK_TO_ATTRIBUTES: Final = "Volver a atributos"
GO_HINT_ENABLED: Final = "Muestra la cita en el documento."
GO_HINT_HISTORICAL: Final = (
    "Esta cita pertenece a una revisi\u00f3n anterior del documento y no se puede ubicar en el texto actual."
)
GO_HINT_UNAVAILABLE: Final = "Ir a la cita no est\u00e1 disponible ahora."
GO_HINT_NO_QUOTATION: Final = "Primero seleccione una cita codificada."
EXPAND_CONTEXT: Final = "Ampliar contexto"
EXPAND_HINT: Final = "Ampliar contexto: abre el contexto completo de la cita en una ventana de lectura."
EXPAND_HINT_NONE: Final = "Disponible cuando se muestra el contexto verificado de una cita."
BACK_HINT: Final = "Vuelve a la tabla de atributos del proyecto."
BODY_ACCESSIBLE_CONTEXT: Final = "Texto de la cita con su contexto"
BODY_ACCESSIBLE_EMPTY: Final = "Ninguna cita seleccionada"
BODY_ACCESSIBLE_LOADING: Final = "Cargando el contexto de la cita"
BODY_ACCESSIBLE_FAILURE: Final = "No se pudo mostrar el contexto de la cita"
CURRENT_REVISION: Final = "Revisi\u00f3n actual"
HISTORICAL_REVISION: Final = "Revisi\u00f3n anterior"
HISTORICAL_NOTICE: Final = "no se puede ir a la cita"
SIDE_UNAVAILABLE: Final = "no disponible"
SPLIT_TEXT: Final = {
    SplitStatus.NOT_SPLIT: "no divide un car\u00e1cter compuesto",
    SplitStatus.SPLIT: "divide un car\u00e1cter compuesto (grafema)",
    SplitStatus.UNDETERMINED: "sin determinar",
}

#: Heights (pixels) of the scrolling body: what it asks for and the least it accepts. They keep the whole page within
#: the bottom area's 110 to 180 pixels with the three header rows above it.
BODY_HEIGHT: Final = 72
BODY_MIN_HEIGHT: Final = 28


@dataclass(frozen=True, slots=True)
class ContextDescription:
    """The three header sentences of a verified context (Stage A9.3c2b3: shared by the overview, which elides them to
    one line each, and the expanded window, which wraps them)."""

    title: str
    range_text: str
    notes: str


class ContextPreviewState(enum.Enum):
    EMPTY = "empty"
    LOADING = "loading"
    CONTEXT = "context"
    FAILURE = "failure"


def _plain_tooltip(text: str) -> str:
    """``text`` as a tooltip that is shown literally: Qt shows a tooltip that looks like HTML as rich text."""
    return f"<qt>{html.escape(text)}</qt>" if text else ""


class _HeaderLine(ElidedLabel):
    """One elided line of plain text; its whole text is the accessible name and (literally) the tooltip."""

    def __init__(self, name: str) -> None:
        super().__init__("")
        self.setObjectName(name)
        self.setTextFormat(Qt.TextFormat.PlainText)

    def show_line(self, text: str) -> None:
        self.set_content(text, "")
        self.setToolTip(_plain_tooltip(text))


class _TextArea(QPlainTextEdit):
    """The scrolling body. Its content never sets the size of the page it is in.

    **Exact copy (Stage A9.3e).** Qt builds the clipboard's ``text/plain`` with ``QTextDocumentFragment.toPlainText``,
    which turns U+00A0 into a space and U+2028/U+2029 into LF, although the document holds them exactly. Every copy
    path (Ctrl+C, Ctrl+Insert, the context menu) goes through ``createMimeDataFromSelection``; this override keeps the
    ``QMimeData`` Qt creates (it stays owned by Qt and by the clipboard; there is no Python-owned MIME subclass) and
    replaces only its ``text/plain`` with the exact slice of the bound source string. The slice is taken with the
    ``PositionMap`` of the bound source (UTF-16 cursor positions to code points; a position inside a surrogate pair or
    out of range is refused, never rounded). Anything that cannot be proved exact fails closed: when a copy of a
    selection is refused, the clipboard is cleared (never the stale value, never Qt's converted text) and
    ``copy_refusal`` holds a content-free token. A copy request with no selection is not a refusal: Qt ignores it
    (normal Qt behaviour), so the previous clipboard contents are left untouched.
    """

    def __init__(self) -> None:
        super().__init__()
        self._source: str | None = None
        self._positions: PositionMap | None = None
        #: Why the last copy was refused (a stable token, never content), or ``None`` after an exact copy.
        self.copy_refusal: str | None = None

    def sizeHint(self) -> QSize:  # Qt override
        return QSize(0, max(BODY_HEIGHT, self.fontMetrics().lineSpacing() * 4 + 8))

    def minimumSizeHint(self) -> QSize:  # Qt override
        return QSize(0, max(BODY_MIN_HEIGHT, self.fontMetrics().lineSpacing() + 8))

    def changeEvent(self, event: QEvent) -> None:  # Qt override
        super().changeEvent(event)
        if event.type() in (
            QEvent.Type.FontChange,
            QEvent.Type.ApplicationFontChange,
            QEvent.Type.StyleChange,
        ):
            self.updateGeometry()

    def bind_source(self, source: str | None) -> None:
        """Bind the exact string the document was filled with (``None``: nothing can be copied exactly). Nothing is
        computed here (showing a context hashes and reads nothing); the position map is built at the first copy."""
        self._source = source
        self._positions = None
        self.copy_refusal = None

    def exact_selection(self) -> str | None:
        """The selected part of the bound source, exactly, or ``None`` (and ``copy_refusal``) if it cannot be proved."""
        self.copy_refusal = self._refusal()
        if self.copy_refusal is not None:
            return None
        source = self._source
        assert source is not None  # _refusal() checked it
        try:
            if self._positions is None:
                self._positions = PositionMap(source, RevisionId(new_id()))
        except ValueError:  # a lone surrogate: not canonical text, nothing exact to offer
            self.copy_refusal = "no_source"
            return None
        positions = self._positions
        cursor = self.textCursor()
        try:
            first = positions.to_cp(Utf16Unit(cursor.selectionStart()))
            last = positions.to_cp(Utf16Unit(cursor.selectionEnd()))
        except PositionError as exc:
            self.copy_refusal = type(exc).__name__
            return None
        return source[first:last]

    def _refusal(self) -> str | None:
        """The token that says why the selection cannot be copied exactly, or ``None`` if the checks pass."""
        if self._source is None:
            return "no_source"
        if self.textCursor().selectionStart() == self.textCursor().selectionEnd():
            return "empty_selection"
        if self.document().toRawText() != expected_raw_text(self._source):
            return "display_differs_from_source"
        return None

    def createMimeDataFromSelection(self) -> QMimeData | None:  # type: ignore[override]  # Qt override
        exact = self.exact_selection()
        if exact is None:
            return None  # the clipboard is cleared; Qt's normalised text is never offered instead
        mime: QMimeData | None = super().createMimeDataFromSelection()
        if mime is None:
            self.copy_refusal = "mime_unavailable"
            return None
        # Qt fills the formats of this object lazily, on the first read, and then overwrites ``text/plain``: read once
        # so that the exact text set below is the one that stays. HTML, Markdown and ODF remain Qt's own.
        mime.text()
        mime.setText(exact)
        if mime.text() != exact:
            self.copy_refusal = "mime_not_exact"
            mime.clear()  # still Qt's object: returning it empties the clipboard without leaking it
        return mime


def _format(*, bold: bool) -> QTextCharFormat:
    """The explicit format of the quotation (bold and underlined) or of its context (neither)."""
    text_format = QTextCharFormat()
    text_format.setFontWeight(QFont.Weight.Bold if bold else QFont.Weight.Normal)
    text_format.setFontUnderline(bold)
    return text_format


def _side_text(side: ContextSide) -> str:
    return side.text if side.status is SideStatus.AVAILABLE else ""


def _side_note(side: ContextSide, text: str) -> str:
    return f"{len(text)} puntos de c\u00f3digo" if side.status is SideStatus.AVAILABLE else SIDE_UNAVAILABLE


def describe_context(context: QuotationContext, document_name: str) -> ContextDescription:
    """The document label, the range and revision, and the side and split states of ``context``, as sentences. Only
    facts of the verified DTO and the caller's document name: no text of the quotation or its context."""
    title = f"{TITLE} \u2014 {document_name}" if document_name else TITLE
    label = CURRENT_REVISION if context.is_current_revision else HISTORICAL_REVISION
    revision = f"{label} (n.\u00ba {context.revision_seq})"
    if not context.is_current_revision:
        revision += f": {HISTORICAL_NOTICE}"
    anchor = context.anchor
    range_text = f"Puntos de c\u00f3digo {anchor.start} a {anchor.end} (fin excluido) \u00b7 {revision}"
    notes = " \u00b7 ".join(
        (
            f"Antes: {_side_note(context.before, _side_text(context.before))}",
            f"Despu\u00e9s: {_side_note(context.after, _side_text(context.after))}",
            f"Inicio: {SPLIT_TEXT[context.start_split]}",
            f"Fin: {SPLIT_TEXT[context.end_split]}",
        )
    )
    return ContextDescription(title, range_text, notes)


class ContextPreview(QWidget):
    """The read-only context page. ``go_to_quotation_requested`` and ``back_to_attributes_requested`` are emitted by
    the two buttons; the preview itself changes nothing outside itself."""

    go_to_quotation_requested = Signal()
    back_to_attributes_requested = Signal()
    expand_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("contextPreview")
        self.setAccessibleName(TITLE)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._state = ContextPreviewState.EMPTY

        self.title_line = _HeaderLine("contextPreviewTitle")
        self.range_line = _HeaderLine("contextPreviewRange")
        self.notes_line = _HeaderLine("contextPreviewNotes")
        self.body = _TextArea()
        self.body.setObjectName("contextPreviewText")
        self.body.setReadOnly(True)
        self.body.setTabChangesFocus(True)
        self.body.setUndoRedoEnabled(False)  # no hidden copy of earlier text
        self.body.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        self.body.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.body.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.body.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.body.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)

        self.go_button = QPushButton(GO_TO_QUOTATION)
        self.go_button.setObjectName("contextGoToQuotation")
        self.go_button.setAccessibleName(GO_TO_QUOTATION)
        self.go_button.clicked.connect(self.go_to_quotation_requested)
        self.back_button = QPushButton(BACK_TO_ATTRIBUTES)
        self.back_button.setObjectName("contextBackToAttributes")
        self.back_button.setAccessibleName(BACK_TO_ATTRIBUTES)
        self.back_button.setAccessibleDescription(BACK_HINT)
        self.back_button.setToolTip(BACK_HINT)
        self.back_button.clicked.connect(self.back_to_attributes_requested)

        # Icon only and square (the height of the other buttons): the preview's minimum width is that of its two
        # labelled buttons plus a little, and the control must not change it or the row height. The full name is the
        # accessible name and, with the explanation, the tooltip.
        self.expand_button = QPushButton()
        self.expand_button.setObjectName("contextExpand")
        self.expand_button.setAccessibleName(EXPAND_CONTEXT)
        self.expand_button.clicked.connect(self.expand_requested)
        self.refresh_theme()

        first_row = QHBoxLayout()
        first_row.setSpacing(6)
        first_row.addWidget(self.title_line, 1)
        first_row.addWidget(self.go_button)
        first_row.addWidget(self.back_button)
        first_row.addWidget(self.expand_button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 2, 6, 2)
        layout.setSpacing(2)
        layout.addLayout(first_row)
        layout.addWidget(self.range_line)
        layout.addWidget(self.notes_line)
        layout.addWidget(self.body, 1)
        self.setTabOrder(self.body, self.go_button)
        self.setTabOrder(self.go_button, self.back_button)
        self.setTabOrder(self.back_button, self.expand_button)
        self.show_empty()

    def refresh_theme(self) -> None:
        """Refresh the icon-only expand button for palette/style/font changes while keeping text empty (D5(A))."""
        self.expand_button.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_TitleBarMaxButton))
        side = self.go_button.sizeHint().height()
        self.expand_button.setFixedSize(side, side)
        icon_side = max(10, min(scaled_px(self.fontMetrics(), 16), max(10, side - 6)))
        self.expand_button.setIconSize(QSize(icon_side, icon_side))  # inside the frame, never clipped
        self.expand_button.updateGeometry()
        self.body.updateGeometry()

    def changeEvent(self, event: QEvent) -> None:  # Qt override
        super().changeEvent(event)
        if event.type() in (
            QEvent.Type.ApplicationPaletteChange,
            QEvent.Type.PaletteChange,
            QEvent.Type.StyleChange,
            QEvent.Type.FontChange,
            QEvent.Type.ApplicationFontChange,
        ):
            self.refresh_theme()

    # --- what is shown --------------------------------------------------------------------------------------------

    @property
    def state(self) -> ContextPreviewState:
        return self._state

    def show_empty(self) -> None:
        """No quotation selected: an instruction, no earlier content."""
        self._show_message(ContextPreviewState.EMPTY, EMPTY_TEXT, BODY_ACCESSIBLE_EMPTY)

    def show_loading(self) -> None:
        """A request is under way: whatever was shown before is gone, so it can never be taken for the new quotation."""
        self._show_message(ContextPreviewState.LOADING, LOADING_TEXT, BODY_ACCESSIBLE_LOADING)

    def show_failure(self, text: str) -> None:
        """The context could not be obtained: the caller's safe, content-free Spanish explanation, nothing else."""
        self._show_message(ContextPreviewState.FAILURE, text, BODY_ACCESSIBLE_FAILURE)

    def show_context(
        self, context: QuotationContext, document_name: str, *, can_navigate: bool, can_expand: bool = True
    ) -> None:
        """Show the verified ``context`` of a quotation of the document called ``document_name`` (the caller's).

        ``can_navigate`` is the caller's decision about **Ir a la cita**; it is ignored (the button stays disabled)
        for a quotation of a historical revision. ``can_expand`` is the caller's decision about **Ampliar contexto**
        (Stage A9.3c2b3). A text that cannot be held exactly shows the failure instead.
        """
        before, after = _side_text(context.before), _side_text(context.after)
        if not self._insert_exact(before, context.text, after):
            self.show_failure(NOT_EXACT_TEXT)
            return
        self._state = ContextPreviewState.CONTEXT
        description = describe_context(context, document_name)
        title, range_text, notes = description.title, description.range_text, description.notes
        self.title_line.show_line(title)
        self.range_line.show_line(range_text)
        self.notes_line.show_line(notes)
        self.body.setAccessibleName(BODY_ACCESSIBLE_CONTEXT)
        self.body.setAccessibleDescription(". ".join((title, range_text, notes)))
        if not context.is_current_revision:
            self._set_navigation(False, GO_HINT_HISTORICAL)
        elif can_navigate:
            self._set_navigation(True, GO_HINT_ENABLED)
        else:
            self._set_navigation(False, GO_HINT_UNAVAILABLE)
        self.set_expand_enabled(can_expand)

    @property
    def navigation_enabled(self) -> bool:
        return self.go_button.isEnabled()

    @property
    def expand_enabled(self) -> bool:
        return self.expand_button.isEnabled()

    def set_expand_enabled(self, enabled: bool) -> None:
        """**Ampliar contexto** is usable only while a verified context is shown (the caller decides whether that
        context is still the current one)."""
        usable = enabled and self._state is ContextPreviewState.CONTEXT
        self.expand_button.setEnabled(usable)
        hint = EXPAND_HINT if usable else EXPAND_HINT_NONE
        self.expand_button.setAccessibleDescription(hint)
        self.expand_button.setToolTip(hint)

    def set_chrome_visible(self, visible: bool) -> None:
        """Show or hide the header lines and the three buttons. The expanded window (Stage A9.3c2b3) owns a preview
        used for its exact-text body only and hides the rest."""
        for widget in (
            self.title_line,
            self.range_line,
            self.notes_line,
            self.go_button,
            self.back_button,
            self.expand_button,
        ):
            widget.setVisible(visible)

    def source_text(self) -> str:
        """What Qt holds as the displayed quotation context (``toRawText``: blocks joined by U+2029, every other
        character as it is), or ``""`` unless a context is shown. Compare it with ``text_bridge.expected_raw_text``."""
        return self.body.document().toRawText() if self._state is ContextPreviewState.CONTEXT else ""

    def message_text(self) -> str:
        """The instruction, loading text or failure explanation shown, or ``""`` when a context is shown."""
        return "" if self._state is ContextPreviewState.CONTEXT else self.body.document().toRawText()

    def focus_text(self) -> None:
        """Give the keyboard focus to the text (the caller's choice; showing a state never takes the focus)."""
        self.body.setFocus(Qt.FocusReason.OtherFocusReason)

    # --- internals ------------------------------------------------------------------------------------------------

    def _set_navigation(self, enabled: bool, description: str) -> None:
        self.go_button.setEnabled(enabled)
        self.go_button.setAccessibleDescription(description)
        self.go_button.setToolTip(description)

    def _show_message(self, state: ContextPreviewState, text: str, accessible: str) -> None:
        """Replace everything: the body holds ``text`` and no formatting, the headers are empty, navigation is off."""
        self._state = state
        self.body.bind_source(None)
        document = self.body.document()
        document.clear()
        document.setUndoRedoEnabled(False)
        QTextCursor(document).insertText(text, _format(bold=False))
        self.body.bind_source(text)  # the fixed sentence is copied exactly too
        self.body.setTextCursor(QTextCursor(document))  # caret and selection at the start
        self.body.verticalScrollBar().setValue(0)
        self.title_line.show_line(TITLE)
        self.range_line.show_line("")
        self.notes_line.show_line("")
        self.body.setAccessibleName(accessible)
        self.body.setAccessibleDescription(text)
        self._set_navigation(False, GO_HINT_NO_QUOTATION)
        self.set_expand_enabled(False)

    def _insert_exact(self, before: str, quotation: str, after: str) -> bool:
        """Put the three pieces into the (cleared) document and report whether Qt holds exactly their concatenation."""
        self.body.bind_source(None)
        document = self.body.document()
        document.clear()
        document.setUndoRedoEnabled(False)
        cursor = QTextCursor(document)
        cursor.insertText(before, _format(bold=False))
        start = cursor.position()  # Qt's own position of the quotation start; no offset is computed
        cursor.insertText(quotation, _format(bold=True))
        cursor.insertText(after, _format(bold=False))
        source = before + quotation + after
        if document.toRawText() != expected_raw_text(source):
            document.clear()
            return False
        self.body.bind_source(source)  # the exact string behind the document: what a copy slices (Stage A9.3e)
        caret = QTextCursor(document)
        caret.setPosition(start)
        self.body.setTextCursor(caret)
        self.body.ensureCursorVisible()  # the quotation, not the first line of its context, is what is looked for
        return True
