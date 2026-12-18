"""Application-level tests for Comparative Retrieval export (Milestone A12 / A12.1; D2)."""

import csv
import io
import sqlite3
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest
from tests.app.test_app_comparative import comparative_oracle
from tests.app.test_app_xlsx_exports import parse_xlsx

from aspicioqda.app.attributes import create_attribute, set_document_attributes
from aspicioqda.app.commands import apply_code, create_code, create_quotation, import_text_document
from aspicioqda.app.comparative import retrieve_comparative
from aspicioqda.app.comparative_export import shown_comparison
from aspicioqda.app.groups import create_document_group, set_group_members
from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.domain.attribute_values import AttributeType
from aspicioqda.domain.comparative import (
    AttributeComparison,
    AttributeSliceSpec,
    ComparativeQuery,
    GroupComparison,
)
from aspicioqda.domain.errors import ErrorCode, IntegrityError, StorageError, ValidationError
from aspicioqda.interchange.coded_quotations import FORMULA_GUARD, ExportFormat
from aspicioqda.interchange.comparative_export import (
    COMPARATIVE_CSV_COLUMNS,
    COMPARATIVE_SLICE_COLUMNS,
    ComparativeExportSummary,
    NothingToExportComparison,
    export_comparative_retrieval,
)
from aspicioqda.interchange.xlsx_writer import STYLE_INTEGER, STYLE_PROTECTED_TEXT

type WriteSource = Callable[[str, bytes], Path]

TWENTY_EIGHT = "1234567890123456789012345678"


def _unprotect(row: dict[str, str]) -> dict[str, str]:
    out = dict(row)
    for col in filter(None, out["celdas_protegidas"].split(";")):
        assert out[col].startswith(FORMULA_GUARD)
        out[col] = out[col][len(FORMULA_GUARD) :]
    return out


