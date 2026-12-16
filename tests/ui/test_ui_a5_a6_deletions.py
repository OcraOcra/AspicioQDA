"""Stage A5/A6 UI: safe deletion commands for codes, quotations, documents and memos; Ctrl+K/Ctrl+Q scoping.

Synthetic data only; runs offscreen (quality gate) and natively on Windows (``ASPICIOQDA_UI_TEST_PLATFORM=windows``).
"""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QListWidgetItem, QSplitter, QToolBar
from tests.ui.conftest import FakePrompts

from aspicioqda.app import commands
from aspicioqda.app.attributes import create_attribute, set_document_attributes
from aspicioqda.app.groups import create_document_group, set_group_members
from aspicioqda.app.memos import MemoTarget, create_memo, link_memo
from aspicioqda.app.queries import CodeNode
from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.domain.attribute_values import AttributeType
from aspicioqda.domain.comparative import ComparativeQuery, GroupComparison
from aspicioqda.domain.document_filter import DocumentFilter
from aspicioqda.domain.ids import CodeId, DocumentGroupId, DocumentId, QuotationId
from aspicioqda.ui import messages
from aspicioqda.ui.code_picker import (
    PICK_ROLE,
    CodePickerDialog,
    ExistingCodePick,
    NewCodePick,
)
from aspicioqda.ui.main_window import MainWindow

type Wait = Callable[[Callable[[], bool]], None]

NATIVE = os.environ.get("ASPICIOQDA_UI_TEST_PLATFORM", "offscreen") == "windows"
TEXT_A = "Documento Alfa con texto suficiente para citas.\n"
TEXT_B = "Documento Beta con otro texto distinto.\n"


@dataclass(frozen=True)
class Built:
    path: Path
    doc_a: DocumentId
    doc_b: DocumentId
    q_a1: QuotationId
    q_a2: QuotationId
    q_b1: QuotationId
    code_root: CodeId
    code_child: CodeId
    group_norte: DocumentGroupId
    group_sur: DocumentGroupId
    memo_main: str
    memo_other: str


def settle(qapp: QApplication, rounds: int = 4) -> None:
    for _ in range(rounds):
        qapp.processEvents()


def activate_window(window: MainWindow, qapp: QApplication) -> None:
    window.show()
    window.raise_()
    window.activateWindow()
    settle(qapp, 6)


def query(path: Path, sql: str, params: tuple[object, ...] = ()) -> list[tuple[object, ...]]:
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        return list(conn.execute(sql, params).fetchall())
    finally:
        conn.close()


def build_world(tmp_path: Path) -> Built:
    path = tmp_path / "a5_a6.aspicio"
    file_a = tmp_path / "doc_a.txt"
    file_b = tmp_path / "doc_b.txt"
    file_a.write_text(TEXT_A, encoding="utf-8")
    file_b.write_text(TEXT_B, encoding="utf-8")
    created = ProjectSession.create(path, project_name="Proyecto A5 A6", author_name="Investigadora")
    assert isinstance(created, SessionOpened)
    session = created.session
    try:
        doc_a = commands.import_text_document(session, file_a).document_id
        doc_b = commands.import_text_document(session, file_b).document_id
        q_a1 = commands.create_quotation(session, doc_a, 0, 8).quotation_id
        q_a2 = commands.create_quotation(session, doc_a, 9, 14).quotation_id
        q_b1 = commands.create_quotation(session, doc_b, 0, 8).quotation_id
        code_root = commands.create_code(session, "Tema")
        code_child = commands.create_code(session, "Subtema", parent_id=code_root)
        commands.apply_code(session, q_a1, code_root)
        commands.apply_code(session, q_a1, code_child)
        commands.apply_code(session, q_a2, code_root)
        group_norte = create_document_group(session, "Norte")
        group_sur = create_document_group(session, "Sur")
        set_group_members(session, group_norte, expected_members=(), members=[doc_a])
        set_group_members(session, group_sur, expected_members=(), members=[doc_b])
        attribute = create_attribute(session, "Sector", AttributeType.TEXT)
        set_document_attributes(session, doc_a, expected_values={}, changes={attribute: "Rural"})
        memo_main = create_memo(session, "Memo principal", "texto principal")
        memo_other = create_memo(session, "Memo secundario", "texto secundario")
        link_memo(session, memo_main, MemoTarget.document(doc_a))
        link_memo(session, memo_main, MemoTarget.quotation(q_a1))
        link_memo(session, memo_main, MemoTarget.code(code_root))
        link_memo(session, memo_other, MemoTarget.quotation(q_a2))
    finally:
        session.close()
    opened = ProjectSession.open(path)
    assert isinstance(opened, SessionOpened)
    opened.session.close()
    return Built(
        path,
        doc_a,
        doc_b,
        q_a1,
        q_a2,
        q_b1,
        code_root,
        code_child,
        group_norte,
        group_sur,
        memo_main,
        memo_other,
    )


