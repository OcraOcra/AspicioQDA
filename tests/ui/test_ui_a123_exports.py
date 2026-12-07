"""Stage A12.3: Export UI integration, RefiExportReportDialog, staleness/unsaved guards, privacy, and native Windows QA.

Runs offscreen by default and natively with ``ASPICIOQDA_UI_TEST_PLATFORM=windows``. Synthetic data only.
"""

from __future__ import annotations

import dataclasses
import hashlib
import os
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QFontMetrics
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu, QSplitter, QTabWidget, QToolBar

from aspicioqda.app import attributes, commands, groups, memos, queries
from aspicioqda.app.memos import MemoTarget
from aspicioqda.app.session import ProjectSession, SessionOpened, session_store
from aspicioqda.domain.attribute_values import AttributeType
from aspicioqda.domain.comparative import ComparativeQuery, GroupComparison
from aspicioqda.domain.ids import (
    AttributeId,
    CodeId,
    DocumentGroupId,
    DocumentId,
    MemoId,
    QuotationId,
    RevisionId,
    new_id,
)
from aspicioqda.domain.offsets import CodePoint, CpRange
from aspicioqda.interchange.coded_quotations import ExportFormat, md_inline
from aspicioqda.interchange.refi_export import RefiExportSummary
from aspicioqda.interchange.search_export import SearchExportSummary
from aspicioqda.ui import messages
from aspicioqda.ui.main_window import (
    CHANGES,
    EXPORT_FILTER_BY_FORMAT,
    EXPORT_FILTERS,
    MEMO_EXPORT_FILTERS,
    REFI_EXPORT_FILTERS,
    TABULAR_EXPORT_FILTER_BY_FORMAT,
    TABULAR_EXPORT_FILTERS,
    MainWindow,
    export_choice,
    single_format_export_path,
)
from aspicioqda.ui.refi_report_dialog import RefiExportReportDialog
from aspicioqda.ui.worker import (
    ErrorInfo,
    ExportComparison,
    ExportMemos,
    ExportRefiQda,
    ExportSearchResults,
)

from .conftest import FakePrompts

type Wait = Callable[[Callable[[], bool]], None]

NATIVE = os.environ.get("ASPICIOQDA_UI_TEST_PLATFORM", "offscreen") == "windows"
SIZES = [(1024, 576), (1100, 520), (1280, 720)]

SENTINEL_DOC = "SENTINEL_DOC_A123"
SENTINEL_QUOTE = "SENTINEL_QUOTE_A123"
SENTINEL_QUERY = "SENTINEL_KWIC_A123"
SENTINEL_MEMO_TITLE = "SENTINEL_MEMO_TITLE_A123"
SENTINEL_MEMO_BODY = "SENTINEL_MEMO_BODY_A123"
SENTINEL_CODE = "SENTINEL_CODE_A123"

DOC_A_REV1 = "Texto hist\u00f3rico inicial con pasaje antiguo para REFI-QDA.\r\n"
DOC_A_REV2 = (
    f"Inicio A con cafe\u0301 y {SENTINEL_QUOTE}.\n"
    f"=SUM(A1:A2) f\u00f3rmula literal con {SENTINEL_QUERY} y \U0001f680.\n"
    "Cierre con grafema cafe\u0301 compuesto."
)
DOC_B_TEXT = f"Documento B compartido con {SENTINEL_QUERY} en solapamiento.\nPasaje B citable."


@dataclass(frozen=True, slots=True)
class Built:
    path: Path
    doc_a: DocumentId
    doc_b: DocumentId
    code_root: CodeId
    code_sub: CodeId
    group_norte: DocumentGroupId
    group_sur: DocumentGroupId
    attr_sector: AttributeId
    q_hist: QuotationId
    q_formula: QuotationId
    q_split: QuotationId
    q_b: QuotationId
    memo_linked: MemoId
    memo_project: MemoId


