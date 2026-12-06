"""Pure domain comparative retrieval model tests (Stage A11.1): zero I/O, zero SQLite, zero Qt."""

import dataclasses
import unicodedata
from pathlib import Path
from types import MappingProxyType
from typing import Any

import pytest

from aspicioqda.domain import comparative as comparative_domain
from aspicioqda.domain.attribute_values import AttributeType
from aspicioqda.domain.comparative import (
    MAX_COMPARISON_SLICES,
    MIN_COMPARISON_SLICES,
    AttributeComparison,
    AttributeSliceSpec,
    ComparativeQuery,
    ComparisonAxis,
    GroupComparison,
    check_comparative_values,
)
from aspicioqda.domain.errors import ErrorCode, ValidationError
from aspicioqda.domain.ids import AttributeId, CodeId, DocumentGroupId


def uid(n: int) -> str:
    return f"00000000-0000-4000-8000-{n:012x}"


C1, C2 = CodeId(uid(101)), CodeId(uid(102))
G1, G2, G3, G4 = (DocumentGroupId(uid(n)) for n in (1, 2, 3, 4))
A_TEXT = AttributeId(uid(11))
A_NUM = AttributeId(uid(12))
A_DATE = AttributeId(uid(13))
A_BOOL = AttributeId(uid(14))
A_UNKNOWN = AttributeId(uid(99))

TYPES: dict[AttributeId, AttributeType] = {
    A_TEXT: AttributeType.TEXT,
    A_NUM: AttributeType.NUMBER,
    A_DATE: AttributeType.DATE,
    A_BOOL: AttributeType.BOOLEAN,
}

SECRET = "CONFIDENCIAL_PARTICIPANTE_42"


class _StrSubclass(str):
    pass


class _TupleSubclass(tuple[Any, ...]):
    pass


class _SliceSubclass(AttributeSliceSpec):
    pass


class _GroupComparisonSubclass(GroupComparison):
    pass


class _AttributeComparisonSubclass(AttributeComparison):
    pass


class _ComparativeQuerySubclass(ComparativeQuery):
    pass


def rejected(call: Any) -> ValidationError:
    with pytest.raises(ValidationError) as caught:
        call()
    return caught.value


def group_ids(count: int, *, start: int = 1) -> tuple[DocumentGroupId, ...]:
    return tuple(DocumentGroupId(uid(n)) for n in range(start, start + count))


def value_slices(count: int) -> tuple[AttributeSliceSpec, ...]:
    return tuple(AttributeSliceSpec(f"v{i}") for i in range(count))


BAD_UUIDS: tuple[Any, ...] = (
    "",
    "x",
    "not-an-id",
    uid(0xAB).upper(),
    uid(0xAB)[:-1] + "B",
    " " + uid(1),
    uid(1) + " ",
    uid(1) + "\n",
    "{" + uid(1) + "}",
    "urn:uuid:" + uid(1),
    uid(1).replace("-", ""),
    uid(1)[:-1],
    uid(1) + "0",
    1,
    None,
    b"00000000-0000-4000-8000-000000000001",
    True,
    _StrSubclass(uid(1)),
)


# --- constants, enum, schema shape and module hygiene ---------------------------------------------------------------


def test_constants_enum_and_pure_slice_shape_match_contract() -> None:
    assert MIN_COMPARISON_SLICES == 2
    assert MAX_COMPARISON_SLICES == 20
    assert ComparisonAxis.GROUPS.value == "groups"
    assert ComparisonAxis.ATTRIBUTE.value == "attribute"
    assert str(ComparisonAxis.GROUPS) == "groups"
    assert str(ComparisonAxis.ATTRIBUTE) == "attribute"
    assert list(ComparisonAxis) == [ComparisonAxis.GROUPS, ComparisonAxis.ATTRIBUTE]
    # Locked owner decision D3: pure slice comparison, no nested base_filter field.
    assert [f.name for f in dataclasses.fields(ComparativeQuery)] == ["code_id", "include_subcodes", "axis"]


def test_domain_comparative_has_no_forbidden_imports() -> None:
    source = Path(comparative_domain.__file__ or "").read_text(encoding="utf-8")
    for forbidden in (
        "aspicioqda.text",
        "aspicioqda.storage",
        "aspicioqda.app",
        "aspicioqda.interchange",
        "aspicioqda.ui",
        "sqlite3",
        "import regex",
        "from regex",
        "tempfile",
        "PySide6",
        "shiboken6",
        "socket",
        "urllib",
        "http",
        "pathlib",
    ):
        assert forbidden not in source


