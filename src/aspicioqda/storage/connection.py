"""SQLite connection policy, safe opening and the project store (ADR-004 A5b).

This is the only module that calls ``sqlite3.connect`` (enforced by ``tools/check.py``).

Opening an existing project (``open_existing``) never recovers a rollback journal: if ``<project>-journal`` exists,
the open is refused with ``StorageError(RECOVERY_REQUIRED)`` *before* SQLite touches the file, because SQLite would
roll the journal back as a side effect of the first read. There is deliberately no flag to override this; recovery is
a separate, authorized procedure delivered in Stage 4 (ADR-004 A5b), and until then such a project stays refused.

Every connection is configured with the A5b policy and each value is read back; a mismatch closes the connection.
Read-only access goes through ``ProjectStore.read()``, which SQLite enforces with ``PRAGMA query_only``.

**Project lock (Step 4.1b).** ``open_existing`` requires the held ``ProjectLock`` of exactly this project, acquired by
the calling thread, and checks it *before* looking at companion files: a second AspicioQDA instance is refused with
``PROJECT_LOCKED`` when it tries to acquire the lock, never with ``RECOVERY_REQUIRED`` because the first instance has a
rollback journal open. The opened store is attached to the lock and keeps it:

- the lock cannot be released while the store's connection is open (``LOCK_IN_USE``);
- every read and write first checks that the lock is still held; every write transaction also checks that the lock
  file and the project file are still the same file objects. If not, the store closes its connection and raises
  ``StorageError(LOCK_LOST)``: it never keeps working without its lock.

Temporary creation stores (``create_new``) and the in-memory reference store have no lock and no project path; they are
never returned by the public project operations.
"""

import os
import sqlite3
import stat
import threading
import uuid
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
from aspicioqda.storage.fsops import FileIdentity, identity_of, is_reparse_point
from aspicioqda.storage.header import (
    SqliteHeader,
    check_committed_version,
    check_stable_fields,
    find_sidecars,
    read_header,
)
from aspicioqda.storage.location import canonical_project_path
from aspicioqda.storage.location import validate_local_path as validate_local_path  # re-exported (Stage 3 API)
from aspicioqda.storage.locking import ProjectLock, require_lock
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


def _identity(path: Path) -> FileIdentity:
    """The project file's identity. It must be one plain file: no reparse point, no second hard link."""
    try:
        link = os.lstat(path)
        info = os.stat(path)
    except FileNotFoundError:
        raise StorageError(ErrorCode.NOT_FOUND) from None
    except OSError:
        raise StorageError(ErrorCode.ACCESS_DENIED) from None
    if is_reparse_point(link):
        raise StorageError(ErrorCode.UNSUPPORTED_LOCATION, detail={"reason": "project_reparse_point"})
    if not stat.S_ISREG(info.st_mode):
        raise StorageError(ErrorCode.NOT_A_FILE)
    if info.st_nlink != 1:
        raise StorageError(ErrorCode.UNSUPPORTED_LOCATION, detail={"reason": "hard_linked_project"})
    return identity_of(info)


