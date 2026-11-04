"""Typed, content-free application errors (ARCHITECTURE §4, PRIVACY_SECURITY §3).

Every error carries:

- a stable ``code`` (an ``ErrorCode`` member);
- a Spanish message key derived from the code, for the UI to translate;
- the entity ids involved, which must be canonical UUIDs;
- structured technical ``detail`` whose values are integers, booleans or short identifier-like tokens.

The constructor enforces this, so an error can never carry document text, quotation text, memo text, code names,
user-entered values or file paths, and its ``str()`` is safe to log. Error classes:

- ``ValidationError``: the user can fix the input;
- ``IntegrityError``: the project itself has a problem (offer recovery);
- ``StorageError``: I/O, locking, disk full, or an uncertain storage outcome;
- ``UnsupportedContent``: reported by import and export;
- ``InternalError``: a programming error.
"""

import re
from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType
from typing import ClassVar

from aspicioqda.domain.ids import parse_id

type DetailValue = int | bool | str

# Detail strings are restricted to identifier-like tokens such as "SQLITE_BUSY" or "DISK_FULL": no spaces, no
# punctuation that could hold free text, bounded length.
_SAFE_TOKEN = re.compile(r"[A-Za-z0-9_.:-]{1,64}")
_SAFE_KEY = re.compile(r"[a-z][a-z0-9_]{0,31}")


class ErrorCode(StrEnum):
    """Stable error codes. Values never change once released; new codes are only added."""

    # Storage: I/O, locking and transaction outcomes.
    PROJECT_BUSY = "PROJECT_BUSY"
    DISK_FULL = "DISK_FULL"
    READ_ONLY = "READ_ONLY"
    ACCESS_DENIED = "ACCESS_DENIED"
    IO_FAILURE = "IO_FAILURE"
    STORAGE_FAILURE = "STORAGE_FAILURE"
    COMMIT_FAILED = "COMMIT_FAILED"
    COMMIT_OUTCOME_UNKNOWN = "COMMIT_OUTCOME_UNKNOWN"
    ROLLBACK_FAILED = "ROLLBACK_FAILED"
    CONNECTION_UNUSABLE = "CONNECTION_UNUSABLE"
    NOT_FOUND = "NOT_FOUND"
    NOT_A_FILE = "NOT_A_FILE"
    ALREADY_EXISTS = "ALREADY_EXISTS"
    UNSUPPORTED_LOCATION = "UNSUPPORTED_LOCATION"
    RECOVERY_REQUIRED = "RECOVERY_REQUIRED"
    FILE_CHANGED_DURING_OPEN = "FILE_CHANGED_DURING_OPEN"
    PROJECT_LOCKED = "PROJECT_LOCKED"
    LOCK_HELD_OTHER_HOST = "LOCK_HELD_OTHER_HOST"
    LOCK_UNAVAILABLE = "LOCK_UNAVAILABLE"
    LOCK_LOST = "LOCK_LOST"
    BACKUP_SOURCE_CHANGED = "BACKUP_SOURCE_CHANGED"
    INSUFFICIENT_SPACE = "INSUFFICIENT_SPACE"
    RECOVERY_REFUSED = "RECOVERY_REFUSED"
    # Integrity: the project file itself.
    DATABASE_CORRUPT = "DATABASE_CORRUPT"
    INVALID_STORED_TEXT = "INVALID_STORED_TEXT"
    INCONSISTENT_HEADER = "INCONSISTENT_HEADER"
    SCHEMA_MISMATCH = "SCHEMA_MISMATCH"
    INVALID_STORED_RECORD = "INVALID_STORED_RECORD"
    MIGRATION_PRECONDITION_FAILED = "MIGRATION_PRECONDITION_FAILED"
    MIGRATION_VERIFICATION_FAILED = "MIGRATION_VERIFICATION_FAILED"
    BACKUP_VERIFICATION_FAILED = "BACKUP_VERIFICATION_FAILED"
    # Validation: input the user can change.
    CONSTRAINT_VIOLATION = "CONSTRAINT_VIOLATION"
    VALUE_TOO_LARGE = "VALUE_TOO_LARGE"
    INVALID_TEXT_VALUE = "INVALID_TEXT_VALUE"
    NOT_A_PROJECT = "NOT_A_PROJECT"
    INVALID_FILE_NAME = "INVALID_FILE_NAME"
    DIGEST_MISMATCH = "DIGEST_MISMATCH"
    REFERENCE_NOT_FOUND = "REFERENCE_NOT_FOUND"
    DUPLICATE_ENTITY = "DUPLICATE_ENTITY"
    DUPLICATE_NAME = "DUPLICATE_NAME"
    DUPLICATE_CODING = "DUPLICATE_CODING"
    CODE_NOT_CODABLE = "CODE_NOT_CODABLE"
    REVISION_MISMATCH = "REVISION_MISMATCH"
    REVISION_NOT_CURRENT = "REVISION_NOT_CURRENT"
    RANGE_OUT_OF_BOUNDS = "RANGE_OUT_OF_BOUNDS"
    SNAPSHOT_MISMATCH = "SNAPSHOT_MISMATCH"
    BACKUP_EVIDENCE_REQUIRED = "BACKUP_EVIDENCE_REQUIRED"
    BACKUP_EVIDENCE_MISMATCH = "BACKUP_EVIDENCE_MISMATCH"
    # Unsupported content: a file this version cannot handle.
    UNSUPPORTED_FILE_FORMAT = "UNSUPPORTED_FILE_FORMAT"
    FUTURE_SCHEMA_VERSION = "FUTURE_SCHEMA_VERSION"
    MIGRATION_REQUIRED = "MIGRATION_REQUIRED"
    # Internal: programming errors.
    NESTED_TRANSACTION = "NESTED_TRANSACTION"
    TRANSACTION_ALREADY_OPEN = "TRANSACTION_ALREADY_OPEN"
    TRANSACTION_CLOSED = "TRANSACTION_CLOSED"
    TRANSACTION_LOST = "TRANSACTION_LOST"
    TRANSACTION_CONTROL_STATEMENT = "TRANSACTION_CONTROL_STATEMENT"
    CONNECTION_NOT_AUTOCOMMIT = "CONNECTION_NOT_AUTOCOMMIT"
    CLOSE_DURING_TRANSACTION = "CLOSE_DURING_TRANSACTION"
    STATEMENT_NOT_ALLOWED = "STATEMENT_NOT_ALLOWED"
    WRITE_IN_READ_TRANSACTION = "WRITE_IN_READ_TRANSACTION"
    POLICY_NOT_APPLIED = "POLICY_NOT_APPLIED"
    WRONG_THREAD = "WRONG_THREAD"
    BACKUP_EVIDENCE_INVALID = "BACKUP_EVIDENCE_INVALID"
    LOCK_REQUIRED = "LOCK_REQUIRED"
    LOCK_IN_USE = "LOCK_IN_USE"
    RECOVERY_AUTHORIZATION_INVALID = "RECOVERY_AUTHORIZATION_INVALID"
    SQL_ERROR = "SQL_ERROR"
    INTERNAL = "INTERNAL"


