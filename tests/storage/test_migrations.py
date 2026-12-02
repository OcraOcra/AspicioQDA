"""The migration engine (Step 3.6) on synthetic projects and TEST-ONLY schema versions above production's latest.

``TEST_A`` and ``TEST_B`` exist only in this file. They are production's own chain (``PRODUCTION_MIGRATIONS``, empty
while ``CURRENT_SCHEMA_VERSION`` is 1) followed by one or two test-only steps, so their versions are relative to the
newest production version (``V_BASE``): ``V_A = V_BASE + 1`` and ``V_B = V_BASE + 2``. Today that is 2 and 3; a real
production migration moves all of them up without touching the tests (Stage A7.1). The shared definitions (versions,
steps, ``chain``, ``create_v1_project``) live in ``tests/storage/migration_support.py`` (Stage A7.2a).
Since Step 4.2b every migration takes a real, verified pre-migration backup (``storage.backup``) and its evidence is
issued by the engine itself; ``AUTO`` runs do exactly that. Gate tests use the internal entry points
(``_take_pre_migration_backup``, ``_migrate_with_evidence``), which ``tools/check.py`` forbids in ``src``. The test
registries carry their own version-specific source checkers.
Damage is made through plain test connections, as in test_integrity.py.
"""

import hashlib
import os
import shutil
import sqlite3
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any, Final

import pytest
from tests.storage.migration_support import (
    PROBE_A_NAME,
    PROBE_B_NAME,
    PRODUCTION_CHECKS,
    PRODUCTION_SOURCE_CHECK,
    V_A,
    V_B,
    V_BASE,
    chain,
    create_v1_project,
    make_test_steps,
)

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
from aspicioqda.domain.ids import AuthorId, CodeId, CodingId, DocumentId, ProjectId, QuotationId, RevisionId, new_id
from aspicioqda.domain.offsets import CodePoint, CpRange
from aspicioqda.domain.records import Author, Code, Coding, Document, ProjectInfo, Quotation, SourceRevision, Timestamp
from aspicioqda.storage import integrity, migrations, project_file, repo, schema
from aspicioqda.storage.backup import ApplicationCheck, BackupPurpose, BackupRecord, Verification, inspect_backups
from aspicioqda.storage.connection import PROJECT_POLICY, ConnectionPolicy, ProjectStore, open_existing
from aspicioqda.storage.header import APPLICATION_ID, read_header
from aspicioqda.storage.integrity import EntityKind, IntegrityReport, Violation, ViolationCode, check_full_v1
from aspicioqda.storage.locking import ProjectLock
from aspicioqda.storage.migrations import (
    PRODUCTION_MIGRATIONS,
    Migration,
    MigrationRegistry,
    MigrationResult,
    VerifiedBackup,
    migrate_project,
)
from aspicioqda.storage.project_file import create_project, open_project
from aspicioqda.storage.transaction import WriteTransaction

type ProjectFactory = Callable[..., Path]
type Snapshot = Callable[[Path], tuple[list[str], dict[str, str]]]

A = AuthorId("0b4f6c1e-2d3a-4b5c-8d9e-0f1a2b3c4d5e")
T = Timestamp("2026-11-04T09:15:00.250Z")
SECRET_TEXT = "Relato reservado: Jose\N{COMBINING ACUTE ACCENT} \U0001f468\N{ZERO WIDTH JOINER}\U0001f469 fin"
SECRET_CODE = "Codigo confidencial Clinica"
POLICY = PROJECT_POLICY

# --- test-only schema versions ----------------------------------------------------------------------------------


def report(*violations: Violation, complete: bool = True, level: str = "full") -> IntegrityReport:
    return IntegrityReport(level, (), tuple(violations), complete)  # type: ignore[arg-type]


def check_test_a(store: ProjectStore) -> IntegrityReport:
    """Test-only application checker of the first test version: its exact schema, and every code note is a string."""
    with store.read() as read:
        missing, unexpected, changed = schema.compare_schema(read, TEST_B.expected_schema(V_A))
        if missing or unexpected or changed:
            return report(Violation(ViolationCode.SCHEMA_MISMATCH, EntityKind.SCHEMA))
        bad = read.query("SELECT count(*) FROM code WHERE typeof(test_note) <> 'text'")[0][0]
    return report(*([Violation(ViolationCode.STORED_VALUE_CONSTRAINT, EntityKind.CODE, count=bad)] if bad else []))


STEP_A, STEP_B = make_test_steps(V_BASE)
TEST_A = chain(STEP_A)
TEST_B = chain(STEP_A, STEP_B, checks=(*PRODUCTION_CHECKS, (V_A, check_test_a)))


def registry_with(*statements: str) -> MigrationRegistry:
    return chain(Migration(V_BASE, V_A, "test_step", statements))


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


#: Run a migration the way production does: a fresh verified backup and engine-issued evidence.
AUTO: Final = object()


def run(path: Path, registry: MigrationRegistry, evidence: object = AUTO, **kwargs: Any) -> MigrationResult:
    """A complete migration run (``_migrate``). ``evidence`` is only a marker kept for readability."""
    assert evidence is AUTO or evidence is None
    return migrations._migrate(path, registry, lock=held(path), policy=kwargs.get("policy", POLICY))


def open_source(path: Path, registry: MigrationRegistry = TEST_B) -> ProjectStore:
    store, _ = migrations._open_for_migration(path, registry, lock=held(path), policy=POLICY)
    return store


