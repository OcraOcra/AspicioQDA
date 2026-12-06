"""Codebook export, version 1: plain text, Markdown and CSV (Stage 5.9).

AspicioQDA's own human-readable codebook: every code of the project with its metadata, in hierarchy order. It is
**not** a REFI-QDA Codebook (``.qdc``) interchange package, and no compatibility with other programs is claimed. It
contains no quotation text and no document content.

``export_codebook(session, target, export_format)`` takes one consistent snapshot (``app.exports.codebook_export``),
renders it and publishes the UTF-8 bytes as a new file through the same writer as the coded-quotation export
(``app.exports.write_export``: never replacing anything, only the export's own temporary file is ever removed). A
project without codes writes nothing (``EmptyCodebook``). Renderers are pure functions of the snapshot and write no
generation time, so the same committed codebook always gives the same bytes.

Common rules (all three formats):

- UTF-8 **without** BOM; names and descriptions exactly as stored (never normalized or trimmed).
- Order: pre-order (a code, then its subcodes); siblings by exact code-point name, then id. ``N\u00famero`` is the
  position in that order ("2.1" is the first subcode of the second root code).
- Each code: id, parent id (none for a root code), level (1 for root codes), name, description, colour (``#rrggbb``
  or none), whether it can be applied, number of direct subcodes, **direct codings** (codings of this code itself;
  never those of its subcodes), creation and last modification time and author (id and display name).

**Plain text** (``.txt``, LF): labelled lines, indented two spaces per hierarchy level. A name or description that
spans lines, starts or ends with white space, or is empty is written between two delimiter lines
(``----- INICIO DEL CONTENIDO{tag} -----`` / ``----- FIN DEL CONTENIDO{tag} -----``, ``tag`` chosen so neither line
occurs in any exported text, as in the coded-quotation export); the content is everything between the two lines minus
the one LF the export adds before the end line.

**Markdown** (``.md``, LF): one heading per code, ``C\u00f3digo {N\u00famero} (nivel {n})``, at heading level
``min(2 + level, 6)``; headings never contain user text. Names and single-line descriptions are written inline with
Markdown punctuation backslash-escaped; any other value goes in a fenced code block longer than any backtick run inside
it (the block adds one LF).

**CSV** (``.csv``, RFC 4180): header ``CODEBOOK_COLUMNS``, one row per code in the order above, every field quoted,
quotes doubled, CRLF record ends, line breaks inside a field kept as stored. ``codigo_superior_id`` lets the hierarchy
be rebuilt. **Formula protection** (a mitigation, not a guarantee for every spreadsheet program or for files saved
again from one): a cell of a user-text column (``CODEBOOK_PROTECTED_COLUMNS``) starting with ``= + - @``, TAB or CR
gets one leading apostrophe, and ``celdas_protegidas`` names those columns; removing that one apostrophe gives the
stored text. The stored codebook is never changed.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Final

from aspicioqda.app.exports import CodebookExport, ExportCode, codebook_export, write_export
from aspicioqda.app.session import ProjectSession
from aspicioqda.domain.errors import ErrorCode, ValidationError
from aspicioqda.domain.ids import CodeId
from aspicioqda.interchange.coded_quotations import (
    FORMULA_GUARD,
    FORMULA_STARTS,
    ExportFormat,
    Rendered,
    csv_field,
    md_fence,
    md_inline,
    needs_block,
    text_delimiters,
)
from aspicioqda.interchange.xlsx_writer import (
    CellScalar,
    XlsxWorkbookResult,
    finalize_workbook_with_summary,
    prepare_tabular_sheet,
)

CODEBOOK_FORMAT_VERSION: Final = 1
#: Written for an empty description; a description with exactly this text is written in a delimited block instead.
NO_DESCRIPTION: Final = "(sin descripci\u00f3n)"
NOT_REFI: Final = (
    "Es una exportaci\u00f3n propia de AspicioQDA para leer y revisar el libro de c\u00f3digos; no es un paquete de "
    "intercambio REFI-QDA (.qdc)."
)
CODEBOOK_PRIVACY: Final = (
    "Este archivo contiene el libro de c\u00f3digos del proyecto (nombres, descripciones y autor\u00eda). "
    "Gu\u00e1rdelo y comp\u00e1rtalo con la misma protecci\u00f3n que el proyecto."
)
DIRECT_NOTE: Final = (
    "\u00abCodificaciones directas\u00bb cuenta las citas a las que se aplic\u00f3 ese mismo c\u00f3digo; no incluye "
    "las de sus subc\u00f3digos."
)
ORDER_NOTE: Final = (
    "Los c\u00f3digos aparecen en orden jer\u00e1rquico: cada c\u00f3digo va seguido de sus subc\u00f3digos; los "
    "c\u00f3digos del mismo nivel se ordenan por nombre (puntos de c\u00f3digo Unicode) y despu\u00e9s por "
    "identificador."
)


@dataclass(frozen=True, slots=True)
class CodebookSummary:
    """A published codebook export (content-free: counts, size and digest)."""

    export_format: ExportFormat
    codes: int
    root_codes: int
    non_codable: int
    direct_codings: int
    protected_cells: int
    size: int
    sha256: str
    truncated_cells: int = 0


@dataclass(frozen=True, slots=True)
class EmptyCodebook:
    """The project has no codes: nothing was written."""

    export_format: ExportFormat


type CodebookOutcome = CodebookSummary | EmptyCodebook


def _yes_no(value: bool) -> str:
    return "s\u00ed" if value else "no"


def _codable(code: ExportCode) -> str:
    return "s\u00ed" if code.is_codable else "no (categor\u00eda: no se aplica a citas)"


def _parent(code: ExportCode, numbers: dict[CodeId, str]) -> str:
    if code.parent_id is None:
        return "ninguno (c\u00f3digo ra\u00edz)"
    return f"{code.parent_id} (c\u00f3digo {numbers[code.parent_id]})"


def _summary(export: CodebookExport) -> list[tuple[str, str]]:
    return [
        ("C\u00f3digos", str(len(export.codes))),
        ("C\u00f3digos ra\u00edz", str(export.root_count)),
        ("Categor\u00edas que no se aplican a citas", str(export.non_codable_count)),
        ("Codificaciones directas en total", str(export.direct_coding_count)),
    ]


# --- plain text ------------------------------------------------------------------------------------------------------

_RULE: Final = "=" * 72


def _texts(export: CodebookExport) -> list[str]:
    texts = [export.project_name, export.project_description]
    for c in export.codes:
        texts += [c.name, c.description, c.created_by_name, c.modified_by_name]
    return texts


def render_codebook_text(export: CodebookExport) -> Rendered:
    start, end = text_delimiters(_texts(export))
    numbers = {c.code_id: c.number for c in export.codes}
    lines = [
        "LIBRO DE C\u00d3DIGOS",
        f"Generado por AspicioQDA: libro de c\u00f3digos, versi\u00f3n {CODEBOOK_FORMAT_VERSION} "
        "(texto UTF-8; saltos de l\u00ednea LF).",
        NOT_REFI,
        "",
        f"AVISO DE PRIVACIDAD: {CODEBOOK_PRIVACY}",
        "",
        "C\u00d3MO LEER ESTE ARCHIVO",
        f"  {ORDER_NOTE}",
        "  Cada nivel de la jerarqu\u00eda se sangra dos espacios m\u00e1s.",
        f"  {DIRECT_NOTE}",
        "  Los nombres y descripciones que ocupan varias l\u00edneas, empiezan o terminan con espacios o est\u00e1n "
        "vac\u00edos",
        "  se escriben sin cambios entre estas dos l\u00edneas delimitadoras:",
        f"    {start}",
        f"    {end}",
        "  El contenido es todo lo que hay entre ambas; la exportaci\u00f3n a\u00f1ade un \u00fanico salto de "
        "l\u00ednea antes de la",
        "  l\u00ednea final, que no forma parte del contenido.",
        "",
        _RULE,
        "PROYECTO",
        _RULE,
    ]

    def field(indent: str, label: str, value: str, *, force_block: bool = False) -> None:
        if force_block or needs_block(value):
            lines.extend([f"{indent}{label} (contenido delimitado a continuaci\u00f3n):", start, value, end])
        else:
            lines.append(f"{indent}{label}: {value}")

    field("  ", "Nombre", export.project_name)
    lines.append(f"  Identificador: {export.project_id}")
    if export.project_description:
        field("  ", "Descripci\u00f3n", export.project_description)
    lines += [f"  {label}: {value}" for label, value in _summary(export)]
    lines += ["", _RULE, "C\u00d3DIGOS", _RULE]
    for c in export.codes:
        indent = "  " * c.depth
        inner = indent + "  "
        lines += ["", f"{indent}C\u00d3DIGO {c.number} (nivel {c.depth + 1})"]
        field(inner, "Nombre", c.name)
        lines += [
            f"{inner}Identificador: {c.code_id}",
            f"{inner}C\u00f3digo superior: {_parent(c, numbers)}",
            f"{inner}Se puede aplicar a citas: {_codable(c)}",
            f"{inner}Color: {c.color or 'sin color'}",
            f"{inner}Subc\u00f3digos directos: {c.child_count}",
            f"{inner}Codificaciones directas: {c.direct_codings}",
            f"{inner}Creado: {c.created_at} (autor\u00eda {c.created_by})",
        ]
        field(inner, "Autor\u00eda de la creaci\u00f3n", c.created_by_name)
        lines.append(f"{inner}Modificado: {c.modified_at} (autor\u00eda {c.modified_by})")
        field(inner, "Autor\u00eda de la modificaci\u00f3n", c.modified_by_name)
        if c.description:
            field(inner, "Descripci\u00f3n", c.description, force_block=c.description == NO_DESCRIPTION)
        else:
            lines.append(f"{inner}Descripci\u00f3n: {NO_DESCRIPTION}")
    return Rendered("\n".join(lines) + "\n")


# --- Markdown --------------------------------------------------------------------------------------------------------


def render_codebook_markdown(export: CodebookExport) -> Rendered:
    numbers = {c.code_id: c.number for c in export.codes}
    lines: list[str] = []
    blocks: list[tuple[str, str]] = []

    def value(text: str, label: str, *, force_block: bool = False) -> str:
        if force_block or needs_block(text):
            blocks.append((label, text))
            return f"v\u00e9ase el bloque \u00ab{label}\u00bb a continuaci\u00f3n"
        return md_inline(text)

    def flush() -> None:
        for label, text in blocks:
            lines.extend(["", f"{label}:", "", md_fence(text)])
        blocks.clear()

    lines += [
        "# Libro de c\u00f3digos",
        "",
        f"Generado por AspicioQDA: libro de c\u00f3digos, versi\u00f3n {CODEBOOK_FORMAT_VERSION}. {NOT_REFI}",
        "",
        f"> **Aviso de privacidad:** {CODEBOOK_PRIVACY}",
        "",
        "## Proyecto",
        "",
        f"- Nombre: {value(export.project_name, 'Nombre del proyecto')}",
        f"- Identificador: `{export.project_id}`",
    ]
    if export.project_description:
        lines.append(f"- Descripci\u00f3n: {value(export.project_description, 'Descripci\u00f3n del proyecto')}")
    lines += [f"- {label}: {count}" for label, count in _summary(export)]
    flush()
    lines += [
        "",
        "## C\u00f3mo leer este archivo",
        "",
        f"- {ORDER_NOTE} El nivel aparece en el t\u00edtulo de cada c\u00f3digo.",
        f"- {DIRECT_NOTE}",
        "- Los nombres y descripciones de una sola l\u00ednea se escriben con los signos de puntuaci\u00f3n "
        "de Markdown escapados; los dem\u00e1s, en bloques de c\u00f3digo delimitados que se reproducen "
        "exactamente (la exportaci\u00f3n a\u00f1ade un \u00fanico salto de l\u00ednea al final del bloque).",
        "",
        "## C\u00f3digos",
    ]
    for c in export.codes:
        lines += [
            "",
            f"{'#' * min(3 + c.depth, 6)} C\u00f3digo {c.number} (nivel {c.depth + 1})",
            "",
            f"- Nombre: {value(c.name, f'Nombre del c\u00f3digo {c.number}')}",
            f"- Identificador: `{c.code_id}`",
            "- C\u00f3digo superior: "
            + (
                "ninguno (c\u00f3digo ra\u00edz)"
                if c.parent_id is None
                else f"`{c.parent_id}` (c\u00f3digo {numbers[c.parent_id]})"
            ),
            f"- Se puede aplicar a citas: {_codable(c)}",
            f"- Color: {f'`{c.color}`' if c.color else 'sin color'}",
            f"- Subc\u00f3digos directos: {c.child_count}",
            f"- Codificaciones directas: {c.direct_codings}",
            f"- Creado: {c.created_at}, por "
            f"{value(c.created_by_name, f'Autor\u00eda de la creaci\u00f3n del c\u00f3digo {c.number}')} "
            f"(`{c.created_by}`)",
            f"- Modificado: {c.modified_at}, por "
            f"{value(c.modified_by_name, f'Autor\u00eda de la modificaci\u00f3n del c\u00f3digo {c.number}')} "
            f"(`{c.modified_by}`)",
            "- Descripci\u00f3n: "
            + (
                value(
                    c.description,
                    f"Descripci\u00f3n del c\u00f3digo {c.number}",
                    force_block=c.description == NO_DESCRIPTION,
                )
                if c.description
                else NO_DESCRIPTION
            ),
        ]
        flush()
    return Rendered("\n".join(lines) + "\n")


# --- CSV -------------------------------------------------------------------------------------------------------------

CODEBOOK_COLUMNS: Final = (
    "codigo_id",
    "codigo_superior_id",
    "numero",
    "nivel",
    "codigo_nombre",
    "descripcion",
    "color",
    "aplicable",
    "subcodigos_directos",
    "codificaciones_directas",
    "creado_en",
    "creado_por_id",
    "creado_por_nombre",
    "modificado_en",
    "modificado_por_id",
    "modificado_por_nombre",
    "celdas_protegidas",
)
#: Columns holding user-entered text: the only cells that can start with a formula character.
CODEBOOK_PROTECTED_COLUMNS: Final = frozenset(
    {"codigo_nombre", "descripcion", "creado_por_nombre", "modificado_por_nombre"}
)


def render_codebook_csv(export: CodebookExport) -> Rendered:
    records = [",".join(csv_field(name) for name in CODEBOOK_COLUMNS)]
    protected_cells = 0
    for c in export.codes:
        raw = {
            "codigo_id": c.code_id,
            "codigo_superior_id": c.parent_id or "",
            "numero": c.number,
            "nivel": str(c.depth + 1),
            "codigo_nombre": c.name,
            "descripcion": c.description,
            "color": c.color or "",
            "aplicable": _yes_no(c.is_codable),
            "subcodigos_directos": str(c.child_count),
            "codificaciones_directas": str(c.direct_codings),
            "creado_en": c.created_at,
            "creado_por_id": c.created_by,
            "creado_por_nombre": c.created_by_name,
            "modificado_en": c.modified_at,
            "modificado_por_id": c.modified_by,
            "modificado_por_nombre": c.modified_by_name,
        }
        protected = [n for n in CODEBOOK_COLUMNS if n in CODEBOOK_PROTECTED_COLUMNS and raw[n][:1] in FORMULA_STARTS]
        for name in protected:
            raw[name] = FORMULA_GUARD + raw[name]
        raw["celdas_protegidas"] = ";".join(protected)
        protected_cells += len(protected)
        records.append(",".join(csv_field(raw[name]) for name in CODEBOOK_COLUMNS))
    return Rendered("".join(record + "\r\n" for record in records), protected_cells)


def render_codebook_xlsx(export: CodebookExport) -> XlsxWorkbookResult:
    """Render ``export`` as a deterministic OOXML ``.xlsx`` workbook (``Resumen`` + ``Libro de c\u00f3digos``)."""
    rows: list[dict[str, CellScalar]] = [
        {
            "codigo_id": c.code_id,
            "codigo_superior_id": c.parent_id or "",
            "numero": c.number,
            "nivel": c.depth + 1,
            "codigo_nombre": c.name,
            "descripcion": c.description,
            "color": c.color or "",
            "aplicable": _yes_no(c.is_codable),
            "subcodigos_directos": c.child_count,
            "codificaciones_directas": c.direct_codings,
            "creado_en": c.created_at,
            "creado_por_id": c.created_by,
            "creado_por_nombre": c.created_by_name,
            "modificado_en": c.modified_at,
            "modificado_por_id": c.modified_by,
            "modificado_por_nombre": c.modified_by_name,
        }
        for c in export.codes
    ]
    data_sheet = prepare_tabular_sheet(
        "Libro de c\u00f3digos",
        CODEBOOK_COLUMNS,
        rows,
        protected_columns=CODEBOOK_PROTECTED_COLUMNS,
        auto_filter=True,
        freeze_header=True,
    )
    summary_rows: list[tuple[str, CellScalar]] = [
        ("Formato", "Libro de c\u00f3digos (XLSX)"),
        ("Versi\u00f3n del formato", CODEBOOK_FORMAT_VERSION),
        ("Nota de formato", NOT_REFI),
        ("Aviso de privacidad", CODEBOOK_PRIVACY),
        ("Orden", ORDER_NOTE),
        ("Codificaciones directas", DIRECT_NOTE),
        ("Proyecto", export.project_name),
        ("Identificador del proyecto", export.project_id),
    ]
    if export.project_description:
        summary_rows.append(("Descripci\u00f3n del proyecto", export.project_description))
    summary_rows.extend(
        [
            ("C\u00f3digos", len(export.codes)),
            ("C\u00f3digos ra\u00edz", export.root_count),
            ("Categor\u00edas que no se aplican a citas", export.non_codable_count),
            ("Codificaciones directas en total", export.direct_coding_count),
        ]
    )
    return finalize_workbook_with_summary(summary_rows, (data_sheet,))


# --- service ---------------------------------------------------------------------------------------------------------

CODEBOOK_RENDERERS: Final = {
    ExportFormat.TEXT: render_codebook_text,
    ExportFormat.MARKDOWN: render_codebook_markdown,
    ExportFormat.CSV: render_codebook_csv,
}


def export_codebook(session: ProjectSession, target: Path, export_format: ExportFormat) -> CodebookOutcome:
    """Snapshot, render and publish the codebook (see the module docstring). Read-only for the project."""
    if target.suffix.lower() != f".{export_format.value}":
        raise ValidationError(ErrorCode.INVALID_FILE_NAME, detail={"reason": "export_suffix"})
    export = codebook_export(session)
    if not export.codes:
        return EmptyCodebook(export_format)
    if export_format is ExportFormat.XLSX:
        workbook = render_codebook_xlsx(export)
        published = write_export(session, target, workbook.data)
        return CodebookSummary(
            export_format,
            len(export.codes),
            export.root_count,
            export.non_codable_count,
            export.direct_coding_count,
            workbook.protected_cells,
            published.size,
            published.sha256,
            truncated_cells=workbook.truncated_cells,
        )
    rendered = CODEBOOK_RENDERERS[export_format](export)
    published = write_export(session, target, rendered.text.encode("utf-8"))
    return CodebookSummary(
        export_format,
        len(export.codes),
        export.root_count,
        export.non_codable_count,
        export.direct_coding_count,
        rendered.protected_cells,
        published.size,
        published.sha256,
    )
