"""Stage A9.3c2b1: the main window's bottom stack (layout, ownership, page switching, geometry; synthetic data only).

The bottom slot of the vertical splitter is now a ``QStackedWidget``: page 0 is the unchanged attribute panel (the
default), page 1 the isolated ``ContextPreview`` in its empty state. These tests pin what this increment promises and
nothing more: no retrieval, no selection handler, no request, no navigation, no persistence. The page switches are
called through the window's internal methods (the user-facing control is Stage A9.3c2b2).

Geometry is compared *within* one window (default page against context page and back) and against the invariants that
must hold for the integration (the stack asks for no more than the attribute panel did, the preview fits its minimum);
the before-and-after numbers of the untouched tree are in ``docs/evidence/a9-3c2b1``.
"""

import hashlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QSplitter, QStackedWidget, QTableWidget, QToolButton, QWidget
from tests.ui.test_ui_a7_geometry import populate
from tests.ui.test_ui_navigation_visibility import Built, build_project

from aspicioqda.ui import context_preview as preview_module
from aspicioqda.ui.context_preview import ContextPreview, ContextPreviewState
from aspicioqda.ui.main_window import ID_ROLE, MainWindow

type Wait = Callable[[Callable[[], bool]], None]

SIZES = [(1024, 576), (1100, 520), (1280, 720)]


@pytest.fixture(scope="module")
def built_project(tmp_path_factory: pytest.TempPathFactory) -> Built:
    folder = tmp_path_factory.mktemp("pila_inferior")
    built = build_project(folder)
    populate(built.path, built)  # groups and eight attributes with values, as the A7 geometry tests
    return built


def settle(app: QApplication) -> None:
    for _ in range(5):
        app.processEvents()


def open_ready(
    window: MainWindow,
    prompts: Any,
    app: QApplication,
    wait: Wait,
    built: Built,
    size: tuple[int, int] = (1280, 720),
) -> None:
    """Open the project, show the long document, select the code and a coded quotation; wait until all is idle."""
    window.resize(*size)
    window.show()
    prompts.open = built.path
    window.action_open.trigger()
    wait(lambda: window.idle and window.documents.count() == 2)
    row = next(r for r in range(window.documents.count()) if window.documents.item(r).data(ID_ROLE) == built.long_id)
    window.documents.setCurrentRow(row)
    wait(lambda: window.idle and window._binding is not None and window._binding.document_id == built.long_id)
    assert window.codes.select_code(built.code)
    wait(lambda: window.idle and window.coded_quotations.count() > 0)
    window.coded_quotations.setCurrentRow(0)
    wait(lambda: window.idle)
    settle(app)


def cell(table: QTableWidget, row: int, column: int) -> str:
    item = table.item(row, column)
    assert item is not None
    return item.text()


def state_of(preview: ContextPreview) -> ContextPreviewState:
    return preview.state


def top_levels() -> list[tuple[str, str, bool]]:
    return sorted((type(w).__name__, w.objectName(), w.isVisible()) for w in QApplication.topLevelWidgets())


def outer_splitter(window: MainWindow) -> QSplitter:
    splitter = window.bottom_stack.parentWidget()
    assert isinstance(splitter, QSplitter)
    return splitter


def geometry(window: MainWindow) -> dict[str, Any]:
    """Everything the stack must leave as it is, taken from the live window."""
    central = window.centralWidget()
    assert central is not None
    inner = central.findChildren(QSplitter)[1]
    right = window.coded_quotations.parentWidget()
    assert right is not None
    bottom = window.bottom_stack
    return {
        "window": (window.width(), window.height()),
        "window_min_hint": (window.minimumSizeHint().width(), window.minimumSizeHint().height()),
        "window_size_hint": (window.sizeHint().width(), window.sizeHint().height()),
        "central_min_hint": (central.minimumSizeHint().width(), central.minimumSizeHint().height()),
        "viewport": (window.text_view.viewport().width(), window.text_view.viewport().height()),
        "right_column_width": right.width(),
        "coded_list": (window.coded_quotations.width(), window.coded_quotations.height()),
        "outer_splitter": tuple(outer_splitter(window).sizes()),
        "inner_splitter": tuple(inner.sizes()),
        "bottom": (bottom.x(), bottom.y(), bottom.width(), bottom.height()),
        "bottom_min_hint": (bottom.minimumSizeHint().width(), bottom.minimumSizeHint().height()),
    }