# --- AttributeSliceSpec ---------------------------------------------------------------------------------------------


def test_attribute_slice_spec_missing_and_verbatim_values() -> None:
    missing = AttributeSliceSpec(None)
    assert missing.value is None
    assert missing.is_missing is True
    assert not hasattr(missing, "__dict__")
    with pytest.raises(dataclasses.FrozenInstanceError):
        missing.value = "x"  # type: ignore[misc]

    nfc = "Educaci\u00f3n"
    nfd = unicodedata.normalize("NFD", nfc)
    assert nfc != nfd
    zwj = "\U0001f469\u200d\U0001f469\u200d\U0001f467\u200d\U0001f466"
    samples = (
        "Salud",
        " ",
        "  ",
        "  Salud  ",
        "\t\n",
        "a\u00a0b",
        nfc,
        nfd,
        zwj,
        "\U0001f6b2",
        "a\u0323\u0301",
        "line1\u2028line2\u2029",
        "false",
        "Sin valor",
        "(sin valor)",
    )
    for raw in samples:
        spec = AttributeSliceSpec(raw)
        assert spec.value == raw
        assert spec.is_missing is False
        assert hash(spec) == hash(AttributeSliceSpec(raw))


@pytest.mark.parametrize("bad", [1, 0, True, False, 1.5, b"a", ["a"], ("a",), {"a"}, _StrSubclass("a")])
def test_attribute_slice_spec_rejects_non_str_types(bad: Any) -> None:
    err = rejected(lambda: AttributeSliceSpec(bad))
    assert err.code is ErrorCode.CONSTRAINT_VIOLATION
    assert err.detail == {"field": "comparison_value", "reason": "value_type"}
    assert err.entity_ids == ()


@pytest.mark.parametrize(
    ("bad", "reason"),
    [
        ("", "empty"),
        ("\x00", "nul_character"),
        ("a\x00b", "nul_character"),
        ("\ud800", "lone_surrogate"),
        ("\udfff", "lone_surrogate"),
        ("a\ud800b", "lone_surrogate"),
        ("a\udc00b", "lone_surrogate"),
    ],
)
def test_attribute_slice_spec_rejects_empty_nul_and_lone_surrogates(bad: str, reason: str) -> None:
    err = rejected(lambda: AttributeSliceSpec(bad))
    assert err.code is ErrorCode.INVALID_TEXT_VALUE
    assert err.detail == {"field": "comparison_value", "reason": reason}
    assert err.entity_ids == ()


# --- GroupComparison ------------------------------------------------------------------------------------------------


def test_group_comparison_bounds_order_and_immutability() -> None:
    for count in (0, 1):
        err = rejected(lambda c=count: GroupComparison(group_ids(c)))
        assert err.code is ErrorCode.CONSTRAINT_VIOLATION
        assert err.detail == {"field": "comparative_query", "reason": "too_few_slices"}

    min_valid = GroupComparison((G2, G1))
    assert min_valid.group_ids == (G2, G1)
    assert min_valid.axis is ComparisonAxis.GROUPS
    assert min_valid != GroupComparison((G1, G2))
    assert hash(min_valid) == hash(GroupComparison((G2, G1)))
    assert not hasattr(min_valid, "__dict__")
    with pytest.raises(dataclasses.FrozenInstanceError):
        min_valid.group_ids = (G1, G2)  # type: ignore[misc]

    max_valid = GroupComparison(group_ids(MAX_COMPARISON_SLICES))
    assert len(max_valid.group_ids) == MAX_COMPARISON_SLICES

    too_many = rejected(lambda: GroupComparison(group_ids(MAX_COMPARISON_SLICES + 1)))
    assert too_many.code is ErrorCode.VALUE_TOO_LARGE
    assert too_many.detail == {"field": "comparative_query", "reason": "too_many_slices"}


