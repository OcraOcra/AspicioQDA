"""Quotation comment editing (Stage A8.2): ``edit_quotation_comment`` and ``QuotationView.modified_at``.

Synthetic data only, under pytest's ``tmp_path``. Covers additive vs destructive backup policy, optimistic concurrency,
exact Unicode fidelity, column/coding preservation, reopen survival, A9.4 ``ShownRetrieval`` staleness detection,
single-transaction enforcement and privacy. Qt-free.
"""

import logging
import sqlite3
import time
import unicodedata
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from aspicioqda.app.commands import (
    QuotationCommentChange,
    apply_code,
    create_code,
    create_quotation,
    edit_quotation_comment,
    import_text_document,
)
from aspicioqda.app.queries import QuotationView, coded_quotations, quotations_by_document
from aspicioqda.app.retrieval import retrieve_by_code
from aspicioqda.app.retrieval_export import retrieval_export, shown_retrieval
from aspicioqda.app.session import BackupOutcome, ProjectSession, SessionOpened
from aspicioqda.domain.errors import AppError, ErrorCode, StorageError, ValidationError
from aspicioqda.domain.ids import QuotationId, new_id
from aspicioqda.domain.retrieval_filter import EMPTY_RETRIEVAL_FILTER
from aspicioqda.storage.backup import backup_folder_for
from aspicioqda.storage.connection import ProjectStore

type WriteSource = Callable[[str, bytes], Path]

NFC = "Comentario caf\u00e9"
NFD = "Comentario cafe\u0301"
ZWJ = "\U0001f469\u200d\U0001f4bb"
ASTRAL = "\U0001f600"
SECRET_COMMENT = "Observacion reservada sobre la participante 21"
SECRET_TEXT = "Texto confidencial de entrevista clinica 21"


