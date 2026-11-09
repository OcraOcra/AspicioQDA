r"""Stage A7.5 native GUI smoke test of the whole A7 workflow. Windows; synthetic data only.

    python -I tools\gui_smoke_a7.py --scratch <new or empty folder outside the repository> [--shots <folder>]

Runs the real ``MainWindow`` (1280 x 720) with its real worker thread on the **native Windows Qt platform** and the real
dialogs of ``QtPrompts``; only the file chooser is scripted and a timer set up by this script, not by the application,
fills in and presses the buttons of each real dialog (and takes a screenshot of it). The walk-through:

1. a genuine schema-v1 project (four Unicode documents, a code hierarchy, quotations and codings) is opened: the real
   consent dialog is first answered **No migrar** (nothing changes), then **Migrar proyecto** on the same file;
2. groups are created and filled; one removal is first cancelled and then confirmed;
3. attributes of the four types are defined; one dialog saves a text, an exact number typed with a decimal comma (a
   conversion confirmed by a second Guardar), a date, a boolean *No* beside a boolean without a value;
4. a destructive deletion is first cancelled and then confirmed;
5. a coded quotation is navigated to; its document and range are shown;
6. the project is closed and reopened and the surviving state is read back with an independent SQLite connection,
   together with the preserved research records, against the v1 baseline;
7. the toolbars and panel buttons are inspected for hidden actions, and the window and text-viewport widths are
   recorded at every step.

Prints one JSON object with what was observed; exit status 0 only if every check holds. A scripted smoke test is not
a manual accessibility review and certifies nothing about assistive technology.
"""

import argparse
import hashlib
import json
import sqlite3
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QAbstractButton, QApplication, QDialog, QMessageBox, QToolBar, QToolButton, QWidget

from aspicioqda.app import commands
from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.storage import schema
from aspicioqda.storage.locking import acquire_project_lock
from aspicioqda.ui import messages
from aspicioqda.ui.attribute_dialogs import AttributeFormDialog, DocumentAttributesDialog
from aspicioqda.ui.group_dialogs import GroupFormDialog, GroupMembersDialog
from aspicioqda.ui.main_window import ID_ROLE, MainWindow, QtPrompts

REPO = Path(__file__).resolve().parents[1]
V1_TABLES = ("author", "project_info", "document", "source_revision", "quotation", "code", "coding")
CORPUS = {
    "crlf": "L\u00ednea uno\r\nL\u00ednea dos\r\n".encode(),
    "bom": b"\xef\xbb\xbf" + "Con BOM \u00e9\n".encode(),
    "nfd": "cafe\u0301 nin\u0303o ma\u0301s\n".encode(),
    "emoji": "Hola \U0001f469\u200d\U0001f4bb \U0001f1e8\U0001f1f7 fin\n".encode(),
}
LONG_GROUP = (
    "Municipio de la regi\u00f3n norte \u2014 muestra \U0001f469\u200d\U0001f4bb cafe\u0301 (segunda fase de estudio)"
)


def build_v1(path: Path, folder: Path) -> None:
    """A genuine schema-v1 project through the production application layer (version 1 named for the build only)."""
    previous = schema.CURRENT_SCHEMA_VERSION
    vars(schema)["CURRENT_SCHEMA_VERSION"] = 1
    try:
        created = ProjectSession.create(path, project_name="Proyecto sintetico", author_name="Autoria sintetica")
        assert isinstance(created, SessionOpened), created
        session = created.session
        try:
            ids = {}
            for name, raw in CORPUS.items():
                source = folder / f"{name}.txt"
                source.write_bytes(raw)
                ids[name] = commands.import_text_document(session, source).document_id
            theme = commands.create_code(session, "Tema")
            sub = commands.create_code(session, "Subtema", parent_id=theme)
            for doc, start, end, code in (("crlf", 0, 5, sub), ("nfd", 0, 5, theme), ("emoji", 5, 8, sub)):
                made = commands.create_quotation(session, ids[doc], start, end)
                commands.apply_code(session, made.quotation_id, code)
        finally:
            session.close()
    finally:
        vars(schema)["CURRENT_SCHEMA_VERSION"] = previous


def ro(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)


