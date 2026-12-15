"""Application commands: each validates its input, then writes in exactly one transaction (ARCHITECTURE §3; Stage 5.1).

All writes go through ``storage.repo``, which re-checks every reference, digest and range inside the transaction.
Errors are typed (``ValidationError``, ``UnsupportedContent``, ``StorageError``...) and content-free: they carry codes,
offsets, sizes and limits, never text, names or paths. A failed command leaves no partial state.

- ``import_text_document``: ``.txt`` and ``.md`` as plain text (UNICODE_CONTRACT §2): strict UTF-8 and the ADR-003
  canonicalization within ``PRODUCT_TEXT_LIMITS`` (8 MiB raw, 4,000,000 code points; provisional) or stricter caller
  limits, never looser ones; oversized input is refused, never truncated. The original bytes and their
  SHA-256 are kept; the document and its first, immutable revision are inserted together. The input is checked first,
  then the **mandatory** pre-import backup (ADR-004 D8-1/D8-3) is reused or created; if that fails, nothing is
  written. The report states what canonicalization changed (BOM, line endings) and the informational ``nfc_stable``.
- ``create_quotation``: against the document's current revision, ``[start, end)`` in code points exactly as given.
  The snapshot is the stored slice. Ranges that split a grapheme cluster are stored unchanged and reported.
- ``create_code`` / ``apply_code``: the repository's hierarchy, sibling-name, codable and duplicate rules apply.
- ``remove_coding``: unlinks one code from one quotation (one coding row) after the mandatory pre-change backup
  (ADR-004, destructive commands; Stage 5.7). The quotation and the code are kept.
- ``edit_code`` / ``move_code``: change one code's name, description, colour or parent (Stage 5.8) after the same
  pre-change backup; ids, ``is_codable``, creation metadata and every coding are kept.
- ``delete_document`` / ``delete_quotation`` / ``delete_code`` (Tier A A5/A6): exact impact preview queries and explicit
  confirmation-checked deletions after the mandatory pre-destructive backup; cascade/unlink effects match DATA_MODEL
  section 4, each in one transaction and with explicit result counts. Memos are never deleted by them.
"""

from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Final

from aspicioqda.app.queries import CodeNode, QuotationView
from aspicioqda.app.session import BackupOutcome, ProjectSession, session_store
from aspicioqda.domain.errors import ErrorCode, InternalError, StorageError, UnsupportedContent, ValidationError
from aspicioqda.domain.ids import AuthorId, CodeId, CodingId, DocumentId, QuotationId, RevisionId, new_id, parse_id
from aspicioqda.domain.memos import check_quotation_comment
from aspicioqda.domain.offsets import CodePoint, CpRange, InvalidRangeError
from aspicioqda.domain.records import (
    Author,
    Code,
    Coding,
    Document,
    EolStyle,
    Quotation,
    SourceFormat,
    SourceRevision,
    utc_now,
)
from aspicioqda.storage import repo
from aspicioqda.text.canonical import canonicalize
from aspicioqda.text.errors import InputTooLargeError, InvalidUtf8Error, NulCharacterError, UnsupportedTextError
from aspicioqda.text.graphemes import GraphemeBoundaries, SplitBoundary
from aspicioqda.text.limits import PRODUCT_TEXT_LIMITS, TextLimits, within_product_limits

_FORMATS: Final[dict[str, SourceFormat]] = {".txt": "txt", ".md": "md"}


@dataclass(frozen=True, slots=True)
class ImportReport:
    """What an import stored and what canonicalization changed (content-free)."""

    document_id: DocumentId
    revision_id: RevisionId
    source_format: SourceFormat
    original_size: int
    original_sha256: str
    text_sha256: str
    cp_length: int
    bom_removed: bool
    #: The canonical text itself starts with U+FEFF (two BOMs in the input; only one removed).
    leading_feff_risk: bool
    eol_style: EolStyle
    line_endings_normalized: bool
    nfc_stable: bool
    backup: BackupOutcome


