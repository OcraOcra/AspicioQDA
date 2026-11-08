"""Stage 6b.1: the code tree refuses a damaged hierarchy, and the retrieval list is never replaced by an obsolete reply.

Offscreen Qt, real worker thread, synthetic projects only.

Part 1: a missing parent or a cycle gives no partial tree. The tree and everything derived from it are cleared, an
accurate Spanish message is shown, nothing in the project is repaired or written, and closing stays safe.

Part 2: the freshness of the coded-quotation list. The worker runs requests strictly in submission order and the replies
reach the window in that order. Every change of the selected code or of the toggle, and every change that can alter
the results (a coding, a code move), submits a *new* retrieval after it. A reply is applied only if the code and the
toggle it was requested for are still the current ones. So the last reply to arrive is always the one for the newest
request, and the newest request always has the current key: an obsolete reply may be applied for a moment when its key
happens to equal the current one, but it is always replaced by the newest reply. The tests below construct exactly those
sequences (a reply already computed and waiting in the window's event queue while newer requests are submitted) and
check what is on screen at every application of a reply and at the end.
"""

import hashlib
import sqlite3
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtWidgets import QApplication, QListWidget

from aspicioqda.app import retrieval as retrieval_module
from aspicioqda.app.commands import apply_code, create_code, create_quotation, import_text_document
from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.domain.ids import CodeId, DocumentId, QuotationId
from aspicioqda.storage.locking import acquire_project_lock
from aspicioqda.ui import messages
from aspicioqda.ui.main_window import ID_ROLE, MainWindow
from aspicioqda.ui.worker import ApplyCode, MoveCode

type Wait = Callable[[Callable[[], bool]], None]

TEXT_ONE = "alfa beta gamma delta epsilon zeta eta theta"
TEXT_TWO = "uno dos tres cuatro cinco"
UPDATE = "UPDATE code SET parent_id = ? WHERE id = ?"


@dataclass
class Info:
    path: Path
    codes: dict[str, CodeId]
    q: dict[str, QuotationId]
    doc_one: DocumentId
    doc_two: DocumentId


def build(folder: Path) -> Info:
    """Raiz > (Hijo A > Nieto, Hijo B); Categoria (not codable) > Nieta; six coded quotations and one uncoded."""
    path = folder / "estudio.aspicio"
    created = ProjectSession.create(path, project_name="Proyecto", author_name="Autora")
    assert isinstance(created, SessionOpened)
    session = created.session
    try:
        (folder / "uno.txt").write_text(TEXT_ONE, encoding="utf-8", newline="")
        (folder / "dos.txt").write_text(TEXT_TWO, encoding="utf-8", newline="")
        doc_one = import_text_document(session, folder / "uno.txt", name="Uno").document_id
        doc_two = import_text_document(session, folder / "dos.txt", name="Dos").document_id
        c: dict[str, CodeId] = {}
        c["Raiz"] = create_code(session, "Raiz")
        c["A"] = create_code(session, "Hijo A", parent_id=c["Raiz"])
        c["N"] = create_code(session, "Nieto", parent_id=c["A"])
        c["B"] = create_code(session, "Hijo B", parent_id=c["Raiz"])
        c["K"] = create_code(session, "Categoria", is_codable=False)
        c["KN"] = create_code(session, "Nieta", parent_id=c["K"])
        spans = {
            "a": (doc_one, 0, 4),
            "b": (doc_one, 5, 9),
            "c": (doc_one, 10, 15),
            "d": (doc_one, 16, 21),
            "e": (doc_one, 22, 29),
            "g": (doc_one, 30, 34),  # never coded until a test codes it
            "f": (doc_two, 0, 3),
        }
        q = {name: create_quotation(session, d, s, e).quotation_id for name, (d, s, e) in spans.items()}
        for name, code in (("a", "Raiz"), ("b", "A"), ("c", "N"), ("d", "B"), ("e", "KN"), ("f", "B")):
            apply_code(session, q[name], c[code])
        return Info(path, c, q, doc_one, doc_two)
    finally:
        session.close()


@pytest.fixture
def info(tmp_path: Path) -> Info:
    return build(tmp_path)


def open_info(window: MainWindow, prompts: Any, wait: Wait, info: Info) -> None:
    prompts.open = info.path
    window.action_open.trigger()
    wait(lambda: window.idle and window.documents.count() == 2)


