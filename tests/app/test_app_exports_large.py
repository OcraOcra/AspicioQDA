"""Large-project export tests and empirical timings (Milestone A12 / A12.1, marker ``large``).

Synthetic data only. Reuses the session-cached Stage 6a large project (~2.9 M code points, 3 documents, coded
quotations, code hierarchy) via a private copy and exercises all A12.1 exports:

- Project-wide coded quotations XLSX
- Shown retrieval XLSX
- Codebook XLSX
- Memos with linked evidence Markdown (documents, quotations, codes)
- KWIC search export (XLSX, CSV, Markdown)
- Comparative retrieval export across overlapping groups (XLSX, CSV, Markdown)

Prints measured wall-clock durations (no brittle CI timing thresholds) for honest recording in ``A121_EVIDENCE.md``.
"""

import time
from pathlib import Path
from typing import Any

import pytest
from tests.app.test_app_refi_export import _resolve_xsd_path, validate_qde_against_xsd, validate_qdpx_structure
from tests.app.test_app_xlsx_exports import parse_xlsx

from aspicioqda.app.attributes import create_attribute, set_document_attributes
from aspicioqda.app.comparative import retrieve_comparative
from aspicioqda.app.comparative_export import shown_comparison
from aspicioqda.app.groups import create_document_group, set_group_members
from aspicioqda.app.memos import MemoTarget, create_memo, link_memo
from aspicioqda.app.queries import code_hierarchy, list_documents, quotations_by_document
from aspicioqda.app.retrieval import retrieve_by_code
from aspicioqda.app.retrieval_export import shown_retrieval
from aspicioqda.app.search import search_documents
from aspicioqda.app.search_export import shown_search
from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.domain.comparative import ComparativeQuery, GroupComparison
from aspicioqda.domain.retrieval_filter import EMPTY_RETRIEVAL_FILTER
from aspicioqda.domain.search import SearchQuery
from aspicioqda.interchange.codebook import CodebookSummary, export_codebook
from aspicioqda.interchange.coded_quotations import ExportFormat, ExportSummary, export_coded_quotations
from aspicioqda.interchange.comparative_export import ComparativeExportSummary, export_comparative_retrieval
from aspicioqda.interchange.memo_export import MemoExportSummary, export_memos_markdown
from aspicioqda.interchange.refi_export import RefiExportSummary, export_refi_qda
from aspicioqda.interchange.retrieval_export import RetrievalExportSummary, export_retrieval
from aspicioqda.interchange.search_export import SearchExportSummary, export_search_results

pytestmark = pytest.mark.large


