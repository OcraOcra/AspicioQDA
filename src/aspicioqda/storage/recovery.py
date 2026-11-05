"""Controlled hot-journal recovery with forensic preservation (ADR-004 A5b crash-recovery amendment). Stage 4.3.

A project whose rollback journal survived a crash is refused by the normal opening (``RECOVERY_REQUIRED``). Nothing
here is reachable from ``open_project``: recovery is a separate procedure in three phases, all under the caller's
held ``ProjectLock``:

1. ``inspect_journal(path, *, lock)`` -- read-only. It records identity, size, modification time and SHA-256 of the
   project file and the journal, asks SQLite through a read-only connection whether the journal is hot
   (``SQLITE_READONLY_ROLLBACK``), closes that connection, then checks with SQLite's own Windows lock bytes that no
   SQLite connection holds a lock. States: ``NO_JOURNAL``, ``HOT``, ``INERT_JOURNAL`` (not hot, no lock holder),
   ``EXTERNAL_ACTIVITY`` (a lock holder), ``INCONCLUSIVE`` (busy, errors, or the files changed while inspecting),
   ``REFUSED`` (not a recoverable AspicioQDA file). Only ``HOT`` can lead to recovery; nothing is ever changed here.
2. ``approve_recovery(inspection, *, lock)`` -- binds that exact inspected state into a single-use
   ``RecoveryAuthorization``. It guards against accidental execution; it is **not** proof of consent: the
   application must put a real user confirmation in front of it (Stage 5), disclosing that the committed schema
   version cannot be known before recovery.
3. ``recover_project(path, *, lock, authorization, registry)`` -- execution:

   a. consume the authorization (single use, whatever happens next); re-inspect: still ``HOT`` and exactly the
      approved state, the project file writable;
   b. prepare ``<project>.recovery`` (a real, unaliased directory in a supported location; paths within 259 UTF-16
      units) and check free space for both files plus 64 MiB;
   c. take SQLite's lock bytes on an independent handle (no SQLite connection can then read, write or roll back),
      copy the project file and the journal byte for byte into ``.partial-<stamp>-<random>/database.bin`` and
      ``journal.bin`` (neutral names SQLite cannot pair), re-hash live files and copies, compare everything with
      the approved state, write a content-free ``manifest.json`` and publish the folder by a no-replace rename;
      release the lock bytes. Any failure refuses recovery (``RECOVERY_REFUSED``) and removes only this call's own
      unpublished files;
   c'. publish the recovery-pending marker ``<project>.recovery-pending`` (``storage.recovery_marker``: exclusive
      temporary file, flush, no-replace move) naming the preservation folder. If that fails, recovery is refused
      (``RECOVERY_REFUSED(marker_publication_failed)``) and no rollback is started. From here on the normal opening
      refuses the project until the marker is removed;
   d. immediately before the rollback, the journal and project file must still be the approved, unchanged files;
      otherwise ``ATTEMPTED_NOT_VERIFIED(state_changed_before_rollback)`` with uncertain provenance (another program
      may have acted; this is never attributed);
   e. SQLite rolls back: ``connection.run_recovery_rollback`` (``mode=rw``, DBCONFIG switches only, then
      ``BEGIN IMMEDIATE; COMMIT``). The application never edits, truncates, renames, replaces or deletes a journal;
   f. verification: no journal left; the committed ``user_version`` decides the checks. Newer than the registry ->
      ``ATTEMPTED_NOT_VERIFIED(future_version)``, not opened. Otherwise the verification opening
      ``connection.open_pending_for_verification`` (every ``open_existing`` safeguard and the complete A5b policy,
      but requiring this recovery's exact marker), the exact schema of that version, ``integrity_check``,
      ``foreign_key_check``, one project row, then that version's registered application checker (complete; no
      corruption, no violation; review findings allowed). ``RECOVERED`` only if all pass; an older version reports
      ``migration_required``;
   g. after every check of f passed, the preservation must verify completely and equal what this call preserved, and
      the marker is then removed as the final step, only if it is still exactly the file published in c'.
      ``RECOVERED`` (with ``marker="removed"``) only if all of this succeeded. A failed evidence check
      (``ATTEMPTED_NOT_VERIFIED(preservation_unverified)``) or a removal that fails
      (``ATTEMPTED_NOT_VERIFIED(marker_removal_failed)``), like every other outcome, keeps the marker
      (``marker="retained"``) and the preservation: the project stays blocked.

**Pending recoveries (ADR-004 recovery-quarantine amendment).** While a marker exists, the normal opening, project
creation, migration and backups are refused, and a new recovery is refused too (``inspect_journal`` reports
``REFUSED(recovery_pending)``): rollback is never restarted automatically and no authorization is reused. Restarting
a pending recovery whose journal remains needs a separately authorized procedure (not in Stage 4.3b). A pending
project whose journal is gone can be finalized later:

4. ``verify_pending_recovery(path, *, lock, registry)`` -- requires a recognized marker naming a completed
   preservation that verifies completely (Stage 4.3c: real unaliased folders holding exactly the strictly valid
   manifest and both copies, each a plain file hashed while held, recomputed sizes and SHA-256 equal to the manifest)
   and no companion files; runs the checks of step f again through the verification opening and binds
   the result to the project file's identity, size, time and SHA-256, to the marker's exact state and to the verified
   evidence (identity, time and digest of the manifest and both copies). ``VERIFIED``
   or ``NOT_VERIFIED(reason)``; provenance is always ``uncertain`` (who rolled back cannot be known).
5. ``approve_finalization(verification, *, lock)`` -- a separate, single-use ``FinalizationAuthorization`` for one
   ``VERIFIED`` result. Like ``approve_recovery`` it is a safeguard against accidental execution, **not** proof of
   consent: the application must put a real user confirmation in front of it (Stage 5), disclosing the uncertain
   provenance. The evidence is verified again first; any change refuses (``preservation_changed``).
6. ``finalize_recovery(path, *, lock, authorization)`` -- consumes the authorization, revalidates everything (no
   companion files, the same project file and digest, the same marker, the preservation re-hashed and unchanged) and
   removes exactly that marker. Any difference refuses (``RECOVERY_REFUSED``) and leaves the marker.

**Inert-journal resolution (ADR-004 inert-journal amendment; Stage 4.4a-R2).** A journal SQLite does not report hot
(typically a writer killed before COMMIT with no page written to the project file) is never touched automatically. It
may be set aside only by ``inspect_journal`` (``INERT_JOURNAL``) -> ``approve_inert_resolution`` (its own single-use
authorization) -> ``resolve_inert_journal``: on the validated runtime, a fresh classification; then, while SQLite's
lock bytes are held **and** the journal is held by one handle with read and delete access that shares only reading,
revalidation of identities, sizes, times and digests, the mandatory forensic preservation, the marker (kind
``inert_resolution_pending``), and the move of that same handle into an exclusively created
``<project>.recovery/set-aside-<preservation>/journal.inert`` without replacement; its identity and digest are checked
again. Then the full verification of ``recover_project`` step f, the evidence and the set-aside journal, and only then
the marker's removal: ``INERT_JOURNAL_SET_ASIDE``. Any failure after the marker's publication is
``SET_ASIDE_NOT_VERIFIED`` with the marker, the preservation and the journal kept; the later verification and its
separate approval finalize such a project, and also require the set-aside journal to equal the preserved one. The
journal's bytes are never edited, it is never deleted and SQLite's rollback is never simulated.

**SQLite runtime (fail-closed; ADR-004 *Recovery runtime policy*).** SQLite before 3.53.3 lacks the fix for the
2026-06-24 report that a crafted hot journal can make the rollback delete an arbitrary file (check-ins ``6d8da8861c``
/ ``9471fa2c9c``). Recovery therefore runs only on a validated runtime: ``recover_project`` calls
``connection.require_validated_recovery_runtime`` before it consumes its authorization or preserves anything, and
``connection.run_recovery_rollback`` checks again before it connects. The check compares the loaded library's exact
version, ``sqlite_source_id()`` and compile-options digest with a private allowlist; a version number alone never
counts. An unvalidated runtime refuses (``RECOVERY_REFUSED(sqlite_runtime_unvalidated)``) with nothing changed. There
is no override. Inspections report ``runtime_validated``. The allowlist is not proof that the DLL is authentic:
release packaging verifies the bundled library separately.
"""

