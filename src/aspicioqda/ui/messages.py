"""Spanish user-facing texts for refusals, warnings, progress and errors (Stages 5.3 and 5.4).

Texts never contain paths, SQL, file names or research content: only fixed sentences, plus the stable error code in
parentheses for support. Storage and application refusals (expected, the user can act on them) are kept apart from
internal errors (unexpected; reported as such). A partial success is reported as exactly that: a quotation that was
saved stays saved when applying a code to it fails afterwards, and the text says so (the two are separate changes).
"""

import unicodedata
from collections.abc import Sequence
from typing import Final, Protocol

from aspicioqda.app.session import BackupSummary, BackupWarning
from aspicioqda.interchange.codebook import CodebookSummary
from aspicioqda.interchange.coded_quotations import ExportSummary
from aspicioqda.interchange.comparative_export import ComparativeExportSummary
from aspicioqda.interchange.memo_export import MemoExportSummary
from aspicioqda.interchange.refi_export import RefiExportSummary
from aspicioqda.interchange.retrieval_export import RetrievalExportSummary
from aspicioqda.interchange.search_export import SearchExportSummary


class ErrorInfoLike(Protocol):
    """The fields of ``worker.ErrorInfo`` that messages use (messages does not import the worker)."""

    @property
    def category(self) -> str: ...

    @property
    def code(self) -> str: ...


REFUSALS: Final = {
    "locked": "El proyecto est\u00e1 abierto en otra sesi\u00f3n o en otro equipo.",
    "recovery_required": "El proyecto necesita una recuperaci\u00f3n tras un cierre inesperado. No se abri\u00f3.",
    "recovery_pending": "El proyecto tiene una recuperaci\u00f3n pendiente. No se abri\u00f3.",
    "migration_required": (
        "El proyecto usa una versi\u00f3n anterior del formato y necesita una migraci\u00f3n. No se abri\u00f3."
    ),
    "future_version": (
        "El proyecto se cre\u00f3 con una versi\u00f3n m\u00e1s reciente de AspicioQDA. No se abri\u00f3."
    ),
    "unsupported_location": (
        "La ubicaci\u00f3n no es compatible (unidad de red, extra\u00edble o carpeta sincronizada)."
    ),
    "not_found": "No se encontr\u00f3 el archivo o la carpeta.",
    "already_exists": "Ya existe un archivo con ese nombre. No se reemplaz\u00f3.",
    "read_only": "El archivo es de solo lectura.",
    "access_denied": "No hay permiso para usar ese archivo o carpeta.",
    "not_a_project": "El archivo no es un proyecto de AspicioQDA.",
    "damaged": "El proyecto no super\u00f3 la verificaci\u00f3n de integridad. No se abri\u00f3.",
    "invalid_input": "Los datos indicados no son v\u00e1lidos.",
    "storage_failure": "No se pudo completar la operaci\u00f3n de almacenamiento.",
    "migration_failed": ("La migraci\u00f3n no se realiz\u00f3 y el proyecto no se modific\u00f3. No se abri\u00f3."),
    "migration_uncertain": (
        "No se pudo confirmar si la migraci\u00f3n se complet\u00f3: el proyecto puede estar en el formato anterior "
        "o en el nuevo. No se abri\u00f3 y no se reintent\u00f3 nada. Vuelva a abrirlo para comprobar su estado."
    ),
    "migrated_unverified": (
        "El proyecto se migr\u00f3 al formato nuevo, pero la comprobaci\u00f3n posterior fall\u00f3. No se abri\u00f3. "
        "La copia verificada del formato original se conserva en la carpeta de copias de seguridad "
        "del proyecto; no se restaur\u00f3 nada autom\u00e1ticamente."
    ),
}

CODES: Final = {
    "VALUE_TOO_LARGE": (
        "El documento supera el l\u00edmite de tama\u00f1o (8 MiB o 4 000 000 caracteres). No se import\u00f3."
    ),
    "UNSUPPORTED_FILE_FORMAT": "El archivo no es un texto UTF-8 v\u00e1lido de tipo .txt o .md. No se import\u00f3.",
    "INSUFFICIENT_SPACE": "No hay espacio suficiente para la copia de seguridad previa. No se import\u00f3.",
    "DUPLICATE_NAME": "Ya existe un c\u00f3digo con ese nombre en el mismo nivel.",
    "DUPLICATE_CODING": "La cita ya tiene ese c\u00f3digo.",
    "CODE_NOT_CODABLE": "Ese c\u00f3digo no se puede aplicar.",
    "RANGE_OUT_OF_BOUNDS": "La selecci\u00f3n no es v\u00e1lida para este documento.",
    "REVISION_MISMATCH": "La selecci\u00f3n ya no corresponde al documento mostrado. Selecci\u00f3nela de nuevo.",
    "REFERENCE_NOT_FOUND": "El elemento ya no existe.",
    "NOT_FOUND": "No se encontr\u00f3 el archivo.",
    "ACCESS_DENIED": "No hay permiso para leer ese archivo.",
    "CONSTRAINT_VIOLATION": "Los datos indicados no son v\u00e1lidos.",
    "INVALID_TEXT_VALUE": "El texto indicado no es v\u00e1lido.",
    "LOCK_LOST": "Se perdi\u00f3 el bloqueo del proyecto. Ci\u00e9rrelo y vuelva a abrirlo.",
    "PROJECT_BUSY": "Otro programa est\u00e1 usando el proyecto. Int\u00e9ntelo de nuevo.",
    "DISK_FULL": "El disco est\u00e1 lleno. No se guard\u00f3 el cambio.",
}

UNSUPPORTED_REASONS: Final = {
    "invalid_utf8": "El archivo no es UTF-8 v\u00e1lido. No se import\u00f3.",
    "nul_character": "El archivo contiene un car\u00e1cter nulo (U+0000). No se import\u00f3.",
    "extension": "Solo se pueden importar archivos .txt y .md.",
}

SELECTION: Final = {
    "empty_selection": "Seleccione primero un fragmento del texto.",
    "stale_binding": "El documento cambi\u00f3; seleccione el fragmento de nuevo.",
    "display_differs_from_canonical_text": (
        "El texto mostrado no coincide exactamente con el texto guardado; no se pueden crear citas en este documento."
    ),
    "SurrogateInteriorError": "La selecci\u00f3n corta un car\u00e1cter por la mitad. Ajuste la selecci\u00f3n.",
    "PositionOutOfRangeError": "La selecci\u00f3n queda fuera del texto.",
    "invalid_range": "La selecci\u00f3n no es v\u00e1lida.",
    "no_document": "Abra un documento primero.",
    "no_quotation": "Seleccione primero una cita del documento.",
    "no_code": "Seleccione primero un c\u00f3digo.",
}

BACKUP_FAILED: Final = (
    "Atenci\u00f3n: no se pudo crear ni reutilizar una copia de seguridad verificada al abrir. "
    "El proyecto est\u00e1 abierto, pero sin esa protecci\u00f3n"
)
DISPLAY_PROBLEM: Final = (
    SELECTION["display_differs_from_canonical_text"] + " Tampoco se resaltan ni se localizan sus citas."
)

# --- outcomes (Stage 5.4) ----------------------------------------------------------------------------------------

QUOTATION_SAVED: Final = "Cita creada."
CODE_APPLIED: Final = "C\u00f3digo aplicado."
QUOTATION_SAVED_AND_CODED: Final = "Cita creada y c\u00f3digo aplicado."
AUTHOR_ADDED: Final = "Autor\u00eda a\u00f1adida y seleccionada como autor\u00eda activa."
AUTHOR_SELECTED: Final = "Autor\u00eda activa cambiada."
OPERATION_IN_PROGRESS: Final = "Hay una operaci\u00f3n en curso. Espere a que termine antes de iniciar otra."
CLOSING: Final = (
    "Cerrando el proyecto\u2026 Si hay una operaci\u00f3n en curso, se completar\u00e1 antes de cerrar; "
    "no se interrumpe."
)
QUOTATION_NOT_SHOWN: Final = "Esta cita no se puede localizar en el texto mostrado."
AUTHOR_HINT: Final = (
    "Nombre que se registra en los cambios de esta sesi\u00f3n. Es una etiqueta, no una identidad verificada."
)

#: The busy indicator, by request type name (``worker`` request classes).
BUSY: Final = {
    "CreateProject": "Creando el proyecto\u2026",
    "OpenProject": "Abriendo el proyecto (puede incluir una copia de seguridad)\u2026",
    "LoadBackups": "Cargando copias\u2026",
    "RestoreBackup": "Restaurando copia\u2026",
    "MigrateAndOpenProject": "Migrando el proyecto (copia verificada, migraci\u00f3n y comprobaciones)\u2026",
    "CloseProject": "Cerrando el proyecto\u2026",
    "ImportDocument": "Importando el documento\u2026",
    "CreateQuotation": "Guardando la cita\u2026",
    "CreateCode": "Guardando el c\u00f3digo\u2026",
    "ApplyCode": "Aplicando el c\u00f3digo\u2026",
    "AddAuthor": "Guardando la autor\u00eda\u2026",
    "SelectAuthor": "Cambiando la autor\u00eda activa\u2026",
    "ExportResults": "Exportando resultados\u2026",
    "RemoveCoding": "Quitando el c\u00f3digo (con copia de seguridad previa)\u2026",
    "ExportCodebook": "Exportando el libro de c\u00f3digos\u2026",
    "CreateGroup": "Guardando el grupo\u2026",
    "EditGroup": "Guardando el grupo (con copia de seguridad previa)\u2026",
    "SetGroupMembers": "Guardando los miembros del grupo\u2026",
    "DeleteGroup": "Eliminando el grupo (con copia de seguridad previa)\u2026",
    "CreateAttribute": "Guardando el atributo\u2026",
    "EditAttribute": "Guardando el atributo (con copia de seguridad previa)\u2026",
    "DeleteAttribute": "Eliminando el atributo (con copia de seguridad previa)\u2026",
    "SetDocumentAttributes": "Guardando los atributos del documento\u2026",
    "EditCode": "Guardando los cambios del c\u00f3digo (con copia de seguridad previa)\u2026",
    "MoveCode": "Moviendo el c\u00f3digo (con copia de seguridad previa)\u2026",
    "DeleteCode": "Eliminando el c\u00f3digo\u2026",
    "DeleteQuotation": "Eliminando la cita\u2026",
    "DeleteDocument": "Eliminando el documento\u2026",
    "LoadCodeRetrieval": "Buscando las citas codificadas\u2026",
    "LoadQuotationContext": "Cargando el contexto\u2026",
    "LoadMemos": "Cargando los memos\u2026",
    "LoadMemo": "Cargando el memo\u2026",
    "LoadMemosForTarget": "Buscando memos\u2026",
    "LoadMemoLinkOptions": "Cargando v\u00ednculos\u2026",
    "ResolveMemoEvidence": "Abriendo evidencia\u2026",
    "CreateMemo": "Creando el memo\u2026",
    "EditMemo": "Guardando el memo (con copia de seguridad previa)\u2026",
    "DeleteMemo": "Eliminando el memo (con copia de seguridad previa)\u2026",
    "LinkMemo": "Vinculando evidencia al memo\u2026",
    "UnlinkMemo": "Desvinculando evidencia (con copia de seguridad previa)\u2026",
    "EditQuotationComment": "Guardando el comentario de la cita\u2026",
    "LoadSearchResults": "Buscando en documentos\u2026",
    "LoadComparativeRetrieval": "Comparando citas\u2026",
    "ExportMemos": "Exportando memos\u2026",
    "ExportSearchResults": "Exportando b\u00fasqueda\u2026",
    "ExportComparison": "Exportando comparaci\u00f3n\u2026",
    "ExportRefiQda": "Exportando REFI-QDA\u2026",
}
LOADING: Final = "Cargando\u2026"


# --- migration of an older project (Stage A7.2c) -----------------------------------------------------------------

MIGRATION_TITLE: Final = "Migrar proyecto"
MIGRATION_ACCEPT: Final = "Migrar proyecto"
MIGRATION_DECLINE: Final = "No migrar"
MIGRATION_DECLINED: Final = "No se migr\u00f3 el proyecto: no se modific\u00f3 y no se abri\u00f3."


def migration_consent_text(from_version: int, to_version: int) -> str:
    """What the user is asked before an older project is migrated: nothing is changed unless they agree."""
    return (
        f"Este proyecto usa un formato de archivo anterior (formato {from_version}). "
        f"Para abrirlo, AspicioQDA necesita migrarlo al formato {to_version}.\n\n"
        "- Antes de cambiar nada se crea y verifica una copia de seguridad del formato original, en la carpeta "
        "de copias de seguridad del proyecto (junto al archivo del proyecto, con el sufijo .backups).\n"
        "- Los documentos, las revisiones, las citas, las codificaciones y dem\u00e1s datos existentes "
        "no se modifican.\n"
        "- Las versiones anteriores de AspicioQDA no podr\u00e1n abrir el proyecto migrado.\n"
        "- La aplicaci\u00f3n todav\u00eda no puede restaurar esa copia por s\u00ed misma: "
        "la restauraci\u00f3n es manual (consulte la documentaci\u00f3n).\n"
        "- Si decide no migrar, el proyecto no se modifica y no se abre.\n\n"
        "\u00bfDesea migrar el proyecto ahora?"
    )


def migration_done_text(backup_file_name: str | None) -> str:
    """The completion message, shown only after the migration and every verification have completed."""
    text = "El proyecto se migr\u00f3 al formato nuevo y se verific\u00f3."
    if backup_file_name is not None:
        text += (
            f" La copia verificada del formato original se conserva como {backup_file_name} "
            "en la carpeta de copias de seguridad."
        )
    return text


def refusal_text(
    code: str,
    reason: str | None,
    refusal_kind: str | None,
    *,
    reached_version: int | None = None,
) -> str:
    """A Spanish sentence for an expected refusal, with the stable code for support."""
    if refusal_kind == "migration_failed" and reached_version is not None:
        text = (
            f"La migraci\u00f3n se detuvo tras completar el formato {reached_version}: el proyecto qued\u00f3 en el "
            f"formato {reached_version} y no se abri\u00f3. La copia verificada del formato original se conserva en "
            "la carpeta de copias de seguridad del proyecto (restauraci\u00f3n manual); tambi\u00e9n puede volver a "
            "abrir el proyecto para completar la migraci\u00f3n pendiente."
        )
    elif refusal_kind == "migration_uncertain" and reached_version is not None:
        text = (
            f"La migraci\u00f3n complet\u00f3 hasta el formato {reached_version}, pero no se pudo confirmar si el paso "
            f"siguiente se complet\u00f3: el proyecto puede estar en el formato {reached_version} o en el formato "
            "siguiente. No se abri\u00f3 y no se reintent\u00f3 nada. Vuelva a abrirlo para comprobar su estado."
        )
    elif refusal_kind is not None and refusal_kind in REFUSALS:
        text = REFUSALS[refusal_kind]
    elif code == "UNSUPPORTED_FILE_FORMAT" and reason in UNSUPPORTED_REASONS:
        text = UNSUPPORTED_REASONS[reason]
    else:
        text = CODES.get(code, "No se pudo completar la operaci\u00f3n.")
    return f"{text} ({code})"


def internal_text(code: str) -> str:
    return f"Error interno inesperado; la operaci\u00f3n no se complet\u00f3. ({code})"


def backup_warning_text(warning: BackupWarning) -> str:
    return f"{BACKUP_FAILED} ({warning.code})."


def split_warning_text(start: bool, end: bool) -> str:
    where = " y ".join(part for part, flag in (("el inicio", start), ("el final", end)) if flag)
    return (
        f"Cita creada. Atenci\u00f3n: {where} de la selecci\u00f3n divide un car\u00e1cter compuesto (grafema); "
        "se guard\u00f3 exactamente como se seleccion\u00f3."
    )


