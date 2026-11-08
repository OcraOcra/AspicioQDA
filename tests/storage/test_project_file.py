"""Creating and opening project files (Step 3.3, DATA_MODEL §2.2).

Damaged, foreign and tampered files are made with plain ``sqlite3`` (test code). Every refusal must leave the folder
exactly as it was: same file names, same bytes.
"""

import os
import shutil
import sqlite3
import stat
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from aspicioqda.domain.errors import (
    AppError,
    ErrorCode,
    IntegrityError,
    InternalError,
    StorageError,
    UnsupportedContent,
    ValidationError,
)
from aspicioqda.domain.ids import AuthorId, ProjectId
from aspicioqda.domain.records import Author, ProjectInfo, Timestamp
from aspicioqda.storage import project_file, schema
from aspicioqda.storage.connection import ConnectionPolicy
from aspicioqda.storage.header import APPLICATION_ID, read_header
from aspicioqda.storage.locking import ProjectLock
from aspicioqda.storage.project_file import create_project, open_project, validate_project_file_name
from aspicioqda.storage.schema import SCHEMA_V1, expected_schema
from aspicioqda.storage.transaction import WriteTransaction

type Snapshot = Callable[[Path], tuple[list[str], dict[str, str]]]
type ProjectFactory = Callable[..., Path]
type LockFor = Callable[[Path], ProjectLock]

A = AuthorId("0b4f6c1e-2d3a-4b5c-8d9e-0f1a2b3c4d5e")
P = ProjectId("6b0f2c7e-8d9a-4b12-a354-6f708192a3b4")
T = Timestamp("2026-11-04T09:15:00.250Z")
UNICODE_NAME = (
    "Proyecto Jose\N{COMBINING ACUTE ACCENT} \U0001f468\N{ZERO WIDTH JOINER}\U0001f469\N{ZERO WIDTH JOINER}\U0001f467"
    " \U0001f1e8\U0001f1f7\N{LINE SEPARATOR}a\U0000feffb \U0000ffff\U0000e000\U0010fffd"
)
UNICODE_AUTHOR = "Mar\N{LATIN SMALL LETTER I WITH ACUTE}a \U0001f44b\U0001f3fd e\N{COMBINING ACUTE ACCENT}"
DESCRIPTION = "L\N{LATIN SMALL LETTER I WITH ACUTE}nea 1\r\nL\N{LATIN SMALL LETTER I WITH ACUTE}nea 2\r  final "


def make(
    name: str = "Proyecto", description: str = "", author_name: str = "Investigadora"
) -> tuple[ProjectInfo, Author]:
    return ProjectInfo(P, name, description, T, A, T, A), Author(A, author_name)


def raw(path: Path) -> sqlite3.Connection:
    """A plain test connection (no AspicioQDA policy) used to tamper with a file."""
    return sqlite3.connect(path, autocommit=True)


def tamper(path: Path, *statements: str) -> None:
    conn = raw(path)
    try:
        for statement in statements:
            conn.execute(statement)
    finally:
        conn.close()


def project_rows(path: Path, lock: ProjectLock) -> list[tuple[Any, ...]]:
    store = open_project(path, lock=lock)
    try:
        with store.read() as read:
            return read.query(
                "SELECT p.id, p.name, p.description, p.created_at, p.created_by, p.modified_at, p.modified_by,"
                " a.id, a.display_name FROM project_info p JOIN author a ON a.id = p.created_by"
            )
    finally:
        store.close()


def refused(
    path: Path, snapshot: Snapshot, lock_for: LockFor, error: type[AppError], code: ErrorCode, **kwargs: Any
) -> AppError:
    """Opening ``path`` under its lock fails with ``code`` and leaves its folder byte-for-byte unchanged.

    The lock is taken before the first snapshot, so the lock file is part of both snapshots.
    """
    lock = lock_for(path)
    before = snapshot(path.parent)
    with pytest.raises(error) as caught:
        open_project(path, lock=lock, **kwargs)
    assert caught.value.code is code
    assert snapshot(path.parent) == before
    return caught.value


