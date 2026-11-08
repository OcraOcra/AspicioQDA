"""ProjectSession: creation, opening, closing, refusals and the change-gated backup on opening (Stage 5.1)."""

import sqlite3
import threading
from pathlib import Path

import pytest

from aspicioqda.app import session as session_module
from aspicioqda.app.commands import import_text_document
from aspicioqda.app.session import (
    BackupOutcome,
    ProjectSession,
    RefusalKind,
    SessionOpened,
    SessionRefused,
    refusal_for,
)
from aspicioqda.domain.errors import (
    AppError,
    ErrorCode,
    IntegrityError,
    InternalError,
    StorageError,
    UnsupportedContent,
)
from aspicioqda.storage import schema
from aspicioqda.storage.backup import inspect_backups
from aspicioqda.storage.locking import acquire_project_lock
from aspicioqda.text.limits import TextLimits

LIMITS = TextLimits(max_input_bytes=1_000_000, max_code_points=1_000_000)
SECRET_PROJECT = "Entrevistas confidenciales Participante 7"
SECRET_AUTHOR = "Investigadora Secreta Rojas"


def raw_sql(path: Path, *statements: str) -> None:
    """A plain test connection on a closed project (for states the services must never produce themselves)."""
    conn = sqlite3.connect(path, autocommit=True)
    try:
        for statement in statements:
            conn.execute(statement)
    finally:
        conn.close()


def opened(result: object) -> SessionOpened:
    assert isinstance(result, SessionOpened), result
    return result


def refused(result: object) -> SessionRefused:
    assert isinstance(result, SessionRefused), result
    return result


def test_create_close_reopen_and_lock_ownership(project_path: Path) -> None:
    created = opened(ProjectSession.create(project_path, project_name=SECRET_PROJECT, author_name=SECRET_AUTHOR))
    session = created.session
    assert created.backup is BackupOutcome.NOT_ATTEMPTED
    assert session.project.name == SECRET_PROJECT and session.author_id == session.project.created_by
    assert refused(ProjectSession.open(project_path)).refusal.kind is RefusalKind.LOCKED  # this session holds it
    session.close()
    session.close()  # idempotent
    assert not session.is_open
    with acquire_project_lock(project_path, retry_seconds=0):  # the lock was released
        pass
    again = opened(ProjectSession.open(project_path))
    try:
        assert again.backup is BackupOutcome.CREATED and again.warnings == ()
        assert again.session.project == created.session._project
    finally:
        again.session.close()


def test_a_closed_session_refuses_every_use(session: ProjectSession, write_source: object) -> None:
    session.close()
    for use in (lambda: session.project, lambda: session.author_id, session.ensure_pre_import_backup):
        with pytest.raises(InternalError) as caught:
            use()
        assert caught.value.detail["reason"] == "session_closed"


def test_a_session_belongs_to_its_thread(session: ProjectSession) -> None:
    errors: list[BaseException] = []

    def other() -> None:
        try:
            session.close()
        except BaseException as exc:
            errors.append(exc)

    thread = threading.Thread(target=other)
    thread.start()
    thread.join()
    assert len(errors) == 1 and isinstance(errors[0], InternalError) and errors[0].code is ErrorCode.WRONG_THREAD
    assert session.is_open


def test_the_session_cannot_be_constructed_directly(session: ProjectSession) -> None:
    with pytest.raises(InternalError):
        ProjectSession(session._lock, session._store, session._project, session._author_id, _key=object())


# --- refusals ---------------------------------------------------------------------------------------------------


def _closed_project(project_path: Path) -> Path:
    opened(ProjectSession.create(project_path, project_name="p", author_name="a")).session.close()
    return project_path


@pytest.mark.parametrize(
    ("setup", "kind", "code", "reason"),
    [
        ("missing", RefusalKind.NOT_FOUND, "NOT_FOUND", None),
        ("journal", RefusalKind.RECOVERY_REQUIRED, "RECOVERY_REQUIRED", "rollback_journal_present"),
        ("marker", RefusalKind.RECOVERY_PENDING, "RECOVERY_REQUIRED", "recovery_pending"),
        ("future", RefusalKind.FUTURE_VERSION, "FUTURE_SCHEMA_VERSION", None),
        ("older", RefusalKind.MIGRATION_REQUIRED, "MIGRATION_REQUIRED", None),
        ("foreign", RefusalKind.NOT_A_PROJECT, None, None),
    ],
)
def test_storage_refusals_are_typed_and_nothing_is_recovered_or_migrated(
    project_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    setup: str,
    kind: RefusalKind,
    code: str | None,
    reason: str | None,
) -> None:
    if setup == "foreign":
        project_path.write_bytes(b"no es un proyecto" * 200)
    elif setup != "missing":
        _closed_project(project_path)
        if setup == "journal":
            Path(f"{project_path}-journal").write_bytes(b"")
        elif setup == "marker":
            Path(f"{project_path}.recovery-pending").write_bytes(b"")
        elif setup == "future":
            raw_sql(project_path, "PRAGMA user_version = 7")
        else:
            monkeypatch.setattr(schema, "CURRENT_SCHEMA_VERSION", schema.CURRENT_SCHEMA_VERSION + 1)  # older file
    before = project_path.read_bytes() if project_path.exists() else None
    refusal = refused(ProjectSession.open(project_path)).refusal
    assert refusal.kind is kind
    if code is not None:
        assert refusal.code == code
    assert refusal.reason == reason or reason is None
    assert (project_path.read_bytes() if project_path.exists() else None) == before  # nothing changed
    with acquire_project_lock(project_path, retry_seconds=0):  # no lock left behind
        pass