def coding_failed_text(failure: str) -> str:
    """The quotation was saved; applying the code to it afterwards failed (a separate change)."""
    return (
        f"Cita creada y guardada, pero no se aplic\u00f3 el c\u00f3digo. {failure} "
        "La cita queda sin codificar: selecci\u00f3nela en la lista y use \u00abAplicar c\u00f3digo\u00bb "
        "para intentarlo de nuevo (no se vuelve a crear)."
    )


def new_code_apply_failed_text(failure: str) -> str:
    """The picked new code was created; applying it to an existing quotation afterwards failed."""
    return (
        f"El c\u00f3digo nuevo se cre\u00f3, pero no se aplic\u00f3 a la cita. {failure} "
        "La cita no se modific\u00f3: selecci\u00f3nela en la lista y use \u00abAplicar c\u00f3digo\u00bb "
        "para intentarlo de nuevo (no se crea otra cita)."
    )


# --- export (Stage 5.5) -------------------------------------------------------------------------------------------

EXPORT_DIALOG_TITLE: Final = "Exportar resultados (el archivo contendr\u00e1 texto literal de la investigaci\u00f3n)"
EXPORT_STARTED: Final = (
    "Exportaci\u00f3n iniciada\u2026 El archivo contendr\u00e1 texto literal de la investigaci\u00f3n; "
    "el proyecto no se modifica."
)
NOTHING_TO_EXPORT: Final = "No hay citas codificadas para exportar. No se cre\u00f3 ning\u00fan archivo."
EXPORT_PRIVACY: Final = (
    "Recuerde: el archivo contiene texto literal de la investigaci\u00f3n; gu\u00e1rdelo y comp\u00e1rtalo con la "
    "misma "
    "protecci\u00f3n que el proyecto."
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


def _export_formula_protection_note(export_format: str, protected_cells: int, *, include_exact_alt: bool) -> str:
    """Content-free Spanish explanation of spreadsheet formula protection (CSV apostrophe vs XLSX quotePrefix; D9)."""
    if not protected_cells:
        return ""
    if export_format == "xlsx":
        if protected_cells == 1:
            head = "1 celda del libro XLSX se protegi\u00f3"
        else:
            head = f"{protected_cells} celdas del libro XLSX se protegieron"
        return (
            f" {head} como texto literal contra evaluaci\u00f3n de f\u00f3rmulas (columna celdas_protegidas) "
            "sin alterar el texto guardado."
        )
    if include_exact_alt:
        return (
            f" {protected_cells} celdas del CSV empiezan ahora por un ap\u00f3strofo para que las hojas de "
            "c\u00e1lculo no las ejecuten como f\u00f3rmulas (columna celdas_protegidas); el texto exacto est\u00e1 "
            "en las exportaciones Markdown y de texto."
        )
    return (
        f" {protected_cells} celdas del CSV empiezan ahora por un ap\u00f3strofo para que las hojas de "
        "c\u00e1lculo no las ejecuten como f\u00f3rmulas (columna celdas_protegidas)."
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
    text = (
        f"Exportaci\u00f3n completada ({FORMAT_NAMES[summary.export_format.value]}): {summary.codings} "
        f"codificaciones de {summary.quotations} citas en {summary.documents} documentos."
    )
    if summary.uncoded_quotations:
        text += f" {summary.uncoded_quotations} citas sin codificar no se exportaron."
    text += _export_formula_protection_note(
        summary.export_format.value, summary.protected_cells, include_exact_alt=True
    )
    text += _export_xlsx_truncation_note(summary.truncated_cells)
    return f"{text} {EXPORT_PRIVACY}"


def export_error_text(error: ErrorInfoLike) -> str:
    """A failed export: nothing was published at the destination."""
    if error.category == "internal":
        return (
            "La exportaci\u00f3n fall\u00f3 por un error interno; no se cre\u00f3 el archivo de destino. "
            f"({error.code})"
        )
    detail = EXPORT_ERRORS.get(error.code, "La exportaci\u00f3n fall\u00f3; no se cre\u00f3 el archivo de destino.")
    return f"{detail} ({error.code})"


# --- export of the shown retrieval (Stage A9.4) ---------------------------------------------------------------------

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
    text = (
        f"Exportaci\u00f3n completada ({FORMAT_NAMES[summary.export_format.value]}): {summary.codings} "
        f"codificaciones coincidentes de {summary.quotations} citas en {summary.documents} documentos "
        f"({summary.direct_quotations} con el c\u00f3digo seleccionado, {summary.subcode_only_quotations} solo por "
        "subc\u00f3digos)."
    )
    text += " Se aplic\u00f3 el filtro de citas activo." if summary.filtered else " No hab\u00eda filtro de citas."
    text += _export_formula_protection_note(
        summary.export_format.value, summary.protected_cells, include_exact_alt=True
    )
    text += _export_xlsx_truncation_note(summary.truncated_cells)
    return f"{text} {EXPORT_PRIVACY}"


def retrieval_export_error_text(error: ErrorInfoLike, reason: str | None) -> str:
    """A refused or failed export of the shown retrieval: nothing was published at the destination."""
    if error.category != "internal" and error.code == "CONSTRAINT_VIOLATION" and reason == "retrieval_changed":
        return RETRIEVAL_EXPORT_CHANGED
    return export_error_text(error)


# --- navigation and coding correction (Stage 5.7) ------------------------------------------------------------------

NO_CODES: Final = "Sin c\u00f3digo"
CODES_LABEL: Final = "C\u00f3digos"
GO_TO_QUOTATION: Final = "Ir a la cita"
REMOVE_CODING: Final = "Quitar c\u00f3digo"
NO_CODED_QUOTATION: Final = "Seleccione primero una cita en \u00abCitas codificadas\u00bb."
DOCUMENT_NOT_LISTED: Final = "El documento de esa cita ya no est\u00e1 en la lista. Vuelva a abrir el proyecto."
QUOTATION_NOT_FOUND: Final = "La cita ya no est\u00e1 en su documento; no se puede localizar."
QUOTATION_HAS_NO_CODES: Final = "La cita seleccionada no tiene c\u00f3digos que quitar."
CHOOSE_CODING: Final = "La cita tiene varios c\u00f3digos. Elija el que desea quitar de esta cita:"
REMOVAL_CANCELLED: Final = "Cancelado: no se quit\u00f3 ning\u00fan c\u00f3digo."
CODING_REMOVED: Final = "C\u00f3digo quitado de la cita. La cita y el c\u00f3digo se conservan."
CODING_REMOVED_LAST: Final = (
    "C\u00f3digo quitado. La cita se conserva y queda sin c\u00f3digo; el c\u00f3digo tambi\u00e9n se conserva."
)
REMOVAL_STALE: Final = (
    "Esa relaci\u00f3n entre c\u00f3digo y cita ya no existe o cambi\u00f3. "
    "No se quit\u00f3 nada; las listas se actualizaron."
)


def remove_confirmation_text(code_name: str, quotation_label: str) -> str:
    """The explicit confirmation before unlinking (shown in the dialog only; never logged)."""
    return (
        f"\u00bfQuitar el c\u00f3digo \u00ab{code_name}\u00bb de la cita {quotation_label}?\n\n"
        "Solo se elimina esta relaci\u00f3n: la cita (con su texto y posici\u00f3n) y el c\u00f3digo se conservan, "
        "igual que las dem\u00e1s codificaciones.\n"
        "No se puede deshacer. Antes del cambio se guarda o reutiliza una copia de seguridad verificada del proyecto."
    )


def removal_failed_text(error: ErrorInfoLike, reason: str | None) -> str:
    """A refused or failed removal: the project did not change."""
    if error.category == "internal":
        return f"Error interno inesperado; no se quit\u00f3 el c\u00f3digo y el proyecto no cambi\u00f3. ({error.code})"
    if error.code == "REFERENCE_NOT_FOUND":
        return f"{REMOVAL_STALE} ({error.code})"
    if reason == "pre_change_backup":
        return (
            "No se pudo crear ni reutilizar una copia de seguridad verificada antes del cambio; no se quit\u00f3 el "
            f"c\u00f3digo y el proyecto no cambi\u00f3. ({error.code})"
        )
    detail = CODES.get(error.code, "No se pudo completar la operaci\u00f3n.")
    return f"No se quit\u00f3 el c\u00f3digo; el proyecto no cambi\u00f3. {detail} ({error.code})"


# --- codebook (Stage 5.8) ------------------------------------------------------------------------------------------

NEW_SUBCODE: Final = "Nuevo subc\u00f3digo\u2026"
EDIT_CODE: Final = "Editar c\u00f3digo\u2026"
MOVE_CODE: Final = "Mover c\u00f3digo\u2026"
ROOT_CHOICE: Final = "(Ra\u00edz: sin c\u00f3digo superior)"
CHOOSE_PARENT: Final = (
    "Elija el c\u00f3digo superior. El c\u00f3digo conserva sus codificaciones "
    "y sus subc\u00f3digos se mueven con \u00e9l:"
)
NO_COLOR: Final = "sin color"
NOT_CODABLE_SUFFIX: Final = "categor\u00eda, no se aplica"
NOT_CODABLE: Final = "Ese c\u00f3digo es una categor\u00eda y no se puede aplicar a citas. Elija un subc\u00f3digo."
CODE_EDITED: Final = (
    "C\u00f3digo actualizado. El cambio se ve en todas sus citas; las citas y codificaciones no se modificaron."
)
CODE_MOVED: Final = "C\u00f3digo movido. Conserva sus codificaciones y sus subc\u00f3digos."
CODE_UNCHANGED: Final = "No hab\u00eda cambios que guardar."
CODE_STALE: Final = "El c\u00f3digo cambi\u00f3 o ya no existe. No se modific\u00f3 nada; la lista se actualiz\u00f3."
CODE_CYCLE: Final = "Un c\u00f3digo no se puede mover dentro de s\u00ed mismo ni de uno de sus subc\u00f3digos."


# --- codebook export (Stage 5.9) ---------------------------------------------------------------------------------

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
    text = (
        f"Libro de c\u00f3digos exportado ({FORMAT_NAMES[summary.export_format.value]}): {summary.codes} "
        f"c\u00f3digos ({summary.root_codes} en la ra\u00edz, {summary.non_codable} categor\u00edas que no se "
        f"aplican), {summary.direct_codings} codificaciones directas."
    )
    text += _export_formula_protection_note(
        summary.export_format.value, summary.protected_cells, include_exact_alt=False
    )
    text += _export_xlsx_truncation_note(summary.truncated_cells)
    return f"{text} {CODEBOOK_PRIVACY_REMINDER}"


def color_text(color: str | None) -> str:
    """The colour as text, so colour is never the only way to tell codes apart."""
    return f"color {color}" if color else NO_COLOR


def code_change_failed_text(error: ErrorInfoLike, reason: str | None) -> str:
    """A refused or failed code edit or move: the project did not change."""
    if error.category == "internal":
        return f"Error interno inesperado; el c\u00f3digo no se modific\u00f3. ({error.code})"
    if error.code == "REFERENCE_NOT_FOUND" and reason in ("changed", None):
        return f"{CODE_STALE} ({error.code})"
    if error.code == "CONSTRAINT_VIOLATION" and reason == "cycle":
        return f"{CODE_CYCLE} ({error.code})"
    if error.code == "CONSTRAINT_VIOLATION" and reason == "empty":
        return f"El nombre del c\u00f3digo no puede estar vac\u00edo; no se modific\u00f3 nada. ({error.code})"
    if reason == "pre_change_backup":
        return (
            "No se pudo crear ni reutilizar una copia de seguridad verificada antes del cambio; el c\u00f3digo no se "
            f"modific\u00f3. ({error.code})"
        )
    detail = CODES.get(error.code, "No se pudo completar la operaci\u00f3n.")
    return f"El c\u00f3digo no se modific\u00f3. {detail} ({error.code})"


def busy_text(running: str | None, first_queued: str | None, queued: int) -> str:
    """The busy indicator: what is running and how many requests wait behind it, or what waits to start."""
    if running is not None:
        return f"{running} ({queued} en espera)" if queued else running
    if first_queued is not None:
        return f"{first_queued} (en espera)"
    return ""


# --- retrieval by code, optionally with subcodes (Stage 6b) ---------------------------------------------------------

DOCUMENT_TAB_TITLE: Final = "Documento"
RETRIEVAL_TAB_TITLE: Final = "Citas codificadas"
MEMOS_TAB_TITLE: Final = "Memos"
CENTER_TABS_ACCESSIBLE: Final = "\u00c1rea central"
SHOW_RETRIEVAL_TAB: Final = "Ver citas codificadas"
INCLUDE_SUBCODES: Final = "Incluir subc\u00f3digos"
RETRIEVAL_HIERARCHY_DAMAGED: Final = (
    "La jerarqu\u00eda de c\u00f3digos del proyecto est\u00e1 da\u00f1ada (un c\u00f3digo sin superior o un ciclo). "
    "No se muestran resultados parciales; compruebe la integridad del proyecto."
)
CATEGORY_NOT_APPLIED: Final = "categor\u00eda: no se aplica directamente"


def retrieval_counts_text(
    total: int, direct: int, subcode_only: int, matching_codings: int, *, include_subcodes: bool, codable: bool
) -> str:
    """The result counts under "Citas codificadas": distinct quotations and matching codings (never mixed up)."""
    if include_subcodes:
        text = (
            f"Citas: {total} (directas: {direct}; solo por subc\u00f3digos: {subcode_only})"
            f" \u00b7 Codificaciones coincidentes: {matching_codings}"
        )
    else:
        text = f"Citas: {total} \u00b7 Codificaciones: {matching_codings}"
    return text if codable else f"{text} \u00b7 {CATEGORY_NOT_APPLIED}"


def retrieval_match_text(matches: list[tuple[bool, tuple[str, ...]]]) -> str:
    """Which codings matched: ``(is_direct, path)`` per coding; a subcode shows its path below the selected code."""
    separator = " \u203a "
    parts = [
        f"{path[0]} (directa)" if direct else f"{separator.join(path[1:])} (subc\u00f3digo)" for direct, path in matches
    ]
    return "Coincide: " + "; ".join(parts)


def retrieval_error_text(error: ErrorInfoLike, reason: str | None) -> str:
    """A refused or failed retrieval: no (partial) result is shown."""
    if error.category == "internal":
        return f"Error interno inesperado; no se pudieron buscar las citas. ({error.code})"
    if error.code == "INVALID_STORED_RECORD" and reason == "code_hierarchy":
        return f"{RETRIEVAL_HIERARCHY_DAMAGED} ({error.code})"
    return refusal_text(error.code, reason, None)


# --- the quotation context preview (Stage A9.3c2b2) -----------------------------------------------------------------

VIEW_QUOTATION_CONTEXT: Final = "Ver contexto de la cita"
CONTEXT_MISMATCH: Final = (
    "La respuesta no corresponde a la cita solicitada; no se muestra ning\u00fan contexto. "
    "El texto del documento no se ha modificado."
)
CONTEXT_STALE_REFERENCE: Final = (
    "La cita ya no existe o cambi\u00f3 desde que se mostr\u00f3 la lista; no se muestra contexto. "
    "Vuelva a seleccionarla; si el aviso se repite, actualice la lista de citas."
)
CONTEXT_INTEGRITY: Final = (
    "El contexto de esta cita no se puede mostrar: los datos guardados no superaron la comprobaci\u00f3n de "
    "integridad. No se muestra texto sin verificar y no se modific\u00f3 nada."
)


class ContextErrorLike(ErrorInfoLike, Protocol):
    """``ErrorInfoLike`` plus the flag that tells a damaged project from a stale or wrong request."""

    @property
    def integrity(self) -> bool: ...


def context_error_text(error: ContextErrorLike, reason: str | None) -> str:
    """The content-free Spanish explanation of a failed context request, with the stable code for support.

    ``integrity`` (``IntegrityError``: the stored project is damaged or inconsistent) is the only thing that gets the
    damage wording. The codes of the two kinds overlap, so they are never told apart by code. A stale reference is an
    ordinary refusal and is never presented as damage. Nothing here repeats what the quotation said."""
    if error.category == "internal":
        return f"Error interno inesperado; no se pudo cargar el contexto de la cita. ({error.code})"
    if error.integrity:
        return f"{CONTEXT_INTEGRITY} ({error.code})"
    if error.code in ("REFERENCE_NOT_FOUND", "REVISION_MISMATCH"):
        return f"{CONTEXT_STALE_REFERENCE} ({error.code})"
    return f"No se pudo cargar el contexto de la cita. {refusal_text(error.code, reason, None)}"


# --- the retrieval filter of "Citas codificadas" (Stage A9.2c1) ----------------------------------------------------

FILTER_QUOTATIONS: Final = "Filtrar citas\u2026"
CLEAR_QUOTATION_FILTERS: Final = "Quitar filtros de citas"
RETRIEVAL_FILTERS_BUTTON: Final = "Filtros"
RETRIEVAL_FILTERS_ACCESSIBLE: Final = "Filtros de citas"
RETRIEVAL_FILTERS_BUTTON_HINT: Final = (
    "Filtrar las citas codificadas por documento, grupo o atributo. "
    "Para leer los criterios completos, abra Detalles de la recuperaci\u00f3n desde este men\u00fa."
)
RETRIEVAL_RESULTS_UNAVAILABLE: Final = "Citas no disponibles"
RETRIEVAL_RESULTS_UNAVAILABLE_DETAIL: Final = (
    "Los resultados anteriores ya no est\u00e1n vigentes. Vuelva a aplicar el filtro para recuperar las citas."
)
RETRIEVAL_FILTER_UPDATING: Final = "Filtro activo: actualizando\u2026"
RETRIEVAL_FILTER_FAILED_SHORT: Final = "Filtro activo: error"
RETRIEVAL_FILTER_FAILED: Final = (
    "No se pudo aplicar el filtro de citas; no se muestran citas sin filtrar. Quite o corrija el filtro."
)
RETRIEVAL_FILTER_MISMATCH: Final = (
    "La respuesta del filtro de citas no corresponde a la solicitud; no se muestran resultados."
)
RETRIEVAL_FILTER_NO_MATCH: Final = "Ninguna cita cumple el filtro."


def retrieval_filter_description(documents: int, groups: int, attributes: int) -> str:
    """The active criteria as counts (``2 documentos, 1 grupo``): never names, so it cannot go out of date."""
    parts = [
        _count(number, singular, plural)
        for number, singular, plural in (
            (documents, "documento", "documentos"),
            (groups, "grupo", "grupos"),
            (attributes, "atributo", "atributos"),
        )
        if number
    ]
    return ", ".join(parts)


def retrieval_filter_summary_text(state: str, documents: int, groups: int, attributes: int) -> str:
    """The short line above the coded quotations (it must fit a narrow panel): empty without a filter, otherwise
    ``Filtro activo: 2 documentos, 1 grupo``, ``Filtro activo: actualizando...`` or ``Filtro activo: error``."""
    if not (documents or groups or attributes):
        return ""
    if state == "unavailable":
        return RETRIEVAL_RESULTS_UNAVAILABLE
    if state == "pending":
        return RETRIEVAL_FILTER_UPDATING
    if state == "failed":
        return RETRIEVAL_FILTER_FAILED_SHORT
    return f"Filtro activo: {retrieval_filter_description(documents, groups, attributes)}"


def retrieval_filter_summary_tooltip(state: str, documents: int, groups: int, attributes: int) -> str:
    """The same line as a whole sentence (tooltip and accessible name)."""
    if not (documents or groups or attributes):
        return ""
    if state == "failed":
        return RETRIEVAL_FILTER_FAILED
    shown = retrieval_filter_description(documents, groups, attributes)
    if state == "pending":
        return f"{RETRIEVAL_FILTER_UPDATING} ({shown})"
    if state == "unavailable":
        return f"{RETRIEVAL_RESULTS_UNAVAILABLE} ({shown})"
    return f"Filtro de citas activo: {shown}"


def filtered_retrieval_counts_text(
    total: int,
    unfiltered_total: int,
    direct: int,
    subcode_only: int,
    matching_codings: int,
    documents_in_scope: int,
    documents_total: int,
    *,
    include_subcodes: bool,
    codable: bool,
) -> str:
    """The counts under "Citas codificadas" while a filter is active: every figure comes from the result's own counts
    (never from the visible rows). The quotations that pass the filter are shown against those of the same code and
    subcode setting without a filter; the documents in scope against all the project's documents."""
    head = f"Citas con filtro: {total} de {unfiltered_total} sin filtro"
    if include_subcodes:
        head += f" (directas: {direct}; solo por subc\u00f3digos: {subcode_only})"
        coding = f"Codificaciones coincidentes: {matching_codings}"
    else:
        coding = f"Codificaciones: {matching_codings}"
    text = f"{head} \u00b7 {coding} \u00b7 Documentos en el filtro: {documents_in_scope} de {documents_total}"
    if total == 0:
        text = f"{RETRIEVAL_FILTER_NO_MATCH} {text}"
    return text if codable else f"{text} \u00b7 {CATEGORY_NOT_APPLIED}"


# Stage A9.2e: what is *painted* in the narrow right column while a filter is active. The full sentences above stay the
# label texts, tooltips and accessible names; these are their one-line abridgements (never a different meaning).
RETRIEVAL_FILTER_ACTIVE_SHORT: Final = "Filtro activo"
RETRIEVAL_FILTER_UPDATING_SHORT: Final = "Actualizando\u2026"
RETRIEVAL_FILTER_FAILED_BRIEF: Final = "Filtro con error"


def retrieval_filter_summary_abridged(state: str, documents: int, groups: int, attributes: int) -> str:
    """The criteria line of the heading when the whole of ``retrieval_filter_summary_text`` does not fit: the state
    alone (the counts of criteria are in the tooltip and the accessible name, the dialog lists the criteria)."""
    if not (documents or groups or attributes):
        return ""
    if state == "unavailable":
        return RETRIEVAL_RESULTS_UNAVAILABLE
    if state == "pending":
        return RETRIEVAL_FILTER_UPDATING_SHORT
    if state == "failed":
        return RETRIEVAL_FILTER_FAILED_BRIEF
    return RETRIEVAL_FILTER_ACTIVE_SHORT


def filtered_retrieval_counts_abridged(
    total: int, unfiltered_total: int, documents_in_scope: int, documents_total: int, *, codable: bool
) -> str:
    """The one-line counts under an active filter, for when ``filtered_retrieval_counts_text`` (the whole detail, the
    tooltip and the accessible name) does not fit on one line: the quotations that pass against all of them, and the
    documents in scope against all the documents. Without results it says so first (a valid empty state)."""
    if total == 0:
        text = f"{RETRIEVAL_FILTER_NO_MATCH.rstrip('.')} ({total} de {unfiltered_total})"
    else:
        text = f"Citas: {total} de {unfiltered_total} \u00b7 Documentos: {documents_in_scope} de {documents_total}"
    return text if codable else f"{text} \u00b7 {CATEGORY_NOT_APPLIED}"


def filtered_retrieval_error_text(error: ErrorInfoLike, reason: str | None) -> str:
    """A refused or failed filtered retrieval: the reason, and that nothing (unfiltered) is shown instead."""
    return f"{retrieval_error_text(error, reason)} {RETRIEVAL_FILTER_FAILED}"


# --- keyboard-accessible details of the retrieval (Stage A9.2f) ------------------------------------------------------
# The painted summary and counts may be abridged; their whole sentences are the tooltips and accessible names. This is
# the same information as a read-only window that a keyboard-only person can open and read. It states nothing new: the
# sentences are the ones above, the names are those of the project's own documents, groups and attributes.

RETRIEVAL_DETAILS: Final = "Detalles de la recuperaci\u00f3n\u2026"
RETRIEVAL_DETAILS_TITLE: Final = "Detalles de la recuperaci\u00f3n"
RETRIEVAL_DETAILS_CLOSE: Final = "Cerrar"
RETRIEVAL_DETAILS_UNFILTERED: Final = "Las citas se muestran sin filtro de citas."
RETRIEVAL_DETAILS_CRITERIA: Final = "Se cumplen todos estos criterios:"
RETRIEVAL_DETAILS_NO_CODE: Final = (
    "No hay ning\u00fan c\u00f3digo seleccionado: seleccione uno para ver sus citas y su recuento."
)
RETRIEVAL_DETAILS_UPDATING: Final = (
    "Las citas se est\u00e1n actualizando: todav\u00eda no hay recuento vigente. "
    "Los criterios se mostrar\u00e1n al terminar."
)
RETRIEVAL_DETAILS_LOADING: Final = "Las citas del c\u00f3digo se est\u00e1n cargando: todav\u00eda no hay recuento."
RETRIEVAL_DETAILS_FAILED: Final = "La recuperaci\u00f3n no se complet\u00f3: no se muestran citas ni recuento."


def _escape_retrieval_character(char: str) -> bool:
    """Escape Qt text markers, invisible selectors and letters outside the Latin script."""
    point = ord(char)
    category = unicodedata.category(char)
    return (
        category in {"Cc", "Cf", "Zl", "Zp"}
        or char in "\u00a0\ufffc"
        # QTextDocument uses U+FDD0/U+FDD1 as frame boundaries.
        or 0xFDD0 <= point <= 0xFDEF
        or (point & 0xFFFF) >= 0xFFFE
        or 0xFE00 <= point <= 0xFE0F
        or 0xE0100 <= point <= 0xE01EF
        or 0x180B <= point <= 0x180D
        or point == 0x180F
        or (point > 127 and category.startswith("L") and not unicodedata.name(char, "").startswith("LATIN "))
    )


def retrieval_text_choice(value: str, ambiguous: bool, *, identifier: str = "") -> str:
    """Quote one exact criterion, with reversible escapes and the chooser's Unicode cues."""
    escapes = {"\\": "\\\\", "\u00ab": "\\\u00ab", "\u00bb": "\\\u00bb", "\n": "\\n", "\r": "\\r", "\t": "\\t"}
    parts: list[str] = []
    for char in value:
        if char in escapes:
            parts.append(escapes[char])
        elif _escape_retrieval_character(char):
            digits = 4 if ord(char) <= 0xFFFF else 8
            parts.append(f"\\{'u' if digits == 4 else 'U'}{ord(char):0{digits}X}")
        else:
            parts.append(char)
    shown = "\u00ab" + "".join(parts) + "\u00bb"
    if ambiguous or has_invisible_text(value):
        shown += f" [{codepoints_text(value, limit=len(value) if ambiguous else 6)}]"
    return f"{shown} (id {identifier})" if identifier else shown


def retrieval_value_identity(value: str) -> str:
    """Every original code point, in order, with no visual-ambiguity heuristic or truncation."""
    return "[" + " ".join(f"U+{ord(char):04X}" for char in value) + "]"


def named_retrieval_criteria(
    documents: Sequence[str], groups: Sequence[str], attributes: Sequence[tuple[str, list[str], bool]]
) -> tuple[str, list[str]]:
    """First criterion for the heading and all alternatives for the accessible details."""
    items: list[str] = []
    lines: list[str] = []
    for singular, plural, names in (("documento", "Documentos", documents), ("grupo", "Grupos", groups)):
        if names:
            items.extend(f"{singular} {name}" for name in names)
            lines.append(f"{plural}: " + " o ".join(names))
    for name, values, missing in attributes:
        alternatives = [*values, NO_VALUE_CHECK] if missing else values
        first = alternatives[0]
        if len(alternatives) > 1:
            first += f" (+{_count(len(alternatives) - 1, 'opci\u00f3n', 'opciones')})"
        items.append(f"{name} = {first}")
        lines.append(f"Atributo {name}: " + " o ".join(alternatives))
    preview = items[0] if items else ""
    if len(items) > 1:
        preview += f" (+{len(items) - 1})"
    return preview, lines


def retrieval_details_text(*, summary: str, criteria: Sequence[str], outcome: str, counts: str) -> str:
    """The details of the retrieval: the filter (``summary`` is the whole summary sentence, empty without a filter), its
    criteria and the counts. ``outcome`` says what there is to count: ``counts`` (the whole counts sentence is
    ``counts``), ``updating``, ``loading``, ``failed`` or ``no_code``."""
    parts = [summary or RETRIEVAL_DETAILS_UNFILTERED]
    if criteria:
        parts.append("\n".join([RETRIEVAL_DETAILS_CRITERIA, *(f"- {line}" for line in criteria)]))
    parts.append(
        {
            "counts": counts,
            "updating": RETRIEVAL_DETAILS_UPDATING,
            "loading": RETRIEVAL_DETAILS_LOADING,
            "failed": RETRIEVAL_DETAILS_FAILED,
            "unavailable": RETRIEVAL_RESULTS_UNAVAILABLE_DETAIL,
            "no_code": RETRIEVAL_DETAILS_NO_CODE,
        }[outcome]
    )
    return "\n\n".join(parts)


# --- the retrieval filter follows changes to documents, groups and attributes (Stage A9.2c2) ------------------------


def retrieval_filter_removed_text(removed: list[str], *, emptied: bool) -> str:
    """Which references were taken out of the retrieval filter because they no longer exist, and (when nothing is left)
    that the panel now shows the unfiltered quotations. Names only come from the project's own documents, groups and
    attributes; this is a banner, never a log line."""
    if len(removed) == 1:
        text = f"Se quit\u00f3 del filtro de citas {removed[0]}, que ya no existe."
    else:
        text = f"Se quitaron del filtro de citas {', '.join(removed)}, que ya no existen."
    if emptied:
        return f"{text} El filtro de citas qued\u00f3 vac\u00edo: se muestran las citas sin filtrar."
    return f"{text} Se actualiz\u00f3 la lista de citas."


def retrieval_filter_refresh_error_text(error: ErrorInfoLike) -> str:
    """The criteria could not be checked against the project after a change: they were left as they were and nothing
    unfiltered is shown instead."""
    text = CODES.get(error.code, "No se pudo completar la operaci\u00f3n.")
    return f"No se pudo actualizar el filtro de citas tras el cambio. {text} ({error.code}) {RETRIEVAL_FILTER_FAILED}"


# --- the code tree refuses a damaged hierarchy (Stage 6b.1) ---------------------------------------------------------

CODE_TREE_HIERARCHY_DAMAGED: Final = (
    "La jerarqu\u00eda de c\u00f3digos del proyecto est\u00e1 da\u00f1ada (un c\u00f3digo sin superior o un ciclo). "
    "No se muestra el \u00e1rbol de c\u00f3digos para no presentar una jerarqu\u00eda incompleta como completa; "
    "compruebe la integridad del proyecto."
)


def code_tree_error_text(error: ErrorInfoLike, reason: str | None) -> str:
    """The code tree could not be loaded: nothing partial is shown."""
    if error.category == "internal":
        return f"Error interno inesperado; no se pudo cargar el \u00e1rbol de c\u00f3digos. ({error.code})"
    if error.code == "INVALID_STORED_RECORD" and reason == "code_hierarchy":
        return f"{CODE_TREE_HIERARCHY_DAMAGED} ({error.code})"
    return refusal_text(error.code, reason, None)


# --- document groups (Stage A7.3) -------------------------------------------------------------------------------------

GROUPS_TITLE: Final = "Grupos de documentos"
GROUP_MEMBERS_TITLE: Final = "Documentos del grupo"
NEW_GROUP: Final = "Nuevo grupo\u2026"
EDIT_GROUP: Final = "Editar grupo\u2026"
GROUP_MEMBERS: Final = "Miembros del grupo\u2026"
DELETE_GROUP: Final = "Eliminar grupo\u2026"
OPEN_GROUP_DOCUMENT: Final = "Abrir documento del grupo"
NO_GROUPS: Final = "No hay grupos. Use \u00abNuevo grupo\u2026\u00bb para crear uno."
NO_GROUP_SELECTED: Final = "Seleccione un grupo para ver sus documentos."
NO_MEMBERS: Final = "Este grupo no tiene documentos. Use \u00abMiembros del grupo\u2026\u00bb para a\u00f1adirlos."
SELECT_GROUP_FIRST: Final = "Seleccione primero un grupo."
SELECT_MEMBER_FIRST: Final = "Seleccione primero un documento del grupo."
GROUP_CREATED: Final = "Grupo creado."
GROUP_EDITED: Final = "Grupo actualizado."
GROUP_UNCHANGED: Final = "No hab\u00eda cambios que guardar."
GROUP_GONE: Final = "El grupo ya no existe; se actualiz\u00f3 la lista."
GROUP_FORM_NEW: Final = "Nuevo grupo"
GROUP_FORM_EDIT: Final = "Editar grupo"
GROUP_DELETE_ACCEPT: Final = "Eliminar grupo"
GROUP_REMOVE_ACCEPT: Final = "Quitar documentos"

GROUP_NAME_REASONS: Final = {
    "empty": "Escriba un nombre para el grupo.",
    "whitespace_only": "El nombre no puede estar formado solo por espacios.",
    "too_long": "El nombre es demasiado largo (m\u00e1ximo 128 caracteres).",
    "nul_character": "El nombre no puede contener el car\u00e1cter nulo (U+0000).",
    "lone_surrogate": "El nombre contiene un car\u00e1cter Unicode no v\u00e1lido.",
    "not_text": "El nombre no es v\u00e1lido.",
}


def group_name_text(reason: str) -> str:
    """Why a group name was refused (a fixed sentence; the name itself is never repeated)."""
    return GROUP_NAME_REASONS.get(reason, "El nombre no es v\u00e1lido.")


def group_label(name: str, members: int) -> str:
    return f"{name} ({members})"


def group_members_prompt(name: str) -> str:
    return f"Marque los documentos que pertenecen al grupo \u00ab{name}\u00bb:"


def _count(number: int, singular: str, plural: str) -> str:
    """``1 documento`` / ``2 documentos`` (Spanish plural agreement for a count shown in a sentence)."""
    return f"{number} {singular if number == 1 else plural}"


def group_members_summary(checked: int, total: int) -> str:
    return f"Seleccionados: {checked} de {total}"


def group_members_changed_text(added: int, removed: int) -> str:
    return (
        f"Miembros del grupo actualizados ({_count(added, 'a\u00f1adido', 'a\u00f1adidos')}, "
        f"{_count(removed, 'quitado', 'quitados')})."
    )


def group_deleted_text(removed_memberships: int) -> str:
    return (
        f"Grupo eliminado ({_count(removed_memberships, 'pertenencia', 'pertenencias')}). "
        "Los documentos no se eliminaron. Se conserva la copia de seguridad verificada anterior."
    )


def group_delete_confirmation(name: str, members: int) -> str:
    return (
        f"Se eliminar\u00e1 el grupo \u00ab{name}\u00bb y {_count(members, 'pertenencia', 'pertenencias')} "
        "de documentos. Los documentos no se eliminan. "
        "Antes se crear\u00e1 (o reutilizar\u00e1) una copia de seguridad verificada. No hay deshacer."
    )


def group_removal_confirmation(name: str, removed: int) -> str:
    verb = "Se quitar\u00e1" if removed == 1 else "Se quitar\u00e1n"
    return (
        f"{verb} {_count(removed, 'documento', 'documentos')} del grupo \u00ab{name}\u00bb. "
        "Los documentos no se eliminan. "
        "Antes se crear\u00e1 (o reutilizar\u00e1) una copia de seguridad verificada."
    )


def group_error_text(error: ErrorInfoLike, reason: str | None) -> str:
    """A Spanish sentence for a refused group command, with the stable code for support. Names are never repeated."""
    code = error.code
    if code == "DUPLICATE_NAME":
        text = "Ya existe un grupo con ese nombre."
    elif code in {"CONSTRAINT_VIOLATION", "VALUE_TOO_LARGE", "INVALID_TEXT_VALUE"} and reason in GROUP_NAME_REASONS:
        text = group_name_text(reason)
    elif code == "REFERENCE_NOT_FOUND" and reason == "members_changed":
        text = (
            "Los documentos del grupo cambiaron mientras tanto. Se actualiz\u00f3 la lista; "
            "revise y vuelva a intentarlo."
        )
    elif code == "REFERENCE_NOT_FOUND" and reason == "changed":
        text = "El grupo cambi\u00f3 o ya no existe. Se actualiz\u00f3 la lista; vuelva a intentarlo."
    elif code == "REFERENCE_NOT_FOUND":
        text = "Uno de los documentos ya no existe. Se actualiz\u00f3 la lista."
    elif reason == "pre_change_backup":
        text = "No se pudo crear ni reutilizar la copia de seguridad verificada; no se hizo ning\u00fan cambio."
    else:
        text = CODES.get(code, "No se pudo completar la operaci\u00f3n.")
    return f"{text} ({code})"


# --- typed document attributes (Stage A7.4) --------------------------------------------------------------------------

ATTRIBUTES_TITLE: Final = "Atributos del proyecto"
DOCUMENT_ATTRIBUTES_TITLE: Final = "Atributos del documento"
NEW_ATTRIBUTE: Final = "Nuevo atributo\u2026"
EDIT_ATTRIBUTE: Final = "Editar atributo\u2026"
DELETE_ATTRIBUTE: Final = "Eliminar atributo\u2026"
EDIT_DOCUMENT_ATTRIBUTES: Final = "Editar atributos\u2026"
NO_ATTRIBUTES: Final = "No hay atributos. Use \u00abNuevo atributo\u2026\u00bb para definir uno."
NO_DOCUMENT_SELECTED: Final = "Seleccione un documento para ver sus atributos."
NO_ATTRIBUTE_SELECTED: Final = "Seleccione primero un atributo."
NO_DOCUMENT_FOR_ATTRIBUTES: Final = "Seleccione primero un documento."
ATTRIBUTES_NOT_LOADED: Final = "Los atributos del documento a\u00fan se est\u00e1n cargando; vuelva a intentarlo."
DEFINE_ATTRIBUTES_FIRST: Final = "Primero defina atributos con \u00abNuevo atributo\u2026\u00bb."
ATTRIBUTE_CREATED: Final = "Atributo creado."
ATTRIBUTE_EDITED: Final = "Atributo actualizado."
ATTRIBUTE_UNCHANGED: Final = "No hab\u00eda cambios que guardar."
ATTRIBUTE_GONE: Final = "El atributo ya no existe; se actualiz\u00f3 la lista."
ATTRIBUTE_FORM_NEW: Final = "Nuevo atributo"
ATTRIBUTE_FORM_EDIT: Final = "Editar atributo"
ATTRIBUTE_DELETE_ACCEPT: Final = "Eliminar atributo"
ATTRIBUTE_TYPE_FIXED_NOTE: Final = "El tipo no se podr\u00e1 cambiar despu\u00e9s de crear el atributo."
ATTRIBUTE_TYPE_LOCKED_NOTE: Final = "El tipo de un atributo existente no se puede cambiar."
NO_VALUE_CHECK: Final = "Sin valor"
NO_VALUE_NOTE: Final = "Sin valor en este documento."
NO_VALUE_SHOWN: Final = "(sin valor)"
ATTRIBUTE_TEXT_CHARACTER_REFUSED: Final = (
    "El editor no puede conservar ese car\u00e1cter exactamente "
    "(espacio de no separaci\u00f3n o salto de l\u00ednea Unicode); no se insert\u00f3."
)
ATTRIBUTE_TEXT_READ_ONLY: Final = (
    "Este texto contiene caracteres que el editor no puede conservar exactamente; "
    "se puede dejar como est\u00e1 o quitar con \u00abSin valor\u00bb."
)
BOOLEAN_TRUE: Final = "S\u00ed"
BOOLEAN_FALSE: Final = "No"
ATTRIBUTE_CONVERTED_BANNER: Final = (
    "Se convirti\u00f3 el formato de un n\u00famero al formato can\u00f3nico (punto decimal). "
    "Rev\u00edselo y pulse Guardar de nuevo para confirmar."
)

ATTRIBUTE_TYPE_LABELS: Final = {
    "text": "Texto",
    "number": "N\u00famero",
    "date": "Fecha",
    "boolean": "S\u00ed/No",
}

ATTRIBUTE_NAME_REASONS: Final = {
    "empty": "Escriba un nombre para el atributo.",
    "whitespace_only": "El nombre no puede estar formado solo por espacios.",
    "too_long": "El nombre es demasiado largo (m\u00e1ximo 128 caracteres).",
    "nul_character": "El nombre no puede contener el car\u00e1cter nulo (U+0000).",
    "lone_surrogate": "El nombre contiene un car\u00e1cter Unicode no v\u00e1lido.",
    "not_text": "El nombre no es v\u00e1lido.",
}

#: Why a value was refused, by reason token (fixed sentences: the value itself is never repeated).
ATTRIBUTE_VALUE_REASONS: Final = {
    "empty": "Escriba un texto o marque \u00abSin valor\u00bb.",
    "too_long": "El texto es demasiado largo (m\u00e1ximo 1000 caracteres).",
    "nul_character": "El texto no puede contener el car\u00e1cter nulo (U+0000).",
    "lone_surrogate": "El texto contiene un car\u00e1cter Unicode no v\u00e1lido.",
    "not_text": "El valor no es v\u00e1lido.",
    "not_canonical_number": (
        "N\u00famero no v\u00e1lido. Use d\u00edgitos 0-9, signo - opcional y punto decimal, sin ceros sobrantes "
        "(por ejemplo -12.5)."
    ),
    "negative_zero": "El cero no lleva signo.",
    "too_many_digits": "El n\u00famero tiene demasiados d\u00edgitos (m\u00e1ximo 28).",
    "not_iso_date": "Fecha no v\u00e1lida. Use el formato aaaa-mm-dd (por ejemplo 2026-11-07).",
    "year_out_of_range": "El a\u00f1o debe estar entre 0001 y 9999.",
    "not_a_calendar_date": "Esa fecha no existe en el calendario.",
    "not_boolean": "Elija S\u00ed o No, o marque \u00abSin valor\u00bb.",
}


def attribute_type_label(kind: str) -> str:
    return ATTRIBUTE_TYPE_LABELS.get(str(kind), str(kind))


def attribute_name_text(reason: str) -> str:
    """Why an attribute name was refused (a fixed sentence; the name itself is never repeated)."""
    return ATTRIBUTE_NAME_REASONS.get(reason, "El nombre no es v\u00e1lido.")


def attribute_value_text(kind: str, reason: str) -> str:
    """Why a value was refused (a fixed sentence per reason; the value itself is never repeated)."""
    return ATTRIBUTE_VALUE_REASONS.get(reason, "El valor no es v\u00e1lido para el tipo del atributo.")


def attribute_row_title(name: str, kind: str) -> str:
    return f"{name} ({attribute_type_label(kind)})"


def attribute_editor_prompt(document_name: str) -> str:
    return f"Atributos del documento \u00ab{document_name}\u00bb. Marque \u00abSin valor\u00bb para quitar un valor."


def attribute_canonical_note(kind: str, canonical: str, *, converted: bool) -> str:
    """The canonical text that will be stored, shown next to the editor (and flagged when the input was converted)."""
    if converted:
        return f"Se guardar\u00e1 como {canonical} (formato can\u00f3nico; conversi\u00f3n pendiente de confirmar)."
    return f"Se guardar\u00e1 como {canonical}."


def attribute_value_display(kind: str, value: str | None) -> str:
    """A stored value as the person reads it (Spanish locale): dates as dd/mm/aaaa, numbers with a decimal comma,
    booleans as S\u00ed/No, text as stored with line breaks shown as spaces and a long text shortened (the tooltip
    holds the whole value)."""
    if value is None:
        return NO_VALUE_SHOWN
    if kind == "boolean":
        return BOOLEAN_TRUE if value == "true" else BOOLEAN_FALSE
    if kind == "date":
        return f"{value[8:10]}/{value[5:7]}/{value[0:4]}"
    if kind == "number":
        return value.replace(".", ",")
    shown = value if len(value) <= 160 else value[:157] + "\u2026"
    return " ".join(shown.split("\n"))


def attribute_label(name: str, kind: str, values: int) -> str:
    return f"{name} ({attribute_type_label(kind)}, {_count(values, 'valor', 'valores')})"


def attribute_deleted_text(removed_values: int) -> str:
    return (
        f"Atributo eliminado ({_count(removed_values, 'valor', 'valores')}). Los documentos no se eliminaron. "
        "Se conserva la copia de seguridad verificada anterior."
    )


def attribute_delete_confirmation(name: str, values: int) -> str:
    return (
        f"Se eliminar\u00e1 el atributo \u00ab{name}\u00bb y {_count(values, 'valor', 'valores')} de documentos. "
        "Los documentos no se eliminan. "
        "Antes se crear\u00e1 (o reutilizar\u00e1) una copia de seguridad verificada. No hay deshacer."
    )


def attribute_values_saved_text(added: int, replaced: int, cleared: int) -> str:
    if not (added or replaced or cleared):
        return ATTRIBUTE_UNCHANGED
    return (
        f"Atributos guardados ({_count(added, 'a\u00f1adido', 'a\u00f1adidos')}, "
        f"{_count(replaced, 'modificado', 'modificados')}, {_count(cleared, 'quitado', 'quitados')})."
    )


def attribute_error_text(error: ErrorInfoLike, reason: str | None, *, context: str = "definition") -> str:
    """A Spanish sentence for a refused attribute command, with the stable code for support. ``context`` says whether
    the refused request was about a definition (names) or about values. Names and values are never repeated."""
    code = error.code
    generic = CODES.get(code, "No se pudo completar la operaci\u00f3n.")
    if code == "DUPLICATE_NAME":
        text = "Ya existe un atributo con ese nombre."
    elif code in {"CONSTRAINT_VIOLATION", "VALUE_TOO_LARGE", "INVALID_TEXT_VALUE"} and reason is not None:
        if context == "definition" and reason in ATTRIBUTE_NAME_REASONS:
            text = attribute_name_text(reason)
        elif context == "values" and reason in ATTRIBUTE_VALUE_REASONS:
            text = attribute_value_text("", reason)
        elif reason == "immutable":
            text = "El tipo de un atributo no se puede cambiar."
        else:
            text = generic
    elif code == "REFERENCE_NOT_FOUND" and reason == "values_changed":
        text = (
            "Los atributos del documento cambiaron mientras tanto. Se actualiz\u00f3 la lista; "
            "revise y vuelva a intentarlo. No se sobrescribi\u00f3 nada."
        )
    elif code == "REFERENCE_NOT_FOUND" and reason == "changed":
        text = "El atributo cambi\u00f3 o ya no existe. Se actualiz\u00f3 la lista; vuelva a intentarlo."
    elif code == "REFERENCE_NOT_FOUND":
        text = "Un atributo o el documento ya no existe. Se actualiz\u00f3 la lista; vuelva a intentarlo."
    elif reason == "pre_change_backup":
        text = "No se pudo crear ni reutilizar la copia de seguridad verificada; no se hizo ning\u00fan cambio."
    else:
        text = generic
    return f"{text} ({code})"


# --- document filters of the Documentos navigator (Stage A7.6) -------------------------------------------------------

FILTERS_BUTTON: Final = "Filtros"
FILTERS_BUTTON_HINT: Final = (
    "Filtrar la lista de documentos por grupo o atributo. El filtro solo vale para esta sesi\u00f3n."
)
FILTER_DOCUMENTS: Final = "Filtrar documentos\u2026"
CLEAR_FILTERS: Final = "Quitar filtros"
OUTSIDE_FILTER: Final = "Fuera del filtro"
OUTSIDE_FILTER_TIP: Final = (
    "Este documento est\u00e1 abierto pero no cumple el filtro. Se oculta de la lista al abrir otro documento."
)
FILTER_NO_DOCUMENTS: Final = "Sin documentos"
FILTER_NO_DOCUMENTS_LONG: Final = "El proyecto no tiene documentos."
FILTER_UPDATING: Final = "Filtro: actualizando\u2026"
FILTER_FAILED: Final = "No se pudo aplicar el filtro; la lista no est\u00e1 filtrada."
FILTER_FAILED_SHORT: Final = "Filtro: error"
FILTER_CHOICES_ACCESSIBLE: Final = "Opciones del filtro de documentos"

FILTER_DIALOG_TITLE: Final = "Filtrar documentos"
FILTER_DIALOG_EXPLANATION: Final = (
    "Se muestran los documentos que cumplen todo lo marcado. Grupos: basta con pertenecer a uno de los marcados (O). "
    "Dentro de un atributo basta con uno de sus valores marcados, o \u00abSin valor\u00bb (O). "
    "Los grupos y cada atributo con valores marcados se combinan todos a la vez (Y). "
    "La comparaci\u00f3n es exacta: distingue may\u00fasculas, tildes, espacios y formas Unicode."
)
FILTER_GROUPS_SECTION: Final = "Grupos de documentos"
FILTER_ATTRIBUTES_SECTION: Final = "Atributos"
FILTER_NO_GROUPS: Final = "No hay grupos."
FILTER_NO_ATTRIBUTES: Final = "No hay atributos."
FILTER_APPLY: Final = "Aplicar"
FILTER_CANCEL: Final = "Cancelar"
FILTER_CLEAR_ALL: Final = "Quitar todos"
FILTER_MISSING_TIP: Final = "Documentos que no tienen ning\u00fan valor para este atributo."
FILTER_ZERO_COUNT_TIP: Final = "Ning\u00fan documento tiene hoy este valor; puede desmarcarlo."


def filter_group_label(name: str, members: int) -> str:
    return f"{name} ({members})"


def filter_attribute_section(name: str, kind: str) -> str:
    return f"{name} \u2014 {attribute_type_label(kind)}"


def filter_missing_label(count: int) -> str:
    return f"{NO_VALUE_CHECK} ({count})"


def _is_special(char: str) -> bool:
    """A character that tells two look-alike texts apart: anything outside ASCII, and every white-space or
    non-printable character (an ordinary space included, since a trailing one is invisible)."""
    return ord(char) > 127 or char.isspace() or not char.isprintable()


def codepoints_text(value: str, limit: int = 6) -> str:
    """How a text is told apart from a look-alike: its special code points with their 1-based position (``U+0301@5``:
    anything outside ASCII and every white-space or control character) and its length in characters (code points),
    e.g. ``U+0301@5; 5 car.``; a text with nothing special shows only its length. At most ``limit`` special code points
    are listed, then an ellipsis. Display only: the stored text is never changed or normalized."""
    special = [f"U+{ord(char):04X}@{position}" for position, char in enumerate(value, 1) if _is_special(char)]
    listed = " ".join(special[:limit]) + ("\u2026" if len(special) > limit else "")
    length = f"{len(value)} car."
    return f"{listed}; {length}" if listed else length


def has_invisible_text(value: str) -> bool:
    """Whether a text has characters a person cannot see or tell apart: leading or trailing white space, control or
    format characters, white space other than an ordinary space, a line break."""
    if value != value.strip():
        return True
    return any(
        unicodedata.category(char) in {"Cc", "Cf", "Zl", "Zp"} or (unicodedata.category(char) == "Zs" and char != " ")
        for char in value
    )


def filter_value_label(kind: str, value: str, count: int, ambiguous: bool) -> str:
    """One stored value as a choice: how it reads, the number of documents (``0`` for a selected value nobody holds any
    more), and for a text that looks like another choice or hides characters, its code points."""
    shown = attribute_value_display(kind, value)
    if kind == "text" and (ambiguous or has_invisible_text(value)):
        shown = f"{shown} [{codepoints_text(value)}]"
    return f"{shown} ({count})"


def document_row_label(name: str, *, outside: bool) -> str:
    return f"{name} \u2014 {OUTSIDE_FILTER}" if outside else name


def filter_summary_text(state: str, matched: int, total: int) -> str:
    """The short line above the document list (it must fit a narrow navigator): ``Sin filtros (12)``,
    ``Filtro: 3 de 12``, ``Filtro: 0 de 12``, ``Filtro: actualizando...``, ``Filtro: error`` or ``Sin documentos``.
    The full sentence is ``filter_summary_tooltip``."""
    if total == 0:
        return FILTER_NO_DOCUMENTS
    if state == "none":
        return f"Sin filtros ({total})"
    if state == "pending":
        return FILTER_UPDATING
    if state == "failed":
        return FILTER_FAILED_SHORT
    return f"Filtro: {matched} de {total}"


def filter_summary_tooltip(state: str, matched: int, total: int) -> str:
    """The same line as a whole sentence (the summary's tooltip and accessible name)."""
    if total == 0:
        return FILTER_NO_DOCUMENTS_LONG
    if state == "none":
        return f"Sin filtros ({_count(total, 'documento', 'documentos')})"
    if state == "pending":
        return FILTER_UPDATING
    if state == "failed":
        return FILTER_FAILED
    if matched == 0:
        return f"Filtro activo: ning\u00fan documento coincide (0 de {_count(total, 'documento', 'documentos')})"
    return f"Filtro activo: {matched} de {_count(total, 'documento', 'documentos')}"


def filter_removed_text(removed: list[str]) -> str:
    """The sentence that tells the researcher which conditions were taken out of the filter because the group or
    attribute they referred to no longer exists."""
    if len(removed) == 1:
        return f"Se quit\u00f3 del filtro {removed[0]}, que ya no existe. Se actualiz\u00f3 la lista."
    return f"Se quitaron del filtro {', '.join(removed)}, que ya no existen. Se actualiz\u00f3 la lista."


def filter_error_text(error: ErrorInfoLike) -> str:
    """A Spanish sentence for a filter that could not be applied, with the stable code for support."""
    if error.code == "REFERENCE_NOT_FOUND":
        text = "El filtro usa un grupo o un atributo que ya no existe. Se est\u00e1 actualizando."
    else:
        text = CODES.get(error.code, "No se pudo completar la operaci\u00f3n.")
    return f"No se pudo aplicar el filtro; la lista no est\u00e1 filtrada. {text} ({error.code})"


# --- analytic memos, linked evidence and quotation comments (Stage A8.3) --------------------------------------------

SHOW_MEMOS_TAB: Final = "Memos"
SHOW_MEMOS_MENU_ITEM: Final = "Ir a Memos"
SHOW_MEMOS_TIP: Final = "Abrir la pesta\u00f1a Memos (Ctrl+M)"
DOCUMENT_MEMOS: Final = "Memos del documento\u2026"
CODE_MEMOS: Final = "Memos del c\u00f3digo\u2026"
QUOTATION_MEMOS: Final = "Memos de la cita\u2026"
QUOTATION_COMMENT: Final = "Comentario de la cita\u2026"
QUOTATION_COMMENT_TITLE: Final = "Comentario de la cita"
QUOTATION_COMMENT_SNIPPET: Final = "Cita:"
QUOTATION_COMMENT_LABEL: Final = (
    "Comentario de la cita (nota breve sobre esta cita; distinto de un memo anal\u00edtico):"
)
QUOTATION_COMMENT_HINT: Final = (
    "Se guarda exactamente como se escribe (sin recortar espacios ni normalizar Unicode). "
    "D\u00e9jelo vac\u00edo para borrar el comentario."
)
QUOTATION_COMMENT_SAVED: Final = "Comentario de la cita guardado."
QUOTATION_COMMENT_CLEARED: Final = "Comentario de la cita borrado."
QUOTATION_COMMENT_UNCHANGED: Final = "No hab\u00eda cambios que guardar en el comentario de la cita."
QUOTATION_HAS_COMMENT: Final = "Con comentario"

MEMO_NEW: Final = "Nuevo memo"
MEMO_SAVE: Final = "Guardar"
MEMO_RELOAD: Final = "Descartar / Recargar"
MEMO_RELOAD_SHORT: Final = "Recargar"
MEMO_DELETE: Final = "Eliminar memo\u2026"
MEMO_DELETE_SHORT: Final = "Eliminar\u2026"
MEMO_DELETE_ACCEPT: Final = "Eliminar memo"
MEMO_LINK: Final = "Vincular\u2026"
MEMO_OPEN_EVIDENCE: Final = "Abrir / Ir a evidencia"
MEMO_OPEN_EVIDENCE_SHORT: Final = "Ir a evidencia"
MEMO_UNLINK: Final = "Desvincular"
MEMO_UNLINK_ACCEPT: Final = "Desvincular"
MEMO_TITLE_PLACEHOLDER: Final = "T\u00edtulo del memo"
MEMO_BODY_PLACEHOLDER: Final = "Escriba aqu\u00ed el texto anal\u00edtico del memo\u2026"
MEMO_PROJECT_BADGE: Final = "Memo de proyecto"
MEMO_LINKED_BADGE: Final = "Vinculado"
MEMOS_EMPTY_NO_PROJECT: Final = "Abra un proyecto para consultar o escribir memos."
MEMOS_EMPTY_PROJECT: Final = "No hay memos en este proyecto. Use \u00abNuevo memo\u00bb para crear uno."
MEMO_NONE_SELECTED: Final = "Seleccione un memo o use \u00abNuevo memo\u00bb."
MEMO_NEW_DRAFT: Final = "Nuevo memo (sin guardar)"
MEMO_SAVED_STATE: Final = "Guardado"
MEMO_UNSAVED_STATE: Final = "Cambios sin guardar"
MEMO_EVIDENCE_TITLE: Final = "Evidencias vinculadas"
MEMO_EVIDENCE_EMPTY: Final = "Sin evidencias vinculadas (memo de proyecto)."
MEMO_SELECT_FIRST: Final = "Seleccione primero un memo."
MEMO_SELECT_LINK_FIRST: Final = "Seleccione primero una evidencia vinculada."
MEMO_CREATED: Final = "Memo creado."
MEMO_CREATED_LINKED: Final = "Memo creado y vinculado."
MEMO_SAVED: Final = "Memo guardado."
MEMO_UNCHANGED: Final = "No hab\u00eda cambios que guardar en el memo."
MEMO_RELOADED: Final = "Memo recargado desde el proyecto."
MEMO_DISCARDED: Final = "Cambios sin guardar descartados."
MEMO_LINKED: Final = "Evidencia vinculada al memo."
MEMO_UNLINKED: Final = "V\u00ednculo eliminado. El memo y la entidad vinculada se conservan."
MEMO_MUST_SAVE_NEW_TO_LINK: Final = "Guarde el nuevo memo antes de vincular evidencias."
MEMO_UNSAVED_TITLE: Final = "Cambios sin guardar en el memo"
MEMO_UNSAVED_TEXT: Final = "El memo actual tiene cambios sin guardar. \u00bfDesea guardarlos antes de continuar?"
MEMO_UNSAVED_SAVE: Final = "Guardar"
MEMO_UNSAVED_DISCARD: Final = "Descartar"
MEMO_UNSAVED_CANCEL: Final = "Cancelar"
MEMO_LINK_DIALOG_TITLE: Final = "Vincular evidencia al memo"
MEMO_LINK_ACCEPT: Final = "Vincular"
MEMO_LINK_ALREADY: Final = "ya vinculado"
MEMO_LINK_NO_TARGETS: Final = "No hay elementos de este tipo en el proyecto."
MEMO_TARGET_DIALOG_TITLE: Final = "Memos vinculados"
MEMO_TARGET_EMPTY: Final = "Ning\u00fan memo est\u00e1 vinculado a este elemento."
MEMO_TARGET_OPEN: Final = "Abrir en Memos"
MEMO_TARGET_LINK_EXISTING: Final = "Vincular memo existente"
MEMO_TARGET_CREATE_NEW: Final = "Nuevo memo vinculado\u2026"
MEMO_TARGET_NO_EXISTING: Final = "No hay memos disponibles para vincular."
MEMO_CREATE_DIALOG_TITLE: Final = "Nuevo memo vinculado"
MEMO_REVISION_CURRENT: Final = "Revisi\u00f3n actual"
MEMO_REVISION_HISTORICAL: Final = "Revisi\u00f3n anterior"
MEMO_EVIDENCE_HISTORICAL_NOTE: Final = (
    "Cita de una revisi\u00f3n anterior: se muestra su contexto verificado sin reanclarla al documento actual."
)
MEMO_CODE_NOT_FOUND: Final = (
    "El c\u00f3digo vinculado ya no aparece en el \u00e1rbol. Se actualiz\u00f3 el libro de c\u00f3digos."
)
MEMO_STALE_CONFLICT: Final = (
    "El memo cambi\u00f3 o ya no existe en el proyecto. No se sobrescribi\u00f3 nada; "
    "use \u00abDescartar / Recargar\u00bb para ver la versi\u00f3n guardada antes de guardar de nuevo."
)
MEMO_DUPLICATE_LINK: Final = "Este memo ya est\u00e1 vinculado a ese elemento. No se duplic\u00f3 el v\u00ednculo."

MEMO_TITLE_REASONS: Final = {
    "empty": "Escriba un t\u00edtulo para el memo.",
    "whitespace_only": "El t\u00edtulo del memo no puede estar formado solo por espacios.",
    "too_long": "El t\u00edtulo del memo es demasiado largo (m\u00e1ximo 128 caracteres).",
    "nul_character": "El t\u00edtulo del memo no puede contener el car\u00e1cter nulo (U+0000).",
    "lone_surrogate": "El t\u00edtulo del memo contiene un car\u00e1cter Unicode no v\u00e1lido.",
    "not_text": "El t\u00edtulo del memo no es v\u00e1lido.",
}

MEMO_BODY_REASONS: Final = {
    "nul_character": "El texto del memo no puede contener el car\u00e1cter nulo (U+0000).",
    "lone_surrogate": "El texto del memo contiene un car\u00e1cter Unicode no v\u00e1lido.",
    "not_text": "El texto del memo no es v\u00e1lido.",
}

QUOTATION_COMMENT_REASONS: Final = {
    "nul_character": "El comentario de la cita no puede contener el car\u00e1cter nulo (U+0000).",
    "lone_surrogate": "El comentario de la cita contiene un car\u00e1cter Unicode no v\u00e1lido.",
    "not_text": "El comentario de la cita no es v\u00e1lido.",
}

TARGET_KIND_LABELS: Final = {
    "document": "Documento",
    "quotation": "Cita",
    "code": "C\u00f3digo",
}


def memo_title_reason_text(reason: str) -> str:
    """Why a memo title was refused (fixed Spanish sentence; never repeats user text)."""
    return MEMO_TITLE_REASONS.get(reason, "El t\u00edtulo del memo no es v\u00e1lido.")


def memo_body_reason_text(reason: str) -> str:
    """Why a memo body was refused (fixed Spanish sentence; never repeats user text)."""
    return MEMO_BODY_REASONS.get(reason, "El texto del memo no es v\u00e1lido.")


def quotation_comment_reason_text(reason: str) -> str:
    """Why a quotation comment was refused (fixed Spanish sentence; never repeats user text)."""
    return QUOTATION_COMMENT_REASONS.get(reason, "El comentario de la cita no es v\u00e1lido.")


def memo_counts_badge(documents: int, quotations: int, codes: int) -> str:
    """Concise badge for a memo row in the master list."""
    if documents + quotations + codes == 0:
        return MEMO_PROJECT_BADGE
    parts = [
        f"{count} {abbr}" for count, abbr in ((documents, "doc."), (quotations, "cit."), (codes, "c\u00f3d.")) if count
    ]
    return f"{MEMO_LINKED_BADGE} \u00b7 {', '.join(parts)}"


def memo_counts_tooltip(documents: int, quotations: int, codes: int) -> str:
    """Full Spanish link breakdown for tooltip and accessible description."""
    if documents + quotations + codes == 0:
        return MEMO_PROJECT_BADGE
    parts = [
        _count(count, singular, plural)
        for count, singular, plural in (
            (documents, "documento", "documentos"),
            (quotations, "cita", "citas"),
            (codes, "c\u00f3digo", "c\u00f3digos"),
        )
        if count
    ]
    return f"Vinculado a {', '.join(parts)}"


def memo_metadata_text(created_at: str, modified_at: str) -> str:
    return f"Creado: {created_at} \u00b7 Modificado: {modified_at}"


def memo_delete_confirmation(title: str, total_links: int) -> str:
    """Explicit confirmation before deleting a memo (reassures all linked entities remain untouched)."""
    return (
        f"\u00bfEliminar el memo \u00ab{title}\u00bb?\n\n"
        f"Se eliminar\u00e1n el memo y {_count(total_links, 'v\u00ednculo', 'v\u00ednculos')}. "
        "Los documentos, las citas y los c\u00f3digos vinculados NO se eliminan ni se modifican.\n"
        "Antes se crear\u00e1 (o reutilizar\u00e1) una copia de seguridad verificada. No hay deshacer."
    )


def memo_deleted_text(removed_links: int) -> str:
    return (
        f"Memo eliminado ({_count(removed_links, 'v\u00ednculo', 'v\u00ednculos')}). "
        "Los documentos, citas y c\u00f3digos vinculados se conservan intactos."
    )


def memo_unlink_confirmation(target_kind: str, target_label: str) -> str:
    kind_label = TARGET_KIND_LABELS.get(target_kind, target_kind)
    return (
        f"\u00bfDesvincular {kind_label.lower()} \u00ab{target_label}\u00bb de este memo?\n\n"
        "Solo se quita el v\u00ednculo: tanto el memo como la entidad vinculada se conservan intactos.\n"
        "Antes se crear\u00e1 (o reutilizar\u00e1) una copia de seguridad verificada."
    )


def memo_error_text(
    error: ContextErrorLike,
    reason: str | None,
    *,
    entity: str | None = None,
    field: str | None = None,
) -> str:
    """Content-free Spanish explanation for a refused or failed memo command/query."""
    if error.category == "internal":
        return f"Error interno inesperado en la operaci\u00f3n de memos. ({error.code})"
    if error.integrity:
        if error.code == "INVALID_STORED_RECORD" and reason == "code_hierarchy":
            return f"{RETRIEVAL_HIERARCHY_DAMAGED} ({error.code})"
        return f"{CONTEXT_INTEGRITY} ({error.code})"
    if error.code == "DUPLICATE_ENTITY" and entity == "memo_link":
        return f"{MEMO_DUPLICATE_LINK} ({error.code})"
    if error.code == "INVALID_TEXT_VALUE" and reason is not None:
        if field == "title" and reason in MEMO_TITLE_REASONS:
            return f"{memo_title_reason_text(reason)} ({error.code})"
        if field == "body" and reason in MEMO_BODY_REASONS:
            return f"{memo_body_reason_text(reason)} ({error.code})"
        if reason in MEMO_TITLE_REASONS:
            return f"{memo_title_reason_text(reason)} ({error.code})"
    if error.code == "REFERENCE_NOT_FOUND":
        if reason == "changed" and entity == "memo":
            return f"{MEMO_STALE_CONFLICT} ({error.code})"
        if entity == "memo":
            return f"El memo ya no existe en el proyecto. Se actualiz\u00f3 la lista. ({error.code})"
        if entity == "memo_link":
            return f"Ese v\u00ednculo ya no existe en el proyecto. Se actualiz\u00f3 el memo. ({error.code})"
        if entity in TARGET_KIND_LABELS:
            kind_name = TARGET_KIND_LABELS[entity].lower()
            return f"El elemento vinculado ({kind_name}) ya no existe en el proyecto. ({error.code})"
    if reason == "pre_change_backup":
        return (
            "No se pudo crear ni reutilizar la copia de seguridad verificada antes del cambio; "
            f"no se guard\u00f3 ning\u00fan cambio en el memo. ({error.code})"
        )
    detail = CODES.get(error.code, "No se pudo completar la operaci\u00f3n de memos.")
    return f"{detail} ({error.code})"


def quotation_comment_error_text(
    error: ErrorInfoLike,
    reason: str | None,
    *,
    entity: str | None = None,
    field: str | None = None,
) -> str:
    """Content-free Spanish explanation for a refused or failed quotation comment update."""
    if error.category == "internal":
        return f"Error interno inesperado; el comentario de la cita no se guard\u00f3. ({error.code})"
    if error.code == "INVALID_TEXT_VALUE" and reason in QUOTATION_COMMENT_REASONS:
        return f"{quotation_comment_reason_text(reason)} ({error.code})"
    if error.code == "REFERENCE_NOT_FOUND" and reason == "changed":
        return (
            "La cita cambi\u00f3 o ya no existe en el proyecto. No se modific\u00f3 el comentario; "
            f"las citas se actualizaron. ({error.code})"
        )
    if error.code == "REFERENCE_NOT_FOUND":
        return f"La cita ya no existe en el proyecto. No se modific\u00f3 nada. ({error.code})"
    if reason == "pre_change_backup":
        return (
            "No se pudo crear ni reutilizar la copia de seguridad verificada antes del cambio; "
            f"el comentario de la cita no se modific\u00f3. ({error.code})"
        )
    detail = CODES.get(error.code, "No se pudo guardar el comentario de la cita.")
    return f"{detail} ({error.code})"


# --- full-corpus search and KWIC (Stage A10.3) ----------------------------------------------------------------------

SEARCH_TAB_TITLE: Final = "B\u00fasqueda"
SEARCH_MENU_ITEM: Final = "Buscar en documentos\u2026"
SEARCH_TIP: Final = "Abrir la pesta\u00f1a de b\u00fasqueda (Ctrl+Shift+F)"
SEARCH_QUERY_PLACEHOLDER: Final = "Escriba el texto que desea buscar\u2026"
SEARCH_QUERY_ACCESSIBLE: Final = "Texto a buscar"
SEARCH_SUBMIT: Final = "Buscar"
SEARCH_CLEAR: Final = "Limpiar"
SEARCH_SCOPE: Final = "Alcance"
SEARCH_SCOPE_CHOOSE: Final = "Alcance\u2026"
SEARCH_SCOPE_CLEAR: Final = "Quitar alcance"
SEARCH_SCOPE_HINT: Final = (
    "Limitar la b\u00fasqueda por documento, grupo o atributo. El alcance solo vale para esta sesi\u00f3n."
)
SEARCH_IGNORE_DIACRITICS: Final = "Ignorar tildes"
SEARCH_CASE_SENSITIVE: Final = "Distinguir may\u00fasculas"
SEARCH_WHOLE_WORD: Final = "Palabra completa"
SEARCH_GO_TO_TEXT: Final = "Ir al texto"
SEARCH_LOAD_MORE: Final = "Cargar m\u00e1s\u2026"
SEARCH_RESULTS_ACCESSIBLE: Final = "Resultados de b\u00fasqueda"
SEARCH_COLUMNS: Final = (
    "Documento",
    "Contexto izquierdo",
    "Coincidencia",
    "Contexto derecho",
    "Posici\u00f3n",
)
SEARCH_HIT_STALE: Final = "Esta coincidencia ya no coincide con el documento mostrado. Vuelva a buscar."
SEARCH_EMPTY_NO_PROJECT: Final = "Abra un proyecto para buscar en los documentos."
SEARCH_EMPTY_PROMPT: Final = "Escriba un t\u00e9rmino y pulse Buscar."
SEARCH_NO_HITS: Final = "No se encontraron coincidencias."
SEARCH_LOADING: Final = "Buscando en documentos\u2026"
SEARCH_SCOPE_ACTIVE_PREFIX: Final = "Alcance activo"
SEARCH_SCOPE_RECONCILED_UPDATED: Final = "Se quitaron criterios inexistentes del alcance de b\u00fasqueda."
SEARCH_SCOPE_RECONCILED_EMPTIED: Final = (
    "El alcance de b\u00fasqueda ten\u00eda criterios que ya no existen y se restableci\u00f3 a todos los documentos."
)

#: Content-free Spanish validation reasons for search queries (never repeat the user's query text).
SEARCH_QUERY_REASONS: Final = {
    "empty": "Escriba un t\u00e9rmino para buscar.",
    "blank": "La b\u00fasqueda no puede estar formada solo por espacios.",
    "too_long": "El t\u00e9rmino de b\u00fasqueda es demasiado largo (m\u00e1ximo 500 caracteres).",
    "nul_character": "El t\u00e9rmino de b\u00fasqueda no puede contener el car\u00e1cter nulo (U+0000).",
    "lone_surrogate": "El t\u00e9rmino de b\u00fasqueda contiene un car\u00e1cter Unicode no v\u00e1lido.",
    "not_text": "El t\u00e9rmino de b\u00fasqueda no es v\u00e1lido.",
    "folds_empty": (
        "El t\u00e9rmino solo contiene marcas diacr\u00edticas que se ignoran con esta opci\u00f3n. "
        "Desmarque \u00abIgnorar tildes\u00bb o escriba letras."
    ),
}


def search_query_reason_text(reason: str) -> str:
    """Content-free Spanish explanation for an invalid search query (never repeats user input)."""
    return SEARCH_QUERY_REASONS.get(reason, "El t\u00e9rmino de b\u00fasqueda no es v\u00e1lido.")


def search_scope_summary_text(documents: int, groups: int, attributes: int) -> str:
    """Content-free count summary of the active search scope (empty when unrestricted)."""
    if not (documents or groups or attributes):
        return ""
    return f"{SEARCH_SCOPE_ACTIVE_PREFIX}: {retrieval_filter_description(documents, groups, attributes)}"


def search_summary_text(
    shown_hits: int,
    total_hits: int,
    documents_with_hits: int,
    documents_searched: int,
    documents_total: int,
    *,
    truncated: bool,
    scoped: bool,
) -> str:
    """Content-free summary of search results (counts only; never includes query text or corpus content)."""
    if total_hits == 0:
        if scoped:
            return f"0 coincidencias \u00b7 Alcance: {documents_searched} de {documents_total} docs."
        return f"0 coincidencias ({_count(documents_searched, 'documento', 'documentos')})"
    if truncated or shown_hits < total_hits:
        hits_part = f"Mostrando {shown_hits} de {_count(total_hits, 'coincidencia', 'coincidencias')}"
    else:
        hits_part = _count(total_hits, "coincidencia", "coincidencias")
    docs_part = f"en {_count(documents_with_hits, 'documento', 'documentos')}"
    if scoped:
        return f"{hits_part} {docs_part} \u00b7 Alcance: {documents_searched} de {documents_total} docs."
    return f"{hits_part} {docs_part} (de {documents_searched})"


def search_error_text(
    error: ContextErrorLike,
    reason: str | None,
    *,
    entity: str | None = None,
    field: str | None = None,
) -> str:
    """Content-free Spanish explanation for a refused or failed search query."""
    if error.category == "internal":
        return f"Error interno inesperado al buscar en los documentos. ({error.code})"
    if error.integrity:
        return f"{CONTEXT_INTEGRITY} ({error.code})"
    if field == "query" and reason is not None and reason in SEARCH_QUERY_REASONS:
        return f"{search_query_reason_text(reason)} ({error.code})"
    if error.code == "REFERENCE_NOT_FOUND":
        return (
            "El alcance de b\u00fasqueda usa un documento, grupo o atributo que ya no existe. "
            f"Revise o quite el alcance. ({error.code})"
        )
    detail = CODES.get(error.code, "No se pudo completar la b\u00fasqueda.")
    return f"{detail} ({error.code})"


# --- comparative retrieval (Stage A11.3) ----------------------------------------------------------------------------

COMPARISON_TAB_TITLE: Final = "Comparaci\u00f3n"
COMPARISON_BUTTON: Final = "Comparar"
COMPARISON_MENU_SHOW: Final = "Ir a Comparaci\u00f3n"
COMPARISON_MENU_CONFIGURE: Final = "Configurar comparaci\u00f3n\u2026"
COMPARISON_CODE_ACTION: Final = "Comparar c\u00f3digo\u2026"
COMPARISON_TIP: Final = "Abrir la pesta\u00f1a Comparaci\u00f3n (Ctrl+Shift+R)"
COMPARISON_CONFIGURE: Final = "Configurar\u2026"
COMPARISON_CLEAR: Final = "Limpiar"
COMPARISON_LAYOUT_SIDE_BY_SIDE: Final = "Lado a lado"
COMPARISON_LAYOUT_STACKED: Final = "Uno tras otro"
COMPARISON_LAYOUT_TIP_TO_STACKED: Final = (
    "Vista actual: Lado a lado. Pulse para cambiar a Uno tras otro sin volver a consultar."
)
COMPARISON_LAYOUT_TIP_TO_SIDE_BY_SIDE: Final = (
    "Vista actual: Uno tras otro. Pulse para cambiar a Lado a lado sin volver a consultar."
)

COMPARISON_EMPTY_NO_PROJECT: Final = "Abra un proyecto para comparar citas codificadas."
COMPARISON_EMPTY_UNCONFIGURED: Final = (
    "Use \u00abConfigurar\u2026\u00bb o \u00abComparar c\u00f3digo\u2026\u00bb "
    "para elegir un c\u00f3digo y entre 2 y 20 segmentos."
)
COMPARISON_LOADING: Final = "Comparando citas\u2026"
COMPARISON_NO_RESULTS: Final = "Ning\u00fan segmento tiene citas coincidentes."
COMPARISON_SLICE_EMPTY: Final = "Sin citas en este segmento."
COMPARISON_NO_CODES_TO_COMPARE: Final = "El proyecto no tiene c\u00f3digos para comparar."
COMPARISON_CLEARED_INVALID: Final = (
    "La comparaci\u00f3n activa dej\u00f3 de ser v\u00e1lida tras el cambio y se limpi\u00f3 "
    "(no se muestran citas sin comparar)."
)
COMPARISON_RECONCILED_UPDATED: Final = (
    "Se quitaron grupos inexistentes de la comparaci\u00f3n activa y se actualizaron los resultados."
)
COMPARISON_RECONCILED_CLEARED: Final = (
    "La comparaci\u00f3n activa qued\u00f3 con menos de 2 segmentos v\u00e1lidos y se limpi\u00f3 "
    "(no se muestran citas sin comparar)."
)
COMPARISON_MISMATCH: Final = (
    "La respuesta de comparaci\u00f3n no corresponde a la solicitud; no se muestran resultados."
)

COMPARISON_DIALOG_TITLE: Final = "Configurar comparaci\u00f3n"
COMPARISON_DIALOG_EXPLANATION: Final = (
    "Compare las citas de un c\u00f3digo entre 2 y 20 segmentos ordenados (grupos de documentos o valores de un "
    "atributo). Los grupos no incluyen una categor\u00eda sint\u00e9tica \u00abSin grupo\u00bb; en atributos puede "
    "incluir \u00abSin valor\u00bb."
)
COMPARISON_DIALOG_CODE_LABEL: Final = "C\u00f3digo:"
COMPARISON_DIALOG_AXIS_LABEL: Final = "Comparar por:"
COMPARISON_AXIS_GROUPS: Final = "Grupos de documentos"
COMPARISON_AXIS_ATTRIBUTE: Final = "Atributo"
COMPARISON_DIALOG_ATTRIBUTE_LABEL: Final = "Atributo:"
COMPARISON_DIALOG_SLICES_LABEL: Final = "Segmentos (entre 2 y 20):"
COMPARISON_DIALOG_MOVE_UP: Final = "Subir"
COMPARISON_DIALOG_MOVE_DOWN: Final = "Bajar"
COMPARISON_DIALOG_NO_GROUPS: Final = "No hay grupos de documentos en el proyecto."
COMPARISON_DIALOG_NO_ATTRIBUTES: Final = "No hay atributos definidos en el proyecto."
COMPARISON_DIALOG_NO_CODES: Final = "No hay c\u00f3digos disponibles."
COMPARISON_DIALOG_ACCEPT: Final = "Comparar"
COMPARISON_DIALOG_CANCEL: Final = "Cancelar"
COMPARISON_DIALOG_NO_CODE_SELECTED: Final = "Seleccione un c\u00f3digo."
COMPARISON_DIALOG_NO_ATTRIBUTE_SELECTED: Final = "Seleccione un atributo."
COMPARISON_DIALOG_TOO_FEW_SLICES: Final = "Seleccione al menos 2 segmentos."
COMPARISON_DIALOG_TOO_MANY_SLICES: Final = "Seleccione como m\u00e1ximo 20 segmentos."


def comparison_axis_label(axis: str, attribute_name: str | None) -> str:
    """Short axis description for the comparative retrieval header."""
    if axis == "attribute":
        return f"Atributo: {attribute_name}" if attribute_name else COMPARISON_AXIS_ATTRIBUTE
    return COMPARISON_AXIS_GROUPS


def comparison_summary_text(
    code_name: str,
    *,
    include_subcodes: bool,
    axis: str,
    attribute_name: str | None,
    slice_count: int,
    union_distinct_quotations: int,
    sum_slice_quotations: int,
    unfiltered_total_quotations: int,
    documents_total: int,
) -> str:
    """Concise summary line for an active comparative retrieval (no document content or quotation excerpts)."""
    sub_note = " (+ subc\u00f3digos)" if include_subcodes else ""
    axis_desc = comparison_axis_label(axis, attribute_name)
    if sum_slice_quotations != union_distinct_quotations:
        quotes_part = (
            f"Citas: {union_distinct_quotations} distintas ({sum_slice_quotations} en segmentos) "
            f"de {unfiltered_total_quotations}"
        )
    else:
        quotes_part = f"Citas: {union_distinct_quotations} de {unfiltered_total_quotations}"
    return (
        f"{code_name}{sub_note} \u00b7 {axis_desc} ({_count(slice_count, 'segmento', 'segmentos')}) "
        f"\u00b7 {quotes_part} \u00b7 {_count(documents_total, 'documento', 'documentos')}"
    )


def comparison_slice_header_text(label: str, *, is_missing: bool) -> str:
    """Display heading for one comparative slice."""
    return NO_VALUE_CHECK if is_missing else label


def comparison_slice_meta_text(documents_in_slice: int, documents_with_results: int, total_quotations: int) -> str:
    """Compact count summary for one slice card."""
    return f"{_count(total_quotations, 'cita', 'citas')} \u00b7 {documents_with_results}/{documents_in_slice} docs."


def comparison_slice_meta_tooltip(documents_in_slice: int, documents_with_results: int, total_quotations: int) -> str:
    """Full accessible count summary for one slice card."""
    return (
        f"{_count(total_quotations, 'cita', 'citas')} en {documents_with_results} "
        f"de {_count(documents_in_slice, 'documento', 'documentos')} del segmento"
    )


def comparison_overlap_notice(overlapping_documents: int, overlapping_quotations: int) -> str:
    """Explicit transparency notice when documents belong to multiple selected groups (never silently deduplicated)."""
    if overlapping_documents <= 0:
        return ""
    return (
        f"Solapamiento entre grupos: {_count(overlapping_documents, 'documento', 'documentos')} "
        f"en varios segmentos ({_count(overlapping_quotations, 'cita compartida', 'citas compartidas')} "
        "sin deduplicar)."
    )


def comparison_error_text(
    error: ContextErrorLike,
    reason: str | None,
    *,
    entity: str | None = None,
    field: str | None = None,
) -> str:
    """Content-free Spanish explanation for a refused or failed comparative retrieval."""
    if error.category == "internal":
        return f"Error interno inesperado al comparar las citas. ({error.code})"
    if error.integrity:
        if error.code == "INVALID_STORED_RECORD" and reason == "code_hierarchy":
            return f"{RETRIEVAL_HIERARCHY_DAMAGED} ({error.code})"
        return f"{CONTEXT_INTEGRITY} ({error.code})"
    if error.code == "REFERENCE_NOT_FOUND":
        if entity == "code":
            return f"El c\u00f3digo seleccionado para comparar ya no existe en el proyecto. ({error.code})"
        if entity == "document_group":
            return f"Uno de los grupos seleccionados ya no existe en el proyecto. ({error.code})"
        if entity == "attribute":
            return f"El atributo seleccionado ya no existe en el proyecto. ({error.code})"
        return f"Uno de los elementos de la comparaci\u00f3n ya no existe en el proyecto. ({error.code})"
    if field == "comparative_query" or reason in ("too_few_slices", "too_many_slices", "duplicate_slice"):
        if reason == "too_few_slices":
            return f"{COMPARISON_DIALOG_TOO_FEW_SLICES} ({error.code})"
        if reason == "too_many_slices":
            return f"{COMPARISON_DIALOG_TOO_MANY_SLICES} ({error.code})"
        if reason == "duplicate_slice":
            return f"La comparaci\u00f3n contiene segmentos repetidos. ({error.code})"
        return f"La configuraci\u00f3n de la comparaci\u00f3n no es v\u00e1lida. ({error.code})"
    if field == "comparison_value" and reason is not None and reason in ATTRIBUTE_VALUE_REASONS:
        return f"{attribute_value_text('', reason)} ({error.code})"
    detail = CODES.get(error.code, "No se pudo completar la comparaci\u00f3n.")
    return f"{detail} ({error.code})"


# --- exports & REFI-QDA UI integration (Stage A12.3) ----------------------------------------------------------------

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
    if error.integrity:
        if error.code == "INVALID_STORED_RECORD" and reason == "code_hierarchy":
            return f"{RETRIEVAL_HIERARCHY_DAMAGED} ({error.code})"
        return f"{CONTEXT_INTEGRITY} ({error.code})"
    if error.code == "INVALID_FILE_NAME" and reason == "export_suffix":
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
        f"(de {summary.documents_searched} buscados)."
    )
    text += " Se aplic\u00f3 el alcance de b\u00fasqueda activo." if summary.filtered else " Sin filtro de alcance."
    if summary.truncated:
        text += (
            f" Atenci\u00f3n: se alcanz\u00f3 el l\u00edmite de exportaci\u00f3n; se exportaron "
            f"{summary.exported_hits} de {summary.total_hits} coincidencias totales."
        )
    text += _export_formula_protection_note(
        summary.export_format.value, summary.protected_cells, include_exact_alt=True
    )
    text += _export_xlsx_truncation_note(summary.truncated_cells)
    return f"{text} {EXPORT_PRIVACY}"


def search_export_error_text(error: ContextErrorLike, reason: str | None) -> str:
    """Content-free Spanish explanation for a refused or failed KWIC search export."""
    if error.category != "internal" and error.code == "CONSTRAINT_VIOLATION" and reason == "search_changed":
        return SEARCH_EXPORT_CHANGED
    if error.integrity:
        return f"{CONTEXT_INTEGRITY} ({error.code})"
    if error.category != "internal" and error.code == "INVALID_FILE_NAME" and reason == "export_suffix":
        return (
            "Ese destino no se puede usar: el nombre debe terminar en .xlsx, .csv o .md seg\u00fan el formato. "
            "No se export\u00f3 nada. (INVALID_FILE_NAME)"
        )
    return export_error_text(error)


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
    text += _export_formula_protection_note(
        summary.export_format.value, summary.protected_cells, include_exact_alt=True
    )
    text += _export_xlsx_truncation_note(summary.truncated_cells)
    return f"{text} {EXPORT_PRIVACY}"


def comparative_export_error_text(error: ContextErrorLike, reason: str | None) -> str:
    """Content-free Spanish explanation for a refused or failed comparative retrieval export."""
    if error.category != "internal" and error.code == "CONSTRAINT_VIOLATION" and reason == "comparison_changed":
        return COMPARISON_EXPORT_CHANGED
    if error.integrity:
        if error.code == "INVALID_STORED_RECORD" and reason == "code_hierarchy":
            return f"{RETRIEVAL_HIERARCHY_DAMAGED} ({error.code})"
        return f"{CONTEXT_INTEGRITY} ({error.code})"
    if error.category != "internal" and error.code == "INVALID_FILE_NAME" and reason == "export_suffix":
        return (
            "Ese destino no se puede usar: el nombre debe terminar en .xlsx, .csv o .md seg\u00fan el formato. "
            "No se export\u00f3 nada. (INVALID_FILE_NAME)"
        )
    return export_error_text(error)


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
    entity: str | None = None,
    field: str | None = None,
    codepoint: int | None = None,
) -> str:
    """Content-free Spanish explanation for a refused or failed REFI-QDA .qdpx export (incl. D10)."""
    if error.category == "internal":
        return export_error_text(error)
    if error.integrity:
        if error.code == "INVALID_STORED_RECORD" and reason == "code_hierarchy":
            return f"{RETRIEVAL_HIERARCHY_DAMAGED} ({error.code})"
        return f"{CONTEXT_INTEGRITY} ({error.code})"
    if error.code == "INVALID_TEXT_VALUE" and reason == "xml_disallowed_char":
        entity_label = REFI_XML_ENTITIES.get(entity or "", entity or "registro")
        field_label = REFI_XML_FIELDS.get(field or "", field or "campo")
        cp_text = f"U+{codepoint:04X}" if codepoint is not None else "no admitido"
        return (
            f"No se pudo crear el paquete REFI-QDA (.qdpx): el campo \u00ab{field_label}\u00bb de un registro de "
            f"\u00ab{entity_label}\u00bb contiene un car\u00e1cter no permitido en XML 1.0 ({cp_text}). "
            f"No se cre\u00f3 el archivo de destino. ({error.code})"
        )
    if error.code == "INVALID_FILE_NAME" and reason == "export_suffix":
        return (
            "Ese destino no se puede usar: el nombre debe terminar en .qdpx. No se export\u00f3 nada. "
            "(INVALID_FILE_NAME)"
        )
    return export_error_text(error)


