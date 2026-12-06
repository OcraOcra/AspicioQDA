"""Stage 5.7: from coded results to the source passage, the codes of each quotation, and removing one coding
(offscreen; real worker thread; synthetic projects and texts only).

Navigation uses stored ids and anchors only (document, revision, quotation, code-point range through the bridge's
``PositionMap``); nothing is searched by text or re-anchored. Removing a coding needs an explicit confirmation and a
verified backup of the state before the change; cancelling changes nothing.
"""

import sqlite3
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication, QListWidget

from aspicioqda.app import commands, queries
from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.domain.errors import ErrorCode, StorageError
from aspicioqda.domain.ids import DocumentId
from aspicioqda.interchange.coded_quotations import TEXT_EXPORT_FORMATS
from aspicioqda.storage.locking import acquire_project_lock
from aspicioqda.ui import messages
from aspicioqda.ui.main_window import HIGHLIGHT_SELECTED, ID_ROLE, MainWindow
from aspicioqda.ui.worker import LoadDocument, Reply

type Wait = Callable[[Callable[[], bool]], None]

TEXT_A = "Entrevista A \U0001f600 primera l\u00ednea\nsegunda caf\u00e9 y cafe\u0301\ntercera \U0001f6b2 fin\n"
TEXT_B = "Documento B: \U0001f469\u200d\U0001f4bb trabaja\ncon acentos cafe\u0301 aqu\u00ed\n"


# --- helpers ---------------------------------------------------------------------------------------------------------


def settle(window: MainWindow, wait: Wait) -> None:
    wait(lambda: window.idle)


def u16(text: str, cp: int) -> int:
    return len(text[:cp].encode("utf-16-le")) // 2


def select_text(window: MainWindow, text: str, start: int, end: int) -> None:
    cursor = window.text_view.textCursor()
    cursor.setPosition(u16(text, start))
    cursor.setPosition(u16(text, end), QTextCursor.MoveMode.KeepAnchor)
    window.text_view.setTextCursor(cursor)


def row_of(widget: QListWidget, identifier: str) -> int:
    for row in range(widget.count()):
        if widget.item(row).data(ID_ROLE) == identifier:
            return row
    raise AssertionError("row not found")


def labels(widget: QListWidget) -> list[str]:
    return [widget.item(row).text() for row in range(widget.count())]


def states(window: MainWindow, kind: str) -> list[list[str]]:
    by_id: dict[int, list[str]] = {}
    for request_id, name, state in window.request_log:
        if name == kind:
            by_id.setdefault(request_id, []).append(state)
    return [by_id[i] for i in sorted(by_id)]


def emphasized(window: MainWindow) -> list[tuple[int, int]]:
    return [
        (s.cursor.selectionStart(), s.cursor.selectionEnd())
        for s in window.text_view.extraSelections()
        if s.format.background().color() == HIGHLIGHT_SELECTED
    ]


def lock_is_free(path: Path) -> bool:
    with acquire_project_lock(path, retry_seconds=0):
        return True


def stored_codings(path: Path) -> list[tuple[Any, ...]]:
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        return list(conn.execute("SELECT * FROM coding ORDER BY id").fetchall())
    finally:
        conn.close()


class Project:
    """Drives the window through the user actions (scripted prompts) and remembers ids by name."""

    def __init__(self, window: MainWindow, prompts: Any, wait: Wait, folder: Path) -> None:
        self.window, self.prompts, self.wait, self.folder = window, prompts, wait, folder
        self.path = folder / "estudio.aspicio"
        self.documents: dict[str, str] = {}
        self.codes: dict[str, str] = {}

    def settle(self) -> None:
        settle(self.window, self.wait)

    def create(self) -> None:
        self.prompts.new = (self.path, "Proyecto sint\u00e9tico", "Autora sint\u00e9tica")
        self.window.action_new.trigger()
        self.settle()

    def import_text(self, name: str, text: str) -> None:
        source = self.folder / name
        source.write_bytes(text.encode())
        self.prompts.imports.append(source)
        self.window.action_import.trigger()
        self.settle()
        self.documents[name] = str(self.window.documents.currentItem().data(ID_ROLE))

    def code(self, name: str) -> None:
        self.prompts.code_names.append(name)
        self.window.action_new_code.trigger()
        self.settle()
        self.codes[name] = str(self.window.codes.current_code_id())

    def show(self, document: str) -> None:
        self.window.documents.setCurrentRow(row_of(self.window.documents, self.documents[document]))
        self.settle()

    def select_code(self, name: str) -> None:
        assert self.window.codes.select_code(self.codes[name])
        self.settle()

    def quote(self, text: str, start: int, end: int, *codes: str) -> str:
        """Create a quotation from the selection; apply ``codes`` to it, one by one. Returns its id."""
        select_text(self.window, text, start, end)
        self.window.action_quote.trigger()
        self.settle()
        quotation = str(self.window.document_quotations.currentItem().data(ID_ROLE))
        for name in codes:
            self.apply(quotation, name)
        return quotation

    def apply(self, quotation: str, code: str) -> None:
        self.window.document_quotations.setCurrentRow(row_of(self.window.document_quotations, quotation))
        self.select_code(code)
        self.window.action_apply.trigger()
        self.settle()

    def label(self, quotation: str) -> str:
        widget = self.window.document_quotations
        return widget.item(row_of(widget, quotation)).text()

    def navigate(self, quotation: str) -> None:
        widget = self.window.coded_quotations
        widget.itemActivated.emit(widget.item(row_of(widget, quotation)))  # double-click or Enter

    def remove(self, quotation: str, *, choice: int | None = None, confirm: bool = True) -> None:
        self.window.document_quotations.setCurrentRow(row_of(self.window.document_quotations, quotation))
        if choice is not None:
            self.prompts.coding_choices.append(choice)
        self.prompts.confirmations.append(confirm)
        self.window.action_remove_coding.trigger()
        self.settle()


