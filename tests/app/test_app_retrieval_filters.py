"""Stage A9.1c: ``retrieve_filtered``, retrieval of coded quotations narrowed by documents, groups and attributes.

Synthetic data only. The expectations come from an **independent SQL oracle**: a plain read-only ``sqlite3`` connection
with a recursive CTE for the descendants of the code, ``IN`` for individually selected documents, ``EXISTS`` for groups,
``EXISTS ... OR NOT EXISTS`` for attribute conditions and an ordinary ``ORDER BY`` for the quotation order. It never
calls the production matching functions (``matching_document_ids``, ``matches``, ``passes``) or the retrieval's own
result building; the world is built through the application commands (setup), but every expectation is read back with
SQL. The seeded campaign compares quotation ids, their order, the matching coding ids, all codings of every returned
quotation and every count, and records the seed and the coverage it actually reached.
"""

import hashlib
import importlib.util
import random
import sqlite3
import sys
import time
import unicodedata
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from aspicioqda.app.attributes import document_attributes, set_document_attributes
from aspicioqda.app.commands import apply_code, create_quotation, import_text_document
from aspicioqda.app.groups import create_document_group, set_group_members
from aspicioqda.app.retrieval import (
    CodeRetrieval,
    FilteredRetrieval,
    MatchKind,
    retrieve_by_code,
    retrieve_filtered,
)
from aspicioqda.app.session import ProjectSession, session_store
from aspicioqda.domain.document_filter import EMPTY_FILTER, AttributeCondition, DocumentFilter
from aspicioqda.domain.errors import ErrorCode, IntegrityError, ValidationError
from aspicioqda.domain.ids import AttributeId, CodeId, DocumentGroupId, DocumentId, new_id
from aspicioqda.domain.retrieval_filter import EMPTY_RETRIEVAL_FILTER, RetrievalFilter
from aspicioqda.storage import repo
from aspicioqda.storage.integrity import check_full

TOOL = Path(__file__).resolve().parents[2] / "tools" / "a91a_golden.py"

#: The campaign seed (fixed: the same filters on every run) and its size.
SEED = 20_261_111
RANDOM_COMBINATIONS = 420

E_ACUTE = chr(0xE9)
NBSP = chr(0xA0)
EDUCATION = "Educaci" + chr(0xF3) + "n"
EDUCATION_NFD = unicodedata.normalize("NFD", EDUCATION)
TWENTY_EIGHT = "1234567890123456789012345678"
NEIGHBOUR = "1234567890123456789012345679"
ASTRAL = chr(0x1F600)

#: What the seeded filters draw from, per attribute. Some values are held by no document ("vanished").
POOLS: dict[str, list[str]] = {
    "Sector": [EDUCATION, EDUCATION_NFD, "Salud", "Salud" + NBSP, "Salud ", "salud", "Valor que nadie tiene"],
    "Cifra": ["3.5", TWENTY_EIGHT, NEIGHBOUR, "-0.25", "10", "0.1", "99"],
    "Fecha": ["2026-11-07", "2026-02-28", "2025-01-01", "1999-12-31"],
    "Activo": ["true", "false"],
}
HELD: dict[str, list[str]] = {
    "Sector": [EDUCATION, EDUCATION_NFD, "Salud", "Salud" + NBSP, "Salud ", "salud"],
    "Cifra": ["3.5", TWENTY_EIGHT, "-0.25", "10", "0.1"],
    "Fecha": ["2026-11-07", "2026-02-28", "2025-01-01"],
    "Activo": ["true", "false"],
}


def _load_tool() -> ModuleType:
    name = "a91a_golden"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, TOOL)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # dataclasses resolve their annotations through the module registry
    spec.loader.exec_module(module)
    return module


@dataclass
class World:
    """The A9.1a synthetic project, extended with four documents, two groups and seeded codings and values."""

    inner: Any
    documents: dict[str, DocumentId] = field(default_factory=dict)
    groups: dict[str, DocumentGroupId] = field(default_factory=dict)
    attributes: dict[str, AttributeId] = field(default_factory=dict)
    codes: dict[str, CodeId] = field(default_factory=dict)

    @property
    def session(self) -> ProjectSession:
        session: ProjectSession = self.inner.session
        return session

    @property
    def path(self) -> Path:
        path: Path = self.inner.path
        return path

    def close(self) -> None:
        self.inner.close()


