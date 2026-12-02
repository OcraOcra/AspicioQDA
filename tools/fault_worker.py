"""Child process of the Stage 4.4a crash-fault harness (``tools/fault_harness.py``). Not a test module.

Started only by the harness, suspended, inside the harness's own Windows job object:
``python -I tools/fault_worker.py <scenario> <project path> <variant>``. Protocol (one line each, stdout):

- ``READY <pid>``, then it waits for ``GO`` on stdin;
- the scenario runs through the production storage API on a disposable synthetic project. At its checkpoint it prints
  ``AT <checkpoint>`` and blocks reading stdin: the harness terminates the job there. ``CONTINUE`` lets it proceed;
- ``DONE <code>`` (``ok`` or the application error code) when a scenario without a checkpoint ends.

Checkpoints are inserted by wrapping production functions *inside this process only*: the code under test is not
changed. Nothing here touches anything but the project path it was given (inside the harness's owned scratch run).
"""

import os
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.domain.errors import AppError, ErrorCode, StorageError
from aspicioqda.domain.ids import AuthorId, ProjectId, new_id
from aspicioqda.domain.records import Author, ProjectInfo, Timestamp
from aspicioqda.storage import backup, migrations, project_file, recovery, schema
from aspicioqda.storage.backup import BackupPurpose, create_verified_backup
from aspicioqda.storage.connection import PROJECT_POLICY
from aspicioqda.storage.integrity import EntityKind, IntegrityReport, Violation, ViolationCode
from aspicioqda.storage.locking import ProjectLock, acquire_project_lock
from aspicioqda.storage.migrations import PRODUCTION_MIGRATIONS, Migration, MigrationRegistry
from aspicioqda.storage.project_file import create_project, open_project
from aspicioqda.storage.transaction import TransactionManager, WriteTransaction

AUTHOR = AuthorId("0b4f6c1e-2d3a-4b5c-8d9e-0f1a2b3c4d5e")
CREATED = Timestamp("2026-11-04T09:15:00.250Z")
#: Synthetic rows big enough to make SQLite spill pages into the project file before COMMIT (default cache 2 MiB).
SPILL_ROWS = 1500
SPILL_TEXT = "x" * 2000

#: Test-only migration chain: production's own chain followed by two synthetic steps, so its versions are relative to
#: ``PRODUCTION_MIGRATIONS.latest`` (1 while production has no migration; nothing here assumes that). The synthetic
#: tables are named ``test_*`` so they can never collide with a production table.
FAULT_BASE = PRODUCTION_MIGRATIONS.latest
FAULT_VERSION_A = FAULT_BASE + 1
FAULT_VERSION_B = FAULT_BASE + 2
STEP_A = Migration(
    FAULT_BASE, FAULT_VERSION_A, "fault_add_probe", ("CREATE TABLE test_probe (id TEXT PRIMARY KEY NOT NULL) STRICT",)
)
STEP_B = Migration(
    FAULT_VERSION_A,
    FAULT_VERSION_B,
    "fault_add_note",
    ("CREATE TABLE test_note (id TEXT PRIMARY KEY NOT NULL) STRICT",),
)


def _check_a(store: Any) -> IntegrityReport:
    """Test-only application checker of the first synthetic version: exactly its schema (as ``tests/storage``'s)."""
    with store.read() as read:
        missing, unexpected, changed = schema.compare_schema(read, TEST_CHAIN.expected_schema(FAULT_VERSION_A))
    violations = (
        (Violation(ViolationCode.SCHEMA_MISMATCH, EntityKind.SCHEMA),) if missing or unexpected or changed else ()
    )
    return IntegrityReport("full", (), violations, True)


TEST_CHAIN = MigrationRegistry(
    (*PRODUCTION_MIGRATIONS.migrations, STEP_A, STEP_B),
    source_checks=(*PRODUCTION_MIGRATIONS.source_checks, (FAULT_VERSION_A, _check_a)),
)


def say(line: str) -> None:
    print(line, flush=True)


def checkpoint(name: str) -> None:
    """Report the checkpoint and wait. The harness terminates the job here; ``CONTINUE`` resumes."""
    say(f"AT {name}")
    if sys.stdin.readline().strip() != "CONTINUE":
        os._exit(3)  # input closed without CONTINUE: stop at once, as if killed (no cleanup runs)


def wrap(
    owner: Any,
    name: str,
    *,
    before: str | None = None,
    after: str | None = None,
    when: Callable[..., bool] | None = None,
) -> None:
    real = getattr(owner, name)

    def wrapper(*args: Any, **kwargs: Any) -> Any:
        active = when is None or when(*args, **kwargs)
        if active and before:
            checkpoint(before)
        result = real(*args, **kwargs)
        if active and after:
            checkpoint(after)
        return result

    setattr(owner, name, wrapper)


def lock_for(project: Path) -> ProjectLock:
    return acquire_project_lock(project, retry_seconds=0)


