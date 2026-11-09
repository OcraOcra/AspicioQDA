"""Schema v1 (DATA_MODEL §2.1): constraints enforced by SQLite itself, run through the production connection policy.

Rows are written with raw SQL inside ``ProjectStore.transaction()`` (the repository arrives in Step 3.4). Every
rejected row must fail with the SQLite constraint named in the test, and the transaction must leave nothing behind.
"""

import hashlib
import re
import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from aspicioqda.domain.errors import ErrorCode, InternalError, ValidationError
from aspicioqda.storage.connection import PROJECT_POLICY, ProjectStore, configure_connection, open_reference_store
from aspicioqda.storage.schema import CURRENT_SCHEMA_VERSION, SCHEMA_V1, expected_schema, statements_for
from aspicioqda.storage.transaction import SqlValue
from aspicioqda.text.canonical import canonicalize
from aspicioqda.text.hashing import sha256_bytes, sha256_text
from aspicioqda.text.limits import TextLimits

#: SHA-256 of "\n".join(SCHEMA_V1). Changing it means changing a released schema: write a migration instead.
SCHEMA_V1_SHA256 = "0e646b30867422bedcd8fb08a43d57bd61ad5617c4b73b1c7e5b3c9c85dfe508"

AUTHOR = "0b4f6c1e-2d3a-4b5c-8d9e-0f1a2b3c4d5e"  # created with the project (conftest)
DOC = "1c5a7d2f-3e4b-4c6d-9e0f-1a2b3c4d5e6f"
REV = "2d6b8e3a-4f5c-4d7e-af10-2b3c4d5e6f70"
QUO = "3e7c9f4b-5a6d-4e8f-b021-3c4d5e6f7081"
CODE = "4f8d0a5c-6b7e-4f90-8132-4d5e6f708192"
CODE2 = "4f8d0a5c-6b7e-4f90-8132-4d5e6f708193"
CODING = "5a9e1b6d-7c8f-4a01-9243-5e6f708192a3"
TS = "2026-11-04T09:15:00.250Z"
# NFD accent, bicycle (astral), ZWJ family, flag, skin tone, line and paragraph separators, interior U+FEFF, NBSP,
# TAB, noncharacters, private use (BMP and plane 15) and the last valid code point.
UNICODE_TEXT = (
    "Jose\N{COMBINING ACUTE ACCENT} \U0001f6b2 \U0001f468\N{ZERO WIDTH JOINER}\U0001f469\N{ZERO WIDTH JOINER}\U0001f467"
    " \U0001f1e8\U0001f1f7 \U0001f44b\U0001f3fd\N{LINE SEPARATOR}\N{PARAGRAPH SEPARATOR}"
    "a\U0000feffb\N{NO-BREAK SPACE}\t\U0000ffff\U0000fdd0\U0000e000\U000f0000\U0010ffff fin"
)
TEXT_SHA = sha256_text(UNICODE_TEXT)

SQLITE_CONSTRAINT_DATATYPE = 3091  # STRICT type mismatch

type Row = dict[str, SqlValue]


def revision_row(**changes: SqlValue) -> Row:
    row: Row = {
        "id": REV,
        "document_id": DOC,
        "seq": 1,
        "original_bytes": b"\x00\xff\xfe raw \x00",
        "original_sha256": sha256_bytes(b"\x00\xff\xfe raw \x00"),
        "original_filename": "entrevista.txt",
        "source_format": "txt",
        "extractor_version": None,
        "encoding": "utf-8",
        "had_bom": 0,
        "eol_style": "none",
        "text": UNICODE_TEXT,
        "text_sha256": TEXT_SHA,
        "cp_length": len(UNICODE_TEXT),
        "nfc_stable": 0,
        "created_at": TS,
    }
    row.update(changes)
    return row


def audit(*, modified: bool = True) -> Row:
    row: Row = {"created_at": TS, "created_by": AUTHOR}
    if modified:
        row |= {"modified_at": TS, "modified_by": AUTHOR}
    return row


def document_row(**changes: SqlValue) -> Row:
    return {"id": DOC, "name": "Entrevista 1", "description": "", **audit(), **changes}


