"""Issue #12: viewer right-click context menu actions, targeted unlinking and deletion confirmations.

Synthetic data only; offscreen and native Windows compatible.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PySide6.QtCore import QModelIndex, QPoint, Qt
from PySide6.QtGui import QColor, QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QListWidget, QMenu
from tests.ui.conftest import FakePrompts

from aspicioqda.app import commands
from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.domain.ids import CodeId, DocumentId, QuotationId
from aspicioqda.ui import messages
from aspicioqda.ui.code_picker import ExistingCodePick
from aspicioqda.ui.main_window import ID_ROLE, MainWindow
from aspicioqda.ui.quotation_highlights import LIGHT_QUOTATION_TOKENS

type Wait = Callable[[Callable[[], bool]], None]

TEXT = (
    "Sin codigo aqui para eliminar.\n"
    "Un codigo aqui para quitar.\n"
    "Dos codigos aqui para submenu.\n"
    "Texto libre final para menu base.\n"
)
Q0_START = TEXT.index("Sin codigo")
Q0_END = Q0_START + len("Sin codigo aqui para eliminar.")
Q1_START = TEXT.index("Un codigo")
Q1_END = Q1_START + len("Un codigo aqui para quitar.")
Q2_START = TEXT.index("Dos codigos")
Q2_END = Q2_START + len("Dos codigos aqui para submenu.")
FREE_POS = TEXT.index("libre")


@dataclass(frozen=True)
class Built:
    path: Path
    document_id: DocumentId
    q0: QuotationId
    q1: QuotationId
    q2: QuotationId
    code_a: CodeId
    code_b: CodeId


def settle(qapp: QApplication, rounds: int = 4) -> None:
    for _ in range(rounds):
        qapp.processEvents()


def u16(text: str, cp: int) -> int:
    return len(text[:cp].encode("utf-16-le")) // 2


def query(path: Path, sql: str, params: tuple[object, ...] = ()) -> list[tuple[object, ...]]:
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        return list(conn.execute(sql, params).fetchall())
    finally:
        conn.close()


def build(tmp_path: Path) -> Built:
    path = tmp_path / "issue12.aspicio"
    source = tmp_path / "doc.txt"
    source.write_text(TEXT, encoding="utf-8")
    created = ProjectSession.create(path, project_name="Issue 12", author_name="Investigadora")
    assert isinstance(created, SessionOpened)
    with created.session as session:
        document_id = commands.import_text_document(session, source).document_id
        q0 = commands.create_quotation(session, document_id, Q0_START, Q0_END).quotation_id
        q1 = commands.create_quotation(session, document_id, Q1_START, Q1_END).quotation_id
        q2 = commands.create_quotation(session, document_id, Q2_START, Q2_END).quotation_id
        code_a = commands.create_code(session, "Tema_A", color="#225588")
        code_b = commands.create_code(session, "Tema_B", color="#44aa66")
        commands.apply_code(session, q1, code_a)
        commands.apply_code(session, q2, code_a)
        commands.apply_code(session, q2, code_b)
    return Built(path, document_id, q0, q1, q2, code_a, code_b)


def activate_window(window: MainWindow, qapp: QApplication) -> None:
    window.resize(1000, 640)
    window.show()
    window.raise_()
    window.activateWindow()
    settle(qapp, 4)


def open_project(window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, built: Built) -> None:
    prompts.open = built.path
    window.action_open.trigger()
    wait(lambda: window.idle and window._project_open and window.documents.count() == 1)
    window.documents.setCurrentRow(0)
    wait(lambda: window.idle and window._binding is not None and window.document_quotations.count() == 3)
    settle(qapp, 4)


def point_for_position(window: MainWindow, cp: int, *, text: str = TEXT) -> QPoint:
    view = window.text_view
    document = view.document()
    start = u16(text, cp)
    cursor = QTextCursor(document)
    cursor.setPosition(start)
    first = view.cursorRect(cursor)
    cursor.setPosition(min(start + 1, document.characterCount() - 1))
    second = view.cursorRect(cursor)
    width = max(1, second.left() - first.left())
    return QPoint(first.left() + width // 2, first.center().y())


def click_cp(window: MainWindow, qapp: QApplication, cp: int, *, text: str = TEXT) -> None:
    point = point_for_position(window, cp, text=text)
    QTest.mouseClick(window.text_view.viewport(), Qt.MouseButton.LeftButton, pos=point)
    settle(qapp, 4)


def menu_at(window: MainWindow, cp: int, *, text: str = TEXT) -> QMenu:
    return window.quotation.build_text_context_menu(point_for_position(window, cp, text=text))


def action_texts(menu: QMenu) -> list[str]:
    return [action.text() for action in menu.actions() if not action.isSeparator()]


def action_named(menu: QMenu, text: str) -> Any:
    return next(action for action in menu.actions() if action.text() == text)


def row_of(widget: QListWidget, quotation_id: QuotationId) -> int:
    for row in range(widget.count()):
        if str(widget.item(row).data(ID_ROLE)) == str(quotation_id):
            return row
    raise AssertionError("quotation row not found")


def selected_quotation_id(window: MainWindow) -> str:
    item = window.document_quotations.currentItem()
    assert item is not None
    return str(item.data(ID_ROLE))


def has_color(window: MainWindow, hex_color: str) -> bool:
    image = window.text_view.viewport().grab().toImage()
    target = QColor(hex_color)
    for y in range(image.height()):
        for x in range(image.width()):
            if QColor(image.pixel(x, y)) == target:
                return True
    return False


def assert_overlay_cleared(window: MainWindow) -> None:
    assert not window.quotation_popover.isVisible()
    assert window.text_view.active_range is None
    assert window.text_view.active_box() is None
    assert not has_color(window, LIGHT_QUOTATION_TOKENS.outline)
    assert not has_color(window, LIGHT_QUOTATION_TOKENS.tick)


def assert_saved_menu_layout(menu: QMenu, mutation_count: int) -> None:
    separators = [action.isSeparator() for action in menu.actions()]
    assert separators == [False, False, True, *([False] * mutation_count)]


def test_outside_saved_quotation_and_free_selection_keep_copy_and_select_all(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build(tmp_path)
    activate_window(window, qapp)
    open_project(window, prompts, qapp, wait, built)
    assert window.text_view.contextMenuPolicy() == Qt.ContextMenuPolicy.CustomContextMenu

    no_selection = QTextCursor(window.text_view.document())
    no_selection.setPosition(u16(TEXT, FREE_POS))
    window.text_view.setTextCursor(no_selection)
    settle(qapp, 2)
    menu_empty = menu_at(window, FREE_POS + 2)
    assert not action_named(menu_empty, messages.VIEWER_CONTEXT_COPY).isEnabled()
    assert action_named(menu_empty, messages.VIEWER_CONTEXT_SELECT_ALL).isEnabled()
    assert all(not action.isSeparator() for action in menu_empty.actions())
    menu_empty.deleteLater()

    cursor = QTextCursor(window.text_view.document())
    cursor.setPosition(u16(TEXT, FREE_POS))
    cursor.setPosition(u16(TEXT, FREE_POS + 5), QTextCursor.MoveMode.KeepAnchor)
    window.text_view.setTextCursor(cursor)
    settle(qapp, 2)

    menu = menu_at(window, FREE_POS + 2)
    assert menu.accessibleName() == messages.VIEWER_CONTEXT_MENU_ACCESSIBLE
    assert action_texts(menu) == [messages.VIEWER_CONTEXT_COPY, messages.VIEWER_CONTEXT_SELECT_ALL]
    assert action_named(menu, messages.VIEWER_CONTEXT_COPY).isEnabled()
    assert action_named(menu, messages.VIEWER_CONTEXT_SELECT_ALL).isEnabled()
    action_named(menu, messages.VIEWER_CONTEXT_COPY).trigger()
    settle(qapp, 1)
    action_named(menu, messages.VIEWER_CONTEXT_SELECT_ALL).trigger()
    settle(qapp, 2)
    selected = window.text_view.textCursor()
    assert selected.selectionStart() == 0
    assert selected.selectionEnd() == u16(TEXT, len(TEXT))
    menu.deleteLater()


def test_free_selection_inside_saved_quotation_keeps_plain_menu_and_selection(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build(tmp_path)
    activate_window(window, qapp)
    open_project(window, prompts, qapp, wait, built)
    window.document_quotations.setCurrentRow(row_of(window.document_quotations, built.q2))
    settle(qapp, 2)

    start = Q2_START + 2
    end = Q2_START + 9
    cursor = QTextCursor(window.text_view.document())
    cursor.setPosition(u16(TEXT, start))
    cursor.setPosition(u16(TEXT, end), QTextCursor.MoveMode.KeepAnchor)
    window.text_view.setTextCursor(cursor)
    settle(qapp, 2)
    bounds = (cursor.selectionStart(), cursor.selectionEnd())

    menu = menu_at(window, start + 1)
    assert menu.accessibleName() == messages.VIEWER_CONTEXT_MENU_ACCESSIBLE
    assert action_texts(menu) == [messages.VIEWER_CONTEXT_COPY, messages.VIEWER_CONTEXT_SELECT_ALL]
    assert all(not action.isSeparator() for action in menu.actions())
    after = window.text_view.textCursor()
    assert (after.selectionStart(), after.selectionEnd()) == bounds
    menu.deleteLater()


def test_saved_quotation_context_menu_changes_with_assigned_codes(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build(tmp_path)
    activate_window(window, qapp)
    open_project(window, prompts, qapp, wait, built)

    menu0 = menu_at(window, Q0_START + 2)
    assert menu0.accessibleName() == messages.QUOTATION_CONTEXT_MENU_ACCESSIBLE
    assert action_texts(menu0) == [
        messages.VIEWER_CONTEXT_COPY,
        messages.VIEWER_CONTEXT_SELECT_ALL,
        messages.VIEWER_CONTEXT_APPLY_CODE,
        messages.VIEWER_CONTEXT_DELETE_QUOTATION,
    ]
    assert_saved_menu_layout(menu0, 2)
    assert selected_quotation_id(window) == str(built.q0)
    assert window.text_view.active_range == (u16(TEXT, Q0_START), u16(TEXT, Q0_END))
    menu0.deleteLater()

    window.document_quotations.setCurrentRow(row_of(window.document_quotations, built.q0))
    menu1 = menu_at(window, Q1_START + 2)
    assert action_texts(menu1) == [
        messages.VIEWER_CONTEXT_COPY,
        messages.VIEWER_CONTEXT_SELECT_ALL,
        messages.VIEWER_CONTEXT_APPLY_CODE,
        messages.remove_coding_action_text("Tema_A"),
        messages.VIEWER_CONTEXT_DELETE_QUOTATION,
    ]
    assert_saved_menu_layout(menu1, 3)
    assert selected_quotation_id(window) == str(built.q1)
    assert window.text_view.active_range == (u16(TEXT, Q1_START), u16(TEXT, Q1_END))
    menu1.deleteLater()

    menu2 = menu_at(window, Q2_START + 2)
    assert action_texts(menu2) == [
        messages.VIEWER_CONTEXT_COPY,
        messages.VIEWER_CONTEXT_SELECT_ALL,
        messages.VIEWER_CONTEXT_APPLY_CODE,
        messages.REMOVE_CODING,
        messages.VIEWER_CONTEXT_DELETE_QUOTATION,
    ]
    assert_saved_menu_layout(menu2, 3)
    submenu = action_named(menu2, messages.REMOVE_CODING).menu()
    assert submenu is not None
    assert submenu.accessibleName() == messages.QUOTATION_REMOVE_CODE_SUBMENU_ACCESSIBLE
    assert [action.text() for action in submenu.actions()] == ["Tema_A", "Tema_B"]
    assert selected_quotation_id(window) == str(built.q2)
    menu2.deleteLater()


def test_viewer_custom_context_menu_signal_dispatches_to_controller(
    window: MainWindow,
    prompts: FakePrompts,
    qapp: QApplication,
    wait: Wait,
    tmp_path: Path,
) -> None:
    built = build(tmp_path)
    activate_window(window, qapp)
    open_project(window, prompts, qapp, wait, built)
    built_positions: list[QPoint] = []
    events: list[str] = []

    class FakeMenu:
        def exec(self, _global_pos: QPoint) -> int:
            events.append("exec")
            return 0

        def deleteLater(self) -> None:
            events.append("deleteLater")

    fake_menu = FakeMenu()

    def build_and_record(point: QPoint) -> Any:
        built_positions.append(point)
        return fake_menu

    window.quotation.build_text_context_menu = build_and_record  # type: ignore[assignment]
    point = point_for_position(window, Q1_START + 2)
    window.text_view.customContextMenuRequested.emit(point)
    settle(qapp, 2)
    assert len(built_positions) == 1
    assert built_positions[0] == point
    assert events == ["exec", "deleteLater"]


def test_deleting_zero_code_quotation_is_immediate_and_cleans_viewer(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build(tmp_path)
    activate_window(window, qapp)
    open_project(window, prompts, qapp, wait, built)

    click_cp(window, qapp, Q0_START + 2)
    assert window.quotation_popover.isVisible()
    assert window.text_view.active_range is not None
    menu = menu_at(window, Q0_START + 2)
    action_named(menu, messages.VIEWER_CONTEXT_DELETE_QUOTATION).trigger()
    wait(lambda: window.idle and window.document_quotations.count() == 2 and built.q0 not in window._quotations)
    settle(qapp, 3)

    assert prompts.deletion_confirmations_shown == []
    assert window.banner.text().startswith("Cita eliminada")
    assert row_of(window.document_quotations, built.q1) >= 0
    assert row_of(window.document_quotations, built.q2) >= 0
    assert query(built.path, "SELECT count(*) FROM quotation") == [(2,)]
    assert_overlay_cleared(window)
    menu.deleteLater()


def test_deleting_coded_quotation_cancels_and_confirms_before_cleanup(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build(tmp_path)
    activate_window(window, qapp)
    open_project(window, prompts, qapp, wait, built)
    click_cp(window, qapp, Q1_START + 2)
    assert window.quotation_popover.isVisible()

    menu = menu_at(window, Q1_START + 2)
    delete_action = action_named(menu, messages.VIEWER_CONTEXT_DELETE_QUOTATION)
    prompts.deletion_confirmations.append(False)
    delete_action.trigger()
    wait(lambda: window.idle and len(prompts.deletion_confirmations_shown) == 1)
    settle(qapp, 3)
    title, text, accept = prompts.deletion_confirmations_shown[0]
    assert title == messages.DELETE_QUOTATION.rstrip("\u2026")
    assert accept == messages.DELETE_QUOTATION_ACCEPT
    assert "1 codificaci\u00f3n" in text
    assert built.q1 in window._quotations
    assert window.document_quotations.count() == 3
    assert window.banner.text() == messages.DELETION_CANCELLED
    assert query(built.path, "SELECT count(*) FROM quotation") == [(3,)]
    assert not any(kind == "DeleteQuotation" for _, kind, _ in window.request_log)
    menu.deleteLater()

    menu = menu_at(window, Q1_START + 2)
    prompts.deletion_confirmations.append(True)
    action_named(menu, messages.VIEWER_CONTEXT_DELETE_QUOTATION).trigger()
    wait(lambda: window.idle and window.document_quotations.count() == 2 and built.q1 not in window._quotations)
    settle(qapp, 3)
    assert len(prompts.deletion_confirmations_shown) == 2
    assert window.banner.text().startswith("Cita eliminada")
    assert query(built.path, "SELECT count(*) FROM quotation") == [(2,)]
    assert query(built.path, "SELECT count(*) FROM coding WHERE quotation_id = ?", (str(built.q1),)) == [(0,)]
    assert_overlay_cleared(window)
    menu.deleteLater()


def test_unlinking_code_from_submenu_cancels_then_confirms_without_choose_coding(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build(tmp_path)
    activate_window(window, qapp)
    open_project(window, prompts, qapp, wait, built)
    click_cp(window, qapp, Q2_START + 2)
    assert window.quotation_popover.isVisible()
    window.document_quotations.setCurrentRow(row_of(window.document_quotations, built.q0))
    settle(qapp, 2)

    menu = menu_at(window, Q2_START + 2)
    assert selected_quotation_id(window) == str(built.q2)
    submenu = action_named(menu, messages.REMOVE_CODING).menu()
    assert submenu is not None
    prompts.confirmations.append(False)
    action_named(submenu, "Tema_A").trigger()
    wait(lambda: window.idle and len(prompts.confirmation_texts) == 1)
    settle(qapp, 3)
    assert prompts.offered == []
    assert "Tema_A" in prompts.confirmation_texts[-1]
    assert window.banner.text() == messages.REMOVAL_CANCELLED
    assert [coding.code_name for coding in window._quotations[built.q2].codings] == ["Tema_A", "Tema_B"]
    assert not any(kind == "RemoveCoding" for _, kind, _ in window.request_log)
    menu.deleteLater()

    menu = menu_at(window, Q2_START + 2)
    submenu = action_named(menu, messages.REMOVE_CODING).menu()
    assert submenu is not None
    prompts.confirmations.append(True)
    action_named(submenu, "Tema_A").trigger()
    wait(
        lambda: (
            window.idle
            and len(window._quotations[built.q2].codings) == 1
            and window.banner.text() == messages.CODING_REMOVED
        )
    )
    settle(qapp, 3)
    assert prompts.offered == []
    assert [coding.code_name for coding in window._quotations[built.q2].codings] == ["Tema_B"]
    assert query(built.path, "SELECT count(*) FROM coding") == [(2,)]
    label = window.document_quotations.item(row_of(window.document_quotations, built.q2)).text()
    assert label.endswith(f"{messages.CODES_LABEL}: Tema_B")
    assert_overlay_cleared(window)
    menu.deleteLater()


def test_single_code_context_action_unlinks_last_code_and_cleans_viewer(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build(tmp_path)
    activate_window(window, qapp)
    open_project(window, prompts, qapp, wait, built)
    click_cp(window, qapp, Q1_START + 2)
    assert window.quotation_popover.isVisible()

    menu = menu_at(window, Q1_START + 2)
    prompts.confirmations.append(True)
    action_named(menu, messages.remove_coding_action_text("Tema_A")).trigger()
    wait(
        lambda: (
            window.idle
            and not window._quotations[built.q1].codings
            and window.banner.text() == messages.CODING_REMOVED_LAST
        )
    )
    settle(qapp, 3)
    assert prompts.offered == []
    assert built.q1 in window._quotations
    assert window.document_quotations.count() == 3
    label = window.document_quotations.item(row_of(window.document_quotations, built.q1)).text()
    assert label.endswith(messages.NO_CODES)
    assert query(built.path, "SELECT count(*) FROM quotation") == [(3,)]
    assert_overlay_cleared(window)
    menu.deleteLater()


def test_apply_code_context_action_opens_picker_for_right_clicked_quotation(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build(tmp_path)
    activate_window(window, qapp)
    open_project(window, prompts, qapp, wait, built)
    window.codes.setCurrentIndex(QModelIndex())
    settle(qapp, 2)
    assert window.codes.current_code_id() is None
    window.document_quotations.setCurrentRow(row_of(window.document_quotations, built.q0))
    settle(qapp, 2)

    menu = menu_at(window, Q1_START + 2)
    assert selected_quotation_id(window) == str(built.q1)
    log_mark = len(window.request_log)
    prompts.code_picks.append(ExistingCodePick(built.code_b))
    action_named(menu, messages.VIEWER_CONTEXT_APPLY_CODE).trigger()
    wait(
        lambda: (
            window.idle
            and len(prompts.code_picker_offered) == 1
            and any(coding.code_id == built.code_b for coding in window._quotations[built.q1].codings)
        )
    )
    settle(qapp, 3)
    assert len(prompts.code_picker_offered) == 1
    assert [coding.code_name for coding in window._quotations[built.q1].codings] == ["Tema_A", "Tema_B"]
    assert not any(kind == "CreateQuotation" for _, kind, _ in window.request_log)
    assert any(kind == "LoadQuotations" and state == "completed" for _, kind, state in window.request_log[log_mark:])
    assert query(
        built.path,
        "SELECT count(*) FROM coding WHERE quotation_id = ? AND code_id = ?",
        (str(built.q1), str(built.code_b)),
    ) == [(1,)]
    label = window.document_quotations.item(row_of(window.document_quotations, built.q1)).text()
    assert label.endswith(f"{messages.CODES_LABEL}: Tema_A; Tema_B")
    menu.deleteLater()


def test_deleting_last_quotation_collapses_selected_text(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    path = tmp_path / "single.aspicio"
    source = tmp_path / "single.txt"
    text = "Unica cita aqui.\n"
    source.write_text(text, encoding="utf-8")
    created = ProjectSession.create(path, project_name="Single", author_name="Investigadora")
    assert isinstance(created, SessionOpened)
    with created.session as session:
        document_id = commands.import_text_document(session, source).document_id
        quotation_id = commands.create_quotation(
            session, document_id, text.index("Unica"), text.index(" aqui")
        ).quotation_id
    activate_window(window, qapp)
    prompts.open = path
    window.action_open.trigger()
    wait(lambda: window.idle and window._project_open and window.documents.count() == 1)
    window.documents.setCurrentRow(0)
    wait(lambda: window.idle and window._binding is not None and window.document_quotations.count() == 1)
    settle(qapp, 4)
    click_cp(window, qapp, text.index("Unica") + 2, text=text)
    assert window.text_view.textCursor().hasSelection()
    menu = menu_at(window, text.index("Unica") + 2, text=text)
    action_named(menu, messages.VIEWER_CONTEXT_DELETE_QUOTATION).trigger()
    wait(lambda: window.idle and window.document_quotations.count() == 0 and quotation_id not in window._quotations)
    settle(qapp, 3)
    assert prompts.deletion_confirmations_shown == []
    assert not window.text_view.textCursor().hasSelection()
    assert_overlay_cleared(window)
    assert query(path, "SELECT count(*) FROM quotation") == [(0,)]
    menu.deleteLater()


def test_code_names_with_ampersand_are_escaped_in_menu_labels(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    path = tmp_path / "ampersand.aspicio"
    source = tmp_path / "ampersand.txt"
    text = "Primera cita.\nSegunda cita.\n"
    source.write_text(text, encoding="utf-8")
    created = ProjectSession.create(path, project_name="Ampersand", author_name="Investigadora")
    assert isinstance(created, SessionOpened)
    with created.session as session:
        document_id = commands.import_text_document(session, source).document_id
        q1 = commands.create_quotation(session, document_id, text.index("Primera"), text.index(".\nSeg")).quotation_id
        q2 = commands.create_quotation(
            session, document_id, text.index("Segunda"), text.index("cita.\n", 10) + 4
        ).quotation_id
        code_one = commands.create_code(session, "A & B", color="#225588")
        code_two = commands.create_code(session, "C & D", color="#44aa66")
        commands.apply_code(session, q1, code_one)
        commands.apply_code(session, q2, code_one)
        commands.apply_code(session, q2, code_two)
    activate_window(window, qapp)
    prompts.open = path
    window.action_open.trigger()
    wait(lambda: window.idle and window._project_open and window.documents.count() == 1)
    window.documents.setCurrentRow(0)
    wait(lambda: window.idle and window._binding is not None and window.document_quotations.count() == 2)
    settle(qapp, 4)

    menu_single = menu_at(window, text.index("Primera") + 2, text=text)
    assert action_texts(menu_single) == [
        messages.VIEWER_CONTEXT_COPY,
        messages.VIEWER_CONTEXT_SELECT_ALL,
        messages.VIEWER_CONTEXT_APPLY_CODE,
        "Quitar c\u00f3digo: A && B",
        messages.VIEWER_CONTEXT_DELETE_QUOTATION,
    ]
    menu_single.deleteLater()
    menu_multi = menu_at(window, text.index("Segunda") + 2, text=text)
    submenu = action_named(menu_multi, messages.REMOVE_CODING).menu()
    assert submenu is not None
    assert [action.text() for action in submenu.actions()] == ["A && B", "C && D"]
    menu_multi.deleteLater()


UNICODE_TEXT = (
    "Inicio \U0001f600\U0001f600 cafe\u0301 antes.\nCita con emoji \U0001f600 y marca \u0301 dentro.\nFinal libre.\n"
)
UNICODE_QUOTATION_START = UNICODE_TEXT.index("Cita con emoji")
UNICODE_QUOTATION_END = UNICODE_TEXT.index(" dentro.") + len(" dentro.")


def test_mutation_actions_disabled_while_change_pending(
    window: MainWindow,
    prompts: FakePrompts,
    qapp: QApplication,
    wait: Wait,
    monkeypatch: Any,
    tmp_path: Path,
) -> None:
    built = build(tmp_path)
    activate_window(window, qapp)
    open_project(window, prompts, qapp, wait, built)
    menu_before = menu_at(window, Q2_START + 2)
    assert action_named(menu_before, messages.VIEWER_CONTEXT_APPLY_CODE).isEnabled()
    assert action_named(menu_before, messages.REMOVE_CODING).isEnabled()
    assert action_named(menu_before, messages.VIEWER_CONTEXT_DELETE_QUOTATION).isEnabled()
    menu_before.deleteLater()

    monkeypatch.setattr(type(window), "change_pending", property(lambda _self: True))
    menu_single = menu_at(window, Q1_START + 2)
    assert not action_named(menu_single, messages.VIEWER_CONTEXT_APPLY_CODE).isEnabled()
    assert not action_named(menu_single, messages.remove_coding_action_text("Tema_A")).isEnabled()
    assert not action_named(menu_single, messages.VIEWER_CONTEXT_DELETE_QUOTATION).isEnabled()
    assert action_named(menu_single, messages.VIEWER_CONTEXT_COPY).isEnabled()
    assert action_named(menu_single, messages.VIEWER_CONTEXT_SELECT_ALL).isEnabled()
    menu_single.deleteLater()

    menu_multi = menu_at(window, Q2_START + 2)
    assert not action_named(menu_multi, messages.VIEWER_CONTEXT_APPLY_CODE).isEnabled()
    assert not action_named(menu_multi, messages.VIEWER_CONTEXT_DELETE_QUOTATION).isEnabled()
    remove_action = action_named(menu_multi, messages.REMOVE_CODING)
    assert not remove_action.isEnabled()
    submenu = remove_action.menu()
    assert submenu is not None
    assert all(not action.isEnabled() for action in submenu.actions())
    assert action_named(menu_multi, messages.VIEWER_CONTEXT_COPY).isEnabled()
    assert action_named(menu_multi, messages.VIEWER_CONTEXT_SELECT_ALL).isEnabled()
    menu_multi.deleteLater()


def test_empty_document_disables_select_all_in_plain_menu(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    path = tmp_path / "empty.aspicio"
    source = tmp_path / "empty.txt"
    source.write_text("", encoding="utf-8")
    created = ProjectSession.create(path, project_name="Empty", author_name="Investigadora")
    assert isinstance(created, SessionOpened)
    with created.session as session:
        commands.import_text_document(session, source)
    activate_window(window, qapp)
    prompts.open = path
    window.action_open.trigger()
    wait(lambda: window.idle and window._project_open and window.documents.count() == 1)
    window.documents.setCurrentRow(0)
    wait(lambda: window.idle and window._binding is not None and window.document_quotations.count() == 0)
    settle(qapp, 4)
    menu = window.quotation.build_text_context_menu(QPoint(5, 5))
    assert action_texts(menu) == [messages.VIEWER_CONTEXT_COPY, messages.VIEWER_CONTEXT_SELECT_ALL]
    assert not action_named(menu, messages.VIEWER_CONTEXT_COPY).isEnabled()
    assert not action_named(menu, messages.VIEWER_CONTEXT_SELECT_ALL).isEnabled()
    menu.deleteLater()


def test_astral_and_combining_marks_hit_test_with_utf16_and_code_points(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    path = tmp_path / "unicode.aspicio"
    source = tmp_path / "unicode.txt"
    source.write_text(UNICODE_TEXT, encoding="utf-8")
    created = ProjectSession.create(path, project_name="Unicode", author_name="Investigadora")
    assert isinstance(created, SessionOpened)
    with created.session as session:
        document_id = commands.import_text_document(session, source).document_id
        quotation_id = commands.create_quotation(
            session, document_id, UNICODE_QUOTATION_START, UNICODE_QUOTATION_END
        ).quotation_id
        code_id = commands.create_code(session, "Tema", color="#225588")
        commands.apply_code(session, quotation_id, code_id)
    activate_window(window, qapp)
    prompts.open = path
    window.action_open.trigger()
    wait(lambda: window.idle and window._project_open and window.documents.count() == 1)
    window.documents.setCurrentRow(0)
    wait(lambda: window.idle and window._binding is not None and window.document_quotations.count() == 1)
    settle(qapp, 4)
    assert u16(UNICODE_TEXT, UNICODE_QUOTATION_START) > UNICODE_QUOTATION_START

    menu = menu_at(window, UNICODE_QUOTATION_START + 2, text=UNICODE_TEXT)
    assert selected_quotation_id(window) == str(quotation_id)
    assert window.text_view.active_range == (
        u16(UNICODE_TEXT, UNICODE_QUOTATION_START),
        u16(UNICODE_TEXT, UNICODE_QUOTATION_END),
    )
    assert action_named(menu, messages.remove_coding_action_text("Tema")).isEnabled()
    prompts.confirmations.append(True)
    action_named(menu, messages.remove_coding_action_text("Tema")).trigger()
    wait(
        lambda: (
            window.idle
            and not window._quotations[quotation_id].codings
            and window.banner.text() == messages.CODING_REMOVED_LAST
        )
    )
    settle(qapp, 3)
    assert query(path, "SELECT count(*) FROM coding") == [(0,)]
    assert_overlay_cleared(window)
    menu.deleteLater()
