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
``update_code`` changes one code's name, description, colour and parent (Stage 5.8). The explicit Tier A A5/A6 deletion
commands (``delete_document``, ``delete_quotation`` and ``delete_code``) remove only the rows named by their confirmed
impact counts and never rewrite a revision's bytes or text in place (DATA_MODEL section 4).
"""

import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from typing import Any, Final

from aspicioqda.domain.attribute_values import check_canonical
from aspicioqda.domain.digests import sha256_bytes
from aspicioqda.domain.errors import (
    AppError,
    ErrorCode,
    IntegrityError,
    InternalError,
    ValidationError,
)
from aspicioqda.domain.ids import (
    AttributeId,
    AuthorId,
    CodeId,
    CodingId,
    DocumentGroupId,
    DocumentId,
    MemoId,
    QuotationId,
    RevisionId,
    parse_id,
)
from aspicioqda.domain.memos import check_quotation_comment
from aspicioqda.domain.offsets import CodePoint, CpRange
from aspicioqda.domain.records import (
    Attribute,
    Author,
    Code,
    Coding,
    Document,
    DocumentAttributeValue,
    DocumentGroup,
    Memo,
    MemoLink,
    MemoTargetKind,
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
    "attribute": "SELECT 1 FROM attribute WHERE id = ?",
    "memo": "SELECT 1 FROM memo WHERE id = ?",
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
_ATTRIBUTE_COLUMNS: Final = "id, name, value_type, description, created_at, created_by, modified_at, modified_by"
_VALUE_COLUMNS: Final = "document_id, attribute_id, value_type, value, created_at, created_by, modified_at, modified_by"
_MEMO_COLUMNS: Final = "id, title, body, created_at, created_by, modified_at, modified_by"
_MEMO_LINK_COLUMNS: Final = "memo_id, document_id, quotation_id, code_id, created_at, created_by"

_TARGET_KIND_ORDER: Final[dict[MemoTargetKind, int]] = {"document": 0, "quotation": 1, "code": 2}
_MEMO_LINK_EXISTS_SQL: Final[dict[MemoTargetKind, str]] = {
    "document": "SELECT 1 FROM memo_link WHERE memo_id = ? AND document_id = ?",
    "quotation": "SELECT 1 FROM memo_link WHERE memo_id = ? AND quotation_id = ?",
    "code": "SELECT 1 FROM memo_link WHERE memo_id = ? AND code_id = ?",
}
_MEMO_LINK_DELETE_SQL: Final[dict[MemoTargetKind, str]] = {
    "document": "DELETE FROM memo_link WHERE memo_id = ? AND document_id = ?",
    "quotation": "DELETE FROM memo_link WHERE memo_id = ? AND quotation_id = ?",
    "code": "DELETE FROM memo_link WHERE memo_id = ? AND code_id = ?",
}
_MEMOS_FOR_TARGET_SQL: Final[dict[MemoTargetKind, str]] = {
    "document": (
        "SELECT m.id, m.title, m.body, m.created_at, m.created_by, m.modified_at, m.modified_by"
        " FROM memo m JOIN memo_link ml ON ml.memo_id = m.id"
        " WHERE ml.document_id = ? ORDER BY m.created_at, m.id"
    ),
    "quotation": (
        "SELECT m.id, m.title, m.body, m.created_at, m.created_by, m.modified_at, m.modified_by"
        " FROM memo m JOIN memo_link ml ON ml.memo_id = m.id"
        " WHERE ml.quotation_id = ? ORDER BY m.created_at, m.id"
    ),
    "code": (
        "SELECT m.id, m.title, m.body, m.created_at, m.created_by, m.modified_at, m.modified_by"
        " FROM memo m JOIN memo_link ml ON ml.memo_id = m.id"
        " WHERE ml.code_id = ? ORDER BY m.created_at, m.id"
    ),
}

#: Most ids bound in one ``IN (...)`` statement by the batch readers; longer id lists are read in several statements
#: whose rows are merged and ordered afterwards (Stage 6b). Far below SQLite's limit on bound parameters.
QUERY_CHUNK: Final = 400
_SHA256_RE: Final = re.compile(r"[0-9a-f]{64}")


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


def _checked[R: (Author, Document, SourceRevision, Quotation, Code, Coding, DocumentGroup, Attribute, Memo, MemoLink)](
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


def _require_canonical_id(value: str, *, field: str) -> None:
    if type(value) is not str or _ids(value) != (value,):
        raise ValidationError(ErrorCode.CONSTRAINT_VIOLATION, detail={"field": field, "reason": "id_format"})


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


def _attribute(row: Row) -> Attribute:
    return Attribute(
        id=AttributeId(row[0]),
        name=row[1],
        value_type=row[2],
        description=row[3],
        created_at=Timestamp(row[4]),
        created_by=AuthorId(row[5]),
        modified_at=Timestamp(row[6]),
        modified_by=AuthorId(row[7]),
    )


def _attribute_value(row: Row) -> DocumentAttributeValue:
    return DocumentAttributeValue(
        document_id=DocumentId(row[0]),
        attribute_id=AttributeId(row[1]),
        value_type=row[2],
        value=row[3],
        created_at=Timestamp(row[4]),
        created_by=AuthorId(row[5]),
        modified_at=Timestamp(row[6]),
        modified_by=AuthorId(row[7]),
    )


def _memo(row: Row) -> Memo:
    return Memo(
        id=MemoId(row[0]),
        title=row[1],
        body=row[2],
        created_at=Timestamp(row[3]),
        created_by=AuthorId(row[4]),
        modified_at=Timestamp(row[5]),
        modified_by=AuthorId(row[6]),
    )


def _memo_link(row: Row) -> MemoLink:
    return MemoLink(
        memo_id=MemoId(row[0]),
        document_id=None if row[1] is None else DocumentId(row[1]),
        quotation_id=None if row[2] is None else QuotationId(row[2]),
        code_id=None if row[3] is None else CodeId(row[3]),
        created_at=Timestamp(row[4]),
        created_by=AuthorId(row[5]),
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


@dataclass(frozen=True, slots=True)
class DocumentDeletionCounts:
    """Rows that deleting one document removes explicitly, in cascade-audit order (DATA_MODEL section 4)."""

    quotations: int
    codings: int
    memo_links: int
    group_memberships: int
    attribute_values: int
    revisions: int


def document_deletion_counts(q: Reader, document_id: DocumentId) -> DocumentDeletionCounts | None:
    """The exact impact of deleting ``document_id`` (read-only), or ``None`` if the document does not exist."""
    q = _reader(q)
    if get_document(q, document_id) is None:
        return None
    quotations = int(q.query("SELECT count(*) FROM quotation WHERE document_id = ?", (document_id,))[0][0])
    codings = int(
        q.query(
            "SELECT count(*) FROM coding WHERE quotation_id IN (SELECT id FROM quotation WHERE document_id = ?)",
            (document_id,),
        )[0][0]
    )
    memo_links = int(
        q.query(
            "SELECT count(*) FROM memo_link"
            " WHERE document_id = ? OR quotation_id IN (SELECT id FROM quotation WHERE document_id = ?)",
            (document_id, document_id),
        )[0][0]
    )
    memberships = int(q.query("SELECT count(*) FROM document_group_member WHERE document_id = ?", (document_id,))[0][0])
    values = int(q.query("SELECT count(*) FROM document_attribute_value WHERE document_id = ?", (document_id,))[0][0])
    revisions = int(q.query("SELECT count(*) FROM source_revision WHERE document_id = ?", (document_id,))[0][0])
    return DocumentDeletionCounts(quotations, codings, memo_links, memberships, values, revisions)


def delete_document(
    tx: WriteTransaction,
    document_id: DocumentId,
    *,
    expected: DocumentDeletionCounts,
    expected_revision_id: RevisionId,
) -> DocumentDeletionCounts:
    """Delete one document and exactly the rows its confirmed impact reported, in one transaction.

    The document, its current revision id and the exact impact counts are re-checked inside this transaction; a
    changed state raises ``REFERENCE_NOT_FOUND`` (``entity=document``, ``reason=changed``) and deletes nothing.
    Memos, codes, groups, attributes and other documents are never touched: memo links are explicitly unlinked,
    codings and quotations are deleted explicitly, then attribute values, group memberships, revisions and the
    document itself. No row outside the confirmed document is removed.
    """
    tx = _writer(tx)
    if type(expected) is not DocumentDeletionCounts or type(expected_revision_id) is not str:
        raise ValidationError(ErrorCode.CONSTRAINT_VIOLATION, detail={"field": "expected", "reason": "expected_type"})
    stored = get_document(tx, document_id)
    meta = get_current_revision_meta(tx, document_id)
    actual = document_deletion_counts(tx, document_id)
    if stored is None or meta is None or meta[0] != expected_revision_id or actual != expected:
        raise ValidationError(
            ErrorCode.REFERENCE_NOT_FOUND,
            entity_ids=_ids(document_id),
            detail={"entity": "document", "reason": "changed"},
        )
    assert actual is not None
    deleted_memo_links = tx.execute(
        "DELETE FROM memo_link"
        " WHERE document_id = ? OR quotation_id IN (SELECT id FROM quotation WHERE document_id = ?)",
        (document_id, document_id),
    )
    deleted_codings = tx.execute(
        "DELETE FROM coding WHERE quotation_id IN (SELECT id FROM quotation WHERE document_id = ?)",
        (document_id,),
    )
    deleted_quotations = tx.execute("DELETE FROM quotation WHERE document_id = ?", (document_id,))
    deleted_values = tx.execute("DELETE FROM document_attribute_value WHERE document_id = ?", (document_id,))
    deleted_memberships = tx.execute("DELETE FROM document_group_member WHERE document_id = ?", (document_id,))
    deleted_revisions = tx.execute("DELETE FROM source_revision WHERE document_id = ?", (document_id,))
    deleted_document = tx.execute("DELETE FROM document WHERE id = ?", (document_id,))
    if (
        deleted_memo_links != actual.memo_links
        or deleted_codings != actual.codings
        or deleted_quotations != actual.quotations
        or deleted_values != actual.attribute_values
        or deleted_memberships != actual.group_memberships
        or deleted_revisions != actual.revisions
        or deleted_document != 1
    ):  # pragma: no cover - the counts were read just above, in the same transaction
        raise InternalError(ErrorCode.INTERNAL, detail={"reason": "document_delete_counts"})
    left = document_deletion_counts(tx, document_id)
    if left is not None:  # pragma: no cover - every child row was deleted just above in this transaction
        raise InternalError(ErrorCode.INTERNAL, detail={"reason": "document_not_deleted"})
    return actual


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


def get_current_revision_seq(q: Reader, document_id: DocumentId) -> int | None:
    """The sequence number of the document's current revision, or ``None`` for a document with no revision.

    Metadata only. The ``current_revision`` view that ``get_current_revision`` reads is, by definition, the document's
    row with the highest ``seq`` (ADR-005); this is that same ``MAX(seq)`` (``insert_quotation`` uses the same
    expression), taken over the unique ``(document_id, seq)`` index, so it is answered from the index alone: no
    revision text, original bytes or digest is read, decoded or verified, and no revision record is built or validated.
    A stored value that is not a positive integer is a damaged project (``INVALID_STORED_RECORD``).
    """
    rows = _reader(q).query("SELECT MAX(seq) FROM source_revision WHERE document_id = ?", (document_id,))
    seq = rows[0][0]  # an aggregate without GROUP BY always yields exactly one row; NULL when the document has none
    if seq is None:
        return None
    if type(seq) is not int or seq < 1:  # the reasons are those of SourceRevision.validate
        raise IntegrityError(
            ErrorCode.INVALID_STORED_RECORD,
            entity_ids=_ids(document_id),
            detail={
                "entity": "source_revision",
                "field": "seq",
                "reason": "not_integer" if type(seq) is not int else "out_of_range",
            },
        )
    return seq


def get_current_revision_meta(q: Reader, document_id: DocumentId) -> tuple[RevisionId, int] | None:
    """The id and sequence number of the document's current revision, or ``None`` if it has none (metadata only)."""
    rows = _reader(q).query(
        "SELECT id, seq FROM source_revision WHERE document_id = ? ORDER BY seq DESC LIMIT 1", (document_id,)
    )
    if not rows:
        return None
    rev_id, seq = rows[0]
    if type(rev_id) is not str or _ids(rev_id) != (rev_id,):
        raise IntegrityError(
            ErrorCode.INVALID_STORED_RECORD,
            entity_ids=_ids(document_id),
            detail={"entity": "source_revision", "field": "id", "reason": "id_format"},
        )
    if type(seq) is not int or seq < 1:
        raise IntegrityError(
            ErrorCode.INVALID_STORED_RECORD,
            entity_ids=_ids(document_id),
            detail={
                "entity": "source_revision",
                "field": "seq",
                "reason": "not_integer" if type(seq) is not int else "out_of_range",
            },
        )
    return RevisionId(rev_id), seq


