"""The integrity checker (Step 3.5): every finding on synthetic, deliberately damaged projects under ``tmp_path``.

How damage is made: a separate plain ``sqlite3`` test connection (never the code under test) changes the file.
Plain connections start with foreign keys OFF, and each test states any other protection it bypasses:

- ``PRAGMA foreign_keys = OFF``: lets rows reference missing parents (as an external tool could);
- ``PRAGMA ignore_check_constraints = ON``: lets a row break a CHECK constraint;
- direct ``UPDATE``: changes stored values that still satisfy every constraint (digests, snapshots, sequence).

The damaged file is then opened with ``connection.open_existing`` (the Step 3.2 opener, which refuses foreign, WAL,
journal-bearing and future files but does not refuse on schema or integrity problems), so the checker can report.
"""

import os
import shutil
import sqlite3
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from aspicioqda.domain.digests import sha256_bytes, sha256_text
from aspicioqda.domain.errors import AppError, ErrorCode, IntegrityError, StorageError
from aspicioqda.domain.ids import AuthorId, CodeId, CodingId, DocumentId, QuotationId, RevisionId, new_id
from aspicioqda.domain.offsets import CodePoint, CpRange
from aspicioqda.domain.records import Code, Coding, Document, Quotation, SourceRevision, Timestamp
from aspicioqda.storage import integrity, repo, schema
from aspicioqda.storage.connection import ProjectStore, open_existing
from aspicioqda.storage.integrity import (
    Check,
    EntityKind,
    IntegrityReport,
    Severity,
    ViolationCode,
    check_fast,
    check_full,
)
from aspicioqda.storage.locking import ProjectLock
from aspicioqda.storage.project_file import open_project

type Snapshot = Callable[[Path], tuple[list[str], dict[str, str]]]
type ProjectFactory = Callable[..., Path]
type LockFor = Callable[[Path], ProjectLock]

A = AuthorId("0b4f6c1e-2d3a-4b5c-8d9e-0f1a2b3c4d5e")
T = Timestamp("2026-11-04T09:15:00.250Z")
SECRET_TEXT = "Testimonio reservado de la participante 7: e\N{COMBINING ACUTE ACCENT} \U0001f6b2 fin"
SECRET_CODE = "Codigo confidencial Hospital"
SECRET_BYTES = b"BYTES-CONFIDENCIALES-\xff\xfe-originales"
FAST_CHECKS = (
    Check.SCHEMA,
    Check.QUICK_CHECK,
    Check.FOREIGN_KEYS,
    Check.PROJECT_INFO,
    Check.REVISIONS,
    Check.QUOTATION_RANGES,
    Check.REVIEW_ITEMS,
)
FULL_CHECKS = (
    Check.SCHEMA,
    Check.INTEGRITY_CHECK,
    Check.FOREIGN_KEYS,
    Check.PROJECT_INFO,
    Check.REVISIONS,
    Check.QUOTATION_RANGES,
    Check.REVIEW_ITEMS,
    Check.REVISION_CONTENT,
    Check.TEXT_ENCODING,
    Check.SNAPSHOTS,
    Check.CODE_HIERARCHY,
    Check.FILE_NAMES,
)
#: A project at the current schema (v2) also runs the attribute-value check in its full check; the fast check
#: is unchanged.
FULL_CHECKS_V2 = (*FULL_CHECKS, Check.ATTRIBUTE_VALUES)


@dataclass(frozen=True)
class Sample:
    """A small project: one coded document, one plain document, a code tree."""

    path: Path
    rev: SourceRevision
    plain: SourceRevision
    quotation: Quotation
    codes: tuple[Code, ...]
    coding: Coding


def _revision(doc: Document, text: str, raw: bytes) -> SourceRevision:
    return SourceRevision(
        RevisionId(new_id()), doc.id, 1, raw, sha256_bytes(raw), "entrevista.txt", "txt", None, "utf-8", False,
        "none", text, sha256_text(text), len(text), False, T,
    )  # fmt: skip


def _code(name: str, parent: CodeId | None = None) -> Code:
    return Code(CodeId(new_id()), parent, name, None, "", True, T, A, T, A)


@pytest.fixture
def sample(created_project: ProjectFactory, lock_for: LockFor) -> Sample:
    path = created_project()
    store = open_project(path, lock=lock_for(path))
    try:
        doc = Document(DocumentId(new_id()), "Entrevista", "", T, A, T, A)
        rev = _revision(doc, SECRET_TEXT, SECRET_BYTES)
        plain_doc = Document(DocumentId(new_id()), "Notas", "", T, A, T, A)
        plain = _revision(plain_doc, "texto sin citas", b"texto sin citas")
        quo = Quotation(
            QuotationId(new_id()), doc.id, CpRange(rev.id, rev.text_sha256, CodePoint(0), CodePoint(10)),
            SECRET_TEXT[0:10], "", T, A, T, A,
        )  # fmt: skip
        root = _code(SECRET_CODE)
        child = _code("Hijo", root.id)
        grandchild = _code("Nieto", child.id)
        other = _code("Otra rama")
        cdg = Coding(CodingId(new_id()), quo.id, root.id, T, A)
        with store.transaction() as tx:
            repo.insert_document(tx, doc, rev)
            repo.insert_document(tx, plain_doc, plain)
            repo.insert_quotation(tx, quo)
            for cod in (root, child, grandchild, other):
                repo.insert_code(tx, cod)
            repo.insert_coding(tx, cdg)
    finally:
        store.close()
    return Sample(path, rev, plain, quo, (root, child, grandchild, other), cdg)


def tamper(path: Path, *statements: str | tuple[str, tuple[Any, ...]]) -> None:
    """Change the file through a plain test connection (foreign keys are OFF unless a statement turns them on)."""
    conn = sqlite3.connect(path, autocommit=True)
    try:
        for statement in statements:
            sql, params = (statement, ()) if isinstance(statement, str) else statement
            conn.execute(sql, params)
    finally:
        conn.close()


@pytest.fixture
def check(lock_for: LockFor) -> Iterator[Callable[[Path, str], IntegrityReport]]:
    stores: list[ProjectStore] = []

    def run(path: Path, level: str) -> IntegrityReport:
        store = open_existing(path, max_user_version=schema.CURRENT_SCHEMA_VERSION, lock=lock_for(path))
        stores.append(store)
        return check_full(store) if level == "full" else check_fast(store)

    yield run
    for store in stores:
        store.close()


def found(report: IntegrityReport) -> set[tuple[ViolationCode, EntityKind, str | None]]:
    return {(v.code, v.entity_kind, v.entity_id) for v in report.violations}


# --- clean projects ---------------------------------------------------------------------------------------------


def test_clean_project_has_no_findings(sample: Sample, check: Callable[[Path, str], IntegrityReport]) -> None:
    fast = check(sample.path, "fast")
    full = check(sample.path, "full")
    assert (fast.level, fast.checks, fast.violations, fast.complete) == ("fast", FAST_CHECKS, (), True)
    assert (full.level, full.checks, full.violations, full.complete) == ("full", FULL_CHECKS_V2, (), True)
    assert full.is_clean and full.is_sound and not full.has_corruption and not full.needs_review


