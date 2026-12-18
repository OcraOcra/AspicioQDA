"""Pure-UI configuration dialog for comparative retrieval (Stage A11.3).

Collects one target code (optionally including subcodes), one comparison axis (``Grupos de documentos`` or
``Atributo``), and an ordered selection of ``2..20`` slices (``MIN_COMPARISON_SLICES``..``MAX_COMPARISON_SLICES``).

Design contracts enforced here (D2, D3, D4):
- No base ``RetrievalFilter`` is nested or offered (pure slice comparison only).
- ``GroupComparison`` lists only real user-defined document groups and explicitly excludes any synthetic "Sin grupo".
- ``AttributeComparison`` explicitly offers ``Sin valor`` (``AttributeSliceSpec(value=None)``) alongside concrete
  canonical attribute values, preserving Spanish collation and look-alike Unicode code-point disambiguation.
- Zero SQLite, zero file I/O, zero raw HTML, and pure ASCII source.
"""

from __future__ import annotations

from typing import Final

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from aspicioqda.app.document_filters import AttributeChoices, DocumentFilterOptions, ValueChoice, ambiguous_values
from aspicioqda.app.queries import CodeNode
from aspicioqda.domain.comparative import (
    MAX_COMPARISON_SLICES,
    MIN_COMPARISON_SLICES,
    AttributeComparison,
    AttributeSliceSpec,
    ComparativeQuery,
    ComparisonAxis,
    GroupComparison,
)
from aspicioqda.domain.errors import ValidationError
from aspicioqda.domain.ids import AttributeId, CodeId, DocumentGroupId
from aspicioqda.ui import accessibility, messages, theme
from aspicioqda.ui.code_tree import code_label
from aspicioqda.ui.filter_dialog import sorted_by_name
from aspicioqda.ui.layout_utils import fit_dialog_to_screen

#: Item data for one slice row: ``("group", group_id)``, ``("value", canonical_value)`` or ``("missing", None)``.
SLICE_ROLE: Final = Qt.ItemDataRole.UserRole


