"""Large-corpus search benchmarks and oracle verification (Stage A10.2, marker ``large``).

Synthetic data only. Measures cold-scan vs warm-cache latency and verifies exact results on:

1. The Stage 6a large project (``build_large_project()``, ~2.9 M code points across 3 documents), checking Spanish
   accent-insensitive queries (``educacion``, ``comunicacion``, ``cafe``, ``linguistica``, ``trabajo``) against
   canonical text and an independent read-only SQLite + Python reference oracle, plus high-frequency truncated
   pagination (``limit=500``, ``total_hits > 10_000``).
2. A 450-document synthetic corpus crossing ``QUERY_CHUNK = 400`` with ``RetrievalFilter`` scope filtering, verifying
   chunked batching, cold vs warm cache latency, and exact oracle parity.
"""

import sqlite3
import time
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from tests.app.test_app_search import oracle_search

from aspicioqda.app.attributes import create_attribute, set_document_attributes
from aspicioqda.app.groups import create_document_group, set_group_members
from aspicioqda.app.search import search_documents
from aspicioqda.app.session import ProjectSession, SessionOpened, session_search_cache, session_store
from aspicioqda.domain.attribute_values import AttributeType
from aspicioqda.domain.digests import sha256_bytes, sha256_text
from aspicioqda.domain.document_filter import AttributeCondition, DocumentFilter
from aspicioqda.domain.ids import AttributeId, DocumentGroupId, DocumentId, RevisionId, new_id
from aspicioqda.domain.records import Document, SourceRevision, utc_now
from aspicioqda.domain.retrieval_filter import EMPTY_RETRIEVAL_FILTER, RetrievalFilter
from aspicioqda.domain.search import DEFAULT_SEARCH_LIMIT, SearchQuery
from aspicioqda.storage import repo
from aspicioqda.storage.transaction import ReadTransaction

pytestmark = pytest.mark.large

SPANISH_TERMS = ("educacion", "comunicacion", "cafe", "linguistica", "trabajo")


# --- independent read-only oracle for the large 3-document project --------------------------------------------------


def _fold_char_oracle(ch: str) -> str:
    if ord(ch) < 128:
        return ch.lower()
    return "".join(c for c in unicodedata.normalize("NFD", ch.casefold()) if unicodedata.category(c) != "Mn")


@dataclass(frozen=True, slots=True)
class _OracleDoc:
    document_id: str
    document_name: str
    revision_id: str
    seq: int
    canonical: str
    folded: str
    starts: list[int]
    ends: list[int]


def _load_large_oracle_docs(path: Path) -> tuple[_OracleDoc, ...]:
    """Read current revisions directly via read-only sqlite3 and build an independent folded mapping."""
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        rows = conn.execute(
            "SELECT d.id, d.name, r.id, r.seq, r.text FROM document d"
            " JOIN current_revision r ON r.document_id = d.id"
            " ORDER BY d.created_at, d.id"
        ).fetchall()
    finally:
        conn.close()

    docs: list[_OracleDoc] = []
    for doc_id, doc_name, rev_id, seq, text in rows:
        folded_parts: list[str] = []
        starts: list[int] = []
        ends: list[int] = []
        for i, ch in enumerate(text):
            f = _fold_char_oracle(ch)
            if not f:
                if unicodedata.category(ch) == "Mn" and ends and ends[-1] == i:
                    ends[-1] = i + 1
                continue
            folded_parts.append(f)
            for _ in f:
                starts.append(i)
                ends.append(i + 1)
        docs.append(_OracleDoc(doc_id, doc_name, rev_id, seq, text, "".join(folded_parts), starts, ends))
    return tuple(docs)


def _oracle_find_non_overlapping(doc: _OracleDoc, term: str) -> list[tuple[int, int]]:
    needle = "".join(_fold_char_oracle(c) for c in term)
    nlen = len(needle)
    flen = len(doc.folded)
    pos = 0
    hits: list[tuple[int, int]] = []
    while True:
        idx = doc.folded.find(needle, pos)
        if idx == -1:
            break
        end_idx = idx + nlen
        if (idx > 0 and doc.starts[idx] == doc.starts[idx - 1]) or (
            end_idx < flen and doc.starts[end_idx] == doc.starts[end_idx - 1]
        ):
            pos = idx + 1
            continue
        hits.append((doc.starts[idx], doc.ends[end_idx - 1]))
        pos = end_idx
    return hits


