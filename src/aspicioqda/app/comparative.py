"""Single-read comparative retrieval of coded quotations across document groups or attribute values (Stage A11.2;
MVP A11).

``retrieve_comparative(session, query)`` executes the exact same code retrieval ``(code_id, include_subcodes)`` across
an ordered tuple of slices along one axis -- either chosen document groups (``GroupComparison``) or chosen canonical
values / explicit "Sin valor" of one typed document attribute (``AttributeComparison``) -- inside **one** read
transaction of the session's store (SQLite enforces read-only; nothing is written, migrated or repaired).

**Parity with filtered retrieval.** Every slice's ``CodeRetrieval`` equals ``retrieve_filtered`` for that single slice
field for field: quotations appear once per slice in canonical retrieval order (document creation time, document id,
``start_cp``, ``end_cp``, quotation id), ``matched`` codings are ordered by ``(depth, code_name, code_id, coding_id)``,
``view`` carries all codings of that quotation, and ``descendant_codes`` does not depend on the slice. Documents
belonging to multiple selected groups appear in every matching slice; silent deduplication across slices is forbidden.

**Overlap transparency.** ``ComparativeRetrieval`` reports exact cross-slice metrics from the same read snapshot:
``unfiltered_total_quotations``, ``union_distinct_quotations``, ``sum_slice_quotations``, ``overlapping_documents``
(distinct documents belonging to at least two selected slices), and ``overlapping_quotations`` (distinct returned
quotations appearing in at least two selected slices). For the attribute axis, slices are pairwise disjoint, so
``overlapping_documents == 0``, ``overlapping_quotations == 0``, and
``union_distinct_quotations == sum_slice_quotations``.

**Zero-N+1 constant-SQL plan.** Documents, memberships (or the single attribute's values), candidate codings,
candidate quotations, and all codings of the union of kept quotations are each loaded once in batches
(``QUERY_CHUNK = 400``) and partitioned per slice in memory. Statement count does not depend on slice count ``K``.

**Fail-closed error precedence** (all inside the one read transaction, returning zero partial slices):
1. Pre-read: ``type(query) is not ComparativeQuery`` -> ``ValidationError(CONSTRAINT_VIOLATION, reason=query_type)``.
2. Unknown ``code_id`` -> ``ValidationError(REFERENCE_NOT_FOUND, entity=code)``.
3. Comparison axis references: unknown ``group_id`` (checked in sorted id order) ->
   ``ValidationError(REFERENCE_NOT_FOUND, entity=document_group, reason=unknown)``; unknown ``attribute_id`` ->
   ``ValidationError(REFERENCE_NOT_FOUND, entity=attribute, reason=unknown)``; non-canonical slice value (checked in
   sorted canonical string order via ``check_comparative_values``) -> ``ValidationError`` carrying
   ``entity_ids=(attr_id,)`` and never user text (PRIVACY_SECURITY P3).
4. With ``include_subcodes=True``, damaged code hierarchy -> ``IntegrityError(INVALID_STORED_RECORD,
   reason=code_hierarchy)``. With ``include_subcodes=False``, the full code hierarchy is not read.
"""

from dataclasses import dataclass

from aspicioqda.app.retrieval import (
    CodeRetrieval,
    DocumentChoice,
    _assemble_code_retrieval,
    _build_retrieved_quotations,
    _matching_codes,
)
from aspicioqda.app.session import ProjectSession, session_store
from aspicioqda.domain.attribute_values import AttributeType, attribute_type
from aspicioqda.domain.comparative import (
    ComparativeQuery,
    ComparisonAxis,
    GroupComparison,
    check_comparative_values,
)
from aspicioqda.domain.errors import ErrorCode, ValidationError
from aspicioqda.domain.ids import AttributeId, CodeId, DocumentGroupId, DocumentId, QuotationId
from aspicioqda.storage import repo
from aspicioqda.storage.repo import Reader


@dataclass(frozen=True, slots=True)
class ComparativeSlice:
    """One ordered slice of a comparative retrieval, with truthful independent counts and ``CodeRetrieval``."""

    index: int
    group_id: DocumentGroupId | None
    canonical_value: str | None
    is_missing: bool
    label: str
    documents_in_slice: int
    documents_with_results: int
    retrieval: CodeRetrieval