# --- creation and reopening -----------------------------------------------------------------------------------------


def test_create_close_reopen_keeps_every_value_exactly(tmp_path: Path, lock_for: LockFor) -> None:
    target = tmp_path / "estudio.aspicio"
    info, author = make(UNICODE_NAME, DESCRIPTION, UNICODE_AUTHOR)
    store = create_project(target, info, author, lock=lock_for(target))
    try:
        assert store.is_usable
        assert store.header is not None and store.header.user_version == schema.CURRENT_SCHEMA_VERSION
    finally:
        store.close()
    expected = [(P, UNICODE_NAME, DESCRIPTION, T, A, T, A, A, UNICODE_AUTHOR)]
    assert project_rows(target, lock_for(target)) == expected
    assert project_rows(target, lock_for(target)) == expected  # a second reopen changes nothing either
    # no temporary file, no journal; only the project's persistent lock file
    assert sorted(p.name for p in tmp_path.iterdir()) == ["estudio.aspicio", "estudio.aspicio.lock"]


def test_created_file_identity_and_schema(created_project: ProjectFactory) -> None:
    path = created_project()
    header = read_header(path)
    assert (header.application_id, header.user_version, header.encoding_name, header.is_wal) == (
        APPLICATION_ID,
        schema.CURRENT_SCHEMA_VERSION,
        "UTF-8",
        False,
    )
    conn = raw(path)
    try:
        actual = conn.execute("SELECT type, name, tbl_name, sql FROM sqlite_schema ORDER BY name").fetchall()
        journal = conn.execute("PRAGMA journal_mode").fetchone()
    finally:
        conn.close()
    assert tuple(actual) == expected_schema(schema.CURRENT_SCHEMA_VERSION)
    assert journal == ("delete",)


def test_opening_never_writes(created_project: ProjectFactory, snapshot: Snapshot, lock_for: LockFor) -> None:
    path = created_project()
    before = snapshot(path.parent)
    mtime = path.stat().st_mtime_ns
    store = open_project(path, lock=lock_for(path))
    with store.read() as read:
        read.query("SELECT * FROM project_info")
    store.close()
    assert snapshot(path.parent) == before
    assert path.stat().st_mtime_ns == mtime


def test_existing_target_is_never_replaced(
    created_project: ProjectFactory, snapshot: Snapshot, lock_for: LockFor
) -> None:
    path = created_project()
    before = snapshot(path.parent)
    info, author = make("Otro proyecto")
    with pytest.raises(StorageError) as caught:
        create_project(path, info, author, lock=lock_for(path))
    assert caught.value.code is ErrorCode.ALREADY_EXISTS
    assert snapshot(path.parent) == before


@pytest.mark.parametrize("suffix", ["-journal", "-wal", "-shm"])
def test_existing_companion_file_is_refused(tmp_path: Path, snapshot: Snapshot, suffix: str, lock_for: LockFor) -> None:
    target = tmp_path / "nuevo.aspicio"
    Path(f"{target}{suffix}").write_bytes(b"restos")
    lock = lock_for(target)
    before = snapshot(tmp_path)
    with pytest.raises(StorageError) as caught:
        create_project(target, *make(), lock=lock)
    assert caught.value.code is ErrorCode.ALREADY_EXISTS
    assert caught.value.detail == {"reason": "companion_files"}
    assert snapshot(tmp_path) == before


def test_existing_folder_and_missing_parent_are_refused(tmp_path: Path, lock_for: LockFor) -> None:
    (tmp_path / "carpeta.aspicio").mkdir()
    with pytest.raises(StorageError) as folder:
        create_project(tmp_path / "carpeta.aspicio", *make(), lock=lock_for(tmp_path / "carpeta.aspicio"))
    assert folder.value.code is ErrorCode.ALREADY_EXISTS
    with pytest.raises(StorageError) as parent:
        create_project(
            tmp_path / "no-existe" / "p.aspicio", *make(), lock=lock_for(tmp_path / "no-existe" / "p.aspicio")
        )
    assert parent.value.code is ErrorCode.NOT_FOUND
    assert not (tmp_path / "no-existe").exists()


