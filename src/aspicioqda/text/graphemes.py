"""Extended grapheme clusters (UAX #29) of one source revision (UNICODE_CONTRACT §5).

Used only to flag ranges whose boundaries fall inside a cluster, and later for context-window edges and cluster-based
exports. Never persisted in anchors, and a range is never moved to a cluster boundary: it is stored exactly and flagged.

The segmenter is the pinned ``regex`` package (ADR-001); this module is the only place that imports it. ``regex`` does
not report its Unicode version at run time; the value below is the one its package documentation declares for the
pinned release, and a test ties it to the installed version. It differs from CPython's ``unicodedata`` version
(``aspicioqda.text.canonical.UNICODE_DATA_VERSION``), which is used for ``nfc_stable`` only.

Observed behaviour of the pinned build (A9.3a evidence, UNICODE_CONTRACT section 5): ``\\X`` uses Unicode 18.0.0
property data, but rule GB9c still has its UAX #29 revision 47 (Unicode 17) form, which requires a preceding Indic
consonant. Of the 853 cases in GraphemeBreakTest-18.0.0, 10 differ and all are GB9c; the 766 cases of
GraphemeBreakTest-17.0.0 all agree. The library is therefore not claimed to implement Unicode 18 UAX #29 in full.
The bounded locator below does not depend on which GB9c form is implemented.

``locate`` finds the exact cluster boundaries around one position without segmenting the whole text. It restarts
segmentation at a *safe* position, one whose boundary and whose independence from everything on its left are known
from the grapheme-break rules themselves (see ``is_safe_restart``).
"""

import re
from bisect import bisect_left, bisect_right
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
#: It describes the property data. Rule GB9c has its Unicode 17 form in this build (see the module docstring).
GRAPHEME_UNICODE_VERSION: Final = "18.0.0"

#: Production search budget of ``locate``, in code points on each side of the position (A9.3a, decision D2).
LOCATE_CAP: Final = 1024

_CLUSTER: Final[regex.Pattern[str]] = regex.compile(r"\X")
_PREPEND: Final[regex.Pattern[str]] = regex.compile(r"\p{Grapheme_Cluster_Break=Prepend}")
_LONE_SURROGATE: Final = re.compile("[\ud800-\udfff]")
#: The restricted SAFE alphabet: printable ASCII U+0020..U+007E, LF and TAB. Nothing else qualifies as a restart.
_SAFE_ALPHABET: Final = frozenset(chr(c) for c in range(0x20, 0x7F)) | {"\n", "\t"}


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


# --- bounded boundary location (A9.3a) -----------------------------------------------------------------------------


def is_safe_restart(text: str, position: int) -> bool:
    """Whether segmentation of ``text`` may restart at code-point ``position`` and yield exact boundaries after it.

    True when ``position`` is 0 or ``len(text)``, or when ``text[position]`` is in the SAFE alphabet (printable ASCII,
    LF, TAB) and neither exclusion applies:

    * ``text[position - 1]`` is ``GCB=Prepend`` and ``text[position]`` is not LF or TAB (GB9b ``Prepend x Any``; GB5
      keeps a break before LF and TAB);
    * ``text[position - 1]`` is CR and ``text[position]`` is LF (GB3).

    No SAFE character is Extend, ZWJ, SpacingMark, Regional Indicator, Hangul, Extended_Pictographic or any InCB value,
    so no GB9, GB9a, GB9c, GB11, GB12 or GB13 chain can cross the position (the A9.3a evidence records the exhaustive
    check against the pinned build). The ``GCB=Prepend`` property comes from the same ``regex`` build as ``\\X``.
    """
    if position == 0 or position == len(text):
        return True
    current = text[position]
    if current not in _SAFE_ALPHABET:
        return False
    previous = text[position - 1]
    if current == "\n" and previous == "\r":
        return False
    return current in ("\n", "\t") or _PREPEND.fullmatch(previous) is None


@dataclass(frozen=True, slots=True)
class Located:
    """The exact cluster boundaries around one position, or explicit ``None`` where they are not determinable.

    ``previous`` is the greatest boundary ``<= position`` and ``next`` the least boundary ``>= position`` (both equal
    the position when it is a boundary). Both are ``None`` when no safe restart exists within the budget; ``next`` alone
    is ``None`` when no boundary lies within the forward budget. ``restart`` is the safe position segmentation began at.

    ``predicate_evaluations`` and ``segmented_code_points`` are the deterministic work of the call; ``work`` is their
    sum, at most ``3 * cap + 2``.
    """

    previous: CodePoint | None
    next: CodePoint | None
    restart: CodePoint | None
    predicate_evaluations: int
    segmented_code_points: int

    @property
    def work(self) -> int:
        return self.predicate_evaluations + self.segmented_code_points


def locate(text: str, position: int, cap: int = LOCATE_CAP) -> Located:
    """Exact grapheme boundaries around ``position`` in at most ``3 * cap + 2`` units of work (independent of length).

    Searches backward from ``position`` for at most ``cap`` code points for a safe restart, then segments only the
    slice ``text[restart : min(len(text), position + cap + 1)]``. A slice is used so that the start of text really
    is the restart. The artificial end of the slice is never reported as a boundary unless it is the end of ``text``.
    Nothing is guessed: if the budget does not determine a value, it is ``None``.
    """
    _require_cap(cap)
    length = len(text)
    _require_text_position(position, length)
    lowest = max(0, position - cap)
    restart = position
    evaluations = 1
    while not is_safe_restart(text, restart):
        restart -= 1
        if restart < lowest:
            return Located(None, None, None, evaluations, 0)
        evaluations += 1
    limit = min(length, position + cap + 1)
    chunk = text[restart:limit]
    if _LONE_SURROGATE.search(chunk):
        raise ValueError("text contains a lone surrogate code point; canonical text never does")
    found = [restart]
    found.extend(restart + m.end() for m in _CLUSTER.finditer(chunk))
    if limit != length and found[-1] == limit:
        found.pop()  # the end of the slice is artificial, not a boundary of the text
    at_or_before = bisect_right(found, position)
    at_or_after = bisect_left(found, position)
    return Located(
        CodePoint(found[at_or_before - 1]),
        CodePoint(found[at_or_after]) if at_or_after < len(found) else None,
        CodePoint(restart),
        evaluations,
        len(chunk),
    )


def _require_cap(cap: int) -> None:
    if type(cap) is not int:
        raise TypeError(f"cap must be an int, not {type(cap).__name__}")
    if cap < 1:
        raise ValueError("cap must be at least 1")


def _require_text_position(position: int, length: int) -> None:
    if type(position) is not int:  # NewType values are plain ints; bool is rejected
        raise TypeError(f"code-point position must be an int, not {type(position).__name__}")
    if not 0 <= position <= length:
        raise PositionOutOfRangeError(position, length, "code-point")
