"""A9.3a: exact bounded Unicode context windows (``text/graphemes.py`` ``locate`` and ``text/context.py``).

Every expectation is checked against an independent oracle: the full ``GraphemeBoundaries`` segmentation of the whole
text, and a pair-based safe-restart oracle that does not use the production predicate's property lookups. Full
segmentation appears only here, never in the production bounded locator. Hypothesis runs are reproducible: each test
carries an explicit seed (9301 to 9307) and no example database, so a failure is repeatable and the counterexample is
printed.
"""

from bisect import bisect_left, bisect_right
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import regex
from hypothesis import given, seed, settings
from hypothesis import strategies as st

from aspicioqda.domain.ids import RevisionId, new_id
from aspicioqda.domain.offsets import CodePoint, CpRange
from aspicioqda.text import context as context_module
from aspicioqda.text import graphemes
from aspicioqda.text.canonical import canonicalize
from aspicioqda.text.context import CONTEXT_WIDTH, ContextWindow, SideStatus, SplitStatus, context_window
from aspicioqda.text.errors import PositionOutOfRangeError, RevisionMismatchError
from aspicioqda.text.graphemes import LOCATE_CAP, GraphemeBoundaries, Located, is_safe_restart, locate
from aspicioqda.text.hashing import sha256_text
from aspicioqda.text.limits import TextLimits

REV = RevisionId(new_id())
FIXTURES = Path(__file__).resolve().parents[2] / "docs" / "research-baseline" / "harness" / "fixtures"
SAFE_ALPHABET = frozenset(chr(c) for c in range(0x20, 0x7F)) | {"\n", "\t"}
_X = regex.compile(r"\X")
FAMILY = "\U0001f468\u200d\U0001f469\u200d\U0001f467"


# --- independent oracles --------------------------------------------------------------------------------------------


def graph(text: str) -> GraphemeBoundaries:
    return GraphemeBoundaries(text, REV)


def full_boundaries(text: str) -> tuple[int, ...]:
    return graph(text).boundaries


def pair_breaks(previous: str, current: str) -> bool:
    """Whether ``\\X`` breaks between two characters when they are segmented on their own."""
    match = _X.match(previous + current)
    assert match is not None
    return match.end() == 1


def oracle_safe(text: str, position: int) -> bool:
    """The safe-restart predicate through pair segmentation: proven equal to the property form (exhaustive test)."""
    if position in (0, len(text)):
        return True
    return text[position] in SAFE_ALPHABET and pair_breaks(text[position - 1], text[position])


def oracle_locate(text: str, bounds: tuple[int, ...], q: int, cap: int) -> tuple[int | None, int | None, int | None]:
    """(previous, next, restart) from the full segmentation, applying the stated budget rules only."""
    length = len(text)
    restart = next((p for p in range(q, max(0, q - cap) - 1, -1) if oracle_safe(text, p)), None)
    if restart is None:
        return None, None, None
    previous = bounds[bisect_right(bounds, q) - 1]
    following = bounds[bisect_left(bounds, q)]
    limit = min(length, q + cap + 1)
    kept = following < limit or limit == length
    return previous, following if kept else None, restart


def anchor_of(text: str, start: int, end: int) -> CpRange:
    return CpRange(REV, sha256_text(text), CodePoint(start), CodePoint(end))


def check_locate(text: str, q: int, cap: int, bounds: tuple[int, ...] | None = None) -> Located:
    got = locate(text, q, cap)
    expected = oracle_locate(text, bounds if bounds is not None else full_boundaries(text), q, cap)
    assert (got.previous, got.next, got.restart) == expected, (text, q, cap)
    assert got.work <= 3 * cap + 2
    return got


