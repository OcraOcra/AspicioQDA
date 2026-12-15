"""Stage A9.2c1: the retrieval filter of the "Citas codificadas" panel in the main window (offscreen, synthetic data).

The real session worker thread runs every query. The retrieval-filter dialog is scripted
(``FakePrompts.retrieval_filter_choices``); its real behaviour is covered by the A9.2b tests. What is checked here
is the window's part: the session-only criteria, their independence from the **Documentos** navigator filter, the
options request (strict latest wins), the filtered retrieval under the Stage 6b.2 ``_retrieval_seq`` (strict latest
wins for successes and errors, checked after **each** delivered reply by a ``Trace``), the filtered presentation and
its counts (the result's own, never recounted from the rows), the fail-closed behaviour and the geometry.

Every project below is synthetic. Keeping the criteria in step with metadata changes is A9.2c2 and is not tested here.
"""

import dataclasses
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QMenu, QSizePolicy, QSplitter, QToolBar, QWidget
from tests.ui.test_ui_a7_geometry import pump
from tests.ui.test_ui_a76_geometry import SIZES, hint_set, size_of
from tests.ui.test_ui_attributes import Held

from aspicioqda.app import commands
from aspicioqda.app import retrieval as retrieval_module
from aspicioqda.app.attributes import create_attribute, set_document_attributes
from aspicioqda.app.groups import create_document_group, set_group_members
from aspicioqda.app.retrieval import RetrievalFilterOptions
from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.domain.attribute_values import AttributeType
from aspicioqda.domain.document_filter import AttributeCondition, DocumentFilter
from aspicioqda.domain.ids import AttributeId, CodeId, DocumentGroupId, DocumentId, QuotationId, new_id
from aspicioqda.domain.retrieval_filter import EMPTY_RETRIEVAL_FILTER, RetrievalFilter
from aspicioqda.ui import messages
from aspicioqda.ui.filter_dialog import ElidedLabel, RetrievalFilterDialog
from aspicioqda.ui.main_window import CHANGES, HIGHLIGHT_SELECTED, ID_ROLE, MainWindow, QtPrompts
from aspicioqda.ui.worker import ApplyCode, ErrorInfo, Reply

type Wait = Callable[[Callable[[], bool]], None]

ASTRAL = chr(0x1F600)
ACUTE = chr(0x301)
DOT = chr(0xB7)
O = chr(0xF3)  # noqa: E741 - the letter o with an acute accent ("subcodigos")
E = chr(0xE9)  # the letter e with an acute accent
TEXT_UNO = f"Uno {ASTRAL} dos\ncafe{ACUTE} tres cuatro\nsiete ocho nueve\n"
TEXT_DOS = "dos uno tres cuatro cinco seis\n"
TEXT_TRES = f"tres {E}poca cuatro cinco\nseis siete\n"
UNKNOWN_ERROR = ErrorInfo("internal", "UNEXPECTED", "X")


def u16(text: str, cp: int) -> int:
    return len(text[:cp].encode("utf-16-le")) // 2


@dataclasses.dataclass
class Info:
    path: Path
    docs: dict[str, DocumentId]
    groups: dict[str, DocumentGroupId]
    sector: AttributeId
    codes: dict[str, CodeId]
    q: dict[str, QuotationId]
    spans: dict[str, tuple[str, int, int]]


def build(folder: Path) -> Info:
    """Documents Uno, Dos, Tres; groups Norte (Uno, Dos), Sur (Dos, Tres), Vacio (nobody); attribute Sector (Salud in
    Uno and Dos, Educacion in Tres); codes Raiz > Hijo, and Solo. Raiz: a, c, e directly; b, d, f only through Hijo; c
    has both codes, so it matches twice."""
    path = folder / "estudio.aspicio"
    created = ProjectSession.create(path, project_name="Proyecto sint" + E + "tico", author_name="Autora")
    assert isinstance(created, SessionOpened)
    session = created.session
    try:
        texts = {"Uno": TEXT_UNO, "Dos": TEXT_DOS, "Tres": TEXT_TRES}
        docs: dict[str, DocumentId] = {}
        for name, text in texts.items():
            source = folder / f"{name}.txt"
            source.write_bytes(text.encode())
            docs[name] = commands.import_text_document(session, source, name=name).document_id
        groups = {name: create_document_group(session, name) for name in ("Norte", "Sur", "Vacio")}
        set_group_members(session, groups["Norte"], expected_members=(), members=[docs["Uno"], docs["Dos"]])
        set_group_members(session, groups["Sur"], expected_members=(), members=[docs["Dos"], docs["Tres"]])
        sector = create_attribute(session, "Sector", AttributeType.TEXT)
        set_document_attributes(session, docs["Uno"], expected_values={}, changes={sector: "Salud"})
        set_document_attributes(session, docs["Dos"], expected_values={}, changes={sector: "Salud"})
        set_document_attributes(session, docs["Tres"], expected_values={}, changes={sector: "Educaci" + O + "n"})
        codes: dict[str, CodeId] = {}
        codes["Raiz"] = commands.create_code(session, "Raiz")
        codes["Hijo"] = commands.create_code(session, "Hijo", parent_id=codes["Raiz"])
        codes["Solo"] = commands.create_code(session, "Solo")
        astral = TEXT_UNO.index(ASTRAL)
        cafe = TEXT_UNO.index("cafe")
        spans = {
            "a": ("Uno", astral, astral + 1),  # the astral character: two UTF-16 units, one code point
            "b": ("Uno", cafe, cafe + 5),  # a base letter and a combining accent
            "g": ("Uno", TEXT_UNO.index("siete"), TEXT_UNO.index("siete") + 5),  # never coded until a test codes it
            "c": ("Dos", 0, 3),
            "d": ("Dos", TEXT_DOS.index("tres"), TEXT_DOS.index("tres") + 4),
            "e": ("Tres", 0, 4),
            "f": ("Tres", TEXT_TRES.index(E), TEXT_TRES.index(E) + 5),
        }
        q = {
            name: commands.create_quotation(session, docs[document], start, end).quotation_id
            for name, (document, start, end) in spans.items()
        }
        for name, names in {
            "a": ("Raiz",),
            "b": ("Hijo",),
            "c": ("Raiz", "Hijo"),
            "d": ("Hijo",),
            "e": ("Raiz",),
            "f": ("Hijo",),
        }.items():
            for code in names:
                commands.apply_code(session, q[name], codes[code])
        return Info(path, docs, groups, sector, codes, q, spans)
    finally:
        session.close()


