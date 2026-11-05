"""Publishing an export file without ever replacing anything (Stage 5.5; PRIVACY_SECURITY P4, ARCHITECTURE \u00a73).

``publish_export_file(target, data, project_path=...)`` writes ``data`` to a new file at ``target``:

1. The destination folder must exist and be a directory; the target must not exist (``ALREADY_EXISTS``); the folder
   must not be, or lie inside, the project's backup (``<project>.backups``) or recovery (``<project>.recovery``)
   folder, so an export never mixes with backups or forensic evidence (``INVALID_FILE_NAME``,
   ``reason=inside_project_folders``).
2. The bytes are written to ``.aqda-export-<random>.partial`` **in the destination folder** (created exclusively, so
   this operation owns it; its file identity is recorded), flushed and ``fsync``-ed.
3. That file is renamed onto the target **without replacement** (``fsops.rename_no_replace``): if anything appeared at
   the target meanwhile, the rename is refused and nothing is overwritten.

On any failure the partial file is removed, but only if it is still the very file this operation created (same
volume and file index); nothing else is ever deleted, and no completed-looking file is left behind: the target name
appears only through the final rename. The project file, its companions and its backups are never opened. Errors are
typed and content-free (codes and reason tokens; no paths, names or content).
"""

import errno
import os
import secrets
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from aspicioqda.domain.digests import sha256_bytes
from aspicioqda.domain.errors import ErrorCode, StorageError, ValidationError
from aspicioqda.storage.backup import backup_folder_for
from aspicioqda.storage.fsops import FileIdentity, identity_of, remove_own_files, rename_no_replace
from aspicioqda.storage.recovery import RECOVERY_SUFFIX

PARTIAL_PREFIX: Final = ".aqda-export-"
PARTIAL_SUFFIX: Final = ".partial"
_OPEN_FLAGS: Final = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOINHERIT", 0)


@dataclass(frozen=True, slots=True)
class PublishedFile:
    """What was published: size in bytes and SHA-256 of the exact bytes written (content-free)."""

    size: int
    sha256: str


def _write_error(exc: OSError, reason: str) -> StorageError:
    if isinstance(exc, PermissionError) or exc.errno in (errno.EACCES, errno.EPERM):
        return StorageError(ErrorCode.ACCESS_DENIED, detail={"reason": reason})
    if exc.errno == errno.ENOSPC:
        return StorageError(ErrorCode.DISK_FULL, detail={"reason": reason})
    if isinstance(exc, FileNotFoundError):
        return StorageError(ErrorCode.NOT_FOUND, detail={"reason": reason})
    return StorageError(ErrorCode.IO_FAILURE, detail={"reason": reason})


def _same_or_inside(path: Path, folder: Path) -> bool:
    here, there = os.path.normcase(os.fspath(path)), os.path.normcase(os.fspath(folder))
    return here == there or here.startswith(there.rstrip("\\/") + os.sep)


def _destination_folder(target: Path, project_path: Path) -> Path:
    if not target.is_absolute() or not target.name or target.name in (".", ".."):
        raise ValidationError(ErrorCode.INVALID_FILE_NAME, detail={"reason": "export_target"})
    try:
        folder = Path(os.path.realpath(target.parent, strict=True))
        info = os.stat(folder)
    except OSError as exc:
        raise _write_error(exc, "destination_folder") from None
    if not stat.S_ISDIR(info.st_mode):
        raise StorageError(ErrorCode.NOT_FOUND, detail={"reason": "destination_folder"})
    project = Path(os.path.realpath(project_path))
    protected = (
        Path(os.path.realpath(backup_folder_for(project))),
        Path(os.path.realpath(os.fspath(project) + RECOVERY_SUFFIX)),
    )
    if any(_same_or_inside(folder, p) for p in protected) or _same_or_inside(folder / target.name, project):
        raise ValidationError(ErrorCode.INVALID_FILE_NAME, detail={"reason": "inside_project_folders"})
    return folder


def _remove_if_ours(path: Path, identity: FileIdentity | None) -> None:
    """Remove the partial file only while it is still the file this operation created (never raises)."""
    if identity is None:
        return
    try:
        current = identity_of(os.lstat(path))
    except OSError:
        return
    if current == identity:
        remove_own_files((path,))


def publish_export_file(target: Path, data: bytes, *, project_path: Path) -> PublishedFile:
    """Write ``data`` as a new file at ``target`` (see the module docstring). Never replaces an existing file."""
    folder = _destination_folder(target, project_path)
    final = folder / target.name
    if os.path.lexists(final):
        raise StorageError(ErrorCode.ALREADY_EXISTS, detail={"reason": "export_target"})
    partial = folder / f"{PARTIAL_PREFIX}{secrets.token_hex(8)}{PARTIAL_SUFFIX}"
    identity: FileIdentity | None = None
    try:
        fd = os.open(partial, _OPEN_FLAGS, 0o600)
    except OSError as exc:
        raise _write_error(exc, "export_create") from None
    try:
        try:
            identity = identity_of(os.fstat(fd))
            view = memoryview(data)
            while view:
                written = os.write(fd, view)
                view = view[written:]
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError as exc:
        _remove_if_ours(partial, identity)
        raise _write_error(exc, "export_write") from None
    except BaseException:
        _remove_if_ours(partial, identity)
        raise
    try:
        rename_no_replace(partial, final)
    except BaseException:
        _remove_if_ours(partial, identity)
        raise
    return PublishedFile(len(data), sha256_bytes(data))
