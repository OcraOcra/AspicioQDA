"""Stage A9.3c1: the worker request ``LoadQuotationContext`` (transport only).

A real ``SessionWorker`` thread is driven directly: requests are submitted and the ``Reply`` objects collected on the
GUI thread. Synthetic projects only, under pytest's ``tmp_path``. The expectations are what ``quotation_context`` itself
returns when called on the same stored project from the test thread (before the worker takes the project lock), so a
worker that changed, truncated, dropped or translated anything would differ. Damage is applied through a raw second
connection while the worker holds the project open (as an external tool could; opening an already damaged project is
refused earlier by the storage checks). Nothing here touches the window's freshness logic: that is A9.3c2. The two
window tests only show that the existing project-generation protection already covers the new request.
"""

import dataclasses
import hashlib
import logging
import sqlite3
import threading
import typing
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtWidgets import QApplication

from aspicioqda.app.commands import create_quotation, import_text_document
from aspicioqda.app.context import QuotationContext, quotation_context
from aspicioqda.app.queries import current_revision_text
from aspicioqda.app.session import ProjectSession, SessionOpened, session_store
from aspicioqda.domain.errors import AppError, ErrorCode, ValidationError
from aspicioqda.domain.ids import CodeId, DocumentId, QuotationId, RevisionId, new_id
from aspicioqda.domain.offsets import CodePoint, CpRange
from aspicioqda.domain.retrieval_filter import RetrievalFilter
from aspicioqda.storage.connection import ProjectStore
from aspicioqda.text.context import CONTEXT_WIDTH
from aspicioqda.ui import worker as worker_module
from aspicioqda.ui.main_window import MainWindow
from aspicioqda.ui.worker import (
    CloseProject,
    ErrorInfo,
    LoadCodeRetrieval,
    LoadDocuments,
    LoadQuotationContext,
    OpenProject,
    ProjectOpened,
    Reply,
    Request,
    SessionWorker,
)

from .conftest import FakePrompts, wait_until

O_ACUTE = "\N{LATIN SMALL LETTER O WITH ACUTE}"
I_ACUTE = "\N{LATIN SMALL LETTER I WITH ACUTE}"
FILLER = "relleno de texto corriente " * 20  # 520 ASCII code points: the context on both sides is full and exact
PHRASE = "participante fue claro"
SECRET = f"La participante 7 cont{O_ACUTE} un secreto de la cl{I_ACUTE}nica"
TEXT = FILLER + "Lo dicho por la participante fue claro y firme. " + FILLER + SECRET + " " + FILLER
NEWER = TEXT.replace("claro", "firme")


@dataclass
class Built:
    """A synthetic project on disk (closed, so the worker can open it) and what was stored in it."""

    path: Path
    document: DocumentId
    old_revision: RevisionId
    new_revision: RevisionId
    old_text: str
    new_text: str
    old_quotation: QuotationId  # on revision 1, which is no longer the current one
    old_anchor: CpRange
    new_quotation: QuotationId  # on revision 2, the current one
    new_anchor: CpRange

    def raw(self, *statements: tuple[str, tuple[Any, ...]]) -> None:
        """Damage the project from outside the application (foreign keys off)."""
        conn = sqlite3.connect(self.path, isolation_level=None)
        try:
            conn.execute("PRAGMA foreign_keys = OFF")
            for sql, parameters in statements:
                conn.execute(sql, parameters)
        finally:
            conn.close()

    def digest(self) -> str:
        return hashlib.sha256(self.path.read_bytes()).hexdigest()

    def counts(self) -> dict[str, int]:
        conn = sqlite3.connect(f"file:{self.path.as_posix()}?mode=ro", uri=True)
        try:
            return {
                table: conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                for table in ("document", "source_revision", "quotation", "coding", "code", "author")
            }
        finally:
            conn.close()


def _span(text: str, needle: str) -> tuple[int, int]:
    first = text.index(needle)
    return first, first + len(needle)


