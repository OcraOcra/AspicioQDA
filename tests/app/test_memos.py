"""Analytic memos, memo links and evidence navigation (Stage A8.2; schema v3).

Synthetic data only, under pytest's ``tmp_path``. An independent read-only ``sqlite3`` oracle verifies ``list_memos``,
``get_memo``, ``memos_for_target`` and link counts across randomized memo-link graphs. Qt-free.
"""

import hashlib
import logging
import random
import sqlite3
import time
import unicodedata
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from aspicioqda.app.commands import apply_code, create_code, create_quotation, import_text_document
from aspicioqda.app.context import quotation_context, quotation_context_in_read
from aspicioqda.app.memos import (
    CodeEvidence,
    CodeMemoLink,
    DocumentEvidence,
    DocumentMemoLink,
    MemoChange,
    MemoDeletion,
    MemoLinkResult,
    MemoTarget,
    MemoUnlinkResult,
    QuotationEvidence,
    QuotationMemoLink,
    create_memo,
    delete_memo,
    edit_memo,
    get_memo,
    link_memo,
    list_memos,
    memos_for_target,
    resolve_memo_evidence,
    unlink_memo,
)
from aspicioqda.app.queries import current_revision_text
from aspicioqda.app.session import BackupOutcome, ProjectSession, SessionOpened, session_store
from aspicioqda.domain.errors import AppError, ErrorCode, IntegrityError, StorageError, ValidationError
from aspicioqda.domain.ids import CodeId, DocumentId, MemoId, QuotationId, RevisionId, new_id
from aspicioqda.domain.memos import MAX_MEMO_TITLE_CODE_POINTS
from aspicioqda.domain.offsets import CpRange
from aspicioqda.storage.backup import backup_folder_for
from aspicioqda.storage.connection import ProjectStore
from aspicioqda.text.context import SplitStatus

type WriteSource = Callable[[str, bytes], Path]

NFC = "Nota caf\u00e9"
NFD = "Nota cafe\u0301"
ZWJ = "\U0001f469\u200d\U0001f4bb"
ASTRAL = "\U0001f600"
SECRET_TITLE = "Titulo confidencial Participante 14"
SECRET_BODY = "Reflexion analitica reservada de la clinica central"
SECRET_DOC = "Entrevista confidencial San Pedro"
SECRET_CODE = "Codigo reservado testimonio"
FILLER = "relleno de contexto ordinario " * 12


