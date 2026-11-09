r"""Stage A7.3 native GUI smoke test of document groups. Windows; synthetic data only.

    python -I tools\gui_smoke_groups.py --scratch <new or empty folder outside the repository> [--shots <folder>]

Runs the real ``MainWindow`` with its real session worker thread on the **native Windows Qt platform** (visible windows;
not ``offscreen``) and the real group dialogs of ``QtPrompts`` (name form, checkable member list, confirmations). Only
the file chooser is scripted; a timer set up by this script, not by the application, fills in and presses the buttons of
each real dialog and takes a screenshot of it. The walk-through:

1. open a synthetic project with three documents: the empty ``Grupos`` panel (screenshot);
2. **Nuevo grupo**: an unacceptable (whitespace-only) name keeps **Guardar** disabled and says why (screenshot), then a
   name with accents is created;
3. **Miembros del grupo**: check two documents (screenshot): added without a confirmation and without a backup;
4. a second group; **Editar grupo** renames it (a verified backup is taken first);
5. **Miembros del grupo**: uncheck one document: the confirmation names the count (screenshot); accepting removes it;
6. a member is chosen and **Abrir documento** shows it in the document view;
7. **Eliminar grupo**: the confirmation reports the member count (screenshot); accepting deletes the group only: the
   three documents remain;
8. close the project (the lock is released) and the window (the worker finishes).

Prints one JSON object with the facts observed (checked against an independent read-only SQLite connection after the
project is closed); exit status 0 only if every check holds. No researcher project is used.
"""

import argparse
import json
import sqlite3
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QAbstractButton, QApplication, QMessageBox, QWidget

from aspicioqda.app import commands
from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.storage.locking import acquire_project_lock
from aspicioqda.ui import messages
from aspicioqda.ui.group_dialogs import GroupFormDialog, GroupMembersDialog
from aspicioqda.ui.main_window import MainWindow, QtPrompts

REPO = Path(__file__).resolve().parents[1]
FIRST = "Entrevistas a\u00f1o 2026 \u2014 grupo de prueba"
SECOND = "Segundo grupo"
RENAMED = "Segundo grupo renombrado"


def build_project(path: Path, folder: Path) -> list[str]:
    """A synthetic project with three imported documents, through the production application layer."""
    names = ["entrevista-uno", "entrevista-dos", "entrevista-tres"]
    created = ProjectSession.create(path, project_name="Proyecto sintetico", author_name="Autoria sintetica")
    assert isinstance(created, SessionOpened), created
    try:
        for name in names:
            source = folder / f"{name}.txt"
            source.write_bytes(f"{name}\nTexto sintetico de {name}.\n".encode())
            commands.import_text_document(created.session, source)
    finally:
        created.session.close()
    return names


class SmokePrompts(QtPrompts):
    """The real dialogs; each opens with a script step that a timer runs against the active modal window."""

    def __init__(self, app: QApplication, shots: Path | None) -> None:
        self.app = app
        self.shots = shots
        self.path: Path | None = None
        self.steps: list[Callable[[QWidget], None]] = []
        self.seen: list[dict[str, Any]] = []

    def shot(self, widget: QWidget, name: str) -> str | None:
        if self.shots is None:
            return None
        target = self.shots / f"{name}.png"
        widget.grab().save(str(target))
        return str(target)

    def _schedule(self) -> None:
        step = self.steps.pop(0)

        def run() -> None:
            modal = self.app.activeModalWidget()
            assert modal is not None, "no modal dialog is active"
            step(modal)

        QTimer.singleShot(400, run)

    def open_project(self, parent: QWidget) -> Path | None:
        return self.path

    def group_form(self, parent: QWidget, title: str, name: str, description: str) -> tuple[str, str] | None:
        self._schedule()
        return super().group_form(parent, title, name, description)

    def choose_group_members(
        self, parent: QWidget, group_name: str, labels: tuple[str, ...], checked: frozenset[int]
    ) -> frozenset[int] | None:
        self._schedule()
        return super().choose_group_members(parent, group_name, labels, checked)

    def confirm_group_action(self, parent: QWidget, title: str, text: str, accept_label: str) -> bool:
        self.seen.append({"title": title, "text": text, "accept": accept_label})
        self._schedule()
        return super().confirm_group_action(parent, title, text, accept_label)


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


