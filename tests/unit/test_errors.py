"""Typed domain errors are content-free by construction (ARCHITECTURE §4, PRIVACY_SECURITY §3)."""

import pytest

from aspicioqda.domain.errors import (
    AppError,
    ErrorCode,
    IntegrityError,
    InternalError,
    InvalidErrorDetailError,
    StorageError,
    UnsupportedContent,
    ValidationError,
)

UUID_UPPER = "3F2504E0-4F89-41D3-9A0C-0305E82C3301"


def test_error_carries_code_key_ids_and_detail() -> None:
    err = StorageError(ErrorCode.PROJECT_BUSY, entity_ids=(UUID_UPPER,), detail={"sqlite_error": "SQLITE_BUSY", "n": 3})
    assert err.code is ErrorCode.PROJECT_BUSY
    assert err.message_key == "error.project_busy"
    assert err.entity_ids == (UUID_UPPER.lower(),)
    assert dict(err.detail) == {"sqlite_error": "SQLITE_BUSY", "n": 3}
    assert str(err) == f"storage:PROJECT_BUSY n=3 sqlite_error=SQLITE_BUSY id={UUID_UPPER.lower()}"


def test_detail_is_read_only() -> None:
    err = InternalError(ErrorCode.INTERNAL, detail={"flag": True})
    with pytest.raises(TypeError):
        err.detail["flag"] = False  # type: ignore[index]


@pytest.mark.parametrize(
    "cls",
    [ValidationError, IntegrityError, StorageError, UnsupportedContent, InternalError],
)
def test_every_category_is_an_app_error(cls: type[AppError]) -> None:
    err = cls(ErrorCode.INTERNAL)
    assert isinstance(err, AppError)
    assert str(err).startswith(f"{cls.category}:INTERNAL")


@pytest.mark.parametrize(
    "value",
    [
        "Entrevista con Mar\u00eda",  # free text with a space and a non-ASCII letter
        "C:\\Users\\marco\\proyecto.aspicio",  # a path
        "a b",
        "",
        "x" * 65,
        "quoted'text",
        "line\nbreak",
        1.5,
        None,
        b"SQLITE_BUSY",
    ],
)
def test_detail_values_that_could_hold_content_are_refused(value: object) -> None:
    with pytest.raises(InvalidErrorDetailError):
        StorageError(ErrorCode.IO_FAILURE, detail={"cause": value})  # type: ignore[dict-item]


@pytest.mark.parametrize("key", ["Cause", "with space", "", "k" * 33, "1st"])
def test_detail_keys_must_be_identifiers(key: str) -> None:
    with pytest.raises(InvalidErrorDetailError):
        StorageError(ErrorCode.IO_FAILURE, detail={key: 1})


@pytest.mark.parametrize("value", ["not-a-uuid", "{3f2504e0-4f89-41d3-9a0c-0305e82c3301}", "nombre del documento"])
def test_entity_ids_must_be_uuids(value: str) -> None:
    with pytest.raises(InvalidErrorDetailError):
        ValidationError(ErrorCode.CONSTRAINT_VIOLATION, entity_ids=(value,))


def test_error_codes_are_unique_and_self_named() -> None:
    assert all(code.value == code.name for code in ErrorCode)