def build(window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path) -> tuple[Project, dict[str, str]]:
    """Two documents; in A an emoji quotation (Tema, Error) and an overlapping multi-line one (Tema); in B a ZWJ
    quotation (Tema) and an uncoded one."""
    p = Project(window, prompts, wait, tmp_path)
    p.create()
    p.import_text("a.txt", TEXT_A)
    p.import_text("b.txt", TEXT_B)
    for name in ("Tema", "Error"):
        p.code(name)
    p.show("a.txt")
    q = {
        "a1": p.quote(TEXT_A, TEXT_A.index("\U0001f600"), TEXT_A.index("segunda") + 7, "Tema", "Error"),
        "a2": p.quote(TEXT_A, TEXT_A.index("primera"), TEXT_A.index("tercera"), "Tema"),  # overlaps a1, 2 lines
    }
    p.show("b.txt")
    q["b1"] = p.quote(TEXT_B, TEXT_B.index("\U0001f469"), TEXT_B.index("trabaja") + 7, "Tema")
    q["b2"] = p.quote(TEXT_B, TEXT_B.index("con"), TEXT_B.index("con") + 3)
    return p, q


# --- navigation ------------------------------------------------------------------------------------------------------


def test_navigating_from_coded_results_opens_the_other_document_at_the_exact_range(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path
) -> None:
    window.resize(800, 300)
    window.show()
    p, q = build(window, prompts, wait, tmp_path)
    p.select_code("Tema")
    assert [window.coded_quotations.item(r).data(ID_ROLE) for r in range(3)] == [q["a1"], q["a2"], q["b1"]]
    assert labels(window.coded_quotations)[0].startswith("a \u00b7 [")  # its document is named
    assert window.text_view.toPlainText() == TEXT_B  # B is on screen

    window.coded_quotations.setCurrentRow(row_of(window.coded_quotations, q["a2"]))
    assert window.action_go_to.isEnabled()
    window.action_go_to.trigger()  # the toolbar action, then the list's activation (double-click / Enter)
    p.settle()
    start, end = TEXT_A.index("primera"), TEXT_A.index("tercera")
    assert window.documents.currentItem().data(ID_ROLE) == p.documents["a.txt"]
    assert window.text_view.toPlainText() == TEXT_A
    assert window.document_quotations.currentItem().data(ID_ROLE) == q["a2"]
    assert emphasized(window) == [(u16(TEXT_A, start), u16(TEXT_A, end))]  # after an astral emoji: UTF-16 shifted
    assert window.text_view.textCursor().position() == u16(TEXT_A, start)
    assert window._quotations[q["a2"]].text_snapshot == TEXT_A[start:end]  # stored, never searched for

    p.navigate(q["b1"])
    p.settle()
    start, end = TEXT_B.index("\U0001f469"), TEXT_B.index("trabaja") + 7  # a ZWJ sequence
    assert window.text_view.toPlainText() == TEXT_B
    assert window.document_quotations.currentItem().data(ID_ROLE) == q["b1"]
    assert emphasized(window) == [(u16(TEXT_B, start), u16(TEXT_B, end))]

    p.navigate(q["a1"])  # a second quotation in the same document as a2, overlapping it
    p.settle()
    p.navigate(q["a1"])  # again, already shown and selected: it is brought into view again
    p.settle()
    assert window.document_quotations.currentItem().data(ID_ROLE) == q["a1"]
    a1 = (u16(TEXT_A, TEXT_A.index("\U0001f600")), u16(TEXT_A, TEXT_A.index("segunda") + 7))
    assert emphasized(window) == [a1] and len(window.text_view.extraSelections()) == 2  # overlap stays visible
    assert window.text_view.toPlainText() == TEXT_A and not window.text_view.document().isModified()