def quotation_row(**changes: SqlValue) -> Row:
    row: Row = {
        "id": QUO,
        "document_id": DOC,
        "revision_id": REV,
        "revision_text_sha256": TEXT_SHA,
        "anchor_kind": "text",
        "start_cp": 0,
        "end_cp": 5,
        "text_snapshot": UNICODE_TEXT[0:5],
        "comment": "",
        **audit(),
    }
    row.update(changes)
    return row


def code_row(**changes: SqlValue) -> Row:
    row: Row = {
        "id": CODE,
        "parent_id": None,
        "name": "Familia",
        "color": "#a0b1c2",
        "description": "",
        "is_codable": 1,
        **audit(),
    }
    row.update(changes)
    return row


def coding_row(**changes: SqlValue) -> Row:
    return {"id": CODING, "quotation_id": QUO, "code_id": CODE, **audit(modified=False), **changes}


def insert(store: ProjectStore, table: str, row: Row) -> None:
    columns = ", ".join(row)
    marks = ", ".join("?" * len(row))
    with store.transaction() as tx:
        tx.execute(f"INSERT INTO {table} ({columns}) VALUES ({marks})", tuple(row.values()))


def rejected(store: ProjectStore, table: str, row: Row) -> str:
    """Insert ``row`` expecting a constraint failure; return the SQLite extended error name."""
    with pytest.raises(ValidationError) as caught:
        insert(store, table, row)
    assert caught.value.code is ErrorCode.CONSTRAINT_VIOLATION
    name = caught.value.detail["sqlite_error"]
    assert isinstance(name, str)
    if caught.value.detail["sqlite_code"] == SQLITE_CONSTRAINT_DATATYPE:
        # Python's sqlite3 (3.14 and 3.15) has no name for this SQLite 3.37+ code and reports "unknown";
        # the code is exact.
        return "SQLITE_CONSTRAINT_DATATYPE"
    return name


def count(store: ProjectStore, table: str) -> int:
    with store.read() as read:
        value = read.query(f"SELECT count(*) FROM {table}")[0][0]
    assert isinstance(value, int)
    return value


@pytest.fixture
def populated(v1_store: ProjectStore) -> Iterator[ProjectStore]:
    """A project with one document, revision, quotation, two codes and one coding."""
    insert(v1_store, "document", document_row())
    insert(v1_store, "source_revision", revision_row())
    insert(v1_store, "quotation", quotation_row())
    insert(v1_store, "code", code_row())
    insert(v1_store, "code", code_row(id=CODE2, name="Trabajo"))
    insert(v1_store, "coding", coding_row())
    yield v1_store


# --- the frozen schema ----------------------------------------------------------------------------------------------


def test_schema_v1_is_frozen() -> None:
    assert hashlib.sha256("\n".join(SCHEMA_V1).encode("utf-8")).hexdigest() == SCHEMA_V1_SHA256
    assert statements_for(1) == SCHEMA_V1
    assert all(not statement.rstrip().endswith(";") for statement in SCHEMA_V1)  # one statement each


@pytest.mark.parametrize("version", [0, CURRENT_SCHEMA_VERSION + 1, -1, True])
def test_unknown_versions_have_no_statements(version: int) -> None:
    with pytest.raises(ValueError, match="unknown schema version"):
        statements_for(version)


def test_schema_objects(v1_store: ProjectStore) -> None:
    objects = {(kind, name) for kind, name, _table, _sql in expected_schema(1)}
    tables = {"author", "project_info", "document", "source_revision", "quotation", "code", "coding"}
    indexes = {
        "code_sibling_name",
        "code_by_parent",
        "quotation_by_revision",
        "quotation_by_document",
        "coding_by_code",
    }
    assert {name for kind, name in objects if kind == "table"} == tables
    assert {name for kind, name in objects if kind == "index" and not name.startswith("sqlite_autoindex_")} == indexes
    assert {name for kind, name in objects if kind == "view"} == {"current_revision"}
    assert not {name for kind, name in objects if kind == "trigger"}
    # The store is a project at the current schema: the v1 tables plus those of every later schema version.
    current = {name for kind, name, _table, _sql in expected_schema(CURRENT_SCHEMA_VERSION) if kind == "table"}
    assert tables <= current
    with v1_store.read() as read:
        strict = read.query("SELECT name, strict FROM pragma_table_list WHERE schema = 'main' AND type = 'table'")
    assert {name: flag for name, flag in strict if not name.startswith("sqlite_")} == dict.fromkeys(current, 1)


