"""Verified online backups (ADR-004 A5a/A5b, D8; Stage 4, Step 4.2a).

Synthetic projects under pytest's ``tmp_path`` only. Failures are injected by wrapping module functions; no process
is killed and no large file is allocated.
"""

import ctypes
import gc
import os
import shutil
import sqlite3
import sys
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, Final, NamedTuple

import pytest

from aspicioqda.domain.digests import sha256_bytes, sha256_text
from aspicioqda.domain.errors import AppError, ErrorCode, InternalError, StorageError
from aspicioqda.domain.ids import AuthorId, CodeId, CodingId, DocumentId, QuotationId, RevisionId, new_id
from aspicioqda.domain.offsets import CodePoint, CpRange
from aspicioqda.domain.records import Code, Coding, Document, Quotation, SourceRevision, Timestamp
from aspicioqda.storage import backup, connection, repo, schema
from aspicioqda.storage.backup import (
    ApplicationCheck,
    BackupPurpose,
    BackupRecord,
    Verification,
    backup_folder_for,
    create_verified_backup,
    find_current_backup,
    inspect_backups,
)
from aspicioqda.storage.connection import ConnectionPolicy, ProjectStore, create_new
from aspicioqda.storage.fsops import identity_of, rename_no_replace
from aspicioqda.storage.header import read_header
from aspicioqda.storage.locking import ProjectLock, acquire_project_lock
from aspicioqda.storage.project_file import open_project

if sys.platform != "win32":  # pragma: no cover
    pytest.skip("backups are tested on Windows", allow_module_level=True)

import _winapi

type LockFor = Callable[[Path], ProjectLock]

A: Final = AuthorId("0b4f6c1e-2d3a-4b5c-8d9e-0f1a2b3c4d5e")
T: Final = Timestamp("2026-11-04T09:15:00.250Z")
SECRET_TEXT: Final = (
    "Relato reservado: Jose\N{COMBINING ACUTE ACCENT} \U0001f468\N{ZERO WIDTH JOINER}\U0001f469 fin\n"
    "\N{LINE SEPARATOR}l\N{LATIN SMALL LETTER I WITH ACUTE}nea \U0010fffd"
)
SECRET_BYTES: Final = b"\xef\xbb\xbf" + SECRET_TEXT.replace("\n", "\r\n").encode("utf-8")  # CRLF on disk
SECRET_CODE: Final = "Codigo confidencial Clinica"
SECRET_NAME: Final = "Entrevistas confidenciales Participante 7"


class Session(NamedTuple):
    path: Path
    lock: ProjectLock
    store: ProjectStore


def _populate(store: ProjectStore) -> None:
    doc = Document(DocumentId(new_id()), "Entrevista \U0001f6b2", "", T, A, T, A)
    rev = SourceRevision(
        RevisionId(new_id()), doc.id, 1, SECRET_BYTES, sha256_bytes(SECRET_BYTES), "e.txt", "txt", None, "utf-8",
        True, "CRLF", SECRET_TEXT, sha256_text(SECRET_TEXT), len(SECRET_TEXT), False, T,
    )  # fmt: skip
    start = SECRET_TEXT.index("Jose")
    quote = Quotation(
        QuotationId(new_id()), doc.id, CpRange(rev.id, rev.text_sha256, CodePoint(start), CodePoint(start + 5)),
        SECRET_TEXT[start : start + 5], "", T, A, T, A,
    )  # fmt: skip
    code = Code(CodeId(new_id()), None, SECRET_CODE, "#a0b1c2", "", True, T, A, T, A)
    with store.transaction() as tx:
        repo.insert_document(tx, doc, rev)
        repo.insert_quotation(tx, quote)
        repo.insert_code(tx, code)
        repo.insert_coding(tx, Coding(CodingId(new_id()), quote.id, code.id, T, A))


@pytest.fixture
def session(created_project: Callable[..., Path], lock_for: LockFor) -> Iterator[Session]:
    """An open, locked, populated synthetic project (closed by ``lock_for`` after the test)."""
    path = created_project()
    lock = lock_for(path)
    store = open_project(path, lock=lock)
    _populate(store)
    yield Session(path, lock, store)


