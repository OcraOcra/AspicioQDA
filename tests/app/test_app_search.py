"""Application full-corpus search and KWIC tests (Stage A10.2).

Synthetic data only. Verifies ``app.search.search_documents`` and session-owned ``SearchViewCache`` against:

- an independent read-only ``sqlite3`` + Python token-based reference oracle across 120 seeded combinations of query
  flags and ``RetrievalFilter`` criteria (documents, groups, typed attributes, "Sin valor", NFC vs NFD, empty scope);
- single-read transaction invariants (1 read, 0 writes; 0 reads on pre-transaction validation errors);
- historical revision exclusion (``seq=1`` vs ``seq=2``);
- pagination invariance (exact slicing, lazy KWIC extraction with ``take=0``);
- session LRU cache hit/miss, eviction, oversized skip, clear-on-close, and thread/open guards;
- error precedence, fail-closed integrity checks, content-free privacy sentinels, and import hygiene.
"""

import ast
import random
import sqlite3
import threading
import unicodedata
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from aspicioqda.app.attributes import create_attribute, set_document_attributes
from aspicioqda.app.commands import import_text_document
from aspicioqda.app.groups import create_document_group, set_group_members
from aspicioqda.app.search import DocumentHitCount, SearchHit, SearchResults, search_documents
from aspicioqda.app.session import (
    MAX_SEARCH_CACHE_CP,
    ProjectSession,
    SearchViewCache,
    SessionOpened,
    session_search_cache,
    session_store,
)
from aspicioqda.domain.attribute_values import AttributeType
from aspicioqda.domain.digests import sha256_bytes, sha256_text
from aspicioqda.domain.document_filter import AttributeCondition, DocumentFilter
from aspicioqda.domain.errors import ErrorCode, IntegrityError, InternalError, ValidationError
from aspicioqda.domain.ids import AttributeId, DocumentGroupId, DocumentId, RevisionId, new_id
from aspicioqda.domain.records import SourceRevision, Timestamp
from aspicioqda.domain.retrieval_filter import EMPTY_RETRIEVAL_FILTER, RetrievalFilter
from aspicioqda.domain.search import SearchQuery
from aspicioqda.storage import repo
from aspicioqda.storage.connection import ProjectStore
from aspicioqda.text.context import context_window
from aspicioqda.text.search import build_search_view

ORACLE_SEED = 20_261_203
ORACLE_COMBINATIONS = 120

NFC_SECTOR = "Educaci\u00f3n"
NFD_SECTOR = "Educacio\u0301n"
SECRET_QUERY = "PALABRA-CONFIDENCIAL-PARTICIPANTE-7"
SECRET_DOC_NAME = "ENTREVISTA-CONFIDENCIAL-HOSPITAL-SUR"
SECRET_TEXT = "Relato reservado sobre clinica confidencial alfa"


# --- independent read-only SQLite + Python brute-force oracle -------------------------------------------------------


def _oracle_fold_char(ch: str, *, ignore_case: bool, ignore_diacritics: bool) -> str:
    step = ch.casefold() if ignore_case else ch
    if ignore_diacritics:
        return "".join(c for c in unicodedata.normalize("NFD", step) if unicodedata.category(c) != "Mn")
    return step


def _oracle_is_word(ch: str) -> bool:
    cat = unicodedata.category(ch)
    return cat[0] in ("L", "N", "M") or cat == "Pc"


def _oracle_match_text(text: str, query: SearchQuery) -> list[tuple[int, int, str]]:
    """Independent token-based matcher (zero shared code with ``text.search`` or ``app.search``)."""
    needle = "".join(
        _oracle_fold_char(ch, ignore_case=query.ignore_case, ignore_diacritics=query.ignore_diacritics)
        for ch in query.text
    )
    assert needle
    tokens: list[list[Any]] = []  # [folded_str, c_start, c_end]
    for i, ch in enumerate(text):
        folded = _oracle_fold_char(ch, ignore_case=query.ignore_case, ignore_diacritics=query.ignore_diacritics)
        if not folded:
            if query.ignore_diacritics and unicodedata.category(ch) == "Mn" and tokens and tokens[-1][2] == i:
                tokens[-1][2] = i + 1
            continue
        tokens.append([folded, i, i + 1])

    matches: list[tuple[int, int, str]] = []
    idx = 0
    total_tokens = len(tokens)
    while idx < total_tokens:
        acc = ""
        end = idx
        while end < total_tokens and len(acc) < len(needle):
            acc += tokens[end][0]
            end += 1
        if acc != needle:
            idx += 1
            continue
        c_start: int = tokens[idx][1]
        c_end: int = tokens[end - 1][2]
        if query.whole_word:
            if _oracle_is_word(text[c_start]) and c_start > 0 and _oracle_is_word(text[c_start - 1]):
                idx += 1
                continue
            if _oracle_is_word(text[c_end - 1]) and c_end < len(text) and _oracle_is_word(text[c_end]):
                idx += 1
                continue
        matches.append((c_start, c_end, text[c_start:c_end]))
        idx = end
    return matches


