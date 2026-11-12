"""A9.3b: the revision-safe quotation context query (``app/context.py``).

Synthetic projects and texts only, under pytest's tmp_path. Corruption is applied to the throwaway project copy of each
test through a second raw connection (as an external tool could); no real project is touched. Expectations about the
context come from the full ``GraphemeBoundaries`` segmentation of the whole text, an oracle the production bounded
locator never uses.
"""

import dataclasses
import hashlib
import inspect
import logging
import sqlite3
from bisect import bisect_left, bisect_right
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from aspicioqda.app import context as context_module
from aspicioqda.app.commands import create_quotation, import_text_document
from aspicioqda.app.context import QuotationContext, quotation_context
from aspicioqda.app.queries import current_revision_text
from aspicioqda.app.session import ProjectSession, session_store
from aspicioqda.domain import records
from aspicioqda.domain.errors import AppError, ErrorCode, IntegrityError, InternalError, ValidationError
from aspicioqda.domain.ids import DocumentId, QuotationId, RevisionId, new_id
from aspicioqda.domain.offsets import CodePoint, CpRange
from aspicioqda.storage import repo
from aspicioqda.storage.connection import ProjectStore
from aspicioqda.text import context as text_context
from aspicioqda.text.context import CONTEXT_WIDTH, SideStatus, SplitStatus, context_window
from aspicioqda.text.graphemes import GraphemeBoundaries

type WriteSource = Callable[[str, bytes], Path]

SECRET = "La participante 7 cont\u00f3 un secreto de la cl\u00ednica"
FILLER = "relleno de texto corriente " * 20  # 520 ASCII code points of spaces and letters: every position is safe
ASCII_TEXT = FILLER + "Lo dicho por la participante fue claro y firme. " + FILLER
PHRASE = "participante fue claro"
FAMILY = "\U0001f469\u200d\U0001f4bb"  # woman technologist: two astral code points joined by a ZWJ
UNICODE_TEXT = (
    FILLER
    + "Dijo \U0001f600 y luego cafe\u0301 con "
    + FAMILY
    + " en equipo, nin\u0303o y \U0001f1e8\U0001f1f7 despue\u0301s. "
    + FILLER
)
CJK_TEXT = "\u6f22" * 6000  # no safe code point anywhere: context is only exact next to the text's ends


def span(text: str, needle: str) -> tuple[int, int]:
    first = text.index(needle)
    return first, first + len(needle)


# --- world builders (synthetic data only) -------------------------------------------------------------------


class World:
    """One session with helpers to import, anchor, add a newer revision and corrupt the stored project."""

    def __init__(self, session: ProjectSession, path: Path, write_source: WriteSource) -> None:
        self.session = session
        self.path = path
        self._write_source = write_source
        self._count = 0

    def document(self, text: str) -> tuple[DocumentId, RevisionId, str]:
        self._count += 1
        report = import_text_document(self.session, self._write_source(f"fuente{self._count}.txt", text.encode()))
        stored = current_revision_text(self.session, report.document_id)
        assert stored.text == text  # LF-only, no BOM: the canonical text is the text
        return report.document_id, report.revision_id, stored.text

    def quotation(self, document_id: DocumentId, start: int, end: int) -> tuple[QuotationId, CpRange]:
        """A quotation on the document's current revision, created through the real command."""
        report = create_quotation(self.session, document_id, start, end)
        stored = current_revision_text(self.session, document_id)
        anchor = CpRange(stored.revision_id, stored.text_sha256, CodePoint(start), CodePoint(end))
        assert report.revision_id == stored.revision_id
        return report.quotation_id, anchor

    def newer_revision(self, document_id: DocumentId, text: str) -> RevisionId:
        """Simulate a later revision (no M1 command creates one; post-MVP editing will, ADR-005)."""
        store, _author = session_store(self.session)
        previous = current_revision_text(self.session, document_id)
        new_id_ = RevisionId(new_id())
        raw = text.encode()
        with store.transaction() as tx:
            tx.execute(
                "INSERT INTO source_revision SELECT ?, document_id, ?, ?, ?, original_filename, source_format,"
                " extractor_version, encoding, had_bom, eol_style, ?, ?, ?, nfc_stable, created_at"
                " FROM source_revision WHERE id = ?",
                (
                    new_id_,
                    previous.seq + 1,
                    raw,
                    hashlib.sha256(raw).hexdigest(),
                    text,
                    hashlib.sha256(text.encode("utf-8")).hexdigest(),
                    len(text),
                    previous.revision_id,
                ),
            )
        return new_id_

    def raw(self, *statements: str | tuple[str, tuple[Any, ...]]) -> None:
        """Corrupt the stored project from outside the application (foreign keys off, as an external tool could)."""
        conn = sqlite3.connect(self.path, isolation_level=None)
        try:
            conn.execute("PRAGMA foreign_keys = OFF")
            for statement in statements:
                sql, parameters = (statement, ()) if isinstance(statement, str) else statement
                conn.execute(sql, parameters)
        finally:
            conn.close()

    def revision_row(self, revision_id: RevisionId) -> tuple[Any, ...]:
        conn = sqlite3.connect(f"file:{self.path.as_posix()}?mode=ro", uri=True)
        try:
            row: tuple[Any, ...] = conn.execute(
                "SELECT original_bytes, original_sha256, text, text_sha256, cp_length"
                " FROM source_revision WHERE id = ?",
                (revision_id,),
            ).fetchone()
            return row
        finally:
            conn.close()

    def project_bytes_digest(self) -> str:
        return hashlib.sha256(self.path.read_bytes()).hexdigest()

    def row_counts(self) -> dict[str, int]:
        conn = sqlite3.connect(f"file:{self.path.as_posix()}?mode=ro", uri=True)
        try:
            return {
                table: conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                for table in ("document", "source_revision", "quotation", "coding", "code", "author")
            }
        finally:
            conn.close()


@pytest.fixture
def world(session: ProjectSession, project_path: Path, write_source: WriteSource) -> World:
    return World(session, project_path, write_source)


