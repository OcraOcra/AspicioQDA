"""Advisory project lock file under an operating-system lock (ADR-004 A5b, decision D9). Stage 4, Step 4.1a.

**What it is for.** It coordinates AspicioQDA instances: a friendly "already open" refusal and the takeover of a stale
lock. It is **never** relied on for integrity: SQLite's own locking and the single writer provide that. Another
program (for example an external SQLite tool) can ignore this lock entirely; nothing here prevents that.

**Lock file.** ``<project>.lock`` beside the project. It holds one fixed-size 512-byte record:

- line 1: ``AQDA-LOCK/1``;
- line 2: canonical JSON with exactly ``format``, ``pid``, ``process_start`` (Windows FILETIME of this process's
  creation), ``host_id`` (a fingerprint of the computer, see below), ``app_version`` and ``opened_at`` (UTC timestamp).
  No path, no user
  name, no research content;
- line 3: the SHA-256 of line 2, so a torn or edited record is detected;
- space padding and a final newline.

``host_id`` is the first 32 hex digits of SHA-256 over ``aspicioqda-lock-host:`` and the case-folded NetBIOS computer
name. The name itself is not stored because computer names often contain the user's name. The fingerprint is a
pseudonym, not anonymization: a known name can be hashed and compared.

The file is **persistent**: it is never deleted by this module, after release or otherwise. Its existence is never
proof of a live session; only the operating-system lock is.

**Liveness.** The holder keeps a mandatory Windows byte-range lock (``msvcrt.locking``) on one byte at offset 65536,
beyond the record, for the whole life of its ``ProjectLock``; the record stays readable by others. On this host:

- the byte cannot be locked (within ``retry_seconds``) -> ``StorageError(PROJECT_LOCKED)``, with the holder's pid,
  same-host flag and opening time when its record is readable;
- the byte can be locked -> the previous holder has released it or exited (the OS releases a process's locks when its
  handles close). PID and start time are diagnostics only and never decide liveness, so PID reuse does not matter.

**After acquiring the byte, the record decides** (the file is changed only in the first two cases):

1. the record this call itself published (see below) -> used as is;
2. a valid record from **this host** -> stale lock: reused and rewritten; the old record is ``previous_holder``;
3. a valid record from **another host** -> ``StorageError(LOCK_HELD_OTHER_HOST)``: treated as live (ADR-004), file
   untouched. There is no override;
4. anything else (empty, NUL bytes, truncated, wrong checksum, unknown version, missing or extra fields, foreign
   bytes) -> ``StorageError(LOCK_UNAVAILABLE, reason=metadata_ambiguous)``; larger than 4 KiB ->
   ``metadata_oversized``. Without a provable host nothing is taken over, and the file is untouched.

**Creating the file.** A missing lock file is published complete: the record is written to
``<project>.lock.<random>.new`` (exclusive create, fsync) and renamed onto ``<project>.lock`` without replacing
anything, so a published lock file is never empty or partial. If another process wins that rename, its file is used and
this call's temporary file is removed. A crash between the two steps leaves only the ``.new`` file (diagnostic fields,
no content); it is not removed automatically.

**File objects.** The lock path must be a regular file with one link (a hard link could make a record write clobber
another file), never a directory, symbolic link, junction or other reparse point. The ``lstat`` identity before
opening, the ``fstat`` identity of the open handle and the ``lstat`` identity after locking must all be the same file
object. While the lock is held, Windows refuses to rename, replace or delete the file (Python opens files without
``FILE_SHARE_DELETE``), so another process cannot lock a different file object at the same path; ``still_bound()``
re-checks the binding for later callers.

**Same process.** A registry of held lock files (by file identity) refuses a second acquisition in this process with
``PROJECT_LOCKED`` (``reason=this_process``); Windows would refuse the second handle's lock as well.

**Location and path (Step 4.1b).** The project path is first made canonical and its location checked
(``storage.location``): the lock file is ``<canonical project path>.lock``, so every spelling of the same folder
(letter case, junctions, ``subst`` drives, short names) yields the same lock file, and an unsupported or
indeterminate location is refused before any file is created. ``storage.location.classify_location`` reports the
heuristic indicators of unsupported storage (network, removable, optical,
RAM or unknown drives, cloud-file placeholders, OneDrive folders). It never declares a location safe, and it is not
enforced here (Step 4.1b).

Errors are content-free: no paths, host names or user names. Windows only; elsewhere ``LOCK_UNAVAILABLE(platform)``.
"""

