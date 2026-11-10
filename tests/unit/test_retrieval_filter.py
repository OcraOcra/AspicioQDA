"""The pure retrieval-filter model (Stage A9.1b): validation, immutability, pruning and the matching predicate.

No SQLite and no Qt. The semantics tests compare ``passes`` with a second, differently written evaluation (a
hand-written truth table over every document selection, document, group selection, membership, attribute condition
and stored state of a small universe, plus a seeded random sweep and a hypothesis property), so the predicate is never
checked against itself. Hypothesis runs with ``derandomize=True`` and no example database: the same examples
on every run.
"""

import itertools
import random
import unicodedata
from collections.abc import Mapping, Set
from types import MappingProxyType
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from aspicioqda.domain import retrieval_filter
from aspicioqda.domain.attribute_values import AttributeType
from aspicioqda.domain.document_filter import EMPTY_FILTER, AttributeCondition, DocumentFilter, matches
from aspicioqda.domain.errors import ErrorCode, ValidationError
from aspicioqda.domain.ids import AttributeId, DocumentGroupId, DocumentId
from aspicioqda.domain.retrieval_filter import EMPTY_RETRIEVAL_FILTER, RetrievalFilter, check_retrieval_values, passes


def uid(n: int) -> str:
    return f"00000000-0000-4000-8000-{n:012x}"


G1, G2, G3 = DocumentGroupId(uid(1)), DocumentGroupId(uid(2)), DocumentGroupId(uid(3))
A1, A2, A3, A4 = AttributeId(uid(11)), AttributeId(uid(12)), AttributeId(uid(13)), AttributeId(uid(14))
UNKNOWN_ATTRIBUTE = AttributeId(uid(99))
D1, D2, D3, D4, D5 = (DocumentId(uid(n)) for n in (21, 22, 23, 24, 25))

E_ACUTE = chr(0xE9)
NBSP = chr(0xA0)


def condition(attribute: AttributeId, *values: str, missing: bool = False) -> AttributeCondition:
    return AttributeCondition(attribute, frozenset(values), missing)


def docs(*ids: DocumentId) -> frozenset[DocumentId]:
    return frozenset(ids)


def only_groups(*ids: DocumentGroupId) -> DocumentFilter:
    return DocumentFilter(frozenset(ids))


def reason_of(excinfo: pytest.ExceptionInfo[ValidationError]) -> object:
    return excinfo.value.detail["reason"]


# --- 1. the empty filter ------------------------------------------------------------------------------------------


def test_the_empty_filter_restricts_nothing() -> None:
    assert RetrievalFilter().is_empty and EMPTY_RETRIEVAL_FILTER.is_empty
    assert EMPTY_RETRIEVAL_FILTER == RetrievalFilter() == RetrievalFilter.of()
    assert RetrievalFilter().documents is EMPTY_FILTER and RetrievalFilter().document_ids == frozenset()
    for document in (D1, D4, DocumentId(uid(777))):  # even a document nobody has heard of
        assert passes(EMPTY_RETRIEVAL_FILTER, document, set(), {})
        assert passes(EMPTY_RETRIEVAL_FILTER, document, {G1, G2}, {A1: "x", A2: "1"})


def test_a_filter_is_empty_only_when_every_dimension_is_empty() -> None:
    assert not RetrievalFilter(docs(D1)).is_empty
    assert not RetrievalFilter(documents=only_groups(G1)).is_empty
    assert not RetrievalFilter(documents=DocumentFilter(conditions=(condition(A1, "a"),))).is_empty
    assert not RetrievalFilter(documents=DocumentFilter(conditions=(condition(A1, missing=True),))).is_empty
    assert RetrievalFilter(frozenset(), DocumentFilter()).is_empty


# --- 2 to 5. each dimension alone, and all of them ----------------------------------------------------------------


