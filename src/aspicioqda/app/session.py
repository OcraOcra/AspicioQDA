"""The project session: one open project, its held lock and its single store (ARCHITECTURE §2; Stage 5.1).

``ProjectSession.create`` and ``ProjectSession.open`` return a ``SessionOpened`` or a ``SessionRefused`` result; they
never raise for an expected refusal (a lock held elsewhere, a journal or a pending recovery, a migration, an
unsupported location, a damaged or foreign file...). Programming errors (``InternalError``) still raise.

- The session owns the ``ProjectLock`` and the ``ProjectStore`` and is bound to the thread that created it.
  ``close()`` closes the store first, then releases the lock; it is idempotent. Every later use raises
  ``InternalError(INTERNAL, reason=session_closed)``.
- ``open`` and ``create`` never recover, resolve, finalize or migrate a project: those refusals are reported as they
  are (``RECOVERY_REQUIRED``, ``recovery_pending``, ``MIGRATION_REQUIRED``...). The storage layer enforces them anyway.
  Migration is a separate, explicit operation (Stage A7.2c), started only after the user consented:
  ``assess_migration`` (read-only: may this project be migrated?) and ``migrate_and_open`` (below).
- **Backup on ordinary opening (ADR-004 D8-1, D8-3).** After a successful opening, an existing verified backup of
  the current state is reused (``backup.find_current_backup`` with digest verification); otherwise a new verified backup
  is taken (purpose ``open``). If neither works, the project still opens and the result carries a ``BackupWarning``:
  ``backup`` is then ``FAILED``, never reported as protected. Creation takes no backup (``NOT_ATTEMPTED``).
- **Migrate and open (Stage A7.2c).** ``migrate_and_open(path)`` holds the project lock for the whole operation and
  never opens the project before it is verified:

  1. acquire the lock; 2. ``storage.migrations.migrate_project`` under it: revalidates the file (version, exact
  schema, integrity, foreign keys), takes the mandatory verified migration backup, runs the source checker of the
  file's own version, applies the registered steps in their transactions and verifies the result before COMMIT;
  3. open the migrated file (``open_project``); 4. run the full integrity check of the version reached (for v2,
  ``check_full_v2``; for v3, ``check_full_v3``) and require it to be complete and sound; 5. the protective on-open
  backup (below). The session is delivered only then, with a content-free ``MigrationOutcome``. A project that is
  already current is opened without any migration (``migration`` is ``None``).

  Failures are told apart, never blurred (``SessionRefusal.kind``): ``MIGRATION_FAILED`` (refused or rolled back
  before any change: the project is exactly as it was), ``MIGRATION_UNCERTAIN`` (the commit outcome is unknown: the
  project may be at either version; nothing is retried), ``MIGRATED_UNVERIFIED`` (the migration **committed**; the
  file is at the new version, the check or the opening failed afterwards; the session is closed and nothing is
  delivered). In the last case ``reached_version`` and the verified backup's generated file name are reported; the
  backup is kept and never restored automatically. Refusals hold codes, versions and generated names only.
- **Acting author** (Stage 5.2): every write records it. It starts as the project's creator and can be switched to any
  recorded author with ``select_author`` for the rest of this session only (it is not persisted). An author is a
  display name with an id, a provenance label, never an authenticated or verified identity.

Results, refusals and warnings hold codes and content-free reasons only: no names, paths or text.
"""

import threading
from collections import OrderedDict
from contextlib import suppress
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
from aspicioqda.domain.ids import AuthorId, ProjectId, RevisionId, new_id
from aspicioqda.domain.records import Author, ProjectInfo, utc_now
from aspicioqda.storage import migrations, repo
from aspicioqda.storage.backup import (
    BackupPurpose,
    BackupRecord,
    create_verified_backup,
    find_current_backup,
    inspect_backups,
    is_restorable_entry,
    restore_verified_backup,
    validate_backup_for_restore,
)
from aspicioqda.storage.locking import ProjectLock, acquire_project_lock
from aspicioqda.storage.project_file import ProjectStore, create_project, open_project
from aspicioqda.text.search import FoldedRevisionView

_SESSION_KEY: Final = object()
MAX_SEARCH_CACHE_CP: Final = 16_000_000