import json
import os
import shutil
import sqlite3
import stat
import threading
import uuid
import weakref
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Final, Literal

from aspicioqda.domain.digests import sha256_chunks
from aspicioqda.domain.errors import AppError, DetailValue, ErrorCode, InternalError, StorageError
from aspicioqda.domain.records import utc_now
from aspicioqda.storage import schema
from aspicioqda.storage.connection import (
    open_pending_for_verification,
    probe_hot_journal,
    recovery_runtime_validated,
    require_validated_recovery_runtime,
    run_recovery_rollback,
)
from aspicioqda.storage.fsops import (
    FileIdentity,
    identity_of,
    is_reparse_point,
    open_for_relocation,
    open_held_reader,
    release_sqlite_lock_bytes,
    rename_no_replace,
    rename_open_file_no_replace,
    sha256_of_descriptor,
    try_hold_sqlite_lock_bytes,
)
from aspicioqda.storage.header import check_stable_fields, companion_path, find_sidecars, read_header
from aspicioqda.storage.integrity import IntegrityReport, Severity
from aspicioqda.storage.location import canonical_project_path, require_supported_location, same_project_path
from aspicioqda.storage.locking import ProjectLock, require_lock
from aspicioqda.storage.migrations import PRODUCTION_MIGRATIONS, MigrationRegistry
from aspicioqda.storage.recovery_marker import (
    INERT_MARKER_KIND,
    MARKER_KIND,
    MarkerState,
    inspect_marker,
    is_preservation_name,
    marker_blocks,
    publish_marker,
    remove_marker,
)

RECOVERY_SUFFIX: Final = ".recovery"
DATABASE_COPY: Final = "database.bin"
JOURNAL_COPY: Final = "journal.bin"
MANIFEST: Final = "manifest.json"
MAX_PATH_UTF16: Final = 259
#: Provisional space margin on top of both files (not a measured threshold).
SPACE_MARGIN_BYTES: Final = 64 * 1024 * 1024
_CHUNK: Final = 1024 * 1024
_JOURNAL: Final = "-journal"


class JournalState(StrEnum):
    NO_JOURNAL = "no_journal"
    HOT = "hot"
    INERT_JOURNAL = "inert_journal"
    EXTERNAL_ACTIVITY = "external_activity"
    INCONCLUSIVE = "inconclusive"
    REFUSED = "refused"


class RecoveryStatus(StrEnum):
    RECOVERED = "recovered"
    ATTEMPTED_NOT_VERIFIED = "attempted_not_verified"


class PendingStatus(StrEnum):
    VERIFIED = "verified"
    NOT_VERIFIED = "not_verified"


type MarkerDisposition = Literal["removed", "retained"]


@dataclass(frozen=True, slots=True)
class FileState:
    """A file as inspected: identity, size, modification time and SHA-256 (no path, no content)."""

    identity: FileIdentity
    size: int
    mtime_ns: int
    sha256: str


@dataclass(frozen=True, slots=True, weakref_slot=True, eq=False)
class JournalInspection:
    """What ``inspect_journal`` found. Only a ``HOT`` inspection can be approved."""

    state: JournalState
    reason: str
    probe: str
    provisional_version: int | None
    database: FileState | None
    journal: FileState | None
    project_path: Path = field(repr=False)
    serial: str = field(repr=False)
    _lock: ProjectLock = field(repr=False)
    runtime_validated: bool = field(default_factory=recovery_runtime_validated)


@dataclass(frozen=True, slots=True, weakref_slot=True, eq=False)
class RecoveryAuthorization:
    """Approval of one inspected ``HOT`` state. Single-use; a safeguard against accidental execution only."""

    serial: str
    inspection_serial: str
    database: FileState
    journal: FileState
    project_path: Path = field(repr=False)
    _lock: ProjectLock = field(repr=False)
    _key: object = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if self._key is not _AUTHORIZATION_KEY:
            raise InternalError(ErrorCode.RECOVERY_AUTHORIZATION_INVALID, detail={"reason": "not_issued"})


@dataclass(frozen=True, slots=True)
class Preservation:
    """A published forensic preservation (evidence, not a backup)."""

    folder_name: str
    database_size: int
    database_sha256: str
    journal_size: int
    journal_sha256: str
    created_at: str
    path: Path = field(repr=False)


@dataclass(frozen=True, slots=True)
class RecoveryOutcome:
    """The result of an executed recovery (refusals raise ``StorageError(RECOVERY_REFUSED)`` instead)."""

    status: RecoveryStatus
    reason: str | None
    cause: str | None
    provenance: Literal["this_recovery", "uncertain"]
    preservation: Preservation
    provisional_version: int | None
    committed_version: int | None
    migration_required: bool
    review_findings: int
    marker: MarkerDisposition


@dataclass(frozen=True, slots=True)
class Evidence:
    """A completed forensic preservation as verified: the folder name and, for the manifest and both copies, the
    identity, size, modification time and recomputed SHA-256 (no path, no content)."""

    folder_name: str
    manifest: FileState
    database: FileState
    journal: FileState
    #: For an inert-journal resolution: the set-aside journal (identity, time, digest), else ``None``.
    set_aside: FileState | None = None


@dataclass(frozen=True, slots=True, weakref_slot=True, eq=False)
class PendingVerification:
    """What ``verify_pending_recovery`` found. Only a ``VERIFIED`` result can be approved for finalization.

    ``database`` and ``marker`` bind the result to the exact project file and marker that were verified.
    """

    status: PendingStatus
    reason: str | None
    cause: str | None
    provenance: Literal["uncertain"]
    committed_version: int | None
    migration_required: bool
    review_findings: int
    preservation_name: str
    database: FileState = field(repr=False)
    marker: MarkerState = field(repr=False)
    evidence: Evidence = field(repr=False)
    project_path: Path = field(repr=False)
    serial: str = field(repr=False)
    _lock: ProjectLock = field(repr=False)
    #: ``recovery_pending`` (a hot-journal rollback) or ``inert_resolution_pending`` (an inert journal set aside).
    marker_kind: str = MARKER_KIND


@dataclass(frozen=True, slots=True, weakref_slot=True, eq=False)
class FinalizationAuthorization:
    """Approval to remove one verified marker. Single-use; a safeguard against accidental execution only."""

    serial: str
    verification_serial: str
    database: FileState
    marker: MarkerState
    preservation_name: str
    evidence: Evidence
    project_path: Path = field(repr=False)
    _lock: ProjectLock = field(repr=False)
    _key: object = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if self._key is not _AUTHORIZATION_KEY:
            raise InternalError(ErrorCode.RECOVERY_AUTHORIZATION_INVALID, detail={"reason": "not_issued"})