def oracle(path: Path) -> dict[str, Any]:
    """Independent read-only SQLite reads of the closed project."""
    db = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        groups = db.execute("SELECT name, description FROM document_group ORDER BY name").fetchall()
        members = db.execute(
            "SELECT g.name, d.name FROM document_group_member m JOIN document_group g ON g.id = m.group_id "
            "JOIN document d ON d.id = m.document_id ORDER BY g.name, d.name"
        ).fetchall()
        return {
            "groups": [list(row) for row in groups],
            "members": [list(row) for row in members],
            "documents": db.execute("SELECT count(*) FROM document").fetchone()[0],
            "revisions": db.execute("SELECT count(*) FROM source_revision").fetchone()[0],
        }
    finally:
        db.close()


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
    project = scratch / "grupos.aspicio"
    build_project(project, scratch)
    before = oracle(project)

    def backups() -> list[str]:
        folder = Path(f"{project}.backups")
        return sorted(p.name for p in folder.iterdir()) if folder.is_dir() else []

    app = QApplication.instance() or QApplication([])
    assert isinstance(app, QApplication)
    prompts = SmokePrompts(app, shots)
    prompts.path = project
    window = MainWindow(prompts=prompts)
    window.show()
    app.processEvents()
    facts: dict[str, Any] = {"platform": app.platformName(), "checks": {}}
    checks: dict[str, bool] = facts["checks"]

    def settle() -> None:
        wait_until(app, lambda: window.idle)

    def press(modal: QWidget, label: str) -> None:
        for button in modal.findChildren(QAbstractButton):
            if button.text() == label:
                button.click()
                return
        raise AssertionError(f"button {label!r} not found")

    def form_step(name: str, description: str, first_whitespace: bool, shot: str) -> Callable[[QWidget], None]:
        def step(modal: QWidget) -> None:
            assert isinstance(modal, GroupFormDialog)
            if first_whitespace:
                modal.name_edit.setText("   ")
                app.processEvents()
                facts["whitespace_hint"] = modal.hint.text()
                checks["whitespace_name_disables_save"] = not modal.save.isEnabled() and bool(modal.hint.text())
                prompts.shot(modal, f"{shot}-invalid")
            modal.name_edit.setText(name)
            modal.description_edit.setPlainText(description)
            app.processEvents()
            checks[f"form_{shot}_save_enabled"] = modal.save.isEnabled()
            prompts.shot(modal, shot)
            modal.save.click()

        return step

    def members_step(change: dict[int, bool], shot: str) -> Callable[[QWidget], None]:
        def step(modal: QWidget) -> None:
            assert isinstance(modal, GroupMembersDialog)
            for row, checked in change.items():
                modal.items.item(row).setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
            app.processEvents()
            facts[f"summary_{shot}"] = modal.summary.text()
            prompts.shot(modal, shot)
            press(modal, "Guardar")

        return step

    def confirm_step(shot: str) -> Callable[[QWidget], None]:
        def step(modal: QWidget) -> None:
            assert isinstance(modal, QMessageBox)
            facts[f"confirmation_{shot}"] = modal.text()
            prompts.shot(modal, shot)
            default = modal.defaultButton()
            facts[f"default_button_{shot}"] = default.text() if default is not None else None
            for button in modal.buttons():
                if modal.buttonRole(button) == QMessageBox.ButtonRole.DestructiveRole:
                    button.click()
                    return
            raise AssertionError("destructive button not found")

        return step

    checks["native_platform"] = app.platformName() == "windows"
    window.action_open.trigger()  # 1. open
    settle()
    checks["opened"] = window.status_label.text().startswith("Proyecto abierto")
    checks["three_documents"] = window.documents.count() == 3
    checks["empty_state_hint"] = window.group_hint.text() == messages.NO_GROUPS
    checks["new_group_enabled_empty_actions_disabled"] = (
        window.action_new_group.isEnabled()
        and not window.action_edit_group.isEnabled()
        and not window.action_delete_group.isEnabled()
    )
    if shots is not None:
        window.grab().save(str(shots / "window-empty-groups.png"))
    backups_start = backups()

    prompts.steps = [form_step(FIRST, "Entrevistas del a\u00f1o 2026 (sint\u00e9tico).", True, "form-new")]
    window.action_new_group.trigger()  # 2. create
    settle()
    checks["group_listed"] = window.groups.count() == 1 and FIRST in window.groups.item(0).text()
    checks["created_no_backup"] = backups() == backups_start
    window.groups.setCurrentRow(0)
    app.processEvents()
    checks["no_members_hint"] = window.group_hint.text() == messages.NO_MEMBERS

    prompts.steps = [members_step({0: True, 1: True}, "members-add")]  # 3. add two members: no confirmation, no backup
    window.action_group_members.trigger()
    settle()
    checks["two_members_added"] = window.group_members.count() == 2
    checks["add_no_backup"] = backups() == backups_start
    checks["add_no_confirmation"] = not prompts.seen
    if shots is not None:
        window.grab().save(str(shots / "window-group-with-members.png"))

    prompts.steps = [form_step(SECOND, "", False, "form-second")]  # 4. a second group, then rename it
    window.action_new_group.trigger()
    settle()
    checks["second_group_listed"] = window.groups.count() == 2
    second_row = next(row for row in range(window.groups.count()) if SECOND in window.groups.item(row).text())
    window.groups.setCurrentRow(second_row)
    app.processEvents()
    prompts.steps = [form_step(RENAMED, "con descripci\u00f3n", False, "form-edit")]
    window.action_edit_group.trigger()
    settle()
    checks["renamed"] = any(RENAMED in window.groups.item(r).text() for r in range(window.groups.count()))
    checks["rename_took_backup"] = len(backups()) > len(backups_start)

    first_row = next(row for row in range(window.groups.count()) if FIRST in window.groups.item(row).text())
    window.groups.setCurrentRow(first_row)  # 5. remove one member
    app.processEvents()
    prompts.steps = [members_step({0: False}, "members-remove"), confirm_step("confirm-remove")]
    window.action_group_members.trigger()
    settle()
    checks["member_removed"] = window.group_members.count() == 1
    checks["removal_confirmation_seen"] = len(prompts.seen) == 1 and prompts.seen[0]["accept"] == "Quitar documentos"

    window.group_members.setCurrentRow(0)  # 6. navigate member -> document
    app.processEvents()
    member_name = window.group_members.item(0).text()
    window.action_open_group_document.trigger()
    settle()
    current = window.documents.currentItem()
    checks["member_opens_its_document"] = current is not None and current.text().startswith(member_name[:8])
    if shots is not None:
        window.grab().save(str(shots / "window-after-navigation.png"))

    window.groups.setCurrentRow(first_row)  # 7. delete the first group
    app.processEvents()
    prompts.steps = [confirm_step("confirm-delete")]
    window.action_delete_group.trigger()
    settle()
    checks["group_deleted"] = window.groups.count() == 1 and FIRST not in window.groups.item(0).text()
    checks["documents_remain"] = window.documents.count() == 3
    checks["delete_confirmation_seen"] = len(prompts.seen) == 2 and prompts.seen[1]["accept"] == "Eliminar grupo"
    if shots is not None:
        window.grab().save(str(shots / "window-after-delete.png"))

    window.action_close.trigger()  # 8. close
    settle()
    checks["closed_lock_free"] = lock_is_free(project)
    window.close()
    app.processEvents()
    checks["worker_finished"] = window.worker.isFinished()
    checks["final_lock_free"] = lock_is_free(project)

    after = oracle(project)
    facts["oracle_before"] = before
    facts["oracle_after"] = after
    checks["oracle_one_group"] = [g[0] for g in after["groups"]] == [RENAMED]
    checks["oracle_no_members_left"] = after["members"] == []
    checks["oracle_documents_unchanged"] = (
        after["documents"] == before["documents"] == 3 and after["revisions"] == before["revisions"]
    )
    facts["confirmations"] = prompts.seen
    facts["backups"] = backups()
    facts["ok"] = all(checks.values())
    print(json.dumps(facts, indent=2, sort_keys=True))
    return 0 if facts["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
