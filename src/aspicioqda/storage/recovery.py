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
   d. immediately before the rollback, the journal and project file must still be the approved, unchanged files;
      otherwise ``ATTEMPTED_NOT_VERIFIED(state_changed_before_rollback)`` with uncertain provenance (another program
      may have acted; this is never attributed);
   e. SQLite rolls back: ``connection.run_recovery_rollback`` (``mode=rw``, DBCONFIG switches only, then
      ``BEGIN IMMEDIATE; COMMIT``). The application never edits, truncates, renames, replaces or deletes a journal;
   f. verification: no journal left; the committed ``user_version`` decides the checks. Newer than the registry ->
      ``ATTEMPTED_NOT_VERIFIED(future_version)``, not opened. Otherwise the normal ``open_existing`` (complete A5b
      policy, read back), the exact schema of that version, ``integrity_check``, ``foreign_key_check``, one project
      row, then that version's registered application checker (complete; no corruption, no violation; review
      findings allowed). ``RECOVERED`` only if all pass; an older version reports ``migration_required``.

**Preserved pairs are forensic evidence, not backups**: never a restore point, never migration evidence, outside any
retention, never deleted automatically, as confidential as the project. They prove neither historical authenticity
nor power-loss durability. **Limits:** SQLite cannot prove that a journal belongs to the database beside it, so a
foreign journal can be played back and passing checks are not proof of authenticity; programs that ignore SQLite's
locks are detected only through size, time and digest changes. Backups are never restored automatically.

Errors, inspections, outcomes and manifests hold codes, counts, sizes, digests and generated names only.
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
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Final, Literal, Protocol

from aspicioqda.domain.digests import sha256_chunks
from aspicioqda.domain.errors import AppError, DetailValue, ErrorCode, InternalError, StorageError
from aspicioqda.domain.records import utc_now
from aspicioqda.storage import schema
from aspicioqda.storage.connection import open_existing, probe_hot_journal, run_recovery_rollback
from aspicioqda.storage.fsops import (
    FileIdentity,
    identity_of,
    is_reparse_point,
    open_held_reader,
    release_sqlite_lock_bytes,
    rename_no_replace,
    sha256_of_descriptor,
    try_hold_sqlite_lock_bytes,
)
from aspicioqda.storage.header import check_stable_fields, companion_path, find_sidecars, read_header
from aspicioqda.storage.integrity import IntegrityReport, Severity
from aspicioqda.storage.location import canonical_project_path, require_supported_location, same_project_path
from aspicioqda.storage.locking import ProjectLock, require_lock
from aspicioqda.storage.migrations import PRODUCTION_MIGRATIONS, MigrationRegistry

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