def contents(store: ProjectStore) -> dict[str, Any]:
    with store.read() as read:
        documents = repo.list_documents(read)
        return {
            "project": repo.get_project_info(read),
            "documents": documents,
            "revisions": [repo.get_current_revision(read, d.id) for d in documents],
            "quotations": [repo.list_quotations(read, d.id) for d in documents],
            "codes": repo.list_codes(read),
        }


def names(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


def handle_count() -> int:
    gc.collect()
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    count = ctypes.c_ulong(0)
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    assert kernel32.GetProcessHandleCount(ctypes.c_void_p(kernel32.GetCurrentProcess()), ctypes.byref(count))
    return int(count.value)


def refused(action: Callable[[], object], code: ErrorCode, reason: str | None = None) -> AppError:
    with pytest.raises(AppError) as caught:
        action()
    assert caught.value.code is code, str(caught.value)
    if reason is not None:
        assert caught.value.detail.get("reason") == reason, str(caught.value)
    assert caught.value.__cause__ is None
    return caught.value


def take(s: Session, purpose: BackupPurpose = BackupPurpose.MANUAL, **kwargs: Any) -> BackupRecord:
    return create_verified_backup(s.store, lock=s.lock, purpose=purpose, **kwargs)


def tampering_backup(change: Callable[[Path], None]) -> Callable[..., None]:
    """A ``run_online_backup`` that copies normally, then changes the private destination before verification."""
    real = connection.run_online_backup

    def run(source: ProjectStore, target: ProjectStore, *, timeout_seconds: float) -> None:
        real(source, target, timeout_seconds=timeout_seconds)
        assert target.path is not None
        change(target.path)

    return run


def raw(path: Path, *statements: str) -> None:
    conn = sqlite3.connect(path, autocommit=True)
    try:
        for statement in statements:
            conn.execute(statement)
    finally:
        conn.close()


# --- success ------------------------------------------------------------------------------------------------------


def test_backup_is_verified_published_and_restorable_exactly(session: Session, tmp_path: Path) -> None:
    before = contents(session.store)
    record = take(session)
    folder = backup_folder_for(session.path)
    assert names(folder) == [record.file_name, f"{record.file_name}.json"]  # no temporary file, no journal
    assert (record.verification, record.application_check, record.application_findings) == (
        Verification.APPLICATION,
        ApplicationCheck.PASSED,
        0,
    )
    assert record.project_id == before["project"].id and record.schema_version == schema.CURRENT_SCHEMA_VERSION
    published = folder / record.file_name
    assert record.size == published.stat().st_size and record.sha256 == sha256_bytes(published.read_bytes())
    assert record.store_token == session.store.token and record.copy_ms is not None and record.verify_ms is not None
    # The copy, opened as a project of its own, holds exactly the same records, text and original bytes.
    restored = tmp_path / "restaurado" / "copia.aspicio"
    restored.parent.mkdir()
    shutil.copyfile(published, restored)
    with acquire_project_lock(restored, retry_seconds=0) as lock:
        copy = open_project(restored, lock=lock)
        after = contents(copy)
        copy.close()
    assert after == before
    revision = after["revisions"][0]
    assert revision.text == SECRET_TEXT and revision.original_bytes == SECRET_BYTES


def test_manifest_round_trips_and_names_only_generated_values(session: Session) -> None:
    record = take(session, BackupPurpose.OPEN)
    manifest = backup_folder_for(session.path) / f"{record.file_name}.json"
    data = manifest.read_bytes()
    loaded = BackupRecord.from_manifest(data, file_name=record.file_name)
    assert loaded is not None
    assert loaded.purpose is BackupPurpose.OPEN and loaded.store_token is None  # session facts are not persisted
    assert (loaded.sha256, loaded.size, loaded.source_identity) == (record.sha256, record.size, record.source_identity)
    text = data.decode("ascii")
    for secret in (SECRET_NAME, SECRET_CODE, "Relato", str(session.path.parent)):
        assert secret not in text
    assert BackupRecord.from_manifest(data.replace(b'"size":', b'"size": '), file_name=record.file_name) is None
    assert BackupRecord.from_manifest(data, file_name="otro.aqda-backup") is None


def test_backup_changes_nothing_in_the_source_project(session: Session) -> None:
    path = session.path
    before = (path.read_bytes(), path.stat().st_mtime_ns, read_header(path).change_counter)
    for _ in range(2):
        take(session)
    assert (path.read_bytes(), path.stat().st_mtime_ns, read_header(path).change_counter) == before
    assert session.store.is_usable and session.lock.open_stores == 1  # the private connections were never attached
    with session.store.transaction() as tx:
        tx.execute("UPDATE project_info SET description = ?", ("sigue",))


def test_find_current_backup_follows_the_project_state(session: Session) -> None:
    assert find_current_backup(session.store, lock=session.lock) is None
    record = take(session, BackupPurpose.IMPORT)
    current = find_current_backup(session.store, lock=session.lock)
    assert current is not None and current.file_name == record.file_name
    with session.store.transaction() as tx:
        tx.execute("UPDATE project_info SET description = ?", ("cambio",))
    assert find_current_backup(session.store, lock=session.lock) is None  # the project changed since


# --- session preconditions ----------------------------------------------------------------------------------------


def test_backup_is_refused_during_a_source_transaction(session: Session) -> None:
    with session.store.transaction():
        refused(lambda: take(session), ErrorCode.TRANSACTION_ALREADY_OPEN)
    assert not backup_folder_for(session.path).exists()


def test_backup_needs_the_store_own_held_lock(session: Session, tmp_path: Path) -> None:
    other_path = tmp_path / "otro.aspicio"
    with acquire_project_lock(other_path, retry_seconds=0) as other:
        refused(
            lambda: create_verified_backup(session.store, lock=other, purpose=BackupPurpose.MANUAL),
            ErrorCode.LOCK_REQUIRED,
            "wrong_project",
        )
    refused(
        lambda: create_verified_backup(session.store, lock=None, purpose=BackupPurpose.MANUAL),  # type: ignore[arg-type]
        ErrorCode.LOCK_REQUIRED,
        "missing",
    )
    session.lock._held = False  # a lock lost behind the session's back (release itself is refused while open)
    try:
        refused(lambda: take(session), ErrorCode.LOCK_REQUIRED, "released")
    finally:
        session.lock._held = True
    temporary = create_new(tmp_path / "temporal.sqlite")
    try:
        refused(
            lambda: create_verified_backup(temporary, lock=session.lock, purpose=BackupPurpose.MANUAL),
            ErrorCode.LOCK_REQUIRED,
            "missing",
        )
    finally:
        temporary.close()
    assert not backup_folder_for(session.path).exists()


def test_backup_belongs_to_the_session_thread(session: Session) -> None:
    errors: list[AppError] = []

    def elsewhere() -> None:
        try:
            take(session)
        except AppError as exc:
            errors.append(exc)

    thread = threading.Thread(target=elsewhere)
    thread.start()
    thread.join(timeout=30)
    assert [e.code for e in errors] == [ErrorCode.WRONG_THREAD]


def test_purpose_must_be_a_backup_purpose(session: Session) -> None:
    with pytest.raises(ValueError):
        create_verified_backup(session.store, lock=session.lock, purpose="manual")  # type: ignore[arg-type]


# --- folder, paths and space --------------------------------------------------------------------------------------


def test_inaccessible_backup_folder_is_refused(session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    def denied(path: Any, *args: Any, **kwargs: Any) -> None:
        raise PermissionError(13, "denied", str(path))

    monkeypatch.setattr(os, "mkdir", denied)
    refused(lambda: take(session), ErrorCode.ACCESS_DENIED, "backup_folder")
    monkeypatch.undo()
    assert not backup_folder_for(session.path).exists()


def test_read_only_backup_folder_is_refused_and_left_clean(session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    backup_folder_for(session.path).mkdir()
    real_open = os.open

    def denied(path: Any, flags: int, mode: int = 0o777) -> int:
        if Path(path).parent == backup_folder_for(session.path):
            raise PermissionError(13, "denied", str(path))
        return real_open(path, flags, mode)

    monkeypatch.setattr(os, "open", denied)
    refused(lambda: take(session), ErrorCode.ACCESS_DENIED)
    monkeypatch.undo()
    assert names(backup_folder_for(session.path)) == []


def test_junction_or_file_as_backup_folder_is_refused(session: Session, tmp_path: Path) -> None:
    folder = backup_folder_for(session.path)
    elsewhere = tmp_path / "otro-sitio"
    elsewhere.mkdir()
    _winapi.CreateJunction(str(elsewhere), str(folder))
    refused(lambda: take(session), ErrorCode.UNSUPPORTED_LOCATION, "backup_folder_reparse_point")
    assert names(elsewhere) == []
    os.rmdir(folder)  # removes the junction only
    folder.write_bytes(b"no es una carpeta")
    refused(lambda: take(session), ErrorCode.UNSUPPORTED_LOCATION, "backup_folder_not_a_directory")
    assert folder.read_bytes() == b"no es una carpeta"


def test_paths_too_long_for_the_backup_files_are_refused_before_creating_anything(
    tmp_path: Path, lock_for: LockFor, created_project: Callable[..., Path]
) -> None:
    budget = 205 - len(str(tmp_path)) - len("\\proyecto.aspicio")
    deep = created_project(f"{'c' * budget}/proyecto.aspicio")
    assert len(str(deep)) <= 206  # the project and its lock file are fine; the backup files would not be
    lock = lock_for(deep)
    store = open_project(deep, lock=lock)
    try:
        refused(
            lambda: create_verified_backup(store, lock=lock, purpose=BackupPurpose.MANUAL),
            ErrorCode.UNSUPPORTED_LOCATION,
            "path_too_long",
        )
    finally:
        store.close()
    assert not backup_folder_for(deep).exists()


def test_unicode_project_folder_is_backed_up(
    tmp_path: Path, lock_for: LockFor, created_project: Callable[..., Path]
) -> None:
    path = created_project(
        "Jose\N{COMBINING ACUTE ACCENT} \U0001f6b2/proyecto \N{LATIN SMALL LETTER N WITH TILDE}.aspicio"
    )
    lock = lock_for(path)
    store = open_project(path, lock=lock)
    try:
        record = create_verified_backup(store, lock=lock, purpose=BackupPurpose.MANUAL)
    finally:
        store.close()
    assert (backup_folder_for(path) / record.file_name).is_file()


def test_insufficient_or_unknown_free_space_is_refused(session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    usage = shutil.disk_usage(session.path.parent)
    monkeypatch.setattr(shutil, "disk_usage", lambda path: usage._replace(free=1024))
    error = refused(lambda: take(session), ErrorCode.INSUFFICIENT_SPACE, "below_provisional_minimum")
    assert error.detail["free_mib"] == 0 and isinstance(error.detail["needed_mib"], int)

    def unknown(path: Any) -> Any:
        raise OSError("no information")

    monkeypatch.setattr(shutil, "disk_usage", unknown)
    refused(lambda: take(session), ErrorCode.INSUFFICIENT_SPACE, "free_space_unknown")
    monkeypatch.undo()
    assert names(backup_folder_for(session.path)) == []


def test_provisional_space_rule() -> None:
    mib = 1024 * 1024
    assert backup.required_free_bytes(10 * mib) == 10 * mib + 64 * mib
    assert backup.required_free_bytes(1000 * mib) == 1100 * mib


# --- the source must not change -------------------------------------------------------------------------------------


def test_a_commit_by_another_connection_during_backup_is_detected(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = connection.run_online_backup

    def concurrent_commit(source: ProjectStore, target: ProjectStore, *, timeout_seconds: float) -> None:
        real(source, target, timeout_seconds=timeout_seconds)
        raw(session.path, "UPDATE project_info SET description = 'otro programa'")  # ignores the advisory lock

    monkeypatch.setattr(backup, "run_online_backup", concurrent_commit)
    refused(lambda: take(session), ErrorCode.BACKUP_SOURCE_CHANGED, "data_version")
    assert names(backup_folder_for(session.path)) == []  # nothing published, own temporary files removed


def test_a_source_locked_by_another_program_times_out(
    created_project: Callable[..., Path], lock_for: LockFor, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = created_project()
    lock = lock_for(path)
    store = open_project(path, lock=lock, policy=ConnectionPolicy(busy_timeout_ms=50))
    real = connection.run_online_backup

    def blocked(source: ProjectStore, target: ProjectStore, *, timeout_seconds: float) -> None:
        other = sqlite3.connect(path, autocommit=True)
        try:
            other.execute("BEGIN EXCLUSIVE")
            real(source, target, timeout_seconds=timeout_seconds)
        finally:
            other.execute("ROLLBACK")
            other.close()

    monkeypatch.setattr(backup, "run_online_backup", blocked)
    try:
        refused(
            lambda: create_verified_backup(store, lock=lock, purpose=BackupPurpose.MANUAL, busy_seconds=0.3),
            ErrorCode.PROJECT_BUSY,
            "backup_timeout",
        )
    finally:
        store.close()
    assert names(backup_folder_for(path)) == []


# --- verification failures --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("statements", "reason"),
    [
        (("CREATE TABLE extra (x TEXT)",), "schema"),
        (
            (
                "PRAGMA foreign_keys = OFF",
                "INSERT INTO coding VALUES ('5a9e1b6d-7c8f-4a01-9243-5e6f708192a3',"
                " '3e7c9f4b-5a6d-4e8f-b021-3c4d5e6f7081', '4f8d0a5c-6b7e-4f90-8132-4d5e6f708192',"
                f" '{T}', '{A}')",
            ),
            "foreign_key_check",
        ),
        (("UPDATE project_info SET id = '11111111-2222-4333-8444-555555555555'",), "project_id"),
        ((f"PRAGMA user_version = {schema.CURRENT_SCHEMA_VERSION + 1}",), "open_refused"),
    ],
    ids=["schema", "foreign-keys", "project-id", "version"],
)
def test_a_copy_that_fails_verification_is_never_published(
    session: Session, monkeypatch: pytest.MonkeyPatch, statements: tuple[str, ...], reason: str
) -> None:
    monkeypatch.setattr(backup, "run_online_backup", tampering_backup(lambda target: raw(target, *statements)))
    refused(lambda: take(session), ErrorCode.BACKUP_VERIFICATION_FAILED, reason)
    assert names(backup_folder_for(session.path)) == []


def test_a_corrupt_copy_is_never_published(session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    def corrupt(target: Path) -> None:
        conn = sqlite3.connect(target, autocommit=True)
        try:
            root, page_size = conn.execute(
                "SELECT rootpage, (SELECT * FROM pragma_page_size) FROM sqlite_schema WHERE name = 'source_revision'"
            ).fetchone()
        finally:
            conn.close()
        data = bytearray(target.read_bytes())
        data[(root - 1) * page_size] = 0x00
        target.write_bytes(bytes(data))

    monkeypatch.setattr(backup, "run_online_backup", tampering_backup(corrupt))
    error = refused(lambda: take(session), ErrorCode.BACKUP_VERIFICATION_FAILED)
    assert error.detail["reason"] in {"integrity_check", "unreadable", "open_refused"}
    assert names(backup_folder_for(session.path)) == []


def test_invalid_application_data_is_backed_up_but_never_called_application_verified(session: Session) -> None:
    # The source itself holds a revision whose stored digest is wrong: SQLite and the schema accept it, the
    # application checker does not. The copy is kept (refusing it would leave a damaged project without a copy).
    with session.store.transaction() as tx:
        tx.execute("UPDATE source_revision SET original_sha256 = ?", ("0" * 64,))
    record = take(session)
    assert record.verification is Verification.STORAGE
    assert record.application_check is ApplicationCheck.FAILED and record.application_findings >= 1


def test_application_check_can_be_skipped_and_is_then_not_claimed(session: Session) -> None:
    record = take(session, application_check=False)
    assert (record.verification, record.application_check) == (Verification.STORAGE, ApplicationCheck.NOT_RUN)


# --- publication failures and cleanup -------------------------------------------------------------------------------


@pytest.mark.parametrize("point", ["fsync", "rename", "interrupt", "digest"])
def test_failures_before_publication_leave_nothing_behind(
    session: Session, monkeypatch: pytest.MonkeyPatch, point: str
) -> None:
    def boom(*args: Any, **kwargs: Any) -> Any:
        if point == "interrupt":
            raise KeyboardInterrupt
        raise StorageError(ErrorCode.IO_FAILURE, detail={"reason": "injected"})

    target = {"fsync": "_fsync", "rename": "rename_no_replace", "interrupt": "rename_no_replace", "digest": "_digest"}
    monkeypatch.setattr(backup, target[point], boom)
    with pytest.raises((StorageError, KeyboardInterrupt)):
        take(session)
    assert names(backup_folder_for(session.path)) == []


def test_name_collision_never_replaces_the_existing_file(session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    real = rename_no_replace

    def collide(source: Path, target: Path) -> None:
        target.write_bytes(b"archivo previo")
        real(source, target)

    monkeypatch.setattr(backup, "rename_no_replace", collide)
    refused(lambda: take(session), ErrorCode.ALREADY_EXISTS, "backup_name_collision")
    monkeypatch.undo()
    files = [p for p in backup_folder_for(session.path).iterdir()]
    assert len(files) == 1 and files[0].read_bytes() == b"archivo previo"


def test_a_manifest_that_cannot_be_written_leaves_an_unrecorded_backup(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_fsync = os.fsync
    calls = {"n": 0}

    def failing_fsync(fd: int) -> None:
        calls["n"] += 1
        if calls["n"] == 2:  # the backup file's flush succeeds, the manifest's does not
            raise OSError("injected")
        real_fsync(fd)

    monkeypatch.setattr(os, "fsync", failing_fsync)
    refused(lambda: take(session), ErrorCode.IO_FAILURE, "backup_not_recorded")
    monkeypatch.undo()
    inventory = inspect_backups(session.path, lock=session.lock)
    assert [(e.status, e.record) for e in inventory.backups] == [("unrecorded", None)]
    assert inventory.temporary_files == ()  # the manifest's own temporary file was removed


def test_a_temporary_file_that_cannot_be_removed_is_reported(session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(backup, "_digest", lambda path: (_ for _ in ()).throw(StorageError(ErrorCode.IO_FAILURE)))
    real_remove = os.remove

    def stuck(path: Any) -> None:
        if str(path).endswith(".partial"):
            raise PermissionError(13, "in use", str(path))
        real_remove(path)

    monkeypatch.setattr(os, "remove", stuck)
    error = refused(lambda: take(session), ErrorCode.IO_FAILURE)
    monkeypatch.undo()
    assert error.detail["orphan_left"] is True
    inventory = inspect_backups(session.path, lock=session.lock)
    assert len(inventory.temporary_files) == 1 and inventory.backups == ()


def test_cleanup_never_removes_a_file_it_does_not_own(tmp_path: Path) -> None:
    mine = tmp_path / "x.partial"
    mine.write_bytes(b"1")
    owned = identity_of(os.lstat(mine))
    mine.unlink()
    mine.write_bytes(b"de otro")  # a different file object now has that name
    assert backup._remove_owned_file(mine, owned) is True
    assert mine.read_bytes() == b"de otro"


def test_preexisting_orphans_and_unknown_files_are_reported_never_deleted(session: Session) -> None:
    folder = backup_folder_for(session.path)
    folder.mkdir()
    orphan = folder / ".20260101T000000000Z-0123456789abcdef.partial"
    orphan.write_bytes(b"restos de una copia interrumpida")
    journal = folder / ".20260101T000000000Z-0123456789abcdef.partial-journal"
    journal.write_bytes(b"diario")
    unknown = folder / f"{SECRET_NAME}.txt"
    unknown.write_bytes(b"nota personal")
    (folder / "subcarpeta").mkdir()
    record = take(session)
    inventory = inspect_backups(session.path, lock=session.lock)
    assert inventory.temporary_files == (orphan.name, journal.name)
    assert inventory.temporary_bytes == orphan.stat().st_size + journal.stat().st_size
    assert (inventory.unknown_entries, inventory.unknown_bytes) == (2, len(b"nota personal"))
    assert [e.file_name for e in inventory.backups] == [record.file_name]
    assert SECRET_NAME not in repr(inventory)  # unknown files are counted, never named
    assert orphan.exists() and journal.exists() and unknown.exists()


# --- inspection of modified or missing artifacts ------------------------------------------------------------------


def test_inspection_detects_truncated_modified_and_missing_backups(session: Session) -> None:
    first = take(session)
    second = take(session)
    folder = backup_folder_for(session.path)
    with open(folder / first.file_name, "r+b") as handle:
        handle.truncate(first.size - 1024)
    data = bytearray((folder / second.file_name).read_bytes())
    data[-1] ^= 0xFF  # same size, different bytes
    (folder / second.file_name).write_bytes(bytes(data))
    quick = {e.file_name: e.status for e in inspect_backups(session.path, lock=session.lock).backups}
    assert quick == {first.file_name: "modified", second.file_name: "recorded"}  # size only
    full = {
        e.file_name: e.status for e in inspect_backups(session.path, lock=session.lock, verify_digests=True).backups
    }
    assert full == {first.file_name: "modified", second.file_name: "modified"}
    assert find_current_backup(session.store, lock=session.lock) is None
    (folder / first.file_name).unlink()
    inventory = inspect_backups(session.path, lock=session.lock)
    assert inventory.missing_artifacts == (f"{first.file_name}.json",)


def test_a_damaged_manifest_makes_the_backup_unrecorded(session: Session) -> None:
    record = take(session)
    manifest = backup_folder_for(session.path) / f"{record.file_name}.json"
    manifest.write_bytes(manifest.read_bytes().replace(b'"application"', b'"aplicacion"'))
    inventory = inspect_backups(session.path, lock=session.lock)
    assert [e.status for e in inventory.backups] == ["unrecorded"] and inventory.invalid_manifests == 1


def test_inspection_without_a_folder_and_with_a_wrong_lock(session: Session, tmp_path: Path) -> None:
    assert inspect_backups(session.path, lock=session.lock).folder_exists is False
    with acquire_project_lock(tmp_path / "otro.aspicio", retry_seconds=0) as other:
        refused(lambda: inspect_backups(session.path, lock=other), ErrorCode.LOCK_REQUIRED, "wrong_project")


# --- resources and privacy ------------------------------------------------------------------------------------------


def test_repeated_backups_leak_no_handles_or_connections(session: Session) -> None:
    take(session)
    before = handle_count()
    for _ in range(5):
        take(session)
    assert handle_count() <= before
    assert session.lock.open_stores == 1


def test_errors_hold_no_paths_names_or_content(session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    errors: list[AppError] = []
    attempts: list[Callable[[], object]] = []
    real = connection.run_online_backup

    def commit_meanwhile(source: ProjectStore, target: ProjectStore, *, timeout_seconds: float) -> None:
        real(source, target, timeout_seconds=timeout_seconds)
        raw(session.path, "UPDATE project_info SET description = 'x'")

    def run_with(replacement: Callable[..., None]) -> Callable[[], object]:
        def attempt() -> object:
            monkeypatch.setattr(backup, "run_online_backup", replacement)
            try:
                return take(session)
            finally:
                monkeypatch.setattr(backup, "run_online_backup", real)

        return attempt

    attempts.append(run_with(commit_meanwhile))
    attempts.append(run_with(tampering_backup(lambda t: raw(t, f'CREATE TABLE "{SECRET_CODE}" (x)'))))
    with session.store.transaction():
        try:
            take(session)
        except AppError as exc:
            errors.append(exc)
    for attempt in attempts:
        try:
            attempt()
        except AppError as exc:
            errors.append(exc)
    assert len(errors) == 3
    for error in errors:
        assert error.__cause__ is None
        rendered = f"{error} {error!r} {dict(error.detail)!r}"
        for secret in (SECRET_CODE, SECRET_NAME, "Relato", str(session.path.parent), session.path.name):
            assert secret not in rendered


def test_backup_never_issues_migration_evidence(session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    from aspicioqda.storage import migrations

    def forbidden(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("Step 4.2a must not issue migration evidence")

    monkeypatch.setattr(migrations, "_issue_verified_backup", forbidden)
    record = take(session, BackupPurpose.MIGRATION)
    assert not hasattr(record, "authorize") and record.purpose is BackupPurpose.MIGRATION
    assert migrations.PRODUCTION_MIGRATIONS.latest == schema.CURRENT_SCHEMA_VERSION


def test_backup_store_cannot_be_used_from_application_layer_by_accident() -> None:
    # The private helpers live in storage.connection, which the application layer may not import (import-linter),
    # and tools/check.py confines them to storage/backup.py.
    assert {"create_backup_target", "run_online_backup", "open_backup_for_verification"} <= set(dir(connection))
    assert not {"create_backup_target", "run_online_backup", "open_backup_for_verification"} & set(backup.__all__)
    assert isinstance(InternalError, type)


def test_a_destination_that_cannot_be_configured_leaves_nothing(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    def failing(*args: object, **kwargs: object) -> None:
        raise InternalError(ErrorCode.POLICY_NOT_APPLIED, detail={"setting": "synchronous"})

    monkeypatch.setattr(connection, "configure_connection", failing)
    refused(lambda: take(session), ErrorCode.POLICY_NOT_APPLIED)
    monkeypatch.undo()
    assert names(backup_folder_for(session.path)) == []
