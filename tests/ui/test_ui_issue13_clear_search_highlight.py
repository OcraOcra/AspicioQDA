"""Issue #13: temporary search-hit highlight clears on query clear, viewer click and Escape.

Synthetic Unicode text only; offscreen and native Windows compatible.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QMouseEvent, QPalette, QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from tests.ui.conftest import FakePrompts

from aspicioqda.app import commands
from aspicioqda.app.search import SearchHit
from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.domain.ids import DocumentId, QuotationId
from aspicioqda.ui.main_window import HIGHLIGHT_SEARCH, HIGHLIGHT_SELECTED, MainWindow
from aspicioqda.ui.quotation_highlights import LIGHT_QUOTATION_TOKENS
from aspicioqda.ui.search_panel import HIT_ROLE

type Wait = Callable[[Callable[[], bool]], None]

TEXT = (
    "Apertura sin cita.\n"
    "La primera soberan\u00eda vive en la cita guardada.\n"
    "Relleno para separar visualmente el texto.\n"
    "La segunda soberan\u00eda queda fuera de la cita.\n"
    "Cierre sin coincidencias.\n"
)
SEARCH_TERM = "soberania"
QUOTED_START = TEXT.index("primera")
QUOTED_END = TEXT.index(" vive", QUOTED_START)
OUTSIDE_CLICK_CP = TEXT.index("Apertura") + 2
SEARCH_OUTSIDE_CP = TEXT.rindex("soberan\u00eda")
DRAG_START_CP = TEXT.index("Apertura") + 1
DRAG_MID_CP = TEXT.index("Apertura") + 4
DRAG_END_CP = TEXT.index("Apertura") + 7


@dataclass(frozen=True)
class Built:
    path: Path
    document_id: DocumentId
    quotation_id: QuotationId


def build(tmp_path: Path) -> Built:
    path = tmp_path / "issue13.aspicio"
    source = tmp_path / "issue13.txt"
    source.write_text(TEXT, encoding="utf-8")
    created = ProjectSession.create(path, project_name="Issue 13", author_name="Investigadora")
    assert isinstance(created, SessionOpened)
    with created.session as session:
        document_id = commands.import_text_document(session, source).document_id
        quotation_id = commands.create_quotation(session, document_id, QUOTED_START, QUOTED_END).quotation_id
        code_id = commands.create_code(session, "Tema", color="#225588")
        commands.apply_code(session, quotation_id, code_id)
    return Built(path, document_id, quotation_id)


def settle(qapp: QApplication, rounds: int = 4) -> None:
    for _ in range(rounds):
        qapp.processEvents()


def u16(text: str, cp: int) -> int:
    return len(text[:cp].encode("utf-16-le")) // 2


def activate_window(window: MainWindow, qapp: QApplication) -> None:
    window.resize(1280, 720)
    window.show()
    window.raise_()
    window.activateWindow()
    settle(qapp, 4)


def open_project(
    window: MainWindow,
    prompts: FakePrompts,
    qapp: QApplication,
    wait: Wait,
    built: Built,
) -> None:
    prompts.open = built.path
    window.action_open.trigger()
    wait(lambda: window.idle and window._project_open and window.documents.count() == 1)
    window.documents.setCurrentRow(0)
    wait(lambda: window.idle and window._binding is not None and window.document_quotations.count() == 1)
    settle(qapp, 4)


def hit_at(window: MainWindow, row: int) -> SearchHit:
    item = window.search_panel.results_table.item(row, 0)
    assert item is not None
    hit = item.data(HIT_ROLE)
    assert isinstance(hit, SearchHit)
    return hit


def has_search_highlight(window: MainWindow) -> bool:
    return any(s.format.background().color() == HIGHLIGHT_SEARCH for s in window.text_view.extraSelections())


def search_highlight_active(window: MainWindow) -> bool:
    return window._search_highlight is not None and has_search_highlight(window)


def double_click_search_hit(
    window: MainWindow,
    qapp: QApplication,
    wait: Wait,
    built: Built,
) -> None:
    window.show_search_tab()
    window.search_panel.query_edit.setText(SEARCH_TERM)
    window.search_panel.search_button.click()
    wait(lambda: window.idle and window.search_panel.results_table.rowCount() == 2)
    table = window.search_panel.results_table
    row = next(r for r in range(table.rowCount()) if hit_at(window, r).anchor.start == SEARCH_OUTSIDE_CP)
    table.setCurrentCell(row, 0)
    settle(qapp, 2)
    table.itemActivated.emit(table.item(row, 0))  # double-click or Enter
    wait(lambda: window.idle and window._binding is not None and window._binding.document_id == built.document_id)
    settle(qapp, 4)


def point_for_position(window: MainWindow, cp: int) -> QPoint:
    view = window.text_view
    document = view.document()
    start = u16(TEXT, cp)
    cursor = QTextCursor(document)
    cursor.setPosition(start)
    first = view.cursorRect(cursor)
    cursor.setPosition(min(start + 1, document.characterCount() - 1))
    second = view.cursorRect(cursor)
    width = max(1, second.left() - first.left())
    return QPoint(first.left() + width // 2, first.center().y())


def click_cp(window: MainWindow, qapp: QApplication, cp: int) -> None:
    point = point_for_position(window, cp)
    QTest.mouseClick(window.text_view.viewport(), Qt.MouseButton.LeftButton, pos=point)
    settle(qapp, 4)


def drag_select_cp(window: MainWindow, qapp: QApplication, start: int, end: int) -> None:
    viewport = window.text_view.viewport()
    start_point = point_for_position(window, start)
    mid_cp = start + (end - start) // 2
    points = [point_for_position(window, mid_cp), point_for_position(window, end)]
    QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=start_point)
    for point in points:
        move = QMouseEvent(
            QEvent.Type.MouseMove,
            QPointF(point),
            QPointF(viewport.mapToGlobal(point)),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        QApplication.sendEvent(viewport, move)
    settle(qapp, 3)
    QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=points[-1])
    settle(qapp, 4)


def test_clearing_search_input_removes_highlight_after_double_click_hit(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build(tmp_path)
    activate_window(window, qapp)
    open_project(window, prompts, qapp, wait, built)
    double_click_search_hit(window, qapp, wait, built)
    assert search_highlight_active(window)

    window.search_panel.clear_button.click()
    settle(qapp)
    assert window.search_panel.query_edit.text() == ""
    assert window._search_highlight is None and not has_search_highlight(window)

    double_click_search_hit(window, qapp, wait, built)
    assert search_highlight_active(window)
    window.search_panel.query_edit.clear()
    settle(qapp)
    assert window._search_highlight is None and not has_search_highlight(window)


def test_single_click_outside_clears_search_highlight(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build(tmp_path)
    activate_window(window, qapp)
    open_project(window, prompts, qapp, wait, built)
    double_click_search_hit(window, qapp, wait, built)
    assert search_highlight_active(window)

    click_cp(window, qapp, OUTSIDE_CLICK_CP)
    assert window._search_highlight is None and not has_search_highlight(window)
    assert window.text_view.active_range is None
    assert not window.quotation_popover.isVisible()


def test_single_click_inside_quotation_clears_search_and_activates_quotation(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build(tmp_path)
    activate_window(window, qapp)
    open_project(window, prompts, qapp, wait, built)
    double_click_search_hit(window, qapp, wait, built)
    assert search_highlight_active(window)

    click_cp(window, qapp, QUOTED_START + 2)
    expected_range = (u16(TEXT, QUOTED_START), u16(TEXT, QUOTED_END))
    assert window._search_highlight is None and not has_search_highlight(window)
    assert window.text_view.active_range == expected_range
    assert window.document_quotations.currentRow() == 0
    assert window.quotation_popover.isVisible()
    backgrounds = [s.format.background().color() for s in window.text_view.extraSelections()]
    assert HIGHLIGHT_SEARCH not in backgrounds and HIGHLIGHT_SELECTED in backgrounds
    highlight = window.text_view.palette().color(QPalette.ColorRole.Highlight).name()
    assert highlight == LIGHT_QUOTATION_TOKENS.active_background.lower()
    box = window.text_view.active_box()
    assert box is not None
    image = window.text_view.viewport().grab().toImage()
    x0, x1 = max(0, int(box.bounding.left()) - 4), min(image.width(), int(box.bounding.right()) + 6)
    y0, y1 = max(0, int(box.bounding.top()) - 4), min(image.height(), int(box.bounding.bottom()) + 5)
    colors = {QColor(image.pixel(x, y)).name() for x in range(x0, x1) for y in range(y0, y1)}
    assert LIGHT_QUOTATION_TOKENS.outline.lower() in colors
    assert LIGHT_QUOTATION_TOKENS.tick.lower() in colors

    # Clearing the search input never wipes the active quotation selection or its popover.
    window.search_panel.clear_button.click()
    settle(qapp)
    assert window._search_highlight is None and not has_search_highlight(window)
    assert window.text_view.active_range == expected_range
    assert window.quotation_popover.isVisible()
    backgrounds = [s.format.background().color() for s in window.text_view.extraSelections()]
    assert HIGHLIGHT_SELECTED in backgrounds


def test_drag_selection_in_viewer_clears_search_highlight(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build(tmp_path)
    activate_window(window, qapp)
    open_project(window, prompts, qapp, wait, built)
    double_click_search_hit(window, qapp, wait, built)
    assert search_highlight_active(window)

    drag_select_cp(window, qapp, DRAG_START_CP, DRAG_END_CP)
    assert window._search_highlight is None and not has_search_highlight(window)
    assert window.text_view.active_range is None
    assert not window.quotation_popover.isVisible()


def test_escape_dismisses_residual_search_highlight_without_popover(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build(tmp_path)
    activate_window(window, qapp)
    open_project(window, prompts, qapp, wait, built)
    double_click_search_hit(window, qapp, wait, built)
    assert search_highlight_active(window)
    assert not window.quotation_popover.isVisible()

    QTest.keyClick(window.text_view, Qt.Key.Key_Escape)
    settle(qapp)
    assert window._search_highlight is None and not has_search_highlight(window)
