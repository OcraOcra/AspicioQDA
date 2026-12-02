"""A7 integrated research workflow (Stage A7.5): a genuine v1 project becomes a v2 project and is then organized with
document groups and typed attributes, on synthetic data under ``tmp_path`` only.

Every expectation is independent of the application's own DTOs: the preserved research records are compared with a plain
read-only ``sqlite3`` snapshot taken from the v1 file (and the source bytes and canonical texts with values written
here by hand), and the groups, memberships, attributes and values with a small model maintained by this test. After
every step the preserved tables must be identical to the snapshot, the model must equal what SQL reads, and the full v2
integrity check must be clean and complete.
"""

import hashlib
import shutil
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any

import pytest

from aspicioqda.app import commands
from aspicioqda.app import session as session_module
from aspicioqda.app.attributes import (
    attribute_definitions,
    create_attribute,
    delete_attribute,
    document_attributes,
    edit_attribute,
    set_document_attributes,
)
from aspicioqda.app.groups import (
    create_document_group,
    delete_document_group,
    document_groups,
    edit_document_group,
    set_group_members,
)
from aspicioqda.app.session import (
    MigrationOffer,
    ProjectSession,
    RefusalKind,
    SessionOpened,
    SessionRefused,
    session_store,
)
from aspicioqda.domain.attribute_values import AttributeType
from aspicioqda.domain.errors import ErrorCode, StorageError, ValidationError
from aspicioqda.domain.ids import AttributeId, DocumentGroupId, DocumentId
from aspicioqda.storage import schema
from aspicioqda.storage.backup import BackupPurpose, backup_folder_for, inspect_backups
from aspicioqda.storage.header import read_header
from aspicioqda.storage.integrity import check_full
from aspicioqda.storage.transaction import WriteTransaction

V1_TABLES = ("author", "project_info", "document", "source_revision", "quotation", "code", "coding")

#: The synthetic corpus: file name, the bytes as written, and the canonical text written here by hand (BOM removed, CRLF
#: as LF, nothing else changed: NFD stays NFD).
CORPUS: dict[str, tuple[bytes, str]] = {
    "crlf": ("L\u00ednea uno\r\nL\u00ednea dos\r\n".encode(), "L\u00ednea uno\nL\u00ednea dos\n"),
    "bom": (b"\xef\xbb\xbf" + "Con BOM \u00e9\n".encode(), "Con BOM \u00e9\n"),
    "nfd": ("cafe\u0301 nin\u0303o ma\u0301s\n".encode(), "cafe\u0301 nin\u0303o ma\u0301s\n"),
    "emoji": (
        "Hola \U0001f469\u200d\U0001f4bb \U0001f1e8\U0001f1f7 fin\n".encode(),
        "Hola \U0001f469\u200d\U0001f4bb \U0001f1e8\U0001f1f7 fin\n",
    ),
}
#: Quotations as code-point ranges chosen by hand on the canonical texts: document, start, end, expected snapshot.
QUOTATIONS = (
    ("crlf", 0, 5, "L\u00ednea"),
    ("nfd", 0, 5, "cafe\u0301"),
    ("nfd", 0, 4, "cafe"),  # ends inside the e + U+0301 cluster: stored exactly
    ("emoji", 5, 8, "\U0001f469\u200d\U0001f4bb"),
)


