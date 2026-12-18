"""Stage A10.3: central Search tab (index 3), KWIC table, scope filter, jump-to-offset & native Windows UI QA.

Covers:
1. Central tab index 3 (``B\u00fasqueda``), non-closable, ``Ctrl+Shift+F`` and ``Ctrl+F``, calm no-project empty state,
   and zero extra startup requests on ``OpenProject``.
2. Minimum geometry (``<= 479 x 545`` natively), ``len(QSplitter) == 2``, zero geometry/splitter jump across all 4 tabs
   at ``(1024, 576)``, ``(1100, 520)``, ``(1280, 720)``, and ``BUSY["LoadSearchResults"]`` width budget.
3. J3 Spanish accent-insensitive search (``soberania`` -> ``soberan\u00eda``), NFD ``cafe\u0301``, astral emoji,
   toggles (Ignorar tildes / Distinguir may\u00fasculas / Palabra completa), 5-column KWIC table formatting and
   single-line sanitization, and inline query validation.
4. Jump-to-document-offset (``Enter``, double-click, ``Ir al texto``) across documents including post-astral/post-NFD,
   late offsets in long documents, documents excluded by the ``Documentos`` navigator filter, immediate one-click
   ``action_quote`` + ``action_quote_code``, ``HIGHLIGHT_SEARCH`` lifecycle, and fail-closed ``SEARCH_HIT_STALE``
   refusal on revision mismatch.
5. Strict latest-request-wins (``Held`` pattern), pagination (``Cargar m\u00e1s\u2026``), ``RetrievalFilterDialog``
   scope filter + modal focus restoration (``A9.3c.3.2``), scope reconciliation on metadata changes, keyboard-only
   traversal with no focus loops, and project-close cancellation.
6. Privacy sentinel test: query, document name, matched text, and KWIC snippet never leak to ``request_log``,
   ``status_label``, ``busy_indicator``, ``banner``, or ``ErrorInfo``.

Runs offscreen by default and natively with ``ASPICIOQDA_UI_TEST_PLATFORM=windows``. Synthetic data only.
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFontMetrics, QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QSplitter, QTabWidget, QToolBar
from tests.ui.test_ui_attributes import Held

from aspicioqda.app import attributes, commands, groups
from aspicioqda.app.search import SearchHit
from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.domain.document_filter import AttributeCondition, DocumentFilter
from aspicioqda.domain.ids import AttributeId, CodeId, DocumentGroupId, DocumentId, RevisionId, new_id
from aspicioqda.domain.offsets import CodePoint, CpRange
from aspicioqda.domain.retrieval_filter import RetrievalFilter
from aspicioqda.domain.search import DEFAULT_SEARCH_LIMIT, SearchQuery
from aspicioqda.text.context import ContextSide, SideStatus, SplitStatus
from aspicioqda.ui import messages
from aspicioqda.ui.filter_dialog import RetrievalFilterDialog
from aspicioqda.ui.main_window import HIGHLIGHT_SEARCH, ID_ROLE, MainWindow
from aspicioqda.ui.search_panel import HIT_ROLE, MATCH_TINT
from aspicioqda.ui.worker import ErrorInfo, LoadSearchResults

from .conftest import FakePrompts

type Wait = Callable[[Callable[[], bool]], None]

NATIVE = os.environ.get("ASPICIOQDA_UI_TEST_PLATFORM", "offscreen") == "windows"
SIZES = [(1024, 576), (1100, 520), (1280, 720)]

SENTINEL_DOC = "SENTINEL_SEARCH_DOC_A103"
SENTINEL_QUERY = "SENTINEL_QUERY_TOKEN_A103"
SENTINEL_LEFT = "SENTINEL_LEFT_CTX_A103"
SENTINEL_RIGHT = "SENTINEL_RIGHT_CTX_A103"

DOC_A_TEXT = (
    "Pre\u00e1mbulo legislativo.\n"
    "La soberan\u00eda nacional reside en el pueblo y su Soberan\u00eda es inalienable.\n"
    "Discusi\u00f3n sobre cafe\u0301 \U0001f680 \U0001f469\u200d\U0001f52c y soberan\u00eda alimentaria.\n"
    f"{SENTINEL_LEFT} {SENTINEL_QUERY} {SENTINEL_RIGHT}\n"
    "L\u00ednea con salto\u2028separador y soberan\u00eda parcial: autosoberan\u00eda."
)
DOC_B_TEXT = (
    "Comunicado de prensa.\n"
    "Resumen inicial sin coincidencias.\n"
    + ("P\u00e1rrafo extenso de relleno para desplazamiento en el visor del documento. " * 25 + "\n") * 12
    + "Cierre \U0001f600 cafe\u0301 tard\u00edo sobre SOBERAN\u00cdA territorial y presupuesto."
)


@dataclass(frozen=True, slots=True)
class Built:
    path: Path
    doc_a: DocumentId
    doc_b: DocumentId
    code_discurso: CodeId
    group_leyes: DocumentGroupId
    group_prensa: DocumentGroupId
    attr_tipo: AttributeId


def build_project(folder: Path) -> Built:
    project_path = folder / "a103_search.aspicio"
    opened = ProjectSession.create(project_path, project_name="Proyecto A103", author_name="Investigadora")
    assert isinstance(opened, SessionOpened)
    session = opened.session
    try:
        file_a = folder / "ley.txt"
        file_a.write_text(DOC_A_TEXT, encoding="utf-8")
        file_b = folder / "prensa.md"
        file_b.write_text(DOC_B_TEXT, encoding="utf-8")

        imp_a = commands.import_text_document(session, file_a, name=SENTINEL_DOC)
        imp_b = commands.import_text_document(session, file_b, name="Comunicado Prensa")

        code_discurso = commands.create_code(session, "Soberan\u00eda discursiva")
        group_leyes = groups.create_document_group(session, "Leyes")
        groups.set_group_members(session, group_leyes, expected_members=(), members=(imp_a.document_id,))
        group_prensa = groups.create_document_group(session, "Prensa")
        groups.set_group_members(session, group_prensa, expected_members=(), members=(imp_b.document_id,))

        attr_tipo = attributes.create_attribute(session, "Tipo", "text")
        attributes.set_document_attributes(session, imp_a.document_id, expected_values={}, changes={attr_tipo: "Ley"})
        attributes.set_document_attributes(
            session, imp_b.document_id, expected_values={}, changes={attr_tipo: "Comunicado"}
        )

        return Built(
            path=project_path,
            doc_a=imp_a.document_id,
            doc_b=imp_b.document_id,
            code_discurso=code_discurso,
            group_leyes=group_leyes,
            group_prensa=group_prensa,
            attr_tipo=attr_tipo,
        )
    finally:
        session.close()


def settle(qapp: QApplication, count: int = 5) -> None:
    for _ in range(count):
        qapp.processEvents()


def activate_window(window: MainWindow, qapp: QApplication) -> None:
    window.activateWindow()
    for _ in range(25):
        settle(qapp, 2)
        if QApplication.activeWindow() is window:
            return
        QTest.qWait(15)


def open_built(window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, built: Built) -> None:
    window.resize(1280, 720)
    window.show()
    prompts.open = built.path
    window.action_open.trigger()
    wait(lambda: window.idle and window.documents.count() == 2 and window.codes.code_count() == 1)
    settle(qapp)


def splitters_of(window: MainWindow) -> tuple[QSplitter, QSplitter]:
    central = window.centralWidget()
    assert central is not None
    found = central.findChildren(QSplitter)
    assert len(found) == 2
    return found[0], found[1]


def u16_offset(text: str, cp_index: int) -> int:
    return len(text[:cp_index].encode("utf-16-le")) // 2


def hit_at(window: MainWindow, row: int) -> SearchHit:
    item = window.search_panel.results_table.item(row, 0)
    assert item is not None
    hit = item.data(HIT_ROLE)
    assert isinstance(hit, SearchHit)
    return hit


# --- 1. Central tab placement, shortcuts, empty state & zero startup overhead ---------------------------------------


def test_central_search_tab_shortcuts_empty_state_and_zero_startup_requests(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    window.resize(1280, 720)
    window.show()
    activate_window(window, qapp)

    assert isinstance(window.center_tabs, QTabWidget)
    assert not window.center_tabs.tabsClosable()
    assert window.center_tabs.count() == 5
    assert window.center_tabs.widget(0) is window.text_view
    assert window.center_tabs.tabText(0) == messages.DOCUMENT_TAB_TITLE
    assert window.center_tabs.widget(1) is window.retrieval_panel
    assert window.center_tabs.tabText(1) == messages.RETRIEVAL_TAB_TITLE
    assert window.center_tabs.widget(2) is window.memos_panel
    assert window.center_tabs.tabText(2) == messages.MEMOS_TAB_TITLE
    assert window.center_tabs.widget(3) is window.search_panel
    assert window.center_tabs.tabText(3) == messages.SEARCH_TAB_TITLE
    assert window.center_tabs.widget(4) is window.comparison_panel
    assert window.center_tabs.tabText(4) == messages.COMPARISON_TAB_TITLE

    # Discoverable menu entry exposes both Ctrl+Shift+F and Ctrl+F.
    assert window.action_show_search in window.search_menu.actions()
    shortcut_strings = [s.toString() for s in window.action_show_search.shortcuts()]
    assert "Ctrl+Shift+F" in shortcut_strings
    assert "Ctrl+F" in shortcut_strings

    # Calm empty state with no project open; Ctrl+Shift+F opens tab 3 without submitting requests.
    window.text_view.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp)
    QTest.keyClick(
        window.text_view,
        Qt.Key.Key_F,
        Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
    )
    settle(qapp)
    assert window.center_tabs.currentIndex() == 3
    assert window.is_search_tab_active()
    assert window.search_panel.state_label.text() == messages.SEARCH_EMPTY_NO_PROJECT
    assert not window.search_panel.query_edit.isEnabled()
    assert not window.search_panel.search_button.isEnabled()
    assert not window.search_panel.go_to_button.isEnabled()
    assert not window.search_panel.load_more_button.isVisible()
    assert window.request_log == []

    # Open project: returns to Documento tab 0 and submits ZERO search or search-options requests on startup.
    built = build_project(tmp_path)
    prompts.open = built.path
    window.action_open.trigger()
    wait(lambda: window.idle and window.documents.count() == 2)
    assert window.center_tabs.currentIndex() == 0
    startup_types = [entry[1] for entry in window.request_log]
    assert "LoadSearchResults" not in startup_types
    assert "LoadRetrievalFilterOptions" not in startup_types

    # Ctrl+F switches to tab 3 and focuses the query box.
    window.text_view.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp)
    QTest.keyClick(window.text_view, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
    settle(qapp)
    assert window.center_tabs.currentIndex() == 3
    assert window.is_search_tab_active()
    assert window.search_panel.query_edit.isEnabled()
    assert window.focusWidget() is window.search_panel.query_edit
    assert window.search_panel.state_label.text() == messages.SEARCH_EMPTY_PROMPT


# --- 2. Geometry, splitter count, 4-tab stability & BUSY width budget -----------------------------------------------


@pytest.mark.parametrize("size", SIZES)
def test_minimum_geometry_splitter_count_four_tab_stability_and_busy_width(
    window: MainWindow,
    prompts: FakePrompts,
    qapp: QApplication,
    wait: Wait,
    tmp_path: Path,
    size: tuple[int, int],
) -> None:
    window.resize(*size)
    window.show()
    settle(qapp)

    # Zero internal QSplitter or QToolBar inside SearchPanel; main window still has exactly 2 splitters.
    assert not window.search_panel.findChildren(QSplitter)
    assert not window.search_panel.findChildren(QToolBar)
    outer, inner = splitters_of(window)

    initial_hint = window.minimumSizeHint()
    if NATIVE:
        assert initial_hint.width() <= 479, initial_hint
        assert initial_hint.height() <= 545, initial_hint
    else:
        assert initial_hint.height() <= 572, initial_hint

    # BUSY["LoadSearchResults"] stays within the pre-A7 LoadCodeRetrieval pixel budget.
    metrics = QFontMetrics(window.busy_indicator.font())
    assert metrics.horizontalAdvance(messages.BUSY["LoadSearchResults"]) <= metrics.horizontalAdvance(
        messages.BUSY["LoadCodeRetrieval"]
    )

    built = build_project(tmp_path)
    prompts.open = built.path
    window.action_open.trigger()
    wait(lambda: window.idle and window.documents.count() == 2)
    window.resize(*size)
    settle(qapp)

    baseline = (window.size(), window.minimumSizeHint(), tuple(outer.sizes()), tuple(inner.sizes()))
    for idx in (1, 2, 3, 0, 3):
        window.center_tabs.setCurrentIndex(idx)
        settle(qapp)
        current = (window.size(), window.minimumSizeHint(), tuple(outer.sizes()), tuple(inner.sizes()))
        assert current == baseline, (idx, current, baseline)


# --- 3. J3 Spanish accent-insensitive search, toggles, KWIC formatting & inline validation -------------------------


def test_j3_spanish_search_toggles_kwic_table_and_inline_validation(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build_project(tmp_path)
    open_built(window, prompts, qapp, wait, built)
    window.show_search_tab(focus_query=True)

    # Inline validation refuses empty, blank, too-long, and combining-mark-only queries with zero worker requests.
    log_before = len(window.request_log)
    for bad in ("", "   \t ", "a" * 501, "\u0301"):
        window.search_panel.query_edit.setText(bad)
        window.search_panel.search_button.click()
        settle(qapp, 2)
        assert window.banner_kind == "refusal"
        assert window.search_panel.results_table.rowCount() == 0
    assert len(window.request_log) == log_before

    # Default search: ignore_diacritics=True, case_sensitive=False, whole_word=False.
    # "soberania" matches 5 occurrences in doc_a (including autosoberan\u00eda) + 1 in doc_b (SOBERAN\u00cdA) = 6 hits.
    window.search_panel.query_edit.setText("soberania")
    QTest.keyClick(window.search_panel.query_edit, Qt.Key.Key_Return)
    wait(lambda: window.idle and window.search_panel.results_table.rowCount() == 6)

    table = window.search_panel.results_table
    assert table.columnCount() == 5
    headers = []
    for c in range(5):
        header_item = table.horizontalHeaderItem(c)
        assert header_item is not None
        headers.append(header_item.text())
    assert headers == list(messages.SEARCH_COLUMNS)
    assert "6 coincidencias" in window.search_panel.summary_label.text()
    assert "2 documentos" in window.search_panel.summary_label.text()

    # Check KWIC formatting: left context right-aligned, match bold + tinted, single-line sanitized, verbatim DTO.
    for row in range(table.rowCount()):
        doc_item = table.item(row, 0)
        left_item = table.item(row, 1)
        match_item = table.item(row, 2)
        right_item = table.item(row, 3)
        pos_item = table.item(row, 4)
        assert doc_item is not None and left_item is not None and match_item is not None
        assert right_item is not None and pos_item is not None
        hit = doc_item.data(HIT_ROLE)
        assert isinstance(hit, SearchHit)
        assert left_item.textAlignment() & Qt.AlignmentFlag.AlignRight
        assert match_item.font().bold()
        assert match_item.background().color() == MATCH_TINT
        reference = messages.quotation_reference_text(hit.document_number, hit.hit_number)
        assert pos_item.text() == reference
        assert pos_item.toolTip() == messages.quotation_position_tooltip(reference, hit.anchor.start, hit.anchor.end)
        for cell in (doc_item, left_item, match_item, right_item):
            for sep in ("\n", "\r", "\u2028", "\u2029"):
                assert sep not in cell.text()

    # Whole-word toggle excludes "autosoberan\u00eda" -> 5 hits.
    window.search_panel.whole_word_check.setChecked(True)
    window.search_panel.search_button.click()
    wait(lambda: window.idle and window.search_panel.results_table.rowCount() == 5)

    # Case-sensitive toggle with exact uppercase "SOBERAN\u00cdA" matches only doc_b (1 hit).
    window.search_panel.whole_word_check.setChecked(False)
    window.search_panel.case_sensitive_check.setChecked(True)
    window.search_panel.ignore_diacritics_check.setChecked(False)
    window.search_panel.query_edit.setText("SOBERAN\u00cdA")
    window.search_panel.search_button.click()
    wait(lambda: window.idle and window.search_panel.results_table.rowCount() == 1)
    only_hit = window.search_panel.selected_hit()
    assert only_hit is not None and only_hit.document_id == built.doc_b

    # NFD cafe\u0301 matched by plain ASCII "cafe" when ignore_diacritics=True (found in both doc_a and doc_b).
    window.search_panel.case_sensitive_check.setChecked(False)
    window.search_panel.ignore_diacritics_check.setChecked(True)
    window.search_panel.query_edit.setText("cafe")
    window.search_panel.search_button.click()
    wait(lambda: window.idle and window.search_panel.results_table.rowCount() == 2)
    matched_texts = [hit_at(window, r).matched_text for r in range(2)]
    assert all(m == "cafe\u0301" for m in matched_texts)

    # Astral emoji search matches exact emoji code point.
    window.search_panel.query_edit.setText("\U0001f680")
    window.search_panel.search_button.click()
    wait(lambda: window.idle and window.search_panel.results_table.rowCount() == 1)
    emoji_hit = window.search_panel.selected_hit()
    assert emoji_hit is not None and emoji_hit.matched_text == "\U0001f680"

    # Zero hits shows calm Spanish no-hits state.
    window.search_panel.query_edit.setText("termino_inexistente_xyz")
    window.search_panel.search_button.click()
    wait(lambda: window.idle and window.search_panel.state_label.text() == messages.SEARCH_NO_HITS)
    assert window.search_panel.results_table.rowCount() == 0
    assert not window.search_panel.go_to_button.isEnabled()

    # Clear resets query and results calmly.
    window.search_panel.clear_button.click()
    settle(qapp)
    assert window.search_panel.query_edit.text() == ""
    assert window.search_panel.state_label.text() == messages.SEARCH_EMPTY_PROMPT


# --- 4. Jump-to-offset (UTF-16, viewport, navigator filter, one-click coding, stale refusal) ------------------------


def test_jump_to_offset_unicode_long_doc_excluded_filter_coding_and_stale_refusal(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build_project(tmp_path)
    open_built(window, prompts, qapp, wait, built)

    # Apply a Documentos navigator filter that EXCLUDES doc_b (only group_leyes = doc_a).
    prompts.filter_choices.append(DocumentFilter(frozenset({built.group_leyes})))
    window.action_filter_documents.trigger()
    wait(lambda: window.idle and window._filter_state == "ready")
    doc_b_row = next(
        r for r in range(window.documents.count()) if window.documents.item(r).data(ID_ROLE) == built.doc_b
    )
    assert window.documents.isRowHidden(doc_b_row)

    # Search for "soberania" and jump via Enter to the late hit in doc_b (post-astral, post-NFD, excluded by filter).
    window.show_search_tab(focus_query=True)
    window.search_panel.query_edit.setText("soberania")
    window.search_panel.search_button.click()
    wait(lambda: window.idle and window.search_panel.results_table.rowCount() == 6)

    table = window.search_panel.results_table
    doc_b_hit_row = next(r for r in range(table.rowCount()) if hit_at(window, r).document_id == built.doc_b)
    hit_b = hit_at(window, doc_b_hit_row)
    table.setCurrentCell(doc_b_hit_row, 0)
    activate_window(window, qapp)
    table.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp)
    QTest.keyClick(table, Qt.Key.Key_Return)
    wait(lambda: window.idle and window._binding is not None and window._binding.document_id == built.doc_b)
    settle(qapp)

    assert window.center_tabs.currentIndex() == 0
    assert window.focusWidget() is window.text_view
    # Excluded document is now shown and marked Fuera del filtro.
    assert not window.documents.isRowHidden(doc_b_row)
    assert window.documents.item(doc_b_row).text().endswith(messages.OUTSIDE_FILTER)

    # Verify exact UTF-16 selection [start, end), viewport visibility, and HIGHLIGHT_SEARCH tint.
    cursor = window.text_view.textCursor()
    exp_start_u16 = u16_offset(DOC_B_TEXT, hit_b.anchor.start)
    exp_end_u16 = u16_offset(DOC_B_TEXT, hit_b.anchor.end)
    assert (cursor.selectionStart(), cursor.selectionEnd()) == (exp_start_u16, exp_end_u16)

    start_cur = QTextCursor(window.text_view.document())
    start_cur.setPosition(exp_start_u16)
    end_cur = QTextCursor(window.text_view.document())
    end_cur.setPosition(exp_end_u16)
    vp = window.text_view.viewport().rect()
    assert vp.contains(window.text_view.cursorRect(start_cur))
    assert vp.contains(window.text_view.cursorRect(end_cur))
    assert any(s.format.background().color() == HIGHLIGHT_SEARCH for s in window.text_view.extraSelections())

    # Immediate one-click Crear cita y aplicar c\u00f3digo works directly from the jumped selection.
    assert window.codes.select_code(built.code_discurso)
    wait(lambda: window.idle)
    window.action_quote_code.trigger()
    wait(lambda: window.idle and window.document_quotations.count() == 1)
    created_q = next(iter(window._quotations.values()))
    assert created_q.start == hit_b.anchor.start
    assert created_q.end == hit_b.anchor.end
    assert created_q.text_snapshot == "SOBERAN\u00cdA"
    assert len(created_q.codings) == 1

    # Jump to a post-astral, post-NFD hit in doc_a via "Ir al texto" button and create a quotation via action_quote.
    window.show_search_tab()
    doc_a_post_astral_row = next(
        r
        for r in range(table.rowCount())
        if hit_at(window, r).document_id == built.doc_a
        and hit_at(window, r).anchor.start > DOC_A_TEXT.index("\U0001f680")
    )
    hit_a = hit_at(window, doc_a_post_astral_row)
    table.setCurrentCell(doc_a_post_astral_row, 0)
    window.search_panel.go_to_button.click()
    wait(lambda: window.idle and window._binding is not None and window._binding.document_id == built.doc_a)
    settle(qapp)

    cur_a = window.text_view.textCursor()
    assert (cur_a.selectionStart(), cur_a.selectionEnd()) == (
        u16_offset(DOC_A_TEXT, hit_a.anchor.start),
        u16_offset(DOC_A_TEXT, hit_a.anchor.end),
    )
    window.action_quote.trigger()
    wait(lambda: window.idle and window.document_quotations.count() == 1)
    created_a = next(iter(window._quotations.values()))
    assert created_a.start == hit_a.anchor.start and created_a.end == hit_a.anchor.end

    # Switching document clears temporary search highlight.
    window.documents.setCurrentRow(doc_b_row)
    wait(lambda: window.idle and window._binding is not None and window._binding.document_id == built.doc_b)
    assert window._search_highlight is None
    assert not any(s.format.background().color() == HIGHLIGHT_SEARCH for s in window.text_view.extraSelections())

    # Double-click on a row also jumps cleanly.
    window.show_search_tab()
    table.setCurrentCell(doc_a_post_astral_row, 0)
    table.itemActivated.emit(table.item(doc_a_post_astral_row, 0))
    wait(lambda: window.idle and window._binding is not None and window._binding.document_id == built.doc_a)
    assert window.center_tabs.currentIndex() == 0

    # Fail-closed SEARCH_HIT_STALE refusal when a SearchHit's revision/hash no longer matches the shown revision.
    stale_anchor = CpRange(
        RevisionId(new_id()),
        hashlib.sha256(b"different").hexdigest(),
        CodePoint(0),
        CodePoint(5),
    )
    stale_hit = SearchHit(
        document_id=built.doc_a,
        document_name=SENTINEL_DOC,
        revision_seq=99,
        anchor=stale_anchor,
        before=ContextSide(SideStatus.AVAILABLE, CodePoint(0), ""),
        matched_text="stale",
        after=ContextSide(SideStatus.AVAILABLE, CodePoint(5), ""),
        start_split=SplitStatus.NOT_SPLIT,
        end_split=SplitStatus.NOT_SPLIT,
    )
    window._navigate_to_search_hit(stale_hit)
    settle(qapp)
    assert window.banner_kind == "warning"
    assert window.banner.text() == messages.SEARCH_HIT_STALE
    assert window._search_highlight is None


# --- 5. Strict latest-request-wins, pagination, scope filter, modal focus, keyboard & close -------------------------


def test_strict_latest_wins_held_replies_and_project_close_cancellation(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build_project(tmp_path)
    open_built(window, prompts, qapp, wait, built)
    window.show_search_tab(focus_query=True)

    # Strict latest-request-wins: submit A ("soberania"), B ("cafe"), C ("Preambulo"), deliver C first then A & B.
    with Held(window) as held:
        for term in ("soberania", "cafe", "Preambulo"):
            window.search_panel.query_edit.setText(term)
            window.search_panel.search_button.click()
        wait(lambda: len(held.of("LoadSearchResults")) == 3)
        replies = held.of("LoadSearchResults")
        window._on_reply(replies[2])
        assert window.search_panel.results_table.rowCount() == 1
        window._on_reply(replies[0])
        window._on_reply(replies[1])
        assert window.search_panel.results_table.rowCount() == 1

    discarded = [entry for entry in window.request_log if entry[1] == "LoadSearchResults" and entry[2] == "discarded"]
    assert len(discarded) == 2

    # Closing the project while a search is in flight discards the late reply and resets the search tab.
    with Held(window) as held:
        window.search_panel.query_edit.setText("soberania")
        window.search_panel.search_button.click()
        wait(lambda: len(held.of("LoadSearchResults")) == 1)
        late = held.of("LoadSearchResults")[0]
        window.action_close.trigger()
        wait(lambda: len(held.of("CloseProject")) == 1)
        window._on_reply(held.of("CloseProject")[0])
        window._on_reply(late)

    assert not window._project_open
    assert window.search_panel.results_table.rowCount() == 0
    assert window.search_panel.state_label.text() == messages.SEARCH_EMPTY_NO_PROJECT


def test_pagination_load_more_appends_next_page(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    project_path = tmp_path / "a103_paginated.aspicio"
    opened = ProjectSession.create(project_path, project_name="Paginado", author_name="Investigadora")
    assert isinstance(opened, SessionOpened)
    try:
        big = tmp_path / "muchos.txt"
        big.write_text(("soberan\u00eda " * 540).strip(), encoding="utf-8")
        commands.import_text_document(opened.session, big, name="Muchos")
    finally:
        opened.session.close()

    window.resize(1280, 720)
    window.show()
    prompts.open = project_path
    window.action_open.trigger()
    wait(lambda: window.idle and window.documents.count() == 1)

    window.show_search_tab(focus_query=True)
    window.search_panel.query_edit.setText("soberania")
    window.search_panel.search_button.click()
    wait(lambda: window.idle and window.search_panel.results_table.rowCount() == DEFAULT_SEARCH_LIMIT)
    assert window.search_panel.load_more_button.isVisible()
    assert window.search_panel.load_more_button.isEnabled()
    assert f"Mostrando {DEFAULT_SEARCH_LIMIT} de 540" in window.search_panel.summary_label.text()

    window.search_panel.load_more_button.click()
    wait(lambda: window.idle and window.search_panel.results_table.rowCount() == 540)
    assert not window.search_panel.load_more_button.isVisible()
    assert "540 coincidencias" in window.search_panel.summary_label.text()


def test_scope_filter_reconciliation_modal_focus_restoration_and_keyboard_traversal(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build_project(tmp_path)
    open_built(window, prompts, qapp, wait, built)
    activate_window(window, qapp)
    window.show_search_tab(focus_query=True)

    # Apply scope filter via RetrievalFilterDialog (restricted to group_prensa = doc_b).
    scope_prensa = RetrievalFilter(frozenset(), DocumentFilter(frozenset({built.group_prensa}), ()))
    prompts.retrieval_filter_choices.append(scope_prensa)
    window.search_panel.action_scope_filter.trigger()
    wait(lambda: window.idle and window._search_criteria == scope_prensa)
    assert window.search_panel.action_scope_clear.isEnabled()
    assert messages.SEARCH_SCOPE_ACTIVE_PREFIX in window.search_panel.summary_label.text()
    # Independent from Documentos navigator filter and Citas codificadas retrieval filter.
    assert window._filter.is_empty
    assert window._retrieval_filter.is_empty

    # Search under scope_prensa finds only the 1 hit in doc_b.
    window.search_panel.query_edit.setText("soberania")
    window.search_panel.search_button.click()
    wait(lambda: window.idle and window.search_panel.results_table.rowCount() == 1)
    selected = window.search_panel.selected_hit()
    assert selected is not None
    assert selected.document_id == built.doc_b

    # Scope reconciliation when the scoped group is deleted: criterion pruned cleanly & search refreshes to all docs.
    group_row = next(
        r for r in range(window.groups.count()) if window.groups.item(r).data(ID_ROLE) == built.group_prensa
    )
    window.groups.setCurrentRow(group_row)
    prompts.group_confirmations.append(True)
    window.action_delete_group.trigger()
    wait(lambda: window.idle and window._search_criteria.is_empty and window.search_panel.results_table.rowCount() == 6)
    assert not window.search_panel.action_scope_clear.isEnabled()

    # Apply attribute scope filter and clear via Quitar alcance.
    scope_ley = RetrievalFilter(
        frozenset(),
        DocumentFilter(frozenset(), (AttributeCondition(built.attr_tipo, frozenset({"Ley"}), False),)),
    )
    prompts.retrieval_filter_choices.append(scope_ley)
    window.search_panel.action_scope_filter.trigger()
    wait(lambda: window.idle and window.search_panel.results_table.rowCount() == 5)

    window.search_panel.action_scope_clear.trigger()
    wait(lambda: window.idle and window.search_panel.results_table.rowCount() == 6)
    assert window._search_criteria.is_empty

    # Real modal RetrievalFilterDialog focus restoration (Escape / Cancelar / Aplicar) + zero incidental doc selection.
    assert window.documents.currentRow() == -1
    options = window._search_options
    assert options is not None
    window.search_panel.scope_button.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp)

    for action_kind in ("escape", "cancel", "apply"):
        dialog = RetrievalFilterDialog(window, options, window._search_criteria)
        if action_kind == "escape":
            QTimer.singleShot(40, lambda d=dialog: QTest.keyClick(d, Qt.Key.Key_Escape))
        elif action_kind == "cancel":
            QTimer.singleShot(40, dialog.reject)
        else:
            QTimer.singleShot(40, dialog.accept)
        dialog.exec()
        dialog.deleteLater()
        window._restore_focus_widget(window.search_panel.scope_button)
        settle(qapp)
        assert window.documents.currentRow() == -1
        assert window.focusWidget() is window.search_panel.scope_button

    # Keyboard-only traversal through SearchPanel controls: deterministic order with zero focus loops.
    window.search_panel.query_edit.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp)
    visited: list[str] = []
    for _ in range(12):
        focus = window.focusWidget()
        assert focus is not None
        visited.append(focus.objectName() or type(focus).__name__)
        QTest.keyClick(focus, Qt.Key.Key_Tab)
        settle(qapp, 2)
    expected_prefix = [
        "searchQuery",
        "searchSubmitButton",
        "searchClearButton",
        "searchScopeButton",
        "searchIgnoreDiacritics",
        "searchCaseSensitive",
        "searchWholeWord",
        "searchResults",
        "searchGoToButton",
    ]
    assert visited[: len(expected_prefix)] == expected_prefix
    # Must leave searchPanel cleanly (no trap inside searchResults or searchPanel).
    assert visited[len(expected_prefix)] not in expected_prefix


# --- 6. Privacy sentinel test (zero query/document/match/KWIC leaks) ------------------------------------------------


def test_privacy_sentinels_never_leak_to_logs_status_busy_banner_or_error_info(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build_project(tmp_path)
    open_built(window, prompts, qapp, wait, built)
    window.show_search_tab(focus_query=True)

    # 1) Successful search with unique sentinel query, doc name, left & right KWIC context.
    window.search_panel.query_edit.setText(SENTINEL_QUERY)
    window.search_panel.search_button.click()
    wait(lambda: window.idle and window.search_panel.results_table.rowCount() == 1)

    # 2) Direct worker error path with sentinel in query text (folds_empty after combining mark or unknown document).
    errors_seen: list[ErrorInfo] = []
    bad_criteria = RetrievalFilter.of([DocumentId(new_id())])

    def record_error(err: ErrorInfo) -> bool:
        errors_seen.append(err)
        window._show("refusal", messages.search_error_text(err, err.reason))
        return True

    window._submit(
        LoadSearchResults(SearchQuery(SENTINEL_QUERY), bad_criteria),
        lambda _v: True,
        record_error,
    )
    wait(lambda: window.idle and len(errors_seen) == 1)

    # 3) Inline validation error with oversized sentinel query.
    window.search_panel.query_edit.setText(SENTINEL_QUERY * 30)
    window.search_panel.search_button.click()
    settle(qapp, 2)

    combined_logs = "\n".join(f"{rid}:{rtype}:{state}" for rid, rtype, state in window.request_log)
    combined_ui = "\n".join(
        [
            window.status_label.text(),
            window.busy_indicator.text(),
            window.banner.text(),
            window.search_panel.summary_label.text(),
            window.search_panel.state_label.text(),
        ]
    )
    combined_errors = "\n".join(repr(err) for err in errors_seen)

    for sentinel in (SENTINEL_DOC, SENTINEL_QUERY, SENTINEL_LEFT, SENTINEL_RIGHT):
        assert sentinel not in combined_logs
        assert sentinel not in combined_ui
        assert sentinel not in combined_errors
