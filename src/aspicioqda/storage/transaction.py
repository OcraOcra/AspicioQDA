"""Explicit SQLite transactions on the single writer connection (ADR-004 A5a, ARCHITECTURE §3).

The writer connection is opened with ``autocommit=True`` (PEP 249 autocommit mode). In that mode the ``sqlite3``
module never opens transactions implicitly, and the connection's commit and rollback methods do nothing, so they are
never used here: every transaction is controlled with explicit SQL (``BEGIN IMMEDIATE``, ``COMMIT``, ``ROLLBACK``).

``TransactionManager.transaction()`` gives one transaction per command:

- success: ``COMMIT``; the changes are durable at the configured ``synchronous`` level;
- any exception in the body (including ``KeyboardInterrupt``): ``ROLLBACK``, then the exception propagates;
- ``COMMIT`` fails and the transaction is still open: ``ROLLBACK`` and ``StorageError(COMMIT_FAILED)``;
- ``COMMIT`` fails and the transaction is no longer open: SQLite may have rolled back automatically, or the commit
  point may already have passed. The outcome is unknown: ``StorageError(COMMIT_OUTCOME_UNKNOWN)`` and the manager is
  invalidated. Success is never reported unless ``COMMIT`` returned normally;
- ``ROLLBACK`` fails: ``StorageError(ROLLBACK_FAILED)`` and the manager is invalidated;
- a nested ``transaction()`` is refused with ``InternalError(NESTED_TRANSACTION)`` before anything is executed, so the
  outer transaction is not touched.

Invalidation closes the connection (SQLite then rolls back any open transaction, or leaves a hot journal that the next
open recovers) and refuses every later call with ``StorageError(CONNECTION_UNUSABLE)``. The project must be reopened.

All SQLite errors are translated into content-free domain errors and raised ``from None`` (``sqlite_errors``).
Statements run only through the ``WriteTransaction`` handle, which never exposes a cursor and refuses transaction
control statements. No Qt, no threads, no I/O beyond the given connection.
"""

import re
import sqlite3
from collections.abc import Generator, Sequence
from contextlib import contextmanager, suppress
from typing import Any, NoReturn, Protocol

from aspicioqda.domain.errors import AppError, ErrorCode, IntegrityError, InternalError, StorageError, ValidationError
from aspicioqda.storage.sqlite_errors import invalidates_connection, map_sqlite_error, primary_code, result_name

type SqlValue = str | int | float | bytes | None
type SqlParameters = tuple[SqlValue, ...]
type Row = tuple[Any, ...]

# Statements that would end, nest or escape the managed transaction. Checked on the first keyword only: this is a
# guard against programming mistakes, not a security boundary (all SQL is application-authored).
_CONTROL_STATEMENT = re.compile(r"\s*(BEGIN|COMMIT|END|ROLLBACK|SAVEPOINT|RELEASE|ATTACH|DETACH|VACUUM)\b", re.I)


class SqlConnection(Protocol):
    """The part of ``sqlite3.Connection`` the transaction manager uses. Commit and rollback methods are absent."""

    @property
    def in_transaction(self) -> bool: ...

    @property
    def autocommit(self) -> int: ...

    def execute(self, sql: str, parameters: SqlParameters = (), /) -> sqlite3.Cursor: ...

    def executemany(self, sql: str, parameters: Sequence[SqlParameters], /) -> sqlite3.Cursor: ...

    def close(self) -> None: ...


def _cause(exc: BaseException) -> str:
    """A content-free token naming what went wrong, for error detail."""
    if isinstance(exc, AppError):
        return exc.code.value
    if isinstance(exc, sqlite3.Error):
        return map_sqlite_error(exc).code.value
    return type(exc).__name__


