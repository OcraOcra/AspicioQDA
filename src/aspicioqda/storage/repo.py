"""Repository functions for the M1 entities (DATA_MODEL §2.1, §3; ADR-002, ADR-005). Public storage API.

Every function works inside a transaction the caller already holds; nothing here opens a connection, begins,
commits or rolls back:

- writes take a ``WriteTransaction`` (``ProjectStore.transaction()``); a read handle is refused at run time too;
- reads take a ``ReadTransaction`` (``ProjectStore.read()``, read-only enforced by SQLite) or the current
  ``WriteTransaction`` (validation queries and read-after-write inside one command).

All SQL is parameterized; table and column names are fixed text in this module.

The repository does not trust its callers. Before writing, it re-runs each record's own validation (digests are
recomputed from the bytes and text, lengths are counted) and checks every reference with queries inside the same
transaction, so problems surface as specific, content-free ``ValidationError`` codes; the schema's constraints stay
the last line of defence. Errors carry entity ids and reason tokens, never names, text or paths.

Revisions are immutable: there is no function that updates or deletes a revision, a document or a quotation. A new
quotation must use its document's current revision (``MAX(seq)``, DATA_MODEL §3). A quotation already stored against
an older revision is never changed or removed by this module and is still returned by the readers; flagging it is
the integrity checker's job (DATA_MODEL §6, Step 3.5). In M1 a document has exactly one revision (ADR-005).

The only other changes to stored rows are narrow: ``delete_coding`` removes one coding (Stage 5.7) and
``update_code`` changes one code's name, description, colour and parent (Stage 5.8).
"""

from collections.abc import Callable, Iterator, Sequence
from contextlib import suppress
from typing import Any, Final

from aspicioqda.domain.errors import (
    AppError,
    ErrorCode,
    IntegrityError,
    InternalError,
    ValidationError,
)
from aspicioqda.domain.ids import (
    AuthorId,
    CodeId,
    CodingId,
    DocumentGroupId,
    DocumentId,
    QuotationId,
    RevisionId,
    parse_id,
)
from aspicioqda.domain.offsets import CodePoint, CpRange
from aspicioqda.domain.records import (
    Author,
    Code,
    Coding,
    Document,
    DocumentGroup,
    ProjectInfo,
    Quotation,
    SourceRevision,
    Timestamp,
    parse_timestamp,
)
from aspicioqda.storage.transaction import ReadTransaction as ReadTransaction
from aspicioqda.storage.transaction import Row
from aspicioqda.storage.transaction import WriteTransaction as WriteTransaction

type Reader = ReadTransaction | WriteTransaction

# --- fixed SQL ------------------------------------------------------------------------------------------------------

_EXISTS: Final = {
    "author": "SELECT 1 FROM author WHERE id = ?",
    "document": "SELECT 1 FROM document WHERE id = ?",
    "source_revision": "SELECT 1 FROM source_revision WHERE id = ?",
    "quotation": "SELECT 1 FROM quotation WHERE id = ?",
    "code": "SELECT 1 FROM code WHERE id = ?",
    "coding": "SELECT 1 FROM coding WHERE id = ?",
    "document_group": "SELECT 1 FROM document_group WHERE id = ?",
}

_AUTHOR_COLUMNS: Final = "id, display_name"
_PROJECT_COLUMNS: Final = "id, name, description, created_at, created_by, modified_at, modified_by"
_DOCUMENT_COLUMNS: Final = "id, name, description, created_at, created_by, modified_at, modified_by"
_REVISION_COLUMNS: Final = (
    "id, document_id, seq, original_bytes, original_sha256, original_filename, source_format, extractor_version,"
    " encoding, had_bom, eol_style, text, text_sha256, cp_length, nfc_stable, created_at"
)
_QUOTATION_COLUMNS: Final = (
    "id, document_id, revision_id, revision_text_sha256, start_cp, end_cp, text_snapshot, comment,"
    " created_at, created_by, modified_at, modified_by"
)
_CODE_COLUMNS: Final = (
    "id, parent_id, name, color, description, is_codable, created_at, created_by, modified_at, modified_by"
)
_CODING_COLUMNS: Final = "id, quotation_id, code_id, created_at, created_by"
_GROUP_COLUMNS: Final = "id, name, description, created_at, created_by, modified_at, modified_by"

#: Most ids bound in one ``IN (...)`` statement by the batch readers; longer id lists are read in several statements
#: whose rows are merged and ordered afterwards (Stage 6b). Far below SQLite's limit on bound parameters.
QUERY_CHUNK: Final = 400


def _placeholders(count: int) -> str:
    """``count`` positional parameter marks; fixed text, the values are always bound."""
    return ",".join("?" * count)


def _chunked(values: Sequence[str], size: int | None) -> Iterator[list[str]]:
    """The distinct values (first occurrence kept) in groups of at most ``size`` (default ``QUERY_CHUNK``)."""
    width = QUERY_CHUNK if size is None else size
    if width < 1:
        raise InternalError(ErrorCode.INTERNAL, detail={"reason": "chunk_size"})
    distinct = list(dict.fromkeys(values))
    for start in range(0, len(distinct), width):
        yield distinct[start : start + width]


