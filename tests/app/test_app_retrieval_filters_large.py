"""Stage A9.1d: ``retrieve_filtered`` on the large synthetic project against the independent SQL oracle (``large``).

Synthetic data only. The expectations come from the A9.1c oracle (``tests/app/test_app_retrieval_filters.py``): a plain
read-only ``sqlite3`` connection with a recursive CTE for the descendants, ``IN`` for selected documents, ``EXISTS`` for
groups, ``EXISTS ... OR NOT EXISTS`` for attribute conditions and an ordinary ``ORDER BY`` for the quotation order. It
never calls the production matching functions; this module only reuses it, so there is one oracle, not two.

Two worlds are built from the pinned Stage 6a large project by ``tools/retrieval_filter_benchmark.py`` (the same builder
the benchmark uses): the **pinned** world (300 documents, 40 groups of 60 members, 21 attributes, the pinned 5,404
quotations, all on the three large documents) and the **dispersed** world, a copy of it in which about 40 % of the 297
small documents also hold one to four quotations with one to three codings each, so that a document, group or attribute
filter has hundreds of documents to discriminate between. Both are read-only here after their setup.
"""

import hashlib
import importlib.util
import math
import random
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from tests.app.test_app_retrieval_filters import Expected, oracle, raw

from aspicioqda.app.retrieval import (
    CodeRetrieval,
    FilteredRetrieval,
    MatchKind,
    retrieve_by_code,
    retrieve_filtered,
)
from aspicioqda.app.session import ProjectSession, SessionOpened, session_store
from aspicioqda.domain.document_filter import AttributeCondition, DocumentFilter
from aspicioqda.domain.errors import ErrorCode, ValidationError
from aspicioqda.domain.ids import AttributeId, CodeId, DocumentGroupId, DocumentId
from aspicioqda.domain.retrieval_filter import EMPTY_RETRIEVAL_FILTER, RetrievalFilter
from aspicioqda.storage import repo
from aspicioqda.storage.integrity import check_full

pytestmark = pytest.mark.large

TOOLS = Path(__file__).resolve().parents[2] / "tools"

#: The campaign seed (fixed: the same filters on every run) and the size of each campaign.
SEED = 20_261_113
PINNED_COMBINATIONS = 70
DISPERSED_COMBINATIONS = 160
CHUNK_CASES = 14

NFC = "caf" + chr(0xE9)
NFD = "cafe" + chr(0x301)
GRANDE, PARRAFO, CORTO, NADIE = "grande", "parrafo", "corto", "nadie"

type Conditions = dict[str, tuple[set[str], bool]]  # attribute id -> (selected values, include "Sin valor")


def load_tool(name: str) -> ModuleType:
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, TOOLS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # dataclasses resolve their annotations through the module registry
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def bench(lp: ModuleType) -> ModuleType:
    """The shared world builder (``lp`` is requested first so that ``large_corpus`` and ``large_project`` are the
    same modules the conftest fixtures use)."""
    return load_tool("retrieval_filter_benchmark")


@dataclass
class Large:
    """An opened copy of a world: the session, the file, the builder's facts and the code ids by name.

    The worlds are not written after their setup, so what SQL says about them is read once, here."""

    session: ProjectSession
    path: Path
    facts: Any
    codes: dict[str, CodeId]
    codings: dict[str, set[str]]  # quotation id -> ids of all its codings
    codes_of: dict[str, set[str]]  # quotation id -> ids of the codes applied to it
    held: dict[str, list[str]]  # attribute id -> the distinct values some document stores
    quotations_by_document: dict[str, int]
    stored_digest: str


def stored_digest(path: Path) -> str:
    """One digest over every stored quotation (ids, revision ids, text hashes, ranges, snapshots), coding, code,
    membership, attribute value and document row."""
    digest = hashlib.sha256()
    for table in ("quotation", "coding", "code", "document_group_member", "document_attribute_value", "document"):
        for row in raw(path, f"SELECT * FROM {table} ORDER BY 1, 2"):
            digest.update(repr(row).encode("utf-8"))
    return digest.hexdigest()