def test_relative_and_unc_targets_are_refused(tmp_path: Path, lock_for: LockFor) -> None:
    for target in (Path("relativo.aspicio"), Path("//servidor/recurso/p.aspicio")):
        with pytest.raises(StorageError) as caught:
            create_project(target, *make(), lock=lock_for(target))
        assert caught.value.code is ErrorCode.UNSUPPORTED_LOCATION
    assert not Path("relativo.aspicio").exists()


@pytest.mark.parametrize(
    ("name", "reason"),
    [
        ("CON", "reserved_name"),
        ("con.aspicio", "reserved_name"),
        ("Nul.tar.gz", "reserved_name"),
        ("COM1.aspicio", "reserved_name"),
        ("lpt9", "reserved_name"),
        ("COM\N{SUPERSCRIPT TWO}.aspicio", "reserved_name"),
        ("CONIN$", "reserved_name"),
        ("a<b.aspicio", "forbidden_character"),
        ("a>b", "forbidden_character"),
        ("a:b", "forbidden_character"),
        ('a"b', "forbidden_character"),
        ("a|b", "forbidden_character"),
        ("a?b", "forbidden_character"),
        ("a*b", "forbidden_character"),
        ("tab\tname", "forbidden_character"),
        ("salto\nlinea", "forbidden_character"),
        ("punto.", "trailing_dot_or_space"),
        ("espacio ", "trailing_dot_or_space"),
        ("..", "empty"),
        ("", "empty"),
        ("x" * 201, "too_long"),  # checked without creating anything (a deep test folder would exceed MAX_PATH)
        ("x" * 199 + "\U0001f6b2", "too_long"),
        ("\U0001f6b2" * 101, "too_long"),  # 202 UTF-16 code units
        ("a\ud800b", "lone_surrogate"),
    ],
)
def test_invalid_file_names(name: str, reason: str) -> None:
    with pytest.raises(ValidationError) as caught:
        validate_project_file_name(name)
    assert caught.value.code is ErrorCode.INVALID_FILE_NAME
    assert caught.value.detail == {"reason": reason}


@pytest.mark.parametrize(
    "name",
    [
        "proyecto.aspicio",
        "Estudio cualitativo 2026 (v2).aspicio",
        "Jose\N{COMBINING ACUTE ACCENT} \U0001f6b2.aspicio",
        "CONSOLA.aspicio",
        "COM10.aspicio",
        "x" * 60,
        ".oculto",
    ],
)
def test_valid_file_names(tmp_path: Path, name: str, lock_for: LockFor) -> None:
    validate_project_file_name(name)
    store = create_project(tmp_path / name, *make(), lock=lock_for(tmp_path / name))
    store.close()
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted([name, f"{name}.lock"])  # the name is kept exactly


def test_reserved_name_is_refused_before_touching_the_folder(
    tmp_path: Path, snapshot: Snapshot, lock_for: LockFor
) -> None:
    before = snapshot(tmp_path)
    with pytest.raises(ValidationError):
        create_project(tmp_path / "aux.aspicio", *make(), lock=lock_for(tmp_path / "aux.aspicio"))
    assert snapshot(tmp_path) == before


def test_project_must_be_attributed_to_its_author(tmp_path: Path, lock_for: LockFor) -> None:
    info, _ = make()
    other = Author(AuthorId("0b4f6c1e-2d3a-4b5c-8d9e-0f1a2b3c4d5f"), "Otra")
    with pytest.raises(ValidationError) as caught:
        create_project(tmp_path / "p.aspicio", info, other, lock=lock_for(tmp_path / "p.aspicio"))
    assert caught.value.detail == {"reason": "project_author_mismatch"}
    assert [p.name for p in tmp_path.iterdir()] == ["p.aspicio.lock"]  # nothing but the lock taken beforehand


