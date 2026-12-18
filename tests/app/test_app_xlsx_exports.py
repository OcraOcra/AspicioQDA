"""Application-level tests for XLSX tabular exports (Milestone A12 / A12.1; D1, D3, D8, D9).

Covers:
1. Project-wide coded quotations XLSX (``interchange.coded_quotations``): parity vs CSV & independent SQLite oracle,
   numeric integer columns, ``quotePrefix="1"`` without mutating XML text, UTF-16 32,767 truncation + ``Resumen``
   notice, reopen byte-equality, empty refusal, and destination/overwrite/backup guards.
2. Shown/filtered retrieval XLSX (``interchange.retrieval_export``): 3 sheets (``Resumen``, ``Citas mostradas``,
   ``Criterios de filtro``), unfiltered informational row, filtered parity vs CSV & independent SQLite oracle,
   non-codable category note, staleness refusal, empty refusal, and reopen byte-equality.
3. Codebook XLSX (``interchange.codebook``): 2 sheets (``Resumen``, ``Libro de c\u00f3digos``), parity vs CSV & SQLite
   oracle, formula protection, damaged hierarchy refusal, empty refusal, and reopen byte-equality.
"""

import hashlib
import io
import sqlite3
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Final

import pytest
from tests.app import test_app_codebook_export as cb_tests
from tests.app import test_app_exports as cq_tests
from tests.app import test_app_retrieval_export as ret_tests

from aspicioqda.app.commands import apply_code, create_code, create_quotation, import_text_document
from aspicioqda.app.comparative import retrieve_comparative
from aspicioqda.app.comparative_export import shown_comparison
from aspicioqda.app.groups import create_document_group, set_group_members
from aspicioqda.app.retrieval import retrieve_by_code
from aspicioqda.app.retrieval_export import shown_retrieval
from aspicioqda.app.search import search_documents
from aspicioqda.app.search_export import shown_search
from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.domain.comparative import ComparativeQuery, GroupComparison
from aspicioqda.domain.document_filter import AttributeCondition, DocumentFilter
from aspicioqda.domain.errors import ErrorCode, IntegrityError, StorageError, ValidationError
from aspicioqda.domain.retrieval_filter import EMPTY_RETRIEVAL_FILTER, RetrievalFilter
from aspicioqda.domain.search import SearchQuery
from aspicioqda.interchange.codebook import (
    CODEBOOK_COLUMNS,
    DIRECT_NOTE,
    NOT_REFI,
    ORDER_NOTE,
    CodebookSummary,
    EmptyCodebook,
    export_codebook,
)
from aspicioqda.interchange.coded_quotations import (
    CSV_COLUMNS,
    ExportFormat,
    ExportSummary,
    NothingToExport,
    export_coded_quotations,
)
from aspicioqda.interchange.comparative_export import ComparativeExportSummary, export_comparative_retrieval
from aspicioqda.interchange.retrieval_export import (
    FILTER_SHEET_COLUMNS,
    NOT_CODABLE_NOTE,
    RETRIEVAL_CSV_COLUMNS,
    NothingRetrieved,
    RetrievalExportSummary,
    export_retrieval,
)
from aspicioqda.interchange.search_export import SearchExportSummary, export_search_results
from aspicioqda.interchange.xlsx_writer import (
    MAX_EXCEL_CELL_UTF16,
    STYLE_HEADER,
    STYLE_INTEGER,
    STYLE_PROTECTED_TEXT,
    TRUNCATION_NOTICE,
    unescape_xstring,
    utf16_len,
)

type WriteSource = Callable[[str, bytes], Path]

MAIN_NS: Final = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL_NS: Final = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL_NS: Final = "http://schemas.openxmlformats.org/package/2006/relationships"


def _ns(tag: str, ns: str = MAIN_NS) -> str:
    return f"{{{ns}}}{tag}"


@dataclass(frozen=True)
class ParsedCell:
    ref: str
    cell_type: str
    style: int
    value: str | int


