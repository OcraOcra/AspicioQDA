"""Stage 6a: the synthetic large corpus generator (tools/large_corpus.py) is deterministic, pinned, within the product
limits, rich in the required Unicode categories, and its independent expectations agree with the application's text
layer. Synthetic data only. These tests do not build a project and run in the ordinary gate.
"""

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

from aspicioqda.domain.ids import RevisionId
from aspicioqda.text.graphemes import GraphemeBoundaries

REPO = Path(__file__).resolve().parents[2]
HARNESS = REPO / "docs" / "research-baseline" / "harness"
ASTRAL = re.compile("[\U00010000-\U0010ffff]")


def test_the_corpora_match_their_pinned_values_in_a_fresh_process() -> None:
    """Determinism across processes (hash randomization, import order): a new interpreter reproduces the pins."""
    result = subprocess.run(
        [sys.executable, "-I", str(REPO / "tools" / "large_corpus.py"), "--verify"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0 and "pinned values match" in result.stdout, result.stderr


def test_rebuilding_in_process_gives_identical_text_and_plan(lc: ModuleType) -> None:
    again = lc._build_main()
    first = lc.main_corpus()
    assert again.text == first.text and again.quotations == first.quotations and again.plan_sha256 == first.plan_sha256
    assert lc._build_paragraph().sha256 == lc.paragraph_corpus().sha256


def test_main_corpus_properties_and_limits(lc: ModuleType) -> None:
    corpus = lc.main_corpus()
    text = corpus.text
    assert 1_850_000 <= corpus.cp_length <= 1_950_000 and corpus.cp_length == len(text)
    assert corpus.cp_length < lc.LIMIT_CODE_POINTS and corpus.utf8_length < lc.LIMIT_BYTES
    assert corpus.utf16_length == len(text.encode("utf-16-le")) // 2  # independent of the generator's own log
    assert corpus.utf8_length == len(text.encode("utf-8"))
    assert corpus.sha256 == hashlib.sha256(text.encode("utf-8")).hexdigest()
    assert "\x00" not in text and "\r" not in text and not text.startswith("\ufeff")
    assert corpus.newline_count == text.count("\n") > 10_000
    assert list(corpus.astral_positions) == [m.start() for m in ASTRAL.finditer(text)]
    assert len(corpus.astral_positions) >= 5_000


def test_main_corpus_contains_every_required_unicode_category(lc: ModuleType) -> None:
    text = lc.main_corpus().text
    assert re.search("[\u00e1\u00e9\u00ed\u00f3\u00fa\u00f1]", text)  # precomposed accents
    assert re.search("[aeiou\u00f1]\u0301|n\u0303|[aeiou]\u0308", text)  # decomposed accents
    assert text.count("\u0323") >= 100  # stacked combining marks (dot below + another mark)
    assert ASTRAL.search(text)  # astral emoji
    assert text.count("\u200d") >= 100  # ZWJ sequences
    assert len(re.findall("[\U0001f1e6-\U0001f1ff]{2}", text)) >= 100  # flags
    assert len(re.findall("[\U0001f3fb-\U0001f3ff]", text)) >= 100  # skin tones
    for char in ("\t", "\u00a0", "\u2028", "\u2029"):
        assert char in text, hex(ord(char))
    counts = dict(lc.main_corpus().event_counts)
    assert {"astral", "zwj", "flag", "skin", "stacked", "nfd", "tab", "nbsp", "ls", "ps"} <= counts.keys()


def test_baseline_fixtures_are_embedded_verbatim_with_shifted_documented_ranges(lc: ModuleType) -> None:
    corpus = lc.main_corpus()
    meta = json.loads((HARNESS / "quotations.json").read_text(encoding="utf-8"))
    records = {q["id"]: q for q in meta["quotations"]}
    assert len(corpus.placements) == 6
    assert [p.offset for p in corpus.placements] == sorted(p.offset for p in corpus.placements)
    assert corpus.placements[0].offset < 1_000 and corpus.placements[-1].offset > corpus.cp_length - 1_000
    assert any(abs(p.offset - corpus.cp_length // 2) < 5_000 for p in corpus.placements)  # start, middle and end
    for placement in corpus.placements:
        documented = meta["fixtures"][placement.fixture]
        embedded = corpus.text[placement.offset : placement.offset + placement.cp_length]
        assert hashlib.sha256(embedded.encode("utf-8")).hexdigest() == documented["canonical_sha256"]
    expectations = lc.baseline_expectations(corpus)
    assert len(expectations) == 15
    for record_id, start, end, split in expectations:
        record = records[record_id]
        assert corpus.text[start:end] == record["text"] and split == record["split_cluster"]
    planned = {q.index: q for q in corpus.quotations if q.kind.startswith("baseline:")}
    assert sorted((q.start, q.end) for q in planned.values()) == sorted((s, e) for _i, s, e, _f in expectations)


def test_the_quotation_plan_is_complete_and_covers_every_required_shape(lc: ModuleType) -> None:
    corpus = lc.main_corpus()
    plan = corpus.quotations
    assert len(plan) == 5_000 and [q.index for q in plan] == list(range(5_000))
    assert all(0 <= q.start < q.end <= corpus.cp_length for q in plan)
    kinds = {q.kind for q in plan}
    assert {
        "plain",
        "overlap_a",
        "overlap_b",
        "overlap_c",
        "nested_outer",
        "nested_middle",
        "nested_inner",
        "identical",
        "shared_start_short",
        "shared_start_long",
        "shared_end_long",
        "shared_end_short",
        "adjacent_first",
        "adjacent_second",
        "astral_start",
        "astral_end",
        "split_start",
        "split_end",
    } <= kinds
    ranges = [(q.start, q.end) for q in plan]
    assert len(set(ranges)) < len(ranges)  # identical ranges exist
    starts = sorted(q.start for q in plan)
    assert starts[0] < 1_000 and starts[-1] > corpus.cp_length - 1_000  # beginning and end are covered
    assert sum(1 for s in starts if abs(s - corpus.cp_length // 2) < 50_000) >= 100  # and the middle
    assert sum(q.split_start or q.split_end for q in plan) >= 200
    codes = set(lc.code_leaves()) | set(lc.code_middles()) | set(lc.code_roots())
    assert all(set(q.codes) <= codes for q in plan) and sum(bool(q.codes) for q in plan) > 4_000
    assert len(lc.code_leaves()) == 18 and len(lc.code_middles()) == 6 and len(lc.code_roots()) == 2


def test_the_plan_agrees_with_the_applications_grapheme_segmenter(lc: ModuleType) -> None:
    """The generator's cluster log is an independent expectation: the pinned segmenter must agree on every boundary."""
    corpus = lc.main_corpus()
    boundaries = GraphemeBoundaries(corpus.text, RevisionId("00000000-0000-4000-8000-000000000000"))
    mismatches = []
    for q in corpus.quotations:
        is_start = not boundaries.is_boundary(q.start)
        is_end = not boundaries.is_boundary(q.end)
        if (is_start, is_end) != (q.split_start, q.split_end):
            mismatches.append((q.index, q.kind, (is_start, is_end), (q.split_start, q.split_end)))
    assert mismatches == []


def test_the_utf16_oracle_is_the_encoder(lc: ModuleType) -> None:
    corpus = lc.main_corpus()
    positions = [0, 1, corpus.cp_length // 2, corpus.cp_length - 1, corpus.cp_length, *corpus.astral_positions[::97]]
    oracle = lc.utf16_positions(corpus.text, positions)
    for position in positions[:60] + positions[-40:]:
        assert oracle[position] == len(corpus.text[:position].encode("utf-16-le")) // 2
    assert oracle[corpus.cp_length] == corpus.utf16_length


def test_the_single_paragraph_corpus(lc: ModuleType) -> None:
    corpus = lc.paragraph_corpus()
    assert 950_000 <= corpus.cp_length <= 1_100_000 < lc.LIMIT_CODE_POINTS
    assert corpus.newline_count == 0
    assert not any(ch in corpus.text for ch in ("\n", "\r", "\u2028", "\u2029", "\x00"))
    assert corpus.utf16_length == len(corpus.text.encode("utf-16-le")) // 2
    assert len(corpus.quotations) == 400 and not corpus.placements
    boundaries = GraphemeBoundaries(corpus.text, RevisionId("00000000-0000-4000-8000-000000000000"))
    for q in corpus.quotations:
        assert (not boundaries.is_boundary(q.start), not boundaries.is_boundary(q.end)) == (q.split_start, q.split_end)


def test_the_short_second_document(lc: ModuleType) -> None:
    quotations = lc.small_quotations()
    assert len(quotations) == 4
    for start, end, codes in quotations:
        assert 0 <= start < end <= len(lc.SMALL_DOCUMENT) and len(codes) <= 2
    assert "\U0001f600" in lc.SMALL_DOCUMENT and "\u00a0" in lc.SMALL_DOCUMENT


@pytest.mark.parametrize("name", ["main", "paragraph"])
def test_pinned_values_are_complete(lc: ModuleType, name: str) -> None:
    pinned = lc.PINNED[name]
    assert set(pinned) == {"sha256", "cp_length", "utf16_length", "plan_sha256"}
    assert re.fullmatch("[0-9a-f]{64}", pinned["sha256"]) and re.fullmatch("[0-9a-f]{64}", pinned["plan_sha256"])
