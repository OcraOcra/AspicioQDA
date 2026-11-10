"""The pure document-filter model (Stage A7.6): validation, canonical shape and the matching predicate.

No SQLite and no Qt. The semantics tests compare ``matches`` with a second, differently written evaluation (explicit
truth tables over every document state and every filter of a small universe, and a hypothesis property), so the
predicate is never checked against itself.
"""

import itertools
import unicodedata
from collections.abc import Mapping, Set
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from aspicioqda.domain.attribute_values import AttributeType
from aspicioqda.domain.document_filter import (
    EMPTY_FILTER,
    AttributeCondition,
    DocumentFilter,
    check_condition_values,
    matches,
)
from aspicioqda.domain.errors import ErrorCode, ValidationError
from aspicioqda.domain.ids import AttributeId, DocumentGroupId


def uid(n: int) -> str:
    return f"00000000-0000-4000-8000-{n:012x}"


G1, G2, G3 = DocumentGroupId(uid(1)), DocumentGroupId(uid(2)), DocumentGroupId(uid(3))
A1, A2, A3, A4 = AttributeId(uid(11)), AttributeId(uid(12)), AttributeId(uid(13)), AttributeId(uid(14))
UNKNOWN = AttributeId(uid(99))


def condition(attribute: AttributeId, *values: str, missing: bool = False) -> AttributeCondition:
    return AttributeCondition(attribute, frozenset(values), missing)


def reason_of(excinfo: pytest.ExceptionInfo[ValidationError]) -> object:
    return excinfo.value.detail["reason"]


# --- validation -----------------------------------------------------------------------------------------------------


def test_the_empty_filter_restricts_nothing() -> None:
    assert EMPTY_FILTER.is_empty and DocumentFilter().is_empty
    assert matches(EMPTY_FILTER, set(), {})
    assert matches(EMPTY_FILTER, {G1}, {A1: "x"})


@pytest.mark.parametrize("bad", ["", "not-an-id", "00000000-0000-4000-8000-00000000000A", " " + uid(1), uid(1) + "\n"])
def test_a_group_id_must_be_a_canonical_lowercase_id(bad: str) -> None:
    with pytest.raises(ValidationError) as excinfo:
        DocumentFilter(frozenset({DocumentGroupId(bad)}))
    assert excinfo.value.code is ErrorCode.CONSTRAINT_VIOLATION and reason_of(excinfo) == "group_id_format"
    assert not bad.strip() or bad.strip() not in str(excinfo.value)  # errors never repeat what was given


@pytest.mark.parametrize("bad", ["", "x", uid(11).upper(), uid(11) + " "])
def test_an_attribute_id_must_be_a_canonical_lowercase_id(bad: str) -> None:
    with pytest.raises(ValidationError) as excinfo:
        AttributeCondition(AttributeId(bad), frozenset({"a"}))
    assert reason_of(excinfo) == "attribute_id_format"


def test_ids_that_are_not_text_are_refused() -> None:
    with pytest.raises(ValidationError):
        DocumentFilter(frozenset({1}))  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        AttributeCondition(None, frozenset({"a"}))  # type: ignore[arg-type]


def test_a_condition_with_nothing_selected_is_refused_and_a_missing_only_condition_is_valid() -> None:
    with pytest.raises(ValidationError) as excinfo:
        AttributeCondition(A1, frozenset())
    assert reason_of(excinfo) == "empty_condition" and excinfo.value.entity_ids == (A1,)
    only_missing = AttributeCondition(A1, frozenset(), True)
    assert only_missing.accepts(None) and not only_missing.accepts("x") and not only_missing.accepts("")


@pytest.mark.parametrize("values", [["a"], {"a"}, ("a",), frozenset({1}), frozenset({b"a"}), frozenset({None}), "a"])
def test_values_must_be_a_frozenset_of_text(values: Any) -> None:
    with pytest.raises(ValidationError):
        AttributeCondition(A1, values)


def test_include_missing_must_be_a_real_bool() -> None:
    with pytest.raises(ValidationError):
        AttributeCondition(A1, frozenset({"a"}), 1)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        AttributeCondition(A1, frozenset({"a"}), None)  # type: ignore[arg-type]


def test_two_conditions_for_one_attribute_are_refused_never_merged() -> None:
    with pytest.raises(ValidationError) as excinfo:
        DocumentFilter(conditions=(condition(A1, "a"), condition(A1, "b")))
    assert reason_of(excinfo) == "duplicate_condition"
    with pytest.raises(ValidationError):
        DocumentFilter.of([], [condition(A1, "a"), condition(A1, "b")])


