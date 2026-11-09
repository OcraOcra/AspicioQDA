"""Stage 5.4: request lifecycle, duplicate prevention, stale replies, shutdown, highlights and navigation, partial
coding feedback and the acting author (offscreen; real worker thread; synthetic projects and texts only).

Blocking a command on the worker thread uses a gate (a ``threading.Event``) around the real application command, so
"queued", "running" and "closing while running" are reached deterministically, without sleeps or process kills.
"""

import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication, QListWidget

from aspicioqda.app import commands
from aspicioqda.app.queries import code_hierarchy, coded_quotations, list_documents, quotations_by_document
from aspicioqda.app.session import BackupWarning, ProjectSession, SessionOpened
from aspicioqda.domain.errors import ErrorCode, StorageError
from aspicioqda.storage.locking import acquire_project_lock
from aspicioqda.ui import messages
from aspicioqda.ui import worker as worker_module
from aspicioqda.ui.main_window import HIGHLIGHT, HIGHLIGHT_SELECTED, ID_ROLE, MainWindow
from aspicioqda.ui.text_bridge import expected_raw_text
from aspicioqda.ui.worker import Reply

type Wait = Callable[[Callable[[], bool]], None]
CREATOR = "Autora sint\u00e9tica"


# --- helpers ---------------------------------------------------------------------------------------------------------


def settle(window: MainWindow, wait: Wait) -> None:
    wait(lambda: window.idle)


def u16(text: str, cp: int) -> int:
    return len(text[:cp].encode("utf-16-le")) // 2


def select_text(window: MainWindow, anchor: int, position: int) -> None:
    cursor = window.text_view.textCursor()
    cursor.setPosition(anchor)
    cursor.setPosition(position, QTextCursor.MoveMode.KeepAnchor)
    window.text_view.setTextCursor(cursor)


def select_row(widget: QListWidget, identifier: str) -> None:
    for row in range(widget.count()):
        if widget.item(row).data(ID_ROLE) == identifier:
            widget.setCurrentRow(row)
            return
    raise AssertionError("row not found")


def create(window: MainWindow, prompts: Any, wait: Wait, path: Path) -> None:
    prompts.new = (path, "Proyecto sint\u00e9tico", CREATOR)
    window.action_new.trigger()
    settle(window, wait)
    assert window.status_label.text().startswith("Proyecto abierto")


def import_text(window: MainWindow, prompts: Any, wait: Wait, path: Path, text: str) -> None:
    path.write_bytes(text.encode())
    prompts.imports.append(path)
    window.action_import.trigger()
    settle(window, wait)


def quote(window: MainWindow, wait: Wait, text: str, start: int, end: int) -> None:
    select_text(window, u16(text, start), u16(text, end))
    window.action_quote.trigger()
    settle(window, wait)


def states(window: MainWindow, kind: str) -> list[list[str]]:
    """The state transitions of every request of one kind, in submission order."""
    by_id: dict[int, list[str]] = {}
    for request_id, name, state in window.request_log:
        if name == kind:
            by_id.setdefault(request_id, []).append(state)
    return [by_id[request_id] for request_id in sorted(by_id)]


def highlights(window: MainWindow) -> list[tuple[int, int, bool]]:
    """``(start, end, emphasized)`` in UTF-16 units for each highlight, in drawing order."""
    return [
        (s.cursor.selectionStart(), s.cursor.selectionEnd(), s.format.background().color() == HIGHLIGHT_SELECTED)
        for s in window.text_view.extraSelections()
    ]


def lock_is_free(path: Path) -> bool:
    with acquire_project_lock(path, retry_seconds=0):
        return True


class Gate:
    """Holds one application command on the worker thread until released (``entered`` once it is running)."""

    def __init__(self) -> None:
        self.entered = threading.Event()
        self.release = threading.Event()

    def around(self, command: Callable[..., Any]) -> Callable[..., Any]:
        def held(*args: Any, **kwargs: Any) -> Any:
            self.entered.set()
            assert self.release.wait(30)
            return command(*args, **kwargs)

        return held


def opened(path: Path) -> ProjectSession:
    result = ProjectSession.open(path)
    assert isinstance(result, SessionOpened)
    return result.session


# --- request lifecycle -----------------------------------------------------------------------------------------------


