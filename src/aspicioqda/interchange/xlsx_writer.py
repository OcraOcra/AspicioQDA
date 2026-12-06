"""Pure-stdlib deterministic OOXML SpreadsheetML (``.xlsx``) writer (Milestone A12 / A12.1).

Builds ECMA-376 SpreadsheetML packages 100% in memory using Python 3.15 stdlib only (``io``, ``re``, ``zipfile``,
``xml.sax.saxutils``). Zero system temporary files (PRIVACY_SECURITY P4), zero third-party packages (D1), and zero
wall-clock timestamps in ZIP headers or ``docProps`` so identical committed snapshots always produce byte-identical
``.xlsx`` archives before closing and after reopening.

Key contracts:

- **Deterministic ZIP archive:** every ``ZipInfo`` uses fixed ``date_time = (1980, 1, 1, 0, 0, 0)``,
  ``compress_type = zipfile.ZIP_DEFLATED``, ``external_attr = 0o644 << 16``, and ``create_system = 3``, written in fixed
  member order: ``[Content_Types].xml``, ``_rels/.rels``, ``xl/workbook.xml``, ``xl/_rels/workbook.xml.rels``,
  ``xl/styles.xml``, ``xl/worksheets/sheet1.xml`` .. ``xl/worksheets/sheetN.xml``.
- **Inline strings (``t="inlineStr"``):** every string cell uses ``<is><t xml:space="preserve">...</t></is>``,
  preserving leading/trailing whitespace, NBSP, TAB, and LF verbatim without a shared-strings table.
- **Formula-injection protection (D9):** string cells in ``protected_columns`` whose first character is in
  ``FORMULA_STARTS = frozenset("=+-@\\t\\r")`` receive cell style ``s="3"`` (``quotePrefix="1"`` in ``xl/styles.xml``)
  **without mutating the underlying XML string payload**, are listed in the row's ``celdas_protegidas`` column when
  present, and are counted in ``protected_cells``.
- **Numeric integer cells:** strict ``int`` (non-``bool``) values are written as
  ``<c r="..." t="n" s="4"><v>...</v></c>``.
- **Clean UTF-16 cell truncation (D8):** Excel enforces at most ``MAX_EXCEL_CELL_UTF16 = 32_767`` UTF-16 code units per
  cell. Any overlong string cell is truncated at a code-point boundary so its UTF-16 length is ``<= 32_767`` without
  ever splitting a surrogate pair; truncated cells are counted in ``truncated_cells`` and their column names recorded
  in ``celdas_truncadas``.
- **ECMA-376 ``ST_Xstring`` escaping:** XML-1.0 disallowed code points (``U+0000..U+0008``, ``U+000B``, ``U+000C``,
  ``U+000E..U+001F``, ``U+FFFE``, ``U+FFFF``) are escaped as ``_xHHHH_`` and counted in ``escaped_controls``; any
  pre-existing literal ``_x[0-9A-Fa-f]{4}_`` sequence is escaped as ``_x005F_xHHHH_`` so round-trip decoding is exact.
  Literal CR (``U+000D``) is serialized as ``&#13;`` so XML parsers preserve it verbatim rather than turning it to LF.
"""

import io
import re
import zipfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final
from xml.sax.saxutils import escape as xml_escape

MAX_EXCEL_CELL_UTF16: Final = 32_767
MAX_SHEET_NAME_LEN: Final = 31

#: First characters that spreadsheet programs may interpret as a formula (matches ``coded_quotations.FORMULA_STARTS``).
FORMULA_STARTS: Final = frozenset("=+-@\t\r")

#: Sheet-name characters forbidden by Excel.
_FORBIDDEN_SHEET_CHARS: Final = frozenset("[]*?/\\:")

#: Fixed DOS timestamp for deterministic ZIP members.
_ZIP_DATE_TIME: Final = (1980, 1, 1, 0, 0, 0)
_ZIP_EXTERNAL_ATTR: Final = 0o644 << 16

#: Style indices in ``xl/styles.xml``.
STYLE_DEFAULT: Final = 0
STYLE_HEADER: Final = 1
STYLE_TEXT: Final = 2
STYLE_PROTECTED_TEXT: Final = 3
STYLE_INTEGER: Final = 4

