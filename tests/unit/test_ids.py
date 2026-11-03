import uuid

import pytest
from hypothesis import given
from hypothesis import strategies as st

from aspicioqda.domain.ids import InvalidIdError, new_id, parse_id


def test_new_id_is_lowercase_canonical_uuid4() -> None:
    value = new_id()
    assert value == value.lower()
    assert len(value) == 36
    assert uuid.UUID(value).version == 4
    assert parse_id(value) == value


def test_new_ids_differ() -> None:
    assert len({new_id() for _ in range(1000)}) == 1000


def test_parse_lowercases_uppercase_guid() -> None:
    assert parse_id("0F8FAD5B-D9CB-469F-A165-70867728950E") == "0f8fad5b-d9cb-469f-a165-70867728950e"


@pytest.mark.parametrize(
    "text",
    [
        "",
        "0f8fad5bd9cb469fa16570867728950e",
        "{0f8fad5b-d9cb-469f-a165-70867728950e}",
        "urn:uuid:0f8fad5b-d9cb-469f-a165-70867728950e",
        " 0f8fad5b-d9cb-469f-a165-70867728950e",
        "0f8fad5b-d9cb-469f-a165-70867728950e\n",
        "0f8fad5g-d9cb-469f-a165-70867728950e",
    ],
)
def test_parse_rejects_non_canonical_forms(text: str) -> None:
    with pytest.raises(InvalidIdError):
        parse_id(text)


@given(st.uuids())
def test_parse_round_trips_any_uuid(value: uuid.UUID) -> None:
    assert parse_id(str(value).upper()) == str(value)