def list_revision_seqs(
    q: Reader, revision_ids: Sequence[RevisionId], *, chunk: int | None = None
) -> dict[RevisionId, int]:
    """Sequence numbers for the listed revisions, metadata only (never reads text or original bytes; Stage A8.2)."""
    found: dict[RevisionId, int] = {}
    for ids in _chunked(revision_ids, chunk):
        rows = _reader(q).query(
            f"SELECT id, seq FROM source_revision WHERE id IN ({_placeholders(len(ids))})", tuple(ids)
        )
        for rev_id, seq in rows:
            if type(seq) is not int or seq < 1:
                raise IntegrityError(
                    ErrorCode.INVALID_STORED_RECORD,
                    entity_ids=_ids(rev_id),
                    detail={
                        "entity": "source_revision",
                        "field": "seq",
                        "reason": "not_integer" if type(seq) is not int else "out_of_range",
                    },
                )
            found[RevisionId(rev_id)] = seq
    return found


def list_current_revision_seqs(
    q: Reader, document_ids: Sequence[DocumentId], *, chunk: int | None = None
) -> dict[DocumentId, int]:
    """Current revision sequence numbers for the listed documents, metadata only (Stage A8.2)."""
    found: dict[DocumentId, int] = {}
    for ids in _chunked(document_ids, chunk):
        rows = _reader(q).query(
            f"SELECT document_id, MAX(seq) FROM source_revision WHERE document_id IN ({_placeholders(len(ids))})"
            " GROUP BY document_id",
            tuple(ids),
        )
        for doc_id, seq in rows:
            if type(seq) is not int or seq < 1:
                raise IntegrityError(
                    ErrorCode.INVALID_STORED_RECORD,
                    entity_ids=_ids(doc_id),
                    detail={
                        "entity": "source_revision",
                        "field": "seq",
                        "reason": "not_integer" if type(seq) is not int else "out_of_range",
                    },
                )
            found[DocumentId(doc_id)] = seq
    return found


