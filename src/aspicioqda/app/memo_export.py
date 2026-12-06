"""Read-only export snapshot of analytic memos with verified linked evidence (Milestone A12 / A12.1; D5).

``memo_export_snapshot(session, memo_id=None)`` reads everything the Markdown memo export needs inside **one**
read transaction (``store.read()`` under ``PRAGMA query_only``). No write can commit in between, nothing is normalized,
trimmed, repaired or re-anchored, and all errors are strictly content-free (PRIVACY_SECURITY P3).

Modes:

- ``memo_id=None``: every memo of the project in deterministic ``(created_at, memo_id)`` order.
- ``memo_id=<MemoId>``: that single memo only; refuses a non-canonical id with
  ``ValidationError(CONSTRAINT_VIOLATION, field=memo_id, reason=id_format)`` and an unknown id with
  ``ValidationError(REFERENCE_NOT_FOUND, entity=memo)``.

Evidence verification (fail closed inside the same read transaction):

- **Linked documents:** resolved with their current revision metadata (id, ``seq``, ``text_sha256``).
- **Linked codes:** validates the **entire** stored code hierarchy via ``app.hierarchy.validated_children`` so any
  cycle or missing parent raises ``IntegrityError(INVALID_STORED_RECORD, reason=code_hierarchy)``; resolves the exact
  root-to-code name path.
- **Linked quotations:** loads each quotation's own immutable revision, verifies ``revision.document_id``,
  ``revision.text_sha256 == anchor.text_sha256`` (``REVISION_MISMATCH``), ``anchor.end <= revision.cp_length``
  (``RANGE_OUT_OF_BOUNDS``), and ``revision.text[anchor.start:anchor.end] == quotation.text_snapshot``
  (``SNAPSHOT_MISMATCH``), computes ``is_current_revision`` against ``MAX(seq)``, loads applied codes in
  ``(code_name, code_id, coding_id)`` order, and computes verified bounded surrounding context via
  ``text.context.context_window_verified(revision.text, anchor)``.
"""

from dataclasses import dataclass

from aspicioqda.app.exports import ExportCoding
from aspicioqda.app.hierarchy import validated_children
from aspicioqda.app.session import ProjectSession, session_store
from aspicioqda.domain.errors import ErrorCode, IntegrityError, ValidationError
from aspicioqda.domain.ids import AuthorId, CodeId, DocumentId, MemoId, ProjectId, QuotationId, RevisionId, parse_id
from aspicioqda.domain.offsets import CodePoint
from aspicioqda.domain.records import Code, Memo, MemoLink, SourceRevision
from aspicioqda.storage import repo
from aspicioqda.text.context import ContextSide, SplitStatus, context_window_verified


@dataclass(frozen=True, slots=True)
class ExportMemoDocumentLink:
    """A document linked to an exported memo, with current revision metadata."""

    document_id: DocumentId
    document_name: str
    current_revision_id: RevisionId
    current_revision_seq: int
    current_revision_text_sha256: str
    linked_at: str
    linked_by: AuthorId
    linked_by_name: str


@dataclass(frozen=True, slots=True)
class ExportMemoQuotationLink:
    """A quotation linked to an exported memo, with verified snapshot, applied codes, and bounded context."""

    quotation_id: QuotationId
    document_id: DocumentId
    document_name: str
    revision_id: RevisionId
    revision_seq: int
    is_current_revision: bool
    revision_text_sha256: str
    start: CodePoint
    end: CodePoint
    text_snapshot: str
    comment: str
    created_at: str
    created_by: AuthorId
    created_by_name: str
    codings: tuple[ExportCoding, ...]
    before: ContextSide
    after: ContextSide
    start_split: SplitStatus
    end_split: SplitStatus
    linked_at: str
    linked_by: AuthorId
    linked_by_name: str


@dataclass(frozen=True, slots=True)
class ExportMemoCodeLink:
    """A code linked to an exported memo, with validated root-to-code path and metadata."""

    code_id: CodeId
    code_name: str
    path: tuple[str, ...]
    color: str | None
    is_codable: bool
    linked_at: str
    linked_by: AuthorId
    linked_by_name: str


