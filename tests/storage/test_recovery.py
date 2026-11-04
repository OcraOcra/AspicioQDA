"""Controlled hot-journal recovery (ADR-004 A5b crash-recovery amendment; Stage 4.3).

Disposable synthetic projects under pytest's ``tmp_path`` only. A "crash" is reproduced deterministically: a plain
connection leaves a transaction open with a tiny page cache (so pages spill and the journal is hot), and the file and
its journal are copied while it is open. No process is killed.
"""

import hashlib
import json
import os
import shutil
import sqlite3
import threading
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Final

import pytest

from aspicioqda.domain.errors import AppError, ErrorCode, StorageError
from aspicioqda.domain.ids import new_id
from aspicioqda.storage import connection, fsops, recovery, schema
from aspicioqda.storage.connection import probe_hot_journal
from aspicioqda.storage.fsops import (
    SQLITE_LOCK_REGION,
    SQLITE_PENDING_BYTE,
    SQLITE_SHARED_SIZE,
    release_sqlite_lock_bytes,
    try_hold_sqlite_lock_bytes,
)
from aspicioqda.storage.integrity import ViolationCode, check_full, check_full_v1
from aspicioqda.storage.locking import ProjectLock
from aspicioqda.storage.migrations import Migration, MigrationRegistry
from aspicioqda.storage.project_file import open_project
from aspicioqda.storage.recovery import (
    JournalState,
    RecoveryStatus,
    approve_recovery,
    inspect_journal,
    recover_project,
)

type LockFor = Callable[[Path], ProjectLock]
type ProjectFactory = Callable[..., Path]

SECRET_NAME: Final = "Entrevistas confidenciales Participante 7"
SECRET_AUTHOR: Final = "Investigadora Secreta Rojas"
V2: Final = Migration(1, 2, "test_add_memo", ("CREATE TABLE memo (id TEXT PRIMARY KEY NOT NULL) STRICT",))


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def journal_of(path: Path) -> Path:
    return Path(f"{path}-journal")


def pair(path: Path) -> tuple[str, str | None]:
    journal = journal_of(path)
    return sha(path), sha(journal) if journal.exists() else None


def raw(path: Path, *statements: str) -> None:
    conn = sqlite3.connect(path, autocommit=True)
    try:
        for statement in statements:
            conn.execute(statement)
    finally:
        conn.close()


def crash_copy(source: Path, target: Path, *statements: str, rows: int = 200) -> Path:
    """``target`` (+ journal) = what a crash in the middle of a transaction on ``source`` leaves behind."""
    conn = sqlite3.connect(source, autocommit=True)
    try:
        conn.execute("PRAGMA cache_size = 2")
        conn.execute("BEGIN IMMEDIATE")
        for statement in statements:
            conn.execute(statement)
        for i in range(rows):
            conn.execute("INSERT INTO author VALUES (?, ?)", (f"0b4f6c1e-2d3a-4b5c-8d9e-{i:012x}", "x" * 2000))
        assert journal_of(source).exists(), "the fixture needs a spilled rollback journal"
        shutil.copyfile(source, target)
        shutil.copyfile(journal_of(source), journal_of(target))
        conn.execute("ROLLBACK")
    finally:
        conn.close()
    return target


@pytest.fixture
def original(created_project: ProjectFactory) -> Path:
    return created_project(name="original.aspicio")


@pytest.fixture
def hot(original: Path) -> Path:
    return crash_copy(original, original.with_name("recuperar.aspicio"))


def approved(path: Path, lock: ProjectLock) -> recovery.RecoveryAuthorization:
    inspection = inspect_journal(path, lock=lock)
    assert inspection.state is JournalState.HOT, inspection
    return approve_recovery(inspection, lock=lock)