def test_fast_check_after_opening_skips_what_opening_already_verified(sample: Sample, lock_for: LockFor) -> None:
    store = open_project(sample.path, lock=lock_for(sample.path))
    try:
        report = check_fast(store, skip_open_checks=True)
    finally:
        store.close()
    assert report.checks == FAST_CHECKS[3:]
    assert report.is_clean


def test_checking_never_writes(
    sample: Sample, snapshot: Snapshot, check: Callable[[Path, str], IntegrityReport]
) -> None:
    tamper(sample.path, ("UPDATE quotation SET text_snapshot = ?", ("x" * 10,)))  # something to report
    before = snapshot(sample.path.parent)
    mtime = sample.path.stat().st_mtime_ns
    assert not check(sample.path, "full").is_clean
    assert check(sample.path, "fast").is_clean  # snapshots are a full-check item
    assert snapshot(sample.path.parent) == before
    assert sample.path.stat().st_mtime_ns == mtime


# --- revisions ----------------------------------------------------------------------------------------------------


def test_altered_text_with_old_digest(sample: Sample, check: Callable[[Path, str], IntegrityReport]) -> None:
    altered = "X" + SECRET_TEXT[1:]  # same code-point length, so every CHECK still holds
    tamper(sample.path, ("UPDATE source_revision SET text = ? WHERE id = ?", (altered, sample.rev.id)))
    assert check(sample.path, "fast").is_clean  # the fast check does not hash text: documented cost trade-off
    full = check(sample.path, "full")
    assert found(full) == {
        (ViolationCode.TEXT_DIGEST_MISMATCH, EntityKind.SOURCE_REVISION, sample.rev.id),
        (ViolationCode.SNAPSHOT_MISMATCH, EntityKind.QUOTATION, sample.quotation.id),
    }
    assert all(v.severity is Severity.VIOLATION for v in full.violations)


def test_wrong_text_digest(sample: Sample, check: Callable[[Path, str], IntegrityReport]) -> None:
    # The plain document has no quotations, so its digest can change without breaking a foreign key.
    tamper(sample.path, ("UPDATE source_revision SET text_sha256 = ? WHERE id = ?", ("a" * 64, sample.plain.id)))
    assert found(check(sample.path, "full")) == {
        (ViolationCode.TEXT_DIGEST_MISMATCH, EntityKind.SOURCE_REVISION, sample.plain.id)
    }


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE source_revision SET original_bytes = X'00ff' WHERE id = ?",
        "UPDATE source_revision SET original_sha256 = '" + "b" * 64 + "' WHERE id = ?",
    ],
    ids=["altered-bytes", "wrong-digest"],
)
def test_original_bytes_and_digest(
    sample: Sample, check: Callable[[Path, str], IntegrityReport], statement: str
) -> None:
    tamper(sample.path, (statement, (sample.rev.id,)))
    assert found(check(sample.path, "full")) == {
        (ViolationCode.ORIGINAL_DIGEST_MISMATCH, EntityKind.SOURCE_REVISION, sample.rev.id)
    }


def test_wrong_code_point_length(sample: Sample, check: Callable[[Path, str], IntegrityReport]) -> None:
    tamper(
        sample.path,
        "PRAGMA ignore_check_constraints = ON",  # bypasses CHECK (length(text) = cp_length)
        ("UPDATE source_revision SET cp_length = cp_length + 1 WHERE id = ?", (sample.plain.id,)),
    )
    fast = check(sample.path, "fast")
    assert found(fast) == {(ViolationCode.STORED_VALUE_CONSTRAINT, EntityKind.SOURCE_REVISION, None)}
    assert fast.complete  # a broken CHECK is reported; the pages are intact, so the other checks still run
    assert found(check(sample.path, "full")) == {
        (ViolationCode.STORED_VALUE_CONSTRAINT, EntityKind.SOURCE_REVISION, None),
        (ViolationCode.CP_LENGTH_MISMATCH, EntityKind.SOURCE_REVISION, sample.plain.id),
    }


def test_nul_cr_and_invalid_utf8_in_revision_text(
    sample: Sample, check: Callable[[Path, str], IntegrityReport]
) -> None:
    tamper(
        sample.path,
        "PRAGMA ignore_check_constraints = ON",  # bypasses the U+0000 and length CHECKs
        ("UPDATE source_revision SET text = ?, cp_length = 3 WHERE id = ?", ("ab\x00cd\r", sample.plain.id)),
        # An encoded surrogate (ED A0 80) is not UTF-8: Python could never have written it.
        ("UPDATE code SET name = CAST(X'4aeda0804a' AS TEXT) WHERE id = ?", (sample.codes[3].id,)),
    )
    report = check(sample.path, "full")
    assert {
        (ViolationCode.TEXT_CONTAINS_NUL, EntityKind.SOURCE_REVISION, sample.plain.id),
        (ViolationCode.TEXT_CONTAINS_CR, EntityKind.SOURCE_REVISION, sample.plain.id),
        (ViolationCode.TEXT_DIGEST_MISMATCH, EntityKind.SOURCE_REVISION, sample.plain.id),
        (ViolationCode.CP_LENGTH_MISMATCH, EntityKind.SOURCE_REVISION, sample.plain.id),
        (ViolationCode.TEXT_NOT_UTF8, EntityKind.CODE, sample.codes[3].id),
    } <= found(report)


def test_documents_without_revisions_and_sequence_gaps(
    sample: Sample, check: Callable[[Path, str], IntegrityReport]
) -> None:
    orphan = new_id()
    tamper(
        sample.path,
        (
            "INSERT INTO document (id, name, created_at, created_by, modified_at, modified_by)"
            " VALUES (?, 'd', ?, ?, ?, ?)",
            (orphan, T, A, T, A),
        ),
        ("UPDATE source_revision SET seq = 2 WHERE id = ?", (sample.plain.id,)),
    )
    expected = {
        (ViolationCode.DOCUMENT_WITHOUT_REVISION, EntityKind.DOCUMENT, orphan),
        (ViolationCode.REVISION_SEQUENCE_GAP, EntityKind.DOCUMENT, sample.plain.document_id),
    }
    assert found(check(sample.path, "fast")) == expected
    assert found(check(sample.path, "full")) == expected


def test_project_row_count(sample: Sample, check: Callable[[Path, str], IntegrityReport]) -> None:
    tamper(sample.path, "DELETE FROM project_info")
    report = check(sample.path, "fast")
    assert [(v.code, v.count) for v in report.violations] == [(ViolationCode.PROJECT_INFO_COUNT, 0)]


def test_file_name_with_a_path(sample: Sample, check: Callable[[Path, str], IntegrityReport]) -> None:
    tamper(
        sample.path,
        ("UPDATE source_revision SET original_filename = ? WHERE id = ?", ("C:\\datos\\e.txt", sample.rev.id)),
    )
    assert found(check(sample.path, "full")) == {
        (ViolationCode.FILENAME_NOT_BARE, EntityKind.SOURCE_REVISION, sample.rev.id)
    }


