"""Stage A9.3c3: acceptance of the whole quotation-context experience through real Qt input events (synthetic data).

Nothing here is new behaviour. The A9.3c1 to A9.3c2b3 tests pin each piece on its own, most of them by calling a method
or ``setCurrentRow``; this module chains the pieces the way a person does and drives them with ``QTest`` key and
mouse events delivered to the real widgets (the window is shown, activated, and the modal dialog runs its own event
loop). The tests run offscreen by default and on the native Windows platform with
``ASPICIOQDA_UI_TEST_PLATFORM=windows``.

**What "real" means here.** ``QTest.keyClick`` and ``QTest.mouseClick`` are Qt-level synthetic events: they go through
the application's shortcut map, focus chain and event filters, but not through the Windows message queue or the
keyboard driver. A physical Menu key (VK_APPS) is therefore *not* exercised by anything in this module: the keyboard
context menu is reached with the ``QContextMenuEvent`` that the Menu key produces, and a person must still press the
real key once (see the A9.3c3 evidence).

* a complete keyboard journey in one session (retrieve, Alt+Enter, browse, rapid A -> B -> A, Escape, Back, expand,
  dialog Escape / Cerrar / Ir a la cita, Enter, the list menu, double-click) with the invariants of the whole run;
* the same chain with the mouse;
* the exact text of contexts that come out of a stored project, including multi-line (LF and CRLF sources), astral
  characters, NFD and NFC, ZWJ sequences, NBSP, quotations that split a grapheme cluster, UNAVAILABLE sides and
  UNDETERMINED splits, checked against the raw-text oracle *and* against the stored text sliced independently.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu
from tests.ui.test_ui_a92f_retrieval_details import RealDetails
from tests.ui.test_ui_a93c2b2_live_context import (
    PHRASES,
    Built,
    Env,
    Probe,
    alt_enter,
    build,
    context_replies,
    drive_popup,
    oracle,
    project_bytes,
)
from tests.ui.test_ui_a93c2b3_expanded_context import Modal
from tests.ui.test_ui_attributes import Held

from aspicioqda.app import commands
from aspicioqda.app.context import quotation_context
from aspicioqda.app.queries import coded_quotations, current_revision_text
from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.domain.ids import RevisionId
from aspicioqda.domain.offsets import CpRange
from aspicioqda.text.context import SideStatus, SplitStatus
from aspicioqda.ui import context_preview as cp
from aspicioqda.ui import messages
from aspicioqda.ui.context_dialog import ContextDialog
from aspicioqda.ui.context_preview import ContextPreviewState
from aspicioqda.ui.main_window import HIGHLIGHT_SELECTED, ID_ROLE, MainWindow, _RetrievalDetailsDialog
from aspicioqda.ui.text_bridge import expected_raw_text
from aspicioqda.ui.worker import LoadQuotationContext

from .conftest import FakePrompts

type Wait = Any


@pytest.fixture(scope="module")
def built_project(tmp_path_factory: pytest.TempPathFactory) -> Built:
    return build(tmp_path_factory.mktemp("aceptacion_contexto"))


@pytest.fixture
def env(window: MainWindow, qapp: QApplication, prompts: FakePrompts, wait: Wait, built_project: Built) -> Env:
    e = Env(window, prompts, qapp, wait, built_project)
    e.open()
    return e


# --- driving the window with real events ---------------------------------------------------------------------------


def press_to(env: Env, key: str) -> None:
    """Move the selection of the coded list to ``key`` with Down / Up key events delivered to the focused list."""
    env.focus_list()
    target = env.row(key)
    for _ in range(env.coded.count()):
        current = env.coded.currentRow()
        if current == target:
            break
        QTest.keyClick(env.coded, Qt.Key.Key_Down if current < target else Qt.Key.Key_Up)
    env.idle()
    assert env.selected() == key


def click_row(env: Env, key: str, *, double: bool = False) -> None:
    """Click (or double-click) the row of ``key`` with the left mouse button on the list's viewport. A double-click is
    what Windows sends: a click (press, release) and then the double-click event (``QTest.mouseDClick`` alone does not
    activate a row that was not already the current one)."""
    env.window.show_retrieval_tab()
    item = env.coded.item(env.row(key))
    env.coded.scrollToItem(item)  # a row outside the viewport cannot be clicked
    env.settle()
    # The list can be shorter than one row (natively 54 px high with rows of 158 px at 1280 x 720): click the part of
    # the row that is on screen.
    visible = env.coded.visualItemRect(item).intersected(env.coded.viewport().rect())
    assert not visible.isEmpty()
    position = visible.center()
    viewport, left, none = env.coded.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
    QTest.mouseClick(viewport, left, none, position)
    if double:
        QTest.mouseDClick(viewport, left, none, position)


def click_button(button: Any) -> None:
    QTest.mouseClick(button, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, button.rect().center())


def tab_until(env: Env, target: Any, *, limit: int = 6) -> list[str]:
    """Press Tab on the focused widget until ``target`` has the focus; the object names passed on the way."""
    path: list[str] = []
    for _ in range(limit):
        focus = env.window.focusWidget()
        assert focus is not None
        if focus is target:
            return path
        QTest.keyClick(focus, Qt.Key.Key_Tab)
        env.settle()
        now = env.window.focusWidget()
        path.append("" if now is None else now.objectName())
    assert env.window.focusWidget() is target, path
    return path


def activate(dialog: ContextDialog) -> None:
    """Wait until the dialog is the *application's* active window. ``dialog.isActiveWindow()`` is true too early (a
    modal child shares its parent's activation); a key event sent before this is resolved against the launching
    control's focus, where the overview's Escape shortcut swallows it (observed natively, see the A9.3c3 evidence)."""
    for _ in range(600):
        if dialog.isVisible() and QApplication.activeWindow() is dialog:
            return
        dialog.activateWindow()
        QTest.qWait(5)
    raise AssertionError("the dialog never became the active window")


def ensure_active(env: Env) -> None:
    """The main window is the application's active window (a click gives the focus to a control only then; the offscreen
    platform does not always re-activate the window after a modal dialog has closed)."""
    for _ in range(600):
        if QApplication.activeWindow() is env.window:
            return
        env.window.activateWindow()
        QTest.qWait(5)
    raise AssertionError("the main window never became the active window")


def state_of(preview: Any) -> ContextPreviewState:
    """The preview's state, read through a call (mypy would otherwise keep an earlier ``is`` check as the type)."""
    state: ContextPreviewState = preview.state
    return state