@dataclass(frozen=True, slots=True)
class CurrentRevisionMeta:
    """Metadata for a document's current revision without reading text or original bytes (Stage A10.2)."""

    document_id: DocumentId
    revision_id: RevisionId
    seq: int
    text_sha256: str
    cp_length: int


@dataclass(frozen=True, slots=True)
class CurrentRevisionTextRow:
    """Verified canonical text and metadata for a document's current revision, skipping original bytes (Stage A10.2)."""

    document_id: DocumentId
    revision_id: RevisionId
    seq: int
    text: str
    text_sha256: str
    cp_length: int


def _validate_revision_meta(
    doc_id: object, rev_id: object, seq: object, text_sha256: object, cp_length: object
) -> CurrentRevisionMeta:
    if type(doc_id) is not str or _ids(doc_id) != (doc_id,):
        raise IntegrityError(
            ErrorCode.INVALID_STORED_RECORD,
            entity_ids=_ids(rev_id),
            detail={"entity": "source_revision", "field": "document_id", "reason": "id_format"},
        )
    if type(rev_id) is not str or _ids(rev_id) != (rev_id,):
        raise IntegrityError(
            ErrorCode.INVALID_STORED_RECORD,
            entity_ids=_ids(doc_id),
            detail={"entity": "source_revision", "field": "id", "reason": "id_format"},
        )
    if type(seq) is not int or seq < 1:
        raise IntegrityError(
            ErrorCode.INVALID_STORED_RECORD,
            entity_ids=_ids(rev_id, doc_id),
            detail={
                "entity": "source_revision",
                "field": "seq",
                "reason": "not_integer" if type(seq) is not int else "out_of_range",
            },
        )
    if type(text_sha256) is not str or _SHA256_RE.fullmatch(text_sha256) is None:
        raise IntegrityError(
            ErrorCode.INVALID_STORED_RECORD,
            entity_ids=_ids(rev_id, doc_id),
            detail={"entity": "source_revision", "field": "text_sha256", "reason": "format"},
        )
    if type(cp_length) is not int or cp_length < 0:
        raise IntegrityError(
            ErrorCode.INVALID_STORED_RECORD,
            entity_ids=_ids(rev_id, doc_id),
            detail={
                "entity": "source_revision",
                "field": "cp_length",
                "reason": "not_integer" if type(cp_length) is not int else "out_of_range",
            },
        )
    return CurrentRevisionMeta(DocumentId(doc_id), RevisionId(rev_id), seq, text_sha256, cp_length)


def list_current_revision_metas(
    q: Reader, document_ids: Sequence[DocumentId], *, chunk: int | None = None
) -> dict[DocumentId, CurrentRevisionMeta]:
    """Current revision metadata for the listed documents; never reads ``text`` or ``original_bytes`` (Stage A10.2)."""
    reader = _reader(q)
    found: dict[DocumentId, CurrentRevisionMeta] = {}
    for ids in _chunked(document_ids, chunk):
        rows = reader.query(
            "SELECT document_id, id, seq, text_sha256, cp_length FROM current_revision"
            f" WHERE document_id IN ({_placeholders(len(ids))})",
            tuple(ids),
        )
        for doc_id, rev_id, seq, text_sha256, cp_length in rows:
            meta = _validate_revision_meta(doc_id, rev_id, seq, text_sha256, cp_length)
            if meta.document_id in found:
                raise IntegrityError(
                    ErrorCode.INVALID_STORED_RECORD,
                    entity_ids=_ids(meta.document_id),
                    detail={"entity": "source_revision", "reason": "duplicate_current_revision"},
                )
            found[meta.document_id] = meta
    return found


def list_current_revision_texts(
    q: Reader, document_ids: Sequence[DocumentId], *, chunk: int | None = None
) -> dict[DocumentId, CurrentRevisionTextRow]:
    """Current revision canonical text and metadata for the listed documents; never reads ``original_bytes`` (A10.2).

    Re-verifies every metadata field, strict UTF-8 (no lone surrogates), absence of U+0000, exact code-point length,
    and SHA-256 digest; fails closed with a content-free ``IntegrityError(INVALID_STORED_RECORD)``.
    """
    reader = _reader(q)
    found: dict[DocumentId, CurrentRevisionTextRow] = {}
    for ids in _chunked(document_ids, chunk):
        rows = reader.query(
            "SELECT document_id, id, seq, text, text_sha256, cp_length FROM current_revision"
            f" WHERE document_id IN ({_placeholders(len(ids))})",
            tuple(ids),
        )
        for doc_id, rev_id, seq, text, text_sha256, cp_length in rows:
            meta = _validate_revision_meta(doc_id, rev_id, seq, text_sha256, cp_length)
            if type(text) is not str:
                raise IntegrityError(
                    ErrorCode.INVALID_STORED_RECORD,
                    entity_ids=_ids(meta.revision_id, meta.document_id),
                    detail={"entity": "source_revision", "field": "text", "reason": "not_text"},
                )
            if "\x00" in text:
                raise IntegrityError(
                    ErrorCode.INVALID_STORED_RECORD,
                    entity_ids=_ids(meta.revision_id, meta.document_id),
                    detail={"entity": "source_revision", "field": "text", "reason": "nul_character"},
                )
            try:
                encoded = text.encode("utf-8")
            except UnicodeEncodeError:
                raise IntegrityError(
                    ErrorCode.INVALID_STORED_RECORD,
                    entity_ids=_ids(meta.revision_id, meta.document_id),
                    detail={"entity": "source_revision", "field": "text", "reason": "lone_surrogate"},
                ) from None
            if len(text) != meta.cp_length:
                raise IntegrityError(
                    ErrorCode.INVALID_STORED_RECORD,
                    entity_ids=_ids(meta.revision_id, meta.document_id),
                    detail={"entity": "source_revision", "field": "cp_length", "reason": "does_not_match"},
                )
            if sha256_bytes(encoded) != meta.text_sha256:
                raise IntegrityError(
                    ErrorCode.INVALID_STORED_RECORD,
                    entity_ids=_ids(meta.revision_id, meta.document_id),
                    detail={"entity": "source_revision", "field": "text_sha256", "reason": "does_not_match"},
                )
            if meta.document_id in found:
                raise IntegrityError(
                    ErrorCode.INVALID_STORED_RECORD,
                    entity_ids=_ids(meta.document_id),
                    detail={"entity": "source_revision", "reason": "duplicate_current_revision"},
                )
            found[meta.document_id] = CurrentRevisionTextRow(
                meta.document_id,
                meta.revision_id,
                meta.seq,
                text,
                meta.text_sha256,
                meta.cp_length,
            )
    return found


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


def list_quotation_order(q: Reader) -> list[tuple[DocumentId, QuotationId]]:
    """Every quotation id with its document id, in document listing order, then position and id.

    Read-only deterministic display-numbering aid; it adds no schema column and changes nothing stored.
    """
    rows = _reader(q).query(
        "SELECT q.document_id, q.id FROM quotation q JOIN document d ON d.id = q.document_id"
        " ORDER BY d.created_at, d.id, q.start_cp, q.end_cp, q.id"
    )
    return [(DocumentId(str(row[0])), QuotationId(str(row[1]))) for row in rows]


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


