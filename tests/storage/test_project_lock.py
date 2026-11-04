"""The locked project lifecycle: creation, opening and migration under ``ProjectLock`` (Stage 4, Step 4.1b).

In-process tests. Second-instance tests with child processes are in ``test_locking.py``. Every file lives under
pytest's ``tmp_path``; projects are synthetic.
"""

import ctypes
import gc
import os
import shutil
import sqlite3
import sys
import threading
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any, Final

import pytest

from aspicioqda.domain.errors import AppError, ErrorCode, IntegrityError, InternalError, StorageError
from aspicioqda.domain.ids import AuthorId, ProjectId
from aspicioqda.domain.records import Author, ProjectInfo, Timestamp
from aspicioqda.storage import connection as connection_module
from aspicioqda.storage import migrations, project_file, schema
from aspicioqda.storage.connection import PROJECT_POLICY, open_existing
from aspicioqda.storage.fsops import FileIdentity
from aspicioqda.storage.header import companion_path, find_sidecars, read_header
from aspicioqda.storage.locking import (
    ProjectLock,
    acquire_project_lock,
    held_in_this_process,
    host_id_for,
    lock_path_for,
)
from aspicioqda.storage.migrations import Migration, MigrationRegistry, migrate_project
from aspicioqda.storage.project_file import create_project, open_project

if sys.platform != "win32":  # pragma: no cover
    pytest.skip("the project lock is implemented for Windows", allow_module_level=True)

A: Final = AuthorId("0b4f6c1e-2d3a-4b5c-8d9e-0f1a2b3c4d5e")
P: Final = ProjectId("6b0f2c7e-8d9a-4b12-a354-6f708192a3b4")
T: Final = Timestamp("2026-11-04T09:15:00.250Z")
SECRET_FOLDER: Final = "Caso reservado Hospital San Juan"
SECRET_NAME: Final = "Entrevistas confidenciales Participante 7"


def make() -> tuple[ProjectInfo, Author]:
    return ProjectInfo(P, SECRET_NAME, "", T, A, T, A), Author(A, "Investigadora")


@pytest.fixture(autouse=True)
def no_leaked_locks() -> Any:
    assert held_in_this_process() == 0
    yield
    assert held_in_this_process() == 0, "a test left a project lock held"


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    work = tmp_path / SECRET_FOLDER
    work.mkdir()
    return work


@pytest.fixture
def project(folder: Path) -> Path:
    """A closed schema-v1 project; its lock is released again."""
    path = folder / "proyecto.aspicio"
    with acquire_project_lock(path, retry_seconds=0) as lock:
        create_project(path, *make(), lock=lock).close()
    return path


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


def files(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir())


# --- creation under the target lock ---------------------------------------------------------------------------------


