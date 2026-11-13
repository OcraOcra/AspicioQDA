"""Stage A9.3c2b3: the expanded quotation context window "Ampliar contexto" (synthetic data only).

The bottom ``ContextPreview`` stays the overview; its new **Ampliar contexto** control opens a modal, read-only dialog
for the very ``QuotationContext`` the main window already verified and shows. What is pinned here:

* the control (compact, in the existing action row, tab order last, full accessible name and tooltip) and when it is
  enabled: only while a verified context is on screen, and only while that context is still the current selection;
* the dialog shows exactly what the overview shows (the same exact-text path), with the document label, range,
  revision label, side and split states, for current and historical revisions, UNAVAILABLE sides and UNDETERMINED
  splits, astral characters, ZWJ sequences, combining marks, NBSP and LF;
* opening it issues no request, reads nothing, writes nothing and changes neither the selection nor the page;
* keyboard: focus on the text, Ctrl+A / Ctrl+C / arrows / Page Down, Escape and **Cerrar**, focus restoration;
* **Ir a la cita** only for a current revision, closing the dialog first and revalidating before the existing
  id-based navigation; never for a historical revision;
* lifecycle: the dialog is dismissed, without navigation and without keeping the context, when the selection, the
  project generation, the sequence or the project itself changes while its modal event loop runs;
* geometry: no window metric changes (offscreen and native), the dialog fits the usable screen, long text scrolls.

Modal tests run the dialog's event loop for real: a timer inside it interacts and closes it, and a guard timer rejects
a dialog that would hang. The expected contexts are those of the A9.3c2b2 synthetic project.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from typing import Any

import pytest
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton
from tests.ui.test_ui_a93c2a_context_preview import make_context
from tests.ui.test_ui_a93c2b1_context_stack import geometry
from tests.ui.test_ui_a93c2b2_live_context import (
    PHRASES,
    SIZES,
    Built,
    Env,
    Probe,
    alt_enter,
    build,
    context_replies,
    oracle,
    settle,
)
from tests.ui.test_ui_attributes import Held

from aspicioqda.text.context import SideStatus, SplitStatus
from aspicioqda.ui import context_dialog as cd
from aspicioqda.ui import context_preview as cp
from aspicioqda.ui.context_dialog import ContextDialog
from aspicioqda.ui.context_preview import ContextPreviewState
from aspicioqda.ui.main_window import ID_ROLE, MainWindow
from aspicioqda.ui.text_bridge import expected_raw_text
from aspicioqda.ui.worker import ErrorInfo

from .conftest import FakePrompts


@pytest.fixture(scope="module")
def built_project(tmp_path_factory: pytest.TempPathFactory) -> Built:
    return build(tmp_path_factory.mktemp("contexto_ampliado"))


@pytest.fixture
def env(window: MainWindow, qapp: QApplication, prompts: FakePrompts, wait: Any, built_project: Built) -> Env:
    e = Env(window, prompts, qapp, wait, built_project)
    e.open()
    return e


type Interact = Callable[[ContextDialog], None]

ZWJ_FAMILY = "\N{MAN}\N{ZERO WIDTH JOINER}\N{WOMAN}\N{ZERO WIDTH JOINER}\N{GIRL}"
NBSP = "\N{NO-BREAK SPACE}"
COMBINED = "cafe\N{COMBINING ACUTE ACCENT} \N{GRINNING FACE}"
GUARD_MS = 8000


# --- driving the modal event loop ------------------------------------------------------------------------------------


class Modal:
    """Opens the dialog through ``trigger`` (which blocks in its event loop) and runs ``interact`` inside that loop.

    ``dialog`` is the dialog seen (``None`` when none opened); ``opened`` counts dialogs; whatever is still open after
    ``interact`` is rejected, and a guard timer rejects one that would hang."""

    def __init__(self, window: MainWindow, interact: Interact | None = None) -> None:
        self.window = window
        self.interact = interact
        self.dialog: ContextDialog | None = None
        self.opened = 0
        self.states: dict[str, Any] = {}
        self._finished = False

    def _poll(self) -> None:
        if self._finished:
            return
        dialog = self.window._context_dialog
        if dialog is None or dialog is self.dialog:
            QTimer.singleShot(5, self._poll)
            return
        self.dialog = dialog
        self.opened += 1
        try:
            if self.interact is not None:
                self.interact(dialog)
        finally:
            current = self.window._context_dialog
            if current is dialog and dialog.isVisible():
                dialog.reject()
        QTimer.singleShot(5, self._poll)

    def _guard(self) -> None:
        dialog = self.window._context_dialog
        if dialog is not None and dialog.isVisible():
            self.states["guard"] = True
            dialog.reject()

    def run(self, trigger: Callable[[], object]) -> Modal:
        QTimer.singleShot(0, self._poll)
        QTimer.singleShot(GUARD_MS, self._guard)
        try:
            trigger()
        finally:
            self._finished = True
        assert "guard" not in self.states, "the dialog hung and was rejected by the guard"
        return self


def expand(env: Env, interact: Interact | None = None) -> Modal:
    """Press the **Ampliar contexto** control with the mouse (``click``) and run ``interact`` in the dialog."""
    modal = Modal(env.window, interact)
    return modal.run(env.preview.expand_button.click)


def expand_by_method(env: Env, interact: Interact | None = None) -> Modal:
    return Modal(env.window, interact).run(env.window.expand_context)


def open_expanded(env: Env, key: str, interact: Interact | None = None) -> Modal:
    env.open_preview(key)
    env.expect_shown(key)
    return expand(env, interact)


# --- the control ---------------------------------------------------------------------------------------------------


def test_the_control_is_compact_and_named_in_the_existing_action_row(env: Env) -> None:
    preview, button = env.preview, env.preview.expand_button
    assert (
        isinstance(button, QPushButton)
        and button.text() == ""
        and not button.icon().isNull()
        and cp.EXPAND_CONTEXT == "Ampliar contexto"
    )
    assert button.accessibleName() == cp.EXPAND_CONTEXT
    assert button.toolTip() and button.accessibleDescription() == button.toolTip()
    assert button.parentWidget() is preview and button.objectName() == "contextExpand"
    layout = preview.layout()
    assert layout is not None and layout.count() == 4  # still the first row + three: no new row
    env.open_preview("a")
    row_y = {preview.go_button.y(), preview.back_button.y(), button.y()}
    assert len(row_y) == 1  # the same line as the two existing buttons
    for widget in (preview.go_button, preview.back_button, button):  # none clipped
        assert widget.geometry().right() <= preview.width()
    for widget in (preview.go_button, preview.back_button):
        assert widget.width() >= widget.sizeHint().width()
    side = preview.go_button.sizeHint().height()
    assert (button.width(), button.height()) == (side, side)  # square, no taller than the existing buttons
    assert button.iconSize().width() <= side - 6  # the icon sits inside the frame


def test_the_control_is_last_in_the_tab_order_and_leaves_the_existing_order_alone(env: Env) -> None:
    env.open_preview("a")
    order = []
    for _ in range(4):
        focus = env.window.focusWidget()
        assert focus is not None
        QTest.keyClick(focus, Qt.Key.Key_Tab)
        env.settle()
        order.append(env.window.focusWidget())
    assert order[:2] == [env.preview.go_button, env.preview.back_button]  # unchanged
    assert order[2] is env.preview.expand_button


def test_the_control_is_disabled_without_a_verified_context(env: Env) -> None:
    w, button = env.window, env.preview.expand_button
    assert not button.isEnabled()  # nothing shown yet (the attribute page is current)
    env.select("a")
    assert not button.isEnabled()
    env.open_preview("a")
    assert button.isEnabled()
    env.coded.setCurrentRow(-1)  # no selection: the preview is emptied
    env.idle()
    assert env.preview.state is ContextPreviewState.EMPTY and not button.isEnabled()
    w.action_close.trigger()
    env.wait(lambda: w.idle and not w._project_open)
    assert not button.isEnabled()


def test_the_control_is_disabled_while_loading_and_after_a_failure(env: Env) -> None:
    w, button = env.window, env.preview.expand_button
    env.select("a")
    with Held(w) as held:
        env.focus_list()
        alt_enter(env.coded)
        env.wait(lambda: len(context_replies(held)) == 1)
        assert env.preview.state is ContextPreviewState.LOADING and not button.isEnabled()
        assert modal_refused(env)  # a direct call opens nothing either
        failure = ErrorInfo("refusal", "INVALID_STORED_RECORD", None, integrity=True)
        seq = w._context_seq
        request = env.built.requests["a"]
        assert w._context_failed(seq, w._generation, request, failure) is True
        assert env.preview.state.name == "FAILURE" and not button.isEnabled()
        assert modal_refused(env)
        assert len(context_replies(held)) == 1  # the real reply is still held: nothing else shows a context
    assert not button.isEnabled()


def test_the_control_is_enabled_for_a_current_and_a_historical_context_and_disabled_when_stale(env: Env) -> None:
    button = env.preview.expand_button
    for key in ("a", "old", "cjk"):
        env.open_preview(key)
        env.expect_shown(key)
        assert button.isEnabled()
    env.select("b", idle=False)  # another selection: loading at once, never the old text under the new one
    assert env.preview.state is ContextPreviewState.LOADING and not button.isEnabled()
    env.idle()
    assert button.isEnabled()
    env.window._show_attributes_page()  # leaving the page invalidates everything
    assert not button.isEnabled()


def modal_refused(env: Env) -> bool:
    """``expand_context`` called directly opens no dialog (a guard rejects one that would block)."""
    modal = expand_by_method(env)
    return modal.opened == 0 and env.window._context_dialog is None


# --- activating it: which context, no requests, no reads, no writes -------------------------------------------------


def test_the_dialog_shows_the_verified_context_held_by_the_window(env: Env) -> None:
    w = env.window
    env.open_preview("a")
    shown = w._context_shown
    assert shown is not None
    seen: dict[str, Any] = {}

    def interact(dialog: ContextDialog) -> None:
        seen["context"] = dialog.context
        seen["text"] = dialog.source_text()
        seen["focus"] = dialog.focusWidget()
        seen["modal"] = dialog.isModal() and QApplication.activeModalWidget() is dialog
        seen["parent"] = dialog.parentWidget()
        seen["reader_is_preview"] = dialog.reader is env.preview

    modal = expand(env, interact)
    assert modal.opened == 1
    assert seen["context"] is shown.context  # the same verified object, not a copy and not a reload
    assert seen["context"] == env.built.expected["a"]
    assert seen["text"] == oracle(env.built.expected["a"])
    assert seen["modal"] and seen["parent"] is w and not seen["reader_is_preview"]
    assert modal.dialog is not None and modal.dialog.context is None  # let go of once it closed
    assert w._context_dialog is None


def test_opening_the_dialog_issues_no_request_no_read_and_changes_nothing(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    import aspicioqda.app.context as app_context
    import aspicioqda.storage.repo as repo
    import aspicioqda.text.context as text_context

    w = env.window
    env.open_preview("big")
    probe = Probe(w)
    submitted: list[object] = []
    real_submit = w._submit

    def spying_submit(request: Any, on_success: Any, on_error: Any = None) -> int | None:
        submitted.append(request)
        return real_submit(request, on_success, on_error)

    w._submit = spying_submit  # type: ignore[method-assign]

    def forbidden(*_a: Any, **_k: Any) -> None:
        raise AssertionError("the dialog must not read, query or recompute anything")

    for module, name in (
        (app_context, "quotation_context"),
        (repo, "get_quotation"),
        (repo, "get_revision"),
        (repo, "get_current_revision_seq"),
        (text_context, "context_window"),
    ):
        monkeypatch.setattr(module, name, forbidden)
    monkeypatch.setattr(hashlib, "sha256", forbidden)
    path = env.built.path
    names = sorted(p.name for p in path.parent.iterdir())
    bytes_before = path.read_bytes()
    selected, row = env.selected(), env.coded.currentRow()
    page, request_log = w.bottom_stack.currentWidget(), list(w.request_log)
    geometry_before = geometry(w)
    state_before = (w.documents.currentRow(), w._target, env.preview.state, env.preview.source_text())
    modal = expand(env)
    env.idle()
    assert modal.opened == 1
    assert submitted == [] and probe.requests == [] and list(w.request_log) == request_log and not w._pending
    assert path.read_bytes() == bytes_before and sorted(p.name for p in path.parent.iterdir()) == names
    assert (env.selected(), env.coded.currentRow()) == (selected, row)
    assert w.bottom_stack.currentWidget() is page is env.preview
    assert geometry(w) == geometry_before
    assert (w.documents.currentRow(), w._target, env.preview.state, env.preview.source_text()) == state_before


def test_the_overview_is_not_moved_or_reparented_by_the_dialog(env: Env) -> None:
    w = env.window
    env.open_preview("a")
    seen: dict[str, Any] = {}

    def interact(dialog: ContextDialog) -> None:
        seen["overview_parent"] = env.preview.parentWidget()
        seen["reader_parent"] = dialog.reader.parentWidget()
        seen["overview_text"] = env.preview.source_text()

    expand(env, interact)
    assert seen["overview_parent"] is w.bottom_stack and seen["reader_parent"] is not w.bottom_stack
    assert seen["overview_text"] == oracle(env.built.expected["a"])
    env.expect_shown("a")


# --- exact text, labels and states ---------------------------------------------------------------------------------


@pytest.mark.parametrize("key", ["a", "b", "e", "mid", "big", "old", "new", "cjk"])
def test_the_dialog_text_is_exactly_what_the_overview_shows(env: Env, key: str) -> None:
    seen: dict[str, Any] = {}

    def interact(dialog: ContextDialog) -> None:
        seen["text"] = dialog.source_text()
        seen["overview"] = env.preview.source_text()
        seen["labels"] = (dialog.title_label.text(), dialog.range_label.text(), dialog.notes_label.text())
        seen["all_labels_visible"] = all(label.isVisible() for label in (dialog.range_label, dialog.notes_label))

    open_expanded(env, key, interact)
    expected = env.built.expected[key]
    assert seen["text"] == oracle(expected) == seen["overview"]
    description = cp.describe_context(expected, env.window._document_names[expected.document_id])
    assert seen["labels"] == (description.title, description.range_text, description.notes)
    assert seen["all_labels_visible"]


def test_the_quotation_is_bold_and_underlined_and_nothing_else_is(env: Env) -> None:
    seen: dict[str, Any] = {}

    def interact(dialog: ContextDialog) -> None:
        marked = ""
        block = dialog.reader.body.document().begin()
        while block.isValid():
            iterator = block.begin()
            while not iterator.atEnd():
                fragment = iterator.fragment()
                fmt = fragment.charFormat()
                if fmt.fontUnderline() and fmt.fontWeight() >= 700:
                    marked += fragment.text()
                iterator += 1
            block = block.next()
        seen["marked"] = marked

    open_expanded(env, "b", interact)
    assert seen["marked"] == PHRASES["b"]


@pytest.mark.parametrize(
    ("before", "quotation", "after"),
    [
        ("antes ", ZWJ_FAMILY + " y " + COMBINED, " despues"),  # ZWJ sequence, combining mark, astral
        ("a" + NBSP + "b ", "x" + NBSP + NBSP + "y", NBSP + "fin"),  # NBSP stays NBSP
        ("linea uno\nlinea dos ", "cita\ncon salto", "\notra linea\n"),  # LF becomes a block separator, no more
        ("", "solo la cita", ""),
    ],
)
def test_exact_unicode_text_in_the_dialog_for_synthetic_contexts(
    qapp: QApplication, before: str, quotation: str, after: str
) -> None:
    context = make_context(before, quotation, after, start=len(before) + 4)
    dialog = ContextDialog(None, context, "Documento", can_navigate=False)
    try:
        assert dialog.source_text() == expected_raw_text(before + quotation + after)
        assert before.replace("\n", "\u2029") in dialog.source_text() or not before
        if NBSP in quotation:
            assert NBSP in dialog.source_text()
        assert dialog.reader.state is ContextPreviewState.CONTEXT
    finally:
        dialog.reject()
        dialog.deleteLater()


def test_a_text_qt_cannot_hold_exactly_is_not_shown_approximately(qapp: QApplication) -> None:
    context = make_context("antes\rmas ", "cita", " despues")  # a lone CR is a separator for Qt: not exact
    dialog = ContextDialog(None, context, "Documento", can_navigate=True)
    try:
        assert dialog.reader.state is ContextPreviewState.FAILURE and dialog.source_text() == ""
        assert dialog.reader.message_text() == cp.NOT_EXACT_TEXT
        assert not dialog.go_button.isVisibleTo(dialog)  # nothing to go to when nothing is shown
        assert not dialog.range_label.isVisibleTo(dialog)
    finally:
        dialog.deleteLater()


def test_unavailable_sides_and_undetermined_splits_are_explicit(env: Env) -> None:
    seen: dict[str, Any] = {}

    def interact(dialog: ContextDialog) -> None:
        seen["notes"] = dialog.notes_label.text()
        seen["text"] = dialog.source_text()

    open_expanded(env, "cjk", interact)
    expected = env.built.expected["cjk"]
    assert expected.before.status is SideStatus.UNAVAILABLE and expected.after.status is SideStatus.UNAVAILABLE
    assert expected.start_split is SplitStatus.UNDETERMINED and expected.end_split is SplitStatus.UNDETERMINED
    assert seen["notes"].count(cp.SIDE_UNAVAILABLE) == 2
    assert seen["notes"].count(cp.SPLIT_TEXT[SplitStatus.UNDETERMINED]) == 2
    assert seen["text"] == expected_raw_text(expected.text)  # only the quotation: nothing invented for the sides


def test_the_labels_name_the_document_the_range_and_the_revision(env: Env) -> None:
    seen: dict[str, Any] = {}

    def interact(dialog: ContextDialog) -> None:
        seen["title"], seen["range"] = dialog.title_label.text(), dialog.range_label.text()
        seen["names"] = (dialog.title_label.accessibleName(), dialog.range_label.accessibleName())

    open_expanded(env, "mid", interact)
    anchor = env.built.expected["mid"].anchor
    assert seen["title"].endswith(env.window._document_names[env.built.documents["a"]])  # the whole label, not elided
    assert f"Puntos de c\u00f3digo {anchor.start} a {anchor.end} (fin excluido)" in seen["range"]
    assert cp.CURRENT_REVISION in seen["range"] and seen["names"] == (seen["title"], seen["range"])


def test_a_historical_revision_is_labelled_as_earlier_and_never_offers_navigation(env: Env) -> None:
    seen: dict[str, Any] = {}

    def interact(dialog: ContextDialog) -> None:
        seen["range"] = dialog.range_label.text()
        seen["go_visible"] = dialog.go_button.isVisibleTo(dialog)
        seen["text"] = dialog.source_text()

    open_expanded(env, "old", interact)
    expected = env.built.expected["old"]
    assert not expected.is_current_revision
    assert cp.HISTORICAL_REVISION in seen["range"] and cp.HISTORICAL_NOTICE in seen["range"]
    assert not seen["go_visible"] and seen["text"] == oracle(expected)  # the historical text, exactly


# --- keyboard and focus --------------------------------------------------------------------------------------------


def test_the_text_has_the_focus_and_the_keyboard_reads_selects_and_copies_it(env: Env) -> None:
    seen: dict[str, Any] = {}
    quotation = PHRASES["a"]

    def interact(dialog: ContextDialog) -> None:
        body = dialog.reader.body
        seen["focus"] = dialog.focusWidget() is body
        seen["read_only"] = body.isReadOnly()
        QApplication.clipboard().clear()
        QTest.keyClick(body, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        seen["selected"] = body.textCursor().selectedText()
        QTest.keyClick(body, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
        seen["clipboard"] = QGuiApplication.clipboard().text()
        QTest.keyClick(body, Qt.Key.Key_Home, Qt.KeyboardModifier.ControlModifier)
        QTest.keyClick(body, Qt.Key.Key_Right, Qt.KeyboardModifier.ShiftModifier)
        seen["one_char"] = body.textCursor().selectedText()

    open_expanded(env, "a", interact)
    full = env.built.expected["a"].before.text + quotation + env.built.expected["a"].after.text
    assert seen["focus"] and seen["read_only"]
    assert seen["selected"] == full  # Ctrl+A selects the displayed source text
    assert seen["clipboard"] == full  # Ctrl+C copies it exactly (no LF in this fixture)
    assert seen["one_char"] == full[0]


def test_page_down_and_the_arrows_scroll_a_long_context(env: Env) -> None:
    seen: dict[str, Any] = {}

    def interact(dialog: ContextDialog) -> None:
        body = dialog.reader.body
        bar = body.verticalScrollBar()
        seen["max"] = bar.maximum()
        QTest.keyClick(body, Qt.Key.Key_Home, Qt.KeyboardModifier.ControlModifier)
        top = bar.value()
        QTest.keyClick(body, Qt.Key.Key_PageDown)
        seen["after_page"] = bar.value()
        QTest.keyClick(body, Qt.Key.Key_End, Qt.KeyboardModifier.ControlModifier)
        seen["bottom"] = (bar.value(), bar.maximum())
        seen["top"] = top

    open_expanded(env, "big", interact)
    assert seen["max"] > 0 and seen["after_page"] > seen["top"] and seen["bottom"][0] == seen["bottom"][1]


def test_escape_closes_the_dialog_and_returns_the_focus_to_the_launching_control(env: Env) -> None:
    w = env.window
    env.open_preview("a")
    button = env.preview.expand_button
    button.setFocus(Qt.FocusReason.OtherFocusReason)
    env.settle()
    selected, page = env.selected(), w.bottom_stack.currentWidget()

    def interact(dialog: ContextDialog) -> None:
        QTest.keyClick(dialog.reader.body, Qt.Key.Key_Escape)

    modal = expand(env, interact)
    env.settle()
    assert modal.opened == 1 and w._context_dialog is None
    assert w.focusWidget() is button and button.isEnabled()
    assert env.selected() == selected and w.bottom_stack.currentWidget() is page
    env.expect_shown("a")  # the overview is exactly as it was


def test_the_close_button_closes_and_tab_goes_from_the_text_to_it(env: Env) -> None:
    seen: dict[str, Any] = {}

    def interact(dialog: ContextDialog) -> None:
        assert not dialog.go_button.isVisibleTo(dialog)  # a historical context: nothing to go to
        QTest.keyClick(dialog.reader.body, Qt.Key.Key_Tab)
        seen["after_tab"] = dialog.focusWidget()
        seen["default"] = dialog.close_button.isDefault()
        seen["names"] = (dialog.close_button.text(), dialog.close_button.accessibleName())
        dialog.close_button.click()

    modal = open_expanded(env, "old", interact)
    assert modal.dialog is not None and seen["after_tab"] is modal.dialog.close_button
    assert seen["default"] and seen["names"] == ("Cerrar", "Cerrar")
    assert env.window._context_dialog is None


def test_activating_the_control_with_the_keyboard(env: Env) -> None:
    w = env.window
    env.open_preview("a")
    env.preview.expand_button.setFocus(Qt.FocusReason.OtherFocusReason)
    env.settle()
    modal = Modal(w, lambda dialog: dialog.reject())
    modal.run(lambda: QTest.keyClick(env.preview.expand_button, Qt.Key.Key_Space))
    assert modal.opened == 1
    env.settle()
    assert w.focusWidget() is env.preview.expand_button


def test_focus_goes_to_the_text_when_the_launching_control_is_no_longer_usable(env: Env) -> None:
    w = env.window
    env.open_preview("a")
    env.preview.expand_button.setFocus(Qt.FocusReason.OtherFocusReason)

    def interact(dialog: ContextDialog) -> None:
        env.preview.expand_button.setEnabled(False)  # not valid any more when the dialog ends

    expand(env, interact)
    env.settle()
    assert w.focusWidget() is not env.preview.expand_button
    assert w.focusWidget() is env.preview.body  # the preview is still the visible page: its text takes the focus


def test_enter_and_alt_enter_and_the_list_menu_are_unchanged(env: Env) -> None:
    w = env.window
    names_before = [a.text() for a in w.coded_quotations.actions()]
    env.select("a")
    env.focus_list()
    alt_enter(env.coded)
    env.idle()
    assert env.on_context_page() and w._context_dialog is None  # Alt+Enter still opens the overview, never the dialog
    assert [a.text() for a in w.coded_quotations.actions()] == names_before
    assert all("Ampliar" not in text for text in names_before)
    for widget in (w.coded_quotations, w.documents, w.codes):
        assert all("Ampliar" not in action.text() for action in widget.actions())


# --- navigation ----------------------------------------------------------------------------------------------------


class NavigationSpy:
    """Replaces the window's id-based navigation, recording the dialog's state at the moment it is called."""

    def __init__(self, window: MainWindow) -> None:
        self.window = window
        self.calls: list[tuple[str, str, bool]] = []
        real = window._navigate

        def navigate(document_id: Any, quotation_id: Any) -> None:
            dialog = window._context_dialog
            self.calls.append((document_id, quotation_id, dialog is not None and dialog.isVisible()))
            real(document_id, quotation_id)

        window._navigate = navigate  # type: ignore[method-assign]


def test_go_to_the_quotation_closes_the_dialog_first_and_uses_the_existing_navigation(env: Env) -> None:
    w = env.window
    spy = NavigationSpy(w)
    seen: dict[str, Any] = {}

    def interact(dialog: ContextDialog) -> None:
        seen["visible_button"] = dialog.go_button.isVisibleTo(dialog)
        dialog.go_button.click()

    modal = open_expanded(env, "new", interact)
    env.wait(lambda: w.idle and w._binding is not None and w._binding.document_id == env.built.documents["b"])
    assert modal.opened == 1 and seen["visible_button"]
    assert spy.calls == [(env.built.documents["b"], env.built.ids["new"], False)]  # called with no dialog showing
    assert w._context_dialog is None and w.documents.currentItem().data(ID_ROLE) == env.built.documents["b"]
    assert env.on_context_page() and env.selected() == "new"
    env.expect_shown("new")


def test_go_is_not_offered_and_never_runs_for_a_historical_revision(env: Env) -> None:
    w = env.window
    spy = NavigationSpy(w)

    def interact(dialog: ContextDialog) -> None:
        assert not dialog.go_button.isVisibleTo(dialog)
        dialog.wants_navigation = True  # even a forced request is refused: the dialog does not decide
        dialog.accept()

    open_expanded(env, "old", interact)
    env.idle()
    assert spy.calls == [] and w.documents.currentRow() == -1 and w._target is None


@pytest.mark.parametrize("what", ["sequence", "generation", "selection", "no_context", "closing"])
def test_navigation_after_the_dialog_is_revalidated(env: Env, what: str) -> None:
    w = env.window
    spy = NavigationSpy(w)

    def interact(dialog: ContextDialog) -> None:
        # change what the window shows without any signal reaching it, then ask to go
        if what == "sequence":
            w._context_seq += 1
        elif what == "generation":
            w._generation += 1
        elif what == "selection":
            env.coded.blockSignals(True)
            env.coded.setCurrentRow(env.row("e"))
            env.coded.blockSignals(False)
        elif what == "no_context":
            w._context_shown = None
        elif what == "closing":
            w._closing = True
        dialog.wants_navigation = True
        dialog.accept()

    try:
        open_expanded(env, "a", interact)
        env.settle()
        assert spy.calls == [] and w.documents.currentRow() == -1 and w._target is None
    finally:
        w._closing = False


# --- the lifecycle while the modal loop runs ----------------------------------------------------------------------


def test_a_new_selection_dismisses_the_dialog_and_keeps_no_stale_content(env: Env) -> None:
    w = env.window
    seen: dict[str, Any] = {}

    def interact(dialog: ContextDialog) -> None:
        seen["before"] = dialog.source_text()
        env.coded.setCurrentRow(env.row("b"))  # as a program (or a reply) could, while the modal loop runs
        seen["visible"] = dialog.isVisible()
        seen["context"] = dialog.context
        seen["wants"] = dialog.wants_navigation

    modal = open_expanded(env, "a", interact)
    assert modal.opened == 1 and seen["before"] == oracle(env.built.expected["a"])
    assert not seen["visible"] and seen["context"] is None and not seen["wants"]
    assert w._context_dialog is None and modal.dialog is not None and modal.dialog.dismissed
    env.idle()
    env.expect_shown("b")  # the overview follows the selection; the dialog never showed B and never reopens
    assert not env.preview.expand_button.hasFocus() or env.preview.expand_button.isEnabled()


@pytest.mark.parametrize(
    "event",
    ["invalidate", "generation", "leave_page", "project_close", "window_closing", "coded_refresh", "sequence"],
)
def test_any_loss_of_the_verified_context_dismisses_the_dialog_without_navigation(env: Env, event: str) -> None:
    w = env.window
    spy = NavigationSpy(w)
    seen: dict[str, Any] = {}

    def interact(dialog: ContextDialog) -> None:
        if event == "invalidate":
            w._invalidate_context()
        elif event == "generation":
            w._generation += 1
            w._update_actions()
        elif event == "leave_page":
            w._leave_context_page()
        elif event == "project_close":
            w.action_close.trigger()
            env.wait(lambda: not w._project_open and w.idle)
        elif event == "window_closing":
            w._closing = True
            w._update_actions()
        elif event == "coded_refresh":
            w._reload_coded(env.built.code)
            env.wait(lambda: w.idle and env.coded.count() == len(env.built.ids))
        elif event == "sequence":
            w._context_seq += 1
            w._update_actions()
        seen["context"] = dialog.context
        seen["still_open"] = dialog.isVisible()
        seen["held"] = w._context_dialog

    try:
        modal = open_expanded(env, "a", interact)
    finally:
        w._closing = False
    assert modal.opened == 1 and not seen["still_open"] and seen["context"] is None
    assert seen["held"] is None
    assert w._context_dialog is None and spy.calls == []
    banner = (w.banner_kind, w.banner.text())
    assert "contexto" not in banner[1].lower() or event == "project_close"  # no stale success or error text


def test_closing_the_project_while_the_dialog_is_open_leaves_a_consistent_closed_window(env: Env) -> None:
    w = env.window

    def interact(dialog: ContextDialog) -> None:
        w.action_close.trigger()
        env.wait(lambda: not w._project_open and w.idle)

    modal = open_expanded(env, "a", interact)
    assert modal.opened == 1 and w._context_dialog is None
    assert env.preview.state is ContextPreviewState.EMPTY and not env.preview.expand_button.isEnabled()
    assert (
        w._context_shown is None and w._context_wanted is None and w.bottom_stack.currentWidget() is w.attribute_panel
    )
    assert env.coded.count() == 0
    # focus is not restored to a control that is no longer valid, and the window keeps working
    assert w.focusWidget() is not env.preview.expand_button
    w.action_open.setEnabled(True)


def test_closing_the_main_window_while_the_dialog_is_open_dismisses_it(env: Env) -> None:
    w = env.window
    seen: dict[str, Any] = {}

    def interact(dialog: ContextDialog) -> None:
        w.close()
        seen["visible"] = dialog.isVisible()
        seen["context"] = dialog.context

    modal = open_expanded(env, "a", interact)
    assert modal.opened == 1 and not seen["visible"] and seen["context"] is None
    assert w._context_dialog is None


def test_a_second_activation_while_the_dialog_is_open_opens_no_second_dialog(env: Env) -> None:
    w = env.window
    seen: dict[str, Any] = {}

    def interact(dialog: ContextDialog) -> None:
        w.expand_context()  # re-entrancy: refused, still the same dialog
        seen["same"] = w._context_dialog is dialog
        seen["count"] = len(w.findChildren(ContextDialog))

    modal = open_expanded(env, "a", interact)
    assert modal.opened == 1 and seen["same"] and seen["count"] == 1


def test_stale_state_refuses_activation_and_disables_the_control(env: Env) -> None:
    w = env.window
    env.open_preview("a")
    seq = w._context_seq
    w._context_seq += 1  # what is shown is no longer the newest wish
    assert modal_refused(env) and not env.preview.expand_button.isEnabled()
    w._context_seq = seq
    env.preview.expand_button.setEnabled(True)
    env.coded.blockSignals(True)  # only the selection differs from the verified result
    env.coded.setCurrentRow(env.row("b"))
    env.coded.blockSignals(False)
    assert modal_refused(env) and not env.preview.expand_button.isEnabled()
    env.coded.blockSignals(True)
    env.coded.setCurrentRow(env.row("a"))
    env.coded.blockSignals(False)
    w._generation += 1  # a project generation that moved on
    env.preview.expand_button.setEnabled(True)
    assert modal_refused(env)
    w._generation -= 1


def test_a_cached_result_is_never_reopened_after_the_page_was_left(env: Env) -> None:
    w = env.window
    env.open_preview("a")
    shown = w._context_shown
    w._show_attributes_page()
    w._context_shown = shown  # even a stale reference kept by mistake
    env.preview.expand_button.setEnabled(True)
    assert modal_refused(env)


def test_the_overview_still_navigates_and_goes_back_as_before(env: Env) -> None:
    w = env.window
    env.open_preview("new")
    assert env.preview.navigation_enabled
    env.preview.go_button.click()
    env.wait(lambda: w.idle and w._binding is not None and w._binding.document_id == env.built.documents["b"])
    assert env.on_context_page()
    env.preview.back_button.click()
    env.idle()
    assert w.bottom_stack.currentWidget() is w.attribute_panel and not env.preview.expand_button.isEnabled()


# --- size, long quotations, geometry -------------------------------------------------------------------------------


def test_the_initial_size_is_a_share_of_the_usable_area_and_never_larger_than_it() -> None:
    from PySide6.QtCore import QRect

    for width, height in [(800, 600), (1024, 576), (1024, 536), (1280, 720), (1920, 1080), (3840, 2160), (500, 300)]:
        size = cd.initial_size(QRect(0, 0, width, height))
        assert size.width() <= width * cd.MAX_SHARE // 100 and size.height() <= height * cd.MAX_SHARE // 100
        assert size.width() <= cd.WIDTH_BOUNDS[1] and size.height() <= cd.HEIGHT_BOUNDS[1]
    small = cd.initial_size(QRect(0, 0, 1024, 536))
    assert small.width() >= 520 and small.height() >= 360  # multiple lines of context fit at the smallest screen


@pytest.mark.parametrize("key", ["mid", "big"])
def test_long_quotations_are_readable_and_scroll_inside_the_dialog(env: Env, key: str) -> None:
    seen: dict[str, Any] = {}

    def interact(dialog: ContextDialog) -> None:
        body = dialog.reader.body
        area = (QGuiApplication.primaryScreen() or QApplication.primaryScreen()).availableGeometry()
        seen["frame"] = dialog.frameGeometry()
        seen["area"] = area
        seen["lines"] = body.viewport().height() // body.fontMetrics().lineSpacing()
        seen["bar"] = (body.verticalScrollBar().maximum(), body.horizontalScrollBarPolicy())
        seen["viewport_width"] = body.viewport().width()
        seen["buttons_inside"] = all(
            dialog.rect().contains(button.geometry()) for button in (dialog.close_button,) if button.isVisibleTo(dialog)
        )
        seen["text"] = dialog.source_text()

    open_expanded(env, key, interact)
    assert seen["area"].contains(seen["frame"]) or seen["frame"].width() <= seen["area"].width()
    assert seen["frame"].height() <= seen["area"].height() and seen["buttons_inside"]
    assert seen["lines"] >= 6  # several lines of context at once
    assert seen["bar"][1] == Qt.ScrollBarPolicy.ScrollBarAlwaysOff  # wrapped: never a horizontal scroll
    assert seen["viewport_width"] > 300
    assert seen["text"] == oracle(env.built.expected[key])
    if key == "big":
        assert seen["bar"][0] > 0  # 5000 code points need the scroll bar


def test_the_dialog_stays_inside_the_usable_area_even_from_a_window_at_the_screen_edge(env: Env) -> None:
    w = env.window
    area = (w.screen() or QApplication.primaryScreen()).availableGeometry()
    w.move(area.right() - 100, area.bottom() - 100)  # the parent hangs off the screen
    env.settle()
    seen: dict[str, Any] = {}

    def interact(dialog: ContextDialog) -> None:
        seen["frame"] = dialog.frameGeometry()
        seen["area"] = area

    open_expanded(env, "a", interact)
    assert seen["area"].contains(seen["frame"].topLeft()) and seen["frame"].right() <= seen["area"].right() + 1
    assert seen["frame"].bottom() <= seen["area"].bottom() + 1


@pytest.mark.parametrize("size", SIZES)
def test_the_control_and_the_dialog_change_no_geometry_of_the_main_window(
    size: tuple[int, int], window: MainWindow, qapp: QApplication, prompts: Any, wait: Any, built_project: Built
) -> None:
    e = Env(window, prompts, qapp, wait, built_project)
    e.open()
    window.resize(*size)
    settle(qapp)
    window._reload_coded(built_project.code)  # the longest existing busy label first, as the b2 geometry test does
    e.idle()
    e.select("big")
    before = geometry(window)
    e.open_preview("big")
    e.expect_shown("big")
    on_context = geometry(window)
    assert on_context == before  # the new control changed nothing: window, hints, splitters, bottom area
    assert window.minimumSizeHint().width() == before["window_min_hint"][0]
    preview = e.preview
    for widget in (preview.go_button, preview.back_button, preview.expand_button):  # none clipped at this size
        assert widget.width() >= min(widget.sizeHint().width(), widget.maximumWidth())
        assert widget.x() >= 0 and widget.geometry().right() <= preview.width()
        assert (
            widget.height()
            >= (
                preview.go_button.sizeHint().height() if widget is preview.expand_button else widget.sizeHint().height()
            )
            - 1
        )
    body_before = preview.body.size()
    seen: dict[str, Any] = {}

    def interact(dialog: ContextDialog) -> None:
        seen["during"] = geometry(window)
        seen["body"] = dialog.reader.body.size()

    expand(e, interact)
    e.idle()
    assert seen["during"] == before and geometry(window) == before
    assert preview.body.size() == body_before and e.on_context_page()
    assert seen["body"].height() >= cd.BODY_MIN_HEIGHT
    for key in ("mid", "cjk", "old"):  # the same after other contexts
        e.select(key)
        e.expect_shown(key)
        expand(e)
        assert geometry(window) == before


# --- guards for the other pieces of the A9.3c2b3 module surface ---------------------------------------------------


def test_the_dialog_module_has_no_storage_worker_or_network_dependency() -> None:
    import ast
    import inspect

    source = inspect.getsource(cd)
    imported = {
        name
        for node in ast.walk(ast.parse(source))
        for name in (
            [alias.name for alias in node.names]
            if isinstance(node, ast.Import)
            else [node.module or ""]
            if isinstance(node, ast.ImportFrom)
            else []
        )
    }
    forbidden = ("storage", "sqlite3", "worker", "session", "commands", "QtNetwork", "socket", "urllib")
    assert not [name for name in imported if any(part in name for part in forbidden)]


def test_a_dismissed_dialog_cannot_be_used_to_navigate(qapp: QApplication) -> None:
    dialog = ContextDialog(None, make_context(), "Doc", can_navigate=True)
    dialog.show()
    assert dialog.go_button.isVisibleTo(dialog)
    dialog.dismiss()
    assert not dialog.isVisible() and dialog.context is None and dialog.dismissed and not dialog.wants_navigation
    dialog.deleteLater()


def test_a_page_switched_behind_the_windows_back_refuses_activation(env: Env) -> None:
    w = env.window
    env.open_preview("a")
    assert w._context_shown is not None
    w.bottom_stack.setCurrentWidget(w.attribute_panel)  # no invalidation: only the visible page differs
    env.preview.expand_button.setEnabled(True)
    assert modal_refused(env)
    assert not env.preview.expand_button.isEnabled()
    w.bottom_stack.setCurrentWidget(env.preview)


def test_the_dialog_alone_never_offers_go_for_a_historical_context(qapp: QApplication) -> None:
    dialog = ContextDialog(None, make_context(current=False), "Doc", can_navigate=True)
    dialog.show()
    try:
        assert not dialog.go_button.isVisibleTo(dialog)
    finally:
        dialog.reject()
        dialog.deleteLater()
    current = ContextDialog(None, make_context(current=True), "Doc", can_navigate=True)
    current.show()
    try:
        assert current.go_button.isVisibleTo(current)
    finally:
        current.reject()
        current.deleteLater()


def test_a_dismissed_dialog_that_still_says_go_does_not_navigate(env: Env) -> None:
    w = env.window
    spy = NavigationSpy(w)

    def interact(dialog: ContextDialog) -> None:
        dialog.dismissed = True  # the window ended it ...
        dialog.wants_navigation = True  # ... even if the flag says otherwise
        dialog.accept()

    open_expanded(env, "a", interact)
    env.settle()
    assert spy.calls == [] and w.documents.currentRow() == -1


def test_dismissing_a_dialog_that_is_not_showing_still_lets_go_of_the_context(qapp: QApplication) -> None:
    dialog = ContextDialog(None, make_context(), "Doc", can_navigate=True)
    held = dialog.context
    assert held is not None
    dialog.dismiss()  # not shown: nothing to reject, but the verified context is dropped all the same
    assert dialog.context is None and dialog.dismissed
    dialog.deleteLater()
