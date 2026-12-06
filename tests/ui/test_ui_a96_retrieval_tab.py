"""Stage A9.6: single coded-quotation retrieval tab in the centre area alongside the document viewer.

Closes checklist item C9 (``docs/evidence/a9-close/A9_CLOSING_CHECKLIST.md``) and aligns with
``docs/product/UX_WORKFLOWS.md`` section 1 while preserving:

* a single retrieval tab (never multiple concurrent retrieval tabs) and single-submitter/single-FIFO-worker ordering;
* all existing retrieval capabilities (filter dialog, named filter summary, details, context preview, expanded context,
  exact Unicode copy, and retrieval export);
* keyboard-only navigation (C10), layout/minimum-geometry invariants, and content-free logs/messages (C11).

Runs offscreen by default and natively with ``ASPICIOQDA_UI_TEST_PLATFORM=windows``. Synthetic data only.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QListWidget, QSplitter, QTabWidget
from tests.ui.test_ui_a93c2b3_expanded_context import Modal
from tests.ui.test_ui_attributes import Held

from aspicioqda.app import attributes, commands, groups, queries
from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.domain.document_filter import AttributeCondition, DocumentFilter
from aspicioqda.domain.ids import AttributeId, CodeId, DocumentGroupId, DocumentId, QuotationId
from aspicioqda.domain.offsets import CodePoint, CpRange
from aspicioqda.domain.retrieval_filter import RetrievalFilter
from aspicioqda.interchange.coded_quotations import ExportFormat
from aspicioqda.ui import messages
from aspicioqda.ui.context_dialog import ContextDialog
from aspicioqda.ui.context_preview import ContextPreviewState
from aspicioqda.ui.main_window import ID_ROLE, MainWindow

from .conftest import FakePrompts

type Wait = Callable[[Callable[[], bool]], None]

NATIVE = os.environ.get("ASPICIOQDA_UI_TEST_PLATFORM", "offscreen") == "windows"
SIZES = [(1024, 576), (1100, 520), (1280, 720)]

SENTINEL_DOC_NAME = "SENTINEL_DOC_TITLE_A96"
SENTINEL_QUOTE_TEXT = "SENTINEL_QUOTATION_BODY_A96"
SENTINEL_CODE_NAME = "SENTINEL_CODE_LABEL_A96"
UNICODE_BODY = (
    "Prefacio\u00a0con\u00a0espacio "
    "cafe\u0301 \U0001f600 "
    f"{SENTINEL_QUOTE_TEXT} "
    "cierre\u00a0exacto.\nSegunda linea para desplazamiento."
)


@dataclass(frozen=True, slots=True)
class Built:
    path: Path
    doc_a: DocumentId
    doc_b: DocumentId
    code_root: CodeId
    code_child: CodeId
    code_other: CodeId
    group_norte: DocumentGroupId
    attr_sector: AttributeId
    q_a_root: QuotationId
    q_a_child: QuotationId
    q_b_child: QuotationId


def build_project(folder: Path) -> Built:
    project_path = folder / "a96_retrieval_tab.aspicio"
    opened = ProjectSession.create(project_path, project_name="Proyecto A96", author_name="Investigadora")
    assert isinstance(opened, SessionOpened)
    session = opened.session
    try:
        doc_a_file = folder / "doc_a.txt"
        doc_a_file.write_text(
            f"Inicio neutro.\n{UNICODE_BODY}\nOtro pasaje en A.",
            encoding="utf-8",
        )
        doc_b_file = folder / "doc_b.txt"
        doc_b_file.write_text(
            "Documento B linea uno.\nPasaje en documento B para navegacion y filtro.\nFinal B.",
            encoding="utf-8",
        )
        imp_a = commands.import_text_document(session, doc_a_file, name=SENTINEL_DOC_NAME)
        imp_b = commands.import_text_document(session, doc_b_file, name="Documento B")

        code_root = commands.create_code(session, SENTINEL_CODE_NAME)
        code_child = commands.create_code(session, "Subtema", parent_id=code_root)
        code_other = commands.create_code(session, "Alternativo")

        rev_a = queries.current_revision_text(session, imp_a.document_id)
        start_a = CodePoint(rev_a.text.index("cafe\u0301"))
        end_a = CodePoint(rev_a.text.index("cierre\u00a0exacto.") + len("cierre\u00a0exacto."))
        q_a_root = commands.create_quotation_for_anchor(
            session, imp_a.document_id, CpRange(rev_a.revision_id, rev_a.text_sha256, start_a, end_a)
        ).quotation_id
        commands.apply_code(session, q_a_root, code_root)

        start_a2 = CodePoint(rev_a.text.index("Otro pasaje"))
        q_a_child = commands.create_quotation_for_anchor(
            session,
            imp_a.document_id,
            CpRange(rev_a.revision_id, rev_a.text_sha256, start_a2, CodePoint(len(rev_a.text))),
        ).quotation_id
        commands.apply_code(session, q_a_child, code_child)

        rev_b = queries.current_revision_text(session, imp_b.document_id)
        start_b = CodePoint(rev_b.text.index("Pasaje en documento B"))
        end_b = CodePoint(start_b + len("Pasaje en documento B para navegacion y filtro."))
        q_b_child = commands.create_quotation_for_anchor(
            session, imp_b.document_id, CpRange(rev_b.revision_id, rev_b.text_sha256, start_b, end_b)
        ).quotation_id
        commands.apply_code(session, q_b_child, code_child)
        commands.apply_code(session, q_b_child, code_other)

        group_norte = groups.create_document_group(session, "Norte")
        groups.set_group_members(session, group_norte, expected_members=(), members=(imp_a.document_id,))

        attr_sector = attributes.create_attribute(session, "Sector", "text")
        attributes.set_document_attributes(
            session,
            imp_a.document_id,
            expected_values={},
            changes={attr_sector: "Educaci\u00f3n"},
        )
        attributes.set_document_attributes(
            session,
            imp_b.document_id,
            expected_values={},
            changes={attr_sector: "Salud"},
        )

        return Built(
            path=project_path,
            doc_a=imp_a.document_id,
            doc_b=imp_b.document_id,
            code_root=code_root,
            code_child=code_child,
            code_other=code_other,
            group_norte=group_norte,
            attr_sector=attr_sector,
            q_a_root=q_a_root,
            q_a_child=q_a_child,
            q_b_child=q_b_child,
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
    wait(lambda: window.idle and window.documents.count() == 2 and window.codes.topLevelItemCount() >= 2)
    settle(qapp)


def coded_ids(window: MainWindow) -> list[str]:
    return [str(window.coded_quotations.item(r).data(ID_ROLE)) for r in range(window.coded_quotations.count())]


def splitters_of(window: MainWindow) -> tuple[QSplitter, QSplitter]:
    central = window.centralWidget()
    assert central is not None
    found = central.findChildren(QSplitter)
    assert len(found) == 2
    return found[0], found[1]


@pytest.fixture(scope="module")
def built_project(tmp_path_factory: pytest.TempPathFactory) -> Built:
    return build_project(tmp_path_factory.mktemp("a96_retrieval_tab"))


@pytest.fixture
def open_win(
    window: MainWindow, qapp: QApplication, prompts: FakePrompts, wait: Wait, built_project: Built
) -> Iterator[tuple[MainWindow, Built]]:
    open_built(window, prompts, qapp, wait, built_project)
    yield window, built_project


# --- 1. Centre tab host structure (C9) --------------------------------------------------------------------------------


def test_centre_tab_host_places_single_retrieval_tab_alongside_document_viewer(
    open_win: tuple[MainWindow, Built],
) -> None:
    window, _built = open_win
    _outer, inner = splitters_of(window)
    assert isinstance(window.center_tabs, QTabWidget)
    assert window.center_tabs.objectName() == "centerTabs"
    assert inner.indexOf(window.center_tabs) == 1
    assert inner.indexOf(window.right_panel) == 2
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
    assert window.center_tabs.currentWidget() is window.text_view
    assert not window.is_retrieval_tab_active()

    # Retrieval controls live inside retrieval_panel, not in the right-hand column.
    assert window.coded_quotations.parentWidget() is window.retrieval_panel
    assert window.include_subcodes.parentWidget() is window.retrieval_panel
    assert window.coded_counts.parentWidget() is window.retrieval_panel
    heading_row = window.retrieval_filter_button.parentWidget()
    assert heading_row is not None
    assert heading_row.parentWidget() is window.retrieval_panel

    right_lists = window.right_panel.findChildren(QListWidget)
    assert right_lists == [window.document_quotations]
    assert window.codes.parentWidget() is window.right_panel


# --- 2. Single retrieval tab invariant & ordering preservation --------------------------------------------------------


def test_single_retrieval_tab_enforced_across_activations_and_strict_latest_wins_preserved(
    open_win: tuple[MainWindow, Built], qapp: QApplication, wait: Wait
) -> None:
    window, built = open_win
    for code_id in (built.code_root, built.code_child, built.code_other, built.code_root):
        assert window.codes.select_code(code_id)
        wait(lambda: window.idle)
        window.show_retrieval_tab(focus_list=True)
        window.action_show_retrieval_tab.trigger()
        item = window.codes.currentItem()
        assert item is not None
        window.codes.itemActivated.emit(item, 0)
        assert window.center_tabs.count() == 5
        assert window.center_tabs.indexOf(window.retrieval_panel) == 1
        assert window.center_tabs.indexOf(window.search_panel) == 3
        assert window.center_tabs.indexOf(window.comparison_panel) == 4
        assert len(window.findChildren(QListWidget, "codedQuotations")) == 1
        assert window.is_retrieval_tab_active()

    # Strict latest-request-wins with held retrieval replies: A -> B -> C, delivered newest first.
    with Held(window) as held:
        assert window.codes.select_code(built.code_child)
        wait(lambda: len(held.of("LoadCodeRetrieval")) == 1)
        assert window.codes.select_code(built.code_other)
        wait(lambda: len(held.of("LoadCodeRetrieval")) == 2)
        assert window.codes.select_code(built.code_root)
        wait(lambda: len(held.of("LoadCodeRetrieval")) == 3)
        replies = held.of("LoadCodeRetrieval")
        # Deliver newest (code_root) first, then oldest (code_child) and middle (code_other).
        window._on_reply(replies[2])
        expected_root = coded_ids(window)
        assert expected_root == [built.q_a_root]
        window._on_reply(replies[0])
        window._on_reply(replies[1])
        assert coded_ids(window) == expected_root
        discarded = [
            entry for entry in window.request_log if entry[1] == "LoadCodeRetrieval" and entry[2] == "discarded"
        ]
        assert len(discarded) == 2

    window.action_close.trigger()
    wait(lambda: window.idle and not window._project_open)
    assert window.center_tabs.count() == 5
    assert window.center_tabs.widget(3) is window.search_panel
    assert window.center_tabs.widget(4) is window.comparison_panel
    assert window.center_tabs.currentWidget() is window.text_view


# --- 3. One-click switching & workflow preservation -------------------------------------------------------------------


def test_selecting_code_keeps_document_tab_for_coding_while_activating_code_opens_retrieval(
    open_win: tuple[MainWindow, Built], qapp: QApplication, wait: Wait
) -> None:
    window, built = open_win
    window.documents.setCurrentRow(0)
    wait(lambda: window.idle and window._binding is not None)
    assert window.center_tabs.currentWidget() is window.text_view

    # Selecting a code loads retrieval in the background without leaving the document tab.
    assert window.codes.select_code(built.code_other)
    wait(lambda: window.idle and len(coded_ids(window)) == 1)
    assert window.center_tabs.currentWidget() is window.text_view

    # Coding a passage while that code is selected leaves the document visible.
    cursor = window.text_view.textCursor()
    cursor.setPosition(0)
    cursor.setPosition(6, QTextCursor.MoveMode.KeepAnchor)
    window.text_view.setTextCursor(cursor)
    window.action_quote_code.trigger()
    wait(lambda: window.idle and len(coded_ids(window)) == 2)
    assert window.center_tabs.currentWidget() is window.text_view
    assert window.document_quotations.count() >= 3

    # Activating the code via context action switches to the single retrieval tab and focuses the list.
    window.action_show_retrieval_tab.trigger()
    settle(qapp)
    assert window.is_retrieval_tab_active()
    assert window.focusWidget() is window.coded_quotations

    # Selecting a document or navigating via group member switches back to Documento.
    window.documents.setCurrentRow(1)
    wait(lambda: window.idle and window._binding is not None and window._binding.document_id == built.doc_b)
    assert window.center_tabs.currentWidget() is window.text_view

    window.show_retrieval_tab()
    assert window.is_retrieval_tab_active()
    window.groups.setCurrentRow(0)
    wait(lambda: window.group_members.count() == 1)
    window.group_members.setCurrentRow(0)
    window.action_open_group_document.trigger()
    wait(lambda: window.idle and window._binding is not None and window._binding.document_id == built.doc_a)
    assert window.center_tabs.currentWidget() is window.text_view


def test_tab_switching_preserves_state_and_navigation_from_retrieval_switches_to_document(
    open_win: tuple[MainWindow, Built], qapp: QApplication, wait: Wait
) -> None:
    window, built = open_win
    window.documents.setCurrentRow(0)
    wait(lambda: window.idle and window._binding is not None)
    assert window.codes.select_code(built.code_root)
    wait(lambda: window.idle)
    window.include_subcodes.setChecked(True)
    wait(lambda: window.idle and len(coded_ids(window)) == 3)
    counts_before = window.coded_counts.text()

    window.show_retrieval_tab()
    row_b = coded_ids(window).index(built.q_b_child)
    window.coded_quotations.setCurrentRow(row_b)
    settle(qapp)

    # One click back to Documento and back to retrieval preserves both tabs' state.
    window.show_document_tab()
    assert window._binding is not None and window._binding.document_id == built.doc_a
    window.show_retrieval_tab()
    assert coded_ids(window) == [built.q_a_root, built.q_a_child, built.q_b_child]
    assert window.coded_quotations.currentRow() == row_b
    assert window.coded_counts.text() == counts_before

    # Activating a coded quotation switches to Documento and selects that quotation in its document.
    window._coded_activated(window.coded_quotations.currentItem())
    wait(lambda: window.idle and window._binding is not None and window._binding.document_id == built.doc_b)
    assert window.center_tabs.currentWidget() is window.text_view
    current_doc_q = window.document_quotations.currentItem()
    assert current_doc_q is not None and current_doc_q.data(ID_ROLE) == built.q_b_child


# --- 4. Existing retrieval capabilities preserved in the centre tab ---------------------------------------------------


def test_all_retrieval_capabilities_work_in_centre_tab(
    open_win: tuple[MainWindow, Built], qapp: QApplication, prompts: FakePrompts, wait: Wait, tmp_path: Path
) -> None:
    window, built = open_win
    assert window.codes.select_code(built.code_root)
    wait(lambda: window.idle)
    window.include_subcodes.setChecked(True)
    wait(lambda: window.idle and len(coded_ids(window)) == 3)
    window.show_retrieval_tab()

    # Filter dialog + named filter summary (A9.5) + retrieval details (A9.2f).
    criteria = RetrievalFilter(
        frozenset(),
        DocumentFilter(
            frozenset({built.group_norte}),
            (AttributeCondition(built.attr_sector, frozenset({"Educaci\u00f3n"}), False),),
        ),
    )
    prompts.retrieval_filter_choices.append(criteria)
    window.action_filter_retrieval.trigger()
    wait(lambda: window.idle and len(coded_ids(window)) == 2)
    assert "Norte" in window.retrieval_filter_summary.text()
    assert window.coded_counts.text().startswith("Citas con filtro: 2 de 3")

    window.action_retrieval_details.trigger()
    assert len(prompts.retrieval_details_shown) == 1
    assert "Educaci\u00f3n" in prompts.retrieval_details_shown[0][1]

    # Context preview + Ampliar contexto + exact Unicode copy (A9.3 / A9.3e) + Ir a la cita.
    row_root = coded_ids(window).index(built.q_a_root)
    window.coded_quotations.setCurrentRow(row_root)
    window.action_view_context.trigger()
    wait(lambda: window.idle and window.context_preview.state is ContextPreviewState.CONTEXT)
    body = window.context_preview.body
    body.selectAll()
    mime_preview = body.createMimeDataFromSelection()
    assert mime_preview is not None
    assert "cafe\u0301 \U0001f600" in mime_preview.text()
    assert "cierre\u00a0exacto." in mime_preview.text()

    seen: dict[str, Any] = {}

    def verify_dialog_and_navigate(dialog: ContextDialog) -> None:
        dialog.reader.body.selectAll()
        mime_dialog = dialog.reader.body.createMimeDataFromSelection()
        assert mime_dialog is not None
        seen["dialog_exact"] = mime_dialog.text()
        dialog.go_button.click()

    modal = Modal(window, verify_dialog_and_navigate).run(window.context_preview.expand_button.click)
    wait(lambda: window.idle and window._binding is not None and window._binding.document_id == built.doc_a)
    assert modal.opened == 1
    assert "cafe\u0301 \U0001f600" in seen["dialog_exact"]
    assert "cierre\u00a0exacto." in seen["dialog_exact"]
    assert window.center_tabs.currentWidget() is window.text_view
    cur_item = window.document_quotations.currentItem()
    assert cur_item is not None and cur_item.data(ID_ROLE) == built.q_a_root

    # Export of the shown retrieval (A9.4).
    window.show_retrieval_tab()
    out_csv = tmp_path / "retrieval_a96.csv"
    prompts.retrieval_exports.append((out_csv, ExportFormat.CSV))
    window.action_export_retrieval.trigger()
    wait(lambda: window.idle and out_csv.exists())
    exported_text = out_csv.read_text(encoding="utf-8")
    assert built.q_a_root in exported_text and built.q_a_child in exported_text
    assert built.q_b_child not in exported_text


# --- 5. Keyboard-only operation (C10) ---------------------------------------------------------------------------------


def test_keyboard_only_navigation_across_tabs_and_context_preview_has_no_focus_loop(
    open_win: tuple[MainWindow, Built], qapp: QApplication, wait: Wait
) -> None:
    window, built = open_win
    activate_window(window, qapp)
    window.documents.setCurrentRow(0)
    wait(lambda: window.idle and window._binding is not None)
    assert window.codes.select_code(built.code_root)
    wait(lambda: window.idle)

    # Full Tab walk on Documento tab visits tabBar and documentText and leaves for attributes without looping.
    window.codes.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp)
    visited_doc: list[str] = []
    for _ in range(8):
        focus = window.focusWidget()
        assert focus is not None
        visited_doc.append(focus.objectName() or type(focus).__name__)
        QTest.keyClick(focus, Qt.Key.Key_Tab)
        settle(qapp, 2)
    assert "codes" in visited_doc
    assert "qt_tabwidget_tabbar" in visited_doc
    assert "documentText" in visited_doc
    assert "attributes" in visited_doc
    assert (
        visited_doc.index("qt_tabwidget_tabbar") < visited_doc.index("documentText") < visited_doc.index("attributes")
    )

    # Keyboard tab switch via tabBar arrow key.
    window.center_tabs.tabBar().setFocus(Qt.FocusReason.TabFocusReason)
    settle(qapp, 2)
    QTest.keyClick(window.center_tabs.tabBar(), Qt.Key.Key_Right)
    settle(qapp, 2)
    assert window.is_retrieval_tab_active()
    QTest.keyClick(window.center_tabs.tabBar(), Qt.Key.Key_Left)
    settle(qapp, 2)
    assert window.center_tabs.currentWidget() is window.text_view

    # Ctrl+Tab / Ctrl+Shift+Tab on QTabWidget switches tabs cleanly.
    window.text_view.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp, 2)
    QTest.keyClick(window.text_view, Qt.Key.Key_Tab, Qt.KeyboardModifier.ControlModifier)
    settle(qapp, 2)
    assert window.is_retrieval_tab_active()
    QTest.keyClick(window.coded_quotations, Qt.Key.Key_Backtab, Qt.KeyboardModifier.ControlModifier)
    settle(qapp, 2)
    assert window.center_tabs.currentWidget() is window.text_view

    # Keyboard Enter on codes activates the retrieval tab and focuses coded_quotations.
    window.codes.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp, 2)
    QTest.keyClick(window.codes, Qt.Key.Key_Return)
    settle(qapp, 3)
    assert window.is_retrieval_tab_active()
    assert window.focusWidget() is window.coded_quotations

    # Alt+Enter -> preview.body -> Shift+Tab -> coded_quotations -> Tab -> preview.body -> Escape -> coded_quotations.
    window.coded_quotations.setCurrentRow(0)
    QTest.keyClick(window.coded_quotations, Qt.Key.Key_Return, Qt.KeyboardModifier.AltModifier)
    wait(lambda: window.idle and window.context_preview.state is ContextPreviewState.CONTEXT)
    assert window.focusWidget() is window.context_preview.body

    QTest.keyClick(window.context_preview.body, Qt.Key.Key_Backtab)
    settle(qapp, 2)
    assert window.focusWidget() is window.coded_quotations
    assert window.bottom_stack.currentWidget() is window.context_preview

    QTest.keyClick(window.coded_quotations, Qt.Key.Key_Tab)
    settle(qapp, 2)
    assert window.focusWidget() is window.context_preview.body

    QTest.keyClick(window.context_preview.body, Qt.Key.Key_Escape)
    settle(qapp, 2)
    assert window.bottom_stack.currentWidget() is window.attribute_panel
    assert window.focusWidget() is window.coded_quotations


# --- 6. Minimum geometry & layout behavior ----------------------------------------------------------------------------


@pytest.mark.parametrize("size", SIZES)
def test_centre_retrieval_tab_geometry_and_minimum_hints_across_reference_sizes(
    window: MainWindow,
    qapp: QApplication,
    prompts: FakePrompts,
    wait: Wait,
    built_project: Built,
    size: tuple[int, int],
) -> None:
    open_built(window, prompts, qapp, wait, built_project)
    window.resize(*size)
    settle(qapp)
    assert window.codes.select_code(built_project.code_root)
    wait(lambda: window.idle)
    window.include_subcodes.setChecked(True)
    wait(lambda: window.idle and len(coded_ids(window)) == 3)

    outer, inner = splitters_of(window)
    doc_metrics = (
        window.size(),
        window.minimumSizeHint(),
        tuple(outer.sizes()),
        tuple(inner.sizes()),
    )

    window.show_retrieval_tab()
    settle(qapp)
    ret_metrics = (
        window.size(),
        window.minimumSizeHint(),
        tuple(outer.sizes()),
        tuple(inner.sizes()),
    )
    assert ret_metrics == doc_metrics
    assert window.retrieval_panel.width() > window.right_panel.width()
    assert window.coded_quotations.width() >= window.center_tabs.width() - 40
    assert window.minimumSizeHint().height() <= 572 or not NATIVE

    # Opening context preview on the retrieval tab keeps window, splitters and retrieval width stable.
    window.coded_quotations.setCurrentRow(0)
    window.action_view_context.trigger()
    wait(lambda: window.idle and window.context_preview.state is ContextPreviewState.CONTEXT)
    assert (
        window.size(),
        window.minimumSizeHint(),
        tuple(outer.sizes()),
        tuple(inner.sizes()),
    ) == doc_metrics
    assert not window.context_preview.body.horizontalScrollBar().isVisible()


# --- 7. Privacy / content-free logs and messages (C11) ----------------------------------------------------------------


def test_logs_and_status_messages_remain_content_free_across_tab_operations(
    open_win: tuple[MainWindow, Built], qapp: QApplication, prompts: FakePrompts, wait: Wait, tmp_path: Path
) -> None:
    window, built = open_win
    window.documents.setCurrentRow(0)
    wait(lambda: window.idle)
    assert window.codes.select_code(built.code_root)
    wait(lambda: window.idle)
    window.show_retrieval_tab(focus_list=True)
    window.coded_quotations.setCurrentRow(0)
    window.action_view_context.trigger()
    wait(lambda: window.idle and window.context_preview.state is ContextPreviewState.CONTEXT)

    out_md = tmp_path / "export_c11.md"
    prompts.retrieval_exports.append((out_md, ExportFormat.MARKDOWN))
    window.action_export_retrieval.trigger()
    wait(lambda: window.idle and out_md.exists())

    combined_logs = "\n".join(f"{rid}:{rtype}:{state}" for rid, rtype, state in window.request_log)
    combined_ui_status = "\n".join([window.status_label.text(), window.busy_indicator.text(), window.banner.text()])
    for sentinel in (SENTINEL_DOC_NAME, SENTINEL_QUOTE_TEXT, SENTINEL_CODE_NAME):
        assert sentinel not in combined_logs
        assert sentinel not in combined_ui_status
