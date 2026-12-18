"""Application-level tests for KWIC / search results export (Milestone A12 / A12.1; D2)."""

import csv
import hashlib
import io
import sqlite3
import unicodedata
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest
from tests.app.test_app_xlsx_exports import parse_xlsx

from aspicioqda.app import search_export as search_export_app
from aspicioqda.app.attributes import create_attribute, set_document_attributes
from aspicioqda.app.commands import import_text_document
from aspicioqda.app.groups import create_document_group, set_group_members
from aspicioqda.app.search import search_documents
from aspicioqda.app.search_export import MAX_SEARCH_EXPORT_HITS, shown_search
from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.domain.attribute_values import AttributeType
from aspicioqda.domain.document_filter import AttributeCondition, DocumentFilter
from aspicioqda.domain.errors import ErrorCode, StorageError, ValidationError
from aspicioqda.domain.retrieval_filter import RetrievalFilter
from aspicioqda.domain.search import SearchQuery
from aspicioqda.interchange import search_export as search_export_ic
from aspicioqda.interchange.coded_quotations import FORMULA_GUARD, ExportFormat
from aspicioqda.interchange.search_export import (
    SEARCH_CSV_COLUMNS,
    NothingToExportSearch,
    SearchExportSummary,
    export_search_results,
)
from aspicioqda.interchange.xlsx_writer import STYLE_INTEGER, STYLE_PROTECTED_TEXT

type WriteSource = Callable[[str, bytes], Path]

ACUTE = "\u0301"
LS = "\u2028"
PS = "\u2029"
ASTRAL = "\U0001f600"
ZWJ = "\U0001f469\u200d\U0001f4bb"


def _oracle_hits(project_path: Path, needle: str, doc_ids: set[str] | None = None) -> list[tuple[str, int, int, str]]:
    """Independent read-only SQLite + Python case/accent-insensitive non-overlapping search oracle."""

    def fold(s: str) -> str:
        return "".join(c for c in unicodedata.normalize("NFD", s.casefold()) if unicodedata.category(c) != "Mn")

    target = fold(needle)
    conn = sqlite3.connect(f"file:{project_path.as_posix()}?mode=ro", uri=True)
    try:
        rows = conn.execute(
            "SELECT d.id, r.text FROM document d JOIN current_revision r ON r.document_id = d.id"
            " ORDER BY d.created_at, d.id"
        ).fetchall()
    finally:
        conn.close()

    out: list[tuple[str, int, int, str]] = []
    for doc_id, text in rows:
        if doc_ids is not None and str(doc_id) not in doc_ids:
            continue
        folded_parts: list[str] = []
        starts: list[int] = []
        ends: list[int] = []
        for idx, ch in enumerate(str(text)):
            f = fold(ch)
            if not f:
                if unicodedata.category(ch) == "Mn" and ends and ends[-1] == idx:
                    ends[-1] = idx + 1
                continue
            folded_parts.append(f)
            for _ in f:
                starts.append(idx)
                ends.append(idx + 1)
        folded = "".join(folded_parts)
        pos = 0
        while True:
            hit = folded.find(target, pos)
            if hit == -1:
                break
            stop = hit + len(target)
            if (hit > 0 and starts[hit] == starts[hit - 1]) or (
                stop < len(folded) and starts[stop] == starts[stop - 1]
            ):
                pos = hit + 1
                continue
            s_cp, e_cp = starts[hit], ends[stop - 1]
            out.append((str(doc_id), s_cp, e_cp, str(text)[s_cp:e_cp]))
            pos = stop
    return out


def _unprotect_csv(row: dict[str, str]) -> dict[str, str]:
    out = dict(row)
    for col in filter(None, out["celdas_protegidas"].split(";")):
        assert out[col].startswith(FORMULA_GUARD)
        out[col] = out[col][len(FORMULA_GUARD) :]
    return out