@pytest.fixture(scope="module")
def large_oracle_docs(large_project: Any) -> tuple[_OracleDoc, ...]:
    return _load_large_oracle_docs(large_project.path)


# --- 450-document synthetic corpus fixture (crossing QUERY_CHUNK = 400) ---------------------------------------------


@dataclass(frozen=True, slots=True)
class Corpus450:
    path: Path
    doc_ids: tuple[DocumentId, ...]
    group_urbano: DocumentGroupId
    group_rural: DocumentGroupId
    attr_sector: AttributeId


@pytest.fixture(scope="module")
def corpus_450(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Corpus450]:
    folder = tmp_path_factory.mktemp("corpus_450")
    path = folder / "corpus450.aspicio"
    created = ProjectSession.create(path, project_name="Corpus 450 sint\u00e9tico", author_name="Autora")
    assert isinstance(created, SessionOpened)
    sess = created.session
    try:
        store, author = session_store(sess)
        now = utc_now()
        doc_ids: list[DocumentId] = []
        with store.transaction() as tx:
            for i in range(450):
                doc_id = DocumentId(new_id())
                rev_id = RevisionId(new_id())
                accent_part = "educaci\u00f3n" if i % 2 == 0 else "educacio\u0301n"
                extra = " caf\u00e9 comunitario y ling\u00fc\u00edstica" if i % 3 == 0 else " comunicaci\u00f3n vecinal"
                body = (
                    f"Entrevista sint\u00e9tica {i:03d}: {accent_part} y trabajo local.{extra}\n"
                    f"Segundo p\u00e1rrafo de la entrevista {i:03d} sobre barrio, escuela y familia.\n"
                )
                raw = body.encode("utf-8")
                doc = Document(doc_id, f"Entrevista {i:03d}", "", now, author, now, author)
                rev = SourceRevision(
                    id=rev_id,
                    document_id=doc_id,
                    seq=1,
                    original_bytes=raw,
                    original_sha256=sha256_bytes(raw),
                    original_filename=f"doc_{i:03d}.txt",
                    source_format="txt",
                    extractor_version=None,
                    encoding="utf-8",
                    had_bom=False,
                    eol_style="LF",
                    text=body,
                    text_sha256=sha256_text(body),
                    cp_length=len(body),
                    nfc_stable=(i % 2 == 0),
                    created_at=now,
                )
                repo.insert_document(tx, doc, rev)
                doc_ids.append(doc_id)

        g_urbano = create_document_group(sess, "Urbano")
        g_rural = create_document_group(sess, "Rural")
        set_group_members(sess, g_urbano, expected_members=(), members=doc_ids[:260])
        set_group_members(sess, g_rural, expected_members=(), members=doc_ids[220:])

        a_sector = create_attribute(sess, "Sector", AttributeType.TEXT)
        for i, doc_id in enumerate(doc_ids):
            if i % 5 == 0:
                continue  # leave "Sin valor" for 90 documents
            val = "Educaci\u00f3n" if i % 2 == 0 else "Salud"
            set_document_attributes(sess, doc_id, expected_values={}, changes={a_sector: val})
    finally:
        sess.close()

    yield Corpus450(path, tuple(doc_ids), g_urbano, g_rural, a_sector)


# --- tests ----------------------------------------------------------------------------------------------------------