# --- atomic creation: injected failures -----------------------------------------------------------------------------


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    """A folder with one unrelated file that a failed creation must not touch."""
    work = tmp_path / "trabajo"
    work.mkdir()
    (work / "notas.txt").write_bytes(b"Notas ajenas al proyecto\r\n")
    return work


REAL_INITIALIZE = project_file._initialize


def _partial_schema_then(error: BaseException) -> Callable[[WriteTransaction, ProjectInfo, Author], None]:
    def initialize(tx: WriteTransaction, info: ProjectInfo, author: Author) -> None:
        for statement in SCHEMA_V1[:4]:
            tx.execute(statement)
        tx.execute(f"PRAGMA application_id = {APPLICATION_ID}")
        tx.execute("PRAGMA user_version = 1")
        raise error

    return initialize


def _broken_ddl(tx: WriteTransaction, info: ProjectInfo, author: Author) -> None:
    for statement in SCHEMA_V1[:3]:
        tx.execute(statement)
    tx.execute("CREATE TABLE roto (")


def _commit_fails(tx: WriteTransaction, info: ProjectInfo, author: Author) -> None:
    REAL_INITIALIZE(tx, info, author)
    tx.execute("PRAGMA defer_foreign_keys = ON")
    tx.execute(
        "INSERT INTO coding (id, quotation_id, code_id, created_at, created_by) VALUES (?, ?, ?, ?, ?)",
        (
            "5a9e1b6d-7c8f-4a01-9243-5e6f708192a3",
            "3e7c9f4b-5a6d-4e8f-b021-3c4d5e6f7081",
            "4f8d0a5c-6b7e-4f90-8132-4d5e6f708192",
            T,
            A,
        ),
    )


@pytest.mark.parametrize(
    ("initialize", "error", "code"),
    [
        (_partial_schema_then(RuntimeError("fallo")), RuntimeError, None),
        (_partial_schema_then(KeyboardInterrupt()), KeyboardInterrupt, None),
        (_broken_ddl, InternalError, ErrorCode.SQL_ERROR),
        (_commit_fails, StorageError, ErrorCode.COMMIT_FAILED),
    ],
    ids=["exception", "keyboard-interrupt", "sql-error", "commit-fails"],
)
def test_failed_creation_leaves_nothing_behind(
    folder: Path,
    snapshot: Snapshot,
    monkeypatch: pytest.MonkeyPatch,
    initialize: Callable[[WriteTransaction, ProjectInfo, Author], None],
    error: type[BaseException],
    code: ErrorCode | None,
    lock_for: LockFor,
) -> None:
    monkeypatch.setattr(project_file, "_initialize", initialize)
    lock = lock_for(folder / "nuevo.aspicio")
    before = snapshot(folder)
    with pytest.raises(error) as caught:
        create_project(folder / "nuevo.aspicio", *make(), lock=lock)
    if code is not None:
        assert isinstance(caught.value, AppError) and caught.value.code is code
    assert snapshot(folder) == before  # no target, no temporary file, no journal; the unrelated file is intact


@pytest.mark.parametrize("initialize", [_partial_schema_then(RuntimeError("fallo")), _broken_ddl])
def test_creation_transaction_is_atomic(
    folder: Path,
    monkeypatch: pytest.MonkeyPatch,
    initialize: Callable[[WriteTransaction, ProjectInfo, Author], None],
    lock_for: LockFor,
) -> None:
    """With cleanup disabled, the abandoned temporary file holds no schema object and no identifiers."""
    monkeypatch.setattr(project_file, "_initialize", initialize)
    monkeypatch.setattr(project_file, "_remove_own_files", lambda temporary: None)
    with pytest.raises((RuntimeError, InternalError)):
        create_project(folder / "nuevo.aspicio", *make(), lock=lock_for(folder / "nuevo.aspicio"))
    leftovers = [p for p in folder.iterdir() if p.name not in {"notas.txt", "nuevo.aspicio.lock"}]
    assert len(leftovers) == 1 and leftovers[0].name.startswith("nuevo.aspicio.creating-")
    conn = raw(leftovers[0])
    try:
        state = conn.execute(
            "SELECT (SELECT count(*) FROM sqlite_schema), (SELECT * FROM pragma_user_version),"
            " (SELECT * FROM pragma_application_id)"
        ).fetchone()
    finally:
        conn.close()
    assert state == (0, 0, 0)
    assert not (folder / "nuevo.aspicio").exists()