def test_rapid_navigation_shows_only_the_latest_request(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    p, q = build(window, prompts, wait, tmp_path)
    p.select_code("Tema")
    p.show("a.txt")
    entered, release = threading.Event(), threading.Event()
    real = queries.current_revision_text

    def held(*args: Any) -> Any:
        if not release.is_set():
            entered.set()
            assert release.wait(30)
        return real(*args)

    monkeypatch.setattr("aspicioqda.ui.worker.current_revision_text", held)
    p.navigate(q["b1"])  # loads B: held on the worker
    wait(entered.is_set)
    p.navigate(q["a1"])  # then A ...
    p.navigate(q["a2"])  # ... and, at once, another quotation of A: only this one counts
    release.set()
    p.settle()
    assert window.text_view.toPlainText() == TEXT_A
    assert window.document_quotations.currentItem().data(ID_ROLE) == q["a2"]
    assert emphasized(window) == [(u16(TEXT_A, TEXT_A.index("primera")), u16(TEXT_A, TEXT_A.index("tercera")))]
    loads = states(window, "LoadDocument")
    assert loads[-2:] == [["queued", "running", "completed", "discarded"], ["queued", "running", "completed"]]

    # A late reply for an earlier load (already settled) is ignored: nothing on screen changes.
    old_id = next(i for i, name, _ in window.request_log if name == "LoadDocument")
    window._on_reply(Reply(old_id, LoadDocument(DocumentId(p.documents["b.txt"])), None, None))
    assert window.text_view.toPlainText() == TEXT_A
    assert window.document_quotations.currentItem().data(ID_ROLE) == q["a2"]


def test_a_quotation_that_splits_a_grapheme_is_shown_exactly_as_stored(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path
) -> None:
    p = Project(window, prompts, wait, tmp_path)
    p.create()
    p.import_text("a.txt", TEXT_A)
    p.import_text("b.txt", TEXT_B)
    p.code("Tema")
    p.show("a.txt")
    split_end = TEXT_A.index("cafe\u0301") + 4  # ends between "e" and its combining accent
    quotation = p.quote(TEXT_A, TEXT_A.index("segunda"), split_end)
    assert window.banner_kind == "warning"  # stored exactly, reported as splitting a grapheme
    p.apply(quotation, "Tema")
    p.show("b.txt")
    p.select_code("Tema")
    p.navigate(quotation)
    p.settle()
    assert emphasized(window) == [(u16(TEXT_A, TEXT_A.index("segunda")), u16(TEXT_A, split_end))]
    assert window._quotations[quotation].text_snapshot == TEXT_A[TEXT_A.index("segunda") : split_end]


def test_navigation_is_refused_when_the_document_cannot_be_shown_faithfully(
    qapp: QApplication, prompts: Any, wait: Wait, tmp_path: Path
) -> None:
    path, source = tmp_path / "estudio.aspicio", tmp_path / "feff.txt"
    source.write_bytes("\ufeff\ufeffempieza con U+FEFF interior".encode())  # one U+FEFF stays in the text
    result = ProjectSession.create(path, project_name="P", author_name="A")
    assert isinstance(result, SessionOpened)
    with result.session as session:
        doc = commands.import_text_document(session, source).document_id
        quotation = commands.create_quotation(session, doc, 1, 8).quotation_id
        commands.apply_code(session, quotation, commands.create_code(session, "Tema"))
    window = MainWindow(prompts=prompts)
    try:
        prompts.open = path
        window.action_open.trigger()
        settle(window, wait)
        window.codes.select_code(window.codes.code_ids()[0])
        settle(window, wait)
        window.coded_quotations.setCurrentRow(0)
        window.action_go_to.trigger()
        settle(window, wait)
        assert window.documents.currentItem().data(ID_ROLE) == doc  # the right document was opened ...
        assert window.banner_kind == "warning" and window.banner.text() == messages.QUOTATION_NOT_SHOWN  # ... refused
        assert window.text_view.extraSelections() == []  # never highlighted somewhere approximate
        assert not window.text_view.textCursor().hasSelection()
    finally:
        window.close()
    assert window.worker.isFinished() and lock_is_free(path)


# --- associated codes ------------------------------------------------------------------------------------------------


def test_each_quotation_shows_its_codes_in_export_order_or_sin_codigo(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path
) -> None:
    p, q = build(window, prompts, wait, tmp_path)
    assert p.label(q["b1"]).endswith(" \u2014 C\u00f3digos: Tema") and p.label(q["b2"]).endswith(
        " \u2014 Sin c\u00f3digo"
    )
    p.show("a.txt")
    assert p.label(q["a1"]).endswith(" \u2014 C\u00f3digos: Error; Tema")  # by name, not in the order applied
    p.code("Ajuste")
    p.apply(q["a1"], "Ajuste")  # the list refreshes after applying a code
    assert p.label(q["a1"]).endswith(" \u2014 C\u00f3digos: Ajuste; Error; Tema")
    assert window.document_quotations.currentItem().data(ID_ROLE) == q["a1"]  # the selection is kept
    p.show("b.txt")
    p.show("a.txt")  # still right after switching documents
    assert p.label(q["a1"]).endswith(" \u2014 C\u00f3digos: Ajuste; Error; Tema")


# --- removing one coding ---------------------------------------------------------------------------------------------


def test_removing_one_of_several_codes_after_confirmation(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path
) -> None:
    p, q = build(window, prompts, wait, tmp_path)
    p.show("a.txt")
    p.select_code("Tema")
    before = stored_codings(p.path)
    window.document_quotations.setCurrentRow(row_of(window.document_quotations, q["a1"]))
    assert window.action_remove_coding.isEnabled()

    p.remove(q["a1"], choice=0)  # "Error", offered first (by name); "Tema" was preselected
    assert prompts.offered[-1] == (("1. Error", "2. Tema"), 1)
    assert "\u00abError\u00bb" in prompts.confirmation_texts[-1]
    assert "la cita (con su texto y posici\u00f3n) y el c\u00f3digo se conservan" in prompts.confirmation_texts[-1]
    assert window.banner.text() == messages.CODING_REMOVED and len(states(window, "RemoveCoding")) == 1
    assert p.label(q["a1"]).endswith(" \u2014 C\u00f3digos: Tema")
    after = stored_codings(p.path)
    assert len(after) == len(before) - 1 and set(after) < set(before)  # the others exactly as they were
    assert window.document_quotations.count() == 2  # the quotation stays
    assert [window.coded_quotations.item(r).data(ID_ROLE) for r in range(3)] == [q["a1"], q["a2"], q["b1"]]


def test_removing_the_last_code_leaves_the_quotation_sin_codigo(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path
) -> None:
    p, q = build(window, prompts, wait, tmp_path)
    p.select_code("Tema")
    p.show("b.txt")
    p.remove(q["b1"])  # one code: no choice is asked, only the confirmation
    assert prompts.offered == [] and window.banner.text() == messages.CODING_REMOVED_LAST
    assert p.label(q["b1"]).endswith(" \u2014 Sin c\u00f3digo") and window.document_quotations.count() == 2
    assert q["b1"] not in [window.coded_quotations.item(r).data(ID_ROLE) for r in range(2)]
    assert window.coded_quotations.count() == 2
    assert not window.action_remove_coding.isEnabled()  # nothing left to remove from this quotation
    window.remove_coding()
    assert window.banner.text() == messages.QUOTATION_HAS_NO_CODES


@pytest.mark.parametrize("where", ["choice", "confirmation"])
def test_cancelling_changes_nothing(window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path, where: str) -> None:
    p, q = build(window, prompts, wait, tmp_path)
    p.show("a.txt")
    before = stored_codings(p.path)
    if where == "choice":
        p.remove(q["a1"], choice=None)  # the selection dialog was cancelled
        assert prompts.confirmation_texts == []
    else:
        p.remove(q["a1"], choice=1, confirm=False)
    assert window.banner.text() == messages.REMOVAL_CANCELLED and states(window, "RemoveCoding") == []
    assert stored_codings(p.path) == before and p.label(q["a1"]).endswith(" \u2014 C\u00f3digos: Error; Tema")


def test_a_failed_backup_refuses_the_removal_without_any_change(
    window: MainWindow, prompts: Any, wait: Wait, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    p, q = build(window, prompts, wait, tmp_path)
    p.show("b.txt")

    def no_space(*args: object, **kwargs: object) -> None:
        raise StorageError(ErrorCode.INSUFFICIENT_SPACE, detail={"reason": "backup_space"})

    monkeypatch.setattr("aspicioqda.app.session.create_verified_backup", no_space)
    before = stored_codings(p.path)
    p.remove(q["b1"])
    assert window.banner_kind == "refusal"
    assert window.banner.text().startswith("No se pudo crear ni reutilizar una copia de seguridad verificada")
    assert window.banner.text().endswith("(INSUFFICIENT_SPACE)") and str(tmp_path) not in window.banner.text()
    assert states(window, "RemoveCoding") == [["queued", "running", "failed"]]  # once: never retried
    assert stored_codings(p.path) == before and p.label(q["b1"]).endswith(" \u2014 C\u00f3digos: Tema")


def test_the_removal_runs_on_the_worker_exclusively_and_survives_closing(
    qapp: QApplication, prompts: Any, wait: Wait, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = MainWindow(prompts=prompts)
    p, q = build(window, prompts, wait, tmp_path)
    p.show("b.txt")
    entered, release = threading.Event(), threading.Event()
    threads: list[int] = []
    real = commands.remove_coding

    def held(*args: Any, **kwargs: Any) -> Any:
        threads.append(threading.get_ident())
        entered.set()
        assert release.wait(30)
        return real(*args, **kwargs)

    monkeypatch.setattr("aspicioqda.ui.worker.remove_coding", held)
    window.document_quotations.setCurrentRow(row_of(window.document_quotations, q["b1"]))
    prompts.confirmations.append(True)
    window.action_remove_coding.trigger()
    wait(lambda: entered.is_set() and window.busy_indicator.text() == messages.BUSY["RemoveCoding"])
    assert not window.action_remove_coding.isEnabled() and not window.action_apply.isEnabled()
    window.remove_coding()  # refused while the change is pending
    assert window.banner.text() == messages.OPERATION_IN_PROGRESS and len(states(window, "RemoveCoding")) == 1
    QTimer.singleShot(100, release.set)
    window.close()  # the running removal completes; then the session closes on its own thread
    assert threads and threads[0] != threading.get_ident()
    assert window.worker.isFinished() and lock_is_free(p.path)
    assert states(window, "RemoveCoding") == [["queued", "running", "completed", "discarded"]]
    assert len(stored_codings(p.path)) == 3  # it was committed before the session closed


# --- the whole researcher journey ------------------------------------------------------------------------------------


def test_end_to_end_researcher_journey(qapp: QApplication, prompts: Any, wait: Wait, tmp_path: Path) -> None:
    """Create, import two documents, quote, code, navigate from coded results, inspect, remove a wrong coding,
    export, close, reopen and verify."""
    window = MainWindow(prompts=prompts)
    out = tmp_path / "salida"
    out.mkdir()
    try:
        p, q = build(window, prompts, wait, tmp_path)
        p.select_code("Error")
        assert [window.coded_quotations.item(r).data(ID_ROLE) for r in range(window.coded_quotations.count())] == [
            q["a1"]
        ]
        p.navigate(q["a1"])  # from the coded results to the passage in document A (B was on screen)
        p.settle()
        assert window.text_view.toPlainText() == TEXT_A
        assert window.document_quotations.currentItem().data(ID_ROLE) == q["a1"]
        assert p.label(q["a1"]).endswith("C\u00f3digos: Error; Tema")  # inspect: "Error" was applied by mistake
        p.remove(q["a1"], choice=0)
        assert window.banner.text() == messages.CODING_REMOVED and window.coded_quotations.count() == 0
        for fmt in TEXT_EXPORT_FORMATS:
            prompts.exports.append((out / f"antes.{fmt.value}", fmt))
            window.action_export.trigger()
            p.settle()
            assert window.banner.text().startswith("Exportaci\u00f3n completada")
            assert "3 codificaciones de 3 citas en 2 documentos" in window.banner.text()
        window.action_close.trigger()
        p.settle()
        prompts.open = p.path
        window.action_open.trigger()
        p.settle()
        p.show("a.txt")
        assert p.label(q["a1"]).endswith("C\u00f3digos: Tema") and p.label(q["a2"]).endswith("C\u00f3digos: Tema")
        p.show("b.txt")
        assert p.label(q["b2"]).endswith("Sin c\u00f3digo")
        for fmt in TEXT_EXPORT_FORMATS:
            prompts.exports.append((out / f"despues.{fmt.value}", fmt))
            window.action_export.trigger()
            p.settle()
            assert (out / f"antes.{fmt.value}").read_bytes() == (out / f"despues.{fmt.value}").read_bytes()
        csv_text = (out / "antes.csv").read_text(encoding="utf-8")
        assert '"Error"' not in csv_text and csv_text.count('"Tema"') == 3
    finally:
        window.close()
    assert window.worker.isFinished() and lock_is_free(p.path)