def update_quotation_comment(
    tx: WriteTransaction,
    quotation_id: QuotationId,
    *,
    comment: str,
    modified_at: str,
    modified_by: AuthorId,
    expected_modified_at: str,
) -> None:
    """Update only a quotation's comment and modification metadata (Stage A8.2).

    ``document_id``, ``revision_id``, ``revision_text_sha256``, ``start_cp``, ``end_cp``, ``text_snapshot``,
    ``created_at``, ``created_by`` and every ``coding`` row are never touched. If the quotation does not exist or its
    stored ``modified_at`` differs from ``expected_modified_at``, raises ``REFERENCE_NOT_FOUND`` (``reason=changed``).
    """
    tx = _writer(tx)
    _require_canonical_id(quotation_id, field="quotation_id")
    check_quotation_comment(comment)
    parse_timestamp(modified_at, field="modified_at")
    _require_canonical_id(modified_by, field="modified_by")
    _require_authors(tx, modified_by)
    stored = get_quotation(tx, quotation_id)
    if stored is None or stored.modified_at != expected_modified_at:
        raise ValidationError(
            ErrorCode.REFERENCE_NOT_FOUND,
            entity_ids=_ids(quotation_id),
            detail={"entity": "quotation", "reason": "changed"},
        )
    changed = tx.execute(
        "UPDATE quotation SET comment = ?, modified_at = ?, modified_by = ? WHERE id = ? AND modified_at = ?",
        (comment, modified_at, modified_by, quotation_id, expected_modified_at),
    )
    if changed != 1:  # pragma: no cover - the row was checked just above, in the same transaction
        raise InternalError(ErrorCode.INTERNAL, detail={"reason": "quotation_not_changed"})


@dataclass(frozen=True, slots=True)
class QuotationDeletionCounts:
    """Rows that deleting one quotation removes or unlinks (DATA_MODEL section 4)."""

    codings: int
    memo_links: int


def quotation_deletion_counts(q: Reader, quotation_id: QuotationId) -> QuotationDeletionCounts | None:
    """The exact impact of deleting ``quotation_id`` (read-only), or ``None`` if the quotation does not exist."""
    q = _reader(q)
    if get_quotation(q, quotation_id) is None:
        return None
    codings = int(q.query("SELECT count(*) FROM coding WHERE quotation_id = ?", (quotation_id,))[0][0])
    memo_links = int(q.query("SELECT count(*) FROM memo_link WHERE quotation_id = ?", (quotation_id,))[0][0])
    return QuotationDeletionCounts(codings, memo_links)


def delete_quotation(
    tx: WriteTransaction,
    quotation_id: QuotationId,
    *,
    expected: QuotationDeletionCounts,
    expected_modified_at: str,
) -> QuotationDeletionCounts:
    """Delete one quotation, unlink its memo links and let its codings cascade, exactly as confirmed.

    The quotation, its ``modified_at`` and the exact impact counts are re-checked inside this transaction; a changed
    state raises ``REFERENCE_NOT_FOUND`` (``entity=quotation``, ``reason=changed``) and deletes nothing. The document,
    its revisions and source bytes, memos, codes and other quotations are preserved.
    """
    tx = _writer(tx)
    if type(expected) is not QuotationDeletionCounts or type(expected_modified_at) is not str:
        raise ValidationError(ErrorCode.CONSTRAINT_VIOLATION, detail={"field": "expected", "reason": "expected_type"})
    stored = get_quotation(tx, quotation_id)
    actual = quotation_deletion_counts(tx, quotation_id)
    if stored is None or stored.modified_at != expected_modified_at or actual != expected:
        raise ValidationError(
            ErrorCode.REFERENCE_NOT_FOUND,
            entity_ids=_ids(quotation_id),
            detail={"entity": "quotation", "reason": "changed"},
        )
    assert actual is not None
    deleted_links = tx.execute("DELETE FROM memo_link WHERE quotation_id = ?", (quotation_id,))
    deleted_quotation = tx.execute("DELETE FROM quotation WHERE id = ?", (quotation_id,))
    if deleted_links != actual.memo_links or deleted_quotation != 1:  # pragma: no cover - read just above
        raise InternalError(ErrorCode.INTERNAL, detail={"reason": "quotation_delete_counts"})
    left_codings = int(tx.query("SELECT count(*) FROM coding WHERE quotation_id = ?", (quotation_id,))[0][0])
    if left_codings != 0:  # pragma: no cover - the foreign key cascades exactly the quotation's codings
        raise InternalError(ErrorCode.INTERNAL, detail={"reason": "coding_cascade"})
    if get_quotation(tx, quotation_id) is not None:  # pragma: no cover - deleted just above
        raise InternalError(ErrorCode.INTERNAL, detail={"reason": "quotation_not_deleted"})
    return actual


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


@dataclass(frozen=True, slots=True)
class CodeDeletionCounts:
    """Rows that deleting one code removes or re-parents (DATA_MODEL section 4)."""

    codings: int
    child_codes: int
    memo_links: int


def code_deletion_counts(q: Reader, code_id: CodeId) -> CodeDeletionCounts | None:
    """The exact impact of deleting ``code_id`` (read-only), or ``None`` if the code does not exist."""
    q = _reader(q)
    if get_code(q, code_id) is None:
        return None
    codings = int(q.query("SELECT count(*) FROM coding WHERE code_id = ?", (code_id,))[0][0])
    children = int(q.query("SELECT count(*) FROM code WHERE parent_id = ?", (code_id,))[0][0])
    memo_links = int(q.query("SELECT count(*) FROM memo_link WHERE code_id = ?", (code_id,))[0][0])
    return CodeDeletionCounts(codings, children, memo_links)


def check_code_deletion(
    q: Reader, code_id: CodeId, *, expected: CodeDeletionCounts, expected_modified_at: str
) -> tuple[Code, list[Code]]:
    """Validate a code deletion against the caller's view (read or write transaction; raises typed errors).

    Returns the stored code and its direct children. A stale or missing code raises ``REFERENCE_NOT_FOUND``
    (``entity=code``, ``reason=changed``). Re-parenting the direct children to the deleted code's parent must not
    create duplicate sibling names; that raises ``DUPLICATE_NAME`` (``entity=code``).
    """
    q = _reader(q)
    if type(expected) is not CodeDeletionCounts or type(expected_modified_at) is not str:
        raise ValidationError(ErrorCode.CONSTRAINT_VIOLATION, detail={"field": "expected", "reason": "expected_type"})
    stored = get_code(q, code_id)
    actual = code_deletion_counts(q, code_id)
    if stored is None or stored.modified_at != expected_modified_at or actual != expected:
        raise ValidationError(
            ErrorCode.REFERENCE_NOT_FOUND,
            entity_ids=_ids(code_id),
            detail={"entity": "code", "reason": "changed"},
        )
    rows = q.query(f"SELECT {_CODE_COLUMNS} FROM code WHERE parent_id = ? ORDER BY created_at, id", (code_id,))
    children = [_load("code", row, _code) for row in rows]
    if len(children) != expected.child_codes:  # pragma: no cover - count and rows share this transaction
        raise InternalError(ErrorCode.INTERNAL, detail={"reason": "code_delete_children"})
    for child in children:
        conflict = q.query(
            "SELECT 1 FROM code WHERE parent_id IS ? AND name = ? AND id <> ?",
            (stored.parent_id, child.name, child.id),
        )
        if conflict:
            raise ValidationError(ErrorCode.DUPLICATE_NAME, entity_ids=_ids(code_id), detail={"entity": "code"})
    return stored, children


