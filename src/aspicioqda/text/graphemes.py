"""Extended grapheme clusters (UAX #29) of one source revision (UNICODE_CONTRACT §5).

Used only to flag ranges whose boundaries fall inside a cluster, and later for context-window edges and cluster-based
exports. Never persisted in anchors, and a range is never moved to a cluster boundary: it is stored exactly and flagged.

The segmenter is the pinned ``regex`` package (ADR-001); this module is the only place that imports it. ``regex`` does
not report its Unicode version at run time; the value below is the one its package documentation declares for the
pinned release, and a test ties it to the installed version. It differs from CPython's ``unicodedata`` version
(``aspicioqda.text.canonical.UNICODE_DATA_VERSION``), which is used for ``nfc_stable`` only.
"""

import re
from bisect import bisect_right
from dataclasses import dataclass
from typing import Final

import regex

from aspicioqda.domain.ids import RevisionId
from aspicioqda.domain.offsets import CodePoint, CpRange
from aspicioqda.text.errors import PositionOutOfRangeError, RevisionMismatchError
from aspicioqda.text.hashing import sha256_text

GRAPHEME_LIBRARY_VERSION: Final = "2026.9.29"
GRAPHEME_LIBRARY: Final = f"regex {GRAPHEME_LIBRARY_VERSION}"
#: Declared in the README of regex 2026.9.29 ("This module supports Unicode 18.0.0"); not readable at run time.
GRAPHEME_UNICODE_VERSION: Final = "18.0.0"

_CLUSTER: Final[regex.Pattern[str]] = regex.compile(r"\X")
_LONE_SURROGATE: Final = re.compile("[\ud800-\udfff]")


@dataclass(frozen=True, slots=True)
class SplitBoundary:
    """A range boundary that falls strictly inside the cluster ``[cluster_start, cluster_end)``."""

    position: CodePoint
    cluster_start: CodePoint
    cluster_end: CodePoint


@dataclass(frozen=True, slots=True)
class SplitCheck:
    """Which ends of a range, if any, split a grapheme cluster. The range itself is unchanged."""

    start: SplitBoundary | None
    end: SplitBoundary | None

    @property
    def is_split(self) -> bool:
        return self.start is not None or self.end is not None


class GraphemeBoundaries:
    """Immutable cluster boundaries of one revision's canonical text (identified by revision id and text hash).

    ``boundaries`` holds every boundary in code points, sorted, always including 0 and the text length; empty text
    has the single boundary 0.
    """

    __slots__ = ("boundaries", "cp_length", "revision_id", "text_sha256")

    revision_id: RevisionId
    text_sha256: str
    cp_length: int
    boundaries: tuple[CodePoint, ...]

    def __init__(self, text: str, revision_id: RevisionId) -> None:
        if _LONE_SURROGATE.search(text):
            raise ValueError("text contains a lone surrogate code point; canonical text never does")
        ends = (CodePoint(m.end()) for m in _CLUSTER.finditer(text))
        object.__setattr__(self, "revision_id", revision_id)
        object.__setattr__(self, "text_sha256", sha256_text(text))
        object.__setattr__(self, "cp_length", len(text))
        object.__setattr__(self, "boundaries", (CodePoint(0), *ends))

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError("GraphemeBoundaries is immutable")

    @property
    def cluster_count(self) -> int:
        return len(self.boundaries) - 1

    def is_boundary(self, position: CodePoint) -> bool:
        """Whether code-point position ``0 <= position <= cp_length`` lies between two clusters."""
        self._require_position(position)
        index = bisect_right(self.boundaries, position)
        return self.boundaries[index - 1] == position

    def check_split(self, rng: CpRange) -> SplitCheck:
        """Report the ends of an anchor of this revision that fall inside a cluster (TR-OFF-007)."""
        if rng.revision_id != self.revision_id or rng.text_sha256 != self.text_sha256:
            raise RevisionMismatchError()
        return SplitCheck(self._split_at(rng.start), self._split_at(rng.end))

    def _split_at(self, position: CodePoint) -> SplitBoundary | None:
        self._require_position(position)
        index = bisect_right(self.boundaries, position)
        if self.boundaries[index - 1] == position:
            return None
        return SplitBoundary(position, self.boundaries[index - 1], self.boundaries[index])

    def _require_position(self, position: CodePoint) -> None:
        if type(position) is not int:  # NewType values are plain ints; bool is rejected
            raise TypeError(f"code-point position must be an int, not {type(position).__name__}")
        if not 0 <= position <= self.cp_length:
            raise PositionOutOfRangeError(position, self.cp_length, "code-point")