#: Literal ``_xHHHH_`` pattern in ECMA-376 ST_Xstring (lookahead keeps overlaps like ``_x005F_x0001_``).
_LITERAL_XSTRING_LOOKAHEAD_RE: Final = re.compile(r"_x([0-9A-Fa-f]{4})(?=_)")
#: Non-overlapping ``_xHHHH_`` pattern used by ``unescape_xstring`` (matches standard OOXML decoders).
_LITERAL_XSTRING_DECODE_RE: Final = re.compile(r"_x([0-9A-Fa-f]{4})_")
#: XML-1.0 disallowed scalar values (must be encoded as ``_xHHHH_``).
_DISALLOWED_XML_RE: Final = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")

#: Honest Spanish notice emitted on ``Resumen`` sheets when any cell exceeded Excel's 32,767 UTF-16 code-unit limit.
TRUNCATION_NOTICE: Final = (
    "Algunas celdas de texto superaban el l\u00edmite de 32 767 unidades UTF-16 de Excel y se recortaron de forma "
    "segura en un l\u00edmite de punto de c\u00f3digo (sin dividir pares sustitutos). Para obtener el texto literal "
    "completo, use las exportaciones en Markdown, texto plano o REFI-QDA."
)
FORMULA_GUARD_NOTE: Final = (
    "Las celdas de texto de usuario que comienzan por =, +, -, @, tabulaci\u00f3n o retorno de carro llevan el estilo "
    "quotePrefix=1 sin alterar el texto almacenado, y sus columnas constan en celdas_protegidas."
)

type CellScalar = str | int


@dataclass(frozen=True, slots=True)
class PreparedCell:
    """One prepared cell ready for XML serialization."""

    value: CellScalar
    style: int


@dataclass(frozen=True, slots=True)
class PreparedSheet:
    """A prepared worksheet with exact formula-protection, truncation, and control-escape counts."""

    name: str
    headers: tuple[str, ...]
    rows: tuple[tuple[PreparedCell, ...], ...]
    auto_filter: bool = True
    freeze_header: bool = True
    protected_cells: int = 0
    truncated_cells: int = 0
    celdas_truncadas: tuple[str, ...] = ()
    escaped_controls: int = 0


@dataclass(frozen=True, slots=True)
class XlsxSheet:
    """High-level worksheet specification accepted by ``write_xlsx_workbook``."""

    name: str
    headers: tuple[str, ...]
    rows: tuple[tuple[CellScalar, ...], ...]
    protected_columns: frozenset[str] = frozenset()
    auto_filter: bool = True
    freeze_header: bool = True


@dataclass(frozen=True, slots=True)
class XlsxWorkbookResult:
    """Deterministic OOXML ``.xlsx`` bytes and content-free summary metrics."""

    data: bytes
    protected_cells: int
    truncated_cells: int
    celdas_truncadas: tuple[str, ...]
    escaped_controls: int


def col_letter(index: int) -> str:
    """1-based Excel column name (1 -> 'A', 26 -> 'Z', 27 -> 'AA')."""
    if index < 1:
        raise ValueError("column index must be >= 1")
    chars: list[str] = []
    n = index
    while n > 0:
        n, rem = divmod(n - 1, 26)
        chars.append(chr(ord("A") + rem))
    chars.reverse()
    return "".join(chars)


def utf16_len(text: str) -> int:
    """Exact UTF-16 code-unit length of ``text`` (BMP = 1, astral > U+FFFF = 2)."""
    return len(text.encode("utf-16-le")) // 2


def truncate_excel_text(text: str, max_u16: int = MAX_EXCEL_CELL_UTF16) -> tuple[str, bool]:
    """Truncate ``text`` cleanly at a code-point boundary so ``utf16_len(result) <= max_u16`` (never splitting a
    surrogate pair). Returns ``(result, was_truncated)``."""
    if max_u16 < 0:
        raise ValueError("max_u16 must be non-negative")
    # Fast path: every code point uses at most 2 UTF-16 code units.
    if len(text) * 2 <= max_u16:
        return text, False
    if utf16_len(text) <= max_u16:
        return text, False
    units = 0
    cut = 0
    for idx, ch in enumerate(text):
        step = 2 if ord(ch) > 0xFFFF else 1
        if units + step > max_u16:
            break
        units += step
        cut = idx + 1
    return text[:cut], True