def open_project(
    window: MainWindow,
    prompts: FakePrompts,
    qapp: QApplication,
    wait: Wait,
    path: Path,
    *,
    document_count: int = 2,
) -> None:
    prompts.open = path
    window.action_open.trigger()
    wait(lambda: window.idle and window._project_open and window.documents.count() == document_count)
    settle(qapp, 4)


@dataclass(frozen=True)
class FilterBuilt:
    path: Path
    doc_a: DocumentId
    doc_b: DocumentId
    doc_c: DocumentId
    group_visible: DocumentGroupId


def build_filter_world(tmp_path: Path) -> FilterBuilt:
    path = tmp_path / "a5_a6_filter.aspicio"
    docs: list[DocumentId] = []
    created = ProjectSession.create(path, project_name="Proyecto filtro", author_name="Investigadora")
    assert isinstance(created, SessionOpened)
    session = created.session
    try:
        for name in ("doc_a.txt", "doc_b.txt", "doc_c.txt"):
            source = tmp_path / name
            source.write_text(f"Texto de {name}.\n", encoding="utf-8")
            docs.append(commands.import_text_document(session, source).document_id)
        group = create_document_group(session, "Visibles")
        set_group_members(session, group, expected_members=(), members=[docs[0], docs[1]])
    finally:
        session.close()
    opened = ProjectSession.open(path)
    assert isinstance(opened, SessionOpened)
    opened.session.close()
    return FilterBuilt(path, docs[0], docs[1], docs[2], group)


def select_text(window: MainWindow, start: int, end: int) -> None:
    cursor = QTextCursor(window.text_view.document())
    cursor.setPosition(start)
    cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
    window.text_view.setTextCursor(cursor)


def select_first_document(window: MainWindow, wait: Wait) -> None:
    window.documents.setCurrentRow(0)
    wait(lambda: window.idle and window._binding is not None and window.document_quotations.count() == 2)


def select_code(window: MainWindow, code_id: CodeId, wait: Wait) -> None:
    assert window.codes.select_code(code_id)
    wait(lambda: window.idle and window.codes.current_code_id() == code_id and window._retrieval_display is not None)


# --- cancel flows: every deletion type leaves data untouched ----------------------------------------------------------


