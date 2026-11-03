"""Typed text positions and ranges (UNICODE_CONTRACT §1 and §3, ADR-002).

Positions in different units are distinct static types, so the type checker rejects mixing them:

- ``CodePoint``: 0-based index in Unicode code points over a revision's canonical text. The only unit that
  is stored.
- ``Utf16Unit``: 0-based index in UTF-16 code units, as used by the UI toolkit. Exists only at the UI
  boundary.
- ``GraphemeIndex``: index of an extended grapheme cluster. Never stored in anchors.

A range never travels as a bare pair of integers: it carries its unit, its revision and, for stored
ranges, the revision's text hash.
"""

import re
from dataclasses import dataclass
from typing import ClassVar, Literal, NewType

from aspicioqda.domain.ids import RevisionId

CodePoint = NewType("CodePoint", int)
Utf16Unit = NewType("Utf16Unit", int)
GraphemeIndex = NewType("GraphemeIndex", int)

_SHA256_HEX = re.compile(r"[0-9a-f]{64}")


class InvalidRangeError(ValueError):
    """A range whose bounds or binding violate the contract."""


def _require_position(value: int, name: str) -> None:
    # NewType values are plain ints at run time; bool is rejected because it is an int subclass.
    if type(value) is not int:
        raise InvalidRangeError(f"{name} must be an int, not {type(value).__name__}")
    if value < 0:
        raise InvalidRangeError(f"{name} must not be negative")


@dataclass(frozen=True, slots=True)
class CpRange:
    """A stored text anchor: ``[start, end)`` in code points over one immutable source revision.

    Zero-length ranges are invalid (UNICODE_CONTRACT §4). Whether ``end`` lies within the revision's
    text is checked against that revision, not here.
    """

    unit: ClassVar[Literal["cp"]] = "cp"
    end_convention: ClassVar[Literal["exclusive"]] = "exclusive"

    revision_id: RevisionId
    text_sha256: str
    start: CodePoint
    end: CodePoint

    def __post_init__(self) -> None:
        _require_position(self.start, "start")
        _require_position(self.end, "end")
        if self.start >= self.end:
            raise InvalidRangeError("start must be less than end")
        if _SHA256_HEX.fullmatch(self.text_sha256) is None:
            raise InvalidRangeError("text_sha256 must be 64 lowercase hex digits")

    @property
    def length(self) -> int:
        return self.end - self.start


@dataclass(frozen=True, slots=True)
class U16Range:
    """A UI-toolkit selection: ``[start, end)`` in UTF-16 code units over one revision's displayed text.

    An empty selection (``start == end``) is representable here; it is rejected with a message when a
    command would turn it into a quotation.
    """

    unit: ClassVar[Literal["u16"]] = "u16"
    end_convention: ClassVar[Literal["exclusive"]] = "exclusive"

    revision_id: RevisionId
    start: Utf16Unit
    end: Utf16Unit

    def __post_init__(self) -> None:
        _require_position(self.start, "start")
        _require_position(self.end, "end")
        if self.start > self.end:
            raise InvalidRangeError("start must not exceed end")
