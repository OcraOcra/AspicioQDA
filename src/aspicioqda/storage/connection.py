"""SQLite connection policy, safe opening and the project store (ADR-004 A5b).

This is the only module that calls ``sqlite3.connect`` (enforced by ``tools/check.py``).

Opening an existing project (``open_existing``) never recovers a rollback journal: if ``<project>-journal`` exists,
the open is refused with ``StorageError(RECOVERY_REQUIRED)`` *before* SQLite touches the file, because SQLite would
roll the journal back as a side effect of the first read. There is deliberately no flag to override this; recovery is
a separate, authorized procedure delivered in Stage 4 (ADR-004 A5b), and until then such a project stays refused.

Every connection is configured with the A5b policy and each value is read back; a mismatch closes the connection.
Read-only access goes through ``ProjectStore.read()``, which SQLite enforces with ``PRAGMA query_only``.
"""

import os
import re
import sqlite3
import stat
import threading
from collections.abc import Callable
from contextlib import AbstractContextManager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Literal, Protocol

from aspicioqda.domain.errors import (
    ErrorCode,
    IntegrityError,
    InternalError,
    StorageError,
    UnsupportedContent,
)
from aspicioqda.storage.header import (
    SqliteHeader,
    check_committed_version,
    check_stable_fields,
    find_sidecars,
    read_header,
)
from aspicioqda.storage.sqlite_errors import map_sqlite_error
from aspicioqda.storage.transaction import (
    ReadTransaction,
    SqlParameters,
    TransactionManager,
    WriteTransaction,
)

_SYNCHRONOUS_CODES: Final = {"EXTRA": 3}
_TEMP_STORE_CODES: Final = {"MEMORY": 2}
_MAX_BUSY_TIMEOUT_MS: Final = 60_000


@dataclass(frozen=True, slots=True)
class ConnectionPolicy:
    """The A5b connection settings. Only the busy timeout may vary (tests use short timeouts).

    The literal types, re-checked at run time, make it impossible to construct a weaker policy (another journal
    mode, locking mode, ``synchronous`` level or temp store). The hardening switches are not configurable at all.
    """

    journal_mode: Literal["DELETE"] = "DELETE"
    locking_mode: Literal["NORMAL"] = "NORMAL"
    synchronous: Literal["EXTRA"] = "EXTRA"
    temp_store: Literal["MEMORY"] = "MEMORY"
    busy_timeout_ms: int = 2000

    def __post_init__(self) -> None:
        if (self.journal_mode, self.locking_mode, self.synchronous, self.temp_store) != (
            "DELETE",
            "NORMAL",
            "EXTRA",
            "MEMORY",
        ):
            raise ValueError("only the ADR-004 A5b journal, locking, synchronous and temp-store settings are allowed")
        if type(self.busy_timeout_ms) is not int or not 1 <= self.busy_timeout_ms <= _MAX_BUSY_TIMEOUT_MS:
            raise ValueError("busy_timeout_ms must be an int between 1 and 60000")


#: The accepted A5b policy used for every project connection.
PROJECT_POLICY: Final = ConnectionPolicy()

# (option, value, setting name). Applied before any other statement; each is read back.
_SWITCHES: Final = (
    (sqlite3.SQLITE_DBCONFIG_DEFENSIVE, True, "defensive"),
    (sqlite3.SQLITE_DBCONFIG_TRUSTED_SCHEMA, False, "trusted_schema"),
    (sqlite3.SQLITE_DBCONFIG_DQS_DDL, False, "dqs_ddl"),
    (sqlite3.SQLITE_DBCONFIG_DQS_DML, False, "dqs_dml"),
    (sqlite3.SQLITE_DBCONFIG_ENABLE_TRIGGER, False, "enable_trigger"),
    (sqlite3.SQLITE_DBCONFIG_ENABLE_LOAD_EXTENSION, False, "extension_loading"),
)


class ConfigurableConnection(Protocol):
    """The part of ``sqlite3.Connection`` that configuration uses (a test double can implement it)."""

    def execute(self, sql: str, parameters: SqlParameters = (), /) -> sqlite3.Cursor: ...

    def setconfig(self, op: int, enable: bool = True, /) -> bool: ...

    def getconfig(self, op: int, /) -> bool: ...


