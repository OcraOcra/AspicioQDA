"""Stage A14.2: Acerca de -> Licencias menu wiring, modal dialog, accessibility, focus restoration, and High-DPI fit.

Runs both offscreen (in ``tools/check.py``) and natively on Windows (``ASPICIOQDA_UI_TEST_PLATFORM=windows``).
Synthetic data only.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, QRect, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QLayout, QPlainTextEdit, QSplitter, QToolBar, QWidget
from tests.ui.conftest import FakePrompts

from aspicioqda.app import commands
from aspicioqda.app.session import ProjectSession, SessionOpened
from aspicioqda.ui import licenses_dialog, messages
from aspicioqda.ui.layout_utils import fit_dialog_to_screen
from aspicioqda.ui.licenses_dialog import LicensesDialog
from aspicioqda.ui.main_window import MainWindow

type Wait = Callable[[Callable[[], bool]], None]

NATIVE = os.environ.get("ASPICIOQDA_UI_TEST_PLATFORM", "offscreen") == "windows"


def _settle(qapp: QApplication, rounds: int = 4) -> None:
    for _ in range(rounds):
        qapp.processEvents()


def _activate_window(window: MainWindow, qapp: QApplication) -> None:
    window.show()
    window.raise_()
    window.activateWindow()
    _settle(qapp, 6)


def _build_minimal_project(tmp_path: Path) -> Path:
    project_path = tmp_path / "a142_licencias.aspicio"
    doc_file = tmp_path / "nota.txt"
    doc_file.write_text("Texto sint\u00e9tico de prueba A14.2.\n", encoding="utf-8")
    opened = ProjectSession.create(project_path, project_name="Proyecto A14.2", author_name="Investigadora")
    assert isinstance(opened, SessionOpened)
    with opened.session as session:
        commands.import_text_document(session, doc_file)
    return project_path


def test_about_licenses_menu_wiring_and_geometry_invariants(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    window.resize(1280, 720)
    _activate_window(window, qapp)

    menu_bar = window.menuBar()
    assert len(menu_bar.actions()) == 6
    assert menu_bar.minimumSizeHint().width() <= 479
    if NATIVE:
        assert menu_bar.sizeHint().width() <= 479

    assert window.menu_about.parentWidget() is window.menu_file
    assert window.menu_about.menuAction() in window.menu_file.actions()
    assert window.menu_about.title() == messages.MENU_ABOUT
    assert window.action_licenses in window.menu_about.actions()
    assert window.action_licenses.text() == messages.ACTION_LICENSES
    assert window.action_licenses.isEnabled()

    assert window.center_tabs.count() == 5
    central = window.centralWidget()
    assert central is not None
    assert len(central.findChildren(QSplitter)) == 2
    assert len(window.findChildren(QToolBar)) == 4

    shortcuts = sorted(seq.toString() for action in window.actions() for seq in action.shortcuts() if seq.toString())
    assert shortcuts == ["Ctrl+F", "Ctrl+M", "Ctrl+Shift+F", "Ctrl+Shift+R"]

    initial_hint = window.minimumSizeHint()
    for idx in (0, 1, 2, 3, 4, 0):
        window.center_tabs.setCurrentIndex(idx)
        _settle(qapp, 2)
        hint = window.minimumSizeHint()
        assert hint == initial_hint
        if NATIVE:
            assert hint.width() <= 479 and hint.height() <= 495 and hint.height() <= 545

    prompts.open = _build_minimal_project(tmp_path)
    window.action_open.trigger()
    wait(lambda: window.idle and window._project_open and window.documents.count() == 1)
    assert window.action_licenses.isEnabled()


def test_licenses_dialog_content_bundled_files_frozen_lookup_and_fallback(
    window: MainWindow, qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    window.resize(1280, 720)
    _activate_window(window, qapp)

    captured: dict[str, object] = {}

    def inspect_and_close() -> None:
        dlg = window._licenses_dialog
        if dlg is None:
            dlg = window.findChild(LicensesDialog)
        assert dlg is not None
        captured["modal"] = dlg.isModal()
        captured["title"] = dlg.windowTitle()
        captured["accessible"] = dlg.accessibleName()
        captured["tab_count"] = dlg.tabs.count()
        captured["tabs_closable"] = dlg.tabs.tabsClosable()
        captured["summary"] = dlg.summary_view.toPlainText()
        captured["license"] = dlg.license_view.toPlainText()
        captured["notices"] = dlg.notices_view.toPlainText()
        captured["replacing"] = dlg.replacing_qt_view.toPlainText()
        QTest.keyClick(dlg, Qt.Key.Key_Escape)

    QTimer.singleShot(30, inspect_and_close)
    window.action_licenses.trigger()
    _settle(qapp, 4)

    assert window._licenses_dialog is None
    assert captured["modal"] is True
    assert captured["title"] == messages.LICENSES_DIALOG_TITLE
    assert captured["accessible"] == messages.LICENSES_DIALOG_TITLE
    assert captured["tab_count"] == 4
    assert captured["tabs_closable"] is False

    summary = str(captured["summary"])
    for expected in (
        "AspicioQDA",
        "0.1.0",
        "GPL-3.0-or-later",
        "2026 Marco Javier Artavia Pacheco",
        "https://github.com/OcraOcra/AspicioQDA",
        "PySide6-Essentials==6.12.0",
        "shiboken6==6.12.0",
        "LGPL-3.0-only",
        "regex==2026.9.29",
        "3.15.2",
        "3.53.4",
        "REFI-QDA 1.0",
        "Project.xsd",
        "N/A",
        "https://code.qt.io/cgit/pyside/pyside-setup.git/",
        "https://download.qt.io/official_releases/qt/6.12/6.12.0/",
    ):
        assert expected in summary, expected

    summary_lower = summary.lower()
    for forbidden_affiliation in ("ucr", "ciep", "universidad de costa rica", "lumivero", "atlas.ti"):
        assert forbidden_affiliation not in summary_lower, forbidden_affiliation

    license_text = str(captured["license"])
    assert "GNU GENERAL PUBLIC LICENSE" in license_text
    assert "Version 3, 29 June 2007" in license_text

    notices_text = str(captured["notices"])
    assert "Third-Party Notices and Distribution Compliance" in notices_text
    assert "PySide6-Essentials" in notices_text

    replacing_text = str(captured["replacing"])
    assert "LGPL-3.0" in replacing_text
    assert "6.12.0" in replacing_text

    # Frozen onedir lookup prefers Path(sys.executable).resolve().parent and sys._MEIPASS.
    bundle_dir = tmp_path / "AspicioQDA"
    internal_dir = bundle_dir / "_internal"
    bundle_dir.mkdir()
    internal_dir.mkdir()
    (bundle_dir / "LICENSE").write_text("FROZEN_ROOT_LICENSE", encoding="utf-8")
    (internal_dir / "CUSTOM_INTERNAL_NOTICE.txt").write_text("FROZEN_MEIPASS_NOTICE", encoding="utf-8")

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(bundle_dir / "AspicioQDA.exe"))
    monkeypatch.setattr(sys, "_MEIPASS", str(internal_dir), raising=False)

    assert licenses_dialog.load_notice_text("LICENSE", "FALLBACK") == "FROZEN_ROOT_LICENSE"
    assert licenses_dialog.load_notice_text("CUSTOM_INTERNAL_NOTICE.txt", "FALLBACK") == "FROZEN_MEIPASS_NOTICE"
    assert licenses_dialog.load_notice_text("__missing_notice__.md", "SAFE_FALLBACK") == "SAFE_FALLBACK"

    # Dialog still constructs cleanly using built-in fallbacks when bundled files are absent.
    monkeypatch.setattr(licenses_dialog, "locate_notice_file", lambda _name: None)
    fallback_dlg = LicensesDialog(None)
    try:
        assert "GPL-3.0-or-later" in fallback_dlg.license_view.toPlainText()
        assert "PySide6-Essentials==6.12.0" in fallback_dlg.notices_view.toPlainText()
        assert "Qt 6.12.0" in fallback_dlg.replacing_qt_view.toPlainText()
    finally:
        fallback_dlg.close()
        fallback_dlg.deleteLater()
        _settle(qapp, 2)


def test_licenses_dialog_accessibility_tab_walk_high_contrast_and_modal_focus_restoration(
    qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    dlg = LicensesDialog(None)
    try:
        # High-Contrast safety: zero setStyleSheet anywhere in dialog tree.
        assert dlg.styleSheet() == ""
        assert all(w.styleSheet() == "" for w in dlg.findChildren(QWidget))

        editors: tuple[QPlainTextEdit, ...] = (
            dlg.summary_view,
            dlg.license_view,
            dlg.notices_view,
            dlg.replacing_qt_view,
        )
        tab_checked: list[bool] = []

        def check_tabs_and_close() -> None:
            for idx, editor in enumerate(editors):
                dlg.tabs.setCurrentIndex(idx)
                _settle(qapp, 2)
                assert editor.isReadOnly()
                assert editor.tabChangesFocus()
                assert editor.accessibleName().strip()
                before_text = editor.toPlainText()
                editor.setFocus(Qt.FocusReason.TabFocusReason)
                _settle(qapp, 2)
                QTest.keyClick(editor, Qt.Key.Key_Tab)
                _settle(qapp, 2)
                tab_checked.append(dlg.focusWidget() is dlg.close_button and editor.toPlainText() == before_text)
            dlg.close_button.click()

        QTimer.singleShot(25, check_tabs_and_close)
        assert dlg.exec() == QDialog.DialogCode.Rejected
        assert tab_checked == [True, True, True, True]

        # Programmatic dismiss() closes a visible dialog cleanly.
        QTimer.singleShot(25, dlg.dismiss)
        assert dlg.exec() == QDialog.DialogCode.Rejected
        assert dlg.dismissed is True
    finally:
        dlg.deleteLater()
        _settle(qapp, 2)

    # Modal focus restoration & A9.3c.3.2 incidental-focus guard on MainWindow.
    project_path = _build_minimal_project(tmp_path)
    prompts = FakePrompts()
    window = MainWindow(prompts=prompts)
    try:
        window.resize(1280, 720)
        _activate_window(window, qapp)

        def esc_active_dialog() -> None:
            if window._licenses_dialog is not None:
                QTest.keyClick(window._licenses_dialog, Qt.Key.Key_Escape)

        # 1) Closed project: restores focus to codes.
        window.codes.setFocus(Qt.FocusReason.OtherFocusReason)
        _settle(qapp, 2)
        assert window.focusWidget() is window.codes
        QTimer.singleShot(25, esc_active_dialog)
        window.open_licenses_dialog()
        _settle(qapp, 2)
        assert window.focusWidget() is window.codes

        # 2) Open project with NO current document: A9.3c.3.2 leaves row -1 unselected.
        prompts.open = project_path
        window.action_open.trigger()
        wait(lambda: window.idle and window._project_open and window.documents.count() == 1)
        assert window.documents.currentRow() == -1
        window.documents.setFocus(Qt.FocusReason.OtherFocusReason)
        _settle(qapp, 2)
        logs_before = len(window.request_log)
        QTimer.singleShot(25, esc_active_dialog)
        window.open_licenses_dialog()
        _settle(qapp, 2)
        assert window.focusWidget() is window.documents
        assert window.documents.currentRow() == -1
        assert window._document_request is None
        assert len(window.request_log) == logs_before

        # 3) Open project with loaded document: restores focus to text_view.
        window.documents.setCurrentRow(0)
        wait(lambda: window.idle and window._binding is not None)
        window.text_view.setFocus(Qt.FocusReason.OtherFocusReason)
        _settle(qapp, 2)
        QTimer.singleShot(25, esc_active_dialog)
        window.open_licenses_dialog()
        _settle(qapp, 2)
        assert window.focusWidget() is window.text_view
    finally:
        window.close()
        window.worker.wait(30000)
        window.deleteLater()
        _settle(qapp, 2)


def test_licenses_dialog_high_dpi_viewport_fit(qapp: QApplication, window: MainWindow) -> None:
    areas = [
        QRect(0, 0, 1920, 1080),
        QRect(0, 0, 1366, 768),
        QRect(0, 0, 1024, 576),
        QRect(0, 0, 960, 500),
        QRect(0, 0, 960, 470),
    ]
    for area in areas:
        dlg = LicensesDialog(window)
        try:
            size = fit_dialog_to_screen(dlg, dlg.size(), area=area)
            lay = dlg.layout()
            if lay is not None:
                lay.activate()
            for child_layout in dlg.findChildren(QLayout):
                child_layout.activate()
            _settle(qapp, 1)
            assert size.width() <= max(area.width(), dlg.minimumSizeHint().width()), area
            assert size.height() <= max(area.height(), dlg.minimumSizeHint().height()), area
            assert dlg.x() >= area.left() and dlg.y() >= area.top(), area
            btn_rect = QRect(dlg.close_button.mapTo(dlg, QPoint(0, 0)), dlg.close_button.size())
            assert dlg.rect().contains(btn_rect), (area, dlg.rect(), btn_rect)
        finally:
            dlg.close()
            dlg.deleteLater()
            _settle(qapp, 2)
