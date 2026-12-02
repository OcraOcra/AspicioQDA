"""Schema v3 (Stage A8.1): analytic memos and memo_link.

Covers:
- pinned ``SCHEMA_V3_STEP`` SHA-256 and additive-only parity over v1/v2;
- ``STRICT`` tables, U+0000 bypass prevention on every TEXT column, CHECK exclusivity on ``memo_link``,
  partial unique indexes, non-unique memo titles, and FK delete actions (``CASCADE`` on ``memo_id``,
  ``RESTRICT`` on ``document_id`` / ``quotation_id`` / ``code_id`` / ``author``);
- ``2 -> 3`` and ``1 -> 2 -> 3`` forward migrations, exact schema/pragma parity between fresh v3 and
  migrated projects, byte-for-byte preservation of all v1 and v2 rows, pre-migration verified backups,
  ordinary open refusals, future-version refusals, corrupt v2 source refusal, and step rollback parity;
- versioned ``check_full_v3`` integrity checks (broken FKs including 0-target and multi-target tampered
  rows, non-UTF-8 / NUL text, CHECK tampering, index inconsistency, and zero content leakage).

Damage is injected through plain ``sqlite3`` connections (never through production code).
"""

import hashlib
import re
import sqlite3
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, Final

import pytest
from tests.storage.test_schema_v2 import (
    ATTR_NUMBER,
    CRLF_BOM_BYTES,
    DOC1,
    DOC2,
    MISSING,
    NFC,
    NFD,
    QUO1,
    REV1,
    UNICODE_TEXT,
    V1_TABLES,
    V2_TABLES,
    A,
    T,
    file_digest,
    fill_documents,
    fill_groups_and_values,
    folder_state,
    identity,
    insert,
    plain,
    schema_rows,
    table_rows,
    triples,
)

from aspicioqda.app.session import ProjectSession, RefusalKind, SessionRefused
from aspicioqda.domain.errors import AppError, ErrorCode, IntegrityError, StorageError, UnsupportedContent
from aspicioqda.storage import migrations, schema
from aspicioqda.storage.backup import ApplicationCheck, BackupPurpose, inspect_backups
from aspicioqda.storage.connection import PROJECT_POLICY, configure_connection, open_existing, open_reference_store
from aspicioqda.storage.header import read_header
from aspicioqda.storage.integrity import (
    Check,
    EntityKind,
    IntegrityReport,
    Severity,
    ViolationCode,
    check_fast,
    check_full,
    check_full_v1,
    check_full_v2,
    check_full_v3,
)
from aspicioqda.storage.locking import ProjectLock
from aspicioqda.storage.migrations import MigrationResult, migrate_project
from aspicioqda.storage.project_file import open_project
from aspicioqda.storage.transaction import WriteTransaction

type ProjectFactory = Callable[..., Path]
type LockFor = Callable[[Path], ProjectLock]

#: SHA-256 of "\n".join(SCHEMA_V3_STEP). Changing it means changing a released schema step: write a migration instead.
SCHEMA_V3_STEP_SHA256 = "c487220b5a070b8c7836b444071090237a02fcb2f589db37ec13fdd27e6d8e2f"

CODE1: Final = "88888888-8888-4888-8888-888888888881"
CODE2: Final = "88888888-8888-4888-8888-888888888882"
MEMO1: Final = "aaaa1111-1111-4111-8111-111111111111"
MEMO2: Final = "aaaa2222-2222-4222-8222-222222222222"
MEMO3: Final = "aaaa3333-3333-4333-8333-333333333333"
V3_TABLES: Final = ("memo", "memo_link")
V3_INDEXES: Final = frozenset(
    {
        "memo_link_doc",
        "memo_link_quo",
        "memo_link_code",
        "memo_link_by_memo",
        "memo_link_by_document",
        "memo_link_by_quotation",
        "memo_link_by_code",
    }
)
SECRET_MEMO_TITLE: Final = "Memo reservado Participante 12"
SECRET_MEMO_BODY: Final = "Cuerpo confidencial del memo de analisis 12"


# --- helpers --------------------------------------------------------------------------------------------------------


def hardened_v3_memory() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:", autocommit=True)
    configure_connection(conn, PROJECT_POLICY, new_file=True, in_memory=True)
    for statement in schema.statements_for(3):
        conn.execute(statement)
    return conn


def memo_row(memo_id: str, title: str, body: str = "", **extra: Any) -> dict[str, Any]:
    return {
        "id": memo_id,
        "title": title,
        "body": body,
        "created_at": T,
        "created_by": A,
        "modified_at": T,
        "modified_by": A,
        **extra,
    }


def memo_link_row(
    memo_id: str,
    *,
    document_id: str | None = None,
    quotation_id: str | None = None,
    code_id: str | None = None,
    **extra: Any,
) -> dict[str, Any]:
    return {
        "memo_id": memo_id,
        "document_id": document_id,
        "quotation_id": quotation_id,
        "code_id": code_id,
        "created_at": T,
        "created_by": A,
        **extra,
    }


