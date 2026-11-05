"""The project session: one open project, its held lock and its single store (ARCHITECTURE §2; Stage 5.1).

``ProjectSession.create`` and ``ProjectSession.open`` return a ``SessionOpened`` or a ``SessionRefused`` result; they
never raise for an expected refusal (a lock held elsewhere, a journal or a pending recovery, a migration, an
unsupported location, a damaged or foreign file...). Programming errors (``InternalError``) still raise.

- The session owns the ``ProjectLock`` and the ``ProjectStore`` and is bound to the thread that created it.
  ``close()`` closes the store first, then releases the lock; it is idempotent. Every later use raises
  ``InternalError(INTERNAL, reason=session_closed)``.
- Nothing here recovers, resolves, finalizes or migrates a project: those refusals are reported as they are
  (``RECOVERY_REQUIRED``, ``recovery_pending``, ``MIGRATION_REQUIRED``...). The storage layer enforces them anyway.
- **Backup on ordinary opening (ADR-004 D8-1, D8-3).** After a successful opening, an existing verified backup of
  the current state is reused (``backup.find_current_backup`` with digest verification); otherwise a new verified backup
  is taken (purpose ``open``). If neither works, the project still opens and the result carries a ``BackupWarning``:
  ``backup`` is then ``FAILED``, never reported as protected. Creation takes no backup (``NOT_ATTEMPTED``).
- **Acting author** (Stage 5.2): every write records it. It starts as the project's creator and can be switched to any
  recorded author with ``select_author`` for the rest of this session only (it is not persisted). An author is a
  display name with an id, a provenance label, never an authenticated or verified identity.

Results, refusals and warnings hold codes and content-free reasons only: no names, paths or text.
"""

import threading
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Final

from aspicioqda.domain.errors import (
    AppError,
    ErrorCode,
    IntegrityError,
    InternalError,
    UnsupportedContent,
    ValidationError,
)
from aspicioqda.domain.ids import AuthorId, ProjectId, new_id
from aspicioqda.domain.records import Author, ProjectInfo, utc_now
from aspicioqda.storage import repo
from aspicioqda.storage.backup import BackupPurpose, create_verified_backup, find_current_backup
from aspicioqda.storage.locking import ProjectLock, acquire_project_lock
from aspicioqda.storage.project_file import ProjectStore, create_project, open_project

_SESSION_KEY: Final = object()


class RefusalKind(StrEnum):
    LOCKED = "locked"
    RECOVERY_REQUIRED = "recovery_required"
    RECOVERY_PENDING = "recovery_pending"
    MIGRATION_REQUIRED = "migration_required"
    FUTURE_VERSION = "future_version"
    UNSUPPORTED_LOCATION = "unsupported_location"
    NOT_FOUND = "not_found"
    ALREADY_EXISTS = "already_exists"
    READ_ONLY = "read_only"
    ACCESS_DENIED = "access_denied"
    NOT_A_PROJECT = "not_a_project"
    DAMAGED = "damaged"
    INVALID_INPUT = "invalid_input"
    STORAGE_FAILURE = "storage_failure"


@dataclass(frozen=True, slots=True)
class SessionRefusal:
    """Why a project could not be created or opened: a kind, the stable error code and a content-free reason."""

    kind: RefusalKind
    code: str
    reason: str | None


class BackupOutcome(StrEnum):
    REUSED = "reused_verified_backup"
    CREATED = "created_verified_backup"
    FAILED = "backup_failed"
    NOT_ATTEMPTED = "not_attempted"


@dataclass(frozen=True, slots=True)
class BackupWarning:
    """The protective backup on opening could not be reused or created; the project is open but unprotected."""

    code: str
    reason: str | None
    message_key: str = "warning.backup_on_open_failed"


@dataclass(frozen=True, slots=True)
class SessionOpened:
    session: ProjectSession
    backup: BackupOutcome
    warnings: tuple[BackupWarning, ...]


@dataclass(frozen=True, slots=True)
class SessionRefused:
    refusal: SessionRefusal


type SessionResult = SessionOpened | SessionRefused

