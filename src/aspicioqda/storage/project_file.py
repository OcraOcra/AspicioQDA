"""Creating and opening project files (DATA_MODEL §2.2, ADR-004). The public storage API for the application layer.

``create_project`` never leaves a partially initialized project at the target path and never replaces a file:

1. the target is checked (local absolute path, a valid Windows file name, an existing folder, no file or companion
   file already there);
2. the project is built in ``<target>.creating-<random>`` in the same folder, in one ``BEGIN IMMEDIATE``
   transaction holding the schema, ``application_id``, ``user_version``, the author row and the project row;
3. the temporary file is verified (identifiers, exact schema, ``quick_check``, ``foreign_key_check``, one project
   row), closed, and must have no rollback journal left;
4. it is renamed onto the target without replacing anything (an existing target fails the rename);
5. the target is opened through ``open_project``, like any existing project.

A failure before the rename closes the store and removes only the temporary file and its journal, which this call
created; the target and every other file are left alone. After the rename the project is complete and is never
deleted. A crash during creation can leave a ``.creating-`` file behind; it holds the project and author names, so it
is not removed automatically.

``open_project`` never writes: it refuses a foreign, WAL, journal-bearing, unset-version or newer file before SQLite
reads it (``open_existing``), refuses an older version (``MIGRATION_REQUIRED``; M1 has no migrations), and requires
the exact schema, ``quick_check`` = ok and an empty ``foreign_key_check``. There is no recovery entry point: a hot
journal stays refused until the Stage 4 recovery procedure.
"""

import os
import re
import uuid
from contextlib import suppress
from pathlib import Path
from typing import Final

from aspicioqda.domain.errors import (
    AppError,
    ErrorCode,
    IntegrityError,
    StorageError,
    UnsupportedContent,
    ValidationError,
)
from aspicioqda.domain.records import Author, ProjectInfo
from aspicioqda.storage import schema
from aspicioqda.storage.connection import (
    PROJECT_POLICY,
    ConnectionPolicy,
    ProjectStore,
    create_new,
    open_existing,
    validate_local_path,
)
from aspicioqda.storage.header import APPLICATION_ID, companion_path, find_sidecars
from aspicioqda.storage.transaction import ReadTransaction, WriteTransaction

__all__ = ["ProjectStore", "create_project", "open_project", "validate_project_file_name"]

