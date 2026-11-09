"""Typed document attributes (Stage A7.4): commands and queries, on synthetic projects under ``tmp_path``.

An attribute definition belongs to the project and has one immutable type; a document has at most one value per
attribute and a missing value is the absence of a row. Independent SQL (a plain read-only ``sqlite3`` connection) is
the oracle for what is stored.
"""

import inspect
import sqlite3
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from aspicioqda.app import session as session_module
from aspicioqda.app.attributes import (
    AttributeDefinition,
    DocumentAttributes,
    attribute_definitions,
    create_attribute,
    delete_attribute,
    document_attributes,
    edit_attribute,
    set_document_attributes,
)
from aspicioqda.app.commands import apply_code, create_code, create_quotation, import_text_document
from aspicioqda.app.session import BackupOutcome, ProjectSession, SessionOpened, session_store
from aspicioqda.domain.attribute_values import AttributeType
from aspicioqda.domain.attributes import MAX_ATTRIBUTE_NAME_CODE_POINTS
from aspicioqda.domain.errors import AppError, ErrorCode, StorageError, ValidationError
from aspicioqda.domain.ids import AttributeId, DocumentId
from aspicioqda.domain.records import Timestamp
from aspicioqda.storage import repo
from aspicioqda.storage.backup import backup_folder_for
from aspicioqda.storage.integrity import check_full
from aspicioqda.storage.transaction import WriteTransaction

type WriteSource = Callable[[str, bytes], Path]

NFC = "Sector caf\u00e9"
NFD = "Sector cafe\u0301"
TEXT = "Uno dos tres\ncuatro cinco\n"
SECRET_NAME = "Atributo confidencial Hospital San Juan"
SECRET_VALUE = "valor secreto del participante 7"
SECRET_DESCRIPTION = "descripcion secreta del atributo"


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


def definition(session: ProjectSession, attribute_id: AttributeId) -> AttributeDefinition:
    (found,) = [a for a in attribute_definitions(session) if a.attribute_id == attribute_id]
    return found


def view(session: ProjectSession, document_id: DocumentId) -> DocumentAttributes:
    return document_attributes(session, document_id)


def stored_values(path: Path, document_id: str | None = None) -> list[tuple[Any, ...]]:
    sql = "SELECT document_id, attribute_id, value_type, value FROM document_attribute_value"
    if document_id is None:
        return oracle(path, sql + " ORDER BY 1, 2")
    return oracle(path, sql + " WHERE document_id = ? ORDER BY 2", (document_id,))


def assign(session: ProjectSession, document_id: DocumentId, changes: dict[AttributeId, str | None]) -> Any:
    return set_document_attributes(
        session, document_id, expected_values=view(session, document_id).stored, changes=changes
    )


def backup_files(path: Path) -> int:
    folder = backup_folder_for(path)
    return len(list(folder.glob("*"))) if folder.exists() else 0


# --- definitions ----------------------------------------------------------------------------------------------------


def test_creating_an_attribute_takes_no_backup_and_lists_it(session: ProjectSession, project_path: Path) -> None:
    before = backup_files(project_path)
    attribute_id = create_attribute(session, "Sector", AttributeType.TEXT, description="Primer atributo")
    (found,) = attribute_definitions(session)
    assert (found.attribute_id, found.name, found.value_type, found.description, found.value_count) == (
        attribute_id,
        "Sector",
        AttributeType.TEXT,
        "Primer atributo",
        0,
    )
    assert oracle(project_path, "SELECT id, name, value_type, description, created_by, modified_by FROM attribute") == [
        (attribute_id, "Sector", "text", "Primer atributo", session.author_id, session.author_id)
    ]
    assert backup_files(project_path) == before  # creating overwrites nothing: no destructive backup


def test_all_four_types_can_be_defined_and_the_type_name_is_exact(session: ProjectSession) -> None:
    for kind in AttributeType:
        create_attribute(session, f"A {kind.value}", kind)
    create_attribute(session, "Por texto", "number")  # the stored spelling is accepted
    assert [a.value_type for a in attribute_definitions(session)] == [*AttributeType, AttributeType.NUMBER]
    for bad in ("Text", "integer", "", " text", "NUMBER", None, 3):
        with pytest.raises(ValidationError) as caught:
            create_attribute(session, "Otro", bad)  # type: ignore[arg-type]
        assert caught.value.detail["field"] == "value_type"
    assert len(attribute_definitions(session)) == 5


def test_descriptions_are_optional_and_kept_exactly(session: ProjectSession) -> None:
    plain = create_attribute(session, "Sin descripcion", AttributeType.TEXT)
    odd = create_attribute(
        session, "Con descripcion", AttributeType.TEXT, description="  espacios\r\ny\u0301 \U0001f469\u200d\U0001f4bb  "
    )
    by_id = {a.attribute_id: a.description for a in attribute_definitions(session)}
    assert by_id[plain] == "" and by_id[odd] == "  espacios\r\ny\u0301 \U0001f469\u200d\U0001f4bb  "


