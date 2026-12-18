"""Read-only export snapshot of the retrieval shown in "Citas codificadas" (Stage A9.4).

``retrieval_export(session, shown)`` runs the **same retrieval** the panel asked for (the selected code, the subcode
toggle and the session filter, all carried by ``shown``) and reads everything the export needs **in the same read
transaction** (``retrieve_filtered_in``; the project uses the rollback journal, so no write can commit in between).
The result is one consistent committed state. Nothing is exported from the window's own lists.

**Staleness.** ``shown`` also carries the whole result the window displays (``ShownRetrieval.retrieval``, a
``CodeRetrieval``: the selected code, every quotation with its anchor, snapshot, comment and all its codings, every
matching coding with its code id and name, kind, depth and path, and the counts, plus the three or four counts of a
filtered panel). If the fresh retrieval differs from it in anything (equality of the frozen result, not only ids and
counts: a renamed or moved code or another coding on a displayed quotation also differs), the snapshot is refused with
``ValidationError(CONSTRAINT_VIOLATION, field=retrieval_export, reason=retrieval_changed)`` and nothing is read
further: a panel that no longer matches the project is never exported, and nothing is substituted for it. Errors of the
retrieval itself (an unknown code, a document, group or attribute that is gone, a damaged hierarchy) propagate
unchanged. A criteria object that is not a ``RetrievalFilter`` is refused before anything is read. An **empty filter**
is the unfiltered retrieval: ``retrieve_filtered`` with no criteria returns the quotations of ``retrieve_by_code``
(documented in ``app.retrieval``), so this one path serves both.

What is exported, nothing invented: the **matching codings only** (each marked direct or through a subcode, with its
depth and its path of code names below the selected code); never a quotation's other codings and never a quotation
outside the retrieval. Each quotation carries what the schema stores (document, revision id, sequence number and text
hash, ``[start, end)`` in code points, the stored ``text_snapshot``, comment, creation time and author). As in
``coding_export``, each quotation's snapshot is compared with its revision's canonical text at ``[start, end)`` and
the anchor's hash with the revision's: a difference is an ``IntegrityError`` and nothing is exported. The filter is
described by name (documents, groups, attributes and their selected values), as read in the same transaction.

Order (deterministic, the retrieval's own): documents as the quotations first appear (creation order, then id),
quotations by start, end and id; the matching codings by depth, code name (code points), code id and coding id.
"""

from dataclasses import dataclass

from aspicioqda.app.exports import ExportCoding, ExportDocument, ExportQuotation
from aspicioqda.app.retrieval import (
    CodeRetrieval,
    FilteredRetrieval,
    MatchKind,
    RetrievedQuotation,
    retrieve_filtered_in,
)
from aspicioqda.app.session import ProjectSession, session_store
from aspicioqda.domain.errors import ErrorCode, IntegrityError, ValidationError
from aspicioqda.domain.ids import (
    AttributeId,
    CodeId,
    DocumentGroupId,
    DocumentId,
    ProjectId,
    RevisionId,
)
from aspicioqda.domain.records import Attribute, SourceRevision
from aspicioqda.domain.retrieval_filter import RetrievalFilter
from aspicioqda.storage import repo


@dataclass(frozen=True, slots=True)
class ShownCounts:
    """The counts only a filtered panel shows (``FilteredRetrieval``)."""

    unfiltered_total_quotations: int
    documents_in_scope: int
    documents_total: int
    documents_with_results: int


@dataclass(frozen=True, slots=True)
class ShownRetrieval:
    """What the window displays, and the retrieval that produced it, exactly as returned (never recomputed).

    ``retrieval`` is the whole ``CodeRetrieval`` the panel was built from: the selected code (id, name, codability,
    descendant count), every quotation with its stored anchor, snapshot, comment and **all** its codings, and for every
    matching coding the code id and name, direct or subcode, depth and path of names, plus the counts. Comparing it for
    equality with a fresh retrieval therefore covers everything the panel's rows and counts are built from, not only
    the ids. ``counts`` is ``None`` for the unfiltered panel, which shows none of the filtered-only counts.
    """

    code_id: CodeId
    include_subcodes: bool
    criteria: RetrievalFilter
    retrieval: CodeRetrieval
    counts: ShownCounts | None

    @property
    def is_empty(self) -> bool:
        return not self.retrieval.quotations