@pytest.mark.parametrize("ids", [(G1, G1), (G1, G2, G1), (G3, G2, G2)])
def test_group_comparison_refuses_duplicate_group_ids(ids: tuple[DocumentGroupId, ...]) -> None:
    err = rejected(lambda: GroupComparison(ids))
    assert err.code is ErrorCode.CONSTRAINT_VIOLATION
    assert err.detail == {"field": "comparative_query", "reason": "duplicate_slice"}
    assert len(err.entity_ids) == 1


@pytest.mark.parametrize("bad", [[G1, G2], {G1, G2}, frozenset({G1, G2}), None, "ab", _TupleSubclass((G1, G2))])
def test_group_comparison_requires_exact_tuple(bad: Any) -> None:
    err = rejected(lambda: GroupComparison(bad))
    assert err.code is ErrorCode.CONSTRAINT_VIOLATION
    assert err.detail == {"field": "comparative_query", "reason": "group_ids_not_a_tuple"}


@pytest.mark.parametrize("bad", BAD_UUIDS)
def test_group_comparison_requires_canonical_lowercase_uuids(bad: Any) -> None:
    err = rejected(lambda: GroupComparison((G1, bad)))
    assert err.code is ErrorCode.CONSTRAINT_VIOLATION
    assert err.detail == {"field": "comparative_query", "reason": "group_id_format"}
    assert err.entity_ids == ()


def test_group_comparison_restricted_to_preserves_order_and_never_returns_one_slice() -> None:
    original = GroupComparison((G3, G1, G2))
    assert original.restricted_to({G2, G3}) == GroupComparison((G3, G2))
    assert original.restricted_to([G2, G3, G4]) == GroupComparison((G3, G2))
    assert original.restricted_to((G1, G2, G3)) == original
    assert original.restricted_to({G3: 1, G1: 2}.keys()) == GroupComparison((G3, G1))
    assert original.restricted_to(frozenset({G1})) is None
    assert original.restricted_to(set()) is None
    assert original.restricted_to({G4}) is None
    assert original.group_ids == (G3, G1, G2)


# --- AttributeComparison --------------------------------------------------------------------------------------------


def test_attribute_comparison_bounds_order_and_immutability() -> None:
    for count in (0, 1):
        err = rejected(lambda c=count: AttributeComparison(A_TEXT, value_slices(c)))
        assert err.code is ErrorCode.CONSTRAINT_VIOLATION
        assert err.detail == {"field": "comparative_query", "reason": "too_few_slices"}
        assert err.entity_ids == (A_TEXT,)

    s_b, s_a, s_none = AttributeSliceSpec("b"), AttributeSliceSpec("a"), AttributeSliceSpec(None)
    comp = AttributeComparison(A_TEXT, (s_b, s_a, s_none))
    assert comp.slices == (s_b, s_a, s_none)
    assert comp.axis is ComparisonAxis.ATTRIBUTE
    assert comp != AttributeComparison(A_TEXT, (s_a, s_b, s_none))
    assert hash(comp) == hash(AttributeComparison(A_TEXT, (s_b, s_a, s_none)))
    assert not hasattr(comp, "__dict__")
    with pytest.raises(dataclasses.FrozenInstanceError):
        comp.slices = (s_a, s_b)  # type: ignore[misc]

    max_slices = (*value_slices(MAX_COMPARISON_SLICES - 1), AttributeSliceSpec(None))
    max_valid = AttributeComparison(A_TEXT, max_slices)
    assert len(max_valid.slices) == MAX_COMPARISON_SLICES

    too_many = rejected(lambda: AttributeComparison(A_TEXT, value_slices(MAX_COMPARISON_SLICES + 1)))
    assert too_many.code is ErrorCode.VALUE_TOO_LARGE
    assert too_many.detail == {"field": "comparative_query", "reason": "too_many_slices"}
    assert too_many.entity_ids == (A_TEXT,)


@pytest.mark.parametrize(
    "slices",
    [
        (AttributeSliceSpec("Salud"), AttributeSliceSpec("Salud")),
        (AttributeSliceSpec("a"), AttributeSliceSpec("b"), AttributeSliceSpec("a")),
        (AttributeSliceSpec(None), AttributeSliceSpec(None)),
        (AttributeSliceSpec("a"), AttributeSliceSpec(None), AttributeSliceSpec(None)),
    ],
)
def test_attribute_comparison_refuses_duplicate_string_and_missing_slices(
    slices: tuple[AttributeSliceSpec, ...],
) -> None:
    err = rejected(lambda: AttributeComparison(A_TEXT, slices))
    assert err.code is ErrorCode.CONSTRAINT_VIOLATION
    assert err.detail == {"field": "comparative_query", "reason": "duplicate_slice"}
    assert err.entity_ids == (A_TEXT,)