def marked_text(body: Any) -> str:
    """The text of the bold + underlined fragments (the quotation), blocks joined by U+2029, from the first block that
    holds any to the last."""
    parts: list[str] = []
    block = body.document().begin()
    while block.isValid():
        piece = ""
        iterator = block.begin()
        while not iterator.atEnd():
            fragment = iterator.fragment()
            fmt = fragment.charFormat()
            if fmt.fontUnderline() and fmt.fontWeight() >= 700:
                piece += fragment.text()
            iterator += 1
        parts.append(piece)
        block = block.next()
    used = [i for i, piece in enumerate(parts) if piece]
    return "\u2029".join(parts[used[0] : used[-1] + 1]) if used else ""


def highlighted_text(window: MainWindow) -> list[str]:
    """What the document view emphasizes as the selected quotation (Qt's own selected text of those ranges)."""
    return [
        s.cursor.selectedText()
        for s in window.text_view.extraSelections()
        if s.format.background().color() == HIGHLIGHT_SELECTED
    ]


def settle_navigation(env: Env, document: str, key: str) -> None:
    w = env.window
    env.wait(lambda: w.idle and w._binding is not None and w._binding.document_id == env.built.documents[document])
    env.settle()
    item = w.document_quotations.currentItem()
    assert item is not None and item.data(ID_ROLE) == env.built.ids[key]
    assert highlighted_text(w) == [expected_raw_text(env.built.expected[key].text)]


# --- the keyboard journey -------------------------------------------------------------------------------------------