# --- guards -------------------------------------------------------------------------------------------------------


def _writer(tx: WriteTransaction) -> WriteTransaction:
    """Writes need the caller's open write transaction; a read handle or a finished one is refused."""
    if type(tx) is not WriteTransaction:
        raise InternalError(ErrorCode.WRITE_IN_READ_TRANSACTION)
    if not tx.active:
        raise InternalError(ErrorCode.TRANSACTION_CLOSED)
    return tx


def _reader(q: Reader) -> Reader:
    if type(q) is not ReadTransaction and type(q) is not WriteTransaction:
        raise InternalError(ErrorCode.STATEMENT_NOT_ALLOWED)
    return q


def _checked[R: (Author, Document, SourceRevision, Quotation, Code, Coding, DocumentGroup)](
    record: R, kind: type[R]
) -> R:
    """Exactly the expected record type, re-validated (a frozen record can still be altered with setattr)."""
    if type(record) is not kind:
        raise InternalError(ErrorCode.INTERNAL, detail={"reason": "unexpected_record_type"})
    record.validate()
    return record


def _ids(*values: object) -> tuple[str, ...]:
    """Entity ids for an error: only canonical ids (a damaged file may hold anything)."""
    result: list[str] = []
    for value in values:
        if type(value) is str:
            with suppress(ValueError):
                if parse_id(value) == value:
                    result.append(value)
    return tuple(result)


def _exists(q: Reader, table: str, entity_id: str) -> bool:
    return bool(q.query(_EXISTS[table], (entity_id,)))


def _require(q: Reader, table: str, entity_id: str, *, entity: str | None = None) -> None:
    if not _exists(q, table, entity_id):
        raise ValidationError(
            ErrorCode.REFERENCE_NOT_FOUND, entity_ids=_ids(entity_id), detail={"entity": entity or table}
        )


def _require_absent(q: Reader, table: str, entity_id: str) -> None:
    if _exists(q, table, entity_id):
        raise ValidationError(ErrorCode.DUPLICATE_ENTITY, entity_ids=_ids(entity_id), detail={"entity": table})


def _require_authors(q: Reader, *author_ids: str) -> None:
    for author_id in dict.fromkeys(author_ids):
        _require(q, "author", author_id)


def _load[T](kind: str, row: Row, build: Callable[[Row], T]) -> T:
    """Turn a stored row into a record; a row that fails validation is a damaged project, not a user error."""
    try:
        return build(row)
    except ValidationError as exc:
        raise IntegrityError(
            ErrorCode.INVALID_STORED_RECORD,
            entity_ids=_ids(row[0]),
            detail={"entity": kind, **{k: v for k, v in exc.detail.items() if k in {"field", "reason"}}},
        ) from None
    except TypeError, ValueError:
        raise IntegrityError(
            ErrorCode.INVALID_STORED_RECORD, entity_ids=_ids(row[0]), detail={"entity": kind, "reason": "malformed"}
        ) from None


def _one[T](rows: list[Row], kind: str, build: Callable[[Row], T]) -> T | None:
    return _load(kind, rows[0], build) if rows else None


# --- row builders -------------------------------------------------------------------------------------------------


def _author(row: Row) -> Author:
    return Author(AuthorId(row[0]), row[1])


def _project(row: Row) -> ProjectInfo:
    return ProjectInfo(row[0], row[1], row[2], Timestamp(row[3]), row[4], Timestamp(row[5]), row[6])


def _document(row: Row) -> Document:
    return Document(DocumentId(row[0]), row[1], row[2], Timestamp(row[3]), row[4], Timestamp(row[5]), row[6])


def _flag(value: Any) -> bool:
    if type(value) is not int or value not in (0, 1):
        raise ValueError("stored flag is not 0 or 1")
    return value == 1


def _revision(row: Row) -> SourceRevision:
    return SourceRevision(
        id=RevisionId(row[0]),
        document_id=DocumentId(row[1]),
        seq=row[2],
        original_bytes=row[3],
        original_sha256=row[4],
        original_filename=row[5],
        source_format=row[6],
        extractor_version=row[7],
        encoding=row[8],
        had_bom=_flag(row[9]),
        eol_style=row[10],
        text=row[11],
        text_sha256=row[12],
        cp_length=row[13],
        nfc_stable=_flag(row[14]),
        created_at=Timestamp(row[15]),
    )


def _quotation(row: Row) -> Quotation:
    return Quotation(
        id=QuotationId(row[0]),
        document_id=DocumentId(row[1]),
        anchor=CpRange(RevisionId(row[2]), row[3], CodePoint(row[4]), CodePoint(row[5])),
        text_snapshot=row[6],
        comment=row[7],
        created_at=Timestamp(row[8]),
        created_by=AuthorId(row[9]),
        modified_at=Timestamp(row[10]),
        modified_by=AuthorId(row[11]),
    )


def _code(row: Row) -> Code:
    return Code(
        id=CodeId(row[0]),
        parent_id=None if row[1] is None else CodeId(row[1]),
        name=row[2],
        color=row[3],
        description=row[4],
        is_codable=_flag(row[5]),
        created_at=Timestamp(row[6]),
        created_by=AuthorId(row[7]),
        modified_at=Timestamp(row[8]),
        modified_by=AuthorId(row[9]),
    )


