"""Connection policy, safe opening and the project store (Step 3.2, ADR-004 A5b).

Every database lives under pytest's ``tmp_path``. Fixture files are written with plain ``sqlite3`` (conftest).
"""

import os
import sqlite3
import stat
import threading
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path

import pytest

from aspicioqda.domain.errors import (
    ErrorCode,
    IntegrityError,
    InternalError,
    StorageError,
    UnsupportedContent,
    ValidationError,
)
from aspicioqda.storage import connection as connection_module
from aspicioqda.storage.connection import (
    PROJECT_POLICY,
    ConnectionPolicy,
    ProjectStore,
    configure_connection,
    create_new,
    open_existing,
    project_uri,
    validate_local_path,
)
from aspicioqda.storage.fsops import FileIdentity
from aspicioqda.storage.header import APPLICATION_ID, SqliteHeader, companion_path, read_header
from aspicioqda.storage.locking import ProjectLock
from aspicioqda.storage.transaction import SqlParameters

type ProjectFactory = Callable[..., Path]
type Snapshot = Callable[[Path], tuple[list[str], dict[str, str]]]
type LockFor = Callable[[Path], ProjectLock]

ACCENTED = (
    "Mar\N{LATIN SMALL LETTER I WITH ACUTE}a \N{LATIN SMALL LETTER N WITH TILDE}and\N{LATIN SMALL LETTER U WITH ACUTE}"
)
EMOJI = "\U0001f6b2"


class OpenedStores(list[ProjectStore]):
    """The stores a test opened, with the ``lock_for`` factory that supplies each project's lock (Step 4.1b)."""

    def __init__(self, lock_for: LockFor) -> None:
        super().__init__()
        self.lock_for = lock_for


@pytest.fixture
def stores(lock_for: LockFor) -> Iterator[OpenedStores]:
    """Collects stores opened by a test and closes them afterwards (Windows keeps open files locked)."""
    opened = OpenedStores(lock_for)
    yield opened
    for store in opened:
        if store.is_usable and not store.in_transaction:
            store.close()


def open_store(path: Path, opened: OpenedStores, *, max_user_version: int = 1) -> ProjectStore:
    store = open_existing(path, lock=opened.lock_for(path), max_user_version=max_user_version)
    opened.append(store)
    return store


def labels(store: ProjectStore) -> list[str]:
    with store.read() as rt:
        return [row[0] for row in rt.query("SELECT label FROM parent ORDER BY id")]


# --- policy -------------------------------------------------------------------------------------------------------


def test_project_policy_is_the_accepted_a5b_policy() -> None:
    assert ConnectionPolicy("DELETE", "NORMAL", "EXTRA", "MEMORY", 2000) == PROJECT_POLICY


@pytest.mark.parametrize(
    "kwargs",
    [
        {"journal_mode": "WAL"},
        {"locking_mode": "EXCLUSIVE"},
        {"synchronous": "FULL"},
        {"temp_store": "FILE"},
        {"busy_timeout_ms": 0},
        {"busy_timeout_ms": 60_001},
        {"busy_timeout_ms": True},
        {"busy_timeout_ms": 2.5},
    ],
)
def test_weaker_policies_cannot_be_constructed(kwargs: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        ConnectionPolicy(**kwargs)  # type: ignore[arg-type]


def test_every_setting_is_applied_and_read_back_on_open(project_file: ProjectFactory, stores: OpenedStores) -> None:
    store = open_store(project_file(), stores)
    expected = {
        "foreign_keys": 1,
        "journal_mode": "delete",
        "locking_mode": "normal",
        "synchronous": 3,
        "busy_timeout": 2000,
        "temp_store": 2,
        "query_only": 1,  # inside the read transaction; reset afterwards (checked below)
    }
    with store.read() as rt:
        observed = {name: rt.query(f"SELECT * FROM pragma_{name}")[0][0] for name in expected}
    assert observed == expected
    with store.transaction() as tx:
        assert tx.query("PRAGMA query_only") == [(0,)]


def test_hardening_switches_are_read_back(tmp_path: Path) -> None:
    conn = sqlite3.connect(tmp_path / "raw.sqlite", autocommit=True)
    try:
        configure_connection(conn, PROJECT_POLICY, new_file=True)
        assert conn.getconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE) is True
        assert conn.getconfig(sqlite3.SQLITE_DBCONFIG_TRUSTED_SCHEMA) is False
        assert conn.getconfig(sqlite3.SQLITE_DBCONFIG_DQS_DDL) is False
        assert conn.getconfig(sqlite3.SQLITE_DBCONFIG_DQS_DML) is False
        assert conn.getconfig(sqlite3.SQLITE_DBCONFIG_ENABLE_TRIGGER) is False
        assert conn.getconfig(sqlite3.SQLITE_DBCONFIG_ENABLE_LOAD_EXTENSION) is False
        assert conn.execute("PRAGMA encoding").fetchone()[0] == "UTF-8"
    finally:
        conn.close()


