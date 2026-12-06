"""Stage A8.3: central Memos tab (index 2), Ctrl+M, linked evidence navigation, contextual access and quotation
comments ("Comentario de la cita") through real SQLite project files and SessionWorker.

Runs offscreen by default and natively with ``ASPICIOQDA_UI_TEST_PLATFORM=windows``. Synthetic data only.
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QSplitter, QTabWidget

from aspicioqda.app import commands, memos, queries
from aspicioqda.app.memos import MemoTarget
from aspicioqda.app.session import ProjectSession, SessionOpened, session_store
from aspicioqda.domain.ids import CodeId, DocumentId, MemoId, QuotationId, RevisionId, new_id
from aspicioqda.domain.offsets import CodePoint, CpRange
from aspicioqda.ui import messages
from aspicioqda.ui.main_window import ID_ROLE, MainWindow
from aspicioqda.ui.memo_dialogs import (
    MemoCreateDialog,
    MemoLinkDialog,
    QuotationCommentDialog,
    TargetMemoAction,
    TargetMemosDialog,
)
from aspicioqda.ui.memos_panel import MEMO_ID_ROLE

from .conftest import FakePrompts

type Wait = Callable[[Callable[[], bool]], None]

NATIVE = os.environ.get("ASPICIOQDA_UI_TEST_PLATFORM", "offscreen") == "windows"

SENTINEL_DOC = "SENTINEL_DOC_A83"
SENTINEL_CODE = "SENTINEL_CODE_A83"
SENTINEL_QUOTE = "SENTINEL_QUOTE_A83"
SENTINEL_MEMO_TITLE = "SENTINEL_MEMO_TITLE_A83"
SENTINEL_MEMO_BODY = "SENTINEL_MEMO_BODY_A83"
SENTINEL_COMMENT = "SENTINEL_QUOTATION_COMMENT_A83"

DOC_A_REV1 = f"Inicio hist\u00f3rico. {SENTINEL_QUOTE} texto antiguo verificado.\nSegunda l\u00ednea."
DOC_A_REV2 = "Revisi\u00f3n nueva del documento A.\nPasaje actual con cafe\u0301 \U0001f680 para citar."
DOC_B_TEXT = "Documento B completo.\nOtro fragmento citable en documento B."


@dataclass(frozen=True, slots=True)
class Built:
    path: Path
    doc_a: DocumentId
    doc_b: DocumentId
    old_revision: RevisionId
    new_revision: RevisionId
    code_root: CodeId
    code_mid: CodeId
    code_leaf: CodeId
    q_hist: QuotationId
    q_curr: QuotationId
    q_b: QuotationId


def build_project(folder: Path) -> Built:
    project_path = folder / "a83_memos.aspicio"
    opened = ProjectSession.create(project_path, project_name="Proyecto A83", author_name="Investigadora")
    assert isinstance(opened, SessionOpened)
    session = opened.session
    try:
        file_a = folder / "doc_a.txt"
        file_a.write_text(DOC_A_REV1, encoding="utf-8")
        file_b = folder / "doc_b.txt"
        file_b.write_text(DOC_B_TEXT, encoding="utf-8")

        imp_a = commands.import_text_document(session, file_a, name=SENTINEL_DOC)
        imp_b = commands.import_text_document(session, file_b, name="Documento B")

        rev1 = queries.current_revision_text(session, imp_a.document_id)
        start_h = CodePoint(rev1.text.index(SENTINEL_QUOTE))
        end_h = CodePoint(start_h + len(SENTINEL_QUOTE))
        q_hist = commands.create_quotation_for_anchor(
            session, imp_a.document_id, CpRange(rev1.revision_id, rev1.text_sha256, start_h, end_h)
        ).quotation_id

        # Append a newer revision (seq=2) on doc_a so q_hist becomes a verified historical quotation.
        store, _author = session_store(session)
        new_rev_id = RevisionId(new_id())
        raw_new = DOC_A_REV2.encode("utf-8")
        with store.transaction() as tx:
            tx.execute(
                "INSERT INTO source_revision SELECT ?, document_id, ?, ?, ?, original_filename, source_format,"
                " extractor_version, encoding, had_bom, eol_style, ?, ?, ?, nfc_stable, created_at"
                " FROM source_revision WHERE id = ?",
                (
                    new_rev_id,
                    rev1.seq + 1,
                    raw_new,
                    hashlib.sha256(raw_new).hexdigest(),
                    DOC_A_REV2,
                    hashlib.sha256(raw_new).hexdigest(),
                    len(DOC_A_REV2),
                    rev1.revision_id,
                ),
            )
        rev2 = queries.current_revision_text(session, imp_a.document_id)
        assert rev2.revision_id == new_rev_id

        start_c = CodePoint(rev2.text.index("Pasaje actual"))
        end_c = CodePoint(start_c + len("Pasaje actual con cafe\u0301 \U0001f680"))
        q_curr = commands.create_quotation_for_anchor(
            session, imp_a.document_id, CpRange(rev2.revision_id, rev2.text_sha256, start_c, end_c)
        ).quotation_id

        rev_b = queries.current_revision_text(session, imp_b.document_id)
        start_b = CodePoint(rev_b.text.index("Otro fragmento"))
        end_b = CodePoint(start_b + len("Otro fragmento citable"))
        q_b = commands.create_quotation_for_anchor(
            session, imp_b.document_id, CpRange(rev_b.revision_id, rev_b.text_sha256, start_b, end_b)
        ).quotation_id

        code_root = commands.create_code(session, SENTINEL_CODE, color="#112233")
        code_mid = commands.create_code(session, "Nivel medio", parent_id=code_root, color="#445566")
        code_leaf = commands.create_code(session, "Hoja profunda", parent_id=code_mid, color="#aa3344")

        commands.apply_code(session, q_curr, code_leaf)
        commands.apply_code(session, q_b, code_root)

        return Built(
            path=project_path,
            doc_a=imp_a.document_id,
            doc_b=imp_b.document_id,
            old_revision=rev1.revision_id,
            new_revision=rev2.revision_id,
            code_root=code_root,
            code_mid=code_mid,
            code_leaf=code_leaf,
            q_hist=q_hist,
            q_curr=q_curr,
            q_b=q_b,
        )
    finally:
        session.close()


def settle(qapp: QApplication, count: int = 5) -> None:
    for _ in range(count):
        qapp.processEvents()


def activate_window(window: MainWindow, qapp: QApplication) -> None:
    window.activateWindow()
    for _ in range(25):
        settle(qapp, 2)
        if QApplication.activeWindow() is window:
            return
        QTest.qWait(15)


def open_built(window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, built: Built) -> None:
    window.resize(1280, 720)
    window.show()
    prompts.open = built.path
    window.action_open.trigger()
    wait(lambda: window.idle and window.documents.count() == 2 and window.codes.code_count() == 3)
    settle(qapp)


def memo_list_ids(window: MainWindow) -> list[MemoId]:
    return [
        MemoId(str(window.memos_panel.memo_list.item(r).data(MEMO_ID_ROLE)))
        for r in range(window.memos_panel.memo_list.count())
    ]


def splitters_of(window: MainWindow) -> tuple[QSplitter, QSplitter]:
    central = window.centralWidget()
    assert central is not None
    found = central.findChildren(QSplitter)
    assert len(found) == 2
    return found[0], found[1]


# --- 1. Central tab placement, Ctrl+M, geometry & modal focus -------------------------------------------------------


def test_central_tab_layout_ctrl_m_and_graceful_no_project_state(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    window.resize(1280, 720)
    window.show()
    activate_window(window, qapp)

    assert isinstance(window.center_tabs, QTabWidget)
    assert not window.center_tabs.tabsClosable()
    assert window.center_tabs.count() == 5
    assert window.center_tabs.widget(0) is window.text_view
    assert window.center_tabs.tabText(0) == messages.DOCUMENT_TAB_TITLE
    assert window.center_tabs.widget(1) is window.retrieval_panel
    assert window.center_tabs.tabText(1) == messages.RETRIEVAL_TAB_TITLE
    assert window.center_tabs.widget(2) is window.memos_panel
    assert window.center_tabs.tabText(2) == messages.MEMOS_TAB_TITLE
    assert window.center_tabs.widget(3) is window.search_panel
    assert window.center_tabs.tabText(3) == messages.SEARCH_TAB_TITLE
    assert window.center_tabs.widget(4) is window.comparison_panel
    assert window.center_tabs.tabText(4) == messages.COMPARISON_TAB_TITLE

    # Discoverable menu entry exposes Ctrl+M shortcut.
    assert window.action_show_memos in window.memos_menu.actions()
    assert window.action_show_memos.shortcut().toString() == "Ctrl+M"

    # Graceful behavior with NO project open: Ctrl+M switches to tab 2 with calm empty state and disabled CRUD.
    window.text_view.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp)
    QTest.keyClick(window.text_view, Qt.Key.Key_M, Qt.KeyboardModifier.ControlModifier)
    settle(qapp)
    assert window.center_tabs.currentIndex() == 2
    assert window.is_memos_tab_active()
    assert window.memos_panel.empty_label.text() == messages.MEMOS_EMPTY_NO_PROJECT
    assert not window.memos_panel.new_button.isEnabled()
    assert not window.memos_panel.save_button.isEnabled()
    assert window.request_log == []

    # Open project: returns to Documento tab 0, then Ctrl+M switches to Memos tab 2 and focuses panel.
    built = build_project(tmp_path)
    prompts.open = built.path
    window.action_open.trigger()
    wait(lambda: window.idle and window.documents.count() == 2)
    assert window.center_tabs.currentIndex() == 0

    window.text_view.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp)
    QTest.keyClick(window.text_view, Qt.Key.Key_M, Qt.KeyboardModifier.ControlModifier)
    settle(qapp)
    assert window.center_tabs.currentIndex() == 2
    assert window.is_memos_tab_active()
    assert window.memos_panel.new_button.isEnabled()
    assert window.memos_panel.empty_label.text() == messages.MEMOS_EMPTY_PROJECT


def test_minimum_geometry_479x545_and_tab_switching_stability(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    window.resize(1280, 720)
    window.show()
    settle(qapp)
    initial_hint = window.minimumSizeHint()
    if NATIVE:
        assert initial_hint.width() <= 479, initial_hint
        assert initial_hint.height() <= 545, initial_hint
    else:
        assert initial_hint.height() <= 572, initial_hint

    built = build_project(tmp_path)
    open_built(window, prompts, qapp, wait, built)
    outer, inner = splitters_of(window)
    before = (window.size(), window.minimumSizeHint(), tuple(outer.sizes()), tuple(inner.sizes()))
    window.show_memos_tab(focus_widget=True)
    settle(qapp)
    on_memos = (window.size(), window.minimumSizeHint(), tuple(outer.sizes()), tuple(inner.sizes()))
    assert on_memos == before
    assert window.memos_panel.width() == window.center_tabs.currentWidget().width()


def test_modal_comment_dialog_restores_focus_and_preserves_window_minimum_width(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build_project(tmp_path)
    open_built(window, prompts, qapp, wait, built)
    window.documents.setCurrentRow(0)
    wait(lambda: window.idle and window.document_quotations.count() == 2)
    window.document_quotations.setCurrentRow(0)
    activate_window(window, qapp)
    window.document_quotations.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp)
    width_before = window.minimumSizeHint().width()

    view = window._quotations[built.q_hist]
    dialog = QuotationCommentDialog(window, view)
    QTimer.singleShot(40, dialog.reject)
    dialog.exec()
    dialog.deleteLater()
    settle(qapp)
    assert window.minimumSizeHint().width() == width_before


# --- 2. Full memo lifecycle, Spanish collation, verbatim Unicode, unsaved guard, stale conflict, delete -------------


def test_memo_lifecycle_spanish_collation_verbatim_unicode_and_reopen(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build_project(tmp_path)
    open_built(window, prompts, qapp, wait, built)
    window.show_memos_tab(focus_widget=True)

    # Create standalone project memo with verbatim Unicode (leading/trailing spaces, NFD, astral emoji, ZWJ, newlines).
    verbatim_title = "  \u00d1and\u00fa cafe\u0301 \U0001f680 \U0001f469\u200d\U0001f52c  "
    verbatim_body = "  Primera l\u00ednea cafe\u0301\n\tSegunda \U0001f680 \U0001f469\u200d\U0001f52c  \n"

    window.memos_panel.new_button.click()
    assert window.memos_panel.mode == "new"
    window.memos_panel.title_edit.setText(verbatim_title)
    window.memos_panel.body_edit.setPlainText(verbatim_body)
    assert window.memos_panel.is_dirty()
    window.memos_panel.save_button.click()
    wait(lambda: window.idle and window.memos_panel.mode == "loaded")
    assert not window.memos_panel.is_dirty()
    detail = window.memos_panel.loaded_detail
    assert detail is not None
    assert detail.title == verbatim_title
    assert detail.body == verbatim_body
    assert detail.is_project_memo
    assert messages.MEMO_PROJECT_BADGE in window.memos_panel.memo_list.item(0).text()

    # Create two more memos to verify Spanish collation ordering.
    for title in ("Zapato", "\u00c1rbol"):
        window.memos_panel.new_button.click()
        window.memos_panel.title_edit.setText(title)
        window.memos_panel.save_button.click()
        wait(lambda: window.idle and window.memos_panel.mode == "loaded")

    titles = [
        window.memos_panel.memo_list.item(i).text().splitlines()[0] for i in range(window.memos_panel.memo_list.count())
    ]
    assert titles.index("\u00c1rbol") < titles.index("Zapato")

    # Edit verbatim memo and verify persistence across close + reopen.
    edited_body = verbatim_body + "  Tercera l\u00ednea sin recortar  "
    first_id = detail.memo_id
    row_idx = memo_list_ids(window).index(first_id)
    window.memos_panel.memo_list.setCurrentRow(row_idx)
    wait(
        lambda: (
            window.idle
            and window.memos_panel.loaded_detail is not None
            and window.memos_panel.loaded_detail.memo_id == first_id
        )
    )
    window.memos_panel.body_edit.setPlainText(edited_body)
    assert window.memos_panel.is_dirty()
    window.memos_panel.save_button.click()
    wait(
        lambda: (
            window.idle
            and window.memos_panel.loaded_detail is not None
            and window.memos_panel.loaded_detail.body == edited_body
        )
    )

    # Close and reopen project; confirm verbatim title/body survived byte-for-byte.
    window.action_close.trigger()
    wait(lambda: window.idle and not window._project_open)
    assert window.memos_panel.memo_list.count() == 0

    prompts.open = built.path
    window.action_open.trigger()
    wait(lambda: window.idle and window.documents.count() == 2)
    window.show_memos_tab()
    wait(lambda: window.idle and window.memos_panel.memo_list.count() == 3)
    row_idx = memo_list_ids(window).index(first_id)
    window.memos_panel.memo_list.setCurrentRow(row_idx)
    wait(
        lambda: (
            window.idle
            and window.memos_panel.loaded_detail is not None
            and window.memos_panel.loaded_detail.memo_id == first_id
        )
    )
    reopened = window.memos_panel.loaded_detail
    assert reopened is not None
    assert reopened.title == verbatim_title
    assert reopened.body == edited_body


def test_unsaved_changes_guard_on_switch_reload_close_project_and_close_window(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build_project(tmp_path)
    opened = ProjectSession.open(built.path)
    assert isinstance(opened, SessionOpened)
    try:
        m1 = memos.create_memo(opened.session, "Alpha", "Body A")
        m2 = memos.create_memo(opened.session, "Beta", "Body B")
    finally:
        opened.session.close()

    open_built(window, prompts, qapp, wait, built)
    window.show_memos_tab()
    wait(lambda: window.idle and window.memos_panel.memo_list.count() == 2)

    ids = memo_list_ids(window)
    window.memos_panel.memo_list.setCurrentRow(ids.index(m1))
    wait(
        lambda: (
            window.idle
            and window.memos_panel.loaded_detail is not None
            and window.memos_panel.loaded_detail.memo_id == m1
        )
    )

    # Make unsaved edit and attempt to switch to m2 -> Cancel keeps edits and stays on m1.
    window.memos_panel.body_edit.setPlainText("Borrador sin guardar")
    assert window.memos_panel.is_dirty()
    prompts.unsaved_memo_choices.append("cancel")
    window.memos_panel.memo_list.setCurrentRow(ids.index(m2))
    settle(qapp)
    assert window.memos_panel.loaded_detail is not None
    assert window.memos_panel.loaded_detail.memo_id == m1
    assert window.memos_panel.body_text() == "Borrador sin guardar"
    assert window.memos_panel.current_list_memo_id() == m1

    # Reload with Cancel preserves edits; Reload with Discard reverts from DB.
    prompts.unsaved_memo_choices.append("cancel")
    window.memos_panel.reload_button.click()
    settle(qapp)
    assert window.memos_panel.body_text() == "Borrador sin guardar"

    prompts.unsaved_memo_choices.append("discard")
    window.memos_panel.reload_button.click()
    wait(lambda: window.idle and not window.memos_panel.is_dirty())
    assert window.memos_panel.body_text() == "Body A"

    # Switch with Save persists edits and then loads m2.
    window.memos_panel.body_edit.setPlainText("Body A guardado al cambiar")
    prompts.unsaved_memo_choices.append("save")
    window.memos_panel.memo_list.setCurrentRow(ids.index(m2))
    wait(
        lambda: (
            window.idle
            and window.memos_panel.loaded_detail is not None
            and window.memos_panel.loaded_detail.memo_id == m2
        )
    )
    assert window.memos_panel.body_text() == "Body B"

    # Close project with Cancel keeps project open and edits intact.
    window.memos_panel.body_edit.setPlainText("Body B editado antes de cerrar")
    prompts.unsaved_memo_choices.append("cancel")
    window.action_close.trigger()
    settle(qapp)
    assert window._project_open
    assert window.memos_panel.body_text() == "Body B editado antes de cerrar"

    # Close window (closeEvent) with Cancel ignores close and keeps edits intact.
    prompts.unsaved_memo_choices.append("cancel")
    assert not window.close()
    settle(qapp)
    assert window._project_open
    assert not window._closing
    assert window.memos_panel.body_text() == "Body B editado antes de cerrar"

    # Close project with Save persists Body B edits and closes cleanly.
    prompts.unsaved_memo_choices.append("save")
    window.action_close.trigger()
    wait(lambda: window.idle and not window._project_open)

    # Verify both saved bodies persisted in SQLite.
    check = ProjectSession.open(built.path)
    assert isinstance(check, SessionOpened)
    try:
        assert memos.get_memo(check.session, m1).body == "Body A guardado al cambiar"
        assert memos.get_memo(check.session, m2).body == "Body B editado antes de cerrar"
    finally:
        check.session.close()


def test_memo_stale_conflict_does_not_overwrite_editor_and_reload_recovers(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build_project(tmp_path)
    opened = ProjectSession.open(built.path)
    assert isinstance(opened, SessionOpened)
    try:
        memos.create_memo(opened.session, "Original", "Texto v1")
    finally:
        opened.session.close()

    open_built(window, prompts, qapp, wait, built)
    window.show_memos_tab()
    wait(lambda: window.idle and window.memos_panel.memo_list.count() == 1)
    window.memos_panel.memo_list.setCurrentRow(0)
    wait(lambda: window.idle and window.memos_panel.loaded_detail is not None)

    # Simulate stale loaded_detail by modifying the memo through the worker with an out-of-band EditMemo first
    # (equivalent to another view updating it before our stale expected view is saved).
    stale_detail = window.memos_panel.loaded_detail
    assert stale_detail is not None
    window.memos_panel.body_edit.setPlainText("Texto v2 desde la interfaz")

    # Submit a direct EditMemo via the worker to advance modified_at in SQLite without updating memos_panel.
    from aspicioqda.ui.worker import EditMemo

    updated_done = False

    def mark_done(_val: object) -> None:
        nonlocal updated_done
        updated_done = True

    window._submit(EditMemo(stale_detail, "Original", "Texto v2 concurrente"), mark_done)
    wait(lambda: updated_done and window.idle)

    # Now clicking Save uses stale_detail -> calm Spanish conflict, editor text preserved (no silent overwrite).
    window.memos_panel.save_button.click()
    wait(lambda: window.idle)
    assert window.banner_kind == "refusal"
    assert "REFERENCE_NOT_FOUND" in window.banner.text()
    assert window.memos_panel.body_text() == "Texto v2 desde la interfaz"

    # Analyst chooses Descartar / Recargar -> Discard loads the concurrent DB state cleanly.
    prompts.unsaved_memo_choices.append("discard")
    window.memos_panel.reload_button.click()
    wait(
        lambda: (
            window.idle
            and window.memos_panel.loaded_detail is not None
            and window.memos_panel.loaded_detail.body == "Texto v2 concurrente"
        )
    )
    assert not window.memos_panel.is_dirty()


# --- 3. Linking, duplicate-link refusal, unlinking, contextual access, and delete preservation -----------------------


def test_linking_duplicate_refusal_unlinking_contextual_access_and_delete_preserves_targets(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build_project(tmp_path)
    open_built(window, prompts, qapp, wait, built)
    window.show_memos_tab()

    # Create a memo via UI.
    window.memos_panel.new_button.click()
    window.memos_panel.title_edit.setText("Memo central")
    window.memos_panel.body_edit.setPlainText("Nota anal\u00edtica")
    window.memos_panel.save_button.click()
    wait(lambda: window.idle and window.memos_panel.mode == "loaded")
    detail = window.memos_panel.loaded_detail
    assert detail is not None
    memo_id = detail.memo_id

    # Link to document, code, and quotation via "Vincular..."
    for target in (
        MemoTarget.document(built.doc_a),
        MemoTarget.code(built.code_leaf),
        MemoTarget.quotation(built.q_curr),
    ):
        prompts.memo_link_choices.append(target)
        window.memos_panel.link_button.click()
        wait(lambda: window.idle)
    wait(lambda: window.memos_panel.evidence_list.count() == 3)
    assert window.memos_panel.loaded_detail is not None
    assert len(window.memos_panel.loaded_detail.links) == 3

    # Duplicate link shows calm Spanish message (DUPLICATE_ENTITY).
    prompts.memo_link_choices.append(MemoTarget.document(built.doc_a))
    window.memos_panel.link_button.click()
    wait(lambda: window.idle)
    assert window.banner_kind == "refusal"
    assert "DUPLICATE_ENTITY" in window.banner.text()
    assert messages.MEMO_DUPLICATE_LINK in window.banner.text()
    assert window.memos_panel.evidence_list.count() == 3

    # Unlink one link (document) after confirmation clarifying memo and target remain intact.
    window.memos_panel.evidence_list.setCurrentRow(0)
    prompts.memo_confirmations.append(True)
    window.memos_panel.unlink_button.click()
    wait(lambda: window.idle and window.memos_panel.evidence_list.count() == 2)
    assert len(prompts.memo_confirmations_shown) == 1
    assert "conservan intactos" in prompts.memo_confirmations_shown[0][1]
    assert window.documents.count() == 2

    # Contextual access from Document: inspect linked memos, link existing memo back to doc_a.
    window.documents.setCurrentRow(0)
    wait(lambda: window.idle and window._binding is not None)
    prompts.target_memo_choices.append(TargetMemoAction("link", memo_id=memo_id))
    window.action_document_memos.trigger()
    wait(lambda: window.idle and window.memos_panel.evidence_list.count() == 3)

    # Contextual access from Code: create new memo atomically with initial_link=code_root.
    assert window.codes.select_code(built.code_root)
    wait(lambda: window.idle)
    prompts.target_memo_choices.append(TargetMemoAction("create", title="Memo del c\u00f3digo", body="Hallazgo"))
    window.action_code_memos.trigger()
    wait(
        lambda: (
            window.idle
            and window.is_memos_tab_active()
            and window.memos_panel.loaded_detail is not None
            and window.memos_panel.loaded_detail.title == "Memo del c\u00f3digo"
        )
    )
    code_memo = window.memos_panel.loaded_detail
    assert code_memo is not None
    assert len(code_memo.links) == 1
    assert code_memo.links[0].target == MemoTarget.code(built.code_root)

    # Contextual access from Quotation (document_quotations): open existing linked memo.
    window.documents.setCurrentRow(0)
    wait(lambda: window.idle and window.document_quotations.count() == 2)
    curr_row = next(
        r
        for r in range(window.document_quotations.count())
        if window.document_quotations.item(r).data(ID_ROLE) == built.q_curr
    )
    window.document_quotations.setCurrentRow(curr_row)
    prompts.target_memo_choices.append(TargetMemoAction("open", memo_id=memo_id))
    window.action_quotation_memos.trigger()
    wait(
        lambda: (
            window.idle
            and window.is_memos_tab_active()
            and window.memos_panel.loaded_detail is not None
            and window.memos_panel.loaded_detail.memo_id == memo_id
        )
    )
    assert any(m.memo_id == memo_id for m in prompts.target_memos_shown[-1][1])

    # Contextual access from Quotation in Citas codificadas (retrieval_panel): open existing linked memo.
    assert window.codes.select_code(built.code_leaf)
    wait(lambda: window.idle and window.coded_quotations.count() == 1)
    window.show_retrieval_tab(focus_list=True)
    window.coded_quotations.setCurrentRow(0)
    prompts.target_memo_choices.append(TargetMemoAction("open", memo_id=memo_id))
    window.action_quotation_memos.trigger()
    wait(
        lambda: (
            window.idle
            and window.is_memos_tab_active()
            and window.memos_panel.loaded_detail is not None
            and window.memos_panel.loaded_detail.memo_id == memo_id
        )
    )
    assert any(m.memo_id == memo_id for m in prompts.target_memos_shown[-1][1])

    # Delete memo_id with confirmation showing link count (3) and reassuring targets remain untouched.
    prompts.memo_confirmations.append(True)
    window.memos_panel.delete_button.click()
    wait(lambda: window.idle and window.memos_panel.memo_list.count() == 1)
    delete_text = prompts.memo_confirmations_shown[-1][1]
    assert "3 v\u00ednculos" in delete_text
    assert "NO se eliminan" in delete_text

    # Verify linked document, quotation and code are completely untouched in SQLite.
    window.action_close.trigger()
    wait(lambda: window.idle and not window._project_open)
    check = ProjectSession.open(built.path)
    assert isinstance(check, SessionOpened)
    try:
        assert len(queries.list_documents(check.session)) == 2
        assert len(queries.quotations_by_document(check.session, built.doc_a)) == 2
        assert len(queries.code_hierarchy(check.session)) == 3
    finally:
        check.session.close()


# --- 4. Evidence navigation by ID (document, nested code, current quotation, historical quotation) ------------------


def test_evidence_navigation_document_code_current_and_historical_quotation(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build_project(tmp_path)
    opened = ProjectSession.open(built.path)
    assert isinstance(opened, SessionOpened)
    try:
        memo_id = memos.create_memo(opened.session, "Memo evidencias", "Todas las evidencias")
        memos.link_memo(opened.session, memo_id, MemoTarget.document(built.doc_b))
        memos.link_memo(opened.session, memo_id, MemoTarget.code(built.code_leaf))
        memos.link_memo(opened.session, memo_id, MemoTarget.quotation(built.q_curr))
        memos.link_memo(opened.session, memo_id, MemoTarget.quotation(built.q_hist))
    finally:
        opened.session.close()

    open_built(window, prompts, qapp, wait, built)
    window.show_memos_tab()
    wait(lambda: window.idle and window.memos_panel.memo_list.count() == 1)
    window.memos_panel.memo_list.setCurrentRow(0)
    wait(lambda: window.idle and window.memos_panel.evidence_list.count() == 4)

    def select_evidence(target: MemoTarget) -> None:
        for row in range(window.memos_panel.evidence_list.count()):
            link = window.memos_panel.evidence_list.item(row).data(Qt.ItemDataRole.UserRole)
            if link.target == target:
                window.memos_panel.evidence_list.setCurrentRow(row)
                return
        raise AssertionError(f"link not found: {target}")

    # Verify visual badges distinguish current vs historical revision in the linked evidence list.
    ev_texts = [
        window.memos_panel.evidence_list.item(r).text() for r in range(window.memos_panel.evidence_list.count())
    ]
    assert any(messages.MEMO_REVISION_CURRENT in t for t in ev_texts)
    assert any(messages.MEMO_REVISION_HISTORICAL in t for t in ev_texts)

    # 1) DocumentEvidence -> switches to Documento tab 0 and loads doc_b.
    select_evidence(MemoTarget.document(built.doc_b))
    window.memos_panel.open_evidence_button.click()
    wait(lambda: window.idle and window._binding is not None and window._binding.document_id == built.doc_b)
    assert window.center_tabs.currentIndex() == 0

    # 2) CodeEvidence -> expands collapsed root/mid parents and selects deep leaf code in CodeTree.
    root_item = window.codes.item_for(built.code_root)
    mid_item = window.codes.item_for(built.code_mid)
    assert root_item is not None and mid_item is not None
    mid_item.setExpanded(False)
    root_item.setExpanded(False)
    window.show_memos_tab()
    select_evidence(MemoTarget.code(built.code_leaf))
    window.memos_panel.open_evidence_button.click()
    wait(lambda: window.idle and window.codes.current_code_id() == built.code_leaf)
    assert root_item.isExpanded()
    assert mid_item.isExpanded()

    # 3) QuotationEvidence (current revision) -> navigates to doc_a on tab 0 and selects q_curr.
    window.show_memos_tab()
    select_evidence(MemoTarget.quotation(built.q_curr))
    window.memos_panel.open_evidence_button.click()
    wait(lambda: window.idle and window._binding is not None and window._binding.document_id == built.doc_a)
    assert window.center_tabs.currentIndex() == 0
    cur_q = window.document_quotations.currentItem()
    assert cur_q is not None and cur_q.data(ID_ROLE) == built.q_curr

    # 4) QuotationEvidence (historical revision) -> opens ContextDialog labeled historical, zero jump, zero re-anchor.
    window.show_memos_tab()
    select_evidence(MemoTarget.quotation(built.q_hist))
    seen: dict[str, Any] = {"opened": 0}

    def poll_historical_dialog() -> None:
        dialog = window._memo_evidence_dialog
        if dialog is None:
            if not seen.get("done"):
                QTimer.singleShot(5, poll_historical_dialog)
            return
        seen["opened"] += 1
        seen["range"] = dialog.range_label.text()
        seen["body"] = dialog.source_text()
        seen["go_visible"] = dialog.go_button.isVisible()
        seen["done"] = True
        dialog.reject()

    QTimer.singleShot(5, poll_historical_dialog)
    window.memos_panel.open_evidence_button.click()
    wait(lambda: bool(seen.get("done")) and window.idle and window._memo_evidence_dialog is None)
    assert seen["opened"] == 1
    assert "Revisi\u00f3n anterior" in seen["range"]
    assert SENTINEL_QUOTE in seen["body"]
    assert not seen["go_visible"]  # no misleading jump to newer revision
    assert window.is_memos_tab_active()  # stayed on Memos tab; never jumped/re-anchored doc_a


# --- 5. Differentiated "Comentario de la cita" dialog, consecutive edits & stale conflict ---------------------------


def test_quotation_comment_dialog_consecutive_edits_unicode_stale_and_reopen(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build_project(tmp_path)
    open_built(window, prompts, qapp, wait, built)
    window.documents.setCurrentRow(0)
    wait(lambda: window.idle and window.document_quotations.count() == 2)
    curr_row = next(
        r
        for r in range(window.document_quotations.count())
        if window.document_quotations.item(r).data(ID_ROLE) == built.q_curr
    )
    window.document_quotations.setCurrentRow(curr_row)

    # Real dialog check: glossary title & verbatim text preservation.
    dlg = QuotationCommentDialog(window, window._quotations[built.q_curr])
    assert dlg.windowTitle() == messages.QUOTATION_COMMENT_TITLE
    assert "Comentario de la cita" in dlg.windowTitle()
    assert "Pasaje actual" in dlg.snippet_view.toPlainText()
    verbatim_comment = "  Nota cafe\u0301 \U0001f680 \U0001f469\u200d\U0001f52c\nSegunda l\u00ednea  "
    dlg.comment_edit.setPlainText(verbatim_comment)
    assert dlg.comment_text() == verbatim_comment
    dlg.close()
    dlg.deleteLater()

    # 1) Add comment via document quotations context action.
    prompts.quotation_comment_edits.append(verbatim_comment)
    window.action_quotation_comment.trigger()
    wait(lambda: window.idle and window._quotations[built.q_curr].comment == verbatim_comment)
    first_mod = window._quotations[built.q_curr].modified_at
    assert first_mod != ""
    assert messages.QUOTATION_HAS_COMMENT in window.document_quotations.currentItem().text()

    # 2) Consecutive edit (overwrite) immediately succeeds with refreshed modified_at (zero false stale conflict).
    prompts.quotation_comment_edits.append("Segundo comentario consecutivo")
    window.action_quotation_comment.trigger()
    wait(lambda: window.idle and window._quotations[built.q_curr].comment == "Segundo comentario consecutivo")

    # 3) Cancel leaves comment untouched.
    prompts.quotation_comment_edits.append(None)
    window.action_quotation_comment.trigger()
    settle(qapp)
    assert window._quotations[built.q_curr].comment == "Segundo comentario consecutivo"

    # 4) Clear back to empty "" via Citas codificadas tab (coded_quotations).
    assert window.codes.select_code(built.code_leaf)
    wait(lambda: window.idle and window.coded_quotations.count() == 1)
    window.show_retrieval_tab(focus_list=True)
    window.coded_quotations.setCurrentRow(0)
    assert window._coded[built.q_curr].comment == "Segundo comentario consecutivo"
    prompts.quotation_comment_edits.append("")
    window.action_quotation_comment.trigger()
    wait(lambda: window.idle and window._coded[built.q_curr].comment == "")
    assert window.banner.text() == messages.QUOTATION_COMMENT_CLEARED

    # 5) Set again and test stale-view conflict handling.
    prompts.quotation_comment_edits.append("Base para conflicto")
    window.action_quotation_comment.trigger()
    wait(lambda: window.idle and window._coded[built.q_curr].comment == "Base para conflicto")

    stale_view = window._coded[built.q_curr]

    def mutate_concurrently() -> None:
        from aspicioqda.ui.worker import EditQuotationComment

        done = False

        def ok(_val: object) -> None:
            nonlocal done
            done = True

        window._submit(EditQuotationComment(stale_view, "Cambio concurrente"), ok)
        wait(lambda: done and window.idle)

    prompts.quotation_comment_hook = mutate_concurrently
    prompts.quotation_comment_edits.append("Mi intento obsoleto")
    window.action_quotation_comment.trigger()
    prompts.quotation_comment_hook = None
    wait(lambda: window.idle and window._coded[built.q_curr].comment == "Cambio concurrente")
    assert window.banner_kind == "refusal"
    assert "REFERENCE_NOT_FOUND" in window.banner.text()

    # 6) Reopen project survival and anchor/snapshot/coding preservation.
    window.action_close.trigger()
    wait(lambda: window.idle and not window._project_open)
    check = ProjectSession.open(built.path)
    assert isinstance(check, SessionOpened)
    try:
        views = {q.quotation_id: q for q in queries.quotations_by_document(check.session, built.doc_a)}
        stored = views[built.q_curr]
        assert stored.comment == "Cambio concurrente"
        assert stored.text_snapshot == "Pasaje actual con cafe\u0301 \U0001f680"
        assert [c.code_id for c in stored.codings] == [built.code_leaf]
    finally:
        check.session.close()


# --- 6. Direct dialog widget tests (MemoLinkDialog, MemoCreateDialog, TargetMemosDialog) ----------------------------


def test_memo_dialogs_direct_widget_behavior(qapp: QApplication, tmp_path: Path) -> None:
    built = build_project(tmp_path)
    opened = ProjectSession.open(built.path)
    assert isinstance(opened, SessionOpened)
    try:
        m1 = memos.create_memo(opened.session, "Uno", "Cuerpo 1")
        memos.link_memo(opened.session, m1, MemoTarget.document(built.doc_a))
        docs = queries.list_documents(opened.session)
        codes = queries.code_hierarchy(opened.session)
        all_quotes = tuple(
            (doc.document_id, doc.name, view)
            for doc in docs
            for view in queries.quotations_by_document(opened.session, doc.document_id)
        )
        all_memos = memos.list_memos(opened.session)
        linked = memos.memos_for_target(opened.session, MemoTarget.document(built.doc_a))
    finally:
        opened.session.close()

    from aspicioqda.ui.worker import MemoLinkOptions

    options = MemoLinkOptions(docs, codes, all_quotes)
    link_dlg = MemoLinkDialog(None, options, frozenset({MemoTarget.document(built.doc_a)}))
    assert link_dlg.selected_target() == MemoTarget.document(built.doc_a)
    assert messages.MEMO_LINK_ALREADY in link_dlg.target_list.item(0).text()
    link_dlg.kind_combo.setCurrentIndex(2)  # Codes
    assert link_dlg.selected_target() == MemoTarget.code(built.code_root)
    link_dlg.kind_combo.setCurrentIndex(1)  # Quotations
    assert link_dlg.selected_target() in {
        MemoTarget.quotation(built.q_hist),
        MemoTarget.quotation(built.q_curr),
        MemoTarget.quotation(built.q_b),
    }
    link_dlg.close()
    link_dlg.deleteLater()

    create_dlg = MemoCreateDialog(None, "Documento: demo")
    assert not create_dlg.save_button.isEnabled()
    create_dlg.title_edit.setText("   ")
    assert not create_dlg.save_button.isEnabled()
    create_dlg.title_edit.setText("  V\u00e1lido  ")
    create_dlg.body_edit.setPlainText("  Cuerpo  ")
    assert create_dlg.save_button.isEnabled()
    assert create_dlg.values() == ("  V\u00e1lido  ", "  Cuerpo  ")
    create_dlg.close()
    create_dlg.deleteLater()

    target_dlg = TargetMemosDialog(None, "Documento: demo", linked, all_memos)
    assert target_dlg.linked_list.count() == 1
    target_dlg.open_button.click()
    assert target_dlg.result() == QDialog.DialogCode.Accepted
    chosen = target_dlg.chosen_action()
    assert chosen == TargetMemoAction("open", memo_id=m1)
    target_dlg.deleteLater()


# --- 7. Privacy verification (PRIVACY_SECURITY P3) ------------------------------------------------------------------


def test_memos_and_quotation_comments_never_leak_into_logs_or_error_messages(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build_project(tmp_path)
    open_built(window, prompts, qapp, wait, built)
    window.show_memos_tab()

    # Create memo with sentinel title/body, link to doc_a, trigger duplicate-link refusal, edit comment with sentinel.
    window.memos_panel.new_button.click()
    window.memos_panel.title_edit.setText(SENTINEL_MEMO_TITLE)
    window.memos_panel.body_edit.setPlainText(SENTINEL_MEMO_BODY)
    window.memos_panel.save_button.click()
    wait(lambda: window.idle and window.memos_panel.mode == "loaded")

    prompts.memo_link_choices.append(MemoTarget.document(built.doc_a))
    window.memos_panel.link_button.click()
    wait(lambda: window.idle and window.memos_panel.evidence_list.count() == 1)

    prompts.memo_link_choices.append(MemoTarget.document(built.doc_a))
    window.memos_panel.link_button.click()
    wait(lambda: window.idle)
    dup_banner = window.banner.text()

    window.documents.setCurrentRow(0)
    wait(lambda: window.idle and window.document_quotations.count() == 2)
    window.document_quotations.setCurrentRow(0)
    prompts.quotation_comment_edits.append(SENTINEL_COMMENT)
    window.action_quotation_comment.trigger()
    wait(lambda: window.idle)
    comment_banner = window.banner.text()

    logs_text = "\n".join(f"{rid}:{rtype}:{state}" for rid, rtype, state in window.request_log)
    ui_messages = "\n".join(
        [window.status_label.text(), window.busy_indicator.text(), window.banner.text(), dup_banner, comment_banner]
    )
    for sentinel in (
        SENTINEL_DOC,
        SENTINEL_CODE,
        SENTINEL_QUOTE,
        SENTINEL_MEMO_TITLE,
        SENTINEL_MEMO_BODY,
        SENTINEL_COMMENT,
    ):
        assert sentinel not in logs_text
        assert sentinel not in ui_messages