def test_every_text_column_has_the_nul_rule() -> None:
    """Static half of the U+0000 rule: each TEXT column's CHECK starts with instr(column, char(0)) = 0."""
    store = open_reference_store()
    try:
        with store.transaction() as tx:
            for statement in SCHEMA_V1:
                tx.execute(statement)
        with store.read() as read:
            tables = [row[0] for row in read.query("SELECT name FROM sqlite_schema WHERE type = 'table'")]
            columns = [
                (table, name, kind)
                for table in tables
                for _cid, name, kind, *_ in read.query("SELECT * FROM pragma_table_xinfo(?)", (table,))
            ]
    finally:
        store.close()
    text_columns = [(table, name) for table, name, kind in columns if kind == "TEXT"]
    assert len(text_columns) == 52
    statements = {s.split()[2]: s for s in SCHEMA_V1 if s.startswith("CREATE TABLE ")}
    for table, name in text_columns:
        assert re.search(rf"\n  {name} TEXT[^\n]* CHECK \(instr\({name}, char\(0\)\) = 0", statements[table]), name
    assert {kind for _t, _n, kind in columns} == {"TEXT", "INTEGER", "BLOB"}


# --- U+0000 -------------------------------------------------------------------------------------------------------


def test_sqlite_text_functions_stop_at_nul(v1_store: ProjectStore) -> None:
    """The premise of the U+0000 rule, on the shipped SQLite."""
    with v1_store.read() as read:
        rows = read.query(
            "SELECT length(?1), instr(?1, char(0)), ?2 GLOB '#[0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f]'",
            ("ab\x00cd", "#a0b1c2\x00Z"),
        )
    assert rows == [(2, 3, 1)]


def test_without_the_nul_rule_these_values_would_be_stored(tmp_path: Path) -> None:
    """Regression: the same schema minus the U+0000 rule accepts values hidden behind a NUL."""
    weakened = [re.sub(r"instr\((\w+), char\(0\)\) = 0", "1", statement) for statement in SCHEMA_V1]
    conn = sqlite3.connect(tmp_path / "debil.sqlite", autocommit=True)
    try:
        configure_connection(conn, PROJECT_POLICY, new_file=True)
        for statement in weakened:
            conn.execute(statement)
        conn.execute("INSERT INTO author VALUES (?, 'x')", (AUTHOR + "\x00 oculto",))
        conn.execute("INSERT INTO author VALUES (?, 'y')", (AUTHOR,))
        row = revision_row(text="ab\x00cd", cp_length=2, text_sha256="a" * 64 + "\x00Z")
        conn.execute(
            "INSERT INTO document (id, name, created_at, created_by, modified_at, modified_by)"
            " VALUES (?, 'd', ?, ?, ?, ?)",
            (DOC, TS, AUTHOR, TS, AUTHOR),
        )
        conn.execute(
            f"INSERT INTO source_revision ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", tuple(row.values())
        )
        assert conn.execute("SELECT count(*) FROM source_revision").fetchone() == (1,)
    finally:
        conn.close()


