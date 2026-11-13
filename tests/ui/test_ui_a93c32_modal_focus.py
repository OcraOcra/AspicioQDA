"""Stage A9.3c3.2: an incidental focus return chooses no document, and a status text never widens the window.

Two defects found natively (A9.3c3.1, reproduced here first), both older than A9.3:

1. Qt's item view makes its first row current when it gets the focus with no current row. After **any** modal window
   closed over a main window with no current document, the window became active again, the documents list got the focus
   back (reason ``ActiveWindowFocusReason``), row 0 became current and the window loaded a document nobody chose.
2. The busy indicator (and the project-status label) asked for the width of its text as a *minimum*. The load made the
   indicator say "Cargando... (en espera)" for a few milliseconds, the header row needed more than the splitter did, the
   window's minimum width went from 473 to 545 px and a window set to 500 px was forced to 545 and stayed there.

Offscreen, the focus is not restored after a modal window, so the focus-in is sent by hand with each reason; the native
tests (``ASPICIOQDA_UI_TEST_PLATFORM=windows``) close a real modal window and check that the path really ran.
Synthetic data only; the project file and the text are never written or changed.
"""

import hashlib
import os
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QEvent, QObject, QPoint, Qt, QTimer
from PySide6.QtGui import QFocusEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QLabel
from tests.ui.conftest import FakePrompts
from tests.ui.test_ui_a7_geometry import pump
from tests.ui.test_ui_a92c1_retrieval_filter import Env, Info, Wait, build
from tests.ui.test_ui_a92f_retrieval_details import RealDetails

from aspicioqda.ui import messages
from aspicioqda.ui.filter_dialog import ElidedLabel
from aspicioqda.ui.main_window import MainWindow

NATIVE = os.environ.get("ASPICIOQDA_UI_TEST_PLATFORM", "offscreen") == "windows"
native_only = pytest.mark.skipif(not NATIVE, reason="the focus is only restored by the native platform")

LONGEST_BUSY = messages.busy_text(max(messages.BUSY.values(), key=len), None, 9)
INCIDENTAL = [
    Qt.FocusReason.ActiveWindowFocusReason,
    Qt.FocusReason.OtherFocusReason,
    Qt.FocusReason.PopupFocusReason,
]


@pytest.fixture
def info(tmp_path: Any) -> Info:
    return build(tmp_path)


class Spy(QObject):
    """Counts the focus-in events the documents list receives, by reason."""

    def __init__(self) -> None:
        super().__init__()
        self.reasons: list[Qt.FocusReason] = []

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # Qt override
        if event.type() == QEvent.Type.FocusIn and isinstance(event, QFocusEvent):
            self.reasons.append(event.reason())
        return False


def narrow_width(window: MainWindow) -> int:
    """Just above the window's own minimum: 500 px natively (minimum 473), valid on every platform."""
    return window.minimumSizeHint().width() + 27


@pytest.fixture
def env(qapp: QApplication, prompts: FakePrompts, wait: Wait, info: Info) -> Any:
    """A shown, active window with the project open and **no current document**; the documents list has the focus."""
    real = RealDetails()
    window = MainWindow(prompts=real)
    e = Env(window, real, wait, info)
    window.show()
    e.open()
    pump(qapp, lambda: window.isVisible())
    window.resize(narrow_width(window), 700)
    window.activateWindow()
    window.documents.setFocus(Qt.FocusReason.OtherFocusReason)
    for _ in range(20):
        qapp.processEvents()
    assert window.documents.currentRow() == -1 and window.documents.count() == 3
    yield e
    window.close()
    window.worker.wait(30000)
    window.deleteLater()
    qapp.processEvents()


def focus_in(window: MainWindow, reason: Qt.FocusReason) -> None:
    QApplication.sendEvent(window.documents, QFocusEvent(QEvent.Type.FocusIn, reason))


def run_modal(window: MainWindow) -> None:
    """A bare modal window opened and closed (the details window does the same; it requests nothing itself)."""
    dialog = QDialog(window)
    dialog.setModal(True)
    QTimer.singleShot(100, dialog.accept)
    dialog.exec()
    dialog.deleteLater()


def settle(qapp: QApplication, window: MainWindow, milliseconds: int = 400) -> list[int]:
    """Process events for a while; the window's minimum width at every turn (the load runs on the worker)."""
    seen: list[int] = []
    deadline = QTimer()
    deadline.setSingleShot(True)
    deadline.start(milliseconds)
    while deadline.isActive():
        qapp.processEvents()
        seen.append(window.minimumSizeHint().width())
        QTest.qWait(2)
    return seen


def header_minimum(window: MainWindow) -> int:
    central = window.centralWidget()
    assert central is not None
    layout = central.layout()
    assert layout is not None
    item = layout.itemAt(0)
    assert item is not None
    return item.minimumSize().width()


def file_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# --- an incidental focus chooses nothing ----------------------------------------------------------------------