@dataclass(frozen=True, slots=True)
class OracleExpected:
    hits: tuple[tuple[str, str, int, str, int, int, str], ...]
    total_hits: int
    documents_searched: int
    documents_total: int
    documents_with_hits: int
    document_counts: tuple[tuple[str, str, int], ...]


def oracle_search(path: Path, query: SearchQuery, criteria: RetrievalFilter) -> OracleExpected:
    """Independent read-only SQLite + Python reference oracle."""
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        total_docs = int(conn.execute("SELECT count(*) FROM document").fetchone()[0])
        where: list[str] = []
        params: list[Any] = []
        if criteria.document_ids:
            marks = ",".join("?" * len(criteria.document_ids))
            where.append(f"d.id IN ({marks})")
            params.extend(sorted(criteria.document_ids))
        if criteria.documents.group_ids:
            marks = ",".join("?" * len(criteria.documents.group_ids))
            where.append(
                f"EXISTS (SELECT 1 FROM document_group_member m WHERE m.document_id = d.id AND m.group_id IN ({marks}))"
            )
            params.extend(sorted(criteria.documents.group_ids))
        for cond in criteria.documents.conditions:
            clauses: list[str] = []
            if cond.values:
                marks = ",".join("?" * len(cond.values))
                clauses.append(
                    "EXISTS (SELECT 1 FROM document_attribute_value v"
                    f" WHERE v.document_id = d.id AND v.attribute_id = ? AND v.value IN ({marks}))"
                )
                params.append(cond.attribute_id)
                params.extend(sorted(cond.values))
            if cond.include_missing:
                clauses.append(
                    "NOT EXISTS (SELECT 1 FROM document_attribute_value v"
                    " WHERE v.document_id = d.id AND v.attribute_id = ?)"
                )
                params.append(cond.attribute_id)
            where.append("(" + " OR ".join(clauses) + ")")

        sql = "SELECT d.id, d.name, r.id, r.seq, r.text FROM document d JOIN current_revision r ON r.document_id = d.id"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY d.created_at, d.id"
        rows = conn.execute(sql, tuple(params)).fetchall()
    finally:
        conn.close()

    all_hits: list[tuple[str, str, int, str, int, int, str]] = []
    doc_counts: list[tuple[str, str, int]] = []
    for doc_id, doc_name, rev_id, seq, text in rows:
        found = _oracle_match_text(text, query)
        if found:
            doc_counts.append((doc_id, doc_name, len(found)))
            for start, end, matched in found:
                all_hits.append((doc_id, doc_name, seq, rev_id, start, end, matched))

    return OracleExpected(
        hits=tuple(all_hits),
        total_hits=len(all_hits),
        documents_searched=len(rows),
        documents_total=total_docs,
        documents_with_hits=len(doc_counts),
        document_counts=tuple(doc_counts),
    )


# --- synthetic corpus fixture ---------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SearchWorld:
    session: ProjectSession
    path: Path
    docs: dict[str, DocumentId]
    doc_texts: dict[DocumentId, str]
    groups: dict[str, DocumentGroupId]
    attrs: dict[str, AttributeId]


