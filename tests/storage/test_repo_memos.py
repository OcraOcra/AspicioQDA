"""Repository functions for memos, memo links and quotation comment updates (Stage A8.2; schema v3).

Plain SQL is the oracle. Application-level rules (title policy, backups, stale views, evidence resolution) are tested
in ``tests/app/test_memos.py`` and ``tests/app/test_quotation_comment.py``; here: what the repository itself guarantees.
"""

from typing import Any

import pytest

from aspicioqda.domain.digests import sha256_bytes, sha256_text
from aspicioqda.domain.errors import ErrorCode, InternalError, ValidationError
from aspicioqda.domain.ids import AuthorId, CodeId, CodingId, DocumentId, MemoId, QuotationId, RevisionId, new_id
from aspicioqda.domain.offsets import CodePoint, CpRange
from aspicioqda.domain.records import (
    Author,
    Code,
    Coding,
    Document,
    Memo,
    MemoLink,
    Quotation,
    SourceRevision,
    Timestamp,
)
from aspicioqda.storage import repo
from aspicioqda.storage.connection import ProjectStore
from aspicioqda.storage.transaction import WriteTransaction

A = AuthorId("0b4f6c1e-2d3a-4b5c-8d9e-0f1a2b3c4d5e")
T = Timestamp("2026-11-04T09:15:00.250Z")
T2 = Timestamp("2026-11-05T09:15:00.250Z")
T3 = Timestamp("2026-11-06T09:15:00.250Z")


def make_memo(title: str, body: str = "", *, at: Timestamp = T, memo_id: str | None = None) -> Memo:
    return Memo(MemoId(memo_id or new_id()), title, body, at, A, at, A)


def add_document_with_quotation(
    store: ProjectStore, name: str, text: str
) -> tuple[DocumentId, RevisionId, QuotationId]:
    doc = Document(DocumentId(new_id()), name, "", T, A, T, A)
    raw = text.encode("utf-8")
    rev = SourceRevision(
        RevisionId(new_id()),
        doc.id,
        1,
        raw,
        sha256_bytes(raw),
        f"{name}.txt",
        "txt",
        None,
        "utf-8",
        False,
        "none",
        text,
        sha256_text(text),
        len(text),
        True,
        T,
    )
    anchor = CpRange(rev.id, rev.text_sha256, CodePoint(0), CodePoint(min(5, len(text))))
    quo = Quotation(QuotationId(new_id()), doc.id, anchor, text[anchor.start : anchor.end], "", T, A, T, A)
    with store.transaction() as tx:
        repo.insert_document(tx, doc, rev)
        repo.insert_quotation(tx, quo)
    return doc.id, rev.id, quo.id


def add_code(store: ProjectStore, name: str) -> CodeId:
    code = Code(CodeId(new_id()), None, name, "#123456", "", True, T, A, T, A)
    with store.transaction() as tx:
        repo.insert_code(tx, code)
    return code.id


def query_rows(store: ProjectStore, sql: str, params: tuple[Any, ...] = ()) -> list[tuple[object, ...]]:
    with store.read() as read:
        return [tuple(r) for r in read.query(sql, params)]


