"""Numbered forward migrations of existing projects (ADR-004 A5a, decision D5). Steps 3.6 and 4.2b.

**Production state (Stage A7.2b):** ``PRODUCTION_MIGRATIONS`` holds one step, 1 to 2
(``document_groups_attributes``, ``schema.SCHEMA_V2_STEP``), and ``CURRENT_SCHEMA_VERSION`` is 2. Only this
module's ``migrate_project`` applies it; ordinary opening refuses a v1 project (``MIGRATION_REQUIRED``) and never
migrates. Creating a project (version 0 to the current version, ``storage.project_file``) is not a migration.

**Registry.** A ``MigrationRegistry`` is an immutable chain of ``Migration`` steps, each advancing exactly one version
from schema 1, plus the *source checks*: for each version a project may be migrated from, the application integrity
checker of exactly that version. Gaps, duplicates, reversed or out-of-order steps, invalid statements and malformed
checks are refused when the registry is built. ``statements_for(version)`` is ``SCHEMA_V1`` plus every step up to
``version``; the expected schema of a version is built from those statements in a private in-memory database
(``schema.build_schema``), so a migrated file must equal a fresh build object for object, statement text included.
The production registry maps version 1 to ``integrity.check_full_v1``, which is pinned to schema v1 and never follows
``CURRENT_SCHEMA_VERSION``.

**``migrate_project(path, *, lock)``** (Step 4.2b) runs everything itself; callers never supply evidence:

1. the caller's held ``ProjectLock`` for exactly this project (Step 4.1b);
2. the source is opened through ``_open_for_migration`` (every ``open_existing`` safeguard, the exact schema of the
   file's own version, ``integrity_check``, ``foreign_key_check``, one project row; it never writes);
3. a fresh verified backup is taken from that same store (``storage.backup``, purpose ``migration``);
4. evidence is issued only for that published, storage-verified backup (``_issue_verified_backup``);
5. the source is validated by the application checker registered for its version, separately from the backup;
6. the migration is refused if that checker is missing, incomplete, fails, or reports corruption or violations
   (``MIGRATION_PRECONDITION_FAILED``); review-only findings are accepted. The backup is always kept;
7. under the write lock of the first step, before any statement, the evidence is verified and consumed (below);
8. each step runs in its own transaction; between steps the source must not have been changed by another connection;
9. a failure after an earlier step committed reports the version actually reached.

Ordinary opening (``open_project``) never migrates.

**Backup evidence.** ``VerifiedBackup`` binds the published backup (path in ``<project>.backups``, file identity, size,
SHA-256), the source project (file identity, project id, schema version, header change counter, ``data_version`` read
on the store's own connection) and the store's session token. It qualifies whatever the backup's application check
said (passed, failed or not run): the backup is a faithful, storage-verified restore point; whether the source is fit
to migrate is step 5. At the gate it must be the very object this module issued, unused, for this session, and
everything it binds must still hold: the artifact is opened and *held* (no other handle may write, rename or delete it
until the run ends) and re-hashed. The private key and the issued-object registry are safeguards against misuse, not a
cryptographic boundary. ``tools/check.py`` refuses the issuer and the internal entry points outside this module.

**Each step** runs in one ``BEGIN IMMEDIATE`` transaction through the store's ``TransactionManager``:

1. the stored ``user_version`` equals the step's starting version;
2. the schema equals the expected schema of that version; before the first step the evidence is verified, before
   later steps ``data_version`` and the project file identity are re-checked (the migration's own commits change
   neither; another connection's commit changes ``data_version``);
3. the step's statements run one at a time (never ``executescript``);
4. ``PRAGMA user_version`` is set to the new version in the same transaction;
5. the new version, the exact expected schema and an empty ``foreign_key_check`` are verified;
6. ``COMMIT``. Any failure rolls the step back; failed commits, failed rollbacks and unknown commit outcomes keep
   the transaction manager's handling (the store is invalidated when the outcome is unknown).

A multi-step run stops at the last committed version if a later step fails: the project legitimately stays at that
version, and the error says so (``reached_version``; ``next_version_uncertain`` when the commit outcome is unknown).
Nothing here restores a backup, repairs data, recovers a journal or rebuilds tables with foreign keys off.
"""