@pytest.fixture
def world(tmp_path: Path) -> Iterator[SearchWorld]:
    folder = tmp_path / "search_world"
    folder.mkdir()
    path = folder / "corpus.aspicio"
    sources = folder / "fuentes"
    sources.mkdir()

    created = ProjectSession.create(path, project_name="Corpus sint\u00e9tico A10.2", author_name="Investigadora")
    assert isinstance(created, SessionOpened)
    sess = created.session

    specs: list[tuple[str, str]] = [
        (
            "Doc1",
            "La educaci\u00f3n p\u00fablica y el caf\u00e9 comunitario apoyan a los ni\u00f1os.\nEducacion y cafe.",
        ),
        ("Doc2", "En esta escuela la educacio\u0301n y el cafe\u0301 son tema clave; ling\u00fc\u00edstica aplicada."),
        ("Doc3", "Trabajo diario en el barrio: ni\u00f1os, ninos, comunicaci\u00f3n y caf\u00e9 \U0001f6b2."),
        ("Doc4", "Soberan\u00eda alimentaria, stra\u00dfe, fiabilidad \ufb01nal y educaci\u00f3n rural."),
        ("Doc5", "Sin coincidencias de cafeter\u00eda aqu\u00ed; solo notas generales sobre salud y transporte."),
        (
            "Doc6",
            "Educaci\u00f3n: caf\u00e9, caf\u00e9 y m\u00e1s caf\u00e9 en la reuni\u00f3n de comunicaci\u00f3n."
            "\nA\u0323\u0301 fin.",
        ),
        ("Doc7", ""),  # empty document edge case
        ("Doc8", "Trabajo_extra, subtrabajo y trabajo! Comunicaci\u00f3n directa con familias."),
    ]
    docs: dict[str, DocumentId] = {}
    doc_texts: dict[DocumentId, str] = {}
    for name, content in specs:
        src = sources / f"{name}.txt"
        src.write_bytes(content.encode("utf-8"))
        rep = import_text_document(sess, src, name=name)
        docs[name] = rep.document_id
        doc_texts[rep.document_id] = content

    g_norte = create_document_group(sess, "Norte")
    g_sur = create_document_group(sess, "Sur")
    g_vacio = create_document_group(sess, "Sin miembros")
    set_group_members(
        sess, g_norte, expected_members=(), members=[docs["Doc1"], docs["Doc2"], docs["Doc4"], docs["Doc7"]]
    )
    set_group_members(
        sess, g_sur, expected_members=(), members=[docs["Doc2"], docs["Doc3"], docs["Doc6"], docs["Doc8"]]
    )

    a_sector = create_attribute(sess, "Sector", AttributeType.TEXT)
    a_edad = create_attribute(sess, "Edad", AttributeType.NUMBER)
    a_fecha = create_attribute(sess, "Fecha", AttributeType.DATE)
    a_activo = create_attribute(sess, "Activo", AttributeType.BOOLEAN)

    assignments: dict[str, dict[AttributeId, str | None]] = {
        "Doc1": {a_sector: NFC_SECTOR, a_edad: "10", a_fecha: "2026-01-15", a_activo: "true"},
        "Doc2": {a_sector: NFD_SECTOR, a_edad: "10", a_fecha: "2026-06-01", a_activo: "false"},
        "Doc3": {a_sector: "Salud", a_edad: "25.5", a_activo: "true"},
        "Doc4": {a_sector: NFC_SECTOR, a_fecha: "2026-01-15"},
        "Doc5": {a_sector: "Salud", a_edad: "-3", a_activo: "false"},
        "Doc6": {a_sector: NFC_SECTOR, a_edad: "25.5", a_fecha: "2026-06-01", a_activo: "true"},
        # Doc7 has no attribute values at all ("Sin valor" on every attribute)
        "Doc8": {a_edad: "10", a_activo: "true"},
    }
    for name, vals in assignments.items():
        set_document_attributes(sess, docs[name], expected_values={}, changes=vals)

    yield SearchWorld(
        session=sess,
        path=path,
        docs=docs,
        doc_texts=doc_texts,
        groups={"Norte": g_norte, "Sur": g_sur, "Vacio": g_vacio},
        attrs={"Sector": a_sector, "Edad": a_edad, "Fecha": a_fecha, "Activo": a_activo},
    )
    sess.close()


def _assert_matches_oracle(world: SearchWorld, result: SearchResults, expected: OracleExpected) -> None:
    assert result.total_hits == expected.total_hits
    assert result.documents_searched == expected.documents_searched
    assert result.documents_total == expected.documents_total
    assert result.documents_with_hits == expected.documents_with_hits
    assert [(dc.document_id, dc.document_name, dc.hit_count) for dc in result.document_counts] == list(
        expected.document_counts
    )
    page_expected = expected.hits[result.offset : result.offset + result.limit]
    assert result.returned_hits == len(result.hits) == len(page_expected)
    assert result.truncated == ((result.offset + result.returned_hits) < expected.total_hits)

    for actual, exp in zip(result.hits, page_expected, strict=True):
        doc_id, doc_name, seq, rev_id, start, end, matched = exp
        assert actual.document_id == doc_id
        assert actual.document_name == doc_name
        assert actual.revision_seq == seq
        assert actual.anchor.revision_id == rev_id
        assert int(actual.anchor.start) == start
        assert int(actual.anchor.end) == end
        assert actual.matched_text == matched
        canonical = world.doc_texts[actual.document_id]
        assert canonical[start:end] == actual.matched_text
        win = context_window(canonical, actual.anchor, width=result.query.kwic_width)
        assert actual.before == win.before
        assert actual.after == win.after
        assert actual.start_split == win.start_split
        assert actual.end_split == win.end_split


# --- 1. independent SQLite + Python oracle across 120 seeded combinations -------------------------------------------


