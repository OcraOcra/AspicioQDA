"""The migration engine (Step 3.6) on synthetic projects and TEST-ONLY schema versions 2 and 3.

``TEST_V2`` and ``TEST_V3`` exist only in this file: production has no migration and ``CURRENT_SCHEMA_VERSION`` is 1.
Backup evidence here is minted with ``migrations._issue_verified_backup`` as explicit test infrastructure; no backup
file is made (that is Stage 4). ``tools/check.py`` forbids that issuer and the internal entry points in ``src``.
Damage is made through plain test connections, as in test_integrity.py.
"""

import hashlib
import shutil
import sqlite3
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from aspicioqda.domain.digests import sha256_bytes, sha256_text
from aspicioqda.domain.errors import (
    AppError,
    ErrorCode,
    IntegrityError,
    InternalError,
    StorageError,
    UnsupportedContent,
    ValidationError,
)
from aspicioqda.domain.ids import AuthorId, CodeId, CodingId, DocumentId, QuotationId, RevisionId, new_id
from aspicioqda.domain.offsets import CodePoint, CpRange
from aspicioqda.domain.records import Code, Coding, Document, Quotation, SourceRevision, Timestamp
from aspicioqda.storage import migrations, repo, schema
from aspicioqda.storage.connection import PROJECT_POLICY, ConnectionPolicy, open_existing
from aspicioqda.storage.header import read_header
from aspicioqda.storage.locking import ProjectLock
from aspicioqda.storage.migrations import (
    PRODUCTION_MIGRATIONS,
    Migration,
    MigrationRegistry,
    MigrationResult,
    VerifiedBackup,
    migrate_project,
)
from aspicioqda.storage.project_file import open_project
from aspicioqda.storage.transaction import WriteTransaction

type ProjectFactory = Callable[..., Path]
type Snapshot = Callable[[Path], tuple[list[str], dict[str, str]]]

A = AuthorId("0b4f6c1e-2d3a-4b5c-8d9e-0f1a2b3c4d5e")
T = Timestamp("2026-11-04T09:15:00.250Z")
SECRET_TEXT = "Relato reservado: Jose\N{COMBINING ACUTE ACCENT} \U0001f468\N{ZERO WIDTH JOINER}\U0001f469 fin"
SECRET_CODE = "Codigo confidencial Clinica"
POLICY = PROJECT_POLICY

# --- test-only schema versions ----------------------------------------------------------------------------------

V2_STEP = Migration(
    1,
    2,
    "test_add_memo",
    (
        "CREATE TABLE memo (\n  id TEXT NOT NULL PRIMARY KEY CHECK (instr(id, char(0)) = 0),\n"
        "  title TEXT NOT NULL CHECK (instr(title, char(0)) = 0),\n"
        "  created_by TEXT NOT NULL REFERENCES author(id) ON DELETE RESTRICT CHECK (instr(created_by, char(0)) = 0)\n"
        ") STRICT",
        "CREATE INDEX memo_by_author ON memo (created_by)",
        "ALTER TABLE code ADD COLUMN note TEXT NOT NULL DEFAULT '' CHECK (instr(note, char(0)) = 0)",
    ),
)
V3_STEP = Migration(
    2,
    3,
    "test_add_memo_link",
    (
        "CREATE TABLE memo_link (\n  memo_id TEXT NOT NULL REFERENCES memo(id) ON DELETE CASCADE,\n"
        "  code_id TEXT NOT NULL REFERENCES code(id) ON DELETE CASCADE,\n  PRIMARY KEY (memo_id, code_id)\n) STRICT",
        "UPDATE code SET note = 'migrado'",
    ),
)
TEST_V2 = MigrationRegistry((V2_STEP,))
TEST_V3 = MigrationRegistry((V2_STEP, V3_STEP))


def registry_with(*statements: str) -> MigrationRegistry:
    return MigrationRegistry((Migration(1, 2, "test_step", statements),))


