"""Stage A9.2c2: the retrieval filter follows changes to documents, groups and attributes (offscreen, synthetic data).

The real session worker thread runs every query and every change; the dialog is scripted
(``FakePrompts.retrieval_filter_choices``). The project and the helpers are those of the A9.2c1 tests (unchanged). What
is checked here: a *successful* metadata change invalidates the panel at once and asks again for the options; the
options reply, if it is current for the newest options request and the project generation, reconciles the criteria
(``RetrievalFilter.restricted_to``) and the retrieval is asked for **once**; every removal is announced; a failed
options request prunes nothing; every reply, success or error, is checked after it is delivered (``Trace``/``Held``);
the navigator filter is never touched; nothing is written by the synchronization.
"""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtWidgets import QApplication
from tests.ui.test_ui_a7_geometry import pump
from tests.ui.test_ui_a76_geometry import SIZES, hint_set
from tests.ui.test_ui_a92c1_retrieval_filter import (
    DOT,
    EMPTY_OFF,
    NORTE_OFF,
    ORDERS,
    UNFILTERED_OFF,
    UNKNOWN_ERROR,
    Env,
    Info,
    Trace,
    Wait,
    build,
    ids_of,
    shown_state,
    state_of,
)
from tests.ui.test_ui_attributes import Held

from aspicioqda.app import retrieval as retrieval_module
from aspicioqda.domain.attribute_values import AttributeType
from aspicioqda.domain.document_filter import AttributeCondition, DocumentFilter
from aspicioqda.domain.ids import AttributeId, DocumentGroupId, DocumentId, new_id
from aspicioqda.domain.retrieval_filter import EMPTY_RETRIEVAL_FILTER, RetrievalFilter
from aspicioqda.ui import messages
from aspicioqda.ui.main_window import CHANGES, ID_ROLE, MainWindow
from aspicioqda.ui.worker import ErrorInfo, Reply

O = chr(0xF3)  # noqa: E741 - the letter o with an acute accent
EDUCACION = "Educaci" + O + "n"


@pytest.fixture
def info(tmp_path: Path) -> Info:
    return build(tmp_path)


@pytest.fixture
def env(window: MainWindow, prompts: Any, wait: Wait, info: Info) -> Env:
    e = Env(window, prompts, wait, info)
    e.open()
    return e


# --- helpers: the real actions of the window ------------------------------------------------------------------------


def select_group(w: MainWindow, group_id: str) -> None:
    for row in range(w.groups.count()):
        if w.groups.item(row).data(ID_ROLE) == group_id:
            w.groups.setCurrentRow(row)
            return
    raise AssertionError("group not listed")


def delete_group(env: Env, group_id: str) -> None:
    select_group(env.window, group_id)
    env.prompts.group_confirmations = [True]
    env.window.action_delete_group.trigger()
    env.settle()


def rename_group(env: Env, group_id: str, name: str) -> None:
    select_group(env.window, group_id)
    env.prompts.group_forms = [(name, "")]
    env.window.action_edit_group.trigger()
    env.settle()


def set_members(env: Env, group_id: str, *names: str) -> None:
    order = ("Uno", "Dos", "Tres")  # the listing order of the documents
    select_group(env.window, group_id)
    env.prompts.member_choices = [frozenset(order.index(n) for n in names)]
    env.prompts.group_confirmations = [True]
    env.window.action_group_members.trigger()
    env.settle()


def select_attribute(w: MainWindow, attribute_id: str) -> None:
    for row in range(w.attributes.rowCount()):
        item = w.attributes.item(row, 0)
        if item is not None and item.data(ID_ROLE) == attribute_id:
            w.attributes.setCurrentCell(row, 0)
            return
    raise AssertionError("attribute not listed")


def delete_attribute(env: Env) -> None:
    select_attribute(env.window, env.info.sector)
    env.prompts.attribute_confirmations = [True]
    env.window.action_delete_attribute.trigger()
    env.settle()


def rename_attribute(env: Env, name: str) -> None:
    select_attribute(env.window, env.info.sector)
    env.prompts.attribute_forms = [(name, "", AttributeType.TEXT)]
    env.window.action_edit_attribute.trigger()
    env.settle()


def set_sector(env: Env, document: str, value: str | None) -> None:
    w = env.window
    for row in range(w.documents.count()):
        if w.documents.item(row).data(ID_ROLE) == env.info.docs[document]:
            w.documents.setCurrentRow(row)
    env.settle()
    env.wait(lambda: w._doc_attrs is not None and w._doc_attrs.document_id == env.info.docs[document])
    env.prompts.value_edits = [{env.info.sector: value}]
    w.action_edit_document_attributes.trigger()
    env.settle()


def salud(env: Env, *groups: str) -> RetrievalFilter:
    """The given groups AND Sector = Salud."""
    condition = AttributeCondition(env.info.sector, frozenset({"Salud"}), False)
    return RetrievalFilter.of(documents=DocumentFilter.of({env.info.groups[g] for g in groups}, [condition]))


def sector_with(env: Env, *groups: str) -> RetrievalFilter:
    condition = AttributeCondition(env.info.sector, frozenset({EDUCACION}), False)
    return RetrievalFilter.of(documents=DocumentFilter.of({env.info.groups[g] for g in groups}, [condition]))


def counts_of(total: int, unfiltered: int, scope: int) -> str:
    return (
        f"Citas con filtro: {total} de {unfiltered} sin filtro {DOT} Codificaciones: {total} {DOT} "
        f"Documentos en el filtro: {scope} de 3"
    )


def released(env: Env, w: MainWindow, held: Held) -> None:
    """After ``with Held``: deliver whatever was still held (a reply delivered already is ignored), then settle."""
    for reply in list(held.replies):
        w._on_reply(reply)
    env.settle()


def final_states(w: MainWindow, name: str) -> list[str]:
    last: dict[int, str] = {}
    for request_id, kind, state in w.request_log:
        if kind == name:
            last[request_id] = state
    return [last[i] for i in sorted(last)]


def by_id(held: Held, name: str) -> list[Reply]:
    return sorted(held.of(name), key=lambda r: r.request_id)


