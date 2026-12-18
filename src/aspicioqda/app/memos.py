"""Analytic memos, memo links and evidence navigation: queries and commands (Stage A8.2; schema v3).

A memo holds analytic writing (title and optional body, stored verbatim with no trimming or Unicode normalization)
and may link to any number of documents, quotations and codes (an unlinked memo is a project memo; DATA_MODEL §1).
Titles are not unique (ADR-006). Deleting a memo removes only its ``memo_link`` rows (``ON DELETE CASCADE``) and never
touches documents, revisions, quotations or codes; unlinking removes only that single ``memo_link`` row and preserves
both the memo and its target. Linking or unlinking never modifies ``memo.modified_at``.

**Queries** each run in **one** read transaction (``PRAGMA query_only``), with batch loading (zero N+1 queries) and
deterministic ordering:

- ``list_memos``: all memos by creation time then id (the UI sorts by Spanish collation in A8.3), with per-target-kind
  link counts computed in one aggregate SQL query;
- ``get_memo``: one memo and all its resolved links (ordered by target kind then target listing/position order), using
  metadata-only revision sequence queries for quotation links (never loading revision text or re-anchoring);
- ``memos_for_target``: verifies the target exists and lists every memo linked to it by creation time then id;
- ``resolve_memo_evidence``: verifies the memo and the specific ``memo_link`` row exist and resolves the target by ID
  (never by text search) inside one read transaction: document metadata, fail-closed validated code hierarchy path
  (``app.hierarchy``), or full verified quotation context via ``app.context.quotation_context_in_read`` (with
  ``can_jump_to_document == context.is_current_revision`` so historical revisions still return verified context with
  zero re-anchoring).

**Commands** each validate inputs, check the caller's view before any backup, and write in exactly one
``BEGIN IMMEDIATE`` transaction through the single writer (ARCHITECTURE §3):

- ``create_memo``: validates title and body (``domain.memos``); if ``initial_link`` is given, inserts both memo and link
  atomically in one transaction (missing target rolls back cleanly with no orphan memo). Purely additive -> no backup;
- ``edit_memo``: checks caller's view (title, body, modification time) before backup; no-op writes nothing and takes no
  backup; actual change takes the mandatory pre-destructive backup first; links untouched;
- ``delete_memo``: checks caller's view (title, body, modification time, links and exact link count) before backup;
  takes the mandatory pre-destructive backup first; re-checks inside the transaction and verifies exact cascade count;
- ``link_memo``: verifies memo and target exist, refuses duplicate link (``DUPLICATE_ENTITY``). Purely additive -> no
  backup;
- ``unlink_memo``: verifies memo and link exist before backup; takes the mandatory pre-destructive backup first;
  deletes only that single ``memo_link`` row.

Errors carry entity ids, field names and reason tokens only, never titles, bodies, names or corpus text
(PRIVACY_SECURITY P3). Qt-free.
"""

from dataclasses import dataclass, replace
from typing import Literal

from aspicioqda.app.context import QuotationContext, quotation_context_in_read
from aspicioqda.app.hierarchy import validated_children
from aspicioqda.app.queries import display_numbering
from aspicioqda.app.session import BackupOutcome, ProjectSession, session_store
from aspicioqda.domain.errors import ErrorCode, IntegrityError, StorageError, ValidationError
from aspicioqda.domain.ids import AuthorId, CodeId, DocumentId, MemoId, QuotationId, RevisionId, new_id, parse_id
from aspicioqda.domain.memos import check_memo_body, check_memo_title
from aspicioqda.domain.offsets import CpRange
from aspicioqda.domain.records import Code, Memo, MemoLink, MemoTargetKind, Timestamp, utc_now
from aspicioqda.storage import repo
from aspicioqda.storage.repo import Reader