@dataclass(frozen=True)
class ParsedSheet:
    name: str
    headers: tuple[str, ...]
    rows: tuple[dict[str, str | int], ...]
    cells_by_row: tuple[dict[str, ParsedCell], ...]
    frozen_y_split: str | None
    auto_filter_ref: str | None


def parse_xlsx(data: bytes) -> dict[str, ParsedSheet]:
    """Parse an OOXML ``.xlsx`` archive using stdlib ``zipfile`` + ``ElementTree``, verifying XML well-formedness."""
    sheets: dict[str, ParsedSheet] = {}
    with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
        for info in zf.infolist():
            assert info.date_time == (1980, 1, 1, 0, 0, 0)
            ET.fromstring(zf.read(info.filename))

        wb = ET.fromstring(zf.read("xl/workbook.xml"))
        rels = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
        rid_to_target = {
            rel.attrib["Id"]: rel.attrib["Target"] for rel in rels.findall(_ns("Relationship", PKG_REL_NS))
        }
        for sheet_el in wb.findall(f".//{_ns('sheet')}"):
            name = sheet_el.attrib["name"]
            rid = sheet_el.attrib[f"{{{REL_NS}}}id"]
            target = "xl/" + rid_to_target[rid].lstrip("/")
            ws = ET.fromstring(zf.read(target))
            pane = ws.find(f".//{_ns('pane')}")
            frozen = pane.attrib.get("ySplit") if pane is not None else None
            af = ws.find(_ns("autoFilter"))
            af_ref = af.attrib.get("ref") if af is not None else None

            row_els = ws.findall(f".//{_ns('sheetData')}/{_ns('row')}")
            assert row_els, f"sheet {name} has no rows"

            def _read_row(row_el: ET.Element) -> list[ParsedCell]:
                out: list[ParsedCell] = []
                for c in row_el.findall(_ns("c")):
                    ctype = c.attrib.get("t", "")
                    style = int(c.attrib.get("s", "0"))
                    ref = c.attrib["r"]
                    val: str | int
                    if ctype == "n":
                        v = c.find(_ns("v"))
                        assert v is not None and v.text is not None
                        val = int(v.text)
                    else:
                        t = c.find(f"{_ns('is')}/{_ns('t')}")
                        val = unescape_xstring(t.text or "") if t is not None else ""
                    out.append(ParsedCell(ref, ctype, style, val))
                return out

            header_cells = _read_row(row_els[0])
            assert all(cell.style == STYLE_HEADER for cell in header_cells)
            headers = tuple(str(cell.value) for cell in header_cells)

            dict_rows: list[dict[str, str | int]] = []
            cell_rows: list[dict[str, ParsedCell]] = []
            for row_el in row_els[1:]:
                rcells = _read_row(row_el)
                assert len(rcells) == len(headers)
                dict_rows.append({h: cell.value for h, cell in zip(headers, rcells, strict=True)})
                cell_rows.append({h: cell for h, cell in zip(headers, rcells, strict=True)})

            sheets[name] = ParsedSheet(name, headers, tuple(dict_rows), tuple(cell_rows), frozen, af_ref)
    return sheets


# --- 1. Coded quotations XLSX ----------------------------------------------------------------------------------------


