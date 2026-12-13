"""High-DPI screen-clamping and font-metric layout helpers (Stage A13.3).

Generalizes the ``ContextDialog`` screen-fitting pattern across ``MainWindow`` and every modal dialog so windows
and dialogs open cleanly inside ``availableGeometry()`` across 100%-200% Windows display scaling and multi-monitor
viewports without horizontal or vertical clipping.
"""

from __future__ import annotations

from typing import Final

from PySide6.QtCore import QEvent, QObject, QRect, QSize
from PySide6.QtGui import QFontMetrics, QGuiApplication, QScreen
from PySide6.QtWidgets import QDialog, QWidget

FALLBACK_SCREEN_AREA: Final = QRect(0, 0, 1280, 720)
DEFAULT_DIALOG_SHARE: Final = 0.90
DEFAULT_REFERENCE_LINE_SPACING: Final = 16


def _resolve_screen(widget: QWidget | None) -> QScreen | None:
    """Resolve the active screen for ``widget``, preferring an unshown widget's parent screen."""
    if widget is not None:
        parent = widget.parentWidget()
        if not widget.isVisible() and parent is not None:
            parent_screen: QScreen | None = parent.screen()
            if parent_screen is not None:
                return parent_screen
        screen: QScreen | None = widget.screen()
        if screen is not None:
            return screen
        if parent is not None:
            parent_screen = parent.screen()
            if parent_screen is not None:
                return parent_screen
    return QGuiApplication.primaryScreen()


def usable_screen_area(widget: QWidget | None = None, *, fallback: QRect = FALLBACK_SCREEN_AREA) -> QRect:
    """Return the usable screen geometry for ``widget``, falling back to primary screen or ``fallback``."""
    screen = _resolve_screen(widget)
    return QRect(screen.availableGeometry()) if screen is not None else QRect(fallback)


def keep_inside_area(window: QWidget, area: QRect) -> None:
    """Reposition ``window`` (including its frame) so it stays inside ``area``."""
    frame = window.frameGeometry()
    frame_w = max(frame.width(), window.width())
    frame_h = max(frame.height(), window.height())
    left = min(max(frame.left(), area.left()), max(area.left(), area.right() - frame_w + 1))
    top = min(max(frame.top(), area.top()), max(area.top(), area.bottom() - frame_h + 1))
    if (left, top) != (frame.left(), frame.top()):
        window.move(left, top)


def scaled_px(
    metrics: QFontMetrics,
    base_px: int,
    *,
    reference_line_spacing: int = DEFAULT_REFERENCE_LINE_SPACING,
) -> int:
    """Scale ``base_px`` proportionally to ``metrics.lineSpacing()`` without shrinking below ``base_px``."""
    if base_px <= 0 or reference_line_spacing <= 0:
        return max(0, base_px)
    spacing = metrics.lineSpacing()
    if spacing <= reference_line_spacing:
        return base_px
    return max(base_px, round(base_px * spacing / reference_line_spacing))


class _WindowFitFilter(QObject):
    """One-shot filter that refits a top-level window once native frame margins exist on first show."""

    def __init__(self, window: QWidget, preferred: QSize) -> None:
        super().__init__(window)
        self._preferred_w = preferred.width()
        self._preferred_h = preferred.height()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # Qt override
        if event.type() == QEvent.Type.Show and isinstance(watched, QWidget):
            watched.removeEventFilter(self)
            fit_window_to_screen(watched, QSize(self._preferred_w, self._preferred_h))
        return False


