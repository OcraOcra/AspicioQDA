"""Consent-based migration of an older project through the main window (Stage A7.2c; offscreen, synthetic data).

Every project here is a genuine schema-v1 file built by the production creation code under ``tmp_path``; no researcher
project is ever used. The real session worker thread runs the migration; the prompts are scripted.
"""

import sqlite3
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from tests.storage.migration_support import create_v1_project, create_v2_project
from tests.storage.test_schema_v2 import fill_documents, fill_groups_and_values

from aspicioqda.domain.errors import ErrorCode, StorageError
from aspicioqda.domain.ids import AuthorId, ProjectId
from aspicioqda.domain.records import Author, ProjectInfo, Timestamp
from aspicioqda.storage import migrations
from aspicioqda.storage.backup import BackupPurpose, inspect_backups
from aspicioqda.storage.header import read_header
from aspicioqda.storage.integrity import EntityKind, IntegrityReport, Violation, ViolationCode
from aspicioqda.storage.locking import acquire_project_lock
from aspicioqda.storage.migrations import MigrationRegistry
from aspicioqda.ui import messages
from aspicioqda.ui.main_window import MainWindow
from aspicioqda.ui.worker import ErrorInfo, MigrateAndOpenProject, MigrationNeeded

type Wait = Callable[[Callable[[], bool]], None]

AUTHOR = AuthorId("0b4f6c1e-2d3a-4b5c-8d9e-0f1a2b3c4d5e")
STAMP = Timestamp("2026-11-04T09:15:00.250Z")


def make_v1(path: Path) -> Path:
    """A synthetic schema-v1 project with two documents, a quotation, codes and codings."""
    info = ProjectInfo(
        ProjectId("6b0f2c7e-8d9a-4b12-a354-6f708192a3b4"), "Proyecto sintetico", "", STAMP, AUTHOR, STAMP, AUTHOR
    )
    lock = acquire_project_lock(path, retry_seconds=0)
    try:
        create_v1_project(path, info, Author(AUTHOR, "Autoria sintetica"), lock=lock).close()
        fill_documents(path, lock, 1)
    finally:
        lock.release()
    return path


def make_v2(path: Path) -> Path:
    """A synthetic schema-v2 project with documents, groups, attributes and values."""
    info = ProjectInfo(
        ProjectId("6b0f2c7e-8d9a-4b12-a354-6f708192a3b4"), "Proyecto sintetico", "", STAMP, AUTHOR, STAMP, AUTHOR
    )
    lock = acquire_project_lock(path, retry_seconds=0)
    try:
        create_v2_project(path, info, Author(AUTHOR, "Autoria sintetica"), lock=lock).close()
        fill_documents(path, lock, 2)
    finally:
        lock.release()
    fill_groups_and_values(path)
    return path


def sql(path: Path, *statements: str) -> None:
    conn = sqlite3.connect(path, autocommit=True)
    try:
        for statement in statements:
            conn.execute(statement)
    finally:
        conn.close()


def lock_is_free(path: Path) -> bool:
    with acquire_project_lock(path, retry_seconds=0):
        return True


def settle(window: MainWindow, wait: Wait) -> None:
    wait(lambda: window.idle)


def open_path(window: MainWindow, prompts: Any, wait: Wait, path: Path) -> None:
    prompts.open = path
    window.action_open.trigger()
    settle(window, wait)


def log_names(window: MainWindow) -> list[tuple[str, str]]:
    return [(name, state) for _id, name, state in window.request_log if state in {"completed", "failed", "discarded"}]


