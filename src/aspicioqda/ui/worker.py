"""The session-owning worker thread (Stage 5.3).

One ``SessionWorker`` thread owns the ``ProjectSession`` for the whole application: it is created, used and closed
only on that thread (``ProjectSession`` refuses other threads). The GUI thread never sees the session, its store or
its lock. It submits immutable request objects; the worker runs them **in order** and emits one ``Reply`` per request
through a Qt signal, which Qt delivers to the GUI thread (queued connection). Replies carry immutable DTOs from
``aspicioqda.app`` or a content-free ``ErrorInfo``.

Each request is announced with ``request_started`` when the worker begins it (until then it is queued), and answered
with ``replied`` when it has completed or failed (Stage 5.4).

Shutdown is cooperative: ``begin_shutdown()`` refuses new requests and queues a close of the open project and a stop
marker; ``shutdown()`` also waits for the thread to finish. The thread is never terminated; a backup, import or
transaction that is running completes first.
"""

import queue
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Literal

from PySide6.QtCore import QThread, Signal

from aspicioqda.app.attributes import (
    AttributeDefinition,
    attribute_definitions,
    create_attribute,
    delete_attribute,
    document_attributes,
    edit_attribute,
    set_document_attributes,
)
from aspicioqda.app.commands import (
    CodeChange,
    CodeDeletion,
    CodeDeletionImpact,
    CodingRemoval,
    DocumentDeletion,
    DocumentDeletionImpact,
    ImportReport,
    QuotationCommentChange,
    QuotationDeletion,
    QuotationDeletionImpact,
    QuotationReport,
    add_author,
    apply_code,
    code_deletion_impact,
    create_code,
    create_quotation_for_anchor,
    delete_code,
    delete_document,
    delete_quotation,
    document_deletion_impact,
    edit_code,
    edit_quotation_comment,
    import_text_document,
    move_code,
    quotation_deletion_impact,
    remove_coding,
)
from aspicioqda.app.comparative import ComparativeRetrieval, retrieve_comparative
from aspicioqda.app.comparative_export import ShownComparison
from aspicioqda.app.context import QuotationContext, quotation_context
from aspicioqda.app.document_filters import document_filter_options, filter_documents
from aspicioqda.app.groups import (
    DocumentGroupView,
    create_document_group,
    delete_document_group,
    document_groups,
    edit_document_group,
    set_group_members,
)
from aspicioqda.app.memos import (
    MemoChange,
    MemoDeletion,
    MemoDetail,
    MemoLinkResult,
    MemoSummary,
    MemoTarget,
    MemoUnlinkResult,
    ResolvedEvidence,
    create_memo,
    delete_memo,
    edit_memo,
    get_memo,
    link_memo,
    list_memos,
    memos_for_target,
    resolve_memo_evidence,
    unlink_memo,
)
from aspicioqda.app.queries import (
    CodeNode,
    DocumentSummary,
    QuotationView,
    RevisionText,
    code_hierarchy,
    coded_quotations,
    current_revision_text,
    list_authors,
    list_documents,
    quotations_by_document,
)
from aspicioqda.app.retrieval import (
    CodeRetrieval,
    FilteredRetrieval,
    RetrievalFilterOptions,
    retrieval_filter_options,
    retrieve_by_code,
    retrieve_filtered,
)
from aspicioqda.app.retrieval_export import ShownRetrieval
from aspicioqda.app.search import SearchResults, search_documents
from aspicioqda.app.search_export import ShownSearch
from aspicioqda.app.session import (
    BackupOutcome,
    BackupRestored,
    BackupSummary,
    BackupWarning,
    MigrationOutcome,
    ProjectSession,
    RefusalKind,
    SessionOpened,
    SessionRefusal,
    SessionRefused,
    list_backups,
    restore_backup,
)
from aspicioqda.domain.attribute_values import AttributeType
from aspicioqda.domain.comparative import ComparativeQuery
from aspicioqda.domain.document_filter import DocumentFilter
from aspicioqda.domain.errors import AppError, ErrorCode, IntegrityError, InternalError
from aspicioqda.domain.ids import (
    AttributeId,
    AuthorId,
    CodeId,
    CodingId,
    DocumentGroupId,
    DocumentId,
    MemoId,
    QuotationId,
)
from aspicioqda.domain.offsets import CpRange
from aspicioqda.domain.retrieval_filter import RetrievalFilter
from aspicioqda.domain.search import DEFAULT_SEARCH_LIMIT, SearchQuery
from aspicioqda.interchange.codebook import export_codebook
from aspicioqda.interchange.coded_quotations import ExportFormat, export_coded_quotations
from aspicioqda.interchange.comparative_export import export_comparative_retrieval
from aspicioqda.interchange.memo_export import export_memos_markdown
from aspicioqda.interchange.refi_export import export_refi_qda
from aspicioqda.interchange.retrieval_export import export_retrieval
from aspicioqda.interchange.search_export import export_search_results

