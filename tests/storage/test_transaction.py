"""Transaction core (M1 Stage 3, Step 3.1): explicit BEGIN IMMEDIATE / COMMIT / ROLLBACK on an autocommit connection.

Every test uses a temporary database under pytest's ``tmp_path`` with SQLite's default rollback journal. Failures that
real SQLite cannot be made to produce on demand (I/O errors, a failing ROLLBACK, a COMMIT whose outcome is unknown)
are injected by ``FaultConnection``, which wraps a real connection and also records every statement and every call
to the connection's own commit and rollback methods (which must never be used).
"""

import sqlite3
from collections.abc import Callable, Iterator, Sequence
from contextlib import suppress
from pathlib import Path

import pytest

from aspicioqda.domain.errors import AppError, ErrorCode, IntegrityError, InternalError, StorageError, ValidationError
from aspicioqda.storage.transaction import SqlParameters, TransactionManager

SECRET = "secreto-del-participante"
# NFD (e + U+0301), a ZWJ family, a flag, U+2028, an astral bicycle, a combining-only tail.
UNICODE_LABEL = (
    "Jose\N{COMBINING ACUTE ACCENT} "
    "\U0001f468\N{ZERO WIDTH JOINER}\U0001f469\N{ZERO WIDTH JOINER}\U0001f467 "
    "\U0001f1e8\U0001f1f7 \N{LINE SEPARATOR} \U0001f6b2 \N{COMBINING ACUTE ACCENT}"
)

SCHEMA = (
    "CREATE TABLE parent (id INTEGER PRIMARY KEY, label TEXT NOT NULL) STRICT",
    "CREATE TABLE child (id INTEGER PRIMARY KEY, label TEXT NOT NULL,"
    " parent_id INTEGER NOT NULL REFERENCES parent(id) DEFERRABLE INITIALLY DEFERRED) STRICT",
    "CREATE TABLE payload (id INTEGER PRIMARY KEY, data BLOB NOT NULL) STRICT",
)
INSERT = "INSERT INTO parent (label) VALUES (?)"


# --- helpers -----------------------------------------------------------------------------------------------------


def connect(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path, autocommit=True, timeout=0.05)
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def committed_labels(path: Path) -> list[str]:
    """What a fresh connection sees: the durable state."""
    conn = connect(path)
    try:
        return [row[0] for row in conn.execute("SELECT label FROM parent ORDER BY id")]
    finally:
        conn.close()


