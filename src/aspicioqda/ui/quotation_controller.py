"""Presentation controller for quotation clicks, the floating codes popover and pastel colors (Issue #7).

Extracted from ``MainWindow`` so the window stays within the CodeScene file-size gate. It only talks to the window,
the UI theme helpers and application query DTOs; it never touches storage or SQL, so the ``ui -> app -> domain`` layer
boundary stays intact.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QPoint, QRectF, Qt
from PySide6.QtGui import QAction, QColor, QIcon, QPalette, QTextCursor
from PySide6.QtWidgets import QListWidget, QMenu

from aspicioqda.app.queries import QuotationView
from aspicioqda.domain.ids import CodeId, QuotationId
from aspicioqda.domain.offsets import U16Range
from aspicioqda.ui import messages, theme
from aspicioqda.ui.quotation_highlights import random_pastel_color, tokens_for_palette
from aspicioqda.ui.quotation_popover import PopoverCodeItem, popover_position

if TYPE_CHECKING:
    from aspicioqda.ui.main_window import MainWindow

QUOTATION_COLOR_ROLE = Qt.ItemDataRole.UserRole + 2


def _menu_label(text: str) -> str:
    """Escape user-authored ampersands so Qt never treats a code name as a mnemonic."""
    return text.replace("&", "&&")


class QuotationController:
    """Presentation handlers for quotation highlights, popover and pastel swatches; owned by one ``MainWindow``."""

    def __init__(self, window: MainWindow) -> None:
        self.window = window

    def _quotation_color_for(self, view: QuotationView) -> str:
        window = self.window
        key = str(view.quotation_id)
        existing = window._quotation_colors.get(key)
        if existing is not None:
            return existing
        color = random_pastel_color(window._last_quotation_color)
        window._quotation_colors[key] = color
        window._last_quotation_color = color
        return color

    def quotation_color(self, quotation_id: QuotationId | str) -> str | None:
        return self.window._quotation_colors.get(str(quotation_id))

    def _quotation_swatch(self, color: str, palette: QPalette | None = None) -> QIcon:
        window = self.window
        swatch_palette = window.document_quotations.palette() if palette is None else palette
        return theme.code_swatch(color, swatch_palette, window.devicePixelRatioF())

    def _refresh_quotation_list_swatches(self, widget: QListWidget, palette: QPalette) -> None:
        for row in range(widget.count()):
            item = widget.item(row)
            color = item.data(QUOTATION_COLOR_ROLE)
            if not isinstance(color, str):
                continue
            item.setIcon(self._quotation_swatch(color, palette))

    def _refresh_quotation_swatches(self, palette: QPalette) -> None:
        window = self.window
        self._refresh_quotation_list_swatches(window.document_quotations, palette)
        self._refresh_quotation_list_swatches(window.coded_quotations, palette)

    def _active_document_quotation(self) -> QuotationView | None:
        window = self.window
        identifier = window._selected_id(window.document_quotations)
        if identifier is None:
            return None
        return window._quotations.get(identifier)

    def _popover_code_items(self, view: QuotationView) -> tuple[PopoverCodeItem, ...]:
        window = self.window
        items: list[PopoverCodeItem] = []
        for coding in view.codings:
            node = window.codes.node(coding.code_id)
            color = None if node is None else node.color
            items.append(PopoverCodeItem(coding.code_name, color))
        return tuple(items)

    def _hide_quotation_popover(self) -> None:
        window = self.window
        window._popover_quotation_id = None
        window.quotation_popover.hide()

    def _refresh_quotation_popover(self) -> None:
        window = self.window
        view = self._active_document_quotation()
        if view is None:
            self._hide_quotation_popover()
            return
        label = messages.quotation_popover_label(view.quotation_number)
        color = window._quotation_colors.get(str(view.quotation_id))
        window.quotation_popover.set_content(label, color, self._popover_code_items(view))
        self._position_quotation_popover()

    def _show_quotation_popover(self, view: QuotationView) -> None:
        window = self.window
        window._popover_quotation_id = view.quotation_id
        self._refresh_quotation_popover()
        window.quotation_popover.show()
        window.quotation_popover.raise_()
        self._position_quotation_popover()

    def _sync_popover_for_selection(self) -> None:
        window = self.window
        if not window.quotation_popover.isVisible():
            return
        current = window._selected_id(window.document_quotations)
        if current is None:
            self._hide_quotation_popover()
            return
        if current != window._popover_quotation_id:
            self._hide_quotation_popover()
            return
        self._refresh_quotation_popover()

    def _position_quotation_popover(self) -> None:
        window = self.window
        if not window.quotation_popover.isVisible():
            return
        box = window.text_view.active_box()
        if box is None:
            return
        viewport = QRectF(window.text_view.viewport().rect())
        size = window.quotation_popover.size()
        window.quotation_popover.move(popover_position(box.bounding, size, viewport))

    def _quotation_at_position(self, pos: QPoint) -> QuotationView | None:
        window = self.window
        position = window.text_view.cursorForPosition(pos).position()
        matches: list[tuple[int, QuotationView]] = []
        for view in window._quotations.values():
            shown = window._displayed_range(view)
            if shown is None:
                continue
            if shown.start <= position < shown.end:
                matches.append((shown.end - shown.start, view))
        if not matches:
            return None
        return min(matches, key=lambda item: item[0])[1]

    def _document_quotation_row(self, quotation_id: QuotationId) -> int:
        widget = self.window.document_quotations
        for row in range(widget.count()):
            if widget.item(row).data(Qt.ItemDataRole.UserRole) == quotation_id:
                return row
        return -1

    def _set_document_quotation_selection(self, quotation_id: QuotationId) -> None:
        row = self._document_quotation_row(quotation_id)
        widget = self.window.document_quotations
        widget.blockSignals(True)
        if row < 0:
            widget.setCurrentRow(-1)
            widget.clearSelection()
        else:
            widget.setCurrentRow(row)
        widget.blockSignals(False)

    def _select_quotation_text_range(self, shown: U16Range) -> None:
        window = self.window
        cursor = QTextCursor(window.text_view.document())
        cursor.setPosition(shown.start)
        cursor.setPosition(shown.end, QTextCursor.MoveMode.KeepAnchor)
        window.text_view.setTextCursor(cursor)

    def _selection_matches_shown(self, shown: U16Range) -> bool:
        cursor = self.window.text_view.textCursor()
        if not cursor.hasSelection():
            return False
        return cursor.selectionStart() == shown.start and cursor.selectionEnd() == shown.end

    def _active_text_selection_shown(self) -> U16Range | None:
        window = self.window
        view = self._active_document_quotation()
        if view is None:
            return None
        shown = window._displayed_range(view)
        if shown is None:
            return None
        if not self._selection_matches_shown(shown):
            return None
        return shown

    def _apply_active_selection_palette(self) -> None:
        window = self.window
        if window._selection_palette_backup is not None:
            return
        if theme.is_high_contrast(window.text_view):
            return
        palette = window.text_view.palette()
        backup = (
            QColor(palette.color(QPalette.ColorRole.Highlight)),
            QColor(palette.color(QPalette.ColorRole.HighlightedText)),
        )
        tokens = tokens_for_palette(palette)
        window._selection_palette_backup = backup
        window._selection_palette_customized = True
        palette.setColor(QPalette.ColorRole.Highlight, QColor(tokens.active_background))
        palette.setColor(QPalette.ColorRole.HighlightedText, palette.color(QPalette.ColorRole.Text))
        window.text_view.setPalette(palette)

    def _restore_selection_palette(self) -> None:
        window = self.window
        backup = window._selection_palette_backup
        if backup is None:
            return
        window._selection_palette_backup = None
        window._selection_palette_customized = True
        palette = window.text_view.palette()
        palette.setColor(QPalette.ColorRole.Highlight, backup[0])
        palette.setColor(QPalette.ColorRole.HighlightedText, backup[1])
        window.text_view.setPalette(palette)

    def _sync_selection_palette_for_theme(self) -> None:
        window = self.window
        if not window._selection_palette_customized:
            return
        window._selection_palette_backup = None
        window.text_view.setPalette(QPalette(window.palette()))
        if self._active_text_selection_shown() is None:
            return
        self._apply_active_selection_palette()

    def _collapse_text_selection(self) -> None:
        cursor = self.window.text_view.textCursor()
        if not cursor.hasSelection():
            return
        cursor.setPosition(cursor.selectionStart())
        self.window.text_view.setTextCursor(cursor)

    def _clear_active_quotation(self, *, collapse_selection: bool = False) -> None:
        window = self.window
        if collapse_selection:
            self._collapse_text_selection()
        self._restore_selection_palette()
        self._hide_quotation_popover()
        widget = window.document_quotations
        widget.blockSignals(True)
        widget.setCurrentRow(-1)
        widget.clearSelection()
        widget.blockSignals(False)
        window._render_highlights()
        window._update_actions()

    def _clear_active_overlay(self) -> None:
        window = self.window
        self._collapse_text_selection()
        self._restore_selection_palette()
        self._hide_quotation_popover()
        window._render_highlights_for_selection(None)
        window.text_view.set_active_range(None)

    def _activate_quotation_from_text(self, view: QuotationView, shown: U16Range) -> None:
        window = self.window
        self._set_document_quotation_selection(view.quotation_id)
        self._select_quotation_text_range(shown)
        self._apply_active_selection_palette()
        window._render_highlights()
        window._update_actions()
        self._show_quotation_popover(view)

    def dismiss_search_highlight(self) -> None:
        """Clear only the temporary search-hit highlight, leaving any active quotation untouched."""
        window = self.window
        if window._search_highlight is None:
            return
        window._search_highlight = None
        window._render_highlights()

    def _handle_text_click(self, pos: QPoint) -> None:
        window = self.window
        self.dismiss_search_highlight()
        view = self._quotation_at_position(pos)
        if view is None:
            self._clear_active_quotation()
            return
        shown = window._displayed_range(view)
        if shown is None:
            self._clear_active_quotation()
            return
        self._activate_quotation_from_text(view, shown)

    def _handle_selection_started(self) -> None:
        self.dismiss_search_highlight()
        self._clear_active_quotation()

    def _dismiss_active_quotation(self) -> None:
        self._clear_active_quotation(collapse_selection=True)

    def _add_code_to_active_quotation(self) -> None:
        window = self.window
        view = self._active_document_quotation()
        if view is None:
            return
        shown = window._displayed_range(view)
        if shown is None:
            return
        self._select_quotation_text_range(shown)
        self._apply_active_selection_palette()
        window.code_selected_passage()

    # --- viewer right-click context menu (Issue #12) ---------------------------------------------------------------

    def build_text_context_menu(self, pos: QPoint) -> QMenu:
        """Build the document viewer menu for a right-click at viewport position ``pos``."""
        window = self.window
        menu = QMenu(window.text_view)
        menu.setObjectName("documentViewerContextMenu")
        if self._has_free_selection_at(pos):
            return self._plain_viewer_menu(menu)
        view = self._quotation_at_position(pos)
        shown = None if view is None else window._displayed_range(view)
        if view is None:
            return self._plain_viewer_menu(menu)
        if shown is None:
            return self._plain_viewer_menu(menu)
        self._activate_quotation_for_menu(view, shown)
        menu.setAccessibleName(messages.QUOTATION_CONTEXT_MENU_ACCESSIBLE)
        self._add_viewer_clipboard_actions(menu)
        menu.addSeparator()
        self._add_quotation_context_actions(menu, view)
        return menu

    def _has_free_selection_at(self, pos: QPoint) -> bool:
        """Whether the right-click is inside a free selection that is not an active saved quotation."""
        window = self.window
        cursor = window.text_view.textCursor()
        if not cursor.hasSelection():
            return False
        if self._active_text_selection_shown() is not None:
            return False
        position = window.text_view.cursorForPosition(pos).position()
        return cursor.selectionStart() <= position < cursor.selectionEnd()

    def _plain_viewer_menu(self, menu: QMenu) -> QMenu:
        menu.setAccessibleName(messages.VIEWER_CONTEXT_MENU_ACCESSIBLE)
        self._add_viewer_clipboard_actions(menu)
        return menu

    def _add_viewer_clipboard_actions(self, menu: QMenu) -> None:
        view = self.window.text_view
        copy_action = menu.addAction(messages.VIEWER_CONTEXT_COPY)
        copy_action.setEnabled(view.textCursor().hasSelection())
        copy_action.triggered.connect(lambda _checked=False: view.copy())
        select_all_action = menu.addAction(messages.VIEWER_CONTEXT_SELECT_ALL)
        select_all_action.setEnabled(not view.document().isEmpty())
        select_all_action.triggered.connect(lambda _checked=False: view.selectAll())

    def _mutations_enabled(self) -> bool:
        window = self.window
        if window._closing:
            return False
        if window.change_pending:
            return False
        if window._restore_flow_active:
            return False
        return window._project_open

    def _add_quotation_context_actions(self, menu: QMenu, view: QuotationView) -> None:
        quotation_id = view.quotation_id
        enabled = self._mutations_enabled()
        apply_action = menu.addAction(messages.VIEWER_CONTEXT_APPLY_CODE)
        apply_action.setEnabled(enabled)
        apply_action.triggered.connect(lambda _checked=False: self._apply_code_to_quotation(quotation_id))
        self._add_remove_coding_actions(menu, view, enabled)
        delete_action = menu.addAction(messages.VIEWER_CONTEXT_DELETE_QUOTATION)
        delete_action.setEnabled(enabled)
        delete_action.triggered.connect(lambda _checked=False: self._delete_quotation_from_menu(quotation_id))

    def _add_remove_coding_actions(self, menu: QMenu, view: QuotationView, enabled: bool) -> None:
        codings = view.codings
        if not codings:
            return
        if len(codings) == 1:
            coding = codings[0]
            action = menu.addAction(_menu_label(messages.remove_coding_action_text(coding.code_name)))
            action.setEnabled(enabled)
            self._connect_remove_action(action, view.quotation_id, coding.code_id)
            return
        submenu = menu.addMenu(messages.REMOVE_CODING)
        submenu.setObjectName("quotationContextRemoveCodingMenu")
        submenu.setAccessibleName(messages.QUOTATION_REMOVE_CODE_SUBMENU_ACCESSIBLE)
        submenu.menuAction().setEnabled(enabled)
        submenu.setEnabled(enabled)
        for coding in codings:
            action = submenu.addAction(_menu_label(coding.code_name))
            action.setEnabled(enabled)
            self._connect_remove_action(action, view.quotation_id, coding.code_id)

    def _connect_remove_action(self, action: QAction, quotation_id: QuotationId, code_id: CodeId) -> None:
        action.triggered.connect(lambda _checked=False: self._remove_coding_from_menu(quotation_id, code_id))

    def _remove_coding_from_menu(self, quotation_id: QuotationId, code_id: CodeId) -> None:
        self.window.coding.remove_coding_from(quotation_id, code_id)

    def _apply_code_to_quotation(self, quotation_id: QuotationId) -> None:
        if not self._select_document_quotation(quotation_id):
            return
        self.window.code_selected_passage()

    def _delete_quotation_from_menu(self, quotation_id: QuotationId) -> None:
        if not self._select_document_quotation(quotation_id):
            return
        self.window.delete_quotation()

    def _select_document_quotation(self, quotation_id: QuotationId) -> bool:
        window = self.window
        view = window._quotations.get(quotation_id)
        if view is None:
            return False
        shown = window._displayed_range(view)
        if shown is None:
            return False
        self._activate_quotation_for_menu(view, shown)
        return True

    def _activate_quotation_for_menu(self, view: QuotationView, shown: U16Range) -> None:
        window = self.window
        self.dismiss_search_highlight()
        self._set_document_quotation_selection(view.quotation_id)
        self._select_quotation_text_range(shown)
        self._apply_active_selection_palette()
        window._render_highlights()
        window._update_actions()
        self._sync_popover_for_selection()

    def _show_text_context_menu(self, pos: QPoint) -> None:
        menu = self.build_text_context_menu(pos)
        try:
            menu.exec(self.window.text_view.viewport().mapToGlobal(pos))
        finally:
            menu.deleteLater()