import errno
import json
import os
import re
import stat
import sys
import threading
import time
import uuid
import weakref
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import Final, Protocol, Self

from aspicioqda import __version__
from aspicioqda.domain.digests import sha256_bytes, sha256_text
from aspicioqda.domain.errors import DetailValue, ErrorCode, InternalError, StorageError, ValidationError
from aspicioqda.domain.records import parse_timestamp, utc_now
from aspicioqda.storage.fsops import FileIdentity, identity_of, is_reparse_point, remove_own_files, rename_no_replace
from aspicioqda.storage.header import companion_path
from aspicioqda.storage.location import canonical_project_path, require_supported_location, same_project_path

if sys.platform == "win32":
    import ctypes
    import msvcrt
    from ctypes import wintypes

LOCK_SUFFIX: Final = ".lock"
RECORD_SIZE: Final = 512
#: A lock file larger than this is never read further, reused or overwritten.
READ_CAP: Final = 4096
#: The locked byte lies beyond any record, so other processes can still read the record.
LOCK_OFFSET: Final = 65536
#: Default time to wait for a lock to be released (Windows may release a finished process's locks after a delay).
DEFAULT_RETRY_SECONDS: Final = 1.0
_MAX_RETRY_SECONDS: Final = 30.0
_POLL_SECONDS: Final = 0.05
_MAGIC: Final = b"AQDA-LOCK/1"
_FORMAT: Final = 1
_FIELDS: Final = frozenset({"format", "pid", "process_start", "host_id", "app_version", "opened_at"})
_HOST_ID: Final = re.compile(r"[0-9a-f]{32}")
_HOST_ID_PREFIX: Final = "aspicioqda-lock-host:"
_DIGEST: Final = re.compile(rb"[0-9a-f]{64}")
_CONTENDED: Final = frozenset({errno.EACCES, errno.EDEADLK, getattr(errno, "EDEADLOCK", errno.EDEADLK)})
_MAX_HOST: Final = 63
_MAX_VERSION: Final = 32


# --- the record -----------------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class LockMetadata:
    """The diagnostic record of one lock holder. Holds no path, user name or research content."""

    format: int
    pid: int
    process_start: int
    host_id: str
    app_version: str
    opened_at: str

    def encode(self) -> bytes:
        """The fixed-size 512-byte record."""
        body = json.dumps(
            {
                "format": self.format,
                "pid": self.pid,
                "process_start": self.process_start,
                "host_id": self.host_id,
                "app_version": self.app_version,
                "opened_at": self.opened_at,
            },
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        ).encode("ascii")
        record = _MAGIC + b"\n" + body + b"\n" + sha256_bytes(body).encode("ascii") + b"\n"
        if len(record) > RECORD_SIZE - 1:
            raise InternalError(ErrorCode.INTERNAL, detail={"reason": "lock_record_too_long"})
        return record + b" " * (RECORD_SIZE - 1 - len(record)) + b"\n"

    @classmethod
    def decode(cls, data: bytes) -> LockMetadata | None:
        """The record in ``data``, or ``None`` if it is not exactly one valid, intact record."""
        if len(data) != RECORD_SIZE or data[-1:] != b"\n":
            return None
        parts = data[:-1].split(b"\n")
        if len(parts) != 4:
            return None
        magic, body, digest, padding = parts
        if magic != _MAGIC or padding.strip(b" ") or _DIGEST.fullmatch(digest) is None:
            return None
        if sha256_bytes(body) != digest.decode("ascii"):
            return None
        try:
            fields = json.loads(body.decode("ascii"))
        except ValueError:  # includes UnicodeDecodeError and JSONDecodeError
            return None
        if type(fields) is not dict or set(fields) != _FIELDS:
            return None
        metadata = _metadata_from_fields(fields)
        if metadata is None or metadata.encode() != data:
            return None
        return metadata


def _metadata_from_fields(fields: dict[str, object]) -> LockMetadata | None:
    fmt, pid, start = fields["format"], fields["pid"], fields["process_start"]
    host, version, opened = fields["host_id"], fields["app_version"], fields["opened_at"]
    if type(fmt) is not int or fmt != _FORMAT:
        return None
    if type(pid) is not int or pid <= 0 or type(start) is not int or start < 0:
        return None
    if not isinstance(host, str) or not isinstance(version, str) or not isinstance(opened, str):
        return None
    if _HOST_ID.fullmatch(host) is None or not _valid_label(version, _MAX_VERSION):
        return None
    try:
        parse_timestamp(opened)
    except ValidationError:
        return None
    return LockMetadata(fmt, pid, start, host, version, opened)


