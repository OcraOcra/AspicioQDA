"""Spanish texts for document groups, typed attributes and document-list filters."""

from typing import Final

from aspicioqda.ui.messages_project import CODES, ErrorInfoLike, _count, codepoints_text, has_invisible_text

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


def _group_name_error_text(code: str, reason: str | None) -> str | None:
    if code == "DUPLICATE_NAME":
        return "Ya existe un grupo con ese nombre."
    if code in {"CONSTRAINT_VIOLATION", "VALUE_TOO_LARGE", "INVALID_TEXT_VALUE"} and reason in GROUP_NAME_REASONS:
        return group_name_text(reason)
    return None


def _group_reference_error_text(code: str, reason: str | None) -> str | None:
    if code != "REFERENCE_NOT_FOUND":
        return None
    if reason == "members_changed":
        return (
            "Los documentos del grupo cambiaron mientras tanto. Se actualiz\u00f3 la lista; "
            "revise y vuelva a intentarlo."
        )
    if reason == "changed":
        return "El grupo cambi\u00f3 o ya no existe. Se actualiz\u00f3 la lista; vuelva a intentarlo."
    return "Uno de los documentos ya no existe. Se actualiz\u00f3 la lista."


def _group_fallback_error_text(code: str, reason: str | None) -> str:
    if reason == "pre_change_backup":
        return "No se pudo crear ni reutilizar la copia de seguridad verificada; no se hizo ning\u00fan cambio."
    return CODES.get(code, "No se pudo completar la operaci\u00f3n.")


def group_error_text(error: ErrorInfoLike, reason: str | None) -> str:
    """A Spanish sentence for a refused group command, with the stable code for support. Names are never repeated."""
    code = error.code
    text = _group_name_error_text(code, reason)
    if text is None:
        text = _group_reference_error_text(code, reason)
    if text is None:
        text = _group_fallback_error_text(code, reason)
    return f"{text} ({code})"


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


def _has_attribute_value_changes(added: int, replaced: int, cleared: int) -> bool:
    return any((added, replaced, cleared))


def attribute_values_saved_text(added: int, replaced: int, cleared: int) -> str:
    if not _has_attribute_value_changes(added, replaced, cleared):
        return ATTRIBUTE_UNCHANGED
    return (
        f"Atributos guardados ({_count(added, 'a\u00f1adido', 'a\u00f1adidos')}, "
        f"{_count(replaced, 'modificado', 'modificados')}, {_count(cleared, 'quitado', 'quitados')})."
    )


def _attribute_reason_error_text(reason: str, context: str, generic: str) -> str:
    if context == "definition" and reason in ATTRIBUTE_NAME_REASONS:
        return attribute_name_text(reason)
    if context == "values" and reason in ATTRIBUTE_VALUE_REASONS:
        return attribute_value_text("", reason)
    if reason == "immutable":
        return "El tipo de un atributo no se puede cambiar."
    return generic


def _attribute_reference_error_text(code: str, reason: str | None) -> str | None:
    if code != "REFERENCE_NOT_FOUND":
        return None
    if reason == "values_changed":
        return (
            "Los atributos del documento cambiaron mientras tanto. Se actualiz\u00f3 la lista; "
            "revise y vuelva a intentarlo. No se sobrescribi\u00f3 nada."
        )
    if reason == "changed":
        return "El atributo cambi\u00f3 o ya no existe. Se actualiz\u00f3 la lista; vuelva a intentarlo."
    return "Un atributo o el documento ya no existe. Se actualiz\u00f3 la lista; vuelva a intentarlo."


def attribute_error_text(error: ErrorInfoLike, reason: str | None, *, context: str = "definition") -> str:
    """A Spanish sentence for a refused attribute command, with the stable code for support. ``context`` says whether
    the refused request was about a definition (names) or about values. Names and values are never repeated."""
    code = error.code
    generic = CODES.get(code, "No se pudo completar la operaci\u00f3n.")
    if code == "DUPLICATE_NAME":
        return f"Ya existe un atributo con ese nombre. ({code})"
    if code in {"CONSTRAINT_VIOLATION", "VALUE_TOO_LARGE", "INVALID_TEXT_VALUE"} and reason is not None:
        text = _attribute_reason_error_text(reason, context, generic)
        return f"{text} ({code})"
    message = _attribute_reference_error_text(code, reason)
    if message is not None:
        return f"{message} ({code})"
    if reason == "pre_change_backup":
        return (
            f"No se pudo crear ni reutilizar la copia de seguridad verificada; no se hizo ning\u00fan cambio. ({code})"
        )
    return f"{generic} ({code})"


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


def _needs_filter_value_codepoints(kind: str, value: str, ambiguous: bool) -> bool:
    if kind != "text":
        return False
    return ambiguous or has_invisible_text(value)


def filter_value_label(kind: str, value: str, count: int, ambiguous: bool) -> str:
    """One stored value as a choice: how it reads, the number of documents (``0`` for a selected value nobody holds any
    more), and for a text that looks like another choice or hides characters, its code points."""
    shown = attribute_value_display(kind, value)
    if _needs_filter_value_codepoints(kind, value, ambiguous):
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
