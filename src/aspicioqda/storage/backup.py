"""Verified online backups of an open project (ADR-004 A5a/A5b, decision D8). Stage 4, Step 4.2a.

**What this module does.** It copies an open, locked project with SQLite's online backup API, verifies the copy,
and publishes it under ``<project>.backups/`` together with a content-free manifest. It can also list what that
folder holds, find a recorded backup of the project's current state, and restore a verified current-format backup
onto the closed project file after re-verifying it and staging a verified copy. It never deletes a published backup
or a file it did not create, never repairs, and never authorizes a migration: migration evidence is Step 4.2b.
Which commands take a backup, and when, is decided by the Stage 5 application services (D8).

**Interfaces (internal to the storage layer and its future application services):**

- ``create_verified_backup(store, *, lock, purpose)`` -> ``BackupRecord``;
- ``inspect_backups(project_path, *, lock, verify_digests=False)`` -> ``BackupInventory`` (read-only);
- ``find_current_backup(store, *, lock)`` -> the newest recorded backup of the project's current state, or ``None``;
- ``validate_backup_for_restore(project_path, backup_file_name, *, lock)`` -> ``BackupRecord`` (read-only);
- ``restore_verified_backup(project_path, backup_file_name, *, lock)`` -> ``BackupRecord`` (project must be closed);
- ``is_restorable_entry(entry)`` -> whether an inspected entry may be restored safely.

**Sequence of ``create_verified_backup``:**

1. *Session.* ``lock`` is held by this thread for exactly this project and is the store's own lock; the store is
   usable, outside any transaction, and still bound to its lock file and project file (``verify_binding``).
2. *Source state before.* Project file identity, header change counter, ``user_version``, project id and
   ``PRAGMA data_version`` (read on the store's own connection); no WAL, no companion files.
3. *Folder.* ``<project>.backups`` is created if missing. It must be a real directory (no file, symbolic link,
   junction or other reparse point), resolve to itself (no alias), pass the location policy, and every derived path
   (including SQLite's ``-journal`` name) must fit in 259 UTF-16 units.
4. *Space.* Free space must be known and at least the project size plus a provisional margin (see
   ``PROVISIONAL_MARGIN_*``; the final threshold is undecided). Unknown free space refuses the backup.
5. *Copy.* A private destination ``.<stamp>-<random>.partial`` is created exclusively; the store's own connection
   copies into it with ``sqlite3.Connection.backup`` in one step; the destination connection is closed and must leave
   no journal.
6. *Source state after.* The same values as in step 2 must be unchanged, otherwise ``BACKUP_SOURCE_CHANGED``.
7. *Verification* of the closed file through a separate read-only connection (``open_backup_for_verification``):
   regular file without companion files, ``application_id``, ``user_version``, exact schema of that version,
   ``integrity_check`` = ok, empty ``foreign_key_check``, the source's project id. Then, for the current schema
   version, the full application integrity checker (``integrity.check_full``) on the same read-only connection.
8. *Artifact.* Size and streamed SHA-256 of the closed file; the file is flushed (``fsync``).
9. *Publication.* No-replace rename to ``<stamp>-<purpose>-v<version>-<random>.aqda-backup``; the published file must
   be the same file object with the same size and digest, and must open read-only again. Then the manifest
   ``<backup>.json`` is written (temporary file, ``fsync``, no-replace rename).

**Verification levels.** ``storage`` means steps 7 (SQLite and schema) and 8 passed: the file is a structurally sound
copy of this project at this version. ``application`` means that *and* ``check_full`` reported no corruption and no
violation (review items allowed). A structurally sound copy can still hold invalid application data (for example a
wrong text digest) when the source held it: such a backup is published as ``storage`` with
``application_check=failed`` and the number of findings, because refusing it would leave a damaged project without a
copy. ``application_check=not_run`` when the check was not requested or the version is not the current one.

**Limits (stated, not hidden).** The source checks detect commits by other connections (``data_version``), file
replacement (identity) and header changes (change counter). They do not prove that no program bypassing SQLite
edited the file, and the change counter alone is never proof that a backup exists. Power-loss durability of the
published files is not claimed (A5b); ``fsync`` and the no-replace rename give crash consistency only.

**Failures.** Only files this call created are removed: the ``.partial`` file (identified by its file identity) and
the journal SQLite made for it (named after that unique file), and the manifest's own temporary file. A file that
cannot be removed is left and reported (``orphan_left`` in the error detail); ``inspect_backups`` lists it. A
published backup is never removed, even when its manifest could not be written (it is then listed as unrecorded).

Errors and reports hold codes, counts, sizes, digests and generated file names only: no paths, project names or
content. Backups are as confidential as the project (PRIVACY_SECURITY P5).
"""

import errno
import json
import os
import re
import shutil
import stat
import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Final, Literal

from aspicioqda.domain.digests import sha256_bytes, sha256_chunks
from aspicioqda.domain.errors import (
    AppError,
    DetailValue,
    ErrorCode,
    IntegrityError,
    InternalError,
    StorageError,
    ValidationError,
)
from aspicioqda.domain.ids import parse_id
from aspicioqda.domain.records import parse_timestamp, utc_now
from aspicioqda.storage import integrity, schema
from aspicioqda.storage.connection import (
    ProjectStore,
    create_backup_target,
    open_backup_for_verification,
    run_online_backup,
)
from aspicioqda.storage.fsops import FileIdentity, identity_of, is_reparse_point, rename_no_replace
from aspicioqda.storage.header import APPLICATION_ID, companion_path, find_sidecars, read_header
from aspicioqda.storage.location import (
    canonical_project_path,
    require_supported_location,
    same_project_path,
    validate_local_path,
)
from aspicioqda.storage.locking import ProjectLock, require_lock
from aspicioqda.storage.recovery_marker import refuse_if_pending