@dataclass(frozen=True, slots=True)
class QuotationReport:
    """The stored quotation, and which of its ends (if any) split a grapheme cluster. The range is never snapped."""

    quotation_id: QuotationId
    document_id: DocumentId
    revision_id: RevisionId
    start: CodePoint
    end: CodePoint
    split_start: SplitBoundary | None
    split_end: SplitBoundary | None

    @property
    def splits_cluster(self) -> bool:
        return self.split_start is not None or self.split_end is not None


def _read_limited(source: Path, limit: int) -> bytes:
    """Read at most ``limit + 1`` bytes, so an oversized file is refused without reading it whole."""
    try:
        with open(source, "rb") as handle:
            return handle.read(limit + 1)
    except FileNotFoundError:
        raise StorageError(ErrorCode.NOT_FOUND, detail={"reason": "import_source"}) from None
    except PermissionError:
        raise StorageError(ErrorCode.ACCESS_DENIED, detail={"reason": "import_source"}) from None
    except IsADirectoryError:
        raise StorageError(ErrorCode.NOT_A_FILE, detail={"reason": "import_source"}) from None
    except OSError:
        raise StorageError(ErrorCode.IO_FAILURE, detail={"reason": "import_source"}) from None


def import_text_document(
    session: ProjectSession, source: Path, *, name: str | None = None, limits: TextLimits = PRODUCT_TEXT_LIMITS
) -> ImportReport:
    """Import one ``.txt`` or ``.md`` file as a new document (see the module docstring).

    ``limits`` defaults to the product limits; stricter limits are allowed, looser ones are a programming error
    (``InternalError(INTERNAL, reason=limits_exceed_product_defaults)``), so no caller bypasses them by accident.
    """
    store, author = session_store(session)
    if type(limits) is not TextLimits or not within_product_limits(limits):
        raise InternalError(ErrorCode.INTERNAL, detail={"reason": "limits_exceed_product_defaults"})
    source_format = _FORMATS.get(source.suffix.lower())
    if source_format is None:
        raise UnsupportedContent(ErrorCode.UNSUPPORTED_FILE_FORMAT, detail={"reason": "extension"})
    raw = _read_limited(source, limits.max_input_bytes)
    try:
        canonical = canonicalize(raw, limits)
    except InputTooLargeError as exc:
        unit = "code_points" if exc.unit == "code points" else "bytes"  # error details take identifier tokens only
        raise ValidationError(
            ErrorCode.VALUE_TOO_LARGE, detail={"unit": unit, "limit": exc.limit, "reason": "import_limit"}
        ) from None
    except InvalidUtf8Error as exc:
        raise UnsupportedContent(
            ErrorCode.UNSUPPORTED_FILE_FORMAT, detail={"reason": "invalid_utf8", "byte_offset": exc.byte_offset}
        ) from None
    except NulCharacterError as exc:
        raise UnsupportedContent(
            ErrorCode.UNSUPPORTED_FILE_FORMAT, detail={"reason": "nul_character", "byte_offset": exc.byte_offset}
        ) from None
    except UnsupportedTextError:
        raise UnsupportedContent(ErrorCode.UNSUPPORTED_FILE_FORMAT, detail={"reason": "text_unsupported"}) from None
    now = utc_now()
    document = Document(DocumentId(new_id()), name if name is not None else source.stem, "", now, author, now, author)
    revision = SourceRevision(
        id=RevisionId(new_id()),
        document_id=document.id,
        seq=1,
        original_bytes=raw,
        original_sha256=canonical.original_sha256,
        original_filename=source.name,
        source_format=source_format,
        extractor_version=None,
        encoding="utf-8",
        had_bom=canonical.had_bom,
        eol_style=canonical.eol_style,
        text=canonical.text,
        text_sha256=canonical.text_sha256,
        cp_length=canonical.cp_length,
        nfc_stable=canonical.nfc_stable,
        created_at=now,
    )
    backup = session.ensure_pre_import_backup()  # mandatory; raises before anything is written
    with store.transaction() as tx:
        repo.insert_document(tx, document, revision)
    return ImportReport(
        document.id,
        revision.id,
        source_format,
        len(raw),
        revision.original_sha256,
        revision.text_sha256,
        revision.cp_length,
        revision.had_bom,
        canonical.leading_feff_risk,
        revision.eol_style,
        revision.eol_style in {"CRLF", "CR", "mixed"},
        revision.nfc_stable,
        backup,
    )