def test_cancel_flows_for_code_quotation_document_and_memo_leave_data_untouched(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build_world(tmp_path)
    window.resize(1280, 720)
    activate_window(window, qapp)
    open_project(window, prompts, qapp, wait, built.path)
    select_first_document(window, wait)
    select_code(window, built.code_root, wait)

    # Code cancel from the codes context menu action, focus restored to the tree.
    window.codes.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp, 2)
    prompts.deletion_confirmations.append(False)
    window.action_delete_code.trigger()
    wait(lambda: window.idle and len(prompts.deletion_confirmations_shown) == 1)
    settle(qapp, 2)
    assert window.codes.code_count() == 2
    assert query(built.path, "SELECT count(*) FROM code") == [(2,)]
    assert window.banner.text() == messages.DELETION_CANCELLED
    assert window.focusWidget() is window.codes
    code_title, code_text, code_accept = prompts.deletion_confirmations_shown[0]
    assert code_title == messages.DELETE_CODE.rstrip("\u2026")
    assert code_accept == messages.DELETE_CODE_ACCEPT
    assert "2 codificaciones" in code_text and "1 subc\u00f3digo directo" in code_text
    assert "1 v\u00ednculo de memo" in code_text and "copia de seguridad" in code_text

    # Quotation cancel restores focus to the document quotations list.
    window.document_quotations.setCurrentRow(0)
    window.document_quotations.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp, 2)
    prompts.deletion_confirmations.append(False)
    window.action_delete_quotation.trigger()
    wait(lambda: window.idle and len(prompts.deletion_confirmations_shown) == 2)
    settle(qapp, 2)
    assert window.document_quotations.count() == 2
    assert query(built.path, "SELECT count(*) FROM quotation") == [(3,)]
    assert window.focusWidget() is window.document_quotations
    quote_title, quote_text, quote_accept = prompts.deletion_confirmations_shown[1]
    assert quote_title == messages.DELETE_QUOTATION.rstrip("\u2026")
    assert quote_accept == messages.DELETE_QUOTATION_ACCEPT
    assert "2 codificaciones" in quote_text and "1 v\u00ednculo de memo" in quote_text
    assert "documento y sus bytes originales NO se eliminan" in quote_text

    # Document cancel restores focus to the documents navigator.
    window.documents.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp, 2)
    prompts.deletion_confirmations.append(False)
    window.action_delete_document.trigger()
    wait(lambda: window.idle and len(prompts.deletion_confirmations_shown) == 3)
    settle(qapp, 2)
    assert window.documents.count() == 2
    assert query(built.path, "SELECT count(*) FROM document") == [(2,)]
    assert window.focusWidget() is window.documents
    doc_title, doc_text, doc_accept = prompts.deletion_confirmations_shown[2]
    assert doc_title == messages.DELETE_DOCUMENT.rstrip("\u2026")
    assert doc_accept == messages.DELETE_DOCUMENT_ACCEPT
    for part in (
        "2 citas",
        "3 codificaciones",
        "1 revisi\u00f3n",
        "1 valor de atributo",
        "1 pertenencia a grupo",
        "3 v\u00ednculos de memo",
        "bytes originales",
        "NO se eliminan",
        "copia de seguridad",
    ):
        assert part in doc_text

    # Memo cancel from the menu action leaves the memo and its links untouched.
    window.show_memos_tab(focus_widget=True)
    wait(lambda: window.idle and window.memos_panel.memo_list.count() == 2)
    row = next(
        i
        for i in range(window.memos_panel.memo_list.count())
        if window.memos_panel.memo_list.item(i).data(Qt.ItemDataRole.UserRole) == built.memo_main
    )
    window.memos_panel.memo_list.setCurrentRow(row)
    wait(lambda: window.idle and window.memos_panel.mode == "loaded")
    prompts.memo_confirmations.append(False)
    window.action_delete_memo.trigger()
    settle(qapp, 3)
    assert query(built.path, "SELECT count(*) FROM memo") == [(2,)]
    assert len(prompts.memo_confirmations_shown) == 1
    assert "3 v\u00ednculos" in prompts.memo_confirmations_shown[0][1]
    assert window.memos_panel.memo_list.count() == 2


# --- confirmation, impact wording, successful deletion, refresh and focus fallback -----------------------------------


