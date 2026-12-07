"""Read-only export snapshot for REFI-QDA 1.0 ``.qdpx`` packages (Milestone A12 / A12.2; D4, D7).

``refi_export_snapshot(session)`` reads every entity needed for the strict textual REFI-QDA subset inside **one**
read-only transaction (``store.read()`` under ``PRAGMA query_only``). No write can commit in between, nothing is
normalized, trimmed, repaired, or re-anchored, and all errors are strictly content-free (PRIVACY_SECURITY P3).

Contract highlights:

- **Strict textual subset (ARCHITECTURE §5, D4, D7):** exports ``Project``, ``Users``, full nested ``CodeBook``
  (including ``color``, ``Description``, ``isCodable``), ``TextSources`` (current revisions only),
  ``PlainTextSelections`` (current-revision quotations only), ``Codings`` (``CodeRef``), and ``Notes`` + ``NoteRef``s.
  Document groups (``document_group`` / ``document_group_member``) and typed attributes (``attribute`` /
  ``document_attribute_value``) are **not** exported; their exact counts are reported in ``groups_omitted``,
  ``group_memberships_omitted``, ``attributes_omitted``, and ``attribute_values_omitted``.
- **Revision and quotation integrity (fail closed):** each document's current revision is verified for exact
  ``sha256(text) == text_sha256`` and ``len(text) == cp_length``; stored ``nfc_stable`` is preserved verbatim and never
  recomputed (UNICODE_CONTRACT §2a). Every quotation (current or historical) is verified against its own revision's
  ``document_id``, ``text_sha256``, bounds, and ``text_snapshot``. Quotations bound to a historical revision are never
  re-anchored: they and their codings and memo links are skipped and counted exactly.
- **Code hierarchy integrity (fail closed):** validated via ``app.hierarchy.validated_children``; any cycle or missing
  parent raises ``IntegrityError(INVALID_STORED_RECORD, reason=code_hierarchy)``.
- **Grapheme split detection:** every exported quotation is checked via ``aspicioqda.text.graphemes.locate``; if a
  boundary exceeds ``locate``'s bounded search cap, it falls back to ``GraphemeBoundaries`` up to
  ``GRAPHEME_FALLBACK_MAX_CP`` code points per document, or records the quotation ID in
  ``undetermined_cluster_quotations`` without ever guessing.
- **Comment vs. memo separation:** ``quotation.comment`` stays distinct from linked ``memo`` records so the
  interchange serializer maps comments to ``<PlainTextSelection><Description>`` and linked memos to ``<Notes>`` +
  ``<NoteRef>``.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final

from aspicioqda.app.hierarchy import validated_children
from aspicioqda.app.session import ProjectSession, session_store
from aspicioqda.domain.digests import sha256_text
from aspicioqda.domain.errors import ErrorCode, IntegrityError
from aspicioqda.domain.ids import (
    AuthorId,
    CodeId,
    CodingId,
    DocumentId,
    MemoId,
    ProjectId,
    QuotationId,
    RevisionId,
    parse_id,
)
from aspicioqda.domain.offsets import CodePoint
from aspicioqda.domain.records import Author, Code, Coding, EolStyle, SourceFormat, SourceRevision
from aspicioqda.storage import repo
from aspicioqda.text.graphemes import GraphemeBoundaries, locate

#: Maximum document code-point length for full-document ``GraphemeBoundaries`` fallback when ``locate`` cannot find a
#: safe restart within ``LOCATE_CAP``; larger documents report ``undetermined_cluster_quotations`` instead of guessing.
GRAPHEME_FALLBACK_MAX_CP: Final = 200_000

_DIFFERING_EOL_STYLES: Final[frozenset[EolStyle]] = frozenset({"CRLF", "CR", "mixed"})


@dataclass(frozen=True, slots=True)
class RefiCoding:
    """One coding assignment on an exported current-revision quotation."""

    coding_id: CodingId
    code_id: CodeId
    created_at: str
    created_by: AuthorId


@dataclass(frozen=True, slots=True)
class RefiQuotation:
    """One verified current-revision quotation exported as ``<PlainTextSelection>``."""

    quotation_id: QuotationId
    start: CodePoint
    end: CodePoint
    comment: str
    created_at: str
    created_by: AuthorId
    modified_at: str
    modified_by: AuthorId
    codings: tuple[RefiCoding, ...]
    note_ids: tuple[MemoId, ...]


@dataclass(frozen=True, slots=True)
class RefiDocument:
    """One document with its verified current revision, current quotations, and linked memo IDs."""

    document_id: DocumentId
    name: str
    description: str
    created_at: str
    created_by: AuthorId
    modified_at: str
    modified_by: AuthorId
    revision_id: RevisionId
    revision_seq: int
    source_format: SourceFormat
    had_bom: bool
    eol_style: EolStyle
    nfc_stable: bool
    text: str
    text_sha256: str
    quotations: tuple[RefiQuotation, ...]
    note_ids: tuple[MemoId, ...]


@dataclass(frozen=True, slots=True)
class RefiCode:
    """One code from the validated hierarchy, with its linked memo IDs."""

    code_id: CodeId
    parent_id: CodeId | None
    name: str
    description: str
    color: str | None
    is_codable: bool
    note_ids: tuple[MemoId, ...]


@dataclass(frozen=True, slots=True)
class RefiNote:
    """One analytic memo exported as ``<Note>``."""

    memo_id: MemoId
    title: str
    body: str
    created_at: str
    created_by: AuthorId
    modified_at: str
    modified_by: AuthorId


@dataclass(frozen=True, slots=True)
class RefiExportSnapshot:
    """One consistent, verified read-only snapshot for REFI-QDA 1.0 ``.qdpx`` export."""

    project_id: ProjectId
    project_name: str
    project_description: str
    project_created_at: str
    project_created_by: AuthorId
    project_modified_at: str
    project_modified_by: AuthorId
    authors: tuple[Author, ...]
    codes_by_parent: Mapping[CodeId | None, tuple[RefiCode, ...]]
    code_count: int
    documents: tuple[RefiDocument, ...]
    notes: tuple[RefiNote, ...]
    project_note_ids: tuple[MemoId, ...]
    historical_revisions_omitted: int
    historical_quotations_skipped: int
    historical_codings_skipped: int
    historical_memo_links_skipped: int
    groups_omitted: int
    group_memberships_omitted: int
    attributes_omitted: int
    attribute_values_omitted: int
    non_nfc_documents: tuple[DocumentId, ...]
    split_cluster_quotations: tuple[QuotationId, ...]
    undetermined_cluster_quotations: tuple[QuotationId, ...]
    original_bytes_differ_from_canonical: int
    docx_originals_omitted: int


def _require_author(author_id: AuthorId, author_ids: frozenset[AuthorId], *, entity: str, entity_id: str) -> None:
    if author_id not in author_ids:
        raise IntegrityError(
            ErrorCode.REFERENCE_NOT_FOUND,
            entity_ids=(entity_id,),
            detail={"entity": entity, "reason": "missing_author"},
        )


def _count_revisions_by_document(read: repo.ReadTransaction) -> dict[DocumentId, int]:
    """Count total stored ``source_revision`` rows per document in one SQL statement inside the active read."""
    rows = read.query("SELECT document_id, COUNT(*) FROM source_revision GROUP BY document_id")
    counts: dict[DocumentId, int] = {}
    for row in rows:
        doc_id, count = row
        if type(doc_id) is not str or type(count) is not int or count < 1:
            raise IntegrityError(
                ErrorCode.INVALID_STORED_RECORD,
                detail={"entity": "source_revision", "reason": "revision_count"},
            )
        try:
            canonical = parse_id(doc_id)
        except ValueError:
            raise IntegrityError(
                ErrorCode.INVALID_STORED_RECORD,
                detail={"entity": "source_revision", "field": "document_id", "reason": "id_format"},
            ) from None
        if canonical != doc_id:
            raise IntegrityError(
                ErrorCode.INVALID_STORED_RECORD,
                detail={"entity": "source_revision", "field": "document_id", "reason": "id_format"},
            )
        counts[DocumentId(doc_id)] = count
    return counts


def _verify_current_revision(doc_id: DocumentId, revision: SourceRevision) -> None:
    if revision.document_id != doc_id:
        raise IntegrityError(
            ErrorCode.REVISION_MISMATCH,
            entity_ids=(revision.id, doc_id),
            detail={"reason": "document_id"},
        )
    if len(revision.text) != revision.cp_length:
        raise IntegrityError(
            ErrorCode.INVALID_STORED_RECORD,
            entity_ids=(revision.id, doc_id),
            detail={"entity": "source_revision", "field": "cp_length", "reason": "does_not_match"},
        )
    if sha256_text(revision.text) != revision.text_sha256:
        raise IntegrityError(
            ErrorCode.DIGEST_MISMATCH,
            entity_ids=(revision.id, doc_id),
            detail={"entity": "source_revision", "field": "text_sha256"},
        )


def _check_quotation_grapheme_status(
    text: str,
    revision_id: RevisionId,
    start: CodePoint,
    end: CodePoint,
    cached_bounds: list[GraphemeBoundaries | None],
    *,
    fallback_max_cp: int,
) -> str:
    """Return ``'split'``, ``'clean'``, or ``'undetermined'`` for ``[start, end)`` without ever guessing."""
    start_loc = locate(text, start)
    end_loc = locate(text, end)
    start_known_split = start_loc.previous is not None and start_loc.previous != start
    end_known_split = end_loc.previous is not None and end_loc.previous != end
    if start_known_split or end_known_split:
        return "split"
    if start_loc.previous is not None and end_loc.previous is not None:
        return "clean"
    if len(text) <= fallback_max_cp:
        bounds = cached_bounds[0]
        if bounds is None:
            bounds = GraphemeBoundaries(text, revision_id)
            cached_bounds[0] = bounds
        if not bounds.is_boundary(start) or not bounds.is_boundary(end):
            return "split"
        return "clean"
    return "undetermined"


def refi_export_snapshot(
    session: ProjectSession,
    *,
    grapheme_fallback_max_cp: int = GRAPHEME_FALLBACK_MAX_CP,
) -> RefiExportSnapshot:
    """Read and verify the full REFI-QDA textual subset snapshot inside one read transaction."""
    store, _author = session_store(session)
    with store.read() as read:
        project = repo.get_project_info(read)
        authors = tuple(repo.list_authors(read))
        author_ids = frozenset(a.id for a in authors)
        _require_author(project.created_by, author_ids, entity="project_info", entity_id=project.id)
        _require_author(project.modified_by, author_ids, entity="project_info", entity_id=project.id)

        stored_documents = repo.list_documents(read)
        doc_ids = frozenset(d.id for d in stored_documents)
        rev_counts = _count_revisions_by_document(read)

        stored_codes = repo.list_codes(read)
        children_map = validated_children(stored_codes)
        code_by_id: dict[CodeId, Code] = {c.id: c for c in stored_codes}
        for code in stored_codes:
            _require_author(code.created_by, author_ids, entity="code", entity_id=code.id)
            _require_author(code.modified_by, author_ids, entity="code", entity_id=code.id)

        stored_memos = repo.list_memos(read)
        memo_order: dict[MemoId, int] = {m.id: idx for idx, m in enumerate(stored_memos)}
        for memo in stored_memos:
            _require_author(memo.created_by, author_ids, entity="memo", entity_id=memo.id)
            _require_author(memo.modified_by, author_ids, entity="memo", entity_id=memo.id)

        raw_links = repo.list_links_for_memos(read, [m.id for m in stored_memos]) if stored_memos else []
        doc_memo_links: dict[DocumentId, list[MemoId]] = {}
        quo_memo_links: dict[QuotationId, list[MemoId]] = {}
        code_memo_links: dict[CodeId, list[MemoId]] = {}
        memos_with_any_link: set[MemoId] = set()

        for link in raw_links:
            _require_author(link.created_by, author_ids, entity="memo_link", entity_id=link.memo_id)
            memos_with_any_link.add(link.memo_id)
            if link.document_id is not None:
                if link.document_id not in doc_ids:
                    raise IntegrityError(
                        ErrorCode.INVALID_STORED_RECORD,
                        entity_ids=(link.memo_id, link.document_id),
                        detail={"entity": "memo_link"},
                    )
                doc_memo_links.setdefault(link.document_id, []).append(link.memo_id)
            elif link.code_id is not None:
                if link.code_id not in code_by_id:
                    raise IntegrityError(
                        ErrorCode.INVALID_STORED_RECORD,
                        entity_ids=(link.memo_id, link.code_id),
                        detail={"entity": "memo_link"},
                    )
                code_memo_links.setdefault(link.code_id, []).append(link.memo_id)
            elif link.quotation_id is not None:
                quo_memo_links.setdefault(link.quotation_id, []).append(link.memo_id)

        def _ordered_notes(ids: list[MemoId] | None) -> tuple[MemoId, ...]:
            if not ids:
                return ()
            return tuple(sorted(ids, key=lambda mid: (memo_order[mid], mid)))

        codes_by_parent: dict[CodeId | None, tuple[RefiCode, ...]] = {
            parent_id: tuple(
                RefiCode(
                    code_id=c.id,
                    parent_id=c.parent_id,
                    name=c.name,
                    description=c.description,
                    color=c.color,
                    is_codable=c.is_codable,
                    note_ids=_ordered_notes(code_memo_links.get(c.id)),
                )
                for c in siblings
            )
            for parent_id, siblings in children_map.items()
        }

        exported_documents: list[RefiDocument] = []
        non_nfc_documents: list[DocumentId] = []
        split_cluster_quotations: list[QuotationId] = []
        undetermined_cluster_quotations: list[QuotationId] = []
        historical_revisions_omitted = 0
        historical_quotations_skipped = 0
        historical_codings_skipped = 0
        historical_memo_links_skipped = 0
        original_bytes_differ_from_canonical = 0
        docx_originals_omitted = 0
        seen_quotation_ids: set[QuotationId] = set()

        for doc in stored_documents:
            _require_author(doc.created_by, author_ids, entity="document", entity_id=doc.id)
            _require_author(doc.modified_by, author_ids, entity="document", entity_id=doc.id)

            current_rev = repo.get_current_revision(read, doc.id)
            if current_rev is None:
                raise IntegrityError(
                    ErrorCode.INVALID_STORED_RECORD,
                    entity_ids=(doc.id,),
                    detail={"entity": "document", "reason": "missing_revision"},
                )
            _verify_current_revision(doc.id, current_rev)

            total_revs = rev_counts.get(doc.id, 0)
            if total_revs < 1:  # pragma: no cover - get_current_revision above guarantees >= 1 row
                raise IntegrityError(
                    ErrorCode.INVALID_STORED_RECORD,
                    entity_ids=(doc.id,),
                    detail={"entity": "document", "reason": "missing_revision"},
                )
            historical_revisions_omitted += total_revs - 1

            # Preserve stored nfc_stable verbatim; never recompute it (UNICODE_CONTRACT §2a).
            if not current_rev.nfc_stable:
                non_nfc_documents.append(doc.id)
            if current_rev.had_bom or current_rev.eol_style in _DIFFERING_EOL_STYLES:
                original_bytes_differ_from_canonical += 1
            if current_rev.source_format == "docx":
                docx_originals_omitted += 1

            codings_by_quo: dict[QuotationId, list[Coding]] = {}
            for coding in repo.list_codings_for_document(read, doc.id):
                if coding.code_id not in code_by_id:  # pragma: no cover - foreign key guarantees code exists
                    raise IntegrityError(ErrorCode.REFERENCE_NOT_FOUND, entity_ids=(coding.id,))
                _require_author(coding.created_by, author_ids, entity="coding", entity_id=coding.id)
                codings_by_quo.setdefault(coding.quotation_id, []).append(coding)

            revisions_cache: dict[RevisionId, SourceRevision] = {current_rev.id: current_rev}
            grapheme_cache: list[GraphemeBoundaries | None] = [None]
            exported_quotations: list[RefiQuotation] = []

            for quotation in repo.list_quotations(read, doc.id):
                seen_quotation_ids.add(quotation.id)
                _require_author(quotation.created_by, author_ids, entity="quotation", entity_id=quotation.id)
                _require_author(quotation.modified_by, author_ids, entity="quotation", entity_id=quotation.id)
                anchor = quotation.anchor
                revision = revisions_cache.get(anchor.revision_id)
                if revision is None:
                    revision = repo.get_revision(read, anchor.revision_id)
                    if revision is None:  # pragma: no cover - composite FK guarantees revision exists
                        raise IntegrityError(
                            ErrorCode.REFERENCE_NOT_FOUND,
                            entity_ids=(quotation.id,),
                            detail={"entity": "source_revision"},
                        )
                    revisions_cache[anchor.revision_id] = revision
                if revision.document_id != doc.id:
                    raise IntegrityError(
                        ErrorCode.REVISION_MISMATCH,
                        entity_ids=(quotation.id,),
                        detail={"reason": "document_id"},
                    )
                if revision.text_sha256 != anchor.text_sha256:
                    raise IntegrityError(
                        ErrorCode.REVISION_MISMATCH,
                        entity_ids=(quotation.id,),
                        detail={"reason": "text_sha256"},
                    )
                if anchor.end > revision.cp_length:
                    raise IntegrityError(
                        ErrorCode.RANGE_OUT_OF_BOUNDS,
                        entity_ids=(quotation.id,),
                        detail={"end": anchor.end, "cp_length": revision.cp_length},
                    )
                if revision.text[anchor.start : anchor.end] != quotation.text_snapshot:
                    raise IntegrityError(ErrorCode.SNAPSHOT_MISMATCH, entity_ids=(quotation.id,))

                if anchor.revision_id != current_rev.id:
                    # Historical-revision quotation: never re-anchor; skip and report exact counts.
                    historical_quotations_skipped += 1
                    historical_codings_skipped += len(codings_by_quo.get(quotation.id, ()))
                    historical_memo_links_skipped += len(quo_memo_links.get(quotation.id, ()))
                    continue

                split_status = _check_quotation_grapheme_status(
                    current_rev.text,
                    current_rev.id,
                    anchor.start,
                    anchor.end,
                    grapheme_cache,
                    fallback_max_cp=grapheme_fallback_max_cp,
                )
                if split_status == "split":
                    split_cluster_quotations.append(quotation.id)
                elif split_status == "undetermined":
                    undetermined_cluster_quotations.append(quotation.id)

                applied = codings_by_quo.get(quotation.id, [])
                applied.sort(key=lambda c: (code_by_id[c.code_id].name, c.code_id, c.id))
                exported_quotations.append(
                    RefiQuotation(
                        quotation_id=quotation.id,
                        start=anchor.start,
                        end=anchor.end,
                        comment=quotation.comment,
                        created_at=quotation.created_at,
                        created_by=quotation.created_by,
                        modified_at=quotation.modified_at,
                        modified_by=quotation.modified_by,
                        codings=tuple(
                            RefiCoding(
                                coding_id=c.id,
                                code_id=c.code_id,
                                created_at=c.created_at,
                                created_by=c.created_by,
                            )
                            for c in applied
                        ),
                        note_ids=_ordered_notes(quo_memo_links.get(quotation.id)),
                    )
                )

            exported_documents.append(
                RefiDocument(
                    document_id=doc.id,
                    name=doc.name,
                    description=doc.description,
                    created_at=doc.created_at,
                    created_by=doc.created_by,
                    modified_at=doc.modified_at,
                    modified_by=doc.modified_by,
                    revision_id=current_rev.id,
                    revision_seq=current_rev.seq,
                    source_format=current_rev.source_format,
                    had_bom=current_rev.had_bom,
                    eol_style=current_rev.eol_style,
                    nfc_stable=current_rev.nfc_stable,
                    text=current_rev.text,
                    text_sha256=current_rev.text_sha256,
                    quotations=tuple(exported_quotations),
                    note_ids=_ordered_notes(doc_memo_links.get(doc.id)),
                )
            )

        for linked_quo_id, linking_memos in quo_memo_links.items():
            if linked_quo_id not in seen_quotation_ids:
                raise IntegrityError(
                    ErrorCode.INVALID_STORED_RECORD,
                    entity_ids=(linking_memos[0], linked_quo_id),
                    detail={"entity": "memo_link"},
                )

        # D7: count omitted document groups, memberships, attributes, and attribute values inside the same snapshot.
        groups_omitted = len(repo.list_document_groups(read))
        group_memberships_omitted = len(repo.list_group_memberships(read))
        attributes_omitted = len(repo.list_attributes(read))
        attribute_values_omitted = sum(repo.count_attribute_values(read).values())

    notes = tuple(
        RefiNote(
            memo_id=m.id,
            title=m.title,
            body=m.body,
            created_at=m.created_at,
            created_by=m.created_by,
            modified_at=m.modified_at,
            modified_by=m.modified_by,
        )
        for m in stored_memos
    )
    project_note_ids = tuple(m.id for m in stored_memos if m.id not in memos_with_any_link)

    return RefiExportSnapshot(
        project_id=project.id,
        project_name=project.name,
        project_description=project.description,
        project_created_at=project.created_at,
        project_created_by=project.created_by,
        project_modified_at=project.modified_at,
        project_modified_by=project.modified_by,
        authors=authors,
        codes_by_parent=MappingProxyType(codes_by_parent),
        code_count=len(stored_codes),
        documents=tuple(exported_documents),
        notes=notes,
        project_note_ids=project_note_ids,
        historical_revisions_omitted=historical_revisions_omitted,
        historical_quotations_skipped=historical_quotations_skipped,
        historical_codings_skipped=historical_codings_skipped,
        historical_memo_links_skipped=historical_memo_links_skipped,
        groups_omitted=groups_omitted,
        group_memberships_omitted=group_memberships_omitted,
        attributes_omitted=attributes_omitted,
        attribute_values_omitted=attribute_values_omitted,
        non_nfc_documents=tuple(non_nfc_documents),
        split_cluster_quotations=tuple(split_cluster_quotations),
        undetermined_cluster_quotations=tuple(undetermined_cluster_quotations),
        original_bytes_differ_from_canonical=original_bytes_differ_from_canonical,
        docx_originals_omitted=docx_originals_omitted,
    )