class MisreportingConnection:
    """Wraps a real connection but misreports one setting, to prove a readback mismatch is caught."""

    def __init__(self, real: sqlite3.Connection, *, switch: int | None = None, pragma: str | None = None) -> None:
        self.real = real
        self.switch = switch
        self.pragma = pragma

    def execute(self, sql: str, parameters: SqlParameters = (), /) -> sqlite3.Cursor:
        if self.pragma is not None and sql == f"PRAGMA {self.pragma}":
            return self.real.execute("SELECT -1")
        return self.real.execute(sql, parameters)

    def setconfig(self, op: int, enable: bool = True, /) -> bool:
        return self.real.setconfig(op, enable)

    def getconfig(self, op: int, /) -> bool:
        value = self.real.getconfig(op)
        return (not value) if op == self.switch else value


@pytest.mark.parametrize(
    ("switch", "pragma", "setting"),
    [
        (sqlite3.SQLITE_DBCONFIG_DEFENSIVE, None, "defensive"),
        (sqlite3.SQLITE_DBCONFIG_TRUSTED_SCHEMA, None, "trusted_schema"),
        (sqlite3.SQLITE_DBCONFIG_ENABLE_TRIGGER, None, "enable_trigger"),
        (sqlite3.SQLITE_DBCONFIG_ENABLE_LOAD_EXTENSION, None, "extension_loading"),
        (None, "foreign_keys", "foreign_keys"),
        (None, "journal_mode", "journal_mode"),
        (None, "locking_mode", "locking_mode"),
        (None, "synchronous", "synchronous"),
        (None, "busy_timeout", "busy_timeout"),
        (None, "temp_store", "temp_store"),
        (None, "query_only", "query_only"),
    ],
)
def test_a_setting_that_does_not_take_effect_is_reported(
    tmp_path: Path, switch: int | None, pragma: str | None, setting: str
) -> None:
    real = sqlite3.connect(tmp_path / "raw.sqlite", autocommit=True)
    try:
        with pytest.raises(InternalError) as info:
            configure_connection(
                MisreportingConnection(real, switch=switch, pragma=pragma), PROJECT_POLICY, new_file=False
            )
    finally:
        real.close()
    assert info.value.code is ErrorCode.POLICY_NOT_APPLIED
    assert info.value.detail == {"setting": setting}


# --- hardening behaviour ------------------------------------------------------------------------------------------


def test_foreign_key_actions_work_with_schema_triggers_disabled(
    project_file: ProjectFactory, stores: OpenedStores
) -> None:
    store = open_store(project_file(), stores)
    with store.transaction() as tx:
        tx.execute("INSERT INTO parent (id, label) VALUES (1, 'p')")
        tx.execute("INSERT INTO child (id, parent_id) VALUES (10, 1)")
        tx.execute("INSERT INTO keeper (id) VALUES (1)")
        tx.execute("INSERT INTO keeper_ref (id, keeper_id) VALUES (10, 1)")
    with store.transaction() as tx:
        tx.execute("DELETE FROM parent WHERE id = 1")
        assert tx.query("SELECT COUNT(*) FROM child") == [(0,)]  # ON DELETE CASCADE ran
        assert tx.query("SELECT COUNT(*) FROM audit") == [(0,)]  # the schema trigger did not fire
    with pytest.raises(ValidationError) as info, store.transaction() as tx:
        tx.execute("DELETE FROM keeper WHERE id = 1")
    # ON DELETE RESTRICT held. SQLite reports a RESTRICT action with the extended code SQLITE_CONSTRAINT_TRIGGER
    # (the action is implemented internally as a trigger program); it is not a schema trigger.
    assert info.value.code is ErrorCode.CONSTRAINT_VIOLATION
    assert info.value.detail["sqlite_error"] == "SQLITE_CONSTRAINT_TRIGGER"
    with store.read() as rt:
        assert rt.query("SELECT COUNT(*) FROM keeper") == [(1,)]