def delete_code(
    tx: WriteTransaction,
    code_id: CodeId,
    *,
    expected: CodeDeletionCounts,
    expected_modified_at: str,
    now: Timestamp,
    author: AuthorId,
) -> CodeDeletionCounts:
    """Delete one code: re-parent direct children to its parent, unlink memo links, remove its codings, then the code.

    The caller's view and the exact impact counts are re-checked inside this transaction (``check_code_deletion``).
    Quotations, memos, other codes, documents and source bytes are preserved: a child code keeps its own descendants
    and codings; quotations and memos keep existing while their link/coding rows are removed explicitly.
    """
    tx = _writer(tx)
    stored, children = check_code_deletion(tx, code_id, expected=expected, expected_modified_at=expected_modified_at)
    parse_timestamp(now, field="modified_at")
    _require_authors(tx, author)
    reparented = tx.execute(
        "UPDATE code SET parent_id = ?, modified_at = ?, modified_by = ? WHERE parent_id = ?",
        (stored.parent_id, now, author, code_id),
    )
    if reparented != len(children):  # pragma: no cover - checked just above in the same transaction
        raise InternalError(ErrorCode.INTERNAL, detail={"reason": "code_reparent_counts"})
    deleted_links = tx.execute("DELETE FROM memo_link WHERE code_id = ?", (code_id,))
    deleted_codings = tx.execute("DELETE FROM coding WHERE code_id = ?", (code_id,))
    deleted_code = tx.execute("DELETE FROM code WHERE id = ?", (code_id,))
    if (
        deleted_links != expected.memo_links or deleted_codings != expected.codings or deleted_code != 1
    ):  # pragma: no cover - counts were checked just above in the same transaction
        raise InternalError(ErrorCode.INTERNAL, detail={"reason": "code_delete_counts"})
    if get_code(tx, code_id) is not None or code_deletion_counts(tx, code_id) is not None:  # pragma: no cover
        raise InternalError(ErrorCode.INTERNAL, detail={"reason": "code_not_deleted"})
    return expected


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


# --- document attributes and their values (schema v2; Stage A7.4) ---------------------------------------------------
# An attribute is defined once per project with one immutable type; a document has at most one value per attribute and
# a missing value is the absence of a row. Nothing here touches documents, revisions, quotations, codings, source bytes
# or groups: deleting an attribute removes only its values (the foreign key's CASCADE, verified here).


@dataclass(frozen=True, slots=True)
class ValuePlan:
    """What a set of value changes does to one document's stored values (all tuples are attribute ids, sorted)."""

    added: tuple[AttributeId, ...]
    replaced: tuple[AttributeId, ...]
    cleared: tuple[AttributeId, ...]

    @property
    def destroys_data(self) -> bool:
        """Replacing or clearing an assigned value overwrites information that cannot be recovered without a backup."""
        return bool(self.replaced or self.cleared)

    @property
    def empty(self) -> bool:
        return not (self.added or self.replaced or self.cleared)


def insert_attribute(tx: WriteTransaction, attribute: Attribute) -> None:
    """Add an attribute definition. Names are unique by exact code-point comparison (NFC and NFD are different)."""
    tx = _writer(tx)
    attribute = _checked(attribute, Attribute)
    _require_absent(tx, "attribute", attribute.id)
    if tx.query("SELECT 1 FROM attribute WHERE name = ?", (attribute.name,)):
        raise ValidationError(ErrorCode.DUPLICATE_NAME, entity_ids=_ids(attribute.id), detail={"entity": "attribute"})
    _require_authors(tx, attribute.created_by, attribute.modified_by)
    tx.execute(
        f"INSERT INTO attribute ({_ATTRIBUTE_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            attribute.id,
            attribute.name,
            attribute.value_type,
            attribute.description,
            attribute.created_at,
            attribute.created_by,
            attribute.modified_at,
            attribute.modified_by,
        ),
    )


def get_attribute(q: Reader, attribute_id: AttributeId) -> Attribute | None:
    rows = _reader(q).query(f"SELECT {_ATTRIBUTE_COLUMNS} FROM attribute WHERE id = ?", (attribute_id,))
    return _one(rows, "attribute", _attribute)


def list_attributes(q: Reader) -> list[Attribute]:
    """All attribute definitions in creation order, then id (the UI sorts with locale collation)."""
    rows = _reader(q).query(f"SELECT {_ATTRIBUTE_COLUMNS} FROM attribute ORDER BY created_at, id")
    return [_load("attribute", row, _attribute) for row in rows]


def count_attribute_values(q: Reader) -> dict[AttributeId, int]:
    """How many documents hold a value of each attribute (attributes without values are absent)."""
    rows = _reader(q).query("SELECT attribute_id, count(*) FROM document_attribute_value GROUP BY attribute_id")
    return {AttributeId(row[0]): int(row[1]) for row in rows}


def list_document_attribute_values(q: Reader, document_id: DocumentId) -> list[DocumentAttributeValue]:
    """The values stored for one document, ordered by attribute id."""
    rows = _reader(q).query(
        f"SELECT {_VALUE_COLUMNS} FROM document_attribute_value WHERE document_id = ? ORDER BY attribute_id",
        (document_id,),
    )
    return [_load("document_attribute_value", row, _attribute_value) for row in rows]


def list_attribute_values(
    q: Reader, attribute_ids: Sequence[AttributeId], *, chunk: int | None = None
) -> list[DocumentAttributeValue]:
    """Every stored value of the listed attributes (each row once), ordered by attribute id then document id (A7.6).

    A read-only batch for the document filter: ids are read in chunks as in ``list_codings_for_codes`` and the merged
    rows are ordered afterwards, so the result is the same however the ids are split. Each row is validated while it
    loads (the canonical value of its type); an unknown attribute contributes nothing."""
    found: list[DocumentAttributeValue] = []
    for ids in _chunked(attribute_ids, chunk):
        rows = _reader(q).query(
            f"SELECT {_VALUE_COLUMNS} FROM document_attribute_value WHERE attribute_id IN ({_placeholders(len(ids))})",
            tuple(ids),
        )
        found.extend(_load("document_attribute_value", row, _attribute_value) for row in rows)
    found.sort(key=lambda value: (value.attribute_id, value.document_id))
    return found


@dataclass(frozen=True, slots=True)
class AttributeValueCount:
    """One distinct stored value of an attribute and how many documents hold it."""

    attribute_id: AttributeId
    value_type: str
    value: str
    count: int


def list_attribute_value_counts(q: Reader) -> list[AttributeValueCount]:
    """The distinct stored values of every attribute with their document counts, ordered by attribute id then value
    (exact UTF-8 byte order, which is code-point order; NFC and NFD spellings are different values) (A7.6).

    Read-only. Each distinct value is validated as the canonical text of its type, so a damaged row fails closed
    (``INVALID_STORED_RECORD``, ids only) instead of being offered as a choice."""
    rows = _reader(q).query(
        "SELECT attribute_id, value_type, value, count(*) FROM document_attribute_value"
        " GROUP BY attribute_id, value_type, value ORDER BY attribute_id, value"
    )
    counts: list[AttributeValueCount] = []
    for row in rows:
        try:
            check_canonical(row[1], row[2])
            if type(row[3]) is not int or row[3] < 1:
                raise ValueError("count")
        except ValidationError as exc:
            raise IntegrityError(
                ErrorCode.INVALID_STORED_RECORD,
                entity_ids=_ids(row[0]),
                detail={"entity": "document_attribute_value", **{k: v for k, v in exc.detail.items() if k == "reason"}},
            ) from None
        except TypeError, ValueError:
            raise IntegrityError(
                ErrorCode.INVALID_STORED_RECORD,
                entity_ids=_ids(row[0]),
                detail={"entity": "document_attribute_value", "reason": "malformed"},
            ) from None
        counts.append(AttributeValueCount(AttributeId(row[0]), row[1], row[2], row[3]))
    return counts


