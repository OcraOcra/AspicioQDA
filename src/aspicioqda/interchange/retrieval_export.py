"""Export of the retrieval shown in "Citas codificadas", version 1: Markdown, CSV and plain text (Stage A9.4).

``export_retrieval(session, target, export_format, shown)`` takes one consistent snapshot
(``app.retrieval_export.retrieval_export``: the same retrieval re-read in one transaction and checked against what the
window displays), renders it and publishes the UTF-8 bytes as a new file (``app.exports.write_export``: never
replacing anything). A snapshot that differs from what was displayed is refused and nothing is written. A retrieval
without quotations writes nothing and returns ``NothingRetrieved``. The renderers are pure functions of the snapshot
(no generation time is written), so the same committed state gives the same bytes.

The common rules are those of the Stage 5.5 export (``interchange.coded_quotations``), whose helpers are used as they
are: UTF-8 without BOM, text exactly as stored (never normalized, trimmed or re-anchored), positions in code points
(0-based, start inclusive, end exclusive, over the named revision), the same Markdown escaping and fenced blocks, the
same plain-text delimiters, the same CSV quoting and spreadsheet-formula protection. The Stage 5.5 export itself is
not changed.

**What a record is.** Only the codings that **match** the retrieval: the selected code's own codings and, if the
subcodes were included, those of its descendants, each marked ``directa`` or ``subcodigo`` with its depth and the path
of code names from the selected code. A quotation's other codings are not exported, and no quotation outside the
retrieval is.

**CSV** (``.csv``, RFC 4180, CRLF): one row per **matching coding** (so a quotation with two matching codings has two
rows, told apart by ``codificacion_id``). The first 21 columns are exactly the original Stage 5.5 CSV columns (same
names, same order, same meaning; ``celdas_protegidas`` included), so a reader written for that file reads these rows by
name or by position; ``RETRIEVAL_CSV_COLUMNS`` adds, after them, ``coincidencia`` (``directa`` or ``subcodigo``),
``profundidad_subcodigo`` (0 for the selected code itself), ``ruta_codigo`` (the code names from the selected code to
the code applied, joined with `` > ``: a reading aid, since the names are user text; ``codigo_id`` is the stable
reference), ``codigo_seleccionado_id``, ``incluye_subcodigos`` (``si`` or ``no``), ``filtro_activo`` (``si`` or
``no``), ``criterios_filtro``: the active filter as deterministic JSON (``filter_criteria_json``; empty text when no
filter is active), and, last, ``cita_referencia`` (``{doc}:{cita}``). The CSV has 29 columns in total.
``criterios_filtro`` records the active filter, so two exports made with different filters differ even when they return
the same rows. The result counts are not repeated on every row: a CSV has no place for them, so the Markdown and text
exports carry them.
``ruta_codigo`` and ``criterios_filtro`` are protected columns like the other user-text columns. **Known CSV
limitation:** ``cita_referencia`` is written verbatim (not formula-protected), so spreadsheet programs may auto-parse
values such as ``1:2`` as a time; XLSX keeps them as ``inlineStr`` and is unaffected.

**Markdown** and **plain text**: a header with the project, the selected code, whether the subcodes were included, the
filter by name and the counts of the result, then one section per document and, inside it, **one section per distinct
quotation** that lists its matching codings with how each one matched.
"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from aspicioqda.app.exports import write_export
from aspicioqda.app.retrieval import MatchKind
from aspicioqda.app.retrieval_export import (
    ExportFilter,
    ExportRef,
    RetrievalExport,
    RetrievedExportCoding,
    ShownRetrieval,
    retrieval_export,
)
from aspicioqda.app.session import ProjectSession
from aspicioqda.domain.errors import ErrorCode, ValidationError
from aspicioqda.interchange.coded_quotations import (
    CSV_COLUMNS,
    PRIVACY_NOTICE,
    PROTECTED_COLUMNS,
    ExportFormat,
    MarkdownWriter,
    Rendered,
    TextWriter,
    base_csv_cells,
    base_xlsx_cells,
    csv_field,
    md_fence,
    position_text,
    protect_cells,
    text_delimiters,
)
from aspicioqda.interchange.xlsx_writer import (
    CellScalar,
    PreparedSheet,
    XlsxWorkbookResult,
    finalize_workbook_with_summary,
    prepare_tabular_sheet,
)

RETRIEVAL_FORMAT_VERSION: Final = 1
FILTER_SHEET_COLUMNS: Final = ("Tipo", "ID", "Nombre", "Tipo de atributo", "Valores aceptados", "Sin valor")
FILTER_SHEET_PROTECTED_COLUMNS: Final = frozenset({"Nombre", "Valores aceptados"})

RETRIEVAL_CSV_COLUMNS: Final = (
    *CSV_COLUMNS[:-1],  # the original Stage 5.5 columns, without the trailing cita_referencia
    "coincidencia",
    "profundidad_subcodigo",
    "ruta_codigo",
    "codigo_seleccionado_id",
    "incluye_subcodigos",
    "filtro_activo",
    "criterios_filtro",
    "cita_referencia",
)
#: The columns of the Stage 5.5 CSV that can hold user text, and the path of code names.
RETRIEVAL_PROTECTED_COLUMNS: Final = PROTECTED_COLUMNS | {"ruta_codigo", "criterios_filtro"}
FILTER_JSON_VERSION: Final = 1
PATH_SEPARATOR: Final = " > "
MATCH_CSV: Final = {MatchKind.DIRECT: "directa", MatchKind.SUBCODE: "subcodigo"}
MATCH_LABEL: Final = {MatchKind.DIRECT: "directa", MatchKind.SUBCODE: "mediante subc\u00f3digo"}

POSITION_NOTE: Final = (
    "Las posiciones son puntos de c\u00f3digo Unicode contados desde 0, con el inicio incluido y el final excluido, "
    "sobre la revisi\u00f3n indicada del documento."
)
FILTER_RULES: Final = (
    "Reglas del filtro: los documentos elegidos se combinan con \u00abo\u00bb; los grupos, con \u00abo\u00bb; los "
    "valores de un mismo atributo, con \u00abo\u00bb; atributos distintos, con \u00abY\u00bb; y los documentos, los "
    "grupos y los atributos entre s\u00ed, con \u00abY\u00bb. La comparaci\u00f3n es exacta (may\u00fasculas, acentos "
    "y espacios cuentan)."
)
SCOPE_NOTE: Final = (
    "Solo se exportan las codificaciones que coinciden con la recuperaci\u00f3n (el c\u00f3digo seleccionado y, si se "
    "incluyeron, sus subc\u00f3digos). No se exportan otras codificaciones de esas citas ni citas fuera de la "
    "recuperaci\u00f3n."
)
NOT_CODABLE_NOTE: Final = (
    "El c\u00f3digo seleccionado es una categor\u00eda que no se puede aplicar: no tiene codificaciones propias; las "
    "citas proceden de sus subc\u00f3digos."
)


@dataclass(frozen=True, slots=True)
class RetrievalExportSummary:
    """A published retrieval export (content-free: counts, size and digest)."""

    export_format: ExportFormat
    documents: int
    quotations: int
    codings: int
    direct_quotations: int
    subcode_only_quotations: int
    filtered: bool
    protected_cells: int
    size: int
    sha256: str
    truncated_cells: int = 0


@dataclass(frozen=True, slots=True)
class NothingRetrieved:
    """The retrieval has no quotations: nothing was written."""

    export_format: ExportFormat
    filtered: bool


type RetrievalOutcome = RetrievalExportSummary | NothingRetrieved


def _yes_no(value: bool) -> str:
    """The ASCII tokens of the CSV flag columns (like ``coincidencia``, never accented)."""
    return "si" if value else "no"


def _summary_lines(export: RetrievalExport) -> list[tuple[str, str]]:
    lines = [
        ("Citas de la recuperaci\u00f3n (exportadas)", str(export.quotation_count)),
        ("Citas con el c\u00f3digo seleccionado", str(export.direct_quotations)),
        ("Citas solo por subc\u00f3digos", str(export.subcode_only_quotations)),
        ("Codificaciones coincidentes (exportadas)", str(export.coding_count)),
    ]
    if not export.filter.is_empty:
        lines += [
            ("Citas del mismo c\u00f3digo sin filtro", str(export.unfiltered_total_quotations)),
            ("Documentos en el filtro", f"{export.documents_in_scope} de {export.documents_total}"),
            ("Documentos con citas", str(export.documents_with_results)),
        ]
    return lines


def filter_criteria_json(flt: ExportFilter) -> str:
    """The active filter as deterministic JSON for the CSV column ``criterios_filtro``; ``""`` (empty) when no filter is
    active. Keys are sorted, separators are compact, non-ASCII characters are written as themselves; lists keep the
    snapshot's order (exact name in code points, then id; values in code-point order). It holds the ids and the names
    read in the export's own transaction, the exact canonical values selected and whether "no value" is accepted."""
    if flt.is_empty:
        return ""
    criteria = {
        "version": FILTER_JSON_VERSION,
        "documentos": [{"id": d.ref_id, "nombre": d.name} for d in flt.documents],
        "grupos": [{"id": g.ref_id, "nombre": g.name} for g in flt.groups],
        "atributos": [
            {
                "id": c.attribute.ref_id,
                "nombre": c.attribute.name,
                "tipo": c.value_type,
                "valores": list(c.values),
                "sin_valor": c.include_missing,
            }
            for c in flt.conditions
        ],
    }
    return json.dumps(criteria, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def _path(c: RetrievedExportCoding) -> str:
    return PATH_SEPARATOR.join(c.path)


# --- Markdown --------------------------------------------------------------------------------------------------------


def render_retrieval_markdown(export: RetrievalExport) -> Rendered:
    w = MarkdownWriter()
    w.lines += [
        "# Exportaci\u00f3n de citas mostradas",
        "",
        f"Generado por AspicioQDA: exportaci\u00f3n de la recuperaci\u00f3n de citas codificadas, versi\u00f3n "
        f"{RETRIEVAL_FORMAT_VERSION}.",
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
    w.flush_blocks()
    w.lines += [
        "",
        "## Recuperaci\u00f3n",
        "",
        f"- C\u00f3digo seleccionado: {w.value(export.code_name, 'Nombre del c\u00f3digo seleccionado')} "
        f"(`{export.code_id}`)",
        "- Subc\u00f3digos: "
        + (f"incluidos ({export.descendant_codes} subc\u00f3digos)" if export.include_subcodes else "no incluidos"),
    ]
    if not export.code_is_codable:
        w.lines.append(f"- {NOT_CODABLE_NOTE}")
    if export.filter.is_empty:
        w.lines.append("- Filtro: ninguno")
    else:
        w.lines.append("- Filtro: activo")
        _markdown_filter(w, export)
    w.lines += [f"- {label}: {value}" for label, value in _summary_lines(export)]
    w.flush_blocks()
    w.lines += [
        "",
        "## C\u00f3mo leer este archivo",
        "",
        f"- {SCOPE_NOTE}",
        f"- {POSITION_NOTE}",
        "- El texto de cada cita est\u00e1 en un bloque de c\u00f3digo delimitado y se reproduce exactamente como "
        "est\u00e1 guardado; su sintaxis Markdown no se interpreta. La exportaci\u00f3n a\u00f1ade un \u00fanico "
        "salto de l\u00ednea al final del bloque, que no forma parte de la cita.",
        "- Los nombres y comentarios que ocupan varias l\u00edneas o empiezan o terminan con espacios tambi\u00e9n se "
        "muestran en bloques delimitados; los dem\u00e1s se escriben con los signos de puntuaci\u00f3n de Markdown "
        "escapados.",
    ]
    if not export.filter.is_empty:
        w.lines.append(f"- {FILTER_RULES}")
    total = len(export.documents)
    for d_index, document in enumerate(export.documents, start=1):
        w.lines += [
            "",
            f"## Documento {d_index} de {total}",
            "",
            f"- Nombre: {w.value(document.name, f'Nombre del documento {d_index}')}",
            f"- Identificador: `{document.document_id}`",
            f"- Citas de la recuperaci\u00f3n: {len(document.quotations)}",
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
                f"- Codificaciones coincidentes ({len(q.codings)}):",
            ]
            for c_index, c in enumerate(q.codings, start=1):
                assert isinstance(c, RetrievedExportCoding)
                label = f"{number}.{c_index}"
                how = MATCH_LABEL[c.match]
                if c.match is MatchKind.SUBCODE:
                    path = PATH_SEPARATOR.join(
                        w.value(name, f"Ruta del c\u00f3digo {label}, nivel {level}")
                        for level, name in enumerate(c.path)
                    )
                    how += f"; nivel {c.depth}; ruta: {path}"
                w.lines.append(
                    f"  {c_index}. {w.value(c.code_name, f'Nombre del c\u00f3digo {label}')} \u2014 {how} "
                    f"(c\u00f3digo `{c.code_id}`; codificaci\u00f3n `{c.coding_id}`, aplicada {c.created_at} por "
                    f"{w.value(c.created_by_name, f'Autor\u00eda de la codificaci\u00f3n {label}')} "
                    f"(`{c.created_by}`))"
                )
            w.flush_blocks()
            if q.comment:
                w.lines += ["", f"Comentario de la cita {number}:", "", md_fence(q.comment)]
            w.lines += ["", f"Texto de la cita {number}:", "", md_fence(q.text_snapshot)]
    return Rendered("\n".join(w.lines) + "\n")


def _markdown_filter(w: MarkdownWriter, export: RetrievalExport) -> None:
    def ref(kind: str, item: ExportRef, index: int) -> str:
        return f"{w.value(item.name, f'Nombre del {kind} del filtro {index}')} (`{item.ref_id}`)"

    flt = export.filter
    for index, item in enumerate(flt.documents, start=1):
        w.lines.append(f"  - Documento elegido: {ref('documento', item, index)}")
    for index, item in enumerate(flt.groups, start=1):
        w.lines.append(f"  - Grupo elegido: {ref('grupo', item, index)}")
    for index, condition in enumerate(flt.conditions, start=1):
        shown = [
            f"\u00ab{w.value(value, f'Valor {i} del atributo {index} del filtro')}\u00bb"
            for i, value in enumerate(condition.values, start=1)
        ]
        values = ", ".join([*shown, *(["(sin valor)"] if condition.include_missing else [])])
        w.lines.append(
            f"  - Atributo: {ref('atributo', condition.attribute, index)}, tipo {condition.value_type}; "
            f"valores aceptados: {values}"
        )


# --- CSV -------------------------------------------------------------------------------------------------------------


def render_retrieval_csv(export: RetrievalExport) -> Rendered:
    records = [",".join(csv_field(name) for name in RETRIEVAL_CSV_COLUMNS)]
    protected_cells = 0
    filtered = _yes_no(not export.filter.is_empty)
    criteria = filter_criteria_json(export.filter)
    for document in export.documents:
        for q in document.quotations:
            for c in q.codings:
                assert isinstance(c, RetrievedExportCoding)
                raw = base_csv_cells(document, q, c)
                raw["coincidencia"] = MATCH_CSV[c.match]
                raw["profundidad_subcodigo"] = str(c.depth)
                raw["ruta_codigo"] = _path(c)
                raw["codigo_seleccionado_id"] = export.code_id
                raw["incluye_subcodigos"] = _yes_no(export.include_subcodes)
                raw["filtro_activo"] = filtered
                raw["criterios_filtro"] = criteria
                fields, protected = protect_cells(raw, RETRIEVAL_CSV_COLUMNS, RETRIEVAL_PROTECTED_COLUMNS)
                protected_cells += protected
                records.append(",".join(csv_field(f) for f in fields))
    return Rendered("".join(record + "\r\n" for record in records), protected_cells)


# --- plain text ------------------------------------------------------------------------------------------------------

_RULE: Final = "=" * 72
_THIN_RULE: Final = "-" * 72


def _all_texts(export: RetrievalExport) -> list[str]:
    texts = [export.project_name, export.project_description, export.code_name]
    flt = export.filter
    texts += [item.name for item in (*flt.documents, *flt.groups)]
    for condition in flt.conditions:
        texts += [condition.attribute.name, *condition.values]
    for d in export.documents:
        texts.append(d.name)
        for q in d.quotations:
            texts += [q.text_snapshot, q.comment, q.created_by_name]
            for c in q.codings:
                assert isinstance(c, RetrievedExportCoding)
                texts += [c.code_name, c.created_by_name, *c.path]
    return texts


def render_retrieval_text(export: RetrievalExport) -> Rendered:
    start, end = text_delimiters(_all_texts(export))
    w = TextWriter(start, end)
    w.lines += [
        "EXPORTACI\u00d3N DE CITAS MOSTRADAS",
        f"Generado por AspicioQDA: exportaci\u00f3n de la recuperaci\u00f3n de citas codificadas, versi\u00f3n "
        f"{RETRIEVAL_FORMAT_VERSION} (texto UTF-8; saltos de l\u00ednea LF).",
        "",
        f"AVISO DE PRIVACIDAD: {PRIVACY_NOTICE}",
        "",
        "C\u00d3MO LEER ESTE ARCHIVO",
        f"  {SCOPE_NOTE}",
        f"  {POSITION_NOTE}",
        "  El texto de cada cita (y todo nombre o comentario que ocupe varias l\u00edneas o empiece o termine con",
        "  espacios) se escribe sin cambios entre estas dos l\u00edneas delimitadoras:",
        f"    {start}",
        f"    {end}",
        "  El contenido es todo lo que hay entre ambas; la exportaci\u00f3n a\u00f1ade un \u00fanico salto de "
        "l\u00ednea antes de la",
        "  l\u00ednea final, que no forma parte del contenido.",
    ]
    if not export.filter.is_empty:
        w.lines.append(f"  {FILTER_RULES}")
    w.lines += ["", _RULE, "PROYECTO", _RULE]
    w.field("  ", "Nombre", export.project_name)
    w.lines.append(f"  Identificador: {export.project_id}")
    if export.project_description:
        w.field("  ", "Descripci\u00f3n", export.project_description)
    w.lines += ["", _RULE, "RECUPERACI\u00d3N", _RULE]
    w.field("  ", "C\u00f3digo seleccionado", export.code_name)
    w.lines.append(f"  Identificador del c\u00f3digo: {export.code_id}")
    w.lines.append(
        "  Subc\u00f3digos: "
        + (f"incluidos ({export.descendant_codes} subc\u00f3digos)" if export.include_subcodes else "no incluidos")
    )
    if not export.code_is_codable:
        w.lines.append(f"  {NOT_CODABLE_NOTE}")
    if export.filter.is_empty:
        w.lines.append("  Filtro: ninguno")
    else:
        w.lines.append("  Filtro: activo")
        _text_filter(w, export)
    w.lines += [f"  {label}: {value}" for label, value in _summary_lines(export)]
    total = len(export.documents)
    for d_index, document in enumerate(export.documents, start=1):
        w.lines += ["", _RULE, f"DOCUMENTO {d_index} DE {total}", _RULE]
        w.field("  ", "Nombre", document.name)
        w.lines += [
            f"  Identificador: {document.document_id}",
            f"  Citas de la recuperaci\u00f3n: {len(document.quotations)}",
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
            w.lines.append(f"  Codificaciones coincidentes ({len(q.codings)}):")
            for c_index, c in enumerate(q.codings, start=1):
                assert isinstance(c, RetrievedExportCoding)
                w.lines.append(
                    f"    {c_index}. C\u00f3digo {c.code_id}; codificaci\u00f3n {c.coding_id}, aplicada {c.created_at} "
                    f"(autor\u00eda {c.created_by})"
                )
                w.field("       ", "Nombre del c\u00f3digo", c.code_name)
                w.lines.append(f"       Coincidencia: {MATCH_LABEL[c.match]}")
                if c.match is MatchKind.SUBCODE:
                    w.lines.append(f"       Nivel bajo el c\u00f3digo seleccionado: {c.depth}")
                    for level, name in enumerate(c.path):
                        w.field("       ", f"Ruta, nivel {level}", name)
                w.field("       ", "Autor\u00eda de la codificaci\u00f3n", c.created_by_name)
            if q.comment:
                w.lines.append(f"  Comentario de la cita {number}:")
                w.block(q.comment)
            w.lines.append(f"  Texto de la cita {number}:")
            w.block(q.text_snapshot)
    return Rendered("\n".join(w.lines) + "\n")


def _text_filter(w: TextWriter, export: RetrievalExport) -> None:
    flt = export.filter
    for item in flt.documents:
        w.field("    ", "Documento elegido", item.name)
        w.lines.append(f"      Identificador: {item.ref_id}")
    for item in flt.groups:
        w.field("    ", "Grupo elegido", item.name)
        w.lines.append(f"      Identificador: {item.ref_id}")
    for condition in flt.conditions:
        w.field("    ", "Atributo", condition.attribute.name)
        w.lines.append(f"      Identificador: {condition.attribute.ref_id}; tipo {condition.value_type}")
        for value in condition.values:
            w.field("      ", "Valor aceptado", value)
        if condition.include_missing:
            w.lines.append("      Se acepta tambi\u00e9n: sin valor")


def build_filter_sheet(flt: ExportFilter, *, sheet_name: str = "Criterios de filtro") -> PreparedSheet:
    """Build the ``Criterios de filtro`` worksheet for filtered or unfiltered retrieval/search exports."""
    rows: list[dict[str, CellScalar]] = []
    if flt.is_empty:
        rows.append(
            {
                "Tipo": "Ninguno",
                "ID": "",
                "Nombre": "Sin filtro activo",
                "Tipo de atributo": "",
                "Valores aceptados": "",
                "Sin valor": "",
            }
        )
    else:
        for item in flt.documents:
            rows.append(
                {
                    "Tipo": "Documento",
                    "ID": item.ref_id,
                    "Nombre": item.name,
                    "Tipo de atributo": "",
                    "Valores aceptados": "",
                    "Sin valor": "",
                }
            )
        for item in flt.groups:
            rows.append(
                {
                    "Tipo": "Grupo",
                    "ID": item.ref_id,
                    "Nombre": item.name,
                    "Tipo de atributo": "",
                    "Valores aceptados": "",
                    "Sin valor": "",
                }
            )
        for condition in flt.conditions:
            rows.append(
                {
                    "Tipo": "Atributo",
                    "ID": condition.attribute.ref_id,
                    "Nombre": condition.attribute.name,
                    "Tipo de atributo": condition.value_type,
                    "Valores aceptados": "; ".join(condition.values),
                    "Sin valor": "s\u00ed" if condition.include_missing else "no",
                }
            )
    return prepare_tabular_sheet(
        sheet_name,
        FILTER_SHEET_COLUMNS,
        rows,
        protected_columns=FILTER_SHEET_PROTECTED_COLUMNS,
        auto_filter=True,
        freeze_header=True,
    )


def render_retrieval_xlsx(export: RetrievalExport) -> XlsxWorkbookResult:
    """Render ``export`` as a deterministic OOXML ``.xlsx`` workbook (``Resumen``, ``Citas mostradas``,
    ``Criterios de filtro``)."""
    filtered = _yes_no(not export.filter.is_empty)
    criteria = filter_criteria_json(export.filter)
    rows: list[dict[str, CellScalar]] = []
    for document in export.documents:
        for q in document.quotations:
            for c in q.codings:
                assert isinstance(c, RetrievedExportCoding)
                raw = base_xlsx_cells(document, q, c)
                raw["coincidencia"] = MATCH_CSV[c.match]
                raw["profundidad_subcodigo"] = c.depth
                raw["ruta_codigo"] = _path(c)
                raw["codigo_seleccionado_id"] = export.code_id
                raw["incluye_subcodigos"] = _yes_no(export.include_subcodes)
                raw["filtro_activo"] = filtered
                raw["criterios_filtro"] = criteria
                rows.append(raw)

    data_sheet = prepare_tabular_sheet(
        "Citas mostradas",
        RETRIEVAL_CSV_COLUMNS,
        rows,
        protected_columns=RETRIEVAL_PROTECTED_COLUMNS,
        auto_filter=True,
        freeze_header=True,
    )
    filter_sheet = build_filter_sheet(export.filter)

    summary_rows: list[tuple[str, CellScalar]] = [
        ("Formato", "Exportaci\u00f3n de citas mostradas (XLSX)"),
        ("Versi\u00f3n del formato", RETRIEVAL_FORMAT_VERSION),
        ("Aviso de privacidad", PRIVACY_NOTICE),
        ("Alcance", SCOPE_NOTE),
        ("Posiciones", POSITION_NOTE),
        ("Proyecto", export.project_name),
        ("Identificador del proyecto", export.project_id),
    ]
    if export.project_description:
        summary_rows.append(("Descripci\u00f3n del proyecto", export.project_description))
    summary_rows.extend(
        [
            ("C\u00f3digo seleccionado", export.code_name),
            ("Identificador del c\u00f3digo seleccionado", export.code_id),
            ("Incluye subc\u00f3digos", "s\u00ed" if export.include_subcodes else "no"),
            ("Subc\u00f3digos descendientes", export.descendant_codes),
        ]
    )
    if not export.code_is_codable:
        summary_rows.append(("Nota sobre categor\u00eda", NOT_CODABLE_NOTE))
    summary_rows.extend(
        [
            ("Filtro activo", "no" if export.filter.is_empty else "s\u00ed"),
            ("Reglas del filtro", FILTER_RULES),
            ("Citas de la recuperaci\u00f3n (exportadas)", export.quotation_count),
            ("Citas con el c\u00f3digo seleccionado", export.direct_quotations),
            ("Citas solo por subc\u00f3digos", export.subcode_only_quotations),
            ("Codificaciones coincidentes (exportadas)", export.coding_count),
            ("Citas del mismo c\u00f3digo sin filtro", export.unfiltered_total_quotations),
            ("Documentos en el filtro", export.documents_in_scope),
            ("Documentos del proyecto", export.documents_total),
            ("Documentos con citas", export.documents_with_results),
        ]
    )
    return finalize_workbook_with_summary(summary_rows, (data_sheet, filter_sheet))


# --- service ---------------------------------------------------------------------------------------------------------

RETRIEVAL_RENDERERS: Final = {
    ExportFormat.MARKDOWN: render_retrieval_markdown,
    ExportFormat.CSV: render_retrieval_csv,
    ExportFormat.TEXT: render_retrieval_text,
}


def export_retrieval(
    session: ProjectSession, target: Path, export_format: ExportFormat, shown: ShownRetrieval
) -> RetrievalOutcome:
    """Snapshot, render and publish (see the module docstring). Read-only for the project; refuses, before writing
    anything, a retrieval that no longer matches what was displayed."""
    if target.suffix.lower() != f".{export_format.value}":
        raise ValidationError(ErrorCode.INVALID_FILE_NAME, detail={"reason": "export_suffix"})
    export = retrieval_export(session, shown)
    filtered = not export.filter.is_empty
    if export.coding_count == 0:
        return NothingRetrieved(export_format, filtered)
    if export_format is ExportFormat.XLSX:
        workbook = render_retrieval_xlsx(export)
        published = write_export(session, target, workbook.data)
        return RetrievalExportSummary(
            export_format,
            len(export.documents),
            export.quotation_count,
            export.coding_count,
            export.direct_quotations,
            export.subcode_only_quotations,
            filtered,
            workbook.protected_cells,
            published.size,
            published.sha256,
            truncated_cells=workbook.truncated_cells,
        )
    rendered = RETRIEVAL_RENDERERS[export_format](export)
    published = write_export(session, target, rendered.text.encode("utf-8"))
    return RetrievalExportSummary(
        export_format,
        len(export.documents),
        export.quotation_count,
        export.coding_count,
        export.direct_quotations,
        export.subcode_only_quotations,
        filtered,
        rendered.protected_cells,
        published.size,
        published.sha256,
    )
