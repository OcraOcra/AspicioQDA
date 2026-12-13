"""Stage A13.3: High-DPI scaling (100%-200%), responsive dialogs, FontChange reactivity, and multi-scale checks.

Runs offscreen by default (in ``tools/check.py``) and natively on Windows (``ASPICIOQDA_UI_TEST_PLATFORM=windows``).
Synthetic data only.
"""

from __future__ import annotations

import gc
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QPoint, QRect, QSize
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPalette
from PySide6.QtWidgets import QApplication, QDialog, QLayout, QPushButton, QScrollArea, QWidget
from tests.ui.test_ui_a93c2a_context_preview import make_context

from aspicioqda.app.attributes import AttributeValueRow
from aspicioqda.app.comparative import ComparativeRetrieval, ComparativeSlice
from aspicioqda.app.document_filters import AttributeChoices, DocumentFilterOptions, GroupChoice, ValueChoice
from aspicioqda.app.memos import MemoSummary
from aspicioqda.app.queries import CodeNode, DocumentSummary, QuotationView
from aspicioqda.app.retrieval import CodeRetrieval, DocumentChoice, RetrievalFilterOptions
from aspicioqda.domain.attribute_values import AttributeType
from aspicioqda.domain.comparative import ComparativeQuery, ComparisonAxis, GroupComparison
from aspicioqda.domain.document_filter import EMPTY_FILTER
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
from aspicioqda.domain.offsets import CodePoint
from aspicioqda.domain.retrieval_filter import EMPTY_RETRIEVAL_FILTER
from aspicioqda.ui import app as app_entry
from aspicioqda.ui import messages, theme
from aspicioqda.ui.attribute_dialogs import AttributeFormDialog, DocumentAttributesDialog, ExactTextEdit
from aspicioqda.ui.code_tree import CodeEditDialog
from aspicioqda.ui.comparison_dialog import ComparisonDialog
from aspicioqda.ui.context_dialog import ContextDialog
from aspicioqda.ui.filter_dialog import DocumentFilterDialog, ElidedLabel, RetrievalFilterDialog
from aspicioqda.ui.group_dialogs import GroupFormDialog, GroupMembersDialog
from aspicioqda.ui.layout_utils import (
    FALLBACK_SCREEN_AREA,
    fit_dialog_to_screen,
    fit_window_to_screen,
    scaled_px,
    usable_screen_area,
)
from aspicioqda.ui.main_window import MainWindow, _RetrievalDetailsDialog
from aspicioqda.ui.memo_dialogs import MemoCreateDialog, MemoLinkDialog, QuotationCommentDialog, TargetMemosDialog
from aspicioqda.ui.refi_report_dialog import RefiExportReportDialog
from aspicioqda.ui.worker import MemoLinkOptions

REPO = Path(__file__).resolve().parents[2]
PROBE = Path(__file__).resolve().parent / "screen_probe_a133.py"
NATIVE = os.environ.get("ASPICIOQDA_UI_TEST_PLATFORM", "offscreen") == "windows"


def _settle(qapp: QApplication, rounds: int = 4) -> None:
    for _ in range(rounds):
        qapp.processEvents()


