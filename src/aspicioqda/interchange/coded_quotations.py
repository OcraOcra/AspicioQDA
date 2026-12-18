"""Coded-quotation export, version 1: Markdown, CSV and plain text (Stage 5.5).

``export_coded_quotations(session, target, export_format)`` takes one consistent snapshot
(``app.exports.coding_export``), renders it and publishes the UTF-8 bytes as a new file
(``app.exports.write_export``: never replacing anything). With no codings it writes nothing and returns
``NothingToExport``. The renderers are pure functions of the snapshot, so the same committed state always gives the
same bytes (no generation time is written; exporting before closing and after reopening gives identical files).

Common rules (all three formats):

- Encoding UTF-8 **without** BOM. Text is written exactly as stored: never normalized, trimmed or re-anchored.
- Positions are code points, 0-based, start inclusive, end exclusive, over the named revision (ADR-002).
- One record per **coding** (code applied to a quotation); a quotation with several codes lists each coding.
- Order: documents in creation order, quotations by position, codings by code name (see ``app.exports``).

**Markdown** (``.md``, lines end with LF). Headings never contain user text ("Documento 1 de 2", "Cita 1.1").
Quotation texts, comments, and any name that spans lines or starts or ends with white space are written in fenced code
blocks (info string ``text``) whose backtick fence is longer than any backtick run in the content, so nothing inside
is interpreted as Markdown and no line can close the block early. The block's content is the quotation followed by
exactly one LF added by the export (the line that precedes the closing fence); removing that one LF gives the exact
stored text. Other names are written inline with ``\\ ` * _ [ ] < > & ~ | ! $`` escaped by a backslash.

**CSV** (``.csv``, RFC 4180): a header row (``CSV_COLUMNS``), then one row per coding; every field enclosed in double
quotes with internal double quotes doubled; records end with CRLF; line breaks inside a quotation stay as stored
(LF) inside the quoted field. **Spreadsheet formula protection:** a cell of a user-text column
(``PROTECTED_COLUMNS``) whose first character is ``= + - @``, TAB or CR gets one apostrophe (``'``) prepended so
spreadsheet programs do not evaluate it as a formula; the row's ``celdas_protegidas`` column names every column so
prefixed (separated by ``;``). Removing exactly one leading apostrophe from those cells gives the exact stored text;
the Markdown and text exports never add it. **Known CSV limitation:** ``cita_referencia`` values such as ``1:2`` are
written verbatim and are not formula-protected, because an added apostrophe would change the value for plain CSV
readers; spreadsheet programs may auto-parse them as a time. XLSX keeps them as ``inlineStr`` and is unaffected.

**Plain text** (``.txt``, lines end with LF). Report headings and labelled metadata lines, then each quotation
between two delimiter lines, ``----- INICIO DEL CONTENIDO{tag} -----`` and ``----- FIN DEL CONTENIDO{tag} -----``,
where ``tag`` is empty or `` #n`` (the smallest ``n`` such that neither line occurs in any exported text); the header
states the delimiters in use. The content is everything between the LF that ends the start line and the LF that
precedes the end line (one LF added by the export, as in Markdown). Comments and names that span lines or start or
end with white space use the same delimited blocks.
"""

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Final

from aspicioqda.app.exports import (
    CodingExport,
    ExportCoding,
    ExportDocument,
    ExportQuotation,
    coding_export,
    write_export,
)
from aspicioqda.app.session import ProjectSession
from aspicioqda.domain.errors import ErrorCode, ValidationError
from aspicioqda.interchange.xlsx_writer import (
    CellScalar,
    XlsxWorkbookResult,
    finalize_workbook_with_summary,
    prepare_tabular_sheet,
)

FORMAT_VERSION: Final = 1


class ExportFormat(StrEnum):
    """The file suffix of each format (without the dot)."""

    MARKDOWN = "md"
    CSV = "csv"
    TEXT = "txt"
    XLSX = "xlsx"


#: UTF-8 text-based export formats (excludes binary ``ExportFormat.XLSX``).
TEXT_EXPORT_FORMATS: Final[tuple[ExportFormat, ...]] = (
    ExportFormat.MARKDOWN,
    ExportFormat.CSV,
    ExportFormat.TEXT,
)


