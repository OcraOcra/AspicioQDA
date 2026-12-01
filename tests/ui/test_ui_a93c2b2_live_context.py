"""Stage A9.3c2b2: the live quotation context preview (synthetic data only).

The bottom ``ContextPreview`` is now connected: **Ver contexto de la cita** (menu of the coded quotations) and Alt+Enter
(on that list only) show it and ask the existing worker request ``LoadQuotationContext`` for the selected quotation; the
selection, the retrieval lifecycle and the project lifecycle keep it in step. What is pinned here:

* the action, its widget-scoped shortcut, and that Enter, double-click and the selection are untouched;
* single flight (one outstanding request) plus one replaceable wish, strict latest-request-wins, A -> B -> A, fifty
  rapid changes without a backlog, and replies in adversarial order (stale successes and stale errors never show);
* every freshness condition on its own (sequence, project generation, request identity incl. the full typed anchor,
  page visibility, project open, not closing), so a dropped check is detected;
* project close and reopen, retrieval refreshes that fill the list with blocked signals, filters, codes;
* error presentation (integrity versus ordinary stale references), no unverified text, content-free logs;
* focus: Escape and "Volver a atributos" return to the originating list, Shift+Tab reaches it without closing;
* navigation only for current revisions, revalidated; no writes; no geometry change.

Request replies are held and delivered in any order with ``Held`` (as in the A7 tests); submissions are recorded by
wrapping ``MainWindow._submit``. The expectations of the context itself are what ``quotation_context`` returns for the
same stored project on the calling thread, before the window takes the project lock.
"""

import dataclasses
import hashlib
import logging
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QAction, QContextMenuEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QListWidget, QMenu
from tests.ui.test_ui_a93c2b1_context_stack import geometry, top_levels
from tests.ui.test_ui_attributes import Held

from aspicioqda.app import commands
from aspicioqda.app.context import QuotationContext, quotation_context
from aspicioqda.app.queries import coded_quotations, current_revision_text
from aspicioqda.app.session import ProjectSession, SessionOpened, session_store
from aspicioqda.domain.ids import CodeId, DocumentId, QuotationId, RevisionId, new_id
from aspicioqda.domain.offsets import CodePoint, CpRange
from aspicioqda.domain.retrieval_filter import RetrievalFilter
from aspicioqda.text.context import SideStatus, SplitStatus
from aspicioqda.ui import context_preview as cp
from aspicioqda.ui import messages
from aspicioqda.ui.context_preview import ContextPreview, ContextPreviewState
from aspicioqda.ui.main_window import ID_ROLE, MainWindow, _RetrievalDetailsDialog
from aspicioqda.ui.text_bridge import expected_raw_text
from aspicioqda.ui.worker import ErrorInfo, LoadQuotationContext, Reply

from .conftest import FakePrompts

type Wait = Any

FILLER = "relleno de texto corriente " * 24  # 648 ASCII code points: the context on both sides is full
PHRASES = {
    "a": "participante fue claro",
    "b": "cafe\N{COMBINING ACUTE ACCENT} \N{GRINNING FACE} ni\N{LATIN SMALL LETTER N WITH TILDE}o",  # NFD, astral, NFC
    "e": "segunda frase breve",
    "mid": ("trescientos puntos de codigo " * 12)[:300],
    "big": ("cita extensa de cinco mil puntos de codigo. " * 120)[:5000],
}
NAME_A = "Entrevista " + "con un nombre de documento extraordinariamente largo " * 3 + "(sintetico)"
NAME_B = "Revisado"
NAME_C = "Texto continuo"
HAN = "\N{CJK UNIFIED IDEOGRAPH-6F22}"
TEXT_B = FILLER + "Lo dicho por la participante fue claro y firme. " + FILLER
NEWER_B = TEXT_B.replace("claro", "firme")
SECRET = "una frase secreta de la participante"
KEYS_A = ("a", "b", "e", "mid", "big")  # the quotations of document A, all of its current revision
SIZES = [(1024, 576), (1100, 520), (1280, 720)]


@dataclass
class Built:
    """A synthetic project on disk (closed, so a window can open it) and what was stored in it."""

    path: Path
    code: CodeId
    other_code: CodeId  # a code without quotations
    documents: dict[str, DocumentId]  # "a", "b", "c"
    ids: dict[str, QuotationId]  # a, b, e, mid, big, old (historical), new, cjk
    requests: dict[str, LoadQuotationContext]
    expected: dict[str, QuotationContext]
    old_revision: RevisionId
    new_revision: RevisionId

    def key_of(self, quotation_id: str) -> str:
        return next(k for k, v in self.ids.items() if v == quotation_id)

    def raw(self, *statements: tuple[str, tuple[Any, ...]]) -> None:
        """Damage the project from outside the application (foreign keys off), as an external tool could."""
        conn = sqlite3.connect(self.path, isolation_level=None)
        try:
            conn.execute("PRAGMA foreign_keys = OFF")
            for sql, parameters in statements:
                conn.execute(sql, parameters)
        finally:
            conn.close()