# --- quotations -----------------------------------------------------------------------------------------------------


def test_snapshot_mismatch(sample: Sample, check: Callable[[Path, str], IntegrityReport]) -> None:
    tamper(sample.path, ("UPDATE quotation SET text_snapshot = ? WHERE id = ?", ("0123456789", sample.quotation.id)))
    assert check(sample.path, "fast").is_clean
    assert found(check(sample.path, "full")) == {
        (ViolationCode.SNAPSHOT_MISMATCH, EntityKind.QUOTATION, sample.quotation.id)
    }


def test_range_beyond_the_revision(sample: Sample, check: Callable[[Path, str], IntegrityReport]) -> None:
    n = sample.rev.cp_length
    # Every CHECK still holds: end > start and the snapshot has end - start code points.
    tamper(
        sample.path,
        (
            "UPDATE quotation SET start_cp = ?, end_cp = ?, text_snapshot = 'zz' WHERE id = ?",
            (n - 1, n + 1, sample.quotation.id),
        ),
    )
    for level in ("fast", "full"):
        assert found(check(sample.path, level)) == {
            (ViolationCode.QUOTATION_OUT_OF_RANGE, EntityKind.QUOTATION, sample.quotation.id)
        }


def test_broken_revision_binding(sample: Sample, check: Callable[[Path, str], IntegrityReport]) -> None:
    tamper(
        sample.path,
        "PRAGMA foreign_keys = OFF",  # bypasses the composite (revision, document, text digest) foreign key
        ("UPDATE quotation SET revision_text_sha256 = ? WHERE id = ?", ("b" * 64, sample.quotation.id)),
    )
    report = check(sample.path, "fast")
    assert found(report) == {(ViolationCode.FOREIGN_KEY_BROKEN, EntityKind.QUOTATION, sample.quotation.id)}
    assert report.has_corruption and not report.is_sound


def test_missing_referenced_entities(sample: Sample, check: Callable[[Path, str], IntegrityReport]) -> None:
    tamper(
        sample.path,
        "PRAGMA foreign_keys = OFF",  # bypasses RESTRICT and CASCADE
        ("DELETE FROM code WHERE id = ?", (sample.codes[0].id,)),  # coded, and the parent of another code
        ("DELETE FROM source_revision WHERE id = ?", (sample.rev.id,)),  # quoted
    )
    report = check(sample.path, "full")
    assert {
        (ViolationCode.FOREIGN_KEY_BROKEN, EntityKind.CODING, sample.coding.id),
        (ViolationCode.FOREIGN_KEY_BROKEN, EntityKind.CODE, sample.codes[1].id),
        (ViolationCode.FOREIGN_KEY_BROKEN, EntityKind.QUOTATION, sample.quotation.id),
        (ViolationCode.DOCUMENT_WITHOUT_REVISION, EntityKind.DOCUMENT, sample.rev.document_id),
    } == found(report)


def test_historical_quotation_is_a_review_item_not_corruption(
    sample: Sample, check: Callable[[Path, str], IntegrityReport]
) -> None:
    """ADR-005 / DATA_MODEL §3, §6: a quotation on an older revision is listed for review; its data is valid."""
    newer = "segunda version"
    tamper(
        sample.path,
        (
            "INSERT INTO source_revision SELECT ?, document_id, 2, original_bytes, original_sha256, original_filename,"
            " source_format, extractor_version, encoding, had_bom, eol_style, ?, ?, ?, nfc_stable, created_at"
            " FROM source_revision WHERE id = ?",
            (new_id(), newer, sha256_text(newer), len(newer), sample.rev.id),
        ),
    )
    for level in ("fast", "full"):
        report = check(sample.path, level)
        assert found(report) == {
            (ViolationCode.QUOTATION_ON_HISTORICAL_REVISION, EntityKind.QUOTATION, sample.quotation.id)
        }
        assert report.needs_review and report.is_sound and not report.has_corruption
        assert report.violations[0].severity is Severity.REVIEW


def test_coding_on_a_non_codable_code_is_a_review_item(
    sample: Sample, check: Callable[[Path, str], IntegrityReport]
) -> None:
    tamper(sample.path, ("UPDATE code SET is_codable = 0 WHERE id = ?", (sample.codes[0].id,)))
    report = check(sample.path, "fast")
    assert found(report) == {(ViolationCode.CODING_ON_NON_CODABLE_CODE, EntityKind.CODING, sample.coding.id)}
    assert report.is_sound and report.needs_review


# --- code hierarchy -----------------------------------------------------------------------------------------------


def test_code_cycles_of_any_length(sample: Sample, check: Callable[[Path, str], IntegrityReport]) -> None:
    root, child, grandchild, other = sample.codes
    extra = [new_id() for _ in range(3)]
    tamper(
        sample.path,
        # root -> child -> grandchild -> root: a three-code cycle (every parent exists, so no constraint objects).
        ("UPDATE code SET parent_id = ? WHERE id = ?", (grandchild.id, root.id)),
        # A separate two-code cycle, plus a code hanging below it that is not itself on the cycle.
        *[
            (
                "INSERT INTO code (id, parent_id, name, created_at, created_by, modified_at, modified_by)"
                " VALUES (?, NULL, ?, ?, ?, ?, ?)",
                (code_id, f"extra {i}", T, A, T, A),
            )
            for i, code_id in enumerate(extra)
        ],
        ("UPDATE code SET parent_id = ? WHERE id = ?", (extra[1], extra[0])),
        ("UPDATE code SET parent_id = ? WHERE id = ?", (extra[0], extra[1])),
        ("UPDATE code SET parent_id = ? WHERE id = ?", (extra[0], extra[2])),
        "PRAGMA ignore_check_constraints = ON",  # bypasses CHECK (parent_id <> id) for a one-code cycle
        ("UPDATE code SET parent_id = id WHERE id = ?", (other.id,)),
    )
    cycle = {
        (ViolationCode.CODE_CYCLE, EntityKind.CODE, code_id)
        for code_id in (root.id, child.id, grandchild.id, extra[0], extra[1], other.id)
    }
    assert found(check(sample.path, "full")) == cycle | {(ViolationCode.STORED_VALUE_CONSTRAINT, EntityKind.CODE, None)}


def test_long_hierarchies_are_checked_without_recursion(
    sample: Sample, check: Callable[[Path, str], IntegrityReport]
) -> None:
    chain = [new_id() for _ in range(3000)]
    rows = [(code_id, chain[i - 1] if i else None, f"n{i}", T, A, T, A) for i, code_id in enumerate(chain)]
    conn = sqlite3.connect(sample.path, autocommit=True)
    try:
        conn.execute("BEGIN")
        conn.executemany(
            "INSERT INTO code (id, parent_id, name, created_at, created_by, modified_at, modified_by)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            rows,
        )
        conn.execute("UPDATE code SET parent_id = ? WHERE id = ?", (chain[-1], chain[0]))  # one 3000-code cycle
        conn.execute("COMMIT")
    finally:
        conn.close()
    report = check(sample.path, "full")
    assert len(report.by_code(ViolationCode.CODE_CYCLE)) == integrity.MAX_PER_CODE  # the report stays bounded
    assert report.truncated and report.total(ViolationCode.CODE_CYCLE) == 3000


