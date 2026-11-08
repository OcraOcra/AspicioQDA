"""Stage 6b: retrieval by code with the "Incluir subcodigos" toggle in the window (offscreen; real worker thread).

Synthetic projects only. The project is built through application commands, then opened in the window. The toggle is
session state (unchecked by default, reset when the project closes); a retrieval reply is applied only if the selected
code and the toggle still equal the request's; a damaged hierarchy refuses the retrieval and leaves nothing partial.
"""

import sqlite3
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QListWidget

from aspicioqda.app import retrieval as retrieval_module
from aspicioqda.app.commands import apply_code, create_code, create_quotation, import_text_document
from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.domain.ids import CodeId, DocumentId, QuotationId
from aspicioqda.storage.locking import acquire_project_lock
from aspicioqda.ui import messages
from aspicioqda.ui.main_window import HIGHLIGHT_SELECTED, ID_ROLE, MainWindow

type Wait = Callable[[Callable[[], bool]], None]

ASTRAL = chr(0x1F600)
ZWJ_SEQUENCE = chr(0x1F469) + chr(0x200D) + chr(0x1F4BB)
ACUTE = chr(0x301)
DOT = chr(0xB7)
RIGHT = chr(0x203A)
O = chr(0xF3)  # noqa: E741 - the letter o with an acute accent, as in "subcodigos"
TEXT_ONE = f"Uno {ASTRAL} dos\ncafe{ACUTE} tres {ZWJ_SEQUENCE} fin\nsiete ocho nueve diez once doce\n"
TEXT_TWO = "dos uno tres cuatro cinco seis\n"


def u16(text: str, cp: int) -> int:
    return len(text[:cp].encode("utf-16-le")) // 2


@dataclass
class Info:
    path: Path
    codes: dict[str, CodeId]
    q: dict[str, QuotationId]
    spans: dict[str, tuple[DocumentId, int, int]]
    doc_one: str
    doc_two: str


def build(folder: Path) -> Info:
    """Raiz > (Hijo A > Nieto, Hijo B, Igual); Categoria (not codable) > (Igual, Nieta); Solo; eleven quotations."""
    path = folder / "estudio.aspicio"
    created = ProjectSession.create(path, project_name="Proyecto sint" + chr(0xE9) + "tico", author_name="Autora")
    assert isinstance(created, SessionOpened)
    session = created.session
    try:
        one = folder / "uno.txt"
        two = folder / "dos.txt"
        one.write_bytes(TEXT_ONE.encode())
        two.write_bytes(TEXT_TWO.encode())
        doc_one = import_text_document(session, one, name="Uno").document_id
        doc_two = import_text_document(session, two, name="Dos").document_id
        c: dict[str, CodeId] = {}
        c["Raiz"] = create_code(session, "Raiz")
        c["A"] = create_code(session, "Hijo A", parent_id=c["Raiz"])
        c["N"] = create_code(session, "Nieto", parent_id=c["A"])
        c["B"] = create_code(session, "Hijo B", parent_id=c["Raiz"])
        c["I1"] = create_code(session, "Igual", parent_id=c["Raiz"])
        c["K"] = create_code(session, "Categoria", is_codable=False)
        c["I2"] = create_code(session, "Igual", parent_id=c["K"])
        c["KN"] = create_code(session, "Nieta", parent_id=c["K"])
        c["S"] = create_code(session, "Solo")
        cafe = TEXT_ONE.index("cafe")
        zwj = TEXT_ONE.index(ZWJ_SEQUENCE)
        spans = {
            "a": (doc_one, 0, 3),
            "b": (doc_one, TEXT_ONE.index(ASTRAL), TEXT_ONE.index(ASTRAL) + 1),
            "c": (doc_one, TEXT_ONE.index("dos"), TEXT_ONE.index("dos") + 3),
            "d": (doc_one, cafe, cafe + 5),
            "e": (doc_one, cafe, cafe + 4),
            "f": (doc_one, zwj, zwj + 1),
            "g": (doc_one, TEXT_ONE.index("siete"), TEXT_ONE.index("siete") + 10),
            "h": (doc_one, TEXT_ONE.index("nueve"), TEXT_ONE.index("nueve") + 5),
            "j": (doc_two, 0, 7),
            "k": (doc_two, 0, 7),
            "l": (doc_two, TEXT_TWO.index("tres"), TEXT_TWO.index("tres") + 4),
        }
        q = {name: create_quotation(session, d, s, e).quotation_id for name, (d, s, e) in spans.items()}
        codings = {
            "a": ("Raiz", "N"),
            "b": ("A", "B"),
            "c": ("N",),
            "d": ("Raiz", "S"),
            "e": ("I1", "S"),
            "f": ("I2",),
            "g": ("KN",),
            "h": ("A",),
            "j": ("B",),
            "k": ("Raiz",),
            "l": ("A", "N"),
        }
        for name, names in codings.items():
            for code in names:
                apply_code(session, q[name], c[code])
        return Info(path, c, q, spans, doc_one, doc_two)
    finally:
        session.close()