def shown_retrieval(
    value: CodeRetrieval | FilteredRetrieval, criteria: RetrievalFilter, include_subcodes: bool
) -> ShownRetrieval:
    """The description of a retrieval result the window has just displayed (``criteria`` are the ones it asked for)."""
    if isinstance(value, FilteredRetrieval):
        counts = ShownCounts(
            value.unfiltered_total_quotations,
            value.documents_in_scope,
            value.documents_total,
            value.documents_with_results,
        )
        retrieval = value.retrieval
    else:
        counts, retrieval = None, value
    return ShownRetrieval(retrieval.code_id, include_subcodes, criteria, retrieval, counts)


@dataclass(frozen=True, slots=True)
class RetrievedExportCoding(ExportCoding):
    """A matching coding with how it matched: ``depth`` levels below the selected code (0: the code itself) and the
    code names from the selected code down to the code applied."""

    match: MatchKind
    depth: int
    path: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ExportRef:
    """A document, group or attribute the filter names: its stable id and its stored name."""

    ref_id: str
    name: str


@dataclass(frozen=True, slots=True)
class ExportCondition:
    """One attribute condition of the filter: the exact canonical values accepted and whether "no value" is too."""

    attribute: ExportRef
    value_type: str
    values: tuple[str, ...]
    include_missing: bool


@dataclass(frozen=True, slots=True)
class ExportFilter:
    """The session filter by name. Every list is ordered by exact name (code points), then id."""

    documents: tuple[ExportRef, ...]
    groups: tuple[ExportRef, ...]
    conditions: tuple[ExportCondition, ...]

    @property
    def is_empty(self) -> bool:
        return not (self.documents or self.groups or self.conditions)


@dataclass(frozen=True, slots=True)
class RetrievalExport:
    """One consistent snapshot of the retrieval that was displayed (see the module docstring)."""

    project_id: ProjectId
    project_name: str
    project_description: str
    code_id: CodeId
    code_name: str
    code_is_codable: bool
    include_subcodes: bool
    descendant_codes: int
    filter: ExportFilter
    total_quotations: int
    direct_quotations: int
    subcode_only_quotations: int
    matching_codings: int
    unfiltered_total_quotations: int
    documents_in_scope: int
    documents_total: int
    documents_with_results: int
    documents: tuple[ExportDocument, ...]  # only documents with retrieved quotations

    @property
    def quotation_count(self) -> int:
        return sum(len(d.quotations) for d in self.documents)

    @property
    def coding_count(self) -> int:
        return sum(len(q.codings) for d in self.documents for q in d.quotations)


def _changed() -> ValidationError:
    return ValidationError(
        ErrorCode.CONSTRAINT_VIOLATION, detail={"field": "retrieval_export", "reason": "retrieval_changed"}
    )


def _same_as_shown(fresh: FilteredRetrieval, shown: ShownRetrieval) -> bool:
    """Whether the fresh retrieval is, field for field, the one that was displayed (dataclass equality of the whole
    result: ids, order, anchors, snapshots, comments, every coding, matched code names, kinds, depths, paths and
    counts)."""
    if fresh.retrieval != shown.retrieval or fresh.retrieval.include_subcodes != shown.include_subcodes:
        return False
    if shown.counts is None:
        return True
    return (
        ShownCounts(
            fresh.unfiltered_total_quotations,
            fresh.documents_in_scope,
            fresh.documents_total,
            fresh.documents_with_results,
        )
        == shown.counts
    )


def _by_name(refs: list[ExportRef]) -> tuple[ExportRef, ...]:
    return tuple(sorted(refs, key=lambda ref: (ref.name, ref.ref_id)))


def _document_numbers(items: tuple[RetrievedQuotation, ...]) -> dict[DocumentId, int]:
    return {item.view.document_id: item.view.document_number for item in items}