def fails(world: World, quotation_id: QuotationId, anchor: CpRange, code: ErrorCode, kind: type[AppError]) -> AppError:
    """The query raises exactly ``kind`` with ``code``, returns nothing and leaves the stored file byte-identical."""
    before = world.project_bytes_digest()
    with pytest.raises(AppError) as caught:
        quotation_context(world.session, quotation_id, anchor)
    assert type(caught.value) is kind and caught.value.code is code, str(caught.value)
    assert world.project_bytes_digest() == before
    return caught.value


def oracle_window(text: str, revision_id: RevisionId, start: int, end: int) -> dict[str, Any]:
    """Edges and split states from the full segmentation of the whole text (all sides determinable in these texts)."""
    bounds = GraphemeBoundaries(text, revision_id).boundaries
    low, high = max(0, start - CONTEXT_WIDTH), min(len(text), end + CONTEXT_WIDTH)
    left = bounds[bisect_right(bounds, low) - 1]
    right = bounds[bisect_left(bounds, high)]
    return {
        "left": left,
        "right": right,
        "before": text[left:start],
        "after": text[end:right],
        "start_split": SplitStatus.NOT_SPLIT if start in bounds else SplitStatus.SPLIT,
        "end_split": SplitStatus.NOT_SPLIT if end in bounds else SplitStatus.SPLIT,
    }


def assert_matches_oracle(result: QuotationContext, text: str, start: int, end: int) -> None:
    expected = oracle_window(text, result.revision_id, start, end)
    assert result.before.status is SideStatus.AVAILABLE and result.after.status is SideStatus.AVAILABLE
    assert (result.before.edge, result.before.text) == (expected["left"], expected["before"])
    assert (result.after.edge, result.after.text) == (expected["right"], expected["after"])
    assert (result.start_split, result.end_split) == (expected["start_split"], expected["end_split"])


# --- valid quotations ---------------------------------------------------------------------------------------


def test_a_current_revision_quotation_returns_the_exact_context(world: World) -> None:
    doc, rev, text = world.document(ASCII_TEXT)
    start, end = span(text, PHRASE)
    qid, anchor = world.quotation(doc, start, end)
    result = quotation_context(world.session, qid, anchor)
    assert isinstance(result, QuotationContext)
    assert (result.quotation_id, result.document_id, result.revision_id) == (qid, doc, rev)
    assert (result.revision_seq, result.is_current_revision) == (1, True)
    assert result.anchor == anchor and result.text == PHRASE == text[start:end]
    assert result.window.anchor is result.anchor
    assert result.width == CONTEXT_WIDTH == 160 and result.window.width == 160
    assert result.before.text == text[start - 160 : start] and result.after.text == text[end : end + 160]
    assert (result.before.edge, result.after.edge) == (start - 160, end + 160)
    assert (result.start_split, result.end_split) == (SplitStatus.NOT_SPLIT, SplitStatus.NOT_SPLIT)
    assert result.window == context_window(text, anchor, CONTEXT_WIDTH)  # the A9.3a value, composed unchanged
    assert_matches_oracle(result, text, start, end)


def test_the_result_is_an_immutable_typed_dto_with_a_fixed_width(world: World) -> None:
    doc, _rev, text = world.document(ASCII_TEXT)
    qid, anchor = world.quotation(doc, *span(text, PHRASE))
    result = quotation_context(world.session, qid, anchor)
    with pytest.raises(dataclasses.FrozenInstanceError):
        setattr(result, "text", "otro")  # noqa: B010
    assert type(result.anchor) is CpRange and isinstance(result.before.edge, int)
    assert list(inspect.signature(quotation_context).parameters) == ["session", "quotation_id", "anchor"]


def test_an_older_revision_quotation_keeps_its_own_revision_authoritative(world: World) -> None:
    doc, rev1, text1 = world.document(ASCII_TEXT)
    start, end = span(text1, PHRASE)
    qid, anchor = world.quotation(doc, start, end)
    newer_text = "texto completamente distinto " * 40  # same length order, different content
    rev2 = world.newer_revision(doc, newer_text)
    result = quotation_context(world.session, qid, anchor)
    assert (result.revision_id, result.revision_seq, result.is_current_revision) == (rev1, 1, False)
    assert result.revision_id != rev2 and result.document_id == doc
    assert result.text == PHRASE and result.anchor == anchor
    assert result.before.text == text1[start - 160 : start] and result.after.text == text1[end : end + 160]
    assert "distinto" not in result.before.text + result.after.text
    assert_matches_oracle(result, text1, start, end)


def test_an_older_revision_quotation_survives_a_newer_revision_too_short_to_hold_the_range(world: World) -> None:
    doc, rev1, text1 = world.document(ASCII_TEXT)
    start, end = span(text1, PHRASE)
    qid, anchor = world.quotation(doc, start, end)
    world.newer_revision(doc, "breve")  # the range would be out of bounds in the newest text
    result = quotation_context(world.session, qid, anchor)
    assert result.revision_id == rev1 and not result.is_current_revision and result.text == PHRASE
    assert result.before.text == text1[start - 160 : start]


def test_the_current_flag_follows_the_documents_highest_sequence(world: World) -> None:
    doc, _rev1, text1 = world.document(ASCII_TEXT)
    first, anchor1 = world.quotation(doc, *span(text1, PHRASE))
    assert quotation_context(world.session, first, anchor1).is_current_revision
    world.newer_revision(doc, ASCII_TEXT.replace("claro", "firme"))  # same length, different text
    second_rev = current_revision_text(world.session, doc)
    assert second_rev.seq == 2
    second, anchor2 = world.quotation(doc, *span(second_rev.text, "Lo dicho"))
    assert not quotation_context(world.session, first, anchor1).is_current_revision
    result = quotation_context(world.session, second, anchor2)
    assert (result.revision_seq, result.is_current_revision) == (2, True)
    world.newer_revision(doc, ASCII_TEXT.replace("claro", "vago"))
    assert not quotation_context(world.session, second, anchor2).is_current_revision
    other_doc, _r, other_text = world.document(ASCII_TEXT)  # another document's revisions do not matter
    third, anchor3 = world.quotation(other_doc, *span(other_text, "Lo dicho"))
    assert quotation_context(world.session, third, anchor3).is_current_revision


