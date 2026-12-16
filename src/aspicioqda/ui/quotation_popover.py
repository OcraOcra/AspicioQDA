"""The floating, three-section quotation codes popover (Issue #7).

The popover is pure UI: it receives already-loaded text and code rows, emits ``add_code_requested`` and
``dismiss_requested``, and never touches storage or the application layer. It uses ``QFrame.Shape.StyledPanel`` and
``QPalette`` roles only (zero ``setStyleSheet()``, zero ``tr()``), so High Contrast and High-DPI stay safe.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QPoint, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QKeyEvent, QMouseEvent, QPalette, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from aspicioqda.ui import messages, theme

_POPOVER_GAP = 4


@dataclass(frozen=True, slots=True)
class PopoverCodeItem:
    """One assigned code shown in the popover body."""

    name: str
    color: str | None


def popover_position(anchor: QRectF, popover_size: QSize, viewport: QRectF) -> QPoint:
    """Anchor a popover directly above the top-left of ``anchor`` (below only when clipped at the top edge)."""
    width = popover_size.width()
    height = popover_size.height()
    left = _clamped_left(anchor, width, viewport)
    above_top = round(anchor.top()) - height - _POPOVER_GAP
    if above_top >= round(viewport.top()):
        return QPoint(left, above_top)
    below_top = round(anchor.bottom()) + 1 + _POPOVER_GAP
    maximum_top = round(viewport.bottom()) + 1 - height
    if below_top > maximum_top:
        below_top = max(round(viewport.top()), maximum_top)
    return QPoint(left, below_top)


def _clamped_left(anchor: QRectF, width: int, viewport: QRectF) -> int:
    left = round(anchor.left())
    maximum_left = round(viewport.right()) + 1 - width
    if left > maximum_left:
        left = max(round(viewport.left()), maximum_left)
    if left < round(viewport.left()):
        return round(viewport.left())
    return left


class QuotationCodesPopover(QFrame):
    """Three-section popover: header (label + menu), body (assigned codes), footer (add code)."""

    add_code_requested = Signal()
    dismiss_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("quotationCodesPopover")
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setFrameShadow(QFrame.Shadow.Raised)
        self.setAutoFillBackground(True)
        self.setAccessibleName(messages.QUOTATION_POPOVER_ACCESSIBLE)
        self._code_items: tuple[PopoverCodeItem, ...] = ()
        self._quotation_color: str | None = None
        self._build_sections()
        self.refresh_theme()

    def _build_sections(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 6, 8, 6)
        outer.setSpacing(4)
        outer.addWidget(self._build_header())
        outer.addWidget(self._build_body())
        outer.addWidget(self._build_footer())

    def _build_header(self) -> QWidget:
        self.header = QWidget()
        self.header.setObjectName("quotationPopoverHeader")
        layout = QHBoxLayout(self.header)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)
        self.color_swatch = QLabel()
        self.color_swatch.setObjectName("quotationPopoverColorSwatch")
        self.color_swatch.setFixedSize(12, 12)
        self.title_label = QLabel("")
        self.title_label.setObjectName("quotationPopoverLabel")
        self.title_label.setTextFormat(Qt.TextFormat.PlainText)
        self.menu_button = QToolButton()
        self.menu_button.setObjectName("quotationPopoverMenuButton")
        self.menu_button.setText("...")
        self.menu_button.setAccessibleName(messages.QUOTATION_POPOVER_MORE_ACCESSIBLE)
        self.menu_button.setToolTip(messages.QUOTATION_POPOVER_MORE_ACCESSIBLE)
        self.menu_button.setAutoRaise(True)
        self.menu_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        layout.addWidget(self.color_swatch)
        layout.addWidget(self.title_label, 1)
        layout.addWidget(self.menu_button)
        return self.header

    def _build_body(self) -> QWidget:
        self.body = QWidget()
        self.body.setObjectName("quotationPopoverBody")
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(0, 0, 0, 0)
        self.body_layout.setSpacing(2)
        return self.body

    def _build_footer(self) -> QWidget:
        self.footer = QWidget()
        self.footer.setObjectName("quotationPopoverFooter")
        layout = QHBoxLayout(self.footer)
        layout.setContentsMargins(0, 0, 0, 0)
        self.add_code_button = QPushButton(messages.QUOTATION_POPOVER_ADD_CODE)
        self.add_code_button.setObjectName("quotationPopoverAddCodeButton")
        self.add_code_button.setAccessibleName(messages.QUOTATION_POPOVER_ADD_CODE)
        self.add_code_button.clicked.connect(lambda _checked=False: self.add_code_requested.emit())
        layout.addWidget(self.add_code_button, 1)
        return self.footer

    def set_content(self, label: str, quotation_color: str | None, code_items: tuple[PopoverCodeItem, ...]) -> None:
        self.title_label.setText(label)
        self.title_label.setAccessibleName(label)
        self._quotation_color = quotation_color
        self._code_items = tuple(code_items)
        self._render_quotation_swatch()
        self._rebuild_body()
        self.adjustSize()

    def refresh_theme(self, palette: QPalette | None = None) -> None:
        if palette is None:
            parent = self.parentWidget()
            palette = parent.palette() if parent is not None else QApplication.palette()
        popover_palette = QPalette(palette)
        popover_palette.setColor(QPalette.ColorRole.Window, popover_palette.color(QPalette.ColorRole.Base))
        self.setPalette(popover_palette)
        self._render_quotation_swatch()
        self._rebuild_body()

    def _swatch_pixmap(self, color: str | None) -> QPixmap:
        return theme.code_swatch(color, self.palette(), self.devicePixelRatioF()).pixmap(12, 12)

    def _render_quotation_swatch(self) -> None:
        if self._quotation_color is None:
            self.color_swatch.setVisible(False)
            return
        self.color_swatch.setVisible(True)
        self.color_swatch.setPixmap(self._swatch_pixmap(self._quotation_color))

    def _clear_body(self) -> None:
        while self.body_layout.count():
            item = self.body_layout.takeAt(0)
            if item is None:
                break
            widget = item.widget()
            if widget is None:
                continue
            widget.setParent(None)
            widget.deleteLater()

    def _rebuild_body(self) -> None:
        self._clear_body()
        if not self._code_items:
            empty = QLabel(messages.QUOTATION_POPOVER_EMPTY_CODES)
            empty.setObjectName("quotationPopoverEmpty")
            empty.setTextFormat(Qt.TextFormat.PlainText)
            empty.setAccessibleName(messages.QUOTATION_POPOVER_EMPTY_CODES)
            self.body_layout.addWidget(empty)
            return
        for index, item in enumerate(self._code_items, start=1):
            self.body_layout.addWidget(self._code_row(index, item))

    def _code_row(self, index: int, item: PopoverCodeItem) -> QWidget:
        row = QWidget()
        row.setObjectName("quotationPopoverCodeRow")
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)
        swatch = QLabel()
        swatch.setObjectName("quotationPopoverCodeSwatch")
        swatch.setFixedSize(12, 12)
        swatch.setPixmap(self._swatch_pixmap(item.color))
        text = messages.quotation_popover_code_row(index, item.name)
        label = QLabel(text)
        label.setObjectName("quotationPopoverCodeLabel")
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setAccessibleName(text)
        layout.addWidget(swatch)
        layout.addWidget(label, 1)
        return row

    def mousePressEvent(self, event: QMouseEvent) -> None:  # Qt override
        event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # Qt override
        event.accept()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # Qt override
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # Qt override
        event.accept()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # Qt override
        if event.key() == Qt.Key.Key_Escape:
            self.dismiss_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)