def fit_window_to_screen(window: QWidget, preferred: QSize, *, area: QRect | None = None) -> QSize:
    """Clamp ``preferred`` to ``area`` (accounting for live frame borders), resize ``window``, and center it."""
    target_area = usable_screen_area(window) if area is None else area
    frame = window.frameGeometry()
    extra_w = max(0, frame.width() - window.width()) if window.isVisible() else 0
    extra_h = max(0, frame.height() - window.height()) if window.isVisible() else 0
    min_hint = window.minimumSizeHint()
    min_w = max(0, min_hint.width())
    min_h = max(0, min_hint.height())
    if target_area.width() > 0:
        avail_w = max(1, target_area.width() - extra_w)
        width = max(min(preferred.width(), avail_w), min_w)
    else:
        width = preferred.width()
    if target_area.height() > 0:
        avail_h = max(1, target_area.height() - extra_h)
        height = max(min(preferred.height(), avail_h), min_h)
    else:
        height = preferred.height()
    size = QSize(width, height)
    window.resize(size)
    if target_area.width() > 0 and target_area.height() > 0:
        total_w = size.width() + extra_w
        total_h = size.height() + extra_h
        x = target_area.left() + max(0, (target_area.width() - total_w) // 2)
        y = target_area.top() + max(0, (target_area.height() - total_h) // 2)
        window.move(x, y)
    if area is None and not window.isVisible() and window.findChild(_WindowFitFilter) is None:
        window.installEventFilter(_WindowFitFilter(window, preferred))
    return size


def _fit_shown_dialog(dialog: QDialog) -> None:
    parent = dialog.parentWidget()
    target_screen = parent.screen() if parent is not None else None
    if target_screen is None:
        target_screen = _resolve_screen(dialog)
    handle = dialog.windowHandle()
    if handle is not None and target_screen is not None and handle.screen() is not target_screen:
        handle.setScreen(target_screen)
    live_area = QRect(target_screen.availableGeometry()) if target_screen is not None else usable_screen_area(dialog)
    frame = dialog.frameGeometry()
    extra_w = max(0, frame.width() - dialog.width())
    extra_h = max(0, frame.height() - dialog.height())
    max_w = max(1, live_area.width() - extra_w)
    max_h = max(1, live_area.height() - extra_h)
    if dialog.width() > max_w or dialog.height() > max_h:
        new_w = min(dialog.width(), max_w)
        layout = dialog.layout()
        min_h = (
            layout.minimumHeightForWidth(new_w)
            if layout is not None and layout.hasHeightForWidth()
            else dialog.minimumSizeHint().height()
        )
        if min_h <= 0:
            min_h = dialog.minimumSizeHint().height()
        new_h = min(dialog.height(), max_h)
        if 0 < min_h <= max_h:
            new_h = max(new_h, min_h)
        if dialog.minimumWidth() > new_w or dialog.minimumHeight() > new_h:
            dialog.setMinimumSize(min(dialog.minimumWidth(), new_w), min(dialog.minimumHeight(), new_h))
        dialog.resize(new_w, new_h)
    keep_inside_area(dialog, live_area)


class _ScreenFitFilter(QObject):
    """Ensure a dialog stays clamped inside its live screen's usable area on show."""

    def __init__(self, dialog: QDialog) -> None:
        super().__init__(dialog)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # Qt override
        if event.type() == QEvent.Type.Show and isinstance(watched, QDialog):
            _fit_shown_dialog(watched)
        return False


def fit_dialog_to_screen(
    dialog: QDialog,
    preferred: QSize,
    minimum: QSize | None = None,
    *,
    area: QRect | None = None,
    share: float = DEFAULT_DIALOG_SHARE,
) -> QSize:
    """Size ``dialog`` safely inside ``share`` of ``area`` while respecting layout minimum size hints."""
    target_area = usable_screen_area(dialog) if area is None else area
    clamped_share = min(1.0, max(0.2, share))
    cap_w = max(1, int(target_area.width() * clamped_share))
    cap_h = max(1, int(target_area.height() * clamped_share))

    hint = dialog.minimumSizeHint()
    hint_w = max(0, hint.width())
    hint_h = max(0, hint.height())

    width = min(preferred.width(), cap_w)
    min_h = 0
    if minimum is not None:
        min_w = min(max(0, minimum.width()), cap_w) if minimum.width() > 0 else 0
        min_h = min(max(0, minimum.height()), cap_h) if minimum.height() > 0 else 0
        if min_w > 0 or min_h > 0:
            dialog.setMinimumSize(min_w, min_h)
        effective_min_w = max(hint_w, min_w)
    else:
        effective_min_w = hint_w

    if hint_w <= target_area.width():
        width = max(width, min(effective_min_w, target_area.width()))
    else:
        width = max(width, hint_w)

    layout = dialog.layout()
    if layout is not None and layout.hasHeightForWidth():
        hfw = layout.minimumHeightForWidth(width)
        if hfw > 0:
            hint_h = min(hint_h, hfw)

    effective_min_h = max(hint_h, min_h)
    height = min(preferred.height(), cap_h)
    if hint_h <= target_area.height():
        height = max(height, min(effective_min_h, target_area.height()))
    else:
        height = max(height, hint_h)

    size = QSize(width, height)
    dialog.resize(size)
    if area is None:
        if dialog.findChild(_ScreenFitFilter) is None:
            dialog.installEventFilter(_ScreenFitFilter(dialog))
    else:
        x = target_area.left() + max(0, (target_area.width() - size.width()) // 2)
        y = target_area.top() + max(0, (target_area.height() - size.height()) // 2)
        dialog.move(x, y)
    return size
