"""Schema v1 (DATA_MODEL §2, ADR-004) and schema verification.

``SCHEMA_V1`` is the frozen list of statements that creates a version-1 project. It is executed one statement at a
time inside the single creation transaction of ``storage.project_file`` (never with ``executescript``). Creating a
project (version 0 to 1) is not a migration; the production migration chain (`storage.migrations`) is empty in M1.

Conventions every table follows:

- every table is ``STRICT``;
- every TEXT column rejects U+0000 with ``instr(column, char(0)) = 0``. SQLite's ``length()``, ``GLOB`` and
  ``strftime()`` stop at the first U+0000, so without this check a value could pass a length or format check by
  hiding extra characters after a NUL;
- ids are lowercase canonical UUID text of any version (ADR-006); timestamps are UTC, millisecond precision, ``Z``;
  digests are lowercase hexadecimal SHA-256.

``SCHEMA_V1`` must never change once released: a test pins its SHA-256. A later schema is a numbered migration.
"""

from collections.abc import Sequence
from functools import cache
from typing import Final

from aspicioqda.domain.errors import ErrorCode, IntegrityError
from aspicioqda.storage.connection import open_reference_store
from aspicioqda.storage.transaction import ReadTransaction, WriteTransaction

#: The schema version this build creates and opens (``PRAGMA user_version``).
CURRENT_SCHEMA_VERSION: Final = 1

_HEX: Final = "[0-9a-f]"
_DIGIT: Final = "[0-9]"
_UUID_PATTERN: Final = "-".join(_HEX * n for n in (8, 4, 4, 4, 12))
_TS_PATTERN: Final = f"{_DIGIT * 4}-{_DIGIT * 2}-{_DIGIT * 2}T[0-2]{_DIGIT}:[0-5]{_DIGIT}:[0-5]{_DIGIT}.{_DIGIT * 3}Z"


def _no_nul(column: str) -> str:
    return f"instr({column}, char(0)) = 0"


def _uuid(column: str) -> str:
    return f"{column} GLOB '{_UUID_PATTERN}'"


def _timestamp(column: str) -> str:
    # The GLOB fixes the shape; strftime() round-tripping to the same text rejects impossible dates (February 30).
    return (
        f"{column} GLOB '{_TS_PATTERN}' AND substr({column}, 12, 2) < '24'"
        f" AND strftime('%Y-%m-%dT%H:%M:%fZ', {column}) IS {column}"
    )


def _sha256(column: str) -> str:
    return f"length({column}) = 64 AND {column} NOT GLOB '*[^0-9a-f]*'"


def _text(column: str, *checks: str, null: bool = False, extra: str = "") -> str:
    """A TEXT column whose CHECK always starts with the U+0000 rule, followed by ``checks``."""
    condition = " AND ".join((_no_nul(column), *(f"({check})" for check in checks)))
    not_null = "" if null else " NOT NULL"
    suffix = f" {extra}" if extra else ""
    return f"{column} TEXT{not_null}{suffix} CHECK ({condition})"


def _table(name: str, *items: str) -> str:
    body = ",\n  ".join(items)
    return f"CREATE TABLE {name} (\n  {body}\n) STRICT"


def _audit(*, modified: bool = True) -> tuple[str, ...]:
    columns = [
        _text("created_at", _timestamp("created_at")),
        _text("created_by", extra="REFERENCES author(id) ON DELETE RESTRICT"),
    ]
    if modified:
        columns += [
            _text("modified_at", _timestamp("modified_at")),
            _text("modified_by", extra="REFERENCES author(id) ON DELETE RESTRICT"),
        ]
    return tuple(columns)


def _non_empty(column: str) -> str:
    return _text(column, f"length({column}) >= 1")


def _description(column: str) -> str:
    return _text(column, extra="DEFAULT ''")


