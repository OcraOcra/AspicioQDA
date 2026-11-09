"""A7 integrated behaviour through the main window (Stage A7.5; offscreen, synthetic projects only).

The real session worker thread runs every command. The migration consent, the group and attribute prompts are scripted
(``FakePrompts``) except where a test needs the real value dialog, which ``RealDialogPrompts`` runs without showing it.
Expectations come from a plain read-only ``sqlite3`` connection and from values written here by hand.
"""

import shutil
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtWidgets import QApplication, QWidget
from tests.app.test_a7_integration import CORPUS, QUOTATIONS, backup_files, build_v1, preserved, query, sha, world
from tests.ui.conftest import FakePrompts
from tests.ui.test_ui_attributes import Held
from tests.ui.test_ui_migration import Gate, lock_is_free

from aspicioqda.app.attributes import AttributeValueRow
from aspicioqda.app.session import ProjectSession, SessionOpened, session_store
from aspicioqda.domain.attribute_values import AttributeType
from aspicioqda.domain.ids import AttributeId, DocumentId
from aspicioqda.storage.header import read_header
from aspicioqda.storage.integrity import check_full
from aspicioqda.ui import messages
from aspicioqda.ui import worker as worker_module
from aspicioqda.ui.attribute_dialogs import DocumentAttributesDialog
from aspicioqda.ui.main_window import ID_ROLE, MainWindow

type Wait = Callable[[Callable[[], bool]], None]


@dataclass
class RealDialogPrompts(FakePrompts):
    """``FakePrompts`` whose value editor is the real dialog: a hook edits it, then its own result is returned."""

    dialog_hook: Callable[[DocumentAttributesDialog], None] | None = None
    save_enabled: list[bool] | None = None

    def edit_document_attributes(
        self, parent: QWidget, document_name: str, rows: tuple[AttributeValueRow, ...]
    ) -> dict[AttributeId, str | None] | None:
        self.value_edits_shown.append((document_name, rows))
        dialog = DocumentAttributesDialog(parent, document_name, rows)
        if self.dialog_hook is not None:
            self.dialog_hook(dialog)
        if self.save_enabled is not None:
            self.save_enabled.append(dialog.save.isEnabled())
        if not dialog.save.isEnabled():
            return None  # the real dialog would not close: nothing is submitted
        dialog._accept()  # a decimal comma is converted first and needs a second confirmation
        if dialog.result() != 1:
            dialog._accept()
        return dialog.result_values()


def settle_now(window: MainWindow, timeout: float = 30.0) -> None:
    app = QApplication.instance()
    assert app is not None
    deadline = time.monotonic() + timeout
    while not window.idle:
        assert time.monotonic() < deadline, "the window did not settle"
        app.processEvents()
        time.sleep(0.005)
    app.processEvents()


def pump_until(predicate: Callable[[], bool], timeout: float = 30.0) -> None:
    app = QApplication.instance()
    assert app is not None
    deadline = time.monotonic() + timeout
    while not predicate():
        assert time.monotonic() < deadline, "condition not reached in time"
        app.processEvents()
        time.sleep(0.005)
    app.processEvents()


def cell(table: Any, row: int, column: int = 0) -> str:
    return str(table.item(row, column).text())


def table_texts(table: Any, column: int = 2) -> dict[str, str]:
    return {table.item(r, 0).text(): table.item(r, column).text() for r in range(table.rowCount())}


# --- the research workflow through the window ------------------------------------------------------------------------


