"""Project paths and storage locations (ADR-004 A5b). Stage 4, Steps 4.1a and 4.1b.

Every project operation starts here, before any lock or file is touched:

1. ``validate_local_path``: an absolute path on a local drive letter; UNC, device, extended-length and relative paths
   are refused (moved unchanged from ``storage.connection``, which re-exports it).
2. ``validate_project_file_name``: a name Windows can create faithfully (moved unchanged from
   ``storage.project_file``; the length limit is now a parameter).
3. ``canonical_project_path``: the single path under which a project is locked and opened. The parent folder is
   resolved with ``os.path.realpath`` (junctions, symbolic links, ``subst`` drives, 8.3 short names and letter case are
   resolved by Windows itself), and an existing project file is replaced by its real name. Every spelling of the same
   folder therefore yields the same lock file. Refused here, because no single path could protect them:
   - a parent that resolves to a network path (for example a mapped network drive) -> ``UNSUPPORTED_LOCATION``;
   - a project file that is a reparse point (symbolic link, junction, cloud placeholder) -> ``UNSUPPORTED_LOCATION``;
   - a project file with more than one hard link (each name would get its own lock file) -> ``UNSUPPORTED_LOCATION``.
4. ``require_supported_location``: refuses a location with a confirmed unsupported indicator or an indeterminate
   classification (``classify_location``).

**Limits (stated, not hidden).** ``classify_location`` is heuristic. It sees the drive type Windows reports
(``GetDriveTypeW``), Cloud Files attributes and reparse tags on the path and its existing ancestors, and the OneDrive
folders named in the environment. It does **not** see every sync tool (for example a client that copies files without
the Cloud Files API, or a sync folder outside the environment variables), USB disks that report themselves as fixed,
or network storage presented as a local disk. ``no_indicator_found`` is therefore never a statement that a location
is safe or supported. Hard links created *after* a project was opened are not detected until the next opening.

Errors are content-free: no paths or names.
"""

import os
import re
import stat
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Literal

from aspicioqda.domain.errors import ErrorCode, StorageError, ValidationError
from aspicioqda.storage.fsops import is_reparse_point

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

# --- paths and names (moved unchanged) ------------------------------------------------------------------------------

_DRIVE: Final = re.compile(r"[A-Za-z]:")


