"""Central Search & KWIC workspace panel (Stage A10.3; non-closable central tab index 3).

Compact zero-minimum-width layout designed to keep the main window's minimum geometry (``<= 479 x 545`` natively) and
splitter count (``2``) untouched: zero internal ``QSplitter`` and zero internal ``QToolBar``.

All search execution, caching and scope resolution run off the GUI thread through ``MainWindow`` + ``SessionWorker``;
this widget only renders immutable ``SearchResults`` / ``SearchHit`` DTOs and emits intent signals. Single-line display
sanitization replaces line breaks (``\\r``, ``\\n``, ``U+2028``, ``U+2029``) for table readability without altering the
underlying ``SearchHit`` or its exact ``CpRange`` anchor.
"""

from __future__ import annotations

from typing import Final

from PySide6.QtCore import QEvent, QObject, QSize, Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QMenu,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from aspicioqda.app.search import SearchHit, SearchResults
from aspicioqda.text.context import SideStatus
from aspicioqda.ui import accessibility, messages, theme
from aspicioqda.ui.filter_dialog import ElidedLabel
from aspicioqda.ui.layout_utils import scaled_px

HIT_ROLE: Final = Qt.ItemDataRole.UserRole
MATCH_TINT: Final = theme.MATCH_TINT
DEFAULT_DOC_COLUMN_WIDTH: Final = 120
DEFAULT_MATCH_COLUMN_WIDTH: Final = 120


def sanitize_single_line(text: str) -> str:
    """Replace line-break characters for single-line KWIC table display without normalizing Unicode."""
    return text.replace("\r\n", " ").replace("\r", " ").replace("\n", " ").replace("\u2028", " ").replace("\u2029", " ")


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


