"""Spanish texts for coded-quotation, codebook, retrieval and REFI-QDA exports."""

from dataclasses import dataclass
from typing import Final

from aspicioqda.interchange.codebook import CodebookSummary
from aspicioqda.interchange.coded_quotations import ExportSummary
from aspicioqda.interchange.comparative_export import ComparativeExportSummary
from aspicioqda.interchange.memo_export import MemoExportSummary
from aspicioqda.interchange.refi_export import RefiExportSummary
from aspicioqda.interchange.retrieval_export import RetrievalExportSummary
from aspicioqda.interchange.search_export import SearchExportSummary
from aspicioqda.ui.messages_project import ErrorInfoLike, _count
from aspicioqda.ui.messages_retrieval import CONTEXT_INTEGRITY, RETRIEVAL_HIERARCHY_DAMAGED, ContextErrorLike

EXPORT_DIALOG_TITLE: Final = "Exportar resultados (el archivo contendr\u00e1 texto literal de la investigaci\u00f3n)"
EXPORT_STARTED: Final = (
    "Exportaci\u00f3n iniciada\u2026 El archivo contendr\u00e1 texto literal de la investigaci\u00f3n; "
    "el proyecto no se modifica."
)
NOTHING_TO_EXPORT: Final = "No hay citas codificadas para exportar. No se cre\u00f3 ning\u00fan archivo."
EXPORT_PRIVACY: Final = (
    "Recuerde: el archivo contiene texto literal de la investigaci\u00f3n; "
    "gu\u00e1rdelo y comp\u00e1rtalo con la misma protecci\u00f3n que el proyecto."
)
FORMAT_NAMES: Final = {"md": "Markdown", "csv": "CSV", "txt": "texto", "xlsx": "XLSX"}
EXPORT_ERRORS: Final = {
    "ALREADY_EXISTS": "Ya existe un archivo con ese nombre. No se reemplaz\u00f3: elija otro nombre.",
    "ACCESS_DENIED": "No hay permiso para escribir en esa carpeta o archivo. No se export\u00f3 nada.",
    "NOT_FOUND": "La carpeta de destino no existe. No se export\u00f3 nada.",
    "DISK_FULL": "El disco est\u00e1 lleno. No se cre\u00f3 el archivo de destino.",
    "INVALID_FILE_NAME": (
        "Ese destino no se puede usar: el nombre debe terminar en la extensi\u00f3n correspondiente al formato "
        "elegido (.md, .csv, .txt, .xlsx o .qdpx), y no puede estar dentro de las carpetas de copias de seguridad "
        "o de recuperaci\u00f3n del proyecto."
    ),
}


def _export_xlsx_formula_protection_note(protected_cells: int) -> str:
    if protected_cells == 1:
        head = "1 celda del libro XLSX se protegi\u00f3"
    else:
        head = f"{protected_cells} celdas del libro XLSX se protegieron"
    return (
        f" {head} como texto literal contra evaluaci\u00f3n de f\u00f3rmulas (columna celdas_protegidas) "
        "sin alterar el texto guardado."
    )


INVALID_FORMAT_SUFFIX_ERROR: Final = (
    "Ese destino no se puede usar: el nombre debe terminar en .xlsx, .csv o .md seg\u00fan el formato. "
    "No se export\u00f3 nada. (INVALID_FILE_NAME)"
)


@dataclass(frozen=True, slots=True)
class _ExportCountSpec:
    codings: int
    quotations: int
    documents: int
    coding_labels: tuple[str, str]


@dataclass(frozen=True, slots=True)
class _ExportNoteSpec:
    export_format: str
    protected_cells: int
    truncated_cells: int


@dataclass(frozen=True, slots=True)
class _RefusalSpec:
    changed_token: str
    changed_text: str
    specialist_integrity: bool


