"""Code-point <-> UTF-16 mapping (UNICODE_CONTRACT §3).

The reference for every expectation is Python's own UTF-16 encoder: the UTF-16 position of code-point boundary
``cp`` is ``len(text[:cp].encode("utf-16-le")) // 2``. That is independent of the implementation under test.
"""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from aspicioqda.domain.ids import RevisionId, new_id
from aspicioqda.domain.offsets import CodePoint, CpRange, InvalidRangeError, U16Range, Utf16Unit
from aspicioqda.text.errors import PositionOutOfRangeError, RevisionMismatchError, SurrogateInteriorError
from aspicioqda.text.hashing import sha256_text
from aspicioqda.text.positions import PositionMap

REV = RevisionId(new_id())
OTHER_REV = RevisionId(new_id())

FAMILY = "\U0001f468\u200d\U0001f469\u200d\U0001f467"  # 5 code points, 8 UTF-16 units
FLAGS = "\U0001f1e8\U0001f1f7\U0001f1ea\U0001f1f8"  # 4 code points, 8 UTF-16 units
SAMPLES = [
    "",
    "plain ASCII",
    "Caf\u00e9 y Cafe\u0301 y a\u0301\u0323\u0308",  # combining marks: BMP only, no shift
    "\U0001f6b2",
    "\U0001f6b2 al inicio",
    "al final \U0001f6b2",
    "doble \U0001d400\U0001d401 seguido",
    f"familia {FAMILY} fin",
    f"banderas {FLAGS} fin",
    "tono \U0001f44d\U0001f3fd fin",
    "sep\u2028ar\u2029ado\ufeff",
    "\u6211\u6bcf\u5929\U0001f6b2\u4e0a\u73ed",
]


def u16_of(text: str, cp: int) -> int:
    return len(text[:cp].encode("utf-16-le")) // 2


def interior_positions(text: str) -> set[int]:
    return {u16_of(text, i) + 1 for i, ch in enumerate(text) if ord(ch) > 0xFFFF}


@pytest.mark.parametrize("text", SAMPLES)
def test_lengths(text: str) -> None:
    m = PositionMap(text, REV)
    assert m.cp_length == len(text)
    assert m.u16_length == len(text.encode("utf-16-le")) // 2
    assert m.text_sha256 == sha256_text(text)
    assert m.revision_id == REV


@pytest.mark.parametrize("text", SAMPLES)
def test_every_code_point_boundary_maps_to_its_utf16_position_and_back(text: str) -> None:
    m = PositionMap(text, REV)
    for cp in range(len(text) + 1):
        u = m.to_u16(CodePoint(cp))
        assert u == u16_of(text, cp)
        assert m.to_cp(u) == cp


@pytest.mark.parametrize("text", SAMPLES)
def test_every_surrogate_interior_is_rejected_and_nothing_else(text: str) -> None:
    m = PositionMap(text, REV)
    interior = interior_positions(text)
    for u in range(m.u16_length + 1):
        if u in interior:
            with pytest.raises(SurrogateInteriorError) as info:
                m.to_cp(Utf16Unit(u))
            assert info.value.position == u
        else:
            m.to_cp(Utf16Unit(u))


def test_known_family_positions() -> None:
    m = PositionMap(f"a{FAMILY}b", REV)
    assert [m.to_u16(CodePoint(cp)) for cp in range(8)] == [0, 1, 3, 4, 6, 7, 9, 10]
    assert {u for u in range(11) if u in interior_positions(f"a{FAMILY}b")} == {2, 5, 8}


def test_empty_text_has_only_position_zero() -> None:
    m = PositionMap("", REV)
    assert m.to_u16(CodePoint(0)) == 0
    assert m.to_cp(Utf16Unit(0)) == 0
    with pytest.raises(PositionOutOfRangeError):
        m.to_u16(CodePoint(1))
    with pytest.raises(PositionOutOfRangeError):
        m.to_cp(Utf16Unit(1))


@pytest.mark.parametrize("text", ["abc", "a\U0001f6b2"])
def test_out_of_range_positions_are_rejected(text: str) -> None:
    m = PositionMap(text, REV)
    for bad_cp in (-1, m.cp_length + 1):
        with pytest.raises(PositionOutOfRangeError):
            m.to_u16(CodePoint(bad_cp))
    for bad_u in (-1, m.u16_length + 1):
        with pytest.raises(PositionOutOfRangeError):
            m.to_cp(Utf16Unit(bad_u))
    assert m.to_cp(Utf16Unit(m.u16_length)) == m.cp_length  # the end boundary itself is valid


def test_bool_positions_are_rejected() -> None:
    m = PositionMap("abc", REV)
    with pytest.raises(TypeError):
        m.to_u16(CodePoint(True))
    with pytest.raises(TypeError):
        m.to_cp(Utf16Unit(False))