_LOCKED: Final = {ErrorCode.PROJECT_LOCKED, ErrorCode.LOCK_HELD_OTHER_HOST}
_KINDS: Final = {
    ErrorCode.MIGRATION_REQUIRED: RefusalKind.MIGRATION_REQUIRED,
    ErrorCode.FUTURE_SCHEMA_VERSION: RefusalKind.FUTURE_VERSION,
    ErrorCode.UNSUPPORTED_LOCATION: RefusalKind.UNSUPPORTED_LOCATION,
    ErrorCode.NOT_FOUND: RefusalKind.NOT_FOUND,
    ErrorCode.ALREADY_EXISTS: RefusalKind.ALREADY_EXISTS,
    ErrorCode.READ_ONLY: RefusalKind.READ_ONLY,
    ErrorCode.ACCESS_DENIED: RefusalKind.ACCESS_DENIED,
    ErrorCode.LOCK_UNAVAILABLE: RefusalKind.ACCESS_DENIED,
    ErrorCode.NOT_A_FILE: RefusalKind.NOT_A_PROJECT,
    ErrorCode.NOT_A_PROJECT: RefusalKind.NOT_A_PROJECT,
    ErrorCode.INVALID_FILE_NAME: RefusalKind.INVALID_INPUT,
}


def refusal_for(exc: AppError) -> SessionRefusal:
    """Map an expected storage refusal to a typed, content-free ``SessionRefusal`` (internal errors are re-raised)."""
    if isinstance(exc, InternalError):
        raise exc
    reason = exc.detail.get("reason")
    text_reason = reason if isinstance(reason, str) else None
    if exc.code in _LOCKED:
        kind = RefusalKind.LOCKED
    elif exc.code is ErrorCode.RECOVERY_REQUIRED:
        kind = RefusalKind.RECOVERY_PENDING if text_reason == "recovery_pending" else RefusalKind.RECOVERY_REQUIRED
    elif exc.code in _KINDS:
        kind = _KINDS[exc.code]
    elif isinstance(exc, IntegrityError):
        kind = RefusalKind.DAMAGED
    elif isinstance(exc, UnsupportedContent):
        kind = RefusalKind.NOT_A_PROJECT
    elif exc.code in {ErrorCode.CONSTRAINT_VIOLATION, ErrorCode.INVALID_TEXT_VALUE, ErrorCode.VALUE_TOO_LARGE}:
        kind = RefusalKind.INVALID_INPUT
    else:
        kind = RefusalKind.STORAGE_FAILURE
    return SessionRefusal(kind, exc.code.value, text_reason)