def _export_count_text(spec: _ExportCountSpec) -> str:
    singular, plural = spec.coding_labels
    return (
        f"{_count(spec.codings, singular, plural)} de "
        f"{_count(spec.quotations, 'cita', 'citas')} en "
        f"{_count(spec.documents, 'documento', 'documentos')}"
    )


def _finish_export_text(text: str, notes: _ExportNoteSpec) -> str:
    text += _export_formula_protection_note(notes.export_format, notes.protected_cells, include_exact_alt=True)
    text += _export_xlsx_truncation_note(notes.truncated_cells)
    return f"{text} {EXPORT_PRIVACY}"


def _refusal_integrity_text(error: ContextErrorLike, reason: str | None, spec: _RefusalSpec) -> str | None:
    if spec.specialist_integrity:
        return _export_integrity_error_text(error, reason)
    if error.integrity:
        return f"{CONTEXT_INTEGRITY} ({error.code})"
    return None


def _export_refusal_text(error: ContextErrorLike, reason: str | None, spec: _RefusalSpec) -> str | None:
    if _is_non_internal_constraint_change(error, reason, spec.changed_token):
        return spec.changed_text
    integrity = _refusal_integrity_text(error, reason, spec)
    if integrity is not None:
        return integrity
    if _is_non_internal_export_suffix_error(error, reason):
        return INVALID_FORMAT_SUFFIX_ERROR
    return None


def _csv_formula_protection_cells(protected_cells: int) -> str:
    """Singular/plural wording of the CSV apostrophe guard for formula-like user-text cells."""
    if protected_cells == 1:
        return (
            " 1 celda del CSV empieza ahora por un ap\u00f3strofo para que las hojas de c\u00e1lculo no la "
            "ejecuten como f\u00f3rmula (columna celdas_protegidas)"
        )
    return (
        f" {protected_cells} celdas del CSV empiezan ahora por un ap\u00f3strofo para que las hojas de "
        "c\u00e1lculo no las ejecuten como f\u00f3rmulas (columna celdas_protegidas)"
    )


def _export_formula_protection_note(export_format: str, protected_cells: int, *, include_exact_alt: bool) -> str:
    """Content-free Spanish explanation of spreadsheet formula protection (CSV apostrophe vs XLSX quotePrefix; D9)."""
    if not protected_cells:
        return ""
    if export_format == "xlsx":
        return _export_xlsx_formula_protection_note(protected_cells)
    detail = _csv_formula_protection_cells(protected_cells)
    if include_exact_alt:
        return f"{detail}; el texto exacto est\u00e1 en las exportaciones Markdown y de texto."
    return f"{detail}."


def _is_non_internal_constraint_change(error: ErrorInfoLike, reason: str | None, reason_token: str) -> bool:
    if error.category == "internal":
        return False
    if error.code != "CONSTRAINT_VIOLATION":
        return False
    return reason == reason_token


def _is_non_internal_export_suffix_error(error: ErrorInfoLike, reason: str | None) -> bool:
    if error.category == "internal":
        return False
    if error.code != "INVALID_FILE_NAME":
        return False
    return reason == "export_suffix"


def _export_integrity_error_text(error: ContextErrorLike, reason: str | None) -> str | None:
    if not error.integrity:
        return None
    if error.code == "INVALID_STORED_RECORD" and reason == "code_hierarchy":
        return f"{RETRIEVAL_HIERARCHY_DAMAGED} ({error.code})"
    return f"{CONTEXT_INTEGRITY} ({error.code})"


def _is_xml_disallowed_error(error: ContextErrorLike, reason: str | None) -> bool:
    if error.code != "INVALID_TEXT_VALUE":
        return False
    return reason == "xml_disallowed_char"


@dataclass(frozen=True, slots=True)
class RefiXmlErrorDetails:
    """Fixed entity/field tokens and code point reported for a REFI-QDA XML 1.0 refusal."""

    entity: str | None = None
    field: str | None = None
    codepoint: int | None = None