def test_creation_holds_the_target_lock_throughout(folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = folder / "nuevo.aspicio"
    seen: list[tuple[bool, int]] = []
    real_initialize = project_file._initialize
    real_rename = project_file._rename_no_replace

    def observe_initialize(tx: Any, info: ProjectInfo, author: Author) -> None:
        seen.append((lock.held and lock.still_bound(), held_in_this_process()))
        real_initialize(tx, info, author)

    def observe_rename(source: Path, destination: Path) -> None:
        seen.append((lock.held and lock.still_bound(), held_in_this_process()))
        real_rename(source, destination)

    monkeypatch.setattr(project_file, "_initialize", observe_initialize)
    monkeypatch.setattr(project_file, "_rename_no_replace", observe_rename)
    with acquire_project_lock(target, retry_seconds=0) as lock:
        store = create_project(target, *make(), lock=lock)
        assert seen == [(True, 1), (True, 1)]  # one lock only: the temporary file never gets its own
        assert store.lock is lock and store.path == target and lock.open_stores == 1
        assert store.identity == FileIdentity(os.stat(target).st_dev, os.stat(target).st_ino)
        assert len(store.token) == 32 and int(store.token, 16) >= 0
        store.close()
    assert files(folder) == ["nuevo.aspicio", "nuevo.aspicio.lock"]


def test_creation_without_the_right_lock_creates_nothing(folder: Path) -> None:
    target = folder / "nuevo.aspicio"
    refused(lambda: create_project(target, *make(), lock=None), ErrorCode.LOCK_REQUIRED, "missing")  # type: ignore[arg-type]
    with acquire_project_lock(folder / "otro.aspicio", retry_seconds=0) as other:
        refused(lambda: create_project(target, *make(), lock=other), ErrorCode.LOCK_REQUIRED, "wrong_project")
    released = acquire_project_lock(target, retry_seconds=0)
    released.release()
    refused(lambda: create_project(target, *make(), lock=released), ErrorCode.LOCK_REQUIRED, "released")
    assert files(folder) == ["nuevo.aspicio.lock", "otro.aspicio.lock"]  # locks only; no project, no temporary file


def test_creation_never_overwrites_under_the_lock(project: Path) -> None:
    before = project.read_bytes()
    with acquire_project_lock(project, retry_seconds=0) as lock:
        refused(lambda: create_project(project, *make(), lock=lock), ErrorCode.ALREADY_EXISTS)
        assert lock.held and lock.open_stores == 0
    assert project.read_bytes() == before


@pytest.mark.parametrize("failure", ["initialize", "verify", "interrupt"])
def test_failed_creation_keeps_the_caller_owning_the_lock(
    folder: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    def boom(*args: object) -> None:
        if failure == "interrupt":
            raise KeyboardInterrupt
        raise IntegrityError(ErrorCode.SCHEMA_MISMATCH, detail={"reason": "injected"})

    monkeypatch.setattr(project_file, "_initialize" if failure != "verify" else "_verify_new_file", boom)
    target = folder / "nuevo.aspicio"
    with acquire_project_lock(target, retry_seconds=0) as lock:
        with pytest.raises((IntegrityError, KeyboardInterrupt)):
            create_project(target, *make(), lock=lock)
        assert lock.held and lock.still_bound() and lock.open_stores == 0
    assert files(folder) == ["nuevo.aspicio.lock"]  # no project, no temporary file, no journal


def test_failed_reopening_keeps_the_complete_project_and_the_lock(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = folder / "nuevo.aspicio"
    real_open_existing = open_existing

    def failing_open(*args: Any, **kwargs: Any) -> Any:
        raise StorageError(ErrorCode.IO_FAILURE, detail={"reason": "injected"})

    monkeypatch.setattr(project_file, "open_existing", failing_open)
    with acquire_project_lock(target, retry_seconds=0) as lock:
        refused(lambda: create_project(target, *make(), lock=lock), ErrorCode.IO_FAILURE)
        assert lock.held and lock.open_stores == 0
        monkeypatch.setattr(project_file, "open_existing", real_open_existing)
        open_project(target, lock=lock).close()  # complete, valid and never deleted
    assert files(folder) == ["nuevo.aspicio", "nuevo.aspicio.lock"]


# --- opening under a valid lock ---------------------------------------------------------------------------------------


def test_opening_binds_the_store_to_its_lock(project: Path) -> None:
    with acquire_project_lock(project, retry_seconds=0) as lock:
        store = open_project(project, lock=lock)
        assert store.lock is lock and store.path == project and lock.open_stores == 1
        refused(lock.release, ErrorCode.LOCK_IN_USE)  # the store must be closed first
        assert lock.held
        with store.read() as read:
            assert read.query("SELECT count(*) FROM project_info") == [(1,)]
        store.close()
        assert lock.open_stores == 0
        lock.release()
    assert not lock.held


def test_leaving_the_lock_block_closes_the_store_then_releases(project: Path) -> None:
    with acquire_project_lock(project, retry_seconds=0) as lock:
        store = open_project(project, lock=lock)
    assert not store.is_usable and not lock.held


def test_an_error_in_the_lock_block_is_never_replaced(project: Path) -> None:
    with pytest.raises(RuntimeError, match="original"), acquire_project_lock(project, retry_seconds=0) as lock:
        store = open_project(project, lock=lock)
        raise RuntimeError("original")
    assert not store.is_usable and not lock.held


def test_a_store_in_a_transaction_keeps_its_lock_when_the_block_fails(project: Path) -> None:
    lock = acquire_project_lock(project, retry_seconds=0)
    store = open_project(project, lock=lock)
    transaction = store.transaction()
    transaction.__enter__()
    with pytest.raises(RuntimeError, match="original"):
        lock.__exit__(RuntimeError, RuntimeError("original"), None)  # as if the session's block had failed
        raise RuntimeError("original")
    assert lock.held and store.is_usable  # never released under a live store
    transaction.__exit__(None, None, None)
    store.close()
    lock.release()


def test_opening_without_the_right_lock_is_refused(project: Path, folder: Path) -> None:
    before = project.read_bytes()
    refused(lambda: open_project(project, lock=None), ErrorCode.LOCK_REQUIRED, "missing")  # type: ignore[arg-type]
    refused(lambda: open_existing(project, lock="x", max_user_version=1), ErrorCode.LOCK_REQUIRED, "missing")  # type: ignore[arg-type]
    with acquire_project_lock(folder / "otro.aspicio", retry_seconds=0) as other:
        refused(lambda: open_project(project, lock=other), ErrorCode.LOCK_REQUIRED, "wrong_project")
    released = acquire_project_lock(project, retry_seconds=0)
    released.release()
    refused(lambda: open_project(project, lock=released), ErrorCode.LOCK_REQUIRED, "released")
    assert project.read_bytes() == before


def test_lock_is_checked_before_companion_files(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    real_find = find_sidecars

    def spy(path: Path) -> Any:
        calls.append("sidecars")
        return real_find(path)

    monkeypatch.setattr(connection_module, "find_sidecars", spy)
    companion_path(project, "-journal").write_bytes(b"")
    released = acquire_project_lock(project, retry_seconds=0)
    released.release()
    refused(lambda: open_project(project, lock=released), ErrorCode.LOCK_REQUIRED, "released")
    assert calls == []  # refused before any companion file was looked at
    with acquire_project_lock(project, retry_seconds=0) as lock:
        refused(lambda: open_project(project, lock=lock), ErrorCode.RECOVERY_REQUIRED, "rollback_journal_present")
        assert calls == ["sidecars"] and lock.held and lock.open_stores == 0


def _hot_journal_copy(path: Path) -> Path:
    """A v1 project plus the rollback journal of a transaction left open (what a crash leaves)."""
    conn = sqlite3.connect(path, autocommit=True)
    try:
        conn.execute("PRAGMA cache_size = 2")
        conn.execute("BEGIN IMMEDIATE")
        for i in range(200):
            conn.execute("INSERT INTO author VALUES (?, ?)", (f"0b4f6c1e-2d3a-4b5c-8d9e-{i:012x}", "x" * 2000))
        target = path.with_name("recuperar.aspicio")
        shutil.copyfile(path, target)
        shutil.copyfile(companion_path(path, "-journal"), companion_path(target, "-journal"))
        conn.execute("ROLLBACK")
    finally:
        conn.close()
    return target


def test_a_crash_journal_with_no_live_session_is_recovery_required(project: Path) -> None:
    crashed = _hot_journal_copy(project)
    journal = companion_path(crashed, "-journal")
    before = (crashed.read_bytes(), journal.read_bytes())
    with acquire_project_lock(crashed, retry_seconds=0) as lock:  # no other session owns it
        refused(lambda: open_project(crashed, lock=lock), ErrorCode.RECOVERY_REQUIRED, "rollback_journal_present")
        assert lock.held and lock.open_stores == 0
    assert (crashed.read_bytes(), journal.read_bytes()) == before  # never recovered, never touched


def test_a_second_session_in_this_process_is_refused_even_with_a_journal_open(project: Path) -> None:
    with acquire_project_lock(project, retry_seconds=0) as lock:
        store = open_project(project, lock=lock)
        with store.transaction() as tx:
            tx.execute("UPDATE project_info SET description = ?", ("en curso",))
            assert companion_path(project, "-journal").exists()
            refused(lambda: acquire_project_lock(project, retry_seconds=0), ErrorCode.PROJECT_LOCKED, "this_process")
        store.close()


def test_refused_opening_closes_its_connection_and_keeps_the_lock(project: Path) -> None:
    conn = sqlite3.connect(project, autocommit=True)
    conn.execute("CREATE TABLE extra (x TEXT)")
    conn.close()
    with acquire_project_lock(project, retry_seconds=0) as lock:
        refused(lambda: open_project(project, lock=lock), ErrorCode.SCHEMA_MISMATCH)
        assert lock.held and lock.open_stores == 0
        lock.release()  # nothing is left open: the release is allowed


def test_opening_writes_nothing_to_an_existing_project(project: Path) -> None:
    with acquire_project_lock(project, retry_seconds=0) as lock:
        before = (project.read_bytes(), project.stat().st_mtime_ns, lock.lock_path.read_bytes())
        store = open_project(project, lock=lock)
        with store.read() as read:
            read.query("SELECT * FROM project_info")
        store.close()
        assert (project.read_bytes(), project.stat().st_mtime_ns, lock.lock_path.read_bytes()) == before
    assert files(project.parent) == ["proyecto.aspicio", "proyecto.aspicio.lock"]


# --- the store never works without its lock ------------------------------------------------------------------------


def test_a_changed_project_file_identity_stops_writes(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with acquire_project_lock(project, retry_seconds=0) as lock:
        store = open_project(project, lock=lock)
        real_lstat = os.lstat

        def other_file(path: Any) -> os.stat_result:
            info = real_lstat(path)
            if Path(path) == project:
                return os.stat_result((info.st_mode, info.st_ino + 1, *tuple(info)[2:]))
            return info

        monkeypatch.setattr(os, "lstat", other_file)
        refused(store.transaction, ErrorCode.LOCK_LOST, "project_file_changed")
        monkeypatch.undo()
        assert not store.is_usable and lock.open_stores == 0  # closed, never kept working
    assert not lock.held


def test_a_changed_lock_file_stops_writes(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with acquire_project_lock(project, retry_seconds=0) as lock:
        store = open_project(project, lock=lock)
        with store.read() as read:  # reads only need a held lock
            read.query("SELECT 1")
        monkeypatch.setattr(ProjectLock, "still_bound", lambda self: False)
        refused(store.transaction, ErrorCode.LOCK_LOST, "lock_file_changed")
        monkeypatch.undo()
        assert not store.is_usable


def test_a_lock_that_is_no_longer_held_stops_reads_and_writes(project: Path) -> None:
    lock = acquire_project_lock(project, retry_seconds=0)
    store = open_project(project, lock=lock)
    lock._held = False  # simulate a lock lost behind the store's back (release itself refuses while it is open)
    refused(store.read, ErrorCode.LOCK_LOST, "lock_released")
    assert not store.is_usable
    lock._held = True
    lock.release()


def test_the_open_project_file_cannot_be_replaced_or_removed(project: Path, folder: Path) -> None:
    other = folder / "reemplazo.aspicio"
    other.write_bytes(b"")
    with acquire_project_lock(project, retry_seconds=0) as lock:
        store = open_project(project, lock=lock)
        with pytest.raises(PermissionError):
            os.replace(other, project)
        with pytest.raises(PermissionError):
            os.remove(project)
        with store.transaction() as tx:
            tx.execute("UPDATE project_info SET description = ?", ("sigue",))
        store.close()


def test_a_hard_link_made_after_locking_is_refused_at_opening(project: Path, tmp_path: Path) -> None:
    with acquire_project_lock(project, retry_seconds=0) as lock:
        os.link(project, tmp_path / "segundo-nombre.aspicio")
        refused(lambda: open_project(project, lock=lock), ErrorCode.UNSUPPORTED_LOCATION, "hard_linked_project")
        assert lock.open_stores == 0


# --- threads and handles ------------------------------------------------------------------------------------------


def test_the_lock_and_store_belong_to_the_opening_thread(project: Path) -> None:
    with acquire_project_lock(project, retry_seconds=0) as lock:
        errors: list[AppError] = []

        def elsewhere() -> None:
            try:
                open_project(project, lock=lock)
            except AppError as exc:
                errors.append(exc)

        thread = threading.Thread(target=elsewhere)
        thread.start()
        thread.join(timeout=30)
        assert [e.code for e in errors] == [ErrorCode.WRONG_THREAD]
        assert lock.open_stores == 0


def test_repeated_sessions_leak_no_handles(project: Path) -> None:
    with acquire_project_lock(project, retry_seconds=0) as lock:
        open_project(project, lock=lock).close()
    before = handle_count()
    for _ in range(20):
        with acquire_project_lock(project, retry_seconds=0) as lock:
            store = open_project(project, lock=lock)
            with store.read() as read:
                read.query("SELECT 1")
            store.close()
    assert handle_count() <= before


def test_refused_openings_leak_no_handles(project: Path) -> None:
    companion_path(project, "-journal").write_bytes(b"")
    with acquire_project_lock(project, retry_seconds=0) as lock:
        before = handle_count()
        for _ in range(20):
            refused(lambda: open_project(project, lock=lock), ErrorCode.RECOVERY_REQUIRED)
        assert handle_count() <= before


# --- migration under the lock ---------------------------------------------------------------------------------------

TEST_V2: Final = MigrationRegistry(
    (Migration(1, 2, "test_add_note", ("CREATE TABLE note (id TEXT PRIMARY KEY NOT NULL) STRICT",)),)
)


def _evidence(path: Path) -> migrations.VerifiedBackup:
    header = read_header(path)
    return migrations._issue_verified_backup(P, header.user_version, header.change_counter, "a" * 64)


def test_migration_requires_the_matching_lock(project: Path, folder: Path) -> None:
    before = project.read_bytes()
    refused(lambda: migrate_project(project, None, lock=None), ErrorCode.LOCK_REQUIRED, "missing")  # type: ignore[arg-type]
    with acquire_project_lock(folder / "otro.aspicio", retry_seconds=0) as other:
        refused(
            lambda: migrations._migrate(project, TEST_V2, _evidence(project), lock=other, policy=PROJECT_POLICY),
            ErrorCode.LOCK_REQUIRED,
            "wrong_project",
        )
    released = acquire_project_lock(project, retry_seconds=0)
    released.release()
    refused(
        lambda: migrations._open_for_migration(project, TEST_V2, lock=released, policy=PROJECT_POLICY),
        ErrorCode.LOCK_REQUIRED,
        "released",
    )
    assert project.read_bytes() == before


def test_migration_runs_under_the_lock_and_returns_it_unused(project: Path) -> None:
    with acquire_project_lock(project, retry_seconds=0) as lock:
        assert migrate_project(project, None, lock=lock) == migrations.MigrationResult(1, 1, ())
        result = migrations._migrate(project, TEST_V2, _evidence(project), lock=lock, policy=PROJECT_POLICY)
        assert result.to_version == 2
        assert lock.held and lock.open_stores == 0  # the migration store was closed; the caller keeps the lock


def test_failed_migration_keeps_the_lock_and_closes_its_store(project: Path) -> None:
    broken = MigrationRegistry((Migration(1, 2, "test_broken", ("CREATE TABLE roto (",)),))
    with acquire_project_lock(project, retry_seconds=0) as lock:
        with pytest.raises(InternalError):
            migrations._migrate(project, broken, _evidence(project), lock=lock, policy=PROJECT_POLICY)
        assert lock.held and lock.open_stores == 0
        assert schema.CURRENT_SCHEMA_VERSION == 1 and migrations.PRODUCTION_MIGRATIONS.latest == 1


def test_ordinary_opening_still_never_migrates(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(schema, "CURRENT_SCHEMA_VERSION", 2)
    before = project.read_bytes()
    with acquire_project_lock(project, retry_seconds=0) as lock:
        refused(lambda: open_project(project, lock=lock), ErrorCode.MIGRATION_REQUIRED)
    assert project.read_bytes() == before


# --- stale, foreign and ambiguous lock records stop the whole lifecycle -------------------------------------------


def test_stale_same_host_record_is_reused_and_reported(project: Path) -> None:
    first = acquire_project_lock(project, retry_seconds=0)
    first.release()
    with acquire_project_lock(project, retry_seconds=0) as lock:
        assert lock.previous_holder == first.metadata  # for a future audit event; no content in it
        open_project(project, lock=lock).close()


def test_foreign_tampered_and_empty_records_block_opening(project: Path) -> None:
    lock_file = lock_path_for(project)
    with acquire_project_lock(project, retry_seconds=0) as lock:
        record = lock_file.read_bytes()
    valid_foreign = replace(lock.metadata, host_id=host_id_for("OTRO-EQUIPO")).encode()
    lock_file.write_bytes(valid_foreign)
    refused(lambda: acquire_project_lock(project, retry_seconds=0), ErrorCode.LOCK_HELD_OTHER_HOST)
    assert lock_file.read_bytes() == valid_foreign
    foreign = record.replace(lock.metadata.host_id.encode(), b"f" * 32)  # host changed: checksum no longer matches
    lock_file.write_bytes(foreign)
    refused(lambda: acquire_project_lock(project, retry_seconds=0), ErrorCode.LOCK_UNAVAILABLE, "metadata_ambiguous")
    lock_file.write_bytes(b"")
    refused(lambda: acquire_project_lock(project, retry_seconds=0), ErrorCode.LOCK_UNAVAILABLE, "metadata_ambiguous")
    assert lock_file.read_bytes() == b""  # never taken over, never deleted


# --- content-free errors --------------------------------------------------------------------------------------------


def test_lock_errors_hold_no_paths_or_names(project: Path, folder: Path) -> None:
    errors: list[AppError] = []
    with acquire_project_lock(folder / "otro.aspicio", retry_seconds=0) as other:
        errors.append(refused(lambda: open_project(project, lock=other), ErrorCode.LOCK_REQUIRED))
    with acquire_project_lock(project, retry_seconds=0) as lock:
        store = open_project(project, lock=lock)
        errors.append(refused(lock.release, ErrorCode.LOCK_IN_USE))
        store.close()
        errors.append(refused(lambda: acquire_project_lock(project, retry_seconds=0), ErrorCode.PROJECT_LOCKED))
    for error in errors:
        rendered = f"{error} {error!r} {dict(error.detail)!r}".casefold()
        for secret in (SECRET_FOLDER, SECRET_NAME, str(folder), "proyecto"):
            assert secret.casefold() not in rendered