def test_attribute_comparison_preserves_exact_unicode_and_whitespace_distinctness() -> None:
    nfc = "Educaci\u00f3n"
    nfd = unicodedata.normalize("NFD", nfc)
    assert nfc != nfd
    zwj = "\U0001f469\u200d\U0001f469\u200d\U0001f467\u200d\U0001f466"
    distinct = (
        AttributeSliceSpec(nfc),
        AttributeSliceSpec(nfd),
        AttributeSliceSpec("a"),
        AttributeSliceSpec("a "),
        AttributeSliceSpec(" a"),
        AttributeSliceSpec("a\u00a0b"),
        AttributeSliceSpec("a b"),
        AttributeSliceSpec("Salud"),
        AttributeSliceSpec("salud"),
        AttributeSliceSpec(zwj),
        AttributeSliceSpec("\U0001f6b2"),
        AttributeSliceSpec("false"),
        AttributeSliceSpec("Sin valor"),
        AttributeSliceSpec(None),
    )
    comp = AttributeComparison(A_TEXT, distinct)
    assert comp.slices == distinct
    assert [s.value for s in comp.slices] == [s.value for s in distinct]


@pytest.mark.parametrize("bad", BAD_UUIDS)
def test_attribute_comparison_requires_canonical_attribute_id(bad: Any) -> None:
    err = rejected(lambda: AttributeComparison(bad, value_slices(2)))
    assert err.code is ErrorCode.CONSTRAINT_VIOLATION
    assert err.detail == {"field": "comparative_query", "reason": "attribute_id_format"}
    assert err.entity_ids == ()


@pytest.mark.parametrize(
    "bad", [[AttributeSliceSpec("a"), AttributeSliceSpec("b")], None, "ab", _TupleSubclass(value_slices(2))]
)
def test_attribute_comparison_requires_exact_tuple_of_slice_specs(bad: Any) -> None:
    err = rejected(lambda: AttributeComparison(A_TEXT, bad))
    assert err.code is ErrorCode.CONSTRAINT_VIOLATION
    assert err.detail == {"field": "comparative_query", "reason": "slices_not_a_tuple"}
    assert err.entity_ids == (A_TEXT,)


@pytest.mark.parametrize(
    "bad_slices",
    [
        ("a", "b"),
        (AttributeSliceSpec("a"), "b"),
        (AttributeSliceSpec("a"), None),
        (AttributeSliceSpec("a"), _SliceSubclass("b")),
    ],
)
def test_attribute_comparison_rejects_non_attribute_slice_spec_elements(bad_slices: Any) -> None:
    err = rejected(lambda: AttributeComparison(A_TEXT, bad_slices))
    assert err.code is ErrorCode.CONSTRAINT_VIOLATION
    assert err.detail == {"field": "comparative_query", "reason": "slice_type"}
    assert err.entity_ids == (A_TEXT,)


# --- ComparativeQuery -----------------------------------------------------------------------------------------------


def test_comparative_query_properties_immutability_and_helpers() -> None:
    group_query = ComparativeQuery(C1, False, GroupComparison((G3, G1, G2)))
    assert group_query.comparison_axis is ComparisonAxis.GROUPS
    assert group_query.slice_count == 3
    assert group_query.references_attribute(A_TEXT) is False
    assert group_query.restricted_to_groups({G2, G3}) == ComparativeQuery(C1, False, GroupComparison((G3, G2)))
    assert group_query.restricted_to_groups({G3}) is None
    assert group_query.restricted_to_groups(set()) is None
    assert not hasattr(group_query, "__dict__")
    with pytest.raises(dataclasses.FrozenInstanceError):
        group_query.include_subcodes = True  # type: ignore[misc]

    attr_query = ComparativeQuery(
        C2,
        True,
        AttributeComparison(
            A_BOOL, (AttributeSliceSpec("true"), AttributeSliceSpec("false"), AttributeSliceSpec(None))
        ),
    )
    assert attr_query.comparison_axis is ComparisonAxis.ATTRIBUTE
    assert attr_query.slice_count == 3
    assert attr_query.references_attribute(A_BOOL) is True
    assert attr_query.references_attribute(A_TEXT) is False
    assert attr_query.restricted_to_groups(set()) is attr_query
    assert hash(attr_query) == hash(
        ComparativeQuery(
            C2,
            True,
            AttributeComparison(
                A_BOOL, (AttributeSliceSpec("true"), AttributeSliceSpec("false"), AttributeSliceSpec(None))
            ),
        )
    )


