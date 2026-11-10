r"""Stage A7.6 native GUI smoke test of the document filter. Windows; synthetic data only.

    python -I tools\gui_smoke_a76.py --scratch <new or empty folder outside the repository> [--shots <folder>]

Runs the real ``MainWindow`` with its real worker thread on the **native Windows Qt platform** and the real dialogs of
``QtPrompts``; only the file chooser is scripted, and a timer set up by this script (not by the application) checks
boxes and presses buttons of the real filter dialog and takes screenshots. The walk-through, on a project built through
the production application layer:

1. the project opens unfiltered; the filter button, its menu and the summary are inspected (and the menu is grabbed);
2. the dialog is opened and inspected: groups with counts, attribute values with counts, **Sin valor**, texts that look
   alike (NFC and NFD, no-break space, trailing space) listed separately with their code points, a long group name and
   a long attribute name;
3. a group filter, an attribute filter with several values and **Sin valor**, and a group-and-attribute filter are
   applied; every result is compared with an independent SQL oracle;
4. a filter with no match; the open document that does not match is shown marked **Fuera del filtro**, not counted, and
   hidden again when another document is chosen;
5. a selected value that nobody holds any more stays selected and is offered with count 0;
6. the filter is cleared; the window is made narrow;
7. the window and text-viewport widths are recorded at every step.

Prints one JSON object with what was observed; exit status 0 only if every check holds. A scripted smoke test is not a
manual accessibility review and certifies nothing about assistive technology.
"""

import argparse
import json
import sqlite3
import sys
import time
import unicodedata
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QAbstractButton, QApplication, QDialog, QMenu, QWidget

from aspicioqda.app import commands
from aspicioqda.app.attributes import create_attribute, set_document_attributes
from aspicioqda.app.groups import create_document_group, set_group_members
from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.domain.attribute_values import AttributeType
from aspicioqda.domain.ids import AttributeId, DocumentId
from aspicioqda.storage.locking import acquire_project_lock
from aspicioqda.ui import messages
from aspicioqda.ui.filter_dialog import DocumentFilterDialog
from aspicioqda.ui.main_window import MainWindow, QtPrompts
from aspicioqda.ui.worker import SetDocumentAttributes

REPO = Path(__file__).resolve().parents[1]
LONG_GROUP = (
    "Municipio de la regi\u00f3n norte \u2014 muestra \U0001f469\u200d\U0001f4bb cafe\u0301 (segunda fase de estudio)"
)
LONG_ATTRIBUTE = "Nivel de ingreso mensual del hogar en la regi\u00f3n norte del pa\u00eds (colones constantes)"
NFC = "Educaci\u00f3n"
NFD = unicodedata.normalize("NFD", NFC)
DOCUMENTS = (
    ("Entrevista 01", "Primera entrevista\nsegunda l\u00ednea\n"),
    ("Entrevista 02", "Segunda entrevista\n"),
    ("Entrevista 03 \u2014 caf\u00e9", "Tercera entrevista con caf\u00e9\n"),
    ("Entrevista 04", "Cuarta entrevista\n"),
    ("Grupo focal 05", "Grupo focal\n"),
    ("Grupo focal 06 con un nombre de documento bastante largo para comprobar el recorte", "Otro grupo focal\n"),
)