import os
import re
import stat
import threading
import uuid
import weakref
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Final, NoReturn

from aspicioqda.domain.errors import AppError, DetailValue, ErrorCode, IntegrityError, InternalError, ValidationError
from aspicioqda.storage import integrity, schema
from aspicioqda.storage.backup import (
    BackupPurpose,
    BackupRecord,
    PublishedBackup,
    _publish_backup,
    backup_folder_for,
    is_backup_file_name,
)
from aspicioqda.storage.connection import PROJECT_POLICY, ConnectionPolicy, ProjectStore, open_existing
from aspicioqda.storage.fsops import FileIdentity, identity_of, is_reparse_point, open_held_reader, sha256_of_descriptor
from aspicioqda.storage.header import find_sidecars, read_header
from aspicioqda.storage.integrity import IntegrityReport, Severity
from aspicioqda.storage.location import same_project_path
from aspicioqda.storage.locking import ProjectLock
from aspicioqda.storage.transaction import ReadTransaction, WriteTransaction

_NAME: Final = re.compile(r"[a-z][a-z0-9_]{0,63}")
# Only this PRAGMA may appear in a step: it defers foreign-key checks to the end of the step's transaction (they are
# still verified before COMMIT). Every other PRAGMA could change the version, the identifiers or the safety policy.
_ALLOWED_PRAGMA: Final = re.compile(r"\s*PRAGMA\s+defer_foreign_keys\s*=\s*(ON|1|TRUE)\s*", re.I)
_FORBIDDEN: Final = re.compile(r"\s*(PRAGMA|BEGIN|COMMIT|END|ROLLBACK|SAVEPOINT|RELEASE|ATTACH|DETACH|VACUUM)\b", re.I)

#: The application integrity checker of one source schema version.
type SourceCheck = Callable[[ProjectStore], IntegrityReport]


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
    """An immutable, contiguous chain of migrations starting at schema 1 (created by ``schema.SCHEMA_V1``), with the
    application checker of each version a project may be migrated from (``source_checks``)."""

    migrations: tuple[Migration, ...] = ()
    source_checks: tuple[tuple[int, SourceCheck], ...] = ()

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
        if type(self.source_checks) is not tuple:
            raise ValueError("source_checks must be a tuple")
        versions: set[int] = set()
        for entry in self.source_checks:
            if type(entry) is not tuple or len(entry) != 2:
                raise ValueError("a source check is a (version, checker) pair")
            version, check = entry
            if type(version) is not int or not 1 <= version <= self.latest or version in versions:
                raise ValueError("source checks need distinct versions of this chain")
            if not callable(check):
                raise ValueError("a source check must be callable")
            versions.add(version)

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

    def source_check(self, version: int) -> SourceCheck | None:
        """The application checker registered for source ``version``, or ``None`` (migration is then refused)."""
        return dict(self.source_checks).get(version)


#: The production chain: 1 -> 2 (Stage A7.2b) and 2 -> 3 (Stage A8.1). Adding a step needs separate authorization.
#: Each version is checked by the integrity checker of that version (``check_full_v1``, ``check_full_v2``,
#: ``check_full_v3``), each pinned.
PRODUCTION_MIGRATIONS: Final = MigrationRegistry(
    (
        Migration(1, 2, "document_groups_attributes", schema.SCHEMA_V2_STEP),
        Migration(2, 3, "memos", schema.SCHEMA_V3_STEP),
    ),
    source_checks=(
        (1, integrity.check_full_v1),
        (2, integrity.check_full_v2),
        (3, integrity.check_full_v3),
    ),
)


# --- verified backup evidence ---------------------------------------------------------------------------------------

_EVIDENCE_KEY: Final = object()
_EVIDENCE_GUARD: Final = threading.Lock()
_ISSUED: Final[weakref.WeakValueDictionary[str, VerifiedBackup]] = weakref.WeakValueDictionary()
_CONSUMED: Final[set[str]] = set()


