"""Read-only repository functions behind the document-navigator filter (Stage A7.6), on a v2 project under ``tmp_path``.

``list_attribute_values`` reads the stored values of a set of attributes in batches (chunked ``IN`` lists, merged and
ordered afterwards) and ``list_attribute_value_counts`` reads the distinct stored values with their counts. Plain
SQL on a separate read-only connection is the oracle. Neither function writes, and both validate what they read.
"""

import sqlite3
import unicodedata
from collections.abc import Callable
from pathlib import Path

import pytest
from tests.storage.conftest import LockFor
from tests.storage.test_repo_attributes import add_document, attribute, put

from aspicioqda.domain.errors import ErrorCode, IntegrityError, InternalError
from aspicioqda.domain.ids import AttributeId, new_id
from aspicioqda.storage import repo, schema
from aspicioqda.storage.connection import ProjectStore, open_existing
from aspicioqda.storage.project_file import open_project

NFC = "caf\u00e9"
NFD = unicodedata.normalize("NFD", NFC)


def make_attribute(store: ProjectStore, name: str, kind: str) -> AttributeId:
    record = attribute(name, kind)
    with store.transaction() as tx:
        repo.insert_attribute(tx, record)
    return record.id


def raw(store: ProjectStore, sql: str, parameters: tuple[str | int, ...] = ()) -> list[tuple[object, ...]]:
    """The expectation: plain SQL through the store's own read transaction, never through the functions under test."""
    with store.read() as read:
        return [tuple(r) for r in read.query(sql, parameters)]


def test_values_of_the_requested_attributes_come_back_ordered_by_attribute_then_document(
    v1_store: ProjectStore,
) -> None:
    first, second, other = (make_attribute(v1_store, n, "text") for n in ("Uno", "Dos", "Otro"))
    docs = [add_document(v1_store, f"d{i}") for i in range(5)]
    for index, doc in enumerate(docs):
        put(v1_store, doc, {first: f"a{index}", second: f"b{index}", other: "x"} if index % 2 == 0 else {first: "z"})
    with v1_store.read() as read:
        found = repo.list_attribute_values(read, [second, first])
    assert [(v.attribute_id, v.document_id) for v in found] == sorted((v.attribute_id, v.document_id) for v in found)
    assert {v.attribute_id for v in found} == {first, second}  # nothing of `other`
    expected = raw(
        v1_store,
        "SELECT attribute_id, document_id, value FROM document_attribute_value WHERE attribute_id IN (?, ?)"
        " ORDER BY attribute_id, document_id",
        (first, second),
    )
    assert [(v.attribute_id, v.document_id, v.value) for v in found] == expected


@pytest.mark.parametrize("chunk", [1, 2, 3, 7, 400])
def test_the_result_is_the_same_however_the_attribute_ids_are_chunked(v1_store: ProjectStore, chunk: int) -> None:
    attributes = [make_attribute(v1_store, f"Atributo {n}", "text") for n in range(7)]
    docs = [add_document(v1_store, f"d{i}") for i in range(4)]
    for index, doc in enumerate(docs):
        put(v1_store, doc, {a: f"{index}-{n}" for n, a in enumerate(attributes) if (index + n) % 3 != 0})
    with v1_store.read() as read:
        whole = repo.list_attribute_values(read, attributes)
        chunked = repo.list_attribute_values(read, attributes, chunk=chunk)
        repeated = repo.list_attribute_values(read, [*attributes, *attributes[:3]], chunk=chunk)
    assert chunked == whole == repeated  # repeated ids count once
    assert len(whole) == len(raw(v1_store, "SELECT 1 FROM document_attribute_value"))


def test_chunk_boundaries_at_exactly_one_chunk_and_one_over(v1_store: ProjectStore) -> None:
    attributes = [make_attribute(v1_store, f"A{n}", "number") for n in range(5)]
    doc = add_document(v1_store, "d")
    put(v1_store, doc, {a: str(n) for n, a in enumerate(attributes)})
    with v1_store.read() as read:
        for size in (5, 4, 6):  # exactly all, one chunk short, one chunk wider
            assert len(repo.list_attribute_values(read, attributes, chunk=size)) == 5
        assert repo.list_attribute_values(read, [], chunk=2) == []
        with pytest.raises(InternalError):  # a chunk of no ids is a programming error, not an empty read
            repo.list_attribute_values(read, attributes, chunk=0)


