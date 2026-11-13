"""Stage A9.3c3: geometry, small screens and keyboard discoverability of the context experience (synthetic data).

Offscreen by default; on the native Windows platform with ``ASPICIOQDA_UI_TEST_PLATFORM=windows``.

* the three reference window sizes (1024 x 576, 1100 x 520 with the real minimum-height clamp, 1280 x 720): what the
  overview and the expanded window leave unchanged, no horizontal overflow, no clipped control, scrolling;
* G1 (the pre-existing A7.5 "a shrunk window grows again at the next navigation" finding) is neither worsened nor
  changed by using the overview and the expanded window;
* the expanded window against a *real* smaller usable screen. Resizing the main window does not make the screen
  smaller, so a child process creates the application on a screen of the requested size (the offscreen platform's
  ``configfile``) or, natively, under a Qt scale factor chosen so that the usable area is at most about 1024 x 544
  logical pixels; the dialog's frame is measured against that screen's ``availableGeometry()``;
* the expand control's accessibility facts (reach by keyboard, names, focus indicator, tooltip behaviour) and the
  measured cost of a short visible label. Nothing here changes the control.
"""

from __future__ import annotations

import json
import math
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QToolTip
from tests.ui.test_ui_a93c2a_context_preview import make_context
from tests.ui.test_ui_a93c2b1_context_stack import geometry
from tests.ui.test_ui_a93c2b2_live_context import SIZES, Built, Env, build, settle
from tests.ui.test_ui_a93c2b3_expanded_context import Modal
from tests.ui.test_ui_a93c3_journey import activate, press_to, tab_until

from aspicioqda.ui import context_dialog as cd
from aspicioqda.ui import context_preview as cp
from aspicioqda.ui.context_dialog import ContextDialog
from aspicioqda.ui.context_preview import ContextPreview
from aspicioqda.ui.main_window import MainWindow

from .conftest import FakePrompts

type Wait = Any

REPO = Path(__file__).resolve().parents[2]
PROBE = Path(__file__).resolve().parent / "screen_probe_a93c3.py"
NATIVE = os.environ.get("ASPICIOQDA_UI_TEST_PLATFORM", "offscreen") == "windows"


@pytest.fixture(scope="module")
def built_project(tmp_path_factory: pytest.TempPathFactory) -> Built:
    return build(tmp_path_factory.mktemp("geometria_contexto"))


def fresh_env(qapp: QApplication, prompts: FakePrompts, wait: Wait, built: Built) -> tuple[MainWindow, Env]:
    window = MainWindow(prompts=prompts)
    env = Env(window, prompts, qapp, wait, built)
    env.open()
    return window, env


def close_window(qapp: QApplication, window: MainWindow) -> None:
    window.close()
    assert window.worker.isFinished()
    window.deleteLater()
    qapp.processEvents()