def test_repeated_clicks_submit_each_change_once(window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path) -> None:
    create(window, prompts, wait, tmp_path / "estudio.aspicio")
    source = tmp_path / "entrevista.txt"
    source.write_bytes(b"texto de prueba para citar")
    prompts.imports = [source, source]
    window.action_import.trigger()
    window.action_import.trigger()  # disabled by the first click: never even prompts
    window.import_document()  # a direct call is refused too
    assert prompts.imports == [source] and window.banner.text() == messages.OPERATION_IN_PROGRESS
    settle(window, wait)
    assert window.documents.count() == 1 and len(states(window, "ImportDocument")) == 1

    select_text(window, 0, 5)
    window.action_quote.trigger()
    window.action_quote.trigger()
    window.create_quotation()
    settle(window, wait)
    assert window.document_quotations.count() == 1 and len(states(window, "CreateQuotation")) == 1

    prompts.code_names = ["Tema", "Otro"]
    window.action_new_code.trigger()
    window.action_new_code.trigger()
    window.new_code()
    settle(window, wait)
    assert window.codes.code_count() == 1 and prompts.code_names == ["Otro"]

    window.document_quotations.setCurrentRow(0)
    window.action_apply.trigger()
    window.action_apply.trigger()
    window.apply_code()
    settle(window, wait)
    assert window.banner.text() == messages.CODE_APPLIED  # not a DUPLICATE_CODING refusal from a second click
    assert len(states(window, "ApplyCode")) == 1 and window.coded_quotations.count() == 1


