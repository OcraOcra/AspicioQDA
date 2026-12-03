"""Batch current-revision readers for search (Stage A10.2): metadata, canonical text, chunking, integrity, authorizer.

Synthetic data only. Verifies ``list_current_revision_metas`` and ``list_current_revision_texts`` in ``storage.repo``.
"""

import re
import sqlite3
from collections.abc import Iterator
from typing import Any

import pytest

from aspicioqda.domain.digests import sha256_bytes, sha256_text
from aspicioqda.domain.errors import ErrorCode, IntegrityError, InternalError
from aspicioqda.domain.ids import AuthorId, DocumentId, RevisionId, new_id
from aspicioqda.domain.records import Document, SourceRevision, Timestamp
from aspicioqda.storage import repo
from aspicioqda.storage.connection import ProjectStore
from aspicioqda.storage.transaction import ReadTransaction

A = AuthorId("0b4f6c1e-2d3a-4b5c-8d9e-0f1a2b3c4d5e")
T = Timestamp("2026-11-04T09:15:00.250Z")
SECRET_MARKER = "CONFIDENCIAL-PARTICIPANTE-7-SECRETO"


@pytest.fixture
def store(v1_store: ProjectStore) -> Iterator[ProjectStore]:
    yield v1_store


def _make_doc_and_rev(text: str, *, name: str = "Entrevista", seq: int = 1) -> tuple[Document, SourceRevision]:
    doc = Document(DocumentId(new_id()), name, "", T, A, T, A)
    raw = text.encode("utf-8")
    rev = SourceRevision(
        id=RevisionId(new_id()),
        document_id=doc.id,
        seq=seq,
        original_bytes=raw,
        original_sha256=sha256_bytes(raw),
        original_filename="entrevista.txt",
        source_format="txt",
        extractor_version=None,
        encoding="utf-8",
        had_bom=False,
        eol_style="LF" if "\n" in text else "none",
        text=text,
        text_sha256=sha256_text(text),
        cp_length=len(text),
        nfc_stable=True,
        created_at=T,
    )
    return doc, rev


def _add_doc(store: ProjectStore, text: str, *, name: str = "Entrevista") -> SourceRevision:
    doc, rev = _make_doc_and_rev(text, name=name)
    with store.transaction() as tx:
        repo.insert_document(tx, doc, rev)
    return rev


def _add_revision_seq(store: ProjectStore, base: SourceRevision, text: str, seq: int) -> SourceRevision:
    raw = text.encode("utf-8")
    newer = SourceRevision(
        id=RevisionId(new_id()),
        document_id=base.document_id,
        seq=seq,
        original_bytes=raw,
        original_sha256=sha256_bytes(raw),
        original_filename=base.original_filename,
        source_format=base.source_format,
        extractor_version=base.extractor_version,
        encoding=base.encoding,
        had_bom=base.had_bom,
        eol_style="LF" if "\n" in text else "none",
        text=text,
        text_sha256=sha256_text(text),
        cp_length=len(text),
        nfc_stable=True,
        created_at=T,
    )
    with store.transaction() as tx:
        tx.execute(
            "INSERT INTO source_revision SELECT ?, document_id, ?, ?, ?, original_filename, source_format,"
            " extractor_version, encoding, had_bom, eol_style, ?, ?, ?, nfc_stable, created_at"
            " FROM source_revision WHERE id = ?",
            (
                newer.id,
                seq,
                newer.original_bytes,
                newer.original_sha256,
                newer.text,
                newer.text_sha256,
                newer.cp_length,
                base.id,
            ),
        )
    return newer


def _raw_execute(store: ProjectStore, sql: str, params: tuple[Any, ...] = ()) -> None:
    path = store.path
    assert path is not None
    conn = sqlite3.connect(path, autocommit=True)
    try:
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute(sql, params)
    finally:
        conn.close()