# --- safe deletion commands and code picker (Tier A A5/A6) ------------------------------------------------------------

DELETE_DOCUMENT: Final = "Eliminar documento\u2026"
DELETE_DOCUMENT_ACCEPT: Final = "Eliminar documento"
DELETE_QUOTATION: Final = "Eliminar cita\u2026"
DELETE_QUOTATION_ACCEPT: Final = "Eliminar cita"
DELETE_CODE: Final = "Eliminar c\u00f3digo\u2026"
DELETE_CODE_ACCEPT: Final = "Eliminar c\u00f3digo"
DELETION_CANCELLED: Final = "Cancelado: no se elimin\u00f3 nada."

CREATE_QUOTATION_SHORTCUT_TIP: Final = "Crear una cita a partir de la selecci\u00f3n del documento (Ctrl+Q)"
CODE_PICKER_SHORTCUT_TIP: Final = "Elegir un c\u00f3digo para la selecci\u00f3n del documento (Ctrl+K)"

CODE_PICKER_TITLE: Final = "Elegir c\u00f3digo"
CODE_PICKER_HEADING: Final = "C\u00f3digo para la cita seleccionada"
CODE_PICKER_HELP: Final = (
    "Escriba para filtrar. Enter aplica el c\u00f3digo seleccionado; si el texto no coincide con ninguno, "
    "se ofrece crear un c\u00f3digo nuevo con ese nombre y aplicarlo."
)
CODE_PICKER_SEARCH_ACCESSIBLE: Final = "Buscar o escribir un c\u00f3digo"
CODE_PICKER_LIST_ACCESSIBLE: Final = "C\u00f3digos disponibles"
CODE_PICKER_APPLY: Final = "Aplicar"
CODE_PICKER_CANCEL: Final = "Cancelar"
CODE_PICKER_EMPTY: Final = "No hay c\u00f3digos codificables. Escriba un nombre para crear uno nuevo."
CODE_PICKER_WHITESPACE_NAME: Final = (
    "El nombre del c\u00f3digo nuevo no puede estar vac\u00edo ni formado solo por espacios."
)
CODE_PICKER_RECENT_SUFFIX: Final = " (reciente)"