def _refi_xml_disallowed_text(error: ContextErrorLike, details: RefiXmlErrorDetails) -> str:
    entity_label = REFI_XML_ENTITIES.get(details.entity or "", details.entity or "registro")
    field_label = REFI_XML_FIELDS.get(details.field or "", details.field or "campo")
    cp_text = f"U+{details.codepoint:04X}" if details.codepoint is not None else "no admitido"
    return (
        f"No se pudo crear el paquete REFI-QDA (.qdpx): el campo \u00ab{field_label}\u00bb de un registro de "
        f"\u00ab{entity_label}\u00bb contiene un car\u00e1cter no permitido en XML 1.0 ({cp_text}). "
        f"No se cre\u00f3 el archivo de destino. ({error.code})"
    )


def _export_xlsx_truncation_note(truncated_cells: int) -> str:
    """Content-free Spanish notice when XLSX cells exceeded Excel's 32,767 UTF-16 unit cap (D8)."""
    if not truncated_cells:
        return ""
    if truncated_cells == 1:
        head = "1 celda super\u00f3 el l\u00edmite de Excel (32 767 unidades UTF-16) y se recort\u00f3"
    else:
        head = f"{truncated_cells} celdas superaron el l\u00edmite de Excel (32 767 unidades UTF-16) y se recortaron"
    return (
        f" Atenci\u00f3n: {head} sin partir caracteres (columna celdas_truncadas); use Markdown, texto plano "
        "o REFI-QDA (.qdpx) para conservar el texto completo sin recortes."
    )


def export_completed_text(summary: ExportSummary) -> str:
    """The completed export: what was written (counts only; no names, paths or content)."""
    counts = _export_count_text(
        _ExportCountSpec(
            summary.codings,
            summary.quotations,
            summary.documents,
            ("codificaci\u00f3n", "codificaciones"),
        )
    )
    text = f"Exportaci\u00f3n completada ({FORMAT_NAMES[summary.export_format.value]}): {counts}."
    if summary.uncoded_quotations == 1:
        text += " 1 cita sin codificar no se export\u00f3."
    elif summary.uncoded_quotations > 1:
        text += f" {summary.uncoded_quotations} citas sin codificar no se exportaron."
    return _finish_export_text(
        text,
        _ExportNoteSpec(summary.export_format.value, summary.protected_cells, summary.truncated_cells),
    )


def export_error_text(error: ErrorInfoLike) -> str:
    """A failed export: nothing was published at the destination."""
    if error.category == "internal":
        return (
            "La exportaci\u00f3n fall\u00f3 por un error interno; no se cre\u00f3 el archivo de destino. "
            f"({error.code})"
        )
    detail = EXPORT_ERRORS.get(error.code, "La exportaci\u00f3n fall\u00f3; no se cre\u00f3 el archivo de destino.")
    return f"{detail} ({error.code})"


EXPORT_RETRIEVAL: Final = "Exportar citas mostradas\u2026"
RETRIEVAL_EXPORT_DIALOG_TITLE: Final = (
    "Exportar citas mostradas (el archivo contendr\u00e1 texto literal de la investigaci\u00f3n)"
)
RETRIEVAL_EXPORT_STARTED: Final = (
    "Exportaci\u00f3n de las citas mostradas iniciada\u2026 El archivo contendr\u00e1 texto literal de la "
    "investigaci\u00f3n; el proyecto no se modifica."
)
RETRIEVAL_EXPORT_UNAVAILABLE: Final = (
    "No hay una recuperaci\u00f3n vigente que exportar: seleccione un c\u00f3digo y espere a que se muestren sus "
    "citas. No se cre\u00f3 ning\u00fan archivo."
)
RETRIEVAL_EXPORT_NOTHING: Final = (
    "La recuperaci\u00f3n mostrada no tiene citas que exportar. No se cre\u00f3 ning\u00fan archivo."
)
RETRIEVAL_EXPORT_CHANGED: Final = (
    "Las citas mostradas ya no coinciden con el proyecto (algo cambi\u00f3 despu\u00e9s de mostrarlas). No se "
    "export\u00f3 nada ni se cre\u00f3 ning\u00fan archivo. Se est\u00e1n buscando de nuevo las citas: cuando se "
    "muestren, rev\u00edselas y exporte de nuevo."
)
RETRIEVAL_EXPORT_SUPERSEDED: Final = (
    "Las citas mostradas cambiaron mientras elig\u00eda el destino. No se export\u00f3 nada ni se cre\u00f3 "
    "ning\u00fan archivo. Cuando se muestren las citas actuales, exporte de nuevo."
)


