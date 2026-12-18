"""Issue #11: random pastel code colours, hex-free labels, human-friendly numbering and export grammar.

Synthetic data only; offscreen and native Windows compatible.
"""

from __future__ import annotations

import csv
import io
import itertools
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QColor, QPalette, QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel
from tests.ui.conftest import FakePrompts

from aspicioqda.app import commands, groups
from aspicioqda.app.comparative import retrieve_comparative
from aspicioqda.app.document_filters import DocumentFilterOptions
from aspicioqda.app.memos import CodeMemoLink
from aspicioqda.app.queries import DocumentSummary
from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.domain.comparative import ComparativeQuery, GroupComparison
from aspicioqda.domain.ids import CodeId, DocumentId
from aspicioqda.interchange.coded_quotations import ExportFormat, ExportSummary
from aspicioqda.interchange.retrieval_export import RetrievalExportSummary
from aspicioqda.interchange.search_export import SearchExportSummary
from aspicioqda.ui import messages
from aspicioqda.ui.code_picker import CodePickerDialog, NewCodePick
from aspicioqda.ui.code_tree import CodeEditDialog
from aspicioqda.ui.comparison_dialog import ComparisonDialog
from aspicioqda.ui.memo_dialogs import MemoLinkDialog
from aspicioqda.ui.memos_panel import format_evidence_item
from aspicioqda.ui.quotation_highlights import PASTEL_QUOTATION_COLORS
from aspicioqda.ui.quotation_popover import PopoverCodeItem
from aspicioqda.ui.search_panel import HIT_ROLE
from aspicioqda.ui.worker import MemoLinkOptions

type Wait = Callable[[Callable[[], bool]], None]

TEXT_A = "Antes tema cero.\nAlfa tema uno.\nBeta tema dos.\n"
TEXT_B = "Gamma tema tres.\n"
STRIP_TEXT = "  Inicio  \nUno\nDos\nTres\n"


@dataclass(frozen=True, slots=True)
class Built:
    path: Path
    doc_a: DocumentId
    doc_b: DocumentId
    code: CodeId
    q_a0: str
    q_a1: str
    q_b1: str
    comparison: Any


def build(tmp_path: Path) -> Built:
    path = tmp_path / "issue11.aspicio"
    source_a = tmp_path / "doc_a.txt"
    source_b = tmp_path / "doc_b.txt"
    source_a.write_text(TEXT_A, encoding="utf-8")
    source_b.write_text(TEXT_B, encoding="utf-8")
    created = ProjectSession.create(path, project_name="Issue 11", author_name="Investigadora")
    assert isinstance(created, SessionOpened)
    with created.session as session:
        doc_a = commands.import_text_document(session, source_a, name="Doc A").document_id
        doc_b = commands.import_text_document(session, source_b, name="Doc B").document_id
        code = commands.create_code(session, "Tema", color="#225588")
        q_a0 = commands.create_quotation(
            session, doc_a, TEXT_A.index("Antes"), TEXT_A.index("cero.") + len("cero.")
        ).quotation_id
        q_a1 = commands.create_quotation(
            session, doc_a, TEXT_A.index("Alfa"), TEXT_A.index("uno.") + len("uno.")
        ).quotation_id
        q_b1 = commands.create_quotation(
            session, doc_b, TEXT_B.index("Gamma"), TEXT_B.index("tres.") + len("tres.")
        ).quotation_id
        commands.apply_code(session, q_a1, code)
        commands.apply_code(session, q_b1, code)
        group_a = groups.create_document_group(session, "Grupo A")
        group_b = groups.create_document_group(session, "Grupo B")
        groups.set_group_members(session, group_a, expected_members=(), members=(doc_a,))
        groups.set_group_members(session, group_b, expected_members=(), members=(doc_b,))
        query = ComparativeQuery(code, False, GroupComparison((group_a, group_b)))
        comparison = retrieve_comparative(session, query)
    return Built(path, doc_a, doc_b, code, str(q_a0), str(q_a1), str(q_b1), comparison)


def open_built(window: Any, prompts: FakePrompts, wait: Wait, built: Built) -> None:
    prompts.open = built.path
    window.action_open.trigger()
    wait(lambda: window.idle and window._project_open and window.documents.count() == 2)
    window.documents.setCurrentRow(0)
    wait(lambda: window.idle and window._binding is not None and window.document_quotations.count() == 2)


def wait_for_code(window: Any, wait: Wait, name: str) -> None:
    wait(lambda: window.idle and any(node.name == name for node in window._code_nodes_snapshot()))