def _valid_label(value: str, limit: int) -> bool:
    return 1 <= len(value) <= limit and value.isprintable() and value.strip() == value


def _same_host(a: str, b: str) -> bool:
    return a == b


def host_id_for(computer_name: str) -> str:
    """The ``host_id`` fingerprint recorded for a computer name (case-insensitive)."""
    return sha256_text(_HOST_ID_PREFIX + computer_name.casefold())[:32]


# --- platform -------------------------------------------------------------------------------------------------------


def _require_windows() -> None:
    if sys.platform != "win32":
        raise StorageError(ErrorCode.LOCK_UNAVAILABLE, detail={"reason": "platform"})


def _computer_name() -> str:
    """The NetBIOS computer name (``GetComputerNameExW``); never from the network stack."""
    _require_windows()
    if sys.platform == "win32":
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        get_name = kernel32.GetComputerNameExW
        get_name.argtypes = (ctypes.c_int, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD))
        get_name.restype = wintypes.BOOL
        size = wintypes.DWORD(_MAX_HOST + 1)
        buffer = ctypes.create_unicode_buffer(size.value)
        if not get_name(0, buffer, ctypes.byref(size)):  # 0 = ComputerNameNetBIOS
            raise StorageError(ErrorCode.LOCK_UNAVAILABLE, detail={"reason": "host_name"})
        name = buffer.value
        if not _valid_label(name, _MAX_HOST):
            raise StorageError(ErrorCode.LOCK_UNAVAILABLE, detail={"reason": "host_name"})
        return name
    raise AssertionError("unreachable")  # pragma: no cover


def _process_start() -> int:
    """This process's creation time as a Windows FILETIME integer (100 ns units since 1601), for diagnostics."""
    _require_windows()
    if sys.platform == "win32":
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        get_times = kernel32.GetProcessTimes
        filetime_p = ctypes.POINTER(wintypes.FILETIME)
        get_times.argtypes = (wintypes.HANDLE, filetime_p, filetime_p, filetime_p, filetime_p)
        get_times.restype = wintypes.BOOL
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        times = [wintypes.FILETIME() for _ in range(4)]
        if not get_times(kernel32.GetCurrentProcess(), *(ctypes.byref(t) for t in times)):
            return 0
        created = times[0]
        return (int(created.dwHighDateTime) << 32) | int(created.dwLowDateTime)
    raise AssertionError("unreachable")  # pragma: no cover


def _try_lock_byte(fd: int) -> bool:
    if sys.platform == "win32":
        os.lseek(fd, LOCK_OFFSET, os.SEEK_SET)
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            if exc.errno in _CONTENDED:
                return False
            raise StorageError(ErrorCode.LOCK_UNAVAILABLE, detail={"reason": "io"}) from None
        return True
    raise AssertionError("unreachable")  # pragma: no cover