@dataclass(frozen=True, slots=True)
class ExportMemo:
    """One memo with its verbatim title, body, authorship metadata, and verified linked evidence."""

    memo_id: MemoId
    title: str
    body: str
    created_at: str
    created_by: AuthorId
    created_by_name: str
    modified_at: str
    modified_by: AuthorId
    modified_by_name: str
    documents: tuple[ExportMemoDocumentLink, ...]
    quotations: tuple[ExportMemoQuotationLink, ...]
    codes: tuple[ExportMemoCodeLink, ...]

    @property
    def total_links(self) -> int:
        return len(self.documents) + len(self.quotations) + len(self.codes)

    @property
    def is_project_memo(self) -> bool:
        return self.total_links == 0


@dataclass(frozen=True, slots=True)
class MemoExport:
    """One consistent snapshot of exported memo(s) and their verified linked evidence."""

    project_id: ProjectId
    project_name: str
    project_description: str
    single_memo: bool
    memos: tuple[ExportMemo, ...]

    @property
    def memo_count(self) -> int:
        return len(self.memos)

    @property
    def project_memo_count(self) -> int:
        return sum(1 for m in self.memos if m.is_project_memo)

    @property
    def linked_memo_count(self) -> int:
        return sum(1 for m in self.memos if not m.is_project_memo)

    @property
    def document_link_count(self) -> int:
        return sum(len(m.documents) for m in self.memos)

    @property
    def quotation_link_count(self) -> int:
        return sum(len(m.quotations) for m in self.memos)

    @property
    def code_link_count(self) -> int:
        return sum(len(m.codes) for m in self.memos)


def _canonical_memo_id(memo_id: MemoId) -> MemoId:
    try:
        canonical = parse_id(memo_id) if type(memo_id) is str else None
    except ValueError:
        canonical = None
    if canonical is None or canonical != memo_id:
        raise ValidationError(ErrorCode.CONSTRAINT_VIOLATION, detail={"field": "memo_id", "reason": "id_format"})
    return memo_id


def _code_path(code: Code, by_id: dict[CodeId, Code]) -> tuple[str, ...]:
    names: list[str] = []
    current: Code | None = code
    while current is not None:
        names.append(current.name)
        current = None if current.parent_id is None else by_id[current.parent_id]
    names.reverse()
    return tuple(names)