class InvalidErrorDetailError(ValueError):
    """An error was constructed with detail or ids that could carry user content (a programming error)."""


class AppError(Exception):
    """Base class of every typed application error. Subclasses differ only in category."""

    category: ClassVar[str] = "app"

    code: ErrorCode
    entity_ids: tuple[str, ...]
    detail: Mapping[str, DetailValue]

    def __init__(
        self,
        code: ErrorCode,
        *,
        entity_ids: tuple[str, ...] = (),
        detail: Mapping[str, DetailValue] | None = None,
    ) -> None:
        checked_ids = tuple(_checked_id(value) for value in entity_ids)
        checked_detail = {key: _checked_detail(key, value) for key, value in (detail or {}).items()}
        self.code = code
        self.entity_ids = checked_ids
        self.detail = MappingProxyType(checked_detail)
        super().__init__(self._render())

    @property
    def message_key(self) -> str:
        """Translation key of the user-facing Spanish message, e.g. ``error.project_busy``."""
        return f"error.{self.code.value.lower()}"

    def _render(self) -> str:
        parts = [f"{self.category}:{self.code.value}"]
        parts += [f"{key}={value}" for key, value in sorted(self.detail.items())]
        parts += [f"id={value}" for value in self.entity_ids]
        return " ".join(parts)


class ValidationError(AppError):
    category: ClassVar[str] = "validation"


class IntegrityError(AppError):
    category: ClassVar[str] = "integrity"


class StorageError(AppError):
    category: ClassVar[str] = "storage"


class UnsupportedContent(AppError):
    category: ClassVar[str] = "unsupported"


class InternalError(AppError):
    category: ClassVar[str] = "internal"


def _checked_id(value: str) -> str:
    if type(value) is not str:
        raise InvalidErrorDetailError("entity ids must be strings")
    try:
        return parse_id(value)
    except ValueError:
        raise InvalidErrorDetailError("entity ids must be canonical UUIDs") from None


def _checked_detail(key: str, value: DetailValue) -> DetailValue:
    if type(key) is not str or _SAFE_KEY.fullmatch(key) is None:
        raise InvalidErrorDetailError("detail keys must be short lowercase identifiers")
    if type(value) is bool or type(value) is int:
        return value
    if type(value) is str and _SAFE_TOKEN.fullmatch(value) is not None:
        return value
    raise InvalidErrorDetailError("detail values must be ints, bools or short identifier-like tokens")