def test_a_v1_project_is_declined_then_migrated_and_organized_through_the_window(
    window: MainWindow, prompts: FakePrompts, wait: Wait, tmp_path: Path
) -> None:
    path = build_v1(tmp_path)
    base = preserved(path)
    digest, files = sha(path), backup_files(path)
    # 5-6: the consent dialog is answered "no": nothing changes and nothing opens
    prompts.open = path
    prompts.migration_answers = [False]
    window.action_open.trigger()
    wait(lambda: window.idle)
    assert window.banner.text() == messages.MIGRATION_DECLINED and window.status_label.text() == "Sin proyecto abierto"
    assert sha(path) == digest and backup_files(path) == files and read_header(path).user_version == 1
    # 7-9: accepted on a fresh copy; the research records are identical afterwards
    migrated = tmp_path / "migrado" / path.name
    migrated.parent.mkdir()
    shutil.copy2(path, migrated)
    prompts.open = migrated
    prompts.migration_answers = [True]
    window.action_open.trigger()
    wait(lambda: window.idle)
    assert window.status_label.text().startswith("Proyecto abierto")
    assert "-migration-v1-" in window.banner.text() and read_header(migrated).user_version == 2
    assert preserved(migrated) == base
    names = [window.documents.item(r).text() for r in range(window.documents.count())]
    assert sorted(names) == sorted(CORPUS)
    index = {name: names.index(name) for name in CORPUS}

    def group_row(prefix: str) -> int:
        return next(r for r in range(window.groups.count()) if window.groups.item(r).text().startswith(prefix))

    def attribute_row(name: str) -> int:
        return next(r for r, label in enumerate(table_texts(window.attributes, 1) or {}) if label == name)

    # 10-11: flat groups; one document in several groups; additions need no confirmation
    for name in ("Municipio A", "Municipio B"):
        prompts.group_forms = [(name, "")]
        window.action_new_group.trigger()
        wait(lambda: window.idle)

    def choose(group: str, *docs: str) -> None:
        window.groups.setCurrentRow(group_row(f"{group} ("))
        prompts.member_choices = [frozenset(index[d] for d in docs)]
        prompts.group_confirmations = [True]
        window.action_group_members.trigger()
        wait(lambda: window.idle)

    choose("Municipio A", "crlf", "bom")
    choose("Municipio B", "bom", "nfd")
    assert world(migrated)["groups"] == {"Municipio A": ["bom", "crlf"], "Municipio B": ["bom", "nfd"]}
    assert prompts.group_confirmations_shown == []  # additions only: no confirmation, no backup
    # 12-13: attributes of all four types; assign, overwrite and clear values through one dialog each
    for name, kind in (
        ("Sector", AttributeType.TEXT),
        ("Edad", AttributeType.NUMBER),
        ("Fecha", AttributeType.DATE),
        ("Activo", AttributeType.BOOLEAN),
    ):
        prompts.attribute_forms = [(name, "", kind)]
        window.action_new_attribute.trigger()
        wait(lambda: window.idle)
    ids = {a.name: a.attribute_id for a in window._attributes}

    def save(document: str, **values: str | None) -> None:
        window.documents.setCurrentRow(index[document])
        wait(lambda: window.idle)
        shown = window._doc_attrs
        assert shown is not None
        answer: dict[AttributeId, str | None] = {row.attribute_id: row.value for row in shown.rows}
        answer.update({ids[key]: value for key, value in values.items()})
        prompts.value_edits = [answer]
        window.action_edit_document_attributes.trigger()
        wait(lambda: window.idle)

    save("crlf", Sector="  Salud  ", Edad="42", Fecha="2026-11-07", Activo="false")
    save("bom", Sector="caf\u00e9", Activo="true")
    save("nfd", Sector="cafe\u0301")
    save("crlf", Edad="-3.5", Activo=None)  # an overwrite and a clear
    # 14: rename a group and an attribute
    window.groups.setCurrentRow(group_row("Municipio A ("))
    prompts.group_forms = [("Municipio A (piloto)", "d")]
    window.action_edit_group.trigger()
    wait(lambda: window.idle)
    window.attributes.setCurrentCell(attribute_row("Sector"), 0)
    prompts.attribute_forms = [("Sector econ\u00f3mico", "d", AttributeType.TEXT)]
    window.action_edit_attribute.trigger()
    wait(lambda: window.idle)
    # 15: remove a membership (confirmed first)
    choose("Municipio B", "nfd")
    assert prompts.group_confirmations_shown
    # 16: delete a group and an attribute after the confirmations state their counts
    window.groups.setCurrentRow(group_row("Municipio B ("))
    prompts.group_confirmations = [True]
    window.action_delete_group.trigger()
    wait(lambda: window.idle)
    window.attributes.setCurrentCell(attribute_row("Activo"), 0)
    prompts.attribute_confirmations = [True]
    window.action_delete_attribute.trigger()
    wait(lambda: window.idle)
    assert "1 valor de documentos" in prompts.attribute_confirmations_shown[-1][1]
    expected = {
        "groups": {"Municipio A (piloto)": ["bom", "crlf"]},
        "attributes": {
            "Sector econ\u00f3mico": ("text", {"crlf": "  Salud  ", "bom": "caf\u00e9", "nfd": "cafe\u0301"}),
            "Edad": ("number", {"crlf": "-3.5"}),
            "Fecha": ("date", {"crlf": "2026-11-07"}),
        },
    }
    assert world(migrated) == expected and preserved(migrated) == base
    # navigation to an existing coded quotation still works in the migrated project
    emoji = query(migrated, "SELECT id FROM document WHERE name = 'emoji'")[0][0]
    quotation = query(migrated, "SELECT id FROM quotation WHERE document_id = ?", (emoji,))[0][0]
    code = query(migrated, "SELECT id FROM code WHERE name = 'Subtema'")[0][0]
    assert window.codes.select_code(code)
    wait(lambda: window.idle and window.coded_quotations.count() > 0)
    listed = [window.coded_quotations.item(r).data(ID_ROLE) for r in range(window.coded_quotations.count())]
    window.coded_quotations.setCurrentRow(listed.index(quotation))
    window.go_to_coded_quotation()
    wait(lambda: window.idle and window._binding is not None and window._binding.document_id == emoji)
    assert window.text_view.toPlainText() == CORPUS["emoji"][1]
    assert window.text_view.textCursor().position() == 5  # the stored start (nothing before it is astral)
    # 17: close, reopen and verify the surviving state
    window.action_close.trigger()
    wait(lambda: window.idle)
    assert lock_is_free(migrated)
    prompts.open = migrated
    window.action_open.trigger()
    wait(lambda: window.idle)
    assert world(migrated) == expected and preserved(migrated) == base
    window.documents.setCurrentRow(index["crlf"])
    wait(lambda: window.idle)
    assert table_texts(window.doc_attribute_table) == {
        "Edad": "-3,5",
        "Fecha": "07/11/2026",
        "Sector econ\u00f3mico": "  Salud  ",
    }
    window.action_close.trigger()
    wait(lambda: window.idle)
    final = ProjectSession.open(migrated)
    assert isinstance(final, SessionOpened)
    try:
        store, _author = session_store(final.session)
        report = check_full(store)
        assert report.is_clean and report.complete, report.violations
    finally:
        final.session.close()
    assert query(migrated, "SELECT count(*) FROM quotation") == [(len(QUOTATIONS),)]