# --- value objects and DTOs -----------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class MemoTarget:
    """A typed reference to one memo-linkable entity: document, quotation or code."""

    kind: MemoTargetKind
    target_id: DocumentId | QuotationId | CodeId

    def __post_init__(self) -> None:
        if self.kind not in ("document", "quotation", "code"):
            raise ValidationError(ErrorCode.CONSTRAINT_VIOLATION, detail={"field": "target_kind", "reason": "unknown"})
        _canonical_id(self.target_id, f"{self.kind}_id")

    @classmethod
    def document(cls, document_id: DocumentId) -> MemoTarget:
        return cls("document", _canonical_id(document_id, "document_id"))

    @classmethod
    def quotation(cls, quotation_id: QuotationId) -> MemoTarget:
        return cls("quotation", _canonical_id(quotation_id, "quotation_id"))

    @classmethod
    def code(cls, code_id: CodeId) -> MemoTarget:
        return cls("code", _canonical_id(code_id, "code_id"))


@dataclass(frozen=True, slots=True)
class MemoSummary:
    """One memo in the memos list, with per-kind link counts read in the same transaction."""

    memo_id: MemoId
    title: str
    created_at: str
    created_by: AuthorId
    modified_at: str
    modified_by: AuthorId
    document_links: int
    quotation_links: int
    code_links: int

    @property
    def total_links(self) -> int:
        return self.document_links + self.quotation_links + self.code_links

    @property
    def is_project_memo(self) -> bool:
        return self.total_links == 0


@dataclass(frozen=True, slots=True)
class DocumentMemoLink:
    """A memo link pointing to a document, with its resolved name."""

    document_id: DocumentId
    document_name: str
    created_at: str
    created_by: AuthorId

    @property
    def target_kind(self) -> Literal["document"]:
        return "document"

    @property
    def target_id(self) -> DocumentId:
        return self.document_id

    @property
    def target(self) -> MemoTarget:
        return MemoTarget("document", self.document_id)


@dataclass(frozen=True, slots=True)
class QuotationMemoLink:
    """A memo link pointing to a quotation, with its typed anchor and metadata-only revision status."""

    quotation_id: QuotationId
    document_id: DocumentId
    document_name: str
    anchor: CpRange
    text_snapshot: str
    revision_seq: int
    is_current_revision: bool
    created_at: str
    created_by: AuthorId
    #: Issue #11: deterministic 1-based display numbers derived from existing order (never stored).
    document_number: int = 0
    quotation_number: int = 0

    @property
    def target_kind(self) -> Literal["quotation"]:
        return "quotation"

    @property
    def target_id(self) -> QuotationId:
        return self.quotation_id

    @property
    def target(self) -> MemoTarget:
        return MemoTarget("quotation", self.quotation_id)


@dataclass(frozen=True, slots=True)
class CodeMemoLink:
    """A memo link pointing to a code, with its resolved metadata."""

    code_id: CodeId
    code_name: str
    code_color: str | None
    is_codable: bool
    created_at: str
    created_by: AuthorId

    @property
    def target_kind(self) -> Literal["code"]:
        return "code"

    @property
    def target_id(self) -> CodeId:
        return self.code_id

    @property
    def target(self) -> MemoTarget:
        return MemoTarget("code", self.code_id)


type MemoLinkView = DocumentMemoLink | QuotationMemoLink | CodeMemoLink


@dataclass(frozen=True, slots=True)
class MemoDetail:
    """One memo as stored with all its resolved links: the caller's view checked by edit and delete commands."""

    memo_id: MemoId
    title: str
    body: str
    created_at: str
    created_by: AuthorId
    modified_at: str
    modified_by: AuthorId
    links: tuple[MemoLinkView, ...]

    @property
    def is_project_memo(self) -> bool:
        return not self.links


@dataclass(frozen=True, slots=True)
class DocumentEvidence:
    """Resolved navigation target for a document linked to a memo."""

    document_id: DocumentId
    name: str
    current_revision_id: RevisionId
    current_seq: int


@dataclass(frozen=True, slots=True)
class CodeEvidence:
    """Resolved navigation target for a code linked to a memo, with its root-to-code name path."""

    code_id: CodeId
    name: str
    path: tuple[str, ...]
    color: str | None
    is_codable: bool


