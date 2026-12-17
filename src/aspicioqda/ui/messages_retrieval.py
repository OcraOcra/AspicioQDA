"""Spanish texts for coded-quotation retrieval, context preview, search, KWIC and comparative retrieval."""

import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final, Protocol

from aspicioqda.ui.messages_documents import ATTRIBUTE_VALUE_REASONS, NO_VALUE_CHECK, attribute_value_text
from aspicioqda.ui.messages_project import (
    CODES,
    ErrorInfoLike,
    _count,
    codepoints_text,
    has_invisible_text,
    refusal_text,
)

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


@dataclass(frozen=True, slots=True)
class RetrievalCounts:
    """Counts of one coded-quotation retrieval shown under "Citas codificadas"."""

    total: int
    direct: int
    subcode_only: int
    matching_codings: int
    include_subcodes: bool
    codable: bool


@dataclass(frozen=True, slots=True)
class FilteredRetrievalCounts:
    """Counts of a filtered coded-quotation retrieval plus its unfiltered and document-scope totals."""

    retrieval: RetrievalCounts
    unfiltered_total: int
    documents_in_scope: int
    documents_total: int


def retrieval_counts_text(counts: RetrievalCounts) -> str:
    """The result counts under "Citas codificadas": distinct quotations and matching codings (never mixed up)."""
    if counts.include_subcodes:
        text = (
            f"Citas: {counts.total} (directas: {counts.direct}; solo por subc\u00f3digos: {counts.subcode_only})"
            f" \u00b7 Codificaciones coincidentes: {counts.matching_codings}"
        )
    else:
        text = f"Citas: {counts.total} \u00b7 Codificaciones: {counts.matching_codings}"
    return text if counts.codable else f"{text} \u00b7 {CATEGORY_NOT_APPLIED}"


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


_RETRIEVAL_FILTER_SUMMARY_STATES: Final = {
    "unavailable": RETRIEVAL_RESULTS_UNAVAILABLE,
    "pending": RETRIEVAL_FILTER_UPDATING,
    "failed": RETRIEVAL_FILTER_FAILED_SHORT,
}


def _has_retrieval_filter_criteria(documents: int, groups: int, attributes: int) -> bool:
    return any((documents, groups, attributes))


def retrieval_filter_summary_text(state: str, documents: int, groups: int, attributes: int) -> str:
    """The short line above the coded quotations (it must fit a narrow panel): empty without a filter, otherwise
    ``Filtro activo: 2 documentos, 1 grupo``, ``Filtro activo: actualizando...`` or ``Filtro activo: error``."""
    if not _has_retrieval_filter_criteria(documents, groups, attributes):
        return ""
    state_text = _RETRIEVAL_FILTER_SUMMARY_STATES.get(state)
    if state_text is not None:
        return state_text
    return f"Filtro activo: {retrieval_filter_description(documents, groups, attributes)}"


def retrieval_filter_summary_tooltip(state: str, documents: int, groups: int, attributes: int) -> str:
    """The same line as a whole sentence (tooltip and accessible name)."""
    if not _has_retrieval_filter_criteria(documents, groups, attributes):
        return ""
    if state == "failed":
        return RETRIEVAL_FILTER_FAILED
    shown = retrieval_filter_description(documents, groups, attributes)
    if state == "pending":
        return f"{RETRIEVAL_FILTER_UPDATING} ({shown})"
    if state == "unavailable":
        return f"{RETRIEVAL_RESULTS_UNAVAILABLE} ({shown})"
    return f"Filtro de citas activo: {shown}"


def filtered_retrieval_counts_text(counts: FilteredRetrievalCounts) -> str:
    """The counts under "Citas codificadas" while a filter is active: every figure comes from the result's own counts
    (never from the visible rows). The quotations that pass the filter are shown against those of the same code and
    subcode setting without a filter; the documents in scope against all the project's documents."""
    retrieval = counts.retrieval
    head = f"Citas con filtro: {retrieval.total} de {counts.unfiltered_total} sin filtro"
    if retrieval.include_subcodes:
        head += f" (directas: {retrieval.direct}; solo por subc\u00f3digos: {retrieval.subcode_only})"
        coding = f"Codificaciones coincidentes: {retrieval.matching_codings}"
    else:
        coding = f"Codificaciones: {retrieval.matching_codings}"
    text = (
        f"{head} \u00b7 {coding} \u00b7 Documentos en el filtro: "
        f"{counts.documents_in_scope} de {counts.documents_total}"
    )
    if retrieval.total == 0:
        text = f"{RETRIEVAL_FILTER_NO_MATCH} {text}"
    return text if retrieval.codable else f"{text} \u00b7 {CATEGORY_NOT_APPLIED}"