def write(project: Path, variant: str) -> None:
    """A write transaction through the production API; checkpoint before or after COMMIT."""
    lock = lock_for(project)
    store = open_project(project, lock=lock)
    if variant in {"before_commit", "spilled_before_commit"}:
        wrap(TransactionManager, "_commit", before="before_commit")
    elif variant == "after_commit":
        wrap(TransactionManager, "_commit", after="after_commit")
    rows = SPILL_ROWS if variant == "spilled_before_commit" else 3
    with store.transaction() as tx:
        tx.execute("UPDATE project_info SET description = ?", ("cambio sint\u00e9tico",))
        for _ in range(rows):
            tx.execute("INSERT INTO author (id, display_name) VALUES (?, ?)", (new_id(), SPILL_TEXT))
    say("DONE ok")


def disk_full(project: Path) -> None:
    """Task F: SQLite runs out of pages inside a write transaction (simulated with ``max_page_count``; no disk fill)."""
    lock = lock_for(project)
    store = open_project(project, lock=lock)
    try:
        with store.transaction() as tx:
            pages = tx.query("SELECT * FROM pragma_page_count")[0][0]
            tx.execute(f"PRAGMA max_page_count = {int(pages) + 2:d}")
            for _ in range(SPILL_ROWS):
                tx.execute("INSERT INTO author (id, display_name) VALUES (?, ?)", (new_id(), SPILL_TEXT))
        say("DONE ok")
    except AppError as exc:
        say(f"DONE {exc.code.value}")
    finally:
        store.close()
        lock.release()


def create(project: Path, variant: str) -> None:
    lock = lock_for(project)
    if variant == "before_publish":
        wrap(project_file, "_rename_no_replace", before="before_publish")
    else:
        wrap(project_file, "_rename_no_replace", after="after_publish")
    info = ProjectInfo(ProjectId(new_id()), "Proyecto sint\u00e9tico", "", CREATED, AUTHOR, CREATED, AUTHOR)
    create_project(project, info, Author(AUTHOR, "Autora sint\u00e9tica"), lock=lock).close()
    say("DONE ok")


def make_backup(project: Path, variant: str) -> None:
    lock = lock_for(project)
    store = open_project(project, lock=lock)
    if variant == "before_publish":
        calls = {"n": 0}

        def first(*args: Any) -> bool:
            calls["n"] += 1
            return calls["n"] == 1  # the backup file's rename (the manifest's comes second)

        wrap(backup, "rename_no_replace", before="before_publish", when=first)
    elif variant == "before_manifest":
        wrap(backup, "_write_manifest", before="before_manifest")
    else:
        wrap(backup, "_write_manifest", after="after_manifest")
    create_verified_backup(store, lock=lock, purpose=BackupPurpose.MANUAL)
    say("DONE ok")


def migrate(project: Path, variant: str) -> None:
    lock = lock_for(project)
    second = {"active": False}

    def step_two(store: Any, registry: Any, step: Migration, *args: Any, **kwargs: Any) -> bool:
        if step.from_version == FAULT_VERSION_A:
            second["active"] = True
            return True
        return False

    if variant == "between_steps":
        wrap(migrations, "_apply_step", before="between_steps", when=step_two)
    else:
        wrap(migrations, "_apply_step", when=step_two)
        wrap(TransactionManager, "_commit", before="step_two_before_commit", when=lambda *a, **k: second["active"])
    migrations._migrate(project, TEST_CHAIN, lock=lock, policy=PROJECT_POLICY)
    say("DONE ok")


def migrate_production(project: Path, variant: str) -> None:
    """The real production migration to ``CURRENT_SCHEMA_VERSION`` through ``ProjectSession.migrate_and_open``.

    Variants: ``before_commit`` (checkpoint before COMMIT of the first step), ``after_commit`` (checkpoint after COMMIT
    of the final step), ``after_migration`` (the migration returned; the session has not yet opened or verified the
    project), ``failed_step`` (an I/O error inside the first step), ``uncertain_commit`` (the final step really commits,
    then the commit is reported as unknown: the worst ambiguity), and ``backup_failed`` / ``invalid_source`` (set up by
    the harness). A refusal is reported as ``DONE <kind>:<code>``, a success as ``DONE migrated``."""
    step_state = {"active": False}

    def entering_step(_store: Any, _registry: Any, step: Migration, *args: Any, **kwargs: Any) -> bool:
        step_state["active"] = True
        return True

    def entering_final_step(_store: Any, _registry: Any, step: Migration, *args: Any, **kwargs: Any) -> bool:
        step_state["active"] = step.to_version == schema.CURRENT_SCHEMA_VERSION
        return True

    def in_step(manager: Any, *args: Any, **kwargs: Any) -> bool:
        """The COMMIT of the migration step on the *project file*. Building the expected schema in a private in-memory
        database (``schema.build_schema``) commits too, inside the step; that is not the step's commit."""
        return bool(step_state["active"] and manager._conn.execute("PRAGMA database_list").fetchone()[2])

    if variant == "before_commit":
        wrap(migrations, "_apply_step", when=entering_step)
        wrap(TransactionManager, "_commit", before="before_commit", when=in_step)
    elif variant == "after_commit":
        wrap(migrations, "_apply_step", when=entering_final_step)
        wrap(TransactionManager, "_commit", after="after_commit", when=in_step)
    elif variant == "after_migration":
        wrap(migrations, "migrate_project", after="after_migration")
    elif variant == "failed_step":
        real_execute = WriteTransaction.execute

        def failing(self: Any, sql: str, parameters: tuple[Any, ...] = ()) -> int:
            if sql.startswith(("CREATE TABLE attribute ", "CREATE TABLE memo ")):
                raise StorageError(ErrorCode.IO_FAILURE, detail={"reason": "injected"})
            return real_execute(self, sql, parameters)

        WriteTransaction.execute = failing  # type: ignore[method-assign]
    elif variant == "uncertain_commit":
        wrap(migrations, "_apply_step", when=entering_final_step)
        real_commit = TransactionManager._commit

        def commit_then_unknown(self: Any) -> None:
            real_commit(self)  # the commit really happens ...
            if in_step(self):
                raise StorageError(ErrorCode.COMMIT_OUTCOME_UNKNOWN, detail={"cause": "injected"})  # ... and is denied

        TransactionManager._commit = commit_then_unknown  # type: ignore[method-assign]
    result = ProjectSession.migrate_and_open(project)
    if isinstance(result, SessionOpened):
        result.session.close()
        say("DONE migrated")
    else:
        say(f"DONE {result.refusal.kind.value}:{result.refusal.code}")