# --- failures: the request ----------------------------------------------------------------------------------


def test_a_missing_quotation_is_reference_not_found(world: World) -> None:
    doc, rev, text = world.document(ASCII_TEXT)
    qid, anchor = world.quotation(doc, *span(text, PHRASE))
    ghost = QuotationId(new_id())
    error = fails(world, ghost, anchor, ErrorCode.REFERENCE_NOT_FOUND, ValidationError)
    assert error.detail == {"entity": "quotation"} and error.entity_ids == (ghost,)
    assert quotation_context(world.session, qid, anchor).revision_id == rev  # the real one is unaffected


@pytest.mark.parametrize("field", ["revision_id", "text_sha256", "start", "end"])
def test_a_mismatched_requested_anchor_fails_closed(world: World, field: str) -> None:
    doc, _rev, text = world.document(ASCII_TEXT)
    start, end = span(text, PHRASE)
    qid, anchor = world.quotation(doc, start, end)
    changes: dict[str, Any] = {
        "revision_id": {"revision_id": RevisionId(new_id())},
        "text_sha256": {"text_sha256": hashlib.sha256(b"otro").hexdigest()},
        "start": {"start": CodePoint(start + 1)},
        "end": {"end": CodePoint(end - 1)},
    }
    bad = dataclasses.replace(anchor, **changes[field])
    error = fails(world, qid, bad, ErrorCode.REVISION_MISMATCH, ValidationError)
    assert error.detail == {"reason": "range" if field in ("start", "end") else field}


def test_the_anchor_of_a_newer_revision_is_not_substituted_for_the_quotations_own(world: World) -> None:
    doc, rev1, text1 = world.document(ASCII_TEXT)
    start, end = span(text1, PHRASE)
    qid, anchor = world.quotation(doc, start, end)
    world.newer_revision(doc, ASCII_TEXT)  # identical text: same hash, other revision id
    newer = current_revision_text(world.session, doc)
    assert newer.text_sha256 == anchor.text_sha256 and newer.revision_id != rev1
    bad = dataclasses.replace(anchor, revision_id=newer.revision_id)
    assert fails(world, qid, bad, ErrorCode.REVISION_MISMATCH, ValidationError).detail == {"reason": "revision_id"}
    assert quotation_context(world.session, qid, anchor).revision_id == rev1


def test_a_request_that_is_not_a_typed_anchor_is_a_programming_error(world: World) -> None:
    doc, _rev, text = world.document(ASCII_TEXT)
    qid, _anchor = world.quotation(doc, *span(text, PHRASE))
    start, end = span(text, PHRASE)
    with pytest.raises(InternalError):
        quotation_context(world.session, qid, (start, end))  # type: ignore[arg-type]  # a bare integer pair


def test_a_closed_session_is_refused(world: World) -> None:
    doc, _rev, text = world.document(ASCII_TEXT)
    qid, anchor = world.quotation(doc, *span(text, PHRASE))
    world.session.close()
    with pytest.raises(InternalError) as caught:
        quotation_context(world.session, qid, anchor)
    assert caught.value.detail == {"reason": "session_closed"}


# --- failures: stored data (adversarial copies) -------------------------------------------------------------


def test_a_revision_of_another_document_is_refused(world: World) -> None:
    doc, _rev, text = world.document(ASCII_TEXT)
    other, _r, _t = world.document("otro documento " * 30)
    qid, anchor = world.quotation(doc, *span(text, PHRASE))
    world.raw(("UPDATE quotation SET document_id = ? WHERE id = ?", (other, qid)))
    error = fails(world, qid, anchor, ErrorCode.REVISION_MISMATCH, IntegrityError)
    assert error.detail == {"reason": "document_id"}


def test_a_stored_text_hash_that_disagrees_with_the_revision_is_refused(world: World) -> None:
    doc, _rev, text = world.document(ASCII_TEXT)
    qid, anchor = world.quotation(doc, *span(text, PHRASE))
    fake = hashlib.sha256(b"no es el texto").hexdigest()
    world.raw(("UPDATE quotation SET revision_text_sha256 = ? WHERE id = ?", (fake, qid)))
    stored_anchor = dataclasses.replace(anchor, text_sha256=fake)  # the caller read the damaged row
    error = fails(world, qid, stored_anchor, ErrorCode.REVISION_MISMATCH, IntegrityError)
    assert error.detail == {"reason": "text_sha256"}
    # a caller holding the real hash is refused earlier, as a stale request
    assert fails(world, qid, anchor, ErrorCode.REVISION_MISMATCH, ValidationError).detail == {"reason": "text_sha256"}


def test_a_range_outside_the_revision_is_refused(world: World) -> None:
    doc, _rev, text = world.document(ASCII_TEXT)
    start, end = span(text, PHRASE)
    qid, anchor = world.quotation(doc, start, end)
    new_end = len(text) + 10
    world.raw(
        (
            "UPDATE quotation SET end_cp = ?, text_snapshot = ? WHERE id = ?",
            (new_end, text[start:] + "x" * 10, qid),
        )
    )
    stored_anchor = dataclasses.replace(anchor, end=CodePoint(new_end))
    error = fails(world, qid, stored_anchor, ErrorCode.RANGE_OUT_OF_BOUNDS, IntegrityError)
    assert error.detail == {"end": new_end, "cp_length": len(text)}


def test_a_tampered_quotation_snapshot_is_refused(world: World) -> None:
    doc, _rev, text = world.document(ASCII_TEXT)
    start, end = span(text, PHRASE)
    qid, anchor = world.quotation(doc, start, end)
    forged = "X" * (end - start)  # same length, different text
    world.raw(("UPDATE quotation SET text_snapshot = ? WHERE id = ?", (forged, qid)))
    error = fails(world, qid, anchor, ErrorCode.SNAPSHOT_MISMATCH, IntegrityError)
    assert error.entity_ids == (qid,) and forged not in str(error)