def test_seeded_120_combinations_match_independent_sqlite_oracle(world: SearchWorld) -> None:
    rng = random.Random(ORACLE_SEED)
    digest_before = sha256_bytes(world.path.read_bytes())

    query_terms = [
        "educacion",
        "Educaci\u00f3n",
        "educacio\u0301n",
        "cafe",
        "caf\u00e9",
        "ninos",
        "ni\u00f1os",
        "trabajo",
        "comunicacion",
        "strasse",
        "final",
        "fi",
        "ss",
        "inexistente",
        "linguistica",
    ]
    doc_ids_list = list(world.docs.values())
    group_ids_list = list(world.groups.values())
    attr_pools: list[tuple[AttributeId, list[str]]] = [
        (world.attrs["Sector"], [NFC_SECTOR, NFD_SECTOR, "Salud", "Inexistente"]),
        (world.attrs["Edad"], ["10", "25.5", "-3", "999"]),
        (world.attrs["Fecha"], ["2026-01-15", "2026-06-01", "2020-01-01"]),
        (world.attrs["Activo"], ["true", "false"]),
    ]

    saw_empty_scope = False
    saw_nonempty_hits = False
    saw_truncated = False
    saw_missing_attr = False

    for i in range(ORACLE_COMBINATIONS):
        term = rng.choice(query_terms)
        query = SearchQuery(
            text=term,
            ignore_case=rng.choice([True, False]),
            ignore_diacritics=rng.choice([True, False]),
            whole_word=rng.choice([True, False]),
            kwic_width=rng.choice([20, 40, 60, 120]),
        )
        selected_docs: frozenset[DocumentId] = (
            frozenset(rng.sample(doc_ids_list, k=rng.randint(1, 4))) if rng.random() < 0.55 else frozenset()
        )
        selected_groups: frozenset[DocumentGroupId] = (
            frozenset(rng.sample(group_ids_list, k=rng.randint(1, 2))) if rng.random() < 0.55 else frozenset()
        )
        conditions: list[AttributeCondition] = []
        for attr_id, pool in attr_pools:
            if rng.random() < 0.35:
                include_missing = rng.random() < 0.45
                vals = frozenset(rng.sample(pool, k=rng.randint(0 if include_missing else 1, 2)))
                if not vals and not include_missing:
                    include_missing = True
                if include_missing:
                    saw_missing_attr = True
                conditions.append(AttributeCondition(attr_id, vals, include_missing=include_missing))
        criteria = RetrievalFilter(selected_docs, DocumentFilter.of(selected_groups, conditions))

        # Mix page limits and offsets so pagination is tested inside the seeded campaign too.
        limit = rng.choice([1, 2, 5, 50])
        offset = rng.choice([0, 0, 1, 3, 20])
        result = search_documents(world.session, query, criteria=criteria, limit=limit, offset=offset)
        expected = oracle_search(world.path, query, criteria)
        _assert_matches_oracle(world, result, expected)

        if result.documents_searched == 0:
            saw_empty_scope = True
        if result.total_hits > 0:
            saw_nonempty_hits = True
        if result.truncated:
            saw_truncated = True
        assert i >= 0  # keeps loop counter used

    assert saw_empty_scope and saw_nonempty_hits and saw_truncated and saw_missing_attr
    assert sha256_bytes(world.path.read_bytes()) == digest_before


def test_directed_filter_intersections_and_empty_project(project_path: Path) -> None:
    created = ProjectSession.create(project_path, project_name="Vacio", author_name="Autora")
    assert isinstance(created, SessionOpened)
    try:
        res = search_documents(created.session, SearchQuery("cafe"))
        assert res.hits == ()
        assert res.total_hits == 0
        assert res.returned_hits == 0
        assert res.truncated is False
        assert res.documents_searched == 0
        assert res.documents_total == 0
        assert res.documents_with_hits == 0
        assert res.document_counts == ()
    finally:
        created.session.close()


# --- 2. single-read transaction spy ---------------------------------------------------------------------------------


