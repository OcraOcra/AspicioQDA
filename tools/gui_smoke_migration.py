r"""Stage A7.2c native GUI smoke test of the consent-based migration. Windows; synthetic data only.

    python -I tools\gui_smoke_migration.py --scratch <new or empty folder outside the repository> [--shots <folder>]

Runs the real ``MainWindow`` with its real session worker thread on the **native Windows Qt platform** (visible windows;
not ``offscreen``) and the real ``QtPrompts.confirm_migration`` dialog. Only the file chooser is scripted (it returns
the synthetic project's path) and a timer, set up by this script and not by the application, presses the buttons of the
real dialog and takes a screenshot of it. The walk-through:

1. open a synthetic schema-v1 project (built by the production code with version 1 named for the build only);
2. the consent dialog appears; **No migrar** leaves the file byte for byte unchanged and the window without a project;
3. open it again; **Migrar proyecto** migrates, verifies and opens it; the schema is v2 and the backup exists;
4. close the project (the lock is released); open it again: a plain opening, no dialog;
5. close the window: the worker finishes and the lock is free.

Prints one JSON object with the facts observed; exit status 0 only if every check holds. No researcher project is used.
"""

import argparse
import json
import sys
import time
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget

from aspicioqda.app import commands
from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.storage import schema
from aspicioqda.storage.header import read_header
from aspicioqda.storage.locking import acquire_project_lock
from aspicioqda.ui import messages
from aspicioqda.ui.main_window import MainWindow, QtPrompts

REPO = Path(__file__).resolve().parents[1]


@contextmanager
def version_one() -> Any:
    previous = schema.CURRENT_SCHEMA_VERSION
    vars(schema)["CURRENT_SCHEMA_VERSION"] = 1
    try:
        yield
    finally:
        vars(schema)["CURRENT_SCHEMA_VERSION"] = previous


def build_v1_project(path: Path, source: Path) -> None:
    """A synthetic v1 project with one imported document, through the production application layer."""
    source.write_bytes(b"Entrevista sintetica.\nPrimera linea de prueba.\n")
    with version_one():
        created = ProjectSession.create(path, project_name="Proyecto sintetico", author_name="Autoria sintetica")
        assert isinstance(created, SessionOpened), created
        try:
            commands.import_text_document(created.session, source)
        finally:
            created.session.close()


class SmokePrompts(QtPrompts):
    """The real dialogs, with the file chooser scripted and a script-owned timer pressing the real dialog's buttons."""

    def __init__(self, app: QApplication, shots: Path | None) -> None:
        self.app = app
        self.shots = shots
        self.path: Path | None = None
        self.answers: list[bool] = []
        self.seen: list[dict[str, Any]] = []

    def open_project(self, parent: QWidget) -> Path | None:
        return self.path

    def confirm_migration(self, parent: QWidget, text: str) -> bool:
        agree = self.answers.pop(0)

        def press() -> None:
            box = self.app.activeModalWidget()
            assert isinstance(box, QMessageBox), "the consent dialog is not the active modal window"
            labels = [button.text() for button in box.buttons()]
            shot = None
            if self.shots is not None:
                shot = self.shots / f"consent-{len(self.seen) + 1}.png"
                box.grab().save(str(shot))
            self.seen.append(
                {
                    "title": box.windowTitle(),
                    "buttons": labels,
                    "text_equals_expected": box.text() == text,
                    "shot": str(shot),
                }
            )
            wanted = messages.MIGRATION_ACCEPT if agree else messages.MIGRATION_DECLINE
            for button in box.buttons():
                if button.text() == wanted:
                    button.click()
                    return
            raise AssertionError("button not found")

        QTimer.singleShot(400, press)
        return super().confirm_migration(parent, text)


def wait_until(app: QApplication, predicate: Callable[[], bool], timeout: float = 60.0) -> None:
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError("condition not reached in time")
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()


def lock_is_free(path: Path) -> bool:
    with acquire_project_lock(path, retry_seconds=0):
        return True


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scratch", required=True)
    parser.add_argument("--shots")
    args = parser.parse_args(argv)
    scratch = Path(args.scratch).resolve()
    if REPO in scratch.parents or scratch == REPO:
        raise SystemExit("--scratch must be outside the repository")
    if scratch.exists() and any(scratch.iterdir()):
        raise SystemExit(f"--scratch must be a new or empty folder: {scratch}")
    scratch.mkdir(parents=True, exist_ok=True)
    shots = Path(args.shots).resolve() if args.shots else None
    if shots is not None:
        shots.mkdir(parents=True, exist_ok=True)
    project = scratch / "antiguo.aspicio"
    build_v1_project(project, scratch / "fuente.txt")
    original = project.read_bytes()

    def backup_names() -> list[str]:
        folder = Path(f"{project}.backups")  # the build itself took a pre-import backup
        return sorted(p.name for p in folder.iterdir()) if folder.is_dir() else []

    backups_before = backup_names()
    app = QApplication.instance() or QApplication([])
    assert isinstance(app, QApplication)
    prompts = SmokePrompts(app, shots)
    prompts.path = project
    window = MainWindow(prompts=prompts)
    window.show()
    app.processEvents()
    facts: dict[str, Any] = {"platform": app.platformName(), "checks": {}}
    checks: dict[str, bool] = facts["checks"]

    def open_and_settle() -> None:
        window.action_open.trigger()
        wait_until(app, lambda: window.idle)

    checks["native_platform"] = app.platformName() == "windows"
    checks["v1_before"] = read_header(project).user_version == 1
    prompts.answers = [False]
    open_and_settle()  # 2. declined
    checks["declined_no_project"] = window.status_label.text() == "Sin proyecto abierto"
    checks["declined_message"] = window.banner.text() == messages.MIGRATION_DECLINED
    checks["declined_file_unchanged"] = project.read_bytes() == original
    checks["declined_no_new_backup"] = backup_names() == backups_before
    checks["declined_lock_free"] = lock_is_free(project)
    prompts.answers = [True]
    open_and_settle()  # 3. accepted
    checks["accepted_opened"] = window.status_label.text().startswith("Proyecto abierto")
    checks["accepted_document_listed"] = window.documents.count() == 1
    checks["accepted_message_names_backup"] = "-migration-v1-" in window.banner.text()
    checks["accepted_schema_v2"] = read_header(project).user_version == 2
    checks["accepted_backup_exists"] = any("-migration-v1-" in name for name in backup_names())
    facts["banner_after_migration"] = window.banner.text()
    if shots is not None:
        window.grab().save(str(shots / "window-after-migration.png"))
    window.action_close.trigger()  # 4. close, then a plain reopening
    wait_until(app, lambda: window.idle)
    checks["closed_lock_free"] = lock_is_free(project)
    open_and_settle()
    checks["reopened_without_dialog"] = len(prompts.seen) == 2 and window.status_label.text().startswith(
        "Proyecto abierto"
    )
    window.action_close.trigger()
    wait_until(app, lambda: window.idle)
    window.close()  # 5. the worker finishes and the lock is free
    app.processEvents()
    checks["worker_finished"] = window.worker.isFinished()
    checks["final_lock_free"] = lock_is_free(project)
    facts["dialogs"] = prompts.seen
    checks["dialog_text_matches"] = all(d["text_equals_expected"] for d in prompts.seen)
    checks["dialog_buttons"] = all(
        d["buttons"] == [messages.MIGRATION_ACCEPT, messages.MIGRATION_DECLINE] for d in prompts.seen
    )
    facts["ok"] = all(checks.values())
    print(json.dumps(facts, indent=2, sort_keys=True))
    return 0 if facts["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