@pytest.fixture
def info(tmp_path: Path) -> Info:
    return build(tmp_path)


def state_of(window: MainWindow) -> str:
    return str(window._retrieval_filter_state)


def ids_of(window: MainWindow) -> list[str]:
    widget = window.coded_quotations
    return [str(widget.item(r).data(ID_ROLE)) for r in range(widget.count())]


class Env:
    def __init__(self, window: MainWindow, prompts: Any, wait: Wait, info: Info) -> None:
        self.window, self.prompts, self.wait, self.info = window, prompts, wait, info

    def settle(self) -> None:
        self.wait(lambda: self.window.idle)

    def open(self) -> None:
        self.prompts.open = self.info.path
        self.window.action_open.trigger()
        self.wait(
            lambda: self.window.idle and self.window.documents.count() == 3 and self.window.codes.code_count() == 3
        )

    def code(self, name: str) -> None:
        assert self.window.codes.select_code(self.info.codes[name])
        self.settle()

    def include(self, on: bool) -> None:
        self.window.include_subcodes.setChecked(on)
        self.settle()

    def apply(self, criteria: RetrievalFilter) -> None:
        """Through the real action and the scripted dialog."""
        self.prompts.retrieval_filter_choices.append(criteria)
        self.window.action_filter_retrieval.trigger()
        self.settle()

    def shown(self, *names: str) -> set[str]:
        return {self.info.q[n] for n in names}

    def requested(self, kind: str) -> int:
        return len({rid for rid, name, state in self.window.request_log if name == kind and state == "queued"})

    def counts(self) -> str:
        return self.window.coded_counts.text()

    def summary(self) -> str:
        return self.window.retrieval_filter_summary.text()

    def norte(self) -> RetrievalFilter:
        return RetrievalFilter.of(documents=DocumentFilter(frozenset({self.info.groups["Norte"]})))

    def sur(self) -> RetrievalFilter:
        return RetrievalFilter.of(documents=DocumentFilter(frozenset({self.info.groups["Sur"]})))

    def only(self, *names: str) -> RetrievalFilter:
        return RetrievalFilter.of(self.info.docs[n] for n in names)

    def nobody(self) -> RetrievalFilter:
        return RetrievalFilter.of(documents=DocumentFilter(frozenset({self.info.groups["Vacio"]})))

    def unknown_group(self) -> RetrievalFilter:
        return RetrievalFilter.of(documents=DocumentFilter(frozenset({DocumentGroupId(new_id())})))

    def educacion(self) -> RetrievalFilter:
        value = "Educaci" + O + "n"
        condition = AttributeCondition(self.info.sector, frozenset({value}), False)
        return RetrievalFilter.of(documents=DocumentFilter.of([], [condition]))


@pytest.fixture
def env(window: MainWindow, prompts: Any, wait: Wait, info: Info) -> Env:
    e = Env(window, prompts, wait, info)
    e.open()
    return e


UNFILTERED_OFF = f"Citas: 3 {DOT} Codificaciones: 3"
UNFILTERED_ON = f"Citas: 6 (directas: 3; solo por subc{O}digos: 3) {DOT} Codificaciones coincidentes: 7"
NORTE_OFF = f"Citas con filtro: 2 de 3 sin filtro {DOT} Codificaciones: 2 {DOT} Documentos en el filtro: 2 de 3"
NORTE_ON = (
    f"Citas con filtro: 4 de 6 sin filtro (directas: 2; solo por subc{O}digos: 2) {DOT} "
    f"Codificaciones coincidentes: 5 {DOT} Documentos en el filtro: 2 de 3"
)
SUR_OFF = f"Citas con filtro: 2 de 3 sin filtro {DOT} Codificaciones: 2 {DOT} Documentos en el filtro: 2 de 3"
EMPTY_OFF = (
    f"Ninguna cita cumple el filtro. Citas con filtro: 0 de 3 sin filtro {DOT} Codificaciones: 0 {DOT} "
    "Documentos en el filtro: 0 de 3"
)


# --- the control and the unfiltered panel -----------------------------------------------------------------------------


def test_the_panel_offers_two_actions_in_its_own_menu_and_the_codes_toolbar_is_unchanged(env: Env) -> None:
    w = env.window
    assert w.action_filter_retrieval.text() == "Filtrar citas" + chr(0x2026)
    assert w.action_clear_retrieval_filter.text() == "Quitar filtros de citas"
    menu = w.retrieval_filter_button.menu()
    # A9.2f appended "Detalles de la recuperacion" to both menus; A9.4 appended "Exportar citas mostradas". The earlier
    # actions keep their order and position.
    assert isinstance(menu, QMenu) and menu.actions() == [
        w.action_filter_retrieval,
        w.action_clear_retrieval_filter,
        w.action_retrieval_details,
        w.action_export_retrieval,
    ]
    # A9.3c2b2 put "Ver contexto de la cita" first in the list's own menu; the three actions below keep their order.
    assert w.coded_quotations.actions() == [
        w.action_view_context,
        w.action_delete_quotation,
        w.action_filter_retrieval,
        w.action_clear_retrieval_filter,
        w.action_retrieval_details,
        w.action_export_retrieval,
    ]  # menu key
    toolbar_actions = [a for bar in w.findChildren(QToolBar) for a in bar.actions()]
    assert w.action_filter_retrieval not in toolbar_actions and w.action_clear_retrieval_filter not in toolbar_actions
    codes_bar = next(bar for bar in w.findChildren(QToolBar) if bar.windowTitle() == "C" + chr(0xF3) + "digos")
    assert [a.text() for a in codes_bar.actions()] == [
        messages.NEW_SUBCODE,
        messages.EDIT_CODE,
        messages.MOVE_CODE,
        messages.EXPORT_CODEBOOK,
    ]
    assert isinstance(w.retrieval_filter_summary, ElidedLabel)
    assert w.retrieval_filter_summary.height() == w.retrieval_filter_summary.minimumHeight()  # a fixed-height line


def test_the_actions_need_an_open_project_and_clearing_needs_an_active_filter(
    window: MainWindow, prompts: Any, wait: Wait, info: Info
) -> None:
    assert not window.action_filter_retrieval.isEnabled() and not window.retrieval_filter_button.isEnabled()
    assert not window.action_clear_retrieval_filter.isEnabled()
    window.open_retrieval_filter_dialog()  # nothing is asked while no project is open
    assert [e for e in window.request_log if e[1] == "LoadRetrievalFilterOptions"] == []
    env = Env(window, prompts, wait, info)
    env.open()
    assert window.action_filter_retrieval.isEnabled() and window.retrieval_filter_button.isEnabled()
    assert not window.action_clear_retrieval_filter.isEnabled()  # no criteria yet
    env.apply(env.norte())
    assert window.action_clear_retrieval_filter.isEnabled()
    window.action_clear_retrieval_filter.trigger()
    env.settle()
    assert not window.action_clear_retrieval_filter.isEnabled()