def test_empty_duplicate_and_unknown_document_ids(store: ProjectStore, monkeypatch: pytest.MonkeyPatch) -> None:
    rev1 = _add_doc(store, "Caf\u00e9 y educaci\u00f3n\n")
    rev2 = _add_doc(store, "Segundo documento \U0001f6b2")
    unknown = DocumentId(new_id())

    queries: list[str] = []
    real_query = ReadTransaction.query

    def spy(self: ReadTransaction, sql: str, parameters: Any = ()) -> Any:
        queries.append(sql)
        return real_query(self, sql, parameters)

    monkeypatch.setattr(ReadTransaction, "query", spy)
    with store.read() as read:
        assert repo.list_current_revision_metas(read, []) == {}
        assert repo.list_current_revision_texts(read, []) == {}
        assert queries == []

        metas = repo.list_current_revision_metas(read, [rev1.document_id, rev1.document_id, unknown, rev2.document_id])
        texts = repo.list_current_revision_texts(read, [rev2.document_id, unknown, rev1.document_id, rev2.document_id])

    assert metas == {
        rev1.document_id: repo.CurrentRevisionMeta(rev1.document_id, rev1.id, 1, rev1.text_sha256, rev1.cp_length),
        rev2.document_id: repo.CurrentRevisionMeta(rev2.document_id, rev2.id, 1, rev2.text_sha256, rev2.cp_length),
    }
    assert texts == {
        rev1.document_id: repo.CurrentRevisionTextRow(
            rev1.document_id, rev1.id, 1, rev1.text, rev1.text_sha256, rev1.cp_length
        ),
        rev2.document_id: repo.CurrentRevisionTextRow(
            rev2.document_id, rev2.id, 1, rev2.text, rev2.text_sha256, rev2.cp_length
        ),
    }
    assert unknown not in metas and unknown not in texts
    assert len(queries) == 2

    # Frozen and slotted DTOs
    with pytest.raises(AttributeError):
        metas[rev1.document_id].seq = 99  # type: ignore[misc]
    with pytest.raises(AttributeError):
        texts[rev1.document_id].text = "otro"  # type: ignore[misc]