# --- canonical value fidelity through the real dialog ----------------------------------------------------------------

type Fixture = tuple[MainWindow, RealDialogPrompts, Path, dict[str, AttributeId], dict[str, DocumentId]]


@pytest.fixture
def two_documents(qapp: QApplication, tmp_path: Path) -> Iterator[Fixture]:
    prompts = RealDialogPrompts()
    window = MainWindow(prompts=prompts)
    path = tmp_path / "valores.aspicio"
    prompts.new = (path, "Proyecto sintetico", "Autoria sintetica")
    window.action_new.trigger()
    settle_now(window)
    for name in ("uno", "dos"):
        source = tmp_path / f"{name}.txt"
        source.write_bytes(f"Documento {name}\n".encode())
        prompts.imports = [source]
        window.action_import.trigger()
        settle_now(window)
    for name, kind in (
        ("Texto", AttributeType.TEXT),
        ("Otro", AttributeType.TEXT),
        ("Numero", AttributeType.NUMBER),
        ("Fecha", AttributeType.DATE),
        ("Marca", AttributeType.BOOLEAN),
        ("Otra marca", AttributeType.BOOLEAN),
    ):
        prompts.attribute_forms = [(name, "", kind)]
        window.action_new_attribute.trigger()
        settle_now(window)
    docs = {
        window.documents.item(r).text(): DocumentId(str(window.documents.item(r).data(ID_ROLE)))
        for r in range(window.documents.count())
    }
    yield window, prompts, path, {a.name: a.attribute_id for a in window._attributes}, docs
    window.close()
    assert window.worker.isFinished()
    window.deleteLater()
    qapp.processEvents()