def user_state(window: MainWindow) -> dict[str, Any]:
    """The selection and retrieval state that switching bottom pages must not touch."""
    binding = window._binding
    cursor = window.text_view.textCursor()
    coded = window.coded_quotations
    item = coded.currentItem()
    return {
        "document": window._selected_document_id(),
        "binding": None if binding is None else binding.document_id,
        "coded_rows": [str(coded.item(r).data(ID_ROLE)) for r in range(coded.count())],
        "coded_current": None if item is None else str(item.data(ID_ROLE)),
        "include_subcodes": window.include_subcodes.isChecked(),
        "counts": window.coded_counts.text(),
        "cursor": (cursor.position(), cursor.anchor()),
        "scroll": window.text_view.verticalScrollBar().value(),
        "go_to_enabled": window.action_go_to.isEnabled(),
        "quote_enabled": window.action_quote.isEnabled(),
        "attribute_rows": (window.attributes.rowCount(), window.doc_attribute_table.rowCount()),
        "banner": (window.banner_kind, window.banner.text()),
    }


def project_bytes(path: Path) -> str:
    """The project file and its side files byte for byte, plus the names under any directory next to it (backups)."""
    digest = hashlib.sha256()
    for item in sorted(path.parent.rglob(path.name + "*")):
        digest.update(item.relative_to(path.parent).as_posix().encode())
        if item.is_file():
            digest.update(item.read_bytes())
    return digest.hexdigest()


class WidthSpy(QObject):
    """Counts the resizes of the window that change its width or height."""

    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self.window = window
        self.changes = 0

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if obj is self.window and event.type() == QEvent.Type.Resize:
            old, new = event.oldSize(), event.size()  # type: ignore[attr-defined]
            if old.width() > 0 and (old.width() != new.width() or old.height() != new.height()):
                self.changes += 1
        return False


# --- structure and ownership -----------------------------------------------------------------------------------------


def test_the_stack_defaults_to_the_attribute_panel_before_any_project_is_open(
    window: MainWindow, qapp: QApplication
) -> None:
    window.resize(1100, 520)
    window.show()
    settle(qapp)
    stack = window.bottom_stack
    assert isinstance(stack, QStackedWidget)
    assert (
        stack.count() == 2 and stack.widget(0) is window.attribute_panel and stack.widget(1) is window.context_preview
    )
    assert stack.currentIndex() == 0 and stack.currentWidget() is window.attribute_panel
    assert window.attribute_panel.isVisible() and not window.context_preview.isVisible()
    assert window.context_preview.state is ContextPreviewState.EMPTY and not window.context_preview.navigation_enabled


def test_the_stack_holds_the_attribute_panel_and_one_preview_in_the_existing_bottom_splitter_slot(
    window: MainWindow, qapp: QApplication
) -> None:
    central = window.centralWidget()
    assert central is not None
    splitters = central.findChildren(QSplitter)
    rows = outer_splitter(window)
    assert rows is splitters[0] and rows.orientation() == Qt.Orientation.Vertical
    assert rows.count() == 2 and rows.indexOf(window.bottom_stack) == 1 and rows.widget(0) is splitters[1]
    assert not rows.childrenCollapsible()
    assert window.attribute_panel.parentWidget() is window.bottom_stack
    assert window.context_preview.parentWidget() is window.bottom_stack
    assert window.attribute_panel.objectName() == "attributePanel"
    assert len(window.findChildren(ContextPreview)) == 1 and len(central.findChildren(QSplitter)) == 2
    assert window.context_preview.window() is window and not window.context_preview.isWindow()


def test_switching_pages_opens_no_window_and_creates_no_second_preview(window: MainWindow, qapp: QApplication) -> None:
    window.show()
    settle(qapp)
    before = top_levels()
    previews = window.findChildren(ContextPreview)
    for _ in range(3):
        window._show_context_page()
        settle(qapp)
        window._show_attributes_page()
        settle(qapp)
    assert top_levels() == before
    assert window.findChildren(ContextPreview) == previews and previews[0] is window.context_preview


# --- the attribute panel is unchanged --------------------------------------------------------------------------------