@pytest.mark.parametrize("bad", BAD_UUIDS)
def test_comparative_query_requires_canonical_code_id(bad: Any) -> None:
    err = rejected(lambda: ComparativeQuery(bad, False, GroupComparison((G1, G2))))
    assert err.code is ErrorCode.CONSTRAINT_VIOLATION
    assert err.detail == {"field": "comparative_query", "reason": "code_id_format"}
    assert err.entity_ids == ()


@pytest.mark.parametrize("bad", [0, 1, None, "true", "false", [], ()])
def test_comparative_query_requires_exact_bool_include_subcodes(bad: Any) -> None:
    err = rejected(lambda: ComparativeQuery(C1, bad, GroupComparison((G1, G2))))
    assert err.code is ErrorCode.CONSTRAINT_VIOLATION
    assert err.detail == {"field": "comparative_query", "reason": "include_subcodes_not_bool"}
    assert err.entity_ids == (C1,)


@pytest.mark.parametrize(
    "bad",
    [
        None,
        "groups",
        ComparisonAxis.GROUPS,
        (G1, G2),
        _GroupComparisonSubclass((G1, G2)),
        _AttributeComparisonSubclass(A_TEXT, value_slices(2)),
    ],
)
def test_comparative_query_requires_exact_axis_type(bad: Any) -> None:
    err = rejected(lambda: ComparativeQuery(C1, False, bad))
    assert err.code is ErrorCode.CONSTRAINT_VIOLATION
    assert err.detail == {"field": "comparative_query", "reason": "axis_type"}
    assert err.entity_ids == (C1,)


# --- check_comparative_values ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_query",
    [
        None,
        "query",
        GroupComparison((G1, G2)),
        _ComparativeQuerySubclass(C1, False, GroupComparison((G1, G2))),
    ],
)
def test_check_comparative_values_rejects_non_comparative_query(bad_query: Any) -> None:
    err = rejected(lambda: check_comparative_values(bad_query, TYPES))
    assert err.code is ErrorCode.CONSTRAINT_VIOLATION
    assert err.detail == {"field": "comparative_query", "reason": "query_type"}


def test_check_comparative_values_accepts_group_comparison_without_attribute_types() -> None:
    query = ComparativeQuery(C1, True, GroupComparison((G1, G2)))
    check_comparative_values(query, {})
    check_comparative_values(query, MappingProxyType(TYPES))


@pytest.mark.parametrize(
    ("attribute_id", "slices"),
    [
        (
            A_TEXT,
            (
                AttributeSliceSpec("Salud"),
                AttributeSliceSpec("  "),
                AttributeSliceSpec("Educaci\u00f3n"),
                AttributeSliceSpec(unicodedata.normalize("NFD", "Educaci\u00f3n")),
                AttributeSliceSpec("x" * 1000),
                AttributeSliceSpec("\U0001f6b2" * 1000),
                AttributeSliceSpec(None),
            ),
        ),
        (
            A_NUM,
            (
                AttributeSliceSpec("0"),
                AttributeSliceSpec("-0.5"),
                AttributeSliceSpec("42"),
                AttributeSliceSpec("12345678901234567890.12345678"),
                AttributeSliceSpec("-1234567890123456789012345678"),
                AttributeSliceSpec(None),
            ),
        ),
        (
            A_DATE,
            (
                AttributeSliceSpec("0001-01-01"),
                AttributeSliceSpec("2024-02-29"),
                AttributeSliceSpec("2026-11-07"),
                AttributeSliceSpec("9999-12-31"),
                AttributeSliceSpec(None),
            ),
        ),
        (
            A_BOOL,
            (
                AttributeSliceSpec("true"),
                AttributeSliceSpec("false"),
                AttributeSliceSpec(None),
            ),
        ),
    ],
)
def test_check_comparative_values_accepts_canonical_values_and_missing_across_all_types(
    attribute_id: AttributeId, slices: tuple[AttributeSliceSpec, ...]
) -> None:
    query = ComparativeQuery(C1, False, AttributeComparison(attribute_id, slices))
    check_comparative_values(query, MappingProxyType(TYPES))