def check_window(
    text: str, start: int, end: int, width: int, cap: int, oracle: GraphemeBoundaries | None = None
) -> None:
    """The whole contract of one window against the full-segmentation oracle (``GraphemeBoundaries``)."""
    oracle = oracle if oracle is not None else graph(text)
    bounds = oracle.boundaries
    length = len(text)
    anchor = anchor_of(text, start, end)
    window = context_window(text, anchor, width, cap)
    assert window.anchor == anchor and window.anchor is anchor  # the quotation is never changed
    assert (window.width, window.cap) == (width, cap)
    low, high = max(0, start - width), min(length, end + width)
    exp_left = 0 if low == 0 else oracle_locate(text, bounds, low, cap)[0]
    exp_right = length if high == length else oracle_locate(text, bounds, high, cap)[1]
    # left side
    if exp_left is None:
        assert (window.before.status, window.before.edge, window.before.text) == (SideStatus.UNAVAILABLE, None, "")
    else:
        assert window.before.status is SideStatus.AVAILABLE and window.before.edge == exp_left
        assert exp_left in bounds and exp_left <= low <= start  # an exact boundary, outward only
        assert window.before.text == text[exp_left:start]
        assert start - exp_left <= width + cap
    # right side
    if exp_right is None:
        assert (window.after.status, window.after.edge, window.after.text) == (SideStatus.UNAVAILABLE, None, "")
    else:
        assert window.after.status is SideStatus.AVAILABLE and window.after.edge == exp_right
        assert exp_right in bounds and exp_right >= high >= end
        assert window.after.text == text[end:exp_right]
        assert exp_right - end <= width + cap
    # split status per end: tri-state, equal to the full check whenever determined
    full = oracle.check_split(anchor)
    for status, position, split in ((window.start_split, start, full.start), (window.end_split, end, full.end)):
        previous = oracle_locate(text, bounds, position, cap)[0]
        if previous is None:
            assert status is SplitStatus.UNDETERMINED
        else:
            assert status is (SplitStatus.NOT_SPLIT if split is None else SplitStatus.SPLIT)
    assert window.work <= 4 * (3 * cap + 2)


# --- the safe-restart predicate -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "position", "expected"),
    [
        pytest.param("abc", 0, True, id="start of text"),
        pytest.param("abc", 3, True, id="end of text"),
        pytest.param("", 0, True, id="empty text"),
        pytest.param("ab", 1, True, id="printable ASCII after printable ASCII"),
        pytest.param("a\nb", 1, True, id="LF"),
        pytest.param("a\tb", 1, True, id="TAB"),
        pytest.param("a\u00e9b", 1, False, id="non-ASCII character is never SAFE"),
        pytest.param("a\u0301", 1, False, id="combining mark is never SAFE"),
        pytest.param("\u0600a", 1, False, id="Prepend before printable ASCII"),
        pytest.param("\u0605 ", 1, False, id="Prepend before a space"),
        pytest.param("\u0600\n", 1, True, id="Prepend before LF (GB5)"),
        pytest.param("\u0600\t", 1, True, id="Prepend before TAB (GB5)"),
        pytest.param("\r\n", 1, False, id="CR LF (GB3), defensive: canonical text has no CR"),
        pytest.param("\ra", 1, True, id="CR before printable ASCII"),
        pytest.param(" \u0301", 1, False, id="a mark on a space: the mark is not SAFE"),
        pytest.param(" \u0301a", 2, True, id="ASCII after a mark on a space: the mark is Extend, not Prepend"),
        pytest.param("\u00a0a", 1, True, id="NBSP before ASCII"),
        pytest.param("\u2028a", 1, True, id="U+2028 before ASCII"),
        pytest.param("\u2029a", 1, True, id="U+2029 before ASCII"),
        pytest.param("\ufeffa", 1, True, id="U+FEFF before ASCII"),
        pytest.param("a\u0915\u094d\u0915", 2, False, id="GB9c counterexample: virama is not SAFE"),
        pytest.param("\U0001f468\u200d\U0001f468", 2, False, id="GB11 counterexample: the second emoji is not SAFE"),
        pytest.param("\U0001f1e6\U0001f1e8\U0001f1e6", 2, False, id="GB12/13 counterexample: RI is not SAFE"),
    ],
)
def test_safe_restart_predicate_cases(text: str, position: int, expected: bool) -> None:
    assert is_safe_restart(text, position) is expected
    assert oracle_safe(text, position) is (expected if text and position < len(text) else True)


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("\u0915\u094d\u0915", id="GB9c: virama makes a conjunct, but the pair test says break"),
        pytest.param("\u0915\u1cf5\u0915", id="GB9c with Unicode 18 data: U+1CF5 linker"),
        pytest.param("\U0001f468\u200d\U0001f468", id="GB11: ZWJ chain, the pair test says break"),
        pytest.param("\U0001f1e6\U0001f1e8\U0001f1e6", id="GB12/13: RI parity, the pair test says no break"),
    ],
)
@pytest.mark.parametrize("cap", [1, 3, 8])
def test_pair_test_counterexamples_never_produce_a_wrong_window(text: str, cap: int) -> None:
    """``safe(2)`` is False and windows whose edge falls at 2 still equal the full segmentation."""
    assert not is_safe_restart(text, 2)
    assert not is_safe_restart("xx" + text, 4)
    for q in range(len(text) + 1):
        check_locate(text, q, cap)
    check_window(text + "xyz", 3, 4, 1, cap)  # low edge at 2
    check_window(text + "xyz", 0, 1, 1, cap)  # high edge at 2
    check_window("xy" + text + "xyz", 5, 6, 3, cap)