# Stage A9.2e: what is *painted* in the narrow right column while a filter is active. The full sentences above stay the
# label texts, tooltips and accessible names; these are their one-line abridgements (never a different meaning).
RETRIEVAL_FILTER_ACTIVE_SHORT: Final = "Filtro activo"
RETRIEVAL_FILTER_UPDATING_SHORT: Final = "Actualizando\u2026"
RETRIEVAL_FILTER_FAILED_BRIEF: Final = "Filtro con error"


def retrieval_filter_summary_abridged(state: str, documents: int, groups: int, attributes: int) -> str:
    """The criteria line of the heading when the whole of ``retrieval_filter_summary_text`` does not fit: the state
    alone (the counts of criteria are in the tooltip and the accessible name, the dialog lists the criteria)."""
    if not _has_retrieval_filter_criteria(documents, groups, attributes):
        return ""
    if state == "unavailable":
        return RETRIEVAL_RESULTS_UNAVAILABLE
    if state == "pending":
        return RETRIEVAL_FILTER_UPDATING_SHORT
    if state == "failed":
        return RETRIEVAL_FILTER_FAILED_BRIEF
    return RETRIEVAL_FILTER_ACTIVE_SHORT


def filtered_retrieval_counts_abridged(counts: FilteredRetrievalCounts) -> str:
    """The one-line counts under an active filter, for when ``filtered_retrieval_counts_text`` (the whole detail, the
    tooltip and the accessible name) does not fit on one line: the quotations that pass against all of them, and the
    documents in scope against all the documents. Without results it says so first (a valid empty state)."""
    retrieval = counts.retrieval
    if retrieval.total == 0:
        text = f"{RETRIEVAL_FILTER_NO_MATCH.rstrip('.')} ({retrieval.total} de {counts.unfiltered_total})"
    else:
        text = (
            f"Citas: {retrieval.total} de {counts.unfiltered_total} \u00b7 Documentos: "
            f"{counts.documents_in_scope} de {counts.documents_total}"
        )
    return text if retrieval.codable else f"{text} \u00b7 {CATEGORY_NOT_APPLIED}"


def filtered_retrieval_error_text(error: ErrorInfoLike, reason: str | None) -> str:
    """A refused or failed filtered retrieval: the reason, and that nothing (unfiltered) is shown instead."""
    return f"{retrieval_error_text(error, reason)} {RETRIEVAL_FILTER_FAILED}"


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


# QTextDocument uses U+FDD0/U+FDD1 as frame boundaries.
_ESCAPED_CODEPOINT_RANGES: Final = (
    (0xFDD0, 0xFDEF),
    (0xFE00, 0xFE0F),
    (0xE0100, 0xE01EF),
    (0x180B, 0x180D),
)


def _in_escaped_codepoint_range(point: int) -> bool:
    return any(low <= point <= high for low, high in _ESCAPED_CODEPOINT_RANGES)


def _is_non_latin_letter(char: str, point: int, category: str) -> bool:
    if point <= 127:
        return False
    if not category.startswith("L"):
        return False
    return not unicodedata.name(char, "").startswith("LATIN ")


def _escape_retrieval_character(char: str) -> bool:
    """Escape Qt text markers, invisible selectors and letters outside the Latin script."""
    point = ord(char)
    category = unicodedata.category(char)
    if category in {"Cc", "Cf", "Zl", "Zp"}:
        return True
    if char in "\u00a0\ufffc":
        return True
    if _in_escaped_codepoint_range(point):
        return True
    if (point & 0xFFFF) >= 0xFFFE:
        return True
    if point == 0x180F:
        return True
    return _is_non_latin_letter(char, point, category)


def _escaped_retrieval_sequence(ordinal: int) -> str:
    if ordinal <= 0xFFFF:
        return f"\\u{ordinal:04X}"
    return f"\\U{ordinal:08X}"


def _escaped_retrieval_character(char: str, escapes: dict[str, str]) -> str:
    if char in escapes:
        return escapes[char]
    if _escape_retrieval_character(char):
        return _escaped_retrieval_sequence(ord(char))
    return char