def recover(project: Path, variant: str) -> None:
    lock = lock_for(project)
    inspection = recovery.inspect_journal(project, lock=lock)
    if inspection.state is not recovery.JournalState.HOT:
        say(f"DONE not_hot_{inspection.state.value}")
        return
    authorization = recovery.approve_recovery(inspection, lock=lock)
    target = {
        "after_preservation": "_publish_marker",
        "after_marker": "run_recovery_rollback",
        "after_rollback": "open_pending_for_verification",
        "before_finalize": "_finalize_marker",
    }[variant]
    wrap(recovery, target, before=variant)
    recovery.recover_project(project, lock=lock, authorization=authorization)
    say("DONE ok")


def resolve(project: Path, variant: str) -> None:
    """The explicit inert-journal resolution, stopped at one of its phases."""
    lock = lock_for(project)
    inspection = recovery.inspect_journal(project, lock=lock)
    if inspection.state is not recovery.JournalState.INERT_JOURNAL:
        say(f"DONE not_inert_{inspection.state.value}")
        return
    authorization = recovery.approve_inert_resolution(inspection, lock=lock)
    target = {
        "after_preservation": "_publish_marker",
        "after_marker": "rename_open_file_no_replace",
        "after_move": "open_pending_for_verification",
        "before_finalize": "_finalize_marker",
    }[variant]
    wrap(recovery, target, before=variant)
    recovery.resolve_inert_journal(project, lock=lock, authorization=authorization)
    say("DONE ok")


def commit_window(project: Path, variant: str) -> None:
    """A transaction marked with its own id; pause right before COMMIT, then COMMIT when told to continue."""
    lock = lock_for(project)
    store = open_project(project, lock=lock)
    txid = new_id()
    rows = SPILL_ROWS if variant == "large" else 3
    say(f"TX {txid} {rows}")
    real = TransactionManager._commit

    def commit(self: Any, *args: Any, **kwargs: Any) -> Any:
        checkpoint("before_commit")
        started = time.perf_counter()
        result = real(self, *args, **kwargs)
        say(f"COMMIT_RETURNED {(time.perf_counter() - started) * 1000:.3f}")
        checkpoint("after_commit_returned")  # stay alive: the kill always meets a running worker
        return result

    TransactionManager._commit = commit  # type: ignore[method-assign]
    with store.transaction() as tx:
        tx.execute("UPDATE project_info SET description = ?", (f"tx {txid}",))
        for i in range(rows):
            tx.execute("INSERT INTO author (id, display_name) VALUES (?, ?)", (new_id(), f"tx {txid} {i} {SPILL_TEXT}"))
    say("DONE ok")


def lock_only(project: Path, variant: str) -> None:
    lock_for(project)
    checkpoint("lock_held")
    say("DONE ok")


SCENARIOS: dict[str, Callable[[Path, str], None]] = {
    "write": write,
    "create": create,
    "backup": make_backup,
    "migrate": migrate,
    "migrate_production": migrate_production,
    "recover": recover,
    "resolve": resolve,
    "commit_window": commit_window,
    "lock_only": lock_only,
    "disk_full": lambda project, variant: disk_full(project),
}


def main() -> int:
    scenario, project, variant = sys.argv[1], Path(sys.argv[2]), sys.argv[3]
    say(f"READY {os.getpid()}")
    if sys.stdin.readline().strip() != "GO":
        return 2
    try:
        SCENARIOS[scenario](project, variant)
    except AppError as exc:
        say(f"DONE {exc.code.value}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