class Gate:
    """Holds the migration inside the worker thread until the test lets it go."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.entered = threading.Event()
        self.release = threading.Event()
        real = migrations.migrate_project

        def blocked(*args: Any, **kwargs: Any) -> Any:
            self.entered.set()
            assert self.release.wait(30), "the test never released the migration"
            return real(*args, **kwargs)

        monkeypatch.setattr(migrations, "migrate_project", blocked)


# --- consent --------------------------------------------------------------------------------------------------------


def test_the_consent_text_says_what_will_happen() -> None:
    for from_v, to_v in ((1, 3), (2, 3)):
        text = messages.migration_consent_text(from_v, to_v)
        for part in (
            f"formato de archivo anterior (formato {from_v})",
            f"migrarlo al formato {to_v}",
            "copia de seguridad del formato original",
            "no se modifican",
            "versiones anteriores de AspicioQDA",
            "restaurar",  # no automatic restoration
            "no se modifica y no se abre",  # what declining does
        ):
            assert part in text
    assert len({messages.MIGRATION_ACCEPT, messages.MIGRATION_DECLINE}) == 2


def test_declining_changes_nothing_and_opens_nothing(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path
) -> None:
    path = make_v1(tmp_path / "antiguo.aspicio")
    before = path.read_bytes()
    prompts.migration_answers = [False]
    open_path(window, prompts, wait, path)
    assert len(prompts.migration_texts) == 1 and "formato 1" in prompts.migration_texts[0]
    assert window.status_label.text() == "Sin proyecto abierto" and window.documents.count() == 0
    assert window.banner_kind == "info" and window.banner.text() == messages.MIGRATION_DECLINED
    assert path.read_bytes() == before and read_header(path).user_version == 1
    assert not Path(f"{path}.backups").exists()  # not even a backup: nothing was done
    assert lock_is_free(path)
    assert [name for name, _state in log_names(window)] == ["OpenProject"]  # no migration was ever requested
    assert window.action_open.isEnabled() and window.idle


def test_accepting_migrates_verifies_and_opens_the_project(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path
) -> None:
    path = make_v1(tmp_path / "antiguo.aspicio")
    prompts.migration_answers = [True]
    open_path(window, prompts, wait, path)
    assert window.status_label.text().startswith("Proyecto abierto") and window.documents.count() == 2
    assert window.banner_kind == "info" and "migr" in window.banner.text() and "-migration-v1-" in window.banner.text()
    assert read_header(path).user_version == 3
    lifecycle = [(n, s) for n, s in log_names(window) if n in {"OpenProject", "MigrateAndOpenProject"}]
    assert lifecycle == [("OpenProject", "completed"), ("MigrateAndOpenProject", "completed")]
    window.action_close.trigger()
    settle(window, wait)
    assert window.status_label.text() == "Sin proyecto abierto"
    with acquire_project_lock(path, retry_seconds=0) as lock:  # also proves the lock was released on closing
        records = [e.record for e in inspect_backups(path, lock=lock).backups if e.record is not None]
    assert {r.purpose for r in records} == {BackupPurpose.MIGRATION, BackupPurpose.OPEN}  # v1 original, then v3


def test_accepting_migrates_a_v2_project_to_v3(window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path) -> None:
    path = make_v2(tmp_path / "antiguo_v2.aspicio")
    prompts.migration_answers = [True]
    open_path(window, prompts, wait, path)
    assert len(prompts.migration_texts) == 1
    assert "formato 2" in prompts.migration_texts[0] and "formato 3" in prompts.migration_texts[0]
    assert window.status_label.text().startswith("Proyecto abierto") and window.documents.count() == 2
    assert window.banner_kind == "info" and "-migration-v2-" in window.banner.text()
    assert read_header(path).user_version == 3
    window.action_close.trigger()
    settle(window, wait)
    assert lock_is_free(path)


def test_reopening_the_migrated_project_and_opening_a_v2_project_never_prompt(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path
) -> None:
    path = make_v1(tmp_path / "antiguo.aspicio")
    prompts.migration_answers = [True]
    open_path(window, prompts, wait, path)
    window.action_close.trigger()
    settle(window, wait)
    assert len(prompts.migration_texts) == 1
    open_path(window, prompts, wait, path)  # the migrated project: a plain opening
    assert window.status_label.text().startswith("Proyecto abierto") and len(prompts.migration_texts) == 1
    window.action_close.trigger()
    settle(window, wait)
    fresh = tmp_path / "nuevo.aspicio"  # a project created by this build is v2 from the start
    prompts.new = (fresh, "Proyecto", "Autoria")
    window.action_new.trigger()
    settle(window, wait)
    window.action_close.trigger()
    settle(window, wait)
    open_path(window, prompts, wait, fresh)
    assert window.status_label.text().startswith("Proyecto abierto") and len(prompts.migration_texts) == 1


# --- projects that cannot be offered a migration --------------------------------------------------------------------


def test_an_invalid_v1_source_is_refused_without_asking(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path
) -> None:
    path = make_v1(tmp_path / "danado.aspicio")
    sql(path, "UPDATE source_revision SET original_sha256 = '" + "0" * 64 + "'")
    before = path.read_bytes()
    prompts.migration_answers = [True]  # would agree, but is never asked
    open_path(window, prompts, wait, path)
    assert prompts.migration_texts == [] and window.status_label.text() == "Sin proyecto abierto"
    assert window.banner_kind == "refusal" and messages.REFUSALS["damaged"] in window.banner.text()
    assert path.read_bytes() == before and not Path(f"{path}.backups").exists() and lock_is_free(path)


def test_a_newer_version_is_refused_without_asking(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path
) -> None:
    path = make_v1(tmp_path / "futuro.aspicio")
    sql(path, "PRAGMA user_version = 4")
    before = path.read_bytes()
    prompts.migration_answers = [True]
    open_path(window, prompts, wait, path)
    assert prompts.migration_texts == [] and messages.REFUSALS["future_version"] in window.banner.text()
    assert path.read_bytes() == before and lock_is_free(path)


def test_a_project_that_needs_recovery_is_refused_without_asking(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path
) -> None:
    path = make_v1(tmp_path / "caido.aspicio")
    Path(f"{path}-journal").write_bytes(b"")  # what a crash leaves behind
    prompts.migration_answers = [True]
    open_path(window, prompts, wait, path)
    assert prompts.migration_texts == [] and messages.REFUSALS["recovery_required"] in window.banner.text()
    assert read_header(path).user_version == 1 and lock_is_free(path)


# --- failures after consent -----------------------------------------------------------------------------------------


def test_a_failed_backup_leaves_the_project_as_it_was(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path
) -> None:
    path = make_v1(tmp_path / "antiguo.aspicio")
    Path(f"{path}.backups").write_bytes(b"not a folder")  # the backup folder cannot be created
    before = path.read_bytes()
    prompts.migration_answers = [True]
    open_path(window, prompts, wait, path)
    assert len(prompts.migration_texts) == 1  # the assessment takes no backup, so the offer was made
    assert window.banner_kind == "refusal" and messages.REFUSALS["migration_failed"] in window.banner.text()
    assert window.status_label.text() == "Sin proyecto abierto"
    assert path.read_bytes() == before and read_header(path).user_version == 1 and lock_is_free(path)


def test_a_failed_check_after_the_commit_is_reported_as_migrated(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unsound(store: Any) -> IntegrityReport:
        return IntegrityReport(
            "full", (), (Violation(ViolationCode.TEXT_DIGEST_MISMATCH, EntityKind.SOURCE_REVISION),), True
        )

    registry = migrations.PRODUCTION_MIGRATIONS
    checks = dict(registry.source_checks)
    monkeypatch.setattr(
        migrations,
        "PRODUCTION_MIGRATIONS",
        MigrationRegistry(registry.migrations, source_checks=((1, checks[1]), (2, checks[2]), (3, unsound))),
    )
    path = make_v1(tmp_path / "antiguo.aspicio")
    prompts.migration_answers = [True]
    open_path(window, prompts, wait, path)
    assert window.banner_kind == "refusal" and messages.REFUSALS["migrated_unverified"] in window.banner.text()
    assert "no se restaur" in window.banner.text() and window.status_label.text() == "Sin proyecto abierto"
    assert read_header(path).user_version == 3  # the migration committed; the window never claims otherwise
    assert lock_is_free(path) and window.documents.count() == 0
    assert any("-migration-v1-" in p.name for p in Path(f"{path}.backups").iterdir())  # the original is kept


def test_an_uncertain_commit_is_never_retried(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[int] = []

    def uncertain(*args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        raise StorageError(ErrorCode.COMMIT_OUTCOME_UNKNOWN, detail={"cause": "IO_FAILURE"})

    monkeypatch.setattr(migrations, "migrate_project", uncertain)
    path = make_v1(tmp_path / "antiguo.aspicio")
    prompts.migration_answers = [True]
    open_path(window, prompts, wait, path)
    assert calls == [1]
    assert window.banner_kind == "refusal" and messages.REFUSALS["migration_uncertain"] in window.banner.text()
    assert window.status_label.text() == "Sin proyecto abierto" and lock_is_free(path)


def test_step_one_failure_before_commit_keeps_unchanged_wording(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from aspicioqda.storage.transaction import WriteTransaction

    real_execute = WriteTransaction.execute

    def fail_step_one(self: WriteTransaction, text: str, parameters: tuple[Any, ...] = ()) -> int:
        if text.startswith("CREATE TABLE attribute "):
            raise StorageError(ErrorCode.IO_FAILURE, detail={"reason": "injected"})
        return real_execute(self, text, parameters)

    errors: list[ErrorInfo] = []
    window.worker.replied.connect(lambda reply: errors.append(reply.error) if reply.error is not None else None)
    monkeypatch.setattr(WriteTransaction, "execute", fail_step_one)
    path = make_v1(tmp_path / "secreto_paso1.aspicio")
    before = path.read_bytes()
    prompts.migration_answers = [True]
    open_path(window, prompts, wait, path)
    monkeypatch.undo()
    assert len(errors) == 1 and errors[0].reached_version is None
    assert window.banner_kind == "refusal" and messages.REFUSALS["migration_failed"] in window.banner.text()
    assert "no se modific\u00f3" in window.banner.text()
    assert path.read_bytes() == before and read_header(path).user_version == 1 and lock_is_free(path)
    rendered = f"{errors[0]!r} {window.banner.text()}"
    for secret in (str(tmp_path), "secreto_paso1", "Proyecto sintetico", "Autoria sintetica"):
        assert secret not in rendered


def test_step_two_failure_after_v1_to_v2_commit_reports_reached_format_2_truthfully(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from aspicioqda.storage.transaction import WriteTransaction

    real_execute = WriteTransaction.execute

    def fail_step_two(self: WriteTransaction, text: str, parameters: tuple[Any, ...] = ()) -> int:
        if text.startswith("CREATE TABLE memo "):
            raise StorageError(ErrorCode.IO_FAILURE, detail={"reason": "injected"})
        return real_execute(self, text, parameters)

    errors: list[ErrorInfo] = []
    window.worker.replied.connect(lambda reply: errors.append(reply.error) if reply.error is not None else None)
    monkeypatch.setattr(WriteTransaction, "execute", fail_step_two)
    path = make_v1(tmp_path / "secreto_paso2.aspicio")
    prompts.migration_answers = [True]
    open_path(window, prompts, wait, path)
    monkeypatch.undo()
    assert len(errors) == 1 and errors[0].refusal_kind == "migration_failed" and errors[0].reached_version == 2
    assert window.banner_kind == "refusal"
    banner = window.banner.text()
    assert "formato 2" in banner and "no se modific\u00f3" not in banner and "copias de seguridad" in banner
    assert "(IO_FAILURE)" in banner
    assert window.status_label.text() == "Sin proyecto abierto"
    assert read_header(path).user_version == 2 and lock_is_free(path)
    rendered = f"{errors[0]!r} {banner}"
    for secret in (str(tmp_path), "secreto_paso2", "Proyecto sintetico", "Autoria sintetica"):
        assert secret not in rendered


def test_step_two_uncertain_commit_after_v1_to_v2_reports_format_2_and_next_format(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from aspicioqda.storage.transaction import TransactionManager

    real_apply = migrations._apply_step
    real_commit = TransactionManager._commit
    in_step_two = {"active": False}
    uncertain_hits: list[int] = []

    def track_step(store: Any, registry: Any, step: Any, *args: Any, **kwargs: Any) -> Any:
        in_step_two["active"] = step.from_version == 2 and step.to_version == 3
        try:
            return real_apply(store, registry, step, *args, **kwargs)
        finally:
            in_step_two["active"] = False

    def uncertain_on_step_two(self: Any) -> None:
        real_commit(self)
        if in_step_two["active"] and self._conn.execute("PRAGMA database_list").fetchone()[2]:
            uncertain_hits.append(1)
            raise StorageError(ErrorCode.COMMIT_OUTCOME_UNKNOWN, detail={"cause": "injected"})

    errors: list[ErrorInfo] = []
    window.worker.replied.connect(lambda reply: errors.append(reply.error) if reply.error is not None else None)
    monkeypatch.setattr(migrations, "_apply_step", track_step)
    monkeypatch.setattr(TransactionManager, "_commit", uncertain_on_step_two)
    path = make_v1(tmp_path / "secreto_incierto.aspicio")
    prompts.migration_answers = [True]
    open_path(window, prompts, wait, path)
    monkeypatch.undo()
    assert uncertain_hits == [1]
    assert len(errors) == 1 and errors[0].refusal_kind == "migration_uncertain" and errors[0].reached_version == 2
    assert window.banner_kind == "refusal"
    banner = window.banner.text()
    assert "formato 2" in banner and "formato siguiente" in banner and "no se reintent\u00f3" in banner
    assert "(COMMIT_OUTCOME_UNKNOWN)" in banner
    assert window.status_label.text() == "Sin proyecto abierto" and lock_is_free(path)
    rendered = f"{errors[0]!r} {banner}"
    for secret in (str(tmp_path), "secreto_incierto", "Proyecto sintetico", "Autoria sintetica"):
        assert secret not in rendered


# --- lifecycle, exclusivity and stale replies ----------------------------------------------------------------------


def test_nothing_else_can_change_the_project_while_it_migrates(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gate = Gate(monkeypatch)
    path = make_v1(tmp_path / "antiguo.aspicio")
    prompts.migration_answers = [True]
    prompts.open = path
    window.action_open.trigger()
    wait(gate.entered.is_set)  # the worker is inside the migration
    assert window.change_pending and not window.idle
    assert (
        not window.action_open.isEnabled() and not window.action_new.isEnabled() and not window.action_close.isEnabled()
    )
    assert "Migrando" in window.busy_indicator.text()
    submitted = len(window.request_log)
    assert window._may_start_change() is False  # a second change is refused with a message
    window.action_open.trigger()  # even forced, nothing is submitted
    window._offer_migration(MigrationNeeded(path, 1, 2))  # nor a second offer while one is running
    assert len(window.request_log) == submitted and len(prompts.migration_texts) == 1
    assert window.status_label.text() == "Sin proyecto abierto"  # nothing is shown as open before it is verified
    gate.release.set()
    settle(window, wait)
    assert window.status_label.text().startswith("Proyecto abierto") and read_header(path).user_version == 3


def test_closing_the_window_during_the_migration_lets_it_finish_and_releases_the_lock(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gate = Gate(monkeypatch)
    path = make_v1(tmp_path / "antiguo.aspicio")
    prompts.migration_answers = [True]
    prompts.open = path
    window.action_open.trigger()
    wait(gate.entered.is_set)
    threading.Timer(0.3, gate.release.set).start()  # lets the migration finish while the window waits to close
    window.close()
    assert window.worker.isFinished()
    assert read_header(path).user_version == 3  # a running migration is never interrupted
    assert lock_is_free(path)  # the worker closed the session it had opened, and with it the lock
    assert ("MigrateAndOpenProject", "discarded") in log_names(window)  # the late success reply was not applied
    assert window.status_label.text() == "Sin proyecto abierto"  # ... so no half-open project is shown


def test_stale_replies_never_change_the_state_of_an_open_project(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path
) -> None:
    path = tmp_path / "abierto.aspicio"
    prompts.new = (path, "Proyecto", "Autoria")
    window.action_new.trigger()
    settle(window, wait)
    assert window.status_label.text().startswith("Proyecto abierto")
    banner = (window.banner_kind, window.banner.text())
    stale = ErrorInfo("refusal", "MIGRATION_PRECONDITION_FAILED", "application_violations", "migration_failed")
    window._migration_failed(stale)  # an old failure arrives while another project is open
    assert (window.banner_kind, window.banner.text()) == banner
    window._open_replied(MigrationNeeded(tmp_path / "otro.aspicio", 1, 2))  # an old offer arrives
    assert prompts.migration_texts == [] and window.status_label.text().startswith("Proyecto abierto")
    window.action_close.trigger()
    settle(window, wait)
    assert lock_is_free(path)


def test_each_lifecycle_request_starts_a_new_generation(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path
) -> None:
    path = make_v1(tmp_path / "antiguo.aspicio")
    prompts.migration_answers = [True]
    first = window._generation
    open_path(window, prompts, wait, path)
    assert window._generation == first + 2  # OpenProject, then MigrateAndOpenProject
    done = [(i, n) for i, n, state in window.request_log if state == "completed" and n.endswith("OpenProject")]
    assert [n for _i, n in done] == ["OpenProject", "MigrateAndOpenProject"]
    assert done[0][0] < done[1][0]  # distinct, increasing request identities


def test_a_reply_that_matches_no_pending_request_is_ignored(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path
) -> None:
    from aspicioqda.app.session import BackupOutcome
    from aspicioqda.ui.worker import ProjectOpened, Reply

    path = make_v1(tmp_path / "antiguo.aspicio")
    late_success = Reply(999, MigrateAndOpenProject(path), ProjectOpened("Otro", BackupOutcome.CREATED, (), None), None)
    late_error = Reply(1000, MigrateAndOpenProject(path), None, ErrorInfo("refusal", "X", None, "migration_failed"))
    window._on_reply(late_success)  # nothing was submitted under these identities: nothing may be applied
    window._on_reply(late_error)
    assert window.status_label.text() == "Sin proyecto abierto" and window.banner.text() == ""
    assert not window._project_open and window.documents.count() == 0
    assert read_header(path).user_version == 1
