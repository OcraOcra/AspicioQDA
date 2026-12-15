"""Verified backup restoration safety (Tier A1).

Synthetic projects under pytest's ``tmp_path`` only. Restoration replaces only a closed project file after staging
and fully verifying a copy; corrupt, modified or unrecorded backups are refused without changing the project.
"""

import errno
import os
import shutil
import sqlite3
import sys
from collections.abc import Callable, Iterator
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Any, Final, NamedTuple

import pytest

from aspicioqda.domain.digests import sha256_bytes, sha256_text
from aspicioqda.domain.errors import AppError, ErrorCode, IntegrityError, InternalError, StorageError, ValidationError
from aspicioqda.domain.ids import AuthorId, DocumentId, RevisionId, new_id
from aspicioqda.domain.records import Document, SourceRevision, Timestamp
from aspicioqda.storage import backup, repo
from aspicioqda.storage.backup import (
    ApplicationCheck,
    BackupEntry,
    BackupPurpose,
    Verification,
    backup_folder_for,
    create_verified_backup,
    inspect_backups,
    is_restorable_entry,
    restore_verified_backup,
    validate_backup_for_restore,
)
from aspicioqda.storage.connection import ProjectStore
from aspicioqda.storage.locking import ProjectLock, acquire_project_lock
from aspicioqda.storage.project_file import open_project

if sys.platform != "win32":  # pragma: no cover
    pytest.skip("backup restoration is tested on Windows", allow_module_level=True)

A: Final = AuthorId("0b4f6c1e-2d3a-4b5c-8d9e-0f1a2b3c4d5e")
T: Final = Timestamp("2026-11-04T09:15:00.250Z")
TEXT: Final = "Texto sintetico de respaldo.\n"


class Session(NamedTuple):
    path: Path
    lock: ProjectLock
    store: ProjectStore


def add_document(store: ProjectStore, name: str, text: str) -> DocumentId:
    doc = Document(DocumentId(new_id()), name, "", T, A, T, A)
    data = text.encode("utf-8")
    rev = SourceRevision(
        RevisionId(new_id()),
        doc.id,
        1,
        data,
        sha256_bytes(data),
        f"{name}.txt",
        "txt",
        None,
        "utf-8",
        True,
        "LF",
        text,
        sha256_text(text),
        len(text),
        False,
        T,
    )
    with store.transaction() as tx:
        repo.insert_document(tx, doc, rev)
    return doc.id


def document_names(store: ProjectStore) -> list[str]:
    with store.read() as read:
        return [doc.name for doc in repo.list_documents(read)]


@pytest.fixture
def session(created_project: Callable[..., Path], lock_for: Callable[[Path], ProjectLock]) -> Iterator[Session]:
    path = created_project()
    lock = lock_for(path)
    store = open_project(path, lock=lock)
    add_document(store, "primero", TEXT)
    yield Session(path, lock, store)


def take(s: Session, **kwargs: Any) -> backup.BackupRecord:
    return create_verified_backup(s.store, lock=s.lock, purpose=BackupPurpose.MANUAL, **kwargs)


def staging_files(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir() if p.name.startswith(".aqda-restore-"))


def refused(
    action: Callable[[], object], error_type: type[AppError], code: ErrorCode, reason: str | None = None
) -> AppError:
    with pytest.raises(error_type) as caught:
        action()
    assert caught.value.code is code, str(caught.value)
    if reason is not None:
        assert caught.value.detail.get("reason") == reason, str(caught.value)
    return caught.value


# --- validation and listing ----------------------------------------------------------------------------------------


