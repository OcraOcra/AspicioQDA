"""Document groups in the main window (Stage A7.3; offscreen, synthetic projects only).

The real session worker thread runs every command; the dialogs are scripted. Strict latest-request-wins is checked after
every delivered reply, as in the retrieval panel (Stage 6b.2).
"""

import sqlite3
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from aspicioqda.domain.errors import ErrorCode, StorageError
from aspicioqda.storage.locking import acquire_project_lock
from aspicioqda.ui import messages
from aspicioqda.ui import worker as worker_module
from aspicioqda.ui.group_dialogs import GroupFormDialog, GroupMembersDialog
from aspicioqda.ui.main_window import ID_ROLE, MainWindow
from aspicioqda.ui.worker import Reply

type Wait = Callable[[Callable[[], bool]], None]


def settle(window: MainWindow, wait: Wait) -> None:
    wait(lambda: window.idle)


def lock_is_free(path: Path) -> bool:
    with acquire_project_lock(path, retry_seconds=0):
        return True


def oracle(path: Path, sql: str, parameters: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        return list(conn.execute(sql, parameters).fetchall())
    finally:
        conn.close()


class Env:
    """A window with an open synthetic project holding ``count`` imported documents (named doc0, doc1, ...)."""

    def __init__(self, window: MainWindow, prompts: Any, wait: Wait, path: Path) -> None:
        self.window, self.prompts, self.wait, self.path = window, prompts, wait, path

    def settle(self) -> None:
        settle(self.window, self.wait)

    def make_group(self, name: str, description: str = "") -> None:
        self.prompts.group_forms = [(name, description)]
        self.window.action_new_group.trigger()
        self.settle()

    def select_group(self, name: str) -> None:
        for row in range(self.window.groups.count()):
            if self.window.groups.item(row).text().startswith(f"{name} ("):
                self.window.groups.setCurrentRow(row)
                return
        raise AssertionError(f"group {name} not listed")

    def set_members(self, indices: set[int], *, confirm: bool = True) -> None:
        self.prompts.member_choices = [frozenset(indices)]
        self.prompts.group_confirmations = [confirm]
        self.window.action_group_members.trigger()
        self.settle()

    def group_texts(self) -> list[str]:
        return [self.window.groups.item(r).text() for r in range(self.window.groups.count())]

    def member_texts(self) -> list[str]:
        return [self.window.group_members.item(r).text() for r in range(self.window.group_members.count())]


@pytest.fixture
def env(window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path) -> Env:
    path = tmp_path / "estudio.aspicio"
    prompts.new = (path, "Proyecto sintetico", "Autoria sintetica")
    window.action_new.trigger()
    settle(window, wait)
    folder = tmp_path / "fuentes"
    folder.mkdir()
    for i in range(3):
        source = folder / f"doc{i}.txt"
        source.write_bytes(f"Documento {i}\nTexto de prueba numero {i}.\n".encode())
        prompts.imports = [source]
        window.action_import.trigger()
        settle(window, wait)
    assert window.documents.count() == 3
    return Env(window, prompts, wait, path)


def names(env: Env) -> list[str]:
    return [env.window.documents.item(r).text() for r in range(env.window.documents.count())]


# --- the panel ----------------------------------------------------------------------------------------------------


def test_the_empty_state_says_what_to_do(env: Env) -> None:
    w = env.window
    assert w.group_hint.text() == messages.NO_GROUPS and w.groups.count() == 0 and w.group_members.count() == 0
    assert w.action_new_group.isEnabled()
    for action in (w.action_edit_group, w.action_group_members, w.action_delete_group, w.action_open_group_document):
        assert not action.isEnabled()


def test_creating_a_group_lists_selects_and_labels_it(env: Env) -> None:
    env.make_group("Municipio A", "primer caso")
    w = env.window
    assert env.prompts.group_forms_shown[-1] == (messages.GROUP_FORM_NEW, "", "")
    assert env.group_texts() == ["Municipio A (0)"] and w.groups.currentRow() == 0
    assert w.group_hint.text() == messages.NO_MEMBERS and w.banner.text() == messages.GROUP_CREATED
    assert w.groups.item(0).toolTip() == "primer caso" and w.action_edit_group.isEnabled()


@pytest.mark.parametrize(("name", "reason"), [(" ", "whitespace_only"), ("", "empty"), ("x" * 129, "too_long")])
def test_an_invalid_name_is_refused_with_a_spanish_message_and_nothing_is_created(
    env: Env, name: str, reason: str
) -> None:
    env.make_group(name)
    assert env.window.banner_kind == "refusal" and messages.group_name_text(reason) in env.window.banner.text()
    assert env.window.groups.count() == 0 and oracle(env.path, "SELECT count(*) FROM document_group") == [(0,)]


def test_a_duplicate_name_is_refused_but_nfc_and_nfd_are_different_names(env: Env) -> None:
    env.make_group("Grupo caf\u00e9")
    env.make_group("Grupo caf\u00e9")
    assert "Ya existe un grupo con ese nombre." in env.window.banner.text()
    env.make_group("Grupo cafe\u0301")  # a different name
    assert env.window.groups.count() == 2


def test_members_are_chosen_with_counts_in_document_order(env: Env) -> None:
    env.make_group("Caso")
    env.set_members({0, 2})
    w = env.window
    group_name, labels, checked = env.prompts.members_offered[-1]
    assert group_name == "Caso" and labels == tuple(names(env)) and checked == frozenset()
    assert env.group_texts() == ["Caso (2)"] and env.member_texts() == [names(env)[0], names(env)[2]]
    assert w.banner.text() == messages.group_members_changed_text(2, 0)
    assert env.prompts.group_confirmations_shown == []  # additions only: nothing to confirm
    env.set_members({0, 1, 2})  # reopening shows the stored state as checked
    assert env.prompts.members_offered[-1][2] == frozenset({0, 2}) and env.group_texts() == ["Caso (3)"]


def test_removing_members_needs_confirmation_and_a_refusal_changes_nothing(env: Env) -> None:
    env.make_group("Caso")
    env.set_members({0, 1, 2})
    submitted = len(env.window.request_log)
    env.set_members({0}, confirm=False)  # the user declines the confirmation
    _title, text, accept = env.prompts.group_confirmations_shown[-1]
    assert accept == messages.GROUP_REMOVE_ACCEPT and "2" in text and "Caso" in text
    assert len(env.window.request_log) == submitted and env.group_texts() == ["Caso (3)"]
    assert oracle(env.path, "SELECT count(*) FROM document_group_member") == [(3,)]
    env.set_members({0}, confirm=True)
    assert env.group_texts() == ["Caso (1)"] and oracle(env.path, "SELECT count(*) FROM document_group_member") == [
        (1,)
    ]


def test_an_unchanged_selection_sends_no_request(env: Env) -> None:
    env.make_group("Caso")
    env.set_members({1})
    submitted = len(env.window.request_log)
    env.set_members({1})
    assert env.window.banner.text() == messages.GROUP_UNCHANGED and len(env.window.request_log) == submitted


def test_editing_a_group_renames_it_and_an_unchanged_form_does_nothing(env: Env) -> None:
    env.make_group("Viejo", "d1")
    env.set_members({0, 1})
    env.prompts.group_forms = [("Nuevo", "d2")]
    env.window.action_edit_group.trigger()
    env.settle()
    assert env.prompts.group_forms_shown[-1] == (messages.GROUP_FORM_EDIT, "Viejo", "d1")
    assert env.group_texts() == ["Nuevo (2)"] and env.window.banner.text() == messages.GROUP_EDITED
    submitted = len(env.window.request_log)
    env.prompts.group_forms = [("Nuevo", "d2")]
    env.window.action_edit_group.trigger()
    assert env.window.banner.text() == messages.GROUP_UNCHANGED and len(env.window.request_log) == submitted


def test_deleting_a_group_asks_first_reports_the_count_and_keeps_the_documents(env: Env) -> None:
    env.make_group("Caso")
    env.set_members({0, 1})
    env.prompts.group_confirmations = [False]
    env.window.action_delete_group.trigger()
    _title, text, accept = env.prompts.group_confirmations_shown[-1]
    assert accept == messages.GROUP_DELETE_ACCEPT and "Caso" in text and "2 pertenencias" in text
    assert env.group_texts() == ["Caso (2)"]  # declined: nothing happened
    env.prompts.group_confirmations = [True]
    env.window.action_delete_group.trigger()
    env.settle()
    assert env.window.groups.count() == 0 and env.window.group_hint.text() == messages.NO_GROUPS
    assert "2" in env.window.banner.text() and env.window.documents.count() == 3
    assert oracle(env.path, "SELECT count(*) FROM document") == [(3,)]
    assert oracle(env.path, "SELECT count(*) FROM document_group_member") == [(0,)]


def test_actions_without_a_selected_group_are_refused(env: Env) -> None:
    env.window.edit_group()
    assert env.window.banner.text() == messages.SELECT_GROUP_FIRST
    env.window.open_group_document()
    assert env.window.banner.text() == messages.SELECT_MEMBER_FIRST


def test_a_member_opens_its_document_in_the_viewer(env: Env, wait: Wait) -> None:
    env.make_group("Caso")
    env.set_members({1, 2})
    w = env.window
    w.group_members.setCurrentRow(1)
    assert w.action_open_group_document.isEnabled()
    w.action_open_group_document.trigger()
    env.settle()
    wait(lambda: "numero 2" in w.text_view.toPlainText())
    assert w.documents.currentItem().data(ID_ROLE) == w.group_members.item(1).data(ID_ROLE)
    w.group_members.setCurrentRow(0)
    w.group_members.itemActivated.emit(w.group_members.item(0))  # double-click or Enter
    env.settle()
    wait(lambda: "numero 1" in w.text_view.toPlainText())


# --- selection, A -> B -> A, and strict latest-request-wins -------------------------------------------------------


def test_selecting_groups_a_b_a_shows_each_groups_members_without_any_request(env: Env) -> None:
    env.make_group("A")
    env.set_members({0})
    env.make_group("B")
    env.set_members({1, 2})
    submitted = len(env.window.request_log)
    seen = []
    for name in ("A", "B", "A", "B", "A"):
        env.select_group(name)
        seen.append((name, env.member_texts()))
    assert seen[0][1] == seen[2][1] == seen[4][1] == [names(env)[0]]
    assert seen[1][1] == seen[3][1] == [names(env)[1], names(env)[2]]
    assert len(env.window.request_log) == submitted  # a selection never reads


def trace_panel(env: Env) -> list[tuple[str, list[str], list[str]]]:
    """The panel after every delivered reply: (request type, group labels, member labels)."""
    trace: list[tuple[str, list[str], list[str]]] = []
    real = env.window._on_reply

    def recording(reply: object) -> None:
        assert isinstance(reply, Reply)
        real(reply)
        trace.append((type(reply.request).__name__, env.group_texts(), env.member_texts()))

    env.window.worker.replied.disconnect(env.window._on_reply)
    env.window._on_reply = recording  # type: ignore[method-assign]
    env.window.worker.replied.connect(recording)
    return trace


def test_an_older_load_arriving_after_a_membership_change_never_replaces_newer_results(env: Env) -> None:
    env.make_group("A")
    env.set_members({0})
    w = env.window
    trace = trace_panel(env)
    before = (env.group_texts(), env.member_texts())
    w._reload_groups()  # request 1: read before the change
    env.prompts.member_choices = [frozenset({0, 1, 2})]
    w.action_group_members.trigger()  # the membership change (a request of its own, then its refresh)
    w._reload_groups()  # a newer read with the same key
    env.settle()
    final = (env.group_texts(), env.member_texts())
    assert final[0] == ["A (3)"]
    kinds = [kind for kind, _g, _m in trace]
    assert kinds.count("LoadGroups") >= 2
    first = trace[0]
    assert first[0] == "LoadGroups" and (first[1], first[2]) == before  # the obsolete reply left the panel as it was
    for _kind, groups_now, members_now in trace:  # at no moment is the pre-change result shown again
        assert (groups_now, members_now) in [before, final]


def test_an_obsolete_error_never_clears_newer_results(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    env.make_group("A")
    env.set_members({0, 1})
    w = env.window
    real = vars(worker_module)["document_groups"]
    calls: list[int] = []

    def first_fails(session: Any) -> Any:
        calls.append(1)
        if len(calls) == 1:
            raise StorageError(ErrorCode.IO_FAILURE, detail={"reason": "injected"})
        return real(session)

    monkeypatch.setattr(worker_module, "document_groups", first_fails)
    trace = trace_panel(env)
    banner = (w.banner_kind, w.banner.text())
    w._reload_groups()  # fails ...
    w._reload_groups()  # ... but is already obsolete when its error arrives; the second succeeds
    env.settle()
    assert len(calls) == 2 and env.group_texts() == ["A (2)"]
    for _kind, groups_now, _members in trace:
        assert groups_now == ["A (2)"]  # the panel was never cleared by the obsolete error
    assert (w.banner_kind, w.banner.text()) == banner  # and the obsolete error did not replace the banner


def test_a_failed_current_load_clears_the_panel_instead_of_showing_outdated_groups(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    env.make_group("A")
    monkeypatch.setattr(
        worker_module,
        "document_groups",
        lambda session: (_ for _ in ()).throw(StorageError(ErrorCode.IO_FAILURE, detail={"reason": "injected"})),
    )
    env.window._reload_groups()
    env.settle()
    assert env.window.groups.count() == 0 and env.window.banner_kind == "refusal"


def test_closing_the_project_with_a_read_pending_leaves_no_groups_behind(env: Env) -> None:
    env.make_group("A")
    w = env.window
    w._reload_groups()  # a read is still on its way ...
    w.action_close.trigger()  # ... when the project is closed
    env.settle()
    assert w.groups.count() == 0 and w.group_members.count() == 0 and w._groups == ()
    assert w.status_label.text() == "Sin proyecto abierto" and lock_is_free(env.path)
    assert not w.action_new_group.isEnabled()


def test_a_reopened_project_shows_the_same_groups(env: Env, wait: Wait) -> None:
    env.make_group("Caso", "descripcion")
    env.set_members({0, 2})
    shown = (env.group_texts(), env.member_texts())
    env.window.action_close.trigger()
    env.settle()
    assert env.window.groups.count() == 0
    env.prompts.open = env.path
    env.window.action_open.trigger()
    env.settle()
    env.select_group("Caso")
    assert (env.group_texts(), env.member_texts()) == shown


def test_closing_the_window_during_a_membership_change_lets_it_finish(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    env.make_group("Caso")
    w = env.window
    entered, release = threading.Event(), threading.Event()
    real = vars(worker_module)["set_group_members"]

    def blocked(*args: Any, **kwargs: Any) -> Any:
        entered.set()
        assert release.wait(30)
        return real(*args, **kwargs)

    monkeypatch.setattr(worker_module, "set_group_members", blocked)
    env.prompts.member_choices = [frozenset({0, 1})]
    w.action_group_members.trigger()
    env.wait(entered.is_set)
    assert w.change_pending and not w.action_new_group.isEnabled() and not w.action_delete_group.isEnabled()
    w._may_start_change()  # a second change is refused while one runs
    threading.Timer(0.3, release.set).start()
    w.close()
    assert w.worker.isFinished() and lock_is_free(env.path)
    assert oracle(env.path, "SELECT count(*) FROM document_group_member") == [
        (2,)
    ]  # a running command is never cut short
    assert ("SetGroupMembers", "discarded") in [(n, s) for _i, n, s in w.request_log]


def test_a_stale_view_is_refused_in_spanish_and_the_list_is_refreshed(env: Env) -> None:
    """The member dialog was built from one view; the group changed before the command ran."""
    env.make_group("Caso")
    env.set_members({0})
    w = env.window
    stale = w._selected_group()
    assert stale is not None
    env.set_members({0, 1})  # the stored members move on
    w._groups = (stale,)  # the window is (artificially) still showing the old view
    env.select_group("Caso")
    env.prompts.member_choices = [frozenset({0, 2})]
    env.prompts.group_confirmations = [True]
    w.action_group_members.trigger()
    env.settle()
    assert w.banner_kind == "refusal" and "cambiaron mientras tanto" in w.banner.text()
    assert env.group_texts() == ["Caso (2)"]  # refreshed from what is stored
    assert oracle(env.path, "SELECT count(*) FROM document_group_member") == [(2,)]


# --- the dialogs --------------------------------------------------------------------------------------------------


def test_the_group_form_disables_saving_while_the_name_is_not_acceptable(qapp: QApplication) -> None:
    dialog = GroupFormDialog(None, "Nuevo grupo", "", "")
    assert not dialog.save.isEnabled() and dialog.hint.text() == messages.group_name_text("empty")
    for bad, reason in ((" ", "whitespace_only"), ("\t\n", "whitespace_only"), ("x" * 129, "too_long")):
        dialog.name_edit.setText(bad)
        assert not dialog.save.isEnabled() and dialog.hint.text() == messages.group_name_text(reason)
    padded = "  caf\u00e9 \U0001f600  "  # edge white space and an astral character are kept exactly
    dialog.name_edit.setText(padded)
    dialog.description_edit.setPlainText("  desc  ")
    assert dialog.save.isEnabled() and dialog.hint.text() == "" and dialog.values() == (padded, "  desc  ")
    dialog.name_edit.setText("x" * 128)  # exactly the limit
    assert dialog.save.isEnabled()
    edit = GroupFormDialog(None, "Editar grupo", "Existente", "d")
    assert edit.save.isEnabled() and edit.values() == ("Existente", "d")


def test_the_member_dialog_checks_and_counts(qapp: QApplication) -> None:
    dialog = GroupMembersDialog(None, "Caso", ("uno", "dos", "tres"), frozenset({1}))
    assert dialog.checked() == frozenset({1}) and dialog.summary.text() == messages.group_members_summary(1, 3)
    dialog.items.item(0).setCheckState(Qt.CheckState.Checked)
    assert dialog.checked() == frozenset({0, 1}) and dialog.summary.text() == messages.group_members_summary(2, 3)


def test_spanish_plural_agreement_in_group_messages() -> None:
    """Counts of one read in the singular ("1 documento", never "1 documentos"); other counts in the plural."""
    one, many, none = (messages.group_delete_confirmation("G", n) for n in (1, 2, 0))
    assert "1 pertenencia de documentos" in one and "1 pertenencias" not in one
    assert "2 pertenencias" in many and "0 pertenencias" in none
    removal_one, removal_many = (messages.group_removal_confirmation("G", n) for n in (1, 2))
    assert removal_one.startswith("Se quitar") and "1 documento del grupo" in removal_one
    assert not removal_one.startswith("Se quitar" + chr(0xE1) + "n") and "1 documentos" not in removal_one
    assert removal_many.startswith("Se quitar" + chr(0xE1) + "n 2 documentos del grupo")
    assert "(1 pertenencia)" in messages.group_deleted_text(1) and "(3 pertenencias)" in messages.group_deleted_text(3)
    changed = messages.group_members_changed_text(1, 1)
    assert "1 a" + chr(0xF1) + "adido," in changed and "1 quitado)" in changed
    assert "2 quitados)" in messages.group_members_changed_text(0, 2)
