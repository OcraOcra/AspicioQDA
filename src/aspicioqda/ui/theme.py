"""Windows High Contrast detection, color-independent styles, and multi-DPR code swatches (Stage A13.2).

Standard theme rendering preserves exact existing highlight/tint background colors (``HIGHLIGHT``,
``HIGHLIGHT_SELECTED``, ``HIGHLIGHT_SEARCH``, ``MATCH_TINT``) while adding non-color underline cues. Under Windows High
Contrast (``QAccessibilityHints.contrastPreference()``, Win32 ``SPI_GETHIGHCONTRAST``, or calibrated HC palettes),
rendering switches strictly to system ``QPalette`` roles achieving WCAG ``>= 4.5:1`` text contrast and ``>= 3.0:1`` UI
indicator contrast.

PySide6 6.12 / shiboken6 safety: NEVER chain ``QGuiApplication.styleHints().accessibility().contrastPreference()``
without holding local references to ``styleHints()`` and ``accessibility()``; both are wrapped defensively.
"""

from __future__ import annotations

import contextlib
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Final, Literal

from PySide6.QtCore import QLineF, QRectF, QSize, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QGuiApplication,
    QIcon,
    QPainter,
    QPalette,
    QPen,
    QPixmap,
    QTextCharFormat,
)
from PySide6.QtWidgets import QApplication, QWidget

from aspicioqda.ui.quotation_highlights import (
    DARK_QUOTATION_TOKENS,
    LIGHT_QUOTATION_TOKENS,
    tokens_for_palette,
)

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    class _HIGHCONTRASTW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.UINT),
            ("dwFlags", wintypes.DWORD),
            ("lpszDefaultScheme", wintypes.LPWSTR),
        ]


HIGHLIGHT: Final = QColor(LIGHT_QUOTATION_TOKENS.resting_background)
HIGHLIGHT_SELECTED: Final = QColor(LIGHT_QUOTATION_TOKENS.active_background)
HIGHLIGHT_SEARCH: Final = QColor(120, 200, 255, 130)
MATCH_TINT: Final = QColor(255, 214, 102, 110)
QUOTATION_LIGHT_TOKENS: Final = LIGHT_QUOTATION_TOKENS
QUOTATION_DARK_TOKENS: Final = DARK_QUOTATION_TOKENS

HIGH_CONTRAST_PROPERTY: Final = "aspicioqda_high_contrast"
_SPI_GETHIGHCONTRAST: Final = 0x0042
_HCF_HIGHCONTRASTON: Final = 0x00000001
_SWATCH_LOGICAL_SIZE: Final = 12

type HighlightKind = Literal["quotation", "selected", "search"]

_HIGH_CONTRAST_OVERRIDE: bool | None = None


@dataclass(frozen=True, slots=True)
class MatchCellStyle:
    """Presentation attributes for a KWIC search match cell."""

    background: QBrush
    foreground: QBrush | None
    bold: bool
    underline: bool


def set_high_contrast_override(enabled: bool | None) -> None:
    """Override High Contrast detection globally (``None`` restores automatic detection)."""
    global _HIGH_CONTRAST_OVERRIDE
    _HIGH_CONTRAST_OVERRIDE = enabled


@contextlib.contextmanager
def high_contrast_override(enabled: bool | None) -> Iterator[None]:
    """Temporarily override High Contrast detection inside a test block."""
    previous = _HIGH_CONTRAST_OVERRIDE
    set_high_contrast_override(enabled)
    try:
        yield
    finally:
        set_high_contrast_override(previous)


