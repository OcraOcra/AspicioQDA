"""``ProjectSession.assess_migration`` and ``ProjectSession.migrate_and_open`` (Stage A7.2c), on synthetic v1 projects.

The migration engine itself is tested in ``tests/storage``; here the session around it: lock lifecycle, refusal kinds,
the failures after the commit, revalidation after consent and content-free results. No researcher project is used.
"""

import sqlite3
from pathlib import Path
from typing import Any

import pytest
from tests.storage.migration_support import create_v1_project, create_v2_project
from tests.storage.test_schema_v2 import (
    ATTR_NUMBER,
    DOC1,
    DOC2,
    V1_TABLES,
    V2_TABLES,
    fill_documents,
    fill_groups_and_values,
    table_rows,
)

from aspicioqda.app import session as session_module
from aspicioqda.app.queries import list_documents
from aspicioqda.app.session import (
    BackupOutcome,
    MigrationOffer,
    ProjectSession,
    RefusalKind,
    SessionOpened,
    SessionRefusal,
    SessionRefused,
    migration_refusal_for,
)
from aspicioqda.domain.errors import ErrorCode, InternalError, StorageError
from aspicioqda.domain.ids import AuthorId, ProjectId
from aspicioqda.domain.records import Author, ProjectInfo, Timestamp
from aspicioqda.storage import migrations
from aspicioqda.storage.backup import BackupPurpose, inspect_backups
from aspicioqda.storage.header import read_header
from aspicioqda.storage.integrity import EntityKind, IntegrityReport, Violation, ViolationCode
from aspicioqda.storage.locking import acquire_project_lock
from aspicioqda.storage.migrations import MigrationRegistry

AUTHOR = AuthorId("0b4f6c1e-2d3a-4b5c-8d9e-0f1a2b3c4d5e")
STAMP = Timestamp("2026-11-04T09:15:00.250Z")
SECRET_NAME = "Entrevistas confidenciales Participante 7"


def make_v1(path: Path, name: str = SECRET_NAME) -> Path:
    info = ProjectInfo(ProjectId("6b0f2c7e-8d9a-4b12-a354-6f708192a3b4"), name, "", STAMP, AUTHOR, STAMP, AUTHOR)
    lock = acquire_project_lock(path, retry_seconds=0)
    try:
        create_v1_project(path, info, Author(AUTHOR, "Investigadora Secreta Rojas"), lock=lock).close()
        fill_documents(path, lock, 1)
    finally:
        lock.release()
    return path


def sql(path: Path, *statements: str) -> None:
    conn = sqlite3.connect(path, autocommit=True)
    try:
        for statement in statements:
            conn.execute(statement)
    finally:
        conn.close()


def lock_is_free(path: Path) -> bool:
    with acquire_project_lock(path, retry_seconds=0):
        return True


def opened(result: Any) -> SessionOpened:
    assert isinstance(result, SessionOpened), result
    return result


def refused(result: Any) -> SessionRefusal:
    assert isinstance(result, SessionRefused), result
    return result.refusal


def backups(path: Path) -> list[Any]:
    with acquire_project_lock(path, retry_seconds=0) as lock:
        return [e.record for e in inspect_backups(path, lock=lock).backups if e.record is not None]


def make_v2(path: Path, name: str = SECRET_NAME) -> Path:
    info = ProjectInfo(ProjectId("6b0f2c7e-8d9a-4b12-a354-6f708192a3b4"), name, "", STAMP, AUTHOR, STAMP, AUTHOR)
    lock = acquire_project_lock(path, retry_seconds=0)
    try:
        create_v2_project(path, info, Author(AUTHOR, "Investigadora Secreta Rojas"), lock=lock).close()
        fill_documents(path, lock, 2)
    finally:
        lock.release()
    fill_groups_and_values(path)
    return path


@pytest.fixture
def v1(tmp_path: Path) -> Path:
    return make_v1(tmp_path / "antiguo.aspicio")


