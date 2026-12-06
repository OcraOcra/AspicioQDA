"""Analytic memos with linked evidence Markdown export, version 1 (Milestone A12 / A12.1; D5).

``export_memos_markdown(session, target, *, memo_id=None)`` takes one consistent read-only snapshot
(``app.memo_export.memo_export_snapshot``), renders deterministic UTF-8 (no BOM, LF) Markdown, and publishes it
atomically via ``app.exports.write_export`` (never overwriting an existing file and never writing into backup or
recovery folders).

When ``memo_id=None`` and the project has no memos, nothing is written and ``NothingToExportMemos`` is returned.
When ``memo_id`` is given and does not exist, ``ValidationError(REFERENCE_NOT_FOUND, entity=memo)`` is raised and
nothing is written.

Markdown guarantees:

- Headings never contain user text (``## Memo i de N``, ``### Texto del memo i``, ``### Evidencias vinculadas del
  memo i``).
- Every non-empty memo body is written inside a fenced code block (``md_fence``) longer than any backtick run inside
  it, with ``force_block=True`` semantics so even a literal ``"(sin texto)"`` body is distinguished unambiguously from
  an empty memo body.
- Linked evidence is rendered in strict order: **Documents -> Quotations -> Codes**.
- Every linked quotation reproduces its verified ``text_snapshot`` in a fenced code block clearly separated from its
  verified bounded surrounding context (``Contexto anterior`` / ``Contexto posterior``), labels historical revisions
  explicitly as ``Revisi\u00f3n anterior (n.\u00ba N)``, and reports ``no disponible`` / ``sin determinar`` when the
  segmentation budget is reached.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Final

from aspicioqda.app.exports import write_export
from aspicioqda.app.memo_export import (
    ExportMemo,
    ExportMemoQuotationLink,
    MemoExport,
    memo_export_snapshot,
)
from aspicioqda.app.session import ProjectSession
from aspicioqda.domain.errors import ErrorCode, ValidationError
from aspicioqda.domain.ids import MemoId
from aspicioqda.interchange.coded_quotations import (
    POSITION_NOTE,
    PRIVACY_NOTICE,
    MarkdownWriter,
    md_fence,
)
from aspicioqda.interchange.retrieval_export import PATH_SEPARATOR
from aspicioqda.text.context import SideStatus, SplitStatus

MEMO_FORMAT_VERSION: Final = 1
NO_MEMO_BODY: Final = "(sin texto)"

HISTORICAL_REVISION_NOTE: Final = (
    "Las citas vinculadas a una revisi\u00f3n hist\u00f3rica se se\u00f1alan expl\u00edcitamente como "
    "\u00abRevisi\u00f3n anterior (n.\u00ba N)\u00bb y conservan su texto y contexto sobre su propia revisi\u00f3n "
    "inmutable, sin reanclarlas."
)
CONTEXT_NOTE: Final = (
    "El contexto anterior y posterior de cada cita vinculada se muestra separado del texto literal de la cita. Si el "
    "l\u00edmite de segmentaci\u00f3n de grafemas impide determinar un borde o si un extremo divide un grafema, se "
    "indica honestamente como \u00abno disponible\u00bb o \u00absin determinar\u00bb."
)
_SPLIT_LABELS: Final = {
    SplitStatus.NOT_SPLIT: "no divide grafema",
    SplitStatus.SPLIT: "divide grafema",
    SplitStatus.UNDETERMINED: "sin determinar",
}


@dataclass(frozen=True, slots=True)
class MemoExportSummary:
    """A published memo Markdown export (content-free: counts, size and digest)."""

    memos: int
    project_memos: int
    linked_memos: int
    document_links: int
    quotation_links: int
    code_links: int
    size: int
    sha256: str


@dataclass(frozen=True, slots=True)
class NothingToExportMemos:
    """The project has no memos to export: nothing was written."""

    memos: int = 0


type MemoExportOutcome = MemoExportSummary | NothingToExportMemos


def _summary_lines(export: MemoExport) -> list[tuple[str, str]]:
    return [
        ("Alcance", "Memo individual" if export.single_memo else "Todos los memos del proyecto"),
        ("Memos exportados", str(export.memo_count)),
        ("Memos de proyecto (sin v\u00ednculos)", str(export.project_memo_count)),
        ("Memos vinculados", str(export.linked_memo_count)),
        ("V\u00ednculos a documentos", str(export.document_link_count)),
        ("V\u00ednculos a citas", str(export.quotation_link_count)),
        ("V\u00ednculos a c\u00f3digos", str(export.code_link_count)),
    ]


def _revision_status(q: ExportMemoQuotationLink) -> str:
    if q.is_current_revision:
        return f"Revisi\u00f3n actual (n.\u00ba {q.revision_seq})"
    return f"Revisi\u00f3n anterior (n.\u00ba {q.revision_seq})"


def _render_memo(w: MarkdownWriter, memo: ExportMemo, index: int, total: int) -> None:
    classification = "Memo de proyecto" if memo.is_project_memo else "Memo vinculado"
    w.lines += [
        "",
        f"## Memo {index} de {total}",
        "",
        f"- T\u00edtulo: {w.value(memo.title, f'T\u00edtulo del memo {index}')}",
        f"- Identificador: `{memo.memo_id}`",
        f"- Clasificaci\u00f3n: {classification}",
        f"- Creado: {memo.created_at}, por "
        f"{w.value(memo.created_by_name, f'Autor\u00eda de creaci\u00f3n del memo {index}')} (`{memo.created_by}`)",
        f"- Modificado: {memo.modified_at}, por "
        f"{w.value(memo.modified_by_name, f'Autor\u00eda de modificaci\u00f3n del memo {index}')} "
        f"(`{memo.modified_by}`)",
    ]
    w.flush_blocks()

    w.lines += ["", f"### Texto del memo {index}", ""]
    if not memo.body:
        w.lines.append(NO_MEMO_BODY)
    else:
        # Always fenced (force_block=True semantics): keeps verbatim text and distinguishes literal "(sin texto)".
        w.lines.append(md_fence(memo.body))

    w.lines += ["", f"### Evidencias vinculadas del memo {index}"]
    if memo.is_project_memo:
        w.lines += ["", "Sin evidencias vinculadas (memo de proyecto)."]
        return

    # 1. Documents
    if memo.documents:
        w.lines += ["", f"#### Documentos vinculados ({len(memo.documents)})", ""]
        for d_idx, doc in enumerate(memo.documents, start=1):
            label = f"{index}.{d_idx}"
            w.lines.append(
                f"{d_idx}. {w.value(doc.document_name, f'Nombre del documento vinculado {label}')} "
                f"(documento `{doc.document_id}`; revisi\u00f3n actual `{doc.current_revision_id}`, "
                f"n.\u00ba {doc.current_revision_seq}, SHA-256 `{doc.current_revision_text_sha256}`; "
                f"vinculado {doc.linked_at} por "
                f"{w.value(doc.linked_by_name, f'Autor\u00eda del v\u00ednculo de documento {label}')} "
                f"(`{doc.linked_by}`))"
            )
        w.flush_blocks()

    # 2. Quotations
    if memo.quotations:
        w.lines += ["", f"#### Citas vinculadas ({len(memo.quotations)})"]
        for q_idx, q in enumerate(memo.quotations, start=1):
            label = f"{index}.{q_idx}"
            length_cp = q.end - q.start
            w.lines += [
                "",
                f"##### Cita vinculada {label}",
                "",
                f"- Documento: {w.value(q.document_name, f'Nombre del documento de la cita {label}')} "
                f"(`{q.document_id}`)",
                f"- Identificador de la cita: `{q.quotation_id}`",
                f"- Revisi\u00f3n: `{q.revision_id}` \u2014 {_revision_status(q)}; SHA-256 del texto "
                f"`{q.revision_text_sha256}`",
                f"- Posici\u00f3n: inicio {q.start}, fin {q.end} ({length_cp} puntos de c\u00f3digo)",
                f"- Bordes de grafema: inicio {_SPLIT_LABELS[q.start_split]}; fin {_SPLIT_LABELS[q.end_split]}",
                f"- Creada: {q.created_at}, por "
                f"{w.value(q.created_by_name, f'Autor\u00eda de la cita {label}')} (`{q.created_by}`)",
                f"- Vinculada al memo: {q.linked_at}, por "
                f"{w.value(q.linked_by_name, f'Autor\u00eda del v\u00ednculo de cita {label}')} (`{q.linked_by}`)",
            ]
            if q.codings:
                w.lines.append(f"- C\u00f3digos aplicados ({len(q.codings)}):")
                for c_idx, c in enumerate(q.codings, start=1):
                    c_label = f"{label}.{c_idx}"
                    w.lines.append(
                        f"  {c_idx}. {w.value(c.code_name, f'Nombre del c\u00f3digo {c_label}')} "
                        f"(c\u00f3digo `{c.code_id}`; codificaci\u00f3n `{c.coding_id}`, aplicada {c.created_at} por "
                        f"{w.value(c.created_by_name, f'Autor\u00eda de la codificaci\u00f3n {c_label}')} "
                        f"(`{c.created_by}`))"
                    )
            else:
                w.lines.append("- C\u00f3digos aplicados: ninguno")
            w.flush_blocks()

            if q.comment:
                w.lines += ["", f"Comentario de la cita vinculada {label}:", "", md_fence(q.comment)]

            w.lines += ["", f"Texto de la cita vinculada {label}:", "", md_fence(q.text_snapshot)]

            if q.before.status is SideStatus.UNAVAILABLE:
                w.lines += [
                    "",
                    f"Contexto anterior de la cita vinculada {label}: no disponible "
                    "(l\u00edmite de segmentaci\u00f3n alcanzado).",
                ]
            elif not q.before.text:
                w.lines += ["", f"Contexto anterior de la cita vinculada {label}: (inicio del documento)."]
            else:
                w.lines += ["", f"Contexto anterior de la cita vinculada {label}:", "", md_fence(q.before.text)]

            if q.after.status is SideStatus.UNAVAILABLE:
                w.lines += [
                    "",
                    f"Contexto posterior de la cita vinculada {label}: no disponible "
                    "(l\u00edmite de segmentaci\u00f3n alcanzado).",
                ]
            elif not q.after.text:
                w.lines += ["", f"Contexto posterior de la cita vinculada {label}: (final del documento)."]
            else:
                w.lines += ["", f"Contexto posterior de la cita vinculada {label}:", "", md_fence(q.after.text)]

    # 3. Codes
    if memo.codes:
        w.lines += ["", f"#### C\u00f3digos vinculados ({len(memo.codes)})", ""]
        for c_idx, code in enumerate(memo.codes, start=1):
            label = f"{index}.{c_idx}"
            path_rendered = PATH_SEPARATOR.join(
                w.value(part, f"Ruta del c\u00f3digo vinculado {label}, nivel {lvl}")
                for lvl, part in enumerate(code.path)
            )
            codable = "s\u00ed" if code.is_codable else "no (categor\u00eda: no se aplica a citas)"
            color = f"`{code.color}`" if code.color else "sin color"
            w.lines.append(
                f"{c_idx}. {path_rendered} (c\u00f3digo `{code.code_id}`; color {color}; aplicable: {codable}; "
                f"vinculado {code.linked_at} por "
                f"{w.value(code.linked_by_name, f'Autor\u00eda del v\u00ednculo de c\u00f3digo {label}')} "
                f"(`{code.linked_by}`))"
            )
        w.flush_blocks()


def render_memos_markdown(export: MemoExport) -> str:
    """Render ``export`` as deterministic UTF-8 Markdown with LF line endings."""
    w = MarkdownWriter()
    w.lines += [
        "# Exportaci\u00f3n de memos",
        "",
        f"Generado por AspicioQDA: exportaci\u00f3n de memos, versi\u00f3n {MEMO_FORMAT_VERSION}.",
        "",
        f"> **Aviso de privacidad:** {PRIVACY_NOTICE}",
        "",
        "## Proyecto",
        "",
        f"- Nombre: {w.value(export.project_name, 'Nombre del proyecto')}",
        f"- Identificador: `{export.project_id}`",
    ]
    if export.project_description:
        w.lines.append(f"- Descripci\u00f3n: {w.value(export.project_description, 'Descripci\u00f3n del proyecto')}")
    w.lines += [f"- {label}: {value}" for label, value in _summary_lines(export)]
    w.flush_blocks()
    w.lines += [
        "",
        "## C\u00f3mo leer este archivo",
        "",
        f"- {POSITION_NOTE}",
        "- El texto de cada memo, cada cita y cada bloque de contexto se escribe en un bloque de c\u00f3digo "
        "delimitado y se reproduce exactamente como est\u00e1 guardado; su sintaxis Markdown no se interpreta. "
        "La exportaci\u00f3n a\u00f1ade un \u00fanico salto de l\u00ednea al final del bloque, que no forma parte "
        "del contenido.",
        f"- {HISTORICAL_REVISION_NOTE}",
        f"- {CONTEXT_NOTE}",
    ]
    total = len(export.memos)
    for index, memo in enumerate(export.memos, start=1):
        _render_memo(w, memo, index, total)
    return "\n".join(w.lines) + "\n"


def export_memos_markdown(session: ProjectSession, target: Path, *, memo_id: MemoId | None = None) -> MemoExportOutcome:
    """Snapshot, render and publish memos with linked evidence as Markdown (read-only for the project)."""
    if target.suffix.lower() != ".md":
        raise ValidationError(ErrorCode.INVALID_FILE_NAME, detail={"reason": "export_suffix"})
    snapshot = memo_export_snapshot(session, memo_id=memo_id)
    if not snapshot.memos:
        return NothingToExportMemos()
    rendered = render_memos_markdown(snapshot)
    published = write_export(session, target, rendered.encode("utf-8"))
    return MemoExportSummary(
        memos=snapshot.memo_count,
        project_memos=snapshot.project_memo_count,
        linked_memos=snapshot.linked_memo_count,
        document_links=snapshot.document_link_count,
        quotation_links=snapshot.quotation_link_count,
        code_links=snapshot.code_link_count,
        size=published.size,
        sha256=published.sha256,
    )