class WriteTransaction:
    """Handle for executing statements inside one open transaction. Valid only inside its ``with`` block."""

    __slots__ = ("_closed", "_owner")

    def __init__(self, owner: TransactionManager) -> None:
        self._owner = owner
        self._closed = False

    @property
    def active(self) -> bool:
        return not self._closed

    def execute(self, sql: str, parameters: SqlParameters = ()) -> int:
        """Run one statement; return the number of rows it changed (``-1`` for statements that change none)."""
        conn = self._prepare(sql)
        try:
            return conn.execute(sql, parameters).rowcount
        except sqlite3.Error as exc:
            raise self._owner._translate(exc) from None
        except UnicodeEncodeError:
            raise ValidationError(ErrorCode.INVALID_TEXT_VALUE) from None
        except OverflowError:
            raise ValidationError(ErrorCode.VALUE_TOO_LARGE) from None

    def execute_many(self, sql: str, rows: Sequence[SqlParameters]) -> int:
        """Run one statement once per parameter tuple; return the total number of rows changed."""
        conn = self._prepare(sql)
        try:
            return conn.executemany(sql, rows).rowcount
        except sqlite3.Error as exc:
            raise self._owner._translate(exc) from None
        except UnicodeEncodeError:
            raise ValidationError(ErrorCode.INVALID_TEXT_VALUE) from None
        except OverflowError:
            raise ValidationError(ErrorCode.VALUE_TOO_LARGE) from None

    def query(self, sql: str, parameters: SqlParameters = ()) -> list[Row]:
        """Run one query inside the transaction and return all rows (fully fetched, so no cursor escapes)."""
        conn = self._prepare(sql)
        try:
            cursor = conn.execute(sql, parameters)
        except sqlite3.Error as exc:
            raise self._owner._translate(exc) from None
        except UnicodeEncodeError:
            raise ValidationError(ErrorCode.INVALID_TEXT_VALUE) from None
        except OverflowError:
            raise ValidationError(ErrorCode.VALUE_TOO_LARGE) from None
        try:
            rows: list[Row] = cursor.fetchall()
        except sqlite3.Error as exc:
            if primary_code(exc) is None:
                # Raised by the binding while converting a value: stored TEXT that is not valid UTF-8. Its message
                # quotes the stored text, so it is replaced, never shown.
                raise IntegrityError(ErrorCode.INVALID_STORED_TEXT, detail={"sqlite_error": result_name(exc)}) from None
            raise self._owner._translate(exc) from None
        return rows

    def _prepare(self, sql: str) -> SqlConnection:
        if self._closed:
            raise InternalError(ErrorCode.TRANSACTION_CLOSED)
        conn = self._owner._usable_connection()
        if _CONTROL_STATEMENT.match(sql):
            raise InternalError(ErrorCode.TRANSACTION_CONTROL_STATEMENT)
        if not conn.in_transaction:
            # SQLite ended the transaction itself (an automatic rollback after an error the body did not propagate).
            # Running the statement now would autocommit it on its own, so it is refused.
            raise InternalError(ErrorCode.TRANSACTION_LOST)
        return conn


