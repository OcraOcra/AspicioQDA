"""Central Comparative Retrieval workspace panel (Stage A11.3; non-closable central tab index 4).

Compact zero-minimum-width layout designed to keep the main window's minimum geometry (``<= 479 x 545`` natively) and
splitter count (``2``) untouched:
- ``minimumSizeHint() == QSize(120, 120)`` and ``QSizePolicy(Ignored, Expanding)``.
- Zero internal ``QSplitter`` and zero internal ``QToolBar``.
- Two compact header rows: summary + actions row, and overlap/state + 1-click layout toggle row.
- Scrollable ``QScrollArea`` containing ``_SliceCard`` widgets laid out in ``Lado a lado`` (default, horizontal
  ``QBoxLayout.Direction.LeftToRight``) or ``Uno tras otro`` (vertical ``QBoxLayout.Direction.TopToBottom``).
- Switching layouts updates layout direction and card sizing purely in memory with zero worker or SQLite re-query.
- Each ``_SliceCard`` supports Enter/double-click (``Ir a la cita``), ``Alt+Enter``/``Alt+Return`` widget shortcut
  (``Ver contexto de la cita``), and context menu actions.
- Zero raw HTML, zero SQLite/IO, pure ASCII source.
"""

from __future__ import annotations

from typing import Final, Literal

from PySide6.QtCore import QEvent, QSize, Qt, Signal
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QBoxLayout,
    QFrame,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QScrollArea,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from aspicioqda.app.comparative import ComparativeRetrieval, ComparativeSlice
from aspicioqda.app.document_filters import ambiguous_values
from aspicioqda.app.queries import QuotationView
from aspicioqda.app.retrieval import MatchKind
from aspicioqda.domain.comparative import ComparisonAxis
from aspicioqda.domain.ids import DocumentId
from aspicioqda.ui import accessibility, messages
from aspicioqda.ui.coding_controller import quotation_preview, quotation_reference, quotation_tooltip
from aspicioqda.ui.filter_dialog import ElidedLabel
from aspicioqda.ui.layout_utils import scaled_px

type ComparisonLayoutMode = Literal["side_by_side", "stacked"]

QUOTATION_ROLE: Final = Qt.ItemDataRole.UserRole
SIDE_BY_SIDE_CARD_MIN_WIDTH: Final = 240
STACKED_CARD_MIN_HEIGHT: Final = 150


def _tool_button(
    text: str,
    *,
    object_name: str,
    accessible_name: str | None = None,
    tooltip: str | None = None,
) -> QToolButton:
    button = QToolButton()
    button.setObjectName(object_name)
    button.setText(text)
    button.setAccessibleName(accessible_name or text)
    if tooltip is not None:
        button.setToolTip(tooltip)
    button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
    button.setAutoRaise(True)
    button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    return button


def _compact_row(name: str, widgets: tuple[QWidget, ...], *, stretch_index: int | None = None) -> QWidget:
    """One compact horizontal row asking for zero minimum width so the central tab preserves 479 x 545."""
    container = QWidget()
    container.setObjectName(name)
    container.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
    row = QHBoxLayout(container)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(4)
    for index, widget in enumerate(widgets):
        row.addWidget(widget, 1 if index == stretch_index else 0)
    if stretch_index is None:
        row.addStretch(1)
    return container


def _preview(view: QuotationView) -> str:
    return quotation_preview(view)


def _codes_text(view: QuotationView) -> str:
    if not view.codings:
        return messages.NO_CODES
    return f"{messages.CODES_LABEL}: " + "; ".join(c.code_name for c in view.codings)


def _quotation_label(view: QuotationView) -> str:
    base = f"{quotation_preview(view, reference=quotation_reference(view))} \u2014 {_codes_text(view)}"
    return f"{base} \u00b7 {messages.QUOTATION_HAS_COMMENT}" if view.comment else base


