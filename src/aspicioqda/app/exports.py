"""Read-only export snapshot of coded quotations, and export-file publication (Stage 5.5).

``coding_export(session)`` reads **everything an export needs in one read transaction** (``BEGIN DEFERRED`` ...
``ROLLBACK`` under ``query_only``; the project uses the rollback journal, so the shared lock taken by the first read
is held until the end and no write can commit in between). The result is one consistent committed state; no export
ever combines separately run queries.

What is exported: every **coding** (one code applied to one quotation) as its own record, grouped by document and
quotation. Quotations without codes are not exported (they are counted). Each record carries what the schema stores,
nothing invented:

- document: id, name; the quotation's revision: id, sequence number, SHA-256 of its canonical text;
- quotation: id, ``[start, end)`` in code points (0-based, end exclusive, ADR-002), the **stored** ``text_snapshot``
  exactly as stored, comment, creation time and author (id and display name);
- code: id, name; coding: id, creation time and author (id and display name).

Before anything is returned, each quotation's snapshot is compared with its revision's canonical text at
``[start, end)`` and the anchor's text hash with the revision's: a difference is an ``IntegrityError``
(``SNAPSHOT_MISMATCH``/``REVISION_MISMATCH``) and nothing is exported. Text is never normalized, re-anchored or
rewritten.

Order (deterministic): documents in creation order (then id), as the window lists them; quotations by start, end,
id; codings by code name (code-point order), code id, coding id.

``codebook_export(session)`` (Stage 5.9) reads the whole codebook the same way: every code with its metadata,
hierarchy position and direct coding count, in one read transaction (see its docstring).

``write_export(session, target, data)`` publishes the bytes through ``storage.export_file`` (new file only, never
replacing; never inside the project's backup or recovery folders).
"""

from dataclasses import dataclass
from pathlib import Path

from aspicioqda.app.session import ProjectSession, session_project_path, session_store
from aspicioqda.domain.errors import ErrorCode, IntegrityError
from aspicioqda.domain.ids import AuthorId, CodeId, CodingId, DocumentId, ProjectId, QuotationId, RevisionId
from aspicioqda.domain.offsets import CodePoint
from aspicioqda.domain.records import SourceRevision
from aspicioqda.storage import repo
from aspicioqda.storage.export_file import PublishedFile, publish_export_file


@dataclass(frozen=True, slots=True)
class ExportCoding:
    coding_id: CodingId
    code_id: CodeId
    code_name: str
    created_at: str
    created_by: AuthorId
    created_by_name: str


@dataclass(frozen=True, slots=True)
class ExportQuotation:
    quotation_id: QuotationId
    revision_id: RevisionId
    revision_seq: int
    revision_text_sha256: str
    start: CodePoint
    end: CodePoint
    text_snapshot: str
    comment: str
    created_at: str
    created_by: AuthorId
    created_by_name: str
    codings: tuple[ExportCoding, ...]


@dataclass(frozen=True, slots=True)
class ExportDocument:
    document_id: DocumentId
    name: str
    quotations: tuple[ExportQuotation, ...]


@dataclass(frozen=True, slots=True)
class CodingExport:
    """One consistent snapshot of the project's codings (see the module docstring)."""

    project_id: ProjectId
    project_name: str
    project_description: str
    document_count: int  # all documents of the project
    quotation_count: int  # all quotations, coded or not
    documents: tuple[ExportDocument, ...]  # only documents with coded quotations

    @property
    def coded_quotation_count(self) -> int:
        return sum(len(d.quotations) for d in self.documents)

    @property
    def coding_count(self) -> int:
        return sum(len(q.codings) for d in self.documents for q in d.quotations)


def coding_export(session: ProjectSession) -> CodingExport:
    """Every coding of the project, from one read transaction (see the module docstring)."""
    store, _author = session_store(session)
    with store.read() as read:
        project = repo.get_project_info(read)
        authors = {a.id: a.display_name for a in repo.list_authors(read)}
        codes = {c.id: c for c in repo.list_codes(read)}
        revisions: dict[RevisionId, SourceRevision] = {}
        documents: list[ExportDocument] = []
        document_count = quotation_count = 0
        for document in repo.list_documents(read):
            document_count += 1
            codings_by_quotation: dict[QuotationId, list[ExportCoding]] = {}
            for coding in repo.list_codings_for_document(read, document.id):
                code = codes[coding.code_id]
                codings_by_quotation.setdefault(coding.quotation_id, []).append(
                    ExportCoding(
                        coding.id, code.id, code.name, coding.created_at, coding.created_by, authors[coding.created_by]
                    )
                )
            quotations: list[ExportQuotation] = []
            for quotation in repo.list_quotations(read, document.id):
                quotation_count += 1
                codings = codings_by_quotation.get(quotation.id)
                if not codings:
                    continue
                anchor = quotation.anchor
                revision = revisions.get(anchor.revision_id)
                if revision is None:
                    revision = repo.get_revision(read, anchor.revision_id)
                    if revision is None:  # pragma: no cover - a foreign key guarantees the revision
                        raise IntegrityError(ErrorCode.REFERENCE_NOT_FOUND, entity_ids=(quotation.id,))
                    revisions[anchor.revision_id] = revision
                if revision.text_sha256 != anchor.text_sha256:
                    raise IntegrityError(ErrorCode.REVISION_MISMATCH, entity_ids=(quotation.id,))
                if revision.text[anchor.start : anchor.end] != quotation.text_snapshot:
                    raise IntegrityError(ErrorCode.SNAPSHOT_MISMATCH, entity_ids=(quotation.id,))
                codings.sort(key=lambda c: (c.code_name, c.code_id, c.coding_id))
                quotations.append(
                    ExportQuotation(
                        quotation.id,
                        revision.id,
                        revision.seq,
                        revision.text_sha256,
                        anchor.start,
                        anchor.end,
                        quotation.text_snapshot,
                        quotation.comment,
                        quotation.created_at,
                        quotation.created_by,
                        authors[quotation.created_by],
                        tuple(codings),
                    )
                )
            if quotations:
                documents.append(ExportDocument(document.id, document.name, tuple(quotations)))
    return CodingExport(
        project.id, project.name, project.description, document_count, quotation_count, tuple(documents)
    )