def test_code_deletion_success_refreshes_tree_quotes_memos_and_focus_fallback(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build_world(tmp_path)
    window.resize(1280, 720)
    activate_window(window, qapp)
    open_project(window, prompts, qapp, wait, built.path)
    select_first_document(window, wait)
    select_code(window, built.code_root, wait)
    window.codes.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp, 2)

    prompts.deletion_confirmations.append(True)
    window.action_delete_code.trigger()
    wait(
        lambda: (
            window.idle
            and window.codes.node(built.code_root) is None
            and window.banner.text().startswith("C\u00f3digo eliminado")
        )
    )
    settle(qapp, 3)
    assert window.codes.code_count() == 1
    assert window.codes.current_code_id() == built.code_child
    assert window.focusWidget() is window.codes
    assert window.banner.text() == messages.code_deleted_text(2, 1, 1)
    # The remaining child code was re-parented to the root; its own coding survives.
    child_node = window.codes.node(built.code_child)
    assert child_node is not None and child_node.parent_id is None
    wait(lambda: window.idle and len(window._quotations[built.q_a1].codings) == 1)
    assert [c.code_name for c in window._quotations[built.q_a1].codings] == ["Subtema"]
    assert window._quotations[built.q_a2].codings == ()
    assert query(built.path, "SELECT count(*) FROM code WHERE id = ?", (built.code_root,)) == [(0,)]
    assert query(built.path, "SELECT count(*) FROM coding WHERE code_id = ?", (built.code_root,)) == [(0,)]
    assert query(built.path, "SELECT count(*) FROM memo_link WHERE code_id = ?", (built.code_root,)) == [(0,)]
    assert query(built.path, "SELECT count(*) FROM quotation") == [(3,)]
    assert query(built.path, "SELECT count(*) FROM memo") == [(2,)]


def test_quotation_deletion_success_refreshes_document_and_retrieval_and_focus_fallback(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build_world(tmp_path)
    window.resize(1280, 720)
    activate_window(window, qapp)
    open_project(window, prompts, qapp, wait, built.path)
    select_first_document(window, wait)
    window.document_quotations.setCurrentRow(0)
    window.document_quotations.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp, 2)

    prompts.deletion_confirmations.append(True)
    window.action_delete_quotation.trigger()
    wait(
        lambda: (
            window.idle
            and window.document_quotations.count() == 1
            and window.banner.text().startswith("Cita eliminada")
        )
    )
    settle(qapp, 3)
    assert window.document_quotations.count() == 1
    assert built.q_a1 not in window._quotations
    assert window.document_quotations.currentRow() == 0
    assert window.focusWidget() is window.document_quotations
    assert window.banner.text() == messages.quotation_deleted_text(2, 1)
    assert window.text_view.toPlainText() == TEXT_A
    assert query(built.path, "SELECT count(*) FROM quotation") == [(2,)]
    assert query(built.path, "SELECT count(*) FROM coding") == [(1,)]
    assert query(built.path, "SELECT count(*) FROM memo_link WHERE quotation_id = ?", (built.q_a1,)) == [(0,)]
    assert query(built.path, "SELECT count(*) FROM source_revision") == [(2,)]
    assert query(built.path, "SELECT count(*) FROM memo") == [(2,)]

    # Delete another quotation from the coded-quotation retrieval tab: its list refreshes and focus stays usable.
    select_code(window, built.code_root, wait)
    window.show_retrieval_tab(focus_list=True)
    wait(lambda: window.idle and window.coded_quotations.count() == 1)
    window.coded_quotations.setCurrentRow(0)
    window.coded_quotations.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp, 2)
    prompts.deletion_confirmations.append(True)
    window.action_delete_quotation.trigger()
    wait(
        lambda: (
            window.idle and window.coded_quotations.count() == 0 and window.banner.text().startswith("Cita eliminada")
        )
    )
    settle(qapp, 3)
    assert window.is_retrieval_tab_active()
    assert window.focusWidget() is not None and window.focusWidget().isVisible()
    assert query(built.path, "SELECT count(*) FROM quotation") == [(1,)]
    assert query(built.path, "SELECT count(*) FROM coding") == [(0,)]