def test_the_attribute_panel_keeps_its_contents_actions_and_visibility_with_an_open_project(
    window: MainWindow, qapp: QApplication, prompts: Any, wait: Wait, built_project: Built
) -> None:
    open_ready(window, prompts, qapp, wait, built_project)
    panel = window.attribute_panel
    assert panel.isVisible() and panel.minimumHeight() == 110 and window.bottom_stack.currentWidget() is panel
    assert window.attributes.rowCount() == 8 and window.doc_attribute_table.rowCount() == 8
    assert window.action_new_attribute.isEnabled() and window.action_edit_document_attributes.isEnabled()
    tool_buttons = panel.findChildren(QToolButton)
    assert len(tool_buttons) == 4 and all(b.isVisible() and b.width() > 0 for b in tool_buttons)
    assert window.attributes.width() > 0 and window.doc_attribute_table.width() > 0
    window.attributes.setCurrentCell(0, 0)  # an attribute can still be chosen and enables its own actions
    settle(qapp)
    assert window.action_edit_attribute.isEnabled() and window.action_delete_attribute.isEnabled()


def test_the_attribute_selection_and_values_survive_a_round_trip_through_the_preview(
    window: MainWindow, qapp: QApplication, prompts: Any, wait: Wait, built_project: Built
) -> None:
    open_ready(window, prompts, qapp, wait, built_project)
    window.attributes.setCurrentCell(2, 0)
    window.doc_attribute_table.setCurrentCell(1, 0)
    settle(qapp)
    before = (
        window.attributes.currentRow(),
        window.doc_attribute_table.currentRow(),
        [cell(window.attributes, r, 0) for r in range(8)],
        [cell(window.doc_attribute_table, r, 2) for r in range(8)],
        window.attribute_hint.text(),
        window.doc_attribute_hint.text(),
        window.action_edit_attribute.isEnabled(),
    )
    window._show_context_page()
    settle(qapp)
    window._show_attributes_page()
    settle(qapp)
    after = (
        window.attributes.currentRow(),
        window.doc_attribute_table.currentRow(),
        [cell(window.attributes, r, 0) for r in range(8)],
        [cell(window.doc_attribute_table, r, 2) for r in range(8)],
        window.attribute_hint.text(),
        window.doc_attribute_hint.text(),
        window.action_edit_attribute.isEnabled(),
    )
    assert after == before


# --- page switching --------------------------------------------------------------------------------------------------


def test_the_context_page_is_the_empty_preview_and_the_back_button_returns_to_the_attributes(
    window: MainWindow, qapp: QApplication, prompts: Any, wait: Wait, built_project: Built
) -> None:
    open_ready(window, prompts, qapp, wait, built_project)
    preview = window.context_preview
    window._show_context_page()
    settle(qapp)
    assert (
        window.bottom_stack.currentWidget() is preview
        and preview.isVisible()
        and not window.attribute_panel.isVisible()
    )
    assert preview.state is ContextPreviewState.EMPTY and preview.source_text() == ""
    assert preview.message_text() == preview_module.EMPTY_TEXT and not preview.navigation_enabled
    assert preview.back_button.isEnabled() and preview.back_button.isVisible()
    preview.back_button.click()  # the real button, through the real signal
    settle(qapp)
    assert window.bottom_stack.currentWidget() is window.attribute_panel and window.attribute_panel.isVisible()
    assert not preview.isVisible() and preview.state is ContextPreviewState.EMPTY
    window._show_context_page()
    settle(qapp)
    preview.back_to_attributes_requested.emit()  # the signal alone does the same
    settle(qapp)
    assert window.bottom_stack.currentWidget() is window.attribute_panel


def test_the_back_button_works_from_the_keyboard(
    window: MainWindow, qapp: QApplication, prompts: Any, wait: Wait, built_project: Built
) -> None:
    open_ready(window, prompts, qapp, wait, built_project)
    window._show_context_page()
    settle(qapp)
    QTest.keyClick(window.context_preview.back_button, Qt.Key.Key_Space)
    settle(qapp)
    assert window.bottom_stack.currentWidget() is window.attribute_panel