def validate_local_path(path: Path) -> Path:
    """Accept only an absolute path on a local drive letter (Windows) or an absolute POSIX path.

    UNC paths (``\\\\server\\share``), device and extended-length paths (``\\\\.\\``, ``\\\\?\\``) and relative
    paths are refused with ``StorageError(UNSUPPORTED_LOCATION)``: network shares are unsupported (ADR-004 A5b).
    A mapped network drive letter cannot be recognized from the path alone; ``canonical_project_path`` and
    ``classify_location`` check it.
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


#: Longest project file name accepted when creating a project (room for the ``.creating-`` suffix).
MAX_NEW_NAME_UTF16: Final = 200
#: Longest project file name accepted when locking an existing project (room for the ``.lock`` suffix within the
#: 255-unit Windows component limit).
MAX_LOCKED_NAME_UTF16: Final = 250
_FORBIDDEN_CHARS: Final = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED_STEMS: Final = frozenset(
    {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"}
    | {
        f"{prefix}{digit}"
        for prefix in ("COM", "LPT")
        for digit in "123456789\N{SUPERSCRIPT ONE}\N{SUPERSCRIPT TWO}\N{SUPERSCRIPT THREE}"
    }
)


def validate_project_file_name(name: str, *, max_utf16: int = MAX_NEW_NAME_UTF16) -> None:
    """Refuse a file name Windows cannot create faithfully (``ValidationError(INVALID_FILE_NAME)``).

    Refused: empty names, ``.`` and ``..``, the characters ``<>:"/\\|?*`` and control characters, a trailing dot or
    space (Windows would strip it), reserved device names with or without an extension (``CON``, ``nul.txt``,
    ``COM1``...), and names longer than ``max_utf16`` UTF-16 code units (200 by default). The name is otherwise used
    exactly as given.
    """
    if not name or name in {".", ".."}:
        raise ValidationError(ErrorCode.INVALID_FILE_NAME, detail={"reason": "empty"})
    if _FORBIDDEN_CHARS.search(name):
        raise ValidationError(ErrorCode.INVALID_FILE_NAME, detail={"reason": "forbidden_character"})
    if name[-1] in ". ":
        raise ValidationError(ErrorCode.INVALID_FILE_NAME, detail={"reason": "trailing_dot_or_space"})
    if name.split(".", 1)[0].rstrip(" ").upper() in _RESERVED_STEMS:
        raise ValidationError(ErrorCode.INVALID_FILE_NAME, detail={"reason": "reserved_name"})
    if any(0xD800 <= ord(char) <= 0xDFFF for char in name):
        raise ValidationError(ErrorCode.INVALID_FILE_NAME, detail={"reason": "lone_surrogate"})
    if len(name.encode("utf-16-le")) // 2 > max_utf16:
        raise ValidationError(ErrorCode.INVALID_FILE_NAME, detail={"reason": "too_long"})


# --- canonical path -------------------------------------------------------------------------------------------------


def _unsupported(reason: str, **extra: str) -> StorageError:
    return StorageError(ErrorCode.UNSUPPORTED_LOCATION, detail={"reason": reason, **extra})


def canonical_project_path(path: Path) -> Path:
    """The one path under which the project at ``path`` is locked and opened (see the module docstring).

    The project file need not exist (creation). The parent folder must exist: otherwise
    ``StorageError(NOT_FOUND, reason=parent_folder)``. An existing directory at the path is returned unchanged, so
    opening refuses it as ``NOT_A_FILE`` and creation as ``ALREADY_EXISTS``, as before.
    """
    local = validate_local_path(path)
    validate_project_file_name(local.name, max_utf16=MAX_LOCKED_NAME_UTF16)
    try:
        parent_info = os.stat(local.parent)
        real_parent = os.path.realpath(local.parent, strict=True)
    except FileNotFoundError:
        raise StorageError(ErrorCode.NOT_FOUND, detail={"reason": "parent_folder"}) from None
    except PermissionError:
        raise StorageError(ErrorCode.ACCESS_DENIED, detail={"reason": "parent_folder"}) from None
    except OSError:
        raise StorageError(ErrorCode.IO_FAILURE, detail={"reason": "parent_folder"}) from None
    if not stat.S_ISDIR(parent_info.st_mode):
        raise StorageError(ErrorCode.NOT_FOUND, detail={"reason": "parent_folder"})
    if real_parent.startswith(("\\\\", "//")):
        raise _unsupported("network_path")
    candidate = Path(real_parent) / local.name
    try:
        info = os.lstat(candidate)
    except FileNotFoundError:
        return validate_local_path(candidate)
    except PermissionError:
        raise StorageError(ErrorCode.ACCESS_DENIED) from None
    except OSError:
        raise StorageError(ErrorCode.IO_FAILURE) from None
    if is_reparse_point(info):
        raise _unsupported("project_reparse_point")
    if not stat.S_ISREG(info.st_mode):
        return validate_local_path(candidate)  # a directory or device: refused later with the established codes
    if info.st_nlink != 1:
        raise _unsupported("hard_linked_project")
    try:
        real = Path(os.path.realpath(candidate, strict=True))
    except OSError:
        raise StorageError(ErrorCode.IO_FAILURE) from None
    if os.path.normcase(real.parent) != os.path.normcase(real_parent):
        raise _unsupported("path_alias")
    return validate_local_path(real)


def same_project_path(a: Path, b: Path) -> bool:
    """Whether two canonical project paths name the same project (Windows compares names case-insensitively)."""
    return os.path.normcase(os.fspath(a)) == os.path.normcase(os.fspath(b))


# --- location assessment --------------------------------------------------------------------------------------------

_DRIVE_TYPES: Final = {
    0: "unknown",
    1: "no_root_dir",
    2: "removable",
    3: "fixed",
    4: "remote",
    5: "cdrom",
    6: "ramdisk",
}
# Drive types ADR-004 A5b names as unsupported: network shares and removable media.
_UNSUPPORTED_DRIVES: Final = {
    "remote": "network_drive",
    "removable": "removable_drive",
    "cdrom": "optical_drive",
}
# Drive types that cannot be placed in a supported category: refused as indeterminate.
_INDETERMINATE_DRIVES: Final = {
    "unknown": "drive_type_unknown",
    "no_root_dir": "drive_type_unknown",
    "ramdisk": "ram_disk",
}
# Cloud Files placeholders and pinning (Windows file attributes), and the cloud reparse-tag family.
_CLOUD_ATTRIBUTES: Final = 0x0004_0000 | 0x0008_0000 | 0x0010_0000 | 0x0040_0000
_CLOUD_TAG: Final = 0x9000_001A
_CLOUD_TAG_MASK: Final = 0xFFFF_0FFF
_SYNC_ROOT_VARIABLES: Final = ("OneDrive", "OneDriveConsumer", "OneDriveCommercial")


@dataclass(frozen=True, slots=True)
class LocationAssessment:
    """Heuristic indicators that a location is outside the supported configurations (ADR-004 A5b).

    - ``unsupported``: at least one indicator positively identifies an unsupported location;
    - ``indeterminate``: the location could not be placed in a supported category;
    - ``no_indicator_found``: none of the heuristics matched. This is **not** a statement that the location is safe
      or supported (see the module docstring for what is not detected).
    """

    drive_type: str
    unsupported_reasons: tuple[str, ...]
    indeterminate_reasons: tuple[str, ...]
    assessment: Literal["unsupported", "indeterminate", "no_indicator_found"]
    method: Literal["heuristic"] = "heuristic"


def _drive_type(root: str) -> str:
    if sys.platform == "win32":
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetDriveTypeW.argtypes = (wintypes.LPCWSTR,)
        kernel32.GetDriveTypeW.restype = wintypes.UINT
        return _DRIVE_TYPES.get(int(kernel32.GetDriveTypeW(root)), "unknown")
    raise AssertionError("unreachable")  # pragma: no cover - the lock and its location checks are Windows-only


def _has_cloud_marker(path: Path) -> bool:
    """Whether ``path`` or any existing ancestor is a Cloud Files placeholder, pinned/unpinned or cloud-tagged item."""
    for candidate in (path, *path.parents):
        try:
            info = os.lstat(candidate)
        except OSError:
            continue
        if (getattr(info, "st_file_attributes", 0) or 0) & _CLOUD_ATTRIBUTES:
            return True
        if (getattr(info, "st_reparse_tag", 0) or 0) & _CLOUD_TAG_MASK == _CLOUD_TAG:
            return True
    return False


def _under_sync_root(path: Path) -> bool:
    target = os.path.normcase(os.path.normpath(path))
    for variable in _SYNC_ROOT_VARIABLES:
        root = os.environ.get(variable, "")
        if not root or not os.path.isabs(root):
            continue
        base = os.path.normcase(os.path.normpath(root))
        if target == base or target.startswith(base.rstrip("\\/") + os.sep):
            return True
    return False


def classify_location(path: Path) -> LocationAssessment:
    """Report heuristic indicators that ``path`` is on unsupported storage (nothing is refused here).

    Unsupported: a network, removable or optical drive; a Cloud Files placeholder, pin attribute or cloud reparse tag
    on the path or an existing ancestor; a location under a OneDrive folder named in the environment.
    Indeterminate: a drive of unknown type, a missing root, or a RAM disk (no category of ADR-004 covers it).
    UNC and relative paths are already refused by ``validate_local_path``.
    """
    local = validate_local_path(path)
    drive_type = _drive_type(local.drive + "\\")
    unsupported: list[str] = []
    indeterminate: list[str] = []
    if drive_type in _UNSUPPORTED_DRIVES:
        unsupported.append(_UNSUPPORTED_DRIVES[drive_type])
    elif drive_type in _INDETERMINATE_DRIVES:
        indeterminate.append(_INDETERMINATE_DRIVES[drive_type])
    if _has_cloud_marker(local):
        unsupported.append("cloud_files")
    if _under_sync_root(local):
        unsupported.append("sync_folder")
    assessment: Literal["unsupported", "indeterminate", "no_indicator_found"]
    if unsupported:
        assessment = "unsupported"
    elif indeterminate:
        assessment = "indeterminate"
    else:
        assessment = "no_indicator_found"
    return LocationAssessment(drive_type, tuple(unsupported), tuple(indeterminate), assessment)


def require_supported_location(path: Path) -> LocationAssessment:
    """Refuse a confirmed unsupported or indeterminate location with ``StorageError(UNSUPPORTED_LOCATION)``.

    The error names the first indicator (``reason``) and the ``assessment``; it never holds the path. A location with
    no indicator is accepted, without any claim that it is safe.
    """
    assessment = classify_location(path)
    if assessment.unsupported_reasons:
        raise _unsupported(assessment.unsupported_reasons[0], assessment="unsupported")
    if assessment.indeterminate_reasons:
        raise _unsupported(assessment.indeterminate_reasons[0], assessment="indeterminate")
    return assessment
