"""Comparative retrieval export, version 1: XLSX, CSV and Markdown (Milestone A12 / A12.1; D2).

``export_comparative_retrieval(session, target, export_format, shown)`` takes one consistent read-only snapshot
(``app.comparative_export.comparative_export_snapshot``), verifying full equality against ``shown.result`` and every
quotation's revision digest and snapshot before rendering and publishing atomically via ``app.exports.write_export``.

Supported formats: ``ExportFormat.XLSX`` (``.xlsx``), ``ExportFormat.CSV`` (``.csv``), and ``ExportFormat.MARKDOWN``
(``.md``). When the comparison has zero quotations across all slices (``union_distinct_quotations == 0``), nothing is
written and ``NothingToExportComparison`` is returned.

Key guarantees:

- **Zero silent deduplication:** documents belonging to multiple selected groups appear in every matching slice;
  overlap transparency counts (``union_distinct_quotations``, ``sum_slice_quotations``, ``overlapping_documents``,
  ``overlapping_quotations``) are stated explicitly.
- **Exact slice order and completeness:** user slice order ``1..K``, empty slices, and explicit ``Sin valor`` slices
  are preserved intact in ``Segmentos`` (XLSX) and in the Markdown summary table and ``## Segmento i de K`` sections.
- **Known CSV limitation:** ``cita_referencia`` is written verbatim (not formula-protected), so spreadsheet programs
  may auto-parse values such as ``1:2`` as a time; XLSX keeps them as ``inlineStr`` and is unaffected.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Final

from aspicioqda.app.comparative_export import (
    ComparativeExport,
    ExportComparativeSlice,
    ShownComparison,
    comparative_export_snapshot,
)
from aspicioqda.app.exports import write_export
from aspicioqda.app.retrieval import MatchKind
from aspicioqda.app.retrieval_export import RetrievedExportCoding
from aspicioqda.app.session import ProjectSession
from aspicioqda.domain.comparative import ComparisonAxis
from aspicioqda.domain.errors import ErrorCode, ValidationError
from aspicioqda.interchange.coded_quotations import (
    CSV_COLUMNS,
    POSITION_NOTE,
    PRIVACY_NOTICE,
    PROTECTED_COLUMNS,
    ExportFormat,
    MarkdownWriter,
    Rendered,
    base_csv_cells,
    base_xlsx_cells,
    csv_field,
    md_fence,
    md_inline,
    needs_block,
    position_text,
    protect_cells,
)
from aspicioqda.interchange.retrieval_export import (
    MATCH_CSV,
    MATCH_LABEL,
    NOT_CODABLE_NOTE,
    PATH_SEPARATOR,
    SCOPE_NOTE,
)
from aspicioqda.interchange.xlsx_writer import (
    CellScalar,
    XlsxWorkbookResult,
    finalize_workbook_with_summary,
    prepare_tabular_sheet,
)

COMPARATIVE_FORMAT_VERSION: Final = 1

COMPARATIVE_EXPORT_FORMATS: Final[frozenset[ExportFormat]] = frozenset(
    {ExportFormat.XLSX, ExportFormat.CSV, ExportFormat.MARKDOWN}
)

COMPARATIVE_SLICE_COLUMNS: Final = (
    "segmento_indice",
    "segmento_tipo",
    "segmento_id",
    "segmento_etiqueta",
    "segmento_sin_valor",
    "documentos_en_segmento",
    "documentos_con_citas",
    "citas_en_segmento",
    "citas_directas",
    "citas_solo_subcodigos",
    "codificaciones_coincidentes",
)

COMPARATIVE_CSV_COLUMNS: Final = (
    "segmento_indice",
    "segmento_tipo",
    "segmento_id",
    "segmento_valor",
    "segmento_sin_valor",
    *CSV_COLUMNS[:-1],  # the original Stage 5.5 columns, without the trailing cita_referencia
    "coincidencia",
    "profundidad_subcodigo",
    "ruta_codigo",
    "codigo_seleccionado_id",
    "incluye_subcodigos",
    "cita_referencia",
)

COMPARATIVE_SLICE_PROTECTED_COLUMNS: Final = frozenset({"segmento_etiqueta"})
COMPARATIVE_PROTECTED_COLUMNS: Final = PROTECTED_COLUMNS | {"segmento_valor", "ruta_codigo"}

OVERLAP_NOTE: Final = (
    "Los documentos que pertenecen a varios grupos seleccionados aparecen en cada segmento correspondiente sin "
    "deduplicaci\u00f3n silenciosa; consulte la uni\u00f3n de citas distintas y los recuentos de solapamiento en el "
    "resumen."
)


@dataclass(frozen=True, slots=True)
class ComparativeExportSummary:
    """A published comparative retrieval export (content-free: counts, size and digest)."""

    export_format: ExportFormat
    slices: int
    union_distinct_quotations: int
    sum_slice_quotations: int
    overlapping_documents: int
    overlapping_quotations: int
    exported_rows: int
    protected_cells: int
    size: int
    sha256: str
    truncated_cells: int = 0


@dataclass(frozen=True, slots=True)
class NothingToExportComparison:
    """The comparison has zero quotations across all slices: nothing was written."""

    export_format: ExportFormat
    slices: int


type ComparativeExportOutcome = ComparativeExportSummary | NothingToExportComparison


def _yes_no_ascii(value: bool) -> str:
    return "si" if value else "no"


def _yes_no_es(value: bool) -> str:
    return "s\u00ed" if value else "no"


def _slice_type(axis: ComparisonAxis) -> str:
    return "grupo" if axis is ComparisonAxis.GROUPS else "atributo"


def _slice_id(export: ComparativeExport, sl: ExportComparativeSlice) -> str:
    if export.axis is ComparisonAxis.GROUPS:
        assert sl.group_id is not None
        return sl.group_id
    assert export.attribute_id is not None
    return export.attribute_id


def _slice_value(export: ComparativeExport, sl: ExportComparativeSlice) -> str:
    if export.axis is ComparisonAxis.GROUPS:
        return sl.label
    if sl.is_missing:
        return ""
    return sl.canonical_value or ""


def _path(c: RetrievedExportCoding) -> str:
    return PATH_SEPARATOR.join(c.path)


# --- CSV -------------------------------------------------------------------------------------------------------------


def render_comparative_csv(export: ComparativeExport) -> Rendered:
    """Render comparative retrieval rows as RFC 4180 UTF-8 CSV (no BOM, CRLF) with 32 columns and formula guard."""
    records = [",".join(csv_field(col) for col in COMPARATIVE_CSV_COLUMNS)]
    protected_cells = 0
    axis_type = _slice_type(export.axis)
    include_token = _yes_no_ascii(export.include_subcodes)

    for sl in export.slices:
        sid = _slice_id(export, sl)
        sval = _slice_value(export, sl)
        smissing = _yes_no_ascii(sl.is_missing)
        for document in sl.documents:
            for q in document.quotations:
                for c in q.codings:
                    assert isinstance(c, RetrievedExportCoding)
                    raw = base_csv_cells(document, q, c)
                    raw["segmento_indice"] = str(sl.slice_index)
                    raw["segmento_tipo"] = axis_type
                    raw["segmento_id"] = sid
                    raw["segmento_valor"] = sval
                    raw["segmento_sin_valor"] = smissing
                    raw["coincidencia"] = MATCH_CSV[c.match]
                    raw["profundidad_subcodigo"] = str(c.depth)
                    raw["ruta_codigo"] = _path(c)
                    raw["codigo_seleccionado_id"] = export.code_id
                    raw["incluye_subcodigos"] = include_token
                    fields, protected = protect_cells(raw, COMPARATIVE_CSV_COLUMNS, COMPARATIVE_PROTECTED_COLUMNS)
                    protected_cells += protected
                    records.append(",".join(csv_field(f) for f in fields))

    return Rendered("".join(record + "\r\n" for record in records), protected_cells)


# --- XLSX ------------------------------------------------------------------------------------------------------------


def render_comparative_xlsx(export: ComparativeExport) -> XlsxWorkbookResult:
    """Render comparative retrieval as deterministic OOXML ``.xlsx`` (``Resumen``, ``Segmentos``,
    ``Citas por segmento``)."""
    axis_type = _slice_type(export.axis)
    include_token = _yes_no_ascii(export.include_subcodes)

    slice_rows: list[dict[str, CellScalar]] = [
        {
            "segmento_indice": sl.slice_index,
            "segmento_tipo": axis_type,
            "segmento_id": _slice_id(export, sl),
            "segmento_etiqueta": sl.label,
            "segmento_sin_valor": _yes_no_ascii(sl.is_missing),
            "documentos_en_segmento": sl.documents_in_slice,
            "documentos_con_citas": sl.documents_with_results,
            "citas_en_segmento": sl.total_quotations,
            "citas_directas": sl.direct_quotations,
            "citas_solo_subcodigos": sl.subcode_only_quotations,
            "codificaciones_coincidentes": sl.matching_codings,
        }
        for sl in export.slices
    ]
    slices_sheet = prepare_tabular_sheet(
        "Segmentos",
        COMPARATIVE_SLICE_COLUMNS,
        slice_rows,
        protected_columns=COMPARATIVE_SLICE_PROTECTED_COLUMNS,
        auto_filter=True,
        freeze_header=True,
    )

    detail_rows: list[dict[str, CellScalar]] = []
    for sl in export.slices:
        sid = _slice_id(export, sl)
        sval = _slice_value(export, sl)
        smissing = _yes_no_ascii(sl.is_missing)
        for document in sl.documents:
            for q in document.quotations:
                for c in q.codings:
                    assert isinstance(c, RetrievedExportCoding)
                    raw = base_xlsx_cells(document, q, c)
                    raw["segmento_indice"] = sl.slice_index
                    raw["segmento_tipo"] = axis_type
                    raw["segmento_id"] = sid
                    raw["segmento_valor"] = sval
                    raw["segmento_sin_valor"] = smissing
                    raw["coincidencia"] = MATCH_CSV[c.match]
                    raw["profundidad_subcodigo"] = c.depth
                    raw["ruta_codigo"] = _path(c)
                    raw["codigo_seleccionado_id"] = export.code_id
                    raw["incluye_subcodigos"] = include_token
                    detail_rows.append(raw)

    detail_sheet = prepare_tabular_sheet(
        "Citas por segmento",
        COMPARATIVE_CSV_COLUMNS,
        detail_rows,
        protected_columns=COMPARATIVE_PROTECTED_COLUMNS,
        auto_filter=True,
        freeze_header=True,
    )

    summary_rows: list[tuple[str, CellScalar]] = [
        ("Formato", "Exportaci\u00f3n de recuperaci\u00f3n comparativa (XLSX)"),
        ("Versi\u00f3n del formato", COMPARATIVE_FORMAT_VERSION),
        ("Aviso de privacidad", PRIVACY_NOTICE),
        ("Alcance", SCOPE_NOTE),
        ("Solapamiento entre segmentos", OVERLAP_NOTE),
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
            ("Incluye subc\u00f3digos", _yes_no_es(export.include_subcodes)),
            ("Subc\u00f3digos descendientes", export.descendant_codes),
        ]
    )
    if not export.code_is_codable:
        summary_rows.append(("Nota sobre categor\u00eda", NOT_CODABLE_NOTE))
    summary_rows.append(
        ("Eje de comparaci\u00f3n", "Grupos de documentos" if export.axis is ComparisonAxis.GROUPS else "Atributo")
    )
    if export.axis is ComparisonAxis.ATTRIBUTE:
        assert (
            export.attribute_id is not None and export.attribute_name is not None and export.attribute_type is not None
        )
        summary_rows.extend(
            [
                ("Atributo comparado", export.attribute_name),
                ("Identificador del atributo", export.attribute_id),
                ("Tipo de atributo", str(export.attribute_type)),
            ]
        )
    summary_rows.extend(
        [
            ("Segmentos comparados", len(export.slices)),
            ("Documentos del proyecto", export.documents_total),
            ("Citas del mismo c\u00f3digo en todo el proyecto", export.unfiltered_total_quotations),
            ("Citas distintas en la uni\u00f3n de segmentos", export.union_distinct_quotations),
            ("Suma de citas entre segmentos (sin deduplicar)", export.sum_slice_quotations),
            ("Documentos solapados (en 2 o m\u00e1s segmentos)", export.overlapping_documents),
            ("Citas solapadas (en 2 o m\u00e1s segmentos)", export.overlapping_quotations),
            ("Filas de codificaciones exportadas", export.exported_row_count),
        ]
    )
    return finalize_workbook_with_summary(summary_rows, (slices_sheet, detail_sheet))


# --- Markdown --------------------------------------------------------------------------------------------------------


def _table_label(sl: ExportComparativeSlice) -> str:
    if sl.is_missing:
        return "Sin valor"
    if needs_block(sl.label):
        return f"v\u00e9ase Segmento {sl.slice_index}"
    return md_inline(sl.label)


def render_comparative_markdown(export: ComparativeExport) -> Rendered:
    """Render comparative retrieval as deterministic UTF-8 Markdown (no BOM, LF)."""
    w = MarkdownWriter()
    axis_label = "Grupos de documentos" if export.axis is ComparisonAxis.GROUPS else "Atributo"
    w.lines += [
        "# Exportaci\u00f3n de recuperaci\u00f3n comparativa",
        "",
        f"Generado por AspicioQDA: exportaci\u00f3n comparativa, versi\u00f3n {COMPARATIVE_FORMAT_VERSION}.",
        "",
        f"> **Aviso de privacidad:** {PRIVACY_NOTICE}",
        "",
        f"> **Nota sobre solapamiento:** {OVERLAP_NOTE}",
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
        "## Comparaci\u00f3n",
        "",
        f"- C\u00f3digo seleccionado: {w.value(export.code_name, 'Nombre del c\u00f3digo seleccionado')} "
        f"(`{export.code_id}`)",
        "- Subc\u00f3digos: "
        + (f"incluidos ({export.descendant_codes} subc\u00f3digos)" if export.include_subcodes else "no incluidos"),
    ]
    if not export.code_is_codable:
        w.lines.append(f"- {NOT_CODABLE_NOTE}")
    w.lines.append(f"- Eje de comparaci\u00f3n: {axis_label}")
    if export.axis is ComparisonAxis.ATTRIBUTE:
        assert (
            export.attribute_id is not None and export.attribute_name is not None and export.attribute_type is not None
        )
        w.lines.append(
            f"- Atributo comparado: {w.value(export.attribute_name, 'Nombre del atributo comparado')} "
            f"(`{export.attribute_id}`, tipo {export.attribute_type})"
        )
    w.lines += [
        f"- Segmentos comparados: {len(export.slices)}",
        f"- Documentos del proyecto: {export.documents_total}",
        f"- Citas del mismo c\u00f3digo en todo el proyecto: {export.unfiltered_total_quotations}",
        f"- Citas distintas en la uni\u00f3n de segmentos: {export.union_distinct_quotations}",
        f"- Suma de citas entre segmentos (sin deduplicar): {export.sum_slice_quotations}",
        f"- Documentos solapados (en 2 o m\u00e1s segmentos): {export.overlapping_documents}",
        f"- Citas solapadas (en 2 o m\u00e1s segmentos): {export.overlapping_quotations}",
    ]
    w.flush_blocks()

    w.lines += [
        "",
        "## Resumen de segmentos",
        "",
        "| Segmento | Etiqueta | Sin valor | Documentos | Documentos con citas | Citas | Directas"
        " | Solo subc\u00f3digos | Codificaciones |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for sl in export.slices:
        w.lines.append(
            f"| {sl.slice_index} | {_table_label(sl)} | {_yes_no_es(sl.is_missing)} | {sl.documents_in_slice} | "
            f"{sl.documents_with_results} | {sl.total_quotations} | {sl.direct_quotations} | "
            f"{sl.subcode_only_quotations} | {sl.matching_codings} |"
        )

    w.lines += [
        "",
        "## C\u00f3mo leer este archivo",
        "",
        f"- {SCOPE_NOTE}",
        f"- {POSITION_NOTE}",
        "- El texto de cada cita est\u00e1 en un bloque de c\u00f3digo delimitado y se reproduce exactamente como "
        "est\u00e1 guardado; su sintaxis Markdown no se interpreta. La exportaci\u00f3n a\u00f1ade un \u00fanico "
        "salto de l\u00ednea al final del bloque, que no forma parte de la cita.",
    ]

    total_slices = len(export.slices)
    for sl in export.slices:
        sid = _slice_id(export, sl)
        w.lines += [
            "",
            f"## Segmento {sl.slice_index} de {total_slices}",
            "",
            f"- Tipo: {_slice_type(export.axis)}",
            f"- Identificador: `{sid}`",
            f"- Etiqueta: {w.value(sl.label, f'Etiqueta del segmento {sl.slice_index}')}",
            f"- Sin valor: {_yes_no_es(sl.is_missing)}",
            f"- Documentos en el segmento: {sl.documents_in_slice}",
            f"- Documentos con citas: {sl.documents_with_results}",
            f"- Citas en el segmento: {sl.total_quotations} "
            f"(directas: {sl.direct_quotations}; solo subc\u00f3digos: {sl.subcode_only_quotations})",
            f"- Codificaciones coincidentes: {sl.matching_codings}",
        ]
        w.flush_blocks()
        if not sl.documents:
            w.lines += ["", "Sin citas en este segmento."]
            continue
        total_docs = len(sl.documents)
        for d_idx, document in enumerate(sl.documents, start=1):
            doc_label = f"{sl.slice_index}.{d_idx}"
            w.lines += [
                "",
                f"### Documento {d_idx} de {total_docs} (segmento {sl.slice_index})",
                "",
                f"- Nombre: {w.value(document.name, f'Nombre del documento {doc_label}')}",
                f"- Identificador: `{document.document_id}`",
                f"- Citas en este segmento: {len(document.quotations)}",
            ]
            w.flush_blocks()
            for q_idx, q in enumerate(document.quotations, start=1):
                q_label = f"{sl.slice_index}.{d_idx}.{q_idx}"
                w.lines += [
                    "",
                    f"#### Cita {q_label}",
                    "",
                    f"- Identificador: `{q.quotation_id}`",
                    f"- Revisi\u00f3n: `{q.revision_id}` (n\u00famero {q.revision_seq}; SHA-256 del texto "
                    f"`{q.revision_text_sha256}`)",
                    f"- Posici\u00f3n: {position_text(q)}",
                    f"- Creada: {q.created_at}, por "
                    f"{w.value(q.created_by_name, f'Autor\u00eda de la cita {q_label}')} (`{q.created_by}`)",
                    f"- Codificaciones coincidentes ({len(q.codings)}):",
                ]
                for c_idx, c in enumerate(q.codings, start=1):
                    assert isinstance(c, RetrievedExportCoding)
                    c_label = f"{q_label}.{c_idx}"
                    how = MATCH_LABEL[c.match]
                    if c.match is MatchKind.SUBCODE:
                        path = PATH_SEPARATOR.join(
                            w.value(name, f"Ruta del c\u00f3digo {c_label}, nivel {lvl}")
                            for lvl, name in enumerate(c.path)
                        )
                        how += f"; nivel {c.depth}; ruta: {path}"
                    w.lines.append(
                        f"  {c_idx}. {w.value(c.code_name, f'Nombre del c\u00f3digo {c_label}')} \u2014 {how} "
                        f"(c\u00f3digo `{c.code_id}`; codificaci\u00f3n `{c.coding_id}`, aplicada {c.created_at} por "
                        f"{w.value(c.created_by_name, f'Autor\u00eda de la codificaci\u00f3n {c_label}')} "
                        f"(`{c.created_by}`))"
                    )
                w.flush_blocks()
                if q.comment:
                    w.lines += ["", f"Comentario de la cita {q_label}:", "", md_fence(q.comment)]
                w.lines += ["", f"Texto de la cita {q_label}:", "", md_fence(q.text_snapshot)]

    return Rendered("\n".join(w.lines) + "\n")


# --- service ---------------------------------------------------------------------------------------------------------


def export_comparative_retrieval(
    session: ProjectSession, target: Path, export_format: ExportFormat, shown: ShownComparison
) -> ComparativeExportOutcome:
    """Snapshot, render and publish a comparative retrieval (XLSX, CSV, or Markdown). Read-only for the project."""
    if export_format not in COMPARATIVE_EXPORT_FORMATS:
        raise ValidationError(
            ErrorCode.CONSTRAINT_VIOLATION, detail={"field": "export_format", "reason": "unsupported_format"}
        )
    if target.suffix.lower() != f".{export_format.value}":
        raise ValidationError(ErrorCode.INVALID_FILE_NAME, detail={"reason": "export_suffix"})
    snapshot = comparative_export_snapshot(session, shown)
    if snapshot.union_distinct_quotations == 0:
        return NothingToExportComparison(export_format, len(snapshot.slices))
    if export_format is ExportFormat.XLSX:
        workbook = render_comparative_xlsx(snapshot)
        published = write_export(session, target, workbook.data)
        return ComparativeExportSummary(
            export_format=export_format,
            slices=len(snapshot.slices),
            union_distinct_quotations=snapshot.union_distinct_quotations,
            sum_slice_quotations=snapshot.sum_slice_quotations,
            overlapping_documents=snapshot.overlapping_documents,
            overlapping_quotations=snapshot.overlapping_quotations,
            exported_rows=snapshot.exported_row_count,
            protected_cells=workbook.protected_cells,
            size=published.size,
            sha256=published.sha256,
            truncated_cells=workbook.truncated_cells,
        )
    rendered = (
        render_comparative_csv(snapshot) if export_format is ExportFormat.CSV else render_comparative_markdown(snapshot)
    )
    published = write_export(session, target, rendered.text.encode("utf-8"))
    return ComparativeExportSummary(
        export_format=export_format,
        slices=len(snapshot.slices),
        union_distinct_quotations=snapshot.union_distinct_quotations,
        sum_slice_quotations=snapshot.sum_slice_quotations,
        overlapping_documents=snapshot.overlapping_documents,
        overlapping_quotations=snapshot.overlapping_quotations,
        exported_rows=snapshot.exported_row_count,
        protected_cells=rendered.protected_cells,
        size=published.size,
        sha256=published.sha256,
    )