_AUTHORIZATION_KEY: Final = object()
_GUARD: Final = threading.Lock()
_INSPECTIONS: Final[weakref.WeakValueDictionary[str, JournalInspection]] = weakref.WeakValueDictionary()
_AUTHORIZATIONS: Final[weakref.WeakValueDictionary[str, RecoveryAuthorization]] = weakref.WeakValueDictionary()
_VERIFICATIONS: Final[weakref.WeakValueDictionary[str, PendingVerification]] = weakref.WeakValueDictionary()
_FINALIZATIONS: Final[weakref.WeakValueDictionary[str, FinalizationAuthorization]] = weakref.WeakValueDictionary()
_APPROVED: Final[set[str]] = set()
_USED: Final[set[str]] = set()


def _refuse(reason: str, **extra: DetailValue) -> StorageError:
    return StorageError(ErrorCode.RECOVERY_REFUSED, detail={"reason": reason, **extra})


def _invalid(reason: str) -> InternalError:
    return InternalError(ErrorCode.RECOVERY_AUTHORIZATION_INVALID, detail={"reason": reason})


# --- phase 1: read-only inspection ----------------------------------------------------------------------------------


def inspect_journal(path: Path, *, lock: ProjectLock) -> JournalInspection:
    """Classify the project's journal without changing anything (see the module docstring)."""
    project = canonical_project_path(path)
    require_lock(lock, project)
    inspection = _inspect(project, lock)
    with _GUARD:
        _INSPECTIONS[inspection.serial] = inspection
    return inspection


def _plain(path: Path) -> os.stat_result | None:
    try:
        info = os.lstat(path)
    except OSError:
        return None
    if is_reparse_point(info) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        return None
    return info


def _file_state(path: Path) -> FileState:
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0))
    try:
        info = os.fstat(fd)
        size, digest = sha256_of_descriptor(fd)
    finally:
        os.close(fd)
    return FileState(identity_of(info), size, info.st_mtime_ns, digest)


def _sqlite_locks_free(project: Path) -> bool:
    """Whether no SQLite connection holds any lock on the file (checked with SQLite's own lock bytes)."""
    fd = os.open(project, os.O_RDONLY | getattr(os, "O_BINARY", 0))
    try:
        if try_hold_sqlite_lock_bytes(fd):
            release_sqlite_lock_bytes(fd)
            return True
        return False
    finally:
        os.close(fd)


def _inspect(project: Path, lock: ProjectLock) -> JournalInspection:
    serial = uuid.uuid4().hex

    def result(
        state: JournalState,
        reason: str,
        probe: str = "-",
        version: int | None = None,
        database: FileState | None = None,
        journal: FileState | None = None,
    ) -> JournalInspection:
        return JournalInspection(state, reason, probe, version, database, journal, project, serial, lock)

    journal_path = companion_path(project, _JOURNAL)
    if marker_blocks(project):  # a pending recovery is never restarted here (ADR-004 recovery-quarantine amendment)
        return result(JournalState.REFUSED, "recovery_pending")
    sidecars = find_sidecars(project)
    if sidecars.wal or sidecars.shm:
        return result(JournalState.REFUSED, "wal_companion_files")
    if not sidecars.journal:
        return result(JournalState.NO_JOURNAL, "no_journal")
    database_info = _plain(project)
    if database_info is None:
        return result(JournalState.REFUSED, "project_file")
    if _plain(journal_path) is None:
        return result(JournalState.REFUSED, "journal_file")
    try:
        header = read_header(project)
        check_stable_fields(header)  # user_version is provisional with a journal present: never decisive here
    except AppError:
        return result(JournalState.REFUSED, "not_a_recoverable_project")
    version = header.user_version
    if database_info.st_size < header.page_size:
        return result(JournalState.REFUSED, "project_file_too_small", version=version)
    try:
        before = (_file_state(project), _file_state(journal_path))
        verdict, probe = probe_hot_journal(project)  # opened and closed before any raw lock is taken
        locks_free = _sqlite_locks_free(project)
        after = (_file_state(project), _file_state(journal_path))
    except OSError:
        return result(JournalState.INCONCLUSIVE, "unreadable", version=version)
    if before != after:
        return result(JournalState.INCONCLUSIVE, "state_changed_during_inspection", probe, version)
    database, journal = before
    if verdict == "inconclusive":
        return result(JournalState.INCONCLUSIVE, "probe_inconclusive", probe, version, database, journal)
    if not locks_free:
        return result(JournalState.EXTERNAL_ACTIVITY, "sqlite_lock_held", probe, version, database, journal)
    if verdict == "hot":
        return result(JournalState.HOT, "sqlite_reports_hot_journal", probe, version, database, journal)
    return result(JournalState.INERT_JOURNAL, "sqlite_reports_not_hot", probe, version, database, journal)


# --- phase 2: approval ----------------------------------------------------------------------------------------------


def approve_recovery(inspection: JournalInspection, *, lock: ProjectLock) -> RecoveryAuthorization:
    """Bind one ``HOT`` inspection into a single-use authorization (Stage 5 puts the user's confirmation first)."""
    if type(inspection) is not JournalInspection:
        raise _invalid("not_an_inspection")
    with _GUARD:
        if _INSPECTIONS.get(getattr(inspection, "serial", "")) is not inspection:
            raise _invalid("not_an_inspection")
    require_lock(lock, inspection.project_path)
    if inspection._lock is not lock:
        raise _invalid("other_lock")
    if inspection.state is not JournalState.HOT or inspection.database is None or inspection.journal is None:
        raise _refuse("not_hot", state=inspection.state.value)
    with _GUARD:
        if inspection.serial in _APPROVED:
            raise _invalid("already_approved")
        _APPROVED.add(inspection.serial)
        authorization = RecoveryAuthorization(
            uuid.uuid4().hex,
            inspection.serial,
            inspection.database,
            inspection.journal,
            inspection.project_path,
            lock,
            _key=_AUTHORIZATION_KEY,
        )
        _AUTHORIZATIONS[authorization.serial] = authorization
    return authorization


# --- phase 3: execution ---------------------------------------------------------------------------------------------