def create_quotation(
    session: ProjectSession, document_id: DocumentId, start: int, end: int, *, comment: str = ""
) -> QuotationReport:
    """A quotation ``[start, end)`` (code points) on the document's current revision, stored exactly as given."""
    return _create_quotation(session, document_id, start, end, comment, expected=None)


def create_quotation_for_anchor(
    session: ProjectSession, document_id: DocumentId, anchor: CpRange, *, comment: str = ""
) -> QuotationReport:
    """For user-interface selections (Stage 5.3): ``anchor`` was built by ``text.positions.PositionMap`` for the
    displayed revision. It must belong to the document's current revision (same revision id and text hash);
    otherwise the selection is stale and is refused with ``REVISION_MISMATCH`` (``reason=stale_selection``)."""
    if type(anchor) is not CpRange:
        raise InternalError(ErrorCode.INTERNAL, detail={"reason": "not_an_anchor"})
    return _create_quotation(
        session, document_id, anchor.start, anchor.end, comment, expected=(anchor.revision_id, anchor.text_sha256)
    )


def _create_quotation(
    session: ProjectSession,
    document_id: DocumentId,
    start: int,
    end: int,
    comment: str,
    *,
    expected: tuple[RevisionId, str] | None,
) -> QuotationReport:
    store, author = session_store(session)
    now = utc_now()
    with store.transaction() as tx:
        revision = repo.get_current_revision(tx, document_id)
        if revision is None:
            raise ValidationError(
                ErrorCode.REFERENCE_NOT_FOUND, entity_ids=(document_id,), detail={"entity": "document"}
            )
        if expected is not None and expected != (revision.id, revision.text_sha256):
            raise ValidationError(
                ErrorCode.REVISION_MISMATCH, entity_ids=(document_id,), detail={"reason": "stale_selection"}
            )
        try:
            anchor = CpRange(revision.id, revision.text_sha256, CodePoint(start), CodePoint(end))
        except InvalidRangeError:
            raise ValidationError(ErrorCode.RANGE_OUT_OF_BOUNDS, detail={"start": start, "end": end}) from None
        if anchor.end > revision.cp_length:
            raise ValidationError(
                ErrorCode.RANGE_OUT_OF_BOUNDS, detail={"end": anchor.end, "cp_length": revision.cp_length}
            )
        quotation = Quotation(
            QuotationId(new_id()),
            document_id,
            anchor,
            revision.text[anchor.start : anchor.end],
            comment,
            now,
            author,
            now,
            author,
        )
        repo.insert_quotation(tx, quotation)
    split = GraphemeBoundaries(revision.text, revision.id).check_split(anchor)
    return QuotationReport(quotation.id, document_id, revision.id, anchor.start, anchor.end, split.start, split.end)


@dataclass(frozen=True, slots=True)
class QuotationCommentChange:
    """A quotation comment edit (content-free): whether anything changed and the backup used (if any)."""

    quotation_id: QuotationId
    changed: bool
    backup: BackupOutcome | None