def escape_xstring(text: str) -> tuple[str, int]:
    """Apply ECMA-376 ``ST_Xstring`` escaping to ``text``.

    1. Pre-existing literal ``_xHHHH_`` sequences become ``_x005F_xHHHH_`` (reversible).
    2. XML-1.0 disallowed code points (``U+0000..U+0008``, ``U+000B``, ``U+000C``, ``U+000E..U+001F``, ``U+FFFE``,
       ``U+FFFF``) become ``_xHHHH_`` (uppercase hex) and are counted.

    Returns ``(escaped_text, escaped_control_count)`` (not yet XML-entity escaped).
    """
    step1 = _LITERAL_XSTRING_LOOKAHEAD_RE.sub(r"_x005F_x\1", text)
    escaped_count = 0

    def _replace_control(match: re.Match[str]) -> str:
        nonlocal escaped_count
        escaped_count += 1
        return f"_x{ord(match.group(0)):04X}_"

    step2 = _DISALLOWED_XML_RE.sub(_replace_control, step1)
    return step2, escaped_count


def unescape_xstring(text: str) -> str:
    """Inverse of ``escape_xstring`` for verification and round-trip checks."""
    return _LITERAL_XSTRING_DECODE_RE.sub(lambda m: chr(int(m.group(1), 16)), text)


def _xml_text(text: str) -> str:
    """XML-escape ``text`` and protect CR (``U+000D``) from XML end-of-line normalization."""
    escaped = xml_escape(text)
    if "\r" in escaped:
        escaped = escaped.replace("\r", "&#13;")
    return escaped


def _xml_attr(value: str) -> str:
    return xml_escape(value, {'"': "&quot;"})


def sanitize_sheet_name(name: str) -> str:
    """Sanitize a worksheet title for Excel: remove forbidden characters, trim edge quotes, cap at 31 characters."""
    cleaned = "".join("_" if ch in _FORBIDDEN_SHEET_CHARS or ord(ch) < 0x20 else ch for ch in name)
    cleaned = cleaned.strip("'")
    if len(cleaned) > MAX_SHEET_NAME_LEN:
        cleaned = cleaned[:MAX_SHEET_NAME_LEN].rstrip("'")
    return cleaned or "Hoja"


def unique_sheet_names(names: Sequence[str]) -> tuple[str, ...]:
    """Sanitize and deduplicate worksheet names case-insensitively, keeping every name ``<= 31`` characters."""
    used: set[str] = set()
    result: list[str] = []
    for raw in names:
        base = sanitize_sheet_name(raw)
        candidate = base
        counter = 2
        while candidate.casefold() in used:
            suffix = f" ({counter})"
            head = base[: MAX_SHEET_NAME_LEN - len(suffix)].rstrip("'") or "Hoja"
            candidate = f"{head}{suffix}"
            counter += 1
        used.add(candidate.casefold())
        result.append(candidate)
    return tuple(result)


