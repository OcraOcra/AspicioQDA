"""Shared Spanish texts and base helpers for refusals, outcomes, migration and deletions.

Texts never contain paths, SQL, file names or research content: only fixed sentences, plus the stable error code in
parentheses for support. Storage and application refusals (expected, the user can act on them) are kept apart from
internal errors (unexpected; reported as such).
"""

import unicodedata
from dataclasses import dataclass
from typing import Final, Protocol

from aspicioqda.app.session import BackupWarning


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


def _migration_refusal_text(refusal_kind: str | None, reached_version: int | None) -> str | None:
    if reached_version is None:
        return None
    if refusal_kind == "migration_failed":
        return (
            f"La migraci\u00f3n se detuvo tras completar el formato {reached_version}: el proyecto qued\u00f3 en el "
            f"formato {reached_version} y no se abri\u00f3. La copia verificada del formato original se conserva en "
            "la carpeta de copias de seguridad del proyecto (restauraci\u00f3n manual); tambi\u00e9n puede volver a "
            "abrir el proyecto para completar la migraci\u00f3n pendiente."
        )
    if refusal_kind == "migration_uncertain":
        return (
            f"La migraci\u00f3n complet\u00f3 hasta el formato {reached_version}, pero no se pudo confirmar si el paso "
            f"siguiente se complet\u00f3: el proyecto puede estar en el formato {reached_version} o en el formato "
            "siguiente. No se abri\u00f3 y no se reintent\u00f3 nada. Vuelva a abrirlo para comprobar su estado."
        )
    return None


def refusal_text(
    code: str,
    reason: str | None,
    refusal_kind: str | None,
    *,
    reached_version: int | None = None,
) -> str:
    """A Spanish sentence for an expected refusal, with the stable code for support."""
    text = _migration_refusal_text(refusal_kind, reached_version)
    if text is not None:
        return f"{text} ({code})"
    if refusal_kind is not None and refusal_kind in REFUSALS:
        return f"{REFUSALS[refusal_kind]} ({code})"
    if code == "UNSUPPORTED_FILE_FORMAT" and reason in UNSUPPORTED_REASONS:
        return f"{UNSUPPORTED_REASONS[reason]} ({code})"
    return f"{CODES.get(code, 'No se pudo completar la operaci\u00f3n.')} ({code})"


def internal_text(code: str) -> str:
    return f"Error interno inesperado; la operaci\u00f3n no se complet\u00f3. ({code})"


def backup_warning_text(warning: BackupWarning) -> str:
    return f"{BACKUP_FAILED} ({warning.code})."


def busy_text(running: str | None, first_queued: str | None, queued: int) -> str:
    """The busy indicator: what is running and how many requests wait behind it, or what waits to start."""
    if running is not None:
        return f"{running} ({queued} en espera)" if queued else running
    if first_queued is not None:
        return f"{first_queued} (en espera)"
    return ""


def _count(number: int, singular: str, plural: str) -> str:
    """``1 documento`` / ``2 documentos`` (Spanish plural agreement for a count shown in a sentence)."""
    return f"{number} {singular if number == 1 else plural}"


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


# --- safe deletion commands (Tier A A5/A6) ----------------------------------------------------------------

DELETE_DOCUMENT: Final = "Eliminar documento\u2026"
DELETE_DOCUMENT_ACCEPT: Final = "Eliminar documento"
DELETE_QUOTATION: Final = "Eliminar cita\u2026"
DELETE_QUOTATION_ACCEPT: Final = "Eliminar cita"
DELETE_CODE: Final = "Eliminar c\u00f3digo\u2026"
DELETE_CODE_ACCEPT: Final = "Eliminar c\u00f3digo"
DELETION_CANCELLED: Final = "Cancelado: no se elimin\u00f3 nada."


class DocumentDeletionImpactLike(Protocol):
    """The fields of ``commands.DocumentDeletionImpact`` used by the deletion confirmation text."""

    @property
    def name(self) -> str: ...

    @property
    def quotations(self) -> int: ...

    @property
    def codings(self) -> int: ...

    @property
    def memo_links(self) -> int: ...

    @property
    def group_memberships(self) -> int: ...

    @property
    def attribute_values(self) -> int: ...

    @property
    def revisions(self) -> int: ...


def document_delete_confirmation(impact: DocumentDeletionImpactLike) -> str:
    """Explicit confirmation before deleting a document, with every cascade/unlink count (DATA_MODEL section 4)."""
    return (
        f"\u00bfEliminar el documento \u00ab{impact.name}\u00bb?\n\n"
        f"Se eliminar\u00e1n el documento, {_count(impact.quotations, 'cita', 'citas')}, "
        f"{_count(impact.codings, 'codificaci\u00f3n', 'codificaciones')}, "
        f"{_count(impact.revisions, 'revisi\u00f3n', 'revisiones')} (incluidos los bytes originales), "
        f"{_count(impact.attribute_values, 'valor de atributo', 'valores de atributo')} y "
        f"{_count(impact.group_memberships, 'pertenencia a grupo', 'pertenencias a grupos')}. "
        f"Tambi\u00e9n se quitar\u00e1n {_count(impact.memo_links, 'v\u00ednculo de memo', 'v\u00ednculos de memo')} "
        "de este documento y de sus citas. Los memos, los c\u00f3digos, los grupos y los atributos NO se eliminan.\n"
        "Antes se crear\u00e1 (o reutilizar\u00e1) una copia de seguridad verificada. No hay deshacer."
    )


@dataclass(frozen=True, slots=True)
class DocumentDeletionCounts:
    """Removed counts of one completed document deletion."""

    quotations: int
    codings: int
    memo_links: int
    group_memberships: int
    attribute_values: int
    revisions: int


def document_deleted_text(counts: DocumentDeletionCounts) -> str:
    return (
        f"Documento eliminado ({_count(counts.quotations, 'cita', 'citas')}, "
        f"{_count(counts.codings, 'codificaci\u00f3n', 'codificaciones')}, "
        f"{_count(counts.revisions, 'revisi\u00f3n', 'revisiones')}, "
        f"{_count(counts.memo_links, 'v\u00ednculo de memo', 'v\u00ednculos de memo')}, "
        f"{_count(counts.attribute_values, 'valor de atributo', 'valores de atributo')} y "
        f"{_count(counts.group_memberships, 'pertenencia', 'pertenencias')}). "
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