@dataclass(frozen=True, slots=True)
class ExportSummary:
    """A published export (content-free: counts, size and digest)."""

    export_format: ExportFormat
    documents: int
    quotations: int
    codings: int
    uncoded_quotations: int
    protected_cells: int
    size: int
    sha256: str
    truncated_cells: int = 0


@dataclass(frozen=True, slots=True)
class NothingToExport:
    """The project has no codings: nothing was written."""

    export_format: ExportFormat
    documents: int
    uncoded_quotations: int


type ExportOutcome = ExportSummary | NothingToExport


@dataclass(frozen=True, slots=True)
class Rendered:
    text: str
    protected_cells: int = 0


# --- shared ----------------------------------------------------------------------------------------------------------

_LINE_BREAKS: Final = frozenset("\n\r\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029")
PRIVACY_NOTICE: Final = (
    "Este archivo contiene texto literal de la investigaci\u00f3n. Gu\u00e1rdelo y comp\u00e1rtalo con la misma "
    "protecci\u00f3n "
    "que el proyecto."
)
POSITION_NOTE: Final = (
    "Las posiciones son puntos de c\u00f3digo Unicode contados desde 0, con el inicio incluido y el final excluido, "
    "sobre la revisi\u00f3n indicada del documento."
)


def needs_block(value: str) -> bool:
    """Whether a value cannot be written faithfully on one labelled line (line breaks, edge white space, empty)."""
    return not value or value != value.strip() or any(c in _LINE_BREAKS for c in value)


def _summary_lines(export: CodingExport) -> list[tuple[str, str]]:
    uncoded = export.quotation_count - export.coded_quotation_count
    return [
        ("Documentos del proyecto", str(export.document_count)),
        ("Documentos con citas codificadas", str(len(export.documents))),
        ("Citas del proyecto", str(export.quotation_count)),
        ("Citas codificadas (exportadas)", str(export.coded_quotation_count)),
        ("Citas sin codificar (no exportadas)", str(uncoded)),
        ("Codificaciones exportadas (una por cada c\u00f3digo aplicado a una cita)", str(export.coding_count)),
    ]


def position_text(q: ExportQuotation) -> str:
    return f"inicio {q.start}, fin {q.end} ({q.end - q.start} puntos de c\u00f3digo)"


# --- Markdown --------------------------------------------------------------------------------------------------------

_MD_ESCAPE: Final = frozenset("\\`*_[]<>&~|!$")


def md_inline(value: str) -> str:
    return "".join("\\" + c if c in _MD_ESCAPE else c for c in value)


def md_fence(content: str) -> str:
    """A fenced code block holding ``content`` exactly, plus the one LF that ends its last line."""
    longest = run = 0
    for char in content:
        run = run + 1 if char == "`" else 0
        longest = max(longest, run)
    fence = "`" * max(3, longest + 1)
    return f"{fence}text\n{content}\n{fence}"


class MarkdownWriter:
    def __init__(self) -> None:
        self.lines: list[str] = []
        self._blocks: list[tuple[str, str]] = []

    def value(self, value: str, block_label: str) -> str:
        """Inline-escaped ``value``, or a pointer to a fenced block written after the current list."""
        if needs_block(value):
            self._blocks.append((block_label, value))
            return f"v\u00e9ase el bloque \u00ab{block_label}\u00bb a continuaci\u00f3n"
        return md_inline(value)

    def flush_blocks(self) -> None:
        for label, value in self._blocks:
            self.lines += ["", f"{label}:", "", md_fence(value)]
        self._blocks = []


