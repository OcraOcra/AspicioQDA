"""The document-filter dialog and the summary label of the **Documentos** navigator (Stage A7.6).

``DocumentFilterDialog`` only collects a choice: checkable groups, and for every attribute the stored values (with how
many documents hold each) and a **Sin valor** choice. It never edits groups, attributes or documents. What it returns is
a ``DocumentFilter`` of ids and exact canonical values; the application checks it again (``filter_documents``), so what
this dialog shows is a convenience, never the guarantee. A value no document holds any more is still listed, with count
0, when it is selected, so it can be seen and unchecked. Texts that could look alike (NFC and NFD spellings, no-break
space, trailing spaces...) are listed as separate choices and get their code points in the label; nothing is
normalized.

``ElidedLabel`` is the compact summary line: one line of constant height whose long text is cut with an ellipsis at the
right edge and never widens the window (the full text is its tooltip and accessible name).
"""

from collections.abc import Callable, Iterable
from functools import cmp_to_key
from typing import Final

from PySide6.QtCore import QCollator, QLocale, QSize, Qt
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

from aspicioqda.app.document_filters import DocumentFilterOptions, ambiguous_values
from aspicioqda.domain.document_filter import AttributeCondition, DocumentFilter
from aspicioqda.domain.ids import AttributeId, DocumentGroupId
from aspicioqda.ui import messages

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
        self.setWordWrap(False)
        policy = QSizePolicy.Policy.Preferred if natural else QSizePolicy.Policy.Ignored
        self.setSizePolicy(policy, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(self.fontMetrics().height() + 4)
        self.setText(text)  # also the tooltip and the accessible name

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
        self.setObjectName("documentFilter")
        self.options = options
        explanation = QLabel(messages.FILTER_DIALOG_EXPLANATION)
        explanation.setObjectName("filterExplanation")
        explanation.setWordWrap(True)
        self.tree = QTreeWidget()
        self.tree.setObjectName("filterChoices")
        self.tree.setHeaderHidden(True)
        self.tree.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.setAccessibleName(messages.FILTER_CHOICES_ACCESSIBLE)
        self.tree.setMinimumWidth(360)
        self.tree.setMinimumHeight(280)
        self._fill(selected)
        self.buttons = QDialogButtonBox()
        self.apply_button = self.buttons.addButton(messages.FILTER_APPLY, QDialogButtonBox.ButtonRole.AcceptRole)
        self.buttons.addButton(messages.FILTER_CANCEL, QDialogButtonBox.ButtonRole.RejectRole)
        self.clear_button = self.buttons.addButton(messages.FILTER_CLEAR_ALL, QDialogButtonBox.ButtonRole.ResetRole)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.clear_button.clicked.connect(self.clear_all)
        layout = QVBoxLayout(self)
        layout.addWidget(explanation)
        layout.addWidget(self.tree, 1)
        layout.addWidget(self.buttons)
        self.setTabOrder(self.tree, self.apply_button)
        self.resize(540, 560)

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
            else:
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