def test_coded_quotations_xlsx_parity_vs_csv_and_sqlite_oracle(
    session: ProjectSession, project_path: Path, write_source: WriteSource, tmp_path: Path
) -> None:
    cq_tests.build(session, write_source)
    csv_data = cq_tests.export(session, tmp_path, ExportFormat.CSV, "ref")
    csv_rows = cq_tests.csv_rows(csv_data)

    xlsx_path = tmp_path / "resultados.xlsx"
    summary = export_coded_quotations(session, xlsx_path, ExportFormat.XLSX)
    assert isinstance(summary, ExportSummary)
    xlsx_bytes = xlsx_path.read_bytes()
    assert summary.export_format is ExportFormat.XLSX
    assert summary.size == len(xlsx_bytes)
    assert summary.sha256 == hashlib.sha256(xlsx_bytes).hexdigest()
    assert summary.truncated_cells == 0
    assert summary.protected_cells == 2  # -Riesgo and =SUMA(...)

    wb = parse_xlsx(xlsx_bytes)
    assert list(wb) == ["Resumen", "Citas codificadas"]

    resumen = {str(r["Campo"]): r["Valor"] for r in wb["Resumen"].rows}
    assert resumen["Versi\u00f3n del formato"] == 1
    assert resumen["Documentos del proyecto"] == 2
    assert resumen["Citas codificadas (exportadas)"] == 3
    assert resumen["Citas sin codificar (no exportadas)"] == 1
    assert resumen["Codificaciones exportadas (una por cada c\u00f3digo aplicado a una cita)"] == 4
    assert "Aviso sobre truncamiento" not in resumen

    data_sheet = wb["Citas codificadas"]
    assert data_sheet.headers == CSV_COLUMNS
    assert data_sheet.frozen_y_split == "1"
    assert data_sheet.auto_filter_ref == "A1:V5"
    assert len(data_sheet.rows) == len(csv_rows) == 4

    # Independent SQLite oracle check on stored quotations
    conn = sqlite3.connect(f"file:{project_path.as_posix()}?mode=ro", uri=True)
    try:
        stored_q = {
            str(r[0]): (int(r[1]), int(r[2]), str(r[3]))
            for r in conn.execute("SELECT id, start_cp, end_cp, text_snapshot FROM quotation").fetchall()
        }
    finally:
        conn.close()

    for xrow, xcells, crow in zip(data_sheet.rows, data_sheet.cells_by_row, csv_rows, strict=True):
        # Integer columns are numeric t="n" s="4"
        for int_col in ("revision_numero", "inicio_cp", "fin_cp", "longitud_cp"):
            assert xcells[int_col].cell_type == "n"
            assert xcells[int_col].style == STYLE_INTEGER
            assert xrow[int_col] == int(crow[int_col])
        # All columns match unguarded CSV text verbatim (XLSX never prepends apostrophe)
        for col in CSV_COLUMNS:
            assert str(xrow[col]) == crow[col]
        # Formula-like cells carry quotePrefix style s="3" with unmutated payload
        for guarded_col in filter(None, str(xrow["celdas_protegidas"]).split(";")):
            assert xcells[guarded_col].style == STYLE_PROTECTED_TEXT
            assert not str(xrow[guarded_col]).startswith("'")
        start, end, snap = stored_q[str(xrow["cita_id"])]
        assert (xrow["inicio_cp"], xrow["fin_cp"], xrow["cita_texto"]) == (start, end, snap)


def test_coded_quotations_xlsx_truncates_overlong_cell_and_reports_honestly(
    session: ProjectSession, write_source: WriteSource, tmp_path: Path
) -> None:
    overlong = ("x" * (MAX_EXCEL_CELL_UTF16 - 1)) + "\U0001f600" + ("y" * 200)
    doc = import_text_document(session, write_source("largo.txt", overlong.encode("utf-8"))).document_id
    code = create_code(session, "Largo")
    q = create_quotation(session, doc, 0, len(overlong)).quotation_id
    apply_code(session, q, code)

    target = tmp_path / "truncado.xlsx"
    summary = export_coded_quotations(session, target, ExportFormat.XLSX)
    assert isinstance(summary, ExportSummary)
    assert summary.truncated_cells == 1

    wb = parse_xlsx(target.read_bytes())
    resumen = {str(r["Campo"]): r["Valor"] for r in wb["Resumen"].rows}
    assert resumen["Celdas truncadas (l\u00edmite de Excel: 32 767 unidades UTF-16)"] == 1
    assert resumen["Columnas con celdas truncadas (celdas_truncadas)"] == "cita_texto"
    assert resumen["Aviso sobre truncamiento"] == TRUNCATION_NOTICE

    cell_text = str(wb["Citas codificadas"].rows[0]["cita_texto"])
    assert utf16_len(cell_text) == MAX_EXCEL_CELL_UTF16 - 1
    assert cell_text == "x" * (MAX_EXCEL_CELL_UTF16 - 1)


