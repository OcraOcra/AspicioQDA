"""Exact bounded context windows around a quotation (UNICODE_CONTRACT section 5, A9.3a).

A context window is the text just before and just after a quotation, widened outward to extended-grapheme-cluster
boundaries so that it never starts or ends inside a cluster. It is derived data for display. It never changes the
quotation: the anchor is carried unchanged and the window edges only extend outward.

No text of the document is segmented except the four bounded slices that ``graphemes.locate`` examines (at most
``3 * cap + 2`` units of work each, independent of the length of the text, of the width and of the quotation). Where
the budget does not determine an edge, the side is explicitly UNAVAILABLE and its text is empty; where it does not
determine whether a quotation end splits a cluster, the status is UNDETERMINED. Neither is ever rounded, snapped,
retried with a larger budget or guessed.

The bound counts segmentation work only. Verifying that the text is the anchor's revision reads the whole text once
(a hash), and the returned context strings are slices of at most ``width + cap`` code points each.
"""

import enum
from dataclasses import dataclass
from typing import Final

from aspicioqda.domain.offsets import CodePoint, CpRange
from aspicioqda.text.errors import PositionOutOfRangeError, RevisionMismatchError
from aspicioqda.text.graphemes import LOCATE_CAP, Located, locate
from aspicioqda.text.hashing import sha256_text

#: Code points of context requested on each side of a quotation (before widening to cluster boundaries).
CONTEXT_WIDTH: Final = 160


class SideStatus(enum.Enum):
    """Whether one side of a window could be determined exactly within the search budget."""

    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"


class SplitStatus(enum.Enum):
    """Whether one end of a quotation falls inside a grapheme cluster. UNDETERMINED is neither of the others."""

    NOT_SPLIT = "not_split"
    SPLIT = "split"
    UNDETERMINED = "undetermined"


@dataclass(frozen=True, slots=True)
class ContextSide:
    """One side of a window: the exact text from the edge to the quotation, or nothing and UNAVAILABLE.

    ``edge`` is the cluster boundary the side extends to (``None`` exactly when UNAVAILABLE). ``text`` is
    ``text[edge:start]`` for the side before the quotation and ``text[end:edge]`` for the side after it.
    """

    status: SideStatus
    edge: CodePoint | None
    text: str


@dataclass(frozen=True, slots=True)
class ContextWindow:
    """A quotation anchor with its bounded context. ``anchor`` is exactly the range that was passed in.

    ``work`` is the segmentation work performed (predicate evaluations plus code points segmented); it is at most
    ``4 * (3 * cap + 2)``.
    """

    anchor: CpRange
    width: int
    cap: int
    before: ContextSide
    after: ContextSide
    start_split: SplitStatus
    end_split: SplitStatus
    work: int


def _require_window_params(width: int, cap: int) -> None:
    if type(width) is not int or width < 0:
        raise ValueError("width must be a non-negative int")
    if type(cap) is not int or cap < 1:
        raise ValueError("cap must be an int of at least 1")


def context_window_verified(
    text: str, anchor: CpRange, width: int = CONTEXT_WIDTH, cap: int = LOCATE_CAP
) -> ContextWindow:
    """The bounded context of ``anchor`` in ``text``, assuming ``sha256_text(text) == anchor.text_sha256``.

    For callers that have already verified the revision digest once (such as ``text.search.build_search_view``).
    Still enforces ``width``, ``cap``, and anchor bounds checks before grapheme-aligned extraction.
    """
    _require_window_params(width, cap)
    length = len(text)
    if anchor.end > length:
        raise PositionOutOfRangeError(anchor.end, length, "code-point")

    calls: dict[int, Located] = {}

    def located(position: int) -> Located:
        found = calls.get(position)
        if found is None:
            found = calls[position] = locate(text, position, cap)
        return found

    low = max(0, anchor.start - width)
    high = min(length, anchor.end + width)
    left = CodePoint(0) if low == 0 else located(low).previous
    right = CodePoint(length) if high == length else located(high).next
    before = ContextSide(SideStatus.AVAILABLE, left, text[left : anchor.start]) if left is not None else _UNAVAILABLE
    after = ContextSide(SideStatus.AVAILABLE, right, text[anchor.end : right]) if right is not None else _UNAVAILABLE
    start_split = _split_status(anchor.start, located(anchor.start))
    end_split = _split_status(anchor.end, located(anchor.end))
    return ContextWindow(
        anchor, width, cap, before, after, start_split, end_split, sum(found.work for found in calls.values())
    )


def context_window(text: str, anchor: CpRange, width: int = CONTEXT_WIDTH, cap: int = LOCATE_CAP) -> ContextWindow:
    """The bounded context of ``anchor`` in ``text``, which must be the text of the anchor's revision.

    Raises ``RevisionMismatchError`` if the text does not hash to ``anchor.text_sha256`` and
    ``PositionOutOfRangeError`` if the anchor does not lie within the text.
    """
    _require_window_params(width, cap)
    if sha256_text(text) != anchor.text_sha256:
        raise RevisionMismatchError()
    return context_window_verified(text, anchor, width=width, cap=cap)


_UNAVAILABLE: Final = ContextSide(SideStatus.UNAVAILABLE, None, "")


def _split_status(position: int, found: Located) -> SplitStatus:
    if found.previous is None:
        return SplitStatus.UNDETERMINED
    return SplitStatus.NOT_SPLIT if found.previous == position else SplitStatus.SPLIT