class ProjectSession:
    """One open project (see the module docstring). Build it only through ``create`` or ``open``."""

    __slots__ = ("__weakref__", "_author_id", "_closed", "_lock", "_project", "_store", "_thread")

    def __init__(
        self, lock: ProjectLock, store: ProjectStore, project: ProjectInfo, author_id: AuthorId, *, _key: object
    ) -> None:
        if _key is not _SESSION_KEY:
            raise InternalError(ErrorCode.INTERNAL, detail={"reason": "session_constructed_directly"})
        self._lock = lock
        self._store = store
        self._project = project
        self._author_id = author_id
        self._thread = threading.get_ident()
        self._closed = False

    # --- lifecycle ------------------------------------------------------------------------------------------------

    @classmethod
    def create(cls, path: Path, *, project_name: str, author_name: str, description: str = "") -> SessionResult:
        """Create a new project atomically and open it. Expected refusals are returned, not raised."""
        try:
            now = utc_now()
            author = Author(AuthorId(new_id()), author_name)
            info = ProjectInfo(ProjectId(new_id()), project_name, description, now, author.id, now, author.id)
        except AppError as exc:
            return SessionRefused(refusal_for(exc))
        try:
            lock = acquire_project_lock(path)
        except AppError as exc:
            return SessionRefused(refusal_for(exc))
        try:
            store = create_project(path, info, author, lock=lock)
        except AppError as exc:
            lock.release()
            return SessionRefused(refusal_for(exc))
        except BaseException:
            lock.release()
            raise
        return SessionOpened(cls(lock, store, info, author.id, _key=_SESSION_KEY), BackupOutcome.NOT_ATTEMPTED, ())

    @classmethod
    def open(cls, path: Path) -> SessionResult:
        """Open an existing project (all storage checks), then the change-gated protective backup (D8-1, D8-3)."""
        try:
            lock = acquire_project_lock(path)
        except AppError as exc:
            return SessionRefused(refusal_for(exc))
        try:
            store = open_project(path, lock=lock)
        except AppError as exc:
            lock.release()
            return SessionRefused(refusal_for(exc))
        except BaseException:
            lock.release()
            raise
        try:
            with store.read() as read:
                info = repo.get_project_info(read)
        except BaseException:
            store.close()
            lock.release()
            raise
        session = cls(lock, store, info, info.created_by, _key=_SESSION_KEY)
        outcome, warnings = session._protect_on_open()
        return SessionOpened(session, outcome, warnings)

    def close(self) -> None:
        """Close the store, then release the lock. Idempotent; owner thread only."""
        self._check_thread()
        if self._closed:
            return
        self._closed = True
        try:
            self._store.close()
        finally:
            self._lock.release()

    def __enter__(self) -> ProjectSession:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    # --- state ----------------------------------------------------------------------------------------------------

    @property
    def is_open(self) -> bool:
        return not self._closed

    @property
    def project(self) -> ProjectInfo:
        self._require_open()
        return self._project

    @property
    def author_id(self) -> AuthorId:
        self._require_open()
        return self._author_id

    def select_author(self, author_id: AuthorId) -> None:
        """Make an existing author the acting author of this session (``REFERENCE_NOT_FOUND`` if unknown)."""
        store, _current = self._require_open()
        with store.read() as read:
            author = repo.get_author(read, author_id)
        if author is None:
            raise ValidationError(ErrorCode.REFERENCE_NOT_FOUND, entity_ids=(author_id,), detail={"entity": "author"})
        self._author_id = author.id

    # --- backups ----------------------------------------------------------------------------------------------------

    def _protect_on_open(self) -> tuple[BackupOutcome, tuple[BackupWarning, ...]]:
        try:
            if find_current_backup(self._store, lock=self._lock, verify_digest=True) is not None:
                return BackupOutcome.REUSED, ()
            create_verified_backup(self._store, lock=self._lock, purpose=BackupPurpose.OPEN)
        except InternalError:
            raise
        except AppError as exc:
            reason = exc.detail.get("reason")
            return BackupOutcome.FAILED, (BackupWarning(exc.code.value, reason if isinstance(reason, str) else None),)
        return BackupOutcome.CREATED, ()

    def ensure_pre_import_backup(self) -> BackupOutcome:
        """The mandatory verified backup of the current state before an import (D8-1, D8-3): reused or created.

        Raises the storage error when neither is possible; the caller then writes nothing.
        """
        return self._ensure_current_backup(BackupPurpose.IMPORT)

    def ensure_pre_destructive_backup(self) -> BackupOutcome:
        """The mandatory verified backup of the current state before a destructive command (ADR-004 A5a; Stage 5.7).

        The same qualifying rule as before an import (D8-1): an existing recorded, verified backup of the project *as it
        is now* is reused; otherwise a new one is created with purpose ``destructive``. Raises the storage error when
        neither is possible; the caller then changes nothing. The session is the only writer, so no change can commit
        between this backup and the caller's transaction.
        """
        return self._ensure_current_backup(BackupPurpose.DESTRUCTIVE)

    def _ensure_current_backup(self, purpose: BackupPurpose) -> BackupOutcome:
        store, _author = self._require_open()
        if find_current_backup(store, lock=self._lock, verify_digest=True) is not None:
            return BackupOutcome.REUSED
        create_verified_backup(store, lock=self._lock, purpose=purpose)
        return BackupOutcome.CREATED

    # --- internal access for the app layer ---------------------------------------------------------------------------

    def _require_open(self) -> tuple[ProjectStore, AuthorId]:
        self._check_thread()
        if self._closed:
            raise InternalError(ErrorCode.INTERNAL, detail={"reason": "session_closed"})
        return self._store, self._author_id

    def _check_thread(self) -> None:
        if threading.get_ident() != self._thread:
            raise InternalError(ErrorCode.WRONG_THREAD)


def session_store(session: ProjectSession) -> tuple[ProjectStore, AuthorId]:
    """The open session's store and acting author, for the app layer's commands and queries only."""
    if type(session) is not ProjectSession:
        raise InternalError(ErrorCode.INTERNAL, detail={"reason": "not_a_session"})
    return session._require_open()


def session_project_path(session: ProjectSession) -> Path:
    """The open session's canonical project path, for the app layer only (Stage 5.5: keeping exports out of the
    project's own folders). Never put it in errors, reports or logs (PRIVACY_SECURITY §3)."""
    session_store(session)  # the same type, thread and open checks
    return session._lock.project_path