_AUTHORIZATION_KEY: Final = object()
_GUARD: Final = threading.Lock()
_INSPECTIONS: Final[weakref.WeakValueDictionary[str, JournalInspection]] = weakref.WeakValueDictionary()
_AUTHORIZATIONS: Final[weakref.WeakValueDictionary[str, RecoveryAuthorization]] = weakref.WeakValueDictionary()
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
        )

    if not _unchanged(project, approved):
        return unverified("state_changed_before_rollback")
    try:
        run_recovery_rollback(project)
    except AppError as exc:
        return unverified("rollback_error", cause=exc.code.value)
    return _verify(project, lock, registry, preservation, current.provisional_version, unverified)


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
    created: list[tuple[Path, FileIdentity]] = []
    folder_identity: FileIdentity | None = None
    published = False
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
            os.mkdir(partial)
            folder_identity = identity_of(os.lstat(partial))
            database_copy = _copy(fd, partial / DATABASE_COPY, created)
            journal_fd = open_held_reader(journal_path)  # nobody may write, rename or delete it meanwhile
            try:
                journal_copy = _copy(journal_fd, partial / JOURNAL_COPY, created)
                live = (sha256_of_descriptor(fd), sha256_of_descriptor(journal_fd))
            finally:
                os.close(journal_fd)
            copies = (_digest_file(partial / DATABASE_COPY), _digest_file(partial / JOURNAL_COPY))
        except OSError:
            raise _refuse("preservation_failed") from None
        expected = (
            (approved.database.size, approved.database.sha256),
            (approved.journal.size, approved.journal.sha256),
        )
        if (database_copy, journal_copy) != expected or live != expected or copies != expected:
            raise _refuse("state_changed")
        if not (_stat_matches(project, approved.database) and _stat_matches(journal_path, approved.journal)):
            raise _refuse("state_changed")
        created_at = utc_now()
        manifest = {
            "format": 1,
            "kind": "forensic_preservation",
            "not_a_backup": True,
            "created_at": created_at,
            "database": {"file": DATABASE_COPY, "size": approved.database.size, "sha256": approved.database.sha256},
            "journal": {"file": JOURNAL_COPY, "size": approved.journal.size, "sha256": approved.journal.sha256},
            "provisional_user_version": provisional,
            "sqlite_version": sqlite3.sqlite_version,
            "probe": "SQLITE_READONLY_ROLLBACK",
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
        return Preservation(
            final.name,
            approved.database.size,
            approved.database.sha256,
            approved.journal.size,
            approved.journal.sha256,
            created_at,
            final,
        )
    except BaseException as exc:
        if not published and _remove_own(partial, created, folder_identity) and isinstance(exc, AppError):
            raise type(exc)(exc.code, entity_ids=exc.entity_ids, detail={**exc.detail, "orphan_left": True}) from None
        raise
    finally:
        try:
            if held:
                release_sqlite_lock_bytes(fd)
        finally:
            os.close(fd)


# --- verification ---------------------------------------------------------------------------------------------------


def _verify(
    project: Path,
    lock: ProjectLock,
    registry: MigrationRegistry,
    preservation: Preservation,
    provisional: int | None,
    unverified: _Unverified,
) -> RecoveryOutcome:
    if find_sidecars(project).any:
        return unverified("journal_still_present")
    try:
        header = read_header(project)
        check_stable_fields(header)
    except AppError as exc:
        return unverified("header", cause=exc.code.value)
    version = header.user_version
    if version < 1:
        return unverified("user_version_unset", committed=version)
    if version > registry.latest:
        return unverified("future_version", committed=version)  # not opened, migrated or changed further
    try:
        store = open_existing(project, lock=lock, max_user_version=registry.latest)
    except AppError as exc:
        return unverified("open_refused", cause=exc.code.value, committed=version)
    try:
        try:
            with store.read() as read:
                missing, unexpected, changed = schema.compare_schema(read, registry.expected_schema(version))
                if missing or unexpected or changed:
                    return unverified("schema", committed=version)
                if read.query("SELECT * FROM pragma_integrity_check") != [("ok",)]:
                    return unverified("integrity_check", committed=version)
                if read.query("SELECT * FROM pragma_foreign_key_check"):
                    return unverified("foreign_keys", committed=version)
                if read.query("SELECT count(*) FROM project_info") != [(1,)]:
                    return unverified("project_row", committed=version)
        except AppError as exc:
            return unverified("unreadable", cause=exc.code.value, committed=version)
        check = registry.source_check(version)
        if check is None:
            return unverified("application_check_unavailable", committed=version)
        try:
            report = check(store)
        except AppError as exc:
            return unverified("application_check_error", cause=exc.code.value, committed=version)
        if type(report) is not IntegrityReport or report.level != "full" or not report.complete:
            return unverified("application_check_incomplete", committed=version)
        if any(v.severity is Severity.CORRUPTION for v in report.violations):
            return unverified("corruption", committed=version)
        if any(v.severity is Severity.VIOLATION for v in report.violations):
            return unverified("application_violations", committed=version)
        review = sum(1 for v in report.violations if v.severity is Severity.REVIEW)
    finally:
        store.close()
    return RecoveryOutcome(
        RecoveryStatus.RECOVERED,
        None,
        None,
        "this_recovery",
        preservation,
        provisional,
        version,
        version < registry.latest,
        review,
    )


class _Unverified(Protocol):
    """Typing helper: the ``unverified`` closure of ``recover_project``."""

    def __call__(self, reason: str, *, cause: str | None = None, committed: int | None = None) -> RecoveryOutcome: ...
