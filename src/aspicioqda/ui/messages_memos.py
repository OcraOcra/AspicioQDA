"""Spanish texts for analytic memos, linked evidence and quotation comments."""

from typing import Final

from aspicioqda.ui.messages_project import CODES, ErrorInfoLike, _count
from aspicioqda.ui.messages_retrieval import CONTEXT_INTEGRITY, RETRIEVAL_HIERARCHY_DAMAGED, ContextErrorLike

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


def _memo_integrity_error_text(error: ContextErrorLike, reason: str | None) -> str | None:
    if not error.integrity:
        return None
    if error.code == "INVALID_STORED_RECORD" and reason == "code_hierarchy":
        return f"{RETRIEVAL_HIERARCHY_DAMAGED} ({error.code})"
    return f"{CONTEXT_INTEGRITY} ({error.code})"


def _memo_link_conflict_text(error: ContextErrorLike, entity: str | None) -> str | None:
    if error.code == "DUPLICATE_ENTITY" and entity == "memo_link":
        return f"{MEMO_DUPLICATE_LINK} ({error.code})"
    return None


def _memo_invalid_text_error_text(error: ContextErrorLike, reason: str | None, field: str | None) -> str | None:
    if error.code != "INVALID_TEXT_VALUE":
        return None
    if reason is None:
        return None
    if field == "title" and reason in MEMO_TITLE_REASONS:
        return f"{memo_title_reason_text(reason)} ({error.code})"
    if field == "body" and reason in MEMO_BODY_REASONS:
        return f"{memo_body_reason_text(reason)} ({error.code})"
    if reason in MEMO_TITLE_REASONS:
        return f"{memo_title_reason_text(reason)} ({error.code})"
    return None


def _memo_reference_error_text(error: ContextErrorLike, reason: str | None, entity: str | None) -> str | None:
    if error.code != "REFERENCE_NOT_FOUND":
        return None
    if reason == "changed" and entity == "memo":
        return f"{MEMO_STALE_CONFLICT} ({error.code})"
    if entity == "memo":
        return f"El memo ya no existe en el proyecto. Se actualiz\u00f3 la lista. ({error.code})"
    if entity == "memo_link":
        return f"Ese v\u00ednculo ya no existe en el proyecto. Se actualiz\u00f3 el memo. ({error.code})"
    if entity in TARGET_KIND_LABELS:
        kind_name = TARGET_KIND_LABELS[entity].lower()
        return f"El elemento vinculado ({kind_name}) ya no existe en el proyecto. ({error.code})"
    return None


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
    text = _memo_integrity_error_text(error, reason)
    if text is not None:
        return text
    text = _memo_link_conflict_text(error, entity)
    if text is not None:
        return text
    text = _memo_invalid_text_error_text(error, reason, field)
    if text is not None:
        return text
    text = _memo_reference_error_text(error, reason, entity)
    if text is not None:
        return text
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