def test_switching_to_the_page_already_shown_changes_nothing(window: MainWindow, qapp: QApplication) -> None:
    window.show()
    settle(qapp)
    window._show_attributes_page()
    assert window.bottom_stack.currentWidget() is window.attribute_panel
    window._show_context_page()
    window._show_context_page()
    assert window.bottom_stack.currentWidget() is window.context_preview and window.bottom_stack.count() == 2


# --- nothing else happens --------------------------------------------------------------------------------------------


def test_switching_pages_issues_no_request_no_navigation_no_write_and_keeps_the_selection(
    window: MainWindow,
    qapp: QApplication,
    prompts: Any,
    wait: Wait,
    built_project: Built,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    open_ready(window, prompts, qapp, wait, built_project)
    submitted: list[object] = []
    real_submit = window._submit

    def spy(request: Any, *args: Any, **kwargs: Any) -> Any:
        submitted.append(request)
        return real_submit(request, *args, **kwargs)

    monkeypatch.setattr(window, "_submit", spy)
    state, generation, hashed = user_state(window), window._generation, project_bytes(built_project.path)
    pending = dict(window._pending)
    for _ in range(3):
        window._show_context_page()
        settle(qapp)
        window.context_preview.go_to_quotation_requested.emit()  # "Ir a la cita": not connected in this increment
        window.context_preview.go_button.click()  # disabled without a verified context: does nothing
        window.context_preview.back_to_attributes_requested.emit()
        settle(qapp)
    assert submitted == [] and window._generation == generation and window._pending == pending and window.idle
    assert user_state(window) == state and project_bytes(built_project.path) == hashed
    assert not hasattr(window, "_context_seq") and not window.context_preview.navigation_enabled


def test_the_window_connects_the_back_signal_of_the_preview_and_not_the_navigation_signal(window: MainWindow) -> None:
    preview = window.context_preview
    meta = preview.metaObject()
    back = meta.method(meta.indexOfSignal("back_to_attributes_requested()"))
    go = meta.method(meta.indexOfSignal("go_to_quotation_requested()"))
    assert back.isValid() and go.isValid()
    assert preview.isSignalConnected(back) and not preview.isSignalConnected(go)


# --- project lifecycle -----------------------------------------------------------------------------------------------


def test_closing_a_project_returns_to_the_attributes_and_clears_the_preview_and_reopening_starts_fresh(
    window: MainWindow, qapp: QApplication, prompts: Any, wait: Wait, built_project: Built
) -> None:
    open_ready(window, prompts, qapp, wait, built_project)
    preview = window.context_preview
    window._show_context_page()
    preview.show_failure("Texto de prueba")
    assert preview.state is ContextPreviewState.FAILURE and preview.message_text() == "Texto de prueba"
    window.action_close.trigger()
    wait(lambda: window.idle and not window._project_open)
    settle(qapp)
    assert window.bottom_stack.currentWidget() is window.attribute_panel and window.attribute_panel.isVisible()
    assert not preview.isVisible() and state_of(preview) is ContextPreviewState.EMPTY
    assert preview.message_text() == preview_module.EMPTY_TEXT and not preview.navigation_enabled
    assert window.attributes.rowCount() == 0 and window.doc_attribute_table.rowCount() == 0
    prompts.open = built_project.path
    window.action_open.trigger()  # reopen in the same window
    wait(lambda: window.idle and window.documents.count() == 2)
    wait(lambda: window.attributes.rowCount() == 8)
    settle(qapp)
    assert window.bottom_stack.currentWidget() is window.attribute_panel and window.attribute_panel.isVisible()
    assert state_of(preview) is ContextPreviewState.EMPTY and not preview.isVisible()
    assert window.attributes.rowCount() == 8


def test_closing_a_project_while_the_attributes_are_shown_leaves_them_shown(
    window: MainWindow, qapp: QApplication, prompts: Any, wait: Wait, built_project: Built
) -> None:
    open_ready(window, prompts, qapp, wait, built_project)
    window.action_close.trigger()
    wait(lambda: window.idle and not window._project_open)
    settle(qapp)
    assert window.bottom_stack.currentIndex() == 0 and window.context_preview.state is ContextPreviewState.EMPTY


def test_the_selected_page_and_the_splitter_sizes_are_not_written_into_the_project(
    window: MainWindow, qapp: QApplication, prompts: Any, wait: Wait, built_project: Built
) -> None:
    open_ready(window, prompts, qapp, wait, built_project)
    before = project_bytes(built_project.path)
    outer_splitter(window).setSizes([250, 300])
    window._show_context_page()
    settle(qapp)
    window.action_close.trigger()
    wait(lambda: window.idle and not window._project_open)
    assert project_bytes(built_project.path) == before


# --- selection and retrieval state -----------------------------------------------------------------------------------


@pytest.mark.parametrize("size", SIZES)
def test_the_document_selection_and_the_coded_retrieval_state_are_untouched_by_the_switches(
    window: MainWindow, qapp: QApplication, prompts: Any, wait: Wait, built_project: Built, size: tuple[int, int]
) -> None:
    open_ready(window, prompts, qapp, wait, built_project, size)
    window.include_subcodes.setChecked(True)
    wait(lambda: window.idle)
    window.coded_quotations.setCurrentRow(min(2, window.coded_quotations.count() - 1))
    settle(qapp)
    state = user_state(window)
    assert state["coded_current"] is not None and state["document"] == built_project.long_id
    window._show_context_page()
    settle(qapp)
    assert user_state(window) == state
    window._show_attributes_page()
    settle(qapp)
    assert user_state(window) == state


# --- geometry --------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("size", SIZES)
def test_the_geometry_is_identical_on_the_attribute_page_the_context_page_and_back(
    window: MainWindow, qapp: QApplication, prompts: Any, wait: Wait, built_project: Built, size: tuple[int, int]
) -> None:
    open_ready(window, prompts, qapp, wait, built_project, size)
    spy = WidthSpy(window)
    window.installEventFilter(spy)
    base = geometry(window)
    for _ in range(3):
        window._show_context_page()
        settle(qapp)
        assert geometry(window) == base
        window._show_attributes_page()
        settle(qapp)
        assert geometry(window) == base
    assert spy.changes == 0  # no resize of the window at all: the G1 growth is not triggered by the stack


@pytest.mark.parametrize("size", SIZES)
def test_the_stack_asks_for_no_more_than_the_attribute_panel_did_and_the_preview_fits_inside_it(
    window: MainWindow, qapp: QApplication, prompts: Any, wait: Wait, built_project: Built, size: tuple[int, int]
) -> None:
    open_ready(window, prompts, qapp, wait, built_project, size)
    panel, preview, stack = window.attribute_panel, window.context_preview, window.bottom_stack
    # The effective minimum of the panel: its explicit height, its layout's width (what the splitter honoured before).
    panel_min = (panel.minimumSizeHint().width(), panel.minimumHeight())
    assert panel.minimumHeight() == 110
    assert stack.minimumSizeHint().height() == panel_min[1]  # the preview does not raise the minimum height
    assert stack.minimumSizeHint().width() == max(panel_min[0], 0)  # nor the minimum width
    assert preview.minimumSizeHint().height() <= panel_min[1] and preview.minimumSizeHint().width() <= panel_min[0]
    assert stack.minimumHeight() == 0 and stack.maximumHeight() > 10_000  # the stack sets no bound of its own
    assert stack.minimumSizeHint().height() >= preview.minimumSizeHint().height()
    # The splitter honours exactly the minimum it honoured before: it cannot be dragged below 110 pixels.
    outer = outer_splitter(window)
    outer.setSizes([10_000, 50])
    settle(qapp)
    assert outer.sizes()[1] == 110
    assert window.bottom_stack.height() >= preview.minimumSizeHint().height()


@pytest.mark.parametrize("size", SIZES)
def test_the_user_splitter_allocation_survives_the_switches(
    window: MainWindow, qapp: QApplication, prompts: Any, wait: Wait, built_project: Built, size: tuple[int, int]
) -> None:
    open_ready(window, prompts, qapp, wait, built_project, size)
    outer = outer_splitter(window)
    for requested in ([10_000, 110], [200, 400], [10_000, 180], [300, 260]):
        outer.setSizes(requested)
        settle(qapp)
        chosen = geometry(window)
        window._show_context_page()
        settle(qapp)
        assert geometry(window) == chosen, requested
        window._show_attributes_page()
        settle(qapp)
        assert geometry(window) == chosen, requested


@pytest.mark.parametrize("size", SIZES)
def test_the_preview_has_no_horizontal_overflow_and_no_clipped_control_at_its_smallest_and_largest_allocation(
    window: MainWindow, qapp: QApplication, prompts: Any, wait: Wait, built_project: Built, size: tuple[int, int]
) -> None:
    open_ready(window, prompts, qapp, wait, built_project, size)
    preview, outer = window.context_preview, outer_splitter(window)
    window._show_context_page()
    for requested in ([10_000, 110], [10_000, 180], [200, 400]):
        outer.setSizes(requested)
        settle(qapp)
        assert preview.isVisible() and preview.width() == window.bottom_stack.width()
        for child in (
            preview.title_line,
            preview.range_line,
            preview.notes_line,
            preview.body,
            preview.go_button,
            preview.back_button,
        ):
            assert child.isVisible() and preview.rect().contains(child.geometry()), (requested, child.objectName())
        for button in (preview.go_button, preview.back_button):
            hint = button.minimumSizeHint()
            assert button.width() >= hint.width() and button.height() >= hint.height(), (requested, button.text())
        assert not preview.body.horizontalScrollBar().isVisible()
        assert preview.body.height() > 0 and preview.body.width() > 0
    window._show_attributes_page()
    settle(qapp)
    for table in (window.attributes, window.doc_attribute_table):
        assert not table.horizontalScrollBar().isVisible()


@pytest.mark.parametrize("size", SIZES)
def test_switching_never_shrinks_the_document_viewport_or_the_coded_list_nor_changes_the_window(
    window: MainWindow, qapp: QApplication, prompts: Any, wait: Wait, built_project: Built, size: tuple[int, int]
) -> None:
    open_ready(window, prompts, qapp, wait, built_project, size)
    base = geometry(window)
    window._show_context_page()
    settle(qapp)
    on_context = geometry(window)
    assert on_context["viewport"] == base["viewport"] and on_context["coded_list"] == base["coded_list"]
    assert on_context["right_column_width"] == base["right_column_width"]
    assert on_context["window"] == base["window"] and on_context["window_min_hint"] == base["window_min_hint"]
    assert window.text_view.viewport().width() > 0 and window.coded_quotations.height() > 0


# --- keyboard focus --------------------------------------------------------------------------------------------------


def focused(app: QApplication) -> QWidget | None:
    return app.focusWidget()


def test_the_focus_moves_to_a_visible_control_when_the_focused_page_is_hidden(
    window: MainWindow, qapp: QApplication, prompts: Any, wait: Wait, built_project: Built
) -> None:
    open_ready(window, prompts, qapp, wait, built_project)
    window.activateWindow()
    settle(qapp)
    window._show_context_page()
    settle(qapp)
    window.context_preview.focus_text()
    settle(qapp)
    if focused(qapp) is not window.context_preview.body:
        pytest.skip("this platform did not give the text the focus (window not active)")
    window._show_attributes_page()  # the focused page is hidden: the focus must not be left on a hidden widget
    settle(qapp)
    now = focused(qapp)
    assert now is window.attributes and now is not None and now.isVisible() and now.isEnabled()
    window.attributes.setFocus()
    settle(qapp)
    window._show_context_page()  # and the other way
    settle(qapp)
    now = focused(qapp)
    assert now is window.context_preview.back_button and now.isVisible() and now.isEnabled()


def test_the_focus_outside_the_bottom_stack_is_not_moved_by_a_switch(
    window: MainWindow, qapp: QApplication, prompts: Any, wait: Wait, built_project: Built
) -> None:
    open_ready(window, prompts, qapp, wait, built_project)
    window.activateWindow()
    window.text_view.setFocus()
    settle(qapp)
    if focused(qapp) is not window.text_view:
        pytest.skip("this platform did not give the text the focus (window not active)")
    window._show_context_page()
    settle(qapp)
    assert focused(qapp) is window.text_view
    window._show_attributes_page()
    settle(qapp)
    assert focused(qapp) is window.text_view


def test_the_tab_order_inside_the_preview_is_unchanged_by_the_stack(window: MainWindow) -> None:
    preview = window.context_preview
    assert preview.body.focusPolicy() != Qt.FocusPolicy.NoFocus and preview.body.tabChangesFocus()
    assert preview.back_button.focusPolicy() != Qt.FocusPolicy.NoFocus
    assert preview.nextInFocusChain() is not None
