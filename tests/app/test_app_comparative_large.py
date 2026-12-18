"""Stage A11.2: ``retrieve_comparative`` on the large synthetic worlds against the independent SQL oracle (``large``).

Synthetic data only. Reuses the 300-document, 40-group, 21-attribute, 5,404+-quotation pinned and dispersed worlds from
``tools/retrieval_filter_benchmark.py`` and the independent read-only SQLite oracle from
``tests/app/test_app_comparative.py`` (one oracle, not two).

Verifies oracle parity and ``retrieve_filtered`` parity across ``QUERY_CHUNK = 400`` boundaries, 10-20 simultaneous
overlapping groups, attribute comparisons with NFC/NFD, 28-digit decimals, dates, booleans and explicit "Sin valor",
single-read / constant-SQL-per-K invariants, and prints empirical wall-clock latencies (without brittle CI thresholds).
"""

import hashlib
import importlib.util
import math
import random
import statistics
import sys
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from tests.app.test_app_comparative import (
    ExpectedComparative,
    comparative_oracle,
    raw,
    single_slice_filter,
)

from aspicioqda.app.comparative import ComparativeRetrieval, retrieve_comparative
from aspicioqda.app.retrieval import retrieve_filtered
from aspicioqda.app.session import ProjectSession, SessionOpened, session_store
from aspicioqda.domain.comparative import (
    MAX_COMPARISON_SLICES,
    AttributeComparison,
    AttributeSliceSpec,
    ComparativeQuery,
    ComparisonAxis,
    GroupComparison,
)
from aspicioqda.domain.ids import AttributeId, CodeId, DocumentGroupId
from aspicioqda.storage import repo
from aspicioqda.storage.integrity import check_full

pytestmark = pytest.mark.large

TOOLS = Path(__file__).resolve().parents[2] / "tools"

SEED = 20_261_206
PINNED_QUERIES = 35
DISPERSED_QUERIES = 70

NFC = "caf" + chr(0xE9)
NFD = "cafe" + chr(0x301)
GRANDE, PARRAFO, CORTO, NADIE = "grande", "parrafo", "corto", "nadie"


def load_tool(name: str) -> ModuleType:
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, TOOLS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def bench(lp: ModuleType) -> ModuleType:
    return load_tool("retrieval_filter_benchmark")


@dataclass
class Large:
    session: ProjectSession
    path: Path
    facts: Any
    codes: dict[str, CodeId]
    codings: dict[str, set[str]]
    codes_of: dict[str, set[str]]
    stored_digest: str


def stored_digest(path: Path) -> str:
    digest = hashlib.sha256()
    for table in ("quotation", "coding", "code", "document_group_member", "document_attribute_value", "document"):
        for row in raw(path, f"SELECT * FROM {table} ORDER BY 1, 2"):
            digest.update(repr(row).encode("utf-8"))
    return digest.hexdigest()


def read_world(session: ProjectSession, path: Path, facts: Any, codes: dict[str, CodeId]) -> Large:
    codings: dict[str, set[str]] = {}
    codes_of: dict[str, set[str]] = {}
    for coding_id, quotation_id, code_id in raw(path, "SELECT id, quotation_id, code_id FROM coding"):
        codings.setdefault(str(quotation_id), set()).add(str(coding_id))
        codes_of.setdefault(str(quotation_id), set()).add(str(code_id))
    return Large(session, path, facts, codes, codings, codes_of, stored_digest(path))