# --- project locks (Stage 4, Step 4.1b) ----------------------------------------------------------------------------

_lock_for: Callable[[Path], ProjectLock] | None = None


@pytest.fixture(autouse=True)
def _project_locks(lock_for: Callable[[Path], ProjectLock]) -> Iterator[None]:
    """Every project in this module is used under its held lock (``lock_for`` from conftest)."""
    global _lock_for
    _lock_for = lock_for
    yield
    _lock_for = None


def held(path: Path) -> ProjectLock:
    """The held lock of ``path`` for this test."""
    assert _lock_for is not None
    return _lock_for(path)


# --- a populated synthetic project -------------------------------------------------------------------------------


@pytest.fixture
def project(created_project: ProjectFactory) -> Path:
    path = created_project()
    store = open_project(path, lock=held(path))
    try:
        doc = Document(DocumentId(new_id()), "Entrevista \U0001f6b2", "", T, A, T, A)
        raw = b"\xef\xbb\xbf" + SECRET_TEXT.encode("utf-8")
        rev = SourceRevision(
            RevisionId(new_id()), doc.id, 1, raw, sha256_bytes(raw), "e.txt", "txt", None, "utf-8", True, "none",
            SECRET_TEXT, sha256_text(SECRET_TEXT), len(SECRET_TEXT), False, T,
        )  # fmt: skip
        start = SECRET_TEXT.index("Jose")
        quotes = [
            Quotation(
                QuotationId(new_id()),
                doc.id,
                CpRange(rev.id, rev.text_sha256, CodePoint(s), CodePoint(e)),
                SECRET_TEXT[s:e],
                "",
                T,
                A,
                T,
                A,
            )
            for s, e in ((start, start + 4), (start + 5, start + 7))  # ends inside "e + accent"; inside a ZWJ family
        ]
        root = Code(CodeId(new_id()), None, SECRET_CODE, "#a0b1c2", "", True, T, A, T, A)
        child = Code(CodeId(new_id()), root.id, "Hijo", None, "", True, T, A, T, A)
        with store.transaction() as tx:
            repo.insert_document(tx, doc, rev)
            for quo in quotes:
                repo.insert_quotation(tx, quo)
            repo.insert_code(tx, root)
            repo.insert_code(tx, child)
            repo.insert_coding(tx, Coding(CodingId(new_id()), quotes[0].id, root.id, T, A))
            repo.insert_coding(tx, Coding(CodingId(new_id()), quotes[1].id, child.id, T, A))
    finally:
        store.close()
    return path


def evidence_for(path: Path, **changes: Any) -> VerifiedBackup:
    """Test infrastructure: evidence describing ``path`` as it is now. No backup is made here (Stage 4)."""
    conn = sqlite3.connect(path, autocommit=True)
    try:
        project_id = conn.execute("SELECT id FROM project_info").fetchone()[0]
    finally:
        conn.close()
    header = read_header(path)
    values: dict[str, Any] = {
        "project_id": project_id,
        "source_version": header.user_version,
        "source_change_counter": header.change_counter,
        "backup_sha256": "a" * 64,
    }
    values.update(changes)
    return migrations._issue_verified_backup(**values)


def run(path: Path, registry: MigrationRegistry, evidence: VerifiedBackup | None, **kwargs: Any) -> MigrationResult:
    return migrations._migrate(path, registry, evidence, lock=held(path), policy=kwargs.get("policy", POLICY))


def data(path: Path, registry: MigrationRegistry = TEST_V3) -> dict[str, Any]:
    """Everything stored, read back through the repository (records re-verify digests and lengths on load)."""
    store = open_existing(path, lock=held(path), max_user_version=registry.latest)
    try:
        with store.read() as read:
            documents = repo.list_documents(read)
            return {
                "project": repo.get_project_info(read),
                "documents": documents,
                "revisions": [repo.get_current_revision(read, d.id) for d in documents],
                "quotations": [repo.list_quotations(read, d.id) for d in documents],
                "codes": repo.list_codes(read),
                "codings": [repo.list_codings_for_document(read, d.id) for d in documents],
                "version": read.query("SELECT * FROM pragma_user_version")[0][0],
                "schema": read.query("SELECT type, name, tbl_name, sql FROM sqlite_schema ORDER BY name"),
            }
    finally:
        store.close()