def read_world(session: ProjectSession, path: Path, facts: Any, codes: dict[str, CodeId]) -> Large:
    codings: dict[str, set[str]] = {}
    codes_of: dict[str, set[str]] = {}
    for coding_id, quotation_id, code_id in raw(path, "SELECT id, quotation_id, code_id FROM coding"):
        codings.setdefault(quotation_id, set()).add(coding_id)
        codes_of.setdefault(quotation_id, set()).add(code_id)
    held: dict[str, list[str]] = {}
    for attribute_id, value in raw(path, "SELECT DISTINCT attribute_id, value FROM document_attribute_value"):
        held.setdefault(attribute_id, []).append(value)
    counts = dict(raw(path, "SELECT document_id, count(*) FROM quotation GROUP BY document_id"))
    return Large(session, path, facts, codes, codings, codes_of, held, counts, stored_digest(path))


@pytest.fixture(scope="module")
def worlds(
    bench: ModuleType, lp: ModuleType, large_project: Any, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[tuple[Large, Large]]:
    folder = tmp_path_factory.mktemp("a91d_large")
    pinned_path: Path = lp.copy_closed_project(large_project.path, folder / "pinned")
    opened = ProjectSession.open(pinned_path)
    assert isinstance(opened, SessionOpened)
    large = [large_project.main.document_id, large_project.paragraph.document_id, large_project.small.document_id]
    try:
        facts = bench.build_pinned_world(opened.session, large)
    finally:
        opened.session.close()
    dispersed_path: Path = lp.copy_closed_project(pinned_path, folder / "dispersed")
    opened = ProjectSession.open(dispersed_path)
    assert isinstance(opened, SessionOpened)
    try:
        spread = bench.disperse(opened.session, facts)
    finally:
        opened.session.close()
    sessions: list[ProjectSession] = []
    built: list[Large] = []
    for path, world_facts in ((pinned_path, facts), (dispersed_path, spread)):
        reopened = ProjectSession.open(path)
        assert isinstance(reopened, SessionOpened)
        sessions.append(reopened.session)
        built.append(read_world(reopened.session, path, world_facts, dict(large_project.code_ids)))
    yield built[0], built[1]
    for session in sessions:
        session.close()


# --- helpers ---------------------------------------------------------------------------------------------------


def criteria_for(documents: set[str], groups: set[str], conditions: Conditions) -> RetrievalFilter:
    return RetrievalFilter.of(
        [DocumentId(d) for d in sorted(documents)],
        DocumentFilter.of(
            [DocumentGroupId(g) for g in sorted(groups)],
            [AttributeCondition(AttributeId(a), frozenset(v), m) for a, (v, m) in sorted(conditions.items())],
        ),
    )


def expected_for(
    world: Large, code_key: str, include: bool, documents: set[str], groups: set[str], conditions: Conditions
) -> Expected:
    return oracle(world.path, world.codes[code_key], include, documents, groups, conditions)


@dataclass
class Compared:
    found: FilteredRetrieval
    expected: Expected


UNFILTERED: dict[tuple[str, str, bool], CodeRetrieval] = {}


def unfiltered(world: Large, code_key: str, include: bool) -> CodeRetrieval:
    key = (str(world.path), code_key, include)
    if key not in UNFILTERED:
        UNFILTERED[key] = retrieve_by_code(world.session, world.codes[code_key], include)
    return UNFILTERED[key]


def compare(
    world: Large, code_key: str, include: bool, documents: set[str], groups: set[str], conditions: Conditions
) -> Compared:
    criteria = criteria_for(documents, groups, conditions)
    code_id = world.codes[code_key]
    found = retrieve_filtered(world.session, code_id, include, criteria)
    expected = expected_for(world, code_key, include, documents, groups, conditions)
    result = found.retrieval
    context = (code_key, include, len(documents), len(groups), conditions)
    assert [r.view.quotation_id for r in result.quotations] == expected.quotations, context
    for item in result.quotations:
        wanted = expected.matched[item.view.quotation_id]
        assert {m.coding_id for m in item.matched} == wanted and len(item.matched) == len(wanted), context
        assert {c.coding_id for c in item.view.codings} == world.codings[item.view.quotation_id], context
    assert result.total_quotations == len(expected.quotations), context
    assert result.direct_quotations == len(expected.direct), context
    assert result.subcode_only_quotations == len(expected.quotations) - len(expected.direct), context
    assert result.matching_codings == sum(len(v) for v in expected.matched.values()), context
    assert result.descendant_codes == expected.descendants, context
    assert found.documents_in_scope == len(expected.in_scope), context
    assert found.documents_total == expected.documents_total, context
    assert found.documents_with_results == expected.documents_with_results, context
    assert found.unfiltered_total_quotations == expected.unfiltered_total, context
    assert found.criteria == criteria and result.code_id == code_id
    plain = unfiltered(world, code_key, include)
    in_scope = set(expected.in_scope)
    assert result.quotations == tuple(r for r in plain.quotations if r.view.document_id in in_scope), context
    assert result.descendant_codes == plain.descendant_codes
    assert found.unfiltered_total_quotations == plain.total_quotations
    return Compared(found, expected)


# --- the seeded filters ----------------------------------------------------------------------------------------


def pools(world: Large) -> dict[str, list[str]]:
    """Per attribute id the values a filter may select: the pool of its type (some held by nobody) plus values that
    cannot exist; for ``Corpus`` the three held values and one nobody holds."""
    bench = load_tool("retrieval_filter_benchmark")
    result: dict[str, list[str]] = {}
    for attribute_id, kind in world.facts.attributes:
        extra = {"text": [NADIE], "number": ["99"], "date": ["1999-12-31"], "boolean": []}  # held by nobody
        result[attribute_id] = [*bench.POOLS[kind], *extra[kind.value]]
    result[world.facts.corpus] = [GRANDE, PARRAFO, CORTO, NADIE]
    return result


def random_filter(
    rng: random.Random, world: Large, choices: dict[str, list[str]]
) -> tuple[set[str], set[str], Conditions]:
    facts = world.facts
    documents: set[str] = set()
    if rng.random() < 0.4:
        size = rng.choice([1, 1, 2, 3, 5, 12, 40, 150])
        favoured = [*facts.documents[:3], *facts.dispersed_documents]
        pool = favoured if rng.random() < 0.5 else facts.documents
        documents = set(rng.sample(pool, min(size, len(pool))))
    groups: set[str] = set()
    if rng.random() < 0.4:
        groups = set(rng.sample(facts.groups, rng.choice([1, 2, 2, 3])))
    conditions: Conditions = {}
    if rng.random() < 0.5:
        attribute_ids = [a for a, _kind in facts.attributes] + [facts.corpus]
        for attribute_id in rng.sample(attribute_ids, rng.choice([1, 1, 2, 3])):
            picked = {v for v in choices[attribute_id] if rng.random() < 0.4}
            missing = rng.random() < 0.35
            if picked or missing:
                conditions[attribute_id] = (picked, missing)
    return documents, groups, conditions


def note_coverage(
    coverage: dict[str, int],
    world: Large,
    documents: set[str],
    groups: set[str],
    conditions: Conditions,
    done: Compared,
    include: bool,
    chunk: int,
) -> None:
    facts = world.facts
    types = dict(facts.attributes)
    returned = done.found.retrieval.quotations

    def note(name: str, condition: object = True) -> None:
        coverage[name] = coverage.get(name, 0) + int(bool(condition))

    def selected(kind_name: str) -> set[str]:
        return {v for a, (vs, _m) in conditions.items() if a in types and types[a].value == kind_name for v in vs}

    candidates = done.found.unfiltered_total_quotations
    note("combinations")
    note("results_non_empty", bool(returned))
    note("results_empty", not returned)
    note("subcodes_on", include)
    note("subcodes_off", not include)
    note("document_only", documents and not groups and not conditions)
    note("group_only", groups and not documents and not conditions)
    note("attribute_only", conditions and not documents and not groups)
    note("combined_two_dimensions", sum(map(bool, (documents, groups, conditions))) >= 2)
    note("combined_three_dimensions", documents and groups and conditions)
    note("overlapping_groups_selected", len(groups) >= 2)
    note("highly_restrictive_documents", 0 < len(documents) <= 3)
    note("missing_selected", any(m for _v, m in conditions.values()))
    note("boolean_false_selected", "false" in selected("boolean"))
    note("boolean_true_selected", "true" in selected("boolean"))
    note("decimal_selected", selected("number"))
    note("date_selected", selected("date"))
    note("nfc_text_selected", NFC in selected("text"))
    note("nfd_text_selected", NFD in selected("text"))
    note("blank_text_selected", "  " in selected("text"))
    note(
        "zero_occurrence_value_selected",
        any(v not in world.held.get(a, []) for a, (vs, _m) in conditions.items() for v in vs),
    )
    note("several_matching_codings_on_a_quotation", any(len(r.matched) >= 2 for r in returned))
    note("subcode_only_results", done.found.retrieval.subcode_only_quotations > 0)
    note("filter_removed_something", done.found.retrieval.total_quotations < candidates)
    note("candidates_cross_a_chunk", candidates > chunk)
    note("returned_cross_a_chunk", len(returned) > chunk)
    note("returned_inside_one_chunk_of_many_candidates", 0 < len(returned) <= chunk < candidates)
    note("a_document_in_scope_without_results", done.found.documents_with_results < done.found.documents_in_scope)
    note(
        "results_from_dispersed_documents", any(r.view.document_id in set(facts.dispersed_documents) for r in returned)
    )


def campaign(world: Large, count: int, seed: int) -> dict[str, int]:
    rng = random.Random(seed)
    choices = pools(world)
    code_keys = list(world.codes)
    before = hashlib.sha256(world.path.read_bytes()).hexdigest()
    coverage: dict[str, int] = {}
    chunk = repo.QUERY_CHUNK
    for _ in range(count):
        code_key, include = rng.choice(code_keys), rng.random() < 0.5
        documents, groups, conditions = random_filter(rng, world, choices)
        done = compare(world, code_key, include, documents, groups, conditions)
        note_coverage(coverage, world, documents, groups, conditions, done, include, chunk)
    assert hashlib.sha256(world.path.read_bytes()).hexdigest() == before  # nothing was written
    return coverage


# --- 1. the fixture is what the evidence says it is ------------------------------------------------------------


def test_the_worlds_have_the_documented_properties(
    worlds: tuple[Large, Large], large_project: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    pinned, dispersed = worlds
    for label, world in ("pinned", pinned), ("dispersed", dispersed):
        count = {
            table: raw(world.path, f"SELECT count(*) FROM {table}")[0][0]
            for table in (
                "document",
                "document_group",
                "document_group_member",
                "attribute",
                "document_attribute_value",
                "code",
                "quotation",
                "coding",
            )
        }
        assert count["document"] == 300 and count["document_group"] == 40 and count["attribute"] == 21, count
        assert count["document_group_member"] == 40 * 60 and count["code"] == 26, count
        sizes = [r[0] for r in raw(world.path, "SELECT count(*) FROM document_group_member GROUP BY group_id")]
        assert sizes == [60] * 40
        large_ids = {
            large_project.main.document_id,
            large_project.paragraph.document_id,
            large_project.small.document_id,
        }
        on_large = raw(
            world.path,
            f"SELECT count(*) FROM quotation WHERE document_id IN ({','.join('?' * 3)})",
            tuple(sorted(large_ids)),
        )[0][0]
        assert on_large == 5_404  # the pinned quotations are exactly where the Stage 6a project put them
        assert count["coding"] == large_project.coding_count + world.facts.extra_codings
        assert count["quotation"] == 5_404 + world.facts.extra_quotations
        with capsys.disabled():
            print(f"\nA9.1d world {label}: {count}, on the three large documents: {on_large}")
    assert pinned.facts.extra_quotations == 0 and dispersed.facts.extra_quotations > 100
    extra_documents = {d for d, n in dispersed.quotations_by_document.items() if d not in {*pinned.facts.documents[:3]}}
    assert extra_documents == set(dispersed.facts.dispersed_documents) and 60 <= len(extra_documents) <= 180
    assert set(pinned.quotations_by_document) == set(pinned.facts.documents[:3])


# --- 2. directed cases -----------------------------------------------------------------------------------------

CODES: list[tuple[str, bool]] = [("Trabajo", True), ("Trabajo", False), ("Condiciones", True), ("Salario", False)]


def directed(world: Large) -> list[tuple[str, set[str], set[str], Conditions]]:
    facts = world.facts
    main, paragraph, small = facts.documents[:3]
    by_group: dict[str, set[str]] = {}
    for group_id, document_id in raw(world.path, "SELECT group_id, document_id FROM document_group_member"):
        by_group.setdefault(group_id, set()).add(document_id)
    holding_main = [g for g in facts.groups if main in by_group[g]]
    assert len(holding_main) >= 3  # overlapping groups that all hold the main document
    kinds = {kind.value: attribute_id for attribute_id, kind in reversed(facts.attributes)}  # the first of each type
    text, number, date, boolean = (kinds[name] for name in ("text", "number", "date", "boolean"))
    corpus = facts.corpus
    twenty = set(facts.documents[3:33])
    cases: list[tuple[str, set[str], set[str], Conditions]] = [
        ("empty", set(), set(), {}),
        ("main document", {main}, set(), {}),
        ("paragraph document", {paragraph}, set(), {}),
        ("short document", {small}, set(), {}),
        ("main and paragraph", {main, paragraph}, set(), {}),
        ("a document that holds no quotation", {facts.documents[3]}, set(), {}),
        ("a group holding the main document", set(), {holding_main[0]}, {}),
        ("two overlapping groups holding the main document", set(), set(holding_main[:2]), {}),
        ("every group", set(), set(facts.groups), {}),
        ("Corpus grande", set(), set(), {corpus: ({GRANDE}, False)}),
        ("Corpus corto", set(), set(), {corpus: ({CORTO}, False)}),
        ("Corpus grande or parrafo", set(), set(), {corpus: ({GRANDE, PARRAFO}, False)}),
        ("Corpus a value nobody holds (zero result)", set(), set(), {corpus: ({NADIE}, False)}),
        ("Corpus Sin valor (nobody lacks it)", set(), set(), {corpus: (set(), True)}),
        ("boolean false", set(), set(), {boolean: ({"false"}, False)}),
        ("boolean true", set(), set(), {boolean: ({"true"}, False)}),
        ("boolean Sin valor", set(), set(), {boolean: (set(), True)}),
        ("boolean false or Sin valor", set(), set(), {boolean: ({"false"}, True)}),
        ("number 28 digits", set(), set(), {number: ({"1234567890123456789012345678"}, False)}),
        ("number its neighbour", set(), set(), {number: ({"1234567890123456789012345679"}, False)}),
        ("number -2.5 or 0", set(), set(), {number: ({"-2.5", "0"}, False)}),
        ("date canonical", set(), set(), {date: ({"2026-06-15"}, False)}),
        ("text NFC", set(), set(), {text: ({NFC}, False)}),
        ("text NFD", set(), set(), {text: ({NFD}, False)}),
        ("text NFC and NFD", set(), set(), {text: ({NFC, NFD}, False)}),
        ("text two blanks", set(), set(), {text: ({"  "}, False)}),
        ("a text value nobody holds", set(), set(), {text: ({NADIE}, False)}),
        ("two attributes", set(), set(), {boolean: ({"true"}, True), date: ({"2026-01-01", "2026-12-31"}, False)}),
        (
            "documents, a group and attributes",
            twenty | {main},
            {holding_main[0]},
            {corpus: ({GRANDE, CORTO}, False), boolean: ({"false"}, True)},
        ),
        ("a restrictive three-way", {main, small}, set(holding_main[:2]), {corpus: ({GRANDE}, False)}),
    ]
    spread = facts.dispersed_documents
    if spread:
        cases += [
            ("one dispersed document", {spread[0]}, set(), {}),
            ("three dispersed documents", set(spread[:3]), set(), {}),
            ("dispersed documents and the main one", set(spread[:40]) | {main}, set(), {}),
        ]
    return cases


def test_directed_cases_equal_the_oracle_in_both_worlds(
    worlds: tuple[Large, Large], capsys: pytest.CaptureFixture[str]
) -> None:
    runs = 0
    for label, world in zip(("pinned", "dispersed"), worlds, strict=True):
        cases = directed(world)
        scopes: dict[str, list[str]] = {}
        non_empty = 0
        for name, documents, groups, conditions in cases:
            for code_key, include in CODES:
                done = compare(world, code_key, include, documents, groups, conditions)
                non_empty += bool(done.found.retrieval.quotations)
                runs += 1
                scopes[name] = done.expected.in_scope
        # the fixture really exercises the distinctions the cases are about
        assert scopes["text NFC"] and scopes["text NFD"] and not set(scopes["text NFC"]) & set(scopes["text NFD"])
        assert set(scopes["text NFC and NFD"]) == set(scopes["text NFC"]) | set(scopes["text NFD"])
        assert scopes["boolean false"] and scopes["boolean Sin valor"] and scopes["boolean true"]
        assert not set(scopes["boolean false"]) & set(scopes["boolean Sin valor"])
        assert set(scopes["boolean false or Sin valor"]) == set(scopes["boolean false"]) | set(
            scopes["boolean Sin valor"]
        )
        assert scopes["number 28 digits"] and scopes["number its neighbour"]
        assert not set(scopes["number 28 digits"]) & set(scopes["number its neighbour"])
        assert scopes["date canonical"] and scopes["text two blanks"]
        assert (
            scopes["Corpus a value nobody holds (zero result)"] == []
            and scopes["Corpus Sin valor (nobody lacks it)"] == []
        )
        assert scopes["a text value nobody holds"] == []
        assert len(scopes["main and paragraph"]) == 2 and len(scopes["empty"]) == 300
        with capsys.disabled():
            print(f"\nA9.1d directed {label}: {len(cases)} cases x {len(CODES)} codes, {non_empty} non-empty results")
    assert runs == (len(directed(worlds[0])) + len(directed(worlds[1]))) * len(CODES)


# --- 3. the seeded campaigns -----------------------------------------------------------------------------------


def report(label: str, seed: int, coverage: dict[str, int], capsys: pytest.CaptureFixture[str]) -> None:
    with capsys.disabled():
        print(f"\nA9.1d campaign {label} seed={seed} coverage={dict(sorted(coverage.items()))}")


COMMON = (
    "subcodes_on",
    "subcodes_off",
    "results_non_empty",
    "results_empty",
    "document_only",
    "group_only",
    "attribute_only",
    "combined_two_dimensions",
    "combined_three_dimensions",
    "overlapping_groups_selected",
    "highly_restrictive_documents",
    "missing_selected",
    "boolean_false_selected",
    "boolean_true_selected",
    "decimal_selected",
    "date_selected",
    "nfc_text_selected",
    "nfd_text_selected",
    "blank_text_selected",
    "zero_occurrence_value_selected",
    "several_matching_codings_on_a_quotation",
    "subcode_only_results",
    "filter_removed_something",
    "candidates_cross_a_chunk",
    "a_document_in_scope_without_results",
)

SPARSE_ON_PINNED = ("several_matching_codings_on_a_quotation", "subcode_only_results")


def test_seeded_combinations_on_the_pinned_world_equal_the_oracle(
    worlds: tuple[Large, Large], capsys: pytest.CaptureFixture[str]
) -> None:
    coverage = campaign(worlds[0], PINNED_COMBINATIONS, SEED)
    report("pinned", SEED, coverage, capsys)
    assert coverage["combinations"] == PINNED_COMBINATIONS
    # the pinned quotations sit on three documents, so only some combinations reach them: fewer hits than below
    for name in COMMON:
        assert coverage[name] >= (1 if name in SPARSE_ON_PINNED else 3), (name, coverage)


def test_seeded_combinations_on_the_dispersed_world_equal_the_oracle(
    worlds: tuple[Large, Large], capsys: pytest.CaptureFixture[str]
) -> None:
    coverage = campaign(worlds[1], DISPERSED_COMBINATIONS, SEED + 1)
    report("dispersed", SEED + 1, coverage, capsys)
    assert coverage["combinations"] == DISPERSED_COMBINATIONS
    for name in (*COMMON, "results_from_dispersed_documents", "returned_cross_a_chunk"):
        assert coverage[name] >= 5, (name, coverage)
    assert PINNED_COMBINATIONS + DISPERSED_COMBINATIONS >= 150


# --- 4. the empty filter at scale ------------------------------------------------------------------------------


@pytest.mark.parametrize("include", [False, True])
def test_an_empty_filter_returns_exactly_the_unfiltered_retrieval_for_all_26_codes(
    worlds: tuple[Large, Large], include: bool
) -> None:
    for world in worlds:
        for key in world.codes:
            found = retrieve_filtered(world.session, world.codes[key], include, EMPTY_RETRIEVAL_FILTER)
            plain = unfiltered(world, key, include)
            assert found.retrieval == plain, key
            assert found.documents_in_scope == found.documents_total == 300
            assert found.unfiltered_total_quotations == plain.total_quotations
            expected = expected_for(world, key, include, set(), set(), {})
            assert [r.view.quotation_id for r in plain.quotations] == expected.quotations, key
            assert all(  # direct against subcode matches as the oracle's direct set says
                (m.match is MatchKind.DIRECT) == (m.code_id == world.codes[key])
                for r in plain.quotations
                for m in r.matched
            )
            assert plain.direct_quotations == len(expected.direct)


# --- 5. batch boundaries ---------------------------------------------------------------------------------------


def test_results_do_not_depend_on_where_the_batches_end_exactly_at_and_around_the_result_sizes(
    worlds: tuple[Large, Large], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    rng = random.Random(SEED + 2)
    runs = 0
    sizes: set[int] = set()
    for world in worlds:
        choices = pools(world)
        cases: list[tuple[str, bool, set[str], set[str], Conditions, Compared]] = []
        while len(cases) < CHUNK_CASES // 2:
            code_key, include = (
                rng.choice(["Trabajo", "Comunidad", "Condiciones", "Salario", "Vivienda"]),
                rng.random() < 0.7,
            )
            documents, groups, conditions = random_filter(rng, world, choices)
            plain = compare(world, code_key, include, documents, groups, conditions)
            if plain.found.retrieval.quotations:
                cases.append((code_key, include, documents, groups, conditions, plain))
        for code_key, include, documents, groups, conditions, plain in cases:
            kept, candidates = plain.found.retrieval.total_quotations, plain.found.unfiltered_total_quotations
            sizes.update({kept, candidates})
            for chunk in sorted({1, 2, kept - 1, kept, kept + 1, candidates - 1, candidates, candidates + 1} - {0, -1}):
                with monkeypatch.context() as patch:
                    patch.setattr(repo, "QUERY_CHUNK", chunk)
                    again = compare(world, code_key, include, documents, groups, conditions)
                assert again.found == plain.found, (code_key, include, chunk, kept, candidates)
                runs += 1
    with capsys.disabled():
        print(f"\nA9.1d chunk-boundary runs: {runs}, result and candidate sizes used as chunk sizes: {sorted(sizes)}")
    assert runs >= 40


# --- 6. statements, transactions, batching ---------------------------------------------------------------------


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


def predicted_statements(world: Large, found: FilteredRetrieval, include: bool, chunk: int) -> int:
    """The statements one filtered retrieval runs, derived from the code (every term is a batch count or a count of
    distinct codes; **none** is a number of documents): the code, the filter's references (one extra read of the
    documents when some are selected, then groups, attributes and documents), the hierarchy, the codings of the
    selected codes in batches of code ids, the candidate quotations in batches plus the document order, and, for the
    kept quotations, their codings in batches and one read per distinct code that appears in them."""

    def batches(size: int) -> int:
        return math.ceil(size / chunk) if size else 0

    criteria, documents = found.criteria, found.criteria.documents
    total = 1 + (1 if criteria.document_ids else 0) + 3
    if not documents.is_empty:
        total += (1 if documents.group_ids else 0) + batches(len(documents.attribute_ids))
    total += 1 if include else 0
    total += batches(found.retrieval.descendant_codes + 1)
    candidates, kept = found.unfiltered_total_quotations, found.retrieval.total_quotations
    total += batches(candidates) + (1 if candidates else 0)
    if kept:
        distinct = {c for r in found.retrieval.quotations for c in world.codes_of[r.view.quotation_id]}
        total += batches(kept) + len(distinct)
        total += 2  # Issue #11: read-only document and quotation display-numbering queries
    return total


def counted_retrieval(
    world: Large, code_key: str, include: bool, criteria: RetrievalFilter, chunk: int, monkeypatch: pytest.MonkeyPatch
) -> tuple[int, FilteredRetrieval]:
    """One filtered retrieval at the given ``QUERY_CHUNK`` with the repository statements it ran."""
    holder: list[FilteredRetrieval] = []

    def call() -> None:
        holder.append(retrieve_filtered(world.session, world.codes[code_key], include, criteria))

    with monkeypatch.context() as patch:
        patch.setattr(repo, "QUERY_CHUNK", chunk)
        measured = count_statements(call, monkeypatch)
    return measured, holder[0]


def test_statements_follow_batches_and_distinct_codes_never_documents(
    worlds: tuple[Large, Large], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The statement count is exactly the formula above at several batch sizes, on both worlds, for the directed
    filters: it is **not** constant, it grows with the number of batches (and with the distinct codes of the returned
    quotations), but a filter that keeps 1, 30 or 300 documents costs the same while those terms are equal."""
    table: list[tuple[str, str, int, int, int, int]] = []
    for label, world in zip(("pinned", "dispersed"), worlds, strict=True):
        for name, documents, groups, conditions in directed(world)[::3]:
            criteria = criteria_for(documents, groups, conditions)
            for code_key, include in CODES[:3]:
                for chunk in (7, 50, 400, 1600, 100_000):
                    measured, found = counted_retrieval(world, code_key, include, criteria, chunk, monkeypatch)
                    context = (label, name, code_key, include, chunk)
                    assert measured == predicted_statements(world, found, include, chunk), context
                    if chunk == 400 and code_key == "Trabajo" and include:
                        returned = found.retrieval.total_quotations
                        table.append(
                            (
                                label,
                                name,
                                found.documents_in_scope,
                                found.unfiltered_total_quotations,
                                returned,
                                measured,
                            )
                        )
    with capsys.disabled():
        print("\nA9.1d statements at QUERY_CHUNK=400, root Trabajo with subcodes:")
        print("  (world, filter, documents in scope, candidates, returned, statements)")
        for row in table:
            print("  ", row)


def one_read_and_no_write(world: Large, monkeypatch: pytest.MonkeyPatch) -> None:
    store, _author = session_store(world.session)
    opened: list[str] = []
    real_read = type(store).read

    def counting_read(self: Any) -> Any:
        opened.append("read")
        return real_read(self)

    def refusing_transaction(self: Any) -> Any:
        raise AssertionError("a retrieval must not open a write transaction")

    with monkeypatch.context() as patch:
        patch.setattr(type(store), "read", counting_read)
        patch.setattr(type(store), "transaction", refusing_transaction)
        criteria = criteria_for({world.facts.documents[0]}, set(world.facts.groups[:3]), {})
        retrieve_filtered(world.session, world.codes["Trabajo"], True, criteria)
        assert opened == ["read"]  # one read transaction, nothing nested, no write
        opened.clear()
        retrieve_by_code(world.session, world.codes["Trabajo"], True)
        assert opened == ["read"]


def test_a_filtered_retrieval_is_one_read_transaction_and_never_a_write_on_the_large_project(
    worlds: tuple[Large, Large], monkeypatch: pytest.MonkeyPatch
) -> None:
    for world in worlds:
        one_read_and_no_write(world, monkeypatch)


def test_an_unknown_reference_or_a_non_canonical_value_is_refused_on_the_large_project_too(
    worlds: tuple[Large, Large],
) -> None:
    world = worlds[1]
    number = next(a for a, kind in world.facts.attributes if kind.value == "number")
    for criteria, code, reason in (
        (
            RetrievalFilter.of([DocumentId("00000000-0000-4000-8000-000000000000")]),
            ErrorCode.REFERENCE_NOT_FOUND,
            "unknown",
        ),
        (
            criteria_for(set(), set(), {number: ({"1.50"}, False)}),
            ErrorCode.CONSTRAINT_VIOLATION,
            "not_canonical_number",
        ),
    ):
        with pytest.raises(ValidationError) as caught:
            retrieve_filtered(world.session, world.codes["Trabajo"], True, criteria)
        assert caught.value.code is code and caught.value.detail["reason"] == reason


# --- 7. nothing is written, nothing is repaired -----------------------------------------------------------------


def test_after_everything_the_stored_rows_are_unchanged_and_the_integrity_check_is_clean(
    worlds: tuple[Large, Large], capsys: pytest.CaptureFixture[str]
) -> None:
    for label, world in zip(("pinned", "dispersed"), worlds, strict=True):
        assert stored_digest(world.path) == world.stored_digest, label  # taken once the setup was finished
        store, _author = session_store(world.session)
        report = check_full(store)
        assert report.is_clean and report.complete, (label, report.violations)
        assert raw(world.path, "SELECT count(*) FROM quotation")[0][0] == 5_404 + world.facts.extra_quotations
    with capsys.disabled():
        print(f"\nA9.1d stored digests: {[w.stored_digest for w in worlds]}")