def _unlock_byte(fd: int) -> None:
    if sys.platform == "win32":
        os.lseek(fd, LOCK_OFFSET, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        return
    raise AssertionError("unreachable")  # pragma: no cover


# --- same-process registry ------------------------------------------------------------------------------------------

_REGISTRY_GUARD: Final = threading.Lock()
_HELD: Final[set[FileIdentity]] = set()


def _claim(identity: FileIdentity) -> None:
    with _REGISTRY_GUARD:
        if identity in _HELD:
            raise StorageError(ErrorCode.PROJECT_LOCKED, detail={"reason": "this_process"})
        _HELD.add(identity)


def _unclaim(identity: FileIdentity) -> None:
    with _REGISTRY_GUARD:
        _HELD.discard(identity)


def held_in_this_process() -> int:
    """How many project locks this process holds (for tests and diagnostics)."""
    with _REGISTRY_GUARD:
        return len(_HELD)


# --- paths and file objects -----------------------------------------------------------------------------------------


def lock_path_for(project_path: Path) -> Path:
    """``<canonical project path>.lock`` (the project file need not exist yet; its folder must)."""
    return companion_path(canonical_project_path(project_path), LOCK_SUFFIX)


def _unavailable(reason: str) -> StorageError:
    return StorageError(ErrorCode.LOCK_UNAVAILABLE, detail={"reason": reason})


def _lstat(path: Path) -> os.stat_result | None:
    try:
        return os.lstat(path)
    except FileNotFoundError:
        return None
    except PermissionError:
        raise _unavailable("access_denied") from None
    except OSError:
        raise _unavailable("io") from None


def _check_lock_object(info: os.stat_result) -> None:
    """The lock path must be one plain file: no directory, link, junction or other reparse point, one link only."""
    if is_reparse_point(info):
        raise _unavailable("reparse_point")
    if not stat.S_ISREG(info.st_mode):
        raise _unavailable("not_a_file")
    if info.st_nlink != 1:
        raise _unavailable("hard_linked")


def _publish_initial(lock_path: Path, record: bytes) -> bool:
    """Create the lock file complete, or find that someone else did. True if this call published it."""
    temporary = companion_path(lock_path, f".{uuid.uuid4().hex[:16]}.new")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOINHERIT", 0)
    try:
        fd = os.open(temporary, flags, 0o600)
    except FileNotFoundError:
        raise _unavailable("parent_missing") from None
    except PermissionError:
        raise _unavailable("access_denied") from None
    except OSError:
        raise _unavailable("io") from None
    try:
        try:
            _write_all(fd, record)
            os.fsync(fd)
        finally:
            os.close(fd)
        rename_no_replace(temporary, lock_path)
    except StorageError as exc:
        remove_own_files((temporary,))
        if exc.code is ErrorCode.ALREADY_EXISTS:
            return False  # another opener published it first: use theirs
        if exc.code is ErrorCode.ACCESS_DENIED:
            raise _unavailable("access_denied") from None
        raise _unavailable("io") from None
    except OSError:
        remove_own_files((temporary,))
        raise _unavailable("io") from None
    except BaseException:
        remove_own_files((temporary,))
        raise
    return True


def _open_lock_file(lock_path: Path) -> tuple[int, FileIdentity]:
    """Open the existing lock file read-write after checking it is one plain file; return the fd and its identity."""
    before = _lstat(lock_path)
    if before is None:
        raise _unavailable("lock_file_vanished")
    _check_lock_object(before)
    flags = os.O_RDWR | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOINHERIT", 0)
    try:
        fd = os.open(lock_path, flags)
    except FileNotFoundError:
        raise _unavailable("lock_file_vanished") from None
    except PermissionError:
        raise _unavailable("access_denied") from None
    except OSError:
        raise _unavailable("io") from None
    try:
        opened = os.fstat(fd)
        if not stat.S_ISREG(opened.st_mode):
            raise _unavailable("not_a_file")
        if identity_of(opened) != identity_of(before):
            raise _unavailable("identity_changed")
        if opened.st_nlink != 1:
            raise _unavailable("hard_linked")
    except BaseException:
        os.close(fd)
        raise
    return fd, identity_of(opened)


def _read_capped(fd: int) -> bytes:
    """Up to ``READ_CAP + 1`` bytes from the start of the file (one more than the cap reveals an oversized file)."""
    os.lseek(fd, 0, os.SEEK_SET)
    chunks: list[bytes] = []
    remaining = READ_CAP + 1
    while remaining > 0:
        chunk = os.read(fd, remaining)
        if not chunk:
            break
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def _write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        written = os.write(fd, view)
        if written <= 0:
            raise _unavailable("io")
        view = view[written:]


def _write_record(fd: int, record: bytes) -> None:
    """Overwrite the record in place (never truncating first) and flush it to the device."""
    os.lseek(fd, 0, os.SEEK_SET)
    _write_all(fd, record)
    os.fsync(fd)


def _holder_detail(fd: int, host: str) -> dict[str, DetailValue]:
    """Content-free facts about a live holder, from its record if it can be read intact."""
    detail: dict[str, DetailValue] = {"reason": "other_process"}
    try:
        holder = LockMetadata.decode(_read_capped(fd))
    except OSError:
        holder = None
    detail["holder_known"] = holder is not None
    if holder is not None:
        same = _same_host(holder.host_id, host)
        detail["holder_same_host"] = same
        detail["holder_opened_at"] = holder.opened_at
        if same:
            detail["holder_pid"] = holder.pid
    return detail


# --- the lock -------------------------------------------------------------------------------------------------------

_LOCK_KEY: Final = object()


class AttachedStore(Protocol):
    """What a lock needs from a store bound to it (``storage.connection.ProjectStore``)."""

    @property
    def is_usable(self) -> bool: ...

    def close(self) -> None: ...


class ProjectLock:
    """An acquired project lock. Hold it for the whole project session; release it after closing the project.

    Created only by ``acquire_project_lock``. Bound to the thread that acquired it. ``release()`` is idempotent and
    leaves the lock file and its record in place.
    """

    __slots__ = (
        "_fd",
        "_held",
        "_identity",
        "_lock_path",
        "_metadata",
        "_previous",
        "_project_path",
        "_stores",
        "_thread",
    )

    def __init__(
        self,
        fd: int,
        identity: FileIdentity,
        lock_path: Path,
        project_path: Path,
        metadata: LockMetadata,
        previous: LockMetadata | None,
        *,
        _key: object,
    ) -> None:
        if _key is not _LOCK_KEY:
            raise InternalError(ErrorCode.INTERNAL, detail={"reason": "lock_constructed_directly"})
        self._fd = fd
        self._identity = identity
        self._lock_path = lock_path
        self._project_path = project_path
        self._stores: weakref.WeakSet[AttachedStore] = weakref.WeakSet()
        self._metadata = metadata
        self._previous = previous
        self._held = True
        self._thread = threading.get_ident()

    @property
    def held(self) -> bool:
        return self._held

    @property
    def metadata(self) -> LockMetadata:
        """The record this lock wrote."""
        return self._metadata

    @property
    def previous_holder(self) -> LockMetadata | None:
        """The stale record that was taken over, or ``None`` if there was none. The caller logs the takeover."""
        return self._previous

    @property
    def project_path(self) -> Path:
        """The canonical project path this lock protects. Never put it in errors or logs (PRIVACY_SECURITY §3)."""
        return self._project_path

    @property
    def lock_path(self) -> Path:
        """The lock file's path. Never put it in errors or logs (PRIVACY_SECURITY §3)."""
        return self._lock_path

    def still_bound(self) -> bool:
        """True while held and the lock path still names the very file object this lock holds."""
        if not self._held:
            return False
        try:
            current = os.lstat(self._lock_path)
            opened = os.fstat(self._fd)
        except OSError:
            return False
        if is_reparse_point(current) or not stat.S_ISREG(current.st_mode):
            return False
        return identity_of(current) == identity_of(opened) == self._identity

    def check_binding(self, project_path: Path) -> None:
        """Require this lock to be usable for the canonical ``project_path`` right now.

        ``InternalError``: ``WRONG_THREAD`` (another thread), ``LOCK_REQUIRED`` with ``released`` or
        ``wrong_project`` (a programming error of the caller). ``StorageError(LOCK_LOST)``: the lock path no longer
        names the file object this lock holds.
        """
        if threading.get_ident() != self._thread:
            raise InternalError(ErrorCode.WRONG_THREAD)
        if not self._held:
            raise InternalError(ErrorCode.LOCK_REQUIRED, detail={"reason": "released"})
        if not same_project_path(project_path, self._project_path):
            raise InternalError(ErrorCode.LOCK_REQUIRED, detail={"reason": "wrong_project"})
        if not self.still_bound():
            raise StorageError(ErrorCode.LOCK_LOST, detail={"reason": "lock_file_changed"})

    def attach(self, store: AttachedStore) -> None:
        """Bind an opened store to this lock (``storage.connection`` only). Release is refused while it is open."""
        if threading.get_ident() != self._thread:
            raise InternalError(ErrorCode.WRONG_THREAD)
        if not self._held:
            raise InternalError(ErrorCode.LOCK_REQUIRED, detail={"reason": "released"})
        self._stores.add(store)

    def detach(self, store: AttachedStore) -> None:
        """Unbind a closed store (``storage.connection`` only). Idempotent."""
        self._stores.discard(store)

    @property
    def open_stores(self) -> int:
        """How many stores bound to this lock still have an open connection."""
        return sum(1 for store in list(self._stores) if store.is_usable)

    def release(self) -> None:
        """Release the operating-system lock and close the file. Idempotent. The lock file is never deleted.

        Refused with ``InternalError(LOCK_IN_USE)`` while a store bound to this lock is open: close the store first.
        """
        if threading.get_ident() != self._thread:
            raise InternalError(ErrorCode.WRONG_THREAD)
        if not self._held:
            return
        if self.open_stores:
            raise InternalError(ErrorCode.LOCK_IN_USE)
        self._held = False
        try:
            with suppress(OSError):
                _unlock_byte(self._fd)
        finally:
            try:
                with suppress(OSError):
                    os.close(self._fd)  # closing the handle releases any lock it still holds
            finally:
                _unclaim(self._identity)

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, traceback: TracebackType | None
    ) -> None:
        """End the session: close every store still bound to this lock, then release the lock.

        If the block is already failing, a store that cannot be closed (a transaction still open) does not replace
        that error: the lock then stays held, with the store, until the store is closed and the lock released.
        """
        for store in list(self._stores):
            if store.is_usable:
                try:
                    store.close()
                except Exception:
                    if exc is None:
                        raise
        if exc is None:
            self.release()
        else:
            with suppress(InternalError):
                self.release()


