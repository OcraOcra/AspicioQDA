"""Revision-safe quotation context: the application query on top of the A9.3a Unicode engine (A9.3b).

``quotation_context(session, quotation_id, anchor)`` returns the exact bounded context of one stored quotation, or
fails closed. It is read-only and runs in **one** read transaction of the session's store (``BEGIN DEFERRED`` ...
``ROLLBACK`` under ``query_only``; the project uses the rollback journal, so the shared lock taken by the first read is
held to the end and no write can commit in between). Every fact it reports, including whether the quotation's revision
is still the document's current one, comes from that one consistent state.

The quotation's **own immutable revision** is authoritative. A newer revision never replaces it: the context text is
cut from the revision the quotation was made on, and ``is_current_revision`` only says whether that revision is still
the newest. Nothing is re-anchored, snapped, normalized, repaired or reconstructed from another snapshot.

Validation order (the first failure is the one reported; no context text is produced before every step passed):

1. the quotation exists - ``ValidationError(REFERENCE_NOT_FOUND, entity=quotation)``;
2. the requested anchor equals the stored one - revision id, text hash, start, end, in that order -
   ``ValidationError(REVISION_MISMATCH, reason=revision_id | text_sha256 | range)``;
3. the quotation's own revision exists (``IntegrityError(REFERENCE_NOT_FOUND, entity=source_revision)``) and loads: the
   repository re-verifies the original-bytes digest, the text digest and the code-point length while loading it, and
   reports a damaged row as ``IntegrityError(INVALID_STORED_RECORD)``;
4. the revision belongs to the quotation's document - ``IntegrityError(REVISION_MISMATCH, reason=document_id)``;
5. the revision's text hash equals the quotation's stored one -
   ``IntegrityError(REVISION_MISMATCH, reason=text_sha256)``;
6. ``end`` lies within the revision - ``IntegrityError(RANGE_OUT_OF_BOUNDS)``;
7. the revision's slice ``[start, end)`` equals the stored snapshot - ``IntegrityError(SNAPSHOT_MISMATCH)``;
8. the document's current revision *sequence number* is read in the same transaction (``repo.get_current_revision_seq``,
   metadata only: no revision text is loaded and no other revision is verified), giving ``is_current_revision`` (it
   equals the quotation's own sequence). A missing or malformed sequence record fails the query closed with
   ``IntegrityError(INVALID_STORED_RECORD)``;
9. only now ``text.context.context_window`` runs on the verified text.

Steps 1-2 are the caller's stale or wrong request (``ValidationError``); steps 3-8 are a damaged project
(``IntegrityError``). Errors carry ids and short tokens only, never text.

Integrity checks are not skipped for speed: the repository verifies the text digest on loading (step 3) and
``context_window`` verifies it again before it segments (step 9), so the revision text is hashed more than once by
design (see docs/evidence/a9-3b/A93B_EVIDENCE.md for the measured cost). Only the quotation's own revision is ever
loaded and verified: damage in an unrelated newer revision's content does not affect this query (A9.3b.1).
"""

from dataclasses import dataclass

from aspicioqda.app.session import ProjectSession, session_store
from aspicioqda.domain.errors import ErrorCode, IntegrityError, InternalError, ValidationError
from aspicioqda.domain.ids import DocumentId, QuotationId, RevisionId
from aspicioqda.domain.offsets import CpRange
from aspicioqda.storage import repo
from aspicioqda.storage.repo import Reader
from aspicioqda.text.context import CONTEXT_WIDTH, ContextSide, ContextWindow, SplitStatus, context_window