def test_temp_triggers_are_not_disabled_by_the_trigger_switch(
    project_file: ProjectFactory, stores: OpenedStores
) -> None:
    """ADR-004 A5b: ENABLE_TRIGGER=0 does not eliminate every trigger. A TEMP trigger (never created by the app,
    never stored in the project file) still fires. This test records that limitation."""
    store = open_store(project_file(), stores)
    with store.transaction() as tx:
        tx.execute("CREATE TEMP TRIGGER temp_audit AFTER INSERT ON main.parent BEGIN INSERT INTO audit VALUES (2); END")
        tx.execute("INSERT INTO parent (label) VALUES ('x')")
        assert tx.query("SELECT n FROM audit") == [(2,)]


def test_double_quoted_identifiers_are_never_string_literals(
    project_file: ProjectFactory, stores: OpenedStores
) -> None:
    store = open_store(project_file(), stores)
    with pytest.raises(InternalError) as info, store.read() as rt:
        rt.query('SELECT "no_such_column" FROM parent')
    assert info.value.code is ErrorCode.SQL_ERROR


def test_extension_loading_is_unavailable(project_file: ProjectFactory, stores: OpenedStores) -> None:
    store = open_store(project_file(), stores)
    with pytest.raises(InternalError) as info, store.read() as rt:
        rt.query("SELECT load_extension('extension_que_no_existe')")
    assert info.value.code is ErrorCode.SQL_ERROR


def test_the_schema_cannot_be_written_directly(project_file: ProjectFactory, stores: OpenedStores) -> None:
    store = open_store(project_file(), stores)
    with pytest.raises(InternalError), store.transaction() as tx:
        tx.execute("PRAGMA writable_schema = ON")
        tx.execute("UPDATE sqlite_schema SET sql = 'CREATE TABLE parent (x)' WHERE name = 'parent'")
    with store.read() as rt:
        assert "label" in rt.query("SELECT sql FROM sqlite_schema WHERE name = 'parent'")[0][0]


def test_untrusted_schema_cannot_call_non_innocuous_functions(tmp_path: Path) -> None:
    conn = sqlite3.connect(tmp_path / "raw.sqlite", autocommit=True)
    try:
        configure_connection(conn, PROJECT_POLICY, new_file=True)
        conn.create_function("side_effect", 0, lambda: 1)
        conn.execute("CREATE VIEW v AS SELECT side_effect() AS x")
        assert conn.execute("SELECT side_effect()").fetchone() == (1,)  # direct use is allowed
        with pytest.raises(sqlite3.OperationalError, match="unsafe use"):
            conn.execute("SELECT x FROM v").fetchall()  # use from the schema is not
    finally:
        conn.close()


# --- read-only access ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "sql",
    [
        "WITH x(v) AS (SELECT 'escrito') INSERT INTO parent (label) SELECT v FROM x",
        "INSERT INTO parent (label) VALUES ('escrito')",
        "REPLACE INTO parent (id, label) VALUES (1, 'escrito')",
        "UPDATE parent SET label = 'escrito'",
        "DELETE FROM parent",
        "CREATE TABLE extra (x)",
        "CREATE TEMP TABLE extra (x)",
        "DROP TABLE audit",
    ],
)
def test_read_transactions_refuse_every_write(project_file: ProjectFactory, stores: OpenedStores, sql: str) -> None:
    store = open_store(project_file(), stores)
    with store.transaction() as tx:
        tx.execute("INSERT INTO parent (id, label) VALUES (1, 'original')")
    with pytest.raises(InternalError) as info, store.read() as rt:
        rt.query(sql)
    assert info.value.code is ErrorCode.WRITE_IN_READ_TRANSACTION
    assert labels(store) == ["original"]
    with store.transaction() as tx:  # query_only was reset: writes work again
        tx.execute("INSERT INTO parent (label) VALUES ('after')")
    assert labels(store) == ["original", "after"]


