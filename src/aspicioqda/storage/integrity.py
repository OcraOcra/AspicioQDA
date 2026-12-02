"""The integrity checker (DATA_MODEL §6, ADR-004 A5a): read-only, content-free reports. Step 3.5.

Two levels:

- ``check_fast(store)``: cheap enough for every opening. Schema identity, ``quick_check``, ``foreign_key_check``,
  exactly one project row, every document has revisions numbered 1..n, quotations end within their revision's
  stored length, and the review items below. No text is hashed. ``skip_open_checks=True`` omits the three
  structural checks that ``open_project`` has just run and refused on, so opening never runs them twice.
- ``check_full(store)``: everything above, with ``integrity_check`` instead of ``quick_check`` (it also verifies
  index consistency), plus a scan of every revision (both SHA-256 digests over the stored bytes, strict UTF-8, no
  U+0000, no CR, code-point length), UTF-8 validity of every other text value, every quotation snapshot against the
  stored slice, code-hierarchy cycles and bare original file names. Cost: it reads and hashes the whole corpus once,
  one revision at a time (memory is bounded by the largest revision); snapshot checks use SQLite ``substr``.

Schema versions (Stage A7.1/A7.2b): the application checks are written per schema version. ``check_fast`` and
``check_full`` follow ``CURRENT_SCHEMA_VERSION``; ``check_full_v1`` and ``check_full_v2`` are pinned to their version
(the migration engine and recovery pick the checker of a file's own version). Version 2 adds the four group and
attribute tables to the foreign-key and text checks and, in the full check only, revalidates every attribute value with
``domain.attribute_values``; the fast check still reads no content. A version without checks is refused
(``ValueError``).

Severities:

- ``CORRUPTION``: the database itself is damaged or not ours (pages, indexes, stored values that break the schema's
  constraints, foreign keys, unexpected schema). After page corruption or a schema mismatch the remaining checks are
  skipped (``complete`` is False): reading further would not be trustworthy.
- ``VIOLATION``: the database is readable but breaks an application invariant (digests, lengths, snapshots, cycles,
  missing revisions).
- ``REVIEW``: valid data that needs a person's decision, e.g. a quotation bound to an older revision of its document
  (ADR-005: re-anchoring is an explicit, future workflow; DATA_MODEL §3 and §6).

The checker never writes, repairs, deletes, migrates, recovers a journal or restores a backup. It runs inside one
``ProjectStore.read()`` transaction, whose read-only property SQLite enforces. A database that cannot be read raises
the typed error of the read (``IntegrityError(DATABASE_CORRUPT)``, ``StorageError``) instead of returning a report.

Reports hold stable codes, entity kinds, canonical entity ids and counts only: never text, bytes, snapshots, names,
SQLite messages or paths. SQLite's own messages are classified here and then discarded. If SQLite aborts
``quick_check`` or ``integrity_check`` itself on a damaged page, the report says ``PAGE_CORRUPTION`` and the store is
left invalidated (reopen required).
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from typing import Final, Literal

from aspicioqda.domain.attribute_values import is_canonical
from aspicioqda.domain.digests import sha256_bytes
from aspicioqda.domain.errors import ErrorCode, IntegrityError
from aspicioqda.domain.ids import parse_id
from aspicioqda.storage import schema
from aspicioqda.storage.connection import ProjectStore
from aspicioqda.storage.transaction import ReadTransaction

#: At most this many violations are kept per code; the report says when more were found.
MAX_PER_CODE: Final = 1000


class Severity(StrEnum):
    CORRUPTION = "corruption"
    VIOLATION = "violation"
    REVIEW = "review"


class EntityKind(StrEnum):
    DATABASE = "database"
    SCHEMA = "schema"
    PROJECT_INFO = "project_info"
    AUTHOR = "author"
    DOCUMENT = "document"
    SOURCE_REVISION = "source_revision"
    QUOTATION = "quotation"
    CODE = "code"
    CODING = "coding"
    DOCUMENT_GROUP = "document_group"
    DOCUMENT_GROUP_MEMBER = "document_group_member"
    ATTRIBUTE = "attribute"
    DOCUMENT_ATTRIBUTE_VALUE = "document_attribute_value"
    MEMO = "memo"
    MEMO_LINK = "memo_link"


class ViolationCode(StrEnum):
    """Stable codes. Values never change once released; new codes are only added."""

    # Corruption: the database itself.
    SCHEMA_MISMATCH = "SCHEMA_MISMATCH"
    PAGE_CORRUPTION = "PAGE_CORRUPTION"
    INDEX_INCONSISTENT = "INDEX_INCONSISTENT"
    STORED_VALUE_CONSTRAINT = "STORED_VALUE_CONSTRAINT"
    FOREIGN_KEY_BROKEN = "FOREIGN_KEY_BROKEN"
    # Violations: application invariants.
    PROJECT_INFO_COUNT = "PROJECT_INFO_COUNT"
    DOCUMENT_WITHOUT_REVISION = "DOCUMENT_WITHOUT_REVISION"
    REVISION_SEQUENCE_GAP = "REVISION_SEQUENCE_GAP"
    ORIGINAL_DIGEST_MISMATCH = "ORIGINAL_DIGEST_MISMATCH"
    TEXT_DIGEST_MISMATCH = "TEXT_DIGEST_MISMATCH"
    CP_LENGTH_MISMATCH = "CP_LENGTH_MISMATCH"
    TEXT_NOT_UTF8 = "TEXT_NOT_UTF8"
    TEXT_CONTAINS_NUL = "TEXT_CONTAINS_NUL"
    TEXT_CONTAINS_CR = "TEXT_CONTAINS_CR"
    QUOTATION_OUT_OF_RANGE = "QUOTATION_OUT_OF_RANGE"
    SNAPSHOT_MISMATCH = "SNAPSHOT_MISMATCH"
    CODE_CYCLE = "CODE_CYCLE"
    FILENAME_NOT_BARE = "FILENAME_NOT_BARE"
    ATTRIBUTE_VALUE_INVALID = "ATTRIBUTE_VALUE_INVALID"  # schema v2 and later
    # Review: valid data needing a decision.
    QUOTATION_ON_HISTORICAL_REVISION = "QUOTATION_ON_HISTORICAL_REVISION"
    CODING_ON_NON_CODABLE_CODE = "CODING_ON_NON_CODABLE_CODE"


SEVERITY: Final[dict[ViolationCode, Severity]] = {
    **dict.fromkeys(
        (
            ViolationCode.SCHEMA_MISMATCH,
            ViolationCode.PAGE_CORRUPTION,
            ViolationCode.INDEX_INCONSISTENT,
            ViolationCode.STORED_VALUE_CONSTRAINT,
            ViolationCode.FOREIGN_KEY_BROKEN,
        ),
        Severity.CORRUPTION,
    ),
    **dict.fromkeys(
        (ViolationCode.QUOTATION_ON_HISTORICAL_REVISION, ViolationCode.CODING_ON_NON_CODABLE_CODE), Severity.REVIEW
    ),
}


def severity_of(code: ViolationCode) -> Severity:
    return SEVERITY.get(code, Severity.VIOLATION)


class Check(StrEnum):
    """The checks a report says it ran."""

    SCHEMA = "schema"
    QUICK_CHECK = "quick_check"
    INTEGRITY_CHECK = "integrity_check"
    FOREIGN_KEYS = "foreign_keys"
    PROJECT_INFO = "project_info"
    REVISIONS = "revisions"
    QUOTATION_RANGES = "quotation_ranges"
    REVIEW_ITEMS = "review_items"
    REVISION_CONTENT = "revision_content"
    TEXT_ENCODING = "text_encoding"
    SNAPSHOTS = "snapshots"
    CODE_HIERARCHY = "code_hierarchy"
    FILE_NAMES = "file_names"
    ATTRIBUTE_VALUES = "attribute_values"  # schema v2 and later, full check only


@dataclass(frozen=True, slots=True)
class Violation:
    """One finding. ``entity_id`` is a canonical UUID or None; ``count`` aggregates findings with no single entity."""

    code: ViolationCode
    entity_kind: EntityKind
    entity_id: str | None = None
    count: int = 1
    #: The other side of a damaged association row (the group or attribute id), when it can be read; never content.
    related_id: str | None = None

    @property
    def severity(self) -> Severity:
        return severity_of(self.code)


@dataclass(frozen=True, slots=True)
class IntegrityReport:
    level: Literal["fast", "full"]
    checks: tuple[Check, ...]
    violations: tuple[Violation, ...]
    complete: bool
    truncated: bool = False
    #: Findings per code, including any not kept because of `MAX_PER_CODE`.
    totals: tuple[tuple[ViolationCode, int], ...] = ()

    @property
    def is_clean(self) -> bool:
        """No findings at all."""
        return not self.violations

    @property
    def is_sound(self) -> bool:
        """No corruption and no violation (review items allowed), and every check ran."""
        return self.complete and not any(v.severity is not Severity.REVIEW for v in self.violations)

    @property
    def has_corruption(self) -> bool:
        return any(v.severity is Severity.CORRUPTION for v in self.violations)

    @property
    def needs_review(self) -> bool:
        return any(v.severity is Severity.REVIEW for v in self.violations)

    def by_code(self, code: ViolationCode) -> tuple[Violation, ...]:
        return tuple(v for v in self.violations if v.code is code)

    def total(self, code: ViolationCode) -> int:
        return dict(self.totals).get(code, 0)


# --- public entry points ------------------------------------------------------------------------------------------


def check_fast(store: ProjectStore, *, skip_open_checks: bool = False) -> IntegrityReport:
    """Checks cheap enough for every opening (no text is read or hashed). Never writes."""
    return _run(store, "fast", skip_open_checks=skip_open_checks, version=schema.CURRENT_SCHEMA_VERSION)


def check_full(store: ProjectStore) -> IntegrityReport:
    """Every check, including ``integrity_check`` and hashing the whole corpus. Never writes."""
    return _run(store, "full", skip_open_checks=False, version=schema.CURRENT_SCHEMA_VERSION)


#: The schema versions whose invariants ``check_full_v1``, ``check_full_v2`` and ``check_full_v3`` check.
V1: Final = 1
V2: Final = 2
V3: Final = 3


def _require_supported(version: object) -> None:
    """Refuse a schema version this module has no invariants for (Stage A7.1).

    Application checks are written per schema version. A version without an entry is never read as schema v1: the
    caller gets a ``ValueError`` before any query runs. A later schema adds its entry together with its checks.
    """
    if type(version) is not int or version not in _TEXT_COLUMNS_BY_VERSION:
        raise ValueError("no integrity checks exist for this schema version")


def check_full_v1(store: ProjectStore) -> IntegrityReport:
    """The full check of a **schema v1** project, pinned to v1 (Stage 4, Step 4.2b).

    This is the version-specific application checker the migration engine uses for a v1 source. It compares the
    schema with schema v1 itself, never with whatever ``CURRENT_SCHEMA_VERSION`` names, and its application checks
    are the v1 invariants of this module. When a later schema version changes those checks, this function must keep
    the v1 behaviour (it is the contract for migrating v1 projects). Never writes.
    """
    return _run(store, "full", skip_open_checks=False, version=V1)


def check_full_v2(store: ProjectStore) -> IntegrityReport:
    """The full check of a **schema v2** project, pinned to v2 (Stage A7.2b): the v1 invariants, the four group and
    attribute tables, and every stored attribute value revalidated with ``domain.attribute_values``. Never writes."""
    return _run(store, "full", skip_open_checks=False, version=V2)


def check_full_v3(store: ProjectStore) -> IntegrityReport:
    """The full check of a **schema v3** project, pinned to v3 (Stage A8.1): the v2 invariants plus ``memo`` and
    ``memo_link`` in the foreign-key, constraint, index and text-encoding checks. Never writes."""
    return _run(store, "full", skip_open_checks=False, version=V3)


# --- the run ------------------------------------------------------------------------------------------------------


class _Collector:
    __slots__ = ("checks", "counts", "truncated", "violations")

    def __init__(self) -> None:
        self.checks: list[Check] = []
        self.violations: list[Violation] = []
        self.counts: dict[ViolationCode, int] = {}
        self.truncated = False

    def add(
        self, code: ViolationCode, kind: EntityKind, entity_id: object = None, count: int = 1, related_id: object = None
    ) -> None:
        seen = self.counts.get(code, 0)
        self.counts[code] = seen + 1
        if seen >= MAX_PER_CODE:
            self.truncated = True
            return
        self.violations.append(Violation(code, kind, _safe_id(entity_id), count, _safe_id(related_id)))


def _run(
    store: ProjectStore, level: Literal["fast", "full"], *, skip_open_checks: bool, version: int
) -> IntegrityReport:
    _require_supported(version)
    found = _Collector()
    complete = True
    with store.read() as read:
        if not skip_open_checks:
            complete = _structure(read, found, full=level == "full", version=version)
        if complete:
            _application(read, found, full=level == "full", version=version)
    ordered = sorted(
        found.violations,
        key=lambda v: (
            list(Severity).index(v.severity),
            v.code.value,
            v.entity_kind.value,
            v.entity_id or "",
            v.related_id or "",
        ),
    )
    totals = tuple(sorted(found.counts.items()))
    return IntegrityReport(level, tuple(found.checks), tuple(ordered), complete, found.truncated, totals)


def _structure(read: ReadTransaction, found: _Collector, *, full: bool, version: int) -> bool:
    """SQLite-level checks. Returns False when later checks must not run (unknown schema, damaged pages)."""
    found.checks.append(Check.SCHEMA)
    missing, unexpected, changed = schema.schema_differences(read, version)
    if missing or unexpected or changed:
        found.add(ViolationCode.SCHEMA_MISMATCH, EntityKind.SCHEMA, count=missing + unexpected + changed)
        return False
    found.checks.append(Check.INTEGRITY_CHECK if full else Check.QUICK_CHECK)
    pragma = "pragma_integrity_check" if full else "pragma_quick_check"
    try:
        rows = read.query(f"SELECT * FROM {pragma}")
    except IntegrityError as exc:
        if exc.code is not ErrorCode.DATABASE_CORRUPT:
            raise
        # SQLite stopped the check itself on a damaged page. That is the finding; the read layer has already
        # invalidated the connection, so nothing else is read and the project must be reopened.
        found.add(ViolationCode.PAGE_CORRUPTION, EntityKind.DATABASE)
        return False
    if not _classify_sqlite_check(rows, found, version):
        return False  # damaged pages: the foreign-key scan would read them too
    found.checks.append(Check.FOREIGN_KEYS)
    _foreign_keys(read, found)
    return True


_TABLES: Final = {kind.value: kind for kind in EntityKind if kind not in {EntityKind.DATABASE, EntityKind.SCHEMA}}
_VALUE_PROBLEM: Final = re.compile(r"(?:CHECK constraint failed in|NULL value in|\S+ value in) (\w+)")
_INDEX_PROBLEM: Final = re.compile(
    r"(?:row \d+ missing from index|wrong # of entries in index|non-unique entry in index) (\w+)"
)


def _classify_sqlite_check(rows: list[tuple[object, ...]], found: _Collector, version: int) -> bool:
    """Turn ``quick_check``/``integrity_check`` messages into codes; the messages themselves are discarded."""
    if rows == [("ok",)]:
        return True
    index_tables = {name: table for _kind, name, table, _sql in schema.expected_schema(version)}
    pages_intact = True
    for (message,) in rows:
        text = message if isinstance(message, str) else ""
        if value := _VALUE_PROBLEM.match(text):
            found.add(ViolationCode.STORED_VALUE_CONSTRAINT, _TABLES.get(value.group(1), EntityKind.DATABASE))
        elif index := _INDEX_PROBLEM.match(text):
            table = index_tables.get(index.group(1), "")
            found.add(ViolationCode.INDEX_INCONSISTENT, _TABLES.get(table, EntityKind.DATABASE))
        else:
            found.add(ViolationCode.PAGE_CORRUPTION, EntityKind.DATABASE)
            pages_intact = False
    return pages_intact


#: Association tables (schema v2) have a composite key and no ``id``: the damaged row is named by its document, and the
#: other side of the relationship (group or attribute) is kept as ``related_id``. Every other table is named by ``id``.
_ASSOCIATION_COLUMNS: Final = {
    EntityKind.DOCUMENT_GROUP_MEMBER: ("document_id", "group_id"),
    EntityKind.DOCUMENT_ATTRIBUTE_VALUE: ("document_id", "attribute_id"),
}


_MEMO_LINK_TARGETS: Final = {"document": 1, "quotation": 2, "code": 3}


def _foreign_keys(read: ReadTransaction, found: _Collector) -> None:
    for table, rowid, parent, _fkid in read.query("SELECT * FROM pragma_foreign_key_check"):
        kind = _TABLES.get(table) if isinstance(table, str) else None
        entity_id: object = None
        related_id: object = None
        if kind is EntityKind.MEMO_LINK and isinstance(rowid, int):
            rows = read.query(
                "SELECT CAST(memo_id AS BLOB), CAST(document_id AS BLOB), CAST(quotation_id AS BLOB),"
                " CAST(code_id AS BLOB) FROM memo_link WHERE rowid = ?",
                (rowid,),
            )
            if rows:
                row = rows[0]
                entity_id = row[0]
                target_index = _MEMO_LINK_TARGETS.get(parent) if isinstance(parent, str) else None
                if target_index is not None and row[target_index] is not None:
                    related_id = row[target_index]
                else:
                    related_id = next((value for value in row[1:] if value is not None), None)
        elif kind is not None and isinstance(rowid, int):
            entity_column, related_column = _ASSOCIATION_COLUMNS.get(kind, ("id", None))
            selected = f"CAST({entity_column} AS BLOB)"
            if related_column is not None:
                selected += f", CAST({related_column} AS BLOB)"
            rows = read.query(f"SELECT {selected} FROM {kind.value} WHERE rowid = ?", (rowid,))
            if rows:
                entity_id = rows[0][0]
                related_id = rows[0][1] if related_column is not None else None
        found.add(ViolationCode.FOREIGN_KEY_BROKEN, kind or EntityKind.DATABASE, entity_id, related_id=related_id)


def _application(read: ReadTransaction, found: _Collector, *, full: bool, version: int) -> None:
    """The application invariants of schema ``version``: those of v1 and, from v2, the attribute-value check."""
    _require_supported(version)
    found.checks.append(Check.PROJECT_INFO)
    rows = read.query("SELECT count(*) FROM project_info")[0][0]
    if rows != 1:
        found.add(ViolationCode.PROJECT_INFO_COUNT, EntityKind.PROJECT_INFO, count=rows)

    found.checks.append(Check.REVISIONS)
    for (doc,) in read.query(
        "SELECT CAST(d.id AS BLOB) FROM document d"
        " WHERE NOT EXISTS (SELECT 1 FROM source_revision r WHERE r.document_id = d.id) ORDER BY d.rowid"
    ):
        found.add(ViolationCode.DOCUMENT_WITHOUT_REVISION, EntityKind.DOCUMENT, doc)
    # seq is UNIQUE per document, so 1..n without gaps means MIN = 1 and MAX = COUNT.
    for (doc,) in read.query(
        "SELECT CAST(document_id AS BLOB) FROM source_revision GROUP BY document_id"
        " HAVING MIN(seq) <> 1 OR MAX(seq) <> COUNT(*) ORDER BY document_id"
    ):
        found.add(ViolationCode.REVISION_SEQUENCE_GAP, EntityKind.DOCUMENT, doc)

    found.checks.append(Check.QUOTATION_RANGES)
    for (quotation,) in read.query(
        "SELECT CAST(q.id AS BLOB) FROM quotation q JOIN source_revision r ON r.id = q.revision_id"
        " WHERE q.start_cp < 0 OR q.end_cp <= q.start_cp OR q.end_cp > r.cp_length ORDER BY q.rowid"
    ):
        found.add(ViolationCode.QUOTATION_OUT_OF_RANGE, EntityKind.QUOTATION, quotation)

    found.checks.append(Check.REVIEW_ITEMS)
    for (quotation,) in read.query(
        "SELECT CAST(q.id AS BLOB) FROM quotation q JOIN source_revision r ON r.id = q.revision_id"
        " WHERE r.seq < (SELECT MAX(s.seq) FROM source_revision s WHERE s.document_id = r.document_id)"
        " ORDER BY q.rowid"
    ):
        found.add(ViolationCode.QUOTATION_ON_HISTORICAL_REVISION, EntityKind.QUOTATION, quotation)
    for (coding,) in read.query(
        "SELECT CAST(c.id AS BLOB) FROM coding c JOIN code k ON k.id = c.code_id WHERE k.is_codable <> 1"
        " ORDER BY c.rowid"
    ):
        found.add(ViolationCode.CODING_ON_NON_CODABLE_CODE, EntityKind.CODING, coding)

    if full:
        _revision_content(read, found)
        _text_encoding(read, found, version)
        _snapshots(read, found)
        _code_cycles(read, found)
        _file_names(read, found)
        if version >= V2:
            _attribute_values(read, found)


def _revision_content(read: ReadTransaction, found: _Collector) -> None:
    """Hash and measure every revision from its stored bytes, one revision at a time."""
    found.checks.append(Check.REVISION_CONTENT)
    for (rowid,) in read.query("SELECT rowid FROM source_revision ORDER BY rowid"):
        rows = read.query(
            "SELECT CAST(id AS BLOB), original_bytes, original_sha256, CAST(text AS BLOB), text_sha256, cp_length"
            " FROM source_revision WHERE rowid = ?",
            (rowid,),
        )
        if not rows:  # pragma: no cover - the snapshot of one read transaction cannot lose a row
            continue
        rev_id, original, original_sha256, text_bytes, text_sha256, cp_length = rows[0]
        kind = EntityKind.SOURCE_REVISION
        if not isinstance(original, bytes) or sha256_bytes(original) != original_sha256:
            found.add(ViolationCode.ORIGINAL_DIGEST_MISMATCH, kind, rev_id)
        raw = text_bytes if isinstance(text_bytes, bytes) else b""
        if sha256_bytes(raw) != text_sha256:
            found.add(ViolationCode.TEXT_DIGEST_MISMATCH, kind, rev_id)
        if b"\x00" in raw:
            found.add(ViolationCode.TEXT_CONTAINS_NUL, kind, rev_id)
        if b"\r" in raw:
            found.add(ViolationCode.TEXT_CONTAINS_CR, kind, rev_id)
        try:
            text = raw.decode("utf-8")  # strict: rejects encoded surrogates and overlong forms
        except UnicodeDecodeError:
            found.add(ViolationCode.TEXT_NOT_UTF8, kind, rev_id)
            continue
        if len(text) != cp_length:
            found.add(ViolationCode.CP_LENGTH_MISMATCH, kind, rev_id)


# Every TEXT column of schema v1 except source_revision.text (checked above, one revision at a time).
_TEXT_COLUMNS_V1: Final = {
    EntityKind.AUTHOR: ("id", "display_name"),
    EntityKind.PROJECT_INFO: ("id", "name", "description", "created_at", "created_by", "modified_at", "modified_by"),
    EntityKind.DOCUMENT: ("id", "name", "description", "created_at", "created_by", "modified_at", "modified_by"),
    EntityKind.SOURCE_REVISION: (
        "id",
        "document_id",
        "original_sha256",
        "original_filename",
        "source_format",
        "extractor_version",
        "encoding",
        "eol_style",
        "text_sha256",
        "created_at",
    ),
    EntityKind.QUOTATION: (
        "id",
        "document_id",
        "revision_id",
        "revision_text_sha256",
        "anchor_kind",
        "text_snapshot",
        "comment",
        "created_at",
        "created_by",
        "modified_at",
        "modified_by",
    ),
    EntityKind.CODE: (
        "id",
        "parent_id",
        "name",
        "color",
        "description",
        "created_at",
        "created_by",
        "modified_at",
        "modified_by",
    ),
    EntityKind.CODING: ("id", "quotation_id", "code_id", "created_at", "created_by"),
}

_AUDIT: Final = ("created_at", "created_by", "modified_at", "modified_by")

# Schema v2 adds four tables; every column of v1 stays as it is. The first column is the id reported for a damaged row.
_TEXT_COLUMNS_V2: Final = {
    **_TEXT_COLUMNS_V1,
    EntityKind.DOCUMENT_GROUP: ("id", "name", "description", *_AUDIT),
    EntityKind.DOCUMENT_GROUP_MEMBER: ("document_id", "group_id", "created_at", "created_by"),
    EntityKind.ATTRIBUTE: ("id", "name", "value_type", "description", *_AUDIT),
    EntityKind.DOCUMENT_ATTRIBUTE_VALUE: ("document_id", "attribute_id", "value_type", "value", *_AUDIT),
}

# Schema v3 adds two tables (memo, memo_link); every column of v1 and v2 stays as it is.
_TEXT_COLUMNS_V3: Final = {
    **_TEXT_COLUMNS_V2,
    EntityKind.MEMO: ("id", "title", "body", *_AUDIT),
    EntityKind.MEMO_LINK: ("memo_id", "document_id", "quotation_id", "code_id", "created_at", "created_by"),
}

#: The text columns each supported schema version checks. A version missing here is refused (``_require_supported``).
_TEXT_COLUMNS_BY_VERSION: Final = {V1: _TEXT_COLUMNS_V1, V2: _TEXT_COLUMNS_V2, V3: _TEXT_COLUMNS_V3}


def _text_columns(version: int) -> dict[EntityKind, tuple[str, ...]]:
    _require_supported(version)
    return _TEXT_COLUMNS_BY_VERSION[version]


def _text_encoding(read: ReadTransaction, found: _Collector, version: int) -> None:
    """Every other stored text value must be strict UTF-8 (so it can be read back) without U+0000."""
    found.checks.append(Check.TEXT_ENCODING)
    for kind, columns in _text_columns(version).items():
        selected = ", ".join(f"CAST({column} AS BLOB)" for column in columns)
        for row in read.query(f"SELECT {selected} FROM {kind.value} ORDER BY rowid"):
            values = [value for value in row if value is not None]
            if any(not isinstance(value, bytes) or not _is_utf8(value) for value in values):
                found.add(ViolationCode.TEXT_NOT_UTF8, kind, row[0])
            elif any(b"\x00" in value for value in values if isinstance(value, bytes)):
                found.add(ViolationCode.TEXT_CONTAINS_NUL, kind, row[0])


def _snapshots(read: ReadTransaction, found: _Collector) -> None:
    """Each snapshot must equal the stored code-point slice (``substr`` counts from 1; offsets from 0)."""
    found.checks.append(Check.SNAPSHOTS)
    for (quotation,) in read.query(
        "SELECT CAST(q.id AS BLOB) FROM quotation q JOIN source_revision r ON r.id = q.revision_id"
        " WHERE q.end_cp <= r.cp_length AND q.end_cp > q.start_cp AND q.start_cp >= 0"
        " AND CAST(substr(r.text, q.start_cp + 1, q.end_cp - q.start_cp) AS BLOB) IS NOT CAST(q.text_snapshot AS BLOB)"
        " ORDER BY q.rowid"
    ):
        found.add(ViolationCode.SNAPSHOT_MISMATCH, EntityKind.QUOTATION, quotation)


def _code_cycles(read: ReadTransaction, found: _Collector) -> None:
    """Find every code on a parent cycle. Iterative and linear: each code is visited once, whatever the shape."""
    found.checks.append(Check.CODE_HIERARCHY)
    parents: dict[bytes, bytes | None] = {}
    for code_id, parent_id in read.query("SELECT CAST(id AS BLOB), CAST(parent_id AS BLOB) FROM code ORDER BY rowid"):
        if isinstance(code_id, bytes):
            parents[code_id] = parent_id if isinstance(parent_id, bytes) else None
    state: dict[bytes, int] = {}  # 1: on the current path, 2: finished
    on_cycle: set[bytes] = set()
    for start in parents:
        path: list[bytes] = []
        node: bytes | None = start
        while node is not None and node in parents and state.get(node, 0) == 0:
            state[node] = 1
            path.append(node)
            node = parents[node]
        if node is not None and state.get(node) == 1:  # walked back into the current path: a cycle
            on_cycle.update(path[path.index(node) :])
        for member in path:
            state[member] = 2
    for code_id in sorted(on_cycle):
        found.add(ViolationCode.CODE_CYCLE, EntityKind.CODE, code_id)


def _file_names(read: ReadTransaction, found: _Collector) -> None:
    """Original file names must be bare names: a path would put the user's folders in the project."""
    found.checks.append(Check.FILE_NAMES)
    for (rev,) in read.query(
        "SELECT CAST(id AS BLOB) FROM source_revision WHERE instr(original_filename, '/') > 0"
        " OR instr(original_filename, char(92)) > 0 OR original_filename IN ('.', '..') ORDER BY rowid"
    ):
        found.add(ViolationCode.FILENAME_NOT_BARE, EntityKind.SOURCE_REVISION, rev)