def build(path: Path, folder: Path) -> dict[str, Any]:
    created = ProjectSession.create(path, project_name="Proyecto sintetico", author_name="Autoria sintetica")
    assert isinstance(created, SessionOpened), created
    session = created.session
    try:
        docs: list[DocumentId] = []
        for index, (name, text) in enumerate(DOCUMENTS):
            source = folder / f"doc{index}.txt"
            source.write_bytes(text.encode())
            docs.append(commands.import_text_document(session, source, name=name).document_id)
        north, south, empty = (create_document_group(session, n) for n in ("Norte", "Sur", "Vac\u00edo"))
        long_group = create_document_group(session, LONG_GROUP)
        set_group_members(session, north, expected_members=(), members=docs[:3])
        set_group_members(session, south, expected_members=(), members=docs[2:4])
        set_group_members(session, long_group, expected_members=(), members=docs[4:])
        sector = create_attribute(session, "Sector", AttributeType.TEXT)
        cifra = create_attribute(session, "Cifra", AttributeType.NUMBER)
        fecha = create_attribute(session, "Fecha", AttributeType.DATE)
        activo = create_attribute(session, "Activo", AttributeType.BOOLEAN)
        ingreso = create_attribute(session, LONG_ATTRIBUTE, AttributeType.TEXT)
        plan: list[dict[AttributeId, str]] = [
            {sector: "Salud", cifra: "12345678901234567890.12345678", fecha: "2026-11-07", activo: "true"},
            {sector: "Salud ", cifra: "12345678901234567890.12345679", fecha: "2026-11-08", activo: "false"},
            {sector: NFC, cifra: "-2.5", fecha: "0001-01-01", ingreso: "alto"},
            {sector: NFD, cifra: "10"},
            {sector: "Sector\u00a0p\u00fablico", ingreso: "bajo"},
            {sector: "Sector p\u00fablico"},
        ]
        for doc, values in zip(docs, plan, strict=True):
            set_document_attributes(session, doc, expected_values={}, changes=dict(values))
        return {
            "docs": docs,
            "groups": {"Norte": north, "Sur": south, "Vacio": empty, "Largo": long_group},
            "attributes": {"Sector": sector, "Cifra": cifra, "Fecha": fecha, "Activo": activo, "Ingreso": ingreso},
        }
    finally:
        session.close()