def recover_project(
    path: Path,
    *,
    lock: ProjectLock,
    authorization: RecoveryAuthorization,
    registry: MigrationRegistry = PRODUCTION_MIGRATIONS,
) -> RecoveryOutcome:
    """Preserve, let SQLite roll back, and verify (see the module docstring). Refusals raise ``RECOVERY_REFUSED``."""
    project = canonical_project_path(path)
    require_lock(lock, project)
    require_validated_recovery_runtime()  # fail closed before anything is consumed, preserved or rolled back
    approved = _consume(authorization)
    if not same_project_path(approved.project_path, project) or approved._lock is not lock:
        raise _invalid("other_project_or_lock")
    current = _inspect(project, lock)
    if current.state is not JournalState.HOT:
        raise _refuse("not_hot", state=current.state.value)
    if (current.database, current.journal) != (approved.database, approved.journal):
        raise _refuse("state_changed")
    if not os.access(project, os.W_OK):
        raise _refuse("read_only")
    folder = companion_path(project, RECOVERY_SUFFIX)
    now = datetime.now(UTC)
    stamp = f"{now:%Y%m%dT%H%M%S}{now.microsecond // 1000:03d}Z-{uuid.uuid4().hex[:8]}"
    partial, final = folder / f".partial-{stamp}", folder / stamp
    _check_lengths(partial, final)
    _prepare_folder(folder)
    _check_space(folder, approved.database.size + approved.journal.size)
    preservation = _preserve(project, approved, partial, final, current.provisional_version)
    marker = _publish_marker(project, preservation)  # before anything that can roll back; refuses on failure

    def unverified(reason: str, *, cause: str | None = None, committed: int | None = None) -> RecoveryOutcome:
        provenance: Literal["this_recovery", "uncertain"] = (
            "uncertain" if reason == "state_changed_before_rollback" else "this_recovery"
        )
        return RecoveryOutcome(
            RecoveryStatus.ATTEMPTED_NOT_VERIFIED,
            reason,
            cause,
            provenance,
            preservation,
            current.provisional_version,
            committed,
            False,
            0,
            "retained",
        )

    if not _unchanged(project, approved):
        return unverified("state_changed_before_rollback")
    try:
        run_recovery_rollback(project)
    except AppError as exc:
        return unverified("rollback_error", cause=exc.code.value)
    checked = _verify(project, lock, registry, marker)
    if checked.reason is not None:
        return unverified(checked.reason, cause=checked.cause, committed=checked.committed_version)
    # The final steps: verify the evidence against what this call preserved, then remove this recovery's own marker,
    # only if it is still exactly the published file. RECOVERED only if both succeed (Stage 4.3d): otherwise the
    # recovery is not certified as complete, and the marker and the preservation stay.
    if not _evidence_matches(project, preservation):
        return unverified("preservation_unverified", committed=checked.committed_version)
    if not _finalize_marker(project, marker):
        return unverified("marker_removal_failed", committed=checked.committed_version)
    return RecoveryOutcome(
        RecoveryStatus.RECOVERED,
        None,
        None,
        "this_recovery",
        preservation,
        current.provisional_version,
        checked.committed_version,
        checked.migration_required,
        checked.review_findings,
        "removed",
    )


def _publish_marker(project: Path, preservation: Preservation, kind: str = MARKER_KIND) -> MarkerState:
    try:
        return publish_marker(project, preservation.folder_name, utc_now(), kind)
    except AppError as exc:
        raise _refuse("marker_publication_failed", cause=exc.code.value) from None


def _finalize_marker(project: Path, marker: MarkerState) -> bool:
    """Remove exactly ``marker``; False (the marker stays and keeps blocking) on any doubt or failure."""
    return remove_marker(project, marker)


def _consume(authorization: RecoveryAuthorization) -> RecoveryAuthorization:
    if (
        type(authorization) is not RecoveryAuthorization
        or getattr(authorization, "_key", None) is not _AUTHORIZATION_KEY
    ):
        raise _invalid("not_issued")
    with _GUARD:
        if _AUTHORIZATIONS.get(getattr(authorization, "serial", "")) is not authorization:
            raise _invalid("not_issued")
        if authorization.serial in _USED:
            raise _invalid("already_used")
        _USED.add(authorization.serial)
    return authorization


def _stat_matches(path: Path, expected: FileState) -> bool:
    info = _plain(path)
    return (
        info is not None
        and identity_of(info) == expected.identity
        and info.st_size == expected.size
        and info.st_mtime_ns == expected.mtime_ns
    )


def _unchanged(project: Path, approved: RecoveryAuthorization) -> bool:
    """The approved files are still in place, unchanged (identity, size, time), and no WAL appeared."""
    sidecars = find_sidecars(project)
    if sidecars.wal or sidecars.shm or not sidecars.journal:
        return False
    return _stat_matches(project, approved.database) and _stat_matches(
        companion_path(project, _JOURNAL), approved.journal
    )


# --- folder, lengths, space -------------------------------------------------------------------------------------


def _utf16(path: Path) -> int:
    return len(os.fspath(path).encode("utf-16-le")) // 2


def _check_lengths(partial: Path, final: Path) -> None:
    longest = max(_utf16(p / name) for p in (partial, final) for name in (DATABASE_COPY, JOURNAL_COPY, MANIFEST))
    if longest > MAX_PATH_UTF16:
        raise _refuse("path_too_long")


def _prepare_folder(folder: Path) -> None:
    try:
        info: os.stat_result | None = os.lstat(folder)
    except FileNotFoundError:
        info = None
    except OSError:
        raise _refuse("recovery_folder") from None
    if info is None:
        try:
            os.mkdir(folder)
        except FileExistsError:
            pass
        except OSError:
            raise _refuse("recovery_folder") from None
        try:
            info = os.lstat(folder)
        except OSError:
            raise _refuse("recovery_folder") from None
    if is_reparse_point(info) or not stat.S_ISDIR(info.st_mode):
        raise _refuse("recovery_folder_not_a_directory")
    try:
        real = Path(os.path.realpath(folder, strict=True))
    except OSError:
        raise _refuse("recovery_folder") from None
    if not same_project_path(real, folder):
        raise _refuse("recovery_folder_alias")
    try:
        require_supported_location(folder)
    except AppError as exc:
        raise _refuse("recovery_folder_location", cause=exc.code.value) from None


def _check_space(folder: Path, needed: int) -> None:
    try:
        free = shutil.disk_usage(folder).free
    except OSError:
        raise _refuse("free_space_unknown") from None
    if free < needed + SPACE_MARGIN_BYTES:
        raise _refuse("insufficient_space")


# --- forensic preservation --------------------------------------------------------------------------------------


def _copy(source_fd: int, target: Path, created: list[tuple[Path, FileIdentity]]) -> tuple[int, str]:
    """Copy everything readable from ``source_fd`` into a new file ``target``; return size and SHA-256 of the data."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOINHERIT", 0)
    out = os.open(target, flags, 0o600)
    total = 0
    try:
        created.append((target, identity_of(os.fstat(out))))
        os.lseek(source_fd, 0, os.SEEK_SET)

        def chunks() -> Iterator[bytes]:
            nonlocal total
            while chunk := os.read(source_fd, _CHUNK):
                view = memoryview(chunk)
                while view:
                    view = view[os.write(out, view) :]
                total += len(chunk)
                yield chunk

        digest = sha256_chunks(chunks())
        os.fsync(out)
    finally:
        os.close(out)
    return total, digest


def _digest_file(path: Path) -> tuple[int, str]:
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0))
    try:
        return sha256_of_descriptor(fd)
    finally:
        os.close(fd)


def _write_new(target: Path, data: bytes, created: list[tuple[Path, FileIdentity]]) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOINHERIT", 0)
    out = os.open(target, flags, 0o600)
    try:
        created.append((target, identity_of(os.fstat(out))))
        view = memoryview(data)
        while view:
            view = view[os.write(out, view) :]
        os.fsync(out)
    finally:
        os.close(out)


def _remove_own(partial: Path, created: list[tuple[Path, FileIdentity]], folder_identity: FileIdentity | None) -> bool:
    """Remove this call's own unpublished files and folder. True if anything had to be left behind."""
    left = False
    for path, identity in created:
        info = _plain(path)
        if info is None:
            left = left or os.path.lexists(path)
            continue
        if identity_of(info) != identity:
            left = True
            continue
        try:
            os.remove(path)
        except OSError:
            left = True
    if folder_identity is not None:
        try:
            info = os.lstat(partial)
            if identity_of(info) == folder_identity:
                os.rmdir(partial)
            else:
                left = True
        except FileNotFoundError:
            pass
        except OSError:
            left = True
    return left