@pytest.fixture
def built(tmp_path: Path) -> Built:
    folder = tmp_path / "proyectos"
    folder.mkdir()
    path = folder / "estudio.aspicio"
    sources = tmp_path / "fuentes"
    sources.mkdir()
    created = ProjectSession.create(path, project_name="Proyecto sintetico", author_name="Autora sintetica")
    assert isinstance(created, SessionOpened), created
    session = created.session
    try:
        source = sources / "uno.txt"
        source.write_bytes(TEXT.encode())
        document = import_text_document(session, source).document_id
        first = current_revision_text(session, document)
        assert first.text == TEXT
        start, end = _span(TEXT, PHRASE)
        old_qid = create_quotation(session, document, start, end).quotation_id
        old_anchor = CpRange(first.revision_id, first.text_sha256, CodePoint(start), CodePoint(end))
        # a later revision (no M1 command creates one): the first quotation becomes a historical one
        store, _author = session_store(session)
        newer = RevisionId(new_id())
        raw = NEWER.encode()
        with store.transaction() as tx:
            tx.execute(
                "INSERT INTO source_revision SELECT ?, document_id, ?, ?, ?, original_filename, source_format,"
                " extractor_version, encoding, had_bom, eol_style, ?, ?, ?, nfc_stable, created_at"
                " FROM source_revision WHERE id = ?",
                (
                    newer,
                    first.seq + 1,
                    raw,
                    hashlib.sha256(raw).hexdigest(),
                    NEWER,
                    hashlib.sha256(NEWER.encode("utf-8")).hexdigest(),
                    len(NEWER),
                    first.revision_id,
                ),
            )
        second = current_revision_text(session, document)
        assert second.revision_id == newer and second.seq == 2
        nstart, nend = _span(NEWER, "Lo dicho")
        new_qid = create_quotation(session, document, nstart, nend).quotation_id
        new_anchor = CpRange(second.revision_id, second.text_sha256, CodePoint(nstart), CodePoint(nend))
        return Built(path, document, first.revision_id, newer, TEXT, NEWER, old_qid, old_anchor, new_qid, new_anchor)
    finally:
        session.close()


def direct(path: Path, quotation_id: QuotationId, anchor: CpRange) -> QuotationContext | AppError:
    """What the application query itself gives for this project, on the calling (test) thread."""
    opened = ProjectSession.open(path)
    assert isinstance(opened, SessionOpened), opened
    try:
        try:
            return quotation_context(opened.session, quotation_id, anchor)
        except AppError as exc:
            return exc
    finally:
        opened.session.close()


class Harness:
    """A started ``SessionWorker`` and the replies it has sent (collected on the GUI thread)."""

    def __init__(self, qapp: QApplication) -> None:
        self.qapp = qapp
        self.worker = SessionWorker()
        self.replies: dict[int, Reply] = {}
        self.order: list[int] = []
        self.worker.replied.connect(self._collect)
        self.worker.start()

    def _collect(self, reply: Reply) -> None:
        self.replies[reply.request_id] = reply
        self.order.append(reply.request_id)

    def call(self, request: Request) -> Reply:
        request_id = self.worker.submit(request)
        wait_until(self.qapp, lambda: request_id in self.replies)
        return self.replies[request_id]

    def open(self, path: Path) -> None:
        reply = self.call(OpenProject(path))
        assert reply.error is None and isinstance(reply.value, ProjectOpened), reply.error

    def context(self, quotation_id: QuotationId, anchor: CpRange) -> Reply:
        return self.call(LoadQuotationContext(quotation_id, anchor))

    def stop(self) -> None:
        self.worker.shutdown()
        assert self.worker.isFinished()


@pytest.fixture
def harness(qapp: QApplication) -> Iterator[Harness]:
    result = Harness(qapp)
    yield result
    result.stop()


@dataclass
class Expected:
    """The application results for the two valid quotations, computed here before the worker takes the project lock."""

    new: QuotationContext
    old: QuotationContext


@pytest.fixture
def expected(built: Built) -> Expected:
    new = direct(built.path, built.new_quotation, built.new_anchor)
    old = direct(built.path, built.old_quotation, built.old_anchor)
    assert isinstance(new, QuotationContext) and isinstance(old, QuotationContext)
    return Expected(new, old)