def build_world(folder: Path, *, seed: int = 4_711) -> World:
    tool = _load_tool()
    inner = tool.build_world(folder)
    world = World(inner, dict(inner.documents), dict(inner.groups), dict(inner.attributes), dict(inner.codes))
    session = world.session
    rng = random.Random(seed)
    sources = folder / "fuentes"
    code_keys = [key for key in world.codes if key != "K"]  # the category cannot be applied
    for name in ("Siete", "Ocho", "Nueve", "Diez"):
        source = sources / f"{name}.txt"
        source.write_bytes(f"{name} {ASTRAL} texto sintetico de prueba para la recuperacion\n".encode())
        document = import_text_document(session, source, name=name).document_id
        world.documents[name] = document
        time.sleep(0.003)
        for start, end in ((0, 3), (4, 6), (7, 12)):
            quotation = create_quotation(session, document, start, end).quotation_id
            for key in rng.sample(code_keys, rng.randint(1, 3)):  # several codings on one quotation
                apply_code(session, quotation, world.codes[key])
    everyone = list(world.documents)
    for number in (1, 2):
        group = create_document_group(session, f"Extra {number}")
        world.groups[f"Extra {number}"] = group
        time.sleep(0.003)
        members = [world.documents[d] for d in everyone if rng.random() < 0.45]
        if members:
            set_group_members(session, group, expected_members=(), members=members)
    for name in ("Siete", "Ocho", "Nueve", "Diez"):
        values = {world.attributes[a]: rng.choice(HELD[a]) for a in HELD if rng.random() < 0.65}
        if values:
            current = document_attributes(session, world.documents[name]).stored
            set_document_attributes(session, world.documents[name], expected_values=current, changes=values)
    return world


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> Iterator[World]:
    built = build_world(tmp_path_factory.mktemp("a91c_world") / "world")
    yield built
    built.close()


@pytest.fixture
def fresh(tmp_path: Path) -> Iterator[World]:
    """A private, small project for tests that damage or extend it."""
    tool = _load_tool()
    inner = tool.build_world(tmp_path / "world")
    built = World(inner, dict(inner.documents), dict(inner.groups), dict(inner.attributes), dict(inner.codes))
    yield built
    built.close()


# --- the independent oracle ------------------------------------------------------------------------------------