def test_nul_is_rejected_in_every_text_column(populated: ProjectStore) -> None:
    """Dynamic half: a valid new row with U+0000 and more text appended to one TEXT column fails its CHECK."""
    new: dict[str, Row] = {
        "author": {"id": "0b4f6c1e-2d3a-4b5c-8d9e-0f1a2b3c4d5f", "display_name": "Otra persona"},
        "project_info": {
            "id": "6b0f2c7e-8d9a-4b12-a354-6f708192a3b5",
            "name": "Otro",
            "description": "",
            **audit(),
        },
        "document": document_row(id="1c5a7d2f-3e4b-4c6d-9e0f-1a2b3c4d5e60"),
        "source_revision": revision_row(
            id="2d6b8e3a-4f5c-4d7e-af10-2b3c4d5e6f71", seq=2, source_format="docx", extractor_version="docx/1"
        ),
        "quotation": quotation_row(id="3e7c9f4b-5a6d-4e8f-b021-3c4d5e6f7082"),
        "code": code_row(id="4f8d0a5c-6b7e-4f90-8132-4d5e6f708194", parent_id=CODE, name="Hijo"),
        "coding": coding_row(id="5a9e1b6d-7c8f-4a01-9243-5e6f708192a4", code_id=CODE2),
    }
    checked = 0
    for table, row in new.items():
        with populated.read() as read:
            types = {name: kind for _cid, name, kind, *_ in read.query("SELECT * FROM pragma_table_xinfo(?)", (table,))}
        for column, kind in types.items():
            if kind != "TEXT":
                continue
            value = row[column]
            assert isinstance(value, str), (table, column)
            assert rejected(populated, table, {**row, column: value + "\x00 oculto"}) == "SQLITE_CONSTRAINT_CHECK", (
                table,
                column,
            )
            checked += 1
        if table == "project_info":  # the singleton: the template itself only fails on uniqueness
            assert rejected(populated, table, row) == "SQLITE_CONSTRAINT_UNIQUE"
        else:
            insert(populated, table, row)  # the template is valid without the NUL
    assert checked == 52


@pytest.mark.parametrize(
    ("label", "text", "cp_length"),
    [
        ("NUL inside, full code-point length", "ab\x00cd", 5),
        ("NUL inside, length of the prefix before NUL", "ab\x00cd", 2),
        ("leading NUL, cp_length 0", "\x00abc", 0),
        ("only NUL, cp_length 0", "\x00", 0),
        ("NUL at the end, prefix length", "abc\x00", 3),
    ],
)
def test_revision_text_with_nul_is_rejected(v1_store: ProjectStore, label: str, text: str, cp_length: int) -> None:
    insert(v1_store, "document", document_row())
    row = revision_row(text=text, cp_length=cp_length, text_sha256=sha256_text(text))
    assert rejected(v1_store, "source_revision", row) == "SQLITE_CONSTRAINT_CHECK", label
    assert count(v1_store, "source_revision") == 0


@pytest.mark.parametrize(
    ("snapshot", "start", "end"),
    [("Jo\x00se", 0, 2), ("\x00J", 0, 1), ("Jose\N{COMBINING ACUTE ACCENT}\x00", 0, 5)],
)
def test_snapshot_with_nul_and_misleading_length_is_rejected(
    populated: ProjectStore, snapshot: str, start: int, end: int
) -> None:
    row = quotation_row(id="3e7c9f4b-5a6d-4e8f-b021-3c4d5e6f7082", start_cp=start, end_cp=end, text_snapshot=snapshot)
    assert rejected(populated, "quotation", row) == "SQLITE_CONSTRAINT_CHECK"
    assert count(populated, "quotation") == 1


def test_valid_unicode_is_stored_and_read_back_exactly(populated: ProjectStore) -> None:
    with populated.read() as read:
        rows = read.query(
            "SELECT text, cp_length, length(text), original_bytes, text_snapshot FROM source_revision"
            " JOIN quotation ON quotation.revision_id = source_revision.id"
        )
    assert rows == [(UNICODE_TEXT, len(UNICODE_TEXT), len(UNICODE_TEXT), b"\x00\xff\xfe raw \x00", UNICODE_TEXT[0:5])]
    nfd_name = "Familia\N{COMBINING ACUTE ACCENT}"
    insert(populated, "code", code_row(id="4f8d0a5c-6b7e-4f90-8132-4d5e6f708195", name=nfd_name, color=None))
    with populated.read() as read:
        assert read.query("SELECT name FROM code WHERE color IS NULL") == [(nfd_name,)]