def test_the_unfiltered_panel_text_and_requests_are_exactly_those_of_stage_6b(env: Env) -> None:
    w = env.window
    assert env.summary() == "" and w._retrieval_filter == EMPTY_RETRIEVAL_FILTER
    env.code("Raiz")
    assert env.counts() == UNFILTERED_OFF and set(ids_of(w)) == env.shown("a", "c", "e")
    env.include(True)
    assert env.counts() == UNFILTERED_ON and set(ids_of(w)) == env.shown("a", "b", "c", "d", "e", "f")
    assert w.coded_quotations.item(0).text().count("\n") == 1  # the match description of "subcodes on", as before
    assert env.requested("LoadFilteredCodeRetrieval") == 0 and env.requested("LoadRetrievalFilterOptions") == 0
    assert env.requested("LoadCodeRetrieval") >= 2 and state_of(w) == "ready"


# --- the dialog: opening, accepting, cancelling, clearing -----------------------------------------------------------


def test_the_dialog_is_offered_one_consistent_options_dto_and_the_current_criteria(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    env.prompts.retrieval_filter_choices.append(None)
    w.action_filter_retrieval.trigger()
    env.settle()
    assert env.requested("LoadRetrievalFilterOptions") == 1
    [(options, current)] = env.prompts.retrieval_filter_offered
    assert isinstance(options, RetrievalFilterOptions) and current == EMPTY_RETRIEVAL_FILTER
    assert options.document_ids == frozenset(env.info.docs.values())
    assert options.filters.document_count == 3 and len(options.documents) == 3
    assert {g.group_id for g in options.filters.groups} == set(env.info.groups.values())
    assert [a.attribute_id for a in options.filters.attributes] == [env.info.sector]


def test_accepting_applies_the_criteria_and_shows_the_filtered_results(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    assert set(ids_of(w)) == env.shown("a", "c", "e")
    env.apply(env.norte())
    assert w._retrieval_filter == env.norte()
    assert set(ids_of(w)) == env.shown("a", "c") and env.counts() == NORTE_OFF
    assert env.summary() == "Filtro activo: grupo \u00abNorte\u00bb" and state_of(w) == "ready"
    assert env.requested("LoadFilteredCodeRetrieval") == 1
    env.apply(env.only("Dos"))  # the dialog is offered the criteria that are current now
    assert env.prompts.retrieval_filter_offered[-1][1] == env.norte()
    assert set(ids_of(w)) == env.shown("c") and env.summary() == "Filtro activo: documento \u00abDos\u00bb"
    env.apply(RetrievalFilter.of([env.info.docs["Dos"]], env.norte().documents))
    assert env.summary() == "Filtro activo: documento \u00abDos\u00bb (+1)"
    env.apply(env.educacion())
    assert env.summary() == "Filtro activo: \u00abSector\u00bb = \u00abEducaci\u00f3n\u00bb" and set(
        ids_of(w)
    ) == env.shown("e")


def test_cancelling_changes_neither_the_criteria_nor_the_panel_and_asks_nothing(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    env.apply(env.norte())
    before = (set(ids_of(w)), env.counts(), env.summary(), w.banner.text())
    submitted = env.requested("LoadFilteredCodeRetrieval")
    env.prompts.retrieval_filter_choices.append(None)
    w.action_filter_retrieval.trigger()
    env.settle()
    assert (set(ids_of(w)), env.counts(), env.summary(), w.banner.text()) == before
    assert w._retrieval_filter == env.norte() and env.requested("LoadFilteredCodeRetrieval") == submitted
    env.apply(env.norte())  # accepting the very same criteria is not a change either
    assert env.requested("LoadFilteredCodeRetrieval") == submitted


def test_clearing_restores_the_unfiltered_panel_exactly(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    unfiltered = (ids_of(w), env.counts(), env.summary())
    env.apply(env.norte())
    assert (ids_of(w), env.counts()) != unfiltered[:2]
    w.action_clear_retrieval_filter.trigger()
    env.settle()
    assert (ids_of(w), env.counts(), env.summary()) == unfiltered
    assert w._retrieval_filter == EMPTY_RETRIEVAL_FILTER and state_of(w) == "ready"
    assert env.requested("LoadCodeRetrieval") == 2  # the second one answered the clearing
    w.clear_retrieval_filter()  # nothing to clear: nothing requested
    assert env.requested("LoadCodeRetrieval") == 2


# --- independence from the navigator ----------------------------------------------------------------------------------


def test_the_retrieval_filter_and_the_navigator_filter_never_touch_each_other(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    navigator = DocumentFilter(frozenset({env.info.groups["Sur"]}))
    env.prompts.filter_choices.append(navigator)
    w.action_filter_documents.trigger()
    env.settle()
    assert w._filter == navigator
    assert w._retrieval_filter == EMPTY_RETRIEVAL_FILTER and env.summary() == ""  # nothing copied to the panel
    assert set(ids_of(w)) == env.shown("a", "c", "e") and env.counts() == UNFILTERED_OFF
    env.apply(env.norte())
    assert w._filter == navigator  # the retrieval dialog left the navigator criteria alone
    assert w.filter_summary.text() != "" and env.summary() == "Filtro activo: grupo \u00abNorte\u00bb"
    assert env.prompts.retrieval_filter_offered[-1][1] == EMPTY_RETRIEVAL_FILTER  # not pre-filled from the navigator
    visible = [w.documents.item(r).text() for r in range(w.documents.count()) if not w.documents.isRowHidden(r)]
    assert visible == ["Dos", "Tres"]  # the navigator still shows Sur; the panel shows Norte's quotations
    assert set(ids_of(w)) == env.shown("a", "c")
    w.clear_filters()  # the navigator's own clear action
    env.settle()
    assert w._filter.is_empty and w._retrieval_filter == env.norte() and set(ids_of(w)) == env.shown("a", "c")
    w.clear_retrieval_filter()
    env.settle()
    assert w._retrieval_filter.is_empty and w._filter.is_empty


def test_the_real_prompt_hands_the_options_and_the_current_criteria_to_the_dialog_and_returns_its_answer(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``QtPrompts`` (the production prompt) builds ``RetrievalFilterDialog`` and returns its filter on **Aplicar**,
    ``None`` on **Cancelar**; the modal loop is replaced by the dialog's accepted or rejected result."""
    env.prompts.retrieval_filter_choices.append(None)
    env.window.action_filter_retrieval.trigger()
    env.settle()
    [(options, _current)] = env.prompts.retrieval_filter_offered
    built: list[RetrievalFilterDialog] = []

    def accept(dialog: RetrievalFilterDialog) -> QDialog.DialogCode:
        built.append(dialog)
        for item, data in dialog._choices():
            if data == ("group", env.info.groups["Norte"]):
                item.setCheckState(0, Qt.CheckState.Checked)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(RetrievalFilterDialog, "exec", accept)
    chosen = QtPrompts().choose_retrieval_filter(env.window, options, EMPTY_RETRIEVAL_FILTER)
    assert chosen == env.norte() and len(built) == 1 and built[0].retrieval_options is options
    monkeypatch.setattr(RetrievalFilterDialog, "exec", lambda dialog: QDialog.DialogCode.Rejected)
    assert QtPrompts().choose_retrieval_filter(env.window, options, env.norte()) is None


# --- session state --------------------------------------------------------------------------------------------------


def test_the_criteria_survive_a_change_of_the_selected_code_and_of_the_toggle(env: Env) -> None:
    w = env.window
    env.apply(env.norte())  # no code is selected: nothing is retrieved yet
    assert ids_of(w) == [] and env.counts() == "" and env.requested("LoadFilteredCodeRetrieval") == 0
    env.code("Raiz")
    assert set(ids_of(w)) == env.shown("a", "c") and env.counts() == NORTE_OFF
    env.code("Solo")
    assert (
        w._retrieval_filter == env.norte()
        and ids_of(w) == []
        and env.summary() == "Filtro activo: grupo \u00abNorte\u00bb"
    )
    assert env.counts().startswith(messages.RETRIEVAL_FILTER_NO_MATCH)
    env.code("Raiz")
    env.include(True)
    assert set(ids_of(w)) == env.shown("a", "b", "c", "d") and env.counts() == NORTE_ON
    env.include(False)
    assert env.counts() == NORTE_OFF and w._retrieval_filter == env.norte()


def test_closing_the_project_resets_the_criteria_and_a_new_project_starts_unfiltered(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    env.apply(env.norte())
    w.action_close.trigger()
    env.settle()
    assert w._retrieval_filter == EMPTY_RETRIEVAL_FILTER and env.summary() == "" and env.counts() == ""
    assert not w.action_clear_retrieval_filter.isEnabled() and not w.action_filter_retrieval.isEnabled()
    assert ids_of(w) == [] and state_of(w) == "ready"
    filtered = env.requested("LoadFilteredCodeRetrieval")
    env.open()
    assert w._retrieval_filter == EMPTY_RETRIEVAL_FILTER and env.summary() == ""
    env.code("Raiz")
    assert env.counts() == UNFILTERED_OFF and env.requested("LoadFilteredCodeRetrieval") == filtered


def test_the_criteria_are_never_stored(env: Env, info: Info) -> None:
    """Applying and clearing a filter is a pure read: only read requests are submitted and the project file keeps its
    exact bytes (the criteria are not in SQLite, in a side file or in any setting)."""
    env.code("Raiz")
    before, logged = info.path.read_bytes(), len(env.window.request_log)
    env.apply(env.norte())
    env.apply(env.only("Dos"))
    env.window.clear_retrieval_filter()
    env.settle()
    kinds = {name for _rid, name, _state in env.window.request_log[logged:]}
    assert kinds <= {"LoadRetrievalFilterOptions", "LoadFilteredCodeRetrieval", "LoadCodeRetrieval"}, kinds
    assert not kinds & {change.__name__ for change in CHANGES}
    assert info.path.read_bytes() == before
    env.window.action_close.trigger()
    env.settle()
    env.open()  # a new session of the same project starts unfiltered
    assert env.window._retrieval_filter.is_empty


# --- presentation and count semantics ---------------------------------------------------------------------------------


def test_the_filtered_counts_are_the_results_own_and_name_every_figure(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    env.apply(env.sur())
    assert set(ids_of(w)) == env.shown("c", "e") and env.counts() == SUR_OFF
    env.include(True)
    assert set(ids_of(w)) == env.shown("c", "d", "e", "f")
    assert env.counts() == (
        f"Citas con filtro: 4 de 6 sin filtro (directas: 2; solo por subc{O}digos: 2) {DOT} "
        f"Codificaciones coincidentes: 5 {DOT} Documentos en el filtro: 2 de 3"
    )
    env.apply(env.educacion())  # Tres only: e directly, f through Hijo
    assert set(ids_of(w)) == env.shown("e", "f")
    assert env.counts() == (
        f"Citas con filtro: 2 de 6 sin filtro (directas: 1; solo por subc{O}digos: 1) {DOT} "
        f"Codificaciones coincidentes: 2 {DOT} Documentos en el filtro: 1 de 3"
    )
    # the figures are the DTO's: the row count is never what is displayed as the filtered total
    assert w.coded_quotations.count() == 2 and "2 de 6" in env.counts()


def test_a_valid_filter_without_results_is_an_empty_state_not_an_error(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    banner = (w.banner_kind, w.banner.text())
    env.apply(env.nobody())
    assert ids_of(w) == [] and env.counts() == EMPTY_OFF and state_of(w) == "ready"
    assert (w.banner_kind, w.banner.text()) == banner  # no error banner for a valid empty result
    assert env.summary() == "Filtro activo: grupo \u00abVacio\u00bb"
    env.apply(env.only("Dos"))
    env.code("Solo")  # a code with no codings at all: also empty and valid
    assert ids_of(w) == [] and "Documentos en el filtro: 1 de 3" in env.counts()


def test_a_failed_filtered_retrieval_clears_the_list_says_so_and_never_falls_back_to_unfiltered(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    assert len(ids_of(w)) == 3
    unfiltered_requests = env.requested("LoadCodeRetrieval")
    gone = env.unknown_group()
    env.apply(gone)  # a group that does not exist: REFERENCE_NOT_FOUND, not pruned, not ignored
    assert ids_of(w) == [] and env.counts() == "" and w.coded_quotations.count() == 0
    assert state_of(w) == "failed" and w._retrieval_filter == gone
    assert w.banner_kind == "refusal" and w.banner.text().endswith(messages.RETRIEVAL_FILTER_FAILED)
    assert env.summary() == messages.RETRIEVAL_FILTER_FAILED_SHORT
    assert w.retrieval_filter_summary.toolTip() == messages.RETRIEVAL_FILTER_FAILED
    assert env.requested("LoadCodeRetrieval") == unfiltered_requests  # no unfiltered request was made instead
    assert w.action_clear_retrieval_filter.isEnabled()
    w.clear_retrieval_filter()
    env.settle()
    assert state_of(w) == "ready" and len(ids_of(w)) == 3 and env.counts() == UNFILTERED_OFF
    assert env.summary() == ""


def test_a_failed_filter_retries_on_the_next_selection_or_the_same_choice(env: Env) -> None:
    w = env.window
    env.apply(env.unknown_group())
    env.code("Raiz")
    assert ids_of(w) == [] and state_of(w) == "failed"  # still fails closed for another code
    env.apply(env.norte())
    assert set(ids_of(w)) == env.shown("a", "c") and state_of(w) == "ready"


def test_the_summary_is_elided_never_widens_the_window_and_keeps_the_whole_sentence(
    env: Env, qapp: QApplication
) -> None:
    w = env.window
    w.resize(900, 500)
    w.show()
    pump(qapp, lambda: w.isVisible())
    env.code("Raiz")
    env.apply(RetrievalFilter.of(env.info.docs.values(), env.norte().documents))
    before = hint_set(w), size_of(w)  # the counts text is the same from here on: only the summary changes
    label = w.retrieval_filter_summary
    assert label.text() == "Filtro activo: documento \u00abDos\u00bb (+3)"
    assert label.accessibleName() == "Filtro de citas activo: 3 documentos, 1 grupo"
    assert (
        "Documentos: \u00abDos\u00bb o \u00abTres\u00bb o \u00abUno\u00bb"
        in label.accessibleDescription()
        == label.toolTip()
    )
    label.set_content("x" * 400, "", "Filtro de citas activo: " + "grupo muy largo; " * 60)
    QApplication.processEvents()
    assert label.shown_text() != label.text() and label.height() == label.minimumHeight() == label.maximumHeight()
    assert (hint_set(w), size_of(w)) == before


# --- navigation -------------------------------------------------------------------------------------------------------


def emphasized(window: MainWindow) -> list[tuple[int, int]]:
    return [
        (s.cursor.selectionStart(), s.cursor.selectionEnd())
        for s in window.text_view.extraSelections()
        if s.format.background().color() == HIGHLIGHT_SELECTED
    ]


def test_a_returned_quotation_navigates_to_its_exact_stored_range(env: Env) -> None:
    w = env.window
    w.resize(900, 400)
    w.show()
    env.code("Raiz")
    env.apply(env.norte())
    env.include(True)
    target = env.info.q["a"]  # the astral character: one code point, two UTF-16 units
    assert target in ids_of(w)
    assert env.info.q["e"] not in ids_of(w)  # a quotation of a document outside the filter is not offered
    w.coded_quotations.itemActivated.emit(w.coded_quotations.item(ids_of(w).index(target)))
    env.wait(lambda: w.idle and w._binding is not None and w._binding.document_id == env.info.docs["Uno"])
    _name, start, end = env.info.spans["a"]
    assert w.text_view.toPlainText() == TEXT_UNO
    assert emphasized(w) == [(u16(TEXT_UNO, start), u16(TEXT_UNO, end))] == [(4, 6)]
    view = w._coded[target]
    assert (view.start, view.end, view.text_snapshot) == (start, end, ASTRAL)  # as stored
    assert set(ids_of(w)) == env.shown("a", "b", "c", "d")  # navigating leaves the filtered list as it was
    # the same through the action, for a quotation of the other document
    w.coded_quotations.setCurrentRow(ids_of(w).index(env.info.q["c"]))
    w.go_to_coded_quotation()
    env.wait(lambda: w.idle and w._binding is not None and w._binding.document_id == env.info.docs["Dos"])
    assert emphasized(w) == [(0, 3)]


# --- request freshness: the options -----------------------------------------------------------------------------------


def test_only_the_newest_options_reply_opens_the_dialog(env: Env) -> None:
    w = env.window
    with Held(w) as held:
        env.prompts.retrieval_filter_choices.extend([None, None])
        w.open_retrieval_filter_dialog()
        w.open_retrieval_filter_dialog()
        env.wait(lambda: len(held.of("LoadRetrievalFilterOptions")) == 2)
        older, newer = held.of("LoadRetrievalFilterOptions")
        w._on_reply(older)  # an older success arrives after the newer request was made
        assert env.prompts.retrieval_filter_offered == []
        w._on_reply(newer)
        assert len(env.prompts.retrieval_filter_offered) == 1
    last: dict[int, str] = {}
    for request_id, name, state in w.request_log:
        if name == "LoadRetrievalFilterOptions":
            last[request_id] = state
    assert [last[i] for i in sorted(last)] == ["discarded", "completed"]  # the older reply was never applied


def test_an_old_options_error_never_shows_after_a_newer_request_and_a_newer_error_does(env: Env) -> None:
    w = env.window
    with Held(w) as held:
        w.open_retrieval_filter_dialog()
        w.open_retrieval_filter_dialog()
        env.wait(lambda: len(held.of("LoadRetrievalFilterOptions")) == 2)
        older, newer = held.of("LoadRetrievalFilterOptions")
        banner = (w.banner_kind, w.banner.text())
        w._on_reply(Reply(older.request_id, older.request, None, UNKNOWN_ERROR))
        assert (w.banner_kind, w.banner.text()) == banner  # obsolete: nothing shown
        w._on_reply(Reply(newer.request_id, newer.request, None, UNKNOWN_ERROR))
        assert w.banner_kind == "error"
    assert env.prompts.retrieval_filter_offered == [] and w._retrieval_filter == EMPTY_RETRIEVAL_FILTER


@pytest.mark.parametrize("closure_first", [False, True])
def test_an_options_reply_for_a_closed_project_opens_nothing(env: Env, closure_first: bool) -> None:
    w = env.window
    with Held(w) as held:
        w.open_retrieval_filter_dialog()
        w.action_close.trigger()
        env.wait(lambda: len(held.of("LoadRetrievalFilterOptions")) == 1 and len(held.of("CloseProject")) == 1)
        options, closed = held.of("LoadRetrievalFilterOptions")[0], held.of("CloseProject")[0]
        for reply in (closed, options) if closure_first else (options, closed):
            w._on_reply(reply)
            assert env.prompts.retrieval_filter_offered == []
    env.settle()
    assert not w._project_open and w._retrieval_filter == EMPTY_RETRIEVAL_FILTER
    env.open()  # nor does it open anything in the project opened afterwards
    assert env.prompts.retrieval_filter_offered == []


def test_a_stale_options_reply_never_overwrites_the_current_criteria_and_the_dialog_gets_the_current_ones(
    env: Env,
) -> None:
    w = env.window
    env.code("Raiz")
    env.apply(env.norte())
    with Held(w) as held:
        w.open_retrieval_filter_dialog()  # asked while Norte is active ...
        env.wait(lambda: len(held.of("LoadRetrievalFilterOptions")) == 1)
        w._apply_retrieval_filter(env.sur())  # ... and the criteria change before the reply arrives
        env.prompts.retrieval_filter_choices.append(None)
        w._on_reply(held.of("LoadRetrievalFilterOptions")[0])
    assert env.prompts.retrieval_filter_offered[-1][1] == env.sur()  # the criteria of now, not of the request
    assert w._retrieval_filter == env.sur()  # the options reply changed nothing by itself
    env.settle()
    assert set(ids_of(w)) == env.shown("c", "e")


# --- request freshness: the retrieval (checked after every delivered reply) -----------------------------------------

RETRIEVALS = ("LoadCodeRetrieval", "LoadFilteredCodeRetrieval")


@dataclasses.dataclass(frozen=True)
class Shown:
    code: str | None
    include: bool
    criteria: RetrievalFilter
    state: str
    ids: tuple[str, ...]
    rows: tuple[str, ...]
    counts: str
    banner: tuple[str, str]
    selected: str | None
    summary: str


def shown_state(window: MainWindow) -> Shown:
    widget = window.coded_quotations
    return Shown(
        window.codes.current_code_id(),
        window.include_subcodes.isChecked(),
        window._retrieval_filter,
        state_of(window),
        tuple(str(widget.item(r).data(ID_ROLE)) for r in range(widget.count())),
        tuple(widget.item(r).text() for r in range(widget.count())),
        window.coded_counts.text(),
        (window.banner_kind, window.banner.text()),
        window._selected_id(widget),
        window.retrieval_filter_summary.text(),
    )


class Trace:
    """Records every retrieval submission and, for every reply the test delivers, the panel before and after it."""

    def __init__(self, window: MainWindow) -> None:
        self.window = window
        self.events: list[tuple[str, int, str]] = []
        self.changes: dict[int, tuple[Shown, Shown]] = {}
        real_submit = window._submit

        def submit(request: Any, on_success: Any, on_error: Any = None) -> int | None:
            request_id = real_submit(request, on_success, on_error)
            if request_id is not None:
                self.events.append(("submit", request_id, type(request).__name__))
            return request_id

        window._submit = submit  # type: ignore[method-assign]
        self.last = shown_state(window)

    def watch(self) -> None:
        """Observe the window's own deliveries (this listens after the window's slot): the state each single reply
        leaves behind is compared with the state the previous one left."""
        self.last = shown_state(self.window)
        self.window.worker.replied.connect(self._delivered)

    def mark(self) -> None:
        """The state the panel is in when delivery starts (after the test's own actions)."""
        self.last = shown_state(self.window)

    def _delivered(self, reply: object) -> None:
        assert isinstance(reply, Reply)
        after = shown_state(self.window)
        self.events.append(("deliver", reply.request_id, type(reply.request).__name__))
        self.changes[reply.request_id] = (self.last, after)
        self.last = after

    def deliver(self, reply: Reply) -> tuple[Shown, Shown]:
        before = shown_state(self.window)
        self.window._on_reply(reply)
        after = shown_state(self.window)
        self.events.append(("deliver", reply.request_id, type(reply.request).__name__))
        self.changes[reply.request_id] = (before, after)
        return before, after

    def submitted(self) -> list[int]:
        return [r for w, r, k in self.events if w == "submit" and k in RETRIEVALS]

    def violations(self) -> list[tuple[int, Shown, Shown]]:
        """Delivered retrieval replies that changed the panel although a newer retrieval (or a closure) was already
        submitted."""
        found = []
        for index, (what, request_id, kind) in enumerate(self.events):
            if what != "deliver" or kind not in RETRIEVALS:
                continue
            earlier = self.events[:index]
            newer = any(w == "submit" and k in RETRIEVALS and r > request_id for w, r, k in earlier)
            closing = any(w == "submit" and k == "CloseProject" for w, _r, k in earlier)
            before, after = self.changes[request_id]
            if (newer or closing) and before != after:
                found.append((request_id, before, after))
        return found


ORDERS = {
    "oldest first": lambda replies: list(replies),
    "newest first": lambda replies: list(reversed(replies)),
    "middle last": lambda replies: [replies[0], *replies[2:], replies[1]] if len(replies) > 2 else list(replies),
}


def collect(env: Env, held: Held, count: int) -> list[Reply]:
    env.wait(lambda: len(held.of("LoadCodeRetrieval")) + len(held.of("LoadFilteredCodeRetrieval")) == count)
    replies = [r for r in held.replies if type(r.request).__name__ in RETRIEVALS]
    return sorted(replies, key=lambda r: r.request_id)


@pytest.mark.parametrize("order", ORDERS)
def test_filtered_code_a_b_a_never_lets_an_older_reply_change_the_panel(env: Env, order: str) -> None:
    w = env.window
    env.apply(env.norte())
    trace = Trace(w)
    with Held(w) as held:
        for name in ("Raiz", "Solo", "Raiz"):
            assert w.codes.select_code(env.info.codes[name])
        replies = collect(env, held, 3)
        assert [type(r.request).__name__ for r in replies] == ["LoadFilteredCodeRetrieval"] * 3
        assert [r.request.code_id for r in replies] == [env.info.codes[n] for n in ("Raiz", "Solo", "Raiz")]  # type: ignore[union-attr]
        for reply in ORDERS[order](replies):
            trace.deliver(reply)
    assert trace.violations() == []
    assert w.codes.current_code_id() == env.info.codes["Raiz"]
    assert set(ids_of(w)) == env.shown("a", "c") and env.counts() == NORTE_OFF
    states = [s for _i, n, s in w.request_log if n == "LoadFilteredCodeRetrieval"]
    assert states.count("discarded") == 2  # the two obsolete replies were recorded as discarded, not applied


@pytest.mark.parametrize("order", ORDERS)
def test_filter_a_b_a_never_lets_an_older_reply_change_the_panel(env: Env, order: str) -> None:
    w = env.window
    env.code("Raiz")
    trace = Trace(w)
    with Held(w) as held:
        for criteria in (env.norte(), env.sur(), env.norte()):
            w._apply_retrieval_filter(criteria)
        replies = collect(env, held, 3)
        assert [r.request.criteria for r in replies] == [env.norte(), env.sur(), env.norte()]  # type: ignore[union-attr]
        for reply in ORDERS[order](replies):
            trace.deliver(reply)
    assert trace.violations() == []
    assert w._retrieval_filter == env.norte() and set(ids_of(w)) == env.shown("a", "c")
    assert env.counts() == NORTE_OFF and env.summary() == "Filtro activo: 1 grupo"


@pytest.mark.parametrize("order", ORDERS)
def test_toggle_off_on_off_with_a_filter_never_lets_an_older_reply_change_the_panel(env: Env, order: str) -> None:
    w = env.window
    env.code("Raiz")
    env.apply(env.norte())
    trace = Trace(w)
    with Held(w) as held:
        w.include_subcodes.setChecked(True)
        w.include_subcodes.setChecked(False)
        w.include_subcodes.setChecked(True)
        w.include_subcodes.setChecked(False)
        replies = collect(env, held, 4)
        assert [r.request.include_subcodes for r in replies] == [True, False, True, False]  # type: ignore[union-attr]
        for reply in ORDERS[order](replies):
            trace.deliver(reply)
    assert trace.violations() == []
    assert not w.include_subcodes.isChecked() and set(ids_of(w)) == env.shown("a", "c")
    assert env.counts() == NORTE_OFF


@pytest.mark.parametrize("order", ORDERS)
def test_filtered_unfiltered_filtered_never_lets_an_older_reply_change_the_panel(env: Env, order: str) -> None:
    w = env.window
    env.code("Raiz")
    trace = Trace(w)
    with Held(w) as held:
        w._apply_retrieval_filter(env.norte())  # R1 filtered (Norte)
        w.clear_retrieval_filter()  # R2 unfiltered
        w._apply_retrieval_filter(env.norte())  # R3 filtered with the very same criteria as R1
        replies = collect(env, held, 3)
        assert [type(r.request).__name__ for r in replies] == [
            "LoadFilteredCodeRetrieval",
            "LoadCodeRetrieval",
            "LoadFilteredCodeRetrieval",
        ]
        for reply in ORDERS[order](replies):
            trace.deliver(reply)
    assert trace.violations() == []
    assert w._retrieval_filter == env.norte() and set(ids_of(w)) == env.shown("a", "c")
    assert env.counts() == NORTE_OFF


@pytest.mark.parametrize("order", ORDERS)
def test_a_repeated_request_with_identical_criteria_applies_only_the_newest_reply(env: Env, order: str) -> None:
    w = env.window
    env.code("Raiz")
    env.apply(env.norte())
    trace = Trace(w)
    with Held(w) as held:
        for _ in range(3):
            w._reload_coded(env.info.codes["Raiz"])
        replies = collect(env, held, 3)
        assert len({r.request for r in replies}) == 1  # three equal requests
        for reply in ORDERS[order](replies):
            trace.deliver(reply)
    assert trace.violations() == []
    assert set(ids_of(w)) == env.shown("a", "c") and env.counts() == NORTE_OFF
    applied = [i for i, change in trace.changes.items() if change[0] != change[1]]
    assert applied == [replies[-1].request_id]  # only the newest reply changed what is shown


class Computed:
    """Wraps the worker's filtered retrieval: the first call computes at once (its reply reflects the data of that
    moment) and sets ``computed``."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.computed = threading.Event()
        self.calls = 0
        real = retrieval_module.retrieve_filtered

        def wrapper(session: Any, code_id: Any, include: bool, criteria: Any) -> Any:
            self.calls += 1
            first = self.calls == 1
            try:
                return real(session, code_id, include, criteria)
            finally:
                if first:
                    self.computed.set()

        monkeypatch.setattr("aspicioqda.ui.worker.retrieve_filtered", wrapper)


def test_a_coding_change_then_a_refresh_never_lets_the_older_reply_change_the_panel(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    w, q, c = env.window, env.info.q, env.info.codes
    env.code("Raiz")
    env.apply(env.norte())
    computed, trace = Computed(monkeypatch), Trace(w)
    trace.watch()  # the event loop delivers every reply from here on, one by one, in worker order
    w._reload_coded(c["Raiz"])  # R1: computed before the change, its reply waits in the window's queue
    assert computed.computed.wait(30)
    w._submit(ApplyCode(q["g"], c["Raiz"]), lambda _value: w._code_applied(env.info.docs["Uno"], q["g"]))  # the change
    w._reload_coded(c["Raiz"])  # R2: the same code, toggle and criteria, submitted after the change
    trace.mark()  # the panel as the test's own actions left it; no reply has been delivered yet
    env.wait(lambda: w.idle)
    assert trace.violations() == []
    assert len(trace.submitted()) >= 3  # R1, R2 and the refresh the change itself asked for
    first = trace.submitted()[0]
    assert trace.changes[first][0] == trace.changes[first][1]  # R1's reply (old data) changed nothing
    assert set(ids_of(w)) == env.shown("a", "c", "g")  # the data after the change
    assert env.counts() == (
        f"Citas con filtro: 3 de 4 sin filtro {DOT} Codificaciones: 3 {DOT} Documentos en el filtro: 2 de 3"
    )
    assert state_of(w) == "ready"


@pytest.mark.parametrize("closure_first", [False, True])
def test_closing_the_project_with_a_filtered_reply_pending_applies_nothing(env: Env, closure_first: bool) -> None:
    w = env.window
    env.code("Raiz")
    env.apply(env.norte())
    trace = Trace(w)
    with Held(w) as held:
        w._reload_coded(env.info.codes["Raiz"])
        w.action_close.trigger()  # a new project generation starts here
        env.wait(lambda: len(held.of("LoadFilteredCodeRetrieval")) == 1 and len(held.of("CloseProject")) == 1)
        pending, closed = held.of("LoadFilteredCodeRetrieval")[0], held.of("CloseProject")[0]
        for reply in (closed, pending) if closure_first else (pending, closed):
            trace.deliver(reply)
    env.settle()
    assert trace.violations() == []
    assert not w._project_open and ids_of(w) == [] and env.counts() == "" and env.summary() == ""
    assert w._retrieval_filter == EMPTY_RETRIEVAL_FILTER
    assert [s for _i, n, s in w.request_log if n == "LoadFilteredCodeRetrieval"][-1] == "discarded"
    env.open()  # reopening shows nothing left over from the old reply
    assert ids_of(w) == [] and env.counts() == "" and w._retrieval_filter.is_empty


def test_a_delayed_stale_error_after_a_newer_success_changes_nothing(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    trace = Trace(w)
    with Held(w) as held:
        w._apply_retrieval_filter(env.norte())
        w._apply_retrieval_filter(env.sur())
        replies = collect(env, held, 2)
        old, new = replies
        trace.deliver(new)
        before = shown_state(w)
        assert set(ids_of(w)) == env.shown("c", "e") and before.state == "ready"
        trace.deliver(Reply(old.request_id, old.request, None, UNKNOWN_ERROR))  # a late, obsolete error
        assert shown_state(w) == before  # no cleared list, no error banner, no failed state
    assert trace.violations() == []
    assert [s for _i, n, s in w.request_log if n == "LoadFilteredCodeRetrieval"][-1] == "discarded"


def test_a_delayed_stale_success_after_a_newer_error_changes_nothing(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    trace = Trace(w)
    with Held(w) as held:
        w._apply_retrieval_filter(env.norte())
        w._apply_retrieval_filter(env.sur())
        old, new = collect(env, held, 2)
        trace.deliver(Reply(new.request_id, new.request, None, UNKNOWN_ERROR))  # the newest request failed
        failed = shown_state(w)
        assert failed.ids == () and failed.state == "failed" and failed.banner[0] == "error"
        trace.deliver(old)  # the obsolete success must not bring results back under an active, failed filter
        assert shown_state(w) == failed
    assert trace.violations() == []
    assert w._retrieval_filter == env.sur() and ids_of(w) == [] and state_of(w) == "failed"


def test_a_stale_unfiltered_reply_never_shows_under_an_active_filter(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    trace = Trace(w)
    with Held(w) as held:
        w._reload_coded(env.info.codes["Raiz"])  # R1: unfiltered
        w._apply_retrieval_filter(env.norte())  # R2: filtered
        old, new = collect(env, held, 2)
        assert type(old.request).__name__ == "LoadCodeRetrieval"
        trace.deliver(old)  # the unfiltered answer arrives first
        assert ids_of(w) == [] and state_of(w) == "pending"
        trace.deliver(new)
    assert trace.violations() == []
    assert set(ids_of(w)) == env.shown("a", "c") and env.counts() == NORTE_OFF


def test_a_pending_filtered_retrieval_says_it_is_updating(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    with Held(w) as held:
        w._apply_retrieval_filter(env.norte())
        assert env.summary() == messages.RETRIEVAL_FILTER_UPDATING and state_of(w) == "pending"
        assert ids_of(w) == [] and env.counts() == ""  # nothing of the old criteria stays on screen
        (reply,) = collect(env, held, 1)
        w._on_reply(reply)
    assert env.summary() == "Filtro activo: 1 grupo"


def test_a_failed_options_request_leaves_the_criteria_and_the_panel_alone(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = env.window
    env.code("Raiz")
    env.apply(env.norte())
    shown, offered = shown_state(w), len(env.prompts.retrieval_filter_offered)

    def broken(session: Any) -> Any:
        raise RuntimeError("synthetic failure")

    monkeypatch.setattr("aspicioqda.ui.worker.retrieval_filter_options", broken)
    w.action_filter_retrieval.trigger()
    env.settle()
    assert w._retrieval_filter == env.norte() and len(env.prompts.retrieval_filter_offered) == offered
    after = shown_state(w)
    assert dataclasses.replace(after, banner=shown.banner) == shown and after.banner[0] == "error"


# --- geometry ---------------------------------------------------------------------------------------------------------


def retrieval_row_widgets(window: MainWindow) -> list[QWidget]:
    right = window.coded_quotations.parentWidget()
    assert right is not None
    title = [w for w in right.findChildren(ElidedLabel) if w is not window.retrieval_filter_summary]
    assert len(title) == 1
    return [title[0], window.retrieval_filter_summary, window.retrieval_filter_button]


@pytest.mark.parametrize("size", SIZES)
def test_the_retrieval_heading_adds_no_minimum_or_preferred_width_and_no_height(
    window: MainWindow, qapp: QApplication, size: tuple[int, int]
) -> None:
    """The row asks for no width at all (the panel's preferred width decides the splitter's first sizes; a regression
    that made the right column 76 px wider and the text viewport narrower was caught only by this check) and is no
    taller than the plain title label it replaced."""
    window.resize(*size)
    window.show()
    window.show_retrieval_tab()
    pump(qapp, lambda: window.isVisible())
    right = window.codes.parentWidget()
    retrieval = window.coded_quotations.parentWidget()
    assert right is not None and retrieval is not None
    splitter = window.centralWidget().findChildren(QSplitter)[1]  # type: ignore[union-attr]
    with_row, preferred, sizes = hint_set(window), retrieval.sizeHint().width(), splitter.sizes()
    for widget in retrieval_row_widgets(window):
        widget.hide()
    without_row, without_preferred = hint_set(window), retrieval.sizeHint().width()
    for widget in retrieval_row_widgets(window):
        widget.show()
    assert hint_set(window) == with_row and splitter.sizes() == sizes
    for name in ("window", "central", "outer splitter", "inner splitter", "navigator", "right column"):
        assert with_row[name][0] == without_row[name][0], (name, with_row[name], without_row[name])  # widths
    assert preferred == without_preferred  # not one pixel of extra preferred width either
    heading = window.retrieval_filter_button.parentWidget()
    assert heading is not None and heading.sizePolicy().horizontalPolicy() == QSizePolicy.Policy.Ignored
    assert heading.height() == QLabel("Citas codificadas").sizeHint().height()  # exactly the old title's height


@pytest.mark.parametrize("size", SIZES)
def test_applying_changing_and_clearing_the_retrieval_filter_never_changes_the_geometry(
    window: MainWindow, prompts: Any, wait: Wait, info: Info, qapp: QApplication, size: tuple[int, int]
) -> None:
    window.resize(*size)
    window.show()
    env = Env(window, prompts, wait, info)
    env.open()
    pump(qapp, lambda: window.isVisible())
    env.code("Raiz")
    env.include(True)  # the counts label wraps in this state, as it does with a filter: the hints below are then
    before, hints = size_of(window), hint_set(window)  # the ones the existing (unfiltered) panel already has
    for criteria in (env.norte(), env.sur(), env.nobody(), env.only("Uno", "Dos", "Tres"), EMPTY_RETRIEVAL_FILTER):
        env.apply(criteria)
        qapp.processEvents()
        assert size_of(window) == before, criteria  # the window and the text viewport never change size
        assert hint_set(window) == hints, criteria  # the minimum hints, widths and heights, do not move either