def test_group_comparison_overlap_transparency_and_oracle_parity(
    session: ProjectSession, project_path: Path, write_source: WriteSource, tmp_path: Path
) -> None:
    d1 = import_text_document(session, write_source("d1.txt", b"=Uno dos tres cuatro\n"), name="Doc1").document_id
    d2 = import_text_document(session, write_source("d2.txt", b"Cinco seis siete ocho\n"), name="Doc2").document_id
    d3 = import_text_document(session, write_source("d3.txt", b"Nueve diez once doce\n"), name="Doc3").document_id

    g_a = create_document_group(session, "=Grupo A")
    g_b = create_document_group(session, "Grupo B")
    g_empty = create_document_group(session, "Grupo Vacio")
    # d2 belongs to BOTH g_a and g_b -> overlapping document & quotation!
    set_group_members(session, g_a, expected_members=(), members=[d1, d2])
    set_group_members(session, g_b, expected_members=(), members=[d2, d3])

    root = create_code(session, "Tema")
    sub = create_code(session, "Subtema", parent_id=root)
    q1 = create_quotation(session, d1, 0, 8).quotation_id  # "=Uno dos"
    q2 = create_quotation(session, d2, 0, 10).quotation_id  # overlapping in g_a and g_b!
    q3 = create_quotation(session, d3, 0, 10).quotation_id
    apply_code(session, q1, root)
    apply_code(session, q2, root)
    apply_code(session, q2, sub)
    apply_code(session, q3, sub)

    # Deliberate non-alphabetical user slice order: B, Empty, A
    query = ComparativeQuery(root, True, GroupComparison((g_b, g_empty, g_a)))
    result = retrieve_comparative(session, query)
    oracle = comparative_oracle(project_path, root, True, group_ids=(g_b, g_empty, g_a))
    assert result.union_distinct_quotations == oracle.union_distinct_quotations == 3
    assert result.sum_slice_quotations == oracle.sum_slice_quotations == 4
    assert result.overlapping_documents == oracle.overlapping_documents == 1
    assert result.overlapping_quotations == oracle.overlapping_quotations == 1

    shown = shown_comparison(result)
    xlsx_path = tmp_path / "comp.xlsx"
    csv_path = tmp_path / "comp.csv"
    md_path = tmp_path / "comp.md"
    s_xlsx = export_comparative_retrieval(session, xlsx_path, ExportFormat.XLSX, shown)
    s_csv = export_comparative_retrieval(session, csv_path, ExportFormat.CSV, shown)
    s_md = export_comparative_retrieval(session, md_path, ExportFormat.MARKDOWN, shown)

    for summary in (s_xlsx, s_csv, s_md):
        assert isinstance(summary, ComparativeExportSummary)
        assert summary.slices == 3
        assert summary.union_distinct_quotations == 3
        assert summary.sum_slice_quotations == 4
        assert summary.overlapping_documents == 1
        assert summary.overlapping_quotations == 1
        # Slice 1 (g_b): q2(2) + q3(1) = 3; Slice 2 (empty): 0; Slice 3 (g_a): q1(1) + q2(2) = 3 -> 6 rows
        assert summary.exported_rows == 6

    # XLSX structure: Resumen, Segmentos (11 cols), Citas por segmento (31 cols)
    wb = parse_xlsx(xlsx_path.read_bytes())
    assert list(wb) == ["Resumen", "Segmentos", "Citas por segmento"]
    slices_sheet = wb["Segmentos"]
    assert slices_sheet.headers == COMPARATIVE_SLICE_COLUMNS
    assert len(COMPARATIVE_SLICE_COLUMNS) == 11
    assert len(slices_sheet.rows) == 3
    # User slice order 1..3 preserved, including empty slice 2!
    assert [r["segmento_indice"] for r in slices_sheet.rows] == [1, 2, 3]
    assert [r["segmento_etiqueta"] for r in slices_sheet.rows] == ["Grupo B", "Grupo Vacio", "=Grupo A"]
    assert [r["citas_en_segmento"] for r in slices_sheet.rows] == [2, 0, 2]
    assert [r["codificaciones_coincidentes"] for r in slices_sheet.rows] == [3, 0, 3]
    assert slices_sheet.cells_by_row[2]["segmento_etiqueta"].style == STYLE_PROTECTED_TEXT

    detail_sheet = wb["Citas por segmento"]
    assert detail_sheet.headers == COMPARATIVE_CSV_COLUMNS
    assert len(COMPARATIVE_CSV_COLUMNS) == 32
    assert COMPARATIVE_CSV_COLUMNS[-6:] == (
        "coincidencia",
        "profundidad_subcodigo",
        "ruta_codigo",
        "codigo_seleccionado_id",
        "incluye_subcodigos",
        "cita_referencia",
    )
    assert len(detail_sheet.rows) == 6
    # Overlapping quotation q2 appears in BOTH slice 1 and slice 3 (zero silent deduplication!)
    q2_slices = [r["segmento_indice"] for r in detail_sheet.rows if r["cita_id"] == q2]
    assert q2_slices == [1, 1, 3, 3]

    # CSV parity vs XLSX
    csv_bytes = csv_path.read_bytes()
    assert not csv_bytes.startswith(b"\xef\xbb\xbf") and csv_bytes.endswith(b"\r\n")
    raw_csv = list(csv.DictReader(io.StringIO(csv_bytes.decode("utf-8"), newline="")))
    assert tuple(raw_csv[0]) == COMPARATIVE_CSV_COLUMNS
    assert len(raw_csv) == 6
    for xrow, xcells, raw_crow in zip(detail_sheet.rows, detail_sheet.cells_by_row, raw_csv, strict=True):
        crow = _unprotect(raw_crow)
        for int_col in (
            "segmento_indice",
            "revision_numero",
            "inicio_cp",
            "fin_cp",
            "longitud_cp",
            "profundidad_subcodigo",
        ):
            assert xcells[int_col].cell_type == "n" and xcells[int_col].style == STYLE_INTEGER
        for col in COMPARATIVE_CSV_COLUMNS:
            assert str(xrow[col]) == crow[col]

    # Markdown: overlap notice, summary table with all 3 slices, empty slice explicit text, zero user text in headings
    md = md_path.read_bytes().decode("utf-8")
    assert "\r" not in md and not md.startswith("\ufeff")
    assert "sin deduplicaci\u00f3n silenciosa" in md
    assert "## Segmento 1 de 3" in md and "## Segmento 2 de 3" in md and "## Segmento 3 de 3" in md
    assert "Sin citas en este segmento." in md
    headings = [line for line in md.split("\n") if line.startswith("#")]
    assert all("Grupo" not in h and "Tema" not in h and "Doc1" not in h for h in headings)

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
            export_comparative_retrieval(reopened.session, reopen_path, fmt, shown)
            assert reopen_path.read_bytes() == expected_bytes
    finally:
        reopened.session.close()


def test_attribute_comparison_28_digit_number_and_explicit_sin_valor(
    session: ProjectSession, project_path: Path, write_source: WriteSource, tmp_path: Path
) -> None:
    d1 = import_text_document(session, write_source("d1.txt", b"Alfa beta gamma\n")).document_id
    d2 = import_text_document(session, write_source("d2.txt", b"Delta epsilon\n")).document_id
    d3 = import_text_document(session, write_source("d3.txt", b"Zeta eta theta\n")).document_id

    num_attr = create_attribute(session, "Cifra", AttributeType.NUMBER)
    set_document_attributes(session, d1, expected_values={}, changes={num_attr: TWENTY_EIGHT})
    set_document_attributes(session, d2, expected_values={}, changes={num_attr: "-0.25"})
    # d3 intentionally has NO value (Sin valor)

    code = create_code(session, "C")
    for d in (d1, d2, d3):
        apply_code(session, create_quotation(session, d, 0, 4).quotation_id, code)

    query = ComparativeQuery(
        code,
        False,
        AttributeComparison(
            num_attr,
            (AttributeSliceSpec(TWENTY_EIGHT), AttributeSliceSpec("-0.25"), AttributeSliceSpec(None)),
        ),
    )
    shown = shown_comparison(retrieve_comparative(session, query))
    xlsx_path = tmp_path / "attr.xlsx"
    export_comparative_retrieval(session, xlsx_path, ExportFormat.XLSX, shown)
    wb = parse_xlsx(xlsx_path.read_bytes())

    # 28-digit canonical number kept verbatim as inlineStr (never rounded to IEEE-754 double!)
    detail = wb["Citas por segmento"]
    assert detail.rows[0]["segmento_valor"] == TWENTY_EIGHT
    assert detail.cells_by_row[0]["segmento_valor"].cell_type == "inlineStr"
    # "-0.25" starts with "-": protected via quotePrefix="1" without mutating text!
    assert detail.rows[1]["segmento_valor"] == "-0.25"
    assert detail.cells_by_row[1]["segmento_valor"].style == STYLE_PROTECTED_TEXT
    assert "segmento_valor" in str(detail.rows[1]["celdas_protegidas"]).split(";")
    # Explicit Sin valor slice
    assert detail.rows[2]["segmento_valor"] == ""
    assert detail.rows[2]["segmento_sin_valor"] == "si"
    assert wb["Segmentos"].rows[2]["segmento_etiqueta"] == "Sin valor"
    assert wb["Segmentos"].rows[2]["segmento_sin_valor"] == "si"


