"""Central Memos workspace panel (Stage A8.3; non-closable central tab index 2).

Designed to fit cleanly at both the ``479 x 545`` minimum main-window geometry and desktop layouts without adding any
``QSplitter`` or nested ``QToolBar`` (preserving the main window's splitter count and minimum size invariants):

- Left column: master memo list sorted by Spanish collation (title, exact code points, id), showing each memo's title,
  project-memo vs linked badge, concise per-kind link counts, and calm empty states.
- Right column: verbatim title (``QLineEdit``) and body (``QPlainTextEdit``) editors (zero trimming, zero Unicode
  normalization), created/modified metadata, live dirty/unsaved state, CRUD/link actions, and the linked evidence list
  showing documents, codes (with color swatches), and quotations (with current vs historical revision badges).

All persistence and evidence resolution runs off the GUI thread through ``MainWindow`` + ``SessionWorker``: this widget
only displays immutable DTOs and emits intent signals.
"""

from __future__ import annotations

from typing import Literal

from PySide6.QtCore import QEvent, QSize, Qt, Signal
from PySide6.QtGui import QAction, QIcon, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPlainTextEdit,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from aspicioqda.app.memos import (
    CodeMemoLink,
    DocumentMemoLink,
    MemoDetail,
    MemoLinkView,
    MemoSummary,
    QuotationMemoLink,
)
from aspicioqda.domain.errors import ValidationError
from aspicioqda.domain.ids import MemoId
from aspicioqda.domain.memos import check_memo_body, check_memo_title
from aspicioqda.ui import messages, theme
from aspicioqda.ui.filter_dialog import ElidedLabel
from aspicioqda.ui.memo_dialogs import sort_memos_spanish

type EditorMode = Literal["none", "new", "loaded"]

MEMO_ID_ROLE = Qt.ItemDataRole.UserRole
LINK_ROLE = Qt.ItemDataRole.UserRole


def _snippet(text: str, limit: int = 70) -> str:
    flat = text.replace("\n", " ").strip()
    return flat if len(flat) <= limit else flat[: limit - 3] + "..."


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
    """One compact horizontal row that asks for no minimum width so the central tab stays within 479 x 545."""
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


def _evidence_palette(palette: QPalette | None) -> QPalette:
    if palette is not None:
        return palette
    app = QApplication.instance()
    if isinstance(app, QApplication):
        return app.palette()
    return QPalette()


def _code_evidence_label(link: CodeMemoLink) -> str:
    notes = [messages.code_color_note(link.code_color)]
    if not link.is_codable:
        notes.append(messages.NOT_CODABLE_SUFFIX)
    visible = [note for note in notes if note]
    suffix = f" ({'; '.join(visible)})" if visible else ""
    return f"[C\u00f3digo] {link.code_name}{suffix}"


def _code_evidence_item(link: CodeMemoLink, palette: QPalette | None, dpr: float) -> tuple[str, str, QIcon | None]:
    label = _code_evidence_label(link)
    return label, label, theme.code_swatch(link.code_color, _evidence_palette(palette), dpr)


def format_evidence_item(
    link: MemoLinkView, palette: QPalette | None = None, dpr: float = 1.0
) -> tuple[str, str, QIcon | None]:
    """Display text, tooltip and optional icon for one ``MemoLinkView``."""
    if isinstance(link, DocumentMemoLink):
        label = f"[Documento] {link.document_name}"
        return label, label, None
    if isinstance(link, CodeMemoLink):
        return _code_evidence_item(link, palette, dpr)
    assert isinstance(link, QuotationMemoLink)
    rev_badge = (
        f"{messages.MEMO_REVISION_CURRENT} (n.\u00ba {link.revision_seq})"
        if link.is_current_revision
        else f"{messages.MEMO_REVISION_HISTORICAL} (n.\u00ba {link.revision_seq})"
    )
    reference = messages.quotation_reference_text(link.document_number, link.quotation_number)
    label = f"[Cita \u00b7 {rev_badge}] {link.document_name} \u00b7 {reference}: {_snippet(link.text_snapshot)}"
    position = messages.quotation_position_tooltip(reference, link.anchor.start, link.anchor.end)
    tip = f"{link.document_name} \u2014 {rev_badge}\n{position}\n{link.text_snapshot}"
    return label, tip, None