@dataclass(frozen=True, slots=True, weakref_slot=True, eq=False)
class VerifiedBackup:
    """Proof that a storage-verified backup of exactly this source, in this session, is published (see the module
    docstring). Only ``_issue_verified_backup`` can build it; it is single-use. Holds no content."""

    serial: str
    project_id: str
    source_version: int
    source_change_counter: int
    source_data_version: int
    source_identity: FileIdentity
    store_token: str
    backup_path: Path = field(repr=False)
    backup_identity: FileIdentity
    backup_size: int
    backup_sha256: str
    _key: object = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        if self._key is not _EVIDENCE_KEY:
            raise InternalError(ErrorCode.BACKUP_EVIDENCE_INVALID, detail={"reason": "not_issued"})


def _issue_verified_backup(store: ProjectStore, published: PublishedBackup) -> VerifiedBackup:
    """Issue evidence for a backup ``storage.backup`` has just published and storage-verified from ``store``."""
    if type(published) is not PublishedBackup or type(published.record) is not BackupRecord:
        raise InternalError(ErrorCode.BACKUP_EVIDENCE_INVALID, detail={"reason": "not_a_published_backup"})
    record = published.record
    if record.store_token != store.token or record.source_data_version is None:
        raise InternalError(ErrorCode.BACKUP_EVIDENCE_INVALID, detail={"reason": "not_this_session"})
    if store.identity != record.source_identity or published.path.name != record.file_name:
        raise InternalError(ErrorCode.BACKUP_EVIDENCE_INVALID, detail={"reason": "not_this_session"})
    evidence = VerifiedBackup(
        uuid.uuid4().hex,
        record.project_id,
        record.schema_version,
        record.source_change_counter,
        record.source_data_version,
        record.source_identity,
        record.store_token,
        published.path,
        published.identity,
        record.size,
        record.sha256,
        _key=_EVIDENCE_KEY,
    )
    with _EVIDENCE_GUARD:
        _ISSUED[evidence.serial] = evidence
    return evidence


def _take_pre_migration_backup(
    store: ProjectStore, registry: MigrationRegistry, *, lock: ProjectLock
) -> tuple[BackupRecord, VerifiedBackup]:
    """Back up the source from its migration store (``storage.backup``) and issue evidence for that backup."""
    version = _stored_version(store)
    published = _publish_backup(
        store, lock=lock, purpose=BackupPurpose.MIGRATION, expected_schema=registry.expected_schema(version)
    )
    return published.record, _issue_verified_backup(store, published)


@dataclass(frozen=True, slots=True)
class MigrationResult:
    from_version: int
    to_version: int
    steps: tuple[str, ...]
    #: The pre-migration backup of this run (``None`` when nothing had to be migrated).
    backup: BackupRecord | None = field(default=None, compare=False)


@dataclass(frozen=True, slots=True)
class MigrationAssessment:
    """What a project needs (Stage A7.2c): the version it is at and the version this build migrates to. Content-free."""

    from_version: int
    to_version: int

    @property
    def needs_migration(self) -> bool:
        return self.from_version != self.to_version


# --- entry points -------------------------------------------------------------------------------------------------


def assess_migration(
    path: Path, *, lock: ProjectLock, policy: ConnectionPolicy = PROJECT_POLICY
) -> MigrationAssessment:
    """Whether ``path`` can be migrated by this build, without changing anything (Stage A7.2c).

    The read-only first half of ``migrate_project``, with the same code: every opening safeguard, the exact schema of
    the file's own version, ``integrity_check``, ``foreign_key_check``, one project row and, for a source older than
    the current version, the application checker of *that* version (``MIGRATION_PRECONDITION_FAILED`` and the other
    typed errors of ``migrate_project``). It takes **no backup**, issues no evidence and writes nothing. A newer
    version is refused (``FUTURE_SCHEMA_VERSION``) like in ``migrate_project``. The answer is advisory: the caller must
    still call ``migrate_project``, which revalidates everything under the lock it holds then.
    """
    return _assess(path, PRODUCTION_MIGRATIONS, lock=lock, policy=policy)