SCHEMA_V1: Final[tuple[str, ...]] = (
    _table(
        "author",
        _text("id", _uuid("id"), extra="PRIMARY KEY"),
        _non_empty("display_name"),
    ),
    _table(
        "project_info",
        _text("id", _uuid("id"), extra="PRIMARY KEY"),
        "singleton INTEGER NOT NULL DEFAULT 1 UNIQUE CHECK (singleton = 1)",
        _non_empty("name"),
        _description("description"),
        *_audit(),
    ),
    _table(
        "document",
        _text("id", _uuid("id"), extra="PRIMARY KEY"),
        _non_empty("name"),
        _description("description"),
        *_audit(),
    ),
    _table(
        "source_revision",
        _text("id", _uuid("id"), extra="PRIMARY KEY"),
        _text("document_id", extra="REFERENCES document(id) ON DELETE RESTRICT"),
        "seq INTEGER NOT NULL CHECK (seq >= 1)",
        "original_bytes BLOB NOT NULL",
        _text("original_sha256", _sha256("original_sha256")),
        _non_empty("original_filename"),
        _text("source_format", "source_format IN ('txt', 'md', 'docx')"),
        _text("extractor_version", null=True),
        _non_empty("encoding"),
        "had_bom INTEGER NOT NULL CHECK (had_bom IN (0, 1))",
        _text("eol_style", "eol_style IN ('LF', 'CRLF', 'CR', 'mixed', 'none')"),
        _text("text"),
        _text("text_sha256", _sha256("text_sha256")),
        "cp_length INTEGER NOT NULL CHECK (cp_length >= 0)",
        "nfc_stable INTEGER NOT NULL CHECK (nfc_stable IN (0, 1))",
        _text("created_at", _timestamp("created_at")),
        "CHECK (length(text) = cp_length)",
        "CHECK ((source_format = 'docx') = (extractor_version IS NOT NULL))",
        "UNIQUE (document_id, seq)",
        "UNIQUE (id, document_id, text_sha256)",
    ),
    _table(
        "quotation",
        _text("id", _uuid("id"), extra="PRIMARY KEY"),
        _text("document_id"),
        _text("revision_id"),
        _text("revision_text_sha256"),
        _text("anchor_kind", "anchor_kind = 'text'", extra="DEFAULT 'text'"),
        "start_cp INTEGER NOT NULL CHECK (start_cp >= 0)",
        "end_cp INTEGER NOT NULL CHECK (end_cp > start_cp)",
        _text("text_snapshot", "length(text_snapshot) = end_cp - start_cp"),
        _description("comment"),
        *_audit(),
        "FOREIGN KEY (revision_id, document_id, revision_text_sha256)\n"
        "    REFERENCES source_revision (id, document_id, text_sha256) ON DELETE RESTRICT",
    ),
    _table(
        "code",
        _text("id", _uuid("id"), extra="PRIMARY KEY"),
        _text(
            "parent_id",
            "parent_id IS NULL OR parent_id <> id",
            null=True,
            extra="REFERENCES code(id) ON DELETE RESTRICT",
        ),
        _non_empty("name"),
        _text("color", f"color IS NULL OR color GLOB '#{_HEX * 6}'", null=True),
        _description("description"),
        "is_codable INTEGER NOT NULL DEFAULT 1 CHECK (is_codable IN (0, 1))",
        *_audit(),
    ),
    _table(
        "coding",
        _text("id", _uuid("id"), extra="PRIMARY KEY"),
        _text("quotation_id", extra="REFERENCES quotation(id) ON DELETE CASCADE"),
        _text("code_id", extra="REFERENCES code(id) ON DELETE RESTRICT"),
        *_audit(modified=False),
        "UNIQUE (quotation_id, code_id)",
    ),
    "CREATE UNIQUE INDEX code_sibling_name ON code (COALESCE(parent_id, ''), name)",
    "CREATE INDEX code_by_parent ON code (parent_id)",
    "CREATE INDEX quotation_by_revision ON quotation (revision_id, document_id, revision_text_sha256)",
    "CREATE INDEX quotation_by_document ON quotation (document_id, start_cp, end_cp)",
    "CREATE INDEX coding_by_code ON coding (code_id)",
    "CREATE VIEW current_revision AS\n"
    "  SELECT r.* FROM source_revision r\n"
    "  WHERE r.seq = (SELECT MAX(s.seq) FROM source_revision s WHERE s.document_id = r.document_id)",
)

