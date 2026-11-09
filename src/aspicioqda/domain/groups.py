"""Document-group name policy (Stage A7.3): an application-command rule, **not** a database constraint.

The v2 schema constrains a group name only to be non-empty text without U+0000 (``length(name) >= 1``) and unique by
exact stored text. The application adds what a researcher-facing name needs, and enforces it in the commands that create
or rename a group (never in the repository or the schema, so a project holding a name that was valid for an older or
other tool can still be read, listed and renamed):

- 1 to ``MAX_GROUP_NAME_CODE_POINTS`` (128) Unicode code points, counted as code points (an emoji is one, a combining
  sequence is two);
- not empty and not whitespace-only (``str.isspace`` for every character: spaces, tabs, line breaks, no-break and
  ideographic spaces...);
- no U+0000 and no lone surrogate (they cannot be stored faithfully).

An accepted name is stored **exactly as given**: no trimming (leading and trailing white space is kept), no Unicode
normalization (NFC and NFD spellings are different names, as for code names), no case folding. Uniqueness is the
database's exact comparison. Errors carry a field name and a reason token, never the name (PRIVACY_SECURITY P3).
Descriptions have no application limit; they follow the record's rules (no U+0000, no lone surrogate).

No I/O, no SQLite, no Qt.
"""

from typing import Final

from aspicioqda.domain.errors import ErrorCode, ValidationError

MAX_GROUP_NAME_CODE_POINTS: Final = 128


def check_group_name(name: str) -> None:
    """Refuse a name that breaks the policy above (``ValidationError``); nothing is repaired or normalized."""
    if type(name) is not str:
        raise _invalid("not_text", ErrorCode.INVALID_TEXT_VALUE)
    if not name:
        raise _invalid("empty", ErrorCode.CONSTRAINT_VIOLATION)
    if "\x00" in name:
        raise _invalid("nul_character", ErrorCode.INVALID_TEXT_VALUE)
    if any(0xD800 <= ord(char) <= 0xDFFF for char in name):
        raise _invalid("lone_surrogate", ErrorCode.INVALID_TEXT_VALUE)
    if all(char.isspace() for char in name):
        raise _invalid("whitespace_only", ErrorCode.CONSTRAINT_VIOLATION)
    if len(name) > MAX_GROUP_NAME_CODE_POINTS:
        raise _invalid("too_long", ErrorCode.VALUE_TOO_LARGE)


def _invalid(reason: str, code: ErrorCode) -> ValidationError:
    return ValidationError(code, detail={"field": "name", "reason": reason})