class TransactionManager:
    """Owns one writer connection and runs one explicit transaction at a time on it."""

    __slots__ = ("_active", "_conn", "_invalidated", "_usable")

    def __init__(self, conn: SqlConnection) -> None:
        if conn.autocommit is not True:
            raise InternalError(ErrorCode.CONNECTION_NOT_AUTOCOMMIT)
        if conn.in_transaction:
            raise InternalError(ErrorCode.TRANSACTION_ALREADY_OPEN)
        self._conn = conn
        self._usable = True
        self._invalidated = False
        self._active: WriteTransaction | None = None

    @property
    def is_usable(self) -> bool:
        """False after ``close()`` or after invalidation."""
        return self._usable

    @property
    def was_invalidated(self) -> bool:
        """True if the connection was closed because its state could no longer be trusted."""
        return self._invalidated

    @property
    def in_transaction(self) -> bool:
        return self._active is not None

    @contextmanager
    def transaction(self) -> Generator[WriteTransaction]:
        """One ``BEGIN IMMEDIATE`` ... ``COMMIT`` transaction. See the module docstring for every failure path."""
        conn = self._usable_connection()
        if self._active is not None:
            raise InternalError(ErrorCode.NESTED_TRANSACTION)
        if conn.in_transaction:
            raise InternalError(ErrorCode.TRANSACTION_ALREADY_OPEN)
        try:
            conn.execute("BEGIN IMMEDIATE")
        except sqlite3.Error as exc:
            raise self._translate(exc) from None
        handle = WriteTransaction(self)
        self._active = handle
        try:
            try:
                yield handle
            except sqlite3.Error as exc:
                # Only reachable if the body used SQLite outside the handle; translated so no message escapes.
                self._roll_back_after(exc)
                raise self._translate(exc) from None
            except BaseException as exc:
                self._roll_back_after(exc)
                raise
            self._commit()
        finally:
            handle._closed = True
            self._active = None

    def close(self) -> None:
        """Close the connection. Idempotent. Refused while a transaction is open."""
        if self._active is not None:
            raise InternalError(ErrorCode.CLOSE_DURING_TRANSACTION)
        if self._usable:
            self._usable = False
            self._conn.close()

    # --- internals -------------------------------------------------------------------------------------------------

    def _usable_connection(self) -> SqlConnection:
        if not self._usable:
            raise StorageError(ErrorCode.CONNECTION_UNUSABLE)
        return self._conn

    def _translate(self, exc: sqlite3.Error) -> AppError:
        if invalidates_connection(exc):
            self._invalidate()
        return map_sqlite_error(exc)

    def _invalidate(self) -> None:
        if not self._usable:
            return
        self._usable = False
        self._invalidated = True
        with suppress(Exception):  # the connection is being abandoned; nothing more can be done with it
            self._conn.close()

    def _roll_back_after(self, original: BaseException) -> None:
        """Roll back after the body raised ``original``. Raises ``ROLLBACK_FAILED`` if that is impossible."""
        if not self._usable:
            return  # already invalidated: the closed connection cannot hold the transaction any more
        try:
            if self._conn.in_transaction:
                self._conn.execute("ROLLBACK")
        except Exception as exc:
            self._invalidate()
            if isinstance(original, Exception):
                raise StorageError(
                    ErrorCode.ROLLBACK_FAILED, detail={"cause": _cause(original), "rollback_error": _cause(exc)}
                ) from None
            # KeyboardInterrupt, SystemExit: the connection is closed, and the original propagates.

    def _commit(self) -> None:
        conn = self._conn
        if not self._usable:
            raise StorageError(ErrorCode.CONNECTION_UNUSABLE)
        if not conn.in_transaction:
            # The body swallowed an error after which SQLite rolled back by itself. Nothing was committed.
            raise InternalError(ErrorCode.TRANSACTION_LOST)
        try:
            conn.execute("COMMIT")
        except Exception as exc:
            self._handle_failed_commit(exc)

    def _handle_failed_commit(self, exc: Exception) -> NoReturn:
        cause = _cause(exc)
        sqlite_error = result_name(exc) if isinstance(exc, sqlite3.Error) else type(exc).__name__
        try:
            still_open = self._conn.in_transaction
        except Exception:
            still_open = False  # the connection cannot even report its state: treat the outcome as unknown
        if not still_open:
            self._invalidate()
            raise StorageError(
                ErrorCode.COMMIT_OUTCOME_UNKNOWN, detail={"cause": cause, "sqlite_error": sqlite_error}
            ) from None
        try:
            self._conn.execute("ROLLBACK")
        except Exception as rollback_exc:
            self._invalidate()
            raise StorageError(
                ErrorCode.ROLLBACK_FAILED, detail={"cause": cause, "rollback_error": _cause(rollback_exc)}
            ) from None
        if isinstance(exc, sqlite3.Error) and invalidates_connection(exc):
            self._invalidate()
        raise StorageError(ErrorCode.COMMIT_FAILED, detail={"cause": cause, "sqlite_error": sqlite_error}) from None