@pytest.mark.parametrize(
    ("name", "reason"),
    [
        ("", "empty"),
        (" ", "whitespace_only"),
        ("\t\n", "whitespace_only"),
        ("\u00a0\u3000", "whitespace_only"),
        ("x" * (MAX_ATTRIBUTE_NAME_CODE_POINTS + 1), "too_long"),
        ("\U0001f600" * (MAX_ATTRIBUTE_NAME_CODE_POINTS + 1), "too_long"),
        ("a\x00b", "nul_character"),
        ("a\ud800b", "lone_surrogate"),
    ],
)
def test_invalid_names_are_refused_with_content_free_errors(session: ProjectSession, name: str, reason: str) -> None:
    with pytest.raises(ValidationError) as caught:
        create_attribute(session, name, AttributeType.TEXT)
    assert caught.value.detail == {"field": "name", "reason": reason}
    assert name.isspace() or not name or name not in f"{caught.value} {caught.value!r}"
    assert attribute_definitions(session) == ()


def test_the_name_limit_counts_code_points_and_names_are_stored_exactly(session: ProjectSession) -> None:
    longest = create_attribute(session, "\U0001f600" * MAX_ATTRIBUTE_NAME_CODE_POINTS, AttributeType.TEXT)
    padded = create_attribute(session, "  Con espacios  ", AttributeType.TEXT)
    by_id = {a.attribute_id: a.name for a in attribute_definitions(session)}
    assert by_id[longest] == "\U0001f600" * 128 and by_id[padded] == "  Con espacios  "


def test_names_are_unique_by_exact_text_nfc_and_nfd_are_different(session: ProjectSession) -> None:
    create_attribute(session, NFC, AttributeType.TEXT)
    create_attribute(session, NFD, AttributeType.NUMBER)  # a different name
    create_attribute(session, NFC.lower(), AttributeType.DATE)  # and so is another case
    with pytest.raises(ValidationError) as duplicate:
        create_attribute(session, NFC, AttributeType.BOOLEAN)  # the type does not make a name different
    assert duplicate.value.code is ErrorCode.DUPLICATE_NAME
    assert {a.name for a in attribute_definitions(session)} == {NFC, NFD, NFC.lower()}


def test_definitions_are_deterministic_and_equal_an_independent_oracle(
    session: ProjectSession, write_source: WriteSource, project_path: Path
) -> None:
    docs = documents(session, write_source, 3)
    ids = [create_attribute(session, f"Atributo {n}", AttributeType.TEXT) for n in range(4)]
    for position, doc in enumerate(docs):
        assign(session, doc, {ids[0]: f"v{position}", ids[1]: f"w{position}"} if position < 2 else {ids[0]: "x"})
    first = attribute_definitions(session)
    assert attribute_definitions(session) == first  # read-only and repeatable
    assert [a.attribute_id for a in first] == [
        row[0] for row in oracle(project_path, "SELECT id FROM attribute ORDER BY created_at, id")
    ]
    counts = dict(oracle(project_path, "SELECT attribute_id, count(*) FROM document_attribute_value GROUP BY 1"))
    assert {a.attribute_id: a.value_count for a in first} == {i: counts.get(i, 0) for i in ids}
    assert [a.value_count for a in first] == [3, 2, 0, 0]


def test_the_document_view_lists_every_attribute_with_its_value_or_none(
    session: ProjectSession, write_source: WriteSource, project_path: Path
) -> None:
    docs = documents(session, write_source, 2)
    text = create_attribute(session, "Texto", AttributeType.TEXT)
    flag = create_attribute(session, "Marca", AttributeType.BOOLEAN)
    assign(session, docs[0], {text: "hola", flag: "false"})
    first, second = view(session, docs[0]), view(session, docs[1])
    assert [(r.attribute_id, r.value) for r in first.rows] == [(text, "hola"), (flag, "false")]
    assert [(r.attribute_id, r.value) for r in second.rows] == [(text, None), (flag, None)]
    assert first.stored == {text: "hola", flag: "false"} and second.stored == {}
    assert [r.value_type for r in first.rows] == [AttributeType.TEXT, AttributeType.BOOLEAN]
    with pytest.raises(ValidationError) as unknown:
        document_attributes(session, DocumentId("00000000-0000-4000-8000-000000000000"))
    assert unknown.value.code is ErrorCode.REFERENCE_NOT_FOUND and unknown.value.detail["entity"] == "document"


# --- editing and the immutable type ---------------------------------------------------------------------------------