def retrieval_export_completed_text(summary: RetrievalExportSummary) -> str:
    """The completed export of the shown retrieval: what was written (counts only; no names, paths or content)."""
    counts = _export_count_text(
        _ExportCountSpec(
            summary.codings,
            summary.quotations,
            summary.documents,
            ("codificaci\u00f3n coincidente", "codificaciones coincidentes"),
        )
    )
    text = (
        f"Exportaci\u00f3n completada ({FORMAT_NAMES[summary.export_format.value]}): {counts} "
        f"({summary.direct_quotations} con el c\u00f3digo seleccionado, {summary.subcode_only_quotations} solo por "
        "subc\u00f3digos)."
    )
    text += " Se aplic\u00f3 el filtro de citas activo." if summary.filtered else " No hab\u00eda filtro de citas."
    return _finish_export_text(
        text,
        _ExportNoteSpec(summary.export_format.value, summary.protected_cells, summary.truncated_cells),
    )


def retrieval_export_error_text(error: ErrorInfoLike, reason: str | None) -> str:
    """A refused or failed export of the shown retrieval: nothing was published at the destination."""
    if _is_non_internal_constraint_change(error, reason, "retrieval_changed"):
        return RETRIEVAL_EXPORT_CHANGED
    return export_error_text(error)


EXPORT_CODEBOOK: Final = "Exportar libro de c\u00f3digos\u2026"
CODEBOOK_DIALOG_TITLE: Final = (
    "Exportar libro de c\u00f3digos (el archivo contendr\u00e1 nombres y descripciones de los c\u00f3digos)"
)
CODEBOOK_STARTED: Final = "Exportaci\u00f3n del libro de c\u00f3digos iniciada\u2026 El proyecto no se modifica."
CODEBOOK_EMPTY: Final = "El proyecto no tiene c\u00f3digos. No se cre\u00f3 ning\u00fan archivo."
CODEBOOK_PRIVACY_REMINDER: Final = (
    "Recuerde: el libro de c\u00f3digos contiene nombres, descripciones y autor\u00eda; gu\u00e1rdelo con la misma "
    "protecci\u00f3n que el proyecto."
)


def codebook_completed_text(summary: CodebookSummary) -> str:
    """The completed codebook export (counts only; no names, paths or content)."""
    codes = _count(summary.codes, "c\u00f3digo", "c\u00f3digos")
    categories = _count(summary.non_codable, "categor\u00eda que no se aplica", "categor\u00edas que no se aplican")
    direct = _count(summary.direct_codings, "codificaci\u00f3n directa", "codificaciones directas")
    text = (
        f"Libro de c\u00f3digos exportado ({FORMAT_NAMES[summary.export_format.value]}): {codes} "
        f"({summary.root_codes} en la ra\u00edz, {categories}), {direct}."
    )
    text += _export_formula_protection_note(
        summary.export_format.value, summary.protected_cells, include_exact_alt=False
    )
    text += _export_xlsx_truncation_note(summary.truncated_cells)
    return f"{text} {CODEBOOK_PRIVACY_REMINDER}"


EXPORT_MENU_BUTTON: Final = "Exportar"
EXPORT_MENU_ACCESSIBLE: Final = "Exportar"
EXPORT_MENU_TIP: Final = "Exportar resultados, libro de c\u00f3digos, memos o paquete REFI-QDA (.qdpx)"