def run_check(path: Path, lock_for: LockFor, check: Callable[..., IntegrityReport], **kwargs: Any) -> IntegrityReport:
    store = open_existing(path, lock=lock_for(path), max_user_version=schema.CURRENT_SCHEMA_VERSION)
    try:
        return check(store, **kwargs)
    finally:
        store.close()


def fill_memos(path: Path) -> None:
    conn = plain(path)
    try:
        insert(conn, "memo", **memo_row(MEMO1, "Nota " + NFC, "Cuerpo " + NFD + "  "))
        insert(conn, "memo", **memo_row(MEMO2, "Nota " + NFC, ""))  # duplicate title allowed; empty body allowed
        insert(conn, "memo", **memo_row(MEMO3, "  Nota " + NFD + "  ", "Memo sin enlaces (de proyecto)"))
        insert(conn, "memo_link", **memo_link_row(MEMO1, document_id=DOC1))
        insert(conn, "memo_link", **memo_link_row(MEMO1, quotation_id=QUO1))
        insert(conn, "memo_link", **memo_link_row(MEMO1, code_id=CODE1))
        insert(conn, "memo_link", **memo_link_row(MEMO2, document_id=DOC1))
    finally:
        conn.close()


@pytest.fixture
def v1_project(created_v1_project: ProjectFactory, lock_for: LockFor) -> Path:
    path = created_v1_project("v1.aspicio")
    fill_documents(path, lock_for(path), 1)
    assert read_header(path).user_version == 1
    return path


@pytest.fixture
def v2_project(created_v2_project: ProjectFactory, lock_for: LockFor) -> Path:
    path = created_v2_project("v2.aspicio")
    fill_documents(path, lock_for(path), 2)
    fill_groups_and_values(path)
    assert read_header(path).user_version == 2
    return path


@pytest.fixture
def v3_project(created_project: ProjectFactory, lock_for: LockFor) -> Path:
    path = created_project("v3.aspicio")
    fill_documents(path, lock_for(path), 3)
    fill_groups_and_values(path)
    fill_memos(path)
    assert read_header(path).user_version == 3
    return path


@pytest.fixture
def db() -> Iterator[sqlite3.Connection]:
    """A hardened in-memory v3 database with an author, two documents, one revision, one quotation and two codes."""
    conn = hardened_v3_memory()
    insert(conn, "author", id=A, display_name="a")
    for doc_id, name in ((DOC1, "d1"), (DOC2, "d2")):
        insert(
            conn,
            "document",
            id=doc_id,
            name=name,
            description="",
            created_at=T,
            created_by=A,
            modified_at=T,
            modified_by=A,
        )
    raw = UNICODE_TEXT.encode("utf-8")
    text_sha = hashlib.sha256(raw).hexdigest()
    insert(
        conn,
        "source_revision",
        id=REV1,
        document_id=DOC1,
        seq=1,
        original_bytes=raw,
        original_sha256=text_sha,
        original_filename="e.txt",
        source_format="txt",
        extractor_version=None,
        encoding="utf-8",
        had_bom=0,
        eol_style="none",
        text=UNICODE_TEXT,
        text_sha256=text_sha,
        cp_length=len(UNICODE_TEXT),
        nfc_stable=0,
        created_at=T,
    )
    insert(
        conn,
        "quotation",
        id=QUO1,
        document_id=DOC1,
        revision_id=REV1,
        revision_text_sha256=text_sha,
        anchor_kind="text",
        start_cp=2,
        end_cp=5,
        text_snapshot=UNICODE_TEXT[2:5],
        comment="",
        created_at=T,
        created_by=A,
        modified_at=T,
        modified_by=A,
    )
    insert(
        conn,
        "code",
        id=CODE1,
        parent_id=None,
        name="Raiz",
        color=None,
        description="",
        is_codable=1,
        created_at=T,
        created_by=A,
        modified_at=T,
        modified_by=A,
    )
    insert(
        conn,
        "code",
        id=CODE2,
        parent_id=CODE1,
        name="Hijo",
        color=None,
        description="",
        is_codable=1,
        created_at=T,
        created_by=A,
        modified_at=T,
        modified_by=A,
    )
    yield conn
    conn.close()


# --- the frozen v3 step ---------------------------------------------------------------------------------------------


def test_schema_v3_step_is_pinned_and_reproducible() -> None:
    digest = hashlib.sha256("\n".join(schema.SCHEMA_V3_STEP).encode("utf-8")).hexdigest()
    assert digest == SCHEMA_V3_STEP_SHA256
    assert all(not statement.rstrip().endswith(";") for statement in schema.SCHEMA_V3_STEP)
    assert schema.CURRENT_SCHEMA_VERSION == 3
    assert schema.build_schema(schema.statements_for(3)) == schema.build_schema(
        schema.SCHEMA_V1 + schema.SCHEMA_V2_STEP + schema.SCHEMA_V3_STEP
    )
    assert schema.statements_for(1) == schema.SCHEMA_V1
    assert schema.statements_for(2) == schema.SCHEMA_V1 + schema.SCHEMA_V2_STEP