def edit_quotation_comment(
    session: ProjectSession, quotation_id: QuotationId, *, expected: QuotationView, comment: str
) -> QuotationCommentChange:
    """Set or clear one quotation's comment (Stage A8.2); anchors, snapshots, revisions and codings stay untouched.

    ``comment`` is validated via ``check_quotation_comment`` and stored verbatim (zero trimming or Unicode
    normalization). ``expected`` is the caller's view of the quotation (id, document, anchor, snapshot, comment and,
    when set, ``modified_at``): a stale view is refused (``REFERENCE_NOT_FOUND``, ``entity=quotation``,
    ``reason=changed``) before any backup or write. A no-op writes nothing and takes no backup. Assigning a non-empty
    comment to a previously empty one is purely additive (no backup); overwriting or clearing a non-empty comment takes
    the mandatory pre-destructive backup first (``pre_change_backup`` on failure).
    """
    check_quotation_comment(comment)
    try:
        canonical = parse_id(quotation_id) if type(quotation_id) is str else None
    except ValueError:
        canonical = None
    if canonical is None or canonical != quotation_id:
        raise ValidationError(ErrorCode.CONSTRAINT_VIOLATION, detail={"field": "quotation_id", "reason": "id_format"})
    if type(expected) is not QuotationView:
        raise ValidationError(ErrorCode.CONSTRAINT_VIOLATION, detail={"field": "expected", "reason": "expected_type"})
    store, author = session_store(session)
    with store.read() as read:
        stored = repo.get_quotation(read, quotation_id)
        if stored is None or not _matches_quotation_view(stored, quotation_id, expected):
            raise ValidationError(
                ErrorCode.REFERENCE_NOT_FOUND,
                entity_ids=(quotation_id,),
                detail={"entity": "quotation", "reason": "changed"},
            )
        if stored.comment == comment:
            return QuotationCommentChange(quotation_id, False, None)
    backup: BackupOutcome | None = None
    if stored.comment != "":
        try:
            backup = session.ensure_pre_destructive_backup()
        except StorageError as exc:
            raise StorageError(exc.code, detail={"reason": "pre_change_backup"}) from None
    with store.transaction() as tx:
        repo.update_quotation_comment(
            tx,
            quotation_id,
            comment=comment,
            modified_at=utc_now(),
            modified_by=author,
            expected_modified_at=stored.modified_at,
        )
    return QuotationCommentChange(quotation_id, True, backup)


def _matches_quotation_view(stored: Quotation, quotation_id: QuotationId, expected: QuotationView) -> bool:
    anchor = stored.anchor
    if (
        expected.quotation_id != quotation_id
        or expected.document_id != stored.document_id
        or expected.revision_id != anchor.revision_id
        or expected.revision_text_sha256 != anchor.text_sha256
        or expected.start != anchor.start
        or expected.end != anchor.end
        or expected.text_snapshot != stored.text_snapshot
        or expected.comment != stored.comment
    ):
        return False
    return expected.modified_at == "" or expected.modified_at == stored.modified_at


def create_code(
    session: ProjectSession,
    name: str,
    *,
    parent_id: CodeId | None = None,
    color: str | None = None,
    description: str = "",
    is_codable: bool = True,
) -> CodeId:
    """A new code (optionally under ``parent_id``); sibling names are unique by exact code points."""
    store, author = session_store(session)
    now = utc_now()
    code = Code(CodeId(new_id()), parent_id, name, color, description, is_codable, now, author, now, author)
    with store.transaction() as tx:
        repo.insert_code(tx, code)
    return code.id


@dataclass(frozen=True, slots=True)
class CodeChange:
    """A code edit or move (content-free): whether anything changed, and the backup used (``None`` if nothing did)."""

    code_id: CodeId
    changed: bool
    backup: BackupOutcome | None


def edit_code(
    session: ProjectSession,
    code_id: CodeId,
    *,
    expected: CodeNode,
    name: str,
    description: str,
    color: str | None,
) -> CodeChange:
    """Rename a code and set its description and colour (``None`` removes it); see ``_change_code`` (Stage 5.8)."""
    return _change_code(session, code_id, expected, name=name, description=description, color=color)


def move_code(session: ProjectSession, code_id: CodeId, *, expected: CodeNode, parent_id: CodeId | None) -> CodeChange:
    """Put a code under another code, or at the root (``None``); see ``_change_code`` (Stage 5.8)."""
    return _change_code(session, code_id, expected, parent_id=parent_id)