def test_a_document_only_filter_accepts_exactly_the_selected_documents_whatever_their_groups_and_values() -> None:
    chosen = RetrievalFilter(docs(D1, D3))
    for member_of, stored in ((set(), {}), ({G1}, {A1: "a"}), ({G1, G2, G3}, {A1: "a", A2: "1"})):
        assert passes(chosen, D1, member_of, stored) and passes(chosen, D3, member_of, stored)
        assert not passes(chosen, D2, member_of, stored) and not passes(chosen, D4, member_of, stored)


def test_a_group_only_filter_accepts_the_members_of_a_selected_group_of_any_document() -> None:
    by_group = RetrievalFilter(documents=only_groups(G1, G2))
    for document in (D1, D2, D3):
        assert passes(by_group, document, {G1}, {}) and passes(by_group, document, {G2, G3}, {})
        assert not passes(by_group, document, {G3}, {}) and not passes(by_group, document, set(), {})


def test_an_attribute_only_filter_accepts_the_documents_whose_stored_value_is_selected() -> None:
    by_value = RetrievalFilter(documents=DocumentFilter(conditions=(condition(A1, "a", "b"),)))
    for document in (D1, D4):
        assert passes(by_value, document, set(), {A1: "a"}) and passes(by_value, document, {G1}, {A1: "b"})
        assert not passes(by_value, document, set(), {A1: "c"}) and not passes(by_value, document, set(), {})


def test_all_three_dimensions_together() -> None:
    combined = RetrievalFilter(
        docs(D1, D2), DocumentFilter.of({G1}, [condition(A1, "a", "b"), condition(A2, missing=True)])
    )
    assert passes(combined, D1, {G1}, {A1: "a"})  # no value for A2, and "Sin valor" is selected
    assert passes(combined, D2, {G1, G3}, {A1: "b"})
    assert not passes(combined, D3, {G1}, {A1: "a"})  # not a selected document
    assert not passes(combined, D1, {G2}, {A1: "a"})  # not in a selected group
    assert not passes(combined, D1, {G1}, {A1: "c"})  # wrong value
    assert not passes(combined, D1, {G1}, {A1: "a", A2: "1"})  # A2 has a value, only "Sin valor" is selected
    assert not passes(combined, D1, {G1}, {})  # A1 has no value and "Sin valor" is not selected for A1


# --- 6 to 9. OR, AND, several groups, several attribute conditions ------------------------------------------------


def test_selected_documents_combine_with_or_and_each_one_alone_is_enough() -> None:
    for chosen in (docs(D1), docs(D2), docs(D1, D2), docs(D1, D2, D3)):
        built = RetrievalFilter(chosen)
        assert {d for d in (D1, D2, D3, D4) if passes(built, d, set(), {})} == set(chosen)
    assert len(RetrievalFilter.of([D1, D1, D2, D1]).document_ids) == 2  # a repeated document counts once


def test_the_document_dimension_and_the_group_and_attribute_dimensions_combine_with_and() -> None:
    built = RetrievalFilter(docs(D1), DocumentFilter.of({G1}, [condition(A1, "a")]))
    assert passes(built, D1, {G1}, {A1: "a"})
    assert not passes(built, D2, {G1}, {A1: "a"})  # the groups and the attribute hold, the document does not
    assert not passes(built, D1, {G2}, {A1: "a"})  # the document and the attribute hold, the group does not
    assert not passes(built, D1, {G1}, {A1: "b"})  # the document and the group hold, the attribute does not


def test_several_selected_groups_combine_with_or_and_a_document_in_all_of_them_passes_once() -> None:
    built = RetrievalFilter(docs(D1, D2), only_groups(G1, G2))
    assert passes(built, D1, {G1}, {}) and passes(built, D1, {G2}, {}) and passes(built, D2, {G1, G2, G3}, {})
    assert not passes(built, D1, {G3}, {}) and not passes(built, D3, {G1}, {})
    assert passes(built, D1, {G1, G2}, {}) is True  # a yes or no, never a count