def test_the_v3_step_adds_exactly_two_tables_and_seven_indexes() -> None:
    v2 = {(kind, name) for kind, name, _t, _s in schema.expected_schema(2)}
    v3 = {(kind, name) for kind, name, _t, _s in schema.expected_schema(3)}
    added = v3 - v2
    assert v2 <= v3
    assert {name for kind, name in added if kind == "table" and not name.startswith("sqlite_autoindex")} == set(
        V3_TABLES
    )
    assert {name for kind, name in added if kind == "index" and not name.startswith("sqlite_autoindex_")} == V3_INDEXES
    assert not {name for kind, name in added if kind in {"trigger", "view"}}
    old = {name: row for _k, name, *row in schema.expected_schema(2)}
    new = {name: row for _k, name, *row in schema.expected_schema(3)}
    assert all(new[name] == row for name, row in old.items())  # every v1 and v2 object's SQL is byte-identical in v3


def test_memo_link_by_memo_index_is_used_for_memo_lookups(db: sqlite3.Connection) -> None:
    plan = db.execute("EXPLAIN QUERY PLAN SELECT * FROM memo_link WHERE memo_id = ?", (MEMO1,)).fetchall()
    details = [str(row[3]) for row in plan]
    assert any("memo_link_by_memo" in detail for detail in details), details


def test_every_v3_table_is_strict_and_every_text_column_has_the_nul_rule() -> None:
    store = open_reference_store()
    try:
        with store.transaction() as tx:
            for statement in schema.statements_for(3):
                tx.execute(statement)
        with store.read() as read:
            strict: dict[Any, Any] = dict(
                read.query("SELECT name, strict FROM pragma_table_list WHERE schema = 'main' AND type = 'table'")
            )
            columns = {
                table: [
                    (name, kind) for _cid, name, kind, *_ in read.query("SELECT * FROM pragma_table_xinfo(?)", (table,))
                ]
                for table in V3_TABLES
            }
    finally:
        store.close()
    assert all(strict[table] == 1 for table in V3_TABLES)
    statements = {s.split()[2]: s for s in schema.SCHEMA_V3_STEP if s.startswith("CREATE TABLE ")}
    assert set(statements) == set(V3_TABLES)
    text_columns = [(table, name) for table, cols in columns.items() for name, kind in cols if kind == "TEXT"]
    assert len(text_columns) == 7 + 6  # memo (7) + memo_link (6)
    for table, name in text_columns:
        assert re.search(rf"\n  {name} TEXT[^\n]* CHECK \(instr\({name}, char\(0\)\) = 0", statements[table]), name
    assert {kind for cols in columns.values() for _name, kind in cols} == {"TEXT"}


# --- schema v3 constraints ------------------------------------------------------------------------------------------


def test_memo_constraints_and_non_unique_titles(db: sqlite3.Connection) -> None:
    insert(db, "memo", **memo_row(MEMO1, "Mismo t\u00edtulo", "Cuerpo 1"))
    insert(db, "memo", **memo_row(MEMO2, "Mismo t\u00edtulo", ""))  # duplicate title allowed; empty body allowed
    # Default body '' when omitted.
    db.execute(
        "INSERT INTO memo (id, title, created_at, created_by, modified_at, modified_by) VALUES (?, ?, ?, ?, ?, ?)",
        (MEMO3, "  " + NFD + "  ", T, A, T, A),
    )
    assert db.execute("SELECT title, body FROM memo WHERE id = ?", (MEMO3,)).fetchone() == ("  " + NFD + "  ", "")
    # Invalid rows rejected.
    for bad in (
        memo_row("not-a-uuid", "t"),
        memo_row(MEMO1.upper(), "t"),
        memo_row("aaaa4444-4444-4444-8444-444444444444", ""),
        memo_row("aaaa4444-4444-4444-8444-444444444444", "a\x00b"),
        memo_row("aaaa4444-4444-4444-8444-444444444444", "t", "a\x00b"),
        memo_row("aaaa4444-4444-4444-8444-444444444444", "t", created_at="2026-02-30T00:00:00.000Z"),
        memo_row("aaaa4444-4444-4444-8444-444444444444", "t", modified_at="2026-11-04T24:00:00.000Z"),
    ):
        with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint"):
            insert(db, "memo", **bad)
    # STRICT rejects BLOB in TEXT columns.
    with pytest.raises(sqlite3.IntegrityError, match="cannot store BLOB value"):
        insert(db, "memo", **memo_row("aaaa4444-4444-4444-8444-444444444444", b"blob"))  # type: ignore[arg-type]