@pytest.fixture
def v2(tmp_path: Path) -> Path:
    return make_v2(tmp_path / "antiguo_v2.aspicio")


# --- assessment: read-only ------------------------------------------------------------------------------------------


def test_assessing_a_v1_project_changes_nothing(v1: Path) -> None:
    before = v1.read_bytes()
    offer = ProjectSession.assess_migration(v1)
    assert offer == MigrationOffer(1, 3)
    assert v1.read_bytes() == before and not Path(f"{v1}.backups").exists()  # no write, no backup
    assert lock_is_free(v1)  # the lock was released


def test_assessing_a_v2_project_changes_nothing(v2: Path) -> None:
    before = v2.read_bytes()
    offer = ProjectSession.assess_migration(v2)
    assert offer == MigrationOffer(2, 3)
    assert v2.read_bytes() == before and not Path(f"{v2}.backups").exists()
    assert lock_is_free(v2)


def test_assessing_a_current_project_reports_nothing_to_migrate(tmp_path: Path) -> None:
    path = tmp_path / "actual.aspicio"
    opened(ProjectSession.create(path, project_name="p", author_name="a")).session.close()
    assert ProjectSession.assess_migration(path) == MigrationOffer(3, 3)


@pytest.mark.parametrize(
    ("damage", "kind"),
    [
        ("UPDATE source_revision SET original_sha256 = '" + "0" * 64 + "'", RefusalKind.DAMAGED),  # invalid v1 data
        ("PRAGMA user_version = 4", RefusalKind.FUTURE_VERSION),
        ("CREATE TABLE extra (x TEXT)", RefusalKind.DAMAGED),  # not the schema v1 says it has
    ],
    ids=["invalid-source", "future", "schema"],
)
def test_a_project_that_cannot_be_migrated_is_not_offered(v1: Path, damage: str, kind: RefusalKind) -> None:
    sql(v1, damage)
    before = v1.read_bytes()
    refusal = ProjectSession.assess_migration(v1)
    assert isinstance(refusal, SessionRefusal) and refusal.kind is kind
    assert v1.read_bytes() == before and not Path(f"{v1}.backups").exists() and lock_is_free(v1)


def test_assessment_refuses_a_project_that_needs_recovery_and_one_in_use(v1: Path) -> None:
    Path(f"{v1}-journal").write_bytes(b"")
    refusal = ProjectSession.assess_migration(v1)
    assert isinstance(refusal, SessionRefusal) and refusal.kind is RefusalKind.RECOVERY_REQUIRED
    Path(f"{v1}-journal").unlink()
    with acquire_project_lock(v1, retry_seconds=0):  # somebody else (here: this process) has it open
        busy = ProjectSession.assess_migration(v1)
    assert isinstance(busy, SessionRefusal) and busy.kind is RefusalKind.LOCKED


# --- migrate and open: success --------------------------------------------------------------------------------------


def test_migrate_and_open_migrates_verifies_and_delivers_a_working_session(v1: Path) -> None:
    before = {table: table_rows(v1, table) for table in V1_TABLES}
    result = opened(ProjectSession.migrate_and_open(v1))
    session = result.session
    try:
        migration = result.migration
        assert migration is not None and (migration.from_version, migration.to_version) == (1, 3)
        assert migration.steps == ("document_groups_attributes", "memos")
        assert migration.backup_file_name is not None and "-migration-v1-" in migration.backup_file_name
        assert result.backup is BackupOutcome.CREATED and result.warnings == ()  # the protective v3 backup
        assert {d.document_id for d in list_documents(session)} == {DOC1, DOC2}  # the session works on the project
        assert session.project.name == SECRET_NAME
        assert not lock_is_free_while_open(v1)  # the lock is held until the session is closed
    finally:
        session.close()
    assert lock_is_free(v1) and read_header(v1).user_version == 3
    assert {table: table_rows(v1, table) for table in V1_TABLES} == before  # every v1 row byte for byte
    records = backups(v1)
    assert {r.purpose for r in records} == {BackupPurpose.MIGRATION, BackupPurpose.OPEN}
    (migration_backup,) = (r for r in records if r.purpose is BackupPurpose.MIGRATION)
    assert migration_backup.file_name == migration.backup_file_name and migration_backup.schema_version == 1


