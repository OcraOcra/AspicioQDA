"""The document-filter dialog and the summary label of the **Documentos** navigator (Stage A7.6).

``DocumentFilterDialog`` only collects a choice: checkable groups, and for every attribute the stored values (with how
many documents hold each) and a **Sin valor** choice. It never edits groups, attributes or documents. What it returns is
a ``DocumentFilter`` of ids and exact canonical values; the application checks it again (``filter_documents``), so what
this dialog shows is a convenience, never the guarantee. A value no document holds any more is still listed, with count
0, when it is selected, so it can be seen and unchecked. Texts that could look alike (NFC and NFD spellings, no-break
space, trailing spaces...) are listed as separate choices and get their code points in the label; nothing is
normalized.

``RetrievalFilterDialog`` (Stage A9.2b) is the same dialog with a **Documentos** section in front: it takes the
``RetrievalFilterOptions`` and the ``RetrievalFilter`` the window holds and returns a new ``RetrievalFilter``. The
groups and attributes are the A7.6 dialog's own (no second implementation of "Sin valor", canonical values or look-alike
labels). It is session-only and standalone: it reads and writes nothing, knows no window and no navigator filter, and
leaves the criteria it was given unchanged whether the person applies or cancels.

``ElidedLabel`` is the compact summary line: one line of constant height whose long text is cut with an ellipsis at the
right edge and never widens the window (the full text is its tooltip and accessible name).
"""

from collections.abc import Callable, Iterable, Sequence
from functools import cmp_to_key
from typing import Final

from PySide6.QtCore import QCollator, QEvent, QLocale, QSize, Qt
from PySide6.QtGui import QPainter, QPaintEvent, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QSizePolicy,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from aspicioqda.app.document_filters import DocumentFilterOptions, ambiguous_values, include_selected
from aspicioqda.app.retrieval import DocumentChoice, RetrievalFilterOptions
from aspicioqda.domain.document_filter import AttributeCondition, DocumentFilter, check_condition_values
from aspicioqda.domain.errors import ValidationError
from aspicioqda.domain.ids import AttributeId, DocumentGroupId, DocumentId
from aspicioqda.domain.retrieval_filter import RetrievalFilter
from aspicioqda.ui import accessibility, messages
from aspicioqda.ui.layout_utils import fit_dialog_to_screen

#: Item data of a choice: ``("group", id)``, ``("value", attribute id, value)`` or ``("missing", attribute id)``.
CHOICE_ROLE: Final = Qt.ItemDataRole.UserRole


def sorted_by_name[T](items: Iterable[T], name: Callable[[T], str], tie: Callable[[T], str]) -> list[T]:
    """``items`` in Spanish collation of ``name``, then exact code points, then ``tie`` (deterministic for names that
    look alike; the same ordering the window's group and attribute lists use)."""
    collator = QCollator(QLocale("es"))

    def order(a: T, b: T) -> int:
        left, right = name(a), name(b)
        return collator.compare(left, right) or (left > right) - (left < right) or (tie(a) > tie(b)) - (tie(a) < tie(b))

    return sorted(items, key=cmp_to_key(order))


