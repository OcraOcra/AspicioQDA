"""Document-navigator filtering (Stage A7.6): ``document_filter_options`` and ``filter_documents``, synthetic data.

The expectations come from an **independent SQL oracle**: a plain read-only ``sqlite3`` connection, ``EXISTS`` and
``NOT EXISTS`` predicates written per condition in this file, never the production matching function. The seeded
combinations (more than 300) are compared with it, and the targeted cases cover each rule of the accepted semantics
(groups OR, attributes AND, values OR, "Sin valor" = no row, exact canonical equality).
"""

import hashlib
import random
import sqlite3
import unicodedata
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from aspicioqda.app import document_filters
from aspicioqda.app.attributes import (
    attribute_definitions,
    create_attribute,
    delete_attribute,
    document_attributes,
    set_document_attributes,
)
from aspicioqda.app.commands import import_text_document
from aspicioqda.app.document_filters import (
    DocumentFilterOptions,
    ambiguity_key,
    ambiguous_values,
    document_filter_options,
    filter_documents,
    include_selected,
)
from aspicioqda.app.groups import (
    create_document_group,
    delete_document_group,
    document_groups,
    set_group_members,
)
from aspicioqda.app.queries import list_documents
from aspicioqda.app.session import ProjectSession, session_store
from aspicioqda.domain.attribute_values import AttributeType
from aspicioqda.domain.document_filter import EMPTY_FILTER, AttributeCondition, DocumentFilter
from aspicioqda.domain.errors import AppError, ErrorCode, ValidationError
from aspicioqda.domain.ids import AttributeId, DocumentGroupId, DocumentId
from aspicioqda.storage import repo
from aspicioqda.storage.integrity import check_full

type WriteSource = Callable[[str, bytes], Path]

NFC = "Sector caf\u00e9"
NFD = unicodedata.normalize("NFD", NFC)
QT_SENSITIVE = "uno\u00a0dos\r\ntres\u2028cuatro\u2029cinco\ufffcseis\u200bsiete"
TWENTY_EIGHT = "1234567890123456789012345678"
NEIGHBOUR = "1234567890123456789012345679"
SECRET = "valor secreto del participante 7"


