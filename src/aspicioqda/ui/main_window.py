"""The main window of the first vertical slice (Stage 5.3): intentionally simple, Spanish labels.

All project work runs on the ``SessionWorker`` thread; this window (GUI thread only) submits immutable requests and
applies the replies. Active document, quotation and code are identified by their ids (stored in item data), never by
display names. After each successful change the affected views are reloaded through application queries.

Messages appear in a banner: storage and application refusals in one style, backup warnings explicitly, internal
errors as such. Nothing shown contains paths, SQL or diagnostic content.
"""

from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QCloseEvent
from PySide6.QtWidgets import (
    QFileDialog,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QPlainTextEdit,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from aspicioqda.app.commands import ImportReport, QuotationReport
from aspicioqda.app.queries import CodeNode, DocumentSummary, QuotationView
from aspicioqda.domain.ids import CodeId, DocumentId, QuotationId
from aspicioqda.ui import messages
from aspicioqda.ui.text_bridge import DisplayedDocument, SelectionRefused
from aspicioqda.ui.worker import (
    ApplyCode,
    CloseProject,
    CreateCode,
    CreateProject,
    CreateQuotation,
    DocumentLoaded,
    ImportDocument,
    LoadCodedQuotations,
    LoadCodes,
    LoadDocument,
    LoadDocuments,
    LoadQuotations,
    OpenProject,
    ProjectOpened,
    Reply,
    Request,
    SessionWorker,
)

ID_ROLE = Qt.ItemDataRole.UserRole


class Prompts(Protocol):
    """Where the window asks the user for input (replaced in tests)."""

    def new_project(self, parent: QWidget) -> tuple[Path, str, str] | None: ...

    def open_project(self, parent: QWidget) -> Path | None: ...

    def import_document(self, parent: QWidget) -> Path | None: ...

    def code_name(self, parent: QWidget) -> str | None: ...


class QtPrompts:
    """The real dialogs."""

    def new_project(self, parent: QWidget) -> tuple[Path, str, str] | None:
        path, _filter = QFileDialog.getSaveFileName(parent, "Nuevo proyecto", "", "Proyectos AspicioQDA (*.aspicio)")
        if not path:
            return None
        name, ok = QInputDialog.getText(parent, "Nuevo proyecto", "Nombre del proyecto:")
        if not ok or not name:
            return None
        author, ok = QInputDialog.getText(parent, "Nuevo proyecto", "Su nombre (autor\u00eda):")
        if not ok or not author:
            return None
        return Path(path), name, author

    def open_project(self, parent: QWidget) -> Path | None:
        path, _filter = QFileDialog.getOpenFileName(parent, "Abrir proyecto", "", "Proyectos AspicioQDA (*.aspicio)")
        return Path(path) if path else None

    def import_document(self, parent: QWidget) -> Path | None:
        path, _filter = QFileDialog.getOpenFileName(parent, "Importar documento", "", "Texto (*.txt *.md)")
        return Path(path) if path else None

    def code_name(self, parent: QWidget) -> str | None:
        name, ok = QInputDialog.getText(parent, "Nuevo c\u00f3digo", "Nombre del c\u00f3digo:")
        return name if ok and name else None


def _item(text: str, identifier: str) -> QListWidgetItem:
    item = QListWidgetItem(text)
    item.setData(ID_ROLE, identifier)
    return item


def _preview(view: QuotationView) -> str:
    snippet = view.text_snapshot.replace("\n", " ")
    snippet = snippet if len(snippet) <= 60 else snippet[:57] + "..."
    return f"[{view.start}\u2013{view.end}] {snippet}"


class MainWindow(QMainWindow):
    def __init__(self, prompts: Prompts | None = None) -> None:
        super().__init__()
        self.setWindowTitle("AspicioQDA")
        self.prompts: Prompts = prompts if prompts is not None else QtPrompts()
        self._handlers: dict[int, Callable[[object], None]] = {}
        self._project_open = False
        self._binding: DisplayedDocument | None = None
        self._loading_document: DocumentId | None = None

        self.status_label = QLabel("Sin proyecto abierto")
        self.status_label.setObjectName("projectStatus")
        self.banner = QLabel("")
        self.banner.setObjectName("messageBanner")
        self.banner.setWordWrap(True)
        self.banner_kind = "none"
        self.documents = QListWidget()
        self.documents.setObjectName("documents")
        self.text_view = QPlainTextEdit()
        self.text_view.setObjectName("documentText")
        self.text_view.setReadOnly(True)
        self.text_view.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        self.document_quotations = QListWidget()
        self.document_quotations.setObjectName("documentQuotations")
        self.codes = QListWidget()
        self.codes.setObjectName("codes")
        self.coded_quotations = QListWidget()
        self.coded_quotations.setObjectName("codedQuotations")

        right = QWidget()
        right_layout = QVBoxLayout(right)
        for title, widget in (
            ("Citas del documento", self.document_quotations),
            ("C\u00f3digos", self.codes),
            ("Citas codificadas", self.coded_quotations),
        ):
            right_layout.addWidget(QLabel(title))
            right_layout.addWidget(widget)
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.addWidget(QLabel("Documentos"))
        left_layout.addWidget(self.documents)
        splitter = QSplitter()
        splitter.addWidget(left)
        splitter.addWidget(self.text_view)
        splitter.addWidget(right)
        splitter.setStretchFactor(1, 3)
        central = QWidget()
        layout = QVBoxLayout(central)
        layout.addWidget(self.status_label)
        layout.addWidget(self.banner)
        layout.addWidget(splitter)
        self.setCentralWidget(central)

        toolbar = self.addToolBar("Proyecto")
        self.action_new = self._action(toolbar, "Nuevo proyecto\u2026", self.new_project)
        self.action_open = self._action(toolbar, "Abrir proyecto\u2026", self.open_project)
        self.action_close = self._action(toolbar, "Cerrar proyecto", self.close_project)
        self.action_import = self._action(toolbar, "Importar documento\u2026", self.import_document)
        self.action_quote = self._action(toolbar, "Crear cita", self.create_quotation)
        self.action_new_code = self._action(toolbar, "Nuevo c\u00f3digo\u2026", self.new_code)
        self.action_apply = self._action(toolbar, "Aplicar c\u00f3digo", self.apply_code)

        self.documents.currentItemChanged.connect(self._document_selected)
        self.codes.currentItemChanged.connect(self._code_selected)

        self.worker = SessionWorker()
        self.worker.replied.connect(self._on_reply)
        self.worker.start()
        self._update_actions()

    # --- plumbing --------------------------------------------------------------------------------------------------

    def _action(self, toolbar: object, label: str, slot: Callable[[], None]) -> QAction:
        action = QAction(label, self)
        action.triggered.connect(slot)
        toolbar.addAction(action)  # type: ignore[attr-defined]
        return action

    @property
    def idle(self) -> bool:
        """No request is waiting for its reply (used by tests)."""
        return not self._handlers

    def _submit(self, request: Request, on_success: Callable[[object], None]) -> None:
        self._handlers[self.worker.submit(request)] = on_success
        self.statusBar().showMessage("Trabajando\u2026")

    def _on_reply(self, reply: object) -> None:
        assert isinstance(reply, Reply)
        handler = self._handlers.pop(reply.request_id, None)
        if not self._handlers:
            self.statusBar().clearMessage()
        if reply.error is not None:
            if reply.error.category == "internal":
                self._show("error", messages.internal_text(reply.error.code))
            else:
                self._show(
                    "refusal",
                    messages.refusal_text(reply.error.code, reply.error.reason, reply.error.refusal_kind),
                )
            return
        if handler is not None:
            handler(reply.value)

    def _show(self, kind: str, text: str) -> None:
        self.banner_kind = kind
        self.banner.setText(text)

    def _update_actions(self) -> None:
        is_open = self._project_open
        self.action_new.setEnabled(not is_open)
        self.action_open.setEnabled(not is_open)
        for action in (self.action_close, self.action_import, self.action_new_code, self.action_apply):
            action.setEnabled(is_open)
        self.action_quote.setEnabled(is_open and self._binding is not None and self._binding.faithful)

    # --- project ---------------------------------------------------------------------------------------------------

    def new_project(self) -> None:
        answer = self.prompts.new_project(self)
        if answer is not None:
            path, name, author = answer
            self._submit(CreateProject(path, name, author), self._project_opened)

    def open_project(self) -> None:
        path = self.prompts.open_project(self)
        if path is not None:
            self._submit(OpenProject(path), self._project_opened)

    def _project_opened(self, value: object) -> None:
        assert isinstance(value, ProjectOpened)
        self._project_open = True
        self.status_label.setText(f"Proyecto abierto: {value.project_name}")
        if value.warnings:
            self._show("warning", " ".join(messages.backup_warning_text(w) for w in value.warnings))
        else:
            self._show("none", "")
        self._update_actions()
        self._reload_documents()
        self._reload_codes()

    def close_project(self) -> None:
        self._submit(CloseProject(), self._project_closed)

    def _project_closed(self, _value: object) -> None:
        self._project_open = False
        self._binding = None
        self._loading_document = None
        for widget in (self.documents, self.document_quotations, self.codes, self.coded_quotations):
            widget.clear()
        self.text_view.clear()
        self.status_label.setText("Sin proyecto abierto")
        self._show("info", "Proyecto cerrado.")
        self._update_actions()

    # --- documents -------------------------------------------------------------------------------------------------

    def import_document(self) -> None:
        path = self.prompts.import_document(self)
        if path is not None:
            self._submit(ImportDocument(path), self._document_imported)

    def _document_imported(self, value: object) -> None:
        assert isinstance(value, ImportReport)
        notes = []
        if value.bom_removed:
            notes.append("se quit\u00f3 la marca BOM")
        if value.line_endings_normalized:
            notes.append("los saltos de l\u00ednea se normalizaron a LF")
        detail = f" ({'; '.join(notes)})" if notes else ""
        self._show("info", f"Documento importado{detail}.")
        self._reload_documents(select=value.document_id)

    def _reload_documents(self, select: DocumentId | None = None) -> None:
        self._submit(LoadDocuments(), lambda value: self._documents_loaded(value, select))

    def _documents_loaded(self, value: object, select: DocumentId | None) -> None:
        assert isinstance(value, tuple)
        self.documents.blockSignals(True)
        self.documents.clear()
        for summary in value:
            assert isinstance(summary, DocumentSummary)
            self.documents.addItem(_item(summary.name, summary.document_id))
        self.documents.blockSignals(False)
        if select is not None:
            for row in range(self.documents.count()):
                if self.documents.item(row).data(ID_ROLE) == select:
                    self.documents.setCurrentRow(row)

    def _document_selected(self, current: QListWidgetItem | None, _previous: QListWidgetItem | None) -> None:
        self._binding = None  # any earlier selection is stale from now on
        self.text_view.clear()
        self.document_quotations.clear()
        self._update_actions()
        if current is None:
            return
        document_id = DocumentId(str(current.data(ID_ROLE)))
        self._loading_document = document_id
        self._submit(LoadDocument(document_id), self._document_loaded)

    def _document_loaded(self, value: object) -> None:
        assert isinstance(value, DocumentLoaded)
        if value.revision.document_id != self._loading_document:
            return  # the user moved on to another document meanwhile
        self._binding = DisplayedDocument.show(self.text_view, value.revision)
        if not self._binding.faithful:
            self._show("warning", messages.DISPLAY_PROBLEM)
        self._fill_document_quotations(value.quotations)
        self._update_actions()

    def _fill_document_quotations(self, quotations: object) -> None:
        assert isinstance(quotations, tuple)
        self.document_quotations.clear()
        for view in quotations:
            assert isinstance(view, QuotationView)
            self.document_quotations.addItem(_item(_preview(view), view.quotation_id))

    # --- quotations and codes ----------------------------------------------------------------------------------------

    def create_quotation(self) -> None:
        binding = self._binding
        if binding is None:
            self._show("refusal", messages.SELECTION["no_document"])
            return
        try:
            anchor = binding.selection(self.text_view)
        except SelectionRefused as exc:
            self._show("refusal", messages.SELECTION.get(exc.reason, messages.SELECTION["invalid_range"]))
            return
        self._submit(CreateQuotation(binding.document_id, anchor), self._quotation_created)

    def _quotation_created(self, value: object) -> None:
        assert isinstance(value, QuotationReport)
        if value.splits_cluster:
            self._show(
                "warning",
                messages.split_warning_text(value.split_start is not None, value.split_end is not None),
            )
        else:
            self._show("info", "Cita creada.")
        document_id = value.document_id
        self._submit(LoadQuotations(document_id), lambda quotations: self._quotations_reloaded(document_id, quotations))

    def _quotations_reloaded(self, document_id: DocumentId, quotations: object) -> None:
        if self._binding is not None and self._binding.document_id == document_id:
            self._fill_document_quotations(quotations)

    def new_code(self) -> None:
        name = self.prompts.code_name(self)
        if name is not None:
            self._submit(CreateCode(name), lambda code_id: self._reload_codes(select=CodeId(str(code_id))))

    def _reload_codes(self, select: CodeId | None = None) -> None:
        self._submit(LoadCodes(), lambda value: self._codes_loaded(value, select))

    def _codes_loaded(self, value: object, select: CodeId | None) -> None:
        assert isinstance(value, tuple)
        current = select if select is not None else self._selected_id(self.codes)
        self.codes.blockSignals(True)
        self.codes.clear()
        for node in value:
            assert isinstance(node, CodeNode)
            self.codes.addItem(_item(node.name, node.code_id))
        self.codes.blockSignals(False)
        for row in range(self.codes.count()):
            if self.codes.item(row).data(ID_ROLE) == current:
                self.codes.setCurrentRow(row)

    def _code_selected(self, current: QListWidgetItem | None, _previous: QListWidgetItem | None) -> None:
        self.coded_quotations.clear()
        if current is not None:
            self._reload_coded(CodeId(str(current.data(ID_ROLE))))

    def _reload_coded(self, code_id: CodeId) -> None:
        self._submit(LoadCodedQuotations(code_id), lambda value: self._coded_loaded(code_id, value))

    def _coded_loaded(self, code_id: CodeId, value: object) -> None:
        if self._selected_id(self.codes) != code_id:
            return
        assert isinstance(value, tuple)
        self.coded_quotations.clear()
        for view in value:
            assert isinstance(view, QuotationView)
            self.coded_quotations.addItem(_item(_preview(view), view.quotation_id))

    def apply_code(self) -> None:
        quotation = self._selected_id(self.document_quotations)
        code = self._selected_id(self.codes)
        if quotation is None:
            self._show("refusal", messages.SELECTION["no_quotation"])
            return
        if code is None:
            self._show("refusal", messages.SELECTION["no_code"])
            return
        code_id = CodeId(code)
        self._submit(ApplyCode(QuotationId(quotation), code_id), lambda _value: self._code_applied(code_id))

    def _code_applied(self, code_id: CodeId) -> None:
        self._show("info", "C\u00f3digo aplicado.")
        if self._selected_id(self.codes) == code_id:
            self._reload_coded(code_id)

    @staticmethod
    def _selected_id(widget: QListWidget) -> str | None:
        item = widget.currentItem()
        return None if item is None else str(item.data(ID_ROLE))

    # --- shutdown ----------------------------------------------------------------------------------------------------

    def closeEvent(self, event: QCloseEvent) -> None:  # Qt override
        self.worker.shutdown()  # closes any open project on its own thread, then the thread ends
        event.accept()
