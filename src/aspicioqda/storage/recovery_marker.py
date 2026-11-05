"""The recovery-pending marker (ADR-004 A5b recovery-quarantine amendment). Stage 4.3b.

``<project>.recovery-pending`` is a separate, persistent safety record that a crash recovery publishes before SQLite
may roll a journal back. It is **not** a backup and not part of the forensic preservation.

- **Blocking is by presence.** Any object at the marker's exact path -- a valid marker, an empty, malformed, foreign
  or inaccessible file, a folder or a reparse point -- makes ``refuse_if_pending`` refuse with
  ``StorageError(RECOVERY_REQUIRED, reason=recovery_pending)``. Only "no such file" lets the caller continue; any other
  error while looking blocks as well. The marker's content can never allow an open.
- **Publication** (``publish_marker``): the bytes go to an exclusively created temporary file
  (``<project>.recovery-pending.partial-<random>``), are flushed, and the file is moved onto the marker's name without
  replacing anything. If anything fails, only that temporary file (still the same file object) is removed and the
  error is raised; an existing object is never overwritten or removed. The directory entry itself is not flushed
  separately: power-loss durability is not claimed beyond the storage stack's flush requests.
- **Content**: a format version, the kind (``recovery_pending`` for a hot-journal rollback,
  ``inert_resolution_pending`` for an inert-journal resolution), a creation time and the generated name of the
  preservation folder. No research data,
  project or author name, path or account name. The content never authorizes a recovery or a finalization by itself.
- **Removal** (``remove_marker``) only of the exact expected file (identity, size, modification time and SHA-256),
  and only when the recovery procedure asks for it (ADR-004 *Removal*). Nothing else here removes a marker.

Errors are typed and content-free (no paths).
"""

import json
import os
import stat
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from aspicioqda.domain.errors import ErrorCode, StorageError
from aspicioqda.storage.fsops import (
    FileIdentity,
    identity_of,
    is_reparse_point,
    rename_no_replace,
    sha256_of_descriptor,
)
from aspicioqda.storage.header import companion_path

MARKER_SUFFIX: Final = ".recovery-pending"
MARKER_FORMAT: Final = 1
#: A pending hot-journal rollback (Stage 4.3b).
MARKER_KIND: Final = "recovery_pending"
#: A pending inert-journal resolution (Stage 4.4a-R2): never mistaken for a pending rollback.
INERT_MARKER_KIND: Final = "inert_resolution_pending"
MARKER_KINDS: Final = frozenset({MARKER_KIND, INERT_MARKER_KIND})
_PARTIAL: Final = ".partial-"
_MAX_MARKER_BYTES: Final = 4096
_KEYS: Final = frozenset({"format", "kind", "created_at", "preservation"})
_HEX: Final = frozenset("0123456789abcdef")


@dataclass(frozen=True, slots=True)
class MarkerState:
    """An existing marker as found: identity, size, time and digest, and whether its content is recognized.

    ``preservation`` and ``created_at`` are set only for a recognized marker. ``identity`` and ``sha256`` are ``None``
    when the object is not one plain, readable file.
    """

    recognized: bool
    preservation: str | None
    created_at: str | None
    identity: FileIdentity | None
    size: int
    mtime_ns: int
    sha256: str | None
    #: ``recovery_pending`` or ``inert_resolution_pending`` for a recognized marker, else ``None``.
    kind: str | None = None


def marker_path(project: Path) -> Path:
    """The marker's path beside the canonical project path."""
    return companion_path(project, MARKER_SUFFIX)


def marker_blocks(project: Path) -> bool:
    """True if any object exists at the marker's path, or if that cannot be ruled out."""
    try:
        os.lstat(marker_path(project))
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return True


def refuse_if_pending(project: Path) -> None:
    """Refuse an ordinary opening or creation while a recovery is pending (checked before SQLite touches anything)."""
    if marker_blocks(project):
        raise StorageError(ErrorCode.RECOVERY_REQUIRED, detail={"reason": "recovery_pending"})


def is_preservation_name(name: object) -> bool:
    """A generated preservation folder name: ``YYYYMMDDTHHMMSSmmmZ-<8 hex>`` (no content)."""
    if not isinstance(name, str) or len(name) != 28:
        return False
    stamp, dash, suffix = name[:19], name[19], name[20:]
    return (
        dash == "-"
        and stamp[8] == "T"
        and stamp[18] == "Z"
        and (stamp[:8] + stamp[9:18]).isascii()
        and (stamp[:8] + stamp[9:18]).isdigit()
        and set(suffix) <= _HEX
    )


def encode_marker(preservation: str, created_at: str, kind: str = MARKER_KIND) -> bytes:
    content = {"format": MARKER_FORMAT, "kind": kind, "created_at": created_at, "preservation": preservation}
    return json.dumps(content, sort_keys=True, indent=1, ensure_ascii=True).encode("ascii") + b"\n"