# --- quotation highlights and floating codes popover (Issue #7) -----------------------------------------------------

QUOTATION_POPOVER_ACCESSIBLE: Final = "C\u00f3digos de la cita"
QUOTATION_POPOVER_MORE_ACCESSIBLE: Final = "M\u00e1s acciones de la cita"
QUOTATION_POPOVER_ADD_CODE: Final = "A\u00f1adir c\u00f3digo..."
QUOTATION_POPOVER_EMPTY_CODES: Final = "Sin c\u00f3digos asignados"


def quotation_popover_label(start: int, end: int) -> str:
    return f"Cita [{start}\u2013{end}]"


def quotation_popover_code_row(index: int, name: str) -> str:
    return f"{index}. {name}"


def code_picker_new_label(name: str) -> str:
    return f"Crear y aplicar c\u00f3digo nuevo: {name}"


def code_picker_no_selection() -> str:
    return "Seleccione un c\u00f3digo de la lista o escriba un nombre nuevo."


def document_delete_confirmation(
    name: str,
    *,
    quotations: int,
    codings: int,
    memo_links: int,
    group_memberships: int,
    attribute_values: int,
    revisions: int,
) -> str:
    """Explicit confirmation before deleting a document, with every cascade/unlink count (DATA_MODEL section 4)."""
    return (
        f"\u00bfEliminar el documento \u00ab{name}\u00bb?\n\n"
        f"Se eliminar\u00e1n el documento, {_count(quotations, 'cita', 'citas')}, "
        f"{_count(codings, 'codificaci\u00f3n', 'codificaciones')}, "
        f"{_count(revisions, 'revisi\u00f3n', 'revisiones')} (incluidos los bytes originales), "
        f"{_count(attribute_values, 'valor de atributo', 'valores de atributo')} y "
        f"{_count(group_memberships, 'pertenencia a grupo', 'pertenencias a grupos')}. "
        f"Tambi\u00e9n se quitar\u00e1n {_count(memo_links, 'v\u00ednculo de memo', 'v\u00ednculos de memo')} "
        "de este documento y de sus citas. Los memos, los c\u00f3digos, los grupos y los atributos NO se eliminan.\n"
        "Antes se crear\u00e1 (o reutilizar\u00e1) una copia de seguridad verificada. No hay deshacer."
    )