def test_large_project_cold_vs_warm_spanish_terms_and_oracle(
    project_copy: Path, large_oracle_docs: tuple[_OracleDoc, ...]
) -> None:
    opened = ProjectSession.open(project_copy)
    assert isinstance(opened, SessionOpened)
    sess = opened.session
    try:
        canonical_by_id = {d.document_id: d.canonical for d in large_oracle_docs}
        total_cp = sum(len(d.canonical) for d in large_oracle_docs)
        assert total_cp > 2_900_000 and len(large_oracle_docs) == 3

        # Cold scan on first term ("educacion")
        q_first = SearchQuery(SPANISH_TERMS[0], ignore_case=True, ignore_diacritics=True)
        t0 = time.perf_counter()
        cold_res = search_documents(sess, q_first, limit=DEFAULT_SEARCH_LIMIT, offset=0)
        cold_ms = (time.perf_counter() - t0) * 1000.0

        # Warm repeat on same term
        t1 = time.perf_counter()
        warm_res = search_documents(sess, q_first, limit=DEFAULT_SEARCH_LIMIT, offset=0)
        warm_ms = (time.perf_counter() - t1) * 1000.0
        assert warm_res == cold_res
        assert len(session_search_cache(sess)) == 3

        print(
            f"\n[A10.2 BENCH 2.9M-CP 3-docs] query='educacion' cold={cold_ms:.1f}ms warm={warm_ms:.1f}ms"
            f" total_hits={cold_res.total_hits} cache_cp={session_search_cache(sess).total_cp}"
        )

        # Verify all 5 Spanish terms against canonical text and independent oracle
        for term in SPANISH_TERMS:
            q = SearchQuery(term, ignore_case=True, ignore_diacritics=True)
            t_start = time.perf_counter()
            res = search_documents(sess, q, limit=DEFAULT_SEARCH_LIMIT, offset=0)
            elapsed_ms = (time.perf_counter() - t_start) * 1000.0

            expected_counts: list[tuple[str, str, int]] = []
            expected_all: list[tuple[str, int, int]] = []
            for odoc in large_oracle_docs:
                doc_hits = _oracle_find_non_overlapping(odoc, term)
                if doc_hits:
                    expected_counts.append((odoc.document_id, odoc.document_name, len(doc_hits)))
                    for s, e in doc_hits:
                        expected_all.append((odoc.document_id, s, e))

            assert res.total_hits == len(expected_all) and res.total_hits > 0, term
            assert res.documents_searched == 3 and res.documents_total == 3
            assert res.documents_with_hits == len(expected_counts)
            assert [(dc.document_id, dc.document_name, dc.hit_count) for dc in res.document_counts] == expected_counts
            assert res.returned_hits == min(DEFAULT_SEARCH_LIMIT, res.total_hits)
            assert res.truncated == (res.returned_hits < res.total_hits)

            for hit, (exp_doc_id, exp_s, exp_e) in zip(res.hits, expected_all[: res.returned_hits], strict=True):
                assert hit.document_id == exp_doc_id
                assert int(hit.anchor.start) == exp_s
                assert int(hit.anchor.end) == exp_e
                assert canonical_by_id[hit.document_id][exp_s:exp_e] == hit.matched_text

            print(
                f"[A10.2 BENCH 2.9M-CP term] query={term!r} warm={elapsed_ms:.1f}ms"
                f" total_hits={res.total_hits} returned={res.returned_hits} truncated={res.truncated}"
            )
    finally:
        sess.close()


def test_large_project_high_frequency_truncated_pagination(
    project_copy: Path, large_oracle_docs: tuple[_OracleDoc, ...]
) -> None:
    opened = ProjectSession.open(project_copy)
    assert isinstance(opened, SessionOpened)
    sess = opened.session
    try:
        # "en" is high-frequency across the 2.9M CP Spanish corpus (> 10,000 hits)
        q_freq = SearchQuery("en", ignore_case=True, ignore_diacritics=True)
        # Prime cache first, then measure truncated pagination
        t0 = time.perf_counter()
        page0 = search_documents(sess, q_freq, limit=DEFAULT_SEARCH_LIMIT, offset=0)
        cold_ms = (time.perf_counter() - t0) * 1000.0

        t1 = time.perf_counter()
        page1 = search_documents(sess, q_freq, limit=DEFAULT_SEARCH_LIMIT, offset=DEFAULT_SEARCH_LIMIT)
        warm_page1_ms = (time.perf_counter() - t1) * 1000.0

        expected_total = sum(len(_oracle_find_non_overlapping(d, "en")) for d in large_oracle_docs)
        assert page0.total_hits == expected_total > 10_000
        assert page0.returned_hits == DEFAULT_SEARCH_LIMIT == 500
        assert page0.truncated is True
        assert page1.total_hits == expected_total
        assert page1.returned_hits == DEFAULT_SEARCH_LIMIT == 500
        assert page1.truncated is True
        assert page0.hits[-1].anchor != page1.hits[0].anchor

        # Page strictly past the end returns 0 hits with truncated=False
        tail = search_documents(sess, q_freq, limit=DEFAULT_SEARCH_LIMIT, offset=expected_total)
        assert tail.hits == () and tail.returned_hits == 0 and tail.truncated is False
        assert tail.total_hits == expected_total

        print(
            f"\n[A10.2 BENCH 2.9M-CP high-freq] query='en' total_hits={expected_total}"
            f" cold_page0={cold_ms:.1f}ms warm_page1={warm_page1_ms:.1f}ms"
        )
    finally:
        sess.close()