@pytest.mark.parametrize(
    ("attribute_id", "bad_value", "code", "reason"),
    [
        (A_TEXT, "x" * 1001, ErrorCode.VALUE_TOO_LARGE, "too_long"),
        (A_TEXT, "\U0001f6b2" * 1001, ErrorCode.VALUE_TOO_LARGE, "too_long"),
        (A_NUM, "1.50", ErrorCode.CONSTRAINT_VIOLATION, "not_canonical_number"),
        (A_NUM, "-0", ErrorCode.CONSTRAINT_VIOLATION, "negative_zero"),
        (A_NUM, "3,5", ErrorCode.CONSTRAINT_VIOLATION, "not_canonical_number"),
        (A_NUM, "+1", ErrorCode.CONSTRAINT_VIOLATION, "not_canonical_number"),
        (A_NUM, "1e3", ErrorCode.CONSTRAINT_VIOLATION, "not_canonical_number"),
        (A_NUM, "007", ErrorCode.CONSTRAINT_VIOLATION, "not_canonical_number"),
        (A_NUM, ".5", ErrorCode.CONSTRAINT_VIOLATION, "not_canonical_number"),
        (A_NUM, "5.", ErrorCode.CONSTRAINT_VIOLATION, "not_canonical_number"),
        (A_NUM, "\u0661", ErrorCode.CONSTRAINT_VIOLATION, "not_canonical_number"),
        (A_NUM, "1" * 29, ErrorCode.VALUE_TOO_LARGE, "too_many_digits"),
        (A_DATE, "2025-02-29", ErrorCode.CONSTRAINT_VIOLATION, "not_a_calendar_date"),
        (A_DATE, "1900-02-29", ErrorCode.CONSTRAINT_VIOLATION, "not_a_calendar_date"),
        (A_DATE, "2026-02-30", ErrorCode.CONSTRAINT_VIOLATION, "not_a_calendar_date"),
        (A_DATE, "0000-01-01", ErrorCode.CONSTRAINT_VIOLATION, "year_out_of_range"),
        (A_DATE, "2026-2-3", ErrorCode.CONSTRAINT_VIOLATION, "not_iso_date"),
        (A_DATE, "20260101", ErrorCode.CONSTRAINT_VIOLATION, "not_iso_date"),
        (A_BOOL, "True", ErrorCode.CONSTRAINT_VIOLATION, "not_boolean"),
        (A_BOOL, "FALSE", ErrorCode.CONSTRAINT_VIOLATION, "not_boolean"),
        (A_BOOL, "1", ErrorCode.CONSTRAINT_VIOLATION, "not_boolean"),
        (A_BOOL, "0", ErrorCode.CONSTRAINT_VIOLATION, "not_boolean"),
        (A_BOOL, "yes", ErrorCode.CONSTRAINT_VIOLATION, "not_boolean"),
    ],
)
def test_check_comparative_values_refuses_non_canonical_values_with_attribute_id(
    attribute_id: AttributeId, bad_value: str, code: ErrorCode, reason: str
) -> None:
    query = ComparativeQuery(
        C1, False, AttributeComparison(attribute_id, (AttributeSliceSpec(None), AttributeSliceSpec(bad_value)))
    )
    err = rejected(lambda: check_comparative_values(query, TYPES))
    assert err.code is code
    assert err.entity_ids == (attribute_id,)
    assert err.detail == {"field": "comparison_value", "reason": reason}


def test_check_comparative_values_unknown_attribute_raises_reference_not_found() -> None:
    query = ComparativeQuery(
        C1, False, AttributeComparison(A_UNKNOWN, (AttributeSliceSpec(None), AttributeSliceSpec("not-a-number")))
    )
    err = rejected(lambda: check_comparative_values(query, TYPES))
    assert err.code is ErrorCode.REFERENCE_NOT_FOUND
    assert err.entity_ids == (A_UNKNOWN,)
    assert err.detail == {"entity": "attribute", "reason": "unknown"}