def _change_code(session: ProjectSession, code_id: CodeId, expected: CodeNode, **changes: Any) -> CodeChange:
    """Change one code's name, description, colour or parent. Global by design: every coding references the code by
    id, so they all show the new values; no coding, quotation, snapshot or other code is written.

    ``expected`` is the caller's view of the code; if the stored code differs (another edit, or it is gone), the
    request is refused (``REFERENCE_NOT_FOUND``). An invalid value (empty name, malformed colour, U+0000), a missing
    parent, a cycle or a sibling-name conflict is refused before any backup or write. Writing over the previous values
    cannot be undone, so, like other destructive commands (ADR-004), the verified backup of the current state is
    reused or created first; if that fails, nothing changes. Then one transaction re-checks and writes the one row. A
    request that changes nothing writes nothing and takes no backup.
    """
    store, author = session_store(session)
    with store.read() as read:
        stored = repo.get_code(read, code_id)
        if stored is None or expected.code_id != code_id or _view_of(stored) != _view_of_node(expected):
            raise ValidationError(
                ErrorCode.REFERENCE_NOT_FOUND, entity_ids=(code_id,), detail={"entity": "code", "reason": "changed"}
            )
        if all(getattr(stored, field) == value for field, value in changes.items()):
            return CodeChange(code_id, False, None)
        updated = replace(stored, **changes, modified_at=utc_now(), modified_by=author)  # re-validates the record
        repo.check_code_change(read, updated)
    try:
        backup = session.ensure_pre_destructive_backup()
    except StorageError as exc:
        raise StorageError(exc.code, detail={"reason": "pre_change_backup"}) from None
    with store.transaction() as tx:
        repo.update_code(tx, updated, expected_modified_at=stored.modified_at)
    return CodeChange(code_id, True, backup)


def _view_of(code: Code) -> tuple[object, ...]:
    return (code.parent_id, code.name, code.color, code.description, code.is_codable, code.modified_at)


def _view_of_node(node: CodeNode) -> tuple[object, ...]:
    return (node.parent_id, node.name, node.color, node.description, node.is_codable, node.modified_at)


def apply_code(session: ProjectSession, quotation_id: QuotationId, code_id: CodeId) -> CodingId:
    """Code a quotation. The code must exist and be codable; a quotation carries each code at most once."""
    store, author = session_store(session)
    coding = Coding(CodingId(new_id()), quotation_id, code_id, utc_now(), author)
    with store.transaction() as tx:
        repo.insert_coding(tx, coding)
    return coding.id


@dataclass(frozen=True, slots=True)
class CodingRemoval:
    """One coding removed (content-free): which one, how many codings its quotation keeps, and the backup used."""

    coding_id: CodingId
    quotation_id: QuotationId
    code_id: CodeId
    remaining_codings: int
    backup: BackupOutcome


def remove_coding(
    session: ProjectSession, coding_id: CodingId, *, quotation_id: QuotationId, code_id: CodeId
) -> CodingRemoval:
    """Unlink one code from one quotation: delete exactly the coding ``coding_id`` (Stage 5.7).

    ``quotation_id`` and ``code_id`` are the caller's view of that coding; a coding that no longer exists or no longer
    joins them is refused (``REFERENCE_NOT_FOUND``) before any backup or write. Then the **mandatory** verified backup
    of the current state is reused or created (ADR-004: destructive commands); if that fails, nothing is changed.
    Finally one transaction re-checks and deletes that single row. The quotation (revision, offsets, snapshot,
    comment), the code and every other coding (ids, authors, timestamps) are untouched. A quotation left without codes
    stays stored ("sin c\u00f3digo", DATA_MODEL §4). There is no undo; the backup is the only way back.
    """
    store, _author = session_store(session)
    with store.read() as read:  # refuse a stale request before taking a backup
        coding = repo.get_coding(read, coding_id)
        if coding is None or coding.quotation_id != quotation_id or coding.code_id != code_id:
            raise ValidationError(ErrorCode.REFERENCE_NOT_FOUND, entity_ids=(coding_id,), detail={"entity": "coding"})
    try:
        backup = session.ensure_pre_destructive_backup()  # mandatory; raises before anything is written
    except StorageError as exc:  # same code; the reason says the backup, not the removal, failed
        raise StorageError(exc.code, detail={"reason": "pre_change_backup"}) from None
    with store.transaction() as tx:
        repo.delete_coding(tx, coding_id, quotation_id=quotation_id, code_id=code_id)
        remaining = len(repo.list_codings(tx, quotation_id))
    return CodingRemoval(coding_id, quotation_id, code_id, remaining, backup)