MEMO_EXPORT_BUTTON: Final = "Exportar"
MEMO_EXPORT_CURRENT: Final = "Exportar memo\u2026"
MEMO_EXPORT_ALL: Final = "Exportar todos los memos\u2026"
MEMO_EXPORT_DIALOG_TITLE_SINGLE: Final = (
    "Exportar memo a Markdown (el archivo contendr\u00e1 texto literal de la investigaci\u00f3n)"
)
MEMO_EXPORT_DIALOG_TITLE_ALL: Final = (
    "Exportar todos los memos a Markdown (el archivo contendr\u00e1 texto literal de la investigaci\u00f3n)"
)
MEMO_EXPORT_STARTED: Final = (
    "Exportaci\u00f3n de memos iniciada\u2026 El archivo contendr\u00e1 texto literal de la investigaci\u00f3n; "
    "el proyecto no se modifica."
)
MEMO_EXPORT_NOTHING: Final = "El proyecto no tiene memos para exportar. No se cre\u00f3 ning\u00fan archivo."
MEMO_EXPORT_UNAVAILABLE: Final = (
    "Seleccione primero un memo guardado para exportarlo. No se cre\u00f3 ning\u00fan archivo."
)
MEMO_EXPORT_SUPERSEDED: Final = (
    "El memo mostrado cambi\u00f3 mientras eleg\u00eda el destino. No se export\u00f3 nada ni se cre\u00f3 "
    "ning\u00fan archivo."
)

SEARCH_EXPORT: Final = "Exportar\u2026"
SEARCH_EXPORT_MENU_ITEM: Final = "Exportar resultados de b\u00fasqueda\u2026"
SEARCH_EXPORT_DIALOG_TITLE: Final = (
    "Exportar resultados de b\u00fasqueda KWIC (el archivo contendr\u00e1 texto literal de la investigaci\u00f3n)"
)
SEARCH_EXPORT_STARTED: Final = (
    "Exportaci\u00f3n de resultados de b\u00fasqueda iniciada\u2026 El archivo contendr\u00e1 texto literal de la "
    "investigaci\u00f3n; el proyecto no se modifica."
)
SEARCH_EXPORT_UNAVAILABLE: Final = (
    "No hay resultados de b\u00fasqueda vigentes que exportar: ejecute una b\u00fasqueda y espere a que termine. "
    "No se cre\u00f3 ning\u00fan archivo."
)
SEARCH_EXPORT_NOTHING: Final = (
    "La b\u00fasqueda mostrada no tiene coincidencias que exportar. No se cre\u00f3 ning\u00fan archivo."
)
SEARCH_EXPORT_CHANGED: Final = (
    "Los resultados de b\u00fasqueda mostrados ya no coinciden con el proyecto (algo cambi\u00f3 despu\u00e9s de "
    "buscar). No se export\u00f3 nada ni se cre\u00f3 ning\u00fan archivo. Se est\u00e1 ejecutando la b\u00fasqueda "
    "de nuevo: cuando termine, rev\u00edsela y exporte de nuevo."
)
SEARCH_EXPORT_SUPERSEDED: Final = (
    "La b\u00fasqueda mostrada cambi\u00f3 mientras eleg\u00eda el destino. No se export\u00f3 nada ni se cre\u00f3 "
    "ning\u00fan archivo. Cuando se muestren los resultados actuales, exporte de nuevo."
)

