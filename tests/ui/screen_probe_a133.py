"""Subprocess DPI and multi-screen geometry probe for Stage A13.3 (synthetic data only).

Not a pytest test module. Executed by ``tests/ui/test_ui_a133_high_dpi.py`` via:

    python -I screen_probe_a133.py <repo_root> <platform> <mode>

where ``<mode>`` is ``offscreen_matrix`` or ``native_scale``.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

REPO = Path(sys.argv[1]).resolve()
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
if str(REPO / "src") not in sys.path:
    sys.path.insert(0, str(REPO / "src"))

from PySide6.QtCore import QPoint, QRect, Qt  # noqa: E402
from PySide6.QtGui import QFontMetrics, QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QPushButton, QSplitter, QToolBar  # noqa: E402

from aspicioqda.app.attributes import AttributeValueRow  # noqa: E402
from aspicioqda.app.context import QuotationContext  # noqa: E402
from aspicioqda.app.document_filters import (  # noqa: E402
    AttributeChoices,
    DocumentFilterOptions,
    GroupChoice,
    ValueChoice,
)
from aspicioqda.app.memos import MemoSummary  # noqa: E402
from aspicioqda.app.queries import CodeNode, DocumentSummary, QuotationView  # noqa: E402
from aspicioqda.app.retrieval import DocumentChoice, RetrievalFilterOptions  # noqa: E402
from aspicioqda.domain.attribute_values import AttributeType  # noqa: E402
from aspicioqda.domain.document_filter import EMPTY_FILTER  # noqa: E402
from aspicioqda.domain.ids import (  # noqa: E402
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
from aspicioqda.domain.offsets import CodePoint, CpRange  # noqa: E402
from aspicioqda.domain.retrieval_filter import EMPTY_RETRIEVAL_FILTER  # noqa: E402
from aspicioqda.text.context import ContextSide, ContextWindow, SideStatus, SplitStatus  # noqa: E402
from aspicioqda.ui import app as app_entry  # noqa: E402
from aspicioqda.ui import messages  # noqa: E402
from aspicioqda.ui import worker as worker_module  # noqa: E402
from aspicioqda.ui.attribute_dialogs import AttributeFormDialog, DocumentAttributesDialog  # noqa: E402
from aspicioqda.ui.code_tree import CodeEditDialog  # noqa: E402
from aspicioqda.ui.comparison_dialog import ComparisonDialog  # noqa: E402
from aspicioqda.ui.context_dialog import ContextDialog  # noqa: E402
from aspicioqda.ui.filter_dialog import DocumentFilterDialog, RetrievalFilterDialog  # noqa: E402
from aspicioqda.ui.group_dialogs import GroupFormDialog, GroupMembersDialog  # noqa: E402
from aspicioqda.ui.layout_utils import fit_window_to_screen  # noqa: E402
from aspicioqda.ui.main_window import MainWindow, _RetrievalDetailsDialog  # noqa: E402
from aspicioqda.ui.memo_dialogs import (  # noqa: E402
    MemoCreateDialog,
    MemoLinkDialog,
    QuotationCommentDialog,
    TargetMemosDialog,
)
from aspicioqda.ui.refi_report_dialog import RefiExportReportDialog  # noqa: E402
from aspicioqda.ui.worker import MemoLinkOptions  # noqa: E402


def _rect(r: QRect) -> list[int]:
    return [r.x(), r.y(), r.width(), r.height()]


def _inside(inner: QRect, outer: QRect) -> bool:
    return (
        inner.left() >= outer.left()
        and inner.top() >= outer.top()
        and inner.right() <= outer.right()
        and inner.bottom() <= outer.bottom()
    )


def _settle(app: QApplication, rounds: int = 6) -> None:
    for _ in range(rounds):
        app.processEvents()


def _sample_context() -> QuotationContext:
    doc_id = DocumentId(new_id())
    rev_id = RevisionId(new_id())
    quote_id = QuotationId(new_id())
    sha = "0" * 64
    anchor = CpRange(rev_id, sha, CodePoint(16), CodePoint(26))
    before = ContextSide(SideStatus.AVAILABLE, CodePoint(0), "Contexto previo ")
    after = ContextSide(SideStatus.AVAILABLE, CodePoint(46), " contexto posterior.")
    win = ContextWindow(anchor, 160, 64, before, after, SplitStatus.NOT_SPLIT, SplitStatus.NOT_SPLIT, 0)
    return QuotationContext(quote_id, doc_id, rev_id, 1, True, anchor, "cita exacta", win)


def _build_dialogs(parent: MainWindow, *, include_all: bool) -> list[tuple[str, QDialog]]:
    doc_id = DocumentId(new_id())
    code_id = CodeId(new_id())
    code_id_2 = CodeId(new_id())
    group_id = DocumentGroupId(new_id())
    group_id_2 = DocumentGroupId(new_id())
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
        CodeNode(code_id_2, code_id, "Subtema", "#993366", True, 1),
    )
    filter_opts = DocumentFilterOptions(
        3,
        (GroupChoice(group_id, "Norte", 2), GroupChoice(group_id_2, "Sur", 1)),
        (
            AttributeChoices(attr_text, "Sector", AttributeType.TEXT, (ValueChoice("Rural", 2),), 1),
            AttributeChoices(attr_num, "Edad", AttributeType.NUMBER, (ValueChoice("42", 1),), 0),
        ),
    )
    ret_opts = RetrievalFilterOptions((DocumentChoice(doc_id, "Entrevista 1"),), filter_opts)
    q_view = QuotationView(
        quote_id, doc_id, rev_id, sha, CodePoint(0), CodePoint(12), "Texto de cita", "Nota", author_id
    )
    memo_sum = MemoSummary(memo_id, "Memo 1", "2026-12-01", author_id, "2026-12-01", author_id, 0, 0, 1)
    doc_sum = DocumentSummary(doc_id, "Entrevista 1", rev_id, 1, "txt", 12)
    link_opts = MemoLinkOptions((doc_sum,), codes, ((doc_id, "Entrevista 1", q_view),))
    rows = (
        AttributeValueRow(attr_text, "Sector productivo amplio", AttributeType.TEXT, "Desc", "Rural"),
        AttributeValueRow(attr_num, "Edad participante", AttributeType.NUMBER, "", "42"),
        AttributeValueRow(attr_date, "Fecha entrevista", AttributeType.DATE, "", "2026-12-01"),
        AttributeValueRow(attr_bool, "Consentimiento activo", AttributeType.BOOLEAN, "", "true"),
    )

    core: list[tuple[str, QDialog]] = [
        ("DocumentAttributesDialog", DocumentAttributesDialog(parent, "Entrevista 1", rows)),
        ("ComparisonDialog", ComparisonDialog(parent, codes, filter_opts)),
        ("DocumentFilterDialog", DocumentFilterDialog(parent, filter_opts, EMPTY_FILTER)),
        ("RetrievalFilterDialog", RetrievalFilterDialog(parent, ret_opts, EMPTY_RETRIEVAL_FILTER)),
        ("ContextDialog", ContextDialog(parent, _sample_context(), "Entrevista 1", can_navigate=True)),
        (
            "RefiExportReportDialog",
            RefiExportReportDialog(parent, messages.REFI_REPORT_TITLE, "Proyecto exportado: 1 documento."),
        ),
    ]
    if not include_all:
        return core

    extra: list[tuple[str, QDialog]] = [
        ("AttributeFormDialog_new", AttributeFormDialog(parent, messages.ATTRIBUTE_FORM_NEW, "", "", None)),
        (
            "AttributeFormDialog_edit",
            AttributeFormDialog(parent, messages.ATTRIBUTE_FORM_EDIT, "Edad", "", AttributeType.NUMBER),
        ),
        ("CodeEditDialog", CodeEditDialog(parent, "Tema principal", "Descripcion", "#336699")),
        ("GroupFormDialog", GroupFormDialog(parent, messages.GROUP_FORM_NEW, "Norte", "")),
        ("GroupMembersDialog", GroupMembersDialog(parent, "Norte", ("Entrevista 1", "Entrevista 2"), frozenset({0}))),
        ("_RetrievalDetailsDialog", _RetrievalDetailsDialog(parent, messages.RETRIEVAL_DETAILS_TITLE, "Resumen")),
        ("QuotationCommentDialog", QuotationCommentDialog(parent, q_view)),
        ("MemoLinkDialog", MemoLinkDialog(parent, link_opts, frozenset())),
        ("MemoCreateDialog", MemoCreateDialog(parent, "Entrevista 1")),
        ("TargetMemosDialog", TargetMemosDialog(parent, "Entrevista 1", (memo_sum,), (memo_sum,))),
    ]
    return [*core, *extra]


def _measure_dialog(dialog: QDialog, name: str, area: QRect, app: QApplication) -> dict[str, Any]:
    dialog.show()
    _settle(app, 6)
    frame = dialog.frameGeometry()
    visible_buttons = [btn for btn in dialog.findChildren(QPushButton) if btn.isVisibleTo(dialog)]
    buttons_inside = bool(visible_buttons) and all(
        dialog.rect().contains(QRect(btn.mapTo(dialog, QPoint(0, 0)), btn.size())) for btn in visible_buttons
    )
    info: dict[str, Any] = {
        "name": name,
        "frame": _rect(frame),
        "client": [dialog.width(), dialog.height()],
        "min_size": [dialog.minimumWidth(), dialog.minimumHeight()],
        "min_hint": [dialog.minimumSizeHint().width(), dialog.minimumSizeHint().height()],
        "inside_available": _inside(frame, area),
        "buttons_inside": buttons_inside,
        "button_count": len(visible_buttons),
    }
    if isinstance(dialog, DocumentAttributesDialog):
        info["title_widths"] = [lbl.width() for lbl in dialog._title_labels]
    dialog.reject()
    _settle(app, 2)
    dialog.deleteLater()
    return info


def main() -> int:
    platform = sys.argv[2]
    mode = sys.argv[3]
    os.environ["QT_QPA_PLATFORM"] = platform
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication([])
    rounding = QGuiApplication.highDpiScaleFactorRoundingPolicy()

    screens = app.screens() if mode == "offscreen_matrix" else [app.primaryScreen()]
    window = MainWindow()
    fit_window_to_screen(window, app_entry.PREFERRED_WINDOW_SIZE)
    window.show()
    _settle(app, 6)

    central = window.centralWidget()
    assert central is not None
    shortcuts = sorted(seq.toString() for action in window.actions() for seq in action.shortcuts() if seq.toString())
    metrics = QFontMetrics(window.busy_indicator.font())
    busy_limit_px = metrics.horizontalAdvance(messages.BUSY["LoadCodeRetrieval"])
    read_keys = [name for name, val in vars(worker_module).items() if name.startswith("Load") and isinstance(val, type)]
    all_busy_keys = [*read_keys, "ExportMemos", "ExportSearchResults", "ExportComparison", "ExportRefiQda"]
    max_busy_px = max(metrics.horizontalAdvance(messages.BUSY.get(key, messages.LOADING)) for key in all_busy_keys)

    report: dict[str, Any] = {
        "platform": app.platformName(),
        "rounding_policy": rounding.name,
        "splitters": len(central.findChildren(QSplitter)),
        "toolbars": len(window.findChildren(QToolBar)),
        "menubar_menus": len(window.menuBar().actions()),
        "shortcuts": shortcuts,
        "expand_button_text": window.context_preview.expand_button.text(),
        "busy_limit_px": busy_limit_px,
        "max_busy_px": max_busy_px,
        "screens": [],
    }

    window_handle = window.windowHandle()
    assert window_handle is not None
    include_all = mode == "offscreen_matrix"
    for index, screen in enumerate(screens):
        window_handle.setScreen(screen)
        area = screen.availableGeometry()
        window.move(area.topLeft())
        fit_window_to_screen(window, app_entry.PREFERRED_WINDOW_SIZE, area=area)
        _settle(app, 6)
        assert window.screen() is screen

        tab_min_hints: list[list[int]] = []
        for tab_idx in range(window.center_tabs.count()):
            window.center_tabs.setCurrentIndex(tab_idx)
            _settle(app, 2)
            mh = window.minimumSizeHint()
            tab_min_hints.append([mh.width(), mh.height()])
        window.center_tabs.setCurrentIndex(0)
        _settle(app, 2)

        win_frame = window.frameGeometry()
        dialogs_report: list[dict[str, Any]] = []
        for dlg_name, dlg in _build_dialogs(window, include_all=include_all):
            dialogs_report.append(_measure_dialog(dlg, dlg_name, area, app))

        report["screens"].append(
            {
                "index": index,
                "name": screen.name(),
                "geometry": _rect(screen.geometry()),
                "available": _rect(area),
                "dpr": screen.devicePixelRatio(),
                "dpi": screen.logicalDotsPerInch(),
                "tab_min_hints": tab_min_hints,
                "window_size": [window.width(), window.height()],
                "window_frame": _rect(win_frame),
                "window_inside_available": _inside(win_frame, area),
                "dialogs": dialogs_report,
            }
        )

    window.close()
    _settle(app, 4)
    print("REPORT " + json.dumps(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
