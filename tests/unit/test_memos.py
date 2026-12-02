"""Pure domain memo types and validation policy (Stage A8.1): zero I/O, zero SQLite, zero Qt."""

import dataclasses
import unicodedata
from typing import Any

import pytest

from aspicioqda.domain.errors import ErrorCode, ValidationError
from aspicioqda.domain.ids import AuthorId, CodeId, DocumentId, MemoId, QuotationId, new_id, parse_id
from aspicioqda.domain.memos import (
    MAX_MEMO_TITLE_CODE_POINTS,
    check_memo_body,
    check_memo_title,
    check_quotation_comment,
)
from aspicioqda.domain.records import Memo, MemoLink, MemoTargetKind, Timestamp

A = AuthorId("0b4f6c1e-2d3a-4b5c-8d9e-0f1a2b3c4d5e")
M = MemoId("1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d")
D = DocumentId("1c5a7d2f-3e4b-4c6d-9e0f-1a2b3c4d5e6f")
Q = QuotationId("3e7c9f4b-5a6d-4e8f-b021-3c4d5e6f7081")
C = CodeId("4f8d0a5c-6b7e-4f90-8132-4d5e6f708192")
T = Timestamp("2026-11-04T09:15:00.250Z")
T2 = Timestamp("2026-11-04T10:30:00.500Z")

NFC = "Nota caf\u00e9"
NFD = "Nota cafe\u0301"
SECRET_TITLE = "Titulo confidencial Participante 9"
SECRET_BODY = "Reflexion analitica reservada sobre el caso 9"


def memo(**changes: Any) -> Memo:
    values: dict[str, Any] = {
        "id": M,
        "title": "Nota metodol\u00f3gica",
        "body": "Cuerpo inicial.",
        "created_at": T,
        "created_by": A,
        "modified_at": T,
        "modified_by": A,
    }
    values.update(changes)
    return Memo(**values)


def link(**changes: Any) -> MemoLink:
    values: dict[str, Any] = {
        "memo_id": M,
        "document_id": D,
        "quotation_id": None,
        "code_id": None,
        "created_at": T,
        "created_by": A,
    }
    values.update(changes)
    return MemoLink(**values)


def rejected(call: Any) -> ValidationError:
    with pytest.raises(ValidationError) as caught:
        call()
    return caught.value


# --- MemoId ---------------------------------------------------------------------------------------------------------


def test_memo_id_uses_canonical_uuid() -> None:
    generated = MemoId(new_id())
    assert parse_id(generated) == generated
    assert MemoId(parse_id(M.upper())) == M


# --- Memo record ----------------------------------------------------------------------------------------------------


def test_memo_keeps_title_and_body_verbatim() -> None:
    title = "  " + NFD + " \U0001f4dd  "
    body = "\tPrimera l\u00ednea\r\nSegunda " + NFD + " \U0001f468\u200d\U0001f469\u200d\U0001f467 "
    record = memo(title=title, body=body, modified_at=T2)
    assert record.title == title and record.body == body
    assert not unicodedata.is_normalized("NFC", record.title)
    assert not unicodedata.is_normalized("NFC", record.body)
    assert record.modified_at == T2
    # Empty body is valid at both record and command-policy level.
    empty_body = memo(body="")
    assert empty_body.body == ""
    # Record layer validates schema rules only (allows >128 code points and whitespace-only titles).
    long_record = memo(title="x" * (MAX_MEMO_TITLE_CODE_POINTS + 50))
    assert len(long_record.title) == MAX_MEMO_TITLE_CODE_POINTS + 50
    ws_record = memo(title="   ")
    assert ws_record.title == "   "


def test_memo_is_frozen_and_revalidates() -> None:
    record = memo()
    with pytest.raises(dataclasses.FrozenInstanceError):
        record.title = "Otro"  # type: ignore[misc]
    object.__setattr__(record, "title", "")
    err = rejected(record.validate)
    assert err.code is ErrorCode.CONSTRAINT_VIOLATION and err.detail == {"field": "title", "reason": "empty"}


