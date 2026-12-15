"""Application-layer backup listing and restoration (Tier A1).

Synthetic projects and texts only, under pytest's ``tmp_path``. Restoration re-verifies the selected backup, creates a
verified pre-restore backup of the current state, and leaves the project unchanged on every expected refusal.
"""

import shutil
from collections.abc import Callable
from pathlib import Path

import pytest

from aspicioqda.app import session as session_module
from aspicioqda.app.commands import import_text_document
from aspicioqda.app.queries import list_documents
from aspicioqda.app.session import (
    BackupRestored,
    BackupRestoreRefused,
    ProjectSession,
    RefusalKind,
    SessionOpened,
    SessionRefused,
    list_backups,
    restore_backup,
    session_store,
)
from aspicioqda.domain.errors import ErrorCode, StorageError
from aspicioqda.storage.backup import (
    BackupPurpose,
    BackupRecord,
    backup_folder_for,
    create_verified_backup,
)
from aspicioqda.storage.project_file import open_project as real_open

SECRET_PROJECT = "Entrevistas confidenciales Participante 7"


def document_names(session: ProjectSession) -> list[str]:
    return [doc.name for doc in list_documents(session)]


def manual_backup(session: ProjectSession) -> BackupRecord:
    store, _author = session_store(session)
    return create_verified_backup(store, lock=session._lock, purpose=BackupPurpose.MANUAL)


def test_list_backups_and_restore_preserves_current_state_and_is_reversible(
    session: ProjectSession, project_path: Path, write_source: Callable[[str, bytes], Path]
) -> None:
    import_text_document(session, write_source("uno.txt", b"Uno.\n"))
    saved = manual_backup(session)
    import_text_document(session, write_source("dos.txt", b"Dos.\n"))
    assert document_names(session) == ["uno", "dos"]

    entries = list_backups(session)
    entry = next(e for e in entries if e.file_name == saved.file_name)
    assert entry.restorable and entry.status == "recorded" and entry.digest_checked
    assert entry.purpose == "manual" and entry.schema_version == 3
    assert (entry.verification, entry.application_check) == ("application", "passed")
    assert all(SECRET_PROJECT not in repr(e) for e in entries)

    result = restore_backup(session, saved.file_name)
    assert isinstance(result, BackupRestored)
    assert not session.is_open
    restored = result.session
    try:
        assert result.restored_file_name == saved.file_name
        assert result.preserved_backup_file_name != saved.file_name
        assert result.backup is not None
        assert document_names(restored) == ["uno"]
        preserved_entry = next(e for e in list_backups(restored) if e.file_name == result.preserved_backup_file_name)
        assert preserved_entry.restorable and preserved_entry.purpose == "destructive"
        # The old session object is inert: closing it again never releases the new session's lock.
        session.close()
        locked = ProjectSession.open(project_path)
        assert isinstance(locked, SessionRefused) and locked.refusal.kind is RefusalKind.LOCKED
        # Restoring the preserved pre-restore backup brings the later state back.
        back = restore_backup(restored, result.preserved_backup_file_name)
        assert isinstance(back, BackupRestored)
        restored = back.session
        assert document_names(restored) == ["uno", "dos"]
    finally:
        restored.close()


def test_corrupt_backup_and_invalid_names_are_refused_leaving_session_untouched(
    session: ProjectSession, write_source: Callable[[str, bytes], Path]
) -> None:
    import_text_document(session, write_source("uno.txt", b"Uno.\n"))
    saved = manual_backup(session)
    import_text_document(session, write_source("dos.txt", b"Dos.\n"))
    artifact = backup_folder_for(session._lock.project_path) / saved.file_name
    artifact.write_bytes(artifact.read_bytes() + b"dano")
    before = sorted(p.name for p in backup_folder_for(session._lock.project_path).iterdir())

    result = restore_backup(session, saved.file_name)
    assert isinstance(result, BackupRestoreRefused)
    assert result.session is session and session.is_open
    assert result.refusal.code == "BACKUP_VERIFICATION_FAILED" and result.refusal.reason == "backup_modified"
    assert result.refusal.kind is RefusalKind.DAMAGED
    assert document_names(session) == ["uno", "dos"]
    assert sorted(p.name for p in backup_folder_for(session._lock.project_path).iterdir()) == before
    assert SECRET_PROJECT not in repr(result.refusal) and str(session._lock.project_path) not in repr(result.refusal)

    invalid = restore_backup(session, "../fuera.aqda-backup")
    assert isinstance(invalid, BackupRestoreRefused) and invalid.session is session
    assert invalid.refusal.code == "INVALID_FILE_NAME" and invalid.refusal.kind is RefusalKind.INVALID_INPUT
    missing_name = saved.file_name.replace("-manual-", "-open-")
    missing = restore_backup(session, missing_name)
    assert isinstance(missing, BackupRestoreRefused) and missing.session is session
    assert missing.refusal.code == "NOT_FOUND" and missing.refusal.reason == "backup_missing"
    assert document_names(session) == ["uno", "dos"]