def test_a121_exports_on_large_synthetic_project(project_copy: Path, tmp_path: Path, large_project: Any) -> None:
    opened = ProjectSession.open(project_copy)
    assert isinstance(opened, SessionOpened)
    session = opened.session
    out = tmp_path / "exports"
    out.mkdir()
    try:
        docs = list_documents(session)
        codes = code_hierarchy(session)
        assert len(docs) == 3 and len(codes) >= 2
        root_code = codes[0].code_id

        # 1. Project-wide coded quotations XLSX
        t0 = time.perf_counter()
        cq_sum = export_coded_quotations(session, out / "citas.xlsx", ExportFormat.XLSX)
        t_cq = (time.perf_counter() - t0) * 1000.0
        assert isinstance(cq_sum, ExportSummary) and cq_sum.codings > 0
        wb_cq = parse_xlsx((out / "citas.xlsx").read_bytes())
        assert len(wb_cq["Citas codificadas"].rows) == cq_sum.codings

        # 2. Codebook XLSX
        t0 = time.perf_counter()
        cb_sum = export_codebook(session, out / "libro.xlsx", ExportFormat.XLSX)
        t_cb = (time.perf_counter() - t0) * 1000.0
        assert isinstance(cb_sum, CodebookSummary) and cb_sum.codes == len(codes)
        wb_cb = parse_xlsx((out / "libro.xlsx").read_bytes())
        assert len(wb_cb["Libro de c\u00f3digos"].rows) == len(codes)

        # 3. Shown retrieval XLSX
        ret = retrieve_by_code(session, root_code, True)
        shown_ret = shown_retrieval(ret, EMPTY_RETRIEVAL_FILTER, True)
        t0 = time.perf_counter()
        ret_sum = export_retrieval(session, out / "recuperacion.xlsx", ExportFormat.XLSX, shown_ret)
        t_ret = (time.perf_counter() - t0) * 1000.0
        assert isinstance(ret_sum, RetrievalExportSummary) and ret_sum.codings == ret.matching_codings
        wb_ret = parse_xlsx((out / "recuperacion.xlsx").read_bytes())
        assert len(wb_ret["Citas mostradas"].rows) == ret_sum.codings

        # 4. Memo Markdown export (create synthetic memos linked to docs, quotations & codes on the copy)
        first_doc_quos = quotations_by_document(session, docs[0].document_id)
        assert len(first_doc_quos) >= 5
        m_proj = create_memo(session, "Memo de proyecto grande", "Notas generales de prueba sint\u00e9tica.")
        m_linked = create_memo(session, "Memo anal\u00edtico grande", "V\u00ednculos a corpus grande.")
        link_memo(session, m_linked, MemoTarget.document(docs[0].document_id))
        for q in first_doc_quos[:5]:
            link_memo(session, m_linked, MemoTarget.quotation(q.quotation_id))
        link_memo(session, m_linked, MemoTarget.code(codes[-1].code_id))
        assert m_proj != m_linked

        t0 = time.perf_counter()
        memo_sum = export_memos_markdown(session, out / "memos.md")
        t_memo = (time.perf_counter() - t0) * 1000.0
        assert isinstance(memo_sum, MemoExportSummary)
        assert (memo_sum.memos, memo_sum.document_links, memo_sum.quotation_links, memo_sum.code_links) == (2, 1, 5, 1)

        # 5. KWIC Search export (accent-insensitive Spanish query across ~2.9 M code points)
        query = SearchQuery("linguistica", ignore_case=True, ignore_diacritics=True, whole_word=False, kwic_width=60)
        search_res = search_documents(session, query)
        assert search_res.total_hits > 0
        shown_kwic = shown_search(search_res)
        t0 = time.perf_counter()
        kwic_xlsx = export_search_results(session, out / "kwic.xlsx", ExportFormat.XLSX, shown_kwic)
        t_kwic_xlsx = (time.perf_counter() - t0) * 1000.0
        t0 = time.perf_counter()
        kwic_csv = export_search_results(session, out / "kwic.csv", ExportFormat.CSV, shown_kwic)
        t_kwic_csv = (time.perf_counter() - t0) * 1000.0
        t0 = time.perf_counter()
        kwic_md = export_search_results(session, out / "kwic.md", ExportFormat.MARKDOWN, shown_kwic)
        t_kwic_md = (time.perf_counter() - t0) * 1000.0
        assert isinstance(kwic_xlsx, SearchExportSummary) and kwic_xlsx.exported_hits == search_res.total_hits
        assert isinstance(kwic_csv, SearchExportSummary) and kwic_csv.exported_hits == search_res.total_hits
        assert isinstance(kwic_md, SearchExportSummary) and kwic_md.exported_hits == search_res.total_hits

        # 6. Comparative retrieval export across 2 overlapping groups
        g1 = create_document_group(session, "Grupo Grande 1")
        g2 = create_document_group(session, "Grupo Grande 2")
        set_group_members(session, g1, expected_members=(), members=[docs[0].document_id, docs[1].document_id])
        set_group_members(session, g2, expected_members=(), members=[docs[1].document_id, docs[2].document_id])
        comp_query = ComparativeQuery(root_code, True, GroupComparison((g1, g2)))
        comp_res = retrieve_comparative(session, comp_query)
        shown_comp = shown_comparison(comp_res)

        t0 = time.perf_counter()
        comp_xlsx = export_comparative_retrieval(session, out / "comp.xlsx", ExportFormat.XLSX, shown_comp)
        t_comp_xlsx = (time.perf_counter() - t0) * 1000.0
        t0 = time.perf_counter()
        comp_csv = export_comparative_retrieval(session, out / "comp.csv", ExportFormat.CSV, shown_comp)
        t_comp_csv = (time.perf_counter() - t0) * 1000.0
        t0 = time.perf_counter()
        comp_md = export_comparative_retrieval(session, out / "comp.md", ExportFormat.MARKDOWN, shown_comp)
        t_comp_md = (time.perf_counter() - t0) * 1000.0
        assert isinstance(comp_xlsx, ComparativeExportSummary) and comp_xlsx.overlapping_documents == 1
        assert isinstance(comp_csv, ComparativeExportSummary) and comp_csv.exported_rows == comp_xlsx.exported_rows
        assert isinstance(comp_md, ComparativeExportSummary) and comp_md.exported_rows == comp_xlsx.exported_rows

        print(
            "\nA12.1 LARGE EXPORT TIMINGS (ms):"
            f" coded_quotations_xlsx={t_cq:.1f} ({cq_sum.codings} codings);"
            f" codebook_xlsx={t_cb:.1f} ({cb_sum.codes} codes);"
            f" retrieval_xlsx={t_ret:.1f} ({ret_sum.codings} codings);"
            f" memos_md={t_memo:.1f} ({memo_sum.memos} memos, {memo_sum.quotation_links} quo links);"
            f" kwic_xlsx={t_kwic_xlsx:.1f} kwic_csv={t_kwic_csv:.1f} kwic_md={t_kwic_md:.1f}"
            f" ({kwic_xlsx.exported_hits} hits);"
            f" comp_xlsx={t_comp_xlsx:.1f} comp_csv={t_comp_csv:.1f} comp_md={t_comp_md:.1f}"
            f" ({comp_xlsx.exported_rows} rows, overlap_docs={comp_xlsx.overlapping_documents})"
        )
    finally:
        session.close()