def test_coded_quotations_xlsx_empty_overwrite_and_backup_folder_refused(
    session: ProjectSession, project_path: Path, write_source: WriteSource, tmp_path: Path
) -> None:
    doc = import_text_document(session, write_source("a.txt", b"hola mundo")).document_id
    q = create_quotation(session, doc, 0, 4).quotation_id
    empty_target = tmp_path / "vacio.xlsx"
    assert export_coded_quotations(session, empty_target, ExportFormat.XLSX) == NothingToExport(ExportFormat.XLSX, 1, 1)
    assert not empty_target.exists()

    code = create_code(session, "T")
    apply_code(session, q, code)

    existing = tmp_path / "ya.xlsx"
    existing.write_bytes(b"intacto")
    with pytest.raises(StorageError) as caught_exists:
        export_coded_quotations(session, existing, ExportFormat.XLSX)
    assert caught_exists.value.code is ErrorCode.ALREADY_EXISTS and existing.read_bytes() == b"intacto"

    backups_target = Path(f"{project_path}.backups") / "malo.xlsx"
    with pytest.raises(ValidationError) as caught_backup:
        export_coded_quotations(session, backups_target, ExportFormat.XLSX)
    assert caught_backup.value.code is ErrorCode.INVALID_FILE_NAME and not backups_target.exists()

    recovery_dir = Path(f"{project_path}.recovery")
    recovery_dir.mkdir(exist_ok=True)
    with pytest.raises(ValidationError) as caught_rec:
        export_coded_quotations(session, recovery_dir / "malo.xlsx", ExportFormat.XLSX)
    assert caught_rec.value.code is ErrorCode.INVALID_FILE_NAME


# --- 2. Shown / filtered retrieval XLSX ------------------------------------------------------------------------------


def test_retrieval_xlsx_unfiltered_and_filtered_parity_vs_csv_and_oracle(
    session: ProjectSession, project_path: Path, write_source: WriteSource, tmp_path: Path
) -> None:
    world = ret_tests.build_world(session, project_path, write_source)
    # Unfiltered with subcodes
    shown_plain = ret_tests.shown_for(world, "R", True)
    plain_csv = ret_tests.csv_rows(ret_tests.export(world, tmp_path, shown_plain, ExportFormat.CSV, "plain"))
    plain_xlsx_path = tmp_path / "plain.xlsx"
    plain_summary = export_retrieval(world.session, plain_xlsx_path, ExportFormat.XLSX, shown_plain)
    assert isinstance(plain_summary, RetrievalExportSummary) and not plain_summary.filtered

    wb_plain = parse_xlsx(plain_xlsx_path.read_bytes())
    assert list(wb_plain) == ["Resumen", "Citas mostradas", "Criterios de filtro"]
    assert wb_plain["Citas mostradas"].headers == RETRIEVAL_CSV_COLUMNS
    assert wb_plain["Criterios de filtro"].headers == FILTER_SHEET_COLUMNS
    assert wb_plain["Criterios de filtro"].rows == (
        {
            "Tipo": "Ninguno",
            "ID": "",
            "Nombre": "Sin filtro activo",
            "Tipo de atributo": "",
            "Valores aceptados": "",
            "Sin valor": "",
        },
    )
    assert len(wb_plain["Citas mostradas"].rows) == len(plain_csv)
    for xrow, xcells, crow in zip(
        wb_plain["Citas mostradas"].rows, wb_plain["Citas mostradas"].cells_by_row, plain_csv, strict=True
    ):
        assert xcells["profundidad_subcodigo"].cell_type == "n"
        assert xcells["profundidad_subcodigo"].style == STYLE_INTEGER
        for col in RETRIEVAL_CSV_COLUMNS:
            assert str(xrow[col]) == ret_tests.unprotect(crow, col)

    # Filtered by document + group + attribute (including Sin valor)
    criteria = RetrievalFilter.of(
        [world.docs["A"], world.docs["B"]],
        DocumentFilter.of(
            [world.groups["Norte"]],
            [AttributeCondition(world.sector, frozenset({"Salud"}), True)],
        ),
    )
    shown_flt = ret_tests.shown_for(world, "R", True, criteria)
    flt_csv = ret_tests.csv_rows(ret_tests.export(world, tmp_path, shown_flt, ExportFormat.CSV, "flt"))
    flt_xlsx_path = tmp_path / "flt.xlsx"
    flt_summary = export_retrieval(world.session, flt_xlsx_path, ExportFormat.XLSX, shown_flt)
    assert isinstance(flt_summary, RetrievalExportSummary) and flt_summary.filtered
    wb_flt = parse_xlsx(flt_xlsx_path.read_bytes())
    assert len(wb_flt["Citas mostradas"].rows) == len(flt_csv)
    filter_rows = wb_flt["Criterios de filtro"].rows
    assert [r["Tipo"] for r in filter_rows] == ["Documento", "Documento", "Grupo", "Atributo"]
    assert filter_rows[-1]["Valores aceptados"] == "Salud"
    assert filter_rows[-1]["Sin valor"] == "s\u00ed"

    # Non-codable category note
    apply_code(world.session, world.q["qb1"], world.codes["S"])
    cat_path = tmp_path / "cat.xlsx"
    export_retrieval(world.session, cat_path, ExportFormat.XLSX, ret_tests.shown_for(world, "Cat", True))
    cat_resumen = {str(r["Campo"]): r["Valor"] for r in parse_xlsx(cat_path.read_bytes())["Resumen"].rows}
    assert cat_resumen["Nota sobre categor\u00eda"] == NOT_CODABLE_NOTE