def test_new_codes_get_non_repeating_pastel_color_and_manual_edit_is_preserved(
    window: Any, prompts: FakePrompts, wait: Wait, tmp_path: Path
) -> None:
    path = tmp_path / "nuevos.aspicio"
    prompts.new = (path, "Colores", "Investigadora")
    window.action_new.trigger()
    wait(lambda: window.idle and window._project_open)
    palette = {color.lower() for color in PASTEL_QUOTATION_COLORS}
    colors: list[str] = []
    code_ids: list[str] = []
    for name in ("Uno", "Dos", "Tres"):
        prompts.code_names.append(name)
        window.action_new_code.trigger()
        wait(lambda: window.idle and window.codes.code_count() == len(colors) + 1)
        node = window.codes.current_node()
        assert node is not None and node.color is not None
        colors.append(node.color)
        code_ids.append(str(node.code_id))
    assert all(color in palette for color in colors)
    assert all(left != right for left, right in itertools.pairwise(colors))
    assert window.codes.select_code(code_ids[0])
    prompts.code_edits.append(("Uno editado", "Definici\u00f3n", "#112233"))
    window.action_edit_code.trigger()
    wait(lambda: window.idle and window.codes.node(code_ids[0]).color == "#112233")
    edited = window.codes.node(code_ids[0])
    assert edited is not None and edited.description == "Definici\u00f3n"
    item = window.codes.item_for(code_ids[0])
    assert item is not None and item.text(0) == "Uno editado"