# --- codebook (Stage 5.9) ------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ExportCode:
    """One code of the codebook, as stored, with its place in the hierarchy and its direct coding count."""

    code_id: CodeId
    parent_id: CodeId | None
    number: str  #: hierarchical position, e.g. "2.1" (the first child of the second root)
    depth: int  #: 0 for root codes
    name: str
    description: str
    color: str | None
    is_codable: bool
    child_count: int  #: direct subcodes
    direct_codings: int  #: codings that apply this code itself; never those of its subcodes
    created_at: str
    created_by: AuthorId
    created_by_name: str
    modified_at: str
    modified_by: AuthorId
    modified_by_name: str


@dataclass(frozen=True, slots=True)
class CodebookExport:
    """One consistent snapshot of the whole codebook, in hierarchy order (see ``codebook_export``)."""

    project_id: ProjectId
    project_name: str
    project_description: str
    codes: tuple[ExportCode, ...]

    @property
    def root_count(self) -> int:
        return sum(1 for c in self.codes if c.parent_id is None)

    @property
    def non_codable_count(self) -> int:
        return sum(1 for c in self.codes if not c.is_codable)

    @property
    def direct_coding_count(self) -> int:
        return sum(c.direct_codings for c in self.codes)


def codebook_export(session: ProjectSession) -> CodebookExport:
    """Every code with its metadata, from one read transaction (Stage 5.9).

    All codes are included: categories that cannot be applied and codes without codings too. Order: pre-order (a
    code, then its subcodes); siblings by exact code-point name, then id, as ``queries.code_hierarchy``. Codability is
    exported as stored, never inferred from children. ``direct_codings`` counts only the codings of the code itself.
    A parent that does not exist or a cycle (codes unreachable from the roots) is an ``IntegrityError``
    (``INVALID_STORED_RECORD``, ``reason=code_hierarchy``): nothing is exported, nothing is repaired or flattened.
    """
    store, _author = session_store(session)
    with store.read() as read:
        project = repo.get_project_info(read)
        authors = {a.id: a.display_name for a in repo.list_authors(read)}
        codes = repo.list_codes(read)
        counts = repo.coding_counts(read)
    by_id = {c.id: c for c in codes}
    children: dict[CodeId | None, list[CodeId]] = {}
    for code in sorted(codes, key=lambda c: (c.name, c.id)):
        if code.parent_id is not None and code.parent_id not in by_id:
            raise IntegrityError(
                ErrorCode.INVALID_STORED_RECORD,
                entity_ids=(code.id,),
                detail={"entity": "code", "reason": "code_hierarchy"},
            )
        children.setdefault(code.parent_id, []).append(code.id)
    ordered: list[ExportCode] = []

    def visit(parent: CodeId | None, prefix: str, depth: int) -> None:
        for index, code_id in enumerate(children.get(parent, []), start=1):
            code = by_id[code_id]
            number = f"{prefix}{index}"
            ordered.append(
                ExportCode(
                    code.id,
                    code.parent_id,
                    number,
                    depth,
                    code.name,
                    code.description,
                    code.color,
                    code.is_codable,
                    len(children.get(code.id, [])),
                    counts.get(code.id, 0),
                    code.created_at,
                    code.created_by,
                    authors[code.created_by],
                    code.modified_at,
                    code.modified_by,
                    authors[code.modified_by],
                )
            )
            visit(code.id, f"{number}.", depth + 1)

    visit(None, "", 0)
    if len(ordered) != len(codes):  # some codes are not reachable from a root: a cycle
        unreachable = sorted(set(by_id) - {c.code_id for c in ordered})
        raise IntegrityError(
            ErrorCode.INVALID_STORED_RECORD,
            entity_ids=tuple(unreachable[:20]),
            detail={"entity": "code", "reason": "code_hierarchy"},
        )
    return CodebookExport(project.id, project.name, project.description, tuple(ordered))


def write_export(session: ProjectSession, target: Path, data: bytes) -> PublishedFile:
    """Publish ``data`` as a new file at ``target`` (never replacing; see ``storage.export_file``)."""
    return publish_export_file(target, data, project_path=session_project_path(session))