def oracle(path: Path, sql: str, params: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        return list(conn.execute(sql, params).fetchall())
    finally:
        conn.close()


def reopen(path: Path) -> ProjectSession:
    opened = ProjectSession.open(path)
    assert isinstance(opened, SessionOpened), opened
    return opened.session


def backup_file_count(project_path: Path) -> int:
    folder = backup_folder_for(project_path)
    return len(list(folder.glob("*"))) if folder.exists() else 0


def spy_writes(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    calls: list[int] = []
    real_tx = ProjectStore.transaction

    @contextmanager
    def tracked_tx(self: ProjectStore) -> Any:
        calls.append(1)
        with real_tx(self) as handle:
            yield handle

    monkeypatch.setattr(ProjectStore, "transaction", tracked_tx)
    return calls


def test_edit_quotation_comment_backup_policy_unicode_preservation_and_reopen(
    session: ProjectSession, project_path: Path, write_source: WriteSource, monkeypatch: pytest.MonkeyPatch
) -> None:
    text = f"Inicio cafe\u0301 {ASTRAL} {ZWJ} final\n"
    doc_id = import_text_document(session, write_source("c.txt", text.encode()), name="Entrevista").document_id
    cafe_pos = text.index("cafe\u0301")
    # Split-cluster quotation ending between 'e' and U+0301
    q_id = create_quotation(session, doc_id, cafe_pos, cafe_pos + 4).quotation_id
    code_id = create_code(session, "Tema")
    apply_code(session, q_id, code_id)

    (view0,) = quotations_by_document(session, doc_id)
    assert view0.comment == "" and view0.modified_at != ""

    immutable_before = oracle(
        project_path,
        "SELECT id, document_id, revision_id, revision_text_sha256, start_cp, end_cp, text_snapshot,"
        " created_at, created_by FROM quotation WHERE id = ?",
        (q_id,),
    )
    codings_before = oracle(project_path, "SELECT id, quotation_id, code_id, created_at, created_by FROM coding")
    backups_before = backup_file_count(project_path)

    # No-op ("" -> "") takes zero backup and opens zero write transactions
    writes = spy_writes(monkeypatch)
    noop = edit_quotation_comment(session, q_id, expected=view0, comment="")
    assert noop == QuotationCommentChange(q_id, changed=False, backup=None)
    assert len(writes) == 0 and backup_file_count(project_path) == backups_before

    # Additive: empty -> non-empty takes NO backup, writes in 1 transaction, preserves Unicode verbatim
    first_comment = f"  {NFD}\r\n{NFC} {ASTRAL} {ZWJ}  "
    time.sleep(0.003)
    added = edit_quotation_comment(session, q_id, expected=view0, comment=first_comment)
    assert added == QuotationCommentChange(q_id, changed=True, backup=None)
    assert len(writes) == 1 and backup_file_count(project_path) == backups_before

    (view1,) = quotations_by_document(session, doc_id)
    assert view1.comment == first_comment
    assert not unicodedata.is_normalized("NFC", view1.comment)
    assert view1.modified_at != view0.modified_at

    # Overwriting non-empty comment takes mandatory pre-destructive backup
    writes.clear()
    time.sleep(0.003)
    replaced = edit_quotation_comment(session, q_id, expected=view1, comment="Segundo comentario\ncon salto")
    assert replaced.changed is True and replaced.backup in {BackupOutcome.CREATED, BackupOutcome.REUSED}
    assert len(writes) == 1
    (view2,) = quotations_by_document(session, doc_id)
    assert view2.comment == "Segundo comentario\ncon salto"

    # Clearing non-empty comment -> "" also takes mandatory pre-destructive backup
    writes.clear()
    time.sleep(0.003)
    cleared = edit_quotation_comment(session, q_id, expected=view2, comment="")
    assert cleared.changed is True and cleared.backup in {BackupOutcome.CREATED, BackupOutcome.REUSED}
    assert len(writes) == 1
    (view3,) = quotations_by_document(session, doc_id)
    assert view3.comment == ""

    # Assign again and verify reopen survival (MVP_SCOPE §4.2)
    time.sleep(0.003)
    edit_quotation_comment(session, q_id, expected=view3, comment=first_comment)
    (view4,) = quotations_by_document(session, doc_id)

    # All non-comment/non-modified columns and codings stay identical
    assert (
        oracle(
            project_path,
            "SELECT id, document_id, revision_id, revision_text_sha256, start_cp, end_cp, text_snapshot,"
            " created_at, created_by FROM quotation WHERE id = ?",
            (q_id,),
        )
        == immutable_before
    )
    assert (
        oracle(project_path, "SELECT id, quotation_id, code_id, created_at, created_by FROM coding") == codings_before
    )

    session.close()
    reopened = reopen(project_path)
    try:
        (reopened_view,) = quotations_by_document(reopened, doc_id)
        assert reopened_view == view4
        assert coded_quotations(reopened, code_id) == (view4,)
    finally:
        reopened.close()


def test_edit_quotation_comment_stale_view_backup_failure_and_invalid_values(
    session: ProjectSession, project_path: Path, write_source: WriteSource, monkeypatch: pytest.MonkeyPatch
) -> None:
    doc_id = import_text_document(session, write_source("s.txt", b"Alfa beta gamma delta"), name="Doc").document_id
    q_id = create_quotation(session, doc_id, 0, 9, comment="Original").quotation_id
    (view,) = quotations_by_document(session, doc_id)
    backups_before = backup_file_count(project_path)

    # Stale expected views refused BEFORE backup or write
    stale_views: tuple[QuotationView, ...] = (
        replace(view, comment="Otro"),
        replace(view, modified_at="2020-01-01T00:00:00.000Z"),
        replace(view, comment="Otro", modified_at=""),  # default empty modified_at still catches stale comment
        replace(view, start=view.start + 1),  # type: ignore[arg-type]
        replace(view, text_snapshot="xxxxxxxxx"),
        replace(view, quotation_id=QuotationId(new_id())),
    )
    writes = spy_writes(monkeypatch)
    for bad_expected in stale_views:
        with pytest.raises(ValidationError) as stale:
            edit_quotation_comment(session, q_id, expected=bad_expected, comment="Nuevo")
        assert stale.value.code is ErrorCode.REFERENCE_NOT_FOUND
        assert stale.value.detail == {"entity": "quotation", "reason": "changed"}
    # Unknown quotation id
    with pytest.raises(ValidationError) as missing:
        edit_quotation_comment(session, QuotationId(new_id()), expected=view, comment="Nuevo")
    assert missing.value.code is ErrorCode.REFERENCE_NOT_FOUND
    assert missing.value.detail == {"entity": "quotation", "reason": "changed"}
    assert len(writes) == 0 and backup_file_count(project_path) == backups_before

    # Invalid comment inputs refused before backup or write
    for bad_comment, reason in (
        ("a\x00b", "nul_character"),
        ("a\ud800b", "lone_surrogate"),
        (123, "not_text"),
    ):
        with pytest.raises(ValidationError) as invalid:
            edit_quotation_comment(session, q_id, expected=view, comment=bad_comment)  # type: ignore[arg-type]
        assert invalid.value.code is ErrorCode.INVALID_TEXT_VALUE
        assert invalid.value.detail == {"field": "comment", "reason": reason}

    # Backup failure refuses destructive edit and leaves DB unchanged
    def fail_backup(_self: ProjectSession) -> BackupOutcome:
        raise StorageError(ErrorCode.DISK_FULL)

    monkeypatch.setattr(ProjectSession, "ensure_pre_destructive_backup", fail_backup)
    with pytest.raises(StorageError) as b_err:
        edit_quotation_comment(session, q_id, expected=view, comment="Sobrescrito")
    assert b_err.value.code is ErrorCode.DISK_FULL and b_err.value.detail == {"reason": "pre_change_backup"}
    assert quotations_by_document(session, doc_id)[0].comment == "Original"
    monkeypatch.undo()

    # Expected view with empty modified_at succeeds when all other fields including comment match stored
    legacy_view = replace(view, modified_at="")
    changed = edit_quotation_comment(session, q_id, expected=legacy_view, comment="Actualizado")
    assert changed.changed is True
    assert quotations_by_document(session, doc_id)[0].comment == "Actualizado"


def test_a94_shown_retrieval_detects_edited_quotation_comment_as_stale(
    session: ProjectSession, write_source: WriteSource
) -> None:
    doc_id = import_text_document(
        session, write_source("r.txt", b"Pasaje de prueba codificado."), name="Doc"
    ).document_id
    q_id = create_quotation(session, doc_id, 0, 16, comment="Nota inicial").quotation_id
    code_id = create_code(session, "Tema")
    apply_code(session, q_id, code_id)

    retrieval_before = retrieve_by_code(session, code_id, False)
    shown = shown_retrieval(retrieval_before, EMPTY_RETRIEVAL_FILTER, False)

    # Edit the quotation's comment
    (view,) = quotations_by_document(session, doc_id)
    time.sleep(0.003)
    edit_quotation_comment(session, q_id, expected=view, comment="Nota modificada")

    # A9.4 retrieval_export must refuse the stale ShownRetrieval
    with pytest.raises(ValidationError) as stale:
        retrieval_export(session, shown)
    assert stale.value.code is ErrorCode.CONSTRAINT_VIOLATION
    assert stale.value.detail == {"field": "retrieval_export", "reason": "retrieval_changed"}

    # After refreshing retrieval, export succeeds with the new comment
    retrieval_after = retrieve_by_code(session, code_id, False)
    exported = retrieval_export(session, shown_retrieval(retrieval_after, EMPTY_RETRIEVAL_FILTER, False))
    assert exported.documents[0].quotations[0].comment == "Nota modificada"


def test_edit_quotation_comment_errors_and_logs_are_content_free(
    session: ProjectSession, write_source: WriteSource, caplog: pytest.LogCaptureFixture
) -> None:
    doc_id = import_text_document(session, write_source("p.txt", SECRET_TEXT.encode()), name="Privado").document_id
    q_id = create_quotation(session, doc_id, 0, 18, comment=SECRET_COMMENT).quotation_id
    (view,) = quotations_by_document(session, doc_id)

    caplog.set_level(logging.DEBUG)
    errors: list[AppError] = []
    calls: tuple[Callable[[], object], ...] = (
        lambda: edit_quotation_comment(session, q_id, expected=view, comment=SECRET_COMMENT + "\x00"),
        lambda: edit_quotation_comment(session, q_id, expected=view, comment=SECRET_COMMENT + "\ud800"),
        lambda: edit_quotation_comment(
            session, q_id, expected=replace(view, comment="distinto"), comment=SECRET_COMMENT
        ),
    )
    for call in calls:
        with pytest.raises(AppError) as caught:
            call()
        errors.append(caught.value)

    for err in errors:
        rendered = f"{err} {err!r} {dict(err.detail)!r}"
        assert SECRET_COMMENT not in rendered and SECRET_TEXT not in rendered and "participante 21" not in rendered
    assert SECRET_COMMENT not in caplog.text and SECRET_TEXT not in caplog.text