# --- structural damage ------------------------------------------------------------------------------------------


def _flip(path: Path, page: int, offset: int, value: int) -> None:
    conn = sqlite3.connect(path, autocommit=True)
    try:
        page_size = conn.execute("PRAGMA page_size").fetchone()[0]
    finally:
        conn.close()
    data = bytearray(path.read_bytes())
    data[(page - 1) * page_size + offset] = value
    path.write_bytes(bytes(data))


def _root(path: Path, name: str) -> int:
    conn = sqlite3.connect(path, autocommit=True)
    try:
        page: int = conn.execute("SELECT rootpage FROM sqlite_schema WHERE name = ?", (name,)).fetchone()[0]
    finally:
        conn.close()
    return page


def test_page_corruption(sample: Sample, check: Callable[[Path, str], IntegrityReport], lock_for: LockFor) -> None:
    _flip(sample.path, _root(sample.path, "author"), 0, 0x00)  # not a valid b-tree page type
    for level in ("fast", "full"):
        store = open_existing(sample.path, max_user_version=schema.CURRENT_SCHEMA_VERSION, lock=lock_for(sample.path))
        try:
            report = check_full(store) if level == "full" else check_fast(store)
            # SQLite aborts the check on this page: reported, and the connection is not trusted any more.
            assert store.was_invalidated
        finally:
            store.close()
        assert ViolationCode.PAGE_CORRUPTION in {v.code for v in report.violations}
        assert report.has_corruption and not report.complete
        assert Check.PROJECT_INFO not in report.checks  # nothing is read from a damaged file after that


def test_index_damage_needs_the_full_check(sample: Sample, check: Callable[[Path, str], IntegrityReport]) -> None:
    """``quick_check`` does not verify index contents; ``integrity_check`` does."""
    page = _root(sample.path, "code_sibling_name")
    conn = sqlite3.connect(sample.path, autocommit=True)
    try:
        page_size = conn.execute("PRAGMA page_size").fetchone()[0]
    finally:
        conn.close()
    data = bytearray(sample.path.read_bytes())
    data[page * page_size - 2] ^= 0x01  # one byte of the last index entry's key
    sample.path.write_bytes(bytes(data))
    assert check(sample.path, "fast").is_clean
    full = check(sample.path, "full")
    assert ViolationCode.INDEX_INCONSISTENT in {v.code for v in full.violations}
    assert full.by_code(ViolationCode.INDEX_INCONSISTENT)[0].entity_kind is EntityKind.CODE


def test_unexpected_schema_stops_the_check(sample: Sample, check: Callable[[Path, str], IntegrityReport]) -> None:
    tamper(sample.path, "CREATE TABLE extra (x TEXT)", "CREATE TRIGGER t AFTER INSERT ON author BEGIN SELECT 1; END")
    report = check(sample.path, "full")
    assert [(v.code, v.count) for v in report.violations] == [(ViolationCode.SCHEMA_MISMATCH, 2)]
    assert report.checks == (Check.SCHEMA,) and not report.complete


def test_unreadable_databases_raise_typed_errors(sample: Sample, lock_for: LockFor) -> None:
    store = open_existing(sample.path, max_user_version=schema.CURRENT_SCHEMA_VERSION, lock=lock_for(sample.path))
    store.close()
    with pytest.raises(StorageError) as closed:
        check_full(store)
    assert closed.value.code is ErrorCode.CONNECTION_UNUSABLE
    _flip(sample.path, 1, 100, 0x00)  # the schema table's own page: nothing can be read
    with pytest.raises(IntegrityError) as broken:
        damaged = open_existing(sample.path, max_user_version=schema.CURRENT_SCHEMA_VERSION, lock=lock_for(sample.path))
        try:
            check_full(damaged)
        finally:
            damaged.close()
    assert broken.value.code is ErrorCode.DATABASE_CORRUPT


# --- report model -------------------------------------------------------------------------------------------------


def test_severities_and_ordering() -> None:
    corruption = {code for code in ViolationCode if integrity.severity_of(code) is Severity.CORRUPTION}
    review = {code for code in ViolationCode if integrity.severity_of(code) is Severity.REVIEW}
    assert corruption == {
        ViolationCode.SCHEMA_MISMATCH,
        ViolationCode.PAGE_CORRUPTION,
        ViolationCode.INDEX_INCONSISTENT,
        ViolationCode.STORED_VALUE_CONSTRAINT,
        ViolationCode.FOREIGN_KEY_BROKEN,
    }
    assert review == {ViolationCode.QUOTATION_ON_HISTORICAL_REVISION, ViolationCode.CODING_ON_NON_CODABLE_CODE}


def test_reports_are_bounded(
    sample: Sample, monkeypatch: pytest.MonkeyPatch, check: Callable[[Path, str], IntegrityReport]
) -> None:
    monkeypatch.setattr(integrity, "MAX_PER_CODE", 2)
    tamper(
        sample.path,
        *[
            (
                "INSERT INTO document (id, name, created_at, created_by, modified_at, modified_by)"
                " VALUES (?, 'd', ?, ?, ?, ?)",
                (new_id(), T, A, T, A),
            )
            for _ in range(5)
        ],
    )
    report = check(sample.path, "fast")
    assert len(report.by_code(ViolationCode.DOCUMENT_WITHOUT_REVISION)) == 2 and report.truncated


def test_reports_and_errors_hold_no_content(
    sample: Sample,
    check: Callable[[Path, str], IntegrityReport],
    tmp_path: Path,
    secret_strings: tuple[str, ...],
    lock_for: LockFor,
) -> None:
    tamper(
        sample.path,
        ("UPDATE source_revision SET text = ? WHERE id = ?", ("Y" + SECRET_TEXT[1:], sample.rev.id)),
        ("UPDATE source_revision SET original_bytes = ? WHERE id = ?", (SECRET_BYTES + b"!", sample.rev.id)),
        "PRAGMA ignore_check_constraints = ON",
        ("UPDATE code SET name = ? WHERE id = ?", (SECRET_CODE + "\x00", sample.codes[1].id)),
        ("UPDATE code SET parent_id = id WHERE id = ?", (sample.codes[0].id,)),
    )
    report = check(sample.path, "full")
    assert len(report.violations) >= 5
    errors: list[AppError] = []
    _flip(sample.path, 1, 100, 0x00)
    try:
        store = open_existing(sample.path, max_user_version=schema.CURRENT_SCHEMA_VERSION, lock=lock_for(sample.path))
        try:
            check_full(store)
        finally:
            store.close()
    except AppError as exc:
        errors.append(exc)
    assert errors
    rendered = repr(report) + str(report) + "".join(f"{e} {e!r} {dict(e.detail)!r}" for e in errors)
    for error in errors:
        assert error.__cause__ is None and (error.__context__ is None or error.__suppress_context__)
    for secret in (SECRET_TEXT, SECRET_TEXT[:20], SECRET_CODE, repr(SECRET_BYTES), "CONFIDENCIALES", str(tmp_path)):
        assert secret not in rendered
    for secret in secret_strings:
        assert secret not in rendered
    assert os.fspath(sample.path) not in rendered