def test_editing_changes_name_and_description_with_a_backup_and_never_the_type(
    session: ProjectSession, write_source: WriteSource, project_path: Path
) -> None:
    (doc,) = documents(session, write_source, 1)
    attribute_id = create_attribute(session, "Antes", AttributeType.NUMBER, description="d0")
    assign(session, doc, {attribute_id: "12.5"})
    seen = definition(session, attribute_id)
    result = edit_attribute(session, attribute_id, expected=seen, name="Despues", description="d1")
    assert result.changed and result.backup is not None
    after = definition(session, attribute_id)
    assert (after.name, after.description, after.value_type, after.value_count) == (
        "Despues",
        "d1",
        AttributeType.NUMBER,
        1,
    )
    assert after.modified_at >= seen.modified_at
    assert stored_values(project_path) == [(doc, attribute_id, "number", "12.5")]  # values untouched
    assert "value_type" not in inspect.signature(edit_attribute).parameters  # no way to ask for another type


def test_the_type_is_immutable_even_without_values_at_the_repository_level(
    session: ProjectSession, project_path: Path
) -> None:
    attribute_id = create_attribute(session, "Libre", AttributeType.TEXT)  # no values: the database would allow it
    store, author = session_store(session)
    with store.read() as read:
        stored = repo.get_attribute(read, attribute_id)
    assert stored is not None
    changed = replace(stored, value_type="number")
    with store.read() as read, pytest.raises(ValidationError) as caught:
        repo.check_attribute_change(read, changed)
    assert caught.value.detail == {"field": "value_type", "reason": "immutable"}
    with pytest.raises(ValidationError), store.transaction() as tx:
        repo.update_attribute(tx, changed, expected_modified_at=stored.modified_at)
    assert oracle(project_path, "SELECT value_type FROM attribute") == [("text",)]
    _ = author


def test_an_edit_that_changes_nothing_writes_nothing_and_takes_no_backup(
    session: ProjectSession, project_path: Path
) -> None:
    attribute_id = create_attribute(session, "Igual", AttributeType.TEXT, description="x")
    seen = definition(session, attribute_id)
    before = (oracle(project_path, "SELECT * FROM attribute"), backup_files(project_path))
    result = edit_attribute(session, attribute_id, expected=seen, name="Igual", description="x")
    assert (result.changed, result.backup) == (False, None)
    assert (oracle(project_path, "SELECT * FROM attribute"), backup_files(project_path)) == before


def test_renaming_to_an_existing_name_or_an_invalid_name_is_refused_unchanged(session: ProjectSession) -> None:
    a = create_attribute(session, "Uno", AttributeType.TEXT)
    create_attribute(session, "Dos", AttributeType.TEXT)
    seen = definition(session, a)
    with pytest.raises(ValidationError) as duplicate:
        edit_attribute(session, a, expected=seen, name="Dos", description="")
    assert duplicate.value.code is ErrorCode.DUPLICATE_NAME
    with pytest.raises(ValidationError) as blank:
        edit_attribute(session, a, expected=seen, name="   ", description="")
    assert blank.value.detail["reason"] == "whitespace_only"
    assert definition(session, a) == seen


def test_stale_definition_views_are_refused_for_edit_and_delete(
    session: ProjectSession, write_source: WriteSource
) -> None:
    (doc,) = documents(session, write_source, 1)
    a = create_attribute(session, "Uno", AttributeType.TEXT)
    stale = definition(session, a)
    assign(session, doc, {a: "valor"})  # the value count changed since the view
    with pytest.raises(ValidationError) as for_delete:
        delete_attribute(session, a, expected=stale)
    assert for_delete.value.detail["reason"] == "changed"
    edit_attribute(session, a, expected=definition(session, a), name="Uno bis", description="")  # another edit
    with pytest.raises(ValidationError) as for_edit:
        edit_attribute(session, a, expected=stale, name="Otro", description="")
    assert for_edit.value.detail["reason"] == "changed"
    gone = definition(session, a)
    delete_attribute(session, a, expected=gone)
    for action in (
        lambda: edit_attribute(session, a, expected=gone, name="Otro", description=""),
        lambda: delete_attribute(session, a, expected=gone),
    ):
        with pytest.raises(ValidationError) as missing:
            action()
        assert missing.value.code is ErrorCode.REFERENCE_NOT_FOUND
    assert attribute_definitions(session) == ()


def test_conflicting_edits_keep_the_first_and_refuse_the_second(session: ProjectSession) -> None:
    a = create_attribute(session, "Uno", AttributeType.TEXT)
    seen = definition(session, a)
    edit_attribute(session, a, expected=seen, name="Primera", description="")
    with pytest.raises(ValidationError):
        edit_attribute(session, a, expected=seen, name="Segunda", description="")
    assert definition(session, a).name == "Primera"


# --- canonical values -----------------------------------------------------------------------------------------------


def make_all(session: ProjectSession) -> dict[str, AttributeId]:
    return {kind.value: create_attribute(session, f"A {kind.value}", kind) for kind in AttributeType}