def test_migrate_and_open_migrates_a_v2_project_and_preserves_v1_and_v2_rows(v2: Path) -> None:
    before = {table: table_rows(v2, table) for table in (*V1_TABLES, *V2_TABLES)}
    result = opened(ProjectSession.migrate_and_open(v2))
    session = result.session
    try:
        migration = result.migration
        assert migration is not None and (migration.from_version, migration.to_version) == (2, 3)
        assert migration.steps == ("memos",)
        assert migration.backup_file_name is not None and "-migration-v2-" in migration.backup_file_name
        assert result.backup is BackupOutcome.CREATED and result.warnings == ()
        assert {d.document_id for d in list_documents(session)} == {DOC1, DOC2}
        assert not lock_is_free_while_open(v2)
    finally:
        session.close()
    assert lock_is_free(v2) and read_header(v2).user_version == 3
    assert {table: table_rows(v2, table) for table in (*V1_TABLES, *V2_TABLES)} == before
    records = backups(v2)
    assert {r.purpose for r in records} == {BackupPurpose.MIGRATION, BackupPurpose.OPEN}
    (migration_backup,) = (r for r in records if r.purpose is BackupPurpose.MIGRATION)
    assert migration_backup.file_name == migration.backup_file_name and migration_backup.schema_version == 2


def test_corrupt_v2_source_is_refused_in_assess_and_migrate(v2: Path) -> None:
    # Application-level v2 damage (caught by check_full_v2): refused as MIGRATION_PRECONDITION_FAILED.
    sql(
        v2, "UPDATE document_group SET name = CAST(x'ff' AS TEXT) WHERE rowid = (SELECT MIN(rowid) FROM document_group)"
    )
    before = v2.read_bytes()
    assessed = ProjectSession.assess_migration(v2)
    assert isinstance(assessed, SessionRefusal) and assessed.kind is RefusalKind.DAMAGED
    assert v2.read_bytes() == before and not Path(f"{v2}.backups").exists()
    refusal = refused(ProjectSession.migrate_and_open(v2))
    assert refusal.kind is RefusalKind.MIGRATION_FAILED and refusal.code == "MIGRATION_PRECONDITION_FAILED"
    assert v2.read_bytes() == before and read_header(v2).user_version == 2 and lock_is_free(v2)

    # Structural v2 CHECK damage (caught by integrity_check): refused as DATABASE_CORRUPT.
    sql(
        v2,
        "PRAGMA ignore_check_constraints = ON",
        f"UPDATE document_attribute_value SET value = '-0' WHERE attribute_id = '{ATTR_NUMBER}'",
    )
    before_check_damage = v2.read_bytes()
    refusal_corrupt = refused(ProjectSession.migrate_and_open(v2))
    assert refusal_corrupt.kind is RefusalKind.MIGRATION_FAILED and refusal_corrupt.code == "DATABASE_CORRUPT"
    assert v2.read_bytes() == before_check_damage and read_header(v2).user_version == 2 and lock_is_free(v2)


def lock_is_free_while_open(path: Path) -> bool:
    try:
        return lock_is_free(path)
    except Exception:
        return False


def test_migrating_again_opens_without_migrating(v1: Path) -> None:
    opened(ProjectSession.migrate_and_open(v1)).session.close()
    count = len(backups(v1))
    again = opened(ProjectSession.migrate_and_open(v1))  # e.g. another window migrated it meanwhile
    try:
        assert again.migration is None  # nothing was migrated and no migration backup was taken
    finally:
        again.session.close()
    assert len(backups(v1)) == count  # no new migration backup; the protective one of this state is reused