def failed(reply: Reply) -> Reply:
    return Reply(reply.request_id, reply.request, None, UNKNOWN_ERROR)


# --- the metadata events: references that are gone ------------------------------------------------------------------


def test_deleting_a_referenced_group_removes_only_that_condition_says_so_and_asks_once(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    env.apply(salud(env, "Sur"))  # Sur AND Sector = Salud: only Dos
    assert set(ids_of(w)) == env.shown("c")
    options, filtered = env.requested("LoadRetrievalFilterOptions"), env.requested("LoadFilteredCodeRetrieval")
    delete_group(env, env.info.groups["Sur"])
    assert w._retrieval_filter == salud(env)  # the group went, the attribute condition stays: nothing broadened
    assert set(ids_of(w)) == env.shown("a", "c") and env.counts() == counts_of(2, 3, 2)
    assert w.banner_kind == "info" and "\u00abSur\u00bb" in w.banner.text()
    assert "Se quit\u00f3 del filtro de citas el grupo" in w.banner.text()
    assert env.summary() == "Filtro activo: \u00abSector\u00bb = \u00abSalud\u00bb" and state_of(w) == "ready"
    assert env.requested("LoadRetrievalFilterOptions") - options == 1  # one refresh of the options ...
    assert env.requested("LoadFilteredCodeRetrieval") - filtered == 1  # ... and one retrieval for the accepted state
    for _ in range(5):
        QApplication.processEvents()
    env.settle()
    assert env.requested("LoadRetrievalFilterOptions") - options == 1  # no loop
    assert env.requested("LoadFilteredCodeRetrieval") - filtered == 1


def test_deleting_a_referenced_attribute_removes_it_with_its_conditions_and_says_so(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    env.apply(sector_with(env, "Sur"))  # Sur AND Sector = Educacion: only Tres
    assert set(ids_of(w)) == env.shown("e")
    delete_attribute(env)
    assert w._retrieval_filter == RetrievalFilter.of(documents=DocumentFilter(frozenset({env.info.groups["Sur"]})))
    assert set(ids_of(w)) == env.shown("c", "e") and "\u00abSector\u00bb" in w.banner.text()
    assert "el atributo" in w.banner.text() and state_of(w) == "ready"
    assert env.summary() == "Filtro activo: grupo \u00abSur\u00bb"


@pytest.mark.parametrize("kind", ["group", "attribute"])
def test_when_every_criterion_is_removed_the_filter_ends_explicitly_and_the_unfiltered_retrieval_shows(
    env: Env, kind: str
) -> None:
    w = env.window
    env.code("Raiz")
    env.apply(env.sur() if kind == "group" else env.educacion())
    assert not w._retrieval_filter.is_empty
    unfiltered, filtered = env.requested("LoadCodeRetrieval"), env.requested("LoadFilteredCodeRetrieval")
    if kind == "group":
        delete_group(env, env.info.groups["Sur"])
    else:
        delete_attribute(env)
    assert w._retrieval_filter == EMPTY_RETRIEVAL_FILTER and state_of(w) == "ready"
    assert "qued\u00f3 vac\u00edo" in w.banner.text() and "sin filtrar" in w.banner.text()
    assert set(ids_of(w)) == env.shown("a", "c", "e") and env.counts() == UNFILTERED_OFF
    assert env.summary() == "" and not w.action_clear_retrieval_filter.isEnabled()
    assert env.requested("LoadCodeRetrieval") - unfiltered == 1  # the unfiltered retrieval, once
    assert env.requested("LoadFilteredCodeRetrieval") == filtered  # and no filtered one under an empty filter


def test_several_unknown_references_are_all_removed_by_name_or_kind_and_the_filter_recovers(env: Env) -> None:
    """A filter that failed closed (documents, groups and attributes that do not exist) is repaired explicitly by the
    next reconciliation; known references are kept."""
    w = env.window
    env.code("Raiz")
    ghost = RetrievalFilter.of(
        [DocumentId(new_id()), env.info.docs["Uno"]],
        DocumentFilter.of(
            {DocumentGroupId(new_id()), env.info.groups["Norte"]},
            [AttributeCondition(AttributeId(new_id()), frozenset({"x"}), False)],
        ),
    )
    env.apply(ghost)
    assert state_of(w) == "failed" and w._retrieval_filter == ghost and ids_of(w) == []  # not pruned by the failure
    w._retrieval_inputs_changed()
    env.settle()
    kept = RetrievalFilter.of([env.info.docs["Uno"]], DocumentFilter(frozenset({env.info.groups["Norte"]})))
    assert w._retrieval_filter == kept and state_of(w) == "ready" and set(ids_of(w)) == env.shown("a")
    text = w.banner.text()
    assert text.startswith("Se quitaron del filtro de citas")
    assert "un documento" in text and "un grupo" in text and "un atributo" in text  # no name is known for a ghost


# --- renames and values that stay selected --------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["group", "attribute"])
def test_renaming_keeps_the_stable_selection_and_removes_nothing(env: Env, kind: str) -> None:
    w = env.window
    env.code("Raiz")
    criteria = env.norte() if kind == "group" else env.educacion()
    env.apply(criteria)
    shown, text = set(ids_of(w)), env.counts()
    options, filtered = env.requested("LoadRetrievalFilterOptions"), env.requested("LoadFilteredCodeRetrieval")
    if kind == "group":
        rename_group(env, env.info.groups["Norte"], "Zona norte")
    else:
        rename_attribute(env, "Ramo")
    new_name, old_name = ("Zona norte", "Norte") if kind == "group" else ("Ramo", "Sector")
    assert new_name in env.summary()
    assert old_name not in w.retrieval_filter_summary.accessibleDescription()
    assert w._retrieval_filter == criteria  # the id is what the filter holds
    assert set(ids_of(w)) == shown and env.counts() == text and state_of(w) == "ready"
    assert "Se quit" not in w.banner.text()  # nothing was removed, so nothing is announced
    assert env.requested("LoadRetrievalFilterOptions") - options == 1
    assert env.requested("LoadFilteredCodeRetrieval") - filtered == 1


def test_membership_changes_change_the_results_under_a_group_filter(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    env.apply(env.norte())
    assert set(ids_of(w)) == env.shown("a", "c")
    set_members(env, env.info.groups["Norte"], "Uno")  # Dos leaves Norte
    assert set(ids_of(w)) == env.shown("a") and env.counts() == counts_of(1, 3, 1)
    assert w._retrieval_filter == env.norte()
    set_members(env, env.info.groups["Norte"], "Uno", "Tres")  # Tres joins, Dos stays out
    assert set(ids_of(w)) == env.shown("a", "e") and env.counts() == counts_of(2, 3, 2)
    set_members(env, env.info.groups["Norte"], "Uno", "Dos")  # back to where it began
    assert set(ids_of(w)) == env.shown("a", "c") and env.counts() == NORTE_OFF
    assert w._retrieval_filter == env.norte() and state_of(w) == "ready"


def test_attribute_value_changes_change_the_results_under_an_attribute_filter(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    env.apply(env.educacion())
    assert set(ids_of(w)) == env.shown("e")
    set_sector(env, "Uno", EDUCACION)
    assert set(ids_of(w)) == env.shown("a", "e") and env.counts() == counts_of(2, 3, 2)
    set_sector(env, "Uno", "Salud")
    assert set(ids_of(w)) == env.shown("e") and env.counts() == counts_of(1, 3, 1)
    assert w._retrieval_filter == env.educacion() and state_of(w) == "ready"


def test_a_selected_value_nobody_holds_any_more_stays_selected_and_gives_zero_results(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    env.apply(env.educacion())
    set_sector(env, "Tres", None)  # Educacion is no longer the value of any document
    assert w._retrieval_filter == env.educacion()  # not pruned, not broadened
    assert ids_of(w) == [] and env.counts() == EMPTY_OFF and state_of(w) == "ready"
    assert w.banner_kind != "error" and "Se quit" not in w.banner.text()  # a valid zero result is not an error
    assert env.summary() == "Filtro activo: \u00abSector\u00bb = \u00abEducaci\u00f3n\u00bb"
    set_sector(env, "Tres", EDUCACION)  # and it counts again as soon as somebody holds it
    assert set(ids_of(w)) == env.shown("e")


def test_missing_stays_distinct_from_a_value_when_a_value_is_cleared(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    missing = RetrievalFilter.of(
        documents=DocumentFilter.of([], [AttributeCondition(env.info.sector, frozenset(), True)])
    )
    env.apply(missing)  # nobody lacks a Sector value yet
    assert ids_of(w) == [] and env.counts() == EMPTY_OFF
    set_sector(env, "Tres", None)
    assert set(ids_of(w)) == env.shown("e") and w._retrieval_filter == missing
    set_sector(env, "Tres", EDUCACION)  # a value again: Tres is no longer "Sin valor"
    assert ids_of(w) == [] and w._retrieval_filter == missing and state_of(w) == "ready"


def test_a_new_document_refreshes_the_scope_counts_of_an_active_filter(env: Env, info: Info) -> None:
    w = env.window
    env.code("Raiz")
    env.apply(env.norte())
    source = info.path.parent / "Cuatro.txt"
    source.write_bytes(b"cuatro cinco\n")
    env.prompts.imports = [source]
    options = env.requested("LoadRetrievalFilterOptions")
    w.action_import.trigger()
    env.wait(lambda: w.idle and w.documents.count() == 4)
    env.settle()
    assert env.requested("LoadRetrievalFilterOptions") - options == 1
    assert set(ids_of(w)) == env.shown("a", "c") and state_of(w) == "ready"
    assert env.counts().endswith("Documentos en el filtro: 2 de 4")  # the project has four documents now


# --- no refresh unless a change succeeded ---------------------------------------------------------------------------


def test_changes_with_no_active_filter_cost_no_retrieval_filter_requests(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    rename_group(env, env.info.groups["Norte"], "Zona norte")
    delete_attribute(env)
    set_members(env, env.info.groups["Sur"], "Dos")
    assert env.requested("LoadRetrievalFilterOptions") == 0 and env.requested("LoadFilteredCodeRetrieval") == 0
    assert w._retrieval_filter.is_empty and env.counts() == UNFILTERED_OFF


def test_cancelled_unchanged_and_failed_changes_ask_for_nothing(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    env.apply(env.norte())
    before = shown_state(w)
    options, filtered = env.requested("LoadRetrievalFilterOptions"), env.requested("LoadFilteredCodeRetrieval")
    select_group(w, env.info.groups["Norte"])
    env.prompts.group_confirmations = [False]  # delete refused at the confirmation
    w.action_delete_group.trigger()
    env.prompts.group_forms = [None]  # edit cancelled
    w.action_edit_group.trigger()
    env.prompts.group_forms = [("Norte", "")]  # edit to the very same content: unchanged
    w.action_edit_group.trigger()
    env.prompts.member_choices = [frozenset({0, 1})]  # the same members again: unchanged
    w.action_group_members.trigger()
    select_attribute(w, env.info.sector)
    env.prompts.attribute_confirmations = [False]
    w.action_delete_attribute.trigger()
    env.prompts.attribute_forms = [None]
    w.action_edit_attribute.trigger()
    env.settle()
    refusal = ErrorInfo("refusal", "REFERENCE_NOT_FOUND", "x")  # failed changes, including the ones that re-read
    w._group_failed(refusal)
    w._attribute_failed(refusal)
    w._values_failed(refusal)
    env.settle()
    assert env.requested("LoadRetrievalFilterOptions") == options
    assert env.requested("LoadFilteredCodeRetrieval") == filtered
    assert w._retrieval_filter == env.norte() and set(ids_of(w)) == env.shown("a", "c")
    assert dict(vars(shown_state(w)), banner=None) == dict(vars(before), banner=None)  # only the banner may differ


# --- the sequence: invalidation at once, one request, held replies in any order -------------------------------------


def test_a_group_deleted_with_replies_held_invalidates_at_once_and_asks_once_for_the_accepted_state(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    env.apply(env.sur())
    assert set(ids_of(w)) == env.shown("c", "e")
    filtered, unfiltered = env.requested("LoadFilteredCodeRetrieval"), env.requested("LoadCodeRetrieval")
    trace = Trace(w)
    select_group(w, env.info.groups["Sur"])
    env.prompts.group_confirmations = [True]
    with Held(w) as held:
        w.action_delete_group.trigger()
        env.wait(lambda: len(held.of("DeleteGroup")) == 1)
        trace.deliver(held.of("DeleteGroup")[0])  # the change succeeded
        now = shown_state(w)  # stale results are not authoritative any more: at once, before any option arrives
        assert now.ids == () and now.counts == "" and now.state == "pending"
        assert now.summary == messages.RETRIEVAL_FILTER_UPDATING and now.criteria == env.sur()
        assert env.requested("LoadFilteredCodeRetrieval") == filtered  # nothing is asked while the options are awaited
        env.wait(lambda: len(held.of("LoadRetrievalFilterOptions")) == 1)
        w.include_subcodes.setChecked(True)  # the toggle changes while the options are awaited ...
        w.include_subcodes.setChecked(False)  # ... and back: nothing is asked meanwhile
        assert (
            env.requested("LoadFilteredCodeRetrieval") == filtered and env.requested("LoadCodeRetrieval") == unfiltered
        )
        trace.deliver(held.of("LoadRetrievalFilterOptions")[0])  # fresh options: Sur is not there any more
        assert w._retrieval_filter.is_empty and "\u00abSur\u00bb" in w.banner.text()
        env.wait(lambda: len(held.of("LoadCodeRetrieval")) == 1)
        assert env.requested("LoadCodeRetrieval") - unfiltered == 1  # exactly one retrieval for the accepted state
        trace.deliver(held.of("LoadCodeRetrieval")[0])
        assert set(ids_of(w)) == env.shown("a", "c", "e") and state_of(w) == "ready"
    released(env, w, held)
    assert trace.violations() == [] and set(ids_of(w)) == env.shown("a", "c", "e")
    assert env.requested("LoadFilteredCodeRetrieval") == filtered


def test_an_older_options_reply_never_reconciles_or_asks_and_the_newest_asks_exactly_once(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    env.apply(env.norte())
    trace = Trace(w)
    with Held(w) as held:
        w._retrieval_inputs_changed()
        w._retrieval_inputs_changed()
        env.wait(lambda: len(held.of("LoadRetrievalFilterOptions")) == 2)
        older, newer = by_id(held, "LoadRetrievalFilterOptions")
        before = shown_state(w)
        trace.deliver(older)
        assert shown_state(w) == before and trace.submitted() == []  # obsolete: nothing changed, nothing asked
        trace.deliver(newer)
        assert len(trace.submitted()) == 1
        env.wait(lambda: len(held.of("LoadFilteredCodeRetrieval")) == 1)
        trace.deliver(held.of("LoadFilteredCodeRetrieval")[0])
    released(env, w, held)
    assert final_states(w, "LoadRetrievalFilterOptions")[-2:] == ["discarded", "completed"]
    assert set(ids_of(w)) == env.shown("a", "c") and env.counts() == NORTE_OFF and state_of(w) == "ready"


def test_a_newer_options_reply_first_and_the_older_one_after_it_changes_nothing(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    env.apply(env.norte())
    trace = Trace(w)
    with Held(w) as held:
        w._retrieval_inputs_changed()
        w._retrieval_inputs_changed()
        env.wait(lambda: len(held.of("LoadRetrievalFilterOptions")) == 2)
        older, newer = by_id(held, "LoadRetrievalFilterOptions")
        trace.deliver(newer)
        env.wait(lambda: len(held.of("LoadFilteredCodeRetrieval")) == 1)
        trace.deliver(held.of("LoadFilteredCodeRetrieval")[0])
        settled = shown_state(w)
        trace.deliver(older)  # late
        assert shown_state(w) == settled and len(trace.submitted()) == 1
    released(env, w, held)
    assert final_states(w, "LoadRetrievalFilterOptions")[-2:] == ["discarded", "completed"]  # by request id


@pytest.mark.parametrize("order", ORDERS)
def test_metadata_a_b_a_applies_only_the_newest_options_reply_and_asks_once(env: Env, order: str) -> None:
    w = env.window
    env.code("Raiz")
    env.apply(env.norte())
    trace = Trace(w)
    with Held(w) as held:
        for _ in range(3):  # three successful changes in a row
            w._retrieval_inputs_changed()
        env.wait(lambda: len(held.of("LoadRetrievalFilterOptions")) == 3)
        replies = by_id(held, "LoadRetrievalFilterOptions")
        for reply in ORDERS[order](replies):
            before, asked = shown_state(w), len(trace.submitted())
            trace.deliver(reply)
            if reply is replies[-1]:
                assert len(trace.submitted()) == asked + 1  # the newest one asks, once
            else:
                assert shown_state(w) == before and len(trace.submitted()) == asked  # an older one changes nothing
        env.wait(lambda: len(held.of("LoadFilteredCodeRetrieval")) == 1)
        trace.deliver(held.of("LoadFilteredCodeRetrieval")[0])
    released(env, w, held)
    assert trace.violations() == [] and len(trace.submitted()) == 1
    assert sorted(final_states(w, "LoadRetrievalFilterOptions")[-3:]) == ["completed", "discarded", "discarded"]
    assert set(ids_of(w)) == env.shown("a", "c") and env.counts() == NORTE_OFF and state_of(w) == "ready"


@pytest.mark.parametrize("error", [False, True])
def test_a_delayed_retrieval_reply_after_a_newer_change_never_overwrites_the_newer_state(env: Env, error: bool) -> None:
    w = env.window
    env.code("Raiz")
    env.apply(env.norte())
    trace = Trace(w)
    with Held(w) as held:
        w._retrieval_inputs_changed()
        env.wait(lambda: len(held.of("LoadRetrievalFilterOptions")) == 1)
        trace.deliver(held.of("LoadRetrievalFilterOptions")[0])  # reconciled: the retrieval R1 is asked for
        env.wait(lambda: len(held.of("LoadFilteredCodeRetrieval")) == 1)
        (first,) = held.of("LoadFilteredCodeRetrieval")
        w._retrieval_inputs_changed()  # another change before R1 answers
        env.wait(lambda: len(held.of("LoadRetrievalFilterOptions")) == 2)
        pending = shown_state(w)
        assert pending.state == "pending" and pending.ids == () and pending.counts == ""
        trace.deliver(failed(first) if error else first)  # the delayed answer of R1, success or error
        assert shown_state(w) == pending  # no list, no counts, no failed state, no banner
        assert final_states(w, "LoadFilteredCodeRetrieval")[-1] == "discarded"
        trace.deliver(by_id(held, "LoadRetrievalFilterOptions")[1])
        env.wait(lambda: len(held.of("LoadFilteredCodeRetrieval")) == 2)
        trace.deliver(by_id(held, "LoadFilteredCodeRetrieval")[1])
    released(env, w, held)
    assert trace.violations() == []
    assert set(ids_of(w)) == env.shown("a", "c") and env.counts() == NORTE_OFF and state_of(w) == "ready"


def test_a_retrieval_asked_before_the_change_cannot_survive_it(env: Env) -> None:
    """A retrieval already on its way when the change succeeds is obsolete from that moment (the sequence advances)."""
    w = env.window
    env.code("Raiz")
    env.apply(env.norte())
    trace = Trace(w)
    with Held(w) as held:
        w._reload_coded(env.info.codes["Raiz"])  # asked before the change
        env.wait(lambda: len(held.of("LoadFilteredCodeRetrieval")) == 1)
        w._retrieval_inputs_changed()  # the change succeeds
        before = shown_state(w)
        trace.deliver(held.of("LoadFilteredCodeRetrieval")[0])
        assert shown_state(w) == before and before.ids == ()
    released(env, w, held)
    assert trace.violations() == [] and set(ids_of(w)) == env.shown("a", "c")


# --- what changes while the options are awaited ---------------------------------------------------------------------


def test_selecting_another_code_or_toggling_subcodes_while_awaiting_options_asks_only_once_afterwards(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    env.apply(env.norte())
    filtered = env.requested("LoadFilteredCodeRetrieval")
    trace = Trace(w)
    with Held(w) as held:
        w._retrieval_inputs_changed()
        env.wait(lambda: len(held.of("LoadRetrievalFilterOptions")) == 1)
        assert w.codes.select_code(env.info.codes["Solo"])
        w.include_subcodes.setChecked(True)
        assert state_of(w) == "pending" and ids_of(w) == [] and trace.submitted() == []
        assert env.summary() == messages.RETRIEVAL_FILTER_UPDATING
        trace.deliver(held.of("LoadRetrievalFilterOptions")[0])
        assert len(trace.submitted()) == 1  # one request, for the code and the toggle of now
        env.wait(lambda: len(held.of("LoadFilteredCodeRetrieval")) == 1)
        (reply,) = held.of("LoadFilteredCodeRetrieval")
        assert reply.request.code_id == env.info.codes["Solo"] and reply.request.include_subcodes is True  # type: ignore[union-attr]
        trace.deliver(reply)
    released(env, w, held)
    assert env.requested("LoadFilteredCodeRetrieval") - filtered == 1 and trace.violations() == []
    assert ids_of(w) == [] and state_of(w) == "ready" and w._retrieval_filter == env.norte()


def test_applying_a_different_filter_or_clearing_while_awaiting_options_wins(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    env.apply(env.norte())
    trace = Trace(w)
    with Held(w) as held:
        w._retrieval_inputs_changed()
        env.wait(lambda: len(held.of("LoadRetrievalFilterOptions")) == 1)
        w._apply_retrieval_filter(env.sur())  # the person chose other criteria meanwhile
        assert w._retrieval_syncing is False and w._retrieval_stale is False
        before = shown_state(w)
        trace.deliver(held.of("LoadRetrievalFilterOptions")[0])  # the options of the old request: obsolete in effect
        assert w._retrieval_filter == env.sur() and shown_state(w) == before
        env.wait(lambda: len(held.of("LoadFilteredCodeRetrieval")) == 1)
        trace.deliver(held.of("LoadFilteredCodeRetrieval")[0])
    released(env, w, held)
    assert set(ids_of(w)) == env.shown("c", "e") and env.counts().startswith("Citas con filtro: 2 de 3")
    with Held(w) as held:  # and clearing while the options of a new change are awaited
        w._retrieval_inputs_changed()
        env.wait(lambda: len(held.of("LoadRetrievalFilterOptions")) == 1)
        w.clear_retrieval_filter()
        env.wait(lambda: len(held.of("LoadCodeRetrieval")) == 1)
        trace.deliver(held.of("LoadRetrievalFilterOptions")[0])
        assert w._retrieval_filter.is_empty and state_of(w) == "ready"
        trace.deliver(held.of("LoadCodeRetrieval")[0])
    released(env, w, held)
    assert set(ids_of(w)) == env.shown("a", "c", "e") and env.counts() == UNFILTERED_OFF and env.summary() == ""
    assert trace.violations() == []


# --- failed options: nothing is pruned, nothing is broadened --------------------------------------------------------


def test_a_current_options_error_keeps_the_criteria_clears_the_list_and_asks_for_nothing(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    env.apply(env.norte())
    trace = Trace(w)
    with Held(w) as held:
        w._retrieval_inputs_changed()
        env.wait(lambda: len(held.of("LoadRetrievalFilterOptions")) == 1)
        trace.deliver(failed(held.of("LoadRetrievalFilterOptions")[0]))
        after = shown_state(w)
        assert after.criteria == env.norte() and after.state == "failed" and after.ids == () and after.counts == ""
        assert after.banner[0] == "error" and after.banner[1].endswith(messages.RETRIEVAL_FILTER_FAILED)
        assert after.summary == messages.RETRIEVAL_FILTER_FAILED_SHORT and w.action_clear_retrieval_filter.isEnabled()
        assert trace.submitted() == []  # neither a filtered nor an unfiltered retrieval stands in for the filter
    released(env, w, held)
    assert trace.submitted() == [] and set(ids_of(w)) == set()


def test_an_options_error_after_a_newer_success_changes_nothing(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    env.apply(env.norte())
    trace = Trace(w)
    with Held(w) as held:
        w._retrieval_inputs_changed()
        w._retrieval_inputs_changed()
        env.wait(lambda: len(held.of("LoadRetrievalFilterOptions")) == 2)
        older, newer = by_id(held, "LoadRetrievalFilterOptions")
        trace.deliver(newer)
        env.wait(lambda: len(held.of("LoadFilteredCodeRetrieval")) == 1)
        trace.deliver(held.of("LoadFilteredCodeRetrieval")[0])
        settled = shown_state(w)
        trace.deliver(failed(older))  # a late, obsolete error
        assert shown_state(w) == settled and settled.state == "ready"
    released(env, w, held)
    assert set(ids_of(w)) == env.shown("a", "c")


def test_an_options_success_after_a_newer_error_changes_nothing(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    env.apply(env.norte())
    trace = Trace(w)
    with Held(w) as held:
        w._retrieval_inputs_changed()
        w._retrieval_inputs_changed()
        env.wait(lambda: len(held.of("LoadRetrievalFilterOptions")) == 2)
        older, newer = by_id(held, "LoadRetrievalFilterOptions")
        trace.deliver(failed(newer))
        failure = shown_state(w)
        assert failure.state == "failed"
        trace.deliver(older)  # an obsolete success must not bring results back under a failed filter
        assert shown_state(w) == failure and trace.submitted() == []
    released(env, w, held)
    assert w._retrieval_filter == env.norte() and ids_of(w) == [] and state_of(w) == "failed"


def test_a_failed_refresh_is_no_proof_of_deletion_and_the_next_good_options_reconcile(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The group really is deleted, but the options cannot be read: the reference is still not pruned (the failure is no
    evidence); once the options can be read again the stale criteria are reconciled, explicitly."""
    w = env.window
    env.code("Raiz")
    env.apply(env.sur())
    real = retrieval_module.retrieval_filter_options

    def broken(session: Any) -> Any:
        raise RuntimeError("synthetic failure")

    monkeypatch.setattr("aspicioqda.ui.worker.retrieval_filter_options", broken)
    mark = len(w.request_log)
    delete_group(env, env.info.groups["Sur"])
    assert w._retrieval_filter == env.sur()  # still there: not pruned on the strength of a failed read
    assert state_of(w) == "failed" and ids_of(w) == [] and env.counts() == ""
    assert w.banner_kind == "error" and w.banner.text().endswith(messages.RETRIEVAL_FILTER_FAILED)
    assert not {n for _i, n, s in w.request_log[mark:] if s == "queued"} & {
        "LoadFilteredCodeRetrieval",
        "LoadCodeRetrieval",
    }
    monkeypatch.setattr("aspicioqda.ui.worker.retrieval_filter_options", real)
    env.prompts.retrieval_filter_choices.append(None)
    w.action_filter_retrieval.trigger()  # the next successful read of the options reconciles first ...
    env.settle()
    assert w._retrieval_filter.is_empty and "\u00abSur\u00bb" in w.banner.text()  # ... and says what was removed
    assert env.prompts.retrieval_filter_offered[-1][1] == EMPTY_RETRIEVAL_FILTER  # the dialog sees the criteria of now
    assert set(ids_of(w)) == env.shown("a", "c", "e") and state_of(w) == "ready"


# --- the dialog -----------------------------------------------------------------------------------------------------


def test_a_wanted_dialog_survives_a_refresh_that_overtakes_its_options_request(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    env.apply(env.norte())
    offered = len(env.prompts.retrieval_filter_offered)
    env.prompts.retrieval_filter_choices.append(None)
    with Held(w) as held:
        w.open_retrieval_filter_dialog()
        w._retrieval_inputs_changed()  # overtakes the dialog's request
        env.wait(lambda: len(held.of("LoadRetrievalFilterOptions")) == 2)
        older, newer = by_id(held, "LoadRetrievalFilterOptions")
        w._on_reply(older)
        assert len(env.prompts.retrieval_filter_offered) == offered  # obsolete: no dialog yet
        w._on_reply(newer)
        assert len(env.prompts.retrieval_filter_offered) == offered + 1  # the newest opens it, once
        assert env.prompts.retrieval_filter_offered[-1][1] == env.norte()
    released(env, w, held)
    assert w._retrieval_filter == env.norte() and set(ids_of(w)) == env.shown("a", "c")


@pytest.mark.parametrize("answer", ["cancel", "accept"])
def test_a_change_while_the_dialog_is_open_is_dealt_with_after_it_closes_and_nothing_is_applied_behind_it(
    env: Env, answer: str
) -> None:
    w = env.window
    env.code("Raiz")
    env.apply(env.norte())
    options, filtered = env.requested("LoadRetrievalFilterOptions"), env.requested("LoadFilteredCodeRetrieval")
    seen: list[tuple[RetrievalFilter, int, bool]] = []

    def dialog(_parent: object, _options: object, current: RetrievalFilter) -> RetrievalFilter | None:
        w._retrieval_inputs_changed()  # a change succeeds while the dialog is open
        seen.append((w._retrieval_filter, env.requested("LoadRetrievalFilterOptions"), w._retrieval_dialog_open))
        assert w._retrieval_filter == current  # the criteria are not replaced behind the dialog
        return None if answer == "cancel" else env.sur()

    env.prompts.choose_retrieval_filter = dialog
    w.action_filter_retrieval.trigger()
    env.settle()
    assert seen == [(env.norte(), options + 1, True)]  # no options were asked for while it was open
    accepted = env.norte() if answer == "cancel" else env.sur()
    assert w._retrieval_filter == accepted and state_of(w) == "ready"
    assert env.requested("LoadRetrievalFilterOptions") - options == 2  # the dialog's own, and one after it closed
    assert env.requested("LoadFilteredCodeRetrieval") - filtered == 1  # one retrieval, for the accepted state only
    assert set(ids_of(w)) == (env.shown("a", "c") if answer == "cancel" else env.shown("c", "e"))


# --- the project ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("closure_first", [False, True])
def test_closing_the_project_with_a_refresh_pending_applies_nothing(env: Env, closure_first: bool) -> None:
    w = env.window
    env.code("Raiz")
    env.apply(env.norte())
    trace, offered = Trace(w), len(env.prompts.retrieval_filter_offered)
    with Held(w) as held:
        w._retrieval_inputs_changed()
        env.wait(lambda: len(held.of("LoadRetrievalFilterOptions")) == 1)
        w.action_close.trigger()
        env.wait(lambda: len(held.of("CloseProject")) == 1)
        options, closed = held.of("LoadRetrievalFilterOptions")[0], held.of("CloseProject")[0]
        for reply in (closed, options) if closure_first else (options, closed):
            trace.deliver(reply)
            assert len(env.prompts.retrieval_filter_offered) == offered and trace.submitted() == []
    env.settle()
    assert not w._project_open and w._retrieval_filter.is_empty and ids_of(w) == [] and env.summary() == ""
    assert not (w._retrieval_stale or w._retrieval_syncing or w._retrieval_dialog_wanted)
    env.open()
    assert w._retrieval_filter.is_empty and ids_of(w) == [] and env.requested("LoadFilteredCodeRetrieval") == 1


def test_a_refresh_reply_of_the_previous_project_never_touches_the_project_opened_afterwards(
    env: Env, info: Info
) -> None:
    w = env.window
    env.code("Raiz")
    env.apply(env.norte())
    filtered = env.requested("LoadFilteredCodeRetrieval")
    with Held(w) as held:
        w._retrieval_inputs_changed()
        w.action_close.trigger()
        env.wait(lambda: len(held.of("LoadRetrievalFilterOptions")) == 1 and len(held.of("CloseProject")) == 1)
    old, closed = held.of("LoadRetrievalFilterOptions")[0], held.of("CloseProject")[0]
    w._on_reply(closed)  # the old project is closed; its options reply is still undelivered
    env.wait(lambda: not w._project_open)
    env.prompts.open = info.path  # another project generation (the old options reply is still undelivered)
    w.action_open.trigger()
    env.wait(lambda: w.documents.count() == 3 and w.codes.code_count() == 3 and len(w._pending) == 1)
    before = shown_state(w)
    w._on_reply(old)
    assert w.retrieval_filter_summary.accessibleDescription() == "" and w._retrieval_options is None
    assert shown_state(w) == before and w._retrieval_filter.is_empty
    assert [s for i, n, s in w.request_log if i == old.request_id][-1] == "discarded"
    env.settle()
    env.code("Raiz")
    env.apply(env.sur())  # the new session has its own criteria and is not disturbed
    assert w._retrieval_filter == env.sur() and set(ids_of(w)) == env.shown("c", "e")
    assert env.requested("LoadFilteredCodeRetrieval") - filtered == 1  # only the new session's own retrieval


# --- independence from the Documentos navigator ---------------------------------------------------------------------


def test_the_navigator_filter_and_the_retrieval_filter_are_synchronized_independently(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    navigator = DocumentFilter(frozenset({env.info.groups["Sur"]}))
    env.prompts.filter_choices.append(navigator)
    w.action_filter_documents.trigger()
    env.settle()
    env.apply(env.norte())
    assert w._filter == navigator and w._retrieval_filter == env.norte()
    delete_group(env, env.info.groups["Sur"])  # the navigator's own condition goes ...
    assert w._filter.is_empty  # ... pruned by the navigator's own refresh
    assert w._retrieval_filter == env.norte() and set(ids_of(w)) == env.shown("a", "c")  # the panel keeps its own
    assert "filtro de citas" not in w.banner.text()  # the retrieval filter lost nothing
    env.prompts.filter_choices.append(DocumentFilter(frozenset({env.info.groups["Norte"]})))
    w.action_filter_documents.trigger()
    env.settle()
    delete_group(env, env.info.groups["Norte"])  # now both reference Norte; each prunes only its own
    assert w._filter.is_empty and w._retrieval_filter.is_empty
    assert set(ids_of(w)) == env.shown("a", "c", "e") and state_of(w) == "ready" and w._filter_state == "none"
    assert "Se quit\u00f3 del filtro de citas el grupo" in w.banner.text()


def test_a_navigator_change_never_touches_the_retrieval_filter_or_asks_for_a_retrieval(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    env.apply(env.norte())
    shown = shown_state(w)
    options, filtered = env.requested("LoadRetrievalFilterOptions"), env.requested("LoadFilteredCodeRetrieval")
    env.prompts.filter_choices.append(DocumentFilter(frozenset({env.info.groups["Sur"]})))
    w.action_filter_documents.trigger()
    env.settle()
    w.clear_filters()
    env.settle()
    assert shown_state(w) == shown
    assert (
        env.requested("LoadRetrievalFilterOptions") == options
        and env.requested("LoadFilteredCodeRetrieval") == filtered
    )


def test_navigation_to_a_document_the_navigator_excludes_works_after_a_synchronization(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    env.prompts.filter_choices.append(DocumentFilter(frozenset({env.info.groups["Sur"]})))  # Dos, Tres
    w.action_filter_documents.trigger()
    env.settle()
    env.apply(env.norte())
    rename_group(env, env.info.groups["Norte"], "Zona norte")  # a synchronization of the retrieval filter
    assert set(ids_of(w)) == env.shown("a", "c") and w._filter.group_ids == {env.info.groups["Sur"]}
    w.coded_quotations.setCurrentRow(ids_of(w).index(env.info.q["a"]))  # in Uno, which the navigator hides
    w.go_to_coded_quotation()
    env.wait(lambda: w.idle and w._binding is not None and w._binding.document_id == env.info.docs["Uno"])
    visible = [w.documents.item(r).text() for r in range(w.documents.count()) if not w.documents.isRowHidden(r)]
    assert visible == [f"Uno \u2014 {messages.OUTSIDE_FILTER}", "Dos", "Tres"]  # shown, marked, never removed
    assert set(ids_of(w)) == env.shown("a", "c") and w._retrieval_filter == env.norte()  # the panel is as it was
    assert w._filter.group_ids == {env.info.groups["Sur"]}


# --- no writes ------------------------------------------------------------------------------------------------------


def test_the_synchronization_itself_only_reads_and_the_file_is_untouched(env: Env, info: Info) -> None:
    w = env.window
    env.code("Raiz")
    env.apply(env.norte())
    before, logged = info.path.read_bytes(), len(w.request_log)
    for _ in range(3):
        w._retrieval_inputs_changed()
        env.settle()
    kinds = {n for _i, n, _s in w.request_log[logged:]}
    assert kinds == {"LoadRetrievalFilterOptions", "LoadFilteredCodeRetrieval"}, kinds  # reads, nothing else
    assert not kinds & {change.__name__ for change in CHANGES}
    assert info.path.read_bytes() == before and set(ids_of(w)) == env.shown("a", "c")


def test_after_a_real_change_the_only_write_is_the_change_itself(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    env.apply(env.norte())
    logged = len(w.request_log)
    rename_group(env, env.info.groups["Norte"], "Zona norte")
    written = [n for _i, n, s in w.request_log[logged:] if s == "queued" and n in {c.__name__ for c in CHANGES}]
    assert written == ["EditGroup"]  # nothing the synchronization asked for is a change


# --- the freshness guard is what makes it pass ----------------------------------------------------------------------


def delivered_older_first(env: Env) -> int:
    """Two changes in a row, the older options reply delivered first: how many retrievals did that obsolete reply
    ask for?"""
    w = env.window
    trace = Trace(w)
    with Held(w) as held:
        w._retrieval_inputs_changed()
        w._retrieval_inputs_changed()
        env.wait(lambda: len(held.of("LoadRetrievalFilterOptions")) == 2)
        older, newer = by_id(held, "LoadRetrievalFilterOptions")
        trace.deliver(older)
        asked = len(trace.submitted())
        trace.deliver(newer)
    released(env, w, held)
    return asked


def test_removing_the_options_freshness_guard_is_caught(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    env.code("Raiz")
    env.apply(env.norte())
    assert delivered_older_first(env) == 0  # the guard in place: an obsolete reply asks for nothing
    monkeypatch.setattr(MainWindow, "_retrieval_options_current", lambda self, seq, generation: True)
    assert (
        delivered_older_first(env) == 1
    )  # the guard removed: the obsolete reply reconciles and asks (what the test forbids)


# --- geometry -------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("size", SIZES)
def test_synchronizing_the_filter_never_changes_the_geometry(
    window: MainWindow, prompts: Any, wait: Wait, info: Info, qapp: QApplication, size: tuple[int, int]
) -> None:
    """The same changes, first with no retrieval filter (the control: what the existing panels do by themselves), then
    with an active one: after every step the minimum hints (the window's, the splitters', the panels') are identical.
    The splitter sizes of a filtered and an unfiltered list differ by the width of their content, which the unchanged
    A9.2c1 geometry tests cover. (The
    banner label is word-wrapped: with any text, filter or not, it moves the window's width, so it is cleared before
    each measurement.)"""
    window.resize(*size)
    window.show()
    env = Env(window, prompts, wait, info)
    env.open()
    pump(qapp, lambda: window.isVisible())
    env.code("Raiz")
    env.include(True)
    groups = info.groups

    def measure() -> dict[str, tuple[int, int]]:
        window._show("none", "")
        qapp.processEvents()
        return hint_set(window)

    def run(group: DocumentGroupId, document: str) -> list[dict[str, tuple[int, int]]]:
        found = []
        steps: tuple[Callable[[], None], ...] = (
            lambda: rename_group(env, group, "Zona"),
            lambda: set_members(env, group, "Dos"),
            lambda: set_sector(env, document, None),
            lambda: delete_group(env, group),
        )
        for step in steps:
            step()
            found.append(measure())
        return found

    control = run(groups["Norte"], "Uno")  # nothing is filtered
    assert window._retrieval_filter.is_empty
    env.apply(env.sur())
    assert window._retrieval_filter == env.sur()
    synchronized = run(groups["Sur"], "Tres")  # the active filter is synchronized after every step
    assert synchronized == control
    assert window._retrieval_filter.is_empty  # the last step ended the filter (its notice is cleared by measure)


@pytest.mark.parametrize("accept", [False, True])
def test_metadata_change_during_first_filter_dialog(env: Env, accept: bool) -> None:
    w = env.window
    env.code("Raiz")

    def choose(_parent: object, _options: object, current: RetrievalFilter) -> RetrievalFilter | None:
        assert current.is_empty
        rename_group(env, env.info.groups["Norte"], "Zona norte")
        return env.norte() if accept else None

    env.prompts.choose_retrieval_filter = choose
    before = env.requested("LoadRetrievalFilterOptions")
    w.action_filter_retrieval.trigger()
    env.settle()
    assert env.requested("LoadRetrievalFilterOptions") - before == (2 if accept else 1)
    assert env.summary() == ("Filtro activo: grupo \u00abZona norte\u00bb" if accept else "")
    assert "Norte" not in w.retrieval_filter_summary.accessibleDescription()


def test_first_options_reply_superseded_by_metadata_edit_never_opens_chooser(env: Env) -> None:
    w = env.window
    with Held(w) as held:
        w.action_filter_retrieval.trigger()
        env.wait(lambda: len(held.of("LoadRetrievalFilterOptions")) == 1)
        w._retrieval_inputs_changed()
        env.wait(lambda: len(held.of("LoadRetrievalFilterOptions")) == 2)
        old, fresh = held.of("LoadRetrievalFilterOptions")
        w._on_reply(old)
        assert not env.prompts.retrieval_filter_offered and env.summary() == ""
        env.prompts.retrieval_filter_choices.append(env.sur())
        w._on_reply(fresh)
    env.settle()
    assert len(env.prompts.retrieval_filter_offered) == 1
    assert env.summary() == "Filtro activo: grupo \u00abSur\u00bb"