@pytest.mark.parametrize(
    ("kind", "value"),
    [
        ("text", "x"),
        ("text", "   "),  # whitespace-only text is allowed
        ("text", "caf\u00e9"),
        ("text", "cafe\u0301"),  # NFD is kept as NFD
        ("text", "l\u00ednea\r\nsiguiente\n"),
        ("text", "\U0001f469\u200d\U0001f4bb \ufeff \ufdd0"),
        ("text", "y" * 1000),
        ("number", "0"),
        ("number", "-12.5"),
        ("number", "7"),
        ("number", "0.001"),
        ("number", "9" * 28),
        ("number", "-" + "9" * 14 + "." + "9" * 14),
        ("date", "0001-01-01"),
        ("date", "9999-12-31"),
        ("date", "2024-02-29"),
        ("boolean", "true"),
        ("boolean", "false"),
    ],
)
def test_canonical_values_of_every_type_are_stored_exactly(
    session: ProjectSession, write_source: WriteSource, project_path: Path, kind: str, value: str
) -> None:
    (doc,) = documents(session, write_source, 1)
    ids = make_all(session)
    result = assign(session, doc, {ids[kind]: value})
    assert (result.added, result.replaced, result.cleared, result.backup) == (1, 0, 0, None)
    assert [row[3] for row in stored_values(project_path)] == [value]  # byte for byte, nothing normalized
    assert view(session, doc).stored == {ids[kind]: value}


@pytest.mark.parametrize(
    ("kind", "value", "reason"),
    [
        ("text", "", "empty"),
        ("text", "y" * 1001, "too_long"),
        ("text", "a\x00b", "nul_character"),
        ("text", "a\ud800b", "lone_surrogate"),
        ("number", "1.50", "not_canonical_number"),
        ("number", "1e3", "not_canonical_number"),
        ("number", "+1", "not_canonical_number"),
        ("number", "007", "not_canonical_number"),
        ("number", "1,5", "not_canonical_number"),
        ("number", " 1", "not_canonical_number"),
        ("number", "\u0663", "not_canonical_number"),  # Arabic-Indic digit
        ("number", "-0", "negative_zero"),
        ("number", "9" * 29, "too_many_digits"),
        ("number", "", "not_canonical_number"),
        ("date", "2026-02-30", "not_a_calendar_date"),
        ("date", "0000-01-01", "year_out_of_range"),
        ("date", "20261107", "not_iso_date"),
        ("date", "2026-1-1", "not_iso_date"),
        ("date", "2026-11-07 ", "not_iso_date"),
        ("date", "", "not_iso_date"),
        ("boolean", "True", "not_boolean"),
        ("boolean", "TRUE", "not_boolean"),
        ("boolean", "1", "not_boolean"),
        ("boolean", "", "not_boolean"),
        ("boolean", "si", "not_boolean"),
    ],
)
def test_non_canonical_values_are_refused_never_repaired_and_the_whole_batch_changes_nothing(
    session: ProjectSession, write_source: WriteSource, project_path: Path, kind: str, value: str, reason: str
) -> None:
    (doc,) = documents(session, write_source, 1)
    ids = make_all(session)
    good = ids["text"] if kind != "text" else ids["boolean"]
    good_value = "valido" if kind != "text" else "true"
    with pytest.raises(ValidationError) as caught:
        assign(session, doc, {good: good_value, ids[kind]: value})  # one bad value spoils the whole batch
    assert caught.value.detail == {"field": "value", "reason": reason}
    assert caught.value.entity_ids == (ids[kind],)
    assert len(value) < 8 or value not in f"{caught.value} {caught.value!r}"  # short values could match an id
    assert stored_values(project_path) == []  # not even the valid value was written


def test_missing_false_and_true_are_three_distinct_states(
    session: ProjectSession, write_source: WriteSource, project_path: Path
) -> None:
    (doc,) = documents(session, write_source, 1)
    flag = create_attribute(session, "Activo", AttributeType.BOOLEAN)
    assert view(session, doc).rows[0].value is None and stored_values(project_path) == []  # missing: no row
    assign(session, doc, {flag: "false"})
    assert view(session, doc).rows[0].value == "false" and [r[3] for r in stored_values(project_path)] == ["false"]
    assign(session, doc, {flag: "true"})
    assert view(session, doc).rows[0].value == "true"
    assign(session, doc, {flag: None})  # clearing deletes the row: it does not store false
    assert view(session, doc).rows[0].value is None and stored_values(project_path) == []


def test_several_attributes_on_one_document_in_one_transaction_and_one_attribute_across_documents(
    session: ProjectSession, write_source: WriteSource, project_path: Path
) -> None:
    docs = documents(session, write_source, 3)
    ids = make_all(session)
    result = assign(
        session, docs[0], {ids["text"]: "uno", ids["number"]: "3.5", ids["date"]: "2026-11-07", ids["boolean"]: "true"}
    )
    assert (result.added, result.replaced, result.cleared, result.backup) == (4, 0, 0, None)
    assert len(stored_values(project_path, docs[0])) == 4
    for position, doc in enumerate(docs[1:], start=1):
        assign(session, doc, {ids["text"]: f"texto {position}"})
    assert [
        r[3]
        for r in oracle(
            project_path,
            "SELECT document_id, attribute_id, value_type, value FROM document_attribute_value"
            " WHERE attribute_id = ? ORDER BY 4",
            (ids["text"],),
        )
    ] == ["texto 1", "texto 2", "uno"]
    assert definition(session, ids["text"]).value_count == 3
    assert [a.value_count for a in attribute_definitions(session)] == [3, 1, 1, 1]