@pytest.mark.parametrize("sql", ["PRAGMA query_only = 0", "pragma user_version = 9", "  PRAGMA foreign_keys"])
def test_read_transactions_refuse_pragma_statements(
    project_file: ProjectFactory, stores: OpenedStores, sql: str
) -> None:
    store = open_store(project_file(), stores)
    with pytest.raises(InternalError) as info, store.read() as rt:
        rt.query(sql)
    assert info.value.code is ErrorCode.STATEMENT_NOT_ALLOWED


def test_read_and_write_transactions_do_not_nest(project_file: ProjectFactory, stores: OpenedStores) -> None:
    store = open_store(project_file(), stores)
    with store.read():
        with pytest.raises(InternalError) as w, store.transaction():
            pass
        assert w.value.code is ErrorCode.NESTED_TRANSACTION
    with store.transaction():
        with pytest.raises(InternalError) as r, store.read():
            pass
        assert r.value.code is ErrorCode.NESTED_TRANSACTION


def test_an_exception_in_a_read_still_restores_write_access(project_file: ProjectFactory, stores: OpenedStores) -> None:
    store = open_store(project_file(), stores)
    with pytest.raises(RuntimeError), store.read() as rt:
        rt.query("SELECT 1")
        raise RuntimeError
    with store.transaction() as tx:
        tx.execute("INSERT INTO parent (label) VALUES ('ok')")
    assert labels(store) == ["ok"]


def test_write_transactions_can_still_run_validation_queries(
    project_file: ProjectFactory, stores: OpenedStores
) -> None:
    store = open_store(project_file(), stores)
    with store.transaction() as tx:
        tx.execute("INSERT INTO parent (id, label) VALUES (1, 'a')")
        assert tx.query("SELECT label FROM parent WHERE id = ?", (1,)) == [("a",)]


# --- opening existing projects ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "folder",
    [
        "carpeta con espacios",
        "almohadilla#y%por100",
        f"acentos {ACCENTED}",
        f"emoji {EMOJI}",
        "simbolos &;=,+!'()[]{}",
    ],
)
def test_windows_and_unicode_paths_open_and_round_trip(
    project_file: ProjectFactory, stores: OpenedStores, folder: str
) -> None:
    path = project_file(f"{folder}/proyecto {EMOJI}.sqlite")
    store = open_store(path, stores)
    assert store.header is not None and store.header.application_id == APPLICATION_ID
    text = f"{ACCENTED} {EMOJI}"
    with store.transaction() as tx:
        tx.execute("INSERT INTO parent (label) VALUES (?)", (text,))
    store.close()
    assert labels(open_store(path, stores)) == [text]


def test_uri_construction(tmp_path: Path) -> None:
    path = tmp_path / f"a b#c%d {ACCENTED} {EMOJI}.sqlite"
    uri = project_uri(path, create=False)
    assert uri.startswith("file:///") and uri.endswith("?mode=rw")
    assert "%20" in uri and "%23" in uri and "%25" in uri and "%F0%9F%9A%B2" in uri
    assert " " not in uri and "#" not in uri.split("?")[0]
    assert project_uri(path, create=True).endswith("?mode=rwc")


