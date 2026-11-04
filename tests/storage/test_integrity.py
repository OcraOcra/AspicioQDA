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
from aspicioqda.storage import integrity, repo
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
        store = open_existing(path, max_user_version=1, lock=lock_for(path))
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
    assert (full.level, full.checks, full.violations, full.complete) == ("full", FULL_CHECKS, (), True)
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
        store = open_existing(sample.path, max_user_version=1, lock=lock_for(sample.path))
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
    store = open_existing(sample.path, max_user_version=1, lock=lock_for(sample.path))
    store.close()
    with pytest.raises(StorageError) as closed:
        check_full(store)
    assert closed.value.code is ErrorCode.CONNECTION_UNUSABLE
    _flip(sample.path, 1, 100, 0x00)  # the schema table's own page: nothing can be read
    with pytest.raises(IntegrityError) as broken:
        damaged = open_existing(sample.path, max_user_version=1, lock=lock_for(sample.path))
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
        store = open_existing(sample.path, max_user_version=1, lock=lock_for(sample.path))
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