# --- the three reference sizes ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("size", SIZES)
def test_the_overview_and_the_expanded_window_leave_every_main_window_metric_alone(
    size: tuple[int, int], qapp: QApplication, prompts: FakePrompts, wait: Wait, built_project: Built
) -> None:
    window, env = fresh_env(qapp, prompts, wait, built_project)
    try:
        window.resize(*size)
        settle(qapp)
        window._reload_coded(built_project.code)
        env.idle()
        hint = window.minimumSizeHint()
        # The actual size is read back, never assumed: a request below the minimum hint is clamped by the layout.
        # (The offscreen platform also widens the window after the project has opened: the pre-existing G1 finding.)
        width, height = window.width(), window.height()
        assert width >= hint.width() and height >= hint.height()
        if NATIVE:
            assert (width, height) == (max(size[0], hint.width()), max(size[1], hint.height()))
        press_to(env, "big")
        before = geometry(window)
        env.open_preview("big")
        env.expect_shown("big")
        on_context = geometry(window)
        for name in ("window", "viewport", "coded_list", "outer_splitter", "inner_splitter", "right_column_width"):
            assert on_context[name] == before[name], name  # the viewer, the list and the splitters did not move
        assert on_context == before
        preview, body = env.preview, env.preview.body
        # No horizontal overflow and no clipped control in the overview.
        assert not body.horizontalScrollBar().isVisible() and body.horizontalScrollBar().maximum() == 0
        for widget in (
            preview.title_line,
            preview.range_line,
            preview.notes_line,
            body,
            preview.go_button,
            preview.back_button,
            preview.expand_button,
        ):
            assert widget.isVisible() and preview.rect().contains(widget.geometry()), widget.objectName()
        # The bottom overview still scrolls: a 5000 code point quotation has far more lines than the viewport shows.
        line = body.fontMetrics().lineSpacing()
        assert body.viewport().height() >= line and body.verticalScrollBar().maximum() > 0
        body.setFocus(Qt.FocusReason.OtherFocusReason)
        top = body.verticalScrollBar().value()
        QTest.keyClick(body, Qt.Key.Key_PageDown)
        assert body.verticalScrollBar().value() != top
        seen: dict[str, Any] = {}

        def interact(dialog: ContextDialog) -> None:
            activate(dialog)
            reader = dialog.reader.body
            seen["during"] = geometry(window)
            seen["focus"] = dialog.focusWidget() is reader
            seen["hbar"] = reader.horizontalScrollBar().isVisible()
            seen["vbar_max"] = reader.verticalScrollBar().maximum()
            reader.setFocus(Qt.FocusReason.OtherFocusReason)
            reader.verticalScrollBar().setValue(0)
            QTest.keyClick(reader, Qt.Key.Key_PageDown)
            seen["scrolled"] = reader.verticalScrollBar().value() > 0
            seen["inside"] = all(
                dialog.rect().contains(w.geometry())
                for w in (
                    dialog.title_label,
                    dialog.range_label,
                    dialog.notes_label,
                    dialog.reader,
                    dialog.close_button,
                )
            )
            area = (dialog.screen() or QApplication.primaryScreen()).availableGeometry()
            frame = dialog.frameGeometry()
            seen["on_screen"] = area.contains(frame.topLeft()) and area.contains(frame.bottomRight())
            QTest.keyClick(reader, Qt.Key.Key_Escape)

        modal = Modal(window, interact).run(preview.expand_button.click)
        env.idle()
        assert modal.opened == 1 and seen["during"] == before and geometry(window) == before
        assert seen["focus"] and not seen["hbar"] and seen["vbar_max"] > 0 and seen["scrolled"]
        assert seen["inside"] and seen["on_screen"]
        assert window.focusWidget() is preview.expand_button and env.on_context_page()
    finally:
        close_window(qapp, window)


# --- G1 ---------------------------------------------------------------------------------------------------------------


def reject_it(dialog: ContextDialog) -> None:
    activate(dialog)
    dialog.reject()


def _g1_sequence(
    qapp: QApplication, prompts: FakePrompts, wait: Wait, built: Built, size: tuple[int, int], arm: str
) -> list[tuple[str, int, int]]:
    """The A7.5 sequence (open at 1280 x 720, shrink, navigate) in one of three arms: ``control`` (no overview),
    ``overview`` (the overview opened and left before the navigation) and ``dialog`` (the expanded window opened and
    closed as well). The window size after every step."""
    window, env = fresh_env(qapp, prompts, wait, built)

    def note(step: str) -> tuple[str, int, int]:
        return (step, window.width(), window.height())

    try:
        steps = [note("opened")]
        window.resize(*size)
        settle(qapp)
        steps.append(note("shrunk"))
        if arm != "control":
            env.open_preview("a")
            steps.append(note("overview"))
            if arm == "dialog":
                Modal(window, reject_it).run(env.preview.expand_button.click)
                env.idle()
                steps.append(note("dialog closed"))
            window.context_preview.body.setFocus(Qt.FocusReason.OtherFocusReason)
            QTest.keyClick(window.context_preview.body, Qt.Key.Key_Escape)
            env.idle()
            steps.append(note("overview left"))
        press_to(env, "new")
        env.focus_list()
        QTest.keyClick(env.coded, Qt.Key.Key_Return)  # the navigation that exposes G1
        env.wait(lambda: window.idle and window._binding is not None)
        env.idle()
        steps.append(note("navigated"))
        return steps
    finally:
        close_window(qapp, window)


@pytest.mark.parametrize("size", SIZES)
def test_g1_is_not_changed_by_the_overview_or_the_expanded_window(
    size: tuple[int, int], qapp: QApplication, prompts: FakePrompts, wait: Wait, built_project: Built
) -> None:
    """G1 (a window shrunk after the project opened grows again later) is pre-existing and not fixed here. Natively the
    three arms keep the same size at every step. Offscreen, whose minimum width is larger than 1024, the window is
    widened at the first layout change, which the page switch of the overview is: that is G1 again, not the dialog,
    so the arms are compared from there on."""
    arms = {
        arm: _g1_sequence(qapp, prompts, wait, built_project, size, arm) for arm in ("control", "overview", "dialog")
    }
    control, overview, dialog = (
        {step: (w, h) for step, w, h in arms[arm]} for arm in ("control", "overview", "dialog")
    )
    assert dialog["dialog closed"] == dialog["overview"]  # opening and closing the expanded window changed nothing
    assert all(dialog[step] == size_ for step, size_ in overview.items())  # and every later step is the same as without
    if NATIVE:
        shrunk = control["shrunk"]  # natively nothing grows, with or without the overview and the dialog
        assert control["navigated"] == shrunk
        assert all(size_ == shrunk for arm in (overview, dialog) for step, size_ in arm.items() if step != "opened")