def open_info(window: MainWindow, prompts: Any, wait: Wait, info: Info) -> None:
    prompts.open = info.path
    window.action_open.trigger()
    wait(lambda: window.idle and window.documents.count() == 2 and window.codes.code_count() == 9)


def select_code(window: MainWindow, wait: Wait, code_id: CodeId) -> None:
    assert window.codes.select_code(code_id)
    wait(lambda: window.idle)


def set_include(window: MainWindow, wait: Wait, include: bool) -> None:
    window.include_subcodes.setChecked(include)
    wait(lambda: window.idle)


def ids(widget: QListWidget) -> list[str]:
    return [str(widget.item(r).data(ID_ROLE)) for r in range(widget.count())]


def row_of(widget: QListWidget, identifier: str) -> int:
    return ids(widget).index(identifier)


def states(window: MainWindow, kind: str) -> list[list[str]]:
    by_id: dict[int, list[str]] = {}
    for request_id, name, state in window.request_log:
        if name == kind:
            by_id.setdefault(request_id, []).append(state)
    return [by_id[i] for i in sorted(by_id)]


def counts_text(total: int, direct: int, subcode_only: int, matching: int) -> str:
    return (
        f"Citas: {total} (directas: {direct}; solo por subc{O}digos: {subcode_only})"
        f" {DOT} Codificaciones coincidentes: {matching}"
    )


@pytest.fixture
def info(tmp_path: Path) -> Info:
    return build(tmp_path)


# --- the toggle and the lists ----------------------------------------------------------------------------------------


def test_the_toggle_is_unchecked_by_default_and_enabled_only_with_a_code_selected(
    window: MainWindow, prompts: Any, wait: Wait, info: Info
) -> None:
    assert not window.include_subcodes.isChecked() and not window.include_subcodes.isEnabled()
    assert window.include_subcodes.text() == f"Incluir subc{O}digos" == messages.INCLUDE_SUBCODES
    open_info(window, prompts, wait, info)
    assert not window.include_subcodes.isChecked()
    assert window.codes.current_code_id() is None and not window.include_subcodes.isEnabled()  # nothing to retrieve
    select_code(window, wait, info.codes["Raiz"])
    assert window.include_subcodes.isEnabled()


def test_subcodes_off_lists_the_direct_quotations_with_exact_counts(
    window: MainWindow, prompts: Any, wait: Wait, info: Info
) -> None:
    open_info(window, prompts, wait, info)
    select_code(window, wait, info.codes["Raiz"])
    assert window.include_subcodes.isEnabled() and not window.include_subcodes.isChecked()
    expected = {info.q["a"], info.q["d"], info.q["k"]}
    assert set(ids(window.coded_quotations)) == expected
    assert window.coded_counts.text() == f"Citas: 3 {DOT} Codificaciones: 3"
    assert all("Coincide" not in window.coded_quotations.item(r).text() for r in range(3))  # rows as before


def test_subcodes_on_lists_each_quotation_once_with_counts_and_match_descriptions(
    window: MainWindow, prompts: Any, wait: Wait, info: Info
) -> None:
    open_info(window, prompts, wait, info)
    select_code(window, wait, info.codes["Raiz"])
    set_include(window, wait, True)
    listed = ids(window.coded_quotations)
    assert len(listed) == len(set(listed)) == 9
    assert set(listed) == {info.q[n] for n in "abcdehjkl"}
    assert window.coded_counts.text() == counts_text(9, 3, 6, 12)
    both = window.coded_quotations.item(row_of(window.coded_quotations, info.q["a"])).text()
    assert both.endswith(f"Coincide: Raiz (directa); Hijo A {RIGHT} Nieto (subc{O}digo)")
    two = window.coded_quotations.item(row_of(window.coded_quotations, info.q["b"])).text()
    assert two.endswith(f"Coincide: Hijo A (subc{O}digo); Hijo B (subc{O}digo)")
    assert both.startswith("Uno " + DOT) and "C" + O + "digos: Nieto; Raiz" in both  # the full view's codings stay
    set_include(window, wait, False)
    assert window.coded_counts.text() == f"Citas: 3 {DOT} Codificaciones: 3" and window.coded_quotations.count() == 3


