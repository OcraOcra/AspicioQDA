"""Document groups and membership (Stage A7.3): commands and queries, on synthetic projects under ``tmp_path``.

Groups are flat; a document may be in any number of groups or none; deleting a group deletes only its memberships.
Independent SQL (a plain read-only ``sqlite3`` connection) is the oracle for what is stored.
"""

import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from aspicioqda.app import session as session_module
from aspicioqda.app.commands import apply_code, create_code, create_quotation, import_text_document
from aspicioqda.app.groups import (
    DocumentGroupView,
    create_document_group,
    delete_document_group,
    document_groups,
    edit_document_group,
    set_group_members,
)
from aspicioqda.app.queries import list_documents
from aspicioqda.app.session import BackupOutcome, ProjectSession, SessionOpened, session_store
from aspicioqda.domain.errors import AppError, ErrorCode, StorageError, ValidationError
from aspicioqda.domain.groups import MAX_GROUP_NAME_CODE_POINTS
from aspicioqda.domain.ids import DocumentGroupId, DocumentId
from aspicioqda.domain.records import Timestamp
from aspicioqda.storage import repo
from aspicioqda.storage.backup import BackupPurpose, backup_folder_for, inspect_backups
from aspicioqda.storage.transaction import WriteTransaction

type WriteSource = Callable[[str, bytes], Path]

NFC = "Grupo caf\u00e9"
NFD = "Grupo cafe\u0301"
TEXT = "Uno dos tres\ncuatro cinco\n"
SECRET_GROUP = "Grupo confidencial Hospital San Juan"