def oracle(path: Path, sql: str, params: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        return list(conn.execute(sql, params).fetchall())
    finally:
        conn.close()


def raw_write(path: Path, *statements: tuple[str, tuple[Any, ...]]) -> None:
    conn = sqlite3.connect(path, isolation_level=None)
    try:
        conn.execute("PRAGMA foreign_keys = OFF")
        for sql, params in statements:
            conn.execute(sql, params)
    finally:
        conn.close()


def reopen(path: Path) -> ProjectSession:
    opened = ProjectSession.open(path)
    assert isinstance(opened, SessionOpened), opened
    return opened.session


def backup_file_count(project_path: Path) -> int:
    folder = backup_folder_for(project_path)
    return len(list(folder.glob("*"))) if folder.exists() else 0


def add_newer_revision(session: ProjectSession, document_id: DocumentId, text: str) -> RevisionId:
    """Append a newer revision (seq + 1) to simulate a historical quotation without any text-edit command."""
    store, _author = session_store(session)
    previous = current_revision_text(session, document_id)
    rev_id = RevisionId(new_id())
    raw = text.encode("utf-8")
    with store.transaction() as tx:
        tx.execute(
            "INSERT INTO source_revision SELECT ?, document_id, ?, ?, ?, original_filename, source_format,"
            " extractor_version, encoding, had_bom, eol_style, ?, ?, ?, nfc_stable, created_at"
            " FROM source_revision WHERE id = ?",
            (
                rev_id,
                previous.seq + 1,
                raw,
                hashlib.sha256(raw).hexdigest(),
                text,
                hashlib.sha256(text.encode("utf-8")).hexdigest(),
                len(text),
                previous.revision_id,
            ),
        )
    return rev_id


def spy_transactions(session: ProjectSession, monkeypatch: pytest.MonkeyPatch) -> dict[str, int]:
    """Count ``ProjectStore.read`` and ``ProjectStore.transaction`` entries on the session's store."""
    counts = {"read": 0, "transaction": 0, "nested_read": 0}
    depth = {"read": 0}
    real_read = ProjectStore.read
    real_tx = ProjectStore.transaction

    @contextmanager
    def tracked_read(self: ProjectStore) -> Any:
        counts["read"] += 1
        if depth["read"] > 0:
            counts["nested_read"] += 1
        depth["read"] += 1
        try:
            with real_read(self) as handle:
                yield handle
        finally:
            depth["read"] -= 1

    @contextmanager
    def tracked_tx(self: ProjectStore) -> Any:
        counts["transaction"] += 1
        with real_tx(self) as handle:
            yield handle

    monkeypatch.setattr(ProjectStore, "read", tracked_read)
    monkeypatch.setattr(ProjectStore, "transaction", tracked_tx)
    return counts


def build_sample_entities(
    session: ProjectSession, write_source: WriteSource
) -> tuple[DocumentId, DocumentId, QuotationId, QuotationId, CodeId, CodeId]:
    text1 = f"{FILLER}Dijo {ASTRAL} y cafe\u0301 con {ZWJ} en casa.{FILLER}"
    text2 = f"{FILLER}Segunda entrevista con texto claro y firme.{FILLER}"
    doc1 = import_text_document(session, write_source("d1.txt", text1.encode()), name="Entrevista 1").document_id
    time.sleep(0.003)
    doc2 = import_text_document(session, write_source("d2.txt", text2.encode()), name="Entrevista 2").document_id
    cafe_pos = text1.index("cafe\u0301")
    # Split-cluster quotation ending between 'e' and U+0301
    q_split = create_quotation(session, doc1, cafe_pos, cafe_pos + 4).quotation_id
    q_normal = create_quotation(session, doc2, len(FILLER), len(FILLER) + 18).quotation_id
    root_code = create_code(session, "Raiz", color="#336699", is_codable=False)
    child_code = create_code(session, "Subtema", parent_id=root_code, color="#aa2200", is_codable=True)
    apply_code(session, q_split, child_code)
    return doc1, doc2, q_split, q_normal, root_code, child_code


# --- CRUD lifecycle, atomicity, and Unicode fidelity ----------------------------------------------------------------


def test_memo_crud_lifecycle_links_duplicate_titles_and_reopen_survival(
    session: ProjectSession, project_path: Path, write_source: WriteSource
) -> None:
    doc1, doc2, q_split, q_normal, root_code, child_code = build_sample_entities(session, write_source)
    backups_before = backup_file_count(project_path)

    # Project memo (unlinked) and linked memo with identical title (ADR-006 allows duplicate titles)
    m_proj = create_memo(session, "Nota metodol\u00f3gica", "Reflexi\u00f3n general.")
    time.sleep(0.003)
    m_linked = create_memo(
        session,
        "Nota metodol\u00f3gica",
        "An\u00e1lisis con evidencia.",
        initial_link=MemoTarget.quotation(q_split),
    )
    assert backup_file_count(project_path) == backups_before  # purely additive -> zero backups

    # Link to document, code, and second quotation (additive -> still zero backups, modified_at unchanged)
    detail_before_links = get_memo(session, m_linked)
    res_doc = link_memo(session, m_linked, MemoTarget.document(doc1))
    res_code = link_memo(session, m_linked, MemoTarget.code(child_code))
    res_q2 = link_memo(session, m_linked, MemoTarget.quotation(q_normal))
    assert isinstance(res_doc, MemoLinkResult) and res_doc.target == MemoTarget.document(doc1)
    assert isinstance(res_code, MemoLinkResult) and isinstance(res_q2, MemoLinkResult)
    assert backup_file_count(project_path) == backups_before
    detail_after_links = get_memo(session, m_linked)
    assert detail_after_links.modified_at == detail_before_links.modified_at

    # Duplicate link refused
    with pytest.raises(ValidationError) as dup:
        link_memo(session, m_linked, MemoTarget.document(doc1))
    assert dup.value.code is ErrorCode.DUPLICATE_ENTITY and dup.value.detail == {"entity": "memo_link"}

    # Verify list_memos order, counts, and is_project_memo
    summaries_before = list_memos(session)
    assert [s.memo_id for s in summaries_before] == [m_proj, m_linked]
    assert summaries_before[0].is_project_memo is True and summaries_before[0].total_links == 0
    assert (
        summaries_before[1].document_links,
        summaries_before[1].quotation_links,
        summaries_before[1].code_links,
        summaries_before[1].total_links,
        summaries_before[1].is_project_memo,
    ) == (1, 2, 1, 4, False)

    # Verify get_memo link ordering (document -> quotation -> code) and typed CpRange anchors
    assert len(detail_after_links.links) == 4
    assert isinstance(detail_after_links.links[0], DocumentMemoLink)
    assert isinstance(detail_after_links.links[1], QuotationMemoLink)
    assert isinstance(detail_after_links.links[2], QuotationMemoLink)
    assert isinstance(detail_after_links.links[3], CodeMemoLink)
    assert isinstance(detail_after_links.links[1].anchor, CpRange)
    assert detail_after_links.links[1].quotation_id == q_split and detail_after_links.links[1].is_current_revision
    assert detail_after_links.links[2].quotation_id == q_normal and detail_after_links.links[2].revision_seq == 1
    assert detail_after_links.links[3].code_id == child_code and detail_after_links.links[3].code_color == "#aa2200"

    # Reverse target lookup
    assert [m.memo_id for m in memos_for_target(session, MemoTarget.document(doc1))] == [m_linked]
    assert [m.memo_id for m in memos_for_target(session, MemoTarget.document(doc2))] == []
    assert [m.memo_id for m in memos_for_target(session, MemoTarget.quotation(q_split))] == [m_linked]
    assert [m.memo_id for m in memos_for_target(session, MemoTarget.code(child_code))] == [m_linked]
    assert [m.memo_id for m in memos_for_target(session, MemoTarget.code(root_code))] == []

    # Evidence resolution before reopen
    ev_doc_before = resolve_memo_evidence(session, m_linked, MemoTarget.document(doc1))
    ev_code_before = resolve_memo_evidence(session, m_linked, MemoTarget.code(child_code))
    ev_quo_before = resolve_memo_evidence(session, m_linked, MemoTarget.quotation(q_split))
    assert isinstance(ev_doc_before, DocumentEvidence) and ev_doc_before.document_id == doc1
    assert isinstance(ev_code_before, CodeEvidence) and ev_code_before.path == ("Raiz", "Subtema")
    assert isinstance(ev_quo_before, QuotationEvidence) and ev_quo_before.can_jump_to_document is True
    assert ev_quo_before.context.end_split is SplitStatus.SPLIT

    # Close and reopen survival (MVP_SCOPE §4.2)
    session.close()
    reopened = reopen(project_path)
    try:
        assert list_memos(reopened) == summaries_before
        assert get_memo(reopened, m_proj).is_project_memo is True
        assert get_memo(reopened, m_linked) == detail_after_links
        assert memos_for_target(reopened, MemoTarget.quotation(q_split)) == (summaries_before[1],)
        assert resolve_memo_evidence(reopened, m_linked, MemoTarget.document(doc1)) == ev_doc_before
        assert resolve_memo_evidence(reopened, m_linked, MemoTarget.code(child_code)) == ev_code_before
        assert resolve_memo_evidence(reopened, m_linked, MemoTarget.quotation(q_split)) == ev_quo_before
    finally:
        reopened.close()


def test_create_memo_with_missing_initial_link_rolls_back_atomically(
    session: ProjectSession, project_path: Path
) -> None:
    missing_targets = (
        ("document", MemoTarget.document(DocumentId(new_id()))),
        ("quotation", MemoTarget.quotation(QuotationId(new_id()))),
        ("code", MemoTarget.code(CodeId(new_id()))),
    )
    for kind, target in missing_targets:
        with pytest.raises(ValidationError) as caught:
            create_memo(session, "Memo hu\u00e9rfano", "No debe quedar", initial_link=target)
        assert caught.value.code is ErrorCode.REFERENCE_NOT_FOUND
        assert caught.value.detail == {"entity": kind}
    assert list_memos(session) == ()
    assert oracle(project_path, "SELECT count(*) FROM memo") == [(0,)]
    assert oracle(project_path, "SELECT count(*) FROM memo_link") == [(0,)]


def test_unicode_fidelity_and_invalid_inputs_refused(session: ProjectSession, project_path: Path) -> None:
    title = f"  {NFD} {ASTRAL} {ZWJ}  "
    body = f"\tPrimera l\u00ednea {NFC}\r\nSegunda {NFD}\nTercera {ZWJ}  "
    memo_id = create_memo(session, title, body)
    detail = get_memo(session, memo_id)
    assert detail.title == title and detail.body == body
    assert not unicodedata.is_normalized("NFC", detail.title)
    assert not unicodedata.is_normalized("NFC", detail.body)

    # Max 128 astral code points accepted
    max_title = ASTRAL * MAX_MEMO_TITLE_CODE_POINTS
    max_id = create_memo(session, max_title, "")
    assert get_memo(session, max_id).title == max_title and get_memo(session, max_id).body == ""

    # Invalid titles and bodies refused before backup or DB write
    backups_before = backup_file_count(project_path)
    for bad_title, bad_body, field, reason in (
        ("", "ok", "title", "empty"),
        ("  \t\r\n\u00a0  ", "ok", "title", "whitespace_only"),
        ("x" * (MAX_MEMO_TITLE_CODE_POINTS + 1), "ok", "title", "too_long"),
        ("mal\x00titulo", "ok", "title", "nul_character"),
        ("mal\ud800titulo", "ok", "title", "lone_surrogate"),
        ("valido", "mal\x00cuerpo", "body", "nul_character"),
        ("valido", "mal\udfffcuerpo", "body", "lone_surrogate"),
    ):
        with pytest.raises(ValidationError) as err_create:
            create_memo(session, bad_title, bad_body)
        assert err_create.value.detail == {"field": field, "reason": reason}
        with pytest.raises(ValidationError) as err_edit:
            edit_memo(session, memo_id, expected=detail, title=bad_title, body=bad_body)
        assert err_edit.value.detail == {"field": field, "reason": reason}
    assert backup_file_count(project_path) == backups_before


# --- optimistic concurrency, no-op, backup policy, and cascade audit ------------------------------------------------


def test_edit_delete_unlink_concurrency_noop_backup_failure_and_cascades(
    session: ProjectSession, project_path: Path, write_source: WriteSource, monkeypatch: pytest.MonkeyPatch
) -> None:
    doc1, _doc2, q_split, _q_normal, _root_code, child_code = build_sample_entities(session, write_source)
    m1 = create_memo(session, "Inicial", "Cuerpo inicial", initial_link=MemoTarget.document(doc1))
    link_memo(session, m1, MemoTarget.quotation(q_split))
    link_memo(session, m1, MemoTarget.code(child_code))
    m2 = create_memo(session, "Otro memo", "Intacto", initial_link=MemoTarget.document(doc1))

    detail = get_memo(session, m1)
    backups_before = backup_file_count(project_path)

    # No-op edit takes no backup and opens no write transaction
    counts = spy_transactions(session, monkeypatch)
    noop = edit_memo(session, m1, expected=detail, title=detail.title, body=detail.body)
    assert noop == MemoChange(m1, changed=False, backup=None)
    assert counts["transaction"] == 0 and backup_file_count(project_path) == backups_before

    # Stale edit refused BEFORE backup or write
    stale_view = replace(detail, title="Desactualizado")
    counts["transaction"] = 0
    with pytest.raises(ValidationError) as stale_err:
        edit_memo(session, m1, expected=stale_view, title="Nuevo", body="Nuevo")
    assert stale_err.value.code is ErrorCode.REFERENCE_NOT_FOUND
    assert stale_err.value.detail == {"entity": "memo", "reason": "changed"}
    assert counts["transaction"] == 0 and backup_file_count(project_path) == backups_before

    # Backup failure refuses edit_memo, unlink_memo, delete_memo and leaves DB unchanged
    def fail_backup(_self: ProjectSession) -> BackupOutcome:
        raise StorageError(ErrorCode.DISK_FULL)

    monkeypatch.setattr(ProjectSession, "ensure_pre_destructive_backup", fail_backup)
    for action in (
        lambda: edit_memo(session, m1, expected=detail, title="Cambiado", body="Nuevo"),
        lambda: unlink_memo(session, m1, MemoTarget.code(child_code)),
        lambda: delete_memo(session, m1, expected=detail),
    ):
        with pytest.raises(StorageError) as b_err:
            action()
        assert b_err.value.code is ErrorCode.DISK_FULL and b_err.value.detail == {"reason": "pre_change_backup"}
    assert get_memo(session, m1) == detail
    monkeypatch.undo()

    # Real edit takes backup, updates title/body, preserves links
    time.sleep(0.003)
    edited = edit_memo(session, m1, expected=detail, title="Renombrado", body="Cuerpo actualizado")
    assert edited.changed is True and edited.backup in {BackupOutcome.CREATED, BackupOutcome.REUSED}
    after_edit = get_memo(session, m1)
    assert after_edit.title == "Renombrado" and after_edit.body == "Cuerpo actualizado"
    assert after_edit.links == detail.links and after_edit.modified_at != detail.modified_at

    # Unlink removes only that single link, preserves memo + code + memo.modified_at
    unlinked = unlink_memo(session, m1, MemoTarget.code(child_code))
    assert isinstance(unlinked, MemoUnlinkResult) and unlinked.backup in {BackupOutcome.CREATED, BackupOutcome.REUSED}
    after_unlink = get_memo(session, m1)
    assert after_unlink.modified_at == after_edit.modified_at
    assert len(after_unlink.links) == 2
    assert memos_for_target(session, MemoTarget.code(child_code)) == ()
    assert oracle(project_path, "SELECT count(*) FROM code WHERE id = ?", (child_code,)) == [(1,)]

    # Unlinking already-unlinked target or missing memo fails before backup
    with pytest.raises(ValidationError) as unlinked_again:
        unlink_memo(session, m1, MemoTarget.code(child_code))
    assert unlinked_again.value.code is ErrorCode.REFERENCE_NOT_FOUND
    assert unlinked_again.value.detail == {"entity": "memo_link"}

    # Stale delete_memo (wrong link count from after_edit) refused
    with pytest.raises(ValidationError) as stale_del:
        delete_memo(session, m1, expected=after_edit)
    assert stale_del.value.code is ErrorCode.REFERENCE_NOT_FOUND
    assert stale_del.value.detail == {"entity": "memo", "reason": "changed"}

    # Valid delete_memo cascades only m1's 2 remaining links; m2, documents, quotations, codes untouched
    deleted = delete_memo(session, m1, expected=after_unlink)
    assert isinstance(deleted, MemoDeletion) and deleted.removed_links == 2
    assert deleted.backup in {BackupOutcome.CREATED, BackupOutcome.REUSED}
    with pytest.raises(ValidationError) as gone:
        get_memo(session, m1)
    assert gone.value.code is ErrorCode.REFERENCE_NOT_FOUND and gone.value.detail == {"entity": "memo"}
    assert [m.memo_id for m in list_memos(session)] == [m2]
    assert len(get_memo(session, m2).links) == 1
    assert oracle(project_path, "SELECT count(*) FROM document WHERE id = ?", (doc1,)) == [(1,)]
    assert oracle(project_path, "SELECT count(*) FROM quotation WHERE id = ?", (q_split,)) == [(1,)]
    assert oracle(project_path, "SELECT count(*) FROM code WHERE id = ?", (child_code,)) == [(1,)]


# --- evidence navigation resolution (current vs historical, code hierarchy, single read tx) -------------------------


def test_resolve_memo_evidence_historical_quotation_code_hierarchy_and_single_read(
    session: ProjectSession, project_path: Path, write_source: WriteSource, monkeypatch: pytest.MonkeyPatch
) -> None:
    doc1, _doc2, q_split, _q_normal, root_code, child_code = build_sample_entities(session, write_source)
    grandchild = create_code(session, "Nieto", parent_id=child_code, color=None, is_codable=True)
    m_id = create_memo(session, "Evidencias", "", initial_link=MemoTarget.quotation(q_split))
    link_memo(session, m_id, MemoTarget.document(doc1))
    link_memo(session, m_id, MemoTarget.code(grandchild))

    # Single read transaction spy (zero writes, zero nested reads)
    counts = spy_transactions(session, monkeypatch)
    ev_q_cur = resolve_memo_evidence(session, m_id, MemoTarget.quotation(q_split))
    assert counts == {"read": 1, "transaction": 0, "nested_read": 0}
    assert isinstance(ev_q_cur, QuotationEvidence)
    assert ev_q_cur.document_name == "Entrevista 1"
    assert ev_q_cur.can_jump_to_document is True
    assert ev_q_cur.context.is_current_revision is True
    assert ev_q_cur.context == quotation_context(session, q_split, ev_q_cur.context.anchor)

    # Also verify direct quotation_context_in_read matches quotation_context inside one caller-held read
    store, _author = session_store(session)
    with store.read() as read:
        assert quotation_context_in_read(read, q_split, ev_q_cur.context.anchor) == ev_q_cur.context

    # Append newer revision so q_split becomes historical; evidence must still return verified historical context
    # with can_jump_to_document=False and ZERO re-anchoring!
    newer_rev_id = add_newer_revision(session, doc1, "Texto completamente distinto en revision 2.")
    detail_hist = get_memo(session, m_id)
    (q_link,) = [item for item in detail_hist.links if isinstance(item, QuotationMemoLink)]
    assert q_link.revision_seq == 1 and q_link.is_current_revision is False

    counts.update(read=0, transaction=0, nested_read=0)
    ev_q_hist = resolve_memo_evidence(session, m_id, MemoTarget.quotation(q_split))
    assert counts == {"read": 1, "transaction": 0, "nested_read": 0}
    assert isinstance(ev_q_hist, QuotationEvidence)
    assert ev_q_hist.can_jump_to_document is False
    assert ev_q_hist.context.is_current_revision is False
    assert ev_q_hist.context.revision_seq == 1
    assert ev_q_hist.context.anchor == ev_q_cur.context.anchor
    assert ev_q_hist.context.text == ev_q_cur.context.text

    # Document evidence reflects the new current revision
    ev_doc = resolve_memo_evidence(session, m_id, MemoTarget.document(doc1))
    assert isinstance(ev_doc, DocumentEvidence)
    assert ev_doc == DocumentEvidence(doc1, "Entrevista 1", newer_rev_id, 2)

    # Code evidence returns full root-to-code path
    ev_code = resolve_memo_evidence(session, m_id, MemoTarget.code(grandchild))
    assert isinstance(ev_code, CodeEvidence)
    assert ev_code == CodeEvidence(grandchild, "Nieto", ("Raiz", "Subtema", "Nieto"), None, True)

    # Unlinked target refused with REFERENCE_NOT_FOUND(entity="memo_link")
    with pytest.raises(ValidationError) as unlinked:
        resolve_memo_evidence(session, m_id, MemoTarget.code(root_code))
    assert unlinked.value.code is ErrorCode.REFERENCE_NOT_FOUND and unlinked.value.detail == {"entity": "memo_link"}

    # Unknown memo refused with REFERENCE_NOT_FOUND(entity="memo")
    with pytest.raises(ValidationError) as no_memo:
        resolve_memo_evidence(session, MemoId(new_id()), MemoTarget.document(doc1))
    assert no_memo.value.code is ErrorCode.REFERENCE_NOT_FOUND and no_memo.value.detail == {"entity": "memo"}

    # get_memo never loads full revision rows (metadata-only sequence check)
    def forbid_revision_load(*_args: object, **_kwargs: object) -> Any:
        raise AssertionError("get_memo must stay metadata-only and never load revision text")

    from aspicioqda.storage import repo as storage_repo

    monkeypatch.setattr(storage_repo, "get_revision", forbid_revision_load)
    monkeypatch.setattr(storage_repo, "get_current_revision", forbid_revision_load)
    assert get_memo(session, m_id).memo_id == m_id
    monkeypatch.undo()

    # Tampered quotation snapshot fails closed in resolve_memo_evidence with IntegrityError(SNAPSHOT_MISMATCH)
    raw_write(project_path, ("UPDATE quotation SET text_snapshot = ? WHERE id = ?", ("XXXX", q_split)))
    with pytest.raises(IntegrityError) as tampered_snap:
        resolve_memo_evidence(session, m_id, MemoTarget.quotation(q_split))
    assert tampered_snap.value.code is ErrorCode.SNAPSHOT_MISMATCH

    # Damaged code hierarchy fails closed with IntegrityError(INVALID_STORED_RECORD, reason="code_hierarchy")
    raw_write(project_path, ("UPDATE code SET parent_id = ? WHERE id = ?", (grandchild, root_code)))
    with pytest.raises(IntegrityError) as damaged:
        resolve_memo_evidence(session, m_id, MemoTarget.code(grandchild))
    assert damaged.value.code is ErrorCode.INVALID_STORED_RECORD
    assert damaged.value.detail == {"entity": "code", "reason": "code_hierarchy"}


def test_memos_for_target_unknown_targets_and_invalid_memo_targets_refused(session: ProjectSession) -> None:
    for kind, target in (
        ("document", MemoTarget.document(DocumentId(new_id()))),
        ("quotation", MemoTarget.quotation(QuotationId(new_id()))),
        ("code", MemoTarget.code(CodeId(new_id()))),
    ):
        with pytest.raises(ValidationError) as missing:
            memos_for_target(session, target)
        assert missing.value.code is ErrorCode.REFERENCE_NOT_FOUND and missing.value.detail == {"entity": kind}

    with pytest.raises(ValidationError) as bad_kind:
        MemoTarget("other", DocumentId(new_id()))  # type: ignore[arg-type]
    assert bad_kind.value.detail == {"field": "target_kind", "reason": "unknown"}

    with pytest.raises(ValidationError) as bad_id:
        MemoTarget.document(DocumentId(new_id().upper()))
    assert bad_id.value.detail == {"field": "document_id", "reason": "id_format"}

    with pytest.raises(ValidationError) as bad_type:
        memos_for_target(session, object())  # type: ignore[arg-type]
    assert bad_type.value.detail == {"field": "target", "reason": "target_type"}


# --- independent read-only sqlite3 oracle & no-N+1 verification ----------------------------------------------------


def test_randomized_memo_graph_matches_independent_sqlite3_oracle_without_n_plus_1(
    session: ProjectSession, project_path: Path, write_source: WriteSource, monkeypatch: pytest.MonkeyPatch
) -> None:
    rng = random.Random(20261202)
    docs: list[DocumentId] = []
    quos: list[QuotationId] = []
    codes: list[CodeId] = []
    for idx in range(5):
        text = f"Documento {idx} con palabras alfa beta gamma delta epsilon.\n"
        doc_id = import_text_document(
            session, write_source(f"o{idx}.txt", text.encode()), name=f"Doc {idx}"
        ).document_id
        docs.append(doc_id)
        for start in (0, 10, 20):
            quos.append(create_quotation(session, doc_id, start, start + 5).quotation_id)
        codes.append(create_code(session, f"Codigo {idx}"))

    all_targets = [
        *(MemoTarget.document(d) for d in docs),
        *(MemoTarget.quotation(q) for q in quos),
        *(MemoTarget.code(c) for c in codes),
    ]
    memo_ids: list[MemoId] = []
    for idx in range(24):
        m_id = create_memo(session, f"Memo {idx:02d}", f"Cuerpo {idx}")
        memo_ids.append(m_id)
        if idx % 5 != 0:  # leave ~20% as unlinked project memos
            chosen = rng.sample(all_targets, k=rng.randint(1, 6))
            for target in chosen:
                link_memo(session, m_id, target)

    # Independent SQL oracle for list_memos
    expected_rows = oracle(
        project_path,
        "SELECT m.id, m.title,"
        " COALESCE(SUM(CASE WHEN ml.document_id IS NOT NULL THEN 1 ELSE 0 END), 0),"
        " COALESCE(SUM(CASE WHEN ml.quotation_id IS NOT NULL THEN 1 ELSE 0 END), 0),"
        " COALESCE(SUM(CASE WHEN ml.code_id IS NOT NULL THEN 1 ELSE 0 END), 0)"
        " FROM memo m LEFT JOIN memo_link ml ON ml.memo_id = m.id"
        " GROUP BY m.id ORDER BY m.created_at, m.id",
    )
    actual_summaries = list_memos(session)
    assert [
        (s.memo_id, s.title, s.document_links, s.quotation_links, s.code_links) for s in actual_summaries
    ] == expected_rows

    # Independent SQL oracle for every get_memo
    for m_id in memo_ids:
        detail = get_memo(session, m_id)
        sql_docs = [
            row[0]
            for row in oracle(
                project_path,
                "SELECT ml.document_id FROM memo_link ml JOIN document d ON d.id = ml.document_id"
                " WHERE ml.memo_id = ? ORDER BY d.created_at, d.id",
                (m_id,),
            )
        ]
        sql_quos = [
            row[0]
            for row in oracle(
                project_path,
                "SELECT ml.quotation_id FROM memo_link ml"
                " JOIN quotation q ON q.id = ml.quotation_id"
                " JOIN document d ON d.id = q.document_id"
                " WHERE ml.memo_id = ? ORDER BY d.created_at, d.id, q.start_cp, q.end_cp, q.id",
                (m_id,),
            )
        ]
        sql_codes = [
            row[0]
            for row in oracle(
                project_path,
                "SELECT ml.code_id FROM memo_link ml JOIN code c ON c.id = ml.code_id"
                " WHERE ml.memo_id = ? ORDER BY c.created_at, c.id",
                (m_id,),
            )
        ]
        actual_ids = [(link.target_kind, link.target_id) for link in detail.links]
        expected_ids = [
            *(("document", d) for d in sql_docs),
            *(("quotation", q) for q in sql_quos),
            *(("code", c) for c in sql_codes),
        ]
        assert actual_ids == expected_ids

    # Independent SQL oracle for memos_for_target
    col_for = {"document": "document_id", "quotation": "quotation_id", "code": "code_id"}
    for target in all_targets:
        sql_memos = [
            row[0]
            for row in oracle(
                project_path,
                f"SELECT m.id FROM memo m JOIN memo_link ml ON ml.memo_id = m.id"
                f" WHERE ml.{col_for[target.kind]} = ? ORDER BY m.created_at, m.id",
                (target.target_id,),
            )
        ]
        assert [m.memo_id for m in memos_for_target(session, target)] == sql_memos

    # Verify list_memos executes a constant number of SQL statements (zero N+1 per memo)
    sql_calls: list[str] = []
    from aspicioqda.storage.transaction import ReadTransaction

    real_query = ReadTransaction.query

    def counting_query(self: ReadTransaction, sql: str, params: tuple[Any, ...] = ()) -> Any:
        sql_calls.append(sql)
        return real_query(self, sql, params)

    monkeypatch.setattr(ReadTransaction, "query", counting_query)
    list_memos(session)
    assert len(sql_calls) == 2  # 1x count_memo_links_by_memo + 1x list_memos (constant, independent of 24 memos)


# --- privacy sentinel tests -----------------------------------------------------------------------------------------


def test_memo_errors_and_logs_never_leak_titles_bodies_names_or_corpus(
    session: ProjectSession, write_source: WriteSource, caplog: pytest.LogCaptureFixture
) -> None:
    doc_id = import_text_document(
        session, write_source("priv.txt", f"{SECRET_BODY} contenido.".encode()), name=SECRET_DOC
    ).document_id
    code_id = create_code(session, SECRET_CODE)
    memo_id = create_memo(session, SECRET_TITLE, SECRET_BODY, initial_link=MemoTarget.document(doc_id))
    detail = get_memo(session, memo_id)

    caplog.set_level(logging.DEBUG)
    errors: list[AppError] = []
    calls: tuple[Callable[[], object], ...] = (
        lambda: create_memo(session, SECRET_TITLE + "\x00", SECRET_BODY),
        lambda: create_memo(session, SECRET_TITLE, SECRET_BODY + "\ud800"),
        lambda: create_memo(session, SECRET_TITLE * 10, SECRET_BODY),
        lambda: link_memo(session, memo_id, MemoTarget.document(doc_id)),
        lambda: unlink_memo(session, memo_id, MemoTarget.code(code_id)),
        lambda: resolve_memo_evidence(session, memo_id, MemoTarget.code(code_id)),
        lambda: edit_memo(session, memo_id, expected=replace(detail, title="otro"), title=SECRET_TITLE, body="x"),
        lambda: delete_memo(session, memo_id, expected=replace(detail, body="otro")),
    )
    for call in calls:
        with pytest.raises(AppError) as caught:
            call()
        errors.append(caught.value)

    secrets = (SECRET_TITLE, SECRET_BODY, SECRET_DOC, SECRET_CODE, "Participante 14", "clinica central", "San Pedro")
    for err in errors:
        rendered = f"{err} {err!r} {dict(err.detail)!r}"
        for secret in secrets:
            assert secret not in rendered
    for secret in secrets:
        assert secret not in caplog.text
