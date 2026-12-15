"""Stage A15: Windows GUI end-to-end acceptance for journeys J1-J3, backup restore, safe deletion and logo fallback.

Synthetic data only. Drives the real ``MainWindow``, ``SessionWorker`` and SQLite project files through the user
actions (``FakePrompts`` only script dialogs). Runs offscreen in ``tools/check.py`` and natively on Windows with
``ASPICIOQDA_UI_TEST_PLATFORM=windows``.
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import time
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QIcon, QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QListWidget, QTableWidget, QWidget
from tests.ui.conftest import FakePrompts

from aspicioqda.app.memos import MemoTarget
from aspicioqda.app.queries import CodeNode
from aspicioqda.app.search import SearchHit
from aspicioqda.domain.attribute_values import AttributeType
from aspicioqda.domain.comparative import ComparativeQuery, GroupComparison
from aspicioqda.domain.document_filter import AttributeCondition, DocumentFilter
from aspicioqda.domain.ids import AttributeId, CodeId, DocumentGroupId, DocumentId, MemoId, QuotationId
from aspicioqda.domain.retrieval_filter import RetrievalFilter
from aspicioqda.interchange.coded_quotations import ExportFormat
from aspicioqda.interchange.refi_export import RefiExportSummary
from aspicioqda.storage.backup import backup_folder_for
from aspicioqda.ui import licenses_dialog, messages
from aspicioqda.ui.code_picker import NewCodePick
from aspicioqda.ui.licenses_dialog import LicensesDialog
from aspicioqda.ui.main_window import ID_ROLE, MainWindow
from aspicioqda.ui.memos_panel import MEMO_ID_ROLE
from aspicioqda.ui.search_panel import HIT_ROLE

type Wait = Callable[[Callable[[], bool]], None]

NATIVE = os.environ.get("ASPICIOQDA_UI_TEST_PLATFORM", "offscreen") == "windows"
REPO_ROOT = Path(__file__).resolve().parents[2]
SRC_LOGO_SVG = REPO_ROOT / "src" / "aspicioqda" / "ui" / "assets" / "logo.svg"
PACKAGING_ICO = REPO_ROOT / "packaging" / "aspicioqda.ico"
QT_ALLOWLIST = REPO_ROOT / "packaging" / "qt_allowlist.json"

# Synthetic deterministic corpus (MVP_SCOPE 4.1): 4 interviews and 3 institutional documents.
INTERVIEW_A_CRLF = (
    "Entrevista A: gesti\u00f3n del agua.\r\n"
    "El acceso comunitario al agua es una prioridad.\r\n"
    "La participaci\u00f3n vecinal fortalece la gesti\u00f3n.\r\n"
)
INTERVIEW_A = INTERVIEW_A_CRLF.replace("\r\n", "\n")
INTERVIEW_B = (
    "Entrevista B: calidad y participaci\u00f3n.\n"
    "La calidad del agua preocupa a las familias.\n"
    "Participamos en la asamblea comunal cada mes.\n"
)
INTERVIEW_C = (
    "Entrevista C: cafe\u0301 y gestio\u0301n.\n"
    "La calidad del agua y el cafe\u0301 son temas centrales.\n"
    "La participacio\u0301n en la feria fue amplia.\n"
)
INTERVIEW_D = (
    "Entrevista D: \U0001f469\u200d\U0001f4bb y \U0001f1e8\U0001f1f7.\n"
    "La participaci\u00f3n del equipo \U0001f680 es clave para el agua.\n"
)
LAW_TEXT = (
    "LEY ORG\u00c1NICA DE SOBERAN\u00cdA\n"
    "Art\u00edculo 1. La soberan\u00eda nacional reside en el pueblo.\n"
    "Art\u00edculo 2. La soberan\u00eda alimentaria y la soberan\u00eda energ\u00e9tica son estrat\u00e9gicas.\n"
)
PRESS_TEXT = (
    "# Comunicado de prensa\n\nEl Gobierno reafirma la **soberan\u00eda** popular y la soberan\u00eda territorial.\n"
)
TRANSCRIPT_HEADER = (
    "ACTA DE LA SESI\u00d3N LEGISLATIVA\n"
    "Diputada: La soberan\u00eda del pueblo no se delega.\n"
    "Presidente: Reafirmamos la SOBERAN\u00cdA constitucional.\n"
)
TRANSCRIPT_FILLER = "Intervenci\u00f3n extensa sobre presupuesto, educaci\u00f3n y salud p\u00fablica. "
_TRANSCRIPT_FILLER_BYTES = len(TRANSCRIPT_FILLER.encode("utf-8"))
_TRANSCRIPT_HEADER_BYTES = len(TRANSCRIPT_HEADER.encode("utf-8"))
_TRANSCRIPT_REPEATS = (200_000 - _TRANSCRIPT_HEADER_BYTES + _TRANSCRIPT_FILLER_BYTES - 1) // _TRANSCRIPT_FILLER_BYTES
TRANSCRIPT_TEXT = TRANSCRIPT_HEADER + TRANSCRIPT_FILLER * _TRANSCRIPT_REPEATS + "\n"
EXPECTED_J3_HITS = 8  # 4 in the law, 2 in the press release, 2 in the legislative transcript


@dataclass(frozen=True)
class Corpus:
    folder: Path
    interviews: tuple[Path, Path, Path, Path]
    interview_texts: tuple[str, str, str, str]
    law: Path
    press: Path
    transcript: Path


@pytest.fixture(scope="module")
def corpus(tmp_path_factory: pytest.TempPathFactory) -> Corpus:
    folder = tmp_path_factory.mktemp("a15_corpus")
    files = {}
    for key, name, payload in (
        ("a", "Entrevista_A_crlf.txt", INTERVIEW_A_CRLF.encode("utf-8")),
        ("b", "Entrevista_B_bom.txt", b"\xef\xbb\xbf" + INTERVIEW_B.encode("utf-8")),
        ("c", "Entrevista_C_nfd.txt", INTERVIEW_C.encode("utf-8")),
        ("d", "Entrevista_D_unicode.txt", INTERVIEW_D.encode("utf-8")),
        ("law", "Ley_soberania.txt", LAW_TEXT.replace("\n", "\r\n").encode("utf-8")),
        ("press", "Comunicado_prensa.md", PRESS_TEXT.encode("utf-8")),
        ("transcript", "Acta_legislativa.txt", TRANSCRIPT_TEXT.encode("utf-8")),
    ):
        path = folder / name
        path.write_bytes(payload)
        files[key] = path
    assert files["transcript"].stat().st_size >= 200_000
    return Corpus(
        folder=folder,
        interviews=(files["a"], files["b"], files["c"], files["d"]),
        interview_texts=(INTERVIEW_A, INTERVIEW_B, INTERVIEW_C, INTERVIEW_D),
        law=files["law"],
        press=files["press"],
        transcript=files["transcript"],
    )


def settle(qapp: QApplication, rounds: int = 4) -> None:
    for _ in range(rounds):
        qapp.processEvents()


def activate_window(window: MainWindow, qapp: QApplication) -> None:
    window.resize(1280, 720)
    window.show()
    window.raise_()
    window.activateWindow()
    for _ in range(25):
        settle(qapp, 2)
        if QApplication.activeWindow() is window:
            return
        QTest.qWait(15)


def u16(text: str, cp_index: int) -> int:
    return len(text[:cp_index].encode("utf-16-le")) // 2


def select_text(window: MainWindow, text: str, start: int, end: int) -> None:
    cursor = QTextCursor(window.text_view.document())
    cursor.setPosition(u16(text, start))
    cursor.setPosition(u16(text, end), QTextCursor.MoveMode.KeepAnchor)
    window.text_view.setTextCursor(cursor)


def row_of(widget: QListWidget, identifier: str) -> int:
    for row in range(widget.count()):
        if str(widget.item(row).data(ID_ROLE)) == identifier:
            return row
    raise AssertionError(f"row not found: {identifier}")


def table_cell_text(table: QTableWidget, row: int, column: int) -> str:
    item = table.item(row, column)
    assert item is not None
    return item.text()


def query(path: Path, sql: str, params: tuple[object, ...] = ()) -> list[tuple[Any, ...]]:
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        return list(conn.execute(sql, params).fetchall())
    finally:
        conn.close()


def backup_files(project_path: Path) -> list[str]:
    folder = backup_folder_for(project_path)
    if not folder.exists():
        return []
    return sorted(p.name for p in folder.iterdir() if p.name.endswith(".aqda-backup"))


def read_xlsx_payload(path: Path) -> str:
    with zipfile.ZipFile(path, "r") as archive:
        assert archive.testzip() is None
        names = archive.namelist()
        assert "xl/workbook.xml" in names
        return "\n".join(
            archive.read(name).decode("utf-8", errors="replace") for name in names if name.endswith(".xml")
        )


class UiJourney:
    """Drives the real window, worker and SQLite project through UI actions with scripted dialogs."""

    def __init__(self, window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, folder: Path) -> None:
        self.window = window
        self.prompts = prompts
        self.qapp = qapp
        self.wait = wait
        self.folder = folder
        self.sources = folder / "fuentes"
        self.sources.mkdir(exist_ok=True)

    def settle(self) -> None:
        self.wait(lambda: self.window.idle)
        settle(self.qapp, 2)

    def create_project(self, name: str) -> Path:
        path = self.folder / f"{name.replace(' ', '_')}.aspicio"
        self.prompts.new = (path, name, "Investigadora sintetica")
        self.window.action_new.trigger()
        self.wait(lambda: self.window.idle and self.window._project_open and self.window.documents.count() == 0)
        assert self.window.status_label.text().startswith("Proyecto abierto")
        return path

    def import_path(self, source: Path) -> DocumentId:
        before = self.window.documents.count()
        self.prompts.imports = [source]
        self.window.action_import.trigger()
        self.wait(lambda: self.window.idle and self.window.documents.count() == before + 1)
        row = next(
            r for r in range(self.window.documents.count()) if self.window.documents.item(r).text() == source.stem
        )
        document_id = DocumentId(str(self.window.documents.item(row).data(ID_ROLE)))
        return document_id

    def import_text(self, name: str, content: str) -> tuple[Path, DocumentId]:
        path = self.sources / name
        path.write_bytes(content.encode("utf-8"))
        return path, self.import_path(path)

    def select_document(self, document_id: DocumentId) -> None:
        self.window.documents.setCurrentRow(row_of(self.window.documents, str(document_id)))
        self.wait(
            lambda: (
                self.window.idle
                and self.window._binding is not None
                and self.window._binding.document_id == document_id
            )
        )
        settle(self.qapp, 2)

    def code_node(self, code_id: CodeId) -> CodeNode:
        for node in self.window._code_nodes_snapshot():
            if node.code_id == code_id:
                return node
        raise AssertionError(f"code not found: {code_id}")

    def create_code(self, name: str) -> CodeId:
        before = {node.code_id for node in self.window._code_nodes_snapshot()}
        self.prompts.code_names.append(name)
        self.window.action_new_code.trigger()
        self.wait(
            lambda: self.window.idle and any(node.code_id not in before for node in self.window._code_nodes_snapshot())
        )
        created = [node for node in self.window._code_nodes_snapshot() if node.code_id not in before]
        assert len(created) == 1 and created[0].name == name
        return created[0].code_id

    def select_code(self, code_id: CodeId) -> None:
        assert self.window.codes.select_code(str(code_id))
        self.wait(lambda: self.window.idle and self.window.codes.current_code_id() == str(code_id))

    def create_subcode(self, parent_id: CodeId, name: str) -> CodeId:
        self.select_code(parent_id)
        before = {node.code_id for node in self.window._code_nodes_snapshot()}
        self.prompts.code_names.append(name)
        self.window.action_new_subcode.trigger()
        self.wait(
            lambda: self.window.idle and any(node.code_id not in before for node in self.window._code_nodes_snapshot())
        )
        created = [node for node in self.window._code_nodes_snapshot() if node.code_id not in before]
        assert len(created) == 1 and created[0].name == name and created[0].parent_id == parent_id
        return created[0].code_id

    def move_code_under(self, code_id: CodeId, parent_id: CodeId) -> None:
        self.select_code(code_id)
        shown_before = len(self.prompts.parents_offered)
        self.prompts.parent_choices.append(None)
        self.window.action_move_code.trigger()
        self.settle()
        labels, _current = self.prompts.parents_offered[shown_before]
        wanted = self.code_node(parent_id).name
        index = next(i for i, label in enumerate(labels) if label.split(". ", 1)[-1] == wanted)
        self.prompts.parent_choices.append(index)
        self.window.action_move_code.trigger()
        self.wait(lambda: self.window.idle and self.code_node(code_id).parent_id == parent_id)

    def create_attribute(self, name: str, value_type: AttributeType) -> AttributeId:
        self.prompts.attribute_forms.append((name, "", value_type))
        self.window.action_new_attribute.trigger()
        self.wait(lambda: self.window.idle and any(a.name == name for a in self.window._attributes))
        return next(a.attribute_id for a in self.window._attributes if a.name == name)

    def set_document_values(self, document_id: DocumentId, values: dict[AttributeId, str]) -> None:
        self.select_document(document_id)
        self.wait(
            lambda: (
                self.window.idle
                and self.window._doc_attrs is not None
                and self.window._doc_attrs.document_id == document_id
            )
        )
        shown = self.window._doc_attrs
        assert shown is not None
        answer: dict[AttributeId, str | None] = {row.attribute_id: row.value for row in shown.rows}
        answer.update(values)
        self.prompts.value_edits.append(answer)
        self.window.action_edit_document_attributes.trigger()
        self.wait(lambda: self.window.idle)
        settle(self.qapp, 2)

    def select_text_range(self, text: str, snippet: str) -> tuple[int, int]:
        start = text.index(snippet)
        end = start + len(snippet)
        select_text(self.window, text, start, end)
        return start, end

    def quote(self, text: str, snippet: str) -> QuotationId:
        self.select_text_range(text, snippet)
        before = set(self.window._quotations)
        self.window.action_quote.trigger()
        self.wait(lambda: self.window.idle and len(self.window._quotations) == len(before) + 1)
        created = [qid for qid in self.window._quotations if qid not in before]
        assert len(created) == 1
        return QuotationId(created[0])

    def quote_and_code(self, text: str, snippet: str, code_id: CodeId) -> QuotationId:
        self.select_code(code_id)
        self.select_text_range(text, snippet)
        before = set(self.window._quotations)
        self.window.action_quote_code.trigger()
        self.wait(lambda: self.window.idle and len(self.window._quotations) == len(before) + 1)
        created = [qid for qid in self.window._quotations if qid not in before]
        assert len(created) == 1
        created_id = QuotationId(created[0])
        self.wait(lambda: self.window.idle and bool(self.window._quotations[str(created_id)].codings))
        return created_id

    def apply_code(self, quotation_id: QuotationId, code_id: CodeId) -> None:
        row = row_of(self.window.document_quotations, str(quotation_id))
        self.window.document_quotations.setCurrentRow(row)
        before = len(self.window._quotations[str(quotation_id)].codings)
        self.select_code(code_id)
        self.window.action_apply.trigger()
        self.wait(lambda: self.window.idle and len(self.window._quotations[str(quotation_id)].codings) == before + 1)

    def quote_with_new_code_ctrl_k(self, text: str, snippet: str, code_name: str) -> tuple[QuotationId, CodeId]:
        self.select_text_range(text, snippet)
        self.window.text_view.setFocus(Qt.FocusReason.OtherFocusReason)
        settle(self.qapp, 2)
        quotes_before = set(self.window._quotations)
        codes_before = {node.code_id for node in self.window._code_nodes_snapshot()}
        self.prompts.code_picks.append(NewCodePick(code_name))
        QTest.keyClick(self.window.text_view, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier)
        self.wait(
            lambda: (
                self.window.idle
                and len(self.window._quotations) == len(quotes_before) + 1
                and any(
                    node.name == code_name and node.code_id not in codes_before
                    for node in self.window._code_nodes_snapshot()
                )
                and bool(self.window._quotations[next(iter(set(self.window._quotations) - quotes_before))].codings)
            )
        )
        new_quote = QuotationId(next(iter(set(self.window._quotations) - quotes_before)))
        new_code = next(
            node.code_id
            for node in self.window._code_nodes_snapshot()
            if node.name == code_name and node.code_id not in codes_before
        )
        return new_quote, new_code

    def find_memo_row(self, memo_id: MemoId) -> int:
        widget = self.window.memos_panel.memo_list
        for row in range(widget.count()):
            if widget.item(row).data(MEMO_ID_ROLE) == memo_id:
                return row
        raise AssertionError(f"memo not found: {memo_id}")

    def create_memo(self, title: str, body: str, targets: tuple[MemoTarget, ...] = ()) -> MemoId:
        self.window.show_memos_tab()
        self.wait(lambda: self.window.idle and self.window.memos_panel.new_button.isEnabled())
        self.window.memos_panel.new_button.click()
        settle(self.qapp, 2)
        self.window.memos_panel.title_edit.setText(title)
        self.window.memos_panel.body_edit.setPlainText(body)
        self.window.memos_panel.save_button.click()
        self.wait(
            lambda: (
                self.window.idle
                and self.window.memos_panel.mode == "loaded"
                and self.window.memos_panel.loaded_detail is not None
                and self.window.memos_panel.loaded_detail.title == title
            )
        )
        detail = self.window.memos_panel.loaded_detail
        assert detail is not None
        memo_id = detail.memo_id
        for expected_links, target in enumerate(targets, start=1):
            self.prompts.memo_link_choices.append(target)
            self.window.memos_panel.link_button.click()

            def link_ready(expected: int = expected_links) -> bool:
                return self.window.idle and self.window.memos_panel.evidence_list.count() == expected

            self.wait(link_ready)
        return memo_id

    def select_memo(self, memo_id: MemoId) -> None:
        self.window.show_memos_tab()
        self.wait(lambda: self.window.idle and self.window.memos_panel.memo_list.count() > 0)
        self.window.memos_panel.memo_list.setCurrentRow(self.find_memo_row(memo_id))
        self.wait(
            lambda: (
                self.window.idle
                and self.window.memos_panel.loaded_detail is not None
                and self.window.memos_panel.loaded_detail.memo_id == memo_id
            )
        )
        settle(self.qapp, 2)

    def export_current_memo(self, memo_id: MemoId, target: Path) -> None:
        self.select_memo(memo_id)
        self.prompts.memo_exports.append(target)
        self.window.action_export_memo.trigger()
        self.wait(lambda: self.window.idle and target.is_file())
        assert self.window.banner_kind not in ("error", "refusal")

    def export_all_memos(self, target: Path) -> None:
        self.prompts.memo_exports.append(target)
        self.window.action_export_all_memos.trigger()
        self.wait(lambda: self.window.idle and target.is_file())
        assert self.window.banner_kind not in ("error", "refusal")

    def create_group(self, name: str, member_indices: frozenset[int]) -> DocumentGroupId:
        self.prompts.group_forms.append((name, ""))
        self.window.action_new_group.trigger()
        self.wait(
            lambda: (
                self.window.idle
                and any(
                    self.window.groups.item(r).text().startswith(f"{name} (") for r in range(self.window.groups.count())
                )
            )
        )
        row = next(
            r for r in range(self.window.groups.count()) if self.window.groups.item(r).text().startswith(f"{name} (")
        )
        group_id = DocumentGroupId(str(self.window.groups.item(row).data(ID_ROLE)))
        self.window.groups.setCurrentRow(row)
        self.settle()
        self.prompts.member_choices.append(member_indices)
        self.window.action_group_members.trigger()
        self.wait(
            lambda: (
                self.window.idle
                and any(
                    self.window.groups.item(r).text() == f"{name} ({len(member_indices)})"
                    for r in range(self.window.groups.count())
                )
            )
        )
        return group_id


def _assert_invariants(window: MainWindow) -> None:
    assert len(window.menuBar().actions()) == 6
    shortcuts = sorted(seq.toString() for action in window.actions() for seq in action.shortcuts() if seq.toString())
    assert shortcuts == ["Ctrl+F", "Ctrl+M", "Ctrl+Shift+F", "Ctrl+Shift+R"]
    assert window.styleSheet() == ""
    assert all(w.styleSheet() == "" for w in window.findChildren(QWidget))
    hint = window.minimumSizeHint()
    if NATIVE:
        assert hint.width() <= 479 and hint.height() <= 545, hint


# --- J1: Interviews (thematic analysis) ------------------------------------------------------------------------------


def test_j1_interviews_thematic_analysis_e2e(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path, corpus: Corpus
) -> None:
    ui = UiJourney(window, prompts, qapp, wait, tmp_path)
    activate_window(window, qapp)
    project_path = ui.create_project("J1 Entrevistas")
    _assert_invariants(window)

    # 1. Import the four synthetic transcripts (CRLF, BOM, NFD, emoji/ZWJ/flags) and read the report.
    doc_a = ui.import_path(corpus.interviews[0])
    assert "los saltos de l\u00ednea se normalizaron a LF" in window.banner.text()
    wait(lambda: window.idle and window._binding is not None and window._binding.document_id == doc_a)
    assert window.text_view.toPlainText() == INTERVIEW_A
    assert window.banner.text() == "Documento importado (los saltos de l\u00ednea se normalizaron a LF)."
    original_a = corpus.interviews[0].read_bytes()

    doc_b = ui.import_path(corpus.interviews[1])
    assert "se quit\u00f3 la marca BOM" in window.banner.text()
    wait(lambda: window.idle and window._binding is not None and window._binding.document_id == doc_b)
    assert window.text_view.toPlainText() == INTERVIEW_B

    doc_c = ui.import_path(corpus.interviews[2])
    wait(lambda: window.idle and window._binding is not None and window._binding.document_id == doc_c)
    assert "Documento importado." in window.banner.text()
    assert window.text_view.toPlainText() == INTERVIEW_C  # NFD stays NFD

    doc_d = ui.import_path(corpus.interviews[3])
    wait(lambda: window.idle and window._binding is not None and window._binding.document_id == doc_d)
    assert window.text_view.toPlainText() == INTERVIEW_D  # astral, ZWJ and flags exact
    assert corpus.interviews[0].read_bytes() == original_a  # original bytes untouched
    assert [window.documents.item(r).text() for r in range(4)] == [
        "Entrevista_A_crlf",
        "Entrevista_B_bom",
        "Entrevista_C_nfd",
        "Entrevista_D_unicode",
    ]

    # 2. Add attributes sector (text), fecha (date), edad (number).
    attr_sector = ui.create_attribute("Sector", AttributeType.TEXT)
    attr_fecha = ui.create_attribute("Fecha", AttributeType.DATE)
    attr_edad = ui.create_attribute("Edad", AttributeType.NUMBER)
    for document, sector, fecha, edad in (
        (doc_a, "Rural", "2026-01-10", "45"),
        (doc_b, "Rural", "2026-02-15", "38"),
        (doc_c, "Urbano", "2026-03-20", "52"),
        (doc_d, "Urbano", "2026-04-25", "29"),
    ):
        ui.set_document_values(document, {attr_sector: sector, attr_fecha: fecha, attr_edad: edad})
    ui.select_document(doc_a)
    wait(lambda: window.idle and window.doc_attribute_table.rowCount() == 3)
    values = {
        table_cell_text(window.doc_attribute_table, r, 0): table_cell_text(window.doc_attribute_table, r, 2)
        for r in range(window.doc_attribute_table.rowCount())
    }
    assert values == {"Edad": "45", "Fecha": "10/01/2026", "Sector": "Rural"}

    # 3. Code inductively and arrange codes into a hierarchy.
    ui.select_document(doc_a)
    q1, code_agua = ui.quote_with_new_code_ctrl_k(INTERVIEW_A, "El acceso comunitario al agua", "Agua")
    ui.select_document(doc_a)
    q5, code_participacion = ui.quote_with_new_code_ctrl_k(
        INTERVIEW_A, "La participaci\u00f3n vecinal", "Participaci\u00f3n"
    )
    code_acceso = ui.create_subcode(code_agua, "Acceso")
    code_calidad = ui.create_code("Calidad")
    ui.move_code_under(code_calidad, code_agua)
    assert ui.code_node(code_agua).parent_id is None
    assert ui.code_node(code_acceso).parent_id == code_agua
    assert ui.code_node(code_calidad).parent_id == code_agua
    assert ui.code_node(code_participacion).parent_id is None

    ui.select_document(doc_a)
    q1_row = row_of(window.document_quotations, str(q1))
    window.document_quotations.setCurrentRow(q1_row)
    ui.apply_code(q1, code_acceso)  # q1 carries both Agua (parent) and Acceso (child)

    ui.select_document(doc_b)
    q2 = ui.quote_and_code(INTERVIEW_B, "La calidad del agua preocupa", code_calidad)
    ui.select_document(doc_b)
    q6 = ui.quote_and_code(INTERVIEW_B, "Participamos en la asamblea", code_participacion)

    ui.select_document(doc_c)
    q3 = ui.quote_and_code(INTERVIEW_C, "La calidad del agua y el cafe\u0301", code_calidad)
    ui.select_document(doc_c)
    q7 = ui.quote_and_code(INTERVIEW_C, "La participacio\u0301n en la feria", code_participacion)

    ui.select_document(doc_d)
    q4 = ui.quote_and_code(INTERVIEW_D, "es clave para el agua", code_agua)
    assert len(window._quotations[str(q4)].codings) == 1

    # 4. Write one memo per theme, each linking 3+ quotations.
    memo_agua = ui.create_memo(
        "Memo Agua",
        "El agua es una prioridad comunitaria en las entrevistas.",
        (
            MemoTarget.quotation(q1),
            MemoTarget.quotation(q2),
            MemoTarget.quotation(q3),
            MemoTarget.quotation(q4),
        ),
    )
    memo_participacion = ui.create_memo(
        "Memo Participaci\u00f3n",
        "La participaci\u00f3n vecinal y comunal organiza la gesti\u00f3n.",
        (MemoTarget.quotation(q5), MemoTarget.quotation(q6), MemoTarget.quotation(q7)),
    )
    ui.select_memo(memo_agua)
    assert window.memos_panel.evidence_list.count() == 4
    ui.select_memo(memo_participacion)
    assert window.memos_panel.evidence_list.count() == 3

    # 5. Retrieve the quotations of the parent code including subcodes, filtered by sector.
    ui.select_code(code_agua)
    window.include_subcodes.setChecked(True)
    wait(lambda: window.idle and window.coded_quotations.count() == 4)
    assert {window.coded_quotations.item(r).data(ID_ROLE) for r in range(4)} == {q1, q2, q3, q4}
    criteria = RetrievalFilter(
        frozenset(),
        DocumentFilter(frozenset(), (AttributeCondition(attr_sector, frozenset({"Rural"}), False),)),
    )
    prompts.retrieval_filter_choices.append(criteria)
    window.action_filter_retrieval.trigger()
    wait(lambda: window.idle and window._retrieval_filter == criteria and window.coded_quotations.count() == 2)
    filtered_ids = {str(window.coded_quotations.item(r).data(ID_ROLE)) for r in range(2)}
    assert filtered_ids == {str(q1), str(q2)}
    assert "Rural" in window.retrieval_filter_summary.text()
    assert window.coded_counts.text().startswith("Citas con filtro: 2 de 4")

    # 6. Export quotations to XLSX and the memos with linked evidence to Markdown.
    out = tmp_path / "salidas"
    out.mkdir()
    quotes_xlsx = out / "j1_citas.xlsx"
    prompts.exports.append((quotes_xlsx, ExportFormat.XLSX))
    window.action_export.trigger()
    wait(lambda: window.idle and quotes_xlsx.is_file())
    assert "(XLSX)" in window.banner.text() and window.banner_kind not in ("error", "refusal")
    assert "8 codificaciones de 7 citas en 4 documentos" in window.banner.text()
    payload = read_xlsx_payload(quotes_xlsx)
    assert "Agua" in payload and "Participaci" in payload

    memo_md = out / "j1_memo_agua.md"
    ui.export_current_memo(memo_agua, memo_md)
    memo_text = memo_md.read_text(encoding="utf-8")
    assert "Memo Agua" in memo_text and "prioridad comunitaria" in memo_text
    assert "El acceso comunitario al agua" in memo_text

    # 7. Close, reopen and verify everything persisted.
    window.action_close.trigger()
    wait(lambda: window.idle and not window._project_open)
    prompts.open = project_path
    window.action_open.trigger()
    wait(lambda: window.idle and window._project_open and window.documents.count() == 4)
    assert [window.documents.item(r).text() for r in range(4)] == [
        "Entrevista_A_crlf",
        "Entrevista_B_bom",
        "Entrevista_C_nfd",
        "Entrevista_D_unicode",
    ]
    assert {node.name for node in window._code_nodes_snapshot()} == {
        "Agua",
        "Acceso",
        "Calidad",
        "Participaci\u00f3n",
    }
    assert ui.code_node(code_agua).parent_id is None
    assert ui.code_node(code_acceso).parent_id == code_agua
    assert ui.code_node(code_calidad).parent_id == code_agua
    assert ui.code_node(code_participacion).parent_id is None
    ui.select_document(doc_a)
    assert window.document_quotations.count() == 2
    assert {c.code_name for c in window._quotations[str(q1)].codings} == {"Agua", "Acceso"}
    wait(lambda: window.idle and window._doc_attrs is not None and window._doc_attrs.document_id == doc_a)
    reopened_values = {
        table_cell_text(window.doc_attribute_table, r, 0): table_cell_text(window.doc_attribute_table, r, 2)
        for r in range(window.doc_attribute_table.rowCount())
    }
    assert reopened_values == {"Edad": "45", "Fecha": "10/01/2026", "Sector": "Rural"}
    assert not window.include_subcodes.isChecked()
    ui.select_code(code_agua)
    window.include_subcodes.setChecked(True)
    wait(lambda: window.idle and window.coded_quotations.count() == 4)
    prompts.retrieval_filter_choices.append(criteria)
    window.action_filter_retrieval.trigger()
    wait(lambda: window.idle and window._retrieval_filter == criteria and window.coded_quotations.count() == 2)
    window.show_memos_tab()
    wait(lambda: window.idle and window.memos_panel.memo_list.count() == 2)
    ui.select_memo(memo_agua)
    assert window.memos_panel.evidence_list.count() == 4
    ui.select_memo(memo_participacion)
    assert window.memos_panel.evidence_list.count() == 3
    _assert_invariants(window)


# --- J2: Comparative case study --------------------------------------------------------------------------------------


def test_j2_comparative_case_study_e2e(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path, corpus: Corpus
) -> None:
    ui = UiJourney(window, prompts, qapp, wait, tmp_path)
    activate_window(window, qapp)
    project_path = ui.create_project("J2 Casos")
    documents = tuple(ui.import_path(path) for path in corpus.interviews)
    wait(lambda: window.idle and window.documents.count() == 4)

    # 1. Create one document group per case (two municipalities).
    group_norte = ui.create_group("Municipio Norte", frozenset({0, 1}))
    group_sur = ui.create_group("Municipio Sur", frozenset({2, 3}))
    wait(lambda: window.idle and window.groups.count() == 2)
    assert any(window.groups.item(r).text() == "Municipio Norte (2)" for r in range(window.groups.count()))
    assert any(window.groups.item(r).text() == "Municipio Sur (2)" for r in range(window.groups.count()))

    # 2. Code both cases with the same codebook.
    code_root = ui.create_code("Tema compartido")
    code_sub = ui.create_subcode(code_root, "Subc\u00f3digo compartido")
    ui.select_document(documents[0])
    q1 = ui.quote_and_code(INTERVIEW_A, "El acceso comunitario al agua", code_root)
    ui.select_document(documents[1])
    q2 = ui.quote_and_code(INTERVIEW_B, "La calidad del agua preocupa", code_sub)
    ui.select_document(documents[2])
    q3 = ui.quote_and_code(INTERVIEW_C, "La calidad del agua y el cafe\u0301", code_root)
    ui.select_document(documents[3])
    q4 = ui.quote_and_code(INTERVIEW_D, "es clave para el agua", code_sub)

    # 3. Compare the coded evidence per group (comparative retrieval, A11).
    comparison = ComparativeQuery(code_root, True, GroupComparison((group_norte, group_sur)))
    prompts.comparison_choices.append(comparison)
    window.action_configure_comparison.trigger()
    wait(
        lambda: window.idle and window._comparison_query == comparison and len(window.comparison_panel.slice_cards) == 2
    )
    cards = window.comparison_panel.slice_cards
    assert [card.title_label.text() for card in cards] == ["Municipio Norte", "Municipio Sur"]
    assert cards[0].quotations_list.count() == 2
    assert cards[1].quotations_list.count() == 2
    assert window.comparison_panel.overlap_label.text() == ""
    assert str(window.comparison_panel.layout_mode) == "side_by_side"
    window.comparison_panel.layout_toggle_button.click()
    settle(qapp, 3)
    assert str(window.comparison_panel.layout_mode) == "stacked"
    window.comparison_panel.layout_toggle_button.click()
    settle(qapp, 3)
    assert str(window.comparison_panel.layout_mode) == "side_by_side"

    # 4. Write case memos with linked evidence.
    memo_norte = ui.create_memo(
        "Memo caso Norte",
        "En el municipio Norte el agua organiza la agenda comunal.",
        (
            MemoTarget.document(documents[0]),
            MemoTarget.quotation(q1),
            MemoTarget.quotation(q2),
        ),
    )
    memo_sur = ui.create_memo(
        "Memo caso Sur",
        "En el municipio Sur la calidad del agua y la participaci\u00f3n se cruzan.",
        (
            MemoTarget.document(documents[2]),
            MemoTarget.quotation(q3),
            MemoTarget.quotation(q4),
        ),
    )
    ui.select_memo(memo_norte)
    assert window.memos_panel.evidence_list.count() == 3
    ui.select_memo(memo_sur)
    assert window.memos_panel.evidence_list.count() == 3

    # 5. Export comparative evidence and memos.
    out = tmp_path / "salidas"
    out.mkdir()
    comp_csv = out / "j2_comparacion.csv"
    prompts.comparative_exports.append((comp_csv, ExportFormat.CSV))
    window.comparison_panel.export_button.click()
    wait(lambda: window.idle and comp_csv.is_file())
    assert window.banner_kind not in ("error", "refusal")
    comp_text = comp_csv.read_text(encoding="utf-8")
    assert "Municipio Norte" in comp_text and "Municipio Sur" in comp_text
    assert str(q1) in comp_text and str(q3) in comp_text

    memos_md = out / "j2_memos.md"
    ui.export_all_memos(memos_md)
    memos_text = memos_md.read_text(encoding="utf-8")
    assert "Memo caso Norte" in memos_text and "Memo caso Sur" in memos_text
    assert "agenda comunal" in memos_text and "se cruzan" in memos_text

    # Reopen and verify groups, codebook, codings and memos persist.
    window.action_close.trigger()
    wait(lambda: window.idle and not window._project_open)
    prompts.open = project_path
    window.action_open.trigger()
    wait(lambda: window.idle and window._project_open and window.documents.count() == 4)
    assert window.groups.count() == 2
    assert any(window.groups.item(r).text() == "Municipio Norte (2)" for r in range(window.groups.count()))
    assert any(window.groups.item(r).text() == "Municipio Sur (2)" for r in range(window.groups.count()))
    assert ui.code_node(code_sub).parent_id == code_root
    ui.select_code(code_root)
    window.include_subcodes.setChecked(True)
    wait(lambda: window.idle and window.coded_quotations.count() == 4)
    assert {str(window.coded_quotations.item(r).data(ID_ROLE)) for r in range(4)} == {
        str(q1),
        str(q2),
        str(q3),
        str(q4),
    }
    window.show_memos_tab()
    wait(lambda: window.idle and window.memos_panel.memo_list.count() == 2)
    ui.select_memo(memo_norte)
    assert window.memos_panel.evidence_list.count() == 3
    ui.select_memo(memo_sur)
    assert window.memos_panel.evidence_list.count() == 3
    _assert_invariants(window)


# --- J3: Political documents / critical discourse analysis -----------------------------------------------------------


def test_j3_political_documents_cda_e2e(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path, corpus: Corpus
) -> None:
    ui = UiJourney(window, prompts, qapp, wait, tmp_path)
    activate_window(window, qapp)
    project_path = ui.create_project("J3 Discursos")

    # 1. Import a law, a press release (.md) and a legislative transcript.
    law_doc = ui.import_path(corpus.law)
    press_doc = ui.import_path(corpus.press)
    transcript_doc = ui.import_path(corpus.transcript)
    wait(lambda: window.idle and window.documents.count() == 3)

    # 2. Search accent-insensitively ("soberania" finds "soberan\u00eda") and open hits in context.
    window.text_view.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp, 2)
    QTest.keyClick(
        window.text_view,
        Qt.Key.Key_F,
        Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
    )
    wait(lambda: window.center_tabs.currentIndex() == 3 and window.search_panel.query_edit.isEnabled())
    window.search_panel.query_edit.setText("soberania")
    window.search_panel.search_button.click()
    wait(lambda: window.idle and window.search_panel.results_table.rowCount() == EXPECTED_J3_HITS)
    table = window.search_panel.results_table
    assert table.columnCount() == 5
    assert f"{EXPECTED_J3_HITS} coincidencias" in window.search_panel.summary_label.text()
    assert "3 documentos" in window.search_panel.summary_label.text()

    def hit_row(document_id: DocumentId, *, start_after: int = -1) -> tuple[int, SearchHit]:
        for row in range(table.rowCount()):
            item = table.item(row, 0)
            assert item is not None
            hit = item.data(HIT_ROLE)
            assert isinstance(hit, SearchHit)
            if hit.document_id == document_id and hit.anchor.start > start_after:
                return row, hit
        raise AssertionError(f"no hit for document {document_id}")

    press_row, press_hit = hit_row(press_doc)
    table.setCurrentCell(press_row, 0)
    window.search_panel.go_to_button.click()
    wait(lambda: window.idle and window._binding is not None and window._binding.document_id == press_doc)
    settle(qapp, 2)
    assert window.center_tabs.currentIndex() == 0
    assert window.text_view.toPlainText() == PRESS_TEXT  # Markdown stays plain source text
    assert window.text_view.textCursor().selectedText() == press_hit.matched_text
    assert press_hit.matched_text == "soberan\u00eda"

    # 3. Create quotations and code discursive strategies.
    code_soberania = ui.create_code("Soberan\u00eda discursiva")
    ui.select_code(code_soberania)
    before_quotes = set(window._quotations)
    window.action_quote_code.trigger()
    wait(lambda: window.idle and len(window._quotations) == len(before_quotes) + 1)
    q_press = QuotationId(next(iter(set(window._quotations) - before_quotes)))
    wait(lambda: window.idle and bool(window._quotations[str(q_press)].codings))

    code_legitimacion = ui.create_code("Estrategia de legitimaci\u00f3n")
    window.show_search_tab()
    law_row, law_hit = hit_row(law_doc)
    table.setCurrentCell(law_row, 0)
    window.search_panel.go_to_button.click()
    wait(lambda: window.idle and window._binding is not None and window._binding.document_id == law_doc)
    settle(qapp, 2)
    assert window.text_view.toPlainText() == LAW_TEXT
    assert window.text_view.textCursor().selectedText() == law_hit.matched_text
    ui.select_code(code_legitimacion)
    before_quotes = set(window._quotations)
    window.action_quote_code.trigger()
    wait(lambda: window.idle and len(window._quotations) == len(before_quotes) + 1)
    q_law = QuotationId(next(iter(set(window._quotations) - before_quotes)))
    wait(lambda: window.idle and bool(window._quotations[str(q_law)].codings))

    ui.select_code(code_soberania)
    q_manual = ui.quote_and_code(LAW_TEXT, "La soberan\u00eda alimentaria", code_soberania)
    assert len(window._quotations[str(q_manual)].codings) == 1
    assert window._binding is not None and window._binding.document_id == law_doc
    ui.select_document(transcript_doc)
    q_transcript = ui.quote_and_code(TRANSCRIPT_TEXT, "La soberan\u00eda del pueblo", code_legitimacion)
    assert len(window._quotations[str(q_transcript)].codings) == 1

    # 4. Write an analytic memo linked to the quotations.
    memo_id = ui.create_memo(
        "Memo estrategias discursivas",
        "La soberan\u00eda se construye con legitimaci\u00f3n institucional y alimentaria.",
        (
            MemoTarget.quotation(q_press),
            MemoTarget.quotation(q_law),
            MemoTarget.quotation(q_manual),
            MemoTarget.quotation(q_transcript),
        ),
    )
    ui.select_memo(memo_id)
    assert window.memos_panel.evidence_list.count() == 4

    # 5. Export the REFI-QDA package and the quotations.
    out = tmp_path / "salidas"
    out.mkdir()
    qdpx = out / "j3_proyecto.qdpx"
    prompts.refi_exports.append(qdpx)
    window.action_export_refi_qda.trigger()
    wait(lambda: window.idle and qdpx.is_file())
    assert window.banner_kind == "warning"
    with zipfile.ZipFile(qdpx, "r") as archive:
        assert "project.qde" in archive.namelist()
        assert archive.testzip() is None
        qde = archive.read("project.qde")
        assert b"soberan" in qde.lower()
    assert len(prompts.refi_reports_shown) == 1
    report_title, report_text, report_summary = prompts.refi_reports_shown[0]
    assert report_title == messages.REFI_REPORT_TITLE
    assert messages.REFI_REPORT_TITLE in report_text
    assert isinstance(report_summary, RefiExportSummary)
    assert report_summary.report.has_warnings
    assert report_summary.report.original_bytes_differ_from_canonical == 1

    quotes_xlsx = out / "j3_citas.xlsx"
    prompts.exports.append((quotes_xlsx, ExportFormat.XLSX))
    window.action_export.trigger()
    wait(lambda: window.idle and quotes_xlsx.is_file())
    assert "(XLSX)" in window.banner.text() and window.banner_kind not in ("error", "refusal")
    assert "4 codificaciones de 4 citas en 3 documentos" in window.banner.text()
    xlsx_payload = read_xlsx_payload(quotes_xlsx)
    assert "Soberan" in xlsx_payload

    # Close, reopen and verify the project state and search.
    window.action_close.trigger()
    wait(lambda: window.idle and not window._project_open)
    prompts.open = project_path
    window.action_open.trigger()
    wait(lambda: window.idle and window._project_open and window.documents.count() == 3)
    assert {node.name for node in window._code_nodes_snapshot()} == {
        "Soberan\u00eda discursiva",
        "Estrategia de legitimaci\u00f3n",
    }
    window.show_search_tab(focus_query=True)
    window.search_panel.query_edit.setText("soberania")
    window.search_panel.search_button.click()
    wait(lambda: window.idle and window.search_panel.results_table.rowCount() == EXPECTED_J3_HITS)
    window.show_memos_tab()
    wait(lambda: window.idle and window.memos_panel.memo_list.count() == 1)
    ui.select_memo(memo_id)
    assert window.memos_panel.evidence_list.count() == 4
    assert {str(window.documents.item(r).data(ID_ROLE)) for r in range(3)} == {
        str(law_doc),
        str(press_doc),
        str(transcript_doc),
    }
    _assert_invariants(window)


# --- Backup restore and safe deletion through real UI flows ----------------------------------------------------------


def test_backup_restore_and_safe_deletion_e2e(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    ui = UiJourney(window, prompts, qapp, wait, tmp_path)
    activate_window(window, qapp)
    project_path = ui.create_project("A1 A5 A6")
    doc_a = ui.import_text("doc_a.txt", "Documento Alfa con texto suficiente para citas.\n")[1]
    time.sleep(0.02)
    doc_b = ui.import_text("doc_b.txt", "Documento Beta con otro texto distinto.\n")[1]
    wait(lambda: window.idle and window.documents.count() == 2)

    code_root = ui.create_code("Tema")
    code_child = ui.create_subcode(code_root, "Subtema")
    ui.select_document(doc_a)
    q_a1 = ui.quote_and_code("Documento Alfa con texto suficiente para citas.\n", "Documento Alfa", code_root)
    ui.apply_code(q_a1, code_child)
    q_a2 = ui.quote_and_code("Documento Alfa con texto suficiente para citas.\n", "texto suficiente", code_root)
    ui.select_document(doc_b)
    q_b1 = ui.quote_and_code("Documento Beta con otro texto distinto.\n", "Documento Beta", code_root)
    memo_id = ui.create_memo(
        "Memo A1",
        "Cuerpo del memo antes de restaurar.",
        (
            MemoTarget.document(doc_a),
            MemoTarget.quotation(q_a1),
            MemoTarget.code(code_root),
        ),
    )
    ui.select_memo(memo_id)
    assert window.memos_panel.evidence_list.count() == 3

    # Importing a third document takes a verified backup of this two-document state first.
    time.sleep(0.02)
    doc_c = ui.import_text("doc_c.txt", "Documento Gamma posterior a la copia.\n")[1]
    wait(lambda: window.idle and window.documents.count() == 3)
    backups_before_restore = backup_files(project_path)
    assert backups_before_restore
    target_backup = backups_before_restore[-1]

    # Cancel the explicit restore confirmation: nothing changes.
    prompts.backup_choices = [target_backup]
    prompts.backup_confirmations = [False]
    window.action_restore_backup.trigger()
    wait(lambda: window.idle and not window._restore_flow_active)
    assert window.documents.count() == 3
    assert window.banner_kind == "info" and window.banner.text() == messages.RESTORE_CANCELLED

    # Confirm: restores the two-document verified backup and preserves the pre-restore state.
    prompts.backup_choices = [target_backup]
    prompts.backup_confirmations = [True]
    window.action_restore_backup.trigger()
    wait(lambda: window.idle and not window._restore_flow_active and window.documents.count() == 2)
    assert window.documents.count() == 2
    assert {window.documents.item(r).data(ID_ROLE) for r in range(2)} == {doc_a, doc_b}
    assert doc_c not in {window.documents.item(r).data(ID_ROLE) for r in range(2)}
    assert "Proyecto restaurado" in window.banner.text()
    assert any(entry[1] == "RestoreBackup" and entry[2] == "completed" for entry in window.request_log)
    assert len(backup_files(project_path)) > len(backups_before_restore)
    assert window.codes.code_count() == 2
    ui.select_document(doc_a)
    assert window.document_quotations.count() == 2
    assert {str(window.document_quotations.item(r).data(ID_ROLE)) for r in range(2)} == {
        str(q_a1),
        str(q_a2),
    }
    window.show_memos_tab()
    wait(lambda: window.idle and window.memos_panel.memo_list.count() == 1)
    ui.select_memo(memo_id)
    assert window.memos_panel.evidence_list.count() == 3
    edited_memo_body = "Cuerpo del memo editado tras restaurar."
    window.memos_panel.body_edit.setPlainText(edited_memo_body)
    window.memos_panel.save_button.click()
    wait(
        lambda: (
            window.idle
            and window.memos_panel.loaded_detail is not None
            and window.memos_panel.loaded_detail.body == edited_memo_body
        )
    )

    # Safe deletion: cancel one deletion then confirm quotation, code, document and memo deletion.
    ui.select_document(doc_a)
    window.document_quotations.setCurrentRow(row_of(window.document_quotations, str(q_a1)))
    window.document_quotations.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp, 2)
    backups_before = set(backup_files(project_path))
    prompts.deletion_confirmations.append(False)
    window.action_delete_quotation.trigger()
    wait(lambda: window.idle and len(prompts.deletion_confirmations_shown) == 1)
    assert window.documents.count() == 2 and window.document_quotations.count() == 2
    assert window.banner.text() == messages.DELETION_CANCELLED
    assert query(project_path, "SELECT count(*) FROM quotation") == [(3,)]
    assert set(backup_files(project_path)) == backups_before

    prompts.deletion_confirmations.append(True)
    window.action_delete_quotation.trigger()
    wait(
        lambda: (
            window.idle
            and window.document_quotations.count() == 1
            and window.banner.text().startswith("Cita eliminada")
        )
    )
    settle(qapp, 2)
    assert q_a1 not in {QuotationId(str(k)) for k in window._quotations}
    assert query(project_path, "SELECT count(*) FROM quotation") == [(2,)]
    assert query(project_path, "SELECT count(*) FROM coding") == [(2,)]
    assert query(project_path, "SELECT count(*) FROM memo_link") == [(2,)]
    assert set(backup_files(project_path)) - backups_before
    assert window.focusWidget() is window.document_quotations

    ui.select_code(code_root)
    window.codes.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp, 2)
    backups_before = set(backup_files(project_path))
    prompts.deletion_confirmations.append(True)
    window.action_delete_code.trigger()
    wait(
        lambda: (
            window.idle
            and window.codes.node(str(code_root)) is None
            and window.banner.text().startswith("C\u00f3digo eliminado")
        )
    )
    settle(qapp, 2)
    assert window.codes.code_count() == 1
    child_node = window.codes.node(str(code_child))
    assert child_node is not None and child_node.parent_id is None
    assert query(project_path, "SELECT count(*) FROM coding") == [(0,)]
    assert query(project_path, "SELECT count(*) FROM quotation") == [(2,)]
    assert query(project_path, "SELECT count(*) FROM memo_link WHERE code_id = ?", (code_root,)) == [(0,)]
    assert set(backup_files(project_path)) - backups_before
    assert window.focusWidget() is window.codes

    ui.select_document(doc_a)
    window.documents.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp, 2)
    backups_before = set(backup_files(project_path))
    prompts.deletion_confirmations.append(True)
    window.action_delete_document.trigger()
    wait(
        lambda: window.idle and window.documents.count() == 1 and window.banner.text().startswith("Documento eliminado")
    )
    settle(qapp, 2)
    assert {window.documents.item(r).data(ID_ROLE) for r in range(1)} == {doc_b}
    wait(lambda: window.idle and window._binding is not None and window._binding.document_id == doc_b)
    assert window.document_quotations.count() == 1
    assert query(project_path, "SELECT count(*) FROM document") == [(1,)]
    assert query(project_path, "SELECT count(*) FROM source_revision") == [(1,)]
    assert query(project_path, "SELECT count(*) FROM quotation") == [(1,)]
    assert query(project_path, "SELECT count(*) FROM memo") == [(1,)]
    assert query(project_path, "SELECT count(*) FROM memo_link") == [(0,)]
    assert set(backup_files(project_path)) - backups_before
    assert window.focusWidget() is window.documents

    window.show_memos_tab()
    wait(lambda: window.idle and window.memos_panel.memo_list.count() == 1)
    ui.select_memo(memo_id)
    backups_before = set(backup_files(project_path))
    prompts.memo_confirmations.append(True)
    window.action_delete_memo.trigger()
    wait(lambda: window.idle and window.memos_panel.memo_list.count() == 0)
    settle(qapp, 2)
    assert query(project_path, "SELECT count(*) FROM memo") == [(0,)]
    assert query(project_path, "SELECT count(*) FROM document") == [(1,)]
    assert query(project_path, "SELECT count(*) FROM quotation") == [(1,)]
    assert str(q_b1) in {str(k) for k in window._quotations}
    assert set(backup_files(project_path)) - backups_before
    _assert_invariants(window)


# --- Custom logo (SVG source mode and frozen ICO fallback) -----------------------------------------------------------


def test_logo_loads_in_source_mode_main_window_and_licenses_dialog(window: MainWindow, qapp: QApplication) -> None:
    assert SRC_LOGO_SVG.is_file()
    assert licenses_dialog.locate_logo_file() == SRC_LOGO_SVG
    window.resize(1280, 720)
    activate_window(window, qapp)
    icon = window.windowIcon()
    assert not icon.isNull()
    pixmap = icon.pixmap(QSize(56, 56))
    assert not pixmap.isNull() and pixmap.width() > 0 and pixmap.height() > 0

    dialog = LicensesDialog(None)
    try:
        assert dialog.logo_label.accessibleName() == "AspicioQDA"
        assert not dialog.logo_label.isHidden()
        assert not dialog.logo_label.pixmap().isNull()
    finally:
        dialog.close()
        dialog.deleteLater()
        settle(qapp, 2)

    captured: dict[str, bool] = {}

    def inspect_and_close() -> None:
        active = window._licenses_dialog
        assert active is not None
        captured["visible"] = not active.logo_label.isHidden()
        captured["pixmap"] = not active.logo_label.pixmap().isNull()
        QTest.keyClick(active, Qt.Key.Key_Escape)

    QTimer.singleShot(30, inspect_and_close)
    window.action_licenses.trigger()
    settle(qapp, 4)
    assert window._licenses_dialog is None
    assert captured == {"visible": True, "pixmap": True}


def test_logo_ico_fallback_when_frozen_bundle_has_no_svg_rendering(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    allowlist = json.loads(QT_ALLOWLIST.read_text(encoding="utf-8"))
    forbidden = {str(item).lower() for item in allowlist["forbidden_patterns"]}
    allowed_paths = {str(entry["path"]).lower() for entry in allowlist["allowed_files"]}
    assert "qt6svg" in forbidden
    assert not any("qt6svg" in path or "qsvg" in path for path in allowed_paths)
    assert PACKAGING_ICO.is_file()

    bundle = tmp_path / "AspicioQDA"
    internal = bundle / "_internal"
    assets = internal / "aspicioqda" / "ui" / "assets"
    assets.mkdir(parents=True)
    staged_svg = assets / "logo.svg"
    staged_svg.write_bytes(SRC_LOGO_SVG.read_bytes())
    staged_ico = assets / "aspicioqda.ico"
    staged_ico.write_bytes(PACKAGING_ICO.read_bytes())

    real_icon = QIcon
    requested: list[str] = []

    def no_svg_icon(path: str = "") -> QIcon:
        """Simulates the frozen allowlist (no QtSvg/qsvg): SVG paths yield a null QIcon; ICO loads normally."""
        requested.append(path)
        if path.lower().endswith(".svg"):
            return real_icon()
        return real_icon(path)

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(bundle / "AspicioQDA.exe"))
    monkeypatch.setattr(sys, "_MEIPASS", str(internal), raising=False)
    monkeypatch.setattr(licenses_dialog, "QIcon", no_svg_icon)

    assert licenses_dialog.locate_logo_file() == staged_svg
    assert licenses_dialog.locate_logo_icon_file() == staged_ico
    icon = licenses_dialog.load_logo_icon()
    assert not icon.isNull()
    pixmap = icon.pixmap(QSize(56, 56))
    assert not pixmap.isNull() and pixmap.width() > 0 and pixmap.height() > 0
    assert any(path.lower().endswith(".svg") for path in requested)
    assert any(path.lower().endswith(".ico") for path in requested)

    prompts = FakePrompts()
    window = MainWindow(prompts=prompts)
    try:
        window_icon = window.windowIcon()
        assert not window_icon.isNull()
        assert not window_icon.pixmap(QSize(56, 56)).isNull()
        dialog = LicensesDialog(window)
        try:
            assert not dialog.logo_label.isHidden()
            assert not dialog.logo_label.pixmap().isNull()
        finally:
            dialog.close()
            dialog.deleteLater()
            settle(qapp, 2)
    finally:
        window.close()
        assert window.worker.isFinished()
        window.deleteLater()
        settle(qapp, 2)

    # Missing both assets stays safe: null icon, hidden dialog logo, no exception.
    staged_svg.unlink()
    staged_ico.unlink()
    assert licenses_dialog.load_logo_icon().isNull()
    fallback_dialog = LicensesDialog(None)
    try:
        assert fallback_dialog.logo_label.isHidden()
    finally:
        fallback_dialog.close()
        fallback_dialog.deleteLater()
        settle(qapp, 2)