def _assess(
    path: Path, registry: MigrationRegistry, *, lock: ProjectLock, policy: ConnectionPolicy
) -> MigrationAssessment:
    """Internal: ``assess_migration`` along ``registry`` (production, or a test-only registry in tests)."""
    store, _project_id = _open_for_migration(path, registry, lock=lock, policy=policy)
    try:
        source = _opened_version(store)
        if source != registry.latest:
            _check_source(store, registry, source)
        return MigrationAssessment(source, registry.latest)
    finally:
        store.close()


def migrate_project(path: Path, *, lock: ProjectLock, policy: ConnectionPolicy = PROJECT_POLICY) -> MigrationResult:
    """Bring a project to ``CURRENT_SCHEMA_VERSION`` with the production chain (see the module docstring).

    A project already at the current version is left untouched. A v1 project is migrated to v2 behind a verified
    backup. Afterwards the caller opens the project with ``open_project`` as usual.
    """
    return _migrate(path, PRODUCTION_MIGRATIONS, lock=lock, policy=policy)


def _migrate(
    path: Path, registry: MigrationRegistry, *, lock: ProjectLock, policy: ConnectionPolicy
) -> MigrationResult:
    """Internal: migrate ``path`` along ``registry`` (production, or a test-only registry in tests) under ``lock``."""
    store, _project_id = _open_for_migration(path, registry, lock=lock, policy=policy)
    try:
        source = _opened_version(store)
        if source == registry.latest:
            return MigrationResult(source, source, ())
        record, evidence = _take_pre_migration_backup(store, registry, lock=lock)
        return replace(_migrate_with_evidence(store, registry, evidence), backup=record)
    finally:
        store.close()


def _migrate_with_evidence(
    store: ProjectStore, registry: MigrationRegistry, evidence: VerifiedBackup | None
) -> MigrationResult:
    """Internal: validate the source for its version, then run the steps behind the evidence gate."""
    source = _stored_version(store)
    steps = registry.steps(source, registry.latest)
    _require_evidence_shape(evidence)
    _check_source(store, registry, source)
    reached = source
    done: list[str] = []
    held: int | None = None
    try:
        for position, step in enumerate(steps):
            try:
                opened = _apply_step(store, registry, step, evidence=evidence, first=position == 0)
            except BaseException as exc:
                if position == 0:
                    raise
                _raise_with_progress(exc, reached, step)
            if opened is not None:
                held = opened
            reached = step.to_version
            done.append(step.name)
    finally:
        if held is not None:
            os.close(held)  # the backup stayed held (not writable, renamable or deletable) for the whole run
    return MigrationResult(source, reached, tuple(done))


def _open_for_migration(
    path: Path, registry: MigrationRegistry, *, lock: ProjectLock, policy: ConnectionPolicy
) -> tuple[ProjectStore, str]:
    """Internal: open a project at any version the registry knows, after every opening safeguard. Never writes.

    Returns the store and the project id. Refuses (and closes) on a schema other than the file's own version, a
    failed ``integrity_check``, foreign-key violations or a missing project row.
    """
    store = open_existing(path, lock=lock, max_user_version=registry.latest, policy=policy)
    try:
        version = _opened_version(store)
        with store.read() as read:
            _require_schema(read, registry, version, phase="source")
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


def _stored_version(store: ProjectStore) -> int:
    """The ``user_version`` stored now (the header read at opening is stale once a step has committed)."""
    with store.read() as read:
        return _user_version(read)


def _opened_version(store: ProjectStore) -> int:
    header = store.header
    if header is None:  # pragma: no cover - open_existing always records the header
        raise InternalError(ErrorCode.INTERNAL, detail={"reason": "missing_header"})
    return header.user_version


# --- source validation (separate from the backup) -----------------------------------------------------------------