def document_deleted_text(
    quotations: int,
    codings: int,
    memo_links: int,
    group_memberships: int,
    attribute_values: int,
    revisions: int,
) -> str:
    return (
        f"Documento eliminado ({_count(quotations, 'cita', 'citas')}, "
        f"{_count(codings, 'codificaci\u00f3n', 'codificaciones')}, "
        f"{_count(revisions, 'revisi\u00f3n', 'revisiones')}, "
        f"{_count(memo_links, 'v\u00ednculo de memo', 'v\u00ednculos de memo')}, "
        f"{_count(attribute_values, 'valor de atributo', 'valores de atributo')} y "
        f"{_count(group_memberships, 'pertenencia', 'pertenencias')}). "
        "Los memos, c\u00f3digos, grupos y atributos se conservan. "
        "Se conserva la copia de seguridad verificada anterior."
    )


def quotation_delete_confirmation(label: str, *, codings: int, memo_links: int) -> str:
    """Explicit confirmation before deleting a quotation: codings go, memo links unlink, document is preserved."""
    return (
        f"\u00bfEliminar la cita {label}?\n\n"
        f"Se eliminar\u00e1 la cita y {_count(codings, 'codificaci\u00f3n', 'codificaciones')}. "
        f"Tambi\u00e9n se quitar\u00e1n {_count(memo_links, 'v\u00ednculo de memo', 'v\u00ednculos de memo')}; "
        "los memos se conservan. El documento y sus bytes originales NO se eliminan; los c\u00f3digos se conservan.\n"
        "Antes se crear\u00e1 (o reutilizar\u00e1) una copia de seguridad verificada. No hay deshacer."
    )