def require_lock(lock: object, project_path: Path) -> ProjectLock:
    """``lock`` must be a held ``ProjectLock`` of this thread for the canonical ``project_path`` (``check_binding``).

    ``InternalError(LOCK_REQUIRED, reason=missing)`` if it is not a ``ProjectLock`` at all.
    """
    if type(lock) is not ProjectLock:
        raise InternalError(ErrorCode.LOCK_REQUIRED, detail={"reason": "missing"})
    lock.check_binding(project_path)
    return lock


def acquire_project_lock(project_path: Path, *, retry_seconds: float = DEFAULT_RETRY_SECONDS) -> ProjectLock:
    """Acquire the lock of the project at ``project_path`` (see the module docstring for every rule).

    Raises ``StorageError`` with ``PROJECT_LOCKED`` (live holder, here or in another process),
    ``LOCK_HELD_OTHER_HOST`` (a valid record from another computer) or ``LOCK_UNAVAILABLE`` (the lock file cannot be
    created, opened, locked or trusted). Path problems raise the existing ``UNSUPPORTED_LOCATION``.
    """
    _require_windows()
    if type(retry_seconds) not in (int, float) or not 0 <= retry_seconds <= _MAX_RETRY_SECONDS:
        raise ValueError("retry_seconds must be between 0 and 30")
    project = canonical_project_path(project_path)
    require_supported_location(project)
    lock_path = companion_path(project, LOCK_SUFFIX)
    host = host_id_for(_computer_name())
    metadata = LockMetadata(_FORMAT, os.getpid(), _process_start(), host, __version__, utc_now())
    record = metadata.encode()
    published = False
    if _lstat(lock_path) is None:
        published = _publish_initial(lock_path, record)
    fd, identity = _open_lock_file(lock_path)
    claimed = locked = False
    try:
        _claim(identity)
        claimed = True
        deadline = time.monotonic() + retry_seconds
        while not (locked := _try_lock_byte(fd)):
            if time.monotonic() >= deadline:
                raise StorageError(ErrorCode.PROJECT_LOCKED, detail=_holder_detail(fd, host))
            time.sleep(_POLL_SECONDS)
        after = _lstat(lock_path)
        if (
            after is None
            or is_reparse_point(after)
            or not stat.S_ISREG(after.st_mode)
            or identity_of(after) != identity
        ):
            raise _unavailable("identity_changed")
        previous = _take_over(fd, host, record, published=published)
        return ProjectLock(fd, identity, lock_path, project, metadata, previous, _key=_LOCK_KEY)
    except BaseException:
        try:
            if locked:
                with suppress(OSError):
                    _unlock_byte(fd)
        finally:
            try:
                with suppress(OSError):
                    os.close(fd)
            finally:
                if claimed:
                    _unclaim(identity)
        raise


def _take_over(fd: int, host: str, record: bytes, *, published: bool) -> LockMetadata | None:
    """Decide from the current record, while holding the byte lock, whether this call may write its own record."""
    try:
        data = _read_capped(fd)
    except OSError:
        raise _unavailable("io") from None
    if len(data) > READ_CAP:
        raise _unavailable("metadata_oversized")
    if published and data == record:
        return None  # the complete file this call published a moment ago
    existing = LockMetadata.decode(data)
    if existing is None:
        raise _unavailable("metadata_ambiguous")
    if not _same_host(existing.host_id, host):
        raise StorageError(ErrorCode.LOCK_HELD_OTHER_HOST)
    try:
        _write_record(fd, record)
    except OSError:
        raise _unavailable("io") from None
    return existing