type SearchCacheKey = tuple[RevisionId, str, bool, bool]


class SearchViewCache:
    """Bounded session-owned LRU cache of derived ``FoldedRevisionView`` objects (Stage A10.2).

    Keyed by ``(revision_id, text_sha256, ignore_case, ignore_diacritics)``. Each entry's cost is
    ``max(view.cp_length, len(view.folded_text))``; entries whose cost exceeds ``max_cp`` are skipped without evicting
    existing cache contents. Cleared unconditionally when the owning ``ProjectSession`` closes.
    """

    __slots__ = ("_entries", "_max_cp", "_total_cp")

    def __init__(self, max_cp: int = MAX_SEARCH_CACHE_CP) -> None:
        if type(max_cp) is not int or max_cp < 0:
            raise ValueError("max_cp must be a non-negative int")
        self._max_cp = max_cp
        self._entries: OrderedDict[SearchCacheKey, tuple[FoldedRevisionView, int]] = OrderedDict()
        self._total_cp = 0

    @property
    def max_cp(self) -> int:
        return self._max_cp

    @property
    def total_cp(self) -> int:
        return self._total_cp

    def __len__(self) -> int:
        return len(self._entries)

    def get(self, key: SearchCacheKey) -> FoldedRevisionView | None:
        """Return the cached view and mark it most-recently used, or ``None`` on a cache miss."""
        entry = self._entries.get(key)
        if entry is None:
            return None
        self._entries.move_to_end(key)
        return entry[0]

    def put(self, key: SearchCacheKey, view: FoldedRevisionView) -> None:
        """Insert or replace ``key`` unless its cost exceeds ``max_cp``, evicting LRU entries to stay within budget."""
        cost = max(view.cp_length, len(view.folded_text))
        existing = self._entries.pop(key, None)
        if existing is not None:
            self._total_cp -= existing[1]
        if cost > self._max_cp:
            return
        while self._entries and self._total_cp + cost > self._max_cp:
            _evicted_key, (_evicted_view, evicted_cost) = self._entries.popitem(last=False)
            self._total_cp -= evicted_cost
        self._entries[key] = (view, cost)
        self._total_cp += cost

    def clear(self) -> None:
        """Drop every cached view and reset the accounted code-point total to zero."""
        self._entries.clear()
        self._total_cp = 0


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
    #: Stage A7.2c: the migration was refused or rolled back; the project was not changed.
    MIGRATION_FAILED = "migration_failed"
    #: Stage A7.2c: the commit outcome is unknown; the project may be at either version.
    MIGRATION_UNCERTAIN = "migration_uncertain"
    #: Stage A7.2c: the migration committed, but the check or the opening that followed failed. Not delivered.
    MIGRATED_UNVERIFIED = "migrated_unverified"


@dataclass(frozen=True, slots=True)
class SessionRefusal:
    """Why a project could not be created or opened: a kind, the stable error code and a content-free reason.

    After a migration attempt, ``reached_version`` is the schema version the file is known to be at (only when that is
    known, i.e. after a committed migration) and ``backup_file_name`` the generated name of its verified migration
    backup (never a path)."""

    kind: RefusalKind
    code: str
    reason: str | None
    reached_version: int | None = None
    backup_file_name: str | None = None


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
class MigrationOffer:
    """A project that can be migrated (read-only assessment, Stage A7.2c): nothing has been changed or backed up."""

    from_version: int
    to_version: int


@dataclass(frozen=True, slots=True)
class BackupSummary:
    """Content-free view of one entry of the project's backup folder (generated file name only)."""

    file_name: str
    size: int
    status: str
    digest_checked: bool
    restorable: bool
    created_at: str | None = None
    purpose: str | None = None
    schema_version: int | None = None
    verification: str | None = None
    application_check: str | None = None
    application_findings: int | None = None


@dataclass(frozen=True, slots=True)
class BackupRestored:
    """A completed backup restoration: ``session`` is open on the restored project; the previous state is preserved."""

    session: ProjectSession
    restored_file_name: str
    preserved_backup_file_name: str
    backup: BackupOutcome
    warnings: tuple[BackupWarning, ...]