def stored(path: Path, document: str = "uno") -> dict[str, str]:
    return dict(
        query(
            path,
            "SELECT a.name, v.value FROM document_attribute_value v JOIN attribute a ON a.id = v.attribute_id"
            " JOIN document d ON d.id = v.document_id WHERE d.name = ?",
            (document,),
        )
    )


def edit_with(fixture: Fixture, hook: Callable[[DocumentAttributesDialog], None], document: str = "uno") -> list[bool]:
    """Open the real value dialog for ``document``, let ``hook`` edit it, and save if the dialog allows it."""
    window, prompts, _path, _ids, _docs = fixture
    window.documents.setCurrentRow(
        next(r for r in range(window.documents.count()) if window.documents.item(r).text() == document)
    )
    settle_now(window)
    prompts.dialog_hook = hook
    prompts.save_enabled = []
    window.action_edit_document_attributes.trigger()
    settle_now(window)
    return list(prompts.save_enabled)


def row(dialog: DocumentAttributesDialog, name: str) -> Any:
    return next(r for r in dialog._rows if r.row.name == name)


#: A no-break space, CRLF, U+2028, U+2029, U+FFFC and a zero-width space: valid text a Qt editor would not return.
SENSITIVE = "a\u00a0b\r\nc\u2028d\u2029e\ufffc\u200bf"


def test_a_qt_sensitive_text_is_never_rewritten_when_other_attributes_are_saved(two_documents: Fixture) -> None:
    window, _prompts, path, ids, docs = two_documents
    window.documents.setCurrentRow(
        next(r for r in range(window.documents.count()) if window.documents.item(r).text() == "uno")
    )
    settle_now(window)
    # the value is written with the request the window itself submits for a value change
    window._submit(worker_module.SetDocumentAttributes(docs["uno"], {}, {ids["Texto"]: SENSITIVE}), lambda v: None)
    settle_now(window)
    assert stored(path)["Texto"] == SENSITIVE  # exactly, byte for byte
    window._reload_document_attributes()
    settle_now(window)
    seen: list[tuple[bool, str]] = []

    def hook(dialog: DocumentAttributesDialog) -> None:
        target = row(dialog, "Texto")
        seen.append((target.editor.isReadOnly(), target.message.text()))
        number = row(dialog, "Numero")
        number.none.setChecked(False)
        number.editor.setText("7")

    assert edit_with(two_documents, hook) == [True]
    assert seen == [(True, messages.ATTRIBUTE_TEXT_READ_ONLY)]  # shown, but not editable
    after = stored(path)
    assert after["Texto"] == SENSITIVE and after["Numero"] == "7"  # the read-only value is exactly unchanged


def test_boolean_false_is_distinct_from_no_value_in_storage_display_and_after_reopening(
    two_documents: Fixture,
) -> None:
    window, prompts, path, _ids, _docs = two_documents

    def hook(dialog: DocumentAttributesDialog) -> None:
        mark = row(dialog, "Marca")
        mark.none.setChecked(False)
        mark.editor.setCurrentIndex(1)  # No ("Otra marca" stays without a value)

    assert edit_with(two_documents, hook) == [True]
    assert stored(path) == {"Marca": "false"}  # false is a value; the other attribute has no row at all
    shown = table_texts(window.doc_attribute_table)
    assert shown["Marca"] == messages.BOOLEAN_FALSE and shown["Otra marca"] == messages.NO_VALUE_SHOWN
    window.action_close.trigger()
    settle_now(window)
    prompts.open = path
    window.action_open.trigger()
    settle_now(window)
    window.documents.setCurrentRow(0)
    settle_now(window)
    again = table_texts(window.doc_attribute_table)
    assert again["Marca"] == messages.BOOLEAN_FALSE and again["Otra marca"] == messages.NO_VALUE_SHOWN


