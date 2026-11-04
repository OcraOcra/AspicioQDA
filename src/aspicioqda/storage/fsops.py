"""Small file-system operations shared by the storage modules (Stage 4, Step 4.1a).

- ``rename_no_replace``: moves a finished file onto a target, failing if anything exists there (moved unchanged from
  ``storage.project_file``, where project creation uses it).
- ``remove_own_files``: best-effort removal of files the caller itself created; it never raises and never hides the
  caller's original error.
- ``FileIdentity`` / ``identity_of`` / ``is_reparse_point``: the volume and file index of a ``stat`` result and its
  reparse-point flag, used to prove that a path and an open handle refer to the same file object.

Nothing here decides policy. Errors are typed and content-free (no paths).
"""

import os
import stat
from collections.abc import Iterable
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from aspicioqda.domain.errors import ErrorCode, StorageError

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
