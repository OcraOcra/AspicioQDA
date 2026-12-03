"""Pure domain search query and pagination policy (Stage A10.1).

Defines the immutable ``SearchQuery`` value object and content-free validation helpers for full-corpus text search and
KWIC (Key Word In Context) retrieval:

- ``check_search_query``: requires an exact ``str`` with 1 to ``MAX_QUERY_CODE_POINTS`` (500) Unicode code points,
  not empty, not whitespace-only (``str.isspace`` for every character), with no U+0000 and no lone surrogate;
- ``check_search_page``: requires exact non-``bool`` ``int`` values with ``1 <= limit <= MAX_SEARCH_LIMIT`` (2000) and
  ``offset >= 0``;
- ``SearchQuery``: frozen, slotted value carrying verbatim ``text`` (no trimming, no Unicode normalization, no case
  folding), exact ``bool`` search flags, and bounded ``kwic_width`` (``MIN_KWIC_WIDTH``..``MAX_KWIC_WIDTH``).

Errors carry field names and reason tokens only, never search query text or corpus content (PRIVACY_SECURITY P3).
No I/O, no SQLite, no Qt, no regex.
"""

from dataclasses import dataclass
from typing import Final

from aspicioqda.domain.errors import ErrorCode, ValidationError

MAX_QUERY_CODE_POINTS: Final = 500
MIN_KWIC_WIDTH: Final = 20
DEFAULT_KWIC_WIDTH: Final = 60
MAX_KWIC_WIDTH: Final = 160
DEFAULT_SEARCH_LIMIT: Final = 500
MAX_SEARCH_LIMIT: Final = 2_000


def check_search_query(text: str) -> None:
    """Refuse a search query that violates the policy above (``ValidationError``); nothing is trimmed or normalized."""
    if type(text) is not str:
        raise _invalid("query", "not_text", ErrorCode.INVALID_TEXT_VALUE)
    if not text:
        raise _invalid("query", "empty", ErrorCode.CONSTRAINT_VIOLATION)
    if "\x00" in text:
        raise _invalid("query", "nul_character", ErrorCode.INVALID_TEXT_VALUE)
    if any(0xD800 <= ord(char) <= 0xDFFF for char in text):
        raise _invalid("query", "lone_surrogate", ErrorCode.INVALID_TEXT_VALUE)
    if all(char.isspace() for char in text):
        raise _invalid("query", "blank", ErrorCode.CONSTRAINT_VIOLATION)
    if len(text) > MAX_QUERY_CODE_POINTS:
        raise _invalid("query", "too_long", ErrorCode.VALUE_TOO_LARGE)


def check_search_page(limit: int, offset: int) -> None:
    """Refuse invalid pagination bounds (``ValidationError``); booleans are rejected as non-integers."""
    if type(limit) is not int:
        raise _invalid("limit", "not_int", ErrorCode.CONSTRAINT_VIOLATION)
    if limit < 1 or limit > MAX_SEARCH_LIMIT:
        raise _invalid("limit", "out_of_range", ErrorCode.CONSTRAINT_VIOLATION)
    if type(offset) is not int:
        raise _invalid("offset", "not_int", ErrorCode.CONSTRAINT_VIOLATION)
    if offset < 0:
        raise _invalid("offset", "negative", ErrorCode.CONSTRAINT_VIOLATION)


@dataclass(frozen=True, slots=True)
class SearchQuery:
    """Immutable full-corpus search query specification.

    ``text`` is stored verbatim without trimming or Unicode normalization; folding happens only inside the derived
    in-memory search view (UNICODE_CONTRACT §6).
    """

    text: str
    ignore_case: bool = True
    ignore_diacritics: bool = True
    whole_word: bool = False
    kwic_width: int = DEFAULT_KWIC_WIDTH

    def __post_init__(self) -> None:
        check_search_query(self.text)
        if type(self.ignore_case) is not bool:
            raise _invalid("ignore_case", "not_bool", ErrorCode.CONSTRAINT_VIOLATION)
        if type(self.ignore_diacritics) is not bool:
            raise _invalid("ignore_diacritics", "not_bool", ErrorCode.CONSTRAINT_VIOLATION)
        if type(self.whole_word) is not bool:
            raise _invalid("whole_word", "not_bool", ErrorCode.CONSTRAINT_VIOLATION)
        if type(self.kwic_width) is not int:
            raise _invalid("kwic_width", "not_int", ErrorCode.CONSTRAINT_VIOLATION)
        if self.kwic_width < MIN_KWIC_WIDTH or self.kwic_width > MAX_KWIC_WIDTH:
            raise _invalid("kwic_width", "out_of_range", ErrorCode.CONSTRAINT_VIOLATION)


def _invalid(field: str, reason: str, code: ErrorCode) -> ValidationError:
    return ValidationError(code, detail={"field": field, "reason": reason})