def test_the_complete_keyboard_journey_in_one_session(env: Env) -> None:
    w, coded, preview, built = env.window, env.coded, env.preview, env.built
    probe = Probe(w)
    bytes_before = project_bytes(built.path)
    files_before = sorted(p.name for p in built.path.parent.iterdir())

    # 1. The retrieval is on screen; moving through it with the keyboard asks for no context.
    assert coded.count() == len(built.ids) and not env.on_context_page()
    press_to(env, "a")
    assert probe.requests == [] and state_of(preview) is ContextPreviewState.EMPTY

    # 2. Alt+Enter on the list: the overview opens, asks once and takes the focus.
    alt_enter(coded)
    env.idle()
    assert env.on_context_page() and w.focusWidget() is preview.body
    env.expect_shown("a")
    assert probe.requests == [built.requests["a"]]

    # 3. Shift+Tab goes back to the list without closing the overview.
    QTest.keyClick(preview.body, Qt.Key.Key_Backtab)
    env.settle()
    assert w.focusWidget() is coded and env.on_context_page() and env.selected() == "a"

    # 4. Browsing with the arrow keys: the earlier quotation's text is gone at once, the new one is exact on arrival.
    forward, backward = (
        (Qt.Key.Key_Down, Qt.Key.Key_Up)
        if coded.currentRow() < coded.count() // 2
        else (Qt.Key.Key_Up, Qt.Key.Key_Down)
    )
    for _ in range(3):
        before = preview.source_text()
        assert before
        QTest.keyClick(coded, forward)
        assert state_of(preview) is ContextPreviewState.LOADING and preview.source_text() == ""
        assert before not in preview.body.toPlainText() and preview.range_line.toolTip() == ""
        env.idle()
        key = env.selected()
        assert key is not None
        env.expect_shown(key)
        assert w.focusWidget() is coded
    assert probe.max_in_flight == 1 and len(probe.requests) == 4

    # 5. Rapid S -> B -> S -> B -> S with the replies held: only the last wish is shown, never an intermediate one.
    start = env.selected()
    assert start is not None
    asked = len(probe.requests)
    with Held(w) as held:
        QTest.keyClick(coded, forward)  # B: goes out at once
        env.wait(lambda: len(context_replies(held)) == 1)
        for key_press in (backward, forward, backward):  # the wish is replaced three times
            QTest.keyClick(coded, key_press)
        assert env.selected() == start and state_of(preview) is ContextPreviewState.LOADING
        assert len(probe.requests) == asked + 1 and probe.max_in_flight == 1
        w._on_reply(context_replies(held)[0])  # B's answer arrives late: obsolete, never shown
        assert preview.source_text() == "" and state_of(preview) is ContextPreviewState.LOADING
        env.wait(lambda: len(context_replies(held)) == 2)
        assert len(probe.requests) == asked + 2 and probe.requests[-1] == built.requests[start]
        w._on_reply(context_replies(held)[1])
    env.idle()
    env.expect_shown(start)
    assert probe.max_in_flight == 1

    # 6. Tab enters the overview's text and Escape leaves it: the list gets the focus back, nothing is lost.
    QTest.keyClick(coded, Qt.Key.Key_Tab)
    env.settle()
    assert w.focusWidget() is preview.body
    requests_before_escape = len(probe.requests)
    QTest.keyClick(preview.body, Qt.Key.Key_Escape)
    env.idle()
    assert not env.on_context_page() and w.focusWidget() is coded and env.selected() == start
    assert state_of(preview) is ContextPreviewState.EMPTY and len(probe.requests) == requests_before_escape

    # 7. "Volver a atributos" with the keyboard does the same.
    press_to(env, "mid")
    alt_enter(coded)
    env.idle()
    env.expect_shown("mid")
    tab_until(env, preview.back_button)
    QTest.keyClick(preview.back_button, Qt.Key.Key_Space)
    env.idle()
    assert not env.on_context_page() and w.focusWidget() is coded and env.selected() == "mid"

    # 8. Ampliar contexto reached by Tab, opened with Space; the dialog holds the exact verified context.
    alt_enter(coded)
    env.idle()
    path = tab_until(env, preview.expand_button)
    assert path[-1] == "contextExpand" and preview.expand_enabled
    seen: dict[str, Any] = {}

    def escape_it(dialog: ContextDialog) -> None:
        activate(dialog)
        seen["body_focus"] = dialog.focusWidget() is dialog.reader.body
        seen["text"] = dialog.source_text()
        seen["overview"] = preview.source_text()
        QTest.keyClick(dialog.reader.body, Qt.Key.Key_Escape)
        seen["closed"] = not dialog.isVisible()

    requests_before_dialog = len(probe.requests)
    modal = Modal(w, escape_it).run(lambda: QTest.keyClick(preview.expand_button, Qt.Key.Key_Space))
    env.settle()
    assert modal.opened == 1 and seen["body_focus"] and seen["closed"]
    assert seen["text"] == oracle(built.expected["mid"]) == seen["overview"]
    assert w.focusWidget() is preview.expand_button and env.on_context_page() and env.selected() == "mid"
    assert len(probe.requests) == requests_before_dialog  # the dialog asked for nothing
    env.expect_shown("mid")

    # 9. Again: Tab to Cerrar and press Space.
    def close_it(dialog: ContextDialog) -> None:
        activate(dialog)
        for _ in range(3):
            focus = dialog.focusWidget()
            assert focus is not None
            if focus is dialog.close_button:
                break
            QTest.keyClick(focus, Qt.Key.Key_Tab)
        seen["on_close"] = dialog.focusWidget() is dialog.close_button
        QTest.keyClick(dialog.close_button, Qt.Key.Key_Space)
        seen["closed2"] = not dialog.isVisible()

    Modal(w, close_it).run(lambda: QTest.keyClick(preview.expand_button, Qt.Key.Key_Space))
    env.settle()
    assert seen["on_close"] and seen["closed2"] and w.focusWidget() is preview.expand_button

    # 10. Again: Tab to Ir a la cita and press Space: the dialog closes first, then the passage is shown.
    def go_there(dialog: ContextDialog) -> None:
        activate(dialog)
        focus = dialog.focusWidget()
        assert focus is not None
        QTest.keyClick(focus, Qt.Key.Key_Tab)
        seen["on_go"] = dialog.focusWidget() is dialog.go_button
        QTest.keyClick(dialog.go_button, Qt.Key.Key_Space)

    Modal(w, go_there).run(lambda: QTest.keyClick(preview.expand_button, Qt.Key.Key_Space))
    assert seen["on_go"] and w._context_dialog is None
    settle_navigation(env, "a", "mid")
    assert env.on_context_page()
    env.expect_shown("mid")  # the overview is the same quotation as before

    # 11. Enter on the list still goes to the passage and asks for no context.
    press_to(env, "new")
    env.expect_shown("new")
    asked_before_enter = len(probe.requests)
    env.focus_list()
    QTest.keyClick(coded, Qt.Key.Key_Return)
    settle_navigation(env, "b", "new")
    assert len(probe.requests) == asked_before_enter and env.on_context_page()

    # 12. Leave the overview; the list's keyboard menu (what the Menu key delivers) opens it again.
    w.show_retrieval_tab(focus_list=True)
    QTest.keyClick(coded, Qt.Key.Key_Tab)
    env.settle()
    QTest.keyClick(preview.body, Qt.Key.Key_Escape)
    env.idle()
    assert not env.on_context_page()
    press_to(env, "b")
    asked_before_menu = len(probe.requests)
    drive_popup(Qt.Key.Key_Down, Qt.Key.Key_Return)
    QApplication.sendEvent(
        coded,
        QContextMenuEvent(QContextMenuEvent.Reason.Keyboard, QPoint(5, 5), coded.mapToGlobal(QPoint(5, 5))),
    )
    env.idle()
    assert env.on_context_page() and probe.requests[asked_before_menu:] == [built.requests["b"]]
    env.expect_shown("b")
    QTest.keyClick(preview.body, Qt.Key.Key_Escape)
    env.idle()

    # 13. Double-click on a row still goes to the passage and does not open the overview.
    asked_before_double = len(probe.requests)
    click_row(env, "e", double=True)
    settle_navigation(env, "a", "e")
    assert not env.on_context_page() and len(probe.requests) == asked_before_double

    # The invariants of the whole run.
    assert probe.max_in_flight == 1 and all(isinstance(r, LoadQuotationContext) for r in probe.requests)
    assert (
        project_bytes(built.path) == bytes_before
        and sorted(p.name for p in built.path.parent.iterdir()) == files_before
    )
    assert w.banner_kind not in ("error", "refusal") and w._context_dialog is None


