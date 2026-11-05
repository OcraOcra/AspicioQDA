"""Small file-system operations shared by the storage modules (Stage 4, Step 4.1a).

- ``rename_no_replace``: moves a finished file onto a target, failing if anything exists there (moved unchanged from
  ``storage.project_file``, where project creation uses it).
- ``remove_own_files``: best-effort removal of files the caller itself created; it never raises and never hides the
  caller's original error.
- ``open_for_relocation`` / ``rename_open_file_no_replace``: hold a file against writers, renames and deletes and
  move that very handle without replacing anything (Stage 4.4a-R2 inert-journal resolution only).
- ``FileIdentity`` / ``identity_of`` / ``is_reparse_point``: the volume and file index of a ``stat`` result and its
  reparse-point flag, used to prove that a path and an open handle refer to the same file object.

Nothing here decides policy. Errors are typed and content-free (no paths).
"""

import errno
import os
import stat
import struct
import sys
from collections.abc import Iterable, Iterator
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from aspicioqda.domain.digests import sha256_chunks
from aspicioqda.domain.errors import ErrorCode, StorageError

if sys.platform == "win32":
    import ctypes
    import msvcrt
    from ctypes import wintypes

_REPARSE_POINT: Final = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


@dataclass(frozen=True, slots=True)
class FileIdentity:
    """The file object behind a path or handle: volume serial number and file index (``st_dev``, ``st_ino``)."""

    device: int
    inode: int


def identity_of(info: os.stat_result) -> FileIdentity:
    return FileIdentity(info.st_dev, info.st_ino)


def is_reparse_point(info: os.stat_result) -> bool:
    """True for symbolic links, junctions and other reparse points (from an ``lstat`` result)."""
    if stat.S_ISLNK(info.st_mode):
        return True
    return bool((getattr(info, "st_file_attributes", 0) or 0) & _REPARSE_POINT)


def rename_no_replace(source: Path, target: Path) -> None:
    """Move the finished file onto the target, failing if anything exists there (never replaces)."""
    try:
        if os.name == "nt":
            os.rename(source, target)  # Windows refuses to rename onto an existing file
        else:  # pragma: no cover - POSIX rename replaces; link + unlink refuses an existing target
            os.link(source, target)
            os.remove(source)
    except FileExistsError:
        raise StorageError(ErrorCode.ALREADY_EXISTS) from None
    except PermissionError:
        raise StorageError(ErrorCode.ACCESS_DENIED) from None
    except OSError:
        raise StorageError(ErrorCode.IO_FAILURE, detail={"reason": "rename_failed"}) from None


def remove_own_files(paths: Iterable[Path]) -> None:
    """Remove exactly the given paths, which the caller created. Missing or undeletable files are left alone.

    Cleanup never raises, so it never hides the caller's original error.
    """
    for path in paths:
        with suppress(OSError):
            os.remove(path)


_CHUNK: Final = 1024 * 1024
_ERROR_FILE_NOT_FOUND: Final = 2
_ERROR_PATH_NOT_FOUND: Final = 3
_ERROR_ACCESS_DENIED: Final = 5
_ERROR_SHARING_VIOLATION: Final = 32
_ERROR_FILE_EXISTS: Final = 80
_ERROR_ALREADY_EXISTS: Final = 183
_GENERIC_READ: Final = 0x8000_0000
_DELETE: Final = 0x0001_0000
_FILE_RENAME_INFO: Final = 3
_RENAME_HEADER: Final = 20


def open_held_reader(path: Path) -> int:
    """Open an existing file read-only and *hold* it: while the descriptor is open, no other handle may write,
    rename or delete the file (Windows share mode ``FILE_SHARE_READ`` only).

    Reparse points are opened as themselves, never followed (``FILE_FLAG_OPEN_REPARSE_POINT``), so a link cannot
    stand in for the file. Raises ``FileNotFoundError``, ``PermissionError`` (access denied, or another handle
    already has write, rename or delete access: ``errno`` is ``EBUSY`` then) or ``OSError``. Close with ``os.close``.
    """
    return _open_shared_read(path, _GENERIC_READ)


def open_for_relocation(path: Path) -> int:
    """Like ``open_held_reader``, with delete access as well, so ``rename_open_file_no_replace`` can move the file.

    While the descriptor is open no other handle may write, rename or delete the file; and the open itself fails
    (``PermissionError``, ``EBUSY``) if any other handle already holds the file without sharing delete access.
    """
    return _open_shared_read(path, _GENERIC_READ | _DELETE)