def test_document_deletion_success_refreshes_all_panels_and_focus_fallback(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build_world(tmp_path)
    window.resize(1280, 720)
    activate_window(window, qapp)
    open_project(window, prompts, qapp, wait, built.path)
    select_first_document(window, wait)
    select_code(window, built.code_root, wait)
    window.documents.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp, 2)

    prompts.deletion_confirmations.append(True)
    window.action_delete_document.trigger()
    wait(
        lambda: window.idle and window.documents.count() == 1 and window.banner.text().startswith("Documento eliminado")
    )
    settle(qapp, 3)
    assert window.documents.count() == 1
    assert window.documents.item(0).data(Qt.ItemDataRole.UserRole) == built.doc_b
    assert window.focusWidget() is window.documents
    assert window.banner.text() == messages.document_deleted_text(messages.DocumentDeletionCounts(2, 3, 3, 1, 1, 1))
    wait(lambda: window.idle and window._binding is not None and window._binding.document_id == built.doc_b)
    assert window.document_quotations.count() == 1
    assert window.text_view.toPlainText() == TEXT_B
    assert window.codes.code_count() == 2
    assert window.groups.count() == 2
    assert window.group_members.count() == 0
    assert window.attributes.rowCount() == 1
    assert query(built.path, "SELECT count(*) FROM document") == [(1,)]
    assert query(built.path, "SELECT count(*) FROM source_revision") == [(1,)]
    assert query(built.path, "SELECT count(*) FROM quotation") == [(1,)]
    assert query(built.path, "SELECT count(*) FROM coding") == [(0,)]
    assert query(built.path, "SELECT count(*) FROM memo") == [(2,)]
    assert query(built.path, "SELECT count(*) FROM memo_link") == [(1,)]
    assert query(built.path, "SELECT count(*) FROM document_group_member") == [(1,)]
    assert query(built.path, "SELECT count(*) FROM document_attribute_value") == [(0,)]


def test_unfiltered_search_refreshes_after_document_deletion(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build_world(tmp_path)
    window.resize(1280, 720)
    activate_window(window, qapp)
    open_project(window, prompts, qapp, wait, built.path)
    window.show_search_tab(focus_query=True)
    window.search_panel.query_edit.setText("Documento")
    window.search_panel.search_button.click()
    wait(lambda: window.idle and window.search_panel.results_table.rowCount() == 2)
    assert window._search_criteria.is_empty
    assert {hit.document_id for hit in window._search_loaded_hits} == {built.doc_a, built.doc_b}
    assert window._search_shown is not None and window._exportable_search() is not None

    select_first_document(window, wait)
    window.documents.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp, 2)
    prompts.deletion_confirmations.append(True)
    window.action_delete_document.trigger()
    wait(
        lambda: (
            window.idle
            and window.documents.count() == 1
            and window.search_panel.results_table.rowCount() == 1
            and window.banner.text().startswith("Documento eliminado")
        )
    )
    settle(qapp, 3)
    assert [hit.document_id for hit in window._search_loaded_hits] == [built.doc_b]
    selected_hit = window.search_panel.selected_hit()
    assert selected_hit is not None and selected_hit.document_id == built.doc_b
    assert window._search_criteria.is_empty
    assert window._search_shown is not None
    assert window._exportable_search() is not None


def test_code_deletion_refreshes_active_comparison_once_without_transient_query(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build_world(tmp_path)
    window.resize(1280, 720)
    activate_window(window, qapp)
    open_project(window, prompts, qapp, wait, built.path)
    query = ComparativeQuery(built.code_child, False, GroupComparison((built.group_norte, built.group_sur)))
    prompts.comparison_choices.append(query)
    window.action_configure_comparison.trigger()
    wait(lambda: window.idle and window._comparison_query == query and window._comparison_result is not None)

    select_first_document(window, wait)
    select_code(window, built.code_root, wait)
    window.codes.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp, 2)
    log_mark = len(window.request_log)
    prompts.deletion_confirmations.append(True)
    window.action_delete_code.trigger()
    wait(lambda: window.idle and window.codes.node(built.code_root) is None)
    settle(qapp, 3)
    comparison_request_ids = {
        entry[0] for entry in window.request_log[log_mark:] if entry[1] == "LoadComparativeRetrieval"
    }
    assert len(comparison_request_ids) == 1
    assert window._comparison_query == query
    assert window._comparison_result is not None


