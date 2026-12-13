"""Screen-reader (UIA) semantics and content-free live announcements (Stage A13.2).

Provides:
- ``announce(widget, message, *, assertive=False)`` dispatching ``QAccessibleAnnouncementEvent`` via
  ``QAccessible.updateAccessibility`` with an in-memory test spy hook (never writes to ``request_log`` or disk).
- ``wire_label_buddy(label, target, accessible_name=None)`` for label/control association.
- ``ValidationAnnouncer`` for debounced polite announcements when inline modal validation messages transition.
- A non-redundant ``QAccessibleWidget`` factory for compact status/elided labels so Narrator/NVDA do not double-read
  identical ``Name`` and ``Description`` strings while preserving widget ``toolTip()`` and ``accessibleName()``.

Pure ASCII source; imports only ``PySide6.{QtCore,QtGui,QtWidgets}``.
"""

from __future__ import annotations

import contextlib
import html
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Final

from PySide6.QtCore import QObject, QTimer
from PySide6.QtGui import QAccessible, QAccessibleAnnouncementEvent, QAccessibleInterface
from PySide6.QtWidgets import QAccessibleWidget, QLabel, QWidget

NONREDUNDANT_LABEL_PROPERTY: Final = "aspicioqda_nonredundant_accessible"
FALLBACK_NAME_PROPERTY: Final = "aspicioqda_fallback_accessible_name"


@dataclass(frozen=True, slots=True)
class Announcement:
    """In-memory record of one dispatched ``QAccessibleAnnouncementEvent`` (tests only)."""

    widget_name: str
    message: str
    assertive: bool


type AnnouncementSpy = Callable[[Announcement], None]
_SPIES: list[AnnouncementSpy] = []
_FACTORY_INSTALLED = False


@contextlib.contextmanager
def capture_announcements() -> Iterator[list[Announcement]]:
    """Capture live accessibility announcements in memory during a test block (zero disk/log I/O)."""
    captured: list[Announcement] = []

    def _collect(item: Announcement) -> None:
        captured.append(item)

    _SPIES.append(_collect)
    try:
        yield captured
    finally:
        with contextlib.suppress(ValueError):
            _SPIES.remove(_collect)


def announce(widget: QWidget | None, message: str, *, assertive: bool = False) -> None:
    """Dispatch a ``QAccessibleAnnouncementEvent`` for ``widget`` if it is visible and ``message`` is non-empty."""
    if widget is None or not message.strip():
        return
    with contextlib.suppress(RuntimeError):
        if not widget.isVisible():
            return
        event = QAccessibleAnnouncementEvent(widget, message)
        politeness = (
            QAccessible.AnnouncementPoliteness.Assertive if assertive else QAccessible.AnnouncementPoliteness.Polite
        )
        event.setPoliteness(politeness)
        QAccessible.updateAccessibility(event)
        widget_name = widget.objectName() or type(widget).__name__
        item = Announcement(widget_name=widget_name, message=message, assertive=assertive)
        for spy in tuple(_SPIES):
            spy(item)


def wire_label_buddy(label: QLabel, target: QWidget, accessible_name: str | None = None) -> None:
    """Associate ``label`` with ``target`` via ``setBuddy`` and assign an explicit Spanish accessible name."""
    label.setBuddy(target)
    name = accessible_name if accessible_name is not None else label.text().rstrip(":").strip()
    if name:
        target.setAccessibleName(name)


class ValidationAnnouncer(QObject):
    """Debounced polite announcer that fires only when a dialog's validation message transitions."""

    def __init__(self, target: QWidget, parent: QObject | None = None, *, debounce_ms: int = 250) -> None:
        super().__init__(parent)
        self._target = target
        self._pending_message = ""
        self._last_announced = ""
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(debounce_ms)
        self._timer.timeout.connect(self._flush)

    def reset(self, initial_message: str = "") -> None:
        """Record the initial state without scheduling an announcement."""
        self._timer.stop()
        cleaned = initial_message.strip()
        self._pending_message = cleaned
        self._last_announced = cleaned

    def notify(self, message: str) -> None:
        """Schedule a polite announcement when ``message`` changes."""
        cleaned = message.strip()
        if cleaned == self._pending_message:
            return
        self._pending_message = cleaned
        self._timer.start()

    def _flush(self) -> None:
        msg = self._pending_message
        if msg == self._last_announced:
            return
        self._last_announced = msg
        if msg:
            announce(self._target, msg, assertive=False)


class _NonRedundantLabelAccessible(QAccessibleWidget):
    """``QAccessibleWidget`` for ``QLabel`` subclasses that omits ``Description`` when it duplicates ``Name``."""

    def __init__(self, widget: QLabel) -> None:
        super().__init__(widget, QAccessible.Role.StaticText)

    def text(self, t: QAccessible.Text) -> str:
        if not self.isValid():
            return ""
        with contextlib.suppress(RuntimeError):
            widget = self.widget()
            if not isinstance(widget, QLabel):
                return super().text(t)
            if t == QAccessible.Text.Name:
                name = widget.accessibleName() or widget.text()
                if not name:
                    fallback = widget.property(FALLBACK_NAME_PROPERTY)
                    if isinstance(fallback, str) and fallback:
                        return fallback
                return name
            if t == QAccessible.Text.Description:
                desc = widget.accessibleDescription()
                if desc:
                    return desc
                tip = widget.toolTip()
                name = self.text(QAccessible.Text.Name)
                if not tip or tip == name or tip == f"<qt>{html.escape(name)}</qt>":
                    return ""
                return tip
            return super().text(t)
        return ""


def _accessible_factory(_classname: str, obj: object) -> QAccessibleInterface | None:
    if isinstance(obj, QLabel) and bool(obj.property(NONREDUNDANT_LABEL_PROPERTY)):
        return _NonRedundantLabelAccessible(obj)
    return None


def ensure_accessible_factory() -> None:
    """Register the non-redundant label ``QAccessible`` factory once per process."""
    global _FACTORY_INSTALLED
    if _FACTORY_INSTALLED:
        return
    QAccessible.installFactory(_accessible_factory)
    _FACTORY_INSTALLED = True