def test_an_empty_text_is_not_saved_and_a_whitespace_only_text_is_kept_exactly(two_documents: Fixture) -> None:
    path = two_documents[2]

    def empty(dialog: DocumentAttributesDialog) -> None:
        target = row(dialog, "Texto")
        target.none.setChecked(False)
        target.editor.setPlainText("")

    assert edit_with(two_documents, empty) == [False]  # Guardar is disabled: nothing is submitted
    assert stored(path) == {}

    def spaces(dialog: DocumentAttributesDialog) -> None:
        target = row(dialog, "Texto")
        target.none.setChecked(False)
        target.editor.setPlainText("   ")

    assert edit_with(two_documents, spaces) == [True]
    assert stored(path) == {"Texto": "   "}


def test_nfc_and_nfd_values_stay_distinct_and_exact_decimals_survive_display_and_editing(
    two_documents: Fixture,
) -> None:
    window, _prompts, path, _ids, _docs = two_documents
    exact = "12345678901234567890.12345678"  # 28 digits

    def first(dialog: DocumentAttributesDialog) -> None:
        for name, value in (("Texto", "caf\u00e9"), ("Otro", "cafe\u0301")):
            target = row(dialog, name)
            target.none.setChecked(False)
            target.editor.setPlainText(value)
        number = row(dialog, "Numero")
        number.none.setChecked(False)
        number.editor.setText(exact)

    assert edit_with(two_documents, first) == [True]
    values = stored(path)
    assert values["Texto"] == "caf\u00e9" and values["Otro"] == "cafe\u0301" and values["Numero"] == exact
    assert values["Texto"] != values["Otro"] and len(values["Texto"]) != len(values["Otro"])
    assert table_texts(window.doc_attribute_table)["Numero"] == exact.replace(".", ",")  # a lossless display

    def other(dialog: DocumentAttributesDialog) -> None:
        row(dialog, "Fecha").none.setChecked(False)

    edit_with(two_documents, other)  # saving another attribute leaves the decimal exactly as stored
    assert stored(path)["Numero"] == exact

    def comma(dialog: DocumentAttributesDialog) -> None:
        number = row(dialog, "Numero")
        number.editor.setText("0,1")
        dialog._accept()  # a decimal comma is a conversion: the first confirmation only rewrites the field
        assert dialog.result() != 1 and number.editor.text() == "0.1"
        assert dialog.banner.text() == messages.ATTRIBUTE_CONVERTED_BANNER

    edit_with(two_documents, comma)
    assert stored(path)["Numero"] == "0.1"


def test_an_invalid_date_or_decimal_never_causes_a_partial_write(two_documents: Fixture) -> None:
    window, _prompts, path, ids, docs = two_documents
    window.documents.setCurrentRow(0)
    settle_now(window)
    before = query(path, "SELECT * FROM document_attribute_value")
    for bad in ({ids["Numero"]: "1.50"}, {ids["Fecha"]: "2026-02-30"}, {ids["Numero"]: "1e3"}):
        changes: dict[AttributeId, str | None] = {ids["Texto"]: "valido", **bad}
        window._submit(
            worker_module.SetDocumentAttributes(docs["uno"], {}, changes), lambda v: None, window._values_failed
        )
        settle_now(window)
        assert window.banner_kind == "refusal"
        assert query(path, "SELECT * FROM document_attribute_value") == before  # the valid text was not written


# --- the combined group and attribute panels: concurrency and lifecycle --------------------------------------------