def test_a_non_codable_category_can_be_selected(window: MainWindow, prompts: Any, wait: Wait, info: Info) -> None:
    open_info(window, prompts, wait, info)
    select_code(window, wait, info.codes["K"])
    assert window.include_subcodes.isEnabled() and window.coded_quotations.count() == 0
    assert window.coded_counts.text() == f"Citas: 0 {DOT} Codificaciones: 0 {DOT} {messages.CATEGORY_NOT_APPLIED}"
    set_include(window, wait, True)
    assert set(ids(window.coded_quotations)) == {info.q["f"], info.q["g"]}
    assert window.coded_counts.text().startswith(counts_text(2, 0, 2, 2))
    same_name = window.coded_quotations.item(row_of(window.coded_quotations, info.q["f"])).text()
    assert same_name.endswith(f"Coincide: Igual (subc{O}digo)")  # the path below the category, not the other "Igual"


def test_the_toggle_resets_when_the_project_closes(window: MainWindow, prompts: Any, wait: Wait, info: Info) -> None:
    open_info(window, prompts, wait, info)
    select_code(window, wait, info.codes["Raiz"])
    set_include(window, wait, True)
    window.action_close.trigger()
    wait(lambda: window.idle and not window._project_open)
    assert not window.include_subcodes.isChecked() and window.coded_quotations.count() == 0
    assert window.coded_counts.text() == "" and not window.include_subcodes.isEnabled()
    open_info(window, prompts, wait, info)
    select_code(window, wait, info.codes["Raiz"])
    assert not window.include_subcodes.isChecked() and window.coded_quotations.count() == 3  # a new session


# --- navigation, hierarchy changes ---------------------------------------------------------------------------------


def emphasized(window: MainWindow) -> list[tuple[int, int]]:
    return [
        (s.cursor.selectionStart(), s.cursor.selectionEnd())
        for s in window.text_view.extraSelections()
        if s.format.background().color() == HIGHLIGHT_SELECTED
    ]


def test_a_result_found_through_a_subcode_navigates_to_its_exact_range(
    window: MainWindow, prompts: Any, wait: Wait, info: Info
) -> None:
    open_info(window, prompts, wait, info)
    window.resize(900, 400)
    window.show()
    window.documents.setCurrentRow(row_of(window.documents, info.doc_two))
    wait(lambda: window.idle and window._binding is not None and window._binding.document_id == info.doc_two)
    select_code(window, wait, info.codes["K"])
    set_include(window, wait, True)
    target = info.q["f"]  # the first code point of a ZWJ sequence, after an astral character in another document
    window.coded_quotations.itemActivated.emit(window.coded_quotations.item(row_of(window.coded_quotations, target)))
    wait(lambda: window.idle and window._binding is not None and window._binding.document_id == info.doc_one)
    _document, start, end = info.spans["f"]
    assert window.text_view.toPlainText() == TEXT_ONE
    assert window.text_view.textCursor().position() == u16(TEXT_ONE, start)
    assert emphasized(window) == [(u16(TEXT_ONE, start), u16(TEXT_ONE, end))]
    view = window._coded[target]
    assert (view.start, view.end, view.text_snapshot) == (start, end, TEXT_ONE[start:end])  # as stored


def test_moving_a_code_while_subcodes_are_included_refreshes_the_results(
    window: MainWindow, prompts: Any, wait: Wait, info: Info
) -> None:
    open_info(window, prompts, wait, info)
    select_code(window, wait, info.codes["Raiz"])
    set_include(window, wait, True)
    assert info.q["j"] in ids(window.coded_quotations)  # coded with "Hijo B", a subcode of Raiz
    select_code(window, wait, info.codes["B"])
    _labels, targets, _current = window.codes.parent_choices(info.codes["B"])
    prompts.parent_choices.append(targets.index(info.codes["K"]))
    window.action_move_code.trigger()  # "Hijo B" now sits under the category
    wait(lambda: window.idle)
    select_code(window, wait, info.codes["Raiz"])
    assert info.q["j"] not in ids(window.coded_quotations) and info.q["b"] in ids(window.coded_quotations)  # b: Hijo A
    assert window.coded_counts.text().startswith("Citas: ")
    select_code(window, wait, info.codes["K"])
    assert info.q["j"] in ids(window.coded_quotations)  # the category now reaches it


# --- latest wins ------------------------------------------------------------------------------------------