# Tables SQLite itself creates when an external tool runs ANALYZE. They only hold query-planner statistics.
_TOLERATED: Final = frozenset({"sqlite_stat1", "sqlite_stat2", "sqlite_stat3", "sqlite_stat4"})

type SchemaObject = tuple[str, str, str, str | None]  # (type, name, tbl_name, sql)

_SCHEMA_QUERY: Final = "SELECT type, name, tbl_name, sql FROM sqlite_schema ORDER BY name"


def statements_for(version: int) -> tuple[str, ...]:
    """Every statement that builds production schema ``version`` from an empty database, in order.

    ``SCHEMA_V1`` followed by the production migrations up to ``version`` (``storage.migrations``; empty in M1), so
    a fresh build and a migrated project are compared against the same statements.
    """
    from aspicioqda.storage.migrations import PRODUCTION_MIGRATIONS  # migrations imports this module

    if type(version) is not int or not 1 <= version <= CURRENT_SCHEMA_VERSION:
        raise ValueError("unknown schema version")
    return PRODUCTION_MIGRATIONS.statements_for(version)


def expected_schema(version: int) -> tuple[SchemaObject, ...]:
    """The exact ``sqlite_schema`` rows of production schema ``version``."""
    return build_schema(statements_for(version))


@cache
def build_schema(statements: tuple[str, ...]) -> tuple[SchemaObject, ...]:
    """The exact ``sqlite_schema`` rows that ``statements`` produce, built in a private in-memory database.

    Building the reference with SQLite itself (same switches as a project connection) means fresh creation, migration
    and the verification on open can never disagree about how SQLite stores the statements or names automatic indexes.
    """
    store = open_reference_store()
    try:
        with store.transaction() as tx:
            for statement in statements:
                tx.execute(statement)
        with store.read() as read:
            return _schema_rows(read.query(_SCHEMA_QUERY))
    finally:
        store.close()


def _schema_rows(rows: Sequence[tuple[object, ...]]) -> tuple[SchemaObject, ...]:
    result: list[SchemaObject] = []
    for kind, name, table, sql in rows:
        if not (isinstance(kind, str) and isinstance(name, str) and isinstance(table, str)):
            raise IntegrityError(ErrorCode.SCHEMA_MISMATCH, detail={"reason": "malformed_schema_row"})
        if sql is not None and not isinstance(sql, str):
            raise IntegrityError(ErrorCode.SCHEMA_MISMATCH, detail={"reason": "malformed_schema_row"})
        result.append((kind, name, table, sql))
    return tuple(result)


def schema_differences(read: ReadTransaction, version: int) -> tuple[int, int, int]:
    """Counts of (missing, unexpected, changed) schema objects compared with schema ``version``.

    Only SQLite's own statistics tables (created by ANALYZE) are tolerated. Names are compared, never reported.
    """
    return compare_schema(read, expected_schema(version))


def compare_schema(q: ReadTransaction | WriteTransaction, reference: tuple[SchemaObject, ...]) -> tuple[int, int, int]:
    """Counts of (missing, unexpected, changed) objects of the open database compared with ``reference``."""
    expected = {row[1]: row for row in reference}
    actual = {row[1]: row for row in _schema_rows(q.query(_SCHEMA_QUERY))}
    for name in _TOLERATED:
        row = actual.get(name)
        if row is not None and row[0] == "table" and name not in expected:
            del actual[name]
    missing = len(expected.keys() - actual.keys())
    unexpected = len(actual.keys() - expected.keys())
    changed = sum(1 for name in expected.keys() & actual.keys() if expected[name] != actual[name])
    return missing, unexpected, changed


def verify_schema(read: ReadTransaction, version: int) -> None:
    """Refuse a database whose schema is not exactly schema ``version``.

    Every table, index, view and trigger must equal the reference, statement text included; only SQLite's own
    statistics tables (created by ANALYZE) are tolerated. The error reports counts only: object names in a foreign
    file are arbitrary text and never reach an error message.
    """
    missing, unexpected, changed = schema_differences(read, version)
    if missing or unexpected or changed:
        raise IntegrityError(
            ErrorCode.SCHEMA_MISMATCH,
            detail={"missing": missing, "unexpected": unexpected, "changed": changed},
        )