# --- golden schema v1 reports (Stage A7.1) --------------------------------------------------------------------------
# The reports below are literal values captured from the checker as it was before it became schema-version-aware
# (commit e833fb2). They are NOT computed by the code under test. A change to any of them is a change of the v1
# integrity contract, which migrating v1 projects depends on (``check_full_v1``).

G_DOC1 = DocumentId("11111111-1111-4111-8111-111111111111")
G_REV1 = RevisionId("22222222-2222-4222-8222-222222222222")
G_DOC2 = DocumentId("33333333-3333-4333-8333-333333333333")
G_REV2 = RevisionId("44444444-4444-4444-8444-444444444444")
G_QUO = QuotationId("55555555-5555-4555-8555-555555555555")
G_ROOT = CodeId("66666666-6666-4666-8666-666666666666")
G_CHILD = CodeId("77777777-7777-4777-8777-777777777777")
G_GRAND = CodeId("88888888-8888-4888-8888-888888888888")
G_OTHER = CodeId("99999999-9999-4999-8999-999999999999")
G_CODING = CodingId("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
G_REV3 = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
G_DOC3 = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"
G_TEXT = "Entrevista 7: Jose\N{COMBINING ACUTE ACCENT} dijo \U0001f6b2 esto."

type Shape = tuple[
    str,
    tuple[str, ...],
    tuple[tuple[str, str, str | None, int], ...],
    bool,
    bool,
    tuple[tuple[str, int], ...],
]


def shape(report: IntegrityReport) -> Shape:
    """Every field of a report as plain literals (no enum or dataclass), in the order the report holds them."""
    return (
        report.level,
        tuple(c.value for c in report.checks),
        tuple((v.code.value, v.entity_kind.value, v.entity_id, v.count) for v in report.violations),
        report.complete,
        report.truncated,
        tuple((c.value, n) for c, n in report.totals),
    )


@pytest.fixture
def golden(created_v1_project: ProjectFactory, lock_for: LockFor) -> Path:
    """A genuine schema-v1 project with fixed ids and text: two documents, a quotation, four codes, one coding.

    Built by ``create_v1_project`` and filled through ``open_project`` while the current version is named v1 (the
    patch is undone before the fixture returns), so it stays a v1 project after production moves to a later schema.
    """
    path = created_v1_project()
    patch = pytest.MonkeyPatch()  # private: ``undo`` below restores only this patch, never the test's own
    patch.setattr(schema, "CURRENT_SCHEMA_VERSION", 1)
    try:
        store = open_project(path, lock=lock_for(path))
    except BaseException:
        patch.undo()
        raise
    try:
        doc1 = Document(G_DOC1, "Entrevista", "", T, A, T, A)
        raw = G_TEXT.encode("utf-8")
        rev1 = SourceRevision(
            G_REV1, G_DOC1, 1, raw, sha256_bytes(raw), "entrevista.txt", "txt", None, "utf-8", False,
            "none", G_TEXT, sha256_text(G_TEXT), len(G_TEXT), False, T,
        )  # fmt: skip
        doc2 = Document(G_DOC2, "Notas", "", T, A, T, A)
        rev2 = SourceRevision(
            G_REV2, G_DOC2, 1, b"texto sin citas", sha256_bytes(b"texto sin citas"), "notas.txt", "txt", None,
            "utf-8", False, "none", "texto sin citas", sha256_text("texto sin citas"), 15, True, T,
        )  # fmt: skip
        quo = Quotation(
            G_QUO, G_DOC1, CpRange(G_REV1, rev1.text_sha256, CodePoint(0), CodePoint(10)), G_TEXT[0:10], "", T, A, T, A
        )
        codes = (
            Code(G_ROOT, None, "Raiz", None, "", True, T, A, T, A),
            Code(G_CHILD, G_ROOT, "Hijo", None, "", True, T, A, T, A),
            Code(G_GRAND, G_CHILD, "Nieto", None, "", True, T, A, T, A),
            Code(G_OTHER, None, "Otra rama", None, "", True, T, A, T, A),
        )
        with store.transaction() as tx:
            repo.insert_document(tx, doc1, rev1)
            repo.insert_document(tx, doc2, rev2)
            repo.insert_quotation(tx, quo)
            for code in codes:
                repo.insert_code(tx, code)
            repo.insert_coding(tx, Coding(G_CODING, G_QUO, G_ROOT, T, A))
    finally:
        store.close()
        patch.undo()
    return path


def _second_revision() -> tuple[str, tuple[Any, ...]]:
    text = "segunda version"
    raw = text.encode("utf-8")
    return (
        "INSERT INTO source_revision (id, document_id, seq, original_bytes, original_sha256, original_filename,"
        " source_format, extractor_version, encoding, had_bom, eol_style, text, text_sha256, cp_length, nfc_stable,"
        " created_at) VALUES (?, ?, 2, ?, ?, 'v2.txt', 'txt', NULL, 'utf-8', 0, 'none', ?, ?, ?, 1, ?)",
        (G_REV3, G_DOC1, raw, sha256_bytes(raw), text, sha256_text(text), len(text), T),
    )


GOLDEN_DAMAGE: dict[str, tuple[str | tuple[str, tuple[Any, ...]], ...]] = {
    "clean": (),
    "text_digest": (("UPDATE source_revision SET text = ? WHERE id = ?", ("X" + G_TEXT[1:], G_REV1)),),
    "original_bytes": (("UPDATE source_revision SET original_bytes = ? WHERE id = ?", (b"otros bytes", G_REV2)),),
    "revision_shape": (
        (
            "INSERT INTO document (id, name, created_at, created_by, modified_at, modified_by)"
            " VALUES (?, 'Huerfano', ?, ?, ?, ?)",
            (G_DOC3, T, A, T, A),
        ),
        ("UPDATE source_revision SET seq = 3 WHERE id = ?", (G_REV2,)),
    ),
    "file_name_path": (("UPDATE source_revision SET original_filename = 'C:/carpeta/x.txt' WHERE id = ?", (G_REV2,)),),
    "range_beyond": (
        "PRAGMA ignore_check_constraints = ON",
        ("UPDATE quotation SET end_cp = 999, text_snapshot = ? WHERE id = ?", ("x" * 999, G_QUO)),
    ),
    "cycle": (("UPDATE code SET parent_id = ? WHERE id = ?", (G_GRAND, G_ROOT)),),
    "non_codable": (("UPDATE code SET is_codable = 0 WHERE id = ?", (G_ROOT,)),),
    "historical_revision": (_second_revision(),),
    "missing_parent": ("PRAGMA foreign_keys = OFF", ("DELETE FROM code WHERE id = ?", (G_ROOT,))),
    "invalid_utf8": (("UPDATE code SET description = CAST(x'ff' AS TEXT) WHERE id = ?", (G_OTHER,)),),
    "nul_in_text": (
        "PRAGMA ignore_check_constraints = ON",
        ("UPDATE document SET name = 'a' || char(0) || 'b' WHERE id = ?", (G_DOC2,)),
    ),
    "unexpected_schema": (
        "CREATE TABLE extra (x TEXT)",
        "CREATE TRIGGER t AFTER INSERT ON author BEGIN SELECT 1; END",
    ),
    "several": (
        ("UPDATE source_revision SET text = ? WHERE id = ?", ("X" + G_TEXT[1:], G_REV1)),
        ("UPDATE code SET parent_id = ? WHERE id = ?", (G_GRAND, G_ROOT)),
        ("UPDATE code SET is_codable = 0 WHERE id = ?", (G_OTHER,)),
        ("UPDATE source_revision SET original_filename = '..' WHERE id = ?", (G_REV2,)),
        _second_revision(),
    ),
}

FAST_NAMES = ("schema", "quick_check", "foreign_keys", "project_info", "revisions", "quotation_ranges", "review_items")
FULL_NAMES = (
    "schema",
    "integrity_check",
    "foreign_keys",
    "project_info",
    "revisions",
    "quotation_ranges",
    "review_items",
    "revision_content",
    "text_encoding",
    "snapshots",
    "code_hierarchy",
    "file_names",
)


def rep(
    level: str,
    violations: tuple[tuple[str, str, str | None, int], ...] = (),
    totals: tuple[tuple[str, int], ...] = (),
    *,
    checks: tuple[str, ...] | None = None,
    complete: bool = True,
) -> Shape:
    """A literal report: the fixed list of checks of its level unless the run stopped early."""
    names = checks if checks is not None else (FAST_NAMES if level == "fast" else FULL_NAMES)
    return (level, names, violations, complete, False, totals)


# name -> (check_fast, check_full, check_full_v1), captured before the refactor.
GOLDEN_REPORTS: dict[str, tuple[Shape, Shape, Shape]] = {
    "clean": (
        rep("fast", (), ()),
        rep("full", (), ()),
        rep("full", (), ()),
    ),
    "text_digest": (
        rep("fast", (), ()),
        rep(
            "full",
            (
                ("SNAPSHOT_MISMATCH", "quotation", "55555555-5555-4555-8555-555555555555", 1),
                ("TEXT_DIGEST_MISMATCH", "source_revision", "22222222-2222-4222-8222-222222222222", 1),
            ),
            (("SNAPSHOT_MISMATCH", 1), ("TEXT_DIGEST_MISMATCH", 1)),
        ),
        rep(
            "full",
            (
                ("SNAPSHOT_MISMATCH", "quotation", "55555555-5555-4555-8555-555555555555", 1),
                ("TEXT_DIGEST_MISMATCH", "source_revision", "22222222-2222-4222-8222-222222222222", 1),
            ),
            (("SNAPSHOT_MISMATCH", 1), ("TEXT_DIGEST_MISMATCH", 1)),
        ),
    ),
    "original_bytes": (
        rep("fast", (), ()),
        rep(
            "full",
            (("ORIGINAL_DIGEST_MISMATCH", "source_revision", "44444444-4444-4444-8444-444444444444", 1),),
            (("ORIGINAL_DIGEST_MISMATCH", 1),),
        ),
        rep(
            "full",
            (("ORIGINAL_DIGEST_MISMATCH", "source_revision", "44444444-4444-4444-8444-444444444444", 1),),
            (("ORIGINAL_DIGEST_MISMATCH", 1),),
        ),
    ),
    "revision_shape": (
        rep(
            "fast",
            (
                ("DOCUMENT_WITHOUT_REVISION", "document", "cccccccc-cccc-4ccc-8ccc-cccccccccccc", 1),
                ("REVISION_SEQUENCE_GAP", "document", "33333333-3333-4333-8333-333333333333", 1),
            ),
            (("DOCUMENT_WITHOUT_REVISION", 1), ("REVISION_SEQUENCE_GAP", 1)),
        ),
        rep(
            "full",
            (
                ("DOCUMENT_WITHOUT_REVISION", "document", "cccccccc-cccc-4ccc-8ccc-cccccccccccc", 1),
                ("REVISION_SEQUENCE_GAP", "document", "33333333-3333-4333-8333-333333333333", 1),
            ),
            (("DOCUMENT_WITHOUT_REVISION", 1), ("REVISION_SEQUENCE_GAP", 1)),
        ),
        rep(
            "full",
            (
                ("DOCUMENT_WITHOUT_REVISION", "document", "cccccccc-cccc-4ccc-8ccc-cccccccccccc", 1),
                ("REVISION_SEQUENCE_GAP", "document", "33333333-3333-4333-8333-333333333333", 1),
            ),
            (("DOCUMENT_WITHOUT_REVISION", 1), ("REVISION_SEQUENCE_GAP", 1)),
        ),
    ),
    "file_name_path": (
        rep("fast", (), ()),
        rep(
            "full",
            (("FILENAME_NOT_BARE", "source_revision", "44444444-4444-4444-8444-444444444444", 1),),
            (("FILENAME_NOT_BARE", 1),),
        ),
        rep(
            "full",
            (("FILENAME_NOT_BARE", "source_revision", "44444444-4444-4444-8444-444444444444", 1),),
            (("FILENAME_NOT_BARE", 1),),
        ),
    ),
    "range_beyond": (
        rep(
            "fast",
            (("QUOTATION_OUT_OF_RANGE", "quotation", "55555555-5555-4555-8555-555555555555", 1),),
            (("QUOTATION_OUT_OF_RANGE", 1),),
        ),
        rep(
            "full",
            (("QUOTATION_OUT_OF_RANGE", "quotation", "55555555-5555-4555-8555-555555555555", 1),),
            (("QUOTATION_OUT_OF_RANGE", 1),),
        ),
        rep(
            "full",
            (("QUOTATION_OUT_OF_RANGE", "quotation", "55555555-5555-4555-8555-555555555555", 1),),
            (("QUOTATION_OUT_OF_RANGE", 1),),
        ),
    ),
    "cycle": (
        rep("fast", (), ()),
        rep(
            "full",
            (
                ("CODE_CYCLE", "code", "66666666-6666-4666-8666-666666666666", 1),
                ("CODE_CYCLE", "code", "77777777-7777-4777-8777-777777777777", 1),
                ("CODE_CYCLE", "code", "88888888-8888-4888-8888-888888888888", 1),
            ),
            (("CODE_CYCLE", 3),),
        ),
        rep(
            "full",
            (
                ("CODE_CYCLE", "code", "66666666-6666-4666-8666-666666666666", 1),
                ("CODE_CYCLE", "code", "77777777-7777-4777-8777-777777777777", 1),
                ("CODE_CYCLE", "code", "88888888-8888-4888-8888-888888888888", 1),
            ),
            (("CODE_CYCLE", 3),),
        ),
    ),
    "non_codable": (
        rep(
            "fast",
            (("CODING_ON_NON_CODABLE_CODE", "coding", "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa", 1),),
            (("CODING_ON_NON_CODABLE_CODE", 1),),
        ),
        rep(
            "full",
            (("CODING_ON_NON_CODABLE_CODE", "coding", "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa", 1),),
            (("CODING_ON_NON_CODABLE_CODE", 1),),
        ),
        rep(
            "full",
            (("CODING_ON_NON_CODABLE_CODE", "coding", "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa", 1),),
            (("CODING_ON_NON_CODABLE_CODE", 1),),
        ),
    ),
    "historical_revision": (
        rep(
            "fast",
            (("QUOTATION_ON_HISTORICAL_REVISION", "quotation", "55555555-5555-4555-8555-555555555555", 1),),
            (("QUOTATION_ON_HISTORICAL_REVISION", 1),),
        ),
        rep(
            "full",
            (("QUOTATION_ON_HISTORICAL_REVISION", "quotation", "55555555-5555-4555-8555-555555555555", 1),),
            (("QUOTATION_ON_HISTORICAL_REVISION", 1),),
        ),
        rep(
            "full",
            (("QUOTATION_ON_HISTORICAL_REVISION", "quotation", "55555555-5555-4555-8555-555555555555", 1),),
            (("QUOTATION_ON_HISTORICAL_REVISION", 1),),
        ),
    ),
    "missing_parent": (
        rep(
            "fast",
            (
                ("FOREIGN_KEY_BROKEN", "code", "77777777-7777-4777-8777-777777777777", 1),
                ("FOREIGN_KEY_BROKEN", "coding", "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa", 1),
            ),
            (("FOREIGN_KEY_BROKEN", 2),),
        ),
        rep(
            "full",
            (
                ("FOREIGN_KEY_BROKEN", "code", "77777777-7777-4777-8777-777777777777", 1),
                ("FOREIGN_KEY_BROKEN", "coding", "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa", 1),
            ),
            (("FOREIGN_KEY_BROKEN", 2),),
        ),
        rep(
            "full",
            (
                ("FOREIGN_KEY_BROKEN", "code", "77777777-7777-4777-8777-777777777777", 1),
                ("FOREIGN_KEY_BROKEN", "coding", "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa", 1),
            ),
            (("FOREIGN_KEY_BROKEN", 2),),
        ),
    ),
    "invalid_utf8": (
        rep("fast", (), ()),
        rep("full", (("TEXT_NOT_UTF8", "code", "99999999-9999-4999-8999-999999999999", 1),), (("TEXT_NOT_UTF8", 1),)),
        rep("full", (("TEXT_NOT_UTF8", "code", "99999999-9999-4999-8999-999999999999", 1),), (("TEXT_NOT_UTF8", 1),)),
    ),
    "nul_in_text": (
        rep("fast", (("STORED_VALUE_CONSTRAINT", "document", None, 1),), (("STORED_VALUE_CONSTRAINT", 1),)),
        rep(
            "full",
            (
                ("STORED_VALUE_CONSTRAINT", "document", None, 1),
                ("TEXT_CONTAINS_NUL", "document", "33333333-3333-4333-8333-333333333333", 1),
            ),
            (("STORED_VALUE_CONSTRAINT", 1), ("TEXT_CONTAINS_NUL", 1)),
        ),
        rep(
            "full",
            (
                ("STORED_VALUE_CONSTRAINT", "document", None, 1),
                ("TEXT_CONTAINS_NUL", "document", "33333333-3333-4333-8333-333333333333", 1),
            ),
            (("STORED_VALUE_CONSTRAINT", 1), ("TEXT_CONTAINS_NUL", 1)),
        ),
    ),
    "unexpected_schema": (
        rep(
            "fast",
            (("SCHEMA_MISMATCH", "schema", None, 2),),
            (("SCHEMA_MISMATCH", 1),),
            checks=("schema",),
            complete=False,
        ),
        rep(
            "full",
            (("SCHEMA_MISMATCH", "schema", None, 2),),
            (("SCHEMA_MISMATCH", 1),),
            checks=("schema",),
            complete=False,
        ),
        rep(
            "full",
            (("SCHEMA_MISMATCH", "schema", None, 2),),
            (("SCHEMA_MISMATCH", 1),),
            checks=("schema",),
            complete=False,
        ),
    ),
    "several": (
        rep(
            "fast",
            (("QUOTATION_ON_HISTORICAL_REVISION", "quotation", "55555555-5555-4555-8555-555555555555", 1),),
            (("QUOTATION_ON_HISTORICAL_REVISION", 1),),
        ),
        rep(
            "full",
            (
                ("CODE_CYCLE", "code", "66666666-6666-4666-8666-666666666666", 1),
                ("CODE_CYCLE", "code", "77777777-7777-4777-8777-777777777777", 1),
                ("CODE_CYCLE", "code", "88888888-8888-4888-8888-888888888888", 1),
                ("FILENAME_NOT_BARE", "source_revision", "44444444-4444-4444-8444-444444444444", 1),
                ("SNAPSHOT_MISMATCH", "quotation", "55555555-5555-4555-8555-555555555555", 1),
                ("TEXT_DIGEST_MISMATCH", "source_revision", "22222222-2222-4222-8222-222222222222", 1),
                ("QUOTATION_ON_HISTORICAL_REVISION", "quotation", "55555555-5555-4555-8555-555555555555", 1),
            ),
            (
                ("CODE_CYCLE", 3),
                ("FILENAME_NOT_BARE", 1),
                ("QUOTATION_ON_HISTORICAL_REVISION", 1),
                ("SNAPSHOT_MISMATCH", 1),
                ("TEXT_DIGEST_MISMATCH", 1),
            ),
        ),
        rep(
            "full",
            (
                ("CODE_CYCLE", "code", "66666666-6666-4666-8666-666666666666", 1),
                ("CODE_CYCLE", "code", "77777777-7777-4777-8777-777777777777", 1),
                ("CODE_CYCLE", "code", "88888888-8888-4888-8888-888888888888", 1),
                ("FILENAME_NOT_BARE", "source_revision", "44444444-4444-4444-8444-444444444444", 1),
                ("SNAPSHOT_MISMATCH", "quotation", "55555555-5555-4555-8555-555555555555", 1),
                ("TEXT_DIGEST_MISMATCH", "source_revision", "22222222-2222-4222-8222-222222222222", 1),
                ("QUOTATION_ON_HISTORICAL_REVISION", "quotation", "55555555-5555-4555-8555-555555555555", 1),
            ),
            (
                ("CODE_CYCLE", 3),
                ("FILENAME_NOT_BARE", 1),
                ("QUOTATION_ON_HISTORICAL_REVISION", 1),
                ("SNAPSHOT_MISMATCH", 1),
                ("TEXT_DIGEST_MISMATCH", 1),
            ),
        ),
    ),
}


def _golden_shapes(path: Path, lock_for: LockFor) -> tuple[Shape, Shape, Shape]:
    """The three reports of one file, each on a fresh opening: the fast and the full check of schema v1 (what
    ``check_fast`` and ``check_full`` ran while v1 was the current version) and ``check_full_v1``."""
    runs: tuple[Callable[[ProjectStore], IntegrityReport], ...] = (
        lambda store: integrity._run(store, "fast", skip_open_checks=False, version=1),
        lambda store: integrity._run(store, "full", skip_open_checks=False, version=1),
        integrity.check_full_v1,
    )
    shapes: list[Shape] = []
    for run in runs:
        store = open_existing(path, max_user_version=1, lock=lock_for(path))
        try:
            shapes.append(shape(run(store)))
        finally:
            store.close()
    return shapes[0], shapes[1], shapes[2]


def _damaged_copy(golden: Path, tmp_path: Path, name: str) -> Path:
    copy = tmp_path / f"{name}.aspicio"
    shutil.copyfile(golden, copy)
    tamper(copy, *GOLDEN_DAMAGE[name])
    return copy


def test_every_golden_scenario_has_a_literal_report() -> None:
    assert GOLDEN_DAMAGE.keys() == GOLDEN_REPORTS.keys()
    assert {"clean", "cycle", "several", "unexpected_schema", "missing_parent"} <= GOLDEN_REPORTS.keys()


@pytest.mark.parametrize("name", list(GOLDEN_DAMAGE))
def test_v1_reports_equal_the_literal_golden_reports(
    golden: Path, lock_for: LockFor, tmp_path: Path, name: str
) -> None:
    """Fast, full and full-v1 reports (checks, violations and their order, counts, totals) equal the literals."""
    fast, full, full_v1 = _golden_shapes(_damaged_copy(golden, tmp_path, name), lock_for)
    expected_fast, expected_full, expected_full_v1 = GOLDEN_REPORTS[name]
    assert fast == expected_fast
    assert full == expected_full
    assert full_v1 == expected_full_v1


@pytest.mark.parametrize("name", list(GOLDEN_DAMAGE))
def test_check_full_v1_stays_pinned_to_v1_when_the_current_version_moves(
    golden: Path, lock_for: LockFor, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    copy = _damaged_copy(golden, tmp_path, name)
    store = open_existing(copy, max_user_version=1, lock=lock_for(copy))
    try:
        monkeypatch.setattr(schema, "CURRENT_SCHEMA_VERSION", schema.CURRENT_SCHEMA_VERSION + 1)  # a later schema
        assert shape(integrity.check_full_v1(store)) == GOLDEN_REPORTS[name][2]
    finally:
        monkeypatch.undo()
        store.close()


@pytest.mark.parametrize(
    "version", [0, schema.CURRENT_SCHEMA_VERSION + 1, schema.CURRENT_SCHEMA_VERSION + 2, -1, 99, True, 1.0, "1", None]
)
def test_unsupported_versions_are_refused_and_never_read_as_v1(golden: Path, lock_for: LockFor, version: Any) -> None:
    store = open_existing(golden, max_user_version=1, lock=lock_for(golden))
    try:
        for skip_open_checks in (True, False):
            for level in ("fast", "full"):
                with pytest.raises(ValueError):
                    integrity._run(store, level, skip_open_checks=skip_open_checks, version=version)
        with pytest.raises(ValueError):
            integrity._text_columns(version)
        with store.read() as read, pytest.raises(ValueError):
            integrity._application(read, integrity._Collector(), full=True, version=version)
    finally:
        store.close()


@pytest.mark.parametrize("skip_open_checks", [True, False])
def test_the_current_version_checkers_refuse_a_version_without_checks(
    golden: Path, lock_for: LockFor, monkeypatch: pytest.MonkeyPatch, skip_open_checks: bool
) -> None:
    """With ``skip_open_checks`` the schema comparison is skipped; the version must still be refused, not read as v1."""
    store = open_existing(golden, max_user_version=1, lock=lock_for(golden))
    try:
        monkeypatch.setattr(schema, "CURRENT_SCHEMA_VERSION", schema.CURRENT_SCHEMA_VERSION + 1)
        with pytest.raises(ValueError):
            check_fast(store, skip_open_checks=skip_open_checks)
        with pytest.raises(ValueError):
            check_full(store)
    finally:
        monkeypatch.undo()
        store.close()


def test_text_columns_by_version() -> None:
    assert set(integrity._TEXT_COLUMNS_BY_VERSION) == {integrity.V1, integrity.V2, integrity.V3} == {1, 2, 3}
    assert integrity._text_columns(1) is integrity._TEXT_COLUMNS_V1
    assert integrity._text_columns(2) is integrity._TEXT_COLUMNS_V2
    assert integrity._text_columns(3) is integrity._TEXT_COLUMNS_V3
    audit = ("created_at", "created_by", "modified_at", "modified_by")
    # The v1 mapping is a frozen contract (check_full_v1 and every v1 golden depend on it): pinned literally.
    assert integrity._text_columns(1) == {
        EntityKind.AUTHOR: ("id", "display_name"),
        EntityKind.PROJECT_INFO: ("id", "name", "description", *audit),
        EntityKind.DOCUMENT: ("id", "name", "description", *audit),
        EntityKind.SOURCE_REVISION: (
            "id",
            "document_id",
            "original_sha256",
            "original_filename",
            "source_format",
            "extractor_version",
            "encoding",
            "eol_style",
            "text_sha256",
            "created_at",
        ),
        EntityKind.QUOTATION: (
            "id",
            "document_id",
            "revision_id",
            "revision_text_sha256",
            "anchor_kind",
            "text_snapshot",
            "comment",
            "created_at",
            "created_by",
            "modified_at",
            "modified_by",
        ),
        EntityKind.CODE: ("id", "parent_id", "name", "color", "description", *audit),
        EntityKind.CODING: ("id", "quotation_id", "code_id", "created_at", "created_by"),
    }
    # Version 2 keeps every v1 entry exactly and adds the four new tables.
    v1, v2, v3 = integrity._text_columns(1), integrity._text_columns(2), integrity._text_columns(3)
    assert {kind: columns for kind, columns in v2.items() if kind in v1} == v1
    assert {kind: columns for kind, columns in v2.items() if kind not in v1} == {
        EntityKind.DOCUMENT_GROUP: ("id", "name", "description", *audit),
        EntityKind.DOCUMENT_GROUP_MEMBER: ("document_id", "group_id", "created_at", "created_by"),
        EntityKind.ATTRIBUTE: ("id", "name", "value_type", "description", *audit),
        EntityKind.DOCUMENT_ATTRIBUTE_VALUE: ("document_id", "attribute_id", "value_type", "value", *audit),
    }
    # Version 3 keeps every v2 entry exactly and adds memo and memo_link.
    assert {kind: columns for kind, columns in v3.items() if kind in v2} == v2
    assert {kind: columns for kind, columns in v3.items() if kind not in v2} == {
        EntityKind.MEMO: ("id", "title", "body", *audit),
        EntityKind.MEMO_LINK: ("memo_id", "document_id", "quotation_id", "code_id", "created_at", "created_by"),
    }
