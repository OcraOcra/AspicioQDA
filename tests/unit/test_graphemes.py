"""Grapheme cluster boundaries and split-cluster detection (UAX #29, UNICODE_CONTRACT §4-5).

Expected boundaries are written by hand from the UAX #29 rules named in each case; they are not taken from the
segmenter or from the research oracle.
"""

from itertools import pairwise
from pathlib import Path

import pytest
import regex
from hypothesis import given
from hypothesis import strategies as st

from aspicioqda.domain.ids import RevisionId, new_id
from aspicioqda.domain.offsets import CodePoint, CpRange
from aspicioqda.text.canonical import UNICODE_DATA_VERSION, canonicalize
from aspicioqda.text.errors import PositionOutOfRangeError, RevisionMismatchError
from aspicioqda.text.graphemes import (
    GRAPHEME_LIBRARY,
    GRAPHEME_LIBRARY_VERSION,
    GRAPHEME_UNICODE_VERSION,
    GraphemeBoundaries,
    SplitBoundary,
)
from aspicioqda.text.hashing import sha256_text
from aspicioqda.text.limits import TextLimits
from aspicioqda.text.positions import PositionMap

REV = RevisionId(new_id())
FAMILY = "\U0001f468\u200d\U0001f469\u200d\U0001f467"  # man ZWJ woman ZWJ girl: 5 code points


def boundaries(text: str) -> tuple[int, ...]:
    return GraphemeBoundaries(text, REV).boundaries


def anchor(text: str, start: int, end: int) -> CpRange:
    return CpRange(REV, sha256_text(text), CodePoint(start), CodePoint(end))


# --- version record ------------------------------------------------------------------------------------------------


def test_declared_versions_are_tied_to_the_installed_library() -> None:
    assert regex.__version__ == GRAPHEME_LIBRARY_VERSION == "2026.9.29"
    assert GRAPHEME_LIBRARY == "regex 2026.9.29"
    assert GRAPHEME_UNICODE_VERSION == "18.0.0"
    assert UNICODE_DATA_VERSION == "17.0.0"  # CPython 3.15 unicodedata (UNICODE_CONTRACT 2a): older than regex


# --- boundaries by UAX #29 rule --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param("", (0,), id="empty text"),
        pytest.param("abc", (0, 1, 2, 3), id="GB999 ASCII"),
        pytest.param("a\nb", (0, 1, 2, 3), id="GB4/GB5 LF is a control"),
        pytest.param("a\u2028b\u2029c", (0, 1, 2, 3, 4, 5), id="GB4/GB5 line and paragraph separators"),
        pytest.param("\ufeffa", (0, 1, 2), id="GB4 U+FEFF is a control"),
        pytest.param("e\u0301", (0, 2), id="GB9 combining acute"),
        pytest.param("a\u0301\u0323\u0308b", (0, 4, 5), id="GB9 stacked marks"),
        pytest.param("\u0301a", (0, 1, 2), id="GB9 lone mark at start"),
        pytest.param("\u1100\u1161\u11a8", (0, 3), id="GB6/GB7 jamo L V T"),
        pytest.param("\uac00\u11a8", (0, 2), id="GB7 syllable LV + T"),
        pytest.param("\uac01\u1100", (0, 1, 2), id="GB999 syllable LVT then L"),
        pytest.param("\U0001f1e8\U0001f1f7\U0001f1ea\U0001f1f8", (0, 2, 4), id="GB12/GB13 two flags"),
        pytest.param("\U0001f1e8\U0001f1f7\U0001f1ea", (0, 2, 3), id="GB12/GB13 odd regional indicator"),
        pytest.param(FAMILY, (0, 5), id="GB11 ZWJ family"),
        pytest.param("\U0001f468\u200da", (0, 2, 3), id="GB9/GB11 ZWJ before a letter"),
        pytest.param("\U0001f44d\U0001f3fd", (0, 2), id="GB9 skin tone modifier"),
        pytest.param("1\ufe0f\u20e3", (0, 3), id="GB9 keycap"),
        pytest.param("\u2764\ufe0f", (0, 2), id="GB9 variation selector"),
        pytest.param("\u0600\u0661", (0, 2), id="GB9b prepend"),
        pytest.param("\u0915\u093e", (0, 2), id="GB9a spacing mark"),
        pytest.param("\u0915\u094d\u0937", (0, 3), id="GB9c Indic conjunct"),
        pytest.param("\u0915\u094d\u200d\u0937", (0, 4), id="GB9c conjunct with ZWJ"),
        pytest.param("a\u200db", (0, 2, 3), id="GB9 ZWJ between letters"),
        pytest.param("a\ufffeb\uffff", (0, 1, 2, 3, 4), id="noncharacters are kept as clusters"),
        pytest.param("\ue000\U000f0000\U0010fffd", (0, 1, 2, 3), id="private-use characters are kept as clusters"),
    ],
)
def test_boundaries_follow_uax29(text: str, expected: tuple[int, ...]) -> None:
    g = GraphemeBoundaries(text, REV)
    assert g.boundaries == expected
    assert g.cluster_count == len(expected) - 1
    assert (g.cp_length, g.text_sha256, g.revision_id) == (len(text), sha256_text(text), REV)