def _preserve(
    project: Path, approved: RecoveryAuthorization, partial: Path, final: Path, provisional: int | None
) -> Preservation:
    """Copy the approved pair under SQLite's lock bytes, verify it and publish it (see the module docstring)."""
    journal_path = companion_path(project, _JOURNAL)
    try:
        fd = os.open(project, os.O_RDONLY | getattr(os, "O_BINARY", 0))
    except OSError:
        raise _refuse("preservation_failed") from None
    held = False
    try:
        try:
            held = try_hold_sqlite_lock_bytes(fd)
        except OSError:
            raise _refuse("preservation_failed") from None
        if not held:
            raise _refuse("sqlite_lock_held")
        if not (_stat_matches(project, approved.database) and _stat_matches(journal_path, approved.journal)):
            raise _refuse("state_changed")
        try:
            journal_fd = open_held_reader(journal_path)  # nobody may write, rename or delete it meanwhile
        except OSError:
            raise _refuse("preservation_failed") from None
        try:
            return _preserve_pair(
                project, fd, journal_fd, approved.database, approved.journal, partial, final, provisional, _PROBE_HOT
            )
        finally:
            os.close(journal_fd)
    finally:
        try:
            if held:
                release_sqlite_lock_bytes(fd)
        finally:
            os.close(fd)


_PROBE_HOT: Final = "SQLITE_READONLY_ROLLBACK"
_PROBE_INERT: Final = "SQLITE_OK"


def _preserve_pair(
    project: Path,
    fd: int,
    journal_fd: int,
    database: FileState,
    journal: FileState,
    partial: Path,
    final: Path,
    provisional: int | None,
    probe: str,
) -> Preservation:
    """Copy both files from the caller's held handles, compare everything with the approved state, write the manifest
    and publish the folder. The caller holds SQLite's lock bytes and the journal handle; own files are removed on
    failure."""
    journal_path = companion_path(project, _JOURNAL)
    created: list[tuple[Path, FileIdentity]] = []
    folder_identity: FileIdentity | None = None
    published = False
    try:
        try:
            os.mkdir(partial)
            folder_identity = identity_of(os.lstat(partial))
            database_copy = _copy(fd, partial / DATABASE_COPY, created)
            journal_copy = _copy(journal_fd, partial / JOURNAL_COPY, created)
            live = (sha256_of_descriptor(fd), sha256_of_descriptor(journal_fd))
            copies = (_digest_file(partial / DATABASE_COPY), _digest_file(partial / JOURNAL_COPY))
        except OSError:
            raise _refuse("preservation_failed") from None
        expected = ((database.size, database.sha256), (journal.size, journal.sha256))
        if (database_copy, journal_copy) != expected or live != expected or copies != expected:
            raise _refuse("state_changed")
        if not (_stat_matches(project, database) and _stat_matches(journal_path, journal)):
            raise _refuse("state_changed")
        created_at = utc_now()
        manifest = {
            "format": 1,
            "kind": "forensic_preservation",
            "not_a_backup": True,
            "created_at": created_at,
            "database": {"file": DATABASE_COPY, "size": database.size, "sha256": database.sha256},
            "journal": {"file": JOURNAL_COPY, "size": journal.size, "sha256": journal.sha256},
            "provisional_user_version": provisional,
            "sqlite_version": sqlite3.sqlite_version,
            "probe": probe,
        }
        data = json.dumps(manifest, sort_keys=True, indent=1, ensure_ascii=True).encode("ascii") + b"\n"
        try:
            _write_new(partial / MANIFEST, data, created)
            rename_no_replace(partial, final)
        except OSError:
            raise _refuse("preservation_failed") from None
        except StorageError as exc:
            raise _refuse("preservation_failed", cause=exc.code.value) from None
        published = True
        return Preservation(final.name, database.size, database.sha256, journal.size, journal.sha256, created_at, final)
    except BaseException as exc:
        if not published and _remove_own(partial, created, folder_identity) and isinstance(exc, AppError):
            raise type(exc)(exc.code, entity_ids=exc.entity_ids, detail={**exc.detail, "orphan_left": True}) from None
        raise


# --- verification ---------------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Checked:
    """The result of the post-rollback checks: ``reason`` is ``None`` only if every check passed."""

    reason: str | None
    cause: str | None = None
    committed_version: int | None = None
    migration_required: bool = False
    review_findings: int = 0


def _verify(project: Path, lock: ProjectLock, registry: MigrationRegistry, marker: MarkerState) -> _Checked:
    """Every check for the committed version, through the verification opening bound to ``marker``. Never writes."""
    if find_sidecars(project).any:
        return _Checked("journal_still_present")
    try:
        header = read_header(project)
        check_stable_fields(header)
    except AppError as exc:
        return _Checked("header", exc.code.value)
    version = header.user_version
    if version < 1:
        return _Checked("user_version_unset", committed_version=version)
    if version > registry.latest:
        return _Checked("future_version", committed_version=version)  # not opened, migrated or changed further
    try:
        store = open_pending_for_verification(project, lock=lock, marker=marker, max_user_version=registry.latest)
    except AppError as exc:
        return _Checked("open_refused", exc.code.value, version)
    try:
        try:
            with store.read() as read:
                missing, unexpected, changed = schema.compare_schema(read, registry.expected_schema(version))
                if missing or unexpected or changed:
                    return _Checked("schema", committed_version=version)
                if read.query("SELECT * FROM pragma_integrity_check") != [("ok",)]:
                    return _Checked("integrity_check", committed_version=version)
                if read.query("SELECT * FROM pragma_foreign_key_check"):
                    return _Checked("foreign_keys", committed_version=version)
                if read.query("SELECT count(*) FROM project_info") != [(1,)]:
                    return _Checked("project_row", committed_version=version)
        except AppError as exc:
            return _Checked("unreadable", exc.code.value, version)
        check = registry.source_check(version)
        if check is None:
            return _Checked("application_check_unavailable", committed_version=version)
        try:
            report = check(store)
        except AppError as exc:
            return _Checked("application_check_error", exc.code.value, version)
        if type(report) is not IntegrityReport or report.level != "full" or not report.complete:
            return _Checked("application_check_incomplete", committed_version=version)
        if any(v.severity is Severity.CORRUPTION for v in report.violations):
            return _Checked("corruption", committed_version=version)
        if any(v.severity is Severity.VIOLATION for v in report.violations):
            return _Checked("application_violations", committed_version=version)
        review = sum(1 for v in report.violations if v.severity is Severity.REVIEW)
    finally:
        store.close()
    return _Checked(None, None, version, version < registry.latest, review)


# --- pending recoveries: later verification and finalization ---------------------------------------------------


_MAX_MANIFEST_BYTES: Final = 64 * 1024
_MANIFEST_KEYS: Final = frozenset(
    {"format", "kind", "not_a_backup", "created_at", "database", "journal", "provisional_user_version",
     "sqlite_version", "probe"}
)  # fmt: skip
_HEX: Final = frozenset("0123456789abcdef")