FOLDER_SUFFIX: Final = ".backups"
BACKUP_SUFFIX: Final = ".aqda-backup"
MANIFEST_SUFFIX: Final = ".json"
#: Longest full path (UTF-16 units) any file of this module may have: MAX_PATH without its terminating NUL.
MAX_PATH_UTF16: Final = 259
#: Provisional free-space margin on top of the project's size (not a measured threshold; D8 decides the final one).
PROVISIONAL_MARGIN_BYTES: Final = 64 * 1024 * 1024
PROVISIONAL_MARGIN_FRACTION: Final = 0.10
#: How long a backup waits for SQLite locks held by another program before giving up.
DEFAULT_BUSY_SECONDS: Final = 10.0
_CHUNK: Final = 1024 * 1024
_MANIFEST_FORMAT: Final = 1
_MAX_MANIFEST_BYTES: Final = 4096

_STAMP: Final = r"[0-9]{8}T[0-9]{9}Z"
_PURPOSES: Final = "open|import|destructive|migration|manual"
_BACKUP_NAME: Final = re.compile(
    rf"(?P<stamp>{_STAMP})-(?P<purpose>{_PURPOSES})-v(?P<version>[1-9][0-9]{{0,5}})-[0-9a-f]{{8}}\.aqda-backup"
)
_TEMP_NAME: Final = re.compile(rf"\.{_STAMP}-[0-9a-f]{{16}}\.partial(?:-journal)?")
_SHA256: Final = re.compile(r"[0-9a-f]{64}")
_JOURNAL_SUFFIX: Final = "-journal"


class BackupPurpose(StrEnum):
    """Why a backup was taken (D8). Only ``manual`` backups are never candidates for any future retention."""

    OPEN = "open"
    IMPORT = "import"
    DESTRUCTIVE = "destructive"
    MIGRATION = "migration"
    MANUAL = "manual"


class Verification(StrEnum):
    STORAGE = "storage"
    APPLICATION = "application"