def test_retrieval_xlsx_staleness_empty_and_reopen_byte_equality(
    session: ProjectSession, project_path: Path, write_source: WriteSource, tmp_path: Path
) -> None:
    world = ret_tests.build_world(session, project_path, write_source)
    # Empty retrieval writes nothing
    empty_shown = ret_tests.shown_for(world, "S", True)
    empty_path = tmp_path / "vacio.xlsx"
    assert export_retrieval(world.session, empty_path, ExportFormat.XLSX, empty_shown) == NothingRetrieved(
        ExportFormat.XLSX, False
    )
    assert not empty_path.exists()

    # Staleness refusal writes nothing
    shown = ret_tests.shown_for(world, "R", True)
    stale = replace(shown, retrieval=replace(shown.retrieval, quotations=shown.retrieval.quotations[:-1]))
    stale_path = tmp_path / "stale.xlsx"
    with pytest.raises(ValidationError) as caught:
        export_retrieval(world.session, stale_path, ExportFormat.XLSX, stale)
    assert caught.value.detail == {"field": "retrieval_export", "reason": "retrieval_changed"}
    assert not stale_path.exists()

    # Byte-identical before close and after reopen
    before_path = tmp_path / "antes.xlsx"
    export_retrieval(world.session, before_path, ExportFormat.XLSX, shown)
    before_bytes = before_path.read_bytes()
    session.close()
    reopened = ProjectSession.open(project_path)
    assert isinstance(reopened, SessionOpened)
    try:
        after_path = tmp_path / "despues.xlsx"
        export_retrieval(reopened.session, after_path, ExportFormat.XLSX, shown)
        assert after_path.read_bytes() == before_bytes
    finally:
        reopened.session.close()


# --- 3. Codebook XLSX ------------------------------------------------------------------------------------------------


