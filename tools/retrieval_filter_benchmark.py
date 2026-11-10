r"""A9.1d filtered-retrieval world builder and benchmark: measurements only, never a pass/fail timing gate.

    python -I tools\retrieval_filter_benchmark.py --scratch <new or empty folder outside the repo> --out <report.json>

**World builder** (also loaded by ``tests/app/test_app_retrieval_filters_large.py``, so the oracle campaign and the
benchmark run on the very same project). ``build_pinned_world`` extends a *copy* of the closed Stage 6a large project
(the pinned 1.9 M and 1.0 M code point documents and a short one, 5,404 quotations, 26 codes) with the A7.6 setup: 297
small documents (300 in all), 40 groups of 60 members, 20 typed attributes with values on about 70 % of the documents
and a text attribute ``Corpus`` that separates the three large documents from the rest; all through application
commands except the small documents, which are inserted in one transaction (a normal import takes a backup every
time). The quotations stay on the three large documents. ``disperse`` additionally gives about 40 % of the small
documents one to four quotations with one to three codings each, so a document filter has hundreds of documents to
discriminate between; it only adds records and never touches the pinned ones.

**Benchmark.** Builds both worlds once (setup, not measured), then in each of ``--runs`` (at least 5) comparable runs
opens a fresh copy of the closed project and times ``retrieve_filtered`` for eight kinds of scenario (and the unfiltered
``retrieve_by_code`` for comparison): first call (colder: statement and page caches of that session) and a second
call. Next to the totals it times the parts the retrieval is made of, with the repository functions it uses, so that
the cost of loading every candidate quotation before the document filter is visible: the candidate load, the document
scope, and the codings and views of the kept quotations. It also counts repository statements per scenario and per
``QUERY_CHUNK``. Every number is wall-clock milliseconds in this process on this machine; medians, minima and maxima
over the runs are reported with the result sizes. That the results equal an independent SQL oracle is checked by
``tests/app/test_app_retrieval_filters_large.py``, not here.
"""

import argparse
import json
import platform
import random
import statistics
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import large_corpus as lc  # type: ignore[import-not-found]
import large_project as lp  # type: ignore[import-not-found]

from aspicioqda.app.attributes import create_attribute, set_document_attributes
from aspicioqda.app.document_filters import filter_documents
from aspicioqda.app.groups import create_document_group, set_group_members
from aspicioqda.app.queries import _coding_views
from aspicioqda.app.retrieval import FilteredRetrieval, retrieve_by_code, retrieve_filtered
from aspicioqda.app.session import ProjectSession, SessionOpened, session_store
from aspicioqda.domain.attribute_values import AttributeType
from aspicioqda.domain.document_filter import AttributeCondition, DocumentFilter
from aspicioqda.domain.ids import (
    AttributeId,
    CodeId,
    CodingId,
    DocumentGroupId,
    DocumentId,
    QuotationId,
    RevisionId,
    new_id,
)
from aspicioqda.domain.offsets import CodePoint, CpRange
from aspicioqda.domain.records import Coding, Document, Quotation, SourceRevision, Timestamp
from aspicioqda.domain.retrieval_filter import EMPTY_RETRIEVAL_FILTER, RetrievalFilter
from aspicioqda.storage import repo
from aspicioqda.text.canonical import canonicalize
from aspicioqda.text.hashing import sha256_bytes, sha256_text
from aspicioqda.text.limits import TextLimits

STAMP = Timestamp("2026-11-04T09:15:00.250Z")
SMALL_DOCUMENTS = 297  # with the three large documents: 300
GROUPS = 40
MEMBERS_PER_GROUP = 60
ATTRIBUTES = 20  # typed attributes, plus the text attribute "Corpus": 21
WORLD_SEED = 7_653_391  # the A7.6 seed: the same pinned world
DISPERSION_SEED = 20_261_112
DISPERSION_SHARE = 0.4
KINDS = (AttributeType.TEXT, AttributeType.NUMBER, AttributeType.DATE, AttributeType.BOOLEAN)
POOLS: dict[AttributeType, list[str]] = {
    AttributeType.TEXT: ["a", "b", "caf\u00e9", "cafe\u0301", "  ", "otro texto"],
    AttributeType.NUMBER: ["0", "1", "-2.5", "1234567890123456789012345678", "1234567890123456789012345679"],
    AttributeType.DATE: ["2026-01-01", "2026-06-15", "2026-12-31", "0001-01-01"],
    AttributeType.BOOLEAN: ["true", "false"],
}