def test_failed_verification_removes_the_temporary_file(
    folder: Path,
    snapshot: Snapshot,
    monkeypatch: pytest.MonkeyPatch,
    lock_for: LockFor,
) -> None:
    def failing(read: object) -> None:
        raise IntegrityError(ErrorCode.SCHEMA_MISMATCH, detail={"reason": "injected"})

    monkeypatch.setattr(project_file, "_verify_new_file", failing)
    lock = lock_for(folder / "nuevo.aspicio")
    before = snapshot(folder)
    with pytest.raises(IntegrityError):
        create_project(folder / "nuevo.aspicio", *make(), lock=lock)
    assert snapshot(folder) == before


def test_target_created_before_the_rename_is_kept(
    folder: Path,
    snapshot: Snapshot,
    monkeypatch: pytest.MonkeyPatch,
    lock_for: LockFor,
) -> None:
    """Another program creates the target while the project is being built: its file wins, ours is removed."""
    target = folder / "nuevo.aspicio"
    real_verify = project_file._verify_new_file

    def verify_then_race(read: Any) -> None:
        real_verify(read)
        target.write_bytes(b"archivo de otro programa")

    monkeypatch.setattr(project_file, "_verify_new_file", verify_then_race)
    with pytest.raises(StorageError) as caught:
        create_project(target, *make(), lock=lock_for(target))
    assert caught.value.code is ErrorCode.ALREADY_EXISTS
    assert target.read_bytes() == b"archivo de otro programa"
    assert sorted(p.name for p in folder.iterdir()) == ["notas.txt", "nuevo.aspicio", "nuevo.aspicio.lock"]


def test_rename_never_replaces_a_target_that_appears_at_the_last_moment(
    folder: Path,
    monkeypatch: pytest.MonkeyPatch,
    lock_for: LockFor,
) -> None:
    """The final check passed, then the target appeared: the rename itself refuses to replace it."""
    target = folder / "nuevo.aspicio"
    real_rename = project_file._rename_no_replace

    def race_then_rename(source: Path, destination: Path) -> None:
        destination.write_bytes(b"archivo de otro programa")
        real_rename(source, destination)

    monkeypatch.setattr(project_file, "_rename_no_replace", race_then_rename)
    with pytest.raises(StorageError) as caught:
        create_project(target, *make(), lock=lock_for(target))
    assert caught.value.code is ErrorCode.ALREADY_EXISTS
    assert target.read_bytes() == b"archivo de otro programa"
    assert sorted(p.name for p in folder.iterdir()) == ["notas.txt", "nuevo.aspicio", "nuevo.aspicio.lock"]


def test_failure_after_the_rename_keeps_the_complete_project(
    folder: Path, monkeypatch: pytest.MonkeyPatch, lock_for: LockFor
) -> None:
    def failing_open(path: Path, **kwargs: object) -> None:
        raise StorageError(ErrorCode.IO_FAILURE, detail={"reason": "injected"})

    target = folder / "nuevo.aspicio"
    real_open = project_file.open_project
    monkeypatch.setattr(project_file, "open_project", failing_open)
    with pytest.raises(StorageError):
        create_project(target, *make(), lock=lock_for(target))
    monkeypatch.setattr(project_file, "open_project", real_open)
    assert project_rows(target, lock_for(target))[0][1] == "Proyecto"  # complete, valid and never deleted


# --- opening: refusals ----------------------------------------------------------------------------------------------