@dataclass(frozen=True, slots=True)
class QuotationEvidence:
    """Resolved navigation target for a quotation linked to a memo, with verified context."""

    document_name: str
    context: QuotationContext
    can_jump_to_document: bool


type ResolvedEvidence = DocumentEvidence | CodeEvidence | QuotationEvidence


@dataclass(frozen=True, slots=True)
class MemoChange:
    """A memo edit outcome (content-free): whether anything changed and the backup used (if any)."""

    memo_id: MemoId
    changed: bool
    backup: BackupOutcome | None


@dataclass(frozen=True, slots=True)
class MemoDeletion:
    """A memo deletion outcome: how many links cascaded (targets are preserved), and the backup used."""

    memo_id: MemoId
    removed_links: int
    backup: BackupOutcome


@dataclass(frozen=True, slots=True)
class MemoLinkResult:
    """A memo link creation outcome (content-free)."""

    memo_id: MemoId
    target: MemoTarget


@dataclass(frozen=True, slots=True)
class MemoUnlinkResult:
    """A memo unlink outcome (content-free), with the mandatory pre-change backup used."""

    memo_id: MemoId
    target: MemoTarget
    backup: BackupOutcome


# --- queries --------------------------------------------------------------------------------------------------------


def list_memos(session: ProjectSession) -> tuple[MemoSummary, ...]:
    """Every memo in creation order (then id) with per-kind link counts, read in one read transaction."""
    store, _author = session_store(session)
    with store.read() as read:
        counts = repo.count_memo_links_by_memo(read)
        return tuple(_summary(memo, counts.get(memo.id)) for memo in repo.list_memos(read))


def get_memo(session: ProjectSession, memo_id: MemoId) -> MemoDetail:
    """One memo with its resolved links in deterministic order, read in one read transaction.

    Unknown ``memo_id`` raises ``ValidationError(REFERENCE_NOT_FOUND, entity=memo)``. Quotation links carry their
    typed ``CpRange`` and metadata-only revision status (no revision text is loaded and nothing is re-anchored).
    """
    memo_id = _canonical_id(memo_id, "memo_id")
    store, _author = session_store(session)
    with store.read() as read:
        stored = repo.get_memo(read, memo_id)
        if stored is None:
            raise ValidationError(ErrorCode.REFERENCE_NOT_FOUND, entity_ids=(memo_id,), detail={"entity": "memo"})
        raw_links = repo.list_links_for_memo(read, memo_id)
        links = _resolve_link_views(read, memo_id, raw_links)
    return MemoDetail(
        stored.id,
        stored.title,
        stored.body,
        stored.created_at,
        stored.created_by,
        stored.modified_at,
        stored.modified_by,
        links,
    )


def memos_for_target(session: ProjectSession, target: MemoTarget) -> tuple[MemoSummary, ...]:
    """Every memo linked to ``target`` in creation order (then id), read in one read transaction.

    Refuses an unknown target with ``ValidationError(REFERENCE_NOT_FOUND, entity=target.kind)``.
    """
    target = _require_target(target)
    store, _author = session_store(session)
    with store.read() as read:
        _require_target_exists(read, target)
        memos = repo.list_memos_for_target(read, target.kind, target.target_id)
        counts = repo.count_memo_links_by_memo(read) if memos else {}
        return tuple(_summary(memo, counts.get(memo.id)) for memo in memos)