def test_prepend_before_safe_characters_places_edges_exactly() -> None:
    for text in ("\u0600ab", "\u0605 b", "\u0600\nb", "\u0600\tb", "ab\u0600c"):
        for q in range(len(text) + 1):
            for cap in (1, 2, 4):
                check_locate(text, q, cap)
    assert locate("\u0600\nb", 1, 4).previous == 1  # LF after a Prepend is a boundary (GB5)
    assert locate("\u0600\tb", 1, 4).previous == 1  # so is TAB
    assert locate("\u0600ab", 1, 4).previous == 0  # printable ASCII after a Prepend is joined to it (GB9b)
    assert locate("\u0605 b", 1, 4).previous == 0


# --- exhaustive and property evidence for the SAFE alphabet ---------------------------------------------------------


def test_every_safe_character_has_a_trivial_grapheme_property() -> None:
    other = regex.compile(r"\p{GCB=Other}|\p{GCB=LF}|\p{GCB=Control}")
    nontrivial = regex.compile(
        r"\p{Extended_Pictographic}|\p{InCB=Linker}|\p{InCB=Consonant}|\p{InCB=Extend}|\p{GCB=Regional_Indicator}"
        r"|\p{GCB=Extend}|\p{GCB=ZWJ}|\p{GCB=SpacingMark}|\p{GCB=Prepend}|\p{GCB=CR}|\p{GCB=L}|\p{GCB=V}|\p{GCB=T}"
        r"|\p{GCB=LV}|\p{GCB=LVT}"
    )
    assert len(SAFE_ALPHABET) == 97
    for char in sorted(SAFE_ALPHABET):
        assert other.fullmatch(char) is not None, hex(ord(char))
        assert nontrivial.fullmatch(char) is None, hex(ord(char))


@pytest.mark.large
def test_exhaustive_pair_segmentation_equals_the_predicate() -> None:
    """Every non-surrogate code point followed by 'a', LF or TAB: the pair's break equals the property predicate."""
    mismatches = []
    for cp in range(0x110000):
        if 0xD800 <= cp <= 0xDFFF:
            continue
        previous = chr(cp)
        for current in ("a", "\n", "\t"):
            if is_safe_restart(previous + current, 1) != pair_breaks(previous, current):
                mismatches.append((hex(cp), repr(current)))
    assert mismatches == []


# --- locate: thresholds, unbounded clusters, truncation -------------------------------------------------------------


def test_safe_point_at_distance_cap_is_found_and_at_cap_plus_one_is_not() -> None:
    cap = 5
    # 'a' followed by marks: the only safe points are 0 (start of text) and the final 'b'.
    text = "a" + "\u0301" * 20 + "b"  # safe at 0; 'b' at 21 is ASCII but its left is a mark, which is not Prepend: safe
    found = check_locate(text, 5, cap)  # distance 5 to 0
    assert (found.previous, found.restart) == (0, 0)
    assert locate(text, 6, cap) == Located(None, None, None, cap + 1, 0)  # distance 6 > cap: unavailable
    assert check_locate(text, 21, cap).previous == 21  # 'b' is safe at distance 0


def test_forward_boundary_at_q_plus_cap_is_found_and_at_cap_plus_one_is_not() -> None:
    cap = 4
    # q = 1 sits inside the cluster [0, k + 1); the safe restart is 0 at distance 1.
    for marks, expected in ((cap - 1, cap), (cap, cap + 1), (cap + 1, None)):
        text = "a" + "\u0301" * marks + "bc"
        got = check_locate(text, 1, cap)
        assert got.previous == 0 and got.next == expected, marks  # q + cap is found, q + cap + 1 is not (unless n)


def test_end_of_text_at_q_plus_cap_plus_one_is_found_and_beyond_is_not() -> None:
    cap = 4
    # "a" plus k marks is one cluster ending at n = k + 1; q = 1 so the forward limit is q + cap + 1 = cap + 2.
    for marks, expected in ((cap, cap + 1), (cap + 1, cap + 2), (cap + 2, None)):
        text = "a" + "\u0301" * marks
        got = check_locate(text, 1, cap)
        assert got.previous == 0 and got.next == expected, marks


