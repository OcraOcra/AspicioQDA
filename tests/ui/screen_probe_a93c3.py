"""Child process of the Stage A9.3c3 small-screen tests: it opens the expanded context window on each screen the
application sees and prints what it measured as one JSON line. Synthetic data only. Not a test module (pytest does not
collect it); ``test_ui_a93c3_geometry.py`` runs it.

    python -I screen_probe_a93c3.py <repository root> <platform> <project folder>

``<platform>`` is a Qt platform string for QT_QPA_PLATFORM, for example ``offscreen:configfile=screen.json`` (a
*relative* path: the string is split at colons, so a drive letter would break it) or ``windows``. The A9.3c2b2 helpers
build the synthetic project and drive the window; importing them imports ``tests.ui.conftest``, which sets
QT_QPA_PLATFORM itself, so the platform is set again after those imports and before the first QApplication.

For every screen the main window is moved onto that screen (``QWindow.setScreen``), so ``MainWindow.screen()`` and
therefore the dialog's ``availableGeometry()`` are that screen's, and the dialog's whole frame is compared with it.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

REPO = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "src"))

from PySide6.QtCore import QRect, Qt, QTimer  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from tests.ui.conftest import FakePrompts, wait_until  # noqa: E402
from tests.ui.test_ui_a93c2b2_live_context import Env, build  # noqa: E402

from aspicioqda.ui.context_dialog import ContextDialog  # noqa: E402
from aspicioqda.ui.main_window import MainWindow  # noqa: E402

KEYS = ("big", "a", "cjk")  # 5000 code points; a short one with a long document name; both sides UNAVAILABLE


def rect(r: QRect) -> list[int]:
    return [r.x(), r.y(), r.width(), r.height()]


def inside(inner: QRect, outer: QRect) -> bool:
    return (
        inner.left() >= outer.left()
        and inner.top() >= outer.top()
        and inner.right() <= outer.right()
        and inner.bottom() <= outer.bottom()
    )


def measure(window: MainWindow, env: Env, screen_index: int, area: QRect, key: str) -> dict[str, Any]:
    seen: dict[str, Any] = {"screen": screen_index, "key": key}

    def interact(dialog: ContextDialog) -> None:
        frame = dialog.frameGeometry()
        body = dialog.reader.body
        seen["frame"] = rect(frame)
        seen["on_the_screen"] = dialog.screen() is window.screen()
        seen["inside_available"] = inside(frame, area)
        seen["min_size"] = [dialog.minimumSize().width(), dialog.minimumSize().height()]
        seen["viewport"] = [body.viewport().width(), body.viewport().height()]
        seen["lines"] = body.viewport().height() // body.fontMetrics().lineSpacing()
        seen["hbar_visible"] = body.horizontalScrollBar().isVisible()
        seen["vbar_max"] = body.verticalScrollBar().maximum()
        visible = [b for b in (dialog.close_button, dialog.go_button) if b.isVisibleTo(dialog)]
        seen["buttons_inside"] = all(dialog.rect().contains(b.geometry()) for b in visible)
        labels = (dialog.title_label, dialog.range_label, dialog.notes_label)
        seen["labels_inside"] = all(dialog.rect().contains(w.geometry()) for w in labels if w.isVisibleTo(dialog))
        before = body.verticalScrollBar().value()
        QTest.keyClick(body, Qt.Key.Key_PageDown)
        seen["page_down_moved"] = body.verticalScrollBar().value() > before or body.verticalScrollBar().maximum() == 0
        seen["focus_on_body"] = dialog.focusWidget() is body
        QTest.keyClick(body, Qt.Key.Key_Escape)
        seen["closed_by_escape"] = not dialog.isVisible()

    tries = [0]

    def poll() -> None:
        dialog = window._context_dialog
        # The dialog exists before its event loop has shown it, and a window is activated a moment after it is shown. A
        # key event sent to it before that is resolved against the *application's* focus widget (the launching
        # control, in the main window), where the overview's Escape shortcut swallows it. ``dialog.isActiveWindow()`` is
        # already true then (a modal child shares its parent's activation), so wait for the application's own active
        # window to be the dialog.
        tries[0] += 1
        if dialog is None or not dialog.isVisible() or (QApplication.activeWindow() is not dialog and tries[0] < 1200):
            if dialog is not None and dialog.isVisible():
                dialog.activateWindow()
            QTimer.singleShot(5, poll)
            return
        seen["active"] = QApplication.activeWindow() is dialog
        seen["polls_until_active"] = tries[0]
        interact(dialog)

    def guard() -> None:
        dialog = window._context_dialog
        if dialog is not None:
            seen["guard"] = True
            dialog.reject()

    QTimer.singleShot(0, poll)
    QTimer.singleShot(10000, guard)
    env.preview.expand_button.click()
    env.settle()
    seen["window_frame"] = rect(window.frameGeometry())
    seen["focus_back_on_expand"] = window.focusWidget() is env.preview.expand_button
    return seen


def main() -> None:
    platform, folder = sys.argv[2], Path(sys.argv[3])
    os.environ["QT_QPA_PLATFORM"] = platform
    app = QApplication([])
    built = build(folder)
    prompts = FakePrompts()
    window = MainWindow(prompts=prompts)
    env = Env(window, prompts, app, lambda predicate: wait_until(app, predicate), built)
    screens = app.screens() if app.platformName() == "offscreen" else [app.primaryScreen()]
    report: dict[str, Any] = {
        "platform": app.platformName(),
        "screens": [
            {
                "geometry": rect(s.geometry()),
                "available": rect(s.availableGeometry()),
                "dpr": s.devicePixelRatio(),
                "dpi": s.logicalDotsPerInch(),
            }
            for s in screens
        ],
        "cases": [],
    }
    env.open()
    env.open_preview(KEYS[0])
    window_handle = window.windowHandle()
    assert window_handle is not None
    for index, screen in enumerate(screens):
        window_handle.setScreen(screen)
        window.move(screen.geometry().topLeft())
        env.settle()
        assert window.screen() is screen
        area = screen.availableGeometry()
        for key in KEYS:
            env.select(key)
            report["cases"].append(measure(window, env, index, area, key))
    window.close()
    app.processEvents()
    print("REPORT " + json.dumps(report))


main()