def test_nul_bypass_is_rejected_in_every_v3_text_column(db: sqlite3.Connection) -> None:
    insert(db, "memo", **memo_row(MEMO1, "Valido"))
    # Test every TEXT column of memo (7) and memo_link (6) dynamically with valid prefix + NUL + trailing text.
    memo_template = memo_row(MEMO2, "Titulo", "Cuerpo")
    for column in ("id", "title", "body", "created_at", "created_by", "modified_at", "modified_by"):
        with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint"):
            insert(db, "memo", **{**memo_template, column: str(memo_template[column]) + "\x00hidden"})
    link_cases = (
        ("memo_id", memo_link_row(MEMO1, document_id=DOC1), MEMO1 + "\x00hidden"),
        ("document_id", memo_link_row(MEMO1, document_id=DOC1), DOC1 + "\x00hidden"),
        ("quotation_id", memo_link_row(MEMO1, quotation_id=QUO1), QUO1 + "\x00hidden"),
        ("code_id", memo_link_row(MEMO1, code_id=CODE1), CODE1 + "\x00hidden"),
        ("created_at", memo_link_row(MEMO1, document_id=DOC1), T + "\x00hidden"),
        ("created_by", memo_link_row(MEMO1, document_id=DOC1), A + "\x00hidden"),
    )
    for column, template, poisoned in link_cases:
        with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint"):
            insert(db, "memo_link", **{**template, column: poisoned})


def test_memo_link_check_and_partial_unique_indexes(db: sqlite3.Connection) -> None:
    insert(db, "memo", **memo_row(MEMO1, "M1"))
    insert(db, "memo", **memo_row(MEMO2, "M2"))
    # 0, 2, or 3 targets are rejected by CHECK.
    for invalid in (
        memo_link_row(MEMO1),
        memo_link_row(MEMO1, document_id=DOC1, quotation_id=QUO1),
        memo_link_row(MEMO1, document_id=DOC1, code_id=CODE1),
        memo_link_row(MEMO1, quotation_id=QUO1, code_id=CODE1),
        memo_link_row(MEMO1, document_id=DOC1, quotation_id=QUO1, code_id=CODE1),
    ):
        with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint"):
            insert(db, "memo_link", **invalid)
    # Exactly 1 target succeeds for each kind, and one memo may link to many distinct targets.
    insert(db, "memo_link", **memo_link_row(MEMO1, document_id=DOC1))
    insert(db, "memo_link", **memo_link_row(MEMO1, document_id=DOC2))
    insert(db, "memo_link", **memo_link_row(MEMO1, quotation_id=QUO1))
    insert(db, "memo_link", **memo_link_row(MEMO1, code_id=CODE1))
    insert(db, "memo_link", **memo_link_row(MEMO1, code_id=CODE2))
    # Another memo may link to the same targets.
    insert(db, "memo_link", **memo_link_row(MEMO2, document_id=DOC1))
    insert(db, "memo_link", **memo_link_row(MEMO2, quotation_id=QUO1))
    insert(db, "memo_link", **memo_link_row(MEMO2, code_id=CODE1))
    # Duplicate (memo_id, target) pairs are rejected by the partial unique indexes.
    for duplicate in (
        memo_link_row(MEMO1, document_id=DOC1),
        memo_link_row(MEMO1, quotation_id=QUO1),
        memo_link_row(MEMO1, code_id=CODE1),
    ):
        with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
            insert(db, "memo_link", **duplicate)
    assert db.execute("SELECT count(*) FROM memo_link").fetchone() == (8,)


def test_memo_link_delete_actions_cascade_only_on_memo_and_restrict_targets(db: sqlite3.Connection) -> None:
    insert(db, "memo", **memo_row(MEMO1, "M1"))
    insert(db, "memo_link", **memo_link_row(MEMO1, document_id=DOC2))
    insert(db, "memo_link", **memo_link_row(MEMO1, quotation_id=QUO1))
    insert(db, "memo_link", **memo_link_row(MEMO1, code_id=CODE2))
    # Deleting any linked target or author is blocked (ON DELETE RESTRICT).
    for statement, param in (
        ("DELETE FROM document WHERE id = ?", DOC2),
        ("DELETE FROM quotation WHERE id = ?", QUO1),
        ("DELETE FROM code WHERE id = ?", CODE2),
        ("DELETE FROM author WHERE id = ?", A),
    ):
        with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
            db.execute(statement, (param,))
    # Deleting the memo cascades ONLY to its links; all targets remain intact.
    db.execute("DELETE FROM memo WHERE id = ?", (MEMO1,))
    assert db.execute("SELECT count(*) FROM memo").fetchone() == (0,)
    assert db.execute("SELECT count(*) FROM memo_link").fetchone() == (0,)
    assert db.execute("SELECT count(*) FROM document").fetchone() == (2,)
    assert db.execute("SELECT count(*) FROM quotation").fetchone() == (1,)
    assert db.execute("SELECT count(*) FROM code").fetchone() == (2,)
    # Now unreferenced targets can be deleted cleanly.
    db.execute("DELETE FROM document WHERE id = ?", (DOC2,))
    db.execute("DELETE FROM quotation WHERE id = ?", (QUO1,))
    db.execute("DELETE FROM code WHERE id = ?", (CODE2,))