COMPARISON_EXPORT: Final = "Exportar\u2026"
COMPARISON_EXPORT_MENU_ITEM: Final = "Exportar comparaci\u00f3n\u2026"
COMPARISON_EXPORT_DIALOG_TITLE: Final = (
    "Exportar recuperaci\u00f3n comparativa (el archivo contendr\u00e1 texto literal de la investigaci\u00f3n)"
)
COMPARISON_EXPORT_STARTED: Final = (
    "Exportaci\u00f3n comparativa iniciada\u2026 El archivo contendr\u00e1 texto literal de la investigaci\u00f3n; "
    "el proyecto no se modifica."
)
COMPARISON_EXPORT_UNAVAILABLE: Final = (
    "No hay una comparaci\u00f3n vigente que exportar: configure una comparaci\u00f3n y espere a que se muestren "
    "los segmentos. No se cre\u00f3 ning\u00fan archivo."
)
COMPARISON_EXPORT_NOTHING: Final = (
    "La comparaci\u00f3n mostrada no tiene citas que exportar. No se cre\u00f3 ning\u00fan archivo."
)
COMPARISON_EXPORT_CHANGED: Final = (
    "La comparaci\u00f3n mostrada ya no coincide con el proyecto (algo cambi\u00f3 despu\u00e9s de mostrarla). "
    "No se export\u00f3 nada ni se cre\u00f3 ning\u00fan archivo. Se est\u00e1 actualizando la comparaci\u00f3n: "
    "cuando termine, rev\u00edsela y exporte de nuevo."
)
COMPARISON_EXPORT_SUPERSEDED: Final = (
    "La comparaci\u00f3n mostrada cambi\u00f3 mientras eleg\u00eda el destino. No se export\u00f3 nada ni se cre\u00f3 "
    "ning\u00fan archivo. Cuando se muestren los resultados actuales, exporte de nuevo."
)

EXPORT_REFI_QDA: Final = "Exportar paquete REFI-QDA (.qdpx)\u2026"
REFI_EXPORT_DIALOG_TITLE: Final = (
    "Exportar paquete REFI-QDA (.qdpx) (el archivo contendr\u00e1 texto literal de la investigaci\u00f3n)"
)
REFI_EXPORT_STARTED: Final = (
    "Exportaci\u00f3n REFI-QDA (.qdpx) iniciada\u2026 El archivo contendr\u00e1 texto literal de la "
    "investigaci\u00f3n; el proyecto no se modifica."
)
REFI_REPORT_TITLE: Final = "Informe de exportaci\u00f3n REFI-QDA (.qdpx)"
REFI_REPORT_CLOSE: Final = "Cerrar"

REFI_XML_ENTITIES: Final = {
    "project_info": "proyecto",
    "author": "autor\u00eda",
    "code": "c\u00f3digo",
    "document": "documento",
    "quotation": "cita",
    "memo": "memo",
}
REFI_XML_FIELDS: Final = {
    "name": "nombre",
    "description": "descripci\u00f3n",
    "display_name": "nombre visible",
    "comment": "comentario",
    "title": "t\u00edtulo",
    "body": "texto",
}


def memo_export_completed_text(summary: MemoExportSummary) -> str:
    """Completed memo Markdown export (counts only; no titles, bodies, names or paths)."""
    text = (
        f"Exportaci\u00f3n de memos completada (Markdown): {_count(summary.memos, 'memo', 'memos')} "
        f"({_count(summary.document_links, 'v\u00ednculo a documento', 'v\u00ednculos a documentos')}, "
        f"{_count(summary.quotation_links, 'v\u00ednculo a cita', 'v\u00ednculos a citas')}, "
        f"{_count(summary.code_links, 'v\u00ednculo a c\u00f3digo', 'v\u00ednculos a c\u00f3digos')})."
    )
    return f"{text} {EXPORT_PRIVACY}"


def memo_export_error_text(error: ContextErrorLike, reason: str | None, *, entity: str | None = None) -> str:
    """Content-free Spanish explanation for a refused or failed memo Markdown export."""
    if error.category == "internal":
        return export_error_text(error)
    text = _export_integrity_error_text(error, reason)
    if text is not None:
        return text
    if _is_non_internal_export_suffix_error(error, reason):
        return (
            "Ese destino no se puede usar: el nombre debe terminar en .md. No se export\u00f3 nada. (INVALID_FILE_NAME)"
        )
    if error.code == "REFERENCE_NOT_FOUND" and entity == "memo":
        return f"El memo ya no existe en el proyecto. No se cre\u00f3 ning\u00fan archivo. ({error.code})"
    return export_error_text(error)