def test_inspection_marks_only_digest_checked_application_verified_current_backups_restorable(session: Session) -> None:
    record = take(session)
    quick = inspect_backups(session.path, lock=session.lock)
    full = inspect_backups(session.path, lock=session.lock, verify_digests=True)
    assert [entry.digest_checked for entry in quick.backups] == [False]
    assert [entry.digest_checked for entry in full.backups] == [True]
    assert not is_restorable_entry(quick.backups[0])
    assert is_restorable_entry(full.backups[0])
    loaded = full.recorded[0]
    old = BackupEntry("x.aqda-backup", 1, "recorded", replace(loaded, schema_version=loaded.schema_version - 1), True)
    failed = BackupEntry("x.aqda-backup", 1, "recorded", replace(loaded, verification=Verification.STORAGE), True)
    modified = BackupEntry(record.file_name, record.size, "modified", loaded, False)
    assert not is_restorable_entry(old)
    assert not is_restorable_entry(failed)
    assert not is_restorable_entry(modified)


def test_validate_accepts_a_current_application_verified_recorded_backup(session: Session) -> None:
    record = take(session)
    loaded = validate_backup_for_restore(session.path, record.file_name, lock=session.lock)
    assert (loaded.file_name, loaded.sha256, loaded.size, loaded.project_id) == (
        record.file_name,
        record.sha256,
        record.size,
        record.project_id,
    )
    assert loaded.verification is Verification.APPLICATION and loaded.application_check is ApplicationCheck.PASSED


# --- successful restoration ----------------------------------------------------------------------------------------


def test_restore_replaces_closed_project_with_earlier_verified_state(session: Session) -> None:
    first_names = sorted(document_names(session.store))
    record = take(session)
    add_document(session.store, "segundo", "Otro texto.\n")
    assert sorted(document_names(session.store)) == ["primero", "segundo"]
    session.store.close()
    restored = restore_verified_backup(session.path, record.file_name, lock=session.lock)
    assert restored.file_name == record.file_name and restored.sha256 == record.sha256
    assert staging_files(session.path.parent) == []
    reopened = open_project(session.path, lock=session.lock)
    try:
        assert sorted(document_names(reopened)) == first_names
        with reopened.read() as read:
            docs = repo.list_documents(read)
            assert len(docs) == 1 and docs[0].name == "primero"
    finally:
        reopened.close()
    # The backup folder is untouched by restoration.
    assert [entry.file_name for entry in inspect_backups(session.path, lock=session.lock).backups] == [record.file_name]


# --- refusals: invalid, missing, corrupt, modified, unrecorded -----------------------------------------------------


def test_invalid_and_missing_backup_names_are_refused(session: Session, tmp_path: Path) -> None:
    session.store.close()
    for bad in ("", "../fuera.aqda-backup", "no-es-un-respaldo.aqda-backup", "x\\y.aqda-backup"):
        refused(
            partial(validate_backup_for_restore, session.path, bad, lock=session.lock),
            ValidationError,
            ErrorCode.INVALID_FILE_NAME,
            "backup_name",
        )
        refused(
            partial(restore_verified_backup, session.path, bad, lock=session.lock),
            ValidationError,
            ErrorCode.INVALID_FILE_NAME,
            "backup_name",
        )
    reopened = open_project(session.path, lock=session.lock)
    try:
        record = create_verified_backup(reopened, lock=session.lock, purpose=BackupPurpose.MANUAL)
    finally:
        reopened.close()
    missing_name = record.file_name.replace("-manual-", "-open-")
    with pytest.raises(StorageError) as caught:
        validate_backup_for_restore(session.path, missing_name, lock=session.lock)
    assert caught.value.code is ErrorCode.NOT_FOUND and caught.value.detail.get("reason") == "backup_missing"
    # Wrong lock and an open store are programming errors, not file changes.
    other = tmp_path / "otro.aspicio"
    with acquire_project_lock(other, retry_seconds=0) as other_lock:
        refused(
            lambda: restore_verified_backup(session.path, record.file_name, lock=other_lock),
            InternalError,
            ErrorCode.LOCK_REQUIRED,
            "wrong_project",
        )
    store = open_project(session.path, lock=session.lock)
    try:
        refused(
            lambda: restore_verified_backup(session.path, record.file_name, lock=session.lock),
            InternalError,
            ErrorCode.LOCK_IN_USE,
            "open_store",
        )
    finally:
        store.close()
    assert session.path.is_file()