def test_the_same_journey_with_the_mouse(env: Env) -> None:
    w, coded, preview, built = env.window, env.coded, env.preview, env.built
    probe = Probe(w)
    env.focus_list()
    click_row(env, "a")
    env.idle()
    assert env.selected() == "a" and probe.requests == []
    alt_enter(coded)
    env.idle()
    env.expect_shown("a")

    click_row(env, "b")  # the overview follows the mouse selection
    assert state_of(preview) is ContextPreviewState.LOADING and preview.source_text() == ""
    env.idle()
    env.expect_shown("b")
    assert probe.requests == [built.requests["a"], built.requests["b"]]

    seen: dict[str, Any] = {}

    def close_with_mouse(dialog: ContextDialog) -> None:
        activate(dialog)
        seen["text"] = dialog.source_text()
        click_button(dialog.close_button)
        seen["closed"] = not dialog.isVisible()

    modal = Modal(w, close_with_mouse).run(lambda: click_button(preview.expand_button))
    env.settle()
    assert modal.opened == 1 and seen["closed"] and seen["text"] == oracle(built.expected["b"])
    assert w.focusWidget() is preview.expand_button and env.selected() == "b" and env.on_context_page()

    def go_with_mouse(dialog: ContextDialog) -> None:
        activate(dialog)
        click_button(dialog.go_button)

    Modal(w, go_with_mouse).run(lambda: click_button(preview.expand_button))
    settle_navigation(env, "a", "b")
    assert len(probe.requests) == 2 and env.on_context_page()

    document_before = w._binding.document_id if w._binding is not None else None
    QTest.mouseDClick(preview.body.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(10, 5))
    env.settle()  # a double-click in the overview selects a word, it never navigates
    assert w._binding is not None and w._binding.document_id == document_before and env.on_context_page()
    assert len(probe.requests) == 2

    click_row(env, "e", double=True)  # the selection changes first (the overview follows), then the passage is shown
    settle_navigation(env, "a", "e")
    env.idle()
    env.expect_shown("e")
    w.show_retrieval_tab()
    ensure_active(env)
    click_button(preview.back_button)
    env.idle()
    assert not env.on_context_page() and w.focusWidget() is coded and env.selected() == "e"


def test_a_historical_quotation_is_read_expanded_but_never_navigated_to(env: Env) -> None:
    w, coded, preview = env.window, env.coded, env.preview
    probe = Probe(w)
    press_to(env, "old")
    alt_enter(coded)
    env.idle()
    env.expect_shown("old")
    assert not preview.navigation_enabled and preview.expand_enabled
    assert preview.go_button.toolTip() == cp.GO_HINT_HISTORICAL
    binding = w._binding
    path = tab_until(env, preview.expand_button)
    assert "contextGoToQuotation" not in path  # Tab skips the disabled "Ir a la cita"
    seen: dict[str, Any] = {}

    def read(dialog: ContextDialog) -> None:
        activate(dialog)
        seen["go_visible"] = dialog.go_button.isVisibleTo(dialog)
        seen["range"] = dialog.range_label.text()
        seen["text"] = dialog.source_text()
        QTest.keyClick(dialog.reader.body, Qt.Key.Key_Tab)
        seen["tab_to_close"] = dialog.focusWidget() is dialog.close_button
        QTest.keyClick(dialog.close_button, Qt.Key.Key_Space)

    Modal(w, read).run(lambda: QTest.keyClick(preview.expand_button, Qt.Key.Key_Space))
    env.idle()
    assert not seen["go_visible"] and seen["tab_to_close"] and seen["text"] == oracle(env.built.expected["old"])
    assert cp.HISTORICAL_REVISION in seen["range"] and cp.HISTORICAL_NOTICE in seen["range"]
    assert w._binding is binding and w._target is None and probe.requests == [env.built.requests["old"]]
    env.expect_shown("old")