def test_v3_constraints_work_through_the_production_store(created_project: ProjectFactory, lock_for: LockFor) -> None:
    path = created_project("prod_v3.aspicio")
    store = open_project(path, lock=lock_for(path))
    try:
        with store.transaction() as tx:
            tx.execute(
                "INSERT INTO memo (id, title, body, created_at, created_by, modified_at, modified_by)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (MEMO1, SECRET_MEMO_TITLE, SECRET_MEMO_BODY, T, A, T, A),
            )
        with pytest.raises(AppError) as refused, store.transaction() as tx:
            tx.execute(
                "INSERT INTO memo_link (memo_id, document_id, quotation_id, code_id, created_at, created_by)"
                " VALUES (?, NULL, NULL, NULL, ?, ?)",
                (MEMO1, T, A),
            )
        assert refused.value.code is ErrorCode.CONSTRAINT_VIOLATION
        rendered = f"{refused.value} {dict(refused.value.detail)!r}"
        assert SECRET_MEMO_TITLE not in rendered and SECRET_MEMO_BODY not in rendered
    finally:
        store.close()


# --- migrations 2 -> 3 and 1 -> 2 -> 3 ------------------------------------------------------------------------------


def test_fresh_v3_migrated_2_to_3_and_migrated_1_to_3_have_identical_schema_and_pragmas(
    v1_project: Path, v2_project: Path, created_project: ProjectFactory, lock_for: LockFor
) -> None:
    fresh = created_project("fresco_v3.aspicio")
    r_1_to_3 = migrate_project(v1_project, lock=lock_for(v1_project))
    r_2_to_3 = migrate_project(v2_project, lock=lock_for(v2_project))
    assert r_1_to_3 == MigrationResult(1, 3, ("document_groups_attributes", "memos"))
    assert r_2_to_3 == MigrationResult(2, 3, ("memos",))
    expected = schema.expected_schema(3)
    assert schema_rows(fresh) == schema_rows(v1_project) == schema_rows(v2_project)
    assert tuple(schema_rows(fresh)) == expected
    assert identity(fresh) == identity(v1_project) == identity(v2_project)
    assert (
        read_header(fresh).user_version
        == read_header(v1_project).user_version
        == read_header(v2_project).user_version
        == 3
    )
    for table in V3_TABLES:
        assert table_rows(fresh, table) == table_rows(v1_project, table) == table_rows(v2_project, table) == []


def test_migration_2_to_3_preserves_every_v1_and_v2_row_byte_for_byte(v2_project: Path, lock_for: LockFor) -> None:
    all_tables = (*V1_TABLES, *V2_TABLES)
    before = {table: table_rows(v2_project, table) for table in all_tables}
    assert CRLF_BOM_BYTES in [row[3] for row in before["source_revision"]]
    assert len(before["document_group"]) == 2 and len(before["document_attribute_value"]) == 4
    result = migrate_project(v2_project, lock=lock_for(v2_project))
    assert (result.from_version, result.to_version, result.steps) == (2, 3, ("memos",))
    assert result.backup is not None
    assert result.backup.purpose is BackupPurpose.MIGRATION and result.backup.schema_version == 2
    assert result.backup.application_check is ApplicationCheck.NOT_RUN
    assert "-migration-v2-" in result.backup.file_name
    backup_path = Path(f"{v2_project}.backups") / result.backup.file_name
    assert file_digest(backup_path) == result.backup.sha256
    # Verify backup is a genuine v2 project.
    conn = plain(f"file:{backup_path.as_posix()}?mode=ro", uri=True)
    try:
        assert conn.execute("PRAGMA user_version").fetchone() == (2,)
        assert tuple(conn.execute("SELECT type, name, tbl_name, sql FROM sqlite_schema ORDER BY name")) == (
            schema.expected_schema(2)
        )
    finally:
        conn.close()
    assert {table: table_rows(v2_project, table) for table in all_tables} == before
    assert run_check(v2_project, lock_for, check_full_v3).is_clean
    open_project(v2_project, lock=lock_for(v2_project)).close()