class ElidedLabel(QLabel):
    """One line of constant height; text longer than the label is elided on the right and never widens the layout."""

    def __init__(self, text: str = "", parent: QWidget | None = None, *, natural: bool = False) -> None:
        """``natural``: the label asks for the width of its text (a heading) but can still shrink below it; otherwise
        (a summary) it asks for nothing and takes whatever space is left."""
        super().__init__(parent)
        self._natural = natural
        self._auto_height = True
        self.setProperty(accessibility.NONREDUNDANT_LABEL_PROPERTY, True)
        accessibility.ensure_accessible_factory()
        self.setWordWrap(False)
        policy = QSizePolicy.Policy.Preferred if natural else QSizePolicy.Policy.Ignored
        self.setSizePolicy(policy, QSizePolicy.Policy.Fixed)
        self._sync_height()
        self.setText(text)  # also the tooltip and the accessible name

    def set_auto_height(self, enabled: bool) -> None:
        """Enable or disable automatic single-line fixed-height scaling on font/style changes."""
        self._auto_height = enabled

    def _sync_height(self) -> None:
        if self._auto_height:
            self.setFixedHeight(self.fontMetrics().height() + 4)
        self.updateGeometry()
        self.update()

    def changeEvent(self, event: QEvent) -> None:  # Qt override
        super().changeEvent(event)
        if event.type() in (
            QEvent.Type.FontChange,
            QEvent.Type.ApplicationFontChange,
            QEvent.Type.StyleChange,
        ):
            self._sync_height()

    def minimumSizeHint(self) -> QSize:  # Qt override: the text never sets a minimum width
        return QSize(0, self.height())

    def sizeHint(self) -> QSize:  # Qt override
        wanted = self.fontMetrics().horizontalAdvance(self.text()) if self._natural else 0
        return QSize(wanted, self.height())

    def setText(self, text: str) -> None:  # Qt override: the full text is also the tooltip and the accessible name
        super().setText(text)
        self.setToolTip(text)
        self.setAccessibleName(text)
        self.update()

    def set_content(self, text: str, detail: str, full: str | None = None) -> None:
        """The visible text and, as tooltip and accessible name, ``full`` (default: the text) followed by ``detail``
        (the unelided description of what the text summarizes)."""
        super().setText(text)
        whole = text if full is None else full
        full = f"{whole} \u2014 {detail}" if whole and detail else whole
        self.setToolTip(full)
        self.setAccessibleName(full)
        self.update()

    def shown_text(self) -> str:
        """The text as painted now (elided to the current width)."""
        rect = self.contentsRect()
        return self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, max(rect.width(), 0))

    def paintEvent(self, event: QPaintEvent) -> None:  # Qt override
        painter = QPainter(self)
        self.style().drawItemText(
            painter,
            self.contentsRect(),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            self.palette(),
            self.isEnabled(),
            self.shown_text(),
            QPalette.ColorRole.WindowText,
        )


