"""The minimal records needed to create a project (Step 3.3): timestamps, the author and the project metadata.

Records validate their values and never change them: names and descriptions are stored exactly as given, with no
Unicode normalization, trimming or case change. Text values must not contain U+0000 or lone surrogates (they cannot
be stored faithfully; see DATA_MODEL §2.1). Errors carry the field name and a reason token, never the value.
"""

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final, NewType

from aspicioqda.domain.errors import ErrorCode, ValidationError
from aspicioqda.domain.ids import AuthorId, ProjectId, parse_id

#: UTC timestamp text with millisecond precision, e.g. ``2026-11-04T09:15:00.250Z`` (DATA_MODEL §2.1).
Timestamp = NewType("Timestamp", str)

_TIMESTAMP: Final = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}Z")


def format_timestamp(moment: datetime) -> Timestamp:
    """The timestamp text of an aware ``datetime``, converted to UTC and truncated to milliseconds."""
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError("timestamps need an aware datetime")
    utc = moment.astimezone(UTC)
    return Timestamp(
        f"{utc.year:04d}-{utc.month:02d}-{utc.day:02d}T{utc.hour:02d}:{utc.minute:02d}:{utc.second:02d}"
        f".{utc.microsecond // 1000:03d}Z"
    )


def utc_now() -> Timestamp:
    """The current time as a timestamp."""
    return format_timestamp(datetime.now(UTC))


def parse_timestamp(text: str, *, field: str = "timestamp") -> Timestamp:
    """Accept exactly the stored timestamp form with a real calendar date and time; nothing is repaired."""
    if type(text) is not str or _TIMESTAMP.fullmatch(text) is None:
        raise ValidationError(ErrorCode.CONSTRAINT_VIOLATION, detail={"field": field, "reason": "timestamp_format"})
    try:
        moment = datetime.strptime(text, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=UTC)
    except ValueError:
        raise ValidationError(
            ErrorCode.CONSTRAINT_VIOLATION, detail={"field": field, "reason": "timestamp_value"}
        ) from None
    if format_timestamp(moment) != text:
        raise ValidationError(ErrorCode.CONSTRAINT_VIOLATION, detail={"field": field, "reason": "timestamp_value"})
    return Timestamp(text)


def _check_text(value: str, *, field: str, allow_empty: bool) -> None:
    if type(value) is not str:
        raise ValidationError(ErrorCode.INVALID_TEXT_VALUE, detail={"field": field, "reason": "not_text"})
    if not value and not allow_empty:
        raise ValidationError(ErrorCode.CONSTRAINT_VIOLATION, detail={"field": field, "reason": "empty"})
    if "\x00" in value:
        raise ValidationError(ErrorCode.INVALID_TEXT_VALUE, detail={"field": field, "reason": "nul_character"})
    if any("\ud800" <= char <= "\udfff" for char in value):
        raise ValidationError(ErrorCode.INVALID_TEXT_VALUE, detail={"field": field, "reason": "lone_surrogate"})


def _check_id(value: str, *, field: str) -> None:
    """Ids inside records are already canonical (``new_id`` or ``parse_id``); other text is refused, not repaired."""
    try:
        canonical = parse_id(value) if type(value) is str else None
    except ValueError:
        canonical = None
    if canonical is None or canonical != value:
        raise ValidationError(ErrorCode.CONSTRAINT_VIOLATION, detail={"field": field, "reason": "id_format"})


@dataclass(frozen=True, slots=True)
class Author:
    """The local user identity used for attribution (DATA_MODEL §1)."""

    id: AuthorId
    display_name: str

    def __post_init__(self) -> None:
        _check_id(self.id, field="id")
        _check_text(self.display_name, field="display_name", allow_empty=False)


@dataclass(frozen=True, slots=True)
class ProjectInfo:
    """The one ``project_info`` row (DATA_MODEL §1)."""

    id: ProjectId
    name: str
    description: str
    created_at: Timestamp
    created_by: AuthorId
    modified_at: Timestamp
    modified_by: AuthorId

    def __post_init__(self) -> None:
        _check_id(self.id, field="id")
        _check_text(self.name, field="name", allow_empty=False)
        _check_text(self.description, field="description", allow_empty=True)
        parse_timestamp(self.created_at, field="created_at")
        parse_timestamp(self.modified_at, field="modified_at")
        _check_id(self.created_by, field="created_by")
        _check_id(self.modified_by, field="modified_by")
