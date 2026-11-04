"""Numbered forward migrations of existing projects (ADR-004 A5a, decision D5). Step 3.6.

**Production state in M1:** ``PRODUCTION_MIGRATIONS`` is empty and ``CURRENT_SCHEMA_VERSION`` is 1, so there is
nothing to migrate. Creating a project (version 0 to 1, ``storage.project_file``) is not a migration.

**Registry.** A ``MigrationRegistry`` is an immutable chain of ``Migration`` steps, each advancing exactly one version
from schema 1. Gaps, duplicates, reversed or out-of-order steps, and invalid statements are refused when the registry
is built. ``statements_for(version)`` is ``SCHEMA_V1`` plus every step up to ``version``; the expected schema of a
version is built from those statements in a private in-memory database (``schema.build_schema``), so a migrated file
must equal a fresh build object for object, statement text included. A newer ``user_version`` never makes unknown
tables, indexes, views or triggers acceptable.

**Opening for migration** (``_open_for_migration``, internal) keeps every safeguard of ``open_existing``: application
id, header fields, no WAL or companion files, no rollback journal (never recovered), no version newer than the
registry knows, the hardened connection policy. It then requires the exact schema of the file's own version,
``integrity_check`` = ok, an empty ``foreign_key_check`` and exactly one project row. It never writes.
``open_project`` is unchanged: it still refuses an older version with ``MIGRATION_REQUIRED`` and never migrates.

**Verified backup gate.** A migration of an existing project runs only with a ``VerifiedBackup`` bound to that
project's id, its source schema version and its SQLite file change counter at backup time (so the project cannot
have changed since). The evidence cannot be built by callers: the constructor needs a module-private key, and the
only issuer, ``_issue_verified_backup``, is reserved for the Stage 4 backup module after it has verified a backup
made with SQLite's online backup API. Until that module exists, nothing in the application can produce evidence, so
no production migration can run. ``tools/check.py`` refuses any use of the issuer or of the internal entry points
outside this module. Tests use them directly with test-only registries.

**Each step** runs in one ``BEGIN IMMEDIATE`` transaction through the store's ``TransactionManager``:

1. the stored ``user_version`` equals the step's starting version;
2. the schema equals the expected schema of that version (and, before the first step, the evidence still matches
   the project: id, version and change counter, read under the write lock);
3. the step's statements run one at a time (never ``executescript``);
4. ``PRAGMA user_version`` is set to the new version in the same transaction;
5. the new version, the exact expected schema and an empty ``foreign_key_check`` are verified;
6. ``COMMIT``. Any failure rolls the step back; failed commits, failed rollbacks and unknown commit outcomes keep
   the transaction manager's handling (the store is invalidated when the outcome is unknown).

**Project lock (Stage 4, Step 4.1b).** ``migrate_project`` and the internal entry points require the caller's held
``ProjectLock`` for exactly this project; the migration store is bound to it for the whole run and closed before the
call returns, so the caller keeps the lock for the following ``open_project``. Write transactions of the steps check
that the lock and the project file are still bound (``storage.connection``).

A multi-step run stops at the last committed version if a later step fails, and reports the failure; it never claims
success. Nothing here restores a backup, repairs data, recovers a journal or rebuilds tables with foreign keys off
(such migrations are refused until a dedicated path is authorized).
"""

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from aspicioqda.domain.errors import ErrorCode, IntegrityError, InternalError, ValidationError
from aspicioqda.domain.ids import parse_id
from aspicioqda.storage import schema
from aspicioqda.storage.connection import PROJECT_POLICY, ConnectionPolicy, ProjectStore, open_existing
from aspicioqda.storage.header import read_header
from aspicioqda.storage.locking import ProjectLock
from aspicioqda.storage.transaction import ReadTransaction, WriteTransaction

