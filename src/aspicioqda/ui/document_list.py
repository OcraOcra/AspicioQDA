"""The document list of the navigator (Stage A7.6): a list whose hidden rows can never be chosen with the keyboard.

An active document filter hides rows of the (always complete) list instead of removing them. Qt's own keyboard handling
skips hidden rows for the arrow keys but not for Home, End, Page Up and Page Down, and its type-ahead search matches
hidden rows too, so a key press could select, and thereby open, a document the filter hides. This list resolves
those moves to the nearest **visible** row and searches only visible rows. Programmatic selection (navigation from a
coded quotation, from a group member, from the code) is not touched: the window shows the row it selects.
"""

import time

from PySide6.QtCore import QModelIndex, Qt
from PySide6.QtWidgets import QAbstractItemView, QApplication, QListWidget, QWidget

_FORWARD = (
    QAbstractItemView.CursorAction.MoveDown,
    QAbstractItemView.CursorAction.MoveNext,
    QAbstractItemView.CursorAction.MovePageDown,
    QAbstractItemView.CursorAction.MoveEnd,
    QAbstractItemView.CursorAction.MoveRight,
)


class DocumentList(QListWidget):
    """A ``QListWidget`` whose keyboard moves and type-ahead search only ever land on visible rows."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._typed = ""
        self._typed_at = 0.0

    def visible_rows(self) -> list[int]:
        return [row for row in range(self.count()) if not self.isRowHidden(row)]

    def moveCursor(  # Qt override
        self, cursorAction: QAbstractItemView.CursorAction, modifiers: Qt.KeyboardModifier
    ) -> QModelIndex:
        target = super().moveCursor(cursorAction, modifiers)
        if not target.isValid() or not self.isRowHidden(target.row()):
            return target
        visible = self.visible_rows()
        if not visible:
            return self.currentIndex()
        if cursorAction in _FORWARD:  # the nearest visible row at or after the hidden one, else the last visible
            ahead = [row for row in visible if row >= target.row()]
            chosen = ahead[0] if ahead else visible[-1]
        else:  # the nearest visible row at or before it, else the first visible
            behind = [row for row in reversed(visible) if row <= target.row()]
            chosen = behind[0] if behind else visible[0]
        return self.model().index(chosen, 0)

    def keyboardSearch(self, search: str) -> None:  # Qt override: type-ahead over the visible rows only
        now = time.monotonic()
        if now - self._typed_at > QApplication.keyboardInputInterval() / 1000:
            self._typed = ""
        self._typed_at = now
        self._typed += search
        needle = self._typed.casefold()
        rows = self.visible_rows()
        if not rows:
            return
        current = self.currentRow()
        repeated = len(set(needle)) == 1 and len(needle) > 1  # the same key again: step through the matches
        pivot = current + 1 if repeated or len(needle) == 1 else current
        ordered = [r for r in rows if r >= pivot] + [r for r in rows if r < pivot]
        for row in ordered:
            item = self.item(row)
            probe = needle[0] if repeated else needle
            if item is not None and item.text().casefold().startswith(probe):
                self.setCurrentRow(row)
                return