def _precondition(reason: str, **extra: DetailValue) -> IntegrityError:
    return IntegrityError(ErrorCode.MIGRATION_PRECONDITION_FAILED, detail={"reason": reason, **extra})


def _check_source(store: ProjectStore, registry: MigrationRegistry, version: int) -> None:
    """The source must pass the application checker of *its* version: complete, no corruption, no violation.

    Review findings are accepted. A missing checker, an incomplete or failing run, or a report that is not a full
    check refuses the migration; an unavailable check is never taken as proof of health. Nothing is written.
    """
    check = registry.source_check(version)
    if check is None:
        raise _precondition("application_check_unavailable", source_version=version)
    try:
        report = check(store)
    except AppError as exc:
        raise _precondition("application_check_error", cause=exc.code.value) from None
    if type(report) is not IntegrityReport or report.level != "full" or not report.complete:
        raise _precondition("application_check_incomplete")
    corruption = sum(1 for v in report.violations if v.severity is Severity.CORRUPTION)
    if corruption:
        raise _precondition("corruption", findings=corruption)
    violations = sum(1 for v in report.violations if v.severity is Severity.VIOLATION)
    if violations:
        raise _precondition("application_violations", findings=violations)


# --- one step -------------------------------------------------------------------------------------------------------


def _apply_step(
    store: ProjectStore,
    registry: MigrationRegistry,
    step: Migration,
    *,
    evidence: VerifiedBackup | None,
    first: bool,
) -> int | None:
    """One step in one transaction. For the first step, returns the descriptor holding the backup artifact."""
    held: int | None = None
    try:
        with store.transaction() as tx:  # BEGIN IMMEDIATE: no other connection can commit until this step ends
            version = _user_version(tx)
            if version != step.from_version:
                raise IntegrityError(
                    ErrorCode.MIGRATION_PRECONDITION_FAILED,
                    detail={"reason": "user_version", "found": version, "expected": step.from_version},
                )
            _require_schema(tx, registry, step.from_version, phase="source")
            if first:
                held = _verify_evidence(evidence, store=store, tx=tx)
            else:
                _check_unchanged(evidence, store=store, tx=tx)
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
    except BaseException:
        if held is not None:
            os.close(held)
        raise
    return held


def _raise_with_progress(exc: BaseException, reached: int, step: Migration) -> NoReturn:
    """A later step failed: the project legitimately stays at ``reached``. Say so, keeping the error's type."""
    if isinstance(exc, AppError):
        detail: dict[str, DetailValue] = {**exc.detail, "reached_version": reached, "failed_step": step.name}
        if exc.code is ErrorCode.COMMIT_OUTCOME_UNKNOWN:
            detail["next_version_uncertain"] = True
        raise type(exc)(exc.code, entity_ids=exc.entity_ids, detail=detail) from None
    exc.add_note(f"migration reached_version={reached} failed_step={step.name}")
    raise exc


def _foreign_key_violations(q: ReadTransaction | WriteTransaction) -> int:
    """Rows that break a foreign key, including violations deferred to COMMIT (checked before it)."""
    return len(q.query("SELECT * FROM pragma_foreign_key_check"))


def _user_version(q: ReadTransaction | WriteTransaction) -> int:
    value = q.query("SELECT * FROM pragma_user_version")[0][0]
    if type(value) is not int:  # pragma: no cover - SQLite always reports an integer
        raise IntegrityError(ErrorCode.INCONSISTENT_HEADER, detail={"field": "user_version"})
    return value


def _data_version(q: WriteTransaction) -> int:
    value = q.query("SELECT * FROM pragma_data_version")[0][0]
    if type(value) is not int:  # pragma: no cover - SQLite always reports an integer
        raise IntegrityError(ErrorCode.INCONSISTENT_HEADER, detail={"field": "data_version"})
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


# --- the evidence gate ----------------------------------------------------------------------------------------------