def ids(widget: QListWidget) -> set[str]:
    return {str(widget.item(r).data(ID_ROLE)) for r in range(widget.count())}


def damage(path: Path, statements: list[tuple[str, tuple[Any, ...]]]) -> None:
    raw = sqlite3.connect(path, isolation_level=None)
    try:
        raw.execute("PRAGMA foreign_keys = OFF")
        for sql, parameters in statements:
            raw.execute(sql, parameters)
    finally:
        raw.close()


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def states(window: MainWindow, kind: str) -> list[list[str]]:
    by_id: dict[int, list[str]] = {}
    for request_id, name, state in window.request_log:
        if name == kind:
            by_id.setdefault(request_id, []).append(state)
    return [by_id[i] for i in sorted(by_id)]


def tree(window: MainWindow) -> list[tuple[str, int]]:
    nodes = [window.codes.node(code_id) for code_id in window.codes.code_ids()]
    return [(n.name, n.depth) for n in nodes if n is not None]


EXPECTED_TREE = [("Categoria", 0), ("Nieta", 1), ("Raiz", 0), ("Hijo A", 1), ("Nieto", 2), ("Hijo B", 1)]
DAMAGED_TEXT = f"{messages.CODE_TREE_HIERARCHY_DAMAGED} (INVALID_STORED_RECORD)"


# --- part 1: the code tree ------------------------------------------------------------------------------------------


def test_a_valid_tree_renders_as_before(window: MainWindow, prompts: Any, wait: Wait, info: Info) -> None:
    open_info(window, prompts, wait, info)
    assert tree(window) == EXPECTED_TREE
    assert window.codes.topLevelItemCount() == 2 and window.codes.code_count() == 6


def test_a_damaged_hierarchy_clears_the_tree_and_what_depends_on_it(
    window: MainWindow, prompts: Any, wait: Wait, info: Info
) -> None:
    open_info(window, prompts, wait, info)
    assert window.codes.select_code(info.codes["Raiz"])
    wait(lambda: window.idle)
    window.include_subcodes.setChecked(True)
    wait(lambda: window.idle)
    assert window.coded_quotations.count() == 5  # Raiz with subcodes
    damage(info.path, [(UPDATE, (info.codes["N"], info.codes["A"]))])  # Hijo A and Nieto: a cycle
    before = digest(info.path)
    window._reload_codes()
    wait(lambda: window.idle)
    assert window.codes.code_count() == 0 and window.codes.topLevelItemCount() == 0  # no partial tree
    assert window.codes.current_code_id() is None
    assert window.coded_quotations.count() == 0 and window.coded_counts.text() == ""  # nothing stale beside it
    assert not window.include_subcodes.isEnabled()  # actions that need a selected code are off:
    assert not any(a.isEnabled() for a in (window.action_edit_code, window.action_move_code, window.action_new_subcode))
    assert window.banner_kind == "refusal" and window.banner.text() == DAMAGED_TEXT
    assert digest(info.path) == before  # nothing was repaired or written
    assert window.documents.count() == 2 and window.idle  # the rest of the project is still there


def test_the_tree_comes_back_complete_when_the_file_is_fixed_outside(
    window: MainWindow, prompts: Any, wait: Wait, info: Info
) -> None:
    open_info(window, prompts, wait, info)
    damage(info.path, [(UPDATE, (info.codes["N"], info.codes["A"]))])
    window._reload_codes()
    wait(lambda: window.idle)
    assert window.codes.code_count() == 0
    damage(info.path, [(UPDATE, (info.codes["Raiz"], info.codes["A"]))])  # the original parent again
    window._reload_codes()
    wait(lambda: window.idle)
    assert tree(window) == EXPECTED_TREE  # identical to the first rendering


def test_a_missing_parent_found_while_the_project_is_open_clears_the_tree(
    window: MainWindow, prompts: Any, wait: Wait, info: Info
) -> None:
    open_info(window, prompts, wait, info)
    damage(info.path, [(UPDATE, ("00000000-0000-4000-8000-000000000000", info.codes["B"]))])
    window._reload_codes()
    wait(lambda: window.idle)
    assert window.codes.code_count() == 0 and window.banner.text() == DAMAGED_TEXT


