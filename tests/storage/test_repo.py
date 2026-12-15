"""Repository persistence (Step 3.4): exact round trips, quotation checks, codes and codings, transaction use.

Synthetic data only. Every write runs inside ``ProjectStore.transaction()``; reads use ``ProjectStore.read()``.
"""

import dataclasses
import inspect
import re
import sqlite3
from collections.abc import Callable, Iterator
from functools import partial
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from aspicioqda.domain.digests import sha256_bytes, sha256_text
from aspicioqda.domain.errors import AppError, ErrorCode, IntegrityError, InternalError, ValidationError
from aspicioqda.domain.ids import AuthorId, CodeId, CodingId, DocumentId, QuotationId, RevisionId, new_id
from aspicioqda.domain.offsets import CodePoint, CpRange
from aspicioqda.domain.records import Author, Code, Coding, Document, Quotation, SourceRevision, Timestamp
from aspicioqda.storage import repo
from aspicioqda.storage.connection import ProjectStore
from aspicioqda.storage.integrity import check_full
from aspicioqda.storage.locking import ProjectLock
from aspicioqda.storage.project_file import open_project
from aspicioqda.storage.transaction import ReadTransaction, WriteTransaction
from aspicioqda.text.canonical import canonicalize
from aspicioqda.text.limits import TextLimits

A = AuthorId("0b4f6c1e-2d3a-4b5c-8d9e-0f1a2b3c4d5e")  # the project's author (conftest)
T = Timestamp("2026-11-04T09:15:00.250Z")
SECRET_TEXT = "La participante 7 conto un secreto de la clinica"
SECRET_BYTES = b"CONFIDENCIAL-bytes-originales-\xff\xfe"
# NFD, combining marks, astral, ZWJ family, flag, skin tone, U+2028/2029, NBSP, TAB, private use (BMP and plane 15),
# noncharacters and an interior U+FEFF; LF line breaks only (canonical text, ADR-003).
UNICODE_TEXT = (
    "Jose\N{COMBINING ACUTE ACCENT} n\N{COMBINING TILDE}\N{COMBINING DOT BELOW} \U0001f6b2"
    " \U0001f468\N{ZERO WIDTH JOINER}\U0001f469\N{ZERO WIDTH JOINER}\U0001f467\U0001f1e8\U0001f1f7"
    " \U0001f44b\U0001f3fd\N{LINE SEPARATOR}x\N{PARAGRAPH SEPARATOR}\N{NO-BREAK SPACE}\t\U0000e000\U000f0000"
    "\U0000ffff\U0000fdd0\U0010fffe a\U0000feffb\nfin"
)

type ProjectFactory = Callable[..., Path]
type LockFor = Callable[[Path], ProjectLock]


# --- builders -----------------------------------------------------------------------------------------------------


def document(doc_id: str | None = None, name: str = "Entrevista 1") -> Document:
    return Document(DocumentId(doc_id or new_id()), name, "", T, A, T, A)


def revision(doc: Document, text: str = UNICODE_TEXT, raw: bytes | None = None, **changes: Any) -> SourceRevision:
    original = text.encode("utf-8") if raw is None else raw
    values: dict[str, Any] = {
        "id": RevisionId(new_id()),
        "document_id": doc.id,
        "seq": 1,
        "original_bytes": original,
        "original_sha256": sha256_bytes(original),
        "original_filename": "entrevista.txt",
        "source_format": "txt",
        "extractor_version": None,
        "encoding": "utf-8",
        "had_bom": False,
        "eol_style": "LF" if "\n" in text else "none",
        "text": text,
        "text_sha256": sha256_text(text),
        "cp_length": len(text),
        "nfc_stable": False,
        "created_at": T,
    }
    values.update(changes)
    return SourceRevision(**values)


def quotation(rev: SourceRevision, start: int, end: int, **changes: Any) -> Quotation:
    values: dict[str, Any] = {
        "id": QuotationId(new_id()),
        "document_id": rev.document_id,
        "anchor": CpRange(rev.id, rev.text_sha256, CodePoint(start), CodePoint(end)),
        "text_snapshot": rev.text[start:end],
        "comment": "",
        "created_at": T,
        "created_by": A,
        "modified_at": T,
        "modified_by": A,
    }
    values.update(changes)
    return Quotation(**values)


def code(name: str = "Familia", parent: CodeId | None = None, **changes: Any) -> Code:
    values: dict[str, Any] = {
        "id": CodeId(new_id()),
        "parent_id": parent,
        "name": name,
        "color": None,
        "description": "",
        "is_codable": True,
        "created_at": T,
        "created_by": A,
        "modified_at": T,
        "modified_by": A,
    }
    values.update(changes)
    return Code(**values)


def coding(quo: Quotation, cod: Code, **changes: Any) -> Coding:
    values: dict[str, Any] = {
        "id": CodingId(new_id()),
        "quotation_id": quo.id,
        "code_id": cod.id,
        "created_at": T,
        "created_by": A,
    }
    values.update(changes)
    return Coding(**values)


def add_document(store: ProjectStore, text: str = UNICODE_TEXT, **changes: Any) -> SourceRevision:
    doc = document()
    rev = revision(doc, text, **changes)
    with store.transaction() as tx:
        repo.insert_document(tx, doc, rev)
    return rev