def test_creation_refusals(project_path: Path) -> None:
    _closed_project(project_path)
    assert refused(ProjectSession.create(project_path, project_name="p", author_name="a")).refusal.kind is (
        RefusalKind.ALREADY_EXISTS
    )
    other = project_path.with_name("otro.aspicio")
    assert refused(ProjectSession.create(other, project_name="", author_name="a")).refusal.kind is (
        RefusalKind.INVALID_INPUT
    )
    assert not other.exists()


@pytest.mark.parametrize(
    ("error", "kind"),
    [
        (StorageError(ErrorCode.PROJECT_LOCKED), RefusalKind.LOCKED),
        (StorageError(ErrorCode.LOCK_HELD_OTHER_HOST), RefusalKind.LOCKED),
        (
            StorageError(ErrorCode.UNSUPPORTED_LOCATION, detail={"reason": "network_drive"}),
            RefusalKind.UNSUPPORTED_LOCATION,
        ),
        (StorageError(ErrorCode.LOCK_UNAVAILABLE), RefusalKind.ACCESS_DENIED),
        (StorageError(ErrorCode.READ_ONLY), RefusalKind.READ_ONLY),
        (IntegrityError(ErrorCode.DATABASE_CORRUPT, detail={"check": "quick_check"}), RefusalKind.DAMAGED),
        (UnsupportedContent(ErrorCode.UNSUPPORTED_FILE_FORMAT), RefusalKind.NOT_A_PROJECT),
        (StorageError(ErrorCode.IO_FAILURE), RefusalKind.STORAGE_FAILURE),
    ],
)
def test_refusal_mapping(error: AppError, kind: RefusalKind) -> None:
    refusal = refusal_for(error)
    assert (refusal.kind, refusal.code) == (kind, error.code.value)


def test_internal_errors_are_never_turned_into_refusals() -> None:
    with pytest.raises(InternalError):
        refusal_for(InternalError(ErrorCode.WRONG_THREAD))


# --- the change-gated backup on opening (D8-1, D8-3) ---------------------------------------------------------


def test_an_unchanged_project_reuses_its_verified_backup(project_path: Path) -> None:
    _closed_project(project_path)
    first = opened(ProjectSession.open(project_path))
    first.session.close()
    second = opened(ProjectSession.open(project_path))
    second.session.close()
    assert (first.backup, second.backup) == (BackupOutcome.CREATED, BackupOutcome.REUSED)
    with acquire_project_lock(project_path, retry_seconds=0) as lock:
        assert [b.status for b in inspect_backups(project_path, lock=lock).backups] == ["recorded"]  # no duplicate


def test_a_changed_project_or_a_modified_backup_is_not_reused(project_path: Path, write_source: object) -> None:
    _closed_project(project_path)
    opened(ProjectSession.open(project_path)).session.close()
    backup_file = next(p for p in Path(f"{project_path}.backups").iterdir() if p.suffix != ".json")
    data = bytearray(backup_file.read_bytes())
    data[-1] ^= 0xFF
    backup_file.write_bytes(bytes(data))  # same size, other digest: never trusted because its manifest exists
    reopened = opened(ProjectSession.open(project_path))
    try:
        assert reopened.backup is BackupOutcome.CREATED
        source = Path(f"{project_path}.txt")
        source.write_bytes(b"texto")
        import_text_document(reopened.session, source, limits=LIMITS)  # the project changes
    finally:
        reopened.session.close()
    final = opened(ProjectSession.open(project_path))
    final.session.close()
    assert final.backup is BackupOutcome.CREATED  # the earlier backup is stale now: a new one is taken


def test_a_failed_backup_on_opening_is_a_warning_not_a_refusal(
    project_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _closed_project(project_path)

    def no_space(*args: object, **kwargs: object) -> None:
        raise StorageError(ErrorCode.INSUFFICIENT_SPACE, detail={"reason": "backup_space"})

    monkeypatch.setattr(session_module, "create_verified_backup", no_space)
    result = opened(ProjectSession.open(project_path))
    try:
        assert result.backup is BackupOutcome.FAILED
        assert [(w.code, w.reason, w.message_key) for w in result.warnings] == [
            ("INSUFFICIENT_SPACE", "backup_space", "warning.backup_on_open_failed")
        ]
        assert result.session.is_open and result.session.project.name == "p"
    finally:
        result.session.close()


def test_refusals_and_warnings_hold_no_names_or_paths(project_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    secret_folder = project_path.parent / SECRET_PROJECT
    secret_folder.mkdir()
    secret = secret_folder / f"{SECRET_PROJECT}.aspicio"
    opened(ProjectSession.create(secret, project_name=SECRET_PROJECT, author_name=SECRET_AUTHOR)).session.close()
    Path(f"{secret}.recovery-pending").write_bytes(b"")
    refusal = refused(ProjectSession.open(secret)).refusal
    Path(f"{secret}.recovery-pending").unlink()
    monkeypatch.setattr(
        session_module,
        "create_verified_backup",
        lambda *a, **k: (_ for _ in ()).throw(StorageError(ErrorCode.IO_FAILURE, detail={"reason": "x"})),
    )
    warned = opened(ProjectSession.open(secret))
    warned.session.close()
    rendered = " ".join(map(repr, (refusal, warned.warnings, warned.backup)))
    for text in (SECRET_PROJECT, SECRET_AUTHOR, str(project_path.parent), "aspicio"):
        assert text not in rendered
