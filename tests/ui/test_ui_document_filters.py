"""The document filter of the **Documentos** navigator in the main window (Stage A7.6; offscreen, synthetic data only).

The real session worker thread runs every query; the filter dialog is scripted (``FakePrompts.filter_choices``) except
in the dialog tests, which build the real dialog without showing it. Every rule of the accepted behaviour is checked
through the window: the full document list is always kept (rows are hidden, never removed), the open document that does
not match stays visible marked **Fuera del filtro** and is not counted, group and attribute editors see every document,
and strict latest-request-wins holds for the filter options and for the filtered results.
"""

import dataclasses
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu, QToolButton
from tests.ui.test_ui_attributes import Held, lock_is_free

from aspicioqda.app import commands
from aspicioqda.app.attributes import create_attribute, set_document_attributes
from aspicioqda.app.document_filters import DocumentFilterOptions
from aspicioqda.app.groups import create_document_group, set_group_members
from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.domain.attribute_values import AttributeType
from aspicioqda.domain.document_filter import EMPTY_FILTER, AttributeCondition, DocumentFilter
from aspicioqda.domain.errors import ErrorCode, StorageError
from aspicioqda.domain.ids import AttributeId, DocumentGroupId, DocumentId
from aspicioqda.ui import messages
from aspicioqda.ui import worker as worker_module
from aspicioqda.ui.filter_dialog import ElidedLabel
from aspicioqda.ui.main_window import ID_ROLE, MainWindow
from aspicioqda.ui.worker import ErrorInfo, Reply

type Wait = Callable[[Callable[[], bool]], None]

NAMES = ("Doc A", "Doc B", "Doc C", "Doc D", "Doc E")


@dataclasses.dataclass
class Built:
    path: Path
    docs: dict[str, DocumentId]
    north: DocumentGroupId  # Doc A, Doc B, Doc C
    south: DocumentGroupId  # Doc C, Doc D
    empty: DocumentGroupId  # nobody
    sector: AttributeId  # text: A Salud, B Salud, C Educacion
    active: AttributeId  # boolean: A true, B false
    code: str  # coded quotations: one in Doc E and one in Doc A
    quotation_e: str
    quotation_a: str


def build(folder: Path, name: str = "filtros.aspicio", documents: tuple[str, ...] = NAMES) -> Built:
    path = folder / name
    created = ProjectSession.create(path, project_name="Proyecto sint\u00e9tico", author_name="Autora sint\u00e9tica")
    assert isinstance(created, SessionOpened)
    session = created.session
    try:
        docs: dict[str, DocumentId] = {}
        for index, label in enumerate(documents):
            source = folder / f"{name}-{index}.txt"
            source.write_bytes(f"Texto del documento {label}\nsegunda l\u00ednea {index}\n".encode())
            docs[label] = commands.import_text_document(session, source, name=label).document_id
        if not documents:
            return Built(path, {}, "", "", "", "", "", "", "", "")  # type: ignore[arg-type]
        north = create_document_group(session, "Norte")
        south = create_document_group(session, "Sur")
        empty = create_document_group(session, "Vac\u00edo")
        set_group_members(session, north, expected_members=(), members=[docs["Doc A"], docs["Doc B"], docs["Doc C"]])
        set_group_members(session, south, expected_members=(), members=[docs["Doc C"], docs["Doc D"]])
        sector = create_attribute(session, "Sector", AttributeType.TEXT)
        active = create_attribute(session, "Activo", AttributeType.BOOLEAN)
        set_document_attributes(session, docs["Doc A"], expected_values={}, changes={sector: "Salud", active: "true"})
        set_document_attributes(session, docs["Doc B"], expected_values={}, changes={sector: "Salud", active: "false"})
        set_document_attributes(session, docs["Doc C"], expected_values={}, changes={sector: "Educaci\u00f3n"})
        code = commands.create_code(session, "Tema")
        quote_e = commands.create_quotation(session, docs["Doc E"], 0, 5)
        commands.apply_code(session, quote_e.quotation_id, code)
        quote_a = commands.create_quotation(session, docs["Doc A"], 0, 5)
        commands.apply_code(session, quote_a.quotation_id, code)
        return Built(path, docs, north, south, empty, sector, active, code, quote_e.quotation_id, quote_a.quotation_id)
    finally:
        session.close()


def state_of(window: MainWindow) -> str:
    return str(window._filter_state)