def test_memo_crud_order_duplicate_titles_and_optimistic_concurrency(v1_store: ProjectStore) -> None:
    m2 = make_memo("Mismo t\u00edtulo", "cuerpo 2", at=T2)
    m1 = make_memo("Mismo t\u00edtulo", "  cuerpo 1\r\ncon cafe\u0301  ", at=T)
    with v1_store.transaction() as tx:
        repo.insert_memo(tx, m2)
        repo.insert_memo(tx, m1)  # duplicate title allowed (ADR-006)
    with pytest.raises(ValidationError) as dup_id, v1_store.transaction() as tx:
        repo.insert_memo(tx, m1)
    assert dup_id.value.code is ErrorCode.DUPLICATE_ENTITY and dup_id.value.detail == {"entity": "memo"}

    with v1_store.read() as read:
        assert repo.list_memos(read) == [m1, m2]  # ORDER BY created_at, id
        assert repo.get_memo(read, m1.id) == m1
        assert repo.get_memo(read, MemoId(new_id())) is None

    # Immutability check on created_at / created_by
    with v1_store.read() as read, pytest.raises(ValidationError) as imm:
        repo.check_memo_change(read, Memo(m1.id, "Nuevo", "x", T2, A, T2, A))
    assert imm.value.detail == {"field": "created_at", "reason": "immutable"}

    # Missing memo in update_memo -> REFERENCE_NOT_FOUND(entity="memo", reason="changed")
    ghost = make_memo("Fantasma")
    with pytest.raises(ValidationError) as missing, v1_store.transaction() as tx:
        repo.update_memo(tx, ghost, expected_modified_at=T)
    assert missing.value.code is ErrorCode.REFERENCE_NOT_FOUND
    assert missing.value.detail == {"entity": "memo", "reason": "changed"}

    # Valid update
    updated = Memo(m1.id, "Editado", "Cuerpo editado", T, A, T2, A)
    with v1_store.transaction() as tx:
        repo.update_memo(tx, updated, expected_modified_at=T)
    with v1_store.read() as read:
        assert repo.get_memo(read, m1.id) == updated

    # Stale expected_modified_at refused
    with pytest.raises(ValidationError) as stale, v1_store.transaction() as tx:
        repo.update_memo(tx, Memo(m1.id, "Tercero", "", T, A, T3, A), expected_modified_at=T)
    assert stale.value.code is ErrorCode.REFERENCE_NOT_FOUND
    assert stale.value.detail == {"entity": "memo", "reason": "changed"}