def _coding(row: Row) -> Coding:
    return Coding(CodingId(row[0]), QuotationId(row[1]), CodeId(row[2]), Timestamp(row[3]), AuthorId(row[4]))


def _group(row: Row) -> DocumentGroup:
    return DocumentGroup(
        id=DocumentGroupId(row[0]),
        name=row[1],
        description=row[2],
        created_at=Timestamp(row[3]),
        created_by=AuthorId(row[4]),
        modified_at=Timestamp(row[5]),
        modified_by=AuthorId(row[6]),
    )


# --- authors and the project --------------------------------------------------------------------------------------


def insert_author(tx: WriteTransaction, author: Author) -> None:
    """Add an author. Refused if the id is already used."""
    tx = _writer(tx)
    author = _checked(author, Author)
    _require_absent(tx, "author", author.id)
    tx.execute(f"INSERT INTO author ({_AUTHOR_COLUMNS}) VALUES (?, ?)", (author.id, author.display_name))


def get_author(q: Reader, author_id: AuthorId) -> Author | None:
    rows = _reader(q).query(f"SELECT {_AUTHOR_COLUMNS} FROM author WHERE id = ?", (author_id,))
    return _one(rows, "author", _author)


def list_authors(q: Reader) -> list[Author]:
    """Every recorded author by display name (exact code points), then id; read-only (Stage 5.2)."""
    rows = _reader(q).query(f"SELECT {_AUTHOR_COLUMNS} FROM author ORDER BY display_name, id")
    return [_load("author", row, _author) for row in rows]


def get_project_info(q: Reader) -> ProjectInfo:
    """The one project row. Any other number of rows is a damaged project."""
    rows = _reader(q).query(f"SELECT {_PROJECT_COLUMNS} FROM project_info")
    if len(rows) != 1:
        raise IntegrityError(
            ErrorCode.INVALID_STORED_RECORD, detail={"entity": "project_info", "reason": "row_count", "rows": len(rows)}
        )
    return _load("project_info", rows[0], _project)


# --- documents and revisions --------------------------------------------------------------------------------------


def insert_document(tx: WriteTransaction, document: Document, revision: SourceRevision) -> None:
    """Add a document together with its first revision (``seq`` 1), in the caller's transaction.

    Both rows are written, or neither: every check runs before the first write, and if the revision cannot be
    written after the document was, the document row is removed again before the error propagates (so even a caller
    that catches the error cannot commit a document without a revision). The caller's transaction rolls back on the
    error as usual.
    """
    tx = _writer(tx)
    document = _checked(document, Document)
    revision = _checked(revision, SourceRevision)
    if revision.document_id != document.id:
        raise ValidationError(
            ErrorCode.REVISION_MISMATCH, entity_ids=_ids(revision.id, document.id), detail={"reason": "document_id"}
        )
    if revision.seq != 1:
        raise ValidationError(
            ErrorCode.CONSTRAINT_VIOLATION, entity_ids=_ids(revision.id), detail={"field": "seq", "reason": "not_first"}
        )
    _require_authors(tx, document.created_by, document.modified_by)
    _require_absent(tx, "document", document.id)
    _require_absent(tx, "source_revision", revision.id)
    tx.execute(
        f"INSERT INTO document ({_DOCUMENT_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            document.id,
            document.name,
            document.description,
            document.created_at,
            document.created_by,
            document.modified_at,
            document.modified_by,
        ),
    )
    try:
        tx.execute(
            f"INSERT INTO source_revision ({_REVISION_COLUMNS}) VALUES ({', '.join('?' * 16)})",
            (
                revision.id,
                revision.document_id,
                revision.seq,
                revision.original_bytes,
                revision.original_sha256,
                revision.original_filename,
                revision.source_format,
                revision.extractor_version,
                revision.encoding,
                int(revision.had_bom),
                revision.eol_style,
                revision.text,
                revision.text_sha256,
                revision.cp_length,
                int(revision.nfc_stable),
                revision.created_at,
            ),
        )
    except BaseException:
        # Undo this function's own first write; the original error is what the caller sees.
        with suppress(AppError):
            tx.execute("DELETE FROM document WHERE id = ?", (document.id,))
        raise


def get_document(q: Reader, document_id: DocumentId) -> Document | None:
    rows = _reader(q).query(f"SELECT {_DOCUMENT_COLUMNS} FROM document WHERE id = ?", (document_id,))
    return _one(rows, "document", _document)


def list_documents(q: Reader) -> list[Document]:
    """All documents in creation order (the UI sorts with locale collation; DATA_MODEL §2.1)."""
    rows = _reader(q).query(f"SELECT {_DOCUMENT_COLUMNS} FROM document ORDER BY created_at, id")
    return [_load("document", row, _document) for row in rows]


def get_revision(q: Reader, revision_id: RevisionId) -> SourceRevision | None:
    """One revision by id, current or not. Its digests and length are re-verified while loading."""
    rows = _reader(q).query(f"SELECT {_REVISION_COLUMNS} FROM source_revision WHERE id = ?", (revision_id,))
    return _one(rows, "source_revision", _revision)