def test_modified_and_unrecorded_backups_are_refused_without_touching_project(session: Session) -> None:
    record = take(session)
    original_project = session.path.read_bytes()
    session.store.close()
    folder = backup_folder_for(session.path)
    artifact = folder / record.file_name
    data = bytearray(artifact.read_bytes())
    data[-1] ^= 0xFF
    artifact.write_bytes(bytes(data))
    refused(
        lambda: validate_backup_for_restore(session.path, record.file_name, lock=session.lock),
        IntegrityError,
        ErrorCode.BACKUP_VERIFICATION_FAILED,
        "backup_modified",
    )
    refused(
        lambda: restore_verified_backup(session.path, record.file_name, lock=session.lock),
        IntegrityError,
        ErrorCode.BACKUP_VERIFICATION_FAILED,
        "backup_modified",
    )
    assert session.path.read_bytes() == original_project and staging_files(session.path.parent) == []
    manifest = folder / f"{record.file_name}.json"
    manifest.write_bytes(b"manifiesto danado")
    refused(
        lambda: restore_verified_backup(session.path, record.file_name, lock=session.lock),
        IntegrityError,
        ErrorCode.BACKUP_VERIFICATION_FAILED,
        "backup_unrecorded",
    )
    assert session.path.read_bytes() == original_project and staging_files(session.path.parent) == []


def test_corrupt_database_with_matching_manifest_digest_fails_full_verification(session: Session) -> None:
    record = take(session)
    original_project = session.path.read_bytes()
    session.store.close()
    folder = backup_folder_for(session.path)
    artifact = folder / record.file_name
    conn = sqlite3.connect(artifact, autocommit=True)
    try:
        root, page_size = conn.execute(
            "SELECT rootpage, (SELECT * FROM pragma_page_size) FROM sqlite_schema WHERE name = 'source_revision'"
        ).fetchone()
    finally:
        conn.close()
    manifest = folder / f"{record.file_name}.json"
    loaded = backup.BackupRecord.from_manifest(manifest.read_bytes(), file_name=record.file_name)
    assert loaded is not None
    data = bytearray(artifact.read_bytes())
    data[(root - 1) * page_size] = 0x00
    artifact.write_bytes(bytes(data))
    forged = replace(loaded, size=len(data), sha256=sha256_bytes(bytes(data)))
    manifest.write_bytes(forged.manifest_bytes())
    inventory = inspect_backups(session.path, lock=session.lock, verify_digests=True)
    assert inventory.backups[0].status == "recorded" and is_restorable_entry(inventory.backups[0])
    refused(
        lambda: restore_verified_backup(session.path, record.file_name, lock=session.lock),
        IntegrityError,
        ErrorCode.BACKUP_VERIFICATION_FAILED,
    )
    assert session.path.read_bytes() == original_project and staging_files(session.path.parent) == []


def test_backups_not_application_verified_or_for_older_schema_are_refused(session: Session) -> None:
    unverified = take(session, application_check=False)
    loaded = inspect_backups(session.path, lock=session.lock, verify_digests=True)
    entry = next(e for e in loaded.backups if e.file_name == unverified.file_name)
    entry_record = entry.record
    assert entry_record is not None
    assert (entry_record.verification, entry_record.application_check) == (
        Verification.STORAGE,
        ApplicationCheck.NOT_RUN,
    )
    assert not is_restorable_entry(entry)
    refused(
        lambda: validate_backup_for_restore(session.path, unverified.file_name, lock=session.lock),
        IntegrityError,
        ErrorCode.BACKUP_VERIFICATION_FAILED,
        "backup_not_application_verified",
    )
    verified = take(session)
    folder = backup_folder_for(session.path)
    record = next(
        e.record for e in inspect_backups(session.path, lock=session.lock).backups if e.file_name == verified.file_name
    )
    assert record is not None
    older = replace(record, schema_version=record.schema_version - 1)
    (folder / f"{verified.file_name}.json").write_bytes(older.manifest_bytes())
    refused(
        lambda: validate_backup_for_restore(session.path, verified.file_name, lock=session.lock),
        ValidationError,
        ErrorCode.CONSTRAINT_VIOLATION,
        "backup_schema_version",
    )


