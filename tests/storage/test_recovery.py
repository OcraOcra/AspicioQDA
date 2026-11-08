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
from tests.storage.migration_support import V_A, V_BASE, chain, single_step

from aspicioqda.domain.errors import AppError, ErrorCode, StorageError
from aspicioqda.domain.ids import new_id
from aspicioqda.storage import connection, fsops, recovery, recovery_marker, schema
from aspicioqda.storage.connection import probe_hot_journal
from aspicioqda.storage.fsops import (
    SQLITE_LOCK_REGION,
    SQLITE_PENDING_BYTE,
    SQLITE_SHARED_SIZE,
    release_sqlite_lock_bytes,
    try_hold_sqlite_lock_bytes,
)
from aspicioqda.storage.integrity import check_full
from aspicioqda.storage.locking import ProjectLock
from aspicioqda.storage.migrations import migrate_project
from aspicioqda.storage.project_file import open_project
from aspicioqda.storage.recovery import (
    JournalState,
    PendingStatus,
    RecoveryStatus,
    approve_finalization,
    approve_recovery,
    inspect_journal,
    recover_project,
    verify_pending_recovery,
)

type LockFor = Callable[[Path], ProjectLock]
type ProjectFactory = Callable[..., Path]

SECRET_NAME: Final = "Entrevistas confidenciales Participante 7"
SECRET_AUTHOR: Final = "Investigadora Secreta Rojas"
PROBE_DDL: Final = "CREATE TABLE test_probe (id TEXT PRIMARY KEY NOT NULL) STRICT"
#: A synthetic migration step on top of production's newest version (``V_BASE``), which is the version of every
#: project ``created_project`` builds; versions here are relative so a real production migration changes nothing.
NEXT_STEP: Final = single_step("test_add_probe", PROBE_DDL)


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def journal_of(path: Path) -> Path:
    return Path(f"{path}-journal")


def marker_of(path: Path) -> Path:
    return Path(f"{path}.recovery-pending")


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
    # Verified on SQLite 3.50.4 and again on 3.53.4 (Stage 4.3e); the lock-byte page is part of the file format.
    assert sqlite3.sqlite_version == "3.53.4"  # the version shipped with the validated runtime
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
    assert (outcome.committed_version, outcome.migration_required, outcome.reason) == (V_BASE, False, None)
    assert outcome.marker == "removed" and not marker_of(hot).exists()  # finalized as the last step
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
    assert not marker_of(hot).exists()  # no marker without a completed preservation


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
    assert outcome.marker == "retained" and not journal_of(hot).exists()
    refused(lambda: open_project(hot, lock=lock), ErrorCode.RECOVERY_REQUIRED, "recovery_pending")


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
    assert outcome.marker == "retained" and marker_of(hot).exists()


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
    assert (outcome.status, outcome.reason, outcome.marker) == (
        RecoveryStatus.ATTEMPTED_NOT_VERIFIED,
        "integrity_check",
        "retained",
    )
    assert outcome.preservation.path.exists() and not journal_of(b).exists()
    # Stage 4.3b regression: the journal is gone and quick_check alone would not see the index inconsistency, but
    # the retained recovery-pending marker refuses every ordinary opening, also in a new lock session.
    refused(lambda: open_project(b, lock=lock_for(b)), ErrorCode.RECOVERY_REQUIRED, "recovery_pending")
    lock_for(b).__exit__(None, None, None)
    fresh = lock_for(b)
    refused(lambda: open_project(b, lock=fresh), ErrorCode.RECOVERY_REQUIRED, "recovery_pending")
    refused(lambda: migrate_project(b, lock=fresh), ErrorCode.RECOVERY_REQUIRED, "recovery_pending")
    # A later verification finds the damage again; it can never be finalized.
    verification = verify_pending_recovery(b, lock=fresh)
    assert (verification.status, verification.reason) == (PendingStatus.NOT_VERIFIED, "integrity_check")
    refused(lambda: approve_finalization(verification, lock=fresh), ErrorCode.RECOVERY_REFUSED, "not_verified")
    assert marker_of(b).exists()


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
        V_BASE,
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
    registry = chain(NEXT_STEP)
    crashed = crash_copy(
        original,
        original.with_name("migracion.aspicio"),
        PROBE_DDL,
        f"PRAGMA user_version = {V_A}",
    )  # a crash in the middle of a migration step
    lock = lock_for(crashed)
    outcome = recover_project(crashed, lock=lock, authorization=approved(crashed, lock), registry=registry)
    assert (outcome.status, outcome.committed_version, outcome.migration_required) == (
        RecoveryStatus.RECOVERED,
        V_BASE,
        True,
    )
    monkeypatch.setattr(schema, "CURRENT_SCHEMA_VERSION", V_A)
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
    assert (outcome.status, outcome.provisional_version, outcome.committed_version) == (
        RecoveryStatus.RECOVERED,
        9,
        V_BASE,
    )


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
    refused(lambda: open_project(crashed, lock=lock), ErrorCode.RECOVERY_REQUIRED, "recovery_pending")
    verification = verify_pending_recovery(crashed, lock=lock)  # still unsupported later: never finalized
    assert (verification.status, verification.reason) == (PendingStatus.NOT_VERIFIED, "future_version")
    assert lock.open_stores == 0


def test_a_missing_version_checker_is_not_verified(hot: Path, lock_for: LockFor) -> None:
    lock = lock_for(hot)
    outcome = recover_project(hot, lock=lock, authorization=approved(hot, lock), registry=chain(checks=()))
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


# --- Stage 4.3b: the recovery-pending marker (ADR-004 recovery-quarantine amendment) -----------------------------


class _Crash(BaseException):
    """Stands in for the process stopping at a given point (no process is killed)."""


def crash_at(monkeypatch: pytest.MonkeyPatch, name: str, *, after_real: bool = False) -> None:
    """Make ``recovery.<name>`` stop the recovery: before it runs, or right after the real call returned."""
    real = getattr(recovery, name)

    def stop(*args: object, **kwargs: object) -> object:
        if after_real:
            real(*args, **kwargs)
        raise _Crash

    monkeypatch.setattr(recovery, name, stop)


def pending_without_journal(hot: Path, lock: ProjectLock, monkeypatch: pytest.MonkeyPatch) -> None:
    """The state a stop right after SQLite's rollback leaves: no journal, marker published, nothing verified."""
    authorization = approved(hot, lock)
    with monkeypatch.context() as patch:
        crash_at(patch, "run_recovery_rollback", after_real=True)
        with pytest.raises(_Crash):
            recover_project(hot, lock=lock, authorization=authorization)
    assert marker_of(hot).exists() and not journal_of(hot).exists()


def finalize(path: Path, lock: ProjectLock) -> recovery.PendingVerification:
    verification = verify_pending_recovery(path, lock=lock)
    assert verification.status is PendingStatus.VERIFIED, verification
    recovery.finalize_recovery(path, lock=lock, authorization=approve_finalization(verification, lock=lock))
    return verification


def test_the_marker_is_published_before_the_rollback_and_holds_no_content(
    hot: Path, lock_for: LockFor, monkeypatch: pytest.MonkeyPatch
) -> None:
    lock = lock_for(hot)
    seen: list[tuple[bool, dict[str, object]]] = []
    real = connection.run_recovery_rollback

    def observe(path: Path) -> None:
        seen.append((journal_of(path).exists(), json.loads(marker_of(path).read_text(encoding="ascii"))))
        real(path)

    monkeypatch.setattr(recovery, "run_recovery_rollback", observe)
    outcome = recover_project(hot, lock=lock, authorization=approved(hot, lock))
    [(journal_present, content)] = seen
    assert journal_present and set(content) == {"format", "kind", "created_at", "preservation"}
    assert (content["format"], content["kind"], content["preservation"]) == (
        1,
        "recovery_pending",
        outcome.preservation.folder_name,
    )
    assert outcome.marker == "removed" and not marker_of(hot).exists()
    assert not list(hot.parent.glob("*.partial-*"))  # no temporary marker left behind