def prepared(path: Path, registry: MigrationRegistry = TEST_A) -> tuple[ProjectStore, BackupRecord, VerifiedBackup]:
    """An open migration store, its fresh pre-migration backup and the evidence issued for it."""
    store = open_source(path, registry)
    record, evidence = migrations._take_pre_migration_backup(store, registry, lock=held(path))
    return store, record, evidence


def attempt(store: ProjectStore, registry: MigrationRegistry, evidence: Any) -> MigrationResult:
    return migrations._migrate_with_evidence(store, registry, evidence)


def with_evidence(path: Path, registry: MigrationRegistry, evidence: Any) -> MigrationResult:
    store = open_source(path, registry)
    try:
        return attempt(store, registry, evidence)
    finally:
        store.close()


def backup_file(path: Path, record: BackupRecord) -> Path:
    return Path(f"{path}.backups") / record.file_name


def data(path: Path, registry: MigrationRegistry = TEST_B) -> dict[str, Any]:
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
    """The project file's digest and its folder's listing. The project's backup folder is left out: since Step 4.2b a
    refused migration may have taken (and always keeps) its pre-migration backup."""
    backups = f"{path.name}.backups"
    return hashlib.sha256(path.read_bytes()).hexdigest(), sorted(
        p.name for p in path.parent.iterdir() if p.name != backups
    )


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


def test_production_registry_has_v2_and_v3_steps_and_keeps_schema_v1() -> None:
    step_v2, step_v3 = PRODUCTION_MIGRATIONS.migrations  # 1 -> 2 (A7.2b) and 2 -> 3 (A8.1)
    assert (step_v2.from_version, step_v2.to_version, step_v2.name) == (1, 2, "document_groups_attributes")
    assert step_v2.statements == schema.SCHEMA_V2_STEP
    assert (step_v3.from_version, step_v3.to_version, step_v3.name) == (2, 3, "memos")
    assert step_v3.statements == schema.SCHEMA_V3_STEP
    assert PRODUCTION_MIGRATIONS.latest == schema.CURRENT_SCHEMA_VERSION == 3
    # version 1 is still exactly the frozen v1 schema; versions 2 and 3 build cumulatively
    assert PRODUCTION_MIGRATIONS.statements_for(1) == schema.SCHEMA_V1 == schema.statements_for(1)
    assert (
        PRODUCTION_MIGRATIONS.statements_for(2) == schema.SCHEMA_V1 + schema.SCHEMA_V2_STEP == schema.statements_for(2)
    )
    assert (
        PRODUCTION_MIGRATIONS.statements_for(3)
        == schema.SCHEMA_V1 + schema.SCHEMA_V2_STEP + schema.SCHEMA_V3_STEP
        == schema.statements_for(3)
    )
    assert PRODUCTION_MIGRATIONS.expected_schema(1) == schema.expected_schema(1)
    assert PRODUCTION_MIGRATIONS.expected_schema(2) == schema.expected_schema(2)
    assert PRODUCTION_MIGRATIONS.expected_schema(3) == schema.expected_schema(3)
    # each version is validated by the checker of its own version
    assert dict(PRODUCTION_MIGRATIONS.source_checks) == {
        1: check_full_v1,
        2: integrity.check_full_v2,
        3: integrity.check_full_v3,
    }
    with pytest.raises(ValueError, match="unknown schema version"):
        PRODUCTION_MIGRATIONS.statements_for(4)


def test_test_chain_keeps_order_and_builds_each_version() -> None:
    assert TEST_B.latest == V_B == PRODUCTION_MIGRATIONS.latest + 2
    assert TEST_B.steps(V_BASE, V_B) == (STEP_A, STEP_B)
    assert TEST_B.steps(V_A, V_B) == (STEP_B,)
    assert TEST_B.statements_for(V_B) == (
        PRODUCTION_MIGRATIONS.statements_for(V_BASE) + STEP_A.statements + STEP_B.statements
    )
    names = {name for _k, name, _t, _s in TEST_B.expected_schema(V_B)}
    assert {"test_probe", "test_probe_by_author", "test_probe_link"} <= names
    # a newer chain never loosens the production versions beneath it
    assert TEST_B.expected_schema(V_BASE) == PRODUCTION_MIGRATIONS.expected_schema(V_BASE)


def test_test_chains_sit_on_top_of_the_production_chain() -> None:
    assert (PRODUCTION_MIGRATIONS.latest, V_BASE + 1, V_BASE + 2) == (V_BASE, V_A, V_B)
    assert (STEP_A.from_version, STEP_A.to_version) == (V_BASE, V_A)
    assert (STEP_B.from_version, STEP_B.to_version) == (V_A, V_B)
    below = len(PRODUCTION_MIGRATIONS.migrations)
    for registry in (TEST_A, TEST_B):
        assert registry.migrations[:below] == PRODUCTION_MIGRATIONS.migrations
        assert registry.source_checks[: len(PRODUCTION_CHECKS)] == PRODUCTION_CHECKS
    assert TEST_A.latest == V_A and TEST_B.latest == V_B
    assert TEST_B.source_checks[len(PRODUCTION_CHECKS) :] == ((V_A, check_test_a),)