_NAME: Final = re.compile(r"[a-z][a-z0-9_]{0,63}")
_SHA256: Final = re.compile(r"[0-9a-f]{64}")
# Only this PRAGMA may appear in a step: it defers foreign-key checks to the end of the step's transaction (they are
# still verified before COMMIT). Every other PRAGMA could change the version, the identifiers or the safety policy.
_ALLOWED_PRAGMA: Final = re.compile(r"\s*PRAGMA\s+defer_foreign_keys\s*=\s*(ON|1|TRUE)\s*", re.I)
_FORBIDDEN: Final = re.compile(r"\s*(PRAGMA|BEGIN|COMMIT|END|ROLLBACK|SAVEPOINT|RELEASE|ATTACH|DETACH|VACUUM)\b", re.I)


# --- registry -------------------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Migration:
    """One forward step from ``from_version`` to ``from_version + 1``."""

    from_version: int
    to_version: int
    name: str
    statements: tuple[str, ...]

    def __post_init__(self) -> None:
        if type(self.from_version) is not int or type(self.to_version) is not int or self.from_version < 1:
            raise ValueError("migration versions must be ints, starting from schema 1")
        if self.to_version != self.from_version + 1:
            raise ValueError("a migration advances exactly one version")
        if type(self.name) is not str or _NAME.fullmatch(self.name) is None:
            raise ValueError("migration names are short lowercase identifiers")
        if type(self.statements) is not tuple or not self.statements:
            raise ValueError("a migration needs a non-empty tuple of statements")
        for statement in self.statements:
            if type(statement) is not str or not statement.strip():
                raise ValueError("migration statements must be non-empty strings")
            if _FORBIDDEN.match(statement) and not _ALLOWED_PRAGMA.fullmatch(statement):
                raise ValueError("migration statements may not control transactions, attach files or set pragmas")


@dataclass(frozen=True, slots=True)
class MigrationRegistry:
    """An immutable, contiguous chain of migrations starting at schema 1 (created by ``schema.SCHEMA_V1``)."""

    migrations: tuple[Migration, ...] = ()

    def __post_init__(self) -> None:
        if type(self.migrations) is not tuple:
            raise ValueError("migrations must be a tuple")
        names: set[str] = set()
        for position, step in enumerate(self.migrations):
            if type(step) is not Migration:
                raise ValueError("registry entries must be Migration values")
            if step.from_version != position + 1:
                raise ValueError("migrations must form one contiguous chain from schema 1, in order")
            if step.name in names:
                raise ValueError("migration names must be unique")
            names.add(step.name)

    @property
    def latest(self) -> int:
        return 1 + len(self.migrations)

    def steps(self, from_version: int, to_version: int) -> tuple[Migration, ...]:
        if not 1 <= from_version <= to_version <= self.latest:
            raise ValueError("no such migration path")
        return self.migrations[from_version - 1 : to_version - 1]

    def statements_for(self, version: int) -> tuple[str, ...]:
        """``SCHEMA_V1`` followed by every step up to ``version``: the statements that build that version."""
        if type(version) is not int or not 1 <= version <= self.latest:
            raise ValueError("unknown schema version")
        return schema.SCHEMA_V1 + tuple(s for step in self.migrations[: version - 1] for s in step.statements)

    def expected_schema(self, version: int) -> tuple[schema.SchemaObject, ...]:
        return schema.build_schema(self.statements_for(version))


#: The production chain. Empty in M1: CURRENT_SCHEMA_VERSION is 1. Adding a step needs separate authorization.
PRODUCTION_MIGRATIONS: Final = MigrationRegistry(())


# --- verified backup evidence ---------------------------------------------------------------------------------------

_EVIDENCE_KEY: Final = object()


@dataclass(frozen=True, slots=True)
class VerifiedBackup:
    """Proof that a verified online backup of one project, at one schema version and file state, exists.

    Only ``_issue_verified_backup`` can build it (Stage 4 backup module). Holds no path and no content.
    """

    project_id: str
    source_version: int
    source_change_counter: int
    backup_sha256: str
    _key: object = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        if self._key is not _EVIDENCE_KEY:
            raise InternalError(ErrorCode.BACKUP_EVIDENCE_INVALID, detail={"reason": "not_issued"})