@pytest.mark.parametrize(
    ("name", "text", "deep"),
    [
        pytest.param("marks", "a" + "\u0301" * 40 + "b", 20, id="a followed by far more than cap marks"),
        pytest.param("jamo", "\u1100" * 2000, 1000, id="2000 L jamo"),
        pytest.param("zwj", "\U0001f468\u200d" * 40, 30, id="ZWJ chain"),
        pytest.param("ri", "\U0001f1e6" * 2000, 1000, id="2000 regional indicators"),
        pytest.param("cjk", "\u4e00" * 2000, 1000, id="CJK run without ASCII"),
    ],
)
def test_unbounded_clusters_are_unavailable_deep_inside_and_exact_near_the_ends(
    name: str, text: str, deep: int
) -> None:
    cap = 8
    oracle = graph(text)
    bounds = oracle.boundaries
    found = check_locate(text, deep, cap, bounds)
    assert found.previous is None and found.next is None  # explicit unavailable, never a parity or fixed-point guess
    assert check_locate(text, 0, cap, bounds).previous == 0  # within cap of the start: available
    assert check_locate(text, len(text), cap, bounds).previous == len(text)
    window = context_window(text, anchor_of(text, deep, deep + 1), 2, cap)
    assert window.before.status is SideStatus.UNAVAILABLE and window.after.status is SideStatus.UNAVAILABLE
    assert window.start_split is SplitStatus.UNDETERMINED and window.end_split is SplitStatus.UNDETERMINED
    assert (window.anchor.start, window.anchor.end) == (deep, deep + 1)  # the quotation is preserved exactly
    check_window(text, deep, deep + 1, 2, cap, oracle)


def test_artificial_slice_endpoints_are_never_boundaries() -> None:
    texts = (
        "ab" + "e\u0301" + "cdef",  # a slice may end between e and U+0301
        "ab" + "\U0001f468\u200d\U0001f469" + "cdef",  # between ZWJ and an ExtPict character
        "ab" + "\u0915\u094d\u0937" + "cdef",
        "ab" + "\U0001f1e6\U0001f1e8\U0001f1e6" + "cdef",
    )
    for text in texts:
        bounds = full_boundaries(text)
        for cap in (1, 2, 3, 4):
            for q in range(len(text) + 1):
                check_locate(text, q, cap, bounds)
    # q = 0, cap = 1: the slice is "e" plus its mark and ends at a real cluster end that is not the end of the text
    cut = locate("e\u0301x", 0, 1)
    assert (cut.previous, cut.next) == (0, 0)
    # a slice that would end between ZWJ and the next pictograph does not report that cut as a boundary
    joined = locate("a\U0001f468\u200d\U0001f469b", 1, 1)  # q = 1, limit = 3: slice = 'a', man, ZWJ
    assert (joined.previous, joined.next) == (1, 1)
    inside = locate("a\U0001f468\u200d\U0001f469b", 2, 1)  # q = 2 is inside the cluster; limit = 4
    assert inside.previous is None  # no safe point within cap = 1 of position 2: positions 2 and 1 are not SAFE


def test_locate_counts_work_and_is_independent_of_the_text_length() -> None:
    cap = 16
    small = "x" * 10
    large = "x" * 200_000
    assert locate(small, 5, cap).work <= 3 * cap + 2
    # no safe point on the left: evaluations are cap + 1 and nothing is segmented
    stuck = "a" + "\u0301" * 100
    assert locate(stuck, 50, cap) == Located(None, None, None, cap + 1, 0)
    # a safe point is the position itself: one evaluation, a slice of at most cap + 1 code points
    found = locate(large, 100_000, cap)
    assert (found.predicate_evaluations, found.segmented_code_points) == (1, cap + 1)
    assert locate(small, 5, cap).work < locate(large, 100_000, cap).work <= 3 * cap + 2
    # the worst case reaches the bound exactly: a safe point at distance cap and a full 2 * cap + 1 slice
    worst = locate("a" + "\u0301" * 60, 16, cap)
    assert (worst.predicate_evaluations, worst.segmented_code_points) == (cap + 1, 2 * cap + 1)
    assert worst.work == 3 * cap + 2 and worst.restart == 0


def test_locate_rejects_bad_arguments() -> None:
    with pytest.raises(PositionOutOfRangeError):
        locate("abc", 4)
    with pytest.raises(PositionOutOfRangeError):
        locate("abc", -1)
    with pytest.raises(TypeError):
        locate("abc", True)
    with pytest.raises(ValueError):
        locate("abc", 1, 0)
    with pytest.raises(TypeError):
        locate("abc", 1, 1.5)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        locate("a\ud800b", 1)


def test_locate_of_empty_and_one_cluster_text() -> None:
    assert locate("", 0) == Located(CodePoint(0), CodePoint(0), CodePoint(0), 1, 0)
    for text in ("e\u0301", FAMILY):
        for q in range(len(text) + 1):
            check_locate(text, q, 4)


