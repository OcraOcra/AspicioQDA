"""Application commands and queries: import, quotations, codes, retrieval and reopen equality (Stage 5.1).

Synthetic texts only. The coded-quotation retrieval is compared with an independently written SQL oracle over a plain
read-only connection.
"""

import hashlib
import random
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from aspicioqda.app import session as session_module
from aspicioqda.app.commands import apply_code, create_code, create_quotation, import_text_document
from aspicioqda.app.queries import (
    code_hierarchy,
    coded_quotations,
    current_revision_text,
    list_documents,
    quotations_by_document,
)
from aspicioqda.app.session import BackupOutcome, ProjectSession, SessionOpened
from aspicioqda.domain.errors import AppError, ErrorCode, StorageError, UnsupportedContent, ValidationError
from aspicioqda.domain.ids import CodeId, DocumentId, QuotationId
from aspicioqda.storage import repo
from aspicioqda.storage.backup import inspect_backups
from aspicioqda.text.limits import TextLimits

LIMITS = TextLimits(max_input_bytes=1_000_000, max_code_points=1_000_000)
SECRET_TEXT = "La participante 7 cont\u00f3 un secreto de la cl\u00ednica"
#: U+1ACF is new in Unicode 17 (UNICODE_CONTRACT 2a): NFC-stable under Unicode 16, not under 17.
UNICODE_17_SENSITIVE = "a\u1acf\u0323"
type WriteSource = Callable[[str, bytes], Path]


def raw_sql(path: Path, *statements: str) -> None:
    conn = sqlite3.connect(path, autocommit=True)
    try:
        for statement in statements:
            conn.execute(statement)
    finally:
        conn.close()


def raw_query(path: Path, sql: str, parameters: tuple[object, ...] = ()) -> list[tuple[Any, ...]]:
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        return list(conn.execute(sql, parameters).fetchall())
    finally:
        conn.close()


def refused(action: Callable[[], object], code: ErrorCode) -> AppError:
    with pytest.raises(AppError) as caught:
        action()
    assert caught.value.code is code, str(caught.value)
    return caught.value


def reopen(path: Path) -> ProjectSession:
    result = ProjectSession.open(path)
    assert isinstance(result, SessionOpened), result
    return result.session


def document_count(session: ProjectSession) -> int:
    return len(list_documents(session))


# --- import -------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("name", "fmt"), [("entrevista.txt", "txt"), ("notas.MD", "md")])
def test_text_and_markdown_import_keeps_original_bytes_and_canonical_text(
    session: ProjectSession, write_source: WriteSource, name: str, fmt: str
) -> None:
    raw = "\ufeffL\u00ednea uno\r\nL\u00ednea dos \U0001f6b2\r\n# T\u00edtulo\r\n".encode()
    report = import_text_document(session, write_source(name, raw), limits=LIMITS)
    assert report.source_format == fmt and report.original_size == len(raw)
    assert report.original_sha256 == hashlib.sha256(raw).hexdigest()
    assert (report.bom_removed, report.eol_style, report.line_endings_normalized) == (True, "CRLF", True)
    assert report.backup in {BackupOutcome.CREATED, BackupOutcome.REUSED}
    text = current_revision_text(session, report.document_id)
    assert (
        text.text == "L\u00ednea uno\nL\u00ednea dos \U0001f6b2\n# T\u00edtulo\n"
    )  # BOM out, CRLF -> LF; markdown kept as is
    assert (text.revision_id, text.seq, text.cp_length) == (report.revision_id, 1, len(text.text))
    assert text.text_sha256 == hashlib.sha256(text.text.encode()).hexdigest() == report.text_sha256
    assert text.original_sha256 == report.original_sha256
    with session._store.read() as read:
        assert repo.get_revision(read, report.revision_id).original_bytes == raw  # type: ignore[union-attr]