def get_current_revision(q: Reader, document_id: DocumentId) -> SourceRevision | None:
    """The document's current revision: the one with the highest ``seq`` (view ``current_revision``, ADR-005)."""
    rows = _reader(q).query(f"SELECT {_REVISION_COLUMNS} FROM current_revision WHERE document_id = ?", (document_id,))
    if len(rows) > 1:  # pragma: no cover - UNIQUE (document_id, seq) makes this impossible
        raise IntegrityError(
            ErrorCode.INVALID_STORED_RECORD, entity_ids=_ids(document_id), detail={"entity": "document"}
        )
    return _one(rows, "source_revision", _revision)


# --- quotations -----------------------------------------------------------------------------------------------------


def insert_quotation(tx: WriteTransaction, quotation: Quotation) -> None:
    """Add a quotation against its document's current revision, after checking it against the stored text.

    Checked inside the transaction, in this order: the revision exists; it belongs to ``document_id``; its text digest
    equals the anchor's; it is the document's current revision; ``end <= cp_length``; the snapshot equals the stored
    slice ``[start, end)`` in code points (SQLite ``substr`` counts code points from 1). Offsets are used exactly as
    given: no UTF-16 conversion and no snapping to grapheme boundaries, so a range that splits a cluster is stored.
    """
    tx = _writer(tx)
    quotation = _checked(quotation, Quotation)
    anchor = quotation.anchor
    ids = _ids(quotation.id, anchor.revision_id)
    rows = tx.query(
        "SELECT r.document_id, r.text_sha256, r.cp_length, r.seq,"
        " (SELECT MAX(s.seq) FROM source_revision s WHERE s.document_id = r.document_id),"
        " substr(r.text, ?, ?) FROM source_revision r WHERE r.id = ?",
        (anchor.start + 1, anchor.end - anchor.start, anchor.revision_id),
    )
    if not rows:
        raise ValidationError(ErrorCode.REFERENCE_NOT_FOUND, entity_ids=ids, detail={"entity": "source_revision"})
    document_id, text_sha256, cp_length, seq, current_seq, stored_slice = rows[0]
    if document_id != quotation.document_id:
        raise ValidationError(ErrorCode.REVISION_MISMATCH, entity_ids=ids, detail={"reason": "document_id"})
    if text_sha256 != anchor.text_sha256:
        raise ValidationError(ErrorCode.REVISION_MISMATCH, entity_ids=ids, detail={"reason": "text_sha256"})
    if seq != current_seq:
        raise ValidationError(
            ErrorCode.REVISION_NOT_CURRENT, entity_ids=ids, detail={"seq": seq, "current": current_seq}
        )
    if anchor.end > cp_length:
        raise ValidationError(
            ErrorCode.RANGE_OUT_OF_BOUNDS, entity_ids=ids, detail={"end": anchor.end, "cp_length": cp_length}
        )
    if stored_slice != quotation.text_snapshot:
        raise ValidationError(ErrorCode.SNAPSHOT_MISMATCH, entity_ids=ids)
    _require_authors(tx, quotation.created_by, quotation.modified_by)
    _require_absent(tx, "quotation", quotation.id)
    tx.execute(
        f"INSERT INTO quotation ({_QUOTATION_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            quotation.id,
            quotation.document_id,
            anchor.revision_id,
            anchor.text_sha256,
            anchor.start,
            anchor.end,
            quotation.text_snapshot,
            quotation.comment,
            quotation.created_at,
            quotation.created_by,
            quotation.modified_at,
            quotation.modified_by,
        ),
    )


def get_quotation(q: Reader, quotation_id: QuotationId) -> Quotation | None:
    rows = _reader(q).query(f"SELECT {_QUOTATION_COLUMNS} FROM quotation WHERE id = ?", (quotation_id,))
    return _one(rows, "quotation", _quotation)


def list_quotations(q: Reader, document_id: DocumentId) -> list[Quotation]:
    """The document's quotations by position, including any bound to an older revision (never filtered out)."""
    rows = _reader(q).query(
        f"SELECT {_QUOTATION_COLUMNS} FROM quotation WHERE document_id = ? ORDER BY start_cp, end_cp, id",
        (document_id,),
    )
    return [_load("quotation", row, _quotation) for row in rows]


def list_quotations_for_code(q: Reader, code_id: CodeId) -> list[Quotation]:
    """The quotations coded with ``code_id`` (this code only, not its descendants), read-only (Stage 5.1).

    Deterministic order: documents in their listing order (creation time, id), then position (start, end) and id.
    Quotations bound to an older revision are included as stored: nothing is re-anchored or filtered.
    """
    rows = _reader(q).query(
        f"SELECT {_QUOTATION_COLUMNS} FROM quotation"
        " WHERE id IN (SELECT quotation_id FROM coding WHERE code_id = ?)"
        " ORDER BY (SELECT created_at FROM document d WHERE d.id = quotation.document_id), document_id,"
        " start_cp, end_cp, id",
        (code_id,),
    )
    return [_load("quotation", row, _quotation) for row in rows]