def memo_export_snapshot(session: ProjectSession, memo_id: MemoId | None = None) -> MemoExport:
    """Read one memo or all memos with verified linked evidence inside one read transaction."""
    target_id = None if memo_id is None else _canonical_memo_id(memo_id)
    store, _author = session_store(session)
    with store.read() as read:
        project = repo.get_project_info(read)
        authors = {a.id: a.display_name for a in repo.list_authors(read)}

        stored_memos: list[Memo]
        raw_links: list[MemoLink]
        if target_id is not None:
            stored = repo.get_memo(read, target_id)
            if stored is None:
                raise ValidationError(ErrorCode.REFERENCE_NOT_FOUND, entity_ids=(target_id,), detail={"entity": "memo"})
            stored_memos = [stored]
            raw_links = repo.list_links_for_memo(read, target_id)
        else:
            stored_memos = repo.list_memos(read)
            raw_links = repo.list_links_for_memos(read, [m.id for m in stored_memos]) if stored_memos else []

        links_by_memo: dict[MemoId, list[MemoLink]] = {m.id: [] for m in stored_memos}
        all_doc_link_ids: list[DocumentId] = []
        all_quo_link_ids: list[QuotationId] = []
        all_code_link_ids: list[CodeId] = []
        for link in raw_links:
            links_by_memo.setdefault(link.memo_id, []).append(link)
            if link.document_id is not None:
                all_doc_link_ids.append(link.document_id)
            elif link.quotation_id is not None:
                all_quo_link_ids.append(link.quotation_id)
            elif link.code_id is not None:
                all_code_link_ids.append(link.code_id)

        # Documents & current revision metadata
        doc_order: dict[DocumentId, int] = {}
        doc_names: dict[DocumentId, str] = {}
        doc_current_metas: dict[DocumentId, repo.CurrentRevisionMeta] = {}
        if all_doc_link_ids or all_quo_link_ids:
            all_docs = repo.list_documents(read)
            doc_order = {doc.id: pos for pos, doc in enumerate(all_docs)}
            doc_names = {doc.id: doc.name for doc in all_docs}
        if all_doc_link_ids:
            doc_current_metas = repo.list_current_revision_metas(read, all_doc_link_ids)

        # Codes & fail-closed hierarchy validation
        code_order: dict[CodeId, int] = {}
        code_by_id: dict[CodeId, Code] = {}
        code_paths: dict[CodeId, tuple[str, ...]] = {}
        if all_code_link_ids or all_quo_link_ids:
            all_codes = repo.list_codes(read)
            code_order = {c.id: pos for pos, c in enumerate(all_codes)}
            code_by_id = {c.id: c for c in all_codes}
            if all_code_link_ids:
                validated_children(all_codes)
                for cid in dict.fromkeys(all_code_link_ids):
                    code = code_by_id.get(cid)
                    if code is None:
                        raise IntegrityError(
                            ErrorCode.INVALID_STORED_RECORD, entity_ids=(cid,), detail={"entity": "memo_link"}
                        )
                    code_paths[cid] = _code_path(code, code_by_id)

        # Linked quotations: verify snapshot, hash, current revision, applied codes, and bounded context
        quo_data: dict[
            QuotationId,
            tuple[
                DocumentId,
                str,
                RevisionId,
                int,
                bool,
                str,
                CodePoint,
                CodePoint,
                str,
                str,
                str,
                AuthorId,
                str,
                tuple[ExportCoding, ...],
                ContextSide,
                ContextSide,
                SplitStatus,
                SplitStatus,
            ],
        ] = {}
        if all_quo_link_ids:
            distinct_quo_ids = list(dict.fromkeys(all_quo_link_ids))
            quotations = {q.id: q for q in repo.list_quotations_by_ids(read, distinct_quo_ids)}
            current_seqs = repo.list_current_revision_seqs(read, [q.document_id for q in quotations.values()])
            codings_by_quo: dict[QuotationId, list[ExportCoding]] = {}
            for coding in repo.list_codings_for_quotations(read, distinct_quo_ids):
                code = code_by_id.get(coding.code_id)
                if code is None:  # pragma: no cover - foreign key guarantees code exists
                    raise IntegrityError(ErrorCode.REFERENCE_NOT_FOUND, entity_ids=(coding.id,))
                codings_by_quo.setdefault(coding.quotation_id, []).append(
                    ExportCoding(
                        coding.id,
                        code.id,
                        code.name,
                        coding.created_at,
                        coding.created_by,
                        authors[coding.created_by],
                    )
                )
            revisions: dict[RevisionId, SourceRevision] = {}
            for qid in distinct_quo_ids:
                quotation = quotations.get(qid)
                if quotation is None or quotation.document_id not in doc_names:
                    raise IntegrityError(
                        ErrorCode.INVALID_STORED_RECORD, entity_ids=(qid,), detail={"entity": "memo_link"}
                    )
                anchor = quotation.anchor
                revision = revisions.get(anchor.revision_id)
                if revision is None:
                    revision = repo.get_revision(read, anchor.revision_id)
                    if revision is None:  # pragma: no cover - foreign key guarantees revision exists
                        raise IntegrityError(
                            ErrorCode.REFERENCE_NOT_FOUND,
                            entity_ids=(quotation.id,),
                            detail={"entity": "source_revision"},
                        )
                    revisions[anchor.revision_id] = revision
                if revision.document_id != quotation.document_id:
                    raise IntegrityError(
                        ErrorCode.REVISION_MISMATCH, entity_ids=(quotation.id,), detail={"reason": "document_id"}
                    )
                if revision.text_sha256 != anchor.text_sha256:
                    raise IntegrityError(
                        ErrorCode.REVISION_MISMATCH, entity_ids=(quotation.id,), detail={"reason": "text_sha256"}
                    )
                if anchor.end > revision.cp_length:
                    raise IntegrityError(
                        ErrorCode.RANGE_OUT_OF_BOUNDS,
                        entity_ids=(quotation.id,),
                        detail={"end": anchor.end, "cp_length": revision.cp_length},
                    )
                if revision.text[anchor.start : anchor.end] != quotation.text_snapshot:
                    raise IntegrityError(ErrorCode.SNAPSHOT_MISMATCH, entity_ids=(quotation.id,))
                current_seq = current_seqs.get(quotation.document_id)
                if current_seq is None or current_seq < revision.seq:
                    raise IntegrityError(
                        ErrorCode.INVALID_STORED_RECORD,
                        entity_ids=(quotation.id,),
                        detail={"entity": "source_revision"},
                    )
                applied = codings_by_quo.get(quotation.id, [])
                applied.sort(key=lambda c: (c.code_name, c.code_id, c.coding_id))
                window = context_window_verified(revision.text, anchor)
                quo_data[quotation.id] = (
                    quotation.document_id,
                    doc_names[quotation.document_id],
                    revision.id,
                    revision.seq,
                    revision.seq == current_seq,
                    revision.text_sha256,
                    anchor.start,
                    anchor.end,
                    quotation.text_snapshot,
                    quotation.comment,
                    quotation.created_at,
                    quotation.created_by,
                    authors[quotation.created_by],
                    tuple(applied),
                    window.before,
                    window.after,
                    window.start_split,
                    window.end_split,
                )

        # Assemble ExportMemo DTOs in deterministic order
        exported_memos: list[ExportMemo] = []
        for memo in stored_memos:
            memo_links = links_by_memo.get(memo.id, [])
            doc_items: list[ExportMemoDocumentLink] = []
            quo_items: list[ExportMemoQuotationLink] = []
            code_items: list[ExportMemoCodeLink] = []
            for link in memo_links:
                if link.document_id is not None:
                    meta = doc_current_metas.get(link.document_id)
                    if link.document_id not in doc_names or meta is None:
                        raise IntegrityError(
                            ErrorCode.INVALID_STORED_RECORD,
                            entity_ids=(memo.id, link.document_id),
                            detail={"entity": "memo_link"},
                        )
                    doc_items.append(
                        ExportMemoDocumentLink(
                            document_id=link.document_id,
                            document_name=doc_names[link.document_id],
                            current_revision_id=meta.revision_id,
                            current_revision_seq=meta.seq,
                            current_revision_text_sha256=meta.text_sha256,
                            linked_at=link.created_at,
                            linked_by=link.created_by,
                            linked_by_name=authors[link.created_by],
                        )
                    )
                elif link.quotation_id is not None:
                    info = quo_data.get(link.quotation_id)
                    if info is None:  # pragma: no cover - verified above
                        raise IntegrityError(
                            ErrorCode.INVALID_STORED_RECORD,
                            entity_ids=(memo.id, link.quotation_id),
                            detail={"entity": "memo_link"},
                        )
                    quo_items.append(
                        ExportMemoQuotationLink(
                            quotation_id=link.quotation_id,
                            document_id=info[0],
                            document_name=info[1],
                            revision_id=info[2],
                            revision_seq=info[3],
                            is_current_revision=info[4],
                            revision_text_sha256=info[5],
                            start=info[6],
                            end=info[7],
                            text_snapshot=info[8],
                            comment=info[9],
                            created_at=info[10],
                            created_by=info[11],
                            created_by_name=info[12],
                            codings=info[13],
                            before=info[14],
                            after=info[15],
                            start_split=info[16],
                            end_split=info[17],
                            linked_at=link.created_at,
                            linked_by=link.created_by,
                            linked_by_name=authors[link.created_by],
                        )
                    )
                elif link.code_id is not None:
                    code = code_by_id.get(link.code_id)
                    if code is None:  # pragma: no cover - verified above
                        raise IntegrityError(
                            ErrorCode.INVALID_STORED_RECORD,
                            entity_ids=(memo.id, link.code_id),
                            detail={"entity": "memo_link"},
                        )
                    code_items.append(
                        ExportMemoCodeLink(
                            code_id=code.id,
                            code_name=code.name,
                            path=code_paths[code.id],
                            color=code.color,
                            is_codable=code.is_codable,
                            linked_at=link.created_at,
                            linked_by=link.created_by,
                            linked_by_name=authors[link.created_by],
                        )
                    )
            doc_items.sort(key=lambda item: (doc_order[item.document_id], item.document_id))
            quo_items.sort(
                key=lambda item: (
                    doc_order[item.document_id],
                    item.document_id,
                    item.start,
                    item.end,
                    item.quotation_id,
                )
            )
            code_items.sort(key=lambda item: (code_order[item.code_id], item.code_id))
            exported_memos.append(
                ExportMemo(
                    memo_id=memo.id,
                    title=memo.title,
                    body=memo.body,
                    created_at=memo.created_at,
                    created_by=memo.created_by,
                    created_by_name=authors[memo.created_by],
                    modified_at=memo.modified_at,
                    modified_by=memo.modified_by,
                    modified_by_name=authors[memo.modified_by],
                    documents=tuple(doc_items),
                    quotations=tuple(quo_items),
                    codes=tuple(code_items),
                )
            )

    return MemoExport(
        project_id=project.id,
        project_name=project.name,
        project_description=project.description,
        single_memo=target_id is not None,
        memos=tuple(exported_memos),
    )
