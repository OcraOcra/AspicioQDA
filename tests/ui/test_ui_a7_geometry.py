"""Window and viewport geometry under the final A7 user interface (Stage A7.5; offscreen, synthetic projects only).

Stage A7.4 found that a long busy-indicator message for a *read* request widened the window's minimum width while a
document was being shown (the window grew by 24 pixels and the text viewport with it). These tests keep that correction
effective and extend the Stage 6a navigation regression to a project with groups, attribute values and thousands of
quotations: a pending read, an asynchronous reply, dragging the attribute panel's splitter and rapid navigation must
never change the window width or the text viewport width, and a late quotation must stay visible.
Nothing here loosens a visibility assertion or waits longer to hide a failure.
"""

import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtGui import QFontMetrics, QTextCursor
from PySide6.QtWidgets import QApplication, QSplitter
from tests.ui.test_ui_attributes import Held
from tests.ui.test_ui_navigation_visibility import (
    PARAGRAPHS,
    Built,
    build_project,
    long_text,
    paragraph,
    u16,
)

from aspicioqda.app import commands
from aspicioqda.app.attributes import create_attribute, set_document_attributes
from aspicioqda.app.groups import create_document_group, set_group_members
from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.domain.attribute_values import AttributeType
from aspicioqda.domain.ids import DocumentId
from aspicioqda.ui import messages
from aspicioqda.ui import worker as worker_module
from aspicioqda.ui.main_window import ID_ROLE, MainWindow

type Wait = Callable[[Callable[[], bool]], None]

SIZES = [(1100, 520), (1280, 720)]
EXTRA_QUOTATIONS = 100  # the thousands of quotations are in test_ui_a7_large.py (large group)


def populate(path: Path, built: Built) -> None:
    """A hundred more quotations on the long document, three groups, eight attributes with values on both."""
    opened = ProjectSession.open(path)
    assert isinstance(opened, SessionOpened)
    session = opened.session
    try:
        starts = [0]
        for i in range(PARAGRAPHS - 1):
            starts.append(starts[-1] + len(paragraph(i)) + 1)
        document = DocumentId(built.long_id)
        for k in range(EXTRA_QUOTATIONS):
            start = starts[(k * 7) % PARAGRAPHS] + 1 + (k % 5)
            commands.create_quotation(session, document, start, start + 4 + k % 9)
        documents = [DocumentId(built.long_id), DocumentId(built.short_id)]
        groups = [create_document_group(session, f"Grupo \u00e1 {n}") for n in range(3)]
        set_group_members(session, groups[0], expected_members=(), members=documents)
        set_group_members(session, groups[1], expected_members=(), members=documents[:1])
        kinds = (AttributeType.TEXT, AttributeType.NUMBER, AttributeType.DATE, AttributeType.BOOLEAN)
        attributes = [create_attribute(session, f"Atributo {n}", kinds[n % 4]) for n in range(8)]
        samples = ("texto de muestra", "3.25", "2026-11-07", "false")
        for doc in documents:
            expected: dict[Any, str] = {}
            changes = {a: samples[n % 4] for n, a in enumerate(attributes)}
            set_document_attributes(session, doc, expected_values=expected, changes=changes)
    finally:
        session.close()


@pytest.fixture(scope="module")
def populated_project(tmp_path_factory: pytest.TempPathFactory) -> Built:
    folder = tmp_path_factory.mktemp("geometria")
    built = build_project(folder)
    populate(built.path, built)
    return built


def measure(window: MainWindow) -> tuple[int, int]:
    return window.width(), window.text_view.viewport().width()


def pump(app: QApplication, predicate: Callable[[], bool], timeout: float = 60.0) -> None:
    deadline = time.monotonic() + timeout
    while not predicate():
        assert time.monotonic() < deadline, "condition not reached in time"
        app.processEvents()
        time.sleep(0.003)
    app.processEvents()


def open_populated(window: MainWindow, prompts: Any, app: QApplication, built: Built, size: tuple[int, int]) -> None:
    window.resize(*size)
    window.show()
    prompts.open = built.path
    window.action_open.trigger()
    pump(app, lambda: window.idle and window.documents.count() == 2)


def show(window: MainWindow, app: QApplication, document_id: str) -> None:
    row = next(r for r in range(window.documents.count()) if window.documents.item(r).data(ID_ROLE) == document_id)
    window.documents.setCurrentRow(row)
    pump(app, lambda: window.idle and window._binding is not None and window._binding.document_id == document_id)


def assert_visible(window: MainWindow, start: int, end: int) -> None:
    view, text = window.text_view, long_text()
    assert view.textCursor().position() == u16(text, start)
    end_cursor = QTextCursor(view.document())
    end_cursor.setPosition(u16(text, end))
    viewport = view.viewport().rect()
    assert viewport.contains(view.cursorRect()) and viewport.contains(view.cursorRect(end_cursor)), (
        f"the target is outside the viewport: first visible block {view.firstVisibleBlock().blockNumber()}"
    )


def go_to(window: MainWindow, app: QApplication, built: Built, fraction: float) -> tuple[int, int]:
    identifier, start, end = built.targets[fraction]
    assert window.codes.select_code(built.code)

    def listed() -> bool:
        rows = {str(window.coded_quotations.item(r).data(ID_ROLE)) for r in range(window.coded_quotations.count())}
        return window.idle and identifier in rows

    pump(app, listed)
    coded = window.coded_quotations
    coded.setCurrentRow(next(r for r in range(coded.count()) if coded.item(r).data(ID_ROLE) == identifier))
    window.go_to_coded_quotation()
    pump(app, lambda: window.idle and window._binding is not None and window._binding.document_id == built.long_id)
    return start, end