def build_rich_project(folder: Path) -> Built:
    """Project exercising all 7 export paths, REFI warnings/omissions, formula guard, overlap, and linked memos."""
    project_path = folder / "a123_exports.aspicio"
    opened = ProjectSession.create(project_path, project_name="Proyecto A123", author_name="Investigadora")
    assert isinstance(opened, SessionOpened)
    session = opened.session
    try:
        file_a = folder / "doc_a.txt"
        file_a.write_bytes(DOC_A_REV1.encode("utf-8"))  # CRLF -> original_bytes_differ_from_canonical
        file_b = folder / "doc_b.txt"
        file_b.write_bytes(DOC_B_TEXT.encode("utf-8"))

        imp_a = commands.import_text_document(session, file_a, name=SENTINEL_DOC)
        imp_b = commands.import_text_document(session, file_b, name="Documento B")

        code_root = commands.create_code(session, SENTINEL_CODE, color="#225588")
        code_sub = commands.create_code(session, "Subtema", parent_id=code_root, color="#44aa66")

        # Historical quotation on doc_a rev 1
        rev1 = queries.current_revision_text(session, imp_a.document_id)
        sh = CodePoint(rev1.text.index("pasaje antiguo"))
        eh = CodePoint(sh + len("pasaje antiguo"))
        q_hist = commands.create_quotation_for_anchor(
            session, imp_a.document_id, CpRange(rev1.revision_id, rev1.text_sha256, sh, eh)
        ).quotation_id
        commands.apply_code(session, q_hist, code_root)

        # Append rev 2 on doc_a with non-NFC text (nfc_stable=0) and had_bom=1 for REFI warnings
        store, _author = session_store(session)
        new_rev_id = RevisionId(new_id())
        raw_new = DOC_A_REV2.encode("utf-8")
        with store.transaction() as tx:
            tx.execute(
                "INSERT INTO source_revision SELECT ?, document_id, ?, ?, ?, original_filename, source_format,"
                " extractor_version, encoding, 1, 'CRLF', ?, ?, ?, 0, created_at"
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

        # Formula-starting quotation on doc_a rev 2
        sf = CodePoint(rev2.text.index("=SUM(A1:A2)"))
        ef = CodePoint(sf + len("=SUM(A1:A2) f\u00f3rmula literal"))
        q_formula = commands.create_quotation_for_anchor(
            session, imp_a.document_id, CpRange(rev2.revision_id, rev2.text_sha256, sf, ef)
        ).quotation_id
        commands.apply_code(session, q_formula, code_root)

        # Split-cluster quotation on doc_a rev 2 (ends between 'e' and U+0301 in "cafe\u0301")
        ss = CodePoint(rev2.text.index("grafema cafe\u0301"))
        es = CodePoint(ss + len("grafema cafe"))
        q_split = commands.create_quotation_for_anchor(
            session, imp_a.document_id, CpRange(rev2.revision_id, rev2.text_sha256, ss, es)
        ).quotation_id
        commands.apply_code(session, q_split, code_sub)

        # Quotation on doc_b (shared by Norte & Sur -> multi-group overlap)
        rev_b = queries.current_revision_text(session, imp_b.document_id)
        sb = CodePoint(rev_b.text.index("Pasaje B"))
        eb = CodePoint(sb + len("Pasaje B citable."))
        q_b = commands.create_quotation_for_anchor(
            session, imp_b.document_id, CpRange(rev_b.revision_id, rev_b.text_sha256, sb, eb)
        ).quotation_id
        commands.apply_code(session, q_b, code_root)

        # Groups (Norte={doc_a, doc_b}, Sur={doc_b}) & Attribute (Sector) -> omitted in REFI D7
        group_norte = groups.create_document_group(session, "Norte")
        groups.set_group_members(
            session, group_norte, expected_members=(), members=(imp_a.document_id, imp_b.document_id)
        )
        group_sur = groups.create_document_group(session, "Sur")
        groups.set_group_members(session, group_sur, expected_members=(), members=(imp_b.document_id,))
        attr_sector = attributes.create_attribute(session, "Sector", AttributeType.TEXT)
        attributes.set_document_attributes(
            session, imp_a.document_id, expected_values={}, changes={attr_sector: "Educaci\u00f3n"}
        )

        # Two memos: one linked to doc, current quote, historical quote, code; one standalone project memo
        memo_linked = memos.create_memo(
            session,
            SENTINEL_MEMO_TITLE,
            f"Cuerpo anal\u00edtico {SENTINEL_MEMO_BODY}\nSegunda l\u00ednea.",
            initial_link=MemoTarget.document(imp_a.document_id),
        )
        memos.link_memo(session, memo_linked, MemoTarget.quotation(q_formula))
        memos.link_memo(session, memo_linked, MemoTarget.quotation(q_hist))
        memos.link_memo(session, memo_linked, MemoTarget.code(code_sub))
        memo_project = memos.create_memo(session, "Nota metodol\u00f3gica", "Observaci\u00f3n general del proyecto.")

        return Built(
            path=project_path,
            doc_a=imp_a.document_id,
            doc_b=imp_b.document_id,
            code_root=code_root,
            code_sub=code_sub,
            group_norte=group_norte,
            group_sur=group_sur,
            attr_sector=attr_sector,
            q_hist=q_hist,
            q_formula=q_formula,
            q_split=q_split,
            q_b=q_b,
            memo_linked=memo_linked,
            memo_project=memo_project,
        )
    finally:
        session.close()


def build_clean_project(folder: Path) -> Path:
    """Minimal clean project with zero REFI warnings/omissions (no groups, attributes, CRLF, non-NFC, or splits)."""
    project_path = folder / "a123_clean.aspicio"
    opened = ProjectSession.create(project_path, project_name="Proyecto Limpio", author_name="Autora")
    assert isinstance(opened, SessionOpened)
    session = opened.session
    try:
        src = folder / "limpio.txt"
        src.write_bytes(b"Texto NFC limpio sin saltos CRLF ni divisiones.\n")
        imp = commands.import_text_document(session, src, name="Limpio")
        code = commands.create_code(session, "Tema")
        q = commands.create_quotation(session, imp.document_id, 0, 10).quotation_id
        commands.apply_code(session, q, code)
        return project_path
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


def open_project(window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, path: Path) -> None:
    window.resize(1280, 720)
    window.show()
    prompts.open = path
    window.action_open.trigger()
    wait(lambda: window.idle and window._project_open)
    settle(qapp)


# --- 1. Dialog filters, privacy titles (P6), CHANGES membership & all 7 export entry points ------------------------


def test_export_filters_privacy_titles_and_entry_point_wiring(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    assert EXPORT_FILTERS == "Markdown (*.md);;CSV (*.csv);;Texto (*.txt);;Excel (*.xlsx)"
    assert TABULAR_EXPORT_FILTERS == "Excel (*.xlsx);;CSV (*.csv);;Markdown (*.md)"
    assert MEMO_EXPORT_FILTERS == "Markdown (*.md)"
    assert REFI_EXPORT_FILTERS == "Paquete REFI-QDA (*.qdpx)"

    # Export choice & single-format suffix helpers
    assert export_choice(
        "C:/out/kwic",
        TABULAR_EXPORT_FILTER_BY_FORMAT[ExportFormat.XLSX],
        allowed=TABULAR_EXPORT_FILTER_BY_FORMAT,
        default_format=ExportFormat.XLSX,
    ) == (Path("C:/out/kwic.xlsx"), ExportFormat.XLSX)
    assert export_choice(
        "C:/out/kwic.MD",
        TABULAR_EXPORT_FILTER_BY_FORMAT[ExportFormat.XLSX],
        allowed=TABULAR_EXPORT_FILTER_BY_FORMAT,
        default_format=ExportFormat.XLSX,
    ) == (Path("C:/out/kwic.MD"), ExportFormat.MARKDOWN)
    assert export_choice("C:/out/citas", EXPORT_FILTER_BY_FORMAT[ExportFormat.XLSX]) == (
        Path("C:/out/citas.xlsx"),
        ExportFormat.XLSX,
    )
    assert single_format_export_path("C:/out/proyecto", ".qdpx") == Path("C:/out/proyecto.qdpx")
    assert single_format_export_path("C:/out/proyecto.QDPX", ".qdpx") == Path("C:/out/proyecto.QDPX")
    assert single_format_export_path("C:/out/memo.v2", ".md") == Path("C:/out/memo.v2.md")

    # Privacy awareness (PRIVACY_SECURITY.md P6) in every save dialog title
    for title in (
        messages.EXPORT_DIALOG_TITLE,
        messages.RETRIEVAL_EXPORT_DIALOG_TITLE,
        messages.CODEBOOK_DIALOG_TITLE,
        messages.MEMO_EXPORT_DIALOG_TITLE_SINGLE,
        messages.MEMO_EXPORT_DIALOG_TITLE_ALL,
        messages.SEARCH_EXPORT_DIALOG_TITLE,
        messages.COMPARISON_EXPORT_DIALOG_TITLE,
        messages.REFI_EXPORT_DIALOG_TITLE,
    ):
        assert "el archivo contendr\u00e1" in title.lower(), title

    # All 4 new export requests belong to exclusive CHANGES
    for cls in (ExportMemos, ExportSearchResults, ExportComparison, ExportRefiQda):
        assert cls in CHANGES

    # Exportar menu button on memos_bar; action_export_retrieval NEVER on a QToolBar or in export_menu
    assert window.export_menu_button.parentWidget() is window.memos_menu_button.parentWidget()
    assert window.action_export_refi_qda in window.export_menu.actions()
    assert window.action_export in window.export_menu.actions()
    assert window.action_export_codebook in window.export_menu.actions()
    assert window.action_export_all_memos in window.export_menu.actions()
    assert window.action_export_retrieval not in window.export_menu.actions()
    assert window.action_export_retrieval not in [a for bar in window.findChildren(QToolBar) for a in bar.actions()]
    retrieval_menu = window.retrieval_filter_button.menu()
    assert isinstance(retrieval_menu, QMenu)
    assert retrieval_menu.actions()[-1] is window.action_export_retrieval
    assert window.coded_quotations.actions()[-1] is window.action_export_retrieval

    # Panel menus & MainWindow menus wired cleanly
    assert window.action_export_memo in window.memos_menu.actions()
    assert window.action_export_all_memos in window.memos_menu.actions()
    assert window.action_export_search in window.search_menu.actions()
    assert window.action_export_comparison in window.comparison_menu.actions()

    # Zero project open -> every export control disabled
    assert not window.export_menu_button.isEnabled()
    assert not window.action_export_refi_qda.isEnabled()
    assert not window.action_export_memo.isEnabled()
    assert not window.action_export_all_memos.isEnabled()
    assert not window.action_export_search.isEnabled()
    assert not window.action_export_comparison.isEnabled()
    assert not window.memos_panel.export_button.isEnabled()
    assert not window.search_panel.export_button.isEnabled()
    assert not window.comparison_panel.export_button.isEnabled()


def test_all_seven_export_flows_and_privacy_sentinels(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build_rich_project(tmp_path)
    open_project(window, prompts, qapp, wait, built.path)
    out = tmp_path / "salidas"
    out.mkdir()

    observed_banners: list[str] = []

    # 1) Coded quotations XLSX (with formula protection D9 notice)
    q_xlsx = out / "citas.xlsx"
    prompts.exports.append((q_xlsx, ExportFormat.XLSX))
    window.action_export.trigger()
    wait(lambda: window.idle)
    assert q_xlsx.is_file()
    assert "(XLSX)" in window.banner.text()
    assert "celdas_protegidas" in window.banner.text()
    assert "ap\u00f3strofo" not in window.banner.text()  # XLSX uses quotePrefix, not CSV apostrophe!
    observed_banners.append(window.banner.text())

    # 2) Retrieval XLSX
    assert window.codes.select_code(built.code_root)
    wait(lambda: window.idle and window._retrieval_shown is not None)
    r_xlsx = out / "recuperacion.xlsx"
    prompts.retrieval_exports.append((r_xlsx, ExportFormat.XLSX))
    window.action_export_retrieval.trigger()
    wait(lambda: window.idle)
    assert r_xlsx.is_file()
    assert "(XLSX)" in window.banner.text()
    observed_banners.append(window.banner.text())

    # 3) Codebook XLSX
    cb_xlsx = out / "libro.xlsx"
    prompts.codebook_exports.append((cb_xlsx, ExportFormat.XLSX))
    window.action_export_codebook.trigger()
    wait(lambda: window.idle)
    assert cb_xlsx.is_file()
    assert "(XLSX)" in window.banner.text()
    observed_banners.append(window.banner.text())

    # 4) Memo Markdown (single + all) with verified linked evidence
    window.show_memos_tab()
    wait(lambda: window.idle and window.memos_panel.memo_list.count() == 2)
    assert not window.memos_panel.action_export_memo.isEnabled()  # none selected yet
    assert window.memos_panel.action_export_all_memos.isEnabled()

    all_memos_md = out / "todos_memos.md"
    prompts.memo_exports.append(all_memos_md)
    window.memos_panel.action_export_all_memos.trigger()
    wait(lambda: window.idle)
    assert all_memos_md.is_file()
    all_md_text = all_memos_md.read_text(encoding="utf-8")
    assert md_inline(SENTINEL_MEMO_TITLE) in all_md_text
    assert SENTINEL_MEMO_BODY in all_md_text
    assert "Revisi\u00f3n anterior" in all_md_text
    assert "Nota metodol\u00f3gica" in all_md_text
    assert "2 memos" in window.banner.text()
    observed_banners.append(window.banner.text())

    # Select linked memo -> single memo export enabled
    window.memos_panel.memo_list.setCurrentRow(
        next(
            r
            for r in range(window.memos_panel.memo_list.count())
            if window.memos_panel.memo_list.item(r).data(Qt.ItemDataRole.UserRole) == built.memo_linked
        )
    )
    wait(lambda: window.idle and window.memos_panel.mode == "loaded")
    assert window.memos_panel.action_export_memo.isEnabled()
    assert window.action_export_memo.isEnabled()

    single_memo_md = out / "un_memo.md"
    prompts.memo_exports.append(single_memo_md)
    window.memos_panel.action_export_memo.trigger()
    wait(lambda: window.idle)
    assert single_memo_md.is_file()
    single_md_text = single_memo_md.read_text(encoding="utf-8")
    assert md_inline(SENTINEL_MEMO_TITLE) in single_md_text
    assert "Nota metodol\u00f3gica" not in single_md_text
    assert "1 memo" in window.banner.text()
    observed_banners.append(window.banner.text())

    # 5) KWIC Search export (XLSX, CSV, MD)
    window.show_search_tab()
    assert not window.search_panel.export_button.isEnabled()
    assert not window.action_export_search.isEnabled()
    window.search_panel.query_edit.setText(SENTINEL_QUERY)
    window.search_panel.search_button.click()
    wait(lambda: window.idle and window.search_panel.results_table.rowCount() == 2)
    assert window.search_panel.export_button.isEnabled()
    assert window.action_export_search.isEnabled()

    for fmt in (ExportFormat.XLSX, ExportFormat.CSV, ExportFormat.MARKDOWN):
        target = out / f"kwic.{fmt.value}"
        prompts.search_exports.append((target, fmt))
        window.search_panel.export_button.click()
        wait(lambda: window.idle)
        assert target.is_file()
        assert "2 coincidencias" in window.banner.text()
        observed_banners.append(window.banner.text())

    # Empty search disables export
    window.search_panel.query_edit.setText("NO_EXISTE_EN_EL_CORPUS_XYZ")
    window.search_panel.search_button.click()
    wait(lambda: window.idle and window._search_results is not None and window._search_results.total_hits == 0)
    assert not window.search_panel.export_button.isEnabled()
    assert not window.action_export_search.isEnabled()

    # 6) Comparative retrieval export (XLSX, CSV, MD) with overlap notice
    window.show_comparison_tab()
    assert not window.comparison_panel.export_button.isEnabled()
    assert not window.action_export_comparison.isEnabled()
    q_comp = ComparativeQuery(built.code_root, True, GroupComparison((built.group_norte, built.group_sur)))
    prompts.comparison_choices.append(q_comp)
    window.action_configure_comparison.trigger()
    wait(lambda: window.idle and len(window.comparison_panel.slice_cards) == 2)
    assert window.comparison_panel.export_button.isEnabled()
    assert window.action_export_comparison.isEnabled()

    for fmt in (ExportFormat.XLSX, ExportFormat.CSV, ExportFormat.MARKDOWN):
        target = out / f"comp.{fmt.value}"
        prompts.comparative_exports.append((target, fmt))
        window.comparison_panel.export_button.click()
        wait(lambda: window.idle)
        assert target.is_file()
        assert "Solapamiento entre grupos: 1 documento" in window.banner.text()
        observed_banners.append(window.banner.text())

    # 7) REFI-QDA .qdpx export (rich project with warnings/omissions -> report recorded)
    qdpx_path = out / "paquete.qdpx"
    prompts.refi_exports.append(qdpx_path)
    window.action_export_refi_qda.trigger()
    wait(lambda: window.idle)
    assert qdpx_path.is_file()
    with zipfile.ZipFile(qdpx_path, "r") as zf:
        assert "project.qde" in zf.namelist()
    assert window.banner_kind == "warning"
    assert len(prompts.refi_reports_shown) == 1
    report_title, report_text, report_summary = prompts.refi_reports_shown[0]
    assert report_title == messages.REFI_REPORT_TITLE
    assert isinstance(report_summary, RefiExportSummary)
    observed_banners.append(window.banner.text())

    # Strict privacy check: zero corpus text, query strings, names, or paths anywhere in banners, status, logs, report
    combined_ui = "\n".join(
        [
            *observed_banners,
            window.status_label.text(),
            window.busy_indicator.text(),
            report_text,
            "\n".join(f"{rid}:{rtype}:{state}" for rid, rtype, state in window.request_log),
        ]
    )
    for sentinel in (
        SENTINEL_DOC,
        SENTINEL_QUOTE,
        SENTINEL_QUERY,
        SENTINEL_MEMO_TITLE,
        SENTINEL_MEMO_BODY,
        SENTINEL_CODE,
        str(out),
        str(tmp_path),
    ):
        assert sentinel not in combined_ui, f"Privacy leak: {sentinel!r}"


# --- 2. Unsaved-memo guard (Guardar / Descartar / Cancelar / Save failure) & NothingToExportMemos -------------------


def test_memo_export_unsaved_guard_and_empty_project(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    # Empty project -> NothingToExportMemos writes nothing
    clean_dir = tmp_path / "clean"
    clean_dir.mkdir()
    clean_path = build_clean_project(clean_dir)
    open_project(window, prompts, qapp, wait, clean_path)
    empty_md = tmp_path / "sin_memos.md"
    prompts.memo_exports.append(empty_md)
    window.action_export_all_memos.trigger()
    wait(lambda: window.idle)
    assert window.banner.text() == messages.MEMO_EXPORT_NOTHING
    assert not empty_md.exists()

    # Open rich project with memos
    window.action_close.trigger()
    wait(lambda: window.idle and not window._project_open)
    rich_dir = tmp_path / "rich"
    rich_dir.mkdir()
    built = build_rich_project(rich_dir)
    open_project(window, prompts, qapp, wait, built.path)
    window.show_memos_tab()
    wait(lambda: window.idle and window.memos_panel.memo_list.count() == 2)

    # Load linked memo and make unsaved edit
    row = next(
        r
        for r in range(window.memos_panel.memo_list.count())
        if window.memos_panel.memo_list.item(r).data(Qt.ItemDataRole.UserRole) == built.memo_linked
    )
    window.memos_panel.memo_list.setCurrentRow(row)
    wait(lambda: window.idle and window.memos_panel.mode == "loaded")
    window.memos_panel.body_edit.setPlainText("Texto editado sin guardar A12.3")
    assert window.memos_panel.is_dirty()

    # 1) Cancelar -> aborts without asking destination, keeps typed text intact
    prompts.unsaved_memo_choices.append("cancel")
    asked_before = len(prompts.memo_export_asked)
    window.export_current_memo()
    assert len(prompts.memo_export_asked) == asked_before
    assert window.memos_panel.body_text() == "Texto editado sin guardar A12.3"

    # 2) Guardar with invalid blank title -> aborts cleanly without asking destination
    original_title = window.memos_panel.title_text()
    window.memos_panel.title_edit.setText("   ")
    prompts.unsaved_memo_choices.append("save")
    window.export_current_memo()
    wait(lambda: window.idle)
    assert len(prompts.memo_export_asked) == asked_before
    assert window.banner_kind == "refusal"

    # Restore valid title, keep edited body -> 3) Descartar exports committed original body
    window.memos_panel.title_edit.setText(original_title)
    window.memos_panel.body_edit.setPlainText("Borrador descartado")
    discarded_md = tmp_path / "descartado.md"
    prompts.unsaved_memo_choices.append("discard")
    prompts.memo_exports.append(discarded_md)
    window.export_current_memo()
    wait(lambda: window.idle)
    assert discarded_md.is_file()
    content_discarded = discarded_md.read_text(encoding="utf-8")
    assert SENTINEL_MEMO_BODY in content_discarded
    assert "Borrador descartado" not in content_discarded
    assert not window.memos_panel.is_dirty()

    # 4) Guardar -> commits edit first, then exports updated body
    window.memos_panel.body_edit.setPlainText("Cuerpo guardado antes de exportar")
    assert window.memos_panel.is_dirty()
    saved_md = tmp_path / "guardado.md"
    prompts.unsaved_memo_choices.append("save")
    prompts.memo_exports.append(saved_md)
    window.export_current_memo()
    wait(lambda: window.idle and saved_md.is_file())
    assert "Cuerpo guardado antes de exportar" in saved_md.read_text(encoding="utf-8")
    assert not window.memos_panel.is_dirty()


# --- 3. Post-dialog staleness & search_changed / comparison_changed refresh -----------------------------------------


def test_search_and_comparison_post_dialog_staleness_and_worker_changed_refresh(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    built = build_rich_project(tmp_path)
    open_project(window, prompts, qapp, wait, built.path)
    out = tmp_path / "stale"
    out.mkdir()

    # --- Search post-dialog staleness (cleared while modal dialog is open) ---
    window.show_search_tab()
    window.search_panel.query_edit.setText(SENTINEL_QUERY)
    window.search_panel.search_button.click()
    wait(lambda: window.idle and window._search_shown is not None)
    superseded_search = out / "search_superseded.csv"
    prompts.search_exports.append((superseded_search, ExportFormat.CSV))
    prompts.search_destination_hook = window.clear_search
    window.export_search_results()
    prompts.search_destination_hook = None
    wait(lambda: window.idle)
    assert window.banner.text() == messages.SEARCH_EXPORT_SUPERSEDED
    assert not superseded_search.exists()

    # --- Search worker search_changed refusal -> refreshes cleanly and writes nothing ---
    window.search_panel.query_edit.setText(SENTINEL_QUERY)
    window.search_panel.search_button.click()
    wait(lambda: window.idle and window._search_shown is not None)
    real_shown = window._search_shown
    assert real_shown is not None
    window._search_shown = dataclasses.replace(real_shown, total_hits=real_shown.total_hits + 99)
    stale_search = out / "search_stale.csv"
    prompts.search_exports.append((stale_search, ExportFormat.CSV))
    window.export_search_results()
    wait(lambda: window.idle and window._search_shown == real_shown)
    assert not stale_search.exists()
    assert window.banner_kind == "refusal"
    assert window.banner.text() == messages.SEARCH_EXPORT_CHANGED

    # --- Comparative post-dialog staleness (cleared while modal dialog is open) ---
    window.show_comparison_tab()
    q_comp = ComparativeQuery(built.code_root, True, GroupComparison((built.group_norte, built.group_sur)))
    prompts.comparison_choices.append(q_comp)
    window.action_configure_comparison.trigger()
    wait(lambda: window.idle and window._comparison_shown is not None)
    superseded_comp = out / "comp_superseded.csv"
    prompts.comparative_exports.append((superseded_comp, ExportFormat.CSV))
    prompts.comparative_destination_hook = window.clear_comparison
    window.export_comparison()
    prompts.comparative_destination_hook = None
    wait(lambda: window.idle)
    assert window.banner.text() == messages.COMPARISON_EXPORT_SUPERSEDED
    assert not superseded_comp.exists()

    # --- Comparative worker comparison_changed refusal -> refreshes cleanly and writes nothing ---
    prompts.comparison_choices.append(q_comp)
    window.action_configure_comparison.trigger()
    wait(lambda: window.idle and window._comparison_shown is not None)
    real_comp = window._comparison_shown
    assert real_comp is not None
    tampered_result = dataclasses.replace(
        real_comp.result,
        unfiltered_total_quotations=real_comp.result.unfiltered_total_quotations + 50,
    )
    window._comparison_result = tampered_result
    window._comparison_shown = dataclasses.replace(real_comp, result=tampered_result)
    stale_comp = out / "comp_stale.csv"
    prompts.comparative_exports.append((stale_comp, ExportFormat.CSV))
    window.export_comparison()
    wait(lambda: window.idle and window._comparison_shown == real_comp)
    assert not stale_comp.exists()
    assert window.banner_kind == "refusal"
    assert window.banner.text() == messages.COMPARISON_EXPORT_CHANGED


# --- 4. Honest XLSX truncation (D8), search-cap notice, and format-aware suffix refusals ----------------------------


def test_xlsx_truncation_search_cap_and_format_aware_suffix_errors(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    # Build project with one >32,767-char quotation so XLSX truncation (D8) triggers naturally
    project_path = tmp_path / "long_cell.aspicio"
    opened = ProjectSession.create(project_path, project_name="Largo", author_name="Autora")
    assert isinstance(opened, SessionOpened)
    with opened.session as session:
        src = tmp_path / "largo.txt"
        long_text = "A" * 33_000
        src.write_text(long_text, encoding="utf-8")
        imp = commands.import_text_document(session, src, name="Largo")
        code = commands.create_code(session, "Tema")
        q = commands.create_quotation(session, imp.document_id, 0, 33_000).quotation_id
        commands.apply_code(session, q, code)

    open_project(window, prompts, qapp, wait, project_path)
    trunc_xlsx = tmp_path / "truncado.xlsx"
    prompts.exports.append((trunc_xlsx, ExportFormat.XLSX))
    window.action_export.trigger()
    wait(lambda: window.idle)
    assert trunc_xlsx.is_file()
    assert window.banner_kind == "warning"
    assert "32 767" in window.banner.text()
    assert "celdas_truncadas" in window.banner.text()
    assert "Markdown" in window.banner.text() and "REFI-QDA" in window.banner.text()

    # Search hit-cap truncation banner formatter (D2/D8)
    cap_summary = SearchExportSummary(
        export_format=ExportFormat.XLSX,
        documents_searched=3,
        documents_with_hits=2,
        total_hits=65_000,
        exported_hits=50_000,
        truncated=True,
        filtered=True,
        protected_cells=4,
        size=1024,
        sha256="0" * 64,
        truncated_cells=2,
    )
    cap_msg = messages.search_export_completed_text(cap_summary)
    assert "50000 de 65000" in cap_msg
    assert "celdas_protegidas" in cap_msg
    assert "celdas_truncadas" in cap_msg
    assert messages.EXPORT_PRIVACY in cap_msg

    # Format-aware INVALID_FILE_NAME suffix refusals via worker
    bad_refi = tmp_path / "mal.zip"
    prompts.refi_exports.append(bad_refi)
    window.action_export_refi_qda.trigger()
    wait(lambda: window.idle)
    assert window.banner_kind == "refusal"
    assert ".qdpx" in window.banner.text()
    assert "(INVALID_FILE_NAME)" in window.banner.text()
    assert not bad_refi.exists()

    bad_memo = tmp_path / "mal.txt"
    prompts.memo_exports.append(bad_memo)
    window.action_export_all_memos.trigger()
    wait(lambda: window.idle)
    assert window.banner_kind == "refusal"
    assert ".md" in window.banner.text()
    assert "(INVALID_FILE_NAME)" in window.banner.text()
    assert not bad_memo.exists()


# --- 5. RefiExportReportDialog: clean skip, warnings content, Escape + A9.3c.3.2 focus, project-close dismissal ----


def test_refi_report_dialog_clean_vs_warnings_modal_focus_and_project_close_dismissal(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    # 1) Clean project: zero warnings -> NO RefiExportReportDialog opened
    clean_dir = tmp_path / "clean"
    clean_dir.mkdir()
    clean_path = build_clean_project(clean_dir)
    open_project(window, prompts, qapp, wait, clean_path)
    clean_qdpx = tmp_path / "limpio.qdpx"
    prompts.refi_exports.append(clean_qdpx)
    window.action_export_refi_qda.trigger()
    wait(lambda: window.idle)
    assert clean_qdpx.is_file()
    assert window.banner_kind == "info"
    assert prompts.refi_reports_shown == []

    window.action_close.trigger()
    wait(lambda: window.idle and not window._project_open)

    # 2) Rich project with warnings/omissions: auto-opens real modal RefiExportReportDialog
    rich_dir = tmp_path / "rich"
    rich_dir.mkdir()
    built = build_rich_project(rich_dir)
    open_project(window, prompts, qapp, wait, built.path)
    activate_window(window, qapp)

    # Put focus on documents list with NO document selected (A9.3c.3.2 invariant)
    window.documents.setCurrentRow(-1)
    window.documents.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp, 3)
    assert window.documents.currentRow() == -1

    dialog_checks: dict[str, Any] = {}

    def inspect_and_escape(dialog: RefiExportReportDialog) -> None:
        dialog_checks["tracked"] = window._refi_report_dialog is dialog
        dialog_checks["modal"] = dialog.isModal()
        dialog_checks["readonly"] = dialog.text.isReadOnly()
        dialog_checks["tab_changes_focus"] = dialog.text.tabChangesFocus()
        dialog_checks["no_splitters"] = not dialog.findChildren(QSplitter)
        dialog_checks["body"] = dialog.text.toPlainText()
        dialog_checks["close_label"] = dialog.close_button.text()
        QTest.keyClick(dialog, Qt.Key.Key_Escape)

    prompts.refi_report_step = inspect_and_escape
    rich_qdpx = tmp_path / "rico.qdpx"
    prompts.refi_exports.append(rich_qdpx)
    window.action_export_refi_qda.trigger()
    wait(lambda: window.idle and "body" in dialog_checks and window._refi_report_dialog is None)
    prompts.refi_report_step = None
    settle(qapp, 4)

    assert dialog_checks["tracked"] is True
    assert dialog_checks["modal"] is True
    assert dialog_checks["readonly"] is True
    assert dialog_checks["tab_changes_focus"] is True
    assert dialog_checks["no_splitters"] is True
    assert dialog_checks["close_label"] == messages.REFI_REPORT_CLOSE
    body = str(dialog_checks["body"])
    assert built.doc_a in body  # non-NFC document UUID reported
    assert built.q_split in body  # split-cluster quotation UUID reported
    assert "Grupos de documentos omitidos (Sets): 2" in body
    assert "Pertenencias a grupos omitidas: 3" in body
    assert "Atributos omitidos (Variables): 1" in body
    assert "Valores de atributos omitidos: 1" in body
    assert "Revisiones hist\u00f3ricas omitidas: 1" in body
    assert "Citas de revisiones hist\u00f3ricas omitidas: 1" in body
    assert "bytes originales difieren del texto can\u00f3nico" in body
    assert SENTINEL_DOC not in body and SENTINEL_QUOTE not in body and SENTINEL_MEMO_TITLE not in body

    # A9.3c.3.2: Escape restored focus cleanly to documents list WITHOUT selecting row 0!
    assert window.documents.currentRow() == -1
    assert window.focusWidget() is window.documents

    # 3) Clean dismissal on project close while RefiExportReportDialog is open
    dismissed_state: dict[str, Any] = {}

    def dismiss_via_project_close(dialog: RefiExportReportDialog) -> None:
        dismissed_state["was_tracked"] = window._refi_report_dialog is dialog
        window._project_closed(None)
        dismissed_state["dismissed_flag"] = dialog.dismissed
        dismissed_state["cleared_ref"] = window._refi_report_dialog is None

    prompts.refi_report_step = dismiss_via_project_close
    rich_qdpx_2 = tmp_path / "rico2.qdpx"
    prompts.refi_exports.append(rich_qdpx_2)
    window.action_export_refi_qda.trigger()
    wait(lambda: window.idle and "dismissed_flag" in dismissed_state)
    prompts.refi_report_step = None
    assert dismissed_state == {"was_tracked": True, "dismissed_flag": True, "cleared_ref": True}


# --- 6. REFI-QDA UnsupportedContent (D10) XML 1.0 disallowed char error formatting ----------------------------------


def test_refi_xml_disallowed_char_error_is_content_free_and_names_entity_field_codepoint(
    window: MainWindow,
    prompts: FakePrompts,
    qapp: QApplication,
    wait: Wait,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_path = tmp_path / "xml_bad.aspicio"
    opened = ProjectSession.create(project_path, project_name="XML", author_name="Autora")
    assert isinstance(opened, SessionOpened)
    with opened.session as session:
        # Memo body with XML 1.0 disallowed vertical tab U+000B + secret user sentinel
        memos.create_memo(session, "Titulo", f"Secreto {SENTINEL_MEMO_BODY}\x0b texto")

    open_project(window, prompts, qapp, wait, project_path)
    errors_seen: list[ErrorInfo] = []
    real_failed = window._refi_export_failed

    def spy_failed(err: ErrorInfo) -> None:
        errors_seen.append(err)
        real_failed(err)

    monkeypatch.setattr(window, "_refi_export_failed", spy_failed)
    bad_qdpx = tmp_path / "fallo.qdpx"
    prompts.refi_exports.append(bad_qdpx)
    window.action_export_refi_qda.trigger()
    wait(lambda: window.idle and len(errors_seen) == 1)

    assert not bad_qdpx.exists()
    err = errors_seen[0]
    assert err.code == "INVALID_TEXT_VALUE"
    assert err.reason == "xml_disallowed_char"
    assert err.entity == "memo"
    assert err.field == "body"
    assert err.codepoint == 0x000B

    assert window.banner_kind == "refusal"
    banner = window.banner.text()
    assert "U+000B" in banner
    assert "\u00abtexto\u00bb" in banner
    assert "\u00abmemo\u00bb" in banner
    assert "(INVALID_TEXT_VALUE)" in banner
    assert SENTINEL_MEMO_BODY not in banner
    assert SENTINEL_MEMO_BODY not in repr(err)


# --- 7. Structural, geometry (<= 479x545 across all 5 tabs), BUSY width, shortcuts & tab order ----------------------


@pytest.mark.parametrize("size", SIZES)
def test_geometry_479x545_splitters_toolbars_busy_widths_and_tab_order(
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

    # Structural invariants: 5 non-closable central tabs, 2 splitters, 4 toolbars (zero new toolbars/breaks)
    assert isinstance(window.center_tabs, QTabWidget)
    assert window.center_tabs.count() == 5
    assert not window.center_tabs.tabsClosable()
    central = window.centralWidget()
    assert central is not None
    assert len(central.findChildren(QSplitter)) == 2
    assert len(window.findChildren(QToolBar)) == 4
    for panel in (window.memos_panel, window.search_panel, window.comparison_panel):
        assert not panel.findChildren(QSplitter)
        assert not panel.findChildren(QToolBar)
        assert panel.minimumSizeHint().width() == 120
        assert panel.minimumSizeHint().height() == 120

    # Zero new global shortcuts added and zero shortcut collisions
    shortcuts = sorted(seq.toString() for action in window.actions() for seq in action.shortcuts() if seq.toString())
    assert shortcuts == ["Ctrl+F", "Ctrl+M", "Ctrl+Shift+F", "Ctrl+Shift+R"]

    # BUSY native pixel-width budget: EVERY new export BUSY string <= horizontalAdvance(BUSY["LoadCodeRetrieval"])
    metrics = QFontMetrics(window.busy_indicator.font())
    limit_px = metrics.horizontalAdvance(messages.BUSY["LoadCodeRetrieval"])
    for key in ("ExportMemos", "ExportSearchResults", "ExportComparison", "ExportRefiQda"):
        px = metrics.horizontalAdvance(messages.BUSY[key])
        assert px <= limit_px, f"BUSY[{key!r}] ({px}px) exceeds LoadCodeRetrieval limit ({limit_px}px)"
        if NATIVE:
            assert px <= 181, f"BUSY[{key!r}] ({px}px) exceeds 181px native budget"

    # Minimum geometry <= 479 x 545 across all 5 central tabs (before and after loading rich data)
    initial_hint = window.minimumSizeHint()
    for idx in (0, 1, 2, 3, 4, 0):
        window.center_tabs.setCurrentIndex(idx)
        settle(qapp, 2)
        hint = window.minimumSizeHint()
        assert hint == initial_hint, (idx, hint, initial_hint)
        if NATIVE:
            assert hint.width() <= 479, (idx, hint)
            assert hint.height() <= 545, (idx, hint)
        else:
            assert hint.height() <= 572, (idx, hint)

    # Open rich project and verify tab order includes all 3 new panel export buttons cleanly
    built = build_rich_project(tmp_path)
    open_project(window, prompts, qapp, wait, built.path)
    activate_window(window, qapp)

    # 1) MemosPanel tab order: memoNewButton -> memoExportButton -> memoList
    window.show_memos_tab()
    wait(lambda: window.idle and window.memos_panel.memo_list.count() == 2)
    window.memos_panel.new_button.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp, 2)
    QTest.keyClick(window.memos_panel.new_button, Qt.Key.Key_Tab)
    settle(qapp, 2)
    assert window.focusWidget() is window.memos_panel.export_button
    QTest.keyClick(window.memos_panel.export_button, Qt.Key.Key_Tab)
    settle(qapp, 2)
    assert window.focusWidget() is window.memos_panel.memo_list

    # 2) SearchPanel tab order includes searchExportButton after searchGoToButton with no focus loop
    window.show_search_tab()
    window.search_panel.query_edit.setText(SENTINEL_QUERY)
    window.search_panel.search_button.click()
    wait(lambda: window.idle and window.search_panel.results_table.rowCount() == 2)
    window.search_panel.go_to_button.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp, 2)
    QTest.keyClick(window.search_panel.go_to_button, Qt.Key.Key_Tab)
    settle(qapp, 2)
    assert window.focusWidget() is window.search_panel.export_button
    QTest.keyClick(window.search_panel.export_button, Qt.Key.Key_Tab)
    settle(qapp, 2)
    assert window.focusWidget() is not window.search_panel.export_button

    # 3) ComparisonPanel tab order: configure -> clear -> export -> layout_toggle
    q_comp = ComparativeQuery(built.code_root, True, GroupComparison((built.group_norte, built.group_sur)))
    prompts.comparison_choices.append(q_comp)
    window.action_configure_comparison.trigger()
    wait(lambda: window.idle and len(window.comparison_panel.slice_cards) == 2)
    window.comparison_panel.clear_button.setFocus(Qt.FocusReason.OtherFocusReason)
    settle(qapp, 2)
    QTest.keyClick(window.comparison_panel.clear_button, Qt.Key.Key_Tab)
    settle(qapp, 2)
    assert window.focusWidget() is window.comparison_panel.export_button
    QTest.keyClick(window.comparison_panel.export_button, Qt.Key.Key_Tab)
    settle(qapp, 2)
    assert window.focusWidget() is window.comparison_panel.layout_toggle_button