def test_ordinary_open_still_refuses_a_v1_project(v1: Path) -> None:
    before = v1.read_bytes()
    refusal = refused(ProjectSession.open(v1))
    assert refusal.kind is RefusalKind.MIGRATION_REQUIRED and v1.read_bytes() == before and lock_is_free(v1)


# --- migrate and open: refusals before any change -------------------------------------------------------------------


def test_an_invalid_source_is_refused_and_unchanged(v1: Path) -> None:
    sql(v1, "UPDATE source_revision SET original_sha256 = '" + "0" * 64 + "'")
    before = v1.read_bytes()
    refusal = refused(ProjectSession.migrate_and_open(v1))
    assert refusal.kind is RefusalKind.MIGRATION_FAILED and refusal.code == "MIGRATION_PRECONDITION_FAILED"
    assert refusal.reached_version is None
    assert v1.read_bytes() == before and lock_is_free(v1)
    assert len(backups(v1)) == 1  # the engine takes the backup first; it is kept


def test_a_failed_backup_is_refused_and_unchanged(v1: Path) -> None:
    Path(f"{v1}.backups").write_bytes(b"not a folder")
    before = v1.read_bytes()
    refusal = refused(ProjectSession.migrate_and_open(v1))
    assert refusal.kind is RefusalKind.MIGRATION_FAILED
    assert v1.read_bytes() == before and read_header(v1).user_version == 1 and lock_is_free(v1)


def test_a_recovery_that_must_come_first_keeps_its_own_kind(v1: Path) -> None:
    Path(f"{v1}-journal").write_bytes(b"")
    refusal = refused(ProjectSession.migrate_and_open(v1))
    assert refusal.kind is RefusalKind.RECOVERY_REQUIRED and read_header(v1).user_version == 1 and lock_is_free(v1)


def test_a_newer_version_and_a_busy_project_keep_their_kinds(v1: Path) -> None:
    with acquire_project_lock(v1, retry_seconds=0):
        assert refused(ProjectSession.migrate_and_open(v1)).kind is RefusalKind.LOCKED
    sql(v1, "PRAGMA user_version = 4")
    assert refused(ProjectSession.migrate_and_open(v1)).kind is RefusalKind.FUTURE_VERSION
    assert lock_is_free(v1)


def test_the_state_is_revalidated_after_consent(v1: Path) -> None:
    """The assessment is advisory: damage that appears between it and the migration is caught by the migration."""
    assert ProjectSession.assess_migration(v1) == MigrationOffer(1, 3)
    sql(v1, "UPDATE source_revision SET original_sha256 = '" + "0" * 64 + "'")
    before = v1.read_bytes()
    refusal = refused(ProjectSession.migrate_and_open(v1))
    assert refusal.kind is RefusalKind.MIGRATION_FAILED and v1.read_bytes() == before and lock_is_free(v1)


# --- migrate and open: failures after the migration started ---------------------------------------------------------