def _slice_heading(
    slice_data: ComparativeSlice,
    *,
    axis: ComparisonAxis,
    attribute_type: str | None,
    ambiguous: frozenset[str],
) -> str:
    if slice_data.is_missing:
        return messages.comparison_slice_header_text("", is_missing=True)
    if axis is ComparisonAxis.ATTRIBUTE and slice_data.canonical_value is not None:
        kind = attribute_type or "text"
        shown = messages.attribute_value_display(kind, slice_data.canonical_value)
        if kind == "text" and (
            slice_data.canonical_value in ambiguous or messages.has_invisible_text(slice_data.canonical_value)
        ):
            shown = f"{shown} [{messages.codepoints_text(slice_data.canonical_value)}]"
        return shown
    shown = messages.comparison_slice_header_text(slice_data.label, is_missing=False)
    if slice_data.label in ambiguous or messages.has_invisible_text(slice_data.label):
        shown = f"{shown} [{messages.codepoints_text(slice_data.label)}]"
    return shown


class _SliceCard(QFrame):
    """One slice column/block displaying its heading, counts, empty state and retrieved quotations."""

    quotation_activated = Signal(object)  # QuotationView
    quotation_context_requested = Signal(object, object)  # (QuotationView, QWidget launcher)
    quotation_selected = Signal(object)  # QuotationView | None

    def __init__(
        self,
        slice_data: ComparativeSlice,
        *,
        heading: str,
        include_subcodes: bool,
        doc_names: dict[DocumentId, str],
        layout_mode: ComparisonLayoutMode,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.slice_data = slice_data
        self._layout_mode: ComparisonLayoutMode = layout_mode
        self.setObjectName(f"comparisonSliceCard_{slice_data.index}")
        self.setFrameShape(QFrame.Shape.StyledPanel)

        self.title_label = ElidedLabel(heading, natural=False)
        self.title_label.setObjectName(f"comparisonSliceTitle_{slice_data.index}")
        title_font = self.title_label.font()
        title_font.setBold(True)
        self.title_label.setFont(title_font)

        meta_short = messages.comparison_slice_meta_text(
            slice_data.documents_in_slice,
            slice_data.documents_with_results,
            slice_data.retrieval.total_quotations,
        )
        meta_full = messages.comparison_slice_meta_tooltip(
            slice_data.documents_in_slice,
            slice_data.documents_with_results,
            slice_data.retrieval.total_quotations,
        )
        self.meta_label = ElidedLabel("")
        self.meta_label.setObjectName(f"comparisonSliceMeta_{slice_data.index}")
        self.meta_label.set_content(meta_short, "", meta_full)

        self.empty_label = ElidedLabel(messages.COMPARISON_SLICE_EMPTY)
        self.empty_label.setObjectName(f"comparisonSliceEmpty_{slice_data.index}")
        self.empty_label.setVisible(slice_data.retrieval.total_quotations == 0)

        self.quotations_list = QListWidget()
        self.quotations_list.setObjectName(f"comparisonSliceList_{slice_data.index}")
        self.quotations_list.setAccessibleName(f"{heading}: {meta_full}")
        self.quotations_list.setWordWrap(True)
        self.quotations_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.quotations_list.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.quotations_list.setMinimumSize(0, 48)

        for retrieved in slice_data.retrieval.quotations:
            view = retrieved.view
            doc_name = doc_names.get(view.document_id, "")
            text = f"{doc_name} \u00b7 {_quotation_label(view)}"
            if include_subcodes:
                matches = [(m.match is MatchKind.DIRECT, m.path) for m in retrieved.matched]
                text += f"\n{messages.retrieval_match_text(matches)}"
            item = QListWidgetItem(text)
            item.setData(QUOTATION_ROLE, view)
            item.setToolTip(quotation_tooltip(view, extra=text))
            self.quotations_list.addItem(item)

        self.action_go_to = QAction(messages.GO_TO_QUOTATION, self)
        self.action_go_to.triggered.connect(self._emit_go_to)

        self.action_view_context = QAction(messages.VIEW_QUOTATION_CONTEXT, self)
        self.action_view_context.setShortcuts([QKeySequence("Alt+Return"), QKeySequence("Alt+Enter")])
        self.action_view_context.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
        self.action_view_context.triggered.connect(self._emit_view_context)

        self.quotations_list.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)
        self.quotations_list.addAction(self.action_go_to)
        self.quotations_list.addAction(self.action_view_context)
        self.quotations_list.itemActivated.connect(self._on_item_activated)
        self.quotations_list.currentItemChanged.connect(self._on_selection_changed)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 4)
        layout.setSpacing(2)
        layout.addWidget(self.title_label)
        layout.addWidget(self.meta_label)
        layout.addWidget(self.empty_label)
        layout.addWidget(self.quotations_list, 1)

        self.set_layout_mode(layout_mode)
        self._sync_actions()

    def stacked_min_height(self) -> int:
        """Minimum height of a stacked slice card scaled by font line spacing (Stage A13.3)."""
        return max(STACKED_CARD_MIN_HEIGHT, self.fontMetrics().lineSpacing() * 8)

    def set_layout_mode(self, mode: ComparisonLayoutMode) -> None:
        self._layout_mode = mode
        if mode == "side_by_side":
            self.setMinimumWidth(scaled_px(self.fontMetrics(), SIDE_BY_SIDE_CARD_MIN_WIDTH))
            self.setMinimumHeight(0)
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        else:
            self.setMinimumWidth(0)
            self.setMinimumHeight(self.stacked_min_height())
            self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.updateGeometry()

    def refresh_metrics(self) -> None:
        """Reapply layout sizing after font or style changes."""
        self.set_layout_mode(self._layout_mode)

    def changeEvent(self, event: QEvent) -> None:  # Qt override
        super().changeEvent(event)
        if event.type() in (
            QEvent.Type.FontChange,
            QEvent.Type.ApplicationFontChange,
            QEvent.Type.StyleChange,
        ):
            self.refresh_metrics()

    def selected_quotation(self) -> QuotationView | None:
        item: QListWidgetItem | None = self.quotations_list.currentItem()
        if item is None:
            return None
        data = item.data(QUOTATION_ROLE)
        return data if isinstance(data, QuotationView) else None

    def _sync_actions(self) -> None:
        has_sel = self.selected_quotation() is not None
        self.action_go_to.setEnabled(has_sel)
        self.action_view_context.setEnabled(has_sel)

    def _on_selection_changed(self, _current: QListWidgetItem | None, _previous: QListWidgetItem | None) -> None:
        self._sync_actions()
        self.quotation_selected.emit(self.selected_quotation())

    def _on_item_activated(self, item: QListWidgetItem) -> None:
        self.quotations_list.setCurrentItem(item)
        self._emit_go_to()

    def _emit_go_to(self) -> None:
        view = self.selected_quotation()
        if view is not None:
            self.quotation_activated.emit(view)

    def _emit_view_context(self) -> None:
        view = self.selected_quotation()
        if view is not None:
            self.quotation_context_requested.emit(view, self.quotations_list)