def _make_all_dialogs(parent: MainWindow | None) -> list[tuple[str, QDialog]]:
    doc_id = DocumentId(new_id())
    code_id = CodeId(new_id())
    code_sub = CodeId(new_id())
    grp_a = DocumentGroupId(new_id())
    grp_b = DocumentGroupId(new_id())
    attr_text = AttributeId(new_id())
    attr_num = AttributeId(new_id())
    attr_date = AttributeId(new_id())
    attr_bool = AttributeId(new_id())
    memo_id = MemoId(new_id())
    quote_id = QuotationId(new_id())
    rev_id = RevisionId(new_id())
    author_id = AuthorId(new_id())
    sha = "0" * 64

    codes = (
        CodeNode(code_id, None, "Tema principal", "#336699", True, 0),
        CodeNode(code_sub, code_id, "Subtema", "#993366", True, 1),
    )
    fopts = DocumentFilterOptions(
        2,
        (GroupChoice(grp_a, "Norte", 1), GroupChoice(grp_b, "Sur", 1)),
        (
            AttributeChoices(attr_text, "Sector", AttributeType.TEXT, (ValueChoice("Rural", 1),), 0),
            AttributeChoices(attr_num, "Edad", AttributeType.NUMBER, (ValueChoice("42", 1),), 0),
        ),
    )
    ropts = RetrievalFilterOptions((DocumentChoice(doc_id, "Doc A"),), fopts)
    q_view = QuotationView(
        quote_id, doc_id, rev_id, sha, CodePoint(0), CodePoint(10), "Texto de cita", "Nota", author_id
    )
    memo_sum = MemoSummary(memo_id, "Memo 1", "2026-12-01", author_id, "2026-12-01", author_id, 0, 0, 1)
    doc_sum = DocumentSummary(doc_id, "Doc A", rev_id, 1, "txt", 10)
    lopts = MemoLinkOptions((doc_sum,), codes, ((doc_id, "Doc A", q_view),))
    rows = (
        AttributeValueRow(attr_text, "Sector productivo", AttributeType.TEXT, "Desc", "Rural"),
        AttributeValueRow(attr_num, "Edad", AttributeType.NUMBER, "", "42"),
        AttributeValueRow(attr_date, "Fecha", AttributeType.DATE, "", "2026-12-01"),
        AttributeValueRow(attr_bool, "Activo", AttributeType.BOOLEAN, "", "true"),
    )

    return [
        ("AttributeFormDialog_new", AttributeFormDialog(parent, messages.ATTRIBUTE_FORM_NEW, "", "", None)),
        (
            "AttributeFormDialog_edit",
            AttributeFormDialog(parent, messages.ATTRIBUTE_FORM_EDIT, "Edad", "", AttributeType.NUMBER),
        ),
        ("DocumentAttributesDialog", DocumentAttributesDialog(parent, "Doc A", rows)),
        ("CodeEditDialog", CodeEditDialog(parent, "Tema principal", "Desc", "#336699")),
        ("ComparisonDialog", ComparisonDialog(parent, codes, fopts)),
        ("ContextDialog", ContextDialog(parent, make_context(), "Doc A", can_navigate=True)),
        ("DocumentFilterDialog", DocumentFilterDialog(parent, fopts, EMPTY_FILTER)),
        ("RetrievalFilterDialog", RetrievalFilterDialog(parent, ropts, EMPTY_RETRIEVAL_FILTER)),
        ("GroupFormDialog", GroupFormDialog(parent, messages.GROUP_FORM_NEW, "Norte", "")),
        ("GroupMembersDialog", GroupMembersDialog(parent, "Norte", ("Doc A", "Doc B"), frozenset({0}))),
        (
            "_RetrievalDetailsDialog",
            _RetrievalDetailsDialog(parent or QWidget(), messages.RETRIEVAL_DETAILS_TITLE, "OK"),
        ),
        ("QuotationCommentDialog", QuotationCommentDialog(parent, q_view)),
        ("MemoLinkDialog", MemoLinkDialog(parent, lopts, frozenset())),
        ("MemoCreateDialog", MemoCreateDialog(parent, "Doc A")),
        ("TargetMemosDialog", TargetMemosDialog(parent, "Doc A", (memo_sum,), (memo_sum,))),
        ("RefiExportReportDialog", RefiExportReportDialog(parent, messages.REFI_REPORT_TITLE, "Informe")),
    ]


# --- 1. layout_utils & viewport clamping across all 15 dialogs --------------------------------------------------------