def test_an_unknown_attribute_contributes_nothing_and_is_not_an_error_here(v1_store: ProjectStore) -> None:
    with v1_store.read() as read:
        assert repo.list_attribute_values(read, [AttributeId(new_id())]) == []


def test_distinct_values_are_counted_exactly_and_ordered(v1_store: ProjectStore) -> None:
    text, number, flag = (make_attribute(v1_store, n, k) for n, k in (("T", "text"), ("N", "number"), ("B", "boolean")))
    docs = [add_document(v1_store, f"d{i}") for i in range(6)]
    plan = [
        {text: NFC, number: "1", flag: "true"},
        {text: NFD, number: "1", flag: "false"},
        {text: NFC, number: "-2.5"},
        {text: "Caf\u00e9", number: "1"},
        {text: " " + NFC},
        {},
    ]
    for doc, changes in zip(docs, plan, strict=True):
        put(v1_store, doc, dict(changes))
    with v1_store.read() as read:
        counts = repo.list_attribute_value_counts(read)
    assert [(c.attribute_id, c.value_type, c.value, c.count) for c in counts] == raw(
        v1_store,
        "SELECT attribute_id, value_type, value, count(*) FROM document_attribute_value"
        " GROUP BY attribute_id, value_type, value ORDER BY attribute_id, value",
    )
    by_text = {c.value: c.count for c in counts if c.attribute_id == text}
    assert by_text == {NFC: 2, NFD: 1, "Caf\u00e9": 1, " " + NFC: 1}  # NFC and NFD, case and spaces stay distinct
    assert {c.value: c.count for c in counts if c.attribute_id == number} == {"1": 3, "-2.5": 1}
    assert {c.value: c.count for c in counts if c.attribute_id == flag} == {"true": 1, "false": 1}


def test_counting_values_of_a_project_without_values_is_empty(v1_store: ProjectStore) -> None:
    make_attribute(v1_store, "Vacio", "text")
    with v1_store.read() as read:
        assert repo.list_attribute_value_counts(read) == []


def test_both_readers_only_select_and_refuse_a_handle_that_is_not_a_transaction(v1_store: ProjectStore) -> None:
    attr = make_attribute(v1_store, "A", "text")
    doc = add_document(v1_store, "d")
    put(v1_store, doc, {attr: "x"})
    before = raw(v1_store, "SELECT * FROM document_attribute_value")
    with v1_store.read() as read:  # a read transaction is query-only: the functions only ever SELECT
        repo.list_attribute_values(read, [attr])
        repo.list_attribute_value_counts(read)
    with pytest.raises(InternalError) as excinfo:
        repo.list_attribute_values(object(), [attr])  # type: ignore[arg-type]
    assert excinfo.value.code is ErrorCode.STATEMENT_NOT_ALLOWED
    assert raw(v1_store, "SELECT * FROM document_attribute_value") == before


def test_a_stored_row_that_fails_validation_is_an_integrity_error_with_ids_only(
    created_project: Callable[..., Path], lock_for: LockFor
) -> None:
    """The CHECK constraint refuses a bad value, so a damaged row is made with a plain connection that switches the
    CHECK off; both readers must then fail closed with ids and a reason token only, never the value."""
    path = created_project()
    store = open_project(path, lock=lock_for(path))
    attr = make_attribute(store, "Numero", "number")
    doc = add_document(store, "d")
    put(store, doc, {attr: "12"})
    store.close()
    conn = sqlite3.connect(path, autocommit=True)
    try:
        conn.execute("PRAGMA ignore_check_constraints = ON")
        conn.execute("UPDATE document_attribute_value SET value = ? WHERE attribute_id = ?", ("1.50", attr))
    finally:
        conn.close()
    reopened = open_existing(path, max_user_version=schema.CURRENT_SCHEMA_VERSION, lock=lock_for(path))
    try:
        with reopened.read() as read:
            for reader in (
                lambda: repo.list_attribute_values(read, [attr]),
                lambda: repo.list_attribute_value_counts(read),
            ):
                with pytest.raises(IntegrityError) as excinfo:
                    reader()
                assert excinfo.value.code is ErrorCode.INVALID_STORED_RECORD and excinfo.value.entity_ids != ()
                assert "1.50" not in f"{excinfo.value} {dict(excinfo.value.detail)}"
    finally:
        reopened.close()
