"""Spanish texts for application chrome, accessibility announcements, licenses and backup dialogs."""

from typing import Final

from aspicioqda.app.session import BackupSummary
from aspicioqda.ui.messages_project import ErrorInfoLike, _count, refusal_text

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


def _backup_restore_internal_text(error: ErrorInfoLike, project_closed: bool) -> str:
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


def _backup_restore_reason_text(error: ErrorInfoLike, reason: str | None) -> str | None:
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
    return None


def _backup_restore_reasoned_code_text(error: ErrorInfoLike, reason: str | None) -> str | None:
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
    return None


def _backup_restore_simple_code_text(error: ErrorInfoLike) -> str | None:
    if error.code == "BACKUP_VERIFICATION_FAILED":
        return (
            "La copia de seguridad seleccionada est\u00e1 da\u00f1ada o no super\u00f3 la verificaci\u00f3n; "
            f"no se restaur\u00f3 y el proyecto no cambi\u00f3. ({error.code})"
        )
    if error.code == "INVALID_FILE_NAME":
        return (
            "La copia de seguridad seleccionada no es v\u00e1lida; no se restaur\u00f3 y el proyecto no cambi\u00f3. "
            f"({error.code})"
        )
    return None


def backup_restore_error_text(error: ErrorInfoLike, reason: str | None, *, project_closed: bool = False) -> str:
    """A refused or failed backup restoration: the current project is unchanged (or was closed if not reopened)."""
    if error.category == "internal":
        return _backup_restore_internal_text(error, project_closed)
    if project_closed:
        return (
            "La restauraci\u00f3n no se complet\u00f3 y el proyecto no se pudo reabrir: qued\u00f3 cerrado. "
            f"Revise la carpeta de copias de seguridad antes de volver a abrirlo. ({error.code})"
        )
    text = _backup_restore_reason_text(error, reason)
    if text is not None:
        return text
    text = _backup_restore_reasoned_code_text(error, reason)
    if text is not None:
        return text
    text = _backup_restore_simple_code_text(error)
    if text is not None:
        return text
    return (
        "No se restaur\u00f3 la copia de seguridad y el proyecto no cambi\u00f3. "
        f"{refusal_text(error.code, reason, None)}"
    )