def test_memo_links_crud_indexes_batching_and_cascade(v1_store: ProjectStore) -> None:
    doc_id, _rev_id, quo_id = add_document_with_quotation(v1_store, "Doc1", "Hola mundo texto")
    code_id = add_code(v1_store, "Tema")
    m1 = make_memo("Memo 1", at=T)
    m2 = make_memo("Memo 2", at=T2)
    with v1_store.transaction() as tx:
        repo.insert_memo(tx, m1)
        repo.insert_memo(tx, m2)
        repo.insert_memo_link(tx, MemoLink(m1.id, doc_id, None, None, T, A))
        repo.insert_memo_link(tx, MemoLink(m1.id, None, quo_id, None, T, A))
        repo.insert_memo_link(tx, MemoLink(m1.id, None, None, code_id, T, A))
        repo.insert_memo_link(tx, MemoLink(m2.id, doc_id, None, None, T2, A))

    # Duplicate link refused with DUPLICATE_ENTITY
    with pytest.raises(ValidationError) as dup, v1_store.transaction() as tx:
        repo.insert_memo_link(tx, MemoLink(m1.id, doc_id, None, None, T2, A))
    assert dup.value.code is ErrorCode.DUPLICATE_ENTITY and dup.value.detail == {"entity": "memo_link"}
    assert set(dup.value.entity_ids) == {m1.id, doc_id}

    # Missing memo / missing target refused
    with pytest.raises(ValidationError) as no_memo, v1_store.transaction() as tx:
        repo.insert_memo_link(tx, MemoLink(MemoId(new_id()), doc_id, None, None, T, A))
    assert no_memo.value.code is ErrorCode.REFERENCE_NOT_FOUND and no_memo.value.detail == {"entity": "memo"}

    for kind, bad_link in (
        ("document", MemoLink(m1.id, DocumentId(new_id()), None, None, T, A)),
        ("quotation", MemoLink(m1.id, None, QuotationId(new_id()), None, T, A)),
        ("code", MemoLink(m1.id, None, None, CodeId(new_id()), T, A)),
    ):
        with pytest.raises(ValidationError) as no_target, v1_store.transaction() as tx:
            repo.insert_memo_link(tx, bad_link)
        assert no_target.value.code is ErrorCode.REFERENCE_NOT_FOUND and no_target.value.detail == {"entity": kind}

    # Reverse lookups, counts, and index usage verification
    with v1_store.read() as read:
        assert [m.id for m in repo.list_memos_for_document(read, doc_id)] == [m1.id, m2.id]
        assert [m.id for m in repo.list_memos_for_quotation(read, quo_id)] == [m1.id]
        assert [m.id for m in repo.list_memos_for_code(read, code_id)] == [m1.id]
        counts = repo.count_memo_links_by_memo(read)
        assert counts[m1.id] == repo.MemoLinkCounts(1, 1, 1) and counts[m1.id].total == 3
        assert counts[m2.id] == repo.MemoLinkCounts(1, 0, 0) and counts[m2.id].total == 1
        assert repo.list_links_for_memos(read, [m1.id, m2.id], chunk=1) == repo.list_links_for_memos(
            read, [m1.id, m2.id]
        )
        # Verify indexes are used by SQLite's query planner
        plan_memo = " ".join(
            str(r[3]) for r in read.query("EXPLAIN QUERY PLAN SELECT * FROM memo_link WHERE memo_id = ?", (m1.id,))
        )
        plan_doc = " ".join(
            str(r[3])
            for r in read.query(
                "EXPLAIN QUERY PLAN SELECT m.id FROM memo m JOIN memo_link ml ON ml.memo_id = m.id"
                " WHERE ml.document_id = ?",
                (doc_id,),
            )
        )
        plan_quo = " ".join(
            str(r[3])
            for r in read.query(
                "EXPLAIN QUERY PLAN SELECT m.id FROM memo m JOIN memo_link ml ON ml.memo_id = m.id"
                " WHERE ml.quotation_id = ?",
                (quo_id,),
            )
        )
        plan_code = " ".join(
            str(r[3])
            for r in read.query(
                "EXPLAIN QUERY PLAN SELECT m.id FROM memo m JOIN memo_link ml ON ml.memo_id = m.id"
                " WHERE ml.code_id = ?",
                (code_id,),
            )
        )
        assert "memo_link_by_memo" in plan_memo
        assert "memo_link_by_document" in plan_doc
        assert "memo_link_by_quotation" in plan_quo
        assert "memo_link_by_code" in plan_code

    # ON DELETE RESTRICT blocks bare SQL DELETE on linked document, quotation, and code
    for sql, target_id in (
        ("DELETE FROM document WHERE id = ?", doc_id),
        ("DELETE FROM quotation WHERE id = ?", quo_id),
        ("DELETE FROM code WHERE id = ?", code_id),
    ):
        with pytest.raises(ValidationError) as restricted, v1_store.transaction() as tx:
            tx.execute(sql, (target_id,))
        assert restricted.value.code is ErrorCode.CONSTRAINT_VIOLATION

    # delete_memo_link removes only that single link
    with v1_store.transaction() as tx:
        repo.delete_memo_link(tx, m1.id, "code", code_id)
    with pytest.raises(ValidationError) as missing_link, v1_store.transaction() as tx:
        repo.delete_memo_link(tx, m1.id, "code", code_id)
    assert missing_link.value.code is ErrorCode.REFERENCE_NOT_FOUND and missing_link.value.detail == {
        "entity": "memo_link"
    }
    with pytest.raises(ValidationError) as missing_m, v1_store.transaction() as tx:
        repo.delete_memo_link(tx, MemoId(new_id()), "document", doc_id)
    assert missing_m.value.code is ErrorCode.REFERENCE_NOT_FOUND and missing_m.value.detail == {"entity": "memo"}

    # delete_memo checks expected_modified_at & expected_links, cascades m1's links only, preserves m2 & targets
    with pytest.raises(ValidationError) as bad_count, v1_store.transaction() as tx:
        repo.delete_memo(tx, m1.id, expected_modified_at=T, expected_links=3)  # now has 2 links
    assert bad_count.value.detail == {"entity": "memo", "reason": "changed"}

    with v1_store.transaction() as tx:
        deleted_links = repo.delete_memo(tx, m1.id, expected_modified_at=T, expected_links=2)
    assert deleted_links == 2
    with v1_store.read() as read:
        assert repo.get_memo(read, m1.id) is None
        assert repo.get_memo(read, m2.id) == m2
        assert len(repo.list_links_for_memo(read, m2.id)) == 1
        assert repo.get_document(read, doc_id) is not None
        assert repo.get_quotation(read, quo_id) is not None
        assert repo.get_code(read, code_id) is not None


def test_list_links_for_memos_chunks_beyond_query_chunk_boundary(v1_store: ProjectStore) -> None:
    doc_id, _rev_id, _quo_id = add_document_with_quotation(v1_store, "BatchDoc", "Texto de prueba")
    memo_ids: list[MemoId] = []
    with v1_store.transaction() as tx:
        for idx in range(repo.QUERY_CHUNK + 25):
            m = make_memo(f"Memo {idx}", at=T)
            repo.insert_memo(tx, m)
            memo_ids.append(m.id)
            if idx % 3 == 0:
                repo.insert_memo_link(tx, MemoLink(m.id, doc_id, None, None, T, A))
    with v1_store.read() as read:
        default_chunked = repo.list_links_for_memos(read, memo_ids)
        small_chunked = repo.list_links_for_memos(read, memo_ids, chunk=17)
        assert default_chunked == small_chunked
        assert len(default_chunked) == len([i for i in range(repo.QUERY_CHUNK + 25) if i % 3 == 0])


