"""Records for project creation (Step 3.3): values are validated and never changed."""

import re
import unicodedata
from datetime import UTC, datetime, timedelta, timezone

import pytest

from aspicioqda.domain.errors import ErrorCode, ValidationError
from aspicioqda.domain.ids import AuthorId, ProjectId
from aspicioqda.domain.records import (
    Author,
    ProjectInfo,
    Timestamp,
    format_timestamp,
    parse_timestamp,
    utc_now,
)

A = AuthorId("0b4f6c1e-2d3a-4b5c-8d9e-0f1a2b3c4d5e")
P = ProjectId("6b0f2c7e-8d9a-4b12-a354-6f708192a3b4")
T = Timestamp("2026-11-04T09:15:00.250Z")
SECRET = "Participante 7 dijo algo confidencial"
# NFD accent, emoji ZWJ family, flag, line separator, interior BOM character, noncharacter, private use.
UNICODE_NAME = (
    "Jose\N{COMBINING ACUTE ACCENT} \U0001f468\N{ZERO WIDTH JOINER}\U0001f469\N{ZERO WIDTH JOINER}\U0001f467"
    " \U0001f1e8\U0001f1f7\N{LINE SEPARATOR}a\U0000feffb \U0000fdd0\U000f0000"
)


def info(**changes: str) -> ProjectInfo:
    values: dict[str, str] = {
        "id": P,
        "name": "Proyecto",
        "description": "",
        "created_at": T,
        "created_by": A,
        "modified_at": T,
        "modified_by": A,
    }
    values.update(changes)
    return ProjectInfo(**values)  # type: ignore[arg-type]


def test_format_timestamp_converts_to_utc_and_truncates() -> None:
    moment = datetime(2026, 11, 4, 3, 15, 0, 999_999, tzinfo=timezone(timedelta(hours=-6)))
    assert format_timestamp(moment) == "2026-11-04T09:15:00.999Z"  # truncated, never rounded up
    assert format_timestamp(datetime(5, 1, 2, tzinfo=UTC)) == "0005-01-02T00:00:00.000Z"


def test_format_timestamp_needs_an_aware_datetime() -> None:
    with pytest.raises(ValueError, match="aware"):
        format_timestamp(datetime(2026, 11, 4))  # deliberately naive


def test_utc_now_round_trips() -> None:
    now = utc_now()
    assert re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}Z", now)
    assert parse_timestamp(now) == now


@pytest.mark.parametrize("text", ["2026-11-04T09:15:00.250Z", "2028-02-29T23:59:59.999Z", "0001-01-01T00:00:00.000Z"])
def test_valid_timestamps(text: str) -> None:
    assert parse_timestamp(text) == text


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("2026-11-04T09:15:00Z", "timestamp_format"),
        ("2026-11-04 09:15:00.250Z", "timestamp_format"),
        ("2026-11-04T09:15:00.250+00:00", "timestamp_format"),
        ("2026-11-04T09:15:00.250z", "timestamp_format"),
        ("2026-11-04T09:15:00.2500Z", "timestamp_format"),
        ("2026-11-04T09:15:00.250Z\n", "timestamp_format"),
        ("2026-11-04T09:15:00.250Z\x00", "timestamp_format"),
        ("\N{ARABIC-INDIC DIGIT TWO}026-11-04T09:15:00.250Z", "timestamp_format"),
        ("2026-02-30T00:00:00.000Z", "timestamp_value"),
        ("2027-02-29T00:00:00.000Z", "timestamp_value"),
        ("2026-11-04T24:00:00.000Z", "timestamp_value"),
        ("2026-13-01T00:00:00.000Z", "timestamp_value"),
        ("0000-01-01T00:00:00.000Z", "timestamp_value"),
    ],
)
def test_invalid_timestamps(text: str, reason: str) -> None:
    with pytest.raises(ValidationError) as caught:
        parse_timestamp(text, field="created_at")
    assert caught.value.code is ErrorCode.CONSTRAINT_VIOLATION
    assert caught.value.detail == {"field": "created_at", "reason": reason}


def test_author_keeps_its_name_exactly() -> None:
    author = Author(A, UNICODE_NAME)
    assert author.display_name == UNICODE_NAME
    assert not unicodedata.is_normalized("NFC", author.display_name)  # stored as given, not normalized
    with pytest.raises(AttributeError):
        author.display_name = "x"  # type: ignore[misc]


@pytest.mark.parametrize(
    ("author_id", "name", "code", "detail"),
    [
        (
            "0B4F6C1E-2D3A-4B5C-8D9E-0F1A2B3C4D5E",
            "n",
            ErrorCode.CONSTRAINT_VIOLATION,
            {"field": "id", "reason": "id_format"},
        ),
        (
            "{0b4f6c1e-2d3a-4b5c-8d9e-0f1a2b3c4d5e}",
            "n",
            ErrorCode.CONSTRAINT_VIOLATION,
            {"field": "id", "reason": "id_format"},
        ),
        (A, "", ErrorCode.CONSTRAINT_VIOLATION, {"field": "display_name", "reason": "empty"}),
        (A, "a\x00b", ErrorCode.INVALID_TEXT_VALUE, {"field": "display_name", "reason": "nul_character"}),
        (A, "a\ud800b", ErrorCode.INVALID_TEXT_VALUE, {"field": "display_name", "reason": "lone_surrogate"}),
        (A, 7, ErrorCode.INVALID_TEXT_VALUE, {"field": "display_name", "reason": "not_text"}),
    ],
)
def test_invalid_authors(author_id: str, name: object, code: ErrorCode, detail: dict[str, str]) -> None:
    with pytest.raises(ValidationError) as caught:
        Author(AuthorId(author_id), name)  # type: ignore[arg-type]
    assert caught.value.code is code
    assert caught.value.detail == detail


def test_project_info_keeps_values_exactly() -> None:
    record = info(
        name=UNICODE_NAME, description="l\N{INVERTED EXCLAMATION MARK}nea 1\r\nl\N{INVERTED EXCLAMATION MARK}nea 2 "
    )
    assert record.name == UNICODE_NAME
    assert record.description.endswith("2 ")  # no trimming
    assert "\r\n" in record.description  # no line-ending conversion


@pytest.mark.parametrize(
    ("changes", "detail"),
    [
        ({"id": "not-a-uuid"}, {"field": "id", "reason": "id_format"}),
        ({"name": ""}, {"field": "name", "reason": "empty"}),
        ({"description": "x\x00"}, {"field": "description", "reason": "nul_character"}),
        ({"created_at": "2026-02-30T00:00:00.000Z"}, {"field": "created_at", "reason": "timestamp_value"}),
        ({"modified_at": "ayer"}, {"field": "modified_at", "reason": "timestamp_format"}),
        ({"created_by": A.upper()}, {"field": "created_by", "reason": "id_format"}),
        ({"modified_by": ""}, {"field": "modified_by", "reason": "id_format"}),
    ],
)
def test_invalid_project_info(changes: dict[str, str], detail: dict[str, str]) -> None:
    with pytest.raises(ValidationError) as caught:
        info(**changes)
    assert caught.value.detail == detail


def test_record_errors_never_contain_the_value() -> None:
    for build in (
        lambda: Author(A, SECRET + "\x00"),
        lambda: info(name=SECRET + "\ud800"),
        lambda: info(created_at=SECRET),
        lambda: info(id=SECRET),
    ):
        with pytest.raises(ValidationError) as caught:
            build()
        assert SECRET not in str(caught.value)
        assert SECRET not in repr(caught.value.detail)