# --- safe deletion commands (Tier A A5/A6) ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class DocumentDeletionImpact:
    """What deleting one document would remove (content-free counts shown before an explicit confirmation)."""

    document_id: DocumentId
    name: str
    current_revision_id: RevisionId
    quotations: int
    codings: int
    memo_links: int
    group_memberships: int
    attribute_values: int
    revisions: int


@dataclass(frozen=True, slots=True)
class DocumentDeletion:
    """A completed document deletion: the exact removed counts and the mandatory pre-change backup."""

    document_id: DocumentId
    removed_quotations: int
    removed_codings: int
    removed_memo_links: int
    removed_group_memberships: int
    removed_attribute_values: int
    removed_revisions: int
    backup: BackupOutcome


@dataclass(frozen=True, slots=True)
class QuotationDeletionImpact:
    """What deleting one quotation would remove or unlink (content-free counts shown before confirmation)."""

    quotation_id: QuotationId
    document_id: DocumentId
    modified_at: str
    codings: int
    memo_links: int


@dataclass(frozen=True, slots=True)
class QuotationDeletion:
    """A completed quotation deletion: codings and memo links removed, backup used; document and memos preserved."""

    quotation_id: QuotationId
    document_id: DocumentId
    removed_codings: int
    removed_memo_links: int
    backup: BackupOutcome


@dataclass(frozen=True, slots=True)
class CodeDeletionImpact:
    """What deleting one code would remove, re-parent or unlink (content-free counts shown before confirmation)."""

    code_id: CodeId
    name: str
    parent_id: CodeId | None
    modified_at: str
    codings: int
    child_codes: int
    memo_links: int


@dataclass(frozen=True, slots=True)
class CodeDeletion:
    """A completed code deletion: codings and memo links removed, children re-parented, backup used."""

    code_id: CodeId
    removed_codings: int
    reparented_children: int
    removed_memo_links: int
    backup: BackupOutcome


def _canonical_deletion_id[T: str](value: T, field: str) -> T:
    try:
        canonical = parse_id(value) if type(value) is str else None
    except ValueError:
        canonical = None
    if canonical is None or canonical != value:
        raise ValidationError(ErrorCode.CONSTRAINT_VIOLATION, detail={"field": field, "reason": "id_format"})
    return value


def _changed(entity: str, entity_id: str) -> ValidationError:
    return ValidationError(
        ErrorCode.REFERENCE_NOT_FOUND, entity_ids=(entity_id,), detail={"entity": entity, "reason": "changed"}
    )


def _pre_change_backup(session: ProjectSession) -> BackupOutcome:
    try:
        return session.ensure_pre_destructive_backup()
    except StorageError as exc:
        raise StorageError(exc.code, detail={"reason": "pre_change_backup"}) from None


def document_deletion_impact(session: ProjectSession, document_id: DocumentId) -> DocumentDeletionImpact:
    """Read-only exact impact of deleting ``document_id``; ``REFERENCE_NOT_FOUND`` if unknown."""
    document_id = _canonical_deletion_id(document_id, "document_id")
    store, _author = session_store(session)
    with store.read() as read:
        document = repo.get_document(read, document_id)
        counts = repo.document_deletion_counts(read, document_id)
        meta = repo.get_current_revision_meta(read, document_id)
    if document is None or counts is None or meta is None:
        raise ValidationError(ErrorCode.REFERENCE_NOT_FOUND, entity_ids=(document_id,), detail={"entity": "document"})
    return DocumentDeletionImpact(
        document.id,
        document.name,
        meta[0],
        counts.quotations,
        counts.codings,
        counts.memo_links,
        counts.group_memberships,
        counts.attribute_values,
        counts.revisions,
    )