def test_document_deletion_under_active_filter_prefers_a_visible_neighbor(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build_filter_world(tmp_path)
    window.resize(1280, 720)
    activate_window(window, qapp)
    open_project(window, prompts, qapp, wait, built.path, document_count=3)
    prompts.filter_choices.append(DocumentFilter(frozenset({built.group_visible})))
    window.action_filter_documents.trigger()
    wait(lambda: window.idle and window._filter_state == "ready")
    row_a = next(
        r
        for r in range(window.documents.count())
        if window.documents.item(r).data(Qt.ItemDataRole.UserRole) == built.doc_a
    )
    row_b = next(
        r
        for r in range(window.documents.count())
        if window.documents.item(r).data(Qt.ItemDataRole.UserRole) == built.doc_b
    )
    row_c = next(
        r
        for r in range(window.documents.count())
        if window.documents.item(r).data(Qt.ItemDataRole.UserRole) == built.doc_c
    )
    assert not window.documents.isRowHidden(row_a) and not window.documents.isRowHidden(row_b)
    assert window.documents.isRowHidden(row_c)

    window.documents.setCurrentRow(row_b)
    wait(lambda: window.idle and window._binding is not None and window._binding.document_id == built.doc_b)
    window.documents.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp, 2)
    prompts.deletion_confirmations.append(True)
    window.action_delete_document.trigger()
    wait(
        lambda: (
            window.idle
            and window.documents.count() == 2
            and window._binding is not None
            and window._binding.document_id == built.doc_a
        )
    )
    settle(qapp, 3)
    current = window.documents.currentItem()
    assert current is not None and current.data(Qt.ItemDataRole.UserRole) == built.doc_a
    assert not window.documents.isRowHidden(window.documents.currentRow())
    assert window.focusWidget() is window.documents


def test_memo_deletion_success_preserves_targets_and_focus_fallback(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build_world(tmp_path)
    window.resize(1280, 720)
    activate_window(window, qapp)
    open_project(window, prompts, qapp, wait, built.path)
    window.show_memos_tab(focus_widget=True)
    wait(lambda: window.idle and window.memos_panel.memo_list.count() == 2)
    row = next(
        i
        for i in range(window.memos_panel.memo_list.count())
        if window.memos_panel.memo_list.item(i).data(Qt.ItemDataRole.UserRole) == built.memo_main
    )
    window.memos_panel.memo_list.setCurrentRow(row)
    wait(lambda: window.idle and window.memos_panel.mode == "loaded")
    window.memos_panel.delete_button.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp, 2)
    prompts.memo_confirmations.append(True)
    window.action_delete_memo.trigger()
    wait(lambda: window.idle and window.memos_panel.memo_list.count() == 1)
    settle(qapp, 3)
    assert window.memos_panel.memo_list.count() == 1
    assert window.memos_panel.loaded_detail is None
    assert window.focusWidget() is window.memos_panel.memo_list
    assert query(built.path, "SELECT count(*) FROM memo WHERE id = ?", (built.memo_main,)) == [(0,)]
    assert query(built.path, "SELECT count(*) FROM document") == [(2,)]
    assert query(built.path, "SELECT count(*) FROM quotation") == [(3,)]
    assert query(built.path, "SELECT count(*) FROM code") == [(2,)]


# --- Ctrl+K and Ctrl+Q: documented workflows, shortcut scoping, no global conflict -----------------------------------