class ApplicationCheck(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    NOT_RUN = "not_run"


@dataclass(frozen=True, slots=True)
class BackupRecord:
    """A published, verified backup. Persisted fields form the manifest; session fields are ``None`` when loaded.

    It describes an artifact; it never authorizes a migration (Step 4.2b decides how evidence is issued).
    """

    file_name: str
    size: int
    sha256: str
    project_id: str
    schema_version: int
    source_identity: FileIdentity
    source_change_counter: int
    purpose: BackupPurpose
    verification: Verification
    application_check: ApplicationCheck
    application_findings: int
    created_at: str
    sqlite_version: str
    # Session-only facts, never written to the manifest.
    store_token: str | None = None
    source_data_version: int | None = None
    copy_ms: int | None = None
    verify_ms: int | None = None

    def manifest_bytes(self) -> bytes:
        body = self._manifest_fields()
        return _canonical({**body, "record_sha256": sha256_bytes(_canonical(body))}) + b"\n"

    def _manifest_fields(self) -> dict[str, object]:
        return {
            "format": _MANIFEST_FORMAT,
            "file_name": self.file_name,
            "size": self.size,
            "sha256": self.sha256,
            "project_id": self.project_id,
            "schema_version": self.schema_version,
            "source_device": self.source_identity.device,
            "source_inode": self.source_identity.inode,
            "source_change_counter": self.source_change_counter,
            "purpose": self.purpose.value,
            "verification": self.verification.value,
            "application_check": self.application_check.value,
            "application_findings": self.application_findings,
            "created_at": self.created_at,
            "sqlite_version": self.sqlite_version,
        }

    @classmethod
    def from_manifest(cls, data: bytes, *, file_name: str) -> BackupRecord | None:
        """The record in a manifest, or ``None`` unless it is intact, canonical and names ``file_name``."""
        try:
            fields = json.loads(data.decode("ascii"))
        except ValueError:
            return None
        if type(fields) is not dict:
            return None
        digest = fields.pop("record_sha256", None)
        if type(digest) is not str or sha256_bytes(_canonical(fields)) != digest:
            return None
        record = _record_from_fields(fields)
        if record is None or record.file_name != file_name or record.manifest_bytes() != data:
            return None
        return record


def _canonical(fields: dict[str, object]) -> bytes:
    return json.dumps(fields, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def _int(value: object, minimum: int = 0) -> int | None:
    return value if type(value) is int and value >= minimum else None


def _record_from_fields(fields: dict[str, object]) -> BackupRecord | None:
    expected = {
        "format",
        "file_name",
        "size",
        "sha256",
        "project_id",
        "schema_version",
        "source_device",
        "source_inode",
        "source_change_counter",
        "purpose",
        "verification",
        "application_check",
        "application_findings",
        "created_at",
        "sqlite_version",
    }
    if set(fields) != expected or fields["format"] != _MANIFEST_FORMAT:
        return None
    name, digest, project_id = fields["file_name"], fields["sha256"], fields["project_id"]
    created, sqlite_version = fields["created_at"], fields["sqlite_version"]
    size, version = _int(fields["size"], 1), _int(fields["schema_version"], 1)
    device, inode = _int(fields["source_device"]), _int(fields["source_inode"])
    counter, findings = _int(fields["source_change_counter"]), _int(fields["application_findings"])
    if not (isinstance(name, str) and isinstance(digest, str) and isinstance(project_id, str)):
        return None
    if not (isinstance(created, str) and isinstance(sqlite_version, str)):
        return None
    if size is None or version is None or device is None or inode is None or counter is None or findings is None:
        return None
    if _BACKUP_NAME.fullmatch(name) is None or _SHA256.fullmatch(digest) is None:
        return None
    if not re.fullmatch(r"[0-9]+(\.[0-9]+){1,3}", sqlite_version):
        return None
    try:
        if parse_id(project_id) != project_id:
            return None
        parse_timestamp(created)
        purpose = BackupPurpose(str(fields["purpose"]))
        verification = Verification(str(fields["verification"]))
        application_check = ApplicationCheck(str(fields["application_check"]))
    except AppError, ValueError:
        return None
    if (verification is Verification.APPLICATION) != (application_check is ApplicationCheck.PASSED):
        return None
    return BackupRecord(
        name,
        size,
        digest,
        project_id,
        version,
        FileIdentity(device, inode),
        counter,
        purpose,
        verification,
        application_check,
        findings,
        created,
        sqlite_version,
    )


# --- inventory --------------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class BackupEntry:
    """One published backup file.

    ``status``: ``recorded`` (a valid manifest names it and its size, and digest if checked, match), ``modified``
    (size or digest differ from the manifest), ``unrecorded`` (no valid manifest).
    """

    file_name: str
    size: int
    status: Literal["recorded", "modified", "unrecorded"]
    record: BackupRecord | None
    digest_checked: bool


@dataclass(frozen=True, slots=True)
class BackupInventory:
    """What ``<project>.backups`` holds. Read-only; nothing is deleted.

    File names are listed only when they match a name this module generates; anything else is counted, never named
    (a file a person put there could have a revealing name).
    """

    folder_exists: bool
    backups: tuple[BackupEntry, ...] = ()
    #: Manifests whose backup file is missing.
    missing_artifacts: tuple[str, ...] = ()
    #: Manifests that are damaged or do not belong to a backup name.
    invalid_manifests: int = 0
    #: Incomplete files of interrupted backups (``.partial`` files, their journals, temporary manifests).
    temporary_files: tuple[str, ...] = ()
    temporary_bytes: int = 0
    unknown_entries: int = 0
    unknown_bytes: int = 0

    @property
    def recorded(self) -> tuple[BackupRecord, ...]:
        return tuple(e.record for e in self.backups if e.status == "recorded" and e.record is not None)


# --- public operations -----------------------------------------------------------------------------------------


def backup_folder_for(project_path: Path) -> Path:
    """``<canonical project path>.backups``."""
    return companion_path(canonical_project_path(project_path), FOLDER_SUFFIX)


def create_verified_backup(
    store: ProjectStore,
    *,
    lock: ProjectLock,
    purpose: BackupPurpose,
    application_check: bool = True,
    busy_seconds: float = DEFAULT_BUSY_SECONDS,
) -> BackupRecord:
    """Copy, verify and publish a backup of the open project (see the module docstring for every step).

    Raises ``StorageError`` (``INSUFFICIENT_SPACE``, ``BACKUP_SOURCE_CHANGED``, ``ALREADY_EXISTS``, ``ACCESS_DENIED``,
    ``UNSUPPORTED_LOCATION``, ``PROJECT_BUSY``, ``DISK_FULL``, ``IO_FAILURE``...), ``IntegrityError``
    (``BACKUP_VERIFICATION_FAILED``) or ``InternalError`` (``LOCK_REQUIRED``, ``TRANSACTION_ALREADY_OPEN``,
    ``WRONG_THREAD``). Nothing is published unless every check passed.
    """
    return _publish_backup(
        store, lock=lock, purpose=purpose, application_check=application_check, busy_seconds=busy_seconds
    ).record


@dataclass(frozen=True, slots=True)
class PublishedBackup:
    """Internal: a published backup with the facts migration evidence binds to (path and file identity)."""

    record: BackupRecord
    path: Path
    identity: FileIdentity


def is_backup_file_name(name: str) -> bool:
    """Whether ``name`` is a backup file name this module generates."""
    return _BACKUP_NAME.fullmatch(name) is not None


def _publish_backup(
    store: ProjectStore,
    *,
    lock: ProjectLock,
    purpose: BackupPurpose,
    expected_schema: tuple[schema.SchemaObject, ...] | None = None,
    application_check: bool = True,
    busy_seconds: float = DEFAULT_BUSY_SECONDS,
) -> PublishedBackup:
    """Internal (this module and ``storage.migrations`` only): ``create_verified_backup`` returning the published path
    and file identity too. ``expected_schema`` is the exact schema of the source's version when that version is not
    a production version (synthetic test registries); by default the production schema of that version is used.
    """
    if type(purpose) is not BackupPurpose:
        raise ValueError("purpose must be a BackupPurpose")
    project = _require_session(store, lock)
    before = _source_state(store, project)
    folder = companion_path(project, FOLDER_SUFFIX)
    stamp = _stamp()
    partial = folder / f".{stamp}-{uuid.uuid4().hex[:16]}.partial"
    final = folder / f"{stamp}-{purpose.value}-v{before.version}-{uuid.uuid4().hex[:8]}{BACKUP_SUFFIX}"
    _check_lengths(partial, final)  # before anything is created
    _prepare_folder(project)
    _check_space(folder, before.size)

    owned: FileIdentity | None = None
    try:
        started = time.perf_counter()
        target, owned = create_backup_target(partial, policy=store.policy)
        try:
            run_online_backup(store, target, timeout_seconds=busy_seconds)
        finally:
            target.close()
        copied = time.perf_counter()
        if find_sidecars(partial).any:
            raise StorageError(ErrorCode.IO_FAILURE, detail={"reason": "journal_left_after_backup"})
        after = _source_state(store, project)
        _compare_states(before, after)
        expected = expected_schema if expected_schema is not None else schema.expected_schema(before.version)
        check, findings = _verify(partial, before, expected, application_check=application_check)
        size, digest = _digest(partial)
        verified = time.perf_counter()
        _fsync(partial)
        record = BackupRecord(
            final.name,
            size,
            digest,
            before.project_id,
            before.version,
            before.identity,
            before.change_counter,
            purpose,
            Verification.APPLICATION if check is ApplicationCheck.PASSED else Verification.STORAGE,
            check,
            findings,
            utc_now(),
            store.sqlite_version,
            store_token=store.token,
            source_data_version=before.data_version,
            copy_ms=round((copied - started) * 1000),
            verify_ms=round((verified - copied) * 1000),
        )
        try:
            rename_no_replace(partial, final)
        except StorageError as exc:
            if exc.code is ErrorCode.ALREADY_EXISTS:
                raise StorageError(ErrorCode.ALREADY_EXISTS, detail={"reason": "backup_name_collision"}) from None
            raise
    except BaseException as exc:
        if owned is None:
            raise
        left = _remove_owned_partial(partial, owned)
        if left and isinstance(exc, AppError):
            raise type(exc)(exc.code, entity_ids=exc.entity_ids, detail={**exc.detail, "orphan_left": True}) from None
        raise
    # Published: from here on the backup file is never removed by this call.
    _check_published(final, owned, record)
    _write_manifest(folder, record)
    return PublishedBackup(record, final, owned)


def inspect_backups(project_path: Path, *, lock: ProjectLock, verify_digests: bool = False) -> BackupInventory:
    """List what ``<project>.backups`` holds, without changing anything (see ``BackupInventory``).

    With ``verify_digests``, every recorded backup is re-hashed (reads every backup file in full).
    """
    project = canonical_project_path(project_path)
    require_lock(lock, project)
    folder = companion_path(project, FOLDER_SUFFIX)
    if not _existing_folder(folder):
        return BackupInventory(folder_exists=False)
    names: dict[str, os.stat_result] = {}
    unknown_entries = unknown_bytes = 0
    try:
        entries = list(os.scandir(folder))
    except PermissionError:
        raise StorageError(ErrorCode.ACCESS_DENIED, detail={"reason": "backup_folder"}) from None
    except OSError:
        raise StorageError(ErrorCode.IO_FAILURE, detail={"reason": "backup_folder"}) from None
    for entry in entries:
        try:
            info = entry.stat(follow_symlinks=False)
        except OSError:
            unknown_entries += 1
            continue
        if is_reparse_point(info) or not stat.S_ISREG(info.st_mode):
            unknown_entries += 1
            continue
        names[entry.name] = info
    backups: list[BackupEntry] = []
    temporary: list[str] = []
    temporary_bytes = invalid_manifests = 0
    manifests = {n for n in names if n.endswith(MANIFEST_SUFFIX) and _BACKUP_NAME.fullmatch(n[: -len(MANIFEST_SUFFIX)])}
    for name in sorted(names):
        info = names[name]
        if _BACKUP_NAME.fullmatch(name):
            record = _load_manifest(folder, name) if f"{name}{MANIFEST_SUFFIX}" in manifests else None
            backups.append(_entry(folder, name, info.st_size, record, verify_digests))
        elif name in manifests:
            if name[: -len(MANIFEST_SUFFIX)] not in names:
                if _load_manifest(folder, name[: -len(MANIFEST_SUFFIX)]) is None:
                    invalid_manifests += 1
                continue
            if _load_manifest(folder, name[: -len(MANIFEST_SUFFIX)]) is None:
                invalid_manifests += 1
        elif _TEMP_NAME.fullmatch(name) or _is_manifest_temp(name):
            temporary.append(name)
            temporary_bytes += info.st_size
        else:
            unknown_entries += 1
            unknown_bytes += info.st_size
    missing = tuple(
        sorted(m for m in manifests if m[: -len(MANIFEST_SUFFIX)] not in names and _manifest_is_valid(folder, m))
    )
    return BackupInventory(
        folder_exists=True,
        backups=tuple(backups),
        missing_artifacts=missing,
        invalid_manifests=invalid_manifests,
        temporary_files=tuple(temporary),
        temporary_bytes=temporary_bytes,
        unknown_entries=unknown_entries,
        unknown_bytes=unknown_bytes,
    )


def _restore_io_error(reason: str, exc: OSError) -> StorageError:
    code = ErrorCode.DISK_FULL if exc.errno == errno.ENOSPC else ErrorCode.IO_FAILURE
    return StorageError(code, detail={"reason": reason})


def is_restorable_entry(entry: BackupEntry) -> bool:
    """Whether ``entry`` is a recorded, digest-checked, current-format, application-verified backup."""
    record = entry.record
    return (
        entry.status == "recorded"
        and entry.digest_checked
        and record is not None
        and record.schema_version == schema.CURRENT_SCHEMA_VERSION
        and record.verification is Verification.APPLICATION
        and record.application_check is ApplicationCheck.PASSED
    )


@dataclass(frozen=True, slots=True)
class _RestoreCandidate:
    record: BackupRecord
    path: Path


def _restore_candidate(project_path: Path, backup_file_name: str, *, lock: ProjectLock) -> _RestoreCandidate:
    """Validate a restorable backup for ``project_path`` without changing anything."""
    if type(backup_file_name) is not str or not is_backup_file_name(backup_file_name):
        raise ValidationError(ErrorCode.INVALID_FILE_NAME, detail={"reason": "backup_name"})
    project = canonical_project_path(project_path)
    require_lock(lock, project)
    folder = companion_path(project, FOLDER_SUFFIX)
    if not _existing_folder(folder):
        raise StorageError(ErrorCode.NOT_FOUND, detail={"reason": "backup_folder"})
    inventory = inspect_backups(project, lock=lock, verify_digests=True)
    entry = next((e for e in inventory.backups if e.file_name == backup_file_name), None)
    if entry is None:
        raise StorageError(ErrorCode.NOT_FOUND, detail={"reason": "backup_missing"})
    if entry.status == "unrecorded":
        raise IntegrityError(ErrorCode.BACKUP_VERIFICATION_FAILED, detail={"reason": "backup_unrecorded"})
    if entry.status == "modified":
        raise IntegrityError(ErrorCode.BACKUP_VERIFICATION_FAILED, detail={"reason": "backup_modified"})
    record = entry.record
    if record is None or not entry.digest_checked:
        raise IntegrityError(ErrorCode.BACKUP_VERIFICATION_FAILED, detail={"reason": "backup_modified"})
    if record.schema_version != schema.CURRENT_SCHEMA_VERSION:
        raise ValidationError(ErrorCode.CONSTRAINT_VIOLATION, detail={"reason": "backup_schema_version"})
    if record.verification is not Verification.APPLICATION or record.application_check is not ApplicationCheck.PASSED:
        raise IntegrityError(ErrorCode.BACKUP_VERIFICATION_FAILED, detail={"reason": "backup_not_application_verified"})
    path = folder / record.file_name
    source = _SourceState(FileIdentity(0, 0), 0, record.schema_version, 0, record.project_id, record.size)
    check, findings = _verify(path, source, schema.expected_schema(record.schema_version), application_check=True)
    if check is not ApplicationCheck.PASSED:
        raise IntegrityError(
            ErrorCode.BACKUP_VERIFICATION_FAILED,
            detail={"reason": "backup_application_check_failed", "findings": findings},
        )
    return _RestoreCandidate(record, path)


def validate_backup_for_restore(project_path: Path, backup_file_name: str, *, lock: ProjectLock) -> BackupRecord:
    """Verify a backup is restorable (recorded, digest and full application checks), changing nothing."""
    return _restore_candidate(project_path, backup_file_name, lock=lock).record


def restore_verified_backup(project_path: Path, backup_file_name: str, *, lock: ProjectLock) -> BackupRecord:
    """Replace the closed project file with a verified backup, after staging and verifying a copy.

    Requires the held project lock with no open store bound to it. Only this call's staging file is removed on
    failure; the current project is replaced only after the staged copy passed digest, schema, integrity and full
    application checks. Published backups are never deleted or modified.
    """
    if type(backup_file_name) is not str or not is_backup_file_name(backup_file_name):
        raise ValidationError(ErrorCode.INVALID_FILE_NAME, detail={"reason": "backup_name"})
    project = canonical_project_path(project_path)
    require_lock(lock, project)
    if lock.open_stores:
        raise InternalError(ErrorCode.LOCK_IN_USE, detail={"reason": "open_store"})
    candidate = _restore_candidate(project, backup_file_name, lock=lock)
    record = candidate.record
    temporary = project.parent / f".aqda-restore-{uuid.uuid4().hex[:16]}"
    if _utf16_length(temporary) > MAX_PATH_UTF16:
        raise StorageError(ErrorCode.UNSUPPORTED_LOCATION, detail={"reason": "path_too_long"})
    refuse_if_pending(project)
    if find_sidecars(project).any:
        raise StorageError(ErrorCode.PROJECT_BUSY, detail={"reason": "project_sidecars"})
    _check_space(project.parent, record.size)
    owned: FileIdentity | None = None
    try:
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOINHERIT", 0)
        try:
            fd = os.open(temporary, flags, 0o600)
        except PermissionError:
            raise StorageError(ErrorCode.ACCESS_DENIED, detail={"reason": "restore_staging"}) from None
        except OSError as exc:
            raise _restore_io_error("restore_staging", exc) from None
        try:
            owned = identity_of(os.fstat(fd))
            try:
                for chunk in _chunks(candidate.path):
                    view = memoryview(chunk)
                    while view:
                        written = os.write(fd, view)
                        if written <= 0:
                            raise OSError("short write")
                        view = view[written:]
            except OSError as exc:
                raise _restore_io_error("restore_copy", exc) from None
            try:
                os.fsync(fd)
            except OSError as exc:
                raise _restore_io_error("restore_flush", exc) from None
        finally:
            os.close(fd)
        if _digest(temporary) != (record.size, record.sha256):
            raise IntegrityError(ErrorCode.BACKUP_VERIFICATION_FAILED, detail={"reason": "restore_copy_mismatch"})
        source = _SourceState(FileIdentity(0, 0), 0, record.schema_version, 0, record.project_id, record.size)
        check, findings = _verify(
            temporary, source, schema.expected_schema(record.schema_version), application_check=True
        )
        if check is not ApplicationCheck.PASSED:
            raise IntegrityError(
                ErrorCode.BACKUP_VERIFICATION_FAILED,
                detail={"reason": "restore_verification_failed", "findings": findings},
            )
        refuse_if_pending(project)
        if find_sidecars(project).any:
            raise StorageError(ErrorCode.PROJECT_BUSY, detail={"reason": "project_sidecars"})
        try:
            target = os.lstat(project)
        except FileNotFoundError:
            target = None
        except OSError:
            raise StorageError(ErrorCode.IO_FAILURE, detail={"reason": "project_target"}) from None
        if target is not None and (is_reparse_point(target) or not stat.S_ISREG(target.st_mode)):
            raise StorageError(ErrorCode.NOT_A_FILE, detail={"reason": "project_target"})
        require_lock(lock, project)
        try:
            os.replace(temporary, project)
        except PermissionError:
            raise StorageError(ErrorCode.ACCESS_DENIED, detail={"reason": "restore_replace"}) from None
        except OSError:
            raise StorageError(ErrorCode.IO_FAILURE, detail={"reason": "restore_replace"}) from None
        try:
            published = os.lstat(project)
        except OSError:
            raise IntegrityError(ErrorCode.BACKUP_VERIFICATION_FAILED, detail={"reason": "restored_missing"}) from None
        if identity_of(published) != owned or published.st_size != record.size:
            raise IntegrityError(ErrorCode.BACKUP_VERIFICATION_FAILED, detail={"reason": "restored_changed"})
    except BaseException as exc:
        if owned is not None:
            left = _remove_owned_file(temporary, owned)
            if left and isinstance(exc, AppError):
                raise type(exc)(
                    exc.code, entity_ids=exc.entity_ids, detail={**exc.detail, "orphan_left": True}
                ) from None
        raise
    return record


def find_current_backup(store: ProjectStore, *, lock: ProjectLock, verify_digest: bool = True) -> BackupRecord | None:
    """The newest recorded backup of the project *as it is now*, or ``None`` (for change-gated backups, D8).

    A backup matches when its manifest names this project id, schema version, project file identity and header change
    counter, and its file still has the recorded size (and digest, unless ``verify_digest`` is False). Matching is a
    heuristic for "nothing changed since": the change counter does not prove that no program bypassing SQLite edited
    the file.
    """
    project = _require_session(store, lock)
    state = _source_state(store, project)
    inventory = inspect_backups(project, lock=lock, verify_digests=verify_digest)
    matches = [
        r
        for r in inventory.recorded
        if (r.project_id, r.schema_version, r.source_identity, r.source_change_counter)
        == (state.project_id, state.version, state.identity, state.change_counter)
    ]
    return max(matches, key=lambda r: r.file_name, default=None)


# --- session and source state -------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _SourceState:
    identity: FileIdentity
    change_counter: int
    version: int
    data_version: int
    project_id: str
    size: int


def _require_session(store: ProjectStore, lock: ProjectLock) -> Path:
    if type(store) is not ProjectStore:
        raise InternalError(ErrorCode.INTERNAL, detail={"reason": "not_a_project_store"})
    project = store.path
    if project is None or store.lock is None:
        raise InternalError(ErrorCode.LOCK_REQUIRED, detail={"reason": "missing"})
    require_lock(lock, project)
    if store.lock is not lock:
        raise InternalError(ErrorCode.LOCK_REQUIRED, detail={"reason": "store_lock_mismatch"})
    store.verify_binding()
    return project


def _source_state(store: ProjectStore, project: Path) -> _SourceState:
    try:
        info = os.lstat(project)
    except OSError:
        raise StorageError(ErrorCode.LOCK_LOST, detail={"reason": "project_file_changed"}) from None
    identity = identity_of(info)
    if is_reparse_point(info) or not stat.S_ISREG(info.st_mode) or identity != store.identity:
        raise StorageError(ErrorCode.LOCK_LOST, detail={"reason": "project_file_changed"})
    sidecars = find_sidecars(project)
    if sidecars.wal or sidecars.shm:
        raise StorageError(ErrorCode.BACKUP_SOURCE_CHANGED, detail={"reason": "wal_companion_files"})
    if sidecars.journal:
        raise StorageError(ErrorCode.PROJECT_BUSY, detail={"reason": "journal_of_another_writer"})
    header = read_header(project)
    if header.is_wal:
        raise StorageError(ErrorCode.BACKUP_SOURCE_CHANGED, detail={"reason": "wal_mode"})
    with store.read() as read:
        data_version = read.query("SELECT * FROM pragma_data_version")[0][0]
        version = read.query("SELECT * FROM pragma_user_version")[0][0]
        rows = read.query("SELECT id FROM project_info")
    if len(rows) != 1 or not isinstance(rows[0][0], str) or type(version) is not int or type(data_version) is not int:
        raise IntegrityError(ErrorCode.INVALID_STORED_RECORD, detail={"reason": "project_row"})
    if version != header.user_version:
        raise StorageError(ErrorCode.BACKUP_SOURCE_CHANGED, detail={"reason": "user_version"})
    return _SourceState(identity, header.change_counter, version, data_version, rows[0][0], info.st_size)


def _compare_states(before: _SourceState, after: _SourceState) -> None:
    for reason, a, b in (
        ("data_version", before.data_version, after.data_version),
        ("change_counter", before.change_counter, after.change_counter),
        ("identity", before.identity, after.identity),
        ("user_version", before.version, after.version),
        ("project_id", before.project_id, after.project_id),
    ):
        if a != b:
            raise StorageError(ErrorCode.BACKUP_SOURCE_CHANGED, detail={"reason": reason})


# --- folder, names, space ---------------------------------------------------------------------------------------


def _stamp() -> str:
    now = datetime.now(UTC)
    return f"{now:%Y%m%dT%H%M%S}{now.microsecond // 1000:03d}Z"


def _existing_folder(folder: Path) -> bool:
    """Whether the backup folder exists; refuses it if it is not a real, unaliased directory."""
    try:
        info = os.lstat(folder)
    except FileNotFoundError:
        return False
    except PermissionError:
        raise StorageError(ErrorCode.ACCESS_DENIED, detail={"reason": "backup_folder"}) from None
    except OSError:
        raise StorageError(ErrorCode.IO_FAILURE, detail={"reason": "backup_folder"}) from None
    if is_reparse_point(info):
        raise StorageError(ErrorCode.UNSUPPORTED_LOCATION, detail={"reason": "backup_folder_reparse_point"})
    if not stat.S_ISDIR(info.st_mode):
        raise StorageError(ErrorCode.UNSUPPORTED_LOCATION, detail={"reason": "backup_folder_not_a_directory"})
    try:
        real = os.path.realpath(folder, strict=True)
    except OSError:
        raise StorageError(ErrorCode.IO_FAILURE, detail={"reason": "backup_folder"}) from None
    if not same_project_path(Path(real), folder):
        raise StorageError(ErrorCode.UNSUPPORTED_LOCATION, detail={"reason": "backup_folder_alias"})
    return True


def _prepare_folder(project: Path) -> Path:
    folder = validate_local_path(companion_path(project, FOLDER_SUFFIX))
    if not _existing_folder(folder):
        try:
            os.mkdir(folder)
        except FileExistsError:
            pass  # created meanwhile; checked below like any existing folder
        except PermissionError:
            raise StorageError(ErrorCode.ACCESS_DENIED, detail={"reason": "backup_folder"}) from None
        except OSError:
            raise StorageError(ErrorCode.IO_FAILURE, detail={"reason": "backup_folder"}) from None
        if not _existing_folder(folder):  # pragma: no cover - mkdir succeeded or the folder appeared
            raise StorageError(ErrorCode.IO_FAILURE, detail={"reason": "backup_folder"})
    require_supported_location(folder)
    return folder


def _utf16_length(path: Path) -> int:
    return len(os.fspath(path).encode("utf-16-le")) // 2


def _check_lengths(partial: Path, final: Path) -> None:
    longest = max(
        _utf16_length(companion_path(partial, _JOURNAL_SUFFIX)),
        _utf16_length(companion_path(final, MANIFEST_SUFFIX)),
        _utf16_length(final.with_name(f".{final.name}{MANIFEST_SUFFIX}.partial")),
    )
    if longest > MAX_PATH_UTF16:
        raise StorageError(ErrorCode.UNSUPPORTED_LOCATION, detail={"reason": "path_too_long"})


def required_free_bytes(project_size: int) -> int:
    """Provisional: the project's size plus ``max(64 MiB, 10 %)``. Not a measured threshold (D8)."""
    return project_size + max(PROVISIONAL_MARGIN_BYTES, int(project_size * PROVISIONAL_MARGIN_FRACTION))


def _check_space(folder: Path, project_size: int) -> None:
    try:
        free = shutil.disk_usage(folder).free
    except OSError:
        raise StorageError(ErrorCode.INSUFFICIENT_SPACE, detail={"reason": "free_space_unknown"}) from None
    needed = required_free_bytes(project_size)
    if free < needed:
        mib = 1024 * 1024
        raise StorageError(
            ErrorCode.INSUFFICIENT_SPACE,
            detail={"reason": "below_provisional_minimum", "needed_mib": -(-needed // mib), "free_mib": free // mib},
        )


# --- verification, artifact, publication ----------------------------------------------------------------------------


def _fail(reason: str, **extra: DetailValue) -> IntegrityError:
    return IntegrityError(ErrorCode.BACKUP_VERIFICATION_FAILED, detail={"reason": reason, **extra})


def _verify(
    partial: Path, source: _SourceState, expected: tuple[schema.SchemaObject, ...], *, application_check: bool
) -> tuple[ApplicationCheck, int]:
    """Storage verification (always) and application verification (when requested and current) of the closed copy."""
    try:
        info = os.lstat(partial)
    except OSError:
        raise _fail("artifact_missing") from None
    if is_reparse_point(info) or not stat.S_ISREG(info.st_mode) or info.st_size <= 0:
        raise _fail("not_a_regular_file")
    if find_sidecars(partial).any:
        raise _fail("companion_files")
    try:
        reader = open_backup_for_verification(partial, max_user_version=source.version)
    except AppError as exc:
        raise _fail("open_refused", cause=exc.code.value) from None
    try:
        header = reader.header
        if header is None or header.application_id != APPLICATION_ID:
            raise _fail("application_id")
        if header.user_version != source.version:
            raise _fail("schema_version")
        if info.st_size % header.page_size:
            raise _fail("size")
        try:
            with reader.read() as read:
                missing, unexpected, changed = schema.compare_schema(read, expected)
                if missing or unexpected or changed:
                    raise _fail("schema", missing=missing, unexpected=unexpected, changed=changed)
                if read.query("SELECT * FROM pragma_integrity_check") != [("ok",)]:
                    raise _fail("integrity_check")
                violations = len(read.query("SELECT * FROM pragma_foreign_key_check"))
                if violations:
                    raise _fail("foreign_key_check", violations=violations)
                if read.query("SELECT id FROM project_info") != [(source.project_id,)]:
                    raise _fail("project_id")
        except IntegrityError as exc:
            if exc.code is ErrorCode.BACKUP_VERIFICATION_FAILED:
                raise
            raise _fail("unreadable", cause=exc.code.value) from None
        if not application_check or source.version != schema.CURRENT_SCHEMA_VERSION:
            return ApplicationCheck.NOT_RUN, 0
        try:
            report = integrity.check_full(reader)
        except AppError as exc:
            raise _fail("application_check_error", cause=exc.code.value) from None
        if report.has_corruption:
            raise _fail("application_check_corruption")
        if report.is_sound:
            return ApplicationCheck.PASSED, 0
        return ApplicationCheck.FAILED, len(report.violations)
    finally:
        reader.close()
        if find_sidecars(partial).any:  # a read-only connection must never leave one
            raise _fail("companion_files_after_verification")


def _chunks(path: Path) -> Iterator[bytes]:
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0))
    try:
        while chunk := os.read(fd, _CHUNK):
            yield chunk
    finally:
        os.close(fd)


def _digest(path: Path) -> tuple[int, str]:
    """Size and SHA-256 of the file, read in chunks."""
    total = 0

    def counted() -> Iterator[bytes]:
        nonlocal total
        for chunk in _chunks(path):
            total += len(chunk)
            yield chunk

    try:
        digest = sha256_chunks(counted())
    except OSError:
        raise StorageError(ErrorCode.IO_FAILURE, detail={"reason": "artifact_read"}) from None
    return total, digest


def _fsync(path: Path) -> None:
    try:
        fd = os.open(path, os.O_RDWR | getattr(os, "O_BINARY", 0))
    except OSError:
        raise StorageError(ErrorCode.IO_FAILURE, detail={"reason": "flush"}) from None
    try:
        os.fsync(fd)
    except OSError:
        raise StorageError(ErrorCode.IO_FAILURE, detail={"reason": "flush"}) from None
    finally:
        os.close(fd)


def _check_published(final: Path, owned: FileIdentity, record: BackupRecord) -> None:
    """The published file must be the verified file object, unchanged, and must open again read-only."""
    try:
        info = os.lstat(final)
    except OSError:
        raise _fail("published_artifact_missing") from None
    if identity_of(info) != owned or info.st_size != record.size:
        raise _fail("published_artifact_changed")
    if _digest(final) != (record.size, record.sha256):
        raise _fail("published_artifact_changed")
    try:
        reader = open_backup_for_verification(final, max_user_version=record.schema_version)
    except AppError as exc:
        raise _fail("published_artifact_unreadable", cause=exc.code.value) from None
    try:
        with reader.read() as read:
            if read.query("SELECT id FROM project_info") != [(record.project_id,)]:
                raise _fail("published_artifact_changed")
    finally:
        reader.close()


def _is_manifest_temp(name: str) -> bool:
    suffix = f"{MANIFEST_SUFFIX}.partial"
    return name.startswith(".") and name.endswith(suffix) and bool(_BACKUP_NAME.fullmatch(name[1 : -len(suffix)]))


def _write_manifest(folder: Path, record: BackupRecord) -> None:
    """Publish ``<backup>.json`` (exclusive temporary file, fsync, no-replace rename). The backup itself stays."""
    target = folder / f"{record.file_name}{MANIFEST_SUFFIX}"
    temporary = folder / f".{record.file_name}{MANIFEST_SUFFIX}.partial"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOINHERIT", 0)
    owned: FileIdentity | None = None
    try:
        fd = os.open(temporary, flags, 0o600)
        try:
            owned = identity_of(os.fstat(fd))
            data = record.manifest_bytes()
            if os.write(fd, data) != len(data):
                raise OSError("short write")
            os.fsync(fd)
        finally:
            os.close(fd)
        rename_no_replace(temporary, target)
    except (OSError, AppError) as exc:
        left = owned is not None and _remove_owned_file(temporary, owned)
        cause = exc.code.value if isinstance(exc, AppError) else "os_error"
        detail: dict[str, DetailValue] = {"reason": "backup_not_recorded", "cause": cause}
        if left:
            detail["orphan_left"] = True
        raise StorageError(ErrorCode.IO_FAILURE, detail=detail) from None


def _load_manifest(folder: Path, backup_name: str) -> BackupRecord | None:
    path = folder / f"{backup_name}{MANIFEST_SUFFIX}"
    try:
        info = os.lstat(path)
        if is_reparse_point(info) or not stat.S_ISREG(info.st_mode) or info.st_size > _MAX_MANIFEST_BYTES:
            return None
        data = path.read_bytes()
    except OSError:
        return None
    return BackupRecord.from_manifest(data, file_name=backup_name)


def _manifest_is_valid(folder: Path, manifest_name: str) -> bool:
    return _load_manifest(folder, manifest_name[: -len(MANIFEST_SUFFIX)]) is not None


def _entry(folder: Path, name: str, size: int, record: BackupRecord | None, verify_digest: bool) -> BackupEntry:
    if record is None:
        return BackupEntry(name, size, "unrecorded", None, False)
    if size != record.size:
        return BackupEntry(name, size, "modified", record, False)
    if verify_digest:
        try:
            matches = _digest(folder / name) == (record.size, record.sha256)
        except StorageError:
            matches = False
        return BackupEntry(name, size, "recorded" if matches else "modified", record, True)
    return BackupEntry(name, size, "recorded", record, False)


# --- cleanup of this call's own files ---------------------------------------------------------------------------


def _remove_owned_file(path: Path, owned: FileIdentity) -> bool:
    """Remove ``path`` only if it is still the file object this call created. True if something was left behind."""
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    if is_reparse_point(info) or not stat.S_ISREG(info.st_mode) or identity_of(info) != owned:
        return True  # not ours any more: never removed
    try:
        os.remove(path)
    except OSError:
        return True
    return False


def _remove_owned_partial(partial: Path, owned: FileIdentity) -> bool:
    """Remove the ``.partial`` file this call created and the journal SQLite made for it. True if anything is left.

    The journal is SQLite's companion of a file whose unique name this call created exclusively (a pre-existing
    companion of that name was refused before connecting), so it belongs to this call as well.
    """
    left = _remove_owned_file(partial, owned)
    journal = companion_path(partial, _JOURNAL_SUFFIX)
    try:
        info = os.lstat(journal)
    except FileNotFoundError:
        return left
    except OSError:
        return True
    if is_reparse_point(info) or not stat.S_ISREG(info.st_mode):
        return True
    try:
        os.remove(journal)
    except OSError:
        return True
    return left


__all__ = [
    "BACKUP_SUFFIX",
    "FOLDER_SUFFIX",
    "ApplicationCheck",
    "BackupEntry",
    "BackupInventory",
    "BackupPurpose",
    "BackupRecord",
    "Verification",
    "backup_folder_for",
    "create_verified_backup",
    "find_current_backup",
    "inspect_backups",
    "is_restorable_entry",
    "required_free_bytes",
    "restore_verified_backup",
    "validate_backup_for_restore",
]