def prepare_tabular_sheet(
    name: str,
    headers: tuple[str, ...],
    rows: Sequence[Mapping[str, CellScalar]],
    *,
    protected_columns: frozenset[str] = frozenset(),
    auto_filter: bool = True,
    freeze_header: bool = True,
) -> PreparedSheet:
    """Prepare a tabular worksheet from dict rows keyed by column name.

    For every row:
    - Any column in ``protected_columns`` whose ``str`` value starts with ``FORMULA_STARTS`` receives style
      ``STYLE_PROTECTED_TEXT`` (``quotePrefix="1"``) **without mutating the text**; its column name is recorded in
      ``celdas_protegidas`` (when that column is in ``headers``) and counted in ``protected_cells``.
    - Any ``str`` cell exceeding ``MAX_EXCEL_CELL_UTF16`` UTF-16 code units is truncated cleanly at a code-point
      boundary; its column name is tracked in ``celdas_truncadas`` and counted in ``truncated_cells``.
    - Strict ``int`` (non-``bool``) cells receive ``STYLE_INTEGER``.
    """
    has_protected_col = "celdas_protegidas" in headers
    prepared_rows: list[tuple[PreparedCell, ...]] = []
    protected_total = 0
    truncated_total = 0
    escaped_total = 0
    truncated_cols: list[str] = []
    truncated_seen: set[str] = set()

    for raw in rows:
        row_protected: list[str] = []
        row_cells: dict[str, PreparedCell] = {}
        for col in headers:
            if col == "celdas_protegidas":
                continue
            val = raw[col]
            if type(val) is int:
                row_cells[col] = PreparedCell(val, STYLE_INTEGER)
                continue
            if type(val) is not str:
                raise TypeError(f"XLSX cell value for column {col!r} must be str or int, got {type(val).__name__}")
            is_protected = col in protected_columns and val[:1] in FORMULA_STARTS
            if is_protected:
                row_protected.append(col)
                protected_total += 1
            truncated_val, was_truncated = truncate_excel_text(val)
            if was_truncated:
                truncated_total += 1
                if col not in truncated_seen:
                    truncated_seen.add(col)
                    truncated_cols.append(col)
            escaped_val, escaped_cnt = escape_xstring(truncated_val)
            escaped_total += escaped_cnt
            style = STYLE_PROTECTED_TEXT if is_protected else STYLE_TEXT
            row_cells[col] = PreparedCell(escaped_val, style)

        if has_protected_col:
            guard_summary = ";".join(row_protected)
            guard_trunc, was_truncated = truncate_excel_text(guard_summary)
            if was_truncated:
                truncated_total += 1
                if "celdas_protegidas" not in truncated_seen:
                    truncated_seen.add("celdas_protegidas")
                    truncated_cols.append("celdas_protegidas")
            guard_escaped, escaped_cnt = escape_xstring(guard_trunc)
            escaped_total += escaped_cnt
            row_cells["celdas_protegidas"] = PreparedCell(guard_escaped, STYLE_TEXT)

        prepared_rows.append(tuple(row_cells[col] for col in headers))

    return PreparedSheet(
        name=name,
        headers=headers,
        rows=tuple(prepared_rows),
        auto_filter=auto_filter,
        freeze_header=freeze_header,
        protected_cells=protected_total,
        truncated_cells=truncated_total,
        celdas_truncadas=tuple(truncated_cols),
        escaped_controls=escaped_total,
    )


def prepare_sheet(sheet: XlsxSheet) -> PreparedSheet:
    """Prepare a positional ``XlsxSheet`` into a ``PreparedSheet``."""
    headers = sheet.headers
    dict_rows: list[dict[str, CellScalar]] = []
    for row in sheet.rows:
        if len(row) != len(headers):
            raise ValueError(f"Row length {len(row)} does not match header length {len(headers)}")
        dict_rows.append(dict(zip(headers, row, strict=True)))
    return prepare_tabular_sheet(
        sheet.name,
        headers,
        dict_rows,
        protected_columns=sheet.protected_columns,
        auto_filter=sheet.auto_filter,
        freeze_header=sheet.freeze_header,
    )


def prepare_summary_sheet(
    rows: Sequence[tuple[str, CellScalar]],
    *,
    name: str = "Resumen",
) -> PreparedSheet:
    """Prepare a two-column ``Resumen`` sheet (``Campo``, ``Valor``) with formula protection on ``Valor``."""
    dict_rows = [{"Campo": label, "Valor": value} for label, value in rows]
    return prepare_tabular_sheet(
        name,
        ("Campo", "Valor"),
        dict_rows,
        protected_columns=frozenset({"Valor"}),
        auto_filter=False,
        freeze_header=True,
    )


