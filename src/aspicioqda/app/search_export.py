"""Read-only export snapshot of full-corpus KWIC search results (Milestone A12 / A12.1; D2).

``search_export_snapshot(session, shown)`` executes ``search_documents_in`` inside **one** read transaction
(``store.read()`` under ``PRAGMA query_only``), retrieving up to ``MAX_SEARCH_EXPORT_HITS = 50_000`` matching hits
and checking that the current corpus/scope still matches ``shown`` (``total_hits``, ``documents_searched``,
``documents_total``, ``documents_with_hits``, and ``document_counts`` with exact document ids, names, order, and
per-document hit counts). If the committed state changed since ``shown`` was displayed, it refuses with
``ValidationError(CONSTRAINT_VIOLATION, field=search_export, reason=search_changed)`` and writes nothing.

Errors are strictly content-free (PRIVACY_SECURITY P3). Qt-free, zero direct SQLite or regex imports.
"""

from dataclasses import dataclass
from typing import Final

from aspicioqda.app.retrieval_export import ExportCondition, ExportFilter, ExportRef
from aspicioqda.app.search import DocumentHitCount, SearchHit, SearchResults, search_documents_in
from aspicioqda.app.session import ProjectSession, session_search_cache, session_store
from aspicioqda.domain.errors import ErrorCode, ValidationError
from aspicioqda.domain.ids import ProjectId
from aspicioqda.domain.retrieval_filter import RetrievalFilter
from aspicioqda.domain.search import SearchQuery
from aspicioqda.storage import repo

MAX_SEARCH_EXPORT_HITS: Final = 50_000


@dataclass(frozen=True, slots=True)
class ShownSearch:
    """What the Search & KWIC panel displayed: query, scope filter, corpus/scope counts, and per-document hits."""

    query: SearchQuery
    criteria: RetrievalFilter
    total_hits: int
    documents_searched: int
    documents_total: int
    documents_with_hits: int
    document_counts: tuple[DocumentHitCount, ...]

    @property
    def is_empty(self) -> bool:
        return self.total_hits == 0


def shown_search(results: SearchResults) -> ShownSearch:
    """Build a ``ShownSearch`` descriptor from a displayed ``SearchResults`` without extra queries."""
    if type(results) is not SearchResults:
        raise ValidationError(
            ErrorCode.CONSTRAINT_VIOLATION, detail={"field": "search_export", "reason": "results_type"}
        )
    return ShownSearch(
        query=results.query,
        criteria=results.criteria,
        total_hits=results.total_hits,
        documents_searched=results.documents_searched,
        documents_total=results.documents_total,
        documents_with_hits=results.documents_with_hits,
        document_counts=results.document_counts,
    )


@dataclass(frozen=True, slots=True)
class SearchExport:
    """One consistent snapshot of KWIC search results ready for XLSX, CSV, or Markdown rendering."""

    project_id: ProjectId
    project_name: str
    project_description: str
    query: SearchQuery
    filter: ExportFilter
    hits: tuple[SearchHit, ...]
    total_hits: int
    exported_hits: int
    truncated: bool
    documents_searched: int
    documents_total: int
    documents_with_hits: int
    document_counts: tuple[DocumentHitCount, ...]


def _check_shown(shown: object) -> ShownSearch:
    if type(shown) is not ShownSearch:
        raise ValidationError(ErrorCode.CONSTRAINT_VIOLATION, detail={"field": "search_export", "reason": "shown_type"})
    if type(shown.query) is not SearchQuery:
        raise ValidationError(ErrorCode.CONSTRAINT_VIOLATION, detail={"field": "query", "reason": "query_type"})
    if type(shown.criteria) is not RetrievalFilter:
        raise ValidationError(
            ErrorCode.CONSTRAINT_VIOLATION, detail={"field": "retrieval_filter", "reason": "criteria_type"}
        )
    for field_name, value in (
        ("total_hits", shown.total_hits),
        ("documents_searched", shown.documents_searched),
        ("documents_total", shown.documents_total),
        ("documents_with_hits", shown.documents_with_hits),
    ):
        if type(value) is not int or value < 0:
            raise ValidationError(
                ErrorCode.CONSTRAINT_VIOLATION, detail={"field": "search_export", "reason": f"{field_name}_invalid"}
            )
    if type(shown.document_counts) is not tuple or any(
        type(item) is not DocumentHitCount for item in shown.document_counts
    ):
        raise ValidationError(
            ErrorCode.CONSTRAINT_VIOLATION, detail={"field": "search_export", "reason": "document_counts_invalid"}
        )
    return shown


def _build_export_filter(read: repo.Reader, criteria: RetrievalFilter) -> ExportFilter:
    if criteria.is_empty:
        return ExportFilter((), (), ())
    document_names = {d.id: d.name for d in repo.list_documents(read)}
    group_names = {g.id: g.name for g in repo.list_document_groups(read)}
    attributes = {a.id: a for a in repo.list_attributes(read)}
    docs = tuple(
        sorted((ExportRef(d, document_names[d]) for d in criteria.document_ids), key=lambda r: (r.name, r.ref_id))
    )
    groups = tuple(
        sorted(
            (ExportRef(g, group_names[g]) for g in criteria.documents.group_ids),
            key=lambda r: (r.name, r.ref_id),
        )
    )
    conditions: list[ExportCondition] = []
    for cond in criteria.documents.conditions:
        attr = attributes[cond.attribute_id]
        conditions.append(
            ExportCondition(
                ExportRef(attr.id, attr.name),
                attr.value_type,
                tuple(sorted(cond.values)),
                cond.include_missing,
            )
        )
    conditions.sort(key=lambda c: (c.attribute.name, c.attribute.ref_id))
    return ExportFilter(docs, groups, tuple(conditions))


def search_export_snapshot(session: ProjectSession, shown: ShownSearch) -> SearchExport:
    """Re-execute ``shown`` inside one read transaction up to ``MAX_SEARCH_EXPORT_HITS`` and verify staleness."""
    checked = _check_shown(shown)
    store, _author = session_store(session)
    cache = session_search_cache(session)
    with store.read() as read:
        fresh = search_documents_in(
            read,
            cache,
            checked.query,
            criteria=checked.criteria,
            limit=MAX_SEARCH_EXPORT_HITS,
            offset=0,
            max_limit=MAX_SEARCH_EXPORT_HITS,
        )
        if (
            fresh.total_hits != checked.total_hits
            or fresh.documents_searched != checked.documents_searched
            or fresh.documents_total != checked.documents_total
            or fresh.documents_with_hits != checked.documents_with_hits
            or fresh.document_counts != checked.document_counts
        ):
            raise ValidationError(
                ErrorCode.CONSTRAINT_VIOLATION,
                detail={"field": "search_export", "reason": "search_changed"},
            )
        project = repo.get_project_info(read)
        export_filter = _build_export_filter(read, checked.criteria)

    exported_hits = len(fresh.hits)
    return SearchExport(
        project_id=project.id,
        project_name=project.name,
        project_description=project.description,
        query=fresh.query,
        filter=export_filter,
        hits=fresh.hits,
        total_hits=fresh.total_hits,
        exported_hits=exported_hits,
        truncated=exported_hits < fresh.total_hits,
        documents_searched=fresh.documents_searched,
        documents_total=fresh.documents_total,
        documents_with_hits=fresh.documents_with_hits,
        document_counts=fresh.document_counts,
    )