# --- requests (immutable; built on the GUI thread) ------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class CreateProject:
    path: Path
    project_name: str
    author_name: str


@dataclass(frozen=True, slots=True)
class OpenProject:
    path: Path


@dataclass(frozen=True, slots=True)
class CloseProject:
    pass


@dataclass(frozen=True, slots=True)
class LoadBackups:
    """List the open project's backup entries with digests verified (Tier A1); a read returning ``BackupSummary``s."""


@dataclass(frozen=True, slots=True)
class RestoreBackup:
    """Restore one verified backup of the open project after explicit confirmation (Tier A1)."""

    backup_file_name: str


@dataclass(frozen=True, slots=True)
class MigrateAndOpenProject:
    """Migrate a project to the current format, verify it and open it (Stage A7.2c). Submitted only after the
    user consented to the migration shown by ``MigrationNeeded``."""

    path: Path


@dataclass(frozen=True, slots=True)
class ImportDocument:
    path: Path


@dataclass(frozen=True, slots=True)
class LoadDocuments:
    pass


@dataclass(frozen=True, slots=True)
class LoadDocument:
    document_id: DocumentId


@dataclass(frozen=True, slots=True)
class LoadQuotations:
    document_id: DocumentId


@dataclass(frozen=True, slots=True)
class CreateQuotation:
    document_id: DocumentId
    anchor: CpRange  # built by the UTF-16 bridge from a PositionMap; never bare integers


@dataclass(frozen=True, slots=True)
class CreateCode:
    name: str
    parent_id: CodeId | None = None  # Stage 5.8: a subcode
    color: str | None = None  # Issue #11: curated pastel colour chosen by the UI for new codes


@dataclass(frozen=True, slots=True)
class EditCode:
    """Rename a code and set its description and colour (Stage 5.8); ``expected`` is the window's view of it."""

    expected: CodeNode
    name: str
    description: str
    color: str | None


@dataclass(frozen=True, slots=True)
class MoveCode:
    """Put a code under another code or at the root (Stage 5.8); ``expected`` is the window's view of it."""

    expected: CodeNode
    parent_id: CodeId | None


@dataclass(frozen=True, slots=True)
class LoadCodes:
    pass


@dataclass(frozen=True, slots=True)
class ApplyCode:
    quotation_id: QuotationId
    code_id: CodeId


@dataclass(frozen=True, slots=True)
class RemoveCoding:
    """Unlink one code from one quotation (Stage 5.7): the coding's own id plus the window's view of it."""

    coding_id: CodingId
    quotation_id: QuotationId
    code_id: CodeId


@dataclass(frozen=True, slots=True)
class LoadCodeDeletionImpact:
    """Read-only exact impact of deleting one code (Tier A A5/A6); the window shows it before confirming."""

    code_id: CodeId


@dataclass(frozen=True, slots=True)
class DeleteCode:
    """Delete one code with the impact the user confirmed (Tier A A5/A6)."""

    expected: CodeDeletionImpact


@dataclass(frozen=True, slots=True)
class LoadQuotationDeletionImpact:
    """Read-only exact impact of deleting one quotation (Tier A A5/A6)."""

    quotation_id: QuotationId


@dataclass(frozen=True, slots=True)
class DeleteQuotation:
    """Delete one quotation with the impact the user confirmed (Tier A A5/A6)."""

    expected: QuotationDeletionImpact


@dataclass(frozen=True, slots=True)
class LoadDocumentDeletionImpact:
    """Read-only exact impact of deleting one document (Tier A A5/A6)."""

    document_id: DocumentId


@dataclass(frozen=True, slots=True)
class DeleteDocument:
    """Delete one document with the impact the user confirmed (Tier A A5/A6)."""

    expected: DocumentDeletionImpact


@dataclass(frozen=True, slots=True)
class LoadCodedQuotations:
    code_id: CodeId


@dataclass(frozen=True, slots=True)
class LoadCodeRetrieval:
    """Stage 6b: the quotations of ``code_id``, optionally with its subcodes (a read; replies ``CodeRetrieval``)."""

    code_id: CodeId
    include_subcodes: bool


@dataclass(frozen=True, slots=True)
class LoadFilteredCodeRetrieval:
    """Stage A9.2a: the quotations of ``code_id`` (optionally with its subcodes) whose document passes ``criteria`` (a
    read in one transaction; replies ``FilteredRetrieval``, which carries the criteria it answers). The worker does
    not decide which reply is the newest: the window matches replies to its own request sequence."""

    code_id: CodeId
    include_subcodes: bool
    criteria: RetrievalFilter


