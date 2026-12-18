"""Full-corpus text search and KWIC application query (Stage A10.2; MVP A10).

``search_documents(session, query, *, criteria=EMPTY_RETRIEVAL_FILTER, limit=DEFAULT_SEARCH_LIMIT, offset=0)`` is a
read-only application query executing inside a single ``ProjectStore.read()`` snapshot (``PRAGMA query_only``),
returning immutable DTOs and content-free typed errors (PRIVACY_SECURITY P3).

Key invariants:

- **Current revisions only (ADR-005):** searches each scoped document's current revision (view ``current_revision``);
  historical revisions and ``original_bytes`` are never read or searched.
- **Exact RetrievalFilter semantics (A7.6 / A9.1):** selected ``document_ids`` (OR) intersected with
  ``matching_document_ids(read, criteria.documents)`` (groups OR, attributes AND, values OR, "Sin valor" = absent row)
  inside the same read transaction, preserving document listing order (``created_at, id``).
- **Session-owned bounded LRU cache (ARCHITECTURE §7):** reuses cached ``FoldedRevisionView`` objects keyed by
  ``(revision_id, text_sha256, ignore_case, ignore_diacritics)`` after verifying metadata equality (including
  ``cp_length``); only cache misses fetch canonical ``text`` via ``repo.list_current_revision_texts`` (chunked at
  ``QUERY_CHUNK = 400``).
- **Lazy KWIC pagination:** scans every scoped document in order, counting exact ``total_hits`` and per-document
  ``document_counts`` while calling ``search_revision(..., skip=remaining_skip, take=remaining_take)`` so documents
  outside the requested page incur zero grapheme/KWIC extraction overhead.

100% Qt-free, zero direct SQLite or regex imports, and strictly content-free errors.
"""

from dataclasses import dataclass

from aspicioqda.app.document_filters import matching_document_ids
from aspicioqda.app.session import ProjectSession, SearchViewCache, session_search_cache, session_store
from aspicioqda.domain.errors import ErrorCode, IntegrityError, ValidationError
from aspicioqda.domain.ids import DocumentId
from aspicioqda.domain.offsets import CpRange
from aspicioqda.domain.records import Document
from aspicioqda.domain.retrieval_filter import EMPTY_RETRIEVAL_FILTER, RetrievalFilter
from aspicioqda.domain.search import DEFAULT_SEARCH_LIMIT, MAX_SEARCH_LIMIT, SearchQuery, check_search_page
from aspicioqda.storage import repo
from aspicioqda.storage.repo import Reader
from aspicioqda.text.context import ContextSide, SplitStatus
from aspicioqda.text.search import (
    FoldedRevisionView,
    TextSearchHit,
    build_search_view,
    fold_query_text,
    search_revision,
)


@dataclass(frozen=True, slots=True)
class SearchHit:
    """One full-corpus search match with its document context and bounded KWIC window."""

    document_id: DocumentId
    document_name: str
    revision_seq: int
    anchor: CpRange
    before: ContextSide
    matched_text: str
    after: ContextSide
    start_split: SplitStatus
    end_split: SplitStatus
    #: Issue #11: deterministic 1-based display numbers (document listing order, hit order within document).
    document_number: int = 0
    hit_number: int = 0


@dataclass(frozen=True, slots=True)
class DocumentHitCount:
    """Exact hit count for one document that matched the search query at least once."""

    document_id: DocumentId
    document_name: str
    hit_count: int


@dataclass(frozen=True, slots=True)
class SearchResults:
    """Immutable paginated result of ``search_documents`` from one read snapshot."""

    query: SearchQuery
    criteria: RetrievalFilter
    hits: tuple[SearchHit, ...]
    total_hits: int
    returned_hits: int
    offset: int
    limit: int
    truncated: bool
    documents_searched: int
    documents_total: int
    documents_with_hits: int
    document_counts: tuple[DocumentHitCount, ...]


def _document_numbers(documents: list[Document]) -> dict[DocumentId, int]:
    return {document.id: position for position, document in enumerate(documents, start=1)}