def test_conditions_have_one_canonical_order_and_of_provides_it() -> None:
    ordered = DocumentFilter(conditions=(condition(A1, "a"), condition(A2, "b")))
    with pytest.raises(ValidationError) as excinfo:
        DocumentFilter(conditions=(condition(A2, "b"), condition(A1, "a")))
    assert reason_of(excinfo) == "conditions_not_ordered"
    for permutation in itertools.permutations([condition(A3, "c"), condition(A1, "a"), condition(A2, "b")]):
        built = DocumentFilter.of({G2, G1}, permutation)
        assert built.attribute_ids == (A1, A2, A3)
        assert built == DocumentFilter.of([G1, G2], reversed(permutation))
        assert hash(built) == hash(DocumentFilter.of([G1, G2], permutation))
    assert ordered.attribute_ids == (A1, A2)


def test_the_shape_must_be_exact() -> None:
    with pytest.raises(ValidationError):
        DocumentFilter(group_ids={G1})  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        DocumentFilter(conditions=[condition(A1, "a")])  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        DocumentFilter(conditions=("not a condition",))  # type: ignore[arg-type]


def test_filters_are_immutable_values() -> None:
    built = DocumentFilter.of({G1}, [condition(A1, "a")])
    with pytest.raises(AttributeError):
        built.group_ids = frozenset()  # type: ignore[misc]
    assert built == DocumentFilter.of({G1}, [condition(A1, "a")]) and built != EMPTY_FILTER
    assert not built.is_empty and DocumentFilter(frozenset({G1})).conditions == ()
    assert built.condition_for(A1) == condition(A1, "a") and built.condition_for(A2) is None


def test_restricting_to_known_ids_drops_only_unknown_references_and_never_a_selected_value() -> None:
    built = DocumentFilter.of({G1, G2}, [condition(A1, "a", "b"), condition(A2, "c", missing=True)])
    kept = built.restricted_to({G2}, {A2})
    assert kept == DocumentFilter.of({G2}, [condition(A2, "c", missing=True)])
    assert built.restricted_to({G1, G2}, {A1, A2}) == built
    assert built.restricted_to(set(), set()) == EMPTY_FILTER


# --- values are canonical for their own type ------------------------------------------------------------------------


TYPES: dict[AttributeId, AttributeType] = {
    A1: AttributeType.TEXT,
    A2: AttributeType.NUMBER,
    A3: AttributeType.DATE,
    A4: AttributeType.BOOLEAN,
}


@pytest.mark.parametrize(
    ("attribute", "value"),
    [
        (A1, "texto"),
        (A1, "  "),
        (A1, unicodedata.normalize("NFD", "\u00e9")),
        (A2, "12345678901234567890.12345678"),
        (A2, "-0.5"),
        (A2, "0"),
        (A3, "0001-01-01"),
        (A3, "9999-12-31"),
        (A4, "true"),
        (A4, "false"),
    ],
)
def test_canonical_values_of_each_type_are_accepted(attribute: AttributeId, value: str) -> None:
    check_condition_values(DocumentFilter(conditions=(condition(attribute, value),)), TYPES)


@pytest.mark.parametrize(
    ("attribute", "value", "reason"),
    [
        (A1, "", "empty"),
        (A1, "x" * 1001, "too_long"),
        (A1, "a\x00b", "nul_character"),
        (A2, "1.50", "not_canonical_number"),
        (A2, "1e3", "not_canonical_number"),
        (A2, "+1", "not_canonical_number"),
        (A2, "007", "not_canonical_number"),
        (A2, "-0", "negative_zero"),
        (A2, "\u0661", "not_canonical_number"),  # an Arabic-Indic digit
        (A2, "1" * 29, "too_many_digits"),
        (A3, "2026-02-30", "not_a_calendar_date"),
        (A3, "2026-2-3", "not_iso_date"),
        (A3, "0000-01-01", "year_out_of_range"),
        (A3, "20260101", "not_iso_date"),
        (A4, "True", "not_boolean"),
        (A4, "1", "not_boolean"),
        (A4, "yes", "not_boolean"),
    ],
)
def test_non_canonical_values_are_refused_with_the_attribute_id_and_never_repaired(
    attribute: AttributeId, value: str, reason: str
) -> None:
    with pytest.raises(ValidationError) as excinfo:
        check_condition_values(DocumentFilter(conditions=(condition(attribute, value),)), TYPES)
    assert reason_of(excinfo) == reason and excinfo.value.entity_ids == (attribute,)
    assert len(value) < 4 or value not in str(excinfo.value)  # the value is never repeated


def test_an_unknown_attribute_is_reference_not_found_not_ignored() -> None:
    with pytest.raises(ValidationError) as excinfo:
        check_condition_values(DocumentFilter(conditions=(condition(UNKNOWN, "x"),)), TYPES)
    assert excinfo.value.code is ErrorCode.REFERENCE_NOT_FOUND and excinfo.value.entity_ids == (UNKNOWN,)


