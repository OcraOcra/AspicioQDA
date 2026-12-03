"""In-memory Unicode-folded search view and KWIC engine for one source revision (Stage A10.1, UNICODE_CONTRACT §6).

Builds a derived, immutable per-revision search view over canonical text without ever modifying stored text (ADR-003):

- Folding applies ``str.casefold()`` when ``ignore_case=True``, followed by NFD decomposition and removal of Unicode
  nonspacing marks (``category == "Mn"``) when ``ignore_diacritics=True``.
- When ``ignore_diacritics=False``, no NFD normalization is applied (Option A: NFC and NFD remain distinct per
  UNICODE_CONTRACT §6 and ADR-003).
- Every folded code point records its exact canonical code-point span ``[_cp_start[k], _cp_end[k])`` in 32-bit unsigned
  arrays. Trailing ``Mn`` marks removed during diacritic folding are absorbed into the preceding canonical span so
  decomposed bases and stacked marks stay whole without splitting grapheme clusters.
- Matches that start or end strictly inside a 1-to-many folding expansion (such as U+00DF -> "ss", U+FB01 -> "fi",
  U+0130 -> "i\\u0307") are rejected rather than snapped or rounded (ADR-002).
- KWIC context windows are extracted only for materialized page hits via ``context_window_verified``, using the single
  digest verification performed when building the view.

Zero Qt, zero SQLite, zero regex imports (import-linter contracts), and content-free errors (PRIVACY_SECURITY P3).
"""

import unicodedata
from array import array
from dataclasses import dataclass
from typing import Final

from aspicioqda.domain.errors import ErrorCode, ValidationError
from aspicioqda.domain.ids import RevisionId
from aspicioqda.domain.offsets import CodePoint, CpRange
from aspicioqda.domain.search import SearchQuery, check_search_query
from aspicioqda.text.context import ContextSide, SplitStatus, context_window_verified
from aspicioqda.text.errors import RevisionMismatchError
from aspicioqda.text.graphemes import LOCATE_CAP
from aspicioqda.text.hashing import sha256_text

_MAX_ARRAY_CP: Final = 1 << 32


class FoldedRevisionView:
    """Immutable in-memory folded search view bound to one revision's canonical text (UNICODE_CONTRACT §6)."""

    __slots__ = (
        "_canonical_text",
        "_cp_end",
        "_cp_length",
        "_cp_start",
        "_folded_text",
        "_ignore_case",
        "_ignore_diacritics",
        "_revision_id",
        "_text_sha256",
    )

    _revision_id: RevisionId
    _text_sha256: str
    _cp_length: int
    _ignore_case: bool
    _ignore_diacritics: bool
    _canonical_text: str
    _folded_text: str
    _cp_start: array[int]
    _cp_end: array[int]

    def __init__(
        self,
        *,
        revision_id: RevisionId,
        text_sha256: str,
        cp_length: int,
        ignore_case: bool,
        ignore_diacritics: bool,
        canonical_text: str,
        folded_text: str,
        cp_start: array[int],
        cp_end: array[int],
    ) -> None:
        object.__setattr__(self, "_revision_id", revision_id)
        object.__setattr__(self, "_text_sha256", text_sha256)
        object.__setattr__(self, "_cp_length", cp_length)
        object.__setattr__(self, "_ignore_case", ignore_case)
        object.__setattr__(self, "_ignore_diacritics", ignore_diacritics)
        object.__setattr__(self, "_canonical_text", canonical_text)
        object.__setattr__(self, "_folded_text", folded_text)
        object.__setattr__(self, "_cp_start", cp_start)
        object.__setattr__(self, "_cp_end", cp_end)

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError("FoldedRevisionView is immutable")

    def __delattr__(self, name: str) -> None:
        raise AttributeError("FoldedRevisionView is immutable")

    @property
    def revision_id(self) -> RevisionId:
        return self._revision_id

    @property
    def text_sha256(self) -> str:
        return self._text_sha256

    @property
    def cp_length(self) -> int:
        return self._cp_length

    @property
    def ignore_case(self) -> bool:
        return self._ignore_case

    @property
    def ignore_diacritics(self) -> bool:
        return self._ignore_diacritics

    @property
    def canonical_text(self) -> str:
        return self._canonical_text

    @property
    def folded_text(self) -> str:
        return self._folded_text


