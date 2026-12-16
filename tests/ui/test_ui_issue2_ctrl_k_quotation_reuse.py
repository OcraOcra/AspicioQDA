"""Issue #2: Ctrl+K must not duplicate a quotation created with Ctrl+Q (or already present for the selection).

Synthetic Unicode text only (includes a combining acute accent); offscreen and native Windows compatible.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from tests.ui.conftest import FakePrompts

from aspicioqda.app import commands
from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.domain.errors import ErrorCode, StorageError
from aspicioqda.domain.ids import CodeId, DocumentId, QuotationId
from aspicioqda.ui import messages
from aspicioqda.ui import worker as worker_module
from aspicioqda.ui.code_picker import ExistingCodePick, NewCodePick
from aspicioqda.ui.main_window import ID_ROLE, MainWindow

type Wait = Callable[[Callable[[], bool]], None]

TEXT = "cafe\u0301 y documento de prueba con texto suficiente.\n"


@dataclass(frozen=True)
class Built:
    path: Path
    document_id: DocumentId
    existing_quotation_id: QuotationId
    code_id: CodeId
    second_quotation_id: QuotationId | None = None


def settle(qapp: QApplication, rounds: int = 3) -> None:
    for _ in range(rounds):
        qapp.processEvents()


def u16(text: str, cp: int) -> int:
    return len(text[:cp].encode("utf-16-le")) // 2


def select_text(window: MainWindow, text: str, start: int, end: int) -> None:
    cursor = window.text_view.textCursor()
    cursor.setPosition(u16(text, start))
    cursor.setPosition(u16(text, end), QTextCursor.MoveMode.KeepAnchor)
    window.text_view.setTextCursor(cursor)


def query(path: Path, sql: str, params: tuple[object, ...] = ()) -> list[tuple[object, ...]]:
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        return list(conn.execute(sql, params).fetchall())
    finally:
        conn.close()


def build(tmp_path: Path, *, duplicate_range: bool = False) -> Built:
    path = tmp_path / ("issue2_duplicate.aspicio" if duplicate_range else "issue2.aspicio")
    source = tmp_path / "doc.txt"
    source.write_text(TEXT, encoding="utf-8")
    created = ProjectSession.create(path, project_name="Issue 2", author_name="Investigadora")
    assert isinstance(created, SessionOpened)
    with created.session as session:
        document_id = commands.import_text_document(session, source).document_id
        existing = commands.create_quotation(session, document_id, 0, 5).quotation_id
        second = commands.create_quotation(session, document_id, 0, 5).quotation_id if duplicate_range else None
        code_id = commands.create_code(session, "Tema")
    return Built(path, document_id, existing, code_id, second)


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
    *,
    quotation_count: int = 1,
) -> None:
    prompts.open = built.path
    window.action_open.trigger()
    wait(lambda: window.idle and window._project_open and window.documents.count() == 1)
    window.documents.setCurrentRow(0)
    wait(lambda: window.idle and window._binding is not None and window.document_quotations.count() == quotation_count)
    settle(qapp, 4)


def request_ids(window: MainWindow, name: str) -> list[int]:
    return sorted({request_id for request_id, kind, _ in window.request_log if kind == name})


def stored_quotations(path: Path, document_id: DocumentId) -> list[tuple[object, ...]]:
    return query(
        path,
        "SELECT id, start_cp, end_cp FROM quotation WHERE document_id = ? ORDER BY start_cp, end_cp, id",
        (str(document_id),),
    )


def test_ctrl_q_then_ctrl_k_on_same_selection_reuses_quotation_without_duplicate(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build(tmp_path)
    activate_window(window, qapp)
    open_project(window, prompts, qapp, wait, built)
    start, end = TEXT.index("documento"), TEXT.index("suficiente")
    select_text(window, TEXT, start, end)
    window.text_view.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp, 2)

    # Ctrl+Q creates one quotation and selects it in the right-hand panel (collapsing the text selection).
    QTest.keyClick(window.text_view, Qt.Key.Key_Q, Qt.KeyboardModifier.ControlModifier)
    wait(lambda: window.idle and window.document_quotations.count() == 2)
    new_id = QuotationId(str(window.document_quotations.currentItem().data(ID_ROLE)))
    assert stored_quotations(built.path, built.document_id) == [
        (str(built.existing_quotation_id), 0, 5),
        (str(new_id), start, end),
    ]

    # Ctrl+K immediately afterwards on the same selection must code the existing quotation, not duplicate it.
    prompts.code_picks.append(ExistingCodePick(built.code_id))
    QTest.keyClick(window.text_view, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier)
    wait(
        lambda: (
            window.idle
            and len(prompts.code_picker_offered) == 1
            and any(coding.code_id == built.code_id for coding in window._quotations[new_id].codings)
        )
    )
    settle(qapp, 2)

    assert window.banner.text() == messages.CODE_APPLIED
    assert window.document_quotations.count() == 2
    assert len(request_ids(window, "CreateQuotation")) == 1
    assert len(request_ids(window, "ApplyCode")) == 1
    assert stored_quotations(built.path, built.document_id) == [
        (str(built.existing_quotation_id), 0, 5),
        (str(new_id), start, end),
    ]
    assert query(
        built.path,
        "SELECT count(*) FROM coding WHERE quotation_id = ? AND code_id = ?",
        (str(new_id), str(built.code_id)),
    ) == [(1,)]


def test_ctrl_k_reuses_existing_quotation_with_exact_same_grapheme_range(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build(tmp_path)
    activate_window(window, qapp)
    open_project(window, prompts, qapp, wait, built)

    # The existing quotation is exactly [0, 5): the composed "cafe\u0301" grapheme at the start of the text.
    select_text(window, TEXT, 0, 5)
    window.text_view.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp, 2)
    prompts.code_picks.append(ExistingCodePick(built.code_id))
    QTest.keyClick(window.text_view, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier)
    wait(
        lambda: (
            window.idle
            and len(prompts.code_picker_offered) == 1
            and any(
                coding.code_id == built.code_id for coding in window._quotations[built.existing_quotation_id].codings
            )
        )
    )
    settle(qapp, 2)

    assert request_ids(window, "CreateQuotation") == []
    assert len(request_ids(window, "ApplyCode")) == 1
    assert window.document_quotations.count() == 1
    assert stored_quotations(built.path, built.document_id) == [(str(built.existing_quotation_id), 0, 5)]
    assert query(
        built.path,
        "SELECT count(*) FROM coding WHERE quotation_id = ? AND code_id = ?",
        (str(built.existing_quotation_id), str(built.code_id)),
    ) == [(1,)]


def test_ctrl_k_with_empty_text_selection_reuses_right_panel_selected_quotation(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build(tmp_path)
    activate_window(window, qapp)
    open_project(window, prompts, qapp, wait, built)
    window.document_quotations.setCurrentRow(0)  # selected in the right-hand panel; text selection collapses
    window.text_view.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp, 2)
    assert not window.text_view.textCursor().hasSelection()

    prompts.code_picks.append(ExistingCodePick(built.code_id))
    QTest.keyClick(window.text_view, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier)
    wait(
        lambda: (
            window.idle
            and len(prompts.code_picker_offered) == 1
            and any(
                coding.code_id == built.code_id for coding in window._quotations[built.existing_quotation_id].codings
            )
        )
    )
    settle(qapp, 2)

    assert request_ids(window, "CreateQuotation") == []
    assert len(request_ids(window, "ApplyCode")) == 1
    assert window.document_quotations.count() == 1
    assert stored_quotations(built.path, built.document_id) == [(str(built.existing_quotation_id), 0, 5)]


def test_ctrl_k_with_new_code_after_ctrl_q_reuses_quotation_and_creates_code(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build(tmp_path)
    activate_window(window, qapp)
    open_project(window, prompts, qapp, wait, built)
    start, end = TEXT.index("documento"), TEXT.index("prueba")
    select_text(window, TEXT, start, end)
    window.text_view.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp, 2)

    QTest.keyClick(window.text_view, Qt.Key.Key_Q, Qt.KeyboardModifier.ControlModifier)
    wait(lambda: window.idle and window.document_quotations.count() == 2)
    new_id = QuotationId(str(window.document_quotations.currentItem().data(ID_ROLE)))

    prompts.code_picks.append(NewCodePick("Nuevo tema"))
    QTest.keyClick(window.text_view, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier)
    wait(
        lambda: (
            window.idle
            and len(prompts.code_picker_offered) == 1
            and any(coding.code_name == "Nuevo tema" for coding in window._quotations[new_id].codings)
        )
    )
    settle(qapp, 2)

    assert window.document_quotations.count() == 2
    assert len(request_ids(window, "CreateQuotation")) == 1
    assert len(request_ids(window, "CreateCode")) == 1
    assert len(request_ids(window, "ApplyCode")) == 1
    assert stored_quotations(built.path, built.document_id) == [
        (str(built.existing_quotation_id), 0, 5),
        (str(new_id), start, end),
    ]
    assert query(
        built.path,
        "SELECT count(*) FROM coding c JOIN code k ON k.id = c.code_id WHERE c.quotation_id = ? AND k.name = ?",
        (str(new_id), "Nuevo tema"),
    ) == [(1,)]


def test_ctrl_k_with_different_selection_creates_new_quotation_even_when_panel_row_selected(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build(tmp_path)
    activate_window(window, qapp)
    open_project(window, prompts, qapp, wait, built)
    window.document_quotations.setCurrentRow(0)  # existing quotation selected in the right-hand panel
    start, end = TEXT.index("documento"), TEXT.index("prueba")
    select_text(window, TEXT, start, end)  # a different, non-empty selection in the document
    window.text_view.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp, 2)
    assert window.text_view.textCursor().hasSelection()

    prompts.code_picks.append(ExistingCodePick(built.code_id))
    QTest.keyClick(window.text_view, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier)
    wait(lambda: window.idle and len(prompts.code_picker_offered) == 1 and window.document_quotations.count() == 2)
    settle(qapp, 2)

    new_ids = [qid for qid in window._quotations if qid != str(built.existing_quotation_id)]
    assert len(new_ids) == 1
    new_id = QuotationId(new_ids[0])
    assert len(request_ids(window, "CreateQuotation")) == 1
    assert len(request_ids(window, "ApplyCode")) == 1
    assert stored_quotations(built.path, built.document_id) == [
        (str(built.existing_quotation_id), 0, 5),
        (str(new_id), start, end),
    ]
    assert query(
        built.path,
        "SELECT count(*) FROM coding WHERE quotation_id = ?",
        (str(built.existing_quotation_id),),
    ) == [(0,)]
    assert query(
        built.path,
        "SELECT count(*) FROM coding WHERE quotation_id = ? AND code_id = ?",
        (str(new_id), str(built.code_id)),
    ) == [(1,)]


def test_ctrl_k_prefers_selected_quotation_when_duplicates_share_the_exact_range(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build(tmp_path, duplicate_range=True)
    assert built.second_quotation_id is not None
    activate_window(window, qapp)
    open_project(window, prompts, qapp, wait, built, quotation_count=2)
    first_in_dict = QuotationId(next(iter(window._quotations)))
    target_id = built.second_quotation_id if first_in_dict != built.second_quotation_id else built.existing_quotation_id
    other_id = built.existing_quotation_id if target_id == built.second_quotation_id else built.second_quotation_id

    for row in range(window.document_quotations.count()):
        if str(window.document_quotations.item(row).data(ID_ROLE)) == str(target_id):
            window.document_quotations.setCurrentRow(row)
            break
    else:  # pragma: no cover - both quotations are listed
        raise AssertionError("target quotation row not found")
    select_text(window, TEXT, 0, 5)
    window.text_view.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp, 2)
    assert window.text_view.textCursor().hasSelection()

    prompts.code_picks.append(ExistingCodePick(built.code_id))
    QTest.keyClick(window.text_view, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier)
    wait(
        lambda: (
            window.idle
            and len(prompts.code_picker_offered) == 1
            and any(coding.code_id == built.code_id for coding in window._quotations[target_id].codings)
        )
    )
    settle(qapp, 2)

    assert request_ids(window, "CreateQuotation") == []
    assert len(request_ids(window, "ApplyCode")) == 1
    assert window.document_quotations.count() == 2
    assert query(
        built.path,
        "SELECT count(*) FROM coding WHERE quotation_id = ? AND code_id = ?",
        (str(target_id), str(built.code_id)),
    ) == [(1,)]
    assert query(
        built.path,
        "SELECT count(*) FROM coding WHERE quotation_id = ?",
        (str(other_id),),
    ) == [(0,)]


def test_ctrl_k_new_code_apply_failure_on_reused_quotation_reports_partial_success(
    window: MainWindow,
    prompts: FakePrompts,
    qapp: QApplication,
    wait: Wait,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    built = build(tmp_path)
    activate_window(window, qapp)
    open_project(window, prompts, qapp, wait, built)
    select_text(window, TEXT, 0, 5)
    window.text_view.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp, 2)

    real_apply = commands.apply_code
    failures = [StorageError(ErrorCode.PROJECT_BUSY)]

    def apply_once_failing(*args: Any) -> Any:
        if failures:
            raise failures.pop()
        return real_apply(*args)

    monkeypatch.setattr(worker_module, "apply_code", apply_once_failing)
    prompts.code_picks.append(NewCodePick("Nuevo tema"))
    QTest.keyClick(window.text_view, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier)
    wait(
        lambda: (
            window.idle
            and len(prompts.code_picker_offered) == 1
            and window.banner_kind == "partial"
            and any(node.name == "Nuevo tema" for node in window._code_nodes_snapshot())
        )
    )
    settle(qapp, 2)

    failure = messages.refusal_text("PROJECT_BUSY", None, None)
    assert window.banner_kind == "partial"
    assert window.banner.text() == messages.new_code_apply_failed_text(failure)
    assert window.banner.text() != messages.coding_failed_text(failure)
    assert request_ids(window, "CreateQuotation") == []
    assert len(request_ids(window, "CreateCode")) == 1
    assert len(request_ids(window, "ApplyCode")) == 1
    assert window.document_quotations.count() == 1
    assert stored_quotations(built.path, built.document_id) == [(str(built.existing_quotation_id), 0, 5)]
    assert query(built.path, "SELECT count(*) FROM coding") == [(0,)]
    assert query(built.path, "SELECT count(*) FROM code WHERE name = ?", ("Nuevo tema",)) == [(1,)]