def resolve_memo_evidence(session: ProjectSession, memo_id: MemoId, target: MemoTarget) -> ResolvedEvidence:
    """Resolve one linked evidence target of ``memo_id`` by ID in a single read transaction.

    Verifies that ``memo_id`` exists and that ``(memo_id, target)`` is stored in ``memo_link`` before resolving:

    - document -> ``DocumentEvidence`` (metadata only);
    - code -> validates the entire stored code hierarchy via ``app.hierarchy`` (fail-closed ``IntegrityError`` on any
      cycle, missing parent or unreachable code) and returns ``CodeEvidence`` with root-to-code ``path``;
    - quotation -> delegates to ``quotation_context_in_read`` in the same read transaction and returns
      ``QuotationEvidence`` with ``can_jump_to_document == context.is_current_revision``.
    """
    memo_id = _canonical_id(memo_id, "memo_id")
    target = _require_target(target)
    store, _author = session_store(session)
    with store.read() as read:
        if repo.get_memo(read, memo_id) is None:
            raise ValidationError(ErrorCode.REFERENCE_NOT_FOUND, entity_ids=(memo_id,), detail={"entity": "memo"})
        if not repo.memo_link_exists(read, memo_id, target.kind, target.target_id):
            raise ValidationError(
                ErrorCode.REFERENCE_NOT_FOUND,
                entity_ids=(memo_id, target.target_id),
                detail={"entity": "memo_link"},
            )
        if target.kind == "document":
            return _resolve_document_evidence(read, DocumentId(target.target_id))
        if target.kind == "code":
            return _resolve_code_evidence(read, CodeId(target.target_id))
        return _resolve_quotation_evidence(read, QuotationId(target.target_id))


# --- commands -------------------------------------------------------------------------------------------------------


def create_memo(
    session: ProjectSession, title: str, body: str = "", *, initial_link: MemoTarget | None = None
) -> MemoId:
    """Create a memo (optionally linked atomically to ``initial_link`` in the same transaction).

    Validates ``title`` and ``body`` via ``domain.memos`` (verbatim, no trimming or Unicode normalization). Purely
    additive: takes no pre-change backup. If ``initial_link`` names a missing target, the transaction rolls back so no
    orphan memo is created.
    """
    check_memo_title(title)
    check_memo_body(body)
    target = None if initial_link is None else _require_target(initial_link)
    store, author = session_store(session)
    now = utc_now()
    memo = Memo(MemoId(new_id()), title, body, now, author, now, author)
    link = None if target is None else _build_link(memo.id, target, now, author)
    with store.transaction() as tx:
        repo.insert_memo(tx, memo)
        if link is not None:
            repo.insert_memo_link(tx, link)
    return memo.id


def edit_memo(session: ProjectSession, memo_id: MemoId, *, expected: MemoDetail, title: str, body: str) -> MemoChange:
    """Edit a memo's title and body. Links are untouched.

    Refuses a stale ``expected`` view (``REFERENCE_NOT_FOUND``, ``entity=memo``, ``reason=changed``) before any backup
    or write. A no-op returns ``MemoChange(memo_id, changed=False, backup=None)`` without taking a backup or opening a
    write transaction. An actual change takes the mandatory pre-destructive backup first and re-checks
    ``expected_modified_at`` inside the single write transaction.
    """
    memo_id = _canonical_id(memo_id, "memo_id")
    check_memo_title(title)
    check_memo_body(body)
    _require_detail(expected)
    store, author = session_store(session)
    with store.read() as read:
        stored = repo.get_memo(read, memo_id)
        if (
            stored is None
            or expected.memo_id != memo_id
            or (stored.title, stored.body, stored.modified_at) != (expected.title, expected.body, expected.modified_at)
        ):
            raise _changed(memo_id)
        if (stored.title, stored.body) == (title, body):
            return MemoChange(memo_id, False, None)
        updated = replace(stored, title=title, body=body, modified_at=utc_now(), modified_by=author)
        repo.check_memo_change(read, updated)
    backup = _backup(session)
    with store.transaction() as tx:
        repo.update_memo(tx, updated, expected_modified_at=stored.modified_at)
    return MemoChange(memo_id, True, backup)