def test_closing_and_reopening_the_project_invalidates_every_old_context(env: Env, prompts: FakePrompts) -> None:
    w, coded, preview, built = env.window, env.coded, env.preview, env.built
    press_to(env, "mid")
    alt_enter(coded)
    env.idle()
    env.expect_shown("mid")
    generation = w._generation
    seen: dict[str, Any] = {}

    def close_the_project(dialog: ContextDialog) -> None:
        activate(dialog)
        w.action_close.trigger()  # a real worker round trip while the dialog's own event loop runs
        env.wait(lambda: not w._project_open)
        seen["dismissed"], seen["visible"] = dialog.dismissed, dialog.isVisible()

    Modal(w, close_the_project).run(preview.expand_button.click)
    env.idle()
    assert seen["dismissed"] and not seen["visible"] and w._context_dialog is None
    assert not w._project_open and state_of(preview) is ContextPreviewState.EMPTY
    assert preview.source_text() == "" and not preview.expand_enabled and w._context_shown is None
    assert not env.on_context_page()
    prompts.open = built.path
    w.action_open.trigger()
    env.wait(lambda: w.idle and w.documents.count() == 3)
    assert w._generation > generation
    assert w.codes.select_code(built.code)
    env.wait(lambda: w.idle and coded.count() == len(built.ids))
    assert state_of(preview) is ContextPreviewState.EMPTY and preview.source_text() == ""  # nothing of the old session
    press_to(env, "mid")
    alt_enter(coded)
    assert state_of(preview) is ContextPreviewState.LOADING and preview.source_text() == ""
    env.idle()
    env.expect_shown("mid")
    assert preview.expand_enabled


@pytest.mark.parametrize("damage", ["integrity", "stale"])
def test_stored_damage_and_a_stale_reference_are_reported_differently_through_the_real_flow(
    damage: str, qapp: QApplication, window: MainWindow, prompts: FakePrompts, wait: Wait, tmp_path: Path
) -> None:
    fresh = build(tmp_path / damage)
    e = Env(window, prompts, qapp, wait, fresh)
    e.open()
    if damage == "integrity":  # the stored snapshot no longer matches the revision text: the project is damaged
        fresh.raw(("UPDATE quotation SET text_snapshot = upper(text_snapshot) WHERE id = ?", (fresh.ids["a"],)))
    else:  # the quotation was removed by something else after the list was shown: a stale reference
        fresh.raw(
            ("DELETE FROM coding WHERE quotation_id = ?", (fresh.ids["a"],)),
            ("DELETE FROM quotation WHERE id = ?", (fresh.ids["a"],)),
        )
    press_to(e, "a")
    alt_enter(e.coded)
    e.idle()
    text = e.preview.message_text()
    assert state_of(e.preview) is ContextPreviewState.FAILURE and e.preview.source_text() == ""
    assert not e.preview.expand_enabled and not e.preview.navigation_enabled
    assert PHRASES["a"] not in e.preview.body.toPlainText()  # no research text in a failure message
    if damage == "integrity":
        assert messages.CONTEXT_INTEGRITY in text and messages.CONTEXT_STALE_REFERENCE not in text
        assert window.banner_kind == "error"
    else:
        assert messages.CONTEXT_STALE_REFERENCE in text and messages.CONTEXT_INTEGRITY not in text
        assert window.banner_kind in ("refusal", "error")
    press_to(e, "b")  # a healthy quotation of the same project is unaffected, and nothing of the failure remains
    e.expect_shown("b")
    assert e.preview.expand_button.isEnabled() and e.preview.message_text() == ""


def test_the_retrieval_details_remain_reachable_from_the_list_menu_beside_the_context_entry(
    qapp: QApplication, wait: Wait, built_project: Built
) -> None:
    """A9.2f: the details window (the real one, through the real keyboard menu) still opens, reads, tabs to Cerrar
    and closes with Escape, with the context overview open, and the overview is untouched afterwards."""
    prompts = RealDetails()
    window = MainWindow(prompts=prompts)
    try:
        e = Env(window, prompts, qapp, wait, built_project)
        e.open()
        press_to(e, "a")
        alt_enter(e.coded)
        e.idle()
        e.expect_shown("a")
        probe = Probe(window)
        e.focus_list()
        seen: dict[str, Any] = {}

        def details(modal: Any) -> None:
            seen["is_details"] = isinstance(modal, _RetrievalDetailsDialog)
            if not seen["is_details"]:
                return
            seen["read_only"] = modal.text.isReadOnly()
            seen["text"] = modal.text.toPlainText()
            seen["focus_on_text"] = QApplication.focusWidget() is modal.text
            QTest.keyClick(modal.text, Qt.Key.Key_Tab)
            seen["tab_to_close"] = QApplication.focusWidget() is modal.close_button
            QTest.keyClick(modal, Qt.Key.Key_Escape)

        def choose_details_in_the_menu() -> None:
            popup = QApplication.activePopupWidget()
            assert isinstance(popup, QMenu)
            enabled = [a.text() for a in popup.actions() if a.isEnabled()]
            seen["enabled"] = enabled
            for _ in range(enabled.index(messages.RETRIEVAL_DETAILS) + 1):
                QTest.keyClick(popup, Qt.Key.Key_Down)
            QTest.keyClick(popup, Qt.Key.Key_Return)

        prompts.step = details
        QTimer.singleShot(50, choose_details_in_the_menu)
        QApplication.sendEvent(  # what the Menu key delivers
            e.coded,
            QContextMenuEvent(QContextMenuEvent.Reason.Keyboard, QPoint(5, 5), e.coded.mapToGlobal(QPoint(5, 5))),
        )
        prompts.step = None
        e.settle()
        assert seen["enabled"][0] == messages.VIEW_QUOTATION_CONTEXT and messages.RETRIEVAL_DETAILS in seen["enabled"]
        assert seen["is_details"] and seen["read_only"] and seen["focus_on_text"] and seen["tab_to_close"]
        assert seen["text"] and len(prompts.retrieval_details_shown) == 1
        assert QApplication.activeModalWidget() is None and probe.requests == []  # nothing asked of the worker
        assert window.focusWidget() is e.coded and e.on_context_page()
        e.expect_shown("a")  # the overview is exactly as it was
        assert e.preview.expand_enabled
    finally:
        window.close()
        assert window.worker.isFinished()
        window.deleteLater()
        qapp.processEvents()