@pytest.fixture
def populated(window: MainWindow, prompts: FakePrompts, wait: Wait, tmp_path: Path) -> tuple[MainWindow, Path]:
    """Two documents; groups A (with document 0) and B; one text attribute with a different value on each document."""
    path = tmp_path / "paneles.aspicio"
    prompts.new = (path, "Proyecto sintetico", "Autoria sintetica")
    window.action_new.trigger()
    wait(lambda: window.idle)
    for name in ("uno", "dos"):
        source = tmp_path / f"{name}.txt"
        source.write_bytes(f"Documento {name}\n".encode())
        prompts.imports = [source]
        window.action_import.trigger()
        wait(lambda: window.idle)
    for name in ("A", "B"):
        prompts.group_forms = [(name, "")]
        window.action_new_group.trigger()
        wait(lambda: window.idle)
    window.groups.setCurrentRow(
        next(r for r in range(window.groups.count()) if window.groups.item(r).text() == "A (0)")
    )
    prompts.member_choices = [frozenset({0})]
    window.action_group_members.trigger()
    wait(lambda: window.idle)
    prompts.attribute_forms = [("Texto", "", AttributeType.TEXT)]
    window.action_new_attribute.trigger()
    wait(lambda: window.idle)
    ids = {a.name: a.attribute_id for a in window._attributes}
    for index, text in enumerate(("valor 0", "valor 1")):
        window.documents.setCurrentRow(index)
        wait(lambda: window.idle)
        prompts.value_edits = [{ids["Texto"]: text}]
        window.action_edit_document_attributes.trigger()
        wait(lambda: window.idle)
    return window, path


def panels(window: MainWindow) -> tuple[list[str], list[str], list[str]]:
    groups = [window.groups.item(r).text() for r in range(window.groups.count())]
    members = [window.group_members.item(r).text() for r in range(window.group_members.count())]
    values = [cell(window.doc_attribute_table, r, 2) for r in range(window.doc_attribute_table.rowCount())]
    return groups, members, values


def test_document_and_group_selection_with_every_reply_in_the_worst_order_never_shows_a_stale_state(
    populated: tuple[MainWindow, Path], wait: Wait
) -> None:
    window, _path = populated
    window.groups.setCurrentRow(
        next(r for r in range(window.groups.count()) if window.groups.item(r).text() == "A (1)")
    )
    window.documents.setCurrentRow(1)
    wait(lambda: window.idle)  # the second document ("dos") is shown: its attribute value is "valor 1"
    assert panels(window)[2] == ["valor 1"]
    final_groups = panels(window)[0]
    with Held(window) as held:
        window.documents.setCurrentRow(0)  # document A ...
        window.documents.setCurrentRow(1)  # ... B ...
        window.documents.setCurrentRow(0)  # ... A again
        window._reload_groups()
        window._reload_groups()  # a repeated same-key refresh
        for row_index in (1, 0, 1, 0):
            window.groups.setCurrentRow(row_index)  # group selection reads nothing
        pump_until(lambda: len(held.replies) == 8)  # 3 documents + 3 attribute reads + 2 group reads
        attribute_reads = held.of("LoadDocumentAttributes")
        group_reads = held.of("LoadGroups")
        assert len(attribute_reads) == 3 and len(group_reads) == 2
        # worst order: the newest of each kind first, then every older one, then the document loads
        order = [attribute_reads[2], group_reads[1], attribute_reads[1], attribute_reads[0], group_reads[0]]
        order += held.of("LoadDocument")
        states: list[tuple[list[str], list[str], list[str]]] = []
        for reply in order:
            window._on_reply(reply)
            states.append(panels(window))
    assert window.idle
    assert panels(window)[2] == ["valor 0"]  # the last selected document is "uno"
    for groups, _members, values in states:
        assert values in ([], ["valor 0"])  # never the value of a document that was left
        assert groups == final_groups  # the repeated refresh never changed the list
    discarded = [(n, s) for _i, n, s in window.request_log if s == "discarded"]
    assert discarded.count(("LoadDocumentAttributes", "discarded")) == 2 and ("LoadGroups", "discarded") in discarded