class ComparisonPanel(QWidget):
    """Central Comparative Retrieval tab: compact 2-row header + scrollable in-memory toggleable slice cards."""

    configure_requested = Signal()
    clear_requested = Signal()
    export_requested = Signal()
    quotation_activated = Signal(object)  # QuotationView
    quotation_context_requested = Signal(object, object)  # (QuotationView, QWidget launcher)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("comparisonPanel")
        self.setAccessibleName(messages.COMPARISON_TAB_TITLE)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)

        self._project_open = False
        self._closing = False
        self._busy = False
        self._has_query = False
        self._has_non_empty_results = False
        self._export_allowed = False
        self._layout_mode: ComparisonLayoutMode = "side_by_side"
        self._cards: list[_SliceCard] = []
        self._selected_quotation: QuotationView | None = None

        # --- Row 1: summary + Configure / Clear buttons ------------------------------------------------------------
        self.summary_label = ElidedLabel(messages.COMPARISON_EMPTY_NO_PROJECT)
        self.summary_label.setObjectName("comparisonSummaryLabel")

        self.configure_button = _tool_button(
            messages.COMPARISON_CONFIGURE,
            object_name="comparisonConfigureButton",
            accessible_name=messages.COMPARISON_MENU_CONFIGURE.rstrip("\u2026"),
            tooltip=messages.COMPARISON_MENU_CONFIGURE.rstrip("\u2026"),
        )
        self.configure_button.clicked.connect(self.configure_requested.emit)

        self.clear_button = _tool_button(messages.COMPARISON_CLEAR, object_name="comparisonClearButton")
        self.clear_button.clicked.connect(self.clear_requested.emit)

        self.export_button = _tool_button(
            messages.COMPARISON_EXPORT,
            object_name="comparisonExportButton",
            accessible_name=messages.COMPARISON_EXPORT_MENU_ITEM.rstrip("\u2026"),
            tooltip=messages.COMPARISON_EXPORT_MENU_ITEM.rstrip("\u2026"),
        )
        self.export_button.clicked.connect(self.export_requested.emit)

        header_row = _compact_row(
            "comparisonHeaderRow",
            (self.summary_label, self.configure_button, self.clear_button, self.export_button),
            stretch_index=0,
        )

        # --- Row 2: overlap/state notice + 1-click layout toggle ---------------------------------------------------
        self.overlap_label = ElidedLabel("")
        self.overlap_label.setObjectName("comparisonOverlapLabel")

        self.layout_toggle_button = _tool_button(
            messages.COMPARISON_LAYOUT_SIDE_BY_SIDE,
            object_name="comparisonLayoutToggle",
            accessible_name=messages.COMPARISON_LAYOUT_SIDE_BY_SIDE,
            tooltip=messages.COMPARISON_LAYOUT_TIP_TO_STACKED,
        )
        self.layout_toggle_button.clicked.connect(self.toggle_layout_mode)

        meta_row = _compact_row(
            "comparisonMetaRow",
            (self.overlap_label, self.layout_toggle_button),
            stretch_index=0,
        )

        # --- Scrollable slice cards body (zero QSplitter, zero QToolBar) -------------------------------------------
        self.cards_container = QWidget()
        self.cards_container.setObjectName("comparisonCardsContainer")
        self._cards_layout = QBoxLayout(QBoxLayout.Direction.LeftToRight, self.cards_container)
        self._cards_layout.setContentsMargins(0, 0, 0, 0)
        self._cards_layout.setSpacing(6)

        self.scroll_area = QScrollArea()
        self.scroll_area.setObjectName("comparisonScrollArea")
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll_area.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.scroll_area.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.scroll_area.setMinimumSize(0, 48)
        self.scroll_area.setWidget(self.cards_container)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(4, 4, 4, 4)
        outer.setSpacing(4)
        outer.addWidget(header_row)
        outer.addWidget(meta_row)
        outer.addWidget(self.scroll_area, 1)

        self._sync_layout_toggle()
        self._sync_controls()

    def minimumSizeHint(self) -> QSize:  # Qt override
        """Keep the central tab host's minimum geometry unchanged (<= 479 x 545 main window)."""
        return QSize(120, 120)

    def refresh_metrics(self) -> None:
        """Recompute slice card metrics on font/style changes without altering panel minimumSizeHint."""
        for card in self._cards:
            card.refresh_metrics()
        self._cards_layout.invalidate()
        self._cards_layout.activate()
        self.cards_container.updateGeometry()

    def changeEvent(self, event: QEvent) -> None:  # Qt override
        super().changeEvent(event)
        if event.type() in (
            QEvent.Type.FontChange,
            QEvent.Type.ApplicationFontChange,
            QEvent.Type.StyleChange,
        ):
            self.refresh_metrics()

    # --- state queries ---------------------------------------------------------------------------------------------

    @property
    def layout_mode(self) -> ComparisonLayoutMode:
        return self._layout_mode

    @property
    def slice_cards(self) -> tuple[_SliceCard, ...]:
        return tuple(self._cards)

    def selected_quotation(self) -> QuotationView | None:
        return self._selected_quotation

    # --- layout toggling (purely in memory, zero worker/SQLite queries) --------------------------------------------

    def toggle_layout_mode(self) -> None:
        """Toggle between 'Lado a lado' and 'Uno tras otro' purely in memory without re-querying."""
        next_mode: ComparisonLayoutMode = "stacked" if self._layout_mode == "side_by_side" else "side_by_side"
        self.set_layout_mode(next_mode)

    def set_layout_mode(self, mode: ComparisonLayoutMode) -> None:
        if mode == self._layout_mode:
            return
        self._layout_mode = mode
        direction = QBoxLayout.Direction.LeftToRight if mode == "side_by_side" else QBoxLayout.Direction.TopToBottom
        self._cards_layout.setDirection(direction)
        for card in self._cards:
            card.set_layout_mode(mode)
        self._cards_layout.invalidate()
        self._cards_layout.activate()
        self.cards_container.updateGeometry()
        self._sync_layout_toggle()

    def _sync_layout_toggle(self) -> None:
        if self._layout_mode == "side_by_side":
            self.layout_toggle_button.setText(messages.COMPARISON_LAYOUT_SIDE_BY_SIDE)
            self.layout_toggle_button.setAccessibleName(messages.COMPARISON_LAYOUT_SIDE_BY_SIDE)
            self.layout_toggle_button.setToolTip(messages.COMPARISON_LAYOUT_TIP_TO_STACKED)
            self.layout_toggle_button.setAccessibleDescription(messages.COMPARISON_LAYOUT_TIP_TO_STACKED)
        else:
            self.layout_toggle_button.setText(messages.COMPARISON_LAYOUT_STACKED)
            self.layout_toggle_button.setAccessibleName(messages.COMPARISON_LAYOUT_STACKED)
            self.layout_toggle_button.setToolTip(messages.COMPARISON_LAYOUT_TIP_TO_SIDE_BY_SIDE)
            self.layout_toggle_button.setAccessibleDescription(messages.COMPARISON_LAYOUT_TIP_TO_SIDE_BY_SIDE)

    # --- state updates (called by MainWindow) ----------------------------------------------------------------------

    def set_project_state(self, *, project_open: bool, closing: bool = False, busy: bool = False) -> None:
        self._project_open = project_open
        self._closing = closing
        self._busy = busy
        if not project_open or closing:
            self._export_allowed = False
        self._sync_controls()

    def set_export_enabled(self, enabled: bool) -> None:
        self._export_allowed = enabled
        self._sync_controls()

    def focus_default(self) -> None:
        if not self._project_open:
            return
        if self._cards and self._cards[0].quotations_list.isVisible():
            self._cards[0].quotations_list.setFocus(Qt.FocusReason.OtherFocusReason)
        elif self.configure_button.isVisible() and self.configure_button.isEnabled():
            self.configure_button.setFocus(Qt.FocusReason.OtherFocusReason)

    def show_loading(self) -> None:
        self._has_query = True
        self._has_non_empty_results = False
        self._export_allowed = False
        self._clear_cards()
        self.summary_label.set_content(messages.COMPARISON_LOADING, "")
        self.overlap_label.set_content("", "")
        self._sync_controls()

    def show_results(self, result: ComparativeRetrieval) -> None:
        self._has_query = True
        self._has_non_empty_results = result.union_distinct_quotations > 0
        self._export_allowed = self._has_non_empty_results
        self._clear_cards()

        doc_names = {choice.document_id: choice.name for choice in result.document_names}
        summary = messages.comparison_summary_text(
            messages.ComparisonSummaryCounts(
                code_name=result.code_name,
                include_subcodes=result.include_subcodes,
                axis=str(result.axis),
                attribute_name=result.attribute_name,
                slice_count=len(result.slices),
                union_distinct_quotations=result.union_distinct_quotations,
                sum_slice_quotations=result.sum_slice_quotations,
                unfiltered_total_quotations=result.unfiltered_total_quotations,
                documents_total=result.documents_total,
            )
        )
        self.summary_label.set_content(summary, "")

        overlap = messages.comparison_overlap_notice(result.overlapping_documents, result.overlapping_quotations)
        if result.union_distinct_quotations == 0 and overlap:
            self.overlap_label.set_content(f"{messages.COMPARISON_NO_RESULTS} {overlap}", "")
        elif overlap:
            self.overlap_label.set_content(overlap, "")
        elif result.union_distinct_quotations == 0:
            self.overlap_label.set_content(messages.COMPARISON_NO_RESULTS, "")
        else:
            self.overlap_label.set_content("", "")

        if result.axis is ComparisonAxis.ATTRIBUTE:
            kind = str(result.attribute_type or "text")
            raw_vals = [s.canonical_value for s in result.slices if s.canonical_value is not None]
            flagged = ambiguous_values(raw_vals, lambda v: messages.attribute_value_display(kind, v))
        else:
            flagged = ambiguous_values(s.label for s in result.slices)

        for slice_data in result.slices:
            heading = _slice_heading(
                slice_data,
                axis=result.axis,
                attribute_type=str(result.attribute_type) if result.attribute_type is not None else None,
                ambiguous=flagged,
            )
            card = _SliceCard(
                slice_data,
                heading=heading,
                include_subcodes=result.include_subcodes,
                doc_names=doc_names,
                layout_mode=self._layout_mode,
                parent=self.cards_container,
            )
            card.quotation_activated.connect(self.quotation_activated.emit)
            card.quotation_context_requested.connect(self.quotation_context_requested.emit)
            card.quotation_selected.connect(self._on_card_selection)
            self._cards.append(card)
            self._cards_layout.addWidget(card, 1)

        prev: QWidget = self.layout_toggle_button
        for card in self._cards:
            QWidget.setTabOrder(prev, card.quotations_list)
            prev = card.quotations_list

        self._cards_layout.invalidate()
        self._cards_layout.activate()
        self._sync_controls()
        announcement = messages.comparison_results_announcement(
            union_distinct_quotations=result.union_distinct_quotations,
            slice_count=len(result.slices),
            axis=str(result.axis),
            overlapping_documents=result.overlapping_documents,
        )
        accessibility.announce(self.summary_label, announcement, assertive=False)

    def show_error(self, text: str) -> None:
        self._has_non_empty_results = False
        self._export_allowed = False
        self._clear_cards()
        self.overlap_label.set_content(text, "")
        if not self._has_query:
            self.summary_label.set_content(
                messages.COMPARISON_EMPTY_UNCONFIGURED if self._project_open else messages.COMPARISON_EMPTY_NO_PROJECT,
                "",
            )
        self._sync_controls()

    def clear_comparison(self, *, notice: str = "") -> None:
        self._has_query = False
        self._has_non_empty_results = False
        self._export_allowed = False
        self._clear_cards()
        self.summary_label.set_content(
            messages.COMPARISON_EMPTY_UNCONFIGURED if self._project_open else messages.COMPARISON_EMPTY_NO_PROJECT,
            "",
        )
        self.overlap_label.set_content(notice, "")
        self._sync_controls()

    def reset(self, *, project_open: bool) -> None:
        """Reset panel state, cards, and layout back to default 'Lado a lado' on project lifecycle change."""
        self._project_open = project_open
        self._closing = False
        self._busy = False
        self._has_query = False
        self._has_non_empty_results = False
        self._export_allowed = False
        self._clear_cards()
        self.set_layout_mode("side_by_side")
        self.summary_label.set_content(
            messages.COMPARISON_EMPTY_UNCONFIGURED if project_open else messages.COMPARISON_EMPTY_NO_PROJECT,
            "",
        )
        self.overlap_label.set_content("", "")
        self._sync_controls()

    # --- internals -------------------------------------------------------------------------------------------------

    def _clear_cards(self) -> None:
        self._selected_quotation = None
        while self._cards:
            card = self._cards.pop()
            self._cards_layout.removeWidget(card)
            card.setParent(None)
            card.deleteLater()

    def _on_card_selection(self, view: object) -> None:
        self._selected_quotation = view if isinstance(view, QuotationView) else None

    def _sync_controls(self) -> None:
        readable = self._project_open and not self._closing
        self.configure_button.setEnabled(readable)
        self.clear_button.setEnabled(readable and self._has_query)
        self.export_button.setEnabled(
            readable and not self._busy and self._has_non_empty_results and self._export_allowed
        )
        self.layout_toggle_button.setEnabled(not self._closing)