class MemosPanel(QWidget):
    """Central Memos workspace: master list, verbatim editor, and linked evidence list."""

    new_memo_requested = Signal()
    save_memo_requested = Signal()
    reload_memo_requested = Signal()
    delete_memo_requested = Signal()
    link_memo_requested = Signal()
    open_evidence_requested = Signal()
    unlink_evidence_requested = Signal()
    export_memo_requested = Signal()
    export_all_memos_requested = Signal()
    memo_selection_requested = Signal(object)  # MemoId | None

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("memosPanel")
        self.setAccessibleName(messages.MEMOS_TAB_TITLE)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)

        self._project_open = False
        self._busy = False
        self._mode: EditorMode = "none"
        self._loaded_detail: MemoDetail | None = None
        self._summaries: dict[MemoId, MemoSummary] = {}
        self._suppress_list_signal = False
        self._suppress_edit_signal = False

        # --- Left column: master list ---------------------------------------------------------------------------
        self.list_title = ElidedLabel(messages.MEMOS_TAB_TITLE, natural=True)
        self.list_title.setObjectName("memosListTitle")
        self.new_button = _tool_button(messages.MEMO_NEW, object_name="memoNewButton")
        self.new_button.clicked.connect(self.new_memo_requested.emit)
        self.action_export_memo = QAction(messages.MEMO_EXPORT_CURRENT, self)
        self.action_export_memo.triggered.connect(self.export_memo_requested.emit)
        self.action_export_all_memos = QAction(messages.MEMO_EXPORT_ALL, self)
        self.action_export_all_memos.triggered.connect(self.export_all_memos_requested.emit)
        self.export_menu = QMenu(messages.MEMO_EXPORT_BUTTON, self)
        self.export_menu.setObjectName("memoExportMenu")
        self.export_menu.addAction(self.action_export_memo)
        self.export_menu.addAction(self.action_export_all_memos)
        self.export_button = _tool_button(
            messages.MEMO_EXPORT_BUTTON,
            object_name="memoExportButton",
            accessible_name=messages.MEMO_EXPORT_BUTTON,
            tooltip=messages.MEMO_EXPORT_ALL.rstrip("\u2026"),
        )
        self.export_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.export_button.setMenu(self.export_menu)
        list_header = _compact_row(
            "memosListHeader",
            (self.list_title, self.new_button, self.export_button),
            stretch_index=0,
        )

        self.empty_label = ElidedLabel(messages.MEMOS_EMPTY_NO_PROJECT)
        self.empty_label.setObjectName("memosEmptyLabel")

        self.memo_list = QListWidget()
        self.memo_list.setObjectName("memoList")
        self.memo_list.setAccessibleName(messages.MEMOS_TAB_TITLE)
        self.memo_list.setWordWrap(True)
        self.memo_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.memo_list.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.memo_list.setMinimumSize(0, 0)
        self.memo_list.currentItemChanged.connect(self._on_list_selection_changed)
        self.list_title.setBuddy(self.memo_list)

        left_col = QVBoxLayout()
        left_col.setContentsMargins(0, 0, 0, 0)
        left_col.setSpacing(4)
        left_col.addWidget(list_header)
        left_col.addWidget(self.empty_label)
        left_col.addWidget(self.memo_list, 1)

        # --- Right column: verbatim editor + linked evidence ----------------------------------------------------
        self.state_label = ElidedLabel(messages.MEMOS_EMPTY_NO_PROJECT)
        self.state_label.setObjectName("memoStateLabel")
        self.meta_label = ElidedLabel("")
        self.meta_label.setObjectName("memoMetaLabel")

        self.save_button = _tool_button(messages.MEMO_SAVE, object_name="memoSaveButton")
        self.reload_button = _tool_button(
            messages.MEMO_RELOAD_SHORT,
            object_name="memoReloadButton",
            accessible_name=messages.MEMO_RELOAD,
            tooltip=messages.MEMO_RELOAD,
        )
        self.link_button = _tool_button(messages.MEMO_LINK, object_name="memoLinkButton")
        self.delete_button = _tool_button(
            messages.MEMO_DELETE_SHORT,
            object_name="memoDeleteButton",
            accessible_name=messages.MEMO_DELETE.rstrip("\u2026"),
            tooltip=messages.MEMO_DELETE.rstrip("\u2026"),
        )
        self.save_button.clicked.connect(self.save_memo_requested.emit)
        self.reload_button.clicked.connect(self.reload_memo_requested.emit)
        self.link_button.clicked.connect(self.link_memo_requested.emit)
        self.delete_button.clicked.connect(self.delete_memo_requested.emit)
        editor_actions = _compact_row(
            "memoEditorActions",
            (self.save_button, self.reload_button, self.link_button, self.delete_button),
        )

        self.title_edit = QLineEdit()
        self.title_edit.setObjectName("memoTitleEdit")
        self.title_edit.setAccessibleName(messages.MEMO_TITLE_PLACEHOLDER)
        self.title_edit.setPlaceholderText(messages.MEMO_TITLE_PLACEHOLDER)
        self.title_edit.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.title_edit.setMinimumWidth(0)
        self.title_edit.textChanged.connect(self._on_editor_changed)

        self.validation_label = ElidedLabel("")
        self.validation_label.setObjectName("memoValidationLabel")

        self.body_edit = QPlainTextEdit()
        self.body_edit.setObjectName("memoBodyEdit")
        self.body_edit.setAccessibleName("Texto del memo")
        self.body_edit.setPlaceholderText(messages.MEMO_BODY_PLACEHOLDER)
        self.body_edit.setTabChangesFocus(True)
        self.body_edit.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.body_edit.setMinimumSize(0, 48)
        self.body_edit.textChanged.connect(self._on_editor_changed)

        self.evidence_title = ElidedLabel(messages.MEMO_EVIDENCE_TITLE, natural=True)
        self.evidence_title.setObjectName("memoEvidenceTitle")
        self.open_evidence_button = _tool_button(
            messages.MEMO_OPEN_EVIDENCE_SHORT,
            object_name="memoOpenEvidenceButton",
            accessible_name=messages.MEMO_OPEN_EVIDENCE,
            tooltip=messages.MEMO_OPEN_EVIDENCE,
        )
        self.unlink_button = _tool_button(messages.MEMO_UNLINK, object_name="memoUnlinkButton")
        self.open_evidence_button.clicked.connect(self.open_evidence_requested.emit)
        self.unlink_button.clicked.connect(self.unlink_evidence_requested.emit)
        evidence_header = _compact_row(
            "memoEvidenceHeader",
            (self.evidence_title, self.open_evidence_button, self.unlink_button),
            stretch_index=0,
        )

        self.evidence_empty_label = ElidedLabel("")
        self.evidence_empty_label.setObjectName("memoEvidenceEmptyLabel")

        self.evidence_list = QListWidget()
        self.evidence_list.setObjectName("memoEvidenceList")
        self.evidence_list.setAccessibleName(messages.MEMO_EVIDENCE_TITLE)
        self.evidence_list.setWordWrap(True)
        self.evidence_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.evidence_list.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.evidence_list.setMinimumSize(0, 48)
        self.evidence_list.currentItemChanged.connect(lambda *_args: self._sync_controls())
        self.evidence_list.itemActivated.connect(lambda _item: self.open_evidence_requested.emit())
        self.evidence_title.setBuddy(self.evidence_list)

        right_col = QVBoxLayout()
        right_col.setContentsMargins(0, 0, 0, 0)
        right_col.setSpacing(4)
        right_col.addWidget(self.state_label)
        right_col.addWidget(self.meta_label)
        right_col.addWidget(editor_actions)
        right_col.addWidget(self.title_edit)
        right_col.addWidget(self.validation_label)
        right_col.addWidget(self.body_edit, 2)
        right_col.addWidget(evidence_header)
        right_col.addWidget(self.evidence_empty_label)
        right_col.addWidget(self.evidence_list, 1)

        outer = QHBoxLayout(self)
        outer.setContentsMargins(4, 4, 4, 4)
        outer.setSpacing(6)
        outer.addLayout(left_col, 2)
        outer.addLayout(right_col, 3)

        self._sync_controls()

    def minimumSizeHint(self) -> QSize:  # Qt override
        """Keep the central tab host's minimum geometry unchanged (<= 479 x 545 main window)."""
        return QSize(120, 120)

    # --- state queries ----------------------------------------------------------------------------------------------

    @property
    def mode(self) -> EditorMode:
        return self._mode

    @property
    def loaded_detail(self) -> MemoDetail | None:
        return self._loaded_detail

    def current_list_memo_id(self) -> MemoId | None:
        item: QListWidgetItem | None = self.memo_list.currentItem()
        if item is None:
            return None
        return MemoId(str(item.data(MEMO_ID_ROLE)))

    def selected_link(self) -> MemoLinkView | None:
        item: QListWidgetItem | None = self.evidence_list.currentItem()
        if item is None:
            return None
        data = item.data(LINK_ROLE)
        if isinstance(data, (DocumentMemoLink, QuotationMemoLink, CodeMemoLink)):
            return data
        return None

    def title_text(self) -> str:
        """Verbatim title text (zero trimming, zero Unicode normalization)."""
        return self.title_edit.text()

    def body_text(self) -> str:
        """Verbatim body text (zero trimming, zero Unicode normalization)."""
        return self.body_edit.toPlainText()

    def is_dirty(self) -> bool:
        if not self._project_open or self._mode == "none":
            return False
        if self._mode == "new":
            return self.title_text() != "" or self.body_text() != ""
        detail = self._loaded_detail
        if detail is None:
            return False
        return self.title_text() != detail.title or self.body_text() != detail.body

    def validation_error(self) -> str:
        """Spanish validation reason for the current editor inputs, or empty string if valid."""
        if self._mode == "none":
            return ""
        try:
            check_memo_title(self.title_text())
        except ValidationError as exc:
            return messages.memo_title_reason_text(str(exc.detail.get("reason", "")))
        try:
            check_memo_body(self.body_text())
        except ValidationError as exc:
            return messages.memo_body_reason_text(str(exc.detail.get("reason", "")))
        return ""

    # --- state updates (called by MainWindow) -----------------------------------------------------------------------

    def set_project_state(self, *, project_open: bool, busy: bool) -> None:
        self._project_open = project_open
        self._busy = busy
        if not project_open:
            self.clear_all()
            return
        self._sync_controls()

    def clear_all(self) -> None:
        self._summaries = {}
        self._mode = "none"
        self._loaded_detail = None
        self._suppress_list_signal = True
        try:
            self.memo_list.clear()
        finally:
            self._suppress_list_signal = False
        self._set_editor_fields("", "")
        self.evidence_list.clear()
        self._sync_controls()

    def set_memos(self, memos: tuple[MemoSummary, ...], *, select: MemoId | None = None) -> None:
        """Populate the master list sorted by Spanish collation without emitting spurious selection signals."""
        ordered = sort_memos_spanish(memos)
        self._summaries = {m.memo_id: m for m in ordered}
        target_id = select if select is not None else self.current_list_memo_id()
        self._suppress_list_signal = True
        try:
            self.memo_list.clear()
            selected_row = -1
            for index, memo in enumerate(ordered):
                badge = messages.memo_counts_badge(memo.document_links, memo.quotation_links, memo.code_links)
                item = QListWidgetItem(f"{memo.title}\n{badge}")
                item.setData(MEMO_ID_ROLE, memo.memo_id)
                counts_tip = messages.memo_counts_tooltip(memo.document_links, memo.quotation_links, memo.code_links)
                item.setToolTip(f"{memo.title}\n{counts_tip}")
                self.memo_list.addItem(item)
                if memo.memo_id == target_id:
                    selected_row = index
            if selected_row >= 0:
                self.memo_list.setCurrentRow(selected_row)
            else:
                self.memo_list.setCurrentRow(-1)
        finally:
            self._suppress_list_signal = False
        self._sync_controls()

    def select_list_memo_silently(self, memo_id: MemoId | None) -> None:
        """Move list highlight to ``memo_id`` (or none) without emitting ``memo_selection_requested``."""
        self._suppress_list_signal = True
        try:
            if memo_id is None:
                self.memo_list.setCurrentRow(-1)
            else:
                for row in range(self.memo_list.count()):
                    if self.memo_list.item(row).data(MEMO_ID_ROLE) == memo_id:
                        self.memo_list.setCurrentRow(row)
                        break
        finally:
            self._suppress_list_signal = False

    def start_new_memo(self) -> None:
        self._mode = "new"
        self._loaded_detail = None
        self.select_list_memo_silently(None)
        self._set_editor_fields("", "")
        self.evidence_list.clear()
        self._sync_controls()
        if self.title_edit.isVisible() and self.title_edit.isEnabled():
            self.title_edit.setFocus(Qt.FocusReason.OtherFocusReason)

    def show_memo_detail(self, detail: MemoDetail) -> None:
        self._mode = "loaded"
        self._loaded_detail = detail
        self.select_list_memo_silently(detail.memo_id)
        self._set_editor_fields(detail.title, detail.body)
        self._fill_evidence(detail.links)
        self._sync_controls()

    def clear_editor(self) -> None:
        self._mode = "none"
        self._loaded_detail = None
        self._set_editor_fields("", "")
        self.evidence_list.clear()
        self._sync_controls()

    def focus_default(self) -> None:
        """Move focus to a sensible control inside the panel when the Memos tab is activated."""
        if not self._project_open:
            return
        if self._mode in ("new", "loaded") and self.title_edit.isEnabled():
            self.title_edit.setFocus(Qt.FocusReason.OtherFocusReason)
        elif self.memo_list.count() > 0:
            self.memo_list.setFocus(Qt.FocusReason.OtherFocusReason)
        elif self.new_button.isEnabled():
            self.new_button.setFocus(Qt.FocusReason.OtherFocusReason)

    def refresh_theme(self) -> None:
        """Rebuild code-evidence color swatches for the current palette and DPR (Stage A13.2)."""
        pal = self.palette()
        dpr = self.devicePixelRatioF()
        for row in range(self.evidence_list.count()):
            item = self.evidence_list.item(row)
            link = item.data(LINK_ROLE)
            if isinstance(link, CodeMemoLink):
                item.setIcon(theme.code_swatch(link.code_color, pal, dpr))

    def changeEvent(self, event: QEvent) -> None:  # Qt override
        super().changeEvent(event)
        if event.type() in (
            QEvent.Type.ApplicationPaletteChange,
            QEvent.Type.PaletteChange,
            QEvent.Type.StyleChange,
        ):
            self.refresh_theme()

    # --- internals --------------------------------------------------------------------------------------------------

    def _set_editor_fields(self, title: str, body: str) -> None:
        self._suppress_edit_signal = True
        try:
            self.title_edit.setText(title)
            self.body_edit.setPlainText(body)
        finally:
            self._suppress_edit_signal = False

    def _fill_evidence(self, links: tuple[MemoLinkView, ...]) -> None:
        current_link = self.selected_link()
        keep_target = current_link.target if current_link is not None else None
        self.evidence_list.blockSignals(True)
        self.evidence_list.clear()
        selected_row = -1
        pal = self.palette()
        dpr = self.devicePixelRatioF()
        for index, link in enumerate(links):
            label, tip, icon = format_evidence_item(link, pal, dpr)
            item = QListWidgetItem(label)
            item.setData(LINK_ROLE, link)
            item.setToolTip(tip)
            if icon is not None:
                item.setIcon(icon)
            self.evidence_list.addItem(item)
            if keep_target is not None and link.target == keep_target:
                selected_row = index
        if selected_row >= 0:
            self.evidence_list.setCurrentRow(selected_row)
        self.evidence_list.blockSignals(False)

    def _on_list_selection_changed(self, current: QListWidgetItem | None, _previous: QListWidgetItem | None) -> None:
        if self._suppress_list_signal:
            return
        memo_id = None if current is None else MemoId(str(current.data(MEMO_ID_ROLE)))
        self.memo_selection_requested.emit(memo_id)

    def _on_editor_changed(self) -> None:
        if self._suppress_edit_signal:
            return
        self._sync_controls()

    def _sync_controls(self) -> None:
        is_open = self._project_open
        free = is_open and not self._busy
        editing = is_open and self._mode in ("new", "loaded")
        loaded = is_open and self._mode == "loaded" and self._loaded_detail is not None
        dirty = self.is_dirty()

        if not is_open:
            self.empty_label.set_content(messages.MEMOS_EMPTY_NO_PROJECT, "")
            self.empty_label.setVisible(True)
        elif not self._summaries:
            self.empty_label.set_content(messages.MEMOS_EMPTY_PROJECT, "")
            self.empty_label.setVisible(True)
        else:
            self.empty_label.set_content("", "")
            self.empty_label.setVisible(False)

        if not is_open:
            self.state_label.set_content(messages.MEMOS_EMPTY_NO_PROJECT, "")
            self.meta_label.set_content("", "")
        elif self._mode == "none":
            self.state_label.set_content(messages.MEMO_NONE_SELECTED, "")
            self.meta_label.set_content("", "")
        elif self._mode == "new":
            state = messages.MEMO_UNSAVED_STATE if dirty else messages.MEMO_NEW_DRAFT
            self.state_label.set_content(state, "")
            self.meta_label.set_content("", "")
        else:
            assert self._loaded_detail is not None
            state = messages.MEMO_UNSAVED_STATE if dirty else messages.MEMO_SAVED_STATE
            self.state_label.set_content(state, "")
            self.meta_label.set_content(
                messages.memo_metadata_text(self._loaded_detail.created_at, self._loaded_detail.modified_at), ""
            )

        err = self.validation_error() if editing else ""
        self.validation_label.set_content(err, "")
        self.validation_label.setVisible(bool(err))

        self.title_edit.setEnabled(editing)
        self.body_edit.setEnabled(editing)
        self.new_button.setEnabled(free)
        self.export_button.setEnabled(free)
        self.action_export_memo.setEnabled(free and loaded)
        self.action_export_all_memos.setEnabled(free)
        self.save_button.setEnabled(free and editing and not err)
        self.reload_button.setEnabled(free and (loaded or (self._mode == "new" and dirty)))
        self.delete_button.setEnabled(free and loaded)
        self.link_button.setEnabled(free and loaded)

        link = self.selected_link()
        has_links = loaded and self.evidence_list.count() > 0
        if not loaded:
            self.evidence_empty_label.set_content("", "")
            self.evidence_empty_label.setVisible(False)
        elif not has_links:
            self.evidence_empty_label.set_content(messages.MEMO_EVIDENCE_EMPTY, "")
            self.evidence_empty_label.setVisible(True)
        else:
            self.evidence_empty_label.set_content("", "")
            self.evidence_empty_label.setVisible(False)

        self.open_evidence_button.setEnabled(is_open and loaded and link is not None)
        self.unlink_button.setEnabled(free and loaded and link is not None)