def _search_hit(
    document: Document, revision_seq: int, hit: TextSearchHit, document_number: int, hit_number: int
) -> SearchHit:
    return SearchHit(
        document_id=document.id,
        document_name=document.name,
        revision_seq=revision_seq,
        anchor=hit.anchor,
        before=hit.before,
        matched_text=hit.matched_text,
        after=hit.after,
        start_split=hit.start_split,
        end_split=hit.end_split,
        document_number=document_number,
        hit_number=hit_number,
    )


def _check_page_bounds(limit: int, offset: int, max_limit: int) -> None:
    if max_limit == MAX_SEARCH_LIMIT:
        check_search_page(limit, offset)
        return
    if type(limit) is not int:
        raise ValidationError(ErrorCode.CONSTRAINT_VIOLATION, detail={"field": "limit", "reason": "not_int"})
    if limit < 1 or limit > max_limit:
        raise ValidationError(ErrorCode.CONSTRAINT_VIOLATION, detail={"field": "limit", "reason": "out_of_range"})
    if type(offset) is not int:
        raise ValidationError(ErrorCode.CONSTRAINT_VIOLATION, detail={"field": "offset", "reason": "not_int"})
    if offset < 0:
        raise ValidationError(ErrorCode.CONSTRAINT_VIOLATION, detail={"field": "offset", "reason": "negative"})


