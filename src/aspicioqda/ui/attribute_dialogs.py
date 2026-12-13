"""Dialogs of the document-attribute workflow (Stage A7.4): the definition form and the per-document value editor.

Both only collect input; the commands validate again, so what these dialogs show is a convenience, never the
guarantee. Nothing typed is ever changed silently:

- the name form disables **Guardar** while the name breaks the policy of ``domain.attributes`` and says why; the type
  selector exists only when a definition is created (an existing definition's type is shown, never editable);
- the value editor has one editor per type and an explicit **Sin valor** check box per attribute, so a boolean *No*
  and *no value* are different things; **Guardar** stays disabled while any value is not acceptable and each row says
  why, in Spanish. The canonical text that would be stored (``2026-11-07``, ``3.5``) is always shown next to the
  editor. A number typed with a decimal comma (``3,5``) is a *conversion*: the first **Guardar** rewrites the field to
  the canonical text and asks the person to review it; only the second **Guardar** saves. Nothing is rounded.
"""

import re
from typing import Final

from PySide6.QtCore import QDate, QEvent, QMimeData, QSize, Qt, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGridLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from aspicioqda.app.attributes import AttributeValueRow
from aspicioqda.domain.attribute_values import AttributeType, check_canonical
from aspicioqda.domain.attributes import check_attribute_name
from aspicioqda.domain.errors import ValidationError
from aspicioqda.domain.ids import AttributeId
from aspicioqda.ui import accessibility, messages
from aspicioqda.ui.layout_utils import fit_dialog_to_screen, usable_screen_area

_COMMA_DECIMAL: Final = re.compile(r"-?[0-9]+,[0-9]+")
#: Characters a ``QPlainTextEdit`` silently changes when it hands its text back (no-break space becomes a space,
#: the Unicode line and paragraph separators become line feeds, the object replacement character is dropped). The text
#: editor refuses them instead of rewriting the value.
_UNREPRESENTABLE: Final = frozenset("\u00a0\u2028\u2029\ufffc")
_MIN_DATE: Final = QDate(1, 1, 1)
_MAX_DATE: Final = QDate(9999, 12, 31)


def suggest_number(text: str) -> str:
    """The canonical candidate for a number typed with a decimal comma (``3,5`` -> ``3.5``); anything else is returned
    unchanged. Only the separator is swapped: no digit is dropped, added or rounded, so ``1,50`` becomes ``1.50``
    (which is then refused as not canonical rather than rewritten)."""
    return text.replace(",", ".") if _COMMA_DECIMAL.fullmatch(text) else text