def check_attribute_change(q: Reader, attribute: Attribute) -> Attribute:
    """Why ``attribute`` (a changed version of a stored definition) cannot be written, raised as a typed error; else
    the stored definition. Only the name and the description may differ: the id, the value type (immutable, also while
    no value exists) and the creation metadata must equal the stored ones; the name must stay unique by exact code
    points (this attribute excluded)."""
    q = _reader(q)
    attribute = _checked(attribute, Attribute)
    stored = get_attribute(q, attribute.id)
    if stored is None:
        raise ValidationError(
            ErrorCode.REFERENCE_NOT_FOUND, entity_ids=_ids(attribute.id), detail={"entity": "attribute"}
        )
    for field in ("value_type", "created_at", "created_by"):
        if getattr(stored, field) != getattr(attribute, field):
            raise ValidationError(
                ErrorCode.CONSTRAINT_VIOLATION,
                entity_ids=_ids(attribute.id),
                detail={"field": field, "reason": "immutable"},
            )
    if q.query("SELECT 1 FROM attribute WHERE name = ? AND id <> ?", (attribute.name, attribute.id)):
        raise ValidationError(ErrorCode.DUPLICATE_NAME, entity_ids=_ids(attribute.id), detail={"entity": "attribute"})
    _require_authors(q, attribute.modified_by)
    return stored


def update_attribute(tx: WriteTransaction, attribute: Attribute, *, expected_modified_at: Timestamp) -> None:
    """Write an attribute's new name and description with its new modification time and author. The type never
    changes. ``expected_modified_at`` is the caller's view: if the stored definition changed since,
    ``REFERENCE_NOT_FOUND`` (``reason=changed``) and nothing is written. Values are not involved."""
    tx = _writer(tx)
    stored = check_attribute_change(tx, attribute)
    if stored.modified_at != expected_modified_at:
        raise ValidationError(
            ErrorCode.REFERENCE_NOT_FOUND,
            entity_ids=_ids(attribute.id),
            detail={"entity": "attribute", "reason": "changed"},
        )
    changed = tx.execute(
        "UPDATE attribute SET name = ?, description = ?, modified_at = ?, modified_by = ?"
        " WHERE id = ? AND modified_at = ?",
        (
            attribute.name,
            attribute.description,
            attribute.modified_at,
            attribute.modified_by,
            attribute.id,
            expected_modified_at,
        ),
    )
    if changed != 1:  # pragma: no cover - the row was checked just above, in the same transaction
        raise InternalError(ErrorCode.INTERNAL, detail={"reason": "attribute_not_changed"})


def delete_attribute(
    tx: WriteTransaction, attribute_id: AttributeId, *, expected_modified_at: Timestamp, expected_values: int
) -> int:
    """Delete one attribute definition and, through the foreign key's CASCADE, exactly its values; returns how many.

    The caller's view is checked inside this transaction: the definition must still have ``expected_modified_at`` and
    exactly ``expected_values`` values, otherwise ``REFERENCE_NOT_FOUND`` (``reason=changed``) and nothing is deleted.
    No document, revision, quotation, coding, group or other attribute's value is touched; that every value of the
    attribute is gone and no other value changed is verified before the function returns.
    """
    tx = _writer(tx)
    stored = get_attribute(tx, attribute_id)
    values = count_attribute_values(tx).get(attribute_id, 0) if stored is not None else 0
    if stored is None or stored.modified_at != expected_modified_at or values != expected_values:
        raise ValidationError(
            ErrorCode.REFERENCE_NOT_FOUND,
            entity_ids=_ids(attribute_id),
            detail={"entity": "attribute", "reason": "changed"},
        )
    others = tx.query("SELECT count(*) FROM document_attribute_value WHERE attribute_id <> ?", (attribute_id,))[0][0]
    if tx.execute("DELETE FROM attribute WHERE id = ?", (attribute_id,)) != 1:  # pragma: no cover - read just above
        raise InternalError(ErrorCode.INTERNAL, detail={"reason": "attribute_not_deleted"})
    left = tx.query("SELECT count(*) FROM document_attribute_value WHERE attribute_id = ?", (attribute_id,))[0][0]
    now = tx.query("SELECT count(*) FROM document_attribute_value WHERE attribute_id <> ?", (attribute_id,))[0][0]
    if left != 0 or now != others:  # pragma: no cover - the foreign key cascades exactly the attribute's rows
        raise InternalError(ErrorCode.INTERNAL, detail={"reason": "value_cascade"})
    return values


def plan_document_value_changes(
    q: Reader,
    document_id: DocumentId,
    *,
    expected: Mapping[AttributeId, str],
    changes: Mapping[AttributeId, str | None],
) -> ValuePlan:
    """Check a batch of value changes for one document against the stored state and say what it would do. Read-only.

    Every reference and value is checked before anything is classified, so a batch is accepted whole or refused whole:
    the document must exist (``REFERENCE_NOT_FOUND``, ``entity=document``); the document's stored values must equal
    ``expected`` exactly (otherwise ``REFERENCE_NOT_FOUND``, ``reason=values_changed``); every changed attribute must
    exist (``entity=attribute``, with its id) and every new value must be the canonical text of the attribute's stored
    type (the ``domain.attribute_values`` error, with the attribute's id). ``None`` clears a value. Setting a value to
    what is stored, or clearing an absent value, changes nothing and is not part of the plan.
    """
    q = _reader(q)
    _require(q, "document", document_id)
    stored = {v.attribute_id: v.value for v in list_document_attribute_values(q, document_id)}
    if stored != dict(expected):
        raise ValidationError(
            ErrorCode.REFERENCE_NOT_FOUND,
            entity_ids=_ids(document_id),
            detail={"entity": "document_attribute_value", "reason": "values_changed"},
        )
    added: list[AttributeId] = []
    replaced: list[AttributeId] = []
    cleared: list[AttributeId] = []
    for attribute_id in sorted(changes):
        attribute = get_attribute(q, attribute_id)
        if attribute is None:
            raise ValidationError(
                ErrorCode.REFERENCE_NOT_FOUND, entity_ids=_ids(attribute_id), detail={"entity": "attribute"}
            )
        value = changes[attribute_id]
        if value is not None:
            try:
                check_canonical(attribute.value_type, value)
            except ValidationError as exc:
                raise ValidationError(exc.code, entity_ids=_ids(attribute_id), detail=dict(exc.detail)) from None
        current = stored.get(attribute_id)
        if value is None:
            if current is not None:
                cleared.append(attribute_id)
        elif current is None:
            added.append(attribute_id)
        elif current != value:
            replaced.append(attribute_id)
    return ValuePlan(tuple(added), tuple(replaced), tuple(cleared))