@dataclass(frozen=True, slots=True)
class LoadRetrievalFilterOptions:
    """Stage A9.2a: the documents and the document-filter options the retrieval-filter dialog offers (a read in one
    transaction; replies ``RetrievalFilterOptions``)."""


@dataclass(frozen=True, slots=True)
class LoadQuotationContext:
    """Stage A9.3c1: the verified bounded context of one quotation (a read in one transaction; replies
    ``QuotationContext``). ``anchor`` is the typed ``CpRange`` (revision id, text hash, start, end) the window believes
    the quotation has; the query refuses it if it differs from the stored one. The worker does not decide which reply
    is the newest and does not look at the text: the window matches the reply to its own request (``Reply.request`` is
    this very object) and sequence (A9.3c2)."""

    quotation_id: QuotationId
    anchor: CpRange


@dataclass(frozen=True, slots=True)
class LoadGroups:
    """Every document group with its members (Stage A7.3); a read."""


@dataclass(frozen=True, slots=True)
class CreateGroup:
    name: str
    description: str


@dataclass(frozen=True, slots=True)
class EditGroup:
    """Rename a group and set its description; ``expected`` is the window's view of it."""

    expected: DocumentGroupView
    name: str
    description: str


@dataclass(frozen=True, slots=True)
class SetGroupMembers:
    """Make ``members`` the member set of a group; ``expected_members`` is the window's view of the current set."""

    group_id: DocumentGroupId
    expected_members: tuple[DocumentId, ...]
    members: tuple[DocumentId, ...]


@dataclass(frozen=True, slots=True)
class DeleteGroup:
    """Delete a group and its memberships; ``expected`` is the view the confirmation was shown for."""

    expected: DocumentGroupView


@dataclass(frozen=True, slots=True)
class LoadAttributes:
    """Every attribute definition with its value count (Stage A7.4); a read in one transaction."""


@dataclass(frozen=True, slots=True)
class LoadDocumentAttributes:
    """Every attribute with one document's value (Stage A7.4); a read in one transaction."""

    document_id: DocumentId


@dataclass(frozen=True, slots=True)
class CreateAttribute:
    name: str
    description: str
    value_type: AttributeType


@dataclass(frozen=True, slots=True)
class EditAttribute:
    """Rename an attribute and set its description (never its type); ``expected`` is the window's view of it."""

    expected: AttributeDefinition
    name: str
    description: str


@dataclass(frozen=True, slots=True)
class DeleteAttribute:
    """Delete an attribute and its values; ``expected`` is the view the confirmation was shown for."""

    expected: AttributeDefinition


@dataclass(frozen=True, slots=True)
class SetDocumentAttributes:
    """Save several values of one document at once: ``expected_values`` is the window's view of the document's
    assigned values and ``changes`` the new value per attribute (``None`` clears)."""

    document_id: DocumentId
    expected_values: dict[AttributeId, str]
    changes: dict[AttributeId, str | None]


@dataclass(frozen=True, slots=True)
class LoadFilterOptions:
    """What the document filter can offer: groups and attribute values with counts (Stage A7.6); a read in one
    transaction."""


@dataclass(frozen=True, slots=True)
class LoadFilteredDocuments:
    """The documents that pass ``criteria`` (Stage A7.6); a read in one transaction. The reply carries the criteria it
    answers, so the window can check it against the filter that is active when the reply arrives."""

    criteria: DocumentFilter


@dataclass(frozen=True, slots=True)
class LoadAuthors:
    pass


@dataclass(frozen=True, slots=True)
class SelectAuthor:
    author_id: AuthorId


@dataclass(frozen=True, slots=True)
class AddAuthor:
    display_name: str


@dataclass(frozen=True, slots=True)
class ExportResults:
    """Export every coding to a new file (Stage 5.5); read-only for the project."""

    path: Path
    export_format: ExportFormat


@dataclass(frozen=True, slots=True)
class ExportRetrieval:
    """Export the retrieval shown in "Citas codificadas" to a new file (Stage A9.4); read-only for the project. The
    worker reads the retrieval again in one transaction and refuses the export unless it equals ``shown``."""

    path: Path
    export_format: ExportFormat
    shown: ShownRetrieval


@dataclass(frozen=True, slots=True)
class ExportCodebook:
    """Export the whole codebook to a new file (Stage 5.9); read-only for the project."""

    path: Path
    export_format: ExportFormat


@dataclass(frozen=True, slots=True)
class LoadMemos:
    """Every memo with per-kind link counts (Stage A8.3); a read."""


@dataclass(frozen=True, slots=True)
class LoadMemo:
    """One memo with its resolved links (Stage A8.3); a read."""

    memo_id: MemoId


@dataclass(frozen=True, slots=True)
class LoadMemosForTarget:
    """Every memo linked to ``target`` (Stage A8.3); a read."""

    target: MemoTarget