# --- formats ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_id",
    [
        "0B4F6C1E-2D3A-4B5C-8D9E-0F1A2B3C4D5F",
        "{0b4f6c1e-2d3a-4b5c-8d9e-0f1a2b3c4d5f}",
        "0b4f6c1e2d3a4b5c8d9e0f1a2b3c4d5f",
        "0b4f6c1e-2d3a-4b5c-8d9e-0f1a2b3c4d5",
        "0b4f6c1e-2d3a-4b5c-8d9e-0f1a2b3c4d5ff",
        " 0b4f6c1e-2d3a-4b5c-8d9e-0f1a2b3c4d5f",
        "urn:uuid:0b4f6c1e-2d3a-4b5c-8d9e-0f1a2b3c4d5f",
        "0b4f6c1e-2d3a-4b5c-8d9e-0f1a2b3c4d5g",
        "",
    ],
)
def test_invalid_ids_are_rejected(v1_store: ProjectStore, bad_id: str) -> None:
    assert rejected(v1_store, "author", {"id": bad_id, "display_name": "x"}) == "SQLITE_CONSTRAINT_CHECK"


@pytest.mark.parametrize(
    "good_id",
    [
        "0b4f6c1e-2d3a-1b5c-8d9e-0f1a2b3c4d5f",  # version 1
        "01890a5d-ac96-774b-bcce-b302099a8057",  # version 7
        "00000000-0000-0000-0000-000000000000",  # nil
    ],
)
def test_ids_of_any_version_are_accepted(v1_store: ProjectStore, good_id: str) -> None:
    insert(v1_store, "author", {"id": good_id, "display_name": "x"})


@pytest.mark.parametrize(
    "bad",
    [
        "2026-11-04T09:15:00Z",
        "2026-11-04 09:15:00.250Z",
        "2026-02-30T00:00:00.000Z",
        "2027-02-29T00:00:00.000Z",
        "2026-11-04T24:00:00.000Z",
        "2026-11-04T09:60:00.000Z",
        "2026-11-04T09:15:00.250+00:00",
        "2026-13-01T00:00:00.000Z",
        "2026-11-04T09:15:00.250z",
        "2026-11-04T09:15:00.250Z ",
        "1762247700",
    ],
)
def test_invalid_timestamps_are_rejected(v1_store: ProjectStore, bad: str) -> None:
    assert rejected(v1_store, "document", document_row(created_at=bad)) == "SQLITE_CONSTRAINT_CHECK"
    assert rejected(v1_store, "document", document_row(modified_at=bad)) == "SQLITE_CONSTRAINT_CHECK"


@pytest.mark.parametrize("good", ["2028-02-29T23:59:59.999Z", "2026-01-01T00:00:00.000Z"])
def test_valid_timestamps_are_accepted(v1_store: ProjectStore, good: str) -> None:
    insert(v1_store, "document", document_row(created_at=good, modified_at=good))


@pytest.mark.parametrize("bad", ["A" * 64, "a" * 63, "a" * 65, "g" * 64, "a" * 63 + " ", ""])
def test_invalid_digests_are_rejected(v1_store: ProjectStore, bad: str) -> None:
    insert(v1_store, "document", document_row())
    assert rejected(v1_store, "source_revision", revision_row(original_sha256=bad)) == "SQLITE_CONSTRAINT_CHECK"
    assert rejected(v1_store, "source_revision", revision_row(text_sha256=bad)) == "SQLITE_CONSTRAINT_CHECK"


