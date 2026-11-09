"""Repository functions for document groups and memberships (Stage A7.3), on a v2 project under ``tmp_path``.

Plain SQL is the oracle. The application-level rules (name policy, backups, stale views) are tested in
``tests/app/test_app_groups.py``; here: what the repository itself guarantees.
"""

from typing import Any

import pytest

from aspicioqda.domain.digests import sha256_bytes, sha256_text
from aspicioqda.domain.errors import ErrorCode, InternalError, ValidationError
from aspicioqda.domain.ids import AuthorId, DocumentGroupId, DocumentId, RevisionId, new_id
from aspicioqda.domain.records import Document, DocumentGroup, SourceRevision, Timestamp
from aspicioqda.storage import repo
from aspicioqda.storage.connection import ProjectStore
from aspicioqda.storage.transaction import WriteTransaction

A = AuthorId("0b4f6c1e-2d3a-4b5c-8d9e-0f1a2b3c4d5e")  # the author every conftest project is created with
T = Timestamp("2026-11-04T09:15:00.250Z")
T2 = Timestamp("2026-11-05T09:15:00.250Z")


def group(name: str, *, at: Timestamp = T, group_id: str | None = None) -> DocumentGroup:
    return DocumentGroup(DocumentGroupId(group_id or new_id()), name, "", at, A, at, A)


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


def rows(store: ProjectStore, sql: str) -> list[tuple[object, ...]]:
    with store.read() as read:
        return [tuple(r) for r in read.query(sql)]


def test_groups_are_stored_listed_in_creation_order_and_read_back_exactly(v1_store: ProjectStore) -> None:
    second, first = group("Beta", at=T2), group("Alfa\u0301", at=T)
    with v1_store.transaction() as tx:
        repo.insert_document_group(tx, second)
        repo.insert_document_group(tx, first)
    with v1_store.read() as read:
        assert repo.list_document_groups(read) == [first, second]  # creation time, then id
        assert (
            repo.get_document_group(read, first.id) == first
            and repo.get_document_group(read, DocumentGroupId(new_id())) is None
        )
    assert rows(v1_store, "SELECT name FROM document_group ORDER BY created_at, id") == [("Alfa\u0301",), ("Beta",)]


def test_names_are_unique_by_exact_text_in_insert_and_change(v1_store: ProjectStore) -> None:
    nfc, nfd = group("caf\u00e9"), group("cafe\u0301")
    with v1_store.transaction() as tx:
        repo.insert_document_group(tx, nfc)
        repo.insert_document_group(tx, nfd)  # a different name
    with pytest.raises(ValidationError) as duplicate, v1_store.transaction() as tx:
        repo.insert_document_group(tx, group("caf\u00e9"))
    assert duplicate.value.code is ErrorCode.DUPLICATE_NAME
    renamed = DocumentGroup(nfd.id, "caf\u00e9", "", T, A, T2, A)  # would collide with the NFC group
    with v1_store.read() as read, pytest.raises(ValidationError) as collision:
        repo.check_group_change(read, renamed)
    assert collision.value.code is ErrorCode.DUPLICATE_NAME
    with v1_store.read() as read:  # its own current name is not a collision
        repo.check_group_change(read, DocumentGroup(nfd.id, "cafe\u0301", "otra", T, A, T2, A))


def test_a_change_may_only_alter_name_and_description(v1_store: ProjectStore) -> None:
    stored = group("Caso")
    with v1_store.transaction() as tx:
        repo.insert_document_group(tx, stored)
    with v1_store.read() as read, pytest.raises(ValidationError) as immutable:
        repo.check_group_change(read, DocumentGroup(stored.id, "Caso", "", T2, A, T2, A))  # created_at differs
    assert immutable.value.detail == {"field": "created_at", "reason": "immutable"}
    with v1_store.read() as read, pytest.raises(ValidationError) as missing:
        repo.check_group_change(read, group("Otro"))
    assert missing.value.code is ErrorCode.REFERENCE_NOT_FOUND
    changed = DocumentGroup(stored.id, "Nuevo", "desc", T, A, T2, A)
    with v1_store.transaction() as tx:
        repo.update_document_group(tx, changed, expected_modified_at=T)
    with v1_store.read() as read:
        assert repo.get_document_group(read, stored.id) == changed
    with pytest.raises(ValidationError) as stale, v1_store.transaction() as tx:  # the stored modification time moved on
        repo.update_document_group(tx, DocumentGroup(stored.id, "Tercero", "", T, A, T2, A), expected_modified_at=T)
    assert stale.value.detail["reason"] == "changed"


def test_members_are_replaced_atomically_and_only_membership_rows_change(v1_store: ProjectStore) -> None:
    docs = [add_document(v1_store, f"doc{i}") for i in range(4)]
    g, other = group("G"), group("Otro")
    with v1_store.transaction() as tx:
        repo.insert_document_group(tx, g)
        repo.insert_document_group(tx, other)
        repo.replace_group_members(tx, other.id, expected=(), desired=docs[:2], created_at=T, created_by=A)
        added, removed = repo.replace_group_members(
            tx, g.id, expected=(), desired=[docs[2], docs[0], docs[0]], created_at=T2, created_by=A
        )
    assert (added, removed) == (tuple(sorted({docs[0], docs[2]})), ())
    with v1_store.transaction() as tx:
        added, removed = repo.replace_group_members(
            tx, g.id, expected=[docs[0], docs[2]], desired=[docs[2], docs[3]], created_at=T2, created_by=A
        )
    assert (added, removed) == ((docs[3],), (docs[0],))
    assert rows(v1_store, f"SELECT document_id FROM document_group_member WHERE group_id = '{g.id}' ORDER BY 1") == [
        (d,) for d in sorted([docs[2], docs[3]])
    ]
    assert rows(v1_store, f"SELECT count(*) FROM document_group_member WHERE group_id = '{other.id}'") == [(2,)]
    assert rows(v1_store, "SELECT DISTINCT created_by FROM document_group_member") == [(A,)]
    assert rows(v1_store, f"SELECT modified_at FROM document_group WHERE id = '{g.id}'") == [
        (T,)
    ]  # the group row is untouched
    with v1_store.read() as read:
        assert repo.list_group_member_ids(read, g.id) == sorted([docs[2], docs[3]])
        memberships = repo.list_group_memberships(read)
        assert memberships == sorted(memberships)