def test_ctrl_k_and_ctrl_q_shortcuts_are_widget_scoped_and_preserve_global_shortcuts(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build_world(tmp_path)
    window.resize(1280, 720)
    activate_window(window, qapp)

    # Existing global shortcuts remain exactly the four A9/A10/A11 window-level shortcuts.
    global_shortcuts = sorted(
        seq.toString() for action in window.actions() for seq in action.shortcuts() if seq.toString()
    )
    assert global_shortcuts == ["Ctrl+F", "Ctrl+M", "Ctrl+Shift+F", "Ctrl+Shift+R"]
    assert window._shortcut_code_picker.key().toString() == "Ctrl+K"
    assert window._shortcut_create_quotation.key().toString() == "Ctrl+Q"
    for shortcut in (window._shortcut_code_picker, window._shortcut_create_quotation):
        assert shortcut.context() == Qt.ShortcutContext.WidgetWithChildrenShortcut
        assert shortcut.parent() is window.text_view
        assert shortcut.key().toString() not in global_shortcuts

    # Geometry, menus, context menus and top-level count remain intact.
    assert len(window.menuBar().actions()) == 6
    central = window.centralWidget()
    assert central is not None and len(central.findChildren(QSplitter)) == 2
    assert len(window.findChildren(QToolBar)) == 4
    hint = window.minimumSizeHint()
    if NATIVE:
        assert hint.width() <= 479 and hint.height() <= 545
    else:
        assert hint.height() <= 572
    assert window.action_delete_code in window.menu_codes.actions()
    assert window.action_delete_code in window.codes.actions()
    assert window.action_delete_quotation in window.menu_quotations.actions()
    assert window.action_delete_quotation in window.document_quotations.actions()
    assert window.action_delete_quotation in window.coded_quotations.actions()
    assert window.action_delete_document in window.menu_file.actions()
    assert window.action_delete_document in window.documents.actions()
    assert window.action_delete_memo in window.menu_analysis.actions()
    assert window.action_delete_memo in window.memos_menu.actions()

    open_project(window, prompts, qapp, wait, built.path)
    select_first_document(window, wait)

    # Ctrl+Q creates a quotation from the document selection only while the text view is focused.
    select_text(window, 0, 5)
    window.documents.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp, 2)
    requests_before = len(window.request_log)
    QTest.keyClick(window.documents, Qt.Key.Key_Q, Qt.KeyboardModifier.ControlModifier)
    settle(qapp, 3)
    assert len(window.request_log) == requests_before
    assert window.document_quotations.count() == 2

    window.text_view.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp, 2)
    QTest.keyClick(window.text_view, Qt.Key.Key_Q, Qt.KeyboardModifier.ControlModifier)
    wait(lambda: window.idle and window.document_quotations.count() == 3)
    assert window.banner.text() == messages.QUOTATION_SAVED

    # Ctrl+K is also scoped: with focus in the documents list it neither opens the picker nor submits requests.
    select_text(window, 20, 25)
    window.documents.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp, 2)
    requests_before = len(window.request_log)
    QTest.keyClick(window.documents, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier)
    settle(qapp, 3)
    assert len(window.request_log) == requests_before
    assert prompts.code_picker_offered == []

    # Ctrl+K in the text view opens the type-ahead picker and applies the chosen existing code to a new quotation.
    window.text_view.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp, 2)
    prompts.code_picks.append(ExistingCodePick(built.code_root))
    QTest.keyClick(window.text_view, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier)
    wait(lambda: window.idle and len(prompts.code_picker_offered) == 1 and window.document_quotations.count() == 4)
    assert prompts.code_picker_offered[0][1] == ()
    assert window.banner.text() == messages.QUOTATION_SAVED_AND_CODED
    offered_nodes = prompts.code_picker_offered[0][0]
    assert all(isinstance(node, CodeNode) for node in offered_nodes)
    assert {node.code_id for node in offered_nodes} == {built.code_root, built.code_child}
    # Recently applied codes come first in the next picker opening.
    select_text(window, 0, 4)
    window.text_view.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp, 2)
    prompts.code_picks.append(NewCodePick("Nuevo codigo"))
    QTest.keyClick(window.text_view, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier)
    wait(lambda: window.idle and len(prompts.code_picker_offered) == 2 and window.document_quotations.count() == 5)
    assert prompts.code_picker_offered[1][1] == (built.code_root,)
    assert window.banner.text() == messages.QUOTATION_SAVED_AND_CODED
    assert any(node.name == "Nuevo codigo" for node in window._code_nodes_snapshot())


