"""Stage 6a: the stored large project (application layer, no Qt). Synthetic data only.

The project (``large_project`` in tests/conftest.py) holds a ~1.9 M code point document with 5,000 planned quotations
and their codings, a one-paragraph document with 400, and a short second document. Expectations come from the
generator (``tools/large_corpus.py``): its emission log, its quotation plan and an encoder-based UTF-16 oracle,
never from the position map under test. Group: ``large`` (runs as its own explicit gate step).
"""

import csv
import hashlib
import io
import json
from bisect import bisect_left
from collections import Counter
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from aspicioqda.app import commands, queries
from aspicioqda.app.session import ProjectSession, SessionOpened, session_store
from aspicioqda.domain.errors import ErrorCode, ValidationError
from aspicioqda.domain.ids import CodeId, new_id
from aspicioqda.domain.offsets import CodePoint, CpRange
from aspicioqda.domain.records import parse_timestamp
from aspicioqda.interchange.codebook import export_codebook
from aspicioqda.interchange.coded_quotations import ExportFormat, ExportSummary, export_coded_quotations
from aspicioqda.storage import repo
from aspicioqda.storage.integrity import check_full
from aspicioqda.storage.locking import acquire_project_lock
from aspicioqda.text.errors import PositionOutOfRangeError, SurrogateInteriorError
from aspicioqda.text.graphemes import GraphemeBoundaries
from aspicioqda.text.positions import PositionMap

pytestmark = pytest.mark.large

HARNESS = Path(__file__).resolve().parents[2] / "docs" / "research-baseline" / "harness"


def open_session(path: Path) -> ProjectSession:
    result = ProjectSession.open(path)
    assert isinstance(result, SessionOpened), result
    return result.session


@pytest.fixture(scope="module")
def shared_path(lp: ModuleType, large_project: Any, tmp_path_factory: pytest.TempPathFactory) -> Path:
    copied: Path = lp.copy_closed_project(large_project.path, tmp_path_factory.mktemp("shared") / "copia")
    return copied


@pytest.fixture(scope="module")
def session(shared_path: Path) -> Iterator[ProjectSession]:
    opened = open_session(shared_path)
    yield opened
    opened.close()


@pytest.fixture(scope="module")
def views(session: ProjectSession, large_project: Any) -> tuple[queries.QuotationView, ...]:
    return queries.quotations_by_document(session, large_project.main.document_id)


# --- 1-2: the stored revisions are the generated corpora -------------------------------------------


def test_the_stored_revisions_equal_the_generated_corpora(
    session: ProjectSession, large_project: Any, lc: ModuleType
) -> None:
    documents = queries.list_documents(session)
    assert [d.name for d in documents] == [
        large_project.main.name,
        large_project.paragraph.name,
        large_project.small.name,
    ]
    for facts, corpus_text, sha in (
        (large_project.main, lc.main_corpus().text, lc.PINNED["main"]["sha256"]),
        (large_project.paragraph, lc.paragraph_corpus().text, lc.PINNED["paragraph"]["sha256"]),
        (large_project.small, lc.SMALL_DOCUMENT, hashlib.sha256(lc.SMALL_DOCUMENT.encode()).hexdigest()),
    ):
        revision = queries.current_revision_text(session, facts.document_id)
        assert revision.text == corpus_text and revision.text_sha256 == sha == facts.text_sha256
        assert revision.cp_length == len(corpus_text) and revision.revision_id == facts.revision_id
        assert revision.eol_style == ("LF" if "\n" in corpus_text else "none") and not revision.had_bom
        assert revision.original_sha256 == revision.text_sha256  # LF-only UTF-8 without BOM: the bytes are the text
    assert not queries.current_revision_text(session, large_project.main.document_id).nfc_stable  # NFD is kept as is