def render_markdown(export: CodingExport) -> Rendered:
    w = MarkdownWriter()
    w.lines += [
        "# Exportaci\u00f3n de citas codificadas",
        "",
        f"Generado por AspicioQDA: exportaci\u00f3n de citas codificadas, versi\u00f3n {FORMAT_VERSION}.",
        "",
        f"> **Aviso de privacidad:** {PRIVACY_NOTICE}",
        "",
        "## Proyecto",
        "",
        f"- Nombre: {w.value(export.project_name, 'Nombre del proyecto')}",
        f"- Identificador: `{export.project_id}`",
    ]
    if export.project_description:
        w.lines.append(f"- Descripci\u00f3n: {w.value(export.project_description, 'Descripci\u00f3n del proyecto')}")
    w.lines += [f"- {label}: {value}" for label, value in _summary_lines(export)]
    w.flush_blocks()
    w.lines += [
        "",
        "## C\u00f3mo leer este archivo",
        "",
        f"- {POSITION_NOTE}",
        "- El texto de cada cita est\u00e1 en un bloque de c\u00f3digo delimitado y se reproduce exactamente como "
        "est\u00e1 "
        "guardado; su sintaxis Markdown no se interpreta. La exportaci\u00f3n a\u00f1ade un \u00fanico salto de "
        "l\u00ednea al final del "
        "bloque, que no forma parte de la cita.",
        "- Los nombres y comentarios que ocupan varias l\u00edneas o empiezan o terminan con espacios tambi\u00e9n se "
        "muestran en bloques delimitados; los dem\u00e1s se escriben con los signos de puntuaci\u00f3n de Markdown "
        "escapados.",
    ]
    total = len(export.documents)
    for d_index, document in enumerate(export.documents, start=1):
        w.lines += [
            "",
            f"## Documento {d_index} de {total}",
            "",
            f"- Nombre: {w.value(document.name, f'Nombre del documento {d_index}')}",
            f"- Identificador: `{document.document_id}`",
            f"- Citas codificadas: {len(document.quotations)}",
        ]
        w.flush_blocks()
        for q_index, q in enumerate(document.quotations, start=1):
            number = f"{d_index}.{q_index}"
            w.lines += [
                "",
                f"### Cita {number}",
                "",
                f"- Identificador: `{q.quotation_id}`",
                f"- Revisi\u00f3n: `{q.revision_id}` (n\u00famero {q.revision_seq}; SHA-256 del texto "
                f"`{q.revision_text_sha256}`)",
                f"- Posici\u00f3n: {position_text(q)}",
                f"- Creada: {q.created_at}, por "
                f"{w.value(q.created_by_name, f'Autor\u00eda de la cita {number}')} (`{q.created_by}`)",
                f"- C\u00f3digos aplicados ({len(q.codings)}):",
            ]
            for c_index, c in enumerate(q.codings, start=1):
                w.lines.append(
                    f"  {c_index}. {w.value(c.code_name, f'Nombre del c\u00f3digo {number}.{c_index}')} "
                    f"(c\u00f3digo `{c.code_id}`; codificaci\u00f3n `{c.coding_id}`, aplicada {c.created_at} por "
                    f"{w.value(c.created_by_name, f'Autor\u00eda de la codificaci\u00f3n {number}.{c_index}')} "
                    f"(`{c.created_by}`))"
                )
            w.flush_blocks()
            if q.comment:
                w.lines += ["", f"Comentario de la cita {number}:", "", md_fence(q.comment)]
            w.lines += ["", f"Texto de la cita {number}:", "", md_fence(q.text_snapshot)]
    return Rendered("\n".join(w.lines) + "\n")


# --- CSV -------------------------------------------------------------------------------------------------------------

CSV_COLUMNS: Final = (
    "documento_id",
    "documento_nombre",
    "revision_id",
    "revision_numero",
    "revision_texto_sha256",
    "cita_id",
    "inicio_cp",
    "fin_cp",
    "longitud_cp",
    "cita_texto",
    "cita_comentario",
    "cita_creada_en",
    "cita_autoria_id",
    "cita_autoria_nombre",
    "codigo_id",
    "codigo_nombre",
    "codificacion_id",
    "codificacion_creada_en",
    "codificacion_autoria_id",
    "codificacion_autoria_nombre",
    "celdas_protegidas",
    "cita_referencia",
)
#: Columns holding user-entered text: the only cells that can start with a formula character.
PROTECTED_COLUMNS: Final = frozenset(
    {
        "documento_nombre",
        "cita_texto",
        "cita_comentario",
        "cita_autoria_nombre",
        "codigo_nombre",
        "codificacion_autoria_nombre",
    }
)
FORMULA_STARTS: Final = frozenset("=+-@\t\r")
FORMULA_GUARD: Final = "'"