def test_a_project_opened_with_a_cycle_shows_no_tree_and_closes_safely(
    qapp: QApplication, prompts: Any, wait: Wait, info: Info
) -> None:
    damage(info.path, [(UPDATE, (info.codes["N"], info.codes["A"]))])  # a cycle: the open-time check does not look
    win = MainWindow(prompts=prompts)
    try:
        open_info(win, prompts, wait, info)
        assert win.status_label.text().startswith("Proyecto abierto")
        assert win.codes.code_count() == 0 and win.banner.text() == DAMAGED_TEXT
        assert win.documents.count() == 2  # documents are unaffected
        win.action_close.trigger()
        wait(lambda: win.idle and not win._project_open)
        assert win.codes.code_count() == 0
    finally:
        win.close()
    assert win.worker.isFinished()
    with acquire_project_lock(info.path, retry_seconds=0):
        pass


def test_closing_the_window_while_the_tree_is_loading_applies_nothing(
    qapp: QApplication, prompts: Any, wait: Wait, info: Info, monkeypatch: pytest.MonkeyPatch
) -> None:
    from aspicioqda.app import queries

    win = MainWindow(prompts=prompts)
    release, entered = threading.Event(), threading.Event()
    real = queries.code_hierarchy

    def held(session: Any) -> Any:
        entered.set()
        assert release.wait(60)
        return real(session)

    try:
        monkeypatch.setattr("aspicioqda.ui.worker.code_hierarchy", held)
        prompts.open = info.path
        win.action_open.trigger()
        wait(entered.is_set)  # the tree load is held on the worker
        from PySide6.QtCore import QTimer

        QTimer.singleShot(100, release.set)  # released from inside closeEvent
        win.close()
    finally:
        release.set()
    assert win.worker.isFinished() and win.codes.code_count() == 0
    with acquire_project_lock(info.path, retry_seconds=0):
        pass


# --- part 2: the freshness of the retrieval list --------------------------------------------------------------------