def query(path: Path, sql: str, parameters: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    conn = ro(path)
    try:
        return list(conn.execute(sql, parameters).fetchall())
    finally:
        conn.close()


def preserved(path: Path) -> dict[str, list[tuple[Any, ...]]]:
    return {t: query(path, f"SELECT * FROM {t} ORDER BY rowid") for t in V1_TABLES}


class Prompts(QtPrompts):
    """The real dialogs; every dialog opens with a script step that a timer runs against the active modal window."""

    def __init__(self, app: QApplication, shots: Path | None) -> None:
        self.app, self.shots = app, shots
        self.path: Path | None = None
        self.steps: list[Callable[[QWidget], None]] = []
        self.failures: list[str] = []

    def shot(self, widget: QWidget, name: str) -> None:
        if self.shots is not None:
            widget.grab().save(str(self.shots / f"{name}.png"))

    def _schedule(self) -> None:
        step = self.steps.pop(0)

        def run() -> None:
            modal = self.app.activeModalWidget()
            try:
                assert modal is not None, "no modal dialog is active"
                step(modal)
            except Exception as exc:  # never leave a modal dialog open: the run would hang
                self.failures.append(f"{type(exc).__name__}: {exc}")
                if isinstance(modal, QDialog):
                    modal.reject()

        QTimer.singleShot(500, run)

    def open_project(self, parent: QWidget) -> Path | None:
        return self.path

    def confirm_migration(self, parent: QWidget, text: str) -> bool:
        self._schedule()
        return super().confirm_migration(parent, text)

    def group_form(self, parent: QWidget, title: str, name: str, description: str) -> tuple[str, str] | None:
        self._schedule()
        return super().group_form(parent, title, name, description)

    def choose_group_members(self, parent: QWidget, group_name: str, labels: Any, checked: Any) -> Any:
        self._schedule()
        return super().choose_group_members(parent, group_name, labels, checked)

    def confirm_group_action(self, parent: QWidget, title: str, text: str, accept_label: str) -> bool:
        self._schedule()
        return super().confirm_group_action(parent, title, text, accept_label)

    def attribute_form(self, parent: QWidget, title: str, name: str, description: str, value_type: Any) -> Any:
        self._schedule()
        return super().attribute_form(parent, title, name, description, value_type)

    def edit_document_attributes(self, parent: QWidget, document_name: str, rows: Any) -> Any:
        self._schedule()
        return super().edit_document_attributes(parent, document_name, rows)

    # confirm_attribute_action is QtPrompts' own: it delegates to confirm_group_action, which schedules the step


def wait_until(app: QApplication, predicate: Callable[[], bool], timeout: float = 90.0) -> None:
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


def press(modal: QWidget, label: str) -> None:
    for button in modal.findChildren(QAbstractButton):
        if button.text() == label:
            button.click()
            return
    raise AssertionError(f"button {label!r} not found")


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
    original = scratch / "estudio.aspicio"
    (scratch / "fuentes").mkdir()
    build_v1(original, scratch / "fuentes")
    base = preserved(original)
    digest = hashlib.sha256(original.read_bytes()).hexdigest()
    project = scratch / "migrado" / "estudio.aspicio"
    project.parent.mkdir()
    project.write_bytes(original.read_bytes())

    app = QApplication.instance() or QApplication([])
    assert isinstance(app, QApplication)
    prompts = Prompts(app, shots)
    prompts.path = project
    window = MainWindow(prompts=prompts)
    window.resize(1280, 720)
    window.show()
    app.processEvents()
    facts: dict[str, Any] = {"platform": app.platformName(), "checks": {}, "geometry": {}}
    checks: dict[str, bool] = facts["checks"]

    def geometry(tag: str) -> None:
        facts["geometry"][tag] = [window.width(), window.height(), window.text_view.viewport().width()]

    def settle() -> None:
        wait_until(app, lambda: window.idle)

    def save_window(name: str) -> None:
        if shots is not None:
            window.grab().save(str(shots / f"{name}.png"))

    def group_row(prefix: str) -> int:
        return next(r for r in range(window.groups.count()) if window.groups.item(r).text().startswith(prefix))

    def attribute_row(name: str) -> int:
        for r in range(window.attributes.rowCount()):
            item = window.attributes.item(r, 0)
            if item is not None and item.text() == name:
                return r
        raise AssertionError(name)

    def consent(agree: bool, shot: str) -> Callable[[QWidget], None]:
        def step(modal: QWidget) -> None:
            assert isinstance(modal, QMessageBox)
            facts[f"consent_buttons_{shot}"] = [b.text() for b in modal.buttons()]
            prompts.shot(modal, shot)
            press(modal, messages.MIGRATION_ACCEPT if agree else messages.MIGRATION_DECLINE)

        return step

    def group_form(name: str, shot: str) -> Callable[[QWidget], None]:
        def step(modal: QWidget) -> None:
            assert isinstance(modal, GroupFormDialog)
            modal.name_edit.setText(name)
            app.processEvents()
            prompts.shot(modal, shot)
            modal.save.click()

        return step

    def members(rows: set[int], shot: str) -> Callable[[QWidget], None]:
        def step(modal: QWidget) -> None:
            assert isinstance(modal, GroupMembersDialog)
            for r in range(modal.items.count()):
                modal.items.item(r).setCheckState(Qt.CheckState.Checked if r in rows else Qt.CheckState.Unchecked)
            app.processEvents()
            prompts.shot(modal, shot)
            press(modal, "Guardar")

        return step

    def confirmation(accept: bool, shot: str) -> Callable[[QWidget], None]:
        def step(modal: QWidget) -> None:
            assert isinstance(modal, QMessageBox)
            facts[f"confirmation_{shot}"] = modal.text()
            default = modal.defaultButton()
            facts[f"default_button_{shot}"] = default.text() if default is not None else None
            prompts.shot(modal, shot)
            for button in modal.buttons():
                role = modal.buttonRole(button)
                if accept and role == QMessageBox.ButtonRole.DestructiveRole:
                    button.click()
                    return
                if not accept and role == QMessageBox.ButtonRole.RejectRole:
                    button.click()
                    return
            raise AssertionError("button not found")

        return step

    def attribute_form(name: str, index: int, shot: str) -> Callable[[QWidget], None]:
        def step(modal: QWidget) -> None:
            assert isinstance(modal, AttributeFormDialog) and modal.type_combo is not None
            modal.name_edit.setText(name)
            modal.type_combo.setCurrentIndex(index)
            app.processEvents()
            prompts.shot(modal, shot)
            modal.save.click()

        return step

    checks["native_platform"] = app.platformName() == "windows"
    # 1. the genuine v1 project: first decline, then accept
    prompts.steps = [consent(False, "consent-decline")]
    window.action_open.trigger()
    settle()
    checks["declined_nothing_opened"] = window.status_label.text() == "Sin proyecto abierto"
    checks["declined_file_unchanged"] = hashlib.sha256(project.read_bytes()).hexdigest() == digest
    prompts.steps = [consent(True, "consent-accept")]
    window.action_open.trigger()
    settle()
    checks["accepted_opened"] = window.status_label.text().startswith("Proyecto abierto")
    checks["migration_backup_named"] = "-migration-v1-" in window.banner.text()
    checks["research_records_preserved_after_migration"] = preserved(project) == base
    names = [window.documents.item(r).text() for r in range(window.documents.count())]
    index = {n: names.index(n) for n in CORPUS}
    window.documents.setCurrentRow(index["crlf"])
    settle()
    geometry("after migration")
    save_window("window-migrated")
    steady = (window.width(), window.text_view.viewport().width())

    # 2. groups: create two (one with a long Unicode name), fill them, cancel then confirm a removal
    for name, shot in (("Municipio A", "group-form"), (LONG_GROUP, "group-form-long")):
        prompts.steps = [group_form(name, shot)]
        window.action_new_group.trigger()
        settle()
    window.groups.setCurrentRow(group_row("Municipio A ("))
    prompts.steps = [members({index["crlf"], index["bom"], index["nfd"]}, "members-add")]
    window.action_group_members.trigger()
    settle()
    window.groups.setCurrentRow(group_row(LONG_GROUP[:20]))
    prompts.steps = [members({index["bom"]}, "members-long-group")]
    window.action_group_members.trigger()
    settle()
    window.groups.setCurrentRow(group_row("Municipio A ("))
    prompts.steps = [members({index["crlf"]}, "members-remove"), confirmation(False, "confirm-remove-cancel")]
    window.action_group_members.trigger()
    settle()
    checks["cancelled_removal_changed_nothing"] = query(project, "SELECT count(*) FROM document_group_member") == [(4,)]
    prompts.steps = [members({index["crlf"]}, "members-remove-2"), confirmation(True, "confirm-remove")]
    window.action_group_members.trigger()
    settle()
    checks["confirmed_removal_applied"] = query(project, "SELECT count(*) FROM document_group_member") == [(2,)]
    save_window("window-groups")

    # 3. attributes of the four types (and a second boolean)
    for name, kind, shot in (
        ("Sector", 0, "attribute-form-text"),
        ("Edad", 1, "attribute-form-number"),
        ("Fecha", 2, "attribute-form-date"),
        ("Activo", 3, "attribute-form-boolean"),
        ("Confirmado", 3, "attribute-form-boolean-2"),
    ):
        prompts.steps = [attribute_form(name, kind, shot)]
        window.action_new_attribute.trigger()
        settle()

    def fill(dialog: DocumentAttributesDialog) -> None:
        rows: dict[str, Any] = {r.row.name: r for r in dialog._rows}
        rows["Sector"].none.setChecked(False)
        rows["Sector"].editor.setPlainText("  Educaci\u00f3n y salud  ")
        rows["Edad"].none.setChecked(False)
        rows["Edad"].editor.setText("1234567890,12345678")  # a decimal comma: a conversion needing confirmation
        rows["Fecha"].none.setChecked(False)
        rows["Activo"].none.setChecked(False)
        rows["Activo"].editor.setCurrentIndex(1)  # No
        # "Confirmado" stays without a value

    def values_step(act: Callable[[DocumentAttributesDialog], None], shot: str) -> Callable[[QWidget], None]:
        def step(modal: QWidget) -> None:
            assert isinstance(modal, DocumentAttributesDialog)
            act(modal)
            app.processEvents()
            facts[f"messages_{shot}"] = [r.message.text() for r in modal._rows]
            prompts.shot(modal, shot)
            if not modal.save.isEnabled():
                raise AssertionError("Guardar is disabled")
            press(modal, "Guardar")
            app.processEvents()
            if modal.isVisible():  # a conversion needs a second, explicit Guardar
                facts[f"banner_{shot}"] = modal.banner.text()
                prompts.shot(modal, f"{shot}-converted")
                press(modal, "Guardar")

        return step

    window.documents.setCurrentRow(index["crlf"])
    settle()
    prompts.steps = [values_step(fill, "values")]
    window.action_edit_document_attributes.trigger()
    settle()
    stored = dict(
        query(
            project,
            "SELECT a.name, v.value FROM document_attribute_value v JOIN attribute a ON a.id = v.attribute_id",
        )
    )
    checks["decimal_comma_needed_a_second_confirmation"] = "convirti" in str(facts.get("banner_values", ""))
    checks["exact_decimal_stored_canonical"] = stored.get("Edad") == "1234567890.12345678"
    checks["boolean_false_stored_and_no_value_has_no_row"] = (
        stored.get("Activo") == "false" and "Confirmado" not in stored
    )
    checks["text_kept_exactly"] = stored.get("Sector") == "  Educaci\u00f3n y salud  "
    shown = {
        window.doc_attribute_table.item(r, 0).text(): window.doc_attribute_table.item(r, 2).text()  # type: ignore[union-attr]
        for r in range(window.doc_attribute_table.rowCount())
    }
    facts["document_panel"] = shown
    checks["panel_shows_false_and_no_value_apart"] = (
        shown["Activo"] == messages.BOOLEAN_FALSE and shown["Confirmado"] == messages.NO_VALUE_SHOWN
    )
    save_window("window-values")

    # 4. a destructive deletion: cancelled, then confirmed
    window.attributes.setCurrentCell(attribute_row("Edad"), 0)
    prompts.steps = [confirmation(False, "confirm-delete-cancel")]
    window.action_delete_attribute.trigger()
    settle()
    checks["cancelled_deletion_changed_nothing"] = query(project, "SELECT count(*) FROM attribute") == [(5,)]
    prompts.steps = [confirmation(True, "confirm-delete")]
    window.action_delete_attribute.trigger()
    settle()
    checks["confirmed_deletion_applied"] = query(project, "SELECT count(*) FROM attribute") == [(4,)]
    checks["singular_confirmation"] = "1 valor de documentos" in str(facts.get("confirmation_confirm-delete", ""))

    # 5. navigation to an existing coded quotation
    emoji = query(project, "SELECT id FROM document WHERE name = 'emoji'")[0][0]
    quotation = query(project, "SELECT id FROM quotation WHERE document_id = ?", (emoji,))[0][0]
    code = query(project, "SELECT id FROM code WHERE name = 'Subtema'")[0][0]
    assert window.codes.select_code(code)
    wait_until(app, lambda: window.idle and window.coded_quotations.count() > 0)
    listed = [window.coded_quotations.item(r).data(ID_ROLE) for r in range(window.coded_quotations.count())]
    window.coded_quotations.setCurrentRow(listed.index(quotation))
    window.go_to_coded_quotation()
    wait_until(app, lambda: window.idle and window._binding is not None and window._binding.document_id == emoji)
    checks["navigated_to_the_coded_quotation"] = (
        window.text_view.toPlainText() == "Hola \U0001f469\u200d\U0001f4bb \U0001f1e8\U0001f1f7 fin\n"
        and window.text_view.textCursor().position() == 5
    )
    geometry("after navigation")
    save_window("window-navigated")
    checks["window_and_viewport_width_stable_since_migration"] = (
        steady[0] == window.width() and steady[1] == window.text_view.viewport().width()
    )

    # 7. hidden actions: every toolbar and the panel buttons
    visible: dict[str, dict[str, bool]] = {}
    for bar in window.findChildren(QToolBar):
        visible[bar.windowTitle() or bar.objectName()] = {
            a.text(): bool((w := bar.widgetForAction(a)) is not None and w.isVisible() and w.width() > 0)
            for a in bar.actions()
        }
    visible["panel buttons"] = {
        b.text(): bool(b.isVisible() and b.width() > 0) for b in window.attribute_panel.findChildren(QToolButton)
    }
    facts["visible_actions"] = visible
    checks["grupos_toolbar_and_panel_buttons_visible"] = all(visible["Grupos"].values()) and all(
        visible["panel buttons"].values()
    )
    facts["known_codigos_toolbar_hidden_actions"] = sorted(
        a for a, v in visible.get("C\u00f3digos", {}).items() if not v
    )

    # 6. close, reopen, read the surviving state back
    window.action_close.trigger()
    settle()
    checks["closed_lock_free"] = lock_is_free(project)
    window.action_open.trigger()
    settle()
    checks["reopened_without_dialog"] = window.status_label.text().startswith("Proyecto abierto") and not prompts.steps
    window.documents.setCurrentRow(index["crlf"])
    settle()
    facts["panel_after_reopen"] = {
        window.doc_attribute_table.item(r, 0).text(): window.doc_attribute_table.item(r, 2).text()  # type: ignore[union-attr]
        for r in range(window.doc_attribute_table.rowCount())
    }
    window.action_close.trigger()
    settle()
    window.close()
    app.processEvents()
    checks["worker_finished"] = window.worker.isFinished()
    checks["final_lock_free"] = lock_is_free(project)
    groups = dict(
        query(
            project,
            "SELECT g.name, count(m.document_id) FROM document_group g LEFT JOIN document_group_member m"
            " ON m.group_id = g.id GROUP BY g.id",
        )
    )
    facts["oracle_groups"] = groups
    checks["oracle_groups"] = groups == {"Municipio A": 1, LONG_GROUP: 1}
    checks["oracle_attributes"] = sorted(r[0] for r in query(project, "SELECT name FROM attribute")) == [
        "Activo",
        "Confirmado",
        "Fecha",
        "Sector",
    ]
    checks["oracle_research_records_equal_the_v1_baseline"] = preserved(project) == base
    checks["no_dialog_script_failed"] = not prompts.failures
    facts["script_failures"] = prompts.failures
    facts["ok"] = all(checks.values())
    print(json.dumps(facts, indent=2, sort_keys=True))
    return 0 if facts["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