# --- the correction of A7.4 stays effective --------------------------------------------------------------------------


def read_requests() -> list[str]:
    return sorted(n for n, value in vars(worker_module).items() if n.startswith("Load") and isinstance(value, type))


def test_no_read_request_has_a_longer_busy_message_than_the_longest_one_that_existed_before_a7(
    qapp: QApplication, window: MainWindow
) -> None:
    """The header label is not elided: its text widens the window's minimum width. The longest read message before A7
    was LoadCodeRetrieval's; every read request (and the default for those without an entry) must stay within it."""
    metrics = QFontMetrics(window.busy_indicator.font())
    limit = metrics.horizontalAdvance(messages.BUSY["LoadCodeRetrieval"])
    for name in read_requests():
        text = messages.BUSY.get(name, messages.LOADING)
        assert metrics.horizontalAdvance(text) <= limit, (
            f"{name}: {text!r} is wider than the longest pre-A7 read message"
        )
    assert {"LoadAttributes", "LoadDocumentAttributes", "LoadGroups"} <= set(read_requests())
    for name in ("LoadAttributes", "LoadDocumentAttributes", "LoadGroups"):
        assert name not in messages.BUSY or len(messages.BUSY[name]) <= len(messages.BUSY["LoadCodeRetrieval"])


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("fraction", [0.5, 0.999])
def test_pending_and_delivered_attribute_reads_never_change_the_window_or_the_viewport_and_the_target_stays_visible(
    window: MainWindow,
    qapp: QApplication,
    prompts: Any,
    populated_project: Built,
    size: tuple[int, int],
    fraction: float,
) -> None:
    built = populated_project
    open_populated(window, prompts, qapp, built, size)
    show(window, qapp, built.short_id)
    base = measure(window)
    assert window.attribute_panel.isVisible() and window.doc_attribute_table.rowCount() == 8
    with Held(window) as held:
        window.documents.setCurrentRow(
            next(r for r in range(window.documents.count()) if window.documents.item(r).data(ID_ROLE) == built.long_id)
        )
        pump(qapp, lambda: len(held.replies) == 2)  # the document and its attributes, both still pending
        for _ in range(3):
            qapp.processEvents()
        assert measure(window) == base  # a pending read changes nothing
        for reply in (held.of("LoadDocumentAttributes")[0], held.of("LoadDocument")[0]):
            window._on_reply(reply)
            qapp.processEvents()
            assert window.width() == base[0]  # an asynchronous reply never widens the window
    pump(qapp, lambda: window.idle and window._binding is not None and window._binding.document_id == built.long_id)
    assert measure(window) == base
    assert window.doc_attribute_table.rowCount() == 8 and window.doc_attribute_table.item(0, 2) is not None
    start, end = go_to(window, qapp, built, fraction)
    assert_visible(window, start, end)
    assert measure(window) == base


@pytest.mark.parametrize("size", SIZES)
def test_dragging_the_attribute_panel_splitter_changes_neither_the_width_nor_the_visibility_of_a_late_target(
    window: MainWindow, qapp: QApplication, prompts: Any, populated_project: Built, size: tuple[int, int]
) -> None:
    built = populated_project
    open_populated(window, prompts, qapp, built, size)
    show(window, qapp, built.short_id)
    base = measure(window)
    start, end = go_to(window, qapp, built, 0.999)
    assert measure(window) == base
    splitter = window.attribute_panel.parentWidget()
    assert isinstance(splitter, QSplitter)
    for sizes in ([10_000, 110], [200, 400], [10_000, 180], [150, 150]):  # collapse, expand, restore, extremes
        splitter.setSizes(sizes)
        for _ in range(3):
            qapp.processEvents()
        assert window.width() == base[0] and window.text_view.viewport().width() == base[1], sizes
        go_to(window, qapp, built, 0.999)  # navigating again after the panel changed height
        assert_visible(window, start, end)


def test_rapid_document_and_project_navigation_leaves_a_consistent_settled_window(
    window: MainWindow, qapp: QApplication, prompts: Any, populated_project: Built
) -> None:
    built = populated_project
    open_populated(window, prompts, qapp, built, (1100, 520))
    show(window, qapp, built.short_id)
    base = measure(window)
    for _round in range(3):
        for index in (
            0,
            1,
            0,
            1,
            1,
            0,
            1,
            0,
            0,
            1,
        ):  # a burst of selections: each starts reads that overtake each other
            window.documents.setCurrentRow(index)
            qapp.processEvents()
        pump(qapp, lambda: window.idle)
        chosen = str(window.documents.currentItem().data(ID_ROLE))
        assert window._binding is not None and window._binding.document_id == chosen
        assert window.doc_attribute_table.rowCount() == 8  # the settled panel belongs to the selected document
        assert window._doc_attrs is not None and str(window._doc_attrs.document_id) == chosen
        window.action_close.trigger()  # close and reopen with reads of the first burst possibly still in flight
        window.documents.setCurrentRow(-1)
        pump(qapp, lambda: window.idle)
        assert window.attributes.rowCount() == 0 and window.groups.count() == 0
        prompts.open = built.path
        window.action_open.trigger()
        pump(qapp, lambda: window.idle and window.documents.count() == 2)
        assert window.groups.count() == 3 and window.attributes.rowCount() == 8
        show(window, qapp, built.short_id)
        now = measure(window)
        assert now[0] - now[1] == base[0] - base[1]  # the viewport is the window minus the same fixed chrome
    assert window.width() >= 1100 and window.text_view.viewport().width() > 0