def refused(action: Callable[[], object], code: ErrorCode, reason: str | None = None) -> AppError:
    with pytest.raises(AppError) as caught:
        action()
    assert caught.value.code is code, str(caught.value)
    if reason is not None:
        assert caught.value.detail.get("reason") == reason, str(caught.value)
    assert caught.value.__cause__ is None
    return caught.value


# --- SQLite and Windows lock behaviour pinned against the shipped SQLite (R5) ----------------------------------


def test_lock_byte_constants_match_the_shipped_sqlite_on_windows() -> None:
    assert sqlite3.sqlite_version == "3.50.4"  # the version these positions were verified against
    assert (SQLITE_PENDING_BYTE, SQLITE_SHARED_SIZE, SQLITE_LOCK_REGION) == (0x4000_0000, 510, 512)


@pytest.mark.parametrize("mode", ["shared", "reserved", "exclusive"])
def test_any_sqlite_lock_makes_the_lock_bytes_unavailable(original: Path, mode: str) -> None:
    conn = sqlite3.connect(original, autocommit=True)
    try:
        if mode == "shared":
            conn.execute("BEGIN")
            conn.execute("SELECT count(*) FROM author").fetchall()  # holds SHARED until the transaction ends
        else:
            conn.execute("BEGIN IMMEDIATE" if mode == "reserved" else "BEGIN EXCLUSIVE")
        fd = os.open(original, os.O_RDONLY | os.O_BINARY)
        try:
            assert try_hold_sqlite_lock_bytes(fd) is False
        finally:
            os.close(fd)
    finally:
        conn.execute("ROLLBACK")
        conn.close()


def test_held_lock_bytes_block_every_sqlite_connection_until_released(hot: Path) -> None:
    before = pair(hot)
    fd = os.open(hot, os.O_RDONLY | os.O_BINARY)
    try:
        assert try_hold_sqlite_lock_bytes(fd) is True
        outcome: list[str] = []

        def other_program() -> None:
            conn = sqlite3.connect(hot, autocommit=True, timeout=0.2)
            try:
                conn.execute("SELECT count(*) FROM author").fetchall()
                outcome.append("read")
            except sqlite3.Error as exc:
                outcome.append(exc.sqlite_errorname)
            finally:
                conn.close()

        thread = threading.Thread(target=other_program)
        thread.start()
        thread.join(timeout=30)
        assert outcome == ["SQLITE_BUSY"] and pair(hot) == before  # no reader, no rollback while held
        assert probe_hot_journal(hot)[0] == "inconclusive"  # a probe meanwhile is busy, never "hot"
        release_sqlite_lock_bytes(fd)
        assert try_hold_sqlite_lock_bytes(fd) is True  # the region is ours again: release and re-hold work
        release_sqlite_lock_bytes(fd)
    finally:
        os.close(fd)
    assert pair(hot) == before


# --- the read-only probe -------------------------------------------------------------------------------------------


def test_a_hot_journal_is_reported_by_sqlite_as_776_and_nothing_changes(hot: Path) -> None:
    before = pair(hot)
    assert probe_hot_journal(hot) == ("hot", "SQLITE_READONLY_ROLLBACK")
    assert pair(hot) == before


