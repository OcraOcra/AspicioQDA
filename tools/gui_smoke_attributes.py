r"""Stage A7.4 native GUI smoke test of typed document attributes. Windows; synthetic data only.

    python -I tools\gui_smoke_attributes.py --scratch <new or empty folder outside the repository> [--shots <folder>]

Runs the real ``MainWindow`` (resized to 1280 x 720) with its real session worker thread on the **native Windows Qt
platform** (visible windows; not ``offscreen``) and the real attribute dialogs of ``QtPrompts`` (definition form, value
editor, confirmations). Only the file chooser is scripted; a timer set up by this script, not by the application, fills
in and presses the buttons of each real dialog and takes a screenshot of it. The walk-through:

1. open a synthetic project with three documents: the empty attribute panels (screenshot);
2. **Nuevo atributo**: a whitespace-only name keeps **Guardar** disabled and says why (screenshot); then definitions of
   the four types are created, one with a long Unicode name; the type selector exists only here;
3. **Editar atributo**: the type is shown and cannot be changed (screenshot);
4. **Editar atributos** on a document: invalid values keep **Guardar** disabled with a reason (screenshot); a number
   typed with a decimal comma is converted and needs a second **Guardar** (screenshot); a boolean *No* and *Sin valor*
   are different (screenshot); one save writes every value (no backup: additions only);
5. a second save overwrites and clears values (verified backup first);
6. **Eliminar atributo**: the confirmation reports the value count, singular and plural (screenshots); accepting
   deletes the definition and its values only;
7. every action of the attribute panel and of the Grupos toolbar is visible (not in an overflow menu) at 1280 pixels;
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

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QAbstractButton, QApplication, QMessageBox, QToolBar, QToolButton, QWidget

from aspicioqda.app import commands
from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.domain.attribute_values import AttributeType
from aspicioqda.storage.locking import acquire_project_lock
from aspicioqda.ui import messages
from aspicioqda.ui.attribute_dialogs import AttributeFormDialog, DocumentAttributesDialog
from aspicioqda.ui.main_window import MainWindow, QtPrompts

REPO = Path(__file__).resolve().parents[1]
LONG_NAME = (
    "Nivel de participaci\u00f3n comunitaria en los talleres de 2026 "
    "\u2014 a\u00f1o \U0001f469\u200d\U0001f4bb cafe\u0301 (muestra extensa)"
)


def build_project(path: Path, folder: Path) -> None:
    """A synthetic project with three imported documents, through the production application layer."""
    created = ProjectSession.create(path, project_name="Proyecto sintetico", author_name="Autoria sintetica")
    assert isinstance(created, SessionOpened), created
    try:
        for name in ("entrevista-uno", "entrevista-dos", "entrevista-tres"):
            source = folder / f"{name}.txt"
            source.write_bytes(f"{name}\nTexto sintetico de {name}.\n".encode())
            commands.import_text_document(created.session, source)
    finally:
        created.session.close()


class SmokePrompts(QtPrompts):
    """The real dialogs; each opens with a script step that a timer runs against the active modal window."""

    def __init__(self, app: QApplication, shots: Path | None) -> None:
        self.app = app
        self.shots = shots
        self.path: Path | None = None
        self.steps: list[Callable[[QWidget], None]] = []
        self.confirmations: list[str] = []

    def shot(self, widget: QWidget, name: str) -> None:
        if self.shots is not None:
            widget.grab().save(str(self.shots / f"{name}.png"))

    def _schedule(self) -> None:
        step = self.steps.pop(0)

        def run() -> None:
            modal = self.app.activeModalWidget()
            assert modal is not None, "no modal dialog is active"
            step(modal)

        QTimer.singleShot(500, run)

    def open_project(self, parent: QWidget) -> Path | None:
        return self.path

    def attribute_form(
        self, parent: QWidget, title: str, name: str, description: str, value_type: AttributeType | None
    ) -> tuple[str, str, AttributeType] | None:
        self._schedule()
        return super().attribute_form(parent, title, name, description, value_type)

    def edit_document_attributes(self, parent: QWidget, document_name: str, rows: Any) -> Any:
        self._schedule()
        return super().edit_document_attributes(parent, document_name, rows)

    def confirm_attribute_action(self, parent: QWidget, title: str, text: str, accept_label: str) -> bool:
        self.confirmations.append(text)
        self._schedule()
        return super().confirm_attribute_action(parent, title, text, accept_label)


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
        return {
            "attributes": [list(r) for r in db.execute("SELECT name, value_type FROM attribute ORDER BY name")],
            "values": [
                list(r)
                for r in db.execute(
                    "SELECT d.name, a.name, v.value_type, v.value FROM document_attribute_value v"
                    " JOIN document d ON d.id = v.document_id JOIN attribute a ON a.id = v.attribute_id"
                    " ORDER BY d.name, a.name"
                )
            ],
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
    project = scratch / "atributos.aspicio"
    build_project(project, scratch)
    before = oracle(project)

    def backups() -> list[str]:
        folder = Path(f"{project}.backups")
        return sorted(p.name for p in folder.iterdir() if p.suffix == ".aqda-backup") if folder.is_dir() else []

    app = QApplication.instance() or QApplication([])
    assert isinstance(app, QApplication)
    prompts = SmokePrompts(app, shots)
    prompts.path = project
    window = MainWindow(prompts=prompts)
    window.resize(1280, 720)
    window.show()
    app.processEvents()
    facts: dict[str, Any] = {"platform": app.platformName(), "checks": {}}
    checks: dict[str, bool] = facts["checks"]

    def settle() -> None:
        wait_until(app, lambda: window.idle)

    def save_window(name: str) -> None:
        if shots is not None:
            window.grab().save(str(shots / f"{name}.png"))

    def press(modal: QWidget, label: str) -> None:
        for button in modal.findChildren(QAbstractButton):
            if button.text() == label:
                button.click()
                return
        raise AssertionError(f"button {label!r} not found")

    def form_step(name: str, description: str, kind_index: int | None, whitespace_first: bool, shot: str) -> Any:
        def step(modal: QWidget) -> None:
            assert isinstance(modal, AttributeFormDialog)
            if whitespace_first:
                modal.name_edit.setText("   ")
                app.processEvents()
                facts["whitespace_hint"] = modal.hint.text()
                checks["whitespace_name_disables_save"] = not modal.save.isEnabled() and bool(modal.hint.text())
                prompts.shot(modal, f"{shot}-invalid")
            modal.name_edit.setText(name)
            modal.description_edit.setPlainText(description)
            if kind_index is not None and modal.type_combo is not None:
                modal.type_combo.setCurrentIndex(kind_index)
            app.processEvents()
            checks[f"form_{shot}_save_enabled"] = modal.save.isEnabled()
            facts[f"type_selector_{shot}"] = modal.type_combo is not None
            prompts.shot(modal, shot)
            modal.save.click()

        return step

    def values_step(act: Callable[[DocumentAttributesDialog], None], shot: str) -> Any:
        def step(modal: QWidget) -> None:
            assert isinstance(modal, DocumentAttributesDialog)
            act(modal)
            app.processEvents()
            prompts.shot(modal, shot)
            facts[f"messages_{shot}"] = [r.message.text() for r in modal._rows]
            facts[f"save_enabled_{shot}"] = modal.save.isEnabled()
            if not modal.save.isEnabled():  # never leave a modal dialog open: the run would hang
                checks[f"save_enabled_{shot}"] = False
                modal.reject()
                return
            press(modal, "Guardar")
            app.processEvents()
            if modal.isVisible():  # a conversion needs a second, explicit Guardar
                facts[f"banner_{shot}"] = modal.banner.text()
                prompts.shot(modal, f"{shot}-converted")
                press(modal, "Guardar")

        return step

    def confirm_step(shot: str) -> Any:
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

    def select_attribute(name: str) -> None:
        for row in range(window.attributes.rowCount()):
            item = window.attributes.item(row, 0)
            if item is not None and item.text() == name:
                window.attributes.setCurrentCell(row, 0)
                return
        raise AssertionError(f"attribute {name} not listed")

    def row_of(dialog: DocumentAttributesDialog, name: str) -> Any:
        return next(r for r in dialog._rows if r.row.name == name)

    checks["native_platform"] = app.platformName() == "windows"
    window.action_open.trigger()  # 1. open
    settle()
    checks["opened"] = window.status_label.text().startswith("Proyecto abierto")
    checks["empty_state_hints"] = (
        messages.NO_ATTRIBUTES in window.attribute_hint.text()
        and messages.DOCUMENT_ATTRIBUTES_TITLE in window.doc_attribute_hint.text()
    )
    window.documents.setCurrentRow(0)
    settle()
    save_window("window-empty-attributes")
    backups_start = backups()

    # 2. definitions of the four types; the first form is first invalid, then valid
    prompts.steps = [form_step("Sector", "Sector de la organizaci\u00f3n.", 0, True, "form-new")]
    window.action_new_attribute.trigger()
    settle()
    for name, kind, shot in (
        (LONG_NAME, 1, "form-long-name"),
        ("Fecha del taller", 2, "form-date"),
        ("Particip\u00f3", 3, "form-boolean"),
        ("Confirmado", 3, "form-boolean-2"),
    ):
        prompts.steps = [form_step(name, "", kind, False, shot)]
        window.action_new_attribute.trigger()
        settle()
    checks["five_definitions"] = window.attributes.rowCount() == 5
    checks["definitions_took_no_backup"] = backups() == backups_start
    save_window("window-definitions")

    # 3. editing a definition shows the type and cannot change it
    select_attribute("Sector")
    prompts.steps = [form_step("Sector de actividad", "Sector de la organizaci\u00f3n.", None, False, "form-edit")]
    window.action_edit_attribute.trigger()
    settle()
    checks["type_selector_only_when_creating"] = facts["type_selector_form-new"] is True and (
        facts["type_selector_form-edit"] is False
    )
    checks["rename_took_backup"] = len(backups()) > len(backups_start)
    backups_after_rename = backups()

    # 4. one dialog for the document: invalid input first, a decimal comma, false versus no value
    def fill_first(dialog: DocumentAttributesDialog) -> None:
        number = row_of(dialog, LONG_NAME)
        number.none.setChecked(False)
        number.editor.setText("1.50")  # not canonical: refused, never rewritten
        app.processEvents()
        facts["invalid_number_message"] = number.message.text()
        checks["invalid_number_disables_save"] = not dialog.save.isEnabled()
        prompts.shot(dialog, "values-invalid")
        number.editor.setText("3,5")  # a conversion that needs confirming
        text = row_of(dialog, "Sector de actividad")
        text.none.setChecked(False)
        text.editor.setPlainText("  Educaci\u00f3n y salud  ")
        day = row_of(dialog, "Fecha del taller")
        day.none.setChecked(False)
        flag = row_of(dialog, "Particip\u00f3")
        flag.none.setChecked(False)
        flag.editor.setCurrentIndex(1)  # No
        row_of(dialog, "Confirmado").none.setChecked(True)  # no value (not false)

    prompts.steps = [values_step(fill_first, "values-first")]
    window.action_edit_document_attributes.trigger()
    settle()
    checks["first_save_took_no_backup"] = backups() == backups_after_rename
    checks["conversion_needed_second_confirmation"] = "convirti" in str(facts.get("banner_values-first", ""))
    shown = {
        window.doc_attribute_table.item(r, 0).text(): window.doc_attribute_table.item(r, 2).text()  # type: ignore[union-attr]
        for r in range(window.doc_attribute_table.rowCount())
    }
    facts["document_panel_after_first_save"] = shown
    checks["false_and_no_value_differ"] = (
        shown["Particip\u00f3"] == messages.BOOLEAN_FALSE and shown["Confirmado"] == messages.NO_VALUE_SHOWN
    )
    checks["number_shown_with_decimal_comma"] = shown[LONG_NAME] == "3,5"
    save_window("window-values")

    # 5. overwrite one value and clear another: the verified backup comes first
    def change(dialog: DocumentAttributesDialog) -> None:
        row_of(dialog, "Sector de actividad").editor.setPlainText("Otro sector")
        row_of(dialog, "Particip\u00f3").none.setChecked(True)
        confirmed = row_of(dialog, "Confirmado")
        confirmed.none.setChecked(False)  # an addition together with a clear and an overwrite ...
        facts["boolean_after_unchecking_no_value"] = confirmed.message.text()  # ... but a choice is required first
        checks["boolean_needs_an_explicit_choice"] = not dialog.save.isEnabled()
        confirmed.editor.setCurrentIndex(0)

    prompts.steps = [values_step(change, "values-second")]
    window.action_edit_document_attributes.trigger()
    settle()
    checks["overwrite_and_clear_took_backup"] = len(backups()) > len(backups_after_rename)
    # a second document gets one value so that the confirmation shows a plural
    window.documents.setCurrentRow(1)
    settle()

    def second_document(dialog: DocumentAttributesDialog) -> None:
        text = row_of(dialog, "Sector de actividad")
        text.none.setChecked(False)
        text.editor.setPlainText("Comercio")

    prompts.steps = [values_step(second_document, "values-other-document")]
    window.action_edit_document_attributes.trigger()
    settle()

    # 6. deleting: the confirmation states the value count (plural, then singular)
    select_attribute("Sector de actividad")
    prompts.steps = [confirm_step("confirm-delete-plural")]
    window.action_delete_attribute.trigger()
    settle()
    select_attribute(LONG_NAME)
    prompts.steps = [confirm_step("confirm-delete-singular")]
    window.action_delete_attribute.trigger()
    settle()
    checks["plural_confirmation"] = "2 valores" in facts["confirmation_confirm-delete-plural"]
    checks["singular_confirmation"] = "1 valor de documentos" in facts["confirmation_confirm-delete-singular"]
    checks["definitions_after_delete"] = window.attributes.rowCount() == 3 and window.documents.count() == 3
    save_window("window-after-delete")

    # 7. no action of the attribute panel or of the Grupos toolbar sits in an overflow menu at 1280 pixels
    visible: dict[str, bool] = {}
    for button in window.attribute_panel.findChildren(QToolButton):
        visible[button.text()] = bool(button.isVisible() and button.width() > 0 and button.height() > 0)
    for bar in window.findChildren(QToolBar):
        if bar.windowTitle() == "Grupos":
            for action in bar.actions():
                widget = bar.widgetForAction(action)
                visible[action.text()] = bool(widget is not None and widget.isVisible() and widget.width() > 0)
    facts["visible_actions"] = visible
    checks["attribute_and_group_actions_visible"] = bool(visible) and all(visible.values())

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
    facts["confirmations"] = prompts.confirmations
    facts["backups"] = backups()
    checks["oracle_three_definitions"] = [a[0] for a in after["attributes"]] == [
        "Confirmado",
        "Fecha del taller",
        "Particip\u00f3",
    ]
    checks["oracle_values_of_deleted_attributes_gone"] = all(
        v[1] in {"Confirmado", "Fecha del taller", "Particip\u00f3"} for v in after["values"]
    )
    checks["oracle_documents_unchanged"] = (
        after["documents"] == before["documents"] == 3 and after["revisions"] == before["revisions"]
    )
    facts["ok"] = all(checks.values())
    print(json.dumps(facts, indent=2, sort_keys=True))
    return 0 if facts["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
