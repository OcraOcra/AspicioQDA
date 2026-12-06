"""Unit tests for the pure-stdlib deterministic OOXML XLSX writer (Milestone A12 / A12.1; D1, D8, D9)."""

import io
import xml.etree.ElementTree as ET
import zipfile
from typing import Final

import pytest

from aspicioqda.interchange import coded_quotations
from aspicioqda.interchange.xlsx_writer import (
    FORMULA_STARTS,
    MAX_EXCEL_CELL_UTF16,
    STYLE_HEADER,
    STYLE_INTEGER,
    STYLE_PROTECTED_TEXT,
    STYLE_TEXT,
    TRUNCATION_NOTICE,
    XlsxSheet,
    col_letter,
    escape_xstring,
    finalize_workbook_with_summary,
    prepare_tabular_sheet,
    sanitize_sheet_name,
    truncate_excel_text,
    unescape_xstring,
    unique_sheet_names,
    utf16_len,
    write_prepared_workbook,
    write_xlsx_workbook,
)

MAIN_NS: Final = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL_NS: Final = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL_NS: Final = "http://schemas.openxmlformats.org/package/2006/relationships"
CT_NS: Final = "http://schemas.openxmlformats.org/package/2006/content-types"


def _ns(tag: str, ns: str = MAIN_NS) -> str:
    return f"{{{ns}}}{tag}"


def test_formula_starts_matches_csv_contract() -> None:
    assert FORMULA_STARTS == coded_quotations.FORMULA_STARTS


def test_col_letter_boundaries() -> None:
    assert col_letter(1) == "A"
    assert col_letter(26) == "Z"
    assert col_letter(27) == "AA"
    assert col_letter(28) == "AB"
    assert col_letter(52) == "AZ"
    assert col_letter(53) == "BA"
    assert col_letter(702) == "ZZ"
    assert col_letter(703) == "AAA"
    with pytest.raises(ValueError):
        col_letter(0)


def test_zip_layout_determinism_and_xml_well_formedness() -> None:
    sheet1 = XlsxSheet(
        name="Resumen",
        headers=("Campo", "Valor"),
        rows=(("Proyecto", "Estudio \u00e9pico"), ("Total", 42)),
        auto_filter=False,
    )
    sheet2 = XlsxSheet(
        name="Datos",
        headers=("id", "texto", "n", "celdas_protegidas"),
        rows=(
            ("1", "  con espacios\ny salto\t\u00a0 ", 7, ""),
            ("2", "=SUMA(A1:A2)", 0, ""),
        ),
        protected_columns=frozenset({"texto"}),
        auto_filter=True,
        freeze_header=True,
    )
    res_a = write_xlsx_workbook((sheet1, sheet2))
    res_b = write_xlsx_workbook((sheet1, sheet2))
    assert res_a.data == res_b.data
    assert res_a.protected_cells == 1
    assert res_a.truncated_cells == 0
    assert res_a.escaped_controls == 0

    with zipfile.ZipFile(io.BytesIO(res_a.data), "r") as zf:
        names = zf.namelist()
        assert names == [
            "[Content_Types].xml",
            "_rels/.rels",
            "xl/workbook.xml",
            "xl/_rels/workbook.xml.rels",
            "xl/styles.xml",
            "xl/worksheets/sheet1.xml",
            "xl/worksheets/sheet2.xml",
        ]
        assert not any(name.startswith("docProps/") for name in names)
        for info in zf.infolist():
            assert info.date_time == (1980, 1, 1, 0, 0, 0)
            assert info.compress_type == zipfile.ZIP_DEFLATED
            assert info.external_attr == (0o644 << 16)
            # Every member must be well-formed XML
            ET.fromstring(zf.read(info.filename))

        # Verify styles.xml carries quotePrefix="1" on style s="3" and bold on s="1"
        styles = ET.fromstring(zf.read("xl/styles.xml"))
        xfs = styles.findall(f".//{_ns('cellXfs')}/{_ns('xf')}")
        assert len(xfs) == 5
        assert xfs[STYLE_HEADER].attrib.get("fontId") == "1"
        assert xfs[STYLE_PROTECTED_TEXT].attrib.get("quotePrefix") == "1"
        assert xfs[STYLE_TEXT].attrib.get("quotePrefix") is None
        assert xfs[STYLE_INTEGER].attrib.get("numFmtId") == "1"

        # Verify sheet2 frozen header, autoFilter, cell types, styles, and preserved whitespace
        ws2 = ET.fromstring(zf.read("xl/worksheets/sheet2.xml"))
        pane = ws2.find(f".//{_ns('pane')}")
        assert pane is not None
        assert pane.attrib["ySplit"] == "1" and pane.attrib["state"] == "frozen"
        af = ws2.find(_ns("autoFilter"))
        assert af is not None and af.attrib["ref"] == "A1:D3"

        cells = {c.attrib["r"]: c for c in ws2.findall(f".//{_ns('c')}")}
        assert cells["A1"].attrib["s"] == str(STYLE_HEADER)
        assert cells["B2"].attrib["t"] == "inlineStr" and cells["B2"].attrib["s"] == str(STYLE_TEXT)
        t_b2 = cells["B2"].find(f"{_ns('is')}/{_ns('t')}")
        assert t_b2 is not None and t_b2.text == "  con espacios\ny salto\t\u00a0 "
        assert cells["C2"].attrib["t"] == "n" and cells["C2"].attrib["s"] == str(STYLE_INTEGER)
        v_c2 = cells["C2"].find(_ns("v"))
        assert v_c2 is not None and v_c2.text == "7"

        # Formula cell keeps unmutated XML payload and gets quotePrefix style s="3"
        assert cells["B3"].attrib["t"] == "inlineStr" and cells["B3"].attrib["s"] == str(STYLE_PROTECTED_TEXT)
        t_b3 = cells["B3"].find(f"{_ns('is')}/{_ns('t')}")
        assert t_b3 is not None and t_b3.text == "=SUMA(A1:A2)"
        t_d3 = cells["D3"].find(f"{_ns('is')}/{_ns('t')}")
        assert t_d3 is not None and t_d3.text == "texto"