def search_export_completed_text(summary: SearchExportSummary) -> str:
    """Completed KWIC search export (counts only; no query text, document names, hits or paths)."""
    fmt = FORMAT_NAMES[summary.export_format.value]
    text = (
        f"Exportaci\u00f3n de b\u00fasqueda completada ({fmt}): "
        f"{_count(summary.exported_hits, 'coincidencia', 'coincidencias')} "
        f"en {_count(summary.documents_with_hits, 'documento', 'documentos')} "
        f"(de {_count(summary.documents_searched, 'buscado', 'buscados')})."
    )
    text += " Se aplic\u00f3 el alcance de b\u00fasqueda activo." if summary.filtered else " Sin filtro de alcance."
    if summary.truncated:
        text += (
            f" Atenci\u00f3n: se alcanz\u00f3 el l\u00edmite de exportaci\u00f3n; se exportaron "
            f"{summary.exported_hits} de {summary.total_hits} coincidencias totales."
        )
    return _finish_export_text(
        text,
        _ExportNoteSpec(summary.export_format.value, summary.protected_cells, summary.truncated_cells),
    )


def search_export_error_text(error: ContextErrorLike, reason: str | None) -> str:
    """Content-free Spanish explanation for a refused or failed KWIC search export."""
    refusal = _export_refusal_text(
        error,
        reason,
        _RefusalSpec("search_changed", SEARCH_EXPORT_CHANGED, False),
    )
    return refusal if refusal is not None else export_error_text(error)


def comparative_export_completed_text(summary: ComparativeExportSummary) -> str:
    """Completed comparative retrieval export (counts only; no code/group/attribute names, text or paths)."""
    fmt = FORMAT_NAMES[summary.export_format.value]
    text = (
        f"Exportaci\u00f3n comparativa completada ({fmt}): "
        f"{_count(summary.exported_rows, 'codificaci\u00f3n', 'codificaciones')} de "
        f"{_count(summary.union_distinct_quotations, 'cita distinta', 'citas distintas')} en "
        f"{_count(summary.slices, 'segmento', 'segmentos')}."
    )
    if summary.overlapping_documents > 0:
        text += (
            f" Solapamiento entre grupos: {_count(summary.overlapping_documents, 'documento', 'documentos')} "
            f"y {_count(summary.overlapping_quotations, 'cita compartida', 'citas compartidas')} "
            f"(suma en segmentos: {summary.sum_slice_quotations}, sin deduplicar)."
        )
    return _finish_export_text(
        text,
        _ExportNoteSpec(summary.export_format.value, summary.protected_cells, summary.truncated_cells),
    )


def comparative_export_error_text(error: ContextErrorLike, reason: str | None) -> str:
    """Content-free Spanish explanation for a refused or failed comparative retrieval export."""
    refusal = _export_refusal_text(
        error,
        reason,
        _RefusalSpec("comparison_changed", COMPARISON_EXPORT_CHANGED, True),
    )
    return refusal if refusal is not None else export_error_text(error)


def refi_export_completed_text(summary: RefiExportSummary) -> str:
    """Completed REFI-QDA .qdpx export banner (strictly content-free: counts only)."""
    r = summary.report
    text = (
        f"Paquete REFI-QDA (.qdpx) exportado: {_count(r.documents, 'documento', 'documentos')}, "
        f"{_count(r.quotations, 'cita', 'citas')}, {_count(r.codes, 'c\u00f3digo', 'c\u00f3digos')}, "
        f"{_count(r.codings, 'codificaci\u00f3n', 'codificaciones')}, {_count(r.notes, 'memo', 'memos')}."
    )
    if r.has_warnings:
        text += " Hay advertencias u omisiones registradas en el informe."
    return f"{text} {EXPORT_PRIVACY}"