def delete_memo(session: ProjectSession, memo_id: MemoId, *, expected: MemoDetail) -> MemoDeletion:
    """Delete a memo and cascade only its ``memo_link`` rows (documents, quotations and codes are preserved).

    Refuses a stale ``expected`` view (title, body, modification time, link set or link count) before taking a backup
    (``REFERENCE_NOT_FOUND``, ``entity=memo``, ``reason=changed``), takes the mandatory pre-destructive backup first,
    then re-checks state and link count inside the single write transaction.
    """
    memo_id = _canonical_id(memo_id, "memo_id")
    _require_detail(expected)
    store, _author = session_store(session)
    expected_targets = {(link.target_kind, link.target_id) for link in expected.links}
    with store.read() as read:
        stored = repo.get_memo(read, memo_id)
        stored_links = repo.list_links_for_memo(read, memo_id) if stored is not None else []
        stored_targets = {(link.target_kind, link.target_id) for link in stored_links}
        if (
            stored is None
            or expected.memo_id != memo_id
            or (stored.title, stored.body, stored.modified_at) != (expected.title, expected.body, expected.modified_at)
            or len(stored_links) != len(expected.links)
            or stored_targets != expected_targets
        ):
            raise _changed(memo_id)
    backup = _backup(session)
    with store.transaction() as tx:
        removed = repo.delete_memo(
            tx, memo_id, expected_modified_at=stored.modified_at, expected_links=len(expected.links)
        )
    return MemoDeletion(memo_id, removed, backup)


def link_memo(session: ProjectSession, memo_id: MemoId, target: MemoTarget) -> MemoLinkResult:
    """Link an existing memo to an existing document, quotation or code.

    Purely additive: takes no backup and does not change ``memo.modified_at``. Duplicate links raise
    ``ValidationError(DUPLICATE_ENTITY, entity=memo_link)``.
    """
    memo_id = _canonical_id(memo_id, "memo_id")
    target = _require_target(target)
    store, author = session_store(session)
    link = _build_link(memo_id, target, utc_now(), author)
    with store.transaction() as tx:
        repo.insert_memo_link(tx, link)
    return MemoLinkResult(memo_id, target)


def unlink_memo(session: ProjectSession, memo_id: MemoId, target: MemoTarget) -> MemoUnlinkResult:
    """Remove only the single ``memo_link`` row joining ``memo_id`` to ``target``.

    Verifies that both the memo and the link exist before taking the mandatory pre-destructive backup. Preserves both
    the memo and the target entity, and does not change ``memo.modified_at``.
    """
    memo_id = _canonical_id(memo_id, "memo_id")
    target = _require_target(target)
    store, _author = session_store(session)
    with store.read() as read:
        if repo.get_memo(read, memo_id) is None:
            raise ValidationError(ErrorCode.REFERENCE_NOT_FOUND, entity_ids=(memo_id,), detail={"entity": "memo"})
        if not repo.memo_link_exists(read, memo_id, target.kind, target.target_id):
            raise ValidationError(
                ErrorCode.REFERENCE_NOT_FOUND,
                entity_ids=(memo_id, target.target_id),
                detail={"entity": "memo_link"},
            )
    backup = _backup(session)
    with store.transaction() as tx:
        repo.delete_memo_link(tx, memo_id, target.kind, target.target_id)
    return MemoUnlinkResult(memo_id, target, backup)


# --- helpers --------------------------------------------------------------------------------------------------------


def _summary(memo: Memo, counts: repo.MemoLinkCounts | None) -> MemoSummary:
    docs = 0 if counts is None else counts.documents
    quos = 0 if counts is None else counts.quotations
    codes = 0 if counts is None else counts.codes
    return MemoSummary(
        memo.id,
        memo.title,
        memo.created_at,
        memo.created_by,
        memo.modified_at,
        memo.modified_by,
        docs,
        quos,
        codes,
    )


