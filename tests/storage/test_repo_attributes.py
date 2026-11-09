"""Repository functions for attributes and document values (Stage A7.4), on a v2 project under ``tmp_path``.

Plain SQL is the oracle. The application-level rules (name policy, backups, stale views) are tested in
``tests/app/test_app_attributes.py``; here: what the repository itself guarantees.
"""

from dataclasses import replace

import pytest

from aspicioqda.domain.digests import sha256_bytes, sha256_text
from aspicioqda.domain.errors import ErrorCode, StorageError, ValidationError
from aspicioqda.domain.ids import AttributeId, AuthorId, DocumentId, RevisionId, new_id
from aspicioqda.domain.records import Attribute, Document, DocumentAttributeValue, SourceRevision, Timestamp
from aspicioqda.storage import repo
from aspicioqda.storage.connection import ProjectStore

A = AuthorId("0b4f6c1e-2d3a-4b5c-8d9e-0f1a2b3c4d5e")  # the author every conftest project is created with
T = Timestamp("2026-11-04T09:15:00.250Z")
T2 = Timestamp("2026-11-05T09:15:00.250Z")


def attribute(name: str, value_type: str = "text", *, at: Timestamp = T) -> Attribute:
    return Attribute(AttributeId(new_id()), name, value_type, "", at, A, at, A)


def add_document(store: ProjectStore, name: str) -> DocumentId:
    doc = Document(DocumentId(new_id()), name, "", T, A, T, A)
    raw = name.encode()
    rev = SourceRevision(
        RevisionId(new_id()), doc.id, 1, raw, sha256_bytes(raw), "d.txt", "txt", None, "utf-8", False, "none",
        name, sha256_text(name), len(name), True, T,
    )  # fmt: skip
    with store.transaction() as tx:
        repo.insert_document(tx, doc, rev)
    return doc.id


def stored(store: ProjectStore) -> list[tuple[object, ...]]:
    with store.read() as read:
        return [tuple(r) for r in read.query("SELECT document_id, attribute_id, value FROM document_attribute_value")]


def put(store: ProjectStore, document_id: DocumentId, changes: dict[AttributeId, str | None]) -> repo.ValuePlan:
    with store.read() as read:
        current = {v.attribute_id: v.value for v in repo.list_document_attribute_values(read, document_id)}
    with store.transaction() as tx:
        return repo.replace_document_attribute_values(
            tx, document_id, expected=current, changes=changes, now=T2, author=A
        )


def test_records_validate_the_type_and_the_canonical_value() -> None:
    with pytest.raises(ValidationError) as bad_type:
        attribute("X", "integer")
    assert bad_type.value.detail["field"] == "value_type"
    doc, attr = DocumentId(new_id()), AttributeId(new_id())
    with pytest.raises(ValidationError) as bad_value:
        DocumentAttributeValue(doc, attr, "number", "1.50", T, A, T, A)
    assert bad_value.value.detail == {"field": "value", "reason": "not_canonical_number"}
    assert DocumentAttributeValue(doc, attr, "boolean", "false", T, A, T, A).value == "false"


def test_attributes_are_stored_listed_in_creation_order_and_read_back_exactly(v1_store: ProjectStore) -> None:
    second, first = attribute("Beta", "number", at=T2), attribute("Alfa\u0301", "date", at=T)
    with v1_store.transaction() as tx:
        repo.insert_attribute(tx, second)
        repo.insert_attribute(tx, first)
    with v1_store.read() as read:
        assert repo.list_attributes(read) == [first, second]
        assert repo.get_attribute(read, first.id) == first
        assert repo.get_attribute(read, AttributeId(new_id())) is None


def test_names_are_unique_by_exact_text_in_insert_and_change(v1_store: ProjectStore) -> None:
    nfc, nfd = attribute("caf\u00e9"), attribute("cafe\u0301")
    with v1_store.transaction() as tx:
        repo.insert_attribute(tx, nfc)
        repo.insert_attribute(tx, nfd)  # a different name
    with pytest.raises(ValidationError) as duplicate, v1_store.transaction() as tx:
        repo.insert_attribute(tx, attribute("caf\u00e9", "number"))
    assert duplicate.value.code is ErrorCode.DUPLICATE_NAME
    with v1_store.read() as read, pytest.raises(ValidationError) as collision:
        repo.check_attribute_change(read, replace(nfd, name="caf\u00e9", modified_at=T2))
    assert collision.value.code is ErrorCode.DUPLICATE_NAME
    with v1_store.read() as read:  # its own current name is not a collision
        repo.check_attribute_change(read, replace(nfd, description="otra", modified_at=T2))


def test_a_change_may_only_alter_name_and_description_never_the_type(v1_store: ProjectStore) -> None:
    stored_attribute = attribute("Caso", "text")
    with v1_store.transaction() as tx:
        repo.insert_attribute(tx, stored_attribute)
    other_type, other_creation = (
        replace(stored_attribute, value_type="number"),
        replace(stored_attribute, created_at=T2),
    )
    for field, changed in (("value_type", other_type), ("created_at", other_creation)):
        with v1_store.read() as read, pytest.raises(ValidationError) as immutable:
            repo.check_attribute_change(read, changed)
        assert immutable.value.detail == {"field": field, "reason": "immutable"}
    ghost = attribute("Fantasma")
    with v1_store.read() as read, pytest.raises(ValidationError) as missing:
        repo.check_attribute_change(read, ghost)
    assert missing.value.code is ErrorCode.REFERENCE_NOT_FOUND
    renamed = replace(stored_attribute, name="Otro", description="d", modified_at=T2)
    with v1_store.transaction() as tx:
        repo.update_attribute(tx, renamed, expected_modified_at=T)
    with v1_store.read() as read:
        assert repo.get_attribute(read, stored_attribute.id) == renamed
    with pytest.raises(ValidationError) as stale, v1_store.transaction() as tx:  # the view of T is out of date now
        repo.update_attribute(tx, replace(renamed, name="Tercero"), expected_modified_at=T)
    assert stale.value.detail["reason"] == "changed"