@pytest.mark.parametrize("reason", INCIDENTAL)
def test_an_incidental_focus_in_with_no_current_document_selects_and_loads_nothing(
    env: Env, qapp: QApplication, reason: Qt.FocusReason
) -> None:
    w = env.window
    requests = len(w.request_log)
    focus_in(w, reason)
    settle(qapp, w, 150)
    assert w.documents.currentRow() == -1
    assert w.documents.selectedItems() == []
    assert w._document_request is None and w.text_view.toPlainText() == ""
    assert len(w.request_log) == requests  # no load, no attribute request: nothing was asked of the worker


@pytest.mark.parametrize("reason", [Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason])
def test_a_keyboard_focus_into_the_list_still_makes_the_first_document_current(
    env: Env, qapp: QApplication, reason: Qt.FocusReason
) -> None:
    w = env.window
    focus_in(w, reason)
    env.wait(lambda: w.idle and w.documents.currentRow() == 0 and w.text_view.toPlainText() != "")
    assert w._binding is not None  # the document was really loaded: Tab is the person's own move


@pytest.mark.parametrize("reason", INCIDENTAL)
def test_an_incidental_focus_in_with_a_current_document_changes_nothing(
    env: Env, qapp: QApplication, reason: Qt.FocusReason
) -> None:
    w = env.window
    w.documents.setCurrentRow(1)
    env.wait(lambda: w.idle and w._binding is not None)
    text = w.text_view.toPlainText()
    requests = len(w.request_log)
    focus_in(w, reason)
    settle(qapp, w, 150)
    assert w.documents.currentRow() == 1 and w.text_view.toPlainText() == text
    assert len(w.request_log) == requests


# --- legitimate selection still works ------------------------------------------------------------------------


def test_the_keyboard_still_walks_the_documents_after_an_incidental_focus(env: Env, qapp: QApplication) -> None:
    w = env.window
    focus_in(w, Qt.FocusReason.ActiveWindowFocusReason)
    assert w.documents.currentRow() == -1
    QTest.keyClick(w.documents, Qt.Key.Key_Down)
    env.wait(lambda: w.idle and w.documents.currentRow() == 0 and w._binding is not None)
    first = w.text_view.toPlainText()
    assert first != ""
    QTest.keyClick(w.documents, Qt.Key.Key_Down)
    env.wait(lambda: w.idle and w.documents.currentRow() == 1 and w.text_view.toPlainText() != first)
    QTest.keyClick(w.documents, Qt.Key.Key_Up)
    env.wait(lambda: w.idle and w.documents.currentRow() == 0 and w.text_view.toPlainText() == first)


def test_the_mouse_still_selects_and_loads_a_document(env: Env, qapp: QApplication) -> None:
    w = env.window
    focus_in(w, Qt.FocusReason.ActiveWindowFocusReason)
    rect = w.documents.visualItemRect(w.documents.item(2))
    QTest.mouseClick(w.documents.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(rect.center()))
    env.wait(lambda: w.idle and w.documents.currentRow() == 2 and w._binding is not None)
    assert w.text_view.toPlainText() != ""


def test_a_navigator_filter_and_its_hidden_rows_still_decide_where_the_keyboard_lands(
    env: Env, qapp: QApplication
) -> None:
    w = env.window
    w.documents.setRowHidden(0, True)  # what an active filter does (the list is always complete; rows only hide)
    focus_in(w, Qt.FocusReason.OtherFocusReason)
    assert w.documents.currentRow() == -1
    QTest.keyClick(w.documents, Qt.Key.Key_Down)
    env.wait(lambda: w.idle and w.documents.currentRow() == 1)  # the first visible row, never the hidden one


def test_a_selected_document_survives_close_and_reopen_of_the_project(env: Env, info: Info) -> None:
    w = env.window
    w.documents.setCurrentRow(0)
    env.wait(lambda: w.idle and w._binding is not None)
    w.action_close.trigger()
    env.wait(lambda: w.idle and not w._project_open)
    focus_in(w, Qt.FocusReason.ActiveWindowFocusReason)  # an empty list: nothing to choose
    env.open()
    assert w.documents.currentRow() == -1  # a fresh project view: nothing chosen until the person chooses


# --- the status labels never widen the window -----------------------------------------------------------------


def test_the_header_labels_never_ask_for_a_minimum_width(env: Env) -> None:
    w = env.window
    for label in (w.busy_indicator, w.status_label):
        assert isinstance(label, ElidedLabel)
    for text in ("", "Cargando...", LONGEST_BUSY, LONGEST_BUSY * 4):
        w.busy_indicator.setText(text)
        assert w.busy_indicator.minimumSizeHint().width() == 0
    w.status_label.setText("Proyecto abierto: " + "n" * 600)
    assert w.status_label.minimumSizeHint().width() == 0


def test_busy_text_and_a_long_project_name_change_neither_the_header_nor_the_window_minimum(env: Env) -> None:
    w = env.window
    header, hint = header_minimum(w), w.minimumSizeHint()
    for text in ("Cargando... (en espera)", LONGEST_BUSY, LONGEST_BUSY * 4):  # 133 px natively was enough to break it
        w.busy_indicator.setText(text)
        w.status_label.setText("Proyecto abierto: " + "n" * 600)
        QApplication.processEvents()
        assert header_minimum(w) == header, text
        assert w.minimumSizeHint() == hint, text