@pytest.mark.parametrize("prefix", ["=", "+", "-", "@", "\t", "\r"])
def test_formula_protection_covers_every_formula_start_without_mutation(prefix: str) -> None:
    payload = f"{prefix}payload"
    sheet = prepare_tabular_sheet(
        "Hoja",
        ("usuario", "libre", "celdas_protegidas"),
        [{"usuario": payload, "libre": payload}],
        protected_columns=frozenset({"usuario"}),
    )
    res = write_prepared_workbook((sheet,))
    assert res.protected_cells == 1
    with zipfile.ZipFile(io.BytesIO(res.data), "r") as zf:
        ws = ET.fromstring(zf.read("xl/worksheets/sheet1.xml"))
        cells = {c.attrib["r"]: c for c in ws.findall(f".//{_ns('c')}")}
        assert cells["A2"].attrib["s"] == str(STYLE_PROTECTED_TEXT)
        assert cells["B2"].attrib["s"] == str(STYLE_TEXT)
        t_a2 = cells["A2"].find(f"{_ns('is')}/{_ns('t')}")
        t_c2 = cells["C2"].find(f"{_ns('is')}/{_ns('t')}")
        assert t_a2 is not None and t_a2.text == payload
        assert t_c2 is not None and t_c2.text == "usuario"


def test_st_xstring_escaping_and_round_trip() -> None:
    disallowed = "".join(
        [
            *(chr(c) for c in range(0x00, 0x09)),
            "\x0b",
            "\x0c",
            *(chr(c) for c in range(0x0E, 0x20)),
            "\ufffe",
            "\uffff",
        ]
    )
    literal = "literal _x000B_ y _x005F_x0001_ y _xabcd_ fin"
    combined = f"inicio {disallowed} medio {literal} \r\n\t fin"

    escaped, count = escape_xstring(combined)
    assert count == len(disallowed)
    assert "_x005F_x000B_" in escaped
    assert "_x000B_" in escaped
    assert unescape_xstring(escaped) == combined

    # Full XML round-trip inside an actual XLSX worksheet
    sheet = XlsxSheet(name="Escapes", headers=("texto",), rows=((combined,),))
    res = write_xlsx_workbook((sheet,))
    assert res.escaped_controls == len(disallowed)
    with zipfile.ZipFile(io.BytesIO(res.data), "r") as zf:
        ws = ET.fromstring(zf.read("xl/worksheets/sheet1.xml"))
        t = ws.find(f".//{_ns('c')}[@r='A2']/{_ns('is')}/{_ns('t')}")
        assert t is not None and t.text is not None
        assert unescape_xstring(t.text) == combined