@pytest.mark.parametrize(
    ("changes", "error"),
    [
        ({"had_bom": 2}, "SQLITE_CONSTRAINT_CHECK"),
        ({"nfc_stable": -1}, "SQLITE_CONSTRAINT_CHECK"),
        ({"seq": 0}, "SQLITE_CONSTRAINT_CHECK"),
        ({"seq": "uno"}, "SQLITE_CONSTRAINT_DATATYPE"),
        ({"cp_length": -1}, "SQLITE_CONSTRAINT_CHECK"),
        ({"cp_length": len(UNICODE_TEXT) + 1}, "SQLITE_CONSTRAINT_CHECK"),
        ({"cp_length": len(UNICODE_TEXT.encode("utf-16-le")) // 2}, "SQLITE_CONSTRAINT_CHECK"),  # UTF-16 length
        ({"source_format": "pdf"}, "SQLITE_CONSTRAINT_CHECK"),
        ({"source_format": "TXT"}, "SQLITE_CONSTRAINT_CHECK"),
        ({"source_format": "docx"}, "SQLITE_CONSTRAINT_CHECK"),  # DOCX needs an extractor version
        ({"extractor_version": "docx/1"}, "SQLITE_CONSTRAINT_CHECK"),  # text formats have none
        ({"eol_style": "crlf"}, "SQLITE_CONSTRAINT_CHECK"),
        ({"original_filename": ""}, "SQLITE_CONSTRAINT_CHECK"),
        ({"encoding": ""}, "SQLITE_CONSTRAINT_CHECK"),
        ({"original_bytes": "texto"}, "SQLITE_CONSTRAINT_DATATYPE"),
        ({"text": b"bytes"}, "SQLITE_CONSTRAINT_DATATYPE"),
        ({"original_bytes": None}, "SQLITE_CONSTRAINT_NOTNULL"),
        ({"document_id": "1c5a7d2f-3e4b-4c6d-9e0f-1a2b3c4d5e60"}, "SQLITE_CONSTRAINT_FOREIGNKEY"),
    ],
)
def test_invalid_revisions_are_rejected(v1_store: ProjectStore, changes: Row, error: str) -> None:
    insert(v1_store, "document", document_row())
    assert rejected(v1_store, "source_revision", revision_row(**changes)) == error


def test_docx_revision_and_empty_text_are_accepted(v1_store: ProjectStore) -> None:
    insert(v1_store, "document", document_row())
    insert(v1_store, "source_revision", revision_row(source_format="docx", extractor_version="docx-extractor/1"))
    insert(
        v1_store,
        "source_revision",
        revision_row(
            id="2d6b8e3a-4f5c-4d7e-af10-2b3c4d5e6f71", seq=2, text="", cp_length=0, text_sha256=sha256_text("")
        ),
    )
    assert rejected(v1_store, "source_revision", revision_row(id="2d6b8e3a-4f5c-4d7e-af10-2b3c4d5e6f72", seq=2)) == (
        "SQLITE_CONSTRAINT_UNIQUE"
    )
    with v1_store.read() as read:
        assert read.query("SELECT id, seq FROM current_revision") == [("2d6b8e3a-4f5c-4d7e-af10-2b3c4d5e6f71", 2)]


@pytest.mark.parametrize("bad", ["#ABCDEF", "#abcde", "abcdef1", "#abcdeg", "#abcdef0", "red", ""])
def test_invalid_colours_are_rejected(v1_store: ProjectStore, bad: str) -> None:
    assert rejected(v1_store, "code", code_row(color=bad)) == "SQLITE_CONSTRAINT_CHECK"


# --- quotations -------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("changes", "error"),
    [
        ({"start_cp": 3, "end_cp": 3, "text_snapshot": ""}, "SQLITE_CONSTRAINT_CHECK"),
        ({"start_cp": 4, "end_cp": 3, "text_snapshot": ""}, "SQLITE_CONSTRAINT_CHECK"),
        ({"start_cp": -1, "end_cp": 4, "text_snapshot": "x" * 5}, "SQLITE_CONSTRAINT_CHECK"),
        ({"text_snapshot": UNICODE_TEXT[0:4]}, "SQLITE_CONSTRAINT_CHECK"),
        ({"anchor_kind": "pdf"}, "SQLITE_CONSTRAINT_CHECK"),
        ({"start_cp": 0.5}, "SQLITE_CONSTRAINT_DATATYPE"),
        ({"revision_text_sha256": "b" * 64}, "SQLITE_CONSTRAINT_FOREIGNKEY"),  # stale or wrong text hash
        ({"document_id": "1c5a7d2f-3e4b-4c6d-9e0f-1a2b3c4d5e60"}, "SQLITE_CONSTRAINT_FOREIGNKEY"),
        ({"revision_id": "2d6b8e3a-4f5c-4d7e-af10-2b3c4d5e6f79"}, "SQLITE_CONSTRAINT_FOREIGNKEY"),
        ({"created_by": "0b4f6c1e-2d3a-4b5c-8d9e-0f1a2b3c4d50"}, "SQLITE_CONSTRAINT_FOREIGNKEY"),
    ],
)
def test_invalid_quotations_are_rejected(populated: ProjectStore, changes: Row, error: str) -> None:
    row = quotation_row(id="3e7c9f4b-5a6d-4e8f-b021-3c4d5e6f7082", **changes)
    assert rejected(populated, "quotation", row) == error
    assert count(populated, "quotation") == 1


def test_wrong_document_for_the_revision_is_rejected(populated: ProjectStore) -> None:
    other = "1c5a7d2f-3e4b-4c6d-9e0f-1a2b3c4d5e60"
    insert(populated, "document", document_row(id=other))
    row = quotation_row(id="3e7c9f4b-5a6d-4e8f-b021-3c4d5e6f7082", document_id=other)
    assert rejected(populated, "quotation", row) == "SQLITE_CONSTRAINT_FOREIGNKEY"


def test_ranges_that_split_grapheme_clusters_are_stored_exactly(v1_store: ProjectStore) -> None:
    """F12 S1 (65-69) ends inside "e + U+0301", S2 (93-94) inside a ZWJ family; S3 (99-118) splits nothing."""
    raw = (
        Path(__file__).resolve().parents[2] / "docs/research-baseline/harness/fixtures/F12_Interview_Q_graphemes.raw"
    ).read_bytes()
    canonical = canonicalize(raw, TextLimits(max_input_bytes=4096, max_code_points=4096))
    insert(v1_store, "document", document_row())
    insert(
        v1_store,
        "source_revision",
        revision_row(
            original_bytes=raw,
            original_sha256=canonical.original_sha256,
            text=canonical.text,
            text_sha256=canonical.text_sha256,
            cp_length=canonical.cp_length,
            had_bom=int(canonical.had_bom),
            eol_style=canonical.eol_style,
            nfc_stable=int(canonical.nfc_stable),
        ),
    )
    ranges = [(65, 69), (93, 94), (99, 118)]
    for number, (start, end) in enumerate(ranges):
        insert(
            v1_store,
            "quotation",
            quotation_row(
                id=f"3e7c9f4b-5a6d-4e8f-b021-3c4d5e6f708{number}",
                revision_text_sha256=canonical.text_sha256,
                start_cp=start,
                end_cp=end,
                text_snapshot=canonical.text[start:end],
            ),
        )
    with v1_store.read() as read:
        rows = read.query(
            "SELECT q.start_cp, q.end_cp, q.text_snapshot, substr(r.text, q.start_cp + 1, q.end_cp - q.start_cp)"
            " FROM quotation q JOIN source_revision r ON r.id = q.revision_id ORDER BY q.start_cp"
        )
    assert rows == [(s, e, canonical.text[s:e], canonical.text[s:e]) for s, e in ranges]
    assert rows[0][2].endswith("e") and canonical.text[69] == "\N{COMBINING ACUTE ACCENT}"


# --- codes, codings, project row ----------------------------------------------------------------------------------


def test_code_hierarchy_rules(populated: ProjectStore) -> None:
    assert rejected(populated, "code", code_row(id=CODE, name="otro")) == "SQLITE_CONSTRAINT_PRIMARYKEY"
    self_parent = code_row(id="4f8d0a5c-6b7e-4f90-8132-4d5e6f708196", parent_id="4f8d0a5c-6b7e-4f90-8132-4d5e6f708196")
    assert rejected(populated, "code", self_parent) == "SQLITE_CONSTRAINT_CHECK"
    unknown_parent = code_row(
        id="4f8d0a5c-6b7e-4f90-8132-4d5e6f708196", parent_id="4f8d0a5c-6b7e-4f90-8132-4d5e6f708199"
    )
    assert rejected(populated, "code", unknown_parent) == "SQLITE_CONSTRAINT_FOREIGNKEY"
    sibling = code_row(id="4f8d0a5c-6b7e-4f90-8132-4d5e6f708196", name="Familia")  # same name at the root
    assert rejected(populated, "code", sibling) == "SQLITE_CONSTRAINT_UNIQUE"
    insert(populated, "code", code_row(id="4f8d0a5c-6b7e-4f90-8132-4d5e6f708196", parent_id=CODE2, name="Familia"))
    nfd = code_row(id="4f8d0a5c-6b7e-4f90-8132-4d5e6f708197", name="Familia\N{COMBINING ACUTE ACCENT}")
    insert(populated, "code", nfd)  # exact comparison: a different code-point sequence is a different name
    assert rejected(populated, "code", code_row(id="4f8d0a5c-6b7e-4f90-8132-4d5e6f708198", is_codable=2)) == (
        "SQLITE_CONSTRAINT_CHECK"
    )


def test_duplicate_coding_is_rejected(populated: ProjectStore) -> None:
    assert rejected(populated, "coding", coding_row(id="5a9e1b6d-7c8f-4a01-9243-5e6f708192a4")) == (
        "SQLITE_CONSTRAINT_UNIQUE"
    )
    unknown = coding_row(id="5a9e1b6d-7c8f-4a01-9243-5e6f708192a4", code_id="4f8d0a5c-6b7e-4f90-8132-4d5e6f708199")
    assert rejected(populated, "coding", unknown) == "SQLITE_CONSTRAINT_FOREIGNKEY"


@pytest.mark.parametrize(
    ("statement", "parameters"),
    [
        ("DELETE FROM code WHERE id = ?", (CODE,)),  # has a coding
        ("DELETE FROM source_revision WHERE id = ?", (REV,)),  # has a quotation
        ("DELETE FROM document WHERE id = ?", (DOC,)),  # has a revision
        ("DELETE FROM author WHERE id = ?", (AUTHOR,)),  # attributed everywhere
        ("UPDATE code SET parent_id = ? WHERE id = ?", ("4f8d0a5c-6b7e-4f90-8132-4d5e6f708199", CODE)),
    ],
)
def test_restrict_actions_keep_the_data(populated: ProjectStore, statement: str, parameters: tuple[str, ...]) -> None:
    with pytest.raises(ValidationError) as caught, populated.transaction() as tx:
        tx.execute(statement, parameters)
    assert caught.value.code is ErrorCode.CONSTRAINT_VIOLATION
    assert [count(populated, t) for t in ("author", "document", "source_revision", "quotation", "code", "coding")] == [
        1,
        1,
        1,
        1,
        2,
        1,
    ]


def test_deleting_a_quotation_cascades_only_to_its_codings(populated: ProjectStore) -> None:
    with populated.transaction() as tx:
        assert tx.execute("DELETE FROM quotation WHERE id = ?", (QUO,)) == 1
    assert [count(populated, t) for t in ("quotation", "coding", "code", "source_revision")] == [0, 0, 2, 1]


def test_project_info_is_a_singleton(v1_store: ProjectStore) -> None:
    second = {"id": "6b0f2c7e-8d9a-4b12-a354-6f708192a3b5", "name": "Otro", "description": "", **audit()}
    assert rejected(v1_store, "project_info", second) == "SQLITE_CONSTRAINT_UNIQUE"
    assert rejected(v1_store, "project_info", {**second, "singleton": 2}) == "SQLITE_CONSTRAINT_CHECK"
    assert rejected(v1_store, "project_info", {**second, "name": ""}) == "SQLITE_CONSTRAINT_CHECK"
    assert count(v1_store, "project_info") == 1


# --- the reference database -----------------------------------------------------------------------------------------


def test_reference_store_uses_the_project_switches() -> None:
    store = open_reference_store()
    try:
        assert store.header is None
        with store.read() as read:
            rows = read.query(
                "SELECT (SELECT * FROM pragma_journal_mode), (SELECT * FROM pragma_foreign_keys),"
                " (SELECT * FROM pragma_trusted_schema), (SELECT * FROM pragma_encoding)"
            )
        assert rows == [("memory", 1, 0, "UTF-8")]
    finally:
        store.close()


def test_in_memory_readback_is_only_for_the_reference_database() -> None:
    conn = sqlite3.connect(":memory:", autocommit=True)
    try:
        with pytest.raises(InternalError) as caught:
            configure_connection(conn, PROJECT_POLICY, new_file=True)
        assert caught.value.detail == {"setting": "journal_mode"}
    finally:
        conn.close()