def _issue_verified_backup(
    project_id: str, source_version: int, source_change_counter: int, backup_sha256: str
) -> VerifiedBackup:
    """Reserved for the Stage 4 backup module, after it has made *and verified* an online backup of the project.

    Nothing in M1 calls it; ``tools/check.py`` refuses any use outside this module.
    """
    if parse_id(project_id) != project_id or _SHA256.fullmatch(backup_sha256) is None:
        raise InternalError(ErrorCode.BACKUP_EVIDENCE_INVALID, detail={"reason": "malformed"})
    if type(source_version) is not int or type(source_change_counter) is not int or source_version < 1:
        raise InternalError(ErrorCode.BACKUP_EVIDENCE_INVALID, detail={"reason": "malformed"})
    return VerifiedBackup(project_id, source_version, source_change_counter, backup_sha256, _key=_EVIDENCE_KEY)


@dataclass(frozen=True, slots=True)
class MigrationResult:
    from_version: int
    to_version: int
    steps: tuple[str, ...]


# --- entry points -------------------------------------------------------------------------------------------------


def migrate_project(
    path: Path, evidence: VerifiedBackup | None, *, lock: ProjectLock, policy: ConnectionPolicy = PROJECT_POLICY
) -> MigrationResult:
    """Bring a project to ``CURRENT_SCHEMA_VERSION`` with the production chain, after a verified backup.

    A project already at the current version is left untouched and needs no evidence. In M1 the production chain is
    empty, so this never changes a file. Afterwards the caller opens the project with ``open_project`` as usual.
    """
    return _migrate(path, PRODUCTION_MIGRATIONS, evidence, lock=lock, policy=policy)


def _migrate(
    path: Path,
    registry: MigrationRegistry,
    evidence: VerifiedBackup | None,
    *,
    lock: ProjectLock,
    policy: ConnectionPolicy,
) -> MigrationResult:
    """Internal: migrate ``path`` along ``registry`` (production, or a test-only registry in tests) under ``lock``."""
    store, project_id = _open_for_migration(path, registry, lock=lock, policy=policy)
    path = store.path or path  # the canonical path the store was opened under
    try:
        header = store.header
        if header is None:  # pragma: no cover - open_existing always records the header
            raise InternalError(ErrorCode.INTERNAL, detail={"reason": "missing_header"})
        source = header.user_version
        if source == registry.latest:
            return MigrationResult(source, source, ())
        steps = registry.steps(source, registry.latest)
        _require_evidence_shape(evidence)
        done: list[str] = []
        for position, step in enumerate(steps):
            _apply_step(
                store, registry, step, path=path, project_id=project_id, evidence=evidence if position == 0 else None
            )
            done.append(step.name)
        return MigrationResult(source, registry.latest, tuple(done))
    finally:
        store.close()


def _open_for_migration(
    path: Path, registry: MigrationRegistry, *, lock: ProjectLock, policy: ConnectionPolicy
) -> tuple[ProjectStore, str]:
    """Internal: open a project at any version the registry knows, after every opening safeguard. Never writes.

    Returns the store and the project id. Refuses (and closes) on a schema other than the file's own version, a
    failed ``integrity_check``, foreign-key violations or a missing project row.
    """
    store = open_existing(path, lock=lock, max_user_version=registry.latest, policy=policy)
    try:
        header = store.header
        if header is None:  # pragma: no cover - open_existing always records the header
            raise InternalError(ErrorCode.INTERNAL, detail={"reason": "missing_header"})
        with store.read() as read:
            _require_schema(read, registry, header.user_version, phase="source")
            if read.query("SELECT * FROM pragma_integrity_check") != [("ok",)]:
                raise IntegrityError(ErrorCode.DATABASE_CORRUPT, detail={"check": "integrity_check"})
            violations = len(read.query("SELECT * FROM pragma_foreign_key_check"))
            if violations:
                raise IntegrityError(
                    ErrorCode.DATABASE_CORRUPT, detail={"check": "foreign_key_check", "violations": violations}
                )
            rows = read.query("SELECT id FROM project_info")
        if len(rows) != 1 or not isinstance(rows[0][0], str):
            raise IntegrityError(ErrorCode.MIGRATION_PRECONDITION_FAILED, detail={"reason": "project_row"})
        return store, rows[0][0]
    except BaseException:
        store.close()
        raise