def _resolve_link_views(read: Reader, memo_id: MemoId, raw_links: list[MemoLink]) -> tuple[MemoLinkView, ...]:
    if not raw_links:
        return ()
    doc_links = [link for link in raw_links if link.document_id is not None]
    quo_links = [link for link in raw_links if link.quotation_id is not None]
    code_links = [link for link in raw_links if link.code_id is not None]

    doc_order: dict[DocumentId, int] = {}
    doc_names: dict[DocumentId, str] = {}
    if doc_links or quo_links:
        documents = repo.list_documents(read)
        doc_order = {doc.id: pos for pos, doc in enumerate(documents)}
        doc_names = {doc.id: doc.name for doc in documents}

    resolved_docs: list[DocumentMemoLink] = []
    for link in doc_links:
        assert link.document_id is not None
        if link.document_id not in doc_names:
            raise IntegrityError(
                ErrorCode.INVALID_STORED_RECORD, entity_ids=(memo_id, link.document_id), detail={"entity": "memo_link"}
            )
        resolved_docs.append(
            DocumentMemoLink(link.document_id, doc_names[link.document_id], link.created_at, link.created_by)
        )
    resolved_docs.sort(key=lambda item: (doc_order[item.document_id], item.document_id))

    resolved_quos: list[QuotationMemoLink] = []
    if quo_links:
        quo_ids = [link.quotation_id for link in quo_links if link.quotation_id is not None]
        quotations = {q.id: q for q in repo.list_quotations_by_ids(read, quo_ids)}
        rev_seqs = repo.list_revision_seqs(read, [q.anchor.revision_id for q in quotations.values()])
        current_seqs = repo.list_current_revision_seqs(read, [q.document_id for q in quotations.values()])
        document_numbers, quotation_numbers = display_numbering(read)
        for link in quo_links:
            assert link.quotation_id is not None
            quotation = quotations.get(link.quotation_id)
            if quotation is None or quotation.document_id not in doc_names:
                raise IntegrityError(
                    ErrorCode.INVALID_STORED_RECORD,
                    entity_ids=(memo_id, link.quotation_id),
                    detail={"entity": "memo_link"},
                )
            rev_seq = rev_seqs.get(quotation.anchor.revision_id)
            current_seq = current_seqs.get(quotation.document_id)
            if rev_seq is None or current_seq is None or current_seq < rev_seq:
                raise IntegrityError(
                    ErrorCode.INVALID_STORED_RECORD,
                    entity_ids=(memo_id, quotation.id),
                    detail={"entity": "source_revision"},
                )
            resolved_quos.append(
                QuotationMemoLink(
                    quotation.id,
                    quotation.document_id,
                    doc_names[quotation.document_id],
                    quotation.anchor,
                    quotation.text_snapshot,
                    rev_seq,
                    rev_seq == current_seq,
                    link.created_at,
                    link.created_by,
                    document_numbers.get(quotation.document_id, 0),
                    quotation_numbers.get(quotation.id, 0),
                )
            )
        resolved_quos.sort(
            key=lambda item: (
                doc_order[item.document_id],
                item.document_id,
                item.anchor.start,
                item.anchor.end,
                item.quotation_id,
            )
        )

    resolved_codes: list[CodeMemoLink] = []
    if code_links:
        codes = repo.list_codes(read)
        code_order = {code.id: pos for pos, code in enumerate(codes)}
        code_by_id = {code.id: code for code in codes}
        for link in code_links:
            assert link.code_id is not None
            code = code_by_id.get(link.code_id)
            if code is None:
                raise IntegrityError(
                    ErrorCode.INVALID_STORED_RECORD, entity_ids=(memo_id, link.code_id), detail={"entity": "memo_link"}
                )
            resolved_codes.append(
                CodeMemoLink(code.id, code.name, code.color, code.is_codable, link.created_at, link.created_by)
            )
        resolved_codes.sort(key=lambda item: (code_order[item.code_id], item.code_id))

    return (*resolved_docs, *resolved_quos, *resolved_codes)


def _resolve_document_evidence(read: Reader, document_id: DocumentId) -> DocumentEvidence:
    doc = repo.get_document(read, document_id)
    meta = repo.get_current_revision_meta(read, document_id)
    if doc is None or meta is None:
        raise IntegrityError(ErrorCode.INVALID_STORED_RECORD, entity_ids=(document_id,), detail={"entity": "document"})
    revision_id, current_seq = meta
    return DocumentEvidence(doc.id, doc.name, revision_id, current_seq)


