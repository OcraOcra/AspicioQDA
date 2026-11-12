"""A9.3b: the quotation context query on the large synthetic documents (application layer, no Qt).

Planned quotations of the ~1.9 M code point multi-paragraph document and the ~1.0 M code point single-paragraph
document are queried first against their current revision and then, after a newer revision is added to a private copy,
as historical-revision quotations. Expectations come from the corpus generator (its quotation plan and independent
split flags) and from the full ``GraphemeBoundaries`` segmentation of the whole text, never from the code under test.
Timings are measured by ``tools/retrieval_benchmark.py --context``, not asserted here. Group: ``large``.
"""

import hashlib
from bisect import bisect_left, bisect_right
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from aspicioqda.app.context import QuotationContext, quotation_context
from aspicioqda.app.queries import current_revision_text
from aspicioqda.app.session import ProjectSession, SessionOpened, session_store
from aspicioqda.domain.ids import DocumentId, RevisionId, new_id
from aspicioqda.domain.offsets import CodePoint, CpRange
from aspicioqda.text.context import CONTEXT_WIDTH, SideStatus, SplitStatus
from aspicioqda.text.graphemes import GraphemeBoundaries

pytestmark = pytest.mark.large

SAMPLE = 40


@pytest.fixture(scope="module", params=["main", "paragraph"])
def kind(request: pytest.FixtureRequest) -> str:
    return str(request.param)


@pytest.fixture(scope="module")
def session(lp: ModuleType, large_project: Any, tmp_path_factory: pytest.TempPathFactory) -> Iterator[ProjectSession]:
    copied: Path = lp.copy_closed_project(large_project.path, tmp_path_factory.mktemp("contexto") / "copia")
    opened = ProjectSession.open(copied)
    assert isinstance(opened, SessionOpened), opened
    yield opened.session
    opened.session.close()


@pytest.fixture(scope="module")
def world(kind: str, lc: ModuleType, large_project: Any) -> tuple[Any, Any, GraphemeBoundaries]:
    corpus = lc.main_corpus() if kind == "main" else lc.paragraph_corpus()
    facts = large_project.main if kind == "main" else large_project.paragraph
    return corpus, facts, GraphemeBoundaries(corpus.text, facts.revision_id)


def sample(corpus: Any) -> list[Any]:
    return list(corpus.quotations[:: max(1, len(corpus.quotations) // SAMPLE)])


def anchor_for(facts: Any, planned: Any) -> CpRange:
    return CpRange(facts.revision_id, facts.text_sha256, CodePoint(planned.start), CodePoint(planned.end))


def check(result: QuotationContext, corpus: Any, facts: Any, planned: Any, bounds: tuple[int, ...]) -> None:
    text = corpus.text
    start, end = planned.start, planned.end
    assert result.text == text[start:end] and result.anchor.start == start and result.anchor.end == end
    assert (result.document_id, result.revision_id, result.revision_seq) == (facts.document_id, facts.revision_id, 1)
    assert result.width == CONTEXT_WIDTH
    low, high = max(0, start - CONTEXT_WIDTH), min(len(text), end + CONTEXT_WIDTH)
    left, right = bounds[bisect_right(bounds, low) - 1], bounds[bisect_left(bounds, high)]
    assert result.before.status is SideStatus.AVAILABLE and result.after.status is SideStatus.AVAILABLE
    assert (result.before.edge, result.before.text) == (left, text[left:start])
    assert (result.after.edge, result.after.text) == (right, text[end:right])
    for status, expected in ((result.start_split, planned.split_start), (result.end_split, planned.split_end)):
        assert status is not SplitStatus.UNDETERMINED  # spaces are safe: both ends are determined in these texts
        assert (status is SplitStatus.SPLIT) == expected  # the generator's independent flag


def test_current_revision_quotations_equal_the_independent_oracles(
    session: ProjectSession, world: tuple[Any, Any, GraphemeBoundaries]
) -> None:
    corpus, facts, graphemes = world
    chosen = sample(corpus)
    assert len(chosen) >= SAMPLE
    for planned in chosen:
        result = quotation_context(session, facts.quotation_ids[planned.index], anchor_for(facts, planned))
        assert result.is_current_revision
        check(result, corpus, facts, planned, graphemes.boundaries)


def add_newer_revision(session: ProjectSession, document_id: DocumentId, text: str) -> RevisionId:
    store, _author = session_store(session)
    previous = current_revision_text(session, document_id)
    revision_id = RevisionId(new_id())
    raw = text.encode()
    with store.transaction() as tx:
        tx.execute(
            "INSERT INTO source_revision SELECT ?, document_id, ?, ?, ?, original_filename, source_format,"
            " extractor_version, encoding, had_bom, eol_style, ?, ?, ?, nfc_stable, created_at"
            " FROM source_revision WHERE id = ?",
            (
                revision_id,
                previous.seq + 1,
                raw,
                hashlib.sha256(raw).hexdigest(),
                text,
                hashlib.sha256(raw).hexdigest(),
                len(text),
                previous.revision_id,
            ),
        )
    return revision_id


def test_historical_revision_quotations_keep_their_own_revision_when_a_newer_one_exists(
    session: ProjectSession, world: tuple[Any, Any, GraphemeBoundaries]
) -> None:
    corpus, facts, graphemes = world
    newer = add_newer_revision(session, facts.document_id, corpus.text[:-1000] + "\n" + "distinto " * 100)
    assert current_revision_text(session, facts.document_id).revision_id == newer
    for planned in sample(corpus):
        result = quotation_context(session, facts.quotation_ids[planned.index], anchor_for(facts, planned))
        assert not result.is_current_revision and result.revision_id == facts.revision_id != newer
        check(result, corpus, facts, planned, graphemes.boundaries)