def csv_field(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def protect_cells(
    raw: dict[str, str], columns: tuple[str, ...], protected_columns: frozenset[str]
) -> tuple[list[str], int]:
    """The row's fields in ``columns`` order with spreadsheet formula protection: a cell of a ``protected_columns``
    column that starts with a formula character gets one ``FORMULA_GUARD``, and ``celdas_protegidas`` names every
    column so prefixed. ``raw`` is completed with that column; the count of prefixed cells is returned too."""
    protected = [name for name in columns if name in protected_columns and raw[name][:1] in FORMULA_STARTS]
    for name in protected:
        raw[name] = FORMULA_GUARD + raw[name]
    raw["celdas_protegidas"] = ";".join(protected)
    return [raw[name] for name in columns], len(protected)


def base_csv_cells(document: ExportDocument, q: ExportQuotation, c: ExportCoding) -> dict[str, str]:
    """The cells of one coding record for ``CSV_COLUMNS`` except ``celdas_protegidas`` (added by ``protect_cells``)."""
    return {
        "documento_id": document.document_id,
        "documento_nombre": document.name,
        "revision_id": q.revision_id,
        "revision_numero": str(q.revision_seq),
        "revision_texto_sha256": q.revision_text_sha256,
        "cita_id": q.quotation_id,
        "inicio_cp": str(q.start),
        "fin_cp": str(q.end),
        "longitud_cp": str(q.end - q.start),
        "cita_texto": q.text_snapshot,
        "cita_comentario": q.comment,
        "cita_creada_en": q.created_at,
        "cita_autoria_id": q.created_by,
        "cita_autoria_nombre": q.created_by_name,
        "codigo_id": c.code_id,
        "codigo_nombre": c.code_name,
        "codificacion_id": c.coding_id,
        "codificacion_creada_en": c.created_at,
        "codificacion_autoria_id": c.created_by,
        "codificacion_autoria_nombre": c.created_by_name,
        "cita_referencia": f"{document.document_number}:{q.quotation_number}",
    }


def _csv_row(document: ExportDocument, q: ExportQuotation, c: ExportCoding) -> tuple[list[str], int]:
    return protect_cells(base_csv_cells(document, q, c), CSV_COLUMNS, PROTECTED_COLUMNS)


def render_csv(export: CodingExport) -> Rendered:
    records = [",".join(csv_field(name) for name in CSV_COLUMNS)]
    protected_cells = 0
    for document in export.documents:
        for q in document.quotations:
            for c in q.codings:
                fields, protected = _csv_row(document, q, c)
                protected_cells += protected
                records.append(",".join(csv_field(f) for f in fields))
    return Rendered("".join(record + "\r\n" for record in records), protected_cells)


# --- plain text ------------------------------------------------------------------------------------------------------

_RULE: Final = "=" * 72
_THIN_RULE: Final = "-" * 72


def text_delimiters(texts: list[str]) -> tuple[str, str]:
    """The content delimiter lines: the first pair whose lines occur in none of ``texts``."""
    n = 0
    while True:
        tag = "" if n == 0 else f" #{n}"
        start, end = f"----- INICIO DEL CONTENIDO{tag} -----", f"----- FIN DEL CONTENIDO{tag} -----"
        if not any(start in t or end in t for t in texts):
            return start, end
        n += 1


def _all_texts(export: CodingExport) -> list[str]:
    texts = [export.project_name, export.project_description]
    for d in export.documents:
        texts.append(d.name)
        for q in d.quotations:
            texts += [q.text_snapshot, q.comment, q.created_by_name]
            texts += [t for c in q.codings for t in (c.code_name, c.created_by_name)]
    return texts


class TextWriter:
    def __init__(self, start: str, end: str) -> None:
        self.lines: list[str] = []
        self.start, self.end = start, end

    def block(self, content: str) -> None:
        self.lines += [self.start, content, self.end]

    def field(self, indent: str, label: str, value: str) -> None:
        if needs_block(value):
            self.lines.append(f"{indent}{label} (contenido delimitado a continuaci\u00f3n):")
            self.block(value)
        else:
            self.lines.append(f"{indent}{label}: {value}")


def render_text(export: CodingExport) -> Rendered:
    start, end = text_delimiters(_all_texts(export))
    w = TextWriter(start, end)
    w.lines += [
        "EXPORTACI\u00d3N DE CITAS CODIFICADAS",
        f"Generado por AspicioQDA: exportaci\u00f3n de citas codificadas, versi\u00f3n {FORMAT_VERSION} "
        "(texto UTF-8; saltos de l\u00ednea LF).",
        "",
        f"AVISO DE PRIVACIDAD: {PRIVACY_NOTICE}",
        "",
        "C\u00d3MO LEER ESTE ARCHIVO",
        f"  {POSITION_NOTE}",
        "  El texto de cada cita (y todo nombre o comentario que ocupe varias l\u00edneas o empiece o termine con",
        "  espacios) se escribe sin cambios entre estas dos l\u00edneas delimitadoras:",
        f"    {start}",
        f"    {end}",
        "  El contenido es todo lo que hay entre ambas; la exportaci\u00f3n a\u00f1ade un \u00fanico salto de "
        "l\u00ednea antes de la",
        "  l\u00ednea final, que no forma parte del contenido.",
        "",
        _RULE,
        "PROYECTO",
        _RULE,
    ]
    w.field("  ", "Nombre", export.project_name)
    w.lines.append(f"  Identificador: {export.project_id}")
    if export.project_description:
        w.field("  ", "Descripci\u00f3n", export.project_description)
    w.lines += [f"  {label}: {value}" for label, value in _summary_lines(export)]
    total = len(export.documents)
    for d_index, document in enumerate(export.documents, start=1):
        w.lines += ["", _RULE, f"DOCUMENTO {d_index} DE {total}", _RULE]
        w.field("  ", "Nombre", document.name)
        w.lines += [
            f"  Identificador: {document.document_id}",
            f"  Citas codificadas: {len(document.quotations)}",
        ]
        for q_index, q in enumerate(document.quotations, start=1):
            number = f"{d_index}.{q_index}"
            w.lines += [
                "",
                _THIN_RULE,
                f"CITA {number}",
                _THIN_RULE,
                f"  Identificador: {q.quotation_id}",
                f"  Revisi\u00f3n: {q.revision_id} (n\u00famero {q.revision_seq}; SHA-256 del texto "
                f"{q.revision_text_sha256})",
                f"  Posici\u00f3n: {position_text(q)}",
                f"  Creada: {q.created_at} (autor\u00eda {q.created_by})",
            ]
            w.field("  ", "Autor\u00eda de la cita", q.created_by_name)
            w.lines.append(f"  C\u00f3digos aplicados ({len(q.codings)}):")
            for c_index, c in enumerate(q.codings, start=1):
                w.lines.append(
                    f"    {c_index}. C\u00f3digo {c.code_id}; codificaci\u00f3n {c.coding_id}, aplicada {c.created_at} "
                    f"(autor\u00eda {c.created_by})"
                )
                w.field("       ", "Nombre del c\u00f3digo", c.code_name)
                w.field("       ", "Autor\u00eda de la codificaci\u00f3n", c.created_by_name)
            if q.comment:
                w.lines.append(f"  Comentario de la cita {number}:")
                w.block(q.comment)
            w.lines.append(f"  Texto de la cita {number}:")
            w.block(q.text_snapshot)
    return Rendered("\n".join(w.lines) + "\n")


def base_xlsx_cells(document: ExportDocument, q: ExportQuotation, c: ExportCoding) -> dict[str, CellScalar]:
    """The typed cells of one coding record for ``CSV_COLUMNS`` (integers kept numeric for XLSX)."""
    return {
        "documento_id": document.document_id,
        "documento_nombre": document.name,
        "revision_id": q.revision_id,
        "revision_numero": q.revision_seq,
        "revision_texto_sha256": q.revision_text_sha256,
        "cita_id": q.quotation_id,
        "inicio_cp": int(q.start),
        "fin_cp": int(q.end),
        "longitud_cp": int(q.end - q.start),
        "cita_texto": q.text_snapshot,
        "cita_comentario": q.comment,
        "cita_creada_en": q.created_at,
        "cita_autoria_id": q.created_by,
        "cita_autoria_nombre": q.created_by_name,
        "codigo_id": c.code_id,
        "codigo_nombre": c.code_name,
        "codificacion_id": c.coding_id,
        "codificacion_creada_en": c.created_at,
        "codificacion_autoria_id": c.created_by,
        "codificacion_autoria_nombre": c.created_by_name,
        "cita_referencia": f"{document.document_number}:{q.quotation_number}",
    }


def render_xlsx(export: CodingExport) -> XlsxWorkbookResult:
    """Render ``export`` as a deterministic OOXML ``.xlsx`` workbook (``Resumen`` + ``Citas codificadas``)."""
    rows: list[dict[str, CellScalar]] = [
        base_xlsx_cells(document, q, c) for document in export.documents for q in document.quotations for c in q.codings
    ]
    data_sheet = prepare_tabular_sheet(
        "Citas codificadas",
        CSV_COLUMNS,
        rows,
        protected_columns=PROTECTED_COLUMNS,
        auto_filter=True,
        freeze_header=True,
    )
    uncoded = export.quotation_count - export.coded_quotation_count
    summary_rows: list[tuple[str, CellScalar]] = [
        ("Formato", "Exportaci\u00f3n de citas codificadas (XLSX)"),
        ("Versi\u00f3n del formato", FORMAT_VERSION),
        ("Aviso de privacidad", PRIVACY_NOTICE),
        ("Posiciones", POSITION_NOTE),
        ("Proyecto", export.project_name),
        ("Identificador del proyecto", export.project_id),
    ]
    if export.project_description:
        summary_rows.append(("Descripci\u00f3n del proyecto", export.project_description))
    summary_rows.extend(
        [
            ("Documentos del proyecto", export.document_count),
            ("Documentos con citas codificadas", len(export.documents)),
            ("Citas del proyecto", export.quotation_count),
            ("Citas codificadas (exportadas)", export.coded_quotation_count),
            ("Citas sin codificar (no exportadas)", uncoded),
            ("Codificaciones exportadas (una por cada c\u00f3digo aplicado a una cita)", export.coding_count),
        ]
    )
    return finalize_workbook_with_summary(summary_rows, (data_sheet,))


# --- service ---------------------------------------------------------------------------------------------------------

RENDERERS: Final = {
    ExportFormat.MARKDOWN: render_markdown,
    ExportFormat.CSV: render_csv,
    ExportFormat.TEXT: render_text,
}


def render(export: CodingExport, export_format: ExportFormat) -> Rendered:
    return RENDERERS[export_format](export)


def export_coded_quotations(session: ProjectSession, target: Path, export_format: ExportFormat) -> ExportOutcome:
    """Snapshot, render and publish (see the module docstring). Read-only for the project."""
    if target.suffix.lower() != f".{export_format.value}":
        raise ValidationError(ErrorCode.INVALID_FILE_NAME, detail={"reason": "export_suffix"})
    export = coding_export(session)
    uncoded = export.quotation_count - export.coded_quotation_count
    if export.coding_count == 0:
        return NothingToExport(export_format, export.document_count, uncoded)
    if export_format is ExportFormat.XLSX:
        workbook = render_xlsx(export)
        published = write_export(session, target, workbook.data)
        return ExportSummary(
            export_format,
            len(export.documents),
            export.coded_quotation_count,
            export.coding_count,
            uncoded,
            workbook.protected_cells,
            published.size,
            published.sha256,
            truncated_cells=workbook.truncated_cells,
        )
    rendered = render(export, export_format)
    published = write_export(session, target, rendered.text.encode("utf-8"))
    return ExportSummary(
        export_format,
        len(export.documents),
        export.coded_quotation_count,
        export.coding_count,
        uncoded,
        rendered.protected_cells,
        published.size,
        published.sha256,
    )