def test_several_attribute_conditions_combine_with_and_and_the_values_of_one_attribute_with_or() -> None:
    built = RetrievalFilter(documents=DocumentFilter(conditions=(condition(A1, "a", "b"), condition(A2, "1"))))
    assert passes(built, D1, set(), {A1: "a", A2: "1"}) and passes(built, D1, set(), {A1: "b", A2: "1"})
    assert not passes(built, D1, set(), {A1: "c", A2: "1"}) and not passes(built, D1, set(), {A1: "a", A2: "2"})
    assert not passes(built, D1, set(), {A1: "a"}) and not passes(built, D1, set(), {})


# --- 10 and 11. missing is not false; text is exact ---------------------------------------------------------------


def test_a_missing_value_a_false_and_a_true_are_three_different_states() -> None:
    def selecting(*values: str, missing: bool = False) -> RetrievalFilter:
        return RetrievalFilter(docs(D1), DocumentFilter(conditions=(condition(A1, *values, missing=missing),)))

    states = {"true": {A1: "true"}, "false": {A1: "false"}, "missing": {}}
    verdict = {
        name: tuple(passes(built, D1, set(), row) for row in states.values())
        for name, built in {
            "false": selecting("false"),
            "missing": selecting(missing=True),
            "either": selecting("false", missing=True),
            "true": selecting("true"),
        }.items()
    }
    assert verdict == {  # (true, false, missing)
        "false": (False, True, False),
        "missing": (False, False, True),
        "either": (False, True, True),
        "true": (True, False, False),
    }
    for stored in ("", " ", "0", "false", "(sin valor)"):  # nothing stored ever looks like "no row"
        assert not passes(selecting(missing=True), D1, set(), {A1: stored})


def test_text_matching_is_exact_for_nfc_nfd_case_accents_and_white_space() -> None:
    nfc, nfd = "caf" + E_ACUTE, unicodedata.normalize("NFD", "caf" + E_ACUTE)
    assert nfc != nfd
    on_nfc = RetrievalFilter(docs(D1), DocumentFilter(conditions=(condition(A1, nfc),)))
    on_nfd = RetrievalFilter(docs(D1), DocumentFilter(conditions=(condition(A1, nfd),)))
    assert passes(on_nfc, D1, set(), {A1: nfc}) and not passes(on_nfc, D1, set(), {A1: nfd})
    assert passes(on_nfd, D1, set(), {A1: nfd}) and not passes(on_nfd, D1, set(), {A1: nfc})
    for other in ("Caf" + E_ACUTE, "cafe", nfc + " ", " " + nfc, nfc + NBSP, nfc + "\n"):
        assert not passes(on_nfc, D1, set(), {A1: other})
    spaces = RetrievalFilter(documents=DocumentFilter(conditions=(condition(A1, "  "),)))
    assert passes(spaces, D1, set(), {A1: "  "}) and not passes(spaces, D1, set(), {A1: " "})
    assert not passes(spaces, D1, set(), {A1: NBSP + NBSP})


def test_numbers_and_dates_are_compared_as_canonical_text_never_as_numbers() -> None:
    twenty_eight, neighbour = "1234567890123456789012345678", "1234567890123456789012345679"
    exact = RetrievalFilter(documents=DocumentFilter(conditions=(condition(A2, twenty_eight),)))
    assert passes(exact, D1, set(), {A2: twenty_eight}) and not passes(exact, D1, set(), {A2: neighbour})
    assert not passes(exact, D1, set(), {A2: str(float(twenty_eight))})
    tenth = RetrievalFilter(documents=DocumentFilter(conditions=(condition(A2, "0.1"),)))
    assert passes(tenth, D1, set(), {A2: "0.1"}) and not passes(tenth, D1, set(), {A2: "0.10"})


# --- 12. invalid input is refused, never repaired -----------------------------------------------------------------


BAD_DOCUMENT_IDS = [
    "",
    "x",
    "not-an-id",
    uid(0xAB).upper(),  # uppercase hex: a valid UUID, but not the canonical lowercase text
    uid(0xAB)[:-1] + "B",  # mixed case
    " " + uid(21),
    uid(21) + " ",
    uid(21) + "\n",
    "{" + uid(21) + "}",
    "urn:uuid:" + uid(21),
    uid(21).replace("-", ""),
    uid(21)[:-1],
    uid(21) + "0",
]