def test_text_is_never_normalized_and_unicode_17_drives_only_the_new_flag(
    session: ProjectSession, write_source: WriteSource, project_path: Path
) -> None:
    nfd = "Se\u0301ptimo " + UNICODE_17_SENSITIVE
    report = import_text_document(session, write_source("nfd.txt", nfd.encode()), limits=LIMITS)
    assert current_revision_text(session, report.document_id).text == nfd and report.nfc_stable is False
    session.close()
    raw_sql(project_path, f"UPDATE source_revision SET nfc_stable = 1 WHERE id = '{report.revision_id}'")
    again = reopen(project_path)  # a flag stored by an earlier Unicode version is read back, never recomputed
    try:
        assert current_revision_text(again, report.document_id).nfc_stable is True
    finally:
        again.close()


@pytest.mark.parametrize(
    ("name", "data", "code", "reason"),
    [
        ("malo.txt", b"ok \xff\xfe roto", ErrorCode.UNSUPPORTED_FILE_FORMAT, "invalid_utf8"),
        ("nul.txt", b"antes\x00despues", ErrorCode.UNSUPPORTED_FILE_FORMAT, "nul_character"),
        ("grande.txt", b"x" * 2001, ErrorCode.VALUE_TOO_LARGE, "import_limit"),
        ("documento.docx", b"PK", ErrorCode.UNSUPPORTED_FILE_FORMAT, "extension"),
    ],
)
def test_invalid_input_is_refused_before_any_backup_or_write(
    session: ProjectSession,
    write_source: WriteSource,
    project_path: Path,
    name: str,
    data: bytes,
    code: ErrorCode,
    reason: str,
) -> None:
    source = write_source(name, data)
    error = refused(lambda: import_text_document(session, source, limits=TextLimits(2000, 2000)), code)
    assert error.detail.get("reason") == reason
    assert document_count(session) == 0
    assert inspect_backups(project_path, lock=session._lock).backups == ()  # input is checked before the backup


def test_invalid_utf8_reports_the_byte_offset(session: ProjectSession, write_source: WriteSource) -> None:
    source = write_source("offset.txt", b"abc\xc3(")
    error = refused(lambda: import_text_document(session, source, limits=LIMITS), ErrorCode.UNSUPPORTED_FILE_FORMAT)
    assert error.detail["byte_offset"] == 3


def test_a_missing_source_file_is_refused(session: ProjectSession, tmp_path: Path) -> None:
    refused(lambda: import_text_document(session, tmp_path / "no.txt", limits=LIMITS), ErrorCode.NOT_FOUND)