@pytest.mark.parametrize("production_steps", [0, 1, 4])
def test_test_steps_follow_whatever_the_production_chain_has(production_steps: int) -> None:
    """The same helpers build valid chains on a hypothetical production chain of any length (versions are relative)."""
    production = MigrationRegistry(
        tuple(Migration(n, n + 1, f"production_step_{n}", ("SELECT 1",)) for n in range(1, production_steps + 1))
    )
    first, second = make_test_steps(production.latest)
    registry = chain(first, second, base=production, checks=())
    assert registry.latest == production.latest + 2 == production_steps + 3
    assert registry.steps(production.latest, registry.latest) == (first, second)
    assert (first.from_version, second.to_version) == (production.latest, registry.latest)
    assert registry.statements_for(registry.latest) == (
        production.statements_for(production.latest) + first.statements + second.statements
    )
    names = {name for _kind, name, _table, _sql in registry.expected_schema(registry.latest)}
    assert {"test_probe", "test_probe_link"} <= names  # the whole chain builds a real schema, whatever its length


def identity() -> tuple[ProjectInfo, Author]:
    """A fixed project record and author for projects this module creates itself."""
    info = ProjectInfo(ProjectId("6b0f2c7e-8d9a-4b12-a354-6f708192a3b4"), "Proyecto", "", T, A, T, A)
    return info, Author(A, "Autor\u00eda")


def test_create_v1_project_builds_a_genuine_v1_project(created_v1_project: ProjectFactory) -> None:
    path = created_v1_project()
    header = read_header(path)
    assert (header.application_id, header.user_version, header.encoding_name, header.is_wal) == (
        APPLICATION_ID,
        1,
        "UTF-8",
        False,
    )
    conn = sqlite3.connect(path, autocommit=True)
    try:
        actual = conn.execute("SELECT type, name, tbl_name, sql FROM sqlite_schema ORDER BY name").fetchall()
    finally:
        conn.close()
    assert tuple(actual) == schema.build_schema(schema.SCHEMA_V1)  # exactly the frozen v1 objects, SQL text included
    store = open_existing(path, lock=held(path), max_user_version=1)
    try:
        report = check_full_v1(store)
    finally:
        store.close()
    assert report.level == "full" and report.complete and report.is_clean
    assert not Path(f"{path}-journal").exists()


def test_create_v1_project_applies_version_one_only_for_its_own_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[int] = []
    real = project_file._initialize

    def spy(tx: WriteTransaction, info: Any, author: Any) -> None:
        seen.append(schema.CURRENT_SCHEMA_VERSION)
        real(tx, info, author)

    monkeypatch.setattr(project_file, "_initialize", spy)
    before = schema.CURRENT_SCHEMA_VERSION
    path = tmp_path / "uno.aspicio"
    create_v1_project(path, *identity(), lock=held(path)).close()
    assert seen == [1]  # creation ran as version 1 ...
    assert before == schema.CURRENT_SCHEMA_VERSION  # ... and the patch is gone afterwards
    created = tmp_path / "actual.aspicio"
    create_project(created, *identity(), lock=held(created)).close()
    assert seen == [1, before]  # the production creation path still builds the current version
    assert read_header(created).user_version == before


def test_create_v1_project_restores_the_version_when_creation_fails(tmp_path: Path) -> None:
    before = schema.CURRENT_SCHEMA_VERSION
    path = tmp_path / "ya-existe.aspicio"
    create_v1_project(path, *identity(), lock=held(path)).close()
    with pytest.raises(StorageError) as caught:
        create_v1_project(path, *identity(), lock=held(path))  # an existing file is never replaced
    assert caught.value.code is ErrorCode.ALREADY_EXISTS
    assert before == schema.CURRENT_SCHEMA_VERSION
    with pytest.raises(ValidationError):  # an invalid project file name, refused before anything is built
        create_v1_project(tmp_path / "no valido?.aspicio", *identity(), lock=held(path))
    assert before == schema.CURRENT_SCHEMA_VERSION