def test_a_missing_only_condition_still_needs_a_known_attribute() -> None:
    check_condition_values(DocumentFilter(conditions=(condition(A1, missing=True),)), TYPES)
    with pytest.raises(ValidationError) as excinfo:
        check_condition_values(DocumentFilter(conditions=(condition(UNKNOWN, missing=True),)), TYPES)
    assert excinfo.value.code is ErrorCode.REFERENCE_NOT_FOUND


# --- semantics --------------------------------------------------------------------------------------------------------


def test_groups_combine_with_or_and_a_document_in_several_selected_groups_matches_once() -> None:
    both = DocumentFilter(frozenset({G1, G2}))
    assert matches(both, {G1}, {}) and matches(both, {G2}, {}) and matches(both, {G1, G2, G3}, {})
    assert not matches(both, {G3}, {}) and not matches(both, set(), {})
    assert matches(DocumentFilter(frozenset({G1})), {G1, G2}, {})  # the predicate says yes/no, never a count


def test_an_empty_group_selection_imposes_no_group_restriction() -> None:
    only_attribute = DocumentFilter(conditions=(condition(A1, "a"),))
    assert matches(only_attribute, set(), {A1: "a"}) and matches(only_attribute, {G1}, {A1: "a"})


def test_values_of_one_attribute_combine_with_or_and_attributes_with_and() -> None:
    built = DocumentFilter(conditions=(condition(A1, "a", "b"), condition(A2, "1")))
    assert matches(built, set(), {A1: "a", A2: "1"}) and matches(built, set(), {A1: "b", A2: "1"})
    assert not matches(built, set(), {A1: "c", A2: "1"})
    assert not matches(built, set(), {A1: "a", A2: "2"})
    assert not matches(built, set(), {A1: "a"})  # no value for A2 and "Sin valor" not selected
    assert not matches(built, set(), {})


def test_groups_and_attributes_combine_with_and() -> None:
    built = DocumentFilter.of({G1}, [condition(A1, "a")])
    assert matches(built, {G1}, {A1: "a"})
    assert not matches(built, {G2}, {A1: "a"}) and not matches(built, {G1}, {A1: "b"})


def test_missing_is_the_absence_of_a_row_and_is_not_false_empty_or_any_value() -> None:
    only_false = DocumentFilter(conditions=(condition(A1, "false"),))
    only_missing = DocumentFilter(conditions=(condition(A1, missing=True),))
    either = DocumentFilter(conditions=(condition(A1, "false", missing=True),))
    only_true = DocumentFilter(conditions=(condition(A1, "true"),))
    states = {"true": {A1: "true"}, "false": {A1: "false"}, "missing": {}}
    verdict = {
        name: tuple(matches(f, set(), row) for row in states.values())
        for name, f in {"false": only_false, "missing": only_missing, "either": either, "true": only_true}.items()
    }
    assert verdict == {  # (true, false, missing) are three distinct states
        "false": (False, True, False),
        "missing": (False, False, True),
        "either": (False, True, True),
        "true": (True, False, False),
    }


def test_a_missing_only_condition_does_not_accept_a_stored_value_whatever_it_looks_like() -> None:
    only_missing = DocumentFilter(conditions=(condition(A1, missing=True),))
    for stored in ("", " ", "0", "false", "(sin valor)", "Sin valor"):
        assert not matches(only_missing, set(), {A1: stored})


def test_text_matching_is_exact_case_accent_whitespace_and_normalization_sensitive() -> None:
    nfc, nfd = "caf\u00e9", unicodedata.normalize("NFD", "caf\u00e9")
    assert nfc != nfd
    on_nfc = DocumentFilter(conditions=(condition(A1, nfc),))
    assert matches(on_nfc, set(), {A1: nfc}) and not matches(on_nfc, set(), {A1: nfd})
    on_nfd = DocumentFilter(conditions=(condition(A1, nfd),))
    assert matches(on_nfd, set(), {A1: nfd}) and not matches(on_nfd, set(), {A1: nfc})
    for other in ("Caf\u00e9", "cafe", "caf\u00e9 ", " caf\u00e9", "caf\u00e9\u00a0", "caf\u00e9\n"):
        assert not matches(on_nfc, set(), {A1: other})
    spaces = DocumentFilter(conditions=(condition(A1, "  "),))
    assert matches(spaces, set(), {A1: "  "}) and not matches(spaces, set(), {A1: " "})
    assert not matches(spaces, set(), {A1: "\u00a0\u00a0"})