def test_utf16_truncation_never_splits_surrogate_pairs() -> None:
    exact_bmp = "a" * MAX_EXCEL_CELL_UTF16
    assert truncate_excel_text(exact_bmp) == (exact_bmp, False)

    over_bmp = "a" * (MAX_EXCEL_CELL_UTF16 + 5)
    t_bmp, flag_bmp = truncate_excel_text(over_bmp)
    assert flag_bmp is True and len(t_bmp) == MAX_EXCEL_CELL_UTF16 and utf16_len(t_bmp) == MAX_EXCEL_CELL_UTF16

    # 32,766 BMP + 1 astral emoji (2 UTF-16 units) = 32,768 UTF-16 units -> must stop at 32,766, NOT split surrogate!
    edge_astral = ("b" * (MAX_EXCEL_CELL_UTF16 - 1)) + "\U0001f600" + "z"
    t_edge, flag_edge = truncate_excel_text(edge_astral)
    assert flag_edge is True
    assert t_edge == "b" * (MAX_EXCEL_CELL_UTF16 - 1)
    assert utf16_len(t_edge) == MAX_EXCEL_CELL_UTF16 - 1
    assert t_edge.encode("utf-8")  # valid UTF-8, no lone surrogate

    # Pure astral string: 20,000 emojis = 40,000 UTF-16 units -> 16,383 emojis = 32,766 UTF-16 units
    pure_astral = "\U0001f680" * 20_000
    t_ast, flag_ast = truncate_excel_text(pure_astral)
    assert flag_ast is True
    assert len(t_ast) == MAX_EXCEL_CELL_UTF16 // 2
    assert utf16_len(t_ast) == (MAX_EXCEL_CELL_UTF16 // 2) * 2 <= MAX_EXCEL_CELL_UTF16

    # Workbook tracks truncated_cells and celdas_truncadas
    sheet = prepare_tabular_sheet(
        "Largo",
        ("col_a", "col_b"),
        [{"col_a": edge_astral, "col_b": "corto"}, {"col_a": pure_astral, "col_b": over_bmp}],
    )
    res = write_prepared_workbook((sheet,))
    assert res.truncated_cells == 3
    assert res.celdas_truncadas == ("col_a", "col_b")


def test_sheet_name_sanitization_and_deduplication() -> None:
    assert sanitize_sheet_name("A[b]*c?d/e\\f:g") == "A_b__c_d_e_f_g"
    assert sanitize_sheet_name("'Comillas'") == "Comillas"
    assert sanitize_sheet_name("'''") == "Hoja"
    assert len(sanitize_sheet_name("X" * 50)) == 31
    assert unique_sheet_names(["Datos", "datos", "DATOS", "A" * 35, "A" * 35]) == (
        "Datos",
        "datos (2)",
        "DATOS (3)",
        "A" * 31,
        ("A" * 27) + " (2)",
    )
    for name in unique_sheet_names(["X" * 40] * 12):
        assert len(name) <= 31


def test_finalize_workbook_with_summary_counts_resumen_own_protection_and_truncation() -> None:
    overlong_desc = "z" * (MAX_EXCEL_CELL_UTF16 + 15)
    data_sheet = prepare_tabular_sheet("Datos", ("col",), [{"col": "normal"}])
    res = finalize_workbook_with_summary(
        [("Proyecto", "=ProyectoFormula"), ("Descripci\u00f3n", overlong_desc)],
        (data_sheet,),
    )
    assert res.protected_cells == 1
    assert res.truncated_cells == 1
    assert res.celdas_truncadas == ("Valor",)

    with zipfile.ZipFile(io.BytesIO(res.data), "r") as zf:
        ws = ET.fromstring(zf.read("xl/worksheets/sheet1.xml"))
        kv: dict[str, str | int] = {}
        for row_el in ws.findall(f".//{_ns('sheetData')}/{_ns('row')}")[1:]:
            cells = row_el.findall(_ns("c"))
            key_el = cells[0].find(f"{_ns('is')}/{_ns('t')}")
            assert key_el is not None and key_el.text is not None
            if cells[1].attrib.get("t") == "n":
                v_el = cells[1].find(_ns("v"))
                assert v_el is not None and v_el.text is not None
                kv[key_el.text] = int(v_el.text)
            else:
                t_el = cells[1].find(f"{_ns('is')}/{_ns('t')}")
                kv[key_el.text] = t_el.text or "" if t_el is not None else ""
        assert kv["Celdas protegidas contra f\u00f3rmulas"] == res.protected_cells == 1
        assert kv["Celdas truncadas (l\u00edmite de Excel: 32 767 unidades UTF-16)"] == res.truncated_cells == 1
        assert kv["Columnas con celdas truncadas (celdas_truncadas)"] == "Valor"
        assert kv["Aviso sobre truncamiento"] == TRUNCATION_NOTICE
