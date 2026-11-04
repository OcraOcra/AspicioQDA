"""Translation of ``sqlite3`` exceptions into typed, content-free domain errors (ARCHITECTURE §4).

Only the numeric SQLite result code and its symbolic name are used. The exception message is never read: some
messages embed stored values (for example the binding's UTF-8 decode error quotes the column text), and SQL text can
reveal user input. Callers raise the mapped error ``from None`` so the original message does not travel in the
exception chain either.
"""

import sqlite3
from typing import Final

from aspicioqda.domain.errors import (
    AppError,
    DetailValue,
    ErrorCode,
    IntegrityError,
    InternalError,
    StorageError,
    ValidationError,
)

# Primary result codes (the low byte of an extended code), from the SQLite C API.
SQLITE_ERROR: Final = 1
SQLITE_INTERNAL: Final = 2
SQLITE_PERM: Final = 3
SQLITE_ABORT: Final = 4
SQLITE_BUSY: Final = 5
SQLITE_LOCKED: Final = 6
SQLITE_NOMEM: Final = 7
SQLITE_READONLY: Final = 8
SQLITE_INTERRUPT: Final = 9
SQLITE_IOERR: Final = 10
SQLITE_CORRUPT: Final = 11
SQLITE_FULL: Final = 13
SQLITE_CANTOPEN: Final = 14
SQLITE_PROTOCOL: Final = 15
SQLITE_SCHEMA: Final = 17
SQLITE_TOOBIG: Final = 18
SQLITE_CONSTRAINT: Final = 19
SQLITE_MISMATCH: Final = 20
SQLITE_MISUSE: Final = 21
SQLITE_AUTH: Final = 23
SQLITE_FORMAT: Final = 24
SQLITE_RANGE: Final = 25
SQLITE_NOTADB: Final = 26

_STORAGE: Final[dict[int, ErrorCode]] = {
    SQLITE_BUSY: ErrorCode.PROJECT_BUSY,
    SQLITE_LOCKED: ErrorCode.PROJECT_BUSY,
    SQLITE_FULL: ErrorCode.DISK_FULL,
    SQLITE_READONLY: ErrorCode.READ_ONLY,
    SQLITE_PERM: ErrorCode.ACCESS_DENIED,
    SQLITE_AUTH: ErrorCode.ACCESS_DENIED,
    SQLITE_CANTOPEN: ErrorCode.ACCESS_DENIED,
    SQLITE_IOERR: ErrorCode.IO_FAILURE,
    SQLITE_PROTOCOL: ErrorCode.IO_FAILURE,
    SQLITE_NOMEM: ErrorCode.STORAGE_FAILURE,
    SQLITE_INTERRUPT: ErrorCode.STORAGE_FAILURE,
    SQLITE_ABORT: ErrorCode.STORAGE_FAILURE,
}
_INTEGRITY: Final[dict[int, ErrorCode]] = {
    SQLITE_CORRUPT: ErrorCode.DATABASE_CORRUPT,
    SQLITE_NOTADB: ErrorCode.DATABASE_CORRUPT,
    SQLITE_FORMAT: ErrorCode.DATABASE_CORRUPT,
}
_VALIDATION: Final[dict[int, ErrorCode]] = {
    SQLITE_CONSTRAINT: ErrorCode.CONSTRAINT_VIOLATION,
    SQLITE_TOOBIG: ErrorCode.VALUE_TOO_LARGE,
}

#: After these, the connection's state can no longer be trusted: it is closed and the project must be reopened.
_INVALIDATING: Final = frozenset({SQLITE_IOERR, SQLITE_CORRUPT, SQLITE_NOTADB, SQLITE_FORMAT, SQLITE_NOMEM})


def result_code(exc: sqlite3.Error) -> int | None:
    """The extended SQLite result code, or ``None`` when the error was raised by the Python module itself."""
    code = getattr(exc, "sqlite_errorcode", None)
    return code if type(code) is int else None


def result_name(exc: sqlite3.Error) -> str:
    """The symbolic SQLite result name (e.g. ``SQLITE_CONSTRAINT_UNIQUE``), or the exception class name."""
    name = getattr(exc, "sqlite_errorname", None)
    return name if type(name) is str and name.startswith("SQLITE_") else type(exc).__name__


def primary_code(exc: sqlite3.Error) -> int | None:
    code = result_code(exc)
    return None if code is None else code & 0xFF


def invalidates_connection(exc: sqlite3.Error) -> bool:
    """Whether the connection must be closed after this error (I/O failure, corruption, out of memory)."""
    return primary_code(exc) in _INVALIDATING


def map_sqlite_error(exc: sqlite3.Error) -> AppError:
    """The typed domain error for a ``sqlite3`` exception. The message of ``exc`` is never used."""
    primary = primary_code(exc)
    detail: dict[str, DetailValue] = {"sqlite_error": result_name(exc)}
    if primary is None:
        # Raised by the binding, not by SQLite: misuse such as a closed connection or an unsupported parameter type.
        return InternalError(ErrorCode.SQL_ERROR, detail=detail)
    extended = result_code(exc)
    if extended is not None:
        detail["sqlite_code"] = extended
    if primary in _STORAGE:
        return StorageError(_STORAGE[primary], detail=detail)
    if primary in _INTEGRITY:
        return IntegrityError(_INTEGRITY[primary], detail=detail)
    if primary in _VALIDATION:
        return ValidationError(_VALIDATION[primary], detail=detail)
    # SQLITE_ERROR (syntax, missing table), SQLITE_MISUSE, SQLITE_RANGE, SQLITE_MISMATCH, SQLITE_SCHEMA and anything
    # unknown are programming errors from the application's point of view.
    return InternalError(ErrorCode.SQL_ERROR, detail=detail)
