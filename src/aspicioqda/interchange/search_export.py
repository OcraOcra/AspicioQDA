"""KWIC / full-corpus search results export, version 1: XLSX, CSV and Markdown (Milestone A12 / A12.1; D2).

``export_search_results(session, target, export_format, shown)`` takes one consistent read-only snapshot
(``app.search_export.search_export_snapshot``), verifying ``shown.total_hits`` against the live corpus/scope before
rendering and publishing atomically via ``app.exports.write_export`` (never overwriting, never into backup/recovery
folders).

Supported formats: ``ExportFormat.XLSX`` (``.xlsx``), ``ExportFormat.CSV`` (``.csv``), and ``ExportFormat.MARKDOWN``
(``.md``). Empty search results (``total_hits == 0``) write nothing and return ``NothingToExportSearch``.

All formats preserve exact verbatim Unicode in ``contexto_izquierdo``, ``coincidencia``, and ``contexto_derecho``
(including literal LF, U+2028, U+2029, NFD combining sequences, astral characters, and ZWJ sequences) and report exact
``total_hits``, ``exported_hits``, and ``truncated = (exported_hits < total_hits)`` honestly when hits exceed
``MAX_SEARCH_EXPORT_HITS = 50_000``. **Known CSV limitation:** ``cita_referencia`` (``{doc}:{cita}``, a per-document
hit ordinal) is written verbatim (not formula-protected), so spreadsheet programs may auto-parse values such as
``1:2`` as a time; XLSX keeps them as ``inlineStr`` and is unaffected.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Final

from aspicioqda.app.exports import write_export
from aspicioqda.app.retrieval_export import ExportRef
from aspicioqda.app.search import SearchHit
from aspicioqda.app.search_export import MAX_SEARCH_EXPORT_HITS, SearchExport, ShownSearch, search_export_snapshot
from aspicioqda.app.session import ProjectSession
from aspicioqda.domain.errors import ErrorCode, ValidationError
from aspicioqda.domain.ids import DocumentId
from aspicioqda.interchange.coded_quotations import (
    POSITION_NOTE,
    PRIVACY_NOTICE,
    ExportFormat,
    MarkdownWriter,
    Rendered,
    csv_field,
    md_fence,
    protect_cells,
)
from aspicioqda.interchange.retrieval_export import (
    FILTER_RULES,
    build_filter_sheet,
    filter_criteria_json,
)
from aspicioqda.interchange.xlsx_writer import (
    CellScalar,
    PreparedSheet,
    XlsxWorkbookResult,
    finalize_workbook_with_summary,
    prepare_tabular_sheet,
)
from aspicioqda.text.context import SideStatus, SplitStatus

SEARCH_FORMAT_VERSION: Final = 1

SEARCH_EXPORT_FORMATS: Final[frozenset[ExportFormat]] = frozenset(
    {ExportFormat.XLSX, ExportFormat.CSV, ExportFormat.MARKDOWN}
)

SEARCH_CSV_COLUMNS: Final = (
    "documento_id",
    "documento_nombre",
    "revision_id",
    "revision_numero",
    "revision_texto_sha256",
    "inicio_cp",
    "fin_cp",
    "longitud_cp",
    "contexto_izquierdo",
    "coincidencia",
    "contexto_derecho",
    "estado_contexto_izq",
    "estado_contexto_der",
    "inicio_divide_grafema",
    "fin_divide_grafema",
    "termino_busqueda",
    "ignorar_mayusculas",
    "ignorar_tildes",
    "palabra_completa",
    "filtro_activo",
    "criterios_filtro",
    "celdas_protegidas",
    "cita_referencia",
)

SEARCH_PROTECTED_COLUMNS: Final = frozenset(
    {
        "documento_nombre",
        "contexto_izquierdo",
        "coincidencia",
        "contexto_derecho",
        "termino_busqueda",
        "criterios_filtro",
    }
)

_SIDE_TOKEN: Final = {
    SideStatus.AVAILABLE: "disponible",
    SideStatus.UNAVAILABLE: "no_disponible",
}
_SPLIT_TOKEN: Final = {
    SplitStatus.NOT_SPLIT: "no",
    SplitStatus.SPLIT: "si",
    SplitStatus.UNDETERMINED: "sin_determinar",
}
_SPLIT_LABEL: Final = {
    SplitStatus.NOT_SPLIT: "no divide grafema",
    SplitStatus.SPLIT: "divide grafema",
    SplitStatus.UNDETERMINED: "sin determinar",
}


@dataclass(frozen=True, slots=True)
class SearchExportSummary:
    """A published KWIC search export (content-free: counts, size and digest)."""

    export_format: ExportFormat
    documents_searched: int
    documents_with_hits: int
    total_hits: int
    exported_hits: int
    truncated: bool
    filtered: bool
    protected_cells: int
    size: int
    sha256: str
    truncated_cells: int = 0


@dataclass(frozen=True, slots=True)
class NothingToExportSearch:
    """The search has zero matching hits: nothing was written."""

    export_format: ExportFormat
    filtered: bool


type SearchExportOutcome = SearchExportSummary | NothingToExportSearch


def _yes_no_ascii(value: bool) -> str:
    return "si" if value else "no"


def _yes_no_es(value: bool) -> str:
    return "s\u00ed" if value else "no"


def _truncation_note(export: SearchExport) -> str:
    return (
        f"Resultados recortados al l\u00edmite de exportaci\u00f3n ({MAX_SEARCH_EXPORT_HITS} coincidencias): "
        f"se exportaron {export.exported_hits} de {export.total_hits} coincidencias totales."
    )


def _hit_csv_cells(export: SearchExport, hit: SearchHit, filtered: str, criteria_json: str) -> dict[str, str]:
    anchor = hit.anchor
    return {
        "documento_id": hit.document_id,
        "documento_nombre": hit.document_name,
        "revision_id": anchor.revision_id,
        "revision_numero": str(hit.revision_seq),
        "revision_texto_sha256": anchor.text_sha256,
        "inicio_cp": str(anchor.start),
        "fin_cp": str(anchor.end),
        "longitud_cp": str(anchor.end - anchor.start),
        "contexto_izquierdo": hit.before.text,
        "coincidencia": hit.matched_text,
        "contexto_derecho": hit.after.text,
        "estado_contexto_izq": _SIDE_TOKEN[hit.before.status],
        "estado_contexto_der": _SIDE_TOKEN[hit.after.status],
        "inicio_divide_grafema": _SPLIT_TOKEN[hit.start_split],
        "fin_divide_grafema": _SPLIT_TOKEN[hit.end_split],
        "termino_busqueda": export.query.text,
        "ignorar_mayusculas": _yes_no_ascii(export.query.ignore_case),
        "ignorar_tildes": _yes_no_ascii(export.query.ignore_diacritics),
        "palabra_completa": _yes_no_ascii(export.query.whole_word),
        "filtro_activo": filtered,
        "criterios_filtro": criteria_json,
        "cita_referencia": f"{hit.document_number}:{hit.hit_number}",
    }


def _hit_xlsx_cells(export: SearchExport, hit: SearchHit, filtered: str, criteria_json: str) -> dict[str, CellScalar]:
    anchor = hit.anchor
    return {
        "documento_id": hit.document_id,
        "documento_nombre": hit.document_name,
        "revision_id": anchor.revision_id,
        "revision_numero": hit.revision_seq,
        "revision_texto_sha256": anchor.text_sha256,
        "inicio_cp": int(anchor.start),
        "fin_cp": int(anchor.end),
        "longitud_cp": int(anchor.end - anchor.start),
        "contexto_izquierdo": hit.before.text,
        "coincidencia": hit.matched_text,
        "contexto_derecho": hit.after.text,
        "estado_contexto_izq": _SIDE_TOKEN[hit.before.status],
        "estado_contexto_der": _SIDE_TOKEN[hit.after.status],
        "inicio_divide_grafema": _SPLIT_TOKEN[hit.start_split],
        "fin_divide_grafema": _SPLIT_TOKEN[hit.end_split],
        "termino_busqueda": export.query.text,
        "ignorar_mayusculas": _yes_no_ascii(export.query.ignore_case),
        "ignorar_tildes": _yes_no_ascii(export.query.ignore_diacritics),
        "palabra_completa": _yes_no_ascii(export.query.whole_word),
        "filtro_activo": filtered,
        "criterios_filtro": criteria_json,
        "cita_referencia": f"{hit.document_number}:{hit.hit_number}",
    }


# --- CSV -------------------------------------------------------------------------------------------------------------


def render_search_csv(export: SearchExport) -> Rendered:
    """Render KWIC search hits as RFC 4180 UTF-8 CSV (no BOM, CRLF) with explicit formula guard."""
    records = [",".join(csv_field(col) for col in SEARCH_CSV_COLUMNS)]
    protected_cells = 0
    filtered = _yes_no_ascii(not export.filter.is_empty)
    criteria_json = filter_criteria_json(export.filter)
    for hit in export.hits:
        raw = _hit_csv_cells(export, hit, filtered, criteria_json)
        fields, protected = protect_cells(raw, SEARCH_CSV_COLUMNS, SEARCH_PROTECTED_COLUMNS)
        protected_cells += protected
        records.append(",".join(csv_field(f) for f in fields))
    return Rendered("".join(record + "\r\n" for record in records), protected_cells)


# --- XLSX ------------------------------------------------------------------------------------------------------------


def render_search_xlsx(export: SearchExport) -> XlsxWorkbookResult:
    """Render KWIC search results as deterministic OOXML ``.xlsx`` (``Resumen``, ``Coincidencias KWIC``, and
    ``Criterios de filtro`` when scoped)."""
    filtered = _yes_no_ascii(not export.filter.is_empty)
    criteria_json = filter_criteria_json(export.filter)
    rows = [_hit_xlsx_cells(export, hit, filtered, criteria_json) for hit in export.hits]
    data_sheet = prepare_tabular_sheet(
        "Coincidencias KWIC",
        SEARCH_CSV_COLUMNS,
        rows,
        protected_columns=SEARCH_PROTECTED_COLUMNS,
        auto_filter=True,
        freeze_header=True,
    )
    extra_sheets: list[PreparedSheet] = [data_sheet]
    if not export.filter.is_empty:
        extra_sheets.append(build_filter_sheet(export.filter))

    summary_rows: list[tuple[str, CellScalar]] = [
        ("Formato", "Exportaci\u00f3n de resultados de b\u00fasqueda KWIC (XLSX)"),
        ("Versi\u00f3n del formato", SEARCH_FORMAT_VERSION),
        ("Aviso de privacidad", PRIVACY_NOTICE),
        ("Posiciones", POSITION_NOTE),
        ("Proyecto", export.project_name),
        ("Identificador del proyecto", export.project_id),
    ]
    if export.project_description:
        summary_rows.append(("Descripci\u00f3n del proyecto", export.project_description))
    summary_rows.extend(
        [
            ("T\u00e9rmino de b\u00fasqueda", export.query.text),
            ("Ignorar may\u00fasculas", _yes_no_es(export.query.ignore_case)),
            ("Ignorar tildes", _yes_no_es(export.query.ignore_diacritics)),
            ("Palabra completa", _yes_no_es(export.query.whole_word)),
            ("Ancho de contexto KWIC (puntos de c\u00f3digo por lado)", export.query.kwic_width),
            ("Filtro de alcance activo", _yes_no_es(not export.filter.is_empty)),
        ]
    )
    if not export.filter.is_empty:
        summary_rows.append(("Reglas del filtro", FILTER_RULES))
    summary_rows.extend(
        [
            ("Documentos en el alcance", export.documents_searched),
            ("Documentos del proyecto", export.documents_total),
            ("Documentos con coincidencias", export.documents_with_hits),
            ("Coincidencias totales", export.total_hits),
            ("Coincidencias exportadas", export.exported_hits),
            ("Exportaci\u00f3n recortada por l\u00edmite de coincidencias", _yes_no_es(export.truncated)),
        ]
    )
    if export.truncated:
        summary_rows.append(("Aviso sobre l\u00edmite de coincidencias", _truncation_note(export)))
    return finalize_workbook_with_summary(summary_rows, extra_sheets)


# --- Markdown --------------------------------------------------------------------------------------------------------


def _markdown_filter(w: MarkdownWriter, export: SearchExport) -> None:
    def ref(kind: str, item: ExportRef, index: int) -> str:
        return f"{w.value(item.name, f'Nombre del {kind} del filtro {index}')} (`{item.ref_id}`)"

    flt = export.filter
    for idx, item in enumerate(flt.documents, start=1):
        w.lines.append(f"  - Documento elegido: {ref('documento', item, idx)}")
    for idx, item in enumerate(flt.groups, start=1):
        w.lines.append(f"  - Grupo elegido: {ref('grupo', item, idx)}")
    for idx, cond in enumerate(flt.conditions, start=1):
        shown = [
            f"\u00ab{w.value(val, f'Valor {i} del atributo {idx} del filtro')}\u00bb"
            for i, val in enumerate(cond.values, start=1)
        ]
        values = ", ".join([*shown, *(["(sin valor)"] if cond.include_missing else [])])
        w.lines.append(
            f"  - Atributo: {ref('atributo', cond.attribute, idx)}, tipo {cond.value_type}; valores aceptados: {values}"
        )


def render_search_markdown(export: SearchExport) -> Rendered:
    """Render KWIC search results as deterministic UTF-8 Markdown (no BOM, LF)."""
    w = MarkdownWriter()
    w.lines += [
        "# Exportaci\u00f3n de resultados de b\u00fasqueda (KWIC)",
        "",
        f"Generado por AspicioQDA: exportaci\u00f3n de b\u00fasqueda KWIC, versi\u00f3n {SEARCH_FORMAT_VERSION}.",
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
        "## B\u00fasqueda",
        "",
        f"- T\u00e9rmino buscado: {w.value(export.query.text, 'T\u00e9rmino buscado')}",
        f"- Ignorar may\u00fasculas: {_yes_no_es(export.query.ignore_case)}",
        f"- Ignorar tildes: {_yes_no_es(export.query.ignore_diacritics)}",
        f"- Palabra completa: {_yes_no_es(export.query.whole_word)}",
        f"- Ancho de contexto KWIC: {export.query.kwic_width} puntos de c\u00f3digo por lado",
    ]
    if export.filter.is_empty:
        w.lines.append("- Alcance: todos los documentos del proyecto")
    else:
        w.lines.append("- Alcance: filtro activo")
        _markdown_filter(w, export)
    w.lines += [
        f"- Documentos buscados: {export.documents_searched} de {export.documents_total}",
        f"- Documentos con coincidencias: {export.documents_with_hits}",
        f"- Coincidencias totales: {export.total_hits}",
        f"- Coincidencias exportadas: {export.exported_hits}",
    ]
    if export.truncated:
        w.lines.append(f"- **Aviso de recorte:** {_truncation_note(export)}")
    w.flush_blocks()
    w.lines += [
        "",
        "## C\u00f3mo leer este archivo",
        "",
        f"- {POSITION_NOTE}",
        "- Cada coincidencia y sus bloques de contexto se muestran en bloques de c\u00f3digo delimitados y se "
        "reproducen exactamente como est\u00e1n guardados (la exportaci\u00f3n a\u00f1ade un \u00fanico salto de "
        "l\u00ednea al final de cada bloque).",
    ]
    if not export.filter.is_empty:
        w.lines.append(f"- {FILTER_RULES}")

    # Group exported hits by document in encounter order
    by_doc: dict[DocumentId, list[SearchHit]] = {}
    doc_names: dict[DocumentId, str] = {}
    for hit in export.hits:
        by_doc.setdefault(hit.document_id, []).append(hit)
        doc_names[hit.document_id] = hit.document_name
    doc_total_map = {dc.document_id: dc.hit_count for dc in export.document_counts}

    total_docs = len(by_doc)
    for d_idx, (doc_id, doc_hits) in enumerate(by_doc.items(), start=1):
        total_in_doc = doc_total_map.get(doc_id, len(doc_hits))
        w.lines += [
            "",
            f"## Documento {d_idx} de {total_docs}",
            "",
            f"- Nombre: {w.value(doc_names[doc_id], f'Nombre del documento {d_idx}')}",
            f"- Identificador: `{doc_id}`",
            f"- Coincidencias exportadas en este documento: {len(doc_hits)} (de {total_in_doc} totales)",
        ]
        w.flush_blocks()
        for h_idx, hit in enumerate(doc_hits, start=1):
            label = f"{d_idx}.{h_idx}"
            anchor = hit.anchor
            w.lines += [
                "",
                f"### Coincidencia {label}",
                "",
                f"- Revisi\u00f3n: `{anchor.revision_id}` (n.\u00ba {hit.revision_seq}; "
                f"SHA-256 `{anchor.text_sha256}`)",
                f"- Posici\u00f3n: inicio {anchor.start}, fin {anchor.end} "
                f"({anchor.end - anchor.start} puntos de c\u00f3digo)",
                f"- Bordes de grafema: inicio {_SPLIT_LABEL[hit.start_split]}; fin {_SPLIT_LABEL[hit.end_split]}",
            ]
            if hit.before.status is SideStatus.UNAVAILABLE:
                w.lines += ["", f"Contexto izquierdo {label}: no disponible."]
            elif not hit.before.text:
                w.lines += ["", f"Contexto izquierdo {label}: (inicio del documento)."]
            else:
                w.lines += ["", f"Contexto izquierdo {label}:", "", md_fence(hit.before.text)]

            w.lines += ["", f"Coincidencia {label}:", "", md_fence(hit.matched_text)]

            if hit.after.status is SideStatus.UNAVAILABLE:
                w.lines += ["", f"Contexto derecho {label}: no disponible."]
            elif not hit.after.text:
                w.lines += ["", f"Contexto derecho {label}: (final del documento)."]
            else:
                w.lines += ["", f"Contexto derecho {label}:", "", md_fence(hit.after.text)]

    return Rendered("\n".join(w.lines) + "\n")


# --- service ---------------------------------------------------------------------------------------------------------


def export_search_results(
    session: ProjectSession, target: Path, export_format: ExportFormat, shown: ShownSearch
) -> SearchExportOutcome:
    """Snapshot, render and publish KWIC search results (XLSX, CSV, or Markdown). Read-only for the project."""
    if export_format not in SEARCH_EXPORT_FORMATS:
        raise ValidationError(
            ErrorCode.CONSTRAINT_VIOLATION, detail={"field": "export_format", "reason": "unsupported_format"}
        )
    if target.suffix.lower() != f".{export_format.value}":
        raise ValidationError(ErrorCode.INVALID_FILE_NAME, detail={"reason": "export_suffix"})
    snapshot = search_export_snapshot(session, shown)
    filtered = not snapshot.filter.is_empty
    if snapshot.total_hits == 0:
        return NothingToExportSearch(export_format, filtered)
    if export_format is ExportFormat.XLSX:
        workbook = render_search_xlsx(snapshot)
        published = write_export(session, target, workbook.data)
        return SearchExportSummary(
            export_format=export_format,
            documents_searched=snapshot.documents_searched,
            documents_with_hits=snapshot.documents_with_hits,
            total_hits=snapshot.total_hits,
            exported_hits=snapshot.exported_hits,
            truncated=snapshot.truncated,
            filtered=filtered,
            protected_cells=workbook.protected_cells,
            size=published.size,
            sha256=published.sha256,
            truncated_cells=workbook.truncated_cells,
        )
    rendered = render_search_csv(snapshot) if export_format is ExportFormat.CSV else render_search_markdown(snapshot)
    published = write_export(session, target, rendered.text.encode("utf-8"))
    return SearchExportSummary(
        export_format=export_format,
        documents_searched=snapshot.documents_searched,
        documents_with_hits=snapshot.documents_with_hits,
        total_hits=snapshot.total_hits,
        exported_hits=snapshot.exported_hits,
        truncated=snapshot.truncated,
        filtered=filtered,
        protected_cells=rendered.protected_cells,
        size=published.size,
        sha256=published.sha256,
    )