def list_quotations_by_ids(
    q: Reader, quotation_ids: Sequence[QuotationId], *, chunk: int | None = None
) -> list[Quotation]:
    """The listed quotations in the order of ``list_quotations_for_code``: documents by creation time then id, then
    start, end and quotation id (Stage 6b).

    Read-only. The ids are read in statements of at most ``QUERY_CHUNK`` ids (``chunk`` overrides it for tests) and the
    rows are merged and ordered afterwards, so the result does not depend on how the ids were split; a repeated id is
    read once and an id that does not exist is simply absent. Quotations bound to an older revision are included as
    stored: nothing is re-anchored or filtered.
    """
    found: list[Quotation] = []
    for ids in _chunked(quotation_ids, chunk):
        rows = _reader(q).query(
            f"SELECT {_QUOTATION_COLUMNS} FROM quotation WHERE id IN ({_placeholders(len(ids))})", tuple(ids)
        )
        found.extend(_load("quotation", row, _quotation) for row in rows)
    created = {str(row[0]): str(row[1]) for row in _reader(q).query("SELECT id, created_at FROM document")}
    found.sort(key=lambda x: (created.get(x.document_id, ""), x.document_id, x.anchor.start, x.anchor.end, x.id))
    return found


# --- codes and codings ----------------------------------------------------------------------------------------------


def insert_code(tx: WriteTransaction, code: Code) -> None:
    """Add a code. The parent must exist; sibling names are unique by exact code-point comparison (NFC and NFD
    spellings are different names; DATA_MODEL §2.1). A new code cannot close a cycle, having no children yet."""
    tx = _writer(tx)
    code = _checked(code, Code)
    _require_absent(tx, "code", code.id)
    if code.parent_id is not None:
        _require(tx, "code", code.parent_id, entity="parent_code")
    if tx.query("SELECT 1 FROM code WHERE parent_id IS ? AND name = ?", (code.parent_id, code.name)):
        raise ValidationError(ErrorCode.DUPLICATE_NAME, entity_ids=_ids(code.id), detail={"entity": "code"})
    _require_authors(tx, code.created_by, code.modified_by)
    tx.execute(
        f"INSERT INTO code ({_CODE_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            code.id,
            code.parent_id,
            code.name,
            code.color,
            code.description,
            int(code.is_codable),
            code.created_at,
            code.created_by,
            code.modified_at,
            code.modified_by,
        ),
    )


def check_code_change(q: Reader, code: Code) -> Code:
    """Why ``code`` (a changed version of a stored code) cannot be written, raised as a typed error; else the stored
    code (Stage 5.8). Runs in a read or write transaction, so a command can refuse before taking a backup.

    Only the name, description, colour and parent may differ: the id, ``is_codable`` and the creation metadata must
    equal the stored ones. The parent must exist and must be neither the code itself nor one of its descendants (no
    cycle); sibling names stay unique by exact code points. Codings are never involved: they reference the code's id.
    """
    q = _reader(q)
    code = _checked(code, Code)
    stored = get_code(q, code.id)
    if stored is None:
        raise ValidationError(ErrorCode.REFERENCE_NOT_FOUND, entity_ids=_ids(code.id), detail={"entity": "code"})
    for field in ("is_codable", "created_at", "created_by"):
        if getattr(stored, field) != getattr(code, field):
            raise ValidationError(
                ErrorCode.CONSTRAINT_VIOLATION, entity_ids=_ids(code.id), detail={"field": field, "reason": "immutable"}
            )
    if code.parent_id is not None:
        _require(q, "code", code.parent_id, entity="parent_code")
        ancestor: CodeId | None = code.parent_id
        seen: set[str] = set()
        while ancestor is not None and ancestor not in seen:  # ``seen`` also stops on an already damaged hierarchy
            if ancestor == code.id:
                raise ValidationError(
                    ErrorCode.CONSTRAINT_VIOLATION,
                    entity_ids=_ids(code.id, code.parent_id),
                    detail={"field": "parent_id", "reason": "cycle"},
                )
            seen.add(ancestor)
            rows = q.query("SELECT parent_id FROM code WHERE id = ?", (ancestor,))
            ancestor = CodeId(rows[0][0]) if rows and rows[0][0] is not None else None
    if q.query(
        "SELECT 1 FROM code WHERE parent_id IS ? AND name = ? AND id <> ?", (code.parent_id, code.name, code.id)
    ):
        raise ValidationError(ErrorCode.DUPLICATE_NAME, entity_ids=_ids(code.id), detail={"entity": "code"})
    _require_authors(q, code.modified_by)
    return stored


def update_code(tx: WriteTransaction, code: Code, *, expected_modified_at: Timestamp) -> None:
    """Write a code's new name, description, colour and parent, with its new modification time and author
    (Stage 5.8; ``check_code_change`` rules). The id, ``is_codable``, creation metadata and every coding stay as they
    are. ``expected_modified_at`` is the caller's view: if the stored code changed since, ``REFERENCE_NOT_FOUND``
    (``reason=changed``) and nothing is written.
    """
    tx = _writer(tx)
    stored = check_code_change(tx, code)
    if stored.modified_at != expected_modified_at:
        raise ValidationError(
            ErrorCode.REFERENCE_NOT_FOUND, entity_ids=_ids(code.id), detail={"entity": "code", "reason": "changed"}
        )
    changed = tx.execute(
        "UPDATE code SET parent_id = ?, name = ?, color = ?, description = ?, modified_at = ?, modified_by = ?"
        " WHERE id = ? AND modified_at = ?",
        (
            code.parent_id,
            code.name,
            code.color,
            code.description,
            code.modified_at,
            code.modified_by,
            code.id,
            expected_modified_at,
        ),
    )
    if changed != 1:  # pragma: no cover - the row was checked just above, in the same transaction
        raise InternalError(ErrorCode.INTERNAL, detail={"reason": "code_not_changed"})