def _real_directory(path: Path) -> bool:
    """One real directory, no reparse point, no alias (the resolved path is the path itself)."""
    try:
        info = os.lstat(path)
        real = Path(os.path.realpath(path, strict=True))
    except OSError:
        return False
    return not is_reparse_point(info) and stat.S_ISDIR(info.st_mode) and same_project_path(real, path)


def _held_state(path: Path) -> FileState:
    """Hash one plain file while holding it (no writer, rename or delete meanwhile); refuses anything else."""
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        raise _refuse("preservation_missing") from None
    except OSError:
        raise _refuse("preservation_unreadable") from None
    if is_reparse_point(info) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise _refuse("preservation_unsafe")
    try:
        fd = open_held_reader(path)
    except FileNotFoundError:
        raise _refuse("preservation_missing") from None
    except OSError:
        raise _refuse("preservation_unreadable") from None
    try:
        opened = os.fstat(fd)
        size, digest = sha256_of_descriptor(fd)
    except OSError:
        raise _refuse("preservation_unreadable") from None
    finally:
        os.close(fd)
    if identity_of(opened) != identity_of(info) or size != opened.st_size:
        raise _refuse("preservation_unsafe")
    return FileState(identity_of(opened), size, opened.st_mtime_ns, digest)


def _recorded(entry: object, file_name: str) -> tuple[int, str] | None:
    if type(entry) is not dict or set(entry) != {"file", "size", "sha256"} or entry["file"] != file_name:
        return None
    size, digest = entry["size"], entry["sha256"]
    if type(size) is not int or size < 0 or type(digest) is not str or len(digest) != 64 or not set(digest) <= _HEX:
        return None
    return size, digest


def _manifest_record(path: Path) -> tuple[tuple[int, str], tuple[int, str]]:
    """The recorded (size, SHA-256) of both copies from a strictly valid manifest; refuses anything else."""
    try:
        with open(path, "rb") as handle:
            data = handle.read(_MAX_MANIFEST_BYTES + 1)
    except OSError:
        raise _refuse("preservation_unreadable") from None
    try:
        manifest = json.loads(data.decode("ascii"))
    except UnicodeDecodeError, ValueError:
        raise _refuse("preservation_manifest_invalid") from None
    if (
        len(data) > _MAX_MANIFEST_BYTES
        or type(manifest) is not dict
        or set(manifest) != _MANIFEST_KEYS
        or type(manifest["format"]) is not int
        or manifest["format"] != 1
        or manifest["kind"] != "forensic_preservation"
        or manifest["not_a_backup"] is not True
        or type(manifest["created_at"]) is not str
        or type(manifest["sqlite_version"]) is not str
        or manifest["probe"] not in {_PROBE_HOT, _PROBE_INERT}
        or not (manifest["provisional_user_version"] is None or type(manifest["provisional_user_version"]) is int)
    ):
        raise _refuse("preservation_manifest_invalid")
    database = _recorded(manifest["database"], DATABASE_COPY)
    journal = _recorded(manifest["journal"], JOURNAL_COPY)
    if database is None or journal is None:
        raise _refuse("preservation_manifest_invalid")
    return database, journal


def _check_preservation(project: Path, name: str) -> Evidence:
    """Verify a completed preservation completely; refuses (``RECOVERY_REFUSED``) on any doubt. Never changes it.

    The recovery folder and the preservation folder must be real, unaliased directories holding exactly the
    manifest and the two copies, each one plain file that is hashed while held. The manifest must be strictly valid,
    and the recomputed size and SHA-256 of each copy must equal its record. Reasons: ``preservation_missing``,
    ``preservation_unsafe``, ``preservation_unreadable``, ``preservation_inconsistent``,
    ``preservation_manifest_invalid``, ``preservation_mismatch``.

    Limit: the manifest is the only persistent record. A preservation rewritten consistently (copies and manifest)
    before a verification cannot be told from the original; any change after it is caught by the bound ``Evidence``.
    """
    if not is_preservation_name(name):
        raise _refuse("preservation_missing")
    recovery_folder = companion_path(project, RECOVERY_SUFFIX)
    folder = recovery_folder / name
    for directory in (recovery_folder, folder):
        if not os.path.lexists(directory):
            raise _refuse("preservation_missing")
        if not _real_directory(directory):
            raise _refuse("preservation_unsafe")
    manifest = _held_state(folder / MANIFEST)
    database = _held_state(folder / DATABASE_COPY)
    journal = _held_state(folder / JOURNAL_COPY)
    try:
        entries = sorted(os.listdir(folder))
    except OSError:
        raise _refuse("preservation_unreadable") from None
    if entries != sorted((DATABASE_COPY, JOURNAL_COPY, MANIFEST)):
        raise _refuse("preservation_inconsistent")
    recorded_database, recorded_journal = _manifest_record(folder / MANIFEST)
    if _held_state(folder / MANIFEST) != manifest:
        raise _refuse("preservation_unsafe")  # the manifest changed while it was being read
    if (database.size, database.sha256) != recorded_database or (journal.size, journal.sha256) != recorded_journal:
        raise _refuse("preservation_mismatch")
    return Evidence(name, manifest, database, journal)


def _evidence_matches(project: Path, preservation: Preservation) -> bool:
    """The preservation this call published is intact and equals what it preserved (sizes and digests)."""
    try:
        evidence = _check_preservation(project, preservation.folder_name)
    except AppError:
        return False
    return (evidence.database.size, evidence.database.sha256, evidence.journal.size, evidence.journal.sha256) == (
        preservation.database_size,
        preservation.database_sha256,
        preservation.journal_size,
        preservation.journal_sha256,
    )


def _pending_preconditions(project: Path) -> tuple[MarkerState, Evidence]:
    """A recognized marker naming a completed, fully verified preservation, and no companion files."""
    marker = inspect_marker(project)
    if marker is None:
        raise _refuse("no_pending_recovery")
    if find_sidecars(project).any:
        raise _refuse("journal_present")  # a remaining journal needs a separately authorized restart procedure
    if not marker.recognized or marker.preservation is None:
        raise _refuse("marker_unrecognized")
    evidence = _pending_evidence(project, marker)
    if _plain(project) is None:
        raise _refuse("project_file")
    return marker, evidence


def _pending_evidence(project: Path, marker: MarkerState) -> Evidence:
    """The preservation named by ``marker``, fully verified; for an inert-journal resolution also the set-aside
    journal, which must be the preserved journal byte for byte."""
    assert marker.preservation is not None
    evidence = _check_preservation(project, marker.preservation)
    if marker.kind == INERT_MARKER_KIND:
        aside = _set_aside_state(project, marker.preservation)
        if (aside.size, aside.sha256) != (evidence.journal.size, evidence.journal.sha256):
            raise _refuse("set_aside_journal_mismatch")
        evidence = replace(evidence, set_aside=aside)
    return evidence