def integrity_ok(path: Path) -> bool:
    conn = connect(path)
    try:
        return bool(conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok")
    finally:
        conn.close()


def coded_error(name: str, code: int) -> sqlite3.OperationalError:
    """A SQLite error as the binding raises it, with a message that quotes research content."""
    exc = sqlite3.OperationalError(f"simulated failure quoting {SECRET}")
    exc.sqlite_errorcode = code
    exc.sqlite_errorname = name
    return exc


def assert_content_free(err: BaseException) -> None:
    assert SECRET not in str(err)
    assert SECRET not in repr(err)
    assert all(SECRET not in str(arg) for arg in err.args)
    assert err.__cause__ is None
    assert err.__suppress_context__ is True
    if isinstance(err, AppError):
        assert all(SECRET not in str(value) for value in err.detail.values())


class FaultConnection:
    """A real connection wrapper that records statements and runs a one-shot action before a chosen statement."""

    def __init__(self, real: sqlite3.Connection) -> None:
        self.real = real
        self.statements: list[str] = []
        self.actions: dict[str, Callable[[], None]] = {}
        self.commit_calls = 0
        self.rollback_calls = 0
        self.close_calls = 0

    @property
    def in_transaction(self) -> bool:
        return self.real.in_transaction

    @property
    def autocommit(self) -> int:
        return self.real.autocommit

    def execute(self, sql: str, parameters: SqlParameters = (), /) -> sqlite3.Cursor:
        self.statements.append(sql)
        action = self.actions.pop(sql, None)
        if action is not None:
            action()
        return self.real.execute(sql, parameters)

    def executemany(self, sql: str, parameters: Sequence[SqlParameters], /) -> sqlite3.Cursor:
        self.statements.append(sql)
        return self.real.executemany(sql, parameters)

    def close(self) -> None:
        self.close_calls += 1
        self.real.close()

    # The methods the transaction manager must never call (they do nothing in autocommit mode).
    def commit(self) -> None:
        self.commit_calls += 1

    def rollback(self) -> None:
        self.rollback_calls += 1

    def fail_before(self, sql: str, exc: BaseException) -> None:
        """``sql`` raises ``exc`` instead of running."""

        def action() -> None:
            raise exc

        self.actions[sql] = action

    def run_then_fail(self, sql: str, real_sql: str, exc: BaseException) -> None:
        """``sql`` runs ``real_sql`` for real, then raises ``exc`` (an automatic rollback, or a passed commit point)."""

        def action() -> None:
            self.real.execute(real_sql)
            raise exc

        self.actions[sql] = action


type Factory = Callable[[], tuple[TransactionManager, FaultConnection]]


@pytest.fixture
def db(tmp_path: Path) -> Path:
    path = tmp_path / "project.sqlite"
    conn = connect(path)
    for statement in SCHEMA:
        conn.execute(statement)
    conn.close()
    return path


@pytest.fixture
def make(db: Path) -> Iterator[Factory]:
    created: list[FaultConnection] = []

    def factory() -> tuple[TransactionManager, FaultConnection]:
        conn = FaultConnection(connect(db))
        created.append(conn)
        return TransactionManager(conn), conn

    yield factory
    for conn in created:
        with suppress(sqlite3.Error):
            conn.real.close()


def assert_no_method_control(conn: FaultConnection) -> None:
    assert conn.commit_calls == 0
    assert conn.rollback_calls == 0


# --- success ------------------------------------------------------------------------------------------------------


def test_commit_persists_exact_text_and_is_visible_to_another_connection(db: Path, make: Factory) -> None:
    mgr, conn = make()
    with mgr.transaction() as tx:
        assert tx.execute(INSERT, (UNICODE_LABEL,)) == 1
        assert tx.execute(INSERT, ("segunda",)) == 1
        was_open = mgr.in_transaction
    assert was_open
    assert not mgr.in_transaction
    assert committed_labels(db) == [UNICODE_LABEL, "segunda"]
    mgr.close()
    assert committed_labels(db) == [UNICODE_LABEL, "segunda"]  # durable after the writer closed
    assert conn.statements == ["BEGIN IMMEDIATE", INSERT, INSERT, "COMMIT"]
    assert_no_method_control(conn)


def test_query_sees_the_transactions_own_writes(make: Factory) -> None:
    mgr, _ = make()
    with mgr.transaction() as tx:
        tx.execute(INSERT, ("a",))
        assert tx.query("SELECT label FROM parent") == [("a",)]


def test_execute_many_inserts_all_rows(db: Path, make: Factory) -> None:
    mgr, _ = make()
    with mgr.transaction() as tx:
        assert tx.execute_many(INSERT, [("a",), ("b",), ("c",)]) == 3
    assert committed_labels(db) == ["a", "b", "c"]


def test_manager_is_reusable_for_consecutive_transactions(db: Path, make: Factory) -> None:
    mgr, _ = make()
    for label in ("uno", "dos", "tres"):
        with mgr.transaction() as tx:
            tx.execute(INSERT, (label,))
    assert committed_labels(db) == ["uno", "dos", "tres"]


# --- failures inside the body -------------------------------------------------------------------------------------


def test_exception_between_writes_rolls_back_everything(db: Path, make: Factory) -> None:
    mgr, conn = make()
    with pytest.raises(RuntimeError, match="between writes"), mgr.transaction() as tx:
        tx.execute(INSERT, ("first",))
        raise RuntimeError("between writes")
    assert committed_labels(db) == []
    assert mgr.is_usable
    assert conn.statements[-1] == "ROLLBACK"
    assert_no_method_control(conn)


def test_validation_failure_propagates_unchanged_after_rollback(db: Path, make: Factory) -> None:
    mgr, _ = make()
    original = ValidationError(ErrorCode.CONSTRAINT_VIOLATION)
    with pytest.raises(ValidationError) as info, mgr.transaction() as tx:
        tx.execute(INSERT, ("first",))
        raise original
    assert info.value is original
    assert committed_labels(db) == []
    assert mgr.is_usable


def test_keyboard_interrupt_rolls_back(db: Path, make: Factory) -> None:
    mgr, _ = make()
    with pytest.raises(KeyboardInterrupt), mgr.transaction() as tx:
        tx.execute(INSERT, ("first",))
        raise KeyboardInterrupt
    assert committed_labels(db) == []
    assert mgr.is_usable


def test_constraint_violation_is_mapped_and_rolls_back_earlier_writes(db: Path, make: Factory) -> None:
    mgr, _ = make()
    with pytest.raises(ValidationError) as info, mgr.transaction() as tx:
        tx.execute(INSERT, ("first",))
        tx.execute("INSERT INTO parent (label) VALUES (NULL)")
    assert info.value.code is ErrorCode.CONSTRAINT_VIOLATION
    assert info.value.detail["sqlite_error"] == "SQLITE_CONSTRAINT_NOTNULL"
    assert_content_free(info.value)
    assert committed_labels(db) == []
    assert mgr.is_usable


def test_io_error_inside_the_body_invalidates_the_connection(db: Path, make: Factory) -> None:
    mgr, conn = make()
    conn.fail_before(INSERT, coded_error("SQLITE_IOERR_WRITE", 778))
    with pytest.raises(StorageError) as info, mgr.transaction() as tx:
        tx.execute(INSERT, ("x",))
    assert info.value.code is ErrorCode.IO_FAILURE
    assert_content_free(info.value)
    assert not mgr.is_usable
    assert mgr.was_invalidated
    assert conn.close_calls == 1
    with pytest.raises(StorageError) as again, mgr.transaction():
        pass
    assert again.value.code is ErrorCode.CONNECTION_UNUSABLE
    assert committed_labels(db) == []


def test_simulated_disk_full_rolls_back_and_keeps_committed_data(db: Path, make: Factory) -> None:
    mgr, conn = make()
    with mgr.transaction() as tx:
        tx.execute(INSERT, ("kept",))
    pages = conn.real.execute("PRAGMA page_count").fetchone()[0]
    conn.real.execute(f"PRAGMA max_page_count = {pages + 2}")
    with pytest.raises(StorageError) as info, mgr.transaction() as tx:
        tx.execute(INSERT, ("lost",))
        tx.execute("INSERT INTO payload (data) VALUES (?)", (bytes(200_000),))
    assert info.value.code is ErrorCode.DISK_FULL
    assert info.value.detail["sqlite_error"] == "SQLITE_FULL"
    assert mgr.is_usable  # SQLITE_FULL does not make the connection untrustworthy
    assert not conn.real.in_transaction
    assert committed_labels(db) == ["kept"]
    assert integrity_ok(db)


def test_statements_after_an_automatic_rollback_are_refused(db: Path, make: Factory) -> None:
    """If SQLite ends the transaction itself and the body ignores the error, nothing may run in autocommit mode."""
    mgr, conn = make()
    conn.run_then_fail(INSERT, "ROLLBACK", coded_error("SQLITE_FULL", 13))
    with pytest.raises(InternalError) as info, mgr.transaction() as tx:
        with suppress(StorageError):
            tx.execute(INSERT, ("first",))  # the body wrongly swallows DISK_FULL
        tx.execute("INSERT INTO parent (label) VALUES ('would autocommit')")
    assert info.value.code is ErrorCode.TRANSACTION_LOST
    assert committed_labels(db) == []


def test_swallowed_automatic_rollback_is_never_reported_as_success(db: Path, make: Factory) -> None:
    mgr, conn = make()
    conn.run_then_fail(INSERT, "ROLLBACK", coded_error("SQLITE_FULL", 13))
    with pytest.raises(InternalError) as info, mgr.transaction() as tx, suppress(StorageError):
        tx.execute(INSERT, ("first",))
    assert info.value.code is ErrorCode.TRANSACTION_LOST
    assert "COMMIT" not in conn.statements
    assert committed_labels(db) == []


# --- nesting and misuse -------------------------------------------------------------------------------------------


def test_nested_transaction_is_refused_without_touching_the_outer_one(db: Path, make: Factory) -> None:
    mgr, conn = make()
    with mgr.transaction() as tx:
        tx.execute(INSERT, ("outer-1",))
        with pytest.raises(InternalError) as info, mgr.transaction():
            pass
        assert info.value.code is ErrorCode.NESTED_TRANSACTION
        assert conn.real.in_transaction
        tx.execute(INSERT, ("outer-2",))
    assert committed_labels(db) == ["outer-1", "outer-2"]
    assert conn.statements.count("BEGIN IMMEDIATE") == 1
    assert conn.statements.count("COMMIT") == 1
    assert "ROLLBACK" not in conn.statements


def test_unhandled_nested_attempt_rolls_back_the_outer_transaction(db: Path, make: Factory) -> None:
    mgr, _ = make()
    with pytest.raises(InternalError) as info, mgr.transaction() as tx:
        tx.execute(INSERT, ("outer",))
        with mgr.transaction():
            pass
    assert info.value.code is ErrorCode.NESTED_TRANSACTION
    assert committed_labels(db) == []
    assert mgr.is_usable


@pytest.mark.parametrize(
    "sql",
    [
        "COMMIT",
        "  rollback",
        "BEGIN",
        "begin immediate",
        "END",
        "SAVEPOINT s",
        "RELEASE s",
        "ATTACH 'x' AS y",
        "VACUUM",
    ],
)
def test_transaction_control_statements_are_refused_inside_a_transaction(db: Path, make: Factory, sql: str) -> None:
    mgr, conn = make()
    with mgr.transaction() as tx:
        tx.execute(INSERT, ("kept",))
        with pytest.raises(InternalError) as info:
            tx.execute(sql)
        assert info.value.code is ErrorCode.TRANSACTION_CONTROL_STATEMENT
        assert conn.real.in_transaction
    assert committed_labels(db) == ["kept"]


def test_handle_cannot_be_used_after_its_block(make: Factory) -> None:
    mgr, _ = make()
    with mgr.transaction() as tx:
        pass
    assert not tx.active
    with pytest.raises(InternalError) as info:
        tx.execute(INSERT, ("late",))
    assert info.value.code is ErrorCode.TRANSACTION_CLOSED


def test_manager_refuses_connections_not_in_autocommit_mode(db: Path) -> None:
    for conn in (sqlite3.connect(db), sqlite3.connect(db, autocommit=False)):  # legacy mode, PEP 249 manual mode
        try:
            with pytest.raises(InternalError) as info:
                TransactionManager(conn)
            assert info.value.code is ErrorCode.CONNECTION_NOT_AUTOCOMMIT
        finally:
            conn.close()


def test_manager_refuses_a_connection_already_in_a_transaction(db: Path) -> None:
    conn = connect(db)
    try:
        conn.execute("BEGIN")
        with pytest.raises(InternalError) as info:
            TransactionManager(conn)
        assert info.value.code is ErrorCode.TRANSACTION_ALREADY_OPEN
    finally:
        conn.close()


def test_transaction_opened_behind_the_managers_back_is_not_touched(make: Factory) -> None:
    mgr, conn = make()
    conn.real.execute("BEGIN")
    with pytest.raises(InternalError) as info, mgr.transaction():
        pass
    assert info.value.code is ErrorCode.TRANSACTION_ALREADY_OPEN
    assert conn.real.in_transaction  # left exactly as it was
    conn.real.execute("ROLLBACK")


def test_close_is_refused_during_a_transaction_and_idempotent_afterwards(make: Factory) -> None:
    mgr, conn = make()
    with mgr.transaction():
        with pytest.raises(InternalError) as info:
            mgr.close()
        assert info.value.code is ErrorCode.CLOSE_DURING_TRANSACTION
    mgr.close()
    mgr.close()
    assert conn.close_calls == 1
    assert not mgr.is_usable
    assert not mgr.was_invalidated
    with pytest.raises(StorageError) as again, mgr.transaction():
        pass
    assert again.value.code is ErrorCode.CONNECTION_UNUSABLE


# --- concurrency: SQLITE_BUSY -------------------------------------------------------------------------------------


def test_busy_at_begin_is_reported_and_leaves_the_manager_usable(db: Path, make: Factory) -> None:
    mgr, _ = make()
    other = connect(db)
    try:
        other.execute("BEGIN IMMEDIATE")  # another process holds the write lock
        with pytest.raises(StorageError) as info, mgr.transaction():
            pass
        assert info.value.code is ErrorCode.PROJECT_BUSY
        assert info.value.detail["sqlite_error"] == "SQLITE_BUSY"
        other.execute("ROLLBACK")
    finally:
        other.close()
    assert mgr.is_usable
    with mgr.transaction() as tx:
        tx.execute(INSERT, ("after",))
    assert committed_labels(db) == ["after"]


def test_busy_at_commit_is_a_failure_not_a_success(db: Path, make: Factory) -> None:
    mgr, conn = make()
    reader = connect(db)
    try:
        reader.execute("BEGIN")
        reader.execute("SELECT COUNT(*) FROM parent").fetchall()  # holds a SHARED lock until it ends
        with pytest.raises(StorageError) as info, mgr.transaction() as tx:
            tx.execute(INSERT, ("blocked",))
        assert info.value.code is ErrorCode.COMMIT_FAILED
        assert info.value.detail["cause"] == "PROJECT_BUSY"
        assert conn.statements[-2:] == ["COMMIT", "ROLLBACK"]
        reader.execute("ROLLBACK")
    finally:
        reader.close()
    assert committed_labels(db) == []
    assert mgr.is_usable
    with mgr.transaction() as tx:
        tx.execute(INSERT, ("retried",))
    assert committed_labels(db) == ["retried"]


# --- COMMIT and ROLLBACK failures ---------------------------------------------------------------------------------


def test_deferred_foreign_key_violation_fails_the_commit_and_rolls_back(db: Path, make: Factory) -> None:
    mgr, conn = make()
    with pytest.raises(StorageError) as info, mgr.transaction() as tx:
        tx.execute(INSERT, ("parent-row",))
        tx.execute("INSERT INTO child (label, parent_id) VALUES ('orphan', 999)")  # checked only at COMMIT
    assert info.value.code is ErrorCode.COMMIT_FAILED
    assert info.value.detail["cause"] == "CONSTRAINT_VIOLATION"
    assert info.value.detail["sqlite_error"] == "SQLITE_CONSTRAINT_FOREIGNKEY"
    assert_content_free(info.value)
    assert conn.statements[-2:] == ["COMMIT", "ROLLBACK"]
    assert committed_labels(db) == []
    assert mgr.is_usable
    assert_no_method_control(conn)


def test_simulated_disk_full_at_commit_with_the_transaction_still_open(db: Path, make: Factory) -> None:
    mgr, conn = make()
    conn.fail_before("COMMIT", coded_error("SQLITE_FULL", 13))
    with pytest.raises(StorageError) as info, mgr.transaction() as tx:
        tx.execute(INSERT, ("never",))
    assert info.value.code is ErrorCode.COMMIT_FAILED
    assert info.value.detail["cause"] == "DISK_FULL"
    assert_content_free(info.value)
    assert committed_labels(db) == []
    assert mgr.is_usable


def test_commit_io_error_with_the_transaction_still_open_rolls_back_then_invalidates(db: Path, make: Factory) -> None:
    mgr, conn = make()
    conn.fail_before("COMMIT", coded_error("SQLITE_IOERR_FSYNC", 1034))
    with pytest.raises(StorageError) as info, mgr.transaction() as tx:
        tx.execute(INSERT, ("never",))
    assert info.value.code is ErrorCode.COMMIT_FAILED
    assert "ROLLBACK" in conn.statements
    assert mgr.was_invalidated
    assert committed_labels(db) == []


def test_unknown_commit_outcome_after_an_automatic_rollback(db: Path, make: Factory) -> None:
    mgr, conn = make()
    conn.run_then_fail("COMMIT", "ROLLBACK", coded_error("SQLITE_IOERR", 10))
    with pytest.raises(StorageError) as info, mgr.transaction() as tx:
        tx.execute(INSERT, ("unknown",))
    assert info.value.code is ErrorCode.COMMIT_OUTCOME_UNKNOWN
    assert info.value.detail["cause"] == "IO_FAILURE"
    assert_content_free(info.value)
    assert mgr.was_invalidated
    assert conn.close_calls == 1
    assert committed_labels(db) == []


def test_unknown_commit_outcome_when_the_commit_point_had_passed(db: Path, make: Factory) -> None:
    """The error arrives after the data is durable: the manager must still not claim success or failure."""
    mgr, conn = make()
    conn.run_then_fail("COMMIT", "COMMIT", coded_error("SQLITE_IOERR_DELETE", 2570))
    with pytest.raises(StorageError) as info, mgr.transaction() as tx:
        tx.execute(INSERT, ("durable-but-unconfirmed",))
    assert info.value.code is ErrorCode.COMMIT_OUTCOME_UNKNOWN
    assert mgr.was_invalidated
    assert committed_labels(db) == ["durable-but-unconfirmed"]  # why the outcome is reported as unknown


def test_rollback_failure_invalidates_and_reports(db: Path, make: Factory) -> None:
    mgr, conn = make()
    conn.fail_before("ROLLBACK", coded_error("SQLITE_IOERR", 10))
    with pytest.raises(StorageError) as info, mgr.transaction() as tx:
        tx.execute(INSERT, ("pending",))
        raise ValueError(SECRET)
    assert info.value.code is ErrorCode.ROLLBACK_FAILED
    assert info.value.detail["cause"] == "ValueError"
    assert info.value.detail["rollback_error"] == "IO_FAILURE"
    assert_content_free(info.value)
    assert mgr.was_invalidated
    assert conn.close_calls == 1
    assert committed_labels(db) == []  # closing the connection discarded the open transaction


def test_rollback_failure_after_keyboard_interrupt_keeps_the_interrupt(db: Path, make: Factory) -> None:
    mgr, conn = make()
    conn.fail_before("ROLLBACK", coded_error("SQLITE_IOERR", 10))
    with pytest.raises(KeyboardInterrupt), mgr.transaction() as tx:
        tx.execute(INSERT, ("pending",))
        raise KeyboardInterrupt
    assert mgr.was_invalidated
    assert committed_labels(db) == []


def test_commit_failure_followed_by_rollback_failure(db: Path, make: Factory) -> None:
    mgr, conn = make()
    conn.fail_before("COMMIT", coded_error("SQLITE_BUSY", 5))
    conn.fail_before("ROLLBACK", coded_error("SQLITE_IOERR", 10))
    with pytest.raises(StorageError) as info, mgr.transaction() as tx:
        tx.execute(INSERT, ("pending",))
    assert info.value.code is ErrorCode.ROLLBACK_FAILED
    assert info.value.detail["cause"] == "PROJECT_BUSY"
    assert mgr.was_invalidated
    assert committed_labels(db) == []


def test_connection_commit_and_rollback_methods_are_never_called(db: Path, make: Factory) -> None:
    mgr, conn = make()
    with mgr.transaction() as tx:
        tx.execute(INSERT, ("ok",))
    with pytest.raises(RuntimeError), mgr.transaction() as tx:
        tx.execute(INSERT, ("no",))
        raise RuntimeError
    with pytest.raises(StorageError), mgr.transaction() as tx:
        tx.execute("INSERT INTO child (label, parent_id) VALUES ('orphan', 999)")
    assert_no_method_control(conn)
    assert conn.statements.count("BEGIN IMMEDIATE") == 3
    assert conn.statements.count("COMMIT") == 2
    assert conn.statements.count("ROLLBACK") == 2


# --- content-free errors ------------------------------------------------------------------------------------------


def test_invalid_stored_text_is_reported_without_quoting_it(db: Path, make: Factory) -> None:
    raw = connect(db)
    try:
        raw.execute(f"INSERT INTO parent (label) VALUES (CAST(x'ff{SECRET.encode().hex()}' AS TEXT))")
    finally:
        raw.close()
    mgr, _ = make()
    with pytest.raises(IntegrityError) as info, mgr.transaction() as tx:
        tx.query("SELECT label FROM parent")
    assert info.value.code is ErrorCode.INVALID_STORED_TEXT
    assert_content_free(info.value)
    assert mgr.is_usable


def test_lone_surrogate_and_oversized_integer_parameters_are_validation_errors(db: Path, make: Factory) -> None:
    mgr, _ = make()
    with pytest.raises(ValidationError) as text_info, mgr.transaction() as tx:
        tx.execute(INSERT, (SECRET + "\ud800",))
    assert text_info.value.code is ErrorCode.INVALID_TEXT_VALUE
    assert_content_free(text_info.value)
    with pytest.raises(ValidationError) as int_info, mgr.transaction() as tx:
        tx.execute("INSERT INTO parent (id, label) VALUES (?, 'x')", (2**70,))
    assert int_info.value.code is ErrorCode.VALUE_TOO_LARGE
    assert committed_labels(db) == []
