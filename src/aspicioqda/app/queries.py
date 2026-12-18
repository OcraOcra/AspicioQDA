"""Application queries: typed, read-only views with deterministic order (Stage 5.1).

Each query runs in one read transaction of the session's store (SQLite enforces read-only). Identifiers of documents,
revisions, quotations and codes are always included, so the UI never has to guess what a row refers to.
"""

from dataclasses import dataclass

from aspicioqda.app.hierarchy import preorder, validated_children
from aspicioqda.app.session import ProjectSession, session_store
from aspicioqda.domain.errors import ErrorCode, ValidationError
from aspicioqda.domain.ids import AuthorId, CodeId, CodingId, DocumentId, QuotationId, RevisionId
from aspicioqda.domain.offsets import CodePoint
from aspicioqda.domain.records import Code, Coding, EolStyle, Quotation, SourceFormat
from aspicioqda.storage import repo
from aspicioqda.storage.repo import Reader


@dataclass(frozen=True, slots=True)
class DocumentSummary:
    document_id: DocumentId
    name: str
    current_revision_id: RevisionId
    current_seq: int
    source_format: SourceFormat
    cp_length: int


@dataclass(frozen=True, slots=True)
class RevisionText:
    """The current revision's canonical text and the facts recorded at import (``nfc_stable`` is informational)."""

    document_id: DocumentId
    revision_id: RevisionId
    seq: int
    text: str
    text_sha256: str
    cp_length: int
    original_sha256: str
    had_bom: bool
    eol_style: EolStyle
    nfc_stable: bool


@dataclass(frozen=True, slots=True)
class CodingView:
    """One coding of a quotation: the relationship's own id and the code it applies (Stage 5.7)."""

    coding_id: CodingId
    code_id: CodeId
    code_name: str


@dataclass(frozen=True, slots=True)
class QuotationView:
    """A stored quotation exactly as anchored: its own revision, ``[start, end)`` in code points, its snapshot.

    ``codings`` (Stage 5.7) are read in the same read transaction, ordered as in the exports: code name (exact code
    points), code id, coding id. Empty for a quotation without codes.
    """

    quotation_id: QuotationId
    document_id: DocumentId
    revision_id: RevisionId
    revision_text_sha256: str
    start: CodePoint
    end: CodePoint
    text_snapshot: str
    comment: str
    created_by: AuthorId
    codings: tuple[CodingView, ...] = ()
    #: Stage A8.2: last-modified timestamp (the caller's view, checked by ``edit_quotation_comment``).
    modified_at: str = ""
    #: Issue #11: deterministic 1-based display numbers derived from existing order (never stored).
    document_number: int = 0
    quotation_number: int = 0


@dataclass(frozen=True, slots=True)
class AuthorView:
    """A recorded author: an id and a display name (a provenance label, not a verified identity)."""

    author_id: AuthorId
    display_name: str
    acting: bool


@dataclass(frozen=True, slots=True)
class CodeNode:
    """One code in pre-order: parents before children; siblings by name (code points), then id."""

    code_id: CodeId
    parent_id: CodeId | None
    name: str
    color: str | None
    is_codable: bool
    depth: int
    #: Stage 5.8: the stored description and last-modified time (the caller's view, checked by code edits).
    description: str = ""
    modified_at: str = ""


def _coding_views(read: Reader, codings: list[Coding]) -> dict[QuotationId, tuple[CodingView, ...]]:
    """The codings grouped by quotation, each group in export order (code name, code id, coding id)."""
    names: dict[CodeId, str] = {}
    grouped: dict[QuotationId, list[CodingView]] = {}
    for coding in codings:
        if coding.code_id not in names:
            code = repo.get_code(read, coding.code_id)
            if code is None:  # pragma: no cover - foreign keys make a coding without its code impossible
                raise ValidationError(ErrorCode.REFERENCE_NOT_FOUND, entity_ids=(coding.code_id,))
            names[coding.code_id] = code.name
        grouped.setdefault(coding.quotation_id, []).append(CodingView(coding.id, coding.code_id, names[coding.code_id]))
    return {
        quotation_id: tuple(sorted(views, key=lambda v: (v.code_name, v.code_id, v.coding_id)))
        for quotation_id, views in grouped.items()
    }


def _view(
    quotation: Quotation,
    codings: tuple[CodingView, ...] = (),
    *,
    document_number: int = 0,
    quotation_number: int = 0,
) -> QuotationView:
    anchor = quotation.anchor
    return QuotationView(
        quotation.id,
        quotation.document_id,
        anchor.revision_id,
        anchor.text_sha256,
        anchor.start,
        anchor.end,
        quotation.text_snapshot,
        quotation.comment,
        quotation.created_by,
        codings,
        quotation.modified_at,
        document_number,
        quotation_number,
    )


def display_numbering(read: Reader) -> tuple[dict[DocumentId, int], dict[QuotationId, int]]:
    """Deterministic 1-based display numbers: documents in listing order, quotations by position in their document.

    Derived on every read from existing ids and order; no schema column or stored counter is added.
    """
    documents = repo.list_documents(read)
    document_numbers = {document.id: position for position, document in enumerate(documents, start=1)}
    quotation_numbers: dict[QuotationId, int] = {}
    counts: dict[DocumentId, int] = {}
    for document_id, quotation_id in repo.list_quotation_order(read):
        number = counts.get(document_id, 0) + 1
        counts[document_id] = number
        quotation_numbers[quotation_id] = number
    return document_numbers, quotation_numbers