@pytest.fixture(scope="module")
def worlds(
    bench: ModuleType, lp: ModuleType, large_project: Any, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[tuple[Large, Large]]:
    folder = tmp_path_factory.mktemp("a112_large")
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


def verify_large(
    world: Large, query: ComparativeQuery, *, check_filtered_parity: bool = False
) -> tuple[ComparativeRetrieval, ExpectedComparative]:
    found = retrieve_comparative(world.session, query)
    axis = query.axis
    if isinstance(axis, GroupComparison):
        expected = comparative_oracle(world.path, query.code_id, query.include_subcodes, group_ids=axis.group_ids)
    else:
        expected = comparative_oracle(
            world.path,
            query.code_id,
            query.include_subcodes,
            attribute_id=axis.attribute_id,
            attribute_values=tuple(s.value for s in axis.slices),
        )
    assert found.query == query
    assert found.code_id == expected.code_id and found.code_name == expected.code_name
    assert found.is_codable == expected.is_codable and found.include_subcodes == expected.include_subcodes
    assert found.axis.value == expected.axis
    assert found.attribute_id == expected.attribute_id and found.attribute_name == expected.attribute_name
    assert (None if found.attribute_type is None else found.attribute_type.value) == expected.attribute_type
    assert found.documents_total == expected.documents_total == 300
    assert found.unfiltered_total_quotations == expected.unfiltered_total_quotations
    assert found.union_distinct_quotations == expected.union_distinct_quotations
    assert found.sum_slice_quotations == expected.sum_slice_quotations
    assert found.overlapping_documents == expected.overlapping_documents
    assert found.overlapping_quotations == expected.overlapping_quotations
    assert [(d.document_id, d.name) for d in found.document_names] == expected.document_names
    assert len(found.slices) == len(expected.slices)

    if found.axis is ComparisonAxis.ATTRIBUTE:
        assert found.overlapping_documents == 0 and found.overlapping_quotations == 0
        assert found.union_distinct_quotations == found.sum_slice_quotations

    for got_slice, exp_slice in zip(found.slices, expected.slices, strict=True):
        assert got_slice.index == exp_slice.index
        assert got_slice.group_id == exp_slice.group_id
        assert got_slice.canonical_value == exp_slice.canonical_value
        assert got_slice.is_missing == exp_slice.is_missing
        assert got_slice.label == exp_slice.label
        assert got_slice.documents_in_slice == len(exp_slice.documents_in_slice)
        assert got_slice.documents_with_results == exp_slice.documents_with_results
        ret = got_slice.retrieval
        assert [r.view.quotation_id for r in ret.quotations] == exp_slice.quotations
        assert ret.total_quotations == len(exp_slice.quotations)
        assert ret.direct_quotations == len(exp_slice.direct)
        assert ret.subcode_only_quotations == len(exp_slice.quotations) - len(exp_slice.direct)
        assert ret.matching_codings == sum(len(v) for v in exp_slice.matched.values())
        assert ret.descendant_codes == expected.descendants
        for item in ret.quotations:
            wanted = exp_slice.matched[item.view.quotation_id]
            assert {m.coding_id for m in item.matched} == wanted and len(item.matched) == len(wanted)
            assert {c.coding_id for c in item.view.codings} == world.codings[item.view.quotation_id]
        if check_filtered_parity:
            filtered = retrieve_filtered(
                world.session, query.code_id, query.include_subcodes, single_slice_filter(query, got_slice.index)
            )
            assert got_slice.retrieval == filtered.retrieval
            assert got_slice.documents_in_slice == filtered.documents_in_scope
            assert got_slice.documents_with_results == filtered.documents_with_results
    return found, expected


def attr_pools(world: Large) -> dict[AttributeId, list[str | None]]:
    bench = load_tool("retrieval_filter_benchmark")
    out: dict[AttributeId, list[str | None]] = {}
    for attribute_id, kind in world.facts.attributes:
        extra: dict[str, list[str]] = {"text": [NADIE], "number": ["99"], "date": ["1999-12-31"], "boolean": []}
        out[attribute_id] = [*bench.POOLS[kind], *extra[kind.value], None]
    out[world.facts.corpus] = [GRANDE, PARRAFO, CORTO, NADIE, None]
    return out


# --- 1. Directed large-world cases: 10-20 overlapping groups & all attribute types with Sin valor -----------------


def test_ten_and_twenty_simultaneous_overlapping_groups_match_oracle_and_retrieve_filtered(
    worlds: tuple[Large, Large],
) -> None:
    for world in worlds:
        groups: list[DocumentGroupId] = world.facts.groups
        for k in (10, MAX_COMPARISON_SLICES):
            for code_key, include in (("Trabajo", True), ("Salario", False)):
                query = ComparativeQuery(world.codes[code_key], include, GroupComparison(tuple(groups[:k])))
                found, _ = verify_large(world, query, check_filtered_parity=(k == 10))
                assert found.overlapping_documents > 0
                assert found.unfiltered_total_quotations > repo.QUERY_CHUNK or code_key == "Salario"
                if found.union_distinct_quotations > 0 and k == MAX_COMPARISON_SLICES:
                    assert found.sum_slice_quotations >= found.union_distinct_quotations


def test_attribute_comparisons_with_missing_and_unicode_match_oracle_in_both_worlds(
    worlds: tuple[Large, Large],
) -> None:
    for world in worlds:
        kinds = {kind.value: attr_id for attr_id, kind in reversed(world.facts.attributes)}
        text_attr, num_attr, date_attr, bool_attr = (kinds[k] for k in ("text", "number", "date", "boolean"))
        corpus_attr: AttributeId = world.facts.corpus
        queries = [
            ComparativeQuery(
                world.codes["Trabajo"],
                True,
                AttributeComparison(
                    corpus_attr,
                    (
                        AttributeSliceSpec(GRANDE),
                        AttributeSliceSpec(PARRAFO),
                        AttributeSliceSpec(CORTO),
                        AttributeSliceSpec(NADIE),
                        AttributeSliceSpec(None),
                    ),
                ),
            ),
            ComparativeQuery(
                world.codes["Trabajo"],
                True,
                AttributeComparison(
                    text_attr,
                    (
                        AttributeSliceSpec(NFC),
                        AttributeSliceSpec(NFD),
                        AttributeSliceSpec("  "),
                        AttributeSliceSpec(NADIE),
                        AttributeSliceSpec(None),
                    ),
                ),
            ),
            ComparativeQuery(
                world.codes["Condiciones"],
                True,
                AttributeComparison(
                    num_attr,
                    (
                        AttributeSliceSpec("1234567890123456789012345678"),
                        AttributeSliceSpec("1234567890123456789012345679"),
                        AttributeSliceSpec("-2.5"),
                        AttributeSliceSpec("0"),
                        AttributeSliceSpec(None),
                    ),
                ),
            ),
            ComparativeQuery(
                world.codes["Trabajo"],
                False,
                AttributeComparison(
                    date_attr,
                    (AttributeSliceSpec("2026-01-01"), AttributeSliceSpec("2026-06-15"), AttributeSliceSpec(None)),
                ),
            ),
            ComparativeQuery(
                world.codes["Trabajo"],
                True,
                AttributeComparison(
                    bool_attr,
                    (AttributeSliceSpec("true"), AttributeSliceSpec("false"), AttributeSliceSpec(None)),
                ),
            ),
        ]
        for query in queries:
            found, _ = verify_large(world, query, check_filtered_parity=True)
            assert found.overlapping_documents == 0 and found.overlapping_quotations == 0
            assert found.union_distinct_quotations == found.sum_slice_quotations


# --- 2. Seeded large-world campaign -------------------------------------------------------------------------------


def _run_seeded_campaign(world: Large, total: int, seed: int) -> dict[str, int]:
    rng = random.Random(seed)
    pools = attr_pools(world)
    code_keys = list(world.codes)
    attr_ids = list(pools)
    coverage: dict[str, int] = {}

    def note(name: str, condition: object = True) -> None:
        coverage[name] = coverage.get(name, 0) + int(bool(condition))

    for _ in range(total):
        code_key = rng.choice(code_keys)
        include = rng.random() < 0.5
        if rng.random() < 0.5:
            k = rng.choice([2, 3, 5, 10, 15, MAX_COMPARISON_SLICES])
            picked = tuple(rng.sample(world.facts.groups, k))
            query = ComparativeQuery(world.codes[code_key], include, GroupComparison(picked))
        else:
            attr_id = rng.choice(attr_ids)
            pool = pools[attr_id]
            k = rng.randint(2, min(6, len(pool)))
            picked_vals = tuple(AttributeSliceSpec(v) for v in rng.sample(pool, k))
            query = ComparativeQuery(world.codes[code_key], include, AttributeComparison(attr_id, picked_vals))
        found, _ = verify_large(world, query, check_filtered_parity=False)
        note("queries")
        note("groups_axis", found.axis is ComparisonAxis.GROUPS)
        note("attribute_axis", found.axis is ComparisonAxis.ATTRIBUTE)
        note("candidates_cross_chunk", found.unfiltered_total_quotations > repo.QUERY_CHUNK)
        note("union_cross_chunk", found.union_distinct_quotations > repo.QUERY_CHUNK)
        note("overlapping_groups", found.overlapping_documents > 0)
        note("missing_slice", any(s.is_missing for s in found.slices))
        note("non_empty", found.union_distinct_quotations > 0)
    return coverage


def test_seeded_large_world_comparative_campaign_equals_oracle(
    worlds: tuple[Large, Large], capsys: pytest.CaptureFixture[str]
) -> None:
    for index, (label, world, total) in enumerate(
        (("pinned", worlds[0], PINNED_QUERIES), ("dispersed", worlds[1], DISPERSED_QUERIES))
    ):
        coverage = _run_seeded_campaign(world, total, SEED + index)
        with capsys.disabled():
            print(f"\nA11.2 large campaign {label} seed={SEED + index} coverage={dict(sorted(coverage.items()))}")
        assert coverage["queries"] == total
        assert coverage["groups_axis"] >= 10 and coverage["attribute_axis"] >= 10
        assert coverage["candidates_cross_chunk"] >= 5 and coverage["overlapping_groups"] >= 10
        assert coverage["missing_slice"] >= 5


# --- 3. QUERY_CHUNK = 400 boundaries ------------------------------------------------------------------------------


def test_query_chunk_boundaries_never_change_large_comparative_results(
    worlds: tuple[Large, Large], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    world = worlds[1]  # dispersed world: > 5,500 quotations across 100+ documents
    queries = [
        ComparativeQuery(
            world.codes["Trabajo"],
            True,
            GroupComparison(tuple(world.facts.groups[:10])),
        ),
        ComparativeQuery(
            world.codes["Trabajo"],
            True,
            AttributeComparison(
                world.facts.corpus,
                (AttributeSliceSpec(GRANDE), AttributeSliceSpec(PARRAFO), AttributeSliceSpec(CORTO)),
            ),
        ),
    ]
    runs = 0
    tested_chunks: set[int] = set()
    for query in queries:
        baseline, _ = verify_large(world, query)
        candidates = baseline.unfiltered_total_quotations
        union_count = baseline.union_distinct_quotations
        assert candidates > repo.QUERY_CHUNK and union_count > repo.QUERY_CHUNK
        boundary_chunks = sorted(
            {
                repo.QUERY_CHUNK - 1,
                repo.QUERY_CHUNK,
                repo.QUERY_CHUNK + 1,
                union_count - 1,
                union_count,
                union_count + 1,
                candidates - 1,
                candidates,
                candidates + 1,
            }
        )
        for chunk in boundary_chunks:
            tested_chunks.add(chunk)
            with monkeypatch.context() as patch:
                patch.setattr(repo, "QUERY_CHUNK", chunk)
                again, _ = verify_large(world, query)
            assert again == baseline, chunk
            runs += 1
    with capsys.disabled():
        print(f"\nA11.2 large chunk-boundary runs: {runs}, chunk sizes tested: {sorted(tested_chunks)}")
    assert runs >= 10


# --- 4. Single-read & statement-count formula across K = 2, 10, 20 ------------------------------------------------


def count_statements(call: Callable[[], object], monkeypatch: pytest.MonkeyPatch) -> int:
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


def predicted_comparative_statements(world: Large, found: ComparativeRetrieval, chunk: int) -> int:
    """Exact repository SQL statement count for ``retrieve_comparative`` -- zero terms depend on slice count K."""

    def batches(size: int) -> int:
        return math.ceil(size / chunk) if size else 0

    # 1 (get_code) + 1 (list_document_groups or list_attributes) + (1 if include_subcodes else 0) (list_codes)
    # + 1 (list_documents) + 1 (list_group_memberships or list_attribute_values)
    total = 4 + (1 if found.include_subcodes else 0)
    descendants = found.slices[0].retrieval.descendant_codes
    total += batches(descendants + 1)  # list_codings_for_codes
    candidates = found.unfiltered_total_quotations
    total += batches(candidates) + (1 if candidates else 0)  # list_quotations_by_ids + SELECT id, created_at
    union_kept = found.union_distinct_quotations
    if union_kept:
        union_qids = {r.view.quotation_id for s in found.slices for r in s.retrieval.quotations}
        distinct_codes = {c for qid in union_qids for c in world.codes_of[qid]}
        total += batches(union_kept) + len(distinct_codes)
        total += 2  # Issue #11: read-only document and quotation display-numbering queries
    return total


def _check_single_read_and_statements(world: Large, monkeypatch: pytest.MonkeyPatch) -> None:
    store, _author = session_store(world.session)
    opened: list[str] = []
    real_read = type(store).read

    def counting_read(self: Any) -> Any:
        opened.append("read")
        return real_read(self)

    def refusing_write(self: Any) -> Any:
        raise AssertionError("comparative retrieval must not open a write transaction")

    with monkeypatch.context() as patch:
        patch.setattr(type(store), "read", counting_read)
        patch.setattr(type(store), "transaction", refusing_write)
        for k in (2, 10, MAX_COMPARISON_SLICES):
            opened.clear()
            query = ComparativeQuery(world.codes["Trabajo"], True, GroupComparison(tuple(world.facts.groups[:k])))
            holder: list[ComparativeRetrieval] = []

            def run(q: ComparativeQuery = query, h: list[ComparativeRetrieval] = holder) -> None:
                h.append(retrieve_comparative(world.session, q))

            measured = count_statements(run, monkeypatch)
            assert opened == ["read"]
            assert measured == predicted_comparative_statements(world, holder[0], repo.QUERY_CHUNK)


def test_single_read_and_statement_formula_independent_of_k_on_large_worlds(
    worlds: tuple[Large, Large], monkeypatch: pytest.MonkeyPatch
) -> None:
    for world in worlds:
        _check_single_read_and_statements(world, monkeypatch)


# --- 5. Empirical latency measurement (no brittle CI wall-clock assertions) ---------------------------------------


def test_empirical_large_world_comparative_latencies(
    worlds: tuple[Large, Large], capsys: pytest.CaptureFixture[str]
) -> None:
    """Measure cold and warm wall-clock latencies across 2/10/20 overlapping groups and attribute + Sin valor."""
    pinned, dispersed = worlds
    runs = 5
    lines: list[str] = ["\nA11.2 empirical large-world comparative latencies (wall-clock ms, no CI threshold):"]
    for label, world in (("pinned", pinned), ("dispersed", dispersed)):
        bool_attr = next(a for a, kind in world.facts.attributes if kind.value == "boolean")
        scenarios = [
            (
                "groups_k2_subcodes",
                ComparativeQuery(world.codes["Trabajo"], True, GroupComparison(tuple(world.facts.groups[:2]))),
            ),
            (
                "groups_k10_subcodes",
                ComparativeQuery(world.codes["Trabajo"], True, GroupComparison(tuple(world.facts.groups[:10]))),
            ),
            (
                "groups_k20_subcodes",
                ComparativeQuery(
                    world.codes["Trabajo"], True, GroupComparison(tuple(world.facts.groups[:MAX_COMPARISON_SLICES]))
                ),
            ),
            (
                "attr_corpus_5slices_with_missing",
                ComparativeQuery(
                    world.codes["Trabajo"],
                    True,
                    AttributeComparison(
                        world.facts.corpus,
                        (
                            AttributeSliceSpec(GRANDE),
                            AttributeSliceSpec(PARRAFO),
                            AttributeSliceSpec(CORTO),
                            AttributeSliceSpec(NADIE),
                            AttributeSliceSpec(None),
                        ),
                    ),
                ),
            ),
            (
                "attr_bool_3slices_with_missing",
                ComparativeQuery(
                    world.codes["Trabajo"],
                    True,
                    AttributeComparison(
                        bool_attr,
                        (AttributeSliceSpec("true"), AttributeSliceSpec("false"), AttributeSliceSpec(None)),
                    ),
                ),
            ),
        ]
        for name, query in scenarios:
            samples: list[float] = []
            result: ComparativeRetrieval | None = None
            for _ in range(runs):
                started = time.perf_counter()
                result = retrieve_comparative(world.session, query)
                samples.append((time.perf_counter() - started) * 1000.0)
            assert result is not None
            med = statistics.median(samples)
            lines.append(
                f"  {label:9s} | {name:32s} | slices={len(result.slices):2d} "
                f"| union={result.union_distinct_quotations:4d} sum={result.sum_slice_quotations:5d} "
                f"| overlap_docs={result.overlapping_documents:3d} overlap_q={result.overlapping_quotations:4d} "
                f"| median={med:6.2f} ms (min={min(samples):6.2f}, max={max(samples):6.2f})"
            )
    with capsys.disabled():
        print("\n".join(lines))


# --- 6. Zero writes & integrity clean -----------------------------------------------------------------------------


def test_after_everything_large_worlds_are_unchanged_and_integrity_clean(worlds: tuple[Large, Large]) -> None:
    for label, world in zip(("pinned", "dispersed"), worlds, strict=True):
        assert stored_digest(world.path) == world.stored_digest, label
        store, _author = session_store(world.session)
        report = check_full(store)
        assert report.is_clean and report.complete, (label, report.violations)