def test_audit_metadata_of_added_replaced_and_cleared_values(
    session: ProjectSession, write_source: WriteSource, project_path: Path
) -> None:
    (doc,) = documents(session, write_source, 1)
    text = create_attribute(session, "Texto", AttributeType.TEXT)
    assign(session, doc, {text: "uno"})
    created = oracle(
        project_path, "SELECT created_at, created_by, modified_at, modified_by FROM document_attribute_value"
    )[0]
    assert created[0] == created[2] and created[1] == created[3] == session.author_id
    assign(session, doc, {text: "dos"})
    replaced = oracle(
        project_path, "SELECT created_at, created_by, modified_at, modified_by, value FROM document_attribute_value"
    )[0]
    assert replaced[:2] == created[:2] and replaced[2] >= created[2] and replaced[4] == "dos"


def test_unchanged_values_write_nothing_and_take_no_backup(
    session: ProjectSession, write_source: WriteSource, project_path: Path
) -> None:
    (doc,) = documents(session, write_source, 1)
    text, flag = (
        create_attribute(session, "Texto", AttributeType.TEXT),
        create_attribute(session, "Marca", AttributeType.BOOLEAN),
    )
    assign(session, doc, {text: "uno"})
    before = (oracle(project_path, "SELECT * FROM document_attribute_value"), backup_files(project_path))
    result = assign(session, doc, {text: "uno", flag: None})  # same value; clearing what is already empty
    assert (result.changed, result.backup) == (False, None)
    assert (oracle(project_path, "SELECT * FROM document_attribute_value"), backup_files(project_path)) == before


# --- references and stale views of values ---------------------------------------------------------------------------


def test_unknown_references_and_malformed_ids_are_refused_without_any_change(
    session: ProjectSession, write_source: WriteSource, project_path: Path
) -> None:
    (doc,) = documents(session, write_source, 1)
    a = create_attribute(session, "Uno", AttributeType.TEXT)
    ghost = AttributeId("00000000-0000-4000-8000-000000000001")
    with pytest.raises(ValidationError) as no_attribute:
        assign(session, doc, {a: "x", ghost: "y"})
    assert no_attribute.value.detail["entity"] == "attribute" and no_attribute.value.entity_ids == (ghost,)
    with pytest.raises(ValidationError) as no_document:
        set_document_attributes(
            session, DocumentId("00000000-0000-4000-8000-000000000002"), expected_values={}, changes={a: "x"}
        )
    assert no_document.value.detail["entity"] == "document"
    for bad in ("not-an-id", "", "00000000-0000-4000-8000-00000000000G", a.upper()):
        with pytest.raises(ValidationError) as malformed:
            set_document_attributes(session, doc, expected_values={}, changes={AttributeId(bad): "x"})
        assert malformed.value.detail["reason"] == "id_format"
        with pytest.raises(ValidationError):
            set_document_attributes(session, DocumentId(bad), expected_values={}, changes={a: "x"})
    assert stored_values(project_path) == []


def test_a_stale_view_of_the_values_is_refused_before_any_backup_and_overwrites_nothing(
    session: ProjectSession, write_source: WriteSource, project_path: Path
) -> None:
    (doc,) = documents(session, write_source, 1)
    a = create_attribute(session, "Uno", AttributeType.TEXT)
    b = create_attribute(session, "Dos", AttributeType.TEXT)
    stale = view(session, doc).stored  # empty
    assign(session, doc, {a: "de otra persona"})  # somebody else's change
    files = backup_files(project_path)
    with pytest.raises(ValidationError) as caught:
        set_document_attributes(session, doc, expected_values=stale, changes={a: "mio", b: "otro"})
    assert caught.value.detail == {"entity": "document_attribute_value", "reason": "values_changed"}
    assert [r[3] for r in stored_values(project_path)] == ["de otra persona"]  # nothing overwritten, nothing added
    assert backup_files(project_path) == files
    # a view with a value that is no longer there is stale too
    with pytest.raises(ValidationError):
        set_document_attributes(session, doc, expected_values={a: "de otra persona", b: "x"}, changes={a: None})
    with pytest.raises(ValidationError):
        set_document_attributes(session, doc, expected_values={a: "otro valor"}, changes={a: None})