class SearchPanel(QWidget):
    """Central Search & KWIC panel: query bar, folding toggles, 5-column KWIC table, and footer controls."""

    search_requested = Signal()
    clear_requested = Signal()
    query_cleared = Signal()
    scope_filter_requested = Signal()
    scope_clear_requested = Signal()
    hit_activated = Signal(object)  # SearchHit
    load_more_requested = Signal()
    export_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("searchPanel")
        self.setAccessibleName(messages.SEARCH_TAB_TITLE)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)

        self._project_open = False
        self._closing = False
        self._busy = False
        self._loading = False
        self._truncated = False
        self._has_results = False
        self._total_hits = 0
        self._export_allowed = False
        self._scope_active = False
        self._scope_summary = ""
        self._hits: list[SearchHit] = []

        # --- Query row ----------------------------------------------------------------------------------------------
        self.query_edit = self._create_query_edit()

        self.search_button = _tool_button(messages.SEARCH_SUBMIT, object_name="searchSubmitButton")
        self.search_button.clicked.connect(self.search_requested.emit)

        self.clear_button = _tool_button(messages.SEARCH_CLEAR, object_name="searchClearButton")
        self.clear_button.clicked.connect(self.clear_requested.emit)

        self.action_scope_filter = QAction(messages.SEARCH_SCOPE_CHOOSE, self)
        self.action_scope_filter.triggered.connect(self.scope_filter_requested.emit)
        self.action_scope_clear = QAction(messages.SEARCH_SCOPE_CLEAR, self)
        self.action_scope_clear.triggered.connect(self.scope_clear_requested.emit)

        self.scope_menu = QMenu(messages.SEARCH_SCOPE, self)
        self.scope_menu.setObjectName("searchScopeMenu")
        self.scope_menu.addAction(self.action_scope_filter)
        self.scope_menu.addAction(self.action_scope_clear)

        self.scope_button = _tool_button(
            messages.SEARCH_SCOPE,
            object_name="searchScopeButton",
            accessible_name=messages.SEARCH_SCOPE,
            tooltip=messages.SEARCH_SCOPE_HINT,
        )
        self.scope_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.scope_button.setMenu(self.scope_menu)

        query_row = _compact_row(
            "searchQueryRow",
            (self.query_edit, self.search_button, self.clear_button, self.scope_button),
            stretch_index=0,
        )

        # --- Options & summary row ----------------------------------------------------------------------------------
        self.ignore_diacritics_check = QCheckBox(messages.SEARCH_IGNORE_DIACRITICS)
        self.ignore_diacritics_check.setObjectName("searchIgnoreDiacritics")
        self.ignore_diacritics_check.setChecked(True)

        self.case_sensitive_check = QCheckBox(messages.SEARCH_CASE_SENSITIVE)
        self.case_sensitive_check.setObjectName("searchCaseSensitive")
        self.case_sensitive_check.setChecked(False)

        self.whole_word_check = QCheckBox(messages.SEARCH_WHOLE_WORD)
        self.whole_word_check.setObjectName("searchWholeWord")
        self.whole_word_check.setChecked(False)

        self.summary_label = ElidedLabel("")
        self.summary_label.setObjectName("searchSummaryLabel")

        options_row = _compact_row(
            "searchOptionsRow",
            (self.ignore_diacritics_check, self.case_sensitive_check, self.whole_word_check, self.summary_label),
            stretch_index=3,
        )

        # --- KWIC results table -------------------------------------------------------------------------------------
        self.results_table = QTableWidget(0, len(messages.SEARCH_COLUMNS))
        self.results_table.setObjectName("searchResults")
        self.results_table.setAccessibleName(messages.SEARCH_RESULTS_ACCESSIBLE)
        self.results_table.setHorizontalHeaderLabels(list(messages.SEARCH_COLUMNS))
        self.results_table.verticalHeader().setVisible(False)
        self.results_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.results_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.results_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.results_table.setTabKeyNavigation(False)
        self.results_table.setWordWrap(False)
        self.results_table.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.results_table.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.results_table.setMinimumSize(0, 48)

        header = self.results_table.horizontalHeader()
        resize = QHeaderView.ResizeMode
        header.setSectionResizeMode(0, resize.Interactive)
        header.setSectionResizeMode(1, resize.Stretch)
        header.setSectionResizeMode(2, resize.Interactive)
        header.setSectionResizeMode(3, resize.Stretch)
        header.setSectionResizeMode(4, resize.ResizeToContents)
        self.refresh_metrics()

        self.action_go_to_text = QAction(messages.SEARCH_GO_TO_TEXT, self)
        self.action_go_to_text.triggered.connect(self._emit_selected_hit)
        self.results_table.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)
        self.results_table.addAction(self.action_go_to_text)
        self.results_table.itemActivated.connect(self._on_item_activated)
        self.results_table.currentCellChanged.connect(lambda *_args: self._sync_controls())
        self.results_table.installEventFilter(self)

        # --- Footer row ---------------------------------------------------------------------------------------------
        self.go_to_button = _tool_button(messages.SEARCH_GO_TO_TEXT, object_name="searchGoToButton")
        self.go_to_button.clicked.connect(self._emit_selected_hit)

        self.load_more_button = _tool_button(messages.SEARCH_LOAD_MORE, object_name="searchLoadMoreButton")
        self.load_more_button.clicked.connect(self.load_more_requested.emit)
        self.load_more_button.setVisible(False)

        self.export_button = _tool_button(
            messages.SEARCH_EXPORT,
            object_name="searchExportButton",
            accessible_name=messages.SEARCH_EXPORT_MENU_ITEM.rstrip("\u2026"),
            tooltip=messages.SEARCH_EXPORT_MENU_ITEM.rstrip("\u2026"),
        )
        self.export_button.clicked.connect(self.export_requested.emit)

        self.state_label = ElidedLabel(messages.SEARCH_EMPTY_NO_PROJECT)
        self.state_label.setObjectName("searchStateLabel")

        footer_row = _compact_row(
            "searchFooterRow",
            (self.go_to_button, self.load_more_button, self.export_button, self.state_label),
            stretch_index=3,
        )

        outer = QVBoxLayout(self)
        outer.setContentsMargins(4, 4, 4, 4)
        outer.setSpacing(4)
        outer.addWidget(query_row)
        outer.addWidget(options_row)
        outer.addWidget(self.results_table, 1)
        outer.addWidget(footer_row)

        self._sync_controls()

    def _create_query_edit(self) -> QLineEdit:
        edit = QLineEdit()
        edit.setObjectName("searchQuery")
        edit.setAccessibleName(messages.SEARCH_QUERY_ACCESSIBLE)
        edit.setPlaceholderText(messages.SEARCH_QUERY_PLACEHOLDER)
        edit.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        edit.setMinimumWidth(0)
        edit.returnPressed.connect(self.search_requested.emit)
        edit.textChanged.connect(self._on_query_text_changed)
        return edit

    def minimumSizeHint(self) -> QSize:  # Qt override
        """Keep the central tab host's minimum geometry unchanged (<= 479 x 545 main window)."""
        return QSize(120, 120)

    # --- state queries ----------------------------------------------------------------------------------------------

    def current_query_spec(self) -> tuple[str, bool, bool, bool]:
        """Return ``(raw_text, ignore_case, ignore_diacritics, whole_word)`` verbatim from the controls."""
        return (
            self.query_edit.text(),
            not self.case_sensitive_check.isChecked(),
            self.ignore_diacritics_check.isChecked(),
            self.whole_word_check.isChecked(),
        )

    def selected_hit(self) -> SearchHit | None:
        row = self.results_table.currentRow()
        if row < 0:
            return None
        item = self.results_table.item(row, 0)
        if item is None:
            return None
        data = item.data(HIT_ROLE)
        return data if isinstance(data, SearchHit) else None

    def loaded_hit_count(self) -> int:
        return len(self._hits)

    # --- state updates (called by MainWindow) -----------------------------------------------------------------------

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

    def focus_query(self) -> None:
        if self.query_edit.isVisible() and self.query_edit.isEnabled():
            self.query_edit.setFocus(Qt.FocusReason.OtherFocusReason)
            self.query_edit.selectAll()

    def show_loading(self, *, append: bool = False) -> None:
        self._loading = True
        self._export_allowed = False
        if not append:
            self._clear_table()
            self._truncated = False
            self._has_results = False
            self._total_hits = 0
            self._update_idle_summary()
        self.state_label.set_content(messages.SEARCH_LOADING, "")
        self._sync_controls()

    def show_results(self, results: SearchResults, *, append: bool = False) -> None:
        self._loading = False
        self._has_results = True
        self._total_hits = results.total_hits
        self._export_allowed = results.total_hits > 0
        self._truncated = results.truncated
        keep_row = self.results_table.currentRow() if append else -1

        self.results_table.blockSignals(True)
        try:
            if not append:
                self._hits = []
                self.results_table.setRowCount(0)
            for hit in results.hits:
                self._append_hit_row(hit)
            if not append and self.results_table.rowCount() > 0:
                self.results_table.setCurrentCell(0, 0)
            elif append and 0 <= keep_row < self.results_table.rowCount():
                self.results_table.setCurrentCell(keep_row, 0)
        finally:
            self.results_table.blockSignals(False)

        summary = messages.search_summary_text(
            messages.SearchSummaryCounts(
                shown_hits=len(self._hits),
                total_hits=results.total_hits,
                documents_with_hits=results.documents_with_hits,
                documents_searched=results.documents_searched,
                documents_total=results.documents_total,
                truncated=results.truncated,
                scoped=not results.criteria.is_empty,
            )
        )
        self.summary_label.set_content(summary, self._scope_summary)
        self.state_label.set_content(messages.SEARCH_NO_HITS if results.total_hits == 0 else "", "")
        self._sync_controls()
        accessibility.announce(self.summary_label, summary, assertive=False)

    def show_error(self, text: str, *, keep_results: bool = False) -> None:
        self._loading = False
        if not keep_results:
            self._clear_table()
            self._truncated = False
            self._has_results = False
            self._total_hits = 0
            self._export_allowed = False
            self._update_idle_summary()
        self.state_label.set_content(text, "")
        self._sync_controls()

    def set_scope_active(self, active: bool, summary: str) -> None:
        self._scope_active = active
        self._scope_summary = summary if active else ""
        tip = f"{messages.SEARCH_SCOPE_HINT} {self._scope_summary}".strip()
        self.scope_button.setToolTip(tip)
        self.scope_button.setAccessibleDescription(self._scope_summary or messages.SEARCH_SCOPE_HINT)
        if not self._has_results:
            self._update_idle_summary()
        else:
            self.summary_label.set_content(self.summary_label.text(), self._scope_summary)
        self._sync_controls()

    def clear_results(self) -> None:
        """Clear the query text and displayed results while preserving checkboxes and active scope."""
        self._loading = False
        self._truncated = False
        self._has_results = False
        self._total_hits = 0
        self._export_allowed = False
        self.query_edit.clear()
        self._clear_table()
        self._update_idle_summary()
        self.state_label.set_content(
            messages.SEARCH_EMPTY_PROMPT if self._project_open else messages.SEARCH_EMPTY_NO_PROJECT, ""
        )
        self._sync_controls()

    def reset(self, *, project_open: bool) -> None:
        """Reset all search controls, options, scope indicator and table for a new project lifecycle state."""
        self._project_open = project_open
        self._closing = False
        self._busy = False
        self._loading = False
        self._truncated = False
        self._has_results = False
        self._total_hits = 0
        self._export_allowed = False
        self._scope_active = False
        self._scope_summary = ""
        self.query_edit.clear()
        self.ignore_diacritics_check.setChecked(True)
        self.case_sensitive_check.setChecked(False)
        self.whole_word_check.setChecked(False)
        self._clear_table()
        self.summary_label.set_content("", "")
        self.scope_button.setToolTip(messages.SEARCH_SCOPE_HINT)
        self.scope_button.setAccessibleDescription(messages.SEARCH_SCOPE_HINT)
        self.state_label.set_content(
            messages.SEARCH_EMPTY_PROMPT if project_open else messages.SEARCH_EMPTY_NO_PROJECT, ""
        )
        self._sync_controls()

    # --- internals --------------------------------------------------------------------------------------------------

    def _clear_table(self) -> None:
        self._hits = []
        self.results_table.blockSignals(True)
        self.results_table.setRowCount(0)
        self.results_table.blockSignals(False)

    def _append_hit_row(self, hit: SearchHit) -> None:
        row = self.results_table.rowCount()
        self.results_table.insertRow(row)
        self._hits.append(hit)

        doc_display = sanitize_single_line(hit.document_name)
        before_raw = hit.before.text if hit.before.status is SideStatus.AVAILABLE else ""
        after_raw = hit.after.text if hit.after.status is SideStatus.AVAILABLE else ""
        before_display = sanitize_single_line(before_raw)
        match_display = sanitize_single_line(hit.matched_text)
        after_display = sanitize_single_line(after_raw)
        reference = messages.quotation_reference_text(hit.document_number, hit.hit_number)
        kwic_tip = f"{before_display}{match_display}{after_display}"

        doc_item = QTableWidgetItem(doc_display)
        doc_item.setData(HIT_ROLE, hit)
        doc_item.setToolTip(hit.document_name)

        before_item = QTableWidgetItem(before_display)
        before_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        before_item.setToolTip(kwic_tip)

        match_item = QTableWidgetItem(match_display)
        self._apply_match_item_style(match_item)
        match_item.setToolTip(kwic_tip)

        after_item = QTableWidgetItem(after_display)
        after_item.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        after_item.setToolTip(kwic_tip)

        pos_item = QTableWidgetItem(reference)
        pos_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        pos_item.setToolTip(messages.quotation_position_tooltip(reference, hit.anchor.start, hit.anchor.end))

        for col, item in enumerate((doc_item, before_item, match_item, after_item, pos_item)):
            self.results_table.setItem(row, col, item)

    def _apply_match_item_style(self, item: QTableWidgetItem) -> None:
        style = theme.match_cell_style(
            self.results_table.palette(),
            high_contrast=theme.is_high_contrast(self.results_table),
        )
        font = item.font()
        font.setBold(style.bold)
        font.setUnderline(style.underline)
        item.setFont(font)
        item.setBackground(style.background)
        if style.foreground is None:
            item.setData(Qt.ItemDataRole.ForegroundRole, None)
        else:
            item.setForeground(style.foreground)

    def refresh_theme(self) -> None:
        """Restyle loaded KWIC match cells for the active palette/contrast theme (Stage A13.2)."""
        for row in range(self.results_table.rowCount()):
            item = self.results_table.item(row, 2)
            if item is not None:
                self._apply_match_item_style(item)

    def refresh_metrics(self) -> None:
        """Scale initial KWIC column widths proportionally to font metrics (Stage A13.3)."""
        metrics = self.results_table.fontMetrics()
        self.results_table.setColumnWidth(0, scaled_px(metrics, DEFAULT_DOC_COLUMN_WIDTH))
        self.results_table.setColumnWidth(2, scaled_px(metrics, DEFAULT_MATCH_COLUMN_WIDTH))

    def changeEvent(self, event: QEvent) -> None:  # Qt override
        super().changeEvent(event)
        kind = event.type()
        if kind in (
            QEvent.Type.ApplicationPaletteChange,
            QEvent.Type.PaletteChange,
            QEvent.Type.StyleChange,
        ):
            self.refresh_theme()
        if kind in (
            QEvent.Type.FontChange,
            QEvent.Type.ApplicationFontChange,
            QEvent.Type.StyleChange,
        ):
            self.refresh_metrics()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # Qt override
        if watched is self.results_table:
            kind = event.type()
            if kind in (
                QEvent.Type.ApplicationPaletteChange,
                QEvent.Type.PaletteChange,
                QEvent.Type.StyleChange,
            ):
                self.refresh_theme()
            if kind in (
                QEvent.Type.FontChange,
                QEvent.Type.ApplicationFontChange,
                QEvent.Type.StyleChange,
            ):
                self.refresh_metrics()
        return super().eventFilter(watched, event)

    def _update_idle_summary(self) -> None:
        self.summary_label.set_content(self._scope_summary if self._scope_active else "", "")

    def _on_query_text_changed(self, text: str) -> None:
        if not text:
            self.query_cleared.emit()

    def _on_item_activated(self, item: QTableWidgetItem) -> None:
        self.results_table.setCurrentCell(item.row(), 0)
        self._emit_selected_hit()

    def _emit_selected_hit(self) -> None:
        hit = self.selected_hit()
        if hit is not None:
            self.hit_activated.emit(hit)

    def _sync_controls(self) -> None:
        readable = self._project_open and not self._closing
        self.query_edit.setEnabled(readable)
        self.search_button.setEnabled(readable)
        self.clear_button.setEnabled(readable)
        self.scope_button.setEnabled(readable)
        self.action_scope_filter.setEnabled(readable)
        self.action_scope_clear.setEnabled(readable and self._scope_active)
        self.ignore_diacritics_check.setEnabled(readable)
        self.case_sensitive_check.setEnabled(readable)
        self.whole_word_check.setEnabled(readable)
        has_hit = readable and self.selected_hit() is not None
        self.go_to_button.setEnabled(has_hit)
        self.action_go_to_text.setEnabled(has_hit)
        can_more = readable and self._truncated and not self._loading
        self.load_more_button.setVisible(self._truncated and self._project_open)
        self.load_more_button.setEnabled(can_more)
        can_export = (
            readable
            and not self._busy
            and not self._loading
            and self._has_results
            and self._total_hits > 0
            and self._export_allowed
        )
        self.export_button.setEnabled(can_export)