def test_chunk_override_and_450_documents_crossing_query_chunk(
    store: ProjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    docs: list[tuple[Document, SourceRevision]] = [
        _make_doc_and_rev(f"Documento sint\u00e9tico {i} caf\u00e9", name=f"Doc {i:03d}") for i in range(450)
    ]
    with store.transaction() as tx:
        for doc, rev in docs:
            repo.insert_document(tx, doc, rev)

    all_ids = [doc.id for doc, _ in docs]
    queries: list[tuple[str, int]] = []
    real_query = ReadTransaction.query

    def spy(self: ReadTransaction, sql: str, parameters: Any = ()) -> Any:
        queries.append((sql, len(parameters)))
        return real_query(self, sql, parameters)

    monkeypatch.setattr(ReadTransaction, "query", spy)
    with store.read() as read:
        metas_default = repo.list_current_revision_metas(read, all_ids)
        texts_default = repo.list_current_revision_texts(read, all_ids)
        small_ids = all_ids[:5]
        metas_chunk2 = repo.list_current_revision_metas(read, small_ids, chunk=2)
        texts_chunk2 = repo.list_current_revision_texts(read, small_ids, chunk=2)

    assert len(metas_default) == 450
    assert len(texts_default) == 450
    for doc, rev in docs:
        assert metas_default[doc.id] == repo.CurrentRevisionMeta(doc.id, rev.id, 1, rev.text_sha256, rev.cp_length)
        assert texts_default[doc.id] == repo.CurrentRevisionTextRow(
            doc.id, rev.id, 1, rev.text, rev.text_sha256, rev.cp_length
        )
    assert metas_chunk2 == {doc_id: metas_default[doc_id] for doc_id in small_ids}
    assert texts_chunk2 == {doc_id: texts_default[doc_id] for doc_id in small_ids}

    # 450 IDs with QUERY_CHUNK=400 -> 2 chunks (400, 50) each; 5 IDs with chunk=2 -> 3 chunks (2, 2, 1) each.
    assert [count for _, count in queries] == [400, 50, 400, 50, 2, 2, 1, 2, 2, 1]


def test_historical_revisions_are_excluded_even_when_out_of_order(store: ProjectStore) -> None:
    rev1 = _add_doc(store, "Texto hist\u00f3rico uno")
    rev3 = _add_revision_seq(store, rev1, "Texto actual tres", seq=3)
    _add_revision_seq(store, rev1, "Texto intermedio dos", seq=2)
    other = _add_doc(store, "Unica revisi\u00f3n")

    # Tamper historical rev1 text (keeping cp_length so CHECK passes): reading current revision must stay unaffected.
    _raw_execute(store, "UPDATE source_revision SET text = ? WHERE id = ?", ("X" * rev1.cp_length, rev1.id))

    with store.read() as read:
        metas = repo.list_current_revision_metas(read, [rev1.document_id, other.document_id])
        texts = repo.list_current_revision_texts(read, [rev1.document_id, other.document_id])

    assert metas[rev1.document_id] == repo.CurrentRevisionMeta(
        rev1.document_id, rev3.id, 3, rev3.text_sha256, rev3.cp_length
    )
    assert texts[rev1.document_id] == repo.CurrentRevisionTextRow(
        rev1.document_id, rev3.id, 3, "Texto actual tres", rev3.text_sha256, len("Texto actual tres")
    )
    assert metas[other.document_id].seq == 1
    assert texts[other.document_id].text == "Unica revisi\u00f3n"


def test_authorizer_proves_meta_skips_text_and_original_bytes_and_texts_skips_original_bytes(
    store: ProjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    rev = _add_doc(store, "Contenido de prueba \U0001f6b2")
    path = store.path
    assert path is not None
    digest_before = sha256_bytes(path.read_bytes())

    captured_sql: list[tuple[str, tuple[Any, ...]]] = []
    real_query = ReadTransaction.query

    def spy(self: ReadTransaction, sql: str, parameters: Any = ()) -> Any:
        captured_sql.append((sql, tuple(parameters)))
        return real_query(self, sql, parameters)

    monkeypatch.setattr(ReadTransaction, "query", spy)
    with store.read() as read:
        repo.list_current_revision_metas(read, [rev.document_id])
        repo.list_current_revision_texts(read, [rev.document_id])
    monkeypatch.undo()

    assert len(captured_sql) == 2
    meta_sql, meta_params = captured_sql[0]
    text_sql, text_params = captured_sql[1]

    assert not re.search(r"\b(text|original_bytes|original_sha256)\b", meta_sql)
    assert not re.search(r"\b(original_bytes|original_sha256)\b", text_sql)

    def inspect_plan(sql: str, params: tuple[Any, ...]) -> tuple[set[str], set[str]]:
        view_cols: set[str] = set()

        def authorizer(action: int, arg1: str | None, arg2: str | None, db: str | None, source: str | None) -> int:
            if action == sqlite3.SQLITE_READ and arg1 == "current_revision" and arg2 is not None:
                view_cols.add(arg2)
            return sqlite3.SQLITE_OK

        conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
        try:
            col_names = {int(row[0]): str(row[1]) for row in conn.execute("PRAGMA table_info(source_revision)")}
            vdbe_cols = {
                col_names[int(op[3])]
                for op in conn.execute("EXPLAIN " + sql, params).fetchall()
                if op[1] == "Column" and int(op[3]) in col_names
            }
            conn.set_authorizer(authorizer)
            conn.execute(sql, params).fetchall()
        finally:
            conn.close()
        return view_cols, vdbe_cols

    meta_view_cols, meta_vdbe_cols = inspect_plan(meta_sql, meta_params)
    text_view_cols, text_vdbe_cols = inspect_plan(text_sql, text_params)

    assert meta_view_cols == {"document_id", "id", "seq", "text_sha256", "cp_length"}
    assert "text" not in meta_vdbe_cols and "original_bytes" not in meta_vdbe_cols
    assert text_view_cols == {"document_id", "id", "seq", "text", "text_sha256", "cp_length"}
    assert "original_bytes" not in text_vdbe_cols and "text" in text_vdbe_cols
    assert sha256_bytes(path.read_bytes()) == digest_before


def test_tampered_text_digest_fails_closed_content_free(store: ProjectStore) -> None:
    rev = _add_doc(store, SECRET_MARKER)
    tampered = "X" * len(SECRET_MARKER)
    _raw_execute(store, "UPDATE source_revision SET text = ? WHERE id = ?", (tampered, rev.id))

    with store.read() as read:
        # Metadata reader still reads metadata cleanly (no text read).
        meta = repo.list_current_revision_metas(read, [rev.document_id])[rev.document_id]
        assert meta.text_sha256 == rev.text_sha256

        with pytest.raises(IntegrityError) as caught:
            repo.list_current_revision_texts(read, [rev.document_id])

    err = caught.value
    assert err.code is ErrorCode.INVALID_STORED_RECORD
    assert err.entity_ids == (rev.id, rev.document_id)
    assert dict(err.detail) == {"entity": "source_revision", "field": "text_sha256", "reason": "does_not_match"}
    assert SECRET_MARKER not in str(err)
    assert tampered not in str(err)


@pytest.mark.parametrize(
    ("bad_row_factory", "expected_field", "expected_reason"),
    [
        (lambda d, r, h: ("not-a-uuid", r, 1, h, 4), "document_id", "id_format"),
        (lambda d, r, h: (d, "NOT-A-UUID", 1, h, 4), "id", "id_format"),
        (lambda d, r, h: (d, r, True, h, 4), "seq", "not_integer"),
        (lambda d, r, h: (d, r, "1", h, 4), "seq", "not_integer"),
        (lambda d, r, h: (d, r, 0, h, 4), "seq", "out_of_range"),
        (lambda d, r, h: (d, r, -2, h, 4), "seq", "out_of_range"),
        (lambda d, r, h: (d, r, 1, "ABCD" * 16, 4), "text_sha256", "format"),
        (lambda d, r, h: (d, r, 1, "short", 4), "text_sha256", "format"),
        (lambda d, r, h: (d, r, 1, h, False), "cp_length", "not_integer"),
        (lambda d, r, h: (d, r, 1, h, -1), "cp_length", "out_of_range"),
    ],
)
def test_meta_reader_fails_closed_on_malformed_rows(
    store: ProjectStore,
    monkeypatch: pytest.MonkeyPatch,
    bad_row_factory: Any,
    expected_field: str,
    expected_reason: str,
) -> None:
    rev = _add_doc(store, "hola")
    row = bad_row_factory(rev.document_id, rev.id, rev.text_sha256)
    monkeypatch.setattr(ReadTransaction, "query", lambda self, sql, parameters=(): [row])

    with store.read() as read, pytest.raises(IntegrityError) as caught:
        repo.list_current_revision_metas(read, [rev.document_id])

    assert caught.value.code is ErrorCode.INVALID_STORED_RECORD
    assert dict(caught.value.detail) == {
        "entity": "source_revision",
        "field": expected_field,
        "reason": expected_reason,
    }


@pytest.mark.parametrize(
    ("bad_text", "bad_len", "expected_field", "expected_reason"),
    [
        (12345, 5, "text", "not_text"),
        (b"bytes", 5, "text", "not_text"),
        (f"{SECRET_MARKER}\x00x", len(SECRET_MARKER) + 2, "text", "nul_character"),
        (f"{SECRET_MARKER}\ud800", len(SECRET_MARKER) + 1, "text", "lone_surrogate"),
        (SECRET_MARKER, len(SECRET_MARKER) + 1, "cp_length", "does_not_match"),
    ],
)
def test_text_reader_fails_closed_on_invalid_text_and_length(
    store: ProjectStore,
    monkeypatch: pytest.MonkeyPatch,
    bad_text: Any,
    bad_len: int,
    expected_field: str,
    expected_reason: str,
) -> None:
    rev = _add_doc(store, SECRET_MARKER)
    row = (rev.document_id, rev.id, 1, bad_text, rev.text_sha256, bad_len)
    monkeypatch.setattr(ReadTransaction, "query", lambda self, sql, parameters=(): [row])

    with store.read() as read, pytest.raises(IntegrityError) as caught:
        repo.list_current_revision_texts(read, [rev.document_id])

    err = caught.value
    assert err.code is ErrorCode.INVALID_STORED_RECORD
    assert dict(err.detail) == {"entity": "source_revision", "field": expected_field, "reason": expected_reason}
    assert SECRET_MARKER not in str(err)


def test_duplicate_current_revision_rows_fail_closed(store: ProjectStore, monkeypatch: pytest.MonkeyPatch) -> None:
    rev = _add_doc(store, "hola")
    meta_row = (rev.document_id, rev.id, 1, rev.text_sha256, rev.cp_length)
    text_row = (rev.document_id, rev.id, 1, rev.text, rev.text_sha256, rev.cp_length)

    monkeypatch.setattr(ReadTransaction, "query", lambda self, sql, parameters=(): [meta_row, meta_row])
    with store.read() as read, pytest.raises(IntegrityError) as caught_meta:
        repo.list_current_revision_metas(read, [rev.document_id])
    assert caught_meta.value.detail == {"entity": "source_revision", "reason": "duplicate_current_revision"}

    monkeypatch.setattr(ReadTransaction, "query", lambda self, sql, parameters=(): [text_row, text_row])
    with store.read() as read, pytest.raises(IntegrityError) as caught_text:
        repo.list_current_revision_texts(read, [rev.document_id])
    assert caught_text.value.detail == {"entity": "source_revision", "reason": "duplicate_current_revision"}


def test_reader_handle_and_chunk_guards(store: ProjectStore) -> None:
    rev = _add_doc(store, "hola")
    with store.transaction() as tx:
        assert rev.document_id in repo.list_current_revision_metas(tx, [rev.document_id])
        assert rev.document_id in repo.list_current_revision_texts(tx, [rev.document_id])

    for fn in (repo.list_current_revision_metas, repo.list_current_revision_texts):
        with pytest.raises(InternalError) as caught:
            fn(store, [])  # type: ignore[arg-type]
        assert caught.value.code is ErrorCode.STATEMENT_NOT_ALLOWED

        with store.read() as read, pytest.raises(InternalError) as bad_chunk:
            fn(read, [rev.document_id], chunk=0)
        assert bad_chunk.value.code is ErrorCode.INTERNAL
        assert bad_chunk.value.detail == {"reason": "chunk_size"}