def test_ordinary_opening_refuses_v1_and_v2_without_changes(
    v1_project: Path, v2_project: Path, lock_for: LockFor
) -> None:
    for expected_version, path in ((1, v1_project), (2, v2_project)):
        state = folder_state(path)
        with pytest.raises(UnsupportedContent) as caught:
            open_project(path, lock=lock_for(path))
        assert caught.value.code is ErrorCode.MIGRATION_REQUIRED
        assert caught.value.detail == {"found": expected_version, "current": 3}
        assert folder_state(path) == state
        lock_for(path).release()
        outcome = ProjectSession.open(path)
        assert isinstance(outcome, SessionRefused) and outcome.refusal.kind is RefusalKind.MIGRATION_REQUIRED
        assert folder_state(path) == state and read_header(path).user_version == expected_version
        assert not Path(f"{path}.backups").exists()


@pytest.mark.parametrize("claimed", [4, 99])
def test_future_versions_v4_plus_are_refused(v2_project: Path, lock_for: LockFor, claimed: int) -> None:
    conn = plain(v2_project)
    try:
        conn.execute(f"PRAGMA user_version = {claimed}")
    finally:
        conn.close()
    before = file_digest(v2_project)
    with pytest.raises(UnsupportedContent) as caught:
        migrate_project(v2_project, lock=lock_for(v2_project))
    assert caught.value.code is ErrorCode.FUTURE_SCHEMA_VERSION
    assert file_digest(v2_project) == before