# --- a stored project with the awkward texts ------------------------------------------------------------------------

FILL = "relleno de texto corriente " * 24  # 648 code points: both sides of every quotation are full
LONG_NAME = (
    "Entrevista a la comunidad rural sobre la gesti\u00f3n del agua y la educaci\u00f3n en el cant\u00f3n, "
    "segunda ronda de grabaci\u00f3n con ni\u00f1as, ni\u00f1os y personas mayores (versi\u00f3n corregida y revisada)"
)
HAN = "\N{CJK UNIFIED IDEOGRAPH-6F22}"
FAMILY = "\N{MAN}\N{ZERO WIDTH JOINER}\N{WOMAN}\N{ZERO WIDTH JOINER}\N{GIRL}"
PIECES = {
    "short": "frase breve",
    "lines": "primera linea\nsegunda linea\n\ntercera tras una linea vacia",
    "astral": "emoji \N{GRINNING FACE} y gotico \N{GOTHIC LETTER AHSA} fin",
    "nfd": "cafe\N{COMBINING ACUTE ACCENT} nin\N{COMBINING TILDE}o",
    "nfc": "caf\u00e9 ni\u00f1o",
    "zwj": "familia " + FAMILY + " unida",
    "nbsp": "precio:\N{NO-BREAK SPACE}42\N{NO-BREAK SPACE}euros",
    "mid": ("trescientos puntos de codigo " * 12)[:300],
    "big": ("cita extensa de cinco mil puntos de codigo. " * 120)[:5000],
}
CRLF_LINES = ("primera linea de la entrevista", "segunda linea con saltos", "", "cuarta linea tras el espacio")
MATRIX_KEYS = (*PIECES, "split_start", "split_end", "inside_zwj", "crlf", "cjk")


@dataclass
class Matrix:
    built: Built
    #: key -> (stored text of the quotation's revision, start, end): the independent source of every expectation.
    slices: dict[str, tuple[str, int, int]]


def build_matrix(folder: Path) -> Matrix:
    folder.mkdir(parents=True, exist_ok=True)
    sources = folder / "fuentes"
    sources.mkdir(exist_ok=True)
    path = folder / "matriz.aspicio"
    created = ProjectSession.create(path, project_name="Matriz sintetica", author_name="Autora sintetica")
    assert isinstance(created, SessionOpened), created
    session = created.session
    try:
        code = commands.create_code(session, "Tema")
        other = commands.create_code(session, "Otro")
        ids: dict[str, Any] = {}
        slices: dict[str, tuple[str, int, int]] = {}

        def quote(key: str, text: str, doc: Any, start: int, end: int) -> None:
            slices[key] = (text, start, end)
            ids[key] = commands.create_quotation(session, doc, start, end).quotation_id

        text_u = FILL.join(["", *PIECES.values(), ""])
        (sources / "u.txt").write_bytes(text_u.encode())
        doc_u = commands.import_text_document(session, sources / "u.txt", name=LONG_NAME).document_id
        stored_u = current_revision_text(session, doc_u).text
        assert stored_u == text_u  # LF source: nothing canonicalized
        for key, piece in PIECES.items():
            start = stored_u.index(piece)
            quote(key, stored_u, doc_u, start, start + len(piece))
        start = stored_u.index("\N{COMBINING ACUTE ACCENT} nin")  # the quotation starts inside the cluster "e + acute"
        quote("split_start", stored_u, doc_u, start, start + 6)
        start = stored_u.index("cafe\N{COMBINING ACUTE ACCENT}")  # and ends between "e" and its acute accent
        quote("split_end", stored_u, doc_u, start, start + 4)
        start = stored_u.index(FAMILY) + 2  # from the second code point of the family (after MAN + ZWJ)...
        quote("inside_zwj", stored_u, doc_u, start, start + 2)  # ... WOMAN + ZWJ: both ends inside one cluster
        crlf = FILL + "\r\n".join(CRLF_LINES) + FILL
        (sources / "v.txt").write_bytes(crlf.encode())
        doc_v = commands.import_text_document(session, sources / "v.txt", name="Texto con CRLF").document_id
        stored_v = current_revision_text(session, doc_v).text
        assert "\r" not in stored_v and "\n".join(CRLF_LINES) in stored_v  # ADR-003: the only canonicalization
        start = stored_v.index(CRLF_LINES[0])
        quote("crlf", stored_v, doc_v, start, start + len("\n".join(CRLF_LINES)))
        (sources / "w.txt").write_bytes((HAN * 6000).encode())
        doc_w = commands.import_text_document(session, sources / "w.txt", name="Texto continuo").document_id
        quote("cjk", HAN * 6000, doc_w, 3000, 3010)
        for quotation_id in ids.values():
            commands.apply_code(session, quotation_id, code)
        views = {v.quotation_id: v for v in coded_quotations(session, code)}
        requests: dict[str, LoadQuotationContext] = {}
        expected = {}
        for key, quotation_id in ids.items():
            view = views[quotation_id]
            anchor = CpRange(view.revision_id, view.revision_text_sha256, view.start, view.end)
            requests[key] = LoadQuotationContext(quotation_id, anchor)
            expected[key] = quotation_context(session, quotation_id, anchor)
        first = current_revision_text(session, doc_u)
        built = Built(
            path,
            code,
            other,
            {"a": doc_u, "b": doc_v, "c": doc_w},
            ids,
            requests,
            expected,
            first.revision_id,
            RevisionId(first.revision_id),
        )
        return Matrix(built, slices)
    finally:
        session.close()


