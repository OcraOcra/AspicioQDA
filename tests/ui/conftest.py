"""Headless Qt fixtures (Stages 5.3 to 5.5). ``QT_QPA_PLATFORM=offscreen`` is set before any QApplication exists.

Opt-in native run (Stage 6a): start a *fresh* pytest process with ``ASPICIOQDA_UI_TEST_PLATFORM=windows`` to run the UI
tests on the native Windows Qt platform (visible windows). Only ``offscreen`` (the default) and ``windows`` are
accepted; anything else is refused. Native rendering is never the default.

Synthetic projects and texts only, under pytest's ``tmp_path``. Every window is closed after its test, which shuts
its session worker down cooperatively (the worker thread is never terminated).
"""

import os

# Only these two platforms are accepted (any other value is a KeyError); native rendering is never the default.
os.environ["QT_QPA_PLATFORM"] = {"offscreen": "offscreen", "windows": "windows"}[
    os.environ.get("ASPICIOQDA_UI_TEST_PLATFORM", "offscreen")
]

import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QWidget

from aspicioqda.app.attributes import AttributeValueRow
from aspicioqda.app.document_filters import DocumentFilterOptions
from aspicioqda.app.memos import MemoSummary, MemoTarget
from aspicioqda.app.queries import CodeNode, QuotationView
from aspicioqda.app.retrieval import RetrievalFilterOptions
from aspicioqda.app.session import BackupSummary
from aspicioqda.domain.attribute_values import AttributeType
from aspicioqda.domain.comparative import ComparativeQuery
from aspicioqda.domain.document_filter import DocumentFilter
from aspicioqda.domain.ids import AttributeId, CodeId
from aspicioqda.domain.retrieval_filter import RetrievalFilter
from aspicioqda.interchange.coded_quotations import ExportFormat
from aspicioqda.interchange.refi_export import RefiExportSummary
from aspicioqda.ui.code_picker import CodePick
from aspicioqda.ui.main_window import MainWindow
from aspicioqda.ui.memo_dialogs import TargetMemoAction, UnsavedMemoChoice
from aspicioqda.ui.refi_report_dialog import RefiExportReportDialog
from aspicioqda.ui.worker import MemoLinkOptions


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    assert isinstance(app, QApplication)
    return app


