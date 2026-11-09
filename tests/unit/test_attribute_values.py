"""Typed attribute values (``domain.attribute_values``): canonical forms, refusals and content-free errors (A7.2b).

The SQLite side of the same rules, and the proof that both agree on generated inputs, is
``tests/storage/test_schema_v2.py``.
"""

import itertools
from datetime import date
from decimal import Decimal

import pytest

from aspicioqda.domain.attribute_values import (
    MAX_NUMBER_DIGITS,
    MAX_TEXT_CODE_POINTS,
    AttributeType,
    attribute_type,
    check_canonical,
    is_canonical,
    parse_date,
    parse_number,
)
from aspicioqda.domain.errors import ErrorCode, ValidationError

NFC = "\u00e9"
NFD = "e\u0301"
ZWJ_FAMILY = "\U0001f468\u200d\U0001f469\u200d\U0001f467"

VALID: dict[str, list[str]] = {
    "text": [
        "a",
        " ",
        "\t",
        "\n",
        "\r\n",  # line endings are never converted
        "  espacios  ",
        NFC,
        NFD,
        ZWJ_FAMILY,
        "\U0001f1e8\U0001f1f7",
        "\ufeff",
        "\U0010ffff",
        "x" * MAX_TEXT_CODE_POINTS,
        "\U0001f600" * MAX_TEXT_CODE_POINTS,  # astral characters count as one code point each
        NFD * (MAX_TEXT_CODE_POINTS // 2),
    ],
    "number": [
        "0",
        "1",
        "-1",
        "10",
        "-10",
        "0.5",
        "-0.5",
        "1.5",
        "100.001",
        "1.05",
        "0.000000000000000000000000001",  # 28 digits
        "1" * MAX_NUMBER_DIGITS,
        "-" + "9" * MAX_NUMBER_DIGITS,
        "1" * 14 + "." + "1" * 14,
    ],
    "date": ["0001-01-01", "1900-03-01", "2000-02-29", "2024-02-29", "2026-11-07", "9999-12-31", "2026-12-31"],
    "boolean": ["true", "false"],
}

INVALID: dict[str, list[tuple[str, str]]] = {
    "text": [
        ("", "empty"),
        ("x" * (MAX_TEXT_CODE_POINTS + 1), "too_long"),
        ("\U0001f600" * (MAX_TEXT_CODE_POINTS + 1), "too_long"),
        ("a\x00b", "nul_character"),
        ("\x00", "nul_character"),
        ("a\ud800b", "lone_surrogate"),
        ("\udfff", "lone_surrogate"),
    ],
    "number": [
        ("", "not_canonical_number"),
        ("-", "not_canonical_number"),
        ("-0", "negative_zero"),  # the pattern alone accepts it
        ("1.50", "not_canonical_number"),
        ("1.0", "not_canonical_number"),
        ("0.0", "not_canonical_number"),
        ("-0.0", "not_canonical_number"),
        ("1.", "not_canonical_number"),
        (".5", "not_canonical_number"),
        ("-.5", "not_canonical_number"),
        ("+1", "not_canonical_number"),
        ("00", "not_canonical_number"),
        ("007", "not_canonical_number"),
        ("-01", "not_canonical_number"),
        ("1e3", "not_canonical_number"),
        ("1E3", "not_canonical_number"),
        ("1,5", "not_canonical_number"),
        ("1_000", "not_canonical_number"),
        ("1.2.3", "not_canonical_number"),
        ("--1", "not_canonical_number"),
        ("1-", "not_canonical_number"),
        (" 1", "not_canonical_number"),
        ("1 ", "not_canonical_number"),
        ("1\n", "not_canonical_number"),  # a trailing newline must not slip through ``$``
        ("\u0663", "not_canonical_number"),  # an Arabic-Indic digit is not an ASCII digit
        ("\uff11", "not_canonical_number"),  # nor is a full-width one
        ("NaN", "not_canonical_number"),
        ("Infinity", "not_canonical_number"),
        ("1" * (MAX_NUMBER_DIGITS + 1), "too_many_digits"),
        ("-" + "1" * (MAX_NUMBER_DIGITS + 1), "too_many_digits"),
        ("0." + "1" * MAX_NUMBER_DIGITS, "too_many_digits"),  # 29 digits with the leading zero
    ],
    "date": [
        ("", "not_iso_date"),
        ("2026-1-01", "not_iso_date"),
        ("2026-01-1", "not_iso_date"),
        ("20260101", "not_iso_date"),  # compact
        ("2026-W01-1", "not_iso_date"),  # week date
        ("2026-01", "not_iso_date"),  # partial
        ("2026", "not_iso_date"),
        ("2026-01-01T00:00:00", "not_iso_date"),
        ("2026-01-01 ", "not_iso_date"),
        ("2026-01-01\n", "not_iso_date"),
        ("+2026-01-01", "not_iso_date"),
        ("2026/01/01", "not_iso_date"),
        ("\u0662026-01-01", "not_iso_date"),
        ("10000-01-01", "not_iso_date"),
        ("0000-01-01", "year_out_of_range"),
        ("0000-12-31", "year_out_of_range"),
        ("2026-00-01", "not_a_calendar_date"),
        ("2026-13-01", "not_a_calendar_date"),
        ("2026-01-00", "not_a_calendar_date"),
        ("2026-01-32", "not_a_calendar_date"),
        ("2026-02-29", "not_a_calendar_date"),
        ("1900-02-29", "not_a_calendar_date"),  # divisible by 100, not by 400
        ("2026-02-30", "not_a_calendar_date"),
        ("2026-04-31", "not_a_calendar_date"),
        ("2026-06-31", "not_a_calendar_date"),
    ],
    "boolean": [
        ("", "not_boolean"),
        ("True", "not_boolean"),
        ("TRUE", "not_boolean"),
        ("False", "not_boolean"),
        ("1", "not_boolean"),
        ("0", "not_boolean"),
        ("yes", "not_boolean"),
        ("t", "not_boolean"),
        ("true ", "not_boolean"),
        (" false", "not_boolean"),
        ("true\n", "not_boolean"),
    ],
}


@pytest.mark.parametrize(("value_type", "value"), [(kind, value) for kind, values in VALID.items() for value in values])
def test_canonical_values_are_accepted(value_type: str, value: str) -> None:
    check_canonical(value_type, value)
    assert is_canonical(value_type, value)


@pytest.mark.parametrize(
    ("value_type", "value", "reason"),
    [(kind, value, reason) for kind, cases in INVALID.items() for value, reason in cases],
)
def test_other_values_are_refused_with_a_reason_token(value_type: str, value: str, reason: str) -> None:
    with pytest.raises(ValidationError) as caught:
        check_canonical(value_type, value)
    assert caught.value.detail == {"field": "value", "reason": reason}
    assert not is_canonical(value_type, value)


def test_text_is_never_normalized_trimmed_or_converted() -> None:
    assert NFC != NFD and is_canonical("text", NFC) and is_canonical("text", NFD)  # two different values
    assert is_canonical("text", "   ") and is_canonical("text", "\r\n")  # whitespace-only is a value
    assert not is_canonical("text", "")  # absence of a row is the only way to say "no value"


def test_the_text_limit_counts_code_points() -> None:
    assert is_canonical("text", "\U0001f600" * MAX_TEXT_CODE_POINTS)  # 4000 UTF-8 bytes, 1000 code points
    assert not is_canonical("text", "\U0001f600" * (MAX_TEXT_CODE_POINTS + 1))
    assert (MAX_TEXT_CODE_POINTS, MAX_NUMBER_DIGITS) == (1000, 28)


def test_negative_zero_is_refused_but_other_negative_numbers_are_not() -> None:
    assert not is_canonical("number", "-0")
    for value in ("-0.5", "-1", "-0.001", "-10"):
        assert is_canonical("number", value)


def test_numbers_convert_to_exact_decimals_never_floats() -> None:
    assert parse_number("0.1") == Decimal("0.1") and parse_number("0.1") != Decimal.from_float(0.1)
    assert type(parse_number("1")) is Decimal
    largest = "9" * MAX_NUMBER_DIGITS
    assert parse_number(largest) == Decimal(largest) and str(-parse_number(largest)) == "-" + largest  # exact, negated
    assert parse_number("0.000000000000000000000000001") < parse_number("0.00000000000000000000000001")
    assert parse_number("-0.5") < parse_number("0.5") < parse_number("1")
    with pytest.raises(ValidationError):
        parse_number("1.50")


def test_dates_convert_to_real_calendar_dates() -> None:
    assert parse_date("2024-02-29") == date(2024, 2, 29)
    assert parse_date("0001-01-01") == date.min and parse_date("9999-12-31") == date.max
    with pytest.raises(ValidationError):
        parse_date("2026-02-30")


def test_every_day_of_every_month_matches_the_calendar() -> None:
    """All (year, month, day) combinations of the boundary years: accepted exactly when the calendar says so."""
    for year, month, day in itertools.product(
        (1, 4, 100, 400, 1900, 2000, 2023, 2024, 2100, 9999), range(0, 14), range(0, 33)
    ):
        text = f"{year:04d}-{month:02d}-{day:02d}"
        try:
            date(year, month, day)
            real = True
        except ValueError:
            real = False
        assert is_canonical("date", text) is real, text


def test_unknown_types_and_non_text_values_are_refused() -> None:
    for bad_type in ("", "TEXT", "Number", "integer", "float", " text", "text "):
        with pytest.raises(ValidationError) as caught:
            check_canonical(bad_type, "x")
        assert caught.value.detail == {"field": "value_type", "reason": "unknown_type"}
        assert not is_canonical(bad_type, "x")
    with pytest.raises(ValidationError) as not_text:
        check_canonical("text", 5)  # type: ignore[arg-type]
    assert not_text.value.code is ErrorCode.INVALID_TEXT_VALUE
    for value in (5, 1.5, True, None, b"x", ("a",)):
        assert not is_canonical("text", value)
    for kind in AttributeType:  # the enum members are accepted as types
        assert attribute_type(kind) is kind and attribute_type(kind.value) is kind
    with pytest.raises(ValidationError):
        attribute_type(1)  # type: ignore[arg-type]


def test_errors_never_carry_the_value() -> None:
    secret = "Valor-Secreto-\u00d1and\u00fa-" + "x" * MAX_TEXT_CODE_POINTS
    for value_type, value in (
        ("text", secret),
        ("number", "9" * 40 + "-secreto"),
        ("date", "2026-02-30 secreto"),
        ("boolean", "secreto"),
        ("text", "a\x00secreto"),
    ):
        with pytest.raises(ValidationError) as caught:
            check_canonical(value_type, value)
        rendered = f"{caught.value} {caught.value!r} {dict(caught.value.detail)!r}"
        assert "secreto" not in rendered.lower() and "Secreto" not in rendered
        assert value not in rendered
        assert caught.value.__cause__ is None and (
            caught.value.__context__ is None or caught.value.__suppress_context__
        )
