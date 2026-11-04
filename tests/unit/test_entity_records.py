"""Step 3.4 domain records: Document, SourceRevision, Quotation, Code and Coding validate and never normalize."""

import dataclasses
from typing import Any

import pytest

from aspicioqda.domain.digests import sha256_bytes, sha256_text
from aspicioqda.domain.errors import ErrorCode, ValidationError
from aspicioqda.domain.ids import AuthorId, CodeId, CodingId, DocumentId, QuotationId, RevisionId
from aspicioqda.domain.offsets import CodePoint, CpRange
from aspicioqda.domain.records import Code, Coding, Document, Quotation, SourceRevision, Timestamp

A = AuthorId("0b4f6c1e-2d3a-4b5c-8d9e-0f1a2b3c4d5e")
D = DocumentId("1c5a7d2f-3e4b-4c6d-9e0f-1a2b3c4d5e6f")
R = RevisionId("2d6b8e3a-4f5c-4d7e-af10-2b3c4d5e6f70")
Q = QuotationId("3e7c9f4b-5a6d-4e8f-b021-3c4d5e6f7081")
C = CodeId("4f8d0a5c-6b7e-4f90-8132-4d5e6f708192")
K = CodingId("5a9e1b6d-7c8f-4a01-9243-5e6f708192a3")
T = Timestamp("2026-11-04T09:15:00.250Z")
# NFD, astral, ZWJ family, flag, skin tone, U+2028/2029, NBSP, TAB, noncharacters, private use, interior U+FEFF.
TEXT = (
    "Jose\N{COMBINING ACUTE ACCENT} \U0001f6b2 \U0001f468\N{ZERO WIDTH JOINER}\U0001f469\N{ZERO WIDTH JOINER}\U0001f467"
    " \U0001f1e8\U0001f1f7 \U0001f44b\U0001f3fd\N{LINE SEPARATOR}\N{PARAGRAPH SEPARATOR}\N{NO-BREAK SPACE}\t"
    "\U0000ffff\U0000fdd0\U0000e000\U000f0000 a\U0000feffb\nfin"
)
RAW = b"\xef\xbb\xbf" + TEXT.encode("utf-8")


def revision(**changes: Any) -> SourceRevision:
    values: dict[str, Any] = {
        "id": R,
        "document_id": D,
        "seq": 1,
        "original_bytes": RAW,
        "original_sha256": sha256_bytes(RAW),
        "original_filename": "entrevista 1.txt",
        "source_format": "txt",
        "extractor_version": None,
        "encoding": "utf-8",
        "had_bom": True,
        "eol_style": "LF",
        "text": TEXT,
        "text_sha256": sha256_text(TEXT),
        "cp_length": len(TEXT),
        "nfc_stable": False,
        "created_at": T,
    }
    values.update(changes)
    return SourceRevision(**values)


def quotation(start: int = 0, end: int = 5, **changes: Any) -> Quotation:
    values: dict[str, Any] = {
        "id": Q,
        "document_id": D,
        "anchor": CpRange(R, sha256_text(TEXT), CodePoint(start), CodePoint(end)),
        "text_snapshot": TEXT[start:end],
        "comment": "",
        "created_at": T,
        "created_by": A,
        "modified_at": T,
        "modified_by": A,
    }
    values.update(changes)
    return Quotation(**values)


def code(**changes: Any) -> Code:
    values: dict[str, Any] = {
        "id": C,
        "parent_id": None,
        "name": "Familia",
        "color": "#a0b1c2",
        "description": "",
        "is_codable": True,
        "created_at": T,
        "created_by": A,
        "modified_at": T,
        "modified_by": A,
    }
    values.update(changes)
    return Code(**values)


def rejected(build: Any) -> dict[str, Any]:
    with pytest.raises(ValidationError) as caught:
        build()
    return {"code": caught.value.code, **caught.value.detail}