def configure_connection(
    conn: ConfigurableConnection, policy: ConnectionPolicy, *, new_file: bool, in_memory: bool = False
) -> None:
    """Apply the A5b switches and pragmas and read every one back.

    Raises ``InternalError(POLICY_NOT_APPLIED)`` naming the setting that did not take effect. The caller closes the
    connection on any error. ``in_memory`` is only for the private reference database of ``open_reference_store``:
    SQLite keeps an in-memory database's journal in memory whatever ``journal_mode`` is requested.
    """
    for option, value, name in _SWITCHES:
        conn.setconfig(option, value)
        if conn.getconfig(option) is not value:
            raise InternalError(ErrorCode.POLICY_NOT_APPLIED, detail={"setting": name})
    pragmas: list[tuple[str, str, object]] = [
        ("PRAGMA foreign_keys = ON", "foreign_keys", 1),
        (
            f"PRAGMA journal_mode = {policy.journal_mode}",
            "journal_mode",
            "memory" if in_memory else policy.journal_mode.lower(),
        ),
        (f"PRAGMA locking_mode = {policy.locking_mode}", "locking_mode", policy.locking_mode.lower()),
        (f"PRAGMA synchronous = {policy.synchronous}", "synchronous", _SYNCHRONOUS_CODES[policy.synchronous]),
        (f"PRAGMA busy_timeout = {policy.busy_timeout_ms}", "busy_timeout", policy.busy_timeout_ms),
        (f"PRAGMA temp_store = {policy.temp_store}", "temp_store", _TEMP_STORE_CODES[policy.temp_store]),
        ("PRAGMA query_only = 0", "query_only", 0),
    ]
    if new_file:
        pragmas.insert(0, ("PRAGMA encoding = 'UTF-8'", "encoding", "UTF-8"))
    for statement, name, expected in pragmas:
        conn.execute(statement).fetchall()
        row = conn.execute(f"PRAGMA {name}").fetchone()
        if row is None or row[0] != expected:
            raise InternalError(ErrorCode.POLICY_NOT_APPLIED, detail={"setting": name})


# --- paths ----------------------------------------------------------------------------------------------------------

_DRIVE: Final = re.compile(r"[A-Za-z]:")


def validate_local_path(path: Path) -> Path:
    """Accept only an absolute path on a local drive letter (Windows) or an absolute POSIX path.

    UNC paths (``\\\\server\\share``), device and extended-length paths (``\\\\.\\``, ``\\\\?\\``) and relative
    paths are refused with ``StorageError(UNSUPPORTED_LOCATION)``: network shares are unsupported (ADR-004 A5b).
    A mapped network drive letter cannot be recognized from the path alone (a later location check).
    """
    raw = os.fspath(path)
    if "\x00" in raw:
        raise StorageError(ErrorCode.UNSUPPORTED_LOCATION, detail={"reason": "nul_in_path"})
    if raw.startswith(("\\\\", "//")):
        raise StorageError(ErrorCode.UNSUPPORTED_LOCATION, detail={"reason": "unc_or_device_path"})
    if os.name == "nt" and _DRIVE.fullmatch(path.drive) is None:
        raise StorageError(ErrorCode.UNSUPPORTED_LOCATION, detail={"reason": "no_drive_letter"})
    if not path.is_absolute():
        raise StorageError(ErrorCode.UNSUPPORTED_LOCATION, detail={"reason": "relative_path"})
    return path


def project_uri(path: Path, *, create: bool) -> str:
    """The SQLite ``file:`` URI for ``path``: percent-encoded, ``mode=rw`` (never creates) or ``mode=rwc``."""
    local = validate_local_path(path)
    return f"{local.as_uri()}?mode={'rwc' if create else 'rw'}"


# --- opening ----------------------------------------------------------------------------------------------------


def _connect(uri: str, policy: ConnectionPolicy) -> sqlite3.Connection:
    try:
        return sqlite3.connect(
            uri,
            uri=True,
            autocommit=True,
            check_same_thread=True,
            timeout=policy.busy_timeout_ms / 1000,
            detect_types=0,
        )
    except sqlite3.Error as exc:
        raise map_sqlite_error(exc) from None