def get_code(q: Reader, code_id: CodeId) -> Code | None:
    rows = _reader(q).query(f"SELECT {_CODE_COLUMNS} FROM code WHERE id = ?", (code_id,))
    return _one(rows, "code", _code)


def coding_counts(q: Reader) -> dict[CodeId, int]:
    """The number of codings that apply each code directly (codes without codings are absent; Stage 5.9)."""
    rows = _reader(q).query("SELECT code_id, count(*) FROM coding GROUP BY code_id ORDER BY code_id")
    return {CodeId(row[0]): int(row[1]) for row in rows}


def list_codes(q: Reader) -> list[Code]:
    """All codes in creation order (the UI builds the tree and sorts with locale collation)."""
    rows = _reader(q).query(f"SELECT {_CODE_COLUMNS} FROM code ORDER BY created_at, id")
    return [_load("code", row, _code) for row in rows]


def insert_coding(tx: WriteTransaction, coding: Coding) -> None:
    """Apply a codable code to a quotation once."""
    tx = _writer(tx)
    coding = _checked(coding, Coding)
    _require_absent(tx, "coding", coding.id)
    _require(tx, "quotation", coding.quotation_id)
    codable = tx.query("SELECT is_codable FROM code WHERE id = ?", (coding.code_id,))
    if not codable:
        raise ValidationError(ErrorCode.REFERENCE_NOT_FOUND, entity_ids=_ids(coding.code_id), detail={"entity": "code"})
    if codable[0][0] != 1:
        raise ValidationError(ErrorCode.CODE_NOT_CODABLE, entity_ids=_ids(coding.code_id))
    if tx.query("SELECT 1 FROM coding WHERE quotation_id = ? AND code_id = ?", (coding.quotation_id, coding.code_id)):
        raise ValidationError(ErrorCode.DUPLICATE_CODING, entity_ids=_ids(coding.quotation_id, coding.code_id))
    _require_authors(tx, coding.created_by)
    tx.execute(
        f"INSERT INTO coding ({_CODING_COLUMNS}) VALUES (?, ?, ?, ?, ?)",
        (coding.id, coding.quotation_id, coding.code_id, coding.created_at, coding.created_by),
    )


def delete_coding(tx: WriteTransaction, coding_id: CodingId, *, quotation_id: QuotationId, code_id: CodeId) -> None:
    """Remove exactly one coding (unlink one code from one quotation; Stage 5.7).

    The coding must still exist and still join ``quotation_id`` to ``code_id`` (the caller's view of it); otherwise
    ``REFERENCE_NOT_FOUND`` (``entity=coding``) and nothing changes. The quotation, its revision, snapshot and offsets,
    the code and every other coding are left untouched. This is not a code or quotation deletion.
    """
    tx = _writer(tx)
    rows = tx.query("SELECT quotation_id, code_id FROM coding WHERE id = ?", (coding_id,))
    if not rows or rows[0][0] != quotation_id or rows[0][1] != code_id:
        raise ValidationError(ErrorCode.REFERENCE_NOT_FOUND, entity_ids=_ids(coding_id), detail={"entity": "coding"})
    deleted = tx.execute(
        "DELETE FROM coding WHERE id = ? AND quotation_id = ? AND code_id = ?", (coding_id, quotation_id, code_id)
    )
    if deleted != 1:  # pragma: no cover - the row was read just above, in the same transaction
        raise InternalError(ErrorCode.INTERNAL, detail={"reason": "coding_not_deleted"})


def get_coding(q: Reader, coding_id: CodingId) -> Coding | None:
    rows = _reader(q).query(f"SELECT {_CODING_COLUMNS} FROM coding WHERE id = ?", (coding_id,))
    return _one(rows, "coding", _coding)


def list_codings(q: Reader, quotation_id: QuotationId) -> list[Coding]:
    """The codings of one quotation."""
    rows = _reader(q).query(
        f"SELECT {_CODING_COLUMNS} FROM coding WHERE quotation_id = ? ORDER BY created_at, id", (quotation_id,)
    )
    return [_load("coding", row, _coding) for row in rows]


def list_codings_for_document(q: Reader, document_id: DocumentId) -> list[Coding]:
    """The codings of every quotation of one document."""
    rows = _reader(q).query(
        "SELECT c.id, c.quotation_id, c.code_id, c.created_at, c.created_by FROM coding c"
        " JOIN quotation q ON q.id = c.quotation_id WHERE q.document_id = ? ORDER BY c.created_at, c.id",
        (document_id,),
    )
    return [_load("coding", row, _coding) for row in rows]