# --- the window -----------------------------------------------------------------------------------------------------


def test_defaults_are_the_approved_values() -> None:
    assert (CONTEXT_WIDTH, LOCATE_CAP) == (160, 1024)
    text = "x" * 1000
    window = context_window(text, anchor_of(text, 500, 510))
    assert (window.width, window.cap) == (160, 1024)
    assert window.before.text == text[340:500] and window.after.text == text[510:670]
    assert window.work <= 4 * (3 * 1024 + 2)


def test_plain_ascii_window_has_exact_width() -> None:
    text = "".join(chr(0x61 + i % 26) for i in range(1000))
    window = context_window(text, anchor_of(text, 400, 420), 50, 64)
    assert (window.before.edge, window.after.edge) == (350, 470)
    assert (window.start_split, window.end_split) == (SplitStatus.NOT_SPLIT, SplitStatus.NOT_SPLIT)


def test_whole_text_quotation_has_no_extension() -> None:
    text = "Se\u00f1ora e\u0301 \U0001f600"
    window = context_window(text, anchor_of(text, 0, len(text)), 160, 8)
    assert (window.before.edge, window.after.edge) == (0, len(text))
    assert (window.before.text, window.after.text) == ("", "")
    assert (window.before.status, window.after.status) == (SideStatus.AVAILABLE, SideStatus.AVAILABLE)
    assert (window.start_split, window.end_split) == (SplitStatus.NOT_SPLIT, SplitStatus.NOT_SPLIT)
    check_window(text, 0, len(text), 160, 8)


def test_width_zero_gives_the_quotation_boundaries_themselves() -> None:
    text = "abc de\u0301f ghi"  # the cluster 'e' U+0301 is [5, 7)
    check_window(text, 2, 6, 0, 8)
    window = context_window(text, anchor_of(text, 2, 6), 0, 8)
    assert window.before.edge == 2 and window.before.text == ""
    assert window.after.edge == 7 and window.after.text == "\u0301"  # the end splits a cluster: the edge moves outward
    assert window.end_split is SplitStatus.SPLIT and window.start_split is SplitStatus.NOT_SPLIT
    assert (window.anchor.start, window.anchor.end) == (2, 6)


def test_quotation_splitting_a_grapheme_keeps_the_anchor_and_flags_the_split() -> None:
    text = "prefix " + "e\u0301" + " suffix " + FAMILY + " end"
    start = text.index("e\u0301") + 1  # between e and U+0301
    end = text.index(FAMILY) + 2  # inside the ZWJ family
    anchor = anchor_of(text, start, end)
    window = context_window(text, anchor, 5, 32)
    assert window.anchor == anchor
    assert (window.start_split, window.end_split) == (SplitStatus.SPLIT, SplitStatus.SPLIT)
    assert window.before.edge is not None and window.before.edge <= start - 5
    assert window.after.edge is not None and window.after.edge >= end + 5
    check_window(text, start, end, 5, 32)
    full = GraphemeBoundaries(text, REV).check_split(anchor)
    assert full.start is not None and full.end is not None  # agrees with the existing full-segmentation checker


def test_partially_unavailable_window_still_preserves_the_quotation() -> None:
    cap = 4
    text = "a" + "\u0301" * 30 + " tail text here"
    window = context_window(text, anchor_of(text, 1, 12), 3, cap)  # the left edge is 0: width reaches the start
    assert window.before.status is SideStatus.AVAILABLE and window.before.edge == 0
    assert window.after.status is SideStatus.UNAVAILABLE and window.after.text == ""  # high = 15: inside the mark run
    assert (window.anchor.start, window.anchor.end) == (1, 12)
    check_window(text, 1, 12, 3, cap)


def test_nfd_spanish_and_unicode_spaces_around_the_quotation() -> None:
    text = "La acci\u0301on del se\u0301ptimo\u00a0\u2028d\u00eda\u2029fue \U0001f600 \u0301 libre\ufeffmente"
    oracle = graph(text)
    for width in (0, 1, 3, 20):
        for cap in (1, 4, 16, 64):
            for start in range(0, len(text), 3):
                for end in range(start + 1, min(len(text), start + 6) + 1):
                    check_window(text, start, end, width, cap, oracle)