def relative_luminance(color: QColor) -> float:
    """WCAG 2.1 relative luminance in sRGB (``0.0`` black to ``1.0`` white)."""
    channels: list[float] = []
    for raw in (color.redF(), color.greenF(), color.blueF()):
        c = max(0.0, min(1.0, float(raw)))
        if c <= 0.04045:
            channels.append(c / 12.92)
        else:
            channels.append(((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def _composite_over(fg: QColor, bg: QColor) -> QColor:
    alpha = max(0.0, min(1.0, float(fg.alphaF())))
    if alpha >= 1.0:
        return fg
    inv = 1.0 - alpha
    out = QColor()
    out.setRedF(fg.redF() * alpha + bg.redF() * inv)
    out.setGreenF(fg.greenF() * alpha + bg.greenF() * inv)
    out.setBlueF(fg.blueF() * alpha + bg.blueF() * inv)
    out.setAlpha(255)
    return out


def contrast_ratio(fg: QColor, bg: QColor) -> float:
    """WCAG contrast ratio between ``fg`` (alpha-composited over ``bg``) and ``bg``."""
    effective_fg = _composite_over(fg, bg)
    l1 = relative_luminance(effective_fg)
    l2 = relative_luminance(bg)
    bright, dark = max(l1, l2), min(l1, l2)
    return (bright + 0.05) / (dark + 0.05)


def _win32_high_contrast() -> bool:
    if sys.platform == "win32":
        with contextlib.suppress(OSError, AttributeError):
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            hc = _HIGHCONTRASTW()
            hc.cbSize = ctypes.sizeof(_HIGHCONTRASTW)
            ok = user32.SystemParametersInfoW(_SPI_GETHIGHCONTRAST, hc.cbSize, ctypes.byref(hc), 0)
            if ok:
                return bool(hc.dwFlags & _HCF_HIGHCONTRASTON)
    return False


def _palette_looks_high_contrast(palette: QPalette) -> bool:
    """Detect simulated or platform High Contrast palettes (Night Sky, Aquatic, Dusk, Desert, HC Black/White)."""
    window_bg = palette.color(QPalette.ColorRole.Window)
    base_bg = palette.color(QPalette.ColorRole.Base)
    button_bg = palette.color(QPalette.ColorRole.Button)
    window_fg = palette.color(QPalette.ColorRole.WindowText)
    text_fg = palette.color(QPalette.ColorRole.Text)
    hi_bg = palette.color(QPalette.ColorRole.Highlight)
    hi_fg = palette.color(QPalette.ColorRole.HighlightedText)
    if window_bg != base_bg or window_bg != button_bg:
        return False
    if window_fg != text_fg:
        return False
    return contrast_ratio(window_fg, window_bg) >= 8.0 and contrast_ratio(hi_fg, hi_bg) >= 4.5


def _widget_property_override(widget: QWidget | None) -> bool | None:
    cur = widget
    while cur is not None:
        with contextlib.suppress(RuntimeError):
            prop = cur.property(HIGH_CONTRAST_PROPERTY)
            if isinstance(prop, bool):
                return prop
            cur = cur.parentWidget()
            continue
        break
    return None


def is_high_contrast(widget: QWidget | None = None) -> bool:
    """Whether High Contrast mode is active for ``widget`` or the application."""
    prop_override = _widget_property_override(widget)
    if prop_override is not None:
        return prop_override
    if _HIGH_CONTRAST_OVERRIDE is not None:
        return _HIGH_CONTRAST_OVERRIDE
    with contextlib.suppress(RuntimeError, AttributeError):
        hints = QGuiApplication.styleHints()
        if hints is not None:
            acc = hints.accessibility()
            if acc is not None and acc.contrastPreference() == Qt.ContrastPreference.HighContrast:
                return True
    if _win32_high_contrast():
        return True
    palette: QPalette
    if widget is not None:
        palette = widget.palette()
    else:
        app = QApplication.instance()
        palette = app.palette() if isinstance(app, QApplication) else QPalette()
    return _palette_looks_high_contrast(palette)


def _best_contrasting_color(palette: QPalette, bg: QColor, roles: tuple[QPalette.ColorRole, ...]) -> QColor:
    candidates = [palette.color(role) for role in roles]
    for color in candidates:
        if contrast_ratio(color, bg) >= 4.5:
            return color
    return max(candidates, key=lambda c: contrast_ratio(c, bg))


def _pick_accent_color(palette: QPalette, bg: QColor, *, min_ratio: float = 3.0) -> QColor:
    roles = (
        QPalette.ColorRole.Link,
        QPalette.ColorRole.Highlight,
        QPalette.ColorRole.Text,
        QPalette.ColorRole.WindowText,
    )
    candidates = [palette.color(role) for role in roles]
    for color in candidates:
        if contrast_ratio(color, bg) >= min_ratio:
            return color
    return max(candidates, key=lambda c: contrast_ratio(c, bg))


def highlight_format(kind: HighlightKind, palette: QPalette, *, high_contrast: bool) -> QTextCharFormat:
    """Return a ``QTextCharFormat`` for document viewer highlights preserving standard colors and HC legibility."""
    if not high_contrast:
        return _standard_highlight_format(kind, palette)
    return _high_contrast_highlight_format(kind, palette)


def _standard_highlight_format(kind: HighlightKind, palette: QPalette) -> QTextCharFormat:
    fmt = QTextCharFormat()
    tokens = tokens_for_palette(palette)
    if kind == "quotation":
        fmt.setBackground(QColor(tokens.resting_background))
        fmt.setUnderlineStyle(QTextCharFormat.UnderlineStyle.DotLine)
        fmt.setUnderlineColor(QColor(tokens.resting_underline))
    elif kind == "selected":
        fmt.setBackground(QColor(tokens.active_background))
        fmt.setUnderlineStyle(QTextCharFormat.UnderlineStyle.SingleUnderline)
        fmt.setUnderlineColor(QColor(tokens.outline))
    else:
        fmt.setBackground(HIGHLIGHT_SEARCH)
        fmt.setUnderlineStyle(QTextCharFormat.UnderlineStyle.DashUnderline)
        fmt.setUnderlineColor(palette.color(QPalette.ColorRole.Text))
    return fmt


def _high_contrast_highlight_format(kind: HighlightKind, palette: QPalette) -> QTextCharFormat:
    fmt = QTextCharFormat()
    base_bg = palette.color(QPalette.ColorRole.Base)
    text_fg = _best_contrasting_color(
        palette,
        base_bg,
        (QPalette.ColorRole.Text, QPalette.ColorRole.WindowText),
    )
    hi_bg = palette.color(QPalette.ColorRole.Highlight)
    hi_fg = _best_contrasting_color(
        palette,
        hi_bg,
        (
            QPalette.ColorRole.HighlightedText,
            QPalette.ColorRole.Base,
            QPalette.ColorRole.Window,
            QPalette.ColorRole.Text,
            QPalette.ColorRole.WindowText,
        ),
    )
    accent = _pick_accent_color(palette, base_bg, min_ratio=3.0)
    if kind == "quotation":
        fmt.setForeground(text_fg)
        fmt.setUnderlineStyle(QTextCharFormat.UnderlineStyle.SingleUnderline)
        fmt.setUnderlineColor(accent)
    elif kind == "selected":
        fmt.setBackground(hi_bg)
        fmt.setForeground(hi_fg)
        fmt.setFontWeight(QFont.Weight.Bold)
        fmt.setUnderlineStyle(QTextCharFormat.UnderlineStyle.SingleUnderline)
        fmt.setUnderlineColor(hi_fg)
    else:
        fmt.setBackground(hi_bg)
        fmt.setForeground(hi_fg)
        fmt.setFontWeight(QFont.Weight.Bold)
        fmt.setUnderlineStyle(QTextCharFormat.UnderlineStyle.DashUnderline)
        fmt.setUnderlineColor(hi_fg)
    return fmt


def match_cell_style(palette: QPalette, *, high_contrast: bool) -> MatchCellStyle:
    """Return background/foreground/typography style for Search KWIC match cells."""
    if not high_contrast:
        return MatchCellStyle(
            background=QBrush(MATCH_TINT),
            foreground=None,
            bold=True,
            underline=True,
        )
    hi_bg = palette.color(QPalette.ColorRole.Highlight)
    hi_fg = _best_contrasting_color(
        palette,
        hi_bg,
        (
            QPalette.ColorRole.HighlightedText,
            QPalette.ColorRole.Base,
            QPalette.ColorRole.Window,
            QPalette.ColorRole.Text,
            QPalette.ColorRole.WindowText,
        ),
    )
    return MatchCellStyle(
        background=QBrush(hi_bg),
        foreground=QBrush(hi_fg),
        bold=True,
        underline=True,
    )


def _render_swatch_pixmap(color: str | None, border_color: QColor, scale: float) -> QPixmap:
    logical = _SWATCH_LOGICAL_SIZE
    pixel_side = max(logical, round(logical * scale))
    pixmap = QPixmap(QSize(pixel_side, pixel_side))
    pixmap.setDevicePixelRatio(scale)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        pen = QPen(border_color, 1.0)
        pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
        painter.setPen(pen)

        rect = QRectF(0.5, 0.5, logical - 1.0, logical - 1.0)
        parsed = QColor(color) if color else QColor()
        if parsed.isValid():
            painter.setBrush(QBrush(parsed))
            painter.drawRect(rect)
        else:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(rect)
            painter.drawLine(QLineF(1.0, logical - 1.0, logical - 1.0, 1.0))
    finally:
        painter.end()
    return pixmap


def code_swatch(color: str | None, palette: QPalette, dpr: float = 1.0) -> QIcon:
    """Build a multi-DPR bordered ``12x12`` logical px color swatch (with diagonal slash when ``color is None``)."""
    border_color = palette.color(QPalette.ColorRole.WindowText)
    scales: list[float] = [1.0, 2.0]
    if dpr > 0.0 and all(abs(dpr - s) > 0.05 for s in scales):
        scales.append(dpr)
    icon = QIcon()
    for scale in scales:
        icon.addPixmap(_render_swatch_pixmap(color, border_color, scale))
    return icon