@pytest.mark.parametrize("bad", BAD_DOCUMENT_IDS)
def test_a_document_id_must_be_a_canonical_lowercase_id(bad: str) -> None:
    with pytest.raises(ValidationError) as excinfo:
        RetrievalFilter(frozenset({DocumentId(bad)}))
    assert excinfo.value.code is ErrorCode.CONSTRAINT_VIOLATION
    assert reason_of(excinfo) == "document_id_format" and excinfo.value.detail["field"] == "retrieval_filter"
    assert excinfo.value.entity_ids == ()
    assert len(bad.strip()) < 4 or bad.strip() not in str(excinfo.value)  # errors never repeat what was given
    with pytest.raises(ValidationError):
        RetrievalFilter.of([D1, DocumentId(bad)])  # one bad id among good ones refuses the whole filter


@pytest.mark.parametrize("bad", BAD_DOCUMENT_IDS)
def test_the_document_id_rule_is_exactly_the_one_document_filter_applies_to_group_ids(bad: str) -> None:
    """One rule for ids across the two models: the same text is accepted by both or refused by both."""
    for text in (bad, uid(21), uid(0xAB).upper()):

        def accepted(build: Any, text: str = text) -> bool:
            try:
                build(text)
            except ValidationError:
                return False
            return True

        assert accepted(lambda t: RetrievalFilter(frozenset({t}))) == accepted(lambda t: DocumentFilter(frozenset({t})))


@pytest.mark.parametrize("bad", [1, None, b"x", 1.5, ("a",), True])
def test_document_ids_that_are_not_text_are_refused(bad: Any) -> None:
    with pytest.raises(ValidationError) as excinfo:
        RetrievalFilter(frozenset({bad}))
    assert reason_of(excinfo) == "document_id_format"


@pytest.mark.parametrize("bad", [[D1], {D1}, (D1,), "abc", None, {D1: 1}])
def test_the_document_selection_must_be_a_frozenset(bad: Any) -> None:
    with pytest.raises(ValidationError) as excinfo:
        RetrievalFilter(bad)
    assert reason_of(excinfo) == "document_ids_not_a_frozenset"


@pytest.mark.parametrize("bad", [None, "x", {}, [], object(), frozenset({G1}), 3])
def test_the_group_and_attribute_part_must_be_a_document_filter(bad: Any) -> None:
    with pytest.raises(ValidationError) as excinfo:
        RetrievalFilter(frozenset(), bad)
    assert reason_of(excinfo) == "documents_not_a_document_filter"


def test_the_checks_of_the_nested_document_filter_are_kept_and_never_weakened() -> None:
    """A DocumentFilter that breaks its own rules cannot exist, so no retrieval filter can hold one."""
    with pytest.raises(ValidationError) as excinfo:
        DocumentFilter(frozenset({"NOT-AN-ID"}))  # type: ignore[arg-type]
    assert reason_of(excinfo) == "group_id_format" and excinfo.value.detail["field"] == "document_filter"
    with pytest.raises(ValidationError):
        AttributeCondition(A1, frozenset())
    with pytest.raises(ValidationError):
        DocumentFilter(conditions=(condition(A1, "a"), condition(A1, "b")))
    assert RetrievalFilter(documents=DocumentFilter.of({G1}, [condition(A2, "b"), condition(A1, "a")])).documents == (
        DocumentFilter.of({G1}, [condition(A1, "a"), condition(A2, "b")])
    )


TYPES: dict[AttributeId, AttributeType] = {
    A1: AttributeType.TEXT,
    A2: AttributeType.NUMBER,
    A3: AttributeType.DATE,
    A4: AttributeType.BOOLEAN,
}