def test_comparative_export_empty_stale_tampered_and_guards(
    session: ProjectSession, project_path: Path, write_source: WriteSource, tmp_path: Path
) -> None:
    d1 = import_text_document(session, write_source("d1.txt", b"Alfa beta\n")).document_id
    d2 = import_text_document(session, write_source("d2.txt", b"Gamma delta\n")).document_id
    g1 = create_document_group(session, "G1")
    g2 = create_document_group(session, "G2")
    set_group_members(session, g1, expected_members=(), members=[d1])
    set_group_members(session, g2, expected_members=(), members=[d2])
    code = create_code(session, "Tema")

    query = ComparativeQuery(code, False, GroupComparison((g1, g2)))

    # Empty comparison writes nothing
    empty_shown = shown_comparison(retrieve_comparative(session, query))
    empty_path = tmp_path / "vacio.xlsx"
    assert export_comparative_retrieval(session, empty_path, ExportFormat.XLSX, empty_shown) == (
        NothingToExportComparison(ExportFormat.XLSX, 2)
    )
    assert not empty_path.exists()

    # Add coding, capture shown, then mutate to make it stale
    q1 = create_quotation(session, d1, 0, 4).quotation_id
    apply_code(session, q1, code)
    shown = shown_comparison(retrieve_comparative(session, query))

    # Unsupported format refused
    with pytest.raises(ValidationError) as fmt_err:
        export_comparative_retrieval(session, tmp_path / "no.txt", ExportFormat.TEXT, shown)
    assert fmt_err.value.detail == {"field": "export_format", "reason": "unsupported_format"}

    # Mutate group membership -> staleness refusal
    q2 = create_quotation(session, d2, 0, 5).quotation_id
    apply_code(session, q2, code)
    stale_path = tmp_path / "stale.csv"
    with pytest.raises(ValidationError) as stale_err:
        export_comparative_retrieval(session, stale_path, ExportFormat.CSV, shown)
    assert stale_err.value.detail == {"field": "comparative_export", "reason": "comparison_changed"}
    assert not stale_path.exists()

    # Fresh shown + forged result field -> staleness refusal
    fresh = shown_comparison(retrieve_comparative(session, query))
    forged = replace(fresh, result=replace(fresh.result, union_distinct_quotations=99))
    with pytest.raises(ValidationError) as forged_err:
        export_comparative_retrieval(session, tmp_path / "forged.csv", ExportFormat.CSV, forged)
    assert forged_err.value.detail == {"field": "comparative_export", "reason": "comparison_changed"}

    # Overwrite and backup folder refused
    existing = tmp_path / "ya.csv"
    existing.write_bytes(b"intacto")
    with pytest.raises(StorageError) as ex_err:
        export_comparative_retrieval(session, existing, ExportFormat.CSV, fresh)
    assert ex_err.value.code is ErrorCode.ALREADY_EXISTS and existing.read_bytes() == b"intacto"

    backup_dir = Path(f"{project_path}.backups")
    backup_dir.mkdir(exist_ok=True)
    with pytest.raises(ValidationError) as bk_err:
        export_comparative_retrieval(session, backup_dir / "mal.xlsx", ExportFormat.XLSX, fresh)
    assert bk_err.value.code is ErrorCode.INVALID_FILE_NAME

    # Tampered quotation snapshot fails closed with IntegrityError (snapshot mismatch)
    raw = sqlite3.connect(project_path, isolation_level=None)
    try:
        raw.execute("UPDATE quotation SET text_snapshot = 'XXXX' WHERE id = ?", (q1,))
    finally:
        raw.close()
    # Re-fetch fresh shown so staleness passes and integrity check catches the tampered snapshot!
    tampered_shown = shown_comparison(retrieve_comparative(session, query))
    with pytest.raises(IntegrityError) as int_err:
        export_comparative_retrieval(session, tmp_path / "tampered.xlsx", ExportFormat.XLSX, tampered_shown)
    assert int_err.value.code is ErrorCode.SNAPSHOT_MISMATCH
    assert not (tmp_path / "tampered.xlsx").exists()
