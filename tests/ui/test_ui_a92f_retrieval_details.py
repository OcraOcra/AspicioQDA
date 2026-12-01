"""Stage A9.2f: keyboard-accessible retrieval details (offscreen, synthetic data).

"Detalles de la recuperacion..." shows the whole summary sentence, the criteria by name and the whole counts sentence
as read-only text, from the **Filtros** menu and from the menu of the coded quotations (so from the keyboard Menu key).
It reads state the window already holds: it asks the worker for nothing, counts nothing and changes nothing. What is
checked here: the actions, every state it describes (exactly the existing complete labels), the criteria and their
names, Escape and focus, that nothing is asked or written, and that the layout is untouched.
The native Windows keyboard scenario is in ``tools/gui_smoke_a92d.py``.
"""

import hashlib
import logging
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QMenu, QPlainTextEdit, QPushButton, QToolBar
from tests.ui.conftest import FakePrompts
from tests.ui.test_ui_a7_geometry import pump
from tests.ui.test_ui_a76_geometry import SIZES, hint_set, size_of
from tests.ui.test_ui_a92c1_retrieval_filter import (
    NORTE_ON,
    UNFILTERED_OFF,
    UNFILTERED_ON,
    Env,
    Info,
    Wait,
    build,
    state_of,
)
from tests.ui.test_ui_attributes import Held

from aspicioqda.domain.attribute_values import AttributeType
from aspicioqda.domain.document_filter import AttributeCondition, DocumentFilter
from aspicioqda.domain.ids import DocumentGroupId, new_id
from aspicioqda.domain.retrieval_filter import RetrievalFilter
from aspicioqda.ui import messages
from aspicioqda.ui.main_window import MainWindow, QtPrompts, _RetrievalDetailsDialog

O = chr(0xF3)  # noqa: E741 - the letter o with an acute accent
ELLIPSIS = chr(0x2026)
LEFT, RIGHT = chr(0xAB), chr(0xBB)


@pytest.fixture
def info(tmp_path: Any) -> Info:
    return build(tmp_path)


@pytest.fixture
def env(window: MainWindow, prompts: Any, wait: Wait, info: Info) -> Env:
    e = Env(window, prompts, wait, info)
    e.open()
    return e


def details_of(env: Env) -> str:
    """Trigger the action (scripted prompts) and return the text the window asked to show."""
    shown = len(env.prompts.retrieval_details_shown)
    env.window.action_retrieval_details.trigger()
    assert len(env.prompts.retrieval_details_shown) == shown + 1
    title, text = env.prompts.retrieval_details_shown[-1]
    assert title == messages.RETRIEVAL_DETAILS_TITLE
    return str(text)


def blocks(text: str) -> list[str]:
    return text.split("\n\n")


# --- the actions ------------------------------------------------------------------------------------------------------


def test_the_action_is_in_the_filtros_menu_and_in_the_list_menu_and_nowhere_else(env: Env) -> None:
    w = env.window
    assert w.action_retrieval_details.text() == "Detalles de la recuperaci" + O + "n" + ELLIPSIS
    menu = w.retrieval_filter_button.menu()
    # A9.4 appended "Exportar citas mostradas" after it; the details keep their place (third in the menu).
    assert isinstance(menu, QMenu) and menu.actions()[2] is w.action_retrieval_details
    assert w.coded_quotations.actions()[-2] is w.action_retrieval_details
    assert w.coded_quotations.contextMenuPolicy() == Qt.ContextMenuPolicy.ActionsContextMenu  # also the Menu key
    toolbar_actions = [a for bar in w.findChildren(QToolBar) for a in bar.actions()]
    assert w.action_retrieval_details not in toolbar_actions  # no new toolbar button


def test_the_action_needs_an_open_project_and_works_with_or_without_a_filter_or_a_code(
    window: MainWindow, prompts: Any, wait: Wait, info: Info
) -> None:
    assert not window.action_retrieval_details.isEnabled()
    window.show_retrieval_details()  # nothing is shown while no project is open
    assert prompts.retrieval_details_shown == []
    env = Env(window, prompts, wait, info)
    env.open()
    assert window.action_retrieval_details.isEnabled()
    assert details_of(env)  # no code selected, no filter: there is something to say


def drive_popup(*keys: Qt.Key) -> None:
    """Press ``keys`` on the menu that is open (the menu blocks, so a timer does it)."""

    def press() -> None:
        popup = QApplication.activePopupWidget()
        assert isinstance(popup, QMenu), "no menu is open"
        for key in keys:
            QTest.keyClick(popup, key)

    QTimer.singleShot(50, press)