def file_state(path: Path) -> tuple[str, list[str]]:
    return hashlib.sha256(path.read_bytes()).hexdigest(), sorted(p.name for p in path.parent.iterdir())


def refused(path: Path, action: Callable[[], object], error: type[BaseException], code: ErrorCode | None) -> Any:
    """``action`` fails with ``error``/``code``; the project file, its folder and its data are exactly as before."""
    before_file, before_data = file_state(path), data(path)
    with pytest.raises(error) as caught:
        action()
    if code is not None:
        assert isinstance(caught.value, AppError) and caught.value.code is code
    assert file_state(path) == before_file
    assert data(path) == before_data
    return caught.value


# --- registry -------------------------------------------------------------------------------------------------------


def test_production_registry_is_empty_and_matches_schema_v1() -> None:
    assert PRODUCTION_MIGRATIONS.migrations == ()
    assert PRODUCTION_MIGRATIONS.latest == schema.CURRENT_SCHEMA_VERSION == 1
    assert PRODUCTION_MIGRATIONS.statements_for(1) == schema.SCHEMA_V1 == schema.statements_for(1)
    assert PRODUCTION_MIGRATIONS.expected_schema(1) == schema.expected_schema(1)
    with pytest.raises(ValueError, match="unknown schema version"):
        PRODUCTION_MIGRATIONS.statements_for(2)


def test_test_chain_keeps_order_and_builds_each_version() -> None:
    assert TEST_V3.latest == 3
    assert TEST_V3.steps(1, 3) == (V2_STEP, V3_STEP)
    assert TEST_V3.steps(2, 3) == (V3_STEP,)
    assert TEST_V3.statements_for(3) == schema.SCHEMA_V1 + V2_STEP.statements + V3_STEP.statements
    names = {name for _k, name, _t, _s in TEST_V3.expected_schema(3)}
    assert {"memo", "memo_by_author", "memo_link"} <= names
    assert TEST_V3.expected_schema(1) == schema.expected_schema(1)  # a newer chain never loosens version 1


@pytest.mark.parametrize(
    "build",
    [
        lambda: MigrationRegistry((Migration(2, 3, "a", ("SELECT 1",)),)),  # gap: must start at schema 1
        lambda: MigrationRegistry((Migration(1, 2, "a", ("SELECT 1",)), Migration(1, 2, "b", ("SELECT 1",)))),
        lambda: MigrationRegistry((V3_STEP, V2_STEP)),  # out of order
        lambda: MigrationRegistry((Migration(1, 2, "a", ("SELECT 1",)), Migration(2, 3, "a", ("SELECT 1",)))),
        lambda: MigrationRegistry([V2_STEP]),  # type: ignore[arg-type]
        lambda: MigrationRegistry(("CREATE TABLE x (y)",)),  # type: ignore[arg-type]
        lambda: Migration(2, 1, "reversed", ("SELECT 1",)),
        lambda: Migration(1, 3, "skips", ("SELECT 1",)),
        lambda: Migration(0, 1, "creation", ("SELECT 1",)),  # creation (0 -> 1) is not a migration
        lambda: Migration(True, 2, "bool", ("SELECT 1",)),
        lambda: Migration(1, 2, "Bad Name", ("SELECT 1",)),
        lambda: Migration(1, 2, "empty", ()),
        lambda: Migration(1, 2, "blank", (" ",)),
        lambda: Migration(1, 2, "list", ["SELECT 1"]),  # type: ignore[arg-type]
        lambda: Migration(1, 2, "begin", ("BEGIN",)),
        lambda: Migration(1, 2, "commit", ("SELECT 1", "COMMIT")),
        lambda: Migration(1, 2, "version", ("PRAGMA user_version = 2",)),
        lambda: Migration(1, 2, "fk_off", ("PRAGMA foreign_keys = OFF",)),
        lambda: Migration(1, 2, "attach", ("ATTACH DATABASE 'x' AS y",)),
        lambda: Migration(1, 2, "savepoint", ("SAVEPOINT s",)),
    ],
)
def test_invalid_definitions_are_refused(build: Callable[[], object]) -> None:
    with pytest.raises(ValueError):
        build()