class AttributeFormDialog(QDialog):
    """Name, description and (only for a new definition) the type of one attribute."""

    def __init__(
        self, parent: QWidget | None, title: str, name: str, description: str, value_type: AttributeType | None
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setAccessibleName(title)
        self.setObjectName("attributeForm")
        self.name_edit = QLineEdit(name)
        self.name_edit.setObjectName("attributeName")
        self.name_edit.setAccessibleName(messages.ATTRIBUTE_FORM_NAME_ACCESSIBLE)
        self.description_edit = QPlainTextEdit(description)
        self.description_edit.setObjectName("attributeDescription")
        self.description_edit.setAccessibleName(messages.ATTRIBUTE_FORM_DESCRIPTION_ACCESSIBLE)
        self.description_edit.setTabChangesFocus(True)
        self.hint = QLabel("")
        self.hint.setObjectName("attributeNameHint")
        self.hint.setWordWrap(True)
        self._validation_announcer = accessibility.ValidationAnnouncer(self.hint, self)
        self.type_combo: QComboBox | None = None
        self._fixed_type = value_type
        form = QFormLayout(self)
        name_label = QLabel("Nombre:")
        name_label.setBuddy(self.name_edit)
        form.addRow(name_label, self.name_edit)
        form.addRow("", self.hint)
        if value_type is None:
            self.type_combo = QComboBox()
            self.type_combo.setObjectName("attributeType")
            self.type_combo.setAccessibleName(messages.ATTRIBUTE_FORM_TYPE_ACCESSIBLE)
            for kind in AttributeType:
                self.type_combo.addItem(messages.attribute_type_label(kind), kind.value)
            type_label = QLabel("Tipo:")
            type_label.setBuddy(self.type_combo)
            form.addRow(type_label, self.type_combo)
            note = QLabel(messages.ATTRIBUTE_TYPE_FIXED_NOTE)
        else:
            shown = QLabel(messages.attribute_type_label(value_type))
            shown.setObjectName("attributeTypeFixed")
            form.addRow("Tipo:", shown)
            note = QLabel(messages.ATTRIBUTE_TYPE_LOCKED_NOTE)
        note.setWordWrap(True)
        form.addRow("", note)
        desc_label = QLabel("Descripci\u00f3n (opcional):")
        desc_label.setBuddy(self.description_edit)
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
        fit_dialog_to_screen(self, QSize(max(460, hint.width()), max(300, hint.height())), minimum=QSize(460, 220))

    def _validate(self) -> None:
        try:
            check_attribute_name(self.name_edit.text())
        except ValidationError as exc:
            text = messages.attribute_name_text(str(exc.detail.get("reason", "")))
            self.hint.setText(text)
            self.name_edit.setAccessibleDescription(text)
            self.save.setEnabled(False)
            self._validation_announcer.notify(text)
        else:
            self.hint.setText("")
            self.name_edit.setAccessibleDescription("")
            self.save.setEnabled(True)
            self._validation_announcer.notify("")

    def values(self) -> tuple[str, str, AttributeType]:
        """The name and the description exactly as typed (never trimmed or normalized) and the type."""
        kind = self._fixed_type
        if kind is None:
            assert self.type_combo is not None
            kind = AttributeType(str(self.type_combo.currentData()))
        return self.name_edit.text(), self.description_edit.toPlainText(), kind


class ExactTextEdit(QPlainTextEdit):
    """A multi-line text editor that never changes what is entered without saying so: typing or pasting a character
    it cannot keep exactly (``_UNREPRESENTABLE``) is refused and ``refused`` is emitted, so the dialog can say why."""

    refused = Signal()

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setTabChangesFocus(True)
        self.refresh_height()

    def refresh_height(self) -> None:
        """Scale fixed editor height with font line spacing (Stage A13.3)."""
        self.setFixedHeight(max(56, self.fontMetrics().lineSpacing() * 3 + 12))
        self.updateGeometry()

    def changeEvent(self, event: QEvent) -> None:  # Qt override
        super().changeEvent(event)
        if event.type() in (
            QEvent.Type.FontChange,
            QEvent.Type.ApplicationFontChange,
            QEvent.Type.StyleChange,
        ):
            self.refresh_height()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if any(char in _UNREPRESENTABLE for char in event.text()):
            self.refused.emit()
            return
        super().keyPressEvent(event)

    def insertFromMimeData(self, source: QMimeData) -> None:
        if source.hasText() and any(char in _UNREPRESENTABLE for char in source.text()):
            self.refused.emit()
            return
        super().insertFromMimeData(source)


class _Row:
    """The widgets of one attribute in the value editor, and the value they stand for."""

    def __init__(self, row: AttributeValueRow, owner: DocumentAttributesDialog) -> None:
        self.row = row
        self.kind = row.value_type
        self.none = QCheckBox(messages.NO_VALUE_CHECK)
        self.none.setObjectName("attributeNoValue")
        self.message = QLabel("")
        self.message.setWordWrap(True)
        self.message.setObjectName("attributeValueMessage")
        self.converted = False
        self.notice = ""
        self.readonly_note = ""
        self.original_view: str | None = None
        self.editor: QWidget
        if self.kind is AttributeType.TEXT:
            text = ExactTextEdit(row.value or "")
            text.textChanged.connect(owner.refresh)
            text.refused.connect(lambda: self._refused(owner))
            self.editor = text
            if row.value is not None:
                # The editor's own view of the stored text: if it differs (a no-break space, a CRLF, a Unicode line
                # separator), an edited text could not keep it, so the text is shown but cannot be edited; it can
                # still be left as it is or cleared with "Sin valor".
                self.original_view = text.toPlainText()
                if self.original_view != row.value:
                    text.setReadOnly(True)
                    self.readonly_note = messages.ATTRIBUTE_TEXT_READ_ONLY
        elif self.kind is AttributeType.NUMBER:
            number = QLineEdit(row.value or "")
            number.textChanged.connect(owner.refresh)
            self.editor = number
        elif self.kind is AttributeType.DATE:
            day = QDateEdit()
            day.setCalendarPopup(True)
            day.setDisplayFormat("dd/MM/yyyy")
            day.setDateRange(_MIN_DATE, _MAX_DATE)
            if row.value is not None:
                day.setDate(QDate(int(row.value[0:4]), int(row.value[5:7]), int(row.value[8:10])))
            else:
                day.setDate(QDate.currentDate())
            day.dateChanged.connect(lambda _date: owner.refresh())
            self.editor = day
        else:
            choice = QComboBox()
            choice.addItem(messages.BOOLEAN_TRUE, "true")
            choice.addItem(messages.BOOLEAN_FALSE, "false")
            choice.setPlaceholderText(messages.NO_VALUE_SHOWN)
            # No value shows an empty choice, never a preselected Si: unchecking "Sin valor" must be followed by an
            # explicit choice (Guardar stays disabled until then).
            choice.setCurrentIndex({"true": 0, "false": 1}.get(row.value or "", -1))
            choice.currentIndexChanged.connect(lambda _index: owner.refresh())
            self.editor = choice
        self.editor.setObjectName("attributeEditor")
        self.none.setChecked(row.value is None)
        self.none.toggled.connect(lambda _checked: owner.refresh())

    def _refused(self, owner: DocumentAttributesDialog) -> None:
        self.notice = messages.ATTRIBUTE_TEXT_CHARACTER_REFUSED
        owner.refresh()

    def raw(self) -> str:
        """What the editor holds now, as typed (before any conversion)."""
        if isinstance(self.editor, QPlainTextEdit):
            return self.editor.toPlainText()
        if isinstance(self.editor, QLineEdit):
            return self.editor.text()
        if isinstance(self.editor, QDateEdit):
            day = self.editor.date()
            return f"{day.year():04d}-{day.month():02d}-{day.day():02d}"
        assert isinstance(self.editor, QComboBox)
        data = self.editor.currentData()
        return "" if data is None else str(data)

    def candidate(self) -> str | None:
        """The canonical text this row would store, or ``None`` for no value (not yet validated)."""
        if self.none.isChecked():
            return None
        text = self.raw()
        if self.kind is AttributeType.TEXT and self.row.value is not None and text == self.original_view:
            return self.row.value  # untouched: exactly what is stored, whatever the editor makes of it
        return suggest_number(text) if self.kind is AttributeType.NUMBER else text


class DocumentAttributesDialog(QDialog):
    """Every attribute of a document with one editor each; **Sin valor** removes an assigned value."""

    def __init__(self, parent: QWidget | None, document_name: str, rows: tuple[AttributeValueRow, ...]) -> None:
        super().__init__(parent)
        self.setWindowTitle(messages.EDIT_DOCUMENT_ATTRIBUTES.rstrip("\u2026"))
        self.setAccessibleName(messages.EDIT_DOCUMENT_ATTRIBUTES.rstrip("\u2026"))
        self.setObjectName("documentAttributes")
        self._rows = [_Row(row, self) for row in rows]
        self._title_labels: list[QLabel] = []
        area = usable_screen_area(parent or self)
        title_width = min(230, max(140, area.width() // 4))
        self.banner = QLabel("")
        self.banner.setObjectName("attributeBanner")
        self.banner.setAccessibleName(messages.BANNER_ACCESSIBLE)
        self.banner.setWordWrap(True)
        self._validation_announcer = accessibility.ValidationAnnouncer(self.banner, self)
        self._last_error = ""
        grid = QGridLayout()
        grid.setColumnStretch(1, 1)
        grid.setHorizontalSpacing(12)
        for index, entry in enumerate(self._rows):
            title = QLabel(messages.attribute_row_title(entry.row.name, entry.kind))
            title.setWordWrap(True)
            title.setObjectName("attributeRowTitle")
            title.setToolTip(entry.row.description or entry.row.name)
            title.setAlignment(Qt.AlignmentFlag.AlignTop)
            title.setFixedWidth(title_width)
            title.setBuddy(entry.editor)
            self._title_labels.append(title)
            type_label = messages.attribute_type_label(entry.kind)
            entry.editor.setAccessibleName(f"{entry.row.name} ({type_label})")
            entry.none.setAccessibleName(messages.attribute_no_value_accessible(entry.row.name))
            cell = QVBoxLayout()
            cell.addWidget(entry.editor)
            cell.addWidget(entry.message)
            grid.addWidget(title, index, 0)
            grid.addLayout(cell, index, 1)
            grid.addWidget(entry.none, index, 2, Qt.AlignmentFlag.AlignTop)
        grid.setRowStretch(len(self._rows), 1)  # spare height goes below the last row, not between rows
        inner = QWidget()
        inner.setLayout(grid)
        scroll = QScrollArea()
        scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        scroll.setWidgetResizable(True)
        scroll.setWidget(inner)
        self.buttons = QDialogButtonBox()
        self.save = self.buttons.addButton("Guardar", QDialogButtonBox.ButtonRole.AcceptRole)
        self.buttons.addButton("Cancelar", QDialogButtonBox.ButtonRole.RejectRole)
        self.buttons.accepted.connect(self._accept)
        self.buttons.rejected.connect(self.reject)
        prompt_label = QLabel(messages.attribute_editor_prompt(document_name))
        prompt_label.setWordWrap(True)
        layout = QVBoxLayout(self)
        layout.addWidget(prompt_label)
        layout.addWidget(self.banner)
        layout.addWidget(scroll)
        layout.addWidget(self.buttons)
        self.refresh()
        self._validation_announcer.reset(self._last_error)
        fit_dialog_to_screen(self, QSize(780, 520), minimum=QSize(460, 320))

    def refresh(self) -> None:
        """Validate every row, show what would be stored or why not, and enable **Guardar** only if all are valid."""
        all_valid = True
        first_error = ""
        for entry in self._rows:
            entry.editor.setEnabled(not entry.none.isChecked())
            candidate = entry.candidate()
            if candidate is None:
                entry.message.setText(messages.NO_VALUE_NOTE)
                entry.editor.setAccessibleDescription(messages.NO_VALUE_NOTE)
                continue
            try:
                check_canonical(entry.kind, candidate)
            except ValidationError as exc:
                err_text = messages.attribute_value_text(entry.kind, str(exc.detail.get("reason", "")))
                entry.message.setText(err_text)
                entry.editor.setAccessibleDescription(err_text)
                if not first_error:
                    first_error = err_text
                all_valid = False
                continue
            raw = entry.raw()
            note_text = (
                messages.attribute_canonical_note(entry.kind, candidate, converted=candidate != raw)
                if entry.kind in (AttributeType.NUMBER, AttributeType.DATE)
                else (entry.notice or entry.readonly_note)
            )
            entry.message.setText(note_text)
            entry.editor.setAccessibleDescription(note_text)
            if entry.notice and not first_error:
                first_error = entry.notice
            entry.notice = ""  # a refused character is reported once, until the next change

        self._last_error = first_error
        self._validation_announcer.notify(first_error)
        self.save.setEnabled(all_valid)

    def _accept(self) -> None:
        converted = [e for e in self._rows if e.kind is AttributeType.NUMBER and not e.none.isChecked()]
        converted = [e for e in converted if e.candidate() != e.raw()]
        if converted:  # a conversion is shown first and saved only by the next Guardar
            for entry in converted:
                assert isinstance(entry.editor, QLineEdit)
                entry.editor.setText(str(entry.candidate()))
            self.banner.setText(messages.ATTRIBUTE_CONVERTED_BANNER)
            self.banner.setAccessibleDescription(messages.ATTRIBUTE_CONVERTED_BANNER)
            accessibility.announce(self.banner, messages.ATTRIBUTE_CONVERTED_BANNER, assertive=False)
            return
        self.accept()

    def result_values(self) -> dict[AttributeId, str | None]:
        """The value each attribute should have after saving (``None`` = no value), for every row shown."""
        return {entry.row.attribute_id: entry.candidate() for entry in self._rows}