def test_update_quotation_comment_updates_only_comment_and_modified_metadata(v1_store: ProjectStore) -> None:
    _doc_id, _rev_id, quo_id = add_document_with_quotation(v1_store, "DocQ", "Texto de la cita completa")
    code_id = add_code(v1_store, "CodigoQ")
    author2 = Author(AuthorId(new_id()), "Segunda autora")
    coding = Coding(CodingId(new_id()), quo_id, code_id, T, A)
    with v1_store.transaction() as tx:
        repo.insert_author(tx, author2)
        repo.insert_coding(tx, coding)

    before_row = query_rows(
        v1_store,
        "SELECT id, document_id, revision_id, revision_text_sha256, start_cp, end_cp, text_snapshot,"
        " created_at, created_by FROM quotation WHERE id = ?",
        (quo_id,),
    )
    before_codings = query_rows(v1_store, "SELECT id, quotation_id, code_id, created_at, created_by FROM coding")

    new_comment = "  Nota con cafe\u0301\r\ny \U0001f469\u200d\U0001f4bb  "
    with v1_store.transaction() as tx:
        repo.update_quotation_comment(
            tx, quo_id, comment=new_comment, modified_at=T2, modified_by=author2.id, expected_modified_at=T
        )

    after_row = query_rows(
        v1_store,
        "SELECT id, document_id, revision_id, revision_text_sha256, start_cp, end_cp, text_snapshot,"
        " created_at, created_by FROM quotation WHERE id = ?",
        (quo_id,),
    )
    after_codings = query_rows(v1_store, "SELECT id, quotation_id, code_id, created_at, created_by FROM coding")
    assert after_row == before_row
    assert after_codings == before_codings
    assert query_rows(v1_store, "SELECT comment, modified_at, modified_by FROM quotation WHERE id = ?", (quo_id,)) == [
        (new_comment, T2, author2.id)
    ]

    # Stale expected_modified_at refused
    with pytest.raises(ValidationError) as stale, v1_store.transaction() as tx:
        repo.update_quotation_comment(tx, quo_id, comment="Otro", modified_at=T3, modified_by=A, expected_modified_at=T)
    assert stale.value.code is ErrorCode.REFERENCE_NOT_FOUND
    assert stale.value.detail == {"entity": "quotation", "reason": "changed"}

    # NUL / surrogate refused
    for bad, reason in (("mal\x00texto", "nul_character"), ("mal\ud800texto", "lone_surrogate")):
        with pytest.raises(ValidationError) as invalid, v1_store.transaction() as tx:
            repo.update_quotation_comment(
                tx, quo_id, comment=bad, modified_at=T3, modified_by=A, expected_modified_at=T2
            )
        assert invalid.value.code is ErrorCode.INVALID_TEXT_VALUE
        assert invalid.value.detail == {"field": "comment", "reason": reason}


def test_repo_memo_writes_refuse_read_transactions(v1_store: ProjectStore) -> None:
    m = make_memo("Solo lectura")
    with v1_store.read() as read:
        read_as_tx: WriteTransaction = read  # type: ignore[assignment]
        for action in (
            lambda: repo.insert_memo(read_as_tx, m),
            lambda: repo.update_memo(read_as_tx, m, expected_modified_at=T),
            lambda: repo.delete_memo(read_as_tx, m.id, expected_modified_at=T, expected_links=0),
            lambda: repo.insert_memo_link(read_as_tx, MemoLink(m.id, DocumentId(new_id()), None, None, T, A)),
            lambda: repo.delete_memo_link(read_as_tx, m.id, "document", DocumentId(new_id())),
            lambda: repo.update_quotation_comment(
                read_as_tx, QuotationId(new_id()), comment="x", modified_at=T2, modified_by=A, expected_modified_at=T
            ),
        ):
            with pytest.raises(InternalError) as caught:
                action()
            assert caught.value.code is ErrorCode.WRITE_IN_READ_TRANSACTION