def refi_export_report_text(summary: RefiExportSummary) -> str:
    """Strictly content-free Spanish report for RefiExportReportDialog (counts, UUIDs, size and SHA-256 only)."""
    r = summary.report
    lines: list[str] = [
        REFI_REPORT_TITLE,
        "",
        EXPORT_PRIVACY,
        "",
        "Archivo generado:",
        f"- Tama\u00f1o: {summary.size} bytes",
        f"- SHA-256: {summary.sha256}",
        "",
        "Elementos exportados (subconjunto textual REFI-QDA 1.0):",
        f"- Autor\u00edas (Users): {r.users}",
        f"- Documentos actuales (TextSources): {r.documents}",
        f"- Citas de revisi\u00f3n actual (PlainTextSelections): {r.quotations}",
        f"- C\u00f3digos (CodeBook): {r.codes}",
        f"- Codificaciones (Codings): {r.codings}",
        f"- Memos (Notes): {r.notes}",
        f"- V\u00ednculos de memos (NoteRefs): {r.note_refs}",
        "",
        "Advertencias de fidelidad y Unicode:",
        f"- Documentos con texto no estable en NFC: {len(r.non_nfc_documents)}",
    ]
    for doc_id in r.non_nfc_documents:
        lines.append(f"  * {doc_id}")
    lines.append(f"- Citas que dividen un grafema (split-cluster): {len(r.split_cluster_quotations)}")
    for q_id in r.split_cluster_quotations:
        lines.append(f"  * {q_id}")
    lines.append(
        f"- Citas con borde de grafema sin determinar (l\u00edmite de segmentaci\u00f3n): "
        f"{len(r.undetermined_cluster_quotations)}"
    )
    for q_id in r.undetermined_cluster_quotations:
        lines.append(f"  * {q_id}")
    lines.extend(
        [
            f"- Documentos cuyos bytes originales difieren del texto can\u00f3nico (BOM o saltos de l\u00ednea): "
            f"{r.original_bytes_differ_from_canonical}",
            f"- Originales DOCX omitidos (solo texto can\u00f3nico exportado): {r.docx_originals_omitted}",
            "",
            "Revisiones hist\u00f3ricas omitidas (nunca se reanclan):",
            f"- Revisiones hist\u00f3ricas omitidas: {r.historical_revisions_omitted}",
            f"- Citas de revisiones hist\u00f3ricas omitidas: {r.historical_quotations_skipped}",
            f"- Codificaciones de citas hist\u00f3ricas omitidas: {r.historical_codings_skipped}",
            f"- V\u00ednculos de memos a citas hist\u00f3ricas omitidos: {r.historical_memo_links_skipped}",
            "",
            "Metadatos fuera del subconjunto textual REFI-QDA (no exportados):",
            f"- Grupos de documentos omitidos (Sets): {r.groups_omitted}",
            f"- Pertenencias a grupos omitidas: {r.group_memberships_omitted}",
            f"- Atributos omitidos (Variables): {r.attributes_omitted}",
            f"- Valores de atributos omitidos: {r.attribute_values_omitted}",
        ]
    )
    return "\n".join(lines)


def refi_export_error_text(
    error: ContextErrorLike,
    reason: str | None,
    *,
    details: RefiXmlErrorDetails | None = None,
) -> str:
    """Content-free Spanish explanation for a refused or failed REFI-QDA .qdpx export (incl. D10)."""
    if error.category == "internal":
        return export_error_text(error)
    text = _export_integrity_error_text(error, reason)
    if text is not None:
        return text
    if _is_xml_disallowed_error(error, reason):
        return _refi_xml_disallowed_text(error, details or RefiXmlErrorDetails())
    if _is_non_internal_export_suffix_error(error, reason):
        return (
            "Ese destino no se puede usar: el nombre debe terminar en .qdpx. No se export\u00f3 nada. "
            "(INVALID_FILE_NAME)"
        )
    return export_error_text(error)