def test_missing_file_and_folder(tmp_path: Path, lock_for: LockFor) -> None:
    with pytest.raises(StorageError) as missing:
        open_project(tmp_path / "no-existe.aspicio", lock=lock_for(tmp_path / "no-existe.aspicio"))
    assert missing.value.code is ErrorCode.NOT_FOUND
    assert not (tmp_path / "no-existe.aspicio").exists()
    directory = tmp_path / "carpeta.aspicio"
    directory.mkdir()
    with pytest.raises(StorageError) as folder:
        open_project(directory, lock=lock_for(directory))
    assert folder.value.code is ErrorCode.NOT_A_FILE


def test_non_sqlite_and_foreign_files_are_refused(tmp_path: Path, snapshot: Snapshot, lock_for: LockFor) -> None:
    text = tmp_path / "texto.aspicio"
    text.write_bytes(("Entrevista con la participante 7. " * 10).encode())
    refused(text, snapshot, lock_for, ValidationError, ErrorCode.NOT_A_PROJECT)
    foreign = tmp_path / "ajeno.sqlite"
    tamper(foreign, "CREATE TABLE t (x)")
    refused(foreign, snapshot, lock_for, ValidationError, ErrorCode.NOT_A_PROJECT)


def test_unset_and_future_versions_are_refused(
    created_project: ProjectFactory, snapshot: Snapshot, lock_for: LockFor
) -> None:
    unset = created_project("sin-version.aspicio")
    tamper(unset, "PRAGMA user_version = 0")
    refused(unset, snapshot, lock_for, ValidationError, ErrorCode.NOT_A_PROJECT)
    future = created_project("futuro.aspicio")
    current = schema.CURRENT_SCHEMA_VERSION
    tamper(future, f"PRAGMA user_version = {current + 1}")
    error = refused(future, snapshot, lock_for, UnsupportedContent, ErrorCode.FUTURE_SCHEMA_VERSION)
    assert error.detail == {"found": current + 1, "supported": current}


def test_older_version_requires_a_migration_and_nothing_is_applied(
    created_project: ProjectFactory,
    snapshot: Snapshot,
    monkeypatch: pytest.MonkeyPatch,
    lock_for: LockFor,
) -> None:
    path = created_project()
    created = schema.CURRENT_SCHEMA_VERSION  # the version the project was built with
    monkeypatch.setattr(schema, "CURRENT_SCHEMA_VERSION", created + 1)
    error = refused(path, snapshot, lock_for, UnsupportedContent, ErrorCode.MIGRATION_REQUIRED)
    assert error.detail == {"found": created, "current": created + 1}
    assert read_header(path).user_version == created


def _hot_journal_copy(path: Path) -> Path:
    """Copy a v1 project together with the rollback journal of a transaction left open (a crash leftover)."""
    conn = raw(path)
    try:
        conn.execute("PRAGMA cache_size = 2")
        conn.execute("BEGIN IMMEDIATE")
        for i in range(200):
            conn.execute("INSERT INTO author VALUES (?, ?)", (f"0b4f6c1e-2d3a-4b5c-8d9e-{i:012x}", "x" * 2000))
        journal = Path(f"{path}-journal")
        assert journal.exists(), "the fixture needs a spilled rollback journal"
        target = path.with_name("recuperar.aspicio")
        shutil.copyfile(path, target)
        shutil.copyfile(journal, Path(f"{target}-journal"))
        conn.execute("ROLLBACK")
    finally:
        conn.close()
    return target


def test_hot_journal_is_refused_and_never_recovered(
    created_project: ProjectFactory, snapshot: Snapshot, lock_for: LockFor
) -> None:
    crashed = _hot_journal_copy(created_project())
    error = refused(crashed, snapshot, lock_for, StorageError, ErrorCode.RECOVERY_REQUIRED)
    assert error.detail == {"reason": "rollback_journal_present"}