def _escape_retrieval_text(value: str) -> str:
    escapes = {"\\": "\\\\", "\u00ab": "\\\u00ab", "\u00bb": "\\\u00bb", "\n": "\\n", "\r": "\\r", "\t": "\\t"}
    parts = [_escaped_retrieval_character(char, escapes) for char in value]
    return "\u00ab" + "".join(parts) + "\u00bb"


def _needs_retrieval_codepoint_cue(value: str, ambiguous: bool) -> bool:
    if ambiguous:
        return True
    return has_invisible_text(value)


def retrieval_text_choice(value: str, ambiguous: bool, *, identifier: str = "") -> str:
    """Quote one exact criterion, with reversible escapes and the chooser's Unicode cues."""
    shown = _escape_retrieval_text(value)
    if _needs_retrieval_codepoint_cue(value, ambiguous):
        limit = len(value) if ambiguous else 6
        shown += f" [{codepoints_text(value, limit=limit)}]"
    if identifier:
        return f"{shown} (id {identifier})"
    return shown


def retrieval_value_identity(value: str) -> str:
    """Every original code point, in order, with no visual-ambiguity heuristic or truncation."""
    return "[" + " ".join(f"U+{ord(char):04X}" for char in value) + "]"


def _append_group_criteria(items: list[str], lines: list[str], labels: tuple[str, str], names: Sequence[str]) -> None:
    if not names:
        return
    singular, plural = labels
    items.extend(f"{singular} {name}" for name in names)
    lines.append(f"{plural}: " + " o ".join(names))


def _named_retrieval_attribute_criteria(name: str, values: list[str], missing: bool) -> tuple[str, str]:
    alternatives = [*values, NO_VALUE_CHECK] if missing else values
    first = alternatives[0]
    if len(alternatives) > 1:
        first += f" (+{_count(len(alternatives) - 1, 'opci\u00f3n', 'opciones')})"
    return f"{name} = {first}", f"Atributo {name}: " + " o ".join(alternatives)


def named_retrieval_criteria(
    documents: Sequence[str], groups: Sequence[str], attributes: Sequence[tuple[str, list[str], bool]]
) -> tuple[str, list[str]]:
    """First criterion for the heading and all alternatives for the accessible details."""
    items: list[str] = []
    lines: list[str] = []
    for singular, plural, names in (("documento", "Documentos", documents), ("grupo", "Grupos", groups)):
        _append_group_criteria(items, lines, (singular, plural), names)
    for name, values, missing in attributes:
        item, line = _named_retrieval_attribute_criteria(name, values, missing)
        items.append(item)
        lines.append(line)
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
    if not _has_retrieval_filter_criteria(documents, groups, attributes):
        return ""
    return f"{SEARCH_SCOPE_ACTIVE_PREFIX}: {retrieval_filter_description(documents, groups, attributes)}"


def _search_zero_hits_text(documents_searched: int, documents_total: int, *, scoped: bool) -> str:
    if scoped:
        return f"0 coincidencias \u00b7 Alcance: {documents_searched} de {documents_total} docs."
    return f"0 coincidencias ({_count(documents_searched, 'documento', 'documentos')})"


@dataclass(frozen=True, slots=True)
class SearchSummaryCounts:
    """Counts and flags of a content-free search result summary."""

    shown_hits: int
    total_hits: int
    documents_with_hits: int
    documents_searched: int
    documents_total: int
    truncated: bool
    scoped: bool


def search_summary_text(counts: SearchSummaryCounts) -> str:
    """Content-free summary of search results (counts only; never includes query text or corpus content)."""
    if counts.total_hits == 0:
        return _search_zero_hits_text(counts.documents_searched, counts.documents_total, scoped=counts.scoped)
    if counts.truncated or counts.shown_hits < counts.total_hits:
        hits_part = f"Mostrando {counts.shown_hits} de {_count(counts.total_hits, 'coincidencia', 'coincidencias')}"
    else:
        hits_part = _count(counts.total_hits, "coincidencia", "coincidencias")
    docs_part = f"en {_count(counts.documents_with_hits, 'documento', 'documentos')}"
    if counts.scoped:
        return f"{hits_part} {docs_part} \u00b7 Alcance: {counts.documents_searched} de {counts.documents_total} docs."
    return f"{hits_part} {docs_part} (de {counts.documents_searched})"