@dataclass(frozen=True, slots=True)
class ComparativeRetrieval:
    """The result of ``retrieve_comparative``, read atomically inside one read-only snapshot."""

    query: ComparativeQuery
    code_id: CodeId
    code_name: str
    is_codable: bool
    include_subcodes: bool
    axis: ComparisonAxis
    attribute_id: AttributeId | None
    attribute_name: str | None
    attribute_type: AttributeType | None
    slices: tuple[ComparativeSlice, ...]
    documents_total: int
    unfiltered_total_quotations: int
    union_distinct_quotations: int
    sum_slice_quotations: int
    overlapping_documents: int
    overlapping_quotations: int
    document_names: tuple[DocumentChoice, ...]


def _check_query(query: object) -> None:
    if type(query) is not ComparativeQuery:
        raise ValidationError(
            ErrorCode.CONSTRAINT_VIOLATION,
            detail={"field": "comparative_query", "reason": "query_type"},
        )


def retrieve_comparative(session: ProjectSession, query: ComparativeQuery) -> ComparativeRetrieval:
    """Execute ``query`` inside one read transaction of ``session`` and return an immutable ``ComparativeRetrieval``.

    Refuses non-``ComparativeQuery`` arguments before opening any transaction. Opens exactly one ``store.read()``
    transaction and never opens a write transaction.
    """
    _check_query(query)
    store, _author = session_store(session)
    with store.read() as read:
        return retrieve_comparative_in(read, query)