def test_gb9c_sequences_embedded_in_spanish_text_equal_the_oracle() -> None:
    sequences = (
        "\u094d\u0915",
        "\u094d\u0308\u0915",
        "\u1cf5\u0915",
        "\u1cf5\u0308\u0915",
        "a\u094d\u0924",
        "?\u094d\u0924",
        "\u1b05\u1b44\u1b33\u1b03",
        "\u1cf5\u0995",
        "\u1cf6\u09aa",
        "\U00011a3a\U00011a0b",
    )
    for sequence in sequences:
        text = f"La acci\u00f3n continua {sequence} y termina aqu\u00ed."
        oracle = graph(text)
        first = text.index(sequence)
        for q in range(first - 1, first + len(sequence) + 2):
            check_locate(text, q, 3, oracle.boundaries)
        for start in range(first, first + len(sequence)):
            check_window(text, start, start + 1, 2, 5, oracle)


def test_window_rejects_a_text_of_another_revision_and_an_anchor_past_the_end() -> None:
    text = "abcdef"
    with pytest.raises(RevisionMismatchError):
        context_window("abcdeg", anchor_of(text, 1, 2))
    with pytest.raises(PositionOutOfRangeError):
        context_window(text, CpRange(REV, sha256_text(text), CodePoint(2), CodePoint(7)))
    with pytest.raises(ValueError):
        context_window(text, anchor_of(text, 1, 2), width=-1)
    with pytest.raises(ValueError):
        context_window(text, anchor_of(text, 1, 2), cap=0)


def test_window_results_are_immutable() -> None:
    text = "abcdef"
    window = context_window(text, anchor_of(text, 1, 2))
    with pytest.raises(AttributeError):
        window.work = 0  # type: ignore[misc]
    with pytest.raises(AttributeError):
        window.before.text = ""  # type: ignore[misc]