@dataclass(frozen=True, slots=True)
class BackupRestoreRefused:
    """A backup restoration that did not complete. ``session`` is the project still (or again) open, if any."""

    refusal: SessionRefusal
    session: ProjectSession | None


@dataclass(frozen=True, slots=True)
class MigrationOutcome:
    """A completed migration (content-free): the versions, the step names and the generated file name of the verified
    backup of the original (``<project>.backups``)."""

    from_version: int
    to_version: int
    steps: tuple[str, ...]
    backup_file_name: str | None


@dataclass(frozen=True, slots=True)
class SessionOpened:
    session: ProjectSession
    backup: BackupOutcome
    warnings: tuple[BackupWarning, ...]
    #: ``None`` unless this opening migrated the project (``ProjectSession.migrate_and_open``).
    migration: MigrationOutcome | None = None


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


#: Refusals of the migration step that keep their ordinary kind: another process holds the project, a recovery has to
#: come first, or the file is newer than this build. Anything else that stops a migration is ``MIGRATION_FAILED``.
_ORDINARY_MIGRATION_REFUSALS: Final = {
    RefusalKind.LOCKED,
    RefusalKind.RECOVERY_REQUIRED,
    RefusalKind.RECOVERY_PENDING,
    RefusalKind.FUTURE_VERSION,
}


def migration_refusal_for(exc: AppError) -> SessionRefusal:
    """A refusal of the migration step itself (before or during it): nothing is claimed beyond what is known.

    A commit whose outcome is unknown is its own kind. A lock, a pending recovery and a newer version keep their
    ordinary kinds; anything else that stopped the migration (a precondition, a failed or unsupported backup, a failed
    step) is ``MIGRATION_FAILED``: the engine verifies before COMMIT, so the file is as it was (or at
    ``reached_version`` if an earlier step of a multi-step migration committed)."""
    if isinstance(exc, InternalError):
        raise exc
    base = refusal_for(exc)
    raw_reached = exc.detail.get("reached_version")
    reached = raw_reached if type(raw_reached) is int else None
    if exc.code is ErrorCode.COMMIT_OUTCOME_UNKNOWN:
        return SessionRefusal(RefusalKind.MIGRATION_UNCERTAIN, base.code, base.reason, reached_version=reached)
    if base.kind in _ORDINARY_MIGRATION_REFUSALS:
        return base if reached is None else SessionRefusal(base.kind, base.code, base.reason, reached_version=reached)
    return SessionRefusal(RefusalKind.MIGRATION_FAILED, base.code, base.reason, reached_version=reached)


def _migrated_unverified(code: str, reason: str, result: migrations.MigrationResult) -> SessionRefusal:
    return SessionRefusal(
        RefusalKind.MIGRATED_UNVERIFIED,
        code,
        reason,
        reached_version=result.to_version,
        backup_file_name=result.backup.file_name if result.backup is not None else None,
    )