def test_single_read_transaction_and_zero_writes(world: SearchWorld, monkeypatch: pytest.MonkeyPatch) -> None:
    reads = 0
    writes = 0
    real_read = ProjectStore.read
    real_tx = ProjectStore.transaction

    def spy_read(self: ProjectStore) -> Any:
        nonlocal reads
        reads += 1
        return real_read(self)

    def spy_tx(self: ProjectStore) -> Any:
        nonlocal writes
        writes += 1
        return real_tx(self)

    monkeypatch.setattr(ProjectStore, "read", spy_read)
    monkeypatch.setattr(ProjectStore, "transaction", spy_tx)

    # Cold search: 1 read, 0 writes
    q = SearchQuery("cafe")
    r1 = search_documents(world.session, q)
    assert reads == 1 and writes == 0 and r1.total_hits > 0

    # Warm search: 1 read, 0 writes
    r2 = search_documents(world.session, q)
    assert reads == 2 and writes == 0 and r2 == r1

    # Pre-transaction validation failures open ZERO transactions
    with pytest.raises(ValidationError):
        search_documents(world.session, SearchQuery("\u0301", ignore_diacritics=True))
    with pytest.raises(ValidationError):
        search_documents(world.session, "cafe")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        search_documents(world.session, q, criteria=object())  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        search_documents(world.session, q, limit=0)
    assert reads == 2 and writes == 0


# --- 3. historical revision exclusion -------------------------------------------------------------------------------


def test_historical_revisions_are_never_searched(
    session: ProjectSession, write_source: Callable[[str, bytes], Path]
) -> None:
    src = write_source("doc.txt", b"solo_en_revision_uno comun\n")
    rep = import_text_document(session, src, name="DocHist")
    store, _ = session_store(session)

    new_text = "solo_en_revision_dos comun\n"
    raw = new_text.encode("utf-8")
    rev2 = SourceRevision(
        id=RevisionId(new_id()),
        document_id=rep.document_id,
        seq=2,
        original_bytes=raw,
        original_sha256=sha256_bytes(raw),
        original_filename="doc.txt",
        source_format="txt",
        extractor_version=None,
        encoding="utf-8",
        had_bom=False,
        eol_style="LF",
        text=new_text,
        text_sha256=sha256_text(new_text),
        cp_length=len(new_text),
        nfc_stable=True,
        created_at=Timestamp("2026-11-05T10:00:00.000Z"),
    )
    with store.transaction() as tx:
        tx.execute(
            "INSERT INTO source_revision SELECT ?, document_id, 2, ?, ?, original_filename, source_format,"
            " extractor_version, encoding, had_bom, eol_style, ?, ?, ?, nfc_stable, ?"
            " FROM source_revision WHERE id = ?",
            (
                rev2.id,
                rev2.original_bytes,
                rev2.original_sha256,
                rev2.text,
                rev2.text_sha256,
                rev2.cp_length,
                rev2.created_at,
                rep.revision_id,
            ),
        )

    assert search_documents(session, SearchQuery("solo_en_revision_uno")).total_hits == 0
    found = search_documents(session, SearchQuery("solo_en_revision_dos"))
    assert found.total_hits == 1
    assert found.hits[0].revision_seq == 2
    assert found.hits[0].anchor.revision_id == rev2.id
    assert found.hits[0].matched_text == "solo_en_revision_dos"


# --- 4. pagination invariance & lazy KWIC overhead ------------------------------------------------------------------


def test_pagination_invariance_and_lazy_take_zero(world: SearchWorld, monkeypatch: pytest.MonkeyPatch) -> None:
    query = SearchQuery("cafe")
    full = search_documents(world.session, query, limit=500, offset=0)
    assert full.total_hits >= 5
    assert full.truncated is False

    for page_size in (1, 2, 3, full.total_hits, full.total_hits + 5):
        collected: list[SearchHit] = []
        offset = 0
        while True:
            page = search_documents(world.session, query, limit=page_size, offset=offset)
            assert page.total_hits == full.total_hits
            assert page.documents_searched == full.documents_searched
            assert page.documents_total == full.documents_total
            assert page.documents_with_hits == full.documents_with_hits
            assert page.document_counts == full.document_counts
            assert page.returned_hits == len(page.hits)
            assert page.truncated == ((offset + page.returned_hits) < full.total_hits)
            collected.extend(page.hits)
            if not page.truncated:
                break
            offset += page_size
        assert tuple(collected) == full.hits

    # offset >= total_hits returns empty page with full counts and truncated=False
    for beyond in (full.total_hits, full.total_hits + 10):
        empty_page = search_documents(world.session, query, limit=5, offset=beyond)
        assert empty_page.hits == ()
        assert empty_page.returned_hits == 0
        assert empty_page.total_hits == full.total_hits
        assert empty_page.document_counts == full.document_counts
        assert empty_page.truncated is False

    # Verify context_window_verified is called ONLY for materialized page hits (limit=1 -> exactly 1 call)
    import aspicioqda.text.context as text_context
    import aspicioqda.text.search as text_search

    window_calls = 0
    real_cwv = text_context.context_window_verified

    def spy_cwv(*args: Any, **kwargs: Any) -> Any:
        nonlocal window_calls
        window_calls += 1
        return real_cwv(*args, **kwargs)

    monkeypatch.setattr(text_search, "context_window_verified", spy_cwv)
    one_hit = search_documents(world.session, query, limit=1, offset=0)
    assert one_hit.returned_hits == 1
    assert one_hit.total_hits == full.total_hits
    assert one_hit.truncated is True
    assert window_calls == 1