def _open_shared_read(path: Path, access: int) -> int:
    if sys.platform == "win32":
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        create = kernel32.CreateFileW
        create.argtypes = (
            wintypes.LPCWSTR,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.LPVOID,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.HANDLE,
        )
        create.restype = wintypes.HANDLE
        share_read, open_existing, open_reparse_point = 0x1, 3, 0x0020_0000
        handle = create(os.fspath(path), access, share_read, None, open_existing, open_reparse_point, None)
        if handle is None or handle == wintypes.HANDLE(-1).value:
            error = ctypes.get_last_error()
            if error in (_ERROR_FILE_NOT_FOUND, _ERROR_PATH_NOT_FOUND):
                raise FileNotFoundError(errno.ENOENT, "not found")
            if error == _ERROR_SHARING_VIOLATION:
                raise PermissionError(errno.EBUSY, "in use")
            if error == _ERROR_ACCESS_DENIED:
                raise PermissionError(errno.EACCES, "access denied")
            raise OSError(errno.EIO, "open failed")
        try:
            return msvcrt.open_osfhandle(handle, os.O_RDONLY)
        except BaseException:
            kernel32.CloseHandle(wintypes.HANDLE(handle))
            raise
    raise OSError(errno.ENOSYS, "held readers need Windows share modes")  # pragma: no cover


def rename_open_file_no_replace(fd: int, target: Path) -> None:
    """Move the file open as ``fd`` (from ``open_for_relocation``) to ``target`` through that same handle.

    ``SetFileInformationByHandle(FileRenameInfo)`` with ``ReplaceIfExists`` false: the very file that was opened and
    checked is moved, nothing at ``target`` is replaced (``FileExistsError``), and its identity and bytes are
    unchanged. ``target`` must be an absolute path on the same volume. Raises ``OSError`` on any failure.
    """
    if sys.platform == "win32":
        name = os.fspath(target).encode("utf-16-le")
        info = ctypes.create_string_buffer(_RENAME_HEADER + len(name) + 2)
        # FILE_RENAME_INFO on x64: ReplaceIfExists/Flags (4) + padding (4), RootDirectory (8), FileNameLength (4).
        struct.pack_into("<IIQI", info, 0, 0, 0, 0, len(name))
        ctypes.memmove(ctypes.addressof(info) + _RENAME_HEADER, name, len(name))
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        set_info = kernel32.SetFileInformationByHandle
        set_info.argtypes = (wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD)
        set_info.restype = wintypes.BOOL
        if not set_info(msvcrt.get_osfhandle(fd), _FILE_RENAME_INFO, info, len(info)):
            error = ctypes.get_last_error()
            if error in (_ERROR_ALREADY_EXISTS, _ERROR_FILE_EXISTS):
                raise FileExistsError(errno.EEXIST, "target exists")
            if error in (_ERROR_ACCESS_DENIED, _ERROR_SHARING_VIOLATION):
                raise PermissionError(errno.EACCES, "rename refused")
            raise OSError(errno.EIO, "rename failed")
        return
    raise OSError(errno.ENOSYS, "handle renames are Windows-specific")  # pragma: no cover


def sha256_of_descriptor(fd: int) -> tuple[int, str]:
    """Size and SHA-256 of everything readable from ``fd``, read from the start in chunks."""
    os.lseek(fd, 0, os.SEEK_SET)
    total = 0

    def chunks() -> Iterator[bytes]:
        nonlocal total
        while chunk := os.read(fd, _CHUNK):
            total += len(chunk)
            yield chunk

    digest = sha256_chunks(chunks())
    return total, digest


# --- SQLite's Windows lock bytes (Stage 4.3 recovery) ---------------------------------------------------------------

#: SQLite's lock bytes on Windows (``os_win.c``): PENDING_BYTE at 1 GiB, then RESERVED_BYTE, then the 510-byte SHARED
#: range. Every SQLite lock on a database file falls inside these 512 bytes. Pinned against the shipped SQLite by tests.
SQLITE_PENDING_BYTE: Final = 0x4000_0000
SQLITE_RESERVED_BYTE: Final = SQLITE_PENDING_BYTE + 1
SQLITE_SHARED_FIRST: Final = SQLITE_PENDING_BYTE + 2
SQLITE_SHARED_SIZE: Final = 510
SQLITE_LOCK_REGION: Final = 2 + SQLITE_SHARED_SIZE


def try_hold_sqlite_lock_bytes(fd: int) -> bool:
    """Lock SQLite's whole lock region (PENDING, RESERVED and SHARED bytes) on ``fd``, without waiting.

    Succeeds only if no SQLite connection holds any lock on the file; while held, no SQLite connection can read,
    write or roll back a journal (it gets ``SQLITE_BUSY``). Returns False if the region is in use. Close every SQLite
    connection of this process to the file first: the lock belongs to this handle, not to SQLite.
    """
    if sys.platform == "win32":
        os.lseek(fd, SQLITE_PENDING_BYTE, os.SEEK_SET)
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, SQLITE_LOCK_REGION)
        except OSError as exc:
            if exc.errno in (errno.EACCES, errno.EDEADLK, getattr(errno, "EDEADLOCK", errno.EDEADLK)):
                return False
            raise
        return True
    raise OSError(errno.ENOSYS, "SQLite lock bytes are Windows-specific")  # pragma: no cover


def release_sqlite_lock_bytes(fd: int) -> None:
    """Release the region locked by ``try_hold_sqlite_lock_bytes`` (closing ``fd`` releases it as well)."""
    if sys.platform == "win32":
        os.lseek(fd, SQLITE_PENDING_BYTE, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, SQLITE_LOCK_REGION)
        return
    raise OSError(errno.ENOSYS, "SQLite lock bytes are Windows-specific")  # pragma: no cover