def list_codings_for_codes(q: Reader, code_ids: Sequence[CodeId], *, chunk: int | None = None) -> list[Coding]:
    """The codings that apply any of ``code_ids`` (each coding once), by creation time then id (Stage 6b).

    Read-only; ids are read in chunks as in ``list_quotations_by_ids`` and the merged rows are ordered afterwards, so
    the result is the same however the ids are split. Codes without codings contribute nothing.
    """
    found: list[Coding] = []
    for ids in _chunked(code_ids, chunk):
        rows = _reader(q).query(
            f"SELECT {_CODING_COLUMNS} FROM coding WHERE code_id IN ({_placeholders(len(ids))})", tuple(ids)
        )
        found.extend(_load("coding", row, _coding) for row in rows)
    found.sort(key=lambda c: (c.created_at, c.id))
    return found


def list_codings_for_quotations(
    q: Reader, quotation_ids: Sequence[QuotationId], *, chunk: int | None = None
) -> list[Coding]:
    """Every coding of the listed quotations (each coding once), by creation time then id (Stage 6b)."""
    found: list[Coding] = []
    for ids in _chunked(quotation_ids, chunk):
        rows = _reader(q).query(
            f"SELECT {_CODING_COLUMNS} FROM coding WHERE quotation_id IN ({_placeholders(len(ids))})", tuple(ids)
        )
        found.extend(_load("coding", row, _coding) for row in rows)
    found.sort(key=lambda c: (c.created_at, c.id))
    return found


# --- document groups and their members (schema v2; Stage A7.3) ------------------------------------------------------
# Groups are flat; a document belongs to any number of groups or none; a membership has no id of its own. Nothing here
# touches documents, revisions, quotations, codings or source bytes: deleting a group removes only its memberships
# (the foreign key's CASCADE, verified here), and a membership never changes the group's own row.


def insert_document_group(tx: WriteTransaction, group: DocumentGroup) -> None:
    """Add a group. Names are unique by exact code-point comparison (NFC and NFD spellings are different names)."""
    tx = _writer(tx)
    group = _checked(group, DocumentGroup)
    _require_absent(tx, "document_group", group.id)
    if tx.query("SELECT 1 FROM document_group WHERE name = ?", (group.name,)):
        raise ValidationError(ErrorCode.DUPLICATE_NAME, entity_ids=_ids(group.id), detail={"entity": "document_group"})
    _require_authors(tx, group.created_by, group.modified_by)
    tx.execute(
        f"INSERT INTO document_group ({_GROUP_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            group.id,
            group.name,
            group.description,
            group.created_at,
            group.created_by,
            group.modified_at,
            group.modified_by,
        ),
    )


def get_document_group(q: Reader, group_id: DocumentGroupId) -> DocumentGroup | None:
    rows = _reader(q).query(f"SELECT {_GROUP_COLUMNS} FROM document_group WHERE id = ?", (group_id,))
    return _one(rows, "document_group", _group)


def list_document_groups(q: Reader) -> list[DocumentGroup]:
    """All groups in creation order, then id (the UI sorts with locale collation)."""
    rows = _reader(q).query(f"SELECT {_GROUP_COLUMNS} FROM document_group ORDER BY created_at, id")
    return [_load("document_group", row, _group) for row in rows]


def list_group_memberships(q: Reader) -> list[tuple[DocumentGroupId, DocumentId]]:
    """Every membership as ``(group id, document id)``, ordered by group id then document id."""
    rows = _reader(q).query("SELECT group_id, document_id FROM document_group_member ORDER BY group_id, document_id")
    return [(DocumentGroupId(row[0]), DocumentId(row[1])) for row in rows]


def list_group_member_ids(q: Reader, group_id: DocumentGroupId) -> list[DocumentId]:
    """The documents of one group, ordered by document id."""
    rows = _reader(q).query(
        "SELECT document_id FROM document_group_member WHERE group_id = ? ORDER BY document_id", (group_id,)
    )
    return [DocumentId(row[0]) for row in rows]


def check_group_change(q: Reader, group: DocumentGroup) -> DocumentGroup:
    """Why ``group`` (a changed version of a stored group) cannot be written, raised as a typed error; else the stored
    group. Only the name and the description may differ: the id and the creation metadata must equal the stored ones;
    the name must stay unique by exact code points (this group excluded)."""
    q = _reader(q)
    group = _checked(group, DocumentGroup)
    stored = get_document_group(q, group.id)
    if stored is None:
        raise ValidationError(
            ErrorCode.REFERENCE_NOT_FOUND, entity_ids=_ids(group.id), detail={"entity": "document_group"}
        )
    for field in ("created_at", "created_by"):
        if getattr(stored, field) != getattr(group, field):
            raise ValidationError(
                ErrorCode.CONSTRAINT_VIOLATION,
                entity_ids=_ids(group.id),
                detail={"field": field, "reason": "immutable"},
            )
    if q.query("SELECT 1 FROM document_group WHERE name = ? AND id <> ?", (group.name, group.id)):
        raise ValidationError(ErrorCode.DUPLICATE_NAME, entity_ids=_ids(group.id), detail={"entity": "document_group"})
    _require_authors(q, group.modified_by)
    return stored