def retrieve_comparative_in(read: Reader, query: ComparativeQuery) -> ComparativeRetrieval:
    """Execute ``query`` inside the caller's open read transaction (nothing is opened, nested or written)."""
    _check_query(query)

    # 1. Selected code
    selected = repo.get_code(read, query.code_id)
    if selected is None:
        raise ValidationError(
            ErrorCode.REFERENCE_NOT_FOUND,
            entity_ids=(query.code_id,),
            detail={"entity": "code"},
        )

    # 2. Validate comparison axis references before reading hierarchy or quotations
    axis = query.axis
    group_names: dict[DocumentGroupId, str] = {}
    attr_id: AttributeId | None = None
    attr_name: str | None = None
    attr_kind: AttributeType | None = None

    if isinstance(axis, GroupComparison):
        groups = repo.list_document_groups(read)
        by_group_id = {group.id: group for group in groups}
        for group_id in sorted(axis.group_ids):
            if group_id not in by_group_id:
                raise ValidationError(
                    ErrorCode.REFERENCE_NOT_FOUND,
                    entity_ids=(group_id,),
                    detail={"entity": "document_group", "reason": "unknown"},
                )
        group_names = {group_id: by_group_id[group_id].name for group_id in axis.group_ids}
    else:
        attributes = repo.list_attributes(read)
        by_attr_id = {attribute.id: attribute for attribute in attributes}
        types = {attribute.id: attribute_type(attribute.value_type) for attribute in attributes}
        check_comparative_values(query, types)
        attr = by_attr_id[axis.attribute_id]
        attr_id = attr.id
        attr_name = attr.name
        attr_kind = types[attr.id]

    # 3. Code hierarchy (only when include_subcodes is True; fail closed on any damage)
    matching = _matching_codes(read, selected, query.include_subcodes)
    descendant_codes = len(matching) - 1

    # 4. Document universe once (in canonical document-list order: created_at, id)
    all_docs = repo.list_documents(read)
    documents_total = len(all_docs)
    all_doc_ids = {document.id for document in all_docs}
    document_names = tuple(DocumentChoice(document.id, document.name) for document in all_docs)

    # 5. Slice document sets once in memory (constant SQL independent of slice count K)
    slice_doc_sets: list[set[DocumentId]]
    if isinstance(axis, GroupComparison):
        members_by_group: dict[DocumentGroupId, set[DocumentId]] = {}
        for group_id, document_id in repo.list_group_memberships(read):
            if document_id in all_doc_ids:
                members_by_group.setdefault(group_id, set()).add(document_id)
        slice_doc_sets = [members_by_group.get(group_id, set()) for group_id in axis.group_ids]
    else:
        docs_by_value: dict[str, set[DocumentId]] = {}
        docs_with_value: set[DocumentId] = set()
        for row in repo.list_attribute_values(read, [axis.attribute_id]):
            if row.document_id in all_doc_ids:
                docs_by_value.setdefault(row.value, set()).add(row.document_id)
                docs_with_value.add(row.document_id)
        missing_docs = all_doc_ids - docs_with_value
        slice_doc_sets = [
            missing_docs if spec.value is None else docs_by_value.get(spec.value, set()) for spec in axis.slices
        ]

    # 6. Load candidate codings, quotations, and codings of kept quotations ONCE across the union of slices
    matched_rows = repo.list_codings_for_codes(read, list(matching))
    quotation_ids: list[QuotationId] = list(dict.fromkeys(coding.quotation_id for coding in matched_rows))
    all_quotations = repo.list_quotations_by_ids(read, quotation_ids) if quotation_ids else []
    unfiltered_total_quotations = len(all_quotations)

    union_docs: set[DocumentId] = set().union(*slice_doc_sets)
    kept_quotations = [quotation for quotation in all_quotations if quotation.document_id in union_docs]
    kept_retrieved = _build_retrieved_quotations(read, selected.id, matching, kept_quotations, matched_rows)

    # 7. Partition immutable RetrievedQuotation tuples per slice in memory
    slices_out: list[ComparativeSlice] = []
    if isinstance(axis, GroupComparison):
        for index, (group_id, doc_set) in enumerate(zip(axis.group_ids, slice_doc_sets, strict=True)):
            slice_results = tuple(item for item in kept_retrieved if item.view.document_id in doc_set)
            retrieval = _assemble_code_retrieval(selected, query.include_subcodes, slice_results, descendant_codes)
            slices_out.append(
                ComparativeSlice(
                    index=index,
                    group_id=group_id,
                    canonical_value=None,
                    is_missing=False,
                    label=group_names[group_id],
                    documents_in_slice=len(doc_set),
                    documents_with_results=len({item.view.document_id for item in slice_results}),
                    retrieval=retrieval,
                )
            )
    else:
        for index, (spec, doc_set) in enumerate(zip(axis.slices, slice_doc_sets, strict=True)):
            slice_results = tuple(item for item in kept_retrieved if item.view.document_id in doc_set)
            retrieval = _assemble_code_retrieval(selected, query.include_subcodes, slice_results, descendant_codes)
            slices_out.append(
                ComparativeSlice(
                    index=index,
                    group_id=None,
                    canonical_value=spec.value,
                    is_missing=spec.is_missing,
                    label="" if spec.value is None else spec.value,
                    documents_in_slice=len(doc_set),
                    documents_with_results=len({item.view.document_id for item in slice_results}),
                    retrieval=retrieval,
                )
            )

    slices_tuple = tuple(slices_out)

    # 8. Exact overlap transparency metrics
    doc_slice_counts: dict[DocumentId, int] = {}
    for doc_set in slice_doc_sets:
        for document_id in doc_set:
            doc_slice_counts[document_id] = doc_slice_counts.get(document_id, 0) + 1
    overlapping_documents = sum(1 for count in doc_slice_counts.values() if count >= 2)
    overlapping_quotations = sum(1 for item in kept_retrieved if doc_slice_counts.get(item.view.document_id, 0) >= 2)

    return ComparativeRetrieval(
        query=query,
        code_id=selected.id,
        code_name=selected.name,
        is_codable=selected.is_codable,
        include_subcodes=query.include_subcodes,
        axis=query.comparison_axis,
        attribute_id=attr_id,
        attribute_name=attr_name,
        attribute_type=attr_kind,
        slices=slices_tuple,
        documents_total=documents_total,
        unfiltered_total_quotations=unfiltered_total_quotations,
        union_distinct_quotations=len(kept_retrieved),
        sum_slice_quotations=sum(item.retrieval.total_quotations for item in slices_tuple),
        overlapping_documents=overlapping_documents,
        overlapping_quotations=overlapping_quotations,
        document_names=document_names,
    )