def list_documents(session: ProjectSession) -> tuple[DocumentSummary, ...]:
    """Every document with its current revision, in creation order (then id)."""
    store, _author = session_store(session)
    summaries: list[DocumentSummary] = []
    with store.read() as read:
        for document in repo.list_documents(read):
            revision = repo.get_current_revision(read, document.id)
            if revision is None:  # pragma: no cover - insert_document always stores revision 1 with the document
                raise ValidationError(ErrorCode.REFERENCE_NOT_FOUND, entity_ids=(document.id,))
            summaries.append(
                DocumentSummary(
                    document.id, document.name, revision.id, revision.seq, revision.source_format, revision.cp_length
                )
            )
    return tuple(summaries)


def current_revision_text(session: ProjectSession, document_id: DocumentId) -> RevisionText:
    """The document's current revision. ``REFERENCE_NOT_FOUND`` for an unknown document."""
    store, _author = session_store(session)
    with store.read() as read:
        revision = repo.get_current_revision(read, document_id)
    if revision is None:
        raise ValidationError(ErrorCode.REFERENCE_NOT_FOUND, entity_ids=(document_id,), detail={"entity": "document"})
    return RevisionText(
        revision.document_id,
        revision.id,
        revision.seq,
        revision.text,
        revision.text_sha256,
        revision.cp_length,
        revision.original_sha256,
        revision.had_bom,
        revision.eol_style,
        revision.nfc_stable,
    )


def quotations_by_document(session: ProjectSession, document_id: DocumentId) -> tuple[QuotationView, ...]:
    """The document's quotations by (start, end, id), including those anchored to an older revision, each with its
    codings (Stage 5.7; one read transaction)."""
    store, _author = session_store(session)
    with store.read() as read:
        documents = repo.list_documents(read)
        document_number = next(
            (position for position, document in enumerate(documents, start=1) if document.id == document_id), 0
        )
        quotations = repo.list_quotations(read, document_id)
        codings = _coding_views(read, repo.list_codings_for_document(read, document_id))
    return tuple(
        _view(q, codings.get(q.id, ()), document_number=document_number, quotation_number=index)
        for index, q in enumerate(quotations, start=1)
    )


def code_hierarchy(session: ProjectSession) -> tuple[CodeNode, ...]:
    """Every code in deterministic pre-order (parents first; siblings by exact code-point name, then id).

    Fail closed (Stage 6b.1): the whole stored hierarchy is validated first (``app.hierarchy``). A missing parent, a
    cycle or any code unreachable from the roots is an ``IntegrityError`` (``INVALID_STORED_RECORD``,
    ``reason=code_hierarchy``) and nothing is returned, so a partial tree is never presented as the complete one.
    Nothing is repaired or written.
    """
    store, _author = session_store(session)
    with store.read() as read:
        codes = repo.list_codes(read)
    return tuple(_node(code, depth) for code, depth in preorder(validated_children(codes)))


def coded_quotations(session: ProjectSession, code_id: CodeId) -> tuple[QuotationView, ...]:
    """The quotations coded with ``code_id`` (not its descendants), by document listing order, position and id, each
    with all of its codings (Stage 5.7; one read transaction)."""
    store, _author = session_store(session)
    with store.read() as read:
        quotations = repo.list_quotations_for_code(read, code_id)
        codings = _coding_views(read, [c for q in quotations for c in repo.list_codings(read, q.id)])
        document_numbers, quotation_numbers = display_numbering(read)
    return tuple(
        _view(
            q,
            codings.get(q.id, ()),
            document_number=document_numbers.get(q.document_id, 0),
            quotation_number=quotation_numbers.get(q.id, 0),
        )
        for q in quotations
    )


def codes_for_quotation(session: ProjectSession, quotation_id: QuotationId) -> tuple[CodeNode, ...]:
    """The codes applied to one quotation, by exact code-point name, then id (``depth`` is 0: a flat list)."""
    store, _author = session_store(session)
    with store.read() as read:
        if repo.get_quotation(read, quotation_id) is None:
            raise ValidationError(
                ErrorCode.REFERENCE_NOT_FOUND, entity_ids=(quotation_id,), detail={"entity": "quotation"}
            )
        codes = [repo.get_code(read, coding.code_id) for coding in repo.list_codings(read, quotation_id)]
    found = sorted((c for c in codes if c is not None), key=lambda c: (c.name, c.id))
    return tuple(_node(c, 0) for c in found)


def _node(code: Code, depth: int) -> CodeNode:
    return CodeNode(
        code.id, code.parent_id, code.name, code.color, code.is_codable, depth, code.description, code.modified_at
    )


def list_authors(session: ProjectSession) -> tuple[AuthorView, ...]:
    """Every recorded author by display name, then id, marking the session's acting author."""
    store, acting = session_store(session)
    with store.read() as read:
        authors = repo.list_authors(read)
    return tuple(AuthorView(a.id, a.display_name, a.id == acting) for a in authors)
