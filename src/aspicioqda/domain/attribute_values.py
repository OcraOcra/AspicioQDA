"""Typed document-attribute values (Stage A7.2b): canonical text per type, validated and never repaired.

An attribute has one of four types and a document has at most one value per attribute; **a missing value is the absence
of a row**, never an empty string or ``false``. A stored value is always the *canonical text* of its type, so equality
is plain text equality and no reader has to guess a format:

- ``text``: 1 to 1000 code points, exactly as given. No trimming, no Unicode normalization (NFC and NFD spellings are
  different values), no line-ending conversion. Whitespace-only text is valid; empty text is not (it would be a second
  way to say "no value"). U+0000 and lone surrogates cannot be stored faithfully and are refused.
- ``number``: an exact decimal, ``-?(0|[1-9][0-9]*)(\\.[0-9]*[1-9])?``, ASCII digits only, at most 28 digit characters,
  no exponent, no ``+``, no leading zeros, no trailing fractional zeros, and **not ``-0``** (the pattern alone would
  accept it). ``1.50``, ``1e3``, ``+1``, ``007`` and an Arabic-Indic digit are refused, never rounded or
  rewritten. A number is never converted to a float; ``parse_number`` returns an exact ``decimal.Decimal`` (28
  digits is Python's default context precision, so one value converts, negates and compares exactly).
- ``date``: ``YYYY-MM-DD``, a real proleptic Gregorian calendar date, years 0001 to 9999. No partial, compact or week
  dates (use a text attribute for those).
- ``boolean``: exactly ``true`` or ``false``.

These rules are enforced twice, independently: by the CHECK constraint of ``document_attribute_value`` (SQLite) and by
this module, which the integrity checker uses to revalidate every stored value. ``tests/storage/test_schema_v2.py``
proves the two agree on generated and boundary inputs.

Errors carry a field name and a reason token, never the value (PRIVACY_SECURITY P3). No I/O, no SQLite, no Qt.
"""

import re
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Final

from aspicioqda.domain.errors import ErrorCode, ValidationError

MAX_TEXT_CODE_POINTS: Final = 1000
MAX_NUMBER_DIGITS: Final = 28

_NUMBER: Final = re.compile(r"-?(0|[1-9][0-9]*)(\.[0-9]*[1-9])?")
_DATE: Final = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


class AttributeType(StrEnum):
    """The four attribute value types; the member values are the stored ``value_type`` text."""

    TEXT = "text"
    NUMBER = "number"
    DATE = "date"
    BOOLEAN = "boolean"


def _invalid(field: str, reason: str, code: ErrorCode = ErrorCode.CONSTRAINT_VIOLATION) -> ValidationError:
    return ValidationError(code, detail={"field": field, "reason": reason})


def attribute_type(value_type: str, *, field: str = "value_type") -> AttributeType:
    """The ``AttributeType`` named by exactly this text; anything else is refused (never matched loosely)."""
    if type(value_type) is not str and type(value_type) is not AttributeType:
        raise _invalid(field, "not_text", ErrorCode.INVALID_TEXT_VALUE)
    try:
        return AttributeType(value_type)
    except ValueError:
        raise _invalid(field, "unknown_type") from None


def check_canonical(value_type: str, value: str, *, field: str = "value") -> None:
    """Refuse ``value`` unless it is the canonical text of ``value_type`` (``ValidationError``; nothing is repaired)."""
    kind = attribute_type(value_type)
    if type(value) is not str:
        raise _invalid(field, "not_text", ErrorCode.INVALID_TEXT_VALUE)
    if kind is AttributeType.TEXT:
        _check_text(value, field)
    elif kind is AttributeType.NUMBER:
        _check_number(value, field)
    elif kind is AttributeType.DATE:
        _check_date(value, field)
    elif value not in ("true", "false"):
        raise _invalid(field, "not_boolean")


def is_canonical(value_type: str, value: object) -> bool:
    """Whether ``value`` is canonical text of ``value_type`` (an unknown type or a non-text value is not)."""
    if type(value) is not str:
        return False
    try:
        check_canonical(value_type, value)
    except ValidationError:
        return False
    return True


def _check_text(value: str, field: str) -> None:
    if not value:
        raise _invalid(field, "empty")
    if len(value) > MAX_TEXT_CODE_POINTS:
        raise _invalid(field, "too_long", ErrorCode.VALUE_TOO_LARGE)
    if "\x00" in value:
        raise _invalid(field, "nul_character", ErrorCode.INVALID_TEXT_VALUE)
    if any(0xD800 <= ord(char) <= 0xDFFF for char in value):
        raise _invalid(field, "lone_surrogate", ErrorCode.INVALID_TEXT_VALUE)


def _check_number(value: str, field: str) -> None:
    if _NUMBER.fullmatch(value) is None:
        raise _invalid(field, "not_canonical_number")
    if value == "-0":  # the pattern accepts it; there is one zero and it has no sign
        raise _invalid(field, "negative_zero")
    if sum(char in "0123456789" for char in value) > MAX_NUMBER_DIGITS:
        raise _invalid(field, "too_many_digits", ErrorCode.VALUE_TOO_LARGE)


def _check_date(value: str, field: str) -> None:
    if _DATE.fullmatch(value) is None:
        raise _invalid(field, "not_iso_date")
    year, month, day = int(value[0:4]), int(value[5:7]), int(value[8:10])
    if year < 1:
        raise _invalid(field, "year_out_of_range")
    try:
        date(year, month, day)
    except ValueError:
        raise _invalid(field, "not_a_calendar_date") from None


def parse_number(value: str) -> Decimal:
    """The exact ``Decimal`` of a canonical number (``ValidationError`` otherwise). Never a float."""
    check_canonical(AttributeType.NUMBER, value)
    return Decimal(value)


def parse_date(value: str) -> date:
    """The ``datetime.date`` of a canonical date (``ValidationError`` otherwise)."""
    check_canonical(AttributeType.DATE, value)
    return date(int(value[0:4]), int(value[5:7]), int(value[8:10]))