def test_values_are_checked_canonical_for_their_attribute_type_by_the_document_filter_check() -> None:
    ok = RetrievalFilter(docs(D1), DocumentFilter(conditions=(condition(A1, "texto"), condition(A2, "-0.5"))))
    check_retrieval_values(ok, TYPES)
    check_retrieval_values(EMPTY_RETRIEVAL_FILTER, {})
    for attribute, value, reason in (
        (A2, "1.50", "not_canonical_number"),
        (A3, "2026-02-30", "not_a_calendar_date"),
        (A4, "True", "not_boolean"),
        (A1, "", "empty"),
    ):
        bad = RetrievalFilter(docs(D1), DocumentFilter(conditions=(condition(attribute, value),)))
        with pytest.raises(ValidationError) as excinfo:
            check_retrieval_values(bad, TYPES)
        assert reason_of(excinfo) == reason and excinfo.value.entity_ids == (attribute,)


def test_an_unknown_attribute_is_reference_not_found_and_unknown_documents_are_not_looked_up_here() -> None:
    unknown = RetrievalFilter(documents=DocumentFilter(conditions=(condition(UNKNOWN_ATTRIBUTE, "x"),)))
    with pytest.raises(ValidationError) as excinfo:
        check_retrieval_values(unknown, TYPES)
    assert excinfo.value.code is ErrorCode.REFERENCE_NOT_FOUND and excinfo.value.entity_ids == (UNKNOWN_ATTRIBUTE,)
    check_retrieval_values(RetrievalFilter(docs(D5), only_groups(G3)), TYPES)  # existence is the application's check


# --- 13. immutable and deterministic ------------------------------------------------------------------------------


def test_a_retrieval_filter_is_an_immutable_value() -> None:
    built = RetrievalFilter.of({D1}, DocumentFilter.of({G1}, [condition(A1, "a")]))
    with pytest.raises(AttributeError):
        built.document_ids = frozenset()  # type: ignore[misc]
    with pytest.raises(AttributeError):
        built.documents = EMPTY_FILTER  # type: ignore[misc]
    with pytest.raises(AttributeError):
        built.extra = 1  # type: ignore[attr-defined]
    assert built == RetrievalFilter.of({D1}, DocumentFilter.of({G1}, [condition(A1, "a")]))
    assert built != EMPTY_RETRIEVAL_FILTER and built != RetrievalFilter.of({D2}, built.documents)
    assert {built, RetrievalFilter.of([D1], built.documents)} == {built}  # hashable, one value


def test_equality_and_hash_do_not_depend_on_the_order_things_were_given_in() -> None:
    parts = [condition(A3, "c"), condition(A1, "a"), condition(A2, "b")]
    reference = RetrievalFilter.of([D1, D2, D3], DocumentFilter.of({G1, G2}, parts))
    for ids, groups in itertools.product(itertools.permutations([D1, D2, D3]), itertools.permutations([G1, G2])):
        for ordered in itertools.permutations(parts):
            built = RetrievalFilter.of(ids, DocumentFilter.of(groups, ordered))
            assert built == reference and hash(built) == hash(reference)


def test_matching_is_deterministic_and_changes_none_of_its_inputs() -> None:
    built = RetrievalFilter(docs(D1, D2), DocumentFilter.of({G1}, [condition(A1, "a", missing=True)]))
    memberships: set[str] = {G1, G2}
    values: dict[AttributeId, str] = {A2: "x"}
    answers = {passes(built, D1, memberships, values) for _ in range(5)}
    assert answers == {True}
    assert memberships == {G1, G2} and values == {A2: "x"}
    assert built == RetrievalFilter(docs(D1, D2), DocumentFilter.of({G1}, [condition(A1, "a", missing=True)]))
    # any read-only mapping and set will do
    assert passes(built, D1, frozenset({G1}), MappingProxyType({A1: "a"}))