def delete_document(
    session: ProjectSession, document_id: DocumentId, *, expected: DocumentDeletionImpact
) -> DocumentDeletion:
    """Delete one document with the exact impact the user confirmed, after the mandatory verified backup.

    ``expected`` is the confirmed preview: a changed document, revision or impact count is refused
    (``REFERENCE_NOT_FOUND``, ``entity=document``, ``reason=changed``) before any backup, and again inside the single
    transaction. Memos, codes, groups and attributes are preserved; the document's quotations, codings, original
    bytes/revisions, memo links, memberships and attribute values are removed explicitly as reported.
    """
    document_id = _canonical_deletion_id(document_id, "document_id")
    if type(expected) is not DocumentDeletionImpact:
        raise ValidationError(ErrorCode.CONSTRAINT_VIOLATION, detail={"field": "expected", "reason": "expected_type"})
    store, _author = session_store(session)
    expected_counts = repo.DocumentDeletionCounts(
        expected.quotations,
        expected.codings,
        expected.memo_links,
        expected.group_memberships,
        expected.attribute_values,
        expected.revisions,
    )
    with store.read() as read:
        document = repo.get_document(read, document_id)
        counts = repo.document_deletion_counts(read, document_id)
        meta = repo.get_current_revision_meta(read, document_id)
        if (
            expected.document_id != document_id
            or document is None
            or counts is None
            or meta is None
            or (document.name, meta[0], counts) != (expected.name, expected.current_revision_id, expected_counts)
        ):
            raise _changed("document", document_id)
    backup = _pre_change_backup(session)
    with store.transaction() as tx:
        removed = repo.delete_document(
            tx, document_id, expected=expected_counts, expected_revision_id=expected.current_revision_id
        )
    return DocumentDeletion(
        document_id,
        removed.quotations,
        removed.codings,
        removed.memo_links,
        removed.group_memberships,
        removed.attribute_values,
        removed.revisions,
        backup,
    )


def quotation_deletion_impact(session: ProjectSession, quotation_id: QuotationId) -> QuotationDeletionImpact:
    """Read-only exact impact of deleting ``quotation_id``; ``REFERENCE_NOT_FOUND`` if unknown."""
    quotation_id = _canonical_deletion_id(quotation_id, "quotation_id")
    store, _author = session_store(session)
    with store.read() as read:
        stored = repo.get_quotation(read, quotation_id)
        counts = repo.quotation_deletion_counts(read, quotation_id)
    if stored is None or counts is None:
        raise ValidationError(ErrorCode.REFERENCE_NOT_FOUND, entity_ids=(quotation_id,), detail={"entity": "quotation"})
    return QuotationDeletionImpact(stored.id, stored.document_id, stored.modified_at, counts.codings, counts.memo_links)