def add_second_revision(store: ProjectStore, rev: SourceRevision, text: str) -> SourceRevision:
    """Simulate a later revision (no M1 repository function creates one; post-MVP editing will, ADR-005)."""
    newer = revision(document(rev.document_id), text, seq=2)
    with store.transaction() as tx:
        tx.execute(
            "INSERT INTO source_revision SELECT ?, document_id, 2, ?, ?, original_filename, source_format,"
            " extractor_version, encoding, had_bom, eol_style, ?, ?, ?, nfc_stable, created_at"
            " FROM source_revision WHERE id = ?",
            (
                newer.id,
                newer.original_bytes,
                newer.original_sha256,
                newer.text,
                newer.text_sha256,
                newer.cp_length,
                rev.id,
            ),
        )
    return newer


def failure(store: ProjectStore, action: Callable[[WriteTransaction], object]) -> AppError:
    """Run ``action`` in a transaction expecting an application error; nothing it attempted may remain."""
    before = counts(store)
    with pytest.raises(AppError) as caught, store.transaction() as tx:
        action(tx)
    assert counts(store) == before
    return caught.value


def counts(store: ProjectStore) -> dict[str, int]:
    with store.read() as read:
        return {
            table: read.query(f"SELECT count(*) FROM {table}")[0][0]
            for table in ("author", "document", "source_revision", "quotation", "code", "coding")
        }


@pytest.fixture
def store(v1_store: ProjectStore) -> Iterator[ProjectStore]:
    yield v1_store


# --- documents and revisions --------------------------------------------------------------------------------------


def test_document_and_revision_are_inserted_together(store: ProjectStore) -> None:
    doc = document(name="Entrevista \U0001f6b2 e\N{COMBINING ACUTE ACCENT}")
    rev = revision(doc)
    with store.transaction() as tx:
        repo.insert_document(tx, doc, rev)
        assert repo.get_document(tx, doc.id) == doc  # read-after-write inside the same command
        assert repo.get_revision(tx, rev.id) == rev
    with store.read() as read:
        assert repo.get_document(read, doc.id) == doc
        assert repo.get_revision(read, rev.id) == rev
        assert repo.get_current_revision(read, doc.id) == rev
        assert repo.list_documents(read) == [doc]


def test_failure_in_the_command_keeps_neither_row(store: ProjectStore) -> None:
    doc = document()
    rev = revision(doc)
    before = counts(store)
    with pytest.raises(RuntimeError), store.transaction() as tx:
        repo.insert_document(tx, doc, rev)
        raise RuntimeError("fallo posterior en el mismo comando")
    assert counts(store) == before