class Held:
    """Holds the first retrieval on the worker until released; later ones run at once."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.entered, self.release = threading.Event(), threading.Event()
        self.calls: list[tuple[str, bool]] = []
        real = retrieval_module.retrieve_by_code

        def held(session: Any, code_id: Any, include: bool) -> Any:
            self.calls.append((code_id, include))
            if len(self.calls) == 1:
                self.entered.set()
                assert self.release.wait(60)
            return real(session, code_id, include)

        monkeypatch.setattr("aspicioqda.ui.worker.retrieve_by_code", held)


def test_rapid_code_and_toggle_changes_apply_only_the_latest(
    window: MainWindow, prompts: Any, wait: Wait, info: Info, monkeypatch: pytest.MonkeyPatch
) -> None:
    open_info(window, prompts, wait, info)
    held = Held(monkeypatch)
    assert window.codes.select_code(info.codes["Raiz"])  # request 1 (Raiz, off): held on the worker
    wait(held.entered.is_set)
    window.include_subcodes.setChecked(True)  # request 2 (Raiz, on)
    assert window.codes.select_code(info.codes["A"])  # request 3 (Hijo A, on)
    window.include_subcodes.setChecked(False)  # request 4 (Hijo A, off)
    window.include_subcodes.setChecked(True)  # request 5 (Hijo A, on): the final state
    held.release.set()
    wait(lambda: window.idle)
    runs = states(window, "LoadCodeRetrieval")
    assert len(runs) == 5 and runs[0][-1] == "discarded" and runs[1][-1] == "discarded"  # obsolete: never applied
    # strict latest request wins (Stage 6b.2): request 3 has the final key but is not the newest request
    assert [entry[-1] for entry in runs] == ["discarded"] * 4 + ["completed"]
    assert window.codes.current_code_id() == info.codes["A"] and window.include_subcodes.isChecked()
    assert set(ids(window.coded_quotations)) == {info.q[n] for n in "abchl"}
    assert window.coded_counts.text() == counts_text(5, 3, 2, 6)


def test_a_late_reply_for_another_toggle_state_never_replaces_the_list(
    window: MainWindow, prompts: Any, wait: Wait, info: Info, monkeypatch: pytest.MonkeyPatch
) -> None:
    open_info(window, prompts, wait, info)
    held = Held(monkeypatch)
    assert window.codes.select_code(info.codes["Raiz"])  # (Raiz, off) held
    wait(held.entered.is_set)
    window.include_subcodes.setChecked(True)  # the window now shows the "on" state with an empty list
    assert window.coded_quotations.count() == 0 and window.coded_counts.text() == ""
    held.release.set()
    wait(lambda: window.idle)
    assert window.include_subcodes.isChecked() and window.coded_quotations.count() == 9  # never the 3 of "off"


# --- damaged hierarchy ------------------------------------------------------------------------------------------


def test_a_damaged_hierarchy_refuses_the_retrieval_and_leaves_nothing_partial(
    window: MainWindow, prompts: Any, wait: Wait, info: Info
) -> None:
    open_info(window, prompts, wait, info)
    select_code(window, wait, info.codes["Raiz"])
    assert window.coded_quotations.count() == 3
    raw = sqlite3.connect(info.path, isolation_level=None)
    try:  # a damaged copy: Hijo A and Nieto are each other's ancestor
        raw.execute("UPDATE code SET parent_id = ? WHERE id = ?", (info.codes["N"], info.codes["A"]))
    finally:
        raw.close()
    set_include(window, wait, True)
    assert window.coded_quotations.count() == 0 and window.coded_counts.text() == ""  # no partial results
    assert window.banner_kind == "refusal"
    assert window.banner.text() == f"{messages.RETRIEVAL_HIERARCHY_DAMAGED} (INVALID_STORED_RECORD)"
    set_include(window, wait, False)  # the direct list does not need the hierarchy
    assert window.coded_quotations.count() == 3 and window.coded_counts.text() == f"Citas: 3 {DOT} Codificaciones: 3"


# --- shutdown ------------------------------------------------------------------------------------------


def test_closing_the_window_while_a_retrieval_is_held_applies_nothing_and_releases_the_lock(
    qapp: QApplication, prompts: Any, wait: Wait, info: Info, monkeypatch: pytest.MonkeyPatch
) -> None:
    win = MainWindow(prompts=prompts)
    try:
        open_info(win, prompts, wait, info)
        held = Held(monkeypatch)
        assert win.codes.select_code(info.codes["Raiz"])
        wait(held.entered.is_set)
        QTimer.singleShot(100, held.release.set)  # released from inside closeEvent, while the window waits
        win.close()
    finally:
        held.release.set()
    assert win.worker.isFinished()
    log = [state for _rid, kind, state in win.request_log if kind == "LoadCodeRetrieval"]
    assert log[-1] == "discarded" and win.coded_quotations.count() == 0  # nothing was applied
    with acquire_project_lock(info.path, retry_seconds=0):
        pass