def verify_pending_recovery(
    path: Path, *, lock: ProjectLock, registry: MigrationRegistry = PRODUCTION_MIGRATIONS
) -> PendingVerification:
    """Verify a pending project whose journal is gone (see the module docstring). Never writes or removes anything.

    Unmet preconditions raise ``StorageError(RECOVERY_REFUSED)``. The checks themselves give ``VERIFIED`` or
    ``NOT_VERIFIED(reason)``; a change of the project file or the marker while verifying is ``NOT_VERIFIED``.
    """
    project = canonical_project_path(path)
    require_lock(lock, project)
    marker, evidence = _pending_preconditions(project)
    try:
        before = _file_state(project)
    except OSError:
        raise _refuse("project_file") from None
    checked = _verify(project, lock, registry, marker)
    try:
        after: FileState | None = _file_state(project)
    except OSError:
        after = None
    if checked.reason is None and (after != before or inspect_marker(project) != marker or find_sidecars(project).any):
        checked = _Checked("state_changed_during_verification", committed_version=checked.committed_version)
    if checked.reason is None and not _same_evidence(project, marker, evidence):
        checked = _Checked("preservation_changed_during_verification", committed_version=checked.committed_version)
    verification = PendingVerification(
        PendingStatus.VERIFIED if checked.reason is None else PendingStatus.NOT_VERIFIED,
        checked.reason,
        checked.cause,
        "uncertain",
        checked.committed_version,
        checked.migration_required,
        checked.review_findings,
        marker.preservation or "",
        before,
        marker,
        evidence,
        project,
        uuid.uuid4().hex,
        lock,
        marker.kind or MARKER_KIND,
    )
    with _GUARD:
        _VERIFICATIONS[verification.serial] = verification
    return verification


def approve_finalization(verification: PendingVerification, *, lock: ProjectLock) -> FinalizationAuthorization:
    """Bind one ``VERIFIED`` result into a single-use authorization (Stage 5 puts the user's confirmation first)."""
    if type(verification) is not PendingVerification:
        raise _invalid("not_a_verification")
    with _GUARD:
        if _VERIFICATIONS.get(getattr(verification, "serial", "")) is not verification:
            raise _invalid("not_a_verification")
    require_lock(lock, verification.project_path)
    if verification._lock is not lock:
        raise _invalid("other_lock")
    if verification.status is not PendingStatus.VERIFIED:
        raise _refuse("not_verified", state=verification.status.value)
    if not _same_evidence(verification.project_path, verification.marker, verification.evidence):
        raise _refuse("preservation_changed")
    with _GUARD:
        if verification.serial in _APPROVED:
            raise _invalid("already_approved")
        _APPROVED.add(verification.serial)
        authorization = FinalizationAuthorization(
            uuid.uuid4().hex,
            verification.serial,
            verification.database,
            verification.marker,
            verification.preservation_name,
            verification.evidence,
            verification.project_path,
            lock,
            _key=_AUTHORIZATION_KEY,
        )
        _FINALIZATIONS[authorization.serial] = authorization
    return authorization


def finalize_recovery(path: Path, *, lock: ProjectLock, authorization: FinalizationAuthorization) -> None:
    """Remove exactly the verified marker after revalidating everything (see the module docstring).

    Refusals raise ``StorageError(RECOVERY_REFUSED)`` and leave the marker in place; the authorization is used up by
    the first attempt, whatever happens.
    """
    project = canonical_project_path(path)
    require_lock(lock, project)
    if (
        type(authorization) is not FinalizationAuthorization
        or getattr(authorization, "_key", None) is not _AUTHORIZATION_KEY
    ):
        raise _invalid("not_issued")
    with _GUARD:
        if _FINALIZATIONS.get(getattr(authorization, "serial", "")) is not authorization:
            raise _invalid("not_issued")
        if authorization.serial in _USED:
            raise _invalid("already_used")
        _USED.add(authorization.serial)
    if not same_project_path(authorization.project_path, project) or authorization._lock is not lock:
        raise _invalid("other_project_or_lock")
    marker, evidence = _pending_preconditions(project)  # re-hashes the whole preservation
    if marker != authorization.marker or marker.preservation != authorization.preservation_name:
        raise _refuse("marker_changed")
    if evidence != authorization.evidence:
        raise _refuse("preservation_changed")
    try:
        current = _file_state(project)
    except OSError:
        raise _refuse("project_file") from None
    if current != authorization.database:
        raise _refuse("state_changed")
    if not _finalize_marker(project, authorization.marker):
        raise _refuse("marker_removal_failed")


def _same_evidence(project: Path, marker: MarkerState, expected: Evidence) -> bool:
    """The preservation named by ``marker`` verifies again and is exactly ``expected`` (identities, times, digests)."""
    if marker.preservation is None:
        return False
    try:
        return _pending_evidence(project, marker) == expected
    except AppError:
        return False


# --- inert-journal resolution (ADR-004 A5b inert-journal amendment; Stage 4.4a-R2) ------------------------------

SET_ASIDE_PREFIX: Final = "set-aside-"
SET_ASIDE_JOURNAL: Final = "journal.inert"


class InertResolutionStatus(StrEnum):
    #: The inert journal was moved aside unchanged, every check passed and the marker was removed.
    SET_ASIDE = "inert_journal_set_aside"
    #: Something after the marker's publication failed or could not be verified: the project stays blocked.
    NOT_VERIFIED = "set_aside_not_verified"


@dataclass(frozen=True, slots=True, weakref_slot=True, eq=False)
class InertResolutionAuthorization:
    """Approval of one inspected ``INERT_JOURNAL`` state. Single-use; never valid for a hot-journal recovery."""

    serial: str
    inspection_serial: str
    database: FileState
    journal: FileState
    project_path: Path = field(repr=False)
    _lock: ProjectLock = field(repr=False)
    _key: object = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if self._key is not _AUTHORIZATION_KEY:
            raise InternalError(ErrorCode.RECOVERY_AUTHORIZATION_INVALID, detail={"reason": "not_issued"})


@dataclass(frozen=True, slots=True)
class InertResolutionOutcome:
    """The result of an executed inert-journal resolution (refusals raise ``RECOVERY_REFUSED`` instead).

    ``journal_set_aside`` says whether the journal was moved; it is never inferred from its original path being empty.
    Setting an inert journal aside is not a SQLite rollback, and neither outcome proves historical authenticity.
    """

    status: InertResolutionStatus
    reason: str | None
    cause: str | None
    preservation: Preservation
    journal_set_aside: bool
    committed_version: int | None
    migration_required: bool
    review_findings: int
    marker: MarkerDisposition


_INERT_AUTHORIZATIONS: Final[weakref.WeakValueDictionary[str, InertResolutionAuthorization]] = (
    weakref.WeakValueDictionary()
)


def set_aside_path(project: Path, preservation_name: str) -> Path:
    """Where a resolution moves the inert journal: ``<project>.recovery/set-aside-<preservation>/journal.inert``."""
    return companion_path(project, RECOVERY_SUFFIX) / f"{SET_ASIDE_PREFIX}{preservation_name}" / SET_ASIDE_JOURNAL


def approve_inert_resolution(inspection: JournalInspection, *, lock: ProjectLock) -> InertResolutionAuthorization:
    """Bind one ``INERT_JOURNAL`` inspection into a single-use authorization (Stage 5 puts the user's confirmation
    first). A hot inspection is refused here, as an inert one is refused by ``approve_recovery``."""
    if type(inspection) is not JournalInspection:
        raise _invalid("not_an_inspection")
    with _GUARD:
        if _INSPECTIONS.get(getattr(inspection, "serial", "")) is not inspection:
            raise _invalid("not_an_inspection")
    require_lock(lock, inspection.project_path)
    if inspection._lock is not lock:
        raise _invalid("other_lock")
    if inspection.state is not JournalState.INERT_JOURNAL or inspection.database is None or inspection.journal is None:
        raise _refuse("not_inert", state=inspection.state.value)
    with _GUARD:
        if inspection.serial in _APPROVED:
            raise _invalid("already_approved")
        _APPROVED.add(inspection.serial)
        authorization = InertResolutionAuthorization(
            uuid.uuid4().hex,
            inspection.serial,
            inspection.database,
            inspection.journal,
            inspection.project_path,
            lock,
            _key=_AUTHORIZATION_KEY,
        )
        _INERT_AUTHORIZATIONS[authorization.serial] = authorization
    return authorization