@pytest.mark.skipif(os.name != "nt", reason="Windows path forms")
@pytest.mark.parametrize(
    ("raw", "reason"),
    [
        ("proyecto.sqlite", "no_drive_letter"),
        ("C:proyecto.sqlite", "relative_path"),
        ("\\\\servidor\\compartido\\proyecto.sqlite", "unc_or_device_path"),
        ("//servidor/compartido/proyecto.sqlite", "unc_or_device_path"),
        ("\\\\?\\C:\\proyecto.sqlite", "unc_or_device_path"),
        ("\\\\?\\UNC\\servidor\\compartido\\proyecto.sqlite", "unc_or_device_path"),
        ("\\\\.\\C:\\proyecto.sqlite", "unc_or_device_path"),
        ("C:\\carpeta\\pro\x00yecto.sqlite", "nul_in_path"),
    ],
)
def test_unsupported_locations_are_refused(raw: str, reason: str) -> None:
    with pytest.raises(StorageError) as info:
        validate_local_path(Path(raw))
    assert info.value.code is ErrorCode.UNSUPPORTED_LOCATION
    assert info.value.detail["reason"] == reason
    assert "servidor" not in str(info.value) and "proyecto" not in str(info.value)


def test_missing_files_are_never_created(tmp_path: Path, lock_for: LockFor) -> None:
    missing = tmp_path / "no-existe.sqlite"
    with pytest.raises(StorageError) as info:
        open_existing(missing, lock=lock_for(missing), max_user_version=1)
    assert info.value.code is ErrorCode.NOT_FOUND
    # The URI mode alone also refuses to create the file (defence in depth for the pre-check above).
    with pytest.raises(sqlite3.OperationalError):
        sqlite3.connect(project_uri(missing, create=False), uri=True, autocommit=True)
    # Only the project's lock file exists: the missing project itself was never created.
    assert [p.name for p in tmp_path.iterdir()] == ["no-existe.sqlite.lock"]


def test_a_folder_is_not_a_project(tmp_path: Path, lock_for: LockFor) -> None:
    folder = tmp_path / "carpeta.sqlite"
    folder.mkdir()
    with pytest.raises(StorageError) as info:
        open_existing(folder, lock=lock_for(folder), max_user_version=1)
    assert info.value.code is ErrorCode.NOT_A_FILE


@pytest.mark.parametrize(
    ("kwargs", "error", "code", "reason"),
    [
        ({"application_id": 0}, ValidationError, ErrorCode.NOT_A_PROJECT, "foreign_application_id"),
        ({"application_id": 0x47504B47}, ValidationError, ErrorCode.NOT_A_PROJECT, "foreign_application_id"),
        ({"user_version": 0}, ValidationError, ErrorCode.NOT_A_PROJECT, "user_version_unset"),
        ({"user_version": 2}, UnsupportedContent, ErrorCode.FUTURE_SCHEMA_VERSION, None),
        ({"wal": True}, UnsupportedContent, ErrorCode.UNSUPPORTED_FILE_FORMAT, "wal_mode"),
        ({"encoding": "UTF-16be"}, UnsupportedContent, ErrorCode.UNSUPPORTED_FILE_FORMAT, "text_encoding"),
    ],
)
def test_refused_files_are_left_byte_for_byte_unchanged(
    project_file: ProjectFactory,
    snapshot: Snapshot,
    kwargs: dict[str, object],
    error: type[Exception],
    code: ErrorCode,
    reason: str | None,
    lock_for: LockFor,
) -> None:
    path = project_file(**kwargs)
    lock = lock_for(path)
    before = snapshot(path.parent)
    with pytest.raises(error) as info:
        open_existing(path, lock=lock, max_user_version=1)
    assert getattr(info.value, "code", None) is code
    if reason is not None:
        assert getattr(info.value, "detail", {})["reason"] == reason
    assert snapshot(path.parent) == before  # same files, same bytes: no journal, nothing created