class DocumentFilterDialog(QDialog):
    """Groups and attribute values as checkable choices. **Aplicar** accepts, **Cancelar** discards, **Quitar todos**
    unchecks every choice (the dialog stays open until the person applies or cancels)."""

    def __init__(self, parent: QWidget | None, options: DocumentFilterOptions, selected: DocumentFilter) -> None:
        super().__init__(parent)
        self.setWindowTitle(messages.FILTER_DIALOG_TITLE)
        self.setAccessibleName(messages.FILTER_DIALOG_TITLE)
        self.setObjectName("documentFilter")
        self.options = options
        explanation = QLabel(messages.FILTER_DIALOG_EXPLANATION)
        explanation.setObjectName("filterExplanation")
        explanation.setWordWrap(True)
        self.explanation = explanation
        self.tree = QTreeWidget()
        self.tree.setObjectName("filterChoices")
        self.tree.setHeaderHidden(True)
        self.tree.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.setAccessibleName(messages.FILTER_CHOICES_ACCESSIBLE)
        explanation.setBuddy(self.tree)
        self.tree.setMinimumWidth(360)
        self.tree.setMinimumHeight(160)
        self._fill(selected)
        self.buttons = QDialogButtonBox()
        self.apply_button = self.buttons.addButton(messages.FILTER_APPLY, QDialogButtonBox.ButtonRole.AcceptRole)
        self.cancel_button = self.buttons.addButton(messages.FILTER_CANCEL, QDialogButtonBox.ButtonRole.RejectRole)
        self.clear_button = self.buttons.addButton(messages.FILTER_CLEAR_ALL, QDialogButtonBox.ButtonRole.ResetRole)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.clear_button.clicked.connect(self.clear_all)
        layout = QVBoxLayout(self)
        layout.addWidget(explanation)
        layout.addWidget(self.tree, 1)
        layout.addWidget(self.buttons)
        self.setTabOrder(self.tree, self.apply_button)
        self.setTabOrder(self.apply_button, self.cancel_button)
        self.setTabOrder(self.cancel_button, self.clear_button)
        fit_dialog_to_screen(self, QSize(540, 560), minimum=QSize(380, 260))

    # --- building ---------------------------------------------------------------------------------------------------

    @staticmethod
    def _choice(parent: QTreeWidgetItem, label: str, data: tuple[str, ...], checked: bool, tip: str = "") -> None:
        item = QTreeWidgetItem(parent, [label])
        item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable)
        item.setCheckState(0, Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        item.setData(0, CHOICE_ROLE, data)
        item.setToolTip(0, tip or label)

    def _section(self, title: str) -> QTreeWidgetItem:
        section = QTreeWidgetItem(self.tree, [title])
        section.setFlags(Qt.ItemFlag.ItemIsEnabled)  # a heading: neither checkable nor selectable
        section.setToolTip(0, title)
        font = section.font(0)
        font.setBold(True)
        section.setFont(0, font)
        return section

    def _fill(self, selected: DocumentFilter) -> None:
        groups = self._section(messages.FILTER_GROUPS_SECTION)
        if not self.options.groups:
            self._choice_hint(groups, messages.FILTER_NO_GROUPS)
        for group in sorted_by_name(self.options.groups, lambda g: g.name, lambda g: g.group_id):
            self._choice(
                groups,
                messages.filter_group_label(group.name, group.member_count),
                ("group", group.group_id),
                group.group_id in selected.group_ids,
                group.name,
            )
        if not self.options.attributes:
            self._choice_hint(self._section(messages.FILTER_ATTRIBUTES_SECTION), messages.FILTER_NO_ATTRIBUTES)
        for attribute in sorted_by_name(self.options.attributes, lambda a: a.name, lambda a: a.attribute_id):
            kind = str(attribute.value_type)
            condition = selected.condition_for(attribute.attribute_id)
            chosen = condition.values if condition is not None else frozenset()
            section = self._section(messages.filter_attribute_section(attribute.name, kind))
            section.setToolTip(0, attribute.name)
            self._choice(
                section,
                messages.filter_missing_label(attribute.missing_count),
                ("missing", attribute.attribute_id),
                condition is not None and condition.include_missing,
                messages.FILTER_MISSING_TIP,
            )
            values = [choice.value for choice in attribute.values]

            def display(value: str, kind: str = kind) -> str:
                return messages.attribute_value_display(kind, value)

            flagged = ambiguous_values(values, display)
            ordered = list(attribute.values)
            if kind == "text":  # numbers, dates and booleans arrive in the order of their type
                ordered = sorted_by_name(ordered, lambda c: c.value, lambda c: "")
            for choice in ordered:
                label = messages.filter_value_label(kind, choice.value, choice.count, choice.value in flagged)
                tip = messages.FILTER_ZERO_COUNT_TIP if choice.count == 0 else ""
                self._choice(
                    section,
                    label,
                    ("value", attribute.attribute_id, choice.value),
                    choice.value in chosen,
                    f"{tip} {choice.value}".strip() if choice.count == 0 else choice.value,
                )
        self.tree.expandAll()
        first = self._first_choice()
        if first is not None:
            self.tree.setCurrentItem(first)

    @staticmethod
    def _choice_hint(parent: QTreeWidgetItem, text: str) -> None:
        hint = QTreeWidgetItem(parent, [text])
        hint.setFlags(Qt.ItemFlag.ItemIsEnabled)

    # --- reading and clearing ---------------------------------------------------------------------------------------

    def _choices(self) -> list[tuple[QTreeWidgetItem, tuple[str, ...]]]:
        found: list[tuple[QTreeWidgetItem, tuple[str, ...]]] = []
        for top in range(self.tree.topLevelItemCount()):
            section = self.tree.topLevelItem(top)
            assert section is not None
            for row in range(section.childCount()):
                item = section.child(row)
                assert item is not None
                data = item.data(0, CHOICE_ROLE)
                if data is not None:
                    found.append((item, tuple(data)))
        return found

    def _first_choice(self) -> QTreeWidgetItem | None:
        choices = self._choices()
        return choices[0][0] if choices else None

    def criteria(self) -> DocumentFilter:
        """The filter the checked choices describe (ids and exact stored values; never a name or a label)."""
        groups: set[DocumentGroupId] = set()
        values: dict[AttributeId, set[str]] = {}
        missing: set[AttributeId] = set()
        for item, data in self._choices():
            if item.checkState(0) != Qt.CheckState.Checked:
                continue
            if data[0] == "group":
                groups.add(DocumentGroupId(data[1]))
            elif data[0] == "value":
                values.setdefault(AttributeId(data[1]), set()).add(data[2])
            elif data[0] == "missing":  # any other kind belongs to a subclass (the retrieval dialog's documents)
                missing.add(AttributeId(data[1]))
        conditions = [
            AttributeCondition(attribute_id, frozenset(values.get(attribute_id, ())), attribute_id in missing)
            for attribute_id in sorted(values.keys() | missing)
        ]
        return DocumentFilter.of(groups, conditions)

    def clear_all(self) -> None:
        """Uncheck every choice."""
        for item, _data in self._choices():
            item.setCheckState(0, Qt.CheckState.Unchecked)

    def labels(self) -> list[str]:
        """The visible text of every choice, in order (used by tests and screenshots)."""
        return [item.text(0) for item, _data in self._choices()]


# --- the retrieval-filter dialog (Stage A9.2b) ------------------------------------------------------------------------

RETRIEVAL_TITLE: Final = "Filtrar citas codificadas"
RETRIEVAL_EXPLANATION: Final = (
    "Se muestran las citas codificadas de los documentos que cumplen todo lo marcado. "
    "Documentos: basta con ser uno de los marcados (O). "
    "Grupos: basta con pertenecer a uno de los marcados (O). "
    "Dentro de un atributo basta con uno de sus valores marcados, o \u00abSin valor\u00bb (O). "
    "Los documentos, los grupos y cada atributo con valores marcados se combinan todos a la vez (Y). "
    "La comparaci\u00f3n es exacta: distingue may\u00fasculas, tildes, espacios y formas Unicode. "
    "Este filtro solo vale para esta sesi\u00f3n y no es el de la lista de documentos."
)
RETRIEVAL_CHOICES_ACCESSIBLE: Final = "Opciones del filtro de citas codificadas"
RETRIEVAL_DOCUMENTS_SECTION: Final = "Documentos"
RETRIEVAL_NO_DOCUMENTS: Final = "No hay documentos."
RETRIEVAL_STALE_SECTION: Final = "Ya no existen"
RETRIEVAL_STALE_TIP: Final = "Esta referencia ya no existe en el proyecto; se conserva marcada hasta que la desmarque."
RETRIEVAL_STALE_DOCUMENT: Final = "Documento que ya no existe"
RETRIEVAL_STALE_GROUP: Final = "Grupo que ya no existe"
RETRIEVAL_STALE_ATTRIBUTE: Final = "Atributo que ya no existe"


def retrieval_document_label(name: str, document_id: DocumentId, *, look_alike: bool, id_prefix: int = 0) -> str:
    """One document as a choice: its name; for a name that could look like another document's, or that hides
    characters, its code points (as the attribute values do); and, when ``id_prefix`` is not 0 (another document has
    exactly the same name), that many leading characters of its stable id (the id, never the name, is what the choice
    stands for)."""
    shown = name
    if look_alike or messages.has_invisible_text(name):
        shown = f"{shown} [{messages.codepoints_text(name)}]"
    if id_prefix:
        shown = f"{shown} (id {document_id[:id_prefix]})"
    return shown


def shortest_unique_prefixes(ids: Iterable[str], minimum: int = 8) -> int:
    """The shortest prefix length (at least ``minimum``) at which all the distinct ``ids`` differ."""
    distinct = set(ids)
    length = minimum
    while length < max(map(len, distinct), default=0) and len({i[:length] for i in distinct}) < len(distinct):
        length += 1
    return length


def retrieval_document_disambiguation(documents: Sequence[DocumentChoice]) -> tuple[frozenset[str], dict[str, int]]:
    """Find look-alike names and the unique ID prefix length for each exactly repeated name."""
    by_name: dict[str, list[DocumentId]] = {}
    for document in documents:
        by_name.setdefault(document.name, []).append(document.document_id)
    look_alike = ambiguous_values(by_name)
    prefixes = {name: shortest_unique_prefixes(ids) for name, ids in by_name.items() if len(ids) > 1}
    return look_alike, prefixes


class RetrievalFilterDialog(DocumentFilterDialog):
    """The retrieval filter as checkable choices: **Documentos** in front of the A7.6 groups and attributes.

    Input: the ``RetrievalFilterOptions`` and the current ``RetrievalFilter``. Output: ``retrieval_filter()``, a new
    immutable ``RetrievalFilter`` of ids and exact stored values (``criteria()`` is the inherited group-and-attribute
    part only). Documents are chosen by stable id; the name is only the label. A selected value that no document holds
    any more is listed at count 0 (``include_selected``); a selected document, group or attribute that no longer exists
    is listed under **Ya no existen**, checked, and kept until the person unchecks it (pruning after a deletion is the
    window's business, never this dialog's). **Aplicar** accepts, **Cancelar** discards, **Quitar todos** unchecks
    everything; the criteria passed in are never modified."""

    def __init__(self, parent: QWidget | None, options: RetrievalFilterOptions, selected: RetrievalFilter) -> None:
        types = {attribute.attribute_id: attribute.value_type for attribute in options.filters.attributes}
        valid: list[AttributeCondition] = []
        self._stale_conditions: dict[AttributeId, AttributeCondition] = {}
        for condition in selected.documents.conditions:
            try:
                check_condition_values(DocumentFilter.of([], [condition]), types)
            except ValidationError:
                self._stale_conditions[condition.attribute_id] = condition
            else:
                valid.append(condition)
        available_selection = DocumentFilter.of(selected.documents.group_ids, valid)
        super().__init__(parent, include_selected(options.filters, available_selection), available_selection)
        self.retrieval_options = options
        self.setWindowTitle(RETRIEVAL_TITLE)
        self.setAccessibleName(RETRIEVAL_TITLE)
        self.setObjectName("retrievalFilter")
        self._validation_announcer = accessibility.ValidationAnnouncer(self.explanation, self)
        self.explanation.setText(RETRIEVAL_EXPLANATION)
        self.tree.setAccessibleName(RETRIEVAL_CHOICES_ACCESSIBLE)
        known_groups = self.options.group_ids
        self._add_documents(options.documents, selected.document_ids)
        self._add_stale(
            sorted(d for d in selected.document_ids if d not in options.document_ids),
            sorted(g for g in selected.documents.group_ids if g not in known_groups),
        )
        self.tree.expandAll()
        first = self._first_choice()
        if first is not None:
            self.tree.setCurrentItem(first)
        if self._stale_conditions:
            self.tree.itemChanged.connect(self._update_incompatible_selection)
        fit_dialog_to_screen(self, QSize(540, 560), minimum=QSize(380, 260))

    def _has_incompatible_selection(self) -> bool:
        selected = self.criteria().attribute_ids
        return any(
            data[0] == "stale_attribute" and data[1] in selected and item.checkState(0) == Qt.CheckState.Checked
            for item, data in self._choices()
        )

    def _update_incompatible_selection(self) -> None:
        conflict = self._has_incompatible_selection()
        self.apply_button.setEnabled(not conflict)
        text = (
            "Desmarque la condici\u00f3n incompatible o las opciones nuevas de ese atributo para poder aplicar."
            if conflict
            else RETRIEVAL_EXPLANATION
        )
        self.explanation.setText(text)
        self._validation_announcer.notify(text if conflict else "")

    def accept(self) -> None:
        if not self._has_incompatible_selection():
            super().accept()

    @classmethod
    def ask(
        cls, parent: QWidget | None, options: RetrievalFilterOptions, current: RetrievalFilter
    ) -> RetrievalFilter | None:
        """Run the dialog modally: the new filter if the person applies, ``None`` if they cancel."""
        dialog = cls(parent, options, current)
        return dialog.retrieval_filter() if dialog.exec() == QDialog.DialogCode.Accepted else None

    # --- building -----------------------------------------------------------------------------------------------------

    def _to_front(self, section: QTreeWidgetItem) -> None:
        self.tree.takeTopLevelItem(self.tree.indexOfTopLevelItem(section))
        self.tree.insertTopLevelItem(0, section)

    def _add_documents(self, documents: Sequence[DocumentChoice], selected: frozenset[DocumentId]) -> None:
        section = self._section(RETRIEVAL_DOCUMENTS_SECTION)
        if not documents:
            self._choice_hint(section, RETRIEVAL_NO_DOCUMENTS)
        look_alike, prefixes = retrieval_document_disambiguation(documents)
        for document in sorted_by_name(documents, lambda d: d.name, lambda d: d.document_id):
            prefix = prefixes.get(document.name, 0)
            label = retrieval_document_label(
                document.name, document.document_id, look_alike=document.name in look_alike, id_prefix=prefix
            )
            tip = f"{document.name} \u2014 id {document.document_id}" if prefix else document.name
            self._choice(section, label, ("document", document.document_id), document.document_id in selected, tip)
        self._to_front(section)

    def _add_stale(self, documents: list[DocumentId], groups: list[DocumentGroupId]) -> None:
        if not (documents or groups or self._stale_conditions):
            return
        section = self._section(RETRIEVAL_STALE_SECTION)
        for document_id in documents:
            text = f"{RETRIEVAL_STALE_DOCUMENT} ({document_id})"
            self._choice(section, text, ("stale_document", document_id), True, f"{text}. {RETRIEVAL_STALE_TIP}")
        for group_id in groups:
            text = f"{RETRIEVAL_STALE_GROUP} ({group_id})"
            self._choice(section, text, ("stale_group", group_id), True, f"{text}. {RETRIEVAL_STALE_TIP}")
        for attribute_id in sorted(self._stale_conditions):
            title = (
                "Condici\u00f3n incompatible con el tipo actual"
                if attribute_id in self.options.attribute_ids
                else RETRIEVAL_STALE_ATTRIBUTE
            )
            text = f"{title} ({attribute_id})"
            self._choice(section, text, ("stale_attribute", attribute_id), True, f"{text}. {RETRIEVAL_STALE_TIP}")
        self._to_front(section)

    # --- reading ------------------------------------------------------------------------------------------------------

    def retrieval_filter(self) -> RetrievalFilter:
        """The filter the checked choices describe: a new ``RetrievalFilter`` (ids and exact stored values; never a name
        or a label). Checked references that no longer exist are part of it, as they were given."""
        if self._has_incompatible_selection():
            raise ValueError("incompatible attribute selections")
        documents: set[DocumentId] = set()
        selected = self.criteria()
        groups = set(selected.group_ids)
        conditions = {condition.attribute_id: condition for condition in selected.conditions}
        for item, data in self._choices():
            if item.checkState(0) != Qt.CheckState.Checked:
                continue
            if data[0] in ("document", "stale_document"):
                documents.add(DocumentId(data[1]))
            elif data[0] == "stale_group":
                groups.add(DocumentGroupId(data[1]))
            elif data[0] == "stale_attribute":
                attribute_id = AttributeId(data[1])
                conditions[attribute_id] = self._stale_conditions[attribute_id]
        return RetrievalFilter.of(documents, DocumentFilter.of(groups, conditions.values()))
