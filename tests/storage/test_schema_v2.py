"""Schema v2 (Stage A7.2b): document groups and typed document attributes. Constraints, SQL/domain equivalence,
the 1 -> 2 migration on synthetic v1 projects, and the v2 integrity checks.

Damage is made through plain ``sqlite3`` connections (never the code under test); each test states which protection it
bypasses (``foreign_keys = OFF``, ``ignore_check_constraints = ON``). Everything lives under pytest's ``tmp_path``.
"""

import hashlib
import itertools
import json
import random
import re
import shutil
import sqlite3
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import Any, Final

import pytest
from tests.storage.migration_support import V_BASE

from aspicioqda.app.session import ProjectSession, RefusalKind, SessionRefused
from aspicioqda.domain.attribute_values import MAX_NUMBER_DIGITS, MAX_TEXT_CODE_POINTS, is_canonical
from aspicioqda.domain.digests import sha256_bytes, sha256_text
from aspicioqda.domain.errors import AppError, ErrorCode, IntegrityError, StorageError, UnsupportedContent
from aspicioqda.domain.ids import AuthorId, CodeId, CodingId, DocumentId, QuotationId, RevisionId
from aspicioqda.domain.offsets import CodePoint, CpRange
from aspicioqda.domain.records import Code, Coding, Document, Quotation, SourceRevision, Timestamp
from aspicioqda.storage import integrity, migrations, repo, schema
from aspicioqda.storage.backup import ApplicationCheck, BackupPurpose, inspect_backups
from aspicioqda.storage.connection import PROJECT_POLICY, configure_connection, open_existing, open_reference_store
from aspicioqda.storage.header import APPLICATION_ID, read_header
from aspicioqda.storage.integrity import (
    Check,
    IntegrityReport,
    Severity,
    ViolationCode,
    check_fast,
    check_full,
    check_full_v1,
    check_full_v2,
)
from aspicioqda.storage.locking import ProjectLock
from aspicioqda.storage.migrations import MigrationResult, migrate_project
from aspicioqda.storage.project_file import open_project
from aspicioqda.storage.transaction import WriteTransaction

type ProjectFactory = Callable[..., Path]
type LockFor = Callable[[Path], ProjectLock]

#: SHA-256 of "\n".join(SCHEMA_V2_STEP). Changing it means changing a released schema step: write a migration instead.
SCHEMA_V2_STEP_SHA256 = "745fb726ed40da8f1f3396a3b5a32f2c82ea792cb7b40fe9ff74575e394240d6"

A: Final = AuthorId("0b4f6c1e-2d3a-4b5c-8d9e-0f1a2b3c4d5e")  # the author every conftest project is created with
T: Final = Timestamp("2026-11-04T09:15:00.250Z")
DOC1: Final = DocumentId("11111111-1111-4111-8111-111111111111")
REV1: Final = RevisionId("22222222-2222-4222-8222-222222222222")
DOC2: Final = DocumentId("33333333-3333-4333-8333-333333333333")
REV2: Final = RevisionId("44444444-4444-4444-8444-444444444444")
QUO1: Final = QuotationId("55555555-5555-4555-8555-555555555555")
GRP1: Final = "66666666-6666-4666-8666-666666666661"
GRP2: Final = "66666666-6666-4666-8666-666666666662"
ATTR_TEXT: Final = "77777777-7777-4777-8777-777777777771"
ATTR_NUMBER: Final = "77777777-7777-4777-8777-777777777772"
ATTR_DATE: Final = "77777777-7777-4777-8777-777777777773"
ATTR_BOOL: Final = "77777777-7777-4777-8777-777777777774"
MISSING: Final = "ffffffff-ffff-4fff-8fff-ffffffffffff"
NFC: Final = "\u00e9"
NFD: Final = "e\u0301"

V1_TABLES: Final = ("author", "project_info", "document", "source_revision", "quotation", "code", "coding")
V2_TABLES: Final = ("document_group", "document_group_member", "attribute", "document_attribute_value")

AUDIT = ("created_at", "created_by", "modified_at", "modified_by")

# --- helpers --------------------------------------------------------------------------------------------------------


def plain(path: Path | str, *, foreign_keys: bool = True, uri: bool = False) -> sqlite3.Connection:
    """A plain test connection (``trusted_schema`` OFF like the production policy); foreign keys ON unless asked."""
    conn = sqlite3.connect(path, autocommit=True, uri=uri)
    conn.execute(f"PRAGMA foreign_keys = {'ON' if foreign_keys else 'OFF'}")
    conn.execute("PRAGMA trusted_schema = OFF")
    return conn


def hardened_memory() -> sqlite3.Connection:
    """A private in-memory database with the production connection policy and the complete v2 schema."""
    conn = sqlite3.connect(":memory:", autocommit=True)
    configure_connection(conn, PROJECT_POLICY, new_file=True, in_memory=True)
    for statement in schema.statements_for(2):
        conn.execute(statement)
    return conn