def test_a_snapshot_differing_only_by_unicode_normalization_is_refused(world: World) -> None:
    text = FILLER + "caf\u00e9 y cafe\u0301 " + FILLER
    doc, _rev, stored = world.document(text)
    start, end = span(stored, "cafe\u0301")
    qid, anchor = world.quotation(doc, start, end)
    nfc = "caf\u00e9"  # one code point shorter: damage the row to the composed form of the same letters
    world.raw(("UPDATE quotation SET text_snapshot = ? WHERE id = ?", (nfc + "x", qid)))  # keep the length
    fails(world, qid, anchor, ErrorCode.SNAPSHOT_MISMATCH, IntegrityError)


@pytest.mark.parametrize("damage", ["text", "text_digest", "cp_length_column", "original_digest"])
def test_a_damaged_revision_is_refused_not_repaired(world: World, damage: str) -> None:
    doc, rev, text = world.document(ASCII_TEXT)
    qid, anchor = world.quotation(doc, *span(text, PHRASE))
    flipped = text.replace("Lo dicho", "Lo DICHO")  # same length, different text, digest untouched
    statements: dict[str, tuple[str, tuple[Any, ...]]] = {
        "text": ("UPDATE source_revision SET text = ? WHERE id = ?", (flipped, rev)),
        "text_digest": (
            "UPDATE source_revision SET text_sha256 = ? WHERE id = ?",
            (hashlib.sha256(b"otro").hexdigest(), rev),
        ),
        "cp_length_column": (
            "UPDATE source_revision SET cp_length = cp_length + 1, text = text || 'x' WHERE id = ?",
            (rev,),
        ),
        "original_digest": (
            "UPDATE source_revision SET original_sha256 = ? WHERE id = ?",
            (hashlib.sha256(b"otro").hexdigest(), rev),
        ),
    }
    world.raw(statements[damage])
    damaged_row = world.revision_row(rev)
    error = fails(world, qid, anchor, ErrorCode.INVALID_STORED_RECORD, IntegrityError)
    assert error.detail["entity"] == "source_revision"
    assert "DICHO" not in str(error) and "participante" not in str(error)
    assert world.revision_row(rev) == damaged_row  # nothing was repaired


def test_a_missing_revision_is_refused(world: World) -> None:
    doc, rev, text = world.document(ASCII_TEXT)
    qid, anchor = world.quotation(doc, *span(text, PHRASE))
    other_rev = world.newer_revision(doc, ASCII_TEXT)  # keep the document with a revision
    world.raw(("DELETE FROM source_revision WHERE id = ?", (rev,)))
    error = fails(world, qid, anchor, ErrorCode.REFERENCE_NOT_FOUND, IntegrityError)
    assert error.detail == {"entity": "source_revision"} and other_rev != rev


DAMAGES = ["text", "text_digest", "cp_length_column", "original_digest"]


def damage_revision(world: World, revision_id: RevisionId, damage: str) -> None:
    """One kind of stored damage to a revision row (the same four kinds as the quotation-owning revision tests)."""
    text: str = world.revision_row(revision_id)[2]
    statements: dict[str, tuple[str, tuple[Any, ...]]] = {
        "text": ("UPDATE source_revision SET text = ? WHERE id = ?", (text.replace("firme", "FIRME"), revision_id)),
        "text_digest": (
            "UPDATE source_revision SET text_sha256 = ? WHERE id = ?",
            (hashlib.sha256(b"otro").hexdigest(), revision_id),
        ),
        "cp_length_column": (
            "UPDATE source_revision SET cp_length = cp_length + 1, text = text || 'x' WHERE id = ?",
            (revision_id,),
        ),
        "original_digest": (
            "UPDATE source_revision SET original_sha256 = ? WHERE id = ?",
            (hashlib.sha256(b"otro").hexdigest(), revision_id),
        ),
    }
    world.raw(statements[damage])


@pytest.mark.parametrize("damage", DAMAGES)
def test_a_damaged_newer_revision_does_not_block_a_valid_historical_quotation(world: World, damage: str) -> None:
    """A9.3b.1 (explicitly approved behaviour change; A9.3b pinned the opposite): the current sequence is metadata used
    for ``is_current_revision``, not an instruction to load or verify the newer revision. The quotation's own revision
    is still fully verified; damage in the newer revision's content neither blocks nor is hidden or repaired."""
    doc, rev1, text1 = world.document(ASCII_TEXT)
    start, end = span(text1, PHRASE)
    qid, anchor = world.quotation(doc, start, end)
    rev2 = world.newer_revision(doc, ASCII_TEXT.replace("claro", "firme"))
    damage_revision(world, rev2, damage)
    damaged_row = world.revision_row(rev2)
    before = (world.project_bytes_digest(), world.row_counts())

    # 1. the historical quotation succeeds with its own exact verified text
    result = quotation_context(world.session, qid, anchor)
    assert (result.revision_id, result.revision_seq, result.document_id) == (rev1, 1, doc)
    assert result.text == PHRASE == text1[start:end] and result.anchor == anchor
    assert result.before.text == text1[start - 160 : start] and result.after.text == text1[end : end + 160]
    assert_matches_oracle(result, text1, start, end)
    # 2. it is correctly marked non-current (sequence 2 exists, even though that revision's content is damaged)
    assert result.is_current_revision is False
    # 3. the newer revision is unchanged: not repaired, not rewritten, nothing else written
    assert world.revision_row(rev2) == damaged_row
    assert (world.project_bytes_digest(), world.row_counts()) == before
    # 4. a separate query that needs the damaged revision still fails closed
    with pytest.raises(IntegrityError) as caught:
        current_revision_text(world.session, doc)
    assert caught.value.code is ErrorCode.INVALID_STORED_RECORD and caught.value.detail["entity"] == "source_revision"
    store, _author = session_store(world.session)
    with store.read() as read, pytest.raises(IntegrityError) as direct:
        repo.get_current_revision(read, doc)
    assert direct.value.code is ErrorCode.INVALID_STORED_RECORD
    assert world.revision_row(rev2) == damaged_row


