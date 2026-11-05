"""Stage 5.2: product import limits (exact boundaries), acting author, codes per quotation and reopen equality.

Synthetic data only. The limit tests build files of exactly 8 MiB and 4,000,000 code points (no truncation, no
partial writes).
"""

import hashlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from aspicioqda.app.commands import add_author, apply_code, create_code, create_quotation, import_text_document
from aspicioqda.app.queries import (
    code_hierarchy,
    coded_quotations,
    codes_for_quotation,
    current_revision_text,
    list_authors,
    list_documents,
    quotations_by_document,
)
from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.domain.errors import AppError, ErrorCode, InternalError, ValidationError
from aspicioqda.domain.ids import AuthorId, QuotationId
from aspicioqda.storage import repo
from aspicioqda.text.limits import PRODUCT_TEXT_LIMITS, TextLimits, within_product_limits

type WriteSource = Callable[[str, bytes], Path]
MIB = 1024 * 1024
BIKE = "\U0001f6b2"  # four UTF-8 bytes, one code point


def refused(action: Callable[[], object], code: ErrorCode) -> AppError:
    with pytest.raises(AppError) as caught:
        action()
    assert caught.value.code is code, str(caught.value)
    return caught.value


def reopen(path: Path) -> ProjectSession:
    result = ProjectSession.open(path)
    assert isinstance(result, SessionOpened), result
    return result.session


# --- C10 product limits ---------------------------------------------------------------------------------------


def test_the_provisional_product_limits() -> None:
    assert (PRODUCT_TEXT_LIMITS.max_input_bytes, PRODUCT_TEXT_LIMITS.max_code_points) == (8 * MIB, 4_000_000)
    assert within_product_limits(TextLimits(1000, 1000)) and within_product_limits(PRODUCT_TEXT_LIMITS)
    assert not within_product_limits(TextLimits(8 * MIB + 1, 10)) and not within_product_limits(
        TextLimits(10, 4_000_001)
    )


def test_looser_limits_are_refused_before_anything_is_read(session: ProjectSession, write_source: WriteSource) -> None:
    source = write_source("a.txt", b"texto")
    for loose in (TextLimits(8 * MIB + 1, 1000), TextLimits(1000, 4_000_001)):
        with pytest.raises(InternalError) as caught:
            import_text_document(session, source, limits=loose)
        assert caught.value.detail["reason"] == "limits_exceed_product_defaults"
    assert list_documents(session) == ()


def test_exactly_8_mib_is_imported_whole_and_one_byte_more_is_refused(
    session: ProjectSession, write_source: WriteSource
) -> None:
    exact = (BIKE * (2 * MIB)).encode()  # 8 MiB exactly, 2,097,152 code points
    assert len(exact) == 8 * MIB
    over = write_source("over.txt", exact + b"a")
    error = refused(lambda: import_text_document(session, over), ErrorCode.VALUE_TOO_LARGE)
    assert (error.detail["unit"], error.detail["limit"]) == ("bytes", 8 * MIB)
    assert list_documents(session) == ()  # nothing written, nothing truncated
    report = import_text_document(session, write_source("exact.txt", exact))
    assert (report.original_size, report.cp_length) == (8 * MIB, 2 * MIB)
    stored = current_revision_text(session, report.document_id)
    assert stored.text_sha256 == hashlib.sha256(exact).hexdigest() and stored.cp_length == 2 * MIB


def test_exactly_4_000_000_code_points_are_imported_and_one_more_is_refused(
    session: ProjectSession, write_source: WriteSource
) -> None:
    over = write_source("over.md", b"a" * 4_000_001)
    error = refused(lambda: import_text_document(session, over), ErrorCode.VALUE_TOO_LARGE)
    assert (error.detail["unit"], error.detail["limit"]) == ("code_points", 4_000_000)
    assert list_documents(session) == ()
    report = import_text_document(session, write_source("exact.md", b"a" * 4_000_000))
    assert report.cp_length == 4_000_000 and [d.cp_length for d in list_documents(session)] == [4_000_000]


# --- acting author ----------------------------------------------------------------------------------------------