def _configured(
    conn: sqlite3.Connection, policy: ConnectionPolicy, *, new_file: bool, in_memory: bool = False
) -> sqlite3.Connection:
    try:
        configure_connection(conn, policy, new_file=new_file, in_memory=in_memory)
    except sqlite3.Error as exc:
        conn.close()
        raise map_sqlite_error(exc) from None
    except BaseException:
        conn.close()
        raise
    return conn


def _identity(path: Path) -> tuple[int, int]:
    try:
        info = os.stat(path)
    except FileNotFoundError:
        raise StorageError(ErrorCode.NOT_FOUND) from None
    except OSError:
        raise StorageError(ErrorCode.ACCESS_DENIED) from None
    if not stat.S_ISREG(info.st_mode):
        raise StorageError(ErrorCode.NOT_A_FILE)
    return info.st_dev, info.st_ino


def open_existing(path: Path, *, max_user_version: int, policy: ConnectionPolicy = PROJECT_POLICY) -> ProjectStore:
    """Open an existing project file read-write, without ever recovering a rollback journal.

    Order (every step before ``sqlite3.connect`` only reads the file system):

    1. the path is local and absolute; the file exists and is a regular file (its identity is recorded);
    2. the header's stable fields match an AspicioQDA project (foreign files are refused before SQLite parses them);
    3. ``-wal``/``-shm`` companions -> refused; a ``-journal`` -> ``StorageError(RECOVERY_REQUIRED)``, file untouched;
    4. with no journal, the header's ``user_version`` is committed: 0 or newer than ``max_user_version`` -> refused;
    5. a read-only file -> ``StorageError(READ_ONLY)`` (read-only opening is a later tier);
    6. ``mode=rw`` connection, A5b policy applied and read back;
    7. ``application_id``, ``user_version``, encoding and page size read through SQLite must equal the header;
    8. the file identity must be unchanged.

    Schema, storage-integrity and version checks follow in ``storage.project_file.open_project``.
    """
    local = validate_local_path(path)
    identity = _identity(local)
    header = read_header(local)
    check_stable_fields(header)
    sidecars = find_sidecars(local)
    if sidecars.wal or sidecars.shm:
        raise UnsupportedContent(ErrorCode.UNSUPPORTED_FILE_FORMAT, detail={"reason": "wal_companion_files"})
    if sidecars.journal:
        raise StorageError(ErrorCode.RECOVERY_REQUIRED, detail={"reason": "rollback_journal_present"})
    check_committed_version(header, max_user_version=max_user_version)
    if not os.access(local, os.W_OK):
        raise StorageError(ErrorCode.READ_ONLY)
    conn = _configured(_connect(project_uri(local, create=False), policy), policy, new_file=False)
    try:
        _verify_against_header(conn, header)
        if _identity(local) != identity:
            raise StorageError(ErrorCode.FILE_CHANGED_DURING_OPEN)
    except sqlite3.Error as exc:
        conn.close()
        raise map_sqlite_error(exc) from None
    except BaseException:
        conn.close()
        raise
    return ProjectStore(conn, policy, header, _key=_STORE_KEY)


def _verify_against_header(conn: sqlite3.Connection, header: SqliteHeader) -> None:
    observed = {
        "application_id": conn.execute("PRAGMA application_id").fetchone()[0],
        "user_version": conn.execute("PRAGMA user_version").fetchone()[0],
        "encoding": conn.execute("PRAGMA encoding").fetchone()[0],
        "page_size": conn.execute("PRAGMA page_size").fetchone()[0],
    }
    expected = {
        "application_id": header.application_id,
        "user_version": header.user_version,
        "encoding": header.encoding_name,
        "page_size": header.page_size,
    }
    for name, value in expected.items():
        if observed[name] != value:
            raise IntegrityError(ErrorCode.INCONSISTENT_HEADER, detail={"field": name})


