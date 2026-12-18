"""Retrieval of coded quotations by code, optionally including its subcodes, optionally narrowed by documents, groups
and attributes (Stage 6b, A9.1c; MVP A9).

``retrieve_by_code(session, code_id, include_subcodes)`` is a read-only application query: one read transaction of the
session's store (SQLite enforces read-only), plain immutable DTOs, typed errors. It writes nothing and repairs nothing.

**Which codings match.** The selected code's own codings; with ``include_subcodes`` also the codings of every
descendant code, at any depth. A category (a code that cannot be applied) can be selected: it has no direct codings,
but its descendants may. A quotation matches when at least one of its codings matches.

**One result per quotation.** Each distinct quotation is returned once. ``matched`` lists *every* matching coding of
that quotation (none is dropped), each marked ``direct`` (the coding applies the selected code) or ``subcode`` (it
applies a descendant), with its depth below the selected code and its ``path``: the code names from the selected code
down to the code applied, so equal names under different parents stay distinguishable. ``view`` is the same
``QuotationView`` ``coded_quotations`` returns, with **all** the quotation's codings, matching or not. A quotation coded
with both the selected code and a descendant appears once, with both matches.

**Counts** (``CodeRetrieval``): ``direct_quotations`` is the number of distinct quotations with a coding of the selected
code; ``subcode_only_quotations`` the number with at least one matching descendant coding and none of the selected code;
``total_quotations`` the number of distinct quotations returned (the sum of the two); ``matching_codings`` the number of
distinct matching coding relationships (a quotation with two matching codings counts twice here and once above);
``descendant_codes`` the number of descendant codes whose codings were included (0 without ``include_subcodes``).

**Order.** Quotations: documents in their listing order (creation time, id), then start, end and quotation id, exactly
as ``coded_quotations``. ``matched``: depth, code name (code points), code id, coding id. With ``include_subcodes``
false the quotations and their views equal those of ``coded_quotations`` for the same code.

**Stored facts.** Quotation ids, revision ids, text hashes, snapshots and code-point ranges are returned as stored
(older-revision quotations included); nothing is searched, re-anchored or re-verified here (the integrity checker and
the navigation checks do that). Compare the coded-quotation *export*: it has one row per coding, so it is not this list.

**Hierarchy integrity (fail closed).** With ``include_subcodes`` the whole stored code hierarchy is validated in the
same read transaction: a parent that does not exist, a cycle, or any code unreachable from the roots is an
``IntegrityError`` (``INVALID_STORED_RECORD``, ``reason=code_hierarchy``, at most 20 code ids). Nothing partial is
returned and nothing is modified. The traversal is iterative with explicit visited tracking. Without
``include_subcodes`` the hierarchy is not read, so a damaged one does not change the direct-only result.
``queries.code_hierarchy`` (the tree) is not used here: it silently leaves out unreachable codes (a separately tracked
limitation).

**Filtered retrieval (Stage A9.1c).** ``retrieve_filtered(session, code_id, include_subcodes, criteria)`` is the same
retrieval narrowed by a ``RetrievalFilter`` (``domain.retrieval_filter``): a code is always selected, and a quotation is
kept when its **document** passes the filter. The filter's rules are the accepted ones: selected documents OR, that set
AND the groups (OR) AND the attribute conditions (different attributes AND, values of one attribute OR, "Sin valor" =
no stored row, exact canonical equality). ``matching_document_ids`` (``app.document_filters``) applies the group and
attribute part in the **same read transaction**, so documents, groups, attributes, codes, codings and quotations all
come from one snapshot; nothing opens a second transaction. ``retrieve_by_code`` and ``retrieve_filtered`` share one
private core, and ``retrieve_by_code`` is unchanged in signature, result and errors. ``retrieve_filtered_in(read, ...)``
(Stage A9.4) is the same function inside a read transaction the caller already holds, so the export of the shown
retrieval reads its extra facts from the very snapshot of the retrieval.

``FilteredRetrieval`` carries the criteria, the ``CodeRetrieval`` of the **kept** quotations, and the document counts of
the same transaction. In the ``CodeRetrieval`` every count keeps its definition above but is taken over the kept
quotations (``descendant_codes`` does not depend on the filter). The kept quotations are exactly the ordered
subsequence of the unfiltered ones whose document passes, with every field, all of their codings and all of their
matches as in the unfiltered result; an empty filter returns the very ``CodeRetrieval`` ``retrieve_by_code`` returns. A
filter that matches no document, or documents without matching quotations, is a valid empty result, never an error.

**Errors and their precedence** (all inside the one read): (1) an unknown selected code is
``REFERENCE_NOT_FOUND`` (``entity=code``); (2) an unknown selected document is ``REFERENCE_NOT_FOUND``
(``entity=document``), then the rules of ``filter_documents`` for groups and attributes (unknown ids
``REFERENCE_NOT_FOUND``, a value that is not canonical for its attribute's type ``CONSTRAINT_VIOLATION``); nothing
unknown is ignored or pruned; (3) with ``include_subcodes`` a damaged hierarchy is
``IntegrityError(code_hierarchy)``. Criteria that are not a ``RetrievalFilter`` are refused first, before anything
is read.

**Filter options (Stage A9.2a).** ``retrieval_filter_options(session)`` returns what the retrieval-filter dialog needs:
every document (id and name, in list order) plus the A7.6 ``DocumentFilterOptions`` (groups, attributes, canonical
values, counts, "Sin valor" counts), both read inside **one** ``store.read()`` (``read_document_filter_options`` takes
the open transaction; nothing nests, nothing is written).
"""