def test_search_export_oracle_parity_unicode_and_formula_protection(
    session: ProjectSession, project_path: Path, write_source: WriteSource, tmp_path: Path
) -> None:
    text_a = f"Uno{LS}dos{PS}tres\ncafe{ACUTE} con {ASTRAL} y {ZWJ}\n=caf\u00e9 formula\n"
    text_b = "Segundo documento con CAF\u00c9 y otro cafe.\n"
    doc_a = import_text_document(session, write_source("doc_a.txt", text_a.encode("utf-8")), name="=DocA").document_id
    import_text_document(session, write_source("doc_b.txt", text_b.encode("utf-8")), name="DocB")
    grp = create_document_group(session, "Grupo1")
    set_group_members(session, grp, expected_members=(), members=[doc_a])
    attr = create_attribute(session, "Area", AttributeType.TEXT)
    set_document_attributes(session, doc_a, expected_values={}, changes={attr: "Salud"})

    query = SearchQuery("cafe", ignore_case=True, ignore_diacritics=True, whole_word=False, kwic_width=40)

    # 1. Unscoped export across XLSX, CSV, Markdown
    results = search_documents(session, query)
    shown = shown_search(results)
    expected = _oracle_hits(project_path, "cafe")
    assert len(expected) == results.total_hits == 4

    xlsx_path = tmp_path / "kwic.xlsx"
    csv_path = tmp_path / "kwic.csv"
    md_path = tmp_path / "kwic.md"
    s_xlsx = export_search_results(session, xlsx_path, ExportFormat.XLSX, shown)
    s_csv = export_search_results(session, csv_path, ExportFormat.CSV, shown)
    s_md = export_search_results(session, md_path, ExportFormat.MARKDOWN, shown)
    assert isinstance(s_xlsx, SearchExportSummary) and not s_xlsx.truncated and not s_xlsx.filtered
    assert isinstance(s_csv, SearchExportSummary) and s_csv.exported_hits == 4
    assert isinstance(s_md, SearchExportSummary) and s_md.total_hits == 4

    # Verify XLSX: 2 sheets when unscoped (Resumen + Coincidencias KWIC)
    wb = parse_xlsx(xlsx_path.read_bytes())
    assert list(wb) == ["Resumen", "Coincidencias KWIC"]
    sheet = wb["Coincidencias KWIC"]
    assert sheet.headers == SEARCH_CSV_COLUMNS
    assert len(SEARCH_CSV_COLUMNS) == 23
    assert len(sheet.rows) == 4

    # Verify CSV: exact 23 columns, RFC 4180 CRLF, UTF-8 no BOM
    csv_bytes = csv_path.read_bytes()
    assert not csv_bytes.startswith(b"\xef\xbb\xbf") and csv_bytes.endswith(b"\r\n")
    raw_csv_rows = list(csv.DictReader(io.StringIO(csv_bytes.decode("utf-8"), newline="")))
    assert tuple(raw_csv_rows[0]) == SEARCH_CSV_COLUMNS
    assert len(raw_csv_rows) == 4

    # Row-by-row parity between oracle, XLSX, and CSV, including verbatim Unicode & formula guard
    for oracle_row, xrow, xcells, raw_crow in zip(expected, sheet.rows, sheet.cells_by_row, raw_csv_rows, strict=True):
        crow = _unprotect_csv(raw_crow)
        assert (xrow["documento_id"], xrow["inicio_cp"], xrow["fin_cp"], xrow["coincidencia"]) == oracle_row
        for int_col in ("revision_numero", "inicio_cp", "fin_cp", "longitud_cp"):
            assert xcells[int_col].cell_type == "n" and xcells[int_col].style == STYLE_INTEGER
        for col in SEARCH_CSV_COLUMNS:
            assert str(xrow[col]) == crow[col]
        # Formula-like document name "=DocA" gets quotePrefix="1" in XLSX without mutation, and "'" in CSV
        if xrow["documento_id"] == doc_a:
            assert xcells["documento_nombre"].style == STYLE_PROTECTED_TEXT
            assert xrow["documento_nombre"] == "=DocA"
            assert raw_crow["documento_nombre"] == "'=DocA"
            assert "documento_nombre" in str(xrow["celdas_protegidas"]).split(";")

    # Verbatim Unicode in context columns (U+2028, U+2029, LF, NFD, astral, ZWJ)
    first_row = sheet.rows[0]
    assert LS in str(first_row["contexto_izquierdo"]) and PS in str(first_row["contexto_izquierdo"])
    assert "\n" in str(first_row["contexto_izquierdo"])
    assert first_row["coincidencia"] == f"cafe{ACUTE}"
    assert ASTRAL in str(first_row["contexto_derecho"]) and ZWJ in str(first_row["contexto_derecho"])

    # Markdown header & zero user text in headings
    md = md_path.read_bytes().decode("utf-8")
    assert "\r" not in md and not md.startswith("\ufeff")
    headings = [line for line in md.split("\n") if line.startswith("#")]
    assert all("=DocA" not in h and "DocB" not in h and "cafe" not in h for h in headings)
    assert f"```text\ncafe{ACUTE}\n```" in md

    # 2. Scoped export: XLSX includes 3rd sheet "Criterios de filtro"
    criteria = RetrievalFilter.of(
        documents=DocumentFilter.of([grp], [AttributeCondition(attr, frozenset({"Salud"}), False)])
    )
    scoped_results = search_documents(session, query, criteria=criteria)
    scoped_shown = shown_search(scoped_results)
    scoped_xlsx = tmp_path / "scoped.xlsx"
    s_scoped = export_search_results(session, scoped_xlsx, ExportFormat.XLSX, scoped_shown)
    assert isinstance(s_scoped, SearchExportSummary) and s_scoped.filtered and s_scoped.exported_hits == 2
    wb_scoped = parse_xlsx(scoped_xlsx.read_bytes())
    assert list(wb_scoped) == ["Resumen", "Coincidencias KWIC", "Criterios de filtro"]
    assert len(wb_scoped["Coincidencias KWIC"].rows) == 2
    assert {str(r["documento_id"]) for r in wb_scoped["Coincidencias KWIC"].rows} == {doc_a}

    # Reopen byte equality across all 3 formats
    before = {
        ExportFormat.XLSX: xlsx_path.read_bytes(),
        ExportFormat.CSV: csv_path.read_bytes(),
        ExportFormat.MARKDOWN: md_path.read_bytes(),
    }
    session.close()
    reopened = ProjectSession.open(project_path)
    assert isinstance(reopened, SessionOpened)
    try:
        for fmt, expected_bytes in before.items():
            reopen_path = tmp_path / f"reopen.{fmt.value}"
            export_search_results(reopened.session, reopen_path, fmt, shown)
            assert reopen_path.read_bytes() == expected_bytes
    finally:
        reopened.session.close()