@pytest.mark.parametrize(
    ("changes", "code", "detail"),
    [
        ({"id": M.upper()}, ErrorCode.CONSTRAINT_VIOLATION, {"field": "id", "reason": "id_format"}),
        ({"id": "not-a-uuid"}, ErrorCode.CONSTRAINT_VIOLATION, {"field": "id", "reason": "id_format"}),
        ({"title": ""}, ErrorCode.CONSTRAINT_VIOLATION, {"field": "title", "reason": "empty"}),
        ({"title": 123}, ErrorCode.INVALID_TEXT_VALUE, {"field": "title", "reason": "not_text"}),
        ({"title": "a\x00b"}, ErrorCode.INVALID_TEXT_VALUE, {"field": "title", "reason": "nul_character"}),
        ({"title": "a\ud800b"}, ErrorCode.INVALID_TEXT_VALUE, {"field": "title", "reason": "lone_surrogate"}),
        ({"body": 123}, ErrorCode.INVALID_TEXT_VALUE, {"field": "body", "reason": "not_text"}),
        ({"body": "a\x00b"}, ErrorCode.INVALID_TEXT_VALUE, {"field": "body", "reason": "nul_character"}),
        ({"body": "a\udfffb"}, ErrorCode.INVALID_TEXT_VALUE, {"field": "body", "reason": "lone_surrogate"}),
        (
            {"created_at": "2026-11-04T09:15:00Z"},
            ErrorCode.CONSTRAINT_VIOLATION,
            {"field": "created_at", "reason": "timestamp_format"},
        ),
        (
            {"created_at": "2026-02-30T00:00:00.000Z"},
            ErrorCode.CONSTRAINT_VIOLATION,
            {"field": "created_at", "reason": "timestamp_value"},
        ),
        ({"created_by": A.upper()}, ErrorCode.CONSTRAINT_VIOLATION, {"field": "created_by", "reason": "id_format"}),
        (
            {"modified_at": "2026-11-04T24:00:00.000Z"},
            ErrorCode.CONSTRAINT_VIOLATION,
            {"field": "modified_at", "reason": "timestamp_value"},
        ),
        ({"modified_by": "author"}, ErrorCode.CONSTRAINT_VIOLATION, {"field": "modified_by", "reason": "id_format"}),
    ],
)
def test_invalid_memo_records_are_refused(changes: dict[str, Any], code: ErrorCode, detail: dict[str, str]) -> None:
    err = rejected(lambda: memo(**changes))
    assert err.code is code and err.detail == detail


# --- MemoLink record ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("changes", "expected_kind", "expected_id"),
    [
        ({"document_id": D, "quotation_id": None, "code_id": None}, "document", D),
        ({"document_id": None, "quotation_id": Q, "code_id": None}, "quotation", Q),
        ({"document_id": None, "quotation_id": None, "code_id": C}, "code", C),
    ],
)
def test_memo_link_accepts_exactly_one_target(
    changes: dict[str, Any], expected_kind: MemoTargetKind, expected_id: DocumentId | QuotationId | CodeId
) -> None:
    record = link(**changes)
    assert record.target_kind == expected_kind
    assert record.target_id == expected_id


@pytest.mark.parametrize(
    ("changes", "detail"),
    [
        ({"document_id": None, "quotation_id": None, "code_id": None}, {"field": "target", "reason": "missing_target"}),
        ({"document_id": D, "quotation_id": Q, "code_id": None}, {"field": "target", "reason": "multiple_targets"}),
        ({"document_id": D, "quotation_id": None, "code_id": C}, {"field": "target", "reason": "multiple_targets"}),
        ({"document_id": None, "quotation_id": Q, "code_id": C}, {"field": "target", "reason": "multiple_targets"}),
        ({"document_id": D, "quotation_id": Q, "code_id": C}, {"field": "target", "reason": "multiple_targets"}),
        ({"memo_id": M.upper()}, {"field": "memo_id", "reason": "id_format"}),
        ({"document_id": D.upper()}, {"field": "document_id", "reason": "id_format"}),
        ({"document_id": None, "quotation_id": "bad"}, {"field": "quotation_id", "reason": "id_format"}),
        ({"document_id": None, "code_id": C.upper()}, {"field": "code_id", "reason": "id_format"}),
        ({"created_at": "ayer"}, {"field": "created_at", "reason": "timestamp_format"}),
        ({"created_at": "2026-02-30T00:00:00.000Z"}, {"field": "created_at", "reason": "timestamp_value"}),
        ({"created_by": A.upper()}, {"field": "created_by", "reason": "id_format"}),
    ],
)
def test_invalid_memo_links_are_refused(changes: dict[str, Any], detail: dict[str, str]) -> None:
    err = rejected(lambda: link(**changes))
    assert err.code is ErrorCode.CONSTRAINT_VIOLATION and err.detail == detail


def test_memo_link_is_frozen_and_revalidates() -> None:
    record = link()
    with pytest.raises(dataclasses.FrozenInstanceError):
        record.code_id = C  # type: ignore[misc]
    object.__setattr__(record, "code_id", C)
    err = rejected(record.validate)
    assert err.detail == {"field": "target", "reason": "multiple_targets"}
    object.__setattr__(record, "document_id", None)
    object.__setattr__(record, "code_id", None)
    err_missing = rejected(record.validate)
    assert err_missing.detail == {"field": "target", "reason": "missing_target"}


# --- command-level memo title and body policy -----------------------------------------------------------------------