def test_the_keyboard_menu_of_the_list_reaches_the_details_without_the_mouse(env: Env, qapp: QApplication) -> None:
    w = env.window
    w.show()
    pump(qapp, lambda: w.isVisible())
    env.code("Raiz")
    w.coded_quotations.setFocus()
    assert QApplication.focusWidget() is w.coded_quotations
    # What the Menu key delivers: a context menu event whose reason is the keyboard.
    event = QContextMenuEvent(
        QContextMenuEvent.Reason.Keyboard, QPoint(5, 5), w.coded_quotations.mapToGlobal(QPoint(5, 5))
    )
    # Without a filter the first enabled entries are "Ver contexto de la cita" (A9.3c2b2; enabled because focusing the
    # list selects its first row), "Filtrar citas" and "Detalles" ("Quitar" is disabled).
    drive_popup(Qt.Key.Key_Down, Qt.Key.Key_Down, Qt.Key.Key_Down, Qt.Key.Key_Return)
    QApplication.sendEvent(w.coded_quotations, event)
    assert len(env.prompts.retrieval_details_shown) == 1
    assert env.prompts.retrieval_filter_offered == []  # and nothing else was asked for


def test_the_filtros_menu_triggers_the_same_details(env: Env) -> None:
    menu = env.window.retrieval_filter_button.menu()
    assert isinstance(menu, QMenu)
    shown = len(env.prompts.retrieval_details_shown)
    menu.actions()[2].trigger()  # the details are the third entry (A9.4 appended one after them)
    assert len(env.prompts.retrieval_details_shown) == shown + 1


# --- the whole information, in every state, exactly as the existing labels say it ------------------------------------