def test_whitespace_only_code_picker_input_never_creates_a_quotation(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build_world(tmp_path)
    window.resize(1280, 720)
    activate_window(window, qapp)
    open_project(window, prompts, qapp, wait, built.path)
    select_first_document(window, wait)
    select_text(window, 0, 6)
    window.text_view.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp, 2)
    requests_before = len(window.request_log)
    prompts.code_picks.append(NewCodePick(" \t "))
    QTest.keyClick(window.text_view, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier)
    wait(lambda: len(prompts.code_picker_offered) == 1)
    settle(qapp, 3)
    assert len(window.request_log) == requests_before
    assert window.document_quotations.count() == 2
    assert window.banner.text() == messages.CODE_PICKER_WHITESPACE_NAME


def test_code_picker_dialog_type_ahead_orders_recent_and_offers_new_name(qapp: QApplication) -> None:
    nodes = (
        CodeNode(CodeId("11111111-1111-4111-8111-111111111111"), None, "Alfa", None, True, 0),
        CodeNode(CodeId("22222222-2222-4222-8222-222222222222"), None, "Beta", "#112233", True, 0),
        CodeNode(CodeId("33333333-3333-4333-8333-333333333333"), None, "Categoria", None, False, 0),
    )
    dialog = CodePickerDialog(None, nodes, (CodeId("22222222-2222-4222-8222-222222222222"),))
    assert dialog.code_list.count() == 2
    assert dialog.code_list.item(0).text().endswith(messages.CODE_PICKER_RECENT_SUFFIX)
    assert "Beta" in dialog.code_list.item(0).text()
    # Typing filters existing codable codes; Enter accepts the selected existing code.
    dialog.search_edit.setText("Alf")
    assert dialog.code_list.count() == 2  # Alfa plus the offer to create a new name
    assert "Alfa" in dialog.code_list.item(0).text()
    QTest.keyClick(dialog.search_edit, Qt.Key.Key_Return)
    settle(qapp, 2)
    assert dialog.pick() == ExistingCodePick(CodeId("11111111-1111-4111-8111-111111111111"))

    dialog2 = CodePickerDialog(None, nodes, ())
    dialog2.search_edit.setText("Nuevo tema")
    assert dialog2.code_list.count() == 1
    assert messages.code_picker_new_label("Nuevo tema") == dialog2.code_list.item(0).text()
    QTest.keyClick(dialog2.search_edit, Qt.Key.Key_Return)
    settle(qapp, 2)
    assert dialog2.pick() == NewCodePick("Nuevo tema")

    dialog3 = CodePickerDialog(None, nodes, ())
    dialog3.search_edit.setText("")
    assert dialog3.code_list.count() == 2  # non-codable categories are not offered
    dialog3.reject()
    assert dialog3.pick() is None

    # Whitespace-only input neither offers nor accepts a new code.
    dialog4 = CodePickerDialog(None, nodes, ())
    dialog4.search_edit.setText("   \t ")
    assert dialog4.code_list.count() == 2
    assert all(isinstance(dialog4.code_list.item(i).data(PICK_ROLE), ExistingCodePick) for i in range(2))
    dialog4.code_list.clear()
    stale_item = QListWidgetItem(messages.code_picker_new_label("   "))
    stale_item.setData(PICK_ROLE, NewCodePick("   "))
    dialog4.code_list.addItem(stale_item)
    dialog4.code_list.setCurrentRow(0)
    QTest.keyClick(dialog4.search_edit, Qt.Key.Key_Return)
    settle(qapp, 2)
    assert dialog4.pick() is None
    assert dialog4.validation_label.text() == messages.CODE_PICKER_WHITESPACE_NAME
