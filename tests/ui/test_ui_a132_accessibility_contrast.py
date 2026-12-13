"""Stage A13.2: screen reader (UIA) semantics, content-free live announcements,
Windows High Contrast themes, and color-independent rendering.

Synthetic data only; runs both offscreen (in ``tools/check.py``) and natively on Windows
(``ASPICIOQDA_UI_TEST_PLATFORM=windows``).
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QAccessible, QColor, QFontMetrics, QPalette, QTextCharFormat
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QLabel,
    QLineEdit,
    QPushButton,
    QSplitter,
    QTabWidget,
    QToolBar,
    QToolButton,
    QWidget,
)
from tests.ui.conftest import FakePrompts
from tests.ui.test_ui_a93c2a_context_preview import make_context

from aspicioqda.app import commands
from aspicioqda.app.attributes import AttributeValueRow, create_attribute, set_document_attributes
from aspicioqda.app.document_filters import AttributeChoices, DocumentFilterOptions, GroupChoice, ValueChoice
from aspicioqda.app.groups import create_document_group, set_group_members
from aspicioqda.app.memos import MemoSummary, MemoTarget, create_memo, link_memo
from aspicioqda.app.queries import CodeNode, DocumentSummary, QuotationView
from aspicioqda.app.retrieval import DocumentChoice, RetrievalFilterOptions
from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.domain.attribute_values import AttributeType
from aspicioqda.domain.comparative import ComparativeQuery, GroupComparison
from aspicioqda.domain.document_filter import EMPTY_FILTER, DocumentFilter
from aspicioqda.domain.ids import (
    AttributeId,
    AuthorId,
    CodeId,
    DocumentGroupId,
    DocumentId,
    MemoId,
    QuotationId,
    RevisionId,
    new_id,
)
from aspicioqda.domain.offsets import CodePoint, CpRange
from aspicioqda.domain.retrieval_filter import EMPTY_RETRIEVAL_FILTER, RetrievalFilter
from aspicioqda.interchange.coded_quotations import ExportFormat
from aspicioqda.ui import accessibility, messages, theme
from aspicioqda.ui import worker as worker_module
from aspicioqda.ui.attribute_dialogs import AttributeFormDialog, DocumentAttributesDialog
from aspicioqda.ui.code_tree import CodeEditDialog
from aspicioqda.ui.comparison_dialog import ComparisonDialog
from aspicioqda.ui.context_dialog import ContextDialog
from aspicioqda.ui.context_preview import ContextPreviewState
from aspicioqda.ui.filter_dialog import DocumentFilterDialog, ElidedLabel, RetrievalFilterDialog
from aspicioqda.ui.group_dialogs import GroupFormDialog, GroupMembersDialog
from aspicioqda.ui.main_window import (
    HIGHLIGHT,
    HIGHLIGHT_SEARCH,
    HIGHLIGHT_SELECTED,
    MainWindow,
    _RetrievalDetailsDialog,
)
from aspicioqda.ui.memo_dialogs import MemoCreateDialog, MemoLinkDialog, QuotationCommentDialog, TargetMemosDialog
from aspicioqda.ui.refi_report_dialog import RefiExportReportDialog
from aspicioqda.ui.search_panel import MATCH_TINT
from aspicioqda.ui.worker import ErrorInfo, MemoLinkOptions

type Wait = Callable[[Callable[[], bool]], None]

NATIVE = os.environ.get("ASPICIOQDA_UI_TEST_PLATFORM", "offscreen") == "windows"


@dataclass(frozen=True)
class BuiltProject:
    path: Path
    doc_a: DocumentId
    doc_b: DocumentId
    code_black: CodeId
    code_white: CodeId
    code_none: CodeId
    group_norte: DocumentGroupId
    group_sur: DocumentGroupId
    attr_sector: AttributeId
    attr_edad: AttributeId
    quote_id: str
    memo_id: MemoId


def settle(qapp: QApplication, rounds: int = 4) -> None:
    for _ in range(rounds):
        qapp.processEvents()


def activate_window(window: MainWindow, qapp: QApplication) -> None:
    window.show()
    window.raise_()
    window.activateWindow()
    settle(qapp, 6)


def open_project(window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, path: Path) -> None:
    prompts.open = path
    window.action_open.trigger()
    wait(lambda: window.idle and window._project_open and window.documents.count() >= 2)
    settle(qapp, 4)


def _palette_from_hex(
    *,
    window: str,
    window_text: str,
    base: str,
    text: str,
    button: str,
    button_text: str,
    highlight: str,
    highlighted_text: str,
    link: str,
) -> QPalette:
    pal = QPalette()
    mapping = (
        (QPalette.ColorRole.Window, window),
        (QPalette.ColorRole.WindowText, window_text),
        (QPalette.ColorRole.Base, base),
        (QPalette.ColorRole.Text, text),
        (QPalette.ColorRole.Button, button),
        (QPalette.ColorRole.ButtonText, button_text),
        (QPalette.ColorRole.Highlight, highlight),
        (QPalette.ColorRole.HighlightedText, highlighted_text),
        (QPalette.ColorRole.Link, link),
    )
    for role, hex_color in mapping:
        pal.setColor(role, QColor(hex_color))
    return pal


def make_hc_palette(name: str) -> QPalette:
    """Construct exact Windows 11 High Contrast palette schemes (Night Sky, Aquatic, Dusk, Desert)."""
    schemes = {
        "Night Sky": dict(
            window="#000000",
            window_text="#ffffff",
            base="#000000",
            text="#ffffff",
            button="#000000",
            button_text="#ffffff",
            highlight="#ffee32",
            highlighted_text="#000000",
            link="#8080ff",
        ),
        "Aquatic": dict(
            window="#202020",
            window_text="#ffffff",
            base="#202020",
            text="#ffffff",
            button="#202020",
            button_text="#ffffff",
            highlight="#8ee3f0",
            highlighted_text="#263b50",
            link="#75e9fc",
        ),
        "Dusk": dict(
            window="#2d3236",
            window_text="#ffffff",
            base="#2d3236",
            text="#ffffff",
            button="#2d3236",
            button_text="#ffffff",
            highlight="#a1bfde",
            highlighted_text="#212d3b",
            link="#70ebde",
        ),
        "Desert": dict(
            window="#fffaef",
            window_text="#3d3d3d",
            base="#fffaef",
            text="#3d3d3d",
            button="#fffaef",
            button_text="#202020",
            highlight="#903909",
            highlighted_text="#fff5e3",
            link="#6700ce",
        ),
    }
    return _palette_from_hex(**schemes[name])


def make_standard_light_palette() -> QPalette:
    return _palette_from_hex(
        window="#f3f3f3",
        window_text="#000000",
        base="#ffffff",
        text="#000000",
        button="#ffffff",
        button_text="#000000",
        highlight="#454e5e",
        highlighted_text="#ffffff",
        link="#292f40",
    )


def make_standard_dark_palette() -> QPalette:
    return _palette_from_hex(
        window="#202020",
        window_text="#ffffff",
        base="#191919",
        text="#ffffff",
        button="#333333",
        button_text="#ffffff",
        highlight="#0078d4",
        highlighted_text="#ffffff",
        link="#4cc2ff",
    )


def build_project(tmp_path: Path) -> BuiltProject:
    tmp_path.mkdir(parents=True, exist_ok=True)
    path = tmp_path / "p.aspicio"
    doc_a_file = tmp_path / "entrevista_a.txt"
    doc_b_file = tmp_path / "entrevista_b.txt"
    doc_a_file.write_text("Soberan\u00eda alimentaria y caf\u00e9 en la regi\u00f3n norte.\n", encoding="utf-8")
    doc_b_file.write_text("Participaci\u00f3n comunitaria en la regi\u00f3n sur.\n", encoding="utf-8")

    created = ProjectSession.create(path, project_name="Proyecto A13.2", author_name="Investigadora")
    assert isinstance(created, SessionOpened)
    session = created.session
    try:
        doc_a = commands.import_text_document(session, doc_a_file).document_id
        doc_b = commands.import_text_document(session, doc_b_file).document_id
        code_black = commands.create_code(session, "Tema Negro", color="#000000")
        code_white = commands.create_code(session, "Tema Blanco", color="#ffffff")
        code_none = commands.create_code(session, "Tema Sin Color", parent_id=code_black)

        q1 = commands.create_quotation(session, doc_a, 0, 21)
        q2 = commands.create_quotation(session, doc_a, 24, 34)
        commands.apply_code(session, q1.quotation_id, code_black)
        commands.apply_code(session, q1.quotation_id, code_none)
        commands.apply_code(session, q2.quotation_id, code_white)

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
        memo_id = create_memo(session, "Memo A13.2", "Nota anal\u00edtica sint\u00e9tica.")
        link_memo(session, memo_id, MemoTarget.code(code_black))
    finally:
        session.close()

    opened = ProjectSession.open(path)
    assert isinstance(opened, SessionOpened)
    opened.session.close()

    return BuiltProject(
        path=path,
        doc_a=doc_a,
        doc_b=doc_b,
        code_black=code_black,
        code_white=code_white,
        code_none=code_none,
        group_norte=group_norte,
        group_sur=group_sur,
        attr_sector=attr_sector,
        attr_edad=attr_edad,
        quote_id=str(q1.quotation_id),
        memo_id=memo_id,
    )


def _assert_uia(widget: QWidget, expected_role: QAccessible.Role, *, non_empty_name: bool = True) -> str:
    iface = QAccessible.queryAccessibleInterface(widget)
    assert iface is not None and iface.isValid(), widget.objectName() or type(widget).__name__
    assert iface.role() == expected_role, (widget.objectName(), iface.role(), expected_role)
    name = iface.text(QAccessible.Text.Name)
    if non_empty_name:
        assert name.strip(), f"empty UIA Name on {widget.objectName() or type(widget).__name__}"
    return name


def _has_buddy_label(root: QWidget, target: QWidget) -> bool:
    return any(lbl.buddy() is target for lbl in root.findChildren(QLabel))


# --- 1. UIA semantics, buddies & non-redundant labels on MainWindow -------------------------------------------------


def test_main_window_uia_names_roles_buddies_and_nonredundant_labels(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build_project(tmp_path)
    window.resize(1280, 720)
    activate_window(window, qapp)

    # Core 10 unnamed widgets + banner + coded_counts before opening project.
    expectations: list[tuple[QWidget, QAccessible.Role, str, bool]] = [
        (window.author_combo, QAccessible.Role.ComboBox, messages.AUTHOR_ACCESSIBLE, True),
        (window.documents, QAccessible.Role.List, messages.DOCUMENTS_ACCESSIBLE, True),
        (window.groups, QAccessible.Role.List, messages.GROUPS_TITLE, True),
        (window.group_members, QAccessible.Role.List, messages.GROUP_MEMBERS_TITLE, True),
        (window.text_view, QAccessible.Role.EditableText, messages.DOCUMENT_TEXT_ACCESSIBLE, False),
        (window.document_quotations, QAccessible.Role.List, messages.DOCUMENT_QUOTATIONS_ACCESSIBLE, True),
        (window.codes, QAccessible.Role.Tree, messages.CODES_TREE_ACCESSIBLE, True),
        (window.coded_quotations, QAccessible.Role.List, messages.RETRIEVAL_TAB_TITLE, True),
        (window.attributes, QAccessible.Role.Table, messages.ATTRIBUTES_TITLE, True),
        (window.doc_attribute_table, QAccessible.Role.Table, messages.DOCUMENT_ATTRIBUTES_TITLE, True),
        (window.banner, QAccessible.Role.StaticText, messages.BANNER_ACCESSIBLE, False),
    ]
    for widget, role, expected_name, needs_buddy in expectations:
        got_name = _assert_uia(widget, role)
        assert got_name == expected_name, (widget.objectName(), got_name, expected_name)
        if needs_buddy:
            assert _has_buddy_label(window, widget), f"missing QLabel.setBuddy for {widget.objectName()}"

    text_iface = QAccessible.queryAccessibleInterface(window.text_view)
    assert text_iface is not None
    assert text_iface.text(QAccessible.Text.Description) == messages.DOCUMENT_TEXT_ACCESSIBLE_DESCRIPTION

    # _button_row buttons have clean objectName and Spanish UIA Name without ellipsis.
    for row_name in ("attributeActions", "documentAttributeActions"):
        row_widget = window.attribute_panel.findChild(QWidget, row_name)
        assert row_widget is not None
        buttons = row_widget.findChildren(QToolButton)
        assert buttons
        for btn in buttons:
            assert btn.objectName().startswith(row_name)
            btn_name = _assert_uia(btn, QAccessible.Role.PushButton)
            assert not btn_name.endswith("\u2026")

    # coded_counts keeps accessibleName() == "" when empty/unfiltered (A9.2e), yet UIA Name stays non-empty.
    assert window.coded_counts.accessibleName() == ""
    assert _assert_uia(window.coded_counts, QAccessible.Role.StaticText) == messages.CODED_COUNTS_ACCESSIBLE

    open_project(window, prompts, qapp, wait, built.path)
    window.documents.setCurrentRow(0)
    wait(lambda: window.idle and window._binding is not None and window.doc_attribute_table.rowCount() == 2)
    assert window.codes.select_code(built.code_black)
    wait(lambda: window.idle and window.coded_quotations.count() >= 1)

    # Unfiltered coded_counts: widget.accessibleName() == "", UIA Name == full counts text, Description non-redundant.
    assert window.coded_counts.accessibleName() == ""
    counts_iface = QAccessible.queryAccessibleInterface(window.coded_counts)
    assert counts_iface is not None
    assert counts_iface.text(QAccessible.Text.Name) == window.coded_counts.text()
    assert counts_iface.text(QAccessible.Text.Description) == ""

    # Filtered coded_counts: widget.accessibleName() == full counts text == toolTip, UIA Description omits duplicate.
    window._apply_retrieval_filter(RetrievalFilter.of([built.doc_a], EMPTY_FILTER))
    wait(lambda: window.idle and not window.coded_counts.wordWrap())
    assert window.coded_counts.accessibleName() == window.coded_counts.text()
    assert counts_iface.text(QAccessible.Text.Name) == window.coded_counts.text()
    assert counts_iface.text(QAccessible.Text.Description) == ""

    # ElidedLabel preserves toolTip and accessibleName, omits duplicate Description, keeps distinct Description.
    status_iface = QAccessible.queryAccessibleInterface(window.status_label)
    assert status_iface is not None
    assert window.status_label.toolTip() == window.status_label.accessibleName()
    assert status_iface.text(QAccessible.Text.Name) == window.status_label.text()
    assert status_iface.text(QAccessible.Text.Description) == ""

    summary_iface = QAccessible.queryAccessibleInterface(window.retrieval_filter_summary)
    assert summary_iface is not None
    assert summary_iface.text(QAccessible.Text.Name) == window.retrieval_filter_summary.accessibleName()
    assert summary_iface.text(QAccessible.Text.Description) == window.retrieval_filter_summary.accessibleDescription()
    assert summary_iface.text(QAccessible.Text.Description) != summary_iface.text(QAccessible.Text.Name)

    standalone = ElidedLabel("Texto resumen")
    assert standalone.toolTip() == "Texto resumen" and standalone.accessibleName() == "Texto resumen"
    standalone_iface = QAccessible.queryAccessibleInterface(standalone)
    assert standalone_iface is not None
    assert standalone_iface.text(QAccessible.Text.Name) == "Texto resumen"
    assert standalone_iface.text(QAccessible.Text.Description) == ""


# --- 2. UIA semantics & buddy wiring across ALL 15 modal dialogs ----------------------------------------------------


def test_all_15_dialogs_uia_semantics_buddies_and_live_descriptions(qapp: QApplication) -> None:
    doc_id = DocumentId(new_id())
    code_id = CodeId(new_id())
    group_id = DocumentGroupId(new_id())
    attr_text = AttributeId(new_id())
    attr_num = AttributeId(new_id())
    attr_date = AttributeId(new_id())
    attr_bool = AttributeId(new_id())
    memo_id = MemoId(new_id())
    quote_id = QuotationId(new_id())
    rev_id = RevisionId(new_id())
    author_id = AuthorId(new_id())
    sha = "0" * 64

    codes = (CodeNode(code_id, None, "Tema", "#336699", True, 0),)
    filter_opts = DocumentFilterOptions(
        2,
        (GroupChoice(group_id, "Norte", 1),),
        (
            AttributeChoices(attr_text, "Sector", AttributeType.TEXT, (ValueChoice("Rural", 1),), 0),
            AttributeChoices(attr_num, "Edad", AttributeType.NUMBER, (ValueChoice("42", 1),), 0),
        ),
    )
    ret_opts = RetrievalFilterOptions((DocumentChoice(doc_id, "Doc A"),), filter_opts)
    q_view = QuotationView(
        quote_id, doc_id, rev_id, sha, CodePoint(0), CodePoint(5), "Texto", "Nota inicial", author_id
    )
    memo_sum = MemoSummary(memo_id, "Memo 1", "2026-12-01", author_id, "2026-12-01", author_id, 0, 0, 1)
    doc_sum = DocumentSummary(doc_id, "Doc A", rev_id, 1, "txt", 5)
    link_opts = MemoLinkOptions((doc_sum,), codes, ((doc_id, "Doc A", q_view),))

    # 1 & 2) AttributeFormDialog (create + edit)
    attr_new = AttributeFormDialog(None, messages.ATTRIBUTE_FORM_NEW, "", "", None)
    assert _assert_uia(attr_new, QAccessible.Role.Dialog) == messages.ATTRIBUTE_FORM_NEW
    assert _assert_uia(attr_new.name_edit, QAccessible.Role.EditableText) == messages.ATTRIBUTE_FORM_NAME_ACCESSIBLE
    assert attr_new.type_combo is not None
    assert _assert_uia(attr_new.type_combo, QAccessible.Role.ComboBox) == messages.ATTRIBUTE_FORM_TYPE_ACCESSIBLE
    assert (
        _assert_uia(attr_new.description_edit, QAccessible.Role.EditableText)
        == messages.ATTRIBUTE_FORM_DESCRIPTION_ACCESSIBLE
    )
    assert _has_buddy_label(attr_new, attr_new.name_edit)
    assert _has_buddy_label(attr_new, attr_new.type_combo)
    assert _has_buddy_label(attr_new, attr_new.description_edit)

    attr_edit = AttributeFormDialog(None, messages.ATTRIBUTE_FORM_EDIT, "Edad", "", AttributeType.NUMBER)
    assert _assert_uia(attr_edit, QAccessible.Role.Dialog) == messages.ATTRIBUTE_FORM_EDIT

    # 3) DocumentAttributesDialog (4 types, distinct names & Sin valor, live accessibleDescription)
    rows = (
        AttributeValueRow(attr_text, "Sector", AttributeType.TEXT, "Desc", "Rural"),
        AttributeValueRow(attr_num, "Edad", AttributeType.NUMBER, "", "3.5"),
        AttributeValueRow(attr_date, "Fecha", AttributeType.DATE, "", "2026-12-01"),
        AttributeValueRow(attr_bool, "Activo", AttributeType.BOOLEAN, "", None),
    )
    doc_attrs = DocumentAttributesDialog(None, "Doc A", rows)
    assert _assert_uia(doc_attrs, QAccessible.Role.Dialog) == messages.EDIT_DOCUMENT_ATTRIBUTES.rstrip("\u2026")
    assert _assert_uia(doc_attrs.banner, QAccessible.Role.StaticText) == messages.BANNER_ACCESSIBLE
    seen_none_names: list[str] = []
    for entry in doc_attrs._rows:
        assert _has_buddy_label(doc_attrs, entry.editor)
        expected_editor_name = f"{entry.row.name} ({messages.attribute_type_label(entry.kind)})"
        assert entry.editor.accessibleName() == expected_editor_name
        expected_none = messages.attribute_no_value_accessible(entry.row.name)
        assert _assert_uia(entry.none, QAccessible.Role.CheckBox) == expected_none
        seen_none_names.append(expected_none)
        assert entry.editor.accessibleDescription() == entry.message.text()
    assert len(set(seen_none_names)) == len(seen_none_names) == 4
    # Live error description update in refresh()
    num_entry = doc_attrs._rows[1]
    assert isinstance(num_entry.editor, QLineEdit)
    num_entry.editor.setText("1e9")
    settle(qapp, 2)
    assert num_entry.editor.accessibleDescription() == num_entry.message.text()
    assert "no v\u00e1lido" in num_entry.editor.accessibleDescription()
    assert not doc_attrs.save.isEnabled()

    # 4) CodeEditDialog
    code_dlg = CodeEditDialog(None, "Tema", "Desc", "#336699")
    assert _assert_uia(code_dlg, QAccessible.Role.Dialog) == messages.EDIT_CODE.rstrip("\u2026")
    assert _assert_uia(code_dlg.name, QAccessible.Role.EditableText) == messages.CODE_EDIT_NAME_ACCESSIBLE
    assert _assert_uia(code_dlg.description, QAccessible.Role.EditableText) == messages.CODE_EDIT_DESCRIPTION_ACCESSIBLE
    assert _assert_uia(code_dlg.color_label, QAccessible.Role.StaticText) == messages.CODE_EDIT_COLOR_ACCESSIBLE
    assert code_dlg.color_label.accessibleDescription() == messages.color_text("#336699")
    assert _has_buddy_label(code_dlg, code_dlg.name)
    assert _has_buddy_label(code_dlg, code_dlg.description)
    for btn in code_dlg.findChildren(QPushButton):
        _assert_uia(btn, QAccessible.Role.PushButton)

    # 5) ComparisonDialog
    comp_dlg = ComparisonDialog(None, codes, filter_opts)
    assert _assert_uia(comp_dlg, QAccessible.Role.Dialog) == messages.COMPARISON_DIALOG_TITLE
    assert _assert_uia(comp_dlg.code_combo, QAccessible.Role.ComboBox)
    assert _assert_uia(comp_dlg.attribute_combo, QAccessible.Role.ComboBox)
    assert _assert_uia(comp_dlg.slices_list, QAccessible.Role.List)
    assert _assert_uia(comp_dlg.move_up_button, QAccessible.Role.PushButton) == messages.COMPARISON_MOVE_UP_ACCESSIBLE
    assert (
        _assert_uia(comp_dlg.move_down_button, QAccessible.Role.PushButton) == messages.COMPARISON_MOVE_DOWN_ACCESSIBLE
    )
    assert _has_buddy_label(comp_dlg, comp_dlg.code_combo)
    assert _has_buddy_label(comp_dlg, comp_dlg.attribute_combo)
    assert _has_buddy_label(comp_dlg, comp_dlg.slices_list)

    # 6) ContextDialog
    ctx_dlg = ContextDialog(None, make_context(), "Doc A", can_navigate=True)
    assert _assert_uia(ctx_dlg, QAccessible.Role.Dialog) == "Ampliar contexto de la cita"
    assert _assert_uia(ctx_dlg.reader.body, QAccessible.Role.EditableText)
    assert _assert_uia(ctx_dlg.go_button, QAccessible.Role.PushButton)
    assert _assert_uia(ctx_dlg.close_button, QAccessible.Role.PushButton)

    # 7 & 8) DocumentFilterDialog & RetrievalFilterDialog
    doc_filter = DocumentFilterDialog(None, filter_opts, EMPTY_FILTER)
    assert _assert_uia(doc_filter, QAccessible.Role.Dialog) == messages.FILTER_DIALOG_TITLE
    assert _assert_uia(doc_filter.tree, QAccessible.Role.Tree) == messages.FILTER_CHOICES_ACCESSIBLE
    assert _has_buddy_label(doc_filter, doc_filter.tree)

    ret_filter = RetrievalFilterDialog(None, ret_opts, EMPTY_RETRIEVAL_FILTER)
    assert _assert_uia(ret_filter, QAccessible.Role.Dialog)
    assert _assert_uia(ret_filter.tree, QAccessible.Role.Tree)
    assert _has_buddy_label(ret_filter, ret_filter.tree)

    # 9 & 10) GroupFormDialog & GroupMembersDialog
    grp_dlg = GroupFormDialog(None, messages.GROUP_FORM_NEW, "Norte", "")
    assert _assert_uia(grp_dlg, QAccessible.Role.Dialog) == messages.GROUP_FORM_NEW
    assert _assert_uia(grp_dlg.name_edit, QAccessible.Role.EditableText) == messages.GROUP_FORM_NAME_ACCESSIBLE
    assert (
        _assert_uia(grp_dlg.description_edit, QAccessible.Role.EditableText)
        == messages.GROUP_FORM_DESCRIPTION_ACCESSIBLE
    )
    assert _has_buddy_label(grp_dlg, grp_dlg.name_edit)
    assert _has_buddy_label(grp_dlg, grp_dlg.description_edit)

    mem_dlg = GroupMembersDialog(None, "Norte", ("Doc A", "Doc B"), frozenset({0}))
    assert _assert_uia(mem_dlg, QAccessible.Role.Dialog) == messages.GROUP_MEMBERS.rstrip("\u2026")
    assert _assert_uia(mem_dlg.items, QAccessible.Role.List) == messages.GROUP_MEMBERS_LIST_ACCESSIBLE
    assert _has_buddy_label(mem_dlg, mem_dlg.items)

    # 11) _RetrievalDetailsDialog
    det_dlg = _RetrievalDetailsDialog(doc_filter, messages.RETRIEVAL_DETAILS_TITLE, "Resumen")
    assert _assert_uia(det_dlg, QAccessible.Role.Dialog) == messages.RETRIEVAL_DETAILS_TITLE
    assert _assert_uia(det_dlg.text, QAccessible.Role.EditableText) == messages.RETRIEVAL_DETAILS_TITLE
    assert _assert_uia(det_dlg.close_button, QAccessible.Role.PushButton) == messages.RETRIEVAL_DETAILS_CLOSE

    # 12..15) QuotationCommentDialog, MemoLinkDialog, MemoCreateDialog, TargetMemosDialog, RefiExportReportDialog
    comment_dlg = QuotationCommentDialog(None, q_view)
    assert _assert_uia(comment_dlg, QAccessible.Role.Dialog) == messages.QUOTATION_COMMENT_TITLE
    assert _assert_uia(comment_dlg.snippet_view, QAccessible.Role.EditableText) == messages.QUOTATION_COMMENT_SNIPPET
    assert _assert_uia(comment_dlg.comment_edit, QAccessible.Role.EditableText) == messages.QUOTATION_COMMENT_TITLE
    assert _has_buddy_label(comment_dlg, comment_dlg.snippet_view)
    assert _has_buddy_label(comment_dlg, comment_dlg.comment_edit)

    link_dlg = MemoLinkDialog(None, link_opts, frozenset())
    assert _assert_uia(link_dlg, QAccessible.Role.Dialog) == messages.MEMO_LINK_DIALOG_TITLE
    assert _assert_uia(link_dlg.kind_combo, QAccessible.Role.ComboBox) == messages.MEMO_LINK_KIND_ACCESSIBLE
    assert _assert_uia(link_dlg.target_list, QAccessible.Role.List) == messages.MEMO_LINK_TARGETS_ACCESSIBLE
    assert _has_buddy_label(link_dlg, link_dlg.kind_combo)

    create_dlg = MemoCreateDialog(None, "Doc A")
    assert _assert_uia(create_dlg, QAccessible.Role.Dialog) == messages.MEMO_CREATE_DIALOG_TITLE
    assert _assert_uia(create_dlg.title_edit, QAccessible.Role.EditableText) == messages.MEMO_TITLE_PLACEHOLDER
    assert _assert_uia(create_dlg.body_edit, QAccessible.Role.EditableText) == messages.MEMO_BODY_ACCESSIBLE
    assert _has_buddy_label(create_dlg, create_dlg.title_edit)
    assert _has_buddy_label(create_dlg, create_dlg.body_edit)

    target_dlg = TargetMemosDialog(None, "Doc A", (memo_sum,), (memo_sum,))
    assert _assert_uia(target_dlg, QAccessible.Role.Dialog) == messages.MEMO_TARGET_DIALOG_TITLE
    assert _assert_uia(target_dlg.linked_list, QAccessible.Role.List) == messages.MEMO_TARGET_LINKED_ACCESSIBLE
    assert _assert_uia(target_dlg.existing_combo, QAccessible.Role.ComboBox) == messages.MEMO_TARGET_EXISTING_ACCESSIBLE
    assert _has_buddy_label(target_dlg, target_dlg.linked_list)
    assert _has_buddy_label(target_dlg, target_dlg.existing_combo)

    refi_dlg = RefiExportReportDialog(None, messages.REFI_REPORT_TITLE, "Informe")
    assert _assert_uia(refi_dlg, QAccessible.Role.Dialog) == messages.REFI_REPORT_TITLE
    assert _assert_uia(refi_dlg.text, QAccessible.Role.EditableText) == messages.REFI_REPORT_TITLE
    assert _assert_uia(refi_dlg.close_button, QAccessible.Role.PushButton) == messages.REFI_REPORT_CLOSE

    for dlg in (
        attr_new,
        attr_edit,
        doc_attrs,
        code_dlg,
        comp_dlg,
        ctx_dlg,
        doc_filter,
        ret_filter,
        grp_dlg,
        mem_dlg,
        det_dlg,
        comment_dlg,
        link_dlg,
        create_dlg,
        target_dlg,
        refi_dlg,
    ):
        dlg.deleteLater()
    qapp.processEvents()


# --- 3. Live announcements (Assertive/Polite, tab switch, panels, debounced dialogs) --------------------------------


def test_live_announcements_banner_severity_tabs_search_comparison_and_dialogs(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build_project(tmp_path)

    # Hidden widget announcement is a safe no-op.
    with accessibility.capture_announcements() as captured:
        window._show("error", "Fallo oculto")
    assert captured == []

    window.resize(1280, 720)
    activate_window(window, qapp)
    open_project(window, prompts, qapp, wait, built.path)
    min_before = window.minimumSizeHint()

    with accessibility.capture_announcements() as captured:
        window._show("error", "Error de prueba.")
        assert window.banner_icon.isVisible()
        assert window.banner_icon.accessibleName() == messages.BANNER_SEVERITY_ERROR
        assert window.banner.text() == "Error de prueba."
        assert window.minimumSizeHint() == min_before

        window._show("refusal", "Rechazo de prueba.")
        assert window.banner_icon.isVisible()
        assert window.banner_icon.accessibleName() == messages.BANNER_SEVERITY_ERROR

        window._show("warning", "Advertencia de prueba.")
        assert window.banner_icon.isVisible()
        assert window.banner_icon.accessibleName() == messages.BANNER_SEVERITY_WARNING

        window._show("partial", "Parcial de prueba.")
        assert window.banner_icon.isVisible()
        assert window.banner_icon.accessibleName() == messages.BANNER_SEVERITY_WARNING

        window._show("info", "Guardado.")
        assert window.banner_icon.isVisible()
        assert window.banner_icon.accessibleName() == messages.BANNER_SEVERITY_INFO

        window._show("info", "   ")
        assert not window.banner_icon.isVisible()
        window._show("none", "")
        assert not window.banner_icon.isVisible()

    assert [(a.message, a.assertive) for a in captured] == [
        ("Error de prueba.", True),
        ("Rechazo de prueba.", True),
        ("Advertencia de prueba.", True),
        ("Parcial de prueba.", True),
        ("Guardado.", False),
    ]

    # Tab changes announce politely only when tab index actually changes.
    with accessibility.capture_announcements() as captured:
        window.show_search_tab()
        settle(qapp, 2)
        window.show_search_tab()  # same tab -> no repeat
        settle(qapp, 2)
        window.show_document_tab()
        settle(qapp, 2)
    assert [(a.message, a.assertive) for a in captured] == [
        (messages.active_tab_announcement(messages.SEARCH_TAB_TITLE), False),
        (messages.active_tab_announcement(messages.DOCUMENT_TAB_TITLE), False),
    ]

    # SearchPanel and ComparisonPanel announce content-free summaries.
    with accessibility.capture_announcements() as captured:
        window.show_search_tab()
        window.search_panel.query_edit.setText("regi\u00f3n")
        window.search_panel.search_button.click()
        wait(lambda: window.idle and window.search_panel.results_table.rowCount() == 2)
        q2 = ComparativeQuery(built.code_black, True, GroupComparison((built.group_norte, built.group_sur)))
        prompts.comparison_choices.append(q2)
        window.action_configure_comparison.trigger()
        wait(lambda: window.idle and len(window.comparison_panel.slice_cards) == 2)

    assert any(a.message == window.search_panel.summary_label.text() and not a.assertive for a in captured)
    comp_expected = messages.comparison_results_announcement(
        union_distinct_quotations=1,
        slice_count=2,
        axis="groups",
        overlapping_documents=0,
    )
    assert any(a.message == comp_expected and not a.assertive for a in captured)

    # Debounced modal dialog ValidationAnnouncer tests (no initial spam, fires once on transition).
    grp_dlg = GroupFormDialog(window, messages.GROUP_FORM_NEW, "Inicial", "")
    grp_dlg.show()
    settle(qapp, 3)
    with accessibility.capture_announcements() as captured:
        QTest.qWait(300)
        qapp.processEvents()
        assert captured == []  # initial valid/invalid state never fires spurious announcement
        grp_dlg.name_edit.setText("")  # invalid: empty
        grp_dlg.name_edit.setText("   ")  # still same error message -> debounced to 1 announcement
        QTest.qWait(320)
        qapp.processEvents()
    assert len(captured) == 1
    assert not captured[0].assertive
    assert captured[0].message == grp_dlg.hint.text()
    grp_dlg.close()
    grp_dlg.deleteLater()

    # DocumentAttributesDialog decimal-comma conversion announces ATTRIBUTE_CONVERTED_BANNER.
    doc_attrs = DocumentAttributesDialog(
        window,
        "Doc A",
        (AttributeValueRow(built.attr_edad, "Edad", AttributeType.NUMBER, "", "3.5"),),
    )
    doc_attrs.show()
    settle(qapp, 3)
    with accessibility.capture_announcements() as captured:
        editor = doc_attrs._rows[0].editor
        assert isinstance(editor, QLineEdit)
        editor.setText("7,25")
        doc_attrs._accept()
        settle(qapp, 2)
    assert len(captured) == 1
    assert captured[0].message == messages.ATTRIBUTE_CONVERTED_BANNER
    doc_attrs.close()
    doc_attrs.deleteLater()
    qapp.processEvents()


# --- 4. Strict P3 privacy sentinels + D7(A) deletion-reconciliation parity ------------------------------------------


def test_strict_p3_privacy_sentinels_and_d7a_deletion_reconciliation(
    window: MainWindow,
    prompts: FakePrompts,
    qapp: QApplication,
    wait: Wait,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    s_doc = "DOC_SENTINEL_991"
    s_body = "CORPUS_CONFIDENCIAL_882"
    s_quote = "CITA_SECRETA_773"
    s_code = "CODIGO_PRIVADO_664"
    s_group = "GRUPO_RESERVADO_555"
    s_attr = "ATRIBUTO_SENSIBLE_446"
    s_val = "VALOR_ESTRICTAMENTE_PRIVADO_337"
    s_memo_t = "TITULO_MEMO_PRIVADO_228"
    s_memo_b = "CUERPO_MEMO_CONFIDENCIAL_119"
    s_query = "CONSULTA_SECRETA_010"
    s_path = "RUTA_CONFIDENCIAL_EXPORT_099"

    sentinels = (s_doc, s_body, s_quote, s_code, s_group, s_attr, s_val, s_memo_t, s_memo_b, s_query, s_path)

    project_path = tmp_path / "p3_privacidad.aspicio"
    doc_file = tmp_path / f"{s_doc}.txt"
    doc_file.write_text(f"Intro {s_quote} {s_body} fin.\n", encoding="utf-8")

    created = ProjectSession.create(project_path, project_name="ProyectoPrivado", author_name="Autora")
    assert isinstance(created, SessionOpened)
    session = created.session
    try:
        doc_id = commands.import_text_document(session, doc_file).document_id
        doc2_file = tmp_path / "segundo.txt"
        doc2_file.write_text("Otro texto sin coincidencia.\n", encoding="utf-8")
        doc2_id = commands.import_text_document(session, doc2_file).document_id
        code_id = commands.create_code(session, s_code, color="#336699")
        q_start = len("Intro ")
        q_end = q_start + len(s_quote)
        q_report = commands.create_quotation(session, doc_id, q_start, q_end)
        commands.apply_code(session, q_report.quotation_id, code_id)
        grp1 = create_document_group(session, s_group)
        grp2 = create_document_group(session, "GrupoB")
        set_group_members(session, grp1, expected_members=(), members=[doc_id])
        set_group_members(session, grp2, expected_members=(), members=[doc2_id])
        attr_id = create_attribute(session, s_attr, AttributeType.TEXT)
        set_document_attributes(session, doc_id, expected_values={}, changes={attr_id: s_val})
        create_memo(session, s_memo_t, s_memo_b)
    finally:
        session.close()

    errors_seen: list[str] = []
    orig_error_text = MainWindow._error_text

    def capture_error_text(error: ErrorInfo) -> str:
        errors_seen.append(f"{error.code}:{error.reason}:{error.category}")
        return orig_error_text(error)

    monkeypatch.setattr(window, "_error_text", capture_error_text)
    window.resize(1280, 720)
    activate_window(window, qapp)

    observed_banners: list[str] = []
    observed_status: list[str] = []
    observed_busy: list[str] = []

    with accessibility.capture_announcements() as announcements:
        # 1) Open project + open document
        open_project(window, prompts, qapp, wait, project_path)
        observed_status.append(window.status_label.text())
        observed_banners.append(window.banner.text())

        window.documents.setCurrentRow(0)
        wait(lambda: window.idle and window._binding is not None)
        observed_banners.append(window.banner.text())

        # 2) Create quotation + apply code via UI
        cursor = window.text_view.textCursor()
        cursor.setPosition(0)
        cursor.setPosition(5, cursor.MoveMode.KeepAnchor)
        window.text_view.setTextCursor(cursor)
        window.create_quotation()
        wait(lambda: window.idle and window.document_quotations.count() == 2)
        observed_banners.append(window.banner.text())
        assert window.codes.select_code(code_id)
        window.apply_code()
        wait(lambda: window.idle and window.coded_quotations.count() == 2)
        observed_banners.append(window.banner.text())

        # 3) Search (miss -> zero query leak) + hit
        window.show_search_tab()
        window.search_panel.query_edit.setText(s_query)
        window.search_panel.search_button.click()
        wait(lambda: window.idle)
        observed_banners.append(window.banner.text())

        window.search_panel.query_edit.setText(s_quote)
        window.search_panel.search_button.click()
        wait(lambda: window.idle and window.search_panel.results_table.rowCount() == 1)

        # 4) Comparative retrieval (content-free announcement!)
        prompts.comparison_choices.append(ComparativeQuery(code_id, False, GroupComparison((grp1, grp2))))
        window.action_configure_comparison.trigger()
        wait(lambda: window.idle and len(window.comparison_panel.slice_cards) == 2)

        # 5) Memos tab editing (invalid empty title -> validation refusal)
        window.show_memos_tab()
        wait(lambda: window.idle and window.memos_panel.memo_list.count() == 1)
        window.memos_panel.memo_list.setCurrentRow(0)
        wait(lambda: window.idle and window.memos_panel.mode == "loaded")
        window.memos_panel.title_edit.setText(f"{s_memo_t}_MOD")
        window.save_memo()
        wait(lambda: window.idle)
        observed_banners.append(window.banner.text())

        # 6) Export error paths (refusing bad suffix containing sentinel filename/path)
        bad_search = tmp_path / f"{s_path}.bad"
        prompts.search_exports.append((bad_search, ExportFormat.CSV))
        window.export_search_results()
        wait(lambda: window.idle)
        observed_banners.append(window.banner.text())

        bad_comp = tmp_path / f"{s_path}_comp.bad"
        prompts.comparative_exports.append((bad_comp, ExportFormat.XLSX))
        window.export_comparison()
        wait(lambda: window.idle)
        observed_banners.append(window.banner.text())

        bad_memo = tmp_path / f"{s_path}_memo.bad"
        prompts.memo_exports.append(bad_memo)
        window.export_current_memo()
        wait(lambda: window.idle)
        observed_banners.append(window.banner.text())

    # Verify zero P3 sentinel leaks across request_log, errors, status/busy, banners, AND all live announcements!
    request_log_text = repr(window.request_log)
    all_diagnostics = [
        request_log_text,
        *errors_seen,
        *observed_status,
        *observed_busy,
        *observed_banners,
        *(a.message for a in announcements),
    ]
    for surface in all_diagnostics:
        for sentinel in sentinels:
            assert sentinel not in surface, f"P3 leak of {sentinel!r} in {surface!r}"

    # D7(A): Deletion-reconciliation banner matches visual banner verbatim (UX_WORKFLOWS.md:24-25),
    # while request_log stays clean.
    window.show_document_tab()
    prompts.filter_choices.append(DocumentFilter.of([grp1], []))
    window.open_filter_dialog()
    wait(lambda: window.idle and not window._filter.is_empty)
    for row in range(window.groups.count()):
        if window.groups.item(row).data(Qt.ItemDataRole.UserRole) == grp1:
            window.groups.setCurrentRow(row)
            break
    with accessibility.capture_announcements() as recon_announcements:
        prompts.group_confirmations.append(True)
        window.delete_group()
        wait(lambda: window.idle and s_group in window.banner.text())
    assert s_group in window.banner.text()
    assert any(a.message == window.banner.text() for a in recon_announcements)
    assert s_group not in repr(window.request_log)


# --- 5. High Contrast detection, WCAG contrast, color independence, swatches & live reactivity -----------------------


def test_high_contrast_themes_wcag_swatches_color_independence_and_reactivity(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    # Detection checks across standard vs simulated Windows 11 Contrast Themes.
    with theme.high_contrast_override(None):
        assert not theme._palette_looks_high_contrast(make_standard_light_palette())
        assert not theme._palette_looks_high_contrast(make_standard_dark_palette())
        for name in ("Night Sky", "Aquatic", "Dusk", "Desert"):
            hc_pal = make_hc_palette(name)
            assert theme._palette_looks_high_contrast(hc_pal), name
            probe = QWidget()
            probe.setPalette(hc_pal)
            assert theme.is_high_contrast(probe), name
            probe.setProperty(theme.HIGH_CONTRAST_PROPERTY, False)
            assert not theme.is_high_contrast(probe)
            probe.deleteLater()

    # WCAG >= 4.5:1 text contrast & >= 3.0:1 indicator contrast across all 4 HC themes, plus standard backward-compat.
    std_pal = make_standard_light_palette()
    std_q = theme.highlight_format("quotation", std_pal, high_contrast=False)
    std_s = theme.highlight_format("selected", std_pal, high_contrast=False)
    std_h = theme.highlight_format("search", std_pal, high_contrast=False)
    assert std_q.background().color() == HIGHLIGHT
    assert std_q.underlineStyle() == QTextCharFormat.UnderlineStyle.DotLine
    assert std_s.background().color() == HIGHLIGHT_SELECTED
    assert std_s.underlineStyle() == QTextCharFormat.UnderlineStyle.SingleUnderline
    assert std_h.background().color() == HIGHLIGHT_SEARCH
    assert std_h.underlineStyle() == QTextCharFormat.UnderlineStyle.DashUnderline

    std_match = theme.match_cell_style(std_pal, high_contrast=False)
    assert std_match.background.color() == MATCH_TINT
    assert std_match.foreground is None and std_match.bold and std_match.underline

    for name in ("Night Sky", "Aquatic", "Dusk", "Desert"):
        hc_pal = make_hc_palette(name)
        base_bg = hc_pal.color(QPalette.ColorRole.Base)

        fmt_q = theme.highlight_format("quotation", hc_pal, high_contrast=True)
        assert fmt_q.underlineStyle() == QTextCharFormat.UnderlineStyle.SingleUnderline
        assert theme.contrast_ratio(fmt_q.foreground().color(), base_bg) >= 4.5, name
        assert theme.contrast_ratio(fmt_q.underlineColor(), base_bg) >= 3.0, name

        for kind in ("selected", "search"):
            fmt = theme.highlight_format(kind, hc_pal, high_contrast=True)
            bg = fmt.background().color()
            fg = fmt.foreground().color()
            assert theme.contrast_ratio(fg, bg) >= 4.5, (name, kind)
            assert theme.contrast_ratio(fmt.underlineColor(), bg) >= 3.0, (name, kind)
            assert fmt.fontWeight() >= 700
            expected_ul = (
                QTextCharFormat.UnderlineStyle.SingleUnderline
                if kind == "selected"
                else QTextCharFormat.UnderlineStyle.DashUnderline
            )
            assert fmt.underlineStyle() == expected_ul

        m_style = theme.match_cell_style(hc_pal, high_contrast=True)
        assert m_style.foreground is not None and m_style.bold and m_style.underline
        assert theme.contrast_ratio(m_style.foreground.color(), m_style.background.color()) >= 4.5, name

    # Bordered multi-DPR swatches (#000000, #ffffff, None) distinguishable on Night Sky black & Desert light.
    night_pal = make_hc_palette("Night Sky")
    desert_pal = make_hc_palette("Desert")
    host_dpr = qapp.devicePixelRatio()
    for pal in (night_pal, desert_pal):
        border_expected = pal.color(QPalette.ColorRole.WindowText)
        for code_color in ("#000000", "#ffffff", "#336699"):
            icon = theme.code_swatch(code_color, pal, dpr=host_dpr)
            sizes = icon.availableSizes()
            assert any(s.width() == 12 and s.height() == 12 for s in sizes)
            pix = icon.pixmap(12, 12)
            assert not pix.isNull()
            img = pix.toImage()
            assert img.pixelColor(0, 0) == border_expected
            assert img.pixelColor(img.width() // 2, img.height() // 2) == QColor(code_color)
        none_icon = theme.code_swatch(None, pal, dpr=host_dpr)
        none_img = none_icon.pixmap(12, 12).toImage()
        assert none_img.pixelColor(0, 0) == border_expected
        mid = none_img.width() // 2
        assert any(
            none_img.pixelColor(dx, dy) == border_expected
            for dx in range(mid - 1, mid + 2)
            for dy in range(mid - 1, mid + 2)
        )  # diagonal slash passes through swatch center
        assert none_img.pixelColor(2, 2).alpha() == 0  # interior away from border/slash remains transparent

    # Live reactivity on MainWindow: palette switch HC -> Standard updates highlights, KWIC, swatches, banner, preview.
    built = build_project(tmp_path / "live")
    window.resize(1280, 720)
    activate_window(window, qapp)
    open_project(window, prompts, qapp, wait, built.path)
    window.documents.setCurrentRow(0)
    wait(lambda: window.idle and window._binding is not None)
    window.document_quotations.setCurrentRow(0)
    assert window.codes.select_code(built.code_black)
    wait(lambda: window.idle and window.coded_quotations.count() >= 1)

    window.show_search_tab()
    window.search_panel.query_edit.setText("regi\u00f3n")
    window.search_panel.search_button.click()
    wait(lambda: window.idle and window.search_panel.results_table.rowCount() == 2)
    assert window._binding is not None
    window._search_highlight = (
        built.doc_a,
        CpRange(window._binding.revision_id, window._binding.text_sha256, CodePoint(38), CodePoint(44)),
    )
    window._render_highlights()

    window.show_memos_tab()
    wait(lambda: window.idle and window.memos_panel.memo_list.count() == 1)
    window.memos_panel.memo_list.setCurrentRow(0)
    wait(lambda: window.idle and window.memos_panel.evidence_list.count() == 1)
    window._show("warning", "Advertencia de tema.")

    with theme.high_contrast_override(None):
        window.setPalette(night_pal)
        QApplication.sendEvent(window, QEvent(QEvent.Type.ApplicationPaletteChange))
        settle(qapp, 3)

        hc_selections = window.text_view.extraSelections()
        assert len(hc_selections) == 3  # 2 quotations + 1 search hit
        assert all(
            s.format.background().color() not in (HIGHLIGHT, HIGHLIGHT_SELECTED, HIGHLIGHT_SEARCH)
            for s in hc_selections
        ), (
            [s.format.background().color().getRgb() for s in hc_selections],
            theme.is_high_contrast(window.text_view),
            window.text_view.palette().color(QPalette.ColorRole.Window).name(),
            window.text_view.palette().color(QPalette.ColorRole.Base).name(),
        )
        match_item = window.search_panel.results_table.item(0, 2)
        assert match_item is not None
        assert match_item.background().color() == night_pal.color(QPalette.ColorRole.Highlight)
        assert match_item.foreground().color() == night_pal.color(QPalette.ColorRole.HighlightedText)
        assert match_item.font().bold() and match_item.font().underline()
        assert window.banner_icon.isVisible() and not window.banner_icon.pixmap().isNull()
        assert window.context_preview.expand_button.text() == ""
        assert not window.context_preview.expand_button.icon().isNull()
        code_item = window.codes.item_for(built.code_black)
        assert code_item is not None
        assert code_item.icon(0).pixmap(12, 12).toImage().pixelColor(0, 0) == night_pal.color(
            QPalette.ColorRole.WindowText
        )
        ev_item = window.memos_panel.evidence_list.item(0)
        assert ev_item.icon().pixmap(12, 12).toImage().pixelColor(0, 0) == night_pal.color(
            QPalette.ColorRole.WindowText
        )

        # Switch back to standard Light palette -> exact colors restore and HC ForegroundRole clears cleanly.
        window.setPalette(std_pal)
        QApplication.sendEvent(window, QEvent(QEvent.Type.ApplicationPaletteChange))
        settle(qapp, 3)

        std_selections = window.text_view.extraSelections()
        assert [s.format.background().color() for s in std_selections] == [
            HIGHLIGHT,
            HIGHLIGHT_SELECTED,
            HIGHLIGHT_SEARCH,
        ]
        assert match_item.background().color() == MATCH_TINT
        assert match_item.data(Qt.ItemDataRole.ForegroundRole) is None
        assert code_item.icon(0).pixmap(12, 12).toImage().pixelColor(0, 0) == std_pal.color(
            QPalette.ColorRole.WindowText
        )
        assert ev_item.icon().pixmap(12, 12).toImage().pixelColor(0, 0) == std_pal.color(QPalette.ColorRole.WindowText)


# --- 6. Geometry & A13.1 invariant preservation ---------------------------------------------------------------------


def test_a132_preserves_geometry_splitters_toolbars_menubar_shortcuts_busy_and_icon_only_expand(
    window: MainWindow, qapp: QApplication
) -> None:
    window.resize(1280, 720)
    activate_window(window, qapp)

    assert isinstance(window.center_tabs, QTabWidget)
    assert window.center_tabs.count() == 5
    central = window.centralWidget()
    assert central is not None
    assert len(central.findChildren(QSplitter)) == 2
    assert len(window.findChildren(QToolBar)) == 4
    assert len(window.menuBar().actions()) == 6

    shortcuts = sorted(seq.toString() for action in window.actions() for seq in action.shortcuts() if seq.toString())
    assert shortcuts == ["Ctrl+F", "Ctrl+M", "Ctrl+Shift+F", "Ctrl+Shift+R"]
    assert window.context_preview.expand_button.text() == ""

    metrics = QFontMetrics(window.busy_indicator.font())
    limit_px = metrics.horizontalAdvance(messages.BUSY["LoadCodeRetrieval"])
    if NATIVE:
        assert limit_px <= 181, limit_px
    read_keys = sorted(
        name for name, val in vars(worker_module).items() if name.startswith("Load") and isinstance(val, type)
    )
    for key in [*read_keys, "ExportMemos", "ExportSearchResults", "ExportComparison", "ExportRefiQda"]:
        text = messages.BUSY.get(key, messages.LOADING)
        assert metrics.horizontalAdvance(text) <= limit_px, key

    baseline = window.minimumSizeHint()
    for idx in range(5):
        window.center_tabs.setCurrentIndex(idx)
        settle(qapp, 2)
        hint = window.minimumSizeHint()
        assert hint == baseline
        if NATIVE:
            assert hint.width() <= 479 and hint.height() <= 490 and hint.height() <= 545, (idx, hint)
        else:
            assert hint.height() <= 572, (idx, hint)

    # Showing an error banner with banner_icon keeps minimumSizeHint within bounds.
    window._show("error", "Error corto.")
    settle(qapp, 2)
    hint_with_banner = window.minimumSizeHint()
    if NATIVE:
        assert hint_with_banner.width() <= 479 and hint_with_banner.height() <= 490, hint_with_banner
    assert window.context_preview.state is ContextPreviewState.EMPTY
