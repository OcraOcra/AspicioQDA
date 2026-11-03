"""Errors raised by the text module.

Every error carries a stable ``code`` and structured numeric detail (offsets, sizes, limits) only. No error message
or attribute ever contains document text or file names (PRIVACY_SECURITY §3).
"""

from typing import ClassVar


class TextError(ValueError):
    """Base class for text-module errors."""

    code: ClassVar[str] = "TEXT_ERROR"


# --- Content that cannot be imported (reported to the user; never guessed around) ---------------------------------


class UnsupportedTextError(TextError):
    """The input bytes cannot become canonical text (ADR-003)."""

    code: ClassVar[str] = "TEXT_UNSUPPORTED"


class InvalidUtf8Error(UnsupportedTextError):
    """The input is not strict UTF-8. ``byte_offset`` is the offset of the first invalid byte in the input."""

    code: ClassVar[str] = "TEXT_INVALID_UTF8"

    def __init__(self, byte_offset: int, reason: str) -> None:
        self.byte_offset = byte_offset
        self.reason = reason
        super().__init__(f"invalid UTF-8 at byte offset {byte_offset}: {reason}")


class NulCharacterError(UnsupportedTextError):
    """The input contains U+0000. ``byte_offset`` is the offset of the first NUL byte in the input."""

    code: ClassVar[str] = "TEXT_NUL_CHARACTER"

    def __init__(self, byte_offset: int) -> None:
        self.byte_offset = byte_offset
        super().__init__(f"U+0000 at byte offset {byte_offset}")


class InputTooLargeError(UnsupportedTextError):
    """The input exceeds a configured limit. ``unit`` is ``"bytes"`` or ``"code points"``."""

    code: ClassVar[str] = "TEXT_TOO_LARGE"

    def __init__(self, size: int, limit: int, unit: str) -> None:
        self.size = size
        self.limit = limit
        self.unit = unit
        super().__init__(f"input has {size} {unit}; the limit is {limit}")


# --- Programming errors at the UI boundary (rejected, never rounded; UNICODE_CONTRACT §3) --------------------------


class PositionError(TextError):
    """A position or range that does not fit the text it is applied to."""

    code: ClassVar[str] = "TEXT_POSITION"


class PositionOutOfRangeError(PositionError):
    code: ClassVar[str] = "TEXT_POSITION_OUT_OF_RANGE"

    def __init__(self, position: int, length: int, unit: str) -> None:
        self.position = position
        self.length = length
        self.unit = unit
        super().__init__(f"{unit} position {position} outside 0..{length}")


class SurrogateInteriorError(PositionError):
    """A UTF-16 position between the two code units of a surrogate pair."""

    code: ClassVar[str] = "TEXT_SURROGATE_INTERIOR"

    def __init__(self, position: int) -> None:
        self.position = position
        super().__init__(f"UTF-16 position {position} is inside a surrogate pair")


class RevisionMismatchError(PositionError):
    """A range bound to a different source revision (id or text hash) than the position map."""

    code: ClassVar[str] = "TEXT_REVISION_MISMATCH"

    def __init__(self) -> None:
        super().__init__("range belongs to another source revision")