def test_passes_delegates_the_group_and_attribute_rules_to_the_document_filter_predicate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[DocumentFilter, object, object]] = []

    def spy(criteria: DocumentFilter, memberships: Set[str], values: Mapping[AttributeId, str]) -> bool:
        calls.append((criteria, memberships, values))
        return len(calls) % 2 == 1  # alternately accept and refuse: the verdict is the delegate's, unchanged

    monkeypatch.setattr(retrieval_filter, "matches", spy)
    nested = DocumentFilter.of({G1}, [condition(A1, "a")])
    built = RetrievalFilter(docs(D1), nested)
    memberships, values = {G2}, {A1: "zzz"}  # would be rejected by the real predicate
    assert passes(built, D1, memberships, values) is True and passes(built, D1, memberships, values) is False
    assert calls[0][0] is nested and calls[0][1] is memberships and calls[0][2] is values
    count = len(calls)
    assert passes(built, D2, memberships, values) is False  # a document not selected never reaches the delegate
    assert len(calls) == count


def test_without_selected_documents_passes_is_exactly_the_document_filter_predicate() -> None:
    nested = DocumentFilter.of({G1, G2}, [condition(A1, "a", missing=True), condition(A2, "1")])
    built = RetrievalFilter(documents=nested)
    memberships: tuple[set[str], ...] = (set(), {G1}, {G3}, {G1, G2})
    for member_of in memberships:
        for stored in ({}, {A1: "a"}, {A2: "1"}, {A1: "a", A2: "1"}, {A1: "b", A2: "1"}):
            for document in (D1, D5):
                assert passes(built, document, set(member_of), stored) == matches(nested, set(member_of), stored)


# --- 14. explicit pruning, without mutation -----------------------------------------------------------------------


def test_pruning_drops_only_unknown_references_and_never_changes_the_original() -> None:
    original = RetrievalFilter(
        docs(D1, D2, D3), DocumentFilter.of({G1, G2}, [condition(A1, "a", "b"), condition(A2, "c", missing=True)])
    )
    snapshot = (original.document_ids, original.documents)
    kept = original.restricted_to({D2, D5}, {G2}, {A2})
    assert kept == RetrievalFilter(docs(D2), DocumentFilter.of({G2}, [condition(A2, "c", missing=True)]))
    assert (original.document_ids, original.documents) == snapshot and kept is not original
    assert original.restricted_to({D1, D2, D3}, {G1, G2}, {A1, A2}) == original
    assert original.restricted_to(set(), set(), set()) == EMPTY_RETRIEVAL_FILTER


def test_pruning_keeps_every_selected_value_of_a_kept_condition_and_accepts_any_collection() -> None:
    original = RetrievalFilter(docs(D1), DocumentFilter.of({G1}, [condition(A1, "gone", "kept")]))
    for known in ([D1], {D1}, frozenset({D1}), (D1,), {D1: 0}.keys()):
        kept = original.restricted_to(known, [G1], (A1,))
        assert kept == original  # a value that nobody holds any more is the caller's business, not pruned
    assert original.restricted_to([D1], [G1], ()).documents == DocumentFilter(frozenset({G1}))


def test_pruning_is_a_separate_explicit_step_validation_and_matching_never_prune() -> None:
    stale = RetrievalFilter(docs(D5), DocumentFilter.of({G3}, [condition(UNKNOWN_ATTRIBUTE, "x")]))
    assert stale.document_ids == docs(D5) and stale.documents.group_ids == frozenset({G3})  # construction keeps them
    assert not passes(stale, D1, {G3}, {UNKNOWN_ATTRIBUTE: "x"})  # D1 is not selected: nothing is dropped to help
    assert passes(stale, D5, {G3}, {UNKNOWN_ATTRIBUTE: "x"})
    with pytest.raises(ValidationError) as excinfo:
        check_retrieval_values(stale, TYPES)  # fails closed instead of ignoring the unknown attribute
    assert excinfo.value.code is ErrorCode.REFERENCE_NOT_FOUND
    assert stale.restricted_to(set(), set(), set()) == EMPTY_RETRIEVAL_FILTER  # only the explicit call prunes


# --- 15. an empty dimension imposes no restriction ----------------------------------------------------------------