class Computed:
    """Wraps the worker's retrieval. The first call computes at once (its reply reflects the data of that moment) and
    sets ``computed``; with ``hold`` it first waits until ``release`` is set."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, *, hold: bool = False) -> None:
        self.computed, self.entered, self.release = threading.Event(), threading.Event(), threading.Event()
        self.calls: list[tuple[str, bool]] = []
        real = retrieval_module.retrieve_by_code

        def wrapper(session: Any, code_id: Any, include: bool) -> Any:
            self.calls.append((code_id, include))
            first = len(self.calls) == 1
            if first and hold:
                self.entered.set()
                assert self.release.wait(60)
            result = real(session, code_id, include)
            if first:
                self.computed.set()
            return result

        monkeypatch.setattr("aspicioqda.ui.worker.retrieve_by_code", wrapper)


def record_applications(window: MainWindow) -> list[tuple[bool, frozenset[str]]]:
    """What the list shows each time a retrieval reply is applied (not when it is discarded)."""
    shown: list[tuple[bool, frozenset[str]]] = []
    real = window._coded_loaded

    def recording(code_id: CodeId, include: bool, value: object) -> bool:
        applied = real(code_id, include, value)
        if applied:
            shown.append((include, frozenset(ids(window.coded_quotations))))
        return applied

    window._coded_loaded = recording  # type: ignore[method-assign]
    return shown


def test_code_a_then_b_then_a_with_a_change_in_between_ends_on_the_newest_results(
    window: MainWindow, prompts: Any, wait: Wait, info: Info, monkeypatch: pytest.MonkeyPatch
) -> None:
    open_info(window, prompts, wait, info)
    computed = Computed(monkeypatch)
    shown = record_applications(window)
    q, c = info.q, info.codes
    assert window.codes.select_code(c["Raiz"])  # R1 (Raiz, off) runs and its reply waits in the window's event queue
    assert computed.computed.wait(30)
    # Nothing has been delivered yet. Now a coding change (C), then code B (R2), then Raiz again (R3):
    window._submit(ApplyCode(q["g"], c["Raiz"]), lambda _value: window._code_applied(info.doc_one, q["g"]))
    assert window.codes.select_code(c["B"])
    assert window.codes.select_code(c["Raiz"])
    wait(lambda: window.idle)
    first_set, final = {q["a"]}, {q["a"], q["g"]}
    assert shown[0] == (False, frozenset(first_set))  # the old reply is applied for a moment: its key was still current
    assert shown[-1] == (False, frozenset(final))  # and the newest reply replaces it
    assert all(not include and ids_ in ({*first_set}, {*final}) for include, ids_ in shown)  # never anything else
    assert ids(window.coded_quotations) == final and window.codes.current_code_id() == c["Raiz"]
    log = states(window, "LoadCodeRetrieval")
    assert log[0][-1] == "completed" and log[1][-1] == "discarded"  # the reply for code B was never applied
    assert log[-1][-1] == "completed"
    assert window.coded_counts.text().startswith("Citas: 2")


def test_toggle_off_on_off_never_shows_the_other_setting(
    window: MainWindow, prompts: Any, wait: Wait, info: Info, monkeypatch: pytest.MonkeyPatch
) -> None:
    open_info(window, prompts, wait, info)
    computed = Computed(monkeypatch)
    shown = record_applications(window)
    q, c = info.q, info.codes
    assert window.codes.select_code(c["Raiz"])  # R1 (Raiz, off) computed, reply waiting
    assert computed.computed.wait(30)
    window.include_subcodes.setChecked(True)  # R2 (Raiz, on)
    window.include_subcodes.setChecked(False)  # R3 (Raiz, off)
    wait(lambda: window.idle)
    assert shown and all(include is False and found == frozenset({q["a"]}) for include, found in shown)
    assert not window.include_subcodes.isChecked() and ids(window.coded_quotations) == {q["a"]}
    log = states(window, "LoadCodeRetrieval")
    assert [entry[-1] for entry in log] == ["completed", "discarded", "completed"]


def test_a_code_move_that_refreshes_the_results_replaces_an_older_reply_with_the_same_key(
    window: MainWindow, prompts: Any, wait: Wait, info: Info, monkeypatch: pytest.MonkeyPatch
) -> None:
    open_info(window, prompts, wait, info)
    window.include_subcodes.setChecked(True)
    wait(lambda: window.idle)
    computed = Computed(monkeypatch)
    shown = record_applications(window)
    q, c = info.q, info.codes
    assert window.codes.select_code(c["Raiz"])  # R1 (Raiz, on): all five, computed before the move
    assert computed.computed.wait(30)
    node = window.codes.node(c["B"])
    assert node is not None
    window._submit(MoveCode(node, c["K"]), lambda value: window._code_changed(value, messages.CODE_MOVED))
    wait(lambda: window.idle)
    before_move, after_move = {q["a"], q["b"], q["c"], q["d"], q["f"]}, {q["a"], q["b"], q["c"]}
    assert shown[0] == (True, frozenset(before_move))  # the old reply is applied for a moment (same code, same toggle)
    assert shown[-1] == (True, frozenset(after_move))  # then the refresh after the move replaces it
    assert ids(window.coded_quotations) == after_move and window.codes.current_code_id() == c["Raiz"]
    assert window.coded_counts.text().startswith("Citas: 3 (directas: 1; solo por subc")


@pytest.mark.parametrize("hold", [False, True])
def test_closing_the_project_during_a_pending_retrieval_applies_nothing(
    window: MainWindow, prompts: Any, wait: Wait, info: Info, monkeypatch: pytest.MonkeyPatch, hold: bool
) -> None:
    """``hold`` False: the reply is already computed and waiting in the window's queue when the project is closed;
    True: the retrieval is still running on the worker. Either way its reply belongs to the closed project."""
    open_info(window, prompts, wait, info)
    gate = Computed(monkeypatch, hold=hold)
    assert window.codes.select_code(info.codes["Raiz"])
    assert (gate.entered if hold else gate.computed).wait(30)
    window.action_close.trigger()  # a new project generation starts here
    gate.release.set()
    wait(lambda: window.idle and not window._project_open)
    assert window.coded_quotations.count() == 0 and window.coded_counts.text() == ""
    assert not window.include_subcodes.isChecked() and window.codes.code_count() == 0
    assert states(window, "LoadCodeRetrieval")[0][-1] == "discarded"
    open_info(window, prompts, wait, info)  # reopening shows nothing left over from the old reply
    assert window.coded_quotations.count() == 0 and window.codes.code_count() == 6