def finalize_workbook_with_summary(
    summary_rows: Sequence[tuple[str, CellScalar]],
    data_sheets: Sequence[PreparedSheet],
    *,
    summary_name: str = "Resumen",
) -> XlsxWorkbookResult:
    """Append exact workbook-wide protection/truncation rows to ``summary_rows`` and serialize the workbook.

    Probes ``summary_rows`` first so any formula-protected or UTF-16-truncated user metadata on ``Resumen`` itself
    (such as ``project_name``, ``project_description``, ``code_name``, ``attribute_name``, or ``query.text``) is
    counted alongside ``data_sheets``. The printed protection count, truncation count, ``celdas_truncadas`` column
    list, and ``TRUNCATION_NOTICE`` inside ``Resumen`` therefore always match ``XlsxWorkbookResult`` exactly.
    """
    probe = prepare_summary_sheet(summary_rows, name=summary_name)
    total_protected = probe.protected_cells + sum(sheet.protected_cells for sheet in data_sheets)
    total_truncated = probe.truncated_cells + sum(sheet.truncated_cells for sheet in data_sheets)
    truncated_cols = tuple(
        dict.fromkeys((*probe.celdas_truncadas, *(col for sheet in data_sheets for col in sheet.celdas_truncadas)))
    )

    final_rows: list[tuple[str, CellScalar]] = [
        *summary_rows,
        ("Protecci\u00f3n contra f\u00f3rmulas", FORMULA_GUARD_NOTE),
        ("Celdas protegidas contra f\u00f3rmulas", total_protected),
    ]
    if total_truncated > 0:
        final_rows.extend(
            [
                ("Celdas truncadas (l\u00edmite de Excel: 32 767 unidades UTF-16)", total_truncated),
                ("Columnas con celdas truncadas (celdas_truncadas)", ";".join(truncated_cols)),
                ("Aviso sobre truncamiento", TRUNCATION_NOTICE),
            ]
        )

    summary_sheet = prepare_summary_sheet(final_rows, name=summary_name)
    return write_prepared_workbook((summary_sheet, *data_sheets))


# --- OOXML serialization ---------------------------------------------------------------------------------------------

_XML_HEADER: Final = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'

_STYLES_XML: Final = (
    _XML_HEADER
    + '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
    + '<fonts count="2">'
    + '<font><sz val="11"/><name val="Calibri"/></font>'
    + '<font><b/><sz val="11"/><name val="Calibri"/></font>'
    + "</fonts>"
    + '<fills count="2">'
    + '<fill><patternFill patternType="none"/></fill>'
    + '<fill><patternFill patternType="gray125"/></fill>'
    + "</fills>"
    + '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
    + '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
    + '<cellXfs count="5">'
    + '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
    + '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/>'
    + '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1">'
    + '<alignment vertical="top" wrapText="1"/></xf>'
    + '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" quotePrefix="1" applyAlignment="1">'
    + '<alignment vertical="top" wrapText="1"/></xf>'
    + '<xf numFmtId="1" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
    + "</cellXfs>"
    + '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
    + "</styleSheet>"
)

_ROOT_RELS_XML: Final = (
    _XML_HEADER
    + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    + '<Relationship Id="rId1" '
    + 'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
    + 'Target="xl/workbook.xml"/>'
    + "</Relationships>"
)


def _content_types_xml(sheet_count: int) -> bytes:
    overrides = [
        '<Override PartName="/xl/workbook.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>',
        '<Override PartName="/xl/styles.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>',
        *(
            f'<Override PartName="/xl/worksheets/sheet{i}.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            for i in range(1, sheet_count + 1)
        ),
    ]
    xml = (
        _XML_HEADER
        + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        + '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        + '<Default Extension="xml" ContentType="application/xml"/>'
        + "".join(overrides)
        + "</Types>"
    )
    return xml.encode("utf-8")


def _workbook_xml(sheet_names: Sequence[str]) -> bytes:
    sheets = "".join(
        f'<sheet name="{_xml_attr(name)}" sheetId="{idx}" r:id="rId{idx}"/>'
        for idx, name in enumerate(sheet_names, start=1)
    )
    xml = (
        _XML_HEADER
        + '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        + 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        + f"<sheets>{sheets}</sheets>"
        + "</workbook>"
    )
    return xml.encode("utf-8")


def _workbook_rels_xml(sheet_count: int) -> bytes:
    rels = [
        f'<Relationship Id="rId{i}" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
        f'Target="worksheets/sheet{i}.xml"/>'
        for i in range(1, sheet_count + 1)
    ]
    rels.append(
        f'<Relationship Id="rId{sheet_count + 1}" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
        'Target="styles.xml"/>'
    )
    xml = (
        _XML_HEADER
        + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + "".join(rels)
        + "</Relationships>"
    )
    return xml.encode("utf-8")