def _decode(data: bytes) -> tuple[str, str, str] | None:
    if len(data) > _MAX_MARKER_BYTES:
        return None
    try:
        content = json.loads(data.decode("ascii"))
    except UnicodeDecodeError, ValueError:
        return None
    if (
        type(content) is not dict
        or set(content) != _KEYS
        or content["format"] != MARKER_FORMAT
        or type(content["format"]) is not int
        or content["kind"] not in MARKER_KINDS
        or type(content["created_at"]) is not str
        or not 0 < len(content["created_at"]) <= 40
        or not is_preservation_name(content["preservation"])
    ):
        return None
    return content["preservation"], content["created_at"], content["kind"]


def inspect_marker(project: Path) -> MarkerState | None:
    """Read the marker without changing it. ``None`` only if nothing exists at its path."""
    path = marker_path(project)
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return None
    except OSError:
        return MarkerState(False, None, None, None, 0, 0, None)
    if is_reparse_point(info) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        return MarkerState(False, None, None, identity_of(info), info.st_size, info.st_mtime_ns, None)
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOINHERIT", 0))
    except OSError:
        return MarkerState(False, None, None, identity_of(info), info.st_size, info.st_mtime_ns, None)
    try:
        opened = os.fstat(fd)
        size, digest = sha256_of_descriptor(fd)
        data = b""
        if size <= _MAX_MARKER_BYTES:
            os.lseek(fd, 0, os.SEEK_SET)
            data = os.read(fd, _MAX_MARKER_BYTES + 1)
    except OSError:
        return MarkerState(False, None, None, identity_of(info), info.st_size, info.st_mtime_ns, None)
    finally:
        os.close(fd)
    if identity_of(opened) != identity_of(info):
        return MarkerState(False, None, None, identity_of(info), info.st_size, info.st_mtime_ns, None)
    decoded = _decode(data) if size <= _MAX_MARKER_BYTES else None
    preservation, created_at, kind = decoded if decoded is not None else (None, None, None)
    return MarkerState(
        decoded is not None, preservation, created_at, identity_of(opened), size, opened.st_mtime_ns, digest, kind
    )


def publish_marker(project: Path, preservation: str, created_at: str, kind: str = MARKER_KIND) -> MarkerState:
    """Publish a new marker (see the module docstring). Never replaces anything; returns the published state.

    Raises ``StorageError`` (``ALREADY_EXISTS``, ``ACCESS_DENIED``, ``IO_FAILURE``): the marker was not published by
    this call (an object that already existed at its path is left alone and still blocks).
    """
    if not is_preservation_name(preservation) or kind not in MARKER_KINDS:
        raise StorageError(ErrorCode.IO_FAILURE, detail={"reason": "marker_content"})
    final = marker_path(project)
    temporary = companion_path(project, f"{MARKER_SUFFIX}{_PARTIAL}{uuid.uuid4().hex[:16]}")
    data = encode_marker(preservation, created_at, kind)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOINHERIT", 0)
    try:
        fd = os.open(temporary, flags, 0o600)
    except FileExistsError:
        raise StorageError(ErrorCode.ALREADY_EXISTS, detail={"reason": "marker_temporary"}) from None
    except PermissionError:
        raise StorageError(ErrorCode.ACCESS_DENIED, detail={"reason": "marker_temporary"}) from None
    except OSError:
        raise StorageError(ErrorCode.IO_FAILURE, detail={"reason": "marker_temporary"}) from None
    identity: FileIdentity | None = None
    published = False
    try:
        try:
            identity = identity_of(os.fstat(fd))
            view = memoryview(data)
            while view:
                view = view[os.write(fd, view) :]
            os.fsync(fd)
        except OSError:
            raise StorageError(ErrorCode.IO_FAILURE, detail={"reason": "marker_write"}) from None
        finally:
            os.close(fd)
        rename_no_replace(temporary, final)
        published = True
    finally:
        if not published and identity is not None:
            _remove_exact(temporary, identity)
    state = inspect_marker(project)
    if state is None or not state.recognized or state.identity != identity or state.kind != kind:
        raise StorageError(ErrorCode.IO_FAILURE, detail={"reason": "marker_not_as_published"})
    return state


def _remove_exact(path: Path, identity: FileIdentity) -> bool:
    try:
        info = os.lstat(path)
        if is_reparse_point(info) or not stat.S_ISREG(info.st_mode) or identity_of(info) != identity:
            return False
        os.remove(path)
    except OSError:
        return False
    return True


def remove_marker(project: Path, expected: MarkerState) -> bool:
    """Remove the marker only if it is still exactly ``expected`` (a recognized, plain file). True if removed.

    Never raises; on any doubt the marker stays and keeps blocking.
    """
    if not expected.recognized or expected.identity is None or expected.sha256 is None:
        return False
    current = inspect_marker(project)
    if current != expected:
        return False
    return _remove_exact(marker_path(project), expected.identity)