# --- staging failure cleanup and project sidecars ------------------------------------------------------------------


def test_sidecar_or_recovery_pending_blocks_restore(session: Session) -> None:
    record = take(session)
    original = session.path.read_bytes()
    session.store.close()
    journal = session.path.with_name(f"{session.path.name}-journal")
    journal.write_bytes(b"diario")
    try:
        refused(
            lambda: restore_verified_backup(session.path, record.file_name, lock=session.lock),
            StorageError,
            ErrorCode.PROJECT_BUSY,
            "project_sidecars",
        )
        assert session.path.read_bytes() == original and staging_files(session.path.parent) == []
    finally:
        journal.unlink()
    marker = session.path.with_name(f"{session.path.name}.recovery-pending")
    marker.write_bytes(b"pendiente")
    try:
        refused(
            lambda: restore_verified_backup(session.path, record.file_name, lock=session.lock),
            StorageError,
            ErrorCode.RECOVERY_REQUIRED,
            "recovery_pending",
        )
        assert session.path.read_bytes() == original and staging_files(session.path.parent) == []
    finally:
        marker.unlink()


def test_low_free_space_is_refused_before_staging(session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    record = take(session)
    original = session.path.read_bytes()
    session.store.close()
    usage = shutil.disk_usage(session.path.parent)
    monkeypatch.setattr(shutil, "disk_usage", lambda path: usage._replace(free=1024))
    refused(
        lambda: restore_verified_backup(session.path, record.file_name, lock=session.lock),
        StorageError,
        ErrorCode.INSUFFICIENT_SPACE,
        "below_provisional_minimum",
    )
    assert session.path.read_bytes() == original and staging_files(session.path.parent) == []


def test_enospc_during_copy_is_reported_as_disk_full_and_cleans_staging(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    record = take(session)
    original = session.path.read_bytes()
    session.store.close()

    def no_disk_space(fd: int, data: object) -> int:
        raise OSError(errno.ENOSPC, "no space left")

    monkeypatch.setattr(os, "write", no_disk_space)
    refused(
        lambda: restore_verified_backup(session.path, record.file_name, lock=session.lock),
        StorageError,
        ErrorCode.DISK_FULL,
        "restore_copy",
    )
    assert session.path.read_bytes() == original and staging_files(session.path.parent) == []


def test_replace_failure_cleans_staging_and_leaves_project_and_backups_untouched(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    record = take(session)
    original = session.path.read_bytes()
    folder = backup_folder_for(session.path)
    backups_before = {p.name: p.read_bytes() for p in folder.iterdir()}
    session.store.close()

    def deny_replace(source: Any, target: Any) -> None:
        raise PermissionError(13, "denied", str(target))

    monkeypatch.setattr(os, "replace", deny_replace)
    error = refused(
        lambda: restore_verified_backup(session.path, record.file_name, lock=session.lock),
        StorageError,
        ErrorCode.ACCESS_DENIED,
        "restore_replace",
    )
    assert error.__cause__ is None
    assert session.path.read_bytes() == original and staging_files(session.path.parent) == []
    assert {p.name: p.read_bytes() for p in folder.iterdir()} == backups_before


def test_restore_errors_never_expose_paths_or_content(session: Session) -> None:
    record = take(session)
    session.store.close()
    artifact = backup_folder_for(session.path) / record.file_name
    artifact.write_bytes(b"no es una base de datos sqlite")
    errors: list[AppError] = []
    try:
        restore_verified_backup(session.path, record.file_name, lock=session.lock)
    except AppError as exc:
        errors.append(exc)
    assert errors and errors[0].code is ErrorCode.BACKUP_VERIFICATION_FAILED
    rendered = f"{errors[0]} {errors[0]!r} {dict(errors[0].detail)!r}"
    for secret in ("Texto sintetico", str(session.path), str(session.path.parent), "primero"):
        assert secret not in rendered
    # Cleanup of the fixture's metadata stays possible: the original file is still a valid project.
    assert session.path.is_file() and os.path.getsize(session.path) > 0