def test_hex_colors_are_not_shown_in_tree_picker_popover_or_dialogs(
    window: Any, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build(tmp_path)
    open_built(window, prompts, wait, built)
    item = window.codes.item_for(str(built.code))
    assert item is not None
    assert item.text(0) == "Tema"
    assert "#" not in item.text(0) and "color" not in item.text(0).lower()
    assert not item.icon(0).isNull()

    nodes = window._code_nodes_snapshot()
    picker = CodePickerDialog(None, nodes, ())
    assert "#" not in picker.code_list.item(0).text()
    assert not picker.code_list.item(0).icon().isNull()
    picker.deleteLater()

    comparison = ComparisonDialog(None, nodes, DocumentFilterOptions(1, (), ()))
    assert "#" not in comparison.code_combo.itemText(0)
    assert not comparison.code_combo.itemIcon(0).isNull()
    comparison.deleteLater()

    edit = CodeEditDialog(None, "Tema", "", "#225588")
    assert "#" not in edit.color_label.text()
    assert "#" not in edit.color_label.accessibleDescription()
    assert edit.color_label.accessibleDescription() == "con color"
    assert edit.color_swatch.pixmap() is not None and not edit.color_swatch.pixmap().isNull()
    changed_palette = QPalette(edit.palette())
    changed_palette.setColor(QPalette.ColorRole.WindowText, QColor("#ff0000"))
    edit.setPalette(changed_palette)
    QApplication.sendEvent(edit, QEvent(QEvent.Type.PaletteChange))
    qapp.processEvents()
    swatch_image = edit.color_swatch.pixmap().toImage()
    assert swatch_image.pixelColor(0, 0) == QColor("#ff0000")
    edit.deleteLater()

    view = window._quotations[built.q_a1]
    doc_sum = DocumentSummary(built.doc_a, "Doc A", view.revision_id, 1, "txt", len(TEXT_A))
    options = MemoLinkOptions((doc_sum,), nodes, ((built.doc_a, "Doc A", view),))
    link_dialog = MemoLinkDialog(None, options, frozenset())
    link_dialog.kind_combo.setCurrentIndex(2)
    assert "#" not in link_dialog.target_list.item(0).text()
    assert not link_dialog.target_list.item(0).icon().isNull()
    link_dialog.deleteLater()

    code_link = CodeMemoLink(built.code, "Tema", "#225588", True, "2026-01-01T00:00:00.000Z", view.created_by)
    label, tip, icon = format_evidence_item(code_link)
    assert "#" not in label and "#" not in tip and icon is not None
    no_color = CodeMemoLink(built.code, "Sin color", None, False, "2026-01-01T00:00:00.000Z", view.created_by)
    plain_label, plain_tip, plain_icon = format_evidence_item(no_color)
    assert plain_label == "[C\u00f3digo] Sin color (sin color; categor\u00eda, no se aplica)"
    assert plain_tip == plain_label and plain_icon is not None
    window.quotation_popover.set_content("Cita 2", "#225588", (PopoverCodeItem("Tema", "#225588"),))
    popover_labels = [
        child.text() for child in window.quotation_popover.findChildren(QLabel, "quotationPopoverCodeLabel")
    ]
    assert popover_labels == ["1. Tema"]
    qapp.processEvents()


def test_ctrl_k_new_codes_get_non_repeating_pastel_colors(
    window: Any, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build(tmp_path)
    open_built(window, prompts, wait, built)
    window.resize(1280, 720)
    window.show()
    window.raise_()
    window.activateWindow()
    for _ in range(4):
        qapp.processEvents()
    view = window.text_view
    start, end = TEXT_A.index("Beta"), TEXT_A.index("dos.") + len("dos.")
    start_u16 = len(TEXT_A[:start].encode("utf-16-le")) // 2
    end_u16 = len(TEXT_A[:end].encode("utf-16-le")) // 2
    palette = {color.lower() for color in PASTEL_QUOTATION_COLORS}
    colors: list[str] = []
    for name in ("Nuevo CtrlK Uno", "Nuevo CtrlK Dos"):
        cursor = view.textCursor()
        cursor.setPosition(start_u16)
        cursor.setPosition(end_u16, QTextCursor.MoveMode.KeepAnchor)
        view.setTextCursor(cursor)
        view.setFocus(Qt.FocusReason.OtherFocusReason)
        qapp.processEvents()
        prompts.code_picks.append(NewCodePick(name))
        QTest.keyClick(view, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier)
        wait_for_code(window, wait, name)
        node = next(node for node in window._code_nodes_snapshot() if node.name == name)
        assert node.color is not None and node.color in palette
        colors.append(node.color)
    assert colors[0] != colors[1]
    assert window.document_quotations.count() == 3


def test_document_panel_numbers_quotations_strips_previews_and_popover_matches(
    window: Any, prompts: FakePrompts, wait: Wait, tmp_path: Path
) -> None:
    path = tmp_path / "numeracion.aspicio"
    source = tmp_path / "doc.txt"
    source.write_text(STRIP_TEXT, encoding="utf-8")
    created = ProjectSession.create(path, project_name="Numeraci\u00f3n", author_name="Investigadora")
    assert isinstance(created, SessionOpened)
    starts = (STRIP_TEXT.index("Dos"), STRIP_TEXT.index("  Inicio  "), STRIP_TEXT.index("Uno"))
    ends = (starts[0] + 3, STRIP_TEXT.index("\n"), starts[2] + 3)
    with created.session as session:
        doc = commands.import_text_document(session, source, name="Doc").document_id
        q3 = str(commands.create_quotation(session, doc, starts[0], ends[0]).quotation_id)
        q1 = str(commands.create_quotation(session, doc, starts[1], ends[1]).quotation_id)
        q2 = str(commands.create_quotation(session, doc, starts[2], ends[2]).quotation_id)
    prompts.open = path
    window.action_open.trigger()
    wait(lambda: window.idle and window.documents.count() == 1)
    window.documents.setCurrentRow(0)
    wait(lambda: window.idle and window.document_quotations.count() == 3)
    labels = [window.document_quotations.item(row).text() for row in range(3)]
    assert labels == [
        "1 Inicio \u2014 Sin c\u00f3digo",
        "2 Uno \u2014 Sin c\u00f3digo",
        "3 Dos \u2014 Sin c\u00f3digo",
    ]
    assert window.document_quotations.item(0).toolTip() == messages.quotation_position_tooltip("1:1", 0, 10)
    assert window.document_quotations.item(1).toolTip() == messages.quotation_position_tooltip(
        "1:2", starts[2], ends[2]
    )
    stored = window._quotations[q1]
    assert stored.text_snapshot == "  Inicio  " and stored.start == 0 and stored.end == 10
    assert stored.quotation_number == 1 and stored.document_number == 1
    assert window._quotations[q2].quotation_number == 2 and window._quotations[q3].quotation_number == 3
    window.document_quotations.setCurrentRow(1)
    window.quotation._show_quotation_popover(window._quotations[q2])
    assert window.quotation_popover.title_label.text() == "Cita 2"
    assert window.quotation_popover.title_label.accessibleName() == "Cita 2"
    window.quotation._hide_quotation_popover()


def test_cross_document_views_use_stable_references_and_position_tooltips(
    window: Any, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build(tmp_path)
    open_built(window, prompts, wait, built)
    view_a = window._quotations[built.q_a1]
    window.codes.select_code(str(built.code))
    wait(lambda: window.idle and window.coded_quotations.count() == 2)
    rows = [window.coded_quotations.item(row) for row in range(2)]
    assert rows[0].text().startswith("Doc A \u00b7 1:2 ")
    assert rows[0].toolTip().startswith(messages.quotation_position_tooltip("1:2", view_a.start, view_a.end))
    assert rows[0].text() in rows[0].toolTip()
    assert rows[1].text().startswith("Doc B \u00b7 2:1 ")
    window.coded_quotations.setCurrentRow(0)

    window.comparison_panel.show_results(built.comparison)
    card_a = window.comparison_panel.slice_cards[0]
    card_b = window.comparison_panel.slice_cards[1]
    assert card_a.quotations_list.item(0).text().startswith("Doc A \u00b7 1:2 ")
    assert (
        card_a.quotations_list.item(0)
        .toolTip()
        .startswith(messages.quotation_position_tooltip("1:2", view_a.start, view_a.end))
    )
    assert card_a.quotations_list.item(0).text() in card_a.quotations_list.item(0).toolTip()
    assert card_b.quotations_list.item(0).text().startswith("Doc B \u00b7 2:1 ")

    window.show_search_tab()
    window.search_panel.query_edit.setText("tema")
    window.run_search()
    wait(lambda: window.idle and window.search_panel.results_table.rowCount() == 4)
    table = window.search_panel.results_table
    references = [table.item(row, 4).text() for row in range(4)]
    assert references == ["1:1", "1:2", "1:3", "2:1"]
    for row in range(4):
        hit = table.item(row, 0).data(HIT_ROLE)
        pos_item = table.item(row, 4)
        assert pos_item.toolTip() == messages.quotation_position_tooltip(
            references[row], hit.anchor.start, hit.anchor.end
        )
    qapp.processEvents()

    target = tmp_path / "citas.csv"
    prompts.exports.append((target, ExportFormat.CSV))
    window.action_export.trigger()
    wait(lambda: window.idle and target.is_file())
    exported = list(csv.DictReader(io.StringIO(target.read_text(encoding="utf-8"), newline="")))
    by_id = {row["cita_id"]: row["cita_referencia"] for row in exported}
    assert by_id == {built.q_a1: "1:2", built.q_b1: "2:1"}
    assert "2 codificaciones de 2 citas en 2 documentos" in window.banner.text()
    assert "1 cita sin codificar no se export\u00f3" in window.banner.text()


def test_export_banner_uses_singular_and_plural_and_messages_reexport_symbols() -> None:
    one = ExportSummary(ExportFormat.CSV, 1, 1, 1, 1, 0, 1, "0" * 64)
    text = messages.export_completed_text(one)
    assert "1 codificaci\u00f3n de 1 cita en 1 documento" in text
    assert "1 cita sin codificar no se export\u00f3" in text
    many = ExportSummary(ExportFormat.CSV, 2, 2, 2, 0, 0, 1, "0" * 64)
    assert "2 codificaciones de 2 citas en 2 documentos" in messages.export_completed_text(many)
    retrieval = RetrievalExportSummary(ExportFormat.CSV, 1, 1, 1, 1, 0, False, 0, 1, "0" * 64)
    assert "1 codificaci\u00f3n coincidente de 1 cita en 1 documento" in messages.retrieval_export_completed_text(
        retrieval
    )
    protected_one = ExportSummary(ExportFormat.CSV, 1, 1, 1, 0, 1, 1, "0" * 64)
    protected_msg = messages.export_completed_text(protected_one)
    assert "1 celda del CSV empieza ahora por un ap\u00f3strofo" in protected_msg
    assert "no la ejecuten como f\u00f3rmula" in protected_msg
    protected_two = ExportSummary(ExportFormat.CSV, 1, 1, 1, 0, 2, 1, "0" * 64)
    assert "2 celdas del CSV empiezan ahora por un ap\u00f3strofo" in messages.export_completed_text(protected_two)
    search_one = SearchExportSummary(ExportFormat.CSV, 1, 1, 1, 1, False, False, 0, 1, "0" * 64)
    assert "(de 1 buscado)" in messages.search_export_completed_text(search_one)
    search_two = SearchExportSummary(ExportFormat.CSV, 2, 1, 2, 2, False, False, 0, 1, "0" * 64)
    assert "(de 2 buscados)" in messages.search_export_completed_text(search_two)
    for name in ("code_color_note", "quotation_position_tooltip", "quotation_reference_text"):
        assert name in messages.__all__ and hasattr(messages, name)
    assert messages.quotation_reference_text(2, 3) == "2:3"
    assert messages.quotation_position_tooltip("2:3", 4, 9) == "Cita 2:3 \u00b7 Posici\u00f3n: 4\u20139"
    assert messages.quotation_popover_label(2) == "Cita 2"
