"""Code-point <-> UTF-16 position mapping for one source revision (UNICODE_CONTRACT §3).

UI toolkits index text in UTF-16 code units; stored anchors use code points. Per revision, the code-point indices
of astral characters (above U+FFFF, two UTF-16 units each) are kept sorted, and conversions count the astral
characters before a position by binary search. A UTF-16 position between the two units of a surrogate pair is a
programming error: it is rejected, never rounded.
"""

import re
from bisect import bisect_left
from typing import Final

from aspicioqda.domain.ids import RevisionId
from aspicioqda.domain.offsets import CodePoint, CpRange, U16Range, Utf16Unit
from aspicioqda.text.errors import PositionOutOfRangeError, RevisionMismatchError, SurrogateInteriorError
from aspicioqda.text.hashing import sha256_text

_ASTRAL: Final = re.compile("[\U00010000-\U0010ffff]")
_LONE_SURROGATE: Final = re.compile("[\ud800-\udfff]")


def _require_int(value: int, unit: str) -> None:
    if type(value) is not int:  # NewType values are plain ints; bool is rejected
        raise TypeError(f"{unit} position must be an int, not {type(value).__name__}")


class PositionMap:
    """Immutable position map bound to one revision's canonical text (identified by revision id and text hash)."""

    __slots__ = ("_astral_cp", "_astral_u16", "cp_length", "revision_id", "text_sha256", "u16_length")

    revision_id: RevisionId
    text_sha256: str
    cp_length: int
    u16_length: int
    _astral_cp: tuple[int, ...]
    _astral_u16: tuple[int, ...]

    def __init__(self, text: str, revision_id: RevisionId) -> None:
        if _LONE_SURROGATE.search(text):
            raise ValueError("text contains a lone surrogate code point; canonical text never does")
        astral = tuple(m.start() for m in _ASTRAL.finditer(text))
        object.__setattr__(self, "revision_id", revision_id)
        object.__setattr__(self, "text_sha256", sha256_text(text))
        object.__setattr__(self, "cp_length", len(text))
        object.__setattr__(self, "u16_length", len(text) + len(astral))
        object.__setattr__(self, "_astral_cp", astral)
        # UTF-16 index of each astral character's high surrogate.
        object.__setattr__(self, "_astral_u16", tuple(cp + i for i, cp in enumerate(astral)))

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError("PositionMap is immutable")

    # --- single positions --------------------------------------------------------------------------------------

    def to_u16(self, position: CodePoint) -> Utf16Unit:
        """UTF-16 position of a code-point boundary ``0 <= position <= cp_length``."""
        _require_int(position, "code-point")
        if not 0 <= position <= self.cp_length:
            raise PositionOutOfRangeError(position, self.cp_length, "code-point")
        return Utf16Unit(position + bisect_left(self._astral_cp, position))

    def to_cp(self, position: Utf16Unit) -> CodePoint:
        """Code-point position of a UTF-16 boundary ``0 <= position <= u16_length``; surrogate interiors raise."""
        _require_int(position, "UTF-16")
        if not 0 <= position <= self.u16_length:
            raise PositionOutOfRangeError(position, self.u16_length, "UTF-16")
        before = bisect_left(self._astral_u16, position)
        if before and self._astral_u16[before - 1] + 1 == position:
            raise SurrogateInteriorError(position)
        return CodePoint(position - before)

    # --- ranges ------------------------------------------------------------------------------------------------

    def range_to_u16(self, rng: CpRange) -> U16Range:
        """The widget selection for a stored anchor. The anchor must belong to this revision (id and text hash)."""
        if rng.revision_id != self.revision_id or rng.text_sha256 != self.text_sha256:
            raise RevisionMismatchError()
        return U16Range(self.revision_id, self.to_u16(rng.start), self.to_u16(rng.end))

    def range_to_cp(self, rng: U16Range) -> CpRange:
        """The stored anchor for a widget selection of this revision.

        An empty selection raises ``InvalidRangeError`` (an anchor is never empty).
        """
        if rng.revision_id != self.revision_id:
            raise RevisionMismatchError()
        return CpRange(self.revision_id, self.text_sha256, self.to_cp(rng.start), self.to_cp(rng.end))