def test_codebook_xlsx_parity_vs_csv_oracle_and_reopen_equality(
    session: ProjectSession, project_path: Path, write_source: WriteSource, tmp_path: Path
) -> None:
    cb_tests.build(session, write_source)
    csv_rows = cb_tests.csv_rows(cb_tests.export(session, tmp_path, ExportFormat.CSV, "ref"))

    xlsx_path = tmp_path / "libro.xlsx"
    summary = export_codebook(session, xlsx_path, ExportFormat.XLSX)
    assert isinstance(summary, CodebookSummary)
    assert summary.export_format is ExportFormat.XLSX
    assert summary.protected_cells == 5  # =Riesgo (+its delimiter description), +Total, @mencion, \tTabulado
    assert summary.truncated_cells == 0

    xlsx_bytes = xlsx_path.read_bytes()
    wb = parse_xlsx(xlsx_bytes)
    assert list(wb) == ["Resumen", "Libro de c\u00f3digos"]
    resumen = {str(r["Campo"]): r["Valor"] for r in wb["Resumen"].rows}
    assert resumen["Nota de formato"] == NOT_REFI
    assert resumen["Orden"] == ORDER_NOTE
    assert resumen["Codificaciones directas"] == DIRECT_NOTE
    assert resumen["C\u00f3digos"] == len(csv_rows)

    sheet = wb["Libro de c\u00f3digos"]
    assert sheet.headers == CODEBOOK_COLUMNS
    assert len(sheet.rows) == len(csv_rows)
    for xrow, xcells, crow in zip(sheet.rows, sheet.cells_by_row, csv_rows, strict=True):
        for int_col in ("nivel", "subcodigos_directos", "codificaciones_directas"):
            assert xcells[int_col].cell_type == "n" and xcells[int_col].style == STYLE_INTEGER
            assert xrow[int_col] == int(crow[int_col])
        for col in CODEBOOK_COLUMNS:
            assert str(xrow[col]) == crow[col]
        for guarded in filter(None, str(xrow["celdas_protegidas"]).split(";")):
            assert xcells[guarded].style == STYLE_PROTECTED_TEXT

    # Reopen byte equality
    session.close()
    reopened = ProjectSession.open(project_path)
    assert isinstance(reopened, SessionOpened)
    try:
        after_path = tmp_path / "libro_reopen.xlsx"
        export_codebook(reopened.session, after_path, ExportFormat.XLSX)
        assert after_path.read_bytes() == xlsx_bytes
    finally:
        reopened.session.close()


def test_codebook_xlsx_empty_and_damaged_hierarchy_refused(
    session: ProjectSession, project_path: Path, write_source: WriteSource, tmp_path: Path
) -> None:
    empty_path = tmp_path / "vacio.xlsx"
    assert export_codebook(session, empty_path, ExportFormat.XLSX) == EmptyCodebook(ExportFormat.XLSX)
    assert not empty_path.exists()

    codes = cb_tests.build(session, write_source)
    raw = sqlite3.connect(project_path, isolation_level=None)
    try:
        raw.execute("UPDATE code SET parent_id = ? WHERE id = ?", (codes["sub"], codes["cat"]))
    finally:
        raw.close()
    bad_path = tmp_path / "roto.xlsx"
    with pytest.raises(IntegrityError) as caught:
        export_codebook(session, bad_path, ExportFormat.XLSX)
    assert caught.value.code is ErrorCode.INVALID_STORED_RECORD
    assert caught.value.detail["reason"] == "code_hierarchy"
    assert not bad_path.exists()


# --- 4. Resumen self-reported protection & truncation parity across all 5 XLSX exporters ----------------------------