def test_corrupt_v2_source_is_refused_without_modifying_the_file(
    v2_project: Path, lock_for: LockFor, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[int] = []
    real_check = migrations._check_source

    def spy(store: Any, registry: Any, version: int) -> None:
        seen.append(version)
        real_check(store, registry, version)

    monkeypatch.setattr(migrations, "_check_source", spy)
    # Non-UTF-8 bytes in a v2 table pass SQLite integrity_check and are caught specifically by check_full_v2.
    conn = plain(v2_project, foreign_keys=False)
    try:
        conn.execute(
            "UPDATE document_group SET name = CAST(x'ff' AS TEXT) WHERE rowid = (SELECT MIN(rowid) FROM document_group)"
        )
    finally:
        conn.close()
    before = file_digest(v2_project)
    with pytest.raises(IntegrityError) as caught:
        migrate_project(v2_project, lock=lock_for(v2_project))
    assert seen == [2]
    assert caught.value.code is ErrorCode.MIGRATION_PRECONDITION_FAILED
    assert caught.value.detail["reason"] == "application_violations"
    assert file_digest(v2_project) == before and read_header(v2_project).user_version == 2
    assert tuple(schema_rows(v2_project)) == schema.expected_schema(2)
    assert len(inspect_backups(v2_project, lock=lock_for(v2_project)).backups) == 1

    # CHECK-constraint corruption in a v2 table is refused even earlier by integrity_check (DATABASE_CORRUPT).
    conn = plain(v2_project, foreign_keys=False)
    try:
        conn.execute("PRAGMA ignore_check_constraints = ON")
        conn.execute("UPDATE document_attribute_value SET value = '1.50' WHERE attribute_id = ?", (ATTR_NUMBER,))
    finally:
        conn.close()
    before_check_damage = file_digest(v2_project)
    with pytest.raises(IntegrityError) as check_caught:
        migrate_project(v2_project, lock=lock_for(v2_project))
    assert check_caught.value.code is ErrorCode.DATABASE_CORRUPT
    assert file_digest(v2_project) == before_check_damage and read_header(v2_project).user_version == 2


def test_fault_inside_2_to_3_step_rolls_back_cleanly(
    v2_project: Path, lock_for: LockFor, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_execute = WriteTransaction.execute

    def failing(self: WriteTransaction, sql: str, parameters: tuple[Any, ...] = ()) -> int:
        if sql.startswith("CREATE TABLE memo_link "):
            raise StorageError(ErrorCode.IO_FAILURE, detail={"reason": "injected"})
        return real_execute(self, sql, parameters)

    before = file_digest(v2_project)
    monkeypatch.setattr(WriteTransaction, "execute", failing)
    with pytest.raises(StorageError) as caught:
        migrate_project(v2_project, lock=lock_for(v2_project))
    monkeypatch.undo()
    assert caught.value.code is ErrorCode.IO_FAILURE
    assert file_digest(v2_project) == before
    assert read_header(v2_project).user_version == 2 and tuple(schema_rows(v2_project)) == schema.expected_schema(2)
    assert not Path(f"{v2_project}-journal").exists()
    assert migrate_project(v2_project, lock=lock_for(v2_project)).to_version == 3


def test_fault_in_step_2_of_1_to_3_leaves_valid_v2_and_reports_progress(
    v1_project: Path, lock_for: LockFor, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_execute = WriteTransaction.execute

    def failing(self: WriteTransaction, sql: str, parameters: tuple[Any, ...] = ()) -> int:
        if sql.startswith("CREATE TABLE memo "):
            raise StorageError(ErrorCode.IO_FAILURE, detail={"reason": "injected"})
        return real_execute(self, sql, parameters)

    monkeypatch.setattr(WriteTransaction, "execute", failing)
    with pytest.raises(StorageError) as caught:
        migrate_project(v1_project, lock=lock_for(v1_project))
    monkeypatch.undo()
    assert caught.value.detail["reached_version"] == 2
    assert caught.value.detail["failed_step"] == "memos"
    assert read_header(v1_project).user_version == 2
    assert tuple(schema_rows(v1_project)) == schema.expected_schema(2)
    assert run_check(v1_project, lock_for, check_full_v2).is_clean
    # Resuming completes 2 -> 3 cleanly.
    resumed = migrate_project(v1_project, lock=lock_for(v1_project))
    assert resumed == MigrationResult(2, 3, ("memos",))
    assert run_check(v1_project, lock_for, check_full_v3).is_clean


# --- versioned v3 integrity checks ----------------------------------------------------------------------------------


def test_fresh_and_populated_v3_projects_are_clean(
    created_project: ProjectFactory, v3_project: Path, lock_for: LockFor
) -> None:
    for path in (created_project("vacio_v3.aspicio"), v3_project):
        fast = run_check(path, lock_for, check_fast)
        full = run_check(path, lock_for, check_full)
        full_v3 = run_check(path, lock_for, check_full_v3)
        assert fast.is_clean and fast.complete and Check.ATTRIBUTE_VALUES not in fast.checks
        assert full.is_clean and full.complete and full.checks[-1] is Check.ATTRIBUTE_VALUES
        assert (full_v3.checks, full_v3.violations) == (full.checks, full.violations)
        assert full_v3.is_sound and not full_v3.needs_review


def test_v1_v2_and_v3_checkers_refuse_other_versions(
    v1_project: Path, v2_project: Path, v3_project: Path, lock_for: LockFor
) -> None:
    assert run_check(v1_project, lock_for, check_full_v1).is_clean
    assert run_check(v2_project, lock_for, check_full_v2).is_clean
    assert run_check(v3_project, lock_for, check_full_v3).is_clean
    for path, wrong_check in (
        (v1_project, check_full_v3),
        (v2_project, check_full_v3),
        (v3_project, check_full_v1),
        (v3_project, check_full_v2),
        (v2_project, check_full),
        (v2_project, check_fast),
    ):
        report = run_check(path, lock_for, wrong_check)
        assert [(v.code, v.severity) for v in report.violations] == [
            (ViolationCode.SCHEMA_MISMATCH, Severity.CORRUPTION)
        ]
        assert not report.complete and report.checks == (Check.SCHEMA,)


def test_check_full_v3_reports_broken_fks_on_memo_and_memo_link_including_tampered_target_counts(
    v3_project: Path, lock_for: LockFor
) -> None:
    conn = plain(v3_project, foreign_keys=False)
    try:
        conn.execute("PRAGMA ignore_check_constraints = ON")
        # 1. Broken created_by FK on memo.
        conn.execute("UPDATE memo SET created_by = ? WHERE id = ?", (MISSING, MEMO3))
        # 2. Broken memo_id FK on a valid single-target memo_link.
        insert(conn, "memo_link", **memo_link_row(MISSING, document_id=DOC2))
        # 3. Broken document_id FK on memo_link.
        insert(conn, "memo_link", **memo_link_row(MEMO2, document_id=MISSING))
        # 4. Broken quotation_id FK on memo_link.
        insert(conn, "memo_link", **memo_link_row(MEMO2, quotation_id=MISSING))
        # 5. Broken code_id FK on memo_link.
        insert(conn, "memo_link", **memo_link_row(MEMO2, code_id=MISSING))
        # 6. Externally corrupted memo_link with 0 targets and dangling memo_id (must not crash).
        insert(conn, "memo_link", **memo_link_row(MISSING))
        # 7. Externally corrupted memo_link with 2 targets where code_id dangles (must report code_id).
        insert(conn, "memo_link", **memo_link_row(MEMO3, document_id=DOC1, code_id=MISSING))
    finally:
        conn.close()
    for check in (check_fast, check_full_v3):
        report = run_check(v3_project, lock_for, check)
        assert report.complete and report.has_corruption
        fk_triples = {
            (v.code.value, v.entity_kind.value, v.entity_id, v.related_id)
            for v in report.by_code(ViolationCode.FOREIGN_KEY_BROKEN)
        }
        assert fk_triples == {
            ("FOREIGN_KEY_BROKEN", "memo", MEMO3, None),
            ("FOREIGN_KEY_BROKEN", "memo_link", MISSING, DOC2),
            ("FOREIGN_KEY_BROKEN", "memo_link", MEMO2, MISSING),
            ("FOREIGN_KEY_BROKEN", "memo_link", MISSING, None),
            ("FOREIGN_KEY_BROKEN", "memo_link", MEMO3, MISSING),
        }
        assert report.total(ViolationCode.FOREIGN_KEY_BROKEN) == 7
        # The 0-target and 2-target rows are also caught as CHECK constraint corruption on memo_link.
        check_findings = report.by_code(ViolationCode.STORED_VALUE_CONSTRAINT)
        assert len(check_findings) == 2
        assert all(v.entity_kind is EntityKind.MEMO_LINK for v in check_findings)


def test_check_full_v3_detects_non_utf8_and_nul_in_memo_and_memo_link(v3_project: Path, lock_for: LockFor) -> None:
    conn = plain(v3_project, foreign_keys=False)
    try:
        conn.execute("UPDATE memo SET title = CAST(x'ff' AS TEXT) WHERE id = ?", (MEMO1,))
        conn.execute("UPDATE memo SET body = CAST(x'c328' AS TEXT) WHERE id = ?", (MEMO2,))
        conn.execute("UPDATE memo_link SET created_by = CAST(x'e28228' AS TEXT) WHERE memo_id = ?", (MEMO2,))
    finally:
        conn.close()
    full = run_check(v3_project, lock_for, check_full_v3)
    assert {
        ("TEXT_NOT_UTF8", "memo", MEMO1, None),
        ("TEXT_NOT_UTF8", "memo", MEMO2, None),
        ("TEXT_NOT_UTF8", "memo_link", MEMO2, None),
    } <= triples(full)
    assert ViolationCode.TEXT_NOT_UTF8 not in {v.code for v in run_check(v3_project, lock_for, check_fast).violations}
    # NUL byte inserted by bypassing CHECK constraints.
    conn = plain(v3_project, foreign_keys=False)
    try:
        conn.execute("PRAGMA ignore_check_constraints = ON")
        conn.execute("UPDATE memo SET body = 'a' || char(0) || 'b' WHERE id = ?", (MEMO3,))
        conn.execute(
            "UPDATE memo_link SET created_by = created_by || char(0) WHERE memo_id = ? AND code_id = ?",
            (MEMO1, CODE1),
        )
    finally:
        conn.close()
    nul_report = run_check(v3_project, lock_for, check_full_v3)
    found = triples(nul_report)
    assert ("TEXT_CONTAINS_NUL", "memo", MEMO3, None) in found
    assert ("TEXT_CONTAINS_NUL", "memo_link", MEMO1, None) in found
    assert ViolationCode.STORED_VALUE_CONSTRAINT in {v.code for v in nul_report.violations}


def test_check_full_v3_detects_memo_check_tampering_and_index_inconsistency(
    v3_project: Path, lock_for: LockFor
) -> None:
    # 1. Tamper CHECK constraint on memo (empty title).
    conn = plain(v3_project, foreign_keys=False)
    try:
        conn.execute("PRAGMA ignore_check_constraints = ON")
        conn.execute("UPDATE memo SET title = '' WHERE id = ?", (MEMO3,))
    finally:
        conn.close()
    checked = run_check(v3_project, lock_for, check_full_v3)
    assert ("STORED_VALUE_CONSTRAINT", "memo", None, None) in triples(checked)

    # 2. Restore title and corrupt a byte in memo_link_doc index page.
    conn = plain(v3_project, foreign_keys=False)
    try:
        conn.execute("UPDATE memo SET title = 'Restaurado' WHERE id = ?", (MEMO3,))
        page_size = conn.execute("PRAGMA page_size").fetchone()[0]
        rootpage = conn.execute("SELECT rootpage FROM sqlite_schema WHERE name = 'memo_link_doc'").fetchone()[0]
    finally:
        conn.close()
    data = bytearray(v3_project.read_bytes())
    data[rootpage * page_size - 2] ^= 0x01
    v3_project.write_bytes(bytes(data))
    assert run_check(v3_project, lock_for, check_fast).is_clean  # quick_check skips index contents
    full = run_check(v3_project, lock_for, check_full_v3)
    index_findings = full.by_code(ViolationCode.INDEX_INCONSISTENT)
    assert index_findings and all(v.entity_kind is EntityKind.MEMO_LINK for v in index_findings)


def test_v3_integrity_reports_never_leak_memo_titles_bodies_or_target_names(
    v3_project: Path, lock_for: LockFor
) -> None:
    conn = plain(v3_project, foreign_keys=False)
    try:
        conn.execute("PRAGMA ignore_check_constraints = ON")
        conn.execute(
            "UPDATE memo SET title = ?, body = ?, created_by = ? WHERE id = ?",
            (SECRET_MEMO_TITLE + "\x00", SECRET_MEMO_BODY + "\x00", MISSING, MEMO1),
        )
        insert(conn, "memo_link", **memo_link_row(MEMO1, document_id=DOC2, code_id=MISSING))
    finally:
        conn.close()
    report = run_check(v3_project, lock_for, check_full_v3)
    assert not report.is_sound and len(report.violations) >= 3
    rendered = f"{report} {report!r}"
    for secret in (SECRET_MEMO_TITLE, SECRET_MEMO_BODY, "Participante 12", "Entrevista", "Notas", "Ra\u00edz"):
        assert secret not in rendered
