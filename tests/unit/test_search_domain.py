"""Pure domain search query and pagination policy tests (Stage A10.1): zero I/O, zero SQLite, zero Qt."""

import dataclasses
import unicodedata
from pathlib import Path
from typing import Any

import pytest

from aspicioqda.domain import search as search_domain
from aspicioqda.domain.errors import ErrorCode, ValidationError
from aspicioqda.domain.search import (
    DEFAULT_KWIC_WIDTH,
    DEFAULT_SEARCH_LIMIT,
    MAX_KWIC_WIDTH,
    MAX_QUERY_CODE_POINTS,
    MAX_SEARCH_LIMIT,
    MIN_KWIC_WIDTH,
    SearchQuery,
    check_search_page,
    check_search_query,
)

SECRET_QUERY = "Termino confidencial Participante 42"


class _StrSubclass(str):
    pass


class _IntSubclass(int):
    pass


def rejected(call: Any) -> ValidationError:
    with pytest.raises(ValidationError) as caught:
        call()
    return caught.value


# --- constants and module hygiene -----------------------------------------------------------------------------------


def test_domain_search_constants_match_contract() -> None:
    assert MAX_QUERY_CODE_POINTS == 500
    assert MIN_KWIC_WIDTH == 20
    assert DEFAULT_KWIC_WIDTH == 60
    assert MAX_KWIC_WIDTH == 160
    assert DEFAULT_SEARCH_LIMIT == 500
    assert MAX_SEARCH_LIMIT == 2_000


def test_domain_search_has_no_forbidden_imports() -> None:
    source = Path(search_domain.__file__ or "").read_text(encoding="utf-8")
    for forbidden in (
        "aspicioqda.text",
        "aspicioqda.storage",
        "aspicioqda.app",
        "aspicioqda.ui",
        "sqlite3",
        "import regex",
        "from regex",
        "tempfile",
        "PySide6",
    ):
        assert forbidden not in source


# --- check_search_query ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "query",
    [
        "a",
        "soberania",
        "  educaci\u00f3n  ",
        "cafe\u0301",
        "Caf\u00e9",
        "\u0301",  # combining mark alone is non-whitespace at domain level; folds_empty is checked in text.search
        "x" * MAX_QUERY_CODE_POINTS,
        "\U0001f6b2" * MAX_QUERY_CODE_POINTS,  # 500 astral code points = 1000 UTF-16 units
        "e\u0301" * (MAX_QUERY_CODE_POINTS // 2),  # 250 combining sequences = 500 code points
        "\tpalabras\ncon salto\u00a0nbsp",
    ],
)
def test_check_search_query_accepts_valid_queries_verbatim(query: str) -> None:
    check_search_query(query)