# --- the expanded window on a real smaller screen ---------------------------------------------------------------------


def run_probe(tmp_path: Path, platform: str, extra_env: dict[str, str] | None = None) -> dict[str, Any]:
    environment = {k: v for k, v in os.environ.items() if not k.startswith(("QT_", "ASPICIOQDA_"))}
    environment.update(extra_env or {})
    done = subprocess.run(
        [sys.executable, "-I", str(PROBE), str(REPO), platform, str(tmp_path / "proyecto")],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    lines = [line for line in done.stdout.splitlines() if line.startswith("REPORT ")]
    assert done.returncode == 0 and len(lines) == 1, (done.returncode, done.stdout[-2000:], done.stderr[-2000:])
    report: dict[str, Any] = json.loads(lines[0][len("REPORT ") :])
    return report


def check_cases(report: dict[str, Any]) -> None:
    screens = report["screens"]
    assert report["cases"] and len({case["screen"] for case in report["cases"]}) == len(screens), report
    for case in report["cases"]:
        available = screens[case["screen"]]["available"]
        label = (case["screen"], case["key"], available, case["frame"])
        assert case["active"] and case["on_the_screen"], label  # the dialog was shown on the screen under test
        assert case["inside_available"], label  # the whole frame is inside the usable area of that screen
        assert case["buttons_inside"] and case["labels_inside"], label
        assert not case["hbar_visible"], label  # wrapped text: never a horizontal scroll bar
        assert case["focus_on_body"] and case["page_down_moved"] and case["closed_by_escape"], label
        assert case["lines"] >= 3, label  # a few lines of text at once, even on the smallest screen
        assert case["focus_back_on_expand"] and "guard" not in case, label
        assert case["frame"][2] <= available[2] * cd.MAX_SHARE // 100 + 2 and case["frame"][3] <= available[3], label


SCREENS = [(1024, 576), (1024, 536), (1366, 768), (800, 600), (640, 480)]


def test_the_expanded_window_fits_each_smaller_usable_screen_offscreen(tmp_path: Path) -> None:
    """The offscreen platform with five configured screens side by side: a real ``QScreen`` of each size (not a native
    display). The main window is moved onto each screen and the dialog's frame compared with that screen."""
    screens = [
        {
            "name": f"S{i}",
            "x": i * 2000,
            "y": 0,
            "width": width,
            "height": height,
            "logicalDpi": 96,
            "logicalBaseDpi": 96,
            "dpr": 1,
        }
        for i, (width, height) in enumerate(SCREENS)
    ]
    (tmp_path / "screen.json").write_text(json.dumps({"windowFrameMargins": True, "screens": screens}))
    report = run_probe(tmp_path, "offscreen:configfile=screen.json")
    assert report["platform"] == "offscreen"
    assert [s["available"][2:] for s in report["screens"]] == [list(size) for size in SCREENS]
    check_cases(report)


@pytest.mark.skipif(not NATIVE, reason="native Windows only (ASPICIOQDA_UI_TEST_PLATFORM=windows)")
def test_the_expanded_window_fits_a_constrained_usable_area_natively(qapp: QApplication, tmp_path: Path) -> None:
    """Native Windows under a Qt scale factor: the logical usable area is at most about 1024 x 544. This is a Qt scale
    factor, not a smaller monitor: the physical display, its taskbar and its title bar are the real ones."""
    area = QApplication.primaryScreen().availableGeometry()
    factor = math.ceil(max(1.0, area.width() / 1024, area.height() / 544) * 100) / 100
    report = run_probe(tmp_path, "windows", {"QT_SCALE_FACTOR": str(factor)})
    available = report["screens"][0]["available"]
    assert report["platform"] == "windows" and len(report["screens"]) == 1
    assert available[2] <= 1030 and available[3] <= 560, available  # the screen the dialog saw was really that small
    check_cases(report)


# --- the expand control: reach, names, focus, discoverability ------------------------------------------------------


@pytest.fixture
def env(window: MainWindow, qapp: QApplication, prompts: FakePrompts, wait: Wait, built_project: Built) -> Env:
    e = Env(window, prompts, qapp, wait, built_project)
    e.open()
    return e


def different_pixels(a: QImage, b: QImage) -> int:
    assert a.size() == b.size()
    return sum(1 for x in range(a.width()) for y in range(a.height()) if a.pixel(x, y) != b.pixel(x, y))


def test_the_expand_control_is_reached_by_tab_has_a_name_and_has_no_visible_text(env: Env) -> None:
    env.open_preview("a")
    button = env.preview.expand_button
    assert button.focusPolicy() & Qt.FocusPolicy.TabFocus and button.isEnabled()
    path = tab_until(env, button)
    assert env.window.focusWidget() is button and path[-1] == "contextExpand"
    assert len(path) <= 3  # text -> Ir a la cita -> Volver a atributos -> Ampliar contexto
    assert button.text() == "" and not button.icon().isNull()  # icon only
    assert button.accessibleName() == cp.EXPAND_CONTEXT and cp.EXPAND_CONTEXT in button.toolTip()
    assert button.accessibleDescription() == cp.EXPAND_HINT
    assert button.width() == button.height()  # square, as tall as the other buttons
    assert button.height() == env.preview.go_button.sizeHint().height()


def test_the_focused_expand_control_looks_different_from_the_unfocused_one(env: Env) -> None:
    """Qt paints the focus indicator only after the focus was moved with the keyboard (``WA_KeyboardFocusChange``), so
    the control is reached with real Tab key events; the unfocused image is taken after one Shift+Tab."""
    env.open_preview("a")
    button = env.preview.expand_button
    tab_until(env, button)
    assert env.window.focusWidget() is button
    focused = button.grab().toImage()
    QTest.keyClick(button, Qt.Key.Key_Backtab)
    env.settle()
    assert env.window.focusWidget() is env.preview.back_button
    plain = button.grab().toImage()
    assert different_pixels(plain, focused) > 0  # a focus indicator is painted (its size is in the evidence)


def test_a_tooltip_does_not_appear_when_the_control_gets_the_keyboard_focus(env: Env) -> None:
    """Qt shows a tooltip for mouse hover only: a keyboard-only user is told nothing by it."""
    env.open_preview("a")
    button = env.preview.expand_button
    tab_until(env, button)
    QTest.qWait(1200)  # longer than the tooltip delay
    assert not QToolTip.isVisible()
    assert button.toolTip()  # the text exists, but only the mouse hover shows it


def test_measurement_of_what_a_short_visible_label_would_cost(qapp: QApplication, window: MainWindow) -> None:
    """Measurement on throw-away widgets; the control itself is not changed. The A9.3c2a rule is that the preview's
    minimum width exceeds its two labelled buttons by at most 60 px, and that a long name is elided at 520 px."""

    def measure(label: str) -> tuple[int, int, int, bool, int]:
        preview = ContextPreview()
        preview.resize(520, 150)
        preview.show()
        preview.show_context(make_context(), "Entrevista " + "con un nombre muy largo " * 6, can_navigate=True)
        button = preview.expand_button
        if label:
            button.setMinimumSize(0, 0)
            button.setMaximumSize(16777215, 16777215)
            button.setText(label)
        layout = preview.layout()
        assert layout is not None
        preview.updateGeometry()
        layout.invalidate()
        layout.activate()
        qapp.processEvents()
        labelled = preview.go_button.sizeHint().width() + preview.back_button.sizeHint().width()
        hint = preview.minimumSizeHint().width()
        result = (
            button.sizeHint().width(),
            hint - labelled,
            preview.title_line.width(),
            preview.title_line.shown_text().endswith("\N{HORIZONTAL ELLIPSIS}"),
            hint,
        )
        preview.close()
        return result

    icon_only = measure("")
    short = measure("Ampliar")
    assert icon_only[1] <= 60  # what the existing assertion allows, and what the icon-only control leaves
    assert short[1] > 60 and short[0] > icon_only[0]  # a short label does not fit that allowance (width of the control)
    # The title gets narrower; where it still has room (native) it is still elided, never silently cut. (Offscreen,
    # whose font is wider, the preview's minimum width with the label exceeds 520 px: the title has no room at all.)
    assert short[2] < icon_only[2] and icon_only[3] and (short[3] or short[2] == 0)
    # The window's own minimum width is larger than the preview's with the label, so no main-window metric would move.
    assert window.minimumSizeHint().width() >= short[4] > icon_only[4]