@dataclass
class FilterWorld:
    """What the builders made: ids in a fixed order (the three large documents first, then the small ones)."""

    documents: list[DocumentId]
    groups: list[DocumentGroupId]
    attributes: list[tuple[AttributeId, AttributeType]]
    corpus: AttributeId
    dispersed_documents: list[DocumentId] = field(default_factory=list)
    extra_quotations: int = 0
    extra_codings: int = 0


def add_small_documents(session: ProjectSession, count: int) -> list[DocumentId]:
    """Setup: ``count`` small synthetic documents in one transaction (a normal import takes a backup every time)."""
    store, author = session_store(session)
    ids: list[DocumentId] = []
    with store.transaction() as tx:
        for index in range(count):
            raw = f"Documento sint\u00e9tico {index}\nsegunda l\u00ednea\n".encode()
            canonical = canonicalize(raw, TextLimits(max_input_bytes=4096, max_code_points=4096))
            doc = Document(DocumentId(new_id()), f"Peque\u00f1o {index:03d}", "", STAMP, author, STAMP, author)
            rev = SourceRevision(
                RevisionId(new_id()), doc.id, 1, raw, sha256_bytes(raw), "d.txt", "txt", None, "utf-8",
                canonical.had_bom, canonical.eol_style, canonical.text, sha256_text(canonical.text),
                canonical.cp_length, canonical.nfc_stable, STAMP,
            )  # fmt: skip
            repo.insert_document(tx, doc, rev)
            ids.append(doc.id)
    return ids


def build_pinned_world(session: ProjectSession, large_documents: Sequence[DocumentId]) -> FilterWorld:
    """The A7.6 world on an open copy of the pinned large project: ``large_documents`` (three) plus 297 small ones,
    40 groups of 60 members, 20 typed attributes and ``Corpus``. Deterministic apart from the random record ids."""
    documents = [*large_documents, *add_small_documents(session, SMALL_DOCUMENTS)]
    rng = random.Random(WORLD_SEED)
    groups = [create_document_group(session, f"Grupo \u00e1 {n:02d}") for n in range(GROUPS)]
    for group in groups:
        set_group_members(session, group, expected_members=(), members=rng.sample(documents, MEMBERS_PER_GROUP))
    attributes = [
        (create_attribute(session, f"Atributo {n:02d}", KINDS[n % 4]), KINDS[n % 4]) for n in range(ATTRIBUTES)
    ]
    corpus = create_attribute(session, "Corpus", AttributeType.TEXT)
    for position, document in enumerate(documents):
        changes: dict[AttributeId, str | None] = {}
        for attribute, kind in attributes:
            if rng.random() < 0.7:  # the rest keep no row: "missing"
                changes[attribute] = rng.choice(POOLS[kind])
        changes[corpus] = "grande" if position == 0 else "parrafo" if position == 1 else "corto"
        set_document_attributes(session, document, expected_values={}, changes=changes)
    return FilterWorld(documents, groups, attributes, corpus)


def disperse(session: ProjectSession, world: FilterWorld) -> FilterWorld:
    """Add quotations and codings to about 40 % of the small documents (one transaction, records only added). Returns
    the world with the dispersed documents and the extra counts filled in."""
    store, author = session_store(session)
    rng = random.Random(DISPERSION_SEED)
    dispersed: list[DocumentId] = []
    quotations = codings = 0
    with store.transaction() as tx:
        codable = [code.id for code in repo.list_codes(tx) if code.is_codable]
        for document_id in world.documents[3:]:
            if rng.random() >= DISPERSION_SHARE:
                continue
            revision = repo.get_current_revision(tx, document_id)
            assert revision is not None
            dispersed.append(document_id)
            for _ in range(rng.randint(1, 4)):
                start = rng.randrange(0, revision.cp_length - 1)
                end = rng.randint(start + 1, min(revision.cp_length, start + 14))
                anchor = CpRange(revision.id, revision.text_sha256, CodePoint(start), CodePoint(end))
                quotation = Quotation(
                    QuotationId(new_id()),
                    document_id,
                    anchor,
                    revision.text[start:end],
                    "",
                    STAMP,
                    author,
                    STAMP,
                    author,
                )
                repo.insert_quotation(tx, quotation)
                quotations += 1
                for code_id in rng.sample(codable, rng.randint(1, 3)):
                    repo.insert_coding(tx, Coding(CodingId(new_id()), quotation.id, code_id, STAMP, author))
                    codings += 1
    return FilterWorld(world.documents, world.groups, world.attributes, world.corpus, dispersed, quotations, codings)