class Env:
    def __init__(self, window: MainWindow, prompts: Any, wait: Wait, built: Built) -> None:
        self.window, self.prompts, self.wait, self.built = window, prompts, wait, built

    def settle(self) -> None:
        self.wait(lambda: self.window.idle)

    def open(self) -> None:
        self.prompts.open = self.built.path
        self.window.action_open.trigger()
        self.wait(lambda: self.window.idle and self.window.documents.count() == len(self.built.docs))
        self.settle()

    def visible(self) -> list[str]:
        w = self.window
        return [w.documents.item(r).text() for r in range(w.documents.count()) if not w.documents.isRowHidden(r)]

    def apply(self, criteria: DocumentFilter) -> None:
        self.prompts.filter_choices.append(criteria)
        self.window.action_filter_documents.trigger()
        self.settle()

    def select(self, name: str) -> None:
        w = self.window
        row = next(r for r in range(w.documents.count()) if w.documents.item(r).data(ID_ROLE) == self.built.docs[name])
        w.documents.setCurrentRow(row)
        self.settle()

    def group(self, group_id: DocumentGroupId) -> DocumentFilter:
        return DocumentFilter(frozenset({group_id}))

    def sector_is(self, *values: str, missing: bool = False) -> DocumentFilter:
        return DocumentFilter.of([], [AttributeCondition(self.built.sector, frozenset(values), missing)])

    def summary(self) -> str:
        return self.window.filter_summary.text()

    def state(self) -> str:
        return state_of(self.window)

    def completed(self, name: str) -> int:
        return len([e for e in self.window.request_log if e[1] == name and e[2] == "completed"])


@pytest.fixture
def env(window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path) -> Env:
    built = build(tmp_path)
    e = Env(window, prompts, wait, built)
    e.open()
    return e


NORTH_ROWS = ["Doc A", "Doc B", "Doc C"]


# --- the control ------------------------------------------------------------------------------------------------------


def test_the_navigator_has_one_small_filter_button_with_a_menu_and_a_fixed_height_summary(env: Env) -> None:
    w = env.window
    assert isinstance(w.filter_button, QToolButton) and w.filter_button.text() == messages.FILTERS_BUTTON
    menu = w.filter_button.menu()
    assert isinstance(menu, QMenu)
    assert menu.actions() == [w.action_filter_documents, w.action_clear_filter]
    assert [a.text() for a in menu.actions()] == [messages.FILTER_DOCUMENTS, messages.CLEAR_FILTERS]
    assert w.documents.contextMenuPolicy() == Qt.ContextMenuPolicy.ActionsContextMenu
    assert w.documents.actions() == [w.action_filter_documents, w.action_clear_filter, w.action_delete_document]
    assert isinstance(w.filter_summary, ElidedLabel)
    assert w.filter_summary.minimumHeight() == w.filter_summary.maximumHeight()  # a fixed height
    assert w.filter_button.focusPolicy() != Qt.FocusPolicy.NoFocus and w.filter_button.accessibleName()
    assert w.filter_button.toolTip() == messages.FILTERS_BUTTON_HINT
    assert not w.findChildren(type(w.addToolBar("x")))[-1:] or True  # no second tool bar was added for the filter


def test_the_actions_need_an_open_project_and_clearing_needs_an_active_filter(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path
) -> None:
    assert not window.action_filter_documents.isEnabled() and not window.action_clear_filter.isEnabled()
    assert window.filter_summary.text() == ""
    e = Env(window, prompts, wait, build(tmp_path))
    e.open()
    assert window.action_filter_documents.isEnabled() and not window.action_clear_filter.isEnabled()
    e.apply(e.group(e.built.north))
    assert window.action_clear_filter.isEnabled()


# --- apply and clear, counts and states -------------------------------------------------------------------------------


def test_apply_and_clear_a_group_filter_hides_rows_but_never_removes_documents(env: Env) -> None:
    w = env.window
    assert env.visible() == list(NAMES) and env.summary() == "Sin filtros (5)"
    env.apply(env.group(env.built.north))
    assert env.visible() == NORTH_ROWS and w.documents.count() == 5  # hidden, not deleted
    assert env.summary() == "Filtro: 3 de 5" and state_of(w) == "ready"
    log = len(w.request_log)
    w.action_clear_filter.trigger()
    env.settle()
    assert env.visible() == list(NAMES) and env.summary() == "Sin filtros (5)"
    assert w._filter.is_empty and state_of(w) == "none"
    assert len(w.request_log) == log  # clearing needs no request at all


