"""Stage A13.1: keyboard accessibility, native QMenuBar, left-pane minimum height, Tab-trap elimination,
context-menu parity, and unified modal focus restoration.

Synthetic data only; runs both offscreen (in ``tools/check.py``) and natively on Windows
(``ASPICIOQDA_UI_TEST_PLATFORM=windows``).
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QFontMetrics
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QMenu,
    QScrollArea,
    QSplitter,
    QTabWidget,
    QToolBar,
    QToolButton,
    QWidget,
)
from tests.ui.conftest import FakePrompts

from aspicioqda.app import commands
from aspicioqda.app.attributes import AttributeValueRow, create_attribute, set_document_attributes
from aspicioqda.app.document_filters import AttributeChoices, DocumentFilterOptions, GroupChoice, ValueChoice
from aspicioqda.app.groups import create_document_group, set_group_members
from aspicioqda.app.memos import create_memo
from aspicioqda.app.queries import CodeNode
from aspicioqda.app.retrieval import DocumentChoice, RetrievalFilterOptions
from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.domain.attribute_values import AttributeType
from aspicioqda.domain.comparative import ComparativeQuery, GroupComparison
from aspicioqda.domain.document_filter import EMPTY_FILTER, DocumentFilter
from aspicioqda.domain.ids import AttributeId, CodeId, DocumentGroupId, DocumentId, new_id
from aspicioqda.domain.retrieval_filter import EMPTY_RETRIEVAL_FILTER, RetrievalFilter
from aspicioqda.interchange.coded_quotations import ExportFormat
from aspicioqda.ui import messages
from aspicioqda.ui.attribute_dialogs import AttributeFormDialog, DocumentAttributesDialog, ExactTextEdit
from aspicioqda.ui.code_tree import CodeEditDialog
from aspicioqda.ui.comparison_dialog import ComparisonDialog
from aspicioqda.ui.context_preview import ContextPreviewState
from aspicioqda.ui.filter_dialog import DocumentFilterDialog, RetrievalFilterDialog
from aspicioqda.ui.group_dialogs import GroupFormDialog
from aspicioqda.ui.main_window import MainWindow

type Wait = Callable[[Callable[[], bool]], None]

NATIVE = os.environ.get("ASPICIOQDA_UI_TEST_PLATFORM", "offscreen") == "windows"
SIZES = [(1024, 576), (1280, 720)]


@dataclass(frozen=True)
class BuiltProject:
    path: Path
    doc_a: DocumentId
    doc_b: DocumentId
    code_root: CodeId
    code_child: CodeId
    group_norte: DocumentGroupId
    group_sur: DocumentGroupId
    attr_sector: AttributeId
    attr_edad: AttributeId
    quote_id: str


def settle(qapp: QApplication, rounds: int = 4) -> None:
    for _ in range(rounds):
        qapp.processEvents()


def activate_window(window: MainWindow, qapp: QApplication) -> None:
    window.show()
    window.raise_()
    window.activateWindow()
    settle(qapp, 6)


def build_project(tmp_path: Path) -> BuiltProject:
    path = tmp_path / "a131_proyecto.aspicio"
    doc_a_file = tmp_path / "entrevista_a.txt"
    doc_b_file = tmp_path / "entrevista_b.txt"
    doc_a_file.write_text("Soberan\u00eda alimentaria y caf\u00e9 en la regi\u00f3n norte.\n", encoding="utf-8")
    doc_b_file.write_text("Participaci\u00f3n comunitaria en la regi\u00f3n sur.\n", encoding="utf-8")

    created = ProjectSession.create(path, project_name="Proyecto A13.1", author_name="Investigadora")
    assert isinstance(created, SessionOpened)
    session = created.session
    try:
        doc_a = commands.import_text_document(session, doc_a_file).document_id
        doc_b = commands.import_text_document(session, doc_b_file).document_id
        code_root = commands.create_code(session, "Tema")
        code_child = commands.create_code(session, "Subtema", parent_id=code_root)
        q_report = commands.create_quotation(session, doc_a, 0, 21)
        commands.apply_code(session, q_report.quotation_id, code_root)
        commands.apply_code(session, q_report.quotation_id, code_child)

        group_norte = create_document_group(session, "Norte")
        group_sur = create_document_group(session, "Sur")
        set_group_members(session, group_norte, expected_members=(), members=[doc_a])
        set_group_members(session, group_sur, expected_members=(), members=[doc_b])

        attr_sector = create_attribute(session, "Sector", AttributeType.TEXT)
        attr_edad = create_attribute(session, "Edad", AttributeType.NUMBER)
        set_document_attributes(
            session,
            doc_a,
            expected_values={},
            changes={attr_sector: "Rural", attr_edad: "42"},
        )
        set_document_attributes(
            session,
            doc_b,
            expected_values={},
            changes={attr_sector: "Urbano", attr_edad: "35"},
        )
        create_memo(session, "Nota A13.1", "Texto del memo sint\u00e9tico.")
    finally:
        session.close()

    opened = ProjectSession.open(path)
    assert isinstance(opened, SessionOpened)
    opened.session.close()

    return BuiltProject(
        path=path,
        doc_a=doc_a,
        doc_b=doc_b,
        code_root=code_root,
        code_child=code_child,
        group_norte=group_norte,
        group_sur=group_sur,
        attr_sector=attr_sector,
        attr_edad=attr_edad,
        quote_id=str(q_report.quotation_id),
    )


def open_project(window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, path: Path) -> None:
    prompts.open = path
    window.action_open.trigger()
    wait(lambda: window.idle and window._project_open and window.documents.count() == 2)
    settle(qapp, 4)


def _mnemonic_of(label: str) -> str:
    match = re.search(r"&([^&])", label)
    assert match is not None, f"missing Alt mnemonic in {label!r}"
    return match.group(1).lower()


def _menu_bar_actions(window: MainWindow) -> list[QAction]:
    found: list[QAction] = []
    for top_action in window.menuBar().actions():
        menu = top_action.menu()
        if isinstance(menu, QMenu):
            found.extend(a for a in menu.actions() if not a.isSeparator())
    return found


def _toolbar_direct_actions(window: MainWindow) -> list[QAction]:
    found: list[QAction] = []
    for bar in window.findChildren(QToolBar):
        for action in bar.actions():
            if not action.isSeparator() and action.text():
                found.append(action)
    return found


# --- 1. Native QMenuBar, Alt mnemonics, exact QAction reuse & toolbar overflow labels ---------------------------------


def test_native_menubar_mnemonics_action_reuse_and_toolbar_overflow_labels(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    window.resize(1280, 720)
    activate_window(window, qapp)

    menu_bar = window.menuBar()
    top_actions = menu_bar.actions()
    assert len(top_actions) == 6
    assert menu_bar.accessibleName() == messages.MENU_BAR_ACCESSIBLE

    # Every top-level menu has a unique ASCII Alt mnemonic.
    mnemonics = [_mnemonic_of(action.text()) for action in top_actions]
    assert len(set(mnemonics)) == len(mnemonics)
    assert all(m.isascii() and m.isalpha() for m in mnemonics)

    # Compact width: minimumSizeHint fits inside 479 px (and natively full sizeHint fits inside 479 px too).
    assert menu_bar.minimumSizeHint().width() <= 479
    if NATIVE:
        assert menu_bar.sizeHint().width() <= 479

    # All 22 direct QToolBar actions are exposed in QMenuBar reusing the exact QAction instances.
    toolbar_actions = _toolbar_direct_actions(window)
    assert len(toolbar_actions) == 22
    menu_actions = _menu_bar_actions(window)
    for action in toolbar_actions:
        assert any(m is action for m in menu_actions), f"missing toolbar action in menuBar: {action.text()!r}"

    # Panel/attribute/memo/search/comparison/export actions are also exposed in QMenuBar (exact reuse).
    expected_extra = (
        window.action_filter_documents,
        window.action_clear_filter,
        window.action_new_attribute,
        window.action_edit_attribute,
        window.action_delete_attribute,
        window.action_edit_document_attributes,
        window.action_show_retrieval_tab,
        window.action_compare_code,
        window.action_code_memos,
        window.action_show_memos,
        window.action_new_memo,
        window.action_document_memos,
        window.action_quotation_memos,
        window.action_show_search,
        window.search_panel.action_scope_filter,
        window.search_panel.action_scope_clear,
        window.action_show_comparison,
        window.action_configure_comparison,
        window.action_clear_comparison,
        window.action_filter_retrieval,
        window.action_clear_retrieval_filter,
        window.action_retrieval_details,
        window.action_export_refi_qda,
        window.action_export_memo,
        window.action_export_all_memos,
        window.action_export_search,
        window.action_export_comparison,
    )
    for action in expected_extra:
        assert any(m is action for m in menu_actions), f"missing action in menuBar: {action.text()!r}"

    # Contractual exclusivity preserved (A9.3, A9.4, A12.3).
    assert all(m is not window.action_export_retrieval for m in menu_actions)
    assert all(m is not window.action_view_context for m in menu_actions)

    # All 4 toolbars stay intact and their overflow buttons have Spanish accessible names.
    toolbars = window.findChildren(QToolBar)
    assert len(toolbars) == 4
    for bar in toolbars:
        ext = bar.findChild(QToolButton, "qt_toolbar_ext_button")
        assert ext is not None
        expected_name = messages.toolbar_overflow_accessible(bar.windowTitle())
        assert ext.accessibleName() == expected_name
        assert ext.toolTip() == expected_name

    # Synchronized enabled state and real menu invocation across project lifecycle.
    assert window.action_new.isEnabled() and window.action_open.isEnabled()
    assert not window.action_close.isEnabled() and not window.action_import.isEnabled()

    built = build_project(tmp_path)
    open_project(window, prompts, qapp, wait, built.path)
    assert not window.action_new.isEnabled() and not window.action_open.isEnabled()
    assert window.action_close.isEnabled() and window.action_import.isEnabled()

    # Triggering an action directly from the menu bar QMenu invokes the real slot.
    menu_show_search = next(a for a in window.menu_analysis.actions() if a is window.action_show_search)
    menu_show_search.trigger()
    settle(qapp, 3)
    assert window.is_search_tab_active()

    menu_new_code = next(a for a in window.menu_codes.actions() if a is window.action_new_code)
    prompts.code_names.append("CodigoMenu")
    menu_new_code.trigger()
    wait(lambda: window.idle and window.codes.code_count() == 3)
    assert any(
        (node := window.codes.node(cid)) is not None and node.name == "CodigoMenu" for cid in window.codes.code_ids()
    )


# --- 2. Geometry (<= 479x495 native / <= 479x545), shortcuts (D3(A)), BUSY budget, D5(A) ------------------------------


@pytest.mark.parametrize("size", SIZES)
def test_minimum_geometry_shortcuts_busy_widths_and_icon_only_expand(
    window: MainWindow, qapp: QApplication, size: tuple[int, int]
) -> None:
    window.resize(*size)
    activate_window(window, qapp)

    assert isinstance(window.center_tabs, QTabWidget)
    assert window.center_tabs.count() == 5
    assert not window.center_tabs.tabsClosable()
    central = window.centralWidget()
    assert central is not None
    assert len(central.findChildren(QSplitter)) == 2
    assert len(window.findChildren(QToolBar)) == 4

    # D3(A): zero new global shortcuts on window.actions().
    shortcuts = sorted(seq.toString() for action in window.actions() for seq in action.shortcuts() if seq.toString())
    assert shortcuts == ["Ctrl+F", "Ctrl+M", "Ctrl+Shift+F", "Ctrl+Shift+R"]

    # D5(A): Ampliar contexto stays icon-only.
    assert window.context_preview.expand_button.text() == ""

    # BUSY width budget untouched.
    metrics = QFontMetrics(window.busy_indicator.font())
    limit_px = metrics.horizontalAdvance(messages.BUSY["LoadCodeRetrieval"])
    if NATIVE:
        assert limit_px <= 181, limit_px
    for key in (
        "LoadCodeRetrieval",
        "LoadSearchResults",
        "LoadComparativeRetrieval",
        "ExportMemos",
        "ExportSearchResults",
        "ExportComparison",
        "ExportRefiQda",
    ):
        px = metrics.horizontalAdvance(messages.BUSY[key])
        assert px <= limit_px, (key, px, limit_px)
        if NATIVE:
            assert px <= 181, (key, px)

    # D6(B): with native QMenuBar, minimumSizeHint stays <= 479 x 495 (and <= 479 x 545) across all 5 central tabs.
    initial_hint = window.minimumSizeHint()
    for idx in (0, 1, 2, 3, 4, 0):
        window.center_tabs.setCurrentIndex(idx)
        settle(qapp, 2)
        hint = window.minimumSizeHint()
        assert hint == initial_hint, (idx, hint, initial_hint)
        if NATIVE:
            assert hint.width() <= 479, (idx, hint)
            assert hint.height() <= 495, (idx, hint)
            assert hint.height() <= 545, (idx, hint)
        else:
            assert hint.height() <= 572, (idx, hint)


# --- 3. Tab-walk across all 5 central tabs, attribute table Tab exit, scroll buttons, tab switch focus ---------------


def test_tab_walks_no_traps_attribute_tables_scroll_buttons_and_tab_switch_focus(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build_project(tmp_path)
    window.resize(1280, 720)
    activate_window(window, qapp)

    # StrongFocus on filter, attribute button rows, and memos_bar menu buttons.
    for btn in (
        window.filter_button,
        window.retrieval_filter_button,
        window.memos_menu_button,
        window.search_menu_button,
        window.comparison_menu_button,
        window.export_menu_button,
    ):
        assert btn.focusPolicy() == Qt.FocusPolicy.StrongFocus, btn.objectName()
    for container_name in ("attributeActions", "documentAttributeActions"):
        container = window.attribute_panel.findChild(QWidget, container_name)
        assert container is not None
        buttons = container.findChildren(QToolButton)
        assert buttons
        for btn in buttons:
            assert btn.focusPolicy() == Qt.FocusPolicy.StrongFocus

    # QTabBar scroll buttons are NoFocus and have Spanish accessible names.
    tab_bar = window.center_tabs.tabBar()
    left_scroll = tab_bar.findChild(QToolButton, "ScrollLeftButton")
    right_scroll = tab_bar.findChild(QToolButton, "ScrollRightButton")
    assert left_scroll is not None and right_scroll is not None
    assert left_scroll.focusPolicy() == Qt.FocusPolicy.NoFocus
    assert right_scroll.focusPolicy() == Qt.FocusPolicy.NoFocus
    assert left_scroll.accessibleName() == messages.TAB_SCROLL_LEFT_ACCESSIBLE
    assert right_scroll.accessibleName() == messages.TAB_SCROLL_RIGHT_ACCESSIBLE

    # Tab switch with closed project never strands focus on an invisible widget.
    window.text_view.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp, 2)
    window.center_tabs.setCurrentIndex(2)
    settle(qapp, 2)
    focused_closed = window.focusWidget()
    assert focused_closed is not None and focused_closed.isVisible()
    window.center_tabs.setCurrentIndex(0)
    settle(qapp, 2)

    # Open project and populate all 5 tabs.
    open_project(window, prompts, qapp, wait, built.path)
    window.documents.setCurrentRow(0)
    wait(lambda: window.idle and window._binding is not None and window.doc_attribute_table.rowCount() == 2)
    assert window.codes.select_code(built.code_root)
    wait(lambda: window.idle and window.coded_quotations.count() >= 1)

    # Attribute tables exit on ONE single Tab (zero cell-by-cell trap).
    assert not window.attributes.tabKeyNavigation()
    assert not window.doc_attribute_table.tabKeyNavigation()
    for table in (window.attributes, window.doc_attribute_table):
        assert table.rowCount() >= 2
        table.setCurrentCell(0, 0)
        table.setFocus(Qt.FocusReason.OtherFocusReason)
        settle(qapp, 2)
        assert window.focusWidget() is table
        QTest.keyClick(table, Qt.Key.Key_Tab)
        settle(qapp, 2)
        assert window.focusWidget() is not table, f"Tab trapped inside {table.objectName()}"

    # A9.6 invariant preserved: codes -> tabBar -> documentText -> attributes within 8 Tabs.
    window.show_document_tab()
    window.codes.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp, 2)
    visited_doc: list[str] = []
    for _ in range(8):
        focus = window.focusWidget()
        assert focus is not None
        visited_doc.append(focus.objectName() or type(focus).__name__)
        QTest.keyClick(focus, Qt.Key.Key_Tab)
        settle(qapp, 2)
    assert "qt_tabwidget_tabbar" in visited_doc
    assert "documentText" in visited_doc
    assert "attributes" in visited_doc
    assert (
        visited_doc.index("qt_tabwidget_tabbar") < visited_doc.index("documentText") < visited_doc.index("attributes")
    )

    # Populate Search and Comparison tabs so all 5 tabs have active controls, then verify Tab walk on every tab.
    window.show_search_tab(focus_query=True)
    window.search_panel.query_edit.setText("regi\u00f3n")
    window.search_panel.search_button.click()
    wait(lambda: window.idle and window.search_panel.results_table.rowCount() == 2)

    q2 = ComparativeQuery(built.code_root, True, GroupComparison((built.group_norte, built.group_sur)))
    prompts.comparison_choices.append(q2)
    window.action_configure_comparison.trigger()
    wait(lambda: window.idle and len(window.comparison_panel.slice_cards) == 2)

    for idx in range(5):
        window.center_tabs.setCurrentIndex(idx)
        settle(qapp, 3)
        start = window.focusWidget()
        assert start is not None and start.isVisible(), f"tab {idx} left focus invisible: {start}"
        window.center_tabs.tabBar().setFocus(Qt.FocusReason.TabFocusReason)
        settle(qapp, 2)
        seen_widgets: list[QWidget] = []
        for _ in range(30):
            cur = window.focusWidget()
            assert cur is not None and cur.isVisible()
            assert cur.objectName() not in ("ScrollLeftButton", "ScrollRightButton")
            seen_widgets.append(cur)
            QTest.keyClick(cur, Qt.Key.Key_Tab)
            settle(qapp, 1)
            nxt = window.focusWidget()
            assert nxt is not None and nxt is not cur, f"Tab trap on tab {idx} at {cur.objectName()}"
        assert len({id(w) for w in seen_widgets}) >= 4

    # Tab switch while focused inside a tab page moves focus cleanly (never stranded on hidden tab widget).
    window.show_document_tab()
    window.text_view.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp, 2)
    assert window.focusWidget() is window.text_view
    window.center_tabs.setCurrentIndex(3)
    settle(qapp, 2)
    after_switch = window.focusWidget()
    assert after_switch is not None and after_switch.isVisible()
    assert after_switch is not window.text_view

    # coded_quotations <-> context_preview.body Tab/Shift+Tab preserved.
    window.show_retrieval_tab(focus_list=True)
    window.coded_quotations.setCurrentRow(0)
    QTest.keyClick(window.coded_quotations, Qt.Key.Key_Return, Qt.KeyboardModifier.AltModifier)
    wait(lambda: window.idle and window.context_preview.state is ContextPreviewState.CONTEXT)
    assert window.focusWidget() is window.context_preview.body
    QTest.keyClick(window.context_preview.body, Qt.Key.Key_Backtab)
    settle(qapp, 2)
    assert window.focusWidget() is window.coded_quotations
    QTest.keyClick(window.coded_quotations, Qt.Key.Key_Tab)
    settle(qapp, 2)
    assert window.focusWidget() is window.context_preview.body
    QTest.keyClick(window.context_preview.body, Qt.Key.Key_Escape)
    settle(qapp, 2)
    assert window.focusWidget() is window.coded_quotations


# --- 4. Modal dialogs: 4 QPlainTextEdit forms, ComparisonDialog, Document/RetrievalFilterDialog + Escape -------------


def _exec_and_escape(dialog: QDialog, on_open: Callable[[], None]) -> int:
    def run_step() -> None:
        on_open()
        QTest.keyClick(dialog, Qt.Key.Key_Escape)

    QTimer.singleShot(20, run_step)
    result = dialog.exec()
    dialog.deleteLater()
    return result


def test_all_four_plaintext_dialogs_exit_on_tab_without_inserting_tab_and_dismiss_on_escape(
    qapp: QApplication,
) -> None:
    # 1) CodeEditDialog
    code_dlg = CodeEditDialog(None, "Tema", "Inicial", "#336699")
    assert code_dlg.description.tabChangesFocus()
    code_checked: list[bool] = []

    def check_code() -> None:
        code_dlg.description.setFocus(Qt.FocusReason.TabFocusReason)
        settle(qapp, 2)
        QTest.keyClick(code_dlg.description, Qt.Key.Key_Tab)
        settle(qapp, 2)
        code_checked.append(
            code_dlg.focusWidget() is not code_dlg.description and "\t" not in code_dlg.description.toPlainText()
        )

    assert _exec_and_escape(code_dlg, check_code) == QDialog.DialogCode.Rejected
    assert code_checked == [True]

    # 2) GroupFormDialog
    group_dlg = GroupFormDialog(None, messages.GROUP_FORM_NEW, "Norte", "Nota")
    assert group_dlg.description_edit.tabChangesFocus()
    group_checked: list[bool] = []

    def check_group() -> None:
        group_dlg.description_edit.setFocus(Qt.FocusReason.TabFocusReason)
        settle(qapp, 2)
        QTest.keyClick(group_dlg.description_edit, Qt.Key.Key_Tab)
        settle(qapp, 2)
        group_checked.append(
            group_dlg.focusWidget() is not group_dlg.description_edit
            and "\t" not in group_dlg.description_edit.toPlainText()
        )

    assert _exec_and_escape(group_dlg, check_group) == QDialog.DialogCode.Rejected
    assert group_checked == [True]

    # 3) AttributeFormDialog
    attr_dlg = AttributeFormDialog(None, messages.ATTRIBUTE_FORM_NEW, "Sector", "Desc", None)
    assert attr_dlg.description_edit.tabChangesFocus()
    attr_checked: list[bool] = []

    def check_attr() -> None:
        attr_dlg.description_edit.setFocus(Qt.FocusReason.TabFocusReason)
        settle(qapp, 2)
        QTest.keyClick(attr_dlg.description_edit, Qt.Key.Key_Tab)
        settle(qapp, 2)
        attr_checked.append(
            attr_dlg.focusWidget() is not attr_dlg.description_edit
            and "\t" not in attr_dlg.description_edit.toPlainText()
        )

    assert _exec_and_escape(attr_dlg, check_attr) == QDialog.DialogCode.Rejected
    assert attr_checked == [True]

    # 4) DocumentAttributesDialog (ExactTextEdit + scroll NoFocus)
    rows = (
        AttributeValueRow(AttributeId("a1"), "Sector", AttributeType.TEXT, "", "Rural"),
        AttributeValueRow(AttributeId("a2"), "Edad", AttributeType.NUMBER, "", "42"),
    )
    doc_attr_dlg = DocumentAttributesDialog(None, "Doc A", rows)
    scrolls = doc_attr_dlg.findChildren(QScrollArea)
    assert len(scrolls) == 1
    assert scrolls[0].focusPolicy() == Qt.FocusPolicy.NoFocus
    text_editors = doc_attr_dlg.findChildren(ExactTextEdit)
    assert len(text_editors) == 1
    exact = text_editors[0]
    assert exact.tabChangesFocus()
    doc_attr_checked: list[bool] = []

    def check_doc_attr() -> None:
        exact.setFocus(Qt.FocusReason.TabFocusReason)
        settle(qapp, 2)
        QTest.keyClick(exact, Qt.Key.Key_Tab)
        settle(qapp, 2)
        nxt = doc_attr_dlg.focusWidget()
        doc_attr_checked.append(nxt is not exact and nxt is not scrolls[0] and "\t" not in exact.toPlainText())

    assert _exec_and_escape(doc_attr_dlg, check_doc_attr) == QDialog.DialogCode.Rejected
    assert doc_attr_checked == [True]


def test_comparison_and_filter_dialogs_tab_order_and_escape(qapp: QApplication) -> None:
    codes = (
        CodeNode(
            code_id=CodeId(new_id()),
            parent_id=None,
            name="Tema",
            color=None,
            is_codable=True,
            depth=0,
        ),
    )
    options = DocumentFilterOptions(
        3,
        (GroupChoice(DocumentGroupId(new_id()), "Norte", 1), GroupChoice(DocumentGroupId(new_id()), "Sur", 1)),
        (
            AttributeChoices(
                AttributeId(new_id()),
                "Sector",
                AttributeType.TEXT,
                (ValueChoice("Rural", 1), ValueChoice("Urbano", 1)),
                1,
            ),
        ),
    )

    # ComparisonDialog Tab order: code -> subcodes -> radios -> attribute -> slices -> up -> down -> ok -> cancel
    comp = ComparisonDialog(None, codes, options)
    comp_seen: list[QWidget | None] = []

    def check_comp() -> None:
        comp.attribute_radio.setChecked(True)
        settle(qapp, 2)
        # 3 slices exist (Sin valor, Rural, Urbano); select middle row so BOTH move_up and move_down are enabled.
        comp.slices_list.item(0).setCheckState(Qt.CheckState.Checked)
        comp.slices_list.item(1).setCheckState(Qt.CheckState.Checked)
        comp.slices_list.setCurrentRow(1)
        settle(qapp, 2)
        comp.code_combo.setFocus(Qt.FocusReason.TabFocusReason)
        settle(qapp, 2)
        for _ in range(10):
            cur = comp.focusWidget()
            comp_seen.append(cur)
            assert cur is not None
            QTest.keyClick(cur, Qt.Key.Key_Tab)
            settle(qapp, 1)

    assert _exec_and_escape(comp, check_comp) == QDialog.DialogCode.Rejected
    assert comp_seen[0] is comp.code_combo
    assert comp_seen[1] is comp.include_subcodes_check
    assert comp_seen[2] in (comp.groups_radio, comp.attribute_radio)
    tail_start = comp_seen.index(comp.attribute_combo)
    assert comp_seen[tail_start : tail_start + 6] == [
        comp.attribute_combo,
        comp.slices_list,
        comp.move_up_button,
        comp.move_down_button,
        comp.accept_button,
        comp.cancel_button,
    ]

    # DocumentFilterDialog Tab order: tree -> apply -> cancel -> clear
    doc_filter = DocumentFilterDialog(None, options, EMPTY_FILTER)
    df_seen: list[QWidget | None] = []

    def check_df() -> None:
        doc_filter.tree.setFocus(Qt.FocusReason.TabFocusReason)
        settle(qapp, 2)
        for _ in range(4):
            cur = doc_filter.focusWidget()
            df_seen.append(cur)
            assert cur is not None
            QTest.keyClick(cur, Qt.Key.Key_Tab)
            settle(qapp, 1)

    assert _exec_and_escape(doc_filter, check_df) == QDialog.DialogCode.Rejected
    assert df_seen == [
        doc_filter.tree,
        doc_filter.apply_button,
        doc_filter.cancel_button,
        doc_filter.clear_button,
    ]

    # RetrievalFilterDialog inherits exact Tab order: tree -> apply -> cancel -> clear
    ret_options = RetrievalFilterOptions((DocumentChoice(DocumentId(new_id()), "Doc A"),), options)
    ret_filter = RetrievalFilterDialog(None, ret_options, EMPTY_RETRIEVAL_FILTER)
    rf_seen: list[QWidget | None] = []

    def check_rf() -> None:
        ret_filter.tree.setFocus(Qt.FocusReason.TabFocusReason)
        settle(qapp, 2)
        for _ in range(4):
            cur = ret_filter.focusWidget()
            rf_seen.append(cur)
            assert cur is not None
            QTest.keyClick(cur, Qt.Key.Key_Tab)
            settle(qapp, 1)

    assert _exec_and_escape(ret_filter, check_rf) == QDialog.DialogCode.Rejected
    assert rf_seen == [
        ret_filter.tree,
        ret_filter.apply_button,
        ret_filter.cancel_button,
        ret_filter.clear_button,
    ]


# --- 5. Context menu parity (UX_WORKFLOWS.md:18) ----------------------------------------------------------------------


def test_document_quotations_context_menu_has_remove_coding_and_other_menus_untouched(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build_project(tmp_path)
    open_project(window, prompts, qapp, wait, built.path)

    # Exact context menu parity on document_quotations without altering documents or coded_quotations.
    assert window.action_remove_coding in window.document_quotations.actions()
    assert window.action_quotation_comment in window.document_quotations.actions()
    assert window.action_quotation_memos in window.document_quotations.actions()
    assert window.documents.actions() == [
        window.action_filter_documents,
        window.action_clear_filter,
        window.action_delete_document,
    ]
    assert window.coded_quotations.actions() == [
        window.action_view_context,
        window.action_delete_quotation,
        window.action_filter_retrieval,
        window.action_clear_retrieval_filter,
        window.action_retrieval_details,
        window.action_export_retrieval,
    ]

    # Select doc_a and its coded quotation, then trigger action_remove_coding from document_quotations.actions().
    window.documents.setCurrentRow(0)
    wait(lambda: window.idle and window.document_quotations.count() == 1)
    window.document_quotations.setCurrentRow(0)
    settle(qapp, 2)
    assert window.action_remove_coding.isEnabled()

    remove_action = next(a for a in window.document_quotations.actions() if a is window.action_remove_coding)
    prompts.coding_choices.append(0)
    prompts.confirmations.append(True)
    remove_action.trigger()
    wait(lambda: window.idle and len(window._quotations[built.quote_id].codings) == 1)
    assert len(window._quotations[built.quote_id].codings) == 1


# --- 6. Unified modal focus restoration + A9.3c3.2 incidental-focus protection ----------------------------------------


class FocusStealingCancelPrompts(FakePrompts):
    """Prompts that open a real modal QDialog (shifting focus away) and then dismiss/cancel it."""

    def _steal_and_cancel(self, parent: QWidget) -> None:
        dialog = QDialog(parent)
        dialog.setModal(True)
        QTimer.singleShot(15, dialog.reject)
        dialog.exec()
        dialog.deleteLater()

    def new_project(self, parent: QWidget) -> tuple[Path, str, str] | None:
        self._steal_and_cancel(parent)
        return None

    def open_project(self, parent: QWidget) -> Path | None:
        if self.open is not None:
            return super().open_project(parent)
        self._steal_and_cancel(parent)
        return None

    def import_document(self, parent: QWidget) -> Path | None:
        self._steal_and_cancel(parent)
        return None

    def code_name(self, parent: QWidget) -> str | None:
        self._steal_and_cancel(parent)
        return None

    def edit_code(
        self, parent: QWidget, name: str, description: str, color: str | None
    ) -> tuple[str, str, str | None] | None:
        self._steal_and_cancel(parent)
        return None

    def choose_parent(self, parent: QWidget, labels: tuple[str, ...], current: int) -> int | None:
        self._steal_and_cancel(parent)
        return None

    def author_name(self, parent: QWidget) -> str | None:
        self._steal_and_cancel(parent)
        return None

    def choose_coding(self, parent: QWidget, labels: tuple[str, ...], current: int) -> int | None:
        self._steal_and_cancel(parent)
        return None

    def group_form(self, parent: QWidget, title: str, name: str, description: str) -> tuple[str, str] | None:
        self._steal_and_cancel(parent)
        return None

    def choose_group_members(
        self, parent: QWidget, group_name: str, labels: tuple[str, ...], checked: frozenset[int]
    ) -> frozenset[int] | None:
        self._steal_and_cancel(parent)
        return None

    def confirm_group_action(self, parent: QWidget, title: str, text: str, accept_label: str) -> bool:
        self._steal_and_cancel(parent)
        return False

    def attribute_form(
        self, parent: QWidget, title: str, name: str, description: str, value_type: AttributeType | None
    ) -> tuple[str, str, AttributeType] | None:
        self._steal_and_cancel(parent)
        return None

    def confirm_attribute_action(self, parent: QWidget, title: str, text: str, accept_label: str) -> bool:
        self._steal_and_cancel(parent)
        return False

    def edit_document_attributes(
        self, parent: QWidget, document_name: str, rows: tuple[AttributeValueRow, ...]
    ) -> dict[AttributeId, str | None] | None:
        self._steal_and_cancel(parent)
        return None

    def choose_document_filter(
        self, parent: QWidget, options: DocumentFilterOptions, current: DocumentFilter
    ) -> DocumentFilter | None:
        self._steal_and_cancel(parent)
        return None

    def choose_retrieval_filter(
        self, parent: QWidget, options: RetrievalFilterOptions, current: RetrievalFilter
    ) -> RetrievalFilter | None:
        self._steal_and_cancel(parent)
        return None

    def export_destination(self, parent: QWidget) -> tuple[Path, ExportFormat] | None:
        self._steal_and_cancel(parent)
        return None

    def codebook_destination(self, parent: QWidget) -> tuple[Path, ExportFormat] | None:
        self._steal_and_cancel(parent)
        return None

    def retrieval_destination(self, parent: QWidget) -> tuple[Path, ExportFormat] | None:
        self._steal_and_cancel(parent)
        return None

    def memo_export_destination(self, parent: QWidget, *, single: bool) -> Path | None:
        self._steal_and_cancel(parent)
        return None

    def search_export_destination(self, parent: QWidget) -> tuple[Path, ExportFormat] | None:
        self._steal_and_cancel(parent)
        return None

    def comparative_export_destination(self, parent: QWidget) -> tuple[Path, ExportFormat] | None:
        self._steal_and_cancel(parent)
        return None


def test_unified_modal_focus_restoration_and_a93c32_incidental_focus_protection(
    qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build_project(tmp_path)
    prompts = FocusStealingCancelPrompts()
    window = MainWindow(prompts=prompts)
    try:
        window.resize(1280, 720)
        activate_window(window, qapp)

        # 1) Closed project: new_project & open_project cancel restores focus even when project_open is False.
        window.codes.setFocus(Qt.FocusReason.OtherFocusReason)
        settle(qapp, 2)
        assert window.focusWidget() is window.codes
        window.new_project()
        settle(qapp, 2)
        assert window.focusWidget() is window.codes
        window.open_project()
        settle(qapp, 2)
        assert window.focusWidget() is window.codes

        # 2) Open project with NO current document: cancelling a modal from documents preserves A9.3c3.2 protection.
        prompts.open = built.path
        window.action_open.trigger()
        wait(lambda: window.idle and window._project_open and window.documents.count() == 2)
        prompts.open = None
        assert window.documents.currentRow() == -1
        window.documents.setFocus(Qt.FocusReason.OtherFocusReason)
        settle(qapp, 2)
        requests_before = len(window.request_log)
        window.import_document()
        settle(qapp, 2)
        assert window.focusWidget() is window.documents
        assert window.documents.currentRow() == -1
        assert window._document_request is None
        assert len(window.request_log) == requests_before

        # 3) Select entities and verify focus restoration across all previously-unrestored modal flows.
        window.documents.setCurrentRow(0)
        wait(lambda: window.idle and window._binding is not None and window.doc_attribute_table.rowCount() == 2)
        window.document_quotations.setCurrentRow(0)
        assert window.codes.select_code(built.code_root)
        wait(lambda: window.idle and window.coded_quotations.count() >= 1)
        window.groups.setCurrentRow(0)
        window.attributes.setCurrentCell(0, 0)
        settle(qapp, 2)

        sync_flows: list[tuple[str, QWidget, Callable[[], None]]] = [
            ("import_document", window.text_view, window.import_document),
            ("new_code", window.codes, window.new_code),
            ("edit_code", window.codes, window.edit_code),
            ("move_code", window.codes, window.move_code),
            ("add_author", window.author_combo, window.add_author),
            ("remove_coding", window.document_quotations, window.remove_coding),
            ("new_group", window.groups, window.new_group),
            ("edit_group", window.groups, window.edit_group),
            ("edit_group_members", window.groups, window.edit_group_members),
            ("delete_group", window.groups, window.delete_group),
            ("new_attribute", window.attributes, window.new_attribute),
            ("edit_attribute", window.attributes, window.edit_attribute),
            ("delete_attribute", window.attributes, window.delete_attribute),
            ("edit_document_attributes", window.doc_attribute_table, window.edit_document_attributes),
            ("export_results", window.text_view, window.export_results),
            ("export_codebook", window.codes, window.export_codebook),
            ("export_shown_retrieval", window.coded_quotations, window.export_shown_retrieval),
            ("export_all_memos", window.text_view, window.export_all_memos),
        ]
        for label, invoker, trigger in sync_flows:
            if invoker is window.coded_quotations:
                window.show_retrieval_tab()
            else:
                window.show_document_tab()
            invoker.setFocus(Qt.FocusReason.OtherFocusReason)
            settle(qapp, 2)
            assert window.focusWidget() is invoker, label
            trigger()
            settle(qapp, 2)
            assert window.focusWidget() is invoker, f"focus not restored after cancelling {label}"

        # 4) Async filter modals: document filter & retrieval filter restore focus on cancel.
        window.show_document_tab()
        window.filter_button.setFocus(Qt.FocusReason.OtherFocusReason)
        settle(qapp, 2)
        window.open_filter_dialog()
        wait(lambda: window.idle and not window._filter_dialog_wanted)
        settle(qapp, 2)
        assert window.focusWidget() is window.filter_button

        window.show_retrieval_tab()
        window.retrieval_filter_button.setFocus(Qt.FocusReason.OtherFocusReason)
        settle(qapp, 2)
        window.open_retrieval_filter_dialog()
        wait(lambda: window.idle and not window._retrieval_dialog_wanted and not window._retrieval_dialog_open)
        settle(qapp, 2)
        assert window.focusWidget() is window.retrieval_filter_button

        # 5) Memo, search, and comparison export modals restore focus on cancel.
        window.show_memos_tab()
        wait(lambda: window.idle and window.memos_panel.memo_list.count() == 1)
        window.memos_panel.memo_list.setCurrentRow(0)
        wait(lambda: window.idle and window.memos_panel.mode == "loaded")
        window.memos_panel.export_button.setFocus(Qt.FocusReason.OtherFocusReason)
        settle(qapp, 2)
        window.export_current_memo()
        settle(qapp, 2)
        assert window.focusWidget() is window.memos_panel.export_button

        window.show_search_tab()
        window.search_panel.query_edit.setText("regi\u00f3n")
        window.search_panel.search_button.click()
        wait(lambda: window.idle and window.search_panel.results_table.rowCount() == 2)
        window.search_panel.export_button.setFocus(Qt.FocusReason.OtherFocusReason)
        settle(qapp, 2)
        window.export_search_results()
        settle(qapp, 2)
        assert window.focusWidget() is window.search_panel.export_button

        q2 = ComparativeQuery(built.code_root, True, GroupComparison((built.group_norte, built.group_sur)))
        prompts.comparison_choices.append(q2)
        window.action_configure_comparison.trigger()
        wait(lambda: window.idle and len(window.comparison_panel.slice_cards) == 2)
        window.comparison_panel.export_button.setFocus(Qt.FocusReason.OtherFocusReason)
        settle(qapp, 2)
        window.export_comparison()
        settle(qapp, 2)
        assert window.focusWidget() is window.comparison_panel.export_button
    finally:
        window.close()
        window.worker.wait(30000)
        window.deleteLater()
        qapp.processEvents()
