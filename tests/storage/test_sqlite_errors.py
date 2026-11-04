"""SQLite exceptions map to typed domain errors by result code only, never by message."""

import sqlite3

import pytest

from aspicioqda.domain.errors import ErrorCode, IntegrityError, InternalError, StorageError, ValidationError
from aspicioqda.storage.sqlite_errors import invalidates_connection, map_sqlite_error, primary_code, result_name

SECRET = "texto-confidencial"


def coded(name: str, code: int) -> sqlite3.OperationalError:
    exc = sqlite3.OperationalError(f"message quoting {SECRET}")
    exc.sqlite_errorcode = code
    exc.sqlite_errorname = name
    return exc


@pytest.mark.parametrize(
    ("name", "code", "category", "expected"),
    [
        ("SQLITE_BUSY", 5, StorageError, ErrorCode.PROJECT_BUSY),
        ("SQLITE_BUSY_SNAPSHOT", 517, StorageError, ErrorCode.PROJECT_BUSY),
        ("SQLITE_LOCKED", 6, StorageError, ErrorCode.PROJECT_BUSY),
        ("SQLITE_FULL", 13, StorageError, ErrorCode.DISK_FULL),
        ("SQLITE_READONLY", 8, StorageError, ErrorCode.READ_ONLY),
        ("SQLITE_CANTOPEN", 14, StorageError, ErrorCode.ACCESS_DENIED),
        ("SQLITE_PERM", 3, StorageError, ErrorCode.ACCESS_DENIED),
        ("SQLITE_IOERR", 10, StorageError, ErrorCode.IO_FAILURE),
        ("SQLITE_IOERR_DELETE", 2570, StorageError, ErrorCode.IO_FAILURE),
        ("SQLITE_NOMEM", 7, StorageError, ErrorCode.STORAGE_FAILURE),
        ("SQLITE_CORRUPT", 11, IntegrityError, ErrorCode.DATABASE_CORRUPT),
        ("SQLITE_NOTADB", 26, IntegrityError, ErrorCode.DATABASE_CORRUPT),
        ("SQLITE_CONSTRAINT_UNIQUE", 2067, ValidationError, ErrorCode.CONSTRAINT_VIOLATION),
        ("SQLITE_CONSTRAINT_FOREIGNKEY", 787, ValidationError, ErrorCode.CONSTRAINT_VIOLATION),
        ("SQLITE_TOOBIG", 18, ValidationError, ErrorCode.VALUE_TOO_LARGE),
        ("SQLITE_ERROR", 1, InternalError, ErrorCode.SQL_ERROR),
        ("SQLITE_MISUSE", 21, InternalError, ErrorCode.SQL_ERROR),
        ("SQLITE_UNKNOWN_FUTURE", 99, InternalError, ErrorCode.SQL_ERROR),
    ],
)
def test_mapping_by_result_code(name: str, code: int, category: type, expected: ErrorCode) -> None:
    err = map_sqlite_error(coded(name, code))
    assert type(err) is category
    assert err.code is expected
    assert err.detail["sqlite_error"] == name
    assert err.detail["sqlite_code"] == code
    assert SECRET not in str(err)
    assert SECRET not in repr(err)


def test_errors_raised_by_the_binding_have_no_result_code() -> None:
    conn = sqlite3.connect(":memory:", autocommit=True)
    conn.close()
    with pytest.raises(sqlite3.ProgrammingError) as info:
        conn.execute("SELECT 1")
    assert primary_code(info.value) is None
    assert result_name(info.value) == "ProgrammingError"
    err = map_sqlite_error(info.value)
    assert type(err) is InternalError
    assert err.code is ErrorCode.SQL_ERROR


def test_real_sqlite_error_carries_its_code() -> None:
    conn = sqlite3.connect(":memory:", autocommit=True)
    try:
        conn.execute("CREATE TABLE t (x TEXT NOT NULL)")
        with pytest.raises(sqlite3.IntegrityError) as info:
            conn.execute("INSERT INTO t VALUES (NULL)")
    finally:
        conn.close()
    err = map_sqlite_error(info.value)
    assert type(err) is ValidationError
    assert err.detail["sqlite_error"] == "SQLITE_CONSTRAINT_NOTNULL"


@pytest.mark.parametrize(
    ("name", "code", "invalidates"),
    [
        ("SQLITE_IOERR_WRITE", 778, True),
        ("SQLITE_CORRUPT", 11, True),
        ("SQLITE_NOTADB", 26, True),
        ("SQLITE_NOMEM", 7, True),
        ("SQLITE_FULL", 13, False),
        ("SQLITE_BUSY", 5, False),
        ("SQLITE_CONSTRAINT_CHECK", 275, False),
    ],
)
def test_which_errors_invalidate_the_connection(name: str, code: int, invalidates: bool) -> None:
    assert invalidates_connection(coded(name, code)) is invalidates