def oracle(path: Path, sql: str, parameters: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        return list(conn.execute(sql, parameters).fetchall())
    finally:
        conn.close()


def documents(session: ProjectSession, write_source: WriteSource, count: int = 3) -> list[DocumentId]:
    return [
        import_text_document(session, write_source(f"doc{i}.txt", f"Documento {i}\n{TEXT}".encode())).document_id
        for i in range(count)
    ]


def view(session: ProjectSession, group_id: DocumentGroupId) -> DocumentGroupView:
    (found,) = [g for g in document_groups(session) if g.group_id == group_id]
    return found


def members_of(path: Path, group_id: str) -> list[str]:
    return [
        row[0]
        for row in oracle(
            path, "SELECT document_id FROM document_group_member WHERE group_id = ? ORDER BY 1", (group_id,)
        )
    ]


# --- creating groups ------------------------------------------------------------------------------------------------


def test_creating_a_group_takes_no_backup_and_lists_it(session: ProjectSession, project_path: Path) -> None:
    before = len(list(backup_folder_for(project_path).glob("*"))) if backup_folder_for(project_path).exists() else 0
    group_id = create_document_group(session, "Municipio A", description="Primer caso")
    (found,) = document_groups(session)
    assert (found.group_id, found.name, found.description, found.members) == (
        group_id,
        "Municipio A",
        "Primer caso",
        (),
    )
    assert oracle(project_path, "SELECT id, name, description, created_by, modified_by FROM document_group") == [
        (group_id, "Municipio A", "Primer caso", session.author_id, session.author_id)
    ]
    after = len(list(backup_folder_for(project_path).glob("*"))) if backup_folder_for(project_path).exists() else 0
    assert after == before  # creating overwrites nothing: no destructive backup


def test_descriptions_are_optional_and_kept_exactly(session: ProjectSession) -> None:
    plain = create_document_group(session, "Sin descripcion")
    odd = create_document_group(
        session, "Con descripcion", description="  espacios\r\ny\u0301 NFD \U0001f469\u200d\U0001f4bb  "
    )
    by_id = {g.group_id: g for g in document_groups(session)}
    assert by_id[plain].description == ""
    assert by_id[odd].description == "  espacios\r\ny\u0301 NFD \U0001f469\u200d\U0001f4bb  "


@pytest.mark.parametrize(
    ("name", "reason"),
    [
        ("", "empty"),
        (" ", "whitespace_only"),
        ("\t\n", "whitespace_only"),
        ("\u00a0\u3000", "whitespace_only"),  # no-break and ideographic spaces
        ("x" * (MAX_GROUP_NAME_CODE_POINTS + 1), "too_long"),
        ("\U0001f600" * (MAX_GROUP_NAME_CODE_POINTS + 1), "too_long"),
        ("a\x00b", "nul_character"),
        ("a\ud800b", "lone_surrogate"),
    ],
)
def test_invalid_names_are_refused_with_content_free_errors(session: ProjectSession, name: str, reason: str) -> None:
    with pytest.raises(ValidationError) as caught:
        create_document_group(session, name)
    assert caught.value.detail == {"field": "name", "reason": reason}
    assert name.isspace() or not name or name not in f"{caught.value} {caught.value!r}"
    assert document_groups(session) == ()


def test_the_name_limit_counts_code_points_and_names_are_stored_exactly(session: ProjectSession) -> None:
    longest = create_document_group(session, "\U0001f600" * MAX_GROUP_NAME_CODE_POINTS)  # 128 astral code points
    padded = create_document_group(session, "  Con espacios  ")  # not trimmed
    by_id = {g.group_id: g.name for g in document_groups(session)}
    assert by_id[longest] == "\U0001f600" * 128 and by_id[padded] == "  Con espacios  "


def test_names_are_unique_by_exact_text_nfc_and_nfd_are_different(session: ProjectSession) -> None:
    create_document_group(session, NFC)
    create_document_group(session, NFD)  # a different name
    create_document_group(session, NFC.lower())  # and so is another case
    with pytest.raises(ValidationError) as duplicate:
        create_document_group(session, NFC)
    assert duplicate.value.code is ErrorCode.DUPLICATE_NAME
    assert {g.name for g in document_groups(session)} == {NFC, NFD, NFC.lower()}


# --- queries --------------------------------------------------------------------------------------------------------


def test_the_overview_is_deterministic_and_read_only(
    session: ProjectSession, write_source: WriteSource, project_path: Path
) -> None:
    docs = documents(session, write_source, 4)
    first = create_document_group(session, "Zeta")
    second = create_document_group(session, "Alfa")
    set_group_members(session, first, expected_members=(), members=[docs[3], docs[0], docs[2]])
    overview = document_groups(session)
    assert [g.group_id for g in overview] == [first, second]  # creation order, not name order
    assert overview[0].member_ids == (docs[0], docs[2], docs[3])  # the documents' own listing order
    assert [m.name for m in overview[0].members] == [
        d.name for d in list_documents(session) if d.document_id in {docs[0], docs[2], docs[3]}
    ]
    assert overview == document_groups(session)  # repeatable
    store, _author = session_store(session)
    with store.read() as read, pytest.raises(AppError):
        read.query("DELETE FROM document_group")  # a read transaction cannot write


def test_the_overview_equals_an_independent_sql_oracle(
    session: ProjectSession, write_source: WriteSource, project_path: Path
) -> None:
    docs = documents(session, write_source, 5)
    groups = [create_document_group(session, f"Grupo {i}") for i in range(4)]
    plan = {groups[0]: docs[:3], groups[1]: [docs[4]], groups[2]: [], groups[3]: docs}
    for group_id, members in plan.items():
        set_group_members(session, group_id, expected_members=(), members=members)
    expected = oracle(
        project_path,
        "SELECT g.id, g.name, (SELECT group_concat(m.document_id) FROM document_group_member m WHERE m.group_id = g.id)"
        " FROM document_group g ORDER BY g.created_at, g.id",
    )
    for found, (group_id, name, concatenated) in zip(document_groups(session), expected, strict=True):
        assert (found.group_id, found.name) == (group_id, name)
        assert set(found.member_ids) == (set(concatenated.split(",")) if concatenated else set())


# --- membership -----------------------------------------------------------------------------------------------------


def test_documents_belong_to_zero_one_or_many_groups(session: ProjectSession, write_source: WriteSource) -> None:
    docs = documents(session, write_source, 3)
    a, b = create_document_group(session, "A"), create_document_group(session, "B")
    set_group_members(session, a, expected_members=(), members=[docs[0], docs[1]])
    set_group_members(session, b, expected_members=(), members=[docs[1]])
    by_name = {g.name: g.member_ids for g in document_groups(session)}
    assert by_name == {"A": (docs[0], docs[1]), "B": (docs[1],)}
    in_groups = {d: [n for n, ids in by_name.items() if d in ids] for d in docs}
    assert in_groups == {docs[0]: ["A"], docs[1]: ["A", "B"], docs[2]: []}  # one, several, none


def test_adding_only_takes_no_backup_and_removing_takes_the_verified_backup(
    session: ProjectSession, write_source: WriteSource, project_path: Path
) -> None:
    docs = documents(session, write_source, 3)
    group = create_document_group(session, "Caso")
    marker = len(oracle(project_path, "SELECT 1 FROM document_group"))
    added = set_group_members(session, group, expected_members=(), members=docs[:2])
    assert (added.added, added.removed, added.backup) == (2, 0, None)  # additions only: nothing destroyed
    removed = set_group_members(session, group, expected_members=docs[:2], members=[docs[0]])
    assert (removed.added, removed.removed) == (0, 1) and removed.backup in {
        BackupOutcome.CREATED,
        BackupOutcome.REUSED,
    }
    mixed = set_group_members(session, group, expected_members=[docs[0]], members=[docs[2]])
    assert (mixed.added, mixed.removed) == (1, 1) and mixed.backup is not None  # a mixed command is destructive
    assert members_of(project_path, group) == [docs[2]] and marker == 1


def test_an_unchanged_member_set_writes_nothing_and_takes_no_backup(
    session: ProjectSession, write_source: WriteSource, project_path: Path
) -> None:
    docs = documents(session, write_source, 2)
    group = create_document_group(session, "Caso")
    set_group_members(session, group, expected_members=(), members=docs)
    before = oracle(project_path, "SELECT * FROM document_group_member ORDER BY 1, 2")
    same = set_group_members(session, group, expected_members=docs, members=list(reversed(docs)))
    assert (same.added, same.removed, same.backup) == (0, 0, None)
    assert oracle(project_path, "SELECT * FROM document_group_member ORDER BY 1, 2") == before


def test_duplicate_member_ids_count_once_and_bad_ids_are_refused(
    session: ProjectSession, write_source: WriteSource, project_path: Path
) -> None:
    docs = documents(session, write_source, 2)
    group = create_document_group(session, "Caso")
    result = set_group_members(session, group, expected_members=(), members=[docs[0], docs[0], docs[1], docs[0]])
    assert result.added == 2 and members_of(project_path, group) == sorted(docs)
    for bad in (["no-es-un-uuid"], [docs[0].upper()], [""], [None]):
        with pytest.raises(ValidationError) as caught:
            set_group_members(session, group, expected_members=docs, members=bad)  # type: ignore[arg-type]
        assert caught.value.code is ErrorCode.CONSTRAINT_VIOLATION
    assert members_of(project_path, group) == sorted(docs)


def test_unknown_groups_and_documents_are_refused_without_any_change(
    session: ProjectSession, write_source: WriteSource, project_path: Path
) -> None:
    docs = documents(session, write_source, 1)
    group = create_document_group(session, "Caso")
    missing_doc = "ffffffff-ffff-4fff-8fff-ffffffffffff"
    with pytest.raises(ValidationError) as unknown_doc:
        set_group_members(session, group, expected_members=(), members=[docs[0], DocumentId(missing_doc)])
    assert unknown_doc.value.code is ErrorCode.REFERENCE_NOT_FOUND and unknown_doc.value.detail["entity"] == "document"
    assert members_of(project_path, group) == []  # the valid document was not added either
    with pytest.raises(ValidationError) as unknown_group:
        set_group_members(session, DocumentGroupId(missing_doc), expected_members=(), members=docs)
    assert unknown_group.value.code is ErrorCode.REFERENCE_NOT_FOUND


# --- stale views ----------------------------------------------------------------------------------------------------


def test_a_stale_member_set_is_refused_before_any_backup(
    session: ProjectSession, write_source: WriteSource, project_path: Path
) -> None:
    docs = documents(session, write_source, 3)
    group = create_document_group(session, "Caso")
    set_group_members(session, group, expected_members=(), members=[docs[0]])
    stale = ()  # the caller still thinks the group is empty
    with pytest.raises(ValidationError) as caught:
        set_group_members(session, group, expected_members=stale, members=[docs[1]])
    assert caught.value.code is ErrorCode.REFERENCE_NOT_FOUND and caught.value.detail["reason"] == "members_changed"
    assert members_of(project_path, group) == [docs[0]]
    assert not backup_folder_for(project_path).exists() or not list(
        backup_folder_for(project_path).glob("*destructive*")
    )


def test_editing_a_group_changes_name_and_description_with_a_backup_and_keeps_members(
    session: ProjectSession, write_source: WriteSource, project_path: Path
) -> None:
    docs = documents(session, write_source, 2)
    group = create_document_group(session, "Viejo", description="d1")
    set_group_members(session, group, expected_members=(), members=docs)
    seen = view(session, group)
    change = edit_document_group(session, group, expected=seen, name=NFD, description="d2")
    assert change.changed and change.backup in {BackupOutcome.CREATED, BackupOutcome.REUSED}
    after = view(session, group)
    assert (after.name, after.description, after.member_ids) == (NFD, "d2", seen.member_ids)  # not normalized
    assert after.modified_at >= seen.modified_at
    assert (
        oracle(project_path, "SELECT created_at, created_by, modified_by FROM document_group WHERE id = ?", (group,))[
            0
        ][2]
        == session.author_id
    )


def test_an_edit_that_changes_nothing_writes_nothing(session: ProjectSession) -> None:
    group = create_document_group(session, "Caso", description="x")
    seen = view(session, group)
    change = edit_document_group(session, group, expected=seen, name="Caso", description="x")
    assert (change.changed, change.backup) == (False, None) and view(session, group) == seen


def test_stale_group_views_are_refused_for_edit_and_delete(session: ProjectSession, write_source: WriteSource) -> None:
    docs = documents(session, write_source, 2)
    group = create_document_group(session, "Caso")
    seen = view(session, group)
    edit_document_group(session, group, expected=seen, name="Renombrado", description="")  # another edit meanwhile
    for action in (
        lambda: edit_document_group(session, group, expected=seen, name="Otro", description=""),
        lambda: delete_document_group(session, group, expected=seen),
    ):
        with pytest.raises(ValidationError) as caught:
            action()
        assert caught.value.code is ErrorCode.REFERENCE_NOT_FOUND and caught.value.detail["reason"] == "changed"
    assert view(session, group).name == "Renombrado"
    fresh = view(session, group)
    set_group_members(session, group, expected_members=(), members=docs)  # members changed since the view
    with pytest.raises(ValidationError):
        delete_document_group(session, group, expected=fresh)
    assert len(view(session, group).members) == 2


def test_conflicting_edits_keep_the_first_and_refuse_the_second(session: ProjectSession) -> None:
    a = create_document_group(session, "A")
    create_document_group(session, "B")
    seen = view(session, a)
    with pytest.raises(ValidationError) as duplicate:
        edit_document_group(session, a, expected=seen, name="B", description="")  # B exists
    assert duplicate.value.code is ErrorCode.DUPLICATE_NAME
    with pytest.raises(ValidationError):
        edit_document_group(session, a, expected=seen, name="  ", description="")
    assert view(session, a) == seen


# --- deleting a group -----------------------------------------------------------------------------------------------


def test_deleting_a_group_deletes_only_its_memberships(
    session: ProjectSession, write_source: WriteSource, project_path: Path
) -> None:
    docs = documents(session, write_source, 3)
    code = create_code(session, "Tema")
    quotation = create_quotation(session, docs[0], 0, 5).quotation_id
    apply_code(session, quotation, code)
    keep, doomed = create_document_group(session, "Se queda"), create_document_group(session, "Se va")
    set_group_members(session, keep, expected_members=(), members=docs[:2])
    set_group_members(session, doomed, expected_members=(), members=docs)
    snapshot = {
        table: oracle(project_path, f"SELECT * FROM {table} ORDER BY 1, 2")
        for table in ("document", "source_revision", "quotation", "coding", "code")
    }
    deletion = delete_document_group(session, doomed, expected=view(session, doomed))
    assert deletion.removed_memberships == 3 and deletion.backup in {BackupOutcome.CREATED, BackupOutcome.REUSED}
    assert [g.group_id for g in document_groups(session)] == [keep]
    assert members_of(project_path, keep) == sorted(docs[:2])  # the other group's memberships stayed
    assert oracle(project_path, "SELECT count(*) FROM document_group_member WHERE group_id = ?", (doomed,)) == [(0,)]
    for table, rows in snapshot.items():  # documents, revisions (original bytes), quotations, codings: untouched
        assert oracle(project_path, f"SELECT * FROM {table} ORDER BY 1, 2") == rows, table


def test_deleting_an_empty_group_and_a_missing_group(session: ProjectSession) -> None:
    group = create_document_group(session, "Vacio")
    assert delete_document_group(session, group, expected=view(session, group)).removed_memberships == 0
    with pytest.raises(ValidationError) as gone:
        delete_document_group(session, group, expected=DocumentGroupView(group, "Vacio", "", "", ()))
    assert gone.value.code is ErrorCode.REFERENCE_NOT_FOUND


def test_a_stale_member_count_inside_the_transaction_deletes_nothing(
    session: ProjectSession, write_source: WriteSource, project_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The count is checked again in the transaction: a membership added after the command's own read is caught."""
    docs = documents(session, write_source, 2)
    group = create_document_group(session, "Caso")
    set_group_members(session, group, expected_members=(), members=[docs[0]])
    seen = view(session, group)
    real = session_module.ProjectSession.ensure_pre_destructive_backup

    def backup_then_a_membership_arrives(self: ProjectSession) -> BackupOutcome:
        outcome = real(self)
        store, author = session_store(self)
        with store.transaction() as tx:  # somebody adds a member between the backup and the delete transaction
            repo.replace_group_members(
                tx,
                group,
                expected=[docs[0]],
                desired=docs,
                created_at=Timestamp("2026-11-09T10:00:00.000Z"),
                created_by=author,
            )
        return outcome

    monkeypatch.setattr(
        session_module.ProjectSession, "ensure_pre_destructive_backup", backup_then_a_membership_arrives
    )
    with pytest.raises(ValidationError) as caught:
        delete_document_group(session, group, expected=seen)
    assert caught.value.detail["reason"] == "changed"
    assert members_of(project_path, group) == sorted(docs) and len(view(session, group).members) == 2


# --- backups and atomicity ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("command", ["edit", "remove", "mixed", "delete"])
def test_a_failed_backup_refuses_every_destructive_command_and_changes_nothing(
    session: ProjectSession,
    write_source: WriteSource,
    project_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    command: str,
) -> None:
    docs = documents(session, write_source, 3)
    group = create_document_group(session, "Caso")
    set_group_members(session, group, expected_members=(), members=docs[:2])
    seen = view(session, group)
    state = (
        oracle(project_path, "SELECT * FROM document_group ORDER BY id"),
        oracle(project_path, "SELECT * FROM document_group_member ORDER BY 1, 2"),
    )

    def no_space(*args: object, **kwargs: object) -> None:
        raise StorageError(ErrorCode.INSUFFICIENT_SPACE, detail={"reason": "backup_space"})

    monkeypatch.setattr(session_module, "create_verified_backup", no_space)
    actions: dict[str, Callable[[], object]] = {
        "edit": lambda: edit_document_group(session, group, expected=seen, name="Nuevo", description=""),
        "remove": lambda: set_group_members(session, group, expected_members=docs[:2], members=[docs[0]]),
        "mixed": lambda: set_group_members(session, group, expected_members=docs[:2], members=[docs[0], docs[2]]),
        "delete": lambda: delete_document_group(session, group, expected=seen),
    }
    with pytest.raises(StorageError) as caught:
        actions[command]()
    assert caught.value.code is ErrorCode.INSUFFICIENT_SPACE and caught.value.detail["reason"] == "pre_change_backup"
    assert (
        oracle(project_path, "SELECT * FROM document_group ORDER BY id"),
        oracle(project_path, "SELECT * FROM document_group_member ORDER BY 1, 2"),
    ) == state


def test_adding_and_creating_do_not_need_a_backup(
    session: ProjectSession, write_source: WriteSource, project_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    docs = documents(session, write_source, 2)

    def no_space(*args: object, **kwargs: object) -> None:
        raise StorageError(ErrorCode.INSUFFICIENT_SPACE, detail={"reason": "backup_space"})

    monkeypatch.setattr(session_module, "create_verified_backup", no_space)
    group = create_document_group(session, "Caso")  # still works: it never asks for a backup
    assert set_group_members(session, group, expected_members=(), members=docs).added == 2


def test_the_destructive_backup_is_verified_and_recorded(
    session: ProjectSession, write_source: WriteSource, project_path: Path
) -> None:
    docs = documents(session, write_source, 2)
    group = create_document_group(session, "Caso")
    set_group_members(session, group, expected_members=(), members=docs)
    set_group_members(session, group, expected_members=docs, members=[docs[0]])
    records = [r for r in _records(session) if r.purpose is BackupPurpose.DESTRUCTIVE]
    assert len(records) == 1 and records[0].verification.value in {"storage", "application"}


def _records(session: ProjectSession) -> list[Any]:
    lock = session._lock  # the session's own lock, for the read-only inventory
    return [e.record for e in inspect_backups(Path(str(lock.project_path)), lock=lock).backups if e.record is not None]


@pytest.mark.parametrize("command", ["create", "edit", "members", "delete"])
def test_an_injected_fault_rolls_the_whole_command_back(
    session: ProjectSession,
    write_source: WriteSource,
    project_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    command: str,
) -> None:
    docs = documents(session, write_source, 3)
    group = create_document_group(session, "Caso")
    set_group_members(session, group, expected_members=(), members=docs[:1])
    seen = view(session, group)
    state = (
        oracle(project_path, "SELECT * FROM document_group ORDER BY id"),
        oracle(project_path, "SELECT * FROM document_group_member ORDER BY 1, 2"),
    )
    real = WriteTransaction.execute
    trigger = {
        "create": "INSERT INTO document_group ",
        "edit": "UPDATE document_group ",
        "members": "INSERT INTO document_group_member ",  # fails after the DELETE of the same command
        "delete": "DELETE FROM document_group ",
    }[command]

    def failing(self: WriteTransaction, sql: str, parameters: tuple[Any, ...] = ()) -> int:
        if sql.startswith(trigger):
            raise StorageError(ErrorCode.IO_FAILURE, detail={"reason": "injected"})
        return real(self, sql, parameters)

    monkeypatch.setattr(WriteTransaction, "execute", failing)
    actions: dict[str, Callable[[], object]] = {
        "create": lambda: create_document_group(session, "Otro"),
        "edit": lambda: edit_document_group(session, group, expected=seen, name="Nuevo", description=""),
        "members": lambda: set_group_members(session, group, expected_members=docs[:1], members=[docs[1], docs[2]]),
        "delete": lambda: delete_document_group(session, group, expected=seen),
    }
    with pytest.raises(StorageError):
        actions[command]()
    monkeypatch.undo()
    assert (
        oracle(project_path, "SELECT * FROM document_group ORDER BY id"),
        oracle(project_path, "SELECT * FROM document_group_member ORDER BY 1, 2"),
    ) == state  # no partial membership update, no half-renamed group, no half-deleted group


# --- persistence ----------------------------------------------------------------------------------------------------


def test_the_same_group_state_is_recovered_after_reopening(
    session: ProjectSession, write_source: WriteSource, project_path: Path
) -> None:
    docs = documents(session, write_source, 3)
    a = create_document_group(session, NFC, description="uno")
    b = create_document_group(session, NFD)
    set_group_members(session, a, expected_members=(), members=docs)
    set_group_members(session, b, expected_members=(), members=[docs[1]])
    edit_document_group(session, b, expected=view(session, b), name="B2", description="dos")
    before = document_groups(session)
    session.close()
    reopened = ProjectSession.open(project_path)
    assert isinstance(reopened, SessionOpened)
    try:
        assert document_groups(reopened.session) == before
    finally:
        reopened.session.close()


def test_errors_and_results_hold_no_group_names(session: ProjectSession, write_source: WriteSource) -> None:
    docs = documents(session, write_source, 1)
    group = create_document_group(session, SECRET_GROUP, description="descripcion secreta")
    results: list[object] = []
    seen = view(session, group)
    for action in (
        lambda: create_document_group(session, SECRET_GROUP),
        lambda: edit_document_group(
            session, group, expected=DocumentGroupView(group, "otro", "", "", ()), name="x", description=""
        ),
        lambda: set_group_members(session, group, expected_members=(docs[0],), members=docs),
        lambda: delete_document_group(session, group, expected=DocumentGroupView(group, SECRET_GROUP, "", "", ())),
    ):
        with pytest.raises(AppError) as caught:
            action()
        results.append(caught.value)
    results.append(set_group_members(session, group, expected_members=(), members=docs))
    results.append(edit_document_group(session, group, expected=seen, name="Otro nombre", description=""))
    for result in results:
        rendered = f"{result} {result!r} {getattr(result, 'detail', {})!r}"
        for secret in (SECRET_GROUP, "descripcion secreta"):
            assert secret not in rendered