def replace_document_attribute_values(
    tx: WriteTransaction,
    document_id: DocumentId,
    *,
    expected: Mapping[AttributeId, str],
    changes: Mapping[AttributeId, str | None],
    now: Timestamp,
    author: AuthorId,
) -> ValuePlan:
    """Apply a batch of value changes to one document, all or nothing inside the caller's transaction.

    The batch is checked first by ``plan_document_value_changes`` (stale view, unknown references, non-canonical
    values: nothing is written). A new value is inserted with its creation and modification metadata; a replaced value
    keeps its creation metadata and gets the new value, time and author; a cleared value's row is deleted. Only rows
    of this document and the listed attributes are touched. The document's stored values are read back and must equal
    the expected result.
    """
    tx = _writer(tx)
    plan = plan_document_value_changes(tx, document_id, expected=expected, changes=changes)
    _require_authors(tx, author)
    parse_timestamp(now, field="modified_at")
    for attribute_id in plan.cleared:
        tx.execute(
            "DELETE FROM document_attribute_value WHERE document_id = ? AND attribute_id = ?",
            (document_id, attribute_id),
        )
    for attribute_id in plan.replaced:
        tx.execute(
            "UPDATE document_attribute_value SET value = ?, modified_at = ?, modified_by = ?"
            " WHERE document_id = ? AND attribute_id = ?",
            (changes[attribute_id], now, author, document_id, attribute_id),
        )
    for attribute_id in plan.added:
        attribute = get_attribute(tx, attribute_id)
        if attribute is None:  # pragma: no cover - checked by the plan, in this transaction
            raise InternalError(ErrorCode.INTERNAL, detail={"reason": "attribute_vanished"})
        tx.execute(
            f"INSERT INTO document_attribute_value ({_VALUE_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (document_id, attribute_id, attribute.value_type, changes[attribute_id], now, author, now, author),
        )
    final = dict(expected)
    for attribute_id, value in changes.items():
        if value is None:
            final.pop(attribute_id, None)
        else:
            final[attribute_id] = value
    if {v.attribute_id: v.value for v in list_document_attribute_values(tx, document_id)} != final:
        raise InternalError(ErrorCode.INTERNAL, detail={"reason": "values_not_replaced"})  # pragma: no cover
    return plan


# --- analytic memos and their links (schema v3; Stage A8.2) ---------------------------------------------------------
# A memo has a non-empty title (no uniqueness constraint, DATA_MODEL §2.3 / ADR-006) and an optional body, both stored
# verbatim. A memo link joins one memo to exactly one document, quotation or code; deleting a memo cascades only to its
# links (verified here), never touching any document, quotation or code. Linking or unlinking never changes the memo's
# own row.


@dataclass(frozen=True, slots=True)
class MemoLinkCounts:
    """Link counts of one memo by target kind, read in a single aggregate SQL statement."""

    documents: int
    quotations: int
    codes: int

    @property
    def total(self) -> int:
        return self.documents + self.quotations + self.codes


def _memo_link_sort_key(link: MemoLink) -> tuple[str, int, str, str]:
    return (link.memo_id, _TARGET_KIND_ORDER[link.target_kind], link.target_id, link.created_at)


def _check_target_kind(target_kind: MemoTargetKind) -> MemoTargetKind:
    if target_kind not in _MEMO_LINK_EXISTS_SQL:
        raise ValidationError(ErrorCode.CONSTRAINT_VIOLATION, detail={"field": "target_kind", "reason": "unknown"})
    return target_kind


def insert_memo(tx: WriteTransaction, memo: Memo) -> None:
    """Add a memo. Titles are not unique (ADR-006); title/body policy belongs to the application commands."""
    tx = _writer(tx)
    memo = _checked(memo, Memo)
    _require_absent(tx, "memo", memo.id)
    _require_authors(tx, memo.created_by, memo.modified_by)
    tx.execute(
        f"INSERT INTO memo ({_MEMO_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (memo.id, memo.title, memo.body, memo.created_at, memo.created_by, memo.modified_at, memo.modified_by),
    )


def get_memo(q: Reader, memo_id: MemoId) -> Memo | None:
    rows = _reader(q).query(f"SELECT {_MEMO_COLUMNS} FROM memo WHERE id = ?", (memo_id,))
    return _one(rows, "memo", _memo)


def list_memos(q: Reader) -> list[Memo]:
    """All memos in creation order, then id (the UI sorts with locale collation)."""
    rows = _reader(q).query(f"SELECT {_MEMO_COLUMNS} FROM memo ORDER BY created_at, id")
    return [_load("memo", row, _memo) for row in rows]


def check_memo_change(q: Reader, memo: Memo) -> Memo:
    """Why ``memo`` (a changed version of a stored memo) cannot be written, raised as a typed error; else the stored
    memo. Only title, body, modified_at and modified_by may differ: id, created_at and created_by are immutable."""
    q = _reader(q)
    memo = _checked(memo, Memo)
    stored = get_memo(q, memo.id)
    if stored is None:
        raise ValidationError(
            ErrorCode.REFERENCE_NOT_FOUND, entity_ids=_ids(memo.id), detail={"entity": "memo", "reason": "changed"}
        )
    for field in ("created_at", "created_by"):
        if getattr(stored, field) != getattr(memo, field):
            raise ValidationError(
                ErrorCode.CONSTRAINT_VIOLATION,
                entity_ids=_ids(memo.id),
                detail={"field": field, "reason": "immutable"},
            )
    _require_authors(q, memo.modified_by)
    return stored


def update_memo(tx: WriteTransaction, memo: Memo, *, expected_modified_at: str) -> None:
    """Write a memo's new title and body with its new modification metadata.

    Re-checks ``expected_modified_at`` inside the write transaction; raises ``REFERENCE_NOT_FOUND`` (``entity=memo``,
    ``reason=changed``) if the memo is missing or changed since. Memo links are not touched.
    """
    tx = _writer(tx)
    stored = check_memo_change(tx, memo)
    if stored.modified_at != expected_modified_at:
        raise ValidationError(
            ErrorCode.REFERENCE_NOT_FOUND, entity_ids=_ids(memo.id), detail={"entity": "memo", "reason": "changed"}
        )
    changed = tx.execute(
        "UPDATE memo SET title = ?, body = ?, modified_at = ?, modified_by = ? WHERE id = ? AND modified_at = ?",
        (memo.title, memo.body, memo.modified_at, memo.modified_by, memo.id, expected_modified_at),
    )
    if changed != 1:  # pragma: no cover - the row was checked just above, in the same transaction
        raise InternalError(ErrorCode.INTERNAL, detail={"reason": "memo_not_changed"})


def delete_memo(tx: WriteTransaction, memo_id: MemoId, *, expected_modified_at: str, expected_links: int) -> int:
    """Delete one memo and, through ``ON DELETE CASCADE``, exactly its ``memo_link`` rows; returns how many went.

    Re-checks ``expected_modified_at`` and ``expected_links`` inside the write transaction; raises
    ``REFERENCE_NOT_FOUND`` (``entity=memo``, ``reason=changed``) if missing or changed. No document, quotation, code
    or other memo is touched, and exact cascade counts are verified before returning.
    """
    tx = _writer(tx)
    stored = get_memo(tx, memo_id)
    links = int(tx.query("SELECT count(*) FROM memo_link WHERE memo_id = ?", (memo_id,))[0][0]) if stored else 0
    if (
        stored is None
        or stored.modified_at != expected_modified_at
        or type(expected_links) is not int
        or links != expected_links
    ):
        raise ValidationError(
            ErrorCode.REFERENCE_NOT_FOUND, entity_ids=_ids(memo_id), detail={"entity": "memo", "reason": "changed"}
        )
    others = int(tx.query("SELECT count(*) FROM memo_link WHERE memo_id <> ?", (memo_id,))[0][0])
    if tx.execute("DELETE FROM memo WHERE id = ?", (memo_id,)) != 1:  # pragma: no cover - read just above
        raise InternalError(ErrorCode.INTERNAL, detail={"reason": "memo_not_deleted"})
    left = int(tx.query("SELECT count(*) FROM memo_link WHERE memo_id = ?", (memo_id,))[0][0])
    now = int(tx.query("SELECT count(*) FROM memo_link WHERE memo_id <> ?", (memo_id,))[0][0])
    if left != 0 or now != others:  # pragma: no cover - the foreign key cascades exactly the memo's links
        raise InternalError(ErrorCode.INTERNAL, detail={"reason": "memo_link_cascade"})
    return links