@dataclass(frozen=True, slots=True)
class QuotationContext:
    """One verified quotation with its bounded context (see the module docstring).

    ``anchor`` is the stored anchor (it equals the requested one); ``text`` is its exact stored snapshot, verified
    equal to the revision's slice. ``window`` is the A9.3a ``ContextWindow`` as computed (its ``anchor`` is ``anchor``);
    an UNAVAILABLE side has no edge and no text, an UNDETERMINED split status is neither split nor not split.
    """

    quotation_id: QuotationId
    document_id: DocumentId
    revision_id: RevisionId
    revision_seq: int
    is_current_revision: bool
    anchor: CpRange
    text: str
    window: ContextWindow

    @property
    def width(self) -> int:
        return self.window.width

    @property
    def before(self) -> ContextSide:
        return self.window.before

    @property
    def after(self) -> ContextSide:
        return self.window.after

    @property
    def start_split(self) -> SplitStatus:
        return self.window.start_split

    @property
    def end_split(self) -> SplitStatus:
        return self.window.end_split


def quotation_context_in_read(read: Reader, quotation_id: QuotationId, anchor: CpRange) -> QuotationContext:
    """The verified context of ``quotation_id`` inside a read transaction the caller already holds (Stage A8.2).

    Never opens, commits or ends a transaction and writes nothing, so callers such as memo evidence resolution can
    validate links and load quotation context from one consistent snapshot. Preserves the exact 9-step validation
    order and fail-closed errors of ``quotation_context``.
    """
    if type(anchor) is not CpRange:
        raise InternalError(ErrorCode.INTERNAL, detail={"reason": "not_an_anchor"})
    quotation = repo.get_quotation(read, quotation_id)
    if quotation is None:
        raise ValidationError(ErrorCode.REFERENCE_NOT_FOUND, entity_ids=(quotation_id,), detail={"entity": "quotation"})
    stored = quotation.anchor
    for reason, same in (
        ("revision_id", anchor.revision_id == stored.revision_id),
        ("text_sha256", anchor.text_sha256 == stored.text_sha256),
        ("range", (anchor.start, anchor.end) == (stored.start, stored.end)),
    ):
        if not same:
            raise ValidationError(ErrorCode.REVISION_MISMATCH, entity_ids=(quotation_id,), detail={"reason": reason})
    revision = repo.get_revision(read, stored.revision_id)
    if revision is None:
        raise IntegrityError(
            ErrorCode.REFERENCE_NOT_FOUND, entity_ids=(quotation_id,), detail={"entity": "source_revision"}
        )
    if revision.document_id != quotation.document_id:
        raise IntegrityError(ErrorCode.REVISION_MISMATCH, entity_ids=(quotation_id,), detail={"reason": "document_id"})
    if revision.text_sha256 != stored.text_sha256:
        raise IntegrityError(ErrorCode.REVISION_MISMATCH, entity_ids=(quotation_id,), detail={"reason": "text_sha256"})
    if stored.end > revision.cp_length:
        raise IntegrityError(
            ErrorCode.RANGE_OUT_OF_BOUNDS,
            entity_ids=(quotation_id,),
            detail={"end": stored.end, "cp_length": revision.cp_length},
        )
    if revision.text[stored.start : stored.end] != quotation.text_snapshot:
        raise IntegrityError(ErrorCode.SNAPSHOT_MISMATCH, entity_ids=(quotation_id,))
    current_seq = repo.get_current_revision_seq(read, quotation.document_id)
    if current_seq is None or current_seq < revision.seq:  # pragma: no cover - the revision itself is a candidate
        raise IntegrityError(ErrorCode.INVALID_STORED_RECORD, entity_ids=(quotation_id,), detail={"entity": "document"})
    window = context_window(revision.text, stored, CONTEXT_WIDTH)
    return QuotationContext(
        quotation.id,
        quotation.document_id,
        revision.id,
        revision.seq,
        current_seq == revision.seq,
        stored,
        quotation.text_snapshot,
        window,
    )


def quotation_context(session: ProjectSession, quotation_id: QuotationId, anchor: CpRange) -> QuotationContext:
    """The verified context of ``quotation_id`` at the fixed width of ``CONTEXT_WIDTH`` code points per side."""
    if type(anchor) is not CpRange:
        raise InternalError(ErrorCode.INTERNAL, detail={"reason": "not_an_anchor"})
    store, _author = session_store(session)
    with store.read() as read:
        return quotation_context_in_read(read, quotation_id, anchor)
