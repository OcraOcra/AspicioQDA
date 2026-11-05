"""The main window with its real session worker thread (offscreen; synthetic projects and texts only)."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QListWidget

from aspicioqda.app import session as session_module
from aspicioqda.app.queries import code_hierarchy, coded_quotations, list_documents, quotations_by_document
from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.domain.errors import ErrorCode, StorageError
from aspicioqda.storage.locking import acquire_project_lock
from aspicioqda.ui.main_window import ID_ROLE, MainWindow
from aspicioqda.ui.worker import LoadDocuments

type Wait = Callable[[Callable[[], bool]], None]
SECRET_PROJECT = "Entrevistas confidenciales Participante 7"


def settle(window: MainWindow, wait: Wait) -> None:
    wait(lambda: window.idle)


def select_row(widget: QListWidget, identifier: str) -> None:
    for row in range(widget.count()):
        if widget.item(row).data(ID_ROLE) == identifier:
            widget.setCurrentRow(row)
            return
    raise AssertionError("row not found")


def select_text(window: MainWindow, anchor: int, position: int) -> None:
    cursor = window.text_view.textCursor()
    cursor.setPosition(anchor)
    cursor.setPosition(position, QTextCursor.MoveMode.KeepAnchor)
    window.text_view.setTextCursor(cursor)


def create(window: MainWindow, prompts: Any, wait: Wait, path: Path) -> None:
    prompts.new = (path, SECRET_PROJECT, "Autora sint\u00e9tica")
    window.action_new.trigger()
    settle(window, wait)
    assert window.status_label.text().startswith("Proyecto abierto")


def lock_is_free(path: Path) -> bool:
    with acquire_project_lock(path, retry_seconds=0):
        return True


def test_the_window_starts_without_a_project(window: MainWindow) -> None:
    assert window.windowTitle() == "AspicioQDA" and window.status_label.text() == "Sin proyecto abierto"
    assert window.action_new.isEnabled() and window.action_open.isEnabled()
    for action in (window.action_close, window.action_import, window.action_quote, window.action_apply):
        assert not action.isEnabled()
    assert window.worker.isRunning() and window.text_view.isReadOnly()


def test_create_close_and_reopen_a_project(window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path) -> None:
    path = tmp_path / "estudio.aspicio"
    create(window, prompts, wait, path)
    assert window.banner_kind == "none" and not window.action_new.isEnabled()
    window.action_close.trigger()
    settle(window, wait)
    assert window.status_label.text() == "Sin proyecto abierto" and lock_is_free(path)
    prompts.open = path
    window.action_open.trigger()
    settle(window, wait)
    assert window.status_label.text().startswith("Proyecto abierto") and window.banner_kind == "none"


def test_a_failed_backup_on_opening_is_shown_as_a_warning(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "estudio.aspicio"
    create(window, prompts, wait, path)
    window.action_close.trigger()
    settle(window, wait)

    def no_space(*args: object, **kwargs: object) -> None:
        raise StorageError(ErrorCode.INSUFFICIENT_SPACE, detail={"reason": "backup_space"})

    monkeypatch.setattr(session_module, "create_verified_backup", no_space)
    prompts.open = path
    window.action_open.trigger()
    settle(window, wait)
    assert window.status_label.text().startswith("Proyecto abierto")  # it still opens
    assert window.banner_kind == "warning" and "copia de seguridad" in window.banner.text()
    assert "(INSUFFICIENT_SPACE)" in window.banner.text()


def test_refusals_and_internal_errors_are_shown_apart_without_paths(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path
) -> None:
    prompts.open = tmp_path / f"{SECRET_PROJECT}.aspicio"
    window.action_open.trigger()
    settle(window, wait)
    assert window.banner_kind == "refusal" and "(NOT_FOUND)" in window.banner.text()
    assert SECRET_PROJECT not in window.banner.text() and str(tmp_path) not in window.banner.text()
    window._submit(LoadDocuments(), lambda value: None)  # no project open: a programming error, not a refusal
    settle(window, wait)
    assert window.banner_kind == "error" and "Error interno" in window.banner.text()


def test_import_txt_and_md_and_navigate(window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path) -> None:
    create(window, prompts, wait, tmp_path / "estudio.aspicio")
    txt = tmp_path / "entrevista.txt"
    txt.write_bytes("\ufeffPrimera l\u00ednea\r\nSegunda l\u00ednea\r\n".encode())
    md = tmp_path / "notas.md"
    md.write_bytes("# T\u00edtulo\n\nTexto con \U0001f6b2 y e\u0301.\n".encode())
    prompts.imports = [txt, md]
    window.action_import.trigger()
    settle(window, wait)
    assert "BOM" in window.banner.text() and "LF" in window.banner.text()
    window.action_import.trigger()
    settle(window, wait)
    assert window.documents.count() == 2
    names = [window.documents.item(row).text() for row in range(2)]
    assert names == ["entrevista", "notas"]
    window.documents.setCurrentRow(0)
    settle(window, wait)
    assert window.text_view.toPlainText() == "Primera l\u00ednea\nSegunda l\u00ednea\n"
    window.documents.setCurrentRow(1)
    settle(window, wait)
    assert window.text_view.toPlainText().startswith("# T\u00edtulo") and window.action_quote.isEnabled()


def test_a_selection_is_stale_after_switching_documents(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path
) -> None:
    create(window, prompts, wait, tmp_path / "estudio.aspicio")
    for name in ("a.txt", "b.txt"):
        (tmp_path / name).write_bytes(b"texto de prueba " + name.encode())
        prompts.imports.append(tmp_path / name)
        window.action_import.trigger()
        settle(window, wait)
    window.documents.setCurrentRow(0)
    settle(window, wait)
    select_text(window, 0, 5)
    window.documents.setCurrentRow(1)  # the earlier selection belongs to the other document
    settle(window, wait)
    window.action_quote.trigger()
    settle(window, wait)
    assert window.banner_kind == "refusal" and window.document_quotations.count() == 0


def test_the_whole_vertical_slice_and_reopening(qapp: Any, prompts: Any, wait: Wait, tmp_path: Path) -> None:
    """End to end: create, import, read, quote (astral, combining, multi-paragraph), code, apply, retrieve, close,
    reopen in a new window, and compare everything stored with the application queries."""
    path = tmp_path / "estudio.aspicio"
    text = "Uno \U0001f6b2 dos.\nCaf\u00e9 y cafe\u0301.\nTres l\u00edneas."
    source = tmp_path / "entrevista.txt"
    source.write_bytes(text.encode())
    window = MainWindow(prompts=prompts)
    try:
        create(window, prompts, wait, path)
        prompts.imports = [source]
        window.action_import.trigger()
        settle(window, wait)
        assert window.documents.currentRow() == 0 and window.text_view.toPlainText() == text
        # UTF-16: "Uno " 0-3, bike 4-5, " dos." 6-10, LF 11, "Caf\u00e9 y cafe" 12-22, U+0301 23 ...
        select_text(window, 4, 11)  # bike + " dos."
        window.action_quote.trigger()
        settle(window, wait)
        assert window.banner.text() == "Cita creada."
        select_text(window, 6, 23)  # " dos.\nCaf\u00e9 y cafe": crosses a paragraph, ends before U+0301
        window.action_quote.trigger()
        settle(window, wait)
        assert window.banner_kind == "warning" and "grafema" in window.banner.text()
        assert window.document_quotations.count() == 2
        prompts.code_names = ["Tema"]
        window.action_new_code.trigger()
        settle(window, wait)
        assert window.codes.code_count() == 1 and window.codes.current_code_id() == window.codes.code_ids()[0]
        window.document_quotations.setCurrentRow(0)
        window.action_apply.trigger()
        settle(window, wait)
        assert window.banner.text() == "C\u00f3digo aplicado." and window.coded_quotations.count() == 1
        window.action_close.trigger()
        settle(window, wait)
        assert lock_is_free(path)
    finally:
        window.close()
    assert window.worker.isFinished()

    again = MainWindow(prompts=prompts)
    try:
        prompts.open = path
        again.action_open.trigger()
        settle(again, wait)
        again.documents.setCurrentRow(0)
        settle(again, wait)
        assert again.text_view.toPlainText() == text and again.document_quotations.count() == 2
        again.codes.select_code(again.codes.code_ids()[0])
        settle(again, wait)
        assert again.coded_quotations.count() == 1
    finally:
        again.close()
    assert again.worker.isFinished() and lock_is_free(path)

    opened = ProjectSession.open(path)  # what is stored, read through the application layer
    assert isinstance(opened, SessionOpened)
    session = opened.session
    try:
        [document] = list_documents(session)
        stored = [(q.start, q.end, q.text_snapshot) for q in quotations_by_document(session, document.document_id)]
        assert stored == [(4, 10, "\U0001f6b2 dos."), (5, 22, " dos.\nCaf\u00e9 y cafe")]
        [code] = code_hierarchy(session)
        assert [(q.start, q.end) for q in coded_quotations(session, code.code_id)] == [(4, 10)]
    finally:
        session.close()


def test_closing_the_window_closes_the_session_and_ends_the_worker(
    qapp: Any, prompts: Any, wait: Wait, tmp_path: Path
) -> None:
    path = tmp_path / "estudio.aspicio"
    window = MainWindow(prompts=prompts)
    create(window, prompts, wait, path)
    window.close()  # with the project still open
    assert window.worker.isFinished() and lock_is_free(path)