@pytest.mark.parametrize(
    "title",
    [
        "a",
        "  t\u00edtulo con espacios  ",  # surrounding spaces preserved verbatim
        NFC,
        NFD,
        "x" * MAX_MEMO_TITLE_CODE_POINTS,
        "\U0001f4dd" * MAX_MEMO_TITLE_CODE_POINTS,  # 128 astral code points (256 UTF-16 code units)
        "e\u0301" * (MAX_MEMO_TITLE_CODE_POINTS // 2),  # 64 combining sequences = 128 code points
        "\tNota\ncon salto",
    ],
)
def test_check_memo_title_accepts_valid_titles_without_normalizing(title: str) -> None:
    check_memo_title(title)


@pytest.mark.parametrize(
    ("title", "code", "reason"),
    [
        (None, ErrorCode.INVALID_TEXT_VALUE, "not_text"),
        (42, ErrorCode.INVALID_TEXT_VALUE, "not_text"),
        (b"titulo", ErrorCode.INVALID_TEXT_VALUE, "not_text"),
        ("", ErrorCode.CONSTRAINT_VIOLATION, "empty"),
        (" ", ErrorCode.CONSTRAINT_VIOLATION, "whitespace_only"),
        ("   \t\r\n  ", ErrorCode.CONSTRAINT_VIOLATION, "whitespace_only"),
        ("\u00a0\u3000\u2028\u2029", ErrorCode.CONSTRAINT_VIOLATION, "whitespace_only"),
        ("a" * (MAX_MEMO_TITLE_CODE_POINTS + 1), ErrorCode.VALUE_TOO_LARGE, "too_long"),
        ("\U0001f4dd" * (MAX_MEMO_TITLE_CODE_POINTS + 1), ErrorCode.VALUE_TOO_LARGE, "too_long"),
        ("e\u0301" * (MAX_MEMO_TITLE_CODE_POINTS // 2) + "a", ErrorCode.VALUE_TOO_LARGE, "too_long"),
        ("nota\x00oculta", ErrorCode.INVALID_TEXT_VALUE, "nul_character"),
        ("\x00", ErrorCode.INVALID_TEXT_VALUE, "nul_character"),
        ("nota\ud800", ErrorCode.INVALID_TEXT_VALUE, "lone_surrogate"),
        ("\udfffnota", ErrorCode.INVALID_TEXT_VALUE, "lone_surrogate"),
    ],
)
def test_check_memo_title_refuses_invalid_titles(title: object, code: ErrorCode, reason: str) -> None:
    err = rejected(lambda: check_memo_title(title))  # type: ignore[arg-type]
    assert err.code is code and err.detail == {"field": "title", "reason": reason}


@pytest.mark.parametrize(
    "body",
    [
        "",
        "   ",
        "\t\r\n",
        "  " + NFD + "  ",
        NFC + "\n" + NFD + "\n\U0001f468\u200d\U0001f469\u200d\U0001f467",
        "x" * 5000,
    ],
)
def test_check_memo_body_accepts_empty_and_verbatim_unicode(body: str) -> None:
    check_memo_body(body)


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        (None, "not_text"),
        (123, "not_text"),
        (b"cuerpo", "not_text"),
        ("cuerpo\x00oculto", "nul_character"),
        ("\x00", "nul_character"),
        ("cuerpo\ud800", "lone_surrogate"),
        ("a\udfffb", "lone_surrogate"),
    ],
)
def test_check_memo_body_refuses_invalid_values(body: object, reason: str) -> None:
    err = rejected(lambda: check_memo_body(body))  # type: ignore[arg-type]
    assert err.code is ErrorCode.INVALID_TEXT_VALUE and err.detail == {"field": "body", "reason": reason}


@pytest.mark.parametrize(
    "comment",
    [
        "",
        "   ",
        "\t\r\n",
        "  " + NFD + "  ",
        NFC + "\n" + NFD + "\r\n\U0001f468\u200d\U0001f469\u200d\U0001f467",
        "x" * 5000,
    ],
)
def test_check_quotation_comment_accepts_empty_and_verbatim_unicode(comment: str) -> None:
    check_quotation_comment(comment)


@pytest.mark.parametrize(
    ("comment", "reason"),
    [
        (None, "not_text"),
        (123, "not_text"),
        (b"comentario", "not_text"),
        ("comentario\x00oculto", "nul_character"),
        ("\x00", "nul_character"),
        ("comentario\ud800", "lone_surrogate"),
        ("a\udfffb", "lone_surrogate"),
    ],
)
def test_check_quotation_comment_refuses_invalid_values(comment: object, reason: str) -> None:
    err = rejected(lambda: check_quotation_comment(comment))  # type: ignore[arg-type]
    assert err.code is ErrorCode.INVALID_TEXT_VALUE and err.detail == {"field": "comment", "reason": reason}


def test_memo_validation_errors_are_strictly_content_free() -> None:
    cases = (
        lambda: check_memo_title(SECRET_TITLE + "\x00"),
        lambda: check_memo_title(SECRET_TITLE + "\ud800"),
        lambda: check_memo_title(SECRET_TITLE * 10),
        lambda: check_memo_body(SECRET_BODY + "\x00"),
        lambda: check_memo_body(SECRET_BODY + "\udfff"),
        lambda: check_quotation_comment(SECRET_BODY + "\x00"),
        lambda: check_quotation_comment(SECRET_BODY + "\ud800"),
        lambda: memo(title=SECRET_TITLE + "\x00"),
        lambda: memo(body=SECRET_BODY + "\ud800"),
        lambda: memo(id=SECRET_TITLE),
        lambda: link(memo_id=SECRET_TITLE),
    )
    for call in cases:
        err = rejected(call)
        rendered = f"{err} {err!r} {dict(err.detail)!r}"
        for secret in (SECRET_TITLE, SECRET_BODY, "Participante 9", "caso 9"):
            assert secret not in rendered