@pytest.mark.parametrize(
    ("query", "code", "reason"),
    [
        (None, ErrorCode.INVALID_TEXT_VALUE, "not_text"),
        (42, ErrorCode.INVALID_TEXT_VALUE, "not_text"),
        (True, ErrorCode.INVALID_TEXT_VALUE, "not_text"),
        (b"soberania", ErrorCode.INVALID_TEXT_VALUE, "not_text"),
        (_StrSubclass("soberania"), ErrorCode.INVALID_TEXT_VALUE, "not_text"),
        ("", ErrorCode.CONSTRAINT_VIOLATION, "empty"),
        ("\x00", ErrorCode.INVALID_TEXT_VALUE, "nul_character"),
        ("consulta\x00oculta", ErrorCode.INVALID_TEXT_VALUE, "nul_character"),
        ("consulta\ud800", ErrorCode.INVALID_TEXT_VALUE, "lone_surrogate"),
        ("\udfffconsulta", ErrorCode.INVALID_TEXT_VALUE, "lone_surrogate"),
        (" ", ErrorCode.CONSTRAINT_VIOLATION, "blank"),
        ("   \t\r\n  ", ErrorCode.CONSTRAINT_VIOLATION, "blank"),
        ("\u00a0\u3000\u2028\u2029", ErrorCode.CONSTRAINT_VIOLATION, "blank"),
        (" " * (MAX_QUERY_CODE_POINTS + 10), ErrorCode.CONSTRAINT_VIOLATION, "blank"),
        ("a" * (MAX_QUERY_CODE_POINTS + 1), ErrorCode.VALUE_TOO_LARGE, "too_long"),
        ("\U0001f6b2" * (MAX_QUERY_CODE_POINTS + 1), ErrorCode.VALUE_TOO_LARGE, "too_long"),
        ("e\u0301" * (MAX_QUERY_CODE_POINTS // 2) + "a", ErrorCode.VALUE_TOO_LARGE, "too_long"),
    ],
)
def test_check_search_query_refuses_invalid_inputs(query: object, code: ErrorCode, reason: str) -> None:
    err = rejected(lambda: check_search_query(query))  # type: ignore[arg-type]
    assert err.code is code
    assert err.detail == {"field": "query", "reason": reason}


# --- check_search_page ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("limit", "offset"),
    [
        (1, 0),
        (DEFAULT_SEARCH_LIMIT, 0),
        (MAX_SEARCH_LIMIT, 0),
        (1, 1),
        (50, 10_000),
        (MAX_SEARCH_LIMIT, 1_000_000),
    ],
)
def test_check_search_page_accepts_valid_bounds(limit: int, offset: int) -> None:
    check_search_page(limit, offset)


@pytest.mark.parametrize(
    ("limit", "offset", "field", "reason"),
    [
        (True, 0, "limit", "not_int"),
        (False, 0, "limit", "not_int"),
        (None, 0, "limit", "not_int"),
        (1.0, 0, "limit", "not_int"),
        ("10", 0, "limit", "not_int"),
        (_IntSubclass(10), 0, "limit", "not_int"),
        (0, 0, "limit", "out_of_range"),
        (-1, 0, "limit", "out_of_range"),
        (MAX_SEARCH_LIMIT + 1, 0, "limit", "out_of_range"),
        (10, True, "offset", "not_int"),
        (10, False, "offset", "not_int"),
        (10, None, "offset", "not_int"),
        (10, 0.0, "offset", "not_int"),
        (10, "0", "offset", "not_int"),
        (10, _IntSubclass(0), "offset", "not_int"),
        (10, -1, "offset", "negative"),
        (10, -500, "offset", "negative"),
    ],
)
def test_check_search_page_refuses_invalid_values(limit: object, offset: object, field: str, reason: str) -> None:
    err = rejected(lambda: check_search_page(limit, offset))  # type: ignore[arg-type]
    assert err.code is ErrorCode.CONSTRAINT_VIOLATION
    assert err.detail == {"field": field, "reason": reason}


# --- SearchQuery ----------------------------------------------------------------------------------------------------


def test_search_query_defaults_and_immutability() -> None:
    raw = "  cafe\u0301  "
    query = SearchQuery(raw)
    assert query.text == raw
    assert not unicodedata.is_normalized("NFC", query.text)
    assert query.ignore_case is True
    assert query.ignore_diacritics is True
    assert query.whole_word is False
    assert query.kwic_width == DEFAULT_KWIC_WIDTH
    assert not hasattr(query, "__dict__")
    with pytest.raises(dataclasses.FrozenInstanceError):
        query.text = "otro"  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        query.kwic_width = 40  # type: ignore[misc]


@pytest.mark.parametrize("width", [MIN_KWIC_WIDTH, DEFAULT_KWIC_WIDTH, MAX_KWIC_WIDTH])
@pytest.mark.parametrize("ignore_case", [False, True])
@pytest.mark.parametrize("ignore_diacritics", [False, True])
@pytest.mark.parametrize("whole_word", [False, True])
def test_search_query_accepts_all_valid_flag_and_width_combinations(
    width: int, ignore_case: bool, ignore_diacritics: bool, whole_word: bool
) -> None:
    query = SearchQuery(
        "educaci\u00f3n",
        ignore_case=ignore_case,
        ignore_diacritics=ignore_diacritics,
        whole_word=whole_word,
        kwic_width=width,
    )
    assert query.ignore_case is ignore_case
    assert query.ignore_diacritics is ignore_diacritics
    assert query.whole_word is whole_word
    assert query.kwic_width == width


@pytest.mark.parametrize(
    ("kwargs", "code", "field", "reason"),
    [
        ({"text": ""}, ErrorCode.CONSTRAINT_VIOLATION, "query", "empty"),
        ({"text": "   "}, ErrorCode.CONSTRAINT_VIOLATION, "query", "blank"),
        ({"text": "a\x00b"}, ErrorCode.INVALID_TEXT_VALUE, "query", "nul_character"),
        ({"text": "a\ud800"}, ErrorCode.INVALID_TEXT_VALUE, "query", "lone_surrogate"),
        ({"text": "x" * (MAX_QUERY_CODE_POINTS + 1)}, ErrorCode.VALUE_TOO_LARGE, "query", "too_long"),
        ({"text": "ok", "ignore_case": 1}, ErrorCode.CONSTRAINT_VIOLATION, "ignore_case", "not_bool"),
        ({"text": "ok", "ignore_case": 0}, ErrorCode.CONSTRAINT_VIOLATION, "ignore_case", "not_bool"),
        ({"text": "ok", "ignore_case": None}, ErrorCode.CONSTRAINT_VIOLATION, "ignore_case", "not_bool"),
        ({"text": "ok", "ignore_case": "true"}, ErrorCode.CONSTRAINT_VIOLATION, "ignore_case", "not_bool"),
        ({"text": "ok", "ignore_diacritics": 1}, ErrorCode.CONSTRAINT_VIOLATION, "ignore_diacritics", "not_bool"),
        ({"text": "ok", "ignore_diacritics": None}, ErrorCode.CONSTRAINT_VIOLATION, "ignore_diacritics", "not_bool"),
        ({"text": "ok", "whole_word": 0}, ErrorCode.CONSTRAINT_VIOLATION, "whole_word", "not_bool"),
        ({"text": "ok", "whole_word": "no"}, ErrorCode.CONSTRAINT_VIOLATION, "whole_word", "not_bool"),
        ({"text": "ok", "kwic_width": True}, ErrorCode.CONSTRAINT_VIOLATION, "kwic_width", "not_int"),
        ({"text": "ok", "kwic_width": False}, ErrorCode.CONSTRAINT_VIOLATION, "kwic_width", "not_int"),
        ({"text": "ok", "kwic_width": 60.0}, ErrorCode.CONSTRAINT_VIOLATION, "kwic_width", "not_int"),
        ({"text": "ok", "kwic_width": "60"}, ErrorCode.CONSTRAINT_VIOLATION, "kwic_width", "not_int"),
        ({"text": "ok", "kwic_width": None}, ErrorCode.CONSTRAINT_VIOLATION, "kwic_width", "not_int"),
        ({"text": "ok", "kwic_width": _IntSubclass(60)}, ErrorCode.CONSTRAINT_VIOLATION, "kwic_width", "not_int"),
        (
            {"text": "ok", "kwic_width": MIN_KWIC_WIDTH - 1},
            ErrorCode.CONSTRAINT_VIOLATION,
            "kwic_width",
            "out_of_range",
        ),
        ({"text": "ok", "kwic_width": 0}, ErrorCode.CONSTRAINT_VIOLATION, "kwic_width", "out_of_range"),
        ({"text": "ok", "kwic_width": -10}, ErrorCode.CONSTRAINT_VIOLATION, "kwic_width", "out_of_range"),
        (
            {"text": "ok", "kwic_width": MAX_KWIC_WIDTH + 1},
            ErrorCode.CONSTRAINT_VIOLATION,
            "kwic_width",
            "out_of_range",
        ),
    ],
)
def test_search_query_refuses_invalid_fields(kwargs: dict[str, Any], code: ErrorCode, field: str, reason: str) -> None:
    err = rejected(lambda: SearchQuery(**kwargs))
    assert err.code is code
    assert err.detail == {"field": field, "reason": reason}


# --- content-free error contract (PRIVACY_SECURITY P3) --------------------------------------------------------------


def test_domain_search_errors_never_leak_query_text() -> None:
    cases = (
        lambda: check_search_query(SECRET_QUERY + "\x00"),
        lambda: check_search_query(SECRET_QUERY + "\ud800"),
        lambda: check_search_query(SECRET_QUERY * 20),
        lambda: SearchQuery(SECRET_QUERY + "\x00"),
        lambda: SearchQuery(SECRET_QUERY, kwic_width=5),
        lambda: SearchQuery(SECRET_QUERY, ignore_case="yes"),  # type: ignore[arg-type]
    )
    for call in cases:
        err = rejected(call)
        rendered = f"{err} {err!r} {dict(err.detail)!r}"
        for secret in (SECRET_QUERY, "confidencial", "Participante 42"):
            assert secret not in rendered