def retrieval_export(session: ProjectSession, shown: ShownRetrieval) -> RetrievalExport:
    """The displayed retrieval, read again in one transaction and checked against what was displayed (see the module
    docstring). Read-only; nothing is repaired, normalized or re-anchored."""
    criteria = shown.criteria
    store, _author = session_store(session)
    with store.read() as read:
        fresh = retrieve_filtered_in(read, shown.code_id, shown.include_subcodes, criteria)
        if not _same_as_shown(fresh, shown):
            raise _changed()
        retrieval = fresh.retrieval
        project = repo.get_project_info(read)
        authors = {a.id: a.display_name for a in repo.list_authors(read)}
        document_names = {d.id: d.name for d in repo.list_documents(read)}
        group_names = {g.id: g.name for g in repo.list_document_groups(read)}
        attributes = {a.id: a for a in repo.list_attributes(read)}
        ids = [r.view.quotation_id for r in retrieval.quotations]
        stored = {q.id: q for q in repo.list_quotations_by_ids(read, ids)} if ids else {}
        codings = {c.id: c for c in repo.list_codings_for_quotations(read, ids)} if ids else {}
        revisions: dict[RevisionId, SourceRevision] = {}
        doc_numbers = _document_numbers(retrieval.quotations)
        by_document: dict[DocumentId, list[ExportQuotation]] = {}
        for item in retrieval.quotations:
            quotation = stored.get(item.view.quotation_id)
            if quotation is None:  # pragma: no cover - read in the same transaction as the retrieval
                raise IntegrityError(ErrorCode.REFERENCE_NOT_FOUND, entity_ids=(item.view.quotation_id,))
            anchor = quotation.anchor
            revision = revisions.get(anchor.revision_id)
            if revision is None:
                revision = repo.get_revision(read, anchor.revision_id)
                if revision is None:  # pragma: no cover - a foreign key guarantees the revision
                    raise IntegrityError(ErrorCode.REFERENCE_NOT_FOUND, entity_ids=(quotation.id,))
                revisions[anchor.revision_id] = revision
            if revision.text_sha256 != anchor.text_sha256:
                raise IntegrityError(ErrorCode.REVISION_MISMATCH, entity_ids=(quotation.id,))
            if revision.text[anchor.start : anchor.end] != quotation.text_snapshot:
                raise IntegrityError(ErrorCode.SNAPSHOT_MISMATCH, entity_ids=(quotation.id,))
            matched: list[RetrievedExportCoding] = []
            for m in item.matched:
                coding = codings.get(m.coding_id)
                if coding is None:  # pragma: no cover - read in the same transaction as the retrieval
                    raise IntegrityError(ErrorCode.REFERENCE_NOT_FOUND, entity_ids=(m.coding_id,))
                matched.append(
                    RetrievedExportCoding(
                        coding.id,
                        m.code_id,
                        m.code_name,
                        coding.created_at,
                        coding.created_by,
                        authors[coding.created_by],
                        m.match,
                        m.depth,
                        m.path,
                    )
                )
            by_document.setdefault(quotation.document_id, []).append(
                ExportQuotation(
                    quotation.id,
                    revision.id,
                    revision.seq,
                    revision.text_sha256,
                    anchor.start,
                    anchor.end,
                    quotation.text_snapshot,
                    quotation.comment,
                    quotation.created_at,
                    quotation.created_by,
                    authors[quotation.created_by],
                    tuple(matched),
                    item.view.quotation_number,
                )
            )
        context = _filter_context(criteria, document_names, group_names, attributes)
    documents = tuple(
        ExportDocument(d, document_names[d], tuple(qs), doc_numbers.get(d, 0)) for d, qs in by_document.items()
    )
    return RetrievalExport(
        project.id,
        project.name,
        project.description,
        retrieval.code_id,
        retrieval.code_name,
        retrieval.is_codable,
        retrieval.include_subcodes,
        retrieval.descendant_codes,
        context,
        retrieval.total_quotations,
        retrieval.direct_quotations,
        retrieval.subcode_only_quotations,
        retrieval.matching_codings,
        fresh.unfiltered_total_quotations,
        fresh.documents_in_scope,
        fresh.documents_total,
        fresh.documents_with_results,
        documents,
    )


def _filter_context(
    criteria: RetrievalFilter,
    document_names: dict[DocumentId, str],
    group_names: dict[DocumentGroupId, str],
    attributes: dict[AttributeId, Attribute],
) -> ExportFilter:
    """The criteria by name. The retrieval has just validated that every reference exists (it refuses otherwise)."""
    conditions: list[ExportCondition] = []
    for condition in criteria.documents.conditions:
        attribute = attributes[condition.attribute_id]
        conditions.append(
            ExportCondition(
                ExportRef(attribute.id, attribute.name),
                attribute.value_type,
                tuple(sorted(condition.values)),
                condition.include_missing,
            )
        )
    conditions.sort(key=lambda c: (c.attribute.name, c.attribute.ref_id))
    return ExportFilter(
        _by_name([ExportRef(d, document_names[d]) for d in criteria.document_ids]),
        _by_name([ExportRef(g, group_names[g]) for g in criteria.documents.group_ids]),
        tuple(conditions),
    )