def test_numbers_and_dates_compare_as_their_canonical_strings() -> None:
    twenty_eight = "1234567890123456789012345678"  # 28 digits: a float would round it
    neighbour = "1234567890123456789012345679"
    exact = DocumentFilter(conditions=(condition(A2, twenty_eight),))
    assert matches(exact, set(), {A2: twenty_eight}) and not matches(exact, set(), {A2: neighbour})
    assert not matches(exact, set(), {A2: str(float(twenty_eight))})
    decimals = DocumentFilter(conditions=(condition(A2, "0.1"),))
    assert matches(decimals, set(), {A2: "0.1"}) and not matches(decimals, set(), {A2: "0.10"})
    day = DocumentFilter(conditions=(condition(A3, "2026-11-07"),))
    assert matches(day, set(), {A3: "2026-11-07"}) and not matches(day, set(), {A3: "2026-11-06"})


# --- an independent evaluation: every state of a small universe -------------------------------------------------------


GROUP_UNIVERSE = (G1, G2, G3)
VALUE_UNIVERSE: dict[AttributeId, tuple[str, ...]] = {A1: ("a", "b"), A2: ("1", "2")}


def expected(
    group_ids: Set[str],
    picks: Mapping[AttributeId, tuple[Set[str], bool]],
    member_of: Set[str],
    stored: Mapping[AttributeId, str],
) -> bool:
    """The rule written out once more, differently: a list of independent clauses that must all hold."""
    clauses: list[bool] = []
    clauses.append(True if not group_ids else len(group_ids & member_of) > 0)
    for attribute, (chosen, missing) in picks.items():
        has_row = attribute in stored
        if not has_row:
            clauses.append(missing)
        else:
            clauses.append(stored[attribute] in chosen)
    return all(clauses)


def test_every_filter_against_every_document_state_of_a_small_universe() -> None:
    group_choices = [set(c) for r in range(4) for c in itertools.combinations(GROUP_UNIVERSE, r)]
    condition_options: dict[AttributeId, list[tuple[set[str], bool] | None]] = {}
    for attribute, values in VALUE_UNIVERSE.items():
        options: list[tuple[set[str], bool] | None] = [None]
        for r in range(3):
            for chosen in itertools.combinations(values, r):
                for missing in (False, True):
                    if chosen or missing:
                        options.append((set(chosen), missing))
        condition_options[attribute] = options
    memberships = [set(c) for r in range(4) for c in itertools.combinations(GROUP_UNIVERSE, r)]
    stored_states = [
        {a: v for a, v in zip(VALUE_UNIVERSE, combo, strict=True) if v is not None}
        for combo in itertools.product(*[(None, *values, "zzz") for values in VALUE_UNIVERSE.values()])
    ]
    checked = 0
    for groups in group_choices:
        for pick_a1, pick_a2 in itertools.product(condition_options[A1], condition_options[A2]):
            picks: dict[AttributeId, tuple[set[str], bool]] = {
                a: p for a, p in ((A1, pick_a1), (A2, pick_a2)) if p is not None
            }
            built = DocumentFilter.of(
                groups, [AttributeCondition(a, frozenset(chosen), missing) for a, (chosen, missing) in picks.items()]
            )
            for member_of in memberships:
                for stored in stored_states:
                    assert matches(built, member_of, stored) == expected(groups, picks, member_of, stored)
                    checked += 1
    assert checked == 65_536  # 8 group sets x 8 x 8 condition sets x 8 memberships x 16 stored states


ids_strategy = st.sampled_from([G1, G2, G3])
attribute_strategy = st.sampled_from([A1, A2, A3])
value_strategy = st.sampled_from(
    ["a", "b", "c", "caf\u00e9", unicodedata.normalize("NFD", "caf\u00e9"), " ", "true", "false"]
)


@given(
    groups=st.sets(ids_strategy),
    picks=st.dictionaries(attribute_strategy, st.tuples(st.sets(value_strategy), st.booleans()), max_size=3),
    member_of=st.sets(ids_strategy),
    stored=st.dictionaries(attribute_strategy, value_strategy, max_size=3),
)
def test_property_matches_agrees_with_the_independent_evaluation(
    groups: set[DocumentGroupId],
    picks: dict[AttributeId, tuple[set[str], bool]],
    member_of: set[DocumentGroupId],
    stored: dict[AttributeId, str],
) -> None:
    usable = {a: (chosen, missing) for a, (chosen, missing) in picks.items() if chosen or missing}
    built = DocumentFilter.of(groups, [AttributeCondition(a, frozenset(c), m) for a, (c, m) in usable.items()])
    assert matches(built, member_of, stored) == expected(groups, usable, member_of, stored)
    assert built.is_empty == (not groups and not usable)