@pytest.fixture
def opened(harness: Harness, built: Built, expected: Expected) -> Harness:
    harness.open(built.path)
    return harness


def _refusal(code: ErrorCode, reason: str | None, integrity: bool) -> ErrorInfo:
    return ErrorInfo("refusal", code.value, reason, None, integrity)


# --- successful requests ------------------------------------------------------------------------------------------


def test_a_current_revision_request_returns_the_application_dto(
    opened: Harness, built: Built, expected: Expected
) -> None:
    request = LoadQuotationContext(built.new_quotation, built.new_anchor)
    reply = opened.call(request)
    assert reply.error is None and reply.request is request
    assert type(reply.value) is QuotationContext
    assert reply.value == expected.new
    assert (reply.value.revision_id, reply.value.revision_seq, reply.value.is_current_revision) == (
        built.new_revision,
        2,
        True,
    )


def test_a_historical_revision_request_keeps_its_own_revision_authoritative(
    opened: Harness, built: Built, expected: Expected
) -> None:
    reply = opened.context(built.old_quotation, built.old_anchor)
    assert reply.error is None and type(reply.value) is QuotationContext
    assert reply.value == expected.old
    assert (reply.value.revision_id, reply.value.revision_seq, reply.value.is_current_revision) == (
        built.old_revision,
        1,
        False,
    )
    start, end = _span(built.old_text, PHRASE)  # cut from the quotation's own (older) text, not from the newest
    assert reply.value.before.text == built.old_text[start - CONTEXT_WIDTH : start]
    assert reply.value.after.text == built.old_text[end : end + CONTEXT_WIDTH]