def test_the_acting_author_is_recorded_on_every_write(
    session: ProjectSession, write_source: WriteSource, project_path: Path
) -> None:
    creator = session.author_id
    assistant = add_author(session, "Asistente de investigaci\u00f3n")
    assert [(a.display_name, a.acting) for a in list_authors(session)][0:2] == [
        ("Asistente de investigaci\u00f3n", False),
        ("Investigadora Secreta Rojas", True),
    ]
    doc = import_text_document(session, write_source("a.txt", b"uno dos tres")).document_id
    first = create_quotation(session, doc, 0, 3).quotation_id
    session.select_author(assistant)
    assert session.author_id == assistant and [a.acting for a in list_authors(session)] == [True, False]
    second = create_quotation(session, doc, 4, 7).quotation_id
    code = create_code(session, "Tema")
    coding = apply_code(session, second, code)
    by_id = {v.quotation_id: v.created_by for v in quotations_by_document(session, doc)}
    assert by_id == {first: creator, second: assistant}
    with session._store.read() as read:
        assert repo.get_code(read, code).created_by == assistant  # type: ignore[union-attr]
        assert repo.get_coding(read, coding).created_by == assistant  # type: ignore[union-attr]
    session.close()
    again = reopen(project_path)  # the selection is per session; the recorded authors persist
    try:
        assert again.author_id == creator and {a.author_id for a in list_authors(again)} == {creator, assistant}
    finally:
        again.close()


def test_author_selection_and_creation_are_validated(session: ProjectSession) -> None:
    unknown = AuthorId("6b0f2c7e-8d9a-4b12-a354-6f708192a3b4")
    refused(lambda: session.select_author(unknown), ErrorCode.REFERENCE_NOT_FOUND)
    with pytest.raises(ValidationError):
        add_author(session, "")
    assert len(list_authors(session)) == 1 and session.author_id != unknown


# --- codes of one quotation -----------------------------------------------------------------------------------


def test_codes_for_a_quotation(session: ProjectSession, write_source: WriteSource) -> None:
    doc = import_text_document(session, write_source("c.txt", b"uno dos tres")).document_id
    quotation = create_quotation(session, doc, 0, 3).quotation_id
    zeta, alfa = create_code(session, "Zeta"), create_code(session, "Alfa")
    create_code(session, "Sin usar")
    apply_code(session, quotation, zeta)
    apply_code(session, quotation, alfa)
    assert [(n.code_id, n.name) for n in codes_for_quotation(session, quotation)] == [(alfa, "Alfa"), (zeta, "Zeta")]
    unknown = QuotationId("6b0f2c7e-8d9a-4b12-a354-6f708192a3b4")
    refused(lambda: codes_for_quotation(session, unknown), ErrorCode.REFERENCE_NOT_FOUND)


# --- reopen equality with authors -------------------------------------------------------------------------------


def _snapshot(session: ProjectSession) -> dict[str, Any]:
    documents = list_documents(session)
    quotations = [v for d in documents for v in quotations_by_document(session, d.document_id)]
    return {
        "authors": [(a.author_id, a.display_name) for a in list_authors(session)],
        "documents": documents,
        "texts": [current_revision_text(session, d.document_id) for d in documents],
        "quotations": quotations,
        "codes": code_hierarchy(session),
        "coded": [coded_quotations(session, n.code_id) for n in code_hierarchy(session)],
        "per_quotation": [codes_for_quotation(session, v.quotation_id) for v in quotations],
    }


def test_close_and_reopen_lose_nothing(session: ProjectSession, write_source: WriteSource, project_path: Path) -> None:
    helper = add_author(session, "Codificadora 2")
    doc = import_text_document(
        session, write_source("r.md", "# T\u00edtulo\r\nTexto e\u0301 final\r\n".encode())
    ).document_id
    quotation = create_quotation(session, doc, 2, 9).quotation_id
    session.select_author(helper)
    apply_code(session, quotation, create_code(session, "C\u00f3digo"))
    before = _snapshot(session)
    session.close()
    again = reopen(project_path)
    try:
        assert _snapshot(again) == before
    finally:
        again.close()