def oracle_rows(path: Path, sql: str, parameters: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        return [tuple(row) for row in conn.execute(sql, parameters).fetchall()]
    finally:
        conn.close()


def oracle_ids(
    path: Path, group_ids: set[DocumentGroupId], conditions: dict[AttributeId, tuple[set[str], bool]]
) -> list[str]:
    """The expected ids: one EXISTS (or NOT EXISTS) clause per group portion and per attribute condition."""
    clauses: list[str] = []
    parameters: list[Any] = []
    if group_ids:
        marks = ",".join("?" * len(group_ids))
        clauses.append(
            f"EXISTS (SELECT 1 FROM document_group_member m WHERE m.document_id = d.id AND m.group_id IN ({marks}))"
        )
        parameters.extend(sorted(group_ids))
    for attribute_id, (values, missing) in sorted(conditions.items()):
        alternatives: list[str] = []
        if values:
            marks = ",".join("?" * len(values))
            alternatives.append(
                "EXISTS (SELECT 1 FROM document_attribute_value v WHERE v.document_id = d.id"
                f" AND v.attribute_id = ? AND v.value IN ({marks}))"
            )
            parameters.append(attribute_id)
            parameters.extend(sorted(values))
        if missing:
            alternatives.append(
                "NOT EXISTS (SELECT 1 FROM document_attribute_value v"
                " WHERE v.document_id = d.id AND v.attribute_id = ?)"
            )
            parameters.append(attribute_id)
        clauses.append("(" + " OR ".join(alternatives) + ")")
    where = " AND ".join(clauses) if clauses else "1"
    sql = f"SELECT d.id FROM document d WHERE {where} ORDER BY d.created_at, d.id"
    return [row[0] for row in oracle_rows(path, sql, tuple(parameters))]


def criteria_of(groups: set[DocumentGroupId], conditions: dict[AttributeId, tuple[set[str], bool]]) -> DocumentFilter:
    return DocumentFilter.of(
        groups, [AttributeCondition(a, frozenset(values), missing) for a, (values, missing) in conditions.items()]
    )


def check(
    session: ProjectSession,
    path: Path,
    groups: set[DocumentGroupId],
    conditions: dict[AttributeId, tuple[set[str], bool]],
) -> None:
    found = filter_documents(session, criteria_of(groups, conditions))
    assert list(found.document_ids) == oracle_ids(path, groups, conditions)
    assert len(set(found.document_ids)) == len(found.document_ids)  # each document once
    assert found.total == len(list_documents(session))


class World:
    """A small synthetic project: documents, groups and one attribute of each type with values."""

    def __init__(self, session: ProjectSession, write_source: WriteSource, path: Path, documents: int = 6) -> None:
        self.session, self.path = session, path
        self.docs: list[DocumentId] = [
            import_text_document(
                session, write_source(f"doc{i}.txt", f"Documento {i}\n".encode()), name=f"Doc {i}"
            ).document_id
            for i in range(documents)
        ]
        self.groups: list[DocumentGroupId] = [create_document_group(session, f"Grupo {n}") for n in range(3)]
        self.text = create_attribute(session, "Sector", AttributeType.TEXT)
        self.number = create_attribute(session, "Cifra", AttributeType.NUMBER)
        self.date = create_attribute(session, "Fecha", AttributeType.DATE)
        self.flag = create_attribute(session, "Activo", AttributeType.BOOLEAN)
        self.pools: dict[str, list[str]] = {}  # the values the seeded variant draws from, by attribute kind
        self.attribute_by_pool: dict[str, AttributeId] = {}

    def members(self, group: int, indices: list[int]) -> None:
        set_group_members(
            self.session, self.groups[group], expected_members=(), members=[self.docs[i] for i in indices]
        )

    def assign(self, index: int, values: dict[AttributeId, str | None]) -> None:
        current = document_attributes(self.session, self.docs[index]).stored
        set_document_attributes(self.session, self.docs[index], expected_values=current, changes=values)


@pytest.fixture
def world(session: ProjectSession, write_source: WriteSource, project_path: Path) -> World:
    return World(session, write_source, project_path)


# --- an empty filter, an empty project -------------------------------------------------------------------------------


def test_an_empty_filter_returns_every_document_in_the_ordinary_list_order(world: World) -> None:
    found = filter_documents(world.session, EMPTY_FILTER)
    assert list(found.document_ids) == world.docs  # the documents were imported in this order
    assert list(found.document_ids) == [d.document_id for d in list_documents(world.session)]
    assert found.total == 6 and found.criteria == EMPTY_FILTER
    assert list(found.document_ids) == oracle_ids(world.path, set(), {})


def test_an_empty_project_has_empty_results_and_options(session: ProjectSession) -> None:
    assert filter_documents(session, EMPTY_FILTER).document_ids == ()
    assert filter_documents(session, EMPTY_FILTER).total == 0
    options = document_filter_options(session)
    assert options == DocumentFilterOptions(0, (), ())
    group = create_document_group(session, "Vacio")
    attribute = create_attribute(session, "Sin documentos", AttributeType.TEXT)
    found = filter_documents(session, DocumentFilter.of({group}, [AttributeCondition(attribute, frozenset(), True)]))
    assert found.document_ids == () and found.total == 0
    options = document_filter_options(session)
    assert options.document_count == 0 and options.groups[0].member_count == 0
    assert options.attributes[0].values == () and options.attributes[0].missing_count == 0


# --- groups -----------------------------------------------------------------------------------------------------------


def test_one_group_and_overlapping_groups_return_each_document_once(world: World) -> None:
    world.members(0, [0, 1, 2])
    world.members(1, [2, 3])
    one = filter_documents(world.session, DocumentFilter(frozenset({world.groups[0]})))
    assert one.document_ids == (world.docs[0], world.docs[1], world.docs[2])
    both = filter_documents(world.session, DocumentFilter(frozenset({world.groups[0], world.groups[1]})))
    assert both.document_ids == tuple(world.docs[:4])  # document 2 is in both groups and appears once
    assert len(both.document_ids) == len(set(both.document_ids))
    empty_group = filter_documents(world.session, DocumentFilter(frozenset({world.groups[2]})))
    assert empty_group.document_ids == () and empty_group.total == 6
    for selected in ({0}, {1}, {2}, {0, 1}, {0, 2}, {1, 2}, {0, 1, 2}):
        check(world.session, world.path, {world.groups[i] for i in selected}, {})


def test_group_results_follow_the_document_list_order_not_the_membership_order(world: World) -> None:
    world.members(0, [5, 1, 3, 0])
    found = filter_documents(world.session, DocumentFilter(frozenset({world.groups[0]})))
    assert list(found.document_ids) == [d for d in world.docs if d in {world.docs[i] for i in (5, 1, 3, 0)}]


# --- attributes -------------------------------------------------------------------------------------------------------


def test_missing_false_and_true_are_three_distinct_states(world: World) -> None:
    world.assign(0, {world.flag: "true"})
    world.assign(1, {world.flag: "false"})  # documents 2.. have no row at all

    def ids(values: set[str], missing: bool) -> list[DocumentId]:
        return list(filter_documents(world.session, criteria_of(set(), {world.flag: (values, missing)})).document_ids)

    assert ids({"true"}, False) == [world.docs[0]]
    assert ids({"false"}, False) == [world.docs[1]]
    assert ids(set(), True) == world.docs[2:]  # a missing-only condition is valid and excludes false
    assert ids({"false"}, True) == world.docs[1:]
    assert ids({"true", "false"}, False) == world.docs[:2]
    assert ids({"true", "false"}, True) == world.docs
    for values, missing in (({"true"}, False), ({"false"}, False), (set(), True), ({"false"}, True)):
        check(world.session, world.path, set(), {world.flag: (values, missing)})


def test_attributes_combine_with_and_values_of_one_attribute_with_or_groups_and_attributes_with_and(
    world: World,
) -> None:
    world.members(0, [0, 1, 2, 3])
    for index, (sector, number) in enumerate([("A", "1"), ("B", "1"), ("A", "2"), ("C", "1"), ("A", "1"), ("B", "2")]):
        world.assign(index, {world.text: sector, world.number: number})
    cases: list[tuple[set[DocumentGroupId], dict[AttributeId, tuple[set[str], bool]]]] = [
        (set(), {world.text: ({"A", "B"}, False)}),
        (set(), {world.text: ({"A"}, False), world.number: ({"1"}, False)}),
        (set(), {world.text: ({"A", "B"}, False), world.number: ({"1", "2"}, False)}),
        ({world.groups[0]}, {world.text: ({"A"}, False)}),
        ({world.groups[0]}, {world.text: ({"A"}, False), world.number: ({"2"}, False)}),
    ]
    for groups, conditions in cases:
        check(world.session, world.path, groups, conditions)
    only = filter_documents(
        world.session, criteria_of(set(), {world.text: ({"A"}, False), world.number: ({"1"}, False)})
    )
    assert only.document_ids == (world.docs[0], world.docs[4])
    narrowed = filter_documents(
        world.session, criteria_of({world.groups[0]}, {world.text: ({"A"}, False), world.number: ({"1"}, False)})
    )
    assert narrowed.document_ids == (world.docs[0],)


def test_text_matching_is_exact_for_nfc_nfd_whitespace_case_and_qt_sensitive_content(world: World) -> None:
    values = [NFC, NFD, NFC + " ", " " + NFC, NFC.lower(), "  ", QT_SENSITIVE]
    holders: dict[str, DocumentId] = {}
    for index, value in enumerate(values[:6]):
        world.assign(index, {world.text: value})
        holders[value] = world.docs[index]
    extra = import_text_document(world.session, extra_source(world), name="Extra").document_id
    set_document_attributes(world.session, extra, expected_values={}, changes={world.text: QT_SENSITIVE})
    holders[QT_SENSITIVE] = extra
    assert len(set(values)) == len(values)  # seven different stored texts
    for value in values:
        found = filter_documents(world.session, criteria_of(set(), {world.text: ({value}, False)}))
        assert found.document_ids == (holders[value],), value  # each one finds exactly its own document
        check(world.session, world.path, set(), {world.text: ({value}, False)})
    nfc_hits = filter_documents(world.session, criteria_of(set(), {world.text: ({NFC}, False)})).document_ids
    nfd_hits = filter_documents(world.session, criteria_of(set(), {world.text: ({NFD}, False)})).document_ids
    assert nfc_hits == (world.docs[0],) and nfd_hits == (world.docs[1],)  # never equal
    both = filter_documents(world.session, criteria_of(set(), {world.text: ({NFC, NFD}, False)}))
    assert both.document_ids == (world.docs[0], world.docs[1])
    assert filter_documents(world.session, criteria_of(set(), {world.text: ({"A\u0301"}, False)})).document_ids == ()


def extra_source(world: World) -> Path:
    path = world.path.parent / "extra.txt"
    path.write_bytes(b"extra\n")
    return path


def test_a_28_digit_decimal_is_compared_exactly_and_is_not_equal_to_its_neighbour(world: World) -> None:
    world.assign(0, {world.number: TWENTY_EIGHT})
    world.assign(1, {world.number: NEIGHBOUR})
    world.assign(2, {world.number: "0.1"})
    world.assign(3, {world.number: "-12.5"})
    assert filter_documents(
        world.session, criteria_of(set(), {world.number: ({TWENTY_EIGHT}, False)})
    ).document_ids == (world.docs[0],)
    assert filter_documents(world.session, criteria_of(set(), {world.number: ({NEIGHBOUR}, False)})).document_ids == (
        world.docs[1],
    )
    both = criteria_of(set(), {world.number: ({TWENTY_EIGHT, NEIGHBOUR}, False)})
    assert filter_documents(world.session, both).document_ids == (world.docs[0], world.docs[1])
    with pytest.raises(ValidationError):  # "0.10" is not the canonical text of 0.1: refused, never rounded to match
        filter_documents(world.session, criteria_of(set(), {world.number: ({"0.10"}, False)}))
    check(world.session, world.path, set(), {world.number: ({TWENTY_EIGHT, "0.1", "-12.5"}, True)})


def test_dates_match_only_their_exact_iso_text(world: World) -> None:
    world.assign(0, {world.date: "2026-11-07"})
    world.assign(1, {world.date: "2026-11-08"})
    world.assign(2, {world.date: "0001-01-01"})
    world.assign(3, {world.date: "9999-12-31"})
    for day, expected in (("2026-11-07", 0), ("2026-11-08", 1), ("0001-01-01", 2), ("9999-12-31", 3)):
        found = filter_documents(world.session, criteria_of(set(), {world.date: ({day}, False)}))
        assert found.document_ids == (world.docs[expected],)
    assert filter_documents(world.session, criteria_of(set(), {world.date: ({"2026-11-09"}, False)})).document_ids == ()
    for bad in ("07/11/2026", "2026-2-3", "2026-02-30", "2026-11-07T00:00:00", "2026-11"):
        with pytest.raises(ValidationError):
            filter_documents(world.session, criteria_of(set(), {world.date: ({bad}, False)}))


# --- references and values fail closed -------------------------------------------------------------------------------


def test_unknown_group_and_attribute_ids_are_reference_not_found_never_ignored(world: World) -> None:
    unknown_group = DocumentGroupId("00000000-0000-4000-8000-0000000000aa")
    unknown_attribute = AttributeId("00000000-0000-4000-8000-0000000000bb")
    with pytest.raises(ValidationError) as group_error:
        filter_documents(world.session, DocumentFilter(frozenset({world.groups[0], unknown_group})))
    assert group_error.value.code is ErrorCode.REFERENCE_NOT_FOUND
    assert group_error.value.entity_ids == (unknown_group,) and group_error.value.detail["entity"] == "document_group"
    with pytest.raises(ValidationError) as attribute_error:
        filter_documents(world.session, criteria_of(set(), {unknown_attribute: ({"x"}, False)}))
    assert attribute_error.value.code is ErrorCode.REFERENCE_NOT_FOUND
    assert attribute_error.value.entity_ids == (unknown_attribute,)
    with pytest.raises(ValidationError) as missing_only:
        filter_documents(world.session, criteria_of(set(), {unknown_attribute: (set(), True)}))
    assert missing_only.value.code is ErrorCode.REFERENCE_NOT_FOUND


def test_a_deleted_group_or_attribute_is_unknown_afterwards_not_silently_ignored(world: World) -> None:
    world.members(0, [0, 1])
    world.assign(0, {world.text: "A"})
    group_view = next(g for g in document_groups(world.session) if g.group_id == world.groups[0])
    delete_document_group(world.session, world.groups[0], expected=group_view)
    definition = next(a for a in attribute_definitions(world.session) if a.attribute_id == world.text)
    delete_attribute(world.session, world.text, expected=definition)
    with pytest.raises(ValidationError) as group_error:
        filter_documents(world.session, DocumentFilter(frozenset({world.groups[0]})))
    assert group_error.value.code is ErrorCode.REFERENCE_NOT_FOUND
    with pytest.raises(ValidationError) as attribute_error:
        filter_documents(world.session, criteria_of(set(), {world.text: ({"A"}, False)}))
    assert attribute_error.value.code is ErrorCode.REFERENCE_NOT_FOUND
    assert len(filter_documents(world.session, EMPTY_FILTER).document_ids) == 6


@pytest.mark.parametrize(
    ("attribute", "value"),
    [
        ("number", "1.50"),
        ("number", "1e3"),
        ("number", "+1"),
        ("number", "-0"),
        ("number", "1" * 29),
        ("date", "2026-02-30"),
        ("date", "26-11-07"),
        ("boolean", "True"),
        ("boolean", "1"),
        ("text", ""),
        ("text", "a\x00b"),
        ("text", "x" * 1001),
    ],
)
def test_non_canonical_filter_values_are_rejected_not_repaired(world: World, attribute: str, value: str) -> None:
    attribute_id = {"text": world.text, "number": world.number, "date": world.date, "boolean": world.flag}[attribute]
    with pytest.raises(ValidationError) as excinfo:
        filter_documents(world.session, criteria_of(set(), {attribute_id: ({value}, False)}))
    assert excinfo.value.entity_ids == (attribute_id,)
    assert len(value) < 4 or value not in str(excinfo.value)  # the value is never repeated


def test_invalid_criteria_objects_are_refused(world: World) -> None:
    with pytest.raises(ValidationError):
        filter_documents(world.session, {"groups": []})  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        filter_documents(world.session, None)  # type: ignore[arg-type]


def test_errors_never_hold_values_names_or_group_text(world: World) -> None:
    world.assign(0, {world.text: SECRET})
    with pytest.raises(AppError) as excinfo:
        filter_documents(world.session, criteria_of(set(), {world.number: ({SECRET}, False)}))
    rendered = f"{excinfo.value} {excinfo.value!r} {dict(excinfo.value.detail)!r} {excinfo.value.entity_ids!r}"
    assert SECRET not in rendered and "Sector" not in rendered and "Cifra" not in rendered


# --- a selected value nobody holds any more --------------------------------------------------------------------------


def test_a_selected_value_that_vanished_is_kept_with_count_zero_and_matches_nothing(world: World) -> None:
    world.assign(0, {world.text: "A"})
    world.assign(1, {world.text: "B"})
    selection = criteria_of(set(), {world.text: ({"A", "B"}, False)})
    assert filter_documents(world.session, selection).document_ids == (world.docs[0], world.docs[1])
    world.assign(0, {world.text: None})  # clear A
    world.assign(1, {world.text: "C"})  # B is gone as well
    options = document_filter_options(world.session)
    (sector,) = [a for a in options.attributes if a.attribute_id == world.text]
    assert {choice.value for choice in sector.values} == {"C"}  # the stored distinct values no longer list A or B
    still = filter_documents(world.session, selection)  # not an error: the filter legitimately matches nothing
    assert still.document_ids == () and still.total == 6
    merged = include_selected(options, selection)
    (shown,) = [a for a in merged.attributes if a.attribute_id == world.text]
    assert {(c.value, c.count) for c in shown.values} == {("A", 0), ("B", 0), ("C", 1)}
    assert include_selected(merged, selection) == merged  # idempotent
    assert include_selected(options, EMPTY_FILTER) == options


def test_include_selected_orders_numbers_numerically_and_leaves_other_attributes_alone(world: World) -> None:
    world.assign(0, {world.number: "10"})
    options = document_filter_options(world.session)
    merged = include_selected(options, criteria_of(set(), {world.number: ({"2", "-1", "1.5"}, False)}))
    (cifra,) = [a for a in merged.attributes if a.attribute_id == world.number]
    assert [c.value for c in cifra.values] == ["-1", "1.5", "2", "10"]
    others = [a for a in merged.attributes if a.attribute_id != world.number]
    assert others == [a for a in options.attributes if a.attribute_id != world.number]


# --- the options ------------------------------------------------------------------------------------------------------


def test_options_report_counts_missing_counts_and_the_order_of_each_type(world: World) -> None:
    world.members(0, [0, 1, 2])
    world.members(1, [2])
    for index, (text, number, flag, day) in enumerate(
        [("b", "10", "false", "2026-11-08"), ("a", "9", "true", "2026-11-07"), ("a", "-1.5", None, None)]
    ):
        world.assign(index, {world.text: text, world.number: number, world.flag: flag, world.date: day})
    options = document_filter_options(world.session)
    assert options.document_count == 6
    assert [(g.group_id, g.member_count) for g in options.groups] == [
        (world.groups[0], 3),
        (world.groups[1], 1),
        (world.groups[2], 0),
    ]
    by_id = {a.attribute_id: a for a in options.attributes}
    assert [(c.value, c.count) for c in by_id[world.text].values] == [("a", 2), ("b", 1)]
    assert [c.value for c in by_id[world.number].values] == ["-1.5", "9", "10"]  # exact numeric order, not text order
    assert [c.value for c in by_id[world.date].values] == ["2026-11-07", "2026-11-08"]
    assert [c.value for c in by_id[world.flag].values] == ["true", "false"]
    assert by_id[world.text].missing_count == 3 and by_id[world.flag].missing_count == 4
    assert all(a.missing_count + sum(c.count for c in a.values) == 6 for a in options.attributes)
    assert options.group_ids == set(world.groups) and options.attribute_ids == {
        world.text,
        world.number,
        world.date,
        world.flag,
    }


def test_options_distinguish_nfc_and_nfd_values_as_two_choices(world: World) -> None:
    world.assign(0, {world.text: NFC})
    world.assign(1, {world.text: NFD})
    (sector,) = [a for a in document_filter_options(world.session).attributes if a.attribute_id == world.text]
    assert {c.value for c in sector.values} == {NFC, NFD} and len(sector.values) == 2


def test_options_and_results_are_stable_across_repeated_calls(world: World) -> None:
    world.members(0, [0, 3])
    world.assign(0, {world.text: "A"})
    criteria = criteria_of({world.groups[0]}, {world.text: ({"A"}, True)})
    first = (document_filter_options(world.session), filter_documents(world.session, criteria))
    second = (document_filter_options(world.session), filter_documents(world.session, criteria))
    assert first == second


# --- ambiguity labels -------------------------------------------------------------------------------------------------


def test_visually_ambiguous_texts_are_flagged_without_changing_any_value() -> None:
    values = [NFC, NFD, "otro", "x", "x ", "x\u200b", "a\u00a0b", "a b", "\uff21", "A"]
    flagged = ambiguous_values(values)
    assert {NFC, NFD} <= flagged and {"x", "x ", "x\u200b"} <= flagged and {"a\u00a0b", "a b"} <= flagged
    assert "otro" not in flagged
    assert ambiguity_key(NFC) == ambiguity_key(NFD) and ambiguity_key("x\u200b") == "x"
    assert len(set(values)) == len(values)  # nothing was normalized: the values stay distinct


def test_texts_that_are_shown_alike_are_flagged_through_their_display() -> None:
    long_a, long_b = "z" * 200 + "a", "z" * 200 + "b"
    shortened = lambda value: value[:50]  # noqa: E731
    assert ambiguous_values([long_a, long_b, "c"], shortened) == {long_a, long_b}
    assert ambiguous_values([long_a, long_b]) == frozenset()


# --- read-only, whole-project integrity -------------------------------------------------------------------------------


def table_dump(path: Path) -> dict[str, list[tuple[Any, ...]]]:
    names = [row[0] for row in oracle_rows(path, "SELECT name FROM sqlite_schema WHERE type = 'table' ORDER BY name")]
    return {name: oracle_rows(path, f'SELECT * FROM "{name}" ORDER BY 1, 2') for name in names}


def test_queries_change_nothing_and_leave_a_fully_clean_project(world: World) -> None:
    world.members(0, [0, 1])
    world.assign(0, {world.text: NFC, world.number: TWENTY_EIGHT, world.flag: "false"})
    before = table_dump(world.path)
    digest = hashlib.sha256(world.path.read_bytes()).hexdigest()
    document_filter_options(world.session)
    filter_documents(world.session, criteria_of({world.groups[0]}, {world.text: ({NFC}, True)}))
    with pytest.raises(ValidationError):
        filter_documents(
            world.session, DocumentFilter(frozenset({DocumentGroupId("00000000-0000-4000-8000-0000000000aa")}))
        )
    assert table_dump(world.path) == before
    assert hashlib.sha256(world.path.read_bytes()).hexdigest() == digest  # not even the file changed
    store, _author = session_store(world.session)
    report = check_full(store)
    assert report.is_clean and report.complete, report.violations


def test_each_query_uses_one_read_transaction_and_never_a_write_transaction(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, _author = session_store(world.session)
    opened: list[str] = []
    real_read = type(store).read

    def counting_read(self: Any) -> Any:
        opened.append("read")
        return real_read(self)

    def refusing_transaction(self: Any) -> Any:
        raise AssertionError("a filter query must not open a write transaction")

    monkeypatch.setattr(type(store), "read", counting_read)
    monkeypatch.setattr(type(store), "transaction", refusing_transaction)
    document_filter_options(world.session)
    assert opened == ["read"]
    opened.clear()
    filter_documents(world.session, criteria_of({world.groups[0]}, {world.text: ({"A"}, True)}))
    assert opened == ["read"]


def count_statements(session: ProjectSession, criteria: DocumentFilter, monkeypatch: pytest.MonkeyPatch) -> int:
    """How many repository statements one ``filter_documents`` call runs (every repository read goes through
    ``repo._reader``)."""
    statements = 0
    original = repo._reader

    def counting(q: Any) -> Any:
        nonlocal statements
        statements += 1
        return original(q)

    with monkeypatch.context() as patch:
        patch.setattr(repo, "_reader", counting)
        filter_documents(session, criteria)
    return statements


def test_the_number_of_statements_does_not_grow_with_the_number_of_documents(
    world: World, write_source: WriteSource, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No N+1: the same filter costs the same number of statements on 6 documents and on 60."""
    world.members(0, [0, 1])
    world.assign(0, {world.text: "A"})
    criteria = criteria_of({world.groups[0]}, {world.text: ({"A"}, True), world.flag: ({"true"}, True)})
    few = count_statements(world.session, criteria, monkeypatch)
    for index in range(54):
        import_text_document(world.session, write_source(f"mas{index}.txt", b"x\n"), name=f"Mas {index}")
    many = count_statements(world.session, criteria, monkeypatch)
    assert few == many and few > 0
    assert len(filter_documents(world.session, EMPTY_FILTER).document_ids) == 60


# --- more than 300 seeded combinations against the oracle -------------------------------------------------------------


@pytest.fixture
def seeded(session: ProjectSession, write_source: WriteSource, project_path: Path) -> World:
    world = World(session, write_source, project_path, documents=40)
    rng = random.Random(7_653_391)
    extra_groups = [create_document_group(session, f"Extra {n}") for n in range(3)]
    world.groups.extend(extra_groups)
    for group_index in range(len(world.groups)):
        members = [i for i in range(40) if rng.random() < 0.3]
        if members:
            world.members(group_index, members)
    pools: dict[str, tuple[Any, list[str]]] = {
        "text": (world.text, ["a", "b", NFC, NFD, " ", "  ", QT_SENSITIVE, "A"]),
        "number": (world.number, ["0", "1", "-1", "0.5", TWENTY_EIGHT, NEIGHBOUR]),
        "date": (world.date, ["2026-01-01", "2026-12-31", "0001-01-01", "9999-12-31"]),
        "boolean": (world.flag, ["true", "false"]),
    }
    for index in range(40):
        values: dict[AttributeId, str | None] = {}
        for attribute_id, pool in pools.values():
            if rng.random() < 0.6:  # the rest keep no row: "missing"
                values[attribute_id] = rng.choice(pool)
        if values:
            world.assign(index, values)
    world.pools = {name: pool for name, (_a, pool) in pools.items()}
    world.attribute_by_pool = {name: a for name, (a, _p) in pools.items()}
    return world


def test_three_hundred_and_fifty_seeded_combinations_equal_the_independent_sql_oracle(seeded: World) -> None:
    rng = random.Random(20_261_109)
    pools, attribute_by_pool = seeded.pools, seeded.attribute_by_pool
    checked = nonempty = empty_results = 0
    for _ in range(350):
        groups = {g for g in seeded.groups if rng.random() < 0.3}
        conditions: dict[AttributeId, tuple[set[str], bool]] = {}
        for name, pool in pools.items():
            if rng.random() < 0.45:
                picked = {v for v in pool if rng.random() < 0.4}
                missing = rng.random() < 0.3
                if picked or missing:
                    conditions[attribute_by_pool[name]] = (picked, missing)
        expected = oracle_ids(seeded.path, groups, conditions)
        found = filter_documents(seeded.session, criteria_of(groups, conditions))
        assert list(found.document_ids) == expected, (groups, conditions)
        checked += 1
        nonempty += bool(expected)
        empty_results += not expected
    assert checked == 350 and nonempty > 100 and empty_results > 5  # the seeds exercise matches and non-matches


def test_the_chunk_size_never_changes_a_result(seeded: World, monkeypatch: pytest.MonkeyPatch) -> None:
    pools, attribute_by_pool = seeded.pools, seeded.attribute_by_pool
    conditions = {attribute_by_pool[name]: ({pool[0]}, True) for name, pool in pools.items()}
    criteria = criteria_of({seeded.groups[0]}, conditions)
    whole = filter_documents(seeded.session, criteria)
    for chunk in (1, 2, 3):
        monkeypatch.setattr(repo, "QUERY_CHUNK", chunk)
        assert filter_documents(seeded.session, criteria) == whole
    assert list(whole.document_ids) == oracle_ids(seeded.path, {seeded.groups[0]}, conditions)


def test_the_module_reads_through_the_public_repository_only() -> None:
    source = Path(document_filters.__file__).read_text(encoding="utf-8")
    assert "sqlite3" not in source and "execute(" not in source