def test_wal_files_are_refused(created_project: ProjectFactory, snapshot: Snapshot, lock_for: LockFor) -> None:
    wal = created_project("wal.aspicio")
    tamper(wal, "PRAGMA journal_mode = WAL")
    refused(wal, snapshot, lock_for, UnsupportedContent, ErrorCode.UNSUPPORTED_FILE_FORMAT)
    companion = created_project("companion.aspicio")
    Path(f"{companion}-wal").write_bytes(b"")
    refused(companion, snapshot, lock_for, UnsupportedContent, ErrorCode.UNSUPPORTED_FILE_FORMAT)


def test_read_only_file_is_refused(created_project: ProjectFactory, snapshot: Snapshot, lock_for: LockFor) -> None:
    path = created_project()
    os.chmod(path, stat.S_IREAD)
    try:
        refused(path, snapshot, lock_for, StorageError, ErrorCode.READ_ONLY)
    finally:
        os.chmod(path, stat.S_IREAD | stat.S_IWRITE)


@pytest.mark.parametrize(
    ("statements", "detail"),
    [
        (["CREATE TABLE extra (x TEXT) STRICT"], {"missing": 0, "unexpected": 1, "changed": 0}),
        (["CREATE INDEX extra_index ON author (display_name)"], {"missing": 0, "unexpected": 1, "changed": 0}),
        (["CREATE VIEW extra_view AS SELECT 1"], {"missing": 0, "unexpected": 1, "changed": 0}),
        (
            ["CREATE TRIGGER extra_trigger AFTER INSERT ON author BEGIN SELECT 1; END"],
            {"missing": 0, "unexpected": 1, "changed": 0},
        ),
        (["CREATE VIRTUAL TABLE notas USING fts5(cuerpo)"], None),  # plus its shadow tables
        (["DROP INDEX coding_by_code"], {"missing": 1, "unexpected": 0, "changed": 0}),
        (["ALTER TABLE code ADD COLUMN extra TEXT"], {"missing": 0, "unexpected": 0, "changed": 1}),
        (
            ["DROP VIEW current_revision", "CREATE VIEW current_revision AS SELECT * FROM source_revision"],
            {"missing": 0, "unexpected": 0, "changed": 1},
        ),
    ],
    ids=["table", "index", "view", "trigger", "fts5", "missing-index", "changed-table", "changed-view"],
)
def test_unexpected_schema_is_refused(
    created_project: ProjectFactory,
    snapshot: Snapshot,
    statements: list[str],
    detail: dict[str, int] | None,
    lock_for: LockFor,
) -> None:
    path = created_project()
    tamper(path, *statements)
    error = refused(path, snapshot, lock_for, IntegrityError, ErrorCode.SCHEMA_MISMATCH)
    if detail is not None:
        assert error.detail == detail
    else:
        unexpected = error.detail["unexpected"]
        assert isinstance(unexpected, int) and unexpected >= 1


def test_analyze_statistics_are_tolerated(created_project: ProjectFactory, lock_for: LockFor) -> None:
    path = created_project()
    tamper(path, "ANALYZE")
    conn = raw(path)
    try:
        assert conn.execute("SELECT count(*) FROM sqlite_schema WHERE name = 'sqlite_stat1'").fetchone() == (1,)
    finally:
        conn.close()
    open_project(path, lock=lock_for(path)).close()


def test_corrupt_page_is_refused(created_project: ProjectFactory, snapshot: Snapshot, lock_for: LockFor) -> None:
    path = created_project()
    conn = raw(path)
    try:
        root, page_size = conn.execute(
            "SELECT rootpage, (SELECT * FROM pragma_page_size) FROM sqlite_schema WHERE name = 'author'"
        ).fetchone()
    finally:
        conn.close()
    data = bytearray(path.read_bytes())
    data[(root - 1) * page_size] = 0x00  # not a valid b-tree page type
    path.write_bytes(bytes(data))
    refused(path, snapshot, lock_for, IntegrityError, ErrorCode.DATABASE_CORRUPT)