def delete_quotation(
    session: ProjectSession, quotation_id: QuotationId, *, expected: QuotationDeletionImpact
) -> QuotationDeletion:
    """Delete one quotation after the mandatory verified backup, unlinking its memo links and removing its codings.

    The confirmed view (document, modification time and exact counts) is re-checked before the backup and inside the
    single transaction; a stale view is refused with ``REFERENCE_NOT_FOUND`` (``entity=quotation``,
    ``reason=changed``). The document, its revision/source bytes, memos, codes and other quotations are preserved.
    """
    quotation_id = _canonical_deletion_id(quotation_id, "quotation_id")
    if type(expected) is not QuotationDeletionImpact:
        raise ValidationError(ErrorCode.CONSTRAINT_VIOLATION, detail={"field": "expected", "reason": "expected_type"})
    store, _author = session_store(session)
    expected_counts = repo.QuotationDeletionCounts(expected.codings, expected.memo_links)
    with store.read() as read:
        stored = repo.get_quotation(read, quotation_id)
        counts = repo.quotation_deletion_counts(read, quotation_id)
        if (
            expected.quotation_id != quotation_id
            or stored is None
            or counts is None
            or (stored.document_id, stored.modified_at, counts)
            != (expected.document_id, expected.modified_at, expected_counts)
        ):
            raise _changed("quotation", quotation_id)
    backup = _pre_change_backup(session)
    with store.transaction() as tx:
        removed = repo.delete_quotation(
            tx,
            quotation_id,
            expected=expected_counts,
            expected_modified_at=expected.modified_at,
        )
    return QuotationDeletion(quotation_id, expected.document_id, removed.codings, removed.memo_links, backup)


def code_deletion_impact(session: ProjectSession, code_id: CodeId) -> CodeDeletionImpact:
    """Read-only exact impact of deleting ``code_id``; ``REFERENCE_NOT_FOUND`` if unknown."""
    code_id = _canonical_deletion_id(code_id, "code_id")
    store, _author = session_store(session)
    with store.read() as read:
        stored = repo.get_code(read, code_id)
        counts = repo.code_deletion_counts(read, code_id)
    if stored is None or counts is None:
        raise ValidationError(ErrorCode.REFERENCE_NOT_FOUND, entity_ids=(code_id,), detail={"entity": "code"})
    return CodeDeletionImpact(
        stored.id,
        stored.name,
        stored.parent_id,
        stored.modified_at,
        counts.codings,
        counts.child_codes,
        counts.memo_links,
    )


def delete_code(session: ProjectSession, code_id: CodeId, *, expected: CodeDeletionImpact) -> CodeDeletion:
    """Delete one code after the mandatory verified backup: re-parent direct children, unlink and uncode.

    The confirmed view and exact counts are re-checked before the backup and inside the single transaction
    (``REFERENCE_NOT_FOUND``, ``entity=code``, ``reason=changed``). Child re-parenting that would create duplicate
    sibling names is refused with ``DUPLICATE_NAME`` before any backup. Quotations, memos, other codes, documents and
    source bytes are preserved; the code's codings and memo links are removed explicitly.
    """
    code_id = _canonical_deletion_id(code_id, "code_id")
    if type(expected) is not CodeDeletionImpact:
        raise ValidationError(ErrorCode.CONSTRAINT_VIOLATION, detail={"field": "expected", "reason": "expected_type"})
    store, author = session_store(session)
    expected_counts = repo.CodeDeletionCounts(expected.codings, expected.child_codes, expected.memo_links)
    with store.read() as read:
        stored = repo.get_code(read, code_id)
        counts = repo.code_deletion_counts(read, code_id)
        if (
            expected.code_id != code_id
            or stored is None
            or counts is None
            or (stored.name, stored.parent_id, stored.modified_at, counts)
            != (expected.name, expected.parent_id, expected.modified_at, expected_counts)
        ):
            raise _changed("code", code_id)
        repo.check_code_deletion(read, code_id, expected=expected_counts, expected_modified_at=expected.modified_at)
    backup = _pre_change_backup(session)
    with store.transaction() as tx:
        removed = repo.delete_code(
            tx,
            code_id,
            expected=expected_counts,
            expected_modified_at=expected.modified_at,
            now=utc_now(),
            author=author,
        )
    return CodeDeletion(code_id, removed.codings, removed.child_codes, removed.memo_links, backup)


def add_author(session: ProjectSession, display_name: str) -> AuthorId:
    """Record another author (a display name with a new id). A label for provenance, **not** a verified identity:
    there is no authentication, and the name can be any text the user types."""
    store, _author = session_store(session)
    author = Author(AuthorId(new_id()), display_name)
    with store.transaction() as tx:
        repo.insert_author(tx, author)
    return author.id