def query(path: Path, sql: str, parameters: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        return list(conn.execute(sql, parameters).fetchall())
    finally:
        conn.close()


def oracle(path: Path, groups: list[str], conditions: dict[str, tuple[list[str], bool]]) -> list[str]:
    clauses: list[str] = []
    parameters: list[Any] = []
    if groups:
        clauses.append(
            "EXISTS (SELECT 1 FROM document_group_member m WHERE m.document_id = d.id AND m.group_id IN ("
            + ",".join("?" * len(groups))
            + "))"
        )
        parameters += groups
    for attribute_id, (values, missing) in conditions.items():
        parts: list[str] = []
        if values:
            parts.append(
                "EXISTS (SELECT 1 FROM document_attribute_value v WHERE v.document_id = d.id AND v.attribute_id = ?"
                " AND v.value IN (" + ",".join("?" * len(values)) + "))"
            )
            parameters += [attribute_id, *values]
        if missing:
            parts.append(
                "NOT EXISTS (SELECT 1 FROM document_attribute_value v WHERE v.document_id = d.id"
                " AND v.attribute_id = ?)"
            )
            parameters.append(attribute_id)
        clauses.append("(" + " OR ".join(parts) + ")")
    sql = f"SELECT d.id FROM document d WHERE {' AND '.join(clauses) if clauses else '1'} ORDER BY d.created_at, d.id"
    return [r[0] for r in query(path, sql, tuple(parameters))]


class Prompts(QtPrompts):
    """The real dialogs; the filter dialog opens with a script step that a timer runs against the modal window."""

    def __init__(self, app: QApplication, shots: Path | None) -> None:
        self.app, self.shots = app, shots
        self.path: Path | None = None
        self.steps: list[Callable[[QWidget], None]] = []
        self.failures: list[str] = []

    def shot(self, widget: QWidget, name: str) -> None:
        if self.shots is not None:
            widget.grab().save(str(self.shots / f"{name}.png"))

    def open_project(self, parent: QWidget) -> Path | None:
        return self.path

    def choose_document_filter(self, parent: Any, options: Any, current: Any) -> Any:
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
        return super().choose_document_filter(parent, options, current)


def wait_until(app: QApplication, predicate: Callable[[], bool], timeout: float = 60.0) -> None:
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError("condition not reached in time")
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()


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
    (scratch / "fuentes").mkdir()
    project = scratch / "estudio.aspicio"
    world = build(project, scratch / "fuentes")
    docs: list[str] = world["docs"]
    names = [d[0] for d in DOCUMENTS]
    attributes: dict[str, str] = world["attributes"]
    groups: dict[str, str] = world["groups"]

    app = QApplication.instance() or QApplication([])
    assert isinstance(app, QApplication)
    prompts = Prompts(app, shots)
    prompts.path = project
    window = MainWindow(prompts=prompts)
    window.resize(1280, 720)
    window.show()
    app.processEvents()
    facts: dict[str, Any] = {"platform": app.platformName(), "checks": {}, "geometry": {}, "texts": {}}
    checks: dict[str, bool] = facts["checks"]

    def settle() -> None:
        wait_until(app, lambda: window.idle)

    def geometry(tag: str) -> tuple[int, int]:
        facts["geometry"][tag] = [window.width(), window.height(), window.text_view.viewport().width()]
        return window.width(), window.text_view.viewport().width()

    def save_window(name: str) -> None:
        if shots is not None:
            window.grab().save(str(shots / f"{name}.png"))

    def real_matches() -> list[str]:
        """The visible rows that are real matches (the open document outside the filter is shown but is not one)."""
        return [t for t in visible() if not t.endswith(messages.OUTSIDE_FILTER)]

    def visible() -> list[str]:
        return [
            window.documents.item(r).text()
            for r in range(window.documents.count())
            if not window.documents.isRowHidden(r)
        ]

    def expected_names(ids: list[str]) -> list[str]:
        return [names[docs.index(i)] for i in ids]

    def check_toggles(labels: list[str], shot: str, *, apply: bool = True) -> Callable[[QWidget], None]:
        def step(modal: QWidget) -> None:
            assert isinstance(modal, DocumentFilterDialog)
            facts[f"dialog_size_{shot}"] = [modal.width(), modal.height()]
            for item, _data in modal._choices():
                text = item.text(0)
                if any(text.startswith(label) or label in text for label in labels):
                    item.setCheckState(0, Qt.CheckState.Checked)
            app.processEvents()
            prompts.shot(modal, shot)
            press(modal, messages.FILTER_APPLY if apply else messages.FILTER_CANCEL)

        return step

    def inspect_only(shot: str, key: str) -> Callable[[QWidget], None]:
        def step(modal: QWidget) -> None:
            assert isinstance(modal, DocumentFilterDialog)
            facts[key] = modal.labels()
            facts[f"dialog_size_{shot}"] = [modal.width(), modal.height()]
            facts[f"{key}_explanation"] = messages.FILTER_DIALOG_EXPLANATION
            prompts.shot(modal, shot)
            choices = modal._choices()
            modal.tree.scrollToItem(choices[-1][0])  # the last section: the texts that look alike
            app.processEvents()
            prompts.shot(modal, f"{shot}-unicode-choices")
            press(modal, messages.FILTER_CANCEL)

        return step

    checks["native_platform"] = app.platformName() == "windows"
    prompts.path = project
    window.action_open.trigger()
    settle()
    wait_until(app, lambda: window.documents.count() == 6 and window.idle)
    base = geometry("after open")
    save_window("01-opened-unfiltered")
    facts["texts"]["summary_unfiltered"] = window.filter_summary.text()
    facts["texts"]["summary_shown_unfiltered"] = window.filter_summary.shown_text()
    checks["unfiltered_summary"] = window.filter_summary.text() == "Sin filtros (6)"
    checks["all_rows_visible"] = visible() == names
    checks["filter_button_and_menu"] = [a.text() for a in (window.filter_button.menu() or QMenu()).actions()] == [
        messages.FILTER_DOCUMENTS,
        messages.CLEAR_FILTERS,
    ]
    checks["clear_disabled_without_filter"] = not window.action_clear_filter.isEnabled()

    def grab_menu() -> None:
        menu = window.filter_button.menu()
        assert menu is not None
        if shots is not None:
            menu.grab().save(str(shots / "02-filter-menu.png"))
        menu.close()

    QTimer.singleShot(500, grab_menu)
    window.filter_button.showMenu()
    app.processEvents()

    # 2. the dialog, unfiltered
    prompts.steps = [inspect_only("03-dialog-unfiltered", "dialog_labels")]
    window.action_filter_documents.trigger()
    settle()
    labels: list[str] = facts["dialog_labels"]
    checks["dialog_lists_groups_with_counts"] = (
        "Norte (3)" in labels and "Sur (2)" in labels and "Vac\u00edo (0)" in labels
    )
    checks["dialog_lists_long_group"] = any(label.startswith(LONG_GROUP[:30]) for label in labels)
    checks["dialog_has_sin_valor_for_every_attribute"] = (
        sum(label.startswith(messages.NO_VALUE_CHECK) for label in labels) == 5
    )
    nfc_label = next((label for label in labels if label.startswith(NFC) and "U+00F3@8" in label), "")
    nfd_label = next((label for label in labels if "U+0301@9" in label), "")
    checks["nfc_and_nfd_are_separate_choices_with_code_points"] = bool(nfc_label) and bool(nfd_label)
    checks["trailing_space_and_nbsp_are_marked"] = any(
        label.startswith("Salud ") and "U+0020@6" in label for label in labels
    ) and any("U+00A0" in label for label in labels)
    checks["numbers_read_with_a_decimal_comma"] = any(
        label.startswith("12345678901234567890,12345678") for label in labels
    )
    checks["dates_read_dd_mm_aaaa"] = "07/11/2026 (1)" in labels and "01/01/0001 (1)" in labels
    checks["booleans_read_si_no"] = "S\u00ed (1)" in labels and "No (1)" in labels

    # 3. a group filter, an attribute filter with several values and Sin valor, and both together
    prompts.steps = [check_toggles(["Norte ("], "04-dialog-group-selected")]
    window.action_filter_documents.trigger()
    settle()
    wait_until(app, lambda: window._filter_state == "ready")
    checks["group_filter_matches_oracle"] = visible() == expected_names(oracle(project, [groups["Norte"]], {}))
    facts["texts"]["summary_group"] = window.filter_summary.text()
    facts["texts"]["tooltip_group"] = window.filter_summary.toolTip()
    checks["group_filter_count_in_summary"] = window.filter_summary.text() == "Filtro: 3 de 6"
    save_window("05-group-filter-active")
    checks["geometry_stable_group_filter"] = geometry("group filter") == base

    prompts.steps = [check_toggles(["Norte ("], "06-dialog-clear", apply=False)]
    window.action_clear_filter.trigger()
    settle()
    checks["clear_restores_every_row"] = visible() == names and window.filter_summary.text() == "Sin filtros (6)"

    prompts.steps = [
        check_toggles(
            [f"{messages.NO_VALUE_CHECK} (0)", "Salud [5 car.]", "U+0301@9"],
            "07-dialog-attribute-selected",
        )
    ]
    window.action_filter_documents.trigger()
    settle()
    wait_until(app, lambda: window._filter_state == "ready")
    chosen = window._filter
    expected = oracle(
        project,
        sorted(chosen.group_ids),
        {c.attribute_id: (sorted(c.values), c.include_missing) for c in chosen.conditions},
    )
    checks["attribute_filter_matches_oracle"] = visible() == expected_names(expected)
    facts["texts"]["summary_attribute"] = window.filter_summary.text()
    facts["texts"]["tooltip_attribute"] = window.filter_summary.toolTip()
    save_window("08-attribute-filter-active")
    checks["geometry_stable_attribute_filter"] = geometry("attribute filter") == base

    # 4. the open document that does not match: marked, not counted, hidden again after choosing another
    matching = [r for r in range(window.documents.count()) if not window.documents.isRowHidden(r)]
    outside = next(r for r in range(window.documents.count()) if window.documents.isRowHidden(r))
    window.documents.setCurrentRow(outside)
    settle()
    outside_text = window.documents.item(outside).text()
    checks["excluded_open_document_is_marked_in_text"] = outside_text.endswith(messages.OUTSIDE_FILTER)
    checks["excluded_open_document_not_counted"] = f" {len(matching)} de 6" in window.filter_summary.text()
    save_window("09-excluded-document-open")
    window.documents.setCurrentRow(matching[0])
    settle()
    checks["excluded_row_hides_again"] = window.documents.isRowHidden(outside)
    checks["geometry_stable_after_navigation"] = geometry("after navigation") == base

    # 5. a filter with no match (the empty group) is a valid state
    prompts.steps = [inspect_only("10-dialog-with-selection", "dialog_labels_selected")]
    window.action_filter_documents.trigger()  # shows the current selection checked; cancelling changes nothing
    settle()
    checks["cancel_keeps_the_filter"] = window._filter == chosen
    window.action_clear_filter.trigger()
    settle()
    prompts.steps = [check_toggles(["Vac" + chr(0xED) + "o ("], "11-dialog-empty-group")]
    window.action_filter_documents.trigger()
    settle()
    wait_until(app, lambda: window._filter_state == "ready")
    facts["debug_empty"] = [window.filter_summary.text(), visible(), window._filter_state]
    checks["empty_result_state"] = real_matches() == [] and window.filter_summary.text() == "Filtro: 0 de 6"
    save_window("12-empty-result")
    checks["geometry_stable_empty_result"] = geometry("empty result") == base
    window.action_clear_filter.trigger()
    settle()

    # 5b. a selected value that nobody holds any more stays selected and is offered with count 0
    prompts.steps = [check_toggles(["10 ("], "17-dialog-number-selected")]
    window.action_filter_documents.trigger()
    settle()
    wait_until(app, lambda: window._filter_state == "ready")
    facts["debug_number"] = [window.filter_summary.text(), visible(), window._filter_state, repr(window._filter)]
    checks["number_filter_matches_oracle"] = real_matches() == expected_names(
        oracle(project, [], {attributes["Cifra"]: (["10"], False)})
    )
    holder = docs[3]
    outcome: list[object] = []
    window._submit(
        SetDocumentAttributes(
            DocumentId(holder),
            {AttributeId(attributes["Sector"]): NFD, AttributeId(attributes["Cifra"]): "10"},  # all its stored values
            {AttributeId(attributes["Cifra"]): None},
        ),
        outcome.append,
    )
    settle()
    checks["value_really_cleared"] = not query(
        project,
        "SELECT 1 FROM document_attribute_value WHERE document_id = ? AND attribute_id = ?",
        (holder, attributes["Cifra"]),
    )
    window._reload_attributes()  # what the window does after the value dialog saves
    window._reload_document_attributes()
    settle()
    wait_until(app, lambda: window._filter_state == "ready")
    checks["vanished_value_keeps_the_selection"] = (
        window._filter.condition_for(AttributeId(attributes["Cifra"])) is not None
    )
    checks["vanished_value_matches_nothing"] = real_matches() == [] and window.filter_summary.text().startswith(
        "Filtro: 0 de"
    )
    prompts.steps = [inspect_only("18-dialog-zero-count-value", "dialog_labels_zero_count")]
    window.action_filter_documents.trigger()
    settle()
    checks["zero_count_value_listed_selected"] = "10 (0)" in facts["dialog_labels_zero_count"]
    window.action_clear_filter.trigger()
    settle()

    # 6. a narrow window with a filter on a long group name
    window.resize(900, 560)
    app.processEvents()
    facts["geometry"]["narrow requested 900x560"] = [
        window.width(),
        window.height(),
        window.text_view.viewport().width(),
    ]
    prompts.steps = [check_toggles([LONG_GROUP[:30]], "14-dialog-long-group-narrow")]
    window.action_filter_documents.trigger()
    settle()
    wait_until(app, lambda: window._filter_state == "ready")
    facts["texts"]["summary_narrow_text"] = window.filter_summary.text()
    facts["texts"]["summary_narrow_shown"] = window.filter_summary.shown_text()
    facts["texts"]["summary_narrow_width"] = window.filter_summary.width()
    save_window("15-narrow-window-filter-active")
    window.action_clear_filter.trigger()
    settle()
    save_window("16-cleared")
    checks["no_script_failures"] = not prompts.failures
    facts["failures"] = prompts.failures

    window.close()
    checks["worker_finished_and_lock_free"] = window.worker.isFinished()
    with acquire_project_lock(project, retry_seconds=0):
        pass
    json.dump(facts, sys.stdout, indent=1, ensure_ascii=True)
    print()
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
