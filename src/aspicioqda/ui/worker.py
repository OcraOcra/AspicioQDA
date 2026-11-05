"""The session-owning worker thread (Stage 5.3).

One ``SessionWorker`` thread owns the ``ProjectSession`` for the whole application: it is created, used and closed
only on that thread (``ProjectSession`` refuses other threads). The GUI thread never sees the session, its store or
its lock. It submits immutable request objects; the worker runs them **in order** and emits one ``Reply`` per request
through a Qt signal, which Qt delivers to the GUI thread (queued connection). Replies carry immutable DTOs from
``aspicioqda.app`` or a content-free ``ErrorInfo``.

Shutdown is cooperative: ``shutdown()`` queues a close of the open project and a stop marker, then waits for the
thread to finish. The thread is never terminated; a backup or import that is running completes first.
"""

import queue
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Literal

from PySide6.QtCore import QThread, Signal

from aspicioqda.app.commands import (
    ImportReport,
    QuotationReport,
    apply_code,
    create_code,
    create_quotation_for_anchor,
    import_text_document,
)
from aspicioqda.app.queries import (
    CodeNode,
    DocumentSummary,
    QuotationView,
    RevisionText,
    code_hierarchy,
    coded_quotations,
    current_revision_text,
    list_documents,
    quotations_by_document,
)
from aspicioqda.app.session import BackupOutcome, BackupWarning, ProjectSession, SessionOpened, SessionRefusal
from aspicioqda.domain.errors import AppError, ErrorCode, InternalError
from aspicioqda.domain.ids import CodeId, DocumentId, QuotationId
from aspicioqda.domain.offsets import CpRange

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


@dataclass(frozen=True, slots=True)
class LoadCodes:
    pass


@dataclass(frozen=True, slots=True)
class ApplyCode:
    quotation_id: QuotationId
    code_id: CodeId


@dataclass(frozen=True, slots=True)
class LoadCodedQuotations:
    code_id: CodeId


type Request = (
    CreateProject
    | OpenProject
    | CloseProject
    | ImportDocument
    | LoadDocuments
    | LoadDocument
    | LoadQuotations
    | CreateQuotation
    | CreateCode
    | LoadCodes
    | ApplyCode
    | LoadCodedQuotations
)

# --- results ------------------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ProjectOpened:
    project_name: str
    backup: BackupOutcome
    warnings: tuple[BackupWarning, ...]


@dataclass(frozen=True, slots=True)
class DocumentLoaded:
    revision: RevisionText
    quotations: tuple[QuotationView, ...]


@dataclass(frozen=True, slots=True)
class ErrorInfo:
    """A content-free failure: ``refusal`` for expected application and storage refusals, ``internal`` otherwise."""

    category: Literal["refusal", "internal"]
    code: str
    reason: str | None
    refusal_kind: str | None = None


@dataclass(frozen=True, slots=True)
class Reply:
    request_id: int
    request: Request
    value: object
    error: ErrorInfo | None


_STOP: Final = object()


class SessionWorker(QThread):
    """See the module docstring. ``submit`` and ``shutdown`` are called from the GUI thread only."""

    replied = Signal(object)

    def __init__(self) -> None:
        super().__init__()
        self._requests: queue.SimpleQueue[tuple[int, Request] | object] = queue.SimpleQueue()
        self._next_id = 0
        self._session: ProjectSession | None = None  # touched only inside run()
        self._stopping = False
        self._guard = threading.Lock()

    def submit(self, request: Request) -> int:
        with self._guard:
            if self._stopping:
                raise RuntimeError("the session worker is shutting down")
            self._next_id += 1
            request_id = self._next_id
        self._requests.put((request_id, request))
        return request_id

    def shutdown(self) -> None:
        """Close any open project on the worker thread, then stop it and wait (never terminated)."""
        with self._guard:
            if self._stopping:
                return
            self._stopping = True
        if self.isRunning():
            self._requests.put((0, CloseProject()))
            self._requests.put(_STOP)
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
                reply = self._execute(request_id, request)
                if request_id:
                    self.replied.emit(reply)
        finally:
            if self._session is not None:  # never leave a live session (and its lock) behind
                self._session.close()
                self._session = None

    def _execute(self, request_id: int, request: Request) -> Reply:
        try:
            value = self._handle(request)
        except InternalError as exc:
            return Reply(request_id, request, None, ErrorInfo("internal", exc.code.value, _reason(exc)))
        except AppError as exc:
            return Reply(request_id, request, None, ErrorInfo("refusal", exc.code.value, _reason(exc)))
        except Exception as exc:  # reported content-free; the worker keeps serving
            return Reply(request_id, request, None, ErrorInfo("internal", "UNEXPECTED", type(exc).__name__))
        if isinstance(value, SessionRefusal):
            error = ErrorInfo("refusal", value.code, value.reason, value.kind.value)
            return Reply(request_id, request, None, error)
        return Reply(request_id, request, value, None)

    def _require(self) -> ProjectSession:
        if self._session is None:
            raise InternalError(ErrorCode.INTERNAL, detail={"reason": "no_open_project"})
        return self._session

    def _handle(self, request: Request) -> object:
        match request:
            case CreateProject() | OpenProject():
                if self._session is not None:
                    raise InternalError(ErrorCode.INTERNAL, detail={"reason": "project_already_open"})
                if isinstance(request, CreateProject):
                    result = ProjectSession.create(
                        request.path, project_name=request.project_name, author_name=request.author_name
                    )
                else:
                    result = ProjectSession.open(request.path)
                if not isinstance(result, SessionOpened):
                    return result.refusal
                self._session = result.session
                return ProjectOpened(result.session.project.name, result.backup, result.warnings)
            case CloseProject():
                if self._session is not None:
                    session, self._session = self._session, None
                    session.close()
                return None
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
                return create_code(self._require(), request.name)
            case LoadCodes():
                codes: tuple[CodeNode, ...] = code_hierarchy(self._require())
                return codes
            case ApplyCode():
                return apply_code(self._require(), request.quotation_id, request.code_id)
            case LoadCodedQuotations():
                return coded_quotations(self._require(), request.code_id)


def _reason(exc: AppError) -> str | None:
    reason = exc.detail.get("reason")
    return reason if isinstance(reason, str) else None