def test_a_failed_revision_write_removes_the_document_even_if_the_error_is_swallowed(
    store: ProjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The revision INSERT fails after the document INSERT; a careless caller catches the error and commits."""
    real_execute = WriteTransaction.execute

    def failing_execute(self: WriteTransaction, sql: str, parameters: tuple[Any, ...] = ()) -> int:
        if sql.startswith("INSERT INTO source_revision"):
            raise ValidationError(ErrorCode.VALUE_TOO_LARGE)
        return real_execute(self, sql, parameters)

    monkeypatch.setattr(WriteTransaction, "execute", failing_execute)
    doc = document()
    with store.transaction() as tx, pytest.raises(ValidationError):
        repo.insert_document(tx, doc, revision(doc))
    monkeypatch.undo()
    with store.read() as read:
        assert repo.get_document(read, doc.id) is None
    assert counts(store)["document"] == 0


@pytest.mark.parametrize(
    "case",
    ["revision_of_other_document", "not_first_revision", "unknown_author", "duplicate_document", "duplicate_revision"],
)
def test_invalid_document_insertions(store: ProjectStore, case: str) -> None:
    existing = add_document(store)
    doc = document()
    rev = revision(doc)
    expected = {
        "revision_of_other_document": (revision(document()), ErrorCode.REVISION_MISMATCH),
        "not_first_revision": (revision(doc, seq=2), ErrorCode.CONSTRAINT_VIOLATION),
        "unknown_author": (rev, ErrorCode.REFERENCE_NOT_FOUND),
        "duplicate_document": (rev, ErrorCode.DUPLICATE_ENTITY),
        "duplicate_revision": (dataclasses.replace(rev, id=existing.id), ErrorCode.DUPLICATE_ENTITY),
    }
    rev, code_expected = expected[case]
    if case == "unknown_author":
        doc = dataclasses.replace(doc, created_by=AuthorId(new_id()))
    if case == "duplicate_document":
        doc = dataclasses.replace(doc, id=existing.document_id)
        rev = dataclasses.replace(rev, document_id=existing.document_id)
    error = failure(store, lambda tx: repo.insert_document(tx, doc, rev))
    assert error.code is code_expected


def test_original_bytes_are_reconstructed_exactly(store: ProjectStore) -> None:
    raw = b"\xef\xbb\xbfJos\xc3\xa9\r\nl\xc3\xadnea\r\x00\xff\xfe\x80 fin\r\n"  # BOM, CRLF, CR, NUL, invalid UTF-8
    rev = add_document(
        store,
        "Jos\N{LATIN SMALL LETTER E WITH ACUTE}\nl\N{LATIN SMALL LETTER I WITH ACUTE}nea\n fin\n",
        raw=raw,
        had_bom=True,
        eol_style="mixed",
        encoding="windows-1252",
    )
    with store.read() as read:
        stored = repo.get_revision(read, rev.id)
        assert read.query("SELECT typeof(original_bytes), length(original_bytes) FROM source_revision") == [
            ("blob", len(raw))
        ]
    assert stored is not None
    assert stored.original_bytes == raw and type(stored.original_bytes) is bytes
    assert stored.original_sha256 == sha256_bytes(raw)


def test_unicode_text_digest_and_length_are_reconstructed_exactly(store: ProjectStore) -> None:
    rev = add_document(store)
    with store.read() as read:
        stored = repo.get_revision(read, rev.id)
        sql_length = read.query("SELECT length(text) FROM source_revision")[0][0]
    assert stored is not None
    assert stored.text == UNICODE_TEXT
    assert stored.text_sha256 == sha256_text(UNICODE_TEXT) == rev.text_sha256
    assert stored.cp_length == sql_length == len(UNICODE_TEXT)
    assert len(UNICODE_TEXT.encode("utf-16-le")) // 2 != len(UNICODE_TEXT)  # code points, never UTF-16 units


def test_misleading_records_cannot_be_inserted(store: ProjectStore) -> None:
    """Records altered after construction are re-validated by the repository before anything is written."""
    doc = document()
    for field, value in (
        ("text_sha256", sha256_text("otro texto")),
        ("cp_length", len(UNICODE_TEXT) - 1),
        ("original_sha256", sha256_bytes(b"otros bytes")),
        ("text", UNICODE_TEXT + "\x00 oculto"),
    ):
        rev = revision(doc)
        object.__setattr__(rev, field, value)
        error = failure(store, partial(repo.insert_document, document=doc, revision=rev))
        assert isinstance(error, ValidationError) and error.detail["field"] == field


def test_revisions_cannot_be_changed_through_the_repository() -> None:
    names = {name for name, _ in inspect.getmembers(repo, inspect.isfunction) if not name.startswith("_")}
    # Stage 5.7: unlinking one coding (DATA_MODEL section 4) is the only removal of coding data. Stage 5.8: a code's
    # name, description, colour and parent are the only code values that change. Stage A7.3 adds the document groups
    # (schema v2): a group's name and description change, a group goes with its memberships, and the member set of a
    # group is replaced; the group functions touch only the two group tables. Stage A7.4 adds the document attributes
    # (schema v2): an attribute's name and description change (never its type), an attribute goes with its values, and
    # a document's values are added, replaced or cleared in one batch; they touch only the two attribute tables.
    # Stage A8.2 adds analytic memos and links (schema v3: memo title/body updates, memo deletion cascading its links,
    # single-link unlinking) and narrow quotation comment editing (comment, modified_at, modified_by only).
    # Tier A A5/A6 adds the explicit structural deletion commands: delete_code re-parents direct children and removes
    # only its codings/memo links; delete_quotation unlinks memo links and lets its codings cascade; delete_document
    # removes only the confirmed document's rows. They never change a revision's bytes/text in place.
    changing = {name for name in names if re.match(r"(update|delete|remove|set|replace|edit)_", name)}
    assert changing == {
        "delete_coding",
        "delete_code",
        "delete_quotation",
        "delete_document",
        "update_code",
        "update_document_group",
        "delete_document_group",
        "replace_group_members",
        "update_attribute",
        "delete_attribute",
        "replace_document_attribute_values",
        "update_quotation_comment",
        "update_memo",
        "delete_memo",
        "delete_memo_link",
    }
    source = inspect.getsource(repo)
    assert not re.search(r"\bREPLACE\b|INSERT OR", source)
    # update_quotation_comment, update_code, update_document_group, update_attribute, replaced value, update_memo and
    # delete_code's direct-child re-parenting (only parent_id, modified_at, modified_by)
    assert re.findall(r"\bUPDATE\b", source) == ["UPDATE"] * 7
    assert re.findall(r"\bUPDATE (\w+) SET ([^\"]*)\"", inspect.getsource(repo.delete_code)) == [
        ("code", "parent_id = ?, modified_at = ?, modified_by = ? WHERE parent_id = ?")
    ]  # never the id, name, color, description, is_codable or creation metadata
    assert re.findall(r"\bUPDATE (\w+) SET ([^\"]*)\"", inspect.getsource(repo.update_quotation_comment)) == [
        ("quotation", "comment = ?, modified_at = ?, modified_by = ? WHERE id = ? AND modified_at = ?")
    ]  # never the id, document_id, revision, anchor, snapshot or creation metadata
    assert re.findall(r"\bUPDATE (\w+) SET ([^\"]*)\"", inspect.getsource(repo.update_code)) == [
        ("code", "parent_id = ?, name = ?, color = ?, description = ?, modified_at = ?, modified_by = ?")
    ]  # never the id, is_codable or the creation metadata
    assert re.findall(r"\bUPDATE (\w+) SET ([^\"]*)\"", inspect.getsource(repo.update_document_group)) == [
        ("document_group", "name = ?, description = ?, modified_at = ?, modified_by = ?")
    ]  # never the id or the creation metadata
    assert re.findall(r"UPDATE (\w+) SET ([^\"]*)\"", inspect.getsource(repo.update_attribute)) == [
        ("attribute", "name = ?, description = ?, modified_at = ?, modified_by = ?")
    ]  # never the id, the type or the creation metadata
    assert re.findall(r"UPDATE (\w+) SET ([^\"]*)\"", inspect.getsource(repo.replace_document_attribute_values)) == [
        ("document_attribute_value", "value = ?, modified_at = ?, modified_by = ?")
    ]  # never the keys, the type or the creation metadata
    assert re.findall(r"\bUPDATE (\w+) SET ([^\"]*)\"", inspect.getsource(repo.update_memo)) == [
        ("memo", "title = ?, body = ?, modified_at = ?, modified_by = ? WHERE id = ? AND modified_at = ?")
    ]  # never the id or the creation metadata
    # fixed memo_link delete SQL (3 target kinds), insert_document's own undo, the A5/A6 structural deletes, the
    # delete_coding single row, the two group tables, the two attribute tables and delete_memo
    assert re.findall(r"DELETE FROM (\w+)", source) == [
        "memo_link",
        "memo_link",
        "memo_link",
        "document",
        "memo_link",
        "coding",
        "quotation",
        "document_attribute_value",
        "document_group_member",
        "source_revision",
        "document",
        "memo_link",
        "quotation",
        "coding",
        "memo_link",
        "coding",
        "code",
        "document_group",
        "document_group_member",
        "attribute",
        "document_attribute_value",
        "memo",
    ]
    assert "DELETE FROM coding WHERE id = ? AND quotation_id = ? AND code_id = ?" in inspect.getsource(
        repo.delete_coding
    )
    assert "DELETE FROM document_group WHERE id = ?" in inspect.getsource(repo.delete_document_group)
    assert "DELETE FROM document_group_member WHERE group_id = ? AND document_id = ?" in inspect.getsource(
        repo.replace_group_members
    )
    assert "DELETE FROM memo WHERE id = ?" in inspect.getsource(repo.delete_memo)


# --- quotations -----------------------------------------------------------------------------------------------------


def test_quotation_slices_are_zero_based_code_points(store: ProjectStore) -> None:
    rev = add_document(store, "a\U0001f6b2b\N{COMBINING ACUTE ACCENT}c")
    quotes = [quotation(rev, 0, 1), quotation(rev, 1, 2), quotation(rev, 2, 4), quotation(rev, 3, 5)]
    with store.transaction() as tx:
        for quo in quotes:
            repo.insert_quotation(tx, quo)
    with store.read() as read:
        stored = repo.list_quotations(read, rev.document_id)
        assert [repo.get_quotation(read, quo.id) for quo in quotes] == quotes
    assert stored == sorted(quotes, key=lambda q: (q.anchor.start, q.anchor.end))
    assert [q.text_snapshot for q in quotes] == [
        "a",
        "\U0001f6b2",
        "b\N{COMBINING ACUTE ACCENT}",
        "\N{COMBINING ACUTE ACCENT}c",
    ]


def test_f12_split_grapheme_selections_are_stored_unchanged(store: ProjectStore) -> None:
    raw = (
        Path(__file__).resolve().parents[2] / "docs/research-baseline/harness/fixtures/F12_Interview_Q_graphemes.raw"
    ).read_bytes()
    canonical = canonicalize(raw, TextLimits(max_input_bytes=4096, max_code_points=4096))
    doc = document()
    rev = revision(
        doc,
        canonical.text,
        raw=raw,
        had_bom=canonical.had_bom,
        eol_style=canonical.eol_style,
        nfc_stable=canonical.nfc_stable,
    )
    with store.transaction() as tx:
        repo.insert_document(tx, doc, rev)
        quotes = [quotation(rev, s, e) for s, e in ((65, 69), (93, 94), (99, 118))]
        for quo in quotes:
            repo.insert_quotation(tx, quo)
    with store.read() as read:
        stored = repo.list_quotations(read, doc.id)
    assert stored == quotes
    assert [(q.anchor.start, q.anchor.end) for q in stored] == [(65, 69), (93, 94), (99, 118)]
    assert canonical.text[69] == "\N{COMBINING ACUTE ACCENT}"  # S1 ends between "e" and its accent


def test_quotation_reference_and_range_checks(store: ProjectStore) -> None:
    rev = add_document(store, "abcdef \U0001f6b2 e\N{COMBINING ACUTE ACCENT}")
    other = add_document(store, "otro documento")
    good = quotation(rev, 1, 4)
    hash_of = rev.text_sha256
    cases: list[tuple[Quotation, ErrorCode, dict[str, Any]]] = [
        (
            quotation(rev, 1, 4, anchor=CpRange(RevisionId(new_id()), hash_of, CodePoint(1), CodePoint(4))),
            ErrorCode.REFERENCE_NOT_FOUND,
            {"entity": "source_revision"},
        ),
        (quotation(rev, 1, 4, document_id=other.document_id), ErrorCode.REVISION_MISMATCH, {"reason": "document_id"}),
        (
            quotation(rev, 1, 4, anchor=CpRange(rev.id, other.text_sha256, CodePoint(1), CodePoint(4))),
            ErrorCode.REVISION_MISMATCH,
            {"reason": "text_sha256"},
        ),
        (
            quotation(rev, 5, 12, text_snapshot="f \U0001f6b2 e\N{COMBINING ACUTE ACCENT}x"),
            ErrorCode.RANGE_OUT_OF_BOUNDS,
            {"end": 12, "cp_length": 11},
        ),
        (quotation(rev, 1, 4, text_snapshot="bcX"), ErrorCode.SNAPSHOT_MISMATCH, {}),
        (quotation(rev, 9, 11, text_snapshot="\N{LATIN SMALL LETTER E WITH ACUTE}x"), ErrorCode.SNAPSHOT_MISMATCH, {}),
        (quotation(rev, 1, 4, created_by=AuthorId(new_id())), ErrorCode.REFERENCE_NOT_FOUND, {"entity": "author"}),
    ]
    for quo, code_expected, detail in cases:
        error = failure(store, partial(repo.insert_quotation, quotation=quo))
        assert error.code is code_expected
        assert {key: error.detail[key] for key in detail} == detail
    with store.transaction() as tx:
        repo.insert_quotation(tx, good)
    error = failure(store, lambda tx: repo.insert_quotation(tx, dataclasses.replace(good, comment="otra")))
    assert error.code is ErrorCode.DUPLICATE_ENTITY


def test_new_quotations_need_the_current_revision_but_old_ones_survive(store: ProjectStore) -> None:
    """Rule A: a new quotation must use the current revision. Rule B: one already bound to an older revision is
    neither changed nor removed when a newer revision appears, and is still returned by the readers."""
    rev1 = add_document(store, "primera version del texto")
    historical = quotation(rev1, 0, 7)
    with store.transaction() as tx:
        repo.insert_quotation(tx, historical)
    rev2 = add_second_revision(store, rev1, "segunda version del texto")
    error = failure(store, lambda tx: repo.insert_quotation(tx, quotation(rev1, 8, 15)))
    assert error.code is ErrorCode.REVISION_NOT_CURRENT
    assert error.detail == {"seq": 1, "current": 2}
    with store.transaction() as tx:
        repo.insert_quotation(tx, quotation(rev2, 0, 7))
    with store.read() as read:
        assert repo.get_current_revision(read, rev1.document_id) == rev2
        assert repo.get_revision(read, rev1.id) == rev1
        assert repo.get_quotation(read, historical.id) == historical
        assert historical in repo.list_quotations(read, rev1.document_id)


def add_revision_with_seq(store: ProjectStore, rev: SourceRevision, text: str, seq: int) -> SourceRevision:
    """Simulate a revision with an explicit sequence number (revisions may be inserted out of sequence order)."""
    newer = revision(document(rev.document_id), text, seq=seq)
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
                rev.id,
            ),
        )
    return newer


def raw_update(store: ProjectStore, sql: str, parameters: tuple[Any, ...] = ()) -> None:
    """Damage the stored project from outside the application (foreign keys off, as an external tool could)."""
    path = store.path
    assert path is not None
    conn = sqlite3.connect(path, autocommit=True)
    try:
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute(sql, parameters)
    finally:
        conn.close()


def test_current_revision_seq_is_the_highest_sequence_and_agrees_with_the_current_revision(store: ProjectStore) -> None:
    rev1 = add_document(store, "primera version del texto")
    single = add_document(store, "otro documento")
    # inserted out of sequence order: the row order is 1, 5, 3, 4 and the highest sequence is 5
    rev5 = add_revision_with_seq(store, rev1, "quinta version del texto", 5)
    add_revision_with_seq(store, rev1, "tercera version del texto", 3)
    add_revision_with_seq(store, rev1, "cuarta version del texto", 4)
    with store.read() as read:
        assert repo.get_current_revision_seq(read, rev1.document_id) == 5
        assert repo.get_current_revision(read, rev1.document_id) == rev5
        assert repo.get_current_revision_seq(read, single.document_id) == 1
        for doc in repo.list_documents(read):
            current = repo.get_current_revision(read, doc.id)
            assert current is not None and repo.get_current_revision_seq(read, doc.id) == current.seq
        assert repo.get_current_revision_seq(read, DocumentId(new_id())) is None  # no such document: no revision


def test_current_revision_seq_reads_the_sequence_only_and_writes_nothing(
    store: ProjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    rev1 = add_document(store, "primera version del texto")
    add_revision_with_seq(store, rev1, "segunda version del texto", 2)
    path = store.path
    assert path is not None
    digest_before = sha256_bytes(path.read_bytes())

    statements: list[str] = []
    real_query = ReadTransaction.query

    def recording(self: ReadTransaction, sql: str, parameters: Any = ()) -> Any:
        statements.append(sql)
        return real_query(self, sql, parameters)

    def no_revision_is_built(row: Any) -> Any:
        raise AssertionError("a revision record was built to learn the sequence")

    monkeypatch.setattr(ReadTransaction, "query", recording)
    monkeypatch.setattr(repo, "_revision", no_revision_is_built)
    with store.read() as read:
        assert repo.get_current_revision_seq(read, rev1.document_id) == 2
    monkeypatch.undo()

    assert len(statements) == 1  # one statement: no second read, no nested transaction
    sql = statements[0]
    assert sql.startswith("SELECT MAX(seq) FROM source_revision WHERE document_id = ?")
    assert not re.search(r"\b(text|text_sha256|original_bytes|original_sha256|cp_length)\b", sql)
    # the statement itself, run on its own connection with an authorizer, reads no revision content column
    reads: set[tuple[str, str]] = set()

    def authorizer(action: int, arg1: str | None, arg2: str | None, db: str | None, source: str | None) -> int:
        if action == sqlite3.SQLITE_READ and arg1 is not None and arg2 is not None:
            reads.add((arg1, arg2))
        return sqlite3.SQLITE_OK

    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        conn.set_authorizer(authorizer)
        assert conn.execute(sql, (rev1.document_id,)).fetchall() == [(2,)]
    finally:
        conn.close()
    assert reads and {column for _table, column in reads} <= {"seq", "document_id"}, reads
    plan = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        details = [row[3] for row in plan.execute("EXPLAIN QUERY PLAN " + sql, (rev1.document_id,))]
    finally:
        plan.close()
    assert any("COVERING INDEX" in detail for detail in details), details  # answered from the index alone
    assert sha256_bytes(path.read_bytes()) == digest_before  # no write


def test_current_revision_seq_does_not_verify_any_revision_content(store: ProjectStore) -> None:
    rev1 = add_document(store, "primera version del texto")
    rev2 = add_revision_with_seq(store, rev1, "segunda version del texto", 2)
    raw_update(store, "UPDATE source_revision SET text = replace(text, 'segunda', 'SEGUNDA') WHERE id = ?", (rev2.id,))
    raw_update(store, "UPDATE source_revision SET original_sha256 = ? WHERE id = ?", (sha256_bytes(b"x"), rev2.id))
    with store.read() as read:
        assert repo.get_current_revision_seq(read, rev1.document_id) == 2  # content is not this function's business
        with pytest.raises(IntegrityError) as caught:
            repo.get_current_revision(read, rev1.document_id)  # while reading the revision itself fails closed
        assert caught.value.code is ErrorCode.INVALID_STORED_RECORD
        with pytest.raises(IntegrityError):
            repo.get_revision(read, rev2.id)
        assert repo.get_revision(read, rev1.id) == rev1  # the intact revision is unaffected


@pytest.mark.parametrize(
    ("stored", "reason"),
    [("tres", "not_integer"), (2.5, "not_integer"), (True, "not_integer"), (0, "out_of_range"), (-1, "out_of_range")],
)
def test_current_revision_seq_fails_closed_on_a_malformed_sequence_value(
    store: ProjectStore, monkeypatch: pytest.MonkeyPatch, stored: object, reason: str
) -> None:
    """The STRICT table and ``CHECK (seq >= 1)`` make these unreachable in an intact project; the check guards a file
    that was damaged or built outside the application, so the value is injected at the query boundary."""
    rev1 = add_document(store, "primera version del texto")
    monkeypatch.setattr(ReadTransaction, "query", lambda self, sql, parameters=(): [(stored,)])
    with store.read() as read, pytest.raises(IntegrityError) as caught:
        repo.get_current_revision_seq(read, rev1.document_id)
    assert caught.value.code is ErrorCode.INVALID_STORED_RECORD
    assert caught.value.entity_ids == (rev1.document_id,)
    assert dict(caught.value.detail) == {"entity": "source_revision", "field": "seq", "reason": reason}
    assert "tres" not in str(caught.value)


def test_current_revision_seq_takes_the_callers_handle_and_nothing_else(store: ProjectStore) -> None:
    rev1 = add_document(store, "primera version del texto")
    with store.transaction() as tx:  # the write handle is a valid reader, as for the other readers
        assert repo.get_current_revision_seq(tx, rev1.document_id) == 1
    with pytest.raises(InternalError) as caught:
        repo.get_current_revision_seq(store, rev1.document_id)  # type: ignore[arg-type]  # not a transaction handle
    assert caught.value.code is ErrorCode.STATEMENT_NOT_ALLOWED
    assert list(inspect.signature(repo.get_current_revision_seq).parameters) == ["q", "document_id"]


# --- codes and codings ----------------------------------------------------------------------------------------------


def test_code_rules(store: ProjectStore) -> None:
    root = code("Familia", color="#a0b1c2")
    with store.transaction() as tx:
        repo.insert_code(tx, root)
        repo.insert_code(tx, code("Familia", parent=root.id))  # same name, other parent
        repo.insert_code(tx, code("Familia\N{COMBINING ACUTE ACCENT}"))  # exact comparison: a different name
        repo.insert_code(tx, code("Categoria", is_codable=False))
    cases = [
        (code("Familia"), ErrorCode.DUPLICATE_NAME, {"entity": "code"}),
        (code("Hijo", parent=CodeId(new_id())), ErrorCode.REFERENCE_NOT_FOUND, {"entity": "parent_code"}),
        (dataclasses.replace(root, name="Otro"), ErrorCode.DUPLICATE_ENTITY, {"entity": "code"}),
        (code("Nuevo", created_by=AuthorId(new_id())), ErrorCode.REFERENCE_NOT_FOUND, {"entity": "author"}),
    ]
    for cod, code_expected, detail in cases:
        error = failure(store, partial(repo.insert_code, code=cod))
        assert (error.code, dict(error.detail)) == (code_expected, detail)
    with store.read() as read:
        codes = repo.list_codes(read)
        assert repo.get_code(read, root.id) == root
    # Creation order, then id (all four share one timestamp here, so only the set of names is compared).
    assert sorted(c.name for c in codes) == ["Categoria", "Familia", "Familia", "Familia\N{COMBINING ACUTE ACCENT}"]
    assert codes == sorted(codes, key=lambda c: (c.created_at, c.id))


def test_coding_rules(store: ProjectStore) -> None:
    rev = add_document(store, "texto codificado")
    quo = quotation(rev, 0, 5)
    codable = code("Codificable")
    category = code("Solo agrupa", is_codable=False)
    first = coding(quo, codable)
    with store.transaction() as tx:
        repo.insert_quotation(tx, quo)
        repo.insert_code(tx, codable)
        repo.insert_code(tx, category)
        repo.insert_coding(tx, first)
    cases = [
        (coding(quo, codable), ErrorCode.DUPLICATE_CODING),
        (coding(quo, category), ErrorCode.CODE_NOT_CODABLE),
        (coding(quo, code("No guardado")), ErrorCode.REFERENCE_NOT_FOUND),
        (coding(quotation(rev, 0, 2), codable), ErrorCode.REFERENCE_NOT_FOUND),
        (dataclasses.replace(first, code_id=category.id), ErrorCode.DUPLICATE_ENTITY),
        (coding(quo, category, created_by=AuthorId(new_id())), ErrorCode.CODE_NOT_CODABLE),
    ]
    for cod, code_expected in cases:
        assert failure(store, partial(repo.insert_coding, coding=cod)).code is code_expected
    with store.read() as read:
        assert repo.get_coding(read, first.id) == first
        assert repo.list_codings(read, quo.id) == [first]
        assert repo.list_codings_for_document(read, rev.document_id) == [first]


def test_restrict_violations_map_to_content_free_errors(store: ProjectStore) -> None:
    """ON DELETE RESTRICT is reported by SQLite as SQLITE_CONSTRAINT_TRIGGER; it still maps by primary code."""
    error = failure(store, lambda tx: tx.execute("DELETE FROM author WHERE id = ?", (A,)))
    assert error.code is ErrorCode.CONSTRAINT_VIOLATION
    assert error.detail["sqlite_error"] == "SQLITE_CONSTRAINT_TRIGGER"


# --- transactions and reopening ---------------------------------------------------------------------------------


def test_writes_need_an_open_write_transaction(store: ProjectStore) -> None:
    doc = document()
    rev = revision(doc)
    with store.read() as read, pytest.raises(InternalError) as in_read:
        repo.insert_document(read, doc, rev)  # type: ignore[arg-type]
    assert in_read.value.code is ErrorCode.WRITE_IN_READ_TRANSACTION
    with store.transaction() as tx:
        pass
    with pytest.raises(InternalError) as closed:
        repo.insert_author(tx, Author(AuthorId(new_id()), "Otra"))
    assert closed.value.code is ErrorCode.TRANSACTION_CLOSED
    with pytest.raises(InternalError):
        repo.list_documents(object())  # type: ignore[arg-type]
    assert counts(store)["document"] == 0


def test_project_metadata_and_authors(store: ProjectStore, secret_strings: tuple[str, ...]) -> None:
    other = Author(AuthorId(new_id()), "Co-investigadora \U0001f469\U0001f3fd\N{ZERO WIDTH JOINER}\U0001f52c")
    with store.transaction() as tx:
        repo.insert_author(tx, other)
        error = None
        try:
            repo.insert_author(tx, other)
        except ValidationError as exc:
            error = exc
    assert error is not None and error.code is ErrorCode.DUPLICATE_ENTITY
    with store.read() as read:
        info = repo.get_project_info(read)
        assert repo.get_author(read, other.id) == other
        assert repo.get_author(read, AuthorId(new_id())) is None
    assert info.name == secret_strings[0]
    assert info.created_by == A


def test_everything_is_recovered_exactly_after_reopening(created_project: ProjectFactory, lock_for: LockFor) -> None:
    path = created_project()
    store = open_project(path, lock=lock_for(path))
    try:
        rev = add_document(store)
        quo = quotation(rev, 0, 5, comment="Comentario e\N{COMBINING ACUTE ACCENT} \U0001f6b2")
        cod = code("C\N{LATIN SMALL LETTER O WITH ACUTE}digo", color="#00ff7f")
        cdg = coding(quo, cod)
        with store.transaction() as tx:
            repo.insert_quotation(tx, quo)
            repo.insert_code(tx, cod)
            repo.insert_coding(tx, cdg)
            doc = repo.get_document(tx, rev.document_id)
    finally:
        store.close()
    reopened = open_project(path, lock=lock_for(path))
    try:
        with reopened.read() as read:
            assert repo.list_documents(read) == [doc]
            assert repo.get_current_revision(read, rev.document_id) == rev
            assert repo.list_quotations(read, rev.document_id) == [quo]
            assert repo.list_codes(read) == [cod]
            assert repo.list_codings_for_document(read, rev.document_id) == [cdg]
    finally:
        reopened.close()


def test_a_damaged_stored_revision_is_reported_on_read(created_project: ProjectFactory, lock_for: LockFor) -> None:
    path = created_project()
    store = open_project(path, lock=lock_for(path))
    rev = add_document(store, "texto original")
    store.close()
    conn = sqlite3.connect(path, autocommit=True)
    try:
        conn.execute("UPDATE source_revision SET text = 'texto alterado' WHERE id = ?", (rev.id,))
    finally:
        conn.close()
    store = open_project(path, lock=lock_for(path))
    try:
        with store.read() as read, pytest.raises(IntegrityError) as caught:
            repo.get_revision(read, rev.id)
    finally:
        store.close()
    assert caught.value.code is ErrorCode.INVALID_STORED_RECORD
    assert caught.value.entity_ids == (rev.id,)
    assert dict(caught.value.detail) == {
        "entity": "source_revision",
        "field": "text_sha256",
        "reason": "does_not_match",
    }


# --- generated text ---------------------------------------------------------------------------------------------


STORABLE_TEXT = st.text(
    alphabet=st.characters(codec="utf-8", exclude_characters="\x00\r"),  # canonical, storable text
    max_size=80,
)


@settings(max_examples=60, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(text=STORABLE_TEXT, data=st.data())
def test_generated_text_round_trips_with_digest_length_and_slices(
    store: ProjectStore, text: str, data: st.DataObject
) -> None:
    rev = add_document(store, text)
    quotes: list[Quotation] = []
    if text:
        start = data.draw(st.integers(0, len(text) - 1))
        end = data.draw(st.integers(start + 1, len(text)))
        quotes.append(quotation(rev, start, end))
        with store.transaction() as tx:
            repo.insert_quotation(tx, quotes[0])
    with store.read() as read:
        stored = repo.get_revision(read, rev.id)
        sql = read.query("SELECT length(text), octet_length(text) FROM source_revision WHERE id = ?", (rev.id,))
        assert repo.list_quotations(read, rev.document_id) == quotes
    assert stored is not None and stored == rev
    assert sql == [(len(text), len(text.encode("utf-8")))]
    assert stored.text_sha256 == sha256_text(text)


# --- errors are content-free ----------------------------------------------------------------------------------------


def test_errors_never_contain_text_bytes_or_paths(
    created_project: ProjectFactory, tmp_path: Path, lock_for: LockFor
) -> None:
    path = created_project()
    store = open_project(path, lock=lock_for(path))
    errors: list[AppError] = []

    def capture(action: Callable[[WriteTransaction], object]) -> None:
        errors.append(failure(store, action))

    try:
        rev = add_document(store, SECRET_TEXT, raw=SECRET_BYTES, encoding="latin-1")
        doc = document(name=SECRET_TEXT)
        capture(lambda tx: repo.insert_document(tx, doc, revision(doc, SECRET_TEXT, raw=SECRET_BYTES, seq=2)))
        capture(lambda tx: repo.insert_quotation(tx, quotation(rev, 0, 10, text_snapshot=SECRET_TEXT[1:11])))
        capture(lambda tx: repo.insert_quotation(tx, quotation(rev, 40, 60, text_snapshot=SECRET_TEXT[:20])))
        named = code(SECRET_TEXT)
        with store.transaction() as tx:
            repo.insert_code(tx, named)
        capture(lambda tx: repo.insert_code(tx, code(SECRET_TEXT)))
        for build in (
            lambda: revision(doc, SECRET_TEXT + "\x00"),
            lambda: revision(doc, SECRET_TEXT, text_sha256=sha256_text(SECRET_TEXT[:-1])),
            lambda: code(SECRET_TEXT + "\ud800"),
        ):
            with pytest.raises(ValidationError) as caught:
                build()
            errors.append(caught.value)
    finally:
        store.close()
    assert len(errors) == 7
    secrets = (SECRET_TEXT, SECRET_TEXT[:12], repr(SECRET_BYTES), "CONFIDENCIAL", str(tmp_path), path.name)
    for error in errors:
        assert error.__cause__ is None
        assert error.__context__ is None or error.__suppress_context__
        rendered = f"{error} {error!r} {dict(error.detail)!r} {error.entity_ids!r}"
        for secret in secrets:
            assert secret not in rendered


# --- Stage 4.3e: Unicode 17 and the informational nfc_stable flag (UNICODE_CONTRACT 2a) ---------------------------

#: UNICODE_CONTRACT 2a example: U+1ACF is new in Unicode 17 (combining class 230) and precedes U+0323 (class 220).
#: Measured in Stage 4.3e: CPython 3.14.7 (Unicode 16.0.0) reports the text NFC-stable (U+1ACF unassigned, class 0);
#: CPython 3.15 (Unicode 17.0.0) does not (canonical reordering, then a + U+0323 composes to U+1EA1).
UNICODE_17_SENSITIVE = "a\u1acf\u0323"


def test_a_historical_nfc_stable_flag_is_kept_as_stored(
    created_project: Callable[..., Path], lock_for: Callable[[Path], ProjectLock]
) -> None:
    path = created_project("unicode-16.aspicio")
    raw = UNICODE_17_SENSITIVE.encode("utf-8")
    canonical = canonicalize(raw, TextLimits(max_input_bytes=64, max_code_points=64))
    assert canonical.nfc_stable is False  # what a new import computes today (Unicode 17)
    doc = document()
    historical = revision(doc, canonical.text, raw=raw, nfc_stable=True)  # what a Unicode 16 runtime stored
    store = open_project(path, lock=lock_for(path))
    try:
        with store.transaction() as tx:
            repo.insert_document(tx, doc, historical)
    finally:
        store.close()
    lock_for(path).__exit__(None, None, None)
    store = open_project(path, lock=lock_for(path))  # a new session: nothing is recomputed on opening or reading
    try:
        with store.read() as read:
            stored = repo.get_current_revision(read, doc.id)
        report = check_full(store)
    finally:
        store.close()
    assert stored == historical and stored.nfc_stable is True
    assert stored.text == UNICODE_17_SENSITIVE and stored.text_sha256 == sha256_text(UNICODE_17_SENSITIVE)
    assert report.complete and report.is_sound and not report.violations  # a different flag is not corruption