def test_membership_refusals_leave_everything_as_it_was(v1_store: ProjectStore) -> None:
    docs = [add_document(v1_store, f"doc{i}") for i in range(2)]
    g = group("G")
    with v1_store.transaction() as tx:
        repo.insert_document_group(tx, g)
        repo.replace_group_members(tx, g.id, expected=(), desired=[docs[0]], created_at=T, created_by=A)
    unknown = DocumentId(new_id())
    attempts = [
        (g.id, (), [docs[1]], "members_changed"),  # stale expected set
        (g.id, [docs[0]], [docs[1], unknown], None),  # unknown document
        (DocumentGroupId(new_id()), (), [docs[1]], None),  # unknown group
        (g.id, [docs[0]], ["no-es-un-uuid"], None),
    ]
    for group_id, expected, desired, reason in attempts:
        with pytest.raises(ValidationError) as caught, v1_store.transaction() as tx:
            repo.replace_group_members(tx, group_id, expected=expected, desired=desired, created_at=T, created_by=A)  # type: ignore[arg-type]
        assert caught.value.code in {ErrorCode.REFERENCE_NOT_FOUND, ErrorCode.CONSTRAINT_VIOLATION}
        if reason:
            assert caught.value.detail["reason"] == reason
    assert rows(v1_store, "SELECT document_id FROM document_group_member") == [(docs[0],)]


def test_a_fault_after_the_deletes_rolls_the_membership_replacement_back(
    v1_store: ProjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    docs = [add_document(v1_store, f"doc{i}") for i in range(3)]
    g = group("G")
    with v1_store.transaction() as tx:
        repo.insert_document_group(tx, g)
        repo.replace_group_members(tx, g.id, expected=(), desired=docs[:2], created_at=T, created_by=A)
    real = WriteTransaction.execute

    def failing(self: WriteTransaction, sql: str, parameters: tuple[Any, ...] = ()) -> int:
        if sql.startswith("INSERT INTO document_group_member"):
            raise InternalError(ErrorCode.INTERNAL, detail={"reason": "injected"})
        return real(self, sql, parameters)

    monkeypatch.setattr(WriteTransaction, "execute", failing)
    with pytest.raises(InternalError), v1_store.transaction() as tx:
        repo.replace_group_members(tx, g.id, expected=docs[:2], desired=[docs[2]], created_at=T, created_by=A)
    monkeypatch.undo()
    assert rows(v1_store, "SELECT document_id FROM document_group_member ORDER BY 1") == [
        (d,) for d in sorted(docs[:2])
    ]


def test_deleting_a_group_cascades_to_exactly_its_memberships(v1_store: ProjectStore) -> None:
    docs = [add_document(v1_store, f"doc{i}") for i in range(3)]
    keep, doomed = group("Queda"), group("Se va")
    with v1_store.transaction() as tx:
        for g in (keep, doomed):
            repo.insert_document_group(tx, g)
        repo.replace_group_members(tx, keep.id, expected=(), desired=docs[:1], created_at=T, created_by=A)
        repo.replace_group_members(tx, doomed.id, expected=(), desired=docs, created_at=T, created_by=A)
    documents_before = rows(v1_store, "SELECT * FROM document ORDER BY id")
    revisions_before = rows(v1_store, "SELECT * FROM source_revision ORDER BY id")
    with pytest.raises(ValidationError) as stale_count, v1_store.transaction() as tx:
        repo.delete_document_group(tx, doomed.id, expected_modified_at=T, expected_members=2)
    assert stale_count.value.detail["reason"] == "changed"
    with pytest.raises(ValidationError), v1_store.transaction() as tx:
        repo.delete_document_group(tx, doomed.id, expected_modified_at=T2, expected_members=3)  # stale view
    assert rows(v1_store, "SELECT count(*) FROM document_group") == [(2,)]
    with v1_store.transaction() as tx:
        assert repo.delete_document_group(tx, doomed.id, expected_modified_at=T, expected_members=3) == 3
    assert rows(v1_store, "SELECT id FROM document_group") == [(keep.id,)]
    assert rows(v1_store, "SELECT group_id FROM document_group_member") == [(keep.id,)]
    assert rows(v1_store, "SELECT * FROM document ORDER BY id") == documents_before  # documents are never deleted
    assert rows(v1_store, "SELECT * FROM source_revision ORDER BY id") == revisions_before


def test_writes_need_a_write_transaction_and_reads_never_write(v1_store: ProjectStore) -> None:
    with v1_store.read() as read:
        with pytest.raises(InternalError) as in_read:
            repo.insert_document_group(read, group("X"))  # type: ignore[arg-type]
        assert in_read.value.code is ErrorCode.WRITE_IN_READ_TRANSACTION
        assert repo.list_document_groups(read) == [] and repo.list_group_memberships(read) == []