def test_every_planned_quotation_is_stored_exactly(
    views: tuple[queries.QuotationView, ...], large_project: Any, lc: ModuleType
) -> None:
    corpus = lc.main_corpus()
    facts = large_project.main
    assert len(views) == len(corpus.quotations) == 5_000
    by_id = {v.quotation_id: v for v in views}
    assert len(by_id) == 5_000
    for planned in corpus.quotations:
        stored = by_id[facts.quotation_ids[planned.index]]
        assert (stored.start, stored.end) == (planned.start, planned.end), planned
        assert stored.text_snapshot == corpus.text[planned.start : planned.end]
        assert stored.document_id == facts.document_id and stored.revision_id == facts.revision_id
        assert stored.revision_text_sha256 == facts.text_sha256
    assert [(v.start, v.end, v.quotation_id) for v in views] == sorted((v.start, v.end, v.quotation_id) for v in views)


def test_the_paragraph_and_short_documents_hold_their_planned_quotations(
    session: ProjectSession, large_project: Any, lc: ModuleType
) -> None:
    paragraph = lc.paragraph_corpus()
    stored = {v.quotation_id: v for v in queries.quotations_by_document(session, large_project.paragraph.document_id)}
    assert len(stored) == 400
    for planned in paragraph.quotations:
        view = stored[large_project.paragraph.quotation_ids[planned.index]]
        assert (view.start, view.end) == (planned.start, planned.end)
        assert view.text_snapshot == paragraph.text[planned.start : planned.end]
    small = queries.quotations_by_document(session, large_project.small.document_id)
    expected = lc.small_quotations()
    assert [(v.start, v.end, v.text_snapshot) for v in small] == [
        (s, e, lc.SMALL_DOCUMENT[s:e]) for s, e, _codes in sorted(expected)
    ]


# --- 3: the quotations created through the real command --------------------------------------------


def test_the_real_command_reports_match_the_independent_plan(large_project: Any, lc: ModuleType) -> None:
    corpus = lc.main_corpus()
    reports = large_project.main.command_reports
    assert len(reports) >= 20 and sum(1 for i in reports if corpus.quotations[i].kind.startswith("baseline:")) == 15
    for index, report in reports.items():
        planned = corpus.quotations[index]
        assert (report.start, report.end) == (planned.start, planned.end)
        assert (report.split_start is not None, report.split_end is not None) == (
            planned.split_start,
            planned.split_end,
        )
        if report.split_end is not None:  # the reported cluster must really contain the boundary
            assert report.split_end.cluster_start < planned.end < report.split_end.cluster_end
        if report.split_start is not None:
            assert report.split_start.cluster_start < planned.start < report.split_start.cluster_end
    flagged = {corpus.quotations[i].kind for i, r in reports.items() if r.splits_cluster}
    assert {"split_start", "split_end"} <= flagged


def test_the_embedded_baseline_ranges_keep_their_documented_text_and_flags(
    views: tuple[queries.QuotationView, ...], large_project: Any, lc: ModuleType
) -> None:
    corpus = lc.main_corpus()
    records = {q["id"]: q for q in json.loads((HARNESS / "quotations.json").read_text("utf-8"))["quotations"]}
    by_id = {v.quotation_id: v for v in views}
    seen = 0
    for planned in corpus.quotations:
        if not planned.kind.startswith("baseline:"):
            continue
        record = records[planned.kind.removeprefix("baseline:")]
        stored = by_id[large_project.main.quotation_ids[planned.index]]
        assert stored.text_snapshot == record["text"]
        assert (planned.split_start or planned.split_end) == record["split_cluster"]
        report = large_project.main.command_reports[planned.index]
        assert report.splits_cluster == record["split_cluster"]
        seen += 1
    assert seen == 15


# --- 4-5: exact code point <-> UTF-16 positions, checked against the encoder -----------------------