def test_is_boundary() -> None:
    g = GraphemeBoundaries(f"x{FAMILY}y", REV)
    assert [g.is_boundary(CodePoint(cp)) for cp in range(8)] == [True, True, False, False, False, False, True, True]


@pytest.mark.parametrize("position", [-1, 4])
def test_out_of_range_position_is_rejected(position: int) -> None:
    with pytest.raises(PositionOutOfRangeError):
        GraphemeBoundaries("abc", REV).is_boundary(CodePoint(position))


def test_bool_position_is_rejected() -> None:
    with pytest.raises(TypeError):
        GraphemeBoundaries("abc", REV).is_boundary(CodePoint(True))


def test_lone_surrogate_text_is_rejected() -> None:
    with pytest.raises(ValueError):
        GraphemeBoundaries("a\ud800", REV)


def test_boundaries_are_immutable() -> None:
    g = GraphemeBoundaries("abc", REV)
    with pytest.raises(AttributeError):
        g.boundaries = (CodePoint(0),)


# --- split detection -----------------------------------------------------------------------------------------------


def test_whole_cluster_range_is_not_split() -> None:
    text = f"x{FAMILY}y"
    check = GraphemeBoundaries(text, REV).check_split(anchor(text, 1, 6))
    assert (check.start, check.end, check.is_split) == (None, None, False)


def test_split_at_the_end_names_the_cluster() -> None:
    text = f"x{FAMILY}y"
    check = GraphemeBoundaries(text, REV).check_split(anchor(text, 1, 2))
    assert check.start is None
    assert check.end == SplitBoundary(CodePoint(2), CodePoint(1), CodePoint(6))
    assert check.is_split


def test_split_at_the_start_and_both_ends() -> None:
    text = "Cafe\u0301 \U0001f44d\U0001f3fd"
    g = GraphemeBoundaries(text, REV)
    start_only = g.check_split(anchor(text, 4, 6))
    assert start_only.start == SplitBoundary(CodePoint(4), CodePoint(3), CodePoint(5))
    assert start_only.end is None
    both = g.check_split(anchor(text, 4, 7))
    assert both.start == SplitBoundary(CodePoint(4), CodePoint(3), CodePoint(5))
    assert both.end == SplitBoundary(CodePoint(7), CodePoint(6), CodePoint(8))


def test_adjacent_split_ranges_are_each_flagged_and_unchanged() -> None:
    text = "e\u0301"
    g = GraphemeBoundaries(text, REV)
    first, second = anchor(text, 0, 1), anchor(text, 1, 2)
    assert g.check_split(first).end == SplitBoundary(CodePoint(1), CodePoint(0), CodePoint(2))
    assert g.check_split(second).start == SplitBoundary(CodePoint(1), CodePoint(0), CodePoint(2))
    assert (first.start, first.end, second.start, second.end) == (0, 1, 1, 2)


def test_range_from_another_revision_or_text_is_rejected() -> None:
    g = GraphemeBoundaries("abc", REV)
    with pytest.raises(RevisionMismatchError):
        g.check_split(CpRange(RevisionId(new_id()), sha256_text("abc"), CodePoint(0), CodePoint(1)))
    with pytest.raises(RevisionMismatchError):
        g.check_split(CpRange(REV, sha256_text("abd"), CodePoint(0), CodePoint(1)))


def test_range_past_the_end_is_rejected() -> None:
    g = GraphemeBoundaries("abc", REV)
    with pytest.raises(PositionOutOfRangeError):
        g.check_split(anchor("abc", 1, 4))


def test_f12_contract_selections() -> None:
    """MVP_SCOPE §4.2 / UNICODE_CONTRACT §8: S1 65-69 and S2 93-94 split a cluster, S3 99-118 does not."""
    raw = (
        Path(__file__).resolve().parents[2] / "docs/research-baseline/harness/fixtures/F12_Interview_Q_graphemes.raw"
    ).read_bytes()
    c = canonicalize(raw, TextLimits(max_input_bytes=4096, max_code_points=4096))
    g = GraphemeBoundaries(c.text, REV)
    s1 = g.check_split(CpRange(REV, c.text_sha256, CodePoint(65), CodePoint(69)))
    assert s1.start is None
    assert s1.end == SplitBoundary(CodePoint(69), CodePoint(68), CodePoint(70))  # between "e" and U+0301
    s2 = g.check_split(CpRange(REV, c.text_sha256, CodePoint(93), CodePoint(94)))
    assert s2.start is None
    assert s2.end == SplitBoundary(CodePoint(94), CodePoint(93), CodePoint(98))  # inside the ZWJ family
    assert not g.check_split(CpRange(REV, c.text_sha256, CodePoint(99), CodePoint(118))).is_split