# --- one step ---------------------------------------------------------------------------------------------------------


def _apply_step(
    store: ProjectStore,
    registry: MigrationRegistry,
    step: Migration,
    *,
    path: Path,
    project_id: str,
    evidence: VerifiedBackup | None,
) -> None:
    with store.transaction() as tx:  # BEGIN IMMEDIATE: no other connection can commit until this step ends
        version = _user_version(tx)
        if version != step.from_version:
            raise IntegrityError(
                ErrorCode.MIGRATION_PRECONDITION_FAILED,
                detail={"reason": "user_version", "found": version, "expected": step.from_version},
            )
        _require_schema(tx, registry, step.from_version, phase="source")
        if evidence is not None:
            _verify_evidence(evidence, path=path, project_id=project_id, source_version=version)
        for statement in step.statements:
            tx.execute(statement)
        tx.execute(f"PRAGMA user_version = {step.to_version:d}")
        if _user_version(tx) != step.to_version:
            raise IntegrityError(ErrorCode.MIGRATION_VERIFICATION_FAILED, detail={"reason": "user_version"})
        _require_schema(tx, registry, step.to_version, phase="result")
        violations = _foreign_key_violations(tx)
        if violations:
            raise IntegrityError(
                ErrorCode.MIGRATION_VERIFICATION_FAILED,
                detail={"reason": "foreign_key_check", "violations": violations},
            )


def _foreign_key_violations(q: ReadTransaction | WriteTransaction) -> int:
    """Rows that break a foreign key, including violations deferred to COMMIT (checked before it)."""
    return len(q.query("SELECT * FROM pragma_foreign_key_check"))


def _user_version(q: ReadTransaction | WriteTransaction) -> int:
    value = q.query("SELECT * FROM pragma_user_version")[0][0]
    if type(value) is not int:  # pragma: no cover - SQLite always reports an integer
        raise IntegrityError(ErrorCode.INCONSISTENT_HEADER, detail={"field": "user_version"})
    return value


def _require_schema(
    q: ReadTransaction | WriteTransaction, registry: MigrationRegistry, version: int, *, phase: str
) -> None:
    missing, unexpected, changed = schema.compare_schema(q, registry.expected_schema(version))
    if missing or unexpected or changed:
        code = ErrorCode.SCHEMA_MISMATCH if phase == "source" else ErrorCode.MIGRATION_VERIFICATION_FAILED
        raise IntegrityError(
            code, detail={"reason": f"{phase}_schema", "missing": missing, "unexpected": unexpected, "changed": changed}
        )


def _require_evidence_shape(evidence: VerifiedBackup | None) -> None:
    """Before anything else: evidence must exist and must have been issued (not built or forged by a caller)."""
    if evidence is None:
        raise ValidationError(ErrorCode.BACKUP_EVIDENCE_REQUIRED)
    if type(evidence) is not VerifiedBackup or getattr(evidence, "_key", None) is not _EVIDENCE_KEY:
        raise InternalError(ErrorCode.BACKUP_EVIDENCE_INVALID, detail={"reason": "not_issued"})


def _verify_evidence(evidence: VerifiedBackup, *, path: Path, project_id: str, source_version: int) -> None:
    """The evidence must describe this project as it is now, read under the write lock and before any change."""
    _require_evidence_shape(evidence)
    if evidence.project_id != project_id:
        raise ValidationError(ErrorCode.BACKUP_EVIDENCE_MISMATCH, detail={"reason": "project_id"})
    if evidence.source_version != source_version:
        raise ValidationError(ErrorCode.BACKUP_EVIDENCE_MISMATCH, detail={"reason": "source_version"})
    if evidence.source_change_counter != read_header(path).change_counter:
        raise ValidationError(ErrorCode.BACKUP_EVIDENCE_MISMATCH, detail={"reason": "changed_since_backup"})