def test_positions_are_exact_against_the_encoder_at_beginning_middle_end_and_after_thousands_of_astral_characters(
    large_project: Any, lc: ModuleType
) -> None:
    corpus = lc.main_corpus()
    position_map = PositionMap(corpus.text, large_project.main.revision_id)
    assert position_map.cp_length == corpus.cp_length and position_map.u16_length == corpus.utf16_length
    wanted = {0, 1, corpus.cp_length // 2, corpus.cp_length - 1, corpus.cp_length}
    wanted |= {p for q in corpus.quotations for p in (q.start, q.end)}  # 10,000 plan boundaries
    wanted |= set(corpus.astral_positions[::7]) | {a + 1 for a in corpus.astral_positions[::7]}
    oracle = lc.utf16_positions(corpus.text, wanted)
    assert len(oracle) > 10_000
    for cp, u16 in oracle.items():
        assert position_map.to_u16(CodePoint(cp)) == u16, cp
        assert position_map.to_cp(u16) == cp, cp
    # Boundaries really are positioned after thousands of astral characters.
    late = [q for q in corpus.quotations if bisect_left(corpus.astral_positions, q.start) >= 2_000]
    assert len(late) > 1_000


def test_every_surrogate_interior_is_refused_and_never_rounded(large_project: Any, lc: ModuleType) -> None:
    corpus = lc.main_corpus()
    position_map = PositionMap(corpus.text, large_project.main.revision_id)
    oracle = lc.utf16_positions(corpus.text, set(corpus.astral_positions))
    assert len(oracle) == len(corpus.astral_positions) >= 5_000
    for astral_cp, u16 in oracle.items():
        with pytest.raises(SurrogateInteriorError):
            position_map.to_cp(u16 + 1)  # between the high and the low surrogate
        assert position_map.to_cp(u16 + 2) == astral_cp + 1  # the next boundary is exact
    with pytest.raises(PositionOutOfRangeError):
        position_map.to_u16(CodePoint(corpus.cp_length + 1))
    with pytest.raises(PositionOutOfRangeError):
        position_map.to_cp(corpus.utf16_length + 1)


def test_a_stored_range_converts_to_the_widget_range_and_back(
    views: tuple[queries.QuotationView, ...], large_project: Any, lc: ModuleType
) -> None:
    corpus = lc.main_corpus()
    position_map = PositionMap(corpus.text, large_project.main.revision_id)
    oracle = lc.utf16_positions(corpus.text, {p for v in views for p in (v.start, v.end)})
    for view in views:
        anchor = CpRange(view.revision_id, view.revision_text_sha256, view.start, view.end)
        widget = position_map.range_to_u16(anchor)
        assert (widget.start, widget.end) == (oracle[view.start], oracle[view.end])
        assert position_map.range_to_cp(widget) == anchor


# --- 6: split clusters are stored exactly and flagged ----------------------------------------------


def test_split_cluster_flags_of_every_stored_quotation_follow_the_segmenter_and_the_plan(
    views: tuple[queries.QuotationView, ...], large_project: Any, lc: ModuleType
) -> None:
    corpus = lc.main_corpus()
    boundaries = GraphemeBoundaries(corpus.text, large_project.main.revision_id)
    by_id = {v.quotation_id: v for v in views}
    split = 0
    for planned in corpus.quotations:
        stored = by_id[large_project.main.quotation_ids[planned.index]]
        anchor = CpRange(stored.revision_id, stored.revision_text_sha256, stored.start, stored.end)
        check = boundaries.check_split(anchor)
        assert (check.start is not None, check.end is not None) == (planned.split_start, planned.split_end), planned
        split += check.is_split
    assert split >= 250


# --- 7: nested, overlapping and shared-boundary quotations -----------------------------------------


def _groups(plan: tuple[Any, ...], pattern: tuple[str, ...]) -> list[tuple[Any, ...]]:
    return [
        tuple(plan[i : i + len(pattern)])
        for i in range(len(plan) - len(pattern) + 1)
        if tuple(q.kind for q in plan[i : i + len(pattern)]) == pattern
    ]


def test_nested_identical_overlapping_and_shared_boundary_quotations_keep_their_ranges_and_codings(
    views: tuple[queries.QuotationView, ...], large_project: Any, lc: ModuleType
) -> None:
    plan = lc.main_corpus().quotations
    by_id = {v.quotation_id: v for v in views}
    ids = large_project.main.quotation_ids

    def stored(q: Any) -> queries.QuotationView:
        return by_id[ids[q.index]]

    nested = _groups(plan, ("nested_outer", "nested_middle", "nested_inner", "identical"))
    assert len(nested) >= 250
    for outer, middle, inner, twin in nested:
        o, m, i, t = (stored(q) for q in (outer, middle, inner, twin))
        assert o.start < m.start < i.start and i.end < m.end < o.end  # strictly nested three deep
        assert (t.start, t.end) == (i.start, i.end) and t.quotation_id != i.quotation_id  # identical, distinct ids
        for planned, view in ((outer, o), (middle, m), (inner, i), (twin, t)):
            assert tuple(sorted(planned.codes)) == tuple(c.code_name for c in view.codings)

    shared = _groups(plan, ("shared_start_short", "shared_start_long", "shared_end_long", "shared_end_short"))
    assert len(shared) >= 150
    for a, b, c, d in shared:
        sa, sb, sc, sd = (stored(q) for q in (a, b, c, d))
        assert sa.start == sb.start and sa.end < sb.end  # shared start (short, then long)
        assert sc.end == sd.end and sc.start < sd.start  # shared end (long, then short)
        assert len({sa.quotation_id, sb.quotation_id, sc.quotation_id, sd.quotation_id}) == 4

    chains = _groups(plan, ("overlap_a", "overlap_b", "overlap_c"))
    assert len(chains) >= 300
    for a, b, c in chains:
        sa, sb, sc = (stored(q) for q in (a, b, c))
        assert sa.start < sb.start < sa.end < sb.end and sb.start < sc.start < sb.end < sc.end

    pairs = _groups(plan, ("adjacent_first", "adjacent_second"))
    assert len(pairs) >= 80
    assert all(stored(a).end == stored(b).start for a, b in pairs)  # adjacent, not overlapping


# --- codings and the three-level hierarchy ---------------------------------------------------------


def test_every_planned_coding_is_stored_and_the_codebook_has_three_levels(
    session: ProjectSession, views: tuple[queries.QuotationView, ...], large_project: Any, lc: ModuleType
) -> None:
    plan = lc.main_corpus().quotations
    by_id = {v.quotation_id: v for v in views}
    for planned in plan:
        view = by_id[large_project.main.quotation_ids[planned.index]]
        assert tuple(c.code_name for c in view.codings) == tuple(sorted(planned.codes))
        assert all(c.code_id == large_project.code_ids[c.code_name] for c in view.codings)
    nodes = queries.code_hierarchy(session)
    assert len(nodes) == 26 and Counter(n.depth for n in nodes) == {0: 2, 1: 6, 2: 18}
    names = {n.code_id: n.name for n in nodes}
    for node in nodes:
        if node.depth > 0:
            parent = next(p for p in nodes if p.code_id == node.parent_id)
            assert parent.depth == node.depth - 1
    assert {names[n.code_id] for n in nodes if n.depth == 0} == set(lc.code_roots())
    total = sum(len(v.codings) for v in views)
    paragraph = queries.quotations_by_document(session, large_project.paragraph.document_id)
    small = queries.quotations_by_document(session, large_project.small.document_id)
    assert (
        total + sum(len(v.codings) for v in paragraph) + sum(len(v.codings) for v in small)
        == large_project.coding_count
    )


def test_coded_quotations_of_a_leaf_code_span_all_three_documents(
    session: ProjectSession, large_project: Any, lc: ModuleType
) -> None:
    expected = set()
    for facts, corpus_plan in (
        (large_project.main, lc.main_corpus().quotations),
        (large_project.paragraph, lc.paragraph_corpus().quotations),
    ):
        expected |= {facts.quotation_ids[q.index] for q in corpus_plan if "Jornada" in q.codes}
    small_plan = lc.small_quotations()
    expected |= {
        large_project.small.quotation_ids[i] for i, (_s, _e, codes) in enumerate(small_plan) if "Jornada" in codes
    }
    found = queries.coded_quotations(session, large_project.code_ids["Jornada"])
    assert {v.quotation_id for v in found} == expected and len(found) > 100
    documents = [v.document_id for v in found]
    assert documents == sorted(
        documents, key=[d.document_id for d in queries.list_documents(session)].index
    )  # listing order


# --- 13, 15: reopening, byte-identical exports, integrity, nothing left behind ---------------------


def _exports(session: ProjectSession, folder: Path) -> dict[str, bytes]:
    folder.mkdir()
    result = {}
    for export_format in ExportFormat:
        target = folder / f"citas.{export_format.value}"
        outcome = export_coded_quotations(session, target, export_format)
        assert isinstance(outcome, ExportSummary) and outcome.quotations > 4_000
        result[f"citas.{export_format.value}"] = target.read_bytes()
    book = folder / "codigos.csv"
    export_codebook(session, book, ExportFormat.CSV)
    result["codigos.csv"] = book.read_bytes()
    return result


def test_reopening_gives_byte_identical_exports_and_a_sound_project(
    project_copy: Path, large_project: Any, tmp_path: Path
) -> None:
    first = open_session(project_copy)
    try:
        before = _exports(first, tmp_path / "antes")
        before_views = queries.quotations_by_document(first, large_project.main.document_id)
        store, _author = session_store(first)
        report = check_full(store)
        assert report.is_clean and report.complete, report.violations
    finally:
        first.close()
    second = open_session(project_copy)
    try:
        after = _exports(second, tmp_path / "despues")
        assert queries.quotations_by_document(second, large_project.main.document_id) == before_views
    finally:
        second.close()
    assert before == after
    rows = list(csv.reader(io.StringIO(before["citas.csv"].decode("utf-8"), newline="")))
    assert len(rows) - 1 == large_project.coding_count  # one row per coding, plus the header
    assert before["citas.csv"].count(b"\r\n") >= len(rows)
    assert not before["citas.csv"].startswith(b"\xef\xbb\xbf")  # UTF-8 without BOM


def test_closing_leaves_no_journal_marker_or_partial_file(project_copy: Path, large_project: Any) -> None:
    session = open_session(project_copy)
    queries.quotations_by_document(session, large_project.main.document_id)
    session.close()
    names = sorted(p.name for p in project_copy.parent.iterdir())
    assert project_copy.name in names
    leftovers = [n for n in names if n.endswith(("-journal", "-wal", "-shm", ".partial", ".recovery-pending"))]
    assert leftovers == [], leftovers
    with acquire_project_lock(project_copy, retry_seconds=0):  # the lock is released (a lock file may remain, unheld)
        pass
    assert not any(p.name.startswith(".aqda-") for p in project_copy.parent.rglob("*"))


# --- Fixture equivalence (Stage 6a corrective increment; approved test-only exemption) -------------


def _without_identity(record: Any, **replacements: Any) -> Any:
    """The record with its generated ids and timestamps replaced by constants (the only legitimate differences)."""
    return replace(record, **replacements)


def test_batched_records_equal_records_created_through_the_application_commands(
    project_copy: Path, large_project: Any, lc: ModuleType, lp: ModuleType
) -> None:
    """The fixture writes ~5,400 quotations with ``repo.insert_quotation`` / ``repo.insert_coding`` in batches. The same
    planned range is stored once through ``commands.create_quotation`` + ``commands.apply_code`` and once through the
    fixture's own batch function: every stored field must be equal except the generated ids and timestamps."""
    corpus = lc.main_corpus()
    facts = large_project.main
    planned = next(q for q in corpus.quotations if q.kind == "plain" and len(q.codes) == 1 and q.end - q.start <= 30)
    code_id = large_project.code_ids[planned.codes[0]]
    session = open_session(project_copy)
    try:
        store, author = session_store(session)
        made = commands.create_quotation(session, facts.document_id, planned.start, planned.end)
        commands.apply_code(session, made.quotation_id, code_id)
        batched, coding_count = lp.insert_planned_batch(
            store,
            author,
            facts.document_id,
            facts.revision_id,
            facts.text_sha256,
            corpus.text,
            [planned],
            large_project.code_ids,
        )
        assert coding_count == 1
        with store.read() as read:
            by_command = repo.get_quotation(read, made.quotation_id)
            by_batch = repo.get_quotation(read, batched[planned.index])
            assert by_command is not None and by_batch is not None and by_command.id != by_batch.id
            codings_command = repo.list_codings(read, by_command.id)
            codings_batch = repo.list_codings(read, by_batch.id)
            code = repo.get_code(read, code_id)
            revision = repo.get_current_revision(read, facts.document_id)
        constant_id, constant_time = by_command.id, by_command.created_at
        assert _without_identity(by_batch, id=constant_id, created_at=constant_time, modified_at=constant_time) == (
            _without_identity(by_command, id=constant_id, created_at=constant_time, modified_at=constant_time)
        )  # document, revision, hash, range, snapshot, comment, authors: all equal
        for record in (by_command, by_batch):
            assert record.created_at == record.modified_at  # both are first writes ...
            assert parse_timestamp(record.created_at) == record.created_at  # ... with a well-formed stored timestamp
            assert (record.created_by, record.modified_by) == (author, author) and record.comment == ""
            assert record.document_id == facts.document_id
            assert record.anchor == CpRange(
                facts.revision_id, facts.text_sha256, CodePoint(planned.start), CodePoint(planned.end)
            )  # revision id, digest and code-point range
            assert record.text_snapshot == corpus.text[planned.start : planned.end]  # independent of the repository
        assert revision is not None and revision.text_sha256 == hashlib.sha256(corpus.text.encode()).hexdigest()
        assert by_batch.anchor.text_sha256 == revision.text_sha256 == corpus.sha256
        assert code is not None and code.is_codable  # the coded code is codable (the repository refuses otherwise)
        assert len(codings_command) == len(codings_batch) == 1
        a, b = codings_command[0], codings_batch[0]
        assert _without_identity(b, id=a.id, quotation_id=a.quotation_id, created_at=a.created_at) == a
        assert (a.code_id, b.code_id, a.created_by, b.created_by) == (code_id, code_id, author, author)
        assert (a.quotation_id, b.quotation_id) == (by_command.id, by_batch.id)  # each coding joins its own quotation
        report = check_full(store)
        assert report.is_clean and report.complete, report.violations  # the normal integrity checker agrees
    finally:
        session.close()


def test_the_fixture_batch_keeps_the_repository_checks_and_is_atomic(
    project_copy: Path, large_project: Any, lc: ModuleType, lp: ModuleType
) -> None:
    """The batch function skips only the grapheme report: a wrong digest, snapshot, range or non-existent code is still
    refused, and a refused batch leaves nothing behind."""
    corpus = lc.main_corpus()
    facts = large_project.main
    good = next(q for q in corpus.quotations if q.kind == "plain" and len(q.codes) == 1)
    session = open_session(project_copy)
    try:
        store, author = session_store(session)
        before = len(queries.quotations_by_document(session, facts.document_id))

        def attempt(
            plan: list[Any],
            *,
            text: str = corpus.text,
            digest: str = facts.text_sha256,
            codes: dict[str, CodeId] = large_project.code_ids,
        ) -> ErrorCode:
            with pytest.raises(ValidationError) as refused:
                lp.insert_planned_batch(store, author, facts.document_id, facts.revision_id, digest, text, plan, codes)
            code: ErrorCode = refused.value.code
            return code

        unknown = {**large_project.code_ids, good.codes[0]: CodeId(new_id())}  # a well-formed id of no stored code
        # the quotation is inserted first, then its coding is refused: the whole batch must be rolled back
        assert attempt([good], codes=unknown) == ErrorCode.REFERENCE_NOT_FOUND
        assert (
            attempt([good], text=corpus.text[1:] + "x") == ErrorCode.SNAPSHOT_MISMATCH
        )  # shifted text: wrong snapshot
        assert attempt([good], digest="0" * 64) == ErrorCode.REVISION_MISMATCH  # a digest other than the revision's
        assert len(queries.quotations_by_document(session, facts.document_id)) == before  # atomic: nothing was written
        report = check_full(store)
        assert report.is_clean and report.complete, report.violations
    finally:
        session.close()
