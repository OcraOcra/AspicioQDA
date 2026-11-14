"""Typed document attributes in the main window (Stage A7.4; offscreen, synthetic projects only).

The real session worker thread runs every command; the dialogs are scripted. Strict latest-request-wins is checked after
every delivered reply, as in the groups panel (A7.3) and the retrieval panel (Stage 6b.2): a reply applies only if it
answers the newest request of its panel, and the document panel's reply must also be for the selected document.
"""

import sqlite3
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QDate, QEvent, QMimeData, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDateEdit,
    QLineEdit,
    QPlainTextEdit,
    QTableWidget,
    QTableWidgetItem,
    QToolBar,
    QToolButton,
    QWidget,
)

from aspicioqda.domain.attribute_values import AttributeType
from aspicioqda.domain.errors import ErrorCode, StorageError
from aspicioqda.domain.ids import AttributeId
from aspicioqda.storage.locking import acquire_project_lock
from aspicioqda.ui import messages
from aspicioqda.ui import worker as worker_module
from aspicioqda.ui.attribute_dialogs import AttributeFormDialog, DocumentAttributesDialog, suggest_number
from aspicioqda.ui.main_window import MainWindow
from aspicioqda.ui.worker import Reply

type Wait = Callable[[Callable[[], bool]], None]

SECRET_NAME = "Atributo confidencial Hospital San Juan"
SECRET_VALUE = "valor secreto del participante 7"


def lock_is_free(path: Path) -> bool:
    with acquire_project_lock(path, retry_seconds=0):
        return True