from dataclasses import dataclass
from enum import StrEnum

from aspicioqda.app.document_filters import DocumentFilterOptions, matching_document_ids, read_document_filter_options
from aspicioqda.app.hierarchy import preorder, validated_children
from aspicioqda.app.queries import QuotationView, _coding_views, _view, display_numbering
from aspicioqda.app.session import ProjectSession, session_store
from aspicioqda.domain.errors import ErrorCode, ValidationError
from aspicioqda.domain.ids import CodeId, CodingId, DocumentId, QuotationId
from aspicioqda.domain.records import Code, Coding, Quotation
from aspicioqda.domain.retrieval_filter import RetrievalFilter
from aspicioqda.storage import repo
from aspicioqda.storage.repo import Reader


class MatchKind(StrEnum):
    DIRECT = "direct"
    SUBCODE = "subcode"


@dataclass(frozen=True, slots=True)
class MatchedCoding:
    """One matching coding relationship of a returned quotation."""

    coding_id: CodingId
    code_id: CodeId
    code_name: str
    match: MatchKind
    #: Levels below the selected code (0 for the selected code itself).
    depth: int
    #: Code names from the selected code down to the code applied (a single name for a direct match).
    path: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RetrievedQuotation:
    """A distinct quotation with the codings that matched; ``view`` carries all of its codings."""

    view: QuotationView
    matched: tuple[MatchedCoding, ...]

    @property
    def has_direct(self) -> bool:
        return any(m.match is MatchKind.DIRECT for m in self.matched)


@dataclass(frozen=True, slots=True)
class CodeRetrieval:
    """The result of ``retrieve_by_code`` (see the module docstring for the exact definitions of the counts)."""

    code_id: CodeId
    code_name: str
    is_codable: bool
    include_subcodes: bool
    quotations: tuple[RetrievedQuotation, ...]
    direct_quotations: int
    subcode_only_quotations: int
    total_quotations: int
    matching_codings: int
    descendant_codes: int


@dataclass(frozen=True, slots=True)
class FilteredRetrieval:
    """The result of ``retrieve_filtered`` (see the module docstring).

    ``retrieval`` is the ``CodeRetrieval`` of the quotations whose document passes ``criteria``. ``documents_in_scope``
    is how many documents pass (every document for an empty filter), ``documents_total`` how many the project has,
    ``documents_with_results`` how many distinct documents hold a returned quotation, and
    ``unfiltered_total_quotations`` the ``total_quotations`` of the same code and subcode setting with no filter. All
    four are read in the same transaction as the quotations.
    """

    criteria: RetrievalFilter
    retrieval: CodeRetrieval
    documents_in_scope: int
    documents_total: int
    documents_with_results: int
    unfiltered_total_quotations: int


@dataclass(frozen=True, slots=True)
class DocumentChoice:
    """A document the retrieval filter can select: its stable id and its stored name (no revision or text)."""

    document_id: DocumentId
    name: str


@dataclass(frozen=True, slots=True)
class RetrievalFilterOptions:
    """Everything the retrieval-filter dialog can offer, read in **one** transaction (Stage A9.2a).

    ``documents`` are every document in the established list order (creation time, then id; the window sorts with
    locale collation). ``filters`` is exactly the ``DocumentFilterOptions`` of the document navigator (A7.6): the same
    groups, attributes, canonical values, counts, order and "Sin valor" counts, never a second representation. Both
    come from one snapshot, so ``filters.document_count == len(documents)``.
    """

    documents: tuple[DocumentChoice, ...]
    filters: DocumentFilterOptions

    @property
    def document_ids(self) -> frozenset[DocumentId]:
        return frozenset(document.document_id for document in self.documents)