def test_the_whole_status_text_stays_available_as_text_tooltip_and_accessible_name(env: Env) -> None:
    w = env.window
    w.busy_indicator.setText(LONGEST_BUSY)
    assert w.busy_indicator.text() == LONGEST_BUSY
    assert w.busy_indicator.toolTip() == LONGEST_BUSY and w.busy_indicator.accessibleName() == LONGEST_BUSY
    assert isinstance(w.busy_indicator, QLabel)
    assert w.status_label.toolTip() == w.status_label.text() != ""
    assert w.status_label.accessibleName() == w.status_label.text()


def test_the_busy_text_is_still_visible_when_there_is_room_and_elided_when_there_is_not(env: Env) -> None:
    w = env.window
    w.busy_indicator.setText("Cargando...")
    QApplication.processEvents()
    assert w.busy_indicator.width() > 0  # it asks for its text's width (a hint, not a minimum)
    assert w.busy_indicator.shown_text() == "Cargando..."  # nothing cut while it fits
    w.busy_indicator.setText(LONGEST_BUSY * 6)
    QApplication.processEvents()
    assert w.busy_indicator.shown_text() != LONGEST_BUSY * 6  # cut with an ellipsis, never a wider window
    assert w.busy_indicator.height() == w.busy_indicator.sizeHint().height()  # one line, no new row


def test_a_legitimate_load_with_the_longest_busy_text_does_not_widen_a_narrow_window(
    env: Env, qapp: QApplication
) -> None:
    w = env.window
    width, hint = w.width(), w.minimumSizeHint().width()
    w.documents.setCurrentRow(0)  # a real selection: a real load, with a real busy text
    w.busy_indicator.setText(LONGEST_BUSY)
    seen = settle(qapp, w)
    assert w.documents.currentRow() == 0 and w._binding is not None
    assert max(seen) == hint and w.minimumSizeHint().width() == hint
    assert w.width() == width


# --- a modal window closed over a window with no current document -----------------------------------------------------


def test_closing_a_modal_window_changes_no_selection_size_or_request_and_returns_the_focus(
    env: Env, qapp: QApplication
) -> None:
    w = env.window
    width, hint, requests = w.width(), w.minimumSizeHint().width(), len(w.request_log)
    run_modal(w)
    seen = settle(qapp, w)
    assert w.documents.currentRow() == -1 and w._document_request is None
    assert len(w.request_log) == requests
    assert w.busy_indicator.text() == ""
    assert max(seen) == hint and w.width() == width  # the observed 473 -> 545 px failure, and its persistence
    assert w.text_view.toPlainText() == ""


def test_the_retrieval_details_window_is_a_modal_window_too_and_changes_nothing(env: Env, qapp: QApplication) -> None:
    w = env.window
    width, hint, requests = w.width(), w.minimumSizeHint().width(), len(w.request_log)

    def close(modal: Any) -> None:
        QTest.keyClick(modal, Qt.Key.Key_Escape)

    env.prompts.step = close
    w.action_retrieval_details.trigger()
    env.prompts.step = None
    seen = settle(qapp, w)
    assert len(env.prompts.retrieval_details_shown) == 1
    assert w.documents.currentRow() == -1 and len(w.request_log) == requests
    assert max(seen) == hint and w.width() == width
    assert QApplication.activeModalWidget() is None


def test_a_modal_window_writes_nothing_and_leaves_the_text_untouched(env: Env, qapp: QApplication, info: Info) -> None:
    w = env.window
    project = info.path
    before = file_digest(project)
    wal = Path(str(project) + "-wal")
    wal_size = wal.stat().st_size if wal.exists() else 0
    run_modal(w)
    settle(qapp, w)
    assert file_digest(project) == before
    assert (wal.stat().st_size if wal.exists() else 0) == wal_size
    assert w.text_view.toPlainText() == ""


@native_only
def test_native_the_modal_close_really_gives_the_documents_list_an_incidental_focus_and_loads_nothing(
    env: Env, qapp: QApplication
) -> None:
    """The path the offscreen platform never takes: it is checked that the focus really came back by itself."""
    w = env.window
    spy = Spy()
    w.documents.installEventFilter(spy)
    width, requests = w.width(), len(w.request_log)
    run_modal(w)
    seen = settle(qapp, w)
    w.documents.removeEventFilter(spy)
    assert any(r in INCIDENTAL for r in spy.reasons), spy.reasons  # without it this test proves nothing
    assert w.documents.currentRow() == -1
    assert len(w.request_log) == requests
    assert w.width() == width and max(seen) == w.minimumSizeHint().width()
    assert QApplication.focusWidget() is w.documents  # the focus is restored where it was


@native_only
def test_native_a_500_px_window_stays_500_px_after_a_modal_window(env: Env, qapp: QApplication) -> None:
    w = env.window
    w.resize(500, 700)
    for _ in range(20):
        qapp.processEvents()
    assert w.width() == 500 and w.minimumSizeHint().width() <= 500
    run_modal(w)
    seen = settle(qapp, w)
    assert w.width() == 500 and max(seen) <= 500