# --- scenarios and measurements --------------------------------------------------------------------------------


def closure_names(name: str) -> set[str]:
    """The code and all its descendants by name, from the generator's code tree (independent of the hierarchy code)."""
    found: set[str] = set()
    for root, mids in lc.CODE_TREE:
        if name == root:
            found.add(root)
            for mid, leaves in mids:
                found.update({mid, *leaves})
        for mid, leaves in mids:
            if name == mid:
                found.update({mid, *leaves})
            if name in leaves:
                found.add(name)
    return found


@dataclass(frozen=True)
class Scenario:
    key: str
    label: str
    code: str
    include: bool
    criteria: RetrievalFilter | None  # None: the unfiltered ``retrieve_by_code``


def scenarios(session: ProjectSession, world: FilterWorld) -> list[Scenario]:
    main, small = world.documents[0], world.documents[2]
    store, _author = session_store(session)
    with store.read() as read:
        memberships = set(repo.list_group_memberships(read))
    holding_main = next(group for group in world.groups if (group, main) in memberships)
    twenty_two = [*world.documents[:2], *world.documents[3:23]]

    def corpus(values: set[str]) -> DocumentFilter:
        return DocumentFilter.of([], [AttributeCondition(world.corpus, frozenset(values))])

    root = "Trabajo"
    both = DocumentFilter.of([holding_main], [AttributeCondition(world.corpus, frozenset({"grande", "parrafo"}))])
    return [
        Scenario("s1a", "unfiltered root with subcodes (retrieve_by_code)", root, True, None),
        Scenario("s1b", "unfiltered root with subcodes (empty filter)", root, True, EMPTY_RETRIEVAL_FILTER),
        Scenario("s2", "unfiltered leaf Salario (retrieve_by_code)", "Salario", False, None),
        Scenario("s3", "document-only: 22 documents incl. the two largest", root, True, RetrievalFilter.of(twenty_two)),
        Scenario(
            "s4",
            "group-only: a group holding the main document",
            root,
            True,
            RetrievalFilter(documents=DocumentFilter.of([holding_main], [])),
        ),
        Scenario("s5a", "attribute-only: Corpus = grande", root, True, RetrievalFilter(documents=corpus({"grande"}))),
        Scenario("s5b", "attribute-only: Corpus = corto", root, True, RetrievalFilter(documents=corpus({"corto"}))),
        Scenario(
            "s6",
            "combined: 22 documents, that group, Corpus grande or parrafo",
            root,
            True,
            RetrievalFilter.of(twenty_two, both),
        ),
        Scenario(
            "s7", "zero-result: Corpus = a value nobody holds", root, True, RetrievalFilter(documents=corpus({"nadie"}))
        ),
        Scenario("s8", "highly selective: the short document only", root, True, RetrievalFilter.of([small])),
    ]


def ms(since: float) -> float:
    return (time.perf_counter() - since) * 1000.0


def sizes_of(session: ProjectSession, scenario: Scenario, code_ids: dict[str, CodeId]) -> dict[str, float]:
    code_id = code_ids[scenario.code]
    if scenario.criteria is None:
        plain = retrieve_by_code(session, code_id, scenario.include)
        return {
            "candidates": float(plain.total_quotations),
            "returned": float(plain.total_quotations),
            "matching_codings": float(plain.matching_codings),
        }
    found: FilteredRetrieval = retrieve_filtered(session, code_id, scenario.include, scenario.criteria)
    return {
        "candidates": float(found.unfiltered_total_quotations),
        "returned": float(found.retrieval.total_quotations),
        "matching_codings": float(found.retrieval.matching_codings),
        "documents_in_scope": float(found.documents_in_scope),
        "documents_with_results": float(found.documents_with_results),
    }


