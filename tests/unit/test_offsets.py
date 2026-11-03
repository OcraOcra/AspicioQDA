import dataclasses

import pytest
from hypothesis import given
from hypothesis import strategies as st

from aspicioqda.domain.ids import RevisionId, new_id
from aspicioqda.domain.offsets import CodePoint, CpRange, InvalidRangeError, U16Range, Utf16Unit

REV = RevisionId(new_id())
HASH = "0" * 64


def test_cp_range_carries_unit_convention_and_binding() -> None:
    r = CpRange(REV, HASH, CodePoint(81), CodePoint(115))
    assert (r.unit, r.end_convention) == ("cp", "exclusive")
    assert (r.revision_id, r.text_sha256) == (REV, HASH)
    assert r.length == 34


def test_cp_range_is_immutable() -> None:
    r = CpRange(REV, HASH, CodePoint(0), CodePoint(1))
    with pytest.raises(dataclasses.FrozenInstanceError):
        r.start = CodePoint(5)  # type: ignore[misc]


@pytest.mark.parametrize(("start", "end"), [(5, 5), (6, 5), (-1, 3), (0, -1)])
def test_cp_range_rejects_empty_reversed_or_negative(start: int, end: int) -> None:
    with pytest.raises(InvalidRangeError):
        CpRange(REV, HASH, CodePoint(start), CodePoint(end))


def test_cp_range_rejects_bool_positions() -> None:
    with pytest.raises(InvalidRangeError):
        CpRange(REV, HASH, CodePoint(False), CodePoint(True))


@pytest.mark.parametrize("digest", ["", "0" * 63, "A" * 64, "g" * 64])
def test_cp_range_rejects_malformed_hash(digest: str) -> None:
    with pytest.raises(InvalidRangeError):
        CpRange(REV, digest, CodePoint(0), CodePoint(1))


@given(st.integers(min_value=0, max_value=10**7), st.integers(min_value=1, max_value=10**7))
def test_cp_range_accepts_every_nonempty_range(start: int, length: int) -> None:
    r = CpRange(REV, HASH, CodePoint(start), CodePoint(start + length))
    assert r.length == length


def test_u16_range_allows_empty_selection_but_not_reversed() -> None:
    assert U16Range(REV, Utf16Unit(3), Utf16Unit(3)).unit == "u16"
    with pytest.raises(InvalidRangeError):
        U16Range(REV, Utf16Unit(4), Utf16Unit(3))
    with pytest.raises(InvalidRangeError):
        U16Range(REV, Utf16Unit(-1), Utf16Unit(3))