def test_steps_outside_the_chain_are_refused() -> None:
    with pytest.raises(ValueError):
        TEST_V2.steps(1, 3)
    with pytest.raises(ValueError):
        TEST_V2.steps(2, 1)


# --- the backup gate ----------------------------------------------------------------------------------------------


def test_evidence_cannot_be_built_by_callers() -> None:
    with pytest.raises(InternalError) as plain:
        VerifiedBackup(new_id(), 1, 5, "a" * 64)
    assert plain.value.code is ErrorCode.BACKUP_EVIDENCE_INVALID
    with pytest.raises(InternalError):
        VerifiedBackup(new_id(), 1, 5, "a" * 64, _key=object())
    for bad in (
        {"project_id": "x"},
        {"backup_sha256": "A" * 64},
        {"source_version": 0},
        {"source_change_counter": "1"},
    ):
        values: dict[str, Any] = {
            "project_id": new_id(),
            "source_version": 1,
            "source_change_counter": 1,
            "backup_sha256": "a" * 64,
        }
        with pytest.raises((InternalError, ValueError)):
            migrations._issue_verified_backup(**(values | bad))


def test_missing_evidence_refuses_before_any_change(project: Path) -> None:
    refused(project, lambda: run(project, TEST_V2, None), ValidationError, ErrorCode.BACKUP_EVIDENCE_REQUIRED)


def test_forged_evidence_refuses_before_any_change(project: Path) -> None:
    real = evidence_for(project)
    forged = object.__new__(VerifiedBackup)
    for name in ("project_id", "source_version", "source_change_counter", "backup_sha256"):
        object.__setattr__(forged, name, getattr(real, name))
    object.__setattr__(forged, "_key", object())
    refused(project, lambda: run(project, TEST_V2, forged), InternalError, ErrorCode.BACKUP_EVIDENCE_INVALID)
    refused(project, lambda: run(project, TEST_V2, True), InternalError, ErrorCode.BACKUP_EVIDENCE_INVALID)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"project_id": "6b0f2c7e-8d9a-4b12-a354-6f708192a3b5"}, "project_id"),
        ({"source_version": 2}, "source_version"),
        ({"source_change_counter": -1}, "changed_since_backup"),
    ],
)
def test_mismatched_evidence_refuses_before_any_change(project: Path, changes: dict[str, Any], reason: str) -> None:
    evidence = evidence_for(project, **changes)
    error = refused(
        project, lambda: run(project, TEST_V2, evidence), ValidationError, ErrorCode.BACKUP_EVIDENCE_MISMATCH
    )
    assert error.detail == {"reason": reason}


def test_evidence_is_stale_once_the_project_changes(project: Path) -> None:
    evidence = evidence_for(project)
    store = open_project(project, lock=held(project))
    try:
        with store.transaction() as tx:
            repo.insert_code(tx, Code(CodeId(new_id()), None, "Nuevo", None, "", True, T, A, T, A))
    finally:
        store.close()
    error = refused(
        project, lambda: run(project, TEST_V2, evidence), ValidationError, ErrorCode.BACKUP_EVIDENCE_MISMATCH
    )
    assert error.detail == {"reason": "changed_since_backup"}


# --- successful migrations ----------------------------------------------------------------------------------------


