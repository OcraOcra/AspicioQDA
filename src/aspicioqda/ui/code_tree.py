"""The codebook as an expandable tree, and the small dialogs that edit a code (Stage 5.8).

The tree shows ``app.queries.code_hierarchy`` as returned (parents before children; siblings by exact code-point name,
then id). Every item carries its code id; the window never identifies a code by its displayed text. Each label shows
the code name; a present colour is rendered only by its swatch (never as hex text), uncoloured codes say "sin color",
and non-codable codes say so. Expansion survives refreshes: codes are expanded unless the user collapsed them.
"""

from typing import Final

from PySide6.QtCore import QEvent, QSize, Qt
from PySide6.QtGui import QColor, QPalette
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
from aspicioqda.ui import messages, theme
from aspicioqda.ui.layout_utils import fit_dialog_to_screen

ID_ROLE: Final = Qt.ItemDataRole.UserRole


def code_label(node: CodeNode) -> str:
    """``name`` with only human notes: ``(sin color)`` when unset and the category note when not codable.

    Internal hex colours are never shown as text; they are rendered only by the code's swatch.
    """
    parts = [messages.code_color_note(node.color)]
    if not node.is_codable:
        parts.append(messages.NOT_CODABLE_SUFFIX)
    notes = [part for part in parts if part]
    return f"{node.name} ({'; '.join(notes)})" if notes else node.name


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
            pal = self.palette()
            dpr = self.devicePixelRatioF()
            for node in nodes:
                parent = self._items.get(node.parent_id) if node.parent_id is not None else None
                item = QTreeWidgetItem([code_label(node)])
                item.setData(0, ID_ROLE, node.code_id)
                item.setIcon(0, theme.code_swatch(node.color, pal, dpr))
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

    def refresh_swatches(self) -> None:
        """Rebuild code swatches for the active palette and DPR (Stage A13.2)."""
        pal = self.palette()
        dpr = self.devicePixelRatioF()
        for code_id, item in self._items.items():
            node = self._nodes.get(code_id)
            if node is not None:
                item.setIcon(0, theme.code_swatch(node.color, pal, dpr))

    def changeEvent(self, event: QEvent) -> None:  # Qt override
        super().changeEvent(event)
        if event.type() in (
            QEvent.Type.ApplicationPaletteChange,
            QEvent.Type.PaletteChange,
            QEvent.Type.StyleChange,
        ):
            self.refresh_swatches()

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
        self.setObjectName("codeEditDialog")
        title = messages.EDIT_CODE.rstrip("\u2026")
        self.setWindowTitle(title)
        self.setAccessibleName(title)
        self.name = QLineEdit(name)
        self.name.setAccessibleName(messages.CODE_EDIT_NAME_ACCESSIBLE)
        self.description = QPlainTextEdit(description)
        self.description.setTabChangesFocus(True)
        self.description.setAccessibleName(messages.CODE_EDIT_DESCRIPTION_ACCESSIBLE)
        self.color: str | None = color
        self.color_swatch = QLabel()
        self.color_swatch.setObjectName("codeEditColorSwatch")
        self.color_swatch.setFixedSize(16, 16)
        self.color_label = QLabel()
        self.color_label.setAccessibleName(messages.CODE_EDIT_COLOR_ACCESSIBLE)
        choose = QPushButton("Elegir color\u2026")
        choose.setAccessibleName(messages.CODE_EDIT_CHOOSE_COLOR_ACCESSIBLE)
        clear = QPushButton("Quitar color")
        clear.setAccessibleName(messages.CODE_EDIT_CLEAR_COLOR_ACCESSIBLE)
        choose.clicked.connect(self._choose)
        clear.clicked.connect(lambda: self._set_color(None))
        row = QHBoxLayout()
        for widget in (self.color_swatch, self.color_label, choose, clear):
            row.addWidget(widget)
        name_label = QLabel("Nombre:")
        name_label.setBuddy(self.name)
        desc_label = QLabel("Descripci\u00f3n:")
        desc_label.setBuddy(self.description)
        color_title = QLabel("Color:")
        color_title.setBuddy(choose)
        form = QFormLayout(self)
        form.addRow(name_label, self.name)
        form.addRow(desc_label, self.description)
        form.addRow(color_title, row)
        buttons = QDialogButtonBox()
        buttons.addButton("Guardar", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton("Cancelar", QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self._set_color(color)
        hint = self.sizeHint()
        fit_dialog_to_screen(self, QSize(max(460, hint.width()), max(300, hint.height())), minimum=QSize(360, 220))

    def _set_color(self, color: str | None) -> None:
        self.color = color
        state = messages.color_text(color)
        self.color_label.setText(state)
        self.color_label.setAccessibleDescription(state)
        self.color_label.setToolTip(state)
        self._refresh_swatch()

    def _refresh_swatch(self) -> None:
        state = messages.color_text(self.color)
        swatch = theme.code_swatch(self.color, self.palette(), self.devicePixelRatioF())
        self.color_swatch.setPixmap(swatch.pixmap(16, 16))
        self.color_swatch.setAccessibleName(state)

    def changeEvent(self, event: QEvent) -> None:  # Qt override
        super().changeEvent(event)
        if event.type() in (
            QEvent.Type.ApplicationPaletteChange,
            QEvent.Type.PaletteChange,
            QEvent.Type.StyleChange,
        ):
            self._refresh_swatch()

    def _choose(self) -> None:
        initial = QColor(self.color) if self.color else self.palette().color(QPalette.ColorRole.Highlight)
        chosen = QColorDialog.getColor(initial, self, "Color")
        if chosen.isValid():
            self._set_color(chosen.name().lower())  # "#rrggbb", the stored form

    def values(self) -> tuple[str, str, str | None]:
        return self.name.text(), self.description.toPlainText(), self.color