def insert(conn: sqlite3.Connection, table: str, **row: Any) -> None:
    conn.execute(f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", tuple(row.values()))


def group_row(group_id: str, name: str, description: str = "") -> dict[str, Any]:
    return {
        "id": group_id, "name": name, "description": description,
        "created_at": T, "created_by": A, "modified_at": T, "modified_by": A,
    }  # fmt: skip


def member_row(group_id: str, document_id: str) -> dict[str, Any]:
    return {"group_id": group_id, "document_id": document_id, "created_at": T, "created_by": A}


def attribute_row(attribute_id: str, name: str, value_type: str, description: str = "") -> dict[str, Any]:
    return {
        "id": attribute_id, "name": name, "value_type": value_type, "description": description,
        "created_at": T, "created_by": A, "modified_at": T, "modified_by": A,
    }  # fmt: skip


def value_row(document_id: str, attribute_id: str, value_type: str, value: str) -> dict[str, Any]:
    return {
        "document_id": document_id, "attribute_id": attribute_id, "value_type": value_type, "value": value,
        "created_at": T, "created_by": A, "modified_at": T, "modified_by": A,
    }  # fmt: skip


def table_rows(path: Path, table: str) -> list[tuple[Any, ...]]:
    conn = plain(path)
    try:
        return conn.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall()
    finally:
        conn.close()


def schema_rows(path: Path) -> list[tuple[Any, ...]]:
    conn = plain(path)
    try:
        return conn.execute("SELECT type, name, tbl_name, sql FROM sqlite_schema ORDER BY name").fetchall()
    finally:
        conn.close()


def identity(path: Path) -> tuple[Any, ...]:
    conn = plain(path)
    try:
        return tuple(
            conn.execute(f"SELECT * FROM pragma_{name}").fetchone()[0]
            for name in ("application_id", "encoding", "page_size", "auto_vacuum", "journal_mode", "foreign_keys")
        )
    finally:
        conn.close()


def file_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def folder_state(path: Path) -> tuple[list[str], str]:
    """The project's folder listing (its ``.backups`` folder left out) and the project file's digest."""
    return sorted(p.name for p in path.parent.iterdir() if not p.name.endswith(".backups")), file_digest(path)


def triples(report: IntegrityReport) -> set[tuple[str, str, str | None, str | None]]:
    return {(v.code.value, v.entity_kind.value, v.entity_id, v.related_id) for v in report.violations}


def run_check(path: Path, lock_for: LockFor, check: Callable[..., IntegrityReport], **kwargs: Any) -> IntegrityReport:
    store = open_existing(path, lock=lock_for(path), max_user_version=schema.CURRENT_SCHEMA_VERSION)
    try:
        return check(store, **kwargs)
    finally:
        store.close()


# --- fixtures: a populated v2 project and a populated genuine v1 project --------------------------------------------


def _revision(doc: DocumentId, rev: RevisionId, text: str, raw: bytes, name: str) -> SourceRevision:
    return SourceRevision(
        rev, doc, 1, raw, sha256_bytes(raw), name, "txt", None, "utf-8", raw.startswith(b"\xef\xbb\xbf"), "none",
        text, sha256_text(text), len(text), False, T,
    )  # fmt: skip


UNICODE_TEXT = "Jose\u0301 \U0001f468\u200d\U0001f469\u200d\U0001f467 dijo: \u00abhola\u00bb\n\U0001f1e8\U0001f1f7 fin"
CRLF_BOM_BYTES = b"\xef\xbb\xbf" + b"linea uno\r\nlinea dos\r\n"


def fill_documents(path: Path, lock: ProjectLock, max_user_version: int) -> None:
    """Two documents (one with BOM and CRLF in its original bytes), a quotation, a code hierarchy and two codings."""
    store = open_existing(path, lock=lock, max_user_version=max_user_version)
    try:
        doc1 = Document(DOC1, "Entrevista \U0001f6b2", "", T, A, T, A)
        rev1 = _revision(DOC1, REV1, UNICODE_TEXT, UNICODE_TEXT.encode("utf-8"), "e.txt")
        doc2 = Document(DOC2, "Notas", "", T, A, T, A)
        rev2 = _revision(DOC2, REV2, "linea uno\nlinea dos\n", CRLF_BOM_BYTES, "n.txt")
        quotation = Quotation(
            QUO1,
            DOC1,
            CpRange(rev1.id, rev1.text_sha256, CodePoint(2), CodePoint(5)),
            UNICODE_TEXT[2:5],
            "",
            T,
            A,
            T,
            A,
        )  # ends inside "e + accent"
        root = Code(CodeId("88888888-8888-4888-8888-888888888881"), None, "Ra\u00edz", "#a0b1c2", "", True, T, A, T, A)
        child = Code(CodeId("88888888-8888-4888-8888-888888888882"), root.id, "Hijo", None, "", True, T, A, T, A)
        with store.transaction() as tx:
            repo.insert_document(tx, doc1, rev1)
            repo.insert_document(tx, doc2, rev2)
            repo.insert_quotation(tx, quotation)
            repo.insert_code(tx, root)
            repo.insert_code(tx, child)
            repo.insert_coding(tx, Coding(CodingId("99999999-9999-4999-8999-999999999991"), QUO1, root.id, T, A))
            repo.insert_coding(tx, Coding(CodingId("99999999-9999-4999-8999-999999999992"), QUO1, child.id, T, A))
    finally:
        store.close()


@pytest.fixture
def v1_project(created_v1_project: ProjectFactory, lock_for: LockFor) -> Path:
    """A genuine schema-v1 project holding the documents of ``fill_documents`` (disposable, synthetic)."""
    path = created_v1_project("v1.aspicio")
    fill_documents(path, lock_for(path), 1)
    assert read_header(path).user_version == 1
    return path


def fill_groups_and_values(path: Path) -> None:
    """Both groups, both documents in group 1, four attributes and four valid values for document 1."""
    conn = plain(path)
    try:
        insert(conn, "document_group", **group_row(GRP1, "Grupo " + NFC))
        insert(conn, "document_group", **group_row(GRP2, "Grupo " + NFD))  # a different name: exact comparison
        for document in (DOC1, DOC2):
            insert(conn, "document_group_member", **member_row(GRP1, document))
        insert(conn, "document_group_member", **member_row(GRP2, DOC1))  # many-to-many
        insert(conn, "attribute", **attribute_row(ATTR_TEXT, "sector", "text"))
        insert(conn, "attribute", **attribute_row(ATTR_NUMBER, "edad", "number"))
        insert(conn, "attribute", **attribute_row(ATTR_DATE, "fecha", "date"))
        insert(conn, "attribute", **attribute_row(ATTR_BOOL, "activo", "boolean"))
        insert(conn, "document_attribute_value", **value_row(DOC1, ATTR_TEXT, "text", "Sal" + NFD + "n  "))
        insert(conn, "document_attribute_value", **value_row(DOC1, ATTR_NUMBER, "number", "-12.5"))
        insert(conn, "document_attribute_value", **value_row(DOC1, ATTR_DATE, "date", "2024-02-29"))
        insert(conn, "document_attribute_value", **value_row(DOC1, ATTR_BOOL, "boolean", "false"))
    finally:
        conn.close()


@pytest.fixture
def v2_project(created_v2_project: ProjectFactory, lock_for: LockFor) -> Path:
    """A genuine schema-v2 project with documents, groups, attributes and values (all valid)."""
    path = created_v2_project("v2.aspicio")
    fill_documents(path, lock_for(path), 2)
    fill_groups_and_values(path)
    assert read_header(path).user_version == 2
    return path


# --- the frozen step ------------------------------------------------------------------------------------------------


def test_schema_v2_step_is_pinned_and_reproducible() -> None:
    digest = hashlib.sha256("\n".join(schema.SCHEMA_V2_STEP).encode("utf-8")).hexdigest()
    assert digest == SCHEMA_V2_STEP_SHA256
    assert all(not statement.rstrip().endswith(";") for statement in schema.SCHEMA_V2_STEP)  # one statement each
    # the schema built from the statements is the same object-by-object every time (deterministic SQL text)
    assert schema.build_schema(schema.statements_for(2)) == schema.build_schema(
        schema.SCHEMA_V1 + schema.SCHEMA_V2_STEP
    )
    assert schema.statements_for(1) == schema.SCHEMA_V1  # version 1 is unchanged by the step


def test_the_step_adds_exactly_four_tables_and_four_indexes() -> None:
    v1 = {(kind, name) for kind, name, _t, _s in schema.expected_schema(1)}
    v2 = {(kind, name) for kind, name, _t, _s in schema.expected_schema(2)}
    added = v2 - v1
    assert v1 <= v2  # nothing of v1 was removed or renamed
    assert {name for kind, name in added if kind == "table" and not name.startswith("sqlite_autoindex")} == set(
        V2_TABLES
    )
    assert {name for kind, name in added if kind == "index" and not name.startswith("sqlite_autoindex_")} == {
        "document_group_name",
        "document_group_member_by_document",
        "attribute_name",
        "document_attribute_value_by_attribute",
    }
    assert not {name for kind, name in added if kind in {"trigger", "view"}}  # no triggers, no new views
    old = {name: row for kind, name, *row in schema.expected_schema(1)}
    new = {name: row for kind, name, *row in schema.expected_schema(2)}
    assert all(new[name] == row for name, row in old.items())  # every v1 object's SQL is byte-identical in v2


def test_every_v2_table_is_strict_and_every_text_column_has_the_nul_rule() -> None:
    store = open_reference_store()
    try:
        with store.transaction() as tx:
            for statement in schema.statements_for(2):
                tx.execute(statement)
        with store.read() as read:
            strict: dict[Any, Any] = dict(
                read.query("SELECT name, strict FROM pragma_table_list WHERE schema = 'main' AND type = 'table'")
            )
            columns = {
                table: [
                    (name, kind) for _cid, name, kind, *_ in read.query("SELECT * FROM pragma_table_xinfo(?)", (table,))
                ]
                for table in V2_TABLES
            }
    finally:
        store.close()
    assert all(strict[table] == 1 for table in V2_TABLES)
    statements = {s.split()[2]: s for s in schema.SCHEMA_V2_STEP if s.startswith("CREATE TABLE ")}
    assert set(statements) == set(V2_TABLES)
    text_columns = [(table, name) for table, cols in columns.items() for name, kind in cols if kind == "TEXT"]
    assert len(text_columns) == 7 + 4 + 8 + 8  # group, membership, attribute, value
    for table, name in text_columns:
        assert re.search(rf"\n  {name} TEXT[^\n]* CHECK \(instr\({name}, char\(0\)\) = 0", statements[table]), name
    assert {kind for cols in columns.values() for _name, kind in cols} == {"TEXT"}


# --- SQL and Python agree on what a canonical value is --------------------------------------------------------------


class Probe:
    """Inserts one candidate value into the real ``document_attribute_value`` table of a hardened database."""

    def __init__(self) -> None:
        self.conn = hardened_memory()
        insert(self.conn, "author", id=A, display_name="a")
        insert(
            self.conn,
            "document",
            id=DOC1,
            name="d",
            description="",
            created_at=T,
            created_by=A,
            modified_at=T,
            modified_by=A,
        )
        self.ids = {"text": ATTR_TEXT, "number": ATTR_NUMBER, "date": ATTR_DATE, "boolean": ATTR_BOOL}
        for kind, attribute_id in self.ids.items():
            insert(self.conn, "attribute", **attribute_row(attribute_id, f"a_{kind}", kind))
        self.accepted = {kind: 0 for kind in self.ids}
        self.rejected = {kind: 0 for kind in self.ids}
        self.not_representable = 0

    def sql_accepts(self, value_type: str, value: str) -> bool | None:
        """Whether SQLite stores the row; ``None`` when the driver cannot even bind the text (a lone surrogate)."""
        try:
            insert(self.conn, "document_attribute_value", **value_row(DOC1, self.ids[value_type], value_type, value))
        except sqlite3.IntegrityError:
            self.rejected[value_type] += 1
            return False
        except UnicodeEncodeError:
            self.not_representable += 1
            return None
        self.accepted[value_type] += 1
        self.conn.execute("DELETE FROM document_attribute_value")
        return True

    def disagreements(
        self, value_type: str, values: Iterable[str], accepts: Callable[[str, str], bool] = is_canonical
    ) -> list[tuple[str, str, str]]:
        found = []
        for value in values:
            stored = self.sql_accepts(value_type, value)
            if stored is None:
                assert not accepts(value_type, value), (
                    value_type,
                    value,
                )  # unrepresentable text is refused by the domain
                continue
            if stored != accepts(value_type, value):
                found.append((value_type, value, "sql accepts" if stored else "python accepts"))
        return found


def strings(alphabet: str, max_length: int) -> Iterator[str]:
    for length in range(max_length + 1):
        for chars in itertools.product(alphabet, repeat=length):
            yield "".join(chars)


def number_boundaries() -> list[str]:
    digits = "1" * MAX_NUMBER_DIGITS
    return [
        "-0", "0", "0.5", "-0.5", "-0.0", "0.0", "00", "-00", "1.50", "1.5", "10", "100.001", "1.05", "-1", "-", "--1",
        "1-", "1-2", ".5", "-.5", "5.", "1e3", "+1", "007", "\u0663", "\uff11", "1 ", " 1", "1\n", "\n1", "1\r",
        digits, "-" + digits, "1" * (MAX_NUMBER_DIGITS + 1), "-" + "1" * (MAX_NUMBER_DIGITS + 1),
        "0." + "1" * (MAX_NUMBER_DIGITS - 1), "0." + "1" * MAX_NUMBER_DIGITS,
        "1" * 14 + "." + "1" * 14, "1" * 14 + "." + "1" * 15, "9" * MAX_NUMBER_DIGITS,
        "0." + "0" * 26 + "1", "0." + "0" * 27 + "1", "1" + "0" * 27, "1" + "0" * MAX_NUMBER_DIGITS,
        "-0.000001", "0.1.1", "1..1", "0,5", "1_000", "NaN", "Infinity", "",
    ]  # fmt: skip


def date_boundaries() -> list[str]:
    return [
        "2026-1-01", "2026-01-1", "20260101", "2026-W01-1", "2026-01", "2026", "2026-01-01T00:00", "2026-01-01 ",
        " 2026-01-01", "+2026-01-01", "-2026-01-01", "2026/01/01", "0000-01-01", "0000-12-31", "0001-01-01",
        "9999-12-31", "10000-01-01", "2026-01-01\n", "2026-00-01", "2026-13-01", "\u06622026-01-01", "2026-02-29",
        "2024-02-29", "1900-02-29", "2000-02-29", "2100-02-29", "2026-04-31", "2026-06-31", "2026-11-31",
        "2026-12-31", "2026-01-32", "",
    ]  # fmt: skip


def text_boundaries() -> list[str]:
    return [
        "", " ", "\t", "\n", "\r\n", "a", NFC, NFD, "\U0001f468\u200d\U0001f469\u200d\U0001f467", "x" * 999,
        "x" * MAX_TEXT_CODE_POINTS, "x" * (MAX_TEXT_CODE_POINTS + 1), "\U0001f600" * MAX_TEXT_CODE_POINTS,
        "\U0001f600" * (MAX_TEXT_CODE_POINTS + 1), NFD * (MAX_TEXT_CODE_POINTS // 2),
        NFD * (MAX_TEXT_CODE_POINTS // 2 + 1),
        "a\x00b", "\x00", "\ud800", "a\udfffb", "\ufeff", "\ufffe", "\U0010ffff", " " * MAX_TEXT_CODE_POINTS,
        " " * (MAX_TEXT_CODE_POINTS + 1), "\u00a0", "\u2028", "x\x00" + "y" * MAX_TEXT_CODE_POINTS,
    ]  # fmt: skip


@pytest.fixture(scope="module")
def probe() -> Iterator[Probe]:
    instance = Probe()
    yield instance
    instance.conn.close()


def test_sql_and_python_agree_on_numbers(probe: Probe) -> None:
    rng = random.Random(20261109)
    mixed = "0123456789.-+e "
    candidates = itertools.chain(
        number_boundaries(),
        strings("015.-", 6),  # every string of up to six characters over the characters that matter
        strings("019.-+e \n\u0663", 4),
        ("".join(rng.choice(mixed) for _ in range(rng.randint(0, 34))) for _ in range(20000)),
    )
    assert probe.disagreements("number", candidates) == []
    assert probe.accepted["number"] > 2000 and probe.rejected["number"] > 20000  # a non-vacuous comparison


def test_sql_and_python_agree_on_dates(probe: Probe) -> None:
    rng = random.Random(20261110)
    years = (0, 1, 4, 100, 399, 400, 1900, 1999, 2000, 2023, 2024, 2100, 9999)
    candidates = itertools.chain(
        date_boundaries(),
        (f"{y:04d}-{m:02d}-{d:02d}" for y in years for m in range(14) for d in range(33)),  # every month and day
        ("".join(rng.choice("0123456789-") for _ in range(10)) for _ in range(20000)),
        (f"{rng.randint(0, 9999):04d}-{rng.randint(0, 14):02d}-{rng.randint(0, 33):02d}" for _ in range(20000)),
    )
    assert probe.disagreements("date", candidates) == []
    assert probe.accepted["date"] > 2000 and probe.rejected["date"] > 2000


def test_sql_and_python_agree_on_booleans_and_text(probe: Probe) -> None:
    booleans = ["true", "false", "True", "TRUE", "False", "1", "0", "yes", "", "true ", " false", "truee", "false\n"]
    assert probe.disagreements("boolean", booleans) == []
    assert probe.accepted["boolean"] == 2 and probe.rejected["boolean"] == len(booleans) - 2
    assert probe.disagreements("text", text_boundaries()) == []
    assert probe.accepted["text"] >= 15 and probe.rejected["text"] >= 8
    assert probe.not_representable >= 2  # lone surrogates cannot be bound at all; the domain refuses them too


def test_the_comparison_detects_a_disagreement(probe: Probe) -> None:
    """The comparison is not vacuous: a deliberately wrong Python rule (the bare number pattern, which accepts ``-0``)
    is caught on exactly the values where it differs from SQLite."""
    bare = re.compile(r"-?(0|[1-9][0-9]*)(\.[0-9]*[1-9])?")

    def wrong(value_type: str, value: str) -> bool:
        return bare.fullmatch(value) is not None if value_type == "number" else is_canonical(value_type, value)

    found = probe.disagreements("number", ["-0", "0", "-1", "1.50", "1" * 29], accepts=wrong)
    assert ("number", "-0", "python accepts") in found
    assert ("number", "1" * 29, "python accepts") in found  # the digit limit is not in the pattern either
    assert all(value in {"-0", "1" * 29} for _kind, value, _who in found)


# --- the constraints themselves -------------------------------------------------------------------------------------


def expect(conn: sqlite3.Connection, table: str, row: dict[str, Any], message: str) -> None:
    with pytest.raises(sqlite3.IntegrityError, match=message):
        insert(conn, table, **row)


@pytest.fixture
def db() -> Iterator[sqlite3.Connection]:
    """A hardened in-memory v2 schema with an author, two documents and the four attributes."""
    conn = hardened_memory()
    insert(conn, "author", id=A, display_name="a")
    for document in (DOC1, DOC2):
        insert(
            conn, "document", id=document, name=document[:4], description="", created_at=T, created_by=A,
            modified_at=T, modified_by=A,
        )  # fmt: skip
    insert(conn, "attribute", **attribute_row(ATTR_TEXT, "sector", "text"))
    insert(conn, "attribute", **attribute_row(ATTR_NUMBER, "edad", "number"))
    insert(conn, "attribute", **attribute_row(ATTR_DATE, "fecha", "date"))
    insert(conn, "attribute", **attribute_row(ATTR_BOOL, "activo", "boolean"))
    yield conn
    conn.close()


def test_the_composite_foreign_key_binds_a_value_to_its_attributes_type(db: sqlite3.Connection) -> None:
    insert(db, "document_attribute_value", **value_row(DOC1, ATTR_NUMBER, "number", "42"))  # the right type: stored
    # a value that is valid for the type it claims, but not the attribute's type: refused by the foreign key alone
    expect(db, "document_attribute_value", value_row(DOC2, ATTR_NUMBER, "text", "42"), "FOREIGN KEY")
    expect(db, "document_attribute_value", value_row(DOC2, ATTR_TEXT, "number", "42"), "FOREIGN KEY")
    expect(db, "document_attribute_value", value_row(DOC2, ATTR_DATE, "boolean", "true"), "FOREIGN KEY")
    expect(db, "document_attribute_value", value_row(DOC2, MISSING, "text", "x"), "FOREIGN KEY")  # unknown attribute
    expect(
        db, "document_attribute_value", value_row(MISSING, ATTR_TEXT, "text", "x"), "FOREIGN KEY"
    )  # unknown document
    assert db.execute("SELECT count(*) FROM document_attribute_value").fetchone() == (1,)


def test_the_type_of_an_attribute_cannot_change_while_it_has_values(db: sqlite3.Connection) -> None:
    insert(db, "document_attribute_value", **value_row(DOC1, ATTR_TEXT, "text", "12"))
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        db.execute("UPDATE attribute SET value_type = 'number' WHERE id = ?", (ATTR_TEXT,))
    assert db.execute("SELECT value_type FROM attribute WHERE id = ?", (ATTR_TEXT,)).fetchone() == ("text",)
    # Without values the database allows it: refusing a type change is the (later) command's rule as well.
    db.execute("UPDATE attribute SET value_type = 'number' WHERE id = ?", (ATTR_BOOL,))


def test_each_type_rejects_values_of_another_form(db: sqlite3.Connection) -> None:
    for attribute_id, kind, bad in (
        (ATTR_NUMBER, "number", "-0"),
        (ATTR_NUMBER, "number", "1.50"),
        (ATTR_NUMBER, "number", "1" * (MAX_NUMBER_DIGITS + 1)),
        (ATTR_DATE, "date", "2026-02-30"),
        (ATTR_DATE, "date", "0000-01-01"),
        (ATTR_BOOL, "boolean", "True"),
        (ATTR_TEXT, "text", ""),
        (ATTR_TEXT, "text", "x" * (MAX_TEXT_CODE_POINTS + 1)),
        (ATTR_TEXT, "text", "a\x00b"),
    ):
        expect(db, "document_attribute_value", value_row(DOC1, attribute_id, kind, bad), "CHECK constraint")
    assert db.execute("SELECT count(*) FROM document_attribute_value").fetchone() == (0,)


def test_strict_typing_and_invalid_utf8(db: sqlite3.Connection) -> None:
    expect(db, "document_attribute_value", value_row(DOC1, ATTR_TEXT, "text", b"A"), "cannot store BLOB value")  # type: ignore[arg-type]
    expect(db, "document_group", group_row(GRP1, b"name"), "cannot store BLOB value")  # type: ignore[arg-type]
    # SQLite does not validate UTF-8 (the integrity checker does, see below): the bytes are stored as given.
    db.execute(
        "INSERT INTO document_group (id, name, description, created_at, created_by, modified_at, modified_by)"
        " VALUES (?, CAST(x'ff' AS TEXT), '', ?, ?, ?, ?)",
        (GRP1, T, A, T, A),
    )
    assert db.execute("SELECT CAST(name AS BLOB) FROM document_group").fetchone() == (b"\xff",)


def test_names_are_unique_by_exact_text(db: sqlite3.Connection) -> None:
    insert(db, "document_group", **group_row(GRP1, "Grupo " + NFC))
    insert(db, "document_group", **group_row(GRP2, "Grupo " + NFD))  # NFC and NFD are different names
    insert(db, "document_group", **group_row("66666666-6666-4666-8666-666666666663", "grupo " + NFC))  # and so is case
    expect(db, "document_group", group_row("66666666-6666-4666-8666-666666666664", "Grupo " + NFC), "UNIQUE")
    expect(db, "document_group", group_row("66666666-6666-4666-8666-666666666665", ""), "CHECK constraint")
    expect(db, "attribute", attribute_row("77777777-7777-4777-8777-777777777775", "sector", "number"), "UNIQUE")
    insert(db, "attribute", **attribute_row("77777777-7777-4777-8777-777777777775", "Sector", "number"))
    insert(db, "attribute", **attribute_row("77777777-7777-4777-8777-777777777776", "sec" + NFC, "text"))
    insert(db, "attribute", **attribute_row("77777777-7777-4777-8777-777777777777", "sec" + NFD, "text"))
    expect(db, "attribute", attribute_row("77777777-7777-4777-8777-777777777778", "x", "float"), "CHECK constraint")
    expect(db, "attribute", attribute_row("not-a-uuid", "y", "text"), "CHECK constraint")


def test_one_value_per_document_and_attribute_and_one_membership(db: sqlite3.Connection) -> None:
    insert(db, "document_attribute_value", **value_row(DOC1, ATTR_TEXT, "text", "a"))
    expect(db, "document_attribute_value", value_row(DOC1, ATTR_TEXT, "text", "b"), "UNIQUE")
    insert(db, "document_attribute_value", **value_row(DOC2, ATTR_TEXT, "text", "a"))  # another document: fine
    insert(db, "document_group", **group_row(GRP1, "g1"))
    insert(db, "document_group", **group_row(GRP2, "g2"))
    insert(db, "document_group_member", **member_row(GRP1, DOC1))
    expect(db, "document_group_member", member_row(GRP1, DOC1), "UNIQUE")
    insert(db, "document_group_member", **member_row(GRP2, DOC1))  # a document may be in several groups
    expect(db, "document_group_member", member_row(GRP1, MISSING), "FOREIGN KEY")
    expect(db, "document_group_member", member_row(MISSING, DOC1), "FOREIGN KEY")


def test_delete_actions(db: sqlite3.Connection) -> None:
    insert(db, "document_group", **group_row(GRP1, "g1"))
    insert(db, "document_group_member", **member_row(GRP1, DOC1))
    insert(db, "document_attribute_value", **value_row(DOC1, ATTR_TEXT, "text", "a"))
    # a document that still has memberships or values cannot be deleted (RESTRICT); nothing is removed silently
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        db.execute("DELETE FROM document WHERE id = ?", (DOC1,))
    # deleting a group removes its memberships and leaves the documents; deleting an attribute removes its values
    db.execute("DELETE FROM document_group WHERE id = ?", (GRP1,))
    assert db.execute("SELECT count(*) FROM document_group_member").fetchone() == (0,)
    db.execute("DELETE FROM attribute WHERE id = ?", (ATTR_TEXT,))
    assert db.execute("SELECT count(*) FROM document_attribute_value").fetchone() == (0,)
    assert db.execute("SELECT count(*) FROM document").fetchone() == (2,)
    db.execute("DELETE FROM document WHERE id = ?", (DOC1,))  # now nothing blocks it
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):  # an author with written rows is never deleted
        db.execute("DELETE FROM author WHERE id = ?", (A,))


def test_the_constraints_work_through_the_production_store(created_project: ProjectFactory, lock_for: LockFor) -> None:
    """The hardened connection (``trusted_schema`` OFF, defensive, no triggers) creates and uses every constraint."""
    path = created_project()
    store = open_project(path, lock=lock_for(path))
    try:
        with store.transaction() as tx:
            tx.execute(
                "INSERT INTO document (id, name, description, created_at, created_by, modified_at, modified_by)"
                " VALUES (?, 'd', '', ?, ?, ?, ?)",
                (DOC1, T, A, T, A),
            )
            tx.execute(
                "INSERT INTO attribute (id, name, value_type, description, created_at, created_by, modified_at,"
                " modified_by) VALUES (?, 'edad', 'number', '', ?, ?, ?, ?)",
                (ATTR_NUMBER, T, A, T, A),
            )
        with pytest.raises(AppError) as refused, store.transaction() as tx:
            tx.execute(
                "INSERT INTO document_attribute_value (document_id, attribute_id, value_type, value, created_at,"
                " created_by, modified_at, modified_by) VALUES (?, ?, 'number', '-0', ?, ?, ?, ?)",
                (DOC1, ATTR_NUMBER, T, A, T, A),
            )
        assert refused.value.code is ErrorCode.CONSTRAINT_VIOLATION
        assert "-0" not in f"{refused.value} {dict(refused.value.detail)!r}"  # errors never carry the value
    finally:
        store.close()


# --- fresh v2 and migrated v2 ---------------------------------------------------------------------------------------


def test_fresh_v2_and_migrated_v2_are_the_same_schema(
    v1_project: Path, created_project: ProjectFactory, lock_for: LockFor
) -> None:
    fresh = created_project("fresco.aspicio")
    result = migrate_project(v1_project, lock=lock_for(v1_project))
    assert result == MigrationResult(1, 3, ("document_groups_attributes", "memos"))  # (backup does not compare)
    migrated_rows = schema_rows(v1_project)
    assert migrated_rows == schema_rows(fresh)  # every object, SQL text included
    assert tuple(migrated_rows) == schema.expected_schema(3)
    assert identity(v1_project) == identity(fresh)
    assert read_header(v1_project).user_version == read_header(fresh).user_version == 3
    for table in V2_TABLES:  # the migrated project's new tables start empty, like a fresh one
        assert table_rows(v1_project, table) == table_rows(fresh, table) == []


def test_migration_preserves_every_v1_row_byte_for_byte(v1_project: Path, lock_for: LockFor) -> None:
    before = {table: table_rows(v1_project, table) for table in V1_TABLES}
    originals = [row[3] for row in before["source_revision"]]
    assert CRLF_BOM_BYTES in originals and all(isinstance(original, bytes) for original in originals)
    result = migrate_project(v1_project, lock=lock_for(v1_project))
    assert (result.from_version, result.to_version, result.steps) == (1, 3, ("document_groups_attributes", "memos"))
    after = {table: table_rows(v1_project, table) for table in V1_TABLES}
    assert after == before  # documents, revisions (original bytes, text, hashes), quotations, codings, authors, codes
    store = open_project(v1_project, lock=lock_for(v1_project))
    try:
        with store.read() as read:
            revisions = [repo.get_current_revision(read, d.id) for d in repo.list_documents(read)]
            quotations = repo.list_quotations(read, DOC1)
    finally:
        store.close()
    assert [r.original_bytes for r in revisions if r is not None] == originals
    assert [(int(q.anchor.start), int(q.anchor.end), q.text_snapshot) for q in quotations] == [
        (2, 5, UNICODE_TEXT[2:5])
    ]


def test_migration_takes_a_verified_v1_backup_and_leaves_a_sound_v2_project(
    v1_project: Path, lock_for: LockFor
) -> None:
    source_digest = file_digest(v1_project)
    result = migrate_project(v1_project, lock=lock_for(v1_project))
    assert result.backup is not None
    assert result.backup.purpose is BackupPurpose.MIGRATION and result.backup.schema_version == 1
    assert result.backup.application_check is ApplicationCheck.NOT_RUN  # v1 is no longer the current version
    (entry,) = inspect_backups(v1_project, lock=lock_for(v1_project)).backups
    assert entry.status == "recorded" and entry.record is not None
    backup_path = Path(f"{v1_project}.backups") / entry.record.file_name
    assert "-migration-v1-" in backup_path.name
    assert file_digest(backup_path) == result.backup.sha256  # the backup is the verified copy of the v1 project
    conn = plain(f"file:{backup_path.as_posix()}?mode=ro", uri=True)  # a v1 file: v1 schema, version 1
    try:
        assert conn.execute("PRAGMA user_version").fetchone() == (1,)
        assert tuple(conn.execute("SELECT type, name, tbl_name, sql FROM sqlite_schema ORDER BY name")) == (
            schema.expected_schema(1)
        )
    finally:
        conn.close()
    assert file_digest(v1_project) != source_digest  # the project itself changed
    report = run_check(v1_project, lock_for, check_full)
    assert report.complete and report.is_clean and Check.ATTRIBUTE_VALUES in report.checks
    open_project(v1_project, lock=lock_for(v1_project)).close()  # ordinary opening now succeeds


def test_a_second_migration_is_a_no_op(v1_project: Path, lock_for: LockFor) -> None:
    migrate_project(v1_project, lock=lock_for(v1_project))
    state = folder_state(v1_project)
    backups = sorted(p.name for p in Path(f"{v1_project}.backups").iterdir())
    assert migrate_project(v1_project, lock=lock_for(v1_project)) == MigrationResult(3, 3, ())
    assert folder_state(v1_project) == state  # no write
    assert sorted(p.name for p in Path(f"{v1_project}.backups").iterdir()) == backups  # and no new backup


def test_migration_selects_the_checker_of_the_source_version(
    v1_project: Path, lock_for: LockFor, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[int] = []
    real = migrations._check_source

    def spy(store: Any, registry: Any, version: int) -> None:
        seen.append(version)
        real(store, registry, version)

    monkeypatch.setattr(migrations, "_check_source", spy)
    migrate_project(v1_project, lock=lock_for(v1_project))
    assert seen == [1]  # a v1 source is judged by check_full_v1
    assert dict(migrations.PRODUCTION_MIGRATIONS.source_checks) == {
        1: check_full_v1,
        2: check_full_v2,
        3: integrity.check_full_v3,
    }


def test_ordinary_opening_still_refuses_a_v1_project_and_changes_nothing(v1_project: Path, lock_for: LockFor) -> None:
    state = folder_state(v1_project)
    with pytest.raises(UnsupportedContent) as caught:
        open_project(v1_project, lock=lock_for(v1_project))
    assert caught.value.code is ErrorCode.MIGRATION_REQUIRED and caught.value.detail == {"found": 1, "current": 3}
    assert folder_state(v1_project) == state
    lock_for(v1_project).release()  # the session takes the project lock itself
    # the same through the application's session: a refusal, never a migration
    outcome = ProjectSession.open(v1_project)
    assert isinstance(outcome, SessionRefused)
    assert outcome.refusal.kind is RefusalKind.MIGRATION_REQUIRED and outcome.refusal.code == "MIGRATION_REQUIRED"
    assert folder_state(v1_project) == state and read_header(v1_project).user_version == 1
    assert not Path(f"{v1_project}.backups").exists()  # not even a backup: refusing writes nothing


# --- refusals and failures leave the source untouched ---------------------------------------------------------------


def test_invalid_v1_data_refuses_the_migration_without_modifying_the_source(
    v1_project: Path, lock_for: LockFor
) -> None:
    conn = plain(v1_project)
    try:
        conn.execute("UPDATE source_revision SET original_sha256 = ?", ("0" * 64,))  # a digest that does not match
    finally:
        conn.close()
    before = file_digest(v1_project)
    with pytest.raises(IntegrityError) as caught:
        migrate_project(v1_project, lock=lock_for(v1_project))
    assert caught.value.code is ErrorCode.MIGRATION_PRECONDITION_FAILED
    assert caught.value.detail["reason"] == "application_violations"
    assert file_digest(v1_project) == before and read_header(v1_project).user_version == 1
    assert tuple(schema_rows(v1_project)) == schema.expected_schema(1)
    assert (
        len(inspect_backups(v1_project, lock=lock_for(v1_project)).backups) == 1
    )  # the backup is taken first and kept


def test_a_backup_failure_refuses_the_migration_without_modifying_the_source(
    v1_project: Path, lock_for: LockFor
) -> None:
    Path(f"{v1_project}.backups").write_bytes(b"not a folder")  # the backup folder cannot be created
    before = file_digest(v1_project)
    with pytest.raises(AppError) as caught:
        migrate_project(v1_project, lock=lock_for(v1_project))
    assert isinstance(caught.value, StorageError | IntegrityError) and caught.value.code is not ErrorCode.INTERNAL
    assert file_digest(v1_project) == before and read_header(v1_project).user_version == 1
    assert tuple(schema_rows(v1_project)) == schema.expected_schema(1)


def test_a_fault_inside_the_migration_step_rolls_back(
    v1_project: Path, lock_for: LockFor, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_execute = WriteTransaction.execute

    def failing(self: WriteTransaction, sql: str, parameters: tuple[Any, ...] = ()) -> int:
        if sql.startswith("CREATE TABLE attribute "):
            raise RuntimeError("fallo en el paso")
        return real_execute(self, sql, parameters)

    before = file_digest(v1_project)
    monkeypatch.setattr(WriteTransaction, "execute", failing)
    with pytest.raises(RuntimeError):
        migrate_project(v1_project, lock=lock_for(v1_project))
    monkeypatch.undo()
    assert file_digest(v1_project) == before  # the document_group tables created before the fault were rolled back
    assert read_header(v1_project).user_version == 1 and tuple(schema_rows(v1_project)) == schema.expected_schema(1)
    assert not Path(f"{v1_project}-journal").exists()
    assert migrate_project(v1_project, lock=lock_for(v1_project)).to_version == 3  # and a later run succeeds


@pytest.mark.parametrize("claimed", [4, 99])
def test_a_future_version_is_refused(v1_project: Path, lock_for: LockFor, claimed: int) -> None:
    conn = plain(v1_project)
    try:
        conn.execute(f"PRAGMA user_version = {claimed}")
    finally:
        conn.close()
    before = file_digest(v1_project)
    with pytest.raises(UnsupportedContent) as caught:
        migrate_project(v1_project, lock=lock_for(v1_project))
    assert caught.value.code is ErrorCode.FUTURE_SCHEMA_VERSION
    assert file_digest(v1_project) == before


def test_a_version_number_that_does_not_match_the_schema_is_refused(
    v1_project: Path, created_project: ProjectFactory, lock_for: LockFor
) -> None:
    conn = plain(v1_project)
    try:
        conn.execute("PRAGMA user_version = 2")  # claims v2, holds the v1 schema
    finally:
        conn.close()
    with pytest.raises(IntegrityError) as claims_v2:
        migrate_project(v1_project, lock=lock_for(v1_project))
    assert claims_v2.value.code is ErrorCode.SCHEMA_MISMATCH
    fresh = created_project("fresco.aspicio")
    conn = plain(fresh)
    try:
        conn.execute("PRAGMA user_version = 1")  # claims v1, holds the v2 schema
    finally:
        conn.close()
    with pytest.raises(IntegrityError) as claims_v1:
        migrate_project(fresh, lock=lock_for(fresh))
    assert claims_v1.value.code is ErrorCode.SCHEMA_MISMATCH


# --- version-specific integrity -------------------------------------------------------------------------------------


def test_a_fresh_and_a_populated_v2_project_are_clean(
    created_v2_project: ProjectFactory, v2_project: Path, lock_for: LockFor
) -> None:
    for path in (created_v2_project("vacio.aspicio"), v2_project):
        fast_v2 = run_check(path, lock_for, lambda s: integrity._run(s, "fast", skip_open_checks=False, version=2))
        full_v2 = run_check(path, lock_for, check_full_v2)
        assert fast_v2.is_clean and fast_v2.complete and Check.ATTRIBUTE_VALUES not in fast_v2.checks
        assert full_v2.is_clean and full_v2.complete and full_v2.checks[-1] is Check.ATTRIBUTE_VALUES
        assert full_v2.is_sound and not full_v2.needs_review


def test_the_v1_and_v2_checkers_refuse_each_others_files(v1_project: Path, v2_project: Path, lock_for: LockFor) -> None:
    on_v1 = run_check(v1_project, lock_for, check_full_v1)
    assert on_v1.is_clean and Check.ATTRIBUTE_VALUES not in on_v1.checks  # the historic v1 behaviour
    for report in (
        run_check(v1_project, lock_for, check_full),  # follows the current version (v3): not a v3 schema
        run_check(v1_project, lock_for, check_fast),
        run_check(v1_project, lock_for, check_full_v2),
        run_check(v2_project, lock_for, check_full_v1),  # pinned to v1: a v2 file has extra tables
    ):
        assert [(v.code, v.severity) for v in report.violations] == [
            (ViolationCode.SCHEMA_MISMATCH, Severity.CORRUPTION)
        ]
        assert not report.complete and report.checks == (Check.SCHEMA,)


DAMAGE: dict[str, tuple[str, str, tuple[Any, ...]]] = {
    # name: (attribute whose value is damaged, UPDATE statement, its parameters)
    "number_not_canonical": (
        ATTR_NUMBER,
        "UPDATE document_attribute_value SET value = '1.50' WHERE attribute_id = ?",
        (),
    ),
    "negative_zero": (ATTR_NUMBER, "UPDATE document_attribute_value SET value = '-0' WHERE attribute_id = ?", ()),
    "too_many_digits": (
        ATTR_NUMBER,
        "UPDATE document_attribute_value SET value = ? WHERE attribute_id = ?",
        ("1" * (MAX_NUMBER_DIGITS + 1),),
    ),
    "impossible_date": (
        ATTR_DATE,
        "UPDATE document_attribute_value SET value = '2026-02-30' WHERE attribute_id = ?",
        (),
    ),
    "year_zero": (ATTR_DATE, "UPDATE document_attribute_value SET value = '0000-01-01' WHERE attribute_id = ?", ()),
    "boolean_spelling": (ATTR_BOOL, "UPDATE document_attribute_value SET value = 'TRUE' WHERE attribute_id = ?", ()),
    "text_too_long": (
        ATTR_TEXT,
        "UPDATE document_attribute_value SET value = ? WHERE attribute_id = ?",
        ("x" * (MAX_TEXT_CODE_POINTS + 1),),
    ),
}


@pytest.mark.parametrize("name", list(DAMAGE))
def test_a_value_that_is_not_canonical_is_reported_in_the_full_v2_check_only(
    v2_project: Path, lock_for: LockFor, name: str
) -> None:
    attribute, statement, parameters = DAMAGE[name]
    conn = plain(v2_project, foreign_keys=False)
    try:
        conn.execute("PRAGMA ignore_check_constraints = ON")  # lets the row break the CHECK, as an outside tool could
        if parameters:
            conn.execute(
                statement.replace("WHERE attribute_id = ?", "WHERE attribute_id = ?"), (*parameters, attribute)
            )
        else:
            conn.execute(statement, (attribute,))
    finally:
        conn.close()
    full = run_check(v2_project, lock_for, check_full_v2)
    assert triples(full) == {
        ("ATTRIBUTE_VALUE_INVALID", "document_attribute_value", DOC1, attribute),
        ("STORED_VALUE_CONSTRAINT", "document_attribute_value", None, None),  # the same row breaks the CHECK too
    }
    assert not full.is_sound and full.complete
    fast_v2 = run_check(v2_project, lock_for, lambda s: integrity._run(s, "fast", skip_open_checks=False, version=2))
    assert ViolationCode.ATTRIBUTE_VALUE_INVALID not in {v.code for v in fast_v2.violations}  # no content scan in fast


def test_association_foreign_keys_are_reported_without_sql_errors(v2_project: Path, lock_for: LockFor) -> None:
    conn = plain(v2_project, foreign_keys=False)  # foreign keys OFF: lets rows reference what is missing
    try:
        conn.execute("DELETE FROM attribute WHERE id = ?", (ATTR_DATE,))  # its value now dangles
        conn.execute("DELETE FROM document_group WHERE id = ?", (GRP2,))  # its membership now dangles
        conn.execute("UPDATE document_attribute_value SET value_type = 'text' WHERE attribute_id = ?", (ATTR_NUMBER,))
        insert(conn, "document_group_member", **member_row(GRP1, MISSING))  # a membership of an unknown document
    finally:
        conn.close()
    for check in (lambda s: integrity._run(s, "fast", skip_open_checks=False, version=2), check_full_v2):
        report = run_check(v2_project, lock_for, check)
        assert triples(report) == {
            ("FOREIGN_KEY_BROKEN", "document_attribute_value", DOC1, ATTR_DATE),  # attribute gone
            ("FOREIGN_KEY_BROKEN", "document_attribute_value", DOC1, ATTR_NUMBER),  # type no longer the attribute's
            ("FOREIGN_KEY_BROKEN", "document_group_member", DOC1, GRP2),  # group gone
            ("FOREIGN_KEY_BROKEN", "document_group_member", MISSING, GRP1),  # document gone
        }
        assert all(v.severity is Severity.CORRUPTION for v in report.violations)
        assert report.total(ViolationCode.FOREIGN_KEY_BROKEN) == 4 and report.complete


def test_text_in_the_new_tables_must_be_strict_utf8_without_nul(v2_project: Path, lock_for: LockFor) -> None:
    conn = plain(v2_project, foreign_keys=False)
    try:
        conn.execute("UPDATE document_group SET name = CAST(x'ff' AS TEXT) WHERE id = ?", (GRP1,))
        conn.execute("UPDATE attribute SET name = CAST(x'c328' AS TEXT) WHERE id = ?", (ATTR_BOOL,))
        conn.execute(
            "UPDATE document_attribute_value SET value = CAST(x'e28228' AS TEXT) WHERE attribute_id = ?", (ATTR_TEXT,)
        )
    finally:
        conn.close()
    full = run_check(v2_project, lock_for, check_full_v2)
    assert triples(full) == {
        ("TEXT_NOT_UTF8", "document_group", GRP1, None),
        ("TEXT_NOT_UTF8", "attribute", ATTR_BOOL, None),
        ("TEXT_NOT_UTF8", "document_attribute_value", DOC1, None),  # reported once; not also "invalid value"
    }
    assert run_check(
        v2_project, lock_for, lambda s: integrity._run(s, "fast", skip_open_checks=False, version=2)
    ).is_clean  # the fast check reads no text
    conn = plain(v2_project, foreign_keys=False)
    try:
        conn.execute("PRAGMA ignore_check_constraints = ON")
        conn.execute("UPDATE attribute SET description = 'a' || char(0) || 'b' WHERE id = ?", (ATTR_TEXT,))
    finally:
        conn.close()
    nul = run_check(v2_project, lock_for, check_full_v2)
    assert ("TEXT_CONTAINS_NUL", "attribute", ATTR_TEXT, None) in triples(nul)
    assert ViolationCode.STORED_VALUE_CONSTRAINT in {v.code for v in nul.violations}


def test_v1_invariants_still_hold_in_a_v2_file(v2_project: Path, lock_for: LockFor) -> None:
    conn = plain(v2_project, foreign_keys=False)
    try:
        conn.execute("UPDATE code SET parent_id = '88888888-8888-4888-8888-888888888882' WHERE parent_id IS NULL")
        conn.execute("UPDATE source_revision SET original_filename = 'C:/carpeta/x.txt' WHERE id = ?", (REV2,))
    finally:
        conn.close()
    found = triples(run_check(v2_project, lock_for, check_full_v2))
    assert ("CODE_CYCLE", "code", "88888888-8888-4888-8888-888888888881", None) in found
    assert ("FILENAME_NOT_BARE", "source_revision", REV2, None) in found


def test_unicode_names_and_values_are_kept_exactly(v2_project: Path) -> None:
    conn = plain(v2_project)
    try:
        names = {row[0] for row in conn.execute("SELECT CAST(name AS BLOB) FROM document_group")}
    finally:
        conn.close()
    assert names == {("Grupo " + NFC).encode(), ("Grupo " + NFD).encode()}  # both stored, exactly as given
    value = table_rows(v2_project, "document_attribute_value")[0]
    assert value[3] == "Sal" + NFD + "n  "  # no normalization, no trimming of the two trailing spaces


def test_reports_hold_no_values_or_names(v2_project: Path, lock_for: LockFor) -> None:
    conn = plain(v2_project, foreign_keys=False)
    try:
        conn.execute("PRAGMA ignore_check_constraints = ON")
        conn.execute(
            "UPDATE document_attribute_value SET value = 'VALOR-SECRETO 1.50' WHERE attribute_id = ?", (ATTR_NUMBER,)
        )
    finally:
        conn.close()
    report = run_check(v2_project, lock_for, check_full_v2)
    assert any(v.code is ViolationCode.ATTRIBUTE_VALUE_INVALID for v in report.violations)
    rendered = repr(report) + str(report)
    for secret in ("VALOR-SECRETO", "1.50", "Grupo", "sector", "edad"):
        assert secret not in rendered


def test_versions_without_checks_are_still_refused() -> None:
    assert set(integrity._TEXT_COLUMNS_BY_VERSION) == {1, 2, 3}
    for version in (0, 4, -1, True, 2.0, "2", None):
        with pytest.raises(ValueError):
            integrity._text_columns(version)  # type: ignore[arg-type]


def test_fresh_v2_creation_uses_the_complete_production_schema(created_project: ProjectFactory) -> None:
    path = created_project()
    assert tuple(schema_rows(path)) == schema.expected_schema(V_BASE)
    assert read_header(path).user_version == V_BASE
    shutil.copyfile(path, path.with_name("copia.aspicio"))  # (a closed project may be copied; same bytes)
    assert file_digest(path) == file_digest(path.with_name("copia.aspicio"))


def test_the_repository_keeps_working_on_a_migrated_project(v1_project: Path, lock_for: LockFor) -> None:
    """The repository keeps working on a migrated project (new rows in v1 tables) and its checks stay clean."""
    migrate_project(v1_project, lock=lock_for(v1_project))
    store = open_project(v1_project, lock=lock_for(v1_project))
    try:
        with store.transaction() as tx:
            repo.insert_code(
                tx, Code(CodeId("88888888-8888-4888-8888-888888888883"), None, "Nuevo", None, "", True, T, A, T, A)
            )
    finally:
        store.close()
    assert run_check(v1_project, lock_for, check_full).is_clean


# --- manual recovery of the v1 project from its migration backup (no restore UI exists) -------------------------------


def test_the_documented_manual_recovery_of_the_v1_project_works(
    v1_project: Path, lock_for: LockFor, tmp_path: Path
) -> None:
    """The procedure of DATA_MODEL section 5, followed on disposable synthetic data: close the application, find the
    ``-migration-v1-`` backup and its manifest, check its SHA-256, COPY it (never move or overwrite) to a new project
    name, and use the copy. The migrated project and the backup are left exactly as they were."""
    before = {table: table_rows(v1_project, table) for table in V1_TABLES}
    migrate_project(v1_project, lock=lock_for(v1_project))
    folder = Path(f"{v1_project}.backups")
    (artifact,) = sorted(folder.glob("*-migration-v1-*.aqda-backup"))
    manifest_path = artifact.with_name(artifact.name + ".json")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["file_name"] == artifact.name and manifest["purpose"] == "migration"
    assert manifest["schema_version"] == 1 and manifest["size"] == artifact.stat().st_size
    assert manifest["sha256"] == file_digest(artifact)  # the stored digest is the digest of the actual backup bytes
    migrated_digest, artifact_digest = file_digest(v1_project), file_digest(artifact)
    recovered = tmp_path / "Proyecto-formato1.aspicio"
    shutil.copyfile(artifact, recovered)  # a copy: the backup stays where it is
    assert file_digest(recovered) == manifest["sha256"]
    assert file_digest(v1_project) == migrated_digest and file_digest(artifact) == artifact_digest  # untouched
    # the copy is a genuine, readable v1 project (the artifact is directly usable: no unpacking, no extension needed)
    header = read_header(recovered)
    assert (header.application_id, header.user_version, header.is_wal) == (APPLICATION_ID, 1, False)
    store = open_existing(recovered, lock=lock_for(recovered), max_user_version=1)
    try:
        report = check_full_v1(store)
        with store.read() as read:
            revisions = [repo.get_current_revision(read, d.id) for d in repo.list_documents(read)]
    finally:
        store.close()
    assert report.complete and report.is_clean
    assert [r.original_bytes for r in revisions if r is not None] == [row[3] for row in before["source_revision"]]
    assert {table: table_rows(recovered, table) for table in V1_TABLES} == before  # every record as it was
    # this build does not open it as is: it asks for the migration again, and then the copy migrates like the original
    with pytest.raises(UnsupportedContent) as refused_open:
        open_project(recovered, lock=lock_for(recovered))
    assert refused_open.value.code is ErrorCode.MIGRATION_REQUIRED
    assert migrate_project(recovered, lock=lock_for(recovered)).to_version == 3
    assert {table: table_rows(recovered, table) for table in V1_TABLES} == before
    assert file_digest(v1_project) == migrated_digest and file_digest(artifact) == artifact_digest