@dataclass(frozen=True, slots=True)
class TextSearchHit:
    """One search match in a revision with its exact canonical anchor and bounded KWIC context."""

    anchor: CpRange
    matched_text: str
    before: ContextSide
    after: ContextSide
    start_split: SplitStatus
    end_split: SplitStatus


@dataclass(frozen=True, slots=True)
class RevisionSearchPage:
    """One page of materialized search hits within a single revision, plus the total hit count."""

    total_hits: int
    hits: tuple[TextSearchHit, ...]


def _fold_char(ch: str, *, ignore_case: bool, ignore_diacritics: bool) -> str:
    if ord(ch) < 128:
        return ch.lower() if ignore_case else ch
    step = ch.casefold() if ignore_case else ch
    if ignore_diacritics:
        return "".join(c for c in unicodedata.normalize("NFD", step) if unicodedata.category(c) != "Mn")
    return step


def _require_bool(value: object, name: str) -> None:
    if type(value) is not bool:
        raise TypeError(f"{name} must be a bool, not {type(value).__name__}")


def build_search_view(
    text: str,
    revision_id: RevisionId,
    *,
    expected_sha256: str | None = None,
    ignore_case: bool = True,
    ignore_diacritics: bool = True,
) -> FoldedRevisionView:
    """Build an immutable folded search view for one revision's canonical text.

    Verifies strict types, rejects lone surrogates, checks 32-bit array index bounds, computes ``sha256_text(text)``
    once, and raises ``RevisionMismatchError`` if ``expected_sha256`` does not match.
    """
    if type(text) is not str:
        raise TypeError(f"text must be a str, not {type(text).__name__}")
    if type(revision_id) is not str:
        raise TypeError(f"revision_id must be a RevisionId str, not {type(revision_id).__name__}")
    if expected_sha256 is not None and type(expected_sha256) is not str:
        raise TypeError(f"expected_sha256 must be a str or None, not {type(expected_sha256).__name__}")
    _require_bool(ignore_case, "ignore_case")
    _require_bool(ignore_diacritics, "ignore_diacritics")

    cp_length = len(text)
    if cp_length >= _MAX_ARRAY_CP:
        raise ValueError("text length exceeds 32-bit code-point index limit")

    try:
        digest = sha256_text(text)
    except UnicodeEncodeError:
        raise ValueError("text contains a lone surrogate code point; canonical text never does") from None

    if expected_sha256 is not None and digest != expected_sha256:
        raise RevisionMismatchError()

    if not ignore_case and not ignore_diacritics:
        cp_start = array("I", range(cp_length))
        cp_end = array("I", range(1, cp_length + 1))
        return FoldedRevisionView(
            revision_id=revision_id,
            text_sha256=digest,
            cp_length=cp_length,
            ignore_case=False,
            ignore_diacritics=False,
            canonical_text=text,
            folded_text=text,
            cp_start=cp_start,
            cp_end=cp_end,
        )

    cp_start = array("I")
    cp_end = array("I")
    chunks: list[str] = []
    append_chunk = chunks.append
    append_start = cp_start.append
    append_end = cp_end.append
    normalize = unicodedata.normalize
    category = unicodedata.category

    for i, ch in enumerate(text):
        if ord(ch) < 128:
            append_chunk(ch.lower() if ignore_case else ch)
            append_start(i)
            append_end(i + 1)
            continue

        step = ch.casefold() if ignore_case else ch
        if ignore_diacritics:
            step = "".join(c for c in normalize("NFD", step) if category(c) != "Mn")
            if not step:
                if category(ch) == "Mn" and cp_end and cp_end[-1] == i:
                    cp_end[-1] = i + 1
                continue

        end_cp = i + 1
        append_chunk(step)
        if len(step) == 1:
            append_start(i)
            append_end(end_cp)
        else:
            for _ in step:
                append_start(i)
                append_end(end_cp)

    return FoldedRevisionView(
        revision_id=revision_id,
        text_sha256=digest,
        cp_length=cp_length,
        ignore_case=ignore_case,
        ignore_diacritics=ignore_diacritics,
        canonical_text=text,
        folded_text="".join(chunks),
        cp_start=cp_start,
        cp_end=cp_end,
    )


