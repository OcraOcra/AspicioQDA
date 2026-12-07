"""Stage A11.3: Comparative Retrieval UI (central tab index 4, ComparisonDialog, ComparisonPanel,
LoadComparativeRetrieval, decoupled ContextDialog, live reconciliation, geometry and privacy).

Runs offscreen by default and natively with ``ASPICIOQDA_UI_TEST_PLATFORM=windows``. Synthetic data only.
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFontMetrics, QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QBoxLayout, QSplitter, QTabWidget, QToolBar
from tests.ui.test_ui_attributes import Held

from aspicioqda.app import attributes, commands, groups, queries
from aspicioqda.app.document_filters import AttributeChoices, DocumentFilterOptions, GroupChoice, ValueChoice
from aspicioqda.app.queries import CodeNode
from aspicioqda.app.session import ProjectSession, SessionOpened, session_store
from aspicioqda.domain.attribute_values import AttributeType
from aspicioqda.domain.comparative import (
    MAX_COMPARISON_SLICES,
    MIN_COMPARISON_SLICES,
    AttributeComparison,
    AttributeSliceSpec,
    ComparativeQuery,
    GroupComparison,
)
from aspicioqda.domain.ids import AttributeId, CodeId, DocumentGroupId, DocumentId, QuotationId, RevisionId, new_id
from aspicioqda.domain.offsets import CodePoint, CpRange
from aspicioqda.ui import messages
from aspicioqda.ui.comparison_dialog import ComparisonDialog
from aspicioqda.ui.context_preview import ContextPreviewState
from aspicioqda.ui.main_window import ID_ROLE, MainWindow
from aspicioqda.ui.worker import ErrorInfo, LoadComparativeRetrieval

from .conftest import FakePrompts

type Wait = Callable[[Callable[[], bool]], None]

NATIVE = os.environ.get("ASPICIOQDA_UI_TEST_PLATFORM", "offscreen") == "windows"
SIZES = [(1024, 576), (1100, 520), (1280, 720)]

SENTINEL_DOC = "SENTINEL_COMP_DOC_A113"
SENTINEL_QUOTE = "SENTINEL_COMP_QUOTE_A113"
SENTINEL_HIST_QUOTE = "SENTINEL_COMP_HIST_A113"

DOC_A_REV1 = f"Encabezado antiguo. {SENTINEL_HIST_QUOTE} cierre hist\u00f3rico."
DOC_A_REV2 = f"Inicio A. {SENTINEL_QUOTE} con cafe\u0301 \U0001f680 en documento A.\nSegunda l\u00ednea."
DOC_B_TEXT = "Documento B compartido.\nPasaje en B para comparaci\u00f3n con solapamiento."
DOC_C_TEXT = "Documento C independiente.\nPasaje en C para tercer segmento."


@dataclass(frozen=True, slots=True)
class Built:
    path: Path
    doc_a: DocumentId
    doc_b: DocumentId
    doc_c: DocumentId
    code_root: CodeId
    code_sub: CodeId
    code_empty: CodeId
    group_norte: DocumentGroupId
    group_sur: DocumentGroupId
    group_este: DocumentGroupId
    attr_sector: AttributeId
    q_a_hist: QuotationId
    q_a_curr: QuotationId
    q_b_root: QuotationId
    q_c_sub: QuotationId


def build_project(folder: Path) -> Built:
    project_path = folder / "a113_comparison.aspicio"
    opened = ProjectSession.create(project_path, project_name="Proyecto A113", author_name="Investigadora")
    assert isinstance(opened, SessionOpened)
    session = opened.session
    try:
        file_a = folder / "doc_a.txt"
        file_a.write_text(DOC_A_REV1, encoding="utf-8")
        file_b = folder / "doc_b.txt"
        file_b.write_text(DOC_B_TEXT, encoding="utf-8")
        file_c = folder / "doc_c.txt"
        file_c.write_text(DOC_C_TEXT, encoding="utf-8")

        imp_a = commands.import_text_document(session, file_a, name=SENTINEL_DOC)
        imp_b = commands.import_text_document(session, file_b, name="Documento B")
        imp_c = commands.import_text_document(session, file_c, name="Documento C")

        code_root = commands.create_code(session, "Tema central", color="#225588")
        code_sub = commands.create_code(session, "Subtema", parent_id=code_root, color="#44aa66")
        code_empty = commands.create_code(session, "Sin citas")

        # Historical quotation on doc_a rev 1
        rev1 = queries.current_revision_text(session, imp_a.document_id)
        sh = CodePoint(rev1.text.index(SENTINEL_HIST_QUOTE))
        eh = CodePoint(sh + len(SENTINEL_HIST_QUOTE))
        q_a_hist = commands.create_quotation_for_anchor(
            session, imp_a.document_id, CpRange(rev1.revision_id, rev1.text_sha256, sh, eh)
        ).quotation_id
        commands.apply_code(session, q_a_hist, code_root)

        # Append rev 2 on doc_a so q_a_hist is historical and q_a_curr is current
        store, _author = session_store(session)
        new_rev_id = RevisionId(new_id())
        raw_new = DOC_A_REV2.encode("utf-8")
        with store.transaction() as tx:
            tx.execute(
                "INSERT INTO source_revision SELECT ?, document_id, ?, ?, ?, original_filename, source_format,"
                " extractor_version, encoding, had_bom, eol_style, ?, ?, ?, nfc_stable, created_at"
                " FROM source_revision WHERE id = ?",
                (
                    new_rev_id,
                    rev1.seq + 1,
                    raw_new,
                    hashlib.sha256(raw_new).hexdigest(),
                    DOC_A_REV2,
                    hashlib.sha256(raw_new).hexdigest(),
                    len(DOC_A_REV2),
                    rev1.revision_id,
                ),
            )
        rev2 = queries.current_revision_text(session, imp_a.document_id)
        sc = CodePoint(rev2.text.index(SENTINEL_QUOTE))
        ec = CodePoint(sc + len(SENTINEL_QUOTE) + len(" con cafe\u0301 \U0001f680"))
        q_a_curr = commands.create_quotation_for_anchor(
            session, imp_a.document_id, CpRange(rev2.revision_id, rev2.text_sha256, sc, ec)
        ).quotation_id
        commands.apply_code(session, q_a_curr, code_root)

        # Quotation on doc_b (member of BOTH group_norte and group_sur -> multi-group overlap!)
        rev_b = queries.current_revision_text(session, imp_b.document_id)
        sb = CodePoint(rev_b.text.index("Pasaje en B"))
        eb = CodePoint(sb + len("Pasaje en B para comparaci\u00f3n"))
        q_b_root = commands.create_quotation_for_anchor(
            session, imp_b.document_id, CpRange(rev_b.revision_id, rev_b.text_sha256, sb, eb)
        ).quotation_id
        commands.apply_code(session, q_b_root, code_root)

        # Quotation on doc_c coded with code_sub (appears only when include_subcodes=True)
        rev_c = queries.current_revision_text(session, imp_c.document_id)
        sc_c = CodePoint(rev_c.text.index("Pasaje en C"))
        ec_c = CodePoint(sc_c + len("Pasaje en C para tercer segmento."))
        q_c_sub = commands.create_quotation_for_anchor(
            session, imp_c.document_id, CpRange(rev_c.revision_id, rev_c.text_sha256, sc_c, ec_c)
        ).quotation_id
        commands.apply_code(session, q_c_sub, code_sub)

        # Groups: Norte = {doc_a, doc_b}, Sur = {doc_b}, Este = {doc_c}
        group_norte = groups.create_document_group(session, "Norte")
        groups.set_group_members(
            session, group_norte, expected_members=(), members=(imp_a.document_id, imp_b.document_id)
        )
        group_sur = groups.create_document_group(session, "Sur")
        groups.set_group_members(session, group_sur, expected_members=(), members=(imp_b.document_id,))
        group_este = groups.create_document_group(session, "Este")
        groups.set_group_members(session, group_este, expected_members=(), members=(imp_c.document_id,))

        # Attribute Sector: doc_a = "Educaci\u00f3n", doc_b = "Salud", doc_c = missing (Sin valor)
        attr_sector = attributes.create_attribute(session, "Sector", AttributeType.TEXT)
        attributes.set_document_attributes(
            session, imp_a.document_id, expected_values={}, changes={attr_sector: "Educaci\u00f3n"}
        )
        attributes.set_document_attributes(
            session, imp_b.document_id, expected_values={}, changes={attr_sector: "Salud"}
        )

        return Built(
            path=project_path,
            doc_a=imp_a.document_id,
            doc_b=imp_b.document_id,
            doc_c=imp_c.document_id,
            code_root=code_root,
            code_sub=code_sub,
            code_empty=code_empty,
            group_norte=group_norte,
            group_sur=group_sur,
            group_este=group_este,
            attr_sector=attr_sector,
            q_a_hist=q_a_hist,
            q_a_curr=q_a_curr,
            q_b_root=q_b_root,
            q_c_sub=q_c_sub,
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
    wait(lambda: window.idle and window.documents.count() == 3 and window.codes.code_count() == 3)
    settle(qapp)


def splitters_of(window: MainWindow) -> tuple[QSplitter, QSplitter]:
    central = window.centralWidget()
    assert central is not None
    found = central.findChildren(QSplitter)
    assert len(found) == 2
    return found[0], found[1]


# --- 1. 5th tab placement, shortcuts, entry points, zero startup requests -------------------------------------------


def test_central_comparison_tab_shortcuts_entry_points_and_zero_startup_requests(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    window.resize(1280, 720)
    window.show()
    activate_window(window, qapp)

    assert isinstance(window.center_tabs, QTabWidget)
    assert not window.center_tabs.tabsClosable()
    assert window.center_tabs.count() == 5
    assert window.center_tabs.widget(4) is window.comparison_panel
    assert window.center_tabs.tabText(4) == messages.COMPARISON_TAB_TITLE

    # Menu button on existing memos_bar (zero extra QToolBar created).
    assert window.comparison_menu_button.text() == messages.COMPARISON_BUTTON
    assert window.comparison_menu_button.parentWidget() is window.memos_menu_button.parentWidget()
    assert window.action_show_comparison in window.comparison_menu.actions()
    assert window.action_show_comparison.shortcut().toString() == "Ctrl+Shift+R"
    assert window.action_compare_code in window.codes.actions()
    assert window.action_compare_code.text() == messages.COMPARISON_CODE_ACTION

    # Verify zero shortcut collisions across all window-level actions.
    seen_shortcuts: list[str] = []
    for action in window.actions():
        for seq in action.shortcuts():
            s = seq.toString()
            if s:
                assert s not in seen_shortcuts, f"Duplicate window shortcut: {s}"
                seen_shortcuts.append(s)
    assert "Ctrl+Shift+R" in seen_shortcuts

    # Calm no-project state via Ctrl+Shift+R; zero worker requests submitted.
    window.text_view.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp)
    QTest.keyClick(
        window.text_view,
        Qt.Key.Key_R,
        Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
    )
    settle(qapp)
    assert window.center_tabs.currentIndex() == 4
    assert window.is_comparison_tab_active()
    assert window.comparison_panel.summary_label.text() == messages.COMPARISON_EMPTY_NO_PROJECT
    assert not window.comparison_panel.configure_button.isEnabled()
    assert not window.comparison_panel.clear_button.isEnabled()
    assert window.request_log == []

    # Open project: returns to Documento tab 0 and submits ZERO comparative or filter-options startup requests.
    built = build_project(tmp_path)
    prompts.open = built.path
    window.action_open.trigger()
    wait(lambda: window.idle and window.documents.count() == 3)
    assert window.center_tabs.currentIndex() == 0
    assert window._comparison_options is None
    startup_types = [entry[1] for entry in window.request_log]
    assert "LoadComparativeRetrieval" not in startup_types
    assert "LoadFilterOptions" not in startup_types

    # Right-click context menu action "Comparar codigo..." preselects the highlighted code in ComparisonDialog.
    assert window.codes.select_code(built.code_sub)
    wait(lambda: window.idle)
    prompts.comparison_choices.append(None)  # cancel dialog
    window.action_compare_code.trigger()
    wait(lambda: window.idle and len(prompts.comparison_offered) == 1)
    offered_codes, offered_options, offered_current, preselected = prompts.comparison_offered[0]
    assert len(offered_codes) == 3
    assert len(offered_options.groups) == 3
    assert offered_current is None
    assert preselected == built.code_sub


# --- 2. Pure-UI ComparisonDialog validation, bounds (2..20), D4 missing vs synthetic, disambiguation ----------------


def test_comparison_dialog_pure_ui_validation_bounds_d4_sorting_and_disambiguation(qapp: QApplication) -> None:
    code_a = CodeNode(
        code_id=CodeId(new_id()),
        parent_id=None,
        name="Categor\u00eda",
        color="#112233",
        is_codable=False,
        depth=0,
    )
    code_b = CodeNode(
        code_id=CodeId(new_id()),
        parent_id=code_a.code_id,
        name="Subc\u00f3digo",
        color=None,
        is_codable=True,
        depth=1,
    )
    codes = (code_a, code_b)

    # Build 21 groups (including Spanish collation test names) + attribute with ambiguous NFC/NFD values.
    many_groups = tuple(GroupChoice(DocumentGroupId(new_id()), f"Grupo {i:02d}", i % 3) for i in range(1, 22))
    attr_id = AttributeId(new_id())
    attr_choices = AttributeChoices(
        attribute_id=attr_id,
        name="Sector",
        value_type=AttributeType.TEXT,
        values=(
            ValueChoice("Zeta", 1),
            ValueChoice("caf\u00e9", 2),
            ValueChoice("cafe\u0301", 1),
            ValueChoice("\u00c1rbol", 3),
        ),
        missing_count=2,
    )
    options = DocumentFilterOptions(document_count=9, groups=many_groups, attributes=(attr_choices,))

    dialog = ComparisonDialog(None, codes, options, preselected_code_id=code_b.code_id)
    try:
        # Preselected code_b honored.
        assert dialog.selected_code_id() == code_b.code_id

        # D4: Groups axis MUST NOT contain any synthetic "Sin grupo" entry.
        group_labels = [dialog.slices_list.item(r).text() for r in range(dialog.slices_list.count())]
        assert len(group_labels) == 21
        assert not any("sin grupo" in lbl.lower() for lbl in group_labels)

        # 0 checked -> invalid (too few slices), accept disabled & refused.
        assert not dialog.accept_button.isEnabled()
        assert dialog.validation_error() == messages.COMPARISON_DIALOG_TOO_FEW_SLICES
        assert dialog.selected_query() is None
        dialog.accept()
        assert dialog.result() == 0

        # 1 checked -> still invalid.
        dialog.slices_list.item(0).setCheckState(Qt.CheckState.Checked)
        assert not dialog.accept_button.isEnabled()

        # 2 checked (MIN_COMPARISON_SLICES) -> valid!
        dialog.slices_list.item(1).setCheckState(Qt.CheckState.Checked)
        assert dialog.accept_button.isEnabled()
        assert dialog.validation_error() == ""
        q2 = dialog.selected_query()
        assert q2 is not None
        assert isinstance(q2.axis, GroupComparison)
        assert len(q2.axis.group_ids) == MIN_COMPARISON_SLICES
        first_two = q2.axis.group_ids

        # Reordering with Subir/Bajar flips slice tuple order deterministically.
        dialog.slices_list.setCurrentRow(1)
        dialog.move_up_button.click()
        q2_reordered = dialog.selected_query()
        assert q2_reordered is not None and isinstance(q2_reordered.axis, GroupComparison)
        assert q2_reordered.axis.group_ids == (first_two[1], first_two[0])

        # 20 checked (MAX_COMPARISON_SLICES) -> valid!
        for r in range(MAX_COMPARISON_SLICES):
            dialog.slices_list.item(r).setCheckState(Qt.CheckState.Checked)
        assert dialog.accept_button.isEnabled()
        q20 = dialog.selected_query()
        assert q20 is not None and q20.slice_count == MAX_COMPARISON_SLICES

        # 21 checked (> MAX_COMPARISON_SLICES) -> invalid & accept disabled!
        dialog.slices_list.item(20).setCheckState(Qt.CheckState.Checked)
        assert not dialog.accept_button.isEnabled()
        assert dialog.validation_error() == messages.COMPARISON_DIALOG_TOO_MANY_SLICES
        assert dialog.selected_query() is None

        # Switch to Attribute axis: explicit "Sin valor" + Spanish collation + ambiguous NFC/NFD disambiguation.
        dialog.attribute_radio.setChecked(True)
        settle(qapp, 2)
        attr_labels = [dialog.slices_list.item(r).text() for r in range(dialog.slices_list.count())]
        assert attr_labels[0] == messages.filter_missing_label(2)  # explicit Sin valor (2)
        # Spanish collation: Arbol before Zeta; ambiguous cafe labels carry codepoints.
        arbol_idx = next(i for i, lbl in enumerate(attr_labels) if "\u00c1rbol" in lbl)
        zeta_idx = next(i for i, lbl in enumerate(attr_labels) if "Zeta" in lbl)
        assert arbol_idx < zeta_idx
        cafe_labels = [lbl for lbl in attr_labels if "caf" in lbl]
        assert len(cafe_labels) == 2
        assert all("U+" in lbl for lbl in cafe_labels)

        # Check explicit Sin valor + one concrete value + include_subcodes=True.
        dialog.include_subcodes_check.setChecked(True)
        dialog.slices_list.item(0).setCheckState(Qt.CheckState.Checked)  # Sin valor
        dialog.slices_list.item(arbol_idx).setCheckState(Qt.CheckState.Checked)
        assert dialog.accept_button.isEnabled()
        q_attr = dialog.selected_query()
        assert q_attr is not None
        assert q_attr.code_id == code_b.code_id
        assert q_attr.include_subcodes is True
        assert isinstance(q_attr.axis, AttributeComparison)
        assert q_attr.axis.attribute_id == attr_id
        assert q_attr.axis.slices == (AttributeSliceSpec(None), AttributeSliceSpec("\u00c1rbol"))
    finally:
        dialog.close()
        dialog.deleteLater()
        settle(qapp, 2)


# --- 3. End-to-end execution, overlap notice, in-memory layout toggle, navigation & ContextDialog (D6) --------------


def test_comparative_execution_overlap_in_memory_layout_toggle_jump_and_decoupled_context_dialog(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build_project(tmp_path)
    open_built(window, prompts, qapp, wait, built)
    activate_window(window, qapp)

    # Group comparison across Norte (doc_a, doc_b), Sur (doc_b -> overlap!), and Este (doc_c -> empty without subcodes)
    query_groups = ComparativeQuery(
        built.code_root,
        False,
        GroupComparison((built.group_norte, built.group_sur, built.group_este)),
    )
    prompts.comparison_choices.append(query_groups)
    window.action_configure_comparison.trigger()
    wait(lambda: window.idle and len(window.comparison_panel.slice_cards) == 3)

    assert window.is_comparison_tab_active()
    cards = window.comparison_panel.slice_cards
    assert [c.slice_data.label for c in cards] == ["Norte", "Sur", "Este"]
    assert cards[0].quotations_list.count() == 3  # q_a_hist, q_a_curr, q_b_root
    assert cards[1].quotations_list.count() == 1  # q_b_root (also in Norte -> not deduplicated!)
    assert cards[2].quotations_list.count() == 0  # q_c_sub excluded when include_subcodes=False
    assert cards[2].empty_label.isVisible()
    assert cards[2].empty_label.text() == messages.COMPARISON_SLICE_EMPTY

    # Explicit multi-group overlap transparency notice when overlapping_documents > 0.
    overlap_text = window.comparison_panel.overlap_label.text()
    assert "Solapamiento" in overlap_text
    assert "1 documento" in overlap_text
    assert "1 cita compartida" in overlap_text

    # In-memory layout toggle: Lado a lado (default) <-> Uno tras otro with ZERO worker requests.
    panel = window.comparison_panel
    assert str(panel.layout_mode) == "side_by_side"
    assert panel.layout_toggle_button.text() == messages.COMPARISON_LAYOUT_SIDE_BY_SIDE
    assert panel._cards_layout.direction() == QBoxLayout.Direction.LeftToRight
    log_before_toggle = len(window.request_log)
    card_ids_before = [id(c) for c in panel.slice_cards]

    panel.layout_toggle_button.click()
    settle(qapp, 3)
    assert str(panel.layout_mode) == "stacked"
    assert panel.layout_toggle_button.text() == messages.COMPARISON_LAYOUT_STACKED
    assert panel._cards_layout.direction() == QBoxLayout.Direction.TopToBottom
    assert len(window.request_log) == log_before_toggle  # ZERO worker requests!
    assert [id(c) for c in panel.slice_cards] == card_ids_before

    panel.layout_toggle_button.click()
    settle(qapp, 3)
    assert str(panel.layout_mode) == "side_by_side"
    assert panel._cards_layout.direction() == QBoxLayout.Direction.LeftToRight
    assert len(window.request_log) == log_before_toggle  # Still ZERO worker requests!

    # D6: Alt+Enter on historical quotation opens ContextDialog (can_navigate=False), keeps ContextPreview untouched,
    # and restores focus cleanly to the slice card's quotations_list (A9.3c.3.2 modal focus restoration).
    norte_list = cards[0].quotations_list
    hist_row = next(
        r
        for r in range(norte_list.count())
        if norte_list.item(r).data(Qt.ItemDataRole.UserRole).quotation_id == built.q_a_hist
    )
    norte_list.setCurrentRow(hist_row)
    norte_list.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp, 2)
    assert window.documents.currentRow() == -1  # no incidental document selected before modal

    seen_hist: dict[str, Any] = {"opened": 0}

    def poll_hist_dialog() -> None:
        dialog = window._comparison_context_dialog
        if dialog is None:
            if not seen_hist.get("done"):
                QTimer.singleShot(5, poll_hist_dialog)
            return
        seen_hist["opened"] += 1
        seen_hist["go_visible"] = dialog.go_button.isVisible()
        seen_hist["range"] = dialog.range_label.text()
        seen_hist["body"] = dialog.source_text()
        seen_hist["done"] = True
        QTest.keyClick(dialog, Qt.Key.Key_Escape)

    QTimer.singleShot(5, poll_hist_dialog)
    QTest.keyClick(norte_list, Qt.Key.Key_Return, Qt.KeyboardModifier.AltModifier)
    wait(lambda: bool(seen_hist.get("done")) and window.idle and window._comparison_context_dialog is None)
    settle(qapp, 3)

    assert seen_hist["opened"] == 1
    assert not seen_hist["go_visible"]  # historical revision -> no navigation button
    assert "Revisi\u00f3n anterior" in seen_hist["range"]
    assert SENTINEL_HIST_QUOTE in seen_hist["body"]
    # A9.3 ContextPreview remained 100% decoupled & untouched!
    assert window.bottom_stack.currentWidget() is window.attribute_panel
    assert window.context_preview.state is ContextPreviewState.EMPTY
    # A9.3c.3.2 modal focus restored to norte_list with zero incidental document selection!
    assert window.documents.currentRow() == -1
    assert window.focusWidget() is norte_list

    # D6: Context menu "Ver contexto de la cita" on current quotation enables go_button and navigates on click.
    curr_row = next(
        r
        for r in range(norte_list.count())
        if norte_list.item(r).data(Qt.ItemDataRole.UserRole).quotation_id == built.q_a_curr
    )
    norte_list.setCurrentRow(curr_row)
    seen_curr: dict[str, Any] = {"opened": 0}

    def poll_curr_dialog() -> None:
        dialog = window._comparison_context_dialog
        if dialog is None:
            if not seen_curr.get("done"):
                QTimer.singleShot(5, poll_curr_dialog)
            return
        seen_curr["opened"] += 1
        seen_curr["go_visible"] = dialog.go_button.isVisible()
        seen_curr["body"] = dialog.source_text()
        seen_curr["done"] = True
        dialog.go_button.click()

    QTimer.singleShot(5, poll_curr_dialog)
    cards[0].action_view_context.trigger()
    wait(
        lambda: (
            bool(seen_curr.get("done"))
            and window.idle
            and window._binding is not None
            and window._binding.document_id == built.doc_a
        )
    )
    assert seen_curr["opened"] == 1
    assert seen_curr["go_visible"] is True
    assert SENTINEL_QUOTE in seen_curr["body"]
    assert window.center_tabs.currentIndex() == 0
    cur_doc_q = window.document_quotations.currentItem()
    assert cur_doc_q is not None and cur_doc_q.data(ID_ROLE) == built.q_a_curr

    # Direct ID-based jump ("Ir a la cita" / double-click) from Sur card navigates to doc_b and selects q_b_root.
    window.show_comparison_tab()
    sur_list = cards[1].quotations_list
    sur_list.setCurrentRow(0)
    sur_list.itemActivated.emit(sur_list.item(0))
    wait(lambda: window.idle and window._binding is not None and window._binding.document_id == built.doc_b)
    assert window.center_tabs.currentIndex() == 0
    cur_b_q = window.document_quotations.currentItem()
    assert cur_b_q is not None and cur_b_q.data(ID_ROLE) == built.q_b_root

    # Attribute comparison with include_subcodes=True and explicit Sin valor slice (zero overlap).
    query_attr = ComparativeQuery(
        built.code_root,
        True,
        AttributeComparison(
            built.attr_sector,
            (AttributeSliceSpec("Educaci\u00f3n"), AttributeSliceSpec("Salud"), AttributeSliceSpec(None)),
        ),
    )
    prompts.comparison_choices.append(query_attr)
    window.comparison_panel.configure_button.click()
    wait(
        lambda: window.idle and len(window.comparison_panel.slice_cards) == 3 and window._comparison_query == query_attr
    )
    attr_cards = window.comparison_panel.slice_cards
    assert attr_cards[0].title_label.text() == "Educaci\u00f3n"
    assert attr_cards[0].quotations_list.count() == 2  # q_a_hist, q_a_curr
    assert attr_cards[1].title_label.text() == "Salud"
    assert attr_cards[1].quotations_list.count() == 1  # q_b_root
    assert attr_cards[2].title_label.text() == messages.NO_VALUE_CHECK
    assert attr_cards[2].quotations_list.count() == 1  # q_c_sub via include_subcodes=True
    assert window.comparison_panel.overlap_label.text() == ""  # attribute slices are disjoint


# --- 4. Live reconciliation & invalidation (group rename/delete, attr delete, code delete, coding edit) ------------


def test_live_reconciliation_and_invalidation_never_falls_back_to_unfiltered_retrieval(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build_project(tmp_path)
    open_built(window, prompts, qapp, wait, built)

    # Start 3-group comparison: Norte, Sur, Este.
    q3 = ComparativeQuery(
        built.code_root,
        True,
        GroupComparison((built.group_norte, built.group_sur, built.group_este)),
    )
    prompts.comparison_choices.append(q3)
    window.action_configure_comparison.trigger()
    wait(lambda: window.idle and len(window.comparison_panel.slice_cards) == 3)

    # 1) Coding mutation (add new quotation with code_root on doc_c) refreshes active comparison automatically.
    doc_c_row = next(
        r for r in range(window.documents.count()) if window.documents.item(r).data(ID_ROLE) == built.doc_c
    )
    window.documents.setCurrentRow(doc_c_row)
    wait(lambda: window.idle and window._binding is not None and window._binding.document_id == built.doc_c)
    assert window.codes.select_code(built.code_root)
    wait(lambda: window.idle)
    cursor = window.text_view.textCursor()
    cursor.setPosition(0)
    cursor.setPosition(9, QTextCursor.MoveMode.KeepAnchor)
    window.text_view.setTextCursor(cursor)
    window.action_quote_code.trigger()
    wait(lambda: window.idle and window.comparison_panel.slice_cards[2].quotations_list.count() == 2)

    # 2) Rename group "Este" -> "Oriente": comparison refreshes and shows the new slice title.
    este_row = next(r for r in range(window.groups.count()) if window.groups.item(r).data(ID_ROLE) == built.group_este)
    window.groups.setCurrentRow(este_row)
    prompts.group_forms.append(("Oriente", ""))
    window.action_edit_group.trigger()
    wait(lambda: window.idle and window.comparison_panel.slice_cards[2].title_label.text() == "Oriente")

    # 3) Delete group "Oriente" (2 slices remain: Norte, Sur) -> reconciles cleanly to 2 slices!
    este_row = next(r for r in range(window.groups.count()) if window.groups.item(r).data(ID_ROLE) == built.group_este)
    window.groups.setCurrentRow(este_row)
    prompts.group_confirmations.append(True)
    window.action_delete_group.trigger()
    wait(lambda: window.idle and len(window.comparison_panel.slice_cards) == 2)
    assert window._comparison_query == ComparativeQuery(
        built.code_root, True, GroupComparison((built.group_norte, built.group_sur))
    )

    # 4) Delete group "Sur" (< 2 slices remain!) -> clears ComparisonPanel cleanly with ZERO unfiltered fallback!
    sur_row = next(r for r in range(window.groups.count()) if window.groups.item(r).data(ID_ROLE) == built.group_sur)
    window.groups.setCurrentRow(sur_row)
    prompts.group_confirmations.append(True)
    window.action_delete_group.trigger()
    wait(lambda: window.idle and window._comparison_query is None)
    assert len(window.comparison_panel.slice_cards) == 0
    assert messages.COMPARISON_RECONCILED_CLEARED in window.comparison_panel.overlap_label.text()

    # 5) Start attribute comparison, then delete that attribute -> clears cleanly with ZERO unfiltered fallback!
    q_attr = ComparativeQuery(
        built.code_root,
        False,
        AttributeComparison(built.attr_sector, (AttributeSliceSpec("Educaci\u00f3n"), AttributeSliceSpec(None))),
    )
    prompts.comparison_choices.append(q_attr)
    window.action_configure_comparison.trigger()
    wait(lambda: window.idle and len(window.comparison_panel.slice_cards) == 2)

    window.attributes.setCurrentCell(0, 0)
    prompts.attribute_confirmations.append(True)
    window.action_delete_attribute.trigger()
    wait(lambda: window.idle and window._comparison_query is None)
    assert len(window.comparison_panel.slice_cards) == 0
    assert messages.COMPARISON_CLEARED_INVALID in window.comparison_panel.overlap_label.text()

    # 6) Code vanished (simulated via _codes_loaded without target code + direct REFERENCE_NOT_FOUND):
    # Create a second group so we can run a valid comparison first.
    prompts.group_forms.append(("Oeste", ""))
    window.action_new_group.trigger()
    wait(lambda: window.idle and window.groups.count() == 2)
    group_ids = tuple(DocumentGroupId(str(window.groups.item(r).data(ID_ROLE))) for r in range(window.groups.count()))
    q_code = ComparativeQuery(built.code_empty, False, GroupComparison(group_ids))
    prompts.comparison_choices.append(q_code)
    window.action_configure_comparison.trigger()
    wait(lambda: window.idle and len(window.comparison_panel.slice_cards) == 2)

    # Simulate code deletion arriving in _codes_loaded (remaining codes exclude built.code_empty).
    remaining_nodes = tuple(n for n in window._code_nodes_snapshot() if n.code_id != built.code_empty)
    window._codes_loaded(remaining_nodes, None)
    wait(lambda: window.idle and window._comparison_query is None)
    assert len(window.comparison_panel.slice_cards) == 0
    assert messages.COMPARISON_CLEARED_INVALID in window.comparison_panel.overlap_label.text()


# --- 5. Strict latest-wins, close & reopen reset --------------------------------------------------------------------


def test_strict_latest_wins_and_project_close_reopen_reset(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build_project(tmp_path)
    open_built(window, prompts, qapp, wait, built)
    window.show_comparison_tab()

    q_a = ComparativeQuery(built.code_root, False, GroupComparison((built.group_norte, built.group_sur)))
    q_b = ComparativeQuery(
        built.code_root, True, GroupComparison((built.group_norte, built.group_sur, built.group_este))
    )

    with Held(window) as held:
        window._submit_comparison(q_a)
        window._submit_comparison(q_b)
        wait(lambda: len(held.of("LoadComparativeRetrieval")) == 2)
        replies = held.of("LoadComparativeRetrieval")
        # Deliver newest (q_b, 3 slices) first, then obsolete (q_a, 2 slices).
        window._on_reply(replies[1])
        assert len(window.comparison_panel.slice_cards) == 3
        window._on_reply(replies[0])
        assert len(window.comparison_panel.slice_cards) == 3

    discarded = [e for e in window.request_log if e[1] == "LoadComparativeRetrieval" and e[2] == "discarded"]
    assert len(discarded) == 1

    # Switch layout to stacked, then close project while a comparative request is in flight -> clean reset!
    window.comparison_panel.layout_toggle_button.click()
    assert str(window.comparison_panel.layout_mode) == "stacked"
    with Held(window) as held:
        window._submit_comparison(q_a)
        wait(lambda: len(held.of("LoadComparativeRetrieval")) == 1)
        late = held.of("LoadComparativeRetrieval")[0]
        window.action_close.trigger()
        wait(lambda: len(held.of("CloseProject")) == 1)
        window._on_reply(held.of("CloseProject")[0])
        window._on_reply(late)

    assert not window._project_open
    assert window._comparison_query is None
    assert window._comparison_result is None
    assert window._comparison_options is None
    assert not list(window.comparison_panel.slice_cards)
    assert str(window.comparison_panel.layout_mode) == "side_by_side"
    assert window.comparison_panel.summary_label.text() == messages.COMPARISON_EMPTY_NO_PROJECT

    # Reopen starts clean with zero startup comparative requests.
    log_mark = len(window.request_log)
    prompts.open = built.path
    window.action_open.trigger()
    wait(lambda: window.idle and window.documents.count() == 3)
    new_reqs = [e[1] for e in window.request_log[log_mark:]]
    assert "LoadComparativeRetrieval" not in new_reqs
    assert "LoadFilterOptions" not in new_reqs
    assert window.comparison_panel.summary_label.text() == messages.COMPARISON_EMPTY_UNCONFIGURED


# --- 6. Native Windows geometry (479 x 545 across all 5 tabs), splitter count, BUSY width & Tab order --------------


@pytest.mark.parametrize("size", SIZES)
def test_geometry_479x545_across_all_5_tabs_splitter_count_and_busy_width(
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

    # Zero QSplitter and zero QToolBar inside ComparisonPanel; MainWindow keeps exactly 2 splitters.
    assert not window.comparison_panel.findChildren(QSplitter)
    assert not window.comparison_panel.findChildren(QToolBar)
    outer, inner = splitters_of(window)

    initial_hint = window.minimumSizeHint()
    for idx in (0, 1, 2, 3, 4, 0):
        window.center_tabs.setCurrentIndex(idx)
        settle(qapp, 2)
        tab_hint = window.minimumSizeHint()
        assert tab_hint == initial_hint, (idx, tab_hint, initial_hint)
        if NATIVE:
            assert tab_hint.width() <= 479, (idx, tab_hint)
            assert tab_hint.height() <= 545, (idx, tab_hint)
        else:
            assert tab_hint.height() <= 572, (idx, tab_hint)

    # BUSY["LoadComparativeRetrieval"] stays within pre-A7 LoadCodeRetrieval budget (<= 181 px natively).
    metrics = QFontMetrics(window.busy_indicator.font())
    comp_busy_px = metrics.horizontalAdvance(messages.BUSY["LoadComparativeRetrieval"])
    limit_px = metrics.horizontalAdvance(messages.BUSY["LoadCodeRetrieval"])
    assert comp_busy_px <= limit_px
    if NATIVE:
        assert comp_busy_px <= 181, comp_busy_px

    built = build_project(tmp_path)
    prompts.open = built.path
    window.action_open.trigger()
    wait(lambda: window.idle and window.documents.count() == 3)
    window.resize(*size)
    settle(qapp)

    # Populate ComparisonPanel with 3 slices before testing all 5 tabs.
    q3 = ComparativeQuery(
        built.code_root,
        True,
        GroupComparison((built.group_norte, built.group_sur, built.group_este)),
    )
    prompts.comparison_choices.append(q3)
    window.action_configure_comparison.trigger()
    wait(lambda: window.idle and len(window.comparison_panel.slice_cards) == 3)
    window.show_document_tab()
    window.resize(*size)
    settle(qapp)

    baseline = (window.size(), window.minimumSizeHint(), tuple(outer.sizes()), tuple(inner.sizes()))
    for idx in (1, 2, 3, 4, 0, 4):
        window.center_tabs.setCurrentIndex(idx)
        settle(qapp)
        current = (window.size(), window.minimumSizeHint(), tuple(outer.sizes()), tuple(inner.sizes()))
        assert current == baseline, (idx, current, baseline)
        if NATIVE:
            assert current[1].width() <= 479, (idx, current[1])


def test_keyboard_tab_order_in_comparison_panel_has_no_focus_loop(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build_project(tmp_path)
    open_built(window, prompts, qapp, wait, built)
    activate_window(window, qapp)

    q2 = ComparativeQuery(built.code_root, False, GroupComparison((built.group_norte, built.group_sur)))
    prompts.comparison_choices.append(q2)
    window.action_configure_comparison.trigger()
    wait(lambda: window.idle and len(window.comparison_panel.slice_cards) == 2)

    window.comparison_panel.configure_button.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp, 2)
    visited: list[str] = []
    for _ in range(10):
        focus = window.focusWidget()
        assert focus is not None
        visited.append(focus.objectName() or type(focus).__name__)
        QTest.keyClick(focus, Qt.Key.Key_Tab)
        settle(qapp, 2)
    expected_prefix = [
        "comparisonConfigureButton",
        "comparisonClearButton",
        "comparisonExportButton",
        "comparisonLayoutToggle",
    ]
    assert visited[: len(expected_prefix)] == expected_prefix
    assert "comparisonSliceList_0" in visited
    assert "comparisonSliceList_1" in visited
    assert visited[-1] not in expected_prefix


# --- 7. Privacy sentinel & content-free error/status/log checks -----------------------------------------------------


def test_privacy_sentinels_never_leak_to_logs_status_busy_banner_or_error_info(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build_project(tmp_path)
    open_built(window, prompts, qapp, wait, built)

    q_valid = ComparativeQuery(built.code_root, False, GroupComparison((built.group_norte, built.group_sur)))
    prompts.comparison_choices.append(q_valid)
    window.action_configure_comparison.trigger()
    wait(lambda: window.idle and len(window.comparison_panel.slice_cards) == 2)

    # Trigger a worker error path (unknown group id) and verify content-free ErrorInfo & banner.
    errors_seen: list[ErrorInfo] = []
    bad_query = ComparativeQuery(
        built.code_root, False, GroupComparison((DocumentGroupId(new_id()), DocumentGroupId(new_id())))
    )

    def record_error(err: ErrorInfo) -> bool:
        errors_seen.append(err)
        window._show("refusal", messages.comparison_error_text(err, err.reason, entity=err.entity, field=err.field))
        return True

    window._submit(LoadComparativeRetrieval(bad_query), lambda _v: True, record_error)
    wait(lambda: window.idle and len(errors_seen) == 1)

    combined_logs = "\n".join(f"{rid}:{rtype}:{state}" for rid, rtype, state in window.request_log)
    combined_ui = "\n".join(
        [
            window.status_label.text(),
            window.busy_indicator.text(),
            window.banner.text(),
            window.comparison_panel.summary_label.text(),
            window.comparison_panel.overlap_label.text(),
        ]
    )
    combined_errors = "\n".join(repr(err) for err in errors_seen)

    for sentinel in (SENTINEL_DOC, SENTINEL_QUOTE, SENTINEL_HIST_QUOTE):
        assert sentinel not in combined_logs
        assert sentinel not in combined_ui
        assert sentinel not in combined_errors