class ProjectSession:
    """One open project (see the module docstring). Build it only through ``create`` or ``open``."""

    __slots__ = ("__weakref__", "_author_id", "_closed", "_lock", "_project", "_search_cache", "_store", "_thread")

    def __init__(
        self, lock: ProjectLock, store: ProjectStore, project: ProjectInfo, author_id: AuthorId, *, _key: object
    ) -> None:
        if _key is not _SESSION_KEY:
            raise InternalError(ErrorCode.INTERNAL, detail={"reason": "session_constructed_directly"})
        self._lock = lock
        self._store = store
        self._project = project
        self._author_id = author_id
        self._search_cache = SearchViewCache()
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

    @classmethod
    def assess_migration(cls, path: Path) -> MigrationOffer | SessionRefusal:
        """May the project at ``path`` be migrated? Read-only (Stage A7.2c): no backup, no write, no session.

        Takes the project lock for the assessment and releases it before returning. A refusal says why the migration
        cannot be offered (a newer version, a damaged or invalid source, a recovery that is needed first, a lock held
        elsewhere...). The answer is advisory; ``migrate_and_open`` revalidates under its own lock."""
        try:
            lock = acquire_project_lock(path)
        except AppError as exc:
            return refusal_for(exc)
        try:
            assessment = migrations.assess_migration(path, lock=lock)
        except AppError as exc:
            return refusal_for(exc)
        finally:
            lock.release()
        return MigrationOffer(assessment.from_version, assessment.to_version)

    @classmethod
    def migrate_and_open(cls, path: Path) -> SessionResult:
        """Migrate the project at ``path`` to the current format, verify it and open it (module docstring).

        Call it only after the user consented. Expected refusals are returned, not raised; ``InternalError`` raises.
        The lock is held from before the migration until the session is closed, or released on every refusal."""
        try:
            lock = acquire_project_lock(path)
        except AppError as exc:
            return SessionRefused(refusal_for(exc))
        try:
            try:
                result = migrations.migrate_project(path, lock=lock)
            except AppError as exc:
                lock.release()
                return SessionRefused(migration_refusal_for(exc))
            migrated = result.from_version != result.to_version
            try:
                store = open_project(path, lock=lock)
            except AppError as exc:
                lock.release()
                if isinstance(exc, InternalError):
                    raise
                if not migrated:
                    return SessionRefused(refusal_for(exc))
                return SessionRefused(_migrated_unverified(exc.code.value, "post_migration_open", result))
            try:
                refusal = cls._verify_migrated(store, result) if migrated else None
                if refusal is not None:
                    store.close()
                    lock.release()
                    return SessionRefused(refusal)
                with store.read() as read:
                    info = repo.get_project_info(read)
            except BaseException:
                store.close()
                lock.release()
                raise
        except BaseException:
            if lock.held and lock.open_stores == 0:  # an unexpected error before any store existed
                lock.release()
            raise
        session = cls(lock, store, info, info.created_by, _key=_SESSION_KEY)
        outcome, warnings = session._protect_on_open()
        migration = (
            MigrationOutcome(
                result.from_version,
                result.to_version,
                result.steps,
                result.backup.file_name if result.backup is not None else None,
            )
            if migrated
            else None
        )
        return SessionOpened(session, outcome, warnings, migration)

    @staticmethod
    def _verify_migrated(store: ProjectStore, result: migrations.MigrationResult) -> SessionRefusal | None:
        """The full integrity check of the version the migration reached; ``None`` when complete and sound (review
        items allowed). The file is at that version already: a failure here is reported as exactly that."""
        check = migrations.PRODUCTION_MIGRATIONS.source_check(result.to_version)
        if check is None:  # pragma: no cover - every production version has its checker
            return _migrated_unverified(ErrorCode.MIGRATION_VERIFICATION_FAILED.value, "no_checker", result)
        try:
            report = check(store)
        except AppError as exc:
            if isinstance(exc, InternalError):
                raise
            return _migrated_unverified(exc.code.value, "post_migration_check", result)
        if not report.is_sound:
            return _migrated_unverified(ErrorCode.MIGRATION_VERIFICATION_FAILED.value, "post_migration_check", result)
        return None

    def close(self) -> None:
        """Close the store, then release the lock. Idempotent; owner thread only."""
        self._check_thread()
        if self._closed:
            return
        self._closed = True
        try:
            self._search_cache.clear()
        finally:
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


def session_search_cache(session: ProjectSession) -> SearchViewCache:
    """The open session's bounded folded-view LRU cache, for the app layer's search queries only (Stage A10.2)."""
    session_store(session)  # the same type, thread and open checks
    return session._search_cache


# --- backup listing and restoration (Tier A1) ---------------------------------------------------------------------


def list_backups(session: ProjectSession) -> tuple[BackupSummary, ...]:
    """List every entry of the open project's backup folder with digests verified (read-only, content-free)."""
    if type(session) is not ProjectSession:
        raise InternalError(ErrorCode.INTERNAL, detail={"reason": "not_a_session"})
    session._require_open()
    project_id = session._project.id
    inventory = inspect_backups(session._lock.project_path, lock=session._lock, verify_digests=True)
    summaries: list[BackupSummary] = []
    for entry in inventory.backups:
        record = entry.record
        restorable = is_restorable_entry(entry) and record is not None and record.project_id == project_id
        summaries.append(
            BackupSummary(
                file_name=entry.file_name,
                size=entry.size,
                status=entry.status,
                digest_checked=entry.digest_checked,
                restorable=restorable,
                created_at=record.created_at if record is not None else None,
                purpose=record.purpose.value if record is not None else None,
                schema_version=record.schema_version if record is not None else None,
                verification=record.verification.value if record is not None else None,
                application_check=record.application_check.value if record is not None else None,
                application_findings=record.application_findings if record is not None else None,
            )
        )
    return tuple(summaries)