@dataclass(frozen=True, slots=True)
class LoadMemoLinkOptions:
    """All linkable entities (documents, codes, quotations) offered by the memo-linking dialog (Stage A8.3); a read."""


@dataclass(frozen=True, slots=True)
class ResolveMemoEvidence:
    """Resolve one linked evidence target of ``memo_id`` by ID (Stage A8.3); a read."""

    memo_id: MemoId
    target: MemoTarget


@dataclass(frozen=True, slots=True)
class CreateMemo:
    """Create a new memo (optionally atomically linked to ``initial_link``; Stage A8.3)."""

    title: str
    body: str = ""
    initial_link: MemoTarget | None = None


@dataclass(frozen=True, slots=True)
class EditMemo:
    """Edit a memo's title and body; ``expected`` is the window's loaded view (Stage A8.3)."""

    expected: MemoDetail
    title: str
    body: str


@dataclass(frozen=True, slots=True)
class DeleteMemo:
    """Delete a memo and cascade only its links; ``expected`` is the view confirmed by the user (Stage A8.3)."""

    expected: MemoDetail


@dataclass(frozen=True, slots=True)
class LinkMemo:
    """Link an existing memo to an existing document, quotation or code (Stage A8.3)."""

    memo_id: MemoId
    target: MemoTarget


@dataclass(frozen=True, slots=True)
class UnlinkMemo:
    """Remove only the single link joining ``memo_id`` to ``target`` (Stage A8.3)."""

    memo_id: MemoId
    target: MemoTarget


@dataclass(frozen=True, slots=True)
class EditQuotationComment:
    """Set or clear one quotation's short comment; ``expected`` is the caller's ``QuotationView`` (Stage A8.3)."""

    expected: QuotationView
    comment: str


@dataclass(frozen=True, slots=True)
class LoadSearchResults:
    """Full-corpus text search and KWIC query (Stage A10.3); a read returning ``SearchResults``."""

    query: SearchQuery
    criteria: RetrievalFilter
    limit: int = DEFAULT_SEARCH_LIMIT
    offset: int = 0


@dataclass(frozen=True, slots=True)
class LoadComparativeRetrieval:
    """Comparative retrieval of one code across ordered group or attribute slices (Stage A11.3); a read."""

    query: ComparativeQuery


@dataclass(frozen=True, slots=True)
class ExportMemos:
    """Export one memo or all memos with verified linked evidence to Markdown (Stage A12.3); read-only."""

    path: Path
    memo_id: MemoId | None = None


@dataclass(frozen=True, slots=True)
class ExportSearchResults:
    """Export the shown KWIC search results to XLSX, CSV or Markdown (Stage A12.3); read-only."""

    path: Path
    export_format: ExportFormat
    shown: ShownSearch


@dataclass(frozen=True, slots=True)
class ExportComparison:
    """Export the shown comparative retrieval to XLSX, CSV or Markdown (Stage A12.3); read-only."""

    path: Path
    export_format: ExportFormat
    shown: ShownComparison


@dataclass(frozen=True, slots=True)
class ExportRefiQda:
    """Export the strict textual project subset as a REFI-QDA 1.0 ``.qdpx`` package (Stage A12.3); read-only."""

    path: Path


type Request = (
    CreateProject
    | OpenProject
    | MigrateAndOpenProject
    | CloseProject
    | LoadBackups
    | RestoreBackup
    | ImportDocument
    | LoadDocuments
    | LoadDocument
    | LoadQuotations
    | CreateQuotation
    | CreateCode
    | EditCode
    | MoveCode
    | LoadCodes
    | ApplyCode
    | RemoveCoding
    | LoadCodeDeletionImpact
    | DeleteCode
    | LoadQuotationDeletionImpact
    | DeleteQuotation
    | LoadDocumentDeletionImpact
    | DeleteDocument
    | LoadCodedQuotations
    | LoadCodeRetrieval
    | LoadFilteredCodeRetrieval
    | LoadRetrievalFilterOptions
    | LoadQuotationContext
    | LoadGroups
    | CreateGroup
    | EditGroup
    | SetGroupMembers
    | DeleteGroup
    | LoadAttributes
    | LoadDocumentAttributes
    | CreateAttribute
    | EditAttribute
    | DeleteAttribute
    | SetDocumentAttributes
    | LoadFilterOptions
    | LoadFilteredDocuments
    | LoadAuthors
    | SelectAuthor
    | AddAuthor
    | ExportResults
    | ExportRetrieval
    | ExportCodebook
    | LoadMemos
    | LoadMemo
    | LoadMemosForTarget
    | LoadMemoLinkOptions
    | ResolveMemoEvidence
    | CreateMemo
    | EditMemo
    | DeleteMemo
    | LinkMemo
    | UnlinkMemo
    | EditQuotationComment
    | LoadSearchResults
    | LoadComparativeRetrieval
    | ExportMemos
    | ExportSearchResults
    | ExportComparison
    | ExportRefiQda
)