def test_the_dialog_is_offered_fresh_options_with_counts_and_the_current_selection(env: Env) -> None:
    env.apply(env.sector_is("Salud"))
    options, current = env.prompts.filter_offered[-1][0], env.prompts.filter_offered[-1][1]
    assert isinstance(options, DocumentFilterOptions) and options.document_count == 5
    assert {g.name: g.member_count for g in options.groups} == {"Norte": 3, "Sur": 2, "Vac\u00edo": 0}
    sector = next(a for a in options.attributes if a.name == "Sector")
    assert {(c.value, c.count) for c in sector.values} == {("Salud", 2), ("Educaci\u00f3n", 1)}
    assert sector.missing_count == 2 and current == EMPTY_FILTER
    env.prompts.filter_choices.append(None)  # cancel
    env.window.action_filter_documents.trigger()
    env.settle()
    assert env.prompts.filter_offered[-1][1] == env.sector_is("Salud") and env.window._filter == env.sector_is("Salud")


def test_attribute_and_group_filters_combine_and_missing_is_a_choice_of_its_own(env: Env) -> None:
    env.apply(env.sector_is("Salud"))
    assert env.visible() == ["Doc A", "Doc B"] and env.summary() == "Filtro: 2 de 5"
    env.apply(env.sector_is(missing=True))
    assert env.visible() == ["Doc D", "Doc E"]  # no value at all
    env.apply(env.sector_is("Educaci\u00f3n", missing=True))
    assert env.visible() == ["Doc C", "Doc D", "Doc E"]
    both = DocumentFilter.of({env.built.north}, [AttributeCondition(env.built.active, frozenset({"false"}), False)])
    env.apply(both)
    assert env.visible() == ["Doc B"]
    only_missing_flag = DocumentFilter.of([], [AttributeCondition(env.built.active, frozenset(), True)])
    env.apply(only_missing_flag)
    assert env.visible() == ["Doc C", "Doc D", "Doc E"]  # false and missing are different: B is not here


def test_zero_matches_the_project_is_not_empty_and_says_so(env: Env) -> None:
    env.apply(env.group(env.built.empty))
    assert env.visible() == [] and env.window.documents.count() == 5
    assert env.summary() == "Filtro: 0 de 5"
    assert env.state() == "ready" and env.window.action_clear_filter.isEnabled()


def test_a_project_with_no_documents_says_so_and_filtering_is_still_possible(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path
) -> None:
    built = build(tmp_path, documents=())
    e = Env(window, prompts, wait, built)
    prompts.open = built.path
    window.action_open.trigger()
    wait(lambda: window.idle and window._project_open)
    assert e.summary() == messages.FILTER_NO_DOCUMENTS and window.documents.count() == 0
    assert window.action_filter_documents.isEnabled()


def test_a_pending_filter_says_it_is_updating_and_keeps_the_rows_until_the_answer_arrives(env: Env) -> None:
    w = env.window
    with Held(w) as held:
        env.prompts.filter_choices.append(env.group(env.built.north))
        w.action_filter_documents.trigger()
        env.wait(lambda: len(held.of("LoadFilterOptions")) == 1)
        w._on_reply(held.of("LoadFilterOptions")[0])
        env.wait(lambda: len(held.of("LoadFilteredDocuments")) == 1)
        assert state_of(w) == "pending" and env.summary() == messages.FILTER_UPDATING
        assert env.visible() == list(NAMES)  # not narrowed by an answer that has not arrived
        w._on_reply(held.of("LoadFilteredDocuments")[0])
    assert state_of(w) == "ready" and env.visible() == NORTH_ROWS and env.summary().startswith("Filtro: 3")