@dataclass
class FakePrompts:
    """Scripted answers instead of dialogs."""

    new: tuple[Path, str, str] | None = None
    open: Path | None = None
    imports: list[Path] = field(default_factory=list)
    code_names: list[str] = field(default_factory=list)
    author_names: list[str] = field(default_factory=list)
    exports: list[tuple[Path, ExportFormat]] = field(default_factory=list)
    #: Stage 5.7: answers to "which coding?" (an index, or None to cancel) and to the removal confirmation.
    coding_choices: list[int | None] = field(default_factory=list)
    confirmations: list[bool] = field(default_factory=list)
    #: What the window asked: the offered labels and preselected index, and each confirmation text.
    offered: list[tuple[tuple[str, ...], int]] = field(default_factory=list)
    confirmation_texts: list[str] = field(default_factory=list)
    #: Stage 5.8: answers to "Editar c\u00f3digo" (name, description, colour; None cancels) and to "Mover c\u00f3digo"
    #: (an index into the offered parents; None cancels), and what was offered.
    code_edits: list[tuple[str, str, str | None] | None] = field(default_factory=list)
    edit_shown: list[tuple[str, str, str | None]] = field(default_factory=list)
    parent_choices: list[int | None] = field(default_factory=list)
    parents_offered: list[tuple[tuple[str, ...], int]] = field(default_factory=list)
    #: Stage 5.9: answers to "Exportar libro de c\u00f3digos" (destination and format; empty cancels).
    codebook_exports: list[tuple[Path, ExportFormat]] = field(default_factory=list)
    #: Stage A9.4: answers to "where to export the shown retrieval", and how often the window asked.
    retrieval_exports: list[tuple[Path, ExportFormat]] = field(default_factory=list)
    retrieval_export_asked: int = 0
    #: Runs while the destination dialog is "open" (the real one is modal and the event loop keeps running under it).
    retrieval_destination_hook: Callable[[], None] | None = None
    #: Stage A7.2c: answers to the migration consent (``False`` when none is scripted) and the texts shown.
    migration_answers: list[bool] = field(default_factory=list)
    migration_texts: list[str] = field(default_factory=list)
    #: Stage A7.3: answers to the group form (name, description; None cancels), the member dialog (indices; None
    #: cancels) and the destructive-group confirmation, and what was shown.
    group_forms: list[tuple[str, str] | None] = field(default_factory=list)
    group_forms_shown: list[tuple[str, str, str]] = field(default_factory=list)
    member_choices: list[frozenset[int] | None] = field(default_factory=list)
    members_offered: list[tuple[str, tuple[str, ...], frozenset[int]]] = field(default_factory=list)
    group_confirmations: list[bool] = field(default_factory=list)
    group_confirmations_shown: list[tuple[str, str, str]] = field(default_factory=list)
    #: Stage A7.4: answers to the attribute form (name, description, type; None cancels), to the document value
    #: editor (a value or None per attribute id; None cancels) and to the attribute-deletion confirmation, and what
    #: was shown. ``value_edit_hook`` runs when the editor opens (tests use it to interleave other requests).
    attribute_forms: list[tuple[str, str, AttributeType] | None] = field(default_factory=list)
    attribute_forms_shown: list[tuple[str, str, str, AttributeType | None]] = field(default_factory=list)
    value_edits: list[dict[AttributeId, str | None] | None] = field(default_factory=list)
    value_edits_shown: list[tuple[str, tuple[AttributeValueRow, ...]]] = field(default_factory=list)
    value_edit_hook: Callable[[], None] | None = None
    attribute_confirmations: list[bool] = field(default_factory=list)
    attribute_confirmations_shown: list[tuple[str, str, str]] = field(default_factory=list)
    #: Stage A7.6: answers to the document filter dialog (a filter; None cancels) and what was offered to it: the
    #: options (selected values nobody holds any more included) and the filter that was checked at first.
    filter_choices: list[DocumentFilter | None] = field(default_factory=list)
    filter_offered: list[tuple[DocumentFilterOptions, DocumentFilter]] = field(default_factory=list)
    #: Stage A9.2c1: answers to the retrieval-filter dialog (a filter; None cancels) and what was offered to it.
    retrieval_filter_choices: list[RetrievalFilter | None] = field(default_factory=list)
    retrieval_filter_offered: list[tuple[RetrievalFilterOptions, RetrievalFilter]] = field(default_factory=list)
    #: Stage A9.2f: the (title, text) of every retrieval-details window the main window asked to show.
    retrieval_details_shown: list[tuple[str, str]] = field(default_factory=list)
    #: Stage A8.3: scripted answers and recordings for memos and quotation comments.
    unsaved_memo_choices: list[UnsavedMemoChoice] = field(default_factory=list)
    unsaved_memo_asked: int = 0
    memo_confirmations: list[bool] = field(default_factory=list)
    memo_confirmations_shown: list[tuple[str, str, str]] = field(default_factory=list)
    memo_link_choices: list[MemoTarget | None] = field(default_factory=list)
    memo_link_offered: list[tuple[MemoLinkOptions, frozenset[MemoTarget]]] = field(default_factory=list)
    target_memo_choices: list[TargetMemoAction | None] = field(default_factory=list)
    target_memos_shown: list[tuple[str, tuple[MemoSummary, ...], tuple[MemoSummary, ...]]] = field(default_factory=list)
    quotation_comment_edits: list[str | None] = field(default_factory=list)
    quotation_comment_shown: list[QuotationView] = field(default_factory=list)
    quotation_comment_hook: Callable[[], None] | None = None
    #: Stage A11.3: scripted answers and recordings for comparative retrieval configuration.
    comparison_choices: list[ComparativeQuery | None] = field(default_factory=list)
    comparison_offered: list[
        tuple[tuple[CodeNode, ...], DocumentFilterOptions, ComparativeQuery | None, CodeId | None]
    ] = field(default_factory=list)
    comparison_hook: Callable[[], None] | None = None
    #: Stage A12.3: scripted answers, modal hooks, and recordings for memo, search, comparative, and REFI-QDA exports.
    memo_exports: list[Path] = field(default_factory=list)
    memo_export_asked: list[bool] = field(default_factory=list)
    memo_destination_hook: Callable[[], None] | None = None
    search_exports: list[tuple[Path, ExportFormat]] = field(default_factory=list)
    search_export_asked: int = 0
    search_destination_hook: Callable[[], None] | None = None
    comparative_exports: list[tuple[Path, ExportFormat]] = field(default_factory=list)
    comparative_export_asked: int = 0
    comparative_destination_hook: Callable[[], None] | None = None
    refi_exports: list[Path] = field(default_factory=list)
    refi_export_asked: int = 0
    refi_destination_hook: Callable[[], None] | None = None
    refi_reports_shown: list[tuple[str, str, RefiExportSummary]] = field(default_factory=list)
    #: Optional callback receiving the live modal ``RefiExportReportDialog`` to test real modal Exec / Escape / close.
    refi_report_step: Callable[[RefiExportReportDialog], None] | None = None
    #: Tier A A5/A6: deletion confirmations, Ctrl+K code picker choices and what was offered.
    deletion_confirmations: list[bool] = field(default_factory=list)
    deletion_confirmations_shown: list[tuple[str, str, str]] = field(default_factory=list)
    code_picks: list[CodePick | None] = field(default_factory=list)
    code_picker_offered: list[tuple[tuple[CodeNode, ...], tuple[CodeId, ...]]] = field(default_factory=list)
    #: Tier A1: scripted answers, recordings, and hook for backup selection and restoration confirmations.
    backup_choices: list[str | None] = field(default_factory=list)
    backup_offered: list[tuple[BackupSummary, ...]] = field(default_factory=list)
    backup_choose_hook: Callable[[], None] | None = None
    backup_confirmations: list[bool] = field(default_factory=list)
    backup_confirmations_shown: list[str] = field(default_factory=list)

    def new_project(self, parent: QWidget) -> tuple[Path, str, str] | None:
        return self.new

    def open_project(self, parent: QWidget) -> Path | None:
        return self.open

    def import_document(self, parent: QWidget) -> Path | None:
        return self.imports.pop(0) if self.imports else None

    def code_name(self, parent: QWidget) -> str | None:
        return self.code_names.pop(0) if self.code_names else None

    def author_name(self, parent: QWidget) -> str | None:
        return self.author_names.pop(0) if self.author_names else None

    def export_destination(self, parent: QWidget) -> tuple[Path, ExportFormat] | None:
        return self.exports.pop(0) if self.exports else None

    def choose_coding(self, parent: QWidget, labels: tuple[str, ...], current: int) -> int | None:
        self.offered.append((labels, current))
        return self.coding_choices.pop(0) if self.coding_choices else None

    def confirm_removal(self, parent: QWidget, text: str) -> bool:
        self.confirmation_texts.append(text)
        return self.confirmations.pop(0) if self.confirmations else False

    def confirm_deletion_action(self, parent: QWidget, title: str, text: str, accept_label: str) -> bool:
        self.deletion_confirmations_shown.append((title, text, accept_label))
        return self.deletion_confirmations.pop(0) if self.deletion_confirmations else False

    def choose_code(
        self, parent: QWidget, nodes: tuple[CodeNode, ...], recent_ids: tuple[CodeId, ...]
    ) -> CodePick | None:
        self.code_picker_offered.append((nodes, recent_ids))
        return self.code_picks.pop(0) if self.code_picks else None

    def edit_code(
        self, parent: QWidget, name: str, description: str, color: str | None
    ) -> tuple[str, str, str | None] | None:
        self.edit_shown.append((name, description, color))
        return self.code_edits.pop(0) if self.code_edits else None

    def codebook_destination(self, parent: QWidget) -> tuple[Path, ExportFormat] | None:
        return self.codebook_exports.pop(0) if self.codebook_exports else None

    def retrieval_destination(self, parent: QWidget) -> tuple[Path, ExportFormat] | None:
        self.retrieval_export_asked += 1
        if self.retrieval_destination_hook is not None:
            self.retrieval_destination_hook()
        return self.retrieval_exports.pop(0) if self.retrieval_exports else None

    def memo_export_destination(self, parent: QWidget, *, single: bool) -> Path | None:
        self.memo_export_asked.append(single)
        if self.memo_destination_hook is not None:
            self.memo_destination_hook()
        return self.memo_exports.pop(0) if self.memo_exports else None

    def search_export_destination(self, parent: QWidget) -> tuple[Path, ExportFormat] | None:
        self.search_export_asked += 1
        if self.search_destination_hook is not None:
            self.search_destination_hook()
        return self.search_exports.pop(0) if self.search_exports else None

    def comparative_export_destination(self, parent: QWidget) -> tuple[Path, ExportFormat] | None:
        self.comparative_export_asked += 1
        if self.comparative_destination_hook is not None:
            self.comparative_destination_hook()
        return self.comparative_exports.pop(0) if self.comparative_exports else None

    def refi_export_destination(self, parent: QWidget) -> Path | None:
        self.refi_export_asked += 1
        if self.refi_destination_hook is not None:
            self.refi_destination_hook()
        return self.refi_exports.pop(0) if self.refi_exports else None

    def show_refi_export_report(self, parent: QWidget, title: str, text: str, summary: RefiExportSummary) -> None:
        self.refi_reports_shown.append((title, text, summary))
        step = self.refi_report_step
        if step is None:
            return
        dialog = RefiExportReportDialog(parent, title, text)
        if isinstance(parent, MainWindow):
            parent._refi_report_dialog = dialog
        QTimer.singleShot(25, lambda: step(dialog))
        try:
            dialog.exec()
        finally:
            if isinstance(parent, MainWindow) and parent._refi_report_dialog is dialog:
                parent._refi_report_dialog = None
        dialog.deleteLater()

    def choose_parent(self, parent: QWidget, labels: tuple[str, ...], current: int) -> int | None:
        self.parents_offered.append((labels, current))
        return self.parent_choices.pop(0) if self.parent_choices else None

    def group_form(self, parent: QWidget, title: str, name: str, description: str) -> tuple[str, str] | None:
        self.group_forms_shown.append((title, name, description))
        return self.group_forms.pop(0) if self.group_forms else None

    def choose_group_members(
        self, parent: QWidget, group_name: str, labels: tuple[str, ...], checked: frozenset[int]
    ) -> frozenset[int] | None:
        self.members_offered.append((group_name, labels, checked))
        return self.member_choices.pop(0) if self.member_choices else None

    def confirm_group_action(self, parent: QWidget, title: str, text: str, accept_label: str) -> bool:
        self.group_confirmations_shown.append((title, text, accept_label))
        return self.group_confirmations.pop(0) if self.group_confirmations else False

    def attribute_form(
        self, parent: QWidget, title: str, name: str, description: str, value_type: AttributeType | None
    ) -> tuple[str, str, AttributeType] | None:
        self.attribute_forms_shown.append((title, name, description, value_type))
        return self.attribute_forms.pop(0) if self.attribute_forms else None

    def edit_document_attributes(
        self, parent: QWidget, document_name: str, rows: tuple[AttributeValueRow, ...]
    ) -> dict[AttributeId, str | None] | None:
        self.value_edits_shown.append((document_name, rows))
        if self.value_edit_hook is not None:
            self.value_edit_hook()
        return self.value_edits.pop(0) if self.value_edits else None

    def confirm_attribute_action(self, parent: QWidget, title: str, text: str, accept_label: str) -> bool:
        self.attribute_confirmations_shown.append((title, text, accept_label))
        return self.attribute_confirmations.pop(0) if self.attribute_confirmations else False

    def choose_document_filter(
        self, parent: QWidget, options: DocumentFilterOptions, current: DocumentFilter
    ) -> DocumentFilter | None:
        self.filter_offered.append((options, current))
        return self.filter_choices.pop(0) if self.filter_choices else None

    def choose_retrieval_filter(
        self, parent: QWidget, options: RetrievalFilterOptions, current: RetrievalFilter
    ) -> RetrievalFilter | None:
        self.retrieval_filter_offered.append((options, current))
        return self.retrieval_filter_choices.pop(0) if self.retrieval_filter_choices else None

    def show_retrieval_details(self, parent: QWidget, title: str, text: str) -> None:
        self.retrieval_details_shown.append((title, text))

    def confirm_migration(self, parent: QWidget, text: str) -> bool:
        self.migration_texts.append(text)
        return self.migration_answers.pop(0) if self.migration_answers else False

    def choose_backup_restore(self, parent: QWidget, backups: tuple[BackupSummary, ...]) -> str | None:
        self.backup_offered.append(backups)
        if self.backup_choose_hook is not None:
            self.backup_choose_hook()
        return self.backup_choices.pop(0) if self.backup_choices else None

    def confirm_restore_backup(self, parent: QWidget, text: str) -> bool:
        self.backup_confirmations_shown.append(text)
        return self.backup_confirmations.pop(0) if self.backup_confirmations else False

    def confirm_unsaved_memo(self, parent: QWidget) -> UnsavedMemoChoice:
        self.unsaved_memo_asked += 1
        return self.unsaved_memo_choices.pop(0) if self.unsaved_memo_choices else "discard"

    def confirm_memo_action(self, parent: QWidget, title: str, text: str, accept_label: str) -> bool:
        self.memo_confirmations_shown.append((title, text, accept_label))
        return self.memo_confirmations.pop(0) if self.memo_confirmations else False

    def choose_memo_link(
        self, parent: QWidget, options: MemoLinkOptions, already_linked: frozenset[MemoTarget]
    ) -> MemoTarget | None:
        self.memo_link_offered.append((options, already_linked))
        return self.memo_link_choices.pop(0) if self.memo_link_choices else None

    def show_target_memos(
        self,
        parent: QWidget,
        target_caption: str,
        linked_memos: tuple[MemoSummary, ...],
        all_memos: tuple[MemoSummary, ...],
    ) -> TargetMemoAction | None:
        self.target_memos_shown.append((target_caption, linked_memos, all_memos))
        return self.target_memo_choices.pop(0) if self.target_memo_choices else None

    def edit_quotation_comment(self, parent: QWidget, view: QuotationView) -> str | None:
        self.quotation_comment_shown.append(view)
        if self.quotation_comment_hook is not None:
            self.quotation_comment_hook()
        return self.quotation_comment_edits.pop(0) if self.quotation_comment_edits else None

    def configure_comparison(
        self,
        parent: QWidget,
        codes: tuple[CodeNode, ...],
        options: DocumentFilterOptions,
        current: ComparativeQuery | None,
        preselected_code_id: CodeId | None,
    ) -> ComparativeQuery | None:
        self.comparison_offered.append((codes, options, current, preselected_code_id))
        if self.comparison_hook is not None:
            self.comparison_hook()
        return self.comparison_choices.pop(0) if self.comparison_choices else None


def wait_until(app: QApplication, predicate: Callable[[], bool], timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError("condition not reached in time")
        app.processEvents()
        time.sleep(0.005)
    app.processEvents()


@pytest.fixture
def prompts() -> FakePrompts:
    return FakePrompts()


@pytest.fixture
def window(qapp: QApplication, prompts: FakePrompts) -> Iterator[MainWindow]:
    win = MainWindow(prompts=prompts)
    yield win
    win.close()  # closeEvent: the worker closes any open project on its own thread and ends
    assert win.worker.isFinished()
    win.deleteLater()
    qapp.processEvents()


@pytest.fixture
def wait(qapp: QApplication) -> Callable[[Callable[[], bool]], None]:
    """Process Qt events until ``predicate()`` holds (bounded)."""

    def run(predicate: Callable[[], bool]) -> None:
        wait_until(qapp, predicate)

    return run