class ComparisonDialog(QDialog):
    """Modal configuration dialog producing one validated immutable ``ComparativeQuery``."""

    def __init__(
        self,
        parent: QWidget | None,
        codes: tuple[CodeNode, ...],
        options: DocumentFilterOptions,
        *,
        current: ComparativeQuery | None = None,
        preselected_code_id: CodeId | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("comparisonDialog")
        self.setWindowTitle(messages.COMPARISON_DIALOG_TITLE)
        self.setAccessibleName(messages.COMPARISON_DIALOG_TITLE)
        self._codes = codes
        self._options = options
        self._current = current
        self._attributes_by_id: dict[AttributeId, AttributeChoices] = {
            attr.attribute_id: attr for attr in options.attributes
        }
        self._rebuilding = False

        explanation = QLabel(messages.COMPARISON_DIALOG_EXPLANATION)
        explanation.setObjectName("comparisonDialogExplanation")
        explanation.setTextFormat(Qt.TextFormat.PlainText)
        explanation.setWordWrap(True)

        # --- Target code & subcode toggle -------------------------------------------------------------------------
        code_label_widget = QLabel(messages.COMPARISON_DIALOG_CODE_LABEL)
        code_label_widget.setTextFormat(Qt.TextFormat.PlainText)
        self.code_combo = QComboBox()
        self.code_combo.setObjectName("comparisonCodeCombo")
        self.code_combo.setAccessibleName(messages.COMPARISON_DIALOG_CODE_LABEL.rstrip(":"))
        code_label_widget.setBuddy(self.code_combo)
        self._fill_codes(preselected_code_id)

        self.include_subcodes_check = QCheckBox(messages.INCLUDE_SUBCODES)
        self.include_subcodes_check.setObjectName("comparisonIncludeSubcodes")
        self.include_subcodes_check.setChecked(current.include_subcodes if current is not None else False)

        # --- Axis selector ----------------------------------------------------------------------------------------
        axis_label = QLabel(messages.COMPARISON_DIALOG_AXIS_LABEL)
        axis_label.setTextFormat(Qt.TextFormat.PlainText)
        self.groups_radio = QRadioButton(messages.COMPARISON_AXIS_GROUPS)
        self.groups_radio.setObjectName("comparisonAxisGroups")
        self.attribute_radio = QRadioButton(messages.COMPARISON_AXIS_ATTRIBUTE)
        self.attribute_radio.setObjectName("comparisonAxisAttribute")
        self.axis_group = QButtonGroup(self)
        self.axis_group.addButton(self.groups_radio)
        self.axis_group.addButton(self.attribute_radio)
        axis_row = QHBoxLayout()
        axis_row.addWidget(axis_label)
        axis_row.addWidget(self.groups_radio)
        axis_row.addWidget(self.attribute_radio)
        axis_row.addStretch(1)

        # --- Attribute picker (active only for Atributo axis) -----------------------------------------------------
        self.attribute_label = QLabel(messages.COMPARISON_DIALOG_ATTRIBUTE_LABEL)
        self.attribute_label.setTextFormat(Qt.TextFormat.PlainText)
        self.attribute_combo = QComboBox()
        self.attribute_combo.setObjectName("comparisonAttributeCombo")
        self.attribute_combo.setAccessibleName(messages.COMPARISON_DIALOG_ATTRIBUTE_LABEL.rstrip(":"))
        self.attribute_label.setBuddy(self.attribute_combo)
        self._fill_attributes()
        attr_row = QHBoxLayout()
        attr_row.addWidget(self.attribute_label)
        attr_row.addWidget(self.attribute_combo, 1)

        # --- Ordered slice checklist & reorder controls -----------------------------------------------------------
        slices_label = QLabel(messages.COMPARISON_DIALOG_SLICES_LABEL)
        slices_label.setTextFormat(Qt.TextFormat.PlainText)
        slices_label.setWordWrap(True)
        self.move_up_button = QPushButton(messages.COMPARISON_DIALOG_MOVE_UP)
        self.move_up_button.setObjectName("comparisonSliceUp")
        self.move_up_button.setAccessibleName(messages.COMPARISON_MOVE_UP_ACCESSIBLE)
        self.move_down_button = QPushButton(messages.COMPARISON_DIALOG_MOVE_DOWN)
        self.move_down_button.setObjectName("comparisonSliceDown")
        self.move_down_button.setAccessibleName(messages.COMPARISON_MOVE_DOWN_ACCESSIBLE)
        self.move_up_button.clicked.connect(lambda: self._move_current_slice(-1))
        self.move_down_button.clicked.connect(lambda: self._move_current_slice(1))
        slices_header = QHBoxLayout()
        slices_header.addWidget(slices_label, 1)
        slices_header.addWidget(self.move_up_button)
        slices_header.addWidget(self.move_down_button)

        self.slices_hint = QLabel("")
        self.slices_hint.setObjectName("comparisonSlicesHint")
        self.slices_hint.setTextFormat(Qt.TextFormat.PlainText)
        self.slices_hint.setWordWrap(True)

        self.slices_list = QListWidget()
        self.slices_list.setObjectName("comparisonSlicesList")
        self.slices_list.setAccessibleName(messages.COMPARISON_DIALOG_SLICES_LABEL.rstrip(":"))
        slices_label.setBuddy(self.slices_list)
        self.slices_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.slices_list.setMinimumWidth(360)
        self.slices_list.setMinimumHeight(120)

        self.validation_label = QLabel("")
        self.validation_label.setObjectName("comparisonValidationLabel")
        self.validation_label.setTextFormat(Qt.TextFormat.PlainText)
        self.validation_label.setWordWrap(True)
        self._validation_announcer = accessibility.ValidationAnnouncer(self.validation_label, self)

        self.buttons = QDialogButtonBox()
        self.accept_button = self.buttons.addButton(
            messages.COMPARISON_DIALOG_ACCEPT, QDialogButtonBox.ButtonRole.AcceptRole
        )
        self.accept_button.setObjectName("comparisonAcceptButton")
        self.cancel_button = self.buttons.addButton(
            messages.COMPARISON_DIALOG_CANCEL, QDialogButtonBox.ButtonRole.RejectRole
        )
        self.cancel_button.setObjectName("comparisonCancelButton")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)

        inner = QWidget()
        body = QVBoxLayout(inner)
        body.setContentsMargins(0, 0, 0, 0)
        body.addWidget(explanation)
        body.addWidget(code_label_widget)
        body.addWidget(self.code_combo)
        body.addWidget(self.include_subcodes_check)
        body.addLayout(axis_row)
        body.addLayout(attr_row)
        body.addLayout(slices_header)
        body.addWidget(self.slices_hint)
        body.addWidget(self.slices_list, 1)

        scroll = QScrollArea()
        scroll.setObjectName("comparisonDialogScroll")
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidgetResizable(True)
        scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        scroll.viewport().setFocusPolicy(Qt.FocusPolicy.NoFocus)
        scroll.setWidget(inner)

        layout = QVBoxLayout(self)
        layout.addWidget(scroll, 1)
        layout.addWidget(self.validation_label)
        layout.addWidget(self.buttons)

        self.code_combo.currentIndexChanged.connect(lambda _idx: self._sync_validation())
        self.groups_radio.toggled.connect(self._on_axis_toggled)
        self.attribute_radio.toggled.connect(self._on_axis_toggled)
        self.attribute_combo.currentIndexChanged.connect(lambda _idx: self._rebuild_slices())
        self.slices_list.itemChanged.connect(lambda _item: self._sync_validation())
        self.slices_list.currentRowChanged.connect(lambda _row: self._sync_reorder_buttons())

        if current is not None and current.comparison_axis is ComparisonAxis.ATTRIBUTE:
            self.attribute_radio.setChecked(True)
        else:
            self.groups_radio.setChecked(True)
        self._rebuild_slices()
        self._validation_announcer.reset(self.validation_label.text())
        QWidget.setTabOrder(self.code_combo, self.include_subcodes_check)
        QWidget.setTabOrder(self.include_subcodes_check, self.groups_radio)
        QWidget.setTabOrder(self.groups_radio, self.attribute_radio)
        QWidget.setTabOrder(self.attribute_radio, self.attribute_combo)
        QWidget.setTabOrder(self.attribute_combo, self.slices_list)
        QWidget.setTabOrder(self.slices_list, self.move_up_button)
        QWidget.setTabOrder(self.move_up_button, self.move_down_button)
        QWidget.setTabOrder(self.move_down_button, self.accept_button)
        QWidget.setTabOrder(self.accept_button, self.cancel_button)
        preferred_width = max(520, inner.minimumSizeHint().width() + 28)
        fit_dialog_to_screen(self, QSize(preferred_width, 560), minimum=QSize(380, 320))

    # --- population -----------------------------------------------------------------------------------------------

    def _fill_codes(self, preselected_code_id: CodeId | None) -> None:
        self.code_combo.clear()
        target_code_id = preselected_code_id
        if target_code_id is None and self._current is not None:
            target_code_id = self._current.code_id
        selected_index = -1
        palette = self.palette()
        dpr = self.devicePixelRatioF()
        for index, node in enumerate(self._codes):
            label = f"{'    ' * node.depth}{code_label(node)}"
            self.code_combo.addItem(theme.code_swatch(node.color, palette, dpr), label, node.code_id)
            if node.code_id == target_code_id:
                selected_index = index
        if selected_index >= 0:
            self.code_combo.setCurrentIndex(selected_index)
        elif self.code_combo.count() > 0:
            self.code_combo.setCurrentIndex(0)

    def _fill_attributes(self) -> None:
        self.attribute_combo.clear()
        ordered = sorted_by_name(self._options.attributes, lambda a: a.name, lambda a: a.attribute_id)
        look_alike = ambiguous_values(a.name for a in ordered)
        current_attr_id = (
            self._current.axis.attribute_id
            if self._current is not None and isinstance(self._current.axis, AttributeComparison)
            else None
        )
        selected_index = -1
        for index, attr in enumerate(ordered):
            shown_name = attr.name
            if attr.name in look_alike or messages.has_invisible_text(attr.name):
                shown_name = f"{shown_name} [{messages.codepoints_text(attr.name)}]"
            label = messages.filter_attribute_section(shown_name, str(attr.value_type))
            self.attribute_combo.addItem(label, attr.attribute_id)
            if attr.attribute_id == current_attr_id:
                selected_index = index
        if selected_index >= 0:
            self.attribute_combo.setCurrentIndex(selected_index)
        elif self.attribute_combo.count() > 0:
            self.attribute_combo.setCurrentIndex(0)

    def _on_axis_toggled(self, checked: bool) -> None:
        if checked:
            self._rebuild_slices()
        self._validation_announcer.reset(self.validation_label.text())

    def _rebuild_slices(self) -> None:
        self._rebuilding = True
        try:
            is_attr = self.attribute_radio.isChecked()
            self.attribute_label.setVisible(is_attr)
            self.attribute_combo.setVisible(is_attr)
            self.attribute_combo.setEnabled(is_attr and self.attribute_combo.count() > 0)
            self.slices_list.clear()
            if is_attr:
                self._fill_attribute_slices()
            else:
                self._fill_group_slices()
        finally:
            self._rebuilding = False
        if self.slices_list.count() > 0:
            self.slices_list.setCurrentRow(0)
        self._sync_reorder_buttons()
        self._sync_validation()

    def _add_slice_item(
        self, label: str, data: tuple[str, str | None], *, checked: bool, tooltip: str = ""
    ) -> QListWidgetItem:
        item = QListWidgetItem(label)
        item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable)
        item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        item.setData(SLICE_ROLE, data)
        item.setToolTip(tooltip or label)
        self.slices_list.addItem(item)
        return item

    def _fill_group_slices(self) -> None:
        """Populate real document groups only (explicitly excludes any synthetic 'Sin grupo' slice; D4)."""
        groups = sorted_by_name(self._options.groups, lambda g: g.name, lambda g: g.group_id)
        if not groups:
            self.slices_hint.setText(messages.COMPARISON_DIALOG_NO_GROUPS)
            self.slices_hint.setVisible(True)
            return
        self.slices_hint.setText("")
        self.slices_hint.setVisible(False)

        look_alike = ambiguous_values(g.name for g in groups)
        by_id = {g.group_id: g for g in groups}
        current_order: tuple[DocumentGroupId, ...] = ()
        if self._current is not None and isinstance(self._current.axis, GroupComparison):
            current_order = tuple(gid for gid in self._current.axis.group_ids if gid in by_id)
        current_set = set(current_order)
        ordered = [by_id[gid] for gid in current_order] + [g for g in groups if g.group_id not in current_set]

        for group in ordered:
            shown_name = group.name
            if group.name in look_alike or messages.has_invisible_text(group.name):
                shown_name = f"{shown_name} [{messages.codepoints_text(group.name)}]"
            label = messages.filter_group_label(shown_name, group.member_count)
            self._add_slice_item(
                label,
                ("group", group.group_id),
                checked=group.group_id in current_set,
                tooltip=group.name,
            )

    def _fill_attribute_slices(self) -> None:
        """Populate attribute slices including explicit 'Sin valor' (D4) and disambiguated canonical values."""
        attr_id = self.selected_attribute_id()
        if attr_id is None or attr_id not in self._attributes_by_id:
            self.slices_hint.setText(messages.COMPARISON_DIALOG_NO_ATTRIBUTES)
            self.slices_hint.setVisible(True)
            return
        self.slices_hint.setText("")
        self.slices_hint.setVisible(False)

        attr = self._attributes_by_id[attr_id]
        kind = str(attr.value_type)

        current_specs: tuple[AttributeSliceSpec, ...] = ()
        if (
            self._current is not None
            and isinstance(self._current.axis, AttributeComparison)
            and self._current.axis.attribute_id == attr_id
        ):
            current_specs = self._current.axis.slices

        present_values = {c.value for c in attr.values}
        extra_zero = [
            ValueChoice(spec.value, 0)
            for spec in current_specs
            if spec.value is not None and spec.value not in present_values
        ]
        all_choices = [*attr.values, *extra_zero]
        if kind == "text":
            all_choices = sorted_by_name(all_choices, lambda c: c.value, lambda c: "")

        def display(value: str, kind_name: str = kind) -> str:
            return messages.attribute_value_display(kind_name, value)

        flagged = ambiguous_values([c.value for c in all_choices], display)
        by_value = {c.value: c for c in all_choices}

        # Build entries preserving any saved slice order first, then remaining choices (with explicit Sin valor).
        entries: list[tuple[str | None, bool]] = []
        seen: set[str | None] = set()
        for spec in current_specs:
            if spec.value is None or spec.value in by_value:
                entries.append((spec.value, True))
                seen.add(spec.value)
        if None not in seen:
            entries.append((None, False))
            seen.add(None)
        for choice in all_choices:
            if choice.value not in seen:
                entries.append((choice.value, False))
                seen.add(choice.value)

        for raw_value, checked in entries:
            if raw_value is None:
                self._add_slice_item(
                    messages.filter_missing_label(attr.missing_count),
                    ("missing", None),
                    checked=checked,
                    tooltip=messages.FILTER_MISSING_TIP,
                )
            else:
                choice = by_value[raw_value]
                label = messages.filter_value_label(kind, choice.value, choice.count, choice.value in flagged)
                tip = f"{messages.FILTER_ZERO_COUNT_TIP} {choice.value}".strip() if choice.count == 0 else choice.value
                self._add_slice_item(label, ("value", choice.value), checked=checked, tooltip=tip)

    # --- reordering & queries -------------------------------------------------------------------------------------

    def _move_current_slice(self, delta: int) -> None:
        row = self.slices_list.currentRow()
        target = row + delta
        if row < 0 or not 0 <= target < self.slices_list.count():
            return
        self._rebuilding = True
        try:
            item = self.slices_list.takeItem(row)
            self.slices_list.insertItem(target, item)
            self.slices_list.setCurrentRow(target)
        finally:
            self._rebuilding = False
        self._sync_reorder_buttons()
        self._sync_validation()

    def _sync_reorder_buttons(self) -> None:
        row = self.slices_list.currentRow()
        count = self.slices_list.count()
        self.move_up_button.setEnabled(row > 0)
        self.move_down_button.setEnabled(0 <= row < count - 1)

    def selected_code_id(self) -> CodeId | None:
        data = self.code_combo.currentData()
        return CodeId(str(data)) if isinstance(data, str) and data else None

    def selected_attribute_id(self) -> AttributeId | None:
        data = self.attribute_combo.currentData()
        return AttributeId(str(data)) if isinstance(data, str) and data else None

    def checked_slices(self) -> list[tuple[str, str | None]]:
        checked: list[tuple[str, str | None]] = []
        for row in range(self.slices_list.count()):
            item = self.slices_list.item(row)
            if item.checkState() == Qt.CheckState.Checked:
                data = item.data(SLICE_ROLE)
                if isinstance(data, tuple) and len(data) == 2:
                    checked.append((str(data[0]), None if data[1] is None else str(data[1])))
        return checked

    def validation_error(self) -> str:
        """Inline Spanish validation error, or empty string if the selection yields a valid ``ComparativeQuery``."""
        if self.selected_code_id() is None:
            return messages.COMPARISON_DIALOG_NO_CODE_SELECTED
        if self.attribute_radio.isChecked() and self.selected_attribute_id() is None:
            return messages.COMPARISON_DIALOG_NO_ATTRIBUTE_SELECTED
        selected = self.checked_slices()
        if len(selected) < MIN_COMPARISON_SLICES:
            return messages.COMPARISON_DIALOG_TOO_FEW_SLICES
        if len(selected) > MAX_COMPARISON_SLICES:
            return messages.COMPARISON_DIALOG_TOO_MANY_SLICES
        if self.selected_query() is None:
            return messages.CODES["CONSTRAINT_VIOLATION"]
        return ""

    def selected_query(self) -> ComparativeQuery | None:
        """Build and return the immutable ``ComparativeQuery``, or ``None`` if invalid."""
        code_id = self.selected_code_id()
        if code_id is None:
            return None
        selected = self.checked_slices()
        if not (MIN_COMPARISON_SLICES <= len(selected) <= MAX_COMPARISON_SLICES):
            return None
        include_subcodes = self.include_subcodes_check.isChecked()
        try:
            if self.attribute_radio.isChecked():
                attr_id = self.selected_attribute_id()
                if attr_id is None:
                    return None
                specs = tuple(AttributeSliceSpec(None if kind == "missing" else value) for kind, value in selected)
                return ComparativeQuery(code_id, include_subcodes, AttributeComparison(attr_id, specs))
            group_ids = tuple(
                DocumentGroupId(value) for kind, value in selected if kind == "group" and value is not None
            )
            return ComparativeQuery(code_id, include_subcodes, GroupComparison(group_ids))
        except ValidationError:
            return None

    def _sync_validation(self) -> None:
        if self._rebuilding:
            return
        error = self.validation_error()
        self.validation_label.setText(error)
        self.validation_label.setVisible(bool(error))
        self.accept_button.setEnabled(not error)
        self._validation_announcer.notify(error)

    def accept(self) -> None:  # Qt override
        if self.selected_query() is not None:
            super().accept()