def test_emptying_one_dimension_removes_exactly_that_restriction() -> None:
    nested = DocumentFilter.of({G1}, [condition(A1, "a")])
    full = RetrievalFilter(docs(D1), nested)
    no_documents = RetrievalFilter(frozenset(), nested)
    no_groups = RetrievalFilter(docs(D1), DocumentFilter(conditions=nested.conditions))
    no_attributes = RetrievalFilter(docs(D1), DocumentFilter(nested.group_ids))
    cases = [
        (D1, {G1}, {A1: "a"}),
        (D2, {G1}, {A1: "a"}),
        (D1, {G2}, {A1: "a"}),
        (D1, {G1}, {A1: "b"}),
        (D2, set(), {}),
    ]
    for document, member_of, stored in cases:
        assert passes(no_documents, document, member_of, stored) == (G1 in member_of and stored.get(A1) == "a")
        assert passes(no_groups, document, member_of, stored) == (document == D1 and stored.get(A1) == "a")
        assert passes(no_attributes, document, member_of, stored) == (document == D1 and G1 in member_of)
        assert passes(full, document, member_of, stored) == (
            document == D1 and G1 in member_of and stored.get(A1) == "a"
        )


def test_a_missing_only_condition_is_a_selection_not_an_empty_dimension() -> None:
    only_missing = RetrievalFilter(documents=DocumentFilter(conditions=(condition(A1, missing=True),)))
    assert not only_missing.is_empty
    assert passes(only_missing, D1, set(), {}) and not passes(only_missing, D1, set(), {A1: "a"})


# --- 16. an independent evaluation: every state of a small universe -----------------------------------------------


GROUPS_UNIVERSE = (G1, G2)
SELECTABLE_DOCUMENTS = (D1, D2, D3)
VALUE_UNIVERSE: dict[AttributeId, tuple[str, ...]] = {A1: ("a", "b"), A2: ("true", "false")}


def expected(
    selected_documents: Set[str],
    document: str,
    selected_groups: Set[str],
    member_of: Set[str],
    picks: Mapping[AttributeId, tuple[Set[str], bool]],
    stored: Mapping[AttributeId, str],
) -> bool:
    """The rule written out once more, in a different shape: each attribute condition becomes the set of stored states
    it accepts (the chosen texts, plus "no row" when selected) and the stored state must be in it."""
    document_ok = len(selected_documents) == 0 or document in selected_documents
    group_ok = len(selected_groups) == 0 or any(group in member_of for group in selected_groups)
    attributes_ok = True
    for attribute, (chosen, missing) in picks.items():
        accepted: set[str | None] = set(chosen)
        if missing:
            accepted.add(None)
        attributes_ok = attributes_ok and (stored.get(attribute) in accepted)
    return document_ok and group_ok and attributes_ok


def subsets[T](items: tuple[T, ...]) -> list[set[T]]:
    return [set(c) for r in range(len(items) + 1) for c in itertools.combinations(items, r)]


def condition_options(values: tuple[str, ...]) -> list[tuple[set[str], bool] | None]:
    options: list[tuple[set[str], bool] | None] = [None]
    options.extend((chosen, missing) for chosen in subsets(values) for missing in (False, True) if chosen or missing)
    return options


def test_every_filter_against_every_document_state_of_a_small_universe() -> None:
    document_choices = subsets(SELECTABLE_DOCUMENTS)  # 8
    group_choices = subsets(GROUPS_UNIVERSE)  # 4
    options = {a: condition_options(v) for a, v in VALUE_UNIVERSE.items()}  # 8 each
    memberships = subsets(GROUPS_UNIVERSE)  # 4
    candidates = (D1, D2, D3, D4)  # D4 can never be selected
    stored_states = [
        {a: v for a, v in zip(VALUE_UNIVERSE, combo, strict=True) if v is not None}
        for combo in itertools.product(*[(None, *values, "zzz") for values in VALUE_UNIVERSE.values()])
    ]  # 16
    filters = 0
    checked = 0
    for selected in document_choices:
        for groups in group_choices:
            for pick_a1, pick_a2 in itertools.product(options[A1], options[A2]):
                picks = {a: p for a, p in ((A1, pick_a1), (A2, pick_a2)) if p is not None}
                built = RetrievalFilter.of(
                    selected,
                    DocumentFilter.of(groups, [AttributeCondition(a, frozenset(c), m) for a, (c, m) in picks.items()]),
                )
                filters += 1
                assert built.is_empty == (not selected and not groups and not picks)
                for document in candidates:
                    for member_of in memberships:
                        for stored in stored_states:
                            want = expected(selected, document, groups, member_of, picks, stored)
                            assert passes(built, document, member_of, stored) == want
                            checked += 1
    assert filters == 8 * 4 * 8 * 8 == 2048
    assert checked == filters * 4 * 4 * 16 == 524_288