def test_migration_to_v2_keeps_every_record(project: Path) -> None:
    before = data(project)
    result = run(project, TEST_V2, evidence_for(project))
    assert result == MigrationResult(1, 2, ("test_add_memo",))
    after = data(project)
    assert after["version"] == read_header(project).user_version == 2
    assert {k: v for k, v in after.items() if k not in {"version", "schema"}} == {
        k: v for k, v in before.items() if k not in {"version", "schema"}
    }
    assert tuple(after["schema"]) == TEST_V2.expected_schema(2)
    assert not Path(f"{project}-journal").exists()
    # Already current for this chain: nothing to do, no evidence needed, nothing written.
    state = file_state(project)
    assert run(project, TEST_V2, None) == MigrationResult(2, 2, ())
    assert file_state(project) == state


def test_two_steps_run_in_order_with_one_evidence(project: Path) -> None:
    before = data(project)
    result = run(project, TEST_V3, evidence_for(project))
    assert result == MigrationResult(1, 3, ("test_add_memo", "test_add_memo_link"))
    after = data(project)
    assert after["version"] == 3 and tuple(after["schema"]) == TEST_V3.expected_schema(3)
    assert after["quotations"] == before["quotations"] and after["revisions"] == before["revisions"]
    conn = sqlite3.connect(project, autocommit=True)
    try:
        assert {row[0] for row in conn.execute("SELECT note FROM code")} == {"migrado"}  # step 3 ran after step 2
    finally:
        conn.close()


