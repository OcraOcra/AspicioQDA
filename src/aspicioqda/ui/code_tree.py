"""The codebook as an expandable tree, and the small dialogs that edit a code (Stage 5.8).

The tree shows ``app.queries.code_hierarchy`` as returned (parents before children; siblings by exact code-point name,
then id). Every item carries its code id; the window never identifies a code by its displayed text. Each label
names the colour in words (or "sin color") next to a swatch, so colour is never the only cue, and marks codes that
cannot be applied. Expansion survives refreshes: codes are expanded unless the user collapsed them.
"""

from typing import Final

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (
    QColorDialog,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QWidget,
)

from aspicioqda.app.queries import CodeNode
from aspicioqda.ui import messages

ID_ROLE: Final = Qt.ItemDataRole.UserRole


def code_label(node: CodeNode) -> str:
    """``name (color #rrggbb)``, or ``name (sin color)``; non-codable codes say so."""
    parts = [messages.color_text(node.color)]
    if not node.is_codable:
        parts.append(messages.NOT_CODABLE_SUFFIX)
    return f"{node.name} ({'; '.join(parts)})"


def _swatch(color: str | None) -> QIcon:
    pixmap = QPixmap(12, 12)
    pixmap.fill(QColor(color) if color else QColor(0, 0, 0, 0))
    return QIcon(pixmap)


def _item_id(item: QTreeWidgetItem | None) -> str | None:
    return None if item is None else str(item.data(0, ID_ROLE))


class CodeTree(QTreeWidget):
    """One column, no header; items in ``code_hierarchy`` order; ids in ``ID_ROLE``."""

    def __init__(self) -> None:
        super().__init__()
        self.setHeaderHidden(True)
        self.setColumnCount(1)
        self._nodes: dict[str, CodeNode] = {}
        self._items: dict[str, QTreeWidgetItem] = {}
        self._order: list[str] = []
        self._collapsed: set[str] = set()
        self.itemCollapsed.connect(lambda item: self._collapsed.add(str(item.data(0, ID_ROLE))))
        self.itemExpanded.connect(lambda item: self._collapsed.discard(str(item.data(0, ID_ROLE))))

    def fill(self, nodes: tuple[CodeNode, ...]) -> None:
        """Rebuild from ``nodes`` without emitting selection signals; the caller restores the selection."""
        self.blockSignals(True)
        try:
            self.clear()
            self._nodes, self._items, self._order = {}, {}, []
            for node in nodes:
                parent = self._items.get(node.parent_id) if node.parent_id is not None else None
                item = QTreeWidgetItem([code_label(node)])
                item.setData(0, ID_ROLE, node.code_id)
                item.setIcon(0, _swatch(node.color))
                if node.description:
                    item.setToolTip(0, node.description)
                if parent is None:
                    self.addTopLevelItem(item)
                else:
                    parent.addChild(item)
                self._nodes[node.code_id] = node
                self._items[node.code_id] = item
                self._order.append(node.code_id)
            for code_id, item in self._items.items():
                item.setExpanded(code_id not in self._collapsed)
            self._collapsed &= set(self._items)
        finally:
            self.blockSignals(False)

    def clear_codes(self) -> None:
        self.blockSignals(True)
        try:
            self.clear()
            self._nodes, self._items, self._order = {}, {}, []
        finally:
            self.blockSignals(False)

    # --- lookups by id ---------------------------------------------------------------------------------------------

    def code_ids(self) -> list[str]:
        """Every code id in display (pre-) order."""
        return list(self._order)

    def code_count(self) -> int:
        return len(self._order)

    def node(self, code_id: str | None) -> CodeNode | None:
        return None if code_id is None else self._nodes.get(code_id)

    def current_code_id(self) -> str | None:
        return _item_id(self.currentItem())

    def current_node(self) -> CodeNode | None:
        return self.node(self.current_code_id())

    def item_for(self, code_id: str) -> QTreeWidgetItem | None:
        return self._items.get(code_id)

    def select_code(self, code_id: str) -> bool:
        """Make ``code_id`` current (emits ``currentItemChanged``); ``False`` if it is not in the tree."""
        item = self._items.get(code_id)
        if item is None:
            return False
        self.setCurrentItem(item)
        return True

    def reveal_code(self, code_id: str) -> bool:
        """Expand the full root-to-code ancestor path, select ``code_id`` and scroll it into view (Stage A8.3)."""
        item = self._items.get(code_id)
        if item is None:
            return False
        parent = item.parent()
        while parent is not None:
            parent_id = _item_id(parent)
            if parent_id is not None:
                self._collapsed.discard(parent_id)
            parent.setExpanded(True)
            parent = parent.parent()
        self.setCurrentItem(item)
        self.scrollToItem(item)
        return True

    def descendants(self, code_id: str) -> set[str]:
        """The code and every code below it (never valid as its new parent)."""
        found, pending = {code_id}, [code_id]
        while pending:
            parent = pending.pop()
            for child_id, node in self._nodes.items():
                if node.parent_id == parent and child_id not in found:
                    found.add(child_id)
                    pending.append(child_id)
        return found

    def parent_choices(self, code_id: str) -> tuple[tuple[str, ...], tuple[str | None, ...], int]:
        """Labels, target ids (``None`` = root) and the current parent's index for "Mover c\u00f3digo".

        Labels are numbered, so codes with equal names stay distinguishable; the code itself and its descendants are
        not offered (they would close a cycle; the command refuses them too).
        """
        excluded = self.descendants(code_id)
        targets: list[str | None] = [None]
        texts = [messages.ROOT_CHOICE]
        for other in self._order:
            if other not in excluded:
                node = self._nodes[other]
                targets.append(other)
                texts.append(f"{'    ' * node.depth}{node.name}")
        labels = tuple(f"{i}. {text}" for i, text in enumerate(texts, start=1))
        current = self._nodes[code_id].parent_id
        return labels, tuple(targets), targets.index(current) if current in targets else 0


class CodeEditDialog(QDialog):
    """Name, description and colour of one code (a simple form; the colour can be chosen or removed)."""

    def __init__(self, parent: QWidget | None, name: str, description: str, color: str | None) -> None:
        super().__init__(parent)
        self.setWindowTitle(messages.EDIT_CODE.rstrip("\u2026"))
        self.name = QLineEdit(name)
        self.description = QPlainTextEdit(description)
        self.description.setTabChangesFocus(True)
        self.color: str | None = color
        self.color_label = QLabel()
        choose = QPushButton("Elegir color\u2026")
        clear = QPushButton("Quitar color")
        choose.clicked.connect(self._choose)
        clear.clicked.connect(lambda: self._set_color(None))
        row = QHBoxLayout()
        for widget in (self.color_label, choose, clear):
            row.addWidget(widget)
        form = QFormLayout(self)
        form.addRow("Nombre:", self.name)
        form.addRow("Descripci\u00f3n:", self.description)
        form.addRow("Color:", row)
        buttons = QDialogButtonBox()
        buttons.addButton("Guardar", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton("Cancelar", QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self._set_color(color)

    def _set_color(self, color: str | None) -> None:
        self.color = color
        self.color_label.setText(messages.color_text(color))

    def _choose(self) -> None:
        chosen = QColorDialog.getColor(QColor(self.color) if self.color else QColor("#ffffff"), self, "Color")
        if chosen.isValid():
            self._set_color(chosen.name().lower())  # "#rrggbb", the stored form

    def values(self) -> tuple[str, str, str | None]:
        return self.name.text(), self.description.toPlainText(), self.color