def test_a_successful_recovery_reopens_normally_in_a_new_lock_session(hot: Path, lock_for: LockFor) -> None:
    lock = lock_for(hot)
    assert recover_project(hot, lock=lock, authorization=approved(hot, lock)).marker == "removed"
    lock.__exit__(None, None, None)
    open_project(hot, lock=lock_for(hot)).close()


def _raise(error: BaseException) -> None:
    raise error


@pytest.mark.parametrize("failure", ["injected", "rename"])
def test_marker_publication_failure_refuses_without_rollback(
    hot: Path, lock_for: LockFor, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    lock = lock_for(hot)
    authorization = approved(hot, lock)
    before = pair(hot)
    if failure == "injected":
        injected = StorageError(ErrorCode.IO_FAILURE, detail={"reason": "injected"})
        monkeypatch.setattr(recovery, "publish_marker", lambda *args: _raise(injected))
    else:
        monkeypatch.setattr(
            recovery_marker, "rename_no_replace", lambda s, t: _raise(StorageError(ErrorCode.ALREADY_EXISTS))
        )
    rolled_back: list[Path] = []
    monkeypatch.setattr(recovery, "run_recovery_rollback", rolled_back.append)
    refused(
        lambda: recover_project(hot, lock=lock, authorization=authorization),
        ErrorCode.RECOVERY_REFUSED,
        "marker_publication_failed",
    )
    assert rolled_back == [] and pair(hot) == before  # no rollback was started
    assert not marker_of(hot).exists() and not list(hot.parent.glob("*.partial-*"))  # own temporary file removed
    [preserved] = list(Path(f"{hot}.recovery").iterdir())
    assert sha(preserved / "journal.bin") == before[1]  # the completed preservation is kept
    refused(lambda: open_project(hot, lock=lock), ErrorCode.RECOVERY_REQUIRED, "rollback_journal_present")


@pytest.mark.parametrize("point", ["before_rollback", "during_rollback"])
def test_an_interruption_with_the_journal_remaining_stays_blocked(
    hot: Path, lock_for: LockFor, monkeypatch: pytest.MonkeyPatch, point: str
) -> None:
    lock = lock_for(hot)
    authorization = approved(hot, lock)
    if point == "before_rollback":
        crash_at(monkeypatch, "run_recovery_rollback")
    else:

        def partial_playback(path: Path) -> None:  # some pages written back, then the stop: the journal stays hot
            data = bytearray(path.read_bytes())
            data[-100] ^= 0xFF
            path.write_bytes(bytes(data))
            raise _Crash

        monkeypatch.setattr(recovery, "run_recovery_rollback", partial_playback)
    with pytest.raises(_Crash):
        recover_project(hot, lock=lock, authorization=authorization)
    monkeypatch.undo()
    assert marker_of(hot).exists() and journal_of(hot).exists()
    # Blocked everywhere; never restarted automatically, never retried by removing the marker.
    refused(lambda: open_project(hot, lock=lock), ErrorCode.RECOVERY_REQUIRED, "recovery_pending")
    inspection = inspect_journal(hot, lock=lock)
    assert (inspection.state, inspection.reason) == (JournalState.REFUSED, "recovery_pending")
    refused(lambda: approve_recovery(inspection, lock=lock), ErrorCode.RECOVERY_REFUSED, "not_hot")
    refused(
        lambda: recover_project(hot, lock=lock, authorization=authorization),
        ErrorCode.RECOVERY_AUTHORIZATION_INVALID,
        "already_used",
    )
    refused(lambda: verify_pending_recovery(hot, lock=lock), ErrorCode.RECOVERY_REFUSED, "journal_present")
    lock.__exit__(None, None, None)
    refused(lambda: open_project(hot, lock=lock_for(hot)), ErrorCode.RECOVERY_REQUIRED, "recovery_pending")
    assert marker_of(hot).exists() and journal_of(hot).exists()


@pytest.mark.parametrize(
    ("name", "after_real"),
    [("run_recovery_rollback", True), ("open_pending_for_verification", False), ("remove_marker", False)],
    ids=["after_rollback", "during_verification", "during_finalization"],
)
def test_an_interruption_after_the_rollback_stays_blocked_until_finalized(
    hot: Path,
    original: Path,
    lock_for: LockFor,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    after_real: bool,
) -> None:
    lock = lock_for(hot)
    authorization = approved(hot, lock)
    with monkeypatch.context() as patch:
        crash_at(patch, name, after_real=after_real)
        with pytest.raises(_Crash):
            recover_project(hot, lock=lock, authorization=authorization)
    assert marker_of(hot).exists() and not journal_of(hot).exists()
    refused(lambda: open_project(hot, lock=lock), ErrorCode.RECOVERY_REQUIRED, "recovery_pending")
    lock.__exit__(None, None, None)
    lock = lock_for(hot)
    refused(lambda: open_project(hot, lock=lock), ErrorCode.RECOVERY_REQUIRED, "recovery_pending")
    verification = finalize(hot, lock)
    assert (verification.provenance, verification.committed_version) == ("uncertain", V_BASE)
    assert not marker_of(hot).exists() and sha(hot) == sha(original)
    open_project(hot, lock=lock).close()
    [preserved] = list(Path(f"{hot}.recovery").iterdir())  # the evidence stays after finalization
    manifest = json.loads((preserved / "manifest.json").read_text(encoding="ascii"))
    assert sha(preserved / "database.bin") == manifest["database"]["sha256"]
    assert sha(preserved / "journal.bin") == manifest["journal"]["sha256"]


@pytest.mark.parametrize("failure", ["check_raises", "not_a_report"])
def test_failed_post_recovery_checks_keep_the_marker(hot: Path, lock_for: LockFor, failure: str) -> None:
    lock = lock_for(hot)

    def checker(store: object) -> object:
        if failure == "check_raises":
            raise StorageError(ErrorCode.IO_FAILURE, detail={"reason": "injected"})
        return "not a report"

    registry = chain(checks=((V_BASE, checker),))
    outcome = recover_project(hot, lock=lock, authorization=approved(hot, lock), registry=registry)
    assert outcome.status is RecoveryStatus.ATTEMPTED_NOT_VERIFIED and outcome.marker == "retained"
    assert outcome.reason in {"application_check_error", "application_check_incomplete"}
    refused(lambda: open_project(hot, lock=lock), ErrorCode.RECOVERY_REQUIRED, "recovery_pending")


@pytest.mark.parametrize("how", ["refused", "replaced"])
def test_a_marker_that_cannot_be_removed_safely_stays(
    hot: Path, lock_for: LockFor, monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    lock = lock_for(hot)
    if how == "refused":
        monkeypatch.setattr(recovery, "remove_marker", lambda project, expected: False)
    else:
        real = connection.run_recovery_rollback

        def rollback_then_marker_changes(path: Path) -> None:
            real(path)
            marker_of(path).write_bytes(marker_of(path).read_bytes() + b"x")  # no longer the published file

        monkeypatch.setattr(recovery, "run_recovery_rollback", rollback_then_marker_changes)
    outcome = recover_project(hot, lock=lock, authorization=approved(hot, lock))
    if how == "refused":  # Stage 4.3d: never RECOVERED while the marker stays
        assert (outcome.status, outcome.reason, outcome.marker, outcome.committed_version) == (
            RecoveryStatus.ATTEMPTED_NOT_VERIFIED,
            "marker_removal_failed",
            "retained",
            V_BASE,
        )
    else:  # the verification opening itself refuses a marker that is not the published one
        assert (outcome.status, outcome.reason, outcome.marker) == (
            RecoveryStatus.ATTEMPTED_NOT_VERIFIED,
            "open_refused",
            "retained",
        )
    assert marker_of(hot).exists()
    refused(lambda: open_project(hot, lock=lock), ErrorCode.RECOVERY_REQUIRED, "recovery_pending")
    monkeypatch.undo()
    if how == "refused":  # the recognized marker can still be finalized later, with fresh verification
        finalize(hot, lock)
        open_project(hot, lock=lock).close()
    else:  # a marker that no longer parses never can
        refused(lambda: verify_pending_recovery(hot, lock=lock), ErrorCode.RECOVERY_REFUSED, "marker_unrecognized")


@pytest.mark.parametrize("kind", ["empty", "garbage", "foreign_json", "forged", "folder", "read_only"])
def test_any_object_at_the_marker_path_blocks_and_is_never_removed(
    original: Path, lock_for: LockFor, created_project: ProjectFactory, kind: str
) -> None:
    marker = marker_of(original)
    if kind == "folder":
        marker.mkdir()
    else:
        content = {
            "empty": b"",
            "garbage": b"\x00\xff no es un marcador",
            "foreign_json": b'{"format": 1, "kind": "otro"}',
            "forged": recovery_marker.encode_marker("20261104T101010000Z-0a1b2c3d", "2026-11-04T10:10:10.000Z"),
            "read_only": b"{}",
        }[kind]
        marker.write_bytes(content)
    if kind == "read_only":
        os.chmod(marker, 0o444)
    try:
        lock = lock_for(original)
        refused(lambda: open_project(original, lock=lock), ErrorCode.RECOVERY_REQUIRED, "recovery_pending")
        refused(lambda: migrate_project(original, lock=lock), ErrorCode.RECOVERY_REQUIRED, "recovery_pending")
        expected = "preservation_missing" if kind == "forged" else "marker_unrecognized"
        refused(lambda: verify_pending_recovery(original, lock=lock), ErrorCode.RECOVERY_REFUSED, expected)
        assert inspect_journal(original, lock=lock).reason == "recovery_pending"
        # creation under a pending path is refused before anything is created
        target = original.with_name("nuevo.aspicio")
        if kind == "folder":
            marker_of(target).mkdir()
        else:
            marker_of(target).write_bytes(b"")
        refused(lambda: created_project("nuevo.aspicio"), ErrorCode.RECOVERY_REQUIRED, "recovery_pending")
        assert not target.exists() and not list(target.parent.glob("nuevo.aspicio.creating-*"))
        assert marker.exists() and marker_of(target).exists()  # never removed or overwritten
    finally:
        if kind == "read_only":
            os.chmod(marker, 0o666)


def test_the_verification_opening_requires_the_exact_marker(original: Path, lock_for: LockFor) -> None:
    lock = lock_for(original)
    marker_of(original).write_bytes(
        recovery_marker.encode_marker("20261104T101010000Z-0a1b2c3d", "2026-11-04T10:10:10.000Z")
    )
    expected = recovery_marker.inspect_marker(original)
    assert expected is not None and expected.recognized
    marker_of(original).write_bytes(marker_of(original).read_bytes() + b" ")  # same file object, other content
    for _ in ("changed", "absent"):
        refused(
            lambda: connection.open_pending_for_verification(
                original, lock=lock, marker=expected, max_user_version=V_BASE
            ),
            ErrorCode.RECOVERY_REQUIRED,
            "recovery_marker_mismatch",
        )
        marker_of(original).unlink(missing_ok=True)
    assert lock.open_stores == 0


@pytest.mark.parametrize("damage", ["application_violation", "corruption"])
def test_a_later_verification_refuses_damage(
    original: Path, lock_for: LockFor, monkeypatch: pytest.MonkeyPatch, damage: str
) -> None:
    source = original
    if damage == "application_violation":
        source = original.with_name("con-documento.aspicio")
        shutil.copyfile(original, source)
        raw(source, f"INSERT INTO document VALUES ('{new_id()}', 'Doc', '', '2026-11-04T09:15:00.250Z',"
                    " '0b4f6c1e-2d3a-4b5c-8d9e-0f1a2b3c4d5e', '2026-11-04T09:15:00.250Z',"
                    " '0b4f6c1e-2d3a-4b5c-8d9e-0f1a2b3c4d5e')")  # fmt: skip
    crashed = crash_copy(source, source.with_name("pendiente.aspicio"))
    lock = lock_for(crashed)
    pending_without_journal(crashed, lock, monkeypatch)
    if damage == "corruption":
        conn = sqlite3.connect(crashed, autocommit=True)
        try:
            root, size = conn.execute(
                "SELECT rootpage, (SELECT * FROM pragma_page_size) FROM sqlite_schema WHERE name = 'author'"
            ).fetchone()
        finally:
            conn.close()
        data = bytearray(crashed.read_bytes())
        data[(root - 1) * size] = 0x00
        crashed.write_bytes(bytes(data))
    verification = verify_pending_recovery(crashed, lock=lock)
    assert verification.status is PendingStatus.NOT_VERIFIED
    if damage == "application_violation":
        assert verification.reason == "application_violations"
    else:
        assert verification.reason in {"open_refused", "integrity_check", "unreadable"}
    refused(lambda: approve_finalization(verification, lock=lock), ErrorCode.RECOVERY_REFUSED, "not_verified")
    assert marker_of(crashed).exists()
    refused(lambda: open_project(crashed, lock=lock), ErrorCode.RECOVERY_REQUIRED, "recovery_pending")


def test_finalization_authorizations_are_genuine_and_single_use(
    hot: Path, original: Path, lock_for: LockFor, monkeypatch: pytest.MonkeyPatch
) -> None:
    lock = lock_for(hot)
    pending_without_journal(hot, lock, monkeypatch)
    verification = verify_pending_recovery(hot, lock=lock)
    refused(
        lambda: approve_finalization(replace(verification), lock=lock),
        ErrorCode.RECOVERY_AUTHORIZATION_INVALID,
        "not_a_verification",
    )
    refused(
        lambda: approve_finalization(verification, lock=lock_for(original)), ErrorCode.LOCK_REQUIRED, "wrong_project"
    )
    authorization = approve_finalization(verification, lock=lock)
    refused(
        lambda: approve_finalization(verification, lock=lock),
        ErrorCode.RECOVERY_AUTHORIZATION_INVALID,
        "already_approved",
    )
    for fake in (replace(authorization), object.__new__(recovery.FinalizationAuthorization), None, "token"):
        refused(
            lambda fake=fake: recovery.finalize_recovery(hot, lock=lock, authorization=fake),  # type: ignore[misc]
            ErrorCode.RECOVERY_AUTHORIZATION_INVALID,
            "not_issued",
        )
    refused(
        lambda: recovery.finalize_recovery(original, lock=lock_for(original), authorization=authorization),
        ErrorCode.RECOVERY_AUTHORIZATION_INVALID,
        "other_project_or_lock",
    )
    refused(  # consumed by the attempt above
        lambda: recovery.finalize_recovery(hot, lock=lock, authorization=authorization),
        ErrorCode.RECOVERY_AUTHORIZATION_INVALID,
        "already_used",
    )
    assert marker_of(hot).exists()
    finalize(hot, lock)  # a fresh verification and approval still work
    assert not marker_of(hot).exists()


@pytest.mark.parametrize("change", ["project_time", "project_bytes", "marker", "journal", "preservation"])
def test_a_change_between_verification_and_finalization_refuses(
    hot: Path, lock_for: LockFor, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    lock = lock_for(hot)
    pending_without_journal(hot, lock, monkeypatch)
    authorization = approve_finalization(verify_pending_recovery(hot, lock=lock), lock=lock)
    if change == "project_time":
        info = hot.stat()
        os.utime(hot, ns=(info.st_atime_ns, info.st_mtime_ns + 1_000_000_000))
        reason = "state_changed"
    elif change == "project_bytes":
        info = hot.stat()
        data = bytearray(hot.read_bytes())
        data[-1] ^= 0xFF
        hot.write_bytes(bytes(data))
        os.utime(hot, ns=(info.st_atime_ns, info.st_mtime_ns))  # same time, other content
        reason = "state_changed"
    elif change == "marker":
        info = marker_of(hot).stat()
        os.utime(marker_of(hot), ns=(info.st_atime_ns, info.st_mtime_ns + 1_000_000_000))
        reason = "marker_changed"
    elif change == "journal":
        journal_of(hot).write_bytes(b"")
        reason = "journal_present"
    else:
        [preserved] = list(Path(f"{hot}.recovery").iterdir())
        (preserved / "manifest.json").rename(preserved / "manifest.moved")
        reason = "preservation_missing"
    refused(
        lambda: recovery.finalize_recovery(hot, lock=lock, authorization=authorization),
        ErrorCode.RECOVERY_REFUSED,
        reason,
    )
    assert marker_of(hot).exists()
    refused(lambda: open_project(hot, lock=lock), ErrorCode.RECOVERY_REQUIRED)


# --- Stage 4.3e: fail-closed SQLite runtime guard (ADR-004 *Recovery runtime policy*) ------------------------------

VALIDATED: Final = connection.SqliteRuntime(
    "3.53.4",
    "2026-07-24 19:02:57 bf7c7f30031888f4e796e429ab3978879485813aaca6f641c7b33e4e09459bcc",
    "5e6e32ec78c079faee298e32450347df3d69523d22f4f5eb1d7c1d0ce4f90d9e",
)
#: The earlier runtime: Python 3.14.7's SQLite 3.50.4, without the 2026-06-24 super-journal fix.
SQLITE_3_50_4: Final = connection.SqliteRuntime(
    "3.50.4",
    "2025-07-30 19:33:53 4d8adfb30e03f9cf27f800a2c1ba3c48fb4ca1b08b0f5ed59a4d5ecbf45e20a3",
    "637f91ad09bf05d47993aa7f5ca61fc8d6886b9fe74a01127c64295d717cd09e",
)
UNVALIDATED: Final = {
    "sqlite_3_50_4": SQLITE_3_50_4,
    "unknown_source_id": replace(VALIDATED, source_id="2026-07-24 19:02:57 " + "0" * 64),
    "altered_compile_options": replace(VALIDATED, compile_options_sha256="f" * 64),
    "version_only": replace(SQLITE_3_50_4, version="3.53.4"),
}


def test_the_running_sqlite_is_the_validated_runtime(hot: Path, lock_for: LockFor) -> None:
    """Positive path on the actual runtime: the identity is read from the loaded library, not from a constant."""
    runtime = connection.loaded_sqlite_runtime()
    assert runtime == VALIDATED and runtime.version == sqlite3.sqlite_version
    assert connection.recovery_runtime_validated()
    connection.require_validated_recovery_runtime()  # does not raise
    assert inspect_journal(hot, lock=lock_for(hot)).runtime_validated is True


@pytest.mark.parametrize("runtime", sorted(UNVALIDATED))
def test_an_unvalidated_runtime_refuses_recovery_before_any_change(
    hot: Path, lock_for: LockFor, monkeypatch: pytest.MonkeyPatch, runtime: str
) -> None:
    lock = lock_for(hot)
    authorization = approved(hot, lock)
    before = (pair(hot), hot.stat().st_mtime_ns, journal_of(hot).stat().st_mtime_ns)
    monkeypatch.setattr(connection, "_runtime_identity", lambda: UNVALIDATED[runtime])
    assert inspect_journal(hot, lock=lock).runtime_validated is False  # inspection stays read-only and available
    refused(
        lambda: recover_project(hot, lock=lock, authorization=authorization),
        ErrorCode.RECOVERY_REFUSED,
        "sqlite_runtime_unvalidated",
    )
    refused(lambda: connection.run_recovery_rollback(hot), ErrorCode.RECOVERY_REFUSED, "sqlite_runtime_unvalidated")
    assert (pair(hot), hot.stat().st_mtime_ns, journal_of(hot).stat().st_mtime_ns) == before
    assert not Path(f"{hot}.recovery").exists() and not marker_of(hot).exists()
    monkeypatch.undo()
    # Nothing was consumed: on the validated runtime the same authorization still recovers.
    assert recover_project(hot, lock=lock, authorization=authorization).status is RecoveryStatus.RECOVERED


def test_an_unreadable_runtime_identity_refuses(hot: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken() -> connection.SqliteRuntime:
        raise sqlite3.OperationalError("injected")

    monkeypatch.setattr(connection, "_runtime_identity", broken)
    assert connection.recovery_runtime_validated() is False
    before = pair(hot)
    refused(lambda: connection.run_recovery_rollback(hot), ErrorCode.RECOVERY_REFUSED, "sqlite_runtime_unvalidated")
    assert pair(hot) == before


def test_the_allowlist_is_private_and_matches_adr_004() -> None:
    adr = (Path(__file__).resolve().parents[2] / "docs/decisions/ADR-004-persistence.md").read_text(encoding="utf-8")
    entries = connection._VALIDATED_RECOVERY_RUNTIMES
    assert isinstance(entries, frozenset) and entries == {VALIDATED}
    for entry in entries:
        assert entry.version in adr and entry.source_id in adr and entry.compile_options_sha256 in adr
    import inspect as _inspect

    for function in (recover_project, connection.run_recovery_rollback, connection.require_validated_recovery_runtime):
        assert not any("runtime" in name for name in _inspect.signature(function).parameters)  # no override


def test_markers_errors_and_verifications_hold_no_content_or_paths(
    created_project: ProjectFactory, lock_for: LockFor, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = created_project(f"{SECRET_NAME}/{SECRET_NAME}.aspicio")
    crashed = crash_copy(path, path.with_name(f"{SECRET_NAME} pendiente.aspicio"))
    lock = lock_for(crashed)
    pending_without_journal(crashed, lock, monkeypatch)
    marker = marker_of(crashed).read_text(encoding="ascii")
    verification = verify_pending_recovery(crashed, lock=lock)
    error = refused(lambda: open_project(crashed, lock=lock), ErrorCode.RECOVERY_REQUIRED)
    rendered = " ".join([marker, repr(verification), str(error), repr(error), repr(dict(error.detail))])
    for secret in (SECRET_NAME, SECRET_AUTHOR, str(tmp_path), "pendiente", "Entrevistas", os.getlogin()):
        assert secret not in rendered


# --- Stage 4.3c: complete verification of the forensic evidence ------------------------------------------------


def preserved_folder(path: Path) -> Path:
    """The one forensic preservation (a set-aside folder of an inert-journal resolution is not one)."""
    [folder] = [p for p in Path(f"{path}.recovery").iterdir() if recovery_marker.is_preservation_name(p.name)]
    return folder


def snapshot(folder: Path) -> dict[str, tuple[str, int]]:
    return {p.name: (sha(p), p.stat().st_mtime_ns) for p in folder.iterdir() if p.is_file()}


def flip_byte_same_size(path: Path, offset: int = 0) -> None:
    """Change one byte, keep the size and the modification time: only a recomputed digest can see it."""
    info = path.stat()
    data = bytearray(path.read_bytes())
    data[offset] ^= 0xFF
    path.write_bytes(bytes(data))
    os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))


def rewrite_manifest(folder: Path, change: Callable[[dict[str, object]], None]) -> None:
    manifest = json.loads((folder / "manifest.json").read_text(encoding="ascii"))
    change(manifest)
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="ascii")


def _set(entry: str, key: str, value: object) -> Callable[[dict[str, object]], None]:
    def change(manifest: dict[str, object]) -> None:
        record = manifest[entry]
        assert isinstance(record, dict)
        record[key] = value

    return change


TAMPERING: Final[dict[str, tuple[str, Callable[[Path], object]]]] = {
    "database_same_size": ("preservation_mismatch", lambda f: flip_byte_same_size(f / "database.bin", 100)),
    "journal_same_size": ("preservation_mismatch", lambda f: flip_byte_same_size(f / "journal.bin", 100)),
    "database_truncated": ("preservation_mismatch", lambda f: os.truncate(f / "database.bin", 4096)),
    "journal_truncated": ("preservation_mismatch", lambda f: os.truncate(f / "journal.bin", 0)),
    "database_missing": ("preservation_missing", lambda f: os.remove(f / "database.bin")),
    "journal_missing": ("preservation_missing", lambda f: os.remove(f / "journal.bin")),
    "manifest_missing": ("preservation_missing", lambda f: os.remove(f / "manifest.json")),
    "folder_missing": ("preservation_missing", lambda f: f.rename(f.with_name("movido"))),
    "manifest_not_json": ("preservation_manifest_invalid", lambda f: (f / "manifest.json").write_bytes(b"{no")),
    "manifest_extra_key": (
        "preservation_manifest_invalid",
        lambda f: rewrite_manifest(f, lambda m: m.update(extra=True)),
    ),
    "manifest_not_forensic": (
        "preservation_manifest_invalid",
        lambda f: rewrite_manifest(f, lambda m: m.update(not_a_backup=False)),
    ),
    "manifest_bad_digest_form": (
        "preservation_manifest_invalid",
        lambda f: rewrite_manifest(f, _set("journal", "sha256", "XYZ")),
    ),
    "manifest_other_digest": (
        "preservation_mismatch",
        lambda f: rewrite_manifest(f, _set("database", "sha256", "0" * 64)),
    ),
    "manifest_other_size": ("preservation_mismatch", lambda f: rewrite_manifest(f, _set("journal", "size", 1))),
    "extra_file": ("preservation_inconsistent", lambda f: (f / "otro.bin").write_bytes(b"")),
    "hard_link": ("preservation_unsafe", lambda f: os.link(f / "database.bin", f.parent.parent / "enlace.bin")),
}


@pytest.mark.parametrize("tampering", sorted(TAMPERING))
def test_tampered_evidence_refuses_later_verification_and_is_left_alone(
    hot: Path, lock_for: LockFor, monkeypatch: pytest.MonkeyPatch, tampering: str
) -> None:
    lock = lock_for(hot)
    pending_without_journal(hot, lock, monkeypatch)
    folder = preserved_folder(hot)
    reason, tamper = TAMPERING[tampering]
    tamper(folder)
    recovery_folder = Path(f"{hot}.recovery")
    before = {p.name: snapshot(p) for p in recovery_folder.iterdir() if p.is_dir()}
    refused(lambda: verify_pending_recovery(hot, lock=lock), ErrorCode.RECOVERY_REFUSED, reason)
    assert {p.name: snapshot(p) for p in recovery_folder.iterdir() if p.is_dir()} == before  # never changed
    assert marker_of(hot).exists()
    refused(lambda: open_project(hot, lock=lock), ErrorCode.RECOVERY_REQUIRED, "recovery_pending")


def test_a_junction_as_preservation_folder_is_unsafe(
    hot: Path, lock_for: LockFor, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import _winapi

    lock = lock_for(hot)
    pending_without_journal(hot, lock, monkeypatch)
    folder = preserved_folder(hot)
    elsewhere = tmp_path / "otro-sitio"
    folder.rename(elsewhere)
    _winapi.CreateJunction(str(elsewhere), str(folder))
    refused(lambda: verify_pending_recovery(hot, lock=lock), ErrorCode.RECOVERY_REFUSED, "preservation_unsafe")
    assert sorted(p.name for p in elsewhere.iterdir()) == ["database.bin", "journal.bin", "manifest.json"]


def test_evidence_held_by_a_writer_is_unreadable(hot: Path, lock_for: LockFor, monkeypatch: pytest.MonkeyPatch) -> None:
    lock = lock_for(hot)
    pending_without_journal(hot, lock, monkeypatch)
    with open(preserved_folder(hot) / "journal.bin", "r+b"):  # another handle with write access
        refused(lambda: verify_pending_recovery(hot, lock=lock), ErrorCode.RECOVERY_REFUSED, "preservation_unreadable")
    assert finalize(hot, lock).status is PendingStatus.VERIFIED  # once released, the intact evidence verifies


@pytest.mark.parametrize("stage", ["before_approval", "before_finalization"])
@pytest.mark.parametrize("change", ["same_size", "consistent_forgery"])
def test_evidence_changed_after_verification_refuses(
    hot: Path, lock_for: LockFor, monkeypatch: pytest.MonkeyPatch, stage: str, change: str
) -> None:
    lock = lock_for(hot)
    pending_without_journal(hot, lock, monkeypatch)
    folder = preserved_folder(hot)
    verification = verify_pending_recovery(hot, lock=lock)
    authorization = approve_finalization(verification, lock=lock) if stage == "before_finalization" else None

    def tamper() -> None:
        flip_byte_same_size(folder / "journal.bin", 100)
        if change == "consistent_forgery":  # the manifest rewritten to agree with the changed copy
            rewrite_manifest(folder, _set("journal", "sha256", sha(folder / "journal.bin")))

    tamper()
    if authorization is None:
        refused(
            lambda: approve_finalization(verification, lock=lock), ErrorCode.RECOVERY_REFUSED, "preservation_changed"
        )
    else:
        error = refused(
            lambda: recovery.finalize_recovery(hot, lock=lock, authorization=authorization),
            ErrorCode.RECOVERY_REFUSED,
        )  # re-hashing sees a same-size change against the manifest; a consistent forgery against the bound record
        expected = "preservation_mismatch" if change == "same_size" else "preservation_changed"
        assert error.detail["reason"] == expected
    assert marker_of(hot).exists()
    refused(lambda: open_project(hot, lock=lock), ErrorCode.RECOVERY_REQUIRED, "recovery_pending")


def test_limit_a_consistent_forgery_before_any_verification_is_not_detectable(
    hot: Path, lock_for: LockFor, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Documented limit: the manifest is the only persistent record of the preserved digests. Copies and manifest
    rewritten together before the first verification verify; only later changes are caught by the bound evidence."""
    lock = lock_for(hot)
    pending_without_journal(hot, lock, monkeypatch)
    folder = preserved_folder(hot)
    flip_byte_same_size(folder / "journal.bin", 100)
    rewrite_manifest(folder, _set("journal", "sha256", sha(folder / "journal.bin")))
    assert verify_pending_recovery(hot, lock=lock).status is PendingStatus.VERIFIED


def test_recovery_keeps_its_marker_if_its_own_evidence_changed(
    hot: Path, lock_for: LockFor, monkeypatch: pytest.MonkeyPatch
) -> None:
    lock = lock_for(hot)
    real = connection.run_recovery_rollback

    def rollback_then_evidence_changes(path: Path) -> None:
        real(path)
        flip_byte_same_size(preserved_folder(path) / "journal.bin", 100)

    monkeypatch.setattr(recovery, "run_recovery_rollback", rollback_then_evidence_changes)
    outcome = recover_project(hot, lock=lock, authorization=approved(hot, lock))
    assert (outcome.status, outcome.reason, outcome.marker, outcome.provenance) == (
        RecoveryStatus.ATTEMPTED_NOT_VERIFIED,  # Stage 4.3d: never RECOVERED with unverified evidence
        "preservation_unverified",
        "retained",
        "this_recovery",
    )
    refused(lambda: open_project(hot, lock=lock), ErrorCode.RECOVERY_REQUIRED, "recovery_pending")
    monkeypatch.undo()
    refused(lambda: verify_pending_recovery(hot, lock=lock), ErrorCode.RECOVERY_REFUSED, "preservation_mismatch")


# --- Stage 4.3d: RECOVERED means every verification and finalization step succeeded ------------------------------


@pytest.mark.parametrize("failure", ["none", "evidence", "evidence_raises", "removal"])
def test_recovered_only_when_evidence_and_finalization_succeed(
    hot: Path, lock_for: LockFor, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    lock = lock_for(hot)
    database_before, journal_before = pair(hot)
    if failure == "evidence":
        monkeypatch.setattr(recovery, "_evidence_matches", lambda project, preservation: False)
    elif failure == "evidence_raises":
        monkeypatch.setattr(
            recovery, "_check_preservation", lambda project, name: _raise(StorageError(ErrorCode.IO_FAILURE))
        )
    elif failure == "removal":
        monkeypatch.setattr(recovery, "remove_marker", lambda project, expected: False)
    outcome = recover_project(hot, lock=lock, authorization=approved(hot, lock))
    folder = outcome.preservation.path
    assert sorted(p.name for p in folder.iterdir()) == ["database.bin", "journal.bin", "manifest.json"]
    assert (sha(folder / "database.bin"), sha(folder / "journal.bin")) == (database_before, journal_before)
    if failure == "none":
        assert (outcome.status, outcome.reason, outcome.marker) == (RecoveryStatus.RECOVERED, None, "removed")
        assert not marker_of(hot).exists()
        open_project(hot, lock=lock).close()
        return
    expected = "marker_removal_failed" if failure == "removal" else "preservation_unverified"
    assert (outcome.status, outcome.reason, outcome.marker) == (
        RecoveryStatus.ATTEMPTED_NOT_VERIFIED,
        expected,
        "retained",
    )
    assert marker_of(hot).exists()
    refused(lambda: open_project(hot, lock=lock), ErrorCode.RECOVERY_REQUIRED, "recovery_pending")


# --- Stage 4.4a-R2: inert-journal resolution (ADR-004 inert-journal amendment) ------------------------------------


def inert_copy(source: Path, target: Path, *statements: str) -> Path:
    """``target`` (+ journal) = what a writer killed before COMMIT leaves when no page spilled: the journal header
    is still zero (never synced), SQLite reports it not hot, and the project file is its last committed state."""
    conn = sqlite3.connect(source, autocommit=True)
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("UPDATE project_info SET description = 'cambio sin confirmar'")
        for statement in statements:
            conn.execute(statement)
        assert journal_of(source).exists(), "the fixture needs a rollback journal"
        shutil.copyfile(source, target)
        shutil.copyfile(journal_of(source), journal_of(target))
        conn.execute("ROLLBACK")
    finally:
        conn.close()
    assert journal_of(target).read_bytes()[:8] == b"\x00" * 8 and probe_hot_journal(target)[0] == "not_hot"
    return target


@pytest.fixture
def inert(original: Path) -> Path:
    return inert_copy(original, original.with_name("inerte.aspicio"))


def inert_approved(path: Path, lock: ProjectLock) -> recovery.InertResolutionAuthorization:
    inspection = inspect_journal(path, lock=lock)
    assert inspection.state is JournalState.INERT_JOURNAL, inspection
    return recovery.approve_inert_resolution(inspection, lock=lock)


def aside_of(outcome: recovery.InertResolutionOutcome, project: Path) -> Path:
    return recovery.set_aside_path(project, outcome.preservation.folder_name)


def test_an_inert_journal_is_set_aside_after_preservation_and_full_verification(
    inert: Path, original: Path, lock_for: LockFor
) -> None:
    lock = lock_for(inert)
    database_before, journal_before = pair(inert)
    journal_identity = journal_of(inert).stat().st_ino
    refused(lambda: open_project(inert, lock=lock), ErrorCode.RECOVERY_REQUIRED, "rollback_journal_present")
    outcome = recovery.resolve_inert_journal(inert, lock=lock, authorization=inert_approved(inert, lock))
    assert (outcome.status, outcome.reason, outcome.marker, outcome.journal_set_aside) == (
        recovery.InertResolutionStatus.SET_ASIDE,
        None,
        "removed",
        True,
    )
    assert outcome.status.value == "inert_journal_set_aside" and type(outcome) is recovery.InertResolutionOutcome
    assert (outcome.committed_version, outcome.migration_required) == (V_BASE, False)
    assert not journal_of(inert).exists() and not marker_of(inert).exists()
    aside = aside_of(outcome, inert)
    assert sha(aside) == journal_before and aside.stat().st_ino == journal_identity  # moved, never rewritten
    assert sha(inert) == database_before == sha(original)  # the project file was never touched
    folder = outcome.preservation.path
    assert (sha(folder / "database.bin"), sha(folder / "journal.bin")) == (database_before, journal_before)
    manifest = json.loads((folder / "manifest.json").read_text(encoding="ascii"))
    assert manifest["probe"] == "SQLITE_OK" and manifest["not_a_backup"] is True
    store = open_project(inert, lock=lock)  # normal opening restored only now
    try:
        report = check_full(store)
    finally:
        store.close()
    assert report.complete and report.is_sound and not report.violations


def test_an_inert_journal_during_a_migration_step_keeps_the_committed_version(
    original: Path, lock_for: LockFor, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry = chain(NEXT_STEP)
    crashed = inert_copy(
        original,
        original.with_name("migracion-inerte.aspicio"),
        PROBE_DDL,
        f"PRAGMA user_version = {V_A}",
    )
    lock = lock_for(crashed)
    outcome = recovery.resolve_inert_journal(
        crashed, lock=lock, authorization=inert_approved(crashed, lock), registry=registry
    )
    assert (outcome.status, outcome.committed_version, outcome.migration_required) == (
        recovery.InertResolutionStatus.SET_ASIDE,
        V_BASE,
        True,
    )
    monkeypatch.setattr(schema, "CURRENT_SCHEMA_VERSION", V_A)
    refused(lambda: open_project(crashed, lock=lock), ErrorCode.MIGRATION_REQUIRED)  # never migrated implicitly


def test_a_zeroed_journal_beside_a_damaged_project_is_set_aside_but_never_certified(
    original: Path, lock_for: LockFor
) -> None:
    damaged = inert_copy(original, original.with_name("inerte-danado.aspicio"))
    conn = sqlite3.connect(f"file:{damaged.as_posix()}?mode=ro", uri=True)
    try:
        root, size = conn.execute(
            "SELECT rootpage, (SELECT * FROM pragma_page_size) FROM sqlite_schema WHERE name = 'author'"
        ).fetchone()
    finally:
        conn.close()
    data = bytearray(damaged.read_bytes())
    data[(root - 1) * size] = 0x00
    damaged.write_bytes(bytes(data))
    lock = lock_for(damaged)
    outcome = recovery.resolve_inert_journal(damaged, lock=lock, authorization=inert_approved(damaged, lock))
    assert outcome.status is recovery.InertResolutionStatus.NOT_VERIFIED and outcome.marker == "retained"
    assert outcome.reason in {"open_refused", "integrity_check", "unreadable"} and outcome.journal_set_aside
    assert sha(damaged) == sha256_hex(bytes(data))  # nothing restored or rewritten
    refused(lambda: open_project(damaged, lock=lock), ErrorCode.RECOVERY_REQUIRED, "recovery_pending")
    verification = verify_pending_recovery(damaged, lock=lock)
    assert verification.status is PendingStatus.NOT_VERIFIED and verification.marker_kind == "inert_resolution_pending"
    refused(lambda: approve_finalization(verification, lock=lock), ErrorCode.RECOVERY_REFUSED, "not_verified")
    assert aside_of(outcome, damaged).exists() and outcome.preservation.path.exists()


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def test_hot_and_inert_procedures_never_accept_each_other(hot: Path, inert: Path, lock_for: LockFor) -> None:
    hot_lock, inert_lock = lock_for(hot), lock_for(inert)
    hot_inspection = inspect_journal(hot, lock=hot_lock)
    refused(
        lambda: recovery.approve_inert_resolution(hot_inspection, lock=hot_lock),
        ErrorCode.RECOVERY_REFUSED,
        "not_inert",
    )
    inert_inspection = inspect_journal(inert, lock=inert_lock)
    refused(lambda: approve_recovery(inert_inspection, lock=inert_lock), ErrorCode.RECOVERY_REFUSED, "not_hot")
    hot_authorization = approved(hot, hot_lock)
    inert_authorization = recovery.approve_inert_resolution(inspect_journal(inert, lock=inert_lock), lock=inert_lock)
    refused(
        lambda: recovery.resolve_inert_journal(hot, lock=hot_lock, authorization=hot_authorization),  # type: ignore[arg-type]
        ErrorCode.RECOVERY_AUTHORIZATION_INVALID,
        "not_issued",
    )
    refused(
        lambda: recover_project(inert, lock=inert_lock, authorization=inert_authorization),  # type: ignore[arg-type]
        ErrorCode.RECOVERY_AUTHORIZATION_INVALID,
        "not_issued",
    )
    assert journal_of(hot).exists() and journal_of(inert).exists()


def test_inert_resolution_refuses_external_activity(
    inert: Path, lock_for: LockFor, monkeypatch: pytest.MonkeyPatch
) -> None:
    lock = lock_for(inert)
    reader = sqlite3.connect(inert, autocommit=True)
    try:
        reader.execute("BEGIN")
        reader.execute("SELECT count(*) FROM author").fetchall()  # a live SQLite reader holds SHARED
        inspection = inspect_journal(inert, lock=lock)
        assert inspection.state is JournalState.EXTERNAL_ACTIVITY
        refused(
            lambda: recovery.approve_inert_resolution(inspection, lock=lock), ErrorCode.RECOVERY_REFUSED, "not_inert"
        )
    finally:
        reader.execute("ROLLBACK")
        reader.close()
    before = pair(inert)
    authorization = inert_approved(inert, lock)
    monkeypatch.setattr(recovery, "try_hold_sqlite_lock_bytes", lambda fd: False)  # RESERVED/EXCLUSIVE appears now
    monkeypatch.setattr(recovery, "_sqlite_locks_free", lambda project: True)
    refused(
        lambda: recovery.resolve_inert_journal(inert, lock=lock, authorization=authorization),
        ErrorCode.RECOVERY_REFUSED,
        "sqlite_lock_held",
    )
    monkeypatch.undo()
    assert pair(inert) == before and not marker_of(inert).exists()
    authorization = inert_approved(inert, lock)
    with open(journal_of(inert), "rb"):  # another program holds the journal without sharing delete access
        refused(
            lambda: recovery.resolve_inert_journal(inert, lock=lock, authorization=authorization),
            ErrorCode.RECOVERY_REFUSED,
            "journal_in_use",
        )
    assert pair(inert) == before and not marker_of(inert).exists()


@pytest.mark.parametrize("change", ["journal_bytes", "journal_replaced", "project_bytes"])
def test_inert_resolution_refuses_changed_files(inert: Path, lock_for: LockFor, change: str) -> None:
    lock = lock_for(inert)
    authorization = inert_approved(inert, lock)
    if change == "journal_bytes":
        with open(journal_of(inert), "ab") as handle:
            handle.write(b"\x00")
    elif change == "journal_replaced":  # same bytes, another file object
        data = journal_of(inert).read_bytes()
        os.remove(journal_of(inert))
        journal_of(inert).write_bytes(data)
    else:
        changed = bytearray(inert.read_bytes())
        changed[-1] ^= 0xFF
        inert.write_bytes(bytes(changed))
    before = pair(inert)
    error = refused(
        lambda: recovery.resolve_inert_journal(inert, lock=lock, authorization=authorization),
        ErrorCode.RECOVERY_REFUSED,
    )
    assert error.detail["reason"] in {"state_changed", "not_inert"}
    assert pair(inert) == before and not marker_of(inert).exists()


def test_inert_approvals_are_genuine_and_single_use(inert: Path, original: Path, lock_for: LockFor) -> None:
    lock = lock_for(inert)
    inspection = inspect_journal(inert, lock=lock)
    authorization = recovery.approve_inert_resolution(inspection, lock=lock)
    refused(
        lambda: recovery.approve_inert_resolution(inspection, lock=lock),
        ErrorCode.RECOVERY_AUTHORIZATION_INVALID,
        "already_approved",
    )
    for fake in (replace(authorization), object.__new__(recovery.InertResolutionAuthorization), None, "token"):
        refused(
            lambda fake=fake: recovery.resolve_inert_journal(inert, lock=lock, authorization=fake),  # type: ignore[misc]
            ErrorCode.RECOVERY_AUTHORIZATION_INVALID,
            "not_issued",
        )
    refused(
        lambda: recovery.resolve_inert_journal(original, lock=lock_for(original), authorization=authorization),
        ErrorCode.RECOVERY_AUTHORIZATION_INVALID,
        "other_project_or_lock",
    )
    refused(
        lambda: recovery.resolve_inert_journal(inert, lock=lock, authorization=authorization),
        ErrorCode.RECOVERY_AUTHORIZATION_INVALID,
        "already_used",
    )
    assert journal_of(inert).exists() and not marker_of(inert).exists()


def test_inert_failure_before_marker_publication_moves_nothing(
    inert: Path, lock_for: LockFor, monkeypatch: pytest.MonkeyPatch
) -> None:
    lock = lock_for(inert)
    authorization = inert_approved(inert, lock)
    before = pair(inert)
    injected = StorageError(ErrorCode.IO_FAILURE, detail={"reason": "injected"})
    monkeypatch.setattr(recovery, "publish_marker", lambda *args: _raise(injected))
    moves: list[object] = []
    monkeypatch.setattr(recovery, "rename_open_file_no_replace", lambda *args: moves.append(args))
    refused(
        lambda: recovery.resolve_inert_journal(inert, lock=lock, authorization=authorization),
        ErrorCode.RECOVERY_REFUSED,
        "marker_publication_failed",
    )
    assert moves == [] and pair(inert) == before and not marker_of(inert).exists()
    assert preserved_folder(inert).exists()  # the completed preservation is kept
    refused(lambda: open_project(inert, lock=lock), ErrorCode.RECOVERY_REQUIRED, "rollback_journal_present")


@pytest.mark.parametrize("failure", ["rename_fails", "set_aside_folder_exists"])
def test_inert_relocation_failure_keeps_the_marker_and_the_journal(
    inert: Path, lock_for: LockFor, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    lock = lock_for(inert)
    authorization = inert_approved(inert, lock)
    before = pair(inert)
    if failure == "rename_fails":
        monkeypatch.setattr(recovery, "rename_open_file_no_replace", lambda fd, target: _raise(OSError("injected")))
    else:
        real_mkdir = os.mkdir

        def mkdir_taken(path: object, *args: object) -> None:
            if str(path).endswith(".partial") is False and recovery.SET_ASIDE_PREFIX in str(path):
                real_mkdir(path)  # type: ignore[arg-type]  # somebody created it first
            real_mkdir(path)  # type: ignore[arg-type]

        monkeypatch.setattr(os, "mkdir", mkdir_taken)
    outcome = recovery.resolve_inert_journal(inert, lock=lock, authorization=authorization)
    monkeypatch.undo()
    assert (outcome.status, outcome.reason, outcome.journal_set_aside, outcome.marker) == (
        recovery.InertResolutionStatus.NOT_VERIFIED,
        "relocation_failed",
        False,
        "retained",
    )
    assert pair(inert) == before and marker_of(inert).exists()  # the journal stays where it was, untouched
    refused(lambda: open_project(inert, lock=lock), ErrorCode.RECOVERY_REQUIRED, "recovery_pending")
    refused(lambda: verify_pending_recovery(inert, lock=lock), ErrorCode.RECOVERY_REFUSED, "journal_present")
    assert inspect_journal(inert, lock=lock).reason == "recovery_pending"  # never resumed silently


def test_inert_verification_failure_keeps_the_marker_until_a_fresh_finalization(
    inert: Path, lock_for: LockFor, monkeypatch: pytest.MonkeyPatch
) -> None:
    lock = lock_for(inert)
    authorization = inert_approved(inert, lock)
    monkeypatch.setattr(
        recovery,
        "open_pending_for_verification",
        lambda *args, **kwargs: _raise(StorageError(ErrorCode.IO_FAILURE, detail={"reason": "injected"})),
    )
    outcome = recovery.resolve_inert_journal(inert, lock=lock, authorization=authorization)
    monkeypatch.undo()
    assert (outcome.status, outcome.reason, outcome.journal_set_aside, outcome.marker) == (
        recovery.InertResolutionStatus.NOT_VERIFIED,
        "open_refused",
        True,
        "retained",
    )
    assert not journal_of(inert).exists() and marker_of(inert).exists()
    refused(lambda: open_project(inert, lock=lock), ErrorCode.RECOVERY_REQUIRED, "recovery_pending")
    refused(lambda: migrate_project(inert, lock=lock), ErrorCode.RECOVERY_REQUIRED, "recovery_pending")
    lock.__exit__(None, None, None)
    lock = lock_for(inert)  # a new session: still blocked
    refused(lambda: open_project(inert, lock=lock), ErrorCode.RECOVERY_REQUIRED, "recovery_pending")
    verification = finalize(inert, lock)
    assert verification.marker_kind == "inert_resolution_pending"
    open_project(inert, lock=lock).close()
    assert aside_of(outcome, inert).exists() and outcome.preservation.path.exists()  # evidence never deleted


@pytest.mark.parametrize(
    ("name", "after_real", "journal_moved"),
    [("rename_open_file_no_replace", False, False), ("open_pending_for_verification", False, True),
     ("_finalize_marker", False, True)],
    ids=["before_move", "after_move_before_verification", "after_verification_before_finalization"],
)  # fmt: skip
def test_an_interrupted_inert_resolution_stays_blocked(
    inert: Path,
    lock_for: LockFor,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    after_real: bool,
    journal_moved: bool,
) -> None:
    lock = lock_for(inert)
    authorization = inert_approved(inert, lock)
    with monkeypatch.context() as patch:
        crash_at(patch, name, after_real=after_real)
        with pytest.raises(_Crash):
            recovery.resolve_inert_journal(inert, lock=lock, authorization=authorization)
    assert marker_of(inert).exists() and journal_of(inert).exists() is not journal_moved
    lock.__exit__(None, None, None)
    lock = lock_for(inert)
    refused(lambda: open_project(inert, lock=lock), ErrorCode.RECOVERY_REQUIRED, "recovery_pending")
    if not journal_moved:
        refused(lambda: verify_pending_recovery(inert, lock=lock), ErrorCode.RECOVERY_REFUSED, "journal_present")
        return
    assert finalize(inert, lock).marker_kind == "inert_resolution_pending"
    open_project(inert, lock=lock).close()


@pytest.mark.parametrize("damage", ["preserved_journal", "set_aside_missing", "set_aside_changed"])
def test_inert_finalization_requires_intact_evidence(
    inert: Path, lock_for: LockFor, monkeypatch: pytest.MonkeyPatch, damage: str
) -> None:
    lock = lock_for(inert)
    authorization = inert_approved(inert, lock)
    with monkeypatch.context() as patch:
        crash_at(patch, "open_pending_for_verification")
        with pytest.raises(_Crash):
            recovery.resolve_inert_journal(inert, lock=lock, authorization=authorization)
    folder = preserved_folder(inert)
    aside = recovery.set_aside_path(inert, folder.name)
    if damage == "preserved_journal":
        flip_byte_same_size(folder / "journal.bin", 0)
        reason = "preservation_mismatch"
    elif damage == "set_aside_missing":
        aside.rename(aside.with_name("movido"))
        reason = "set_aside_journal_missing"
    else:
        info = aside.stat()
        aside.write_bytes(aside.read_bytes()[:-1] + b"\x01")
        os.utime(aside, ns=(info.st_atime_ns, info.st_mtime_ns))
        reason = "set_aside_journal_mismatch"
    refused(lambda: verify_pending_recovery(inert, lock=lock), ErrorCode.RECOVERY_REFUSED, reason)
    assert marker_of(inert).exists() and folder.exists()


def test_inert_resolution_holds_no_content_or_paths(
    created_project: ProjectFactory, lock_for: LockFor, tmp_path: Path
) -> None:
    path = created_project(f"{SECRET_NAME}/{SECRET_NAME}.aspicio")
    crashed = inert_copy(path, path.with_name(f"{SECRET_NAME} inerte.aspicio"))
    lock = lock_for(crashed)
    outcome = recovery.resolve_inert_journal(crashed, lock=lock, authorization=inert_approved(crashed, lock))
    other = inert_copy(path, path.with_name(f"{SECRET_NAME} otro.aspicio"))
    other_lock = lock_for(other)
    authorization = inert_approved(other, other_lock)
    with open(journal_of(other), "ab") as handle:
        handle.write(b"\x00")
    error = refused(
        lambda: recovery.resolve_inert_journal(other, lock=other_lock, authorization=authorization),
        ErrorCode.RECOVERY_REFUSED,
    )
    manifest = (outcome.preservation.path / "manifest.json").read_text(encoding="ascii")
    rendered = " ".join([repr(outcome), manifest, str(error), repr(error), repr(dict(error.detail))])
    for secret in (SECRET_NAME, SECRET_AUTHOR, str(tmp_path), "inerte", "Entrevistas", os.getlogin()):
        assert secret not in rendered