def test_a_seeded_random_sweep_agrees_with_the_independent_evaluation() -> None:
    rng = random.Random(20261110)  # a fixed seed: the same 3000 filters on every run
    texts = ["a", "b", "c", "caf" + E_ACUTE, unicodedata.normalize("NFD", "caf" + E_ACUTE), " ", NBSP, "true", "false"]
    attributes = (A1, A2, A3)
    documents = (D1, D2, D3, D4, D5)
    groups_all = (G1, G2, G3)
    for _ in range(3000):
        selected = {d for d in documents if rng.random() < 0.4}
        selected_groups = {g for g in groups_all if rng.random() < 0.4}
        picks: dict[AttributeId, tuple[set[str], bool]] = {}
        for attribute in attributes:
            chosen = {t for t in texts if rng.random() < 0.25}
            missing = rng.random() < 0.3
            if chosen or missing:
                picks[attribute] = (chosen, missing)
        built = RetrievalFilter.of(
            selected,
            DocumentFilter.of(selected_groups, [AttributeCondition(a, frozenset(c), m) for a, (c, m) in picks.items()]),
        )
        for _ in range(8):
            document = rng.choice(documents)
            member_of = {g for g in groups_all if rng.random() < 0.5}
            stored = {a: rng.choice(texts) for a in attributes if rng.random() < 0.6}
            assert passes(built, document, member_of, stored) == expected(
                selected, document, selected_groups, member_of, picks, stored
            )


document_strategy = st.sampled_from([D1, D2, D3, D4, D5])
group_strategy = st.sampled_from([G1, G2, G3])
attribute_strategy = st.sampled_from([A1, A2, A3])
value_strategy = st.sampled_from(
    ["a", "b", "c", "caf" + E_ACUTE, unicodedata.normalize("NFD", "caf" + E_ACUTE), " ", NBSP, "true", "false"]
)


@settings(derandomize=True, database=None, max_examples=400, deadline=None)
@given(
    selected=st.sets(document_strategy),
    document=document_strategy,
    selected_groups=st.sets(group_strategy),
    picks=st.dictionaries(attribute_strategy, st.tuples(st.sets(value_strategy), st.booleans()), max_size=3),
    member_of=st.sets(group_strategy),
    stored=st.dictionaries(attribute_strategy, value_strategy, max_size=3),
)
def test_property_passes_agrees_with_the_independent_evaluation_and_every_dimension_only_narrows(
    selected: set[DocumentId],
    document: DocumentId,
    selected_groups: set[DocumentGroupId],
    picks: dict[AttributeId, tuple[set[str], bool]],
    member_of: set[DocumentGroupId],
    stored: dict[AttributeId, str],
) -> None:
    usable = {a: (chosen, missing) for a, (chosen, missing) in picks.items() if chosen or missing}
    nested = DocumentFilter.of(
        selected_groups, [AttributeCondition(a, frozenset(c), m) for a, (c, m) in usable.items()]
    )
    built = RetrievalFilter.of(selected, nested)
    verdict = passes(built, document, member_of, stored)
    assert verdict == expected(selected, document, selected_groups, member_of, usable, stored)
    assert built.is_empty == (not selected and not selected_groups and not usable)
    # every dimension only narrows: dropping the document restriction can only let more documents through
    assert (not verdict) or passes(RetrievalFilter(frozenset(), nested), document, member_of, stored)
    assert (not verdict) or passes(RetrievalFilter(frozenset(selected), EMPTY_FILTER), document, member_of, stored)