def oracle(path: Path, sql: str, parameters: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        return list(conn.execute(sql, parameters).fetchall())
    finally:
        conn.close()


def cell(table: QTableWidget, row: int, column: int) -> QTableWidgetItem:
    item = table.item(row, column)
    assert item is not None
    return item


def texts(table: QTableWidget) -> list[tuple[str, str, str]]:
    return [
        (cell(table, r, 0).text(), cell(table, r, 1).text(), cell(table, r, 2).text()) for r in range(table.rowCount())
    ]


def plain(row: Any) -> QPlainTextEdit:
    assert isinstance(row.editor, QPlainTextEdit)
    return row.editor


def line(row: Any) -> QLineEdit:
    assert isinstance(row.editor, QLineEdit)
    return row.editor


def day(row: Any) -> QDateEdit:
    assert isinstance(row.editor, QDateEdit)
    return row.editor


class Env:
    """A window with an open synthetic project holding three imported documents (doc0, doc1, doc2)."""

    def __init__(self, window: MainWindow, prompts: Any, wait: Wait, path: Path) -> None:
        self.window, self.prompts, self.wait, self.path = window, prompts, wait, path

    def settle(self) -> None:
        self.wait(lambda: self.window.idle)

    def make_attribute(self, name: str, kind: AttributeType, description: str = "") -> None:
        self.prompts.attribute_forms = [(name, description, kind)]
        self.window.action_new_attribute.trigger()
        self.settle()

    def select_attribute(self, name: str) -> None:
        for row in range(self.window.attributes.rowCount()):
            if cell(self.window.attributes, row, 0).text() == name:
                self.window.attributes.setCurrentCell(row, 0)
                return
        raise AssertionError(f"attribute {name} not listed")

    def select_document(self, index: int) -> None:
        self.window.documents.setCurrentRow(index)
        self.settle()

    def ids(self) -> dict[str, AttributeId]:
        return {a.name: a.attribute_id for a in self.window._attributes}

    def save_values(self, **by_name: str | None) -> None:
        """Script the value editor: every row keeps its value except the named ones (``None`` = no value)."""
        shown = self.window._doc_attrs
        assert shown is not None
        ids = self.ids()
        answer: dict[AttributeId, str | None] = {row.attribute_id: row.value for row in shown.rows}
        for name, value in by_name.items():
            answer[ids[name.replace("_", " ")]] = value
        self.prompts.value_edits = [answer]
        self.window.action_edit_document_attributes.trigger()
        self.settle()

    def definitions(self) -> list[tuple[str, str, str]]:
        return texts(self.window.attributes)

    def values(self) -> list[tuple[str, str, str]]:
        return texts(self.window.doc_attribute_table)


@pytest.fixture
def env(window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path) -> Env:
    path = tmp_path / "estudio.aspicio"
    prompts.new = (path, "Proyecto sintetico", "Autoria sintetica")
    window.action_new.trigger()
    wait(lambda: window.idle)
    folder = tmp_path / "fuentes"
    folder.mkdir()
    for i in range(3):
        source = folder / f"doc{i}.txt"
        source.write_bytes(f"Documento {i}\nTexto de prueba numero {i}.\n".encode())
        prompts.imports = [source]
        window.action_import.trigger()
        wait(lambda: window.idle)
    assert window.documents.count() == 3
    return Env(window, prompts, wait, path)


# --- the panels ---------------------------------------------------------------------------------------------------


def test_the_empty_state_says_what_to_do(env: Env) -> None:
    w = env.window
    assert messages.NO_ATTRIBUTES in w.attribute_hint.text() and env.definitions() == []
    assert w.action_new_attribute.isEnabled()
    for action in (w.action_edit_attribute, w.action_delete_attribute, w.action_edit_document_attributes):
        assert not action.isEnabled()
    env.select_document(0)
    assert messages.NO_ATTRIBUTES in w.doc_attribute_hint.text() and env.values() == []
    assert not w.action_edit_document_attributes.isEnabled()  # nothing to edit until an attribute exists
    w.edit_document_attributes()
    assert w.banner.text() == messages.DEFINE_ATTRIBUTES_FIRST


def test_no_document_selected_says_so_and_editing_is_refused(env: Env) -> None:
    w = env.window
    env.make_attribute("Sector", AttributeType.TEXT)
    w.documents.setCurrentRow(-1)  # the last imported document is selected after the import: clear the selection
    env.settle()
    assert messages.NO_DOCUMENT_SELECTED in w.doc_attribute_hint.text()
    assert not w.action_edit_document_attributes.isEnabled()
    w.edit_document_attributes()
    assert w.banner.text() == messages.NO_DOCUMENT_FOR_ATTRIBUTES


def test_creating_attributes_lists_them_with_type_and_count_in_spanish_collation_order(env: Env) -> None:
    env.make_attribute("\u00c1rea", AttributeType.TEXT, "primera")
    env.make_attribute("Zona", AttributeType.NUMBER)
    env.make_attribute("Edad", AttributeType.DATE)
    env.make_attribute("Activo", AttributeType.BOOLEAN)
    assert env.prompts.attribute_forms_shown[0] == (messages.ATTRIBUTE_FORM_NEW, "", "", None)  # the type is chosen
    assert env.definitions() == [
        ("Activo", "S\u00ed/No", "0"),
        ("\u00c1rea", "Texto", "0"),  # Spanish collation puts it with A, not after Z
        ("Edad", "Fecha", "0"),
        ("Zona", "N\u00famero", "0"),
    ]
    assert env.window.attribute_hint.text() == messages.ATTRIBUTES_TITLE  # no hint once there is an attribute
    assert env.window.banner.text() == messages.ATTRIBUTE_CREATED
    assert oracle(env.path, "SELECT count(*) FROM attribute") == [(4,)]


@pytest.mark.parametrize(("name", "reason"), [(" ", "whitespace_only"), ("", "empty"), ("x" * 129, "too_long")])
def test_an_invalid_name_is_refused_with_a_spanish_message_and_nothing_is_created(
    env: Env, name: str, reason: str
) -> None:
    env.make_attribute(name, AttributeType.TEXT)
    assert env.window.banner_kind == "refusal" and messages.attribute_name_text(reason) in env.window.banner.text()
    assert env.definitions() == [] and oracle(env.path, "SELECT count(*) FROM attribute") == [(0,)]


def test_a_duplicate_name_is_refused_but_nfc_and_nfd_are_different_names(env: Env) -> None:
    env.make_attribute("Sector caf\u00e9", AttributeType.TEXT)
    env.make_attribute("Sector caf\u00e9", AttributeType.NUMBER)
    assert "Ya existe un atributo con ese nombre." in env.window.banner.text()
    env.make_attribute("Sector cafe\u0301", AttributeType.TEXT)  # a different name
    assert len(env.definitions()) == 2


def test_a_document_shows_its_attributes_with_missing_false_and_true_apart(env: Env) -> None:
    for name, kind in (("A texto", AttributeType.TEXT), ("B numero", AttributeType.NUMBER)):
        env.make_attribute(name, kind)
    env.make_attribute("C fecha", AttributeType.DATE)
    env.make_attribute("D activo", AttributeType.BOOLEAN)
    env.make_attribute("E marca", AttributeType.BOOLEAN)
    env.make_attribute("F otra", AttributeType.BOOLEAN)
    env.select_document(0)
    assert [v for _n, _t, v in env.values()] == [messages.NO_VALUE_SHOWN] * 6
    env.save_values(
        A_texto="l\u00ednea uno\nl\u00ednea dos",
        B_numero="-1234.5",
        C_fecha="2026-11-07",
        D_activo="true",
        E_marca="false",
    )
    assert env.values() == [
        ("A texto", "Texto", "l\u00ednea uno l\u00ednea dos"),
        ("B numero", "N\u00famero", "-1234,5"),  # Spanish locale display: decimal comma
        ("C fecha", "Fecha", "07/11/2026"),  # dd/mm/aaaa
        ("D activo", "S\u00ed/No", "S\u00ed"),
        ("E marca", "S\u00ed/No", "No"),  # false is a value ...
        ("F otra", "S\u00ed/No", messages.NO_VALUE_SHOWN),  # ... and missing is another thing
    ]
    stored = dict(oracle(env.path, "SELECT attribute_id, value FROM document_attribute_value"))
    ids = env.ids()
    assert stored[ids["B numero"]] == "-1234.5" and stored[ids["C fecha"]] == "2026-11-07"  # canonical storage
    assert stored[ids["E marca"]] == "false" and ids["F otra"] not in stored  # no row for a missing value
    table = env.window.doc_attribute_table
    assert cell(table, 1, 2).toolTip() == "-1234.5" and cell(table, 5, 2).toolTip() == messages.NO_VALUE_SHOWN
    assert env.window.banner.text() == messages.attribute_values_saved_text(5, 0, 0)
    assert [v for _n, _t, v in env.definitions()] == ["1"] * 5 + ["0"]  # value counts follow
    env.select_document(1)
    assert [v for _n, _t, v in env.values()] == [messages.NO_VALUE_SHOWN] * 6  # another document: its own values
    env.select_document(0)
    assert env.values()[4][2] == "No"


def test_several_values_are_one_change_and_clearing_removes_the_row(env: Env) -> None:
    env.make_attribute("Uno", AttributeType.TEXT)
    env.make_attribute("Dos", AttributeType.TEXT)
    env.select_document(0)
    before = len(env.window.request_log)
    env.save_values(Uno="a", Dos="b")
    sets = [n for _i, n, s in env.window.request_log[before:] if n == "SetDocumentAttributes" and s == "queued"]
    assert len(sets) == 1  # the whole dialog is one request, one transaction
    assert oracle(env.path, "SELECT count(*) FROM document_attribute_value") == [(2,)]
    env.save_values(Uno=None)  # the explicit "Sin valor"
    assert oracle(env.path, "SELECT count(*) FROM document_attribute_value") == [(1,)]
    assert env.values() == [("Dos", "Texto", "b"), ("Uno", "Texto", messages.NO_VALUE_SHOWN)]
    assert env.window.banner.text() == messages.attribute_values_saved_text(0, 0, 1)


def test_an_unchanged_editor_sends_no_request(env: Env) -> None:
    env.make_attribute("Uno", AttributeType.TEXT)
    env.select_document(0)
    env.save_values(Uno="a")
    submitted = len(env.window.request_log)
    env.save_values()  # the editor returns every value as it was
    assert env.window.banner.text() == messages.ATTRIBUTE_UNCHANGED and len(env.window.request_log) == submitted


def test_editing_an_attribute_shows_the_fixed_type_and_an_unchanged_form_does_nothing(env: Env) -> None:
    env.make_attribute("Viejo", AttributeType.NUMBER, "d1")
    env.select_attribute("Viejo")
    env.prompts.attribute_forms = [("Nuevo", "d2", AttributeType.TEXT)]  # even a different "type" answer is ignored
    env.window.action_edit_attribute.trigger()
    env.settle()
    assert env.prompts.attribute_forms_shown[-1] == (messages.ATTRIBUTE_FORM_EDIT, "Viejo", "d1", AttributeType.NUMBER)
    assert env.definitions() == [("Nuevo", "N\u00famero", "0")]
    assert oracle(env.path, "SELECT name, value_type, description FROM attribute") == [("Nuevo", "number", "d2")]
    submitted = len(env.window.request_log)
    env.select_attribute("Nuevo")
    env.prompts.attribute_forms = [("Nuevo", "d2", AttributeType.NUMBER)]
    env.window.action_edit_attribute.trigger()
    assert env.window.banner.text() == messages.ATTRIBUTE_UNCHANGED and len(env.window.request_log) == submitted


def test_deleting_an_attribute_asks_first_reports_the_count_and_keeps_the_documents(env: Env) -> None:
    env.make_attribute("Uno", AttributeType.TEXT)
    env.make_attribute("Dos", AttributeType.TEXT)
    for index in (0, 1):
        env.select_document(index)
        env.save_values(Uno=f"v{index}", Dos="w")
    env.select_attribute("Uno")
    env.prompts.attribute_confirmations = [False]
    env.window.action_delete_attribute.trigger()
    _title, text, accept = env.prompts.attribute_confirmations_shown[-1]
    assert accept == messages.ATTRIBUTE_DELETE_ACCEPT and "Uno" in text and "2 valores" in text
    assert len(env.definitions()) == 2  # declined: nothing happened
    env.prompts.attribute_confirmations = [True]
    env.window.action_delete_attribute.trigger()
    env.settle()
    assert [n for n, _t, _c in env.definitions()] == ["Dos"] and [n for n, _t, _v in env.values()] == ["Dos"]
    assert "2 valores" in env.window.banner.text() and env.window.documents.count() == 3
    assert oracle(env.path, "SELECT count(*) FROM document") == [(3,)]
    assert oracle(env.path, "SELECT count(*) FROM document_attribute_value") == [(2,)]  # only Dos' values remain


def test_singular_counts_use_the_singular(env: Env) -> None:
    env.make_attribute("Uno", AttributeType.TEXT)
    env.select_document(0)
    env.save_values(Uno="a")
    env.select_attribute("Uno")
    env.prompts.attribute_confirmations = [False]
    env.window.action_delete_attribute.trigger()
    assert "1 valor de documentos" in env.prompts.attribute_confirmations_shown[-1][1]
    assert "1 valores" not in env.prompts.attribute_confirmations_shown[-1][1]
    assert messages.attribute_values_saved_text(1, 1, 1) == (
        "Atributos guardados (1 a\u00f1adido, 1 modificado, 1 quitado)."
    )
    assert "(0 valores)" in messages.attribute_deleted_text(0) and "(1 valor)" in messages.attribute_deleted_text(1)


def test_actions_without_a_selection_are_refused(env: Env) -> None:
    env.window.edit_attribute()
    assert env.window.banner.text() == messages.NO_ATTRIBUTE_SELECTED
    env.window.delete_attribute()
    assert env.window.banner.text() == messages.NO_ATTRIBUTE_SELECTED


def test_a_stale_value_view_is_refused_in_spanish_and_nothing_is_overwritten(env: Env) -> None:
    env.make_attribute("Uno", AttributeType.TEXT)
    env.select_document(0)
    w = env.window
    stale = w._doc_attrs
    env.save_values(Uno="de otra persona")  # the stored values move on
    w._doc_attrs = stale  # the window is (artificially) still showing the old view
    env.prompts.value_edits = [{env.ids()["Uno"]: "mio"}]
    w.action_edit_document_attributes.trigger()
    env.settle()
    assert w.banner_kind == "refusal" and "cambiaron mientras tanto" in w.banner.text()
    assert oracle(env.path, "SELECT value FROM document_attribute_value") == [("de otra persona",)]
    assert env.values()[0][2] == "de otra persona"  # the panel was refreshed from what is stored


def test_a_stale_definition_view_is_refused_for_edit_and_delete_and_the_list_is_refreshed(env: Env) -> None:
    env.make_attribute("Uno", AttributeType.TEXT)
    env.select_attribute("Uno")
    w = env.window
    stale = w._attributes
    env.prompts.attribute_forms = [("Dos", "", AttributeType.TEXT)]
    w.action_edit_attribute.trigger()
    env.settle()
    w._attributes = stale
    w.attributes.setCurrentCell(0, 0)
    env.prompts.attribute_forms = [("Tres", "", AttributeType.TEXT)]
    w.action_edit_attribute.trigger()
    env.settle()
    assert w.banner_kind == "refusal" and "cambi\u00f3 o ya no existe" in w.banner.text()
    assert env.definitions() == [("Dos", "Texto", "0")]
    assert oracle(env.path, "SELECT name FROM attribute") == [("Dos",)]


def test_a_reopened_project_shows_the_same_attributes_and_values(env: Env) -> None:
    env.make_attribute("Edad", AttributeType.NUMBER, "a\u00f1os")
    env.make_attribute("Activo", AttributeType.BOOLEAN)
    env.select_document(1)
    env.save_values(Edad="42", Activo="false")
    shown = (env.definitions(), env.values())
    env.window.action_close.trigger()
    env.settle()
    assert env.window.attributes.rowCount() == 0 and env.window.doc_attribute_table.rowCount() == 0
    env.prompts.open = env.path
    env.window.action_open.trigger()
    env.settle()
    env.select_document(1)
    assert (env.definitions(), env.values()) == shown


# --- strict latest-request-wins -----------------------------------------------------------------------------------


class Held:
    """Collect the worker's replies instead of delivering them, so a test can deliver them in any order."""

    def __init__(self, window: MainWindow) -> None:
        self.window = window
        self.replies: list[Reply] = []

    def __enter__(self) -> Held:
        self.window.worker.replied.disconnect(self.window._on_reply)
        self.window.worker.replied.connect(self.replies.append)
        return self

    def __exit__(self, *_exc: object) -> None:
        self.window.worker.replied.disconnect(self.replies.append)
        self.window.worker.replied.connect(self.window._on_reply)

    def of(self, name: str) -> list[Reply]:
        return [r for r in self.replies if type(r.request).__name__ == name]


def two_documents_with_values(env: Env) -> None:
    env.make_attribute("Uno", AttributeType.TEXT)
    env.select_document(0)
    env.save_values(Uno="valor A")
    env.select_document(1)
    env.save_values(Uno="valor B")


def test_a_b_a_selection_with_replies_in_the_worst_order_shows_only_the_current_document(env: Env) -> None:
    two_documents_with_values(env)
    w = env.window
    with Held(w) as held:
        w.documents.setCurrentRow(0)  # A
        w.documents.setCurrentRow(1)  # B
        w.documents.setCurrentRow(0)  # A again
        env.wait(lambda: len(held.replies) == 6)
        first_a, only_b, last_a = held.of("LoadDocumentAttributes")
        for reply in (last_a, only_b, first_a, *held.of("LoadDocument")):  # newest first, the obsolete ones after
            w._on_reply(reply)
            assert env.values() in ([], [("Uno", "Texto", "valor A")])  # never B's value, never a mix
    assert env.values() == [("Uno", "Texto", "valor A")] and w.idle
    discarded = [i for i, n, s in w.request_log if n == "LoadDocumentAttributes" and s == "discarded"]
    assert len(discarded) >= 2  # the two obsolete replies were recorded as discarded, not applied


def test_an_old_reply_for_the_previous_document_arriving_last_never_replaces_the_current_one(env: Env) -> None:
    two_documents_with_values(env)
    w = env.window
    with Held(w) as held:
        w.documents.setCurrentRow(0)
        w.documents.setCurrentRow(1)
        env.wait(lambda: len(held.replies) == 4)
        for_a, for_b = held.of("LoadDocumentAttributes")
        w._on_reply(for_b)
        assert env.values() == [("Uno", "Texto", "valor B")]
        w._on_reply(for_a)  # arrives last, belongs to the document the user already left
        assert env.values() == [("Uno", "Texto", "valor B")]
        for reply in held.of("LoadDocument"):
            w._on_reply(reply)
    assert w.idle and env.values() == [("Uno", "Texto", "valor B")]


def test_a_value_update_followed_by_a_same_document_refresh_never_shows_the_old_value_again(env: Env) -> None:
    two_documents_with_values(env)  # document B is selected and holds "valor B"
    w = env.window
    with Held(w) as held:
        env.prompts.value_edits = [{env.ids()["Uno"]: "valor nuevo"}]
        env.prompts.value_edit_hook = w._reload_document_attributes  # R1 is queued while the editor is open ...
        w.action_edit_document_attributes.trigger()  # ... and the change right behind it
        env.wait(lambda: len(held.replies) == 2)
        r1 = held.of("LoadDocumentAttributes")[0]
        saved = held.of("SetDocumentAttributes")[0]
        w._on_reply(saved)  # its handler asks for the definitions and the document's attributes again (R2)
        env.wait(lambda: len(held.replies) == 4)
        r2 = held.of("LoadDocumentAttributes")[1]
        w._on_reply(r2)
        assert env.values() == [("Uno", "Texto", "valor nuevo")]
        w._on_reply(r1)  # the read from before the change arrives after the newer one
        assert env.values() == [("Uno", "Texto", "valor nuevo")]
        for reply in held.replies:
            if reply not in (saved, r1, r2):
                w._on_reply(reply)
    assert w.idle and env.values() == [("Uno", "Texto", "valor nuevo")]
    assert oracle(env.path, "SELECT value FROM document_attribute_value ORDER BY value") == [
        ("valor A",),
        ("valor nuevo",),
    ]


def test_a_definition_edit_followed_by_older_loads_never_brings_the_old_name_back(env: Env) -> None:
    two_documents_with_values(env)
    w = env.window
    env.select_attribute("Uno")
    with Held(w) as held:
        w._reload_attributes()  # L1: read before the edit
        w._reload_document_attributes()
        env.prompts.attribute_forms = [("Renombrado", "", AttributeType.TEXT)]
        w.action_edit_attribute.trigger()
        env.wait(lambda: len(held.replies) == 3)
        old_definitions = held.of("LoadAttributes")[0]
        old_values = held.of("LoadDocumentAttributes")[0]
        w._on_reply(held.of("EditAttribute")[0])
        env.wait(lambda: len(held.replies) == 5)
        for reply in (held.of("LoadAttributes")[1], held.of("LoadDocumentAttributes")[1]):
            w._on_reply(reply)
        assert env.definitions()[0][0] == "Renombrado" and env.values()[0][0] == "Renombrado"
        w._on_reply(old_definitions)  # obsolete
        w._on_reply(old_values)  # obsolete
        assert env.definitions()[0][0] == "Renombrado" and env.values()[0][0] == "Renombrado"
    assert w.idle


def test_a_deleted_attribute_never_reappears_from_an_older_read(env: Env) -> None:
    two_documents_with_values(env)
    w = env.window
    env.select_attribute("Uno")
    with Held(w) as held:
        w._reload_document_attributes()  # read before the deletion: still lists the attribute
        w._reload_attributes()
        env.prompts.attribute_confirmations = [True]
        w.action_delete_attribute.trigger()
        env.wait(lambda: len(held.replies) == 3)
        old_values, old_definitions = held.of("LoadDocumentAttributes")[0], held.of("LoadAttributes")[0]
        w._on_reply(held.of("DeleteAttribute")[0])
        env.wait(lambda: len(held.replies) == 5)
        for reply in (held.of("LoadAttributes")[1], held.of("LoadDocumentAttributes")[1]):
            w._on_reply(reply)
        assert env.definitions() == [] and env.values() == []
        w._on_reply(old_values)
        w._on_reply(old_definitions)
        assert env.definitions() == [] and env.values() == []  # the deleted attribute is not shown again
    assert w.idle and oracle(env.path, "SELECT count(*) FROM document_attribute_value") == [(0,)]


def test_an_obsolete_error_never_clears_newer_results(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    two_documents_with_values(env)
    w = env.window
    real = vars(worker_module)["document_attributes"]
    calls: list[int] = []

    def first_fails(*args: Any) -> Any:
        calls.append(1)
        if len(calls) == 1:
            raise StorageError(ErrorCode.IO_FAILURE, detail={"reason": "injected"})
        return real(*args)

    monkeypatch.setattr(worker_module, "document_attributes", first_fails)
    banner = (w.banner_kind, w.banner.text())
    w._reload_document_attributes()  # fails ...
    w._reload_document_attributes()  # ... but is already obsolete when its error arrives
    env.settle()
    assert len(calls) == 2 and env.values() == [("Uno", "Texto", "valor B")]
    assert (w.banner_kind, w.banner.text()) == banner  # and the obsolete error did not replace the banner


def test_a_failed_current_load_clears_the_panel_instead_of_showing_outdated_values(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    two_documents_with_values(env)
    monkeypatch.setattr(
        worker_module,
        "document_attributes",
        lambda *a: (_ for _ in ()).throw(StorageError(ErrorCode.IO_FAILURE, detail={"reason": "injected"})),
    )
    env.window._reload_document_attributes()
    env.settle()
    assert env.values() == [] and env.window.banner_kind == "refusal"
    assert not env.window.action_edit_document_attributes.isEnabled()


def test_closing_the_project_with_reads_pending_leaves_no_attributes_behind(env: Env) -> None:
    two_documents_with_values(env)
    w = env.window
    w._reload_attributes()
    w._reload_document_attributes()  # reads are still on their way ...
    w.action_close.trigger()  # ... when the project is closed
    env.settle()
    assert w.attributes.rowCount() == 0 and w.doc_attribute_table.rowCount() == 0
    assert w._attributes == () and w._doc_attrs is None
    assert w.status_label.text() == "Sin proyecto abierto" and lock_is_free(env.path)
    assert not w.action_new_attribute.isEnabled() and not w.action_edit_document_attributes.isEnabled()


def test_closing_the_window_during_a_value_change_lets_it_finish(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    env.make_attribute("Uno", AttributeType.TEXT)
    env.select_document(0)
    w = env.window
    entered, release = threading.Event(), threading.Event()
    real = vars(worker_module)["set_document_attributes"]

    def blocked(*args: Any, **kwargs: Any) -> Any:
        entered.set()
        assert release.wait(30)
        return real(*args, **kwargs)

    monkeypatch.setattr(worker_module, "set_document_attributes", blocked)
    env.prompts.value_edits = [{env.ids()["Uno"]: "guardado"}]
    w.action_edit_document_attributes.trigger()
    env.wait(entered.is_set)
    assert w.change_pending and not w.action_new_attribute.isEnabled() and not w.action_edit_attribute.isEnabled()
    w._may_start_change()  # a second change is refused while one runs
    threading.Timer(0.3, release.set).start()
    w.close()
    assert w.worker.isFinished() and lock_is_free(env.path)
    assert oracle(env.path, "SELECT value FROM document_attribute_value") == [("guardado",)]  # never cut short
    assert ("SetDocumentAttributes", "discarded") in [(n, s) for _i, n, s in w.request_log]


# --- privacy -----------------------------------------------------------------------------------------------------


def test_refusals_shown_to_the_user_hold_no_names_or_values(env: Env) -> None:
    w = env.window
    env.make_attribute(SECRET_NAME, AttributeType.NUMBER)
    env.make_attribute(SECRET_NAME, AttributeType.TEXT)  # duplicate
    shown = [w.banner.text()]
    env.select_document(0)
    ids = env.ids()
    env.prompts.value_edits = [{ids[SECRET_NAME]: SECRET_VALUE}]  # not a number (the fake dialog does not check)
    w.action_edit_document_attributes.trigger()
    env.settle()
    shown.append(w.banner.text())
    assert w.banner_kind == "refusal" and "n\u00famero no v\u00e1lido" in w.banner.text().lower()
    env.select_attribute(SECRET_NAME)
    env.prompts.attribute_forms = [("x" * 200, "", AttributeType.NUMBER)]
    w.action_edit_attribute.trigger()
    env.settle()
    shown.append(w.banner.text())
    for text in [*shown, repr(w.request_log)]:
        assert SECRET_VALUE not in text
    for text in shown[:-1]:
        assert SECRET_NAME not in text
    assert oracle(env.path, "SELECT count(*) FROM document_attribute_value") == [(0,)]


# --- layout at 1280 pixels -----------------------------------------------------------------------------------------


def test_the_attribute_panel_uses_the_full_width_at_1280_pixels_and_has_its_own_actions(
    env: Env, qapp: QApplication
) -> None:
    """The offscreen platform has no real font metrics, so the visibility of every action (no overflow menu) is
    checked on native Windows by ``tools/gui_smoke_attributes.py``; here the structure: the buttons live in the panel,
    apart from the existing toolbars, and both tables get half of the width each.

    The window is created on a screen chosen by the test (never by the mouse pointer): the one that can host
    1280 x 720 logical pixels, with an integer device-pixel ratio when there is a choice, so the request is realized
    exactly. Without that, Qt creates the native window on the pointer's monitor and rescales it when it moves to the
    primary one (1280 x 720 became 1024 x 576 on a 1.25 ratio next to a 1.0 monitor). The size that really exists is
    read back; the layout is then measured against it and against the area that really contains the panel."""
    w = env.window
    requested = (1280, 720)

    def hosts(screen: Any) -> bool:
        area = screen.availableGeometry()
        return bool(area.width() >= requested[0] and area.height() >= requested[1])

    def preference(screen: Any) -> tuple[bool, bool, bool]:
        ratio = screen.devicePixelRatio()
        return hosts(screen), ratio == int(ratio), screen.name() == qapp.primaryScreen().name()

    screens = qapp.screens()
    target = max(screens, key=preference)
    w.create()  # the native window exists before it is shown, so that its screen can be set first
    handle = w.windowHandle()
    assert handle is not None
    handle.setScreen(target)
    w.move(target.availableGeometry().topLeft())
    w.resize(*requested)
    w.show()
    env.wait(lambda: w.isVisible() and handle.screen().name() == target.name())
    qapp.processEvents()
    realized = (w.width(), w.height())
    ratio = target.devicePixelRatio()
    if hosts(target) and ratio == int(ratio):
        assert realized == requested, (requested, realized, target.name(), ratio)  # the 1280 scenario really exists
    else:
        assert realized[0] <= requested[0] and realized[1] <= requested[1], (requested, realized, target.name(), ratio)
    rows = {row.objectName(): row for row in w.attribute_panel.findChildren(QWidget) if row.objectName()}
    for row_name, actions in (
        ("attributeActions", (w.action_new_attribute, w.action_edit_attribute, w.action_delete_attribute)),
        ("documentAttributeActions", (w.action_edit_document_attributes,)),
    ):
        buttons = rows[row_name].findChildren(QToolButton)
        assert [button.defaultAction() for button in buttons] == list(actions)  # one button per action, in the panel
    assert not w.attribute_panel.findChildren(QToolBar)  # no nested tool bar: it re-lays out the window's own
    central = w.centralWidget()
    assert central is not None
    stack = w.attribute_panel.parentWidget()
    assert stack is w.bottom_stack and w.attribute_panel.isVisible()
    # the area that really contains the panel: the panel takes all of it and it takes the central width but 18 pixels
    assert w.attribute_panel.width() == stack.width() >= central.width() - 24, (
        w.attribute_panel.width(),
        stack.width(),
        central.width(),
    )
    assert central.width() >= realized[0] - 80 and w.attribute_panel.width() >= realized[0] - 80  # 1200 at 1280
    both = w.attribute_panel.width() // 2 - 100  # 500 at 1280: each table gets half of the width
    assert w.doc_attribute_table.width() >= both and w.attributes.width() >= both
    assert central.height() > realized[1] - 420  # the panel leaves the document view usable (300 at 720 pixels high)


# --- the dialogs ---------------------------------------------------------------------------------------------------


def test_the_attribute_form_has_a_type_selector_only_when_creating(qapp: QApplication) -> None:
    new = AttributeFormDialog(None, "Nuevo atributo", "", "", None)
    assert new.type_combo is not None and [new.type_combo.itemData(i) for i in range(4)] == [
        "text",
        "number",
        "date",
        "boolean",
    ]
    assert not new.save.isEnabled() and new.hint.text() == messages.attribute_name_text("empty")
    for bad, reason in ((" ", "whitespace_only"), ("\t\n", "whitespace_only"), ("x" * 129, "too_long")):
        new.name_edit.setText(bad)
        assert not new.save.isEnabled() and new.hint.text() == messages.attribute_name_text(reason)
    padded = "  caf\u00e9 \U0001f600  "  # edge white space and an astral character are kept exactly
    new.name_edit.setText(padded)
    new.description_edit.setPlainText("  desc  ")
    new.type_combo.setCurrentIndex(2)
    assert new.save.isEnabled() and new.values() == (padded, "  desc  ", AttributeType.DATE)
    existing = AttributeFormDialog(None, "Editar atributo", "Existente", "d", AttributeType.NUMBER)
    assert existing.type_combo is None  # no selector: the type of an existing attribute cannot change
    assert existing.values() == ("Existente", "d", AttributeType.NUMBER)
    fixed = existing.findChild(type(existing.hint), "attributeTypeFixed")
    assert fixed is not None and fixed.text() == messages.attribute_type_label("number")


def rows_for(env_ids: dict[str, str], *specs: tuple[str, AttributeType, str | None]) -> tuple[Any, ...]:
    from aspicioqda.app.attributes import AttributeValueRow

    return tuple(AttributeValueRow(AttributeId(env_ids[name]), name, kind, "", value) for name, kind, value in specs)


IDS = {n: f"00000000-0000-4000-8000-00000000000{i}" for i, n in enumerate("abcdefg", start=1)}


def test_the_value_editor_has_one_editor_per_type_and_an_explicit_no_value(qapp: QApplication) -> None:
    rows = rows_for(
        IDS,
        ("a", AttributeType.TEXT, "  caf\u00e9  "),
        ("b", AttributeType.NUMBER, "-12.5"),
        ("c", AttributeType.DATE, "0001-01-01"),
        ("d", AttributeType.BOOLEAN, "false"),
        ("e", AttributeType.BOOLEAN, "true"),
        ("f", AttributeType.BOOLEAN, None),
        ("g", AttributeType.TEXT, None),
    )
    dialog = DocumentAttributesDialog(None, "Documento", rows)
    result = dialog.result_values()
    assert result == {
        AttributeId(IDS["a"]): "  caf\u00e9  ",  # exactly, white space kept
        AttributeId(IDS["b"]): "-12.5",
        AttributeId(IDS["c"]): "0001-01-01",
        AttributeId(IDS["d"]): "false",  # a boolean No is a value ...
        AttributeId(IDS["e"]): "true",
        AttributeId(IDS["f"]): None,  # ... and no value is another thing
        AttributeId(IDS["g"]): None,
    }
    assert dialog.save.isEnabled()
    boolean_false, boolean_none = dialog._rows[3], dialog._rows[5]
    assert not boolean_false.none.isChecked() and boolean_none.none.isChecked()
    assert not boolean_none.editor.isEnabled() and boolean_false.editor.isEnabled()
    boolean_none.none.setChecked(False)  # un-checking "Sin valor" assigns nothing by itself: a choice is needed
    assert not dialog.save.isEnabled()
    assert boolean_none.message.text() == messages.attribute_value_text("boolean", "not_boolean")
    choice = boolean_none.editor
    assert isinstance(choice, QComboBox)
    choice.setCurrentIndex(0)  # S\u00ed
    assert dialog.save.isEnabled() and dialog.result_values()[AttributeId(IDS["f"])] == "true"
    boolean_false.none.setChecked(True)  # checking it removes the value, whatever the editor shows
    assert dialog.result_values()[AttributeId(IDS["d"])] is None


def test_the_value_editor_refuses_invalid_input_with_spanish_messages_and_keeps_save_disabled(
    qapp: QApplication,
) -> None:
    dialog = DocumentAttributesDialog(
        None,
        "Documento",
        rows_for(IDS, ("a", AttributeType.TEXT, "x"), ("b", AttributeType.NUMBER, "1")),
    )
    text, number = dialog._rows[0], dialog._rows[1]
    plain(text).setPlainText("")  # empty text is not a value: use "Sin valor"
    assert not dialog.save.isEnabled() and text.message.text() == messages.attribute_value_text("text", "empty")
    plain(text).setPlainText("y" * 1001)
    assert not dialog.save.isEnabled() and text.message.text() == messages.attribute_value_text("text", "too_long")
    plain(text).setPlainText("   ")  # whitespace-only text is valid
    assert dialog.save.isEnabled()
    for bad, reason in (
        ("1.50", "not_canonical_number"),
        ("1e3", "not_canonical_number"),
        ("+1", "not_canonical_number"),
        ("-0", "negative_zero"),
        ("9" * 29, "too_many_digits"),
        ("", "not_canonical_number"),
        ("1,50", "not_canonical_number"),  # a decimal comma is converted, never rounded: 1.50 is still refused
    ):
        line(number).setText(bad)
        assert not dialog.save.isEnabled(), bad
        assert number.message.text() == messages.attribute_value_text("number", reason), bad
    line(number).setText("12")
    assert dialog.save.isEnabled()
    number.none.setChecked(True)  # "Sin valor" makes any text irrelevant
    line(number).setText("basura")
    assert dialog.save.isEnabled() and dialog.result_values()[AttributeId(IDS["b"])] is None


def test_a_number_with_a_decimal_comma_is_converted_and_needs_a_second_confirmation(qapp: QApplication) -> None:
    dialog = DocumentAttributesDialog(None, "Documento", rows_for(IDS, ("a", AttributeType.NUMBER, None)))
    number = dialog._rows[0]
    number.none.setChecked(False)
    line(number).setText("3,5")
    assert dialog.save.isEnabled() and "3.5" in number.message.text()  # the canonical result is shown
    dialog._accept()  # first Guardar: the field is rewritten and the person is asked to review it
    assert (
        dialog.result() != 1
        and line(number).text() == "3.5"
        and dialog.banner.text() == messages.ATTRIBUTE_CONVERTED_BANNER
    )
    dialog._accept()  # second Guardar: accepted without further change
    assert dialog.result() == 1 and dialog.result_values() == {AttributeId(IDS["a"]): "3.5"}
    assert suggest_number("3,5") == "3.5" and suggest_number("-0,25") == "-0.25"
    assert suggest_number("1.500") == "1.500" and suggest_number("1,5,5") == "1,5,5" and suggest_number("1,") == "1,"


def test_the_date_editor_shows_the_canonical_text_and_covers_the_whole_range(qapp: QApplication) -> None:
    dialog = DocumentAttributesDialog(None, "Documento", rows_for(IDS, ("a", AttributeType.DATE, "2026-11-07")))
    editor = day(dialog._rows[0])
    assert editor.date() == QDate(2026, 11, 7) and "2026-11-07" in dialog._rows[0].message.text()
    editor.setDate(QDate(9999, 12, 31))
    assert dialog.result_values() == {AttributeId(IDS["a"]): "9999-12-31"}
    editor.setDate(QDate(1, 1, 1))
    assert dialog.result_values() == {AttributeId(IDS["a"]): "0001-01-01"} and dialog.save.isEnabled()
    editor.setDate(QDate(2024, 2, 29))
    assert dialog.result_values() == {AttributeId(IDS["a"]): "2024-02-29"}


def test_the_text_editor_never_rewrites_a_stored_text_it_cannot_keep_and_refuses_such_characters(
    qapp: QApplication,
) -> None:
    """A QPlainTextEdit hands back a no-break space as a space, a CRLF or a Unicode line separator as a line feed;
    a value containing them must neither be rewritten by an innocent save nor edited into a different text."""
    tricky = "a\r\nb\u00a0c\u2028d"
    dialog = DocumentAttributesDialog(None, "Documento", rows_for(IDS, ("a", AttributeType.TEXT, tricky)))
    row = dialog._rows[0]
    assert plain(row).isReadOnly() and row.message.text() == messages.ATTRIBUTE_TEXT_READ_ONLY
    assert dialog.save.isEnabled() and dialog.result_values() == {AttributeId(IDS["a"]): tricky}  # exactly as stored
    row.none.setChecked(True)  # it can still be removed with "Sin valor"
    assert dialog.result_values() == {AttributeId(IDS["a"]): None}
    faithful = DocumentAttributesDialog(None, "Documento", rows_for(IDS, ("a", AttributeType.TEXT, "  caf\u00e9  ")))
    editor = plain(faithful._rows[0])
    assert not editor.isReadOnly() and faithful.result_values() == {AttributeId(IDS["a"]): "  caf\u00e9  "}
    editor.setPlainText("  nuevo \U0001f469\u200d\U0001f4bb caf\u00e9\n  segunda l\u00ednea  ")
    assert faithful.result_values() == {
        AttributeId(IDS["a"]): "  nuevo \U0001f469\u200d\U0001f4bb caf\u00e9\n  segunda l\u00ednea  "
    }
    mime = QMimeData()
    mime.setText("pegado\u00a0con espacio de no separaci\u00f3n")
    editor.insertFromMimeData(mime)  # refused, not converted
    assert faithful._rows[0].message.text() == messages.ATTRIBUTE_TEXT_CHARACTER_REFUSED
    assert "pegado" not in editor.toPlainText()
    for char in ("\u00a0", "\u2028"):
        key = QKeyEvent(QEvent.Type.KeyPress, 0, Qt.KeyboardModifier.NoModifier, char)
        editor.keyPressEvent(key)
    assert "\u00a0" not in editor.toPlainText() and "\u2028" not in editor.toPlainText()
    ok = QMimeData()
    ok.setText(" pegado")
    editor.insertFromMimeData(ok)  # an ordinary paste works
    assert editor.toPlainText().startswith(" pegado")  # inserted at the cursor