def run_call(session: ProjectSession, scenario: Scenario, code_ids: dict[str, CodeId]) -> None:
    code_id = code_ids[scenario.code]
    if scenario.criteria is None:
        retrieve_by_code(session, code_id, scenario.include)
    else:
        retrieve_filtered(session, code_id, scenario.include, scenario.criteria)


def count_statements(call: Callable[[], object]) -> int:
    """How many repository statements one call runs (every repository read goes through ``repo._reader``)."""
    statements = 0
    original = repo._reader

    def counting(q: Any) -> Any:
        nonlocal statements
        statements += 1
        return original(q)

    vars(repo)["_reader"] = counting
    try:
        call()
    finally:
        vars(repo)["_reader"] = original
    return statements


def statements_with_chunk(size: int, session: ProjectSession, scenario: Scenario, code_ids: dict[str, CodeId]) -> int:
    previous = repo.QUERY_CHUNK
    vars(repo)["QUERY_CHUNK"] = size
    try:
        return count_statements(lambda: run_call(session, scenario, code_ids))
    finally:
        vars(repo)["QUERY_CHUNK"] = previous


def components(session: ProjectSession, world: FilterWorld, code_ids: dict[str, CodeId]) -> dict[str, float]:
    """The parts the root-with-subcodes retrieval is made of, timed with the repository functions it uses, each in
    its own read transaction (warm: after the scenarios): loading every candidate quotation, the document scope, and
    the codings and views of all candidates against those of the short document only."""
    out: dict[str, float] = {}
    store, _author = session_store(session)
    wanted = [code_ids[name] for name in sorted(closure_names("Trabajo"))]
    small = world.documents[2]
    with store.read() as read:
        started = time.perf_counter()
        matched = repo.list_codings_for_codes(read, wanted)
        out["parts|candidate codings of the root and its subcodes"] = ms(started)
        quotation_ids = list(dict.fromkeys(c.quotation_id for c in matched))
        started = time.perf_counter()
        quotations = repo.list_quotations_by_ids(read, quotation_ids)
        out["parts|candidate quotations loaded (all of them)"] = ms(started)
        out["parts|candidates"] = float(len(quotations))
        started = time.perf_counter()
        _coding_views(read, repo.list_codings_for_quotations(read, [q.id for q in quotations]))
        out["parts|codings and views of all candidates"] = ms(started)
        few = [q.id for q in quotations if q.document_id == small]
        started = time.perf_counter()
        _coding_views(read, repo.list_codings_for_quotations(read, few))
        out["parts|codings and views of the short document's quotations only"] = ms(started)
        out["parts|short document's quotations"] = float(len(few))
    group_filter = scenarios(session, world)[4].criteria
    assert group_filter is not None
    started = time.perf_counter()
    filter_documents(session, group_filter.documents)
    out["parts|document scope of the group filter (filter_documents)"] = ms(started)
    started = time.perf_counter()
    filter_documents(session, DocumentFilter())
    out["parts|document scope of the empty filter (filter_documents)"] = ms(started)
    return out


def statement_table(session: ProjectSession, world: FilterWorld, code_ids: dict[str, CodeId]) -> list[dict[str, Any]]:
    """Repository statements per scenario and per ``QUERY_CHUNK``: not constant; it follows the number of batches."""
    rows: list[dict[str, Any]] = []
    for scenario in scenarios(session, world):
        sizes = sizes_of(session, scenario, code_ids)
        counts = {
            str(chunk): statements_with_chunk(chunk, session, scenario, code_ids)
            for chunk in (50, 100, 400, 1600, 6400)
        }
        rows.append(
            {
                "scenario": scenario.key,
                "label": scenario.label,
                "candidates": int(sizes["candidates"]),
                "returned": int(sizes["returned"]),
                "statements_by_chunk": counts,
            }
        )
    return rows


def open_copy(template: Path, folder: Path) -> ProjectSession:
    opened = ProjectSession.open(lp.copy_closed_project(template, folder))
    if not isinstance(opened, SessionOpened):
        raise SystemExit(f"could not open the copy: {opened}")
    return opened.session