def test_a_failed_pre_import_backup_prevents_every_write(
    session: ProjectSession, write_source: WriteSource, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_space(*args: object, **kwargs: object) -> None:
        raise StorageError(ErrorCode.INSUFFICIENT_SPACE, detail={"reason": "backup_space"})

    monkeypatch.setattr(session_module, "create_verified_backup", no_space)
    source = write_source("entrevista.txt", SECRET_TEXT.encode())
    refused(lambda: import_text_document(session, source, limits=LIMITS), ErrorCode.INSUFFICIENT_SPACE)
    assert document_count(session) == 0


def test_the_pre_import_backup_is_reused_while_nothing_changed(
    session: ProjectSession, write_source: WriteSource, project_path: Path
) -> None:
    assert session.ensure_pre_import_backup() is BackupOutcome.CREATED
    first = import_text_document(session, write_source("uno.txt", b"uno"), limits=LIMITS)
    second = import_text_document(session, write_source("dos.txt", b"dos"), limits=LIMITS)
    assert (first.backup, second.backup) == (BackupOutcome.REUSED, BackupOutcome.CREATED)  # the project changed
    assert len(inspect_backups(project_path, lock=session._lock).backups) == 2


def test_document_and_revision_are_written_atomically(
    session: ProjectSession, write_source: WriteSource, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = repo.insert_document

    def insert_then_fail(tx: Any, document: Any, revision: Any) -> None:
        real(tx, document, revision)
        raise StorageError(ErrorCode.IO_FAILURE, detail={"reason": "injected"})

    monkeypatch.setattr(repo, "insert_document", insert_then_fail)
    refused(lambda: import_text_document(session, write_source("a.txt", b"texto"), limits=LIMITS), ErrorCode.IO_FAILURE)
    monkeypatch.undo()
    assert document_count(session) == 0
    with session._store.read() as read:
        assert read.query("SELECT count(*) FROM source_revision")[0][0] == 0


# --- quotations -------------------------------------------------------------------------------------------------


def test_quotations_use_exact_code_point_offsets_and_report_split_clusters(
    session: ProjectSession, write_source: WriteSource
) -> None:
    text = "ab\U0001f6b2cde\u0301f"  # an astral character and a combining accent
    doc = import_text_document(session, write_source("u.txt", text.encode()), limits=LIMITS).document_id
    whole = create_quotation(session, doc, 2, 3)
    assert (whole.start, whole.end, whole.splits_cluster) == (2, 3, False)
    split = create_quotation(session, doc, 3, 6)  # ends between "e" and its combining accent
    assert (split.start, split.end) == (3, 6) and split.split_end is not None and split.split_start is None
    assert (split.split_end.cluster_start, split.split_end.cluster_end) == (5, 7)
    views = quotations_by_document(session, doc)
    assert [(v.start, v.end, v.text_snapshot) for v in views] == [(2, 3, "\U0001f6b2"), (3, 6, "cde")]
    assert all(v.revision_id == whole.revision_id for v in views)


@pytest.mark.parametrize(("start", "end"), [(0, 0), (3, 2), (-1, 2), (0, 99)])
def test_invalid_ranges_are_refused_without_writes(
    session: ProjectSession, write_source: WriteSource, start: int, end: int
) -> None:
    doc = import_text_document(session, write_source("r.txt", b"corto"), limits=LIMITS).document_id
    refused(lambda: create_quotation(session, doc, start, end), ErrorCode.RANGE_OUT_OF_BOUNDS)
    assert quotations_by_document(session, doc) == ()


def test_a_quotation_needs_an_existing_document(session: ProjectSession) -> None:
    unknown = DocumentId("6b0f2c7e-8d9a-4b12-a354-6f708192a3b4")
    refused(lambda: create_quotation(session, unknown, 0, 1), ErrorCode.REFERENCE_NOT_FOUND)


def test_historical_quotations_keep_their_revision(
    session: ProjectSession, write_source: WriteSource, project_path: Path
) -> None:
    doc = import_text_document(session, write_source("h.txt", b"texto historico"), limits=LIMITS).document_id
    old = create_quotation(session, doc, 0, 5)
    session.close()
    columns = (
        "document_id, original_bytes, original_sha256, original_filename, source_format, extractor_version,"
        " encoding, had_bom, eol_style, text, text_sha256, cp_length, nfc_stable, created_at"
    )
    raw_sql(
        project_path,
        f"INSERT INTO source_revision (id, seq, {columns}) SELECT '0b4f6c1e-2d3a-4b5c-8d9e-aaaaaaaaaaaa', 2,"
        f" {columns} FROM source_revision WHERE document_id = '{doc}'",
    )  # a later revision appended outside the services (no revision command exists yet)
    again = reopen(project_path)
    try:
        new = create_quotation(again, doc, 6, 15)
        views = {v.quotation_id: v for v in quotations_by_document(again, doc)}
        assert views[old.quotation_id].revision_id == old.revision_id  # never re-anchored
        assert views[new.quotation_id].revision_id != old.revision_id
        assert current_revision_text(again, doc).seq == 2
    finally:
        again.close()


# --- codes --------------------------------------------------------------------------------------------------------


def test_codes_hierarchy_rules_and_coding(session: ProjectSession, write_source: WriteSource) -> None:
    doc = import_text_document(session, write_source("c.txt", b"uno dos tres"), limits=LIMITS).document_id
    quotation = create_quotation(session, doc, 0, 3).quotation_id
    root = create_code(session, "Familia")
    child = create_code(session, "Apoyo", parent_id=root)
    create_code(session, "Apoyo")  # the same name under another parent is allowed
    group = create_code(session, "Grupo", is_codable=False)
    refused(lambda: create_code(session, "Apoyo", parent_id=root), ErrorCode.DUPLICATE_NAME)
    refused(
        lambda: create_code(session, "X", parent_id=CodeId("6b0f2c7e-8d9a-4b12-a354-6f708192a3b4")),
        ErrorCode.REFERENCE_NOT_FOUND,
    )
    apply_code(session, quotation, child)
    refused(lambda: apply_code(session, quotation, child), ErrorCode.DUPLICATE_CODING)
    refused(lambda: apply_code(session, quotation, group), ErrorCode.CODE_NOT_CODABLE)
    refused(
        lambda: apply_code(session, QuotationId("6b0f2c7e-8d9a-4b12-a354-6f708192a3b4"), child),
        ErrorCode.REFERENCE_NOT_FOUND,
    )
    tree = [(n.name, n.depth) for n in code_hierarchy(session)]
    assert tree == [("Apoyo", 0), ("Familia", 0), ("Apoyo", 1), ("Grupo", 0)]
    assert [v.quotation_id for v in coded_quotations(session, child)] == [quotation]
    assert coded_quotations(session, root) == ()  # this code only, not its descendants


# --- retrieval oracle and reopen equality ---------------------------------------------------------------------


def _populate(session: ProjectSession, write_source: WriteSource, seed: int) -> list[CodeId]:
    rng = random.Random(seed)
    codes = [create_code(session, f"C\u00f3digo {i}") for i in range(4)]
    for d in range(3):
        text = "".join(rng.choice("abcd\u00e9 \U0001f6b2\u0301") for _ in range(60))
        doc = import_text_document(session, write_source(f"d{d}.txt", text.encode()), limits=LIMITS).document_id
        for _ in range(6):
            start = rng.randrange(0, 59)
            end = rng.randrange(start + 1, 61)
            try:
                quotation = create_quotation(session, doc, start, end).quotation_id
            except ValidationError:
                continue
            for code in rng.sample(codes, rng.randrange(0, 3)):
                apply_code(session, quotation, code)
    return codes


ORACLE = (
    "SELECT q.id FROM coding c JOIN quotation q ON q.id = c.quotation_id JOIN document d ON d.id = q.document_id"
    " WHERE c.code_id = ? ORDER BY d.created_at, d.id, q.start_cp, q.end_cp, q.id"
)


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_coded_quotation_retrieval_matches_an_independent_sql_oracle(
    session: ProjectSession, write_source: WriteSource, project_path: Path, seed: int
) -> None:
    codes = _populate(session, write_source, seed)
    served = {code: [v.quotation_id for v in coded_quotations(session, code)] for code in codes}
    session.close()
    for code in codes:
        assert served[code] == [row[0] for row in raw_query(project_path, ORACLE, (code,))]


def _snapshot(session: ProjectSession) -> dict[str, Any]:
    documents = list_documents(session)
    return {
        "project": session.project,
        "documents": documents,
        "texts": [current_revision_text(session, d.document_id) for d in documents],
        "quotations": [quotations_by_document(session, d.document_id) for d in documents],
        "codes": code_hierarchy(session),
        "coded": [coded_quotations(session, n.code_id) for n in code_hierarchy(session)],
    }


def test_reopening_returns_exactly_the_same_project(
    session: ProjectSession, write_source: WriteSource, project_path: Path
) -> None:
    _populate(session, write_source, 7)
    before = _snapshot(session)
    assert _snapshot(session) == before  # deterministic
    session.close()
    again = reopen(project_path)
    try:
        assert _snapshot(again) == before
    finally:
        again.close()


def test_errors_hold_no_text_names_or_paths(session: ProjectSession, write_source: WriteSource, tmp_path: Path) -> None:
    secret_name = "Entrevista Participante 7 confidencial.txt"
    source = write_source(secret_name, SECRET_TEXT.encode() + b"\x00")
    errors: list[AppError] = []
    with pytest.raises(AppError) as first:
        import_text_document(session, source, limits=LIMITS)
    errors.append(first.value)
    with pytest.raises(AppError) as second:
        import_text_document(session, tmp_path / secret_name.replace(".txt", ".md"), limits=LIMITS)
    errors.append(second.value)
    assert isinstance(errors[0], UnsupportedContent)
    rendered = " ".join(f"{e} {e!r} {dict(e.detail)}" for e in errors)
    for text in (SECRET_TEXT, "Participante", str(tmp_path), "confidencial"):
        assert text not in rendered
