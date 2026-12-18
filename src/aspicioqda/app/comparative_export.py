"""Read-only export snapshot of a comparative retrieval (Milestone A12 / A12.1; D2).

``comparative_export_snapshot(session, shown)`` runs ``app.comparative.retrieve_comparative_in`` inside **one** read
transaction (``store.read()`` under ``PRAGMA query_only``) and verifies full dataclass equality against
``shown.result``. Any mismatch refuses with
``ValidationError(CONSTRAINT_VIOLATION, field=comparative_export, reason=comparison_changed)`` and writes nothing.

Before returning, every exported quotation's revision hash and exact slice ``revision.text[start:end]`` are verified
against ``text_snapshot`` (fail-closed ``IntegrityError``). Overlapping documents/quotations across group slices are
preserved faithfully in every matching slice (zero silent deduplication), alongside exact overlap counts
(``union_distinct_quotations``, ``sum_slice_quotations``, ``overlapping_documents``, ``overlapping_quotations``), user
slice order ``1..K``, empty slices, and explicit ``Sin valor`` slices.

Errors are strictly content-free (PRIVACY_SECURITY P3). Qt-free, zero direct SQLite or regex imports.
"""

from dataclasses import dataclass

from aspicioqda.app.comparative import ComparativeRetrieval, retrieve_comparative_in
from aspicioqda.app.exports import ExportDocument, ExportQuotation
from aspicioqda.app.retrieval import RetrievedQuotation
from aspicioqda.app.retrieval_export import RetrievedExportCoding
from aspicioqda.app.session import ProjectSession, session_store
from aspicioqda.domain.attribute_values import AttributeType
from aspicioqda.domain.comparative import ComparativeQuery, ComparisonAxis
from aspicioqda.domain.errors import ErrorCode, IntegrityError, ValidationError
from aspicioqda.domain.ids import AttributeId, CodeId, DocumentGroupId, DocumentId, ProjectId, RevisionId
from aspicioqda.domain.records import SourceRevision
from aspicioqda.storage import repo


@dataclass(frozen=True, slots=True)
class ShownComparison:
    """What the Comparative retrieval panel displayed: exact query and full immutable ``ComparativeRetrieval``."""

    query: ComparativeQuery
    result: ComparativeRetrieval

    @property
    def is_empty(self) -> bool:
        return self.result.union_distinct_quotations == 0


def shown_comparison(result: ComparativeRetrieval) -> ShownComparison:
    """Build a ``ShownComparison`` descriptor from a displayed ``ComparativeRetrieval``."""
    return ShownComparison(result.query, result)


@dataclass(frozen=True, slots=True)
class ExportComparativeSlice:
    """One ordered slice (1-based ``slice_index``) of an exported comparative retrieval."""

    slice_index: int  #: 1-based user slice order (1..K)
    group_id: DocumentGroupId | None
    canonical_value: str | None
    is_missing: bool
    label: str  #: group name, canonical attribute value, or "Sin valor"
    documents_in_slice: int
    documents_with_results: int
    total_quotations: int
    direct_quotations: int
    subcode_only_quotations: int
    matching_codings: int
    documents: tuple[ExportDocument, ...]


@dataclass(frozen=True, slots=True)
class ComparativeExport:
    """One consistent snapshot of a comparative retrieval ready for XLSX, CSV, or Markdown rendering."""

    project_id: ProjectId
    project_name: str
    project_description: str
    code_id: CodeId
    code_name: str
    code_is_codable: bool
    include_subcodes: bool
    descendant_codes: int
    axis: ComparisonAxis
    attribute_id: AttributeId | None
    attribute_name: str | None
    attribute_type: AttributeType | None
    documents_total: int
    unfiltered_total_quotations: int
    union_distinct_quotations: int
    sum_slice_quotations: int
    overlapping_documents: int
    overlapping_quotations: int
    slices: tuple[ExportComparativeSlice, ...]

    @property
    def exported_row_count(self) -> int:
        return sum(len(q.codings) for s in self.slices for d in s.documents for q in d.quotations)


def _document_numbers(items: tuple[RetrievedQuotation, ...]) -> dict[DocumentId, int]:
    return {item.view.document_id: item.view.document_number for item in items}


def _check_shown(shown: object) -> ShownComparison:
    if type(shown) is not ShownComparison:
        raise ValidationError(
            ErrorCode.CONSTRAINT_VIOLATION, detail={"field": "comparative_export", "reason": "shown_type"}
        )
    if type(shown.query) is not ComparativeQuery:
        raise ValidationError(
            ErrorCode.CONSTRAINT_VIOLATION, detail={"field": "comparative_query", "reason": "query_type"}
        )
    if type(shown.result) is not ComparativeRetrieval:
        raise ValidationError(
            ErrorCode.CONSTRAINT_VIOLATION, detail={"field": "comparative_export", "reason": "result_type"}
        )
    return shown