def fold_query_text(query_text: str, *, ignore_case: bool, ignore_diacritics: bool) -> str:
    """Validate and fold a search query string with the exact pipeline used by ``build_search_view``.

    Raises ``ValidationError(INVALID_TEXT_VALUE, field="query", reason="folds_empty")`` if folding strips every code
    point (for example, a query consisting solely of combining marks when ``ignore_diacritics=True``).
    """
    check_search_query(query_text)
    _require_bool(ignore_case, "ignore_case")
    _require_bool(ignore_diacritics, "ignore_diacritics")

    if not ignore_case and not ignore_diacritics:
        folded = query_text
    else:
        folded = "".join(
            _fold_char(ch, ignore_case=ignore_case, ignore_diacritics=ignore_diacritics) for ch in query_text
        )

    if not folded:
        raise ValidationError(ErrorCode.INVALID_TEXT_VALUE, detail={"field": "query", "reason": "folds_empty"})
    return folded


def _is_word_cp(ch: str) -> bool:
    cat = unicodedata.category(ch)
    return cat[0] in ("L", "N", "M") or cat == "Pc"


def search_revision(
    view: FoldedRevisionView,
    query: SearchQuery,
    *,
    skip: int = 0,
    take: int | None = None,
    cap: int = LOCATE_CAP,
) -> RevisionSearchPage:
    """Search one folded revision view for non-overlapping matches of ``query`` and materialize the requested page.

    Always computes the exact ``total_hits`` across the revision. Context windows are computed only for hits falling
    within the requested ``[skip, skip + take)`` slice (zero windows when ``take == 0``).
    """
    if type(view) is not FoldedRevisionView:
        raise TypeError(f"view must be a FoldedRevisionView, not {type(view).__name__}")
    if type(query) is not SearchQuery:
        raise TypeError(f"query must be a SearchQuery, not {type(query).__name__}")
    if type(skip) is not int:
        raise TypeError(f"skip must be an int, not {type(skip).__name__}")
    if skip < 0:
        raise ValueError("skip must be a non-negative int")
    if take is not None:
        if type(take) is not int:
            raise TypeError(f"take must be an int or None, not {type(take).__name__}")
        if take < 0:
            raise ValueError("take must be a non-negative int")
    if type(cap) is not int:
        raise TypeError(f"cap must be an int, not {type(cap).__name__}")
    if cap < 1:
        raise ValueError("cap must be an int of at least 1")

    if view.ignore_case != query.ignore_case or view.ignore_diacritics != query.ignore_diacritics:
        raise ValidationError(
            ErrorCode.CONSTRAINT_VIOLATION,
            detail={"field": "view", "reason": "options_mismatch"},
        )

    needle = fold_query_text(query.text, ignore_case=query.ignore_case, ignore_diacritics=query.ignore_diacritics)
    needle_len = len(needle)

    folded = view.folded_text
    folded_len = len(folded)
    canonical = view.canonical_text
    canonical_len = view.cp_length
    cp_start = view._cp_start
    cp_end = view._cp_end
    whole_word = query.whole_word
    kwic_width = query.kwic_width
    revision_id = view.revision_id
    text_sha256 = view.text_sha256

    pos = 0
    total_hits = 0
    hits: list[TextSearchHit] = []

    while True:
        f_start = folded.find(needle, pos)
        if f_start == -1:
            break
        f_end = f_start + needle_len

        if (f_start > 0 and cp_start[f_start] == cp_start[f_start - 1]) or (
            f_end < folded_len and cp_start[f_end] == cp_start[f_end - 1]
        ):
            pos = f_start + 1
            continue

        c_start = cp_start[f_start]
        c_end = cp_end[f_end - 1]

        if whole_word:
            if _is_word_cp(canonical[c_start]) and c_start > 0 and _is_word_cp(canonical[c_start - 1]):
                pos = f_start + 1
                continue
            if _is_word_cp(canonical[c_end - 1]) and c_end < canonical_len and _is_word_cp(canonical[c_end]):
                pos = f_start + 1
                continue

        hit_index = total_hits
        total_hits += 1
        if take != 0 and hit_index >= skip and (take is None or len(hits) < take):
            anchor = CpRange(revision_id, text_sha256, CodePoint(c_start), CodePoint(c_end))
            window = context_window_verified(canonical, anchor, width=kwic_width, cap=cap)
            hits.append(
                TextSearchHit(
                    anchor=anchor,
                    matched_text=canonical[c_start:c_end],
                    before=window.before,
                    after=window.after,
                    start_split=window.start_split,
                    end_split=window.end_split,
                )
            )
        pos = f_end

    return RevisionSearchPage(total_hits=total_hits, hits=tuple(hits))