def test_create_v1_project_stays_v1_when_production_has_moved_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With the current version patched above 1 (as after a real production migration), the helper still builds v1,
    the patch is restored to the outer value, and ordinary opening then asks for a migration."""
    registered = PRODUCTION_MIGRATIONS.migrations
    monkeypatch.setattr(schema, "CURRENT_SCHEMA_VERSION", V_A)
    path = tmp_path / "antiguo.aspicio"
    create_v1_project(path, *identity(), lock=held(path)).close()
    assert schema.CURRENT_SCHEMA_VERSION == V_A
    assert read_header(path).user_version == 1
    with pytest.raises(UnsupportedContent) as caught:
        open_project(path, lock=held(path))
    assert caught.value.code is ErrorCode.MIGRATION_REQUIRED
    assert PRODUCTION_MIGRATIONS.migrations == registered  # the helper registered no migration


# The next cases test how ``Migration`` and ``MigrationRegistry`` validate their own input: their versions are the rules
# themselves (a registry always starts at schema 1), not the production chain's length, so they stay absolute.
@pytest.mark.parametrize(
    "build",
    [
        lambda: MigrationRegistry((Migration(2, 3, "a", ("SELECT 1",)),)),  # gap: must start at schema 1
        lambda: MigrationRegistry((Migration(1, 2, "a", ("SELECT 1",)), Migration(1, 2, "b", ("SELECT 1",)))),
        lambda: MigrationRegistry((STEP_B, STEP_A)),  # out of order
        lambda: MigrationRegistry((Migration(1, 2, "a", ("SELECT 1",)), Migration(2, 3, "a", ("SELECT 1",)))),
        lambda: MigrationRegistry([STEP_A]),  # type: ignore[arg-type]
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
        TEST_A.steps(V_BASE, V_B)
    with pytest.raises(ValueError):
        TEST_A.steps(V_A, V_BASE)


# --- the backup gate ----------------------------------------------------------------------------------------------


def test_evidence_cannot_be_built_by_callers(project: Path, tmp_path: Path) -> None:
    store, record, evidence = prepared(project)
    try:
        fields = [getattr(evidence, name) for name in VerifiedBackup.__dataclass_fields__ if name != "_key"]
        build: Any = VerifiedBackup  # built from a real evidence's own values, without the private key
        with pytest.raises(InternalError) as plain:
            build(*fields)
        assert plain.value.code is ErrorCode.BACKUP_EVIDENCE_INVALID
        with pytest.raises(InternalError):
            build(*fields, _key=object())
        with pytest.raises(InternalError) as unpublished:
            migrations._issue_verified_backup(store, record)  # type: ignore[arg-type]
        assert unpublished.value.detail == {"reason": "not_a_published_backup"}
    finally:
        store.close()


def test_missing_evidence_refuses_before_any_change(project: Path) -> None:
    refused(project, lambda: with_evidence(project, TEST_A, None), ValidationError, ErrorCode.BACKUP_EVIDENCE_REQUIRED)


def test_forged_copied_or_wrong_type_evidence_is_refused(project: Path) -> None:
    store, _record, real = prepared(project)
    try:
        forged = object.__new__(VerifiedBackup)
        for name in VerifiedBackup.__dataclass_fields__:
            object.__setattr__(forged, name, getattr(real, name))  # even the private key: it is not the issued object
        copied = replace(real)
        fakes: list[object] = [forged, copied, True]
        for fake in fakes:

            def use(fake: object = fake) -> object:
                return attempt(store, TEST_A, fake)

            error = refused(project, use, InternalError, None)
            assert error.code is ErrorCode.BACKUP_EVIDENCE_INVALID and error.detail == {"reason": "not_issued"}
    finally:
        store.close()


def test_evidence_from_another_session_is_refused(project: Path) -> None:
    first, record, evidence = prepared(project)
    first.close()
    second = open_source(project, TEST_A)
    try:
        error = refused(
            project, lambda: attempt(second, TEST_A, evidence), ValidationError, ErrorCode.BACKUP_EVIDENCE_MISMATCH
        )
        assert error.detail == {"reason": "store_session"}
    finally:
        second.close()
    assert backup_file(project, record).is_file()  # the backup itself is kept


@pytest.mark.parametrize(
    ("statement", "error", "code", "reason"),
    [
        ("UPDATE project_info SET description = 'otro programa'", ValidationError, ErrorCode.BACKUP_EVIDENCE_MISMATCH,
         "changed_since_backup"),
        ("UPDATE project_info SET id = '6b0f2c7e-8d9a-4b12-a354-6f708192a3b5'", ValidationError,
         ErrorCode.BACKUP_EVIDENCE_MISMATCH, "project_id"),
        (f"PRAGMA user_version = {V_A}", IntegrityError, ErrorCode.MIGRATION_PRECONDITION_FAILED,
         "application_check_unavailable"),  # the stored version now claims the next one: judged as that source
    ],
    ids=["other-connection-commit", "project-id", "schema-version"],
)  # fmt: skip
def test_a_source_changed_after_the_backup_is_refused(
    project: Path, statement: str, error: type[AppError], code: ErrorCode, reason: str
) -> None:
    store, record, evidence = prepared(project)
    try:
        tamper(project, statement)  # another program, ignoring the advisory lock
        before = file_state(project)
        with pytest.raises(error) as caught:
            attempt(store, TEST_A, evidence)
        assert caught.value.code is code and caught.value.detail["reason"] == reason
        assert file_state(project) == before  # refused before any change
    finally:
        store.close()
    assert backup_file(project, record).is_file()


def test_a_replaced_project_file_stops_the_migration(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store, _record, evidence = prepared(project)
    try:
        real = os.lstat

        def other_file(path: Any) -> os.stat_result:
            info = real(path)
            if Path(path) == project:
                return os.stat_result((info.st_mode, info.st_ino + 1, *tuple(info)[2:]))
            return info

        before = file_state(project)
        monkeypatch.setattr(os, "lstat", other_file)
        with pytest.raises(StorageError) as caught:
            attempt(store, TEST_A, evidence)
        monkeypatch.undo()
        assert caught.value.code is ErrorCode.LOCK_LOST and not store.is_usable  # the store refuses before writing
        assert file_state(project) == before
    finally:
        store.close()


def test_evidence_is_single_use(project: Path) -> None:
    store, _record, evidence = prepared(project)
    try:
        tamper(project, "UPDATE project_info SET description = 'x'")
        with pytest.raises(ValidationError):
            attempt(store, TEST_A, evidence)  # verified, found stale, consumed
        tamper(project, "UPDATE project_info SET description = ''")
        error = refused(project, lambda: attempt(store, TEST_A, evidence), InternalError, None)
        assert error.code is ErrorCode.BACKUP_EVIDENCE_INVALID and error.detail == {"reason": "already_used"}
    finally:
        store.close()


def test_evidence_cannot_be_reused_after_a_successful_run(project: Path) -> None:
    store, _record, evidence = prepared(project, TEST_B)
    try:
        assert attempt(store, TEST_A, evidence).to_version == V_A
        with pytest.raises(InternalError) as caught:
            attempt(store, TEST_B, evidence)
        assert caught.value.detail == {"reason": "already_used"}
    finally:
        store.close()


def _drop(path: Path) -> None:
    path.unlink()


def _flip_last_byte(path: Path) -> None:
    data = bytearray(path.read_bytes())
    data[-1] ^= 0xFF
    path.write_bytes(bytes(data))


def _truncate(path: Path) -> None:
    with open(path, "r+b") as handle:
        handle.truncate(path.stat().st_size - 512)


def _same_bytes_new_file(path: Path) -> None:
    data = path.read_bytes()
    path.unlink()
    path.write_bytes(data)  # identical content, but another file object


@pytest.mark.parametrize(
    ("damage", "reason"),
    [
        (_drop, "artifact_missing"),
        (_flip_last_byte, "artifact_changed"),
        (_truncate, "artifact_changed"),
        (_same_bytes_new_file, "artifact_replaced"),
    ],
    ids=["missing", "modified", "truncated", "replaced"],
)
def test_a_missing_or_altered_artifact_is_refused(project: Path, damage: Callable[[Path], None], reason: str) -> None:
    store, record, evidence = prepared(project)
    try:
        damage(backup_file(project, record))
        error = refused(
            project, lambda: attempt(store, TEST_A, evidence), ValidationError, ErrorCode.BACKUP_EVIDENCE_MISMATCH
        )
        assert error.detail == {"reason": reason}
    finally:
        store.close()


def test_an_artifact_open_for_writing_is_refused(project: Path) -> None:
    store, record, evidence = prepared(project)
    try:
        with open(backup_file(project, record), "r+b"):
            error = refused(
                project, lambda: attempt(store, TEST_A, evidence), ValidationError, ErrorCode.BACKUP_EVIDENCE_MISMATCH
            )
        assert error.detail == {"reason": "artifact_in_use"}
    finally:
        store.close()


def test_an_artifact_outside_the_project_backup_folder_is_refused(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, _record, evidence = prepared(project)
    try:
        monkeypatch.setattr(migrations, "backup_folder_for", lambda path: tmp_path / "otra-carpeta")
        error = refused(
            project, lambda: attempt(store, TEST_A, evidence), ValidationError, ErrorCode.BACKUP_EVIDENCE_MISMATCH
        )
        assert error.detail == {"reason": "artifact_relocated"}
    finally:
        store.close()


def test_the_backup_is_held_for_the_whole_run(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real_execute = WriteTransaction.execute
    blocked: list[str] = []
    artifact: list[Path] = []

    def during_step_3(self: WriteTransaction, sql: str, parameters: tuple[Any, ...] = ()) -> int:
        if sql.startswith("UPDATE code SET test_note"):
            (path,) = Path(f"{project}.backups").glob("*.aqda-backup")
            artifact.append(path)
            for action in (lambda: os.remove(path), lambda: open(path, "r+b").close(), lambda: path.rename(path)):
                try:
                    action()
                except PermissionError:
                    blocked.append("refused")
        return real_execute(self, sql, parameters)

    monkeypatch.setattr(WriteTransaction, "execute", during_step_3)
    assert run(project, TEST_B).to_version == V_B
    monkeypatch.undo()
    assert blocked == ["refused", "refused", "refused"]  # not deletable, writable or renamable during the run
    open(artifact[0], "r+b").close()  # released afterwards


# --- source validation, separate from the backup ----------------------------------------------------------------


def test_a_not_run_application_check_does_not_disqualify_the_backup(project: Path) -> None:
    assert run(project, TEST_A).to_version == V_A
    result = run(project, TEST_B)
    assert result.backup is not None and result.backup.schema_version == V_A
    assert (result.backup.verification, result.backup.application_check) == (
        Verification.STORAGE,
        ApplicationCheck.NOT_RUN,  # the first test version is not the current one: no backup-side application check
    )
    assert result.to_version == V_B


def test_application_violations_refuse_the_migration_and_keep_the_backup(project: Path) -> None:
    tamper(project, "UPDATE source_revision SET original_sha256 = '" + "0" * 64 + "'")
    before = file_state(project)
    with pytest.raises(IntegrityError) as caught:
        run(project, TEST_A)
    assert caught.value.code is ErrorCode.MIGRATION_PRECONDITION_FAILED
    assert caught.value.detail["reason"] == "application_violations"
    assert file_state(project) == before and read_header(project).user_version == V_BASE
    (entry,) = inspect_backups(project, lock=held(project)).backups
    assert entry.status == "recorded" and entry.record is not None
    assert entry.record.purpose is BackupPurpose.MIGRATION
    assert entry.record.application_check is ApplicationCheck.FAILED  # the backup is still a valid restore point


def test_review_only_findings_allow_the_migration_and_nothing_is_reanchored(project: Path) -> None:
    columns = (
        "document_id, original_bytes, original_sha256, original_filename, source_format, extractor_version,"
        " encoding, had_bom, eol_style, text, text_sha256, cp_length, nfc_stable, created_at"
    )
    tamper(
        project,
        f"INSERT INTO source_revision (id, seq, {columns}) SELECT '{new_id()}', 2, {columns} FROM source_revision",
    )
    store = open_source(project, TEST_A)
    try:
        review = PRODUCTION_SOURCE_CHECK(store)  # the checker a migration of this source runs
    finally:
        store.close()
    assert review.needs_review and review.is_sound  # quotations now point at a historical revision
    quotations_before = data(project)["quotations"]
    assert run(project, TEST_A).to_version == V_A
    assert data(project)["quotations"] == quotations_before  # still bound to the old revision: never re-anchored


@pytest.mark.parametrize(
    ("checker", "reason"),
    [
        (None, "application_check_unavailable"),
        (lambda store: report(complete=False), "application_check_incomplete"),
        (lambda store: report(level="fast"), "application_check_incomplete"),
        (lambda store: "not a report", "application_check_incomplete"),
        (
            lambda store: (_ for _ in ()).throw(IntegrityError(ErrorCode.DATABASE_CORRUPT)),
            "application_check_error",
        ),
        (lambda store: report(Violation(ViolationCode.PAGE_CORRUPTION, EntityKind.DATABASE)), "corruption"),
        (
            lambda store: report(Violation(ViolationCode.TEXT_DIGEST_MISMATCH, EntityKind.SOURCE_REVISION)),
            "application_violations",
        ),
    ],
    ids=["unavailable", "incomplete", "fast-only", "not-a-report", "error", "corruption", "violation"],
)
def test_the_source_checker_decides_eligibility(project: Path, checker: Any, reason: str) -> None:
    checks = () if checker is None else ((V_BASE, checker),)
    registry = chain(STEP_A, checks=checks)
    error = refused(project, lambda: run(project, registry), IntegrityError, ErrorCode.MIGRATION_PRECONDITION_FAILED)
    assert error.detail["reason"] == reason
    (entry,) = inspect_backups(project, lock=held(project)).backups  # the backup was taken first and is kept
    assert entry.status == "recorded"


def test_review_reported_by_a_checker_does_not_block(project: Path) -> None:
    review = report(Violation(ViolationCode.QUOTATION_ON_HISTORICAL_REVISION, EntityKind.QUOTATION, new_id()))
    registry = chain(STEP_A, checks=((V_BASE, lambda store: review),))
    assert run(project, registry).to_version == V_A


def test_the_v1_checker_keeps_v1_semantics_whatever_the_current_version(
    created_v1_project: ProjectFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = open_source(created_v1_project(), TEST_A)  # a genuine v1 project: this test is about v1 specifically
    try:
        monkeypatch.setattr(schema, "CURRENT_SCHEMA_VERSION", V_A)  # as if the next schema version had been introduced
        assert check_full_v1(store).is_clean  # still compares with schema v1
        with pytest.raises(ValueError):
            integrity.check_full(store)  # the current-version checker follows CURRENT_SCHEMA_VERSION
    finally:
        monkeypatch.undo()
        store.close()
    assert PRODUCTION_MIGRATIONS.source_check(1) is check_full_v1
    assert PRODUCTION_MIGRATIONS.source_check(V_A) is None
    assert TEST_B.source_check(V_A) is check_test_a


@pytest.mark.parametrize(
    "checks",
    [
        [(V_BASE, check_full_v1)],
        ((0, check_full_v1),),
        ((V_A + 1, check_full_v1),),
        ((V_BASE, check_full_v1), (V_BASE, check_full_v1)),
        ((V_BASE, "check"),),
        ((V_BASE,),),
        ((str(V_BASE), check_full_v1),),
    ],
)
def test_invalid_source_checks_are_refused(checks: Any) -> None:
    with pytest.raises(ValueError):
        chain(STEP_A, checks=checks)


def test_preconditions_are_checked_before_any_change(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    order: list[str] = []
    real_check = migrations._check_source
    real_step = migrations._apply_step

    def check(*args: Any, **kwargs: Any) -> None:
        order.append("source_check")
        real_check(*args, **kwargs)

    def step(*args: Any, **kwargs: Any) -> int | None:
        order.append("step")
        return real_step(*args, **kwargs)

    monkeypatch.setattr(migrations, "_check_source", check)
    monkeypatch.setattr(migrations, "_apply_step", step)
    run(project, TEST_B)
    assert order == ["source_check", "step", "step"]


# --- multi-step runs --------------------------------------------------------------------------------------------


def test_a_failed_later_step_reports_the_reached_version(project: Path) -> None:
    broken = chain(
        STEP_A,
        Migration(V_A, V_B, "test_broken", ("CREATE TABLE roto (",)),
        checks=(*PRODUCTION_CHECKS, (V_A, check_test_a)),
    )
    with pytest.raises(InternalError) as caught:
        run(project, broken)
    assert caught.value.code is ErrorCode.SQL_ERROR
    assert caught.value.detail["reached_version"] == V_A and caught.value.detail["failed_step"] == "test_broken"
    assert read_header(project).user_version == V_A  # the first test step legitimately committed


def test_another_connection_committing_between_steps_stops_the_run(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = migrations._apply_step

    def then_interfere(*args: Any, **kwargs: Any) -> int | None:
        result = real(*args, **kwargs)
        if kwargs["first"]:
            tamper(project, "UPDATE project_info SET description = 'entre pasos'")
        return result

    monkeypatch.setattr(migrations, "_apply_step", then_interfere)
    with pytest.raises(IntegrityError) as caught:
        run(project, TEST_B)
    assert caught.value.code is ErrorCode.MIGRATION_PRECONDITION_FAILED
    assert caught.value.detail == {
        "reason": "source_changed_during_migration",
        "reached_version": V_A,
        "failed_step": PROBE_B_NAME,
    }
    assert read_header(project).user_version == V_A


def test_an_unknown_commit_outcome_in_a_later_step_is_reported_as_uncertain(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = migrations._apply_step

    def uncertain(*args: Any, **kwargs: Any) -> int | None:
        if not kwargs["first"]:
            raise StorageError(ErrorCode.COMMIT_OUTCOME_UNKNOWN, detail={"cause": "IO_FAILURE"})
        return real(*args, **kwargs)

    monkeypatch.setattr(migrations, "_apply_step", uncertain)
    with pytest.raises(StorageError) as caught:
        run(project, TEST_B)
    assert caught.value.detail["reached_version"] == V_A and caught.value.detail["next_version_uncertain"] is True


def test_ordinary_opening_never_calls_the_migration_engine(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("open_project must never migrate")

    for name in ("_migrate", "_migrate_with_evidence", "_take_pre_migration_backup", "_apply_step"):
        monkeypatch.setattr(migrations, name, forbidden)
    monkeypatch.setattr(schema, "CURRENT_SCHEMA_VERSION", V_A)
    with pytest.raises(UnsupportedContent) as caught:
        open_project(project, lock=held(project))
    assert caught.value.code is ErrorCode.MIGRATION_REQUIRED
    assert not Path(f"{project}.backups").exists()  # not even a backup


# --- successful migrations ----------------------------------------------------------------------------------------


def test_migration_to_v2_keeps_every_record(project: Path) -> None:
    before = data(project)
    result = run(project, TEST_A, AUTO)
    assert result == MigrationResult(V_BASE, V_A, (PROBE_A_NAME,))
    after = data(project)
    assert after["version"] == read_header(project).user_version == V_A
    assert {k: v for k, v in after.items() if k not in {"version", "schema"}} == {
        k: v for k, v in before.items() if k not in {"version", "schema"}
    }
    assert tuple(after["schema"]) == TEST_A.expected_schema(V_A)
    assert not Path(f"{project}-journal").exists()
    # Already current for this chain: nothing to do, no evidence needed, nothing written.
    state = file_state(project)
    assert run(project, TEST_A, None) == MigrationResult(V_A, V_A, ())
    assert file_state(project) == state


def test_two_steps_run_in_order_with_one_evidence(project: Path) -> None:
    before = data(project)
    result = run(project, TEST_B, AUTO)
    assert result == MigrationResult(V_BASE, V_B, (PROBE_A_NAME, PROBE_B_NAME))
    after = data(project)
    assert after["version"] == V_B and tuple(after["schema"]) == TEST_B.expected_schema(V_B)
    assert after["quotations"] == before["quotations"] and after["revisions"] == before["revisions"]
    conn = sqlite3.connect(project, autocommit=True)
    try:
        assert {row[0] for row in conn.execute("SELECT test_note FROM code")} == {"migrado"}  # step 3 ran after step 2
    finally:
        conn.close()


def test_ordinary_opening_never_migrates(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # A newer file than this build knows is refused, even when it is a valid migrated project.
    run(project, TEST_A, AUTO)
    state = file_state(project)
    with pytest.raises(UnsupportedContent) as future:
        open_project(project, lock=held(project))
    assert future.value.code is ErrorCode.FUTURE_SCHEMA_VERSION
    assert file_state(project) == state


def test_older_file_is_refused_by_open_project_and_left_alone(
    created_project: ProjectFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = created_project()
    monkeypatch.setattr(schema, "CURRENT_SCHEMA_VERSION", V_A)
    state = file_state(path)
    with pytest.raises(UnsupportedContent) as older:
        open_project(path, lock=held(path))
    assert older.value.code is ErrorCode.MIGRATION_REQUIRED
    assert file_state(path) == state and read_header(path).user_version == V_BASE


def test_production_migration_has_nothing_to_do(project: Path) -> None:
    state = file_state(project)
    assert migrate_project(project, lock=held(project)) == MigrationResult(V_BASE, V_BASE, ())
    assert file_state(project) == state


# --- failures ---------------------------------------------------------------------------------------------------


def test_failure_in_the_middle_of_ddl_rolls_back(project: Path) -> None:
    broken = chain(Migration(V_BASE, V_A, "test_broken", (*STEP_A.statements[:2], "CREATE TABLE roto (")))
    evidence = AUTO
    refused(project, lambda: run(project, broken, evidence), InternalError, ErrorCode.SQL_ERROR)


def test_verification_failure_before_commit_rolls_back(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real = migrations._require_schema

    def failing(q: Any, registry: MigrationRegistry, version: int, *, phase: str) -> None:
        if phase == "result":
            raise IntegrityError(ErrorCode.MIGRATION_VERIFICATION_FAILED, detail={"reason": "injected"})
        real(q, registry, version, phase=phase)

    monkeypatch.setattr(migrations, "_require_schema", failing)
    evidence = AUTO
    refused(project, lambda: run(project, TEST_A, evidence), IntegrityError, ErrorCode.MIGRATION_VERIFICATION_FAILED)


def test_deferred_foreign_key_violation_is_caught_before_commit(project: Path) -> None:
    dangling = registry_with(
        "PRAGMA defer_foreign_keys = ON",
        "UPDATE coding SET code_id = '00000000-0000-0000-0000-000000000000'",
    )
    evidence = AUTO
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
    evidence = AUTO
    refused(project, lambda: run(project, dangling, evidence), StorageError, ErrorCode.COMMIT_FAILED)


@pytest.mark.parametrize("interrupt", [KeyboardInterrupt, RuntimeError])
def test_interrupted_step_rolls_back(
    project: Path, monkeypatch: pytest.MonkeyPatch, interrupt: type[BaseException]
) -> None:
    real_execute = WriteTransaction.execute
    calls = {"n": 0}

    def interrupting(self: WriteTransaction, sql: str, parameters: tuple[Any, ...] = ()) -> int:
        calls["n"] += 1
        if sql.startswith("CREATE INDEX test_probe_by_author"):
            raise interrupt()
        return real_execute(self, sql, parameters)

    monkeypatch.setattr(WriteTransaction, "execute", interrupting)
    evidence = AUTO
    refused(project, lambda: run(project, TEST_A, evidence), interrupt, None)
    assert calls["n"] >= 2  # the first DDL statement had run before the interruption


def test_a_failed_later_step_keeps_the_last_committed_version(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real_execute = WriteTransaction.execute

    def failing_step_3(self: WriteTransaction, sql: str, parameters: tuple[Any, ...] = ()) -> int:
        if sql.startswith("UPDATE code SET test_note"):
            raise RuntimeError("fallo en el paso 3")
        return real_execute(self, sql, parameters)

    monkeypatch.setattr(WriteTransaction, "execute", failing_step_3)
    before = data(project)
    with pytest.raises(RuntimeError) as caught:
        run(project, TEST_B, AUTO)
    monkeypatch.undo()
    assert f"migration reached_version={V_A} failed_step={PROBE_B_NAME}" in caught.value.__notes__
    after = data(project)
    assert after["version"] == V_A and tuple(after["schema"]) == TEST_B.expected_schema(V_A)  # first step only
    assert after["quotations"] == before["quotations"] and after["codings"] == before["codings"]


def test_unexpected_starting_version_inside_the_step(project: Path) -> None:
    store, _project_id = migrations._open_for_migration(project, TEST_B, lock=held(project), policy=POLICY)
    try:
        with pytest.raises(IntegrityError) as caught:
            migrations._apply_step(store, TEST_B, STEP_B, evidence=None, first=False)
    finally:
        store.close()
    assert caught.value.code is ErrorCode.MIGRATION_PRECONDITION_FAILED
    assert caught.value.detail == {"reason": "user_version", "found": V_BASE, "expected": V_A}
    assert read_header(project).user_version == V_BASE


# --- source preconditions -----------------------------------------------------------------------------------------


def tamper(path: Path, *statements: str) -> None:
    conn = sqlite3.connect(path, autocommit=True)  # plain test connection: foreign keys OFF unless turned on
    try:
        for statement in statements:
            conn.execute(statement)
    finally:
        conn.close()


def test_future_version_is_refused(project: Path) -> None:
    run(project, TEST_B, AUTO)
    state = file_state(project)
    with pytest.raises(UnsupportedContent) as caught:
        run(project, TEST_A, None)
    assert caught.value.code is ErrorCode.FUTURE_SCHEMA_VERSION
    assert file_state(project) == state


def test_unexpected_source_schema_is_refused(project: Path) -> None:
    tamper(project, "CREATE TABLE extra (x TEXT)")
    evidence = AUTO
    error = refused(project, lambda: run(project, TEST_A, evidence), IntegrityError, ErrorCode.SCHEMA_MISMATCH)
    assert error.detail["reason"] == "source_schema"


def test_version_number_without_its_schema_is_refused(project: Path) -> None:
    tamper(project, f"PRAGMA user_version = {V_A}")  # claims the next version, holds the old schema
    state = file_state(project)
    with pytest.raises(IntegrityError) as caught:
        run(project, TEST_B, AUTO)
    assert caught.value.code is ErrorCode.SCHEMA_MISMATCH
    assert file_state(project) == state


def test_foreign_key_inconsistency_is_refused(project: Path) -> None:
    tamper(project, "DELETE FROM code WHERE parent_id IS NOT NULL")  # foreign keys OFF: its coding now dangles
    state = file_state(project)
    with pytest.raises(IntegrityError) as caught:
        run(project, TEST_A, AUTO)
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
        run(crashed, TEST_A, None)
    assert caught.value.code is ErrorCode.RECOVERY_REQUIRED
    assert snapshot(project.parent) == before


def test_policy_is_the_hardened_project_policy(project: Path) -> None:
    store, _ = migrations._open_for_migration(
        project, TEST_A, lock=held(project), policy=ConnectionPolicy(busy_timeout_ms=50)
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
        lambda: with_evidence(project, TEST_A, None),
        lambda: run(project, chain(STEP_A, checks=())),  # no source check for the starting version
        lambda: run(project, registry_with("CREATE TABLE roto ("), AUTO),
        lambda: run(project.with_name("falta.aspicio"), TEST_A, None),
    ]
    for attempt in attempts:
        try:
            attempt()
        except AppError as exc:
            errors.append(exc)
    tamper(project, f'CREATE TABLE "{SECRET_CODE}" ("{SECRET_TEXT}" TEXT)')
    try:
        run(project, TEST_A, AUTO)
    except AppError as exc:
        errors.append(exc)
    assert len(errors) == 5
    for error in errors:
        assert error.__cause__ is None and (error.__context__ is None or error.__suppress_context__)
        rendered = f"{error} {error!r} {dict(error.detail)!r}"
        for secret in (SECRET_TEXT, SECRET_CODE, str(project.parent), *secret_strings):
            assert secret not in rendered


def test_a_migration_never_recomputes_nfc_stable(project: Path) -> None:
    """UNICODE_CONTRACT 2a: stored flags are historical. One that today's Unicode database would compute differently
    stays exactly as stored through a migration, and no check reports it."""
    tamper(project, "UPDATE source_revision SET nfc_stable = 1 - nfc_stable")
    before = data(project)["revisions"]
    assert run(project, TEST_A).to_version == V_A
    after = data(project)["revisions"]
    assert after == before and [r.nfc_stable for r in after] == [r.nfc_stable for r in before]