def quotation_deleted_text(codings: int, memo_links: int) -> str:
    return (
        f"Cita eliminada ({_count(codings, 'codificaci\u00f3n', 'codificaciones')}, "
        f"{_count(memo_links, 'v\u00ednculo de memo', 'v\u00ednculos de memo')}). "
        "El documento, los memos y los c\u00f3digos se conservan. "
        "Se conserva la copia de seguridad verificada anterior."
    )


def code_delete_confirmation(name: str, *, codings: int, child_codes: int, memo_links: int) -> str:
    """Explicit confirmation before deleting a code: codings go, children move up, memo links unlink."""
    return (
        f"\u00bfEliminar el c\u00f3digo \u00ab{name}\u00bb?\n\n"
        f"Se eliminar\u00e1 el c\u00f3digo y {_count(codings, 'codificaci\u00f3n', 'codificaciones')}. "
        f"Se mover\u00e1n al mismo nivel que el c\u00f3digo eliminado "
        f"{_count(child_codes, 'subc\u00f3digo directo', 'subc\u00f3digos directos')}; conservan sus propios "
        "subc\u00f3digos y codificaciones. "
        f"Tambi\u00e9n se quitar\u00e1n {_count(memo_links, 'v\u00ednculo de memo', 'v\u00ednculos de memo')}; "
        "los memos se conservan. Las citas, los memos y los dem\u00e1s c\u00f3digos NO se eliminan.\n"
        "Antes se crear\u00e1 (o reutilizar\u00e1) una copia de seguridad verificada. No hay deshacer."
    )