@dataclass(frozen=True, slots=True)
class _Scope:
    """The documents a retrieval filter lets through, and how many documents the project has (one transaction)."""

    document_ids: frozenset[DocumentId]
    documents_total: int


@dataclass(frozen=True, slots=True)
class _Core:
    retrieval: CodeRetrieval
    scope: _Scope | None
    unfiltered_total: int


def _descendants(codes: list[Code], selected: Code) -> list[tuple[Code, int, tuple[str, ...]]]:
    """The descendants of ``selected`` in pre-order with their depth and name path, after validating the **whole**
    hierarchy through the shared ``app.hierarchy`` (nothing is repaired)."""
    children = validated_children(codes)
    paths: dict[CodeId, tuple[str, ...]] = {selected.id: (selected.name,)}
    found: list[tuple[Code, int, tuple[str, ...]]] = []
    for code, depth in preorder(children, selected.id, 1):
        assert code.parent_id is not None  # below the selected code, so it has a parent
        paths[code.id] = (*paths[code.parent_id], code.name)
        found.append((code, depth, paths[code.id]))
    return found


def _scope(read: Reader, criteria: RetrievalFilter) -> _Scope:
    """The documents that pass ``criteria``, validated and computed through the caller's read transaction: every
    selected document must exist (the first unknown one in id order is ``REFERENCE_NOT_FOUND``), then
    ``matching_document_ids`` checks the groups, attributes and values and applies them; the selected documents are
    intersected with its answer. Nothing is ignored or pruned."""
    if criteria.document_ids:
        known = {document.id for document in repo.list_documents(read)}
        for document_id in sorted(criteria.document_ids):
            if document_id not in known:
                raise ValidationError(
                    ErrorCode.REFERENCE_NOT_FOUND,
                    entity_ids=(document_id,),
                    detail={"entity": "document", "reason": "unknown"},
                )
    found = matching_document_ids(read, criteria.documents)
    passing = found.document_ids
    if criteria.document_ids:
        passing = tuple(document_id for document_id in passing if document_id in criteria.document_ids)
    return _Scope(frozenset(passing), found.total)


def _retrieve(
    session: ProjectSession, code_id: CodeId, include_subcodes: bool, criteria: RetrievalFilter | None
) -> _Core:
    """The one retrieval: everything is read in a single read transaction, in the documented order of checks (code,
    filter references, hierarchy). ``criteria=None`` is the unfiltered retrieval."""
    store, _author = session_store(session)
    with store.read() as read:
        return _retrieve_in(read, code_id, include_subcodes, criteria)


def _matching_codes(
    read: Reader, selected: Code, include_subcodes: bool
) -> dict[CodeId, tuple[int, tuple[str, ...], str]]:
    matching: dict[CodeId, tuple[int, tuple[str, ...], str]] = {selected.id: (0, (selected.name,), selected.name)}
    if include_subcodes:
        for code, depth, path in _descendants(repo.list_codes(read), selected):
            matching[code.id] = (depth, path, code.name)
    return matching


def _build_retrieved_quotations(
    read: Reader,
    selected_id: CodeId,
    matching: dict[CodeId, tuple[int, tuple[str, ...], str]],
    quotations: list[Quotation],
    matched_rows: list[Coding],
) -> tuple[RetrievedQuotation, ...]:
    if not quotations:
        return ()
    quotation_ids = [q.id for q in quotations]
    kept = set(quotation_ids)
    codings = _coding_views(read, repo.list_codings_for_quotations(read, quotation_ids))
    document_numbers, quotation_numbers = display_numbering(read)
    matched_by_quotation: dict[QuotationId, list[MatchedCoding]] = {}
    for row in matched_rows:
        if row.quotation_id not in kept:
            continue
        depth, path, name = matching[row.code_id]
        kind = MatchKind.DIRECT if row.code_id == selected_id else MatchKind.SUBCODE
        matched_by_quotation.setdefault(row.quotation_id, []).append(
            MatchedCoding(row.id, row.code_id, name, kind, depth, path)
        )
    return tuple(
        RetrievedQuotation(
            _view(
                quotation,
                codings.get(quotation.id, ()),
                document_number=document_numbers.get(quotation.document_id, 0),
                quotation_number=quotation_numbers.get(quotation.id, 0),
            ),
            tuple(
                sorted(matched_by_quotation[quotation.id], key=lambda m: (m.depth, m.code_name, m.code_id, m.coding_id))
            ),
        )
        for quotation in quotations
    )