def test_a_fault_inside_the_step_rolls_back_and_is_reported_as_not_migrated(
    v1: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from aspicioqda.storage.transaction import WriteTransaction

    real_execute = WriteTransaction.execute

    def failing(self: WriteTransaction, text: str, parameters: tuple[Any, ...] = ()) -> int:
        if text.startswith("CREATE TABLE attribute "):
            raise StorageError(ErrorCode.IO_FAILURE, detail={"reason": "injected"})
        return real_execute(self, text, parameters)

    before = v1.read_bytes()
    monkeypatch.setattr(WriteTransaction, "execute", failing)
    refusal = refused(ProjectSession.migrate_and_open(v1))
    monkeypatch.undo()
    assert refusal.kind is RefusalKind.MIGRATION_FAILED and refusal.reached_version is None
    assert v1.read_bytes() == before and lock_is_free(v1)  # rolled back: exactly the v1 project


def test_a_fault_in_step_two_of_multi_step_migration_reports_reached_v2(
    v1: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from aspicioqda.storage.transaction import WriteTransaction

    real_execute = WriteTransaction.execute

    def failing(self: WriteTransaction, text: str, parameters: tuple[Any, ...] = ()) -> int:
        if text.startswith("CREATE TABLE memo "):
            raise StorageError(ErrorCode.IO_FAILURE, detail={"reason": "injected"})
        return real_execute(self, text, parameters)

    monkeypatch.setattr(WriteTransaction, "execute", failing)
    refusal = refused(ProjectSession.migrate_and_open(v1))
    monkeypatch.undo()
    assert refusal.kind is RefusalKind.MIGRATION_FAILED and refusal.reached_version == 2
    assert read_header(v1).user_version == 2 and lock_is_free(v1)
    # A follow-up migration completes 2 -> 3 cleanly.
    resumed = opened(ProjectSession.migrate_and_open(v1))
    try:
        assert resumed.migration is not None
        assert (resumed.migration.from_version, resumed.migration.to_version) == (2, 3)
        assert resumed.migration.steps == ("memos",)
    finally:
        resumed.session.close()


def test_a_check_that_fails_after_the_commit_is_reported_as_migrated_not_rolled_back(
    v1: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unsound(store: Any) -> IntegrityReport:
        return IntegrityReport(
            "full", (), (Violation(ViolationCode.TEXT_DIGEST_MISMATCH, EntityKind.SOURCE_REVISION),), True
        )

    registry = migrations.PRODUCTION_MIGRATIONS
    checks = dict(registry.source_checks)
    monkeypatch.setattr(
        migrations,
        "PRODUCTION_MIGRATIONS",
        MigrationRegistry(registry.migrations, source_checks=((1, checks[1]), (2, checks[2]), (3, unsound))),
    )
    refusal = refused(ProjectSession.migrate_and_open(v1))
    assert refusal.kind is RefusalKind.MIGRATED_UNVERIFIED
    assert refusal.code == "MIGRATION_VERIFICATION_FAILED" and refusal.reason == "post_migration_check"
    assert refusal.reached_version == 3  # the known state: the file IS at the new version
    assert refusal.backup_file_name is not None and "-migration-v1-" in refusal.backup_file_name
    assert read_header(v1).user_version == 3 and lock_is_free(v1)  # the unsafe session was closed
    assert any(r.file_name == refusal.backup_file_name for r in backups(v1))  # the original is kept, not restored


def test_an_incomplete_check_after_the_commit_is_not_accepted(v1: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    registry = migrations.PRODUCTION_MIGRATIONS
    checks = dict(registry.source_checks)
    monkeypatch.setattr(
        migrations,
        "PRODUCTION_MIGRATIONS",
        MigrationRegistry(
            registry.migrations,
            source_checks=(
                (1, checks[1]),
                (2, checks[2]),
                (3, lambda store: IntegrityReport("full", (), (), False)),
            ),
        ),
    )
    assert refused(ProjectSession.migrate_and_open(v1)).kind is RefusalKind.MIGRATED_UNVERIFIED


def test_a_checker_error_after_the_commit_is_reported_as_migrated(v1: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(store: Any) -> IntegrityReport:
        raise StorageError(ErrorCode.IO_FAILURE, detail={"reason": "injected"})

    registry = migrations.PRODUCTION_MIGRATIONS
    checks = dict(registry.source_checks)
    monkeypatch.setattr(
        migrations,
        "PRODUCTION_MIGRATIONS",
        MigrationRegistry(registry.migrations, source_checks=((1, checks[1]), (2, checks[2]), (3, broken))),
    )
    refusal = refused(ProjectSession.migrate_and_open(v1))
    assert (refusal.kind, refusal.code, refusal.reached_version) == (RefusalKind.MIGRATED_UNVERIFIED, "IO_FAILURE", 3)
    assert lock_is_free(v1)


def test_an_opening_that_fails_after_the_commit_is_reported_as_migrated(
    v1: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse_open(*args: Any, **kwargs: Any) -> Any:
        raise StorageError(ErrorCode.ACCESS_DENIED, detail={"reason": "injected"})

    monkeypatch.setattr(session_module, "open_project", refuse_open)
    refusal = refused(ProjectSession.migrate_and_open(v1))
    assert refusal.kind is RefusalKind.MIGRATED_UNVERIFIED and refusal.reason == "post_migration_open"
    assert refusal.reached_version == 3 and read_header(v1).user_version == 3 and lock_is_free(v1)


def test_an_uncertain_commit_is_its_own_kind_and_never_retried(v1: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []

    def uncertain(*args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        raise StorageError(ErrorCode.COMMIT_OUTCOME_UNKNOWN, detail={"cause": "IO_FAILURE"})

    monkeypatch.setattr(migrations, "migrate_project", uncertain)
    refusal = refused(ProjectSession.migrate_and_open(v1))
    assert refusal.kind is RefusalKind.MIGRATION_UNCERTAIN and refusal.reached_version is None
    assert calls == [1] and lock_is_free(v1)


def test_internal_errors_propagate_and_still_release_the_lock(v1: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def bug(*args: Any, **kwargs: Any) -> Any:
        raise InternalError(ErrorCode.INTERNAL, detail={"reason": "injected"})

    monkeypatch.setattr(migrations, "migrate_project", bug)
    with pytest.raises(InternalError):
        ProjectSession.migrate_and_open(v1)
    assert lock_is_free(v1)
    monkeypatch.undo()
    monkeypatch.setattr(session_module, "open_project", bug)  # after a committed migration, too
    with pytest.raises(InternalError):
        ProjectSession.migrate_and_open(v1)
    assert lock_is_free(v1) and read_header(v1).user_version == 3


def test_refusal_kinds_of_the_engine_errors() -> None:
    assert migration_refusal_for(StorageError(ErrorCode.COMMIT_OUTCOME_UNKNOWN)).kind is RefusalKind.MIGRATION_UNCERTAIN
    uncertain_v2 = migration_refusal_for(StorageError(ErrorCode.COMMIT_OUTCOME_UNKNOWN, detail={"reached_version": 2}))
    assert uncertain_v2.kind is RefusalKind.MIGRATION_UNCERTAIN and uncertain_v2.reached_version == 2
    assert migration_refusal_for(StorageError(ErrorCode.INSUFFICIENT_SPACE)).kind is RefusalKind.MIGRATION_FAILED
    assert migration_refusal_for(StorageError(ErrorCode.PROJECT_LOCKED)).kind is RefusalKind.LOCKED
    locked_v2 = migration_refusal_for(StorageError(ErrorCode.PROJECT_LOCKED, detail={"reached_version": 2}))
    assert locked_v2.kind is RefusalKind.LOCKED and locked_v2.reached_version == 2
    with pytest.raises(InternalError):
        migration_refusal_for(InternalError(ErrorCode.INTERNAL))


def test_results_hold_no_research_content_or_paths(v1: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    secrets = (SECRET_NAME, "Investigadora Secreta Rojas", str(tmp_path), "antiguo.aspicio")
    sql(v1, "UPDATE source_revision SET original_sha256 = '" + "0" * 64 + "'")
    results = [ProjectSession.assess_migration(v1), refused(ProjectSession.migrate_and_open(v1))]
    sql(v1, "UPDATE source_revision SET original_sha256 = original_sha256")  # (digest stays wrong)
    fresh = make_v1(tmp_path / "otro.aspicio")
    success = opened(ProjectSession.migrate_and_open(fresh))
    try:
        results.append(success.migration)  # type: ignore[arg-type]
    finally:
        success.session.close()
    for result in results:
        rendered = f"{result} {result!r}"
        for secret in secrets:
            assert secret not in rendered