# --- properties ----------------------------------------------------------------------------------------------------

ATOMS = st.one_of(
    st.characters(codec="utf-8"),
    st.sampled_from(
        ["\u0301", "\u200d", "\ufe0f", "\U0001f3fd", "\U0001f468", "\U0001f1e8", "\u094d", "\u0915", "\u1100", "\n"]
    ),
)
TEXT = st.lists(ATOMS, max_size=60).map("".join)


@given(TEXT)
def test_property_boundaries_partition_the_text(text: str) -> None:
    b = boundaries(text)
    assert b[0] == 0 and b[-1] == len(text)
    assert all(x < y for x, y in pairwise(b))
    assert "".join(text[x:y] for x, y in pairwise(b)) == text


@given(TEXT, st.data())
def test_property_split_iff_an_end_is_not_a_boundary(text: str, data: st.DataObject) -> None:
    if not text:
        return
    start = data.draw(st.integers(0, len(text) - 1))
    end = data.draw(st.integers(start + 1, len(text)))
    g = GraphemeBoundaries(text, REV)
    check = g.check_split(anchor(text, start, end))
    assert (check.start is None) == (start in g.boundaries)
    assert (check.end is None) == (end in g.boundaries)
    for split in (check.start, check.end):
        if split is not None:
            assert split.cluster_start < split.position < split.cluster_end
            assert split.cluster_start in g.boundaries and split.cluster_end in g.boundaries


@given(st.text(alphabet=st.characters(min_codepoint=0x20, max_codepoint=0x7E)))
def test_property_printable_ascii_has_a_boundary_everywhere(text: str) -> None:
    assert boundaries(text) == tuple(range(len(text) + 1))


@given(TEXT)
def test_property_boundaries_convert_to_utf16(text: str) -> None:
    m = PositionMap(text, REV)
    for cp in boundaries(text):
        assert m.to_cp(m.to_u16(CodePoint(cp))) == cp


# --- pinned-runtime deviation: GB9c (A9.3a, UNICODE_CONTRACT section 5) ---------------------------------------------
#
# regex 2026.9.29 uses Unicode 18.0.0 property data but the UAX #29 revision 47 (Unicode 17) form of GB9c, which needs a
# preceding Indic consonant. Revision 49 (Unicode 18) drops that requirement. Of the 853 cases in
# GraphemeBreakTest-18.0.0.txt, 10 differ from this build, all of them GB9c (lines 179, 180, 659, 660, 859, 860, 871,
# 875, 876 and 879); all 766 cases of GraphemeBreakTest-17.0.0.txt agree. These expectations pin what the build does
# today, NOT what Unicode 18 specifies: if a library upgrade changes one of them, review the documented deviation, the
# About text and the context-window evidence before updating the expectation.


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param("\u094d\u0915", (0, 1, 2), id="virama + consonant: GBT-18 joins, this build breaks"),
        pytest.param("\u094d\u0308\u0915", (0, 2, 3), id="virama + mark + consonant"),
        pytest.param("\u1cf5\u0915", (0, 1, 2), id="U+1CF5 linker + consonant"),
        pytest.param("\u1cf5\u0308\u0915", (0, 2, 3), id="U+1CF5 + mark + consonant"),
        pytest.param("a\u094d\u0924", (0, 2, 3), id="letter + virama + consonant"),
        pytest.param("?\u094d\u0924", (0, 2, 3), id="punctuation + virama + consonant"),
        pytest.param("\u1b05\u1b44\u1b33\u1b03", (0, 2, 4), id="Balinese virama chain"),
        pytest.param("\u1cf5\u0995", (0, 1, 2), id="U+1CF5 + Bengali consonant"),
        pytest.param("\u1cf6\u09aa", (0, 1, 2), id="U+1CF6 + Bengali consonant"),
        pytest.param("\U00011a3a\U00011a0b", (0, 1, 2), id="U+11A3A + Zanabazar consonant"),
        pytest.param("\u0915\u094d\u0915", (0, 3), id="rev 47 GB9c: consonant virama consonant joins"),
        pytest.param("\u0915\u1cf5\u0915", (0, 1, 3), id="Unicode 18 linker U+1CF5 in a consonant sequence"),
    ],
)
def test_gb9c_pinned_runtime_behaviour(text: str, expected: tuple[int, ...]) -> None:
    assert boundaries(text) == expected
