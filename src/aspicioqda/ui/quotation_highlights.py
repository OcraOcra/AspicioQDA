"""Theme-ready quotation highlight tokens, the custom overlay painter and the document text view (Issue #7).

Light-theme tokens are active; dark-theme tokens are defined for future theme work. The resting quotation background is
hidden from the per-quotation pastel palette on purpose: long passages stay calm (``#FEF9E7`` resting, ``#EEF7FC``
active), while the quotation swatches/badges carry the soft pastel color. The active quotation adds a custom-painted
1 px dashed bounding box around its spanned lines and 2 px vertical start/end ticks at ``cursorRect(start)`` and
``cursorRect(end)``.

``QuotationTextView`` is a ``QPlainTextEdit`` that paints the overlay after Qt paints the document, distinguishes a
single click from a double-click or a drag, and leaves native Qt text selection untouched when the user starts a new
selection anywhere. It contains no storage or application-layer access (``ui -> app -> domain`` boundary preserved).
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import cast

from PySide6.QtCore import QLineF, QPoint, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPalette,
    QPen,
    QResizeEvent,
    QTextBlock,
    QTextCursor,
    QTextLine,
)
from PySide6.QtWidgets import QApplication, QPlainTextEdit


@dataclass(frozen=True, slots=True)
class QuotationHighlightTokens:
    """Hex tokens for one theme. Kept as plain strings so they are easy to audit and reuse."""

    resting_background: str
    resting_underline: str
    active_background: str
    outline: str
    tick: str


LIGHT_QUOTATION_TOKENS = QuotationHighlightTokens(
    resting_background="#FEF9E7",
    resting_underline="#FCD34D",
    active_background="#EEF7FC",
    outline="#60A5FA",
    tick="#0284C7",
)

DARK_QUOTATION_TOKENS = QuotationHighlightTokens(
    resting_background="#262115",
    resting_underline="#92400E",
    active_background="#23475E",
    outline="#7AA2F7",
    tick="#38BDF8",
)

#: Curated soft pastel palette for per-quotation badges/swatches (never the document text background).
PASTEL_QUOTATION_COLORS: tuple[str, ...] = (
    "#FFE4E6",
    "#FDE68A",
    "#BBF7D0",
    "#BAE6FD",
    "#DDD6FE",
    "#FBCFE8",
    "#FED7AA",
    "#A7F3D0",
    "#C7D2FE",
    "#FEF08A",
)

_OUTLINE_PAD = 0.5


@dataclass(frozen=True, slots=True)
class QuotationBox:
    """Viewport geometry of an active quotation (logical widget pixels)."""

    bounding: QRectF
    start_rect: QRectF
    end_rect: QRectF


def tokens_for_palette(palette: QPalette, *, high_contrast: bool = False) -> QuotationHighlightTokens:
    """Return the highlight tokens for the active palette (light, dark or High Contrast)."""
    if high_contrast:
        base = palette.color(QPalette.ColorRole.Base).name()
        accent = palette.color(QPalette.ColorRole.Link).name()
        tick = palette.color(QPalette.ColorRole.Highlight).name()
        return QuotationHighlightTokens(base, accent, base, accent, tick)
    base_color = palette.color(QPalette.ColorRole.Base)
    if base_color.lightness() < 128:
        return DARK_QUOTATION_TOKENS
    return LIGHT_QUOTATION_TOKENS


def random_pastel_color(previous: str | None = None, rng: random.Random | None = None) -> str:
    """Pick a soft pastel color, never repeating ``previous`` when another palette entry exists."""
    candidates = [color for color in PASTEL_QUOTATION_COLORS if color != previous]
    if not candidates:
        candidates = list(PASTEL_QUOTATION_COLORS)
    if rng is None:
        return random.choice(candidates)
    return rng.choice(candidates)


@dataclass(frozen=True, slots=True)
class _SegmentContext:
    view: QPlainTextEdit
    block_position: int
    start: int
    end: int


def _block_line_segments(view: QPlainTextEdit, start: int, end: int) -> list[QRectF]:
    segments: list[QRectF] = []
    block = view.document().findBlock(start)
    while block.isValid() and block.position() <= end:
        context = _SegmentContext(view, block.position(), start, end)
        segments.extend(_line_segments_for_block(context, block))
        block = block.next()
    return segments


def _line_segments_for_block(context: _SegmentContext, block: QTextBlock) -> list[QRectF]:
    layout = block.layout()
    segments: list[QRectF] = []
    for index in range(layout.lineCount()):
        segments.extend(_line_segment_or_empty(context, layout.lineAt(index)))
    return segments


def _line_segment_or_empty(context: _SegmentContext, line: QTextLine) -> list[QRectF]:
    segment = _line_segment(context, line)
    if segment is None:
        return []
    return [segment]


def _line_segment(context: _SegmentContext, line: QTextLine) -> QRectF | None:
    line_start = context.block_position + line.textStart()
    line_end = line_start + line.textLength()
    overlap_start = max(context.start, line_start)
    overlap_end = min(context.end, line_end)
    if overlap_end <= overlap_start:
        return None
    local_start = overlap_start - context.block_position
    local_end = overlap_end - context.block_position
    x1 = _cursor_to_x(line, local_start)
    x2 = _cursor_to_x(line, local_end)
    if x2 < x1:
        x1, x2 = x2, x1
    cursor_rect = _cursor_rect(context.view, max(line_start, context.start))
    width = max(x2 - x1, 1.0)
    return QRectF(x1, float(cursor_rect.top()), width, float(cursor_rect.height()))


def _cursor_to_x(line: QTextLine, position: int) -> float:
    value = line.cursorToX(position)
    if isinstance(value, tuple):
        return float(cast("tuple[float, int]", value)[0])
    return float(cast(float, value))


def _cursor_rect(view: QPlainTextEdit, position: int) -> QRectF:
    cursor = QTextCursor(view.document())
    cursor.setPosition(position)
    rect = view.cursorRect(cursor)
    return QRectF(rect)


def quotation_box(view: QPlainTextEdit, start: int, end: int) -> QuotationBox | None:
    """Compute the viewport bounding box and start/end tick rectangles of a quotation range."""
    segments = _block_line_segments(view, start, end)
    if not segments:
        return None
    bounding = segments[0]
    for segment in segments[1:]:
        bounding = bounding.united(segment)
    return QuotationBox(
        bounding=bounding,
        start_rect=_cursor_rect(view, start),
        end_rect=_cursor_rect(view, end),
    )


def paint_quotation_overlay(painter: QPainter, box: QuotationBox, tokens: QuotationHighlightTokens) -> None:
    """Paint the dashed bounding box and the start/end boundary ticks for the active quotation."""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    outline_pen = QPen(QColor(tokens.outline), 1.0)
    outline_pen.setStyle(Qt.PenStyle.DashLine)
    painter.setPen(outline_pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    bounding = box.bounding
    left = bounding.left() - _OUTLINE_PAD
    right = bounding.right() + _OUTLINE_PAD
    top_edge = bounding.top() - _OUTLINE_PAD
    bottom_edge = bounding.bottom() + _OUTLINE_PAD
    painter.drawLine(QLineF(left, top_edge, right, top_edge))
    painter.drawLine(QLineF(left, bottom_edge, right, bottom_edge))
    painter.drawLine(QLineF(left, top_edge, left, bottom_edge))
    painter.drawLine(QLineF(right, top_edge, right, bottom_edge))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(tokens.tick))
    painter.drawRect(QRectF(box.start_rect.left() - 2.0, box.start_rect.top(), 2.0, box.start_rect.height()))
    painter.drawRect(QRectF(box.end_rect.right(), box.end_rect.top(), 2.0, box.end_rect.height()))
    painter.restore()


class QuotationTextView(QPlainTextEdit):
    """Read-only document view with the active quotation overlay and click/selection state signals."""

    clicked = Signal(QPoint)
    selection_started = Signal()
    geometry_changed = Signal()
    dismiss_requested = Signal()
    search_dismiss_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        self._active_range: tuple[int, int] | None = None
        self._press_pos: QPoint | None = None
        self._drag_started = False
        self._suppress_click = False
        self.verticalScrollBar().valueChanged.connect(lambda _value: self.geometry_changed.emit())

    @property
    def active_range(self) -> tuple[int, int] | None:
        return self._active_range

    def set_active_range(self, start: int | None, end: int | None = None) -> None:
        self._active_range = None if start is None or end is None else (start, end)
        self.viewport().update()

    def active_box(self) -> QuotationBox | None:
        if self._active_range is None:
            return None
        return quotation_box(self, self._active_range[0], self._active_range[1])

    def paintEvent(self, event: QPaintEvent) -> None:  # Qt override
        super().paintEvent(event)
        self._paint_overlay()

    def _paint_overlay(self) -> None:
        box = self.active_box()
        if box is None:
            return
        from aspicioqda.ui import theme

        tokens = tokens_for_palette(self.palette(), high_contrast=theme.is_high_contrast(self))
        painter = QPainter(self.viewport())
        try:
            paint_quotation_overlay(painter, box, tokens)
        finally:
            painter.end()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # Qt override
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = event.position().toPoint()
            self._drag_started = False
            self._suppress_click = False
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # Qt override
        if self._press_pos is None:
            super().mouseMoveEvent(event)
            return
        if self._drag_started:
            super().mouseMoveEvent(event)
            return
        delta = event.position().toPoint() - self._press_pos
        if delta.manhattanLength() >= QApplication.startDragDistance():
            self._drag_started = True
            self.selection_started.emit()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # Qt override
        pressed = self._press_pos
        drag_started = self._drag_started
        suppress = self._suppress_click
        self._press_pos = None
        self._drag_started = False
        self._suppress_click = False
        super().mouseReleaseEvent(event)
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if pressed is None:
            return
        if drag_started:
            return
        if suppress:
            return
        self.clicked.emit(pressed)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # Qt override
        self._press_pos = None
        self._drag_started = False
        self._suppress_click = True
        self.selection_started.emit()
        super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # Qt override
        if event.key() != Qt.Key.Key_Escape:
            super().keyPressEvent(event)
            return
        if self._active_range is not None:
            self.dismiss_requested.emit()
        else:
            self.search_dismiss_requested.emit()
        event.accept()

    def scrollContentsBy(self, dx: int, dy: int) -> None:  # Qt override
        super().scrollContentsBy(dx, dy)
        self.geometry_changed.emit()

    def resizeEvent(self, event: QResizeEvent) -> None:  # Qt override
        super().resizeEvent(event)
        self.geometry_changed.emit()