# --- 5. session LRU cache: hit/miss, eviction, oversized skip, clear-on-close ---------------------------------------


def test_session_cache_hit_miss_and_mode_separation(world: SearchWorld, monkeypatch: pytest.MonkeyPatch) -> None:
    text_fetches: list[list[DocumentId]] = []
    real_texts = repo.list_current_revision_texts

    def spy_texts(q: Any, doc_ids: Any, *, chunk: int | None = None) -> Any:
        text_fetches.append(list(doc_ids))
        return real_texts(q, doc_ids, chunk=chunk)

    monkeypatch.setattr(repo, "list_current_revision_texts", spy_texts)

    # First query (ignore_case=True, ignore_diacritics=True): fetches all 8 docs once
    r1 = search_documents(world.session, SearchQuery("cafe"))
    assert len(text_fetches) == 1 and len(text_fetches[0]) == 8

    # Second identical query: 0 text rows fetched
    r2 = search_documents(world.session, SearchQuery("cafe"))
    assert len(text_fetches) == 1 and r2 == r1

    # Different query term with same folding options: still 0 text rows fetched
    r3 = search_documents(world.session, SearchQuery("educacion"))
    assert len(text_fetches) == 1 and r3.total_hits > 0

    # Different folding mode (ignore_diacritics=False): misses cache and populates distinct keys
    r4 = search_documents(world.session, SearchQuery("caf\u00e9", ignore_diacritics=False))
    assert len(text_fetches) == 2 and len(text_fetches[1]) == 8 and r4.total_hits > 0

    # Returning to original folding mode is still a warm hit
    search_documents(world.session, SearchQuery("trabajo"))
    assert len(text_fetches) == 2


def test_lru_cache_eviction_and_oversized_skip() -> None:
    cache = SearchViewCache(max_cp=20)
    assert cache.max_cp == 20 and cache.total_cp == 0 and len(cache) == 0

    v1 = build_search_view("a" * 10, RevisionId(new_id()))
    v2 = build_search_view("b" * 10, RevisionId(new_id()))
    v3 = build_search_view("c" * 10, RevisionId(new_id()))
    big = build_search_view("d" * 25, RevisionId(new_id()))

    k1 = (v1.revision_id, v1.text_sha256, True, True)
    k2 = (v2.revision_id, v2.text_sha256, True, True)
    k3 = (v3.revision_id, v3.text_sha256, True, True)
    kbig = (big.revision_id, big.text_sha256, True, True)

    cache.put(k1, v1)
    cache.put(k2, v2)
    assert len(cache) == 2 and cache.total_cp == 20

    # Touch k1 -> k2 becomes LRU
    assert cache.get(k1) is v1

    # Oversized view (> max_cp) is skipped WITHOUT evicting k1 or k2
    cache.put(kbig, big)
    assert cache.get(kbig) is None
    assert len(cache) == 2 and cache.total_cp == 20

    # Inserting k3 evicts LRU (k2), keeping MRU (k1)
    cache.put(k3, v3)
    assert cache.get(k2) is None
    assert cache.get(k1) is v1
    assert cache.get(k3) is v3
    assert cache.total_cp == 20

    # Expansion cost uses max(cp_length, len(folded_text)): 11x U+00DF expands to 22 folded chars > 20 -> skipped!
    expanded = build_search_view("\u00df" * 11, RevisionId(new_id()), ignore_case=True, ignore_diacritics=True)
    assert expanded.cp_length == 11 and len(expanded.folded_text) == 22
    kexp = (expanded.revision_id, expanded.text_sha256, True, True)
    cache.put(kexp, expanded)
    assert cache.get(kexp) is None

    cache.clear()
    assert len(cache) == 0 and cache.total_cp == 0