_TEMP_MARKER: Final = ".creating-"
_MAX_NAME_UTF16: Final = 200  # leaves room for the temporary suffix within the 255-unit Windows component limit
_FORBIDDEN_CHARS: Final = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED_STEMS: Final = frozenset(
    {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"}
    | {
        f"{prefix}{digit}"
        for prefix in ("COM", "LPT")
        for digit in "123456789\N{SUPERSCRIPT ONE}\N{SUPERSCRIPT TWO}\N{SUPERSCRIPT THREE}"
    }
)


def validate_project_file_name(name: str) -> None:
    """Refuse a file name Windows cannot create faithfully (``ValidationError(INVALID_FILE_NAME)``).

    Refused: empty names, ``.`` and ``..``, the characters ``<>:"/\\|?*`` and control characters, a trailing dot or
    space (Windows would strip it), reserved device names with or without an extension (``CON``, ``nul.txt``,
    ``COM1``...), and names longer than 200 UTF-16 code units. The name is otherwise used exactly as given.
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
    if len(name.encode("utf-16-le")) // 2 > _MAX_NAME_UTF16:
        raise ValidationError(ErrorCode.INVALID_FILE_NAME, detail={"reason": "too_long"})


def create_project(
    target: Path, info: ProjectInfo, author: Author, *, policy: ConnectionPolicy = PROJECT_POLICY
) -> ProjectStore:
    """Create a new project file atomically and return it opened (see the module docstring)."""
    local = validate_local_path(target)
    validate_project_file_name(local.name)
    if info.created_by != author.id or info.modified_by != author.id:
        raise ValidationError(ErrorCode.CONSTRAINT_VIOLATION, detail={"reason": "project_author_mismatch"})
    if not local.parent.is_dir():
        raise StorageError(ErrorCode.NOT_FOUND, detail={"reason": "parent_folder"})
    _refuse_existing(local)
    temporary = local.with_name(f"{local.name}{_TEMP_MARKER}{uuid.uuid4().hex[:16]}")
    store = create_new(temporary, policy=policy)
    try:
        with store.transaction() as tx:
            _initialize(tx, info, author)
        with store.read() as read:
            _verify_new_file(read)
        store.close()
        if find_sidecars(temporary).any:
            raise StorageError(ErrorCode.IO_FAILURE, detail={"reason": "journal_left_after_close"})
        _refuse_existing(local)
        _rename_no_replace(temporary, local)
    except BaseException:
        with suppress(AppError):
            store.close()
        _remove_own_files(temporary)
        raise
    return open_project(local, policy=policy)


def open_project(path: Path, *, policy: ConnectionPolicy = PROJECT_POLICY) -> ProjectStore:
    """Open an existing project read-write after verifying it (see the module docstring). Never writes."""
    current = schema.CURRENT_SCHEMA_VERSION
    store = open_existing(path, max_user_version=current, policy=policy)
    try:
        header = store.header
        if header is None:  # pragma: no cover - open_existing always records the header
            raise IntegrityError(ErrorCode.INCONSISTENT_HEADER, detail={"field": "header"})
        if header.user_version < current:
            raise UnsupportedContent(
                ErrorCode.MIGRATION_REQUIRED, detail={"found": header.user_version, "current": current}
            )
        with store.read() as read:
            schema.verify_schema(read, header.user_version)
            _check_storage(read)
    except BaseException:
        with suppress(AppError):
            store.close()
        raise
    return store


def _refuse_existing(target: Path) -> None:
    if os.path.lexists(target):
        raise StorageError(ErrorCode.ALREADY_EXISTS)
    if find_sidecars(target).any:
        raise StorageError(ErrorCode.ALREADY_EXISTS, detail={"reason": "companion_files"})


def _initialize(tx: WriteTransaction, info: ProjectInfo, author: Author) -> None:
    """Everything a version-1 project holds at creation, inside the caller's single transaction."""
    for statement in schema.statements_for(schema.CURRENT_SCHEMA_VERSION):
        tx.execute(statement)
    # PRAGMA values cannot be bound as parameters; both are integers defined in this package.
    tx.execute(f"PRAGMA application_id = {APPLICATION_ID:d}")
    tx.execute(f"PRAGMA user_version = {schema.CURRENT_SCHEMA_VERSION:d}")
    tx.execute("INSERT INTO author (id, display_name) VALUES (?, ?)", (author.id, author.display_name))
    tx.execute(
        "INSERT INTO project_info (id, name, description, created_at, created_by, modified_at, modified_by)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            info.id,
            info.name,
            info.description,
            info.created_at,
            info.created_by,
            info.modified_at,
            info.modified_by,
        ),
    )


def _verify_new_file(read: ReadTransaction) -> None:
    identifiers = read.query("SELECT (SELECT * FROM pragma_application_id), (SELECT * FROM pragma_user_version)")
    if identifiers != [(APPLICATION_ID, schema.CURRENT_SCHEMA_VERSION)]:
        raise IntegrityError(ErrorCode.INCONSISTENT_HEADER, detail={"reason": "identifiers_not_written"})
    schema.verify_schema(read, schema.CURRENT_SCHEMA_VERSION)
    _check_storage(read)
    if read.query("SELECT count(*) FROM project_info") != [(1,)]:
        raise IntegrityError(ErrorCode.SCHEMA_MISMATCH, detail={"reason": "project_row_count"})


def _check_storage(read: ReadTransaction) -> None:
    """SQLite's own checks. Their messages can quote stored names, so only counts reach the error."""
    if read.query("SELECT * FROM pragma_quick_check") != [("ok",)]:
        raise IntegrityError(ErrorCode.DATABASE_CORRUPT, detail={"check": "quick_check"})
    violations = len(read.query("SELECT * FROM pragma_foreign_key_check"))
    if violations:
        raise IntegrityError(
            ErrorCode.DATABASE_CORRUPT, detail={"check": "foreign_key_check", "violations": violations}
        )


def _rename_no_replace(source: Path, target: Path) -> None:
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


def _remove_own_files(temporary: Path) -> None:
    """Remove the temporary project and its journal: only these two paths, which this creation made.

    Cleanup never hides the original error; a file that cannot be removed stays behind as a ``.creating-`` file.
    """
    for path in (temporary, companion_path(temporary, "-journal")):
        with suppress(OSError):
            os.remove(path)