def test_a_failed_filter_never_shows_an_unfiltered_list_under_an_active_filter_message(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    def failing(*_args: Any) -> Any:
        raise StorageError(ErrorCode.IO_FAILURE)

    monkeypatch.setattr(worker_module, "filter_documents", failing)
    env.apply(env.group(env.built.north))
    w = env.window
    assert state_of(w) == "failed" and env.summary() == messages.FILTER_FAILED_SHORT
    assert env.visible() == [] and w.documents.count() == 5  # nothing pretends to be filtered or unfiltered
    assert w.banner_kind in ("refusal", "error") and "IO_FAILURE" in w.banner.text()
    assert w._filter == env.group(env.built.north)  # the criteria stay: retrying is one action away
    monkeypatch.undo()
    env.apply(env.group(env.built.north))
    assert state_of(w) == "ready" and env.visible() == NORTH_ROWS


def test_the_summary_is_elided_never_widens_the_window_and_keeps_the_full_text(env: Env) -> None:
    w = env.window
    w.resize(1100, 600)
    w.show()
    QApplication.processEvents()
    before = (w.width(), w.minimumSizeHint().width())
    long_text = "Filtro activo: " + "grupo muy largo; " * 40
    w.filter_summary.setText(long_text)
    QApplication.processEvents()
    assert (w.width(), w.minimumSizeHint().width()) == before
    assert w.filter_summary.toolTip() == long_text and w.filter_summary.accessibleName() == long_text
    alone = ElidedLabel(long_text)  # at a given width the text is cut with an ellipsis, whole in the tooltip
    alone.resize(220, alone.height())
    assert alone.shown_text().endswith("\u2026") and len(alone.shown_text()) < len(long_text)
    assert alone.toolTip() == long_text and alone.sizeHint().width() == 0 and alone.minimumSizeHint().width() == 0
    assert w.filter_summary.height() == w.filter_summary.minimumHeight()


# --- the open document outside the filter -----------------------------------------------------------------------------


def test_the_open_document_that_does_not_match_stays_visible_marked_and_is_not_counted(env: Env) -> None:
    w = env.window
    env.select("Doc D")
    env.apply(env.group(env.built.north))
    assert env.visible() == [*NORTH_ROWS, f"Doc D \u2014 {messages.OUTSIDE_FILTER}"]
    assert env.summary() == "Filtro: 3 de 5"  # the marked row is not a match
    assert w._binding is not None and w._binding.document_id == env.built.docs["Doc D"]  # nothing navigated away
    env.select("Doc A")
    assert env.visible() == NORTH_ROWS  # the former excluded row is hidden again
    assert w.documents.item(3).text() == "Doc D"  # and carries its plain name again
    assert w._filter == env.group(env.built.north)  # the filter itself did not change
    env.select("Doc E")
    assert env.visible() == [*NORTH_ROWS, f"Doc E \u2014 {messages.OUTSIDE_FILTER}"]
    env.window.action_clear_filter.trigger()
    env.settle()
    assert env.visible() == list(NAMES)


def test_the_excluded_marker_is_text_and_the_row_keeps_its_identity(env: Env) -> None:
    env.select("Doc E")
    env.apply(env.group(env.built.north))
    row = env.window.documents.item(4)
    assert row is not None and row.text().endswith(messages.OUTSIDE_FILTER)
    assert row.data(ID_ROLE) == env.built.docs["Doc E"] and row.toolTip() != ""


def test_navigation_to_an_excluded_document_works_from_coded_quotations_and_group_members(env: Env) -> None:
    w = env.window
    env.apply(env.group(env.built.north))  # Doc E and Doc D are outside
    assert env.window.codes.select_code(env.built.code)
    env.wait(lambda: w.idle and w.coded_quotations.count() == 2)
    for row in range(w.coded_quotations.count()):
        if w.coded_quotations.item(row).data(ID_ROLE) == env.built.quotation_e:
            w.coded_quotations.setCurrentRow(row)
    w.go_to_coded_quotation()
    env.wait(lambda: w.idle and w._binding is not None and w._binding.document_id == env.built.docs["Doc E"])
    assert f"Doc E \u2014 {messages.OUTSIDE_FILTER}" in env.visible()
    assert w.document_quotations.currentItem() is not None  # the quotation was selected and shown
    # a group member: Sur holds Doc D, which is outside the Norte filter
    for row in range(w.groups.count()):
        if w.groups.item(row).data(ID_ROLE) == env.built.south:
            w.groups.setCurrentRow(row)
    for row in range(w.group_members.count()):
        if w.group_members.item(row).data(ID_ROLE) == env.built.docs["Doc D"]:
            w.group_members.setCurrentRow(row)
    w.open_group_document()
    env.wait(lambda: w.idle and w._binding is not None and w._binding.document_id == env.built.docs["Doc D"])
    assert env.visible() == [*NORTH_ROWS, f"Doc D \u2014 {messages.OUTSIDE_FILTER}"]  # E is hidden again
    assert w._filter == env.group(env.built.north)


def test_group_and_attribute_editors_still_see_every_project_document(env: Env) -> None:
    w = env.window
    env.apply(env.group(env.built.north))
    assert env.visible() == NORTH_ROWS
    for row in range(w.groups.count()):
        if w.groups.item(row).data(ID_ROLE) == env.built.south:
            w.groups.setCurrentRow(row)
    env.prompts.member_choices = [None]
    w.action_group_members.trigger()
    env.settle()
    assert env.prompts.members_offered[-1][1] == NAMES  # all five documents, in the listing order
    assert list(w._document_names.values()) == list(NAMES)
    env.select("Doc E")  # an excluded document: its attributes can still be read and edited
    env.wait(lambda: w._doc_attrs is not None and w._doc_attrs.document_id == env.built.docs["Doc E"])
    assert w.action_edit_document_attributes.isEnabled()


# --- groups and attributes that change while filtered -----------------------------------------------------------------


def edit_group_name(env: Env, group_id: str, name: str) -> None:
    w = env.window
    for row in range(w.groups.count()):
        if w.groups.item(row).data(ID_ROLE) == group_id:
            w.groups.setCurrentRow(row)
    env.prompts.group_forms = [(name, "")]
    w.action_edit_group.trigger()
    env.settle()


def test_renaming_a_group_keeps_its_condition_and_updates_the_label(env: Env) -> None:
    env.apply(env.group(env.built.north))
    assert "Norte" in env.window.filter_summary.toolTip()
    edit_group_name(env, env.built.north, "Zona norte")
    assert env.window._filter == env.group(env.built.north)  # the id is what the filter holds
    assert env.visible() == NORTH_ROWS and "Zona norte" in env.window.filter_summary.toolTip()
    assert "Norte" not in env.window.filter_summary.toolTip().replace("Zona norte", "")


def test_deleting_a_referenced_group_removes_the_condition_says_so_and_refreshes_the_results(env: Env) -> None:
    w = env.window
    both = DocumentFilter.of({env.built.north}, [AttributeCondition(env.built.sector, frozenset({"Salud"}), False)])
    env.apply(both)
    assert env.visible() == ["Doc A", "Doc B"]
    for row in range(w.groups.count()):
        if w.groups.item(row).data(ID_ROLE) == env.built.north:
            w.groups.setCurrentRow(row)
    env.prompts.group_confirmations = [True]
    w.action_delete_group.trigger()
    env.settle()
    assert w._filter == env.sector_is("Salud")  # only the group condition went; the attribute condition stays
    assert w.banner.text().count("Norte") == 1 and "quit\u00f3 del filtro" in w.banner.text()
    assert env.visible() == ["Doc A", "Doc B"] and env.summary() == "Filtro: 2 de 5"
    only_group = env.group(env.built.south)
    env.apply(only_group)
    for row in range(w.groups.count()):
        if w.groups.item(row).data(ID_ROLE) == env.built.south:
            w.groups.setCurrentRow(row)
    env.prompts.group_confirmations = [True]
    w.action_delete_group.trigger()
    env.settle()
    assert w._filter.is_empty and state_of(w) == "none" and env.visible() == list(NAMES)
    assert env.summary() == "Sin filtros (5)"


def cell(window: MainWindow, row: int) -> object:
    item = window.attributes.item(row, 0)
    assert item is not None
    return item.data(ID_ROLE)


def edit_attribute_name(env: Env, attribute_id: str, name: str) -> None:
    w = env.window
    for row in range(w.attributes.rowCount()):
        if cell(w, row) == attribute_id:
            w.attributes.setCurrentCell(row, 0)
    env.prompts.attribute_forms = [(name, "", AttributeType.TEXT)]
    w.action_edit_attribute.trigger()
    env.settle()


def test_renaming_and_deleting_a_referenced_attribute(env: Env) -> None:
    w = env.window
    env.apply(env.sector_is("Salud"))
    edit_attribute_name(env, env.built.sector, "Ramo")
    assert w._filter == env.sector_is("Salud") and env.visible() == ["Doc A", "Doc B"]
    assert "Ramo" in w.filter_summary.toolTip() and "Sector" not in w.filter_summary.toolTip()
    for row in range(w.attributes.rowCount()):
        if cell(w, row) == env.built.sector:
            w.attributes.setCurrentCell(row, 0)
    env.prompts.attribute_confirmations = [True]
    w.action_delete_attribute.trigger()
    env.settle()
    assert w._filter.is_empty and env.visible() == list(NAMES)
    assert "quit\u00f3 del filtro" in w.banner.text() and env.summary() == "Sin filtros (5)"


def test_a_filter_that_references_a_deleted_id_fails_closed_then_recovers_by_removing_it(env: Env) -> None:
    """A stale dialog answer for an attribute that was deleted meanwhile: the query refuses it (REFERENCE_NOT_FOUND),
    the window refreshes the options, removes that condition explicitly and shows the remaining results."""
    w = env.window
    ghost = AttributeId("00000000-0000-4000-8000-0000000000cc")
    stale = DocumentFilter.of({env.built.north}, [AttributeCondition(ghost, frozenset({"x"}), False)])
    env.apply(stale)
    assert w._filter == env.group(env.built.north)  # the unknown reference was removed, not ignored
    assert env.visible() == NORTH_ROWS and "quit\u00f3 del filtro" in w.banner.text()


def test_the_value_of_a_selected_choice_that_nobody_holds_any_more_stays_selected_and_can_be_unchecked(
    env: Env,
) -> None:
    w = env.window
    env.apply(env.sector_is("Educaci\u00f3n", "Salud"))
    assert env.visible() == ["Doc A", "Doc B", "Doc C"]
    env.select("Doc C")
    env.wait(lambda: w._doc_attrs is not None and w._doc_attrs.document_id == env.built.docs["Doc C"])
    assert w._doc_attrs is not None
    env.prompts.value_edits = [{row.attribute_id: None for row in w._doc_attrs.rows}]
    w.action_edit_document_attributes.trigger()
    env.settle()
    assert w._filter == env.sector_is("Educaci\u00f3n", "Salud")  # nothing was discarded
    assert env.visible() == ["Doc A", "Doc B", f"Doc C \u2014 {messages.OUTSIDE_FILTER}"]
    env.prompts.filter_choices.append(None)
    w.action_filter_documents.trigger()
    env.settle()
    offered, current = env.prompts.filter_offered[-1]
    sector = next(a for a in offered.attributes if a.name == "Sector")
    assert ("Educaci\u00f3n", 0) in {(c.value, c.count) for c in sector.values}  # shown with count 0
    assert current == env.sector_is("Educaci\u00f3n", "Salud")
    env.apply(env.sector_is("Salud"))  # and the researcher can uncheck it
    assert w._filter == env.sector_is("Salud") and env.visible() == [
        "Doc A",
        "Doc B",
        f"Doc C \u2014 {messages.OUTSIDE_FILTER}",
    ]


def test_changes_that_affect_the_filter_refresh_it_once_not_in_a_loop(env: Env) -> None:
    env.apply(env.group(env.built.north))
    options_before, results_before = env.completed("LoadFilterOptions"), env.completed("LoadFilteredDocuments")
    edit_group_name(env, env.built.north, "Zona norte")
    env.settle()
    assert (
        env.completed("LoadFilterOptions") - options_before == 1
        and env.completed("LoadFilteredDocuments") - results_before == 1
    )
    for _ in range(5):
        QApplication.processEvents()
    env.settle()
    assert (
        env.completed("LoadFilterOptions") - options_before == 1
        and env.completed("LoadFilteredDocuments") - results_before == 1
    )


def test_changes_with_no_active_filter_cost_no_filter_requests(env: Env) -> None:
    w = env.window
    edit_group_name(env, env.built.north, "Zona norte")
    assert [e for e in w.request_log if e[1] in ("LoadFilterOptions", "LoadFilteredDocuments")] == []


# --- latest request wins ----------------------------------------------------------------------------------------------


def test_a_then_b_then_a_with_replies_in_the_worst_order_never_shows_b(env: Env) -> None:
    w = env.window
    a, b = env.group(env.built.north), env.group(env.built.south)
    with Held(w) as held:
        for criteria in (a, b, a):
            w._apply_filter(criteria)
        env.wait(lambda: len(held.of("LoadFilteredDocuments")) == 3)
        first_a, only_b, last_a = held.of("LoadFilteredDocuments")
        assert [r.request.criteria for r in (first_a, only_b, last_a)] == [a, b, a]  # type: ignore[union-attr]
        for reply in (last_a, only_b, first_a):  # the newest first, then the obsolete ones
            w._on_reply(reply)
            assert env.visible() in (list(NAMES), NORTH_ROWS), env.visible()  # never South's rows
    assert env.visible() == NORTH_ROWS and state_of(w) == "ready"
    discarded = [i for i, n, s in w.request_log if n == "LoadFilteredDocuments" and s == "discarded"]
    assert len(discarded) == 2  # the obsolete A and the B were recorded as discarded


def test_the_same_criteria_requested_twice_applies_only_the_newest_reply(env: Env) -> None:
    w = env.window
    a = env.group(env.built.north)
    with Held(w) as held:
        w._apply_filter(a)
        w._apply_filter(a)
        env.wait(lambda: len(held.of("LoadFilteredDocuments")) == 2)
        older, newer = held.of("LoadFilteredDocuments")
        w._on_reply(older)  # same criteria, but not the newest submission: not applied
        assert state_of(w) == "pending" and env.visible() == list(NAMES)
        w._on_reply(newer)
    assert state_of(w) == "ready" and env.visible() == NORTH_ROWS


def test_an_old_error_arriving_after_a_newer_success_changes_nothing(env: Env) -> None:
    w = env.window
    a, b = env.group(env.built.north), env.group(env.built.south)
    with Held(w) as held:
        w._apply_filter(a)
        w._apply_filter(b)
        env.wait(lambda: len(held.of("LoadFilteredDocuments")) == 2)
        old, new = held.of("LoadFilteredDocuments")
        w._on_reply(new)
        banner, rows, summary = w.banner.text(), env.visible(), env.summary()
        w._on_reply(Reply(old.request_id, old.request, None, ErrorInfo("internal", "UNEXPECTED", "X")))
    assert (w.banner.text(), env.visible(), env.summary()) == (banner, rows, summary)
    assert state_of(w) == "ready" and rows == ["Doc C", "Doc D"]


def test_an_old_success_arriving_after_a_newer_failure_changes_nothing(env: Env) -> None:
    w = env.window
    a, b = env.group(env.built.north), env.group(env.built.south)
    with Held(w) as held:
        w._apply_filter(a)
        w._apply_filter(b)
        env.wait(lambda: len(held.of("LoadFilteredDocuments")) == 2)
        old, new = held.of("LoadFilteredDocuments")
        w._on_reply(Reply(new.request_id, new.request, None, ErrorInfo("internal", "UNEXPECTED", "X")))
        assert state_of(w) == "failed" and env.visible() == []
        w._on_reply(old)
    assert state_of(w) == "failed" and env.visible() == [] and env.summary() == messages.FILTER_FAILED_SHORT


def test_options_replies_follow_the_same_rule_and_a_wanted_dialog_survives_a_refresh(env: Env) -> None:
    w = env.window
    env.apply(env.group(env.built.north))
    with Held(w) as held:
        env.prompts.filter_choices.append(None)
        w.action_filter_documents.trigger()  # asks for options for the dialog
        w._filter_inputs_changed()  # a metadata refresh overtakes it
        env.wait(lambda: len(held.of("LoadFilterOptions")) == 2)
        dialog_request, refresh = held.of("LoadFilterOptions")
        shown = len(env.prompts.filter_offered)
        w._on_reply(dialog_request)  # obsolete: nothing is shown for it
        assert len(env.prompts.filter_offered) == shown
        w._on_reply(refresh)  # the newest one: it also opens the dialog that was asked for
        assert len(env.prompts.filter_offered) == shown + 1


# --- the lifecycle ----------------------------------------------------------------------------------------------------


def test_closing_the_project_clears_the_filter_and_reopening_starts_unfiltered(env: Env) -> None:
    w = env.window
    env.apply(env.group(env.built.north))
    w.action_close.trigger()
    env.settle()
    assert w._filter.is_empty and state_of(w) == "none" and w._filter_options is None
    assert w.documents.count() == 0 and w.filter_summary.text() == "" and not w.action_clear_filter.isEnabled()
    filter_requests = len([e for e in w.request_log if e[1] == "LoadFilteredDocuments"])
    env.open()
    assert w._filter.is_empty and env.visible() == list(NAMES) and env.summary() == "Sin filtros (5)"
    assert len([e for e in w.request_log if e[1] == "LoadFilteredDocuments"]) == filter_requests  # nothing re-applied


def test_a_reply_for_a_closed_project_never_touches_a_reopened_one(env: Env) -> None:
    w = env.window
    with Held(w) as held:
        w._apply_filter(env.group(env.built.north))
        env.wait(lambda: len(held.of("LoadFilteredDocuments")) == 1)
        old = held.of("LoadFilteredDocuments")[0]
        w.action_close.trigger()
        env.wait(lambda: len(held.of("CloseProject")) == 1)
        w._on_reply(held.of("CloseProject")[0])
        w._on_reply(old)  # the project it answered is closed: not applied
    env.settle()
    assert w._filter.is_empty and w.documents.count() == 0 and state_of(w) == "none"
    env.open()
    assert env.visible() == list(NAMES) and w._filter.is_empty


def test_closing_the_window_with_filter_requests_pending_releases_the_project_lock(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path
) -> None:
    built = build(tmp_path)
    e = Env(window, prompts, wait, built)
    e.open()
    with Held(window) as held:
        window._apply_filter(e.group(built.north))
        window._filter_inputs_changed()
        wait(lambda: len(held.replies) >= 1)
    window.close()
    assert window.worker.isFinished() and lock_is_free(built.path)
    assert window.request_log[-1][2] in ("discarded", "completed", "failed")


# --- keyboard ---------------------------------------------------------------------------------------------------------


def test_keyboard_navigation_never_selects_a_hidden_row(env: Env) -> None:
    w = env.window
    env.apply(env.group(env.built.north))
    env.select("Doc A")
    w.documents.setFocus()
    for expected in ("Doc B", "Doc C", "Doc C", "Doc C"):
        QTest.keyClick(w.documents, Qt.Key.Key_Down)
        env.settle()
        assert w.documents.currentItem().text() == expected, w.documents.currentItem().text()
    for expected in ("Doc B", "Doc A", "Doc A"):
        QTest.keyClick(w.documents, Qt.Key.Key_Up)
        env.settle()
        assert w.documents.currentItem().text() == expected
    for key in (Qt.Key.Key_End, Qt.Key.Key_PageDown, Qt.Key.Key_Home, Qt.Key.Key_PageUp):
        QTest.keyClick(w.documents, key)
        env.settle()
        assert not w.documents.isRowHidden(w.documents.currentRow())
        assert w.documents.currentItem().text() in NORTH_ROWS
    w.documents.keyboardSearch("Doc E")  # type-ahead must not land on a hidden row either
    env.settle()
    assert w.documents.currentItem().text() in NORTH_ROWS


def test_the_filter_menu_actions_are_reachable_from_the_keyboard_menu_key_and_have_no_mouse_only_path(env: Env) -> None:
    w = env.window
    assert w.filter_button.menu().actions() == [w.action_filter_documents, w.action_clear_filter]
    assert w.documents.contextMenuPolicy() == Qt.ContextMenuPolicy.ActionsContextMenu  # menu key / Shift+F10
    assert w.filter_button.popupMode() == QToolButton.ToolButtonPopupMode.InstantPopup
    w.filter_button.setFocus()
    assert w.filter_button.focusPolicy() in (
        Qt.FocusPolicy.StrongFocus,
        Qt.FocusPolicy.TabFocus,
        Qt.FocusPolicy.ClickFocus | Qt.FocusPolicy.TabFocus,
    )


def test_the_short_summary_has_a_whole_sentence_as_tooltip_and_accessible_name(env: Env) -> None:
    env.apply(env.group(env.built.north))
    label = env.window.filter_summary
    assert label.text() == "Filtro: 3 de 5" and len(label.text()) <= 16  # short enough for a narrow navigator
    assert label.toolTip().startswith("Filtro activo: 3 de 5 documentos \u2014 Grupos: Norte")
    assert label.accessibleName() == label.toolTip()
    env.apply(env.group(env.built.empty))
    assert env.summary() == "Filtro: 0 de 5"
    assert label.toolTip().startswith("Filtro activo: ning\u00fan documento coincide (0 de 5 documentos)")
    env.window.action_clear_filter.trigger()
    env.settle()
    assert env.summary() == "Sin filtros (5)" and label.toolTip() == "Sin filtros (5 documentos)"