def insert_memo_link(tx: WriteTransaction, link: MemoLink) -> None:
    """Link one memo to one existing document, quotation or code. Duplicate links raise ``DUPLICATE_ENTITY``."""
    tx = _writer(tx)
    link = _checked(link, MemoLink)
    _require(tx, "memo", link.memo_id, entity="memo")
    _require(tx, link.target_kind, link.target_id, entity=link.target_kind)
    _require_authors(tx, link.created_by)
    if tx.query(_MEMO_LINK_EXISTS_SQL[link.target_kind], (link.memo_id, link.target_id)):
        raise ValidationError(
            ErrorCode.DUPLICATE_ENTITY, entity_ids=_ids(link.memo_id, link.target_id), detail={"entity": "memo_link"}
        )
    try:
        tx.execute(
            f"INSERT INTO memo_link ({_MEMO_LINK_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?)",
            (link.memo_id, link.document_id, link.quotation_id, link.code_id, link.created_at, link.created_by),
        )
    except ValidationError as exc:  # pragma: no cover - pre-checked above; schema index is defense-in-depth
        if exc.code is ErrorCode.CONSTRAINT_VIOLATION and exc.detail.get("sqlite") == "SQLITE_CONSTRAINT_UNIQUE":
            raise ValidationError(
                ErrorCode.DUPLICATE_ENTITY,
                entity_ids=_ids(link.memo_id, link.target_id),
                detail={"entity": "memo_link"},
            ) from None
        raise


def delete_memo_link(tx: WriteTransaction, memo_id: MemoId, target_kind: MemoTargetKind, target_id: str) -> None:
    """Remove only the single ``memo_link`` row joining ``memo_id`` to ``(target_kind, target_id)``.

    Both the memo and the target entity remain untouched. Raises ``REFERENCE_NOT_FOUND`` with ``entity=memo`` if the
    memo does not exist, or ``entity=memo_link`` if the link does not exist.
    """
    tx = _writer(tx)
    kind = _check_target_kind(target_kind)
    _require_canonical_id(memo_id, field="memo_id")
    _require_canonical_id(target_id, field=f"{kind}_id")
    _require(tx, "memo", memo_id, entity="memo")
    if not tx.query(_MEMO_LINK_EXISTS_SQL[kind], (memo_id, target_id)):
        raise ValidationError(
            ErrorCode.REFERENCE_NOT_FOUND, entity_ids=_ids(memo_id, target_id), detail={"entity": "memo_link"}
        )
    deleted = tx.execute(_MEMO_LINK_DELETE_SQL[kind], (memo_id, target_id))
    if deleted != 1:  # pragma: no cover - the row was checked just above, in the same transaction
        raise InternalError(ErrorCode.INTERNAL, detail={"reason": "memo_link_not_deleted"})


def memo_link_exists(q: Reader, memo_id: MemoId, target_kind: MemoTargetKind, target_id: str) -> bool:
    """Whether ``memo_id`` is currently linked to ``(target_kind, target_id)``."""
    kind = _check_target_kind(target_kind)
    return bool(_reader(q).query(_MEMO_LINK_EXISTS_SQL[kind], (memo_id, target_id)))


def list_links_for_memo(q: Reader, memo_id: MemoId) -> list[MemoLink]:
    """Every link of one memo (uses index ``memo_link_by_memo``), deterministically ordered."""
    rows = _reader(q).query(f"SELECT {_MEMO_LINK_COLUMNS} FROM memo_link WHERE memo_id = ?", (memo_id,))
    links = [_load("memo_link", row, _memo_link) for row in rows]
    links.sort(key=_memo_link_sort_key)
    return links


def list_links_for_memos(q: Reader, memo_ids: Sequence[MemoId], *, chunk: int | None = None) -> list[MemoLink]:
    """Every link of the listed memos, read in chunks of at most ``QUERY_CHUNK`` ids and ordered afterwards."""
    found: list[MemoLink] = []
    for ids in _chunked(memo_ids, chunk):
        rows = _reader(q).query(
            f"SELECT {_MEMO_LINK_COLUMNS} FROM memo_link WHERE memo_id IN ({_placeholders(len(ids))})", tuple(ids)
        )
        found.extend(_load("memo_link", row, _memo_link) for row in rows)
    found.sort(key=_memo_link_sort_key)
    return found


def list_memos_for_target(q: Reader, target_kind: MemoTargetKind, target_id: str) -> list[Memo]:
    """All memos linked to one document, quotation or code, ordered by creation time then id."""
    kind = _check_target_kind(target_kind)
    rows = _reader(q).query(_MEMOS_FOR_TARGET_SQL[kind], (target_id,))
    return [_load("memo", row, _memo) for row in rows]


def list_memos_for_document(q: Reader, document_id: DocumentId) -> list[Memo]:
    """All memos linked to ``document_id`` (uses ``memo_link_by_document``), ordered by creation time then id."""
    return list_memos_for_target(q, "document", document_id)


def list_memos_for_quotation(q: Reader, quotation_id: QuotationId) -> list[Memo]:
    """All memos linked to ``quotation_id`` (uses ``memo_link_by_quotation``), ordered by creation time then id."""
    return list_memos_for_target(q, "quotation", quotation_id)


def list_memos_for_code(q: Reader, code_id: CodeId) -> list[Memo]:
    """All memos linked to ``code_id`` (uses ``memo_link_by_code``), ordered by creation time then id."""
    return list_memos_for_target(q, "code", code_id)


def count_memo_links_by_memo(q: Reader) -> dict[MemoId, MemoLinkCounts]:
    """Per-memo link counts split by target kind, computed in a single SQL query (memos with 0 links are absent)."""
    rows = _reader(q).query(
        "SELECT memo_id,"
        " SUM(CASE WHEN document_id IS NOT NULL THEN 1 ELSE 0 END),"
        " SUM(CASE WHEN quotation_id IS NOT NULL THEN 1 ELSE 0 END),"
        " SUM(CASE WHEN code_id IS NOT NULL THEN 1 ELSE 0 END)"
        " FROM memo_link GROUP BY memo_id"
    )
    counts: dict[MemoId, MemoLinkCounts] = {}
    for row in rows:
        memo_id, docs, quos, codes = row
        if (
            type(memo_id) is not str
            or _ids(memo_id) != (memo_id,)
            or any(type(v) is not int or v < 0 for v in (docs, quos, codes))
        ):
            raise IntegrityError(
                ErrorCode.INVALID_STORED_RECORD,
                entity_ids=_ids(memo_id),
                detail={"entity": "memo_link", "reason": "malformed"},
            )
        counts[MemoId(memo_id)] = MemoLinkCounts(docs, quos, codes)
    return counts