def _attribute_values(read: ReadTransaction, found: _Collector) -> None:
    """Every stored attribute value must be the canonical text of its type (``domain.attribute_values``), the same rule
    the table's CHECK enforces, so a file edited outside SQLite's constraints is still caught. Values that are not
    UTF-8 are reported by the text-encoding check and skipped here."""
    found.checks.append(Check.ATTRIBUTE_VALUES)
    for (rowid,) in read.query("SELECT rowid FROM document_attribute_value ORDER BY rowid"):
        rows = read.query(
            "SELECT CAST(document_id AS BLOB), CAST(attribute_id AS BLOB), CAST(value_type AS BLOB),"
            " CAST(value AS BLOB) FROM document_attribute_value WHERE rowid = ?",
            (rowid,),
        )
        if not rows:  # pragma: no cover - the snapshot of one read transaction cannot lose a row
            continue
        document_id, attribute_id, raw_type, raw_value = rows[0]
        if not isinstance(raw_type, bytes) or not isinstance(raw_value, bytes):
            continue
        try:
            value_type, value = raw_type.decode("utf-8"), raw_value.decode("utf-8")
        except UnicodeDecodeError:
            continue
        if not is_canonical(value_type, value):
            found.add(
                ViolationCode.ATTRIBUTE_VALUE_INVALID,
                EntityKind.DOCUMENT_ATTRIBUTE_VALUE,
                document_id,
                related_id=attribute_id,
            )


# --- helpers --------------------------------------------------------------------------------------------------------


def _is_utf8(value: bytes) -> bool:
    try:
        value.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def _first(rows: Iterable[tuple[object, ...]]) -> object:
    for row in rows:
        return row[0]
    return None


def _safe_id(value: object) -> str | None:
    """A canonical lowercase UUID, or None: a damaged file can hold anything in an id column."""
    if isinstance(value, bytes):
        try:
            value = value.decode("ascii")
        except UnicodeDecodeError:
            return None
    if not isinstance(value, str):
        return None
    try:
        return value if parse_id(value) == value else None
    except ValueError:
        return None