def test_failed_pre_restore_backup_refuses_without_changing_the_project(
    session: ProjectSession,
    write_source: Callable[[str, bytes], Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import_text_document(session, write_source("uno.txt", b"Uno.\n"))
    saved = manual_backup(session)
    import_text_document(session, write_source("dos.txt", b"Dos.\n"))
    folder = backup_folder_for(session._lock.project_path)
    before = sorted(p.name for p in folder.iterdir())

    def no_space(*args: object, **kwargs: object) -> BackupRecord:
        raise StorageError(ErrorCode.INSUFFICIENT_SPACE, detail={"reason": "below_provisional_minimum"})

    monkeypatch.setattr(session_module, "create_verified_backup", no_space)
    result = restore_backup(session, saved.file_name)
    assert isinstance(result, BackupRestoreRefused)
    assert result.session is session and session.is_open
    assert result.refusal.code == "INSUFFICIENT_SPACE" and result.refusal.reason == "pre_restore_backup"
    assert document_names(session) == ["uno", "dos"]
    assert sorted(p.name for p in folder.iterdir()) == before


def test_backup_from_another_project_is_refused_as_mismatch(
    session: ProjectSession, project_path: Path, write_source: Callable[[str, bytes], Path], tmp_path: Path
) -> None:
    import_text_document(session, write_source("uno.txt", b"Uno.\n"))
    import_text_document(session, write_source("dos.txt", b"Dos.\n"))
    other_path = tmp_path / "otro.aspicio"
    other_open = ProjectSession.create(other_path, project_name="Otro", author_name="Otra")
    assert isinstance(other_open, SessionOpened)
    other = other_open.session
    try:
        import_text_document(other, write_source("ajeno.txt", b"Ajeno.\n"))
        foreign = manual_backup(other)
    finally:
        other.close()
    source_folder = backup_folder_for(other_path)
    target_folder = backup_folder_for(project_path)
    shutil.copyfile(source_folder / foreign.file_name, target_folder / foreign.file_name)
    shutil.copyfile(source_folder / f"{foreign.file_name}.json", target_folder / f"{foreign.file_name}.json")
    listed = next(entry for entry in list_backups(session) if entry.file_name == foreign.file_name)
    assert listed.status == "recorded" and listed.restorable is False
    result = restore_backup(session, foreign.file_name)
    assert isinstance(result, BackupRestoreRefused)
    assert result.session is session and session.is_open
    assert result.refusal.code == "CONSTRAINT_VIOLATION" and result.refusal.reason == "backup_project_mismatch"
    assert result.refusal.kind is RefusalKind.INVALID_INPUT
    assert document_names(session) == ["uno", "dos"]


def test_open_failure_after_restore_rolls_back_to_preserved_backup(
    session: ProjectSession,
    write_source: Callable[[str, bytes], Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import_text_document(session, write_source("uno.txt", b"Uno.\n"))
    saved = manual_backup(session)
    import_text_document(session, write_source("dos.txt", b"Dos.\n"))
    calls = {"n": 0}

    def flaky_open(*args: object, **kwargs: object) -> object:
        calls["n"] += 1
        if calls["n"] == 1:
            raise StorageError(ErrorCode.IO_FAILURE, detail={"reason": "injected_open"})
        return real_open(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(session_module, "open_project", flaky_open)
    result = restore_backup(session, saved.file_name)
    assert isinstance(result, BackupRestoreRefused)
    assert result.session is not None and result.session.is_open
    assert result.refusal.code == "IO_FAILURE" and result.refusal.reason == "injected_open"
    assert calls["n"] == 2
    try:
        assert document_names(result.session) == ["uno", "dos"]
        assert saved.file_name in [entry.file_name for entry in list_backups(result.session)]
    finally:
        result.session.close()
