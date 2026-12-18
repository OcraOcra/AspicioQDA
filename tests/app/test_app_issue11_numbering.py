"""Issue #11: deterministic display numbering and human references in CSV exports (schema unchanged)."""

from __future__ import annotations

import csv
import io
from pathlib import Path

from aspicioqda.app import commands, groups, queries
from aspicioqda.app.comparative import retrieve_comparative
from aspicioqda.app.comparative_export import shown_comparison
from aspicioqda.app.retrieval import retrieve_by_code
from aspicioqda.app.retrieval_export import shown_retrieval
from aspicioqda.app.search import search_documents
from aspicioqda.app.search_export import shown_search
from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.domain.comparative import ComparativeQuery, GroupComparison
from aspicioqda.domain.retrieval_filter import EMPTY_RETRIEVAL_FILTER
from aspicioqda.domain.search import SearchQuery
from aspicioqda.interchange.coded_quotations import ExportFormat, export_coded_quotations
from aspicioqda.interchange.comparative_export import export_comparative_retrieval
from aspicioqda.interchange.retrieval_export import export_retrieval
from aspicioqda.interchange.search_export import export_search_results

TEXT_A = "Antes tema cero.\nAlfa tema uno.\nBeta tema dos.\n"
TEXT_B = "Gamma tema tres.\n"


def _rows(path: Path) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(path.read_text(encoding="utf-8"), newline="")))


def test_display_numbers_are_derived_from_existing_order_and_exported_as_references(tmp_path: Path) -> None:
    path = tmp_path / "numbering.aspicio"
    source_a = tmp_path / "a.txt"
    source_b = tmp_path / "b.txt"
    source_a.write_text(TEXT_A, encoding="utf-8")
    source_b.write_text(TEXT_B, encoding="utf-8")
    created = ProjectSession.create(path, project_name="Numeraci\u00f3n", author_name="Investigadora")
    assert isinstance(created, SessionOpened)
    with created.session as session:
        doc_a = commands.import_text_document(session, source_a, name="Doc A").document_id
        doc_b = commands.import_text_document(session, source_b, name="Doc B").document_id
        code = commands.create_code(session, "Tema", color="#225588")
        q_a0 = commands.create_quotation(
            session, doc_a, TEXT_A.index("Antes"), TEXT_A.index("cero.") + len("cero.")
        ).quotation_id
        q_a1 = commands.create_quotation(
            session, doc_a, TEXT_A.index("Alfa"), TEXT_A.index("uno.") + len("uno.")
        ).quotation_id
        q_b1 = commands.create_quotation(
            session, doc_b, TEXT_B.index("Gamma"), TEXT_B.index("tres.") + len("tres.")
        ).quotation_id
        commands.apply_code(session, q_a1, code)
        commands.apply_code(session, q_b1, code)
        group_a = groups.create_document_group(session, "Grupo A")
        group_b = groups.create_document_group(session, "Grupo B")
        groups.set_group_members(session, group_a, expected_members=(), members=(doc_a,))
        groups.set_group_members(session, group_b, expected_members=(), members=(doc_b,))

        doc_a_views = queries.quotations_by_document(session, doc_a)
        assert [(view.document_number, view.quotation_number) for view in doc_a_views] == [(1, 1), (1, 2)]
        assert [view.quotation_id for view in doc_a_views] == [q_a0, q_a1]

        coded_views = queries.coded_quotations(session, code)
        assert [(view.document_number, view.quotation_number) for view in coded_views] == [(1, 2), (2, 1)]
        retrieved = retrieve_by_code(session, code, False)
        assert [(item.view.document_number, item.view.quotation_number) for item in retrieved.quotations] == [
            (1, 2),
            (2, 1),
        ]

        query = ComparativeQuery(code, False, GroupComparison((group_a, group_b)))
        comparison = retrieve_comparative(session, query)
        assert [
            [(item.view.document_number, item.view.quotation_number) for item in sl.retrieval.quotations]
            for sl in comparison.slices
        ] == [[(1, 2)], [(2, 1)]]

        search = search_documents(session, SearchQuery("tema"))
        assert [(hit.document_number, hit.hit_number) for hit in search.hits] == [(1, 1), (1, 2), (1, 3), (2, 1)]

        coded_path = tmp_path / "coded.csv"
        export_coded_quotations(session, coded_path, ExportFormat.CSV)
        assert [(row["cita_id"], row["cita_referencia"]) for row in _rows(coded_path)] == [
            (str(q_a1), "1:2"),
            (str(q_b1), "2:1"),
        ]

        retrieval_path = tmp_path / "retrieval.csv"
        shown_ret = shown_retrieval(retrieved, EMPTY_RETRIEVAL_FILTER, False)
        export_retrieval(session, retrieval_path, ExportFormat.CSV, shown_ret)
        assert [(row["cita_id"], row["cita_referencia"]) for row in _rows(retrieval_path)] == [
            (str(q_a1), "1:2"),
            (str(q_b1), "2:1"),
        ]

        comparative_path = tmp_path / "comparative.csv"
        export_comparative_retrieval(session, comparative_path, ExportFormat.CSV, shown_comparison(comparison))
        assert [(row["cita_id"], row["cita_referencia"]) for row in _rows(comparative_path)] == [
            (str(q_a1), "1:2"),
            (str(q_b1), "2:1"),
        ]

        search_path = tmp_path / "search.csv"
        export_search_results(session, search_path, ExportFormat.CSV, shown_search(search))
        assert [row["cita_referencia"] for row in _rows(search_path)] == ["1:1", "1:2", "1:3", "2:1"]
        assert {row["documento_id"] for row in _rows(search_path)} == {doc_a, doc_b}
