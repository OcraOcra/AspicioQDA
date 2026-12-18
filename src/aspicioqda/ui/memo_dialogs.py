"""Modal dialogs for analytic memos, evidence linking and quotation comments (Stage A8.3).

All dialogs are presentation-only and perform zero database or session I/O:

- ``QuotationCommentDialog``: edits ``quotation.comment`` ("Comentario de la cita", strictly differentiated from
  analytic memos per ``UX_WORKFLOWS.md`` §4) with verbatim plain text (zero trimming, zero Unicode normalization) and a
  read-only quotation snippet for orientation.
- ``MemoLinkDialog``: lets the user pick an existing document, code or quotation in the project by typed ``MemoTarget``.
- ``MemoCreateDialog``: collects verbatim title and body for creating a memo linked atomically to a target entity.
- ``TargetMemosDialog``: bidirectional contextual access from a document, code or quotation (inspect linked memos, open
  one in the central Memos tab, link an existing memo, or create a new memo linked atomically to that target).
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cmp_to_key
from typing import Literal

from PySide6.QtCore import QCollator, QEvent, QLocale, QSize, Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from aspicioqda.app.memos import MemoSummary, MemoTarget
from aspicioqda.app.queries import QuotationView
from aspicioqda.domain.errors import ValidationError
from aspicioqda.domain.ids import MemoId
from aspicioqda.domain.memos import check_memo_body, check_memo_title, check_quotation_comment
from aspicioqda.ui import accessibility, messages, theme
from aspicioqda.ui.code_tree import code_label
from aspicioqda.ui.layout_utils import fit_dialog_to_screen
from aspicioqda.ui.worker import MemoLinkOptions

type UnsavedMemoChoice = Literal["save", "discard", "cancel"]

_DATA_ROLE = Qt.ItemDataRole.UserRole


def sort_memos_spanish(memos: tuple[MemoSummary, ...]) -> list[MemoSummary]:
    """Sort memos by Spanish collation on title, then exact code points, then id (deterministic)."""
    collator = QCollator(QLocale("es"))

    def compare(a: MemoSummary, b: MemoSummary) -> int:
        return (
            collator.compare(a.title, b.title)
            or (a.title > b.title) - (a.title < b.title)
            or (a.memo_id > b.memo_id) - (a.memo_id < b.memo_id)
        )

    return sorted(memos, key=cmp_to_key(compare))


def _quotation_snippet(text: str, limit: int = 80) -> str:
    single = text.replace("\n", " ").strip()
    return single if len(single) <= limit else single[: limit - 3] + "..."


class QuotationCommentDialog(QDialog):
    """Modal editor for ``quotation.comment`` ("Comentario de la cita", strictly distinct from a Memo)."""

    def __init__(self, parent: QWidget | None, view: QuotationView) -> None:
        super().__init__(parent)
        self.setObjectName("quotationCommentDialog")
        self.setWindowTitle(messages.QUOTATION_COMMENT_TITLE)
        self.setAccessibleName(messages.QUOTATION_COMMENT_TITLE)
        self.setModal(True)

        reference = messages.quotation_reference_text(view.document_number, view.quotation_number)
        range_label = QLabel(f"{messages.QUOTATION_COMMENT_SNIPPET} {reference}")
        range_label.setObjectName("quotationCommentRange")
        range_label.setToolTip(messages.quotation_position_tooltip(reference, view.start, view.end))

        self.snippet_view = QPlainTextEdit()
        self.snippet_view.setObjectName("quotationCommentSnippet")
        self.snippet_view.setReadOnly(True)
        self.snippet_view.setTabChangesFocus(True)
        self._sync_snippet_height()
        self.snippet_view.setPlainText(view.text_snapshot)
        self.snippet_view.setAccessibleName(messages.QUOTATION_COMMENT_SNIPPET)
        range_label.setBuddy(self.snippet_view)

        editor_label = QLabel(messages.QUOTATION_COMMENT_LABEL)
        editor_label.setWordWrap(True)

        self.comment_edit = QPlainTextEdit()
        self.comment_edit.setObjectName("quotationCommentEdit")
        self.comment_edit.setTabChangesFocus(True)
        self.comment_edit.setPlainText(view.comment)
        self.comment_edit.setAccessibleName(messages.QUOTATION_COMMENT_TITLE)
        self.comment_edit.setAccessibleDescription(messages.QUOTATION_COMMENT_HINT)
        editor_label.setBuddy(self.comment_edit)

        self.hint_label = QLabel(messages.QUOTATION_COMMENT_HINT)
        self.hint_label.setObjectName("quotationCommentHint")
        self.hint_label.setWordWrap(True)

        self.error_label = QLabel("")
        self.error_label.setObjectName("quotationCommentError")
        self.error_label.setWordWrap(True)
        self._validation_announcer = accessibility.ValidationAnnouncer(self.error_label, self)

        self.buttons = QDialogButtonBox()
        self.save_button = self.buttons.addButton(messages.MEMO_SAVE, QDialogButtonBox.ButtonRole.AcceptRole)
        self.cancel_button = self.buttons.addButton(messages.FILTER_CANCEL, QDialogButtonBox.ButtonRole.RejectRole)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(range_label)
        layout.addWidget(self.snippet_view)
        layout.addWidget(editor_label)
        layout.addWidget(self.comment_edit, 1)
        layout.addWidget(self.hint_label)
        layout.addWidget(self.error_label)
        layout.addWidget(self.buttons)

        self.comment_edit.textChanged.connect(self._validate)
        self._validate()
        self._validation_announcer.reset(self.error_label.text())
        fit_dialog_to_screen(self, QSize(500, 340), minimum=QSize(360, 260))
        self.comment_edit.setFocus()

    def _sync_snippet_height(self) -> None:
        self.snippet_view.setMaximumHeight(max(90, self.snippet_view.fontMetrics().lineSpacing() * 5))
        self.snippet_view.updateGeometry()

    def changeEvent(self, event: QEvent) -> None:  # Qt override
        super().changeEvent(event)
        if event.type() in (
            QEvent.Type.FontChange,
            QEvent.Type.ApplicationFontChange,
            QEvent.Type.StyleChange,
        ):
            self._sync_snippet_height()

    def _validate(self) -> None:
        try:
            check_quotation_comment(self.comment_edit.toPlainText())
        except ValidationError as exc:
            err = messages.quotation_comment_reason_text(str(exc.detail.get("reason", "")))
            self.error_label.setText(err)
            self.save_button.setEnabled(False)
            self._validation_announcer.notify(err)
        else:
            self.error_label.setText("")
            self.save_button.setEnabled(True)
            self._validation_announcer.notify("")

    def comment_text(self) -> str:
        """The comment text verbatim (zero trimming, zero Unicode normalization)."""
        return self.comment_edit.toPlainText()


class MemoLinkDialog(QDialog):
    """Selector letting the user pick one existing document, code or quotation to link to the current memo."""

    def __init__(
        self,
        parent: QWidget | None,
        options: MemoLinkOptions,
        already_linked: frozenset[MemoTarget],
    ) -> None:
        super().__init__(parent)
        self.setObjectName("memoLinkDialog")
        self.setWindowTitle(messages.MEMO_LINK_DIALOG_TITLE)
        self.setAccessibleName(messages.MEMO_LINK_DIALOG_TITLE)
        self.setModal(True)
        self._options = options
        self._already_linked = already_linked
        self._code_colors = {str(node.code_id): node.color for node in options.codes}

        self.kind_combo = QComboBox()
        self.kind_combo.setObjectName("memoLinkKind")
        self.kind_combo.setAccessibleName(messages.MEMO_LINK_KIND_ACCESSIBLE)
        self.kind_combo.addItem("Documentos", "document")
        self.kind_combo.addItem("Citas", "quotation")
        self.kind_combo.addItem("C\u00f3digos", "code")

        self.target_list = QListWidget()
        self.target_list.setObjectName("memoLinkTargetList")
        self.target_list.setAccessibleName(messages.MEMO_LINK_TARGETS_ACCESSIBLE)
        self.target_list.setWordWrap(True)

        self.empty_label = QLabel("")
        self.empty_label.setObjectName("memoLinkEmpty")
        self.empty_label.setWordWrap(True)

        self.buttons = QDialogButtonBox()
        self.link_button = self.buttons.addButton(messages.MEMO_LINK_ACCEPT, QDialogButtonBox.ButtonRole.AcceptRole)
        self.cancel_button = self.buttons.addButton(messages.FILTER_CANCEL, QDialogButtonBox.ButtonRole.RejectRole)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)

        kind_label = QLabel("Tipo de evidencia:")
        kind_label.setBuddy(self.kind_combo)
        layout = QVBoxLayout(self)
        layout.addWidget(kind_label)
        layout.addWidget(self.kind_combo)
        layout.addWidget(self.empty_label)
        layout.addWidget(self.target_list, 1)
        layout.addWidget(self.buttons)

        self.kind_combo.currentIndexChanged.connect(lambda _idx: self._populate())
        self.target_list.currentItemChanged.connect(lambda *_args: self._sync_buttons())
        self.target_list.itemActivated.connect(lambda _item: self._accept_if_valid())
        self._populate()
        fit_dialog_to_screen(self, QSize(520, 380), minimum=QSize(360, 240))

    def _populate(self) -> None:
        kind = str(self.kind_combo.currentData())
        self.target_list.clear()
        if kind == "document":
            for doc in self._options.documents:
                target = MemoTarget.document(doc.document_id)
                suffix = f" ({messages.MEMO_LINK_ALREADY})" if target in self._already_linked else ""
                item = QListWidgetItem(f"{doc.name}{suffix}")
                item.setData(_DATA_ROLE, target)
                self.target_list.addItem(item)
        elif kind == "code":
            pal = self.palette()
            dpr = self.devicePixelRatioF()
            for node in self._options.codes:
                target = MemoTarget.code(node.code_id)
                indent = "    " * node.depth
                suffix = f" ({messages.MEMO_LINK_ALREADY})" if target in self._already_linked else ""
                item = QListWidgetItem(f"{indent}{code_label(node)}{suffix}")
                item.setIcon(theme.code_swatch(node.color, pal, dpr))
                item.setData(_DATA_ROLE, target)
                self.target_list.addItem(item)
        else:
            for _doc_id, doc_name, view in self._options.quotations:
                target = MemoTarget.quotation(view.quotation_id)
                suffix = f" ({messages.MEMO_LINK_ALREADY})" if target in self._already_linked else ""
                snippet = _quotation_snippet(view.text_snapshot)
                reference = messages.quotation_reference_text(view.document_number, view.quotation_number)
                item = QListWidgetItem(f"{doc_name} \u00b7 {reference}: {snippet}{suffix}")
                item.setToolTip(messages.quotation_position_tooltip(reference, view.start, view.end))
                item.setData(_DATA_ROLE, target)
                self.target_list.addItem(item)

        has_items = self.target_list.count() > 0
        self.empty_label.setText("" if has_items else messages.MEMO_LINK_NO_TARGETS)
        self.empty_label.setVisible(not has_items)
        if has_items:
            self.target_list.setCurrentRow(0)
        self._sync_buttons()

    def _sync_buttons(self) -> None:
        self.link_button.setEnabled(self.selected_target() is not None)

    def _accept_if_valid(self) -> None:
        if self.selected_target() is not None:
            self.accept()

    def changeEvent(self, event: QEvent) -> None:  # Qt override
        super().changeEvent(event)
        if (
            event.type()
            in (
                QEvent.Type.ApplicationPaletteChange,
                QEvent.Type.PaletteChange,
                QEvent.Type.StyleChange,
            )
            and str(self.kind_combo.currentData()) == "code"
        ):
            pal = self.palette()
            dpr = self.devicePixelRatioF()
            for row in range(self.target_list.count()):
                item = self.target_list.item(row)
                data = item.data(_DATA_ROLE)
                if isinstance(data, MemoTarget) and data.kind == "code":
                    item.setIcon(theme.code_swatch(self._code_colors.get(str(data.target_id)), pal, dpr))

    def selected_target(self) -> MemoTarget | None:
        item: QListWidgetItem | None = self.target_list.currentItem()
        if item is None:
            return None
        data = item.data(_DATA_ROLE)
        return data if isinstance(data, MemoTarget) else None


class MemoCreateDialog(QDialog):
    """Simple form collecting verbatim title and body for a new memo linked to a target."""

    def __init__(self, parent: QWidget | None, target_caption: str) -> None:
        super().__init__(parent)
        self.setObjectName("memoCreateDialog")
        self.setWindowTitle(messages.MEMO_CREATE_DIALOG_TITLE)
        self.setAccessibleName(messages.MEMO_CREATE_DIALOG_TITLE)
        self.setModal(True)

        self.title_edit = QLineEdit()
        self.title_edit.setObjectName("memoCreateTitle")
        self.title_edit.setAccessibleName(messages.MEMO_TITLE_PLACEHOLDER)
        self.title_edit.setPlaceholderText(messages.MEMO_TITLE_PLACEHOLDER)

        self.hint_label = QLabel("")
        self.hint_label.setObjectName("memoCreateHint")
        self.hint_label.setWordWrap(True)
        self._validation_announcer = accessibility.ValidationAnnouncer(self.hint_label, self)

        self.body_edit = QPlainTextEdit()
        self.body_edit.setObjectName("memoCreateBody")
        self.body_edit.setAccessibleName(messages.MEMO_BODY_ACCESSIBLE)
        self.body_edit.setTabChangesFocus(True)
        self.body_edit.setPlaceholderText(messages.MEMO_BODY_PLACEHOLDER)

        self.buttons = QDialogButtonBox()
        self.save_button = self.buttons.addButton(messages.MEMO_SAVE, QDialogButtonBox.ButtonRole.AcceptRole)
        self.cancel_button = self.buttons.addButton(messages.FILTER_CANCEL, QDialogButtonBox.ButtonRole.RejectRole)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)

        caption = QLabel(f"Se vincular\u00e1 a: {target_caption}")
        caption.setWordWrap(True)

        title_label = QLabel("T\u00edtulo:")
        title_label.setBuddy(self.title_edit)
        body_label = QLabel("Texto:")
        body_label.setBuddy(self.body_edit)
        form = QFormLayout(self)
        form.addRow(caption)
        form.addRow(title_label, self.title_edit)
        form.addRow("", self.hint_label)
        form.addRow(body_label, self.body_edit)
        form.addRow(self.buttons)

        self.title_edit.textChanged.connect(self._validate)
        self.body_edit.textChanged.connect(self._validate)
        self._validate()
        self._validation_announcer.reset(self.hint_label.text())
        fit_dialog_to_screen(self, QSize(480, 320), minimum=QSize(360, 220))
        self.title_edit.setFocus()

    def _validate(self) -> None:
        try:
            check_memo_title(self.title_edit.text())
        except ValidationError as exc:
            err = messages.memo_title_reason_text(str(exc.detail.get("reason", "")))
            self.hint_label.setText(err)
            self.save_button.setEnabled(False)
            self._validation_announcer.notify(err)
            return
        try:
            check_memo_body(self.body_edit.toPlainText())
        except ValidationError as exc:
            err = messages.memo_body_reason_text(str(exc.detail.get("reason", "")))
            self.hint_label.setText(err)
            self.save_button.setEnabled(False)
            self._validation_announcer.notify(err)
            return
        self.hint_label.setText("")
        self.save_button.setEnabled(True)
        self._validation_announcer.notify("")

    def values(self) -> tuple[str, str]:
        """Title and body verbatim (zero trimming, zero Unicode normalization)."""
        return self.title_edit.text(), self.body_edit.toPlainText()


@dataclass(frozen=True, slots=True)
class TargetMemoAction:
    """User choice returned by ``TargetMemosDialog``."""

    kind: Literal["open", "link", "create"]
    memo_id: MemoId | None = None
    title: str = ""
    body: str = ""


class TargetMemosDialog(QDialog):
    """Contextual memos inspector for one document, code or quotation."""

    def __init__(
        self,
        parent: QWidget | None,
        target_caption: str,
        linked_memos: tuple[MemoSummary, ...],
        all_memos: tuple[MemoSummary, ...],
    ) -> None:
        super().__init__(parent)
        self.setObjectName("targetMemosDialog")
        self.setWindowTitle(messages.MEMO_TARGET_DIALOG_TITLE)
        self.setAccessibleName(messages.MEMO_TARGET_DIALOG_TITLE)
        self.setModal(True)
        self._target_caption = target_caption
        self._action: TargetMemoAction | None = None

        header = QLabel(target_caption)
        header.setObjectName("targetMemosHeader")
        header.setWordWrap(True)

        self.empty_label = QLabel(messages.MEMO_TARGET_EMPTY)
        self.empty_label.setObjectName("targetMemosEmpty")
        self.empty_label.setWordWrap(True)

        self.linked_list = QListWidget()
        self.linked_list.setObjectName("targetLinkedMemos")
        self.linked_list.setAccessibleName(messages.MEMO_TARGET_LINKED_ACCESSIBLE)
        self.linked_list.setWordWrap(True)
        header.setBuddy(self.linked_list)
        for memo in sort_memos_spanish(linked_memos):
            badge = messages.memo_counts_badge(memo.document_links, memo.quotation_links, memo.code_links)
            item = QListWidgetItem(f"{memo.title} \u2014 {badge}")
            item.setData(_DATA_ROLE, memo.memo_id)
            item.setToolTip(messages.memo_counts_tooltip(memo.document_links, memo.quotation_links, memo.code_links))
            self.linked_list.addItem(item)
        has_linked = self.linked_list.count() > 0
        self.empty_label.setVisible(not has_linked)
        if has_linked:
            self.linked_list.setCurrentRow(0)

        self.open_button = QPushButton(messages.MEMO_TARGET_OPEN)
        self.open_button.setObjectName("targetOpenMemoButton")
        self.open_button.clicked.connect(self._choose_open)

        self.existing_combo = QComboBox()
        self.existing_combo.setObjectName("targetExistingMemoCombo")
        self.existing_combo.setAccessibleName(messages.MEMO_TARGET_EXISTING_ACCESSIBLE)
        linked_ids = {m.memo_id for m in linked_memos}
        ordered_all = sort_memos_spanish(all_memos)
        for memo in ordered_all:
            suffix = f" ({messages.MEMO_LINK_ALREADY})" if memo.memo_id in linked_ids else ""
            self.existing_combo.addItem(f"{memo.title}{suffix}", memo.memo_id)

        self.link_existing_button = QPushButton(messages.MEMO_TARGET_LINK_EXISTING)
        self.link_existing_button.setObjectName("targetLinkExistingButton")
        self.link_existing_button.clicked.connect(self._choose_link)

        self.create_new_button = QPushButton(messages.MEMO_TARGET_CREATE_NEW)
        self.create_new_button.setObjectName("targetCreateMemoButton")
        self.create_new_button.clicked.connect(self._choose_create)

        self.close_button = QPushButton(messages.RETRIEVAL_DETAILS_CLOSE)
        self.close_button.setObjectName("targetMemosClose")
        self.close_button.clicked.connect(self.reject)

        link_row = QHBoxLayout()
        link_row.addWidget(self.existing_combo, 1)
        link_row.addWidget(self.link_existing_button)

        footer = QHBoxLayout()
        footer.addWidget(self.open_button)
        footer.addWidget(self.create_new_button)
        footer.addStretch(1)
        footer.addWidget(self.close_button)

        existing_label = QLabel("Vincular a un memo existente:")
        existing_label.setBuddy(self.existing_combo)
        layout = QVBoxLayout(self)
        layout.addWidget(header)
        layout.addWidget(self.empty_label)
        layout.addWidget(self.linked_list, 1)
        layout.addWidget(existing_label)
        layout.addLayout(link_row)
        layout.addLayout(footer)

        self.linked_list.currentItemChanged.connect(lambda *_args: self._sync_buttons())
        self.linked_list.itemActivated.connect(lambda _item: self._choose_open())
        self._sync_buttons()
        fit_dialog_to_screen(self, QSize(520, 380), minimum=QSize(380, 240))

    def _sync_buttons(self) -> None:
        self.open_button.setEnabled(self.linked_list.currentItem() is not None)
        has_existing = self.existing_combo.count() > 0
        self.existing_combo.setEnabled(has_existing)
        self.link_existing_button.setEnabled(has_existing)

    def _choose_open(self) -> None:
        item: QListWidgetItem | None = self.linked_list.currentItem()
        if item is None:
            return
        self._action = TargetMemoAction("open", memo_id=MemoId(str(item.data(_DATA_ROLE))))
        self.accept()

    def _choose_link(self) -> None:
        if self.existing_combo.currentIndex() < 0:
            return
        memo_id = MemoId(str(self.existing_combo.currentData()))
        self._action = TargetMemoAction("link", memo_id=memo_id)
        self.accept()

    def _choose_create(self) -> None:
        dialog = MemoCreateDialog(self, self._target_caption)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            title, body = dialog.values()
            self._action = TargetMemoAction("create", title=title, body=body)
            self.accept()

    def chosen_action(self) -> TargetMemoAction | None:
        return self._action