def test_layout_utils_window_and_all_15_dialogs_across_viewports(qapp: QApplication, window: MainWindow) -> None:
    assert usable_screen_area(None).width() > 0
    custom_fallback = QRect(10, 20, 1111, 777)
    probe = QWidget()
    assert usable_screen_area(probe, fallback=custom_fallback).width() > 0
    probe.deleteLater()
    assert FALLBACK_SCREEN_AREA.getRect() == (0, 0, 1280, 720)

    fm = window.fontMetrics()
    assert scaled_px(fm, 0) == 0
    assert scaled_px(fm, 120, reference_line_spacing=fm.lineSpacing() + 4) == 120
    assert scaled_px(fm, 120, reference_line_spacing=max(4, fm.lineSpacing() // 2)) >= 200

    viewports = [
        QRect(0, 0, 1920, 1080),
        QRect(0, 0, 1536, 816),
        QRect(0, 0, 1280, 720),
        QRect(0, 0, 1366, 768),
        QRect(0, 0, 1024, 576),
        QRect(0, 0, 960, 500),
        QRect(0, 0, 960, 470),
        QRect(1920, 0, 960, 500),
    ]
    for area in viewports:
        sized = fit_window_to_screen(window, QSize(1200, 750), area=area)
        min_hint = window.minimumSizeHint()
        assert sized.width() <= max(area.width(), min_hint.width()), area
        assert sized.height() <= max(area.height(), min_hint.height()), area
        assert window.x() >= area.left() and window.y() >= area.top(), area

    dialog_areas = [
        QRect(0, 0, 1366, 768),
        QRect(0, 0, 1024, 576),
        QRect(0, 0, 960, 500),
        QRect(0, 0, 960, 470),
        QRect(1920, 0, 960, 500),
    ]
    for area in dialog_areas:
        dialogs = _make_all_dialogs(window)
        try:
            for name, dlg in dialogs:
                size = fit_dialog_to_screen(dlg, dlg.size(), area=area)
                lay = dlg.layout()
                if lay is not None:
                    lay.activate()
                for sa in dlg.findChildren(QScrollArea):
                    inner = sa.widget()
                    if inner is not None:
                        inner.resize(sa.size())
                for child_layout in dlg.findChildren(QLayout):
                    child_layout.activate()
                _settle(qapp, 1)
                assert size.width() <= max(area.width(), dlg.minimumSizeHint().width()), (name, area, size)
                assert size.height() <= max(area.height(), dlg.minimumSizeHint().height()), (name, area, size)
                assert dlg.x() >= area.left() and dlg.y() >= area.top(), (name, area, dlg.pos())
                visible_buttons = [b for b in dlg.findChildren(QPushButton) if b.isVisibleTo(dlg)]
                assert visible_buttons, name
                assert all(dlg.rect().contains(QRect(b.mapTo(dlg, QPoint(0, 0)), b.size())) for b in visible_buttons), (
                    name,
                    area,
                    dlg.rect(),
                )
                if isinstance(dlg, DocumentAttributesDialog):
                    assert all(140 <= lbl.width() <= 230 for lbl in dlg._title_labels)
        finally:
            for _name, dlg in dialogs:
                dlg.close()
                dlg.deleteLater()
            _settle(qapp, 2)

    # Unclosed temporary dialog collected by cyclic GC must never raise inside _ScreenFitFilter.eventFilter.
    temp_fopts = DocumentFilterOptions(0, (), ())
    temp_dlg: DocumentFilterDialog | None = DocumentFilterDialog(None, temp_fopts, EMPTY_FILTER)
    assert temp_dlg is not None
    temp_dlg = None
    gc.collect()
    _settle(qapp, 2)


# --- 2. Offscreen 7-viewport multi-screen probe across all 15 dialogs + MainWindow ------------------------------------


def test_offscreen_multi_viewport_probe_all_15_dialogs_and_main_window(tmp_path: Path) -> None:
    specs = [
        ("FHD100", 1920, 1080, 1.0),
        ("FHD125", 1536, 864, 1.25),
        ("FHD150", 1280, 720, 1.5),
        ("FHD200", 960, 500, 2.0),
        ("QHD200", 1280, 720, 2.0),
        ("HD100", 1366, 768, 1.0),
        ("XGA100", 1024, 576, 1.0),
    ]
    screens = [
        {
            "name": name,
            "x": idx * 2500,
            "y": 0,
            "width": width,
            "height": height,
            "logicalDpi": 96,
            "logicalBaseDpi": 96,
            "dpr": dpr,
        }
        for idx, (name, width, height, dpr) in enumerate(specs)
    ]
    (tmp_path / "screen.json").write_text(
        json.dumps({"windowFrameMargins": True, "screens": screens}),
        encoding="utf-8",
    )

    env = {k: v for k, v in os.environ.items() if not k.startswith(("QT_", "ASPICIOQDA_"))}
    done = subprocess.run(
        [sys.executable, "-I", str(PROBE), str(REPO), "offscreen:configfile=screen.json", "offscreen_matrix"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    lines = [line for line in done.stdout.splitlines() if line.startswith("REPORT ")]
    assert done.returncode == 0 and len(lines) == 1, (done.returncode, done.stdout[-2000:], done.stderr[-2000:])
    report: dict[str, Any] = json.loads(lines[0][len("REPORT ") :])

    assert report["platform"] == "offscreen"
    assert report["rounding_policy"] == "PassThrough"
    assert report["splitters"] == 2
    assert report["toolbars"] == 4
    assert report["menubar_menus"] == 6
    assert report["shortcuts"] == ["Ctrl+F", "Ctrl+M", "Ctrl+Shift+F", "Ctrl+Shift+R"]
    assert report["expand_button_text"] == ""
    assert report["max_busy_px"] <= report["busy_limit_px"]
    assert len(report["screens"]) == len(specs)

    for screen_rep in report["screens"]:
        assert screen_rep["window_inside_available"], screen_rep["name"]
        hints = screen_rep["tab_min_hints"]
        assert len(hints) == 5 and all(h == hints[0] for h in hints), screen_rep["name"]
        assert len(screen_rep["dialogs"]) == 16
        for dlg in screen_rep["dialogs"]:
            assert dlg["inside_available"], (screen_rep["name"], dlg)
            assert dlg["buttons_inside"], (screen_rep["name"], dlg)


# --- 3. Dynamic FontChange / StyleChange reactivity -------------------------------------------------------------------


def test_dynamic_font_change_reactivity_across_main_window_panels_and_dialogs(
    qapp: QApplication, window: MainWindow
) -> None:
    orig_app_font = QFont(qapp.font())
    orig_win_font = QFont(window.font())

    code_id = CodeId(new_id())
    doc_id = DocumentId(new_id())
    grp_a = DocumentGroupId(new_id())
    grp_b = DocumentGroupId(new_id())
    comp_query = ComparativeQuery(code_id, False, GroupComparison((grp_a, grp_b)))
    empty_ret = CodeRetrieval(code_id, "Tema", True, False, (), 0, 0, 0, 0, 0)
    comp_result = ComparativeRetrieval(
        query=comp_query,
        code_id=code_id,
        code_name="Tema",
        is_codable=True,
        include_subcodes=False,
        axis=ComparisonAxis.GROUPS,
        attribute_id=None,
        attribute_name=None,
        attribute_type=None,
        slices=(
            ComparativeSlice(0, grp_a, None, False, "Norte", 1, 0, empty_ret),
            ComparativeSlice(1, grp_b, None, False, "Sur", 1, 0, empty_ret),
        ),
        documents_total=2,
        unfiltered_total_quotations=0,
        union_distinct_quotations=0,
        sum_slice_quotations=0,
        overlapping_documents=0,
        overlapping_quotations=0,
        document_names=(DocumentChoice(doc_id, "Doc A"),),
    )

    window.resize(1200, 750)
    window.show()
    window._show("warning", "Aviso de prueba.")
    window.context_preview.show_context(make_context(), "Documento", can_navigate=True)
    window.comparison_panel.show_results(comp_result)
    window.comparison_panel.set_layout_mode("stacked")

    doc_attrs = DocumentAttributesDialog(
        window,
        "Doc A",
        (AttributeValueRow(AttributeId(new_id()), "Texto", AttributeType.TEXT, "", "abc"),),
    )
    q_view = QuotationView(
        QuotationId(new_id()),
        doc_id,
        RevisionId(new_id()),
        "0" * 64,
        CodePoint(0),
        CodePoint(5),
        "Texto",
        "Nota",
        AuthorId(new_id()),
    )
    comment_dlg = QuotationCommentDialog(window, q_view)
    elided = ElidedLabel("Texto largo para probar altura en cambios de fuente")
    doc_attrs.show()
    comment_dlg.show()
    elided.show()
    _settle(qapp, 4)

    try:
        exact_edit = doc_attrs.findChild(ExactTextEdit)
        assert exact_edit is not None
        cards_before = window.comparison_panel.slice_cards
        assert len(cards_before) == 2

        base_attr_hint = window.attribute_hint.height()
        base_doc_hint = window.doc_attribute_hint.height()
        base_heading = window._retrieval_heading_label.height()
        base_memos_btn = window.memos_menu_button.height()
        base_banner_icon = window.banner_icon.height()
        base_expand = window.context_preview.expand_button.height()
        base_search_col = window.search_panel.results_table.columnWidth(0)
        base_doc_col = window.doc_attribute_table.columnWidth(0)
        base_exact_h = exact_edit.height()
        base_snippet_max = comment_dlg.snippet_view.maximumHeight()
        base_elided_h = elided.height()

        base_pt = max(8.0, float(orig_win_font.pointSizeF() if orig_win_font.pointSizeF() > 0 else 9.0))
        for factor in (1.5, 2.0):
            scaled_font = QFont(orig_win_font)
            scaled_font.setPointSizeF(base_pt * factor)
            window.setFont(scaled_font)
            doc_attrs.setFont(scaled_font)
            comment_dlg.setFont(scaled_font)
            elided.setFont(scaled_font)
            _settle(qapp, 6)

            assert window.attribute_hint.height() >= window.attribute_hint.fontMetrics().height() + 4
            assert window.doc_attribute_hint.height() >= window.doc_attribute_hint.fontMetrics().height() + 4
            assert window.attribute_hint.height() > base_attr_hint
            assert window.doc_attribute_hint.height() > base_doc_hint

            assert (
                window._retrieval_heading_label.height()
                == window.retrieval_filter_summary.height()
                == window.retrieval_filter_button.height()
            )
            assert window._retrieval_heading_label.height() > base_heading

            ref_btn = window._memos_bar.widgetForAction(window.action_quotation_comment)
            assert ref_btn is not None
            for btn in (
                window.memos_menu_button,
                window.search_menu_button,
                window.comparison_menu_button,
                window.export_menu_button,
            ):
                assert btn.height() == ref_btn.sizeHint().height()
                assert btn.height() > base_memos_btn

            assert window.banner_icon.isVisible()
            assert window.banner_icon.height() == window.banner_icon.width()
            assert window.banner_icon.height() > base_banner_icon

            expand = window.context_preview.expand_button
            assert expand.text() == ""
            assert expand.width() == expand.height() == window.context_preview.go_button.sizeHint().height()
            assert expand.iconSize().width() <= expand.width() - 6
            assert expand.height() > base_expand
            assert (
                window.context_preview.body.minimumSizeHint().height()
                >= window.context_preview.body.fontMetrics().lineSpacing() + 8
            )

            assert window.search_panel.minimumSizeHint() == QSize(120, 120)
            assert window.search_panel.results_table.columnWidth(0) > base_search_col
            assert window.search_panel.results_table.columnWidth(2) == window.search_panel.results_table.columnWidth(0)
            assert window.doc_attribute_table.columnWidth(0) > base_doc_col

            assert window.comparison_panel.minimumSizeHint() == QSize(120, 120)
            for card in cards_before:
                assert card.minimumHeight() >= card.fontMetrics().lineSpacing() * 8

            assert exact_edit.height() > base_exact_h
            assert exact_edit.height() >= exact_edit.fontMetrics().lineSpacing() * 3 + 12
            assert comment_dlg.snippet_view.maximumHeight() > base_snippet_max
            assert elided.height() > base_elided_h
    finally:
        qapp.setFont(orig_app_font)
        window.setFont(orig_win_font)
        doc_attrs.close()
        doc_attrs.deleteLater()
        comment_dlg.close()
        comment_dlg.deleteLater()
        elided.close()
        elided.deleteLater()
        _settle(qapp, 3)


# --- 4. Multi-DPR swatch rendering & app.py entrypoint ----------------------------------------------------------------


def test_multi_dpr_code_swatch_and_app_entrypoint(qapp: QApplication, monkeypatch: pytest.MonkeyPatch) -> None:
    pal = QPalette()
    pal.setColor(QPalette.ColorRole.WindowText, QColor("#111111"))
    border_expected = pal.color(QPalette.ColorRole.WindowText)

    for dpr in (1.0, 1.25, 1.5, 2.0):
        for color in ("#000000", "#ffffff", "#2b7de9"):
            icon = theme.code_swatch(color, pal, dpr=dpr)
            pix1 = icon.pixmap(QSize(12, 12), 1.0)
            pix2 = icon.pixmap(QSize(12, 12), 2.0)
            assert not pix1.isNull() and not pix2.isNull()
            assert pix2.devicePixelRatio() == 2.0
            assert pix2.width() >= 24 and pix2.height() >= 24
            img = pix2.toImage()
            assert img.pixelColor(0, 0) == border_expected
            assert img.pixelColor(img.width() // 2, img.height() // 2) == QColor(color)

        none_icon = theme.code_swatch(None, pal, dpr=dpr)
        none_img = none_icon.pixmap(QSize(12, 12), 2.0).toImage()
        assert none_img.pixelColor(0, 0) == border_expected
        assert none_img.pixelColor(4, 4).alpha() == 0

    created: list[MainWindow] = []
    orig_show = MainWindow.show

    def spy_show(self: MainWindow) -> None:
        created.append(self)
        orig_show(self)

    monkeypatch.setattr(MainWindow, "show", spy_show)
    monkeypatch.setattr(qapp, "exec", lambda: 0)
    monkeypatch.setattr(
        QGuiApplication,
        "setHighDpiScaleFactorRoundingPolicy",
        lambda _policy: None,
    )

    rc = app_entry.main([])
    try:
        assert rc == 0
        assert len(created) == 1
        win = created[0]
        area = usable_screen_area(win)
        min_hint = win.minimumSizeHint()
        assert win.width() <= max(area.width(), min_hint.width())
        assert win.height() <= max(area.height(), min_hint.height())
    finally:
        for win in created:
            win.close()
            assert win.worker.isFinished()
            win.deleteLater()
        _settle(qapp, 3)


# --- 5. Native Windows multi-scale verification (100%-200% QT_SCALE_FACTOR) -------------------------------------------


@pytest.mark.skipif(not NATIVE, reason="native Windows only (ASPICIOQDA_UI_TEST_PLATFORM=windows)")
def test_native_windows_multi_scale_factors(tmp_path: Path) -> None:
    required_dialogs = {
        "DocumentAttributesDialog",
        "ComparisonDialog",
        "DocumentFilterDialog",
        "RetrievalFilterDialog",
        "ContextDialog",
        "RefiExportReportDialog",
    }
    base_env = {k: v for k, v in os.environ.items() if not k.startswith(("QT_", "ASPICIOQDA_"))}
    for scale in ("1", "1.25", "1.5", "2"):
        env = dict(base_env)
        env["QT_SCALE_FACTOR"] = scale
        done = subprocess.run(
            [sys.executable, "-I", str(PROBE), str(REPO), "windows", "native_scale"],
            cwd=tmp_path,
            env=env,
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
        lines = [line for line in done.stdout.splitlines() if line.startswith("REPORT ")]
        assert done.returncode == 0 and len(lines) == 1, (
            scale,
            done.returncode,
            done.stdout[-2000:],
            done.stderr[-2000:],
        )
        report: dict[str, Any] = json.loads(lines[0][len("REPORT ") :])
        assert report["platform"] == "windows"
        assert report["rounding_policy"] == "PassThrough"
        assert report["splitters"] == 2
        assert report["toolbars"] == 4
        assert report["menubar_menus"] == 6
        assert report["shortcuts"] == ["Ctrl+F", "Ctrl+M", "Ctrl+Shift+F", "Ctrl+Shift+R"]
        assert report["expand_button_text"] == ""
        assert report["busy_limit_px"] <= 181
        assert report["max_busy_px"] <= report["busy_limit_px"] <= 181

        screen_rep = report["screens"][0]
        for idx, hint in enumerate(screen_rep["tab_min_hints"]):
            assert hint[0] <= 479 and hint[1] <= 490 and hint[1] <= 545, (scale, idx, hint)

        if scale in ("1", "1.25", "1.5"):
            assert screen_rep["window_inside_available"], (scale, screen_rep)

        seen_names = {dlg["name"] for dlg in screen_rep["dialogs"]}
        assert seen_names == required_dialogs, (scale, seen_names)
        for dlg in screen_rep["dialogs"]:
            assert dlg["inside_available"], (scale, dlg)
            assert dlg["buttons_inside"], (scale, dlg)