def _resolve_code_evidence(read: Reader, code_id: CodeId) -> CodeEvidence:
    codes = repo.list_codes(read)
    validated_children(codes)
    by_id: dict[CodeId, Code] = {code.id: code for code in codes}
    code = by_id.get(code_id)
    if code is None:
        raise IntegrityError(ErrorCode.INVALID_STORED_RECORD, entity_ids=(code_id,), detail={"entity": "code"})
    names: list[str] = []
    current: Code | None = code
    while current is not None:
        names.append(current.name)
        current = None if current.parent_id is None else by_id[current.parent_id]
    names.reverse()
    return CodeEvidence(code.id, code.name, tuple(names), code.color, code.is_codable)


def _resolve_quotation_evidence(read: Reader, quotation_id: QuotationId) -> QuotationEvidence:
    quotation = repo.get_quotation(read, quotation_id)
    if quotation is None:
        raise IntegrityError(
            ErrorCode.INVALID_STORED_RECORD, entity_ids=(quotation_id,), detail={"entity": "quotation"}
        )
    doc = repo.get_document(read, quotation.document_id)
    if doc is None:
        raise IntegrityError(
            ErrorCode.INVALID_STORED_RECORD, entity_ids=(quotation.document_id,), detail={"entity": "document"}
        )
    ctx = quotation_context_in_read(read, quotation.id, quotation.anchor)
    return QuotationEvidence(doc.name, ctx, can_jump_to_document=ctx.is_current_revision)


def _require_target_exists(read: Reader, target: MemoTarget) -> None:
    if target.kind == "document":
        found = repo.get_document(read, DocumentId(target.target_id)) is not None
    elif target.kind == "quotation":
        found = repo.get_quotation(read, QuotationId(target.target_id)) is not None
    else:
        found = repo.get_code(read, CodeId(target.target_id)) is not None
    if not found:
        raise ValidationError(
            ErrorCode.REFERENCE_NOT_FOUND, entity_ids=(target.target_id,), detail={"entity": target.kind}
        )


def _build_link(memo_id: MemoId, target: MemoTarget, now: Timestamp, author: AuthorId) -> MemoLink:
    if target.kind == "document":
        return MemoLink(memo_id, DocumentId(target.target_id), None, None, now, author)
    if target.kind == "quotation":
        return MemoLink(memo_id, None, QuotationId(target.target_id), None, now, author)
    return MemoLink(memo_id, None, None, CodeId(target.target_id), now, author)


def _changed(memo_id: MemoId) -> ValidationError:
    return ValidationError(
        ErrorCode.REFERENCE_NOT_FOUND, entity_ids=(memo_id,), detail={"entity": "memo", "reason": "changed"}
    )


def _require_target(target: object) -> MemoTarget:
    if type(target) is not MemoTarget:
        raise ValidationError(ErrorCode.CONSTRAINT_VIOLATION, detail={"field": "target", "reason": "target_type"})
    if target.kind not in ("document", "quotation", "code"):
        raise ValidationError(ErrorCode.CONSTRAINT_VIOLATION, detail={"field": "target_kind", "reason": "unknown"})
    _canonical_id(target.target_id, f"{target.kind}_id")
    return target


def _require_detail(expected: object) -> MemoDetail:
    if type(expected) is not MemoDetail:
        raise ValidationError(ErrorCode.CONSTRAINT_VIOLATION, detail={"field": "expected", "reason": "expected_type"})
    return expected


def _canonical_id[T: str](value: T, field: str) -> T:
    """The id exactly as given if it is canonical; anything else is refused, never repaired."""
    try:
        canonical = parse_id(value) if type(value) is str else None
    except ValueError:
        canonical = None
    if canonical is None or canonical != value:
        raise ValidationError(ErrorCode.CONSTRAINT_VIOLATION, detail={"field": field, "reason": "id_format"})
    return value


def _backup(session: ProjectSession) -> BackupOutcome:
    """The mandatory verified backup of the current state (ADR-004, destructive commands); a failure refuses the
    command, so nothing is written."""
    try:
        return session.ensure_pre_destructive_backup()
    except StorageError as exc:
        raise StorageError(exc.code, detail={"reason": "pre_change_backup"}) from None