def _worksheet_xml(sheet: PreparedSheet, *, tab_selected: bool) -> bytes:
    col_count = len(sheet.headers)
    if col_count == 0:
        raise ValueError("Worksheet must have at least one header column")
    col_letters = tuple(col_letter(i) for i in range(1, col_count + 1))
    last_col = col_letters[-1]
    last_row = 1 + len(sheet.rows)

    parts: list[str] = [
        _XML_HEADER,
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">',
        f'<dimension ref="A1:{last_col}{last_row}"/>',
        "<sheetViews>",
        f'<sheetView{' tabSelected="1"' if tab_selected else ""} workbookViewId="0">',
    ]
    if sheet.freeze_header:
        parts.append('<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>')
    parts.append("</sheetView></sheetViews>")
    parts.append("<sheetData>")

    # Row 1: headers
    header_cells: list[str] = []
    for col_name, header in zip(col_letters, sheet.headers, strict=True):
        escaped_header, _ = escape_xstring(header)
        header_cells.append(
            f'<c r="{col_name}1" t="inlineStr" s="{STYLE_HEADER}">'
            f'<is><t xml:space="preserve">{_xml_text(escaped_header)}</t></is></c>'
        )
    parts.append(f'<row r="1">{"".join(header_cells)}</row>')

    # Data rows (2 .. last_row)
    for row_idx, row in enumerate(sheet.rows, start=2):
        row_cells: list[str] = []
        for col_name, cell in zip(col_letters, row, strict=True):
            ref = f"{col_name}{row_idx}"
            if type(cell.value) is int:
                row_cells.append(f'<c r="{ref}" t="n" s="{cell.style}"><v>{cell.value}</v></c>')
            else:
                assert isinstance(cell.value, str)
                row_cells.append(
                    f'<c r="{ref}" t="inlineStr" s="{cell.style}">'
                    f'<is><t xml:space="preserve">{_xml_text(cell.value)}</t></is></c>'
                )
        parts.append(f'<row r="{row_idx}">{"".join(row_cells)}</row>')

    parts.append("</sheetData>")
    if sheet.auto_filter:
        parts.append(f'<autoFilter ref="A1:{last_col}{last_row}"/>')
    parts.append("</worksheet>")
    return "".join(parts).encode("utf-8")


def _write_member(zf: zipfile.ZipFile, name: str, payload: bytes) -> None:
    info = zipfile.ZipInfo(filename=name, date_time=_ZIP_DATE_TIME)
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = _ZIP_EXTERNAL_ATTR
    info.create_system = 3
    zf.writestr(info, payload)


def write_prepared_workbook(sheets: Sequence[PreparedSheet]) -> XlsxWorkbookResult:
    """Serialize prepared worksheets into deterministic in-memory OOXML ``.xlsx`` bytes."""
    if not sheets:
        raise ValueError("Workbook must contain at least one worksheet")
    sheet_names = unique_sheet_names([sheet.name for sheet in sheets])
    sheet_count = len(sheets)

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        _write_member(zf, "[Content_Types].xml", _content_types_xml(sheet_count))
        _write_member(zf, "_rels/.rels", _ROOT_RELS_XML.encode("utf-8"))
        _write_member(zf, "xl/workbook.xml", _workbook_xml(sheet_names))
        _write_member(zf, "xl/_rels/workbook.xml.rels", _workbook_rels_xml(sheet_count))
        _write_member(zf, "xl/styles.xml", _STYLES_XML.encode("utf-8"))
        for idx, sheet in enumerate(sheets, start=1):
            _write_member(zf, f"xl/worksheets/sheet{idx}.xml", _worksheet_xml(sheet, tab_selected=(idx == 1)))

    protected_total = sum(s.protected_cells for s in sheets)
    truncated_total = sum(s.truncated_cells for s in sheets)
    escaped_total = sum(s.escaped_controls for s in sheets)
    truncated_cols: list[str] = []
    seen_cols: set[str] = set()
    for sheet in sheets:
        for col in sheet.celdas_truncadas:
            if col not in seen_cols:
                seen_cols.add(col)
                truncated_cols.append(col)

    return XlsxWorkbookResult(
        data=buf.getvalue(),
        protected_cells=protected_total,
        truncated_cells=truncated_total,
        celdas_truncadas=tuple(truncated_cols),
        escaped_controls=escaped_total,
    )


def write_xlsx_workbook(sheets: Sequence[XlsxSheet]) -> XlsxWorkbookResult:
    """Prepare and serialize ``XlsxSheet`` objects into deterministic in-memory OOXML ``.xlsx`` bytes."""
    return write_prepared_workbook([prepare_sheet(sheet) for sheet in sheets])