def test_foreign_key_violations_are_refused(
    created_project: ProjectFactory, snapshot: Snapshot, lock_for: LockFor
) -> None:
    path = created_project()
    tamper(
        path,
        "PRAGMA foreign_keys = OFF",
        "INSERT INTO coding VALUES ('5a9e1b6d-7c8f-4a01-9243-5e6f708192a3', '3e7c9f4b-5a6d-4e8f-b021-3c4d5e6f7081',"
        f" '4f8d0a5c-6b7e-4f90-8132-4d5e6f708192', '{T}', '{A}')",
    )
    error = refused(path, snapshot, lock_for, IntegrityError, ErrorCode.DATABASE_CORRUPT)
    assert error.detail == {"check": "foreign_key_check", "violations": 2}


def test_busy_project_is_refused(created_project: ProjectFactory, snapshot: Snapshot, lock_for: LockFor) -> None:
    path = created_project()
    other = raw(path)
    try:
        other.execute("BEGIN EXCLUSIVE")
        assert not Path(f"{path}-journal").exists()
        refused(
            path, snapshot, lock_for, StorageError, ErrorCode.PROJECT_BUSY, policy=ConnectionPolicy(busy_timeout_ms=50)
        )
    finally:
        other.execute("ROLLBACK")
        other.close()
    open_project(path, lock=lock_for(path)).close()


# --- errors are content-free ----------------------------------------------------------------------------------------


def test_errors_never_contain_names_or_paths(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    secret_strings: tuple[str, ...],
    lock_for: LockFor,
) -> None:
    secret_project, secret_author, secret_folder = secret_strings
    folder = tmp_path / secret_folder
    folder.mkdir()
    target = folder / f"{secret_project}.aspicio"
    info, author = make(secret_project, secret_project, secret_author)
    create_project(target, info, author, lock=lock_for(target)).close()
    errors: list[BaseException] = []

    def capture(action: Callable[[], object]) -> None:
        try:
            action()
        except AppError as exc:
            errors.append(exc)
        else:  # pragma: no cover - every action below must fail
            raise AssertionError("expected an error")

    capture(lambda: create_project(target, info, author, lock=lock_for(target)))
    capture(
        lambda: create_project(
            folder / f"{secret_project}?.aspicio", info, author, lock=lock_for(folder / f"{secret_project}?.aspicio")
        )
    )
    capture(
        lambda: open_project(
            folder / f"{secret_project} falta.aspicio", lock=lock_for(folder / f"{secret_project} falta.aspicio")
        )
    )
    tamper(target, f'CREATE TABLE "{secret_project}" ("{secret_author}" TEXT)')
    capture(lambda: open_project(target, lock=lock_for(target)))
    tamper(target, f'DROP TABLE "{secret_project}"', "PRAGMA user_version = 9")
    capture(lambda: open_project(target, lock=lock_for(target)))
    created = schema.CURRENT_SCHEMA_VERSION  # the version the project was built with
    tamper(target, f"PRAGMA user_version = {created}")
    monkeypatch.setattr(schema, "CURRENT_SCHEMA_VERSION", created + 1)
    capture(lambda: open_project(target, lock=lock_for(target)))
    assert [e.code for e in errors if isinstance(e, AppError)] == [
        ErrorCode.ALREADY_EXISTS,
        ErrorCode.INVALID_FILE_NAME,
        ErrorCode.NOT_FOUND,
        ErrorCode.SCHEMA_MISMATCH,
        ErrorCode.FUTURE_SCHEMA_VERSION,
        ErrorCode.MIGRATION_REQUIRED,
    ]
    for error in errors:
        # Chained OS errors can hold the path; they must be suppressed so tracebacks and logs never show them.
        assert error.__cause__ is None
        assert error.__context__ is None or error.__suppress_context__
        rendered = f"{error} {error!r} {getattr(error, 'detail', {})!r}"
        for secret in (secret_project, secret_author, secret_folder, str(folder)):
            assert secret not in rendered