@contextmanager
def version_one() -> Iterator[None]:
    """Name schema version 1 for the production creation code (the same device the migration tests use)."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(schema, "CURRENT_SCHEMA_VERSION", 1)
        yield


def ro(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)


def query(path: Path, sql: str, parameters: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    conn = ro(path)
    try:
        return list(conn.execute(sql, parameters).fetchall())
    finally:
        conn.close()


def preserved(path: Path) -> dict[str, list[tuple[Any, ...]]]:
    """The research records A7 must never touch, read independently of the application."""
    return {table: query(path, f"SELECT * FROM {table} ORDER BY rowid") for table in V1_TABLES}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_v1(folder: Path) -> Path:
    """A genuine schema-v1 project: four Unicode documents, a two-level codebook, quotations and codings."""
    sources = folder / "fuentes"
    sources.mkdir(parents=True)
    path = folder / "estudio.aspicio"
    with version_one():
        created = ProjectSession.create(path, project_name="Proyecto sintetico", author_name="Autoria sintetica")
        assert isinstance(created, SessionOpened), created
        session = created.session
        try:
            ids: dict[str, DocumentId] = {}
            for name, (raw, _text) in CORPUS.items():
                source = sources / f"{name}.txt"
                source.write_bytes(raw)
                ids[name] = commands.import_text_document(session, source).document_id
            theme = commands.create_code(session, "Tema")
            sub = commands.create_code(session, "Subtema", parent_id=theme)
            made = [
                commands.create_quotation(session, ids[doc], start, end).quotation_id
                for doc, start, end, _snapshot in QUOTATIONS
            ]
            for quotation, code in zip(made, (sub, theme, theme, sub), strict=True):
                commands.apply_code(session, quotation, code)
        finally:
            session.close()
    return path


def opened(result: Any) -> SessionOpened:
    assert isinstance(result, SessionOpened), result
    return result


def records(session: ProjectSession) -> list[Any]:
    lock = session._lock  # the session's own lock, for the read-only inventory
    return [e.record for e in inspect_backups(Path(str(lock.project_path)), lock=lock).backups if e.record is not None]


def backup_files(path: Path) -> list[str]:
    folder = backup_folder_for(path)
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


# --- the model -------------------------------------------------------------------------------------------------------


@dataclass
class Model:
    """What the research workflow should have produced, kept by hand: names, not ids."""

    groups: dict[str, set[str]] = field(default_factory=dict)
    attributes: dict[str, tuple[str, dict[str, str]]] = field(default_factory=dict)

    def expected(self) -> dict[str, Any]:
        return {
            "groups": {name: sorted(members) for name, members in self.groups.items()},
            "attributes": {name: (kind, dict(values)) for name, (kind, values) in self.attributes.items()},
        }


def world(path: Path) -> dict[str, Any]:
    """The groups, memberships, attributes and values as plain SQL reads them."""
    groups: dict[str, list[str]] = {name: [] for (name,) in query(path, "SELECT name FROM document_group")}
    for group, document in query(
        path,
        "SELECT g.name, d.name FROM document_group_member m JOIN document_group g ON g.id = m.group_id"
        " JOIN document d ON d.id = m.document_id ORDER BY 1, 2",
    ):
        groups[group].append(document)
    attributes: dict[str, tuple[str, dict[str, str]]] = {
        name: (kind, {}) for name, kind in query(path, "SELECT name, value_type FROM attribute")
    }
    for attribute, _kind, document, value in query(
        path,
        "SELECT a.name, a.value_type, d.name, v.value FROM document_attribute_value v"
        " JOIN attribute a ON a.id = v.attribute_id AND a.value_type = v.value_type"
        " JOIN document d ON d.id = v.document_id",
    ):
        attributes[attribute][1][document] = value
    return {"groups": {k: sorted(v) for k, v in groups.items()}, "attributes": attributes}


class Flow:
    """A migrated project being organized: every step is checked against the baseline, the model and the integrity."""

    def __init__(self, session: ProjectSession, path: Path, base: dict[str, list[tuple[Any, ...]]]) -> None:
        self.session, self.path, self.base = session, path, base
        self.model = Model()
        self.docs: dict[str, DocumentId] = {
            name: DocumentId(row[0]) for row in query(path, "SELECT id, name FROM document") for name in [row[1]]
        }

    def group(self, name: str) -> DocumentGroupId:
        return next(g.group_id for g in document_groups(self.session) if g.name == name)

    def attribute(self, name: str) -> AttributeId:
        return next(a.attribute_id for a in attribute_definitions(self.session) if a.name == name)

    def check(self) -> None:
        assert preserved(self.path) == self.base  # source bytes, revisions, quotations, snapshots, codings, codes
        assert world(self.path) == self.model.expected()
        store, _author = session_store(self.session)
        report = check_full(store)
        assert report.is_clean and report.complete, report.violations

    def members(self, group: str, *names: str) -> Any:
        """Set the members of a group to exactly ``names`` through the command, from the stored current set."""
        current = next(g for g in document_groups(self.session) if g.name == group)
        result = set_group_members(
            self.session,
            current.group_id,
            expected_members=current.member_ids,
            members=[self.docs[n] for n in names],
        )
        self.model.groups[group] = set(names)
        self.check()
        return result

    def values(self, document: str, **changes: str | None) -> Any:
        """Set attribute values of one document by attribute name (``None`` clears), keywords use ``_`` for spaces."""
        shown = document_attributes(self.session, self.docs[document])
        by_name = {row.name: row.attribute_id for row in shown.rows}
        wanted = {by_name[name.replace("_", " ")]: value for name, value in changes.items()}
        result = set_document_attributes(
            self.session, self.docs[document], expected_values=shown.stored, changes=wanted
        )
        for name, value in changes.items():
            attribute = name.replace("_", " ")
            stored = self.model.attributes[attribute][1]
            if value is None:
                stored.pop(document, None)
            else:
                stored[document] = value
        self.check()
        return result


def classified(flow: Flow, action: Callable[[], Any], *, destructive: bool) -> Any:
    """Run one command and check the backup contract: none and no new backup file, or a verified one before it."""
    before = backup_files(flow.path)
    result = action()
    if destructive:
        assert result.backup is not None
        found = [r for r in records(flow.session) if r.purpose is BackupPurpose.DESTRUCTIVE]
        assert found and all(r.verification.value in {"storage", "application"} for r in found)
    else:
        assert result.backup is None if hasattr(result, "backup") else True
        assert backup_files(flow.path) == before  # no destructive backup file appeared
    return result


# --- the workflow ----------------------------------------------------------------------------------------------------


def test_the_independent_expectations_describe_the_v1_project_before_anything_happens(tmp_path: Path) -> None:
    path = build_v1(tmp_path)
    assert read_header(path).user_version == 1
    for name, (raw, text) in CORPUS.items():
        row = query(
            path,
            "SELECT s.original_bytes, s.text FROM source_revision s JOIN document d ON d.id = s.document_id"
            " WHERE d.name = ?",
            (name,),
        )
        assert row == [(raw, text)], name  # bytes as written, canonical text as computed by hand
    quotes = query(
        path,
        "SELECT d.name, q.start_cp, q.end_cp, q.text_snapshot FROM quotation q JOIN document d ON d.id = q.document_id"
        " ORDER BY d.name, q.start_cp, q.end_cp",
    )
    assert sorted(quotes) == sorted(QUOTATIONS)
    assert query(path, "SELECT count(*) FROM coding") == [(4,)]
    assert query(path, "SELECT name FROM sqlite_schema WHERE name IN ('document_group', 'attribute')") == []


def test_declining_the_migration_changes_nothing_and_an_accepted_one_preserves_the_research_records(
    tmp_path: Path,
) -> None:
    path = build_v1(tmp_path)
    base = preserved(path)
    original_digest = sha(path)
    files_before = backup_files(path)  # the build itself took its pre-import backups
    # declining: the ordinary open and the read-only assessment change nothing and take no backup
    refusal = session_module.ProjectSession.open(path)
    assert isinstance(refusal, SessionRefused) and refusal.refusal.kind is RefusalKind.MIGRATION_REQUIRED
    offer = ProjectSession.assess_migration(path)
    assert isinstance(offer, MigrationOffer) and (offer.from_version, offer.to_version) == (1, 3)
    assert sha(path) == original_digest and backup_files(path) == files_before  # no new backup either
    # accepting, on a fresh copy
    copy_folder = tmp_path / "copia"
    copy_folder.mkdir()
    migrated_path = copy_folder / path.name
    shutil.copy2(path, migrated_path)
    result = opened(ProjectSession.migrate_and_open(migrated_path))
    session = result.session
    try:
        assert result.migration is not None and (result.migration.from_version, result.migration.to_version) == (1, 3)
        assert read_header(migrated_path).user_version == 3
        assert preserved(migrated_path) == base  # nothing the researcher recorded changed
        store, _author = session_store(session)
        report = check_full(store)
        assert report.is_clean and report.complete, report.violations
        # the protective backup of the original v1 file
        migration_backups = [r for r in records(session) if r.purpose is BackupPurpose.MIGRATION]
        assert len(migration_backups) == 1 and result.migration.backup_file_name == migration_backups[0].file_name
        backup_file = backup_folder_for(migrated_path) / migration_backups[0].file_name
        assert hashlib.sha256(backup_file.read_bytes()).hexdigest() == migration_backups[0].sha256
        assert preserved(backup_file) == base and query(backup_file, "PRAGMA user_version") == [(1,)]
        assert query(backup_file, "SELECT name FROM sqlite_schema WHERE name = 'attribute'") == []
    finally:
        session.close()
    assert sha(path) == original_digest  # the declined original is still byte for byte the v1 file


def test_the_whole_research_workflow_after_migration_keeps_every_record_and_follows_the_backup_contract(
    tmp_path: Path,
) -> None:
    path = build_v1(tmp_path)
    base = preserved(path)
    migrated = tmp_path / "migrado" / path.name
    migrated.parent.mkdir()
    shutil.copy2(path, migrated)
    first = opened(ProjectSession.migrate_and_open(migrated))
    first.session.close()  # "reopen the migrated project"
    reopened = opened(ProjectSession.open(migrated))
    flow = Flow(reopened.session, migrated, base)
    try:
        flow.check()
        # 10-11: flat groups; documents in several groups: additions only, so no destructive backup
        for name in ("Municipio A", "Municipio A\u0301", "Piloto"):  # the second differs only by a combining accent
            classified(flow, partial(_created, flow, name), destructive=False)
        classified(flow, lambda: flow.members("Municipio A", "crlf", "bom"), destructive=False)
        classified(flow, lambda: flow.members("Municipio A\u0301", "bom", "nfd"), destructive=False)
        classified(flow, lambda: flow.members("Piloto", "crlf", "bom", "nfd"), destructive=False)
        # 12-13: attributes of all four types; values assigned to empty fields only
        for name, kind in (
            ("Sector", AttributeType.TEXT),
            ("Edad", AttributeType.NUMBER),
            ("Fecha", AttributeType.DATE),
            ("Activo", AttributeType.BOOLEAN),
        ):
            classified(flow, partial(_defined, flow, name, kind), destructive=False)
        classified(
            flow,
            lambda: flow.values("crlf", Sector="  Salud  ", Edad="42", Fecha="2026-11-07", Activo="false"),
            destructive=False,
        )
        classified(flow, lambda: flow.values("bom", Sector="caf\u00e9", Activo="true"), destructive=False)
        classified(flow, lambda: flow.values("nfd", Sector="cafe\u0301"), destructive=False)  # NFD stays NFD
        assert flow.model.attributes["Sector"][1] == {"crlf": "  Salud  ", "bom": "caf\u00e9", "nfd": "cafe\u0301"}
        # overwrite, clear and a mixed batch: a verified backup first
        classified(flow, lambda: flow.values("crlf", Edad="-3.5"), destructive=True)
        classified(flow, lambda: flow.values("crlf", Activo=None), destructive=True)
        classified(flow, lambda: flow.values("bom", Edad="1", Sector=None), destructive=True)
        # 14: rename a group and an attribute
        classified(flow, lambda: _renamed_group(flow, "Municipio A", "Municipio A (piloto)"), destructive=True)
        classified(flow, lambda: _renamed_attribute(flow, "Sector", "Sector econ\u00f3mico"), destructive=True)
        # 15: remove a membership, then a mixed membership change
        classified(flow, lambda: flow.members("Piloto", "bom", "nfd"), destructive=True)
        classified(flow, lambda: flow.members("Piloto", "nfd", "emoji"), destructive=True)
        # 16: delete a group and an attribute after confirming their counts
        group = next(g for g in document_groups(flow.session) if g.name == "Municipio A\u0301")
        assert group.member_count == len(flow.model.groups["Municipio A\u0301"])
        deleted = classified(
            flow,
            lambda: delete_document_group(flow.session, group.group_id, expected=group),
            destructive=True,
        )
        assert deleted.removed_memberships == 2
        del flow.model.groups["Municipio A\u0301"]
        flow.check()
        definition = next(a for a in attribute_definitions(flow.session) if a.name == "Activo")
        assert definition.value_count == len(flow.model.attributes["Activo"][1]) == 1
        deleted_attribute = classified(
            flow,
            lambda: delete_attribute(flow.session, definition.attribute_id, expected=definition),
            destructive=True,
        )
        assert deleted_attribute.removed_values == 1
        del flow.model.attributes["Activo"]
        flow.check()
    finally:
        flow.session.close()
    # 17: reopen and verify what survived
    final = opened(ProjectSession.open(migrated))
    try:
        again = Flow(final.session, migrated, base)
        again.model = flow.model
        again.check()
        assert flow.model.expected()["groups"] == {"Municipio A (piloto)": ["bom", "crlf"], "Piloto": ["emoji", "nfd"]}
        assert flow.model.attributes["Sector econ\u00f3mico"][1] == {"crlf": "  Salud  ", "nfd": "cafe\u0301"}
    finally:
        final.session.close()


def _created(flow: Flow, name: str) -> Any:
    group_id = create_document_group(flow.session, name)
    flow.model.groups[name] = set()
    flow.check()
    assert group_id == flow.group(name)
    return _NoBackup()


def _defined(flow: Flow, name: str, kind: AttributeType) -> Any:
    attribute_id = create_attribute(flow.session, name, kind)
    flow.model.attributes[name] = (kind.value, {})
    flow.check()
    assert attribute_id == flow.attribute(name)
    return _NoBackup()


def _renamed_group(flow: Flow, old: str, new: str) -> Any:
    current = next(g for g in document_groups(flow.session) if g.name == old)
    result = edit_document_group(flow.session, current.group_id, expected=current, name=new, description="d")
    flow.model.groups[new] = flow.model.groups.pop(old)
    flow.check()
    return result


def _renamed_attribute(flow: Flow, old: str, new: str) -> Any:
    current = next(a for a in attribute_definitions(flow.session) if a.name == old)
    result = edit_attribute(flow.session, current.attribute_id, expected=current, name=new, description="d")
    flow.model.attributes[new] = flow.model.attributes.pop(old)
    flow.check()
    return result


class _NoBackup:
    """Creation commands return an id, not a result with a backup: they take none."""

    backup = None


# --- atomicity and failed backups in the migrated, integrated state ------------------------------------------------


@pytest.fixture
def integrated(tmp_path: Path) -> Iterator[Flow]:
    path = build_v1(tmp_path)
    base = preserved(path)
    migrated = tmp_path / "migrado" / path.name
    migrated.parent.mkdir()
    shutil.copy2(path, migrated)
    session = opened(ProjectSession.migrate_and_open(migrated)).session
    flow = Flow(session, migrated, base)
    for name in ("G1", "G2"):
        create_document_group(session, name)
        flow.model.groups[name] = set()
    flow.members("G1", "crlf", "bom")
    flow.members("G2", "nfd")
    for name, kind in (("Texto", AttributeType.TEXT), ("Numero", AttributeType.NUMBER)):
        create_attribute(session, name, kind)
        flow.model.attributes[name] = (kind.value, {})
    flow.values("crlf", Texto="uno", Numero="1.5")
    flow.values("bom", Texto="dos")
    yield flow
    session.close()


COMMANDS = (
    "edit_group",
    "members_remove",
    "members_mixed",
    "delete_group",
    "edit_attribute",
    "overwrite",
    "clear",
    "delete_attribute",
)


def run_command(flow: Flow, name: str) -> Any:
    """One destructive command from the current stored state (so each call builds a fresh, valid expected view)."""
    session = flow.session
    group = next(g for g in document_groups(session) if g.name in {"G1", "G1 bis"})
    attribute = next(a for a in attribute_definitions(session) if a.name in {"Texto", "Texto bis"})
    values = document_attributes(session, flow.docs["crlf"]).stored
    actions: dict[str, Callable[[], Any]] = {
        "edit_group": lambda: edit_document_group(
            session, group.group_id, expected=group, name="G1 bis", description=""
        ),
        "members_remove": lambda: set_group_members(
            session, group.group_id, expected_members=group.member_ids, members=[flow.docs["crlf"]]
        ),
        "members_mixed": lambda: set_group_members(
            session, group.group_id, expected_members=group.member_ids, members=[flow.docs["crlf"], flow.docs["emoji"]]
        ),
        "delete_group": lambda: delete_document_group(session, group.group_id, expected=group),
        "edit_attribute": lambda: edit_attribute(
            session, attribute.attribute_id, expected=attribute, name="Texto bis", description=""
        ),
        "overwrite": lambda: set_document_attributes(
            session, flow.docs["crlf"], expected_values=values, changes={attribute.attribute_id: "cambiado"}
        ),
        "clear": lambda: set_document_attributes(
            session, flow.docs["crlf"], expected_values=values, changes={attribute.attribute_id: None}
        ),
        "delete_attribute": lambda: delete_attribute(session, attribute.attribute_id, expected=attribute),
    }
    return actions[name]()


@pytest.mark.parametrize("command", COMMANDS)
def test_a_failed_backup_leaves_no_partial_change_in_any_destructive_command(
    integrated: Flow, monkeypatch: pytest.MonkeyPatch, command: str
) -> None:
    def no_space(*args: object, **kwargs: object) -> None:
        raise StorageError(ErrorCode.INSUFFICIENT_SPACE, detail={"reason": "backup_space"})

    monkeypatch.setattr(session_module, "create_verified_backup", no_space)
    with pytest.raises(StorageError) as caught:
        run_command(integrated, command)
    assert caught.value.detail["reason"] == "pre_change_backup"
    integrated.check()  # model, preserved records and full integrity: exactly as before


@pytest.mark.parametrize("command", COMMANDS)
def test_a_fault_in_the_write_transaction_leaves_no_partial_change_in_any_destructive_command(
    integrated: Flow, monkeypatch: pytest.MonkeyPatch, command: str
) -> None:
    real = WriteTransaction.execute
    written: list[str] = []
    trigger = {  # the statement that fails, after any earlier write of the same command
        "edit_group": "UPDATE document_group ",
        "members_remove": "DELETE FROM document_group_member ",
        "members_mixed": "INSERT INTO document_group_member ",  # after the DELETE of the same command
        "delete_group": "DELETE FROM document_group ",
        "edit_attribute": "UPDATE attribute ",
        "overwrite": "UPDATE document_attribute_value ",
        "clear": "DELETE FROM document_attribute_value ",
        "delete_attribute": "DELETE FROM attribute ",
    }[command]

    def failing(self: WriteTransaction, sql: str, parameters: tuple[Any, ...] = ()) -> int:
        if sql.startswith(trigger):
            written.append(sql)
            raise StorageError(ErrorCode.IO_FAILURE, detail={"reason": "injected"})
        return real(self, sql, parameters)

    monkeypatch.setattr(WriteTransaction, "execute", failing)
    with pytest.raises(StorageError):
        run_command(integrated, command)
    monkeypatch.undo()
    assert written  # a write was attempted: the fault really hit a transaction
    integrated.check()


@pytest.mark.parametrize("command", COMMANDS)
def test_a_stale_expected_view_refuses_every_destructive_command_before_any_change(
    integrated: Flow, command: str
) -> None:
    session = integrated.session
    group = next(g for g in document_groups(session) if g.name == "G1")
    attribute = next(a for a in attribute_definitions(session) if a.name == "Texto")
    stale_values = document_attributes(session, integrated.docs["crlf"]).stored
    # somebody else changes the same things after the views above were taken
    edit_document_group(session, group.group_id, expected=group, name="G1 otra", description="x")
    edit_attribute(session, attribute.attribute_id, expected=attribute, name="Texto otra", description="x")
    set_group_members(session, group.group_id, expected_members=group.member_ids, members=[integrated.docs["emoji"]])
    set_document_attributes(
        session, integrated.docs["crlf"], expected_values=stale_values, changes={attribute.attribute_id: "otro valor"}
    )
    integrated.model.groups["G1 otra"] = integrated.model.groups.pop("G1")
    integrated.model.groups["G1 otra"] = {"emoji"}
    integrated.model.attributes["Texto otra"] = integrated.model.attributes.pop("Texto")
    integrated.model.attributes["Texto otra"][1]["crlf"] = "otro valor"
    integrated.check()
    stale: dict[str, Callable[[], Any]] = {
        "edit_group": lambda: edit_document_group(session, group.group_id, expected=group, name="X", description=""),
        "members_remove": lambda: set_group_members(
            session, group.group_id, expected_members=group.member_ids, members=[]
        ),
        "members_mixed": lambda: set_group_members(
            session, group.group_id, expected_members=group.member_ids, members=[integrated.docs["nfd"]]
        ),
        "delete_group": lambda: delete_document_group(session, group.group_id, expected=group),
        "edit_attribute": lambda: edit_attribute(
            session, attribute.attribute_id, expected=attribute, name="Y", description=""
        ),
        "overwrite": lambda: set_document_attributes(
            session, integrated.docs["crlf"], expected_values=stale_values, changes={attribute.attribute_id: "z"}
        ),
        "clear": lambda: set_document_attributes(
            session, integrated.docs["crlf"], expected_values=stale_values, changes={attribute.attribute_id: None}
        ),
        "delete_attribute": lambda: delete_attribute(session, attribute.attribute_id, expected=attribute),
    }
    files = backup_files(integrated.path)
    with pytest.raises(ValidationError) as caught:
        stale[command]()
    assert caught.value.code is ErrorCode.REFERENCE_NOT_FOUND
    assert backup_files(integrated.path) == files  # refused before any backup
    integrated.check()


def test_add_only_commands_work_and_take_no_backup_even_when_backups_are_impossible(
    integrated: Flow, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_space(*args: object, **kwargs: object) -> None:
        raise StorageError(ErrorCode.INSUFFICIENT_SPACE, detail={"reason": "backup_space"})

    monkeypatch.setattr(session_module, "create_verified_backup", no_space)
    files = backup_files(integrated.path)
    create_document_group(integrated.session, "G3")
    integrated.model.groups["G3"] = set()
    integrated.members("G3", "emoji")
    create_attribute(integrated.session, "Fecha", AttributeType.DATE)
    integrated.model.attributes["Fecha"] = ("date", {})
    integrated.values("emoji", Fecha="2026-11-07")
    assert backup_files(integrated.path) == files


def test_full_integrity_stays_clean_after_each_destructive_operation_and_after_reopening(integrated: Flow) -> None:
    for name in ("members_remove", "overwrite", "clear", "edit_group", "edit_attribute", "delete_group"):
        run_command(integrated, name)
        store, _author = session_store(integrated.session)
        report = check_full(store)
        assert report.is_clean and report.complete, (name, report.violations)
        assert preserved(integrated.path) == integrated.base
    path, base = integrated.path, integrated.base
    integrated.session.close()
    again = opened(ProjectSession.open(path))
    try:
        store, _author = session_store(again.session)
        report = check_full(store)
        assert report.is_clean and report.complete and preserved(path) == base
    finally:
        again.session.close()