def test_a_value_set_after_the_commands_own_read_is_caught_inside_the_transaction(
    session: ProjectSession, write_source: WriteSource, project_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (doc,) = documents(session, write_source, 1)
    a = create_attribute(session, "Uno", AttributeType.TEXT)
    assign(session, doc, {a: "original"})
    seen = view(session, doc).stored
    real = session_module.ProjectSession.ensure_pre_destructive_backup

    def backup_then_somebody_else_writes(self: ProjectSession) -> BackupOutcome:
        outcome = real(self)
        store, author = session_store(self)
        with store.transaction() as tx:  # between the backup and the write transaction
            repo.replace_document_attribute_values(
                tx,
                doc,
                expected=seen,
                changes={a: "de otra persona"},
                now=Timestamp("2026-11-09T10:00:00.000Z"),
                author=author,
            )
        return outcome

    monkeypatch.setattr(
        session_module.ProjectSession, "ensure_pre_destructive_backup", backup_then_somebody_else_writes
    )
    with pytest.raises(ValidationError) as caught:
        set_document_attributes(session, doc, expected_values=seen, changes={a: "mio"})
    assert caught.value.detail["reason"] == "values_changed"
    assert [r[3] for r in stored_values(project_path)] == ["de otra persona"]


def test_a_stale_definition_deleted_after_the_view_refuses_the_batch(
    session: ProjectSession, write_source: WriteSource, project_path: Path
) -> None:
    (doc,) = documents(session, write_source, 1)
    a = create_attribute(session, "Uno", AttributeType.TEXT)
    b = create_attribute(session, "Dos", AttributeType.TEXT)
    seen = view(session, doc).stored
    delete_attribute(session, b, expected=definition(session, b))
    with pytest.raises(ValidationError) as caught:
        set_document_attributes(session, doc, expected_values=seen, changes={a: "x", b: "y"})
    assert caught.value.detail["entity"] == "attribute" and caught.value.entity_ids == (b,)
    assert stored_values(project_path) == []


# --- backups --------------------------------------------------------------------------------------------------------


def test_backup_classification_of_value_changes(
    session: ProjectSession, write_source: WriteSource, project_path: Path
) -> None:
    (doc,) = documents(session, write_source, 1)
    a, b, c = (create_attribute(session, n, AttributeType.TEXT) for n in "ABC")
    added = assign(session, doc, {a: "1", b: "2"})  # previously empty fields only
    assert added.backup is None
    again = assign(session, doc, {c: "3"})  # still adding to an empty field
    assert again.backup is None
    replaced = assign(session, doc, {a: "uno"})  # overwriting an existing value
    assert replaced.backup is not None and (replaced.added, replaced.replaced, replaced.cleared) == (0, 1, 0)
    cleared = assign(session, doc, {b: None})  # clearing an existing value
    assert cleared.backup is not None and (cleared.added, cleared.replaced, cleared.cleared) == (0, 0, 1)
    ids = make_extra(session)
    mixed = assign(session, doc, {ids: "nuevo", a: None})  # an addition together with a clear
    assert mixed.backup is not None and (mixed.added, mixed.cleared) == (1, 1)
    mixed2 = assign(session, doc, {a: "otra vez", c: "tres"})  # addition + replacement
    assert mixed2.backup is not None and (mixed2.added, mixed2.replaced) == (1, 1)


def make_extra(session: ProjectSession) -> AttributeId:
    return create_attribute(session, "Extra", AttributeType.TEXT)


def test_renaming_and_deleting_take_the_verified_backup(session: ProjectSession, write_source: WriteSource) -> None:
    (doc,) = documents(session, write_source, 1)
    a = create_attribute(session, "Uno", AttributeType.TEXT)
    assign(session, doc, {a: "x"})
    renamed = edit_attribute(session, a, expected=definition(session, a), name="Uno bis", description="")
    assert renamed.backup is not None
    deleted = delete_attribute(session, a, expected=definition(session, a))
    assert deleted.backup is not None and deleted.removed_values == 1


@pytest.mark.parametrize("command", ["edit", "replace", "clear", "mixed", "delete"])
def test_a_failed_backup_refuses_every_destructive_command_and_changes_nothing(
    session: ProjectSession,
    write_source: WriteSource,
    project_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    command: str,
) -> None:
    docs = documents(session, write_source, 2)
    a, b = create_attribute(session, "Uno", AttributeType.TEXT), create_attribute(session, "Dos", AttributeType.TEXT)
    assign(session, docs[0], {a: "x", b: "y"})
    seen = definition(session, a)
    values = view(session, docs[0]).stored
    state = (oracle(project_path, "SELECT * FROM attribute ORDER BY id"), stored_values(project_path))

    def no_space(*args: object, **kwargs: object) -> None:
        raise StorageError(ErrorCode.INSUFFICIENT_SPACE, detail={"reason": "backup_space"})

    monkeypatch.setattr(session_module, "create_verified_backup", no_space)
    actions: dict[str, Callable[[], object]] = {
        "edit": lambda: edit_attribute(session, a, expected=seen, name="Nuevo", description=""),
        "replace": lambda: set_document_attributes(session, docs[0], expected_values=values, changes={a: "z"}),
        "clear": lambda: set_document_attributes(session, docs[0], expected_values=values, changes={a: None}),
        "mixed": lambda: set_document_attributes(session, docs[0], expected_values=values, changes={a: "z", b: None}),
        "delete": lambda: delete_attribute(session, a, expected=seen),
    }
    with pytest.raises(StorageError) as caught:
        actions[command]()
    assert caught.value.code is ErrorCode.INSUFFICIENT_SPACE and caught.value.detail["reason"] == "pre_change_backup"
    assert (oracle(project_path, "SELECT * FROM attribute ORDER BY id"), stored_values(project_path)) == state


def test_creating_and_adding_do_not_need_a_backup(
    session: ProjectSession, write_source: WriteSource, project_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (doc,) = documents(session, write_source, 1)

    def no_space(*args: object, **kwargs: object) -> None:
        raise StorageError(ErrorCode.INSUFFICIENT_SPACE, detail={"reason": "backup_space"})

    monkeypatch.setattr(session_module, "create_verified_backup", no_space)
    a = create_attribute(session, "Uno", AttributeType.TEXT)  # still works: nothing existing is overwritten
    assign(session, doc, {a: "x"})
    assert [r[3] for r in stored_values(project_path)] == ["x"]


# --- deletion removes only the confirmed values ----------------------------------------------------------------------


def snapshot(path: Path) -> dict[str, list[tuple[Any, ...]]]:
    tables = ("document", "source_revision", "quotation", "code", "coding", "document_group", "document_group_member")
    return {t: oracle(path, f"SELECT * FROM {t} ORDER BY 1, 2") for t in tables}


def test_deleting_an_attribute_deletes_only_its_values_and_preserves_everything_else(
    session: ProjectSession, write_source: WriteSource, project_path: Path
) -> None:
    docs = documents(session, write_source, 3)
    quotation = create_quotation(session, docs[0], 0, 5).quotation_id
    code = create_code(session, "Codigo")
    apply_code(session, quotation, code)
    keep, drop = (
        create_attribute(session, "Se queda", AttributeType.TEXT),
        create_attribute(session, "Se va", AttributeType.NUMBER),
    )
    for position, doc in enumerate(docs):
        assign(session, doc, {keep: f"k{position}", drop: str(position)})
    before = snapshot(project_path)
    kept = [row for row in stored_values(project_path) if row[1] == keep]
    seen = definition(session, drop)
    assert seen.value_count == 3
    result = delete_attribute(session, drop, expected=seen)
    assert result.removed_values == 3 and result.backup is not None
    assert snapshot(project_path) == before  # documents, revisions, quotations, codings, codes, groups: untouched
    assert stored_values(project_path) == kept and oracle(project_path, "SELECT count(*) FROM attribute") == [(1,)]
    assert [a.attribute_id for a in attribute_definitions(session)] == [keep]


def test_deleting_an_attribute_without_values_and_a_missing_one(session: ProjectSession) -> None:
    a = create_attribute(session, "Vacio", AttributeType.DATE)
    result = delete_attribute(session, a, expected=definition(session, a))
    assert result.removed_values == 0
    with pytest.raises(ValidationError) as caught:
        delete_attribute(
            session,
            a,
            expected=AttributeDefinition(a, "Vacio", AttributeType.DATE, "", "2026-11-04T09:15:00.250Z", 0),
        )
    assert caught.value.code is ErrorCode.REFERENCE_NOT_FOUND


def test_a_value_added_after_the_confirmation_is_caught_inside_the_delete_transaction(
    session: ProjectSession, write_source: WriteSource, project_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    docs = documents(session, write_source, 2)
    a = create_attribute(session, "Uno", AttributeType.TEXT)
    assign(session, docs[0], {a: "x"})
    seen = definition(session, a)
    real = session_module.ProjectSession.ensure_pre_destructive_backup

    def backup_then_a_value_arrives(self: ProjectSession) -> BackupOutcome:
        outcome = real(self)
        store, author = session_store(self)
        with store.transaction() as tx:
            repo.replace_document_attribute_values(
                tx,
                docs[1],
                expected={},
                changes={a: "llega tarde"},
                now=Timestamp("2026-11-09T10:00:00.000Z"),
                author=author,
            )
        return outcome

    monkeypatch.setattr(session_module.ProjectSession, "ensure_pre_destructive_backup", backup_then_a_value_arrives)
    with pytest.raises(ValidationError) as caught:
        delete_attribute(session, a, expected=seen)
    assert caught.value.detail["reason"] == "changed"
    assert len(stored_values(project_path)) == 2 and definition(session, a).value_count == 2


# --- atomicity, persistence, integrity ------------------------------------------------------------------------------


@pytest.mark.parametrize("command", ["create", "edit", "set", "delete"])
def test_an_injected_fault_rolls_the_whole_command_back(
    session: ProjectSession,
    write_source: WriteSource,
    project_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    command: str,
) -> None:
    (doc,) = documents(session, write_source, 1)
    a, b, c = (create_attribute(session, n, AttributeType.TEXT) for n in "ABC")
    assign(session, doc, {a: "x", b: "y"})
    seen = definition(session, a)
    values = view(session, doc).stored
    state = (oracle(project_path, "SELECT * FROM attribute ORDER BY id"), stored_values(project_path))
    real = WriteTransaction.execute
    trigger = {
        "create": "INSERT INTO attribute ",
        "edit": "UPDATE attribute ",
        "set": "INSERT INTO document_attribute_value ",  # fails after the DELETE and UPDATE of the same batch
        "delete": "DELETE FROM attribute ",
    }[command]

    def failing(self: WriteTransaction, sql: str, parameters: tuple[Any, ...] = ()) -> int:
        if sql.startswith(trigger):
            raise StorageError(ErrorCode.IO_FAILURE, detail={"reason": "injected"})
        return real(self, sql, parameters)

    monkeypatch.setattr(WriteTransaction, "execute", failing)
    actions: dict[str, Callable[[], object]] = {
        "create": lambda: create_attribute(session, "Otro", AttributeType.TEXT),
        "edit": lambda: edit_attribute(session, a, expected=seen, name="Nuevo", description=""),
        "set": lambda: set_document_attributes(
            session, doc, expected_values=values, changes={a: None, b: "cambiado", c: "nuevo"}
        ),
        "delete": lambda: delete_attribute(session, a, expected=seen),
    }
    with pytest.raises(StorageError):
        actions[command]()
    monkeypatch.undo()
    assert (oracle(project_path, "SELECT * FROM attribute ORDER BY id"), stored_values(project_path)) == state


def test_the_same_attribute_state_is_recovered_after_reopening_and_is_fully_valid(
    session: ProjectSession, write_source: WriteSource, project_path: Path
) -> None:
    docs = documents(session, write_source, 3)
    ids = make_all(session)
    assign(
        session, docs[0], {ids["text"]: NFD, ids["number"]: "-3.25", ids["date"]: "2026-11-07", ids["boolean"]: "false"}
    )
    assign(session, docs[1], {ids["text"]: "   "})
    edit_attribute(session, ids["date"], expected=definition(session, ids["date"]), name="Fecha", description="d")
    delete_attribute(session, ids["number"], expected=definition(session, ids["number"]))
    store, _author = session_store(session)
    report = check_full(store)
    assert report.is_clean and report.complete, report.violations  # full v2 integrity after the operations
    before = (attribute_definitions(session), [view(session, d) for d in docs])
    session.close()
    reopened = ProjectSession.open(project_path)
    assert isinstance(reopened, SessionOpened)
    try:
        assert (attribute_definitions(reopened.session), [view(reopened.session, d) for d in docs]) == before
        store, _author = session_store(reopened.session)
        again = check_full(store)
        assert again.is_clean and again.complete, again.violations
    finally:
        reopened.session.close()


def test_errors_and_results_hold_no_attribute_names_descriptions_or_values(
    session: ProjectSession, write_source: WriteSource
) -> None:
    (doc,) = documents(session, write_source, 1)
    a = create_attribute(session, SECRET_NAME, AttributeType.TEXT, description=SECRET_DESCRIPTION)
    flag = create_attribute(session, "Numero secreto", AttributeType.NUMBER)
    seen = definition(session, a)
    collected: list[object] = []
    for action in (
        lambda: create_attribute(session, SECRET_NAME, AttributeType.TEXT),
        lambda: edit_attribute(
            session, a, expected=AttributeDefinition(a, "otro", AttributeType.TEXT, "", "", 0), name="x", description=""
        ),
        lambda: delete_attribute(
            session, a, expected=AttributeDefinition(a, SECRET_NAME, AttributeType.TEXT, "", "", 5)
        ),
        lambda: assign(session, doc, {flag: SECRET_VALUE}),  # not a number
        lambda: set_document_attributes(
            session, doc, expected_values={a: SECRET_VALUE}, changes={a: SECRET_VALUE + "2"}
        ),
        lambda: assign(session, doc, {a: SECRET_VALUE * 100}),  # too long
    ):
        with pytest.raises(AppError) as caught:
            action()
        collected.append(caught.value)
    collected.append(assign(session, doc, {a: SECRET_VALUE}))
    collected.append(assign(session, doc, {a: SECRET_VALUE + " v2"}))
    collected.append(
        edit_attribute(session, a, expected=definition(session, a), name=SECRET_NAME + " 2", description="x")
    )
    collected.append(delete_attribute(session, a, expected=definition(session, a)))
    for result in collected:
        rendered = f"{result} {result!r} {getattr(result, 'detail', {})!r}"
        for secret in (SECRET_NAME, SECRET_DESCRIPTION, SECRET_VALUE):
            assert secret not in rendered
    assert seen.name == SECRET_NAME  # the view itself (never logged) holds the name; results and errors do not
