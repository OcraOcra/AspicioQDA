"""The source-scan rules in tools/check.py must catch the SQLite misuses they exist for (negative probe)."""

import importlib.util
import re
from pathlib import Path
from types import ModuleType

CHECK = Path(__file__).resolve().parents[2] / "tools" / "check.py"


def _load_check() -> ModuleType:
    spec = importlib.util.spec_from_file_location("aspicioqda_check_under_test", CHECK)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _caught(patterns: dict[str, str], line: str) -> bool:
    return any(re.search(pattern, line) for pattern in patterns)


def test_transaction_and_extension_misuse_is_caught() -> None:
    check = _load_check()
    patterns: dict[str, str] = check.FORBIDDEN_IN_SRC
    for line in (
        "conn.commit()",
        "self._conn.rollback()",
        "conn.executescript(SCHEMA)",
        "conn.enable_load_extension(True)",
        "conn.execute('SELECT load_extension(?)', (name,))",
        "conn.execute('PRAGMA writable_schema=ON')",
        "with conn:",
        "with self._conn:",
        "with connection :",
    ):
        assert _caught(patterns, line), line


def test_explicit_transaction_sql_is_not_flagged() -> None:
    check = _load_check()
    patterns: dict[str, str] = check.FORBIDDEN_IN_SRC
    for line in (
        'conn.execute("BEGIN IMMEDIATE")',
        'conn.execute("COMMIT")',
        'conn.execute("ROLLBACK")',
        "with manager.transaction() as tx:",
    ):
        assert not _caught(patterns, line), line


def test_sqlite_connect_is_confined_to_the_connection_module() -> None:
    check = _load_check()
    assert check.SQLITE_CONNECT.search("conn = sqlite3.connect(uri, uri=True, autocommit=True)")
    assert check.SQLITE_CONNECT.search("sqlite3 . connect (path)")
    assert not check.SQLITE_CONNECT.search("conn.execute('SELECT 1')")
    assert check.SQLITE_CONNECT_ALLOWED.parts[-2:] == ("storage", "connection.py")


def test_migration_authorization_internals_are_confined() -> None:
    check = _load_check()
    for line in (
        "evidence = migrations._issue_verified_backup(pid, 1, counter, digest)",
        "from aspicioqda.storage.migrations import _issue_verified_backup",
        "VerifiedBackup(pid, 1, 2, digest, _key=migrations._EVIDENCE_KEY)",
        "migrations._migrate(path, registry, None, policy=policy)",
        "store, pid = _open_for_migration(path, registry, policy=policy)",
    ):
        assert check.MIGRATION_INTERNALS.search(line), line
    for line in ("result = migrate_project(path, evidence)", "PRODUCTION_MIGRATIONS.latest"):
        assert not check.MIGRATION_INTERNALS.search(line), line
    assert {p.parts[-2:] for p in check.MIGRATION_INTERNALS_ALLOWED} == {("storage", "migrations.py")}


def test_online_backup_helpers_are_confined() -> None:
    check = _load_check()
    for line in (
        "target, owned = create_backup_target(partial)",
        "connection.run_online_backup(store, target, timeout_seconds=1)",
        "reader = open_backup_for_verification(path, max_user_version=1)",
    ):
        assert check.BACKUP_INTERNALS.search(line), line
    for line in ("record = create_verified_backup(store, lock=lock, purpose=p)", "inspect_backups(path, lock=lock)"):
        assert not check.BACKUP_INTERNALS.search(line), line
    assert {p.parts[-2:] for p in check.BACKUP_INTERNALS_ALLOWED} == {
        ("storage", "connection.py"),
        ("storage", "backup.py"),
    }
    # Step 4.2a never issues migration evidence: the issuer stays confined to the migration module.
    assert check.SRC / "aspicioqda" / "storage" / "backup.py" not in check.MIGRATION_INTERNALS_ALLOWED


def test_migration_evidence_internals_and_publication_are_confined() -> None:
    check = _load_check()
    for line in (
        "record, evidence = migrations._take_pre_migration_backup(store, registry, lock=lock)",
        "result = _migrate_with_evidence(store, registry, evidence)",
        "fd = _verify_evidence(evidence, store=store, tx=tx)",
        "_CONSUMED.add(serial)",
        "_ISSUED[serial] = evidence",
    ):
        assert check.MIGRATION_INTERNALS.search(line), line
    assert check.PUBLISH_INTERNAL.search("published = backup._publish_backup(store, lock=lock, purpose=p)")
    assert not check.PUBLISH_INTERNAL.search("record = create_verified_backup(store, lock=lock, purpose=p)")
    assert {p.parts[-2:] for p in check.PUBLISH_INTERNAL_ALLOWED} == {
        ("storage", "backup.py"),
        ("storage", "migrations.py"),
    }


def test_recovery_connections_are_confined() -> None:
    check = _load_check()
    for line in ("verdict, probe = probe_hot_journal(project)", "connection.run_recovery_rollback(project)"):
        assert check.RECOVERY_INTERNALS.search(line), line
    assert check.RECOVERY_INTERNALS.search("store = open_pending_for_verification(project, lock=lock, marker=m)")
    assert not check.RECOVERY_INTERNALS.search("outcome = recover_project(path, lock=lock, authorization=a)")
    assert {p.parts[-2:] for p in check.RECOVERY_INTERNALS_ALLOWED} == {
        ("storage", "connection.py"),
        ("storage", "recovery.py"),
    }


def test_recovery_markers_change_only_in_the_recovery_procedure() -> None:
    check = _load_check()
    for line in ("marker = publish_marker(project, name, now)", "removed = remove_marker(project, expected)"):
        assert check.MARKER_INTERNALS.search(line), line
    assert not check.MARKER_INTERNALS.search("refuse_if_pending(local)")
    assert {p.parts[-2:] for p in check.MARKER_INTERNALS_ALLOWED} == {
        ("storage", "recovery_marker.py"),
        ("storage", "recovery.py"),
    }


def test_journal_relocation_is_confined_to_the_inert_resolution() -> None:
    check = _load_check()
    for line in ("fd = open_for_relocation(journal_path)", "rename_open_file_no_replace(fd, target)"):
        assert check.RELOCATION_INTERNALS.search(line), line
    assert not check.RELOCATION_INTERNALS.search("fd = open_held_reader(journal_path)")
    assert {p.parts[-2:] for p in check.RELOCATION_INTERNALS_ALLOWED} == {
        ("storage", "fsops.py"),
        ("storage", "recovery.py"),
    }


def test_only_the_allowed_qt_modules_are_imported() -> None:
    check = _load_check()
    assert check.qt_modules("from PySide6.QtWidgets import QPlainTextEdit") == {"QtWidgets"}
    assert check.qt_modules("from PySide6 import QtCore, QtGui") == {"QtCore", "QtGui"}
    assert check.qt_modules("import PySide6.QtNetwork") == {"QtNetwork"}
    assert check.qt_modules("from PySide6.QtWebEngineCore import X") == {"QtWebEngineCore"}
    assert check.qt_modules("import PySide6") == {""}
    assert check.qt_modules("from aspicioqda.ui import messages") is None
    assert {"QtCore", "QtGui", "QtWidgets"} == check.QT_ALLOWED_SRC
    assert check.QT_ALLOWED_SRC | {"QtTest"} == check.QT_ALLOWED_TESTS