def raw(path: Path, sql: str, parameters: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        return [tuple(row) for row in conn.execute(sql, parameters).fetchall()]
    finally:
        conn.close()


type Conditions = dict[str, tuple[set[str], bool]]  # attribute name -> (selected values, include "Sin valor")


@dataclass(frozen=True)
class Expected:
    quotations: list[str]  # ids in the documented order
    matched: dict[str, set[str]]  # quotation id -> ids of its matching codings
    direct: set[str]
    descendants: int
    unfiltered_total: int
    in_scope: list[str]  # document ids that pass, in list order
    documents_total: int
    documents_with_results: int


def scope_clauses(
    documents: set[str], groups: set[str], conditions: dict[str, tuple[set[str], bool]]
) -> tuple[str, tuple[Any, ...]]:
    """The WHERE clause over ``document d``: one clause per dimension, ``EXISTS`` and ``NOT EXISTS`` for the rest."""
    clauses: list[str] = []
    parameters: list[Any] = []
    if documents:
        clauses.append(f"d.id IN ({','.join('?' * len(documents))})")
        parameters.extend(sorted(documents))
    if groups:
        clauses.append(
            "EXISTS (SELECT 1 FROM document_group_member m WHERE m.document_id = d.id"
            f" AND m.group_id IN ({','.join('?' * len(groups))}))"
        )
        parameters.extend(sorted(groups))
    for attribute_id, (values, missing) in sorted(conditions.items()):
        alternatives: list[str] = []
        if values:
            alternatives.append(
                "EXISTS (SELECT 1 FROM document_attribute_value v WHERE v.document_id = d.id AND v.attribute_id = ?"
                f" AND v.value IN ({','.join('?' * len(values))}))"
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
    return (" AND ".join(clauses) if clauses else "1"), tuple(parameters)


def oracle(
    path: Path,
    code_id: str,
    include: bool,
    documents: set[str],
    groups: set[str],
    conditions: dict[str, tuple[set[str], bool]],
) -> Expected:
    if include:
        codes = [
            r[0]
            for r in raw(
                path,
                "WITH RECURSIVE sub(id) AS (SELECT ?1 UNION SELECT k.id FROM code k JOIN sub s ON k.parent_id = s.id)"
                " SELECT id FROM sub",
                (code_id,),
            )
        ]
    else:
        codes = [code_id]
    marks = ",".join("?" * len(codes))
    where, parameters = scope_clauses(documents, groups, conditions)
    in_scope = [
        r[0] for r in raw(path, f"SELECT d.id FROM document d WHERE {where} ORDER BY d.created_at, d.id", parameters)
    ]
    documents_total = raw(path, "SELECT count(*) FROM document")[0][0]
    unfiltered_total = raw(
        path,
        f"SELECT count(*) FROM quotation q WHERE EXISTS (SELECT 1 FROM coding c WHERE c.quotation_id = q.id"
        f" AND c.code_id IN ({marks}))",
        tuple(codes),
    )[0][0]
    ordered = raw(
        path,
        "SELECT q.id, q.document_id FROM quotation q"
        f" WHERE q.document_id IN (SELECT d.id FROM document d WHERE {where})"
        f" AND EXISTS (SELECT 1 FROM coding c WHERE c.quotation_id = q.id AND c.code_id IN ({marks}))"
        " ORDER BY (SELECT created_at FROM document d WHERE d.id = q.document_id), q.document_id, q.start_cp, q.end_cp,"
        " q.id",
        (*parameters, *codes),
    )
    quotation_ids = [r[0] for r in ordered]
    matched: dict[str, set[str]] = {}
    direct: set[str] = set()
    if quotation_ids:
        in_marks = ",".join("?" * len(quotation_ids))
        for coding_id, quotation_id, applied in raw(
            path,
            f"SELECT id, quotation_id, code_id FROM coding WHERE code_id IN ({marks}) AND quotation_id IN ({in_marks})",
            (*codes, *quotation_ids),
        ):
            matched.setdefault(quotation_id, set()).add(coding_id)
            if applied == code_id:
                direct.add(quotation_id)
    return Expected(
        quotation_ids,
        matched,
        direct,
        len(codes) - 1,
        unfiltered_total,
        in_scope,
        documents_total,
        len({r[1] for r in ordered}),
    )


def criteria_of(world: World, documents: set[str], groups: set[str], conditions: Conditions) -> RetrievalFilter:
    return RetrievalFilter.of(
        [world.documents[d] for d in documents],
        DocumentFilter.of(
            [world.groups[g] for g in groups],
            [AttributeCondition(world.attributes[a], frozenset(v), m) for a, (v, m) in conditions.items()],
        ),
    )


def run_and_compare(
    world: World, code_key: str, include: bool, documents: set[str], groups: set[str], conditions: Conditions
) -> tuple[FilteredRetrieval, Expected]:
    criteria = criteria_of(world, documents, groups, conditions)
    code_id = world.codes[code_key]
    found = retrieve_filtered(world.session, code_id, include, criteria)
    expected = oracle(
        world.path,
        code_id,
        include,
        {world.documents[d] for d in documents},
        {world.groups[g] for g in groups},
        {world.attributes[a]: pick for a, pick in conditions.items()},
    )
    result = found.retrieval
    context = (code_key, include, documents, groups, conditions)
    assert [r.view.quotation_id for r in result.quotations] == expected.quotations, context
    for item in result.quotations:
        wanted = expected.matched[item.view.quotation_id]
        assert {m.coding_id for m in item.matched} == wanted and len(item.matched) == len(wanted), context
        stored = {
            r[0] for r in raw(world.path, "SELECT id FROM coding WHERE quotation_id = ?", (item.view.quotation_id,))
        }
        assert {c.coding_id for c in item.view.codings} == stored, context  # every coding, matching or not
    assert result.total_quotations == len(expected.quotations), context
    assert result.direct_quotations == len(expected.direct), context
    assert result.subcode_only_quotations == len(expected.quotations) - len(expected.direct), context
    assert result.matching_codings == sum(len(v) for v in expected.matched.values()), context
    assert result.descendant_codes == expected.descendants, context
    assert found.documents_in_scope == len(expected.in_scope), context
    assert found.documents_total == expected.documents_total, context
    assert found.documents_with_results == expected.documents_with_results, context
    assert found.unfiltered_total_quotations == expected.unfiltered_total, context
    assert found.criteria == criteria and found.retrieval.code_id == code_id
    # the kept quotations are exactly the ordered subsequence of the unfiltered ones whose document passes
    unfiltered = retrieve_by_code(world.session, code_id, include)
    in_scope = set(expected.in_scope)
    assert result.quotations == tuple(r for r in unfiltered.quotations if r.view.document_id in in_scope), context
    assert result.descendant_codes == unfiltered.descendant_codes and found.unfiltered_total_quotations == (
        unfiltered.total_quotations
    )
    return found, expected


# --- 1. an empty filter is the unfiltered retrieval ------------------------------------------------------------


@pytest.mark.parametrize("include", [False, True])
def test_an_empty_filter_returns_exactly_what_retrieve_by_code_returns_for_every_code(
    world: World, include: bool
) -> None:
    for key, code_id in world.codes.items():
        plain = retrieve_by_code(world.session, code_id, include)
        filtered = retrieve_filtered(world.session, code_id, include, EMPTY_RETRIEVAL_FILTER)
        assert filtered.retrieval == plain, key  # the very same CodeRetrieval, field for field
        assert filtered.criteria == EMPTY_RETRIEVAL_FILTER
        assert filtered.documents_in_scope == filtered.documents_total == len(world.documents)
        assert filtered.unfiltered_total_quotations == plain.total_quotations
        assert filtered.documents_with_results == len({r.view.document_id for r in plain.quotations})


def test_equivalent_empty_spellings_are_the_unfiltered_retrieval(world: World) -> None:
    code = world.codes["Raiz"]
    plain = retrieve_by_code(world.session, code, True)
    for spelled in (
        RetrievalFilter(),
        RetrievalFilter(frozenset(), DocumentFilter()),
        RetrievalFilter.of([], EMPTY_FILTER),
    ):
        assert retrieve_filtered(world.session, code, True, spelled).retrieval == plain


def test_selecting_every_document_changes_nothing_but_still_validates_them(world: World) -> None:
    code = world.codes["Raiz"]
    everyone = RetrievalFilter.of(world.documents.values())
    found = retrieve_filtered(world.session, code, True, everyone)
    assert found.retrieval == retrieve_by_code(world.session, code, True)
    assert found.documents_in_scope == len(world.documents)


# --- 2. the seeded campaign against the oracle -----------------------------------------------------------------


def random_filter(rng: random.Random, world: World) -> tuple[set[str], set[str], Conditions]:
    documents = {d for d in world.documents if rng.random() < 0.25} if rng.random() < 0.4 else set()
    groups = {g for g in world.groups if rng.random() < 0.4} if rng.random() < 0.45 else set()
    conditions: Conditions = {}
    for attribute, pool in POOLS.items():
        if rng.random() < 0.3:
            picked = {v for v in pool if rng.random() < 0.35}
            missing = rng.random() < 0.3
            if picked or missing:
                conditions[attribute] = (picked, missing)
    return documents, groups, conditions


SYSTEMATIC: list[tuple[set[str], set[str], Conditions]] = [
    (set(), set(), {}),
    ({"Uno", "Tres", "Seis"}, set(), {}),
    (set(), {"Municipio A"}, {}),
    (set(), {"Municipio A", "Municipio B"}, {}),
    (set(), set(), {"Sector": ({"Salud"}, False)}),
    (set(), set(), {"Activo": ({"false"}, False)}),
    (set(), set(), {"Activo": (set(), True)}),
    ({"Uno", "Dos", "Tres", "Cuatro"}, {"Municipio A"}, {"Activo": ({"true"}, False)}),
]


def test_every_code_with_and_without_subcodes_under_systematic_filters_equals_the_oracle(world: World) -> None:
    runs = 0
    for code_key in world.codes:
        for include in (False, True):
            for documents, groups, conditions in SYSTEMATIC:
                run_and_compare(world, code_key, include, documents, groups, conditions)
                runs += 1
    assert runs == 9 * 2 * len(SYSTEMATIC)


def test_four_hundred_and_twenty_seeded_combinations_equal_the_independent_sql_oracle(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    rng = random.Random(SEED)
    code_keys = list(world.codes)
    held = {  # value texts that at least one document really stores
        name: {r[0] for r in raw(world.path, "SELECT value FROM document_attribute_value WHERE attribute_id = ?", (a,))}
        for name, a in world.attributes.items()
    }
    before = hashlib.sha256(world.path.read_bytes()).hexdigest()
    coverage: dict[str, int] = {}

    def note(name: str, condition: object = True) -> None:
        coverage[name] = coverage.get(name, 0) + int(bool(condition))

    for _ in range(RANDOM_COMBINATIONS):
        code_key, include = rng.choice(code_keys), rng.random() < 0.5
        documents, groups, conditions = random_filter(rng, world)
        found, _expected = run_and_compare(world, code_key, include, documents, groups, conditions)
        returned = found.retrieval.quotations
        note("combinations")
        note("results_non_empty", bool(returned))
        note("results_empty", not returned)
        note("subcodes_on", include)
        note("subcodes_off", not include)
        note("document_subset", documents)
        note("groups_selected", groups)
        note("overlapping_groups_selected", len(groups) >= 2)
        note("attribute_conditions", conditions)
        note("two_or_more_attribute_conditions", len(conditions) >= 2)
        note("documents_and_groups_and_attributes", documents and groups and conditions)
        note("missing_selected", any(m for _v, m in conditions.values()))
        note("boolean_false_selected", "false" in conditions.get("Activo", (set(), False))[0])
        note("boolean_true_selected", "true" in conditions.get("Activo", (set(), False))[0])
        note("decimal_selected", bool(conditions.get("Cifra", (set(), False))[0]))
        note("date_selected", bool(conditions.get("Fecha", (set(), False))[0]))
        note("nfc_selected", EDUCATION in conditions.get("Sector", (set(), False))[0])
        note("nfd_selected", EDUCATION_NFD in conditions.get("Sector", (set(), False))[0])
        note("whitespace_text_selected", bool({"Salud" + NBSP, "Salud "} & conditions.get("Sector", (set(), False))[0]))
        note(
            "zero_occurrence_value_selected",
            any(v not in held[a] for a, (values, _m) in conditions.items() for v in values),
        )
        note("a_quotation_with_several_matching_codings", any(len(r.matched) >= 2 for r in returned))
        note("subcode_only_results", found.retrieval.subcode_only_quotations > 0)
        note("filter_removed_something", found.retrieval.total_quotations < found.unfiltered_total_quotations)
        note("a_document_in_scope_without_results", found.documents_with_results < found.documents_in_scope)
    assert hashlib.sha256(world.path.read_bytes()).hexdigest() == before  # nothing was written
    store, _author = session_store(world.session)
    report = check_full(store)
    assert report.is_clean and report.complete, report.violations
    with capsys.disabled():
        print(f"\nA9.1c campaign seed={SEED} coverage={coverage}")
    assert coverage["combinations"] == RANDOM_COMBINATIONS >= 400
    assert coverage["results_non_empty"] >= 150 and coverage["results_empty"] >= 20
    for name in (
        "subcodes_on",
        "subcodes_off",
        "document_subset",
        "groups_selected",
        "overlapping_groups_selected",
        "attribute_conditions",
        "two_or_more_attribute_conditions",
        "documents_and_groups_and_attributes",
        "missing_selected",
        "boolean_false_selected",
        "boolean_true_selected",
        "decimal_selected",
        "date_selected",
        "nfc_selected",
        "nfd_selected",
        "whitespace_text_selected",
        "zero_occurrence_value_selected",
        "a_quotation_with_several_matching_codings",
        "subcode_only_results",
        "filter_removed_something",
        "a_document_in_scope_without_results",
    ):
        assert coverage[name] >= 10, (name, coverage)


# --- 3. hand-checked cases and the result contract -------------------------------------------------------------


def names_of(world: World, result: CodeRetrieval) -> list[str]:
    by_id = {v: k for k, v in world.documents.items()}
    return [by_id[r.view.document_id] for r in result.quotations]


def test_a_document_filter_keeps_only_the_quotations_of_those_documents(world: World) -> None:
    found = retrieve_filtered(world.session, world.codes["Raiz"], True, RetrievalFilter.of([world.documents["Dos"]]))
    assert set(names_of(world, found.retrieval)) == {"Dos"}
    assert found.retrieval.total_quotations == 3  # j, k and l
    assert found.documents_in_scope == 1 and found.documents_with_results == 1
    assert found.documents_total == len(world.documents) and found.unfiltered_total_quotations > 3


def test_groups_attributes_and_documents_combine_with_and(world: World) -> None:
    base = retrieve_by_code(world.session, world.codes["Raiz"], True)
    by_group = retrieve_filtered(
        world.session, world.codes["Raiz"], True, criteria_of(world, set(), {"Municipio A"}, {})
    )
    assert set(names_of(world, by_group.retrieval)) <= {"Uno", "Dos", "Tres"}
    both = retrieve_filtered(
        world.session,
        world.codes["Raiz"],
        True,
        criteria_of(world, {"Uno", "Cuatro"}, {"Municipio A"}, {"Activo": ({"true"}, False)}),
    )
    assert set(names_of(world, both.retrieval)) <= {"Uno"}  # Cuatro is outside Municipio A, the rest not selected
    assert both.retrieval.total_quotations <= by_group.retrieval.total_quotations <= base.total_quotations


def test_a_quotation_with_several_matching_codings_appears_once_with_all_its_matches(world: World) -> None:
    found = retrieve_filtered(world.session, world.codes["Raiz"], True, criteria_of(world, {"Uno"}, set(), {}))
    ids = [r.view.quotation_id for r in found.retrieval.quotations]
    assert len(ids) == len(set(ids))
    several = [r for r in found.retrieval.quotations if len(r.matched) >= 2]
    assert several  # quotation a carries Raiz and Nieto
    for item in several:
        assert {m.match for m in item.matched} <= {MatchKind.DIRECT, MatchKind.SUBCODE}
        assert len(item.view.codings) >= len(item.matched)  # the view holds all codings, matching or not
    assert found.retrieval.matching_codings > found.retrieval.total_quotations


def test_zero_matching_documents_or_quotations_is_a_valid_empty_result(world: World) -> None:
    code = world.codes["Raiz"]
    nothing = retrieve_filtered(world.session, code, True, criteria_of(world, set(), {"Sin miembros"}, {}))
    assert nothing.retrieval.quotations == () and nothing.retrieval.total_quotations == 0
    assert nothing.documents_in_scope == 0 and nothing.documents_with_results == 0
    assert nothing.unfiltered_total_quotations == retrieve_by_code(world.session, code, True).total_quotations
    assert nothing.retrieval.descendant_codes == retrieve_by_code(world.session, code, True).descendant_codes
    only_cuatro = retrieve_filtered(world.session, code, True, criteria_of(world, {"Cuatro"}, set(), {}))
    assert only_cuatro.documents_in_scope == 1 and only_cuatro.documents_with_results == 0  # a document without citas
    assert only_cuatro.retrieval.total_quotations == 0 and only_cuatro.retrieval.matching_codings == 0
    vanished = retrieve_filtered(
        world.session, code, True, criteria_of(world, set(), set(), {"Sector": ({"Valor que nadie tiene"}, False)})
    )
    assert vanished.documents_in_scope == 0 and vanished.retrieval.total_quotations == 0
    category = retrieve_filtered(world.session, world.codes["K"], False, criteria_of(world, {"Uno"}, set(), {}))
    assert (
        category.retrieval.total_quotations == 0 and not category.retrieval.is_codable
    )  # a category: no direct codings


def test_descendant_codes_do_not_depend_on_the_filter_and_the_toggle_is_kept(world: World) -> None:
    for key in ("Raiz", "A", "K", "S"):
        for include in (False, True):
            plain = retrieve_by_code(world.session, world.codes[key], include)
            narrowed = retrieve_filtered(
                world.session, world.codes[key], include, criteria_of(world, {"Dos"}, set(), {})
            ).retrieval
            assert narrowed.descendant_codes == plain.descendant_codes and narrowed.include_subcodes == include
            assert narrowed.code_id == plain.code_id and narrowed.code_name == plain.code_name


def test_the_result_is_immutable(world: World) -> None:
    found = retrieve_filtered(world.session, world.codes["Raiz"], False, EMPTY_RETRIEVAL_FILTER)
    with pytest.raises(AttributeError):
        found.documents_total = 0  # type: ignore[misc]
    with pytest.raises(AttributeError):
        found.extra = 1  # type: ignore[attr-defined]
    assert retrieve_filtered(world.session, world.codes["Raiz"], False, EMPTY_RETRIEVAL_FILTER) == found


# --- 4. unknown and invalid references fail closed -------------------------------------------------------------


def refusal(call: Callable[[], object]) -> ValidationError:
    with pytest.raises(ValidationError) as caught:
        call()
    return caught.value


def test_unknown_references_fail_closed_and_are_never_ignored_or_pruned(world: World) -> None:
    code = world.codes["Raiz"]
    unknown = new_id()
    error = refusal(lambda: retrieve_by_code(world.session, CodeId(new_id()), False))
    assert error.code is ErrorCode.REFERENCE_NOT_FOUND and error.detail["entity"] == "code"
    error = refusal(lambda: retrieve_filtered(world.session, CodeId(unknown), False, EMPTY_RETRIEVAL_FILTER))
    assert (
        error.code is ErrorCode.REFERENCE_NOT_FOUND
        and error.detail["entity"] == "code"
        and error.entity_ids == (unknown,)
    )
    error = refusal(lambda: retrieve_filtered(world.session, code, False, RetrievalFilter.of([DocumentId(unknown)])))
    assert error.code is ErrorCode.REFERENCE_NOT_FOUND
    assert error.detail == {"entity": "document", "reason": "unknown"} and error.entity_ids == (unknown,)
    mixed = RetrievalFilter.of(
        [world.documents["Uno"], DocumentId(unknown)]
    )  # one unknown among known ones refuses all
    assert refusal(lambda: retrieve_filtered(world.session, code, False, mixed)).entity_ids == (unknown,)
    error = refusal(
        lambda: retrieve_filtered(
            world.session, code, False, RetrievalFilter(documents=DocumentFilter(frozenset({DocumentGroupId(unknown)})))
        )
    )
    assert error.code is ErrorCode.REFERENCE_NOT_FOUND and error.detail["entity"] == "document_group"
    gone = RetrievalFilter(
        documents=DocumentFilter(conditions=(AttributeCondition(AttributeId(unknown), frozenset({"x"})),))
    )
    error = refusal(lambda: retrieve_filtered(world.session, code, False, gone))
    assert error.code is ErrorCode.REFERENCE_NOT_FOUND and error.detail["entity"] == "attribute"


def test_the_first_unknown_selected_document_in_id_order_is_reported(world: World) -> None:
    low, high = DocumentId(new_id()), DocumentId(new_id())
    first = min(low, high)
    error = refusal(
        lambda: retrieve_filtered(world.session, world.codes["Raiz"], False, RetrievalFilter.of([high, low]))
    )
    assert error.entity_ids == (first,)


def test_a_value_that_is_not_canonical_for_its_attribute_is_refused_never_repaired(world: World) -> None:
    for attribute, value, reason in (
        ("Cifra", "1.50", "not_canonical_number"),
        ("Fecha", "2026-02-30", "not_a_calendar_date"),
        ("Activo", "True", "not_boolean"),
        ("Sector", "", "empty"),
    ):
        criteria = criteria_of(world, set(), set(), {attribute: ({value}, False)})
        error = refusal(lambda c=criteria: retrieve_filtered(world.session, world.codes["Raiz"], False, c))  # type: ignore[misc]
        assert error.code is ErrorCode.CONSTRAINT_VIOLATION and error.detail["reason"] == reason
        assert error.entity_ids == (world.attributes[attribute],)


@pytest.mark.parametrize("bad", [None, DocumentFilter(), "x", {}, object(), frozenset()])
def test_criteria_that_are_not_a_retrieval_filter_are_refused_before_anything_is_read(
    world: World, monkeypatch: pytest.MonkeyPatch, bad: Any
) -> None:
    store, _author = session_store(world.session)
    opened: list[str] = []
    monkeypatch.setattr(type(store), "read", lambda self: opened.append("read"))
    error = refusal(lambda: retrieve_filtered(world.session, world.codes["Raiz"], False, bad))
    assert error.code is ErrorCode.CONSTRAINT_VIOLATION
    assert error.detail == {"field": "retrieval_filter", "reason": "criteria_type"} and opened == []


# --- 5. hierarchy corruption and the order of the checks -------------------------------------------------------


def damage(path: Path, statements: list[tuple[str, tuple[Any, ...]]]) -> None:
    conn = sqlite3.connect(path, isolation_level=None)
    try:
        conn.execute("PRAGMA foreign_keys = OFF")
        for sql, parameters in statements:
            conn.execute(sql, parameters)
    finally:
        conn.close()


SHAPES = ["two_cycle", "three_cycle", "below_a_category", "missing_parent", "orphan_subtree"]


def damage_shape(world: World, shape: str) -> None:
    c = world.codes
    update = "UPDATE code SET parent_id = ? WHERE id = ?"
    by_shape: dict[str, list[tuple[str, tuple[Any, ...]]]] = {
        "two_cycle": [(update, (c["N"], c["A"]))],
        "three_cycle": [(update, (c["N"], c["Raiz"]))],
        "below_a_category": [(update, (c["I2"], c["K"]))],
        "missing_parent": [(update, (new_id(), c["B"]))],
        "orphan_subtree": [(update, (new_id(), c["A"]))],
    }
    damage(world.path, by_shape[shape])


@pytest.mark.parametrize("shape", SHAPES)
def test_a_damaged_hierarchy_refuses_a_filtered_retrieval_with_subcodes_and_changes_nothing(
    fresh: World, shape: str
) -> None:
    damage_shape(fresh, shape)
    criteria = criteria_of(fresh, {"Uno", "Dos"}, {"Municipio A"}, {})
    before = hashlib.sha256(fresh.path.read_bytes()).hexdigest()
    rows = raw(fresh.path, "SELECT * FROM code ORDER BY id")
    for selected in ("S", "Raiz", "B"):  # the check is global: even a code far from the damage is refused
        with pytest.raises(IntegrityError) as caught:
            retrieve_filtered(fresh.session, fresh.codes[selected], True, criteria)
        assert (
            caught.value.code is ErrorCode.INVALID_STORED_RECORD and caught.value.detail["reason"] == "code_hierarchy"
        )
        assert 1 <= len(caught.value.entity_ids) <= 20
    assert raw(fresh.path, "SELECT * FROM code ORDER BY id") == rows  # nothing repaired
    assert hashlib.sha256(fresh.path.read_bytes()).hexdigest() == before  # not even the file changed


@pytest.mark.parametrize("shape", SHAPES)
def test_without_subcodes_a_damaged_hierarchy_does_not_matter_and_the_filter_still_equals_the_oracle(
    fresh: World, shape: str
) -> None:
    damage_shape(fresh, shape)
    for key in fresh.codes:
        run_and_compare(fresh, key, False, {"Uno", "Dos", "Tres"}, {"Municipio A"}, {})
    run_and_compare(fresh, "Raiz", False, set(), set(), {"Activo": (set(), True)})


def test_the_order_of_the_checks_is_code_then_filter_references_then_hierarchy(fresh: World) -> None:
    damage_shape(fresh, "two_cycle")
    unknown = new_id()
    bad_filter = RetrievalFilter.of([DocumentId(unknown)])
    good_filter = criteria_of(fresh, {"Uno"}, set(), {})
    # 1. an unknown code beats everything, even a bad filter and a damaged hierarchy
    error = refusal(lambda: retrieve_filtered(fresh.session, CodeId(new_id()), True, bad_filter))
    assert error.detail["entity"] == "code"
    # 2. a bad filter beats the damaged hierarchy
    error = refusal(lambda: retrieve_filtered(fresh.session, fresh.codes["Raiz"], True, bad_filter))
    assert error.code is ErrorCode.REFERENCE_NOT_FOUND and error.detail["entity"] == "document"
    bad_group = RetrievalFilter(documents=DocumentFilter(frozenset({DocumentGroupId(unknown)})))
    assert refusal(lambda: retrieve_filtered(fresh.session, fresh.codes["Raiz"], True, bad_group)).detail["entity"] == (
        "document_group"
    )
    # 3. only with a valid filter does the damaged hierarchy show, and only with subcodes
    with pytest.raises(IntegrityError) as caught:
        retrieve_filtered(fresh.session, fresh.codes["Raiz"], True, good_filter)
    assert caught.value.detail["reason"] == "code_hierarchy"
    assert retrieve_filtered(fresh.session, fresh.codes["Raiz"], False, good_filter).retrieval.code_name == "Raiz"
    # a bad filter is refused without subcodes too, and the unfiltered query is unaffected by it
    assert refusal(lambda: retrieve_filtered(fresh.session, fresh.codes["Raiz"], False, bad_filter)).detail[
        "entity"
    ] == ("document")


# --- 6. one read transaction, consistency, batching ------------------------------------------------------------


def test_a_filtered_retrieval_is_one_read_transaction_and_never_a_write_transaction(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, _author = session_store(world.session)
    opened: list[str] = []
    real_read = type(store).read

    def counting_read(self: Any) -> Any:
        opened.append("read")
        return real_read(self)

    def refusing_transaction(self: Any) -> Any:
        raise AssertionError("a retrieval must not open a write transaction")

    monkeypatch.setattr(type(store), "read", counting_read)
    monkeypatch.setattr(type(store), "transaction", refusing_transaction)
    criteria = criteria_of(world, {"Uno", "Dos"}, {"Municipio A"}, {"Activo": ({"true"}, True)})
    retrieve_filtered(world.session, world.codes["Raiz"], True, criteria)
    assert opened == ["read"]
    opened.clear()
    retrieve_by_code(world.session, world.codes["Raiz"], True)
    assert opened == ["read"]  # the unfiltered retrieval is still one read too


def test_no_write_can_interleave_between_the_filter_and_the_quotations(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    outsider = sqlite3.connect(world.path, timeout=0, isolation_level=None)
    attempts: list[str] = []
    real = repo.list_codings_for_quotations

    def interleaving_write(read: Any, quotation_ids: Any, **kwargs: Any) -> Any:  # after the scope is computed
        outsider.execute("BEGIN IMMEDIATE")
        outsider.execute(
            "UPDATE document_group SET description = 'cambiado' WHERE id = ?", (world.groups["Municipio A"],)
        )
        try:
            outsider.execute("COMMIT")
            attempts.append("committed")
        except sqlite3.OperationalError:
            outsider.execute("ROLLBACK")
            attempts.append("blocked")
        return real(read, quotation_ids, **kwargs)

    monkeypatch.setattr(repo, "list_codings_for_quotations", interleaving_write)
    try:
        found = retrieve_filtered(
            world.session, world.codes["Raiz"], True, criteria_of(world, set(), {"Municipio A"}, {})
        )
    finally:
        monkeypatch.undo()
        outsider.close()
    assert attempts == ["blocked"]  # the shared lock of the one read transaction is held to the end
    assert found.documents_in_scope == 3


@pytest.mark.parametrize("chunk", [1, 2, 3, 5])
def test_batch_boundaries_never_change_a_filtered_result(
    world: World, monkeypatch: pytest.MonkeyPatch, chunk: int
) -> None:
    rng = random.Random(SEED + chunk)
    cases = [(rng.choice(list(world.codes)), rng.random() < 0.5, random_filter(rng, world)) for _ in range(25)]
    expected = [
        retrieve_filtered(world.session, world.codes[key], include, criteria_of(world, d, g, c))
        for key, include, (d, g, c) in cases
    ]
    monkeypatch.setattr(repo, "QUERY_CHUNK", chunk)
    for (key, include, (d, g, c)), wanted in zip(cases, expected, strict=True):
        assert retrieve_filtered(world.session, world.codes[key], include, criteria_of(world, d, g, c)) == wanted
        run_and_compare(world, key, include, d, g, c)  # and still equal to the oracle across the boundaries


def count_statements(call: Callable[[], object], monkeypatch: pytest.MonkeyPatch) -> int:
    """How many repository statements one call runs (every repository read goes through ``repo._reader``)."""
    statements = 0
    original = repo._reader

    def counting(q: Any) -> Any:
        nonlocal statements
        statements += 1
        return original(q)

    with monkeypatch.context() as patch:
        patch.setattr(repo, "_reader", counting)
        call()
    return statements


def add_documents(world: World, count: int, *, with_quotations: bool) -> None:
    sources = world.path.parent / "fuentes"
    for number in range(count):
        source = sources / f"mas{number}.txt"
        source.write_bytes(f"mas {number} texto sintetico\n".encode())
        document = import_text_document(world.session, source, name=f"Mas {number}").document_id
        if with_quotations:
            quotation = create_quotation(world.session, document, 0, 3).quotation_id
            apply_code(world.session, quotation, world.codes["Raiz"])


def test_no_statement_per_document_or_per_quotation_below_the_batch_size(
    fresh: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No N+1: adding documents (with and without citas) does not add statements while one batch holds the ids. The
    statement count is **not** constant in general: it grows with the number of ``QUERY_CHUNK`` batches (below)."""
    criteria = criteria_of(
        fresh,
        {"Uno", "Dos", "Tres"},
        {"Municipio A", "Municipio B"},
        {"Activo": ({"true"}, True), "Fecha": ({"2026-11-07"}, True)},
    )

    def run() -> object:
        return retrieve_filtered(fresh.session, fresh.codes["Raiz"], True, criteria)

    base = count_statements(run, monkeypatch)
    add_documents(fresh, 20, with_quotations=False)  # 6 -> 26 documents, same quotations
    more_documents = count_statements(run, monkeypatch)
    add_documents(fresh, 20, with_quotations=True)  # +20 documents, +20 quotations coded with Raiz (all below 400)
    more_quotations = count_statements(run, monkeypatch)
    assert base == more_documents == more_quotations > 0


def test_statements_grow_with_the_number_of_batches_not_with_the_number_of_documents(
    fresh: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    criteria = criteria_of(fresh, set(), {"Municipio A"}, {})

    def run() -> object:
        return retrieve_filtered(fresh.session, fresh.codes["Raiz"], True, criteria)

    monkeypatch.setattr(repo, "QUERY_CHUNK", 2)
    base = count_statements(run, monkeypatch)
    add_documents(fresh, 20, with_quotations=False)  # more documents, same quotations: the same batches
    assert count_statements(run, monkeypatch) == base
    add_documents(fresh, 20, with_quotations=True)  # more quotations, a small batch size: more batches
    assert count_statements(run, monkeypatch) > base


# --- 7. nothing is written, integrity holds --------------------------------------------------------------------


def test_filtered_retrieval_writes_nothing_and_leaves_the_project_sound(world: World) -> None:
    before = hashlib.sha256(world.path.read_bytes()).hexdigest()
    tables = {
        name: raw(world.path, f"SELECT * FROM {name} ORDER BY 1")
        for name in ("document", "quotation", "coding", "code", "document_group_member", "document_attribute_value")
    }
    for key in world.codes:
        for include in (False, True):
            retrieve_filtered(
                world.session, world.codes[key], include, criteria_of(world, {"Uno", "Dos"}, {"Municipio A"}, {})
            )
    assert hashlib.sha256(world.path.read_bytes()).hexdigest() == before
    for name, rows in tables.items():
        assert raw(world.path, f"SELECT * FROM {name} ORDER BY 1") == rows
    store, _author = session_store(world.session)
    report = check_full(store)
    assert report.is_clean and report.complete, report.violations


def test_the_public_signature_of_retrieve_by_code_is_unchanged() -> None:
    import inspect

    parameters = list(inspect.signature(retrieve_by_code).parameters)
    assert parameters == ["session", "code_id", "include_subcodes"]
    assert list(inspect.signature(retrieve_filtered).parameters) == [
        "session",
        "code_id",
        "include_subcodes",
        "criteria",
    ]