def test_check_comparative_values_reports_errors_in_deterministic_sorted_order() -> None:
    # "-0" sorts before "1.50", so both slice orders must report negative_zero first.
    q_forward = ComparativeQuery(
        C1, False, AttributeComparison(A_NUM, (AttributeSliceSpec("1.50"), AttributeSliceSpec("-0")))
    )
    q_reverse = ComparativeQuery(
        C1, False, AttributeComparison(A_NUM, (AttributeSliceSpec("-0"), AttributeSliceSpec("1.50")))
    )
    err_forward = rejected(lambda: check_comparative_values(q_forward, TYPES))
    err_reverse = rejected(lambda: check_comparative_values(q_reverse, TYPES))
    assert err_forward.detail == {"field": "comparison_value", "reason": "negative_zero"}
    assert err_reverse.detail == err_forward.detail
    assert err_forward.entity_ids == err_reverse.entity_ids == (A_NUM,)

    # "0000-01-01" sorts before "2025-02-29", so both orders must report year_out_of_range first.
    d_forward = ComparativeQuery(
        C1, False, AttributeComparison(A_DATE, (AttributeSliceSpec("2025-02-29"), AttributeSliceSpec("0000-01-01")))
    )
    d_reverse = ComparativeQuery(
        C1, False, AttributeComparison(A_DATE, (AttributeSliceSpec("0000-01-01"), AttributeSliceSpec("2025-02-29")))
    )
    d_err_f = rejected(lambda: check_comparative_values(d_forward, TYPES))
    d_err_r = rejected(lambda: check_comparative_values(d_reverse, TYPES))
    assert d_err_f.detail == {"field": "comparison_value", "reason": "year_out_of_range"}
    assert d_err_r.detail == d_err_f.detail
    assert d_err_f.entity_ids == d_err_r.entity_ids == (A_DATE,)


# --- privacy sentinel checks (PRIVACY_SECURITY P3) ------------------------------------------------------------------


def test_comparative_errors_never_leak_user_text_or_values() -> None:
    secret_long = SECRET * 40
    cases = (
        lambda: AttributeSliceSpec(SECRET + "\x00"),
        lambda: AttributeSliceSpec(SECRET + "\ud800"),
        lambda: AttributeSliceSpec(_StrSubclass(SECRET)),
        lambda: GroupComparison((G1, DocumentGroupId(SECRET))),
        lambda: AttributeComparison(AttributeId(SECRET), value_slices(2)),
        lambda: AttributeComparison(A_TEXT, (AttributeSliceSpec(SECRET),)),
        lambda: AttributeComparison(A_TEXT, (AttributeSliceSpec(SECRET), AttributeSliceSpec(SECRET))),
        lambda: ComparativeQuery(CodeId(SECRET), False, GroupComparison((G1, G2))),
        lambda: check_comparative_values(
            ComparativeQuery(
                C1, False, AttributeComparison(A_TEXT, (AttributeSliceSpec(secret_long), AttributeSliceSpec("ok")))
            ),
            TYPES,
        ),
        lambda: check_comparative_values(
            ComparativeQuery(
                C1, False, AttributeComparison(A_NUM, (AttributeSliceSpec(SECRET), AttributeSliceSpec("1")))
            ),
            TYPES,
        ),
        lambda: check_comparative_values(
            ComparativeQuery(
                C1, False, AttributeComparison(A_DATE, (AttributeSliceSpec(SECRET), AttributeSliceSpec("2024-02-29")))
            ),
            TYPES,
        ),
        lambda: check_comparative_values(
            ComparativeQuery(
                C1, False, AttributeComparison(A_BOOL, (AttributeSliceSpec(SECRET), AttributeSliceSpec("true")))
            ),
            TYPES,
        ),
        lambda: check_comparative_values(
            ComparativeQuery(
                C1, False, AttributeComparison(A_UNKNOWN, (AttributeSliceSpec(SECRET), AttributeSliceSpec("x")))
            ),
            TYPES,
        ),
    )
    for call in cases:
        err = rejected(call)
        rendered = f"{err} {err!r} {dict(err.detail)!r} {err.entity_ids!r}"
        for token in (SECRET, "CONFIDENCIAL", "PARTICIPANTE"):
            assert token not in rendered