def test_context_window_never_uses_full_segmentation_or_regex(monkeypatch: pytest.MonkeyPatch) -> None:
    source = Path(context_module.__file__ or "").read_text(encoding="utf-8")
    assert "GraphemeBoundaries" not in source and "import regex" not in source and "from regex" not in source

    def refuse(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("full segmentation was used by the context window")

    monkeypatch.setattr(GraphemeBoundaries, "__init__", refuse)
    text = "x" * 5000 + "e\u0301" + "y" * 5000
    window = context_window(text, anchor_of(text, 5000, 5001), 160, 1024)
    assert window.end_split is SplitStatus.SPLIT


class _RecordingCluster:
    """Stands in for the compiled ``\\X`` pattern and records how many code points are really segmented."""

    def __init__(self) -> None:
        self.segmented = 0
        self.calls = 0

    def finditer(self, string: str) -> object:
        self.segmented += len(string)
        self.calls += 1
        return _X.finditer(string)


@pytest.mark.parametrize("length", [10, 5_000, 300_000])
def test_segmentation_work_is_bounded_and_independent_of_the_text_length(
    monkeypatch: pytest.MonkeyPatch, length: int
) -> None:
    cap = 64
    recorder = _RecordingCluster()
    monkeypatch.setattr(graphemes, "_CLUSTER", recorder)
    text = ("word " * (length // 5 + 1))[:length]
    anchor = anchor_of(text, length // 3, length // 3 + max(1, length // 7))
    for width in (0, 10, 160, 5000):
        recorder.segmented = recorder.calls = 0
        window = context_window(text, anchor, width, cap)
        assert recorder.calls <= 4
        assert recorder.segmented <= 4 * (2 * cap + 1)  # code points really segmented
        assert window.work <= 4 * (3 * cap + 2)  # the reported counter bounds the real work (it adds the predicates)
        assert window.work >= recorder.segmented


# --- properties -----------------------------------------------------------------------------------------------------

ADVERSARIAL = [
    "a",
    "b",
    " ",
    "\n",
    "\t",
    "~",
    "\r",
    "\r\n",
    "\u0600\n",
    "\u0605\t",
    "\u0301",
    "\u0323",
    "\u200d",
    "\ufe0f",
    "\U0001f3fd",
    "\U0001f468",
    "\U0001f469",
    "\U0001f1e6",
    "\U0001f1e8",
    "\u0915",
    "\u094d",
    "\u1cf5",
    "\u0937",
    "\u1100",
    "\u1161",
    "\u11a8",
    "\uac00",
    "\u0600",
    "\u0605",
    "\u00a0",
    "\u2028",
    "\u2029",
    "\ufeff",
    "\u00e9",
]
ATOMS = st.one_of(st.sampled_from(ADVERSARIAL), st.sampled_from(ADVERSARIAL), st.characters(codec="utf-8"))
TEXTS = st.lists(ATOMS, max_size=70).map("".join)
PROFILE = settings(database=None, max_examples=400, deadline=None)


@seed(9301)
@PROFILE
@given(TEXTS, st.integers(min_value=0, max_value=100))
def test_property_predicate_equals_pair_segmentation(text: str, position: int) -> None:
    position %= len(text) + 1
    assert is_safe_restart(text, position) == oracle_safe(text, position)


@seed(9302)
@PROFILE
@given(TEXTS, st.integers(min_value=0, max_value=100))
def test_property_a_safe_position_is_a_boundary_and_a_restart(text: str, position: int) -> None:
    """L1: safe(p) implies p is a boundary. L2: the boundaries after p are those of the text that starts at p."""
    position %= len(text) + 1
    if not is_safe_restart(text, position):
        return
    bounds = full_boundaries(text)
    assert position in bounds
    assert [b for b in bounds if b >= position] == [position + b for b in full_boundaries(text[position:])]


@seed(9303)
@PROFILE
@given(TEXTS, st.integers(min_value=0, max_value=100), st.integers(min_value=1, max_value=32))
def test_property_locate_equals_the_oracle_and_unavailable_has_its_stated_reason(text: str, q: int, cap: int) -> None:
    q %= len(text) + 1
    bounds = full_boundaries(text)
    got = check_locate(text, q, cap, bounds)
    if got.previous is None:  # the oracle confirms that no safe position lies in the scanned range
        assert not any(oracle_safe(text, p) for p in range(max(0, q - cap), q + 1))
    elif got.next is None:  # no boundary within the forward budget, and the end of the text is not within it
        following = bounds[bisect_left(bounds, q)]
        assert following > q + cap and not (following == len(text) and len(text) <= q + cap + 1)
    else:
        assert got.previous <= q <= got.next and got.previous in bounds and got.next in bounds


@seed(9304)
@PROFILE
@given(
    TEXTS,
    st.integers(min_value=0, max_value=100),
    st.integers(min_value=1, max_value=100),
    st.integers(min_value=0, max_value=40),
    st.integers(min_value=1, max_value=32),
)
def test_property_window_equals_the_oracle(text: str, start: int, length: int, width: int, cap: int) -> None:
    if not text:
        return
    start %= len(text)
    end = min(len(text), start + length)
    check_window(text, start, end, width, cap)


@seed(9305)
@PROFILE
@given(
    st.text(alphabet=st.sampled_from(["a", "b", " ", "\n", "\u0301", "\u200d", "\U0001f468"]), max_size=120),
    st.integers(min_value=0, max_value=120),
    st.integers(min_value=1, max_value=120),
    st.integers(min_value=1, max_value=6),
)
def test_property_small_alphabet_dense_with_unavailable_cases(text: str, start: int, length: int, cap: int) -> None:
    if not text:
        return
    start %= len(text)
    check_window(text, start, min(len(text), start + length), 2, cap)


@seed(9306)
@PROFILE
@given(TEXTS, st.integers(min_value=0, max_value=100), st.integers(min_value=1, max_value=60))
def test_property_edges_move_only_outward_and_work_is_bounded(text: str, start: int, cap: int) -> None:
    if not text:
        return
    start %= len(text)
    for width in (0, 5, 160):
        window = context_window(text, anchor_of(text, start, start + 1), width, cap)
        if window.before.edge is not None:
            assert window.before.edge <= start
        if window.after.edge is not None:
            assert window.after.edge >= start + 1
        assert window.work <= 4 * (3 * cap + 2)


@seed(9307)
@PROFILE
@given(TEXTS)
def test_property_long_texts_beyond_the_budget_stay_exact(text: str) -> None:
    padded = text + " " + "\u0301" * 40 + text  # a cluster longer than the budget in the middle
    for q in range(0, len(padded) + 1, 7):
        check_locate(padded, q, 6)


# --- fixtures from the research baseline ----------------------------------------------------------------------------


def _canonical_fixture(name: str) -> str:
    raw = (FIXTURES / f"{name}.raw").read_bytes()
    return canonicalize(raw, TextLimits(max_input_bytes=1 << 16, max_code_points=1 << 16)).text


@pytest.mark.parametrize(
    "name",
    ["Interview_D_unicode", "F12_Interview_Q_graphemes", "X06b_EXP006b_V1", "X06b_EXP006b_V5", "X06b_EXP006b_V11"],
)
def test_baseline_fixtures_equal_the_oracle_at_every_quotation_position(name: str) -> None:
    text = _canonical_fixture(name)
    oracle = graph(text)
    for cap in (3, 16, 1024):
        for start in range(0, len(text)):
            check_window(text, start, min(len(text), start + 9), 7, cap, oracle)


def test_harness_d_contains_the_astral_bicycle_and_its_window_is_exact() -> None:
    text = _canonical_fixture("Interview_D_unicode")
    assert "\U0001f6b2" in text
    oracle = graph(text)
    bicycle = text.index("\U0001f6b2")
    for cap in (2, 64):
        check_window(text, bicycle, bicycle + 1, 10, cap, oracle)


def test_f12_contract_selections_have_the_documented_split_status() -> None:
    text = _canonical_fixture("F12_Interview_Q_graphemes")
    s1 = context_window(text, anchor_of(text, 65, 69))
    assert (s1.start_split, s1.end_split) == (SplitStatus.NOT_SPLIT, SplitStatus.SPLIT)
    s2 = context_window(text, anchor_of(text, 93, 94))
    assert (s2.start_split, s2.end_split) == (SplitStatus.NOT_SPLIT, SplitStatus.SPLIT)
    s3 = context_window(text, anchor_of(text, 99, 118))
    assert (s3.start_split, s3.end_split) == (SplitStatus.NOT_SPLIT, SplitStatus.NOT_SPLIT)
    for window in (s1, s2, s3):
        assert isinstance(window, ContextWindow)
        assert window.before.status is SideStatus.AVAILABLE and window.after.status is SideStatus.AVAILABLE


# --- large synthetic documents (marker ``large``; full segmentation only as the oracle) -----------------------------


@pytest.fixture(scope="module", params=["main", "paragraph"])
def large_document(request: pytest.FixtureRequest, lc: ModuleType) -> tuple[str, str, GraphemeBoundaries, list[Any]]:
    """(name, text, full-segmentation oracle, planned quotations) of the 1.9M and the 1.0M code point texts."""
    corpus = lc.main_corpus() if request.param == "main" else lc.paragraph_corpus()
    return request.param, corpus.text, graph(corpus.text), list(corpus.quotations)


@pytest.mark.large
def test_large_documents_equal_full_segmentation_at_the_start_the_middle_and_the_end(
    large_document: tuple[str, str, GraphemeBoundaries, list[Any]],
) -> None:
    _name, text, oracle, _plan = large_document
    length = len(text)
    works = []
    for fraction in (0.0, 0.5, 0.999):
        position = min(length - 1, int(length * fraction))
        for quoted in (1, 37, 5000):
            for width in (160, 0):
                for cap in (LOCATE_CAP, 16):
                    start, end = position, min(length, position + quoted)
                    check_window(text, start, end, width, cap, oracle)
                    works.append(context_window(text, anchor_of(text, start, end), width, cap).work)
    assert max(works) <= 4 * (3 * LOCATE_CAP + 2)


@pytest.mark.large
def test_large_documents_locate_a_sweep_of_positions_exactly(
    large_document: tuple[str, str, GraphemeBoundaries, list[Any]],
) -> None:
    _name, text, oracle, _plan = large_document
    bounds = oracle.boundaries
    step = max(1, len(text) // 997)
    for q in [*range(0, len(text) + 1, step), len(text)]:
        for cap in (LOCATE_CAP, 16):
            check_locate(text, q, cap, bounds)


@pytest.mark.large
def test_large_documents_planned_quotations_agree_with_the_generators_independent_split_flags(
    large_document: tuple[str, str, GraphemeBoundaries, list[Any]],
) -> None:
    _name, text, oracle, plan = large_document
    determined = 0
    for quotation in plan[:: max(1, len(plan) // 120)]:
        check_window(text, quotation.start, quotation.end, CONTEXT_WIDTH, LOCATE_CAP, oracle)
        window = context_window(text, anchor_of(text, quotation.start, quotation.end))
        for status, expected in (
            (window.start_split, quotation.split_start),
            (window.end_split, quotation.split_end),
        ):
            if status is not SplitStatus.UNDETERMINED:
                determined += 1
                assert (status is SplitStatus.SPLIT) == expected
    assert determined > 0
    for quotation in [q for q in plan if q.split_start or q.split_end][:40]:  # the split shapes specifically
        window = context_window(text, anchor_of(text, quotation.start, quotation.end))
        assert window.start_split is not SplitStatus.NOT_SPLIT or not quotation.split_start
        assert window.end_split is not SplitStatus.NOT_SPLIT or not quotation.split_end


@pytest.mark.large
def test_segmentation_work_is_the_same_bound_for_tiny_and_large_documents(
    large_document: tuple[str, str, GraphemeBoundaries, list[Any]],
) -> None:
    _name, text, _oracle, _plan = large_document
    bound = 4 * (3 * LOCATE_CAP + 2)
    tiny = "word " * 40
    for source in (tiny, text):
        middle = len(source) // 2
        window = context_window(source, anchor_of(source, middle, middle + 25))
        assert window.work <= bound