def one_run(
    template: Path, scratch: Path, label: str, index: int, code_ids: dict[str, CodeId], world: FilterWorld
) -> dict[str, float]:
    started = time.perf_counter()
    session = open_copy(template, scratch / f"{label}-run{index}")
    out: dict[str, float] = {f"{label}|open_ms": ms(started)}
    try:
        for scenario in scenarios(session, world):
            first = time.perf_counter()
            run_call(session, scenario, code_ids)
            out[f"{label}|{scenario.key}|first_ms"] = ms(first)
            second = time.perf_counter()
            run_call(session, scenario, code_ids)
            out[f"{label}|{scenario.key}|second_ms"] = ms(second)
            for name, value in sizes_of(session, scenario, code_ids).items():
                out[f"{label}|{scenario.key}|{name}"] = value
        for name, value in components(session, world, code_ids).items():
            out[f"{label}|{name}"] = value
    finally:
        session.close()
    return out


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scratch", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--runs", type=int, default=5)
    args = parser.parse_args(argv)
    if args.runs < 5:
        raise SystemExit("--runs must be at least 5")
    scratch = Path(args.scratch).resolve()
    repository = Path(__file__).resolve().parents[1]
    if repository in scratch.parents or scratch == repository:
        raise SystemExit("--scratch must be outside the repository")
    if scratch.exists() and any(scratch.iterdir()):
        raise SystemExit(f"--scratch must be a new or empty folder: {scratch}")
    scratch.mkdir(parents=True, exist_ok=True)
    print("building the large project (setup, not measured) ...", flush=True)
    project = lp.build_large_project(scratch / "plantilla" / "grande.aspicio", scratch / "fuentes")
    large = [project.main.document_id, project.paragraph.document_id, project.small.document_id]
    session = open_copy(project.path, scratch / "pinned")
    try:
        world = build_pinned_world(session, large)
    finally:
        session.close()
    pinned_path = scratch / "pinned" / project.path.name
    session = open_copy(pinned_path, scratch / "dispersed")
    try:
        spread = disperse(session, world)
    finally:
        session.close()
    dispersed_path = scratch / "dispersed" / project.path.name
    worlds = {"pinned": (pinned_path, world), "dispersed": (dispersed_path, spread)}
    runs: list[dict[str, float]] = []
    for index in range(1, args.runs + 1):
        print(f"run {index} of {args.runs} ...", flush=True)
        measured: dict[str, float] = {}
        for label, (path, facts) in worlds.items():
            measured.update(one_run(path, scratch, label, index, project.code_ids, facts))
        runs.append(measured)
    metrics: list[dict[str, Any]] = []
    for key in sorted(runs[0]):
        values = [run[key] for run in runs]
        metrics.append(
            {
                "id": key,
                "median": round(statistics.median(values), 2),
                "min": round(min(values), 2),
                "max": round(max(values), 2),
                "runs": [round(v, 2) for v in values],
            }
        )
    statements: dict[str, list[dict[str, Any]]] = {}
    for label, (path, facts) in worlds.items():
        counted = open_copy(path, scratch / f"{label}-statements")
        try:
            statements[label] = statement_table(counted, facts, project.code_ids)
        finally:
            counted.close()
    report = {
        "tool": "tools/retrieval_filter_benchmark.py (Stage A9.1d)",
        "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "python": sys.version.split()[0],
        "os": platform.platform(),
        "corpus": {"main_sha256": lc.PINNED["main"]["sha256"], "paragraph_sha256": lc.PINNED["paragraph"]["sha256"]},
        "documents": len(world.documents),
        "groups": len(world.groups),
        "attributes": len(world.attributes) + 1,
        "pinned_codings": project.coding_count,
        "extra_quotations": spread.extra_quotations,
        "extra_codings": spread.extra_codings,
        "documents_with_extra_quotations": len(spread.dispersed_documents),
        "runs": args.runs,
        "metrics": metrics,
        "statements": statements,
        "method": (
            "fresh copy of the closed project and a fresh session per run and world; each scenario timed twice "
            "(first = colder, second = warm); 'parts|' rows are repository functions in one read transaction each, "
            "warm; wall clock in this process; no thresholds"
        ),
    }
    Path(args.out).write_bytes((json.dumps(report, indent=2, sort_keys=True) + "\n").encode("utf-8"))
    print(f"report written to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