@pytest.mark.parametrize("content", [b"", b"\x00" * 4096], ids=["zero-length", "zeroed"])
def test_inert_journals_are_not_hot_and_stay_untouched(
    original: Path, lock_for: LockFor, content: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    journal_of(original).write_bytes(content)
    before = pair(original)
    assert probe_hot_journal(original)[0] == "not_hot"
    inspection = inspect_journal(original, lock=lock_for(original))
    assert (inspection.state, inspection.reason) == (JournalState.INERT_JOURNAL, "sqlite_reports_not_hot")
    refused(lambda: approve_recovery(inspection, lock=lock_for(original)), ErrorCode.RECOVERY_REFUSED, "not_hot")
    assert pair(original) == before  # never deleted, renamed or changed
    refused(lambda: open_project(original, lock=lock_for(original)), ErrorCode.RECOVERY_REQUIRED)


def test_a_live_writer_holding_reserved_is_external_activity(original: Path, lock_for: LockFor) -> None:
    writer = sqlite3.connect(original, autocommit=True)
    try:
        writer.execute("BEGIN IMMEDIATE")
        writer.execute("UPDATE project_info SET description = 'x'")  # journal exists, RESERVED held, no spill
        assert journal_of(original).exists()
        inspection = inspect_journal(original, lock=lock_for(original))
        assert inspection.state is JournalState.EXTERNAL_ACTIVITY and inspection.probe == "SQLITE_OK"
    finally:
        writer.execute("ROLLBACK")
        writer.close()


def test_a_live_writer_holding_exclusive_is_inconclusive(original: Path, lock_for: LockFor) -> None:
    writer = sqlite3.connect(original, autocommit=True)
    try:
        writer.execute("BEGIN EXCLUSIVE")
        writer.execute("UPDATE project_info SET description = 'x'")
        inspection = inspect_journal(original, lock=lock_for(original))
        assert (inspection.state, inspection.probe) == (JournalState.INCONCLUSIVE, "SQLITE_BUSY")
    finally:
        writer.execute("ROLLBACK")
        writer.close()


def test_a_failed_probe_is_inconclusive(hot: Path, lock_for: LockFor, monkeypatch: pytest.MonkeyPatch) -> None:
    for verdict in (("inconclusive", "SQLITE_BUSY"), ("inconclusive", "SQLITE_IOERR")):
        monkeypatch.setattr(recovery, "probe_hot_journal", lambda path, v=verdict: v)
        inspection = inspect_journal(hot, lock=lock_for(hot))
        assert inspection.state is JournalState.INCONCLUSIVE and inspection.probe == verdict[1]


def test_inspection_never_writes(hot: Path, lock_for: LockFor) -> None:
    before = (pair(hot), hot.stat().st_mtime_ns, journal_of(hot).stat().st_mtime_ns)
    for _ in range(3):
        assert inspect_journal(hot, lock=lock_for(hot)).state is JournalState.HOT
    assert (pair(hot), hot.stat().st_mtime_ns, journal_of(hot).stat().st_mtime_ns) == before
    assert not Path(f"{hot}.recovery").exists()


def test_no_journal_and_foreign_files_are_classified(original: Path, tmp_path: Path, lock_for: LockFor) -> None:
    assert inspect_journal(original, lock=lock_for(original)).state is JournalState.NO_JOURNAL
    foreign = tmp_path / "ajeno.aspicio"
    raw(foreign, "CREATE TABLE t (x)")
    journal_of(foreign).write_bytes(b"x")
    assert inspect_journal(foreign, lock=lock_for(foreign)).reason == "not_a_recoverable_project"


def test_normal_opening_never_recovers(hot: Path, lock_for: LockFor) -> None:
    before = pair(hot)
    refused(lambda: open_project(hot, lock=lock_for(hot)), ErrorCode.RECOVERY_REQUIRED)
    assert pair(hot) == before and not Path(f"{hot}.recovery").exists()


# --- authorization ------------------------------------------------------------------------------------------------


def test_recovery_needs_a_genuine_single_use_authorization(hot: Path, lock_for: LockFor, original: Path) -> None:
    lock = lock_for(hot)
    authorization = approved(hot, lock)
    for fake in (replace(authorization), object.__new__(recovery.RecoveryAuthorization), None, "token"):
        refused(
            lambda fake=fake: recover_project(hot, lock=lock, authorization=fake),  # type: ignore[misc]
            ErrorCode.RECOVERY_AUTHORIZATION_INVALID,
            "not_issued",
        )
    refused(
        lambda: recover_project(original, lock=lock_for(original), authorization=authorization),
        ErrorCode.RECOVERY_AUTHORIZATION_INVALID,
        "other_project_or_lock",
    )
    # That attempt consumed it: an authorization is used once, whatever happens.
    refused(
        lambda: recover_project(hot, lock=lock, authorization=authorization),
        ErrorCode.RECOVERY_AUTHORIZATION_INVALID,
        "already_used",
    )
    assert journal_of(hot).exists() and not Path(f"{hot}.recovery").exists()


def test_an_inspection_is_approved_once_and_only_with_its_lock(hot: Path, lock_for: LockFor, original: Path) -> None:
    lock = lock_for(hot)
    inspection = inspect_journal(hot, lock=lock)
    approve_recovery(inspection, lock=lock)
    refused(
        lambda: approve_recovery(inspection, lock=lock), ErrorCode.RECOVERY_AUTHORIZATION_INVALID, "already_approved"
    )
    refused(
        lambda: approve_recovery(replace(inspection), lock=lock),
        ErrorCode.RECOVERY_AUTHORIZATION_INVALID,
        "not_an_inspection",
    )
    refused(lambda: approve_recovery(inspection, lock=lock_for(original)), ErrorCode.LOCK_REQUIRED, "wrong_project")


@pytest.mark.parametrize("change", ["journal_bytes", "journal_time", "database_bytes"])
def test_a_change_after_approval_refuses_recovery(hot: Path, lock_for: LockFor, change: str) -> None:
    lock = lock_for(hot)
    authorization = approved(hot, lock)
    if change == "journal_bytes":
        with open(journal_of(hot), "ab") as handle:
            handle.write(b"\x00")
    elif change == "journal_time":
        stat = journal_of(hot).stat()
        os.utime(journal_of(hot), ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
    else:
        data = bytearray(hot.read_bytes())
        data[-1] ^= 0xFF
        hot.write_bytes(bytes(data))
    before = pair(hot)
    refused(
        lambda: recover_project(hot, lock=lock, authorization=authorization),
        ErrorCode.RECOVERY_REFUSED,
        "state_changed",
    )
    assert pair(hot) == before and not any(Path(f"{hot}.recovery").glob("*"))


# --- forensic preservation ----------------------------------------------------------------------------------------


def test_successful_recovery_by_sqlite_with_exact_forensic_copy(hot: Path, original: Path, lock_for: LockFor) -> None:
    lock = lock_for(hot)
    database_before, journal_before = pair(hot)
    outcome = recover_project(hot, lock=lock, authorization=approved(hot, lock))
    assert outcome.status is RecoveryStatus.RECOVERED and outcome.provenance == "this_recovery"
    assert (outcome.committed_version, outcome.migration_required, outcome.reason) == (1, False, None)
    assert not journal_of(hot).exists() and sha(hot) == sha(original)  # SQLite restored the committed state
    folder = outcome.preservation.path
    assert folder.parent == Path(f"{hot}.recovery") and sorted(p.name for p in folder.iterdir()) == [
        "database.bin",
        "journal.bin",
        "manifest.json",
    ]
    assert (sha(folder / "database.bin"), sha(folder / "journal.bin")) == (database_before, journal_before)
    assert (outcome.preservation.database_sha256, outcome.preservation.journal_sha256) == (
        database_before,
        journal_before,
    )
    assert not journal_of(folder / "database.bin").exists()  # neutral names: SQLite can never pair them
    manifest = json.loads((folder / "manifest.json").read_text(encoding="ascii"))
    assert manifest["not_a_backup"] is True and manifest["database"]["sha256"] == database_before
    assert set(manifest) == {
        "format", "kind", "not_a_backup", "created_at", "database", "journal", "provisional_user_version",
        "sqlite_version", "probe",
    }  # fmt: skip
    open_project(hot, lock=lock).close()  # opens normally again, with the full policy
    assert folder.exists()  # the preservation is never removed


@pytest.mark.parametrize("failure", ["space", "space_unknown", "copy", "digest"])
def test_failed_preservation_refuses_and_leaves_the_pair_untouched(
    hot: Path, lock_for: LockFor, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    lock = lock_for(hot)
    authorization = approved(hot, lock)
    before = pair(hot)
    if failure == "space":
        usage = shutil.disk_usage(hot.parent)
        monkeypatch.setattr(shutil, "disk_usage", lambda path: usage._replace(free=1))
        reason = "insufficient_space"
    elif failure == "space_unknown":
        monkeypatch.setattr(shutil, "disk_usage", lambda path: (_ for _ in ()).throw(OSError("unknown")))
        reason = "free_space_unknown"
    elif failure == "copy":
        monkeypatch.setattr(os, "fsync", lambda fd: (_ for _ in ()).throw(OSError("injected")))
        reason = "preservation_failed"
    else:
        real = fsops.sha256_of_descriptor
        monkeypatch.setattr(recovery, "sha256_of_descriptor", lambda fd: (real(fd)[0], "0" * 64))
        reason = "state_changed"
    refused(lambda: recover_project(hot, lock=lock, authorization=authorization), ErrorCode.RECOVERY_REFUSED, reason)
    monkeypatch.undo()
    assert pair(hot) == before  # no rollback without a completed preservation
    assert list(Path(f"{hot}.recovery").glob("*")) == []  # own unpublished files removed


def test_a_junction_as_recovery_folder_is_refused(hot: Path, lock_for: LockFor, tmp_path: Path) -> None:
    import _winapi

    elsewhere = tmp_path / "otro-sitio"
    elsewhere.mkdir()
    _winapi.CreateJunction(str(elsewhere), str(Path(f"{hot}.recovery")))
    lock = lock_for(hot)
    refused(
        lambda: recover_project(hot, lock=lock, authorization=approved(hot, lock)),
        ErrorCode.RECOVERY_REFUSED,
        "recovery_folder_not_a_directory",
    )
    assert list(elsewhere.iterdir()) == [] and journal_of(hot).exists()


def test_a_read_only_project_file_is_refused(hot: Path, lock_for: LockFor) -> None:
    lock = lock_for(hot)
    authorization = approved(hot, lock)
    os.chmod(hot, 0o444)
    try:
        refused(
            lambda: recover_project(hot, lock=lock, authorization=authorization),
            ErrorCode.RECOVERY_REFUSED,
            "read_only",
        )
    finally:
        os.chmod(hot, 0o666)
    assert journal_of(hot).exists()


def test_an_sqlite_lock_appearing_before_preservation_refuses(
    hot: Path, lock_for: LockFor, monkeypatch: pytest.MonkeyPatch
) -> None:
    lock = lock_for(hot)
    authorization = approved(hot, lock)
    monkeypatch.setattr(recovery, "try_hold_sqlite_lock_bytes", lambda fd: False)
    monkeypatch.setattr(recovery, "_sqlite_locks_free", lambda project: True)  # inspection itself saw none
    refused(
        lambda: recover_project(hot, lock=lock, authorization=authorization),
        ErrorCode.RECOVERY_REFUSED,
        "sqlite_lock_held",
    )
    assert journal_of(hot).exists()


# --- the release-to-rollback window (R4) ------------------------------------------------------------------------


def test_another_connection_acting_after_preservation_is_never_reported_as_recovered(
    hot: Path, lock_for: LockFor, monkeypatch: pytest.MonkeyPatch
) -> None:
    lock = lock_for(hot)
    authorization = approved(hot, lock)
    real_release = release_sqlite_lock_bytes
    calls = {"n": 0}

    def release_then_other_program(fd: int) -> None:
        real_release(fd)
        calls["n"] += 1
        if calls["n"] == 2:  # 1: the re-inspection's lock check; 2: the end of the forensic preservation
            raw(hot, "SELECT count(*) FROM author")  # an external SQLite connection rolls the journal back itself

    monkeypatch.setattr(recovery, "release_sqlite_lock_bytes", release_then_other_program)
    outcome = recover_project(hot, lock=lock, authorization=authorization)
    assert (outcome.status, outcome.reason, outcome.provenance) == (
        RecoveryStatus.ATTEMPTED_NOT_VERIFIED,
        "state_changed_before_rollback",
        "uncertain",
    )
    assert outcome.preservation.path.exists()  # the evidence is kept


def test_a_failed_rollback_is_attempted_not_verified(
    hot: Path, lock_for: LockFor, monkeypatch: pytest.MonkeyPatch
) -> None:
    lock = lock_for(hot)

    def failing(path: Path) -> None:
        raise StorageError(ErrorCode.IO_FAILURE, detail={"reason": "injected"})

    monkeypatch.setattr(recovery, "run_recovery_rollback", failing)
    outcome = recover_project(hot, lock=lock, authorization=approved(hot, lock))
    assert (outcome.status, outcome.reason, outcome.cause) == (
        RecoveryStatus.ATTEMPTED_NOT_VERIFIED,
        "rollback_error",
        "IO_FAILURE",
    )
    assert journal_of(hot).exists() and outcome.preservation.path.exists()


# --- foreign journals (R3) ---------------------------------------------------------------------------------------


def _two_projects(created_project: ProjectFactory, b_change: str) -> tuple[Path, Path]:
    a = created_project(name="a/proyecto.aspicio")
    b = created_project(name="b/proyecto.aspicio")
    raw(b, b_change)
    return a, b


def _foreign_recovery(a: Path, b: Path, lock_for: LockFor) -> tuple[recovery.RecoveryOutcome, Path]:
    """Put the hot journal of a crash on project A beside project B, then recover B."""
    crash_copy(a, a.with_name("descartado.aspicio"), "UPDATE project_info SET description = 'cambio'")
    a_journal = journal_of(a.with_name("descartado.aspicio"))
    shutil.copyfile(a_journal, journal_of(b))
    assert probe_hot_journal(b)[0] == "hot"  # SQLite cannot know the journal is foreign
    lock = lock_for(b)
    return recover_project(b, lock=lock, authorization=approved(b, lock)), a_journal


def test_r3_a_foreign_journal_can_yield_a_valid_but_historically_wrong_project(
    created_project: ProjectFactory, lock_for: LockFor
) -> None:
    """R3 finding: B differs from A only in non-indexed columns. SQLite plays back A's page into B; every structural
    and application check passes, yet B now holds A's project name. Verification is not proof of authenticity."""
    a, b = _two_projects(created_project, "UPDATE project_info SET name = 'Proyecto B', description = 'solo de B'")
    outcome, a_journal = _foreign_recovery(a, b, lock_for)
    store = open_project(b, lock=lock_for(b))
    try:
        with store.read() as read:
            name, description = read.query("SELECT name, description FROM project_info")[0]
    finally:
        store.close()
    assert outcome.status is RecoveryStatus.RECOVERED  # certified by every check...
    assert (name, description) != ("Proyecto B", "solo de B")  # ...but B's own committed values are gone
    assert sha(outcome.preservation.path / "journal.bin") == sha(a_journal)  # the evidence shows what was applied


def test_r3_a_foreign_journal_conflicting_with_an_index_is_caught(
    created_project: ProjectFactory, lock_for: LockFor
) -> None:
    """B's project id (an indexed key) differs: the played-back table page disagrees with B's index."""
    a, b = _two_projects(created_project, "UPDATE project_info SET id = '11111111-2222-4333-8444-555555555555'")
    outcome, _journal = _foreign_recovery(a, b, lock_for)
    assert (outcome.status, outcome.reason) == (RecoveryStatus.ATTEMPTED_NOT_VERIFIED, "integrity_check")
    assert outcome.preservation.path.exists()
    # Recorded limitation: the journal is gone now, and the normal opening runs only quick_check, which does not
    # compare indexes with their tables. It opens this file; only the full check sees the inconsistency. After an
    # ATTEMPTED_NOT_VERIFIED outcome the application must not treat a later normal opening as a certification.
    store = open_project(b, lock=lock_for(b))
    try:
        report = check_full(store)
    finally:
        store.close()
    assert ViolationCode.INDEX_INCONSISTENT in {v.code for v in report.violations}


def test_r3_a_foreign_journal_of_another_size_fails_in_sqlite(
    created_project: ProjectFactory, lock_for: LockFor
) -> None:
    a, b = _two_projects(created_project, "UPDATE project_info SET name = 'Proyecto B'")
    raw(b, *(f"INSERT INTO author VALUES ('{new_id()}', '{'y' * 3000}')" for _ in range(40)))  # B is larger
    outcome, _journal = _foreign_recovery(a, b, lock_for)
    assert outcome.status is RecoveryStatus.ATTEMPTED_NOT_VERIFIED
    assert outcome.reason in {"rollback_error", "integrity_check", "open_refused", "unreadable"}
    assert outcome.preservation.path.exists()


# --- versions -------------------------------------------------------------------------------------------------------


def test_post_recovery_application_violation_is_not_verified(original: Path, lock_for: LockFor) -> None:
    raw(original, "UPDATE project_info SET description = description")  # committed, valid
    raw(original, "UPDATE author SET display_name = display_name")
    damaged = original.with_name("danado.aspicio")
    shutil.copyfile(original, damaged)
    raw(damaged, f"INSERT INTO document VALUES ('{new_id()}', 'Doc', '', '2026-11-04T09:15:00.250Z',"
                 " '0b4f6c1e-2d3a-4b5c-8d9e-0f1a2b3c4d5e', '2026-11-04T09:15:00.250Z',"
                 " '0b4f6c1e-2d3a-4b5c-8d9e-0f1a2b3c4d5e')")  # fmt: skip
    crashed = crash_copy(damaged, damaged.with_name("caido.aspicio"))
    lock = lock_for(crashed)
    outcome = recover_project(crashed, lock=lock, authorization=approved(crashed, lock))
    assert (outcome.status, outcome.reason, outcome.committed_version) == (
        RecoveryStatus.ATTEMPTED_NOT_VERIFIED,
        "application_violations",  # a document without any revision (DATA_MODEL §3)
        1,
    )
    assert outcome.preservation.path.exists()


def test_post_recovery_integrity_failure_is_not_verified(
    hot: Path, lock_for: LockFor, monkeypatch: pytest.MonkeyPatch
) -> None:
    lock = lock_for(hot)

    def corrupt_after(path: Path) -> None:
        connection.run_recovery_rollback(path)
        conn = sqlite3.connect(path, autocommit=True)
        try:
            root, size = conn.execute(
                "SELECT rootpage, (SELECT * FROM pragma_page_size) FROM sqlite_schema WHERE name = 'author'"
            ).fetchone()
        finally:
            conn.close()
        data = bytearray(path.read_bytes())
        data[(root - 1) * size] = 0x00
        path.write_bytes(bytes(data))

    monkeypatch.setattr(recovery, "run_recovery_rollback", corrupt_after)
    outcome = recover_project(hot, lock=lock, authorization=approved(hot, lock))
    assert outcome.status is RecoveryStatus.ATTEMPTED_NOT_VERIFIED
    assert outcome.reason in {"open_refused", "integrity_check", "unreadable"}


def test_an_older_committed_version_is_recovered_and_still_needs_migration(
    original: Path, lock_for: LockFor, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry = MigrationRegistry((V2,), source_checks=((1, check_full_v1),))
    crashed = crash_copy(
        original,
        original.with_name("migracion.aspicio"),
        "CREATE TABLE memo (id TEXT PRIMARY KEY NOT NULL) STRICT",
        "PRAGMA user_version = 2",
    )  # a crash in the middle of a migration step
    lock = lock_for(crashed)
    outcome = recover_project(crashed, lock=lock, authorization=approved(crashed, lock), registry=registry)
    assert (outcome.status, outcome.committed_version, outcome.migration_required) == (
        RecoveryStatus.RECOVERED,
        1,
        True,
    )
    monkeypatch.setattr(schema, "CURRENT_SCHEMA_VERSION", 2)
    refused(lambda: open_project(crashed, lock=lock), ErrorCode.MIGRATION_REQUIRED)  # the normal migration path


def test_a_provisional_header_version_is_never_decisive(original: Path, lock_for: LockFor) -> None:
    crashed = crash_copy(original, original.with_name("provisional.aspicio"), "CREATE TABLE extra (x TEXT) STRICT")
    data = bytearray(crashed.read_bytes())
    data[60:64] = (9).to_bytes(4, "big")  # as if the uncommitted page 1 (with a newer version) had reached the disk
    crashed.write_bytes(bytes(data))
    lock = lock_for(crashed)
    inspection = inspect_journal(crashed, lock=lock)
    assert inspection.state is JournalState.HOT and inspection.provisional_version == 9  # not refused for it
    outcome = recover_project(crashed, lock=lock, authorization=approve_recovery(inspection, lock=lock))
    assert (outcome.status, outcome.provisional_version, outcome.committed_version) == (RecoveryStatus.RECOVERED, 9, 1)


def test_an_unsupported_future_committed_version_is_not_opened(original: Path, lock_for: LockFor) -> None:
    raw(original, "PRAGMA user_version = 7")  # committed by a newer application
    crashed = crash_copy(original, original.with_name("futuro.aspicio"))
    lock = lock_for(crashed)
    outcome = recover_project(crashed, lock=lock, authorization=approved(crashed, lock))
    assert (outcome.status, outcome.reason, outcome.committed_version) == (
        RecoveryStatus.ATTEMPTED_NOT_VERIFIED,
        "future_version",
        7,
    )
    refused(lambda: open_project(crashed, lock=lock), ErrorCode.FUTURE_SCHEMA_VERSION)
    assert lock.open_stores == 0


def test_a_missing_version_checker_is_not_verified(hot: Path, lock_for: LockFor) -> None:
    lock = lock_for(hot)
    outcome = recover_project(hot, lock=lock, authorization=approved(hot, lock), registry=MigrationRegistry(()))
    assert (outcome.status, outcome.reason) == (RecoveryStatus.ATTEMPTED_NOT_VERIFIED, "application_check_unavailable")


# --- privacy --------------------------------------------------------------------------------------------------------


def test_reports_errors_and_manifests_hold_no_content_or_paths(
    created_project: ProjectFactory, lock_for: LockFor, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = created_project(f"{SECRET_NAME}/{SECRET_NAME}.aspicio")
    crashed = crash_copy(path, path.with_name(f"{SECRET_NAME} caido.aspicio"))
    lock = lock_for(crashed)
    inspection = inspect_journal(crashed, lock=lock)
    outcome = recover_project(crashed, lock=lock, authorization=approve_recovery(inspection, lock=lock))
    other = crash_copy(path, path.with_name(f"{SECRET_NAME} otro.aspicio"))
    other_lock = lock_for(other)
    authorization = approved(other, other_lock)
    with open(journal_of(other), "ab") as handle:
        handle.write(b"\x00")
    error = refused(
        lambda: recover_project(other, lock=other_lock, authorization=authorization), ErrorCode.RECOVERY_REFUSED
    )
    manifest = (outcome.preservation.path / "manifest.json").read_text(encoding="ascii")
    rendered = " ".join([repr(inspection), repr(outcome), manifest, str(error), repr(error), repr(dict(error.detail))])
    for secret in (SECRET_NAME, SECRET_AUTHOR, str(tmp_path), "caido", "Entrevistas"):
        assert secret not in rendered