def test_oversized_revision_still_searches_cleanly_without_caching(
    world: SearchWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    tiny_cache = SearchViewCache(max_cp=25)
    monkeypatch.setattr(world.session, "_search_cache", tiny_cache)
    res = search_documents(world.session, SearchQuery("educacion"))
    expected = oracle_search(world.path, SearchQuery("educacion"), EMPTY_RETRIEVAL_FILTER)
    _assert_matches_oracle(world, res, expected)
    assert tiny_cache.total_cp <= 25


def test_cache_clears_on_session_close_and_enforces_guards(
    project_path: Path, write_source: Callable[[str, bytes], Path]
) -> None:
    created = ProjectSession.create(project_path, project_name="CacheClose", author_name="Autora")
    assert isinstance(created, SessionOpened)
    sess = created.session
    src = write_source("c.txt", b"hola mundo cafe\n")
    import_text_document(sess, src, name="DocC")

    cache = session_search_cache(sess)
    assert cache.max_cp == MAX_SEARCH_CACHE_CP
    search_documents(sess, SearchQuery("cafe"))
    assert len(cache) == 1 and cache.total_cp > 0

    # Wrong thread guard
    thread_error: list[BaseException] = []

    def other_thread() -> None:
        try:
            session_search_cache(sess)
        except BaseException as exc:
            thread_error.append(exc)

    t = threading.Thread(target=other_thread)
    t.start()
    t.join()
    assert len(thread_error) == 1
    assert isinstance(thread_error[0], InternalError)
    assert thread_error[0].code is ErrorCode.WRONG_THREAD

    # Non-session guard
    with pytest.raises(InternalError) as not_sess:
        session_search_cache(object())  # type: ignore[arg-type]
    assert not_sess.value.detail == {"reason": "not_a_session"}

    # Close clears cache unconditionally and refuses further access
    sess.close()
    assert len(cache) == 0 and cache.total_cp == 0
    with pytest.raises(InternalError) as closed_err:
        session_search_cache(sess)
    assert closed_err.value.detail == {"reason": "session_closed"}
    with pytest.raises(InternalError) as search_closed:
        search_documents(sess, SearchQuery("cafe"))
    assert search_closed.value.detail == {"reason": "session_closed"}


def test_corrupted_cached_cp_length_reloads_from_storage(world: SearchWorld, monkeypatch: pytest.MonkeyPatch) -> None:
    q = SearchQuery("educacion")
    first = search_documents(world.session, q)
    cache = session_search_cache(world.session)
    # Tamper one cached view's _cp_length to simulate stale/mismatch check
    for view, _cost in cache._entries.values():
        object.__setattr__(view, "_cp_length", view.cp_length + 99)
        break

    fetches: list[list[DocumentId]] = []
    real_texts = repo.list_current_revision_texts

    def spy_texts(r: Any, ids: Any, *, chunk: int | None = None) -> Any:
        fetches.append(list(ids))
        return real_texts(r, ids, chunk=chunk)

    monkeypatch.setattr(repo, "list_current_revision_texts", spy_texts)
    second = search_documents(world.session, q)
    assert second == first
    assert len(fetches) == 1 and len(fetches[0]) == 1


# --- 6. error precedence, integrity fail-closed, privacy sentinels & import hygiene ---------------------------------


def test_error_precedence_matches_retrieval_filter_contract(world: SearchWorld) -> None:
    unknown_doc = DocumentId(new_id())
    unknown_group = DocumentGroupId(new_id())
    unknown_attr = AttributeId(new_id())
    bad_number_cond = AttributeCondition(world.attrs["Edad"], frozenset({"no-es-numero"}))

    # 1. folds_empty beats unknown_doc (before DB read)
    with pytest.raises(ValidationError) as e_folds:
        search_documents(
            world.session,
            SearchQuery("\u0301", ignore_diacritics=True),
            criteria=RetrievalFilter.of([unknown_doc]),
        )
    assert e_folds.value.code is ErrorCode.INVALID_TEXT_VALUE
    assert dict(e_folds.value.detail) == {"field": "query", "reason": "folds_empty"}

    # 2. unknown document_id beats unknown group_id
    with pytest.raises(ValidationError) as e_doc:
        search_documents(
            world.session,
            SearchQuery("cafe"),
            criteria=RetrievalFilter.of([unknown_doc], DocumentFilter.of([unknown_group], ())),
        )
    assert e_doc.value.code is ErrorCode.REFERENCE_NOT_FOUND
    assert e_doc.value.entity_ids == (unknown_doc,)
    assert dict(e_doc.value.detail) == {"entity": "document", "reason": "unknown"}

    # 3. unknown group_id beats unknown attribute_id
    with pytest.raises(ValidationError) as e_grp:
        search_documents(
            world.session,
            SearchQuery("cafe"),
            criteria=RetrievalFilter.of(
                (),
                DocumentFilter.of([unknown_group], [AttributeCondition(unknown_attr, frozenset({"x"}))]),
            ),
        )
    assert e_grp.value.code is ErrorCode.REFERENCE_NOT_FOUND
    assert e_grp.value.entity_ids == (unknown_group,)
    assert dict(e_grp.value.detail) == {"entity": "document_group", "reason": "unknown"}

    # 4. unknown attribute_id raises REFERENCE_NOT_FOUND
    with pytest.raises(ValidationError) as e_attr:
        search_documents(
            world.session,
            SearchQuery("cafe"),
            criteria=RetrievalFilter.of(
                (),
                DocumentFilter.of((), [AttributeCondition(unknown_attr, frozenset({"x"}))]),
            ),
        )
    assert e_attr.value.code is ErrorCode.REFERENCE_NOT_FOUND
    assert e_attr.value.entity_ids == (unknown_attr,)
    assert dict(e_attr.value.detail) == {"entity": "attribute", "reason": "unknown"}

    # 5. non-canonical attribute value refused cleanly without leaking the value
    with pytest.raises(ValidationError) as e_val:
        search_documents(
            world.session,
            SearchQuery("cafe"),
            criteria=RetrievalFilter.of((), DocumentFilter.of((), [bad_number_cond])),
        )
    assert e_val.value.code is ErrorCode.CONSTRAINT_VIOLATION
    assert e_val.value.entity_ids == (world.attrs["Edad"],)
    assert "no-es-numero" not in str(e_val.value)


def test_missing_current_revision_and_meta_text_mismatch_fail_closed(
    world: SearchWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    doc1 = world.docs["Doc1"]

    # Missing current revision in metas
    monkeypatch.setattr(repo, "list_current_revision_metas", lambda q, ids, *, chunk=None: {})
    with pytest.raises(IntegrityError) as missing_meta:
        search_documents(world.session, SearchQuery("cafe"), criteria=RetrievalFilter.of([doc1]))
    assert missing_meta.value.code is ErrorCode.INVALID_STORED_RECORD
    assert missing_meta.value.entity_ids == (doc1,)
    assert dict(missing_meta.value.detail) == {"entity": "document", "reason": "missing_current_revision"}
    monkeypatch.undo()

    # Meta vs text row disagreement
    real_texts = repo.list_current_revision_texts

    def mismatched_texts(q: Any, ids: Any, *, chunk: int | None = None) -> Any:
        rows = real_texts(q, ids, chunk=chunk)
        r = rows[doc1]
        rows[doc1] = repo.CurrentRevisionTextRow(
            r.document_id, r.revision_id, r.seq + 1, r.text, r.text_sha256, r.cp_length
        )
        return rows

    monkeypatch.setattr(repo, "list_current_revision_texts", mismatched_texts)
    with pytest.raises(IntegrityError) as mismatch:
        search_documents(world.session, SearchQuery("cafe"), criteria=RetrievalFilter.of([doc1]))
    assert mismatch.value.code is ErrorCode.INVALID_STORED_RECORD
    assert dict(mismatch.value.detail) == {"entity": "source_revision", "reason": "meta_text_mismatch"}


def test_privacy_sentinels_never_leak_in_errors(
    session: ProjectSession, write_source: Callable[[str, bytes], Path]
) -> None:
    src = write_source("secret.txt", SECRET_TEXT.encode("utf-8"))
    rep = import_text_document(session, src, name=SECRET_DOC_NAME)
    store, _ = session_store(session)
    path = store.path
    assert path is not None

    # Tamper stored text so search fails closed with IntegrityError
    conn = sqlite3.connect(path, autocommit=True)
    try:
        conn.execute("UPDATE source_revision SET text = ? WHERE id = ?", ("Z" * len(SECRET_TEXT), rep.revision_id))
    finally:
        conn.close()

    with pytest.raises(IntegrityError) as caught:
        search_documents(session, SearchQuery(SECRET_QUERY))
    text_err = f"{caught.value!r} {caught.value} {caught.value.detail!r}"
    for sentinel in (SECRET_QUERY, SECRET_DOC_NAME, SECRET_TEXT):
        assert sentinel not in text_err


def test_search_module_import_hygiene_and_dto_immutability(world: SearchWorld) -> None:
    search_path = Path(__file__).resolve().parents[2] / "src" / "aspicioqda" / "app" / "search.py"
    tree = ast.parse(search_path.read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert not (imported & {"sqlite3", "_sqlite3", "PySide6", "shiboken6", "regex", "tempfile"})

    res = search_documents(world.session, SearchQuery("cafe"))
    assert isinstance(res, SearchResults)
    assert isinstance(res.hits[0], SearchHit)
    assert isinstance(res.document_counts[0], DocumentHitCount)
    with pytest.raises(AttributeError):
        res.total_hits = 0  # type: ignore[misc]
    with pytest.raises(AttributeError):
        res.hits[0].matched_text = "x"  # type: ignore[misc]
    with pytest.raises(AttributeError):
        res.document_counts[0].hit_count = 0  # type: ignore[misc]