def update_document_group(tx: WriteTransaction, group: DocumentGroup, *, expected_modified_at: Timestamp) -> None:
    """Write a group's new name and description with its new modification time and author. ``expected_modified_at``
    is the caller's view: if the stored group changed since, ``REFERENCE_NOT_FOUND`` (``reason=changed``) and nothing
    is written. Memberships are not involved."""
    tx = _writer(tx)
    stored = check_group_change(tx, group)
    if stored.modified_at != expected_modified_at:
        raise ValidationError(
            ErrorCode.REFERENCE_NOT_FOUND,
            entity_ids=_ids(group.id),
            detail={"entity": "document_group", "reason": "changed"},
        )
    changed = tx.execute(
        "UPDATE document_group SET name = ?, description = ?, modified_at = ?, modified_by = ?"
        " WHERE id = ? AND modified_at = ?",
        (group.name, group.description, group.modified_at, group.modified_by, group.id, expected_modified_at),
    )
    if changed != 1:  # pragma: no cover - the row was checked just above, in the same transaction
        raise InternalError(ErrorCode.INTERNAL, detail={"reason": "group_not_changed"})


def delete_document_group(
    tx: WriteTransaction, group_id: DocumentGroupId, *, expected_modified_at: Timestamp, expected_members: int
) -> int:
    """Delete one group and, through the foreign key's CASCADE, exactly its memberships; returns how many.

    The caller's view is checked inside this transaction: the group must still have ``expected_modified_at`` and exactly
    ``expected_members`` members, otherwise ``REFERENCE_NOT_FOUND`` (``reason=changed``) and nothing is deleted. No
    document, revision, quotation, coding or other group is touched; that every membership of the group is gone and
    no other membership changed is verified before the function returns.
    """
    tx = _writer(tx)
    stored = get_document_group(tx, group_id)
    members = len(list_group_member_ids(tx, group_id)) if stored is not None else 0
    if stored is None or stored.modified_at != expected_modified_at or members != expected_members:
        raise ValidationError(
            ErrorCode.REFERENCE_NOT_FOUND,
            entity_ids=_ids(group_id),
            detail={"entity": "document_group", "reason": "changed"},
        )
    others = tx.query("SELECT count(*) FROM document_group_member WHERE group_id <> ?", (group_id,))[0][0]
    if tx.execute("DELETE FROM document_group WHERE id = ?", (group_id,)) != 1:  # pragma: no cover - read just above
        raise InternalError(ErrorCode.INTERNAL, detail={"reason": "group_not_deleted"})
    left = tx.query("SELECT count(*) FROM document_group_member WHERE group_id = ?", (group_id,))[0][0]
    now = tx.query("SELECT count(*) FROM document_group_member WHERE group_id <> ?", (group_id,))[0][0]
    if left != 0 or now != others:  # pragma: no cover - the foreign key cascades exactly the group's rows
        raise InternalError(ErrorCode.INTERNAL, detail={"reason": "membership_cascade"})
    return members


def replace_group_members(
    tx: WriteTransaction,
    group_id: DocumentGroupId,
    *,
    expected: Sequence[DocumentId],
    desired: Sequence[DocumentId],
    created_at: Timestamp,
    created_by: AuthorId,
) -> tuple[tuple[DocumentId, ...], tuple[DocumentId, ...]]:
    """Make the member set of a group exactly ``desired``; returns ``(added, removed)`` (document ids, sorted).

    All inside the caller's transaction, so a failure leaves the memberships as they were: the group must exist; its
    stored member set must equal ``expected`` (the caller's view; otherwise ``REFERENCE_NOT_FOUND``,
    ``reason=members_changed``); every desired document must exist (``REFERENCE_NOT_FOUND``,
    ``entity=document``). Both lists are sets: repeated ids count once. Only memberships are inserted or deleted; the
    group's own row, documents and everything else stay.
    The final member set is read back and must equal ``desired``.
    """
    tx = _writer(tx)
    _require(tx, "document_group", group_id, entity="document_group")
    current = set(list_group_member_ids(tx, group_id))
    if current != set(expected):
        raise ValidationError(
            ErrorCode.REFERENCE_NOT_FOUND,
            entity_ids=_ids(group_id),
            detail={"entity": "document_group", "reason": "members_changed"},
        )
    wanted = set(desired)
    for document_id in sorted(wanted):
        if type(document_id) is not str or _ids(document_id) != (document_id,):
            raise ValidationError(
                ErrorCode.CONSTRAINT_VIOLATION, detail={"field": "document_id", "reason": "id_format"}
            )
        _require(tx, "document", document_id)
    _require_authors(tx, created_by)
    parse_timestamp(created_at, field="created_at")
    added = tuple(sorted(wanted - current))
    removed = tuple(sorted(current - wanted))
    for document_id in removed:
        tx.execute("DELETE FROM document_group_member WHERE group_id = ? AND document_id = ?", (group_id, document_id))
    for document_id in added:
        tx.execute(
            "INSERT INTO document_group_member (group_id, document_id, created_at, created_by) VALUES (?, ?, ?, ?)",
            (group_id, document_id, created_at, created_by),
        )
    if set(list_group_member_ids(tx, group_id)) != wanted:  # pragma: no cover - verified inside the transaction
        raise InternalError(ErrorCode.INTERNAL, detail={"reason": "members_not_replaced"})
    return added, removed