def test_450_doc_corpus_chunking_scope_filter_and_cold_vs_warm(
    corpus_450: Corpus450, tmp_path: Path, lp: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy_path = lp.copy_closed_project(corpus_450.path, tmp_path / "copy450")
    opened = ProjectSession.open(copy_path)
    assert isinstance(opened, SessionOpened)
    sess = opened.session
    try:
        q = SearchQuery("educacion", ignore_case=True, ignore_diacritics=True)

        # Spy on SQL query counts during cold full scan (450 docs crosses QUERY_CHUNK=400 -> 2 meta + 2 text chunks)
        chunk_sizes: list[int] = []
        real_query = ReadTransaction.query

        def spy_query(self: ReadTransaction, sql: str, parameters: Any = ()) -> Any:
            if "FROM current_revision WHERE document_id IN" in sql:
                chunk_sizes.append(len(parameters))
            return real_query(self, sql, parameters)

        monkeypatch.setattr(ReadTransaction, "query", spy_query)
        t0 = time.perf_counter()
        cold_full = search_documents(sess, q, criteria=EMPTY_RETRIEVAL_FILTER, limit=500, offset=0)
        cold_ms = (time.perf_counter() - t0) * 1000.0
        assert chunk_sizes == [400, 50, 400, 50]
        assert cold_full.documents_searched == 450 and cold_full.documents_total == 450
        assert cold_full.total_hits == 450 and cold_full.documents_with_hits == 450

        # Warm full scan: ONLY meta chunks (400, 50), ZERO text chunks!
        chunk_sizes.clear()
        t1 = time.perf_counter()
        warm_full = search_documents(sess, q, criteria=EMPTY_RETRIEVAL_FILTER, limit=500, offset=0)
        warm_ms = (time.perf_counter() - t1) * 1000.0
        assert chunk_sizes == [400, 50]
        assert warm_full == cold_full
        monkeypatch.undo()

        # Filtered scope combining group + attribute + "Sin valor" verified against independent SQLite oracle
        criteria = RetrievalFilter(
            document_ids=frozenset(),
            documents=DocumentFilter.of(
                [corpus_450.group_urbano],
                [AttributeCondition(corpus_450.attr_sector, frozenset({"Educaci\u00f3n"}), include_missing=True)],
            ),
        )
        t2 = time.perf_counter()
        filtered = search_documents(sess, SearchQuery("cafe"), criteria=criteria, limit=500, offset=0)
        filtered_ms = (time.perf_counter() - t2) * 1000.0

        expected = oracle_search(copy_path, SearchQuery("cafe"), criteria)
        assert filtered.total_hits == expected.total_hits > 0
        assert filtered.documents_searched == expected.documents_searched
        assert filtered.documents_total == 450
        assert filtered.documents_with_hits == expected.documents_with_hits
        assert [(dc.document_id, dc.document_name, dc.hit_count) for dc in filtered.document_counts] == list(
            expected.document_counts
        )

        print(
            f"\n[A10.2 BENCH 450-docs] full cold={cold_ms:.1f}ms warm={warm_ms:.1f}ms"
            f" filtered_warm={filtered_ms:.1f}ms scoped={filtered.documents_searched}/450 hits={filtered.total_hits}"
        )
    finally:
        sess.close()