def test_value_changes_are_planned_and_applied_in_one_transaction(v1_store: ProjectStore) -> None:
    doc = add_document(v1_store, "doc")
    text, number = attribute("Texto", "text"), attribute("Numero", "number")
    with v1_store.transaction() as tx:
        repo.insert_attribute(tx, text)
        repo.insert_attribute(tx, number)
    added = put(v1_store, doc, {text.id: "uno", number.id: "1.5"})
    assert (added.added, added.replaced, added.cleared, added.destroys_data) == (
        tuple(sorted((text.id, number.id))),
        (),
        (),
        False,
    )
    mixed = put(v1_store, doc, {text.id: "dos", number.id: None})
    assert (mixed.replaced, mixed.cleared, mixed.destroys_data) == ((text.id,), (number.id,), True)
    assert stored(v1_store) == [(doc, text.id, "dos")]
    nothing = put(v1_store, doc, {text.id: "dos", number.id: None})
    assert nothing.empty and not nothing.destroys_data
    with v1_store.read() as read:
        (row,) = repo.list_document_attribute_values(read, doc)
    assert (row.created_at, row.modified_at, row.value_type) == (T2, T2, "text")  # created by the first batch


def test_a_failing_batch_inside_a_transaction_leaves_every_value_as_it_was(v1_store: ProjectStore) -> None:
    doc = add_document(v1_store, "doc")
    text, number = attribute("Texto", "text"), attribute("Numero", "number")
    with v1_store.transaction() as tx:
        repo.insert_attribute(tx, text)
        repo.insert_attribute(tx, number)
    put(v1_store, doc, {text.id: "uno"})
    before = stored(v1_store)
    ghost = AttributeId(new_id())
    bad_batches: list[dict[AttributeId, str | None]] = [
        {text.id: "dos", number.id: "1.50"},  # not canonical
        {text.id: "dos", ghost: "x"},  # unknown attribute
        {text.id: None, number.id: "x"},
    ]
    for changes in bad_batches:
        with pytest.raises(ValidationError):
            put(v1_store, doc, changes)
        assert stored(v1_store) == before
    with pytest.raises(ValidationError) as stale, v1_store.transaction() as tx:
        repo.replace_document_attribute_values(tx, doc, expected={}, changes={text.id: "x"}, now=T2, author=A)
    assert stale.value.detail["reason"] == "values_changed"
    with pytest.raises(ValidationError) as no_document:
        put(v1_store, DocumentId(new_id()), {text.id: "x"})
    assert no_document.value.detail["entity"] == "document"
    assert stored(v1_store) == before


def test_a_batch_that_raises_midway_rolls_back_earlier_writes_of_the_same_transaction(
    v1_store: ProjectStore,
) -> None:
    doc = add_document(v1_store, "doc")
    text = attribute("Texto", "text")
    with v1_store.transaction() as tx:
        repo.insert_attribute(tx, text)
    put(v1_store, doc, {text.id: "uno"})
    with pytest.raises(StorageError), v1_store.transaction() as tx:
        repo.replace_document_attribute_values(
            tx, doc, expected={text.id: "uno"}, changes={text.id: "dos"}, now=T2, author=A
        )
        raise StorageError(ErrorCode.IO_FAILURE, detail={"reason": "injected"})
    assert stored(v1_store) == [(doc, text.id, "uno")]


def test_deleting_an_attribute_removes_exactly_its_values(v1_store: ProjectStore) -> None:
    docs = [add_document(v1_store, f"doc{n}") for n in range(2)]
    keep, drop = attribute("Se queda"), attribute("Se va")
    with v1_store.transaction() as tx:
        repo.insert_attribute(tx, keep)
        repo.insert_attribute(tx, drop)
    for doc in docs:
        put(v1_store, doc, {keep.id: "k", drop.id: "d"})
    with pytest.raises(ValidationError) as wrong_count, v1_store.transaction() as tx:
        repo.delete_attribute(tx, drop.id, expected_modified_at=T, expected_values=1)
    assert wrong_count.value.detail["reason"] == "changed"
    with pytest.raises(ValidationError), v1_store.transaction() as tx:
        repo.delete_attribute(tx, drop.id, expected_modified_at=T2, expected_values=2)  # stale modification time
    assert len(stored(v1_store)) == 4
    with v1_store.transaction() as tx:
        assert repo.delete_attribute(tx, drop.id, expected_modified_at=T, expected_values=2) == 2
    assert sorted(stored(v1_store)) == sorted((doc, keep.id, "k") for doc in docs)
    with v1_store.read() as read:
        assert [a.id for a in repo.list_attributes(read)] == [keep.id]
        assert len(repo.list_documents(read)) == 2  # documents are never deleted
        assert repo.count_attribute_values(read) == {keep.id: 2}