@pytest.fixture(scope="module")
def matrix_project(tmp_path_factory: pytest.TempPathFactory) -> Matrix:
    return build_matrix(tmp_path_factory.mktemp("matriz_unicode"))


@pytest.fixture
def matrix(
    window: MainWindow, qapp: QApplication, prompts: FakePrompts, wait: Wait, matrix_project: Matrix
) -> tuple[Env, Matrix]:
    e = Env(window, prompts, qapp, wait, matrix_project.built)
    e.open()
    return e, matrix_project


def displayed(context_text: str) -> str:
    """The text a block-based document holds for ``context_text``: LF becomes the block separator U+2029."""
    return context_text.replace("\n", "\u2029")


@pytest.mark.parametrize("key", MATRIX_KEYS)
def test_a_stored_context_is_shown_exactly_in_the_overview_and_the_expanded_window(
    matrix: tuple[Env, Matrix], key: str
) -> None:
    env, project = matrix
    stored, start, end = project.slices[key]
    context = env.built.expected[key]
    # Independent of the application's own slicing: the verified DTO is the stored text cut at the anchor and its edges.
    assert context.text == stored[start:end] and context.is_current_revision
    before = stored[context.before.edge : start] if context.before.status is SideStatus.AVAILABLE else ""
    after = stored[end : context.after.edge] if context.after.status is SideStatus.AVAILABLE else ""
    assert context.before.text == before and context.after.text == after
    whole = before + stored[start:end] + after
    env.open_preview(key)
    env.expect_shown(key)
    assert env.preview.source_text() == expected_raw_text(whole) == displayed(whole)  # no normalization, nothing else
    assert len(env.preview.source_text()) == len(whole)  # no extra or lost code unit, whatever the form
    # The quotation, and only it, carries the mark (bold and underlined); it holds the stored characters.
    assert marked_text(env.preview.body) == displayed(stored[start:end])
    seen: dict[str, Any] = {}

    def interact(dialog: ContextDialog) -> None:
        activate(dialog)
        seen["text"] = dialog.source_text()
        seen["labels"] = (dialog.title_label.text(), dialog.range_label.text(), dialog.notes_label.text())
        seen["scroll"] = dialog.reader.body.verticalScrollBar().maximum()

    Modal(env.window, interact).run(env.preview.expand_button.click)
    assert seen["text"] == expected_raw_text(whole)
    name = env.window._document_names[context.document_id]
    description = cp.describe_context(context, name)
    assert seen["labels"] == (description.title, description.range_text, description.notes)
    assert description.title.endswith(name)  # the whole, long Spanish document name (never cut)


def test_split_and_unavailable_states_are_what_the_stored_text_implies(matrix: tuple[Env, Matrix]) -> None:
    env, _project = matrix
    expected = env.built.expected
    assert expected["split_start"].start_split is SplitStatus.SPLIT
    assert expected["split_end"].end_split is SplitStatus.SPLIT
    assert (
        expected["inside_zwj"].start_split is SplitStatus.SPLIT
        and expected["inside_zwj"].end_split is SplitStatus.SPLIT
    )
    assert expected["short"].start_split is SplitStatus.NOT_SPLIT
    cjk = expected["cjk"]
    assert cjk.before.status is SideStatus.UNAVAILABLE and cjk.after.status is SideStatus.UNAVAILABLE
    assert cjk.start_split is SplitStatus.UNDETERMINED and cjk.end_split is SplitStatus.UNDETERMINED
    for key in ("split_start", "inside_zwj", "cjk"):
        env.open_preview(key)
        env.expect_shown(key)
        notes = env.preview.body.accessibleDescription()
        context = expected[key]
        assert cp.SPLIT_TEXT[context.start_split] in notes and cp.SPLIT_TEXT[context.end_split] in notes
        if key == "cjk":
            assert notes.count(cp.SIDE_UNAVAILABLE) == 2  # both sides said to be unavailable, none filled in
        QTest.keyClick(env.preview.body, Qt.Key.Key_Escape)
        env.idle()