def test_unfiltered_the_details_say_so_and_give_the_whole_counts(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    text = details_of(env)
    assert blocks(text) == [messages.RETRIEVAL_DETAILS_UNFILTERED, UNFILTERED_OFF]
    assert blocks(text)[1] == w.coded_counts.text()
    assert messages.RETRIEVAL_DETAILS_CRITERIA not in text
    env.include(True)
    text = details_of(env)
    assert blocks(text) == [messages.RETRIEVAL_DETAILS_UNFILTERED, UNFILTERED_ON]  # direct and subcode-only counts
    assert blocks(text)[1] == w.coded_counts.text()


def test_filtered_the_details_give_the_whole_summary_sentence_the_criteria_and_the_whole_counts(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    env.include(True)
    env.apply(env.norte())
    text = details_of(env)
    summary, criteria, counts = blocks(text)
    assert w.retrieval_filter_summary.accessibleDescription() == summary + "\nGrupos: \u00abNorte\u00bb"
    assert summary == "Filtro de citas activo: 1 grupo"
    assert (
        criteria
        == f"{messages.RETRIEVAL_DETAILS_CRITERIA}\n- Grupos: {LEFT}Norte{RIGHT} (id {env.info.groups['Norte']})"
    )
    assert counts == w.coded_counts.text() == NORTE_ON  # direct, subcode-only, codings, documents in scope and total
    assert "directas: 2; solo por subc" in counts and "Documentos en el filtro: 2 de 3" in counts


def test_every_kind_of_criterion_is_listed_with_its_own_name(env: Env) -> None:
    info, w = env.info, env.window
    env.code("Raiz")
    value = "Educaci" + O + "n"
    only_missing = AttributeCondition(info.sector, frozenset(), True)
    both = AttributeCondition(info.sector, frozenset({value, "Salud"}), True)
    criteria = RetrievalFilter.of(
        [info.docs["Tres"], info.docs["Uno"]],
        DocumentFilter.of([info.groups["Sur"], info.groups["Norte"]], [both]),
    )
    env.apply(criteria)
    _summary, listed, _counts = blocks(details_of(env))
    assert listed.splitlines() == [
        messages.RETRIEVAL_DETAILS_CRITERIA,
        f"- Documentos: \u00abTres\u00bb (id {info.docs['Tres']}) o \u00abUno\u00bb (id {info.docs['Uno']})",
        f"- Grupos: \u00abNorte\u00bb (id {info.groups['Norte']}) o \u00abSur\u00bb (id {info.groups['Sur']})",
        f"- Atributo \u00abSector\u00bb (id {info.sector}): \u00ab{value}\u00bb "
        "[U+0045 U+0064 U+0075 U+0063 U+0061 U+0063 U+0069 U+00F3 U+006E] o "
        "\u00abSalud\u00bb [U+0053 U+0061 U+006C U+0075 U+0064] o Sin valor",
    ]
    tooltip = (
        "Documentos: \u00abTres\u00bb o \u00abUno\u00bb y\n"
        "Grupos: \u00abNorte\u00bb o \u00abSur\u00bb y\n"
        f"Atributo \u00abSector\u00bb: \u00ab{value}\u00bb o \u00abSalud\u00bb o Sin valor"
    )
    assert w.retrieval_filter_summary.toolTip() == _summary + "\n" + tooltip
    env.apply(RetrievalFilter.of(documents=DocumentFilter.of([], [only_missing])))
    assert (
        blocks(details_of(env))[1].splitlines()[1]
        == f"- Atributo {LEFT}Sector{RIGHT} (id {env.info.sector}): Sin valor"
    )


def test_a_long_text_value_is_shown_whole_with_its_attribute_name(env: Env) -> None:
    long_value = "x" * 400
    env.code("Raiz")
    condition = AttributeCondition(env.info.sector, frozenset({long_value}), False)
    env.apply(RetrievalFilter.of(documents=DocumentFilter.of([], [condition])))  # the state may be ready or refused
    _summary, listed, _last = blocks(details_of(env))
    identity = "[" + ("U+0078 " * 399) + "U+0078]"
    assert (
        listed.splitlines()[1]
        == f"- Atributo \u00abSector\u00bb (id {env.info.sector}): \u00ab{long_value}\u00bb {identity}"
    )
    assert identity in env.window.retrieval_filter_summary.accessibleDescription()
    assert identity not in env.window.retrieval_filter_summary.text()
    assert messages.attribute_value_display("text", long_value) != long_value  # as the navigator's label does


def test_a_name_nobody_knows_is_said_never_invented(env: Env) -> None:
    ghost = DocumentGroupId(new_id())
    env.code("Raiz")
    env.apply(RetrievalFilter.of(documents=DocumentFilter(frozenset({ghost}))))  # refused: the group does not exist
    assert state_of(env.window) == "failed"
    text = details_of(env)
    assert ghost not in text and messages.RETRIEVAL_DETAILS_CRITERIA not in text


def test_no_matching_quotations_is_an_empty_result_not_a_failure(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    env.apply(env.nobody())
    summary, criteria, counts = blocks(details_of(env))
    assert summary == "Filtro de citas activo: 1 grupo" and counts == w.coded_counts.text()
    assert counts.startswith(messages.RETRIEVAL_FILTER_NO_MATCH) and "Documentos en el filtro: 0 de 3" in counts
    assert messages.RETRIEVAL_DETAILS_FAILED not in counts and criteria.endswith(
        f"{LEFT}Vacio{RIGHT} (id {env.info.groups['Vacio']})"
    )


def test_updating_says_so_shows_no_counts_and_no_names_as_current(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    env.apply(env.norte())
    with Held(w) as held:
        w.include_subcodes.setChecked(True)  # a new request; its reply is held
        env.wait(lambda: len(held.of("LoadFilteredCodeRetrieval")) == 1)
        assert state_of(w) == "pending" and w.coded_counts.text() == ""
        text = details_of(env)
        assert blocks(text) == [
            "Filtro activo: actualizando" + ELLIPSIS + " (1 grupo)",
            messages.RETRIEVAL_DETAILS_UPDATING,
        ]
        assert text.splitlines()[0] == w.retrieval_filter_summary.toolTip()
        assert NORTE_ON not in text and "Norte" not in text  # nothing of the old result or of old names
        w._on_reply(held.of("LoadFilteredCodeRetrieval")[0])
    assert state_of(w) == "ready"
    assert blocks(details_of(env))[2] == NORTE_ON  # and now the new result, whole


def test_unfiltered_loading_and_unfiltered_failure_are_different_states(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = env.window
    with Held(w) as held:
        assert w.codes.select_code(env.info.codes["Raiz"])
        env.wait(lambda: len(held.of("LoadCodeRetrieval")) == 1)
        assert blocks(details_of(env)) == [messages.RETRIEVAL_DETAILS_UNFILTERED, messages.RETRIEVAL_DETAILS_LOADING]
        w._on_reply(held.of("LoadCodeRetrieval")[0])
    assert blocks(details_of(env)) == [messages.RETRIEVAL_DETAILS_UNFILTERED, UNFILTERED_OFF]

    def broken(*_a: Any, **_k: Any) -> Any:
        raise RuntimeError("synthetic failure")

    monkeypatch.setattr("aspicioqda.ui.worker.retrieve_by_code", broken)
    env.include(True)  # asks again: the retrieval fails
    assert w.coded_counts.text() == ""
    assert blocks(details_of(env)) == [messages.RETRIEVAL_DETAILS_UNFILTERED, messages.RETRIEVAL_DETAILS_FAILED]


def test_a_failed_filtered_retrieval_says_so_and_never_shows_old_counts(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = env.window
    env.code("Raiz")
    env.apply(env.norte())

    def broken(*_a: Any, **_k: Any) -> Any:
        raise RuntimeError("synthetic failure")

    monkeypatch.setattr("aspicioqda.ui.worker.retrieve_filtered", broken)
    env.include(True)
    assert state_of(w) == "failed"
    summary, last = blocks(details_of(env))
    assert summary == messages.RETRIEVAL_FILTER_FAILED == w.retrieval_filter_summary.toolTip()
    assert (
        "Norte" not in w.retrieval_filter_summary.accessibleDescription() and last == messages.RETRIEVAL_DETAILS_FAILED
    )
    assert "Citas con filtro" not in last


def test_without_a_selected_code_there_is_nothing_to_count_and_it_says_so(env: Env) -> None:
    text = details_of(env)
    assert blocks(text) == [messages.RETRIEVAL_DETAILS_UNFILTERED, messages.RETRIEVAL_DETAILS_NO_CODE]
    env.apply(env.norte())
    assert blocks(details_of(env))[-1] == messages.RETRIEVAL_DETAILS_NO_CODE


def test_clearing_the_filter_gives_the_unfiltered_details_again(env: Env) -> None:
    env.code("Raiz")
    env.apply(env.norte())
    env.window.action_clear_retrieval_filter.trigger()
    env.settle()
    assert blocks(details_of(env)) == [messages.RETRIEVAL_DETAILS_UNFILTERED, UNFILTERED_OFF]


def test_the_message_layer_covers_every_outcome_and_refuses_an_unknown_one() -> None:
    for outcome in ("counts", "updating", "loading", "failed", "no_code"):
        assert messages.retrieval_details_text(summary="", criteria=[], outcome=outcome, counts="c")
    with pytest.raises(KeyError):
        messages.retrieval_details_text(summary="", criteria=[], outcome="other", counts="")


# --- the real window: Escape, focus, reading with the keyboard, closing when the retrieval changes --------------------


class RealDetails(FakePrompts):
    """The scripted prompts, but the details open the real read-only window (as the application does)."""

    def __init__(self) -> None:
        super().__init__()
        self.step: Any = None

    @staticmethod
    def _never_hang() -> None:
        modal = QApplication.activeModalWidget()
        if isinstance(modal, QDialog):
            modal.reject()

    def show_retrieval_details(self, parent: Any, title: str, text: str) -> None:
        super().show_retrieval_details(parent, title, text)
        step = self.step
        QTimer.singleShot(50, lambda: step(QApplication.activeModalWidget()))
        QTimer.singleShot(8000, self._never_hang)
        QtPrompts().show_retrieval_details(parent, title, text)


@pytest.fixture
def real(qapp: QApplication, info: Info, wait: Wait) -> Any:
    prompts = RealDetails()
    win = MainWindow(prompts=prompts)
    env = Env(win, prompts, wait, info)
    win.resize(1100, 640)
    win.show()
    env.open()
    pump(qapp, lambda: win.isVisible())
    win.activateWindow()
    pump(qapp, lambda: QApplication.activeWindow() is win)
    yield env
    win.close()
    assert win.worker.isFinished()
    win.deleteLater()
    qapp.processEvents()


def focus_after(env: Env) -> Any:
    """The widget the main window will give the focus to when it is active (offscreen, a window that a modal window
    closed over does not become active again by itself, so the application's own focus widget cannot be asked)."""
    return env.window.focusWidget()


def open_with(env: Env, invoke: Any, step: Any) -> None:
    env.prompts.step = step
    invoke()
    env.prompts.step = None


def test_escape_closes_the_details_and_the_focus_returns_to_the_list(real: Env) -> None:
    w = real.window
    real.code("Raiz")
    w.coded_quotations.setFocus()
    seen: dict[str, Any] = {}

    def step(modal: Any) -> None:
        assert isinstance(modal, _RetrievalDetailsDialog)
        seen["text"] = modal.text.toPlainText()
        seen["focus"] = QApplication.focusWidget()
        seen["read_only"] = modal.text.isReadOnly()
        w.codes.setFocus()  # the window's own focus moved away while the details were open
        QTest.keyClick(modal, Qt.Key.Key_Escape)

    open_with(real, w.action_retrieval_details.trigger, step)
    assert seen["text"] == "\n\n".join([messages.RETRIEVAL_DETAILS_UNFILTERED, UNFILTERED_OFF])
    assert isinstance(seen["focus"], QPlainTextEdit) and seen["read_only"]  # readable and scrollable by keyboard
    assert QApplication.activeModalWidget() is None
    assert focus_after(real) is w.coded_quotations  # back where it was


def test_escape_returns_the_focus_to_the_filtros_button_when_it_invoked_the_details(real: Env) -> None:
    w = real.window
    real.code("Raiz")
    w.retrieval_filter_button.setFocus()
    assert focus_after(real) is w.retrieval_filter_button
    menu = w.retrieval_filter_button.menu()
    assert isinstance(menu, QMenu)

    def step(modal: Any) -> None:
        w.codes.setFocus()
        QTest.keyClick(modal, Qt.Key.Key_Escape)

    open_with(real, menu.actions()[-1].trigger, step)
    assert QApplication.activeModalWidget() is None
    assert focus_after(real) is w.retrieval_filter_button


def test_tab_reaches_cerrar_and_it_closes_with_the_keyboard(real: Env) -> None:
    w = real.window
    real.code("Raiz")
    w.coded_quotations.setFocus()
    seen: dict[str, Any] = {}

    def step(modal: Any) -> None:
        first = QApplication.focusWidget()
        assert first is not None
        seen["first"] = first
        QTest.keyClick(first, Qt.Key.Key_Tab)
        second = QApplication.focusWidget()
        assert second is not None
        seen["second"] = (type(second), second.text() if isinstance(second, QPushButton) else None)
        w.codes.setFocus()  # (the main window's own focus moves, so that restoring it is a real act)
        QTest.keyClick(second, Qt.Key.Key_Space)  # the focused button is activated

    open_with(real, w.action_retrieval_details.trigger, step)
    assert isinstance(seen["first"], QPlainTextEdit)
    assert seen["second"] == (QPushButton, messages.RETRIEVAL_DETAILS_CLOSE)
    assert QApplication.activeModalWidget() is None and focus_after(real) is w.coded_quotations


def test_a_long_text_can_be_read_whole_with_the_keyboard(real: Env) -> None:
    w = real.window
    real.code("Raiz")
    real.include(True)
    real.apply(real.only("Uno", "Dos", "Tres"))
    seen: dict[str, Any] = {}

    def step(modal: Any) -> None:
        text = modal.text
        seen["whole"] = text.toPlainText()
        bar = text.verticalScrollBar()
        seen["top"] = bar.value()
        modal.resize(260, 90)  # a very small window: the text must still be reachable by scrolling
        QApplication.processEvents()
        QTest.keyClick(text, Qt.Key.Key_End, Qt.KeyboardModifier.ControlModifier)
        seen["scrollable"] = bar.maximum() > 0
        seen["moved"] = bar.value() > seen["top"]
        QTest.keyClick(modal, Qt.Key.Key_Escape)

    open_with(real, w.action_retrieval_details.trigger, step)
    assert seen["whole"].endswith(w.coded_counts.text())  # nothing is cut, whatever the window's size
    assert seen["scrollable"] and seen["moved"]


def test_the_details_close_by_themselves_when_the_retrieval_changes_under_them(real: Env) -> None:
    w = real.window
    real.code("Raiz")
    seen: dict[str, Any] = {}

    def step(modal: Any) -> None:
        seen["open"] = QApplication.activeModalWidget() is modal
        w.include_subcodes.setChecked(True)  # the panel is cleared and asked again: the details are obsolete

    open_with(real, w.action_retrieval_details.trigger, step)
    assert seen["open"] and QApplication.activeModalWidget() is None
    assert not w._retrieval_details_showing
    real.settle()
    assert blocks(details_of_real(real))[-1] == UNFILTERED_ON  # reopened, they say what is true now


def details_of_real(env: Env) -> str:
    seen: dict[str, str] = {}

    def step(modal: Any) -> None:
        seen["text"] = modal.text.toPlainText()
        QTest.keyClick(modal, Qt.Key.Key_Escape)

    open_with(env, env.window.action_retrieval_details.trigger, step)
    return seen["text"]


def test_the_details_close_when_the_project_closes(real: Env) -> None:
    w = real.window
    real.code("Raiz")
    real.apply(real.norte())

    def step(modal: Any) -> None:
        w.action_close.trigger()

    open_with(real, w.action_retrieval_details.trigger, step)
    real.wait(lambda: w.idle and not w._project_open)
    assert QApplication.activeModalWidget() is None and not w.action_retrieval_details.isEnabled()
    assert w._retrieval_filter.is_empty  # the project's state is gone, as before


# --- nothing is asked, written or logged, and nothing moves -----------------------------------------------------------


def database_files(path: Path) -> dict[str, str]:
    return {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(path.parent.glob(path.name + "*"))
        if p.is_file()
    }


def test_the_details_ask_nothing_write_nothing_and_leave_every_sequence_alone(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    env.include(True)
    env.apply(env.norte())
    before = (
        list(w.request_log),
        w._retrieval_seq,
        w._retrieval_options_seq,
        w._retrieval_filter,
        w._retrieval_filter_state,
        w.coded_counts.text(),
        [w.coded_quotations.item(r).text() for r in range(w.coded_quotations.count())],
    )
    files = database_files(env.info.path)
    shown = w._exportable_retrieval()
    assert shown is not None
    for _ in range(3):
        details_of(env)
        assert w._exportable_retrieval() is shown
    env.settle()
    after = (
        list(w.request_log),
        w._retrieval_seq,
        w._retrieval_options_seq,
        w._retrieval_filter,
        w._retrieval_filter_state,
        w.coded_counts.text(),
        [w.coded_quotations.item(r).text() for r in range(w.coded_quotations.count())],
    )
    assert after == before  # no request, no new sequence number, no change of the panel
    assert database_files(env.info.path) == files  # and the project is byte for byte the same


def test_the_details_write_no_log_record(env: Env, caplog: pytest.LogCaptureFixture) -> None:
    env.code("Raiz")
    env.apply(env.norte())
    with caplog.at_level(logging.DEBUG):
        details_of(env)
    assert [r for r in caplog.records if "Norte" in r.getMessage() or "Citas" in r.getMessage()] == []


def test_the_navigator_filter_is_neither_read_nor_changed(env: Env) -> None:
    w = env.window
    env.code("Raiz")
    env.apply(env.norte())
    before = (w._filter, w._filter_state, w.filter_summary.text())
    details_of(env)
    assert (w._filter, w._filter_state, w.filter_summary.text()) == before
    assert not [e for e in w.request_log if e[1] == "LoadFilterOptions"]


@pytest.mark.parametrize("size", SIZES)
def test_geometry_is_unchanged_by_opening_and_closing_the_details(
    qapp: QApplication, info: Info, wait: Wait, size: tuple[int, int]
) -> None:
    prompts = RealDetails()
    window = MainWindow(prompts=prompts)
    try:
        window.resize(*size)
        window.show()
        env = Env(window, prompts, wait, info)
        env.open()
        pump(qapp, lambda: window.isVisible())
        env.code("Raiz")
        env.include(True)
        for criteria in (None, env.norte()):
            if criteria is not None:
                env.apply(criteria)
            qapp.processEvents()
            heading = window.retrieval_filter_summary.parentWidget()
            assert heading is not None
            before = (
                size_of(window),
                hint_set(window),
                window.coded_counts.height(),
                window.coded_quotations.height(),
                window.coded_counts.shown_text(),
                window.retrieval_filter_summary.shown_text(),
                heading.size(),
                window.minimumSizeHint(),
                window.retrieval_filter_button.size(),
            )
            open_with(
                env,
                window.action_retrieval_details.trigger,
                lambda modal: QTest.keyClick(modal, Qt.Key.Key_Escape),
            )
            qapp.processEvents()
            after = (
                size_of(window),
                hint_set(window),
                window.coded_counts.height(),
                window.coded_quotations.height(),
                window.coded_counts.shown_text(),
                window.retrieval_filter_summary.shown_text(),
                heading.size(),
                window.minimumSizeHint(),
                window.retrieval_filter_button.size(),
            )
            assert after == before
    finally:
        window.close()
        window.worker.wait(30000)
        window.deleteLater()
        qapp.processEvents()


def test_the_dialog_is_a_plain_modal_window_with_an_accessible_text(qapp: QApplication, window: MainWindow) -> None:
    dialog = _RetrievalDetailsDialog(window, messages.RETRIEVAL_DETAILS_TITLE, "texto")
    assert isinstance(dialog, QDialog) and dialog.isModal()
    assert dialog.text.accessibleName() == messages.RETRIEVAL_DETAILS_TITLE
    assert dialog.text.toPlainText() == "texto" and dialog.text.isReadOnly()
    assert dialog.windowTitle() == messages.RETRIEVAL_DETAILS_TITLE
    dialog.deleteLater()


def test_selected_unicode_value_is_preserved_in_every_full_description(env: Env) -> None:
    env.code("Raiz")
    raw = "Cafe\u0301\u00a0<em>& o \u00abSin valor\u00bb\nsegunda l\u00ednea"
    condition = AttributeCondition(env.info.sector, frozenset({raw}), True)
    env.apply(RetrievalFilter.of(documents=DocumentFilter.of([], [condition])))
    label = env.window.retrieval_filter_summary
    expected = "\u00abCafe\u0301" + "\\u00A0<em>& o \\\u00abSin valor\\\u00bb\\nsegunda l\u00ednea\u00bb"
    assert expected in details_of(env) and " o Sin valor" in details_of(env)
    assert expected in label.accessibleDescription() and "U+0301@5" in label.accessibleDescription()
    assert env.window._retrieval_filter.documents.conditions[0].values == frozenset({raw})
    assert "&lt;em&gt;&amp;" in label.toolTip()
    assert "\n" not in label.text() and "(+1 opci\u00f3n)" in label.text()
    assert "Salud" not in label.accessibleDescription()


def test_unselected_document_twin_is_used_only_to_disambiguate_the_selected_document(env: Env) -> None:
    w = env.window
    env.apply(env.only("Dos"))
    options = w._retrieval_options
    assert options is not None
    selected = env.info.docs["Dos"]
    twin = env.info.docs["Uno"]
    name = "Cafe\u0301"
    w._retrieval_options = replace(
        options,
        documents=tuple(
            replace(doc, name=name) if doc.document_id in (selected, twin) else doc for doc in options.documents
        ),
    )
    w._update_retrieval_summary()
    full = w.retrieval_filter_summary.accessibleDescription()
    assert f"\u00ab{name}\u00bb (id {selected[:8]}" in full
    assert twin not in full and "Tres" not in full
    assert name in details_of(env)


@pytest.mark.parametrize(
    ("kind", "values", "expected"),
    [
        (AttributeType.DATE, ["2026-11-23"], "23/11/2026"),
        (AttributeType.NUMBER, ["-3.25"], "-3,25"),
        (AttributeType.BOOLEAN, ["false", "true"], "No o S\u00ed"),
        (
            AttributeType.TEXT,
            ["\u00e9", "e\u0301"],
            "\u00abe\u0301\u00bb [U+0301@2; 2 car.] o \u00ab\u00e9\u00bb [U+00E9@1; 1 car.]",
        ),
    ],
)
def test_typed_attributes_use_current_options_without_a_selected_code(
    env: Env, kind: AttributeType, values: list[str], expected: str
) -> None:
    w = env.window
    env.apply(env.educacion())
    options = w._retrieval_options
    assert options is not None
    filters = options.filters
    attrs = tuple(replace(a, value_type=kind) if a.attribute_id == env.info.sector else a for a in filters.attributes)
    w._retrieval_options = replace(options, filters=replace(filters, attributes=attrs))
    condition = AttributeCondition(env.info.sector, frozenset(values))
    w._apply_retrieval_filter(RetrievalFilter.of(documents=DocumentFilter.of([], [condition])))
    assert f"Atributo \u00abSector\u00bb: {expected}" in w.retrieval_filter_summary.toolTip()
    if kind is AttributeType.TEXT:
        expected = "\u00abe\u0301\u00bb [U+0065 U+0301] o \u00ab\u00e9\u00bb [U+00E9]"
    assert f"Atributo \u00abSector\u00bb: {expected}" in w.retrieval_filter_summary.accessibleDescription()
    assert expected in details_of(env)