def code_deleted_text(codings: int, child_codes: int, memo_links: int) -> str:
    return (
        f"C\u00f3digo eliminado ({_count(codings, 'codificaci\u00f3n', 'codificaciones')}, "
        f"{_count(child_codes, 'subc\u00f3digo reubicado', 'subc\u00f3digos reubicados')}, "
        f"{_count(memo_links, 'v\u00ednculo de memo', 'v\u00ednculos de memo')}). "
        "Las citas, los memos y los dem\u00e1s c\u00f3digos se conservan. "
        "Se conserva la copia de seguridad verificada anterior."
    )


def deletion_error_text(error: ErrorInfoLike, reason: str | None) -> str:
    """Content-free Spanish explanation for a refused or failed structural deletion command."""
    if error.category == "internal":
        return f"Error interno inesperado; no se elimin\u00f3 nada. ({error.code})"
    if error.code == "REFERENCE_NOT_FOUND" and reason in ("changed", None):
        return (
            "El elemento cambi\u00f3 o ya no existe. No se elimin\u00f3 nada; las listas se actualizaron. "
            f"({error.code})"
        )
    if error.code == "DUPLICATE_NAME":
        return (
            "No se puede eliminar el c\u00f3digo: un subc\u00f3digo directo tiene el mismo nombre que otro c\u00f3digo "
            f"en el nivel de destino. No se elimin\u00f3 nada. ({error.code})"
        )
    if reason == "pre_change_backup":
        return (
            "No se pudo crear ni reutilizar una copia de seguridad verificada antes del cambio; no se elimin\u00f3 "
            f"nada. ({error.code})"
        )
    detail = CODES.get(error.code, "No se pudo completar la operaci\u00f3n.")
    return f"No se elimin\u00f3 nada. {detail} ({error.code})"


