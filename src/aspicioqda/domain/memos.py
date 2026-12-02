"""Memo title and body policy (Stage A8.1): an application-command rule, **not** a database constraint.

The v3 schema constrains a memo title only to be non-empty text without U+0000 (``length(title) >= 1``) with no
uniqueness constraint (DATA_MODEL §2.3, ADR-006), and constrains a memo body only to text without U+0000 (empty body
allowed). The application adds what researcher-facing memo commands need, enforced by commands (never in the repository
or schema, so any schema-valid memo can still be read, listed and edited):

- ``check_memo_title``: 1 to ``MAX_MEMO_TITLE_CODE_POINTS`` (128) Unicode code points, counted as code points (an astral
  character is one, a combining sequence is two); not empty and not whitespace-only (``str.isspace`` for every
  character); no U+0000 and no lone surrogate;
- ``check_memo_body``: any ``str`` (empty ``""`` allowed), no U+0000 and no lone surrogate.

Accepted titles and bodies are stored **exactly as given**: no trimming (leading and trailing whitespace is preserved),
no Unicode normalization (NFC and NFD spellings are preserved verbatim), no case folding. Errors carry a field name
and a reason token, never user text (PRIVACY_SECURITY P3).

No I/O, no SQLite, no Qt.
"""

from typing import Final

from aspicioqda.domain.errors import ErrorCode, ValidationError

MAX_MEMO_TITLE_CODE_POINTS: Final = 128


def check_memo_title(title: str) -> None:
    """Refuse a memo title that breaks the policy above (``ValidationError``); nothing is repaired or normalized."""
    if type(title) is not str:
        raise _invalid("title", "not_text", ErrorCode.INVALID_TEXT_VALUE)
    if not title:
        raise _invalid("title", "empty", ErrorCode.CONSTRAINT_VIOLATION)
    if "\x00" in title:
        raise _invalid("title", "nul_character", ErrorCode.INVALID_TEXT_VALUE)
    if any(0xD800 <= ord(char) <= 0xDFFF for char in title):
        raise _invalid("title", "lone_surrogate", ErrorCode.INVALID_TEXT_VALUE)
    if all(char.isspace() for char in title):
        raise _invalid("title", "whitespace_only", ErrorCode.CONSTRAINT_VIOLATION)
    if len(title) > MAX_MEMO_TITLE_CODE_POINTS:
        raise _invalid("title", "too_long", ErrorCode.VALUE_TOO_LARGE)


def check_memo_body(body: str) -> None:
    """Refuse a memo body that cannot be stored faithfully (``ValidationError``); empty string is allowed."""
    if type(body) is not str:
        raise _invalid("body", "not_text", ErrorCode.INVALID_TEXT_VALUE)
    if "\x00" in body:
        raise _invalid("body", "nul_character", ErrorCode.INVALID_TEXT_VALUE)
    if any(0xD800 <= ord(char) <= 0xDFFF for char in body):
        raise _invalid("body", "lone_surrogate", ErrorCode.INVALID_TEXT_VALUE)


def check_quotation_comment(comment: str) -> None:
    """Refuse a quotation comment that cannot be stored faithfully (``ValidationError``); empty string is allowed.

    Comments are stored verbatim with zero trimming and zero Unicode normalization. Errors carry only ``field`` and
    ``reason`` tokens, never user text (PRIVACY_SECURITY P3).
    """
    if type(comment) is not str:
        raise _invalid("comment", "not_text", ErrorCode.INVALID_TEXT_VALUE)
    if "\x00" in comment:
        raise _invalid("comment", "nul_character", ErrorCode.INVALID_TEXT_VALUE)
    if any(0xD800 <= ord(char) <= 0xDFFF for char in comment):
        raise _invalid("comment", "lone_surrogate", ErrorCode.INVALID_TEXT_VALUE)


def _invalid(field: str, reason: str, code: ErrorCode) -> ValidationError:
    return ValidationError(code, detail={"field": field, "reason": reason})
