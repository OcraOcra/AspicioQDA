"""Tier A1: backup restoration menu wiring, selection dialog, confirmation, success and error flows.

Runs both offscreen (in ``tools/check.py``) and natively on Windows (``ASPICIOQDA_UI_TEST_PLATFORM=windows``).
Synthetic data only.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QRect, Qt, QTimer
from PySide6.QtGui import QFontMetrics
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QWidget
from tests.ui.conftest import FakePrompts

from aspicioqda.app.session import BackupSummary
from aspicioqda.storage.backup import BackupPurpose, BackupRecord, backup_folder_for
from aspicioqda.ui import messages
from aspicioqda.ui.backup_dialog import BackupSelectionDialog
from aspicioqda.ui.layout_utils import fit_dialog_to_screen
from aspicioqda.ui.main_window import MainWindow, QtPrompts
from aspicioqda.ui.worker import ErrorInfo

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


def _summary(
    file_name: str,
    *,
    restorable: bool = True,
    status: str = "recorded",
    created_at: str = "2026-12-15T10:20:30.123Z",
    purpose: str = "manual",
    size: int = 4096,
) -> BackupSummary:
    return BackupSummary(
        file_name=file_name,
        size=size,
        status=status,
        digest_checked=restorable,
        restorable=restorable,
        created_at=created_at,
        purpose=purpose,
        schema_version=3,
        verification="application" if restorable else "storage",
        application_check="passed" if restorable else "not_run",
        application_findings=0,
    )


def _backup_files(project_path: Path) -> list[str]:
    folder = backup_folder_for(project_path)
    return sorted(p.name for p in folder.iterdir() if p.name.endswith(".aqda-backup"))


def _open_with_two_documents(tmp_path: Path, prompts: FakePrompts, window: MainWindow, wait: Wait) -> tuple[Path, str]:
    project_path = tmp_path / "a1_respaldo.aspicio"
    prompts.new = (project_path, "Proyecto A1", "Investigadora")
    window.action_new.trigger()
    wait(lambda: window.idle and window._project_open and window.documents.count() == 0)
    first = tmp_path / "uno.txt"
    first.write_text("Documento uno.\n", encoding="utf-8")
    second = tmp_path / "dos.txt"
    second.write_text("Documento dos.\n", encoding="utf-8")
    prompts.imports = [first]
    window.action_import.trigger()
    wait(lambda: window.idle and window.documents.count() == 1)
    time.sleep(0.02)
    prompts.imports = [second]
    window.action_import.trigger()
    wait(lambda: window.idle and window.documents.count() == 2)
    backups = _backup_files(project_path)
    assert len(backups) >= 2
    # The newest import backup was taken just before importing the second document: it holds only "uno".
    return project_path, backups[-1]


def test_restore_backup_menu_wiring_geometry_and_shortcuts(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    window.resize(1280, 720)
    _activate_window(window, qapp)
    menu_bar = window.menuBar()
    assert len(menu_bar.actions()) == 6
    assert window.menu_file is not None
    assert window.action_restore_backup in window.menu_file.actions()
    assert window.action_restore_backup.text() == messages.ACTION_RESTORE_BACKUP
    assert not window.action_restore_backup.isEnabled()
    shortcuts = sorted(seq.toString() for action in window.actions() for seq in action.shortcuts() if seq.toString())
    assert shortcuts == ["Ctrl+F", "Ctrl+M", "Ctrl+Shift+F", "Ctrl+Shift+R"]
    metrics = QFontMetrics(window.busy_indicator.font())
    limit_px = metrics.horizontalAdvance(messages.BUSY["LoadCodeRetrieval"])
    for key in ("LoadBackups", "RestoreBackup"):
        assert metrics.horizontalAdvance(messages.BUSY[key]) <= limit_px, key
    initial_hint = window.minimumSizeHint()
    for index in (0, 1, 2, 3, 4, 0):
        window.center_tabs.setCurrentIndex(index)
        _settle(qapp, 2)
        hint = window.minimumSizeHint()
        assert hint == initial_hint
        if NATIVE:
            assert hint.width() <= 479 and hint.height() <= 545
    project_path = tmp_path / "a1_menu.aspicio"
    prompts.new = (project_path, "Proyecto A1", "Investigadora")
    window.action_new.trigger()
    wait(lambda: window.idle and window._project_open)
    assert window.action_restore_backup.isEnabled()
    assert all(w.styleSheet() == "" for w in window.findChildren(QWidget))


def test_backup_selection_dialog_lists_entries_and_requires_restorable_selection(qapp: QApplication) -> None:
    older = "20261215T100000000Z-manual-v3-aaaa1111.aqda-backup"
    newer = "20261215T110000000Z-import-v3-bbbb2222.aqda-backup"
    damaged = "20261215T120000000Z-import-v3-cccc3333.aqda-backup"
    backups = (
        _summary(older, size=1024),
        _summary(newer, created_at="2026-12-15T11:00:00.000Z", purpose="import", size=2048),
        _summary(
            damaged,
            restorable=False,
            status="modified",
            created_at="2026-12-15T12:00:00.000Z",
            purpose="import",
            size=3072,
        ),
    )
    dialog = BackupSelectionDialog(None, backups)
    try:
        assert dialog.windowTitle() == messages.RESTORE_DIALOG_TITLE
        assert dialog.accessibleName() == messages.RESTORE_DIALOG_TITLE
        assert dialog.isModal()
        assert dialog.styleSheet() == ""
        assert all(w.styleSheet() == "" for w in dialog.findChildren(QWidget))
        assert dialog.header_label.buddy() is dialog.list
        assert dialog.list.accessibleName() == messages.RESTORE_LIST_ACCESSIBLE
        assert dialog.accept_button.accessibleName() == messages.RESTORE_ACCEPT
        assert dialog.accept_button.isDefault()
        assert dialog.list.count() == 3
        # Newest first; the damaged entry is visible but disabled and not restorable.
        assert dialog.list.item(0).data(Qt.ItemDataRole.UserRole) == damaged
        assert dialog.list.item(1).data(Qt.ItemDataRole.UserRole) == newer
        assert dialog.list.item(2).data(Qt.ItemDataRole.UserRole) == older
        assert "no restaurable" in dialog.list.item(0).text()
        assert "verificada y restaurable" in dialog.list.item(1).text()
        assert not (dialog.list.item(0).flags() & Qt.ItemFlag.ItemIsEnabled)
        assert not (dialog.list.item(0).flags() & Qt.ItemFlag.ItemIsSelectable)
        assert not dialog.accept_button.isEnabled()
        assert not dialog.empty_label.isVisible()
        dialog.list.setCurrentRow(0)
        _settle(qapp, 1)
        assert dialog.selected_file_name() is None
        assert not dialog.accept_button.isEnabled()
        dialog.list.setCurrentRow(1)
        _settle(qapp, 1)
        assert dialog.selected_file_name() == newer
        assert dialog.accept_button.isEnabled()
        dialog.accept_button.click()
        assert dialog.result() == QDialog.DialogCode.Accepted
    finally:
        dialog.deleteLater()
        _settle(qapp, 2)

    # Real modal exec: select a restorable row and accept.
    dialog = BackupSelectionDialog(None, backups)
    try:

        def select_and_accept() -> None:
            dialog.list.setCurrentRow(1)
            _settle(qapp, 2)
            assert dialog.selected_file_name() == newer
            dialog.accept_button.click()

        QTimer.singleShot(25, select_and_accept)
        assert dialog.exec() == QDialog.DialogCode.Accepted
        assert dialog.selected_file_name() == newer
    finally:
        dialog.deleteLater()
        _settle(qapp, 2)

    # Empty or only non-restorable: clear message, no selection, cancel leaves the project untouched.
    dialog = BackupSelectionDialog(None, (_summary(damaged, restorable=False, status="unrecorded"),))
    try:
        assert dialog.empty_label.isVisible() or not dialog.isVisible()
        assert dialog.empty_label.text() == messages.RESTORE_EMPTY
        assert not dialog.accept_button.isEnabled()
        QTimer.singleShot(25, dialog.cancel_button.click)
        assert dialog.exec() == QDialog.DialogCode.Rejected
        assert dialog.selected_file_name() is None
    finally:
        dialog.deleteLater()
        _settle(qapp, 2)


def test_backup_dialog_fits_small_high_dpi_viewports(qapp: QApplication) -> None:
    backups = (
        _summary("20261215T100000000Z-manual-v3-aaaa1111.aqda-backup"),
        _summary("20261215T110000000Z-import-v3-bbbb2222.aqda-backup"),
    )
    for area in (QRect(0, 0, 1920, 1080), QRect(0, 0, 1024, 576), QRect(0, 0, 960, 500)):
        dlg = BackupSelectionDialog(None, backups)
        try:
            size = fit_dialog_to_screen(dlg, dlg.size(), area=area)
            assert size.width() <= max(area.width(), dlg.minimumSizeHint().width()), area
            assert size.height() <= max(area.height(), dlg.minimumSizeHint().height()), area
            assert dlg.x() >= area.left() and dlg.y() >= area.top(), area
        finally:
            dlg.close()
            dlg.deleteLater()
            _settle(qapp, 2)


def test_real_restore_confirmation_defaults_to_cancel_and_requires_explicit_accept(
    qapp: QApplication, window: MainWindow
) -> None:
    qt_prompts = QtPrompts()
    text = messages.restore_confirmation_text("20261215T100000000Z-manual-v3-aaaa1111.aqda-backup")
    seen: dict[str, object] = {}

    def escape_dialog() -> None:
        box = qapp.activeModalWidget()
        assert isinstance(box, QMessageBox)
        seen["title"] = box.windowTitle()
        seen["text"] = box.text()
        default = box.defaultButton()
        seen["default"] = default.text() if default is not None else None
        buttons = sorted(button.text() for button in box.buttons())
        seen["buttons"] = buttons
        QTest.keyClick(box, Qt.Key.Key_Escape)

    QTimer.singleShot(25, escape_dialog)
    assert qt_prompts.confirm_restore_backup(window, text) is False
    assert seen["title"] == messages.RESTORE_CONFIRM_TITLE
    assert "reemplazar" in str(seen["text"]).lower() and "no se puede deshacer" in str(seen["text"]).lower()
    assert seen["default"] == messages.RESTORE_CANCEL
    assert seen["buttons"] == sorted([messages.RESTORE_CONFIRM_ACCEPT, messages.RESTORE_CANCEL])

    def accept_dialog() -> None:
        box = qapp.activeModalWidget()
        assert isinstance(box, QMessageBox)
        for button in box.buttons():
            if button.text() == messages.RESTORE_CONFIRM_ACCEPT:
                button.click()
                return
        raise AssertionError("accept button not found")

    QTimer.singleShot(25, accept_dialog)
    assert qt_prompts.confirm_restore_backup(window, text) is True


def test_restore_cancel_and_success_flows_through_main_window(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    window.resize(1280, 720)
    _activate_window(window, qapp)
    project_path, backup_name = _open_with_two_documents(tmp_path, prompts, window, wait)
    assert window.documents.count() == 2
    backups_before = set(_backup_files(project_path))

    # Cancel at the explicit confirmation: nothing is submitted or changed.
    prompts.backup_choices = [backup_name]
    prompts.backup_confirmations = [False]
    window.action_restore_backup.trigger()
    wait(lambda: window.idle and not window._restore_flow_active)
    assert window.documents.count() == 2
    assert window.banner_kind == "info" and window.banner.text() == messages.RESTORE_CANCELLED
    assert prompts.backup_offered and any(
        e.file_name == backup_name and e.restorable for e in prompts.backup_offered[-1]
    )
    confirmation = prompts.backup_confirmations_shown[-1]
    assert backup_name in confirmation and "reemplazar" in confirmation.lower()
    assert not any(entry[1] == "RestoreBackup" for entry in window.request_log)
    assert window.action_restore_backup.isEnabled()

    # Confirm: the earlier backup is restored, the current state is preserved, and the window reloads.
    prompts.backup_choices = [backup_name]
    prompts.backup_confirmations = [True]
    window.action_restore_backup.trigger()
    wait(lambda: window.idle and not window._restore_flow_active and window.documents.count() == 1)
    assert window.documents.count() == 1
    assert window.documents.item(0).text() == "uno"
    assert window._project_open and window.action_restore_backup.isEnabled()
    assert window.banner_kind == "info"
    assert "Proyecto restaurado" in window.banner.text() and "restaurad" in window.banner.text()
    assert any(entry[1] == "RestoreBackup" and entry[2] == "completed" for entry in window.request_log)
    new_files = set(_backup_files(project_path)) - backups_before
    assert new_files

    # The preserved pre-restore backup is listed and restores the later state ("dos" returns).
    folder = backup_folder_for(project_path)
    preserved: list[BackupRecord] = []
    for manifest in folder.glob("*.json"):
        name = manifest.name[: -len(".json")]
        data = json.loads(manifest.read_text(encoding="ascii"))
        record = BackupRecord.from_manifest(manifest.read_bytes(), file_name=name)
        if record is not None and record.purpose is BackupPurpose.DESTRUCTIVE and data.get("purpose") == "destructive":
            preserved.append(record)
    assert preserved
    preserved_name = max(preserved, key=lambda record: record.created_at).file_name
    prompts.backup_choices = [preserved_name]
    prompts.backup_confirmations = [True]
    window.action_restore_backup.trigger()
    wait(lambda: window.idle and not window._restore_flow_active and window.documents.count() == 2)
    assert window.documents.count() == 2
    assert [window.documents.item(row).text() for row in range(2)] == ["uno", "dos"]


def test_restore_failure_with_closed_project_says_project_was_closed(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    window.resize(1280, 720)
    _activate_window(window, qapp)
    _open_with_two_documents(tmp_path, prompts, window, wait)
    window._restore_failed(ErrorInfo("refusal", "IO_FAILURE", "injected", project_closed=True))
    assert not window._project_open
    assert window.status_label.text() == "Sin proyecto abierto"
    assert window.banner_kind == "refusal"
    assert "qued\u00f3 cerrado" in window.banner.text()
    assert "el proyecto no cambi\u00f3" not in window.banner.text()


def test_corrupt_backup_is_marked_unrestorable_and_refused_without_changing_project(
    window: MainWindow, prompts: FakePrompts, qapp: QApplication, wait: Wait, tmp_path: Path
) -> None:
    window.resize(1280, 720)
    _activate_window(window, qapp)
    project_path, backup_name = _open_with_two_documents(tmp_path, prompts, window, wait)
    artifact = backup_folder_for(project_path) / backup_name
    original_bytes = artifact.read_bytes()
    artifact.write_bytes(original_bytes + b"danado")

    # Listing reflects the damaged entry as not restorable.
    prompts.backup_choices = [None]
    prompts.backup_confirmations = []
    window.action_restore_backup.trigger()
    wait(lambda: window.idle and not window._restore_flow_active)
    offered = prompts.backup_offered[-1]
    damaged_entry = next(entry for entry in offered if entry.file_name == backup_name)
    assert damaged_entry.restorable is False and damaged_entry.status == "modified"
    assert window.documents.count() == 2

    # A stale selection (valid at listing time, corrupted before restore) is still refused by the worker.
    artifact.write_bytes(original_bytes)

    def corrupt_after_listing() -> None:
        artifact.write_bytes(original_bytes + b"danado")
        prompts.backup_choose_hook = None

    prompts.backup_choose_hook = corrupt_after_listing
    prompts.backup_choices = [backup_name]
    prompts.backup_confirmations = [True]
    window.action_restore_backup.trigger()
    wait(lambda: window.idle and not window._restore_flow_active)
    assert window.documents.count() == 2
    assert window._project_open and window.action_restore_backup.isEnabled()
    assert window.banner_kind == "refusal"
    assert "(BACKUP_VERIFICATION_FAILED)" in window.banner.text()
    assert "no se restaur" in window.banner.text().lower()
    assert any(entry[1] == "RestoreBackup" and entry[2] == "failed" for entry in window.request_log)

    # The open session is still usable after the refused restore.
    third = tmp_path / "tres.txt"
    third.write_text("Documento tres.\n", encoding="utf-8")
    prompts.imports = [third]
    window.action_import.trigger()
    wait(lambda: window.idle and window.documents.count() == 3)