# --- results ------------------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ProjectOpened:
    project_name: str
    backup: BackupOutcome
    warnings: tuple[BackupWarning, ...]
    #: Set when this opening migrated the project (Stage A7.2c).
    migration: MigrationOutcome | None = None


@dataclass(frozen=True, slots=True)
class ProjectRestored:
    """The project was restored from a verified backup and is open again (Tier A1); content-free generated names."""

    project_name: str
    restored_file_name: str
    preserved_backup_file_name: str
    backup: BackupOutcome
    warnings: tuple[BackupWarning, ...]


@dataclass(frozen=True, slots=True)
class _ClosedAfterRestoreRefusal:
    """A restore refusal after which the project could not be reopened (the UI must show it as closed)."""

    refusal: SessionRefusal


@dataclass(frozen=True, slots=True)
class MigrationNeeded:
    """The project can be migrated but nothing was changed (the reply to ``OpenProject`` of a v1 project): the window
    must ask the user before it submits ``MigrateAndOpenProject``. Content-free."""

    path: Path
    from_version: int
    to_version: int


@dataclass(frozen=True, slots=True)
class DocumentLoaded:
    revision: RevisionText
    quotations: tuple[QuotationView, ...]


@dataclass(frozen=True, slots=True)
class MemoLinkOptions:
    """Linkable entities in the open project for the memo-linking selector (Stage A8.3)."""

    documents: tuple[DocumentSummary, ...]
    codes: tuple[CodeNode, ...]
    quotations: tuple[tuple[DocumentId, str, QuotationView], ...]


@dataclass(frozen=True, slots=True)
class ErrorInfo:
    """A content-free failure: ``refusal`` for expected application and storage refusals, ``internal`` otherwise.

    ``integrity`` (Stage A9.3c1) is ``True`` exactly when the failure was an ``IntegrityError``: the stored project is
    damaged or inconsistent, as opposed to a stale or wrong request (``ValidationError``). The codes and reasons of the
    two overlap (for example ``REVISION_MISMATCH`` with reason ``text_sha256``), so the flag is the only way for the
    window to tell them apart. It is never set for any other error."""

    category: Literal["refusal", "internal"]
    code: str
    reason: str | None
    refusal_kind: str | None = None
    integrity: bool = False
    #: Schema version known to be committed after a partial or unverified migration, or ``None``.
    reached_version: int | None = None
    #: Fixed entity/field identifier tokens from ``AppError.detail`` (never user text; Stage A8.3).
    entity: str | None = None
    field: str | None = None
    #: Optional numeric Unicode code point from ``UnsupportedContent.detail["codepoint"]`` (never user text; A12.3).
    codepoint: int | None = None
    #: True only when a refused restore left no project session open (Tier A1).
    project_closed: bool = False


@dataclass(frozen=True, slots=True)
class Reply:
    request_id: int
    request: Request
    value: object
    error: ErrorInfo | None


_STOP: Final = object()
_DETAIL_TOKEN_REQUESTS: Final = (
    LoadCodeDeletionImpact,
    DeleteCode,
    LoadQuotationDeletionImpact,
    DeleteQuotation,
    LoadDocumentDeletionImpact,
    DeleteDocument,
    LoadMemos,
    LoadMemo,
    LoadMemosForTarget,
    LoadMemoLinkOptions,
    ResolveMemoEvidence,
    CreateMemo,
    EditMemo,
    DeleteMemo,
    LinkMemo,
    UnlinkMemo,
    EditQuotationComment,
    LoadSearchResults,
    LoadComparativeRetrieval,
    ExportMemos,
    ExportSearchResults,
    ExportComparison,
    ExportRefiQda,
)