def test_a_non_sqlite_file_is_refused_unchanged(tmp_path: Path, snapshot: Snapshot, lock_for: LockFor) -> None:
    path = tmp_path / "notas.sqlite"
    path.write_text("Notas de campo confidenciales\n", encoding="utf-8")
    lock = lock_for(path)
    before = snapshot(tmp_path)
    with pytest.raises(ValidationError) as info:
        open_existing(path, lock=lock, max_user_version=1)
    assert info.value.code is ErrorCode.NOT_A_PROJECT
    assert "Notas" not in str(info.value)
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize("suffix", ["-wal", "-shm"])
def test_wal_companion_files_are_refused_and_untouched(
    project_file: ProjectFactory, snapshot: Snapshot, suffix: str, lock_for: LockFor
) -> None:
    path = project_file()
    companion_path(path, suffix).write_bytes(b"companion")
    lock = lock_for(path)
    before = snapshot(path.parent)
    with pytest.raises(UnsupportedContent) as info:
        open_existing(path, lock=lock, max_user_version=1)
    assert info.value.detail["reason"] == "wal_companion_files"
    assert snapshot(path.parent) == before


def test_a_hot_journal_is_never_recovered_by_a_plain_open(
    hot_journal_pair: Path, snapshot: Snapshot, lock_for: LockFor
) -> None:
    lock = lock_for(hot_journal_pair)  # no other session owns the project, yet its journal is refused
    before = snapshot(hot_journal_pair.parent)
    with pytest.raises(StorageError) as info:
        open_existing(hot_journal_pair, lock=lock, max_user_version=1)
    assert info.value.code is ErrorCode.RECOVERY_REQUIRED
    assert snapshot(hot_journal_pair.parent) == before  # database and journal byte-for-byte unchanged


def test_any_journal_file_requires_recovery_even_if_empty(
    project_file: ProjectFactory, snapshot: Snapshot, lock_for: LockFor
) -> None:
    path = project_file(user_version=5)  # with a journal, user_version is provisional: not refused as "future"
    companion_path(path, "-journal").write_bytes(b"")
    lock = lock_for(path)
    before = snapshot(path.parent)
    with pytest.raises(StorageError) as info:
        open_existing(path, lock=lock, max_user_version=1)
    assert info.value.code is ErrorCode.RECOVERY_REQUIRED
    assert snapshot(path.parent) == before


def test_read_only_files_are_refused(project_file: ProjectFactory, snapshot: Snapshot, lock_for: LockFor) -> None:
    path = project_file()
    lock = lock_for(path)
    os.chmod(path, stat.S_IREAD)
    try:
        before = snapshot(path.parent)
        with pytest.raises(StorageError) as info:
            open_existing(path, lock=lock, max_user_version=1)
        assert info.value.code is ErrorCode.READ_ONLY
        assert snapshot(path.parent) == before
    finally:
        os.chmod(path, stat.S_IREAD | stat.S_IWRITE)


def test_header_and_sqlite_must_agree(
    project_file: ProjectFactory, monkeypatch: pytest.MonkeyPatch, lock_for: LockFor
) -> None:
    path = project_file(user_version=1)
    real = read_header(path)

    def lying_header(p: Path) -> SqliteHeader:
        return replace(real, user_version=2)

    monkeypatch.setattr(connection_module, "read_header", lying_header)
    with pytest.raises(IntegrityError) as info:
        open_existing(path, lock=lock_for(path), max_user_version=5)
    assert info.value.code is ErrorCode.INCONSISTENT_HEADER
    assert info.value.detail == {"field": "user_version"}
    path.rename(path.with_name("renamed.sqlite"))  # the refused connection was closed (Windows would block this)


def test_a_file_replaced_during_opening_is_refused(
    project_file: ProjectFactory, monkeypatch: pytest.MonkeyPatch, lock_for: LockFor
) -> None:
    path = project_file()
    calls: list[int] = []
    real_identity = connection_module._identity

    def changing_identity(p: Path) -> FileIdentity:
        calls.append(1)
        identity = real_identity(p)
        return FileIdentity(identity.device, identity.inode + len(calls) - 1)

    monkeypatch.setattr(connection_module, "_identity", changing_identity)
    with pytest.raises(StorageError) as info:
        open_existing(path, lock=lock_for(path), max_user_version=1)
    assert info.value.code is ErrorCode.FILE_CHANGED_DURING_OPEN
    path.rename(path.with_name("renamed.sqlite"))


# --- creating a new file ------------------------------------------------------------------------------------------