def test_the_overview_keeps_nfd_nfc_and_nbsp_apart(matrix: tuple[Env, Matrix]) -> None:
    env, _project = matrix
    env.open_preview("nfd")
    nfd = env.preview.source_text()
    env.select("nfc")
    env.expect_shown("nfc")
    nfc = env.preview.source_text()
    assert "cafe\N{COMBINING ACUTE ACCENT}" in nfd and "caf\u00e9" not in nfd
    assert "caf\u00e9" in nfc and "cafe\N{COMBINING ACUTE ACCENT}" not in nfc
    assert unicodedata.normalize("NFC", nfd) != nfd  # the NFD spelling was not composed on the way
    env.select("nbsp")
    env.expect_shown("nbsp")
    shown = env.preview.source_text()
    assert shown.count("\N{NO-BREAK SPACE}") == 2 and "precio:\N{NO-BREAK SPACE}42\N{NO-BREAK SPACE}euros" in shown


@pytest.mark.parametrize("key", ["short", "mid", "big"])
def test_short_medium_and_long_quotations_are_read_whole(matrix: tuple[Env, Matrix], key: str) -> None:
    env, project = matrix
    length = len(project.slices[key][0][project.slices[key][1] : project.slices[key][2]])
    assert {"short": 11, "mid": 300, "big": 5000}[key] == length
    env.open_preview(key)
    env.expect_shown(key)
    body = env.preview.body
    if key == "big":
        # Scrollable in the overview: PageDown moves, and everything remains reachable (no truncation, no ellipsis).
        body.setFocus(Qt.FocusReason.OtherFocusReason)
        QTest.keyClick(body, Qt.Key.Key_PageDown)
        assert body.verticalScrollBar().value() > 0 or body.verticalScrollBar().maximum() == 0
        assert "\u2026" not in env.preview.source_text()
    assert body.horizontalScrollBar().maximum() == 0 and not body.horizontalScrollBar().isVisible()


def test_enter_and_double_click_on_historical_revision_row_refuse_visibly_without_reanchoring(env: Env) -> None:
    """Verify Enter and double-click on a historical-revision row in Citas codificadas refuse visibly without
    re-anchoring or mutating project state (A9 closing checklist item C6)."""
    w, coded, built = env.window, env.coded, env.built
    bytes_before = project_bytes(built.path)
    files_before = sorted(p.name for p in built.path.parent.iterdir())
    assert not built.expected["old"].is_current_revision
    assert built.old_revision != built.new_revision

    read_only_requests = {
        "OpenProject",
        "LoadDocuments",
        "LoadCodes",
        "LoadAuthors",
        "LoadGroups",
        "LoadAttributes",
        "LoadDocumentAttributes",
        "LoadFilterOptions",
        "LoadRetrievalOptions",
        "LoadCodeRetrieval",
        "LoadFilteredCodeRetrieval",
        "LoadDocument",
        "LoadQuotationContext",
    }

    def assert_historical_refusal() -> None:
        env.wait(lambda: w.idle and w._binding is not None and w._binding.document_id == built.documents["b"])
        env.settle()
        assert w.center_tabs.currentWidget() is w.text_view
        assert w._binding is not None and w._binding.revision_id == built.new_revision
        assert w.banner.isVisible()
        assert w.banner_kind == "warning"
        assert w.banner.text() == messages.QUOTATION_NOT_SHOWN
        assert highlighted_text(w) == []
        item = w.document_quotations.currentItem()
        assert item is not None and item.data(ID_ROLE) == built.ids["old"]
        assert "participante fue claro" not in w.banner.text()

    # Path A: keyboard Enter (Key_Return) on the historical-revision row.
    w.show_retrieval_tab()
    press_to(env, "old")
    QTest.keyClick(coded, Qt.Key.Key_Return)
    assert_historical_refusal()

    # Reset banner and move to a current-revision quotation in another document before Path B.
    w._show("none", "")
    w.show_retrieval_tab()
    press_to(env, "a")
    QTest.keyClick(coded, Qt.Key.Key_Return)
    settle_navigation(env, "a", "a")
    assert w.banner.text() == ""
    assert w.banner_kind == "none"

    # Path B: mouse double-click on the historical-revision row.
    click_row(env, "old", double=True)
    assert_historical_refusal()

    assert project_bytes(built.path) == bytes_before
    assert sorted(p.name for p in built.path.parent.iterdir()) == files_before
    assert {rtype for _rid, rtype, _state in w.request_log} <= read_only_requests