def _require_evidence_shape(evidence: VerifiedBackup | None) -> VerifiedBackup:
    """Evidence must exist and be the very object this module issued (not built, copied or forged by a caller)."""
    if evidence is None:
        raise ValidationError(ErrorCode.BACKUP_EVIDENCE_REQUIRED)
    if type(evidence) is not VerifiedBackup or getattr(evidence, "_key", None) is not _EVIDENCE_KEY:
        raise InternalError(ErrorCode.BACKUP_EVIDENCE_INVALID, detail={"reason": "not_issued"})
    with _EVIDENCE_GUARD:
        if _ISSUED.get(evidence.serial) is not evidence:
            raise InternalError(ErrorCode.BACKUP_EVIDENCE_INVALID, detail={"reason": "not_issued"})
    return evidence


def _mismatch(reason: str) -> ValidationError:
    return ValidationError(ErrorCode.BACKUP_EVIDENCE_MISMATCH, detail={"reason": reason})


def _verify_evidence(evidence: VerifiedBackup | None, *, store: ProjectStore, tx: WriteTransaction) -> int:
    """Verify and consume the evidence under the write lock, before any change. Returns the held artifact."""
    evidence = _require_evidence_shape(evidence)
    with _EVIDENCE_GUARD:
        if evidence.serial in _CONSUMED:
            raise InternalError(ErrorCode.BACKUP_EVIDENCE_INVALID, detail={"reason": "already_used"})
        _CONSUMED.add(evidence.serial)
    if evidence.store_token != store.token:
        raise _mismatch("store_session")
    if tx.query("SELECT id FROM project_info") != [(evidence.project_id,)]:
        raise _mismatch("project_id")
    if _user_version(tx) != evidence.source_version:
        raise _mismatch("source_version")
    if _data_version(tx) != evidence.source_data_version:
        raise _mismatch("changed_since_backup")
    project = store.path
    if project is None:  # pragma: no cover - a migration store always has its path
        raise _mismatch("project_file_replaced")
    header = read_header(project)
    sidecars = find_sidecars(project)
    if header.change_counter != evidence.source_change_counter or header.is_wal or sidecars.wal or sidecars.shm:
        raise _mismatch("changed_since_backup")
    try:
        current = identity_of(os.lstat(project))
    except OSError:
        raise _mismatch("project_file_replaced") from None
    if current != evidence.source_identity or current != store.identity:
        raise _mismatch("project_file_replaced")
    return _hold_artifact(evidence, project)


def _hold_artifact(evidence: VerifiedBackup, project: Path) -> int:
    """Open the backup so nobody can write, rename or delete it, and check it is still the recorded artifact."""
    artifact = evidence.backup_path
    if not is_backup_file_name(artifact.name) or not same_project_path(artifact.parent, backup_folder_for(project)):
        raise _mismatch("artifact_relocated")
    try:
        fd = open_held_reader(artifact)
    except FileNotFoundError:
        raise _mismatch("artifact_missing") from None
    except PermissionError:
        raise _mismatch("artifact_in_use") from None
    except OSError:
        raise _mismatch("artifact_unreadable") from None
    try:
        info = os.fstat(fd)
        if is_reparse_point(info) or not stat.S_ISREG(info.st_mode) or identity_of(info) != evidence.backup_identity:
            raise _mismatch("artifact_replaced")
        try:
            size, digest = sha256_of_descriptor(fd)
        except OSError:
            raise _mismatch("artifact_unreadable") from None
        if (size, digest) != (evidence.backup_size, evidence.backup_sha256):
            raise _mismatch("artifact_changed")
    except BaseException:
        os.close(fd)
        raise
    return fd


def _check_unchanged(evidence: VerifiedBackup | None, *, store: ProjectStore, tx: WriteTransaction) -> None:
    """Between steps: no other connection committed and the project file is the same file object."""
    evidence = _require_evidence_shape(evidence)
    if _data_version(tx) != evidence.source_data_version:
        raise _precondition("source_changed_during_migration")
    project = store.path
    try:
        current = identity_of(os.lstat(project)) if project is not None else None
    except OSError:
        current = None
    if current != evidence.source_identity:
        raise _precondition("source_changed_during_migration")