# --- keyboard accessibility, native menu bar and toolbar/tab labels (Stage A13.1) -------------------------------------

MENU_BAR_ACCESSIBLE: Final = "Barra de men\u00fas"
MENU_FILE: Final = "&Archivo"
MENU_QUOTATIONS: Final = "&Citas"
MENU_CODES: Final = "C\u00f3&digos"
MENU_ORGANIZE: Final = "&Organizar"
MENU_ANALYSIS: Final = "A&n\u00e1lisis"
MENU_EXPORT: Final = "&Exportar"

TAB_SCROLL_LEFT_ACCESSIBLE: Final = "Desplazar pesta\u00f1as a la izquierda"
TAB_SCROLL_RIGHT_ACCESSIBLE: Final = "Desplazar pesta\u00f1as a la derecha"


def toolbar_overflow_accessible(toolbar_title: str) -> str:
    """Spanish accessible name for a ``QToolBar`` overflow button (``qt_toolbar_ext_button``)."""
    return f"M\u00e1s acciones de la barra {toolbar_title}"


# --- screen reader accessibility & live announcements (Stage A13.2) -------------------------------------------------

AUTHOR_ACCESSIBLE: Final = "Autor\u00eda activa"
DOCUMENTS_ACCESSIBLE: Final = "Documentos"
DOCUMENT_TEXT_ACCESSIBLE: Final = "Texto del documento (solo lectura)"
DOCUMENT_TEXT_ACCESSIBLE_DESCRIPTION: Final = "Visor de solo lectura del documento activo"
DOCUMENT_QUOTATIONS_ACCESSIBLE: Final = "Citas del documento"
CODES_TREE_ACCESSIBLE: Final = "\u00c1rbol de c\u00f3digos"
CODED_COUNTS_ACCESSIBLE: Final = "Conteo de citas codificadas"
BANNER_ACCESSIBLE: Final = "Aviso de estado"
BANNER_SEVERITY_ERROR: Final = "Error"
BANNER_SEVERITY_WARNING: Final = "Advertencia"
BANNER_SEVERITY_INFO: Final = "Informaci\u00f3n"

CODE_EDIT_NAME_ACCESSIBLE: Final = "Nombre del c\u00f3digo"
CODE_EDIT_DESCRIPTION_ACCESSIBLE: Final = "Descripci\u00f3n del c\u00f3digo"
CODE_EDIT_COLOR_ACCESSIBLE: Final = "Color actual del c\u00f3digo"
CODE_EDIT_CHOOSE_COLOR_ACCESSIBLE: Final = "Elegir color del c\u00f3digo"
CODE_EDIT_CLEAR_COLOR_ACCESSIBLE: Final = "Quitar color del c\u00f3digo"

MEMO_BODY_ACCESSIBLE: Final = "Texto del memo"
MEMO_LINK_KIND_ACCESSIBLE: Final = "Tipo de evidencia"
MEMO_LINK_TARGETS_ACCESSIBLE: Final = "Elementos disponibles para vincular"
MEMO_TARGET_LINKED_ACCESSIBLE: Final = "Memos vinculados"
MEMO_TARGET_EXISTING_ACCESSIBLE: Final = "Memo existente para vincular"

ATTRIBUTE_FORM_NAME_ACCESSIBLE: Final = "Nombre del atributo"
ATTRIBUTE_FORM_TYPE_ACCESSIBLE: Final = "Tipo de atributo"
ATTRIBUTE_FORM_DESCRIPTION_ACCESSIBLE: Final = "Descripci\u00f3n del atributo"

GROUP_FORM_NAME_ACCESSIBLE: Final = "Nombre del grupo"
GROUP_FORM_DESCRIPTION_ACCESSIBLE: Final = "Descripci\u00f3n del grupo"
GROUP_MEMBERS_LIST_ACCESSIBLE: Final = "Documentos del grupo"

COMPARISON_MOVE_UP_ACCESSIBLE: Final = "Subir segmento"
COMPARISON_MOVE_DOWN_ACCESSIBLE: Final = "Bajar segmento"


def active_tab_announcement(tab_title: str) -> str:
    """Polite live announcement when the active central workspace tab changes."""
    return f"Pesta\u00f1a activa: {tab_title}"


def attribute_no_value_accessible(attribute_name: str) -> str:
    """Distinct accessible name for each row's 'Sin valor' check box."""
    return f"Sin valor para {attribute_name}"


def comparison_results_announcement(
    *,
    union_distinct_quotations: int,
    slice_count: int,
    axis: str,
    overlapping_documents: int,
) -> str:
    """Strictly content-free live announcement for comparative retrieval results (counts only)."""
    if axis == "attribute":
        singular, plural = "valor de atributo", "valores de atributo"
    else:
        singular, plural = "grupo", "grupos"
    text = (
        f"Comparaci\u00f3n lista: {_count(union_distinct_quotations, 'cita', 'citas')} "
        f"en {_count(slice_count, singular, plural)}."
    )
    if overlapping_documents > 0:
        text += f" {_count(overlapping_documents, 'documento solapado', 'documentos solapados')}."
    return text


# --- about and third-party licenses dialog (Stage A14.2) --------------------------------------------------------------

MENU_ABOUT: Final = "Acerca de"
ACTION_LICENSES: Final = "Licencias\u2026"
LICENSES_DIALOG_TITLE: Final = "Acerca de AspicioQDA \u2014 Licencias"
LICENSES_HEADER: Final = "AspicioQDA 0.1.0 (nombre provisional) \u2014 Licencia GPL-3.0-or-later"
LICENSES_HEADER_ACCESSIBLE: Final = "Encabezado de versi\u00f3n y licencia de AspicioQDA"
LICENSES_TABS_ACCESSIBLE: Final = "Secciones de informaci\u00f3n legal y licencias"
LICENSES_TAB_SUMMARY: Final = "Acerca de y componentes"
LICENSES_TAB_LICENSE: Final = "Licencia (GPL-3.0)"
LICENSES_TAB_NOTICES: Final = "Avisos de terceros"
LICENSES_TAB_REPLACING_QT: Final = "Reemplazar Qt (LGPL-3.0)"
LICENSES_SUMMARY_LABEL: Final = "Informaci\u00f3n de la aplicaci\u00f3n y componentes de ejecuci\u00f3n:"
LICENSES_LICENSE_LABEL: Final = "Texto completo de la licencia GPL-3.0-or-later (LICENSE):"
LICENSES_NOTICES_LABEL: Final = "Avisos de terceros y cumplimiento (THIRD_PARTY_NOTICES.md):"
LICENSES_REPLACING_QT_LABEL: Final = "Instrucciones para reemplazar bibliotecas Qt/PySide6 (REPLACING_QT.md):"
LICENSES_CLOSE: Final = "Cerrar"


# --- backup listing and restoration (Tier A1) ------------------------------------------------------------------------

ACTION_RESTORE_BACKUP: Final = "Restaurar copia de seguridad\u2026"
RESTORE_DIALOG_TITLE: Final = "Restaurar copia de seguridad"
RESTORE_HEADER: Final = (
    "Seleccione una copia de seguridad verificada del proyecto para restaurarla. "
    "La restauraci\u00f3n reemplaza el proyecto actual; antes se guarda una copia verificada de su estado actual."
)
RESTORE_HEADER_ACCESSIBLE: Final = "Encabezado de restauraci\u00f3n de copia de seguridad"
RESTORE_LIST_ACCESSIBLE: Final = "Copias de seguridad disponibles"
RESTORE_ACCEPT: Final = "Restaurar\u2026"
RESTORE_CANCEL: Final = "Cancelar"
RESTORE_CONFIRM_TITLE: Final = "Restaurar copia de seguridad"
RESTORE_CONFIRM_ACCEPT: Final = "Restaurar proyecto"
RESTORE_EMPTY: Final = "No hay copias de seguridad verificadas restaurables en la carpeta de copias del proyecto."
RESTORE_CANCELLED: Final = "Cancelado: no se restaur\u00f3 ninguna copia de seguridad."
BACKUP_PURPOSE_NAMES: Final = {
    "open": "apertura",
    "import": "importaci\u00f3n",
    "destructive": "cambio destructivo",
    "migration": "migraci\u00f3n",
    "manual": "manual",
}


def _backup_date_text(created_at: str | None) -> str:
    if not created_at:
        return "fecha desconocida"
    return created_at.replace("T", " ").replace("Z", " UTC")


def backup_entry_text(summary: BackupSummary) -> str:
    """One content-free line describing a backup entry (generated metadata only)."""
    purpose = BACKUP_PURPOSE_NAMES.get(summary.purpose or "", summary.purpose or "tipo desconocido")
    version = f"formato {summary.schema_version}" if summary.schema_version is not None else "formato desconocido"
    parts = [_backup_date_text(summary.created_at), purpose, version, f"{summary.size} bytes"]
    if summary.restorable:
        parts.append("verificada y restaurable")
    elif summary.status == "modified":
        parts.append("da\u00f1ada o modificada (no restaurable)")
    elif summary.status == "unrecorded":
        parts.append("sin manifiesto v\u00e1lido (no restaurable)")
    else:
        parts.append("no super\u00f3 la verificaci\u00f3n requerida (no restaurable)")
    return " \u00b7 ".join(parts)


def restore_confirmation_text(backup_file_name: str) -> str:
    """Explicit confirmation before overwriting the current project with a verified backup."""
    return (
        "Se reemplazar\u00e1 el proyecto actual por la copia de seguridad verificada "
        f"{backup_file_name}.\n\n"
        "Los cambios posteriores a esa copia se perder\u00e1n en el proyecto actual. "
        "Antes de reemplazarlo se crear\u00e1 una copia de seguridad verificada del estado actual en la carpeta "
        "de copias de seguridad del proyecto.\n"
        "La restauraci\u00f3n no se puede deshacer autom\u00e1ticamente.\n\n"
        "\u00bfDesea restaurar esta copia de seguridad?"
    )


def backup_restored_text(restored_file_name: str, preserved_backup_file_name: str) -> str:
    return (
        "Proyecto restaurado desde la copia de seguridad verificada "
        f"{restored_file_name}. Se conserv\u00f3 una copia verificada del estado anterior como "
        f"{preserved_backup_file_name} en la carpeta de copias de seguridad."
    )


def backup_restore_error_text(error: ErrorInfoLike, reason: str | None, *, project_closed: bool = False) -> str:
    """A refused or failed backup restoration: the current project is unchanged (or was closed if not reopened)."""
    if error.category == "internal":
        if project_closed:
            return (
                "Error interno inesperado; la restauraci\u00f3n fall\u00f3 y el proyecto no se pudo reabrir, por lo "
                "que qued\u00f3 cerrado. Revise la carpeta de copias de seguridad antes de volver a abrirlo. "
                f"({error.code})"
            )
        return (
            "Error interno inesperado; no se restaur\u00f3 la copia de seguridad y el proyecto no cambi\u00f3. "
            f"({error.code})"
        )
    if project_closed:
        return (
            "La restauraci\u00f3n no se complet\u00f3 y el proyecto no se pudo reabrir: qued\u00f3 cerrado. "
            f"Revise la carpeta de copias de seguridad antes de volver a abrirlo. ({error.code})"
        )
    if reason == "pre_restore_backup":
        return (
            "No se pudo crear la copia de seguridad verificada previa; no se restaur\u00f3 ninguna copia y el "
            f"proyecto no cambi\u00f3. ({error.code})"
        )
    if reason == "backup_folder":
        return (
            "No se pudo leer la carpeta de copias de seguridad del proyecto; no se restaur\u00f3 nada y el "
            f"proyecto no cambi\u00f3. ({error.code})"
        )
    if error.code == "BACKUP_VERIFICATION_FAILED":
        return (
            "La copia de seguridad seleccionada est\u00e1 da\u00f1ada o no super\u00f3 la verificaci\u00f3n; "
            f"no se restaur\u00f3 y el proyecto no cambi\u00f3. ({error.code})"
        )
    if error.code == "NOT_FOUND" and reason == "backup_missing":
        return (
            "La copia de seguridad seleccionada ya no existe en la carpeta de copias del proyecto; "
            f"no se restaur\u00f3 y el proyecto no cambi\u00f3. ({error.code})"
        )
    if error.code == "CONSTRAINT_VIOLATION" and reason == "backup_schema_version":
        return (
            "La copia de seguridad seleccionada pertenece a un formato anterior o distinto del actual y no se "
            f"puede restaurar desde esta versi\u00f3n; el proyecto no cambi\u00f3. ({error.code})"
        )
    if error.code == "CONSTRAINT_VIOLATION" and reason == "backup_project_mismatch":
        return (
            "La copia de seguridad seleccionada no pertenece a este proyecto; no se restaur\u00f3 y el proyecto "
            f"no cambi\u00f3. ({error.code})"
        )
    if error.code == "INVALID_FILE_NAME":
        return (
            "La copia de seguridad seleccionada no es v\u00e1lida; no se restaur\u00f3 y el proyecto no cambi\u00f3. "
            f"({error.code})"
        )
    return (
        "No se restaur\u00f3 la copia de seguridad y el proyecto no cambi\u00f3. "
        f"{refusal_text(error.code, reason, None)}"
    )