def project_bytes(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(folder: Path, *, filler: str = FILLER, name: str = "estudio.aspicio") -> Built:
    folder.mkdir(parents=True, exist_ok=True)
    sources = folder / "fuentes"
    sources.mkdir(exist_ok=True)
    path = folder / name
    created = ProjectSession.create(path, project_name="Proyecto sintetico", author_name="Autora sintetica")
    assert isinstance(created, SessionOpened), created
    session = created.session
    try:
        code = commands.create_code(session, "Tema")
        other = commands.create_code(session, "Otro")
        ids: dict[str, QuotationId] = {}
        text_a = filler.join(["", PHRASES["a"], PHRASES["b"], PHRASES["e"], PHRASES["mid"], PHRASES["big"], ""])
        source = sources / "a.txt"
        source.write_bytes(text_a.encode())
        doc_a = commands.import_text_document(session, source, name=NAME_A).document_id
        for key in KEYS_A:
            start = text_a.index(PHRASES[key])
            ids[key] = commands.create_quotation(session, doc_a, start, start + len(PHRASES[key])).quotation_id
        # document B: a later revision (no M1 command creates one) makes the first quotation a historical one
        source = sources / "b.txt"
        source.write_bytes(TEXT_B.encode())
        doc_b = commands.import_text_document(session, source, name=NAME_B).document_id
        first = current_revision_text(session, doc_b)
        start = TEXT_B.index("participante fue claro")
        ids["old"] = commands.create_quotation(session, doc_b, start, start + 22).quotation_id
        store, _author = session_store(session)
        newer = RevisionId(new_id())
        raw = NEWER_B.encode()
        with store.transaction() as tx:
            tx.execute(
                "INSERT INTO source_revision SELECT ?, document_id, ?, ?, ?, original_filename, source_format,"
                " extractor_version, encoding, had_bom, eol_style, ?, ?, ?, nfc_stable, created_at"
                " FROM source_revision WHERE id = ?",
                (
                    newer,
                    first.seq + 1,
                    raw,
                    hashlib.sha256(raw).hexdigest(),
                    NEWER_B,
                    hashlib.sha256(NEWER_B.encode("utf-8")).hexdigest(),
                    len(NEWER_B),
                    first.revision_id,
                ),
            )
        start = NEWER_B.index("Lo dicho")
        ids["new"] = commands.create_quotation(session, doc_b, start, start + 8).quotation_id
        # document C: no safe code point anywhere, so both sides are explicitly UNAVAILABLE and the splits UNDETERMINED
        source = sources / "c.txt"
        source.write_bytes((HAN * 6000).encode())
        doc_c = commands.import_text_document(session, source, name=NAME_C).document_id
        ids["cjk"] = commands.create_quotation(session, doc_c, 3000, 3010).quotation_id
        for quotation_id in ids.values():
            commands.apply_code(session, quotation_id, code)
        requests: dict[str, LoadQuotationContext] = {}
        expected: dict[str, QuotationContext] = {}
        views = {v.quotation_id: v for v in coded_quotations(session, code)}
        for key, quotation_id in ids.items():
            view = views[quotation_id]
            anchor = CpRange(view.revision_id, view.revision_text_sha256, view.start, view.end)
            requests[key] = LoadQuotationContext(quotation_id, anchor)
            expected[key] = quotation_context(session, quotation_id, anchor)
        return Built(
            path,
            code,
            other,
            {"a": doc_a, "b": doc_b, "c": doc_c},
            ids,
            requests,
            expected,
            first.revision_id,
            newer,
        )
    finally:
        session.close()


@pytest.fixture(scope="module")
def built_project(tmp_path_factory: pytest.TempPathFactory) -> Built:
    return build(tmp_path_factory.mktemp("contexto_vivo"))


def settle(app: QApplication) -> None:
    for _ in range(5):
        app.processEvents()


def alt_enter(widget: Any, *, keypad: bool = False) -> None:
    if keypad:
        modifiers = Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.KeypadModifier
        QTest.keyClick(widget, Qt.Key.Key_Enter, modifiers)
    else:
        QTest.keyClick(widget, Qt.Key.Key_Return, Qt.KeyboardModifier.AltModifier)


def oracle(context: QuotationContext) -> str:
    """What the body must hold for ``context``: ``before + quotation + after`` exactly, blocks joined as Qt does."""
    return expected_raw_text(context.before.text + context.text + context.after.text)


class Probe:
    """Records every ``LoadQuotationContext`` the window submits and the most that were ever outstanding at once."""

    def __init__(self, window: MainWindow) -> None:
        self.window = window
        self.requests: list[LoadQuotationContext] = []
        self.ids: list[int] = []
        self.max_in_flight = 0
        real_submit = window._submit

        def submit(request: Any, on_success: Any, on_error: Any = None) -> int | None:
            request_id = real_submit(request, on_success, on_error)
            if isinstance(request, LoadQuotationContext) and request_id is not None:
                self.requests.append(request)
                self.ids.append(request_id)
                outstanding = sum(isinstance(p.request, LoadQuotationContext) for p in window._pending.values())
                self.max_in_flight = max(self.max_in_flight, outstanding)
            return request_id

        window._submit = submit  # type: ignore[method-assign]


class Env:
    # Focus is asserted with ``window.focusWidget()`` (the widget that holds the focus inside the window), not
    # ``QApplication.focusWidget()``, which is None whenever the OS has not (yet) activated the window.

    def __init__(self, window: MainWindow, prompts: FakePrompts, app: QApplication, wait: Wait, built: Built) -> None:
        self.window, self.prompts, self.app, self.wait, self.built = window, prompts, app, wait, built

    @property
    def preview(self) -> ContextPreview:
        return self.window.context_preview

    @property
    def coded(self) -> QListWidget:
        return self.window.coded_quotations

    def settle(self) -> None:
        settle(self.app)

    def idle(self) -> None:
        self.wait(lambda: self.window.idle)
        self.settle()

    def open(self, built: Built | None = None) -> None:
        built = built or self.built
        w = self.window
        w.resize(1280, 720)
        w.show()
        self.prompts.open = built.path
        w.action_open.trigger()
        self.wait(lambda: w.idle and w.documents.count() == 3)
        assert w.codes.select_code(built.code)
        self.wait(lambda: w.idle and self.coded.count() == len(built.ids))
        w.show_retrieval_tab()
        w.activateWindow()  # the keyboard tests need the window active (native Windows does not always grant it)
        self.wait(lambda: QApplication.activeWindow() is w)
        self.settle()

    def row(self, key: str) -> int:
        target = self.built.ids[key]
        return next(r for r in range(self.coded.count()) if self.coded.item(r).data(ID_ROLE) == target)

    def select(self, key: str, *, idle: bool = True) -> None:
        self.coded.setCurrentRow(self.row(key))
        if idle:
            self.idle()

    def selected(self) -> str | None:
        item = self.coded.currentItem()
        return None if item is None else self.built.key_of(str(item.data(ID_ROLE)))

    def focus_list(self) -> None:
        self.window.show_retrieval_tab()
        for _ in range(40):  # native Windows may take a moment to (re)grant the window its activation
            self.window.activateWindow()
            self.coded.setFocus(Qt.FocusReason.OtherFocusReason)
            self.settle()
            if QApplication.focusWidget() is self.coded:
                break
            QTest.qWait(25)
        assert QApplication.focusWidget() is self.coded

    def open_preview(self, key: str | None = None) -> None:
        """What the person does: pick the quotation, keep the focus on the list and press Alt+Enter."""
        if key is not None:
            self.select(key)
        self.focus_list()
        alt_enter(self.coded)
        self.idle()

    def on_context_page(self) -> bool:
        return self.window.bottom_stack.currentWidget() is self.preview

    def expect_shown(self, key: str) -> None:
        assert self.preview.state is ContextPreviewState.CONTEXT
        assert self.preview.source_text() == oracle(self.built.expected[key])


@pytest.fixture
def env(window: MainWindow, qapp: QApplication, prompts: FakePrompts, wait: Wait, built_project: Built) -> Env:
    e = Env(window, prompts, qapp, wait, built_project)
    e.open()
    return e


def deliver_all(env: Env, held: Held, name: str = "LoadQuotationContext") -> None:
    for reply in held.of(name):
        env.window._on_reply(reply)


def context_replies(held: Held) -> list[Reply]:
    return held.of("LoadQuotationContext")


def in_flight(window: MainWindow) -> bool:
    return window._context_in_flight


def wanted_request(window: MainWindow) -> LoadQuotationContext | None:
    wanted = window._context_wanted
    return None if wanted is None else wanted.request


def banner(window: MainWindow) -> tuple[str, str]:
    return window.banner_kind, window.banner.text()


# --- the action and the shortcut -----------------------------------------------------------------------------------


def test_the_action_is_the_first_entry_of_the_list_menu_with_a_shortcut_scoped_to_that_list(env: Env) -> None:
    w = env.window
    action = w.action_view_context
    assert action.text() == messages.VIEW_QUOTATION_CONTEXT == "Ver contexto de la cita"
    assert w.coded_quotations.actions()[0] is action
    assert w.coded_quotations.contextMenuPolicy() == Qt.ContextMenuPolicy.ActionsContextMenu  # also the Menu key
    assert {s.toString() for s in action.shortcuts()} == {"Alt+Return", "Alt+Enter"}
    assert action.shortcutContext() == Qt.ShortcutContext.WidgetShortcut  # not an application-wide shortcut
    elsewhere = [a for a in w.findChildren(QAction) if a is not action]
    assert all(s.toString() not in ("Alt+Return", "Alt+Enter") for a in elsewhere for s in a.shortcuts())
    for widget in (w.documents, w.codes, w.document_quotations, w.text_view, w.retrieval_filter_button):
        assert action not in widget.actions()
    assert action not in w.actions()  # not on the window either


def test_the_action_needs_a_valid_coded_quotation_and_an_open_project(
    window: MainWindow, env: Env, prompts: FakePrompts
) -> None:
    w = env.window
    env.select("a")
    assert w.action_view_context.isEnabled()
    w.coded_quotations.setCurrentRow(-1)
    env.idle()
    assert w.coded_quotations.currentItem() is None and not w.action_view_context.isEnabled()
    w.action_close.trigger()
    env.wait(lambda: w.idle and not w._project_open)
    assert not w.action_view_context.isEnabled()


def test_a_closed_project_and_an_empty_selection_issue_no_request_and_show_nothing(
    window: MainWindow, qapp: QApplication, prompts: FakePrompts, wait: Wait, built_project: Built
) -> None:
    probe = Probe(window)
    window.show()
    window.view_quotation_context()  # no project at all
    alt_enter(window.coded_quotations)
    window.coded_quotations.setFocus()
    alt_enter(window.coded_quotations)
    settle(qapp)
    assert probe.requests == [] and window.idle
    assert window.bottom_stack.currentWidget() is window.attribute_panel
    assert window.context_preview.state is ContextPreviewState.EMPTY
    e = Env(window, prompts, qapp, wait, built_project)
    e.open()
    w = window
    w.coded_quotations.setCurrentRow(-1)  # a project, but no selected quotation
    e.idle()
    w.view_quotation_context()
    alt_enter(w.coded_quotations)
    e.settle()
    assert probe.requests == [] and not e.on_context_page()
    assert w.context_preview.state is ContextPreviewState.EMPTY


def test_alt_enter_on_the_coded_list_opens_the_preview_with_the_selected_context_and_focuses_its_text(env: Env) -> None:
    w, probe = env.window, None
    env.select("a")
    probe = Probe(w)
    selected_before, row_before = env.selected(), env.coded.currentRow()
    env.focus_list()
    alt_enter(env.coded)
    env.idle()
    assert env.on_context_page() and w.bottom_stack.count() == 2
    env.expect_shown("a")
    assert env.window.focusWidget() is env.preview.body  # the read-only text, not a button
    assert probe.requests == [env.built.requests["a"]]  # the quotation and its full typed anchor
    assert (env.selected(), env.coded.currentRow()) == (selected_before, row_before)  # the selection is untouched
    assert w._target is None and w.documents.currentRow() == -1  # nothing was navigated


def test_the_keypad_alt_enter_does_the_same(env: Env) -> None:
    env.select("e")
    env.focus_list()
    alt_enter(env.coded, keypad=True)
    env.idle()
    assert env.on_context_page()
    env.expect_shown("e")


@pytest.mark.parametrize("name", ["documents", "codes", "document_quotations", "text_view", "include_subcodes"])
def test_alt_enter_is_not_active_anywhere_else(env: Env, name: str) -> None:
    w = env.window
    env.select("a")
    probe = Probe(w)
    widget = getattr(w, name)
    widget.setFocus(Qt.FocusReason.OtherFocusReason)
    env.settle()
    alt_enter(widget)
    env.idle()
    assert probe.requests == [] and not env.on_context_page()
    assert env.preview.state is ContextPreviewState.EMPTY


def test_alt_enter_does_nothing_in_the_preview_itself(env: Env) -> None:
    env.open_preview("a")
    probe = Probe(env.window)
    alt_enter(env.preview.body)
    env.idle()
    assert probe.requests == []
    env.expect_shown("a")


def test_enter_and_double_click_still_go_to_the_passage_and_do_not_open_the_preview(env: Env) -> None:
    w = env.window
    probe = Probe(w)
    env.select("new")  # a quotation of document "Revisado"
    env.focus_list()
    QTest.keyClick(env.coded, Qt.Key.Key_Return)
    env.wait(lambda: w.idle and w._binding is not None and w._binding.document_id == env.built.documents["b"])
    assert not env.on_context_page() and probe.requests == []
    assert w.document_quotations.currentItem() is not None
    assert w.document_quotations.currentItem().data(ID_ROLE) == env.built.ids["new"]
    env.select("cjk")  # the double-click signal path
    w._coded_activated(env.coded.currentItem())
    env.wait(lambda: w.idle and w._binding is not None and w._binding.document_id == env.built.documents["c"])
    assert not env.on_context_page() and probe.requests == []


def test_enter_still_goes_to_the_passage_while_the_preview_is_open(env: Env) -> None:
    w = env.window
    env.open_preview("new")
    env.focus_list()
    QTest.keyClick(env.coded, Qt.Key.Key_Return)
    env.wait(lambda: w.idle and w._binding is not None and w._binding.document_id == env.built.documents["b"])
    assert env.on_context_page()  # the preview stays; only the document changed
    assert w.document_quotations.currentItem().data(ID_ROLE) == env.built.ids["new"]


def drive_popup(*keys: Qt.Key) -> None:
    """Press ``keys`` on the menu that is open (the menu blocks, so a timer does it)."""

    def press() -> None:
        popup = QApplication.activePopupWidget()
        assert isinstance(popup, QMenu), "no menu is open"
        for key in keys:
            QTest.keyClick(popup, key)

    QTimer.singleShot(50, press)


def test_the_context_menu_of_the_list_reaches_the_action_from_the_keyboard(env: Env) -> None:
    w = env.window
    env.select("b")
    probe = Probe(w)
    env.focus_list()
    event = QContextMenuEvent(  # what the Menu key delivers
        QContextMenuEvent.Reason.Keyboard, QPoint(5, 5), env.coded.mapToGlobal(QPoint(5, 5))
    )
    drive_popup(Qt.Key.Key_Down, Qt.Key.Key_Return)  # the first enabled entry is the new action
    QApplication.sendEvent(env.coded, event)
    env.idle()
    assert env.on_context_page() and probe.requests == [env.built.requests["b"]]
    env.expect_shown("b")
    assert env.window.focusWidget() is env.preview.body


def test_triggering_the_action_repeatedly_reuses_the_one_preview_page(env: Env) -> None:
    w = env.window
    env.select("a")
    before = top_levels()
    probe = Probe(w)
    for _ in range(3):
        w.action_view_context.trigger()
        env.idle()
    assert env.on_context_page() and w.bottom_stack.count() == 2
    assert w.findChildren(ContextPreview) == [env.preview]  # one instance, never another
    assert top_levels() == before  # no new window or dialog
    assert len(probe.requests) == 3 and set(probe.requests) == {env.built.requests["a"]}
    env.expect_shown("a")


def test_switching_pages_alone_asks_for_nothing(env: Env) -> None:
    w = env.window
    env.select("a")
    probe = Probe(w)
    w._show_context_page()
    env.idle()
    assert env.on_context_page() and env.preview.state is ContextPreviewState.EMPTY and probe.requests == []
    w._show_attributes_page()
    env.idle()
    assert probe.requests == [] and not env.on_context_page()


# --- what is shown -------------------------------------------------------------------------------------------------


def test_a_current_revision_quotation_shows_its_exact_verified_context_and_can_navigate(env: Env) -> None:
    env.open_preview("a")
    context = env.built.expected["a"]
    env.expect_shown("a")
    assert context.is_current_revision and env.preview.navigation_enabled
    assert env.preview.title_line.text() == f"{cp.TITLE} \u2014 {NAME_A}"  # the name of the document, not guessed
    assert cp.CURRENT_REVISION in env.preview.range_line.text()
    assert context.before.text and context.after.text and context.width == 160


def test_a_historical_revision_quotation_is_a_normal_preview_that_cannot_navigate(env: Env) -> None:
    w = env.window
    env.open_preview("old")
    context = env.built.expected["old"]
    env.expect_shown("old")
    assert not context.is_current_revision and context.revision_id == env.built.old_revision
    assert cp.HISTORICAL_REVISION in env.preview.range_line.text()
    assert not env.preview.navigation_enabled
    assert env.preview.go_button.accessibleDescription() == cp.GO_HINT_HISTORICAL
    document = w.documents.currentRow()
    env.preview.go_button.click()  # disabled
    w._go_to_context_quotation()  # and a direct call is refused too
    env.idle()
    assert w.documents.currentRow() == document and w._target is None and w.banner_kind != "warning"


def test_every_quotation_of_the_project_shows_exactly_what_the_application_query_returns(env: Env) -> None:
    for key in env.built.ids:
        env.open_preview(key)
        env.expect_shown(key)
        assert env.preview.navigation_enabled is (key != "old")
        assert env.preview.title_line.text().startswith(cp.TITLE)


def test_unicode_and_long_quotations_are_shown_without_normalization_or_truncation(env: Env) -> None:
    env.open_preview("b")
    text = env.preview.source_text()
    assert (
        PHRASES["b"] in text
        and "cafe\N{COMBINING ACUTE ACCENT}" in text
        and "caf\N{LATIN SMALL LETTER E WITH ACUTE}" not in text
    )
    assert "\N{GRINNING FACE}" in text and len(env.built.expected["b"].text) == len(PHRASES["b"])
    for key, length in (("mid", 300), ("big", 5000)):
        env.open_preview(key)
        context = env.built.expected[key]
        assert len(context.text) == length and context.text in env.preview.source_text()
        env.expect_shown(key)


def test_unavailable_sides_and_undetermined_splits_are_shown_as_such_and_never_filled_in(env: Env) -> None:
    env.open_preview("cjk")
    context = env.built.expected["cjk"]
    assert context.before.status is SideStatus.UNAVAILABLE and context.after.status is SideStatus.UNAVAILABLE
    assert context.start_split is SplitStatus.UNDETERMINED and context.end_split is SplitStatus.UNDETERMINED
    env.expect_shown("cjk")
    assert env.preview.source_text() == oracle(context) == context.text  # the quotation only: nothing invented
    notes = env.preview.notes_line.text()
    assert notes.count(cp.SIDE_UNAVAILABLE) == 2 and notes.count(cp.SPLIT_TEXT[SplitStatus.UNDETERMINED]) == 2


def test_a_missing_document_name_is_never_guessed(env: Env) -> None:
    w = env.window
    w._document_names = {}  # the window does not know it (for example not loaded yet)
    env.open_preview("a")
    env.expect_shown("a")
    assert env.preview.title_line.text() == cp.TITLE


# --- request scheduling: one in flight, one replaceable wish -------------------------------------------------------


def test_a_b_a_selection_with_the_replies_held_never_shows_b_and_asks_a_second_time_for_a(env: Env) -> None:
    w = env.window
    probe = Probe(w)
    shown: list[str] = []
    with Held(w) as held:
        env.focus_list()
        env.select("a", idle=False)
        alt_enter(env.coded)
        env.wait(lambda: len(context_replies(held)) == 1)
        env.select("b", idle=False)  # B is wanted ...
        env.select("a", idle=False)  # ... and replaced by A again: a new wish even though A was asked for before
        assert len(probe.requests) == 1 and probe.max_in_flight == 1  # the first one is still outstanding
        assert w._context_wanted is not None and w._context_wanted.request == env.built.requests["a"]
        assert env.preview.state is ContextPreviewState.LOADING
        w._on_reply(context_replies(held)[0])  # the first A: obsolete although it is the same quotation
        shown.append(env.preview.source_text())
        assert (probe.ids[0], "LoadQuotationContext", "discarded") in w.request_log
        assert len(probe.requests) == 2 and probe.requests[1] == env.built.requests["a"]
        env.wait(lambda: len(context_replies(held)) == 2)
        assert env.preview.state is ContextPreviewState.LOADING
        w._on_reply(context_replies(held)[1])
    env.expect_shown("a")
    assert probe.max_in_flight == 1 and w.idle and shown == [""]
    assert oracle(env.built.expected["b"]) != env.preview.source_text()


def test_fifty_rapid_selection_changes_never_build_a_backlog(env: Env) -> None:
    w = env.window
    probe = Probe(w)
    with Held(w) as held:
        env.focus_list()
        env.select("a", idle=False)
        alt_enter(env.coded)
        env.wait(lambda: len(context_replies(held)) == 1)
        last = ""
        for i in range(50):
            last = KEYS_A[(i + 1) % len(KEYS_A)]
            env.select(last, idle=False)
        assert last == KEYS_A[50 % len(KEYS_A)]
        assert len(probe.requests) == 1  # fifty wishes replaced each other: nothing was queued behind the request
        assert sum(isinstance(p.request, LoadQuotationContext) for p in w._pending.values()) == 1
        w._on_reply(context_replies(held)[0])  # the obsolete reply frees the slot: only the newest goes out
        assert len(probe.requests) == 2 and probe.requests[1] == env.built.requests[last]
        env.wait(lambda: len(context_replies(held)) == 2)
        w._on_reply(context_replies(held)[1])
    env.expect_shown(last)
    assert probe.max_in_flight == 1 and len(probe.requests) == 2 and w.idle


def test_at_most_one_request_is_outstanding_and_one_wish_waits(env: Env) -> None:
    w = env.window
    probe = Probe(w)
    with Held(w) as held:
        env.focus_list()
        env.select("a", idle=False)
        alt_enter(env.coded)
        assert in_flight(w) and w._context_wanted is None
        env.select("b", idle=False)
        assert in_flight(w) and wanted_request(w) == env.built.requests["b"]
        env.select("e", idle=False)
        assert wanted_request(w) == env.built.requests["e"]  # replaced, not queued
        assert len(probe.requests) == 1
        env.wait(lambda: len(context_replies(held)) == 1)
        w._on_reply(context_replies(held)[0])
        assert w._context_wanted is None and in_flight(w) and len(probe.requests) == 2
        env.wait(lambda: len(context_replies(held)) == 2)
        w._on_reply(context_replies(held)[1])
        assert not in_flight(w)
    assert probe.max_in_flight == 1
    env.expect_shown("e")


def test_replies_in_the_worst_order_and_replays_never_change_what_is_shown(env: Env) -> None:
    w = env.window
    with Held(w) as held:
        env.focus_list()
        env.select("a", idle=False)
        alt_enter(env.coded)
        env.wait(lambda: len(context_replies(held)) == 1)
        env.select("b", idle=False)
        first = context_replies(held)[0]
        w._on_reply(first)  # obsolete A arrives; B goes out
        env.wait(lambda: len(context_replies(held)) == 2)
        second = context_replies(held)[1]
        w._on_reply(second)
        env.expect_shown("b")
        w._on_reply(first)  # a replay of the old reply, after the newer one
        w._on_reply(second)  # and of the newest
        env.expect_shown("b")
    assert env.preview.source_text() == oracle(env.built.expected["b"])


@pytest.mark.parametrize(
    "error",
    [
        ErrorInfo("refusal", "REVISION_MISMATCH", "text_sha256"),
        ErrorInfo("refusal", "REFERENCE_NOT_FOUND", None),
        ErrorInfo("refusal", "INVALID_STORED_RECORD", None, integrity=True),
        ErrorInfo("refusal", "SNAPSHOT_MISMATCH", None, integrity=True),
        ErrorInfo("internal", "INTERNAL", "no_open_project"),
    ],
    ids=["validation", "missing", "integrity", "snapshot", "internal"],
)
def test_a_stale_error_never_overwrites_a_newer_state_or_shows_a_banner(env: Env, error: ErrorInfo) -> None:
    w = env.window
    probe = Probe(w)
    with Held(w) as held:
        env.focus_list()
        env.select("a", idle=False)
        alt_enter(env.coded)
        env.wait(lambda: len(context_replies(held)) == 1)
        env.select("b", idle=False)
        before = banner(w)
        w._on_reply(Reply(probe.ids[0], probe.requests[0], None, error))  # a late error of the obsolete request
        assert banner(w) == before and env.preview.state is ContextPreviewState.LOADING
        assert (probe.ids[0], "LoadQuotationContext", "discarded") in w.request_log
        assert len(probe.requests) == 2  # B went out
        env.wait(lambda: len(context_replies(held)) == 2)
        w._on_reply(context_replies(held)[1])
        env.expect_shown("b")
        w._on_reply(Reply(probe.ids[0], probe.requests[0], None, error))  # and again, after the newer result
    env.expect_shown("b")
    assert banner(w) == before


# --- each freshness condition on its own ---------------------------------------------------------------------------


def held_current_request(env: Env, held: Held, probe: Probe, key: str = "a") -> Reply:
    env.focus_list()
    env.select(key, idle=False)
    alt_enter(env.coded)
    env.wait(lambda: len(context_replies(held)) == 1)
    assert env.preview.state is ContextPreviewState.LOADING and len(probe.requests) == 1
    return context_replies(held)[0]


def args_of(env: Env, key: str = "a") -> tuple[int, int, LoadQuotationContext]:
    return env.window._context_seq, env.window._generation, env.built.requests[key]


def test_the_handler_applies_a_reply_that_is_current_in_every_respect(env: Env) -> None:
    w = env.window
    probe = Probe(w)
    with Held(w) as held:
        reply = held_current_request(env, held, probe)
        assert w._context_loaded(*args_of(env), reply.value) is True
    env.expect_shown("a")


def stale_cases(env: Env) -> dict[str, Any]:
    """One altered condition per case: a callable that makes it stale and returns its undo."""
    w = env.window

    def sequence() -> Any:
        w._context_seq += 1
        return lambda: None

    def page() -> Any:
        w.bottom_stack.setCurrentWidget(w.attribute_panel)  # hidden without the invalidation _show_attributes_page does
        return lambda: None

    def closing() -> Any:
        w._closing = True
        return lambda: setattr(w, "_closing", False)

    def project() -> Any:
        w._project_open = False
        return lambda: setattr(w, "_project_open", True)

    return {"sequence": sequence, "page": page, "closing": closing, "project": project}


@pytest.mark.parametrize("case", ["sequence", "page", "closing", "project"])
def test_a_reply_is_refused_when_one_window_state_condition_fails(env: Env, case: str) -> None:
    w = env.window
    probe = Probe(w)
    with Held(w) as held:
        reply = held_current_request(env, held, probe)
        args = args_of(env)
        undo = stale_cases(env)[case]()
        assert w._context_loaded(*args, reply.value) is False
        assert w._context_failed(*args, ErrorInfo("refusal", "INVALID_STORED_RECORD", None, integrity=True)) is False
        undo()
        assert env.preview.state is ContextPreviewState.LOADING  # nothing of it was shown
        assert w.banner_kind not in ("error", "refusal")


def test_a_reply_of_another_project_generation_is_refused(env: Env) -> None:
    w = env.window
    probe = Probe(w)
    with Held(w) as held:
        reply = held_current_request(env, held, probe)
        seq, generation, request = args_of(env)
        assert w._context_loaded(seq, generation - 1, request, reply.value) is False
        assert w._context_failed(seq, generation - 1, request, ErrorInfo("internal", "INTERNAL", None)) is False
        assert env.preview.state is ContextPreviewState.LOADING


def test_a_reply_for_another_quotation_or_another_anchor_is_refused(env: Env) -> None:
    w = env.window
    probe = Probe(w)
    with Held(w) as held:
        reply = held_current_request(env, held, probe, "a")
        seq, generation, request = args_of(env, "a")
        other = env.built.requests["b"]  # another quotation (and anchor)
        assert w._context_loaded(seq, generation, other, reply.value) is False
        moved = LoadQuotationContext(  # the same quotation but another anchor: the full typed anchor counts
            request.quotation_id, dataclasses.replace(request.anchor, end=CodePoint(request.anchor.end + 1))
        )
        assert w._context_loaded(seq, generation, moved, reply.value) is False
        assert w._context_failed(seq, generation, moved, ErrorInfo("refusal", "REFERENCE_NOT_FOUND", None)) is False
        rehashed = LoadQuotationContext(request.quotation_id, dataclasses.replace(request.anchor, text_sha256="0" * 64))
        assert w._context_loaded(seq, generation, rehashed, reply.value) is False
        assert env.preview.state is ContextPreviewState.LOADING


def test_a_reply_that_does_not_say_what_was_asked_is_never_displayed(env: Env) -> None:
    w = env.window
    probe = Probe(w)
    with Held(w) as held:
        held_current_request(env, held, probe, "a")
        w._on_reply(Reply(probe.ids[0], probe.requests[0], env.built.expected["b"], None))  # B's context for A
    assert env.preview.state is ContextPreviewState.FAILURE
    assert env.preview.message_text() == messages.CONTEXT_MISMATCH and env.preview.source_text() == ""
    assert PHRASES["b"] not in env.preview.body.toPlainText() and not env.preview.navigation_enabled
    w2 = env.window
    assert w2.banner_kind == "error" and w2.banner.text() == messages.CONTEXT_MISMATCH


# --- errors ----------------------------------------------------------------------------------------------------------


def test_a_current_ordinary_refusal_is_a_stale_reference_message_and_not_a_damage_warning(env: Env) -> None:
    w = env.window
    probe = Probe(w)
    error = ErrorInfo("refusal", "REVISION_MISMATCH", "text_sha256")  # the codes overlap with real damage
    with Held(w) as held:
        held_current_request(env, held, probe)
        w._on_reply(Reply(probe.ids[0], probe.requests[0], None, error))
    text = messages.context_error_text(error, error.reason)
    assert env.preview.state is ContextPreviewState.FAILURE and env.preview.message_text() == text
    assert messages.CONTEXT_STALE_REFERENCE in text and messages.CONTEXT_INTEGRITY not in text
    assert "REVISION_MISMATCH" in text and env.preview.source_text() == "" and not env.preview.navigation_enabled
    assert banner(w) == ("refusal", text)
    assert PHRASES["a"] not in text and env.preview.title_line.text() == cp.TITLE


def test_a_current_integrity_failure_clears_the_body_and_warns_without_unverified_text(env: Env) -> None:
    w = env.window
    probe = Probe(w)
    error = ErrorInfo("refusal", "REVISION_MISMATCH", "text_sha256", integrity=True)  # the very same code and reason
    with Held(w) as held:
        held_current_request(env, held, probe)
        w._on_reply(Reply(probe.ids[0], probe.requests[0], None, error))
    text = messages.context_error_text(error, error.reason)
    assert text != messages.context_error_text(dataclasses.replace(error, integrity=False), error.reason)
    assert env.preview.state is ContextPreviewState.FAILURE and env.preview.message_text() == text
    assert messages.CONTEXT_INTEGRITY in text and messages.CONTEXT_STALE_REFERENCE not in text
    assert env.preview.source_text() == "" and not env.preview.navigation_enabled
    assert PHRASES["a"] not in env.preview.body.toPlainText()  # the earlier body is gone, nothing unverified shown
    assert banner(w) == ("error", text) and w._context_shown is None
    assert "recuper" not in text.lower() and "repar" not in text.lower()  # no invented recovery


def test_an_internal_error_is_reported_as_such(env: Env) -> None:
    w = env.window
    probe = Probe(w)
    error = ErrorInfo("internal", "INTERNAL", "no_open_project")
    with Held(w) as held:
        held_current_request(env, held, probe)
        w._on_reply(Reply(probe.ids[0], probe.requests[0], None, error))
    assert env.preview.state is ContextPreviewState.FAILURE
    assert env.preview.message_text() == messages.context_error_text(error, error.reason)
    assert banner(w)[0] == "error" and "INTERNAL" in banner(w)[1]


def test_real_stored_damage_is_reported_as_an_integrity_failure_with_no_context(
    qapp: QApplication, window: MainWindow, prompts: FakePrompts, wait: Wait, tmp_path: Path
) -> None:
    fresh = build(tmp_path)
    e = Env(window, prompts, qapp, wait, fresh)
    e.open()
    fresh.raw(("UPDATE quotation SET text_snapshot = upper(text_snapshot) WHERE id = ?", (fresh.ids["a"],)))
    e.open_preview("a")
    assert e.preview.state is ContextPreviewState.FAILURE
    assert messages.CONTEXT_INTEGRITY in e.preview.message_text() and "SNAPSHOT_MISMATCH" in e.preview.message_text()
    assert e.preview.source_text() == "" and e.preview.body.toPlainText() == e.preview.message_text()
    assert window.banner_kind == "error" and not e.preview.navigation_enabled
    e.select("b")  # a healthy quotation of the same project still works
    e.expect_shown("b")


def test_the_message_texts_are_fixed_sentences_without_research_content(env: Env) -> None:
    for error in (
        ErrorInfo("refusal", "REFERENCE_NOT_FOUND", None),
        ErrorInfo("refusal", "INVALID_STORED_RECORD", None, integrity=True),
        ErrorInfo("refusal", "RANGE_OUT_OF_BOUNDS", None),
        ErrorInfo("internal", "INTERNAL", "x"),
    ):
        text = messages.context_error_text(error, error.reason)
        assert f"({error.code})" in text
        assert all(p not in text for p in PHRASES.values())
    assert messages.BUSY["LoadQuotationContext"]


# --- selection, retrieval and project lifecycle ----------------------------------------------------------------------


def test_browsing_the_list_with_the_preview_open_updates_the_context_and_keeps_the_focus_on_the_list(env: Env) -> None:
    w = env.window
    env.open_preview("a")
    env.focus_list()
    seen = []
    for _ in range(3):
        QTest.keyClick(env.coded, Qt.Key.Key_Down)
        env.idle()
        key = env.selected()
        assert key is not None
        env.expect_shown(key)
        seen.append(key)
        assert env.window.focusWidget() is env.coded  # ordinary browsing never steals the focus
    assert len(set(seen)) == 3 and env.on_context_page()
    assert w._context_origin is env.coded


def test_no_selection_clears_the_old_context_and_shows_the_empty_state(env: Env) -> None:
    w = env.window
    env.open_preview("a")
    env.coded.setCurrentRow(-1)
    env.idle()
    assert env.preview.state is ContextPreviewState.EMPTY and env.preview.source_text() == ""
    assert PHRASES["a"] not in env.preview.body.toPlainText() and not env.preview.navigation_enabled
    assert w._context_shown is None and w._context_wanted is None


def test_a_reply_still_on_its_way_is_dropped_when_the_selection_disappears(env: Env) -> None:
    w = env.window
    probe = Probe(w)
    with Held(w) as held:
        reply = held_current_request(env, held, probe)
        env.coded.setCurrentRow(-1)
        assert env.preview.state is ContextPreviewState.EMPTY
        w._on_reply(reply)
    assert env.preview.state is ContextPreviewState.EMPTY and env.preview.source_text() == ""
    assert (probe.ids[0], "LoadQuotationContext", "discarded") in w.request_log


def test_changing_the_selected_code_empties_the_preview(env: Env) -> None:
    w = env.window
    env.open_preview("a")
    assert w.codes.select_code(env.built.other_code)  # a code without quotations
    env.wait(lambda: w.idle and env.coded.count() == 0)
    assert env.preview.state is ContextPreviewState.EMPTY and env.on_context_page()
    assert w.codes.select_code(env.built.code)  # back: the list is refilled, nothing is selected, nothing is shown
    env.wait(lambda: w.idle and env.coded.count() == len(env.built.ids))
    env.settle()
    assert env.coded.currentItem() is None and env.preview.state is ContextPreviewState.EMPTY


def test_toggling_include_subcodes_empties_the_preview_and_asks_for_nothing_without_a_selection(env: Env) -> None:
    w = env.window
    env.open_preview("a")
    probe = Probe(w)
    w.include_subcodes.setChecked(True)
    env.wait(lambda: w.idle and env.coded.count() == len(env.built.ids))
    env.settle()
    assert env.preview.state is ContextPreviewState.EMPTY and probe.requests == []


def test_a_retrieval_filter_change_empties_the_preview_and_the_old_context_never_comes_back(env: Env) -> None:
    w = env.window
    probe = Probe(w)
    with Held(w) as held:
        reply = held_current_request(env, held, probe, "a")
        w._apply_retrieval_filter(RetrievalFilter.of({env.built.documents["a"]}))  # clears the list and the selection
        assert env.preview.state is ContextPreviewState.EMPTY
        w._on_reply(reply)  # the context of the old criteria arrives late
        assert env.preview.state is ContextPreviewState.EMPTY
        env.wait(lambda: len(held.of("LoadFilteredCodeRetrieval")) == 1)
        w._on_reply(held.of("LoadFilteredCodeRetrieval")[0])
    env.wait(lambda: w.idle)
    env.settle()
    assert env.preview.state is ContextPreviewState.EMPTY and env.coded.count() == len(KEYS_A)
    w.clear_retrieval_filter()
    env.wait(lambda: w.idle and env.coded.count() == len(env.built.ids))
    assert env.preview.state is ContextPreviewState.EMPTY and len(probe.requests) == 1


def test_a_metadata_change_that_refreshes_the_retrieval_invalidates_the_context(env: Env) -> None:
    w = env.window
    w._apply_retrieval_filter(RetrievalFilter.of({env.built.documents["a"]}))
    env.wait(lambda: w.idle and env.coded.count() == len(KEYS_A))
    env.open_preview("a")
    env.expect_shown("a")
    w._retrieval_inputs_changed()  # what a successful group or attribute change calls
    assert env.preview.state is ContextPreviewState.EMPTY and w._context_shown is None
    env.wait(lambda: w.idle)
    env.settle()
    assert env.preview.state is ContextPreviewState.EMPTY  # the list was refilled without a selection


def test_a_refresh_that_keeps_the_selection_with_blocked_signals_asks_again_after_the_state_is_committed(
    env: Env,
) -> None:
    w = env.window
    env.open_preview("a")
    env.expect_shown("a")
    probe = Probe(w)
    changed: list[int] = []
    env.coded.currentItemChanged.connect(lambda *_a: changed.append(1))
    document, quotation = env.built.documents["a"], env.built.ids["a"]
    w._refresh_codings(document, quotation)  # what a coding change calls: the retrieval is loaded again
    env.wait(lambda: w.idle)
    env.settle()
    assert changed == []  # _fill_coded restored the selection with its signals blocked ...
    assert probe.requests == [env.built.requests["a"]]  # ... and the context was asked for again, once
    env.expect_shown("a")
    assert env.selected() == "a"


def test_a_coding_change_that_removes_the_selected_quotation_from_the_list_empties_the_preview(
    qapp: QApplication, window: MainWindow, prompts: FakePrompts, wait: Wait, tmp_path: Path
) -> None:
    fresh = build(tmp_path)
    e = Env(window, prompts, qapp, wait, fresh)
    e.open()
    e.open_preview("e")
    e.expect_shown("e")
    fresh.raw(("DELETE FROM coding WHERE quotation_id = ?", (fresh.ids["e"],)))  # as if the coding was removed
    window._refresh_codings(fresh.documents["a"], fresh.ids["e"])
    wait(lambda: window.idle and e.coded.count() == len(fresh.ids) - 1)
    e.settle()
    assert e.selected() is None and e.preview.state is ContextPreviewState.EMPTY
    assert e.preview.source_text() == "" and window._context_shown is None


def test_the_retrieval_details_still_close_themselves_while_the_context_page_is_open(env: Env) -> None:
    w = env.window
    env.open_preview("a")
    dialog = _RetrievalDetailsDialog(w, "Detalles", "texto")
    dialog.show()
    w._retrieval_details_showing = True
    assert dialog.isVisible()
    w.include_subcodes.setChecked(True)  # the retrieval changes under the open details
    assert not dialog.isVisible()
    w._retrieval_details_showing = False
    env.wait(lambda: w.idle)
    assert env.preview.state is ContextPreviewState.EMPTY


def test_the_navigator_filter_is_not_coupled_to_the_context(env: Env) -> None:
    w = env.window
    env.open_preview("a")
    before = (w._filter, w._visible_ids, w._retrieval_filter)
    env.select("b")
    env.expect_shown("b")
    assert (w._filter, w._visible_ids, w._retrieval_filter) == before


def test_closing_the_project_with_a_request_outstanding_resets_everything(env: Env) -> None:
    w = env.window
    env.focus_list()
    env.select("big")
    alt_enter(env.coded)  # the request is on its way
    w.action_close.trigger()
    env.wait(lambda: w.idle and not w._project_open)
    env.settle()
    assert env.preview.state is ContextPreviewState.EMPTY and env.preview.source_text() == ""
    assert not env.on_context_page() and w._context_wanted is None and w._context_shown is None
    assert w._context_origin is None and not in_flight(w)
    assert w.banner_kind == "info" and w.banner.text() == "Proyecto cerrado."  # no error banner from the late reply


def test_a_reply_delivered_after_the_close_reply_is_discarded_and_the_slot_is_not_stuck(
    env: Env, prompts: FakePrompts, built_project: Built
) -> None:
    w = env.window
    probe = Probe(w)
    generation = w._generation
    with Held(w) as held:
        reply = held_current_request(env, held, probe, "a")
        w.close_project()
        env.wait(lambda: len(held.of("CloseProject")) == 1)
        w._on_reply(held.of("CloseProject")[0])  # the close is applied first ...
        assert not w._project_open and env.preview.state is ContextPreviewState.EMPTY
        w._on_reply(reply)  # ... and the context reply of the previous generation after it
        assert env.preview.state is ContextPreviewState.EMPTY and banner(w) == ("info", "Proyecto cerrado.")
        assert not in_flight(w) and (probe.ids[0], "LoadQuotationContext", "discarded") in w.request_log
    env.settle()
    assert w._generation > generation
    env.open()  # reopened: a new generation, and the preview works (the single-flight slot is free)
    assert w._generation > generation + 1 and env.preview.state is ContextPreviewState.EMPTY
    env.open_preview("b")
    env.expect_shown("b")


def test_reopening_a_different_project_never_shows_the_previous_projects_context(
    env: Env, qapp: QApplication, tmp_path: Path
) -> None:
    w = env.window
    other = build(tmp_path / "otro", filler="otro relleno distinto " * 30, name="otro.aspicio")
    env.open_preview("a")
    first_generation = w._generation
    old_text = env.preview.source_text()
    w.action_close.trigger()
    env.wait(lambda: w.idle and not w._project_open)
    assert env.preview.source_text() == "" and not env.on_context_page()
    env.built = other
    env.open(other)
    assert w._generation > first_generation
    env.open_preview("a")
    env.expect_shown("a")
    assert env.preview.source_text() != old_text  # the other project's own text


def test_leaving_the_context_page_invalidates_the_requests_still_on_their_way(env: Env) -> None:
    w = env.window
    probe = Probe(w)
    with Held(w) as held:
        reply = held_current_request(env, held, probe, "a")
        before = banner(w)
        QTest.keyClick(env.preview.body, Qt.Key.Key_Escape)  # back to the attributes
        assert not env.on_context_page() and env.preview.state is ContextPreviewState.EMPTY
        w._on_reply(reply)  # the obsolete reply
        w._show_context_page()  # shown again as it is: empty, and nothing is asked for
        assert env.preview.state is ContextPreviewState.EMPTY and env.preview.source_text() == ""
        assert len(probe.requests) == 1 and banner(w) == before
        w._show_attributes_page()
    env.idle()
    assert probe.requests == [env.built.requests["a"]]


# --- focus and keyboard ----------------------------------------------------------------------------------------------


def test_escape_returns_to_the_attributes_and_the_focus_to_the_list_that_opened_the_preview(env: Env) -> None:
    w = env.window
    env.open_preview("mid")
    probe = Probe(w)
    before = project_bytes(env.built.path)
    assert env.window.focusWidget() is env.preview.body
    QTest.keyClick(env.preview.body, Qt.Key.Key_Escape)
    env.idle()
    assert not env.on_context_page() and w.bottom_stack.currentWidget() is w.attribute_panel
    assert env.window.focusWidget() is env.coded and env.selected() == "mid"
    assert env.preview.state is ContextPreviewState.EMPTY and probe.requests == []
    assert w._target is None and w.documents.currentRow() == -1  # nothing was navigated
    assert project_bytes(env.built.path) == before and w._context_origin is None


def test_escape_works_from_every_control_of_the_preview_and_the_back_button_does_the_same(env: Env) -> None:
    for how in ("go", "back", "button"):
        env.open_preview("a")
        if how == "go":
            env.preview.go_button.setFocus(Qt.FocusReason.OtherFocusReason)
            QTest.keyClick(env.preview.go_button, Qt.Key.Key_Escape)
        elif how == "back":
            env.preview.back_button.setFocus(Qt.FocusReason.OtherFocusReason)
            QTest.keyClick(env.preview.back_button, Qt.Key.Key_Escape)
        else:
            env.preview.back_button.click()
        env.idle()
        assert not env.on_context_page() and env.window.focusWidget() is env.coded, how
        assert env.selected() == "a"


def test_escape_is_scoped_to_the_preview(env: Env) -> None:
    env.open_preview("a")
    env.focus_list()
    QTest.keyClick(env.coded, Qt.Key.Key_Escape)  # focus on the list: nothing happens
    env.idle()
    assert env.on_context_page()
    env.expect_shown("a")


def test_if_the_originating_list_is_no_longer_usable_the_focus_goes_to_a_visible_control(env: Env) -> None:
    w = env.window
    env.open_preview("a")
    env.coded.setEnabled(False)
    QTest.keyClick(env.preview.body, Qt.Key.Key_Escape)
    env.settle()
    assert not env.on_context_page()
    focus = env.window.focusWidget()
    assert focus is w.attributes and focus.isVisible() and focus.isEnabled()
    env.coded.setEnabled(True)


def test_without_an_origin_the_return_goes_to_the_attributes_as_before(env: Env) -> None:
    w = env.window
    w._show_context_page()
    env.preview.focus_text()
    env.settle()
    QTest.keyClick(env.preview.body, Qt.Key.Key_Escape)
    env.settle()
    assert not env.on_context_page() and env.window.focusWidget() is w.attributes


def test_closing_the_project_from_the_preview_leaves_the_focus_on_a_visible_control(env: Env) -> None:
    w = env.window
    env.open_preview("a")
    w.action_close.trigger()
    env.wait(lambda: w.idle and not w._project_open)
    env.settle()
    focus = env.window.focusWidget()
    assert not env.on_context_page() and focus is not None and focus.isVisible()
    assert env.preview.state is ContextPreviewState.EMPTY


def test_shift_tab_from_the_text_reaches_the_list_without_closing_the_preview_and_arrows_then_browse(env: Env) -> None:
    w = env.window
    env.open_preview("a")
    assert env.window.focusWidget() is env.preview.body
    QTest.keyClick(env.preview.body, Qt.Key.Key_Backtab)
    env.settle()
    assert env.window.focusWidget() is env.coded and env.on_context_page()  # the path back, preview still open
    assert env.selected() == "a"
    QTest.keyClick(env.coded, Qt.Key.Key_Down)
    env.idle()
    key = env.selected()
    assert key is not None and key != "a"
    env.expect_shown(key)
    assert env.window.focusWidget() is env.coded
    QTest.keyClick(env.coded, Qt.Key.Key_Tab)  # and forward again, into the preview's text
    env.settle()
    assert env.window.focusWidget() is w.context_preview.body


def test_tab_order_inside_the_preview_follows_the_text_then_the_two_buttons(env: Env) -> None:
    env.open_preview("a")
    order = []
    for _ in range(3):
        focus = env.window.focusWidget()
        assert focus is not None
        QTest.keyClick(focus, Qt.Key.Key_Tab)
        env.settle()
        order.append(env.window.focusWidget())
    assert order[0] is env.preview.go_button and order[1] is env.preview.back_button
    assert order[2] not in (env.preview.body, env.preview.go_button, env.preview.back_button)  # leaves the preview


def test_a_historical_preview_skips_the_disabled_go_button_on_the_way(env: Env) -> None:
    env.open_preview("old")
    QTest.keyClick(env.preview.body, Qt.Key.Key_Tab)
    env.settle()
    assert env.window.focusWidget() is env.preview.back_button


# --- navigation ------------------------------------------------------------------------------------------------------


def test_go_to_the_quotation_uses_the_existing_id_based_navigation_for_a_current_revision(env: Env) -> None:
    w = env.window
    env.open_preview("new")
    assert env.preview.navigation_enabled and w.documents.currentRow() == -1
    env.preview.go_button.click()
    env.wait(lambda: w.idle and w._binding is not None and w._binding.document_id == env.built.documents["b"])
    env.settle()
    assert w.documents.currentItem().data(ID_ROLE) == env.built.documents["b"]
    assert w.document_quotations.currentItem().data(ID_ROLE) == env.built.ids["new"]
    assert env.on_context_page()  # the preview stays where it is
    env.expect_shown("new")
    assert env.selected() == "new"


def test_go_is_refused_unless_the_context_on_screen_is_still_the_current_selection(env: Env) -> None:
    w = env.window
    env.open_preview("a")
    shown = w._context_shown
    assert shown is not None
    for attribute in ("_context_seq", "_generation"):
        setattr(w, attribute, getattr(w, attribute) + 1)
        w._go_to_context_quotation()
        env.settle()
        assert w.documents.currentRow() == -1 and w._target is None
        w._context_shown = shown
        w._context_seq = shown.seq
        w._generation = shown.generation
    env.select("b", idle=False)  # another selection: what is shown is loading, not b's context
    w._context_shown = shown
    w._go_to_context_quotation()
    env.idle()
    assert w.documents.currentRow() == -1
    assert w._context_shown is None or w._context_shown.request == env.built.requests["b"]


def test_go_is_refused_when_only_the_selection_differs_from_the_context_on_screen(env: Env) -> None:
    w = env.window
    env.open_preview("a")
    assert w._context_shown is not None
    env.coded.blockSignals(True)  # the selection moves without any signal: sequence and generation stay current
    env.coded.setCurrentRow(env.row("new"))
    env.coded.blockSignals(False)
    assert w._context_target() == env.built.requests["new"] and w._context_shown.request == env.built.requests["a"]
    w._go_to_context_quotation()
    env.idle()
    assert w.documents.currentRow() == -1 and w._target is None


def test_the_attribute_page_switch_itself_invalidates_what_the_context_page_wanted(env: Env) -> None:
    w = env.window
    probe = Probe(w)
    with Held(w) as held:
        held_current_request(env, held, probe, "a")
        w._show_attributes_page()  # as the project close does: no Escape handler involved
        w._show_context_page()
        assert env.preview.state is ContextPreviewState.EMPTY  # not the loading state of the abandoned request
        assert w._context_wanted is None and w._context_origin is None and w._context_shown is None
        w._on_reply(context_replies(held)[0])
    assert env.preview.state is ContextPreviewState.EMPTY and len(probe.requests) == 1


def test_go_is_refused_while_the_preview_holds_no_verified_context(env: Env) -> None:
    w = env.window
    w._show_context_page()
    w._go_to_context_quotation()
    env.preview.go_to_quotation_requested.emit()
    env.idle()
    assert w.documents.currentRow() == -1 and w._target is None


# --- nothing is written, nothing is logged ---------------------------------------------------------------------------


def test_the_whole_flow_writes_nothing_to_the_project(env: Env) -> None:
    path = env.built.path
    names = sorted(p.name for p in path.parent.iterdir())
    before = project_bytes(path)
    for key in env.built.ids:
        env.open_preview(key)
        QTest.keyClick(env.preview.body, Qt.Key.Key_Escape)
        env.idle()
    env.open_preview("a")
    w = env.window
    w.include_subcodes.setChecked(True)
    env.wait(lambda: w.idle)
    w.action_close.trigger()
    env.wait(lambda: w.idle and not w._project_open)
    assert project_bytes(path) == before and sorted(p.name for p in path.parent.iterdir()) == names


def test_requests_and_logs_carry_no_research_text(env: Env, caplog: pytest.LogCaptureFixture) -> None:
    w = env.window
    with caplog.at_level(logging.DEBUG):
        for key in ("a", "b", "big"):
            env.open_preview(key)
    assert w.request_log and all(isinstance(entry, tuple) and len(entry) == 3 for entry in w.request_log)
    blob = repr(w.request_log) + caplog.text + w.banner.text() + w.busy_indicator.text()
    assert all(phrase not in blob for phrase in PHRASES.values())
    assert any(name == "LoadQuotationContext" for _i, name, _s in w.request_log)


def test_the_busy_label_of_a_context_request_is_its_own_short_text(env: Env) -> None:
    w = env.window
    env.select("a")
    with Held(w) as held:
        env.focus_list()
        alt_enter(env.coded)
        env.wait(lambda: len(context_replies(held)) == 1)
        env.settle()
        assert w.busy_indicator.text() == messages.BUSY["LoadQuotationContext"]
        deliver_all(env, held)
    assert w.busy_indicator.text() == ""


# --- geometry --------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("size", SIZES)
def test_showing_a_live_context_changes_no_geometry_of_the_window(
    window: MainWindow,
    qapp: QApplication,
    prompts: FakePrompts,
    wait: Wait,
    built_project: Built,
    size: tuple[int, int],
) -> None:
    e = Env(window, prompts, qapp, wait, built_project)
    e.open()
    window.resize(*size)
    settle(qapp)
    # A busy label in the header widens the window's minimum width, and a window never shrinks again by itself
    # (offscreen, at the smallest sizes). The longest existing read label (the code retrieval's) is shown at this
    # size first, so both states compared below have seen it; the context label is shorter (checked by the A7 tests).
    window._reload_coded(built_project.code)
    e.idle()
    e.select("big")
    before = geometry(window)
    e.open_preview("big")
    e.expect_shown("big")
    on_context = geometry(window)
    assert on_context == before  # window, hints, viewport, coded list, splitters and bottom area: all identical
    for key in ("mid", "cjk", "old"):
        e.select(key)
        e.expect_shown(key)
        assert geometry(window) == before
    QTest.keyClick(e.preview.body, Qt.Key.Key_Escape)
    e.idle()
    assert geometry(window) == before