def test_the_typed_anchor_reaches_the_query_unchanged(
    opened: Harness, built: Built, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[tuple[QuotationId, CpRange]] = []
    real = quotation_context

    def spy(session: ProjectSession, quotation_id: QuotationId, anchor: CpRange) -> QuotationContext:
        seen.append((quotation_id, anchor))
        return real(session, quotation_id, anchor)

    monkeypatch.setattr("aspicioqda.ui.worker.quotation_context", spy)
    request = LoadQuotationContext(built.old_quotation, built.old_anchor)
    reply = opened.call(request)
    assert reply.error is None
    assert len(seen) == 1 and seen[0][0] == built.old_quotation
    assert seen[0][1] is built.old_anchor  # the very object: nothing rebuilt, rounded or converted to integers
    assert type(seen[0][1]) is CpRange
    assert (seen[0][1].revision_id, seen[0][1].text_sha256) == (
        built.old_anchor.revision_id,
        built.old_anchor.text_sha256,
    )
    assert isinstance(reply.value, QuotationContext) and reply.value.anchor == built.old_anchor
    assert reply.request is request and isinstance(reply.request, LoadQuotationContext)
    assert reply.request.anchor is built.old_anchor


def test_the_reply_text_and_dto_are_not_transformed_or_truncated(opened: Harness, built: Built) -> None:
    reply = opened.context(built.new_quotation, built.new_anchor)
    value = reply.value
    assert isinstance(value, QuotationContext)
    start, end = _span(built.new_text, "Lo dicho")
    assert value.text == "Lo dicho" == built.new_text[start:end]
    assert value.width == CONTEXT_WIDTH == 160
    assert value.before.text == built.new_text[start - 160 : start]  # the full side, not shortened for transport
    assert value.after.text == built.new_text[end : end + 160]
    assert len(value.before.text) == len(value.after.text) == 160
    assert dataclasses.is_dataclass(value) and type(value).__dataclass_params__.frozen  # type: ignore[attr-defined]
    with pytest.raises(dataclasses.FrozenInstanceError):
        value.text = "otro"  # type: ignore[misc]
    again = opened.context(built.new_quotation, built.new_anchor)
    assert again.value == value and again.value is not value  # a fresh immutable DTO per request


def test_the_request_is_a_frozen_member_of_the_union() -> None:
    assert LoadQuotationContext in typing.get_args(Request.__value__)
    assert LoadQuotationContext.__dataclass_params__.frozen  # type: ignore[attr-defined]
    assert [f.name for f in dataclasses.fields(LoadQuotationContext)] == ["quotation_id", "anchor"]
    anchor = CpRange(RevisionId(new_id()), "0" * 64, CodePoint(0), CodePoint(1))
    request = LoadQuotationContext(QuotationId(new_id()), anchor)
    with pytest.raises(dataclasses.FrozenInstanceError):
        request.anchor = anchor  # type: ignore[misc]


def test_replies_echo_their_request_and_arrive_in_submission_order(opened: Harness, built: Built) -> None:
    """The worker never judges freshness: it answers every request, in order, with the request it answers."""
    requests: list[Request] = [
        LoadQuotationContext(built.old_quotation, built.old_anchor),
        LoadQuotationContext(built.new_quotation, built.new_anchor),
        LoadQuotationContext(built.old_quotation, built.old_anchor),
    ]
    ids = [opened.worker.submit(request) for request in requests]
    wait_until(opened.qapp, lambda: all(i in opened.replies for i in ids))
    assert ids == sorted(ids) and len(set(ids)) == len(ids)
    assert [i for i in opened.order if i in ids] == ids
    for request_id, request in zip(ids, requests, strict=True):
        assert opened.replies[request_id].request is request  # identity: what the window will match against
    assert opened.replies[ids[0]].value == opened.replies[ids[2]].value  # equal requests, equal replies
    assert opened.replies[ids[0]].value != opened.replies[ids[1]].value


# --- thread, connection and transaction ownership -----------------------------------------------------------------


def test_the_query_runs_on_the_worker_thread_that_owns_the_session_and_the_connection(
    opened: Harness, built: Built, monkeypatch: pytest.MonkeyPatch
) -> None:
    gui = threading.get_ident()
    seen: list[dict[str, int]] = []
    real = quotation_context

    def spy(session: ProjectSession, quotation_id: QuotationId, anchor: CpRange) -> QuotationContext:
        store, _author = session_store(session)
        seen.append(
            {
                "running": threading.get_ident(),
                "session_owner": session._thread,
                "store_owner": store._thread,
                "lock_owner": session._lock._thread,
            }
        )
        return real(session, quotation_id, anchor)

    monkeypatch.setattr("aspicioqda.ui.worker.quotation_context", spy)
    assert opened.context(built.new_quotation, built.new_anchor).error is None
    assert opened.context(built.old_quotation, built.old_anchor).error is None
    assert len(seen) == 2
    for facts in seen:
        assert facts["running"] == facts["session_owner"] == facts["store_owner"] == facts["lock_owner"]
        assert facts["running"] != gui  # never the GUI thread
    assert seen[0]["running"] == seen[1]["running"]  # one worker thread for every request


def test_the_gui_thread_cannot_use_the_worker_session(
    opened: Harness, built: Built, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The guard the design relies on: the session the worker holds refuses any other thread."""
    captured: list[ProjectSession] = []
    real = quotation_context

    def spy(session: ProjectSession, quotation_id: QuotationId, anchor: CpRange) -> QuotationContext:
        captured.append(session)
        return real(session, quotation_id, anchor)

    monkeypatch.setattr("aspicioqda.ui.worker.quotation_context", spy)
    assert opened.context(built.new_quotation, built.new_anchor).error is None
    with pytest.raises(AppError) as caught:  # called here, on the GUI thread
        quotation_context(captured[0], built.new_quotation, built.new_anchor)
    assert caught.value.code is ErrorCode.WRONG_THREAD


def _spy_transactions(monkeypatch: pytest.MonkeyPatch) -> dict[str, int]:
    seen = {"reads": 0, "writes": 0, "depth": 0, "max_depth": 0}
    real_read = ProjectStore.read

    def read(self: ProjectStore) -> Any:
        seen["reads"] += 1
        seen["depth"] += 1
        seen["max_depth"] = max(seen["max_depth"], seen["depth"])
        inner = real_read(self)

        class Counted:
            def __enter__(_self) -> Any:
                return inner.__enter__()

            def __exit__(_self, *exc: Any) -> Any:
                try:
                    return inner.__exit__(*exc)
                finally:
                    seen["depth"] -= 1

        return Counted()

    def write(self: ProjectStore) -> Any:
        seen["writes"] += 1
        raise AssertionError("a context request must not open a write transaction")

    monkeypatch.setattr(ProjectStore, "read", read)
    monkeypatch.setattr(ProjectStore, "transaction", write)
    return seen


def test_exactly_one_read_transaction_per_query_and_no_write(
    opened: Harness, built: Built, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = _spy_transactions(monkeypatch)
    for quotation, anchor in ((built.new_quotation, built.new_anchor), (built.old_quotation, built.old_anchor)):
        before = dict(seen)
        assert opened.context(quotation, anchor).error is None
        assert (seen["reads"] - before["reads"], seen["writes"], seen["depth"]) == (1, 0, 0)
    assert seen["max_depth"] == 1  # never a nested read transaction


def test_failures_also_use_one_read_transaction_and_no_write(
    opened: Harness, built: Built, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = _spy_transactions(monkeypatch)
    stale = dataclasses.replace(built.new_anchor, end=CodePoint(built.new_anchor.end + 1))
    missing = opened.context(QuotationId(new_id()), built.new_anchor)
    mismatch = opened.context(built.new_quotation, stale)
    assert missing.error is not None and mismatch.error is not None
    assert (seen["reads"], seen["writes"], seen["depth"], seen["max_depth"]) == (2, 0, 0, 1)


def test_requests_leave_the_project_file_and_rows_identical(opened: Harness, built: Built) -> None:
    before = (built.digest(), built.counts(), sorted(p.name for p in built.path.parent.iterdir()))
    for _ in range(3):
        opened.context(built.new_quotation, built.new_anchor)
        opened.context(built.old_quotation, built.old_anchor)
        opened.context(QuotationId(new_id()), built.new_anchor)
    assert (built.digest(), built.counts(), sorted(p.name for p in built.path.parent.iterdir())) == before


# --- ValidationError and IntegrityError transport -----------------------------------------------------------------


def test_a_missing_quotation_is_a_validation_refusal(harness: Harness, built: Built) -> None:
    unknown = QuotationId(new_id())
    assert type(direct(built.path, unknown, built.new_anchor)) is ValidationError
    harness.open(built.path)
    reply = harness.context(unknown, built.new_anchor)
    assert reply.value is None
    assert reply.error == _refusal(ErrorCode.REFERENCE_NOT_FOUND, None, False)


@pytest.mark.parametrize("field", ["revision_id", "text_sha256", "range"])
def test_a_mismatched_anchor_is_a_validation_refusal(harness: Harness, built: Built, field: str) -> None:
    anchor = built.new_anchor
    wrong = {
        "revision_id": dataclasses.replace(anchor, revision_id=built.old_revision),
        "text_sha256": dataclasses.replace(anchor, text_sha256=hashlib.sha256(b"otro").hexdigest()),
        "range": dataclasses.replace(anchor, start=CodePoint(anchor.start + 1)),
    }[field]
    assert type(direct(built.path, built.new_quotation, wrong)) is ValidationError
    harness.open(built.path)
    reply = harness.context(built.new_quotation, wrong)
    assert reply.value is None
    assert reply.error == _refusal(ErrorCode.REVISION_MISMATCH, field, False)


def test_the_anchor_of_another_revision_is_not_substituted(opened: Harness, built: Built) -> None:
    """A historical quotation asked with the newest revision's anchor is refused, never answered from either one."""
    reply = opened.context(built.old_quotation, built.new_anchor)
    assert reply.value is None
    assert reply.error == _refusal(ErrorCode.REVISION_MISMATCH, "revision_id", False)


DAMAGES: dict[str, str] = {
    "text": "UPDATE source_revision SET text = replace(text, 'Lo dicho', 'LO DICHO') WHERE id = ?",
    "text_digest": f"UPDATE source_revision SET text_sha256 = '{'a' * 64}' WHERE id = ?",
    "cp_length_column": "UPDATE source_revision SET cp_length = cp_length + 1, text = text || 'x' WHERE id = ?",
    "original_digest": f"UPDATE source_revision SET original_sha256 = '{'b' * 64}' WHERE id = ?",
}


@pytest.mark.parametrize("damage", sorted(DAMAGES))
def test_a_damaged_revision_is_an_integrity_failure_not_an_empty_success(
    opened: Harness, built: Built, damage: str
) -> None:
    """The project is damaged from outside while the worker holds it open (opening a damaged project is refused
    earlier, by the storage checks); the damage is found by the query itself."""
    built.raw((DAMAGES[damage], (built.new_revision,)))
    after_damage = built.digest()
    reply = opened.context(built.new_quotation, built.new_anchor)
    assert reply.value is None  # no empty or partial context stands in for the failure
    assert reply.error is not None
    assert reply.error.category == "refusal" and reply.error.integrity is True
    assert reply.error.code == "INVALID_STORED_RECORD"
    assert reply.error.refusal_kind is None
    assert "LO DICHO" not in repr(reply.error) and "participante" not in repr(reply.error)
    # nothing was repaired or written, and a request that does not need the damaged revision still works
    assert built.digest() == after_damage
    healthy = opened.context(built.old_quotation, built.old_anchor)
    assert healthy.error is None and isinstance(healthy.value, QuotationContext)


@pytest.mark.parametrize("variant", ["snapshot", "range_out_of_bounds", "other_document", "missing_revision"])
def test_stored_damage_is_flagged_as_integrity(opened: Harness, built: Built, variant: str) -> None:
    new_end = len(built.new_text) + 10
    code, reason, anchor, statement = {
        "snapshot": (
            ErrorCode.SNAPSHOT_MISMATCH,
            None,
            built.new_anchor,
            ("UPDATE quotation SET text_snapshot = 'XXXXXXXX' WHERE id = ?", (built.new_quotation,)),
        ),
        "range_out_of_bounds": (
            ErrorCode.RANGE_OUT_OF_BOUNDS,
            None,
            dataclasses.replace(built.new_anchor, end=CodePoint(new_end)),
            (
                "UPDATE quotation SET end_cp = ?, text_snapshot = ? WHERE id = ?",
                (new_end, built.new_text[built.new_anchor.start :] + "x" * 10, built.new_quotation),
            ),
        ),
        "other_document": (
            ErrorCode.REVISION_MISMATCH,
            "document_id",
            built.new_anchor,
            ("UPDATE quotation SET document_id = ? WHERE id = ?", (DocumentId(new_id()), built.new_quotation)),
        ),
        "missing_revision": (
            ErrorCode.REFERENCE_NOT_FOUND,
            None,
            built.old_anchor,
            ("DELETE FROM source_revision WHERE id = ?", (built.old_revision,)),
        ),
    }[variant]
    quotation = built.old_quotation if variant == "missing_revision" else built.new_quotation
    built.raw(statement)
    reply = opened.context(quotation, anchor)
    assert reply.value is None
    assert reply.error == _refusal(code, reason, True)


def test_integrity_and_validation_failures_with_the_same_code_and_reason_stay_distinguishable(
    opened: Harness, built: Built
) -> None:
    """``REVISION_MISMATCH`` / ``text_sha256`` is both a stale request (the caller holds an old hash) and a damaged
    project (the stored quotation hash disagrees with its revision); ``REFERENCE_NOT_FOUND`` / no reason is both an
    unknown quotation and a missing source revision. Only ``ErrorInfo.integrity`` tells the window which."""
    fake = hashlib.sha256(b"no es el texto").hexdigest()
    stale = dataclasses.replace(built.new_anchor, text_sha256=fake)
    request_stale = opened.context(built.new_quotation, stale)
    unknown = opened.context(QuotationId(new_id()), built.new_anchor)
    built.raw(
        ("UPDATE quotation SET revision_text_sha256 = ? WHERE id = ?", (fake, built.new_quotation)),
        ("DELETE FROM source_revision WHERE id = ?", (built.old_revision,)),
    )
    damaged = opened.context(built.new_quotation, stale)  # the caller read the damaged row: anchors agree
    missing_revision = opened.context(built.old_quotation, built.old_anchor)
    assert request_stale.error == _refusal(ErrorCode.REVISION_MISMATCH, "text_sha256", False)
    assert damaged.error == _refusal(ErrorCode.REVISION_MISMATCH, "text_sha256", True)
    assert unknown.error == _refusal(ErrorCode.REFERENCE_NOT_FOUND, None, False)
    assert missing_revision.error == _refusal(ErrorCode.REFERENCE_NOT_FOUND, None, True)
    assert request_stale.error != damaged.error and unknown.error != missing_revision.error


def test_the_integrity_flag_is_set_for_no_other_error(opened: Harness, built: Built) -> None:
    assert ErrorInfo("refusal", "X", None).integrity is False  # the default: every existing construction is unchanged
    no_code = opened.call(worker_module.LoadFilteredCodeRetrieval(CodeId(new_id()), True, RetrievalFilter()))
    assert no_code.error == ErrorInfo("refusal", "REFERENCE_NOT_FOUND", None)  # equal to the pre-A9.3c1 value
    assert no_code.error is not None and no_code.error.integrity is False
    other = opened.context(QuotationId(new_id()), built.new_anchor).error
    assert other is not None and other.integrity is False


def test_a_request_with_an_untyped_anchor_is_an_internal_error_not_an_empty_success(
    opened: Harness, built: Built
) -> None:
    reply = opened.call(LoadQuotationContext(built.new_quotation, (0, 5)))  # type: ignore[arg-type]
    assert reply.value is None
    assert reply.error == ErrorInfo("internal", "INTERNAL", "not_an_anchor")
    assert opened.context(built.new_quotation, built.new_anchor).error is None  # the worker keeps serving


# --- generation, project close and the other requests -------------------------------------------------------------


def test_without_an_open_project_the_request_fails_with_the_standard_internal_error(
    harness: Harness, built: Built
) -> None:
    reply = harness.context(built.new_quotation, built.new_anchor)
    assert reply.value is None
    assert reply.error == ErrorInfo("internal", "INTERNAL", "no_open_project")


def test_closing_and_reopening_the_project(opened: Harness, built: Built, expected: Expected) -> None:
    assert opened.context(built.new_quotation, built.new_anchor).value == expected.new
    assert opened.call(CloseProject()).error is None
    closed = opened.context(built.new_quotation, built.new_anchor)
    assert closed.value is None and closed.error == ErrorInfo("internal", "INTERNAL", "no_open_project")
    opened.open(built.path)
    assert opened.context(built.new_quotation, built.new_anchor).value == expected.new


def test_a_queued_request_is_answered_before_the_shutdown_closes_the_project(opened: Harness, built: Built) -> None:
    request_id = opened.worker.submit(LoadQuotationContext(built.new_quotation, built.new_anchor))
    opened.worker.begin_shutdown()
    with pytest.raises(RuntimeError):
        opened.worker.submit(LoadQuotationContext(built.new_quotation, built.new_anchor))  # nothing new is accepted
    opened.worker.wait()
    wait_until(opened.qapp, lambda: request_id in opened.replies)
    reply = opened.replies[request_id]
    assert reply.error is None and isinstance(reply.value, QuotationContext)  # it ran, in order, before the close
    assert opened.worker.isFinished()


def test_existing_requests_are_unaffected(opened: Harness, built: Built) -> None:
    documents = opened.call(LoadDocuments())
    assert documents.error is None and isinstance(documents.value, tuple) and len(documents.value) == 1
    unknown_code = opened.call(LoadCodeRetrieval(CodeId(new_id()), True))
    assert unknown_code.value is None and unknown_code.error == ErrorInfo("refusal", "REFERENCE_NOT_FOUND", None)
    assert opened.context(built.new_quotation, built.new_anchor).error is None
    again = opened.call(LoadDocuments())
    assert again.value == documents.value


def _open_window(
    window: MainWindow, prompts: FakePrompts, path: Path, wait: Callable[[Callable[[], bool]], None]
) -> None:
    prompts.open = path
    window.open_project()
    wait(lambda: window._project_open and not window._pending)


def test_a_reply_of_an_earlier_project_generation_is_discarded_by_the_window(
    window: MainWindow, prompts: FakePrompts, built: Built, wait: Callable[[Callable[[], bool]], None]
) -> None:
    """The window's existing generation protection covers the new request without any new freshness code: a context
    request submitted before a project is closed is answered by the worker (in order) but never applied."""
    _open_window(window, prompts, built.path, wait)
    applied: list[object] = []
    failed: list[ErrorInfo] = []

    def on_success(value: object) -> bool:
        applied.append(value)
        return True

    def on_error(error: ErrorInfo) -> bool | None:
        failed.append(error)
        return None

    request = LoadQuotationContext(built.new_quotation, built.new_anchor)
    request_id = window._submit(request, on_success, on_error)
    assert request_id is not None
    window._submit(CloseProject(), lambda value: None)  # a lifecycle request: a new project generation
    wait(lambda: not window._pending)
    assert applied == [] and failed == []
    assert (request_id, "LoadQuotationContext", "discarded") in window.request_log


def test_a_current_generation_reply_reaches_its_handler_unchanged(
    window: MainWindow,
    prompts: FakePrompts,
    built: Built,
    expected: Expected,  # computed before the window takes the project lock
    wait: Callable[[Callable[[], bool]], None],
) -> None:
    _open_window(window, prompts, built.path, wait)
    applied: list[object] = []
    failed: list[ErrorInfo] = []

    def on_success(value: object) -> bool:
        applied.append(value)
        return True

    def on_error(error: ErrorInfo) -> bool | None:
        failed.append(error)
        return None

    window._submit(LoadQuotationContext(built.new_quotation, built.new_anchor), on_success, on_error)
    window._submit(LoadQuotationContext(QuotationId(new_id()), built.new_anchor), on_success, on_error)
    wait(lambda: not window._pending)
    assert applied == [expected.new] and len(failed) == 1
    assert failed[0] == _refusal(ErrorCode.REFERENCE_NOT_FOUND, None, False)


# --- no research text in logs --------------------------------------------------------------------------------------


def create_secret_quotation(built: Built, start: int, end: int) -> QuotationId:
    opened = ProjectSession.open(built.path)
    assert isinstance(opened, SessionOpened), opened
    try:
        return create_quotation(opened.session, built.document, start, end).quotation_id
    finally:
        opened.session.close()


def test_requests_failures_and_logs_carry_no_research_text(
    harness: Harness, built: Built, caplog: pytest.LogCaptureFixture
) -> None:
    secret_start, secret_end = _span(built.new_text, SECRET)
    qid = create_secret_quotation(built, secret_start, secret_end)
    harness.open(built.path)
    caplog.set_level(logging.DEBUG)
    anchor = dataclasses.replace(built.new_anchor, start=CodePoint(secret_start), end=CodePoint(secret_end))
    replies = [
        harness.context(qid, anchor),
        harness.context(QuotationId(new_id()), anchor),
        harness.context(qid, dataclasses.replace(anchor, start=CodePoint(secret_start + 1))),
    ]
    built.raw(("UPDATE source_revision SET text_sha256 = ? WHERE id = ?", ("c" * 64, built.new_revision)))
    replies.append(harness.context(qid, anchor))
    assert isinstance(replies[0].value, QuotationContext) and replies[0].value.text == SECRET
    assert [r.error is None for r in replies] == [True, False, False, False]
    for reply in replies[1:]:
        assert "participante" not in repr(reply.error) and f"cl{I_ACUTE}nica" not in repr(reply.error)
        assert reply.value is None
    logged = caplog.text
    assert "participante" not in logged and f"cl{I_ACUTE}nica" not in logged and "secreto" not in logged