def test_an_old_error_arriving_after_a_newer_success_changes_neither_panel(
    populated: tuple[MainWindow, Path], wait: Wait, monkeypatch: pytest.MonkeyPatch
) -> None:
    from aspicioqda.domain.errors import ErrorCode, StorageError

    window, _path = populated
    real_groups = vars(worker_module)["document_groups"]
    real_attributes = vars(worker_module)["document_attributes"]
    calls = {"groups": 0, "attributes": 0}

    def groups_first_fails(session: Any) -> Any:
        calls["groups"] += 1
        if calls["groups"] == 1:
            raise StorageError(ErrorCode.IO_FAILURE, detail={"reason": "injected"})
        return real_groups(session)

    def attributes_first_fails(*args: Any) -> Any:
        calls["attributes"] += 1
        if calls["attributes"] == 1:
            raise StorageError(ErrorCode.IO_FAILURE, detail={"reason": "injected"})
        return real_attributes(*args)

    monkeypatch.setattr(worker_module, "document_groups", groups_first_fails)
    monkeypatch.setattr(worker_module, "document_attributes", attributes_first_fails)
    before = panels(window)
    banner = (window.banner_kind, window.banner.text())
    window._reload_groups()
    window._reload_groups()
    window._reload_document_attributes()
    window._reload_document_attributes()
    wait(lambda: window.idle)
    assert calls == {"groups": 2, "attributes": 2} and panels(window) == before
    assert (window.banner_kind, window.banner.text()) == banner  # the obsolete errors were not shown


def test_closing_the_project_with_group_and_attribute_reads_pending_leaves_both_panels_empty(
    populated: tuple[MainWindow, Path], wait: Wait
) -> None:
    window, path = populated
    window._reload_groups()
    window._reload_attributes()
    window._reload_document_attributes()  # reads are still on their way ...
    window.action_close.trigger()  # ... when the project is closed
    wait(lambda: window.idle)
    assert window.groups.count() == 0 and window.attributes.rowCount() == 0
    assert window.doc_attribute_table.rowCount() == 0
    assert window._groups == () and window._attributes == () and window._doc_attrs is None
    assert lock_is_free(path)


def test_closing_the_window_while_a_value_change_runs_lets_it_finish_with_a_group_read_pending(
    populated: tuple[MainWindow, Path], prompts: FakePrompts, wait: Wait, monkeypatch: pytest.MonkeyPatch
) -> None:
    window, path = populated
    entered, release = threading.Event(), threading.Event()
    real = vars(worker_module)["set_document_attributes"]

    def blocked(*args: Any, **kwargs: Any) -> Any:
        entered.set()
        assert release.wait(30)
        return real(*args, **kwargs)

    monkeypatch.setattr(worker_module, "set_document_attributes", blocked)
    ids = {a.name: a.attribute_id for a in window._attributes}
    window.documents.setCurrentRow(0)
    wait(lambda: window.idle)
    prompts.value_edits = [{ids["Texto"]: "durante el cierre"}]
    window.action_edit_document_attributes.trigger()
    pump_until(entered.is_set)
    assert window.change_pending
    window._reload_groups()  # a read is queued behind the running change
    threading.Timer(0.3, release.set).start()
    window.close()
    assert window.worker.isFinished() and lock_is_free(path)
    assert ("durante el cierre",) in query(path, "SELECT value FROM document_attribute_value")  # never cut short


def test_during_a_migration_no_group_or_attribute_action_can_start_and_the_panels_load_afterwards(
    window: MainWindow, prompts: FakePrompts, wait: Wait, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = build_v1(tmp_path)
    gate = Gate(monkeypatch)
    prompts.migration_answers = [True]
    prompts.open = path
    window.action_open.trigger()
    wait(gate.entered.is_set)
    for action in (
        window.action_new_group,
        window.action_new_attribute,
        window.action_edit_attribute,
        window.action_edit_document_attributes,
        window.action_group_members,
    ):
        assert not action.isEnabled()  # the migration is a change in progress and no project is open yet
    assert window.groups.count() == 0 and window.attributes.rowCount() == 0
    gate.release.set()
    wait(lambda: window.idle)
    assert window.status_label.text().startswith("Proyecto abierto") and read_header(path).user_version == 2
    assert window.action_new_group.isEnabled() and window.action_new_attribute.isEnabled()
    assert window.attribute_hint.text().endswith(messages.NO_ATTRIBUTES)  # a normal, empty v2 project
    assert window.group_hint.text() == messages.NO_GROUPS