def _reopen_under_lock(
    lock: ProjectLock, project: Path
) -> tuple[ProjectSession, BackupOutcome, tuple[BackupWarning, ...]]:
    """Open the project file under an already-held lock and build its session, with the on-open protective backup."""
    store = open_project(project, lock=lock)
    try:
        with store.read() as read:
            info = repo.get_project_info(read)
    except BaseException:
        store.close()
        raise
    session = ProjectSession(lock, store, info, info.created_by, _key=_SESSION_KEY)
    try:
        outcome, warnings = session._protect_on_open()
    except BaseException:
        session.close()
        raise
    return session, outcome, warnings


def _refusal_with_reason(exc: AppError, reason: str) -> SessionRefusal:
    base = refusal_for(exc)
    return SessionRefusal(base.kind, base.code, reason)


def restore_backup(session: ProjectSession, backup_file_name: str) -> BackupRestored | BackupRestoreRefused:
    """Restore a verified backup of the open project, preserving the current state first (Tier A1).

    The current session is invalidated. On success the returned ``BackupRestored`` carries the session open on the
    restored project. On an expected refusal the returned ``BackupRestoreRefused`` carries a session open on the
    unchanged project (or ``None`` only if it could not be reopened). Expected refusals are returned, not raised.
    """
    if type(session) is not ProjectSession:
        raise InternalError(ErrorCode.INTERNAL, detail={"reason": "not_a_session"})
    store, _author = session._require_open()
    lock = session._lock
    project = lock.project_path
    try:
        record: BackupRecord = validate_backup_for_restore(project, backup_file_name, lock=lock)
        if record.project_id != session.project.id:
            raise ValidationError(ErrorCode.CONSTRAINT_VIOLATION, detail={"reason": "backup_project_mismatch"})
    except InternalError:
        raise
    except AppError as exc:
        return BackupRestoreRefused(refusal_for(exc), session)
    try:
        preserved = create_verified_backup(store, lock=lock, purpose=BackupPurpose.DESTRUCTIVE)
    except InternalError:
        raise
    except AppError as exc:
        return BackupRestoreRefused(_refusal_with_reason(exc, "pre_restore_backup"), session)
    # Close the old store while keeping the project lock held for the restore and the reopening.
    session._search_cache.clear()
    store.close()
    session._closed = True
    try:
        restore_verified_backup(project, backup_file_name, lock=lock)
    except InternalError:
        with suppress(InternalError):
            lock.release()
        raise
    except AppError as exc:
        refusal = refusal_for(exc)
        try:
            if exc.detail.get("reason") in {"restored_changed", "restored_missing"}:
                restore_verified_backup(project, preserved.file_name, lock=lock)
            reopened, _outcome, _warnings = _reopen_under_lock(lock, project)
        except InternalError:
            with suppress(InternalError):
                lock.release()
            raise
        except AppError:
            with suppress(InternalError):
                lock.release()
            return BackupRestoreRefused(refusal, None)
        return BackupRestoreRefused(refusal, reopened)
    try:
        new_session, outcome, warnings = _reopen_under_lock(lock, project)
    except InternalError:
        with suppress(InternalError):
            lock.release()
        raise
    except AppError as exc:
        refusal = refusal_for(exc)
        try:
            restore_verified_backup(project, preserved.file_name, lock=lock)
            rolled_back, _outcome, _warnings = _reopen_under_lock(lock, project)
        except InternalError:
            with suppress(InternalError):
                lock.release()
            raise
        except AppError:
            with suppress(InternalError):
                lock.release()
            return BackupRestoreRefused(refusal, None)
        return BackupRestoreRefused(refusal, rolled_back)
    return BackupRestored(new_session, backup_file_name, preserved.file_name, outcome, warnings)