def test_valid_records_keep_values_exactly() -> None:
    rev = revision()
    assert rev.text == TEXT and rev.cp_length == len(TEXT)
    assert quotation(0, 5).text_snapshot == "Jose\N{COMBINING ACUTE ACCENT}"
    assert quotation(0, 4).text_snapshot == "Jose"  # splits "e + U+0301": valid
    assert code(name="Familia\N{COMBINING ACUTE ACCENT}").name.endswith("\N{COMBINING ACUTE ACCENT}")
    doc = Document(D, "Entrevista \U0001f6b2", "l\N{INVERTED EXCLAMATION MARK}nea\r\n", T, A, T, A)
    assert doc.description.endswith("\r\n")  # metadata keeps CRLF; only canonical text is LF-only
    assert Coding(K, Q, C, T, A).code_id == C
    assert revision(text="", text_sha256=sha256_text(""), cp_length=0, eol_style="none").text == ""
    docx = revision(source_format="docx", extractor_version="docx-extractor/1.0+b2", had_bom=False)
    assert docx.extractor_version == "docx-extractor/1.0+b2"


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"original_sha256": sha256_bytes(b"otro")}, {"code": ErrorCode.DIGEST_MISMATCH, "field": "original_sha256"}),
        ({"text_sha256": sha256_text(TEXT + " ")}, {"code": ErrorCode.DIGEST_MISMATCH, "field": "text_sha256"}),
        ({"text_sha256": sha256_text(TEXT).upper()}, {"field": "text_sha256", "reason": "format"}),
        ({"cp_length": len(TEXT.encode("utf-16-le")) // 2}, {"field": "cp_length", "reason": "does_not_match"}),
        ({"cp_length": len(TEXT) - 1}, {"field": "cp_length", "reason": "does_not_match"}),
        ({"cp_length": True}, {"field": "cp_length", "reason": "not_integer"}),
        ({"seq": 0}, {"field": "seq", "reason": "out_of_range"}),
        ({"seq": True}, {"field": "seq", "reason": "not_integer"}),
        ({"original_bytes": bytearray(RAW)}, {"field": "original_bytes", "reason": "not_bytes"}),
        ({"original_filename": "carpeta/entrevista.txt"}, {"field": "original_filename", "reason": "not_a_bare_name"}),
        ({"original_filename": "C:\\datos\\e.txt"}, {"field": "original_filename", "reason": "not_a_bare_name"}),
        ({"original_filename": ".."}, {"field": "original_filename", "reason": "not_a_bare_name"}),
        ({"original_filename": ""}, {"field": "original_filename", "reason": "empty"}),
        ({"source_format": "pdf"}, {"field": "source_format", "reason": "unknown"}),
        ({"source_format": "docx"}, {"field": "extractor_version", "reason": "required_for_docx"}),
        ({"extractor_version": "x/1"}, {"field": "extractor_version", "reason": "only_for_docx"}),
        ({"encoding": "utf 8"}, {"field": "encoding", "reason": "format"}),
        ({"had_bom": 1}, {"field": "had_bom", "reason": "not_boolean"}),
        ({"eol_style": "lf"}, {"field": "eol_style", "reason": "unknown"}),
        ({"created_at": "2026-02-30T00:00:00.000Z"}, {"field": "created_at", "reason": "timestamp_value"}),
        ({"id": R.upper()}, {"field": "id", "reason": "id_format"}),
    ],
)
def test_invalid_revisions(changes: dict[str, Any], expected: dict[str, Any]) -> None:
    result = rejected(lambda: revision(**changes))
    assert {key: result[key] for key in expected} == expected


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("ab\x00cd", "nul_character"),
        ("\x00", "nul_character"),
        ("a\ud800b", "lone_surrogate"),
        ("a\udfffb", "lone_surrogate"),
        ("l\N{LATIN SMALL LETTER I WITH ACUTE}nea\r\nfin", "carriage_return_in_canonical_text"),
        ("a\rb", "carriage_return_in_canonical_text"),
    ],
)
def test_revision_text_must_be_storable_canonical_text(text: str, reason: str) -> None:
    # A misleading length (the prefix before U+0000) does not help either.
    for cp_length in {len(text), text.find("\x00") if "\x00" in text else len(text)}:
        result = rejected(lambda n=cp_length: revision(text=text, text_sha256="0" * 64, cp_length=n))
        assert (result["field"], result["reason"]) == ("text", reason)


@pytest.mark.parametrize(
    ("build", "expected"),
    [
        (lambda: quotation(0, 5, text_snapshot="Jose"), ("text_snapshot", "length_does_not_match_range")),
        (lambda: quotation(0, 5, text_snapshot="Jos\x00e"), ("text_snapshot", "nul_character")),
        (lambda: quotation(0, 2, text_snapshot="a\ud800"), ("text_snapshot", "lone_surrogate")),
        (lambda: quotation(comment="nota\x00"), ("comment", "nul_character")),
        (lambda: quotation(anchor=(R, 0, 5)), ("anchor", "not_a_code_point_range")),
        (lambda: quotation(document_id="documento"), ("document_id", "id_format")),
        (lambda: quotation(modified_by=A.upper()), ("modified_by", "id_format")),
        (lambda: code(parent_id=C), ("parent_id", "self_parent")),
        (lambda: code(parent_id="padre"), ("parent_id", "id_format")),
        (lambda: code(name=""), ("name", "empty")),
        (lambda: code(name="a\ud800"), ("name", "lone_surrogate")),
        (lambda: code(color="#A0B1C2"), ("color", "format")),
        (lambda: code(color="#a0b1c2\x00"), ("color", "format")),
        (lambda: code(is_codable=1), ("is_codable", "not_boolean")),
        (lambda: code(description="x\x00"), ("description", "nul_character")),
        (lambda: Document(D, "", "", T, A, T, A), ("name", "empty")),
        (lambda: Document(D, "n", "", T, AuthorId("autor"), T, A), ("created_by", "id_format")),
        (lambda: Coding(K, Q, C, Timestamp("ayer"), A), ("created_at", "timestamp_format")),
        (lambda: Coding(K, Q, CodeId("c"), T, A), ("code_id", "id_format")),
    ],
)
def test_invalid_entity_records(build: Any, expected: tuple[str, str]) -> None:
    result = rejected(build)
    assert (result["field"], result["reason"]) == expected


def test_a_record_altered_after_construction_fails_validate() -> None:
    rev = revision()
    object.__setattr__(rev, "cp_length", 3)
    with pytest.raises(ValidationError):
        rev.validate()
    quo = quotation()
    object.__setattr__(quo.anchor, "end", CodePoint(6))
    with pytest.raises(ValidationError):
        quo.validate()


def test_records_are_frozen() -> None:
    with pytest.raises(dataclasses.FrozenInstanceError):
        revision().text = "x"  # type: ignore[misc]