def comparative_export_snapshot(session: ProjectSession, shown: ShownComparison) -> ComparativeExport:
    """Re-execute ``shown`` inside one read transaction, verify full equality and every quotation revision/snapshot."""
    checked = _check_shown(shown)
    store, _author = session_store(session)
    with store.read() as read:
        fresh = retrieve_comparative_in(read, checked.query)
        if fresh != checked.result:
            raise ValidationError(
                ErrorCode.CONSTRAINT_VIOLATION,
                detail={"field": "comparative_export", "reason": "comparison_changed"},
            )
        project = repo.get_project_info(read)
        authors = {a.id: a.display_name for a in repo.list_authors(read)}
        doc_names = {d.document_id: d.name for d in fresh.document_names}

        distinct_qids = list(
            dict.fromkeys(item.view.quotation_id for sl in fresh.slices for item in sl.retrieval.quotations)
        )
        stored_quotations = {q.id: q for q in repo.list_quotations_by_ids(read, distinct_qids)} if distinct_qids else {}
        stored_codings = (
            {c.id: c for c in repo.list_codings_for_quotations(read, distinct_qids)} if distinct_qids else {}
        )

        # Verify every distinct exported quotation's revision SHA-256 and exact snapshot ONCE (fail closed)
        revisions: dict[RevisionId, SourceRevision] = {}
        for qid in distinct_qids:
            quotation = stored_quotations.get(qid)
            if quotation is None:  # pragma: no cover - read in the same transaction
                raise IntegrityError(ErrorCode.REFERENCE_NOT_FOUND, entity_ids=(qid,))
            anchor = quotation.anchor
            revision = revisions.get(anchor.revision_id)
            if revision is None:
                revision = repo.get_revision(read, anchor.revision_id)
                if revision is None:  # pragma: no cover - foreign key guarantees revision
                    raise IntegrityError(ErrorCode.REFERENCE_NOT_FOUND, entity_ids=(quotation.id,))
                revisions[anchor.revision_id] = revision
            if revision.document_id != quotation.document_id:
                raise IntegrityError(
                    ErrorCode.REVISION_MISMATCH, entity_ids=(quotation.id,), detail={"reason": "document_id"}
                )
            if revision.text_sha256 != anchor.text_sha256:
                raise IntegrityError(ErrorCode.REVISION_MISMATCH, entity_ids=(quotation.id,))
            if anchor.end > revision.cp_length:
                raise IntegrityError(
                    ErrorCode.RANGE_OUT_OF_BOUNDS,
                    entity_ids=(quotation.id,),
                    detail={"end": anchor.end, "cp_length": revision.cp_length},
                )
            if revision.text[anchor.start : anchor.end] != quotation.text_snapshot:
                raise IntegrityError(ErrorCode.SNAPSHOT_MISMATCH, entity_ids=(quotation.id,))

        exported_slices: list[ExportComparativeSlice] = []
        for slice_idx, sl in enumerate(fresh.slices, start=1):
            doc_numbers = _document_numbers(sl.retrieval.quotations)
            by_document: dict[DocumentId, list[ExportQuotation]] = {}
            for item in sl.retrieval.quotations:
                quotation = stored_quotations[item.view.quotation_id]
                anchor = quotation.anchor
                revision = revisions[anchor.revision_id]
                matched: list[RetrievedExportCoding] = []
                for m in item.matched:
                    coding = stored_codings.get(m.coding_id)
                    if coding is None:  # pragma: no cover - read in the same transaction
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
            documents = tuple(
                ExportDocument(doc_id, doc_names[doc_id], tuple(qs), doc_numbers.get(doc_id, 0))
                for doc_id, qs in by_document.items()
            )
            label = "Sin valor" if sl.is_missing else sl.label
            exported_slices.append(
                ExportComparativeSlice(
                    slice_index=slice_idx,
                    group_id=sl.group_id,
                    canonical_value=sl.canonical_value,
                    is_missing=sl.is_missing,
                    label=label,
                    documents_in_slice=sl.documents_in_slice,
                    documents_with_results=sl.documents_with_results,
                    total_quotations=sl.retrieval.total_quotations,
                    direct_quotations=sl.retrieval.direct_quotations,
                    subcode_only_quotations=sl.retrieval.subcode_only_quotations,
                    matching_codings=sl.retrieval.matching_codings,
                    documents=documents,
                )
            )

    descendant_codes = fresh.slices[0].retrieval.descendant_codes if fresh.slices else 0
    return ComparativeExport(
        project_id=project.id,
        project_name=project.name,
        project_description=project.description,
        code_id=fresh.code_id,
        code_name=fresh.code_name,
        code_is_codable=fresh.is_codable,
        include_subcodes=fresh.include_subcodes,
        descendant_codes=descendant_codes,
        axis=fresh.axis,
        attribute_id=fresh.attribute_id,
        attribute_name=fresh.attribute_name,
        attribute_type=fresh.attribute_type,
        documents_total=fresh.documents_total,
        unfiltered_total_quotations=fresh.unfiltered_total_quotations,
        union_distinct_quotations=fresh.union_distinct_quotations,
        sum_slice_quotations=fresh.sum_slice_quotations,
        overlapping_documents=fresh.overlapping_documents,
        overlapping_quotations=fresh.overlapping_quotations,
        slices=tuple(exported_slices),
    )