def test_create_new_makes_a_configured_empty_database(tmp_path: Path, stores: OpenedStores) -> None:
    path = tmp_path / f"nuevo {EMOJI}.sqlite"
    store = create_new(path)
    stores.append(store)
    assert store.header is None
    with store.transaction() as tx:
        assert tx.query("PRAGMA encoding") == [("UTF-8",)]
        assert tx.query("PRAGMA journal_mode") == [("delete",)]
        tx.execute("CREATE TABLE t (x TEXT NOT NULL) STRICT")
        tx.execute("INSERT INTO t VALUES (?)", (ACCENTED,))
    with store.read() as rt:
        assert rt.query("SELECT x FROM t") == [(ACCENTED,)]


def test_create_new_never_overwrites(project_file: ProjectFactory, snapshot: Snapshot, tmp_path: Path) -> None:
    path = project_file()
    before = snapshot(path.parent)
    with pytest.raises(StorageError) as exists:
        create_new(path)
    assert exists.value.code is ErrorCode.ALREADY_EXISTS
    assert snapshot(path.parent) == before
    orphan = tmp_path / "huerfano.sqlite"
    companion_path(orphan, "-journal").write_bytes(b"journal of a lost file")
    with pytest.raises(StorageError) as companion:
        create_new(orphan)
    assert companion.value.detail == {"reason": "companion_files"}
    assert not orphan.exists()
    with pytest.raises(StorageError) as parent:
        create_new(tmp_path / "no-existe" / "p.sqlite")
    assert parent.value.code is ErrorCode.NOT_FOUND


def test_create_new_removes_its_empty_file_if_configuration_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def failing(*args: object, **kwargs: object) -> None:
        raise InternalError(ErrorCode.POLICY_NOT_APPLIED, detail={"setting": "synchronous"})

    monkeypatch.setattr(connection_module, "configure_connection", failing)
    path = tmp_path / "fallido.sqlite"
    with pytest.raises(InternalError):
        create_new(path)
    assert list(tmp_path.iterdir()) == []


# --- the store ----------------------------------------------------------------------------------------------------


def test_the_store_cannot_be_constructed_directly(tmp_path: Path) -> None:
    conn = sqlite3.connect(tmp_path / "raw.sqlite", autocommit=True)
    try:
        with pytest.raises(InternalError):
            ProjectStore(conn, PROJECT_POLICY, None, _key=object())
    finally:
        conn.close()


def test_the_transaction_core_works_through_the_store(project_file: ProjectFactory, stores: OpenedStores) -> None:
    store = open_store(project_file(), stores)
    with store.transaction() as tx:
        tx.execute("INSERT INTO parent (label) VALUES ('kept')")
    with pytest.raises(RuntimeError), store.transaction() as tx:
        tx.execute("INSERT INTO parent (label) VALUES ('rolled back')")
        raise RuntimeError
    assert labels(store) == ["kept"]
    with store.transaction():
        with pytest.raises(InternalError) as info:
            store.close()
        assert info.value.code is ErrorCode.CLOSE_DURING_TRANSACTION
    store.close()
    store.close()
    assert not store.is_usable
    with pytest.raises(StorageError) as closed, store.transaction():
        pass
    assert closed.value.code is ErrorCode.CONNECTION_UNUSABLE


def test_the_store_is_bound_to_its_thread(project_file: ProjectFactory, stores: OpenedStores) -> None:
    store = open_store(project_file(), stores)
    errors: list[BaseException] = []

    def other_thread() -> None:
        try:
            with store.transaction() as tx:
                tx.execute("INSERT INTO parent (label) VALUES ('from another thread')")
        except BaseException as exc:
            errors.append(exc)

    worker = threading.Thread(target=other_thread)
    worker.start()
    worker.join()
    assert len(errors) == 1
    assert isinstance(errors[0], InternalError) and errors[0].code is ErrorCode.WRONG_THREAD
    assert labels(store) == []


def test_sqlite_version_is_reported(project_file: ProjectFactory, stores: OpenedStores) -> None:
    assert open_store(project_file(), stores).sqlite_version == sqlite3.sqlite_version
