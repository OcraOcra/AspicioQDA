"""Stage 6b.1: the code tree refuses a damaged hierarchy, and the retrieval list is never replaced by an obsolete reply.

Offscreen Qt, real worker thread, synthetic projects only.

Part 1: a missing parent or a cycle gives no partial tree. The tree and everything derived from it are cleared, an
accurate Spanish message is shown, nothing in the project is repaired or written, and closing stays safe.

Part 2: the freshness of the coded-quotation list. The worker runs requests strictly in submission order and the replies
reach the window in that order. Every change of the selected code or of the toggle, and every change that can alter
the results (a coding, a code move), submits a *new* retrieval after it. Since Stage 6b.2 every retrieval also has a
number in a per-panel sequence, and a reply is applied only if it answers the newest one (and the code and toggle
still equal its request's): strict latest request wins. Before Stage 6b.2 only the code and the toggle were compared,
so an older reply with an equal key could be shown before the newest reply arrived (reproduced by the Part 3 tests).
The tests below construct those sequences (a reply already computed and waiting in the window's event queue while
newer requests are submitted) and check what is on screen at every application of a reply and at the end.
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
from aspicioqda.ui.worker import ApplyCode, MoveCode, Reply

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
            try:
                return real(session, code_id, include)
            finally:
                if first:
                    self.computed.set()

        monkeypatch.setattr("aspicioqda.ui.worker.retrieve_by_code", wrapper)


def record_applications(window: MainWindow) -> list[tuple[bool, frozenset[str]]]:
    """What the list shows each time a retrieval reply is applied (not when it is discarded)."""
    shown: list[tuple[bool, frozenset[str]]] = []
    real = window._coded_loaded

    def recording(code_id: CodeId, include: bool, seq: int, value: object) -> bool:
        applied = real(code_id, include, seq, value)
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
    final = {q["a"], q["g"]}
    # Strict latest request wins (Stage 6b.2): only the reply of the newest request (the refresh after the
    # coding change) is ever applied; the older replies, even the ones with the current key, are discarded.
    assert shown == [(False, frozenset(final))]
    assert ids(window.coded_quotations) == final and window.codes.current_code_id() == c["Raiz"]
    log = states(window, "LoadCodeRetrieval")
    assert [entry[-1] for entry in log] == ["discarded", "discarded", "discarded", "completed"]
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
    assert shown == [(False, frozenset({q["a"]}))]  # only the newest reply is applied; the "on" results never show
    assert not window.include_subcodes.isChecked() and ids(window.coded_quotations) == {q["a"]}
    log = states(window, "LoadCodeRetrieval")
    assert [entry[-1] for entry in log] == ["discarded", "discarded", "completed"]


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
    # R1 is the newest retrieval until the move's refresh submits another, so its reply (computed before the move)
    # is legitimately shown first; the refresh after the move then replaces it.
    assert shown[0] == (True, frozenset(before_move))
    assert shown[-1] == (True, frozenset(after_move))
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


# --- part 3 (Stage 6b.2): strict latest-request-wins, checked after every delivered reply -----------------------------
# Once a newer retrieval has been submitted, no older retrieval reply (success or error) may change what the panel
# shows, even when its code and toggle equal the current ones. The Trace below records every submission and, for every
# delivered retrieval reply, the panel before and after it (it listens to ``replied`` after the window's own slot, so it
# sees the state each single reply leaves behind).

DOT = chr(0xB7)


@dataclass(frozen=True)
class Shown:
    code: str | None
    include: bool
    ids: tuple[str, ...]
    rows: tuple[str, ...]
    counts: str
    banner: tuple[str, str]
    selected: str | None


def shown_state(window: MainWindow) -> Shown:
    widget = window.coded_quotations
    return Shown(
        window.codes.current_code_id(),
        window.include_subcodes.isChecked(),
        tuple(str(widget.item(r).data(ID_ROLE)) for r in range(widget.count())),
        tuple(widget.item(r).text() for r in range(widget.count())),
        window.coded_counts.text(),
        (window.banner_kind, window.banner.text()),
        window._selected_id(widget),
    )


class Trace:
    def __init__(self, window: MainWindow) -> None:
        self.window = window
        self.events: list[tuple[str, int, str]] = []
        self.handlers: dict[int, tuple[Any, Any]] = {}
        self.changes: dict[int, tuple[Shown, Shown]] = {}
        self.last = shown_state(window)
        real_submit = window._submit

        def submit(request: Any, on_success: Any, on_error: Any = None) -> int | None:
            request_id = real_submit(request, on_success, on_error)
            if request_id is not None:
                kind = type(request).__name__
                self.events.append(("submit", request_id, kind))
                if kind == "LoadCodeRetrieval":
                    self.handlers[request_id] = (on_success, on_error)
            return request_id

        window._submit = submit  # type: ignore[method-assign]
        window.worker.replied.connect(self._delivered)

    def mark(self) -> None:
        """The state the panel is in when delivery starts (after the test's own actions)."""
        self.last = shown_state(self.window)

    def _delivered(self, reply: object) -> None:
        assert isinstance(reply, Reply)
        after = shown_state(self.window)
        kind = type(reply.request).__name__
        self.events.append(("deliver", reply.request_id, kind))
        if kind == "LoadCodeRetrieval":
            self.changes[reply.request_id] = (self.last, after)
        self.last = after

    def retrieval_ids(self) -> list[int]:
        return [r for w, r, k in self.events if w == "submit" and k == "LoadCodeRetrieval"]

    def violations(self) -> list[tuple[int, Shown, Shown]]:
        """Delivered retrieval replies that changed the panel although a newer retrieval (or a project closure) had
        already been submitted."""
        found = []
        for index, (what, request_id, kind) in enumerate(self.events):
            if what != "deliver" or kind != "LoadCodeRetrieval":
                continue
            earlier = self.events[:index]
            newer = any(w == "submit" and k == "LoadCodeRetrieval" and r > request_id for w, r, k in earlier)
            closing = any(w == "submit" and k == "CloseProject" for w, _r, k in earlier)
            before, after = self.changes[request_id]
            if (newer or closing) and before != after:
                found.append((request_id, before, after))
        return found


def counts_off(total: int) -> str:
    return f"Citas: {total} {DOT} Codificaciones: {total}"


def test_code_a_b_a_never_lets_an_older_reply_change_the_panel(
    window: MainWindow, prompts: Any, wait: Wait, info: Info, monkeypatch: pytest.MonkeyPatch
) -> None:
    open_info(window, prompts, wait, info)
    trace, computed = Trace(window), Computed(monkeypatch)
    q, c = info.q, info.codes
    assert window.codes.select_code(c["Raiz"])  # R1: computed, its reply waits in the window's queue
    assert computed.computed.wait(30)
    assert window.codes.select_code(c["B"])  # R2
    assert window.codes.select_code(c["Raiz"])  # R3: the newest
    trace.mark()
    wait(lambda: window.idle)
    assert trace.violations() == []
    assert ids(window.coded_quotations) == {q["a"]} and window.coded_counts.text() == counts_off(1)
    assert len(trace.retrieval_ids()) == 3 and window.codes.current_code_id() == c["Raiz"]


def test_toggle_off_on_off_never_lets_an_older_reply_change_the_panel(
    window: MainWindow, prompts: Any, wait: Wait, info: Info, monkeypatch: pytest.MonkeyPatch
) -> None:
    open_info(window, prompts, wait, info)
    trace, computed = Trace(window), Computed(monkeypatch)
    assert window.codes.select_code(info.codes["Raiz"])  # R1 (off), computed and waiting
    assert computed.computed.wait(30)
    window.include_subcodes.setChecked(True)  # R2 (on)
    window.include_subcodes.setChecked(False)  # R3 (off): the newest
    trace.mark()
    wait(lambda: window.idle)
    assert trace.violations() == []
    assert ids(window.coded_quotations) == {info.q["a"]} and not window.include_subcodes.isChecked()


def test_a_coding_change_then_the_same_key_never_lets_the_older_reply_change_the_panel(
    window: MainWindow, prompts: Any, wait: Wait, info: Info, monkeypatch: pytest.MonkeyPatch
) -> None:
    open_info(window, prompts, wait, info)
    trace, computed = Trace(window), Computed(monkeypatch)
    q, c = info.q, info.codes
    assert window.codes.select_code(c["Raiz"])  # R1 (Raiz, off): computed before the change
    assert computed.computed.wait(30)
    window._submit(ApplyCode(q["g"], c["Raiz"]), lambda _value: window._code_applied(info.doc_one, q["g"]))  # C
    window._reload_coded(c["Raiz"])  # R2: the same code and toggle again, after the change was submitted
    trace.mark()
    wait(lambda: window.idle)
    assert trace.violations() == []
    assert ids(window.coded_quotations) == {q["a"], q["g"]}  # the data after the change
    assert window.coded_counts.text() == counts_off(2)
    # every retrieval reply that was applied came from a request newer than every earlier-submitted retrieval
    assert trace.retrieval_ids()[-1] > trace.retrieval_ids()[0]


def test_a_hierarchy_move_then_the_same_selection_never_lets_the_older_reply_change_the_panel(
    window: MainWindow, prompts: Any, wait: Wait, info: Info, monkeypatch: pytest.MonkeyPatch
) -> None:
    open_info(window, prompts, wait, info)
    assert window.codes.select_code(info.codes["Raiz"])
    window.include_subcodes.setChecked(True)
    wait(lambda: window.idle)
    q, c = info.q, info.codes
    assert ids(window.coded_quotations) == {q["a"], q["b"], q["c"], q["d"], q["f"]}
    trace, computed = Trace(window), Computed(monkeypatch)
    window._reload_coded(c["Raiz"])  # R1 (Raiz, on): computed before the move
    assert computed.computed.wait(30)
    node = window.codes.node(c["B"])
    assert node is not None
    window._submit(MoveCode(node, c["K"]), lambda value: window._code_changed(value, messages.CODE_MOVED))
    window._reload_coded(c["Raiz"])  # R2: the same selection after the move was submitted
    trace.mark()
    wait(lambda: window.idle)
    assert trace.violations() == []
    assert ids(window.coded_quotations) == {q["a"], q["b"], q["c"]} and window.codes.current_code_id() == c["Raiz"]
    assert window.coded_counts.text().startswith("Citas: 3 (directas: 1; solo por subc")


def test_a_stale_error_reply_never_changes_the_panel(
    window: MainWindow, prompts: Any, wait: Wait, info: Info, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R1 (Raiz, on) fails because the hierarchy is damaged when it runs; the file is repaired outside and newer
    requests with the same code and toggle follow. R1's error must neither clear the list nor show the damaged-
    hierarchy message."""
    open_info(window, prompts, wait, info)
    damage(info.path, [(UPDATE, (info.codes["N"], info.codes["A"]))])
    window.include_subcodes.setChecked(True)
    trace, computed = Trace(window), Computed(monkeypatch)
    banner_before = (window.banner_kind, window.banner.text())
    assert window.codes.select_code(info.codes["Raiz"])  # R1: raises the hierarchy error on the worker
    assert computed.computed.wait(30)
    damage(info.path, [(UPDATE, (info.codes["Raiz"], info.codes["A"]))])  # repaired outside the application
    window.include_subcodes.setChecked(False)  # R2 (off)
    window.include_subcodes.setChecked(True)  # R3 (on): the newest, same key as R1
    trace.mark()
    wait(lambda: window.idle)
    assert trace.violations() == []
    assert window.banner.text() != DAMAGED_TEXT and (window.banner_kind, window.banner.text()) == banner_before
    q = info.q
    assert ids(window.coded_quotations) == {q["a"], q["b"], q["c"], q["d"], q["f"]}  # the newest reply is shown


def test_old_handlers_called_late_do_not_change_newer_results(
    window: MainWindow, prompts: Any, wait: Wait, info: Info
) -> None:
    """The window's own handlers for an old request, called directly after newer results are shown (an error and a
    success), change nothing: request identity, not only the code and toggle, decides."""
    from aspicioqda.ui.worker import ErrorInfo

    open_info(window, prompts, wait, info)
    trace = Trace(window)
    assert window.codes.select_code(info.codes["Raiz"])  # R1
    wait(lambda: window.idle)
    window._reload_coded(info.codes["Raiz"])  # R2: same code and toggle
    wait(lambda: window.idle)
    first, second = trace.retrieval_ids()
    shown = shown_state(window)
    assert shown.ids
    old_success, old_error = trace.handlers[first]
    assert old_error is not None
    old_error(ErrorInfo("refusal", "INVALID_STORED_RECORD", "code_hierarchy"))
    assert shown_state(window) == shown  # the stale error neither cleared the list nor changed the banner
    assert old_success(obsolete_value(info)) is False  # an obsolete success is refused
    assert shown_state(window) == shown
    assert second > first and trace.handlers[second][0] is not old_success


def obsolete_value(info: Info) -> Any:
    """A retrieval value for a different state of the data (as an obsolete reply would carry)."""
    from aspicioqda.app.retrieval import CodeRetrieval

    return CodeRetrieval(info.codes["Raiz"], "Raiz", True, False, (), 0, 0, 0, 0, 0)


@pytest.mark.parametrize("hold", [False, True])
def test_project_closure_never_lets_an_outstanding_retrieval_reply_change_the_panel(
    window: MainWindow, prompts: Any, wait: Wait, info: Info, monkeypatch: pytest.MonkeyPatch, hold: bool
) -> None:
    open_info(window, prompts, wait, info)
    assert window.codes.select_code(info.codes["Raiz"])
    wait(lambda: window.idle)
    trace, gate = Trace(window), Computed(monkeypatch, hold=hold)
    window._reload_coded(info.codes["Raiz"])  # R1 outstanding
    assert (gate.entered if hold else gate.computed).wait(30)
    window.action_close.trigger()
    trace.mark()
    gate.release.set()
    wait(lambda: window.idle and not window._project_open)
    assert trace.violations() == []
    assert shown_state(window).ids == () and window.coded_counts.text() == ""
    assert states(window, "LoadCodeRetrieval")[-1][-1] == "discarded"
    with acquire_project_lock(info.path, retry_seconds=0):
        pass  # after the project is closed its lock is free (the worker still owns nothing)