def test_ordinary_opening_never_migrates(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # A newer file than this build knows is refused, even when it is a valid migrated project.
    run(project, TEST_V2, evidence_for(project))
    state = file_state(project)
    with pytest.raises(UnsupportedContent) as future:
        open_project(project, lock=held(project))
    assert future.value.code is ErrorCode.FUTURE_SCHEMA_VERSION
    assert file_state(project) == state


def test_older_file_is_refused_by_open_project_and_left_alone(
    created_project: ProjectFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = created_project()
    monkeypatch.setattr(schema, "CURRENT_SCHEMA_VERSION", 2)
    state = file_state(path)
    with pytest.raises(UnsupportedContent) as older:
        open_project(path, lock=held(path))
    assert older.value.code is ErrorCode.MIGRATION_REQUIRED
    assert file_state(path) == state and read_header(path).user_version == 1


def test_production_migration_has_nothing_to_do(project: Path) -> None:
    state = file_state(project)
    assert migrate_project(project, None, lock=held(project)) == MigrationResult(1, 1, ())
    assert file_state(project) == state


# --- failures ---------------------------------------------------------------------------------------------------


def test_failure_in_the_middle_of_ddl_rolls_back(project: Path) -> None:
    broken = MigrationRegistry((Migration(1, 2, "test_broken", (*V2_STEP.statements[:2], "CREATE TABLE roto (")),))
    evidence = evidence_for(project)
    refused(project, lambda: run(project, broken, evidence), InternalError, ErrorCode.SQL_ERROR)


def test_verification_failure_before_commit_rolls_back(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real = migrations._require_schema

    def failing(q: Any, registry: MigrationRegistry, version: int, *, phase: str) -> None:
        if phase == "result":
            raise IntegrityError(ErrorCode.MIGRATION_VERIFICATION_FAILED, detail={"reason": "injected"})
        real(q, registry, version, phase=phase)

    monkeypatch.setattr(migrations, "_require_schema", failing)
    evidence = evidence_for(project)
    refused(project, lambda: run(project, TEST_V2, evidence), IntegrityError, ErrorCode.MIGRATION_VERIFICATION_FAILED)


def test_deferred_foreign_key_violation_is_caught_before_commit(project: Path) -> None:
    dangling = registry_with(
        "PRAGMA defer_foreign_keys = ON",
        "UPDATE coding SET code_id = '00000000-0000-0000-0000-000000000000'",
    )
    evidence = evidence_for(project)
    error = refused(
        project, lambda: run(project, dangling, evidence), IntegrityError, ErrorCode.MIGRATION_VERIFICATION_FAILED
    )
    assert error.detail == {"reason": "foreign_key_check", "violations": 2}


def test_a_deferred_violation_still_fails_the_commit_itself(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """With the pre-commit check removed, SQLite's own deferred check fails COMMIT; the step is rolled back."""
    monkeypatch.setattr(migrations, "_foreign_key_violations", lambda q: 0)
    dangling = registry_with(
        "PRAGMA defer_foreign_keys = ON",
        "UPDATE coding SET code_id = '00000000-0000-0000-0000-000000000000'",
    )
    evidence = evidence_for(project)
    refused(project, lambda: run(project, dangling, evidence), StorageError, ErrorCode.COMMIT_FAILED)


@pytest.mark.parametrize("interrupt", [KeyboardInterrupt, RuntimeError])
def test_interrupted_step_rolls_back(
    project: Path, monkeypatch: pytest.MonkeyPatch, interrupt: type[BaseException]
) -> None:
    real_execute = WriteTransaction.execute
    calls = {"n": 0}

    def interrupting(self: WriteTransaction, sql: str, parameters: tuple[Any, ...] = ()) -> int:
        calls["n"] += 1
        if sql.startswith("CREATE INDEX memo_by_author"):
            raise interrupt()
        return real_execute(self, sql, parameters)

    monkeypatch.setattr(WriteTransaction, "execute", interrupting)
    evidence = evidence_for(project)
    refused(project, lambda: run(project, TEST_V2, evidence), interrupt, None)
    assert calls["n"] >= 2  # the first DDL statement had run before the interruption


def test_a_failed_later_step_keeps_the_last_committed_version(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real_execute = WriteTransaction.execute

    def failing_step_3(self: WriteTransaction, sql: str, parameters: tuple[Any, ...] = ()) -> int:
        if sql.startswith("UPDATE code SET note"):
            raise RuntimeError("fallo en el paso 3")
        return real_execute(self, sql, parameters)

    monkeypatch.setattr(WriteTransaction, "execute", failing_step_3)
    before = data(project)
    with pytest.raises(RuntimeError):
        run(project, TEST_V3, evidence_for(project))
    monkeypatch.undo()
    after = data(project)
    assert after["version"] == 2 and tuple(after["schema"]) == TEST_V3.expected_schema(2)  # step 2 committed only
    assert after["quotations"] == before["quotations"] and after["codings"] == before["codings"]


def test_unexpected_starting_version_inside_the_step(project: Path) -> None:
    store, project_id = migrations._open_for_migration(project, TEST_V3, lock=held(project), policy=POLICY)
    try:
        with pytest.raises(IntegrityError) as caught:
            migrations._apply_step(store, TEST_V3, V3_STEP, path=project, project_id=project_id, evidence=None)
    finally:
        store.close()
    assert caught.value.code is ErrorCode.MIGRATION_PRECONDITION_FAILED
    assert caught.value.detail == {"reason": "user_version", "found": 1, "expected": 2}
    assert read_header(project).user_version == 1


# --- source preconditions -----------------------------------------------------------------------------------------


def tamper(path: Path, *statements: str) -> None:
    conn = sqlite3.connect(path, autocommit=True)  # plain test connection: foreign keys OFF unless turned on
    try:
        for statement in statements:
            conn.execute(statement)
    finally:
        conn.close()


def test_future_version_is_refused(project: Path) -> None:
    run(project, TEST_V3, evidence_for(project))
    state = file_state(project)
    with pytest.raises(UnsupportedContent) as caught:
        run(project, TEST_V2, None)
    assert caught.value.code is ErrorCode.FUTURE_SCHEMA_VERSION
    assert file_state(project) == state


def test_unexpected_source_schema_is_refused(project: Path) -> None:
    tamper(project, "CREATE TABLE extra (x TEXT)")
    evidence = evidence_for(project)
    error = refused(project, lambda: run(project, TEST_V2, evidence), IntegrityError, ErrorCode.SCHEMA_MISMATCH)
    assert error.detail["reason"] == "source_schema"


def test_version_number_without_its_schema_is_refused(project: Path) -> None:
    tamper(project, "PRAGMA user_version = 2")  # claims v2, holds v1: a newer number never loosens the check
    state = file_state(project)
    with pytest.raises(IntegrityError) as caught:
        run(project, TEST_V3, evidence_for(project))
    assert caught.value.code is ErrorCode.SCHEMA_MISMATCH
    assert file_state(project) == state


def test_foreign_key_inconsistency_is_refused(project: Path) -> None:
    tamper(project, "DELETE FROM code WHERE parent_id IS NOT NULL")  # foreign keys OFF: its coding now dangles
    state = file_state(project)
    with pytest.raises(IntegrityError) as caught:
        run(project, TEST_V2, evidence_for(project))
    assert caught.value.code is ErrorCode.DATABASE_CORRUPT
    assert caught.value.detail == {"check": "foreign_key_check", "violations": 1}
    assert file_state(project) == state


def test_hot_journal_is_never_recovered_for_migration(project: Path, snapshot: Snapshot) -> None:
    conn = sqlite3.connect(project, autocommit=True)
    try:
        conn.execute("PRAGMA cache_size = 2")
        conn.execute("BEGIN IMMEDIATE")
        for i in range(200):
            conn.execute("INSERT INTO author VALUES (?, ?)", (f"0b4f6c1e-2d3a-4b5c-8d9e-{i:012x}", "x" * 2000))
        crashed = project.with_name("caido.aspicio")
        shutil.copyfile(project, crashed)
        shutil.copyfile(Path(f"{project}-journal"), Path(f"{crashed}-journal"))
        conn.execute("ROLLBACK")
    finally:
        conn.close()
    held(crashed)  # nobody else owns the crashed copy, yet its journal is refused
    before = snapshot(project.parent)
    with pytest.raises(StorageError) as caught:
        run(crashed, TEST_V2, None)
    assert caught.value.code is ErrorCode.RECOVERY_REQUIRED
    assert snapshot(project.parent) == before


def test_policy_is_the_hardened_project_policy(project: Path) -> None:
    store, _ = migrations._open_for_migration(
        project, TEST_V2, lock=held(project), policy=ConnectionPolicy(busy_timeout_ms=50)
    )
    try:
        with store.read() as read:
            assert read.query(
                "SELECT (SELECT * FROM pragma_foreign_keys), (SELECT * FROM pragma_trusted_schema),"
                " (SELECT * FROM pragma_journal_mode)"
            ) == [(1, 0, "delete")]
    finally:
        store.close()


# --- content-free errors ------------------------------------------------------------------------------------------


def test_errors_hold_no_content_or_paths(project: Path, secret_strings: tuple[str, ...]) -> None:
    errors: list[AppError] = []
    attempts: list[Callable[[], object]] = [
        lambda: run(project, TEST_V2, None),
        lambda: run(project, TEST_V2, evidence_for(project, source_change_counter=-1)),
        lambda: run(project, registry_with("CREATE TABLE roto ("), evidence_for(project)),
        lambda: run(project.with_name("falta.aspicio"), TEST_V2, None),
    ]
    for attempt in attempts:
        try:
            attempt()
        except AppError as exc:
            errors.append(exc)
    tamper(project, f'CREATE TABLE "{SECRET_CODE}" ("{SECRET_TEXT}" TEXT)')
    try:
        run(project, TEST_V2, evidence_for(project))
    except AppError as exc:
        errors.append(exc)
    assert len(errors) == 5
    for error in errors:
        assert error.__cause__ is None and (error.__context__ is None or error.__suppress_context__)
        rendered = f"{error} {error!r} {dict(error.detail)!r}"
        for secret in (SECRET_TEXT, SECRET_CODE, str(project.parent), *secret_strings):
            assert secret not in rendered