def _search_query_reason_error_text(error: ContextErrorLike, reason: str | None, field: str | None) -> str | None:
    if field != "query":
        return None
    if reason is None:
        return None
    if reason not in SEARCH_QUERY_REASONS:
        return None
    return f"{search_query_reason_text(reason)} ({error.code})"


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
    text = _search_query_reason_error_text(error, reason, field)
    if text is not None:
        return text
    if error.code == "REFERENCE_NOT_FOUND":
        return (
            "El alcance de b\u00fasqueda usa un documento, grupo o atributo que ya no existe. "
            f"Revise o quite el alcance. ({error.code})"
        )
    detail = CODES.get(error.code, "No se pudo completar la b\u00fasqueda.")
    return f"{detail} ({error.code})"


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


@dataclass(frozen=True, slots=True)
class ComparisonSummaryCounts:
    """Fields of an active comparative retrieval shown in its concise summary line."""

    code_name: str
    include_subcodes: bool
    axis: str
    attribute_name: str | None
    slice_count: int
    union_distinct_quotations: int
    sum_slice_quotations: int
    unfiltered_total_quotations: int
    documents_total: int


def comparison_summary_text(counts: ComparisonSummaryCounts) -> str:
    """Concise summary line for an active comparative retrieval (no document content or quotation excerpts)."""
    sub_note = " (+ subc\u00f3digos)" if counts.include_subcodes else ""
    axis_desc = comparison_axis_label(counts.axis, counts.attribute_name)
    if counts.sum_slice_quotations != counts.union_distinct_quotations:
        quotes_part = (
            f"Citas: {counts.union_distinct_quotations} distintas "
            f"({counts.sum_slice_quotations} en segmentos) "
            f"de {counts.unfiltered_total_quotations}"
        )
    else:
        quotes_part = f"Citas: {counts.union_distinct_quotations} de {counts.unfiltered_total_quotations}"
    return (
        f"{counts.code_name}{sub_note} \u00b7 {axis_desc} "
        f"({_count(counts.slice_count, 'segmento', 'segmentos')}) "
        f"\u00b7 {quotes_part} \u00b7 {_count(counts.documents_total, 'documento', 'documentos')}"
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


def _comparison_integrity_error_text(error: ContextErrorLike, reason: str | None) -> str | None:
    if not error.integrity:
        return None
    if error.code == "INVALID_STORED_RECORD" and reason == "code_hierarchy":
        return f"{RETRIEVAL_HIERARCHY_DAMAGED} ({error.code})"
    return f"{CONTEXT_INTEGRITY} ({error.code})"


def _comparison_reference_error_text(error: ContextErrorLike, entity: str | None) -> str | None:
    if error.code != "REFERENCE_NOT_FOUND":
        return None
    if entity == "code":
        return f"El c\u00f3digo seleccionado para comparar ya no existe en el proyecto. ({error.code})"
    if entity == "document_group":
        return f"Uno de los grupos seleccionados ya no existe en el proyecto. ({error.code})"
    if entity == "attribute":
        return f"El atributo seleccionado ya no existe en el proyecto. ({error.code})"
    return f"Uno de los elementos de la comparaci\u00f3n ya no existe en el proyecto. ({error.code})"


def _comparison_query_error_text(error: ContextErrorLike, reason: str | None, field: str | None) -> str | None:
    if reason == "too_few_slices":
        return f"{COMPARISON_DIALOG_TOO_FEW_SLICES} ({error.code})"
    if reason == "too_many_slices":
        return f"{COMPARISON_DIALOG_TOO_MANY_SLICES} ({error.code})"
    if reason == "duplicate_slice":
        return f"La comparaci\u00f3n contiene segmentos repetidos. ({error.code})"
    if field == "comparative_query":
        return f"La configuraci\u00f3n de la comparaci\u00f3n no es v\u00e1lida. ({error.code})"
    return None


def _comparison_value_error_text(error: ContextErrorLike, reason: str | None, field: str | None) -> str | None:
    if field != "comparison_value":
        return None
    if reason is None:
        return None
    if reason not in ATTRIBUTE_VALUE_REASONS:
        return None
    return f"{attribute_value_text('', reason)} ({error.code})"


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
    text = _comparison_integrity_error_text(error, reason)
    if text is not None:
        return text
    text = _comparison_reference_error_text(error, entity)
    if text is not None:
        return text
    text = _comparison_query_error_text(error, reason, field)
    if text is not None:
        return text
    text = _comparison_value_error_text(error, reason, field)
    if text is not None:
        return text
    detail = CODES.get(error.code, "No se pudo completar la comparaci\u00f3n.")
    return f"{detail} ({error.code})"