def test_resumen_self_reported_protection_and_truncation_parity_across_all_xlsx_exporters(
    tmp_path: Path, write_source: WriteSource
) -> None:
    """When user metadata placed on ``Resumen`` itself starts with a formula character or exceeds 32,767 UTF-16 units,
    ``Resumen`` counts its own protected/truncated cells and emits ``TRUNCATION_NOTICE`` in strict parity with the
    returned summary DTO across all 5 XLSX exporters."""
    overlong_desc = "p" * (MAX_EXCEL_CELL_UTF16 + 20)
    proj_path = tmp_path / "proj" / "meta.aspicio"
    proj_path.parent.mkdir()
    created = ProjectSession.create(proj_path, project_name="=ProyectoFormula", author_name="Autora")
    assert isinstance(created, SessionOpened)
    created.session.close()
    raw = sqlite3.connect(proj_path, isolation_level=None)
    try:
        raw.execute("UPDATE project_info SET description = ?", (overlong_desc,))
    finally:
        raw.close()
    opened = ProjectSession.open(proj_path)
    assert isinstance(opened, SessionOpened)
    with opened.session as sess:
        d1 = import_text_document(sess, write_source("d1.txt", b"Texto con =clave aqui\n")).document_id
        d2 = import_text_document(sess, write_source("d2.txt", b"Otro texto normal\n")).document_id
        code = create_code(sess, "=Tema")
        q1 = create_quotation(sess, d1, 0, 5).quotation_id
        apply_code(sess, q1, code)
        g1 = create_document_group(sess, "G1")
        g2 = create_document_group(sess, "G2")
        set_group_members(sess, g1, expected_members=(), members=[d1])
        set_group_members(sess, g2, expected_members=(), members=[d2])

        # 1. Coded quotations XLSX (Resumen has "=ProyectoFormula" + overlong_desc; data has "=Tema")
        cq_path = tmp_path / "cq.xlsx"
        cq_sum = export_coded_quotations(sess, cq_path, ExportFormat.XLSX)
        assert isinstance(cq_sum, ExportSummary)

        # 2. Codebook XLSX
        cb_path = tmp_path / "cb.xlsx"
        cb_sum = export_codebook(sess, cb_path, ExportFormat.XLSX)
        assert isinstance(cb_sum, CodebookSummary)

        # 3. Retrieval XLSX (Resumen has "=ProyectoFormula", "=Tema", overlong_desc)
        ret_path = tmp_path / "ret.xlsx"
        ret_shown = shown_retrieval(retrieve_by_code(sess, code, False), EMPTY_RETRIEVAL_FILTER, False)
        ret_sum = export_retrieval(sess, ret_path, ExportFormat.XLSX, ret_shown)
        assert isinstance(ret_sum, RetrievalExportSummary)

        # 4. KWIC Search XLSX (Resumen has "=ProyectoFormula", "=clave", overlong_desc)
        kwic_path = tmp_path / "kwic.xlsx"
        kwic_shown = shown_search(search_documents(sess, SearchQuery("=clave")))
        kwic_sum = export_search_results(sess, kwic_path, ExportFormat.XLSX, kwic_shown)
        assert isinstance(kwic_sum, SearchExportSummary)

        # 5. Comparative XLSX (Resumen has "=ProyectoFormula", "=Tema", overlong_desc)
        comp_path = tmp_path / "comp.xlsx"
        comp_shown = shown_comparison(
            retrieve_comparative(sess, ComparativeQuery(code, False, GroupComparison((g1, g2))))
        )
        comp_sum = export_comparative_retrieval(sess, comp_path, ExportFormat.XLSX, comp_shown)
        assert isinstance(comp_sum, ComparativeExportSummary)

        for path, summary in (
            (cq_path, cq_sum),
            (cb_path, cb_sum),
            (ret_path, ret_sum),
            (kwic_path, kwic_sum),
            (comp_path, comp_sum),
        ):
            wb = parse_xlsx(path.read_bytes())
            resumen = {str(r["Campo"]): r["Valor"] for r in wb["Resumen"].rows}
            assert summary.protected_cells >= 2
            assert summary.truncated_cells == 1
            assert resumen["Celdas protegidas contra f\u00f3rmulas"] == summary.protected_cells
            assert resumen["Celdas truncadas (l\u00edmite de Excel: 32 767 unidades UTF-16)"] == summary.truncated_cells
            assert resumen["Columnas con celdas truncadas (celdas_truncadas)"] == "Valor"
            assert resumen["Aviso sobre truncamiento"] == TRUNCATION_NOTICE