def search_documents_in(
    read: Reader,
    cache: SearchViewCache,
    query: SearchQuery,
    *,
    criteria: RetrievalFilter = EMPTY_RETRIEVAL_FILTER,
    limit: int = DEFAULT_SEARCH_LIMIT,
    offset: int = 0,
    max_limit: int = MAX_SEARCH_LIMIT,
) -> SearchResults:
    """Search current revisions inside the caller's open read transaction (never opens or writes a transaction)."""
    if type(query) is not SearchQuery:
        raise ValidationError(ErrorCode.CONSTRAINT_VIOLATION, detail={"field": "query", "reason": "query_type"})
    if type(criteria) is not RetrievalFilter:
        raise ValidationError(
            ErrorCode.CONSTRAINT_VIOLATION, detail={"field": "retrieval_filter", "reason": "criteria_type"}
        )
    _check_page_bounds(limit, offset, max_limit)
    fold_query_text(query.text, ignore_case=query.ignore_case, ignore_diacritics=query.ignore_diacritics)

    all_docs = repo.list_documents(read)
    if criteria.document_ids:
        known_ids = {doc.id for doc in all_docs}
        for document_id in sorted(criteria.document_ids):
            if document_id not in known_ids:
                raise ValidationError(
                    ErrorCode.REFERENCE_NOT_FOUND,
                    entity_ids=(document_id,),
                    detail={"entity": "document", "reason": "unknown"},
                )
    found = matching_document_ids(read, criteria.documents)
    passing_ids = set(found.document_ids)
    if criteria.document_ids:
        passing_ids &= criteria.document_ids
    scoped_docs = [doc for doc in all_docs if doc.id in passing_ids]

    scoped_ids = [doc.id for doc in scoped_docs]
    metas = repo.list_current_revision_metas(read, scoped_ids) if scoped_ids else {}
    for doc in scoped_docs:
        if doc.id not in metas:
            raise IntegrityError(
                ErrorCode.INVALID_STORED_RECORD,
                entity_ids=(doc.id,),
                detail={"entity": "document", "reason": "missing_current_revision"},
            )

    views: dict[DocumentId, FoldedRevisionView] = {}
    miss_doc_ids: list[DocumentId] = []
    for doc in scoped_docs:
        meta = metas[doc.id]
        key = (meta.revision_id, meta.text_sha256, query.ignore_case, query.ignore_diacritics)
        cached = cache.get(key)
        if (
            cached is not None
            and cached.revision_id == meta.revision_id
            and cached.text_sha256 == meta.text_sha256
            and cached.cp_length == meta.cp_length
            and cached.ignore_case == query.ignore_case
            and cached.ignore_diacritics == query.ignore_diacritics
        ):
            views[doc.id] = cached
        else:
            miss_doc_ids.append(doc.id)

    text_rows = repo.list_current_revision_texts(read, miss_doc_ids) if miss_doc_ids else {}

    for doc_id in miss_doc_ids:
        meta = metas[doc_id]
        row = text_rows.get(doc_id)
        if row is None:
            raise IntegrityError(
                ErrorCode.INVALID_STORED_RECORD,
                entity_ids=(doc_id,),
                detail={"entity": "document", "reason": "missing_current_revision"},
            )
        if (
            row.revision_id != meta.revision_id
            or row.seq != meta.seq
            or row.text_sha256 != meta.text_sha256
            or row.cp_length != meta.cp_length
        ):
            raise IntegrityError(
                ErrorCode.INVALID_STORED_RECORD,
                entity_ids=(doc_id, meta.revision_id),
                detail={"entity": "source_revision", "reason": "meta_text_mismatch"},
            )
        view = build_search_view(
            row.text,
            row.revision_id,
            expected_sha256=row.text_sha256,
            ignore_case=query.ignore_case,
            ignore_diacritics=query.ignore_diacritics,
        )
        key = (meta.revision_id, meta.text_sha256, query.ignore_case, query.ignore_diacritics)
        cache.put(key, view)
        views[doc_id] = view

    remaining_skip = offset
    remaining_take = limit
    document_numbers = _document_numbers(all_docs)
    hits: list[SearchHit] = []
    document_counts: list[DocumentHitCount] = []
    total_hits = 0

    for doc in scoped_docs:
        meta = metas[doc.id]
        view = views[doc.id]
        page = search_revision(view, query, skip=remaining_skip, take=remaining_take)
        doc_total = page.total_hits
        total_hits += doc_total
        if doc_total > 0:
            document_counts.append(DocumentHitCount(doc.id, doc.name, doc_total))
        if page.hits:
            first_number = min(remaining_skip, doc_total) + 1
            for hit_offset, hit in enumerate(page.hits):
                number = document_numbers.get(doc.id, 0)
                hits.append(_search_hit(doc, meta.seq, hit, number, first_number + hit_offset))
            remaining_take -= len(page.hits)
        if remaining_skip > 0:
            remaining_skip = max(0, remaining_skip - doc_total)

    returned_hits = len(hits)
    return SearchResults(
        query=query,
        criteria=criteria,
        hits=tuple(hits),
        total_hits=total_hits,
        returned_hits=returned_hits,
        offset=offset,
        limit=limit,
        truncated=(offset + returned_hits) < total_hits,
        documents_searched=len(scoped_docs),
        documents_total=len(all_docs),
        documents_with_hits=len(document_counts),
        document_counts=tuple(document_counts),
    )


def search_documents(
    session: ProjectSession,
    query: SearchQuery,
    *,
    criteria: RetrievalFilter = EMPTY_RETRIEVAL_FILTER,
    limit: int = DEFAULT_SEARCH_LIMIT,
    offset: int = 0,
) -> SearchResults:
    """Search current revisions of scoped documents and return a paginated, immutable ``SearchResults``."""
    store, _author = session_store(session)
    cache = session_search_cache(session)
    if type(query) is not SearchQuery:
        raise ValidationError(ErrorCode.CONSTRAINT_VIOLATION, detail={"field": "query", "reason": "query_type"})
    if type(criteria) is not RetrievalFilter:
        raise ValidationError(
            ErrorCode.CONSTRAINT_VIOLATION, detail={"field": "retrieval_filter", "reason": "criteria_type"}
        )
    check_search_page(limit, offset)
    fold_query_text(query.text, ignore_case=query.ignore_case, ignore_diacritics=query.ignore_diacritics)

    with store.read() as read:
        return search_documents_in(read, cache, query, criteria=criteria, limit=limit, offset=offset)