class SessionWorker(QThread):
    """See the module docstring. ``submit`` and ``shutdown`` are called from the GUI thread only."""

    replied = Signal(object)
    #: The id of the request the worker has just begun to run (until then it is queued).
    request_started = Signal(int)

    def __init__(self) -> None:
        super().__init__()
        self._requests: queue.SimpleQueue[tuple[int, Request] | object] = queue.SimpleQueue()
        self._next_id = 0
        self._session: ProjectSession | None = None  # touched only inside run()
        self._stopping = False
        self._guard = threading.Lock()

    @property
    def stopping(self) -> bool:
        return self._stopping

    def submit(self, request: Request) -> int:
        """Queue ``request``; refused once shutdown has begun (no new work is accepted while closing)."""
        with self._guard:
            if self._stopping:
                raise RuntimeError("the session worker is shutting down")
            self._next_id += 1
            request_id = self._next_id
        self._requests.put((request_id, request))
        return request_id

    def begin_shutdown(self) -> None:
        """Refuse new requests and queue, behind those already accepted, a close of the open project and a stop marker.

        Does not block. Requests already queued (at most one change, because the window allows only one pending
        change) still run to completion: a running SQLite transaction is never interrupted, and nothing claims it
        could be cancelled safely. The thread is never terminated.
        """
        with self._guard:
            if self._stopping:
                return
            self._stopping = True
        if self.isRunning():
            self._requests.put((0, CloseProject()))
            self._requests.put(_STOP)

    def shutdown(self) -> None:
        """``begin_shutdown`` and wait until the thread has closed the session (and its lock) and ended."""
        self.begin_shutdown()
        self.wait()

    # --- worker thread ---------------------------------------------------------------------------------------------

    def run(self) -> None:
        try:
            while True:
                item = self._requests.get()
                if item is _STOP:
                    break
                assert isinstance(item, tuple)
                request_id, request = item
                if request_id:
                    self.request_started.emit(request_id)
                reply = self._execute(request_id, request)
                if request_id:
                    self.replied.emit(reply)
        finally:
            if self._session is not None:  # never leave a live session (and its lock) behind
                self._session.close()
                self._session = None

    def _execute(self, request_id: int, request: Request) -> Reply:
        include_tokens = isinstance(request, _DETAIL_TOKEN_REQUESTS)
        try:
            value = self._handle(request)
        except InternalError as exc:
            return Reply(
                request_id,
                request,
                None,
                ErrorInfo(
                    "internal",
                    exc.code.value,
                    _reason(exc),
                    entity=_detail_token(exc, "entity") if include_tokens else None,
                    field=_detail_token(exc, "field") if include_tokens else None,
                    codepoint=_detail_int(exc, "codepoint") if include_tokens else None,
                ),
            )
        except IntegrityError as exc:  # a damaged project, never to be mistaken for a stale request
            return Reply(
                request_id,
                request,
                None,
                ErrorInfo(
                    "refusal",
                    exc.code.value,
                    _reason(exc),
                    None,
                    True,
                    entity=_detail_token(exc, "entity") if include_tokens else None,
                    field=_detail_token(exc, "field") if include_tokens else None,
                    codepoint=_detail_int(exc, "codepoint") if include_tokens else None,
                ),
            )
        except AppError as exc:
            return Reply(
                request_id,
                request,
                None,
                ErrorInfo(
                    "refusal",
                    exc.code.value,
                    _reason(exc),
                    entity=_detail_token(exc, "entity") if include_tokens else None,
                    field=_detail_token(exc, "field") if include_tokens else None,
                    codepoint=_detail_int(exc, "codepoint") if include_tokens else None,
                ),
            )
        except Exception as exc:  # reported content-free; the worker keeps serving
            return Reply(request_id, request, None, ErrorInfo("internal", "UNEXPECTED", type(exc).__name__))
        project_closed = isinstance(value, _ClosedAfterRestoreRefusal)
        if project_closed:
            assert isinstance(value, _ClosedAfterRestoreRefusal)
            value = value.refusal
        if isinstance(value, SessionRefusal):
            error = ErrorInfo(
                "refusal",
                value.code,
                value.reason,
                value.kind.value,
                reached_version=value.reached_version,
                project_closed=project_closed,
            )
            return Reply(request_id, request, None, error)
        return Reply(request_id, request, value, None)

    @staticmethod
    def _migration_offer(path: Path) -> MigrationNeeded | SessionRefusal | None:
        """An older project: assess it read-only. Nothing is migrated, backed up or opened here; the user is asked
        first. A project that cannot be migrated safely (damaged, invalid, a newer version...) is refused. ``None``:
        the project needs no migration any more (another process migrated it since the refusal)."""
        offer = ProjectSession.assess_migration(path)
        if isinstance(offer, SessionRefusal):
            return offer
        if offer.from_version == offer.to_version:
            return None
        return MigrationNeeded(path, offer.from_version, offer.to_version)

    def _require(self) -> ProjectSession:
        if self._session is None:
            raise InternalError(ErrorCode.INTERNAL, detail={"reason": "no_open_project"})
        return self._session

    def _handle(self, request: Request) -> object:
        match request:
            case CreateProject() | OpenProject() | MigrateAndOpenProject():
                if self._session is not None:
                    raise InternalError(ErrorCode.INTERNAL, detail={"reason": "project_already_open"})
                if isinstance(request, CreateProject):
                    result = ProjectSession.create(
                        request.path, project_name=request.project_name, author_name=request.author_name
                    )
                elif isinstance(request, MigrateAndOpenProject):
                    result = ProjectSession.migrate_and_open(request.path)
                else:
                    result = ProjectSession.open(request.path)
                    if isinstance(result, SessionRefused) and result.refusal.kind is RefusalKind.MIGRATION_REQUIRED:
                        offer = self._migration_offer(request.path)
                        if offer is not None:
                            return offer
                        result = ProjectSession.open(request.path)  # migrated meanwhile: an ordinary opening now
                if not isinstance(result, SessionOpened):
                    return result.refusal
                self._session = result.session
                return ProjectOpened(result.session.project.name, result.backup, result.warnings, result.migration)
            case CloseProject():
                if self._session is not None:
                    session, self._session = self._session, None
                    session.close()
                return None
            case LoadBackups():
                backups: tuple[BackupSummary, ...] = list_backups(self._require())
                return backups
            case RestoreBackup():
                session = self._require()
                try:
                    restore_result = restore_backup(session, request.backup_file_name)
                except InternalError:
                    if not session.is_open:
                        self._session = None
                    raise
                if isinstance(restore_result, BackupRestored):
                    self._session = restore_result.session
                    return ProjectRestored(
                        restore_result.session.project.name,
                        restore_result.restored_file_name,
                        restore_result.preserved_backup_file_name,
                        restore_result.backup,
                        restore_result.warnings,
                    )
                self._session = restore_result.session
                if restore_result.session is None:
                    return _ClosedAfterRestoreRefusal(restore_result.refusal)
                return restore_result.refusal
            case ImportDocument():
                report: ImportReport = import_text_document(self._require(), request.path)
                return report
            case LoadDocuments():
                documents: tuple[DocumentSummary, ...] = list_documents(self._require())
                return documents
            case LoadDocument():
                session = self._require()
                return DocumentLoaded(
                    current_revision_text(session, request.document_id),
                    quotations_by_document(session, request.document_id),
                )
            case LoadQuotations():
                return quotations_by_document(self._require(), request.document_id)
            case CreateQuotation():
                quotation: QuotationReport = create_quotation_for_anchor(
                    self._require(), request.document_id, request.anchor
                )
                return quotation
            case CreateCode():
                return create_code(self._require(), request.name, parent_id=request.parent_id, color=request.color)
            case EditCode():
                edited: CodeChange = edit_code(
                    self._require(),
                    request.expected.code_id,
                    expected=request.expected,
                    name=request.name,
                    description=request.description,
                    color=request.color,
                )
                return edited
            case MoveCode():
                moved: CodeChange = move_code(
                    self._require(), request.expected.code_id, expected=request.expected, parent_id=request.parent_id
                )
                return moved
            case LoadCodes():
                codes: tuple[CodeNode, ...] = code_hierarchy(self._require())
                return codes
            case ApplyCode():
                return apply_code(self._require(), request.quotation_id, request.code_id)
            case RemoveCoding():
                removal: CodingRemoval = remove_coding(
                    self._require(), request.coding_id, quotation_id=request.quotation_id, code_id=request.code_id
                )
                return removal
            case LoadCodeDeletionImpact():
                impact: CodeDeletionImpact = code_deletion_impact(self._require(), request.code_id)
                return impact
            case DeleteCode():
                code_deletion: CodeDeletion = delete_code(
                    self._require(), request.expected.code_id, expected=request.expected
                )
                return code_deletion
            case LoadQuotationDeletionImpact():
                quotation_impact: QuotationDeletionImpact = quotation_deletion_impact(
                    self._require(), request.quotation_id
                )
                return quotation_impact
            case DeleteQuotation():
                quotation_deletion: QuotationDeletion = delete_quotation(
                    self._require(), request.expected.quotation_id, expected=request.expected
                )
                return quotation_deletion
            case LoadDocumentDeletionImpact():
                document_impact: DocumentDeletionImpact = document_deletion_impact(self._require(), request.document_id)
                return document_impact
            case DeleteDocument():
                document_deletion: DocumentDeletion = delete_document(
                    self._require(), request.expected.document_id, expected=request.expected
                )
                return document_deletion
            case LoadCodedQuotations():
                return coded_quotations(self._require(), request.code_id)
            case LoadCodeRetrieval():
                retrieval: CodeRetrieval = retrieve_by_code(self._require(), request.code_id, request.include_subcodes)
                return retrieval
            case LoadFilteredCodeRetrieval():
                filtered: FilteredRetrieval = retrieve_filtered(
                    self._require(), request.code_id, request.include_subcodes, request.criteria
                )
                return filtered
            case LoadRetrievalFilterOptions():
                filter_options: RetrievalFilterOptions = retrieval_filter_options(self._require())
                return filter_options
            case LoadQuotationContext():
                context: QuotationContext = quotation_context(self._require(), request.quotation_id, request.anchor)
                return context
            case LoadGroups():
                return document_groups(self._require())
            case CreateGroup():
                return create_document_group(self._require(), request.name, description=request.description)
            case EditGroup():
                return edit_document_group(
                    self._require(),
                    request.expected.group_id,
                    expected=request.expected,
                    name=request.name,
                    description=request.description,
                )
            case SetGroupMembers():
                return set_group_members(
                    self._require(),
                    request.group_id,
                    expected_members=request.expected_members,
                    members=request.members,
                )
            case DeleteGroup():
                return delete_document_group(self._require(), request.expected.group_id, expected=request.expected)
            case LoadAttributes():
                return attribute_definitions(self._require())
            case LoadDocumentAttributes():
                return document_attributes(self._require(), request.document_id)
            case CreateAttribute():
                return create_attribute(
                    self._require(), request.name, request.value_type, description=request.description
                )
            case EditAttribute():
                return edit_attribute(
                    self._require(),
                    request.expected.attribute_id,
                    expected=request.expected,
                    name=request.name,
                    description=request.description,
                )
            case DeleteAttribute():
                return delete_attribute(self._require(), request.expected.attribute_id, expected=request.expected)
            case SetDocumentAttributes():
                return set_document_attributes(
                    self._require(),
                    request.document_id,
                    expected_values=request.expected_values,
                    changes=request.changes,
                )
            case LoadFilterOptions():
                return document_filter_options(self._require())
            case LoadFilteredDocuments():
                return filter_documents(self._require(), request.criteria)
            case LoadAuthors():
                return list_authors(self._require())
            case SelectAuthor():
                self._require().select_author(request.author_id)
                return request.author_id
            case AddAuthor():
                return add_author(self._require(), request.display_name)
            case ExportResults():
                return export_coded_quotations(self._require(), request.path, request.export_format)
            case ExportRetrieval():
                return export_retrieval(self._require(), request.path, request.export_format, request.shown)
            case ExportCodebook():
                return export_codebook(self._require(), request.path, request.export_format)
            case LoadMemos():
                memos: tuple[MemoSummary, ...] = list_memos(self._require())
                return memos
            case LoadMemo():
                detail: MemoDetail = get_memo(self._require(), request.memo_id)
                return detail
            case LoadMemosForTarget():
                linked: tuple[MemoSummary, ...] = memos_for_target(self._require(), request.target)
                return linked
            case LoadMemoLinkOptions():
                session = self._require()
                docs = list_documents(session)
                hierarchy = code_hierarchy(session)
                all_quotes = tuple(
                    (doc.document_id, doc.name, view)
                    for doc in docs
                    for view in quotations_by_document(session, doc.document_id)
                )
                return MemoLinkOptions(docs, hierarchy, all_quotes)
            case ResolveMemoEvidence():
                evidence: ResolvedEvidence = resolve_memo_evidence(self._require(), request.memo_id, request.target)
                return evidence
            case CreateMemo():
                return create_memo(self._require(), request.title, request.body, initial_link=request.initial_link)
            case EditMemo():
                memo_change: MemoChange = edit_memo(
                    self._require(),
                    request.expected.memo_id,
                    expected=request.expected,
                    title=request.title,
                    body=request.body,
                )
                return memo_change
            case DeleteMemo():
                memo_deletion: MemoDeletion = delete_memo(
                    self._require(), request.expected.memo_id, expected=request.expected
                )
                return memo_deletion
            case LinkMemo():
                link_result: MemoLinkResult = link_memo(self._require(), request.memo_id, request.target)
                return link_result
            case UnlinkMemo():
                unlink_result: MemoUnlinkResult = unlink_memo(self._require(), request.memo_id, request.target)
                return unlink_result
            case EditQuotationComment():
                comment_change: QuotationCommentChange = edit_quotation_comment(
                    self._require(),
                    request.expected.quotation_id,
                    expected=request.expected,
                    comment=request.comment,
                )
                return comment_change
            case LoadSearchResults():
                search_results: SearchResults = search_documents(
                    self._require(),
                    request.query,
                    criteria=request.criteria,
                    limit=request.limit,
                    offset=request.offset,
                )
                return search_results
            case LoadComparativeRetrieval():
                comparative: ComparativeRetrieval = retrieve_comparative(self._require(), request.query)
                return comparative
            case ExportMemos():
                return export_memos_markdown(self._require(), request.path, memo_id=request.memo_id)
            case ExportSearchResults():
                return export_search_results(self._require(), request.path, request.export_format, request.shown)
            case ExportComparison():
                return export_comparative_retrieval(self._require(), request.path, request.export_format, request.shown)
            case ExportRefiQda():
                return export_refi_qda(self._require(), request.path)


def _reason(exc: AppError) -> str | None:
    return _detail_token(exc, "reason")


def _detail_token(exc: AppError, key: str) -> str | None:
    value = exc.detail.get(key)
    return value if isinstance(value, str) else None


def _detail_int(exc: AppError, key: str) -> int | None:
    value = exc.detail.get(key)
    return value if type(value) is int else None