def create_new(path: Path, *, policy: ConnectionPolicy = PROJECT_POLICY) -> ProjectStore:
    """Create a new, empty database file and return its configured store.

    Refuses an existing path or existing companion files (nothing is overwritten). ``storage.project_file`` uses it
    for the temporary file of an atomic project creation. If configuration fails, the empty file this call created
    is removed; a non-empty file never is.
    """
    local = validate_local_path(path)
    if os.path.lexists(local):
        raise StorageError(ErrorCode.ALREADY_EXISTS)
    if find_sidecars(local).any:
        raise StorageError(ErrorCode.ALREADY_EXISTS, detail={"reason": "companion_files"})
    if not local.parent.is_dir():
        raise StorageError(ErrorCode.NOT_FOUND, detail={"reason": "parent_folder"})
    conn = _connect(project_uri(local, create=True), policy)
    try:
        _configured(conn, policy, new_file=True)
    except BaseException:
        with suppress(OSError):
            if os.stat(local).st_size == 0:
                os.remove(local)
        raise
    return ProjectStore(conn, policy, None, _key=_STORE_KEY)


def open_reference_store(policy: ConnectionPolicy = PROJECT_POLICY) -> ProjectStore:
    """A private, empty in-memory database configured like a project connection.

    Used only to build the expected schema (``storage.schema``): the same hardening switches and pragmas apply, so
    the reference is produced under the same restrictions as a real project. It is never a project and has no file.
    """
    try:
        conn = sqlite3.connect(":memory:", autocommit=True, check_same_thread=True, detect_types=0)
    except sqlite3.Error as exc:
        raise map_sqlite_error(exc) from None
    _configured(conn, policy, new_file=True, in_memory=True)
    return ProjectStore(conn, policy, None, _key=_STORE_KEY)


# --- the project store ------------------------------------------------------------------------------------------

_STORE_KEY: Final = object()


class ProjectStore:
    """The one SQLite connection of an open project, with its transaction manager (ADR-004 A5b, D13).

    Created only by ``open_existing``, ``create_new`` and ``open_reference_store`` (used by ``storage.project_file``
    and ``storage.schema``), so every store has a verified A5b connection. It is used from the thread that created
    it; other threads get ``InternalError(WRONG_THREAD)``. There is no API that runs arbitrary SQL outside a
    transaction handle.
    """

    __slots__ = ("_header", "_manager", "_policy", "_thread")

    def __init__(
        self,
        conn: sqlite3.Connection,
        policy: ConnectionPolicy,
        header: SqliteHeader | None,
        *,
        _key: object,
    ) -> None:
        if _key is not _STORE_KEY:
            raise InternalError(ErrorCode.INTERNAL, detail={"reason": "store_constructed_directly"})
        self._manager = TransactionManager(conn)
        self._policy = policy
        self._header = header
        self._thread = threading.get_ident()

    @property
    def policy(self) -> ConnectionPolicy:
        return self._policy

    @property
    def header(self) -> SqliteHeader | None:
        """The header read before opening (``None`` for a newly created file)."""
        return self._header

    @property
    def sqlite_version(self) -> str:
        return sqlite3.sqlite_version

    @property
    def is_usable(self) -> bool:
        return self._manager.is_usable

    @property
    def was_invalidated(self) -> bool:
        return self._manager.was_invalidated

    @property
    def in_transaction(self) -> bool:
        return self._manager.in_transaction

    def transaction(self) -> AbstractContextManager[WriteTransaction]:
        """One write transaction (``BEGIN IMMEDIATE`` ... ``COMMIT``; see ``storage.transaction``)."""
        return self._on_owner_thread(self._manager.transaction)

    def read(self) -> AbstractContextManager[ReadTransaction]:
        """One read-only transaction; writes, including ``WITH ... INSERT``, are refused by SQLite."""
        return self._on_owner_thread(self._manager.read_transaction)

    def close(self) -> None:
        """Close the connection. Idempotent; refused while a transaction is open."""
        self._check_thread()
        self._manager.close()

    def _check_thread(self) -> None:
        if threading.get_ident() != self._thread:
            raise InternalError(ErrorCode.WRONG_THREAD)

    def _on_owner_thread[T](self, factory: Callable[[], T]) -> T:
        self._check_thread()
        return factory()