def test_lone_surrogate_text_is_rejected() -> None:
    with pytest.raises(ValueError):
        PositionMap("a\udc00b", REV)


def test_map_is_immutable() -> None:
    m = PositionMap("abc", REV)
    with pytest.raises(AttributeError):
        m.cp_length = 5


# --- ranges --------------------------------------------------------------------------------------------------------


def test_range_round_trip_across_astral_characters() -> None:
    text = f"x {FAMILY} y \U0001f6b2 z"
    m = PositionMap(text, REV)
    anchor = CpRange(REV, sha256_text(text), CodePoint(2), CodePoint(7))  # exactly the family
    sel = m.range_to_u16(anchor)
    assert (sel.start, sel.end) == (2, 10)
    assert text.encode("utf-16-le")[4:20].decode("utf-16-le") == FAMILY
    assert m.range_to_cp(sel) == anchor


def test_split_cluster_ranges_convert_exactly_without_snapping() -> None:
    text = f"x {FAMILY} y"
    m = PositionMap(text, REV)
    prefix = CpRange(REV, sha256_text(text), CodePoint(2), CodePoint(3))  # first emoji of the ZWJ family only
    assert m.range_to_cp(m.range_to_u16(prefix)) == prefix


def test_range_from_another_revision_is_rejected() -> None:
    text = "abc"
    m = PositionMap(text, REV)
    with pytest.raises(RevisionMismatchError):
        m.range_to_u16(CpRange(OTHER_REV, sha256_text(text), CodePoint(0), CodePoint(1)))
    with pytest.raises(RevisionMismatchError):
        m.range_to_cp(U16Range(OTHER_REV, Utf16Unit(0), Utf16Unit(1)))


def test_range_with_the_wrong_text_hash_is_rejected() -> None:
    m = PositionMap("abc", REV)
    with pytest.raises(RevisionMismatchError):
        m.range_to_u16(CpRange(REV, sha256_text("abd"), CodePoint(0), CodePoint(1)))


def test_range_past_the_end_is_rejected() -> None:
    m = PositionMap("abc", REV)
    with pytest.raises(PositionOutOfRangeError):
        m.range_to_u16(CpRange(REV, sha256_text("abc"), CodePoint(1), CodePoint(4)))


def test_selection_ending_inside_a_surrogate_pair_is_rejected() -> None:
    m = PositionMap("a\U0001f6b2", REV)
    with pytest.raises(SurrogateInteriorError):
        m.range_to_cp(U16Range(REV, Utf16Unit(0), Utf16Unit(2)))


def test_empty_selection_cannot_become_an_anchor() -> None:
    m = PositionMap("abc", REV)
    with pytest.raises(InvalidRangeError):
        m.range_to_cp(U16Range(REV, Utf16Unit(1), Utf16Unit(1)))


# --- properties ----------------------------------------------------------------------------------------------------

ATOMS = st.one_of(
    st.characters(codec="utf-8"),
    st.characters(min_codepoint=0x10000, max_codepoint=0x10FFFF, codec="utf-8"),
    st.sampled_from(["\u200d", "\u0301", "\ufe0f", "\U0001f3fd", "\n", "\u2029"]),
)
TEXT = st.lists(ATOMS, max_size=80).map("".join)


@given(TEXT)
def test_property_cp_positions_match_the_utf16_encoder_and_round_trip(text: str) -> None:
    m = PositionMap(text, REV)
    assert m.u16_length == len(text.encode("utf-16-le")) // 2
    for cp in range(len(text) + 1):
        u = m.to_u16(CodePoint(cp))
        assert u == u16_of(text, cp)
        assert m.to_cp(u) == cp


@given(TEXT)
def test_property_utf16_positions_are_boundaries_or_rejected_interiors(text: str) -> None:
    m = PositionMap(text, REV)
    interior = interior_positions(text)
    for u in range(m.u16_length + 1):
        try:
            cp = m.to_cp(Utf16Unit(u))
        except SurrogateInteriorError:
            assert u in interior
        else:
            assert u not in interior
            assert u16_of(text, cp) == u


@given(TEXT, st.data())
def test_property_range_round_trip(text: str, data: st.DataObject) -> None:
    if not text:
        return
    start = data.draw(st.integers(0, len(text) - 1))
    end = data.draw(st.integers(start + 1, len(text)))
    m = PositionMap(text, REV)
    anchor = CpRange(REV, sha256_text(text), CodePoint(start), CodePoint(end))
    sel = m.range_to_u16(anchor)
    assert text.encode("utf-16-le")[2 * sel.start : 2 * sel.end].decode("utf-16-le") == text[start:end]
    assert m.range_to_cp(sel) == anchor