def test_the_context_query_never_loads_a_revision_other_than_the_quotations_own(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Instrumentation that detects reintroducing ``get_current_revision`` (or any second revision load) into the
    sequence-only path: it fails loudly, and ``get_revision`` may only be asked for the quotation's own revision."""
    doc, rev1, text1 = world.document(ASCII_TEXT)
    old_qid, old_anchor = world.quotation(doc, *span(text1, PHRASE))
    rev2 = world.newer_revision(doc, ASCII_TEXT.replace("claro", "firme"))
    current = current_revision_text(world.session, doc)
    new_qid, new_anchor = world.quotation(doc, *span(current.text, "Lo dicho"))
    loaded: list[RevisionId] = []
    real = repo.get_revision

    def recording(read: Any, revision_id: RevisionId) -> Any:
        loaded.append(revision_id)
        return real(read, revision_id)

    def forbidden(*_args: Any) -> Any:
        raise AssertionError("the current revision was loaded in full to learn its sequence")

    monkeypatch.setattr(repo, "get_revision", recording)
    monkeypatch.setattr(repo, "get_current_revision", forbidden)
    built: list[str] = []
    real_build = repo._revision  # the row builder every full revision load goes through

    def building(row: Any) -> Any:
        built.append(row[0])
        return real_build(row)

    monkeypatch.setattr(repo, "_revision", building)
    old = quotation_context(world.session, old_qid, old_anchor)
    assert loaded == [rev1] and built == [rev1] and (old.revision_seq, old.is_current_revision) == (1, False)
    loaded.clear()
    built.clear()
    new = quotation_context(world.session, new_qid, new_anchor)
    assert loaded == [rev2] and built == [rev2] and (new.revision_seq, new.is_current_revision) == (2, True)


@pytest.mark.parametrize("damage", DAMAGES)
def test_a_damaged_quotation_owning_revision_still_fails_when_a_newer_revision_is_intact(
    world: World, damage: str
) -> None:
    doc, rev1, text1 = world.document(ASCII_TEXT.replace("claro", "firme"))
    qid, anchor = world.quotation(doc, *span(text1, PHRASE.replace("claro", "firme")))
    rev2 = world.newer_revision(doc, "texto posterior " * 40)
    damage_revision(world, rev1, damage)
    damaged_row, newer_row = world.revision_row(rev1), world.revision_row(rev2)
    error = fails(world, qid, anchor, ErrorCode.INVALID_STORED_RECORD, IntegrityError)
    assert error.detail["entity"] == "source_revision" and error.entity_ids == (rev1,)
    assert "FIRME" not in str(error) and "participante" not in str(error)
    assert (world.revision_row(rev1), world.revision_row(rev2)) == (damaged_row, newer_row)


def test_when_both_revisions_are_damaged_the_quotations_own_revision_is_the_one_reported(world: World) -> None:
    doc, rev1, text1 = world.document(ASCII_TEXT.replace("claro", "firme"))
    qid, anchor = world.quotation(doc, *span(text1, PHRASE.replace("claro", "firme")))
    rev2 = world.newer_revision(doc, ASCII_TEXT.replace("claro", "vago"))
    damage_revision(world, rev1, "text_digest")
    damage_revision(world, rev2, "text_digest")
    error = fails(world, qid, anchor, ErrorCode.INVALID_STORED_RECORD, IntegrityError)
    assert error.entity_ids == (rev1,) and error.detail["field"] == "text_sha256"


def test_a_failing_sequence_lookup_fails_the_query_closed_after_the_own_revision_checks(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A missing or inconsistent sequence record is the established ``INVALID_STORED_RECORD`` (entity document or the
    repository's malformed-value error); it is only reached once every own-revision check passed, and no context
    text is produced."""
    doc, _rev, text = world.document(ASCII_TEXT)
    qid, anchor = world.quotation(doc, *span(text, PHRASE))
    for outcome in (None, 0):  # no sequence at all, or one below the quotation's own: inconsistent with the revision
        monkeypatch.setattr(repo, "get_current_revision_seq", lambda read, document_id, value=outcome: value)
        error = fails(world, qid, anchor, ErrorCode.INVALID_STORED_RECORD, IntegrityError)
        assert error.detail == {"entity": "document"} and error.entity_ids == (qid,)
    monkeypatch.undo()

    def malformed(read: Any, document_id: DocumentId) -> int:
        raise IntegrityError(
            ErrorCode.INVALID_STORED_RECORD,
            entity_ids=(document_id,),
            detail={"entity": "source_revision", "field": "seq", "reason": "not_integer"},
        )

    monkeypatch.setattr(repo, "get_current_revision_seq", malformed)
    error = fails(world, qid, anchor, ErrorCode.INVALID_STORED_RECORD, IntegrityError)
    assert error.detail["field"] == "seq"
    # an own-revision failure still wins over the sequence lookup, which is not even reached
    world.raw(("UPDATE quotation SET text_snapshot = ? WHERE id = ?", ("X" * len(PHRASE), qid)))
    fails(world, qid, anchor, ErrorCode.SNAPSHOT_MISMATCH, IntegrityError)


# --- deterministic precedence -------------------------------------------------------------------------------


def test_precedence_of_stored_damage_is_document_then_hash_then_range_then_snapshot(world: World) -> None:
    text_a = ASCII_TEXT
    doc, _rev, text = world.document(text_a)
    other, _r, _t = world.document("otro documento " * 30)
    start, end = span(text, PHRASE)
    fake = hashlib.sha256(b"no es el texto").hexdigest()
    new_end = len(text) + 10

    cases: list[tuple[str, dict[str, Any], tuple[ErrorCode, dict[str, Any]]]] = [
        (
            "all damaged",
            {
                "document_id": other,
                "revision_text_sha256": fake,
                "end_cp": new_end,
                "text_snapshot": "X" * (new_end - start),
            },
            (ErrorCode.REVISION_MISMATCH, {"reason": "document_id"}),
        ),
        (
            "hash, range, snapshot",
            {"revision_text_sha256": fake, "end_cp": new_end, "text_snapshot": "X" * (new_end - start)},
            (ErrorCode.REVISION_MISMATCH, {"reason": "text_sha256"}),
        ),
        (
            "range, snapshot",
            {"end_cp": new_end, "text_snapshot": "X" * (new_end - start)},
            (ErrorCode.RANGE_OUT_OF_BOUNDS, {"end": new_end, "cp_length": len(text)}),
        ),
        ("snapshot only", {"text_snapshot": "X" * (end - start)}, (ErrorCode.SNAPSHOT_MISMATCH, {})),
    ]
    for label, columns, (code, detail) in cases:
        qid, anchor = world.quotation(doc, start, end)
        assignments = ", ".join(f"{name} = ?" for name in columns)
        world.raw((f"UPDATE quotation SET {assignments} WHERE id = ?", (*columns.values(), qid)))
        stored = dataclasses.replace(
            anchor,
            text_sha256=columns.get("revision_text_sha256", anchor.text_sha256),
            end=CodePoint(columns.get("end_cp", end)),
        )
        error = fails(world, qid, stored, code, IntegrityError)
        assert dict(error.detail) == detail, label
        world.raw(("DELETE FROM quotation WHERE id = ?", (qid,)))


def test_precedence_of_the_request_checks(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    doc, rev, text = world.document(ASCII_TEXT)
    start, end = span(text, PHRASE)
    qid, anchor = world.quotation(doc, start, end)
    wrong = CpRange(RevisionId(new_id()), hashlib.sha256(b"otro").hexdigest(), CodePoint(0), CodePoint(5))
    # 1. an unknown quotation wins over a wrong anchor
    assert fails(world, QuotationId(new_id()), wrong, ErrorCode.REFERENCE_NOT_FOUND, ValidationError)
    # 2. every part of the anchor wrong: the revision id is named first, then the hash, then the range
    assert fails(world, qid, wrong, ErrorCode.REVISION_MISMATCH, ValidationError).detail == {"reason": "revision_id"}
    no_range = dataclasses.replace(anchor, text_sha256=wrong.text_sha256, start=wrong.start, end=wrong.end)
    assert fails(world, qid, no_range, ErrorCode.REVISION_MISMATCH, ValidationError).detail == {"reason": "text_sha256"}
    only_range = dataclasses.replace(anchor, start=wrong.start, end=wrong.end)
    assert fails(world, qid, only_range, ErrorCode.REVISION_MISMATCH, ValidationError).detail == {"reason": "range"}
    # 3. a wrong anchor is refused before the revision is read, even when that revision is damaged
    world.raw(("UPDATE source_revision SET text_sha256 = ? WHERE id = ?", (hashlib.sha256(b"x").hexdigest(), rev)))
    loads: list[RevisionId] = []
    real = repo.get_revision

    def recording(read: Any, revision_id: RevisionId) -> Any:
        loads.append(revision_id)
        return real(read, revision_id)

    monkeypatch.setattr(repo, "get_revision", recording)
    fails(world, qid, wrong, ErrorCode.REVISION_MISMATCH, ValidationError)
    assert loads == []
    # 4. a damaged revision wins over every comparison of stored data
    world.raw(("UPDATE quotation SET text_snapshot = ? WHERE id = ?", ("X" * (end - start), qid)))
    fails(world, qid, anchor, ErrorCode.INVALID_STORED_RECORD, IntegrityError)
    assert loads == [rev]


# --- Unicode ------------------------------------------------------------------------------------------------


def test_astral_characters_are_counted_as_code_points(world: World) -> None:
    doc, _rev, text = world.document(UNICODE_TEXT)
    start, end = span(text, "\U0001f600 y luego")
    assert end - start == len("\U0001f600 y luego") and len("\U0001f600".encode("utf-16-le")) == 4
    qid, anchor = world.quotation(doc, start, end)
    result = quotation_context(world.session, qid, anchor)
    assert result.text == "\U0001f600 y luego" and (result.anchor.start, result.anchor.end) == (start, end)
    assert result.before.text == text[start - 160 : start]
    assert_matches_oracle(result, text, start, end)


def test_combining_marks_and_zwj_sequences_are_exact_and_split_ends_are_reported(world: World) -> None:
    doc, rev, text = world.document(UNICODE_TEXT)
    cases = {
        "end splits the combining mark": span(text, "cafe"),
        "start splits the combining mark": (text.index("\u0301"), text.index("\u0301") + 4),
        "end splits the ZWJ sequence": (text.index(FAMILY) - 3, text.index(FAMILY) + 1),
        "start splits the ZWJ joiner": (text.index("\u200d"), text.index("\u200d") + 6),
        "whole ZWJ sequence": span(text, FAMILY),
        "two regional indicators, first only": (text.index("\U0001f1e8") - 2, text.index("\U0001f1e8") + 1),
        "ntilde as base plus mark": span(text, "nin\u0303o"),
    }
    for label, (start, end) in cases.items():
        qid, anchor = world.quotation(doc, start, end)
        result = quotation_context(world.session, qid, anchor)
        assert result.text == text[start:end], label
        assert_matches_oracle(result, text, start, end)
        edges = (result.before.edge, result.after.edge)
        bounds = GraphemeBoundaries(text, rev).boundaries
        assert edges[0] in bounds and edges[1] in bounds, label  # the window never starts or ends inside a cluster
    split_cases = {
        "end splits the combining mark": (SplitStatus.NOT_SPLIT, SplitStatus.SPLIT),
        "start splits the combining mark": (SplitStatus.SPLIT, SplitStatus.NOT_SPLIT),
    }
    for label, expected in split_cases.items():
        start, end = cases[label]
        qid, anchor = world.quotation(doc, start, end)
        result = quotation_context(world.session, qid, anchor)
        assert (result.start_split, result.end_split) == expected, label
        assert result.anchor == anchor  # never snapped to the cluster


def test_source_text_is_not_normalized(world: World) -> None:
    text = FILLER + "cafe\u0301 y caf\u00e9 " + FILLER  # decomposed first, composed second
    doc, _rev, stored = world.document(text)
    start, end = span(stored, "y ")
    qid, anchor = world.quotation(doc, start, end)
    result = quotation_context(world.session, qid, anchor)
    assert result.before.text.endswith("cafe\u0301 ") and "caf\u00e9" not in result.before.text
    assert result.after.text.startswith("caf\u00e9")
    assert result.before.text == stored[start - 160 : start]


# --- unavailable sides, empty context, undetermined splits --------------------------------------------------


def test_both_sides_unavailable_have_no_edge_and_no_text(world: World) -> None:
    doc, _rev, text = world.document(CJK_TEXT)
    qid, anchor = world.quotation(doc, 3000, 3010)
    result = quotation_context(world.session, qid, anchor)
    assert result.text == text[3000:3010]
    for side in (result.before, result.after):
        assert (side.status, side.edge, side.text) == (SideStatus.UNAVAILABLE, None, "")
    assert (result.start_split, result.end_split) == (SplitStatus.UNDETERMINED, SplitStatus.UNDETERMINED)
    assert result.anchor == anchor and result.window.work > 0


def test_one_side_unavailable_and_the_other_an_empty_context_at_the_end(world: World) -> None:
    doc, _rev, _text = world.document(CJK_TEXT)
    qid, anchor = world.quotation(doc, 5990, 6000)
    result = quotation_context(world.session, qid, anchor)
    assert result.before.status is SideStatus.UNAVAILABLE and result.before.edge is None and result.before.text == ""
    assert (result.after.status, result.after.edge, result.after.text) == (SideStatus.AVAILABLE, 6000, "")
    assert result.end_split is SplitStatus.NOT_SPLIT  # the end of the text is a boundary
    assert result.start_split is SplitStatus.UNDETERMINED


def test_empty_context_at_the_beginning_and_at_the_end_of_a_short_text(world: World) -> None:
    doc, _rev, text = world.document("hola mundo")
    qid, anchor = world.quotation(doc, 0, 10)
    result = quotation_context(world.session, qid, anchor)
    assert (result.before.status, result.before.edge, result.before.text) == (SideStatus.AVAILABLE, 0, "")
    assert (result.after.status, result.after.edge, result.after.text) == (SideStatus.AVAILABLE, 10, "")
    assert (result.start_split, result.end_split) == (SplitStatus.NOT_SPLIT, SplitStatus.NOT_SPLIT)
    qid2, anchor2 = world.quotation(doc, 2, 4)
    near = quotation_context(world.session, qid2, anchor2)
    assert (near.before.edge, near.before.text, near.after.edge, near.after.text) == (
        0,
        "ho",
        10,
        "mundo"[0:0] + text[4:],
    )


def test_a_quotation_near_the_start_has_a_short_before_side_and_a_full_after_side(world: World) -> None:
    doc, _rev, text = world.document(ASCII_TEXT)
    qid, anchor = world.quotation(doc, 40, 60)
    result = quotation_context(world.session, qid, anchor)
    assert (result.before.edge, result.before.text) == (0, text[:40])
    assert (result.after.edge, result.after.text) == (220, text[60:220])
    assert_matches_oracle(result, text, 40, 60)


# --- transaction behaviour ----------------------------------------------------------------------------------


def _spy_store(world: World, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Count read and write transactions, nesting depth and which read handle every repository call received."""
    store, _author = session_store(world.session)
    seen: dict[str, Any] = {
        "reads": 0,
        "writes": 0,
        "depth": 0,
        "max_depth": 0,
        "handles": [],
        "active": [],
        "calls": [],
    }
    real_read, real_write = ProjectStore.read, ProjectStore.transaction

    def read(self: ProjectStore) -> Any:
        seen["reads"] += 1

        class Counted:
            def __enter__(inner) -> Any:
                seen["depth"] += 1
                seen["max_depth"] = max(seen["max_depth"], seen["depth"])
                inner.context = real_read(self)
                return inner.context.__enter__()

            def __exit__(inner, *exc: Any) -> Any:
                seen["depth"] -= 1
                return inner.context.__exit__(*exc)

        return Counted()

    def write(self: ProjectStore) -> Any:
        seen["writes"] += 1
        return real_write(self)

    monkeypatch.setattr(ProjectStore, "read", read)
    monkeypatch.setattr(ProjectStore, "transaction", write)
    for name in ("get_quotation", "get_revision", "get_current_revision_seq", "get_current_revision"):
        monkeypatch.setattr(repo, name, _watch(getattr(repo, name), seen, name))
    assert store is not None
    return seen


def _watch(function: Callable[..., Any], seen: dict[str, Any], name: str) -> Callable[..., Any]:
    def wrapper(read: Any, *args: Any) -> Any:
        seen["calls"].append((name, *args))
        seen["handles"].append(read)
        seen["active"].append(read.active and seen["depth"] == 1)
        return function(read, *args)

    return wrapper


def test_success_uses_exactly_one_read_transaction_and_no_write(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    doc, _rev, text = world.document(ASCII_TEXT)
    qid, anchor = world.quotation(doc, *span(text, PHRASE))
    world.newer_revision(doc, ASCII_TEXT.replace("claro", "firme"))
    seen = _spy_store(world, monkeypatch)
    quotation_context(world.session, qid, anchor)
    assert (seen["reads"], seen["writes"], seen["max_depth"], seen["depth"]) == (1, 0, 1, 0)
    assert len(seen["handles"]) == 3 and all(handle is seen["handles"][0] for handle in seen["handles"])
    assert all(seen["active"])  # every repository call ran inside the one open transaction
    # the sequence is metadata: the full loader of the current revision is never used, and the only revision loaded
    # is the quotation's own
    assert [call[0] for call in seen["calls"]] == ["get_quotation", "get_revision", "get_current_revision_seq"]
    assert seen["calls"][1][1:] == (anchor.revision_id,) and seen["calls"][2][1:] == (doc,)


@pytest.mark.parametrize("failure", ["missing", "mismatch", "damaged_revision"])
def test_failures_also_use_one_read_transaction_and_no_write(
    world: World, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    doc, rev, text = world.document(ASCII_TEXT)
    qid, anchor = world.quotation(doc, *span(text, PHRASE))
    if failure == "damaged_revision":
        world.raw(("UPDATE source_revision SET text_sha256 = ? WHERE id = ?", (hashlib.sha256(b"x").hexdigest(), rev)))
    request = {
        "missing": (QuotationId(new_id()), anchor),
        "mismatch": (qid, dataclasses.replace(anchor, start=CodePoint(anchor.start + 1))),
        "damaged_revision": (qid, anchor),
    }[failure]
    seen = _spy_store(world, monkeypatch)
    with pytest.raises(AppError):
        quotation_context(world.session, *request)
    assert (seen["reads"], seen["writes"], seen["max_depth"], seen["depth"]) == (1, 0, 1, 0)


def test_the_query_does_not_write_and_leaves_the_file_identical(world: World) -> None:
    doc, _rev, text = world.document(UNICODE_TEXT)
    qid, anchor = world.quotation(doc, *span(text, "cafe"))
    world.newer_revision(doc, "algo nuevo " * 30)
    before = (world.project_bytes_digest(), world.row_counts(), sorted(p.name for p in world.path.parent.iterdir()))
    for _ in range(3):
        quotation_context(world.session, qid, anchor)
    assert (
        world.project_bytes_digest(),
        world.row_counts(),
        sorted(p.name for p in world.path.parent.iterdir()),
    ) == before


def test_no_write_can_commit_inside_the_read_snapshot(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """Between the quotation read and the current-sequence read an outside writer tries to add a newer revision and
    to change the quotation. Its COMMIT is blocked by the read transaction's shared lock, so the result describes one
    consistent state (still the current revision, original snapshot)."""
    doc, rev, text = world.document(ASCII_TEXT)
    qid, anchor = world.quotation(doc, *span(text, PHRASE))
    outsider = sqlite3.connect(world.path, timeout=0, isolation_level=None)
    attempts: list[str] = []
    real = repo.get_current_revision_seq

    def interleaving(read: Any, document_id: DocumentId) -> Any:
        outsider.execute("BEGIN IMMEDIATE")
        outsider.execute("UPDATE quotation SET comment = 'cambiado' WHERE id = ?", (qid,))
        outsider.execute(
            "INSERT INTO source_revision SELECT ?, document_id, 2, original_bytes, original_sha256, original_filename,"
            " source_format, extractor_version, encoding, had_bom, eol_style, text, text_sha256, cp_length, nfc_stable,"
            " created_at FROM source_revision WHERE id = ?",
            (new_id(), rev),
        )
        try:
            outsider.execute("COMMIT")
            attempts.append("committed")
        except sqlite3.OperationalError:
            outsider.execute("ROLLBACK")
            attempts.append("blocked")
        return real(read, document_id)

    monkeypatch.setattr(repo, "get_current_revision_seq", interleaving)
    try:
        result = quotation_context(world.session, qid, anchor)
    finally:
        monkeypatch.undo()
        outsider.close()
    assert attempts == ["blocked"]
    assert result.is_current_revision and result.revision_seq == 1 and result.text == PHRASE
    assert world.row_counts()["source_revision"] == 1  # nothing was committed


# --- hashing and privacy ------------------------------------------------------------------------------------


def test_the_revision_text_is_hashed_by_the_repository_and_again_by_the_context_engine(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Pinned for the evidence document: the integrity checks of the quotation's own revision are not skipped for
    speed. Its text is hashed once while the repository loads it and once by ``context_window``. The current sequence
    is metadata (A9.3b.1): no other revision text is loaded, so none is hashed, whether the quotation's revision is the
    current one or a historical one."""
    doc, _rev, text = world.document(ASCII_TEXT)
    qid, anchor = world.quotation(doc, *span(text, PHRASE))
    hashed: list[str] = []

    def counting(real: Callable[[str], str]) -> Callable[[str], str]:
        def wrapper(value: str) -> str:
            hashed.append(value)
            return real(value)

        return wrapper

    monkeypatch.setattr(records, "sha256_text", counting(getattr(records, "sha256_text")))  # noqa: B009
    monkeypatch.setattr(text_context, "sha256_text", counting(getattr(text_context, "sha256_text")))  # noqa: B009
    quotation_context(world.session, qid, anchor)
    assert hashed == [text, text]  # repository (revision), engine; the current row is not loaded a second time
    newer = ASCII_TEXT.replace("claro", "firme")
    world.newer_revision(doc, newer)
    hashed.clear()
    quotation_context(world.session, qid, anchor)
    assert hashed == [text, text] and newer not in hashed  # the newest text is neither loaded nor hashed


def test_failures_and_logs_carry_no_research_text(world: World, caplog: pytest.LogCaptureFixture) -> None:
    secret_text = FILLER + SECRET + FILLER
    doc, rev, text = world.document(secret_text)
    start, end = span(text, SECRET)
    qid, anchor = world.quotation(doc, start, end)
    caplog.set_level(logging.DEBUG)
    quotation_context(world.session, qid, anchor)
    problems: list[AppError] = []
    world.raw(("UPDATE quotation SET text_snapshot = ? WHERE id = ?", ("X" * (end - start), qid)))
    problems.append(fails(world, qid, anchor, ErrorCode.SNAPSHOT_MISMATCH, IntegrityError))
    problems.append(
        fails(
            world,
            qid,
            dataclasses.replace(anchor, start=CodePoint(start + 1)),
            ErrorCode.REVISION_MISMATCH,
            ValidationError,
        )
    )
    world.raw(("UPDATE source_revision SET text_sha256 = ? WHERE id = ?", (hashlib.sha256(b"x").hexdigest(), rev)))
    problems.append(fails(world, qid, anchor, ErrorCode.INVALID_STORED_RECORD, IntegrityError))
    for error in problems:
        assert "clinica" not in str(error) and "participante" not in str(error) and SECRET not in repr(error.detail)
    assert "participante" not in caplog.text and "cl\u00ednica" not in caplog.text


def test_the_module_exposes_only_the_query_and_its_dto() -> None:
    public = {name for name in vars(context_module) if not name.startswith("_")}
    assert {"QuotationContext", "quotation_context"} <= public