def test_busy_indicator_and_request_states(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    create(window, prompts, wait, tmp_path / "estudio.aspicio")
    assert window.busy_indicator.text() == ""
    import_text(window, prompts, wait, tmp_path / "a.txt", "primer documento")
    import_text(window, prompts, wait, tmp_path / "b.txt", "segundo documento")
    window.documents.setCurrentRow(0)
    settle(window, wait)

    gate = Gate()
    monkeypatch.setattr(worker_module, "create_quotation_for_anchor", gate.around(commands.create_quotation_for_anchor))
    select_text(window, 0, 5)
    window.action_quote.trigger()
    assert states(window, "CreateQuotation") == [["queued"]]
    assert window.busy_indicator.text() == f"{messages.BUSY['CreateQuotation']} (en espera)"
    wait(lambda: states(window, "CreateQuotation") == [["queued", "running"]])
    assert window.busy_indicator.text() == messages.BUSY["CreateQuotation"]
    changes = (
        window.action_quote,
        window.action_quote_code,
        window.action_import,
        window.action_close,
        window.action_new_code,
        window.action_apply,
        window.action_add_author,
    )
    assert not any(action.isEnabled() for action in changes) and not window.author_combo.isEnabled()

    window.documents.setCurrentRow(1)  # reading stays possible; it waits behind the change
    # Stage A7.4: choosing a document queues two reads, the document itself and its attributes.
    assert window.busy_indicator.text() == f"{messages.BUSY['CreateQuotation']} (2 en espera)"
    gate.release.set()
    settle(window, wait)
    assert states(window, "CreateQuotation") == [["queued", "running", "completed"]]
    assert window.busy_indicator.text() == "" and all(
        action.isEnabled() for action in changes if action is not window.action_quote_code
    )
    assert window.banner.text() == messages.QUOTATION_SAVED  # saved, although another document is on screen now
    assert window.text_view.toPlainText() == "segundo documento" and window.document_quotations.count() == 0
    assert states(window, "LoadQuotations")[-1][-1] == "discarded"  # the reload for document a was not applied
    window.documents.setCurrentRow(0)
    settle(window, wait)
    assert window.document_quotations.count() == 1 and len(highlights(window)) == 1

    prompts.imports = [tmp_path / "no-existe.txt"]
    window.action_import.trigger()
    settle(window, wait)
    assert states(window, "ImportDocument")[-1] == ["queued", "running", "failed"]
    assert window.banner_kind == "refusal" and window.action_import.isEnabled() and window.busy_indicator.text() == ""


def test_out_of_order_and_stale_replies_never_change_the_display(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path
) -> None:
    create(window, prompts, wait, tmp_path / "estudio.aspicio")
    import_text(window, prompts, wait, tmp_path / "a.txt", "texto del documento a")
    import_text(window, prompts, wait, tmp_path / "b.txt", "texto del documento b")
    collected: list[Reply] = []
    window.worker.replied.disconnect(window._on_reply)
    window.worker.replied.connect(collected.append)
    try:
        window.documents.setCurrentRow(0)
        window.documents.setCurrentRow(1)
        wait(lambda: len(collected) == 4)  # Stage A7.4: each selection also reads the document's attributes
        older, newer = (r for r in collected if type(r.request).__name__ == "LoadDocument")
        window._on_reply(newer)
        window._on_reply(older)  # arrives last, but belongs to a document the user already left
        window._on_reply(Reply(10_000, older.request, older.value, None))  # an id the window never issued
        for reply in collected:  # the attribute reads: the one of the document that was left is obsolete too
            if type(reply.request).__name__ != "LoadDocument":
                window._on_reply(reply)
    finally:
        window.worker.replied.disconnect(collected.append)
        window.worker.replied.connect(window._on_reply)
    assert window.text_view.toPlainText() == "texto del documento b" and window.idle
    assert states(window, "LoadDocument")[-2:] == [
        ["queued", "running", "completed", "discarded"],
        ["queued", "running", "completed"],
    ]


def test_closing_the_project_with_reads_pending_discards_their_replies(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path
) -> None:
    path = tmp_path / "estudio.aspicio"
    create(window, prompts, wait, path)
    import_text(window, prompts, wait, tmp_path / "a.txt", "texto a")
    import_text(window, prompts, wait, tmp_path / "b.txt", "texto b")
    window.documents.setCurrentRow(0)  # a read is queued ...
    assert window.action_close.isEnabled()  # ... reads do not block closing
    window.action_close.trigger()
    settle(window, wait)
    assert states(window, "LoadDocument")[-1][-1] == "discarded"
    assert window.status_label.text() == "Sin proyecto abierto" and window.text_view.toPlainText() == ""
    assert window.documents.count() == 0 and window.author_combo.count() == 0 and lock_is_free(path)

    prompts.open = path
    window.action_open.trigger()
    settle(window, wait)
    assert window.documents.count() == 2 and window.text_view.toPlainText() == ""


def test_closing_the_window_lets_the_running_operation_finish(
    qapp: QApplication, prompts: Any, wait: Wait, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "estudio.aspicio"
    window = MainWindow(prompts=prompts)
    create(window, prompts, wait, path)
    gate = Gate()
    monkeypatch.setattr(worker_module, "import_text_document", gate.around(commands.import_text_document))
    source = tmp_path / "entrevista.txt"
    source.write_bytes(b"texto importado mientras se cierra")
    prompts.imports = [source]
    window.action_import.trigger()
    wait(gate.entered.is_set)

    seen: dict[str, object] = {}

    def while_closing() -> None:  # runs inside closeEvent, while the worker still holds the import
        seen["busy"] = window.busy_indicator.text()
        seen["banner"] = window.banner.text()
        seen["enabled"] = [a.isEnabled() for a in (window.action_import, window.action_close, window.action_open)]
        prompts.imports = [source]
        window.import_document()  # a new request is not accepted once closing has begun
        seen["prompted"] = not prompts.imports
        gate.release.set()

    QTimer.singleShot(100, while_closing)
    window.close()
    assert window.worker.isFinished() and lock_is_free(path)
    assert seen == {
        "busy": messages.BUSY["CloseProject"],
        "banner": messages.CLOSING,
        "enabled": [False, False, False],
        "prompted": False,
    }
    assert states(window, "ImportDocument") == [["queued", "running", "completed", "discarded"]]

    session = opened(path)  # the import completed and was committed before the project closed
    try:
        assert len(list_documents(session)) == 1
    finally:
        session.close()
    again = MainWindow(prompts=prompts)
    try:
        prompts.open = path
        again.action_open.trigger()
        settle(again, wait)
        assert again.documents.count() == 1
    finally:
        again.close()
    assert again.worker.isFinished() and lock_is_free(path)


# --- highlights and navigation ---------------------------------------------------------------------------------------

TEXT = "Uno \U0001f600 dos\ncaf\u00e9 y cafe\u0301 tres\n\U0001f6b2\U0001f6b2 fin"


def test_overlapping_highlights_follow_the_stored_anchors(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path
) -> None:
    create(window, prompts, wait, tmp_path / "estudio.aspicio")
    import_text(window, prompts, wait, tmp_path / "t.txt", TEXT)
    combining = TEXT.index("\u0301")
    anchors = [
        (4, 9),  # the emoji and " dos"
        (6, combining + 1),  # "dos" across the line break up to and including the combining mark: overlaps the first
        (TEXT.index("\U0001f6b2"), TEXT.index("\U0001f6b2") + 2),  # two astral characters
    ]
    for start, end in anchors:
        quote(window, wait, TEXT, start, end)
    stored = sorted((q.start, q.end, q.text_snapshot) for q in window._quotations.values())
    assert stored == sorted((s, e, TEXT[s:e]) for s, e in anchors)

    drawn = highlights(window)
    assert sorted((s, e) for s, e, _ in drawn) == sorted((u16(TEXT, s), u16(TEXT, e)) for s, e in anchors)
    last = anchors[-1]  # the quotation created last is selected: drawn last and emphasized
    assert drawn[-1] == (u16(TEXT, last[0]), u16(TEXT, last[1]), True)
    assert [emphasized for *_, emphasized in drawn] == [False, False, True]
    assert all(
        s.format.background().color() in (HIGHLIGHT, HIGHLIGHT_SELECTED) for s in window.text_view.extraSelections()
    )

    document = window.text_view.document()  # highlighting never touches the text
    assert document.toRawText() == expected_raw_text(TEXT) and window.text_view.toPlainText() == TEXT
    assert not document.isModified() and not document.isUndoAvailable()


def test_switching_documents_rebuilds_the_highlights(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path
) -> None:
    create(window, prompts, wait, tmp_path / "estudio.aspicio")
    import_text(window, prompts, wait, tmp_path / "a.txt", TEXT)
    quote(window, wait, TEXT, 0, 3)
    import_text(window, prompts, wait, tmp_path / "b.txt", "otro texto sin citas")
    assert window.text_view.toPlainText() == "otro texto sin citas" and highlights(window) == []
    window.documents.setCurrentRow(0)
    settle(window, wait)
    assert [(s, e) for s, e, _ in highlights(window)] == [(0, 3)]


def test_selecting_a_quotation_navigates_and_scrolls_to_it(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path
) -> None:
    text = "".join(f"l\u00ednea {n}\n" for n in range(300)) + "final \U0001f600 aqu\u00ed\n"
    window.resize(700, 300)
    window.show()
    create(window, prompts, wait, tmp_path / "estudio.aspicio")
    import_text(window, prompts, wait, tmp_path / "largo.txt", text)
    quote(window, wait, text, 0, 5)
    late = (text.index("l\u00ednea 298"), text.index("aqu\u00ed") + 4)  # multi-line, after an emoji
    quote(window, wait, text, *late)
    early_id, late_id = (q.quotation_id for q in sorted(window._quotations.values(), key=lambda q: q.start))
    view = window.text_view
    bar = view.verticalScrollBar()

    select_row(window.document_quotations, early_id)
    assert view.textCursor().position() == 0 and bar.value() == 0
    select_row(window.document_quotations, late_id)
    assert view.textCursor().position() == u16(text, late[0]) and not view.textCursor().hasSelection()
    assert bar.value() > 0 and view.viewport().rect().intersects(view.cursorRect())
    end = QTextCursor(view.document())
    end.setPosition(u16(text, late[1]))
    assert view.viewport().rect().intersects(view.cursorRect(end))
    assert highlights(window)[-1] == (u16(text, late[0]), u16(text, late[1]), True)
    assert view.toPlainText() == text


def test_a_document_qt_cannot_show_faithfully_has_no_quotations_or_highlights(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path
) -> None:
    create(window, prompts, wait, tmp_path / "estudio.aspicio")
    source = tmp_path / "feff.txt"
    source.write_bytes("\ufeff\ufeffempieza con U+FEFF".encode())  # the BOM is removed; a second U+FEFF stays
    prompts.imports = [source]
    window.action_import.trigger()
    settle(window, wait)
    assert window.banner_kind == "warning" and window.banner.text() == messages.DISPLAY_PROBLEM
    assert not window.action_quote.isEnabled() and not window.action_quote_code.isEnabled()
    assert highlights(window) == []
    select_text(window, 0, 3)
    window.create_quotation()
    assert window.banner.text() == messages.SELECTION["display_differs_from_canonical_text"]
    assert window.idle and window.document_quotations.count() == 0


# --- partial success -------------------------------------------------------------------------------------------------


def test_a_saved_quotation_stays_saved_when_coding_fails_and_the_retry_does_not_duplicate_it(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "estudio.aspicio"
    create(window, prompts, wait, path)
    import_text(window, prompts, wait, tmp_path / "t.txt", TEXT)
    prompts.code_names = ["Tema"]
    window.action_new_code.trigger()
    settle(window, wait)
    real_apply = commands.apply_code
    failures = [StorageError(ErrorCode.PROJECT_BUSY)]

    def apply_once_failing(*args: Any) -> Any:
        if failures:
            raise failures.pop()
        return real_apply(*args)

    monkeypatch.setattr(worker_module, "apply_code", apply_once_failing)
    select_text(window, u16(TEXT, 4), u16(TEXT, 9))
    assert window.action_quote_code.isEnabled()
    window.action_quote_code.trigger()
    settle(window, wait)
    assert states(window, "CreateQuotation") == [["queued", "running", "completed"]]
    assert states(window, "ApplyCode") == [["queued", "running", "failed"]]
    assert window.banner_kind == "partial" and "sin codificar" in window.banner.text()
    assert "(PROJECT_BUSY)" in window.banner.text() and "no se vuelve a crear" in window.banner.text()
    assert window.document_quotations.count() == 1 and window.document_quotations.currentRow() == 0
    assert window.coded_quotations.count() == 0

    window.action_apply.trigger()  # the retry codes the existing quotation
    settle(window, wait)
    assert window.banner.text() == messages.CODE_APPLIED and window.coded_quotations.count() == 1
    assert window.document_quotations.count() == 1 and len(states(window, "CreateQuotation")) == 1

    select_text(window, u16(TEXT, 0), u16(TEXT, 3))  # the same workflow when nothing fails
    window.action_quote_code.trigger()
    settle(window, wait)
    assert window.banner.text() == messages.QUOTATION_SAVED_AND_CODED and window.coded_quotations.count() == 2

    window.action_close.trigger()
    settle(window, wait)
    session = opened(path)
    try:
        [document] = list_documents(session)
        assert sorted((q.start, q.end) for q in quotations_by_document(session, document.document_id)) == [
            (0, 3),
            (4, 9),
        ]
        [code] = code_hierarchy(session)
        assert sorted((q.start, q.end) for q in coded_quotations(session, code.code_id)) == [(0, 3), (4, 9)]
    finally:
        session.close()


# --- acting author ---------------------------------------------------------------------------------------------------


def test_the_acting_author_is_shown_added_and_selected(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path
) -> None:
    path = tmp_path / "estudio.aspicio"
    create(window, prompts, wait, path)
    combo = window.author_combo
    assert combo.count() == 1 and combo.currentText() == CREATOR and combo.isEnabled()
    creator = combo.currentData()

    prompts.author_names = ["Segunda persona", "Tercera"]
    window.action_add_author.trigger()
    window.action_add_author.trigger()
    settle(window, wait)
    assert prompts.author_names == ["Tercera"] and combo.count() == 2
    assert combo.currentText() == "Segunda persona" and window.banner.text() == messages.AUTHOR_ADDED
    second = combo.currentData()

    import_text(window, prompts, wait, tmp_path / "t.txt", TEXT)
    quote(window, wait, TEXT, 0, 3)
    combo.setCurrentIndex(combo.findData(creator))
    settle(window, wait)
    assert window.banner.text() == messages.AUTHOR_SELECTED and combo.currentText() == CREATOR
    quote(window, wait, TEXT, 4, 9)
    assert sorted((q.start, q.created_by) for q in window._quotations.values()) == [(0, second), (4, creator)]

    window.action_close.trigger()
    settle(window, wait)
    prompts.open = path
    window.action_open.trigger()
    settle(window, wait)
    assert combo.count() == 2 and combo.currentText() == CREATOR  # the creator again after reopening


# --- messages --------------------------------------------------------------------------------------------------------


def test_the_outcome_messages_are_distinct_and_content_free() -> None:
    texts = [
        messages.QUOTATION_SAVED,
        messages.CODE_APPLIED,
        messages.coding_failed_text(messages.refusal_text("PROJECT_BUSY", None, None)),
        messages.OPERATION_IN_PROGRESS,
        messages.backup_warning_text(BackupWarning("INSUFFICIENT_SPACE", "backup_space")),
        messages.refusal_text("LOCK_LOST", None, None),
        messages.internal_text("INTERNAL"),
        messages.DISPLAY_PROBLEM,
        messages.CLOSING,
    ]
    assert len(set(texts)) == len(texts)
    for text in texts:
        assert ":\\" not in text and "/" not in text and ".aspicio" not in text