def _consume_inert(authorization: InertResolutionAuthorization) -> InertResolutionAuthorization:
    if (
        type(authorization) is not InertResolutionAuthorization
        or getattr(authorization, "_key", None) is not _AUTHORIZATION_KEY
    ):
        raise _invalid("not_issued")
    with _GUARD:
        if _INERT_AUTHORIZATIONS.get(getattr(authorization, "serial", "")) is not authorization:
            raise _invalid("not_issued")
        if authorization.serial in _USED:
            raise _invalid("already_used")
        _USED.add(authorization.serial)
    return authorization


def resolve_inert_journal(
    path: Path,
    *,
    lock: ProjectLock,
    authorization: InertResolutionAuthorization,
    registry: MigrationRegistry = PRODUCTION_MIGRATIONS,
) -> InertResolutionOutcome:
    """Preserve, set the inert journal aside through its held handle, verify, finalize (see the module docstring).

    Refusals before the marker's publication raise ``StorageError(RECOVERY_REFUSED)`` with nothing moved. From the
    marker's publication on, every failure returns ``NOT_VERIFIED`` and leaves the marker, the preservation and the
    journal (in place or set aside): the project stays blocked.
    """
    project = canonical_project_path(path)
    require_lock(lock, project)
    require_validated_recovery_runtime()  # the classification relies on the validated SQLite
    approved = _consume_inert(authorization)
    if not same_project_path(approved.project_path, project) or approved._lock is not lock:
        raise _invalid("other_project_or_lock")
    current = _inspect(project, lock)  # a fresh read-only classification
    if current.state is not JournalState.INERT_JOURNAL:
        raise _refuse("not_inert", state=current.state.value)
    if (current.database, current.journal) != (approved.database, approved.journal):
        raise _refuse("state_changed")
    if not os.access(project, os.W_OK):
        raise _refuse("read_only")
    folder = companion_path(project, RECOVERY_SUFFIX)
    now = datetime.now(UTC)
    stamp = f"{now:%Y%m%dT%H%M%S}{now.microsecond // 1000:03d}Z-{uuid.uuid4().hex[:8]}"
    partial, final = folder / f".partial-{stamp}", folder / stamp
    _check_lengths(partial, final)
    if _utf16(set_aside_path(project, stamp)) > MAX_PATH_UTF16:
        raise _refuse("path_too_long")
    _prepare_folder(folder)
    _check_space(folder, approved.database.size + approved.journal.size)
    return _resolve_under_locks(project, lock, approved, registry, partial, final, current.provisional_version)


def _resolve_under_locks(
    project: Path,
    lock: ProjectLock,
    approved: InertResolutionAuthorization,
    registry: MigrationRegistry,
    partial: Path,
    final: Path,
    provisional: int | None,
) -> InertResolutionOutcome:
    journal_path = companion_path(project, _JOURNAL)
    target = set_aside_path(project, final.name)
    preservation: Preservation | None = None
    marker: MarkerState | None = None
    moved = False

    def not_verified(reason: str, *, cause: str | None = None, committed: int | None = None) -> InertResolutionOutcome:
        assert preservation is not None
        return InertResolutionOutcome(
            InertResolutionStatus.NOT_VERIFIED, reason, cause, preservation, moved, committed, False, 0, "retained"
        )

    try:
        fd = os.open(project, os.O_RDONLY | getattr(os, "O_BINARY", 0))
    except OSError:
        raise _refuse("preservation_failed") from None
    held = False
    journal_fd: int | None = None
    try:
        try:
            held = try_hold_sqlite_lock_bytes(fd)  # no SQLite connection can read, write or create a journal now
        except OSError:
            raise _refuse("preservation_failed") from None
        if not held:
            raise _refuse("sqlite_lock_held")
        try:
            journal_fd = open_for_relocation(journal_path)  # no writer, rename or delete by anyone else from here
        except PermissionError:
            raise _refuse("journal_in_use") from None
        except OSError:
            raise _refuse("state_changed") from None
        opened = os.fstat(journal_fd)
        if (identity_of(opened), opened.st_size, opened.st_mtime_ns) != (
            approved.journal.identity,
            approved.journal.size,
            approved.journal.mtime_ns,
        ) or not _stat_matches(project, approved.database):
            raise _refuse("state_changed")
        preservation = _preserve_pair(
            project, fd, journal_fd, approved.database, approved.journal, partial, final, provisional, _PROBE_INERT
        )
        marker = _publish_marker(project, preservation, INERT_MARKER_KIND)  # before the journal's location changes
        # --- from here on the marker blocks the project; nothing is reported as a refusal any more ---
        try:
            os.mkdir(target.parent)  # exclusive: never an existing folder
            rename_open_file_no_replace(journal_fd, target)  # the very handle that was verified and preserved
        except OSError:
            return not_verified("relocation_failed")
        moved = True
        size, digest = sha256_of_descriptor(journal_fd)
        info = _plain(target)
        if (
            identity_of(os.fstat(journal_fd)) != approved.journal.identity
            or (size, digest) != (approved.journal.size, approved.journal.sha256)
            or info is None
            or identity_of(info) != approved.journal.identity
            or os.path.lexists(journal_path)
        ):
            return not_verified("set_aside_check_failed")
    finally:
        try:
            if journal_fd is not None:
                os.close(journal_fd)
        finally:
            try:
                if held:
                    release_sqlite_lock_bytes(fd)
            finally:
                os.close(fd)
    assert preservation is not None and marker is not None  # every earlier path returned or raised
    checked = _verify(project, lock, registry, marker)
    if checked.reason is not None:
        return not_verified(checked.reason, cause=checked.cause, committed=checked.committed_version)
    if not _evidence_matches(project, preservation) or not _set_aside_matches(project, final.name, approved.journal):
        return not_verified("preservation_unverified", committed=checked.committed_version)
    if not _finalize_marker(project, marker):
        return not_verified("marker_removal_failed", committed=checked.committed_version)
    return InertResolutionOutcome(
        InertResolutionStatus.SET_ASIDE,
        None,
        None,
        preservation,
        True,
        checked.committed_version,
        checked.migration_required,
        checked.review_findings,
        "removed",
    )


def _set_aside_state(project: Path, preservation_name: str) -> FileState:
    """The set-aside journal, verified as one plain file and re-hashed while held (refuses otherwise)."""
    folder = set_aside_path(project, preservation_name).parent
    if not os.path.lexists(folder):
        raise _refuse("set_aside_journal_missing")
    if not _real_directory(folder):
        raise _refuse("set_aside_unsafe")
    try:
        return _held_state(folder / SET_ASIDE_JOURNAL)
    except StorageError as exc:
        reason = exc.detail.get("reason")
        raise _refuse("set_aside_journal_missing" if reason == "preservation_missing" else "set_aside_unsafe") from None


def _set_aside_matches(project: Path, preservation_name: str, journal: FileState) -> bool:
    try:
        state = _set_aside_state(project, preservation_name)
    except AppError:
        return False
    return (state.identity, state.size, state.sha256) == (journal.identity, journal.size, journal.sha256)
