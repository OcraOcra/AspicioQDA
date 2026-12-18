"""Spanish texts for coding, code management, the code tree and the code picker."""

from typing import Final

from aspicioqda.ui.messages_project import CODES, ErrorInfoLike, refusal_text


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


def color_text(color: str | None) -> str:
    """Human-readable colour state without the internal hex value (hex is rendered only by swatches)."""
    return "con color" if color else NO_COLOR


def code_color_note(color: str | None) -> str:
    """The no-colour note for code labels; a present colour is conveyed only by its swatch, never by hex text."""
    return "" if color else NO_COLOR


def _is_stale_code_reference(error: ErrorInfoLike, reason: str | None) -> bool:
    if error.code != "REFERENCE_NOT_FOUND":
        return False
    return reason in ("changed", None)


def _code_change_constraint_text(error: ErrorInfoLike, reason: str | None) -> str | None:
    if error.code != "CONSTRAINT_VIOLATION":
        return None
    if reason == "cycle":
        return f"{CODE_CYCLE} ({error.code})"
    if reason == "empty":
        return f"El nombre del c\u00f3digo no puede estar vac\u00edo; no se modific\u00f3 nada. ({error.code})"
    return None


def code_change_failed_text(error: ErrorInfoLike, reason: str | None) -> str:
    """A refused or failed code edit or move: the project did not change."""
    if error.category == "internal":
        return f"Error interno inesperado; el c\u00f3digo no se modific\u00f3. ({error.code})"
    if _is_stale_code_reference(error, reason):
        return f"{CODE_STALE} ({error.code})"
    text = _code_change_constraint_text(error, reason)
    if text is not None:
        return text
    if reason == "pre_change_backup":
        return (
            "No se pudo crear ni reutilizar una copia de seguridad verificada antes del cambio; el c\u00f3digo no se "
            f"modific\u00f3. ({error.code})"
        )
    detail = CODES.get(error.code, "No se pudo completar la operaci\u00f3n.")
    return f"El c\u00f3digo no se modific\u00f3. {detail} ({error.code})"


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


def code_picker_new_label(name: str) -> str:
    return f"Crear y aplicar c\u00f3digo nuevo: {name}"


def code_picker_no_selection() -> str:
    return "Seleccione un c\u00f3digo de la lista o escriba un nombre nuevo."


# --- quotation highlights and floating codes popover (Issue #7) -----------------------------------------------------

QUOTATION_POPOVER_ACCESSIBLE: Final = "C\u00f3digos de la cita"
QUOTATION_POPOVER_MORE_ACCESSIBLE: Final = "M\u00e1s acciones de la cita"
QUOTATION_POPOVER_ADD_CODE: Final = "A\u00f1adir c\u00f3digo..."
QUOTATION_POPOVER_EMPTY_CODES: Final = "Sin c\u00f3digos asignados"


def quotation_reference_text(document_number: int, quotation_number: int) -> str:
    """Stable cross-document reference ``{doc}:{cita}`` derived from existing order (never stored)."""
    return f"{document_number}:{quotation_number}"


def quotation_popover_label(number: int) -> str:
    return f"Cita {number}"


def quotation_position_tooltip(reference: str, start: int, end: int) -> str:
    """Hover tooltip keeping technical traceability (code-point range) next to the human reference."""
    return f"Cita {reference} \u00b7 Posici\u00f3n: {start}\u2013{end}"


def quotation_popover_code_row(index: int, name: str) -> str:
    return f"{index}. {name}"


# --- viewer context menu (Issue #12) -------------------------------------------------------------------------------

VIEWER_CONTEXT_COPY: Final = "Copiar"
VIEWER_CONTEXT_SELECT_ALL: Final = "Seleccionar todo"
VIEWER_CONTEXT_APPLY_CODE: Final = "Aplicar c\u00f3digo..."
VIEWER_CONTEXT_DELETE_QUOTATION: Final = "Eliminar cita"
VIEWER_CONTEXT_MENU_ACCESSIBLE: Final = "Men\u00fa contextual del documento"
QUOTATION_CONTEXT_MENU_ACCESSIBLE: Final = "Men\u00fa contextual de la cita"
QUOTATION_REMOVE_CODE_SUBMENU_ACCESSIBLE: Final = "Quitar un c\u00f3digo de esta cita"


def remove_coding_action_text(code_name: str) -> str:
    """The direct context-menu action text when the quotation has a single assigned code."""
    return f"Quitar c\u00f3digo: {code_name}"