def test_a122_refi_qda_export_on_large_synthetic_project(
    project_copy: Path, tmp_path: Path, large_project: Any
) -> None:
    """Measure and structurally + XSD-validate REFI-QDA .qdpx export on the ~2.9 M code-point synthetic corpus."""
    opened = ProjectSession.open(project_copy)
    assert isinstance(opened, SessionOpened)
    session = opened.session
    out = tmp_path / "refi_large"
    out.mkdir()
    try:
        docs = list_documents(session)
        codes = code_hierarchy(session)
        first_doc_quos = quotations_by_document(session, docs[0].document_id)
        assert len(docs) == 3 and len(codes) >= 2 and len(first_doc_quos) >= 5

        # Add synthetic memos, groups, and attributes on the private copy to exercise full report + D7 counts
        m_proj = create_memo(session, "Memo proyecto grande REFI", "Notas generales.")
        m_linked = create_memo(session, "Memo vinculado grande REFI", "Evidencia en corpus grande.")
        link_memo(session, m_linked, MemoTarget.document(docs[0].document_id))
        link_memo(session, m_linked, MemoTarget.quotation(first_doc_quos[0].quotation_id))
        link_memo(session, m_linked, MemoTarget.code(codes[0].code_id))
        assert m_proj != m_linked

        g1 = create_document_group(session, "Grupo REFI Grande")
        set_group_members(session, g1, expected_members=(), members=[docs[0].document_id, docs[1].document_id])
        attr = create_attribute(session, "Lote", "text")
        set_document_attributes(session, docs[0].document_id, expected_values={}, changes={attr: "Grande"})

        target = out / "large_project.qdpx"
        t0 = time.perf_counter()
        summary = export_refi_qda(session, target)
        t_refi = (time.perf_counter() - t0) * 1000.0

        assert isinstance(summary, RefiExportSummary)
        r = summary.report
        assert r.documents == 3
        assert r.codes == len(codes)
        assert r.quotations > 5000
        assert r.codings > 5000
        assert r.notes == 2
        assert r.note_refs == 4  # 1 project memo + 1 doc + 1 quotation + 1 code
        assert (r.groups_omitted, r.group_memberships_omitted, r.attributes_omitted, r.attribute_values_omitted) == (
            1,
            2,
            1,
            1,
        )
        assert r.undetermined_cluster_quotations == ()

        t1 = time.perf_counter()
        parsed = validate_qdpx_structure(target.read_bytes())
        t_val = (time.perf_counter() - t1) * 1000.0
        assert len(parsed.sources) == 3
        assert sum(len(src.selections) for src in parsed.sources.values()) == r.quotations

        xsd = _resolve_xsd_path()
        assert xsd is not None
        t2 = time.perf_counter()
        ok, engine, err = validate_qde_against_xsd(parsed.qde_bytes, xsd, tmp_path)
        t_xsd = (time.perf_counter() - t2) * 1000.0
        assert ok, f"Large project project.qde failed XSD 1.0 ({engine}): {err}"

        print(
            "\nA12.2 LARGE REFI-QDA TIMINGS (ms):"
            f" export={t_refi:.1f} ({r.documents} docs, {r.quotations} quotations, {r.codings} codings,"
            f" {r.codes} codes, {len(r.split_cluster_quotations)} split,"
            f" {len(r.non_nfc_documents)} non_nfc, size={summary.size} B);"
            f" python_validate={t_val:.1f}; xsd_validate[{engine}]={t_xsd:.1f}"
        )
    finally:
        session.close()