def open_existing(
    path: Path, *, lock: ProjectLock, max_user_version: int, policy: ConnectionPolicy = PROJECT_POLICY
) -> ProjectStore:
    """Open an existing project file read-write under its lock, without ever recovering a rollback journal.

    Order (every step before ``sqlite3.connect`` only reads the file system):

    1. the canonical project path (``storage.location``): local, absolute, parent folder resolved;
    2. ``lock`` is held by this thread for exactly this project and is still bound to its lock file
       (``InternalError(LOCK_REQUIRED)``, ``StorageError(LOCK_LOST)``);
    3. the file exists and is one plain file: no reparse point, one hard link (its identity is recorded);
    4. the header's stable fields match an AspicioQDA project (foreign files are refused before SQLite parses them);
    5. ``-wal``/``-shm`` companions -> refused; a ``-journal`` -> ``StorageError(RECOVERY_REQUIRED)``, file untouched.
       Because the lock is held, no other AspicioQDA session can own that journal;
    6. with no journal, the header's ``user_version`` is committed: 0 or newer than ``max_user_version`` -> refused;
    7. a read-only file -> ``StorageError(READ_ONLY)`` (read-only opening is a later tier);
    8. ``mode=rw`` connection, A5b policy applied and read back;
    9. ``application_id``, ``user_version``, encoding and page size read through SQLite must equal the header;
    10. the file identity is unchanged and the lock is still bound; the store is attached to the lock.

    Schema, storage-integrity and version checks follow in ``storage.project_file.open_project``.
    """
    local = canonical_project_path(path)
    require_lock(lock, local)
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
        require_lock(lock, local)
        store = ProjectStore(conn, policy, header, path=local, identity=identity, lock=lock, _key=_STORE_KEY)
        lock.attach(store)
    except sqlite3.Error as exc:
        conn.close()
        raise map_sqlite_error(exc) from None
    except BaseException:
        conn.close()
        raise
    return store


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

    A project store (from ``open_existing``) also records its canonical ``path``, the project file's ``identity``, a
    random session ``token`` and its ``lock``. Lifetime contract with the lock (Step 4.1b):

    - the store is attached to the lock when it is opened and detached when it is closed;
    - ``ProjectLock.release()`` is refused while the store's connection is open (``InternalError(LOCK_IN_USE)``), so
      the session closes the store first, then releases the lock;
    - before every read or write transaction the lock must still be held; before every write transaction the lock
      file and the project file must still be the same file objects. Otherwise the store closes its connection and
      raises ``StorageError(LOCK_LOST)``.
    """

    __slots__ = (
        "__weakref__",
        "_header",
        "_identity",
        "_lock",
        "_manager",
        "_path",
        "_policy",
        "_thread",
        "_token",
    )

    def __init__(
        self,
        conn: sqlite3.Connection,
        policy: ConnectionPolicy,
        header: SqliteHeader | None,
        *,
        path: Path | None = None,
        identity: FileIdentity | None = None,
        lock: ProjectLock | None = None,
        _key: object,
    ) -> None:
        if _key is not _STORE_KEY:
            raise InternalError(ErrorCode.INTERNAL, detail={"reason": "store_constructed_directly"})
        if (lock is None) != (identity is None):
            raise InternalError(ErrorCode.INTERNAL, detail={"reason": "store_lock_without_identity"})
        self._manager = TransactionManager(conn)
        self._policy = policy
        self._header = header
        self._path = path
        self._identity = identity
        self._lock = lock
        self._token = uuid.uuid4().hex
        self._thread = threading.get_ident()

    @property
    def policy(self) -> ConnectionPolicy:
        return self._policy

    @property
    def header(self) -> SqliteHeader | None:
        """The header read before opening (``None`` for a newly created file)."""
        return self._header

    @property
    def path(self) -> Path | None:
        """The canonical project path (``None`` for the in-memory reference store). Never put it in errors or logs."""
        return self._path

    @property
    def identity(self) -> FileIdentity | None:
        """The project file's identity when it was opened (``None`` for stores without a project lock)."""
        return self._identity

    @property
    def token(self) -> str:
        """A random identifier of this store's session (32 hex digits); it holds no content."""
        return self._token

    @property
    def lock(self) -> ProjectLock | None:
        """The project lock this store is bound to (``None`` for temporary and reference stores)."""
        return self._lock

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
        self._check_thread()
        self._check_lock(write=True)
        return self._manager.transaction()

    def read(self) -> AbstractContextManager[ReadTransaction]:
        """One read-only transaction; writes, including ``WITH ... INSERT``, are refused by SQLite."""
        self._check_thread()
        self._check_lock(write=False)
        return self._manager.read_transaction()

    def close(self) -> None:
        """Close the connection and detach it from its lock. Idempotent; refused while a transaction is open."""
        self._check_thread()
        self._manager.close()
        if self._lock is not None:
            self._lock.detach(self)

    def _check_thread(self) -> None:
        if threading.get_ident() != self._thread:
            raise InternalError(ErrorCode.WRONG_THREAD)

    def _check_lock(self, *, write: bool) -> None:
        """The store never works without its lock (see the class docstring)."""
        lock = self._lock
        if lock is None or not self._manager.is_usable or self._manager.in_transaction:
            return  # no lock to check, or the manager refuses the call itself
        if not lock.held:
            problem = "lock_released"
        elif write and not lock.still_bound():
            problem = "lock_file_changed"
        elif write and not self._project_file_unchanged():
            problem = "project_file_changed"
        else:
            return
        self._manager.close()
        lock.detach(self)
        raise StorageError(ErrorCode.LOCK_LOST, detail={"reason": problem})

    def _project_file_unchanged(self) -> bool:
        if self._path is None or self._identity is None:  # pragma: no cover - a locked store always has both
            return False
        try:
            info = os.lstat(self._path)
        except OSError:
            return False
        return not is_reparse_point(info) and stat.S_ISREG(info.st_mode) and identity_of(info) == self._identity