def test_search_export_truncation_honesty_at_max_hits(
    session: ProjectSession, write_source: WriteSource, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify exact counts and honest truncation notices across XLSX, CSV, and Markdown (the ``50,000`` cap is
    verified deterministically here via monkeypatch, while ``tests/app/test_app_exports_large.py`` exercises 3,674
    real hits on the ~2.9 M code-point synthetic corpus)."""
    assert MAX_SEARCH_EXPORT_HITS == 50_000
    cap = 25
    monkeypatch.setattr(search_export_app, "MAX_SEARCH_EXPORT_HITS", cap)
    monkeypatch.setattr(search_export_ic, "MAX_SEARCH_EXPORT_HITS", cap)

    total_wanted = cap + 7
    big_text = ("ab " * total_wanted) + "\n"
    import_text_document(session, write_source("muchos.txt", big_text.encode("utf-8")))
    query = SearchQuery("ab", ignore_case=False, ignore_diacritics=False, whole_word=False, kwic_width=20)
    results = search_documents(session, query, limit=10)
    assert results.total_hits == total_wanted
    shown = shown_search(results)

    xlsx_path = tmp_path / "cap.xlsx"
    s_xlsx = export_search_results(session, xlsx_path, ExportFormat.XLSX, shown)
    assert isinstance(s_xlsx, SearchExportSummary)
    assert (s_xlsx.total_hits, s_xlsx.exported_hits, s_xlsx.truncated) == (total_wanted, cap, True)
    wb = parse_xlsx(xlsx_path.read_bytes())
    assert len(wb["Coincidencias KWIC"].rows) == cap
    resumen = {str(r["Campo"]): r["Valor"] for r in wb["Resumen"].rows}
    assert resumen["Coincidencias totales"] == total_wanted
    assert resumen["Coincidencias exportadas"] == cap
    assert "Aviso sobre l\u00edmite de coincidencias" in resumen

    csv_path = tmp_path / "cap.csv"
    s_csv = export_search_results(session, csv_path, ExportFormat.CSV, shown)
    assert isinstance(s_csv, SearchExportSummary)
    assert (s_csv.total_hits, s_csv.exported_hits, s_csv.truncated) == (total_wanted, cap, True)
    assert csv_path.read_bytes().count(b"\r\n") == cap + 1

    md_path = tmp_path / "cap.md"
    s_md = export_search_results(session, md_path, ExportFormat.MARKDOWN, shown)
    assert isinstance(s_md, SearchExportSummary) and s_md.truncated is True
    md_head = md_path.read_text(encoding="utf-8")[:2000]
    assert f"Coincidencias totales: {total_wanted}" in md_head
    assert f"Coincidencias exportadas: {cap}" in md_head
    assert "Aviso de recorte" in md_head


def test_search_export_empty_stale_unsupported_and_destination_guards(
    session: ProjectSession, project_path: Path, write_source: WriteSource, tmp_path: Path
) -> None:
    import_text_document(session, write_source("a.txt", b"hola mundo\n"))

    # Empty search writes nothing
    empty_q = SearchQuery("inexistente")
    empty_res = search_documents(session, empty_q)
    empty_path = tmp_path / "vacio.csv"
    assert export_search_results(session, empty_path, ExportFormat.CSV, shown_search(empty_res)) == (
        NothingToExportSearch(ExportFormat.CSV, False)
    )
    assert not empty_path.exists()

    # Valid search then stale after importing a new document with another hit
    q = SearchQuery("hola")
    shown = shown_search(search_documents(session, q))
    import_text_document(session, write_source("b.txt", b"hola otra vez\n"))
    stale_path = tmp_path / "stale.xlsx"
    with pytest.raises(ValidationError) as caught:
        export_search_results(session, stale_path, ExportFormat.XLSX, shown)
    assert caught.value.code is ErrorCode.CONSTRAINT_VIOLATION
    assert caught.value.detail == {"field": "search_export", "reason": "search_changed"}
    assert not stale_path.exists()

    # Unsupported format (TEXT) refused
    fresh = shown_search(search_documents(session, q))
    with pytest.raises(ValidationError) as fmt_err:
        export_search_results(session, tmp_path / "no.txt", ExportFormat.TEXT, fresh)
    assert fmt_err.value.detail == {"field": "export_format", "reason": "unsupported_format"}

    # Forged total_hits refused
    with pytest.raises(ValidationError) as forged_err:
        export_search_results(session, tmp_path / "f.csv", ExportFormat.CSV, replace(fresh, total_hits=999))
    assert forged_err.value.detail == {"field": "search_export", "reason": "search_changed"}

    # Overwrite and backup folder refused
    existing = tmp_path / "ya.csv"
    existing.write_bytes(b"intacto")
    with pytest.raises(StorageError) as ex_err:
        export_search_results(session, existing, ExportFormat.CSV, fresh)
    assert ex_err.value.code is ErrorCode.ALREADY_EXISTS and existing.read_bytes() == b"intacto"

    backup_dir = Path(f"{project_path}.backups")
    backup_dir.mkdir(exist_ok=True)
    with pytest.raises(ValidationError) as bk_err:
        export_search_results(session, backup_dir / "mal.xlsx", ExportFormat.XLSX, fresh)
    assert bk_err.value.code is ErrorCode.INVALID_FILE_NAME
    assert hashlib.sha256(existing.read_bytes()).hexdigest() == hashlib.sha256(b"intacto").hexdigest()


def test_search_export_refuses_same_hit_count_document_swap_and_document_rename(
    session: ProjectSession, project_path: Path, write_source: WriteSource, tmp_path: Path
) -> None:
    """Staleness verification catches changes that preserve ``total_hits``: swapping documents with identical hit
    counts inside a scope, renaming a matched document, or adding an unmatched document to the project."""
    doc_a = import_text_document(session, write_source("a.txt", b"clave alfa\n"), name="DocA").document_id
    doc_b = import_text_document(session, write_source("b.txt", b"clave beta\n"), name="DocB").document_id
    grp = create_document_group(session, "Alcance")
    set_group_members(session, grp, expected_members=(), members=[doc_a])

    criteria = RetrievalFilter.of(documents=DocumentFilter(frozenset({grp})))
    query = SearchQuery("clave")

    # 1. Swap group membership from doc_a (1 hit) to doc_b (also 1 hit) -> total_hits unchanged, still refused!
    shown_a = shown_search(search_documents(session, query, criteria=criteria))
    assert shown_a.total_hits == 1 and shown_a.documents_searched == 1
    set_group_members(session, grp, expected_members=[doc_a], members=[doc_b])
    swap_path = tmp_path / "swap.csv"
    with pytest.raises(ValidationError) as swap_err:
        export_search_results(session, swap_path, ExportFormat.CSV, shown_a)
    assert swap_err.value.code is ErrorCode.CONSTRAINT_VIOLATION
    assert swap_err.value.detail == {"field": "search_export", "reason": "search_changed"}
    assert not swap_path.exists()

    # 2. Rename matched document doc_b -> total_hits, counts, and doc_id unchanged, only document_name changed!
    shown_b = shown_search(search_documents(session, query, criteria=criteria))
    raw = sqlite3.connect(project_path, isolation_level=None)
    try:
        raw.execute("UPDATE document SET name = 'DocB_Renombrado' WHERE id = ?", (doc_b,))
    finally:
        raw.close()
    rename_path = tmp_path / "rename.xlsx"
    with pytest.raises(ValidationError) as rename_err:
        export_search_results(session, rename_path, ExportFormat.XLSX, shown_b)
    assert rename_err.value.code is ErrorCode.CONSTRAINT_VIOLATION
    assert rename_err.value.detail == {"field": "search_export", "reason": "search_changed"}
    assert not rename_path.exists()

    # 3. Importing an unmatched document changes documents_total while total_hits stays 1 -> refused!
    shown_renamed = shown_search(search_documents(session, query, criteria=criteria))
    import_text_document(session, write_source("c.txt", b"sin coincidencia\n"), name="DocC")
    unmatched_path = tmp_path / "unmatched.md"
    with pytest.raises(ValidationError) as add_err:
        export_search_results(session, unmatched_path, ExportFormat.MARKDOWN, shown_renamed)
    assert add_err.value.code is ErrorCode.CONSTRAINT_VIOLATION
    assert add_err.value.detail == {"field": "search_export", "reason": "search_changed"}
    assert not unmatched_path.exists()