def _assemble_code_retrieval(
    selected: Code,
    include_subcodes: bool,
    results: tuple[RetrievedQuotation, ...],
    descendant_codes: int,
) -> CodeRetrieval:
    direct = sum(1 for r in results if r.has_direct)
    return CodeRetrieval(
        selected.id,
        selected.name,
        selected.is_codable,
        include_subcodes,
        results,
        direct,
        len(results) - direct,
        len(results),
        sum(len(r.matched) for r in results),
        descendant_codes,
    )


def _retrieve_in(read: Reader, code_id: CodeId, include_subcodes: bool, criteria: RetrievalFilter | None) -> _Core:
    """``_retrieve`` inside the caller's read transaction (nothing is opened, nothing nests)."""
    selected = repo.get_code(read, code_id)
    if selected is None:
        raise ValidationError(ErrorCode.REFERENCE_NOT_FOUND, entity_ids=(code_id,), detail={"entity": "code"})
    scope = None if criteria is None else _scope(read, criteria)
    matching = _matching_codes(read, selected, include_subcodes)
    matched_rows: list[Coding] = repo.list_codings_for_codes(read, list(matching))
    quotation_ids: list[QuotationId] = list(dict.fromkeys(c.quotation_id for c in matched_rows))
    quotations = repo.list_quotations_by_ids(read, quotation_ids) if quotation_ids else []
    unfiltered_total = len(quotations)
    if scope is not None:  # keep the quotations of the documents in scope: an ordered subsequence
        quotations = [q for q in quotations if q.document_id in scope.document_ids]
    results = _build_retrieved_quotations(read, selected.id, matching, quotations, matched_rows)
    retrieval = _assemble_code_retrieval(selected, include_subcodes, results, len(matching) - 1)
    return _Core(retrieval, scope, unfiltered_total)


def retrieval_filter_options(session: ProjectSession) -> RetrievalFilterOptions:
    """The documents and the document-filter options a retrieval-filter dialog needs, in one read transaction.

    Read-only: one ``store.read()``, no write transaction, no nested read (the options come from
    ``read_document_filter_options`` through the same transaction), nothing repaired or normalized. Errors are those of
    ``document_filter_options`` and the repository readers (a stored row that fails its own validation is an
    ``IntegrityError``; nothing partial is returned)."""
    store, _author = session_store(session)
    with store.read() as read:
        documents = tuple(DocumentChoice(document.id, document.name) for document in repo.list_documents(read))
        filters = read_document_filter_options(read)
    return RetrievalFilterOptions(documents, filters)


def retrieve_by_code(session: ProjectSession, code_id: CodeId, include_subcodes: bool) -> CodeRetrieval:
    """The quotations coded with ``code_id`` (and, if asked, its descendants), each once. See the module docstring.

    ``ValidationError(REFERENCE_NOT_FOUND)`` for an unknown code; ``IntegrityError(INVALID_STORED_RECORD,
    reason=code_hierarchy)`` for a damaged hierarchy when ``include_subcodes`` is true."""
    return _retrieve(session, code_id, include_subcodes, None).retrieval


def retrieve_filtered(
    session: ProjectSession, code_id: CodeId, include_subcodes: bool, criteria: RetrievalFilter
) -> FilteredRetrieval:
    """``retrieve_by_code`` narrowed to the documents that pass ``criteria``, in one read transaction. See the module
    docstring for the semantics, the counts and the order of the errors: ``criteria`` that is not a ``RetrievalFilter``
    is ``ValidationError(CONSTRAINT_VIOLATION, field=retrieval_filter)`` before anything is read; then an unknown code,
    unknown or invalid filter references, and finally (with subcodes) a damaged hierarchy."""
    _check_criteria(criteria)
    store, _author = session_store(session)
    with store.read() as read:
        return retrieve_filtered_in(read, code_id, include_subcodes, criteria)


def retrieve_filtered_in(
    read: Reader, code_id: CodeId, include_subcodes: bool, criteria: RetrievalFilter
) -> FilteredRetrieval:
    """``retrieve_filtered`` inside the caller's read transaction, so a caller that needs more facts from the same
    snapshot (the A9.4 export) reads them in the same transaction. Same checks, same errors, same result."""
    _check_criteria(criteria)
    core = _retrieve_in(read, code_id, include_subcodes, criteria)
    scope = core.scope
    assert scope is not None  # a filtered retrieval always computes its scope
    returned = core.retrieval.quotations
    return FilteredRetrieval(
        criteria,
        core.retrieval,
        len(scope.document_ids),
        scope.documents_total,
        len({r.view.document_id for r in returned}),
        core.unfiltered_total,
    )


def _check_criteria(criteria: object) -> None:
    if type(criteria) is not RetrievalFilter:
        raise ValidationError(
            ErrorCode.CONSTRAINT_VIOLATION, detail={"field": "retrieval_filter", "reason": "criteria_type"}
        )
